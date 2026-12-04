"""사례표 · 요약 · 한 사례 · 한 묶음씩 빼기 · 재추출 · 판정 · 손 계산 사례(PLAN §3-5 ~ §3-7 · 판정 §3).

```text
사례     signals 로 시작 · 묶음 · 상태 전이 → 평가 가능(069500 종가 · 구간 · 체결일 시가 · 체결 가능) → 세 경로 × 비용 3
요약     구간마다(확인 = 공식 · 준비 = 참고) 분모 · 분류 · 비용별 평균(math.fsum) · 시나리오 부호별 건수 · 합
판정     평가 가능 < 8 또는 실제 B ≠ A 묶음 < 4 → 판정 불가 · 20bp 세 평균 중 하나라도 미달 → 추가 효용 미관측
         · 한 사례 · 한 묶음씩 뺀 세 값 · 0 · 40bp 세 평균이 모두 기준 이상 → 연구 후보 · 그 밖 → 회고 설명
사유     코드 목록(보고 글이 한국어로 풀어 씀 · 검산은 코드를 대조)
```
"""

from __future__ import annotations

import math
import statistics
from collections import Counter
from typing import Any, Optional

import numpy as np

from app.drawdown_reentry import paths as PA
from app.drawdown_reentry import signals as SG
from app.drawdown_reentry.data import Line
from app.drawdown_reentry.protocol import (
    BASE,
    COSTS,
    DRAWS,
    GAIN_BA,
    HORIZON,
    LOSS_BH,
    MDD_GAIN_BH,
    MIN_CASES,
    MIN_EPISODES,
    OFFICIAL,
    SEED,
    SPANS,
    SPLIT,
    SPLIT_CLASSES,
    TIE,
    VERDICTS,
    W_DEF,
    W_EARLY,
    W_FULL,
)

METRICS = (
    "ret_h", "ret_a", "ret_b", "mdd_h", "mdd_a", "mdd_b", "d_ba", "d_ah", "d_bh",
    "mdd_gain_bh", "mdd_gain_ah", "mdd_diff_ba", "fees_a", "fees_b", "wait_reduced",
    "wait_missed",
)  # fmt: skip
COND = (("d_ba", GAIN_BA), ("mdd_gain_bh", MDD_GAIN_BH), ("d_bh", LOSS_BH))
TABLE = ("ret_h", "ret_a", "ret_b", "d_ba", "mdd_diff_ba", "fees_a", "fees_b")
WORKED_RULE = "확인 구간에서 B ≠ A 인 첫 평가 가능 사례 · 없으면 첫 평가 가능 사례"


def _mean(xs: list[float]) -> Optional[float]:
    return math.fsum(xs) / len(xs) if xs else None


def _fin(v: float) -> bool:
    return isinstance(v, float) and math.isfinite(v) and v > 0


# ── 사례 ───────────────────────────────────────────────────────────────────


def build_cases(line: Line) -> list[dict[str, Any]]:
    """사례 시작 · 묶음 · (관찰 완료면) 사례 안 경보 · 상태 전이 — 위치 기준 내부 값."""
    k = line.k
    on = SG.defense(k)
    pk = SG.peaks(k)
    ss = SG.starts(on)
    out = []
    for s, ep in zip(ss, SG.episodes(k, ss)):
        e = s + HORIZON
        c: dict[str, Any] = {
            "s": s,
            "e": e if e < len(k) else None,
            "span": "prep" if line.dates[s] < SPLIT else "confirm",
            "episode": ep,
            "peak_day": SG.peak_day(k, s),
            "peak": pk[s],
        }
        if c["e"] is not None:
            c["alerts"] = SG.alerts(on, s, e)
            c["walk"] = SG.decide(k, s, e)
        out.append(c)
    return out


def _coarse(w: dict[str, Any]) -> str:
    """종가 신호 분류(무효화 결과를 드러내지 않음 · count 용)."""
    return "split" if w["split"] else str(w["class"])


def counts(cases: list[dict[str, Any]], line: Line) -> dict[str, Any]:
    """분모 — 성과 계산 없음(코스피 신호 · 069500 상태 값만 · PLAN §4 · 판정 M12)."""
    d = line.dates
    n = len(d)
    spans: dict[str, Any] = {}
    for span in SPANS:
        cs = [c for c in cases if c["span"] == span]
        done = [c for c in cs if c["e"] is not None]
        split = [c for c in done if c["walk"]["split"]]
        spans[span] = {
            "cases": len(cs),
            "complete": len(done),
            "incomplete": len(cs) - len(done),
            "episodes": len({c["episode"] for c in done}),
            "signal_split_cases": len(split),
            "signal_split_episodes": len({c["episode"] for c in split}),
            "signal_classes": dict(
                sorted(Counter(_coarse(c["walk"]) for c in done).items())
            ),
            "first_case_start": d[cs[0]["s"]] if cs else None,
            "last_case_start": d[cs[-1]["s"]] if cs else None,
        }
    return {
        "data": line.check,
        "last_completable_start": d[n - 1 - HORIZON] if n > HORIZON else None,
        "cases": [
            {
                "s": d[c["s"]],
                "span": c["span"],
                "episode": c["episode"],
                "peak_day": d[c["peak_day"]],
                "complete": c["e"] is not None,
                "alerts": c.get("alerts"),
                "signal": _coarse(c["walk"]) if c["e"] is not None else None,
            }
            for c in cases
        ],
        "spans": spans,
    }


def _missing(line: Line, s: int, e: int, fills: set[int]) -> Optional[str]:
    """사례 단위 결측 사유(판정 §4-4) — 069500 종가 · 구간 · 체결일 시가 · 체결 가능."""
    seg0 = line.seg[s]
    for t in range(s, e + 1):
        if not (line.row[t] and _fin(line.I[t]) and line.seg[t] == seg0):
            return f"{line.dates[t]} 069500 종가 · 가격 구간 없음"
    for t in sorted(fills):
        if not (line.ok[t] and _fin(line.O[t])):
            return f"{line.dates[t]} 069500 시가 체결 불가"
    return None


def evaluate(line: Line, c: dict[str, Any]) -> dict[str, Any]:
    """관찰 완료 사례 한 줄 — 신호 · 체결 · 분류 · (평가 가능하면) 비용별 세 경로 값."""
    d, s, e, w = line.dates, c["s"], c["e"], c["walk"]
    lg = w["log"]
    sig = {key: (d[v] if v is not None else None) for key, v in lg.items()}
    sig["low_day"] = d[w["low_day"]]
    row: dict[str, Any] = {
        "s": d[s],
        "e": d[e],
        "span": c["span"],
        "episode": c["episode"],
        "peak_day": d[c["peak_day"]],
        "alerts": c["alerts"],
        "kospi": {
            "peak": line.kv[c["peak_day"]],
            "s": line.kv[s],
            "low": line.kv[w["low_day"]],
            "e": line.kv[e],
        },
        "signals": sig,
        "trades": {
            "a": [[d[t], x] for t, x in w["trades_a"]],
            "b": [[d[t], x] for t, x in w["trades_b"]],
        },
        "class": w["class"],
        "split": w["split"],
        "posthoc": SG.posthoc(line.k, c["peak"], s, e),
    }
    fills = {t for t, _ in w["trades_a"]} | {t for t, _ in w["trades_b"]}
    why = _missing(line, s, e, fills)
    if why is not None:
        row.update(evaluable=False, reason=why, costs=None)
        return row
    vh = PA.hold(s, e, line.I)
    ca = lg["confirm_a"]
    f = ca + 1 if ca is not None and ca < e else None
    pre_h = line.O[f] / line.I[s] if f is not None else None
    costs = {}
    for key, cost in COSTS.items():
        a = PA.simulate(w["trades_a"], s, e, line.I, line.O, cost)
        b = PA.simulate(w["trades_b"], s, e, line.I, line.O, cost)
        wt = PA.wait(
            vh,
            a["values"],
            pre_h,
            a["pre"][f] if f is not None else None,
            s,
            f,
            w["low_day"],
        )
        mh, ma, mb = PA.mdd(vh), PA.mdd(a["values"]), PA.mdd(b["values"])
        rh, ra, rb = vh[-1] - 1.0, a["values"][-1] - 1.0, b["values"][-1] - 1.0
        costs[key] = {
            "ret_h": rh,
            "ret_a": ra,
            "ret_b": rb,
            "mdd_h": mh,
            "mdd_a": ma,
            "mdd_b": mb,
            "d_ba": rb - ra,
            "d_ah": ra - rh,
            "d_bh": rb - rh,
            "mdd_gain_bh": mh - mb,
            "mdd_gain_ah": mh - ma,
            "mdd_diff_ba": mb - ma,
            "fees_a": a["fees"],
            "fees_b": b["fees"],
            "wait_reduced": wt["reduced"],
            "wait_missed": wt["missed"],
        }
    row.update(evaluable=True, reason=None, costs=costs)
    return row


# ── 요약 · 판정 ─────────────────────────────────────────────────────────────


def _cost_summary(ev: list[dict[str, Any]], key: str) -> Optional[dict[str, Any]]:
    if not ev:
        return None
    xs = {m: [r["costs"][key][m] for r in ev] for m in METRICS}
    top = max(
        xs["mdd_diff_ba"]
    )  # 같음 = 차이 TIE 이내 · 그중 앞 사례(검산과 같은 규칙)
    worst = next(i for i, x in enumerate(xs["mdd_diff_ba"]) if x >= top - TIE)
    scen = {}
    for cls in SPLIT_CLASSES:
        v = [r["costs"][key]["d_ba"] for r in ev if r["class"] == cls]
        pos = [x for x in v if x > TIE]
        neg = [x for x in v if x < -TIE]
        scen[cls] = {
            "n": len(v),
            "sum": math.fsum(v),
            "pos_n": len(pos),
            "pos_sum": math.fsum(pos),
            "neg_n": len(neg),
            "neg_sum": math.fsum(neg),
            "zero_n": len(v) - len(pos) - len(neg),
        }
    return {
        "n": len(ev),
        "mean": {m: _mean(xs[m]) for m in METRICS},
        "median_d_ba": float(statistics.median(xs["d_ba"])),
        "min_d_ba": min(xs["d_ba"]),
        "max_d_ba": max(xs["d_ba"]),
        "worst_mdd_diff_ba": xs["mdd_diff_ba"][worst],
        "worst_mdd_diff_ba_case": ev[worst]["s"],
        "scenarios": scen,
    }


def _loo(ev: list[dict[str, Any]], by: str) -> Optional[dict[str, Any]]:
    """한 사례(by = case) · 한 묶음(by = episode)씩 뺀 20bp 세 평균의 최소와 그때 뺀 것."""
    if by == "case":
        groups = [(r["s"], {i}) for i, r in enumerate(ev)]
    else:
        ids = sorted({r["episode"] for r in ev})
        groups = [(g, {i for i, r in enumerate(ev) if r["episode"] == g}) for g in ids]
    if len(groups) < 2:
        return None
    out: dict[str, Any] = {}
    for m, th in COND:
        vals = [
            (
                gid,
                _mean([r["costs"][BASE][m] for i, r in enumerate(ev) if i not in idx]),
            )
            for gid, idx in groups
        ]
        got = [(g, v) for g, v in vals if v is not None]
        if not got:
            out[m] = None
            continue
        low = min(v for _, v in got)
        pick = next(g for g, v in got if v <= low + TIE)  # 같음 = TIE 이내 · 앞 것
        below = [
            g for g, v in got if v < th
        ]  # 기준 아래로 내려간 빼기 전부(판정 §3 · 4행)
        out[m] = {"min": low, "without": pick, "below": below}
    return out


def _boot(groups: list[list[float]]) -> Optional[dict[str, Any]]:
    """묶음(한 사례 = 한 묶음이면 사례 재추출) 복원 추출 · 뽑힌 묶음의 사례를 모두 넣은 평균 · 백분위."""
    m = len(groups)
    if m == 0:
        return None
    idx = np.random.default_rng(SEED).integers(0, m, size=(DRAWS, m))
    means = np.array(
        [
            np.mean(np.concatenate([np.asarray(groups[j], dtype=float) for j in row]))
            for row in idx
        ]
    )
    lo, hi = np.percentile(means, [2.5, 97.5])
    return {"groups": m, "draws": DRAWS, "lo": float(lo), "hi": float(hi)}


def _fills(r: dict[str, Any]) -> dict[str, Optional[str]]:
    """체결일(다음 거래일 시가) — 방어 · 조기 · 무효화(B) · 확인(A) · 체결이 없으면 None."""
    a, b = r["trades"]["a"], r["trades"]["b"]
    return {
        "defense": a[0][0],
        "early": next((d for d, w in b if w == W_EARLY), None),
        "invalid": next((d for d, w in b[1:] if w == W_DEF), None),
        "confirm": next((d for d, w in a if w == W_FULL), None),
    }


def _conds(mean: dict[str, Any]) -> dict[str, bool]:
    return {m: mean[m] >= th for m, th in COND}


def judge(sm: dict[str, Any]) -> dict[str, Any]:
    """판정 §3 — 사유는 코드 목록."""
    base = sm["costs"][BASE]
    a_vals = None
    if base is not None:
        a_vals = {
            "d_ah": base["mean"]["d_ah"],
            "mdd_gain_ah": base["mean"]["mdd_gain_ah"],
        }
    why = []
    if sm["evaluable"] < MIN_CASES:
        why.append("min_cases")
    if sm["split_episodes"] < MIN_EPISODES:
        why.append("min_episodes")
    if why:
        code = "UNDECIDABLE"
        return {
            "code": code,
            "label": VERDICTS[code],
            "why": why,
            "full": None,
            "checks": None,
            "a_values": a_vals,
        }
    full = _conds(base["mean"])
    if not all(full.values()):
        code = "NOT_OBSERVED"
        why = [f"full:{m}" for m, ok in full.items() if not ok]
        return {
            "code": code,
            "label": VERDICTS[code],
            "why": why,
            "full": full,
            "checks": None,
            "a_values": a_vals,
        }
    checks = {
        "loo_cases": {m: sm["loo_cases"][m]["min"] >= th for m, th in COND},
        "loo_episodes": {m: sm["loo_episodes"][m]["min"] >= th for m, th in COND},
        "cost0": _conds(sm["costs"]["cost0"]["mean"]),
        "cost40": _conds(sm["costs"]["cost40"]["mean"]),
    }
    why = [
        f"{name}:{m}" for name, got in checks.items() for m, ok in got.items() if not ok
    ]
    code = "CANDIDATE" if not why else "RETRO"
    return {
        "code": code,
        "label": VERDICTS[code],
        "why": why,
        "full": full,
        "checks": checks,
        "a_values": a_vals,
    }


def summarize(rows: list[dict[str, Any]], span: str) -> dict[str, Any]:
    rs = [r for r in rows if r["span"] == span]
    ev = [r for r in rs if r["evaluable"]]
    sp = [r for r in ev if r["split"]]
    ids = sorted({r["episode"] for r in ev})
    sm: dict[str, Any] = {
        "complete": len(rs),
        "evaluable": len(ev),
        "unevaluable": dict(
            sorted(Counter(r["reason"] for r in rs if not r["evaluable"]).items())
        ),
        "episodes": len(ids),
        "split_cases": len(sp),
        "split_episodes": len({r["episode"] for r in sp}),
        "classes": dict(sorted(Counter(r["class"] for r in ev).items())),
        "posthoc": dict(sorted(Counter(r["posthoc"] for r in ev).items())),
        "trades": {
            "a": _mean([float(len(r["trades"]["a"])) for r in ev]),
            "b": _mean([float(len(r["trades"]["b"])) for r in ev]),
        },
        "costs": {key: _cost_summary(ev, key) for key in COSTS},
        "loo_cases": _loo(ev, "case"),
        "loo_episodes": _loo(ev, "episode"),
        "boot_cases": _boot([[r["costs"][BASE]["d_ba"]] for r in ev]),
        "boot_episodes": _boot(
            [[r["costs"][BASE]["d_ba"] for r in ev if r["episode"] == g] for g in ids]
        ),
        "table": [
            {
                "s": r["s"],
                "e": r["e"],
                "episode": r["episode"],
                "class": r["class"],
                "posthoc": r["posthoc"],
                "reason": r["reason"],
                **{m: (r["costs"][BASE][m] if r["evaluable"] else None) for m in TABLE},
                "signals": {
                    k: r["signals"][k]
                    for k in ("early", "invalid", "confirm_a", "low_day")
                },
                "fills": _fills(r),
                "weights_b": [w for _, w in r["trades"]["b"]],
            }
            for r in rs
        ],
    }
    sm["judge"] = judge(sm) if span == OFFICIAL else None
    return sm


# ── 손 계산 사례 ─────────────────────────────────────────────────────────────


def worked(
    line: Line, cases: list[dict[str, Any]], rows: list[dict[str, Any]]
) -> dict[str, Any]:
    """잠금 전 고정 규칙으로 고른 사례 하나의 체결 · 가치(20bp)."""
    off = [r for r in rows if r["span"] == OFFICIAL and r["evaluable"]]
    pick = next((r for r in off if r["split"]), off[0] if off else None)
    if pick is None:
        return {"rule": WORKED_RULE, "case": None, "fallback": None, "detail": None}
    c = next(x for x in cases if line.dates[x["s"]] == pick["s"])
    s, e, w = c["s"], c["e"], c["walk"]
    cost = COSTS[BASE]
    fills = []
    ends = {}
    for name, trades in (("a", w["trades_a"]), ("b", w["trades_b"])):
        sim = PA.simulate(trades, s, e, line.I, line.O, cost)
        ends[name] = sim["values"][-1]
        for g in sim["log"]:
            fills.append(
                {
                    "path": name,
                    "date": line.dates[g["t"]],
                    "open": line.O[g["t"]],
                    "w": g["w"],
                    "before": g["before"],
                    "fee": g["fee"],
                    "after": g["after"],
                }
            )
    return {
        "rule": WORKED_RULE,
        "case": pick["s"],
        "fallback": not pick["split"],
        "detail": {
            "close_s": line.I[s],
            "close_e": line.I[e],
            "end_h": line.I[e] / line.I[s],
            "end_a": ends["a"],
            "end_b": ends["b"],
            "fills": fills,
            "d_ba": pick["costs"][BASE]["d_ba"],
        },
    }
