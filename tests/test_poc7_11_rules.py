"""POC7-11 연속 상태 전이 — 새 사례(M1) · 같은 날 우선순위(판정 §4-1 · 주입) · 60거래일 넘는 승계 · 미래값 불변(AC2)."""

from __future__ import annotations

import pytest

from app.drawdown_allocation import rules as R
from app.drawdown_allocation import study as ST
from tests import _poc7_11_fixture as FX

N = 120


def _flat(n: int = N, v: int = 200000) -> list[int]:
    return [v] * n


def _on(n: int = N, true: tuple = ()) -> list:
    """주입 방어 — 0 ~ 58 판단 없음 · true 위치만 충족."""
    return [None if t < 59 else (t in true) for t in range(n)]


def _kinds(rp: dict) -> list[tuple]:
    return [(o["kind"], o["signal"], o["fill"], o["target"]) for o in rp["orders"]]


def test_no_case_before_first_eligible_and_fill_next_day():
    rp = R.replay(_flat(), on=_on(true=tuple(range(59, 70))))
    assert rp["p0"] == 59
    assert _kinds(rp) == [("defense", 59, 60, 0.5)]  # 판단 없음 → 충족 = 방어 사건
    assert rp["state"] == "DEF" and rp["next_target"] == 0.5


def test_persistent_defense_after_full_fill_opens_no_case():
    on = _on(true=tuple(range(60, 100)))
    rp = R.replay(_flat(), on=on, inject={65: {"confirm": True}})
    assert _kinds(rp) == [("defense", 60, 61, 0.5), ("confirm", 65, 66, 1.0)]
    assert rp["state"] == "FULL"  # 66 ~ 99 계속 충족 = 새 사건 아님(M1)


def test_flip_after_full_fill_opens_new_case():
    on = _on(true=tuple(range(60, 70)) + (75, 76))
    rp = R.replay(_flat(), on=on, inject={65: {"confirm": True}})
    assert [o["kind"] for o in rp["orders"]] == ["defense", "confirm", "defense"]
    assert rp["orders"][2]["signal"] == 75 and len(rp["cases"]) == 2


def test_flip_on_fill_day_close_is_new_case():
    on = _on(
        true=(60, 66)
    )  # 확인 신호일 65 미충족 → 체결일 66 충족(그날 종가 · M1 (a1))
    rp = R.replay(_flat(), on=on, inject={65: {"confirm": True}})
    assert _kinds(rp)[-1] == ("defense", 66, 67, 0.5)


def test_flip_before_fill_day_is_not_new_case():
    on = _on(true=(60, 62))  # 사례 중 방어 사건(62) — 새 사례 아님
    rp = R.replay(_flat(), on=on, inject={65: {"confirm": True}})
    assert [o["kind"] for o in rp["orders"]] == ["defense", "confirm"]
    assert rp["cases"][0]["events"] == [62]


def test_recovery_on_s_day_ignored():
    rp = R.replay(
        _flat(), on=_on(true=(60,)), inject={60: {"confirm": True, "early": True}}
    )
    assert _kinds(rp) == [("defense", 60, 61, 0.5)]


def test_event_day_holds_recovery_and_records_it():
    """판정 §4-1 — 사례 중 새 방어 사건 날의 회복 신호는 보류 · 다음 날 다시 본다."""
    on = _on(true=(60, 64))
    inj = {64: {"confirm": True}, 65: {"confirm": True}}
    rp = R.replay(_flat(), on=on, inject=inj)
    assert rp["cases"][0]["held"] == [64] and rp["cases"][0]["confirm"] == 65
    inj = {64: {"early": True}}
    rp = R.replay(_flat(), on=on, inject=inj)
    assert rp["cases"][0]["held"] == [64] and rp["cases"][0]["early"] is None


def test_event_in_early_state_keeps_75_without_trade():
    on = _on(true=(60, 66))
    rp = R.replay(_flat(), on=on, inject={63: {"early": True}})
    assert _kinds(rp) == [("defense", 60, 61, 0.5), ("early", 63, 64, 0.75)]
    assert rp["state"] == "EARLY" and rp["cases"][0]["events"] == [66]


def test_persistent_defense_does_not_block_recovery():
    on = _on(true=tuple(range(60, 100)))  # 계속 충족 = 새 사건 아님(판정 §4-1)
    rp = R.replay(_flat(), on=on, inject={70: {"early": True}})
    assert ("early", 70, 71, 0.75) in _kinds(rp)


def test_invalid_beats_confirm_and_event_same_day():
    k = _flat()
    k[66] = 190000  # 조기 신호일 L = 200000 아래 → 무효화
    on = _on(true=(60, 66))
    rp = R.replay(k, on=on, inject={63: {"early": True}, 66: {"confirm": True}})
    assert _kinds(rp)[-1] == ("invalid", 66, 67, 0.5)
    assert rp["cases"][0]["held"] == [] and rp["cases"][0]["events"] == [66]


def test_early_and_confirm_same_day_goes_full():
    rp = R.replay(
        _flat(), on=_on(true=(60,)), inject={63: {"early": True, "confirm": True}}
    )
    assert _kinds(rp)[-1] == ("confirm", 63, 64, 1.0)


def test_early_only_once_per_case():
    k = _flat()
    k[66] = 190000
    on = _on(true=(60,))
    inj = {63: {"early": True}, 68: {"early": True}}
    rp = R.replay(k, on=on, inject=inj)
    assert [o["kind"] for o in rp["orders"]] == ["defense", "early", "invalid"]


def test_last_day_signal_has_no_fill():
    rp = R.replay(_flat(), on=_on(true=(60,)), inject={N - 1: {"confirm": True}})
    o = rp["orders"][-1]
    assert o["kind"] == "confirm" and o["fill"] == N
    assert R.target_at(rp["orders"], N - 1) == 0.5


def test_real_path_continues_past_60_days():
    k = FX.cents(FX.PATH)
    rp = R.replay(k)
    c0 = len(FX.PREP)
    a = next(c for c in rp["cases"] if c["s"] >= c0)
    assert a["early"] is not None and a["invalid"] is not None
    assert a["confirm"] - a["s"] == 86 and a["invalid"] - a["s"] < 60
    b = rp["cases"][2]
    assert b["confirm"] - b["s"] == 2  # 조기 · 확인 같은 날 → 확인
    assert [o["kind"] for o in rp["orders"] if o["case"] == 2] == ["defense", "confirm"]
    assert rp["cases"][-1]["confirm"] is None and rp["state"] == "DEF"
    assert all(c["held"] == [] for c in rp["cases"])  # 실제 신호 규칙에서는 겹치지 않음


@pytest.mark.parametrize("t", [100, 270, 300, 356, 400, 500])
def test_future_values_do_not_change_past(t):
    k = FX.cents(FX.PATH)
    full = [o for o in R.replay(k)["orders"] if o["signal"] <= t]
    cut = R.replay(k[: t + 1])["orders"]
    assert [(o["kind"], o["signal"], o["target"]) for o in full] == [
        (o["kind"], o["signal"], o["target"]) for o in cut
    ]


def test_target_at_and_held_targets():
    orders = [{"fill": 3, "target": 0.5}, {"fill": 5, "target": 1.0}]
    assert [R.target_at(orders, p) for p in (2, 3, 4, 5, 6)] == [
        1.0,
        0.5,
        0.5,
        1.0,
        1.0,
    ]
    assert R.held_targets(orders, 2, 5) == [1.0, 0.5, 0.5, 1.0]


# ── 준비 구간 · 승계(AC1 · AC2) ─────────────────────────────────────────────


def test_prep_unchanged_by_confirm_span_values():
    base = FX.make_line(FX.PATH)
    c0 = len(FX.PREP)
    alt_k = FX.PREP + [x * 0.7 for x in FX.CONFIRM]
    alt = FX.make_line(alt_k, etf=FX.wiggle(FX.PREP) + [3.0] * len(FX.CONFIRM))
    alt.O = alt.O[:c0] + [9.0] * len(FX.CONFIRM)  # noqa: E741
    assert ST.prep(alt) == ST.prep(base)
    p = ST.prep(base)
    assert 0.9 < p["w_fix"] < 1.0 and p["trades"] == 3 and p["first_open_target"] == 1.0


def test_prep_w_fix_same_for_all_costs():
    from app.drawdown_allocation import account as A

    line = FX.make_line(FX.PATH)
    c0 = len(FX.PREP)
    rp = R.replay(line.k[:c0])
    plan = {o["fill"]: o["target"] for o in rp["orders"] if o["fill"] < c0}
    got = [
        A.mean(
            A.simulate(line.I, line.O, rp["p0"], c0 - 1, plan, c, "close")["weights"]
        )
        for c in (0.0, 0.002, 0.004)
    ]
    assert max(got) - min(got) < 1e-12


def _boundary_line(extra_prep_days: int = 0):
    """준비 구간 끝에 진행 중인 사례 — 2020 년 마지막 주에 급락 · 2021 년에 회복."""
    prep = FX.legs(2000.0, (69, 2000.0), (170 + extra_prep_days, 2000.0))
    drop = FX.legs(prep[-1], (21 - extra_prep_days, 1760.0))[1:]
    tail = FX.legs(1760.0, (5, 1940.0), (60, 1940.0))[1:]
    return FX.make_line(prep + drop + tail)


def test_inherited_case_trades_at_first_open_with_cost():
    line = _boundary_line()
    c0 = next(i for i, d in enumerate(line.dates) if d >= "2021-01-01")
    p = ST.prep(line)
    assert p["end_state"] == "DEF" and p["first_open_target"] == 0.5
    out = ST.compute(line, p["w_fix"])
    assert out["inherit"] == {
        "target": 0.5,
        "traded": True,
        "signal_at_first_open": False,
    }
    fills = out["curve"]["cost20"]["signal"]["fills"]
    assert fills[0][0] == line.dates[c0] and fills[0][1] == 0.5 and fills[0][3] > 0
    case = out["cases"][0]
    assert case["carried"] and case["status"] == "back"
    assert case["complete"] is False  # 첫 시가 단순 승계 감축은 세지 않음(M9)
    assert out["judge"]["code"] == "UNDECIDABLE" and out["complete"] == 0


def test_new_case_on_last_prep_day_counts_as_complete():
    for extra in range(0, 20):
        line = _boundary_line(extra)
        c0 = next(i for i, d in enumerate(line.dates) if d >= "2021-01-01")
        rp = R.replay(line.k)
        if rp["cases"] and rp["cases"][0]["s"] == c0 - 1:
            break
    else:
        raise AssertionError(
            "합성 경로에서 마지막 준비일 사례를 만들지 못함(고정물 확인)"
        )
    out = ST.compute(line, ST.prep(line)["w_fix"])
    assert out["inherit"]["signal_at_first_open"] is True and out["inherit"]["traded"]
    assert out["cases"][0]["carried"] and out["cases"][0]["complete"] is True
