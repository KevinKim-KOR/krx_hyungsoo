"""독립 다시 계산 — 입력 사본 엄격 읽기 · 요약 · 판정 · 손 계산 사례 · 전체 다시 계산(실행 쪽 study · data 를 부르지 않음).

```text
입력     잠긴 입력 사본을 이 모듈의 형식표로 따로 엄격 읽기(칸 · schema · 행 꼴 · 실제 날짜 · 오름차순 · 양수)
판정 값  verify_calc.LIT(PLAN 판정 원문을 옮긴 값)으로 계산 · protocol 값과 다르면 확인 필요
요약     평균 = math.fsum(PLAN §3-7) · 한 건 빼기 = 남은 사례로 다시 fsum · 묶음 재추출 = 묶음 합 · 수의 비
같음     고르기 · 부호 = 차이 1e-12 안은 같음(실행 쪽과 같은 규칙 · 다른 코드)
판정     판정 §3 순서 · 사유 = 코드 목록(실행 쪽과 같은 코드)
```
"""

from __future__ import annotations

import datetime as dt
import math
import re
from collections import Counter
from typing import Any, Optional

import numpy as np

from app.drawdown_reentry import records as RR
from app.drawdown_reentry import verify_calc as VC
from app.drawdown_reentry.protocol import (
    OFFICIAL,
    SCHEMA,
    SPANS,
    VERDICTS,
    CheckRequired,
    Config,
    working_values,
)

LIT = VC.LIT
THRESH = {
    "d_ba": LIT["gain_ba"],
    "mdd_gain_bh": LIT["mdd_gain_bh"],
    "d_bh": LIT["loss_bh"],
}
BASE = LIT["base"]
COSTS = LIT["costs"]
EPS = 1e-12
WORKED_RULE = "확인 구간에서 B ≠ A 인 첫 평가 가능 사례 · 없으면 첫 평가 가능 사례"
METRICS = (
    "ret_h", "ret_a", "ret_b", "mdd_h", "mdd_a", "mdd_b", "d_ba", "d_ah", "d_bh",
    "mdd_gain_bh", "mdd_gain_ah", "mdd_diff_ba", "fees_a", "fees_b", "wait_reduced",
    "wait_missed",
)  # fmt: skip
TABLE = ("ret_h", "ret_a", "ret_b", "d_ba", "mdd_diff_ba", "fees_a", "fees_b")
IN_KEYS = {
    "schema", "source", "source_sha256", "source_table", "source_rows", "source_first",
    "source_last", "axis_end", "rows",
}  # fmt: skip
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


# ── 입력 사본 ───────────────────────────────────────────────────────────────


def read_input(raw: bytes, cfg: Config) -> dict[str, Any]:
    """잠긴 입력 사본 — 실행 쪽 data.parse_input 과 따로 쓴 형식표."""
    doc = RR.strict_loads(raw, "kospi_used.json")
    if not isinstance(doc, dict) or set(doc) != IN_KEYS:
        raise CheckRequired("검산: 입력 사본 칸 목록")
    if doc["schema"] != SCHEMA["input"] or doc["axis_end"] != cfg.axis_end:
        raise CheckRequired("검산: 입력 사본 schema · 축 끝")
    rows = doc["rows"]
    if not isinstance(rows, list) or not rows:
        raise CheckRequired("검산: 입력 사본 행이 없음")
    n = doc["source_rows"]
    if not (isinstance(n, int) and not isinstance(n, bool) and n >= len(rows)):
        raise CheckRequired("검산: 입력 사본 source_rows")
    last = ""
    for r in rows:
        ok = isinstance(r, list) and len(r) == 3
        d, c, src = (r + [None] * 3)[:3] if isinstance(r, list) else (None, None, None)
        ok = ok and isinstance(d, str) and DAY.fullmatch(d) is not None and d > last
        ok = ok and type(c) in (int, float) and math.isfinite(c) and c > 0
        ok = ok and isinstance(src, str) and bool(src)
        if ok:
            try:
                dt.date.fromisoformat(d)
            except ValueError:
                ok = False
        if not ok:
            raise CheckRequired(f"검산: 입력 사본 행 꼴({str(r)[:60]})")
        last = d
    if last > cfg.axis_end:
        raise CheckRequired("검산: 입력 사본에 축 끝 뒤 행")
    return doc


# ── 요약 · 판정 ─────────────────────────────────────────────────────────────


def _avg(x: list[float]) -> Optional[float]:
    return math.fsum(x) / len(x) if x else None


def _costsum(ev: list[dict], key: str) -> Optional[dict]:
    if not ev:
        return None
    col = {m: [r["costs"][key][m] for r in ev] for m in METRICS}
    md = np.asarray(col["mdd_diff_ba"], dtype=float)
    j = int(np.flatnonzero(md >= md.max() - EPS)[0])
    scen = {}
    for cls in ("early_confirm", "early_invalid", "early_open"):
        v = np.asarray(
            [r["costs"][key]["d_ba"] for r in ev if r["class"] == cls], dtype=float
        )
        up, dn = v[v > EPS], v[v < -EPS]
        scen[cls] = {
            "n": int(v.size),
            "sum": math.fsum(v.tolist()),
            "pos_n": int(up.size),
            "pos_sum": math.fsum(up.tolist()),
            "neg_n": int(dn.size),
            "neg_sum": math.fsum(dn.tolist()),
            "zero_n": int(v.size - up.size - dn.size),
        }
    return {
        "n": len(ev),
        "mean": {m: _avg(col[m]) for m in METRICS},
        "median_d_ba": float(np.median(col["d_ba"])),
        "min_d_ba": float(np.min(col["d_ba"])),
        "max_d_ba": float(np.max(col["d_ba"])),
        "worst_mdd_diff_ba": float(md[j]),
        "worst_mdd_diff_ba_case": ev[j]["s"],
        "scenarios": scen,
    }


def _drop(ev: list[dict], by: str) -> Optional[dict]:
    """빼고 남은 사례로 평균을 새로 구함(fsum) — 최소 · 그때 뺀 것(같음 = 1e-12 안 앞 것) · 기준 아래 전부."""
    key = (lambda r: r["s"]) if by == "case" else (lambda r: r["episode"])
    groups = list(dict.fromkeys(key(r) for r in ev))
    if by != "case":
        groups.sort()
    if len(groups) < 2:
        return None
    out = {}
    for m, th in THRESH.items():
        vals = []
        for g in groups:
            rest = [r["costs"][BASE][m] for r in ev if key(r) != g]
            vals.append((g, math.fsum(rest) / len(rest)))
        low = min(v for _, v in vals)
        out[m] = {
            "min": low,
            "without": [g for g, v in vals if v - low <= EPS][0],
            "below": [g for g, v in vals if v < th],
        }
    return out


def _resample(vals: list[float], gid: list[Any]) -> Optional[dict]:
    order = (
        list(dict.fromkeys(gid))
        if gid and isinstance(gid[0], str)
        else sorted(set(gid))
    )
    m = len(order)
    if m == 0:
        return None
    sums = np.array([sum(v for v, g in zip(vals, gid) if g == o) for o in order])
    cnts = np.array([sum(1 for g in gid if g == o) for o in order], dtype=float)
    idx = np.random.default_rng(LIT["seed"]).integers(0, m, size=(LIT["draws"], m))
    means = sums[idx].sum(axis=1) / cnts[idx].sum(axis=1)
    lo, hi = np.percentile(means, [2.5, 97.5])
    return {"groups": m, "draws": LIT["draws"], "lo": float(lo), "hi": float(hi)}


def _ok(mean: dict) -> dict:
    return {m: mean[m] >= th for m, th in THRESH.items()}


def _judge(sm: dict) -> dict:
    c20 = sm["costs"][BASE]
    av = (
        None
        if not c20
        else {"d_ah": c20["mean"]["d_ah"], "mdd_gain_ah": c20["mean"]["mdd_gain_ah"]}
    )
    why = (["min_cases"] if sm["evaluable"] < LIT["min_cases"] else []) + (
        ["min_episodes"] if sm["split_episodes"] < LIT["min_episodes"] else []
    )
    res = {
        "code": None,
        "label": None,
        "why": why,
        "full": None,
        "checks": None,
        "a_values": av,
    }
    if why:
        res["code"] = "UNDECIDABLE"
    else:
        res["full"] = _ok(c20["mean"])
        if not all(res["full"].values()):
            res["code"] = "NOT_OBSERVED"
            res["why"] = ["full:" + m for m, v in res["full"].items() if not v]
        else:
            res["checks"] = {
                "loo_cases": {
                    m: sm["loo_cases"][m]["min"] >= th for m, th in THRESH.items()
                },
                "loo_episodes": {
                    m: sm["loo_episodes"][m]["min"] >= th for m, th in THRESH.items()
                },
                "cost0": _ok(sm["costs"]["cost0"]["mean"]),
                "cost40": _ok(sm["costs"]["cost40"]["mean"]),
            }
            res["why"] = [
                n + ":" + m
                for n, g in res["checks"].items()
                for m, v in g.items()
                if not v
            ]
            res["code"] = "RETRO" if res["why"] else "CANDIDATE"
    res["label"] = VERDICTS[res["code"]]
    return res


def _fills(r: dict) -> dict:
    a, b = r["trades"]["a"], r["trades"]["b"]
    early = [d for d, w in b if w == LIT["weights"][1]]
    inval = [d for d, w in b[1:] if w == LIT["weights"][0]]
    conf = [d for d, w in a if w == LIT["weights"][2]]
    return {
        "defense": a[0][0],
        "early": early[0] if early else None,
        "invalid": inval[0] if inval else None,
        "confirm": conf[0] if conf else None,
    }


def _line(r: dict) -> dict:
    vals = {m: (r["costs"][BASE][m] if r["evaluable"] else None) for m in TABLE}
    sig = r["signals"]
    return {
        "s": r["s"],
        "e": r["e"],
        "episode": r["episode"],
        "class": r["class"],
        "posthoc": r["posthoc"],
        "reason": r["reason"],
        **vals,
        "signals": {
            "early": sig["early"],
            "invalid": sig["invalid"],
            "confirm_a": sig["confirm_a"],
            "low_day": sig["low_day"],
        },
        "fills": _fills(r),
        "weights_b": [w for _, w in r["trades"]["b"]],
    }


def summary(rows: list[dict], span: str) -> dict:
    rs = [r for r in rows if r["span"] == span]
    ev = [r for r in rs if r["evaluable"]]
    sp = [r for r in ev if r["split"]]
    eps = sorted(set(r["episode"] for r in ev))
    bad = Counter(r["reason"] for r in rs if not r["evaluable"])
    sm = {
        "complete": len(rs),
        "evaluable": len(ev),
        "unevaluable": {k: bad[k] for k in sorted(bad)},
        "episodes": len(eps),
        "split_cases": len(sp),
        "split_episodes": len(set(r["episode"] for r in sp)),
        "classes": dict(sorted(Counter(r["class"] for r in ev).items())),
        "posthoc": dict(sorted(Counter(r["posthoc"] for r in ev).items())),
        "trades": {
            "a": _avg([float(len(r["trades"]["a"])) for r in ev]),
            "b": _avg([float(len(r["trades"]["b"])) for r in ev]),
        },
        "costs": {key: _costsum(ev, key) for key in COSTS},
        "loo_cases": _drop(ev, "case"),
        "loo_episodes": _drop(ev, "episode"),
        "boot_cases": _resample(
            [r["costs"][BASE]["d_ba"] for r in ev], [r["s"] for r in ev]
        ),
        "boot_episodes": _resample(
            [r["costs"][BASE]["d_ba"] for r in ev], [r["episode"] for r in ev]
        ),
        "table": [_line(r) for r in rs],
    }
    sm["judge"] = _judge(sm) if span == OFFICIAL else None
    return sm


def worked(L: dict[str, Any], cs: list[dict], rows: list[dict]) -> dict:
    off = [r for r in rows if r["span"] == OFFICIAL and r["evaluable"]]
    pick = next((r for r in off if r["split"]), off[0] if off else None)
    if pick is None:
        return {"rule": WORKED_RULE, "case": None, "fallback": None, "detail": None}
    c = [x for x in cs if L["d"][x["s"]] == pick["s"]][0]
    s, e, ev = c["s"], c["e"], c["ev"]
    ci, co = L["I"], L["O"]
    fills, ends = [], {}
    for nm, tr in (("a", ev["ta"]), ("b", ev["tb"])):
        p = VC._path(tr, s, e, ci, co, COSTS[BASE])
        ends[nm] = float(p["v"][-1])
        for g in p["log"]:
            fills.append(
                {
                    "path": nm,
                    "date": L["d"][g["t"]],
                    "open": co[g["t"]],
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
            "close_s": ci[s],
            "close_e": ci[e],
            "end_h": ci[e] / ci[s],
            "end_a": ends["a"],
            "end_b": ends["b"],
            "fills": fills,
            "d_ba": pick["costs"][BASE]["d_ba"],
        },
    }


def recompute(cfg: Config, input_raw: bytes) -> dict[str, Any]:
    """잠긴 입력 사본 바이트 → 분모 · 행 · 요약 · 손 계산 사례(실행 쪽과 같은 모양) · 어떤 실패든 확인 필요."""
    if working_values() != LIT:
        raise CheckRequired(
            "검산: protocol 판정 값이 PLAN 판정 원문(검산 쪽 사본)과 다름"
        )
    try:
        doc = read_input(input_raw, cfg)
        b = VC.bench(cfg)
        L = VC.line(doc, b, cfg)
        cs = VC.cases(L)
        rows = [VC.row(L, c) for c in cs if c["e"] is not None]
        return {
            "doc": doc,
            "seal": b["seal"],
            "counts": VC.counts(cs, L),
            "rows": rows,
            "spans": {span: summary(rows, span) for span in SPANS},
            "worked": worked(L, cs, rows),
        }
    except CheckRequired:
        raise
    except Exception as e:  # noqa: BLE001 — 재계산 실패 = 확인 필요
        raise CheckRequired(f"검산 재계산 실패({type(e).__name__}: {e})"[:300]) from e
