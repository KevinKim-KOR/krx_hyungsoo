"""주 비교표 — 한 판단일 = 독립 모의 계좌 · 세 선택(바로 진입 · 한 주 대기 · 추세 확인) · 요약(설계 V1 §3 ~ §5 · PLAN V1 §5 · §7).

```text
제외     1 · 6일째 시가(유한 양수 · 체결 가능) · 1 ~ 10일째 종가 · 판단일 ~ 10일째 연결 구간 하나 · 판단일 · 5일째 추세 신호
거래     시작 = 현금 100 · 매수 x = W ÷ (1 + c) · 수량 = x ÷ O* · 매도 = 수량 × O* × (1 − c) · c = 0.002 편도
평가     1 ~ 9일째 = 현금 + 수량 × I · 10일째 = 현금 + 수량 × I × (1 − c)(남은 보유 순청산)
낙폭     [100, 1 ~ 9일째, 10일째 순청산] 의 앞선 최고액 대비 가장 깊은 비율(음수 · 없으면 0.0)
요약     앞섬 · 동률 · 뒤짐(|차| ≤ 1e-12) · 평균 = math.fsum ÷ n · 가장 불리한 주 · 낙폭 가장 깊은 주 = 같으면 앞 날짜
```
"""

from __future__ import annotations

import math
from collections import Counter
from typing import Any, Optional, Sequence

from app.drawdown_reentry.data import Line
from app.regime_compare.protocol import (
    CHOICES,
    COST,
    GROUPS,
    HOLD,
    PRINCIPAL,
    TIE,
    WAIT,
)
from app.regime_compare.regimes import pattern, trend


def _fin(v: Any) -> bool:
    return isinstance(v, float) and math.isfinite(v) and v > 0


def missing(line: Line, j: int) -> Optional[str]:
    """세 선택 공통 제외 사유(없으면 None)."""
    if j + HOLD >= len(line.dates):
        return "10일째 자료 없음(축 끝)"
    for d in (1, WAIT + 1):
        t = j + d
        if not (_fin(line.O[t]) and line.ok[t]):
            return f"{d}일째 시가 · 체결 가능 근거 없음"
    for d in range(1, HOLD + 1):
        t = j + d
        if not (line.row[t] and _fin(line.I[t])):
            return f"{d}일째 종가 없음"
    segs = {line.seg[t] for t in range(j, j + HOLD + 1)}
    if len(segs) != 1 or min(segs) < 0:
        return "연결 구간이 바뀜"
    if trend(line.k, j) is None or trend(line.k, j + WAIT) is None:
        return "추세 신호 자료 부족"
    return None


def mdd(vals: Sequence[float]) -> float:
    peak, worst = vals[0], 0.0
    for v in vals:
        peak = max(peak, v)
        worst = min(worst, v / peak - 1.0)
    return worst


def path(line: Line, j: int, plan: dict[int, bool]) -> dict[str, Any]:
    """plan = {거래일 d: 목표 보유 여부} — 그날 시가에 필요한 거래만 · 10일째 순청산."""
    cash, units = PRINCIPAL, 0.0
    vals, fills = [PRINCIPAL], []
    for d in range(1, HOLD + 1):
        t = j + d
        want = plan.get(d)
        if want is True and units == 0.0:
            x = cash / (1.0 + COST)
            units, cash = x / line.O[t], 0.0
            fills.append(["매수", d, line.dates[t]])
        elif want is False and units > 0.0:
            cash, units = units * line.O[t] * (1.0 - COST), 0.0
            fills.append(["매도", d, line.dates[t]])
        if d < HOLD:
            vals.append(cash + units * line.I[t])
    end_sell = units > 0.0
    final = cash + units * line.I[j + HOLD] * (1.0 - COST) if end_sell else cash
    vals.append(final)
    return {
        "ret": final / PRINCIPAL - 1.0,
        "mdd": mdd(vals),
        "trades": len(fills) + int(end_sell),
        "fills": fills,
        "end_sell": end_sell,
        "values": vals,
    }


def plans(line: Line, j: int) -> dict[str, dict[int, bool]]:
    a, b = trend(line.k, j), trend(line.k, j + WAIT)
    return {
        "now": {1: True},
        "wait": {WAIT + 1: True},
        "trend": {1: bool(a), WAIT + 1: bool(b)},
    }


def week(
    line: Line, j: int, cls: dict[str, Any], case_day: Optional[str]
) -> dict[str, Any]:
    """한 판단일 근거 행(제외 아님이 앞에서 확인됨)."""
    got = {c: path(line, j, p) for c, p in plans(line, j).items()}
    sh = cls["shape"]
    return {
        "j": line.dates[j],
        "regime": cls["regime"],
        "why": cls["why"],
        "met": {"up": cls["up"], "box": cls["box"], "rebound": cls["rebound"]},
        "case": case_day,
        "shape": {k: sh[k] / 100 for k in ("h1", "l1", "h2", "l2", "overlap", "total")},
        "pattern": pattern(trend(line.k, j), trend(line.k, j + WAIT)),
        "px": {
            "open1": line.O[j + 1],
            "open6": line.O[j + WAIT + 1],
            "close": [line.I[j + d] for d in range(1, HOLD + 1)],
            "days": [line.dates[j + d] for d in range(1, HOLD + 1)],
        },
        **got,
        "diff": got["now"]["ret"] - got["wait"]["ret"],
    }


def _mean(xs: Sequence[float]) -> Optional[float]:
    return math.fsum(xs) / len(xs) if xs else None


def _first_min(rows: Sequence[dict[str, Any]], key: Any) -> Optional[dict[str, Any]]:
    """최솟값 주 — 같으면 앞 날짜(rows 는 날짜 순)."""
    best = None
    for r in rows:
        if best is None or key(r) < key(best):
            best = r
    return best


def _vs(rows: Sequence[dict[str, Any]], other: str, same: str) -> dict[str, Any]:
    """추세가 다른 선택과 행동이 달랐던 주 · 그 주의 비용 후 차이(추세 − 그 선택) 평균."""
    diff = [r for r in rows if r["pattern"] != same]
    d = [r["trend"]["ret"] - r[other]["ret"] for r in diff]
    return {"weeks": len(diff), "diff_mean": _mean(d)}


def summary(rows: Sequence[dict[str, Any]], cases: Optional[int]) -> dict[str, Any]:
    """한 행(상황 · 전체)의 요약 — 반올림 없음."""
    n = len(rows)
    diffs = [r["diff"] for r in rows]
    worst = _first_min(rows, lambda r: r["diff"])
    out: dict[str, Any] = {
        "weeks": n,
        "cases": cases,
        "ahead": sum(1 for x in diffs if x > TIE),
        "tie": sum(1 for x in diffs if abs(x) <= TIE),
        "behind": sum(1 for x in diffs if x < -TIE),
        "diff_mean": _mean(diffs),
        "ret_mean": {c: _mean([r[c]["ret"] for r in rows]) for c in CHOICES},
        "mdd_mean": {c: _mean([r[c]["mdd"] for r in rows]) for c in CHOICES},
        "trades_mean": {
            c: _mean([float(r[c]["trades"]) for r in rows]) for c in CHOICES
        },
        "worst": (
            None
            if worst is None
            else {
                "j": worst["j"],
                "now": worst["now"]["ret"],
                "wait": worst["wait"]["ret"],
                "diff": worst["diff"],
            }
        ),
        "deepest": {},
        "why": dict(sorted(Counter(r["why"] for r in rows if r["why"]).items())),
        "trend_vs_now": _vs(rows, "now", "HH"),
        "trend_vs_wait": _vs(rows, "wait", "CH"),
    }
    m = out["mdd_mean"]
    out["mdd_diff"] = None if n == 0 else m["now"] - m["wait"]
    for c in CHOICES:
        r = _first_min(rows, lambda x, c=c: x[c]["mdd"])
        out["deepest"][c] = (
            None if r is None else {"j": r["j"], "mdd": r[c]["mdd"], "ret": r[c]["ret"]}
        )
    return out


def summaries(rows: Sequence[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """반등 · 상승 · 박스 · 유보 · 전체(유보 포함) — 반등 행은 서로 다른 급락 사례 수."""
    out = {}
    for g in GROUPS:
        sel = [r for r in rows if g == "all" or r["regime"] == g]
        cases = len({r["case"] for r in sel}) if g == "rebound" else None
        out[g] = summary(sel, cases)
    return out
