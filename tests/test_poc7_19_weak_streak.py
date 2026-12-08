"""POC7-19 표본 · 짝 · 보류 · D20 · 판정 계산 시험 — 직접 만든 행렬(DA.Panel)만. 봉인 · 라이브 DB 를 열지 않는다.

경계는 저장 가격으로 만든다(판정 Q3): 정확히 1.00%p · 바로 아래 · 바로 위 · 동률.
"""

from __future__ import annotations

import datetime as dt
import math
from fractions import Fraction

import numpy as np
import pytest

from app.entry_timing import classify as CL
from app.entry_timing import data as DA
from app.weak_streak import outcome as OC
from app.weak_streak import population as PO
from app.weak_streak import protocol as P
from app.weak_streak import summary as SM
from app.weak_streak import verify_calc as VC
from app.weak_streak.crosscheck import cut, selection

DIC = {
    "코스피 200": ("국내", "주식"),
    "S&P 500": ("해외", "주식"),
    "코스피 선물 롱": ("국내", "주식"),
    **{f"국내 지수 {k:02d}": ("국내", "주식") for k in range(20)},
}
SUBS = (
    ("2021-01-01", "2021-01-31"),
    ("2021-02-01", "2021-02-28"),
    ("2021-03-01", "2021-12-31"),
)


def weekdays(n: int, start=dt.date(2021, 1, 4)) -> list[str]:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += dt.timedelta(days=1)
    return out


AXIS = weekdays(90)  # 2021-01-04 월 ~ 2021-05-07 금
SIG = DA.weekly_signals(AXIS)
I_SIG = SIG[6]  # 7번째 금요일(2021-02-19) — 직전 신호 · 두 창이 모두 축 안
IP_SIG = SIG[5]
S = DA.window_start(AXIS, I_SIG, P.LOOKBACK)
SP = DA.window_start(AXIS, IP_SIG, P.LOOKBACK)


def series(prev: float = 100.0, now: float = 100.0, future=None) -> list:
    """창 네 끝만 정한 연결 가격 — 직전 주 창 = 100 → prev · 이번 주 창 = 100 → now · 나머지 100."""
    x = [100.0] * len(AXIS)
    x[SP], x[IP_SIG], x[S], x[I_SIG] = 100.0, prev, 100.0, now
    if future is not None:
        for k, v in enumerate(future, start=1):
            x[I_SIG + k] = v
    return x


def panel(spec: dict) -> DA.Panel:
    """spec = {코드: {name, index, I(None = 행 없음 · nan = 행 있고 가격 없음), seg}}."""
    codes = sorted(spec)
    n = len(AXIS)
    shape = (len(codes), n)
    I_ = np.full(shape, np.nan)
    seg = np.full(shape, -1, dtype=np.int32)
    has = np.zeros(shape, dtype=bool)
    name = np.full(shape, "", dtype=object)
    idx = np.full(shape, "", dtype=object)
    for j, c in enumerate(codes):
        sp = spec[c]
        xs = sp.get("I") or series()
        segs = sp.get("seg") or [0] * n
        for t, v in enumerate(xs):
            if v is None:
                continue
            has[j, t] = True
            I_[j, t] = v
            seg[j, t] = segs[t]
            name[j, t] = sp.get("name", f"TEST {c}")
            idx[j, t] = sp.get("index", "국내 지수 00")
    return DA.Panel(
        axis=list(AXIS), codes=codes, I=I_, O=I_.copy(), C=I_.copy(), seg=seg,
        has_row=has, exec_ok=has.copy(), name=name, index_name=idx, seal={},
    )  # fmt: skip


def base_spec() -> dict:
    return {"069500": {"name": "KODEX 200", "index": "코스피 200", "I": series()}}


def wk(spec: dict, future: bool = True) -> dict:
    ctx = PO.Ctx(panel(spec), DIC, SUBS)
    return PO.week(ctx, I_SIG, IP_SIG, future)


def pairs_of(rec: dict, v: str = "MAIN") -> list:
    return [
        (p["turn"][0], p["persist"][0], p["hold"]) for p in rec["variants"][v]["pairs"]
    ]


# ── 짝 폭 경계(저장 가격 · 정확한 값) ─────────────────────────────────────────


@pytest.mark.parametrize(
    "persist_now,paired",
    [
        (98.0, True),
        (98.01, True),
        (97.99, False),
        (98.000001, True),
        (97.999999, False),
    ],
)
def test_band_inclusive_on_stored_prices(persist_now, paired):
    """이번 주 −1.00% 전환 vs 연속 약세(저장 가격 98 = 정확히 1.00%p · 98.01 아래 · 97.99 위)."""
    spec = base_spec()
    spec["100001"] = {"index": "국내 지수 01", "I": series(prev=100.0, now=99.0)}
    spec["100002"] = {"index": "국내 지수 02", "I": series(prev=99.0, now=persist_now)}
    rec = wk(spec)
    assert rec["variants"]["MAIN"]["counts"]["turn"] == 1
    assert rec["variants"]["MAIN"]["counts"]["persist"] == 1
    assert (pairs_of(rec) == [("100001", "100002", None)]) is paired
    assert rec["variants"]["MAIN"]["counts"]["pairs_estimated"] == 0  # 두 쪽 모두 공식


def test_exact_one_pct_would_fail_in_floats():
    """부동소수 계산이면 장부상 정확히 1.00%p 가 0.01 을 넘어 빠진다 — 정확한 값 비교가 필요한 이유."""
    assert (0.99 - 1) - (0.98 - 1) > 0.01
    assert Fraction(99.0) / Fraction(100.0) - Fraction(98.0) / Fraction(100.0) == P.BAND


def test_ties_break_by_turn_then_persist_code_and_each_code_once():
    spec = base_spec()
    # 전환 둘이 같은 연속 약세 하나와 같은 차이(0.5%p) → 전환 코드 순 · 진 쪽은 짝 없음
    spec["300002"] = {"index": "국내 지수 01", "I": series(prev=100.5, now=98.5)}
    spec["300001"] = {"index": "국내 지수 02", "I": series(prev=100.0, now=99.5)}
    spec["400001"] = {"index": "국내 지수 03", "I": series(prev=99.0, now=99.0)}
    rec = wk(spec)
    assert pairs_of(rec) == [("300001", "400001", None)]
    c = rec["variants"]["MAIN"]["counts"]
    assert (c["turn_unmatched"], c["persist_unmatched"]) == (1, 0)
    # 연속 약세 둘이 같은 전환 하나와 같은 차이 → 연속 코드 순
    spec = base_spec()
    spec["300001"] = {"index": "국내 지수 01", "I": series(prev=100.0, now=99.0)}
    spec["400002"] = {"index": "국내 지수 02", "I": series(prev=99.0, now=98.5)}
    spec["400001"] = {"index": "국내 지수 03", "I": series(prev=99.0, now=99.5)}
    assert pairs_of(wk(spec)) == [("300001", "400001", None)]


def test_tie_order_is_turn_code_then_persist_code():
    """같은 차이 두 쌍(300001 · 400002)(300002 · 400001) — 전환 코드 순이 먼저(연속 코드 순이면 거꾸로)."""
    spec = base_spec()
    spec["300001"] = {
        "index": "국내 지수 01",
        "I": series(prev=100.0, now=99.0),
    }  # −1.0%
    spec["300002"] = {
        "index": "국내 지수 02",
        "I": series(prev=100.0, now=98.0),
    }  # −2.0%
    spec["400001"] = {
        "index": "국내 지수 03",
        "I": series(prev=99.0, now=97.5),
    }  # −2.5%
    spec["400002"] = {
        "index": "국내 지수 04",
        "I": series(prev=99.0, now=99.5),
    }  # −0.5%
    rec = wk(spec)
    assert pairs_of(rec) == [("300001", "400002", None), ("300002", "400001", None)]
    assert [p["diff"] for p in rec["variants"]["MAIN"]["pairs"]] == [0.005, 0.005]
    src = VC.week(_src(spec), {}, DIC, SUBS, I_SIG, IP_SIG)
    assert [
        (q["turn"][0], q["persist"][0]) for q in src["variants"]["MAIN"]["pairs"]
    ] == [
        ("300001", "400002"),
        ("300002", "400001"),
    ]


def test_greedy_takes_smallest_diff_first():
    spec = base_spec()
    spec["300001"] = {
        "index": "국내 지수 01",
        "I": series(prev=100.0, now=99.0),
    }  # −1.0%
    spec["300002"] = {
        "index": "국내 지수 02",
        "I": series(prev=100.0, now=98.0),
    }  # −2.0%
    spec["400001"] = {
        "index": "국내 지수 03",
        "I": series(prev=99.0, now=98.5),
    }  # −1.5%
    spec["400002"] = {
        "index": "국내 지수 04",
        "I": series(prev=99.0, now=98.25),
    }  # −1.75%
    rec = wk(spec)
    # 후보 (0.25 · 300002 · 400002) · (0.5 · 300001 · 400001)
    #      (0.5 · 300002 · 400001) · (0.75 · 300001 · 400002)
    assert pairs_of(rec) == [("300002", "400002", None), ("300001", "400001", None)]
    assert [p["diff"] for p in rec["variants"]["MAIN"]["pairs"]] == [0.0025, 0.005]


# ── 그룹 · 대표 · 제외 ──────────────────────────────────────────────────────


def test_group_boundaries_prev_zero_is_turn_now_zero_is_neither():
    spec = base_spec()
    spec["300001"] = {
        "index": "국내 지수 01",
        "I": series(prev=100.0, now=99.5),
    }  # 직전 0 → 전환
    spec["300002"] = {
        "index": "국내 지수 02",
        "I": series(prev=99.0, now=100.0),
    }  # 이번 0 → 없음
    spec["300003"] = {
        "index": "국내 지수 03",
        "I": series(prev=101.0, now=100.5),
    }  # 이번 + → 없음
    spec["300004"] = {"index": "국내 지수 04", "I": series(prev=99.5, now=99.0)}  # 연속
    c = wk(spec)["variants"]["MAIN"]["counts"]
    assert (c["turn"], c["persist"], c["now_zero"], c["now_pos"]) == (1, 1, 1, 1)


def test_bench_index_group_excluded_whole_and_would_be_rep_recorded():
    """판정 Q1 — 069500 과 같은 지수명 묶음 전체를 뺀다 · 069500 보다 코드가 앞선 종목이 대표 후보였음을 남김."""
    spec = base_spec()
    spec["000010"] = {"index": "코스피 200", "I": series(prev=99.0, now=98.0)}
    spec["000020"] = {"index": "코스피 200", "I": series(prev=None, now=98.0)}
    spec["000020"]["I"][IP_SIG] = None  # 직전 주 값 없음 → 대표 후보 아님
    spec["300001"] = {"index": "국내 지수 01", "I": series(prev=100.0, now=98.5)}
    rec = wk(spec)
    v = rec["variants"]["MAIN"]
    assert v["bench_group"] == ["000010", "000020", "069500"]
    assert v["bench_group_rep"] == "000010"
    assert v["counts"]["ex_bench_index"] == 3 and v["counts"]["persist"] == 0
    assert pairs_of(rec) == []
    assert rec["bench"]["index"] == "코스피 200"


def test_representative_is_smallest_code_with_both_weeks():
    spec = base_spec()
    a = series(prev=100.0, now=99.0)
    a[IP_SIG] = None  # 작은 코드인데 직전 주 값 없음 → 대표 못 됨
    spec["100001"] = {"index": "국내 지수 01", "I": a}
    spec["100002"] = {"index": "국내 지수 01", "I": series(prev=99.0, now=98.5)}
    spec["100003"] = {"index": "국내 지수 01", "I": series(prev=100.0, now=99.0)}
    v = wk(spec)["variants"]["MAIN"]
    assert (
        v["counts"]["ex_no_prev"] == 1 and v["counts"]["valid"] == 2
    )  # 069500 은 기준 묶음
    assert v["counts"]["reps"] == 1
    assert [r[0] for r in v["persist"]] == ["100002"] and v["turn"] == []


def test_targets_name_classification_futures_and_variants():
    spec = base_spec()
    spec["100001"] = {"index": "국내 지수 01", "I": series(prev=100.0, now=99.0)}
    spec["200001"] = {
        "index": "코스닥 추정 지수",
        "I": series(prev=99.0, now=98.8),
    }  # 명칭 추정
    spec["300001"] = {"index": "S&P 500", "I": series(prev=99.0, now=98.8)}  # 해외
    spec["400001"] = {
        "index": "FnGuide 화학 지수",
        "I": series(prev=99.0, now=98.8),
    }  # 미확인
    spec["500001"] = {"name": "TEST 레버리지", "index": "국내 지수 05"}  # 이름 제외
    spec["600001"] = {
        "index": "코스피 선물 롱",
        "I": series(prev=99.0, now=98.8),
    }  # 지수명 선물
    rec = wk(spec)
    assert rec["common"] == {"listed": 7, "ex_name": 1, "ex_not_de": 1, "ex_unknown": 1}
    assert rec["unknown"] == {CL.REASON["provider"]: 1}
    m, o = rec["variants"]["MAIN"], rec["variants"]["OFFICIAL"]
    assert m["counts"]["ex_futures_index"] == 1 and m["counts"]["valid_estimated"] == 1
    assert pairs_of(rec, "MAIN") == [("100001", "200001", None)]
    assert o["counts"]["ex_estimated"] == 1 and pairs_of(rec, "OFFICIAL") == []
    assert m["counts"]["pairs_estimated"] == 1 and o["counts"]["pairs_estimated"] == 0
    assert m["targets_sha"] != o["targets_sha"]


def test_bench_invalid_week_is_empty_slot():
    spec = base_spec()
    spec["069500"]["I"][SP] = float("nan")
    rec = wk(spec)
    assert rec["status"] == "BENCH_INVALID" and rec["variants"] == {
        "MAIN": None,
        "OFFICIAL": None,
    }


# ── 보류 · D20 · 주 값 ──────────────────────────────────────────────────────


def _pair_spec(turn_future=None, persist_future=None):
    spec = base_spec()
    spec["100001"] = {"index": "국내 지수 01", "I": series(100.0, 99.0, turn_future)}
    spec["100002"] = {"index": "국내 지수 02", "I": series(99.0, 98.5, persist_future)}
    return spec


@pytest.mark.parametrize("why", ["NO_ROW", "SEG_BREAK", "NO_PRICE"])
def test_hold_reasons_from_rows_segments_prices(why):
    spec = _pair_spec()
    x = spec["100002"]["I"]
    if why == "NO_ROW":
        x[I_SIG + 7] = None
    elif why == "NO_PRICE":
        x[I_SIG + 20] = float("nan")
    else:
        spec["100002"]["seg"] = [0] * (I_SIG + 5) + [1] * (len(AXIS) - I_SIG - 5)
    rec = wk(spec)
    assert pairs_of(rec) == [("100001", "100002", why)]
    c = rec["variants"]["MAIN"]["counts"]
    assert c["pairs_evaluable"] == 0 and c["hold_" + why] == 1
    out = OC.week_outcome(panel(spec), {c: j for j, c in enumerate(sorted(spec))}, I_SIG,
                          rec["variants"]["MAIN"])  # fmt: skip
    assert out == {
        "pairs": [None],
        "n": 0,
        "value": None,
        "turn": None,
        "persist": None,
    }


def test_axis_short_hold_and_no_future_view():
    p = panel(_pair_spec())
    ctx = PO.Ctx(p, DIC, SUBS)
    assert PO.hold(p, 1, len(AXIS) - 20) == "AXIS_SHORT"
    assert PO.hold(p, 1, len(AXIS) - 21) is None
    rec = PO.week(ctx, I_SIG, IP_SIG, future=False)
    assert pairs_of(rec) == [("100001", "100002", None)] and rec["d20_days"] is None
    assert rec["variants"]["MAIN"]["counts"]["pairs_evaluable"] == 0


def test_d20_value_pair_diff_and_week_mean():
    tf = [100.0] * 20
    tf[4] = 96.0  # 전환 최저 −4%
    pf = [99.0] * 20
    pf[9] = 90.0  # 연속 최저 90/98.5 − 1
    spec = _pair_spec(tf, pf)
    spec["100003"] = {
        "index": "국내 지수 03",
        "I": series(100.0, 97.0, [101.0] * 20),
    }  # 오르기만
    spec["100004"] = {"index": "국내 지수 04", "I": series(99.5, 96.75, [99.25] * 20)}
    p = panel(spec)
    rec = PO.week(PO.Ctx(p, DIC, SUBS), I_SIG, IP_SIG)
    assert pairs_of(rec) == [("100003", "100004", None), ("100001", "100002", None)]
    out = OC.week_outcome(
        p, {c: j for j, c in enumerate(p.codes)}, I_SIG, rec["variants"]["MAIN"]
    )
    assert out["pairs"][0] == [0.0, 0.0, 0.0]  # 모두 높거나 같으면 0
    a, b = 96.0 / 99.0 - 1.0, 90.0 / 98.5 - 1.0
    assert (
        out["pairs"][1] == [a, b, a - b] and a - b > 0
    )  # 양수 = 연속 쪽 하락폭이 더 큼
    assert out["value"] == math.fsum([0.0, a - b]) / 2 and out["n"] == 2


def test_after_signal_prices_change_d20_only():
    """AC1 ④ — 신호일 뒤 가격만 바꾸면 그룹 · 짝 · 보류는 같고 D20 만 바뀐다 · 지운 자료로도 같은 표본."""
    s1 = _pair_spec([95.0] * 20, [99.0] * 20)
    s2 = _pair_spec([99.0] * 20, [80.0] * 20)
    p1, p2 = panel(s1), panel(s2)
    r1 = PO.week(PO.Ctx(p1, DIC, SUBS), I_SIG, IP_SIG)
    r2 = PO.week(PO.Ctx(p2, DIC, SUBS), I_SIG, IP_SIG)
    assert r1 == r2
    ci = {c: j for j, c in enumerate(p1.codes)}
    o1 = OC.week_outcome(p1, ci, I_SIG, r1["variants"]["MAIN"])
    o2 = OC.week_outcome(p2, ci, I_SIG, r2["variants"]["MAIN"])
    assert o1["value"] < 0 < o2["value"]
    masked = PO.week(PO.Ctx(cut(p1, I_SIG), DIC, SUBS), I_SIG, IP_SIG, future=False)
    assert selection(masked) == selection(r1)


def test_outcome_refuses_record_that_disagrees_with_prices():
    spec = _pair_spec([100.0] * 20, [99.0] * 20)
    p = panel(spec)
    rec = PO.week(PO.Ctx(p, DIC, SUBS), I_SIG, IP_SIG)
    p.I[1, I_SIG + 3] = np.nan  # 표본 뒤 가격이 사라짐
    with pytest.raises(P.CheckRequired, match="평가 가능 판정과 다름"):
        OC.week_outcome(
            p, {c: j for j, c in enumerate(p.codes)}, I_SIG, rec["variants"]["MAIN"]
        )
    rec["variants"]["MAIN"]["pairs"][0]["turn_seg"] = 9
    with pytest.raises(P.CheckRequired, match="가격 구간"):
        OC.week_outcome(panel(spec), {c: j for j, c in enumerate(p.codes)}, I_SIG,
                        rec["variants"]["MAIN"])  # fmt: skip


# ── 판정 순서 · 경계 ────────────────────────────────────────────────────────


def _st(overall, lo, weeks=60, pairs=300, subs=(30, 30, 30), means=(0.01, 0.01, -0.01)):
    return {
        "weeks": weeks,
        "pairs": pairs,
        "overall": overall,
        "bootstrap": {"lo": lo},
        "subs": [{"weeks": w, "mean": m} for w, m in zip(subs, means)],
    }


VERDICT_CASES = [
    (_st(0.02, 0.001), "CANDIDATE"),
    (_st(0.01, 0.001), "CANDIDATE"),  # c1 경계 포함
    (_st(0.0099999, 0.001), "RETRO"),
    (_st(0.02, 0.0), "RETRO"),  # c3 하한 > 0
    (_st(0.02, 0.001, means=(0.01, -0.01, 0.0)), "RETRO"),  # c2 = 1 구간
    (_st(0.0, 0.001), "NOT_OBSERVED"),  # 0 = 미관측
    (_st(-0.01, -0.02), "NOT_OBSERVED"),
    (_st(0.02, 0.001, weeks=51), "UNDECIDABLE"),
    (_st(0.02, 0.001, weeks=52, pairs=259), "UNDECIDABLE"),
    (_st(0.02, 0.001, subs=(26, 26, 25)), "UNDECIDABLE"),
    (_st(-0.05, -0.06, subs=(26, 26, 25)), "UNDECIDABLE"),  # 요건이 먼저
    (_st(0.02, 0.001, weeks=52, pairs=260, subs=(26, 26, 26)), "CANDIDATE"),
    (
        _st(None, None, weeks=0, pairs=0, subs=(0, 0, 0), means=(None,) * 3),
        "UNDECIDABLE",
    ),
]


@pytest.mark.parametrize("st,code", VERDICT_CASES)
def test_verdict_order_and_bounds_same_in_run_and_verify(st, code):
    a, b = SM.verdict(st), VC.judge(st)
    assert a == b and a["code"] == code and a["name"] == P.VERDICTS[code]


def test_first_page_flags_direction_difference_and_states_limits():
    st = {
        "MAIN": {"weeks": 60, "pairs": 300, "overall": 0.002,
                 "bootstrap": {"lo": -0.001, "hi": 0.004}},
        "OFFICIAL": {"weeks": 60, "pairs": 290, "overall": -0.001,
                     "bootstrap": {"lo": -0.003, "hi": 0.001}},
    }  # fmt: skip
    jd = {
        "MAIN": SM.verdict(_st(0.002, -0.001)),
        "OFFICIAL": SM.verdict(_st(-0.001, -0.003)),
    }
    counts = {"variants": {"MAIN": {"bench_group": {"excluded": 5}}}}
    a = SM.first_page(st, jd, counts)
    assert a == VC.page(st, jd, counts)
    assert a["direction_same"] is False and "MAIN" in a["direction_note"]
    assert a["verdict"] == "회고 설명" and a["answer"] == P.ANSWERS["RETRO"]
    assert (
        a["price_note"] == "봉인 KRX 기준가 연결 가격 · 분배금 현금흐름 별도 계상 없음"
    )
    joined = " ".join(a["limits"])
    for word in ("겹친다", "이미 쓴 기간", "공개 시각", "분류"):
        assert word in joined
    st["OFFICIAL"]["overall"] = 0.0001
    assert SM.first_page(st, jd, counts)["direction_same"] is True


def test_signal_lists_same_in_run_and_verify():
    for span in (("2021-01-15", "2021-05-07"), ("2021-01-22", "2021-04-30")):
        got = PO.signals(AXIS, span)
        assert got == VC.signal_pairs(AXIS, span)
    with pytest.raises(P.CheckRequired, match="직전 신호일"):
        PO.signals(AXIS, ("2021-01-01", "2021-02-01"))
    for i in SIG:
        assert DA.window_start(AXIS, i, P.LOOKBACK) == VC.start_of(AXIS, i)


# ── 독립 검산(verify_calc)이 같은 경계에서 같은 표본 · 성과를 내는지 ─────────────────


def _src(spec: dict) -> VC.Src:
    """같은 시나리오를 검산의 종목별 날짜 사전으로(행렬을 거치지 않는 읽기 꼴)."""
    p = panel(spec)
    rows: dict = {}
    for j, c in enumerate(p.codes):
        per = {}
        for t, d in enumerate(AXIS):
            if p.has_row[j, t]:
                v = float(p.I[j, t])
                price = v if math.isfinite(v) else None
                per[d] = (
                    price,
                    int(p.seg[j, t]),
                    p.name[j, t],
                    p.index_name[j, t],
                    price,
                )
        rows[c] = per
    return VC.Src(list(AXIS), rows, {})


def _two(turn_now: float, persist_now: float, **extra) -> dict:
    spec = base_spec()
    spec["100001"] = {"index": "국내 지수 01", "I": series(100.0, turn_now)}
    spec["100002"] = {"index": "국내 지수 02", "I": series(99.0, persist_now)}
    spec.update(extra)
    return spec


def _hold(why: str) -> dict:
    spec = _pair_spec([97.0] * 20, [96.0] * 20)
    if why == "NO_ROW":
        spec["100002"]["I"][I_SIG + 7] = None
    elif why == "NO_PRICE":
        spec["100002"]["I"][I_SIG + 20] = float("nan")
    else:
        spec["100002"]["seg"] = [0] * (I_SIG + 5) + [1] * (len(AXIS) - I_SIG - 5)
    return spec


def _mixed() -> dict:
    spec = _two(99.0, 98.0)
    spec["000010"] = {"index": "코스피 200", "I": series(99.0, 98.5)}
    spec["100003"] = {
        "index": "국내 지수 01",
        "I": series(99.0, 98.5),
    }  # 같은 지수 · 대표 아님
    spec["200001"] = {"index": "코스닥 추정 지수", "I": series(99.0, 98.75)}
    spec["300001"] = {"index": "S&P 500", "I": series(99.0, 98.75)}
    spec["400001"] = {"index": "FnGuide 화학 지수", "I": series(99.0, 98.75)}
    spec["500001"] = {"name": "TEST 레버리지", "index": "국내 지수 05"}
    spec["600001"] = {"index": "코스피 선물 롱", "I": series(99.0, 98.75)}
    spec["700001"] = {
        "index": "국내 지수 07",
        "I": series(100.5, 98.5),
    }  # 전환 · 동률 후보
    spec["700002"] = {"index": "국내 지수 08", "I": series(100.0, 100.0)}  # 이번 0
    return spec


SCENARIOS = {
    "band_exact": lambda: _two(99.0, 98.0),
    "band_below": lambda: _two(99.0, 98.01),
    "band_above": lambda: _two(99.0, 97.99),
    "tie_turn": lambda: _two(99.5, 99.0, **{"100000": {"index": "국내 지수 09",
                                                       "I": series(100.5, 98.5)}}),
    "tie_persist": lambda: _two(99.0, 99.5, **{"100000": {"index": "국내 지수 09",
                                                          "I": series(99.0, 98.5)}}),
    "mixed": _mixed,
    "hold_NO_ROW": lambda: _hold("NO_ROW"),
    "hold_SEG_BREAK": lambda: _hold("SEG_BREAK"),
    "hold_NO_PRICE": lambda: _hold("NO_PRICE"),
    "d20": lambda: _pair_spec([100.0, 96.0] + [99.5] * 18, [99.0] * 9 + [90.0] + [99.0] * 10),
}  # fmt: skip


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_verify_calc_matches_run_on_each_scenario(name):
    from app.weak_streak.flow import norm

    spec = SCENARIOS[name]()
    p = panel(spec)
    run = norm([PO.week(PO.Ctx(p, DIC, SUBS), I_SIG, IP_SIG)])
    src = _src(spec)
    again = norm([VC.week(src, {}, DIC, SUBS, I_SIG, IP_SIG)])
    assert again == run
    assert norm(VC.outcomes(src, run)) == norm(OC.evaluate(p, run))
    assert VC.denominator(run, SUBS) == norm(PO.denominator(run, SUBS))
    if name.startswith("band"):
        assert bool(run[0]["variants"]["MAIN"]["pairs"]) is (name != "band_above")
