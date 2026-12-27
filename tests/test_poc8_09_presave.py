"""POC8-09 저장 전 안내는 저장한 결과와 같다 · 읽은 근거는 칸 하나가 비어도 남는다(검증자 r3 정정 뒤 반박 검토에서 재현된 경우)."""

from __future__ import annotations

import itertools
from dataclasses import replace
from datetime import timedelta

import pytest

from app.grid_compare import basis as BS
from app.grid_compare import crosscheck as CC
from app.grid_compare import planning as P
from app.grid_compare import price_status as PS
from app.grid_price import judge as J
from app.grid_price import notices as NT
from app.grid_price import settle as ST
from app.ml_evidence import daily_price as DP
from tests import test_poc8_08_api as A8
from tests._poc7_17_support import put_rows
from tests._poc8_08_fixture import add_evidence
from tests.test_poc8_09_board import (
    BASE,
    PAST,
    SAME,
    env,
    manual,
    oci_run,
    only_oci,
    post,
    state,
)
from tests.test_poc8_09_conflicts import (
    GOOD,
    KEPT_DAY,
    KEY,
    LATER,
    MORNING,
    REF,
    auth_failure,
    bar_of,
    board,
    row_of,
)
from tests.test_poc8_09_judge import D, NOTE, PREV, T0, day, man, plain, ver

assert env  # 시험 자리(fixture)
NOW = "d" + BASE.replace("-", "")
OCT29 = "2026-10-29"
ONCE = "2026-12-22T07:30:00Z"  # 12/22 마감 뒤 받은 시세
THEN = "2026-12-23T09:50:00"  # 09:40 회차를 받은 뒤


def offered(s: dict) -> dict[str, dict]:
    return {r["day"]: r for r in s["evidence_rows"]["rows"]}


def after_saving(env, d: str, v, got: str = ONCE, at: str = LATER) -> set[bool]:
    """그 값을 '분배락 없음' · '분배락일'로 실제 저장했을 때 그날이 열리는 답."""
    out = set()
    for ex in (False, True):
        p = add_evidence(
            env["root"],
            "8" * 32,
            [[d, *v]],
            fetched_at=got,
            recorded_at="2026-12-23T08:45:00+09:00",
            ex={"from": d, "through": d, "ex_dates": [d] if ex else []},
        )
        if board(env, at).days[d].status in (BS.OK, BS.EX):
            out.add(ex)
        p.unlink()
    return out


# ---------------------------------------------------------------- 전일 대비 0 인데 상승 · 하락


@pytest.mark.parametrize("sig, step", [("1", 1), ("2", 1), ("4", -1), ("5", -1)])
def test_zero_move_with_a_direction_is_not_read_as_continuing(sig, step):
    """숫자는 0 · 부호는 상승이면 기준가를 모른다 — 이어진다고도, 분배락 표시가 틀렸다고도 보지 않는다."""
    flat = dict(bar=(PREV, PREV, PREV, PREV), pred=0, pred_pre="0", pred_pre_sig=sig)
    x = J.read_row(plain(**flat))
    assert (x.bases, x.base, x.step) == ((), None, step)
    # 0 이 맞거나 부호가 맞거나 — 부호와 반대쪽 기준가만 부정한다
    assert not x.denies(PREV) and not x.denies(PREV - 80 * step)
    assert x.denies(PREV + 80 * step)
    c = day(ver(plain(**flat)))
    assert (c.kind, c.must_ex, c.why) == (J.REVIEW, None, "전일 대비 부호가 맞지 않음")
    for code, ratio in (("4", "-0.10"), ("4", ""), ("", "-0.10")):
        c = day(ver(plain(**flat, upd_stkpc_tp=code, upd_rt=ratio)))
        assert (c.kind, c.must_ex) == (J.REVIEW, True)
        assert ST.settle(man(), c).status == ST.HOLD
    way = "낮음(상승" if step > 0 else "높음(하락"
    assert J.base_note([x]) == f"키움 기준가 {PREV:,}원보다 {way} 표시 · 전일 대비는 0)"
    # 공시가 있는 날 — 부호가 공시 기준가격과 반대일 때만 충돌
    n = day(ver(plain(**flat)), notice=NOTE)
    assert (n.kind == J.CONFLICT) is (step < 0)


def test_mock_does_not_start_on_a_marked_flat_day_with_a_torn_sign(env):
    only_oci(env)
    flat = [83100, 83500, 82700, 83100]  # 종가 = 12/21 종가
    manual(env, BASE, flat)
    row = {"bar": flat, "pred": 0, "code": "4", "ratio": "-0.10", "pred_pre_sig": "2"}
    oci_run(env, MORNING, BASE, **{NOW: row | {"pred_pre": "0"}})
    s = state(env, LATER)
    assert (s["price"]["state"], s["price"]["why"]) == ("hold", ST.ODD_KEPT)
    out = post(env, "/grid-compare/plans", A8.plan_body(s))
    assert (out["outcome"], out["code"]) == ("error", "NO_BASE")


# ---------------------------------------------------------------- 오늘 날짜의 분배락 공시


def test_notice_for_today_holds_yesterday_fetched_this_morning(env, monkeypatch):
    """오늘이 분배락일이라는 공시를 이미 받았으면, 오늘 아침에 받은 어제 값은 조정값일 수 있다 — 장 마감을 기다리지 않는다."""
    only_oci(env)
    today = {"base": 83100, "title": "ETF 분배락 기준가격 안내", "url": "https://e/1"}
    monkeypatch.setattr(DP, "NOTICES", {**NT.NOTICES, "2026-12-23": today})
    auth_failure(env)
    got = "2026-12-22T23:45:00Z"  # 12/23 08:45
    put_rows(env["root"], [(BASE, *GOOD)], got)
    s = state(env, LATER)
    assert (s["price"]["save"], s["price"]["late"]) == ("late", [BASE])
    assert BASE not in offered(s) and after_saving(env, BASE, GOOD, got) == set()
    # 어제 마감 뒤에 받은 값은 그대로 저장할 수 있다
    put_rows(env["root"], [(BASE, *GOOD)], ONCE)
    assert BASE in offered(state(env, LATER))
    assert after_saving(env, BASE, GOOD) == {False, True}


# ---------------------------------------------------------------- 10/28 · 보관된 응답


@pytest.mark.parametrize("close", [..., "", None, "9x"])
@pytest.mark.parametrize("who", ["봉인", "직접 확인", "보관 응답 없는 기기"])
def test_reference_day_uses_the_sealed_close_for_a_row_without_one(
    env, monkeypatch, close, who
):
    """10/28 키움 행에 종가가 없어도 전일 대비는 증거다 — 봉인한 종가로 기준가를 셈해 견준다."""
    only_oci(env)
    if who == "직접 확인":
        manual(env, REF, bar_of(REF))
    if who == "보관 응답 없는 기기":
        monkeypatch.setattr(BS, "_kept", lambda kw: {})
    odd = {"pred_pre": "+6740", "cur_prc": close}  # 실제 +6,745 → 기준가 88,905
    oci_run(env, MORNING, BASE, r20261028=odd)
    b = board(env)
    assert (b.days[REF].status, b.days[REF].why) == (BS.HOLD, ST.WHY_FIXED[ST.BASE])
    assert b.notes[REF].endswith("키움 기준가 88,910원")
    assert REF in [x["day"] for x in state(env, LATER)["price"]["past"]]


def test_reference_day_without_a_close_cell_stays_open_when_the_rest_agrees(env):
    only_oci(env)
    oci_run(env, MORNING, BASE, r20261028={"cur_prc": ...})
    assert board(env).days[REF].status == BS.OK


def test_stored_rows_that_disagree_about_rights_hold_the_day(env, monkeypatch):
    only_oci(env)
    real = BS.kiwoom_rows

    def two(raw):
        out = real(raw)
        r = out["20261110"][0]
        moved = str(int(r["pred_pre"]) + 82)
        out["20261110"] = [
            r,
            {**r, "pred_pre": moved, "upd_stkpc_tp": "4", "upd_rt": "-0.10"},
        ]
        return out

    monkeypatch.setattr(BS, "kiwoom_rows", two)
    x = board(env).days[KEPT_DAY]
    assert (x.status, x.why) == (BS.HOLD, ST.TWO_KEPT)
    manual(env, KEPT_DAY, bar_of(KEPT_DAY))
    assert board(env).days[KEPT_DAY].status == BS.HOLD


def test_close_from_outside_the_ledger_is_used_only_when_all_sources_agree():
    """이력 밖의 종가가 서로 다르면 어느 쪽으로도 기준가를 셈하지 않는다(읽지 못한 값은 말이 없는 것)."""
    v = (1, 9, 1, 5)
    sealed = BS.Day(REF, BS.OK, v, "")
    b = BS.Board({REF: sealed, PAST: replace(sealed, day=PAST, ohlc=None)}, [], [], {})
    b.kept = {REF: {v}, BASE: {v, None}, OCT29: {v}}
    got = BS._closes(b, {OCT29: {(1, 9, 1, 6)}, PAST: {v}}, {PAST: {None}})
    assert got == {REF: 5, BASE: 5, PAST: 5}


def test_day_held_before_the_first_ledger_day_is_not_added_to_the_screen():
    """10/28 앞에서 고정 원천끼리 이미 보류한 날 — 보관한 값을 화면 목록에 새로 올리지 않는다."""
    d = "2026-10-20"
    b = BS.Board({d: BS.Day(d, BS.HOLD, None, "", "원천이 서로 다름")}, [d], [], {})
    b.kept = {d: {(1, 9, 1, 5)}}
    CC.kept_days(b)
    assert not b.fixed


def test_held_day_lists_the_stored_response_too(env):
    """이미 다른 이유로 보류한 날도 보관된 키움 응답의 값을 함께 보인다."""
    only_oci(env)
    v = bar_of(KEPT_DAY)
    manual(env, KEPT_DAY, [v[0], v[1] + 10, *v[2:]])
    oci_run(env, MORNING, BASE, r20261110={"high_pric": str(v[1] + 5)})
    r = row_of(state(env, LATER), KEPT_DAY)
    highs = {x["source"]: x["ohlc"][1] for x in r["values"] if "ohlc" in x}
    assert highs == {"oci": v[1] + 5, "manual": v[1] + 10, "fixed": v[1]}
    # 이력을 못 읽어 모두 보류한 동안에는 충돌이 아니므로 붙이지 않는다
    b = board(env)
    b.oci.found = replace(b.oci.found, problem="이력 손상")
    b.fixed.clear()
    CC.kept_days(b)
    assert not b.fixed


# ---------------------------------------------------------------- 저장 전 안내 = 저장한 결과

CLOSE = [{}, {"cur_prc": ""}]
CELLS = list(itertools.product(("", "4", "8"), ("", "-0.10", "-0.30")))
MOVES = {
    "이어짐": {},
    "차이": {"pred": 180},
    "0 인데 상승": {"pred": 0, "pred_pre": "0", "pred_pre_sig": "2"},
}


@pytest.mark.parametrize("move", MOVES)
@pytest.mark.parametrize("lost", CLOSE)
@pytest.mark.parametrize("code, ratio", CELLS)
def test_what_the_screen_says_is_what_saving_does(env, move, lost, code, ratio):
    """저장 칸에 넣은 날은 안내한 대로 저장하면 열리고, 반대로 저장하면 열리지 않는다. 안내가 없으면 어느 쪽이든 열린다."""
    only_oci(env)
    put_rows(env["root"], [(BASE, *GOOD)], ONCE)
    cells = {"code": code, "ratio": ratio, **MOVES[move], **lost}
    oci_run(env, MORNING, BASE, **{NOW: {"bar": GOOD, **cells}})
    s = state(env, LATER)
    row = row_of(s, BASE)
    if row["status"] != "need":
        assert BASE not in offered(s)
        return
    real = after_saving(env, BASE, GOOD)
    assert (BASE in offered(s)) is bool(real)
    told = row["rights"]
    assert ({told["ex"]} if told else {False, True}) == real
    assert s["price"]["rights"] == told


def test_direction_follows_the_close_the_save_brings(env):
    """종가 칸이 빈 응답 — 저장할 종가로 셈하면 이어지는 날이다. 뒤 응답에 분배락 표시가 오면 저장으로 풀리지 않는다.

    저장할 종가는 확정된 값이 아니므로, 그 종가로 셈한 기준가가 이어져 보여도 표시를 지우지 않는다(PLAN §5-1)."""
    only_oci(env)
    put_rows(env["root"], [(BASE, *GOOD)], ONCE)
    oci_run(env, MORNING, BASE, **{NOW: {"cur_prc": ""}})
    assert row_of(state(env, LATER), BASE)["rights"] == {"ex": False, "source": "oci"}
    marked = {"cur_prc": "", "code": "4"}
    oci_run(env, "2026-12-23T09:41:00", BASE, **{NOW: marked})
    s = state(env, THEN)
    assert (row_of(s, BASE)["rights"], s["price"]["save"]) == (None, "locked")
    assert after_saving(env, BASE, GOOD, at=THEN) == set()


def test_mark_without_its_own_close_is_not_erased_by_the_saved_one(env):
    """표시가 온 응답에 종가 칸이 없음 — 직접 확인이나 공식 종가로 셈해 이어져 보여도 지우지 않는다. 온전한 행이 와야 한다."""
    only_oci(env)
    put_rows(env["root"], [(BASE, *GOOD)], ONCE)
    oci_run(env, MORNING, BASE, **{NOW: {"cur_prc": "", "code": "4"}})
    assert row_of(state(env, LATER), BASE)["rights"] == {"ex": True, "source": "oci"}
    assert after_saving(env, BASE, GOOD) == {True}
    closes = {BASE: float(GOOD[3])}
    marked = {"cur_prc": "", "code": "4"}
    oci_run(env, "2026-12-23T09:41:00", BASE, closes=closes, **{NOW: marked})
    assert after_saving(env, BASE, GOOD, at=THEN) == {True}
    whole = {"bar": GOOD, "code": "4"}
    oci_run(env, "2026-12-24T08:42:00", BASE, closes=closes, **{NOW: whole})
    later = "2026-12-24T08:50:00"
    assert row_of(state(env, later), BASE)["rights"] is None
    assert after_saving(env, BASE, GOOD, at=later) == {False, True}


def test_day_that_no_save_can_open_is_not_offered(env):
    """10/29 — 공시 기준가격과 5원 다른 응답에 종가 칸이 없음. 보관된 응답의 종가로 셈해 저장 전에 보류한다."""
    only_oci(env)
    v = bar_of(OCT29)
    put_rows(env["root"], [(OCT29, *v)], "2026-10-29T08:00:00Z")
    oci_run(env, MORNING, BASE, r20261029={"cur_prc": "", "pred_pre": "-1045"})
    s = state(env, LATER)
    r = row_of(s, OCT29)
    assert r["status"] == "hold" and "공시" in r["why"]
    assert OCT29 not in offered(s) and after_saving(env, OCT29, v) == set()


def test_day_locked_by_two_opposite_sources_is_named(env, monkeypatch):
    """보관된 응답이 없는 기기 — 저장할 종가로 셈해야 어긋남이 드러나는 날은 '어느 쪽으로도 안 풀림'으로 알린다."""
    only_oci(env)
    monkeypatch.setattr(BS, "_kept", lambda kw: {})
    monkeypatch.setattr(ST, "kept_rights", lambda kw: {})
    v = bar_of(OCT29)
    put_rows(env["root"], [(OCT29, *v)], "2026-10-29T08:00:00Z")
    oci_run(env, MORNING, BASE, r20261029={"cur_prc": "", "pred_pre": "-1045"})
    s = state(env, LATER)
    assert row_of(s, OCT29)["status"] == "need" and OCT29 not in offered(s)
    assert (s["price"]["locked"], s["price"]["late"]) == ([OCT29], [])
    assert after_saving(env, OCT29, v, "2026-10-29T08:00:00Z") == set()
    # 뒤 분배락일이 지난 다음에 받은 값이기도 하면 — 제때 받았어도 안 풀릴 날이므로 까닭은 그대로다
    b = board(env)
    b.ex_seen.add("2026-11-10")
    assert PS.savable(b, {OCT29: tuple(v)}, BASE)[1] == {OCT29: "locked"}


def test_guidance_counts_what_is_already_recorded(env):
    """이미 있는 기록과 값이 다르거나, 그 기록이 분배락 뒤에 받은 앞 날짜 값이면 어느 쪽으로 저장해도 열리지 않는다."""
    only_oci(env)
    b, v = board(env), tuple(GOOD)
    assert CC.opens(b, BASE, v, False) == {False: "", True: ""}
    b.manual[BASE] = ST.Manual(values=((*v[:3], v[3] + 5),))
    assert CC.opens(b, BASE, v, False) == {}
    b.manual[BASE] = ST.Manual(values=(v,), after_ex=True)
    assert CC.opens(b, BASE, v, False) == {}


@pytest.mark.parametrize("d, ex", [(OCT29, True), (KEPT_DAY, False)])
@pytest.mark.parametrize("bundle", [False, True])
def test_stored_response_tells_the_direction_before_saving(env, bundle, d, ex):
    """이 날짜의 키움 행이 이력에 없어도, 보관된 키움 응답이 말하는 분배락 여부를 저장 전에 알린다."""
    only_oci(env)
    if bundle:
        auth_failure(env)
    v = bar_of(d)
    put_rows(env["root"], [(d, *v)], f"{d}T08:00:00Z")
    r = row_of(state(env, LATER), d)
    who = "notice" if bundle and ex else "fixed"
    assert (r["status"], r["rights"]) == ("need", {"ex": ex, "source": who})
    assert after_saving(env, d, v, f"{d}T08:00:00Z") == {ex}


def test_earlier_record_tells_the_direction_before_saving(env):
    """가격 없이 분배락 확인 범위만 저장된 날 — 그 범위와 반대로 저장하면 기록끼리 어긋난다."""
    only_oci(env)
    put_rows(env["root"], [(BASE, *GOOD)], ONCE)
    add_evidence(
        env["root"],
        "5" * 32,
        [[PAST, *SAME]],
        fetched_at=f"{PAST}T07:00:00Z",
        recorded_at="2026-12-22T16:30:00+09:00",
        ex={"from": PAST, "through": BASE, "ex_dates": []},
    )
    r = row_of(state(env, LATER), BASE)
    assert (r["status"], r["rights"]) == ("need", {"ex": False, "source": "manual"})
    assert after_saving(env, BASE, GOOD) == {False}


def test_one_empty_cell_does_not_hide_the_other_rows(env):
    """시세 표의 한 날에 빈 칸이 있어도 다른 날은 저장할 수 있다."""
    only_oci(env)
    auth_failure(env)
    put_rows(env["root"], [(PAST, None, *SAME[1:]), (BASE, *GOOD)], ONCE)
    s = state(env, LATER)
    assert set(offered(s)) == {BASE} and s["evidence_rows"]["error"] is None
    assert (s["price"]["save"], s["price"]["differs"]) == ("ready", [PAST])


def test_unreadable_price_table_is_not_called_missing(env, monkeypatch):
    only_oci(env)
    auth_failure(env)
    s = state(env, LATER)  # 시세 DB 자체가 없음 = 아직 받지 않음
    assert (s["price"]["save"], s["price"]["rows_error"]) == ("none", False)
    put_rows(env["root"], [(BASE, *GOOD)], ONCE)
    monkeypatch.setattr(PS, "savable", lambda *a: 1 / 0)
    s = state(env, LATER)
    assert (s["price"]["save"], s["price"]["rows_error"]) == ("unread", True)


# ---------------------------------------------------------------- 직전 거래일이 다른 이유로 걸린 날


@pytest.mark.parametrize("ratio", ["", "-0.10"])
def test_mark_binds_while_yesterday_is_stuck_even_if_the_close_looks_the_same(
    env, ratio
):
    """12/21 이 고가 때문에 보류 — 종가가 이어지는 것처럼 보여도 확정한 직전 종가가 아니므로 표시가 남는다."""
    only_oci(env)
    high = [SAME[0], SAME[1] + 5, *SAME[2:]]
    oci_run(env, "2026-12-22T08:42:00", PAST, **{KEY: {"bar": high}})
    row = {"bar": GOOD, "code": "4", "ratio": ratio}
    oci_run(env, MORNING, BASE, **{NOW: row})
    put_rows(env["root"], [(BASE, *GOOD)], ONCE)
    assert board(env).days[PAST].status == BS.HOLD
    r = row_of(state(env, LATER), BASE)
    assert (r["status"], r["rights"]) == ("need", {"ex": True, "source": "oci"})
    assert after_saving(env, BASE, GOOD) == {True}


def test_unconfirmed_previous_close_hears_no_mark_away():
    """확정하지 못한 직전 종가 — 표시 없는 행이 '이어짐'이라고 한 말은 다툼 전 것만 듣고, 분배락 표시는 언제 왔든 남는다."""
    mark = plain(upd_stkpc_tp="4", upd_rt="")  # 기준가 = PREV
    soon, never = (PREV, T0 + timedelta(minutes=1)), (PREV, T0 + timedelta(days=9))
    for near in (None, (PREV, T0), soon, never):
        c = J.judge_day(D, [ver(mark)], [], None, near)
        assert (c.kind, c.must_ex) == (J.REVIEW, True)
    # 표시 없이 이어지는 행 — 다툼 뒤에 왔으면 말이 없는 것
    said = [J.judge_day(D, [ver(plain())], [], None, n).must_ex for n in (never, soon)]
    assert said == [False, False]
    assert J.judge_day(D, [ver(plain())], [], None, (PREV, T0)).must_ex is None
    # 이어짐 → 표시. 앞말이 다툼 전 것이면 충돌, 다툼 뒤 것이면 표시만 남는다
    vs = [ver(plain()), ver(mark, i=1)]
    assert J.judge_day(D, vs, [], None, never).kind == J.CONFLICT
    late = J.judge_day(D, vs, [], None, (PREV, T0))
    assert (late.kind, late.must_ex) == (J.REVIEW, True)
    # 앞에 온 반쪽 행(다른 수정구분)이 뒤에 온 반쪽 행의 표시를 지우지 않는다 — 다툼 앞뒤는 합치지 않는다
    halves = [
        ver({k: v for k, v in plain(**kw).items() if k != gone}, i=i)
        for i, (kw, gone) in enumerate(
            [({"upd_stkpc_tp": "1"}, "upd_rt"), ({"upd_rt": "-0.50"}, "upd_stkpc_tp")]
        )
    ]
    assert J.judge_day(D, halves, [], None, soon).must_ex is True
    assert J.judge_day(D, halves, [], None, never).must_ex is None  # 한 행으로 읽힘
    # 직전 종가가 확정되면 해석할 수 없는 표시로 돌아가 직접 확인을 따른다
    c = J.judge_day(D, vs, [], PREV)
    assert (c.kind, c.must_ex) == (J.REVIEW, False)


# ---------------------------------------------------------------- 멈춘 까닭


@pytest.mark.parametrize(
    "code, ratio, pred, why",
    [
        ("", "", 180, "권리 정보가 함께 오지 않음"),
        ("8", "-0.10", 180, "분배락만 뜻하는 수정구분이 아님"),
        ("4,1", "-0.10", 180, "분배락만 뜻하는 수정구분이 아님"),
        ("4", "", 180, "수정비율이 비어 있음"),
        ("4", "-0.30", 180, "수정비율이 이 차이와 맞지 않음"),
        ("", "-0.30", 180, "수정비율이 이 차이와 맞지 않음"),
        ("4", "-0.10", 20, "키움 기준가가 직전 종가보다 높음"),
    ],
)
def test_reason_of_a_gap_says_what_was_received(env, code, ratio, pred, why):
    only_oci(env)
    cells = {"bar": GOOD, "pred": pred, "code": code, "ratio": ratio}
    oci_run(env, MORNING, BASE, **{NOW: cells})
    p = state(env, LATER)["price"]
    marks = f"받은 표시 · 수정구분 {code or '빈칸'} · 수정비율 {ratio or '빈칸'}"
    assert (p["state"], p["why"], p["unsure"]) == ("review", J.GAP, [why, marks])
    note = next(r["note"] for r in p["rows"] if r["day"] == BASE)
    assert note.endswith(f"{why} · {marks}")


@pytest.mark.parametrize("first", [("", "-0.10"), ("4", ""), ("4", "-0.10")])
def test_vanished_mark_is_shown_side_by_side(env, first):
    """분배락 표시가 뒤 응답에서 사라진 날 — 확인 · 추정 · 비율 없는 표시 모두 바뀐 것을 나란히 보인다."""
    only_oci(env)
    code, ratio = first
    gap = {"bar": GOOD, "pred": 180}
    oci_run(env, MORNING, BASE, **{NOW: gap | {"code": code, "ratio": ratio}})
    oci_run(env, "2026-12-24T08:42:00", "2026-12-23", **{NOW: gap})
    r = row_of(state(env, "2026-12-24T08:50:00"), BASE)
    assert (r["status"], r["why"]) == ("need", J.MARK_GONE)
    was = f"수정구분 {code or '빈칸'} · 수정비율 {ratio or '빈칸'}"
    assert "수정구분 빈칸 · 수정비율 빈칸 ↔ " in r["note"] and was in r["note"]


def test_two_opposite_records_show_both_and_what_kiwoom_says(env):
    only_oci(env)
    ex = {"bar": GOOD, "pred": 180, "code": "4", "ratio": "-0.10"}
    oci_run(env, MORNING, BASE, **{NOW: ex})
    manual(env, BASE, GOOD, ex=[BASE])
    manual(env, BASE, GOOD, n="6")
    p = state(env, LATER)["price"]
    assert (p["state"], p["why"]) == ("hold", ST.TWO_SAID)
    told = [(x["source"], x["ex"]) for x in p["values"] if "ex" in x]
    assert sorted(told) == [("manual", False), ("manual", True), ("oci", True)]


@pytest.mark.parametrize("how", ["못 읽음", "이상한 값", "아직 없음"])
def test_official_close_that_was_lost_is_not_called_missing(env, how):
    only_oci(env)
    closes = {PAST: float(SAME[3])}
    if how == "이상한 값":
        closes[BASE] = GOOD[3] + 0.5
    if how == "못 읽음":
        db = env["root"] / "_oci" / "oci.sqlite"
        db.parent.mkdir(parents=True, exist_ok=True)
        db.write_bytes(b"not a db" * 200)
        closes = None
    oci_run(env, MORNING, BASE, closes=closes)
    s = state(env, LATER)
    r = row_of(s, BASE)
    assert (r["status"], r["official"]) == ("ok", [])
    assert r["official_lost"] is (how != "아직 없음")
    if closes:
        assert row_of(s, PAST)["official_lost"] is False
    # 받지 않은 다른 날 — 한 행만 이상한 것이면 그날의 까닭이 아니다
    assert row_of(s, "2026-12-18")["official_lost"] is (how == "못 읽음")
    # 그 수집본의 대상일 뒤 날짜는 아직 올 때가 아니다
    later = state(env, "2026-12-23T16:00:00")
    assert row_of(later, "2026-12-23")["official_lost"] is False


def test_official_close_already_received_is_never_marked_lost(env):
    only_oci(env)
    oci_run(env, "2026-12-22T08:42:00", PAST, closes={PAST: float(SAME[3])})
    (env["root"] / "_oci" / "oci.sqlite").write_bytes(b"not a db" * 200)
    oci_run(env, MORNING, BASE, closes=None)
    s = state(env, LATER)
    past, now = row_of(s, PAST), row_of(s, BASE)
    assert (past["official"], past["official_lost"]) == ([SAME[3]], False)
    assert (now["official"], now["official_lost"]) == ([], True)


def test_plan_whose_base_day_needs_a_check_resumes_after_saving(env):
    """기준일의 전일 대비가 뒤에 바뀌어 확인 필요가 된 모의 — '평가하지 않음'이 아니라 저장하면 이어진다."""
    only_oci(env)
    oci_run(env, MORNING, BASE)
    s = state(env, LATER)
    assert post(env, "/grid-compare/plans", A8.plan_body(s))["outcome"] == "recorded"
    oci_run(env, "2026-12-24T08:42:00", "2026-12-23", **{NOW: {"pred": 180}})
    at = "2026-12-24T08:50:00"
    close = board(env, at).oci.claim(BASE).ohlc[3]

    def rows():
        got, stop, kind = P.plan_rows(board(env, at), BASE, close, "2026-12-23")
        return [d for d, _ in got], stop, kind

    assert board(env, at).days[BASE].status == BS.NEED
    stop = f"기준일 {BASE} 전일 대비가 뒤에 바뀜 — 근거를 저장하면 평가"
    assert rows() == ([], stop, P.STOP_NEED)
    put_rows(env["root"], [(BASE, *board(env, at).oci.claim(BASE).ohlc)], ONCE)
    assert row_of(state(env, at), BASE)["rights"] == {"ex": False, "source": "oci"}
    manual(env, BASE, board(env, at).oci.claim(BASE).ohlc)
    assert rows() == (["2026-12-23"], "", "")
