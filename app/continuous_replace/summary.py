"""계좌 → 지표 · 하위 구간 · 비용 대조 · 부트스트랩 · 판정 · 사례(PLAN V1 §5 ~ §7 · 판정 §1 ~ §3).

```text
지표     경로 × 비용: 끝 가치 · 누적 · 연복리(2,055 ÷ 365.25 년 · 반올림 전) · 최대낙폭(출발 100 포함) · 교체 · 비용 합
차이     최근 − 보유(주 비교) · 월간 − 보유 · 최근 − 월간 · 가격 몫(0bp) · 비용 몫(비용 후 − 0bp)
주별     V(주 평가일 종가) ÷ V(앞 주 평가일 종가) − 1 → ln 차이 블록 부트스트랩(entry_timing.study.bootstrap)
하위     같은 계좌를 신호일 기준으로 자름 · 앞 구간 끝 = 다음 구간 시작
대조     매일 V(c) ÷ V(0bp) ÷ k(c)^그날까지 교체 수 − 1(상대 오차)
판정     판정 불가 → 추가 효용 미관측(20bp 차이 ≤ 0 · R3) → 연구 후보(R1 ~ R5) → 회고 설명
```
"""

from __future__ import annotations

import math
from typing import Any, Optional, Sequence

from app.continuous_replace import study as ST
from app.continuous_replace.protocol import (
    BASE,
    CAGR_MIN,
    CHANGE_MIN,
    COSTS,
    CRITERIA,
    HIGH,
    K_TOL,
    MDD_ALLOW,
    PATHS,
    START,
    SUB_NAMES,
    SUB_WINS_MIN,
    VERDICTS,
    ZERO,
    Config,
    k_of,
)
from app.drawdown_allocation import account as AC
from app.entry_timing.study import bootstrap

PAIRS = (("recent_hold", "recent", "hold"), ("monthly_hold", "monthly", "hold"))
PAIRS_ALL = PAIRS + (("recent_monthly", "recent", "monthly"),)


def start_label(days: Sequence[Sequence[Any]]) -> str:
    return f"{days[0][0]} 시가 전"


def end_index(
    weeks: Sequence[dict[str, Any]], days: Sequence[Sequence[Any]]
) -> list[int]:
    """주마다 평가일(같은 주 마지막 거래일)의 매일 기록 위치."""
    at = {d[0]: n for n, d in enumerate(days)}
    return [at[w["end"]] for w in weeks]


def weekly(vals: Sequence[float], ends: Sequence[int]) -> list[float]:
    out, prev = [], START
    for e in ends:
        out.append(vals[e] / prev - 1.0)
        prev = vals[e]
    return out


def _dd(series: Sequence[float], labels: Sequence[str]) -> dict[str, Any]:
    d = AC.drawdown(series)
    rec = d["recovery"]
    return {
        "mdd": d["mdd"],
        "peak": labels[d["peak"]],
        "trough": labels[d["trough"]],
        "recovery": None if rec is None else labels[rec],
        "peak_value": series[d["peak"]],
        "trough_value": series[d["trough"]],
    }


def path_stats(
    acct: dict[str, Any], days: Sequence[Sequence[Any]], n_weeks: int, years: float
) -> dict[str, Any]:
    vals = acct["value"]
    end = vals[-1]
    tr = acct["trades"]
    sell = sum(t["sell_cost"] for t in tr)
    buy = sum(t["buy_cost"] for t in tr)
    return {
        "end": end,
        "cum": end / START - 1.0,
        "cagr": AC.cagr(end / START, years),
        **_dd([START] + list(vals), [start_label(days)] + [d[0] for d in days]),
        "switches": len(tr),
        "switches_per_year": len(tr) / years,
        "switch_week_share": len(tr) / n_weeks,
        "sell_cost": sell,
        "buy_cost": buy,
        "cost": sell + buy,
    }


def sub_stats(
    weeks: Sequence[dict[str, Any]],
    days: Sequence[Sequence[Any]],
    ends: Sequence[int],
    accts: dict[str, dict[str, Any]],
    nsub: int,
) -> list[dict[str, Any]]:
    """한 비용의 하위 구간 — 같은 계좌를 신호일 기준으로 자름(판정 §1 Q4)."""
    out = []
    for q in range(nsub):
        idx = [n for n, w in enumerate(weeks) if w["sub"] == q]
        if not idx:
            out.append({"name": SUB_NAMES[q], "weeks": 0})
            continue
        n0, n1 = idx[0], idx[-1]
        lo = 0 if n0 == 0 else ends[n0 - 1] + 1
        hi = ends[n1]
        first = days[0][0] if n0 == 0 else days[ends[n0 - 1]][0]
        label = start_label(days) if n0 == 0 else first
        years = AC.calendar_years(first, days[hi][0])
        row: dict[str, Any] = {
            "name": SUB_NAMES[q],
            "weeks": len(idx),
            "signals": [weeks[n0]["signal"], weeks[n1]["signal"]],
            "start": label,
            "end": days[hi][0],
            "years": years,
            "paths": {},
        }
        for path in PATHS:
            vals = accts[path]["value"]
            v0 = START if n0 == 0 else vals[ends[n0 - 1]]
            seg = [v0] + list(vals[lo : hi + 1])  # noqa: E203
            row["paths"][path] = {
                "start_value": v0,
                "end_value": vals[hi],
                "cagr": AC.cagr(vals[hi] / v0, years),
                **_dd(seg, [label] + [d[0] for d in days[lo : hi + 1]]),  # noqa: E203
            }
        for key, a, b in PAIRS:
            row[key] = row["paths"][a]["cagr"] - row["paths"][b]["cagr"]
        out.append(row)
    return out


def k_check(
    acct: dict[str, Any],
    zero: dict[str, Any],
    days: Sequence[Sequence[Any]],
    c: float,
    years: float,
) -> dict[str, Any]:
    """매일 V(c) ÷ V(0bp) = k(c)^그날까지 교체 수(판정 §3 비용 대조)."""
    k = k_of(c)
    dates = [t["date"] for t in acct["trades"]]
    n, worst = 0, 0.0
    for t, d in enumerate(days):
        while n < len(dates) and dates[n] <= d[0]:
            n += 1
        worst = max(worst, abs(acct["value"][t] / zero["value"][t] / k**n - 1.0))
    sw = len(dates)
    return {
        "switches": sw,
        "factor": acct["value"][-1] / zero["value"][-1],
        "k_pow": k**sw,
        "breakeven": (1.0 / k**sw)
        ** (1.0 / years),  # 계속 보유와 같아지는 비용 전 연 성장 배수 비
        "max_rel": worst,
        "ok": worst <= K_TOL,
    }


def _ci(xs: Sequence[float]) -> dict[str, Any]:
    b = bootstrap(list(xs))
    return {k: b[k] for k in ("mean", "lo", "hi", "n_slots", "n_valid", "draws_used")}


def summarize(
    weeks: Sequence[dict[str, Any]],
    wk: dict[str, dict[str, Any]],
    accts: dict[str, dict[str, dict[str, Any]]],
    cfg: Config,
) -> dict[str, Any]:
    """비용마다 경로 지표 · 차이 · 하위 구간 · 비용 대조 · 부트스트랩(연속 평가가 성립할 때만 부름)."""
    days = wk[PATHS[0]]["days"]
    ends = end_index(weeks, days)
    years = AC.calendar_years(days[0][0], days[-1][0])
    wret = {
        path: {name: weekly(accts[path][name]["value"], ends) for name, _ in COSTS}
        for path in PATHS
    }
    out: dict[str, Any] = {
        "years": years,
        "start": start_label(days),
        "end": days[-1][0],
    }
    # 같은 경로 0bp 연복리 = 가격 몫 · 비용 몫을 나누는 기준(판정 §3)
    cagr0 = {p: AC.cagr(accts[p][ZERO]["value"][-1] / START, years) for p in PATHS}
    for name, c in COSTS:
        ps = {p: path_stats(accts[p][name], days, len(weeks), years) for p in PATHS}
        row: dict[str, Any] = {"paths": ps}
        row["diff"] = {key: ps[a]["cagr"] - ps[b]["cagr"] for key, a, b in PAIRS_ALL}
        row["mdd_diff"] = {key: ps[a]["mdd"] - ps[b]["mdd"] for key, a, b in PAIRS}
        row["ci"] = {}
        for key, a, b in PAIRS:
            ra, rb = wret[a][name], wret[b][name]
            row["ci"][key] = _ci(
                [math.log1p(x) - math.log1p(y) for x, y in zip(ra, rb)]
            )
        row["decompose"] = {
            p: {
                "price": cagr0[p] - ps["hold"]["cagr"],
                "cost": ps[p]["cagr"] - cagr0[p],
            }
            for p in ("monthly", "recent")
        }
        row["k_check"] = {
            p: k_check(accts[p][name], accts[p][ZERO], days, c, years) for p in PATHS
        }
        row["subs"] = sub_stats(
            weeks, days, ends, {p: accts[p][name] for p in PATHS}, len(cfg.subs)
        )
        out[name] = row
    out["weekly"] = wret
    return out


def judge(summ: Optional[dict[str, Any]], cnt: dict[str, Any]) -> dict[str, Any]:
    """판정 §2 순서 — summ = None 이면 연속 평가 불가."""
    gaps = sum(cnt["paths"][p]["gaps"] for p in PATHS)
    n = cnt["paths"]["recent"]["switches"]
    why = []
    if gaps or summ is None:
        why.append(f"연속 평가 불가(평가 불가 날 {gaps})")
    if n < CHANGE_MIN:
        why.append(f"최근 우위 경로 실제 모의 교체 {n} < {CHANGE_MIN}")
    if why:
        return _verdict("UNDECIDABLE", None, why)
    b, hi = summ[BASE], summ[HIGH]
    d = b["diff"]["recent_hold"]
    lo = b["ci"]["recent_hold"]["lo"]
    cond = {
        "r1": d >= CAGR_MIN,
        "r2": lo is not None and lo > 0,
        "r3": b["paths"]["recent"]["mdd"] <= b["paths"]["hold"]["mdd"] + MDD_ALLOW,
        "r4": sum(1 for s in b["subs"] if s.get("recent_hold", 0.0) > 0)
        >= SUB_WINS_MIN,
        "r5": hi["diff"]["recent_hold"] > 0,
    }
    labels = dict(CRITERIA)
    if d <= 0 or not cond["r3"]:
        failed = (["20bp 연복리 차이 ≤ 0"] if d <= 0 else []) + (
            [labels["r3"]] if not cond["r3"] else []
        )
        return _verdict("NOT_OBSERVED", cond, failed)
    failed = [labels[k] for k, _ in CRITERIA if not cond[k]]
    return _verdict("RETRO" if failed else "CANDIDATE", cond, failed)


def _verdict(v: str, cond: Optional[dict], failed: list[str]) -> dict[str, Any]:
    return {"verdict": v, "label": VERDICTS[v], "conditions": cond, "failed": failed}


def cases(
    weeks: Sequence[dict[str, Any]],
    wk: dict[str, dict[str, Any]],
    accts: dict[str, dict[str, dict[str, Any]]],
    cfg: Config,
) -> dict[str, Any]:
    """결과 첫 장 사례(잠금 전 고정 신호일) — 경로마다 판단 · 체결 · 비용별 한 주 결과."""
    days = wk[PATHS[0]]["days"]
    ends = end_index(weeks, days)
    at = {w["signal"]: n for n, w in enumerate(weeks)}
    out: dict[str, Any] = {}
    for key, sig, label in cfg.cases:
        n = at.get(sig)
        if n is None:
            out[key] = {"signal": sig, "label": label, "found": False}
            continue
        row: dict[str, Any] = {
            "signal": sig,
            "label": label,
            "found": True,
            "week": weeks[n],
            "paths": {},
        }
        for path in PATHS:
            per = {}
            for name, _ in COSTS:
                ac = accts[path][name]
                v0 = START if n == 0 else ac["value"][ends[n - 1]]
                v1 = ac["value"][ends[n]]
                tr = next((t for t in ac["trades"] if t["signal"] == sig), None)
                per[name] = {
                    "v_prev": v0,
                    "v_end": v1,
                    "ret": None if v0 is None or v1 is None else v1 / v0 - 1.0,
                    "trade": tr,
                }
            row["paths"][path] = {"decision": wk[path]["weeks"][n], "costs": per}
        out[key] = row
    return out


def compute(
    data: Any,
    weeks: Sequence[dict[str, Any]],
    wk: dict[str, dict[str, Any]],
    cnt: dict[str, Any],
    cfg: Config,
) -> dict[str, Any]:
    accts = ST.accounts(data, weeks, wk)
    ok = all(v is not None for p in PATHS for v in accts[p][ZERO]["value"])
    summ = summarize(weeks, wk, accts, cfg) if ok else None
    return {
        "accounts": accts,
        "summary": summ,
        "judgment": judge(summ, cnt),
        "cases": cases(weeks, wk, accts, cfg) if ok else None,
    }
