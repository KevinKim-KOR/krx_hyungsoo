"""POC7-11 계좌 · 지표 · 판정 — 체결 식 · 시작 방식 · 최대낙폭 같은 값 규칙 · 해별 · 판정 순서 · M9 · M11 · 결측(AC2 · AC3)."""

from __future__ import annotations

import math

import pytest

from app.drawdown_allocation import account as A
from app.drawdown_allocation import data as D
from app.drawdown_allocation import study as ST
from app.drawdown_allocation import verify_sum as VS
from tests import _poc7_11_fixture as FX


@pytest.mark.parametrize("w", [0.5, 0.75, 0.9121560091352707, 1.0])
@pytest.mark.parametrize("c", [0.0, 0.002, 0.004])
def test_trade_hits_target_after_cost(w, c):
    for u, m in ((1.0, 0.0), (0.4, 0.6), (0.9, 0.05)):
        u2, m2, rec = A.trade(u, m, 1.3, w, c)
        tot = u2 * 1.3 + m2
        assert abs(u2 * 1.3 / tot - w) < 1e-12
        assert abs((u * 1.3 + m) - rec["fee"] - tot) < 1e-12
        assert rec["fee"] == pytest.approx(c * abs(u2 * 1.3 - u * 1.3), abs=1e-15)


def test_trade_no_move_at_target_without_cost():
    _, _, rec = A.trade(1.0, 0.0, 2.0, 1.0, 0.0)
    assert rec["moved"] is False and rec["fee"] == 0.0


def test_simulate_open_and_close_starts():
    I_ = [10.0, 11.0, 12.0, 9.0]
    O_ = [9.5, 10.5, 11.5, 9.5]
    s = A.simulate(I_, O_, 0, 3, {}, 0.002, "open")
    assert s["values"][0] == pytest.approx(10.0 / 9.5) and s["trades"] == 0
    assert s["after"][2] == pytest.approx(11.5 / 9.5)
    s = A.simulate(I_, O_, 0, 3, {1: 0.5}, 0.0, "close")
    assert s["values"][0] == 1.0 and s["weights"][0] == 1.0
    assert s["values"][1] == pytest.approx(
        0.5 * 10.5 / 10 * 11 / 10.5 + 0.5 * 10.5 / 10
    )


def test_drawdown_tie_takes_first_and_recovery():
    d = A.drawdown([1.0, 1.2, 0.9, 1.2, 0.9, 1.25])
    assert d["mdd"] == pytest.approx(0.25) and (
        d["peak"],
        d["trough"],
        d["recovery"],
    ) == (1, 2, 3)
    d = A.drawdown([1.0, 1.1, 1.2])
    assert d["mdd"] == 0.0 and d["trough"] == 0
    d = A.drawdown([1.0, 0.8, 0.9])
    assert d["recovery"] is None and d["peak"] == 0


def test_drawdown_same_as_verify_side():
    from app.drawdown_allocation import verify_calc as VC

    for v in (
        [1.0, 1.2, 0.9, 1.2, 0.9, 1.25],
        [1.0, 0.7, 0.7 + 1e-14, 1.1],
        [1.0, 1.0, 1.0],
    ):
        assert A.drawdown(v) == VC.dd(v)


def test_years_table_chains_to_total():
    dates = ["2021-12-30", "2021-12-31", "2022-01-03", "2022-06-01", "2023-01-02"]
    v = [1.1, 1.2, 0.9, 1.0, 1.3]
    ys = A.years_table(dates, v)
    assert [y["year"] for y in ys] == ["2021", "2022", "2023"]
    assert ys[0]["ret"] == pytest.approx(0.2) and ys[1]["ret"] == pytest.approx(
        1.0 / 1.2 - 1
    )
    assert math.prod(1 + y["ret"] for y in ys) == pytest.approx(1.3)
    assert ys[1]["mdd"] == pytest.approx(1 - 0.9 / 1.2)


def test_month_firsts_and_calendar():
    dates = ["2021-01-04", "2021-01-05", "2021-02-01", "2021-02-02", "2021-03-02"]
    assert D.month_firsts(dates, 0, 4) == [0, 2, 4]
    assert D.month_firsts(dates, 1, 4) == [1, 2, 4]
    cal = D.calendar(["2020-12-30"] + dates, 1)
    assert cal["months"] == 3 and cal["calendar_days"] == 57
    assert cal["years"] == pytest.approx(57 / 365.25)


def test_cagr():
    assert A.cagr(1.21, 2.0) == pytest.approx(0.1)


# ── 판정 순서 ───────────────────────────────────────────────────────────────


def _diffs(**over):
    base = {"cagr_fix": -0.001, "cagr_hold": -0.01, "mdd_gain_fix": 0.05, "mdd_gain_hold": 0.08,
            "expo": 0.01}  # fmt: skip
    out = {c: dict(base) for c in ("cost0", "cost20", "cost40")}
    for key, v in over.items():
        cost, name = key.split("__")
        out[cost][name] = v
    return out


def _judge(**over):
    df = _diffs(**over)
    sm = {
        cost: {"hold": {"cagr": 0.0, "mdd": 0.0, "weight": 1.0},
               "fixed": {"cagr": 0.0, "mdd": 0.0, "weight": 0.9},
               "signal": {"cagr": 0.0, "mdd": 0.0, "weight": 0.9}}
        for cost in df
    }  # fmt: skip
    for cost, x in df.items():
        sm[cost]["hold"]["mdd"] = 0.3
        sm[cost]["signal"]["mdd"] = 0.3 - x["mdd_gain_hold"]
        sm[cost]["fixed"]["mdd"] = sm[cost]["signal"]["mdd"] + x["mdd_gain_fix"]
        sm[cost]["signal"]["cagr"] = 0.05
        sm[cost]["hold"]["cagr"] = 0.05 - x["cagr_hold"]
        sm[cost]["fixed"]["cagr"] = 0.05 - x["cagr_fix"]
        sm[cost]["signal"]["weight"] = 0.9 + x["expo"]
    dd, cd = ST.judge_conds(sm)
    return ST.judge([], 1, cd, dd), cd


def test_judge_candidate_and_order():
    j, _ = _judge()
    assert j["code"] == "CANDIDATE" and j["why"] == []
    j, _ = _judge(cost20__mdd_gain_fix=0.02)
    assert j["code"] == "NOT_OBSERVED" and j["why"] == ["t1"]
    j, _ = _judge(cost20__cagr_hold=-0.02, cost20__cagr_fix=-0.006)
    assert j["code"] == "NOT_OBSERVED" and j["why"] == ["t2", "t3"]
    j, _ = _judge(cost20__expo=0.06)
    assert j["code"] == "RETRO" and j["why"] == ["t5"]
    j, _ = _judge(cost20__expo=-0.06)
    assert j["code"] == "RETRO" and j["why"] == ["t5"]  # 양방향(M10)
    j, _ = _judge(cost40__cagr_fix=-0.006)
    assert j["code"] == "RETRO" and j["why"] == ["cost40:t2"]
    j, _ = _judge(cost0__mdd_gain_fix=-0.5)
    assert j["code"] == "CANDIDATE"  # 0bp 는 판정에 쓰지 않음(M5)


def test_judge_t4_strict_and_ties():
    j, cd = _judge(cost20__mdd_gain_hold=0.0)
    assert cd["cost20"]["t4"] is False and j["why"] == ["t4"]
    j, cd = _judge(cost20__mdd_gain_fix=0.03)
    assert cd["cost20"]["t1"] is True  # 같으면 충족(반올림 전 값)


def test_judge_undecidable_first():
    assert ST.judge(["결측"], 3, None, None)["code"] == "UNDECIDABLE"
    j = ST.judge([], 0, {}, {})
    assert j["code"] == "UNDECIDABLE" and j["why"] == ["no_complete_case"]


def test_verify_side_judge_matches():
    for over in (
        {},
        {"cost20__mdd_gain_fix": 0.02},
        {"cost20__expo": 0.06},
        {"cost40__cagr_hold": -0.03},
    ):
        j, cd = _judge(**over)
        assert VS._judge([], 1, cd, _diffs(**over)) == j


# ── 실행 계산(합성) ─────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def full():
    line = FX.make_line(
        FX.PATH,
        opn=[x * (1.003 if i % 3 else 0.997) for i, x in enumerate(FX.wiggle(FX.PATH))],
    )
    return line, ST.compute(line, ST.prep(line)["w_fix"])


def test_compute_paths_and_trades(full):
    line, out = full
    c0 = len(FX.PREP)
    cal = D.calendar(line.dates, c0)
    sm = out["summary"]["cost20"]
    assert sm["hold"]["trades"] == 0 and sm["hold"]["weight"] == 1.0
    assert sm["fixed"]["trades"] == cal["months"]
    fx = out["curve"]["cost20"]["fixed"]["fills"]
    assert [f[0] for f in fx] == cal["month_firsts"]
    sg = out["curve"]["cost20"]["signal"]["fills"]
    assert [f[1] for f in sg] == [0.5, 0.75, 0.5, 1.0, 0.5, 1.0, 0.5]
    assert out["inherit"] == {
        "target": 1.0,
        "traded": False,
        "signal_at_first_open": False,
    }
    for cost in ("cost0", "cost20", "cost40"):
        for p in ("hold", "fixed", "signal"):
            assert len(out["curve"][cost][p]["values"]) == len(line.dates) - c0
    w20 = out["summary"]["cost20"]["signal"]["weight"]
    assert abs(out["summary"]["cost40"]["signal"]["weight"] - w20) < 1e-12


def test_compute_cases_complete_and_change(full):
    line, out = full
    c0 = len(FX.PREP)
    a, b, c = out["cases"]
    assert (
        out["complete"] == 2 and a["complete"] and b["complete"] and not c["complete"]
    )
    assert a["over60"] and a["days_to_confirm"] == 86 and a["status"] == "back"
    assert c["status"] == "open" and c["confirm"] is None
    vals = out["curve"]["cost20"]["signal"]["values"]
    s = line.dates.index(c["s"])
    assert c["change"]["signal"] == pytest.approx(vals[-1] / vals[s - c0] - 1)
    hold = out["curve"]["cost20"]["hold"]["values"]
    sb, fb = line.dates.index(b["s"]), line.dates.index(b["fills"][-1][2])
    want = (line.O[fb] / line.O[c0]) / hold[sb - c0] - 1
    assert b["change"]["hold"] == pytest.approx(want)


def test_compute_tables(full):
    line, out = full
    assert [y["year"] for y in out["years"]["hold"]] == ["2021", "2022"]
    assert [w["path"] for w in out["windows"]] == ["hold", "fixed", "signal"]
    for w in out["windows"]:
        assert w["change"][w["path"]] == pytest.approx(-w["mdd"])


def test_missing_close_makes_undecidable():
    line = FX.make_line(FX.PATH)
    c0 = len(FX.PREP)
    line.I[c0 + 30] = math.nan
    out = ST.compute(line, ST.prep(line)["w_fix"])
    assert out["summary"] is None and out["judge"]["code"] == "UNDECIDABLE"
    assert "종가" in out["missing"][0]
    assert out["cases"] and all(c["change"] is None for c in out["cases"])


def test_missing_open_only_on_fill_day_matters():
    line = FX.make_line(FX.PATH)
    c0 = len(FX.PREP)
    mf = D.month_firsts(line.dates, c0, len(line.dates) - 1)
    off = next(
        t for t in range(c0 + 1, len(line.dates)) if t not in mf and t > c0 + 200
    )
    line.ok[off] = False
    out = ST.compute(line, ST.prep(line)["w_fix"])
    assert out["missing"] == []
    line.ok[mf[3]] = False
    out = ST.compute(line, ST.prep(line)["w_fix"])
    assert out["judge"]["code"] == "UNDECIDABLE" and "시가" in out["missing"][0]


def test_prep_missing_gives_no_w_fix():
    line = FX.make_line(FX.PATH)
    line.I[100] = math.nan
    p = ST.prep(line)
    assert p["w_fix"] is None and "준비 구간" in p["reason"]
    out = ST.compute(line, p["w_fix"])
    assert out["judge"]["code"] == "UNDECIDABLE"
    assert out["missing"][0].startswith("준비 구간 고정 비중")


def test_verify_side_matches_run_side(full):
    """검산 쪽 다시 계산(사건 찾기 · numpy)이 실행 쪽과 같은 값(허용차 1e-12)."""
    line, out = full
    L = {"d": line.dates, "k": line.k, "kv": line.kv, "I": line.I, "O": line.O, "row": line.row,
         "ok": line.ok, "seg": line.seg, "check": {}}  # fmt: skip
    cnt = VS.counts(L)
    assert cnt["prep"]["w_fix"] == pytest.approx(ST.prep(line)["w_fix"], abs=1e-12)
    part = VS.run_part(L, ST.prep(line)["w_fix"])
    rep = part["report"]
    assert rep["judge"] == out["judge"] and rep["complete"] == out["complete"]
    for cost in ("cost0", "cost20", "cost40"):
        for p in ("hold", "fixed", "signal"):
            a, b = rep["summary"][cost][p], out["summary"][cost][p]
            assert a["trades"] == b["trades"] and a["peak"] == b["peak"]
            assert a["cagr"] == pytest.approx(b["cagr"], abs=1e-12)
            assert a["mdd"] == pytest.approx(b["mdd"], abs=1e-12)
    assert [c["fills"] for c in rep["cases"]] == [c["fills"] for c in out["cases"]]


# ── 실행 쪽 ↔ 검산 쪽 맞대기(주입 · 경계 경로) ───────────────────────────────


def _L(line):
    return {"d": line.dates, "k": line.k, "kv": line.kv, "I": line.I, "O": line.O,
            "row": line.row, "ok": line.ok, "seg": line.seg, "check": {}}  # fmt: skip


@pytest.mark.parametrize("extra", [0, 5, 12, 19])
def test_prep_matches_verify_side_when_prep_ends_mid_case(extra):
    """준비 구간 끝 무렵 체결(진행 중 사례)까지 고정 비중에 들어간다 — 검산 쪽과 같음."""
    from tests.test_poc7_11_rules import _boundary_line

    line = _boundary_line(extra)
    a, b = ST.prep(line), VS.counts(_L(line))["prep"]
    assert a["trades"] == b["trades"] and a["orders"] == b["orders"]
    assert a["w_fix"] == pytest.approx(b["w_fix"], abs=1e-12)
    assert a["end_state"] == b["end_state"] and a["target_days"] == b["target_days"]


def _inj(n=100, true=(), pts=None):
    from app.drawdown_allocation import verify_calc as VC
    from app.drawdown_allocation import rules as R

    k = [200000] * n
    for t, v in (pts or {}).items():
        for x in range(t, n):
            k[x] = v
    on = [None if t < 59 else (t in true) for t in range(n)]
    rp = R.replay(k, on=on)
    cs = VC.cases(k, on)
    run = [(o["kind"], o["signal"], o["target"]) for o in rp["orders"]]
    ver = [(o["kind"], o["signal"], o["target"]) for o in VC.orders(cs)]
    return run, ver, rp["cases"], cs


@pytest.mark.parametrize(
    "true, pts",
    [
        ((60, 66), {60: 180000, 65: 198000}),  # 체결일 종가 전환 → 새 사례
        (
            (60, 65),
            {60: 180000, 65: 198000},
        ),  # 방어 사건 날 확인 · 조기 보류 → 다음 날 확인
        (
            (60, 66),
            {60: 180000, 63: 189000, 70: 198000},
        ),  # 조기 상태 방어 사건 → 75% 유지
        (
            (60, 66),
            {60: 180000, 63: 189000, 66: 170000, 70: 187000},
        ),  # 무효화 + 방어 사건
        (tuple(range(60, 100)), {60: 180000, 63: 189000}),  # 계속 충족 = 복귀 막지 않음
        ((60, 61, 62), {60: 180000}),  # 연속 충족(사건 하나)
    ],
)
def test_verify_side_state_machine_matches_on_injected_paths(true, pts):
    run, ver, rc, vc = _inj(true=true, pts=pts)
    assert run == ver
    assert [(c["events"], c["held"]) for c in rc] == [
        (c["events"], c["held"]) for c in vc
    ]


# ── 공식 실행 전 반박 검토 반영(퇴화 체결 · T4 경계 · M9 첫 시가 · 승계 표기 · 하루 구간 · 미래값) ──


def test_degenerate_month_first_trade_is_reconciled():
    """이웃 월초 시가가 같으면 비중 = 목표 정확히 — 두 구현의 거래 여부가 갈려도 검산이 실행 값으로 맞춘다."""
    line = FX.make_line(FX.PATH)
    c0 = len(FX.PREP)
    mf = D.month_firsts(line.dates, c0, len(line.dates) - 1)
    for a, b in zip(mf[3:7], mf[4:8]):
        line.O[b] = line.O[a]
    w = ST.prep(line)["w_fix"]
    out = ST.compute(line, w)
    part = VS.run_part(_L(line), w)
    assert any(
        part["tiny"][c]["fixed"] for c in part["tiny"]
    )  # 퇴화 체결이 실제로 있음
    run_rows = {"dates": line.dates[c0:], "curve": out["curve"]}
    notes = VS.reconcile(run_rows, part)
    assert notes and all(n.startswith("퇴화 체결") for n in notes)
    for cost in ("cost0", "cost20", "cost40"):
        mine = part["rows"]["curve"][cost]["fixed"]["fills"]
        theirs = out["curve"][cost]["fixed"]["fills"]
        assert [f[4] for f in mine] == [f[4] for f in theirs]
        assert part["report"]["summary"][cost]["fixed"]["trades"] == (
            out["summary"][cost]["fixed"]["trades"]
        )


def test_t4_float_noise_is_flagged_as_boundary():
    df = _diffs(cost20__mdd_gain_hold=1.1e-16, cost40__mdd_gain_hold=-1.1e-16)
    bd = ST._boundary(df)
    assert "cost20:t4" in bd and "cost40:t4" in bd
    j, cd = _judge(cost20__mdd_gain_hold=1.1e-16)
    assert cd["cost20"]["t4"] is True  # 판정 = 반올림 전 값 그대로(판정 §3)
    assert "cost20:t4" in j["boundary"]  # 그 대신 '경계 근접'으로 드러냄


def _orders(*rows):
    return [
        {"kind": k, "signal": s, "fill": s + 1, "target": w, "case": 0}
        for k, s, w in rows
    ]


@pytest.mark.parametrize(
    "rows, want",
    [
        ((("defense", 99, 0.5), ("confirm", 105, 1.0)), True),  # 마지막 준비일 새 사례
        ((("defense", 90, 0.5), ("early", 95, 0.75), ("invalid", 99, 0.5), ("confirm", 105, 1.0)),
         False),  # 마지막 준비일 무효화 = 첫 시가 조정(세지 않음)
        ((("defense", 90, 0.5), ("confirm", 105, 1.0)), False),  # 단순 승계
        ((("defense", 90, 0.5), ("early", 95, 0.75), ("invalid", 102, 0.5), ("confirm", 105, 1.0)),
         True),  # 확인 구간 안 무효화 감축
        ((("defense", 101, 0.5), ("confirm", 110, 1.0)), True),
        ((("defense", 101, 0.5),), False),  # 복귀 없음
        ((("defense", 101, 0.5), ("confirm", 119, 1.0)), False),  # 복귀 체결이 축 밖(hi = 119)
    ],
)  # fmt: skip
def test_m9_first_open_counts_only_new_defense(rows, want):
    assert ST._complete(_orders(*rows), 0, 100, 119) is want


def _crafted(line, c0, kind):
    """사례표 손 구성(실행 쪽 rp · 검산 쪽 cs/od) — 마지막 준비일 확인 · 경계 진행 중 사례."""
    early = invalid = None
    if kind == "inherit":
        rows = (("defense", c0 - 10, 0.5), ("confirm", c0 - 1, 1.0))
        conf = c0 - 1
    elif kind == "carry_open":
        rows = (("defense", c0 - 10, 0.5),)
        conf = None
    elif kind == "invalid_c0":
        rows = (("defense", c0 - 10, 0.5), ("early", c0 - 5, 0.75), ("invalid", c0 - 1, 0.5),
                ("confirm", c0 + 5, 1.0))  # fmt: skip
        conf, early, invalid = c0 + 5, c0 - 5, c0 - 1
    else:
        rows = (("defense", c0 - 10, 0.5), ("confirm", c0 + 5, 1.0))
        conf = c0 + 5
    od = _orders(*rows)
    base = {"s": c0 - 10, "early": early, "invalid": invalid, "confirm": conf, "events": [],
            "held": [], "peak_day": c0 - 20, "low_day": c0 - 10}  # fmt: skip
    rp = {"cases": [dict(base, peak=line.k[c0 - 20])], "orders": od}
    return rp, [dict(base)], od


@pytest.mark.parametrize("kind", ["inherit", "carry", "carry_open", "invalid_c0"])
def test_case_table_inheritance_notation(kind):
    from app.drawdown_allocation import report as RP
    from app.drawdown_allocation import verify_calc as VC
    from app.drawdown_allocation import verify_md as VM

    line = FX.make_line(FX.PATH)
    c0 = len(FX.PREP)
    rp, cs, od = _crafted(line, c0, kind)
    run = ST.case_rows(line, rp, c0, None)
    ver = VS._case_rows(
        _L(line), cs, od, VC.defense(line.k), c0, len(line.dates) - 1, None
    )
    assert run == ver
    fills = run[0]["fills"]
    if kind == "inherit":
        assert fills[-1] == [
            "confirm",
            line.dates[c0 - 1],
            line.dates[c0],
            1.0,
            "inherit",
        ]
        assert "승계 체결(거래 없음)" in RP._fills(fills) == VM.fills(fills)
        assert run[0]["complete"] is False
    elif kind in ("carry", "carry_open"):
        assert fills[1] == ["carry", None, line.dates[c0], 0.5, "span"]
        assert run[0]["status"] == ("back" if kind == "carry" else "open")
        assert "첫 시가 승계 조정 — →" in RP._fills(fills) == VM.fills(fills)
    else:
        assert [f[0] for f in fills] == ["defense", "early", "invalid", "confirm"]
        assert (
            fills[2][4] == "span" and run[0]["complete"] is False
        )  # 첫 시가 무효화 감축 = 세지 않음


def test_one_day_confirm_span_is_check_required():
    from app.drawdown_allocation.protocol import CheckRequired

    with pytest.raises(CheckRequired, match="하루뿐"):
        D.calendar(["2020-12-30", "2021-01-04"], 1)


@pytest.mark.parametrize("cut", [300, 360, 450])
def test_future_prices_do_not_change_past_account(cut):
    """AC2 — t 뒤 코스피 · 069500 가격을 바꿔도 t 까지의 체결 · 계좌 값이 같다."""
    line = FX.make_line(FX.PATH)
    c0 = len(FX.PREP)
    alt = FX.make_line(FX.PATH)
    for t in range(cut + 1, len(line.dates)):
        alt.k[t] = alt.k[t] * 9 // 10
        alt.I[t] *= 1.3
        alt.O[t] *= 0.8
    w = ST.prep(line)["w_fix"]
    a, b = ST.compute(line, w), ST.compute(alt, w)
    n = cut - c0 + 1
    for cost in ("cost0", "cost20", "cost40"):
        for p in ("hold", "fixed", "signal"):
            x, y = a["curve"][cost][p], b["curve"][cost][p]
            assert (
                x["values"][:n] == y["values"][:n]
                and x["weights"][:n] == y["weights"][:n]
            )
            assert [f for f in x["fills"] if f[0] <= line.dates[cut]] == [
                f for f in y["fills"] if f[0] <= line.dates[cut]
            ]
