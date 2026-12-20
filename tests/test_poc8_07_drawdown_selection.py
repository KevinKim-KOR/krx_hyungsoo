"""POC8-07 계산 — 분류 경계 · 묶음 규칙(Q1) · 분모 · 판정 순서와 경계 · 두 쪽 같음(합성 자료만)."""

from __future__ import annotations

from datetime import date
from fractions import Fraction
from types import SimpleNamespace

import pytest

from app.drawdown_entry import sample as SA
from app.drawdown_selection import protocol as P
from app.drawdown_selection import records as RC
from app.drawdown_selection import report as R
from app.drawdown_selection import study as ST
from app.drawdown_selection import summary as SM
from app.drawdown_selection import verify as V
from app.drawdown_selection import verify_calc as VC
from app.drawdown_selection import weeks as W
from tests import _poc8_07_fixture as F


@pytest.fixture(scope="module")
def synth():
    return F.make(7)


@pytest.fixture(scope="module")
def both(synth):
    """실행 쪽(주별 표 · 결과 · 첫 장 · 글)과 검산 쪽(같은 것)을 한 번씩."""
    tab, c = ST.pre(synth["run"])
    res = RC.norm(SM.plain(ST.compute(synth["run"], tab, c)))
    fp = R.first_page(res)
    vt, vres, vpre = V.from_src(dict(synth["verify"]))
    vfp = V.first_page(vres)
    return {
        "tab": RC.norm(SM.plain(tab)),
        "c": RC.norm(c),
        "res": res,
        "fp": fp,
        "md": R.report_md(res, fp, RC.norm(SM.plain(tab))),
        "vt": vt,
        "vres": vres,
        "vpre": vpre,
        "vfp": vfp,
        "vmd": V.report_md(vres, vfp, vt),
    }


def _line(k: list[int]) -> SimpleNamespace:
    d = F.weekdays(date(2014, 4, 10))[: len(k)]
    n = len(k)
    return SimpleNamespace(
        dates=d,
        k=k,
        I=[1.0] * n,
        O=[1.0] * n,
        row=[True] * n,
        ok=[True] * n,
        seg=[0] * n,
    )


# ── 분류 경계(J 까지의 코스피 정수) ──────────────────────────────────────────────────────
@pytest.mark.parametrize(
    "kt, k5, want",
    [
        (90000, 95000, "weak"),  # 고점 대비 정확히 −10% = 하락장
        (90001, 95000, "out"),  # −10% 에 1 모자람
        (90000, 90000, "nonweak"),  # 5거래일 전과 같음 = 회복 또는 보합
        (89000, 88000, "nonweak"),
    ],
)
def test_situ_boundary_both_sides(kt, k5, want):
    k = [100000] * 60 + [95000] * 4 + [k5] + [95000] * 4 + [kt]
    t = len(k) - 1
    k[t - 5] = k5
    assert VC.situ_at(k, t) == want == SA.classify(_line(k)).situ[t]


def test_situ_needs_60_days_and_ignores_values_after_j():
    k = [100000] * 59 + [80000] * 20
    assert VC.situ_at(k, 58) == "check" == SA.classify(_line(k)).situ[58]
    t = 65
    later = k[: t + 1] + [1] * 13
    for kk in (k, later):
        assert VC.situ_at(kk, t) == SA.classify(_line(kk)).situ[t] == "nonweak"


# ── 묶음(Q1 · [J, D5] 창이 다른 하락 구간에 닿으면 연결 · 연쇄) ───────────────────────────────
def _runs_k() -> list[int]:
    k = [100000] * 60
    for a, b in ((60, 63), (63, 70), (70, 72), (72, 80), (80, 82), (82, 140)):
        k += [89000 if (a, b) in ((60, 63), (70, 72), (80, 82)) else 95000] * (b - a)
    return k


CASES = {
    "separate": ([(60, 66), (70, 76)], {60: 60, 70: 70}),
    "linked": ([(62, 70), (71, 77)], {62: 60, 71: 60}),
    "chain": ([(62, 70), (71, 80), (81, 87)], {62: 60, 71: 60, 81: 60}),
    "out_week": ([(65, 71), (80, 86)], {80: 80}),
}


@pytest.mark.parametrize("case", sorted(CASES))
def test_cluster_rule_both_sides(case):
    k = _runs_k()
    line = _line(k)
    d = line.dates
    spec, want = CASES[case]
    weeks = [{"signal": d[j], "exit": d[x]} for j, x in spec]
    run_cl, runs = W.link(SA.classify(line), weeks)
    st = VC.structure({"dates": d, "k": k, "weeks": weeks})
    assert run_cl == st["cl"] == {d[j]: d[c] for j, c in want.items()}
    assert runs == st["runs"] and runs["axis"] == 3


# ── 두 쪽이 같다(주별 표 · 사전 집계 · 결과 · 첫 장 · 보고서 바이트) ─────────────────────────────
def test_run_and_verify_sides_agree(both):
    assert VC.diff(both["c"], both["vpre"]) == []
    assert VC.diff(both["tab"], both["vt"]) == []
    assert VC.diff(both["res"], both["vres"]) == []
    assert VC.diff(both["fp"], both["vfp"]) == []
    assert both["md"] == both["vmd"]


def test_holes_land_in_denominators_and_missing(synth, both):
    w = synth["run"]["p5"]["weeks"]
    miss = {
        r: {m: {j: why for j, _s, why in xs} for m, xs in d.items()}
        for r, d in both["res"]["missing"].items()
    }
    assert (
        miss["small"]["base"][w[20]["signal"]] == "묶음 평가 불가(INVALID)"
    )  # 청산일 행 없음
    assert w[20]["signal"] not in miss["small"]["alt"]  # 대안 = 참고 평가
    for r in P.RANGES:
        for m in P.MODES:
            assert miss[r][m][w[30]["signal"]] == "KODEX 200 값 없음"
    assert miss["high"]["base"][w[40]["signal"]] == "낙폭 경로 없음"
    assert w[40]["signal"] not in miss["high"]["cost40"]  # 수익은 있음
    assert (
        miss["small"]["base"][w[50]["signal"]] == "묶음 평가 불가(INVALID)"
    )  # 구간 끊김
    assert miss["small"]["alt"][w[60]["signal"]] == "묶음 평가 불가(FEW)"
    assert both["c"]["cash_high_base"] == [w[10]["signal"]]
    assert {w[20]["signal"], w[50]["signal"]} <= set(both["c"]["invalid_small_base"])


def test_report_counts_come_from_records_not_constants(both, synth):
    n = len(synth["run"]["p5"]["weeks"])
    assert n != P.WEEKS
    assert f"## 2. 자료 기준 · 분모(예정 {n}주" in both["md"]
    assert f"POC7-05 예정 {n}주" in both["fp"]["notes"][0]
    assert both["fp"]["lead"][-1].startswith("운영 미채택")


def test_weeks_record_excess_and_weekly_table(both):
    n = 0
    for x in both["tab"]:
        for r in P.RANGES:
            for m in P.MODES:
                e = x["ranges"][r]["modes"][m]
                for sel in P.SELS:
                    if e["ret"][sel] is None or e["kodex"] is None:
                        assert e["ex"][sel] is None
                    else:
                        assert abs(e["ex"][sel] - (e["ret"][sel] - e["kodex"])) < 1e-12
        n += x["situ"] in P.SITS
    part = both["md"].split(R.WEEKLY)[1].split("## 6.")[0]
    assert n > 0 and part.count("\n| 20") == n


def test_dd_sample_difference_written(synth, both):
    j40 = synth["run"]["p5"]["weeks"][40]["signal"]
    s40 = next(x["situ"] for x in both["tab"] if x["j"] == j40)
    assert s40 in P.GROUPS
    g = both["res"]["groups"]["high"][s40]["base"]
    assert g["dd"]["n"] < g["common"]
    head = f"- {P.LABEL['high']} · {P.LABEL[s40]}: 손익 공통 {g['common']}주 · "
    assert head + f"낙폭 공통 {g['dd']['n']}주 — 낙폭 공통 주의 시장 대비" in both["md"]
    assert R.DD_SAME not in both["md"]


def test_check_weeks_listed_and_same_dd_sample_both_sides():
    s = F.make(7, holes=False, first=date(2022, 6, 1), lo="2022-06-10")
    tab, c = ST.pre(s["run"])
    res = RC.norm(SM.plain(ST.compute(s["run"], tab, c)))
    vt, vres, _ = V.from_src(dict(s["verify"]))
    chk = [x["j"] for x in tab if x["situ"] == "check"]
    assert chk and c["situ"]["check"] == len(chk)
    for r in P.RANGES:
        for m in P.MODES:
            got = {j: why for j, si, why in res["missing"][r][m] if si == "check"}
            assert got == {j: "시장 분류 확인 필요" for j in chk}
    assert VC.diff(res, vres) == []
    md = R.report_md(res, R.first_page(res), RC.norm(SM.plain(tab)))
    assert md == V.report_md(vres, V.first_page(vres), vt)
    assert R.DD_SAME in md and "시장 분류 확인 필요" in md


def test_changed_record_row_stops_both_sides(synth):
    src = {**synth["run"], "p5": dict(synth["run"]["p5"])}
    rows = RC.norm(src["p5"]["rows"])
    e = rows[5]["ranges"]["high"]["base"]
    e["ret_base"] += 1e-7
    src["p5"]["rows"] = rows
    with pytest.raises(P.CheckRequired, match="재현 불일치"):
        ST.pre(src)
    with pytest.raises(VC.VerifyStop, match="독립 재계산과 다름"):
        V.pre_only({**synth["verify"], "rows": rows})


# ── 판정 순서 · 경계(실행 쪽 summary.verdict = 검산 쪽 verify.verdict) ─────────────────────────
def _g(
    ex,
    imp,
    *,
    ok=True,
    n=4,
    a=2,
    b=2,
    per=(1, 1),
    eq=1,
    sign=(4, 0, 0),
    dd_ex=1,
    g40=1,
    ga=1,
):
    f = Fraction
    base = {
        "gate": {"ok": ok},
        "excess": {"base": f(ex)},
        "dd": {"improve": {"base": f(imp)}, "excess": {"base": f(dd_ex)}},
        "period": {
            "A": {"excess": {"base": f(per[0])}},
            "B": {"excess": {"base": f(per[1])}},
        },
        "cl": {
            "n": n,
            "A": a,
            "B": b,
            "eq": {"base": f(eq)},
            "sign": {"base": list(sign)},
        },
    }
    side = lambda v: {"gate": {"ok": True}, "excess": {"base": f(v)}}  # noqa: E731
    return base, side(ga), side(g40)


GAIN = Fraction(1, 2000)
VERDICT_CASES = [
    ("gate", _g(1, 1, ok=False), "SHORT_DATA", None),
    ("clusters_3", _g(1, 1, n=3), "SHORT_DATA", None),
    ("period_A_1", _g(1, 1, a=1), "SHORT_DATA", None),
    ("both_zero", _g(0, 0), "NOT_OBSERVED", None),
    ("ex_neg_imp_zero", _g(-1, 0), "NOT_OBSERVED", None),
    ("defense", _g(-1, 1), "TRADEOFF", "defense"),
    ("risk", _g(1, -1), "TRADEOFF", "risk"),
    ("defense_only", _g(0, 1), "TRADEOFF", "defense_only"),
    ("gain_exact", _g(GAIN, 0), "CANDIDATE", None),
    ("gain_below", _g(GAIN - Fraction(1, 10**12), 0), "RETRO", None),
    ("majority_half", _g(1, 1, sign=(2, 0, 2)), "RETRO", None),
    ("majority_zero_in_den", _g(1, 1, sign=(2, 1, 1)), "RETRO", None),
    ("majority_over", _g(1, 1, sign=(3, 0, 1)), "CANDIDATE", None),
    ("period_zero", _g(1, 1, per=(1, 0)), "RETRO", None),
    ("cost40_neg", _g(1, 1, g40=-1), "RETRO", None),
    ("dd_excess_zero", _g(1, 1, dd_ex=0), "RETRO", None),
]


@pytest.mark.parametrize(
    "name, gs, code, kind", VERDICT_CASES, ids=[c[0] for c in VERDICT_CASES]
)
def test_verdict_order_and_boundaries(name, gs, code, kind):
    gb, ga, g40 = gs
    a = SM.verdict(gb, ga, g40, "base", True)
    b = V.verdict(gb, ga, g40, "base", True)
    assert (a["code"], a["kind"]) == (code, kind) == (b["code"], b["kind"])
    assert a == b


def test_verdict_classification_share_gate():
    gb, ga, g40 = _g(1, 1)
    assert SM.verdict(gb, ga, g40, "base", False)["code"] == "SHORT_DATA"
    assert V.verdict(gb, ga, g40, "base", False)["code"] == "SHORT_DATA"


@pytest.mark.parametrize(
    "wa, wb, na, nb, want",
    [
        (1, 1, 2, 2, "up"),
        (2, 2, 1, 1, "down"),
        (1, 1, 1, 2, "unconfirmed"),  # 한 기간 0
        (1, 2, 2, 1, "unconfirmed"),  # 두 기간 방향 다름
    ],
)
def test_situ_diff_needs_both_periods_same_direction(wa, wb, na, nb, want):
    def g(x, y):
        f = Fraction
        per = {"A": {"excess": {"base": f(x)}}, "B": {"excess": {"base": f(y)}}}
        return {"base": {"excess": {"base": f(x + y, 2)}, "period": per}}

    hg = {"weak": g(wa, wb), "nonweak": g(na, nb)}
    assert (
        SM.situ_diff(hg, "base")["status"] == want == V.situ_diff(hg, "base")["status"]
    )


def test_decided_values_locked():
    assert P.rules() == P.DECIDED
    P.check_decided()
