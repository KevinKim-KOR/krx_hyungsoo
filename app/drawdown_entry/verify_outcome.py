"""POC8-06 독립 다시 계산 · 결과 쪽(PLAN §7) — 시간순 ML · 100만 원 장부(실행 쪽 model · ledger 를 부르지 않는다).

```text
ML     같은 고정 설정으로 scikit-learn 을 따로 불러 다시 적합(predict_proba) · Brier · 구간 · 조건 따로 계산
장부   1/1000원 정수 · 첫 매수 규칙 · 호가 내림 · 낙폭 따로 구현
```
입력 · 구조 · 사건 · 빈도 · 사전 집계는 verify_calc(파일 크기 상한으로 나눔).
"""

from __future__ import annotations

import math
import warnings
from fractions import Fraction
from typing import Any, Optional

from app.drawdown_entry import protocol as P
from app.drawdown_entry.verify_calc import EVS, SITS, VerifyStop, _period, crosses


# ── ML(따로 부름) ──────────────────────────────────────────────────────────────────
def _fit(xs: list, ys: list[int]) -> tuple[dict, Any]:
    n, pos = len(ys), sum(ys)
    if n == 0:
        return {"ok": False, "why": "no_rows", "n": 0, "pos": 0}, None
    if pos == 0 or pos == n:
        return {"ok": False, "why": "one_class", "n": n, "pos": pos}, None
    import numpy as np
    from sklearn.exceptions import ConvergenceWarning
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler

    a = np.asarray(xs, dtype=float)
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        sc = StandardScaler().fit(a)
        lr = LogisticRegression(
            C=1.0,
            l1_ratio=0.0,
            solver="lbfgs",
            max_iter=1000,
            fit_intercept=True,
            class_weight=None,
        )
        lr.fit(sc.transform(a), np.asarray(ys, dtype=int))
    if any(issubclass(x.category, ConvergenceWarning) for x in w):
        return {"ok": False, "why": "convergence", "n": n, "pos": pos}, None
    info = {
        "ok": True,
        "n": n,
        "pos": pos,
        "mean": [float(v) for v in sc.mean_],
        "scale": [float(v) for v in sc.scale_],
        "coef": [float(v) for v in lr.coef_[0]],
        "intercept": float(lr.intercept_[0]),
        "n_iter": int(lr.n_iter_[0]),
        "warnings": sorted({f"{x.category.__name__}: {x.message}"[:200] for x in w}),
    }

    def predict(x1: float, x2: float) -> float:
        return float(
            lr.predict_proba(sc.transform(np.asarray([[x1, x2]], dtype=float)))[0, 1]
        )

    return info, predict


def _bin(p: float) -> int:
    q = Fraction(p)
    return 0 if 3 * q < 1 else (1 if 3 * q < 2 else 2)


def _bins(rows: list[dict], key: str) -> list[dict]:
    out = []
    for b in (0, 1, 2):
        rs = [r for r in rows if _bin(r[key]) == b]
        if not rs:
            out.append(
                {
                    "n": 0,
                    "clusters": 0,
                    "pos": 0,
                    "mean": None,
                    "rate": None,
                    "gap": None,
                }
            )
            continue
        mean, pos = math.fsum(r[key] for r in rs) / len(rs), sum(r["y"] for r in rs)
        out.append(
            {
                "n": len(rs),
                "clusters": len({r["cl"] for r in rs}),
                "pos": pos,
                "mean": mean,
                "rate": pos / len(rs),
                "gap": mean - pos / len(rs),
            }
        )
    return out


def _metrics(st: dict, preds: list[dict], rng: str) -> dict:
    rows = [r for r in preds if rng == "all" or r["period"] == rng]
    cs = {r["cl"] for r in rows}
    if rng != "all":
        cs = {c for c in cs if not crosses(st, c)}
    out: dict[str, Any] = {
        "n": len(rows),
        "clusters": len(cs),
        "pos": sum(r["y"] for r in rows),
    }
    out["missing"] = sum(r["base"] is None or r["model"] is None for r in rows)
    if not rows or out["missing"]:
        return {
            **out,
            "brier": None,
            "brier_cl": None,
            "gap": None,
            "bins": None,
            "base_bins": None,
        }

    def br(rs, key):
        return math.fsum((r[key] - r["y"]) ** 2 for r in rs) / len(rs)

    groups: dict[int, list] = {}
    for r in rows:
        groups.setdefault(r["cl"], []).append(r)
    out["brier"] = {key: br(rows, key) for key in ("base", "model")}
    out["brier_cl"] = {
        key: math.fsum(br(v, key) for v in groups.values()) / len(groups)
        for key in ("base", "model")
    }
    out["gap"] = {
        key: math.fsum(r[key] for r in rows) / len(rows) - out["pos"] / len(rows)
        for key in ("base", "model")
    }
    out["bins"], out["base_bins"] = _bins(rows, "model"), _bins(rows, "base")
    return out


def _gap_ok(g: Optional[float]) -> bool:
    return g is not None and 10 * Fraction(abs(g)) <= 1


def ml(st: dict, ev: dict[int, dict]) -> tuple[dict, dict]:
    d = st["d"]
    firsts = {
        y: next(t for t in range(st["n"]) if d[t][:4] == str(y))
        for y in range(2021, 2027)
    }
    res, preds_all = {}, {}
    for sit in SITS:
        res[sit] = {}
        mine = [t for t in st["valid"] if st["situ"][t] == sit]
        for e in EVS:
            years, preds = {}, []
            for y, first in firsts.items():
                tr = [t for t in mine if t + 20 < first]
                te = [t for t in mine if d[t][:4] == str(y)]
                ys = [int(ev[t][e]) for t in tr]
                base = sum(ys) / len(ys) if ys else None
                info, pr = _fit([[ev[t]["x1"], ev[t]["x2"]] for t in tr], ys)
                years[str(y)] = {
                    "train": len(tr),
                    "train_pos": sum(ys),
                    "train_last_j": d[tr[-1]] if tr else None,
                    "test": len(te),
                    "status": (
                        "no_test" if not te else ("ok" if info["ok"] else info["why"])
                    ),
                    "base": base,
                    "fit": info,
                }
                for t in te:
                    preds.append(
                        {
                            "j": d[t],
                            "y": int(ev[t][e]),
                            "base": base,
                            "model": pr(ev[t]["x1"], ev[t]["x2"]) if pr else None,
                            "cl": st["cl"][t],
                            "period": _period(d[t]),
                        }
                    )
            final, _ = _fit(
                [[ev[t]["x1"], ev[t]["x2"]] for t in mine],
                [int(ev[t][e]) for t in mine],
            )
            rng = {k: _metrics(st, preds, k) for k in ("all", "A", "B")}
            al = rng["all"]
            c2 = (
                al["clusters"] >= 4
                and rng["A"]["clusters"] >= 2
                and rng["B"]["clusters"] >= 2
            )
            c3 = al["n"] > 0 and all(rng[k]["missing"] == 0 for k in rng)
            six = (
                []
                if not c3
                else [
                    v
                    for k in ("all", "A", "B")
                    if rng[k]["n"]
                    for v in (
                        rng[k]["brier"]["model"] < rng[k]["brier"]["base"],
                        rng[k]["brier_cl"]["model"] < rng[k]["brier_cl"]["base"],
                    )
                ]
            )
            c4 = c3 and len(six) == 6 and all(six)
            c5 = c3 and _gap_ok(al["gap"]["model"])
            cond = [
                {
                    "no": 1,
                    "ok": final["ok"],
                    "why": None if final["ok"] else final["why"],
                },
                {"no": 2, "ok": c2, "why": None if c2 else "cluster_short"},
                {"no": 3, "ok": c3, "why": None if c3 else "missing_pred"},
                {"no": 4, "ok": c4, "why": None if c4 else "no_gain", "six": six},
                {"no": 5, "ok": c5, "why": None if c5 else "calibration"},
            ]
            res[sit][e] = {
                "years": years,
                "ranges": rng,
                "final": final,
                "train_range": {
                    "x1": [
                        min(ev[t]["x1"] for t in mine),
                        max(ev[t]["x1"] for t in mine),
                    ],
                    "x2": [
                        min(ev[t]["x2"] for t in mine),
                        max(ev[t]["x2"] for t in mine),
                    ],
                    "first": d[mine[0]],
                    "last": d[mine[-1]],
                    "last_label_day": d[mine[-1] + 20],
                },
                "conditions": cond,
                "show": all(c["ok"] for c in cond),
            }
            preds_all.update({(sit, e, p["j"]): p for p in preds})
    return res, preds_all


# ── 장부(따로 구현) ─────────────────────────────────────────────────────────────────
def _tick_down(q: Fraction) -> int:
    t = 5 if q >= 2000 else 1
    return (q.numerator // (q.denominator * t)) * t


def _qty(budget: int, px: int) -> int:
    return budget * 1000 // (px * 1002)


def _acct(choice: str, bars: list[tuple]) -> dict:
    o1 = bars[0][1]
    fills: dict[int, list] = {}
    levels = None
    if choice == "lump" or choice == "wait":
        i = 0 if choice == "lump" else 5
        q = _qty(1_000_000, bars[i][1])
        if q:
            fills[i] = [(0, bars[i][1], q, "open")]
    else:
        n, budget = (5, 200_000) if choice == "split5" else (10, 100_000)
        if _tick_down(Fraction(o1)) != o1:
            raise VerifyStop(f"D1 시가 호가 단위 아님 {bars[0][0]}")
        levels = []
        for i in range(n):
            q = (
                Fraction(o1 * (100 - 5 * i), 100)
                if n == 5
                else Fraction(o1 * (45 - i), 45)
            )
            p = _tick_down(q)
            levels.append((i, p, _qty(budget, p)))
        if levels[0][2]:
            fills[0] = [(0, o1, levels[0][2], "open")]
        for i, p, q in levels[1:]:
            if not q:
                continue
            for di in range(1, len(bars)):
                _d, o, _h, lo, _c = bars[di]
                if o < p:
                    fills.setdefault(di, []).append((i, o, q, "open"))
                    break
                if lo < p:
                    fills.setdefault(di, []).append((i, p, q, "intraday"))
                    break
    cash, held, vals, log = 1_000_000_000, 0, [], []
    for di, (d, _o, _h, _lo, c) in enumerate(bars):
        for i, p, q, how in sorted(fills.get(di, []), key=lambda f: f[0]):
            cash -= q * p * 1002
            held += q
            log.append([d, i, p, q, how, q * p * 1002])
        if cash < 0:
            raise VerifyStop("현금 부족")
        if di < len(bars) - 1:
            vals.append(cash + held * c * 1000)
    end = cash + held * bars[-1][4] * 998
    peak, low = 1_000_000_000, Fraction(0)
    for v in vals + [end]:
        peak = v if v > peak else peak
        dd = Fraction(v - peak, peak)
        low = dd if dd < low else low
    out = {
        "end": end,
        "pnl": end - 1_000_000_000,
        "ret": Fraction(end - 1_000_000_000, 1_000_000_000),
        "mdd": low,
        "buys": len(log),
        "cash": cash,
        "held": held,
        "log": log,
    }
    if levels is not None:
        possible = sum(1 for lv in levels if lv[2] > 0)
        out.update(
            plan=[list(lv) for lv in levels],
            zero_levels=len(levels) - possible,
            bought_levels=len(log),
            all_used=possible > 0 and len(log) == possible,
            cash_zero=cash == 0,
        )
    return out


def _avg(xs: list) -> Fraction:
    return sum(xs, Fraction(0)) / len(xs)


def _by_cl(rs: list[dict], f) -> Fraction:
    g: dict[int, list] = {}
    for r in rs:
        g.setdefault(r["cl"], []).append(f(r))
    return _avg([_avg(v) for v in g.values()])


def _ncl(st: dict, rs: list[dict], rng: str) -> int:
    cs = {r["cl"] for r in rs}
    return len(cs if rng not in ("A", "B") else {c for c in cs if not crosses(st, c)})


def ledger(st: dict, raw: dict[int, dict]) -> tuple[dict[int, dict], dict, dict]:
    win = {}
    for t in sorted(raw):
        if raw[t]["kind"] == "clean":
            bars = [tuple(b) for b in raw[t]["bars"]]
            win[t] = {
                "j": st["d"][t],
                "situ": st["situ"][t],
                "period": _period(st["d"][t]),
                "cl": st["cl"][t],
                "base": bars[0][1],
                "choices": {c: _acct(c, bars) for c in P.CHOICES},
            }
    summ, pairs = {}, {}
    for sit in SITS:
        rs = [win[t] for t in sorted(win) if win[t]["situ"] == sit]
        summ[sit], pairs[sit] = {}, {}
        for rng in ("all", "A", "B", "cl"):
            xs = [r for r in rs if rng in ("all", "cl") or r["period"] == rng]
            if not xs:
                summ[sit][rng] = {"n": 0, "clusters": 0}
                continue
            row: dict[str, Any] = {"n": len(xs), "clusters": _ncl(st, xs, rng)}
            for c in P.CHOICES:

                def mean(f, xs=xs):
                    return _by_cl(xs, f) if rng == "cl" else _avg([f(r) for r in xs])

                ch = {
                    "ret": mean(lambda r: r["choices"][c]["ret"]),
                    "mdd": mean(lambda r: r["choices"][c]["mdd"]),
                    "buys": mean(lambda r: Fraction(r["choices"][c]["buys"])),
                    "cash": mean(lambda r: Fraction(r["choices"][c]["cash"], 1000)),
                }
                w = sorted(xs, key=lambda r: (r["choices"][c]["pnl"], r["j"]))[0]
                ch["worst"] = [w["j"], Fraction(w["choices"][c]["pnl"], 1000)]
                if c in ("split5", "split10"):
                    ch["zero_levels"] = sum(r["choices"][c]["zero_levels"] for r in xs)
                    ch["bought_levels"] = sum(
                        r["choices"][c]["bought_levels"] for r in xs
                    )
                    ch["all_used"] = sum(1 for r in xs if r["choices"][c]["all_used"])
                    ch["cash_zero"] = sum(1 for r in xs if r["choices"][c]["cash_zero"])
                row[c] = ch
            summ[sit][rng] = row
        for x, y in P.PAIRS:

            def dr(r, x=x, y=y):
                return r["choices"][x]["ret"] - r["choices"][y]["ret"]

            def dm(r, x=x, y=y):
                return r["choices"][x]["mdd"] - r["choices"][y]["mdd"]

            rngs, states = {}, set()
            for rng in ("all", "A", "B", "cl"):
                xs = [r for r in rs if rng in ("all", "cl") or r["period"] == rng]
                if not xs:
                    rngs[rng] = {"n": 0, "ret": None, "mdd": None, "state": "empty"}
                    states.add("empty")
                    continue
                a = _by_cl(xs, dr) if rng == "cl" else _avg([dr(r) for r in xs])
                b = _by_cl(xs, dm) if rng == "cl" else _avg([dm(r) for r in xs])
                s = (
                    "tie"
                    if a == 0 and b == 0
                    else (
                        "x"
                        if a >= 0 and b >= 0
                        else "y" if a <= 0 and b <= 0 else "conflict"
                    )
                )
                rngs[rng] = {"n": len(xs), "ret": a, "mdd": b, "state": s}
                states.add(s)
            cl = {
                k: _ncl(st, [r for r in rs if k == "all" or r["period"] == k], k)
                for k in ("all", "A", "B")
            }
            if cl["all"] < 4 or cl["A"] < 2 or cl["B"] < 2:
                v = "sample_short"
            elif states == {"x"}:
                v = "x_adv"
            elif states == {"y"}:
                v = "y_adv"
            elif "conflict" in states:
                v = "conflict"
            elif states == {"tie"}:
                v = "tie"
            else:
                v = "partial"
            days = {
                k: [
                    sum(1 for r in rs if f(r) > 0),
                    sum(1 for r in rs if f(r) == 0),
                    sum(1 for r in rs if f(r) < 0),
                ]
                for k, f in (("ret", dr), ("mdd", dm))
            }
            pairs[sit][f"{x}:{y}"] = {
                "ranges": rngs,
                "days": days,
                "clusters": cl,
                "verdict": v,
            }
    return win, summ, pairs
