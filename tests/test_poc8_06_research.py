"""POC8-06 연구 계산 — AC1 정보 시점 · AC2 사건 · ML 표시 조건 · AC3 100만 원 장부 · 계산 = 독립 검산(합성 자료)."""

from __future__ import annotations

import copy
import json
from fractions import Fraction as Fr

import pytest

from app.drawdown_entry import events as E
from app.drawdown_entry import ledger as LG
from app.drawdown_entry import model as M
from app.drawdown_entry import protocol as P
from app.drawdown_entry import report as R
from app.drawdown_entry import sample as S
from app.drawdown_entry import study as ST
from app.drawdown_entry import verify as V
from app.drawdown_entry import verify_calc as VC
from app.drawdown_entry import verify_outcome as VO
from tests import _poc8_06_fixture as F

PRINCIPAL_MIL = 1_000_000_000


@pytest.fixture(scope="module")
def src():
    return F.make(7)


@pytest.fixture(scope="module")
def sample(src):
    return S.classify(src["line"])


def test_decided_rules_equal_plan_decision(monkeypatch):
    P.check_decided()
    assert P.rules() == P.DECIDED
    monkeypatch.setattr(P, "H", 21)
    with pytest.raises(P.CheckRequired):
        P.check_decided()


# ── AC1 정보 시점 · 20거래일 · 원가격 창 ─────────────────────────────────────────────────
def test_after_j_masking_keeps_situation_inputs_and_year_predictions(src, sample):
    s1 = sample
    t = next(u for u in s1.valid if s1.dates[u][:4] == "2023" and s1.situ[u] == "weak")
    line = copy.deepcopy(src["line"])
    for u in range(t + 1, len(line.dates)):  # J 뒤 가격을 모두 바꾼다
        line.k[u] = line.k[u] * 3 // 2
        line.I[u] *= 0.6
        line.O[u] *= 1.3
    s2 = S.classify(line)
    assert s1.situ[: t + 1] == s2.situ[: t + 1] and s1.h60[: t + 1] == s2.h60[: t + 1]
    assert [s1.x(u) for u in s1.valid if u <= t] == [
        s2.x(u) for u in s2.valid if u <= t
    ]
    r1, r2 = E.day_rows(s1), E.day_rows(s2)
    w1, w2 = S.walk_forward(s1), S.walk_forward(s2)
    seen = 0
    for sit in P.SITS:
        for ev in P.EVENTS:
            a, b = (
                {
                    p["j"]: (p["base"], p["model"])
                    for p in M.evaluate(s, r, w, sit, ev)["preds"]
                    if p["j"][:4] == "2023" and p["j"] <= s1.dates[t]
                }
                for s, r, w in ((s1, r1, w1), (s2, r2, w2))
            )
            assert a == b
            seen += len(a)
    assert seen > 0
    assert r1[t]["ret"] != r2[t]["ret"]  # 사건 칸만 J 뒤 가격을 쓴다


def test_twenty_trading_days_and_events_by_hand(sample):
    rows = E.day_rows(sample)
    assert len(rows) == len(sample.valid)
    for t, r in rows.items():
        assert (r["d1"], r["d20"]) == (sample.dates[t + 1], sample.dates[t + 20])
        lo = min(Fr(v) for v in sample.I[t + 1 : t + 21])  # noqa: E203
        assert r["a"] == (20 * lo <= 19 * Fr(sample.I[t]))
        assert r["b"] == (998 * Fr(sample.I[t + 20]) > 1002 * Fr(sample.O[t + 1]))
        assert r["both"] == (r["a"] and r["b"]) and r["drop"] <= 0.0
    f = E.freq(sample, rows)["weak"]["ranges"]["all"]
    weak = [r for r in rows.values() if r["situ"] == "weak"]
    assert (f["n"], f["a"], f["b"], f["both"]) == (
        len(weak),
        sum(r["a"] for r in weak),
        sum(r["b"] for r in weak),
        sum(r["both"] for r in weak),
    )


def _tiny(i_next, o1, i20):
    """사건 경계 손계산용 최소 표본 — J = 5 · I[J] = 100 · J+1 ~ J+19 = i_next · J+20 = i20 · D1 시가 o1."""
    s = object.__new__(S.Sample)
    s.dates = [f"2025-03-{d:02d}" for d in range(1, 27)]
    s.k, s.h60 = [10000] * 5 + [8800] * 21, [None] * 5 + [10000] * 21
    s.I = [100.0] * 6 + [i_next] * 19 + [i20]  # noqa: E741 — 연구 표본의 칸 이름 그대로
    s.O = [100.0] * 6 + [o1] + [100.0] * 19  # noqa: E741
    s.situ, s.cl, s.valid = ["check"] * 5 + ["weak"] * 21, [None] * 5 + [0] * 21, [5]
    return s


@pytest.mark.parametrize(
    "i_next, o1, i20, a, b",
    [
        # 최저 = 정확히 −5%(20 × 95 = 19 × 100) → A 참
        (95.0, 100.0, 100.0, True, False),
        (95.01, 100.0, 100.0, False, False),
        # 998 × 100 > 1002 × 99.6
        (96.0, 99.6, 100.0, False, True),
        # 998 × 125.25 = 1002 × 124.75(이진 정확) → 같으면 거짓
        (96.0, 124.75, 125.25, False, False),
    ],
)
def test_event_boundaries_by_hand_both_sides(i_next, o1, i20, a, b):
    s = _tiny(i_next, o1, i20)
    r = E.day_rows(s)[5]
    assert (r["a"], r["b"], r["both"]) == (a, b, a and b)
    assert r["drop"] == min(0.0, min(i_next, i20) / 100 - 1.0)
    st = {
        "d": s.dates,
        "valid": [5],
        "situ": s.situ,
        "cl": s.cl,
        "k": s.k,
        "h60": s.h60,
    }
    v = VC.events(st, {"I": s.I, "O": s.O})[5]
    assert (v["a"], v["b"], v["both"]) == (a, b, a and b)


def test_raw_window_kinds_d1_distribution_and_missing(src, sample):
    t = next(u for u in sample.valid if sample.dates[u] >= "2022-03-01")
    days = sample.dates[t + 1 : t + 21]  # noqa: E203
    dist, px = copy.deepcopy(src["dist"]), dict(src["px"])
    for x in days:
        dist[x] = {"status": "없음 확인"}
    assert S.raw_windows(sample, px, dist)[t]["kind"] == "clean"
    dist[days[0]] = {"status": "교차대조 확인"}
    got = S.raw_windows(sample, px, dist)[t]
    assert (got["kind"], got["ex"]) == ("d1_only", [days[0]])
    dist[days[0]], dist[days[4]] = {"status": "없음 확인"}, {
        "status": "공시 적용일 확인"
    }
    assert S.raw_windows(sample, px, dist)[t]["kind"] == "ex_d2_20"
    dist[days[4]] = {"status": "확인 불가"}
    assert S.raw_windows(sample, px, dist)[t]["kind"] == "unknown"
    dist[days[4]] = {"status": "없음 확인"}
    del px[days[7]]
    assert S.raw_windows(sample, px, dist)[t]["kind"] == "missing"
    early = [u for u in sample.valid if sample.dates[u + 1] < P.RAW_FIRST]
    assert early and not set(early) & set(
        S.raw_windows(sample, px, dist)
    )  # 원가격 확인 구간 밖


def test_counts_keep_linked_and_raw_denominators_apart(src, sample):
    raw = S.raw_windows(sample, src["px"], src["dist"])
    c = S.counts(sample, raw)
    for sit in P.SITS:
        assert 0 < c["raw_clean"][sit]["days"] < c["valid"][sit]
    assert c["clusters"] == len({sample.cl[u] for u in sample.valid})


# ── AC2 ML 표시 조건(반올림 전 · 빈 구간) ──────────────────────────────────────────────────
def _rng(n=40, clusters=5, missing=0, gain=True, gap=0.02):
    br = {"base": 0.25, "model": 0.2 if gain else 0.3}
    m = {
        "n": n,
        "clusters": clusters,
        "missing": missing,
        "brier": br,
        "brier_cl": dict(br),
    }
    if not n or missing:
        m.update(brier=None, brier_cl=None)
    return {**m, "gap": None if m["brier"] is None else {"base": 0.0, "model": gap}}


@pytest.mark.parametrize(
    "edit, bad",
    [
        ({}, []),
        ({"A": {"clusters": 1}}, [2]),
        ({"all": {"clusters": 3}}, [2]),
        ({"B": {"missing": 1}}, [3, 4, 5]),
        (
            {"A": {"n": 0, "clusters": 0}},
            [2, 4],
        ),  # 시험 행 없는 구간 = 오류 없이 미충족
        ({"B": {"gain": False}}, [4]),
        ({"all": {"gap": 0.10001}}, [5]),
        ({"all": {"gap": -0.09999}}, []),
    ],
)
def test_display_conditions_one_to_five(edit, bad):
    rng = {k: _rng(**edit.get(k, {})) for k in ("all", "A", "B")}
    got = M.conditions({"ok": True, "why": None}, rng)
    assert [c["no"] for c in got if not c["ok"]] == bad
    assert not M.conditions({"ok": False, "why": "one_class"}, rng)[0]["ok"]


def test_bins_and_gap_use_exact_fractions():
    # 실수 1/3 · 2/3 은 정확 분수보다 조금 작다 → 아래 구간(정확 분수 비교)
    assert [M.bin_of(p) for p in (0.0, 1 / 3, 0.34, 0.5, 2 / 3, 0.67, 1.0)] == [
        0,
        0,
        1,
        1,
        1,
        2,
        2,
    ]
    assert [VO._bin(p) for p in (0.0, 1 / 3, 0.34, 0.5, 2 / 3, 0.67, 1.0)] == [
        0,
        0,
        1,
        1,
        1,
        2,
        2,
    ]
    assert M.gap_ok(0.1 - 1e-12) and not M.gap_ok(0.1) and not M.gap_ok(None)


def test_l2_setting_shrinks_coefficients_without_warning():
    got = M.l2_check()
    assert (
        got["ok"] and got["coef_norm"][1] < got["coef_norm"][0] and not got["warnings"]
    )


# ── AC3 100만 원 장부(손계산) ─────────────────────────────────────────────────────────────
def _bars(rows, rest=(9000, 9100, 8950, 9050)):
    out = [(f"2025-01-{i + 2:02d}", *r) for i, r in enumerate(rows)]
    return out + [(f"2025-02-{i + 1:02d}", *rest) for i in range(20 - len(out))]


BARS = _bars(
    [
        (10000, 10100, 9400, 9900),
        (9600, 9700, 9450, 9500),
        (8900, 9000, 8800, 8950),
        (8500, 8600, 8500, 8550),
    ]
)


def test_split_levels_end_twenty_percent_lower_and_quantities():
    p5, p10 = LG.plan("split5", 10000), LG.plan("split10", 10000)
    assert [x[1] for x in p5] == [10000, 9500, 9000, 8500, 8000]
    assert p10[0][1] == 10000 and p10[-1][1] == p5[-1][1] == 8000
    assert [x[2] for x in p5] == [
        200_000_000 // (px * 1002) for px in (10000, 9500, 9000, 8500, 8000)
    ]
    assert [x[2] for x in p5] == [19, 21, 22, 23, 24]


def test_split5_ledger_by_hand_d1_open_only_then_strict_lines():
    a = LG.account("split5", BARS)
    # D1 = 0% 차수만 시가(저가 9,400 이 9,500 선 아래여도 D1 추가 체결 없음)
    # D2 = 9,500 선: 시가 9,600 아님 · 저가 9,450 < 선 → 선 가격 · D3 = 9,000 선: 시가 8,900 < 선 → 시가
    # D4 = 8,500 선: 시가 · 저가 = 8,500 같음 → 대기
    assert [x[:5] for x in a["log"]] == [
        ["2025-01-02", 0, 10000, 19, "open"],
        ["2025-01-03", 1, 9500, 21, "intraday"],
        ["2025-01-04", 2, 8900, 22, "open"],
    ]
    spent = 19 * 10000 * 1002 + 21 * 9500 * 1002 + 22 * 8900 * 1002
    assert a["cash"] == PRINCIPAL_MIL - spent == 413_529_400 and a["held"] == 62
    assert a["end"] == 413_529_400 + 62 * 9050 * 998 == 973_507_200
    assert a["ret"] == Fr(973_507_200 - PRINCIPAL_MIL, PRINCIPAL_MIL)
    assert a["mdd"] == Fr(
        413_529_400 + 62 * 8550 * 1000 - PRINCIPAL_MIL, PRINCIPAL_MIL
    )  # D4 가장 깊음
    assert (a["zero_levels"], a["bought_levels"], a["all_used"], a["cash_zero"]) == (
        0,
        3,
        False,
        False,
    )


def test_lump_wait_same_start_cost_and_d20_net():
    lump, wait = LG.account("lump", BARS), LG.account("wait", BARS)
    q1, q6 = PRINCIPAL_MIL // (10000 * 1002), PRINCIPAL_MIL // (9000 * 1002)
    assert lump["log"][0][1:4] == [0, 10000, q1] and wait["log"][0][0] == BARS[5][0]
    assert wait["log"][0][2:4] == [9000, q6]
    for acc, q, px in ((lump, q1, 10000), (wait, q6, 9000)):
        assert acc["end"] == PRINCIPAL_MIL - q * px * 1002 + q * 9050 * 998
    assert "all_used" not in lump


def test_zero_share_levels_and_all_used_vs_cash_zero():
    hi = _bars(
        [(150000, 150000, 110000, 140000)], rest=(120000, 121000, 100000, 120000)
    )
    a = LG.account("split10", hi)  # 차수당 10만 원 < 1주 → 0주 차수 10개 · 매수 없음
    assert (a["zero_levels"], a["bought_levels"], a["all_used"], a["buys"]) == (
        10,
        0,
        False,
        0,
    )
    assert a["cash"] == PRINCIPAL_MIL and a["end"] == PRINCIPAL_MIL and a["mdd"] == 0
    assert V.norm(R.ledger_day(a)) == V.norm(V._acct_json(VO._acct("split10", hi)))
    low = _bars([(10000, 10000, 7000, 7500)], rest=(7500, 7600, 7000, 7500))
    b = LG.account("split5", low)
    assert b["all_used"] and not b["cash_zero"] and b["bought_levels"] == 5


def test_d1_open_off_tick_stops_both_sides():
    bad = [(BARS[0][0], 10001, *BARS[0][2:])] + BARS[1:]
    with pytest.raises(P.CheckRequired):
        LG.account("split5", bad)
    with pytest.raises(VC.VerifyStop):
        VO._acct("split10", bad)


def test_ledger_equals_independent_ledger_by_hand_bars():
    for ch in P.CHOICES:
        a, b = LG.account(ch, BARS), VO._acct(ch, BARS)
        assert V.norm(R.ledger_day(a)) == V.norm(V._acct_json(b))


def _win(rows):
    """비교 쌍 시험용 창 — rows = [(묶음, 기간, 10분할 수익, 5분할 수익, 10분할 낙폭, 5분할 낙폭)]."""
    out = {}
    for i, (cl, per, r10, r5, m10, m5) in enumerate(rows):
        ch = {c: {"ret": Fr(0), "mdd": Fr(0)} for c in P.CHOICES}
        ch["split10"], ch["split5"] = {"ret": Fr(r10), "mdd": Fr(m10)}, {
            "ret": Fr(r5),
            "mdd": Fr(m5),
        }
        day = {"prep": "2019", "A": "2022", "B": "2025"}[per] + f"-01-{i + 1:02d}"
        out[i] = {"j": day, "situ": "weak", "period": per, "cl": cl, "choices": ch}
    return out


def _span_sample(n_cl):
    s = object.__new__(S.Sample)
    s.span = {
        c: (
            ["2022-01-01", "2022-02-01"]
            if c < n_cl // 2
            else ["2025-01-01", "2025-02-01"]
        )
        for c in range(n_cl)
    }
    return s


@pytest.mark.parametrize(
    "rows, verdict",
    [
        ([(c, "A" if c < 2 else "B", "1/100", 0, 0, 0) for c in range(4)], "x_adv"),
        (
            [(c, "A" if c < 2 else "B", "1/100", 0, "-1/100", 0) for c in range(4)],
            "conflict",
        ),
        ([(c, "A" if c < 2 else "B", 0, 0, 0, 0) for c in range(4)], "tie"),
        (
            [
                (c, "A" if c < 2 else "B", "1/100" if c < 2 else 0, 0, 0, 0)
                for c in range(4)
            ],
            "partial",
        ),
        (
            [(c, "A" if c < 1 else "B", "1/100", 0, 0, 0) for c in range(4)],
            "sample_short",
        ),
        (
            [(c, "A" if c < 2 else "B", "-1/100", 0, "-1/100", 0) for c in range(4)],
            "y_adv",
        ),
    ],
)
def test_pair_verdicts_strict_four_ranges_and_cluster_floor(rows, verdict):
    got = LG.pairs(_span_sample(4), _win(rows))["weak"]["split10:split5"]
    assert got["verdict"] == verdict


# ── 계산 = 독립 검산(첫 장 · 보고서 글 포함) ──────────────────────────────────────────────
@pytest.mark.parametrize("seed", [7, 11])
def test_compute_equals_independent_recompute_first_page_and_report(seed):
    s = F.make(seed)
    days, res = ST.compute(s)
    fp = R.first_page(res)
    jd = json.loads(json.dumps(R.plain(days), ensure_ascii=False, allow_nan=False))
    jr = json.loads(
        json.dumps(
            R.plain({**res, "first_page": fp}), ensure_ascii=False, allow_nan=False
        )
    )
    vd, vr, vpre = V.from_src(F.vc_src(s))
    vfp = V.first_page(vr)
    assert (
        V.diff(jd, vd, "days") == []
        and V.diff(jr, {**vr, "first_page": vfp}, "result") == []
    )
    assert R.report_md(res, fp) == V.report_md(vr, vfp)
    assert vpre == V.pre_counts(F.vc_src(s)) == jr["counts"]
    assert "분할의 낙폭 감소에는 적게 · 늦게 투자한 영향이 들어 있다." in fp["notes"]


def test_diff_is_type_strict_with_float_tolerance():
    assert V.diff({"a": 1.0}, {"a": 1.0 + 1e-10}) == []
    assert V.diff({"a": 1.0}, {"a": 1.0 + 1e-8}) != []
    assert V.diff({"a": 22}, {"a": 22.0}) != [] and V.diff({"a": True}, {"a": 1}) != []
    assert (
        V.diff({"a": "1/3"}, {"a": "2/6"}) != []
        and V.diff({"a": [1]}, {"a": [1, 2]}) != []
    )
