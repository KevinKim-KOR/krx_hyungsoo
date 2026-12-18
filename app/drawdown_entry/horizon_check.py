"""POC8-06 보완 집계 독립 대조(PLAN §16) — 실행 쪽 sample · events · ledger · horizon 을 부르지 않는다.

```text
입력   검산 쪽 verify_calc(코스피 · 봉인 · 분배락 · 구조 · 원가격 창) · 장부 = verify_outcome._acct
기간   연결가격 순수익 · 추가 하락 · 5% 이상 · 원가격 D_h 순평가를 따로 계산 → 보완 기록 값 전부 대조
       정수 · 분수 = 같아야 · 실수 = 1e-12 안 · 20일 = 공식 result.json 칸 · 대기 5일 = 전부 0%
```
"""

from __future__ import annotations

import math
from fractions import Fraction
from pathlib import Path
from typing import Any, Optional

from app.drawdown_entry import verify_calc as VC
from app.drawdown_entry import verify_outcome as VO

HS = (5, 10, 15, 20)
CH = ("lump", "wait", "split5", "split10")
TOL = 1e-12


def _avg(xs: list) -> Optional[float]:
    return math.fsum(xs) / len(xs) if xs else None


def _favg(xs: list) -> Optional[str]:
    if not xs:
        return None
    q = sum(xs, Fraction(0)) / len(xs)
    return f"{q.numerator}/{q.denominator}"


def events(st: dict, src: dict) -> dict[str, Any]:
    I, Op = src["I"], src["O"]
    rows: dict[str, list] = {s: [] for s in VC.SITS}
    for t in st["valid"]:
        ij, o1 = Fraction(I[t]), Fraction(Op[t + 1])
        per = {}
        for h in HS:
            lo = min(Fraction(v) for v in I[t + 1 : t + h + 1])  # noqa: E203
            q = 998 * Fraction(I[t + h]) / (1002 * o1) - 1
            per[h] = (
                q,
                float(q),
                float(min(Fraction(0), lo / ij - 1)),
                20 * lo <= 19 * ij,
            )
        rows[st["situ"][t]].append((st["cl"][t], per))
    out = {}
    for sit, rs in rows.items():
        by = {}
        for h in HS:
            xs = [p[h] for _c, p in rs]
            by[str(h)] = {
                "pos": sum(1 for x in xs if x[0] > 0),
                "neg": sum(1 for x in xs if x[0] < 0),
                "zero": sum(1 for x in xs if x[0] == 0),
                "ret_mean": _avg([x[1] for x in xs]),
                "gain_mean": _avg([x[1] for x in xs if x[0] > 0]),
                "loss_mean": _avg([x[1] for x in xs if x[0] < 0]),
                "a": sum(1 for x in xs if x[3]),
                "drop_mean": _avg([x[2] for x in xs]),
            }
        out[sit] = {"n": len(rs), "clusters": len({c for c, _p in rs}), "by": by}
    return out


def _net(acc: dict, bars: list, h: int) -> Fraction:
    cash, held = 1_000_000_000, 0
    for d, _i, p, q, _how, _sp in acc["log"]:
        if d <= bars[h - 1][0]:
            cash -= q * p * 1002
            held += q
    return Fraction(cash + held * bars[h - 1][4] * 998 - 1_000_000_000, 1_000_000_000)


def ledger(st: dict, raw: dict) -> dict[str, Any]:
    rows: dict[str, list] = {s: [] for s in VC.SITS}
    for t in sorted(raw):
        if raw[t]["kind"] != "clean":
            continue
        bars = raw[t]["bars"]
        per = {}
        for c in CH:
            acc = VO._acct(c, bars)
            per[c] = {h: _net(acc, bars, h) for h in HS}
            if per[c][20] != acc["ret"]:
                raise VC.VerifyStop(f"20일 평가가 장부 끝과 다름 {st['d'][t]} {c}")
        rows[st["situ"][t]].append((st["cl"][t], per))
    out = {}
    for sit, rs in rows.items():
        by: dict[str, Any] = {}
        for c in CH:
            by[c] = {}
            for h in HS:
                xs = [p[c][h] for _cl, p in rs]
                by[c][str(h)] = {
                    "pos": sum(1 for x in xs if x > 0),
                    "neg": sum(1 for x in xs if x < 0),
                    "zero": sum(1 for x in xs if x == 0),
                    "ret_mean": _favg(xs),
                    "gain_mean": _favg([x for x in xs if x > 0]),
                    "loss_mean": _favg([x for x in xs if x < 0]),
                }
        out[sit] = {"n": len(rs), "clusters": len({c for c, _p in rs}), "by": by}
    return out


def compute(base: Path) -> dict[str, Any]:
    src = VC.load(Path(base))
    st = VC.structure(src)
    raw = VC.raw_windows(st, src)
    return {"events": events(st, src), "ledger": ledger(st, raw), "seal": src["seal"]}


def diff(got: Any, want: Any, where: str) -> list[str]:
    """기록(got) 대 독립 값(want) — 실수만 1e-12 · 나머지는 같아야."""
    if isinstance(want, dict):
        if not isinstance(got, dict) or set(got) != set(want):
            return [f"{where} 칸"]
        return [x for k in want for x in diff(got[k], want[k], f"{where}.{k}")]
    if isinstance(want, float) and not isinstance(got, bool):
        ok = isinstance(got, float) and abs(got - want) <= TOL
        return [] if ok else [where]
    if type(got) is not type(want) or got != want:
        return [where]
    return []


def d20(ind: dict, res: dict) -> list[str]:
    """독립 20일 = 공식 result.json(진입 · 방식 표본 · 건수 · 평균) · 대기 5일 = 전부 0%."""
    bad = []
    for sit in VC.SITS:
        f, e = res["freq"][sit]["ranges"]["all"], ind["events"][sit]
        b = e["by"]["20"]
        want = [f["n"], f["clusters"], f["b"], f["a"]]
        if [e["n"], e["clusters"], b["pos"], b["a"]] != want:
            bad.append(f"{sit} 진입 20일 건수")
        for k in ("ret_mean", "drop_mean"):
            if f["n"] and abs(b[k] - f[k]) > TOL:
                bad.append(f"{sit} 진입 20일 {k}")
        g, m = res["ledger"]["summary"][sit]["all"], ind["ledger"][sit]
        if [m["n"], m["clusters"]] != [g["n"], g["clusters"]]:
            bad.append(f"{sit} 방식 표본")
        for c in CH if g["n"] else ():
            if m["by"][c]["20"]["ret_mean"] != g[c]["ret"]:
                bad.append(f"{sit} {c} 20일 평균")
        w5 = m["by"]["wait"]["5"]
        if [w5["zero"], w5["pos"], w5["neg"]] != [m["n"], 0, 0]:
            bad.append(f"{sit} 대기 5일")
    return bad
