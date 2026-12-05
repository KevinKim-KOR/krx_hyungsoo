"""계좌 모의 · 지표 — 체결 식 · 날마다 종가 가치 · 실제 비중 · 연복리 · 최대낙폭 · 해별 · 하락 구간(PLAN §3-4 · §3-5 · §3-6).

```text
체결   그날 합성 시가 O* · R = u·O* · W = R + m
       줄일 때 R' = w(W − cR)/(1 − wc) · 늘릴 때 R' = w(W + cR)/(1 + wc)
       비용 = c|R' − R| · m' = W − 비용 − R' · u' = R' ÷ O* · 움직임 = R' ≠ R(정확 비교)
시작   'open'  = lo 시가 직전 원금 1 · 100%(u = 1 ÷ O*[lo]) · 계획에 lo 가 있으면 그 시가에 체결(확인 구간)
       'close' = lo 종가 원금 1 · 100%(u = 1 ÷ I[lo]) · 계획은 lo 뒤 날만(준비 구간 고정 비중 산출)
가치   V[t] = u·I[t] + m(종가) · 비중 = u·I[t] ÷ V[t] · 시가 거래 직후 가치 = u·O*[t] + m(open 시작만)
낙폭   시작 값 + 종가 가치 · 저점 = 하락 ≥ 최대 − TIE 첫 날 · 고점 = 그 앞 가치 ≥ 최고 − TIE 첫 날 · 회복 = 그 뒤 ≥ 고점 − TIE
```
"""

from __future__ import annotations

import datetime as dt
import math
from typing import Any, Optional, Sequence

from app.drawdown_allocation.protocol import TIE, YEAR_DAYS


def trade(
    u: float, m: float, price: float, w: float, c: float
) -> tuple[float, float, dict[str, Any]]:
    """목표 비중 w 로 한 번 체결 → (u', m', 기록)."""
    r = u * price
    tot = r + m
    if w * tot < r:
        r2 = w * (tot - c * r) / (1.0 - w * c)
    else:
        r2 = w * (tot + c * r) / (1.0 + w * c)
    fee = c * abs(r2 - r)
    m2 = tot - fee - r2
    return (
        r2 / price,
        m2,
        {"target": w, "before": r / tot, "fee": fee, "moved": r2 != r},
    )


def simulate(
    I: Sequence[float],  # noqa: E741 — 연결 종가(설계 기호)
    O: Sequence[float],  # noqa: E741
    lo: int,
    hi: int,
    plan: dict[int, float],
    c: float,
    start: str,
) -> dict[str, Any]:
    """한 경로 — 날마다 종가 가치 · 비중 · 체결 기록 · 비용 합 · (open 시작) 시가 거래 직후 가치."""
    if start == "open":
        u, m, first = 1.0 / O[lo], 0.0, lo
        values: list[float] = []
        weights: list[float] = []
    elif start == "close":
        u, m, first = 1.0 / I[lo], 0.0, lo + 1
        values, weights = [1.0], [1.0]
    else:
        raise ValueError(start)
    fills: list[dict[str, Any]] = []
    after: dict[int, float] = {}
    for t in range(first, hi + 1):
        if t in plan:
            u, m, rec = trade(u, m, O[t], plan[t], c)
            rec["pos"] = t
            fills.append(rec)
        if start == "open":
            after[t] = u * O[t] + m
        v = u * I[t] + m
        values.append(v)
        weights.append(u * I[t] / v)
    return {
        "values": values,
        "weights": weights,
        "fills": fills,
        "fees": math.fsum(f["fee"] for f in fills),
        "trades": sum(1 for f in fills if f["moved"]),
        "after": after,
    }


def mean(xs: Sequence[float]) -> float:
    return math.fsum(xs) / len(xs)


def cagr(end: float, years: float) -> float:
    return end ** (1.0 / years) - 1.0


def drawdown(v: Sequence[float]) -> dict[str, Any]:
    """최대낙폭(양수) · 고점 · 저점 · 회복 위치(v 안 위치 · 회복 없으면 None)."""
    peak = v[0]
    dd = []
    for x in v:
        peak = max(peak, x)
        dd.append(1.0 - x / peak)
    worst = max(dd)
    tr = next(i for i, d in enumerate(dd) if d >= worst - TIE)
    top = max(v[: tr + 1])
    pk = next(i for i in range(tr + 1) if v[i] >= top - TIE)
    rec = next((i for i in range(tr + 1, len(v)) if v[i] >= top - TIE), None)
    return {"mdd": worst, "peak": pk, "trough": tr, "recovery": rec}


def years_table(dates: Sequence[str], values: Sequence[float]) -> list[dict[str, Any]]:
    """달력 해별 — 해 수익 · 해 최대낙폭(시작 = 전해 마지막 종가 가치 · 첫해 = 원금 1)."""
    out = []
    start = 1.0
    i = 0
    while i < len(dates):
        y = dates[i][:4]
        j = i
        while j < len(dates) and dates[j][:4] == y:
            j += 1
        seg = [start] + list(values[i:j])
        out.append(
            {
                "year": y,
                "first": dates[i],
                "last": dates[j - 1],
                "ret": values[j - 1] / start - 1.0,
                "mdd": drawdown(seg)["mdd"],
            }
        )
        start = values[j - 1]
        i = j
    return out


def label(dates: Sequence[str], i: Optional[int]) -> Optional[str]:
    """시작 값 붙인 목록의 위치 → 날짜(0 = 첫날 시가 전)."""
    if i is None:
        return None
    return "start" if i == 0 else dates[i - 1]


def calendar_years(first: str, last: str) -> float:
    days = (dt.date.fromisoformat(last) - dt.date.fromisoformat(first)).days
    return days / YEAR_DAYS
