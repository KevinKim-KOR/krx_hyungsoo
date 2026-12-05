"""독립 다시 계산 — 실행 쪽 data · rules · account · study 를 부르지 않는 다른 구현(PLAN §4 · §6 · AC1 ~ AC3).

```text
자료     069500 = POC7-10 검산 쪽 bench(봉인 reader + 자체 SQL 원시 시가) · 축 대조 · 코스피 1/100 정수(Decimal)
신호     고점 = 단조 덱(POC7-10 검산 쪽) · 사례마다 다음 사건 찾기(날마다 상태 기계 대신)
         S → 방어 단계에서 첫 (확인 또는 조기 · 방어 사건 날 아님) → 조기 단계에서 첫 (무효화 또는 확인)
         → 무효화 뒤 첫 확인 · 다음 사례 = 복귀 체결 위치 이후 첫 방어 사건
계좌     체결 거래액 x = (wW − R) ÷ (1 ± wc) 꼴 · 구간마다 numpy 로 가치 · 최대낙폭 = 누적 최대
판정 값  LIT = PLAN 판정 원문 사본(protocol 을 읽지 않음 · 요약 · 판정은 verify_sum)
```
"""

from __future__ import annotations

import datetime as dt
from itertools import accumulate
from typing import Any, Optional

import numpy as np

from app.drawdown_reentry import verify_calc as PV

# PLAN 판정(2026-12-04) §2 · §3 값을 검산 쪽에 따로 옮긴 사본 — protocol 값과 다르면 확인 필요(verify_sum)
LIT = {
    "peak_days": 60,
    "drop": [9, 10],
    "early": [105, 100],
    "confirm": [11, 10],
    "weights": [0.5, 0.75, 1.0],
    "costs": {"cost0": 0.0, "cost20": 0.002, "cost40": 0.004},
    "base": "cost20",
    "check": "cost40",
    "split": "2021-01-01",
    "year_days": 365.25,
    "t1_mdd_fix": 0.03,
    "t2_cagr_fix": -0.005,
    "t3_cagr_hold": -0.015,
    "t4_mdd_hold": 0.0,
    "t5_expo": 0.05,
    "min_complete": 1,
}
HALF, THREE, ONE = LIT["weights"]
TIE = 1e-12
bench = PV.bench
line = PV.line


def first(seq: Any) -> Optional[int]:
    return next(iter(seq), None)


# ── 신호 · 사례(사건 찾기) ────────────────────────────────────────────────


def defense(k: list[int]) -> list[Optional[bool]]:
    return [None if p is None else 10 * v <= 9 * p for v, p in zip(k, PV._peaks(k))]


def _peak_day(k: list[int], s: int) -> int:
    win = k[s - LIT["peak_days"] + 1 : s + 1]  # noqa: E203
    return s - len(win) + 1 + win.index(max(win))


def cases(k: list[int], on: list[Optional[bool]]) -> list[dict[str, Any]]:
    """사례 목록 — 각 사례의 사건 위치(감축 S · 조기 · 무효화 · 확인 · 사례 중 방어 사건 · 보류)."""
    n = len(k)
    ev = [on[t] is True and (t == 0 or on[t - 1] is not True) for t in range(n)]
    out = []
    frm = 0
    while True:
        s = first(t for t in range(frm, n) if ev[t])
        if s is None:
            return out
        lows = list(accumulate(k[s:], min))  # lows[x − s]

        def conf(x: int) -> bool:
            return 10 * k[x] >= 11 * lows[x - s]

        def ear(x: int) -> bool:
            return 100 * k[x] >= 105 * lows[x - s]

        a = first(x for x in range(s + 1, n) if not ev[x] and (conf(x) or ear(x)))
        early = inv = cf = None
        if a is not None and conf(a):
            cf = a
        elif a is not None:
            early = a
            l_e = lows[a - s]
            b = first(
                x for x in range(a + 1, n) if k[x] < l_e or (conf(x) and not ev[x])
            )
            if b is not None and k[b] < l_e:
                inv = b
                cf = first(x for x in range(b + 1, n) if conf(x) and not ev[x])
            else:
                cf = b
        end = cf if cf is not None else n - 1
        evs = [x for x in range(s + 1, end + 1) if ev[x]]
        held = []
        for x in evs:
            if x == inv:
                continue
            if early is None or x < early:
                hit = conf(x) or ear(x)
            else:
                hit = conf(x)
            if hit:
                held.append(x)
        low_rel = min(range(end - s + 1), key=lambda i: (k[s + i], i))
        out.append(
            {"s": s, "early": early, "invalid": inv, "confirm": cf, "events": evs,
             "held": held, "peak_day": _peak_day(k, s), "low_day": s + low_rel}
        )  # fmt: skip
        if cf is None:
            return out
        frm = cf + 1


def orders(cs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """사건 → 체결 계획(신호 위치 · 체결 위치 = 다음 · 목표 · 종류 · 사례 번호)."""
    out = []
    for i, c in enumerate(cs):
        for kind, w in (
            ("defense", HALF),
            ("early", THREE),
            ("invalid", HALF),
            ("confirm", ONE),
        ):
            t = c["s"] if kind == "defense" else c[kind]
            if t is not None:
                out.append(
                    {"kind": kind, "signal": t, "fill": t + 1, "target": w, "case": i}
                )
    return sorted(out, key=lambda o: o["signal"])  # fmt: skip


def held_at(od: list[dict[str, Any]], pos: int) -> float:
    w = ONE
    for o in od:
        if o["fill"] <= pos:
            w = o["target"]
    return w


# ── 계좌(numpy 구간) ───────────────────────────────────────────────────────


def path(
    I_: list[float], O_: list[float], lo: int, hi: int, plan: dict[int, float],
    c: float, opening: bool,
) -> dict[str, Any]:  # fmt: skip
    """한 경로 — opening = lo 시가 직전 원금 1(확인 구간) · 아니면 lo 종가 원금 1(준비 구간)."""
    ci = np.asarray(I_[lo : hi + 1], dtype=float)  # noqa: E203
    u = 1.0 / (O_[lo] if opening else I_[lo])
    cash = 0.0
    vals = np.empty(len(ci))
    shares = np.empty(len(ci))
    after: dict[int, float] = {}
    fills = []
    begin = lo if opening else lo + 1
    if not opening:
        vals[0], shares[0] = 1.0, u
    pts = sorted(p for p in plan if begin <= p <= hi)
    cur = begin
    for p in pts + [hi + 1]:
        seg = slice(cur - lo, p - lo)
        vals[seg] = u * ci[seg] + cash
        shares[seg] = u
        if p > hi:
            break
        w = plan[p]
        held = u * O_[p]
        tot = held + cash
        gap = w * tot - held
        x = gap / (1.0 + w * c) if gap >= 0 else gap / (1.0 - w * c)
        fee = c * abs(x)
        u += x / O_[p]
        cash -= x + fee
        fills.append(
            {"pos": p, "target": w, "before": held / tot, "fee": fee, "moved": x != 0.0,
             "tiny": abs(x) <= TIE * tot}
        )  # fmt: skip
        cur = p
    if opening:  # 그날 시가 거래 직후 = 그날 종가에 든 수량 × 시가 + 그날 현금
        money = vals - shares * ci
        after = {
            p: float(shares[p - lo] * O_[p] + money[p - lo]) for p in range(lo, hi + 1)
        }
    wts = shares * ci / vals
    return {
        "values": vals.tolist(), "weights": wts.tolist(), "fills": fills,
        "fees": float(sum(f["fee"] for f in fills)), "trades": sum(1 for f in fills if f["moved"]),
        "after": after,
    }  # fmt: skip


def dd(v: list[float]) -> dict[str, Any]:
    a = np.asarray(v, dtype=float)
    top = np.maximum.accumulate(a)
    d = 1.0 - a / top
    worst = float(d.max())
    tr = int(np.argmax(d >= worst - TIE))
    pv = float(a[: tr + 1].max())
    pk = int(np.argmax(a[: tr + 1] >= pv - TIE))
    later = np.nonzero(a[tr + 1 :] >= pv - TIE)[0]  # noqa: E203
    rec = int(later[0]) + tr + 1 if len(later) else None
    return {"mdd": worst, "peak": pk, "trough": tr, "recovery": rec}


def years(first_day: str, last_day: str) -> float:
    gap = dt.date.fromisoformat(last_day) - dt.date.fromisoformat(first_day)
    return gap.days / LIT["year_days"]
