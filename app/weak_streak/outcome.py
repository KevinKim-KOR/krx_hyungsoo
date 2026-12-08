"""성과 — 잠금 뒤 공식 실행에서만 부른다. 쌍마다 D20 · 쌍 차이 · 주 값(PLAN §3 · 판정 §2-2).

```text
D20      min(0, min_k=1..20 연결 종가(D+k) ÷ 연결 종가(D) − 1) · D+k = 069500 축의 다음 k번째 거래일
쌍 차이  약세 전환 D20 − 연속 약세 D20(양수 = 연속 약세 쪽 하락폭이 더 큼)
주 값    그 주 평가 가능한 쌍 차이의 평균(정확한 합 math.fsum ÷ 쌍 수) · 평가 가능한 쌍이 없으면 빈 자리
보류     표본(population)에서 정한 보류 사유를 그대로 따른다 · 여기서 다시 고르지 않는다
```
"""

from __future__ import annotations

import math
from typing import Any, Optional

import numpy as np

from app.entry_timing import data as DA
from app.weak_streak import protocol as P

CheckRequired = P.CheckRequired


def mean(xs: list[float]) -> Optional[float]:
    return math.fsum(xs) / len(xs) if xs else None


def d20(p: DA.Panel, j: int, i: int) -> float:
    """기준 연결 종가 대비 이후 20거래일 연결 종가 수익률의 최솟값과 0 중 작은 값."""
    base = float(p.I[j, i])
    path = [float(p.I[j, i + k]) for k in range(1, P.HORIZON + 1)]
    if not (
        np.isfinite(base) and base > 0 and all(np.isfinite(x) and x > 0 for x in path)
    ):
        raise CheckRequired(
            f"{p.codes[j]} {p.axis[i]} D20 가격이 표본의 평가 가능 판정과 다름"
        )
    return min(0.0, min(x / base - 1.0 for x in path))


def week_outcome(p: DA.Panel, ci: dict, i: int, v: Optional[dict]) -> dict[str, Any]:
    """한 주 한 변형 — 쌍마다 [전환 D20, 연속 D20, 차이] · 보류 쌍 = None."""
    rows: list[Optional[list[float]]] = []
    for pr in (v or {}).get("pairs", []):
        if pr["hold"] is not None:
            rows.append(None)
            continue
        jt, jq = ci[pr["turn"][0]], ci[pr["persist"][0]]
        if (
            int(p.seg[jt, i]) != pr["turn_seg"]
            or int(p.seg[jq, i]) != pr["persist_seg"]
        ):
            raise CheckRequired(f"{p.axis[i]} 짝의 가격 구간이 표본 기록과 다름")
        a, b = d20(p, jt, i), d20(p, jq, i)
        rows.append([a, b, a - b])
    ok = [r for r in rows if r is not None]
    return {
        "pairs": rows,
        "n": len(ok),
        "value": mean([r[2] for r in ok]),
        "turn": mean([r[0] for r in ok]),
        "persist": mean([r[1] for r in ok]),
    }


def evaluate(p: DA.Panel, weeks: list[dict]) -> dict[str, list[dict]]:
    """두 변형 모두 — {변형: [주 성과(신호일 · 하위 구간 포함)]}(주 순서 = 표본 순서)."""
    ci = {c: j for j, c in enumerate(p.codes)}
    pos = {d: n for n, d in enumerate(p.axis)}
    out: dict[str, list[dict]] = {v: [] for v in P.VARIANTS}
    for w in weeks:
        i = pos[w["signal"]]
        for name in P.VARIANTS:
            v = w["variants"][name] if w["status"] == "OK" else None
            got = week_outcome(p, ci, i, v)
            out[name].append({"signal": w["signal"], "sub": w["sub"], **got})
    return out
