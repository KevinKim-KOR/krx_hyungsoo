"""POC8-08 독립 대조 — 설계 §2.2 · §3 · §3.1 · §3.2 문구만으로 따로 짠 분수 계산(PLAN §10 '독립 대조').

`app.grid_compare` 를 불러오지 않는다. 값은 모두 Fraction(정확한 분수).
"""

from __future__ import annotations

from fractions import Fraction as F
from math import ceil, floor
from typing import Optional, Sequence

BUY = F(1002, 1000)
SELL = F(998, 1000)


def _tick(x: F) -> int:
    return 1 if x < 2000 else 5


def down(x: F) -> Optional[int]:
    if x <= 0:
        return None
    t = _tick(x)
    v = floor(x / t) * t
    return v if v > 0 else None


def up(x: F) -> Optional[int]:
    if x <= 0:
        return None
    t = _tick(x)
    return ceil(x / t) * t


def shares(money: F, price: F) -> int:
    if price <= 0 or money <= 0:
        return 0
    return floor(money / (price * BUY))


def split_budget(c: int, n: int, w: F) -> tuple[list[int], int]:
    if n == 1:
        return [c], 0
    first = floor(F(c) * w / (w + n - 1))
    rest = floor(F(c) / (w + n - 1))
    out = [first] + [rest] * (n - 1)
    return out, c - sum(out)


def replay(
    c: int,
    gap: F,
    n: int,
    w: F,
    entry: str,
    j: int,
    bars: Sequence[tuple[str, int, int, int, int]],
    *,
    sell: bool = True,
    mode: str = "main",
) -> dict:
    """mode = main · limit · buy_first · sell_first. 돌려주는 값: 날별 (현금, 총액) · 체결 · 확정 이익."""
    alloc, free = split_budget(c, n, w)
    cash = [F(a) for a in alloc]
    qty = [0] * n
    px: list[Optional[F]] = [None] * n
    cost = [F(0)] * n
    held = 0
    ref = F(j)
    realized = F(0)
    fills = []
    daily = []
    unknown = 0

    def avail(k: int) -> F:
        return min(F(alloc[k]), cash[k])

    def do_buy(k: int, q: int, p: F, day: str) -> None:
        nonlocal held
        cash[k] -= q * p * BUY
        qty[k], px[k], cost[k] = q, p, q * p * BUY
        held += 1
        fills.append((day, k + 1, "buy", q, p))

    def do_sell(k: int, p: F, day: str, close: int) -> None:
        nonlocal held, realized, ref
        got = qty[k] * p * SELL
        cash[k] += got
        realized += got - cost[k]
        fills.append((day, k + 1, "sell", qty[k], p))
        qty[k], px[k], cost[k] = 0, None, F(0)
        held -= 1
        if held == 0:
            ref = F(close)

    for day, o, h, lo, cl in bars:
        o_, h_, lo_, cl_ = F(o), F(h), F(lo), F(cl)
        if held == 0 and entry == "open":
            q = shares(avail(0), o_)
            if q > 0:
                do_buy(0, q, o_, day)
        else:
            b = None
            if held < n:
                base = ref if held == 0 else px[held - 1]
                line = down(base * (1 - gap))
                if line is not None:
                    q = shares(avail(held), F(line))
                    if q > 0:
                        b = (held, F(line), q)
            s = None
            if sell and held > 0:
                line = up(px[held - 1] * (1 + gap))
                if line is not None:
                    s = (held - 1, F(line))
            if b is not None and o_ < b[1]:
                do_buy(b[0], b[2], b[1] if mode == "limit" else o_, day)
            elif s is not None and o_ > s[1]:
                do_sell(s[0], s[1] if mode == "limit" else o_, day, cl)
            else:
                bh = b is not None and lo_ < b[1]
                sh = s is not None and h_ > s[1]
                if bh and sh:
                    if mode == "buy_first":
                        do_buy(b[0], b[2], b[1], day)
                    elif mode == "sell_first":
                        do_sell(s[0], s[1], day, cl)
                    else:
                        unknown += 1
                elif bh:
                    do_buy(b[0], b[2], b[1], day)
                elif sh:
                    do_sell(s[0], s[1], day, cl)
        total_cash = sum(cash, F(free))
        total = total_cash + sum((q * cl_ * SELL for q in qty), F(0))
        daily.append((day, total_cash, total))
    return {"daily": daily, "fills": fills, "realized": realized, "unknown": unknown}


def hold(c: int, bars: Sequence[tuple[str, int, int, int, int]]) -> list[F]:
    o = F(bars[0][1])
    q = shares(F(c), o)
    left = F(c) - q * o * BUY
    return [left + q * F(b[4]) * SELL for b in bars]
