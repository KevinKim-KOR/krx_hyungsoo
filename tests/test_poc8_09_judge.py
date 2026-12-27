"""POC8-09 날짜별 판정 · 직접 확인과 합치기 — PLAN §5 표의 칸마다 하나(AC2)."""

from __future__ import annotations

import itertools
from datetime import timedelta
from decimal import Decimal

import pytest

from app.grid_compare import basis as BS
from app.grid_price import judge as J
from app.grid_price import settle as ST
from app.grid_price.ledger import Ledger, Look, Notice, Official, Version
from app.grid_price.notices import NOTICES
from tests._poc8_08_fixture import need_real
from tests._poc8_09_support import raw_row, real_body, utc

D = "2026-10-30"
BAR = (95000, 96000, 94000, 95515)  # 기준가 = 95,515 − pred
PREV = 95650
T0 = utc("2026-10-31T08:42:00")
SHA = "a" * 64


def ver(*rows, i: int = 0) -> Version:
    at = T0 + timedelta(days=i)
    return Version(tuple(rows), Look(f"2026103{i}T000000Z_{i:08x}", at, SHA))


def plain(pred=95515 - PREV, code="", ratio="", bar=BAR, **over):
    return raw_row(D, bar, pred, code, ratio, **over)


def day(*versions, off=(), prev=PREV, notice=None) -> J.Claim:
    return J.judge_day(D, versions, [(c, T0) for c in off], prev, None, notice)


# 분배락 135원: 기준가 95,515 = 직전 종가 95,650 − 135 · 비율 −0.14
EXROW = dict(pred=0, code="4", ratio="-0.14")
BLANK = dict(pred=0, code="", ratio="-0.14")  # 10/29 모양 — 수정구분만 빈칸
NOTE = Notice(95515, "분배락 기준가격 안내", "https://example.invalid/1")


# ---------------------------------------------------------------- 한 벌


def test_acquired_needs_one_readable_row():
    """다시 조회할지 · 이 기기에 왔는지의 기준 — 권리 정보는 따지지 않고 네 가격이 한 벌인지만."""
    assert J.acquired(ver(plain()))
    assert J.acquired(ver(plain(upd_rt=...)))
    assert not J.acquired(None)
    assert not J.acquired(ver(plain(), plain()))
    assert not J.acquired(ver(plain(cur_prc="")))
    assert not J.acquired(ver(plain(high_pric="+1")))


def test_ok_when_base_continues_and_rights_blank():
    c = day(ver(plain()))
    assert (c.kind, c.ohlc, c.why) == (J.OK, BAR, "")


def test_ex_when_gap_code_and_ratio_all_fit():
    c = day(ver(plain(**EXROW)))
    assert (c.kind, c.ohlc, c.why) == (J.EX, BAR, "분배락일")
    assert "95,650" in c.note and "95,515" in c.note and "135" in c.note


@pytest.mark.parametrize(
    "row, why",
    [
        # 수정구분이 빈칸이어도 비율이 차이와 맞지 않으면 추정하지 않음
        (dict(pred=0, code="", ratio=""), "직전 종가와 차이"),
        (dict(pred=0, code="", ratio="-0.13"), "직전 종가와 차이"),
        (dict(pred=0, code="", ratio="-0.15"), "직전 종가와 차이"),
        (dict(pred=0, code="", ratio="0.14"), "직전 종가와 차이"),
        (dict(pred=0, code="0", ratio="-0.14"), "직전 종가와 차이"),
        (dict(pred=-271, code="", ratio="0.14"), "직전 종가와 차이"),
        (dict(pred=-271, code="", ratio="-0.14"), "직전 종가와 차이"),
        # 빈칸이 아니라 칸이 없음
        (dict(BLANK, upd_stkpc_tp=...), "수정구분 · 수정비율 칸이 없음"),
        (dict(BLANK, upd_stkpc_tp=None), "수정구분 · 수정비율을 읽을 수 없음"),
        (dict(pred=0, code="4", ratio=""), "직전 종가와 차이"),
        (dict(pred=0, code="4", ratio="0.14"), "직전 종가와 차이"),  # 방향이 반대
        (dict(pred=0, code="4", ratio="-0.13"), "직전 종가와 차이"),  # 크기가 다름
        (dict(pred=0, code="4", ratio="-0.15"), "직전 종가와 차이"),
        (dict(pred=0, code="1", ratio="-0.14"), "직전 종가와 차이"),  # 다른 권리
        (dict(pred=0, code="4,8", ratio="-0.14"), "직전 종가와 차이"),  # 여러 값
        (dict(pred=0, code="44", ratio="-0.14"), "직전 종가와 차이"),
        # 기준가가 오름 — 분배락이 아님
        (dict(pred=-271, code="4", ratio="0.14"), "직전 종가와 차이"),
        (dict(pred=-271, code="4", ratio="-0.14"), "직전 종가와 차이"),
        # 이어지는데 권리 정보가 있음
        (dict(code="4", ratio="-0.14"), "권리 정보가 있는데 직전 종가와 이어짐"),
        (dict(code="", ratio="0.00"), "권리 정보가 있는데 직전 종가와 이어짐"),
        # 칸 없음 ≠ 빈 값
        (dict(upd_stkpc_tp=...), "수정구분 · 수정비율 칸이 없음"),
        (dict(upd_rt=...), "수정구분 · 수정비율 칸이 없음"),
        (dict(upd_rt=None), "수정구분 · 수정비율을 읽을 수 없음"),
        (dict(pred_pre=...), "전일 대비 칸이 없음"),
        (dict(pred_pre_sig=...), "전일 대비 칸이 없음"),
        (dict(pred_pre=""), "전일 대비를 읽을 수 없음"),
        (dict(pred_pre="１35"), "전일 대비를 읽을 수 없음"),  # ASCII 숫자만
        (dict(pred_pre_sig="9"), "전일 대비를 읽을 수 없음"),
        (dict(pred_pre_sig="2"), "전일 대비 부호가 맞지 않음"),
        (dict(pred_pre_sig="3"), "전일 대비 부호가 맞지 않음"),
        # 가격 관계 두 가지
        (
            dict(bar=(97000, 96000, 94000, 95515)),
            "시가 · 고가 · 저가 · 종가가 서로 맞지 않음",
        ),
        (
            dict(bar=(93000, 96000, 94000, 95515)),
            "시가 · 고가 · 저가 · 종가가 서로 맞지 않음",
        ),
        (
            dict(bar=(95000, 95400, 94000, 95515)),
            "시가 · 고가 · 저가 · 종가가 서로 맞지 않음",
        ),
        (
            dict(bar=(95600, 96000, 95520, 95515)),
            "시가 · 고가 · 저가 · 종가가 서로 맞지 않음",
        ),
        (dict(open_pric="0"), "키움 가격을 읽을 수 없음"),
        (dict(cur_prc=""), "키움 가격을 읽을 수 없음"),
        (dict(high_pric=None), "키움 가격을 읽을 수 없음"),
        (dict(low_pric="94000.5"), "키움 가격을 읽을 수 없음"),
    ],
)
def test_review_reasons(row, why):
    c = day(ver(plain(**row)))
    assert (c.kind, c.why) == (J.REVIEW, why)


# ---------------------------------------------------------------- 수정구분만 빈칸(Q7 판정 §3)


@pytest.mark.parametrize("code", ["", "  "])
def test_blank_code_with_fitting_ratio_is_a_boundary_and_called_a_guess(code):
    c = day(ver(plain(**dict(BLANK, code=code))))
    assert (c.kind, c.by, c.why, c.ohlc) == (J.EX, "guess", "권리 변동 추정", BAR)
    assert (c.prev_close, c.base) == (PREV, 95515) and "135" in c.note


def test_notice_turns_the_guess_into_a_confirmed_ex_day():
    c = day(ver(plain(**BLANK)), notice=NOTE)
    assert (c.kind, c.by, c.why) == (J.EX, "notice", "분배락일")
    # 수정구분 4 가 있으면 공시가 있어도 키움 근거
    assert day(ver(plain(**EXROW)), notice=NOTE).by == "code"
    assert day(ver(plain(**EXROW))).by == "code"
    assert day(ver(plain())).by == ""


def test_guess_never_beats_a_conflict():
    row = plain(**BLANK)
    for n in (None, NOTE):
        assert day(ver(row), off=(95510,), notice=n).kind == J.CONFLICT
        other = plain(bar=(95000, 96005, 94000, 95515), **BLANK)
        assert day(ver(row), ver(other, i=1), notice=n).kind == J.CONFLICT
        assert day(ver(row), prev=None, notice=n).kind == J.REVIEW


def test_notice_that_disagrees_with_kiwoom_is_held():
    c = day(ver(plain(**BLANK)), notice=Notice(95510, "t", "u"))
    assert (c.kind, c.why) == (
        J.CONFLICT,
        "키움 기준가가 분배락 공시의 기준가격과 다름",
    )
    assert "95,510" in c.note and "95,515" in c.note
    assert day(ver(plain(**EXROW)), notice=Notice(95510, "t", "u")).kind == J.CONFLICT
    # 공시는 분배락인데 키움은 이어짐
    c = day(ver(plain()), notice=Notice(PREV, "t", "u"))
    assert (c.kind, c.why) == (J.CONFLICT, "분배락 여부가 공시와 다름")


def test_notice_alone_does_not_open_a_row_that_does_not_fit():
    """비율이 안 맞거나 칸이 없으면 공시가 있어도 확인 필요 — 직접 확인도 '분배락'이어야 풀린다."""
    for row in (dict(BLANK, ratio=""), dict(BLANK, upd_rt=...), dict(cur_prc="")):
        c = day(ver(plain(**row)), notice=NOTE)
        assert (c.kind, c.must_ex) == (J.REVIEW, True), row
    c = day(notice=NOTE)
    assert (c.kind, c.must_ex) == (J.NONE, True)


def test_guess_is_dropped_when_other_rights_info_was_seen_before():
    blank = ver(plain(**BLANK), i=1)
    for first in (dict(BLANK, code="1"), dict(BLANK, ratio="-0.50")):
        c = day(ver(plain(**first)), blank)
        assert (c.kind, c.why) == (J.REVIEW, "앞서 있던 권리 정보와 다름"), first
    # 앞은 비어 있다가 비율만 뒤에 채워짐 · 같은 내용 · 읽지 못한 앞 응답은 막지 않음
    lost = dict(cur_prc="", pred_pre="", pred_pre_sig="")
    for first in (dict(BLANK, ratio=""), BLANK, lost):
        assert day(ver(plain(**first)), blank).by == "guess", first


def test_guess_once_shown_binds_the_manual_check_until_confirmed():
    """추정이 나온 뒤 비율이 사라져도 '분배락 없음'으로는 풀리지 않는다. 확인된 판정이 있으면 그쪽이 먼저."""
    gone = ver(plain(pred=0), i=1)
    c = day(ver(plain(**BLANK)), gone)
    assert (c.kind, c.must_ex) == (J.REVIEW, True)
    # 이어짐을 확인했던 날에 추정이 옴(차례가 반대여도) — 분배락과 같은 경계이므로 직접 저장으로 풀지 않는다
    for two in ((plain(), plain(**BLANK)), (plain(**BLANK), plain())):
        c = day(ver(two[0]), ver(two[1], i=1))
        assert (c.kind, c.why) == (J.CONFLICT, "분배락 판정이 서로 다름")


def test_ratio_boundary_is_half_of_second_decimal():
    exact = Decimal(-135) / PREV * 100  # −0.14114…
    assert J.ratio_fits("-0.14", PREV, 95515) and abs(exact) < Decimal("0.145")
    assert J.ratio_fits("-0.005", 100000, 99995)  # 차이 0.000
    assert J.ratio_fits("-0.01", 100000, 99995)  # 차이 정확히 0.005
    assert not J.ratio_fits("-0.02", 100000, 99995)
    assert not J.ratio_fits("0.00", 100000, 99999)  # 방향 없는 비율
    assert not J.ratio_fits("0.14", PREV, 95785)  # 오른 기준가
    assert not J.ratio_fits("-0.14%", PREV, 95515)


def test_review_when_previous_close_unknown_or_rows_overlap():
    assert day(ver(plain()), prev=None).why.startswith(
        "직전 거래일 키움 값이 확정되지 않아"
    )
    c = day(ver(plain(), plain()))
    assert (c.kind, c.why) == (J.REVIEW, "같은 날 행이 둘 이상")


def test_none_without_rows_keeps_official():
    c = day(off=(95515,))
    assert (c.kind, c.ohlc) == (J.NONE, None) and c.official[0][0] == 95515


# 한 행의 여러 모양 — 이름 → 원문 행(네 가격은 같고 권리 쪽만 다름 · 값이상 · 다른값만 가격이 다름)
SHAPES = {
    "정상": plain(),
    "분배락4": plain(**EXROW),
    "추정": plain(**BLANK),
    "공시와5원": plain(pred=5, ratio="-0.15"),  # 기준가 95,510
    "다른코드": plain(**dict(EXROW, code="1")),
    "차이만": plain(pred=0),
    "부호이상": plain(pred_pre=""),
    "칸없음": plain(**dict(BLANK, upd_rt=...)),
    "값이상": plain(cur_prc=""),
    "다른값": plain(bar=(95000, 96000, 94000, 95520), pred=95520 - PREV),
}
MEN = [(e, c) for e in (False, True) for c in (False, True)]


def _seen(vs, prev, notice, off):
    c = day(*vs, prev=prev, notice=notice, off=off)
    said = [ST.settle(man(ex=e, covered=k), c) for e, k in MEN]
    said.append(ST.settle(NOTHING, c))
    kept = (c.kind, c.why, c.note, c.by, c.must_ex, c.base, c.ohlc, c.prev_close)
    kept += (J._near(c),)  # 다음 거래일 판정에 넘기는 값
    return kept, frozenset(c.values), said


def test_overlapping_rows_give_the_same_answer_in_any_order():
    """한 응답에 같은 날이 겹쳐 오면 행 순서와 관계없이 같은 판정 · 같은 저장 결과(검증자 r1 F2)."""
    n = 0
    around = [((), ())] + [((k,), ()) for k in SHAPES] + [((), (k,)) for k in SHAPES]
    for names in itertools.combinations(SHAPES, 2):
        for before, after in around:
            for prev, notice in itertools.product((PREV, None), (None, NOTE)):
                got = []
                for two in (names, names[::-1]):
                    rows = [[SHAPES[k] for k in g] for g in (before, two, after) if g]
                    vs = [ver(*r, i=i) for i, r in enumerate(rows)]
                    got.append(_seen(vs, prev, notice, (95515,)))
                assert got[0] == got[1], (names, before, after, prev, notice)
                n += 1
    assert n == 45 * 21 * 4


@pytest.mark.parametrize("place", ["한 응답에 겹침", "앞 응답", "뒤 응답"])
@pytest.mark.parametrize(
    "a, b, notice, why, note",
    [
        (
            "추정",
            "공시와5원",
            NOTE,
            "키움 기준가가 분배락 공시의 기준가격과 다름",
            "95,510원 ↔ 95,515원",
        ),
        (
            "분배락4",
            "공시와5원",
            NOTE,
            "키움 기준가가 분배락 공시의 기준가격과 다름",
            "95,510원 ↔ 95,515원",
        ),
        (
            "부호이상",
            "공시와5원",
            NOTE,
            "키움 기준가가 분배락 공시의 기준가격과 다름",
            "95,510원 ↔ 95,515원보다 높음(하락 표시)",
        ),
        ("추정", "정상", NOTE, "분배락 여부가 공시와 다름", "95,515원 ↔ 95,650원"),
        ("분배락4", "정상", None, "분배락 판정이 서로 다름", "95,515원 ↔ 95,650원"),
    ],
)
def test_rights_conflict_is_held_wherever_the_other_row_sits(
    a, b, notice, why, note, place
):
    """권리 판정 충돌 · 공시 충돌은 어느 자리에서 왔든 보류 — 직접 확인으로 풀리지 않고 두 숫자가 남는다."""
    x, y = SHAPES[a], SHAPES[b]
    vs = {
        "한 응답에 겹침": [ver(x, y)],
        "앞 응답": [ver(y), ver(x, i=1)],
        "뒤 응답": [ver(x), ver(y, i=1)],
    }[place]
    kept, _, said = _seen(vs, PREV, notice, (95515,))
    assert kept[:2] == (J.CONFLICT, why) and kept[2].endswith(f"키움 기준가 {note}")
    assert ("공시 기준가격 95,515원 · " in kept[2]) == bool(notice)
    assert {s.status for s in said} == {"hold"}


def test_overlapping_rows_that_agree_bind_the_manual_check():
    """겹친 두 행이 같은 권리 내용이면 확인 필요 — 직접 확인도 그 내용이어야 풀린다."""
    for name, must in (("정상", False), ("분배락4", True), ("추정", True)):
        c = day(ver(SHAPES[name], SHAPES[name]))
        assert (c.kind, c.why, c.must_ex) == (J.REVIEW, "같은 날 행이 둘 이상", must)
        assert ST.settle(man(ex=must), c).status == ("ex" if must else "ok")
        assert ST.settle(man(ex=not must), c).status == "hold"
    c = day(ver(SHAPES["추정"], SHAPES["추정"]), notice=NOTE)
    assert (c.kind, c.base, c.must_ex) == (J.REVIEW, 95515, True)
    # 겹친 행의 기준가가 서로 다르면 어느 하나를 화면 숫자로 고르지 않는다
    assert day(ver(SHAPES["추정"], SHAPES["공시와5원"])).base is None


# ---------------------------------------------------------------- 여러 번 받음


def test_raw_price_conflict_beats_everything():
    other = plain(bar=(95000, 96000, 94000, 95520), pred=95520 - PREV)
    c = day(ver(plain()), ver(other, i=1))
    assert (c.kind, c.why, c.ohlc) == (J.CONFLICT, "원가격이 서로 다름", None)
    assert [v for v, _ in c.values] == [BAR, (95000, 96000, 94000, 95520)]
    # 다시 처음 값으로 돌아와도 보류 그대로
    assert day(ver(plain()), ver(other, i=1), ver(plain(), i=2)).kind == J.CONFLICT
    # 시가 · 고가 · 저가만 달라도 충돌
    for bar in (
        (95005, *BAR[1:]),
        (95000, 96005, *BAR[2:]),
        (95000, 96000, 94005, 95515),
    ):
        assert day(ver(plain()), ver(plain(bar=bar), i=1)).kind == J.CONFLICT
    # 같은 응답 안에서 겹친 행끼리 달라도 충돌
    assert day(ver(plain(), other)).kind == J.CONFLICT


def test_official_close_conflict_also_when_it_arrives_later():
    assert day(ver(plain()), off=(95515,)).kind == J.OK
    c = day(ver(plain()), off=(95510,))
    assert (c.kind, c.why) == (J.CONFLICT, "키움 종가와 거래소 공식 종가가 다름")
    c = day(ver(plain()), off=(95515, 95510))
    assert (c.kind, c.why) == (J.CONFLICT, "거래소 공식 종가가 서로 다름")
    # 분배락 근거가 맞아도 공식 종가 충돌이 먼저
    assert day(ver(plain(**EXROW)), off=(95510,)).kind == J.CONFLICT


def test_rights_filled_later_becomes_ex_and_missing_later_is_held_back():
    gone = plain(pred=0)  # 수정구분 · 수정비율이 모두 빈칸
    blank = plain(**BLANK)
    for first in (gone, blank):
        c = day(ver(first), ver(plain(**EXROW), i=1))
        assert (c.kind, c.by) == (J.EX, "code")
    # 구분만 빈칸으로 바뀌고 기준가 · 비율이 그대로면 앞서 확인한 분배락이 남는다
    c = day(ver(plain(**EXROW)), ver(blank, i=1))
    assert (c.kind, c.by, c.why, c.must_ex) == (J.EX, "code", "분배락일", True)
    # 다른 코드를 거쳐 빈칸이 되면 확인 필요 · 그래도 '분배락'으로만 풀림
    odd = plain(**dict(EXROW, code="1"))
    c = day(ver(plain(**EXROW)), ver(odd, i=1), ver(blank, i=2))
    assert (c.kind, c.must_ex) == (J.REVIEW, True)
    c = day(ver(plain(**EXROW)), ver(gone, i=1))
    assert (c.kind, c.why, c.must_ex) == (
        J.REVIEW,
        "앞서 온 분배락 표시가 빠짐",
        True,
    )


def test_confirmed_rights_verdicts_that_disagree_conflict():
    c = day(ver(plain()), ver(plain(**EXROW), i=1))
    assert (c.kind, c.why) == (J.CONFLICT, "분배락 판정이 서로 다름")
    assert day(ver(plain(**EXROW)), ver(plain(), i=1)).kind == J.CONFLICT


def test_base_or_rights_changes_with_same_prices_need_review():
    moved = plain(pred=-100, code="", ratio="")
    c = day(ver(plain()), ver(moved, i=1))
    assert (c.kind, c.why, c.must_ex) == (J.REVIEW, "전일 대비가 뒤에 바뀜", False)
    had = plain(code="4", ratio="-0.14")  # 이어지는데 권리 정보가 있던 응답
    c = day(ver(had), ver(plain(), i=1))
    assert (c.kind, c.why) == (J.REVIEW, "앞서 있던 권리 정보가 빠짐")
    # 읽지 못한 앞 응답(0원 등)은 뒤의 온전한 응답을 막지 않는다
    assert day(ver(plain(cur_prc="0")), ver(plain(), i=1)).kind == J.OK
    assert day(ver(plain(pred_pre="")), ver(plain(), i=1)).kind == J.OK
    # 온전한 응답 뒤에 깨진 응답이 오면 확인 필요 · 앞의 판정과 같아야 풀림
    c = day(ver(plain()), ver(plain(pred_pre=""), i=1))
    assert (c.kind, c.why, c.must_ex) == (J.REVIEW, "전일 대비를 읽을 수 없음", False)


# ---------------------------------------------------------------- 실제 응답(POC8-03 보관분)


def test_real_response_ex_days_and_1029():
    need_real()
    import json

    from tests._live_guard import PROJECT_ROOT
    from tests._poc8_08_fixture import KW

    rows: dict[str, dict] = {}
    for line in (PROJECT_ROOT / KW).read_text(encoding="utf-8").splitlines():
        d = json.loads(line)
        if d.get("api_id") != "ka11081" or d["params"].get("upd_stkpc_tp") != "0":
            continue
        for r in json.loads(d["body"]).get("result_list") or []:
            rows[r["dt"]] = r
    days = sorted(rows)
    kinds: dict[str, list[str]] = {}
    prev = None
    for dt in days:
        x = J.read_row(rows[dt])
        kind = J._verdict(x, prev)[0]
        kinds.setdefault(kind, []).append(dt)
        prev = x.ohlc[3] if x.ohlc else None
    coded = [dt for dt in days if rows[dt]["upd_stkpc_tp"].strip()]
    assert len(coded) == 31 and set(kinds[J.EX]) == set(coded)
    assert kinds[J.REVIEW] == [days[0]]  # 첫 날(앞 값 없음)
    assert kinds[J.BY_GUESS] == ["20261029"]  # 수정구분이 빈칸인 날은 하루뿐
    assert len(kinds[J.OK]) == len(days) - 33


def test_real_1029_values():
    need_real()
    got = {r["dt"]: r for r in real_body()["result_list"]}
    x = J.read_row(got["20261029"])
    prev = J.read_row(got["20261028"]).ohlc[3]
    assert (prev, x.base, x.code, x.ratio) == (95650, 95515, "", "-0.14")
    assert (x.ohlc[3], x.ohlc[3] - x.base) == (94465, -1050)
    assert set(NOTICES) == {"2026-10-29"}  # 공시를 눈으로 대조한 날만
    n = Notice(**NOTICES["2026-10-29"])
    assert n.base == 95515 and n.url.endswith("/1175788")
    c = J.judge_day("2026-10-29", [ver(got["20261029"])], [], prev, None, n)
    assert (c.kind, c.by, c.why) == (J.EX, "notice", "분배락일")


def test_real_1204_is_an_ordinary_day():
    """형수님이 물으신 날 — 종가 82,330 · 전일 대비 −4,570 → 기준가 86,900 = 12/3 종가."""
    need_real()
    got = {r["dt"]: r for r in real_body()["result_list"]}
    x, p = J.read_row(got["20261204"]), J.read_row(got["20261203"])
    assert (x.ohlc[3], x.base, p.ohlc[3]) == (82330, 86900, 86900)
    c = J.judge_day("2026-12-04", [ver(got["20261204"])], [(82330, T0)], p.ohlc[3])
    assert (c.kind, c.by, c.note) == (J.OK, "", "")


# ---------------------------------------------------------------- 두 날 × 세 번 받음 전수

P0, P1 = "2026-10-28", "2026-10-29"  # 대조용 첫 날 · 직전일
PBAR = (95600, 95900, 95300, PREV)
POTHER = (95600, 95900, 95300, PREV + 5)
P_EVENTS = {
    "정상": lambda: raw_row(P1, PBAR, 150),
    "분배락": lambda: raw_row(
        P1, PBAR, 285, "4", "-0.14"
    ),  # 기준가 95,365 = 95,500 − 135
    "다른값": lambda: raw_row(P1, POTHER, 155),
    "공식다름": None,
    "-": None,
}
D_EVENTS = {
    "정상": lambda: plain(),
    "분배락": lambda: plain(**EXROW),
    "차이만": lambda: plain(pred=0),
    "추정": lambda: plain(**BLANK),
    "안읽힘": lambda: plain(cur_prc=""),
    "-": None,
}


def _claims(steps):
    at = [T0 + timedelta(days=i) for i in range(3)]
    look = [Look(f"2026103{i}T000000Z_{i:08x}", at[i], SHA) for i in range(3)]
    days = {P0: [Version((raw_row(P0, (95500,) * 4, 0),), look[0])], P1: [], D: []}
    off = []
    for i, (p, d) in enumerate(steps):
        for day_, row in ((P1, P_EVENTS[p]), (D, D_EVENTS[d])):
            if row is not None:
                days[day_].append(Version((row(),), look[i]))
        if p == "공식다름":
            off.append(Official(PREV + 100, at[i], look[i].run_id))
    led = Ledger(SHA, {k: tuple(v) for k, v in days.items()}, {P1: tuple(off)}, {})
    return J.judge(led, [P0, P1, D], lambda d: utc(f"{d}T15:30:00"))


def test_a_rights_verdict_once_shown_is_never_forgotten():
    """직전일이 뒤늦게 보류(다른 값 · 공식 종가 · 권리 충돌)돼도, 한 번 화면에 나온 이날의 권리 판정과 반대로는 쓰이지 않는다."""
    seen: dict[tuple, tuple[set, bool, bool]] = {(): (set(), False, False)}
    kept = guessed = 0
    for n in (1, 2, 3):
        for steps in itertools.product(itertools.product(P_EVENTS, D_EVENTS), repeat=n):
            told, clash, guess = seen[steps[:-1]]
            got = _claims(steps)
            c, p = got[D], got[P1]
            sure = c.by != J.BY_GUESS
            told = told | ({c.kind} & {J.OK, J.EX} if sure else set())
            guess = guess or not sure
            clash = clash or c.why == "분배락 판정이 서로 다름"
            seen[steps] = (told, clash, guess)
            if p.kind in (J.CONFLICT, J.NONE):
                assert c.kind not in (J.OK, J.EX), steps
            if clash or told == {J.OK, J.EX}:
                assert c.kind == J.CONFLICT, steps
            if told and c.ohlc is not None:
                was_ex = J.EX in told
                wrong = ST.settle(man(ex=not was_ex), c).status
                assert wrong == "hold", (steps, c)
                kept += p.kind == J.CONFLICT
            # 추정도 저장으로 뒤집히지 않음(이어지는 응답이 온 날은 직접 확인이 정함)
            if guess and not told and "정상" not in {d for _, d in steps}:
                if c.ohlc is None:
                    continue
                assert ST.settle(man(), c).status == "hold", (steps, c)
                guessed += p.kind == J.CONFLICT
    assert (
        guessed > 100 and kept > 100
    )  # 직전일이 보류된 뒤에도 앞 판정을 지킨 경우가 실제로 있음


def test_verdict_that_never_was_does_not_bind_manual_check():
    """직전일 값이 처음부터 다퉈지고 있었으면 확인된 권리 판정이 없었다 — 직접 확인이 정한다."""
    c = _claims([("정상", "-"), ("다른값", "정상")])[D]
    assert (c.kind, c.must_ex) == (J.REVIEW, None)
    assert ST.settle(man(ex=True), c).status == "ex"
    # 공식 종가가 먼저 어긋나 있던 직전일도 같다(직전일 값이 그 뒤에 와도)
    for steps in (
        [("정상", "-"), ("공식다름", "정상")],
        [("-", "정상"), ("공식다름", "-"), ("정상", "-")],
    ):
        c = _claims(steps)[D]
        assert (c.kind, c.must_ex) == (J.REVIEW, None), steps
    # 충돌이 오기 전에 이어짐을 확인했던 날은 '분배락 아님'만 받는다
    c = _claims([("정상", "정상"), ("다른값", "-")])[D]
    assert (c.kind, c.must_ex) == (J.REVIEW, False)


@pytest.mark.parametrize(
    "first",
    [
        [plain(code="2", ratio="-0.14", pred_pre="")],  # 걸린 행
        [plain(code="4", ratio="-0.14"), plain()],  # 겹친 행
        [plain(code="2", cur_prc="")],  # 가격을 읽을 수 없는 행
        [plain(code="2")],
    ],
)
def test_rights_info_in_an_unusable_earlier_row_is_not_lost(first):
    c = day(ver(*first), ver(plain(), i=1))
    assert (c.kind, c.why) == (J.REVIEW, "앞서 있던 권리 정보가 빠짐")


def test_mark_in_an_unusable_earlier_row_meets_a_clean_later_row():
    """걸린 행의 분배락 표시는 이어져 보여도 남는다 — 뒤에 표시 없이 이어지는 행이 오면 두 말이 반대다."""
    for lost in ({"cur_prc": ""}, {"pred_pre_sig": ...}, {"upd_rt": ...}):
        c = day(ver(plain(code="4", **lost)), ver(plain(), i=1))
        assert (c.kind, c.why) == (J.CONFLICT, "분배락 판정이 서로 다름"), lost
        assert c.ex_seen


@pytest.mark.parametrize(
    "over, why",
    [
        ({"cur_prc": ["95515"]}, "키움 가격을 읽을 수 없음"),
        ({"cur_prc": 95515}, "키움 가격을 읽을 수 없음"),
        ({"pred_pre_sig": ["5"]}, "전일 대비를 읽을 수 없음"),
        ({"pred_pre_sig": {"a": 1}}, "전일 대비를 읽을 수 없음"),
        ({"upd_rt": []}, "수정구분 · 수정비율을 읽을 수 없음"),
        ({"cur_prc": "9" * 5000}, "키움 가격을 읽을 수 없음"),
        ({"pred_pre": "9" * 5000}, "전일 대비를 읽을 수 없음"),
    ],
)
def test_odd_types_hold_only_that_day(over, why):
    c = day(ver(plain(**over)))
    assert (c.kind, c.why) == (J.REVIEW, why)


# ---------------------------------------------------------------- 직접 확인과 합치기


def man(values=(BAR,), covered=True, ex=False, **kw) -> ST.Manual:
    return ST.Manual(tuple(values), covered=covered, ex=ex, **kw)


NOTHING = ST.Manual()
ONE = {"values": ((BAR, T0),)}  # 네 값이 정해진 판정에는 받은 값이 늘 함께 있다
OK_C = J.Claim(D, J.OK, BAR, must_ex=False, **ONE)
EX_C = J.Claim(D, J.EX, BAR, "분배락일", by="code", must_ex=True, **ONE)
NOTICE_C = J.Claim(D, J.EX, BAR, "분배락일", by="notice", must_ex=True, **ONE)
GUESS_C = J.Claim(D, J.EX, BAR, "권리 변동 추정", by="guess", must_ex=True, **ONE)
NONE_N = J.Claim(D, J.NONE, must_ex=True)  # 키움 값은 없고 공시만 있는 날
REV = J.Claim(D, J.REVIEW, BAR, "직전 종가와 차이", **ONE)
CONF = J.Claim(D, J.CONFLICT, None, "원가격이 서로 다름")
NONE = J.Claim(D, J.NONE)
BLIND = J.Claim(D, J.REVIEW, None, "키움 가격을 읽을 수 없음")
OTHER = (95000, 96000, 94000, 95520)


@pytest.mark.parametrize(
    "m, c, status, oci, why",
    [
        (NOTHING, OK_C, "ok", True, ""),
        (man(), OK_C, "ok", True, ""),
        (man(covered=False), OK_C, "ok", True, ""),
        (
            man(after_ex=True),
            OK_C,
            "ok",
            True,
            "",
        ),  # 같은 값이면 조정 의심을 적용하지 않음
        (man(ex=True), OK_C, "hold", True, "분배락 여부가 직접 확인과 다름"),
        (NOTHING, EX_C, "ex", True, "분배락일"),
        (man(ex=True), EX_C, "ex", True, "분배락일"),
        (man(covered=False), EX_C, "ex", True, "분배락일"),
        (man(), EX_C, "hold", True, "분배락 여부가 직접 확인과 다름"),
        (man((), covered=True), EX_C, "hold", True, "분배락 여부가 직접 확인과 다름"),
        (NOTHING, REV, "need", True, "직전 종가와 차이"),
        (man(), REV, "ok", False, ""),
        (man(ex=True), REV, "ex", False, "분배락일"),
        (man(covered=False), REV, "need", True, "직전 종가와 차이"),
        (man((OTHER,)), REV, "hold", True, "직접 확인과 키움 원가격이 다름"),
        (man((OTHER,)), OK_C, "hold", True, "직접 확인과 키움 원가격이 다름"),
        (man((OTHER,)), EX_C, "hold", True, "직접 확인과 키움 원가격이 다름"),
        (NOTHING, CONF, "hold", True, "원가격이 서로 다름"),
        (man(), CONF, "hold", True, "원가격이 서로 다름"),
        (man((BAR, OTHER)), OK_C, "hold", False, "가격 근거 기록끼리 값이 다름"),
        (
            man(bad="가격 근거 값이 양의 정수가 아님"),
            OK_C,
            "hold",
            False,
            "가격 근거 값이 양의 정수가 아님",
        ),
        (NOTHING, NONE, "need", False, "가격 근거 필요"),
        (man(), NONE, "ok", False, ""),
        (man(ex=True), NONE, "ex", False, "분배락일"),
        (man(covered=False), NONE, "need", False, "분배락 확인 범위 밖"),
        (
            man(after_ex=True),
            NONE,
            "hold",
            False,
            "분배락 뒤에 받은 앞 날짜 값(조정값일 수 있음)",
        ),
        # 키움 값을 읽을 수 없는 날은 직접 확인만 본다
        (man(), BLIND, "ok", False, ""),
        (NOTHING, BLIND, "need", True, "키움 가격을 읽을 수 없음"),
        (man(covered=False), BLIND, "need", False, "분배락 확인 범위 밖"),
    ],
)
def test_settle_table(m, c, status, oci, why):
    x = ST.settle(m, c)
    assert (x.status, x.oci, x.why) == (status, oci, why)
    assert (x.ohlc == BAR) == (status in ("ok", "ex")) and (
        x.ohlc is None or status in ("ok", "ex")
    )


@pytest.mark.parametrize(
    "m, c, status, oci, why, by",
    [
        (NOTHING, OK_C, "ok", True, "", ""),
        (NOTHING, EX_C, "ex", True, "분배락일", "code"),
        (man(ex=True), EX_C, "ex", True, "분배락일", "code"),
        (NOTHING, NOTICE_C, "ex", True, "분배락일", "notice"),
        (man(ex=True), NOTICE_C, "ex", True, "분배락일", "notice"),
        (man(), NOTICE_C, "hold", True, "분배락 여부가 직접 확인과 다름", ""),
        (NOTHING, GUESS_C, "ex", True, "권리 변동 추정", "guess"),
        (man(covered=False), GUESS_C, "ex", True, "권리 변동 추정", "guess"),
        (man(ex=True), GUESS_C, "ex", True, "분배락일", "manual"),
        (man((), ex=True), GUESS_C, "ex", True, "분배락일", "manual"),
        (man(), GUESS_C, "hold", True, "분배락 여부가 직접 확인과 다름", ""),
        (man((OTHER,), ex=True), GUESS_C, "hold", True, None, ""),
        (man(ex=True), REV, "ex", False, "분배락일", "manual"),
        (man(ex=True), NONE_N, "ex", False, "분배락일", "manual"),
        (man(), NONE_N, "hold", True, "분배락 여부가 이미 받은 근거와 다름", ""),
        (man(covered=False), NONE_N, "need", False, "분배락 확인 범위 밖", ""),
        (NOTHING, NONE_N, "need", False, "가격 근거 필요", ""),
    ],
)
def test_what_decided_the_ex_day(m, c, status, oci, why, by):
    x = ST.settle(m, c)
    assert (x.status, x.oci, x.by) == (status, oci, by)
    assert why is None or x.why == why


def test_review_that_had_a_verdict_accepts_only_the_same_verdict():
    had_ex = J.Claim(D, J.REVIEW, BAR, "앞서 온 분배락 표시가 빠짐", must_ex=True)
    assert ST.settle(man(ex=True), had_ex).status == "ex"
    x = ST.settle(man(), had_ex)
    assert (x.status, x.why) == ("hold", "분배락 여부가 이미 받은 근거와 다름")
    had_ok = J.Claim(D, J.REVIEW, BAR, "전일 대비가 뒤에 바뀜", must_ex=False)
    assert ST.settle(man(), had_ok).status == "ok"
    assert ST.settle(man(ex=True), had_ok).status == "hold"


def test_manual_close_against_official_close_without_kiwoom():
    off = ((95520, T0),)
    c = J.Claim(D, J.NONE, official=off)
    x = ST.settle(man(), c)
    assert (x.status, x.why) == ("hold", "직접 확인 종가와 거래소 공식 종가가 다름")
    assert ST.settle(man(), J.Claim(D, J.NONE, official=((95515, T0),))).status == "ok"


def test_status_words_match_the_board():
    assert (ST.OK, ST.EX, ST.HOLD, ST.NEED) == (BS.OK, BS.EX, BS.HOLD, BS.NEED)
    assert BS.SRC_OCI == ST.SRC_OCI == "키움 원가격(OCI)"
