"""코스피 신호 · 사례 · 묶음 · A · B 상태 전이 — 순수 함수 · 정수 비교 · 당일까지의 값만(PLAN §3-1 ~ §3-3).

```text
방어   on[t] = 10·k[t] ≤ 9·max(k[t−59 .. t]) · 60개 미만 = None(판단 없음)
사례   on[t] 이고 on[t−1] 이 참이 아님(None = 미충족) · 앞 사례 E 뒤 · E = S + 60
묶음   S 의 60거래일 기준 고점일(같은 값이면 앞날)이 앞 사례 [S, E] 안 → 앞 묶음 · 아니면 새 번호
전이   S = 방어 사건(회복 신호 보지 않음 · 50%) · t ∈ (S, E]:
       A  방어 → 확인 신호 → 100%
       B  조기 복귀 상태에서 k < L_e → 방어(그날 B 회복 신호 보지 않음)
          · 확인 신호 → 100% · 방어 상태 · 조기 미사용 · 조기 신호 → 75%(L_e = 그날 L)
       신호일 t < E 이면 t+1 시가 체결 · t = E 면 기록만
```
신호 배열(early · confirm)은 기본값이 k · L 에서 나오지만, 우선순위 주입 시험을 위해 바꿔 넣을 수 있다.
"""

from __future__ import annotations

from typing import Any, Optional, Sequence

from app.drawdown_reentry.protocol import (
    CONFIRM,
    DROP,
    EARLY,
    HORIZON,
    PEAK_DAYS,
    W_DEF,
    W_EARLY,
    W_FULL,
)


def peaks(k: Sequence[int], w: int = PEAK_DAYS) -> list[Optional[int]]:
    """최근 w 거래일(당일 포함) 최고 종가 · w 개 미만 = None."""
    out: list[Optional[int]] = []
    for t in range(len(k)):
        lo = t - w + 1
        out.append(max(k[lo : t + 1]) if lo >= 0 else None)  # noqa: E203
    return out


def defense(k: Sequence[int], w: int = PEAK_DAYS) -> list[Optional[bool]]:
    num, den = DROP
    out: list[Optional[bool]] = []
    for t, p in enumerate(peaks(k, w)):
        out.append(None if p is None else den * k[t] <= num * p)
    return out


def starts(on: Sequence[Optional[bool]], horizon: int = HORIZON) -> list[int]:
    """사례 시작 — 전날 미충족(None 포함) → 당일 충족 · 앞 사례 E(= S + horizon) 뒤."""
    out: list[int] = []
    nxt = 0
    for t, v in enumerate(on):
        prev = on[t - 1] if t > 0 else None
        if v is True and prev is not True and t >= nxt:
            out.append(t)
            nxt = t + horizon + 1
    return out


def peak_day(k: Sequence[int], s: int, w: int = PEAK_DAYS) -> int:
    """S 의 기준 고점일 — [S − w + 1, S] 의 최고 종가 중 앞날."""
    lo = s - w + 1
    best = lo
    for t in range(lo, s + 1):
        if k[t] > k[best]:
            best = t
    return best


def episodes(k: Sequence[int], ss: Sequence[int], horizon: int = HORIZON) -> list[int]:
    """사례 순서대로 묶음 번호(1부터) — 기준 고점일이 앞 사례 [S, E] 안이면 앞 번호를 잇는다."""
    out: list[int] = []
    for i, s in enumerate(ss):
        if i and ss[i - 1] <= peak_day(k, s) <= ss[i - 1] + horizon:
            out.append(out[-1])
        else:
            out.append((out[-1] + 1) if out else 1)
    return out


def alerts(on: Sequence[Optional[bool]], s: int, e: int) -> int:
    """사례 안 추가 방어 경보 수 — (S, E] 에서 전날 미충족 → 당일 충족."""
    return sum(
        1 for t in range(s + 1, e + 1) if on[t] is True and on[t - 1] is not True
    )


def lows(k: Sequence[int], s: int, e: int) -> dict[int, int]:
    """L[t] = min(k[S .. t])(t ∈ [S, E])."""
    out: dict[int, int] = {}
    m = k[s]
    for t in range(s, e + 1):
        m = min(m, k[t])
        out[t] = m
    return out


def recovery(
    k: Sequence[int], low: dict[int, int], s: int, e: int
) -> tuple[dict[int, bool], dict[int, bool]]:
    """(초기 회복, 추세 확인) 신호 — t ∈ (S, E]."""
    en, ed = EARLY
    cn, cd = CONFIRM
    early = {t: ed * k[t] >= en * low[t] for t in range(s + 1, e + 1)}
    conf = {t: cd * k[t] >= cn * low[t] for t in range(s + 1, e + 1)}
    return early, conf


def walk(
    k: Sequence[int],
    low: dict[int, int],
    s: int,
    e: int,
    early: dict[int, bool],
    conf: dict[int, bool],
) -> dict[str, Any]:
    """A · B 상태 전이 — 체결(시가 위치 · 목표 비중) · 신호일 · 분류."""
    trades_a: list[tuple[int, float]] = [(s + 1, W_DEF)]
    trades_b: list[tuple[int, float]] = [(s + 1, W_DEF)]
    a_full = False
    b_state = "DEF"
    used = False
    l_e: Optional[int] = None
    log: dict[str, Optional[int]] = {
        "early": None,
        "invalid": None,
        "confirm_a": None,
        "confirm_b": None,
    }
    for t in range(s + 1, e + 1):
        if not a_full and conf[t]:
            a_full = True
            log["confirm_a"] = t
            if t < e:
                trades_a.append((t + 1, W_FULL))
        if b_state == "EARLY" and l_e is not None and k[t] < l_e:
            b_state = "DEF"
            log["invalid"] = t
            if t < e:
                trades_b.append((t + 1, W_DEF))
            continue
        if b_state != "FULL" and conf[t]:
            b_state = "FULL"
            log["confirm_b"] = t
            if t < e:
                trades_b.append((t + 1, W_FULL))
        elif b_state == "DEF" and not used and early[t]:
            b_state = "EARLY"
            used = True
            l_e = low[t]
            log["early"] = t
            if t < e:
                trades_b.append((t + 1, W_EARLY))
    split = any(w == W_EARLY for _, w in trades_b)
    if split:
        if any(w == W_DEF for _, w in trades_b[1:]):
            cls = "early_invalid"
        elif any(w == W_FULL for _, w in trades_b):
            cls = "early_confirm"
        else:
            cls = "early_open"
    elif log["early"] == e:
        cls = "early_on_e"
    elif log["confirm_b"] is not None:
        cls = "same_day" if early[log["confirm_b"]] else "confirm_only"
    else:
        cls = "none"
    end = log["confirm_a"] if log["confirm_a"] is not None else e
    low_day = min(range(s, end + 1), key=lambda t: (k[t], t))
    return {
        "trades_a": trades_a,
        "trades_b": trades_b,
        "log": log,
        "split": split,
        "class": cls,
        "low_day": low_day,
        "l_e": l_e,
    }


def decide(k: Sequence[int], s: int, e: int) -> dict[str, Any]:
    """실제 신호(k · L 에서)로 상태 전이."""
    low = lows(k, s, e)
    early, conf = recovery(k, low, s, e)
    return walk(k, low, s, e, early, conf)


def posthoc(k: Sequence[int], peak_s: int, s: int, e: int) -> str:
    """사후 분류(관찰 끝까지 · 신호와 별도 · 앞 조건 우선)."""
    if any(k[t] >= peak_s for t in range(s + 1, e + 1)):
        return "peak"
    return "flat_up" if k[e] >= k[s] else "down"
