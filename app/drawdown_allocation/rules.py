"""연속 상태 전이 — 평시 100% · 방어 50% · 조기 복귀 75% · 체결 계획 · 사례 기록(PLAN §3-1 · §3-2 · 판정 M1 · §4-1).

```text
방어 사건  on[t] 이 참이고 on[t−1] 이 참이 아님(판단 없음 = 미충족) · on = POC7-10 signals.defense(고치지 않음)
평시      방어 사건 · t ≥ 마지막 100% 체결 위치(시가 적용일 · 그날 종가 포함) → 새 사례 S = t → t+1 시가 50%
사례 안   L = min(k[S..t]) · 같은 날 = 방어 사건 또는 무효화 → 확인 → 조기
          무효화(조기 상태 · k < L_e) → 50% · 방어 사건 날 = 기록 · 회복 신호 보류(새 사례 · 추가 감축 없음)
          확인 → 100%(사례 끝) · 조기(방어 상태 · 사례 안 미사용) → 75%(L_e = 그날 L)
체결      종가 t → 위치 t+1 시가(t+1 = 길이면 축 밖 = 체결 없음 · 기록만) · 목표가 바뀔 때만
```
신호 문턱은 protocol 확정 값(= POC7-10 값 · check_decided 가 대조). 시험은 on · 회복 신호를 주입할 수 있다.
"""

from __future__ import annotations

from typing import Any, Optional, Sequence

from app.drawdown_allocation.protocol import (
    CONFIRM,
    EARLY,
    W_DEF,
    W_EARLY,
    W_FULL,
)
from app.drawdown_reentry import signals as SG

FULL, DEF, EARLY_ON = "FULL", "DEF", "EARLY"
TARGET = {FULL: W_FULL, DEF: W_DEF, EARLY_ON: W_EARLY}


def _early(k: int, low: int) -> bool:
    en, ed = EARLY
    return ed * k >= en * low


def _confirm(k: int, low: int) -> bool:
    cn, cd = CONFIRM
    return cd * k >= cn * low


def _sig(inject: Optional[dict], t: int, name: str, real: bool) -> bool:
    if inject and t in inject and name in inject[t]:
        return bool(inject[t][name])
    return real


def replay(
    k: Sequence[int],
    on: Optional[Sequence[Optional[bool]]] = None,
    inject: Optional[dict[int, dict[str, bool]]] = None,
) -> dict[str, Any]:
    """k 를 날짜순으로 한 번 — 체결 계획 · 사례 · 마지막 상태 · 다음 시가 목표(위치 기준 내부 값).

    inject = {t: {"early": bool, "confirm": bool}} — 시험용 회복 신호 덮어쓰기(상태 조건은 그대로 적용).
    """
    on = SG.defense(k) if on is None else on
    n = len(k)
    pk = SG.peaks(k)
    p0 = next((t for t, v in enumerate(on) if v is not None), None)
    orders: list[dict[str, Any]] = []
    cases: list[dict[str, Any]] = []
    state = FULL
    can_start = 0
    cur: Optional[dict[str, Any]] = None
    low = l_e = 0
    used = False

    def order(t: int, kind: str, w: float) -> None:
        orders.append(
            {"signal": t, "fill": t + 1, "target": w, "kind": kind, "case": len(cases)}
        )

    for t in range(p0 if p0 is not None else n, n):
        prev = on[t - 1] if t > 0 else None
        event = on[t] is True and prev is not True
        if state == FULL:
            if event and t >= can_start:
                cur = {
                    "s": t,
                    "peak": pk[t],
                    "peak_day": SG.peak_day(k, t),
                    "early": None,
                    "invalid": None,
                    "confirm": None,
                    "events": [],
                    "held": [],
                }
                low, l_e, used = k[t], 0, False
                state = DEF
                order(t, "defense", W_DEF)
            continue
        assert cur is not None
        low = min(low, k[t])
        if event:
            cur["events"].append(t)
        if state == EARLY_ON and k[t] < l_e:
            state = DEF
            cur["invalid"] = t
            order(t, "invalid", W_DEF)
            continue
        conf = _sig(inject, t, "confirm", _confirm(k[t], low))
        early = (
            state == DEF and not used and _sig(inject, t, "early", _early(k[t], low))
        )
        if event:
            if conf or early:
                cur["held"].append(t)
            continue
        if conf:
            state = FULL
            cur["confirm"] = t
            order(t, "confirm", W_FULL)
            can_start = t + 1
            cases.append(_close(cur, k))
            cur = None
        elif early:
            state = EARLY_ON
            used = True
            l_e = low
            cur["early"] = t
            order(t, "early", W_EARLY)
    if cur is not None:
        cases.append(_close(cur, k))
    return {
        "p0": p0,
        "n": n,
        "orders": orders,
        "cases": cases,
        "state": state,
        "next_target": TARGET[state],
    }


def _close(c: dict[str, Any], k: Sequence[int]) -> dict[str, Any]:
    """사례 저점일(S ~ 확인 신호일 · 미완료면 마지막 날 · 같은 값이면 앞날)."""
    end = c["confirm"] if c["confirm"] is not None else len(k) - 1
    c["low_day"] = min(range(c["s"], end + 1), key=lambda t: (k[t], t))
    return c


def target_at(orders: list[dict[str, Any]], pos: int) -> float:
    """위치 pos 시가에 적용되는 목표 — 체결 위치 ≤ pos 인 마지막 주문(없으면 100%)."""
    w = W_FULL
    for o in orders:
        if o["fill"] <= pos:
            w = o["target"]
    return w


def held_targets(orders: list[dict[str, Any]], lo: int, hi: int) -> list[float]:
    """lo ~ hi 각 날 종가에 들고 있는 목표(그날 시가 체결 반영)."""
    return [target_at(orders, t) for t in range(lo, hi + 1)]
