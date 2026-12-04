"""POC7-10 경로 모의 · 사례 평가 · 요약 · 판정(판정 §3) · 손 계산 사례(PLAN §3-4 ~ §3-7)."""

from __future__ import annotations

import math

import pytest

from app.drawdown_reentry import paths as PA
from app.drawdown_reentry import study as ST
from app.drawdown_reentry.protocol import COSTS, HORIZON, W_DEF, W_FULL
from tests import _poc7_10_fixture as FX

# ── 경로 ───────────────────────────────────────────────────────────────────


def test_trade_weight_exact_after_cost_and_full_leaves_no_cash():
    px = [100.0, 100.0, 110.0, 120.0, 90.0]
    for w_seq in ([(1, 0.5), (3, 1.0)], [(1, 0.5), (2, 0.75), (3, 0.5), (4, 1.0)]):
        sim = PA.simulate(w_seq, 0, 4, px, px, 0.002)
        assert [g["w"] for g in sim["log"]] == [w for _, w in w_seq]
    # 체결 직후 비중 = 목표(비용 반영 해)
    u, m = 1.0 / px[0], 0.0
    r, tot = u * px[1], u * px[1] + m
    r2 = 0.5 * (tot - 0.002 * r) / (1 - 0.5 * 0.002)
    fee = 0.002 * abs(r2 - r)
    assert math.isclose(r2 / (tot - fee), 0.5, rel_tol=0, abs_tol=1e-15)
    sim = PA.simulate([(1, 0.5), (2, 1.0)], 0, 2, px, px, 0.002)
    g = sim["log"][1]
    v_after = sim["values"][2]
    assert math.isclose(
        v_after, g["after"] / px[2] * px[2], rel_tol=1e-15
    )  # 현금 0 → 가치 = 위험 자산


def test_known_numbers_reduce_then_restore():
    px = [100.0] * 4
    sim = PA.simulate([(1, W_DEF), (2, W_FULL)], 0, 3, px, px, 0.002)
    r2 = 0.5 * 0.998 / 0.999
    fee1 = 0.002 * (1 - r2)
    assert math.isclose(sim["log"][0]["fee"], fee1, rel_tol=1e-12)
    assert math.isclose(sim["values"][1], 1 - fee1, rel_tol=1e-12)
    zero = PA.simulate([(1, W_DEF), (2, W_FULL)], 0, 3, px, px, 0.0)
    assert zero["fees"] == 0.0 and zero["values"] == [1.0, 1.0, 1.0, 1.0]


def test_hold_and_mdd_start_included_positive():
    assert PA.hold(1, 3, [5.0, 10.0, 11.0, 9.0]) == [1.0, 1.1, 0.9]
    assert math.isclose(PA.mdd([1.0, 1.1, 0.99, 1.2]), 0.1, rel_tol=1e-12)
    assert math.isclose(PA.mdd([1.0, 0.9]), 0.1, rel_tol=1e-12)
    assert PA.mdd([1.0, 1.2]) == 0.0


def test_wait_ends_at_rebuy_open_or_e():
    vh = [1.0, 0.9, 0.8, 0.95, 1.0]
    va = [1.0, 0.95, 0.9, 0.97, 1.0]
    got = PA.wait(
        vh, va, 0.97, 0.985, 10, 13, 12
    )  # f = 13 → 종가 10 ~ 12 + 13 시가 직전
    assert math.isclose(got["reduced"], 0.2 - 0.1, rel_tol=1e-12)
    assert math.isclose(got["missed"], (0.97 - 0.985) - (0.8 - 0.9), rel_tol=1e-12)
    none = PA.wait(vh, va, None, None, 10, None, 12)
    assert math.isclose(none["missed"], (1.0 - 1.0) - (0.8 - 0.9), rel_tol=1e-12)


# ── 사례 평가 ───────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def built():
    line = FX.make_line(FX.CASE_PATH)
    cases = ST.build_cases(line)
    rows = [ST.evaluate(line, c) for c in cases if c["e"] is not None]
    return line, cases, rows


def test_case_rows_classes_spans_and_identity(built):
    line, cases, rows = built
    assert [r["class"] for r in rows] == [
        "early_confirm", "early_invalid", "early_open", "same_day", "none"
    ]  # fmt: skip
    assert [r["span"] for r in rows] == [
        "prep",
        "prep",
        "confirm",
        "confirm",
        "confirm",
    ]
    for r in rows:
        assert r["evaluable"] and r["reason"] is None and set(r["costs"]) == set(COSTS)
        assert r["trades"]["a"][0][1] == W_DEF and r["trades"]["b"][0][1] == W_DEF
    same = rows[3]["costs"]["cost20"]
    assert same["d_ba"] == 0.0 and same["mdd_diff_ba"] == 0.0
    assert rows[4]["costs"]["cost20"]["d_ba"] == 0.0
    assert rows[0]["costs"]["cost0"]["fees_a"] == 0.0
    assert rows[0]["costs"]["cost20"]["d_ba"] > 0  # 오르는 구간에 25% 더
    assert rows[1]["costs"]["cost20"]["fees_b"] > rows[1]["costs"]["cost20"]["fees_a"]


def test_case_level_missing_excludes_only_that_case(built):
    line, cases, _ = built
    c = [x for x in cases if x["e"] is not None][0]
    fill = c["walk"]["trades_b"][1][0]
    broken = FX.make_line(FX.CASE_PATH)
    broken.ok[fill] = False
    r = ST.evaluate(broken, c)
    assert (
        r["evaluable"] is False
        and "시가 체결 불가" in r["reason"]
        and r["costs"] is None
    )
    seg = FX.make_line(FX.CASE_PATH)
    seg.seg[c["s"] + 5] = 1
    assert "가격 구간" in ST.evaluate(seg, c)["reason"]


def test_counts_hide_invalid_outcome(built):
    line, cases, _ = built
    cnt = ST.counts(cases, line)
    assert cnt["spans"]["prep"]["signal_classes"] == {"split": 2}
    assert cnt["spans"]["confirm"]["signal_classes"] == {
        "none": 1,
        "same_day": 1,
        "split": 1,
    }
    assert all(c["signal"] != "early_invalid" for c in cnt["cases"])
    assert cnt["last_completable_start"] == line.dates[len(line.dates) - 1 - HORIZON]


def test_worked_picks_first_official_split(built):
    line, cases, rows = built
    w = ST.worked(line, cases, rows)
    assert w["case"] == rows[2]["s"] and w["fallback"] is False
    paths = [f["path"] for f in w["detail"]["fills"]]
    assert paths == ["a", "b", "b"]  # A 축소 · B 축소 · B 조기(미결)


# ── 요약 · 판정(합성 행) ─────────────────────────────────────────────────────


def _row(
    s, ep, d_ba=0.003, gain=0.03, d_bh=0.0, cls="early_confirm", split=True, cost=None
):
    one = {m: 0.0 for m in ST.METRICS}
    one.update(d_ba=d_ba, mdd_gain_bh=gain, d_bh=d_bh, mdd_diff_ba=-0.001, d_ah=-0.01)
    costs = {k: dict(one) for k in COSTS}
    for k, kv in (cost or {}).items():
        costs[k].update(kv)
    return {
        "s": s, "e": s, "span": "confirm", "episode": ep, "class": cls, "posthoc": "peak",
        "split": split, "evaluable": True, "reason": None, "costs": costs,
        "trades": {"a": [["x", 0.5], ["y", 1.0]], "b": [["x", 0.5], ["z", 0.75], ["y", 1.0]]},
        "signals": {"early": "w", "invalid": None, "confirm_a": "v", "confirm_b": "v",
                    "low_day": "u"},
    }  # fmt: skip


def _rows(n=8, eps=(1, 2, 3, 4), **kw):
    return [_row(f"2022-01-{i + 10:02d}", eps[i % len(eps)], **kw) for i in range(n)]


def test_undecidable_min_cases_and_episodes():
    sm = ST.summarize(_rows(7), "confirm")
    assert sm["judge"]["code"] == "UNDECIDABLE" and sm["judge"]["why"] == ["min_cases"]
    sm2 = ST.summarize(_rows(8, eps=(1, 2, 3)), "confirm")
    assert sm2["judge"]["why"] == ["min_episodes"]
    rows = _rows(8)
    for r in rows[2:]:
        r["split"] = False  # B ≠ A 묶음 = 1 · 2 둘
    assert ST.summarize(rows, "confirm")["judge"]["why"] == ["min_episodes"]


def test_not_observed_each_condition_and_equality_passes():
    assert ST.summarize(_rows(d_ba=0.0025), "confirm")["judge"]["code"] == "CANDIDATE"
    assert (
        ST.summarize(_rows(gain=0.02, d_bh=-0.01), "confirm")["judge"]["code"]
        == "CANDIDATE"
    )
    for kw, code in (({"d_ba": 0.0024}, "full:d_ba"), ({"gain": 0.0199}, "full:mdd_gain_bh"),
                     ({"d_bh": -0.0101}, "full:d_bh")):  # fmt: skip
        j = ST.summarize(_rows(**kw), "confirm")["judge"]
        assert j["code"] == "NOT_OBSERVED" and j["why"] == [code]
        assert j["a_values"] == {"d_ah": -0.01, "mdd_gain_ah": 0.0}


def test_retro_when_one_case_or_episode_drives_or_cost():
    rows = _rows(d_ba=0.0)
    rows[0]["costs"]["cost20"]["d_ba"] = 0.03  # 평균 0.00375 · 빼면 0
    j = ST.summarize(rows, "confirm")["judge"]
    assert j["code"] == "RETRO"
    assert "loo_cases:d_ba" in j["why"] and "loo_episodes:d_ba" in j["why"]
    sm = ST.summarize(rows, "confirm")
    assert sm["loo_cases"]["d_ba"]["without"] == rows[0]["s"]
    assert sm["loo_episodes"]["d_ba"]["without"] == 1
    rows2 = _rows(cost={"cost40": {"d_ba": 0.001}})
    j2 = ST.summarize(rows2, "confirm")["judge"]
    assert j2["code"] == "RETRO" and j2["why"] == ["cost40:d_ba"]
    rows3 = _rows(cost={"cost0": {"mdd_gain_bh": 0.01}})
    assert ST.summarize(rows3, "confirm")["judge"]["why"] == ["cost0:mdd_gain_bh"]


def test_loo_episode_removes_whole_episode_and_no_min_recheck():
    rows = _rows(8, eps=(1, 1, 1, 1, 2, 3, 4, 5))
    for r in rows[:4]:
        r["costs"]["cost20"]["mdd_gain_bh"] = 0.06
    for r in rows[4:]:
        r["costs"]["cost20"]["mdd_gain_bh"] = 0.0
    sm = ST.summarize(rows, "confirm")
    assert math.isclose(sm["loo_episodes"]["mdd_gain_bh"]["min"], 0.0, abs_tol=1e-15)
    assert sm["loo_episodes"]["mdd_gain_bh"]["without"] == 1
    assert (
        sm["judge"]["code"] == "RETRO"
    )  # 빼고 남은 4건에 최소 수를 다시 적용하지 않음


def test_scenarios_signs_and_summary_fields():
    rows = _rows(8)
    rows[1]["class"] = "early_invalid"
    rows[1]["costs"]["cost20"]["d_ba"] = -0.012
    rows[2]["class"] = "early_open"
    rows[2]["costs"]["cost20"]["d_ba"] = 0.0
    sm = ST.summarize(rows, "confirm")
    sc = sm["costs"]["cost20"]["scenarios"]
    assert sc["early_invalid"] == {
        "n": 1, "sum": -0.012, "pos_n": 0, "pos_sum": 0.0, "neg_n": 1, "neg_sum": -0.012,
        "zero_n": 0,
    }  # fmt: skip
    assert (
        sc["early_open"]["n"] == 1
        and sc["early_open"]["pos_n"] == 0 == sc["early_open"]["neg_n"]
    )
    assert sc["early_confirm"]["n"] == 6 and sc["early_confirm"]["pos_n"] == 6
    assert sc["early_open"]["zero_n"] == 1
    assert sm["trades"] == {"a": 2.0, "b": 3.0}
    assert len(sm["table"]) == 8 and sm["table"][1]["d_ba"] == -0.012
    assert sm["table"][0]["fills"] == {
        "defense": "x",
        "early": "z",
        "invalid": None,
        "confirm": "y",
    }
    assert sm["table"][0]["weights_b"] == [0.5, 0.75, 1.0]


def test_bootstrap_reproducible_and_episode_groups():
    rows = _rows(8)
    a, b = ST.summarize(rows, "confirm"), ST.summarize(rows, "confirm")
    assert (
        a["boot_cases"] == b["boot_cases"] and a["boot_episodes"] == b["boot_episodes"]
    )
    assert a["boot_cases"]["lo"] == a["boot_cases"]["hi"] == pytest.approx(0.003)
    assert a["boot_episodes"]["groups"] == 4 and a["boot_cases"]["groups"] == 8


def test_prep_span_has_no_judge():
    rows = _rows(8)
    for r in rows:
        r["span"] = "prep"
    assert ST.summarize(rows, "prep")["judge"] is None


def test_tie_rules_noise_is_equal_and_first_wins():
    rows = _rows(8)
    for i, v in enumerate([1e-16, 0.0, -2e-16, 0.0, 0.0, 0.0, 0.0, 0.0]):
        rows[i]["costs"]["cost20"]["mdd_diff_ba"] = v
        rows[i]["costs"]["cost20"]["d_ba"] = v
    c = ST.summarize(rows, "confirm")["costs"]["cost20"]
    assert c["worst_mdd_diff_ba_case"] == rows[0]["s"]  # 잡음 안은 같음 → 앞 사례
    sc = c["scenarios"]["early_confirm"]
    assert sc["pos_n"] == 0 == sc["neg_n"] and sc["zero_n"] == 8


def test_loo_lists_every_exclusion_below_threshold():
    rows = _rows(d_ba=0.0)
    rows[0]["costs"]["cost20"]["d_ba"] = 0.012
    rows[1]["costs"]["cost20"]["d_ba"] = 0.012  # 평균 0.003 · 둘 중 하나를 빼면 0.0017
    lo = ST.summarize(rows, "confirm")["loo_cases"]["d_ba"]
    assert lo["below"] == [rows[0]["s"], rows[1]["s"]]
    assert lo["without"] == rows[0]["s"]


def test_episode_boot_pools_cases_not_episode_means():
    import numpy as np

    vals = {1: [0.01, 0.01, 0.01], 2: [-0.02], 3: [0.0], 4: [0.005]}
    rows = []
    for ep, xs in vals.items():
        for j, x in enumerate(xs):
            r = _row(f"2022-0{ep}-1{j}", ep, d_ba=x)
            rows.append(r)
    got = ST.summarize(rows, "confirm")["boot_episodes"]
    sums = np.array([sum(v) for v in vals.values()])
    cnts = np.array([len(v) for v in vals.values()], dtype=float)
    idx = np.random.default_rng(20261203).integers(0, 4, size=(2000, 4))
    lo, hi = np.percentile(sums[idx].sum(1) / cnts[idx].sum(1), [2.5, 97.5])
    assert got["lo"] == pytest.approx(lo, abs=1e-12) and got["hi"] == pytest.approx(
        hi, abs=1e-12
    )


def test_fill_uses_next_open_not_close():
    close, opn = [100.0, 100.0, 100.0], [100.0, 110.0, 100.0]
    sim = PA.simulate([(1, 0.5)], 0, 2, close, opn, 0.0)
    assert sim["pre"][1] == pytest.approx(1.1)  # 체결 직전 = 시가 평가
    assert sim["values"][1] == pytest.approx(0.55 / 110 * 100 + 0.55)


def _gappy(path):
    """시가 ≠ 종가(고르지 않은 틈) · 069500 = 코스피 비례."""
    line = FX.make_line(path)
    gapped = [x * (1 + 0.004 * ((i % 7) - 3)) for i, x in enumerate(line.I)]
    line.O = gapped  # noqa: E741
    return line


def test_wait_ends_at_rebuy_open_with_gaps():
    line = _gappy(FX.CASE_PATH)
    c = [x for x in ST.build_cases(line) if x["e"] is not None][0]
    r = ST.evaluate(line, c)
    s, e, w = c["s"], c["e"], c["walk"]
    f = w["log"]["confirm_a"] + 1
    a = PA.simulate(w["trades_a"], s, e, line.I, line.O, 0.002)
    vh = PA.hold(s, e, line.I)
    lo = w["low_day"] - s
    want = (line.O[f] / line.I[s] - a["pre"][f]) - (vh[lo] - a["values"][lo])
    assert r["costs"]["cost20"]["wait_missed"] == pytest.approx(want, abs=1e-15)
    at_close = (vh[f - 1 - s] - a["values"][f - 1 - s]) - (vh[lo] - a["values"][lo])
    assert abs(want - at_close) > 1e-6  # 확인일 종가로 끝내는 옛 정의와 다름


def test_worked_fallback_and_skips_non_split():
    line = FX.make_line(FX.CASE_PATH)
    cases = ST.build_cases(line)
    rows = [ST.evaluate(line, c) for c in cases if c["e"] is not None]
    for r in rows:
        r["span"] = "confirm"
    rows[0]["split"] = False
    assert ST.worked(line, cases, rows)["case"] == rows[1]["s"]
    for r in rows:
        r["split"] = False
    w = ST.worked(line, cases, rows)
    assert w["case"] == rows[0]["s"] and w["fallback"] is True
