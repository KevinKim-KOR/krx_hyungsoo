"""독립 다시 계산 — 입력 사본 엄격 읽기 · 분모 · 세 경로 · 표 · 사례 · 판정(실행 쪽 data · rules · account · study 를 부르지 않음).

```text
입력   잠긴 입력 사본을 이 모듈의 형식표로 따로 엄격 읽기(칸 · schema · 행 꼴 · 실제 날짜 · 오름차순 · 양수)
판정 값 verify_calc.LIT(PLAN 판정 원문을 옮긴 값) · protocol 값과 다르면 확인 필요
분모   자료 점검 · 준비 구간 사건 찾기 재생 · 고정 비중(numpy 평균) · 확인 구간 달력
실행   전체 축 사건 찾기 → 세 경로 × 비용 · 지표 · 차이 · 조건 · 해별 · 하락 구간 · 사례표 · 완결 수 · 판정
```
"""

from __future__ import annotations

import datetime as dt
import math
import re
from collections import Counter
from typing import Any, Optional

import numpy as np

from app.drawdown_allocation import records as RR
from app.drawdown_allocation import verify_calc as VC
from app.drawdown_allocation.protocol import (
    SCHEMA,
    VERDICTS,
    CheckRequired,
    Config,
    working_values,
)

LIT = VC.LIT
COSTS = LIT["costs"]
BASE, CHECK = LIT["base"], LIT["check"]
WAYS = ("hold", "fixed", "signal")
IN_KEYS = {
    "schema", "source", "source_sha256", "source_table", "source_rows", "source_first",
    "source_last", "axis_end", "rows",
}  # fmt: skip
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
STATE_W = {"FULL": 1.0, "DEF": 0.5, "EARLY": 0.75}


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


# ── 자료 점검 ─────────────────────────────────────────────────────────────


def _good(v: float) -> bool:
    return math.isfinite(v) and v > 0


def _cl(L: dict, t: int, seg0: int) -> bool:
    return bool(L["row"][t]) and _good(L["I"][t]) and L["seg"][t] == seg0


def _op(L: dict, t: int) -> bool:
    return bool(L["ok"][t]) and _good(L["O"][t])


def _span(L: dict, lo: int, hi: int, olo: int) -> dict[str, Any]:
    d = L["d"]
    mc = [d[t] for t in range(lo, hi + 1) if not _cl(L, t, L["seg"][lo])]
    mo = [d[t] for t in range(olo, hi + 1) if not _op(L, t)]
    return {
        "first": d[lo], "last": d[hi], "days": hi - lo + 1, "close_ok": hi - lo + 1 - len(mc),
        "open_ok": hi - olo + 1 - len(mo), "open_days": hi - olo + 1, "missing_close": mc[:5],
        "missing_open": mo[:5], "segments": len(set(L["seg"][lo : hi + 1])),  # noqa: E203
    }  # fmt: skip


def _months(d: list[str], c0: int) -> list[int]:
    seen, out = set(), []
    for t in range(c0, len(d)):
        if d[t][:7] not in seen:
            seen.add(d[t][:7])
            out.append(t)
    return out


# ── 사례 · 분모 ───────────────────────────────────────────────────────────


def _case(L: dict, c: dict) -> dict[str, Any]:
    d, kv = L["d"], L["kv"]

    def day(t: Optional[int]) -> Optional[str]:
        return None if t is None else d[t]

    return {
        "s": d[c["s"]], "peak_day": d[c["peak_day"]], "peak": kv[c["peak_day"]],
        "low_day": d[c["low_day"]], "low": kv[c["low_day"]], "early": day(c["early"]),
        "invalid": day(c["invalid"]), "confirm": day(c["confirm"]),
        "days_to_confirm": None if c["confirm"] is None else c["confirm"] - c["s"],
        "events": [d[t] for t in c["events"]], "held": [d[t] for t in c["held"]],
    }  # fmt: skip


def _state(cs: list[dict]) -> str:
    if not cs or cs[-1]["confirm"] is not None:
        return "FULL"
    c = cs[-1]
    return "DEF" if c["invalid"] is not None or c["early"] is None else "EARLY"


def _odates(d: list[str], od: list[dict], limit: int) -> list[list]:
    return [
        [o["kind"], d[o["signal"]], d[o["fill"]] if o["fill"] <= limit else None, o["target"]]
        for o in od
    ]  # fmt: skip


def counts(L: dict) -> dict[str, Any]:
    """분모 — 준비 구간만 잘라 사건 찾기 재생 · 고정 비중 · 자료 점검 · 달력."""
    d = L["d"]
    c0 = next(i for i, x in enumerate(d) if x >= LIT["split"])
    hi = len(d) - 1
    kp = L["k"][:c0]
    on = VC.defense(kp)
    p0 = next(t for t, v in enumerate(on) if v is not None)
    cs = VC.cases(kp, on)
    od = VC.orders(cs)
    chk = _span(L, p0, c0 - 1, p0 + 1)
    plan = {o["fill"]: o["target"] for o in od if o["fill"] <= c0 - 1}
    bad = [d[t] for t in sorted(plan) if not _op(L, t)]
    reason = None
    if chk["close_ok"] != chk["days"]:
        reason = f"준비 구간 069500 종가 · 연결 구간 결측(첫 {chk['missing_close'][0]})"
    elif bad:
        reason = f"준비 구간 체결일 시가 체결 불가(첫 {bad[0]})"
    w_fix = trades = None
    if reason is None:
        pr = VC.path(L["I"], L["O"], p0, c0 - 1, plan, COSTS[BASE], False)
        w_fix = float(np.mean(pr["weights"]))
        trades = pr["trades"]
    held = Counter(str(VC.held_at(od, t)) for t in range(p0, c0))
    st = _state(cs)
    mf = _months(d, c0)
    days = (dt.date.fromisoformat(d[hi]) - dt.date.fromisoformat(d[c0])).days
    return {
        "data": L["check"],
        "prep": {
            "first_eligible": d[p0], "last": d[c0 - 1], "data": chk, "reason": reason,
            "w_fix": w_fix, "trades": trades, "orders": _odates(d, od, c0),
            "cases": [_case(L, c) for c in cs], "target_days": dict(sorted(held.items())),
            "end_state": st, "first_open_target": STATE_W[st],
            "first_open_signal": any(o["fill"] == c0 for o in od),
        },
        "confirm": {
            "data": _span(L, c0, hi, c0), "months": len(mf), "month_firsts": [d[t] for t in mf],
            "calendar_days": days, "years": days / LIT["year_days"],
        },
    }  # fmt: skip


# ── 실행 다시 계산 ─────────────────────────────────────────────────────────


def _lab(dates: list[str], i: Optional[int]) -> Optional[str]:
    return None if i is None else ("start" if i == 0 else dates[i - 1])


def _met(p: dict, dates: list[str], yrs: float) -> dict[str, Any]:
    v = [1.0] + p["values"]
    x = VC.dd(v)
    end = p["values"][-1]
    return {
        "end": end, "cagr": end ** (1.0 / yrs) - 1.0, "mdd": x["mdd"],
        "peak": _lab(dates, x["peak"]),
        "trough": _lab(dates, x["trough"]), "recovery": _lab(dates, x["recovery"]),
        "weight": float(np.mean(p["weights"])), "trades": p["trades"], "fees": p["fees"],
    }  # fmt: skip


def _diff(sm: dict) -> tuple[dict, dict]:
    diffs, conds = {}, {}
    for cost in COSTS:
        h, f, s = (sm[cost][w] for w in WAYS)
        x = {
            "cagr_fix": s["cagr"] - f["cagr"], "cagr_hold": s["cagr"] - h["cagr"],
            "mdd_gain_fix": f["mdd"] - s["mdd"], "mdd_gain_hold": h["mdd"] - s["mdd"],
            "expo": s["weight"] - f["weight"],
        }  # fmt: skip
        diffs[cost] = x
        conds[cost] = {
            "t1": x["mdd_gain_fix"] >= LIT["t1_mdd_fix"], "t2": x["cagr_fix"] >= LIT["t2_cagr_fix"],
            "t3": x["cagr_hold"] >= LIT["t3_cagr_hold"],
            "t4": x["mdd_gain_hold"] > LIT["t4_mdd_hold"],
        }  # fmt: skip
    conds[BASE]["t5"] = abs(diffs[BASE]["expo"]) <= LIT["t5_expo"]
    return diffs, conds


def _years(dates: list[str], v: list[float]) -> list[dict]:
    out, base = [], 1.0
    for y in sorted({x[:4] for x in dates}):
        idx = [i for i, x in enumerate(dates) if x[:4] == y]
        seg = [base] + [v[i] for i in idx]
        out.append(
            {"year": y, "first": dates[idx[0]], "last": dates[idx[-1]],
             "ret": v[idx[-1]] / base - 1.0, "mdd": VC.dd(seg)["mdd"]}
        )  # fmt: skip
        base = v[idx[-1]]
    return out


def _judge(
    missing: list, done: int, conds: Optional[dict], diffs: Optional[dict]
) -> dict:
    def mk(code: str, why: list, bd: list) -> dict:
        return {"code": code, "label": VERDICTS[code], "why": why, "boundary": bd}

    if missing or done < LIT["min_complete"] or conds is None or diffs is None:
        return mk("UNDECIDABLE", list(missing) or ["no_complete_case"], [])
    th = {"t1": ("mdd_gain_fix", LIT["t1_mdd_fix"]), "t2": ("cagr_fix", LIT["t2_cagr_fix"]),
          "t3": ("cagr_hold", LIT["t3_cagr_hold"]),
          "t4": ("mdd_gain_hold", LIT["t4_mdd_hold"])}  # fmt: skip
    bd = [
        f"{cost}:{t}" for cost in COSTS for t, (key, v) in th.items()
        if abs(diffs[cost][key] - v) <= VC.TIE
    ]  # fmt: skip
    if abs(abs(diffs[BASE]["expo"]) - LIT["t5_expo"]) <= VC.TIE:
        bd.append(f"{BASE}:t5")
    miss = [t for t in th if not conds[BASE][t]]
    if miss:
        return mk("NOT_OBSERVED", miss, bd)
    more = ([] if conds[BASE]["t5"] else ["t5"]) + [
        f"{CHECK}:{t}" for t in th if not conds[CHECK][t]
    ]
    return mk("RETRO" if more else "CANDIDATE", more, bd)


def run_part(L: dict, w_fix: Optional[float]) -> dict[str, Any]:
    """확인 구간 — 실행 쪽 compute 와 같은 모양(곡선은 rows 로)."""
    d = L["d"]
    c0 = next(i for i, x in enumerate(d) if x >= LIT["split"])
    hi = len(d) - 1
    dates = d[c0:]
    on = VC.defense(L["k"])
    cs = VC.cases(L["k"], on)
    od = VC.orders(cs)
    inherit = VC.held_at(od, c0)
    sig = {o["fill"]: o["target"] for o in od if c0 < o["fill"] <= hi}
    if inherit != 1.0:
        sig[c0] = inherit
    mf = _months(d, c0)
    plans = {
        "hold": {},
        "fixed": {t: w_fix for t in mf} if w_fix is not None else {},
        "signal": sig,
    }
    missing = []
    if w_fix is None:
        missing.append("준비 구간 고정 비중을 정할 수 없음(준비 구간 결측)")
    mc = [d[t] for t in range(c0, hi + 1) if not _cl(L, t, L["seg"][c0])]
    if mc:
        missing.append(
            f"확인 구간 069500 종가 · 연결 구간 결측 {len(mc)}일(첫 {mc[0]})"
        )
    need = sorted({c0, *plans["fixed"], *sig})
    mo = [d[t] for t in need if not _op(L, t)]
    if mo:
        missing.append(f"확인 구간 체결일 시가 체결 불가 {len(mo)}일(첫 {mo[0]})")
    rep: dict[str, Any] = {
        "inherit": {"target": inherit, "traded": inherit != 1.0,
                    "signal_at_first_open": any(o["fill"] == c0 for o in od)},
        "missing": missing, "summary": None, "diffs": None, "conds": None, "years": None,
        "windows": None,
    }  # fmt: skip
    curve = None
    base = None
    if not missing:
        yrs = VC.years(d[c0], d[hi])
        allp = {
            cost: {w: VC.path(L["I"], L["O"], c0, hi, plans[w], cv, True) for w in WAYS}
            for cost, cv in COSTS.items()
        }
        base = allp[BASE]
        sm = {
            cost: {w: _met(p, dates, yrs) for w, p in ps.items()}
            for cost, ps in allp.items()
        }
        rep["summary"] = sm
        rep["diffs"], rep["conds"] = _diff(sm)
        rep["years"] = {w: _years(dates, base[w]["values"]) for w in WAYS}
        vals = {w: [1.0] + base[w]["values"] for w in WAYS}
        wins = []
        for w in WAYS:
            x = VC.dd(vals[w])
            wins.append(
                {"path": w, "mdd": x["mdd"], "peak": _lab(dates, x["peak"]),
                 "trough": _lab(dates, x["trough"]), "recovery": _lab(dates, x["recovery"]),
                 "change": {q: vals[q][x["trough"]] / vals[q][x["peak"]] - 1.0 for q in WAYS}}
            )  # fmt: skip
        rep["windows"] = wins
        curve = {
            cost: {
                w: {"values": p["values"], "weights": p["weights"],
                    "fills": [[d[f["pos"]], f["target"], f["before"], f["fee"], f["moved"]]
                              for f in p["fills"]]}
                for w, p in ps.items()
            }
            for cost, ps in allp.items()
        }  # fmt: skip
    rows_c = _case_rows(L, cs, od, on, c0, hi, base)
    done = sum(1 for r in rows_c if r["complete"])
    rep["cases"] = rows_c
    rep["complete"] = done
    rep["judge"] = _judge(missing, done, rep["conds"], rep["diffs"])
    tiny = None
    if curve is not None:
        tiny = {
            cost: {
                w: [i for i, f in enumerate(p["fills"]) if f["tiny"]]
                for w, p in ps.items()
            }
            for cost, ps in allp.items()
        }
    return {"report": rep, "rows": {"dates": dates, "curve": curve}, "tiny": tiny}


def reconcile(run_rows: Any, rc: dict[str, Any]) -> list[str]:
    """퇴화 체결(검산 쪽 거래액 ≤ 1e-12 × 계좌 · 비중 = 목표인 체결) — 거래 여부는 실행 쪽 정확 비교(R' ≠ R)를 따름.

    수학적으로 거래액 0 인 체결은 두 구현의 반올림에 따라 거래 여부가 갈릴 수 있다. 그 체결만 실행 쪽
    참거짓으로 맞추고 거래 수를 다시 센 뒤 나머지를 그대로 대조한다(맞춘 체결은 검산 기록 notes 에 남김).
    """
    notes: list[str] = []
    tiny = rc.get("tiny")
    if (
        not tiny
        or not isinstance(run_rows, dict)
        or not isinstance(run_rows.get("curve"), dict)
    ):
        return notes
    for cost, ps in tiny.items():
        for w, idx in ps.items():
            mine = rc["rows"]["curve"][cost][w]["fills"]
            try:
                theirs = run_rows["curve"][cost][w]["fills"]
            except (KeyError, TypeError):
                continue
            if len(theirs) != len(mine):
                continue
            for i in idx:
                if not (isinstance(theirs[i], list) and len(theirs[i]) == 5):
                    continue
                got = theirs[i][4]
                if isinstance(got, bool) and got != mine[i][4]:
                    mine[i][4] = got
                    rc["report"]["summary"][cost][w]["trades"] += 1 if got else -1
                notes.append(
                    f"퇴화 체결 {cost} {w} {mine[i][0]}: 거래 여부 = 실행 쪽 값({got})"
                )
    return notes


def _case_rows(
    L: dict, cs: list, od: list, on: list, c0: int, hi: int, base: Optional[dict]
) -> list[dict]:
    d = L["d"]
    out = []
    for i, c in enumerate(cs):
        f = None if c["confirm"] is None else c["confirm"] + 1
        if c["s"] < c0 and f is not None and f < c0:
            continue
        mine = [o for o in od if o["case"] == i]
        pre = [o for o in mine if o["fill"] < c0]
        post = [o for o in mine if o["fill"] >= c0]
        fills = [
            [o["kind"], d[o["signal"]], d[o["fill"]], o["target"], "prep"] for o in pre
        ]
        live = (
            c["s"] < c0
            and not any(o["fill"] == c0 for o in mine)
            and (f is None or f > c0)
        )
        if (
            live and VC.held_at(od, c0) != 1.0
        ):  # 경계에서 진행 중인 사례의 첫 시가 단순 승계 조정
            fills.append(["carry", None, d[c0], VC.held_at(od, c0), "span"])
        for o in post:
            p = o["fill"]
            if p > hi:
                where = "none"
            elif p == c0 and o["target"] == 1.0:
                where = "inherit"
            else:
                where = "span"
            fills.append(
                [
                    o["kind"],
                    d[o["signal"]],
                    d[p] if p <= hi else None,
                    o["target"],
                    where,
                ]
            )
        first_cut = any(o["fill"] == c0 and o["kind"] == "defense" for o in mine)
        later_cut = any(o["target"] == 0.5 and c0 < o["fill"] <= hi for o in mine)
        back = any(o["target"] == 1.0 and c0 < o["fill"] <= hi for o in mine)
        cut = first_cut or later_cut
        if c["confirm"] is None:
            status = "open"
        else:
            status = "last_day" if f > hi else "back"
        row = {
            **_case(L, c), "carried": c["s"] < c0, "fills": fills,
            "over60": c["confirm"] is not None and c["confirm"] - c["s"] > 60,
            "on_at_full": None if f is None or f > hi else on[f] is True,
            "complete": cut and back, "status": status, "change": None,
        }  # fmt: skip
        if base is not None:
            ch = {}
            for w in WAYS:
                a = 1.0 if c["s"] < c0 else base[w]["values"][c["s"] - c0]
                b = (
                    base[w]["after"][f]
                    if f is not None and f <= hi
                    else base[w]["values"][-1]
                )
                ch[w] = b / a - 1.0
            row["change"] = ch
        out.append(row)
    return out


def recompute(cfg: Config, input_raw: bytes) -> dict[str, Any]:
    """잠긴 입력 사본 바이트 → 분모 · 보고 본문 · 곡선(실행 쪽과 같은 모양) · 어떤 실패든 확인 필요."""
    if working_values() != LIT:
        raise CheckRequired(
            "검산: protocol 판정 값이 PLAN 판정 원문(검산 쪽 사본)과 다름"
        )
    try:
        doc = read_input(input_raw, cfg)
        b = VC.bench(cfg)
        L = VC.line(doc, b, cfg)
        cnt = counts(L)
        part = run_part(L, cnt["prep"]["w_fix"])
        return {"doc": doc, "seal": b["seal"], "counts": cnt, **part}
    except CheckRequired:
        raise
    except Exception as e:  # noqa: BLE001 — 재계산 실패 = 확인 필요
        raise CheckRequired(f"검산 재계산 실패({type(e).__name__}: {e})"[:300]) from e
