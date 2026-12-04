"""비중 경로 모의 — 체결 비용 · 날마다 종가 가치 · 최대낙폭 · 대기 지표(PLAN §3-4 · §3-5 · 판정 §4-2).

```text
시작   S 종가 가치 1 · 069500 100%(u = 1 ÷ I[S] · 현금 m = 0 · 처음 편입 비용 없음)
체결   그날 합성 시가 O* · R = u·O* · W = R + m
       줄일 때 R' = w(W − cR)/(1 − wc) · 늘릴 때 R' = w(W + cR)/(1 + wc)
       비용 = c|R' − R| · m' = W − 비용 − R' · u' = R' ÷ O* (체결 뒤 비중 = w 정확히)
가치   V[S] = 1 · V[t] = u·I[t] + m(t ∈ (S, E]) · 최대낙폭 = 고점 대비 최대 하락(시작 포함 · 양수 크기)
대기   A 확인 체결일 f: S ~ f−1 종가 + f 시가 체결 직전 가치 · 없으면 S ~ E 종가
       놓친 상승 = 끝점 (V_H − V_A) − 저점일 종가 (V_H − V_A)
```
"""

from __future__ import annotations

from typing import Any, Optional, Sequence


def simulate(
    trades: Sequence[tuple[int, float]],
    s: int,
    e: int,
    close: Sequence[float],
    opn: Sequence[float],
    c: float,
) -> dict[str, Any]:
    """한 경로 — 종가 가치(S ~ E) · 체결 직전 시가 가치 · 체결 기록 · 비용 합."""
    plan = dict(trades)
    if len(plan) != len(trades):
        raise ValueError("같은 날 체결이 둘 이상")
    u, m = 1.0 / close[s], 0.0
    values = [1.0]
    pre: dict[int, float] = {}
    log: list[dict[str, Any]] = []
    fees = 0.0
    for t in range(s + 1, e + 1):
        if t in plan:
            w = plan[t]
            r = u * opn[t]
            tot = r + m
            pre[t] = tot
            if w * tot < r:
                r2 = w * (tot - c * r) / (1.0 - w * c)
            else:
                r2 = w * (tot + c * r) / (1.0 + w * c)
            fee = c * abs(r2 - r)
            fees += fee
            m = tot - fee - r2
            u = r2 / opn[t]
            log.append(
                {"t": t, "w": w, "before": r / tot, "fee": fee, "after": tot - fee}
            )
        values.append(u * close[t] + m)
    return {"values": values, "pre": pre, "log": log, "fees": fees}


def hold(s: int, e: int, close: Sequence[float]) -> list[float]:
    """계속 보유 종가 가치(S ~ E)."""
    return [1.0] + [close[t] / close[s] for t in range(s + 1, e + 1)]


def mdd(values: Sequence[float]) -> float:
    """고점 대비 최대 하락(양수 크기 · 시작 포함)."""
    peak = values[0]
    worst = 0.0
    for v in values:
        peak = max(peak, v)
        worst = max(worst, 1.0 - v / peak)
    return worst


def wait(
    vh: Sequence[float],
    va: Sequence[float],
    pre_h: Optional[float],
    pre_a: Optional[float],
    s: int,
    f: Optional[int],
    low_day: int,
) -> dict[str, float]:
    """대기 중 줄인 낙폭 · 놓친 상승(판정 §4-2) — vh · va 는 S 부터의 종가 가치(위치 = t − S)."""
    if f is not None:
        ph = list(vh[: f - s]) + [pre_h]
        pa = list(va[: f - s]) + [pre_a]
        end = pre_h - pre_a
    else:
        ph, pa = list(vh), list(va)
        end = vh[-1] - va[-1]
    at_low = vh[low_day - s] - va[low_day - s]
    return {"reduced": mdd(ph) - mdd(pa), "missed": end - at_low}
