"""창 · 자리 상태 · 가중치 선택(순수 함수 · 자료를 읽지 않음) — PLAN V1 §0-2 · §3-2 · §3-3.

```text
달력     거래일 목록 · 신호 주 = 다음 거래일이 다른 ISO 주인 날(POC7-01 weekly_signals 와 같은 규칙)
청산일   X = 신호 위치 + 1(편입 0일) + 5 거래일 · 결과 사용 가능 = X 다음 거래일 08:00
예정     기준 주 t 앞 신호 주 중 X ≤ t(X 09:00 < t 15:30) · 가장 최근 window 개(오래된 주부터 기록)
자리     NOT_YET(X 다음 거래일이 t 뒤 · 달력 끝) → AFTER_SEALED(봉인 결과 없음) → WEEK · FEW · PRICE → USED
선택     USED < min_valid = 기본값 · 아니면 점수 = (범위별 평균의 평균) · 최고에서 eps 이내 → 순서대로
```
results = {신호일: {"state": USED · WEEK · FEW · PRICE · IMMATURE, "d": {범위: {식: Δ}}(USED 만)}}
"""

from __future__ import annotations

import datetime as dt
from typing import Any, Mapping, Optional, Sequence

from app.candidate_rolling.protocol import (
    CLOSE_AT,
    COMBOS,
    DEFAULT,
    OPEN_AT,
    PUBLISH_AT,
    RANGES,
    TIE_EPS,
    TIE_ORDER,
)

HOLD = 5  # 편입일 = 0일 · 5거래일 뒤 공통 시가(POC7-05 HOLD_DAYS)


def _week(d: str) -> tuple[int, int]:
    y, w, _ = dt.date.fromisoformat(d).isocalendar()
    return y, w


def metas(calendar: Sequence[str]) -> list[dict[str, Any]]:
    """달력의 신호 주마다 청산일 · 그 다음 거래일(달력 밖 = None)."""
    cal = list(calendar)
    out = []
    for i in range(len(cal) - 1):
        if _week(cal[i]) == _week(cal[i + 1]):
            continue
        e2 = i + 1 + HOLD
        out.append(
            {
                "signal": cal[i],
                "exit": cal[e2] if e2 < len(cal) else None,
                "after": cal[e2 + 1] if e2 + 1 < len(cal) else None,
            }
        )
    return out


def slots(ms: Sequence[Mapping[str, Any]], t: str, window: int) -> list[dict[str, Any]]:
    """기준 주 t 의 예정 자리(오래된 주부터) — 청산일 · 결과 사용 가능 시각 · 사용 가능 여부."""
    picked = []
    for m in reversed(ms):
        if m["signal"] >= t:
            continue
        if m["exit"] is None or m["exit"] > t:
            continue
        picked.append(m)
        if len(picked) == window:
            break
    out = []
    for m in reversed(picked):
        after = m["after"]
        out.append(
            {
                "signal": m["signal"],
                "exit": m["exit"],
                "exit_at": f"{m['exit']}T{OPEN_AT}",
                "avail_at": None if after is None else f"{after}T{PUBLISH_AT}",
                "available": after is not None and after <= t,
            }
        )
    return out


def state_of(slot: Mapping[str, Any], results: Mapping[str, Any]) -> str:
    if not slot["available"]:
        return "NOT_YET"
    got = results.get(slot["signal"])
    if got is None or got["state"] == "IMMATURE":
        return "AFTER_SEALED"
    return str(got["state"])


def choose(
    t: str,
    ms: Sequence[Mapping[str, Any]],
    results: Mapping[str, Any],
    window: int,
    min_valid: int,
) -> dict[str, Any]:
    """기준 주 t 의 선택 — 자리 상태 · 쓰는 주 수 · 범위별 평균 · 점수 · 고른 식 · 기본값 여부."""
    sl = slots(ms, t, window)
    for s in sl:
        s["state"] = state_of(s, results)
    used = [s["signal"] for s in sl if s["state"] == "USED"]
    means: dict[str, dict[str, Optional[float]]] = {}
    for r in RANGES:
        means[r] = {}
        for c in COMBOS:
            xs = [float(results[u]["d"][r][c]) for u in used]
            means[r][c] = sum(xs) / len(xs) if xs else None
    score: dict[str, Optional[float]] = {}
    for c in COMBOS:
        ms_c = [means[r][c] for r in RANGES]
        score[c] = None if any(v is None for v in ms_c) else sum(ms_c) / len(ms_c)
    short = len(used) < min_valid
    ties: list[str] = []
    if short:
        chosen = DEFAULT
    else:
        best = max(v for v in score.values() if v is not None)
        ties = [c for c in TIE_ORDER if best - score[c] <= TIE_EPS]
        chosen = ties[0]
    return {
        "signal": t,
        "close_at": f"{t}T{CLOSE_AT}",
        "slots": sl,
        "n_scheduled": len(sl),
        "n_used": len(used),
        "means": means,
        "score": score,
        "ties": ties,
        "chosen": chosen,
        "default": short,
    }


def last_computable(
    t: str,
    ms: Sequence[Mapping[str, Any]],
    results: Mapping[str, Any],
    window: int,
    min_valid: int,
) -> Optional[dict[str, Any]]:
    """t 이하 신호 주 가운데 쓰는 주가 min_valid 이상이었던 가장 최근 주의 선택(없으면 None)."""
    for m in reversed(ms):
        if m["signal"] > t:
            continue
        got = choose(m["signal"], ms, results, window, min_valid)
        if not got["default"]:
            return got
    return None
