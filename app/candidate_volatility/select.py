"""짝짓기 · 일간 변동성 · 교체 — 선정 시점 자료(신호일 이하 가격)만 본다(PLAN §3-1 · §3-2 · 판정 M2 ~ M6).

```text
순서     비교 가능 후보 (−1개월, 종목코드) · 기존 = 위 3 · 대체 = 나머지(차순위)
짝       기존 1 → 2 → 3위 순서 · 아직 짝짓지 않은 대체 중 |Fraction(기존) − Fraction(대체)| ≤ τ 인 가장 가까운 하나
         · 차이가 같으면 순위가 높은 대체 · 짝지은 대체는 다시 쓰지 않음
일간     t = s+1 ~ i · float(I[t]) / float(I[t−1]) − 1 · t − 1 · t 모두 행 · 같은 구간 · 유효 연결 종가 · 거래량 > 0
         짝의 두 종목 교집합(한쪽이라도 무거래 · 거래량 미확인이면 그 구간을 양쪽에서 뺌)
기준     공통 n_c · 예정 n_s = i − s · n_c ≥ 0.8 n_s(정수 비교 · 판정 M5)
비교     평균 · 제곱 편차 합 = 입력 부동소수의 정확한 분수 · 대체 제곱 편차 합 < 기존 = 교체(같음 · 큼 = 유지)
```
"""

from __future__ import annotations

import math
from fractions import Fraction
from typing import Any, Optional, Sequence

from app.candidate_compare.population import Data
from app.candidate_volatility.protocol import DAILY_SHARE, N_PICK, TAU


def pairs(order: Sequence[tuple[str, float]]) -> list[dict[str, Any]]:
    """기존 위 3 각각의 짝 — order = 비교 가능 후보 (code, 1개월 수익) · (−수익, 코드) 순."""
    if len(order) < N_PICK:
        raise ValueError("비교 가능 후보가 3개 미만")
    fr = [Fraction(ret) for _, ret in order]
    used: set[int] = set()
    out = []
    for b in range(N_PICK):
        best: Optional[tuple[Fraction, int]] = None
        for a in range(N_PICK, len(order)):
            if a in used:
                continue
            gap = abs(fr[b] - fr[a])
            if gap <= TAU and (best is None or (gap, a) < best):
                best = (gap, a)
        if best is None:
            out.append({"base": order[b][0], "rank": b + 1, "alt": None})
            continue
        gap, a = best
        used.add(a)
        out.append(
            {
                "base": order[b][0],
                "rank": b + 1,
                "alt": order[a][0],
                "alt_rank": a + 1,
                "ret_base": order[b][1],
                "ret_alt": order[a][1],
                "gap": float(gap),
            }
        )
    return out


def _ok_day(data: Data, j: int, t: int, seg: int) -> bool:
    p = data.panel
    v = data.vol[j, t]
    return bool(
        p.has_row[j, t]
        and p.seg[j, t] == seg
        and math.isfinite(float(p.I[j, t]))
        and p.I[j, t] > 0
        and math.isfinite(float(v))
        and v > 0
    )


def _price_day(data: Data, j: int, t: int, seg: int) -> bool:
    p = data.panel
    return bool(
        p.has_row[j, t]
        and p.seg[j, t] == seg
        and math.isfinite(float(p.I[j, t]))
        and p.I[j, t] > 0
    )


def days(data: Data, j: int, s: int, i: int) -> tuple[set[int], set[int]]:
    """(셀 수 있는 날 t, 가격만 갖춘 날 t) — t − 1 · t 모두 조건(창 = s ~ i · 구간 = 신호일 구간)."""
    seg = int(data.panel.seg[j, i])
    ok = {t for t in range(s, i + 1) if _ok_day(data, j, t, seg)}
    px = {t for t in range(s, i + 1) if _price_day(data, j, t, seg)}
    return (
        {t for t in range(s + 1, i + 1) if t in ok and t - 1 in ok},
        {t for t in range(s + 1, i + 1) if t in px and t - 1 in px},
    )


def daily(data: Data, j: int, ts: Sequence[int]) -> list[float]:
    p = data.panel
    return [float(p.I[j, t]) / float(p.I[j, t - 1]) - 1.0 for t in ts]


def sumsq(rets: Sequence[float]) -> Fraction:
    """제곱 편차 합(정확한 분수 · 입력 = 부동소수 수익률)."""
    xs = [Fraction(r) for r in rets]
    mean = sum(xs, Fraction(0)) / len(xs)
    return sum(((x - mean) ** 2 for x in xs), Fraction(0))


def compare(data: Data, jb: int, ja: int, s: int, i: int) -> dict[str, Any]:
    """한 짝 — 공통 일간 날짜 · 자료 기준 · 두 변동성 · 교체 여부."""
    okb, pxb = days(data, jb, s, i)
    oka, pxa = days(data, ja, s, i)
    common = sorted(okb & oka)
    n_s, n_c = i - s, len(common)
    out: dict[str, Any] = {
        "n_sched": n_s,
        "n_price": len(pxb & pxa),
        "n_common": n_c,
        "enough": n_c > 0
        and n_c * DAILY_SHARE.denominator >= DAILY_SHARE.numerator * n_s,
        "sd_base": None,
        "sd_alt": None,
    }
    if not out["enough"]:
        out.update(swap=False, why="SHORT")
        return out
    qb = sumsq(daily(data, jb, common))
    qa = sumsq(daily(data, ja, common))
    out.update(
        sd_base=math.sqrt(float(qb / n_c)),
        sd_alt=math.sqrt(float(qa / n_c)),
        swap=qa < qb,
        why="LOWER" if qa < qb else ("EQUAL" if qa == qb else "HIGHER"),
    )
    return out


def select(
    data: Data, order: Sequence[tuple[str, float]], s: int, i: int
) -> dict[str, Any]:
    """한 범위 · 한 주 — 짝 · 비교 · 변동성 반영 목록(기존 순위 자리에 대체 후보를 넣음)."""
    ci = data.panel.ci
    got = []
    picks = []
    for pr in pairs(order):
        if pr["alt"] is None:
            rec = {**pr, "swap": False, "why": "NO_PAIR"}
        else:
            rec = {**pr, **compare(data, ci[pr["base"]], ci[pr["alt"]], s, i)}
        got.append(rec)
        picks.append(rec["alt"] if rec["swap"] else rec["base"])
    base = [o[0] for o in order[:N_PICK]]
    return {"pairs": got, "picks": picks, "changed": set(picks) != set(base)}
