"""POC7-09 짝짓기 · 일간 변동성 · 하락폭 · 요약 · 판정 — 손으로 만든 작은 행렬(봉인 DB · 라이브 DB 안 엶)."""

from __future__ import annotations

from fractions import Fraction

import numpy as np
import pytest

from app.candidate_compare import population as PO
from app.candidate_volatility import evaluate as EV
from app.candidate_volatility import protocol as P
from app.candidate_volatility import select as SE
from app.candidate_volatility import study as ST
from app.candidate_volatility import verify_calc as VC
from app.candidate_volatility import verify_judge as VJ
from app.entry_timing import data as DA

C = 0.002


def mk(closes: dict[str, list[float]], vols: dict[str, list] | None = None) -> PO.Data:
    """종목 → 날마다 연결 종가(None = 행 없음) · 거래량(None = 미확인)."""
    codes = sorted(closes)
    m = len(next(iter(closes.values())))
    axis = [f"2024-01-{d + 1:02d}" for d in range(m)]
    i_arr = np.full((len(codes), m), np.nan)
    has = np.zeros((len(codes), m), dtype=bool)
    vol = np.full((len(codes), m), np.nan)
    for j, c in enumerate(codes):
        for t, v in enumerate(closes[c]):
            if v is not None:
                i_arr[j, t], has[j, t] = v, True
            vv = (vols or {}).get(c, [1000] * m)[t]
            if vv is not None and v is not None:
                vol[j, t] = vv
    shape = (len(codes), m)
    panel = DA.Panel(
        axis=axis,
        codes=codes,
        I=i_arr,
        O=i_arr.copy(),
        C=i_arr.copy(),
        seg=np.zeros(shape, dtype=np.int32),
        has_row=has,
        exec_ok=has.copy(),
        name=np.full(shape, "", dtype=object),
        index_name=np.full(shape, "", dtype=object),
    )
    return PO.Data(panel=panel, vol=vol)


# ── 짝짓기 ───────────────────────────────────────────────────


def test_pairs_first_without_pair_lets_second_take_fourth():
    order = [
        ("A", 0.120),
        ("B", 0.095),
        ("C", 0.090),
        ("D", 0.088),
        ("E", 0.084),
        ("F", 0.081),
    ]
    got = SE.pairs(order)
    assert [p["alt"] for p in got] == [None, "D", "E"]
    assert got[1]["alt_rank"] == 4 and got[2]["alt_rank"] == 5
    assert got[1]["gap"] == float(Fraction(0.095) - Fraction(0.088))


def test_pairs_only_outside_three_and_each_alt_once():
    order = [("A", 0.100), ("B", 0.0995), ("C", 0.099), ("D", 0.0985), ("E", 0.02)]
    got = SE.pairs(order)
    # B 와 C 는 기존 후보라 짝이 아님 · D 는 A 가 먼저 가져가 B · C 는 짝 없음(E 는 허용 밖)
    assert [p["alt"] for p in got] == ["D", None, None]


def test_pairs_equal_gap_takes_higher_rank():
    order = [("A", 0.080), ("B", 0.079), ("C", 0.078), ("D", 0.075), ("E", 0.075)]
    assert SE.pairs(order)[0]["alt"] == "D"


def test_pairs_boundary_equal_is_included(monkeypatch):
    # 10진 1/100 은 두 이진 소수의 차이로 정확히 나올 수 없어 이진으로 나뉘는 τ 로 경계를 시험
    monkeypatch.setattr(SE, "TAU", Fraction(1, 4))
    order = [("A", 0.75), ("B", 0.7), ("C", 0.6), ("D", 0.5), ("E", 0.49)]
    assert SE.pairs(order)[0]["alt"] == "D"
    monkeypatch.setattr(VC, "TAU", Fraction(1, 4))
    assert VC._match(order)[0] == 3


def test_pairs_exact_fraction_not_float_difference():
    # 부동소수 차이(0.01 근처)로 보면 갈릴 수 있는 값 — 입력값끼리의 정확한 분수로 비교
    a, d = 0.5, 0.49
    order = [("A", a), ("B", 0.495), ("C", 0.494), ("D", d)]
    want = abs(Fraction(a) - Fraction(d)) <= Fraction(1, 100)
    assert (SE.pairs(order)[0]["alt"] == "D") is want
    assert (VC._match(order)[0] == 3) is want


def test_pairs_same_as_independent_match():
    rng = np.random.default_rng(3)
    for _ in range(200):
        vals = sorted(rng.uniform(0, 0.05, 12).round(4), reverse=True)
        order = sorted(
            ((f"C{k:02d}", float(v)) for k, v in enumerate(vals)),
            key=lambda x: (-x[1], x[0]),
        )
        a = [p["alt_rank"] - 1 if p["alt"] else None for p in SE.pairs(order)]
        assert a == VC._match(order)


# ── 일간 변동성 ───────────────────────────────────────────────


def _walk(n: int, sd: float, seed: int) -> list[float]:
    r = np.random.default_rng(seed).normal(0, sd, n)
    return list(100 * np.cumprod(1 + r))


def test_compare_lower_volatility_swaps_and_equal_keeps():
    x = _walk(12, 0.02, 1)
    y = _walk(12, 0.005, 2)
    d = mk({"X": x, "Y": y, "Z": [2 * v for v in x]})
    ci = d.panel.ci
    got = SE.compare(d, ci["X"], ci["Y"], 0, 11)
    assert got["swap"] and got["why"] == "LOWER" and got["sd_alt"] < got["sd_base"]
    assert got["n_sched"] == 11 and got["n_common"] == 11 and got["enough"]
    back = SE.compare(d, ci["Y"], ci["X"], 0, 11)
    assert not back["swap"] and back["why"] == "HIGHER"
    same = SE.compare(
        d, ci["X"], ci["Z"], 0, 11
    )  # 두 배 = 같은 수익률(이진 배수라 정확히 같음)
    assert not same["swap"] and same["why"] == "EQUAL"


@pytest.mark.parametrize("bad", [0, None])
def test_no_trade_or_unknown_volume_cuts_both_intervals_on_both(bad):
    x, y = _walk(11, 0.02, 1), _walk(11, 0.005, 2)
    vy = [1000] * 11
    vy[5] = bad
    d = mk({"X": x, "Y": y}, {"Y": vy})
    ci = d.panel.ci
    got = SE.compare(d, ci["X"], ci["Y"], 0, 10)
    assert got["n_sched"] == 10 and got["n_price"] == 10 and got["n_common"] == 8
    okx, _ = SE.days(d, ci["X"], 0, 10)
    oky, _ = SE.days(d, ci["Y"], 0, 10)
    assert 5 in okx and 5 not in oky and 6 not in oky
    assert sorted(okx & oky) == [1, 2, 3, 4, 7, 8, 9, 10]


def test_eighty_percent_boundary_counts_equal_as_enough():
    x, y = _walk(11, 0.02, 1), _walk(11, 0.005, 2)
    v_one = [1000] * 11
    v_one[10] = 0  # 마지막 구간 하나 빠짐 → 9/10
    v_two = [1000] * 11
    v_two[5] = 0  # 두 구간 빠짐 → 8/10 = 80% 충족
    v_three = list(v_two)
    v_three[10] = 0  # 세 구간 → 7/10 미달
    for vols, n, ok in ((v_one, 9, True), (v_two, 8, True), (v_three, 7, False)):
        d = mk({"X": x, "Y": y}, {"Y": vols})
        got = SE.compare(d, 0, 1, 0, 10)
        assert (got["n_common"], got["enough"]) == (n, ok)
        if not ok:
            assert got["why"] == "SHORT" and not got["swap"] and got["sd_base"] is None


def test_sumsq_is_exact_on_float_inputs_and_matches_independent_form():
    rs = [0.01, -0.02, 0.003, 0.1 / 3]
    q = SE.sumsq(rs)
    xs = [Fraction(r) for r in rs]
    m = sum(xs) / 4
    assert q == sum((x - m) ** 2 for x in xs) == VC._ss(rs)


def test_select_puts_alt_in_base_rank_slot():
    x = _walk(12, 0.02, 1)
    d = mk(
        {
            "A": x,
            "B": _walk(12, 0.02, 5),
            "C": _walk(12, 0.02, 6),
            "D": _walk(12, 0.001, 7),
        }
    )
    order = [("A", 0.05), ("B", 0.045), ("C", 0.044), ("D", 0.041)]
    got = SE.select(d, order, 0, 11)
    assert [p["base"] for p in got["pairs"]] == ["A", "B", "C"]
    assert [p["alt"] for p in got["pairs"]] == ["D", None, None]
    assert got["pairs"][0]["swap"] and got["picks"] == ["D", "B", "C"]
    assert got["changed"] is True


# ── 하락폭 ─────────────────────────────────────────────────────


def _slot(code: str, o1: float, x: float) -> dict:
    return {
        "code": code,
        "entry": "OK",
        "exit": "OK",
        "why": None,
        "entry_px": o1,
        "exit_px": x,
    }


def test_drawdown_principal_based_with_costs_and_no_entry_point():
    d = mk({"A": [100, 97, 99, 98, 100, 102, 103]})
    path = EV.slot_path(d, _slot("A", 100.0, 103.0), 0, 5, C)
    assert len(path) == 6  # 종가 5개(e1 ~ e2 − 1) + 청산 · 편입 시가 점 없음
    assert path[0] == 100 / 100.0 / (1 + C) and path[1] == 97 / 100.0 / (1 + C)
    assert path[-1] == 103.0 * (1 - C) / (100.0 * (1 + C))
    dd, agg = EV.drawdown(d, [_slot("A", 100.0, 103.0)], 0, 5, C)
    assert dd == pytest.approx(1 - 97 / 100 / (1 + C)) and agg == path


def test_drawdown_zero_when_never_below_principal_and_cash_is_one():
    d = mk({"A": [100, 101, 102, 103, 104, 105, 106]})
    cash = {
        "code": "A",
        "entry": "CASH",
        "exit": None,
        "why": "NO_TRADE_E1",
        "value": "CASH",
    }
    dd, agg = EV.drawdown(d, [_slot("A", 100.0, 106.0), cash], 0, 5, 0.0)
    assert dd == 0.0 and all(v >= 1.0 for v in agg)
    assert EV.slot_path(d, cash, 0, 5, C) == [1.0] * 6


def test_drawdown_unknown_when_holding_close_missing():
    d = mk({"A": [100, 99, None, 98, 100, 102, 103]})
    assert EV.slot_path(d, _slot("A", 100.0, 103.0), 0, 5, C) is None
    assert EV.drawdown(d, [_slot("A", 100.0, 103.0)], 0, 5, C) == (None, None)


# ── 요약 · 판정 ────────────────────────────────────────────────


def _row(status: str, d=None, g=None, same=False, sub=0, cash=(0, 0)) -> dict:
    slot = {"code": "A", "entry": "OK", "exit": "OK", "why": None}
    e = {
        "status": status,
        "same": same,
        "slots_base": [slot] * 3,
        "slots_vol": [slot] * 3,
    }
    e.update(ret_base=None, ret_vol=None, d=None, dd_base=None, dd_vol=None, g=None)
    if status in ("OK", "RET_ONLY"):
        e.update(
            ret_base=0.01, ret_vol=0.01 + d, d=d, dd_base=0.02, dd_vol=None, kodex=None
        )
        e.update(cash_base=cash[0], cash_vol=cash[1])
    if status == "OK":
        e.update(dd_vol=0.02 - g, g=g)
    if status == "RET_ONLY":
        e["dd_gaps"] = [["vol", "A", "2024-01-03", "NO_ROW"]]
    rg = {"status": "OK", "changed": not same, "turn_base": None, "turn_vol": None}
    rg.update({k: e for k in P.KEYS})
    return {"signal": "x", "sub": sub, "status": "OK", "ranges": {"high": rg}}


def test_summary_common_weeks_only_and_ret_only_is_reference():
    rows = [
        _row("OK", d=0.002, g=0.001),
        _row("OK", d=0.0, g=0.0, same=True),
        _row("RET_ONLY", d=0.5),
        _row("INVALID"),
    ]
    for f in (ST.summarize, VJ.summary):
        s = f(rows, "high", "base")
        assert (
            s["scheduled"],
            s["common"],
            s["changed"],
            s["ret_only"],
            s["invalid"],
        ) == (4, 2, 1, 1, 1)
        assert s["d"] == pytest.approx(0.001) and s["g"] == pytest.approx(0.0005)
        assert s["ret_weeks"] == 3 and s["ret_d"] == pytest.approx(0.502 / 3)
        assert s["ret_only_side"] == {"base": 0, "vol": 1, "both": 0}
        assert s["ret_only_why"] == {"NO_ROW": 1}
        assert s["d_ci"]["n_slots"] == 4 and s["d_ci"]["n_valid"] == 2
        assert s["changed_d"] == pytest.approx(0.002)


def _sm(**over) -> dict:
    s = {
        "scheduled": 294,
        "common": 294,
        "changed": 26,
        "unconfirmed_share": 0.0,
        "d": 0.001,
        "g": 0.001,
        "d_ci": {"lo": 0.0},
        "g_ci": {"lo": 0.0006},
    }
    s.update(over)
    return s


@pytest.mark.parametrize(
    "over, code",
    [
        ({}, "CANDIDATE"),
        ({"common": 236}, "CANDIDATE"),  # 236 ≥ 235.2
        ({"common": 235}, "UNDECIDABLE"),
        ({"changed": 25}, "UNDECIDABLE"),
        ({"unconfirmed_share": 0.05}, "CANDIDATE"),
        ({"unconfirmed_share": 0.0501}, "UNDECIDABLE"),
        ({"unconfirmed_share": None}, "UNDECIDABLE"),
        ({"d": -0.0005, "d_ci": {"lo": -0.0005}}, "CANDIDATE"),
        ({"d": -0.00051}, "NOT_OBSERVED"),
        ({"g": 0.0005, "g_ci": {"lo": 0.0005}}, "CANDIDATE"),
        ({"g": 0.00049}, "NOT_OBSERVED"),
        ({"d_ci": {"lo": -0.00051}}, "RETRO"),
        ({"g_ci": {"lo": 0.00049}}, "RETRO"),
        ({"g_ci": {"lo": None}}, "RETRO"),
        # 평균과 하한이 함께 미달 = 평균이 먼저(추가 효용 미관측 · 검토 MUT-R1)
        ({"d": -0.001, "d_ci": {"lo": -0.003}}, "NOT_OBSERVED"),
        ({"g": 0.0004, "g_ci": {"lo": 0.0001}}, "NOT_OBSERVED"),
        # 예정 주가 5의 배수일 때 80% 와 같은 값 = 충족(검토 MUT-R2)
        ({"scheduled": 295, "common": 236}, "CANDIDATE"),
        ({"scheduled": 295, "common": 235}, "UNDECIDABLE"),
    ],
)
def test_one_order_and_boundaries_same_in_independent(over, code):
    s = _sm(**over)
    assert ST.one(s)["code"] == code == VJ.verdict(s)["code"]
    assert ST.one(s) == VJ.verdict(s)
    if code == "NOT_OBSERVED":
        assert all("평균" in w for w in ST.one(s)["why"])


def test_final_candidate_needs_alt_too():
    ok, bad = _sm(), _sm(g_ci={"lo": 0.0})
    j = ST.judge(ok, bad)
    assert j["code"] == "RETRO" and j["base"]["code"] == "CANDIDATE"
    assert j["why"][0] == "대안 결측 미충족(대안 판정: 회고 설명)"
    assert j["why"][1:] == j["alt"]["why"] == ["하락폭 개선 95% 하한 < +0.05%p"]
    assert ST.judge(ok, ok)["code"] == "CANDIDATE"
    assert ST.judge(bad, ok)["code"] == "RETRO"
    assert ST.judge(ok, bad) == VJ.final(ok, bad)


def test_decided_values_are_plan_decision():
    assert P.DECIDED == {
        "tau": "1/100",
        "daily_share": "4/5",
        "loss_max": 0.0005,
        "gain_min": 0.0005,
        "common_share_min": "4/5",
        "changed_min": 26,
        "unconfirmed_max": 0.05,
        "no_trade": "exclude_interval_both",
        "official_span": "confirm",
        "keys": {
            "base": [0.002, False],
            "alt": [0.002, True],
            "cost0": [0.0, False],
            "cost40": [0.004, False],
        },
    }
    P.check_decided()


@pytest.mark.parametrize(
    "name, value",
    [("TAU", Fraction(1, 50)), ("DAILY_SHARE", Fraction(3, 4)), ("GAIN_MIN", 0.001),
     ("LOSS_MAX", 0.001), ("CHANGED_MIN", 20), ("COMMON_SHARE_MIN", Fraction(7, 10)),
     ("UNCONFIRMED_MAX", 0.1)],
)  # fmt: skip
def test_changed_working_value_refused(monkeypatch, name, value):
    monkeypatch.setattr(P, name, value)
    with pytest.raises(P.CheckRequired, match="PLAN 판정"):
        P.check_decided()


def test_turnover_and_cost_approx():
    rows = []
    for tb, tv in ((None, None), (1, 0), (2, 2), (0, 1)):
        rows.append(
            {"status": "OK", "ranges": {"high": {"turn_base": tb, "turn_vol": tv}}}
        )
    t = ST.turnover(rows, "high")
    assert (t["weeks"], t["base"], t["vol"]) == (3, 1.0, 1.0)
    assert t["cost_approx"] == 0.0
    rows.append({"status": "OK", "ranges": {"high": {"turn_base": 0, "turn_vol": 3}}})
    t = ST.turnover(rows, "high")
    assert t["more"] == pytest.approx(0.75)
    assert t["cost_approx"] == pytest.approx(0.75 * 0.002 * 2 / 3)
    assert VJ.turn(rows, "high") == pytest.approx(t)


# ── 교체(POC7-05 정의) · 검산 쪽 일간 규칙 ─────────────────────


def _wk(sig: str, status: str, high: str, base=None, picks=None) -> dict:
    rg = {"status": high}
    if high == "OK":
        rg.update(base=base, vol={"picks": picks, "changed": set(picks) != set(base)})
    small = {"status": "OK", "base": ["S1", "S2", "S3"]}
    small["vol"] = {"picks": ["S1", "S2", "S3"], "changed": False}
    ranges = {"high": rg, "small": small} if status == "OK" else {}
    return {
        "signal": sig,
        "span": "confirm",
        "sub": 0,
        "status": status,
        "ranges": ranges,
    }


def test_turn_counts_consecutive_selection_ok_weeks_only(monkeypatch):
    """앞 주 선정 부족 · 주 상태 OK 아님 = 교체 없음 · 앞 주 가격 미확인이어도 셈(검토 MUT-R5)."""
    weeks = [
        _wk("w1", "OK", "OK", ["A", "B", "C"], ["A", "B", "D"]),
        _wk("w2", "OK", "FEW"),
        _wk("w3", "OK", "OK", ["A", "B", "E"], ["A", "B", "E"]),
        _wk("w4", "OK", "OK", ["A", "F", "E"], ["G", "F", "E"]),
        _wk("w5", "LAG_SHORT", "FEW"),
        _wk("w6", "OK", "OK", ["A", "B", "C"], ["A", "B", "C"]),
    ]
    price = {"w3": "INVALID"}  # w3 가격 미확인이어도 w4 교체는 셈

    def fake(data, w, r, cost, alt, paths=False):
        return {"status": price.get(w["signal"], "OK")}

    monkeypatch.setattr(EV, "pair", fake)
    rows = EV.evaluate(None, weeks, "confirm")
    got = [(x["ranges"].get("high") or {}).get("turn_base") for x in rows]
    assert got == [None, None, None, 1, None, None]
    assert [(x["ranges"].get("high") or {}).get("turn_vol") for x in rows] == [
        None, None, None, 2, None, None
    ]  # fmt: skip
    # 소폭 오른 범위는 w2 도 선정 OK — 범위마다 따로 이어 셈
    assert [x["ranges"]["small"]["turn_base"] for x in rows if x["ranges"]] == [
        None, 0, 0, 0, None
    ]  # fmt: skip
    monkeypatch.setattr(
        VC, "_eval", lambda src, w, r, c, a, paths=False: fake(0, w, r, c, a)
    )
    vrows = VC.rows(None, weeks, "confirm")
    assert [(x["ranges"].get("high") or {}).get("turn_base") for x in vrows] == got
    assert ST.turnover(rows, "high") == VJ.turn(vrows, "high")
    assert ST.turnover(rows, "high")["weeks"] == 1


class FakeSrc:
    """검산 쪽 읽기(`recompute_weeks.Src`)의 칸만 흉내 — chain · seg · raw(거래량)."""

    def __init__(self, closes: dict, vols: dict | None = None) -> None:
        m = len(next(iter(closes.values())))
        self.axis = [f"2024-01-{d + 1:02d}" for d in range(m)]
        self.closes, self.vols = closes, vols or {}
        self.raw = {
            c: {
                d: (None, None, None, v, self.vols.get(c, [1000] * m)[t], "")
                for t, (d, v) in enumerate(zip(self.axis, closes[c]))
                if v is not None
            }
            for c in closes
        }

    def chain(self, code, d):
        v = self.closes[code][self.axis.index(d)]
        return None if v is None else (float(v), 0)

    def seg(self, code, d):
        return None if self.closes[code][self.axis.index(d)] is None else 0


@pytest.mark.parametrize(
    "vy, n, enough, why",
    [
        ({}, 10, True, "LOWER"),
        ({10: 0}, 9, True, "LOWER"),
        ({5: 0}, 8, True, "LOWER"),  # 80% 와 같음 = 충족(검토 MUT-V5)
        ({5: 0, 10: 0}, 7, False, "SHORT"),
        ({5: None}, 8, True, "LOWER"),  # 거래량 없음 = 셀 수 없는 날(검토 MUT-V4)
        ({5: None, 10: None}, 7, False, "SHORT"),
    ],
)
def test_independent_pair_rule_same_as_run(vy, n, enough, why):
    x, y = _walk(11, 0.02, 1), _walk(11, 0.005, 2)
    v = [1000] * 11
    for t, val in vy.items():
        v[t] = val
    run = SE.compare(mk({"X": x, "Y": y}, {"Y": v}), 0, 1, 0, 10)
    src = FakeSrc({"X": x, "Y": y}, {"Y": v})
    got = VC._one_pair(src, "X", "Y", src.axis)
    assert (got["n_common"], got["enough"], got["why"]) == (n, enough, why)
    assert got == run


def test_independent_pair_equal_keeps_and_higher_keeps():
    x = _walk(12, 0.02, 1)
    src = FakeSrc({"X": x, "Z": [2 * v for v in x], "Y": _walk(12, 0.03, 4)})
    assert VC._one_pair(src, "X", "Z", src.axis)["why"] == "EQUAL"  # 검토 MUT-V6
    assert not VC._one_pair(src, "X", "Z", src.axis)["swap"]
    assert VC._one_pair(src, "X", "Y", src.axis)["why"] == "HIGHER"
