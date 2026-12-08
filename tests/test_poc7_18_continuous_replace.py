"""POC7-18 판단 · 체결 · 계좌 · 지표 · 판정 단위 시험 — 합성 행렬만(라이브 DB · 실제 연구 폴더 · 봉인 DB 를 열지 않음).

기록 흐름 · 잠금 가드 · 독립 검산 · AC1 대조 = test_poc7_18_continuous_replace_flow.py
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from app.candidate_compare import population as PO
from app.continuous_replace import crosscheck as CC
from app.continuous_replace import protocol as P
from app.continuous_replace import study as ST
from app.continuous_replace import summary as SM
from app.entry_timing import data as DA
from tests import _krx_fixture as KF

A, X, Y = "069500", "111110", "222220"


def iso(d: str) -> str:
    return f"{d[:4]}-{d[4:6]}-{d[6:]}"


AX = [iso(d) for d in KF.trading_dates(70)]  # 2014-01-02 ~
N = len(AX)
T = {d: t for t, d in enumerate(AX)}


def make(series, opens=None, zero_vol=(), seg=None) -> PO.Data:
    """합성 행렬 — series[code] = 날짜별 연결 종가(None = 행 없음) · 합성 시가 = 종가(opens 로 바꿈)."""
    codes = sorted(series)
    shape = (len(codes), N)
    arr = {k: np.full(shape, np.nan) for k in ("I", "O", "C")}
    sg = np.full(shape, -1, dtype=np.int32)
    has = np.zeros(shape, dtype=bool)
    ex = np.zeros(shape, dtype=bool)
    nm = np.full(shape, "", dtype=object)
    vol = np.full(shape, np.nan)
    for j, c in enumerate(codes):
        for t, v in enumerate(series[c]):
            if v is None:
                continue
            has[j, t] = True
            sg[j, t] = (seg or {}).get((c, t), 0)
            arr["I"][j, t] = arr["C"][j, t] = v
            arr["O"][j, t] = (opens or {}).get((c, t), v)
            z = (c, AX[t]) in zero_vol
            vol[j, t] = 0.0 if z else 1000.0
            ex[j, t] = not z
            nm[j, t] = f"TEST {c}"
    panel = DA.Panel(
        axis=AX,
        codes=codes,
        seg=sg,
        has_row=has,
        exec_ok=ex,
        name=nm,
        index_name=np.full(shape, "", dtype=object),
        **arr,
    )
    return PO.Data(panel=panel, vol=vol)


CFG = P.Config(
    span=("2014-02-14", "2014-03-28"),
    subs=(
        ("2014-02-14", "2014-02-28"),
        ("2014-03-01", "2014-03-14"),
        ("2014-03-15", "2014-03-28"),
    ),
    cases=(
        ("first_switch", "2014-02-14", "첫 교체 주"),
        ("same_held", "2014-02-21", "거래 0 주"),
        ("missing", "2014-01-03", "없는 주"),
    ),
    expected=None,
    decided=None,
)


def base(**kw):
    """A 늘 100 · X 매일 +1 · Y 40번째 날까지 100 뒤 매일 +6(뒤에 후보가 Y 로 바뀜)."""
    s = {
        A: [100.0] * N,
        X: [100.0 + t for t in range(N)],
        Y: [100.0 + 6 * max(0, t - 40) for t in range(N)],
    }
    s.update(kw.pop("series", {}))
    return make(s, **kw)


# ── 주 목록 · 판단 ──────────────────────────────────────────────────────────


def test_week_list_dates_candidate_and_rank():
    d = base()
    ws = ST.week_list(d, CFG)
    assert [w["signal"] for w in ws] == [
        "2014-02-14", "2014-02-21", "2014-02-28", "2014-03-07",
        "2014-03-14", "2014-03-21", "2014-03-28",
    ]  # fmt: skip
    w = ws[0]
    assert w["window"] == ["2014-01-15", "2014-02-14"]  # 30일 전 이후 첫 거래일
    assert w["recent_from"] == "2014-02-07" and w["start"] == "2014-02-17"
    assert w["end"] == "2014-02-21" and w["sub"] == 0
    i, s = T["2014-02-14"], T["2014-01-15"]
    assert w["cand"] == X and w["cand_ret_1m"] == (100.0 + i) / (100.0 + s) - 1.0
    assert (
        w["a_rank"] == 2 and w["n_pop"] == 3
    )  # Y 는 아직 100 → A 와 동률 · 코드 순(069500 먼저)
    assert ws[-1]["cand"] == Y and ws[-1]["sub"] == 2


def test_decide_each_reason_and_tie_holds():
    d = base()
    p, ci = d.panel, d.panel.ci
    i, s = T["2014-02-14"], T["2014-01-15"]
    r = (100.0 + i) / (100.0 + s) - 1.0
    assert ST.decide(p, ci, i, s, A, "hold", X, r)["why"] == "HOLD_PATH"
    assert ST.decide(p, ci, i, s, A, "monthly", None, None)["why"] == "NO_CAND"
    assert ST.decide(p, ci, i, s, X, "monthly", X, r)["why"] == "SAME_HELD"
    out = ST.decide(p, ci, i, s, A, "recent", X, r)
    assert out["why"] == "WANT" and out["d_1m"] == r and out["d_5d"] > 0
    assert set(out) == set(ST.DEC_KEYS)
    # 1개월 차이 정확히 0 → 유지
    tie = base(series={Y: [100.0 + t for t in range(N)]})
    out = ST.decide(tie.panel, tie.panel.ci, i, s, Y, "monthly", X, r)
    assert out["why"] == "M_NOT_ADV" and out["d_1m"] == 0.0
    # 현재 보유 1개월 시작일 행 없음
    hole = [100.0] * N
    hole[s] = None
    h = base(series={A: hole})
    out = ST.decide(h.panel, h.panel.ci, i, s, A, "monthly", X, r)
    assert (out["why"], out["detail"]) == ("H_1M_MISSING", "가격 행 없음")
    # 현재 보유 · 후보 5거래일 전 행 없음
    a5 = [100.0] * N
    a5[i - 5] = None
    h5 = base(series={A: a5})
    out = ST.decide(h5.panel, h5.panel.ci, i, s, A, "recent", X, r)
    assert (out["why"], out["detail"]) == ("H_5D_MISSING", "가격 행 없음")
    assert ST.decide(h5.panel, h5.panel.ci, i, s, A, "monthly", X, r)["why"] == "WANT"
    x5 = [100.0 + t for t in range(N)]
    x5[i - 5] = None
    c5 = base(series={X: x5})
    out = ST.decide(c5.panel, c5.panel.ci, i, s, A, "recent", X, r)
    assert out["why"] == "C_5D_MISSING"
    # 5거래일 차이 정확히 0 → 최근 우위 아님(월간은 교체하려 함)
    xf = [100.0 + min(t, i - 5) for t in range(N)]
    rf = xf[i] / xf[s] - 1.0
    f = base(series={X: xf})
    out = ST.decide(f.panel, f.panel.ci, i, s, A, "recent", X, rf)
    assert out["why"] == "R_NOT_ADV" and out["d_5d"] == 0.0
    assert ST.decide(f.panel, f.panel.ci, i, s, A, "monthly", X, rf)["why"] == "WANT"


def test_execute_blocked_sides_and_sell_segment():
    e1 = T["2014-02-17"]
    for zv, want in (
        ({(A, "2014-02-17")}, "매도 시가 체결 불가"),
        ({(X, "2014-02-17")}, "편입 시가 체결 불가"),
        ({(A, "2014-02-17"), (X, "2014-02-17")}, "매도 · 편입 시가 체결 불가"),
    ):
        d = base(zero_vol=zv)
        assert ST.execute(d.panel, d.panel.ci, e1, A, 0, X) == ("BLOCKED", want)
    d = base(seg={(A, t): 1 for t in range(e1, N)})
    assert ST.execute(d.panel, d.panel.ci, e1, A, 0, X)[0] == "SELL_SEG_BREAK"
    assert ST.execute(base().panel, base().panel.ci, e1, A, 0, X) == ("SWITCH", None)


# ── 매일 보유 · 계좌 ────────────────────────────────────────────────────────


def test_walk_switch_same_held_and_two_costs():
    e1 = T["2014-02-17"]
    d = base(opens={(A, e1): 99.0, (X, e1): 140.0})
    ws = ST.week_list(d, CFG)
    wk = ST.walk(d, ws)
    assert [x["why"] for x in wk["hold"]["weeks"]] == ["HOLD_PATH"] * 7
    m = [x["why"] for x in wk["monthly"]["weeks"]]
    assert (
        m[:2] == ["SWITCH", "SAME_HELD"] and m.count("SWITCH") == 2
    )  # 뒤에 Y 로 한 번 더
    first = wk["recent"]["weeks"][0]
    assert first["held"] == A and first["after"] == X and first["detail"] is None
    days = wk["recent"]["days"]
    assert days[0][:4] == ["2014-02-17", X, 0, "OK"] and days[0][4] == 100.0 + e1
    assert len(days) == T["2014-04-04"] - e1 + 1
    c = 0.002
    ac = ST.account(d, ws, wk["recent"], c)
    tr = ac["trades"][0]
    q0 = 100.0 / 99.0
    assert tr["q_sell"] == q0 and tr["value_open"] == q0 * 99.0
    v = tr["value_open"]
    assert tr["sell_cost"] == v * c and tr["buy_amount"] == v * P.k_of(c)
    assert (
        tr["buy_cost"] == tr["buy_amount"] * c
        and tr["q_buy"] == tr["buy_amount"] / 140.0
    )
    assert v == pytest.approx(
        tr["sell_cost"] + tr["buy_amount"] + tr["buy_cost"], rel=1e-14
    )
    # 같은 보유 주 = 수량 승계 · 거래 없음
    n0 = T["2014-02-21"] - e1 + 1
    assert ac["q"][n0] == ac["q"][n0 - 1] == tr["q_buy"]
    assert not any(t["signal"] == "2014-02-21" for t in ac["trades"])
    assert ac["value"][0] == tr["q_buy"] * (100.0 + e1)
    hold = ST.account(d, ws, wk["hold"], c)
    assert hold["trades"] == [] and hold["value"][0] == q0 * 100.0


def test_blocked_week_holds_both_then_switches_next_week():
    d = base(zero_vol={(X, "2014-02-17")})
    ws = ST.week_list(d, CFG)
    wk = ST.walk(d, ws)
    for path in ("monthly", "recent"):
        a, b = wk[path]["weeks"][:2]
        assert (a["why"], a["after"]) == ("BLOCKED", A)
        assert a["detail"] == "편입 시가 체결 불가"
        assert (b["why"], b["held"], b["after"]) == ("SWITCH", A, X)
    cnt = ST.counts(ws, wk, CFG)
    assert (
        cnt["paths"]["monthly"]["blocked"] == 1 and cnt["paths"]["recent"]["gaps"] == 0
    )
    ac = ST.account(d, ws, wk["recent"], 0.002)
    assert ac["trades"][0]["date"] == "2014-02-24"


def test_daily_gap_makes_undecidable():
    x = [100.0 + t for t in range(N)]
    x[T["2014-02-20"]] = None  # 교체 뒤 주 중간 행 없음(창 · 5거래일 날짜 아님)
    d = base(series={X: x})
    ws = ST.week_list(d, CFG)
    wk = ST.walk(d, ws)
    cnt = ST.counts(ws, wk, CFG)
    assert cnt["paths"]["recent"]["gaps"] == 1
    assert cnt["paths"]["recent"]["gap_days"] == [["2014-02-20", X, 0, "NO_ROW"]]
    got = SM.compute(d, ws, wk, cnt, CFG)
    assert got["summary"] is None and got["cases"] is None
    j = got["judgment"]
    assert j["verdict"] == "UNDECIDABLE"
    assert j["failed"] == [
        "연속 평가 불가(평가 불가 날 2)",
        "최근 우위 경로 실제 모의 교체 2 < 26",
    ]


def test_sell_segment_break_keeps_holding_and_breaks_evaluation():
    ws0 = ST.week_list(base(), CFG)
    n = next(k for k, w in enumerate(ws0) if w["cand"] == Y)
    e1 = T[ws0[n]["start"]]
    d = base(seg={(X, t): 1 for t in range(e1, N)})
    ws = ST.week_list(d, CFG)
    assert (
        ws[: n + 1] == ws0[: n + 1]
    )  # 그 주 신호일까지는 같은 구간 → 후보 · 창 그대로
    assert (
        ws[n + 1]["n_pop"] == ws0[n + 1]["n_pop"] - 1
    )  # 다음 주부터 X 는 창 안 구간이 바뀌어 P 밖
    wk = ST.walk(d, ws)
    for path in ("monthly", "recent"):
        r = wk[path]["weeks"][n]
        assert (r["why"], r["held"], r["after"]) == ("SELL_SEG_BREAK", X, X)
    cnt = ST.counts(ws, wk, CFG)
    assert cnt["paths"]["monthly"]["sell_seg_break"] >= 1
    assert cnt["paths"]["monthly"]["gap_days"][0] == [ws[n]["start"], X, 0, "SEG_BREAK"]
    assert SM.compute(d, ws, wk, cnt, CFG)["judgment"]["verdict"] == "UNDECIDABLE"


def test_future_values_cut_or_changed_keep_same_decision():
    d = base()
    ws = ST.week_list(d, CFG)
    wk = ST.walk(d, ws)
    p = d.panel
    for k, w in enumerate(ws):
        i, s = T[w["signal"]], T[w["window"][0]]
        q = CC.cut(p, i)
        assert PO.population(q, i, s, [i]) == PO.population(p, i, s, [i])
        z = make(
            {
                c: [
                    float(p.I[j, t]) if t <= i else float(p.I[j, t]) * 1.7 + 3
                    for t in range(N)
                ]
                for c, j in p.ci.items()
            },
            zero_vol={(c, AX[t]) for c in p.ci for t in range(i + 1, N)},
            seg={(c, t): 9 for c in p.ci for t in range(i + 1, N)},
        )
        for path in ("monthly", "recent"):
            held = wk[path]["weeks"][k]["held"]
            want = ST.decide(p, p.ci, i, s, held, path, w["cand"], w["cand_ret_1m"])
            for panel in (q, z.panel):
                got = ST.decide(
                    panel, panel.ci, i, s, held, path, w["cand"], w["cand_ret_1m"]
                )
                assert got == want


# ── 지표 · 비용 대조 · 하위 구간 · 판정 ─────────────────────────────────────


def _days(vals):
    return [[AX[10 + t], X, 0, "OK", v] for t, v in enumerate(vals)]


def test_path_stats_drawdown_includes_start_value():
    days = _days([95.0, 90.0, 99.0, 101.0])
    acct = {"value": [95.0, 90.0, 99.0, 101.0], "trades": []}
    yrs = 0.5
    s = SM.path_stats(acct, days, 2, yrs)
    assert s["mdd"] == pytest.approx(0.10) and s["peak"] == f"{AX[10]} 시가 전"
    assert s["trough"] == AX[11] and s["recovery"] == AX[13]
    assert s["peak_value"] == 100.0 and s["trough_value"] == 90.0
    assert s["cagr"] == 1.01 ** (1 / yrs) - 1.0 and s["cum"] == pytest.approx(0.01)
    assert s["switches"] == 0 and s["cost"] == 0


def test_k_check_matches_k_power_of_switch_count():
    c = 0.004
    k = P.k_of(c)
    days = _days([100.0, 101.0, 102.0, 103.0])
    zero = {"value": [100.0, 101.0, 102.0, 103.0]}
    acct = {
        "value": [100.0 * k, 101.0 * k, 102.0 * k * k, 103.0 * k * k],
        "trades": [{"date": AX[10]}, {"date": AX[12]}],
    }
    out = SM.k_check(acct, zero, days, c, 2.0)
    assert out["ok"] and out["switches"] == 2 and out["max_rel"] < 1e-12
    assert out["breakeven"] == pytest.approx(
        (1 / k**2) ** 0.5
    )  # 판정서 §3 의 연 성장 배수 비
    assert out["factor"] == pytest.approx(k * k) and out["k_pow"] == k**2
    acct["value"][1] *= 1.001  # 날마다 대조 — 하루라도 어긋나면 잡음
    assert not SM.k_check(acct, zero, days, c, 2.0)["ok"]


def test_summary_subs_chain_and_full_costs():
    e1 = T["2014-02-17"]
    d = base(opens={(A, e1): 99.0})
    ws = ST.week_list(d, CFG)
    wk = ST.walk(d, ws)
    cnt = ST.counts(ws, wk, CFG)
    got = SM.compute(d, ws, wk, cnt, CFG)
    s = got["summary"]
    for name, c in P.COSTS:
        subs = s[name]["subs"]
        assert [x["weeks"] for x in subs] == [3, 2, 2]
        assert subs[0]["start"] == "2014-02-17 시가 전"
        for a, b in zip(subs, subs[1:]):
            assert b["start"] == a["end"]
            for path in P.PATHS:
                assert b["paths"][path]["start_value"] == a["paths"][path]["end_value"]
        assert sum(x["years"] for x in subs) == pytest.approx(s["years"])
        assert subs[0]["paths"]["hold"]["start_value"] == 100.0
        kc = s[name]["k_check"]["recent"]
        assert kc["ok"] and kc["factor"] == pytest.approx(P.k_of(c) ** kc["switches"])
        dec = s[name]["decompose"]["recent"]
        assert dec["price"] + dec["cost"] == pytest.approx(
            s[name]["diff"]["recent_hold"]
        )
        ci = s[name]["ci"]["recent_hold"]
        assert ci["n_slots"] == 7 and ci["n_valid"] == 7
    wr = s["weekly"]["recent"]["c20"]
    v = got["accounts"]["recent"]["c20"]["value"]
    assert wr[0] == v[T["2014-02-21"] - e1] / 100.0 - 1.0
    assert s["c0"]["paths"]["hold"]["mdd"] == pytest.approx(0.0)
    cs = got["cases"]
    assert cs["missing"] == {"signal": "2014-01-03", "label": "없는 주", "found": False}
    one = cs["first_switch"]["paths"]["recent"]["costs"]["c20"]
    assert one["v_prev"] == 100.0 and one["trade"]["buy"] == X
    assert cs["same_held"]["paths"]["recent"]["costs"]["c20"]["trade"] is None
    assert math.isclose(
        cs["same_held"]["paths"]["recent"]["costs"]["c20"]["v_prev"], one["v_end"]
    )


def _summ(d=0.03, lo=0.001, mh=0.30, mr=None, subs=(0.1, 0.1, -0.1), d40=0.01):
    mr = mh + 0.05 if mr is None else mr
    return {
        "c20": {
            "diff": {"recent_hold": d},
            "ci": {"recent_hold": {"lo": lo}},
            "paths": {"recent": {"mdd": mr}, "hold": {"mdd": mh}},
            "subs": [{"recent_hold": x} for x in subs],
        },
        "c40": {"diff": {"recent_hold": d40}},
    }


def _cnt(gaps=0, n=179):
    return {
        "paths": {
            p: {"gaps": gaps if p == "recent" else 0, "switches": n} for p in P.PATHS
        }
    }


def test_judge_order_and_boundaries():
    lab = dict(P.CRITERIA)
    j = SM.judge(_summ(), _cnt(gaps=3))
    assert j["verdict"] == "UNDECIDABLE" and j["conditions"] is None
    j = SM.judge(_summ(), _cnt(n=25))
    assert j["failed"] == ["최근 우위 경로 실제 모의 교체 25 < 26"]
    assert SM.judge(_summ(), _cnt(n=26))["verdict"] == "CANDIDATE"
    j = SM.judge(_summ(d=0.0), _cnt())
    assert j["verdict"] == "NOT_OBSERVED" and j["failed"] == ["20bp 연복리 차이 ≤ 0"]
    j = SM.judge(_summ(mr=0.30 + 0.10 + 1e-9), _cnt())
    assert j["verdict"] == "NOT_OBSERVED" and j["failed"] == [lab["r3"]]
    j = SM.judge(_summ(d=-0.01, mr=0.5), _cnt())
    assert j["failed"] == ["20bp 연복리 차이 ≤ 0", lab["r3"]]
    # 경계 = 같은 값 충족
    j = SM.judge(_summ(d=P.CAGR_MIN, mr=0.30 + P.MDD_ALLOW), _cnt())
    assert j["verdict"] == "CANDIDATE" and all(j["conditions"].values())
    j = SM.judge(
        _summ(d=P.CAGR_MIN - 1e-12, lo=0.0, subs=(0.1, -0.1, 0.0), d40=0.0), _cnt()
    )
    assert j["verdict"] == "RETRO"
    assert j["failed"] == [lab["r1"], lab["r2"], lab["r4"], lab["r5"]]
    assert SM.judge(_summ(lo=None), _cnt())["failed"] == [lab["r2"]]


def test_counts_diverge_spans_and_candidate_changes():
    ws = [{"signal": f"w{k}", "cand": c, "sub": 0} for k, c in enumerate("XXYYXZ")]
    assert ST._spans([1, 2, 5], ws) == [["w1", "w2", 2], ["w5", "w5", 1]]
    d = base()
    real = ST.week_list(d, CFG)
    cnt = ST.counts(real, ST.walk(d, real), CFG)
    assert cnt["cand_same_prev"] + cnt["cand_changes"] == cnt["weeks"] - 1
    assert cnt["calendar_days"] == 46  # 2014-02-17 → 2014-04-04
    assert (
        P.decided_view(cnt)["monthly_switches"] == cnt["paths"]["monthly"]["switches"]
    )
    for path in P.PATHS:  # PLAN §4-1 하위 구간 표 = 분모 기록(검산 대조 대상)
        per = cnt["paths"][path]["why_by_sub"]
        assert [sum(x.values()) for x in per] == [x[0] for x in cnt["subs"]]
        assert [x.get("SWITCH", 0) for x in per] == cnt["paths"][path][
            "switches_by_sub"
        ]
