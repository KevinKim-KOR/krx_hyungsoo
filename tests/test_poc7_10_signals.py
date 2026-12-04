"""POC7-10 신호 · 사례 · 묶음 · 상태 전이 · 우선순위(주입) · 시간 순서(PLAN §3-1 ~ §3-3 · 판정 M3 ~ M10 · M16 · M17)."""

from __future__ import annotations

import pytest

from app.drawdown_reentry import signals as SG
from app.drawdown_reentry.protocol import HORIZON, W_DEF, W_EARLY, W_FULL
from tests import _poc7_10_fixture as FX

K = FX.cents(FX.CASE_PATH)


def _flat(n: int, v: int = 200000) -> list[int]:
    return [v] * n


# ── 방어 · 사례 ─────────────────────────────────────────────────────────────


def test_peaks_window_includes_today_and_needs_60():
    k = list(range(1, 101))
    pk = SG.peaks(k)
    assert pk[58] is None and pk[59] == 60 and pk[99] == 100
    k2 = [5] * 59 + [9] + [1] * 70
    assert SG.peaks(k2)[118] == 9 and SG.peaks(k2)[119] == 1  # 60개 창을 벗어남


def test_defense_boundary_equal_counts():
    k = _flat(60) + [180000]  # 정확히 −10%
    assert SG.defense(k)[60] is True
    assert SG.defense(_flat(60) + [180001])[60] is False
    assert SG.defense(_flat(59))[58] is None


def test_starts_fresh_entry_and_no_overlap():
    on = (
        [None] * 3
        + [True, True, False, True]
        + [False] * 60
        + [True]
        + [False] * 5
        + [True]
    )
    ss = SG.starts(on, horizon=60)
    assert ss[0] == 3  # 전날 None = 미충족
    # 6 은 사례 안(3 + 60 이내) · 67 은 앞 사례 끝(63) 뒤 새 진입
    assert ss == [3, 67]
    assert SG.starts([True, True, True], horizon=1) == [0]  # 켜진 채면 새 진입 아님


def test_alerts_counted_inside_case_only():
    on = [False, True, False, True, True, False, True, False]
    assert SG.alerts(on, 1, 6) == 2  # 3 · 6
    assert SG.alerts(on, 1, 5) == 1


def test_peak_day_earliest_on_tie_and_episode_chain():
    k = [1] * 10 + [9] + [1] * 5 + [9] + [1] * 60
    assert SG.peak_day(k, 70) == 16  # 창 [11, 70] 안 · 16 하나
    assert SG.peak_day(k, 69) == 10  # 창 [10, 69] · 같은 9 둘 → 앞날
    # 묶음: 기준 고점일이 앞 사례 [S, S+60] 안이면 잇는다 · 경계 포함
    k2 = [100] * 200
    k2[90] = 120  # 사례 0(S=30)의 [30, 90] 끝날에 고점
    assert SG.episodes(k2, [30, 120], horizon=60) == [1, 1]
    k2[90], k2[91] = 100, 120  # 끝 하루 뒤
    assert SG.episodes(k2, [30, 121], horizon=60) == [1, 2]


def test_case_path_has_five_cases_and_classes():
    on = SG.defense(K)
    ss = SG.starts(on)
    assert len(ss) == 5
    got = [SG.decide(K, s, s + HORIZON)["class"] for s in ss]
    assert got == ["early_confirm", "early_invalid", "early_open", "same_day", "none"]
    assert SG.episodes(K, ss) == [1, 2, 3, 4, 5]


# ── 상태 전이 ───────────────────────────────────────────────────────────────


def _case(i: int) -> tuple[int, dict]:
    s = SG.starts(SG.defense(K))[i]
    return s, SG.decide(K, s, s + HORIZON)


def test_early_then_confirm_trades_next_open():
    s, w = _case(0)
    lg = w["log"]
    assert w["trades_a"] == [(s + 1, W_DEF), (lg["confirm_a"] + 1, W_FULL)]
    assert w["trades_b"] == [
        (s + 1, W_DEF),
        (lg["early"] + 1, W_EARLY),
        (lg["confirm_b"] + 1, W_FULL),
    ]
    assert lg["early"] < lg["confirm_a"] == lg["confirm_b"]
    assert w["split"] is True and lg["invalid"] is None


def test_invalid_returns_to_defense_then_waits_confirm():
    s, w = _case(1)
    lg = w["log"]
    assert lg["early"] < lg["invalid"] < lg["confirm_b"]
    assert [x for _, x in w["trades_b"]] == [W_DEF, W_EARLY, W_DEF, W_FULL]
    assert K[lg["invalid"]] < w["l_e"]  # 엄밀히 아래
    # 무효화 뒤에는 조기 복귀를 다시 하지 않는다
    assert sum(1 for _, x in w["trades_b"] if x == W_EARLY) == 1


def test_open_same_day_none():
    _, w3 = _case(2)
    assert w3["class"] == "early_open" and w3["log"]["confirm_a"] is None
    assert w3["trades_a"] == w3["trades_a"][:1]  # A 는 끝까지 50%
    _, w4 = _case(3)
    assert w4["class"] == "same_day" and w4["split"] is False
    assert w4["trades_a"] == w4["trades_b"]
    _, w5 = _case(4)
    assert w5["class"] == "none" and len(w5["trades_b"]) == 1


def test_low_day_earliest_min_until_confirm():
    s, w = _case(1)
    end = w["log"]["confirm_a"]
    m = min(K[s : end + 1])  # noqa: E203
    assert w["low_day"] == K.index(m, s)


def test_signal_on_e_is_recorded_without_trade():
    k = _flat(60) + [179000] * 3 + [190000]  # S = 60 · 사흘째 +6.1%(조기)
    s = 60
    w = SG.decide(k, s, s + 3)  # E = 63 에 조기 신호
    assert w["log"]["early"] == 63 and w["class"] == "early_on_e"
    assert w["trades_b"] == [(61, W_DEF)] and w["split"] is False
    k2 = _flat(60) + [179000, 188000, 179000, 178000]  # 조기 61 · E = 63 에 저점 이탈
    w2 = SG.decide(k2, 60, 63)
    assert w2["log"]["invalid"] == 63 and w2["class"] == "early_open"
    assert [x for _, x in w2["trades_b"]] == [W_DEF, W_EARLY]


def test_defense_still_on_does_not_block_recovery():
    # 저점 +5% 반등 시점에도 고점 대비 −10% 아래(방어 조건 켜짐) — 회복 신호는 그대로(M16)
    k = _flat(60) + [170000, 160000, 168000]
    assert SG.defense(k)[62] is True
    w = SG.decide(k, 60, 62)
    assert w["log"]["early"] == 62


def test_boundaries_equal_counts_for_early_and_confirm():
    k = _flat(60) + [180000, 189000]  # 정확히 +5%
    low = SG.lows(k, 60, 61)
    early, conf = SG.recovery(k, low, 60, 61)
    assert early[61] is True and conf[61] is False
    k2 = _flat(60) + [180000, 198000]  # 정확히 +10%
    e2, c2 = SG.recovery(k2, SG.lows(k2, 60, 61), 60, 61)
    assert c2[61] is True
    k3 = _flat(60) + [180000, 188999]
    e3, _ = SG.recovery(k3, SG.lows(k3, 60, 61), 60, 61)
    assert e3[61] is False


# ── 우선순위(주입 · 실제 저점 규칙에서는 생기지 않음) ─────────────────────────


def test_priority_invalid_beats_confirm_for_b_only():
    k = [100, 100, 90, 120]
    low = {0: 100, 1: 100, 2: 90, 3: 90}
    early = {1: True, 2: False, 3: False}
    conf = {1: False, 2: True, 3: False}  # 주입: 무효화 날(2)에 확인 신호
    w = SG.walk(k, low, 0, 3, early, conf)
    assert w["log"]["invalid"] == 2 and w["log"]["confirm_b"] is None
    assert w["log"]["confirm_a"] == 2  # A 는 무효화와 무관
    assert [x for _, x in w["trades_b"]] == [W_DEF, W_EARLY, W_DEF]


def test_priority_confirm_beats_early_and_confirm_only_label():
    k = [100, 100, 100]
    low = {0: 100, 1: 100, 2: 100}
    w = SG.walk(k, low, 0, 2, {1: True, 2: False}, {1: True, 2: False})
    assert w["class"] == "same_day" and w["log"]["early"] is None
    w2 = SG.walk(k, low, 0, 2, {1: False, 2: False}, {1: True, 2: False})
    assert w2["class"] == "confirm_only"


def test_s_day_is_defense_event_and_recovery_not_seen():
    k = [100, 100, 100]
    low = {0: 100, 1: 100, 2: 100}
    w = SG.walk(k, low, 0, 2, {1: False, 2: False}, {1: False, 2: False})
    assert w["trades_a"][0] == (1, W_DEF) and w["trades_b"][0] == (1, W_DEF)


# ── 사후 분류 · 시간 순서 ─────────────────────────────────────────────────────


def test_posthoc_precedence():
    k = [100, 90, 101, 80]
    assert SG.posthoc(k, 100, 0, 3) == "peak"  # 닿았다가 S 아래로 끝나도 첫 분류
    assert SG.posthoc([100, 90, 99, 100], 120, 0, 3) == "flat_up"
    assert SG.posthoc([100, 90, 99, 99], 120, 0, 3) == "down"


@pytest.mark.parametrize("cut", [100, 225, 300, 400, 520])
def test_future_change_does_not_change_past_decisions(cut):
    k2 = K[:cut] + [x * 3 // 2 for x in K[cut:]]
    on1, on2 = SG.defense(K), SG.defense(k2)
    assert on1[:cut] == on2[:cut]
    s1 = [s for s in SG.starts(on1) if s < cut]
    s2 = [s for s in SG.starts(on2) if s < cut]
    assert s1 == s2
    for s in s1:
        e = s + HORIZON
        w1, w2 = SG.decide(K, s, e), SG.decide(k2, s, e)
        past = [(t, x) for t, x in w1["trades_b"] if t - 1 < cut]
        assert past == [(t, x) for t, x in w2["trades_b"] if t - 1 < cut]
        for key, v in w1["log"].items():
            if v is not None and v < cut:
                assert w2["log"][key] == v


def test_case_boundary_flip_on_e_ignored_and_after_e_opens():
    on = [False] * 5 + [True] + [False] * 59 + [True]
    assert SG.starts(on, horizon=60) == [5]  # S + 60 = E 날 새 경보 = 같은 사례
    on2 = [False] * 5 + [True] + [False] * 60 + [True]
    assert SG.starts(on2, horizon=60) == [5, 66]


def test_confirm_on_e_records_without_trade():
    k = _flat(60) + [179000, 188000, 188000, 196900]
    w = SG.decide(k, 60, 63)
    assert w["log"]["confirm_a"] == 63 and w["trades_a"] == [(61, W_DEF)]
    assert [x for _, x in w["trades_b"]] == [W_DEF, W_EARLY]
    assert w["class"] == "early_open"


def test_low_day_window_stops_at_confirm_signal():
    k = _flat(60) + [179000, 188000, 197000, 170000, 170000]
    w = SG.decide(k, 60, 64)
    assert w["log"]["confirm_a"] == 62 and w["low_day"] == 60


def test_posthoc_exact_touch_counts():
    assert SG.posthoc([100, 90, 100, 80], 100, 0, 3) == "peak"


@pytest.mark.parametrize("cut", list(range(70, 700, 37)))
@pytest.mark.parametrize("down", [False, True])
def test_future_change_up_or_down_keeps_past_signals_and_values(cut, down):
    from app.drawdown_reentry import paths as PA

    k2 = K[:cut] + [(x // 2 if down else x * 3 // 2) for x in K[cut:]]
    px = [x * 5.0 for x in FX.CASE_PATH]
    px2 = px[:cut] + [x * (0.6 if down else 1.4) for x in px[cut:]]
    s1 = [s for s in SG.starts(SG.defense(K)) if s < cut]
    assert s1 == [s for s in SG.starts(SG.defense(k2)) if s < cut]
    for s in s1:
        e = s + HORIZON
        w1, w2 = SG.decide(K, s, e), SG.decide(k2, s, e)
        for key, v in w1["log"].items():
            if v is not None and v < cut:
                assert w2["log"][key] == v
        t1 = [(t, x) for t, x in w1["trades_b"] if t - 1 < cut]
        assert t1 == [(t, x) for t, x in w2["trades_b"] if t - 1 < cut]
        v1 = PA.simulate(t1, s, e, px, px, 0.002)["values"]
        v2 = PA.simulate(t1, s, e, px2, px2, 0.002)["values"]
        n = max(0, min(cut, e + 1) - s)
        assert v1[:n] == v2[:n]
