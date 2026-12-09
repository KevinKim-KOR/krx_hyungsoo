"""POC8-01 상황 · 추세 · 세 선택 장부 · 요약 규칙(합성 값 · 손 계산 · 독립 구현 대조 · PLAN V1 §3 · §5 · §7 · AC1 · AC2)."""

from __future__ import annotations

import math

import pytest

from app.regime_compare import regimes as RG
from app.regime_compare import verify_calc as VC
from app.regime_compare import weekly as WK
from tests import _poc8_01_fixture as FX

C = 0.002


def _k(prev: list[int], rec: list[int], lead: int = 40) -> list[int]:
    """판단일 = 마지막 위치 · 앞 10일 = prev · 최근 10일 = rec(앞에 평평한 lead 일 · 급락 사례 없음)."""
    return [prev[0]] * lead + prev + rec


# ── 모양 경계 ───────────────────────────────────────────────────────────────


def test_up_needs_both_high_and_low_strictly_higher():
    k = _k([100] * 9 + [110], [111] * 9 + [120])
    assert RG.shape(k, len(k) - 1)["up"] is True
    k2 = _k([100] * 9 + [110], [100] * 9 + [120])  # 저점 같음
    assert RG.shape(k2, len(k2) - 1)["up"] is False


def test_box_half_overlap_is_inclusive_and_both_lower_is_excluded():
    # 앞 100 ~ 120 · 최근 110 ~ 130 → 겹침 10 · 폭 30 → 2·10 < 30 → 박스 아님
    k = _k([100] + [120] * 9, [110] + [130] * 9)
    assert RG.shape(k, len(k) - 1)["box"] is False
    # 앞 100 ~ 120 · 최근 110 ~ 120 → 겹침 10 · 폭 20 → 2·10 = 20 → 박스(같음 포함)
    k = _k([100] + [120] * 9, [110] + [120] * 9)
    assert RG.shape(k, len(k) - 1)["box"] is True
    # 둘 다 낮아짐(최고 · 최저 모두 낮음)은 겹침이 커도 박스 아님
    k = _k([100] + [120] * 9, [99] + [119] * 9)
    sh = RG.shape(k, len(k) - 1)
    assert 2 * sh["overlap"] >= sh["total"] and sh["box"] is False
    # 위아래로 넓어짐(12/4 꼴)은 '둘 다 낮아짐'이 아님 → 겹침이 절반 이상이면 박스
    k = _k([100] + [120] * 9, [95] + [121] * 9)
    assert RG.shape(k, len(k) - 1)["box"] is True


def test_flat_window_is_deferred_and_short_history_is_deferred():
    k = [500] * 80
    c = RG.classify(k, 79, RG.cases(k))
    assert (c["regime"], c["why"]) == ("defer", "flat")
    assert RG.classify(k, 18, [])["why"] == "short20"
    assert RG.classify(k, 40, [])["why"] == "short60"


def _case_path() -> list[int]:
    """평평 60일 → 하루 −12%(S) → 바닥 → 회복 — 급락 사례 1개."""
    k = [10000] * 60 + [8800, 8700, 8600, 8500]  # S = 60 · 저점 8500(63)
    return k


def test_rebound_window_edges_and_ends_at_first_plus10():
    k = _case_path() + [8925]  # 64: 100·8925 = 892500 = 105·8500 → 반등(같음 포함)
    ss = RG.cases(k)
    assert ss == [60]
    assert RG.rebound(k, 64, ss)["on"] is True
    assert RG.rebound(k, 60, ss)["case"] is None  # S 당일은 사례 밖(S < j)
    k2 = k[:-1] + [8924]
    assert RG.rebound(k2, 64, RG.cases(k2))["on"] is False
    # +10% 도달(9350) 뒤 다시 +5% 구간으로 내려와도 반등 아님
    k3 = k + [9350, 9000]
    rb = RG.rebound(k3, 66, RG.cases(k3))
    assert rb["first_confirm"] == 65 and rb["on"] is False


def test_rebound_case_end_is_s_plus_60():
    base = _case_path() + [8925] * 57  # 위치 60 + 60 = 120 이 E(길이 121)
    ss = RG.cases(base)
    assert RG.rebound(base, 120, ss)["case"] == 60
    more = base + [8925]
    assert RG.rebound(more, 121, RG.cases(more))["case"] is None


def test_rebound_first_overrides_up_and_box():
    # S = 60 · 저점 8000 을 10일 지킨 뒤(앞 10일) 8050 → 8410 상승(최근 10일 · 상승 모양 + 저점 대비 +5.1%)
    k = (
        [10000] * 60
        + [8800, 8600, 8400, 8200, 8000]
        + [8000] * 10
        + [8050 + 40 * i for i in range(10)]
    )
    j = len(k) - 1
    c = RG.classify(k, j, RG.cases(k))
    assert c["regime"] == "rebound" and c["up"] is True  # 원래 맞은 조건은 상세에 남음
    assert c["case"] == 60


def test_trend_strict_and_needs_60_closes():
    k = [100] * 60
    assert RG.trend(k, 59) is False  # 같으면 현금
    assert RG.trend(k + [101], 60) is True
    assert RG.trend(k, 58) is None
    assert RG.pattern(True, False) == "HC" and RG.pattern(None, True) is None


def test_week_ends_take_last_trading_day_of_iso_week():
    days = ["2020-12-28", "2020-12-30", "2021-01-04", "2021-01-08", "2021-01-11"]
    assert RG.week_ends(days, "2020-01-01", "2021-01-10") == [1, 3]
    assert VC.week_ends(days, "2020-01-01", "2021-01-10") == [1, 3]


def test_masked_reclassification_matches_on_fixture_path():
    k = FX.cents(FX.PATH)
    js = RG.week_ends(
        [FX.iso(d) for d in FX.KF.trading_dates(len(k), start=20200102)],
        "2020-04-01",
        "2021-12-31",
    )
    assert RG.masked(k, js, RG.cases(k)) == {
        "regime": 0,
        "case": 0,
        "trend1": 0,
        "trend2": 0,
    }


def test_independent_regime_matches_runtime_on_fixture_path():
    k = FX.cents(FX.PATH)
    ss = RG.cases(k)
    assert VC.starts(k) == ss
    tab = VC.case_table(k, ss)
    seen = set()
    for j in range(19, len(k)):
        a, b = RG.classify(k, j, ss), VC.regime(k, j, tab)
        assert (a["regime"], a["why"], a["case"]) == (
            b["regime"],
            b["why"],
            b["case"],
        ), j
        seen.add(a["regime"])
    assert seen == {"rebound", "up", "box", "defer"}


# ── 세 선택 장부(손 계산 · AC2) ──────────────────────────────────────────────


def _line():
    n = 80
    k = [100.0 + (i % 3) for i in range(n)]
    close = [50.0 + i for i in range(n)]
    opn = [49.5 + i for i in range(n)]
    return FX.make_line(k, etf=close, opn=opn)


def test_buy_now_hand_calculation_and_final_liquidation():
    ln, j = _line(), 65
    got = WK.path(ln, j, {1: True})
    u = 100 / (1 + C) / ln.O[j + 1]
    assert got["values"][0] == 100.0
    assert math.isclose(got["values"][1], u * ln.I[j + 1], rel_tol=1e-15)
    final = u * ln.I[j + 10] * (1 - C)
    assert math.isclose(got["values"][10], final, rel_tol=1e-15)
    assert math.isclose(got["ret"], final / 100 - 1, rel_tol=1e-15)
    assert got["trades"] == 2 and got["end_sell"] is True
    assert got["fills"] == [["매수", 1, ln.dates[j + 1]]]


def test_wait_holds_cash_five_days_then_buys_day6_open():
    ln, j = _line(), 65
    got = WK.path(ln, j, {6: True})
    assert got["values"][:6] == [100.0] * 6
    u = 100 / (1 + C) / ln.O[j + 6]
    assert math.isclose(got["values"][6], u * ln.I[j + 6], rel_tol=1e-15)
    assert got["trades"] == 2


def test_trend_hold_then_cash_sells_day6_open_and_counts_two_trades():
    ln, j = _line(), 65
    got = WK.path(ln, j, {1: True, 6: False})
    u = 100 / (1 + C) / ln.O[j + 1]
    cash = u * ln.O[j + 6] * (1 - C)
    assert all(math.isclose(v, cash, rel_tol=1e-15) for v in got["values"][6:])
    assert got["trades"] == 2 and got["end_sell"] is False
    flat = WK.path(ln, j, {1: False, 6: False})
    assert flat["values"] == [100.0] * 11 and flat["trades"] == 0 and flat["mdd"] == 0.0


def test_drawdown_uses_net_liquidation_on_last_day():
    vals = [100.0, 101.0, 102.0, 102.0, 102.0, 102.0, 102.0, 102.0, 102.0, 102.0, 101.0]
    assert math.isclose(WK.mdd(vals), 101.0 / 102.0 - 1)
    assert WK.mdd([100.0] * 11) == 0.0


@pytest.mark.parametrize(
    "plan,buy,sell",
    [({1: True}, 1, None), ({6: True}, 6, None), ({1: True, 6: False}, 1, 6)],
)
def test_independent_holding_formula_matches_ledger(plan, buy, sell):
    ln, j = _line(), 65
    a = WK.path(ln, j, plan)
    L = {"d": ln.dates, "I": ln.I, "O": ln.O}
    b = VC.hold(L, j, buy, sell)
    assert (
        a["trades"] == b["trades"]
        and a["fills"] == b["fills"]
        and a["end_sell"] == b["end_sell"]
    )
    for x, y in zip(
        a["values"] + [a["ret"], a["mdd"]], b["values"] + [b["ret"], b["mdd"]]
    ):
        assert math.isclose(x, y, rel_tol=1e-12, abs_tol=1e-12)


def test_missing_reasons_in_order():
    ln = _line()
    assert WK.missing(ln, len(ln.dates) - 10) == "10일째 자료 없음(축 끝)"
    ln.ok[66] = False
    assert WK.missing(ln, 65) == "1일째 시가 · 체결 가능 근거 없음"
    ln = _line()
    ln.I[70] = float("nan")
    assert WK.missing(ln, 65) == "5일째 종가 없음"
    ln = _line()
    ln.seg[75] = 1
    assert WK.missing(ln, 65) == "연결 구간이 바뀜"
    assert WK.missing(_line(), 50) == "추세 신호 자료 부족"
    assert WK.missing(_line(), 65) is None


# ── 요약(동률 · 같은 값 날짜 · 추세 비교) ────────────────────────────────────


def _mk(r, m):
    return {
        "ret": r,
        "mdd": m,
        "trades": 2,
        "fills": [],
        "end_sell": True,
        "values": [],
    }


def _row(j, regime, now, wait, trend, pat, mdd=(0.0, 0.0, 0.0), case=None, why=None):
    mk = _mk
    return {
        "j": j,
        "regime": regime,
        "why": why if why is not None else ("none" if regime == "defer" else None),
        "case": case,
        "pattern": pat,
        "now": mk(now, mdd[0]),
        "wait": mk(wait, mdd[1]),
        "trend": mk(trend, mdd[2]),
        "diff": now - wait,
    }


def test_summary_ties_worst_and_deepest_pick_earlier_date():
    rows = [
        _row(
            "2021-01-08", "rebound", 0.02, 0.01, 0.02, "HH", (-0.03, -0.01, -0.03), "S1"
        ),
        _row(
            "2021-01-15",
            "rebound",
            0.01,
            0.01 + 5e-13,
            0.0,
            "CC",
            (-0.05, -0.02, 0.0),
            "S1",
        ),
        _row(
            "2021-01-22", "rebound", 0.00, 0.02, 0.02, "CH", (-0.05, -0.01, -0.01), "S2"
        ),
        _row(
            "2021-01-29", "rebound", 0.01, 0.03, 0.01, "HH", (-0.01, -0.01, -0.01), "S2"
        ),
    ]
    s = WK.summary(rows, 2)
    assert (s["ahead"], s["tie"], s["behind"]) == (1, 1, 2)
    assert s["worst"]["j"] == "2021-01-22"  # −0.02 두 주 → 앞 날짜
    assert s["deepest"]["now"]["j"] == "2021-01-15"  # −0.05 두 주 → 앞 날짜
    assert s["trend_vs_now"]["weeks"] == 2 and s["trend_vs_wait"]["weeks"] == 3
    assert math.isclose(s["mdd_diff"], s["mdd_mean"]["now"] - s["mdd_mean"]["wait"])
    v = VC.summary(rows, 2)
    assert v == s


def test_summaries_group_counts_and_rebound_cases():
    rows = [
        _row("2021-01-08", "rebound", 0.0, 0.0, 0.0, "HH", case="S1"),
        _row("2021-01-15", "rebound", 0.0, 0.0, 0.0, "HH", case="S1"),
        _row("2021-01-22", "up", 0.0, 0.0, 0.0, "HH"),
        _row("2021-01-29", "defer", 0.0, 0.0, 0.0, "HH"),
    ]
    s = WK.summaries(rows)
    assert s["rebound"]["weeks"] == 2 and s["rebound"]["cases"] == 1
    assert s["all"]["weeks"] == 4 and s["all"]["cases"] is None
    assert (
        s["box"]["weeks"] == 0
        and s["box"]["diff_mean"] is None
        and s["box"]["worst"] is None
    )
    assert VC.summaries(rows) == s


def test_headline_uses_absolute_value_with_direction_words():
    from app.regime_compare import study as ST

    base = {"weeks": 25, "cases": 11, "ahead": 10, "tie": 0, "behind": 15}
    s = dict(
        base,
        diff_mean=-0.0123,
        mdd_mean={"now": -0.031, "wait": -0.02},
        mdd_diff=-0.011,
    )
    h = ST._head(s)
    assert (
        "평균 1.23%p 더 낮았고" in h
        and "낙폭이 1.10%p 더 컸다" in h
        and "-1.23%p" not in h
    )
    s = dict(
        base, diff_mean=0.004, mdd_mean={"now": -0.01, "wait": -0.02}, mdd_diff=0.01
    )
    h = ST._head(s)
    assert "평균 0.40%p 더 높았고" in h and "낙폭이 1.00%p 더 작았다" in h
    assert (
        "앞선 주는 10주 · 동률 0주 · 뒤진 주 15주" in h
        and "25주(서로 다른 급락 11번)" in h
    )


def test_headline_tie_and_tiny_difference_words():
    from app.regime_compare import study as ST

    base = {"weeks": 3, "cases": 1, "ahead": 0, "tie": 3, "behind": 0}
    m = {"now": -0.01, "wait": -0.01}
    h = ST._head(dict(base, diff_mean=3e-17, mdd_mean=m, mdd_diff=-2e-17))
    assert "두 선택이 같았고" in h and "낙폭 평균이 같았다" in h and "0.00%p" not in h
    h = ST._head(dict(base, diff_mean=3e-5, mdd_mean=m, mdd_diff=-4e-5))
    assert "평균 0.01%p 미만 더 높았고" in h and "낙폭이 0.01%p 미만 더 컸다" in h


def test_worst_sentence_when_no_week_was_behind():
    from app.regime_compare import study as ST

    w = {"j": "2021-01-08", "now": 0.02, "wait": 0.01, "diff": 0.01}
    t = ST._worst({"worst": w})
    assert t.startswith("반등 행에서 바로 진입이 한 주 대기보다 뒤진 주는 없었다")
    assert "가장 불리했던 주는" not in t
    w = dict(w, now=0.01, wait=0.02, diff=-0.01)
    assert ST._worst({"worst": w}).startswith(
        "반등 행에서 바로 진입이 가장 불리했던 주는 2021-01-08"
    )


def test_code_files_cover_calc_imports():
    """잠금 해시 목록 = 계산 모듈이 불러오는 app 모듈 전부(새 프로세스에서 실측)."""
    import json
    import subprocess
    import sys

    from app.regime_compare.protocol import CODE_FILES

    src = (
        "import json, os, sys\n"
        "from app.regime_compare import study, sapal, inputs\n"
        "from app.regime_compare import weekly, regimes, protocol\n"
        "r = os.getcwd() + '/app/'\n"
        "ms = list(sys.modules.values())\n"
        "fs = [getattr(m, '__file__', None) or '' for m in ms]\n"
        "print(json.dumps(sorted(os.path.relpath(f) for f in fs if f.startswith(r))))\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", src], capture_output=True, text=True, check=True
    )
    loaded = set(json.loads(out.stdout.strip().splitlines()[-1]))
    assert loaded and loaded <= set(CODE_FILES), sorted(loaded - set(CODE_FILES))


def test_window_end_date_skips_weekends_and_fixed_holidays():
    from app.regime_compare import sapal as SP

    for day, n, want in (
        ("2026-12-07", 9, "2026-12-18"),  # 12/4 판단일 · 1일째 12/7 뒤 9거래일
        ("2026-12-29", 2, "2027-01-01"),  # 12/31 건너뜀(1/1 은 평일 fallback 상 거래일)
        ("2027-04-29", 2, "2027-05-03"),  # 4/30(금) · 5/1(토) · 5/3(월)
        ("2026-04-29", 2, "2026-05-04"),  # 4/30(목) · 5/1(금 · 휴장) · 5/4(월)
    ):
        assert SP._after(day, n) == VC._plus(day, n) == want
