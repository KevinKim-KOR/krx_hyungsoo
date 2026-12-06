"""POC7-15 선정 · 평가 · 판정 단위 시험 — 합성 행렬만(라이브 DB · 실제 연구 폴더 · 봉인 DB 를 열지 않음).

기록 흐름 · 잠금 가드 · 독립 검산 · AC1 대조 = test_poc7_15_replace_confirm_flow.py
"""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from app.candidate_compare import population as PO
from app.entry_timing import data as DA
from app.replace_confirm import protocol as P
from app.replace_confirm import study as ST
from app.replace_confirm import verify as VF
from tests import _krx_fixture as KF


def iso(d: str) -> str:
    return f"{d[:4]}-{d[4:6]}-{d[6:]}"


def axis_of(n: int, drop: tuple = ()) -> list[str]:
    return [iso(d) for d in KF.trading_dates(n) if iso(d) not in drop]


def make(axis, series, names=None, zero_vol=(), seg=None) -> PO.Data:
    """합성 행렬 — series[code] = 날짜별 종가(None = 행 없음) · 시가 = 종가 · 모두 체결 가능(거래량 0 지정 제외)."""
    codes = sorted(series)
    shape = (len(codes), len(axis))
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
            for k in ("I", "O", "C"):
                arr[k][j, t] = v
            z = (c, axis[t]) in zero_vol
            vol[j, t] = 0.0 if z else 1000.0
            ex[j, t] = not z
            nm[j, t] = (names or {}).get(c, f"TEST {c}")
    panel = DA.Panel(
        axis=axis,
        codes=codes,
        seg=sg,
        has_row=has,
        exec_ok=ex,
        name=nm,
        index_name=np.full(shape, "", dtype=object),
        **arr,
    )
    return PO.Data(panel=panel, vol=vol)


def cfg_for(axis, **kw) -> P.Config:
    mid = axis[len(axis) // 2]
    spans = kw.pop(
        "spans",
        {P.OFFICIAL: (mid, axis[-1]), P.REFERENCE: (axis[0], axis[len(axis) // 2 - 1])},
    )
    subs = kw.pop(
        "subs", ((mid, axis[-12]), (axis[-11], axis[-6]), (axis[-5], axis[-1]))
    )
    return P.Config(spans=spans, subs=subs, **kw)


def flat(n, v=100.0):
    return [v] * n


# ── 선정(판정 §1 Q1 · Q2) ───────────────────────────────────────────────────


def test_b_skips_a_and_excluded_and_recent_rule():
    ax = axis_of(40)
    n = len(ax)
    i = 29  # 신호 후보 위치(금요일 아님이어도 select 는 위치만 씀)
    a = flat(n)
    a[i - 4 : i + 1] = [101.0] * 5  # noqa: E203 — A 최근 5거래일 +1%
    x = [100.0 + t for t in range(n)]
    x[i - 5 : i + 1] = [x[i - 5]] * 6  # noqa: E203 — B 최근 5거래일 0%
    lev = [100.0 + 5 * t for t in range(n)]  # 가장 크게 올랐지만 이름 제외
    d = make(
        ax, {"069500": a, "111110": x, "222220": lev}, names={"222220": "TEST 레버리지"}
    )
    s = DA.window_start(ax, i, P.LOOKBACK_1M)
    out = ST.select(d.panel, d.panel.ci, i, s)
    assert out["status"] == "SELECTED" and out["b"] == "111110" and out["b_rank"] == 1
    assert out["m_swap"] is True and out["r_swap"] is False  # 갈린 주
    assert out["d_5d"] == pytest.approx(-0.01)
    x2 = list(x)
    x2[i] = x2[i - 5] * 1.02  # B 최근 +2% → 최근 우위
    d2 = make(ax, {"069500": a, "111110": x2})
    out2 = ST.select(d2.panel, d2.panel.ci, i, s)
    assert out2["r_swap"] is True and out2["m_swap"] is True


def test_a_first_means_b_second_and_no_swap():
    ax = axis_of(40)
    n = len(ax)
    a = [100.0 + 2 * t for t in range(n)]
    x = [100.0 + t for t in range(n)]
    d = make(ax, {"069500": a, "111110": x})
    s = DA.window_start(ax, 29, P.LOOKBACK_1M)
    out = ST.select(d.panel, d.panel.ci, 29, s)
    assert (
        out["a_rank"] == 1
        and out["b"] == "111110"
        and out["m_swap"] is False
        and out["r_swap"] is False
    )
    assert out["status"] == "SELECTED"


def test_no_b_a_missing_recent_missing():
    ax = axis_of(40)
    n = len(ax)
    i = 29
    s = DA.window_start(ax, i, P.LOOKBACK_1M)
    only = make(
        ax, {"069500": flat(n), "222220": flat(n, 90.0)}, names={"222220": "합성 TEST"}
    )
    assert ST.select(only.panel, only.panel.ci, i, s)["status"] == "NO_B"
    seg = {("069500", t): 1 for t in range(i - 2, n)}  # A 구간이 창 안에서 바뀜 → P 밖
    am = make(ax, {"069500": flat(n), "111110": [100.0 + t for t in range(n)]}, seg=seg)
    assert ST.select(am.panel, am.panel.ci, i, s)["status"] == "A_MISSING"
    x = [100.0 + t for t in range(n)]
    x[i - 5] = None  # B 5거래일 전 행 없음(거래 정지)
    rm = make(ax, {"069500": flat(n), "111110": x})
    out = ST.select(rm.panel, rm.panel.ci, i, s)
    assert (
        out["status"] == "RECENT_MISSING"
        and out["why"] == "B 가격 행 없음"
        and out["m_swap"] is False
    )


def test_week_records_timing_holiday_and_holds():
    ax = axis_of(60, drop=("2014-02-17",))  # 월요일 휴장 → 그 주 보유 4일
    n = len(ax)
    x = [100.0 + t for t in range(n)]
    zero = {("111110", "2014-02-24")}  # 그 주 시작일 B 거래량 0 → 보류
    d = make(ax, {"069500": flat(n), "111110": x}, zero_vol=zero)
    cfg = cfg_for(
        ax,
        spans={
            P.OFFICIAL: ("2014-02-08", ax[-1]),
            P.REFERENCE: ("2014-01-01", "2014-02-07"),
        },
    )
    ws = ST.week_records(d, cfg)
    by = {w["signal"]: w for w in ws}
    w = by["2014-02-14"]
    assert (w["start"], w["end"], w["hold_days"]) == ("2014-02-18", "2014-02-21", 4)
    h = by["2014-02-21"]
    assert (
        h["avail"] == {"069500": "OK", "111110": "NO_TRADE_START"}
        and h["common"] is False
    )
    assert (
        by["2014-02-07"]["status"] == "BOUNDARY"
    )  # 참고 구간 평가(2/14)가 구간 끝을 넘음
    assert by["2014-01-03"]["status"] == "NO_WINDOW"
    cnt = ST.counts(ws, cfg)[P.OFFICIAL]
    assert cnt["holds"] == {"111110:NO_TRADE_START": 1}
    assert cnt["common"] == cnt["scheduled"] - 1
    assert ws[-1]["status"] == "IMMATURE"  # 마지막 신호 = 평가 주 없음


# ── 평가 · 분해 · 판정(판정 §2 · §3) ────────────────────────────────────────


def test_paths_costs_and_decomposition():
    out = ST.paths(1.02, 0.99, True, False, True)
    assert out["c0"]["D"] == pytest.approx(0.03) and out["c0"]["cost"] == 0.0
    for name, c in P.COSTS:
        k = (1 - c) / (1 + c)
        r = out[name]
        assert r["keep"] == pytest.approx(0.02) and r["monthly"] == pytest.approx(
            k * 0.99 - 1
        )
        assert r["recent"] == r["keep"] and r["G"] == 0.0
        assert r["price"] + r["cost"] == pytest.approx(r["D"], abs=1e-15)
        assert r["cost"] == pytest.approx((1 - k) * 0.99)
    same = ST.paths(1.0, 1.05, True, True, False)
    assert all(same[n]["D"] == 0.0 and "price" not in same[n] for n, _ in P.COSTS)
    assert same["c20"]["G"] == pytest.approx(0.998 / 1.002 * 1.05 - 1.0)


def _s(d20, lo=0.001, g20=0.0, subs=(1, 1, -1), d40=0.001, g40=0.0, d0=0.0001):
    sub = [{"D": v * 0.001} for v in subs]
    return {
        "c20": {"D": d20, "G": g20, "D_ci": {"lo": lo}, "subs": sub},
        "c40": {"D": d40, "G": g40},
        "c0": {"D": d0},
    }


@pytest.mark.parametrize(
    "s,cnt,want,failed",
    [
        (_s(0.001), {"scheduled": 294, "common": 235, "change": 56}, "UNDECIDABLE", []),
        (_s(0.001), {"scheduled": 294, "common": 236, "change": 25}, "UNDECIDABLE", []),
        (_s(0.0), {"scheduled": 294, "common": 236, "change": 26}, "NOT_OBSERVED", []),
        (_s(0.0005), {"scheduled": 294, "common": 294, "change": 56}, "CANDIDATE", []),
        (
            _s(0.001, d0=0.0),
            {"scheduled": 294, "common": 294, "change": 56},
            "RETRO",
            ["d0"],
        ),
        (
            _s(0.0004, lo=0.0, g20=-1e-9, subs=(1, -1, -1), d40=0.0, g40=-1.0, d0=-1.0),
            {"scheduled": 10, "common": 8, "change": 26},
            "RETRO",
            ["d20_gain", "d20_lo", "g20", "subs", "d40", "g40", "d0"],
        ),
    ],
)
def test_judge_order(s, cnt, want, failed):
    j = ST.judge(s, cnt)
    assert j["verdict"] == want and j["label"] == P.VERDICTS[want]
    labels = dict(P.CRITERIA)
    assert j["failed"] == [labels[k] for k in failed]
    assert VF.judgment(s, cnt) == j  # 검산 쪽 판정도 같은 순서


def test_summarize_calendar_slots_and_change_split():
    ax = axis_of(70)
    n = len(ax)
    a = [100.0 * (1.001**t) for t in range(n)]
    x = [100.0 * (1.004**t) * (1.03 if t % 7 == 0 else 1.0) for t in range(n)]
    zero = {("111110", "2014-03-03")}
    d = make(ax, {"069500": a, "111110": x}, zero_vol=zero)
    cfg = cfg_for(
        ax,
        spans={
            P.OFFICIAL: ("2014-02-01", ax[-1]),
            P.REFERENCE: ("2014-01-01", "2014-01-20"),
        },
        subs=(
            ("2014-02-01", "2014-02-28"),
            ("2014-03-01", "2014-03-21"),
            ("2014-03-22", ax[-1]),
        ),
    )
    ws = ST.week_records(d, cfg)
    rows = ST.evaluate(d, ws)
    s = ST.summarize(ws, rows, P.OFFICIAL, "c20", cfg)
    sched = [w for w in ws if w["span"] == P.OFFICIAL and w["status"] in ST.SCHEDULED]
    assert (
        s["D_ci"]["n_slots"] == len(sched)
        and s["D_ci"]["n_valid"] == s["common"] == len(sched) - 1
    )
    ch = s["change"]
    assert ch["avoided"]["n"] + ch["missed"]["n"] + ch["zero"] == ch["n"]
    assert ch["price_per_week"] + ch["cost_per_week"] == pytest.approx(
        s["D"], abs=1e-15
    )
    assert sum(x["n"] for x in s["subs"]) == s["common"]


# ── 고정값 · 사유별 분기 · 정확한 동률(사전 검토 보강) ───────────────────────


def test_fixed_values_match_plan_and_decision():
    assert (P.A, P.TOP_N, P.RECENT_DAYS, P.LOOKBACK_1M) == ("069500", 30, 5, 30)
    assert P.COSTS == (("c0", 0.0), ("c20", 0.002), ("c40", 0.004)) and P.BASE == "c20"
    assert P.SPANS == {
        P.OFFICIAL: ("2021-01-01", "2026-08-21"),
        P.REFERENCE: ("2014-01-01", "2020-12-31"),
    }
    assert P.SUBS == (
        ("2021-01-01", "2022-12-31"),
        ("2023-01-01", "2024-12-31"),
        ("2025-01-01", "2026-08-21"),
    )
    assert (P.VALID_NUM, P.VALID_DEN, P.CHANGE_MIN, P.SUB_WINS_MIN) == (4, 5, 26, 2)
    assert P.GAIN_MIN == 0.0005
    assert [k for k, _ in P.CRITERIA] == [
        "d20_gain",
        "d20_lo",
        "g20",
        "subs",
        "d40",
        "g40",
        "d0",
    ]
    assert P.DECIDED == {
        P.OFFICIAL: {
            "scheduled": 294,
            "common": 294,
            "change": 56,
            "change_by_sub": [17, 21, 18],
        }
    }
    assert P.EXPECTED is None or all(
        P.EXPECTED[P.OFFICIAL][k] == v for k, v in P.DECIDED[P.OFFICIAL].items()
    )
    assert (VF.A_CODE, VF.TOP, VF.RECENT, VF.LOOKBACK, VF.COSTS) == (
        P.A,
        P.TOP_N,
        P.RECENT_DAYS,
        P.LOOKBACK_1M,
        P.COSTS,
    )
    assert P.Config().decided == P.DECIDED and P.Config().expected == P.EXPECTED


def test_slot_reason_each_branch():
    ax = axis_of(10)
    n = len(ax)
    b = [None if t == 2 else 100.0 for t in range(n)]
    d = make(
        ax,
        {"069500": flat(n), "111110": b},
        zero_vol={("069500", ax[3])},
        seg={("069500", 6): 1},
    )
    p = d.panel
    j, k = p.ci["069500"], p.ci["111110"]
    p.exec_ok[j, 4] = False  # 거래량 있음 · 체결 조건(시가 · 고저 · 연결 관계) 불충족
    p.I[j, 8] = np.nan
    assert ST.slot(d, k, 2, 5) == "NO_ROW_START"
    assert ST.slot(d, j, 3, 5) == "NO_TRADE_START"
    assert ST.slot(d, j, 4, 5) == "NOT_EXEC_START"
    assert ST.slot(d, k, 1, 2) == "NO_ROW_END"
    assert ST.slot(d, j, 5, 6) == "SEG_BREAK"
    assert ST.slot(d, j, 7, 8) == "NO_VALUE_END"
    assert ST.slot(d, j, 0, 1) == "OK"


def test_exact_ties_do_not_swap_and_a_recent_missing():
    ax = axis_of(40)
    n = len(ax)
    i = 29
    s = DA.window_start(ax, i, P.LOOKBACK_1M)
    a = [100.0 + t for t in range(n)]
    twin = make(ax, {"069500": a, "111110": list(a)})
    out = ST.select(twin.panel, twin.panel.ci, i, s)
    assert out["d_1m"] == 0.0 and out["m_swap"] is False and out["r_swap"] is False
    assert out["a_rank"] == 1 and out["b_rank"] == 2  # 동률 → 종목코드 순
    x = [100.0 + 2 * t if t <= i - 5 else 100.0 + 2 * (i - 5) for t in range(n)]
    d = make(ax, {"069500": flat(n), "111110": x}, names={"111110": "TEST 2X 아님"})
    out = ST.select(d.panel, d.panel.ci, i, s)
    assert out["status"] == "NO_B"  # 이름에 2X → 제외 → A 만 남음
    d = make(ax, {"069500": flat(n), "111110": x})
    out = ST.select(d.panel, d.panel.ci, i, s)
    assert out["d_1m"] > 0 and out["d_5d"] == 0.0
    assert out["m_swap"] is True and out["r_swap"] is False
    am = flat(n)
    am[i - 5] = None  # A 5거래일 전 행 없음
    d = make(ax, {"069500": am, "111110": x})
    out = ST.select(d.panel, d.panel.ci, i, s)
    assert out["status"] == "RECENT_MISSING" and out["why"] == "A 가격 행 없음"
    assert out["m_swap"] is False and out["r_swap"] is False and out["d_1m"] > 0


def test_judge_sub_zero_is_not_a_win():
    cnt = {"scheduled": 294, "common": 294, "change": 56}
    j = ST.judge(_s(0.001, subs=(1, 0, -1)), cnt)
    assert j["verdict"] == "RETRO" and j["failed"] == [dict(P.CRITERIA)["subs"]]
    assert VF.judgment(_s(0.001, subs=(1, 0, -1)), cnt) == j


def test_summarize_zero_d_change_week_and_matches_verify():
    sig = ["2014-02-07", "2014-02-14", "2014-02-21", "2014-02-28", "2014-03-07"]
    weeks = [
        {"signal": d, "span": P.OFFICIAL, "status": "SELECTED", "sub": q % 3}
        for q, d in enumerate(sig)
    ]
    weeks[4]["status"] = "NO_B"  # 예정 주이지만 공통 밖(행 없음 자리)

    def row(d, q, dv, change):
        p = {"keep": 0.01, "monthly": 0.01 - dv, "recent": 0.01, "D": dv, "G": 0.0}
        p["Gm"] = -dv
        if change:
            p.update(price=dv + 0.001, cost=-0.001)
        return {"signal": d, "span": P.OFFICIAL, "sub": q % 3, "change": change,
                "paths": {"c20": p}}  # fmt: skip

    rows = [
        row(sig[0], 0, 0.01, True),
        row(sig[1], 1, -0.02, True),
        row(sig[2], 2, 0.0, True),
        row(sig[3], 3, 0.0, False),
    ]
    cfg = P.Config(
        subs=(("x", "x"),) * 3
    )  # 요약은 하위 기간 개수만 씀(자리 = 주 기록 sub)
    s = ST.summarize(weeks, rows, P.OFFICIAL, "c20", cfg)
    ch = s["change"]
    assert (ch["n"], ch["avoided"]["n"], ch["missed"]["n"], ch["zero"]) == (3, 1, 1, 1)
    assert s["D_ci"]["n_slots"] == 5 and s["D_ci"]["n_valid"] == 4
    assert s["G_ci"]["n_slots"] == 5 and s["common"] == 4 and s["scheduled"] == 5
    assert [x["n"] for x in s["subs"]] == [2, 1, 1]
    by = {r["signal"]: r for r in rows}
    assert VF.summary(weeks, by, "c20", True, 3) == s


def test_boundary_uses_eval_day_and_reference_only():
    ax = axis_of(60)
    n = len(ax)
    d = make(ax, {"069500": flat(n), "111110": [100.0 + t for t in range(n)]})
    subs = (
        ("2014-02-15", "2014-02-21"),
        ("2014-02-22", "2014-02-28"),
        ("2014-03-01", "2014-03-07"),
    )
    fri = P.Config(
        spans={
            P.OFFICIAL: ("2014-02-15", "2014-03-07"),
            P.REFERENCE: ("2014-01-01", "2014-02-14"),
        },
        subs=subs,
    )
    by = {w["signal"]: w for w in ST.week_records(d, fri)}
    w = by["2014-02-07"]  # 평가일 = 참고 구간 끝(같은 날) → 포함
    assert w["end"] == "2014-02-14" and w["status"] == "SELECTED"
    assert by["2014-02-14"]["status"] == "BOUNDARY"
    w = by[
        "2014-03-07"
    ]  # 공식 구간 = 경계 규칙 없음(평가일이 구간 끝 뒤여도 판정 표본)
    assert w["end"] == "2014-03-14" and w["status"] == "SELECTED"
    wed = dataclasses.replace(
        fri, spans={**fri.spans, P.REFERENCE: ("2014-01-01", "2014-02-12")}
    )
    by = {w["signal"]: w for w in ST.week_records(d, wed)}
    w = by["2014-02-07"]  # 시작(2/10)은 구간 안 · 평가(2/14)가 구간 끝 뒤
    assert w["start"] == "2014-02-10" and w["status"] == "BOUNDARY"


class _Src:
    """검산 읽기 경로 흉내 — (종목, 날짜) → 구간 · 연결값 · 합성 시가 · 거래량."""

    axis: list = []
    series: dict = {}

    def __init__(self, rows):
        self.rows = rows

    def has(self, c, d):
        return (c, d) in self.rows

    def seg(self, c, d):
        return self.rows[(c, d)]["seg"] if (c, d) in self.rows else None

    def chain(self, c, d):
        r = self.rows.get((c, d))
        return None if r is None or r.get("v") is None else (r["v"], r["seg"])

    def open_star(self, c, d):
        return self.rows[(c, d)].get("o")

    def no_trade(self, c, d):
        return self.rows.get((c, d), {}).get("vol", 1) <= 0


def test_recent_and_slot_reasons_on_both_paths():
    ax = axis_of(10)
    n = len(ax)
    seg = {("069500", t): 1 for t in range(3, n)}
    d = make(ax, {"069500": flat(n)}, seg=seg)
    assert ST.recent(d.panel, 0, 6) == (None, "가격 구간 바뀜")
    assert ST.recent(d.panel, 0, 9) == (0.0, None)
    assert ST.recent(d.panel, 0, 4) == (None, "축 처음보다 앞")
    r = {"seg": 0, "v": 100.0, "o": 100.0}
    src = _Src(
        {
            ("A", "d0"): r,
            ("A", "d1"): {**r, "seg": 1},
            ("A", "d2"): {**r, "v": None},
            ("A", "d3"): {**r, "o": None, "vol": 0},
            ("A", "d4"): {**r, "o": None},
            ("A", "d5"): r,
            ("A", "d6"): {**r, "v": 110.0},
        }
    )
    c = VF.Calc(src, P.Config())
    assert c.r5("A", "d0", "d1") == (None, "가격 구간 바뀜")
    assert c.r5("A", "d0", "d2") == (None, "가격 값 없음")
    assert c.r5("A", "d0", "dx") == (None, "가격 행 없음")
    assert c.r5("A", "d0", "d6") == (pytest.approx(0.1), None)
    assert c.slot("A", "dx", "d0") == "NO_ROW_START"
    assert c.slot("A", "d3", "d5") == "NO_TRADE_START"
    assert c.slot("A", "d4", "d5") == "NOT_EXEC_START"
    assert c.slot("A", "d0", "dx") == "NO_ROW_END"
    assert c.slot("A", "d0", "d1") == "SEG_BREAK"
    assert c.slot("A", "d0", "d2") == "NO_VALUE_END"
    assert c.slot("A", "d0", "d5") == "OK"
