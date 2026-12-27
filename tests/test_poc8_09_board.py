"""POC8-09 — 받은 근거가 비교 · 앞으로 모의 · 저장 기록에 쓰이는 길(AC2 · AC3) · 실제 가져오기 함수로."""

from __future__ import annotations

import json
import shutil
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from app.grid_compare import basis as BS
from app.grid_compare import price_status as PS
from app.grid_compare import records as R
from app.grid_compare import view as V
from app.grid_price import ledger as LG
from app.grid_price import settle as ST
from app.ml_evidence import store, transfer
from tests import test_poc8_08_api as A8
from tests._poc7_17_support import put_rows
from tests._poc8_08_fixture import (
    BASIS,
    CAL,
    EVID,
    add_evidence,
    kst,
    make_root,
    setting,
)
from tests._poc8_09_support import (
    AUTH,
    EV,
    REFUSED,
    Kiwoom,
    body,
    collect,
    publish,
    raw_row,
    real_body,
)
from tests.test_poc6_05_evidence_store import FakeRemote

env = A8.env
get, post = A8.get, A8.post
BASE = "2026-12-22"
SPAN = {"first": "2026-11-02", "last": BASE}


def dec_bars(root: Path, through: str) -> list[tuple]:
    """12/7 ~ `through` 거래일(합성 값 · POC8-08 시험의 직접 확인 값과 같음)."""
    cal = set((root / CAL).read_text().split())
    out, d, p = [], date(2026, 12, 7), 82000
    while d.isoformat() <= through:
        if f"{d.isoformat()},USER_CONFIRMED" in cal:
            out.append((d.isoformat(), p, p + 400, p - 400, p + 100))
            p += 100
        d += timedelta(days=1)
    return out


def rows_through(root: Path, through: str, **special) -> list[dict]:
    """실제 응답(~ 12/4) + 합성 행. `special["d20261222"]` = 그날 `raw_row` 값(bar · pred · code · ratio).
    `special["r20261029"]` = 실제 행에서 바꿀 칸(`...` = 그 칸을 뺌)."""
    real = [{**r, **special.get("r" + r["dt"], {})} for r in real_body()["result_list"]]
    real = [{k: v for k, v in r.items() if v is not ...} for r in real]
    prev = abs(int(real[0]["cur_prc"]))
    out = []
    for day, *bar in dec_bars(root, through):
        kw = dict(special.get("d" + day.replace("-", ""), {}))
        bar = kw.pop("bar", bar)
        out.append(raw_row(day, bar, kw.pop("pred", bar[3] - prev), **kw))
        prev = bar[3]
    return out[::-1] + real


def oci_run(env, at: str, through: str, *, closes=None, **special) -> tuple[str, dict]:
    """OCI 한 회차 → 이 기기로 실제 가져오기(`transfer.pull` · 가짜 ssh)."""
    root = env["root"]
    oci = root / "_oci"
    c = Kiwoom(body(rows_through(root, through, **special)))
    rid, sec = collect(oci, at, c, closes=closes)
    got = pull(root, oci, at)
    assert got["status"] == "OK" and rid in got["pulled"], got
    return rid, sec


def pull(root: Path, oci: Path, at: str) -> dict:
    when = kst(at) + timedelta(minutes=5)
    return transfer.pull(
        root=root / EV, remote=FakeRemote(oci / EV), now=when, clock=lambda: when
    )


def state(env, at: str) -> dict:
    env["clock"]["t"] = kst(at)
    return get(env, "/grid-compare/state")


def only_oci(env) -> None:
    """직접 확인 기록 · 분배락 확인 범위 없이(키움 원가격만)."""
    for p in (EVID, BASIS):
        (env["root"] / p).unlink()


def manual(
    env, day: str, v: list[int], *, ex=(), n="7", covered=True, at="16:30"
) -> None:
    add_evidence(
        env["root"],
        n * 32,
        [[day, *v]],
        fetched_at=f"{day}T07:00:00Z",
        recorded_at=f"{day}T{at}:00+09:00",
        ex={"from": day, "through": day, "ex_dates": list(ex)} if covered else None,
    )


# ---------------------------------------------------------------- 자동 근거만으로


def test_mock_starts_from_oci_price_without_manual_save(env):
    root = env["root"]
    rid, sec = oci_run(env, "2026-12-23T08:42:00", BASE)
    s = state(env, "2026-12-23T08:50:00")
    f, p = s["forward"], s["price"]
    assert (f["base_day"], f["base_ok"], f["base_close"], f["blocked"]) == (
        BASE,
        True,
        83200,
        "",
    )
    assert (p["state"], p["day"], p["source"], p["save"]) == ("ok", BASE, "oci", "none")
    assert (p["by"], p["gap"]) == ("", None)  # 이어지는 날
    assert s["needed_evidence"] == []
    b = A8.plan_body(s)
    out = post(env, "/grid-compare/plans", b)
    assert out["outcome"] == "recorded" and "12/23 09:00 시가부터" in out["message"]
    rec = json.loads((root / R.PLAN_DIR / f"{b['request_id']}.json").read_text())
    assert rec["base_evidence"] == {
        "source": "키움 원가격(OCI)",
        "ledger": sec["ledger"],
        "run_id": rid,
        "fetched_at": "2026-12-22T23:42:00.000000+00:00",
        "ohlc": [83100, 83500, 82700, 83200],
    }
    assert get(env, "/grid-compare/plan", id=b["request_id"])["waiting"]


def test_open_already_passed_is_not_used_after_0940_recovery(env):
    """09:40 회차에 받은 뒤 시작하면 그날 09:00 시가가 아니라 다음 거래일부터(소급 없음)."""
    oci_run(env, "2026-12-23T09:41:00", BASE)
    s = state(env, "2026-12-23T09:50:00")
    out = post(env, "/grid-compare/plans", A8.plan_body(s))
    assert "12/24 09:00 시가부터" in out["message"]


def test_plan_evaluates_and_observation_reopens_with_its_own_evidence(env):
    root = env["root"]
    oci_run(env, "2026-12-23T08:42:00", BASE)
    b = A8.plan_body(state(env, "2026-12-23T08:50:00"))
    assert post(env, "/grid-compare/plans", b)["outcome"] == "recorded"
    pid = b["request_id"]
    plan_raw = (root / R.PLAN_DIR / f"{pid}.json").read_bytes()
    oci_run(env, "2026-12-26T08:42:00", "2026-12-24")
    env["clock"]["t"] = kst("2026-12-26T10:00:00")
    v = get(env, "/grid-compare/plan", id=pid)
    assert (v["result"]["first"], v["result"]["last"], v["stop"]) == (
        "2026-12-23",
        "2026-12-24",
        "",
    )
    o = A8.obs_body(pid, v)
    assert post(env, "/grid-compare/observations", o)["outcome"] == "recorded"
    obs = root / R.OBS_DIR / f"{o['request_id']}.json"
    raw = obs.read_bytes()
    src = [x for x in json.loads(raw)["board"]["sources"] if x["name"] == BS.SRC_OCI]
    assert len(src) == 1 and src[0]["spans"][-1]["through"] == "2026-12-24"
    # 다음 거래일 자료가 와도 보관한 관찰은 그때 근거 그대로 · 파일도 그대로
    oci_run(env, "2026-12-29T08:42:00", "2026-12-28")
    env["clock"]["t"] = kst("2026-12-29T08:50:00")
    v2 = get(env, "/grid-compare/plan", id=pid)
    assert v2["result"]["last"] == "2026-12-28" and v2["unread"] == []
    assert v2["observations"][0]["stored"] == v2["observations"][0]["again"]
    # 뒤에 그 구간 값이 서로 다르게 오면 다시 계산은 멈추지만 저장한 관찰은 그대로 열린다
    late = {"d20261224": {"bar": [83300, 83700, 82900, 83405]}}
    oci_run(env, "2026-12-30T08:42:00", "2026-12-29", **late)
    env["clock"]["t"] = kst("2026-12-30T08:50:00")
    v3 = get(env, "/grid-compare/plan", id=pid)
    assert v3["stop_kind"] == "blocked" and v3["stop"].startswith("2026-12-24")
    assert v3["observations"][0]["stored"] == v2["observations"][0]["stored"]
    assert v3["unread"] == [] and obs.read_bytes() == raw
    assert (root / R.PLAN_DIR / f"{pid}.json").read_bytes() == plan_raw


def test_comparison_saved_with_oci_prices_reopens(env):
    only_oci(env)
    oci_run(env, "2026-12-23T08:42:00", BASE)
    env["clock"]["t"] = kst("2026-12-23T08:50:00")
    res = A8.compared(env, **SPAN)
    b = A8.comp_body(res, **SPAN)
    assert post(env, "/grid-compare/comparisons", b)["outcome"] == "recorded"
    bad = {"d20261210": {"bar": [82300, 82700, 81900, 82405]}}
    oci_run(env, "2026-12-24T08:42:00", "2026-12-23", **bad)
    s = state(env, "2026-12-24T08:50:00")
    assert [c["request_id"] for c in s["comparisons"]] == [b["request_id"]]
    assert s["unread"] == []


PENDING = {"r20261029": {"upd_rt": ""}}  # 10/29 수정비율까지 비어 확인 대기


def test_oct29_is_an_ex_day_without_any_manual_check(env):
    """직접 확인 기록이 없는 기기 — 10/29 는 공시 근거로 분배락일 · 앞뒤 구간이 나뉘고 확인할 날이 없다."""
    only_oci(env)
    oci_run(env, "2026-12-23T08:42:00", BASE)
    s = state(env, "2026-12-23T08:50:00")
    assert s["needed_evidence"] == [] and s["price"]["past"] == []
    board = V.Context.load(env["root"], kst("2026-12-23T08:50:00")).board
    x = board.days["2026-10-29"]
    assert (x.status, x.by, x.why, x.ohlc[3]) == ("ex", "notice", "분배락일", 94465)
    y = board.days["2026-12-04"]  # 형수님이 물으신 날 — 정상
    assert (y.status, y.by, y.ohlc[3]) == ("ok", "", 82330)
    seg = {g.first: g for g in board.segments()}
    after = seg["2026-10-30"]
    assert (after.base_day, after.base_close) == ("2026-10-29", 94465)
    assert [g.last for g in board.segments() if g.last < "2026-10-29"][-1] == (
        "2026-10-28"
    )
    # 분배락일을 지나는 기간은 막고, 앞 구간은 10/28 까지 · 뒤 구간은 10/30 부터
    for a, b in (("2026-10-28", "2026-11-10"), ("2026-10-29", "2026-11-10")):
        r = get(env, "/grid-compare/compare", **dict(A8.Q, first=a, last=b))
        assert "2026-10-29 분배락일" in r["blocked"], a
    for a, b in (("2026-10-19", "2026-10-28"), ("2026-10-30", "2026-11-10")):
        r = get(env, "/grid-compare/compare", **dict(A8.Q, first=a, last=b))
        assert r["blocked"] == "", a


def test_pending_oct29_does_not_block_newest_mock_and_is_not_skipped(env):
    """10/29 확인 대기 — 그날을 쓰지 않는 최신 모의 · 비교는 되고, 그날이 들어간 비교는 건너뛰지 않고 막는다."""
    only_oci(env)
    oci_run(env, "2026-12-23T08:42:00", BASE, **PENDING)
    s = state(env, "2026-12-23T08:50:00")
    assert s["needed_evidence"] == ["2026-10-29"] and s["forward"]["base_ok"]
    assert s["price"]["state"] == "ok"
    assert [(x["day"], x["status"]) for x in s["price"]["past"]] == [
        ("2026-10-29", "need")
    ]
    assert get(env, "/grid-compare/compare", **dict(A8.Q, **SPAN))["blocked"] == ""
    for first in ("2026-10-28", "2026-10-29", "2026-10-30"):
        q = dict(A8.Q, first=first, last="2026-11-10")
        assert get(env, "/grid-compare/compare", **q)["blocked"], first


# ---------------------------------------------------------------- 두 출처 합치기

GOOD = (83100, 83500, 82700, 83200)


def day_of(env, at="2026-12-23T08:50:00") -> tuple[BS.Day, dict]:
    s = state(env, at)
    return s["forward"], s["price"]


def test_manual_and_oci_same_value_is_both(env):
    manual(env, BASE, list(GOOD))
    oci_run(env, "2026-12-23T08:42:00", BASE)
    f, p = day_of(env)
    assert f["base_ok"] and (p["state"], p["source"]) == ("ok", "both")


@pytest.mark.parametrize("i", range(4))
def test_manual_differs_in_one_price_is_hold(env, i):
    v = list(GOOD)
    v[i] += 5
    manual(env, BASE, v)
    oci_run(env, "2026-12-23T08:42:00", BASE)
    f, p = day_of(env)
    assert not f["base_ok"] and "[가격 근거 저장]" not in f["blocked"]
    assert (p["state"], p["why"], p["save"]) == (
        "hold",
        "직접 확인과 키움 원가격이 다름",
        "none",
    )
    assert [(x["source"], x["ohlc"]) for x in p["values"]] == [
        ("oci", list(GOOD)),
        ("manual", v),
    ]


def test_official_close_differs_is_hold_and_manual_does_not_open(env):
    oci_run(env, "2026-12-23T08:42:00", BASE, closes={BASE: 83205.0})
    f, p = day_of(env)
    assert (f["base_ok"], p["state"], p["save"]) == (False, "hold", "none")
    assert p["values"][-1] == {
        "source": "official",
        "at": "2026-12-22T23:42:00+00:00",
        "close": 83205,
    }
    r = p["rows"][0]  # 상세 표 — 받은 키움 값과 '다름'
    assert (r["ohlc"], r["official"]) == (list(GOOD), [83205])
    assert r["official_same"] is False
    for v in (list(GOOD), [83100, 83500, 82700, 83205]):
        manual(env, BASE, v)
        f, p = day_of(env)
        assert (f["base_ok"], p["state"]) == (False, "hold"), v


def test_official_close_attached_later_confirms_or_holds(env):
    root, oci = env["root"], env["root"] / "_oci"
    oci_run(env, "2026-12-23T08:42:00", BASE)
    assert state(env, "2026-12-23T08:50:00")["price"]["rows"][0]["official"] == []
    collect(
        oci,
        "2026-12-23T09:41:00",
        Kiwoom(AssertionError("조회 금지")),
        closes={BASE: 83200.0},
    )
    pull(root, oci, "2026-12-23T09:41:00")
    s = state(env, "2026-12-23T09:50:00")
    r = s["price"]["rows"][0]
    assert (r["day"], r["official"], r["official_same"]) == (BASE, [83200], True)
    assert s["forward"]["base_ok"]
    collect(
        oci, "2026-12-24T07:00:00", Kiwoom(AssertionError("x")), closes={BASE: 83195.0}
    )
    pull(root, oci, "2026-12-24T07:00:00")
    s = state(env, "2026-12-23T23:59:00")
    assert not s["forward"]["base_ok"]  # 지금보다 뒤 시각의 근거는 쓰지 않고 보류


def test_review_day_opens_only_with_manual_confirmation(env):
    """기준가 차이만 있고 분배락 정보가 없음 → 확인 필요 → 직접 확인(가격 + 권리)으로 열린다."""
    odd = {"d20261222": {"pred": 180}}
    oci_run(env, "2026-12-23T08:42:00", BASE, **odd)
    f, p = day_of(env)
    assert (f["base_ok"], p["state"]) == (False, "review")
    manual(env, BASE, list(GOOD), covered=False)
    assert day_of(env)[1]["state"] == "review"  # 권리 확인 없는 저장으로는 열리지 않음
    manual(env, BASE, list(GOOD), n="8")
    f, p = day_of(env)
    assert f["base_ok"] and (p["state"], p["source"]) == ("ok", "manual")


def test_segments_never_step_over_an_unconfirmed_day(env):
    """확인 필요한 날 뒤 구간 = 그 구간 첫 정상일이 기준일 · 다음 날부터 평가(그 전날 종가로 잇지 않음)."""
    oci_run(env, "2026-12-23T08:42:00", BASE, d20261210={"pred": 180})
    s = state(env, "2026-12-23T08:50:00")
    seg = {x["first"]: x for x in s["segments"]}
    assert seg["2026-10-30"]["last"] == "2026-12-09"
    after = seg["2026-12-14"]  # 12/11 = 기준일
    assert (after["base_day"], after["last"]) == ("2026-12-11", BASE)
    for first in ("2026-12-09", "2026-12-10", "2026-12-11"):
        q = dict(A8.Q, first=first, last=BASE)
        assert get(env, "/grid-compare/compare", **q)["blocked"], first
    ok = get(env, "/grid-compare/compare", **dict(A8.Q, first="2026-12-14", last=BASE))
    assert ok["blocked"] == ""


def test_ex_day_is_base_day_but_not_evaluated(env):
    # 기준가 83,020 = 직전 종가 83,100 − 80 → 전일 대비 +180
    ex = {"d20261222": {"pred": 180, "code": "4", "ratio": "-0.10"}}
    oci_run(env, "2026-12-23T08:42:00", BASE, **ex)
    s = state(env, "2026-12-23T08:50:00")
    p = s["price"]
    assert (p["state"], p["why"], p["source"]) == ("ok", "분배락일", "oci") and p[
        "note"
    ]
    assert s["forward"]["base_ok"]
    assert BASE in [b["from"] for b in s["blocked"]]


GUESS = {"d20261222": {"pred": 180, "code": "", "ratio": "-0.10"}}


def test_blank_code_day_without_a_notice_is_called_a_guess(env):
    """수정구분만 빈칸 · 공시 없음 — 저장 없이 모의를 시작하고 '추정'으로 구분한다."""
    oci_run(env, "2026-12-23T08:42:00", BASE, **GUESS)
    s = state(env, "2026-12-23T08:50:00")
    p = s["price"]
    assert (p["state"], p["by"], p["why"], p["save"]) == (
        "ok",
        "guess",
        "권리 변동 추정",
        "none",
    )
    assert p["gap"] == {
        "prev_day": "2026-12-21",
        "prev_close": 83100,
        "base": 83020,
        "close": 83200,
    }
    assert s["needed_evidence"] == [] and s["forward"]["base_ok"]
    assert (p["rows"][0]["by"], p["rows"][1]["by"]) == ("guess", "")
    assert BASE in [b["from"] for b in s["blocked"]]


def test_manual_confirmation_turns_the_guess_into_a_confirmed_day(env):
    ex = {"from": BASE, "through": BASE, "ex_dates": [BASE]}
    oci_run(env, "2026-12-23T08:42:00", BASE, **GUESS)
    manual(env, BASE, list(GOOD), ex=ex["ex_dates"])
    p = day_of(env)[1]
    assert (p["state"], p["by"], p["why"], p["source"]) == (
        "ok",
        "manual",
        "분배락일",
        "both",
    )


def test_manual_no_ex_or_official_close_holds_the_guess(env):
    manual(env, BASE, list(GOOD))
    oci_run(env, "2026-12-23T08:42:00", BASE, **GUESS)
    f, p = day_of(env)
    assert (f["base_ok"], p["state"], p["why"]) == (
        False,
        "hold",
        "분배락 여부가 직접 확인과 다름",
    )
    assert p["gap"]["base"] == 83020 and p["by"] == ""


def test_real_price_conflict_beats_the_guess(env):
    oci_run(env, "2026-12-23T08:42:00", BASE, closes={BASE: 83205.0}, **GUESS)
    f, p = day_of(env)
    assert (f["base_ok"], p["state"], p["gap"]) == (False, "hold", None)
    assert [x["source"] for x in p["values"]] == ["oci", "official"]


@pytest.mark.parametrize("code, by", [("", "guess"), ("4", "code")])
def test_running_mock_stops_before_the_boundary_and_a_new_one_starts_from_it(
    env, code, by
):
    """보유한 채 경계를 지나지 않는다 — 앞 모의는 그 앞 거래일까지 · 새 모의는 그날 원종가 · 보유 0 에서."""
    root = env["root"]
    oci_run(env, "2026-12-22T08:42:00", "2026-12-21")
    old = A8.plan_body(state(env, "2026-12-22T08:50:00"))
    assert post(env, "/grid-compare/plans", old)["outcome"] == "recorded"
    edge = {"d20261223": {"pred": 180, "code": code, "ratio": "-0.10"}}
    oci_run(env, "2026-12-24T08:42:00", "2026-12-23", **edge)
    s = state(env, "2026-12-24T08:50:00")
    assert (s["price"]["by"], s["forward"]["base_close"]) == (by, 83300)
    v = get(env, "/grid-compare/plan", id=old["request_id"])
    assert (v["result"]["first"], v["result"]["last"]) == (BASE, BASE)
    why = "분배락일" if code else "권리 변동 추정"
    assert v["stop"] == f"2026-12-23 {why} — 그 앞 날까지 평가"
    new = dict(A8.plan_body(s), request_id="9" * 32)
    assert post(env, "/grid-compare/plans", new)["outcome"] == "recorded"
    rec = json.loads((root / R.PLAN_DIR / f"{'9' * 32}.json").read_text())
    assert (rec["base_day"], rec["base_close"]) == ("2026-12-23", 83300)
    oci_run(env, "2026-12-26T08:42:00", "2026-12-24", **edge)
    env["clock"]["t"] = kst("2026-12-26T10:00:00")
    v = get(env, "/grid-compare/plan", id="9" * 32)
    assert (v["result"]["first"], v["result"]["last"], v["stop"]) == (
        "2026-12-24",
        "2026-12-24",
        "",
    )
    # 앞 모의는 경계 뒤 자료가 와도 그 앞 날까지
    v0 = get(env, "/grid-compare/plan", id=old["request_id"])
    assert v0["result"]["last"] == BASE
    o = A8.obs_body("9" * 32, v)
    assert post(env, "/grid-compare/observations", o)["outcome"] == "recorded"
    raw = json.loads((root / R.OBS_DIR / f"{o['request_id']}.json").read_text())
    span = next(x for x in raw["board"]["sources"] if x["name"] == BS.SRC_OCI)
    assert span["spans"][-1]["guess"] == ([] if code else ["2026-12-23"])
    assert "2026-12-23" in span["spans"][-1]["ex_dates"]
    v2 = get(env, "/grid-compare/plan", id="9" * 32)
    assert v2["unread"] == [] and len(v2["observations"]) == 1


def test_manual_says_no_ex_but_oci_says_ex_is_hold(env):
    ex = {"d20261222": {"pred": 180, "code": "4", "ratio": "-0.10"}}
    manual(env, BASE, list(GOOD))
    oci_run(env, "2026-12-23T08:42:00", BASE, **ex)
    f, p = day_of(env)
    assert (f["base_ok"], p["why"]) == (False, "분배락 여부가 직접 확인과 다름")


M, C = ST.Manual, ST.J.Claim
V1, V2 = (100, 110, 90, 105), (100, 110, 90, 106)
NOW1 = kst("2026-12-23T08:42:00")


def claim(kind, ohlc=V1, *, must=None, off=None):
    must = {"ok": False, "ex": True}.get(kind, must)  # 판정 함수가 늘 함께 정하는 값
    return C(
        BASE,
        kind,
        ohlc=ohlc,
        why="사유",
        must_ex=must,
        values=((ohlc, NOW1),) if ohlc else (),
        official=((off, NOW1),) if off else (),
    )


@pytest.mark.parametrize(
    "m, c, want",
    [
        (M(), claim("ok"), ("ok", V1, True)),
        (M(), claim("ex"), ("ex", V1, True)),
        (M((V1,), covered=True), claim("ok"), ("ok", V1, True)),
        (M((V1,), covered=True, ex=True), claim("ex"), ("ex", V1, True)),
        (M((V1,), covered=True, ex=True), claim("ok"), ("hold", None, True)),
        (M((V1,), covered=True), claim("ex"), ("hold", None, True)),
        (M((V1,)), claim("ex"), ("ex", V1, True)),  # 직접 확인에 권리 확인 없음
        (M((V2,), covered=True), claim("ok"), ("hold", None, True)),
        (M((V1, V2), covered=True), claim("ok"), ("hold", None, False)),
        (M(bad="정수 아님"), claim("ok"), ("hold", None, False)),
        (M((V1,), after_ex=True, covered=True), claim("ok"), ("ok", V1, True)),
        (M(), claim("conflict"), ("hold", None, True)),
        (M((V1,), covered=True), claim("conflict"), ("hold", None, True)),
        (M(), claim("review"), ("need", None, True)),
        (M((V1,)), claim("review"), ("need", None, True)),
        (M((V1,), covered=True), claim("review"), ("ok", V1, False)),
        (M((V1,), covered=True, ex=True), claim("review"), ("ex", V1, False)),
        (M((V2,), covered=True), claim("review"), ("hold", None, True)),
        (M((V1,), covered=True), claim("review", must=True), ("hold", None, True)),
        (
            M((V1,), covered=True, ex=True),
            claim("review", must=True),
            ("ex", V1, False),
        ),
        (M((V1,), covered=True), claim("ok", off=106), ("hold", None, True)),
        (M((V1,), covered=True), claim("none", None, off=106), ("hold", None, True)),
        (M((V1,), covered=True), claim("none", None, off=105), ("ok", V1, False)),
        (M((V1,), covered=True), claim("none", None), ("ok", V1, False)),
        (M((V1,)), claim("none", None), ("need", None, False)),
        (
            M((V1,), after_ex=True, covered=True),
            claim("none", None),
            ("hold", None, False),
        ),
        (M(), claim("none", None), ("need", None, False)),
    ],
)
def test_settle_table(m, c, want):
    x = ST.settle(m, c)
    assert (x.status, x.ohlc, x.oci) == want


def test_settle_words_equal_board_words():
    assert (ST.OK, ST.EX, ST.HOLD, ST.NEED) == (BS.OK, BS.EX, BS.HOLD, BS.NEED)
    assert LG.FROM < BS.EV_FROM == "2026-10-29"


# ---------------------------------------------------------------- 이력이 없을 때 · 깨졌을 때


def test_without_ledger_board_is_as_before(env):
    A8.december(
        env["root"],
        BASE,
        fetched="2026-12-22T07:00:00Z",
        recorded="2026-12-22T16:30:00+09:00",
    )
    s = state(env, "2026-12-23T08:50:00")
    ctx = V.Context.load(env["root"], kst("2026-12-23T08:50:00"))
    assert BS.SRC_OCI not in {x["name"] for x in ctx.board.sources}
    assert s["forward"]["base_ok"] and s["price"]["source"] == "manual"
    # 가격 근거 칸이 없는 옛 OCI 묶음을 받아도 판 식별값이 그대로
    publish(
        env["root"] / EV,
        "20261222T234200Z_0000000a",
        kst("2026-12-23T08:42:00"),
        None,
        [],
    )
    assert state(env, "2026-12-23T08:50:00")["board_id"] == s["board_id"]


def test_broken_ledger_holds_new_use_but_saved_records_open(env):
    root = env["root"]
    rid, sec = oci_run(env, "2026-12-23T08:42:00", BASE)
    b = A8.plan_body(state(env, "2026-12-23T08:50:00"))
    assert post(env, "/grid-compare/plans", b)["outcome"] == "recorded"
    p = store.object_path(root / EV, sec["ledger"])
    raw = p.read_bytes()
    p.write_bytes(raw[:-2])
    s = state(env, "2026-12-23T08:50:00")
    assert not s["forward"]["base_ok"]
    assert all(x["last"] < BS.EV_FROM for x in s["segments"])
    assert (s["price"]["state"], s["price"]["reason_from"]) == ("failed", "broken")
    assert s["price"]["save"] == "none" and s["price"]["fix"] == "pull"
    assert "[최신 자료 갱신]으로 다시 받기" in s["forward"]["blocked"]
    assert [x["request_id"] for x in s["plans"]] == [b["request_id"]]
    v = get(env, "/grid-compare/plan", id=b["request_id"])
    assert v["stop_kind"] == "blocked" and v["unread"] == []
    # [최신 자료 갱신]의 가져오기가 손상본을 되살린다
    got = pull(root, root / "_oci", "2026-12-23T09:00:00")
    assert got["status"] == "REPAIRED"
    assert state(env, "2026-12-23T09:10:00")["forward"]["base_ok"]


def test_broken_bundle_record_is_solved_only_by_the_next_bundle(env):
    """묶음 기록(manifest) 손상은 가져오기가 고쳐 쓰지 않는다 — 화면도 그렇게 적고, 다음 수집본이 오면 풀린다."""
    root, oci = env["root"], env["root"] / "_oci"
    rid, _ = oci_run(env, "2026-12-22T08:42:00", "2026-12-21")
    (root / EV / "runs" / rid / "manifest.json").write_bytes(b"{")
    s = state(env, "2026-12-22T17:00:00")
    p = s["price"]
    assert (p["state"], p["reason_from"], p["fix"]) == ("failed", "broken", "next")
    assert p["expected_at"] == "2026-12-23T08:45:00+09:00"
    assert "다음 OCI 수집본을 받으면 풀림" in s["forward"]["blocked"]
    pull(root, oci, "2026-12-22T17:05:00")
    assert state(env, "2026-12-22T17:10:00")["price"]["fix"] == "next"
    collect(oci, "2026-12-23T08:42:00", Kiwoom(body(rows_through(root, BASE))))
    pull(root, oci, "2026-12-23T08:42:00")
    p = state(env, "2026-12-23T08:50:00")["price"]
    assert (p["state"], p["fix"]) == ("ok", "")


def test_time_ahead_of_this_device_asks_to_check_the_clock(env):
    oci_run(env, "2026-12-23T08:42:00", BASE)
    p = state(env, "2026-12-23T08:41:00")["price"]
    assert (p["state"], p["reason_from"], p["fix"]) == ("failed", "broken", "clock")


def test_day_outside_calendar_with_kiwoom_row_is_held(env):
    extra = raw_row("2026-12-19", (1, 1, 1, 1), 0)  # 토요일
    rows = rows_through(env["root"], BASE)
    i = next(k for k, r in enumerate(rows) if r["dt"] < "20261219")
    oci = env["root"] / "_oci"
    collect(oci, "2026-12-23T08:42:00", Kiwoom(body(rows[:i] + [extra] + rows[i:])))
    pull(env["root"], oci, "2026-12-23T08:42:00")
    s = state(env, "2026-12-23T08:50:00")
    by = {x["day"]: x for x in s["price"]["rows"]}
    r = by["2026-12-19"]
    assert (r["status"], r["why"]) == ("hold", "거래일 파일에 없는 날")
    # 그날을 건너뛰어 앞뒤 거래일을 잇지 않는다 — 다음 거래일만 확인 필요
    assert [by[d]["status"] for d in ("2026-12-18", "2026-12-21", BASE)] == [
        "ok",
        "need",
        "ok",
    ]


@pytest.mark.parametrize(
    "got_at, want",
    [
        ("2026-12-21T07:00:00Z", ("ok", "")),
        (
            "2026-12-23T08:00:00Z",
            ("hold", "분배락 뒤에 받은 앞 날짜 값(조정값일 수 있음)"),
        ),
    ],
)
def test_manual_taken_after_an_ex_day_known_only_from_oci(env, got_at, want):
    """키움이 12/21 을 주지 않아 직접 확인만 있는 날 — 12/23 분배락(키움으로 확인) 뒤에 받은 값이면 쓰지 않음."""
    only_oci(env)
    root, oci = env["root"], env["root"] / "_oci"
    ex = {"pred": 180, "code": "4", "ratio": "-0.10"}
    rows = [
        r
        for r in rows_through(root, "2026-12-23", d20261223=ex)
        if r["dt"] != "20261221"
    ]
    collect(oci, "2026-12-24T08:42:00", Kiwoom(body(rows)))
    pull(root, oci, "2026-12-24T08:42:00")
    add_evidence(
        root,
        "7" * 32,
        [["2026-12-21", 83000, 83400, 82600, 83100]],
        fetched_at=got_at,
        recorded_at=got_at.replace("Z", "+00:00"),
        ex={"from": "2026-12-21", "through": "2026-12-21", "ex_dates": []},
    )
    rows = {r["day"]: r for r in state(env, "2026-12-24T08:50:00")["price"]["rows"]}
    assert rows["2026-12-23"]["status"] == "ex"
    assert (rows["2026-12-21"]["status"], rows["2026-12-21"]["why"]) == want


@pytest.mark.parametrize("low, held", [(None, False), ("-1", True)])
def test_oct28_kiwoom_value_must_match_the_fixed_source(env, low, held):
    """대조용 첫 날(10/28) — 키움이 다시 준 값이 고정 원천과 다르면 어느 쪽도 고르지 않음."""
    root, oci = env["root"], env["root"] / "_oci"
    rows = [dict(r) for r in rows_through(root, BASE)]
    if low:
        next(r for r in rows if r["dt"] == "20261028")["low_pric"] = low
    collect(oci, "2026-12-23T08:42:00", Kiwoom(body(rows)))
    pull(root, oci, "2026-12-23T08:42:00")
    s = state(env, "2026-12-23T08:50:00")
    got = [r for r in s["blocked"] if r["from"] <= "2026-10-28" <= r["to"]]
    assert [(r["status"], r["why"]) for r in got] == (
        [("hold", "출처끼리 값이 다름")] if held else []
    )
    # 보류한 날은 어느 값과 어느 값이 다른지 함께 보인다(판정 Q5)
    row = [r for r in s["price"]["rows"] if r["day"] == "2026-10-28"]
    assert [x["day"] for x in s["price"]["past"]].count("2026-10-28") == int(held)
    assert len(row) == int(held)
    if held:
        assert [v["source"] for v in row[0]["values"]] == ["oci", "fixed"]
        oci_v, fixed_v = (v["ohlc"] for v in row[0]["values"])
        assert oci_v[2] == 1 and fixed_v[2] != 1 and oci_v[:2] == fixed_v[:2]


def test_conflict_with_the_stored_kiwoom_response_shows_both_values(env):
    root, oci = env["root"], env["root"] / "_oci"
    only_oci(env)
    rows = [dict(r) for r in rows_through(root, BASE)]
    r = next(r for r in rows if r["dt"] == "20261203")
    r["high_pric"] = "+" + str(abs(int(r["high_pric"])) + 5)
    collect(oci, "2026-12-23T08:42:00", Kiwoom(body(rows)))
    pull(root, oci, "2026-12-23T08:42:00")
    p = state(env, "2026-12-23T08:50:00")["price"]
    x = {x["day"]: x for x in p["rows"]}["2026-12-03"]
    assert (x["status"], x["why"]) == ("hold", "출처끼리 값이 다름")
    a, b = x["values"]
    assert (a["source"], b["source"]) == ("oci", "fixed")
    assert a["ohlc"][1] == b["ohlc"][1] + 5 and a["ohlc"][2:] == b["ohlc"][2:]
    # 다른 날(같은 값)에는 붙지 않는다
    assert {x["day"]: x for x in p["rows"]}["2026-12-04"]["values"] == []


def test_early_manual_record_conflict_shows_manual_and_fixed(env):
    """10/29 앞 날짜의 직접 확인 기록이 고정 원천과 다를 때도 두 값을 함께."""
    manual(env, "2026-10-27", [1, 1, 1, 1])
    x = {r["day"]: r for r in state(env, "2026-12-23T08:50:00")["price"]["rows"]}
    row = x["2026-10-27"]
    assert row["status"] == "hold"
    assert [v["source"] for v in row["values"]] == ["manual", "fixed"]


def test_late_conflict_of_previous_day_does_not_free_a_rights_conflict(env):
    """12/21 권리 판정이 엇갈린 뒤 12/18 공식 종가 충돌이 늦게 붙어도 12/21 은 직접 저장으로 풀리지 않는다."""
    ex = {"d20261221": {"pred": 180, "code": "4", "ratio": "-0.10"}}
    oci_run(env, "2026-12-22T08:42:00", "2026-12-21")
    oci_run(env, "2026-12-23T08:42:00", BASE, **ex)
    late = {"2026-12-18": 82005.0}
    oci_run(env, "2026-12-24T08:42:00", "2026-12-23", closes=late, **ex)
    manual(env, "2026-12-21", [83000, 83400, 82600, 83100])
    rows = state(env, "2026-12-24T08:50:00")["price"]["rows"]
    x = {r["day"]: r for r in rows}
    assert x["2026-12-18"]["status"] == "hold"
    assert (x["2026-12-21"]["status"], x["2026-12-21"]["why"]) == (
        "hold",
        "분배락 판정이 서로 다름",
    )


# ---------------------------------------------------------------- 다툰 날은 두 쪽을 모두(검증자 r1 F1 ~ F3)


def test_official_close_binds_the_manual_check_before_any_kiwoom_value(env):
    """첫 수집부터 키움 접속이 막혀도 공식 종가는 온다 — 다른 직접 확인 값으로 시작하지 못하고, 뒤에 키움 값이 와도 그대로."""
    root, oci = env["root"], env["root"] / "_oci"
    manual(env, BASE, list(GOOD))
    at = "2026-12-23T08:42:00"
    collect(oci, at, Kiwoom({}, token=AUTH), closes={BASE: 83205.0})
    pull(root, oci, at)
    f, p = day_of(env)
    why = "직접 확인 종가와 거래소 공식 종가가 다름"
    assert (f["base_ok"], p["state"], p["why"], p["save"]) == (
        False,
        "hold",
        why,
        "none",
    )
    assert [
        (v["source"], (v.get("ohlc") or [v.get("close")])[-1]) for v in p["values"]
    ] == [
        ("manual", 83200),
        ("official", 83205),
    ]
    b = A8.plan_body(
        state(env, "2026-12-23T08:50:00")
        | {"forward": dict(f, base_ok=True, blocked="")}
    )
    assert post(env, "/grid-compare/plans", b)["code"] == "NO_BASE"
    # 다음 회차에 다른 날짜의 키움 행만 와도 이 날의 판정은 바뀌지 않는다
    collect(oci, "2026-12-23T09:41:00", Kiwoom(body(rows_through(root, "2026-12-21"))))
    pull(root, oci, "2026-12-23T09:41:00")
    p = state(env, "2026-12-23T09:50:00")["price"]
    assert (p["state"], p["why"]) == ("hold", why)
    # 지난 날이 되어도(그날 키움 값이 끝내 없어도) '확인이 남은 지난 날'과 상세 표에 남는다
    p = state(env, "2026-12-24T08:50:00")["price"]
    assert {"day": BASE, "status": "hold", "why": why} in p["past"]
    r = next(r for r in p["rows"] if r["day"] == BASE)
    assert (r["ohlc"][3], r["official"], r["official_same"]) == (83200, [83205], False)


def test_same_official_close_keeps_the_manual_path_open(env):
    """공식 종가만 왔고 직접 확인과 같으면 지금 규칙 그대로 시작할 수 있다(미수신 + 직접 확인)."""
    root, oci = env["root"], env["root"] / "_oci"
    manual(env, BASE, list(GOOD))
    at = "2026-12-23T08:42:00"
    collect(oci, at, Kiwoom(REFUSED), closes={BASE: 83200.0})
    pull(root, oci, at)
    f, p = day_of(env)
    assert (f["base_ok"], p["state"], p["source"]) == (True, "ok", "manual")
    assert (p["rows"][0]["official"], p["rows"][0]["official_same"]) == ([83200], True)


def test_bundle_that_lost_the_ledger_is_not_covered_by_an_older_one(env):
    """받지 못한 사이 OCI 가 찾은 충돌이 더 앞 이력 뒤에 숨지 않는다 — OCI 가 다시 이으면 풀린다."""
    root, oci = env["root"], env["root"] / "_oci"
    manual(env, BASE, list(GOOD))
    oci_run(env, "2026-12-22T08:42:00", "2026-12-21")
    moved = {"d20261221": {"bar": [83000, 83405, 82600, 83100]}}
    k = Kiwoom(body(rows_through(root, BASE, **moved)))
    rid, _ = collect(oci, "2026-12-23T08:42:00", k)
    m = oci / EV / "runs" / rid / "manifest.json"
    raw = m.read_bytes()
    m.write_bytes(b"{")  # 이 기기가 받기 전에 OCI 의 묶음 기록이 손상
    _, sec = collect(oci, "2026-12-23T09:41:00", k)
    assert (sec["status"], sec["ledger"]) == ("FAILED", None)
    pull(root, oci, "2026-12-23T09:41:00")
    s = state(env, "2026-12-23T09:50:00")
    p = s["price"]
    assert not s["forward"]["base_ok"] and "개발자 확인 필요" in s["forward"]["blocked"]
    assert (p["state"], p["reason_from"], p["fix"], p["save"]) == (
        "failed",
        "broken",
        "check",
        "none",
    )
    assert p["reason"].startswith(LG.LOST) and p["past"] == []
    m.write_bytes(raw)  # 개발자가 되살린 뒤 다음 회차
    collect(oci, "2026-12-23T10:30:00", k)
    pull(root, oci, "2026-12-23T10:30:00")
    p = state(env, "2026-12-23T10:40:00")["price"]
    by = {r["day"]: (r["status"], r["why"]) for r in p["rows"]}
    assert (p["state"], by["2026-12-21"]) == ("ok", ("hold", "원가격이 서로 다름"))


def test_overlapping_oct29_rows_are_held_in_either_order(env):
    """10/29 두 행 가운데 하나가 공시 기준가격과 5원 다름 — 어느 행이 앞이어도 보류 · 화면 값도 같다."""
    root, out = env["root"], []
    real = next(r for r in real_body()["result_list"] if r["dt"] == "20261029")
    odd = dict(real, pred_pre=f"{int(real['pred_pre']) + 5:+d}")
    assert BASE and int(real["pred_pre"]) < -5
    for i, two in enumerate(([real, odd], [odd, real])):
        oci = root / f"_oci{i}"
        rows = [r for r in rows_through(root, BASE) if r["dt"] != "20261029"]
        collect(oci, "2026-12-23T08:42:00", Kiwoom(body(rows + two)))
        shutil.rmtree(root / EV, ignore_errors=True)
        pull(root, oci, "2026-12-23T08:42:00")
        s = state(env, "2026-12-23T08:50:00")
        r = next(r for r in s["price"]["rows"] if r["day"] == "2026-10-29")
        assert (r["status"], r["why"]) == (
            "hold",
            "키움 기준가가 분배락 공시의 기준가격과 다름",
        )
        assert r["note"] == "공시 기준가격 95,515원 · 키움 기준가 95,510원 ↔ 95,515원"
        out.append((r, s["segments"], s["blocked"], s["needed_evidence"]))
    assert out[0] == out[1]


PAST = "2026-12-21"
SAME = [83000, 83400, 82600, 83100]  # 12/21 네 가격


@pytest.mark.parametrize("newest", [False, True])
@pytest.mark.parametrize(
    "first, last, closes, mine, why, prices, official, extra",
    [
        # 거래소 공식 종가가 두 번 다르게 — 마지막 값이 키움과 같아도 앞 값이 보인다(F3)
        (
            {},
            {},
            (83000.0, 83100.0),
            None,
            "거래소 공식 종가가 서로 다름",
            {83100},
            ([83000, 83100], False),
            None,
        ),
        (
            {},
            {},
            (83100.0, 83000.0),
            None,
            "거래소 공식 종가가 서로 다름",
            {83100},
            ([83100, 83000], False),
            None,
        ),
        (
            {},
            {},
            (None, 83105.0),
            None,
            "키움 종가와 거래소 공식 종가가 다름",
            {83100},
            ([83105], False),
            None,
        ),
        (
            {},
            {"bar": [83000, 83400, 82600, 83105]},
            (83100.0, 83100.0),
            None,
            "원가격이 서로 다름",
            {83100, 83105},
            ([83100], False),
            None,
        ),
        (
            {},
            {},
            (83100.0, 83100.0),
            ([83000, 83400, 82600, 83105], []),
            "직접 확인과 키움 원가격이 다름",
            {83100, 83105},
            ([83100], False),
            None,
        ),
        # 가격은 모두 같고 권리 내용만 반대 — 두 쪽이 말하는 것 · 두 기준가
        (
            {},
            {},
            (83100.0, 83100.0),
            (SAME, [PAST]),
            "분배락 여부가 직접 확인과 다름",
            {83100},
            ([83100], True),
            {"oci": False, "manual": True},
        ),
        (
            {},
            {"pred": 180, "code": "4", "ratio": "-0.10"},
            (83100.0, 83100.0),
            None,
            "분배락 판정이 서로 다름",
            {83100},
            ([83100], True),
            "키움 기준가 82,920원 ↔ 83,000원",
        ),
    ],
)
def test_every_conflict_shows_both_sides_on_any_day(
    env, newest, first, last, closes, mine, why, prices, official, extra
):
    """보류한 날은 마지막 마감일이든 지난 날이든 서로 다른 값과 출처를 모두 보낸다(추가 판정 §2)."""
    d = "d" + PAST.replace("-", "")
    only_oci(env)
    if mine:
        manual(env, PAST, mine[0], ex=mine[1])
    c = [{} if x is None else {PAST: x} for x in closes]
    oci_run(env, "2026-12-22T08:42:00", PAST, closes=c[0], **{d: first})
    if newest:
        k = Kiwoom(body(rows_through(env["root"], PAST, **{d: last})))
        # 같은 날에는 다시 조회하지 않으므로 빠진 날이 있는 것처럼 두 번째 응답을 바로 잇는다
        k2 = patch_ledger(env, k, c[1], "2026-12-22T09:41:00")
        assert k2
        at = "2026-12-22T09:50:00"
    else:
        oci_run(env, "2026-12-23T08:42:00", BASE, closes=c[1], **{d: last})
        at = "2026-12-23T08:50:00"
    p = state(env, at)["price"]
    r = next(r for r in p["rows"] if r["day"] == PAST)
    assert (r["status"], r["why"]) == ("hold", why)
    assert {v["ohlc"][3] for v in r["values"] if "ohlc" in v} == prices
    assert (r["official"], r["official_same"]) == official
    assert [v["close"] for v in r["values"] if v["source"] == "official"] == official[0]
    if isinstance(extra, dict):
        assert {v["source"]: v["ex"] for v in r["values"] if "ex" in v} == extra
    else:
        assert not any("ex" in v for v in r["values"]) and r["note"] == (extra or "")
    if newest:
        assert (p["day"], p["state"], p["why"], p["values"]) == (
            PAST,
            "hold",
            why,
            r["values"],
        )
    else:
        assert PAST in [x["day"] for x in p["past"]] and p["state"] != "hold"


def patch_ledger(env, client, closes, at):
    """두 번째 응답을 실제 이력 함수로 이어 붙인 수집본(하루 두 번째 조회가 필요한 조건을 만들지 않고)."""
    from app.ml_evidence import daily_price as DP

    root, oci = env["root"], env["root"] / "_oci"
    prev = LG.latest(oci / EV, kst(at)).ledger
    rid = store.new_run_id(kst(at))
    raw = LG.extend(
        prev,
        run_id=rid,
        rows=DP.read_rows(client.answers[0], PAST),
        observed_at=kst(at),
        response="a" * 64,
        official={
            d: {"close": int(c), "source": "s", "price_basis": "b", "collected_at": "t"}
            for d, c in closes.items()
        },
        official_at=kst(at),
    )
    info = store.put_bytes(oci / EV, raw)
    sec = DP._section() | {"status": "OK", "target_day": PAST, "ledger": info["sha256"]}
    obj = info | {"role": "grid_price_ledger", "format": "json"}
    publish(
        oci / EV,
        rid,
        kst(at),
        sec,
        [{k: obj[k] for k in ("sha256", "bytes", "role", "format")}],
    )
    return rid in pull(root, oci, at)["pulled"]


def test_notice_and_manual_disagree_shows_the_notice(env):
    """공시로 정한 10/29 를 직접 확인이 '분배락 아님'이라 하면 — 공시와 직접 확인 두 쪽."""
    only_oci(env)
    real = next(r for r in real_body()["result_list"] if r["dt"] == "20261029")
    v = [abs(int(real[k])) for k in ("open_pric", "high_pric", "low_pric", "cur_prc")]
    manual(env, "2026-10-29", v)
    oci_run(env, "2026-12-23T08:42:00", BASE)
    rows = state(env, "2026-12-23T08:50:00")["price"]["rows"]
    r = next(r for r in rows if r["day"] == "2026-10-29")
    assert (r["status"], r["why"]) == ("hold", "분배락 여부가 직접 확인과 다름")
    assert (
        r["note"] == ""
    )  # 맞선 것은 공시와 직접 확인 — 키움 표시를 이유처럼 적지 않음
    assert {x["source"]: x["ex"] for x in r["values"] if "ex" in x} == {
        "notice": True,
        "manual": False,
    }


def test_kept_rights_and_manual_disagree_show_both_sides(env):
    """앞서 확인한 분배락 표시가 빠진 날 · 키움 값 없이 공시만 있는 날 — 직접 확인이 반대면 두 쪽을 보인다."""
    only_oci(env)
    d = "d" + PAST.replace("-", "")
    manual(env, PAST, SAME)
    manual(env, "2026-10-29", [95000, 95500, 94000, 94465], n="8")
    coded = {"pred": 180, "code": "4", "ratio": "-0.10"}
    oci_run(env, "2026-12-22T08:42:00", PAST, **{d: coded})
    oci_run(env, "2026-12-23T08:42:00", BASE, **{d: {"pred": 180}})
    p = state(env, "2026-12-23T08:50:00")["price"]
    r = next(r for r in p["rows"] if r["day"] == PAST)
    why = "분배락 여부가 이미 받은 근거와 다름"
    note = "키움 분배락 표시 · 수정구분 4 · 수정비율 -0.10"
    assert (r["status"], r["why"], r["note"]) == ("hold", why, note)
    told = {x["source"]: x["ex"] for x in r["values"] if "ex" in x}
    assert told == {"oci": True, "manual": False}


def test_notice_alone_and_manual_disagree_show_both_sides(env):
    only_oci(env)
    manual(env, "2026-10-29", [95000, 95500, 94000, 94465])
    oci = env["root"] / "_oci"
    collect(oci, "2026-12-23T08:42:00", Kiwoom({}, token=AUTH))
    pull(env["root"], oci, "2026-12-23T08:42:00")
    p = state(env, "2026-12-23T08:50:00")["price"]
    r = next(r for r in p["rows"] if r["day"] == "2026-10-29")
    assert (r["status"], r["why"]) == ("hold", "분배락 여부가 이미 받은 근거와 다름")
    told = {x["source"]: x["ex"] for x in r["values"] if "ex" in x}
    assert told == {"notice": True, "manual": False}
    assert "2026-10-29" in [x["day"] for x in p["past"]]


def test_official_close_that_comes_back_is_shown_once_with_its_first_time(env):
    """공식 종가가 A → B → A 로 와도 두 값만 · 각각 처음 받은 시각으로(충돌은 그대로 남음)."""
    only_oci(env)
    oci_run(env, "2026-12-22T08:42:00", PAST, closes={PAST: 83000.0})
    again = Kiwoom(body(rows_through(env["root"], PAST)))
    assert patch_ledger(env, again, {PAST: 83100.0}, "2026-12-22T09:41:00")
    oci_run(env, "2026-12-23T08:42:00", BASE, closes={PAST: 83000.0})
    p = state(env, "2026-12-23T08:50:00")["price"]
    r = next(r for r in p["rows"] if r["day"] == PAST)
    assert (r["status"], r["official"]) == ("hold", [83000, 83100])
    got = [(v["close"], v["at"]) for v in r["values"] if v["source"] == "official"]
    assert [c for c, _ in got] == [83000, 83100]
    assert [datetime.fromisoformat(t) for _, t in got] == [
        kst("2026-12-22T08:42:00"),
        kst("2026-12-22T09:41:00"),
    ]


def test_two_official_closes_never_offer_saving_or_look_equal(env):
    """공식 종가가 두 번 다르게 온 날 — 어느 값과 같은 시세 행도 저장 칸에 넣지 않고, 이전 방식에는 두 값을 모두 알린다."""
    oci_run(env, "2026-12-22T08:42:00", PAST, closes={PAST: 83000.0})
    oci_run(env, "2026-12-23T08:42:00", BASE, closes={PAST: 83100.0})
    ctx = V.Context.load(env["root"], kst("2026-12-23T08:50:00"))
    for close in (83000, 83100):
        got = PS.savable(ctx.board, {PAST: (83000, 83400, 82600, close)}, None)
        assert got == ({}, {PAST: "differs"})
    known = state(env, "2026-12-23T08:50:00")["price"]["known"]
    assert known[PAST] == {"ohlc": [SAME], "closes": [83000, 83100]}


# ---------------------------------------------------------------- 두 기기 · 화면 전체 값


def test_two_devices_give_same_state_except_received_time(
    env, tmp_path_factory, monkeypatch
):
    """차례로 받은 맥북과 중간을 놓친 PC — 같은 시각의 화면 값이 받은 시각 말고 모두 같다(직접 기록 같은 조건)."""
    from app import api_grid_compare as API

    mac, oci = env["root"], env["root"] / "_oci"
    special = {"d20261221": {"pred": 180}}  # 권리 정보가 아직 빈 날
    oci_run(env, "2026-12-22T08:42:00", "2026-12-21", **special)
    filled = {"d20261221": {"pred": 180, "code": "4", "ratio": "-0.10"}}
    fix = {"d20261215": {"bar": [82600, 83000, 82200, 82705]}}
    oci_run(env, "2026-12-23T08:42:00", BASE, closes={BASE: 83200.0}, **filled, **fix)
    pc = make_root(tmp_path_factory.mktemp("pc"))
    assert len(pull(pc, oci, "2026-12-23T08:48:00")["pulled"]) == 2
    only_last = make_root(tmp_path_factory.mktemp("pc2"))
    keep = root_with_last_only(oci, tmp_path_factory.mktemp("oci2"))
    assert len(pull(only_last, keep, "2026-12-23T08:49:00")["pulled"]) == 1
    out = []
    for r in (mac, pc, only_last):
        monkeypatch.setattr(API, "_root", lambda r=r: r)
        s = state(env, "2026-12-23T08:58:00")
        out.append(
            (s["price"]["evidence"].pop("received_at"), json.dumps(s, sort_keys=True))
        )
    assert len({t for t, _ in out}) == 3 and len({x for _, x in out}) == 1
    s = json.loads(out[0][1])
    by = {r["day"]: r["status"] for r in s["price"]["rows"]}
    assert (by["2026-12-15"], by["2026-12-21"], by[BASE]) == ("hold", "ex", "ok")


def root_with_last_only(oci: Path, dst: Path) -> Path:
    shutil.copytree(oci / EV, dst / EV)
    runs = sorted((dst / EV / "runs").iterdir())
    for r in runs[:-1]:
        shutil.rmtree(r)
    return dst


# ---------------------------------------------------------------- 저장 칸에 넣는 행


def test_save_rows_leave_out_values_that_would_conflict(env):
    root = env["root"]
    odd = {"d20261221": {"pred": 180}, "d20261222": {"pred": 180}}
    oci_run(env, "2026-12-23T08:42:00", BASE, **odd)
    rows = dec_bars(root, BASE)
    rows[-2] = (*rows[-2][:4], rows[-2][4] - 80)  # 12/21 시세 표가 조정값
    put_rows(root, rows, "2026-12-22T07:00:00Z")
    s = state(env, "2026-12-23T08:50:00")
    assert s["needed_evidence"] == ["2026-12-21", BASE]
    assert [r["day"] for r in s["evidence_rows"]["rows"]] == [BASE]
    p = s["price"]
    assert (p["state"], p["save"], p["differs"]) == ("review", "ready", ["2026-12-21"])


def test_known_prices_for_the_older_panel(env):
    """이전 고정 가격 방식의 저장 칸이 다른 값을 미리 알리는 데 쓰는 칸 — 받은 날만."""
    oci_run(env, "2026-12-23T08:42:00", BASE, closes={"2026-12-21": 83100.0})
    k = state(env, "2026-12-23T08:50:00")["price"]["known"]
    assert k[BASE] == {"ohlc": [[83100, 83500, 82700, 83200]], "closes": []}
    assert k["2026-12-21"]["closes"] == [83100]
    assert "2026-10-28" not in k and "2026-12-19" not in k


def test_known_prices_keep_a_day_with_only_the_official_close(env):
    root, oci = env["root"], env["root"] / "_oci"
    rows = rows_through(root, "2026-12-21")  # 키움 12/22 행은 아직 없음
    collect(oci, "2026-12-23T08:42:00", Kiwoom(body(rows)), closes={BASE: 83200.0})
    pull(root, oci, "2026-12-23T08:42:00")
    k = state(env, "2026-12-23T08:50:00")["price"]["known"]
    assert k[BASE] == {"ohlc": [], "closes": [83200]}


def test_row_with_impossible_prices_is_not_offered_for_saving(env):
    """키움도 이 기기 시세도 종가 > 고가 — 저장해도 읽히지 않으므로 저장 칸에 넣지 않는다."""
    bad = [83100, 83150, 82700, 83200]
    oci_run(env, "2026-12-23T08:42:00", BASE, d20261222={"bar": bad, "pred": 100})
    rows = dec_bars(env["root"], BASE)
    rows[-1] = (rows[-1][0], *bad)
    put_rows(env["root"], rows, "2026-12-22T07:00:00Z")
    s = state(env, "2026-12-23T08:50:00")
    assert (s["price"]["state"], s["price"]["save"]) == ("review", "differs")
    assert BASE not in [r["day"] for r in s["evidence_rows"]["rows"]]


def test_save_not_offered_when_base_row_differs(env):
    oci_run(env, "2026-12-23T08:42:00", BASE, d20261222={"pred": 180})
    rows = dec_bars(env["root"], BASE)
    rows[-1] = (*rows[-1][:4], rows[-1][4] - 80)
    put_rows(env["root"], rows, "2026-12-22T07:00:00Z")
    p = state(env, "2026-12-23T08:50:00")["price"]
    assert (p["state"], p["save"], p["differs"]) == ("review", "differs", [BASE])


# ---------------------------------------------------------------- 기록 칸 손상


def test_tampered_oci_fields_are_unread(env):
    root = env["root"]
    oci_run(env, "2026-12-23T08:42:00", BASE)
    b = A8.plan_body(
        state(env, "2026-12-23T08:50:00"), s=setting("5", "10", "1", "open")
    )
    post(env, "/grid-compare/plans", b)
    p = root / R.PLAN_DIR / f"{b['request_id']}.json"
    keep = p.read_text()

    def spoil(fn):
        rec = json.loads(keep)
        fn(rec["base_evidence"])
        p.write_text(A8.resealed(rec))
        s = get(env, "/grid-compare/state")
        return s["plans"] == [] and len(s["unread"]) == 1

    assert spoil(lambda e: e.update(source="다른 출처"))
    assert spoil(lambda e: e.update(run_id="x"))
    assert spoil(lambda e: e.update(ledger="zz"))
    assert spoil(lambda e: e.pop("run_id"))
    assert spoil(lambda e: e.update(more=1))
    assert spoil(lambda e: e.update(ohlc=[1, 2, 1, 2]))
    assert spoil(lambda e: e.update(fetched_at="2026-12-22"))
    assert not spoil(lambda e: None)


def test_saved_days_need_a_daily_price_source(env):
    """10/29 이후를 쓴 기록 — 분배락 확인 범위만 있고 가격 출처(직접 확인 · 키움)가 없으면 읽지 않음."""
    from app.grid_compare import actions
    from app.grid_compare import record_fields as RF

    oci_run(env, "2026-12-26T08:42:00", "2026-12-24")
    ctx = V.Context.load(env["root"], kst("2026-12-26T10:00:00"))
    days = ["2026-12-23", "2026-12-24"]
    good = actions._board_evidence(ctx.board, days)
    assert RF.board_ev(good, days) == good
    span = {
        "name": BS.SRC_RANGE,
        "from": "2026-12-01",
        "through": "2026-12-24",
        "ex_dates": [],
    }
    keep = [x for x in good["sources"] if x["name"] not in BS.SRC_DAILY]
    with pytest.raises(RF.RecordError, match="쓴 날짜의 출처"):
        RF.board_ev(dict(good, sources=[*keep, span]), days)


GOOD_SRC = {
    "name": BS.SRC_OCI,
    "schema": LG.SCHEMA,
    "ledger": "a" * 64,
    "rows": 3,
    "spans": [
        {
            "from": "2026-10-30",
            "through": "2026-11-30",
            "ex_dates": ["2026-11-27", "2026-11-30"],
            "guess": ["2026-11-27"],
        },
        {"from": "2026-12-02", "through": "2026-12-04", "ex_dates": [], "guess": []},
    ],
}


@pytest.mark.parametrize(
    "fn",
    [
        lambda x: x.update(schema="v0"),
        lambda x: x.update(ledger="a"),
        lambda x: x.update(rows=-1),
        lambda x: x.update(spans=None),
        lambda x: x.update(more=1),
        lambda x: x["spans"].reverse(),
        lambda x: x["spans"][1].update({"from": "2026-11-30"}),
        lambda x: x["spans"][0].update({"from": "2026-10-28"}),
        lambda x: x["spans"][0].update(ex_dates=["2026-12-01"], guess=[]),
        lambda x: x["spans"].append(None),
        lambda x: x["spans"][0].pop("guess"),
        lambda x: x["spans"][0].update(guess="2026-11-27"),
        lambda x: x["spans"][0].update(guess=["2026-11-20"]),
        lambda x: x["spans"][0].update(guess=["2026-11-27", "2026-11-27"]),
        lambda x: x["spans"][0].update(guess=["2026-11-30", "2026-11-27"]),
    ],
)
def test_oci_source_block_shape(fn):
    from app.grid_compare import record_fields as RF

    ok = json.loads(json.dumps(GOOD_SRC))
    assert [s[0] for s in RF.ex_spans([ok])] == ["2026-10-30", "2026-12-02"]
    fn(ok)
    with pytest.raises(RF.RecordError):
        RF.ex_spans([ok])
