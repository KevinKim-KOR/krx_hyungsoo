"""독립 재계산 — 실행 코드(행렬 · weeks · score · evaluate)와 다른 길로 같은 모양을 처음부터 만든다(판정 §3 AC3).

```text
자료     봉인 reader 계열(POC7-03 `recompute_weeks.Src` · CodeSeries + 원시 행 · 행렬 아님)
신호일   축의 다음 날짜가 다른 ISO 주인 날(이 모듈에서 다시 셈)
P        신호일 · 1개월 시작일 연결값 · 같은 구간 · 이름 제외 낱말 → (−1개월, 코드) 순위
정확     실행 쪽 = 분수(Fraction) · 여기 = 정수 분자(같은 주 · 같은 시차는 분모가 같음)
         개선 분자 = (k주 전 순위 − 1)(N − 1) − (순위 − 1)(N_k − 1) · 분모 (N_k − 1)(N − 1)
         항목 백분위 분자 = 2 × 작은 수 + 같은 수 − 1(정렬 뒤 같은 값 묶음으로 셈) · 분모 2(m − 1)
         합계 분자 = (4 − q) × 월간 분자 + q × 개선 분자(q = 4w) · 분모 8(m − 1)
         중앙값 이하 = 위치로(홀수 = 가운데 값 이하 · 짝수 = 가운데 두 값 중 작은 값 이하)
범위 · 공통 후보군 · 두 식 · 후보 상세 · 탐색 — 이 모듈 · 분모 · 요약 · 판정 — recompute_judge(실행 쪽 함수를 부르지 않음)
묶음     POC7-03 `recompute_weeks._basket`(reader 계열 · 실행 쪽 `study.basket` 과 다른 구현) · 부트스트랩 = 같은 함수
```
"""

from __future__ import annotations

import datetime as dt
from fractions import Fraction
from typing import Any, Optional

from app.candidate_compare import recompute_weeks as RW
from app.candidate_scoring import recompute_judge as RJ
from app.candidate_scoring.protocol import (
    ALT_COST,
    BENCH,
    COMBOS,
    COST,
    HOLD_DAYS,
    LAGS,
    N_PICK,
    RANGES,
    TOP_N,
    Config,
    combo_of,
)

KEYS = {"base": (COST, False), "alt": (COST, True), "cost40": (ALT_COST, False)}
KEEP = 10  # 주 기록 순서 앞부분(실행 쪽 ORDER_KEEP 과 같은 값 · 따로 적음)


def _signals(axis: list[str]) -> list[int]:
    wk = [dt.date.fromisoformat(d).isocalendar()[:2] for d in axis]
    return [i for i in range(len(axis) - 1) if wk[i] != wk[i + 1]]


def _pop(src: RW.Src, i: int) -> Optional[dict[str, Any]]:
    axis = src.axis
    s = RW._window_start(axis, i)
    if s is None:
        return None
    rows = []
    for code, ser in src.series.items():
        cd, cs = src.chain(code, axis[i]), src.chain(code, axis[s])
        if (
            cd is None
            or cs is None
            or cd[1] != cs[1]
            or RW._excluded(ser.name[ser.index[axis[i]]])
        ):
            continue
        rows.append((code, cd[0] / cs[0] - 1.0))
    rows.sort(key=lambda x: (-x[1], x[0]))
    return {
        "n": len(rows),
        "start": s,
        "rows": rows,
        "rank": {c: n for n, (c, _) in enumerate(rows, 1)},
    }


def _imp_num(
    r: Optional[int], n: int, rl: Optional[int], nl: Optional[int]
) -> Optional[int]:
    """순위 백분위 개선의 정수 분자(분모 (nl − 1)(n − 1)) · 확인 못 하면 None."""
    if r is None or rl is None or nl is None or n < 2 or nl < 2:
        return None
    if not (1 <= r <= n and 1 <= rl <= nl):
        return None
    return (rl - 1) * (n - 1) - (r - 1) * (nl - 1)


def _avg_rank(vals: dict[str, Any]) -> tuple[dict[str, int], int]:
    """같은 값 평균 순위의 정수 분자 · 공통 분모(정렬 뒤 같은 값 묶음 · 낮은 값 = 0)."""
    m = len(vals)
    if m == 1:
        return {c: 1 for c in vals}, 2
    order = sorted(vals, key=lambda c: vals[c])
    out: dict[str, int] = {}
    pos = 0
    while pos < m:
        end = pos
        while end + 1 < m and vals[order[end + 1]] == vals[order[pos]]:
            end += 1
        eq = end - pos + 1
        for c in order[pos:][:eq]:
            out[c] = 2 * pos + eq - 1
        pos = end + 1
    return out, 2 * (m - 1)


def _small(rets: list[float]) -> tuple[Optional[float], Optional[float]]:
    """(소폭 오른 범위 문턱 · 기록용 중앙값) — 위치로 정함."""
    pos = sorted(v for v in rets if v > 0)
    n = len(pos)
    if n == 0:
        return None, None
    if n % 2:
        return pos[n // 2], float(pos[n // 2])
    a, b = pos[n // 2 - 1], pos[n // 2]
    return a, float((Fraction(a) + Fraction(b)) / 2)


def _change(src: RW.Src, code: str, d0: str, d1: str) -> dict[str, Any]:
    if not (src.has(code, d0) and src.has(code, d1)):
        return {"value": None, "why": "가격 행 없음"}
    if src.seg(code, d0) != src.seg(code, d1):
        return {"value": None, "why": "가격 구간 바뀜"}
    a, b = src.chain(code, d0), src.chain(code, d1)
    if a is None or b is None:
        return {"value": None, "why": "가격 값 없음"}
    return {"value": b[0] / a[0] - 1.0, "why": None}


def _range(
    src: RW.Src, members: list[str], ctx: dict[str, Any], combos: tuple
) -> dict[str, Any]:
    rets, imp, lp = ctx["rets"], ctx["imp"], ctx["lp"]
    comp = [c for c in members if all(imp[c][lag] is not None for lag in LAGS)]
    missing = [
        [
            c,
            f"{'·'.join(str(lag) for lag in LAGS if imp[c][lag] is None)}주 전 순위 미확인",
        ]
        for c in members
        if c not in comp
    ]
    out: dict[str, Any] = {
        "n_range": len(members),
        "n_comp": len(comp),
        "missing": missing,
    }
    if len(comp) < N_PICK:
        out.update(status="FEW", base=[], exp={})
        return out
    by_ret = sorted(comp, key=lambda c: (-rets[c], c))
    month, den = _avg_rank({c: rets[c] for c in comp})
    ups = {k: _avg_rank({c: imp[c][k][0] for c in comp})[0] for k in LAGS}
    totals, exp = {}, {}
    for cid in combos:
        w, k = combo_of(cid)
        q = int(w * 4)
        if q != w * 4:
            raise ValueError(f"가중치가 1/4 단위가 아님: {w}")
        tot = {c: (4 - q) * month[c] + q * ups[k][c] for c in comp}
        totals[cid] = (tot, k)
        exp[cid] = sorted(comp, key=lambda c, t=tot: (-t[c], -rets[c], c))
    out.update(
        status="OK",
        base=by_ret[:N_PICK],
        exp={cid: o[:N_PICK] for cid, o in exp.items()},
    )
    picks = set(out["base"]).union(*out["exp"].values())
    out["picks"] = {
        c: {
            "rank": ctx["rank"][c],
            "ret": rets[c],
            "lags": {
                str(lag): {
                    "rank": lp[lag]["rank"].get(c),
                    "n": lp[lag]["n"],
                    "imp": imp[c][lag][0] / imp[c][lag][1],
                    "change": _change(src, c, ctx["lag_d"][lag], ctx["d"]),
                }
                for lag in LAGS
            },
        }
        for c in sorted(picks)
    }
    out["order_base"] = by_ret[:KEEP]
    if len(combos) == 1:
        tot, k = totals[combos[0]]
        order = exp[combos[0]]
        out["order_exp"] = order[:KEEP]
        out["scores"] = {
            c: {
                "items": {"month": month[c] / den, f"rank_up_{k}": ups[k][c] / den},
                "total": tot[c] / (4 * den),
            }
            for c in sorted(set(order[:KEEP]) | picks)
        }
    return out


def _week(
    src: RW.Src, k: int, sig: list[int], pops: dict, cfg: Config, combos: tuple
) -> Optional[dict]:
    axis = src.axis
    i = sig[k]
    d = axis[i]
    span = _span(d, cfg)
    if span is None:
        return None
    e1, e2 = i + 1, i + 1 + HOLD_DAYS
    sub = (
        next((n for n, (lo, hi) in enumerate(cfg.subs) if lo <= d <= hi), None)
        if span == "confirm"
        else None
    )
    rec: dict[str, Any] = {
        "signal": d,
        "span": span,
        "sub": sub,
        "entry": axis[e1] if e1 < len(axis) else None,
        "exit": axis[e2] if e2 < len(axis) else None,
    }
    pt = pops[i]
    if k < max(LAGS) or pt is None:
        rec.update(status="LAG_SHORT", ranges={})
        return rec
    lp = {lag: pops[sig[k - lag]] for lag in LAGS}
    lag_d = {lag: axis[sig[k - lag]] for lag in LAGS}
    rec.update(
        window=[axis[pt["start"]], d],
        n_pop=pt["n"],
        lags={
            str(lag): {"date": lag_d[lag], "n": lp[lag]["n"] if lp[lag] else None}
            for lag in LAGS
        },
    )
    if e2 >= len(axis):
        rec.update(status="IMMATURE", ranges={})
        return rec
    if span == "explore" and axis[e2] >= cfg.confirm_start:
        rec.update(status="BOUNDARY", ranges={})
        return rec
    rets = dict(pt["rows"])
    imp: dict[str, dict[int, Optional[tuple[int, int]]]] = {}
    for c, _ in pt["rows"]:
        imp[c] = {}
        for lag in LAGS:
            q = lp[lag]
            nn = (
                None
                if q is None
                else _imp_num(pt["rank"][c], pt["n"], q["rank"].get(c), q["n"])
            )
            imp[c][lag] = None if nn is None else (nn, (q["n"] - 1) * (pt["n"] - 1))
    thr, med = _small(list(rets.values()))
    members = {
        "high": [c for c, _ in pt["rows"][:TOP_N]],
        "small": [c for c, v in pt["rows"] if thr is not None and 0 < v <= thr],
    }
    rec.update(
        status="OK",
        n_positive=sum(1 for v in rets.values() if v > 0),
        median_positive=med,
        overlap=len(set(members["high"]) & set(members["small"])),
        high_has_negative=any(rets[c] <= 0 for c in members["high"]),
        ranges={},
    )
    ctx = {
        "rets": rets,
        "imp": imp,
        "rank": pt["rank"],
        "lp": lp,
        "d": d,
        "lag_d": lag_d,
    }
    for r in RANGES:
        rec["ranges"][r] = _range(src, members[r], ctx, combos)
    return rec


def weeks(src: RW.Src, cfg: Config, combos_by_span: dict) -> list[dict]:
    sig = _signals(src.axis)
    pops = {i: _pop(src, i) for i in sig}
    out = []
    for k in range(len(sig)):
        rec = _week(
            src,
            k,
            sig,
            pops,
            cfg,
            tuple(combos_by_span.get(_span(src.axis[sig[k]], cfg), ())),
        )
        if rec is not None:
            out.append(rec)
    return out


def _span(d: str, cfg: Config) -> Optional[str]:
    return next((key for key, (lo, hi) in cfg.spans.items() if lo <= d <= hi), None)


def _pair(
    src: RW.Src, w: dict, r: str, cid: str, cost: float, alt: bool
) -> dict[str, Any]:
    rg = w["ranges"][r]
    out: dict[str, Any] = {
        "status": rg["status"],
        "ret_base": None,
        "ret_exp": None,
        "d": None,
    }
    if rg["status"] != "OK":
        return out
    lo = src.axis.index(w["entry"])
    days = src.axis[lo:][:HOLD_DAYS]
    a = RW._basket(src, rg["base"], w["entry"], w["exit"], days, cost, alt)
    b = RW._basket(src, rg["exp"][cid], w["entry"], w["exit"], days, cost, alt)
    same = set(rg["base"]) == set(rg["exp"][cid])
    out.update(same=same, slots_base=a["slots"], slots_exp=b["slots"])
    if a["ret"] is None or b["ret"] is None:
        out["status"] = "INVALID"
        return out
    o1, o2 = src.open_star(BENCH, w["entry"]), src.open_star(BENCH, w["exit"])
    kx = (
        o2 * (1.0 - cost) / (o1 * (1.0 + cost)) - 1.0
        if o1 is not None
        and o2 is not None
        and src.seg(BENCH, w["entry"]) == src.seg(BENCH, w["exit"])
        else None
    )
    out.update(
        ret_base=a["ret"],
        ret_exp=b["ret"],
        d=0.0 if same else b["ret"] - a["ret"],
        kodex=kx,
    )
    return out


def explore(src: RW.Src, ws: list[dict]) -> dict[str, Any]:
    mean: dict[str, dict] = {}
    n_w, dropped, weekly = {}, {}, {}
    for r in RANGES:
        acc = {cid: [] for cid in COMBOS}
        dropped[r] = {"few": 0, "invalid": 0}
        weekly[r] = []
        for w in ws:
            if w["span"] != "explore" or w["status"] != "OK":
                continue
            if w["ranges"][r]["status"] != "OK":
                dropped[r]["few"] += 1
                continue
            ds = {cid: _pair(src, w, r, cid, COST, False)["d"] for cid in COMBOS}
            if any(v is None for v in ds.values()):
                dropped[r]["invalid"] += 1
                continue
            for cid in COMBOS:
                acc[cid].append(ds[cid])
            weekly[r].append({"signal": w["signal"], "d": ds})
        n_w[r] = len(acc[COMBOS[0]])
        mean[r] = {cid: (sum(v) / len(v) if v else None) for cid, v in acc.items()}
    score = {
        cid: (
            None
            if any(mean[r][cid] is None for r in RANGES)
            else sum(mean[r][cid] for r in RANGES) / len(RANGES)
        )
        for cid in COMBOS
    }
    best = None
    for cid in COMBOS:
        if score[cid] is None:
            continue
        key = (-score[cid], *combo_of(cid))
        if best is None or key < best[0]:
            best = (key, cid)
    return {
        "mean": mean,
        "weeks": n_w,
        "dropped": dropped,
        "weekly": weekly,
        "score": score,
        "chosen": best[1] if best else None,
    }


def evaluate(src: RW.Src, ws: list[dict], cid: str) -> list[dict]:
    """교체 = 바로 앞 신호 주가 그 범위 OK 일 때만(연속한 두 OK 주)."""
    prev: dict[str, Optional[dict]] = {r: None for r in RANGES}
    rows = []
    for w in ws:
        if w["span"] != "confirm":
            continue
        row = {
            "signal": w["signal"],
            "sub": w["sub"],
            "status": w["status"],
            "ranges": {},
        }
        if w["status"] == "OK":
            for r in RANGES:
                rg = w["ranges"][r]
                ev = {
                    key: _pair(src, w, r, cid, cost, alt)
                    for key, (cost, alt) in KEYS.items()
                }
                ok = rg["status"] == "OK"
                tb = te = None
                if ok and prev[r] is not None:
                    tb = len(set(prev[r]["base"]) - set(rg["base"]))
                    te = len(set(prev[r]["exp"][cid]) - set(rg["exp"][cid]))
                prev[r] = rg if ok else None
                row["ranges"][r] = {**ev, "turn_base": tb, "turn_exp": te}
        else:
            prev = {r: None for r in RANGES}
        rows.append(row)
    return rows


def rebuild(cfg: Config) -> dict[str, Any]:
    """탐색 주 기록 · 탐색 · 확인 주 기록 · 평가 · 요약 · 판정을 처음부터(봉인 확인 전후 같음)."""
    src = RW.Src(cfg.compare())
    all_weeks = weeks(src, cfg, {"explore": COMBOS})
    ex_weeks = [w for w in all_weeks if w["span"] == "explore"]
    ex = explore(src, ex_weeks)
    out: dict[str, Any] = {
        "seal": src.seal,
        "explore": ex,
        "explore_weeks": ex_weeks,
        "explore_counts": RJ.counts(all_weeks, cfg.spans),
    }
    if ex["chosen"] is None:
        return out
    cw = [
        w
        for w in weeks(src, cfg, {"confirm": (ex["chosen"],)})
        if w["span"] == "confirm"
    ]
    rows = evaluate(src, cw, ex["chosen"])
    summ = {r: {key: RJ.summary(rows, r, key) for key in KEYS} for r in RANGES}
    out.update(
        lock_counts=RJ.counts(cw, {"confirm": cfg.spans["confirm"]}),
        weeks=cw,
        rows=rows,
        summary=summ,
        judge={r: RJ.judge(summ[r]["base"], summ[r]["alt"]) for r in RANGES},
    )
    return out
