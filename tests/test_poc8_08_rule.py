"""POC8-08 — 입력 · 배정 · 체결가 연동 일봉 규칙 · 보조 계산.

결과 지표 · 부호 바뀜 · 독립 대조(PLAN §3 · §5 · §10 AC1 ~ AC3)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal as D
from fractions import Fraction as F
from pathlib import Path

import pytest

from app.grid_compare import compare as C
from app.grid_compare import engine as E
from app.grid_compare import metrics as M
from app.grid_compare.settings import (
    SettingError,
    allocate,
    ceil_tick,
    floor_line,
    parse_budget,
    parse_setting,
    steps,
)
from tests import _poc8_08_oracle as OR
from tests._poc8_08_fixture import DESIGN_BARS, have_real, setting

KST = "+09:00"


def S(**kw):
    return parse_setting(setting(**kw))


def bars(rows):
    return [E.Bar(d, *(D(v) for v in x)) for d, *x in rows]


# ---------------------------------------------------------------- AC1 입력 · 배정


@pytest.mark.parametrize(
    "field,value,msg",
    [
        ("gap_pct", "0", "0 보다 크고 100 보다 작게"),
        ("gap_pct", "100", "0 보다 크고 100 보다 작게"),
        ("gap_pct", "5.001", "소수 둘째 자리까지만"),
        ("gap_pct", "abc", "숫자가 아님"),
        ("gap_pct", "1E+30", "숫자가 아님"),
        ("gap_pct", "NaN", "숫자가 아님"),
        ("first_weight", "Infinity", "숫자가 아님"),
        ("levels", "²", "1 ~ 10"),
        ("levels", "٣", "1 ~ 10"),
        ("gap_pct", "", "값이 비어 있음"),
        ("levels", "0", "1 ~ 10"),
        ("levels", "11", "1 ~ 10"),
        ("levels", "2.5", "1 ~ 10"),
        ("first_weight", "0", "0 보다 크게"),
        ("first_weight", "1.234", "소수 둘째 자리까지만"),
        ("entry", "", "첫 진입 방식을 골라 주세요"),
        ("entry", "later", "첫 진입 방식을 골라 주세요"),
    ],
)
def test_setting_field_errors(field, value, msg):
    d = setting()
    d[field] = value
    with pytest.raises(SettingError) as e:
        parse_setting(d, "a_")
    assert e.value.field == "a_" + field and e.value.message == msg


@pytest.mark.parametrize(
    "v,msg",
    [
        ("0", "양의 정수 원"),
        ("-5", "양의 정수 원"),
        ("1.5", "양의 정수 원"),
        ("1E+30", "양의 정수 원"),
        ("٣", "양의 정수 원"),
        ("10000000001", "100억 원 이하"),
        (None, "값이 비어 있음"),
    ],
)
def test_budget_errors(v, msg):
    with pytest.raises(SettingError) as e:
        parse_budget(v)
    assert e.value.message == msg


def test_budget_accepts_commas_and_cap():
    assert parse_budget("1,000,000") == 1_000_000
    assert parse_budget("10000000000") == 10_000_000_000


@pytest.mark.parametrize(
    "budget,w,n,expect",
    [
        (1_000_000, "1", 10, ((100_000,) * 10, 0)),
        (1_000_000, "2", 10, ((181_818,) + (90_909,) * 9, 1)),
        (1_000_000, "1", 1, ((1_000_000,), 0)),
        (1_000_000, "0.5", 10, ((52_631,) + (105_263,) * 9, 2)),
    ],
)
def test_allocation_design_2_2(budget, w, n, expect):
    assert allocate(budget, S(weight=w, levels=str(n))) == expect


def test_ticks_round_on_unrounded_value():
    assert ceil_tick(D("98700")) == 98700 and ceil_tick(D("98700.1")) == 98705
    assert ceil_tick(D("1999.2")) == 2000 and ceil_tick(D("1998.2")) == 1999
    assert floor_line(D("95000")) == 95000 and floor_line(D("94999.9")) == 94995
    assert floor_line(D("0.5")) is None and floor_line(D("-1")) is None


def test_steps_one_share_short_stops_deeper_levels():
    # 100만 원 · w = 0.5 → 1호 52,631원 · J 94,465 → 1주 부족 · 그 뒤 회차 주문 없음(PLAN §10 AC1)
    st = steps(1_000_000, S(weight="0.5"), D(94465))
    assert st["rows"][0]["state"] == "1주 부족"
    assert st["rows"][0]["one_share"] == D(94465) * D("1.002")
    assert all(
        r["state"] == "앞 회차 주문 없음" and r["qty"] == 0 for r in st["rows"][1:]
    )


def test_steps_dip_first_line_and_assumed_chain():
    st = steps(10_000_000, S(levels="3", weight="2", entry="dip"), D(94465))
    assert [r["buy"] for r in st["rows"]] == [D(89740), D(85250), D(80985)]
    assert [r["sell"] for r in st["rows"]] == [94230, 89515, 85035]
    assert st["allocations"] == [5_000_000, 2_500_000, 2_500_000]


# ---------------------------------------------------------------- AC2 · AC3 규칙 · 설계 §5 예시


def design_run(**kw):
    s = S(gap="5", levels="2", **kw)
    return s, E.run(1_000_000, s, D(100000), bars(DESIGN_BARS))


def test_design_example_every_fill_and_close():
    s, r = design_run()
    assert [(d.cash, d.total) for d in r.days] == [
        (D(599200), D(998400)),
        (D(128260), D(977059)),
        (D(627260), D(1026460)),
        (D(627260), D(1026460)),
        (D(153815), D(1007105)),
    ]
    assert [(f.day, f.k, f.side, f.qty, f.px, f.how, f.rebuy) for f in r.fills] == [
        ("D1", 1, "buy", 4, D(100000), E.OPEN_ENTRY, False),
        ("D2", 2, "buy", 5, D(94000), E.OPEN_GAP, False),
        ("D3", 2, "sell", 5, D(100000), E.OPEN_GAP, False),
        ("D5", 2, "buy", 5, D(94500), E.OPEN_GAP, True),
    ]
    assert r.unknown_days == 1 and r.days[3].fill is None
    m = M.summarize_run(r)
    assert (m["realized"], m["unrealized"], m["pnl"]) == (D(28060), D(-20955), D(7105))
    dd = m["drawdown"]
    assert (
        round(dd.pct * 100, 4),
        dd.peak_day,
        dd.trough_day,
        dd.recovered_day,
        dd.recovery_days,
    ) == (D("-2.2941"), None, "D2", "D3", 3)
    assert m["underwater_max"] == 2 and m["end_recovered"]
    assert r.days[1].cash == D(128260) and r.days[1].held == 2
    assert (m["full_days"], m["buys"], m["sells"], m["rebuys"]) == (2, 3, 1, 1)
    assert round(m["avg_holding"] * 100, 2) == D("57.87")


def test_design_example_split_hold_and_aux():
    s = S(gap="5", levels="2")
    b = bars(DESIGN_BARS)
    split = E.run(1_000_000, s, D(100000), b, sell=False)
    h = E.hold(1_000_000, b)
    assert split.final_total == D(981550) and h.totals[-1] == D(951490)
    assert {
        v: E.run(1_000_000, s, D(100000), b, variant=v).final_total for v in C.AUX
    } == {E.LIMIT: D("998342.5"), E.BUY_FIRST: D(1004600), E.SELL_FIRST: D(1047025)}


def test_realized_plus_remaining_equals_pnl_every_day():
    _, r = design_run()
    for d in r.days:
        assert d.realized + d.unrealized == d.total - 1_000_000


def test_split_ledger_equal_until_first_decision_difference():
    """판정 §3 · AC2 — 첫 매도 전에도 갈림: 1호 보유 · 시가 100,000 · 매수선 95,000 · 매도선 105,000 · 두 선 모두 넘음."""
    rows = [
        ("D1", 100000, 100500, 99500, 100000),
        ("D2", 100000, 106000, 94000, 100000),
    ]
    s = S(gap="5", levels="2")
    grid = E.run(1_000_000, s, D(100000), bars(rows))
    split = E.run(1_000_000, s, D(100000), bars(rows), sell=False)

    def ledger(d):
        return (
            d.fill,
            d.notes,
            d.cash,
            d.held,
            d.total,
            d.realized,
            d.unrealized,
            d.buy_line,
        )

    assert ledger(grid.days[0]) == ledger(
        split.days[0]
    )  # 첫 판단 차이 전까지 장부 같음(매도선은 분할에 없음)
    assert grid.days[1].fill is None and any(
        n.kind == E.UNKNOWN for n in grid.days[1].notes
    )
    f = split.days[1].fill
    assert (f.side, f.k, f.px, f.how) == ("buy", 2, D(95000), E.LIMIT_FILL)


def test_full_levels_only_sell_order_lives():
    """N 회차가 다 찬 날 — 매수 주문이 없어 저가가 '있었다면 다음 매수선'을 지나도 매도 한 건(순서 미확인 아님)."""
    rows = [
        ("D1", 100000, 100000, 100000, 100000),
        ("D2", 100000, 106000, 90000, 100000),
    ]
    r = E.run(1_000_000, S(gap="5", levels="1"), D(100000), bars(rows))
    f = r.days[1].fill
    assert (f.side, f.px, f.how) == (
        "sell",
        D(105000),
        E.LIMIT_FILL,
    ) and r.unknown_days == 0


def test_all_sold_resets_reference_and_reapplies_entry_next_day():
    rows = [
        ("D1", 100000, 100000, 100000, 100000),
        ("D2", 100000, 106000, 100000, 103000),
        ("D3", 103000, 104000, 102000, 103000),
    ]
    s = S(gap="5", levels="1", entry="dip")
    r = E.run(
        1_000_000,
        s,
        D(100000),
        [E.Bar("D0", D(94000), D(94000), D(94000), D(94000))] + bars(rows),
    )
    # D0 시가 94,000 < 첫 하락 대기선 95,000 → 시가 체결 · 매도선 98,700
    # D1 시가 100,000 > 98,700 → D1 시가 매도
    sells = [f for f in r.fills if f.side == "sell"]
    assert sells and r.days[[d.bar.day for d in r.days].index(sells[0].day)].held == 0
    assert r.tranches[0].sold
    # 전부 팔린 날 종가가 새 R → 다음 날 매수선 = floor(R × 0.95)
    sold_day = next(d for d in r.days if d.fill is not None and d.fill.side == "sell")
    assert sold_day.buy_line == floor_line(sold_day.bar.close * D("0.95"))


def test_open_entry_repeats_after_full_sell_next_day_not_same_day():
    rows = [
        ("D1", 100000, 100000, 100000, 100000),
        ("D2", 106000, 106000, 106000, 106000),
        ("D3", 106000, 106000, 106000, 106000),
    ]
    r = E.run(1_000_000, S(gap="5", levels="1"), D(100000), bars(rows))
    assert [(f.day, f.side, f.how) for f in r.fills] == [
        ("D1", "buy", E.OPEN_ENTRY),
        ("D2", "sell", E.OPEN_GAP),
        ("D3", "buy", E.OPEN_ENTRY),
    ]


def test_touch_is_not_a_fill_and_wait_note():
    rows = [
        ("D1", 100000, 100000, 100000, 100000),
        ("D2", 100000, 105000, 95000, 100000),
        ("D3", 100000, 101000, 99000, 100000),
    ]
    r = E.run(1_000_000, S(gap="5", levels="2"), D(100000), bars(rows))
    assert r.days[1].fill is None and {n.kind for n in r.days[1].notes} == {E.TOUCH}
    assert r.days[2].fill is None and {n.kind for n in r.days[2].notes} == {E.WAIT}


def test_open_equal_to_line_is_not_a_gap():
    """시가 = 매수선이면 시가 갭이 아니다 — 저가도 선과 같으면 닿음만 · 더 낮으면 지정가 체결."""
    rows = [
        ("D1", 100000, 100000, 100000, 100000),
        ("D2", 95000, 96000, 95000, 95500),
        ("D3", 95000, 96000, 94900, 95500),
    ]
    r = E.run(1_000_000, S(gap="5", levels="2"), D(100000), bars(rows))
    assert r.days[1].fill is None and {n.kind for n in r.days[1].notes} == {E.TOUCH}
    f = r.days[2].fill
    assert (f.px, f.how) == (D(95000), E.LIMIT_FILL)


def test_one_share_short_tranche_no_orders_but_comparison_computes():
    """k 회차가 1주도 못 사면 그 회차 · 더 깊은 회차 주문 0건 · 장부에 '1주 부족 · 필요 금액' · 비교는 계산됨."""
    rows = [("D1", 100000, 100000, 100000, 100000), ("D2", 90000, 90000, 80000, 85000)]
    s = S(
        gap="5", levels="2", weight="3"
    )  # 36만 원 → 1호 270,000 · 2호 90,000 < 95,000 × 1.002 → 2호 1주 부족
    r = E.run(360_000, s, D(100000), bars(rows))
    assert [f.k for f in r.fills] == [1]
    short = [n for n in r.days[1].notes if n.kind == E.SHORT]
    assert short and short[0].k == 2 and short[0].need == D(95000) * D("1.002")
    res = C.compute(360_000, s, s, 100000, [(d, x) for d, *x in rows])
    assert res["rows"]["a_grid"]["buys"] == 1


def test_open_gap_quantity_from_line_price():
    rows = [("D1", 100000, 100000, 100000, 100000), ("D2", 90000, 91000, 89000, 90000)]
    r = E.run(1_000_000, S(gap="5", levels="2"), D(100000), bars(rows))
    f = r.days[1].fill
    assert (f.px, f.qty, f.how) == (
        D(90000),
        int(D(500000) / (D(95000) * D("1.002"))),
        E.OPEN_GAP,
    )


# ---------------------------------------------------------------- 지표


def test_drawdown_tie_first_trough_last_equal_peak_and_unrecovered():
    days = list("abcdef")
    t = [D(x) for x in (100, 110, 99, 110, 99, 105)]
    dd = M.drawdown(days, t, 100)
    assert (dd.peak_day, dd.trough_day) == ("b", "c") and dd.recovered_day == "d"
    dd2 = M.drawdown(days[:3], t[:3], 100)
    assert dd2.recovered_day is None and dd2.elapsed_days == 1  # 고점 b → 끝 c
    assert dd.pct == D(99) / D(110) - 1  # 원금 100 이 아니라 고점 110 대비


def test_drawdown_peak_is_latest_equal_high_before_trough():
    days = list("abcde")
    t = [D(x) for x in (110, 100, 110, 90, 110)]
    dd = M.drawdown(days, t, 100)
    assert (dd.peak_day, dd.trough_day, dd.recovered_day) == ("c", "d", "e")
    assert dd.recovery_days == 2 and dd.pct == D(90) / D(110) - 1
    dd0 = M.drawdown(["a", "b"], [D(100), D(90)], 100)
    assert dd0.peak_day == "a" and dd0.elapsed_days == 1  # 원금과 같은 첫 날 = 고점


def test_no_drawdown_is_not_applicable_cash_row():
    m = M.summarize_cash(["a", "b"], 100)
    assert m["drawdown"].pct == 0 and m["drawdown"].trough_day is None
    assert m["drawdown"].recovery_days is None and m["pnl"] == 0


def test_capacity_values_when_deep_levels_never_bought():
    rows = [
        ("D1", 100000, 100000, 100000, 100000),
        ("D2", 100000, 101000, 99000, 100000),
    ]
    r = E.run(1_000_000, S(gap="5", levels="3"), D(100000), bars(rows))
    m = M.summarize_run(r)
    assert m["never_bought"] == [2, 3] and m["never_bought_alloc"] == 666_666
    assert (
        m["avail_empty"] == D(666_666) and m["full_days"] == 0 and m["full_streak"] == 0
    )


# ---------------------------------------------------------------- Q4 (b) 부호 바뀜


def test_design_example_flip_grid_plus_to_minus_under_limit():
    s = S(gap="5", levels="2")
    res = C.compute(1_000_000, s, s, 100000, [(d, x) for d, *x in DESIGN_BARS])
    rows = {
        (f["kind"], f["key"], f["variant"], f["main"], f["aux"]) for f in res["flips"]
    }
    assert ("row", "a_grid", E.LIMIT, D(7105), D("-1657.5")) in rows


@pytest.mark.parametrize(
    "m,o,flip",
    [
        (1, -1, True),
        (1, 0, True),
        (0, -1, True),
        (-1, 1, True),
        (D("0.4"), D("0.6"), False),
        (D("-0.4"), D("0.4"), True),
    ],
)
def test_sign_transitions(m, o, flip):
    assert (C.sign(D(m)) != C.sign(D(o))) is flip


def test_flip_lists_only_changed_rows_and_diffs():
    s = S(gap="5", levels="2")
    res = C.compute(1_000_000, s, s, 100000, [(d, x) for d, *x in DESIGN_BARS])
    for f in res["flips"]:
        main = (
            res["diffs"][f["key"]]
            if f["kind"] == "diff"
            else res["rows"][f["key"]]["pnl"]
        )
        aux = (
            res["aux_diffs"][f["variant"]][f["key"]]
            if f["kind"] == "diff"
            else res["aux"][f["variant"]][f["key"]]["pnl"]
        )
        assert (main, aux) == (f["main"], f["aux"]) and C.sign(main) != C.sign(aux)


def test_flip_list_is_complete_including_setting_difference():
    """A 3% · B 5% 2배: 'A 사팔 − B 사팔'이 보조 (가) · (다)에서 부호가 바뀐다 — 바뀐 것은 모두 목록에."""
    a, b = S(gap="3", levels="2"), S(gap="5", levels="2", weight="2")
    res = C.compute(1_000_000, a, b, 100000, [(d, x) for d, *x in DESIGN_BARS])
    want = set()
    for v in C.AUX:
        for x, y in C.FLIP_DIFFS:
            k = f"{x}-{y}"
            if C.sign(res["diffs"][k]) != C.sign(res["aux_diffs"][v][k]):
                want.add(("diff", k, v))
        for k in C.FLIP_ROWS:
            if C.sign(res["rows"][k]["pnl"]) != C.sign(res["aux"][v][k]["pnl"]):
                want.add(("row", k, v))
    got = {(f["kind"], f["key"], f["variant"]) for f in res["flips"]}
    assert got == want and len(res["flips"]) == len(got)
    assert ("diff", "a_grid-b_grid", E.LIMIT) in got
    assert ("diff", "a_grid-b_grid", E.SELL_FIRST) in got


def test_six_rows_same_conditions_and_fingerprint_changes_with_any_value():
    s = S(gap="5", levels="2")
    rows = [(d, x) for d, *x in DESIGN_BARS]
    a = C.compute(1_000_000, s, s, 100000, rows)
    assert set(a["rows"]) == set(C.ROWS) and a["first"] == "D1" and a["last"] == "D5"
    b = C.compute(1_000_000, s, s, 100001, rows)
    assert a["fingerprint"] != b["fingerprint"] and a["fingerprint"] == C.fingerprint(a)


def test_mockup_values_real_period():
    """목업 C · 1,000만 원 · 10/30 ~ 12/4 · A 5% · 10회 · 1배 · B 2배 · 첫 시가 참여."""
    if not have_real():
        pytest.skip("원천 자료 없음")
    from app.grid_compare import basis as BS
    from app.grid_compare.schedule import Schedule

    repo = Path(__file__).resolve().parents[1]
    b = BS.build(
        repo, datetime.fromisoformat("2026-12-23T10:00" + KST), Schedule.load(repo)
    )
    seg, _ = b.window("2026-10-30", "2026-12-04")
    res = C.compute(
        10_000_000, S(), S(weight="2"), seg.base_close, b.bars(seg.first, seg.last)
    )
    r = res["rows"]
    assert [round(r[k]["pnl"]) for k in ("a_grid", "b_grid", "hold")] == [
        130935,
        17000,
        -1036879,
    ]
    assert [
        round(res["diffs"][k])
        for k in ("a_split-hold", "b_split-hold", "a_grid-a_split", "b_grid-b_split")
    ] == [1061409, 962023, 106405, 91856]
    h = res["detail"]["hold"]["totals"]
    assert len(h) == res["trading_days"] == 26 and h[-1] == r["hold"]["final_total"]
    assert [round(r[k]["avg_holding"] * 100, 1) for k in ("a_grid", "b_grid")] == [
        D("28.0"),
        D("33.5"),
    ]
    flips = [
        (f["key"], f["variant"], round(f["main"]), round(f["aux"]))
        for f in res["flips"]
    ]
    assert ("a_split", E.LIMIT, 24530, -15839) in flips


# ---------------------------------------------------------------- 독립 대조


PAIRS = [
    (setting("5", "10", "1", "open"), setting("5", "10", "2", "open")),
    (setting("3", "5", "1", "dip"), setting("7.5", "3", "0.5", "open")),
    (setting("2", "10", "1.5", "dip"), setting("10", "1", "1", "open")),
]


def _oracle_check(budget, s, j, rows):
    obars = [(d, *x) for d, x in rows]
    for sell in (True, False):
        for v in E.VARIANTS:
            r = E.run(budget, s, D(j), bars(obars), sell=sell, variant=v)
            o = OR.replay(
                budget,
                F(s.gap_pct) / 100,
                s.levels,
                F(s.first_weight),
                s.entry,
                j,
                obars,
                sell=sell,
                mode=v,
            )
            assert [(F(x.cash), F(x.total)) for x in r.days] == [
                (c, t) for _, c, t in o["daily"]
            ]
            assert [(f.day, f.k, f.side, f.qty, F(f.px)) for f in r.fills] == o["fills"]
            assert r.unknown_days == o["unknown"]
    assert [F(t) for t in E.hold(budget, bars(obars)).totals] == OR.hold(budget, obars)


def test_oracle_design_example():
    _oracle_check(
        1_000_000, S(gap="5", levels="2"), 100000, [(d, x) for d, *x in DESIGN_BARS]
    )


@pytest.mark.skipif(not have_real(), reason="원천 자료 없음")
def test_oracle_every_real_segment_three_setting_pairs():
    from app.grid_compare import basis as BS
    from app.grid_compare.schedule import Schedule

    repo = Path(__file__).resolve().parents[1]
    b = BS.build(
        repo, datetime.fromisoformat("2026-12-23T10:00" + KST), Schedule.load(repo)
    )
    segs = b.segments()
    assert len(segs) == 25
    for seg in segs:
        rows = b.bars(seg.first, seg.last)
        for pa, pb in PAIRS:
            for budget in (1_000_000, 10_000_000):
                for s in (parse_setting(pa), parse_setting(pb)):
                    _oracle_check(budget, s, seg.base_close, rows)
