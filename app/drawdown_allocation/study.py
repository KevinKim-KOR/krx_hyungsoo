"""준비 구간 고정 비중 · 분모 · 세 경로 계산 · 사례표 · 판정(PLAN §2-4 · §3-3 ~ §3-7 · 판정 M2 · M9 · M11 · §3).

```text
준비    코스피를 SPLIT 앞까지 잘라 연속 규칙 재생 → 첫 판단 가능일 종가 100% 출발 · 신호 체결만 · 20bp
        → 매일 종가 비중 산술평균 = 고정 비중 · 마지막 상태 = 첫 시가 승계 목표(확인 구간 값은 쓰지 않음)
분모    자료 점검(두 구간 · 신호와 무관) · 준비 구간 재생 · 확인 구간 달력(월 첫 거래일 · 달력일) — 성과 미계산
실행    코스피 전체 축 재생(준비 부분은 분모와 같아야 함) → 세 경로 × 비용 3 → 지표 · 차이 · 조건 · 해별 · 하락 구간
판정    결측 · 완결 사례 0 = 판정 불가 → 20bp T1 ~ T4 미달 = 추가 효용 미관측 → 20bp T5 · 40bp T1 ~ T4 = 연구 후보 · 회고 설명
```
"""

from __future__ import annotations

from collections import Counter
from typing import Any, Optional

from app.drawdown_allocation import account as A
from app.drawdown_allocation import data as D
from app.drawdown_allocation import rules as R
from app.drawdown_allocation.protocol import (
    BASE,
    CHECK,
    CONDS,
    COSTS,
    MIN_COMPLETE,
    PATHS,
    T1_MDD_FIX,
    T2_CAGR_FIX,
    T3_CAGR_HOLD,
    T4_MDD_HOLD,
    T5_EXPO,
    TIE,
    VERDICTS,
    W_DEF,
    W_FULL,
)
from app.drawdown_reentry.data import Line

KINDS = ("defense", "early", "invalid", "confirm")


def _day(d: list[str], t: Optional[int]) -> Optional[str]:
    return d[t] if t is not None else None


def _case(line: Line, c: dict[str, Any]) -> dict[str, Any]:
    """사례 날짜 · 값(위치 → 날짜)."""
    d = line.dates
    conf = c["confirm"]
    return {
        "s": d[c["s"]],
        "peak_day": d[c["peak_day"]],
        "peak": line.kv[c["peak_day"]],
        "low_day": d[c["low_day"]],
        "low": line.kv[c["low_day"]],
        "early": _day(d, c["early"]),
        "invalid": _day(d, c["invalid"]),
        "confirm": _day(d, conf),
        "days_to_confirm": conf - c["s"] if conf is not None else None,
        "events": [d[t] for t in c["events"]],
        "held": [d[t] for t in c["held"]],
    }


def _orders(d: list[str], orders: list[dict[str, Any]]) -> list[list]:
    n = len(d)
    return [
        [
            o["kind"],
            d[o["signal"]],
            d[o["fill"]] if o["fill"] < n else None,
            o["target"],
        ]
        for o in orders
    ]


def prep(line: Line) -> dict[str, Any]:
    """준비 구간만 — 연속 규칙 재생 · 고정 비중 · 끝 상태 · 첫 시가 목표(확인 구간 코스피 · 가격 미사용)."""
    c0 = D.split_at(line.dates)
    hi = c0 - 1
    rp = R.replay(line.k[:c0])
    p0 = rp["p0"]
    chk = D.span_check(line, p0, hi, p0 + 1)
    plan = {o["fill"]: o["target"] for o in rp["orders"] if o["fill"] <= hi}
    bad = [line.dates[t] for t in sorted(plan) if not D.open_ok(line, t)]
    reason = None
    if chk["close_ok"] != chk["days"]:
        reason = f"준비 구간 069500 종가 · 연결 구간 결측(첫 {chk['missing_close'][0]})"
    elif bad:
        reason = f"준비 구간 체결일 시가 체결 불가(첫 {bad[0]})"
    w_fix: Optional[float] = None
    trades: Optional[int] = None
    if reason is None:
        sim = A.simulate(line.I, line.O, p0, hi, plan, COSTS[BASE], "close")
        w_fix = A.mean(sim["weights"])
        trades = sim["trades"]
    held = Counter(str(w) for w in R.held_targets(rp["orders"], p0, hi))
    d = line.dates[: c0 + 1]
    return {
        "first_eligible": line.dates[p0],
        "last": line.dates[hi],
        "data": chk,
        "reason": reason,
        "w_fix": w_fix,
        "trades": trades,
        "orders": _orders(d, rp["orders"]),
        "cases": [_case(line, c) for c in rp["cases"]],
        "target_days": dict(sorted(held.items())),
        "end_state": rp["state"],
        "first_open_target": rp["next_target"],
        "first_open_signal": any(o["fill"] == c0 for o in rp["orders"]),
    }


def counts(line: Line) -> dict[str, Any]:
    """분모 — 성과 계산 없음(확인 구간 = 자료 상태 · 달력만 · 판정 M8)."""
    c0 = D.split_at(line.dates)
    hi = len(line.dates) - 1
    return {
        "data": line.check,
        "prep": prep(line),
        "confirm": {
            "data": D.span_check(line, c0, hi, c0),
            **D.calendar(line.dates, c0),
        },
    }


# ── 실행 계산 ─────────────────────────────────────────────────────────────


def _metrics(sim: dict[str, Any], dates: list[str], years: float) -> dict[str, Any]:
    v = [1.0] + sim["values"]
    dd = A.drawdown(v)
    end = sim["values"][-1]
    return {
        "end": end,
        "cagr": A.cagr(end, years),
        "mdd": dd["mdd"],
        "peak": A.label(dates, dd["peak"]),
        "trough": A.label(dates, dd["trough"]),
        "recovery": A.label(dates, dd["recovery"]),
        "weight": A.mean(sim["weights"]),
        "trades": sim["trades"],
        "fees": sim["fees"],
    }


def judge_conds(sm: dict[str, dict[str, Any]]) -> tuple[dict, dict]:
    """비용별 차이 · 조건(T5 는 20bp 만)."""
    diffs, conds = {}, {}
    for cost, m in sm.items():
        h, f, s = m["hold"], m["fixed"], m["signal"]
        x = {
            "cagr_fix": s["cagr"] - f["cagr"],
            "cagr_hold": s["cagr"] - h["cagr"],
            "mdd_gain_fix": f["mdd"] - s["mdd"],
            "mdd_gain_hold": h["mdd"] - s["mdd"],
            "expo": s["weight"] - f["weight"],
        }
        diffs[cost] = x
        conds[cost] = {
            "t1": x["mdd_gain_fix"] >= T1_MDD_FIX,
            "t2": x["cagr_fix"] >= T2_CAGR_FIX,
            "t3": x["cagr_hold"] >= T3_CAGR_HOLD,
            "t4": x["mdd_gain_hold"] > T4_MDD_HOLD,
        }
        if cost == BASE:
            conds[cost]["t5"] = abs(x["expo"]) <= T5_EXPO
    return diffs, conds


def _boundary(diffs: dict) -> list[str]:
    """기준과의 차이가 TIE 안인 값(결과서 '경계 근접')."""
    pairs = (
        ("t1", "mdd_gain_fix", T1_MDD_FIX),
        ("t2", "cagr_fix", T2_CAGR_FIX),
        ("t3", "cagr_hold", T3_CAGR_HOLD),
        ("t4", "mdd_gain_hold", T4_MDD_HOLD),
    )
    out = []
    for cost in COSTS:
        for name, key, th in pairs:
            if abs(diffs[cost][key] - th) <= TIE:
                out.append(f"{cost}:{name}")
    if abs(abs(diffs[BASE]["expo"]) - T5_EXPO) <= TIE:
        out.append(f"{BASE}:t5")
    return out


def judge(
    missing: list[str], complete: int, conds: Optional[dict], diffs: Optional[dict]
) -> dict[str, Any]:
    """판정 §3 순서 — 사유 = 코드 목록."""
    if missing or complete < MIN_COMPLETE or conds is None or diffs is None:
        why = list(missing) or ["no_complete_case"]
        return _verdict("UNDECIDABLE", why, [])
    bound = _boundary(diffs)
    fail = [c for c in CONDS if not conds[BASE][c]]
    if fail:
        return _verdict("NOT_OBSERVED", fail, bound)
    extra = [] if conds[BASE]["t5"] else ["t5"]
    extra += [f"{CHECK}:{c}" for c in CONDS if not conds[CHECK][c]]
    return _verdict("RETRO" if extra else "CANDIDATE", extra, bound)


def _verdict(code: str, why: list[str], bound: list[str]) -> dict[str, Any]:
    return {"code": code, "label": VERDICTS[code], "why": why, "boundary": bound}


def _complete(orders: list[dict], idx: int, c0: int, hi: int) -> bool:
    """M9 — 실제 50% 감축 체결 + 실제 100% 복귀 체결이 확인 구간 시가에 모두 있음.

    감축 = 체결 c0 뒤 ~ hi 의 50% 목표(사례 시작 · 무효화) · 첫 시가(c0)는 준비 구간 마지막 종가의
    새 방어 신호(사례 시작)만(그 밖의 첫 시가 조정 = 단순 승계 · 세지 않음) · 복귀 = 체결 c0 뒤 ~ hi 의 100% 목표.
    """
    mine = [o for o in orders if o["case"] == idx]
    cut = any(
        o["target"] == W_DEF
        and (c0 < o["fill"] <= hi or (o["fill"] == c0 and o["kind"] == "defense"))
        for o in mine
    )
    back = any(o["target"] == W_FULL and c0 < o["fill"] <= hi for o in mine)
    return cut and back


def _where(o: dict[str, Any], c0: int, hi: int) -> str:
    """체결 위치 — 확인 구간 · 승계 체결(첫 시가 100% · 거래 없음) · 준비 구간 · 축 밖(체결 없음)."""
    if o["fill"] == c0 and o["target"] == W_FULL:
        return "inherit"
    if c0 <= o["fill"] <= hi:
        return "span"
    return "prep" if o["fill"] < c0 else "none"


def case_rows(
    line: Line, rp: dict[str, Any], c0: int, sims: Optional[dict[str, Any]]
) -> list[dict[str, Any]]:
    """확인 구간 사례표 — 확인 구간 시작 사례 + 경계에서 진행 중인(이월) 사례 · M11 변화율(20bp)."""
    d, on = line.dates, None
    hi = len(d) - 1
    inherit = R.target_at(rp["orders"], c0)
    out = []
    for idx, c in enumerate(rp["cases"]):
        f = c["confirm"] + 1 if c["confirm"] is not None else None
        carried = c["s"] < c0
        if carried and f is not None and f < c0:
            continue
        mine = [o for o in rp["orders"] if o["case"] == idx]
        fills = []
        for o in mine:
            if carried and inherit != W_FULL and fills and o["fill"] > c0:
                if (
                    fills[-1][4] == "prep"
                ):  # 경계에서 진행 중 · 첫 시가 단순 승계 조정(신호 없음)
                    fills.append(["carry", None, d[c0], inherit, "span"])
            fills.append(
                [o["kind"], d[o["signal"]], d[o["fill"]] if o["fill"] <= hi else None,
                 o["target"], _where(o, c0, hi)]
            )  # fmt: skip
        if carried and inherit != W_FULL and fills and fills[-1][4] == "prep":
            fills.append(["carry", None, d[c0], inherit, "span"])
        if on is None:
            on = R.SG.defense(line.k)
        row = {
            **_case(line, c),
            "carried": carried,
            "fills": fills,
            "over60": c["confirm"] is not None and c["confirm"] - c["s"] > 60,
            "on_at_full": (on[f] is True) if f is not None and f <= hi else None,
            "complete": _complete(rp["orders"], idx, c0, hi),
            "status": (
                "open" if c["confirm"] is None else ("last_day" if f > hi else "back")
            ),
            "change": None,
        }
        if sims is not None:
            row["change"] = _change(sims, c, c0, hi, carried, f)
        out.append(row)
    return out


def _change(
    sims: dict[str, Any], c: dict, c0: int, hi: int, carried: bool, f: Optional[int]
) -> dict[str, float]:
    """M11 — S 종가(이월 = 원금 1) → 100% 복귀 체결일 시가 거래 직후(미복귀 · 마지막 날 신호 = 마지막 종가)."""
    out = {}
    for p in PATHS:
        sim = sims[p]
        a = 1.0 if carried else sim["values"][c["s"] - c0]
        b = sim["after"][f] if f is not None and f <= hi else sim["values"][-1]
        out[p] = b / a - 1.0
    return out


def compute(line: Line, w_fix: Optional[float]) -> dict[str, Any]:
    """확인 구간 공식 계산 — 세 경로 × 비용 · 지표 · 조건 · 해별 · 하락 구간 · 사례표 · 판정."""
    d = line.dates
    c0 = D.split_at(d)
    hi = len(d) - 1
    dates = d[c0:]
    cal = D.calendar(d, c0)
    rp = R.replay(line.k)
    inherit = R.target_at(rp["orders"], c0)
    sig = {o["fill"]: o["target"] for o in rp["orders"] if c0 < o["fill"] <= hi}
    if inherit != W_FULL:
        sig[c0] = inherit
    mf = D.month_firsts(d, c0, hi)
    plans = {
        "hold": {},
        "fixed": {t: w_fix for t in mf} if w_fix is not None else {},
        "signal": sig,
    }
    missing = []
    if w_fix is None:
        missing.append("준비 구간 고정 비중을 정할 수 없음(준비 구간 결측)")
    bad_c = [d[t] for t in range(c0, hi + 1) if not D.close_ok(line, t, line.seg[c0])]
    if bad_c:
        missing.append(
            f"확인 구간 069500 종가 · 연결 구간 결측 {len(bad_c)}일(첫 {bad_c[0]})"
        )
    need = sorted({c0} | set(plans["fixed"]) | set(sig))
    bad_o = [d[t] for t in need if not D.open_ok(line, t)]
    if bad_o:
        missing.append(f"확인 구간 체결일 시가 체결 불가 {len(bad_o)}일(첫 {bad_o[0]})")
    out: dict[str, Any] = {
        "inherit": {
            "target": inherit,
            "traded": inherit != W_FULL,
            "signal_at_first_open": any(o["fill"] == c0 for o in rp["orders"]),
        },
        "missing": missing,
        "summary": None,
        "diffs": None,
        "conds": None,
        "years": None,
        "windows": None,
        "curve": None,
    }
    sims = None
    if not missing:
        allsim = {
            cost: {
                p: A.simulate(line.I, line.O, c0, hi, plans[p], cv, "open")
                for p in PATHS
            }
            for cost, cv in COSTS.items()
        }
        sims = allsim[BASE]
        sm = {
            cost: {p: _metrics(s, dates, cal["years"]) for p, s in ps.items()}
            for cost, ps in allsim.items()
        }
        out["summary"] = sm
        out["diffs"], out["conds"] = judge_conds(sm)
        out["years"] = {p: A.years_table(dates, sims[p]["values"]) for p in PATHS}
        out["windows"] = _windows(sims, dates)
        out["curve"] = _curve(allsim, d)
    cases = case_rows(line, rp, c0, sims)
    done = sum(1 for c in cases if c["complete"])
    out["cases"] = cases
    out["complete"] = done
    out["judge"] = judge(missing, done, out["conds"], out["diffs"])
    out["prep_orders"] = _orders(
        d[: c0 + 1], [o for o in rp["orders"] if o["fill"] <= c0]
    )
    return out


def _windows(sims: dict[str, Any], dates: list[str]) -> list[dict[str, Any]]:
    """경로마다 최대낙폭 구간(20bp) — 그 고점 → 저점에서 세 경로 각각의 가치 변화."""
    vals = {p: [1.0] + sims[p]["values"] for p in PATHS}
    out = []
    for p in PATHS:
        dd = A.drawdown(vals[p])
        pk, tr = dd["peak"], dd["trough"]
        out.append(
            {
                "path": p,
                "mdd": dd["mdd"],
                "peak": A.label(dates, pk),
                "trough": A.label(dates, tr),
                "recovery": A.label(dates, dd["recovery"]),
                "change": {q: vals[q][tr] / vals[q][pk] - 1.0 for q in PATHS},
            }
        )
    return out


def _curve(allsim: dict[str, Any], d: list[str]) -> dict[str, Any]:
    """전체 계좌 곡선(rows.json) — 경로 × 비용 · 날마다 종가 가치 · 비중 · 체결."""
    return {
        cost: {
            p: {
                "values": s["values"],
                "weights": s["weights"],
                "fills": [
                    [d[f["pos"]], f["target"], f["before"], f["fee"], f["moved"]]
                    for f in s["fills"]
                ],
            }
            for p, s in ps.items()
        }
        for cost, ps in allsim.items()
    }
