"""POC8-08 — API · 저장 흐름(비교와 선택 보관 → 모의 시작 → 결과 보관).

같은 번호 · 시각 경계 · 엄격 읽기(PLAN §6-2 · §7 · §8 · §10 AC2 · AC4).

임시 저장소 + 라우터만 붙인 앱 + TestClient. 라이브 `state/` 쓰기 0(conftest 가드).
"""

from __future__ import annotations

import hashlib
import json
import secrets
from datetime import date, time, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import api_forward_record as FR
from app import api_grid_compare as API
from app.grid_compare import records as R
from app.range_paper import availability as AV
from tests._poc8_08_fixture import add_evidence, kst, make_root, setting, tree
from tests._poc7_17_support import put_rows

T0 = kst("2026-12-23T10:00:00")
A = setting("5", "10", "1", "open")
B = setting("5", "10", "2", "open")
Q = {
    "budget": "10000000",
    "first": "2026-10-30",
    "last": "2026-12-04",
    **{f"a_{k}": v for k, v in A.items()},
    **{f"b_{k}": v for k, v in B.items()},
}


@pytest.fixture
def env(tmp_path, monkeypatch):
    root = make_root(tmp_path)
    clock = {"t": T0, "seq": []}

    def now():
        return clock["seq"].pop(0) if clock["seq"] else clock["t"]

    monkeypatch.setattr(API, "_root", lambda: root)
    monkeypatch.setattr(API, "_now", now)
    monkeypatch.setattr(FR, "LOOPBACK_CLIENTS", {"testclient"})
    monkeypatch.setattr(FR, "_bundle_running", lambda: False)
    app = FastAPI()
    app.include_router(API.router)
    return {
        "root": root,
        "clock": clock,
        "c": TestClient(app, base_url="http://127.0.0.1:8000"),
    }


H = {"Origin": "http://localhost:3000", "Content-Type": "application/json"}


def rid() -> str:
    return secrets.token_hex(16)


def get(env, path, **q):
    r = env["c"].get(path, params=q)
    assert r.status_code == 200
    return r.json()


def post(env, path, body):
    r = env["c"].post(path, content=json.dumps(body), headers=H)
    assert r.status_code == 200, r.text
    return r.json()


def files(root: Path, folder: Path) -> list[str]:
    d = root / folder
    return sorted(p.name for p in d.iterdir()) if d.is_dir() else []


def compared(env, **over):
    q = dict(Q, **over)
    res = get(env, "/grid-compare/compare", **q)
    assert res.get("blocked") == "", res
    return res


def comp_body(res, choice="A", reason="", request_id=None, **over):
    body = {
        "request_id": request_id or rid(),
        "budget": "10000000",
        "a": A,
        "b": B,
        "first": "2026-10-30",
        "last": "2026-12-04",
        "choice": choice,
        "reason": reason,
        "fingerprint": res["result"]["fingerprint"],
        "board_id": res["board_id"],
    }
    body.update(over)
    return body


def december(root: Path, through: str, *, fetched: str, recorded: str) -> None:
    """12/7 ~ `through` 거래일의 원가격 근거(합성 값 · 분배락 없음 확인)."""
    rows, d, price = [], date(2026, 12, 7), 82000
    cal = set(
        (root / "state/market_meta/krx_trading_days_2026.csv").read_text().split()
    )
    while d.isoformat() <= through:
        if f"{d.isoformat()},USER_CONFIRMED" in cal:
            rows.append([d.isoformat(), price, price + 400, price - 400, price + 100])
            price += 100
        d += timedelta(days=1)
    add_evidence(
        root,
        "e" * 32,
        rows,
        fetched_at=fetched,
        recorded_at=recorded,
        ex={"from": "2026-12-07", "through": through, "ex_dates": []},
    )


def obs_body(pid: str, v: dict, **kw) -> dict:
    """[결과 보관] 요청 본문 — 화면이 받은 계획 보기 응답 `v` 그대로(칸을 바꿀 때만 `kw`)."""
    body = {
        "request_id": rid(),
        "plan": pid,
        "end_day": v["result"]["last"],
        "fingerprint": v["result"]["fingerprint"],
        "board_id": v["board_id"],
        "seen_at": v["now"],
    }
    return {**body, **kw}


def resealed(rec: dict) -> str:
    """손상 기록의 내용 해시를 시험 쪽에서 다시 맞춘다(해시 말고 값 대조가 잡는지 보려고 · 독립 계산)."""

    def dump(x: dict) -> str:
        return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    body = {k: v for k, v in rec.items() if k != "content_sha256"}
    body["content_sha256"] = hashlib.sha256(dump(body).encode("utf-8")).hexdigest()
    return dump(body) + "\n"


# ---------------------------------------------------------------- 읽기


def test_state_and_compare_write_nothing(env):
    before = tree(env["root"])
    s = get(env, "/grid-compare/state")
    assert s["segments"][0]["first"] == "2026-10-30" and s["segments"][1]["days"] == 59
    assert s["forward"]["base_day"] == "2026-12-22" and not s["forward"]["base_ok"]
    assert "가격 근거 저장" in s["forward"]["blocked"]
    res = compared(env)
    assert res["result"]["rows"]["a_grid"]["pnl"] == "130935.15"
    assert tree(env["root"]) == before


def test_compare_input_errors_by_field(env):
    r = get(
        env,
        "/grid-compare/compare",
        **dict(Q, budget="0", a_levels="11", b_entry="", first="2026-10-31"),
    )
    assert r["fields"] == {
        "budget": "양의 정수 원",
        "a_levels": "1 ~ 10",
        "b_entry": "첫 진입 방식을 골라 주세요",
        "first": "거래일이 아님 — 가까운 거래일: 2026-10-30 · 2026-11-02",
    }


def test_all_bad_fields_of_one_setting_are_shown_together(env):
    r = get(
        env,
        "/grid-compare/steps",
        budget="",
        gap_pct="0",
        levels="12",
        first_weight="-1",
        entry="x",
    )
    assert r["fields"] == {
        "budget": "값이 비어 있음",
        "gap_pct": "0 보다 크고 100 보다 작게",
        "levels": "1 ~ 10",
        "first_weight": "0 보다 크게",
        "entry": "첫 진입 방식을 골라 주세요",
    }


def test_blocked_period_shows_possible_segments(env):
    r = get(
        env, "/grid-compare/compare", **dict(Q, first="2026-07-28", last="2026-08-05")
    )
    assert r["blocked"] == "2026-07-30 분배락일"
    assert [s["first"] for s in r["possible"]] == ["2026-07-31", "2026-04-30"]


def test_steps_for_compare_base_and_forward_block(env):
    r = get(
        env,
        "/grid-compare/steps",
        budget="1000000",
        gap_pct="5",
        levels="10",
        first_weight="0.5",
        entry="open",
        first="2026-10-30",
    )
    assert r["base_day"] == "2026-10-29" and r["rows"][0]["state"] == "1주 부족"
    r = get(
        env,
        "/grid-compare/steps",
        budget="1000000",
        gap_pct="5",
        levels="10",
        first_weight="1",
        entry="open",
    )
    assert "가격 근거 저장" in r["blocked"]


# ---------------------------------------------------------------- 비교와 선택 보관


def test_save_comparison_roundtrip_and_same_number(env):
    root = env["root"]
    res = compared(env)
    body = comp_body(res, reason="")
    out = post(env, "/grid-compare/comparisons", body)
    assert (
        out["outcome"] == "recorded" and "모의는 시작하지 않았습니다" in out["message"]
    )
    rec = json.loads((root / R.COMP_DIR / f"{body['request_id']}.json").read_text())
    assert (
        rec["reason"] == ""
        and rec["choice"] == "A"
        and rec["kind"] == "개인 비교(회고)"
    )
    assert (
        rec["rows"][0] == ["2026-10-30", *rec["rows"][0][1:]]
        and rec["base_close"] == 94465
    )
    assert rec["board"]["board_id"] == res["board_id"] and rec["schedule"]["version"]
    assert out["state"]["comparisons"][0]["request_id"] == body["request_id"]
    again = post(env, "/grid-compare/comparisons", body)
    assert again["outcome"] == "already"
    clash = post(env, "/grid-compare/comparisons", dict(body, choice="B"))
    assert clash["code"] == "ID_CONFLICT"
    assert files(root, R.COMP_DIR) == [f"{body['request_id']}.json"]


def test_saved_comparison_reopens_from_its_own_rows(env):
    res = compared(env)
    body = comp_body(res, choice="both_hold", reason="둘 다 낙폭이 큼")
    post(env, "/grid-compare/comparisons", body)
    december(
        env["root"],
        "2026-12-08",
        fetched="2026-12-08T07:00:00Z",
        recorded="2026-12-08T16:30:00+09:00",
    )
    got = get(env, "/grid-compare/compare", id=body["request_id"])
    assert got["blocked"] == "" and got["board_id"] == res["board_id"]
    assert got["board_now"] != res["board_id"]
    assert got["result"]["fingerprint"] == res["result"]["fingerprint"]
    assert got["result"]["detail"] == res["result"]["detail"]
    assert got["saved"]["choice_text"] == "둘 다 보류"
    assert got["saved"]["reason"] == "둘 다 낙폭이 큼"
    assert got["kiwoom_used"] is False and got["kiwoom_range"] is None
    assert files(env["root"], R.COMP_DIR) == [f"{body['request_id']}.json"]


def test_saved_comparison_reopen_errors(env):
    assert "형식" in get(env, "/grid-compare/compare", id="xyz")["input_error"]
    assert "찾지 못함" in get(env, "/grid-compare/compare", id="a" * 32)["input_error"]
    res = compared(env)
    body = comp_body(res)
    post(env, "/grid-compare/comparisons", body)
    p = env["root"] / R.COMP_DIR / f"{body['request_id']}.json"
    rec = json.loads(p.read_text())
    rec["rows"][3][4] += 5
    p.write_text(json.dumps(rec, ensure_ascii=False))
    out = get(env, "/grid-compare/compare", id=body["request_id"])
    assert "읽지 못함" in out["input_error"] and "result" not in out


def test_compare_shows_kiwoom_range_used(env):
    res = compared(env, first="2026-09-01", last="2026-10-28")
    assert res["kiwoom_used"] is True
    assert res["kiwoom_range"] == ["2026-09-22", "2026-10-28"]
    assert res["segment"]["first"] == "2026-07-31" and res["segment"]["days"] == 59


def test_fingerprint_mismatch_is_not_saved(env):
    res = compared(env)
    out = post(env, "/grid-compare/comparisons", comp_body(res, fingerprint="0" * 64))
    assert out["code"] == "STALE_RESULT" and files(env["root"], R.COMP_DIR) == []


def test_board_change_after_view_is_stale(env):
    res = compared(env)
    december(
        env["root"],
        "2026-12-08",
        fetched="2026-12-08T07:00:00Z",
        recorded="2026-12-08T16:30:00+09:00",
    )
    out = post(env, "/grid-compare/comparisons", comp_body(res))
    assert out["code"] == "STALE_VIEW" and files(env["root"], R.COMP_DIR) == []


def test_bundle_running_refuses_new_save(env, monkeypatch):
    res = compared(env)
    monkeypatch.setattr(FR, "_bundle_running", lambda: True)
    out = post(env, "/grid-compare/comparisons", comp_body(res))
    assert out["outcome"] == "refused" and files(env["root"], R.COMP_DIR) == []


def test_blocked_window_is_not_complete(env):
    res = compared(env)
    out = post(
        env,
        "/grid-compare/comparisons",
        comp_body(res, first="2026-07-28", last="2026-08-05"),
    )
    assert out["code"] == "NOT_COMPLETE"


@pytest.mark.parametrize("what", ["result", "fingerprint"])
def test_tampered_comparison_is_counted_unread(env, what):
    """결과 칸 또는 지문 칸 하나만 바꿔도(내용 해시까지 맞춰도) 다시 계산한 값과 달라 읽지 않음으로 센다."""
    res = compared(env)
    body = comp_body(res)
    post(env, "/grid-compare/comparisons", body)
    p = env["root"] / R.COMP_DIR / f"{body['request_id']}.json"
    rec = json.loads(p.read_text())
    if what == "result":
        rec["result"]["rows"]["a_grid"]["pnl"] = "999999"
    else:
        rec["fingerprint"] = "0" * len(rec["fingerprint"])
    p.write_text(resealed(rec))
    s = get(env, "/grid-compare/state")
    assert (
        s["comparisons"] == []
        and len(s["unread"]) == 1
        and "다시 계산한 결과" in s["unread"][0]["why"]
    )


@pytest.mark.parametrize("seal", [False, True])
def test_tampered_row_is_counted_unread(env, seal):
    res = compared(env)
    body = comp_body(res)
    post(env, "/grid-compare/comparisons", body)
    p = env["root"] / R.COMP_DIR / f"{body['request_id']}.json"
    rec = json.loads(p.read_text())
    rec["rows"][3][4] += 5
    p.write_text(resealed(rec) if seal else json.dumps(rec, ensure_ascii=False))
    s = get(env, "/grid-compare/state")
    assert s["comparisons"] == [] and len(s["unread"]) == 1
    if not seal:
        assert "기록 내용 해시가 다름" in s["unread"][0]["why"]


def _named(rec: dict, name: str) -> list[dict]:
    return [x for x in rec["board"]["sources"] if x["name"] == name]


@pytest.mark.parametrize(
    "field,change",
    [
        ("board", lambda r: r["board"]["kiwoom"].update(used_days=99)),
        ("board", lambda r: r["board"].update(board_id="z" * 16)),
        ("board", lambda r: r["board"].update(ex_dates=[r["first"]])),
        ("board", lambda r: [x.pop("ex_check") for x in _named(r, "가격 근거 기록")]),
        (
            "board",
            lambda r: [
                x.update(through="2026-11-30") for x in _named(r, "분배락 확인 범위")
            ],
        ),
        (
            "board",
            lambda r: [
                x.update(ex_dates=["2026-11-03"]) for x in _named(r, "분배락 확인 범위")
            ],
        ),
        ("schedule", lambda r: r["schedule"].update(version="다른 판")),
        ("schedule", lambda r: r["schedule"]["files"].append({"path": "x"})),
        ("schedule", lambda r: r["schedule"]["files"][0].update(sha256="z" * 64)),
        ("base_day", lambda r: r.update(base_day="2026-W44-4")),
        ("first", lambda r: r.update(first="2026-W45-1")),
    ],
)
def test_tampered_evidence_fields_are_unread_even_resealed(env, field, change):
    """다시 계산할 수 없는 칸(가격판 · 일정 근거 · 기준일 · 날짜 모양)도 해시를 맞춘 손상까지 읽지 않음."""
    res = compared(env)
    body = comp_body(res)
    post(env, "/grid-compare/comparisons", body)
    p = env["root"] / R.COMP_DIR / f"{body['request_id']}.json"
    rec = json.loads(p.read_text())
    change(rec)
    p.write_text(resealed(rec))
    s = get(env, "/grid-compare/state")
    assert s["comparisons"] == [] and len(s["unread"]) == 1, field


def test_digest_only_change_is_unread(env):
    """값은 그대로 두고 내용 해시 칸만 바꿔도 읽지 않음."""
    res = compared(env)
    body = comp_body(res)
    post(env, "/grid-compare/comparisons", body)
    p = env["root"] / R.COMP_DIR / f"{body['request_id']}.json"
    rec = json.loads(p.read_text())
    rec["reason"] = rec["reason"] + " "
    p.write_text(json.dumps(rec, ensure_ascii=False))
    s = get(env, "/grid-compare/state")
    assert s["comparisons"] == [] and "기록 내용 해시가 다름" in s["unread"][0]["why"]


@pytest.mark.parametrize("where", ["research", "folder"])
def test_symlinked_record_folder_is_rejected_before_write(env, tmp_path_factory, where):
    root = env["root"]
    res = compared(env)
    target = tmp_path_factory.mktemp("elsewhere")
    link = root / (R.RESEARCH if where == "research" else R.COMP_DIR)
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(target, target_is_directory=True)
    out = post(env, "/grid-compare/comparisons", comp_body(res))
    assert out["code"] == "BAD_PATH" and list(target.rglob("*")) == []


def test_broken_symlink_record_file_is_rejected(env, tmp_path_factory):
    root = env["root"]
    res = compared(env)
    body = comp_body(res)
    d = root / R.COMP_DIR
    d.mkdir(parents=True)
    ghost = tmp_path_factory.mktemp("g") / "x.json"
    (d / f"{body['request_id']}.json").symlink_to(ghost)
    out = post(env, "/grid-compare/comparisons", body)
    assert out["code"] == "RECORD_BROKEN" and not ghost.exists()


# ---------------------------------------------------------------- 모의 시작


def plan_body(
    seen,
    *,
    source=None,
    budget="10000000",
    s=None,
    change="",
    request_id=None,
    copied=None,
):
    return {
        "request_id": request_id or rid(),
        "budget": budget,
        "setting": s or A,
        "source": source,
        "change_reason": change,
        "copied_from": copied,
        "seen_board": seen["board_id"],
        "seen_base_day": seen["forward"]["base_day"],
    }


def saved_comparison(env, choice="A", reason="첫 회차를 늘리지 않음"):
    res = compared(env)
    body = comp_body(res, choice=choice, reason=reason)
    assert post(env, "/grid-compare/comparisons", body)["outcome"] == "recorded"
    return body["request_id"]


def test_plan_needs_base_close_evidence(env):
    s = get(env, "/grid-compare/state")
    out = post(env, "/grid-compare/plans", plan_body(s))
    assert out["code"] == "NO_BASE" and files(env["root"], R.PLAN_DIR) == []


def test_plan_bad_fields_are_shown_together(env):
    s = get(env, "/grid-compare/state")
    bad = {"gap_pct": "100", "levels": "0", "first_weight": "1", "entry": ""}
    out = post(env, "/grid-compare/plans", plan_body(s, budget="0", s=bad))
    assert out["code"] == "BAD_INPUT" and out["fields"] == {
        "budget": "양의 정수 원",
        "gap_pct": "0 보다 크고 100 보다 작게",
        "levels": "1 ~ 10",
        "entry": "첫 진입 방식을 골라 주세요",
    }
    assert files(env["root"], R.PLAN_DIR) == []


def test_plan_from_comparison_records_source_and_server_diff(env):
    root = env["root"]
    cid = saved_comparison(env)
    december(
        root,
        "2026-12-22",
        fetched="2026-12-22T07:00:00Z",
        recorded="2026-12-22T16:30:00+09:00",
    )
    s = get(env, "/grid-compare/state")
    assert s["forward"]["base_ok"] and s["forward"]["base_close"] == 83200
    body = plan_body(
        s,
        source={"comparison": cid, "side": "A"},
        budget="5000000",
        s=setting("5", "10", "2", "open"),
        change="예산 줄임",
    )
    body["diff"] = []  # 화면이 보낸 목록은 믿지 않음(모델에 없는 칸 · 버려짐)
    out = post(env, "/grid-compare/plans", body)
    assert (
        out["outcome"] == "recorded" and "12/24 09:00 시가부터 적용" in out["message"]
    )
    rec = json.loads((root / R.PLAN_DIR / f"{body['request_id']}.json").read_text())
    assert rec["diff"] == [
        {"field": "budget", "before": 10000000, "after": 5000000},
        {"field": "first_weight", "before": "1.00", "after": "2.00"},
    ]
    assert rec["source"]["setting"] == {
        "gap_pct": "5.00",
        "levels": 10,
        "first_weight": "1.00",
        "entry": "open",
    }
    assert (
        rec["choice"] == "A"
        and rec["reason"] == "첫 회차를 늘리지 않음"
        and rec["change_reason"] == "예산 줄임"
    )
    assert (rec["base_day"], rec["start_day"], rec["start_open_at"]) == (
        "2026-12-22",
        "2026-12-24",
        "2026-12-24T09:00:00+09:00",
    )
    assert post(env, "/grid-compare/plans", body)["outcome"] == "already"
    assert (
        post(env, "/grid-compare/plans", dict(body, budget="6000000"))["code"]
        == "ID_CONFLICT"
    )


def test_same_conditions_have_no_diff(env):
    root = env["root"]
    cid = saved_comparison(env)
    december(
        root,
        "2026-12-22",
        fetched="2026-12-22T07:00:00Z",
        recorded="2026-12-22T16:30:00+09:00",
    )
    s = get(env, "/grid-compare/state")
    body = plan_body(s, source={"comparison": cid, "side": "A"})
    assert post(env, "/grid-compare/plans", body)["outcome"] == "recorded"
    assert (
        json.loads((root / R.PLAN_DIR / f"{body['request_id']}.json").read_text())[
            "diff"
        ]
        == []
    )


@pytest.mark.parametrize("choice", ["B", "both_hold", "undecided"])
def test_plan_side_must_match_comparison_choice(env, choice):
    cid = saved_comparison(env, choice=choice)
    december(
        env["root"],
        "2026-12-22",
        fetched="2026-12-22T07:00:00Z",
        recorded="2026-12-22T16:30:00+09:00",
    )
    s = get(env, "/grid-compare/state")
    out = post(
        env,
        "/grid-compare/plans",
        plan_body(s, source={"comparison": cid, "side": "A"}),
    )
    assert out["code"] == "CHOICE_MISMATCH" and files(env["root"], R.PLAN_DIR) == []


@pytest.mark.parametrize(
    "confirm,start",
    [
        ("2026-12-23T08:59:59", "2026-12-23T09:00:00+09:00"),
        ("2026-12-23T09:00:00", "2026-12-24T09:00:00+09:00"),
    ],
)
def test_open_boundary_uses_time_measured_right_before_write(env, confirm, start):
    root = env["root"]
    december(
        root,
        "2026-12-22",
        fetched="2026-12-22T07:00:00Z",
        recorded="2026-12-22T16:30:00+09:00",
    )
    env["clock"]["t"] = kst("2026-12-23T08:00:00")
    s = get(env, "/grid-compare/state")
    body = plan_body(s)
    # 새 저장: Context 시각 → 확정 시각(쓰기 직전) → 저장 시각(쓰기 끝 · 09:00:01)
    env["clock"]["seq"] = [
        kst("2026-12-23T08:00:00"),
        kst(confirm),
        kst("2026-12-23T09:00:01"),
    ]
    out = post(env, "/grid-compare/plans", body)
    assert out["outcome"] == "recorded"
    rec = json.loads((root / R.PLAN_DIR / f"{body['request_id']}.json").read_text())
    assert rec["start_open_at"] == start


def test_close_boundary_base_changed_during_review(env):
    root = env["root"]
    december(
        root,
        "2026-12-22",
        fetched="2026-12-22T07:00:00Z",
        recorded="2026-12-22T16:30:00+09:00",
    )
    env["clock"]["t"] = kst("2026-12-23T15:29:00")
    s = get(env, "/grid-compare/state")
    env["clock"]["seq"] = [kst("2026-12-23T15:29:59"), kst("2026-12-23T15:30:00")]
    out = post(env, "/grid-compare/plans", plan_body(s))
    assert out["code"] == "BASE_CHANGED" and "2026-12-23" in out["message"]
    assert files(root, R.PLAN_DIR) == []


@pytest.mark.parametrize(
    "key,value,code",
    [
        ("seen_board", "다른 가격판", "STALE_VIEW"),
        ("seen_base_day", "2026-12-21", "BASE_CHANGED"),
    ],
)
def test_plan_checks_what_the_page_saw_before_anything(env, key, value, code):
    """화면이 본 가격판 · 기준일이 지금과 다르면 근거가 있어도 시작하지 않는다(서버가 대조)."""
    root = env["root"]
    december(
        root,
        "2026-12-22",
        fetched="2026-12-22T07:00:00Z",
        recorded="2026-12-22T16:30:00+09:00",
    )
    s = get(env, "/grid-compare/state")
    body = plan_body(s)
    body[key] = value
    out = post(env, "/grid-compare/plans", body)
    assert out["code"] == code and files(root, R.PLAN_DIR) == []
    ok = post(env, "/grid-compare/plans", plan_body(s))
    assert ok["outcome"] == "recorded"  # 같은 상태 · 바른 값이면 시작됨


def test_unconfirmed_next_session_blocks_only_new_plan(env):
    root = env["root"]
    cid = saved_comparison(env)
    december(
        root,
        "2026-12-30",
        fetched="2026-12-30T07:00:00Z",
        recorded="2026-12-30T16:30:00+09:00",
    )
    env["clock"]["t"] = kst("2027-01-04T10:00:00")
    s = get(env, "/grid-compare/state")
    assert (
        s["forward"]["base_day"] == "2026-12-30"
        and "2027-01-05" in s["forward"]["blocked"]
    )
    out = post(env, "/grid-compare/plans", plan_body(s))
    assert out["code"] == "NO_SESSION" and files(root, R.PLAN_DIR) == []
    # 지난 기간 비교 · 기존 기록 열기는 막지 않음
    assert compared(env)["result"]["rows"]["a_grid"]["pnl"] == "130935.15"
    assert s["comparisons"][0]["request_id"] == cid


def test_year_end_start_is_jan_4_10am(env):
    root = env["root"]
    december(
        root,
        "2026-12-30",
        fetched="2026-12-30T07:00:00Z",
        recorded="2026-12-30T16:30:00+09:00",
    )
    env["clock"]["t"] = kst("2026-12-31T12:00:00")
    s = get(env, "/grid-compare/state")
    assert (s["forward"]["base_day"], s["forward"]["next_open_at"]) == (
        "2026-12-30",
        "2027-01-04T10:00:00+09:00",
    )
    body = plan_body(s)
    assert post(env, "/grid-compare/plans", body)["outcome"] == "recorded"
    rec = json.loads((root / R.PLAN_DIR / f"{body['request_id']}.json").read_text())
    assert rec["start_open_at"] == "2027-01-04T10:00:00+09:00"


# ---------------------------------------------------------------- 평가 · 결과 보관


def started(env):
    root = env["root"]
    december(
        root,
        "2026-12-22",
        fetched="2026-12-22T07:00:00Z",
        recorded="2026-12-22T16:30:00+09:00",
    )
    s = get(env, "/grid-compare/state")
    body = plan_body(s)
    assert post(env, "/grid-compare/plans", body)["outcome"] == "recorded"
    return body["request_id"]


def test_waiting_plan_and_observation_without_days(env):
    pid = started(env)
    v = get(env, "/grid-compare/plan", id=pid)
    assert v["waiting"] and v["result"]["rows"] is None
    body = obs_body(pid, v, end_day=None)
    assert post(env, "/grid-compare/observations", body)["outcome"] == "recorded"


def test_plan_evaluates_from_start_and_observation_keeps_stored_values(env):
    root = env["root"]
    pid = started(env)
    rec = json.loads((root / R.PLAN_DIR / f"{pid}.json").read_text())
    # 12/24 · 12/28 근거만 추가 — 시작 전 거래일 12/23 근거가 없어 평가하지 않음(설계 §7 · 기준일 이후 시작 전 거래일 확인)
    add_evidence(
        root,
        "f" * 32,
        [
            ["2026-12-24", 84200, 84500, 79000, 80000],
            ["2026-12-28", 80000, 81000, 79500, 80500],
        ],
        fetched_at="2026-12-28T07:00:00Z",
        recorded_at="2026-12-28T16:30:00+09:00",
        ex={"from": "2026-12-23", "through": "2026-12-28", "ex_dates": []},
    )
    env["clock"]["t"] = kst("2026-12-28T17:00:00")
    v = get(env, "/grid-compare/plan", id=pid)
    assert v["result"]["first"] is None and v["stop_kind"] == "need"
    assert v["stop"].startswith("시작 전 거래일 2026-12-23") and not v["waiting"]
    # 12/23 근거를 저장하면 같은 시작점에서 평가
    add_evidence(
        root,
        "a" * 32,
        [["2026-12-23", 83300, 84300, 83000, 84200]],
        fetched_at="2026-12-23T07:00:00Z",
        recorded_at="2026-12-23T16:30:00+09:00",
        ex={"from": "2026-12-23", "through": "2026-12-23", "ex_dates": []},
    )
    v = get(env, "/grid-compare/plan", id=pid)
    assert v["stop"] == "" and v["stop_kind"] == ""
    assert v["result"]["first"] == "2026-12-24" and v["result"]["last"] == "2026-12-28"
    assert rec["start_day"] == "2026-12-24"
    body = obs_body(pid, v, end_day="2026-12-28")
    assert post(env, "/grid-compare/observations", body)["outcome"] == "recorded"
    assert post(env, "/grid-compare/observations", body)["outcome"] == "already"
    # 같은 날 두 번 읽어도 같은 체결
    v2 = get(env, "/grid-compare/plan", id=pid)
    assert v2["result"]["fingerprint"] == v["result"]["fingerprint"]
    o = v2["observations"][0]
    assert o["stored"] == o["again"] and o["again_at"] and o["saved_at"]
    # 보관한 관찰의 지문 칸만 바꾸면 읽지 않음으로 센다
    op = root / R.OBS_DIR / f"{body['request_id']}.json"
    orec = json.loads(op.read_text())
    orec["fingerprint"] = "0" * len(orec["fingerprint"])
    op.write_text(resealed(orec))
    v3 = get(env, "/grid-compare/plan", id=pid)
    assert v3["observations"] == [] and len(v3["unread"]) == 1
    assert "다시 계산한 결과" in v3["unread"][0]["why"]


def test_week_date_is_a_field_error_and_writes_nothing(env):
    """주 날짜(`2026-W44-5`) 같은 다른 ISO 꼴은 날짜 형식 오류 — 비교 · 보관 모두 쓰지 않음."""
    r = get(env, "/grid-compare/compare", **dict(Q, first="2026-W44-5"))
    assert r["fields"]["first"] == "날짜 형식이 아님"
    res = compared(env)
    out = post(env, "/grid-compare/comparisons", comp_body(res, first="2026-W44-5"))
    assert out["outcome"] == "invalid" and out["fields"]["first"] == "날짜 형식이 아님"
    assert files(env["root"], R.COMP_DIR) == []


def test_huge_exponent_number_is_a_field_message(env):
    r = get(env, "/grid-compare/compare", **dict(Q, a_gap_pct="1E+30"))
    assert r["fields"]["a_gap_pct"] == "숫자가 아님"


def test_gap_day_ex_date_blocks_plan(env):
    """시작 전 거래일(12/23)이 분배락이면 기준 종가가 이어지지 않아 평가하지 않음(근거를 더 저장해도 같음)."""
    root = env["root"]
    pid = started(env)
    add_evidence(
        root,
        "b" * 32,
        [
            ["2026-12-23", 83300, 84300, 83000, 84200],
            ["2026-12-24", 84200, 84500, 79000, 80000],
        ],
        fetched_at="2026-12-24T07:00:00Z",
        recorded_at="2026-12-24T16:30:00+09:00",
        ex={"from": "2026-12-23", "through": "2026-12-24", "ex_dates": ["2026-12-23"]},
    )
    env["clock"]["t"] = kst("2026-12-24T17:00:00")
    v = get(env, "/grid-compare/plan", id=pid)
    assert v["stop_kind"] == "blocked" and v["result"]["first"] is None
    assert v["stop"].startswith("시작 전 거래일 2026-12-23")
    assert "이어지지 않아 평가하지 않음" in v["stop"] and not v["waiting"]


def test_plan_rows_checks_base_and_stops_at_unconfirmed_day(env):
    from app.grid_compare import basis as BS
    from app.grid_compare.schedule import Schedule
    from app.grid_compare import planning as P

    root = env["root"]
    december(
        root,
        "2026-12-22",
        fetched="2026-12-22T07:00:00Z",
        recorded="2026-12-22T16:30:00+09:00",
    )
    b = BS.build(root, kst("2026-12-23T10:00:00"), Schedule.load(root))
    close = b.days["2026-12-18"].ohlc[3]
    rows, stop, kind = P.plan_rows(b, "2026-12-18", close, "2026-12-21")
    assert [d for d, _ in rows] == ["2026-12-21", "2026-12-22"] and (stop, kind) == (
        "",
        "",
    )
    # 판 끝 뒤 첫 미확인 날 → 그 앞 날까지 평가 · 일정 확인 필요
    rows, stop, kind = P.plan_rows(
        b, "2026-12-18", close, "2026-12-21", unknown="2026-12-23"
    )
    assert len(rows) == 2 and kind == P.STOP_SCHEDULE
    assert stop.startswith("2026-12-23 거래일 · 개장 시각 확인 필요")
    # 관찰 끝이 미확인 날 앞이면 멈춤 아님
    assert P.plan_rows(
        b, "2026-12-18", close, "2026-12-21", end="2026-12-22", unknown="2026-12-23"
    )[1:] == ("", "")
    # 첫 적용 거래일이 판에 없고 뒤 날짜가 있으면 다른 날부터 이어 평가하지 않음(검증자 r1 F2)
    rows, stop, kind = P.plan_rows(b, "2026-12-18", close, "2026-12-19")
    assert rows == [] and kind == P.STOP_BLOCKED
    assert stop.startswith("첫 적용 거래일 2026-12-19 이 지금 가격판에 없음")
    # 기준 종가가 지금 판과 다르면 평가하지 않음
    rows, stop, kind = P.plan_rows(b, "2026-12-18", close + 5, "2026-12-21")
    assert rows == [] and kind == P.STOP_BLOCKED and "기준 종가와 다름" in stop
    # 12/18 까지만 근거가 있는 판 — 12/21 · 12/22 는 근거 필요
    root2 = env["root"].parent / "need"
    root2.mkdir()
    from tests._poc8_08_fixture import make_root

    r2 = make_root(root2)
    december(
        r2,
        "2026-12-18",
        fetched="2026-12-18T07:00:00Z",
        recorded="2026-12-18T16:30:00+09:00",
    )
    b2 = BS.build(r2, kst("2026-12-23T10:00:00"), Schedule.load(r2))
    assert b2.days["2026-12-22"].status == BS.NEED
    # 기준일이 근거 필요면 평가하지 않고 '근거를 저장하면 평가'(POC8-09 — 저장으로 풀리는 날)
    rows, stop, kind = P.plan_rows(b2, "2026-12-22", close, "2026-12-23")
    assert rows == [] and kind == P.STOP_NEED and stop.startswith("기준일 2026-12-22")
    assert "근거를 저장하면 평가" in stop
    # 시작 전 거래일이 근거 필요면 '근거를 저장하면 평가'
    rows, stop, kind = P.plan_rows(b2, "2026-12-18", close, "2026-12-22")
    assert rows == [] and kind == P.STOP_NEED and "근거를 저장하면 평가" in stop
    # 평가일이 근거 필요면 그 앞 날까지
    c17 = b2.days["2026-12-17"].ohlc[3]
    rows, stop, kind = P.plan_rows(b2, "2026-12-17", c17, "2026-12-18")
    assert [d for d, _ in rows] == ["2026-12-18"] and kind == P.STOP_NEED
    assert stop.startswith("2026-12-21") and "그 앞 날까지 평가" in stop


@pytest.mark.parametrize(
    "change,why",
    [
        (lambda r: r.update(board_id="가격판"), "board_id 형식이 아님"),
        (lambda r: r.update(saved_at="2026-12-28T07:59:00Z"), "보관 시각이"),
        (lambda r: r.update(gap_days=["2026-12-22"]), "사이가 아님"),
        (lambda r: r.update(gap_days=["2026-12-23"] * 2), "시작 전 거래일 목록이"),
        (lambda r: r.update(rows=[], end_day=None), "시작 전 거래일 기록이 있음"),
        (
            lambda r: r["board"].update(board_id="0" * 16),
            "식별값이 기록의 식별값과 다름",
        ),
        (
            lambda r: [x.pop("ex_check") for x in _named(r, "가격 근거 기록")],
            "분배락 확인 칸이 없음",
        ),
        (
            lambda r: [
                x["ex_check"].update(through="2026-12-23")
                for x in _named(r, "가격 근거 기록")
                if x["request_id"] == "c" * 32
            ],
            "2026-12-24 가 분배락 확인 기간 밖",
        ),
        (
            lambda r: [
                x["ex_check"].update(ex_dates=["2026-12-23"])
                for x in _named(r, "가격 근거 기록")
                if x["request_id"] == "c" * 32
            ],
            "2026-12-23 가 분배락일",
        ),
        (lambda r: r["schedule"].update(version="다른 판"), "일정 근거 판이 다름"),
        (lambda r: r["schedule"].pop("confirmed"), "일정 근거 칸이 약속과 다름"),
        (lambda r: r["schedule"].pop("exceptions"), "일정 근거 칸이 약속과 다름"),
        (lambda r: r["schedule"].update(normal=["15:30:00", "09:00:00"]), "시각 칸이"),
        (
            lambda r: r["schedule"]["exceptions"].update(
                {"2026-12-24": ["10:00", "x"]}
            ),
            "schedule.exceptions 시각 칸이",
        ),
        # 반박 검토: 화면 시각 하한 · 시작 전 거래일을 지운 기록 · 끝 날 시각 미확인
        (lambda r: r.update(seen_at="2026-12-23T09:59:59+09:00"), "마감보다 앞"),
        (lambda r: r.update(seen_at="2026-12-24T15:29:59+09:00"), "마감보다 앞"),
        (
            lambda r: r["schedule"]["exceptions"].update({"2026-12-24": None}),
            "정규장 시각을 일정 근거로 정할 수 없음",
        ),
        (
            lambda r: [
                r.update(gap_days=[]),
                [
                    x["ex_check"].update(ex_dates=["2026-12-23"])
                    for x in _named(r, "가격 근거 기록")
                    if x["request_id"] == "c" * 32
                ],
            ],
            "사이 분배락일이 있는데 평가한 날이 있음",
        ),
        (
            lambda r: [
                r.update(gap_days=[]),
                r["board"].update(ex_dates=["2026-12-23"]),
            ],
            "사이 분배락일이 있는데 평가한 날이 있음",
        ),
    ],
)
def test_tampered_observation_fields_are_unread_even_resealed(env, change, why):
    root = env["root"]
    pid = started(env)
    add_evidence(
        root,
        "c" * 32,
        [
            ["2026-12-23", 83300, 84300, 83000, 84200],
            ["2026-12-24", 84200, 84500, 79000, 80000],
        ],
        fetched_at="2026-12-24T07:00:00Z",
        recorded_at="2026-12-24T16:30:00+09:00",
        ex={"from": "2026-12-23", "through": "2026-12-24", "ex_dates": []},
    )
    env["clock"]["t"] = kst("2026-12-28T17:00:00")
    v = get(env, "/grid-compare/plan", id=pid)
    body = obs_body(pid, v)
    assert post(env, "/grid-compare/observations", body)["outcome"] == "recorded"
    op = root / R.OBS_DIR / f"{body['request_id']}.json"
    rec = json.loads(op.read_text())
    change(rec)
    op.write_text(resealed(rec))
    v2 = get(env, "/grid-compare/plan", id=pid)
    assert v2["observations"] == [] and len(v2["unread"]) == 1
    assert why in v2["unread"][0]["why"], v2["unread"][0]["why"]


CAL_FILE = Path("state/market_meta/krx_trading_days_2026.csv")
LATE = [
    ["2026-12-23", 83300, 84300, 83000, 84200],
    ["2026-12-24", 84200, 84500, 79000, 80000],
    ["2026-12-28", 80000, 81000, 79500, 80500],
]


def _evaluated(env) -> tuple[str, dict]:
    """12/23 10:00 확정 계획(기준 12/22 · 첫 적용 12/24) + 12/23 ~ 12/28 근거 · 12/28 17:00 평가."""
    pid = started(env)
    add_evidence(
        env["root"],
        "c" * 32,
        LATE,
        fetched_at="2026-12-28T07:00:00Z",
        recorded_at="2026-12-28T16:30:00+09:00",
        ex={"from": "2026-12-23", "through": "2026-12-28", "ex_dates": []},
    )
    env["clock"]["t"] = kst("2026-12-28T17:00:00")
    v = get(env, "/grid-compare/plan", id=pid)
    assert v["stop"] == "" and v["result"]["first"] == "2026-12-24"
    return pid, v


def _keep(env, pid: str, v: dict) -> dict:
    body = obs_body(pid, v)
    assert post(env, "/grid-compare/observations", body)["outcome"] == "recorded"
    return json.loads(
        (env["root"] / R.OBS_DIR / f"{body['request_id']}.json").read_text()
    )


def _drop_day(root: Path, day: str) -> None:
    cal = root / CAL_FILE
    lines = cal.read_text().splitlines(keepends=True)
    kept = [x for x in lines if not x.startswith(day + ",")]
    assert len(kept) == len(lines) - 1
    cal.write_text("".join(kept))


def test_observation_keeps_schedule_and_ex_date_evidence(env):
    """관찰 기록 = 그때 거래일 일정 · 시작 전 거래일 · 쓴 날의 분배락 확인 근거까지(설계자 판정 §3 · 검증자 r1 F3)."""
    pid, v = _evaluated(env)
    rec = _keep(env, pid, v)
    assert rec["gap_days"] == ["2026-12-23"]
    assert [r[0] for r in rec["rows"]] == ["2026-12-24", "2026-12-28"]
    assert rec["board"]["board_id"] == rec["board_id"] == v["board_id"]
    cal = env["root"] / CAL_FILE
    files = {f["path"]: f["sha256"] for f in rec["schedule"]["files"]}
    assert files[str(CAL_FILE)] == hashlib.sha256(cal.read_bytes()).hexdigest()
    assert rec["schedule"]["confirmed"]["2027-01-04"]["hours"] == [
        "10:00:00",
        "15:30:00",
    ]
    ev = {x["request_id"]: x["ex_check"] for x in _named(rec, "가격 근거 기록")}
    assert ev["c" * 32] == {
        "from": "2026-12-23",
        "through": "2026-12-28",
        "ex_dates": [],
    }
    assert rec["board"]["kiwoom"]["used_days"] == 0
    # 일정 파일이 바뀐 뒤에도 보관한 관찰은 그때 근거 그대로 읽힌다(다시 계산은 따로)
    _drop_day(env["root"], "2026-12-28")
    v2 = get(env, "/grid-compare/plan", id=pid)
    assert len(v2["observations"]) == 1 and v2["unread"] == []


def _after_close_plan(env, ex_dates: list) -> str:
    """12/24 17:00 확정 계획(기준 12/24 · 첫 적용 12/28 · 사이 거래일 없음) + 12/28 근거 · 12/28 17:00."""
    root = env["root"]
    december(
        root,
        "2026-12-24",
        fetched="2026-12-24T07:00:00Z",
        recorded="2026-12-24T16:30:00+09:00",
    )
    env["clock"]["t"] = kst("2026-12-24T17:00:00")
    plan = plan_body(get(env, "/grid-compare/state"))
    assert post(env, "/grid-compare/plans", plan)["outcome"] == "recorded"
    add_evidence(
        root,
        "c" * 32,
        LATE[2:],
        fetched_at="2026-12-28T07:00:00Z",
        recorded_at="2026-12-28T16:30:00+09:00",
        ex={"from": "2026-12-24", "through": "2026-12-28", "ex_dates": ex_dates},
    )
    env["clock"]["t"] = kst("2026-12-28T17:00:00")
    return plan["request_id"]


def test_observation_gap_day_must_be_plan_confirmed_day(env):
    """시작 전 거래일 = 계획 확정일 하나뿐 — 다른 날을 적은 기록은 읽지 않음(반박 검토 · 계획 평가와 같은 규칙)."""
    pid = _after_close_plan(env, [])
    rec = _keep(env, pid, get(env, "/grid-compare/plan", id=pid))
    assert rec["gap_days"] == [] and [r[0] for r in rec["rows"]] == ["2026-12-28"]
    op = env["root"] / R.OBS_DIR / f"{rec['request_id']}.json"
    rec["gap_days"] = ["2026-12-26"]
    op.write_text(resealed(rec))
    v2 = get(env, "/grid-compare/plan", id=pid)
    assert v2["observations"] == [] and "계획 확정일이 아님" in v2["unread"][0]["why"]


def test_ex_date_between_base_and_start_stops_plan(env):
    """기준일 · 첫 적용 사이 분배락일(거래일 아닌 날을 적은 확인 기록 포함)이면 계획 보기 · [결과 보관] 모두 평가하지 않음."""
    pid = _after_close_plan(env, ["2026-12-26"])
    v = get(env, "/grid-compare/plan", id=pid)
    assert v["stop_kind"] == "blocked" and v["result"]["last"] is None
    assert "사이 분배락일 2026-12-26" in v["stop"]
    rec = _keep(env, pid, v)  # 화면과 같은 판정 = 평가한 날 없음으로 기록
    assert rec["rows"] == [] and rec["gap_days"] == []


@pytest.mark.parametrize(
    "seen",
    [
        "2026-12-23T09:59:59+09:00",
        "2026-12-28T15:29:59+09:00",
        "2026-12-28T17:00:01+09:00",
    ],
)
def test_observation_seen_at_must_follow_plan_and_end_day_close(env, seen):
    """화면 시각 = 계획 확정 뒤 · 평가 끝 날 마감 뒤 · 지금 앞 — 아니면 기록 안 씀(반박 검토 · 읽는 곳과 같은 하한 함수)."""
    pid, v = _evaluated(env)
    body = obs_body(pid, v, seen_at=seen)
    out = post(env, "/grid-compare/observations", body)
    assert (out["outcome"], out["code"]) == ("invalid", "BAD_SEEN")
    assert not (env["root"] / R.OBS_DIR / f"{body['request_id']}.json").exists()


@pytest.mark.parametrize(
    "how,kind",
    [
        ("drop_start", "blocked"),
        ("drop_base", "blocked"),
        ("drop_gap", ""),
        ("open_time", "blocked"),
        ("broken_file", "schedule"),
    ],
)
def test_plan_start_point_is_fixed_by_record(env, monkeypatch, how, kind):
    """기록한 확정 시각으로 지금 일정에서 기준일 · 첫 적용 거래일 · 개장 시각을 다시 정해 다르면 평가하지 않음(검증자 r1 F2).

    화면 · [결과 보관] · 보관한 결과 다시 계산이 같은 판정 — 다른 날부터 이어 평가하지 않는다."""
    root = env["root"]
    pid, v0 = _evaluated(env)
    _keep(env, pid, v0)
    if how == "drop_start":
        _drop_day(root, "2026-12-24")
    elif how == "drop_base":
        _drop_day(root, "2026-12-22")
    elif how == "drop_gap":
        _drop_day(root, "2026-12-23")
    elif how == "open_time":  # 12/24 개장이 1시간 늦어짐(예외 시각 표)
        monkeypatch.setitem(AV.EXCEPTION_HOURS, "2026-12-24", (time(10), time(15, 30)))
    else:  # 읽지 못한 행이 있으면 파일 범위를 확인 범위로 치지 않음
        cal = root / CAL_FILE
        cal.write_text(cal.read_text() + "잘못된 행\n")
    v = get(env, "/grid-compare/plan", id=pid)
    assert v["stop_kind"] == kind, v["stop"]
    if how == "drop_gap":
        # 시작 전 거래일만 빠짐 — 기준일 · 첫 적용 거래일 · 개장 시각이 그대로라 같은 시작점에서 평가
        assert (
            v["stop"] == ""
            and v["result"]["fingerprint"] == v0["result"]["fingerprint"]
        )
        o = v["observations"][0]
        assert o["again"] == o["stored"]
        return
    assert v["result"]["first"] is None and not v["waiting"]
    if kind == "blocked":
        assert v["stop"].startswith(
            "계획 때 정한 기준일 2026-12-22 · 첫 적용 2026-12-24"
        )
    if kind == "schedule":
        assert "개장 시각 확인 필요 — 계획의 시작점을 다시 확인할 수 없어" in v["stop"]
    # 보관한 관찰은 그때 값 그대로 · 다시 계산은 같은 이유로 멈춤
    o = v["observations"][0]
    assert o["stored"]["last"] == "2026-12-28"
    assert o["again"] is None and o["again_why"] == v["stop"]
    # 지금 [결과 보관] = 평가한 날 없음으로 저장(검사 실패 아님 · 화면과 같은 판정)
    body = obs_body(pid, v, end_day=None)
    assert post(env, "/grid-compare/observations", body)["outcome"] == "recorded"
    rec = json.loads((root / R.OBS_DIR / f"{body['request_id']}.json").read_text())
    assert rec["rows"] == [] and rec["gap_days"] == [] and rec["end_day"] is None


def test_calendar_change_during_request_keeps_one_schedule(env, monkeypatch):
    """요청 도중 거래일 파일이 바뀌어도 그 요청은 처음 읽은 일정 하나로 평가 · 기록한다(검증자 r2 F4).

    가격판을 만든 뒤 12/23 이 거래일로 바뀌는 경우 — 보관 기록의 일정 근거 = 평가에 쓴 일정(바뀌기 전 바이트).
    다음 요청은 바뀐 일정으로 처음부터 평가해 '12/23 가격 근거 필요'에서 멈춘다."""
    from app.grid_compare import basis as BS

    root = env["root"]
    cal = root / CAL_FILE
    with_23 = cal.read_bytes()
    _drop_day(root, "2026-12-23")  # 계획 · 가격판 당시 12/23 휴장
    pid = started(env)
    add_evidence(
        root,
        "c" * 32,
        LATE[1:],
        fetched_at="2026-12-28T07:00:00Z",
        recorded_at="2026-12-28T16:30:00+09:00",
        ex={"from": "2026-12-23", "through": "2026-12-28", "ex_dates": []},
    )
    env["clock"]["t"] = kst("2026-12-28T17:00:00")
    v = get(env, "/grid-compare/plan", id=pid)
    assert v["stop"] == "" and v["result"]["first"] == "2026-12-24"
    used = cal.read_bytes()
    real = BS.build

    def build_then_change(root_, now, sched):
        board = real(root_, now, sched)
        cal.write_bytes(with_23)  # 가격판을 만든 직후 일정 파일이 바뀜
        return board

    monkeypatch.setattr(BS, "build", build_then_change)
    body = obs_body(pid, v)
    assert post(env, "/grid-compare/observations", body)["outcome"] == "recorded"
    monkeypatch.setattr(BS, "build", real)
    rec = json.loads((root / R.OBS_DIR / f"{body['request_id']}.json").read_text())
    files = {f["path"]: f["sha256"] for f in rec["schedule"]["files"]}
    assert files[str(CAL_FILE)] == hashlib.sha256(used).hexdigest()
    assert files[str(CAL_FILE)] != hashlib.sha256(with_23).hexdigest()
    assert rec["gap_days"] == []
    # 다음 요청 = 바뀐 일정으로 처음부터 — 시작 전 거래일 12/23 근거 필요
    v2 = get(env, "/grid-compare/plan", id=pid)
    assert v2["stop_kind"] == "need" and v2["result"]["first"] is None
    assert v2["stop"].startswith("시작 전 거래일 2026-12-23")
    o = v2["observations"][0]
    assert o["stored"]["last"] == "2026-12-28" and o["again"] is None
    assert o["again_why"] == v2["stop"]


@pytest.mark.parametrize(
    "path,method",
    [
        ("/grid-compare/plan", "get"),
        ("/grid-compare/state", "get"),
        ("/grid-compare/observations", "post"),
    ],
)
def test_one_request_reads_schedule_and_plan_once(env, monkeypatch, path, method):
    """한 요청 = 거래일 파일 한 번 · 계획 기록 한 번 — 가격판 · 평가 · 기록 근거가 같은 바이트에서 나온다(검증자 r2 F4)."""
    from app.grid_compare import records as RR
    from app.grid_compare import schedule as SC

    pid, v = _evaluated(env)
    _keep(env, pid, v)
    _keep(env, pid, v)  # 같은 계획의 관찰 두 건
    loads, reads, plans = [], [], []
    real_load, real_bytes, real_plan = (
        SC.Schedule.load.__func__,
        Path.read_bytes,
        RR.read_plan,
    )

    def count_load(cls, root):
        loads.append(1)
        return real_load(cls, root)

    def count_bytes(self):
        if self.name.startswith("krx_trading_days_"):
            reads.append(self.name)
        return real_bytes(self)

    def count_plan(p):
        plans.append(p.stem)
        return real_plan(p)

    monkeypatch.setattr(SC.Schedule, "load", classmethod(count_load))
    monkeypatch.setattr(Path, "read_bytes", count_bytes)
    monkeypatch.setattr(RR, "read_plan", count_plan)
    if method == "get":
        get(env, path, **({"id": pid} if path.endswith("plan") else {}))
    else:
        # 쓰기 응답 끝의 '저장 뒤 실제 상태'는 저장이 끝난 뒤 따로 읽는 화면 목록이라 세지 않는다
        monkeypatch.setattr(API, "_state", lambda: {})
        body = obs_body(pid, v)
        assert post(env, path, body)["outcome"] == "recorded"
    assert len(loads) == 1 and reads == ["krx_trading_days_2026.csv"]
    assert plans.count(pid) == 1, plans


def test_segment_closes_give_base_of_any_first_day(env):
    """구간 안 날짜별 원종가 — 중간 날부터 비교하면 그 앞날 종가가 기준(검증자 r1 F1 · 비교 계산과 같은 값)."""
    s = get(env, "/grid-compare/state")
    for seg in s["segments"]:
        assert len(seg["closes"]) == seg["days"]
        assert (
            seg["closes"][0][0] == seg["first"] and seg["closes"][-1][0] == seg["last"]
        )
    seg = next(x for x in s["segments"] if x["first"] == "2026-10-30")
    days = [d for d, _ in seg["closes"]]
    i = days.index("2026-11-03")
    steps = get(
        env,
        "/grid-compare/steps",
        budget="10000000",
        first="2026-11-03",
        **{k: v for k, v in A.items()},
    )
    assert steps["base_day"] == days[i - 1] == "2026-11-02"
    assert int(steps["base_close"]) == seg["closes"][i - 1][1]


def test_observation_stale_result_not_saved(env):
    pid = started(env)
    v = get(env, "/grid-compare/plan", id=pid)
    body = obs_body(pid, v, end_day="2026-12-28")
    assert post(env, "/grid-compare/observations", body)["code"] == "STALE_RESULT"
    assert files(env["root"], R.OBS_DIR) == []


def test_tampered_plan_diff_is_unread(env):
    root = env["root"]
    pid = started(env)
    p = root / R.PLAN_DIR / f"{pid}.json"
    rec = json.loads(p.read_text())
    rec["diff"] = [{"field": "budget", "before": 1, "after": 2}]
    p.write_text(resealed(rec))
    s = get(env, "/grid-compare/state")
    assert s["plans"] == [] and "다른 칸 목록" in s["unread"][0]["why"]


@pytest.mark.parametrize(
    "change,why",
    [
        (
            lambda r: r.update(start_day="2026-12-28"),
            "적용 거래일과 적용 시가 시각의 날짜가 다름",
        ),
        (
            lambda r: r.update(base_close=r["base_close"] + 5),
            "기준 종가가 근거의 그날 종가와 다름",
        ),
        (
            lambda r: r["base_evidence"]["ohlc"].__setitem__(3, 1),
            "기준일 시가 · 고가 · 저가 · 종가가 서로 맞지 않음",
        ),
        (lambda r: r.update(seen_board="가격판"), "seen_board 형식이 아님"),
        (
            lambda r: r.update(base_day="2026-12-23"),
            "화면이 본 기준일과 기록 기준일이 다름",
        ),
        (
            lambda r: r.update(
                base_day="2026-12-24",
                seen_base_day="2026-12-24",
                start_day="2026-12-28",
                start_open_at="2026-12-28T00:00:00Z",
            ),
            "기준일이 확정 시각보다 뒤",
        ),
    ],
)
def test_tampered_plan_fields_are_unread_even_resealed(env, change, why):
    root = env["root"]
    pid = started(env)
    p = root / R.PLAN_DIR / f"{pid}.json"
    rec = json.loads(p.read_text())
    change(rec)
    p.write_text(resealed(rec))
    s = get(env, "/grid-compare/state")
    assert s["plans"] == [] and len(s["unread"]) == 1
    assert why in s["unread"][0]["why"], s["unread"][0]["why"]


def test_not_pc_request_is_refused(env):
    r = env["c"].post(
        "/grid-compare/comparisons",
        content="{}",
        headers={"Origin": "http://evil.example", "Content-Type": "application/json"},
    )
    assert r.status_code in (403, 400)


# ------------------------------------------------ 판정 Q2 · [가격 근거 저장] 공통 칸 연결


def _db_rows(root: Path, through: str, *, fetched: str) -> list[str]:
    """12/7 ~ `through` 거래일 시세 행(합성 값) — 시세 DB 에만 넣는다(가격 근거 기록은 없음)."""
    cal = set(
        (root / "state/market_meta/krx_trading_days_2026.csv").read_text().split()
    )
    rows, d, price = [], date(2026, 12, 7), 82000
    while d.isoformat() <= through:
        if f"{d.isoformat()},USER_CONFIRMED" in cal:
            rows.append((d.isoformat(), price, price + 400, price - 400, price + 100))
            price += 100
        d += timedelta(days=1)
    put_rows(root, rows, fetched)
    return [r[0] for r in rows]


def test_state_has_no_evidence_rows_without_db_but_still_works(env):
    s = get(env, "/grid-compare/state")
    assert s["evidence_rows"] == {"batch": None, "rows": [], "error": "InputError"}
    assert s["needed_evidence"] and s["segments"]


def test_evidence_rows_are_closed_db_rows_in_old_panel_shape(env):
    from app.grid_paper import view as GPV

    root = env["root"]
    days = _db_rows(root, "2026-12-22", fetched="2026-12-22T07:00:00Z")
    put_rows(root, [("2026-12-23", 1, 2, 1, 2)], "2026-12-23T00:30:00Z")  # 장중 행
    s = get(env, "/grid-compare/state")
    ev = s["evidence_rows"]
    assert ev["error"] is None and ev["batch"] == "2026-12-23T00:30:00Z"
    assert [r["day"] for r in ev["rows"]] == days  # 12/23 장중 행은 빠짐
    assert set(days) <= set(s["needed_evidence"])
    g = GPV.Context.load(root, T0)
    assert ev["rows"][0] == GPV._needed_json(g, g.rows[days[0]])
    assert ev["rows"][-1]["next_day"] == "2026-12-23"


def test_evidence_rows_skip_needed_day_fetched_before_close(env):
    """12/22 행을 12/22 14:00(장 마감 전)에 받았으면 그날은 필요하지만 저장할 행으로 주지 않는다."""
    root = env["root"]
    days = _db_rows(root, "2026-12-22", fetched="2026-12-22T05:00:00Z")
    s = get(env, "/grid-compare/state")
    assert "2026-12-22" in s["needed_evidence"]
    assert [r["day"] for r in s["evidence_rows"]["rows"]] == days[:-1]


def test_old_save_with_state_rows_opens_forward(env, monkeypatch):
    """새 상태가 준 행 그대로 기존 [가격 근거 저장] 경로로 저장 → 비교 근거 · 앞으로 모의가 열린다."""
    from app import api_grid_paper as GP

    root = env["root"]
    _db_rows(root, "2026-12-22", fetched="2026-12-22T07:00:00Z")
    monkeypatch.setattr(GP, "_root", lambda: root)
    monkeypatch.setattr(GP, "_now", lambda: T0)
    app = FastAPI()
    app.include_router(GP.router)
    c = TestClient(app, base_url="http://127.0.0.1:8000")
    s = get(env, "/grid-compare/state")
    assert s["forward"]["base_day"] == "2026-12-22" and s["forward"]["blocked"]
    ev = s["evidence_rows"]
    body = {
        "request_id": rid(),
        "rows": [
            [r["day"], r["open"], r["high"], r["low"], r["close"]] for r in ev["rows"]
        ],
        "batch": ev["batch"],
        "source": "증권사 앱 일별 시세",
        "ex_dates": [],
        "confirm_price": True,
        "confirm_ex": True,
    }
    r = c.post("/grid-paper/evidence", content=json.dumps(body), headers=H).json()
    assert r["outcome"] == "recorded", r
    s2 = get(env, "/grid-compare/state")
    assert s2["needed_evidence"] == [] and s2["evidence_rows"]["rows"] == []
    assert s2["forward"]["blocked"] == "" and s2["forward"]["base_close"] == 83200
    assert s2["board_id"] != s["board_id"]


def test_empty_dates_ask_to_pick_and_bad_dates_say_format(env):
    r = get(env, "/grid-compare/compare", **dict(Q, first="", last="2026-13-01"))
    assert r["fields"]["first"] == "날짜를 골라 주세요"
    assert r["fields"]["last"] == "날짜 형식이 아님"
