"""상황 · 추세 — 순수 함수 · 정수 비교 · 판단일까지의 값만(설계 V1 §2 · PLAN V1 §3 · §5 · 판정 Q1 (b)).

```text
판단일   달력 주(ISO · 월 ~ 일)마다 마지막 거래일
모양     앞 10일 = k[j−19 .. j−10] · 최근 10일 = k[j−9 .. j]
         상승 = H2 > H1 그리고 L2 > L1 · 박스 = 2·겹친 길이 ≥ 20일 폭 그리고 '둘 다 낮아짐' 아님 · 폭 0 = 판단 없음
반등     POC7-10 사례(drawdown_reentry.signals.defense · starts 그대로) 안 S < j ≤ S + 60
         · L = min(k[S .. j])
         100·k[j] ≥ 105·L · (S, j] 에 10·k ≥ 11·L 인 날 없음(처음 +10% 회복한 날부터 같은 사례의 반등 끝)
분류     반등 우선 → 상승 · 박스 중 하나만 → 아니면 유보(사유)
추세     60·k[t] > sum(k[t−59 .. t]) = 보유 · 60개 미만 = None
```
"""

from __future__ import annotations

from datetime import date
from typing import Any, Optional, Sequence

from app.drawdown_reentry import signals as SG
from app.regime_compare.protocol import (
    BOX,
    CONFIRM,
    EARLY,
    HORIZON,
    PEAK_DAYS,
    TREND_DAYS,
    WAIT,
    WIN,
)


def week_ends(dates: Sequence[str], first: str, last: str) -> list[int]:
    """[first, last] 안 판단일 위치 — 달력 주마다 그 주의 마지막 거래일."""
    end: dict[tuple[int, int], int] = {}
    for i, d in enumerate(dates):
        y, w, _ = date.fromisoformat(d).isocalendar()
        end[(y, w)] = i
    return [i for i in sorted(end.values()) if first <= dates[i] <= last]


def cases(k: Sequence[int]) -> list[int]:
    """POC7-10 급락 사례 시작 위치(고치지 않고 불러 씀)."""
    return SG.starts(SG.defense(k))


def shape(k: Sequence[int], j: int) -> Optional[dict[str, Any]]:
    """두 10일 범위 — 20개 미만이면 None."""
    if j < 2 * WIN - 1:
        return None
    prev = k[j - 2 * WIN + 1 : j - WIN + 1]  # noqa: E203
    rec = k[j - WIN + 1 : j + 1]  # noqa: E203
    h1, l1, h2, l2 = max(prev), min(prev), max(rec), min(rec)
    total = max(h1, h2) - min(l1, l2)
    overlap = max(0, min(h1, h2) - max(l1, l2))
    down = h2 < h1 and l2 < l1
    box = None if total == 0 else (BOX[0] * overlap >= BOX[1] * total and not down)
    return {
        "h1": h1,
        "l1": l1,
        "h2": h2,
        "l2": l2,
        "overlap": overlap,
        "total": total,
        "up": h2 > h1 and l2 > l1,
        "box": box,
    }


def rebound(k: Sequence[int], j: int, ss: Sequence[int]) -> dict[str, Any]:
    """열린 사례 안 반등 여부 · 사례 시작 · 그날까지 저점 · 처음 +10% 회복 위치."""
    s = next((x for x in ss if x < j <= x + HORIZON), None)
    if s is None:
        return {"case": None, "on": False, "low": None, "first_confirm": None}
    low, first = k[s], None
    for t in range(s + 1, j + 1):
        low = min(low, k[t])
        if first is None and CONFIRM[1] * k[t] >= CONFIRM[0] * low:
            first = t
    on = first is None and EARLY[1] * k[j] >= EARLY[0] * low
    return {"case": s, "on": on, "low": low, "first_confirm": first}


def classify(k: Sequence[int], j: int, ss: Sequence[int]) -> dict[str, Any]:
    """한 판단일의 상황(반등 우선) · 원래 맞은 조건 · 사례 시작 위치."""
    sh = shape(k, j)
    if sh is None:
        return {
            "regime": "defer",
            "why": "short20",
            "up": None,
            "box": None,
            "rebound": None,
            "case": None,
        }
    if j < PEAK_DAYS - 1:
        return {
            "regime": "defer",
            "why": "short60",
            "up": sh["up"],
            "box": sh["box"],
            "rebound": None,
            "case": None,
        }
    rb = rebound(k, j, ss)
    up, box = sh["up"], sh["box"]
    if rb["on"]:
        reg, why = "rebound", None
    elif box is None:
        reg, why = "defer", "flat"
    elif up and box:
        reg, why = "defer", "overlap"
    elif up:
        reg, why = "up", None
    elif box:
        reg, why = "box", None
    else:
        reg, why = "defer", "none"
    return {
        "regime": reg,
        "why": why,
        "up": up,
        "box": box,
        "rebound": rb["on"],
        "case": rb["case"],
        "shape": sh,
        "low": rb["low"],
    }


def trend(k: Sequence[int], t: int) -> Optional[bool]:
    """그날 종가가 당일 포함 60거래일 단순평균보다 높으면 참(정수 비교)."""
    if t < TREND_DAYS - 1:
        return None
    return TREND_DAYS * k[t] > sum(k[t - TREND_DAYS + 1 : t + 1])  # noqa: E203


def pattern(a: Optional[bool], b: Optional[bool]) -> Optional[str]:
    """두 추세 결정 → HH · CH · HC · CC(H = 보유 · C = 현금)."""
    if a is None or b is None:
        return None
    return ("H" if a else "C") + ("H" if b else "C")


def masked(k: Sequence[int], js: Sequence[int], ss: Sequence[int]) -> dict[str, int]:
    """판단일 뒤 종가를 가리고 다시 정한 값과 다른 수(AC1) — 상황 · 사례 시작 · 첫 추세 · 5일째 추세."""
    out = {"regime": 0, "case": 0, "trend1": 0, "trend2": 0}
    for j in js:
        cut = list(k[: j + 1])
        a, b = classify(k, j, ss), classify(cut, j, cases(cut))
        out["regime"] += (a["regime"], a["why"]) != (b["regime"], b["why"])
        out["case"] += a["case"] != b["case"]
        out["trend1"] += trend(k, j) != trend(cut, j)
        t2 = j + WAIT
        if t2 < len(k):
            out["trend2"] += trend(k, t2) != trend(list(k[: t2 + 1]), t2)
    return out
