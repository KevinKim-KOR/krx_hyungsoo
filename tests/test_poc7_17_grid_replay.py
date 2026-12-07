"""POC7-17 — 단계표 · 일봉 재생(PLAN V2 §0 C2 · C3 · C5 · C10 AC2 · AC3). 입출력 없는 계산만."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.grid_paper.plan import Line, Plan, PlanInputError, floor_tick, make_plan
from app.grid_paper.replay import Bar, replay
from tests._poc7_17_support import ROWS

D = Decimal


def bars(rows, after: str, through: str) -> list[Bar]:
    return [Bar(r[0], *(D(x) for x in r[1:])) for r in rows if after < r[0] <= through]


def close(base: str) -> int:
    return next(r[4] for r in ROWS if r[0] == base)


def bar(day: str, o, h, lo, c) -> Bar:
    return Bar(day, D(o), D(h), D(lo), D(c))


# ── 단계표 ──────────────────────────────────────────


def test_plan_design_case_prices_qty_need():
    p = make_plan(76210, 2, 2, 2_000_000)
    assert [(ln.buy, ln.sell, ln.qty) for ln in p.lines] == [
        (74685, 76210, 13),
        (73160, 74685, 13),
    ]
    assert p.lines[0].need == D("972846.810") and p.lines[1].need == D("952982.160")
    assert make_plan(86900, "2", 2, 2_000_000).lines[1].buy == 83420


def test_plan_ten_levels_from_10_29():
    p = make_plan(94465, "2.0", 10, 10_000_000)
    assert [ln.buy for ln in p.lines] == [
        92575,
        90685,
        88795,
        86905,
        85015,
        83125,
        81235,
        79350,
        77460,
        75570,
    ]
    assert [ln.sell for ln in p.lines][:3] == [94465, 92575, 90685]
    assert [ln.qty for ln in p.lines] == [10, 11, 11, 11, 11, 12, 12, 12, 12, 13]
    assert p.need_total == D("9646855.200")


def test_floor_tick_below_and_above_2000():
    assert floor_tick(D("1999.9")) == 1999 and floor_tick(D("2003.9")) == 2000
    assert floor_tick(D("80683.4")) == 80680


@pytest.mark.parametrize(
    "args,msg",
    [
        ((82330, 2, 10, None), "모의 예산을 넣어"),
        ((82330, 2, 10, ""), "모의 예산을 넣어"),
        ((82333, 2, 10, 1_000_000), "호가 단위"),
        ((82330, 0.4, 10, 1_000_000), "0.5% ~ 10%"),
        ((82330, "0.15", 10, 1_000_000), "0.1% 단위"),
        ((82330, 2, 11, 1_000_000), "1 ~ 10"),
        ((82330, 2, 0, 1_000_000), "1 ~ 10"),
        ((82330, 2, 10, 500_000), "수량이 0주"),
        ((82330, 10, 10, 1_000_000_000), "매수 가격을 만들 수 없음"),
        ((82330, 2, 10, 10_000_000_001), "100억"),
        ((True, 2, 10, 1_000_000), "숫자로"),
        ((82330, "abc", 10, 1_000_000), "% 숫자로"),
    ],
)
def test_plan_input_errors(args, msg):
    with pytest.raises(PlanInputError, match=msg.replace("(", r"\(")):
        make_plan(*args)


def test_plan_accepts_comma_text():
    assert make_plan("82,330", "2", "10", "10,000,000").budget == 10_000_000


# ── 설계 사례 · AC3 ───────────────────────────────────


def test_ac3_case1_open_and_limit_buy_then_open_sell():
    r = replay(
        make_plan(close("2026-11-20"), 2, 2, 2_000_000),
        bars(ROWS, "2026-11-20", "2026-11-24"),
    )
    got = [(f.day, f.k, f.side, f.order, f.at, f.plan_px, f.px, f.qty) for f in r.fills]
    assert got == [
        ("2026-11-23", 1, "buy", "pre_open", "open", 74685, D(74200), 13),
        ("2026-11-23", 2, "buy", "pre_open", "intraday", 73160, D(73160), 13),
        ("2026-11-24", 1, "sell", "pre_open", "open", 76210, D(78760), 13),
        ("2026-11-24", 2, "sell", "pre_open", "open", 74685, D(78760), 13),
    ]
    assert [f.realized for f in r.fills[2:]] == [D("55303.04"), D("68850.08")]
    assert r.realized == D("124153.12") and r.days[-1].total == D("124153.12")
    assert r.notes == [] and r.held == 0


def test_ac3_case2_two_buys_and_two_unknown_sells():
    r = replay(
        make_plan(close("2026-12-03"), 2, 2, 2_000_000),
        bars(ROWS, "2026-12-03", "2026-12-04"),
    )
    assert [(f.k, f.side, f.at, f.px) for f in r.fills] == [
        (1, "buy", "intraday", D(85160)),
        (2, "buy", "intraday", D(83420)),
    ]
    assert [(n.k, n.kind, n.side, n.price) for n in r.notes] == [
        (1, "unknown_order", "sell", 86900),
        (2, "unknown_order", "sell", 85160),
    ]
    assert r.unknown_count == 2 and r.held == 2
    assert r.unrealized(D(82330)) == D("-50451.28") and r.days[-1].total == D(
        "-50451.28"
    )


# ── AC2 · 10/29 기준 10단계 재산출(확정 규칙) ──────────


def test_ac2_case3_recomputed_with_confirmed_rules():
    p = make_plan(close("2026-10-29"), 2, 10, 10_000_000)
    r = replay(p, bars(ROWS, "2026-10-29", "2026-12-04"))
    last = r.days[-1]
    assert (r.realized, last.unrealized, last.total) == (
        D("583091.78"),
        D("-281638.60"),
        D("301453.18"),
    )
    assert last.hold_total == D("-1036878.85") and r.cash == D("5782359.48")
    assert r.held == 5 and len([f for f in r.fills if f.side == "sell"]) == 17
    assert r.unknown_count == 17
    plus_minus = [d.bar.day for d in r.days if "realized_plus_total_minus" in d.marks]
    assert (
        plus_minus[:3] == ["2026-11-03", "2026-11-05", "2026-11-06"]
        and len(plus_minus) == 15
    )
    assert [d.bar.day for d in r.days if "full_then_down" in d.marks] == [
        "2026-11-23",
        "2026-11-25",
        "2026-11-26",
    ]
    # 시가 체결 뒤 주문(같은 날 한 번) — 11/6 8 · 9차
    after = [(f.day, f.k) for f in r.fills if f.order == "after_open_fill"]
    assert after == [("2026-11-06", 8), ("2026-11-06", 9)]


def test_sensitivity_plan_price_fill_matches_submitted_record():
    """판정 Q2 · C11 — 시가 체결도 계획 가격으로 보면 제출 때 조사값 −9,986원(민감도 기록)."""
    p = make_plan(close("2026-10-29"), 2, 10, 10_000_000)
    r = replay(p, bars(ROWS, "2026-10-29", "2026-12-04"), open_at_plan=True)
    assert r.days[-1].total == D("-9986.33")
    c1 = replay(
        make_plan(76210, 2, 2, 2_000_000),
        bars(ROWS, "2026-11-20", "2026-11-24"),
        open_at_plan=True,
    )
    assert c1.realized == D("31882.76")


# ── 합성 일봉 · 경우 표(1단계 · 기준 100,000 · 매수 98,000 · 매도 100,000 · 10주) ──


@pytest.fixture
def one():
    return make_plan(100_000, 2, 1, 1_000_000)


def test_open_buy_only(one):
    r = replay(one, [bar("2026-12-08", 97000, 99000, 96500, 98500)])
    assert [(f.side, f.at, f.px) for f in r.fills] == [
        ("buy", "open", D(97000))
    ] and r.notes == []
    assert r.held == 1 and r.cash == D(1_000_000) - 10 * D(97000) * D("1.002")


def test_open_buy_then_after_open_sell_and_third_unknown(one):
    r = replay(one, [bar("2026-12-08", 97000, 100500, 96000, 99000)])
    assert [(f.side, f.order, f.at, f.px) for f in r.fills] == [
        ("buy", "pre_open", "open", D(97000)),
        ("sell", "after_open_fill", "intraday", D(100000)),
    ]
    assert r.realized == D("26060.000")
    assert [(n.kind, n.side) for n in r.notes] == [("unknown_order", "buy")]
    assert r.held == 0


def test_open_buy_then_sell_price_touch(one):
    r = replay(one, [bar("2026-12-08", 97000, 100000, 96000, 99000)])
    assert [(n.kind, n.side, n.at) for n in r.notes] == [
        ("price_touch", "sell", "intraday")
    ]
    assert r.held == 1


def test_intraday_buy_without_and_with_unknown_sell(one):
    r = replay(one, [bar("2026-12-08", 99000, 99500, 97500, 98000)])
    assert [(f.side, f.at, f.px) for f in r.fills] == [
        ("buy", "intraday", D(98000))
    ] and r.notes == []
    r = replay(
        one,
        [
            bar("2026-12-08", 99000, 100500, 97500, 98000),
            bar("2026-12-09", 100200, 100300, 99000, 99500),
        ],
    )
    assert [(n.day, n.kind, n.side) for n in r.notes] == [
        ("2026-12-08", "unknown_order", "sell")
    ]
    # 미확인 매도는 다음 거래일부터 — 시가 전 주문으로 시가에 체결
    assert [(f.day, f.side, f.at, f.px) for f in r.fills][1] == (
        "2026-12-09",
        "sell",
        "open",
        D(100200),
    )


def test_intraday_buy_opposite_equal_is_not_unknown(one):
    r = replay(one, [bar("2026-12-08", 99000, 100000, 97500, 98000)])
    assert r.notes == [] and r.held == 1


def test_buy_touch_at_open_and_intraday(one):
    r = replay(one, [bar("2026-12-08", 98000, 98500, 98000, 98200)])
    assert [(n.kind, n.at) for n in r.notes] == [
        ("price_touch", "open")
    ] and r.held == 0
    r = replay(one, [bar("2026-12-08", 99000, 99500, 98000, 98200)])
    assert [(n.kind, n.at) for n in r.notes] == [
        ("price_touch", "intraday")
    ] and r.held == 0


def test_open_equal_then_low_below_fills_at_limit(one):
    r = replay(one, [bar("2026-12-08", 98000, 98500, 97900, 98200)])
    assert [(f.at, f.px) for f in r.fills] == [("intraday", D(98000))] and r.notes == []


def test_held_open_sell_then_rebuy_then_third_unknown(one):
    days = [
        bar("2026-12-08", 97000, 99000, 96500, 98500),
        bar("2026-12-09", 100500, 101000, 97500, 99000),
    ]
    r = replay(one, days)
    assert [(f.day, f.side, f.order, f.at, f.px) for f in r.fills][1:] == [
        ("2026-12-09", "sell", "pre_open", "open", D(100500)),
        ("2026-12-09", "buy", "after_open_fill", "intraday", D(98000)),
    ]
    assert [(n.day, n.kind, n.side) for n in r.notes] == [
        ("2026-12-09", "unknown_order", "sell")
    ]
    assert r.held == 1


def test_held_intraday_sell_with_unknown_rebuy(one):
    days = [
        bar("2026-12-08", 97000, 99000, 96500, 98500),
        bar("2026-12-09", 99000, 100500, 97000, 99000),
    ]
    r = replay(one, days)
    assert [(f.side, f.at, f.px) for f in r.fills][1] == ("sell", "intraday", D(100000))
    assert [(n.day, n.kind, n.side) for n in r.notes] == [
        ("2026-12-09", "unknown_order", "buy")
    ]
    assert r.held == 0


def test_held_sell_touch(one):
    days = [
        bar("2026-12-08", 97000, 99000, 96500, 98500),
        bar("2026-12-09", 100000, 100000, 99000, 99500),
    ]
    r = replay(one, days)
    assert [(n.kind, n.side, n.at) for n in r.notes] == [
        ("price_touch", "sell", "open")
    ] and r.held == 1


def test_cash_short_keeps_order_waiting():
    big = Line(1, 98000, 100000, 20, D(20) * 98000 * D("1.002"))
    plan = Plan(100_000, D("2.0"), 1, 1_000_000, (big,))
    r = replay(plan, [bar("2026-12-08", 97000, 99000, 96500, 98500)])
    assert r.fills == [] and [(n.kind, n.side) for n in r.notes] == [
        ("cash_short", "buy")
    ]
    assert r.cash == D(1_000_000)


def test_hold_path_and_total(one):
    r = replay(one, [bar("2026-12-08", 97000, 99000, 96500, 98500)])
    assert (r.hold.qty, r.hold.px) == (
        10,
        D(97000),
    )  # 1,000,000 ÷ (97,000 × 1.002) = 10.28
    assert r.days[0].hold_total == 10 * D(98500) * D("0.998") - 10 * D(97000) * D(
        "1.002"
    )


def test_marks_realized_plus_total_minus_and_full_then_down():
    p = make_plan(100_000, 2, 2, 2_000_000)  # 98,000 / 96,000 · 10주씩
    days = [
        bar(
            "2026-12-08", 97000, 100500, 96500, 98000
        ),  # 1차 시가 매수 → 시가 뒤 매도(실현 +) · 2차 미체결
        bar(
            "2026-12-09", 95000, 96000, 93500, 94000
        ),  # 두 차수 시가 매수 → 모두 보유 · 종가 < 96,000
    ]
    r = replay(p, days)
    assert r.days[1].held == 2 and r.days[1].realized > 0 and r.days[1].total < 0
    assert r.days[1].marks == ("realized_plus_total_minus", "full_then_down")
    assert r.days[0].marks == ()


def test_no_bars_gives_empty_result(one):
    r = replay(one, [])
    assert r.days == [] and r.hold is None and r.cash == D(1_000_000)


def test_plan_qty_includes_buy_cost():
    """수량 = 차수 예산 안에서 매수 비용 0.2% 를 넣어 살 수 있는 정수 주 — 비용을 빼면 10주가 되는 경계."""
    ln = make_plan(102040, "2.0", 1, 1_000_000).lines[0]
    assert (ln.buy, ln.qty, ln.need) == (99995, 9, Decimal("901754.91"))
