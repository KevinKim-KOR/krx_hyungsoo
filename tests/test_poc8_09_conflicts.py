"""POC8-09 충돌은 조용히 풀리지 않는다 — 검증자 r1 정정 뒤 반박 검토에서 재현된 경우(판정 · 이력 · 가격판 · 저장 칸)."""

from __future__ import annotations

import itertools
import json
from datetime import datetime, timedelta, timezone

import pytest

from app.grid_compare import basis as BS
from app.grid_compare import price_status as PS
from app.grid_compare import records as R
from app.grid_compare.schedule import Schedule
from app.grid_price import judge as J
from app.grid_price import ledger as LG
from app.grid_price import settle as ST
from app.ml_evidence import daily_price as DP
from app.ml_evidence import store
from tests import test_poc8_08_api as A8
from tests._poc7_17_support import put_basis, put_rows
from tests._poc8_08_fixture import CAL, add_evidence, kst
from tests._poc8_09_support import AUTH, EV, Kiwoom, body, collect, publish, real_body
from tests.test_poc8_09_board import (
    BASE,
    BASIS,
    EVID,
    PAST,
    SAME,
    env,
    manual,
    oci_run,
    only_oci,
    post,
    pull,
    rows_through,
    state,
)
from tests.test_poc8_09_judge import (
    BAR,
    BLANK,
    D,
    EXROW,
    NOTE,
    PREV,
    SHAPES,
    T0,
    day,
    man,
    plain,
    ver,
)

assert env  # 시험 자리(fixture)
MORNING, LATER = "2026-12-23T08:42:00", "2026-12-23T08:50:00"
GOOD = [83100, 83500, 82700, 83200]  # 12/22 네 가격
KEY = "d" + PAST.replace("-", "")
REF = LG.FROM  # 10/28 — 대조용 첫 날


def auth_failure(env, closes=None, at=MORNING) -> None:
    """키움 인증이 실패한 회차(공식 종가 · 공시만 들어옴)를 이 기기로 가져온다."""
    oci = env["root"] / "_oci"
    collect(oci, at, Kiwoom({}, token=AUTH), closes=closes)
    pull(env["root"], oci, at)


def board(env, at=LATER) -> BS.Board:
    return BS.build(env["root"], kst(at), Schedule.load(env["root"]))


def row_of(s: dict, d: str) -> dict:
    return next(r for r in s["price"]["rows"] if r["day"] == d)


# ---------------------------------------------------------------- 판정 한 곳


def test_same_base_but_opposite_marks_show_both_sides():
    """직전일이 뒤늦게 보류된 뒤 같은 기준가에 분배락 표시만 새로 붙은 날 — 이유에 두 쪽이 다 보인다."""
    vs = [ver(plain()), ver(plain(code="4", ratio="-0.14"), i=1)]
    c = J.judge_day(D, vs, [], None, (PREV, T0 + timedelta(hours=1)))
    assert (c.kind, c.why) == (J.CONFLICT, "분배락 판정이 서로 다름")
    assert c.note == f"키움 기준가 {PREV:,}원 · 분배락 표시 없음 ↔ 있음"
    # 공시와 충돌한 날은 두 기준가가 이미 두 쪽 — 키움이 하지 않은 말을 붙이지 않는다
    n = day(ver(plain()), notice=NOTE)
    assert n.note == f"공시 기준가격 95,515원 · 키움 기준가 {PREV:,}원"


def test_every_verdict_carries_its_values_and_rights():
    """합치기가 믿는 짝 — 정상이면 '분배락 아님', 분배락이면 '분배락', 네 값이 정해지면 받은 값도 하나."""
    seen = set()
    two = itertools.product(SHAPES.values(), repeat=2)
    for (a, b), prev, note, split in itertools.product(
        two, (PREV, None), (None, NOTE), (False, True)
    ):
        got = (ver(a), ver(b, i=1)) if split else (ver(a, b),)
        c = day(*got, prev=prev, notice=note)
        seen.add(c.kind)
        if c.kind in (J.OK, J.EX):
            assert c.must_ex is (c.kind == J.EX)
        if c.ohlc is not None:
            assert [v for v, _ in c.values] == [c.ohlc] and not c.differs(c.ohlc)
        if c.kind in (J.OK, J.EX, J.REVIEW) and c.must_ex is not None:
            opposite = ST.settle(man(ex=not c.must_ex), c)
            assert opposite.status == ST.HOLD
    assert seen == {J.OK, J.EX, J.REVIEW, J.CONFLICT}


def test_later_code_does_not_erase_an_earlier_different_one():
    """앞 응답의 다른 코드 · 다른 비율은 마지막에 수정구분 4 가 와도 잊지 않는다(차례와 무관)."""
    other = [dict(EXROW, code="1"), dict(EXROW, ratio="-0.50")]
    for x in other:
        for two in ((x, EXROW), (EXROW, x), (x, BLANK)):
            c = day(ver(plain(**two[0])), ver(plain(**two[1]), i=1))
            assert (c.kind, c.must_ex) == (J.REVIEW, True)
    # 비어 있던 권리 정보가 나중에 채워진 것은 그대로 분배락
    c = day(ver(plain(pred=0)), ver(plain(**EXROW), i=1))
    assert (c.kind, c.by) == (J.EX, J.BY_CODE)


def test_rights_said_while_previous_close_is_unknown_still_bind():
    """직전 종가를 몰라도 키움이 분배락이라 말한 날은 '분배락 없음' 저장으로 열리지 않는다."""
    for row in (plain(**EXROW), plain(**BLANK)):
        c = day(ver(row), prev=None)
        assert (c.kind, c.must_ex) == (J.REVIEW, True)
        assert ST.settle(man(), c).why == ST.ODD_KEPT
        assert ST.settle(man(ex=True), c).status == ST.EX
    for row in (
        plain(),
        plain(**dict(EXROW, code="1")),
        plain(**dict(BLANK, ratio="0.14")),
    ):
        assert day(ver(row), prev=None).must_ex is None


@pytest.mark.parametrize(
    "i, key", [(0, "open_pric"), (1, "high_pric"), (2, "low_pric")]
)
def test_partly_read_row_still_conflicts(i, key):
    """한 칸을 읽지 못한 행도 읽은 칸은 증거다 — 다른 행 · 공식 종가 · 직접 확인과 다르면 보류."""
    odd = plain(bar=(95000, 96000, 94000, 95520), **{key: ""})
    for vs in ((ver(odd), ver(plain(), i=1)), (ver(plain()), ver(odd, i=1))):
        c = day(*vs)
        assert (c.kind, c.why) == (J.CONFLICT, "원가격이 서로 다름")
    c = day(ver(odd), off=(95515,))
    assert (c.kind, c.why) == (J.CONFLICT, "키움 종가와 거래소 공식 종가가 다름")
    c = day(ver(odd))
    want = [95000, 96000, 94000, 95520]
    want[i] = None
    assert (c.kind, c.values, c.partial) == (J.REVIEW, (), ((tuple(want), T0),))
    x = ST.settle(man(), c)
    assert (x.status, x.why) == (ST.HOLD, "직접 확인과 키움 원가격이 다름")
    # 읽은 칸이 모두 같으면 지금처럼 직접 확인을 따른다
    same = day(ver(plain(**{key: ""})))
    assert ST.settle(man(), same).status == ST.OK
    assert day(ver(plain(**{key: ""})), ver(plain(), i=1)).kind == J.OK


# ---------------------------------------------------------------- 읽은 칸은 다른 칸이 빠져도 증거(검증자 r2 F4)

LOW = (
    94000,
    96000,
    93000,
    94465,
)  # 10/29 모양 — 종가 94,465 · 기준가 95,515 = 종가 + 1,050
FIT = dict(bar=LOW, pred=-1050, ratio="-0.14")  # 공시 기준가격과 같은 행
FIVE = dict(bar=LOW, pred=-1045, ratio="-0.14")  # 기준가 95,510 — 공시와 5원 다름
FLAT = dict(bar=LOW, pred=LOW[3] - PREV)  # 직전 종가와 이어짐
CODED = dict(FIT, code="4")
# 한 칸이 빠지거나 걸린 행 — 전일 대비는 읽힌다(종가를 못 읽으면 그날의 다른 근거에서 채움)
DAMAGE = {
    "종가 칸 없음": dict(cur_prc=...),
    "종가 못 읽음": dict(cur_prc=""),
    "비율 글자 이상": dict(upd_rt="-0.14%"),
    "비율 칸 없음": dict(upd_rt=...),
    "비율 못 읽음": dict(upd_rt=None),
    "구분 칸 없음": dict(upd_stkpc_tp=...),
    "구분 못 읽음": dict(upd_stkpc_tp=["4"]),
    "부호 칸 없음": dict(pred_pre_sig=...),
    "부호 못 읽음": dict(pred_pre_sig="9"),
    "부호 어긋남": dict(pred_pre_sig="2"),
    "시가 못 읽음": dict(open_pric=""),
    "고가 칸 없음": dict(high_pric=...),
    "저가 못 읽음": dict(low_pric=None),
}
PLACES = {
    "앞 응답": lambda x, y: (ver(x), ver(y, i=1)),
    "뒤 응답": lambda x, y: (ver(y), ver(x, i=1)),
    "겹친 행": lambda x, y: (ver(x, y),),
}
EVERY_MAN = [
    ST.Manual(),
    man((LOW,)),
    man((LOW,), ex=True),
    man((LOW,), covered=False),
]


@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("damage", [None, *DAMAGE])
@pytest.mark.parametrize(
    "odd, whole, note, why",
    [
        (FIVE, FIT, NOTE, "키움 기준가가 분배락 공시의 기준가격과 다름"),
        (FLAT, FIT, NOTE, "분배락 여부가 공시와 다름"),
        (FLAT, FIT, None, "분배락 판정이 서로 다름"),
        (FLAT, CODED, None, "분배락 판정이 서로 다름"),
        (CODED, FLAT, None, "분배락 판정이 서로 다름"),
    ],
)
def test_a_conflict_survives_a_missing_cell(odd, whole, note, why, damage, place):
    """공시 · 권리 충돌은 그 행의 다른 칸이 빠졌다고 풀리지 않는다 — 어느 자리에서 와도 · 무엇을 저장해도 보류."""
    bad = plain(**odd, **DAMAGE.get(damage, {}))
    c = day(*PLACES[place](bad, plain(**whole)), notice=note)
    assert (c.kind, c.why) == (J.CONFLICT, why)
    assert {ST.settle(m, c).status for m in EVERY_MAN} == {ST.HOLD}
    assert "키움 기준가 9" in c.note and ("공시 기준가격" in c.note) == bool(note)


@pytest.mark.parametrize("damage", DAMAGE)
def test_a_moved_base_in_a_damaged_row_still_asks_to_check(damage):
    """공시가 없는 날 — 앞 행의 기준가가 5원 달랐으면, 그 행의 다른 칸이 빠졌어도 저절로 분배락이 되지 않는다."""
    bad = plain(**dict(FIVE, code="4"), **DAMAGE[damage])
    c = day(ver(bad), ver(plain(**CODED), i=1))
    assert (c.kind, c.why, c.must_ex) == (J.REVIEW, "전일 대비가 뒤에 바뀜", True)


@pytest.mark.parametrize("damage", [None, *DAMAGE])
def test_a_damaged_row_that_agrees_does_not_hold_the_day(damage):
    """빠진 칸 말고는 모두 맞는 행 — 뒤에 온전한 행이 오면 그대로 정해진다(지나치게 막지 않음)."""
    hurt = DAMAGE.get(damage, {})
    for row, note, want in (
        (FIT, NOTE, (J.EX, "notice")),
        (FIT, None, (J.EX, "guess")),
        (CODED, None, (J.EX, "code")),
        (FLAT, None, (J.OK, "")),
    ):
        whole = plain(**row)
        c = day(ver(plain(**row, **hurt)), ver(whole, i=1), notice=note)
        assert (c.kind, c.by) == want
        # 걸린 행이 마지막이면 확인 필요 — 같은 내용의 직접 확인으로 풀린다
        c = day(ver(whole), ver(plain(**row, **hurt), i=1), notice=note)
        assert c.kind == (J.REVIEW if hurt else want[0])
        ok = ST.settle(man((LOW,), ex=want[0] == J.EX), c)
        assert ok.status == (ST.EX if want[0] == J.EX else ST.OK)


@pytest.mark.parametrize("cell", ["pred_pre", "pred_pre_sig"])
def test_only_a_clean_row_confirms_an_ex_day(cell):
    """수정구분 4 가 있어도 칸이 빠진 행은 '확인'이 아니다 — 뒤에 구분이 빈칸으로 오면 추정으로 남는다."""
    c = day(ver(plain(**CODED, **{cell: ...})), ver(plain(**FIT), i=1))
    assert (c.kind, c.by) == (J.EX, "guess")
    assert day(ver(plain(**CODED)), ver(plain(**FIT), i=1)).by == "code"


def test_marks_without_a_readable_base_still_oppose_a_normal_row():
    """전일 대비를 못 읽은 행도 분배락 표시(4 또는 빈칸 + 내린 비율)가 있으면 '이어짐'과 맞선다."""
    for marks in (dict(code="4", ratio="-0.14"), dict(ratio="-0.14")):
        blind = plain(**dict(CODED, code=""), pred_pre="") | {
            "upd_stkpc_tp": marks.get("code", ""),
            "upd_rt": marks["ratio"],
        }
        for vs in (
            (ver(blind), ver(plain(**FLAT), i=1)),
            (ver(plain(**FLAT)), ver(blind, i=1)),
        ):
            c = day(*vs)
            assert (c.kind, c.why) == (J.CONFLICT, "분배락 판정이 서로 다름")
            assert c.note.endswith(" · 분배락 표시 없음 ↔ 있음")
    # 표시도 기준가도 없는 행은 아무 말도 하지 않는다
    silent = plain(bar=LOW, pred_pre="")
    assert day(ver(silent), ver(plain(**CODED), i=1)).kind == J.EX


def test_sign_that_contradicts_keeps_both_readings():
    """부호 글자와 부호 구분이 어긋나면 두 기준가 가운데 하나라도 맞을 때는 충돌로 단정하지 않는다."""
    x = J.read_row(plain(**dict(FIT, pred=1050), pred_pre_sig="5"))
    assert (x.bases, x.base) == ((94465 - 1050, 95515), None)
    assert J.read_row(plain(**FIT, pred_pre_sig="3")).bases == (94465, 95515)
    assert J.read_row(plain(**FIT, pred_pre_sig=...)).bases == (95515,)
    row = plain(**dict(FIT, pred=1050), pred_pre_sig="5")
    c = day(ver(row), notice=NOTE)
    assert (c.kind, c.must_ex) == (J.REVIEW, True)
    assert day(ver(row), ver(plain(**FIT), i=1), notice=NOTE).by == "notice"


def test_the_close_of_an_unsettled_day_is_trusted_until_another_close_arrives():
    """확정하지 못한 직전일의 종가 — 처음 읽은 값을 다른 종가가 올 때까지만 믿는다(일부만 읽힌 행 · 공식 종가 포함)."""
    whole, part = plain(), plain(bar=(95000, 96000, 94000, 95520), open_pric="")
    next_day = T0 + timedelta(days=1)
    assert J._near(day(ver(part), ver(whole, i=1))) == (95520, next_day)
    assert J._near(day(ver(whole), ver(part, i=1))) == (BAR[3], next_day)
    assert J._near(day(ver(whole, part))) is None  # 함께 왔으면 믿은 때가 없음
    # 종가는 모두 같고 시가만 다툰 날 · 공식 종가만 있는 날 = 그 종가는 다툼이 없다
    other = plain(bar=(BAR[0] - 5, *BAR[1:]))
    c = day(ver(whole), ver(other, i=1))
    never = datetime.max.replace(tzinfo=timezone.utc)
    assert (c.kind, J._near(c)) == (J.CONFLICT, (BAR[3], never))
    assert J._near(day(off=(95520,)))[0] == 95520
    assert J._near(day()) is None


# ---------------------------------------------------------------- 분배락 표시는 수정비율이 비어도 남는다(검증자 r3 F6)

# 수정비율 칸이 있을 수 있는 모습 — 없음 · 못 읽음(둘) · 빈칸 · 맞음 · 안 맞음 · 0 · 양수
RATIOS = (..., None, "-0.14%", "", "-0.14", "-0.50", "0.00", "0.14")
UNCODED = (..., None, "")
MARKED = [
    *itertools.product(("4", " 4 ", "4,1", "1,4"), RATIOS),
    *itertools.product(UNCODED, ("-0.14", "-0.50")),
]
UNMARKED = [
    *itertools.product(("1", "8", "14", "1,8"), RATIOS),
    *itertools.product(UNCODED, (..., None, "-0.14%", "", "0.00", "0.14")),
]
# 직전 종가와 이어진다고 읽히지 않는 전일 대비 — 비율과 맞음 · 5원 다름 · 기준가가 더 높음 · 못 읽음 · 부호가 어긋남
APART = [
    dict(pred=-1050),
    dict(pred=-1045),
    dict(pred=-1300),
    dict(pred=-1050, pred_pre=""),
    dict(pred=LOW[3] - PREV, pred_pre_sig="2"),
]


def _marks(code, ratio, **kw) -> dict:
    return plain(bar=LOW, upd_stkpc_tp=code, upd_rt=ratio, **kw)


@pytest.mark.parametrize("code, ratio", MARKED)
def test_ex_mark_holds_a_no_ex_save_whatever_the_other_cells_say(code, ratio):
    """키움이 분배락을 표시한 날은 '분배락 없음' 저장으로 열리지 않는다 — 직전 종가를 몰라도 · 비율이 비거나 안 맞아도."""
    rows = [(kw, prev) for kw in APART for prev in (None, PREV)]
    rows.append((FLAT, None))  # 직전 종가를 모르면 이어지는지도 모른다
    for kw, prev in rows:
        row = _marks(code, ratio, **{k: v for k, v in kw.items() if k != "bar"})
        c = day(ver(row), prev=prev)
        assert (c.must_ex, c.ex_seen) == (True, True)
        shut = ST.settle(man((LOW,)), c)
        assert (shut.status, shut.ohlc) == (ST.HOLD, None)
        assert ST.settle(man((LOW,), ex=True), c).status == ST.EX
        # 앞이나 뒤에 '이어짐'이 와도 표시는 지워지지 않는다
        if prev is not None:
            for place in PLACES.values():
                x = day(*place(row, plain(**FLAT)))
                assert (x.kind, x.why) == (J.CONFLICT, "분배락 판정이 서로 다름")


@pytest.mark.parametrize("code, ratio", MARKED)
def test_ex_mark_on_a_continuing_day_is_left_to_the_direct_check(code, ratio):
    """기준가 = 직전 종가인데 분배락 표시가 있는 날은 해석할 수 없다 — 확인 필요 · 어느 쪽이든 직접 확인을 따른다(PLAN §5-1).

    권리 칸을 읽지 못한 행은 온전한 행이 아니므로 표시를 지우지 않는다(보류)."""
    c = day(ver(_marks(code, ratio, pred=LOW[3] - PREV)))
    torn = code in (..., None) or ratio in (..., None, "-0.14%")
    want = (J.REVIEW, True if torn else None, torn)
    assert (c.kind, c.must_ex, c.ex_seen) == want
    assert ST.settle(man((LOW,)), c).status == (ST.HOLD if torn else ST.OK)
    assert ST.settle(man((LOW,), ex=True), c).status == ST.EX


@pytest.mark.parametrize("code, ratio", UNMARKED)
def test_other_rights_cells_do_not_become_an_ex_mark(code, ratio):
    """분배락이 아닌 수정구분 · 읽지 못한 비율 · 0 이나 양수 비율은 분배락이라는 말이 아니다(지나치게 막지 않음)."""
    for kw, prev in itertools.product(APART[:4], (None, PREV)):
        c = day(ver(_marks(code, ratio, **kw)), prev=prev)
        assert (c.kind, c.must_ex, c.ex_seen) == (J.REVIEW, None, False)
        assert ST.settle(man((LOW,)), c).status == ST.OK


def test_only_one_code_and_a_fitting_ratio_confirm_an_ex_day():
    """표시가 있다는 것과 '분배락 확인'은 다르다 — 확인은 코드가 4 하나이고 비율까지 맞을 때만."""
    sure = [m for m in MARKED if day(ver(_marks(*m, pred=-1050))).by == "code"]
    assert sure == [("4", "-0.14"), (" 4 ", "-0.14")]
    # 확인한 뒤 비율만 빠진 응답이 와도 수정구분 4 는 남아 있다 — '표시가 빠짐'이라고 적지 않는다
    first, then = _marks("4", "-0.14", pred=-1050), _marks("4", "", pred=-1050)
    c = day(ver(first), ver(then, i=1))
    assert (c.kind, c.why, c.must_ex) == (J.REVIEW, J.OTHER_RIGHTS, True)
    gone = day(ver(first), ver(_marks("", "", pred=-1050), i=1))
    assert (gone.why, gone.must_ex) == ("앞서 온 분배락 표시가 빠짐", True)


@pytest.mark.parametrize("place", PLACES)
def test_a_row_without_close_does_not_hide_the_close_of_its_twin(place):
    """종가 칸이 빠진 행과 온전한 행이 한 행으로 읽힐 때 — 공식 종가가 달라 종가를 하나로 못 정해도 온전한 행의 종가로 셈한다."""
    for row, seen in ((CODED, True), (FLAT, False)):
        blind, whole = plain(**row, cur_prc=...), plain(**row)
        c = day(*PLACES[place](blind, whole), off=(LOW[3] + 5,))
        assert (c.kind, c.why, c.ex_seen) == (J.CONFLICT, J.NOT_OFFICIAL, seen)
        one = J.merged([J.read_row(x) for x in (blind, whole)])
        assert [x.base for x in one] == [J.read_row(whole).base]


CELLS = ["open_pric", "high_pric", "low_pric", "cur_prc", "pred_pre", "pred_pre_sig"]


@pytest.mark.parametrize("cell", CELLS)
def test_a_cell_is_unread_the_same_way_however_it_is_broken(cell):
    """가격 · 전일 대비 칸은 없든 · 비었든 · 글자가 이상하든 같은 판정이다(빈칸에 뜻이 있는 것은 권리 칸뿐)."""
    rows = [_marks(c, r, **kw) for c, r in MARKED + UNMARKED for kw in APART[:2]]
    rows.append(plain(**FLAT))
    others = [(), (plain(**FLAT),), (plain(**FIT),), (plain(**CODED),)]
    for row, other, prev, note in itertools.product(
        rows, others, (None, PREV), (None, NOTE)
    ):
        said = set()
        for bad in (..., "", None, "x"):
            hurt = {k: v for k, v in (row | {cell: bad}).items() if v is not ...}
            vs = [ver(hurt), *(ver(x, i=1) for x in other)]
            c = day(*vs, prev=prev, notice=note)
            ends = tuple(ST.settle(m, c).status for m in EVERY_MAN)
            said.add((c.kind, c.must_ex, c.ex_seen, c.by, ends))
        assert len(said) == 1


@pytest.mark.parametrize("known", [False, True])
@pytest.mark.parametrize("ratio", ["", "0.00", "-0.10", "-0.50", ...])
def test_mock_does_not_start_on_a_marked_day_saved_as_no_ex(env, ratio, known):
    """검증자 재현 — 직전 거래일의 키움 행이 없고 수정구분 4 인 날. 저장 전에 알리고, '분배락 없음'이면 시작하지 않는다.

    직전 거래일의 공식 종가를 받아 기준가와 같아 보여도(`known`) 같다 — 키움 값으로 확정한 직전 종가가 아니다."""
    only_oci(env)
    manual(env, PAST, SAME)
    rows = [r for r in rows_through(env["root"], BASE) if r["dt"] != "20261221"]
    mark = {"upd_stkpc_tp": "4", "upd_rt": ratio}
    rows[0] = {k: v for k, v in (rows[0] | mark).items() if v is not ...}
    assert rows[0]["dt"] == "20261222"
    put_rows(env["root"], [(BASE, *GOOD)], "2026-12-22T08:00:00Z")
    collect(
        env["root"] / "_oci",
        MORNING,
        Kiwoom(body(rows)),
        closes={BASE: float(GOOD[3])} | ({PAST: float(SAME[3])} if known else {}),
    )
    pull(env["root"], env["root"] / "_oci", MORNING)
    p = state(env, LATER)["price"]
    assert (p["state"], p["save"]) == ("review", "ready")
    assert p["rights"] == {"ex": True, "source": "oci"}
    manual(env, BASE, GOOD, n="8")
    s = state(env, LATER)
    p, r = s["price"], row_of(s, BASE)
    assert (s["forward"]["base_ok"], p["state"], p["why"]) == (
        False,
        "hold",
        ST.ODD_KEPT,
    )
    assert {v["source"]: v["ex"] for v in r["values"] if "ex" in v} == {
        "oci": True,
        "manual": False,
    }
    told = "못 읽음" if ratio is ... else ratio or "빈칸"
    assert p["note"] == f"키움 분배락 표시 · 수정구분 4 · 수정비율 {told}"
    out = post(env, "/grid-compare/plans", A8.plan_body(s))
    assert (out["outcome"], out["code"]) == ("error", "NO_BASE")
    assert not list((env["root"] / R.PLAN_DIR).glob("*.json"))


# ---------------------------------------------------------------- 이력 읽기


def test_lost_ledger_is_a_problem_even_without_an_older_bundle(env):
    """이력을 잇지 못한 묶음만 받은 기기 — 앞 묶음이 없어도 직접 확인 값으로 몰래 열리지 않는다."""
    root, oci = env["root"], env["root"] / "_oci"
    only_oci(env)
    manual(env, BASE, GOOD)
    k = Kiwoom(body(rows_through(root, BASE)))
    _, sec = collect(oci, MORNING, k, closes={BASE: 83205.0})
    store.object_path(oci / EV, sec["ledger"]).write_bytes(b"x")
    rid, sec = collect(oci, "2026-12-23T09:41:00", k)
    assert sec["ledger"] is None
    assert pull(root, oci, "2026-12-23T09:41:00")["pulled"] == [rid]
    s = state(env, "2026-12-23T09:50:00")
    p = s["price"]
    assert (s["forward"]["base_ok"], p["state"], p["fix"], p["save"]) == (
        False,
        "failed",
        "check",
        "none",
    )
    assert p["reason"].startswith("OCI 수집본에 가격 근거 이력이 없음 · ")
    now = kst("2026-12-23T09:50:00")
    assert LG.latest(root / EV, now, building=True).problem == ""


def test_bundle_from_an_ahead_clock_is_not_trusted_as_newest(env):
    """OCI 시계가 한 번 앞서 간 묶음 — 그 뒤 진짜 회차의 충돌이 숨거나 사라지지 않게 쌓기와 읽기를 함께 멈춘다."""
    root, oci = env["root"], env["root"] / "_oci"
    only_oci(env)
    collect(oci, "2026-12-22T08:42:00", Kiwoom(body(rows_through(root, PAST))))
    collect(oci, "2026-12-24T01:00:00", Kiwoom({}, token=AUTH))
    bar = {"bar": [83000, 83405, 82600, 83100]}
    k = Kiwoom(body(rows_through(root, BASE, **{KEY: bar})))
    _, sec = collect(oci, MORNING, k)
    assert (sec["ledger"], k.calls) == (None, []) and LG.AHEAD in sec["reason"]
    pull(root, oci, MORNING)
    p = state(env, LATER)["price"]
    assert (p["state"], p["fix"], p["reason"]) == ("failed", "clock", LG.AHEAD)
    # 그 시각이 지난 다음 회차부터 이어 쌓고, 그때 온 충돌을 그대로 본다
    k = Kiwoom(body(rows_through(root, "2026-12-23", **{KEY: bar})))
    _, sec = collect(oci, "2026-12-24T08:42:00", k)
    assert sec["ledger"] and pull(root, oci, "2026-12-24T08:42:00")["status"]
    r = row_of(state(env, "2026-12-24T08:50:00"), PAST)
    assert (r["status"], r["why"]) == ("hold", "원가격이 서로 다름")


@pytest.mark.parametrize("began, made", [(0, 60), (60, 0)])
def test_bundle_named_or_published_ahead_is_a_clock_problem_too(tmp_path, began, made):
    """시작(이름) · 공개 시각 어느 쪽이든 지금보다 뒤면 — 회차 도중에 시계가 바뀐 때도."""
    t = kst(MORNING)
    rid = store.new_run_id(t + timedelta(minutes=began))
    publish(tmp_path / EV, rid, t + timedelta(minutes=made), DP._section(), [])
    for building in (False, True):
        got = LG.latest(tmp_path / EV, kst(LATER), building=building)
        assert (got.problem, got.fix) == (LG.AHEAD, LG.FIX_CLOCK)


# ---------------------------------------------------------------- 가격판


@pytest.mark.parametrize("closes", [(None, 95655.0), (95655.0, 95650.0)])
def test_reference_day_official_conflict_is_held_and_shown(env, closes):
    """10/28 — 봉인 값이 있어도 공식 종가가 다르거나 두 번 다르게 오면 보류 · 두 쪽을 표에 보인다."""
    only_oci(env)
    c = [{} if x is None else {REF: x} for x in closes]
    oci_run(env, "2026-12-22T08:42:00", PAST, closes=c[0])
    oci_run(env, MORNING, BASE, closes=c[1])
    s = state(env, LATER)
    r = row_of(s, REF)
    assert r["status"] == "hold" and "공식 종가" in r["why"]
    assert 95655 in r["official"] and r["official_same"] is False
    assert REF in [x["day"] for x in s["price"]["past"]]
    assert not any(x["first"] <= REF <= x["last"] for x in s["segments"])


@pytest.mark.parametrize("how", ["키움 인증 실패", "10/28 행만 빠짐", "10/28 행 있음"])
@pytest.mark.parametrize("close, held", [(95655.0, True), (95650.0, False)])
def test_reference_day_meets_the_official_close_without_a_kiwoom_row(
    env, how, close, held
):
    """검증자 r2 F5 — 10/28 키움 행을 새로 받지 못해도 보관 종가와 거래소 공식 종가를 견준다."""
    only_oci(env)
    root, oci = env["root"], env["root"] / "_oci"
    rows = [
        r
        for r in rows_through(root, BASE)
        if how == "10/28 행 있음" or r["dt"] != "20261028"
    ]
    k = Kiwoom({}, token=AUTH) if how == "키움 인증 실패" else Kiwoom(body(rows))
    collect(oci, MORNING, k, closes={REF: close})
    pull(root, oci, MORNING)
    b = board(env)
    assert b.days[REF].status == (BS.HOLD if held else BS.OK)
    window, why = b.window("2026-10-26", REF)
    assert (window is None) == held
    if not held:
        return
    assert why == "2026-10-28 보관 종가와 거래소 공식 종가가 다름"
    s = state(env, LATER)
    r = row_of(s, REF)
    assert REF in [x["day"] for x in s["price"]["past"]]
    assert (r["official"], r["official_same"]) == ([95655], False)
    told = {v["source"]: v.get("close") or v["ohlc"][3] for v in r["values"]}
    assert told["fixed"] == 95650 and told["official"] == 95655


def test_reference_day_marked_as_ex_by_kiwoom_is_held(env):
    """10/28 — 가격이 같아도 이력의 키움 행이 분배락이라 하면 보관한 원가격(분배락 아님)과 맞선다."""
    only_oci(env)
    marks = {"upd_stkpc_tp": "4", "upd_rt": "-0.10"}
    oci_run(env, MORNING, BASE, r20261028=marks)
    s = state(env, LATER)
    r = row_of(s, REF)
    assert (r["status"], r["why"]) == ("hold", ST.ODD_FIXED)
    told = {x["source"]: x["ex"] for x in r["values"] if "ex" in x}
    assert told == {"oci": True, "fixed": False}


@pytest.mark.parametrize("by", ["oci", "manual"])
def test_rights_opposite_to_the_stored_kiwoom_response_are_held(env, by):
    """보관한 키움 응답이 '이어짐'이라 한 날을 뒤의 근거가 분배락이라 함 — 가격이 같아도 보류(두 쪽을 보임)."""
    only_oci(env)
    d = "2026-12-04"
    got = {r["dt"]: r for r in real_body()["result_list"]}
    v = [
        abs(int(got["20261204"][k]))
        for k in ("open_pric", "high_pric", "low_pric", "cur_prc")
    ]
    prev = abs(int(got["20261203"]["cur_prc"]))
    if by == "manual":
        manual(env, d, v, ex=[d])
    else:
        gap = {"pred_pre": str(v[3] - prev + 87), "upd_stkpc_tp": "4"}
        oci_run(env, MORNING, BASE, r20261204=gap | {"upd_rt": "-0.10"})
    b = board(env)
    assert (b.days[d].status, b.days[d].why) == (BS.HOLD, ST.ODD_FIXED)
    told = {x["source"]: x["ex"] for x in PS._values(b, d) if "ex" in x}
    assert told == {by: True, "fixed": False}
    assert row_of(state(env, LATER), d)["status"] == "hold"


def test_stored_response_with_two_closes_says_nothing_about_the_next_day():
    a, b = PREV, PREV - 100
    two = [plain(bar=(a, a, b, a), pred=0), plain(bar=(a, a, b, b), pred=0)]
    nxt = [plain(pred=BAR[3] - a), plain(pred=BAR[3] - b)]
    assert "2026-10-30" not in ST.kept_rights({"20261029": two, "20261030": nxt})
    assert ST.kept_rights({"20261029": two[:1], "20261030": nxt[:1]}) == {
        "2026-10-30": {False}
    }


def test_stored_kiwoom_response_speaks_only_for_days_it_can_compare():
    row = {"dt": "x", **plain(**CODED)}
    told = ST.kept_rights(
        {
            "20261028": [plain(bar=(95600, 95900, 95300, PREV))],
            "20261029": [row],
            "20261030": [plain(bar=LOW, pred=0)],
            "20261102": [plain(bar=LOW, pred=0, code="1")],
        }
    )
    assert told == {"2026-10-29": {True}, "2026-10-30": {False}}


@pytest.mark.parametrize("damage", ["비율 칸 없음", "부호 칸 없음", "시가 못 읽음"])
def test_oct29_missing_cell_does_not_lose_the_notice_conflict(env, damage):
    """검증자 r2 F4 — 첫 응답이 공시 기준가격과 5원 다르고 한 칸이 빠짐 · 둘째 응답은 공시와 같음."""
    only_oci(env)
    first = {"pred_pre": "-1045", **DAMAGE[damage]}
    oci_run(env, "2026-12-22T08:42:00", PAST, r20261029=first)
    oci_run(env, MORNING, BASE)  # 실제 행 — 전일 대비 −1,050 · 기준가 95,515
    b = board(env)
    x = b.days["2026-10-29"]
    assert (x.status, x.why) == (
        BS.HOLD,
        "키움 기준가가 분배락 공시의 기준가격과 다름",
    )
    assert b.window("2026-10-30", "2026-12-04")[0] is None
    r = row_of(state(env, LATER), "2026-10-29")
    assert r["note"] == ("공시 기준가격 95,515원 · 키움 기준가 95,510원 ↔ 95,515원")


def test_reference_day_is_held_while_the_ledger_is_unreadable(env):
    """10/28 도 이력이 담는 날 — 이력이 손상된 동안 앞서 본 충돌이 풀리지 않게 함께 보류하고, 고치면 돌아온다."""
    only_oci(env)
    _, sec = oci_run(env, MORNING, BASE)
    assert board(env).days[REF].status == BS.OK
    p = store.object_path(env["root"] / EV, sec["ledger"])
    raw = p.read_bytes()
    p.write_bytes(b"x")
    assert board(env).days[REF].status == BS.HOLD
    b = board(env)
    assert b.segments()[-1].last == "2026-10-27"
    assert (
        REF not in b.fixed
    )  # 다툰 값이 있는 날이 아님 — 상세 표에 두 값으로 넣지 않는다
    p.write_bytes(raw)
    assert board(env).days[REF].status == BS.OK


def test_guess_after_normal_is_not_opened_by_an_earlier_manual_save(env):
    """정상으로 온 뒤 '분배락 없음'으로 저장한 날에 추정이 도착 — 저장 기록이 이를 덮지 않는다."""
    only_oci(env)
    oci_run(env, "2026-12-22T08:42:00", PAST)
    manual(env, PAST, SAME)
    guess = {"pred": 180, "code": "", "ratio": "-0.10"}
    oci_run(env, MORNING, BASE, **{KEY: guess})
    s = state(env, LATER)
    r = row_of(s, PAST)
    assert (r["status"], r["why"]) == ("hold", "분배락 판정이 서로 다름")
    assert r["note"] == "키움 기준가 82,920원 ↔ 83,000원"
    assert PAST in [x["day"] for x in s["price"]["past"]]


@pytest.mark.parametrize("kiwoom", [False, True])
def test_manual_records_that_disagree_on_rights_are_held(env, kiwoom):
    only_oci(env)
    manual(env, BASE, GOOD, ex=[BASE])
    manual(env, BASE, GOOD, n="8", at="16:40")
    if kiwoom:
        blank = {"pred": 180, "code": "", "ratio": "-0.10"}
        oci_run(env, MORNING, BASE, d20261222=blank)
    x = board(env).days[BASE]
    assert (x.status, x.why) == ("hold", "직접 확인 기록끼리 분배락 여부가 다름")


def test_manual_record_against_the_checked_price_batch_is_held(env):
    """앞서 분배락 없음까지 확인한 가격 묶음과 반대인 직접 확인 기록."""
    batch = json.loads((env["root"] / BASIS).read_bytes())["batches"][-1]
    d = batch["ex_checked_through"]
    assert d not in batch["ex_dates"]
    (env["root"] / EVID).unlink()
    manual(env, d, GOOD, ex=[d])
    assert board(env).days[d].why == "직접 확인 기록끼리 분배락 여부가 다름"


# ---------------------------------------------------------------- 저장해도 풀리지 않는 날에는 저장을 권하지 않음


def test_save_is_not_offered_against_the_stored_kiwoom_response(env):
    only_oci(env)
    real = next(r for r in real_body()["result_list"] if r["dt"] == "20261204")
    keys = ("open_pric", "high_pric", "low_pric", "cur_prc")
    v = [abs(int(real[k])) for k in keys]
    for close, save in ((v[3] - 5, "differs"), (v[3], "ready")):
        put_rows(env["root"], [("2026-12-04", *v[:3], close)], "2026-12-04T08:00:00Z")
        p = state(env, "2026-12-04T17:30:00")["price"]
        assert (p["day"], p["state"], p["save"]) == ("2026-12-04", "waiting", save)


def test_save_is_not_offered_against_an_earlier_manual_record(env):
    only_oci(env)
    manual(env, BASE, [*GOOD[:3], 83205], covered=False)
    for close, save in ((83200, "differs"), (83205, "ready")):
        put_rows(env["root"], [(BASE, *GOOD[:3], close)], "2026-12-22T08:00:00Z")
        assert state(env, "2026-12-22T17:30:00")["price"]["save"] == save


def test_known_rights_conflict_is_held_before_asking_to_save(env):
    """다른 날 기록의 확인 범위가 이미 '분배락'이라 한 날에 키움이 정상으로 옴 — 저장으로 풀리지 않으므로 보류."""
    only_oci(env)
    add_evidence(
        env["root"],
        "9" * 32,
        [["2026-12-18", 82900, 83300, 82500, 83000]],
        fetched_at="2026-12-18T07:00:00Z",
        recorded_at="2026-12-22T16:30:00+09:00",
        ex={"from": "2026-12-18", "through": BASE, "ex_dates": [BASE]},
    )
    put_rows(env["root"], [(BASE, *GOOD)], "2026-12-22T08:00:00Z")
    oci_run(env, "2026-12-23T08:42:00", BASE, d20261222={"pred": 180})
    p = state(env, LATER)["price"]
    assert (p["state"], p["save"]) == ("review", "ready")  # 아직 권리 정보가 없음
    oci_run(env, "2026-12-24T08:42:00", "2026-12-23")
    r = row_of(state(env, "2026-12-24T08:50:00"), BASE)
    assert (r["status"], r["why"]) == ("hold", ST.ODD_KEPT)
    assert {x["source"]: x["ex"] for x in r["values"] if "ex" in x} == {
        "oci": False,
        "manual": True,
    }


def test_row_with_unread_cells_shows_what_was_read(env):
    """읽지 못한 칸은 비우고 읽은 칸은 그대로 — 직접 확인 값을 키움 값처럼 보이지 않는다."""
    only_oci(env)
    manual(env, BASE, GOOD)
    odd = {"bar": [*GOOD[:3], 83205], "open_pric": ""}
    oci_run(env, MORNING, BASE, d20261222=odd)
    s = state(env, LATER)
    r = row_of(s, BASE)
    assert (s["forward"]["base_ok"], r["status"], r["source"]) == (False, "hold", "oci")
    assert r["ohlc"] == [None, 83500, 82700, 83205]
    assert [v["ohlc"] for v in r["values"]] == [r["ohlc"], GOOD]
    assert s["price"]["known"][BASE]["ohlc"] == [r["ohlc"]]


def test_row_with_only_the_close_unread_does_not_claim_a_difference(env):
    """종가 칸을 읽지 못했으면 공식 종가와 같다고도 다르다고도 적지 않는다."""
    only_oci(env)
    odd = {"cur_prc": ""}
    oci_run(env, MORNING, BASE, closes={BASE: GOOD[3]}, d20261222=odd)
    r = row_of(state(env, LATER), BASE)
    assert (r["ohlc"], r["official"]) == ([*GOOD[:3], None], [GOOD[3]])
    assert r["official_same"] is None


# ---------------------------------------------------------------- 빠진 칸은 그날의 다른 근거로 채워 읽는다(반박 검토)


@pytest.mark.parametrize("where", ["공식 종가", "직접 확인", "둘째 응답"])
def test_base_is_read_even_when_the_close_cell_is_missing(where):
    """종가 칸이 없어도 전일 대비는 읽혔다 — 종가를 다른 근거에서 알면 기준가가 되고, 공시와 5원 다르면 보류."""
    blind = plain(**FIVE, cur_prc="")
    if where == "공식 종가":
        c = day(ver(blind), notice=NOTE, off=(LOW[3],))
    elif where == "둘째 응답":
        c = day(ver(blind), ver(plain(**FIT), i=1), notice=NOTE)
    else:
        c = J.judge_day(D, [ver(blind)], [], PREV, None, NOTE, close=LOW[3])
    assert (c.kind, c.why) == (
        J.CONFLICT,
        "키움 기준가가 분배락 공시의 기준가격과 다름",
    )
    assert "키움 기준가 95,510원" in c.note
    # 종가를 어디서도 모르면 견줄 기준가가 없다 · 종가가 둘로 갈리면 어느 쪽으로도 셈하지 않는다
    assert day(ver(blind), notice=NOTE).kind == J.REVIEW
    assert day(ver(blind), off=(LOW[3], 1)).rows[0].bases == ()


def test_rights_of_a_row_without_close_bind_the_manual_check(env):
    """종가 칸이 빠진 정상 행 + 분배락으로 저장한 직접 확인 — 그 종가로 셈한 기준가가 직전 종가와 같으므로 보류."""
    only_oci(env)
    manual(env, BASE, GOOD, ex=[BASE])
    oci_run(env, MORNING, BASE, d20261222={"cur_prc": ...})
    x = board(env).days[BASE]
    assert (x.status, x.why) == (BS.HOLD, ST.ODD_KEPT)


def test_flat_sign_alone_means_the_base_is_the_close():
    """부호 구분이 보합이면 전일 대비 숫자가 없어도 기준가 = 종가."""
    flat = plain(bar=(95000, 96000, 94000, PREV), pred=0, pred_pre=...)
    assert J.read_row(flat).bases == (PREV,)
    c = day(ver(flat))
    assert (c.kind, c.must_ex) == (J.REVIEW, False)
    assert ST.settle(man(((95000, 96000, 94000, PREV),), ex=True), c).status == "hold"


def test_sign_direction_alone_can_deny_the_notice():
    """숫자가 없어도 '상승'이면 기준가는 종가보다 낮다 — 종가보다 높은 공시 기준가격과 함께 있을 수 없다."""
    up = plain(**FIT, pred_pre="", pred_pre_sig="2")
    c = day(ver(up), ver(plain(**FIT), i=1), notice=NOTE)
    assert (c.kind, c.note) == (
        J.CONFLICT,
        "공시 기준가격 95,515원 · 키움 기준가 95,515원 ↔ 94,465원보다 낮음(상승 표시)",
    )
    down = plain(**FIT, pred_pre="", pred_pre_sig="5")
    assert day(ver(down), ver(plain(**FIT), i=1), notice=NOTE).by == "notice"


@pytest.mark.parametrize("text", ["-0.14%", "−0.14", "-.14", "약 -0.14"])
def test_ratio_that_is_not_a_number_is_unread_not_different(text):
    c = day(ver(plain(**CODED, upd_rt=text)))
    assert (c.kind, c.why, c.must_ex) == (
        J.REVIEW,
        "수정구분 · 수정비율을 읽을 수 없음",
        True,
    )
    both = day(ver(plain(**CODED, upd_rt=text)), ver(plain(**CODED), i=1))
    assert (both.kind, both.by) == (J.EX, "code")


@pytest.mark.parametrize(
    "gone", [("cur_prc",), ("pred_pre", "pred_pre_sig"), ("upd_stkpc_tp",)]
)
@pytest.mark.parametrize("code", ["1", "4"])
def test_partial_copy_of_a_row_says_nothing_new(gone, code):
    """온전한 행의 일부만 온 사본 — 온전한 행만 있을 때와 같은 판정 · 같은 저장 결과."""
    whole = plain(bar=LOW, pred=LOW[3] - PREV, code=code, ratio="-0.14")
    part = plain(
        bar=LOW,
        pred=LOW[3] - PREV,
        code=code,
        ratio="-0.14",
        **{k: ... for k in gone},
    )
    alone = day(ver(whole))
    assert (alone.kind, alone.must_ex) == (J.REVIEW, None)
    for vs in (
        (ver(part), ver(whole, i=1)),
        (ver(whole), ver(part, i=1)),
        (ver(part, whole),),
    ):
        c = day(*vs)
        assert (c.kind, c.must_ex) == (J.REVIEW, None)
        for ex in (False, True):
            assert ST.settle(man((LOW,), ex=ex), c).status == ("ex" if ex else "ok")
    # 서로 다른 칸이 빠진 두 사본도 합쳐 읽는다 — 온전한 행이 온 것은 아니므로 분배락 표시는 남는다
    two = day(
        ver(plain(bar=LOW, pred=LOW[3] - PREV, code=code, ratio="-0.14", pred_pre="")),
        ver(plain(bar=LOW, pred=LOW[3] - PREV, upd_stkpc_tp=..., upd_rt=...), i=1),
    )
    assert (two.kind, two.must_ex) == (J.REVIEW, True if code == "4" else None)
    # 합친 행은 온전한 행이 하나라도 있으면 온전하고, 모두 걸렸으면 걸린 행이다
    a, b = J.read_row(part), J.read_row(whole)
    assert [x.bad for x in J.merged([a, b])] == [""]
    assert [x.bad for x in J.merged([a, a])] == [a.bad] != [""]
    # 셋째 행이 정말 다르면 사본은 빼고 온전한 행끼리 견준다
    other = plain(bar=LOW, pred=LOW[3] - PREV, code="7", ratio="-0.14")
    three = day(ver(part), ver(whole, i=1), ver(other, i=2))
    assert (three.kind, three.must_ex) == (J.REVIEW, None)


def test_close_read_from_an_incomplete_previous_day_still_speaks():
    """직전일의 시가 칸만 빠졌어도 종가는 읽혔다 — 이어진 행과 분배락 행이 함께 온 날은 보류로 남는다."""
    near = (PREV, datetime.max.replace(tzinfo=timezone.utc))
    vs = (ver(plain(**FLAT)), ver(plain(**CODED), i=1))
    c = J.judge_day(D, vs, [], None, near)
    assert (c.kind, c.why) == (J.CONFLICT, "분배락 판정이 서로 다름")
    # 확정하지 못한 종가로 새로 '정상 · 분배락'을 정하지는 않는다
    for row, must in ((FLAT, False), (CODED, True)):
        c = J.judge_day(D, [ver(plain(**row))], [], None, near)
        assert (c.kind, c.must_ex) == (J.REVIEW, must)
    # 직전 종가를 모르는 날의 분배락 표시는 읽힌 종가와 맞지 않아도 그대로 묶는다(더할 뿐 빼지 않음)
    c = J.judge_day(D, [ver(plain(**CODED))], [], None, (LOW[3], near[1]))
    assert c.must_ex is True


def test_reason_names_what_really_changed():
    """'표시가 빠짐'은 정말 빠졌을 때만 — 직전일이 보류됐거나 비율만 바뀐 날은 그 이유를 적고 앞뒤를 나란히 보인다."""
    near = (PREV, T0 + timedelta(hours=1))
    c = J.judge_day(D, [ver(plain(**CODED)), ver(plain(**CODED), i=1)], [], None, near)
    assert (c.kind, c.why, c.must_ex) == (J.REVIEW, J.NO_PREV, True)
    c = day(ver(plain(**CODED)), ver(plain(**dict(CODED, ratio="-0.50")), i=1))
    assert c.why == J.OTHER_RIGHTS
    assert c.change == "수정구분 4 · 수정비율 -0.14 ↔ 수정구분 4 · 수정비율 -0.50"
    c = day(ver(plain(**CODED)), ver(plain(bar=LOW, pred=-1050), i=1))
    assert c.why == "앞서 온 분배락 표시가 빠짐"
    assert c.change == "수정구분 빈칸 · 수정비율 빈칸 ↔ 수정구분 4 · 수정비율 -0.14"
    c = day(ver(plain(**FIVE)), ver(plain(**FIT), i=1))
    assert (c.why, c.change) == (
        "전일 대비가 뒤에 바뀜",
        "키움 기준가 95,510원 ↔ 95,515원",
    )
    c = day(ver(plain(**FIVE), plain(**FIT)))
    assert (c.why, c.change) == (
        "같은 날 행이 둘 이상",
        "키움 기준가 95,510원 ↔ 95,515원",
    )
    assert day(ver(plain(**FIT), plain(**FIT))).change == ""


def test_direction_is_told_only_when_it_contradicts_the_base():
    """전일 대비 숫자가 없는 행 — 부호 방향이 읽힌 기준가와 맞으면 새로 할 말이 없다."""
    fit = J.read_row(plain(**FIT))
    same = J.read_row(plain(**FIT, pred_pre=...))
    odd = J.read_row(plain(**FIT, pred_pre=..., pred_pre_sig="2"))
    assert J.base_note([fit, same]) == "키움 기준가 95,515원"
    assert J.base_note([fit, odd]).startswith("키움 기준가 95,515원 ↔ ")


def test_contradicting_sign_is_not_shown_as_two_received_bases():
    odd = plain(**dict(FIVE), pred_pre_sig="2")
    c = day(ver(odd), notice=NOTE)
    assert (c.kind, c.note) == (
        J.CONFLICT,
        "공시 기준가격 95,515원 · 키움 기준가 93,420원 또는 95,510원(전일 대비 부호가 맞지 않음)",
    )
    c = day(ver(odd))
    assert (c.kind, c.why) == (J.REVIEW, "전일 대비 부호가 맞지 않음")
    assert c.change == "키움 기준가 93,420원 또는 95,510원(전일 대비 부호가 맞지 않음)"


# -------------------------------------------------------- 출처마다 빠짐없이 견준다(10/28 · 보관 응답 · 직접 확인)


def bar_of(d: str) -> list[int]:
    r = next(r for r in real_body()["result_list"] if r["dt"] == d.replace("-", ""))
    keys = ("open_pric", "high_pric", "low_pric", "cur_prc")
    return [abs(int(r[k])) for k in keys]


@pytest.mark.parametrize("kiwoom", [True, False])
@pytest.mark.parametrize("by", ["기록", "확인 범위"])
@pytest.mark.parametrize("d", ["2026-10-28", "2026-10-20"])
def test_fixed_source_day_meets_the_manual_rights_check(env, d, by, kiwoom):
    """보관한 원가격은 '분배락 아님'인데 직접 확인은 분배락일 — 가격이 같아도 보류하고 두 쪽을 보인다."""
    only_oci(env)
    if by == "기록":
        manual(env, d, bar_of(d), ex=[d])
    else:
        put_basis(env["root"], ex_from=d, ex_through="2026-10-29", ex_dates=[d])
    if kiwoom:
        oci_run(env, MORNING, BASE)
    b = board(env)
    assert (b.days[d].status, b.days[d].why) == (BS.HOLD, ST.ODD_FIXED)
    assert b.window("2026-10-19", "2026-10-28")[0] is None
    told = {x["source"]: x["ex"] for x in PS._values(b, d) if "ex" in x}
    assert told == {"manual": True, "fixed": False}
    assert d in [x["day"] for x in state(env, LATER)["price"]["past"]]


def test_sealed_ex_day_saved_as_no_ex_is_held(env):
    only_oci(env)
    b = board(env)
    d = max(x for x in b.ex_days() if x < "2026-09-22")
    manual(env, d, list(b.days[d].ohlc))
    x = board(env).days[d]
    assert (x.status, x.why) == (BS.HOLD, ST.ODD_FIXED)


@pytest.mark.parametrize(
    "cells, why, note",
    [
        (
            {"pred_pre": "+6740"},
            ST.WHY_FIXED[ST.BASE],
            "앞서 보관한 직전 종가 88,905원 · 키움 기준가 88,910원",
        ),
        (
            {"pred_pre": "", "pred_pre_sig": "5"},
            ST.WHY_FIXED[ST.BASE],
            "앞서 보관한 직전 종가 88,905원 · 키움 기준가 95,650원보다 높음(하락 표시)",
        ),
        (
            {"upd_stkpc_tp": "1"},
            ST.WHY_FIXED[ST.MARKS],
            "수정구분 1 · 수정비율 빈칸",
        ),
        (
            {"upd_rt": "0.14"},
            ST.WHY_FIXED[ST.MARKS],
            "수정구분 빈칸 · 수정비율 0.14",
        ),
    ],
)
@pytest.mark.parametrize("then_clean", [False, True])
def test_reference_day_meets_the_base_and_the_marks(env, cells, why, note, then_clean):
    """10/28 — 다른 날이면 '확인 필요'일 차이도 이날은 직접 저장할 자리가 없으므로 보류(뒤에 온전한 행이 와도)."""
    only_oci(env)
    oci_run(env, "2026-12-22T08:42:00", PAST, r20261028=cells)
    if then_clean:
        oci_run(env, MORNING, BASE)
    b = board(env)
    assert (b.days[REF].status, b.days[REF].why) == (BS.HOLD, why)
    r = row_of(state(env, LATER), REF)
    assert r["why"] == why
    # 뒤에 온전한 행이 와도 다른 값은 그대로 보인다
    odd = note.split(" · ")[-1].removeprefix("키움 기준가 ")
    assert odd in r["note"] if then_clean else r["note"] == note


KEPT_DAY = "2026-11-10"  # 보관한 키움 응답: 82,495 · 83,310 · 81,105 · 82,000 · 이어짐


@pytest.mark.parametrize(
    "case, why",
    [
        ("권리", ST.ODD_FIXED),
        ("고가", ST.WHY_FIXED[ST.PRICE]),
        ("공식 종가", ST.WHY_FIXED[ST.CLOSE]),
        ("직접 확인 가격", ST.WHY_FIXED[ST.PRICE]),
        ("직접 확인 권리", ST.ODD_FIXED),
    ],
)
def test_stored_response_is_met_before_the_day_opens(env, case, why):
    """아직 열리지 않은 날도 보관한 키움 응답과 견준다 — 저장해도 풀리지 않을 날에 저장을 권하지 않게."""
    only_oci(env)
    v = bar_of(KEPT_DAY)
    put_rows(env["root"], [(KEPT_DAY, *v)], "2026-12-22T08:00:00Z")
    gone = {"pred_pre_sig": ...}
    if case == "권리":
        marks = {"pred_pre": "+3590", "upd_stkpc_tp": "4", "upd_rt": "-0.10"}
        oci_run(env, MORNING, BASE, r20261110=marks | gone)
    elif case == "고가":
        high = {"high_pric": str(v[1] + 5)}
        oci_run(env, MORNING, BASE, r20261110=high | gone)
    elif case == "공식 종가":
        auth_failure(env, {KEPT_DAY: float(v[3] + 5)})
    elif case == "직접 확인 가격":
        manual(env, KEPT_DAY, [v[0] - 5, *v[1:]], covered=False)
    else:
        batch = [["2026-11-09", *bar_of("2026-11-09")]]
        add_evidence(
            env["root"],
            "9" * 32,
            batch,
            fetched_at="2026-11-09T07:00:00Z",
            recorded_at="2026-11-10T16:30:00+09:00",
            ex={"from": "2026-11-09", "through": KEPT_DAY, "ex_dates": [KEPT_DAY]},
        )
    s = state(env, LATER)
    r = row_of(s, KEPT_DAY)
    assert (r["status"], r["why"]) == ("hold", why)
    assert len(r["values"]) >= 2 and "fixed" in {x["source"] for x in r["values"]}
    assert KEPT_DAY not in [x["day"] for x in s["evidence_rows"]["rows"]]
    # 어긋나지 않는 날은 그대로 쓰거나 저장할 수 있다
    want = BS.OK if case in ("권리", "고가") else BS.NEED
    assert board(env).days["2026-11-11"].status == want


def test_gap_from_a_manual_previous_close_is_shown(env):
    """직전일이 직접 확인뿐인 날 — 읽힌 기준가가 그 종가와 다르면 '확인하지 못함'이 아니라 두 숫자를 보인다."""
    only_oci(env)
    manual(env, PAST, [82920, 83320, 82520, 83020])
    rows = [r for r in rows_through(env["root"], BASE) if r["dt"] != "20261221"]
    collect(env["root"] / "_oci", MORNING, Kiwoom(body(rows)))
    pull(env["root"], env["root"] / "_oci", MORNING)
    s = state(env, LATER)
    p = s["price"]
    assert row_of(s, PAST)["status"] == "ok"
    assert (p["state"], p["why"]) == ("review", ST.GAP_UNSURE)
    assert (p["gap"]["prev_close"], p["gap"]["base"]) == (83020, 83100)
    assert p["gap"]["prev_day"] == PAST


def test_base_that_continues_a_manual_previous_close_is_not_a_gap(env):
    """직전일이 직접 확인뿐이어도 기준가가 그 종가와 같으면 '차이'라고 적지 않는다."""
    only_oci(env)
    manual(env, PAST, SAME)
    rows = [r for r in rows_through(env["root"], BASE) if r["dt"] != "20261221"]
    collect(env["root"] / "_oci", MORNING, Kiwoom(body(rows)))
    pull(env["root"], env["root"] / "_oci", MORNING)
    p = state(env, LATER)["price"]
    assert (p["state"], p["why"], p["gap"]) == ("review", J.NO_PREV, None)


def test_changed_rights_are_shown_side_by_side(env):
    """08:35 응답에 시가 칸이 없어 09:40 에 다시 받았는데 수정비율이 달라진 날 — 두 비율을 함께 적는다."""
    only_oci(env)
    ex = {"pred": 180, "code": "4", "ratio": "-0.10"}
    first = dict(ex, ratio="-0.50", open_pric=...)
    oci_run(env, MORNING, BASE, d20261222=first)
    oci_run(env, "2026-12-23T09:41:00", BASE, d20261222=ex)
    p = state(env, "2026-12-23T09:50:00")["price"]
    assert (p["state"], p["why"]) == ("review", J.OTHER_RIGHTS)
    assert "수정비율 -0.10" in p["change"] and "수정비율 -0.50" in p["change"]
    assert p["change"].count(" ↔ ") == 1


# 봉인 값을 쓰는 날(분배락 없음 · 분배락일)
SEALED, SEALED_EX = "2026-09-15", "2026-07-30"


@pytest.mark.parametrize("raw", [{(1, 1, 1, 1)}, "읽지 못한 행도 옴"])
def test_sealed_day_meets_the_stored_response(env, monkeypatch, raw):
    real = BS._kept

    def odd(kw):
        out = real(kw)
        out[SEALED] = out[SEALED] | {None} if isinstance(raw, str) else raw
        return out

    assert board(env).days[SEALED].status == BS.OK
    monkeypatch.setattr(BS, "_kept", odd)
    x = board(env).days[SEALED]
    assert (x.status, x.why) == (BS.HOLD, ST.WHY_FIXED[ST.PRICE])


@pytest.mark.parametrize("odd", ["읽지 못한 행", "다른 값"])
def test_stored_rows_that_disagree_hold_the_day_before_it_opens(env, monkeypatch, odd):
    """보관한 응답의 그날 행이 서로 다르거나 못 읽은 행이 있으면 저장해도 안 풀린다 — 저장을 권하지 않고 보류."""
    only_oci(env)
    assert board(env).days[KEPT_DAY].status == BS.NEED
    real = BS._kept
    extra = None if odd == "읽지 못한 행" else (1, 1, 1, 1)
    monkeypatch.setattr(
        BS, "_kept", lambda kw: {k: v | {extra} for k, v in real(kw).items()}
    )
    x = board(env).days[KEPT_DAY]
    assert (x.status, x.why) == (BS.HOLD, ST.WHY_FIXED[ST.PRICE])


def test_fixed_days_are_met_without_a_stored_response(env, monkeypatch):
    """POC8-03 키움 응답이 덮지 않는 날이라도 봉인 값은 공식 종가 · 직접 확인의 분배락 여부와 견준다."""
    only_oci(env)
    monkeypatch.setattr(BS, "_kept", lambda kw: {})
    assert board(env).days[REF].status == BS.OK
    auth_failure(env, closes={REF: bar_of(REF)[3] + 5})
    manual(env, "2026-10-20", bar_of("2026-10-20"), ex=["2026-10-20"])
    b = board(env)
    got = {d: (b.days[d].status, b.days[d].why) for d in (REF, "2026-10-20")}
    assert got == {
        REF: (BS.HOLD, ST.WHY_FIXED[ST.CLOSE]),
        "2026-10-20": (BS.HOLD, ST.ODD_FIXED),
    }


@pytest.mark.parametrize("d, was", [(SEALED, BS.OK), (SEALED_EX, BS.EX)])
def test_sealed_rights_meet_the_stored_response(env, monkeypatch, d, was):
    real = ST.kept_rights
    assert board(env).days[d].status == was
    monkeypatch.setattr(ST, "kept_rights", lambda kw: {**real(kw), d: {was == BS.OK}})
    x = board(env).days[d]
    assert (x.status, x.why) == (BS.HOLD, ST.ODD_FIXED)


def test_early_conflict_stays_without_the_trading_day_file(env):
    """거래일 파일을 못 읽어도, 이미 읽은 직접 확인 값과 봉인 값의 충돌은 그대로 보류다."""
    only_oci(env)
    d = "2026-09-15"
    add_evidence(
        env["root"],
        "1" * 32,
        [[d, 1, 1, 1, 1]],
        fetched_at=f"{d}T07:00:00Z",
        recorded_at=f"{d}T16:30:00+09:00",
    )
    assert board(env).days[d].status == BS.HOLD
    (env["root"] / CAL).unlink()
    assert board(env).days[d].status == BS.HOLD


# ---------------------------------------------------------------- 분배락 뒤에 받은 앞 날짜 값


@pytest.mark.parametrize(
    "case", ["직전일만 빠짐", "비율 칸 없음", "공식 종가 충돌", "공시만"]
)
def test_adjusted_value_before_a_known_ex_day_never_opens(env, monkeypatch, case):
    """12/22 가 분배락일이라는 근거가 하나라도 있으면(그날 판정이 확인 필요 · 보류여도) 그 뒤에 받은 12/21 값은 쓰지 않는다."""
    only_oci(env)
    root, oci = env["root"], env["root"] / "_oci"
    ex = {"pred": 180, "code": "4", "ratio": "-0.10"}
    closes = None
    if case == "비율 칸 없음":
        ex["upd_rt"] = ...
    if case == "공식 종가 충돌":
        closes = {BASE: 83205.0}
    if case == "공시만":
        note = {"base": 83020, "title": "t", "url": "u"}
        monkeypatch.setattr(DP, "NOTICES", {**DP.NOTICES, BASE: note})
        k = Kiwoom({}, token=AUTH)
    else:
        rows = rows_through(root, BASE, d20261222=ex)
        k = Kiwoom(body([r for r in rows if r["dt"] != "20261221"]))
    collect(oci, MORNING, k, closes=closes)
    pull(root, oci, MORNING)
    adjusted = (82920, 83320, 82520, 83020)
    put_rows(root, [(PAST, *adjusted)], "2026-12-23T08:00:00Z")
    at = "2026-12-23T17:30:00"
    s = state(env, at)
    # 저장해도 풀리지 않으므로 저장 칸에 넣지 않는다
    assert PAST in s["needed_evidence"]
    assert (s["price"]["late"], s["price"]["differs"]) == ([PAST], [])
    assert PAST not in [r["day"] for r in s["evidence_rows"]["rows"]]
    add_evidence(
        root,
        "5" * 32,
        [[PAST, *adjusted]],
        fetched_at="2026-12-23T08:00:00Z",
        recorded_at="2026-12-23T17:31:00+09:00",
        ex={"from": PAST, "through": PAST, "ex_dates": []},
    )
    x = board(env, "2026-12-23T17:40:00").days[PAST]
    assert (x.status, x.ohlc) == (BS.HOLD, None)
    assert x.why == "분배락 뒤에 받은 앞 날짜 값(조정값일 수 있음)"


def test_value_that_kiwoom_already_gave_can_be_saved_after_the_ex_day():
    """키움 원가격과 같은 값은 분배락 뒤에 받았어도 조정값이 아니다 — 저장하면 풀리는 날이므로 저장 칸에 넣는다."""
    gap = day(ver(plain(bar=LOW, pred=-1050)))
    assert (gap.kind, gap.ohlc) == (J.REVIEW, LOW)
    b = BS.Board({D: BS.Day(D, BS.NEED, None, "")}, [D], [], {})
    b.ex_seen = {"2026-11-20"}
    for c, want in (
        (gap, ({D: None}, {})),
        (J.Claim(D, J.NONE), ({}, {D: "late"})),
    ):
        b.oci = ST.OciPrices(claims={D: c})
        assert PS.savable(b, {D: LOW}, "2026-11-20") == want
        # 분배락 전에 받은 값 · 받은 날을 모르는 값
        assert PS.savable(b, {D: LOW}, "2026-11-19") == ({D: None}, {})


def test_value_received_before_the_ex_day_can_still_be_saved(env):
    only_oci(env)
    root, oci = env["root"], env["root"] / "_oci"
    ex = {"pred": 180, "code": "4", "ratio": "-0.10"}
    rows = rows_through(root, BASE, d20261222=ex)
    put_rows(root, [(PAST, *SAME)], "2026-12-21T08:00:00Z")
    collect(oci, MORNING, Kiwoom(body([r for r in rows if r["dt"] != "20261221"])))
    pull(root, oci, MORNING)
    s = state(env, LATER)
    assert PAST in [r["day"] for r in s["evidence_rows"]["rows"]]


# ---------------------------------------------------------------- 저장하기 전에 알린다


def test_known_rights_are_told_before_saving(env, monkeypatch):
    """이미 분배락일로 말한 근거가 있는 날 — 반대로 저장하면 보류로 굳으므로 저장 전에 화면에 준다."""
    only_oci(env)
    put_rows(env["root"], [(BASE, *GOOD)], "2026-12-22T08:00:00Z")
    odd = {"pred": 180, "code": "4", "ratio": "-0.10", "pred_pre_sig": ...}
    oci_run(env, MORNING, BASE, d20261222=odd)
    p = state(env, LATER)["price"]
    assert (p["state"], p["save"]) == ("review", "ready")
    assert p["rights"] == {"ex": True, "source": "oci"}
    assert (p["gap"]["prev_close"], p["gap"]["base"]) == (83100, 83020)
    assert row_of(state(env, LATER), BASE)["rights"] == p["rights"]
    manual(env, BASE, GOOD, ex=[BASE])
    p = state(env, LATER)["price"]
    assert (p["state"], p["by"], p["rights"]) == ("ok", "manual", None)


def test_notice_is_told_while_the_price_is_missing(env, monkeypatch):
    only_oci(env)
    note = {"base": 83020, "title": "t", "url": "u"}
    monkeypatch.setattr(DP, "NOTICES", {**DP.NOTICES, BASE: note})
    put_rows(env["root"], [(BASE, *GOOD)], "2026-12-22T08:00:00Z")
    auth_failure(env)
    p = state(env, LATER)["price"]
    assert (p["state"], p["save"]) == ("failed", "ready")
    assert p["rights"] == {"ex": True, "source": "notice"}


def test_unread_ledger_does_not_say_the_official_close_is_missing(env):
    only_oci(env)
    manual(env, BASE, GOOD)
    _, sec = oci_run(env, MORNING, BASE, closes={BASE: 83200.0})
    assert row_of(state(env, LATER), BASE)["official"] == [83200]
    store.object_path(env["root"] / EV, sec["ledger"]).write_bytes(b"x")
    r = row_of(state(env, LATER), BASE)
    assert (r["status"], r["source"], r["official"]) == ("hold", "manual", None)


def test_reason_about_rights_is_marked_as_not_a_price_gap(env, monkeypatch):
    """공시와 5원 다른 날에 직접 확인 종가까지 500원 다름 — 이유 옆에 500원을 붙이지 않게 가른다."""
    only_oci(env)
    note = {"base": 83025, "title": "t", "url": "u"}
    monkeypatch.setattr(DP, "NOTICES", {**DP.NOTICES, BASE: note})
    manual(env, BASE, [83100, 83900, 82700, 83700], ex=[BASE])
    ex = {"pred": 180, "code": "4", "ratio": "-0.10"}
    ex["bar"] = [83100, 83900, 82700, 83200]
    oci_run(env, MORNING, BASE, d20261222=ex)
    p = state(env, LATER)["price"]
    assert p["why"] == "키움 기준가가 분배락 공시의 기준가격과 다름"
    assert p["by_price"] is False
    assert p["note"] == "공시 기준가격 83,025원 · 키움 기준가 83,020원"


@pytest.mark.parametrize("cell", ["upd_stkpc_tp", "cur_prc"])
def test_unstorable_text_spoils_only_that_cell(env, cell):
    """저장할 수 없는 글자가 한 칸에 와도 그날만 확인 필요 — 나머지 날은 그대로 저장된다."""

    class Escaped(
        Kiwoom
    ):  # 실제 응답처럼 글자는 이스케이프로 온다(받은 글은 그대로 보관됨)
        def etf_daily_raw(self, ticker, base_date):
            got = super().etf_daily_raw(ticker, base_date)[1]
            return json.dumps(got), got

    only_oci(env)
    oci = env["root"] / "_oci"
    rows = rows_through(env["root"], BASE, r20261203={cell: "\ud800"})
    _, sec = collect(oci, MORNING, Escaped(body(rows)))
    lost = ["2026-12-03"] if cell == "cur_prc" else []
    assert sec["missing_days"] == lost and "오류" not in (sec["reason"] or ""), sec
    pull(env["root"], oci, MORNING)
    b = board(env)
    assert b.days["2026-12-03"].status == BS.NEED
    assert b.days[BASE].status == BS.OK
