"""POC8-08 체결가 연동 일봉 사팔 — 한 계좌 재생(설계 §3 · §3.1 · §3.2 · PLAN §3-3 · §3-4).

- 다음 매수선 = 가장 낮은 보유 회차의 실제 모의 매수가 P × (1 − g) 이하 호가 · 매도선 = 그 회차 하나만 P × (1 + g) 이상 호가.
- 하루 최대 한 건(매수 · 매도 합계) · 그날 따지는 주문은 살아 있는 주문만(설계 §3.1).
- 분할매수 후 보유 = 같은 함수에서 매도만 끔(`sell=False`).
- 보조 계산(설계 §3.2): `limit` 시가 갭 체결을 지정가로 · `buy_first` · `sell_first` 두 방향 모두 넘은 날 한 건.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Optional, Sequence

from app.grid_compare.settings import (
    BUY_RATE,
    ENTRY_OPEN,
    SELL_RATE,
    Setting,
    allocate,
    ceil_tick,
    floor_line,
    qty_for,
)

MAIN, LIMIT, BUY_FIRST, SELL_FIRST = "main", "limit", "buy_first", "sell_first"
VARIANTS = (MAIN, LIMIT, BUY_FIRST, SELL_FIRST)

# 하루 결과 종류(장부 글자는 화면 글자 함수가 만든다)
OPEN_ENTRY = "first_open"  # 첫 시가 참여 매수
OPEN_GAP = "open_gap"  # 시가가 선을 넘어 시가 체결
LIMIT_FILL = "limit"  # 장중 한 방향 지정가 체결
LIMIT_FROM_GAP = "limit_from_gap"  # 보조 (가) — 시가 갭을 지정가로 바꾼 체결
BOTH_FIRST = "both_first"  # 보조 (나) · (다) — 두 방향 모두 넘은 날 한 건
UNKNOWN = "unknown"  # 두 방향 모두 넘음 · 순서 미확인 · 거래 없음
TOUCH = "touch"  # 선과 같은 가격만 닿음
WAIT = "wait"  # 대기
SHORT = "short"  # 1주 부족 · 주문 없음
NO_LINE = "no_line"  # 유효한 선을 만들 수 없음 · 체결 불가


@dataclass(frozen=True)
class Bar:
    day: str
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal


@dataclass
class Tranche:
    k: int
    alloc: int
    cash: Decimal
    qty: int = 0
    px: Optional[Decimal] = None
    cost: Decimal = Decimal(0)
    bought: bool = False
    sold: bool = False

    def avail(self) -> Decimal:
        return min(Decimal(self.alloc), self.cash)


@dataclass(frozen=True)
class Fill:
    day: str
    k: int
    side: str  # buy · sell
    qty: int
    px: Decimal
    how: str
    amount: Decimal  # 매수 = 비용 포함 지불 · 매도 = 비용 뺀 수취
    pnl: Optional[Decimal] = None  # 매도 확정 이익
    rebuy: bool = False


@dataclass(frozen=True)
class Note:
    k: int
    side: str
    kind: str
    line: Optional[int] = None
    need: Optional[Decimal] = None  # 1주 부족일 때 1주에 필요한 금액


@dataclass(frozen=True)
class DayRow:
    bar: Bar
    fill: Optional[Fill]
    notes: tuple[Note, ...]
    cash: Decimal  # 회차 현금 합 + 배정하지 않은 현금
    held: int  # 보유 회차 수
    holding_net: Decimal  # 보유 수량 × 종가 × 0.998
    total: Decimal
    realized: Decimal
    unrealized: Decimal
    avail_empty: Decimal  # 빈 회차 사용 가능 예산 합
    buy_line: Optional[int]  # 다음 거래일에 쓸 매수선(마감 뒤)
    sell_line: Optional[int]


@dataclass
class Run:
    budget: int
    setting: Setting
    sell: bool
    variant: str
    base_close: Decimal
    allocations: tuple[int, ...]
    unallocated: int
    days: list[DayRow] = field(default_factory=list)
    fills: list[Fill] = field(default_factory=list)
    tranches: list[Tranche] = field(default_factory=list)
    unknown_days: int = 0

    @property
    def final_total(self) -> Decimal:
        return self.days[-1].total if self.days else Decimal(self.budget)


class _Account:
    def __init__(self, budget: int, s: Setting, base_close: Decimal) -> None:
        amounts, free = allocate(budget, s)
        self.s = s
        self.tranches = [Tranche(k, a, Decimal(a)) for k, a in enumerate(amounts, 1)]
        self.free = Decimal(free)
        self.held = 0
        self.ref = base_close  # 첫 하락 대기 기준 R
        self.realized = Decimal(0)

    def lowest(self) -> Optional[Tranche]:
        return self.tranches[self.held - 1] if self.held else None

    def cash(self) -> Decimal:
        return sum((t.cash for t in self.tranches), self.free)

    def holding_net(self, close: Decimal) -> Decimal:
        return sum((t.qty * close * SELL_RATE for t in self.tranches), Decimal(0))

    def held_cost(self) -> Decimal:
        return sum((t.cost for t in self.tranches), Decimal(0))

    def avail_empty(self) -> Decimal:
        empty = self.tranches[self.held :]  # noqa: E203 — 보유하지 않은 회차
        return sum((t.avail() for t in empty), Decimal(0))

    # --- 그날 살아 있는 주문(전날까지 알려진 회차 · 현금으로 정함) ---
    def buy_order(self) -> tuple[Optional[tuple[Tranche, int, int]], Optional[Note]]:
        """(회차, 매수선, 수량) 또는 없음 · 없을 때 이유 한 줄."""
        if self.held >= len(self.tranches):
            return None, None
        t = self.tranches[self.held]
        low = self.lowest()
        raw = self.ref if low is None else low.px
        line = floor_line(raw * (1 - self.s.g))  # type: ignore[operator]
        if line is None:
            return None, Note(t.k, "buy", NO_LINE)
        q = qty_for(t.avail(), Decimal(line))
        if q == 0:
            return None, Note(t.k, "buy", SHORT, line, Decimal(line) * BUY_RATE)
        return (t, line, q), None

    def sell_order(self) -> tuple[Optional[tuple[Tranche, int]], Optional[Note]]:
        low = self.lowest()
        if low is None:
            return None, None
        line = ceil_tick(low.px * (1 + self.s.g))  # type: ignore[operator]
        if line is None:
            return None, Note(low.k, "sell", NO_LINE)
        return (low, line), None

    # --- 체결 ---
    def buy(self, t: Tranche, q: int, px: Decimal, day: str, how: str) -> Fill:
        cost = q * px * BUY_RATE
        t.cash -= cost
        rebuy = t.sold
        t.qty, t.px, t.cost, t.bought = q, px, cost, True
        self.held += 1
        return Fill(day, t.k, "buy", q, px, how, cost, None, rebuy)

    def sell(self, t: Tranche, px: Decimal, day: str, how: str, close: Decimal) -> Fill:
        q = t.qty
        got = q * px * SELL_RATE
        pnl = got - t.cost
        t.cash += got
        self.realized += pnl
        t.qty, t.px, t.cost, t.sold = 0, None, Decimal(0), True
        self.held -= 1
        if self.held == 0:
            self.ref = close  # 전부 팔린 날의 확정 종가 = 새 R
        return Fill(day, t.k, "sell", q, px, how, got, pnl)


def run(
    budget: int,
    s: Setting,
    base_close: Decimal,
    bars: Sequence[Bar],
    *,
    sell: bool = True,
    variant: str = MAIN,
) -> Run:
    """`bars` = 첫 평가일부터 끝 거래일까지(이미 가격판 검사를 마친 원가격 일봉)."""
    if variant not in VARIANTS:
        raise ValueError(f"모르는 계산: {variant}")
    acct = _Account(budget, s, base_close)
    out = Run(budget, s, sell, variant, base_close, *allocate(budget, s))
    for bar in bars:
        fill, notes = _day(acct, bar, sell, variant)
        if fill is not None:
            out.fills.append(fill)
        if any(n.kind == UNKNOWN for n in notes):
            out.unknown_days += 1
        net = acct.holding_net(bar.close)
        cash = acct.cash()
        total = cash + net
        nb, _ = acct.buy_order()
        ns, _ = acct.sell_order() if sell else (None, None)
        out.days.append(
            DayRow(
                bar,
                fill,
                tuple(notes),
                cash,
                acct.held,
                net,
                total,
                acct.realized,
                net - acct.held_cost(),
                acct.avail_empty(),
                (
                    nb[1]
                    if nb and not (acct.held == 0 and s.entry == ENTRY_OPEN)
                    else None
                ),
                ns[1] if ns else None,
            )
        )
    out.tranches = acct.tranches
    return out


def _day(
    acct: _Account, bar: Bar, sell: bool, variant: str
) -> tuple[Optional[Fill], list[Note]]:
    notes: list[Note] = []
    if acct.held == 0 and acct.s.entry == ENTRY_OPEN:
        t = acct.tranches[0]
        q = qty_for(t.avail(), bar.open)
        if q == 0:
            notes.append(Note(1, "buy", SHORT, None, bar.open * BUY_RATE))
            return None, notes
        return acct.buy(t, q, bar.open, bar.day, OPEN_ENTRY), notes
    b, bnote = acct.buy_order()
    sv, snote = acct.sell_order() if sell else (None, None)
    notes += [n for n in (bnote, snote) if n is not None]
    # 시가 갭 — 시가가 매수선보다 낮거나 매도선보다 높으면 그 시가에 한 건(수량은 선 가격으로 정한 수량)
    if b is not None and bar.open < b[1]:
        px = Decimal(b[1]) if variant == LIMIT else bar.open
        how = LIMIT_FROM_GAP if variant == LIMIT else OPEN_GAP
        return acct.buy(b[0], b[2], px, bar.day, how), notes
    if sv is not None and bar.open > sv[1]:
        px = Decimal(sv[1]) if variant == LIMIT else bar.open
        how = LIMIT_FROM_GAP if variant == LIMIT else OPEN_GAP
        return acct.sell(sv[0], px, bar.day, how, bar.close), notes
    buy_hit = b is not None and bar.low < b[1]
    sell_hit = sv is not None and bar.high > sv[1]

    def at_buy(how: str) -> Fill:
        t, line, q = b  # type: ignore[misc]
        return acct.buy(t, q, Decimal(line), bar.day, how)

    def at_sell(how: str) -> Fill:
        t, line = sv  # type: ignore[misc]
        return acct.sell(t, Decimal(line), bar.day, how, bar.close)

    if buy_hit and sell_hit:
        if variant == BUY_FIRST:
            return at_buy(BOTH_FIRST), notes
        if variant == SELL_FIRST:
            return at_sell(BOTH_FIRST), notes
        notes.append(Note(0, "both", UNKNOWN, None))
        return None, notes
    if buy_hit:
        return at_buy(LIMIT_FILL), notes
    if sell_hit:
        return at_sell(LIMIT_FILL), notes
    if b is not None and bar.low == b[1]:
        notes.append(Note(b[0].k, "buy", TOUCH, b[1]))
    if sv is not None and bar.high == sv[1]:
        notes.append(Note(sv[0].k, "sell", TOUCH, sv[1]))
    if b is not None or sv is not None:
        if not any(n.kind == TOUCH for n in notes):
            notes.append(Note(0, "both", WAIT, None))
    return None, notes


@dataclass(frozen=True)
class Hold:
    """바로 보유 — 첫 평가일 시가에 비용 포함 정수 주를 사서 계속 보유(설계 §2.1)."""

    qty: int
    px: Decimal
    cost: Decimal
    cash: Decimal
    totals: tuple[Decimal, ...]


def hold(budget: int, bars: Sequence[Bar]) -> Hold:
    if not bars:
        return Hold(0, Decimal(0), Decimal(0), Decimal(budget), ())
    px = bars[0].open
    q = qty_for(Decimal(budget), px)
    cost = q * px * BUY_RATE
    cash = Decimal(budget) - cost
    return Hold(q, px, cost, cash, tuple(cash + q * b.close * SELL_RATE for b in bars))
