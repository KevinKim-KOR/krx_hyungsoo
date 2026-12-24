"""POC8-08 결과 지표 — 손익 · 낙폭 · 회복 · 자금 여력 · 매매 효과(설계 §5 · PLAN §5).

모든 비교 · 비율은 반올림 전 값으로 계산한다. 낙폭 동률 = 처음 닿은 저점과 그 앞 마지막 같은 고점.
첫 평가 전 값 = 원금(첫 고점 후보 · 위치 0).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Optional, Sequence

from app.grid_compare.engine import Hold, Run


@dataclass(frozen=True)
class Drawdown:
    pct: Decimal  # 0 이하 · 낙폭 없으면 0
    peak_day: Optional[str]  # None = 첫 평가 전(원금)
    peak_total: Decimal
    trough_day: Optional[str]
    trough_total: Optional[Decimal]
    recovered_day: Optional[str]
    recovery_days: Optional[int]  # 고점부터 회복 마감까지 거래일 수
    elapsed_days: Optional[int]  # 미회복이면 끝 날까지 경과 거래일 수


def drawdown(days: Sequence[str], totals: Sequence[Decimal], budget: int) -> Drawdown:
    peak, peak_i = Decimal(budget), 0
    worst, w_peak_i, w_peak, w_trough_i = Decimal(0), 0, Decimal(budget), None
    for i, tot in enumerate(totals, start=1):
        if tot >= peak:
            peak, peak_i = tot, i  # 같은 값이면 더 늦은 고점(그 앞 마지막 같은 고점)
            continue
        dd = tot / peak - 1
        if dd < worst:  # 동률이면 처음 닿은 저점을 그대로 둠
            worst, w_peak_i, w_peak, w_trough_i = dd, peak_i, peak, i
    if w_trough_i is None:
        return Drawdown(Decimal(0), None, Decimal(budget), None, None, None, None, None)
    rec_i = next(
        (j for j in range(w_trough_i + 1, len(totals) + 1) if totals[j - 1] >= w_peak),
        None,
    )

    def day(i: int) -> Optional[str]:
        return days[i - 1] if i else None

    if rec_i is None:
        return Drawdown(
            worst,
            day(w_peak_i),
            w_peak,
            day(w_trough_i),
            totals[w_trough_i - 1],
            None,
            None,
            len(totals) - w_peak_i,
        )
    return Drawdown(
        worst,
        day(w_peak_i),
        w_peak,
        day(w_trough_i),
        totals[w_trough_i - 1],
        day(rec_i),
        rec_i - w_peak_i,
        None,
    )


def _streak(flags: Sequence[bool]) -> int:
    best = cur = 0
    for f in flags:
        cur = cur + 1 if f else 0
        best = max(best, cur)
    return best


def _base(
    days: Sequence[str], totals: Sequence[Decimal], budget: int
) -> dict[str, Any]:
    final = totals[-1] if totals else Decimal(budget)
    pnl = final - budget
    under = [t < budget for t in totals]
    return {
        "final_total": final,
        "pnl": pnl,
        "ret": pnl / budget,
        "drawdown": drawdown(days, totals, budget),
        "lowest_pnl": (min(totals) - budget) if totals else Decimal(0),
        "underwater_max": _streak(under),
        "end_recovered": final >= budget,
    }


def summarize_run(r: Run) -> dict[str, Any]:
    days = [d.bar.day for d in r.days]
    totals = [d.total for d in r.days]
    out = _base(days, totals, r.budget)
    last = r.days[-1] if r.days else None
    n = len(r.allocations)
    full = [d.held == n for d in r.days]
    never = [t.k for t in r.tranches if not t.bought]
    out.update(
        realized=last.realized if last else Decimal(0),
        unrealized=last.unrealized if last else Decimal(0),
        end_cash=last.cash if last else Decimal(r.budget),
        end_holding=last.holding_net if last else Decimal(0),
        avail_empty=last.avail_empty if last else Decimal(r.budget),
        never_bought=never,
        never_bought_alloc=sum(r.allocations[k - 1] for k in never),
        full_days=sum(full),
        full_streak=_streak(full),
        avg_holding=(
            sum((d.holding_net / d.total for d in r.days), Decimal(0)) / len(r.days)
            if r.days
            else Decimal(0)
        ),
        buys=sum(1 for f in r.fills if f.side == "buy"),
        sells=sum(1 for f in r.fills if f.side == "sell"),
        rebuys=sum(1 for f in r.fills if f.rebuy),
        unknown_days=r.unknown_days,
        held_end=last.held if last else 0,
    )
    return out


def summarize_hold(h: Hold, days: Sequence[str], budget: int) -> dict[str, Any]:
    out = _base(days, list(h.totals), budget)
    end_hold = out["final_total"] - h.cash
    out.update(
        realized=Decimal(0),
        unrealized=out["pnl"],
        end_cash=h.cash,
        end_holding=end_hold,
        avail_empty=None,
        never_bought=[],
        never_bought_alloc=None,
        full_days=None,
        full_streak=None,
        avg_holding=(
            sum(((t - h.cash) / t for t in h.totals), Decimal(0)) / len(h.totals)
            if h.totals
            else Decimal(0)
        ),
        buys=1 if h.qty else 0,
        sells=0,
        rebuys=0,
        unknown_days=0,
        held_end=None,
    )
    return out


def summarize_cash(days: Sequence[str], budget: int) -> dict[str, Any]:
    totals = [Decimal(budget)] * len(days)
    out = _base(days, totals, budget)
    out.update(
        realized=Decimal(0),
        unrealized=Decimal(0),
        end_cash=Decimal(budget),
        end_holding=Decimal(0),
        avail_empty=None,
        never_bought=[],
        never_bought_alloc=None,
        full_days=None,
        full_streak=None,
        avg_holding=Decimal(0),
        buys=0,
        sells=0,
        rebuys=0,
        unknown_days=0,
        held_end=None,
    )
    return out


def pairs(r: Run) -> list[dict[str, Any]]:
    """매도별 짝 — 판 날 ↔ 같은 회차를 다시 산 날(없으면 끝 종가). 짝별 차이의 합 = 사팔 − 분할 이라고 쓰지 않는다."""
    out = []
    end_close = r.days[-1].bar.close if r.days else None
    for i, f in enumerate(r.fills):
        if f.side != "sell":
            continue
        later = r.fills[i + 1 :]  # noqa: E203
        nxt = next((g for g in later if g.side == "buy" and g.k == f.k), None)
        out.append(
            {
                "k": f.k,
                "sell_day": f.day,
                "sell_px": f.px,
                "qty": f.qty,
                "rebuy_day": nxt.day if nxt else None,
                "rebuy_px": nxt.px if nxt else None,
                "rebuy_qty": nxt.qty if nxt else None,
                "end_close": None if nxt else end_close,
            }
        )
    return out
