"""POC8-06 100만 원 네 선택 장부(PLAN §5 · 판정 Q8) — 원가격 D1 ~ D20 · 금액 1/1000원 정수(밀) 정확값.

```text
일괄     D1 시가 · 비용 포함 정수 주          대기    D6 시가 · 같은 방식
5분할    차수 i = 0 ~ 4 · floor_tick(기준가 × (100 − 5i) / 100) · 20만 원
10분할   차수 i = 0 ~ 9 · floor_tick(기준가 × (45 − i) / 45) · 10만 원   (기준가 = D1 원시가)
수량     ⌊예산 × 1000 ÷ (계획가 × 1002)⌋ · 0주 허용(주문 없이 현금)
체결     D1 = 0% 차수만 시가 · D2 ~ D20 = POC8-05 first_buys(시가 < 선 → 시가 · 저가 < 선 → 계획가 · 같음 = 대기)
평가     D1 ~ D19 = 현금 + 보유 × 종가 · D20 = 현금 + 보유 × 종가 × 0.998 · 낙폭 = [원금, D1 ~ D19, D20 순종료액]
```
"""

from __future__ import annotations

from fractions import Fraction
from typing import Any, Optional, Sequence

from app.drawdown_entry import protocol as P
from app.drawdown_entry.sample import Sample, crosses
from app.grid_rebuy.compare import first_buys

CheckRequired = P.CheckRequired
MIL = 1000  # 1원 = 1000 밀


def floor_tick(q: Fraction) -> int:
    """호가 내림(정확 분수) — 2,000원 미만 1원 · 이상 5원(POC7-17 tick 규칙과 같음)."""
    t = 1 if q < 2000 else 5
    return int(q // t) * t


def qty_for(budget: int, price: int) -> int:
    buy, _ = P.COST
    return (budget * MIL) // (price * buy) if price > 0 else 0


def plan(choice: str, base: int) -> list[tuple[int, int, int]]:
    """분할 차수 (차수, 계획가, 수량)."""
    sp = P.SPLITS[choice]
    a, b = sp["num"]
    out = []
    for i in range(sp["levels"]):
        price = floor_tick(Fraction(base * (a + b * i), sp["den"]))
        out.append((i, price, qty_for(sp["budget"], price)))
    return out


def _fills(
    choice: str, bars: Sequence[tuple]
) -> tuple[dict[int, list], Optional[list]]:
    """날짜 위치 → 체결 [(차수, 가격, 수량, 방식)] · 분할이면 차수표."""
    o1 = bars[0][1]
    if choice in ("lump", "wait"):
        i = 0 if choice == "lump" else P.WAIT_DAY - 1
        px = bars[i][1]
        q = qty_for(P.PRINCIPAL, px)
        return ({i: [(0, px, q, "open")]} if q > 0 else {}), None
    if floor_tick(Fraction(o1)) != o1:
        raise CheckRequired(f"D1 시가가 호가 단위가 아님: {bars[0][0]} {o1}")
    lv = plan(choice, o1)
    out: dict[int, list] = {}
    if lv[0][2] > 0:
        out[0] = [(0, o1, lv[0][2], "open")]
    rows = [(k, price, 0, q, 0) for k, price, q in lv[1:] if q > 0]
    pos = {b[0]: i for i, b in enumerate(bars)}
    for k, (d, price, q, how) in sorted(first_buys(rows, bars[1:]).items()):
        out.setdefault(pos[d], []).append((k, price, q, how))
    return out, lv


def account(choice: str, bars: Sequence[tuple]) -> dict[str, Any]:
    """한 판단일 한 선택 — 일별 장부 · 지표(금액 = 밀 정수)."""
    buy, sell = P.COST
    start = P.PRINCIPAL * MIL
    fills, lv = _fills(choice, bars)
    cash, held, vals, log = start, 0, [], []
    for i, (d, _o, _h, _lo, c) in enumerate(bars):
        for k, px, q, how in fills.get(i, []):
            spend = q * px * buy
            cash -= spend
            held += q
            log.append([d, k, px, q, how, spend])
        if cash < 0:
            raise CheckRequired(f"현금 부족(구조상 없음): {choice} {d}")
        if i < len(bars) - 1:
            vals.append(cash + held * c * MIL)
    end = cash + held * bars[-1][4] * sell
    peak, low = start, Fraction(0)
    for v in (*vals, end):
        peak = max(peak, v)
        low = min(low, Fraction(v - peak, peak))
    out: dict[str, Any] = {
        "end": end,
        "pnl": end - start,
        "ret": Fraction(end - start, start),
        "mdd": low,
        "buys": len(log),
        "cash": cash,
        "held": held,
        "log": log,
    }
    if lv is not None:
        possible = sum(q > 0 for _k, _p, q in lv)
        out["plan"] = [list(x) for x in lv]
        out["zero_levels"] = len(lv) - possible
        out["bought_levels"] = len(log)
        out["all_used"] = (
            possible > 0 and len(log) == possible
        )  # 가능 차수가 없으면 '모두 사용' 아님
        out["cash_zero"] = cash == 0
    return out


def windows(s: Sample, raw: dict[int, dict]) -> dict[int, dict[str, Any]]:
    """분배락 없는 원가격 창마다 네 선택."""
    out = {}
    for t in sorted(raw):
        if raw[t]["kind"] != "clean":
            continue
        bars = [tuple(b) for b in raw[t]["bars"]]
        out[t] = {
            "j": s.dates[t],
            "situ": s.situ[t],
            "period": P.period(s.dates[t]),
            "cl": s.cl[t],
            "base": bars[0][1],
            "choices": {c: account(c, bars) for c in P.CHOICES},
        }
    return out


def _avg(xs: Sequence[Fraction]) -> Fraction:
    return sum(xs, Fraction(0)) / len(xs)


def _cl_avg(rs: Sequence[dict], f) -> Fraction:
    by: dict[Any, list] = {}
    for r in rs:
        by.setdefault(r["cl"], []).append(f(r))
    return _avg([_avg(v) for v in by.values()])


def _pick(rs: Sequence[dict], rng: str) -> list[dict]:
    return [r for r in rs if rng in ("all", "cl") or r["period"] == rng]


def _clusters(s: Sample, rs: Sequence[dict], rng: str) -> int:
    cs = {r["cl"] for r in rs}
    if rng in ("A", "B"):
        cs = {c for c in cs if not crosses(s, c)}
    return len(cs)


def summary(s: Sample, win: dict[int, dict]) -> dict[str, Any]:
    """상황 × 범위(전체 · 확인 A · 확인 B · 묶음 같은 비중) × 선택 — 평균 · 최악 · 사용 · 현금 0원."""
    out: dict[str, Any] = {}
    for sit in P.SITS:
        rs = [win[t] for t in sorted(win) if win[t]["situ"] == sit]
        per: dict[str, Any] = {}
        for rng in ("all", "A", "B", "cl"):
            xs = _pick(rs, rng)
            if not xs:
                per[rng] = {"n": 0, "clusters": 0}
                continue
            avg = _cl_avg if rng == "cl" else (lambda v, f: _avg([f(r) for r in v]))
            row: dict[str, Any] = {"n": len(xs), "clusters": _clusters(s, xs, rng)}
            for c in P.CHOICES:
                ch = {
                    "ret": avg(xs, lambda r: r["choices"][c]["ret"]),
                    "mdd": avg(xs, lambda r: r["choices"][c]["mdd"]),
                    "buys": avg(xs, lambda r: Fraction(r["choices"][c]["buys"])),
                    "cash": avg(xs, lambda r: Fraction(r["choices"][c]["cash"], MIL)),
                }
                worst = min(xs, key=lambda r: (r["choices"][c]["pnl"], r["j"]))
                ch["worst"] = [worst["j"], Fraction(worst["choices"][c]["pnl"], MIL)]
                if c in P.SPLITS:
                    for k in ("zero_levels", "bought_levels"):
                        ch[k] = sum(r["choices"][c][k] for r in xs)
                    for k in ("all_used", "cash_zero"):
                        ch[k] = sum(bool(r["choices"][c][k]) for r in xs)
                row[c] = ch
            per[rng] = row
        out[sit] = per
    return out


def _state(dr: Fraction, dm: Fraction) -> str:
    if dr == 0 and dm == 0:
        return "tie"
    if dr >= 0 and dm >= 0:
        return "x"
    if dr <= 0 and dm <= 0:
        return "y"
    return "conflict"


def pairs(s: Sample, win: dict[int, dict]) -> dict[str, Any]:
    """비교 쌍 — 같은 J 차이(수익 = x − y · 낙폭 = x − y 로 얕아지면 양수) · 네 범위 · 묶음 하한."""
    out: dict[str, Any] = {}
    for sit in P.SITS:
        rs = [win[t] for t in sorted(win) if win[t]["situ"] == sit]
        per: dict[str, Any] = {}
        for x, y in P.PAIRS:

            def dr(r, x=x, y=y):
                return r["choices"][x]["ret"] - r["choices"][y]["ret"]

            def dm(r, x=x, y=y):
                return r["choices"][x]["mdd"] - r["choices"][y]["mdd"]

            rngs: dict[str, Any] = {}
            for rng in ("all", "A", "B", "cl"):
                xs = _pick(rs, rng)
                if not xs:
                    rngs[rng] = {"n": 0, "ret": None, "mdd": None, "state": "empty"}
                    continue
                a = _cl_avg(xs, dr) if rng == "cl" else _avg([dr(r) for r in xs])
                b = _cl_avg(xs, dm) if rng == "cl" else _avg([dm(r) for r in xs])
                rngs[rng] = {"n": len(xs), "ret": a, "mdd": b, "state": _state(a, b)}
            days = {
                k: [
                    sum(f(r) > 0 for r in rs),
                    sum(f(r) == 0 for r in rs),
                    sum(f(r) < 0 for r in rs),
                ]
                for k, f in (("ret", dr), ("mdd", dm))
            }
            cl = {k: _clusters(s, _pick(rs, k), k) for k in ("all", "A", "B")}
            enough = all(cl[k] >= P.MIN_CL[k] for k in ("all", "A", "B"))
            states = {rngs[k]["state"] for k in ("all", "A", "B", "cl")}
            if not enough:
                verdict = "sample_short"
            elif states == {"x"}:
                verdict = "x_adv"
            elif states == {"y"}:
                verdict = "y_adv"
            elif "conflict" in states:
                verdict = "conflict"
            elif states == {"tie"}:
                verdict = "tie"
            else:
                verdict = "partial"
            per[f"{x}:{y}"] = {
                "ranges": rngs,
                "days": days,
                "clusters": cl,
                "verdict": verdict,
            }
        out[sit] = per
    return out
