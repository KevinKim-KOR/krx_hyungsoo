"""POC8-06 추가 하락 · 20일 뒤 수익 사건과 빈도(PLAN §3-1 · §4-1).

```text
A    20·min(I[J+1 .. J+20]) ≤ 19·I[J]   추가 하락폭 = min(0, min ÷ I[J] − 1)(상한 0)
B    998·I[J+20] > 1002·O*[J+1]          순수익률 = 998·I[J+20] ÷ (1002·O*[J+1]) − 1
둘 다 A 와 B 가 같은 J 에서 함께 참
```
판정은 실수 값을 정확 분수로 바꿔 비교하고, 폭 · 수익률 값은 실수로 남긴다(검산 = 분수 계산 · 1e-12 대조).
"""

from __future__ import annotations

import math
from fractions import Fraction
from typing import Any, Sequence

from app.drawdown_entry import protocol as P
from app.drawdown_entry.sample import Sample, crosses


def day_rows(s: Sample) -> dict[int, dict[str, Any]]:
    """유효 J 마다 상황 · 입력 · 사건(J 뒤 가격은 사건 칸에만)."""
    out: dict[int, dict[str, Any]] = {}
    a_num, a_den = P.EVENT_A
    buy, sell = P.COST
    for t in s.valid:
        x1, x2 = s.x(t)
        ij = Fraction(s.I[t])
        lo = min(Fraction(v) for v in s.I[t + 1 : t + P.H + 1])  # noqa: E203
        o1, i20 = Fraction(s.O[t + 1]), Fraction(s.I[t + P.H])
        a = a_den * lo <= a_num * ij
        b = sell * i20 > buy * o1
        out[t] = {
            "j": s.dates[t],
            "d1": s.dates[t + 1],
            "d20": s.dates[t + P.H],
            "situ": s.situ[t],
            "period": P.period(s.dates[t]),
            "cl": s.cl[t],
            "k": s.k[t],
            "h60": s.h60[t],
            "k5": s.k[t - P.WEAK_LAG],
            "x1": x1,
            "x2": x2,
            "drop": min(0.0, float(lo / ij) - 1.0),
            "ret": float(sell * i20 / (buy * o1)) - 1.0,
            "a": bool(a),
            "b": bool(b),
            "both": bool(a and b),
        }
    return out


def _mean(xs: Sequence[float]) -> float:
    return math.fsum(xs) / len(xs)


def _median(xs: Sequence[float]) -> float:
    v = sorted(xs)
    n = len(v)
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2


def in_range(r: dict, rng: str) -> bool:
    return rng == "all" or r["period"] == rng


def clusters(s: Sample, ts: Sequence[int], rng: str) -> int:
    """묶음 수 — 확인 A · B 별 수에서는 경계(2024-01-01)를 걸친 묶음을 뺀다(전체는 한 번)."""
    cs = {s.cl[t] for t in ts}
    if rng in ("A", "B"):
        cs = {c for c in cs if c is not None and not crosses(s, c)}
    return len(cs)


def freq(s: Sample, rows: dict[int, dict]) -> dict[str, Any]:
    """상황 × 범위(전체 · 준비 · 확인 A · 확인 B) — 발생 수 / 유효 판단일 · 묶음 · 평균 · 중앙값 · 불리한 사례."""
    out: dict[str, Any] = {}
    for sit in P.SITS:
        mine = [t for t in sorted(rows) if rows[t]["situ"] == sit]
        per: dict[str, Any] = {}
        for rng in P.RANGES:
            ts = [t for t in mine if in_range(rows[t], rng)]
            if not ts:
                per[rng] = {"n": 0, "clusters": 0}
                continue
            rs = [rows[t] for t in ts]
            per[rng] = {
                "n": len(ts),
                "clusters": clusters(s, ts, rng),
                **{e: sum(r[e] for r in rs) for e in ("a", "b", "both")},
                "drop_mean": _mean([r["drop"] for r in rs]),
                "drop_median": _median([r["drop"] for r in rs]),
                "ret_mean": _mean([r["ret"] for r in rs]),
                "ret_median": _median([r["ret"] for r in rs]),
            }
        rs = [rows[t] for t in mine]
        worst_drop = sorted(rs, key=lambda r: (r["drop"], r["j"]))[:3]
        worst_ret = sorted(rs, key=lambda r: (r["ret"], r["j"]))[:3]
        out[sit] = {
            "ranges": per,
            "worst_drop": [[r["j"], r["drop"]] for r in worst_drop],
            "worst_ret": [[r["j"], r["ret"]] for r in worst_ret],
            "x1": [min(r["x1"] for r in rs), max(r["x1"] for r in rs)],
            "x2": [min(r["x2"] for r in rs), max(r["x2"] for r in rs)],
            "first": rs[0]["j"],
            "last": rs[-1]["j"],
        }
    return out
