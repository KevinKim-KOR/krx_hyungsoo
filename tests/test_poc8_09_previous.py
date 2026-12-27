"""POC8-09 '확정된 직전 종가' — 직전 거래일의 상태가 다음 날의 분배락 표시에 미치는 것(검증자 r4 F7 · PLAN §5-1).

직전 종가가 읽혔다는 것과 확정됐다는 것은 다르다. 읽히기만 한 종가로는 다음 날의 분배락 표시를 지우지 않는다.
"""

from __future__ import annotations

import pytest

from app.grid_compare import basis as BS
from app.grid_compare import crosscheck as CC
from app.grid_compare import records as R
from app.grid_price import judge as J
from app.grid_price import ledger as LG
from app.grid_price import settle as ST
from tests import test_poc8_08_api as A8
from tests._poc7_17_support import put_rows
from tests._poc8_08_fixture import add_evidence
from tests._poc8_09_support import raw_row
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
    bar_of,
    board,
    row_of,
)
from tests.test_poc8_09_judge import T0, ver
from tests.test_poc8_09_presave import NOW, ONCE, after_saving

assert env  # 시험 자리(fixture)
AGAIN, THEN = "2026-12-23T09:41:00", "2026-12-23T09:50:00"
THURSDAY = "2026-12-24T08:42:00", "2026-12-24T08:50:00"
MARK = {"bar": GOOD, "code": "4", "ratio": ""}  # 기준가 = 12/21 종가인데 분배락 표시
NEXT = "2026-12-23"


def off5(i: int) -> list[int]:
    return [v + 5 * (j == i) for j, v in enumerate(SAME)]


def told(env, at: str = LATER) -> dict:
    return row_of(state(env, at), BASE)


def files(env) -> int:
    return len(list((env["root"] / R.PLAN_DIR).glob("*.json")))


# ---------------------------------------------------------------- 검증자 재현


@pytest.mark.parametrize("past", ["전일 대비 없음", "직접 확인과 종가 다름"])
def test_mock_does_not_start_after_a_previous_day_that_is_not_settled(env, past):
    """직전일이 불완전하거나 종가가 다투면 표시가 남는다 — 저장 전에 알리고, '분배락 없음'이면 시작하지 않는다."""
    only_oci(env)
    torn = past == "전일 대비 없음"
    if not torn:
        manual(env, PAST, off5(3))
    oci_run(env, MORNING, BASE, **{KEY: {"pred_pre": ...} if torn else {}, NOW: MARK})
    put_rows(env["root"], [(BASE, *GOOD)], ONCE)
    s = state(env, LATER)
    p = s["price"]
    assert (p["state"], p["save"]) == ("review", "ready")
    assert p["why"] == (J.MARK_KEPT if torn else J.NO_PREV)
    assert p["rights"] == {"ex": True, "source": "oci"}
    assert after_saving(env, BASE, GOOD) == {True}
    manual(env, BASE, GOOD, n="8")
    s = state(env, LATER)
    p = s["price"]
    assert (p["state"], p["why"], p["save"]) == ("hold", ST.ODD_KEPT, "none")
    assert p["note"] == "키움 분배락 표시 · 수정구분 4 · 수정비율 빈칸"
    out = post(env, "/grid-compare/plans", A8.plan_body(s))
    assert (out["outcome"], out["code"], files(env)) == ("error", "NO_BASE", 0)


def test_a_late_incomplete_row_of_yesterday_does_not_free_today(env):
    """처음에는 12/21 행이 없어 보류 → 불완전한 12/21 행이 뒤늦게 와도 보류 그대로 → 온전한 행으로 확정돼야 직접 확인을 따른다."""
    only_oci(env)
    manual(env, BASE, GOOD, n="8")
    gone = {k: ... for k in LG.FIELDS}
    oci_run(env, MORNING, BASE, **{KEY: gone, NOW: MARK})
    assert board(env).days[BASE].status == BS.HOLD
    oci_run(env, AGAIN, BASE, **{KEY: {"pred_pre": ...}, NOW: MARK})
    b = board(env, THEN)
    assert (b.days[PAST].status, b.days[BASE].status) == (BS.NEED, BS.HOLD)
    oci_run(env, THURSDAY[0], BASE, **{NOW: MARK})
    b = board(env, THURSDAY[1])
    assert (b.days[PAST].status, b.days[BASE].status) == (BS.OK, BS.OK)


# ---------------------------------------------------------------- 직전일의 상태마다


@pytest.mark.parametrize(
    "cells",
    [
        {"pred_pre": ""},
        {"pred_pre_sig": ...},
        {"pred_pre_sig": "5"},  # 숫자는 상승 · 부호는 하락
        {"upd_rt": ...},
        {"upd_stkpc_tp": None},
        {"high_pric": ""},
        {"cur_prc": ""},
        {"code": "8"},  # 권리 정보를 해석할 수 없는 날
        {"pred": 300},  # 직전 종가와 차이
    ],
)
def test_mark_stays_while_yesterday_needs_a_check(env, cells):
    """직전일이 '확인 필요'면 직접 확인으로 열었어도 표시가 남는다 — 키움 값으로 확정한 종가가 아니다."""
    only_oci(env)
    oci_run(env, MORNING, BASE, **{KEY: cells, NOW: MARK})
    put_rows(env["root"], [(BASE, *GOOD)], ONCE)
    assert board(env).days[PAST].status == BS.NEED
    assert told(env)["rights"] == {"ex": True, "source": "oci"}
    assert after_saving(env, BASE, GOOD) == {True}
    manual(env, PAST, SAME)
    assert board(env).days[PAST].status == BS.OK
    assert after_saving(env, BASE, GOOD) == {True}


@pytest.mark.parametrize(
    "case", ["직접 확인 종가", "직접 확인 고가", "직접 확인 분배락", "공식 종가"]
)
def test_mark_stays_while_yesterday_is_held(env, case):
    """직전일의 근거가 어긋나 보류면 표시가 남는다 — 종가가 같고 고가나 분배락 여부만 달라도."""
    only_oci(env)
    closes = {PAST: float(SAME[3] + 5)} if case == "공식 종가" else None
    if case.startswith("직접 확인"):
        what = case.split()[-1]
        v = {"종가": off5(3), "고가": off5(1)}.get(what, SAME)
        manual(env, PAST, v, ex=[PAST] if what == "분배락" else ())
    oci_run(env, MORNING, BASE, closes=closes, **{NOW: MARK})
    put_rows(env["root"], [(BASE, *GOOD)], ONCE)
    assert board(env).days[PAST].status == BS.HOLD
    assert told(env)["rights"] == {"ex": True, "source": "oci"}
    assert after_saving(env, BASE, GOOD) == {True}


@pytest.mark.parametrize("odd", [None, "분배락 여부"])
def test_mark_meets_the_stored_response_of_yesterday(env, monkeypatch, odd):
    """보관된 키움 응답이 직전일과 어긋나도 그 종가는 확정이 아니다."""
    only_oci(env)
    day, v = "2026-11-11", bar_of("2026-11-11")
    if odd:
        real = ST.kept_rights
        monkeypatch.setattr(ST, "kept_rights", lambda r: {**real(r), KEPT_DAY: {True}})
    oci_run(env, MORNING, BASE, r20261111={"upd_stkpc_tp": "4"})
    b = board(env)
    assert b.days[KEPT_DAY].status == (BS.HOLD if odd else BS.OK)
    # 11/11 의 보관된 행은 표시가 없다 — 표시를 지운 날만 '분배락 없음'으로 열린다
    assert b.oci.claim(day).must_ex is (True if odd else None)
    assert set(CC.opens(b, day, tuple(v), False)) == (set() if odd else {False})


@pytest.mark.parametrize("past", ["정상", "정상 · 직접 확인도 같음", "추정", "분배락"])
def test_settled_previous_close_leaves_a_flat_mark_to_the_direct_check(env, past):
    """직전일이 확정된 날(정상 · 분배락일)은 지금 약속 그대로 — 차이가 없는데 표시만 있으면 직접 확인을 따른다."""
    only_oci(env)
    ex = {"pred": SAME[3] - 83000 + 120, "ratio": "-0.14"}  # 12/18 종가 83,000
    cells = {"추정": ex, "분배락": dict(ex, code="4")}.get(past, {})
    if "직접" in past:
        manual(env, PAST, SAME)
    oci_run(env, MORNING, BASE, **{KEY: cells, NOW: MARK})
    put_rows(env["root"], [(BASE, *GOOD)], ONCE)
    b = board(env)
    assert b.days[PAST].status == (BS.EX if cells else BS.OK)
    r = told(env)
    assert (r["why"], r["rights"]) == (J.MARK_FLAT, None)
    assert after_saving(env, BASE, GOOD) == {False, True}


@pytest.mark.parametrize(
    "cells",
    [
        {"pred_pre_sig": ...},
        {"pred_pre": "100", "pred_pre_sig": "9"},  # 어느 쪽인지 모름
        {"upd_rt": ...},
        {"high_pric": ""},
        {"cur_prc": ""},  # 공식 종가로 셈하면 이어지는 날
    ],
)
def test_an_incomplete_row_of_today_does_not_erase_its_own_mark(env, cells):
    """직전일이 확정이어도 오늘 행이 걸렸으면 표시가 남는다 — 온전한 행이 오면 그때 직접 확인을 따른다."""
    only_oci(env)
    closes = {BASE: float(GOOD[3])}
    oci_run(env, MORNING, BASE, closes=closes, **{NOW: MARK | cells})
    put_rows(env["root"], [(BASE, *GOOD)], ONCE)
    b = board(env)
    assert (b.days[PAST].status, b.days[BASE].status) == (BS.OK, BS.NEED)
    assert told(env)["rights"] == {"ex": True, "source": "oci"}
    assert after_saving(env, BASE, GOOD) == {True}
    at, later = THURSDAY
    oci_run(env, at, BASE, closes=closes, **{NOW: MARK})
    assert (told(env, later)["why"], told(env, later)["rights"]) == (J.MARK_FLAT, None)
    assert after_saving(env, BASE, GOOD, at=later) == {False, True}


# ---------------------------------------------------------------- 표시가 없는 다음 날


@pytest.mark.parametrize("at, want", [("16:30", {False, True}), ("늦게", {False})])
def test_a_disputed_close_says_nothing_about_the_next_day(env, at, want):
    """직전 종가에 다툼이 생긴 뒤에 받은 행으로는 '분배락 없는 날'이라고 안내하지 않는다.

    다툼이 생기기 전에 이미 '정상'으로 받은 날은 잊지 않는다 — 앞날을 다르게 저장해 보류를 풀 수 없게."""
    only_oci(env)
    put_rows(env["root"], [(BASE, *GOOD)], ONCE)
    oci_run(env, MORNING, BASE)
    rec = dict(fetched_at=f"{PAST}T07:00:00Z", ex=None)
    when = f"{PAST}T16:30:00+09:00" if at == "16:30" else "2026-12-23T08:44:00+09:00"
    add_evidence(env["root"], "7" * 32, [[PAST, *off5(3)]], recorded_at=when, **rec)
    b = board(env)
    assert [b.days[d].status for d in (PAST, BASE)] == [BS.HOLD, BS.NEED]
    said = None if len(want) == 2 else {"ex": False, "source": "oci"}
    assert told(env)["rights"] == said
    assert after_saving(env, BASE, GOOD) == want


def test_an_unreadable_direct_value_is_a_disputed_close(env):
    """직접 확인한 값이 원 단위 정수가 아님 — 종가가 같은지 알 수 없으므로 다음 날의 직전 종가로 쓰지 않는다."""
    only_oci(env)
    manual(env, PAST, [*SAME[:3], SAME[3] + 0.5])
    oci_run(env, MORNING, BASE)
    b = board(env)
    assert (b.days[PAST].status, b.days[BASE].status) == (BS.HOLD, BS.NEED)
    put_rows(env["root"], [(BASE, *GOOD)], ONCE)
    assert told(env)["rights"] is None  # 어느 쪽인지 모른다
    assert after_saving(env, BASE, GOOD) == {False, True}


def test_a_stored_response_with_another_close_was_there_first(env):
    """보관된 키움 응답의 종가가 이력과 다름 — 이력보다 먼저 있던 다툼이므로 다음 날이 '이어짐'이라고 말한 적이 없다."""
    only_oci(env)
    v, then = bar_of(KEPT_DAY), "2026-11-11"
    shifted = {"cur_prc": str(v[3] + 5)}
    linked = {"pred_pre": f"+{bar_of(then)[3] - v[3] - 5}"}  # 이력끼리는 이어짐
    oci_run(env, MORNING, BASE, r20261110=shifted, r20261111=linked)
    b = board(env)
    assert b.days[KEPT_DAY].status == BS.HOLD
    c = b.oci.claim(then)
    assert (c.base, c.prev_close, c.must_ex) == (v[3] + 5, None, None)


def test_direct_records_do_not_change_the_shared_verdict_table(env):
    """이력만의 판정 표(근거 식별값과 함께 두 기기가 대조하는 칸)는 이 기기의 직접 확인에 따라 달라지지 않는다."""
    only_oci(env)
    oci_run(env, MORNING, BASE)
    b = board(env)
    mine = b.oci.source()
    assert mine["spans"][-1]["through"] == BASE and b.days[BASE].status == BS.OK
    manual(env, PAST, off5(3))
    b = board(env)
    assert b.days[BASE].status == BS.NEED and b.oci.source() == mine


def test_disputed_close_is_not_carried_to_the_next_day(env):
    """직전 종가가 출처마다 다르면 다음 날을 저절로 정상 · 분배락으로 정하지 않는다. 그다음 날부터는 다시 이어진다."""
    only_oci(env)
    manual(env, PAST, off5(3))
    oci_run(env, THURSDAY[0], NEXT)
    b = board(env, THURSDAY[1])
    assert [b.days[d].status for d in (PAST, BASE, NEXT)] == [BS.HOLD, BS.NEED, BS.OK]
    assert b.days[BASE].why == J.NO_PREV
    manual(env, BASE, GOOD, n="8")  # 직접 확인하면 바로 쓸 수 있음
    b = board(env, THURSDAY[1])
    assert [b.days[d].status for d in (PAST, BASE, NEXT)] == [BS.HOLD, BS.OK, BS.OK]


@pytest.mark.parametrize("i, want", [(0, BS.OK), (1, BS.OK), (3, BS.NEED)])
def test_only_a_disputed_close_stops_the_next_day(env, i, want):
    """시가 · 고가만 다른 날의 종가는 다툼이 없다 — 표시 없는 다음 날은 이어지는 것으로 본다(지나치게 막지 않음)."""
    only_oci(env)
    manual(env, PAST, off5(i))
    oci_run(env, MORNING, BASE)
    b = board(env)
    assert (b.days[PAST].status, b.days[BASE].status) == (BS.HOLD, want)


def test_a_day_that_needs_a_check_does_not_stop_every_later_day(env):
    """확인 필요인 날의 종가도 이어짐을 셈하는 데는 쓴다 — 한 번 걸린 뒤 모든 날이 걸리지 않게."""
    only_oci(env)
    oci_run(env, MORNING, BASE, **{KEY: {"pred_pre": ...}})
    b = board(env)
    assert (b.days[PAST].status, b.days[BASE].status) == (BS.NEED, BS.OK)


# ---------------------------------------------------------------- 정하는 곳 하나(`crosscheck.standing`)

REF = LG.FROM
EVE, OCT = "2026-10-27", "2026-10-29"
BAR = (99000, 101000, 98000, 99500)
HIGH, CLOSE = (99000, 101005, 98000, 99500), (99000, 101000, 98000, 99505)


def raw(bar=BAR, base=99000, **over) -> dict:
    return raw_row(REF, bar, bar[3] - base, **over)


def stand_on(rows, *, fixed=BAR, mine=(), kept=(), checks=(), off=()) -> str:
    """대조용 첫 날(10/28) — 고정 원천 `fixed` · 직접 확인 `mine` · 보관된 응답 `kept` 일 때 그 종가를 얼마나 믿나."""
    days = {EVE: BS.Day(EVE, BS.OK, (99000,) * 4, "")}
    if fixed:
        days[REF] = BS.Day(REF, BS.OK, fixed, "")
    b = BS.Board(days, [], [], {})
    b.checks = list(checks)
    if kept:
        b.kept = {REF: set(kept)}
    early = {REF: set(mine)} if mine else {}
    b.saved = {REF: [(v and v[3], T0) for v in mine]}
    man = ST.Manual(values=tuple(v for v in mine if v))
    stand = CC.standing(b, early, lambda d: man)
    vs = [ver(r, i=i) for i, r in enumerate(rows)]
    c = J.judge_day(REF, vs, [(x, T0) for x in off], None)
    CC.reference_day(b, "이력을 못 읽음")  # 뒤에 판이 보류로 바꾼 다음에 물어도 같은 답
    return stand(c)[0]


def test_reference_day_is_settled_only_when_every_source_agrees():
    """10/28 은 고정 원천이 정한다 — 온전한 키움 행이 있고 모든 근거와 맞을 때만 확정."""
    assert stand_on([raw()]) == J.SURE
    assert stand_on([raw()], mine=[BAR], kept=[BAR], off=[BAR[3]]) == J.SURE
    # 종가가 다르거나 같은지 읽지 못한 근거가 있으면 쓰지 않는다
    held = [{"mine": [CLOSE]}, {"kept": [CLOSE]}, {"fixed": CLOSE}]
    for kw in held + [{"mine": [None]}, {"kept": [BAR, None]}]:
        assert stand_on([raw()], **kw) == J.HELD, kw
    # 종가는 같고 다른 것이 어긋나거나, 고정 원천이 없거나, 키움 행이 걸리면 확정이 아니다
    loose = [
        ({"mine": [HIGH]}, {}),
        ({"kept": [HIGH]}, {}),
        ({"checks": [(REF, REF, [REF])]}, {}),
        ({"fixed": None}, {}),
        ({}, {"pred_pre": ...}),
        ({}, {"pred_pre_sig": "5"}),
        ({}, {"upd_rt": ...}),
        ({}, {"code": "8"}),
        ({}, {"base": 98990}),
    ]
    for kw, cells in loose:
        assert stand_on([raw(**cells)], **kw) == J.LOOSE, (kw, cells)
    assert stand_on([raw(), raw(pred_pre="")]) == J.LOOSE  # 나중 행이 걸림


def test_ledger_alone_settles_a_close_only_on_a_settled_day():
    """이력만 볼 때 — 정상 · 분배락일이면 확정, 확인 필요면 아니다."""
    kinds = {J.OK: J.SURE, J.EX: J.SURE, J.REVIEW: J.LOOSE}
    for kind, want in kinds.items():
        assert J.alone(J.Claim(OCT, kind, BAR)) == want


def test_kept_responses_always_keep_the_mark():
    """앞서 보관한 키움 응답 — 그 파일만으로는 직전 종가가 확정됐는지 모르므로, 이어져 보여도 표시를 남긴다."""

    def two(**cells):
        first, then = raw(), raw(bar=GOOD, base=BAR[3], **cells)
        return ST.kept_rights({"20261028": [first], "20261029": [then]})

    assert two() == {"2026-10-29": {False}}
    assert two(code="4") == {"2026-10-29": {True}}
    assert two(ratio="-0.10") == {"2026-10-29": {True}}
