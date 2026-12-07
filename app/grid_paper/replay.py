"""POC7-17 — 일봉 재생(PLAN V2 §0 C2 · C3 · C5). 입출력 없는 계산만 둔다.

차수마다 따로 본다. 하루를 시작할 때 모든 차수의 주문은 시가 전에 활성이다(빈 차수 = 매수 · 보유 차수 = 매도).

1. 시가 — 매수: 시가 < 지정가면 시가에 모의 체결 · 매도: 시가 > 지정가면 시가에 모의 체결.
   시가 체결로 생긴 반대 주문은 시가 뒤 활성 → 장중 조건(매도 고가 > 지정가 · 매수 저가 < 지정가)을 충족하면
   그날 한 번 지정가에 반영('시가 체결 뒤 주문'). 그다음 주문은 다음 거래일부터(그 가격도 그날 지났으면
   '체결 순서 미확인' · 개발자 해석).
2. 장중 — 시가에 체결되지 않은 주문: 매수 저가 < 지정가 · 매도 고가 > 지정가면 지정가에 모의 체결.
   그 뒤 반대 주문은 다음 거래일부터. 반대 가격도 그날 지났으면 그 반대 주문을 '체결 순서 미확인'.
3. 지정가와 같은 값만 확인되면 '가격 도달' — 주문은 대기(판정 Q4 (b)).

수량은 계획 수량. 매수는 남은 현금 안에서만(모자라면 '현금 부족' · 대기).

날짜 표시(판정 AC2 · 개발자 정의): 팔아서 확정한 이익 > 0 인데 전체 < 0 인 날 · 모든 단계를 보유한 채 종가가
마지막(가장 낮은) 매수 가격보다 낮은 날.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_FLOOR, Decimal
from typing import Optional, Sequence

from app.grid_paper.plan import BUY_RATE, SELL_RATE, Line, Plan

BUY, SELL = "buy", "sell"
PRE_OPEN, AFTER_OPEN_FILL = (
    "pre_open",
    "after_open_fill",
)  # 시가 전 주문 · 시가 체결 뒤 주문
AT_OPEN, AT_INTRADAY = "open", "intraday"
UNKNOWN_ORDER, PRICE_TOUCH, CASH_SHORT = "unknown_order", "price_touch", "cash_short"
MARK_REALIZED_PLUS_TOTAL_MINUS = "realized_plus_total_minus"
MARK_FULL_THEN_DOWN = "full_then_down"


@dataclass(frozen=True)
class Bar:
    day: str
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal


@dataclass(frozen=True)
class Fill:
    day: str
    k: int
    side: str
    order: str  # 시가 전 주문 · 시가 체결 뒤 주문
    at: str  # 시가 · 장중
    plan_px: int
    px: Decimal
    qty: int
    amount: Decimal  # 매수 = 비용 포함 산 금액 · 매도 = 비용 뺀 판 금액
    realized: Optional[Decimal] = None


@dataclass(frozen=True)
class Note:
    day: str
    k: int
    kind: str  # 체결 순서 미확인 · 가격 도달 · 현금 부족
    side: str
    price: int
    at: str


@dataclass
class Tranche:
    line: Line
    held: bool = False
    cost: Decimal = Decimal(0)
    px: Decimal = Decimal(0)
    day: str = ""
    realized: Decimal = Decimal(0)
    trips: int = 0

    def value(self, close: Decimal) -> Decimal:
        return self.line.qty * close * SELL_RATE if self.held else Decimal(0)


@dataclass(frozen=True)
class DayRow:
    bar: Bar
    held: int
    cash: Decimal
    realized: Decimal
    unrealized: Decimal
    total: Decimal
    hold_total: Decimal
    marks: tuple[str, ...]


@dataclass(frozen=True)
class HoldPath:
    """같은 원금 계속 보유 — 첫 평가일 시가에 비용 포함 정수 주 · 같은 종료 평가(판정 Q6)."""

    day: str
    px: Decimal
    qty: int
    cost: Decimal

    def total(self, budget: int, close: Decimal) -> Decimal:
        return Decimal(budget) - self.cost + self.qty * close * SELL_RATE - budget


@dataclass
class Result:
    plan: Plan
    tranches: list[Tranche]
    cash: Decimal
    fills: list[Fill] = field(default_factory=list)
    notes: list[Note] = field(default_factory=list)
    days: list[DayRow] = field(default_factory=list)
    hold: Optional[HoldPath] = None

    @property
    def realized(self) -> Decimal:
        return sum((t.realized for t in self.tranches), Decimal(0))

    def unrealized(self, close: Optional[Decimal]) -> Decimal:
        if close is None:
            return Decimal(0)
        return sum(
            (t.value(close) - t.cost for t in self.tranches if t.held), Decimal(0)
        )

    @property
    def held(self) -> int:
        return sum(1 for t in self.tranches if t.held)

    @property
    def unknown_count(self) -> int:
        return len({(n.day, n.k) for n in self.notes if n.kind == UNKNOWN_ORDER})


class _Day:
    """하루 처리 — 결과에 체결 · 표시를 쌓는다."""

    def __init__(self, res: Result, bar: Bar, open_at_plan: bool) -> None:
        self.res, self.bar, self.open_at_plan = res, bar, open_at_plan

    def note(self, t: Tranche, kind: str, side: str, price: int, at: str) -> None:
        self.res.notes.append(Note(self.bar.day, t.line.k, kind, side, price, at))

    def buy(self, t: Tranche, px: Decimal, order: str, at: str) -> bool:
        cost = t.line.qty * px * BUY_RATE
        if cost > self.res.cash:
            self.note(t, CASH_SHORT, BUY, t.line.buy, at)
            return False
        self.res.cash -= cost
        t.held, t.cost, t.px, t.day = True, cost, px, self.bar.day
        self.res.fills.append(
            Fill(
                self.bar.day, t.line.k, BUY, order, at, t.line.buy, px, t.line.qty, cost
            )
        )
        return True

    def sell(self, t: Tranche, px: Decimal, order: str, at: str) -> None:
        got = t.line.qty * px * SELL_RATE
        gain = got - t.cost
        self.res.cash += got
        t.realized += gain
        t.trips += 1
        self.res.fills.append(
            Fill(
                self.bar.day,
                t.line.k,
                SELL,
                order,
                at,
                t.line.sell,
                px,
                t.line.qty,
                got,
                gain,
            )
        )
        t.held, t.cost, t.px, t.day = False, Decimal(0), Decimal(0), ""

    # 지정가를 '지났다'(엄격) · '같은 값만'
    def passed(self, side: str, price: int, value: Decimal) -> bool:
        return value < price if side == BUY else value > price

    def run(self, t: Tranche) -> None:
        b = self.bar
        side = SELL if t.held else BUY
        price = t.line.sell if t.held else t.line.buy
        other = BUY if side == SELL else SELL
        other_price = t.line.buy if side == SELL else t.line.sell
        far = b.low if side == BUY else b.high  # 이 주문 쪽 장중 극값
        back = b.high if side == BUY else b.low  # 반대 주문 쪽 장중 극값
        # 1. 시가
        if self.passed(side, price, b.open):
            px = Decimal(price) if self.open_at_plan else b.open
            if not self._fill(t, side, px, PRE_OPEN, AT_OPEN):
                return
            # 시가 체결 뒤 반대 주문(시가 뒤 활성) — 장중 조건이면 그날 한 번
            if self.passed(other, other_price, back):
                # 그다음 주문(처음과 같은 쪽)은 다음 거래일부터 — 그 가격도 지났으면 미확인
                if self._fill(
                    t, other, Decimal(other_price), AFTER_OPEN_FILL, AT_INTRADAY
                ) and self.passed(side, price, far):
                    self.note(t, UNKNOWN_ORDER, side, price, AT_INTRADAY)
            elif back == other_price:
                self.note(t, PRICE_TOUCH, other, other_price, AT_INTRADAY)
            return
        touched = b.open == price
        # 2. 장중
        if self.passed(side, price, far):
            if self._fill(t, side, Decimal(price), PRE_OPEN, AT_INTRADAY):
                if self.passed(other, other_price, back):
                    self.note(t, UNKNOWN_ORDER, other, other_price, AT_INTRADAY)
            return
        if touched or far == price:
            self.note(t, PRICE_TOUCH, side, price, AT_OPEN if touched else AT_INTRADAY)

    def _fill(self, t: Tranche, side: str, px: Decimal, order: str, at: str) -> bool:
        if side == BUY:
            return self.buy(t, px, order, at)
        self.sell(t, px, order, at)
        return True


def hold_path(budget: int, first: Bar) -> HoldPath:
    qty = int(
        (Decimal(budget) / (first.open * BUY_RATE)).to_integral_value(
            rounding=ROUND_FLOOR
        )
    )
    return HoldPath(first.day, first.open, qty, qty * first.open * BUY_RATE)


def replay(plan: Plan, bars: Sequence[Bar], *, open_at_plan: bool = False) -> Result:
    """`bars`(평가 거래일 순서 · 이미 사용 가능 판정을 마친 일봉)를 재생한다.

    `open_at_plan` = 시가 체결도 계획 지정가로 계산(판정 Q2 민감도 기록용 · 화면은 늘 시가).
    """
    res = Result(plan, [Tranche(ln) for ln in plan.lines], Decimal(plan.budget))
    if bars:
        res.hold = hold_path(plan.budget, bars[0])
    lowest = plan.lines[-1].buy
    for bar in bars:
        day = _Day(res, bar, open_at_plan)
        for t in res.tranches:
            day.run(t)
        realized = res.realized
        unrealized = res.unrealized(bar.close)
        total = res.cash + sum((t.value(bar.close) for t in res.tranches), Decimal(0))
        total -= plan.budget
        marks = []
        if realized > 0 and total < 0:
            marks.append(MARK_REALIZED_PLUS_TOTAL_MINUS)
        if res.held == plan.levels and bar.close < lowest:
            marks.append(MARK_FULL_THEN_DOWN)
        assert res.hold is not None
        res.days.append(
            DayRow(
                bar,
                res.held,
                res.cash,
                realized,
                unrealized,
                total,
                res.hold.total(plan.budget, bar.close),
                tuple(marks),
            )
        )
    return res
