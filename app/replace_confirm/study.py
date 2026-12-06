"""주 기록(선정 시점) → 세 경로 평가 → 요약 · 판정(PLAN V1 §2 ~ §6 · 판정 §1 · §2).

```text
주 기록   신호일 i 종가까지만: 1개월 창 · 전체 후보 P · A · B · 1개월 차이 · 5거래일 차이 · 두 규칙 선택
          + 시작(i + 1) · 평가(같은 ISO 주 마지막 거래일)의 행 · 체결 가능 · 가격 구간 여부(값은 보지 않음)
평가      공통 유효 주만: V = I[평가] ÷ O*[시작] · 비용 0 · 20 · 40bp 마다 세 경로 · D · G · 분해
요약      예정 주 달력 자리(빈 자리 = 공통 밖)로 블록 부트스트랩 · 하위 기간 · 피한 불리한 교체 · 놓친 유리한 교체
```
"""

from __future__ import annotations

import collections
import math
from typing import Any, Optional, Sequence

from app.candidate_compare import population as PO
from app.entry_timing import data as DA
from app.entry_timing.study import bootstrap
from app.replace_confirm.protocol import (
    A,
    BASE,
    CHANGE_MIN,
    COSTS,
    CRITERIA,
    GAIN_MIN,
    LOOKBACK_1M,
    OFFICIAL,
    RECENT_DAYS,
    REFERENCE,
    SUB_WINS_MIN,
    TOP_N,
    VALID_DEN,
    VALID_NUM,
    VERDICTS,
    CheckRequired,
    Config,
    k_of,
)

SCHEDULED = (
    "SELECTED",
    "NO_B",
    "A_MISSING",
    "RECENT_MISSING",
)  # 예정 주(창 있음 · 평가 주 있음 · 경계 아님)


def span_of(d: str, spans: dict) -> Optional[str]:
    return next((n for n, (lo, hi) in spans.items() if lo <= d <= hi), None)


def sub_of(d: str, subs: Sequence) -> Optional[int]:
    return next((q for q, (lo, hi) in enumerate(subs) if lo <= d <= hi), None)


def _fin(v: float) -> bool:
    return math.isfinite(v) and v > 0


def recent(p: DA.Panel, j: int, i: int) -> tuple[Optional[float], Optional[str]]:
    """5거래일 수익률(같은 가격 구간 · 유효 값) 또는 결측 사유."""
    a = i - RECENT_DAYS
    if a < 0:
        return None, "축 처음보다 앞"
    if not (p.has_row[j, a] and p.has_row[j, i]):
        return None, "가격 행 없음"
    if p.seg[j, a] != p.seg[j, i]:
        return None, "가격 구간 바뀜"
    x, y = float(p.I[j, a]), float(p.I[j, i])
    if not (_fin(x) and _fin(y)):
        return None, "가격 값 없음"
    return y / x - 1.0, None


def slot(data: PO.Data, j: int, e1: int, e2: int) -> str:
    """시작 체결 · 평가 가능 여부(값은 보지 않음) — OK 또는 사유."""
    p = data.panel
    if not p.has_row[j, e1]:
        return "NO_ROW_START"
    if not p.exec_ok[j, e1]:
        v = data.vol[j, e1]
        return "NO_TRADE_START" if math.isfinite(v) and v <= 0 else "NOT_EXEC_START"
    if not p.has_row[j, e2]:
        return "NO_ROW_END"
    if p.seg[j, e2] != p.seg[j, e1]:
        return "SEG_BREAK"
    if not _fin(float(p.I[j, e2])):
        return "NO_VALUE_END"
    return "OK"


def select(p: DA.Panel, ci: dict, i: int, s: int) -> dict[str, Any]:
    """신호일 i 종가까지로 A · B · 두 규칙 선택(판정 §1 Q1 · Q2)."""
    pop = PO.population(p, i, s, [i])
    a = next((x for x in pop if x["code"] == A), None)
    b = next((x for x in pop[:TOP_N] if x["code"] != A), None)
    out: dict[str, Any] = {
        "n_pop": len(pop),
        "head": [[x["code"], x["ret"]] for x in pop[:3]],
        "a_rank": a["orig_rank"] if a else None,
        "b": None,
        "m_swap": False,
        "r_swap": False,
    }
    if a is None:
        return {**out, "status": "A_MISSING"}
    out["a_ret_1m"] = a["ret"]
    if b is None:
        return {**out, "status": "NO_B"}
    m = b["ret"] - a["ret"] > 0
    ra, why_a = recent(p, ci[A], i)
    rb, why_b = recent(p, ci[b["code"]], i)
    out.update(
        b=b["code"],
        b_rank=b["orig_rank"],
        b_ret_1m=b["ret"],
        d_1m=b["ret"] - a["ret"],
        a_ret_5d=ra,
        b_ret_5d=rb,
        m_swap=m,
    )
    # 판정 §1 Q2 — 선택된 B(또는 A)의 최근 자료 부족 = 판단 자료 결측(월간 조건과 무관)
    if ra is None or rb is None:
        why = f"A {why_a}" if ra is None else f"B {why_b}"
        return {**out, "m_swap": False, "status": "RECENT_MISSING", "why": why}
    d5 = rb - ra
    return {**out, "d_5d": d5, "r_swap": m and d5 > 0, "status": "SELECTED"}


def week_records(data: PO.Data, cfg: Config) -> list[dict[str, Any]]:
    """기간 안 모든 신호 주(달력 순) — 선정 시점 값과 시작 · 평가 근거 여부만."""
    p = data.panel
    axis, ci = p.axis, p.ci
    if A not in ci:
        raise CheckRequired(f"{A} 행이 없음")
    sig = DA.weekly_signals(axis)
    out: list[dict[str, Any]] = []
    for k, i in enumerate(sig):
        d = axis[i]
        span = span_of(d, cfg.spans)
        if span is None:
            continue
        sub = sub_of(d, cfg.subs) if span == OFFICIAL else None
        rec: dict[str, Any] = {"signal": d, "span": span, "sub": sub, "common": False}
        out.append(rec)
        s = DA.window_start(axis, i, LOOKBACK_1M)
        if s is None or i < RECENT_DAYS:
            rec["status"] = "NO_WINDOW"
            continue
        if k + 1 >= len(sig):
            rec["status"] = "IMMATURE"
            continue
        e1, e2 = i + 1, sig[k + 1]
        if DA.week(axis[e1]) != DA.week(axis[e2]):
            raise CheckRequired(f"{d}: 시작일과 평가일이 다른 주")
        rec.update(
            window=[axis[s], d],
            recent_from=axis[i - RECENT_DAYS],
            start=axis[e1],
            end=axis[e2],
            hold_days=e2 - e1 + 1,
        )
        if span == REFERENCE and axis[e2] > cfg.spans[REFERENCE][1]:
            rec["status"] = "BOUNDARY"
            continue
        rec.update(select(p, ci, i, s))
        if rec["status"] not in ("SELECTED", "NO_B"):
            continue
        need = [A] + ([rec["b"]] if rec["m_swap"] else [])
        rec["avail"] = {c: slot(data, ci[c], e1, e2) for c in need}
        rec["common"] = all(v == "OK" for v in rec["avail"].values())
    return out


def counts(weeks: Sequence[dict[str, Any]], cfg: Config) -> dict[str, dict[str, Any]]:
    """분모(선정 시점 · 결과 전) — 구간마다."""
    out: dict[str, dict[str, Any]] = {}
    for span in cfg.spans:
        ws = [w for w in weeks if w["span"] == span]
        sched = [w for w in ws if w["status"] in SCHEDULED]
        com = [w for w in sched if w["common"]]
        change = [w for w in com if w["m_swap"] and not w["r_swap"]]
        holds = collections.Counter(
            f"{c}:{v}"
            for w in sched
            if not w["common"] and "avail" in w
            for c, v in w["avail"].items()
            if v != "OK"
        )
        prev, same = None, 0
        for w in sched:
            same += int(w["b"] is not None and w["b"] == prev)
            prev = w["b"]
        out[span] = {
            "weeks": len(ws),
            "scheduled": len(sched),
            "common": len(com),
            "change": len(change),
            "status": dict(
                sorted(collections.Counter(w["status"] for w in ws).items())
            ),
            "holds": dict(sorted(holds.items())),
            "monthly_swaps": sum(1 for w in com if w["m_swap"]),
            "recent_swaps": sum(1 for w in com if w["r_swap"]),
            "a_in_top": sum(1 for w in sched if (w["a_rank"] or TOP_N + 1) <= TOP_N),
            "same_b_as_prev": same,
            "hold_days": dict(
                sorted(collections.Counter(str(w["hold_days"]) for w in com).items())
            ),
            "change_by_sub": (
                [sum(1 for w in change if w["sub"] == q) for q in range(len(cfg.subs))]
                if span == OFFICIAL
                else None
            ),
            "first": sched[0]["signal"] if sched else None,
            "last": sched[-1]["signal"] if sched else None,
        }
    return out


def _value(p: DA.Panel, j: int, e1: int, e2: int) -> dict[str, float]:
    o, c = float(p.O[j, e1]), float(p.I[j, e2])
    if not (_fin(o) and _fin(c)):
        raise CheckRequired("공통 유효 주인데 시작 · 평가 값이 없음")
    return {"open": o, "close": c, "v": c / o}


def paths(va: float, vb: Optional[float], m: bool, r: bool, change: bool) -> dict:
    """비용마다 세 경로 · D · G · (갈린 주) 가격 · 비용 몫."""
    out = {}
    for name, c in COSTS:
        k = k_of(c)
        keep = va - 1.0
        swap = None if vb is None else k * vb - 1.0
        monthly = swap if m else keep
        rec = swap if r else keep
        row = {
            "keep": keep,
            "monthly": monthly,
            "recent": rec,
            "D": rec - monthly,
            "G": rec - keep,
            "Gm": monthly - keep,
        }
        if change:
            row.update(price=va - vb, cost=(1.0 - k) * vb)
        out[name] = row
    return out


def evaluate(data: PO.Data, weeks: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """공통 유효 주의 평가(선택은 주 기록 그대로 · 여기서 바꾸지 않음)."""
    p = data.panel
    pos = {d: n for n, d in enumerate(p.axis)}
    ci = p.ci
    rows = []
    for w in weeks:
        if not w["common"]:
            continue
        e1, e2 = pos[w["start"]], pos[w["end"]]
        va = _value(p, ci[A], e1, e2)
        vb = _value(p, ci[w["b"]], e1, e2) if w["m_swap"] else None
        change = w["m_swap"] and not w["r_swap"]
        rows.append(
            {
                "signal": w["signal"],
                "span": w["span"],
                "sub": w["sub"],
                "change": change,
                "A": va,
                "B": vb,
                "paths": paths(
                    va["v"], vb and vb["v"], w["m_swap"], w["r_swap"], change
                ),
            }
        )
    return rows


def _mean(xs: Sequence[float]) -> Optional[float]:
    return sum(xs) / len(xs) if xs else None


def _ci(b: dict[str, Any]) -> dict[str, Any]:
    return {k: b[k] for k in ("mean", "lo", "hi", "n_slots", "n_valid", "draws_used")}


def summarize(
    weeks: Sequence[dict[str, Any]],
    rows: Sequence[dict[str, Any]],
    span: str,
    cost: str,
    cfg: Config,
) -> dict[str, Any]:
    """한 구간 · 한 비용의 요약(달력 자리 = 예정 주)."""
    sched = [w for w in weeks if w["span"] == span and w["status"] in SCHEDULED]
    by = {r["signal"]: r for r in rows if r["span"] == span}
    vals = [by[w["signal"]]["paths"][cost] for w in sched if w["signal"] in by]
    out: dict[str, Any] = {
        "scheduled": len(sched),
        "common": len(vals),
        "D_ci": _ci(
            bootstrap(
                [
                    by[w["signal"]]["paths"][cost]["D"] if w["signal"] in by else None
                    for w in sched
                ]
            )
        ),
        "G_ci": _ci(
            bootstrap(
                [
                    by[w["signal"]]["paths"][cost]["G"] if w["signal"] in by else None
                    for w in sched
                ]
            )
        ),
    }
    for key in ("keep", "monthly", "recent", "D", "G", "Gm"):
        out[key] = _mean([v[key] for v in vals])
    ch = [
        by[w["signal"]]
        for w in sched
        if w["signal"] in by and by[w["signal"]]["change"]
    ]
    ds = [r["paths"][cost]["D"] for r in ch]
    avoided = [d for d in ds if d > 0]
    missed = [d for d in ds if d < 0]
    n = len(vals)
    price = sum(r["paths"][cost]["price"] for r in ch)
    costp = sum(r["paths"][cost]["cost"] for r in ch)
    out["change"] = {
        "n": len(ch),
        "avoided": {"n": len(avoided), "sum": sum(avoided), "mean": _mean(avoided)},
        "missed": {"n": len(missed), "sum": sum(missed), "mean": _mean(missed)},
        "zero": len(ds) - len(avoided) - len(missed),
        "price_sum": price,
        "cost_sum": costp,
        "price_per_week": price / n if n else None,
        "cost_per_week": costp / n if n else None,
    }
    if span == OFFICIAL:
        subs = []
        for q in range(len(cfg.subs)):
            sv = [
                by[w["signal"]]["paths"][cost]
                for w in sched
                if w["sub"] == q and w["signal"] in by
            ]
            subs.append(
                {
                    "n": len(sv),
                    "change": sum(1 for r in ch if r["sub"] == q),
                    "D": _mean([v["D"] for v in sv]),
                    "G": _mean([v["G"] for v in sv]),
                }
            )
        out["subs"] = subs
    return out


def judge(s: dict[str, dict[str, Any]], cnt: dict[str, Any]) -> dict[str, Any]:
    """공식 구간 판정(판정 §2 순서) — s = 비용 이름 → 요약."""
    sched, com, change = cnt["scheduled"], cnt["common"], cnt["change"]
    if com * VALID_DEN < sched * VALID_NUM or change < CHANGE_MIN:
        return {
            "verdict": "UNDECIDABLE",
            "label": VERDICTS["UNDECIDABLE"],
            "conditions": None,
            "failed": [],
        }
    b, hi, zero = s[BASE], s["c40"], s["c0"]
    if b["D"] <= 0:
        return {
            "verdict": "NOT_OBSERVED",
            "label": VERDICTS["NOT_OBSERVED"],
            "conditions": None,
            "failed": [],
        }
    cond = {
        "d20_gain": b["D"] >= GAIN_MIN,
        "d20_lo": b["D_ci"]["lo"] > 0,
        "g20": b["G"] >= 0,
        "subs": sum(1 for x in b["subs"] if x["D"] is not None and x["D"] > 0)
        >= SUB_WINS_MIN,
        "d40": hi["D"] > 0,
        "g40": hi["G"] >= 0,
        "d0": zero["D"] > 0,
    }
    failed = [label for key, label in CRITERIA if not cond[key]]
    v = "CANDIDATE" if not failed else "RETRO"
    return {"verdict": v, "label": VERDICTS[v], "conditions": cond, "failed": failed}


def cases(
    weeks: Sequence[dict[str, Any]], rows: Sequence[dict[str, Any]]
) -> dict[str, Any]:
    """손 계산 사례(잠금 전 고정 규칙 = 공식 구간 시간순 첫 사례) — 선택이 같은 첫 주 · 갈린 첫 주."""
    by = {r["signal"]: r for r in rows}
    out: dict[str, Any] = {"same": None, "change": None}
    for w in weeks:
        if w["span"] != OFFICIAL or w["signal"] not in by:
            continue
        key = "change" if by[w["signal"]]["change"] else "same"
        if out[key] is None:
            out[key] = {"week": w, "row": by[w["signal"]]}
    return out


def compute(
    data: PO.Data, weeks: Sequence[dict[str, Any]], cnt: dict, cfg: Config
) -> dict[str, Any]:
    """평가 → 구간 × 비용 요약 → 공식 판정 · 사례."""
    rows = evaluate(data, weeks)
    summ = {
        span: {name: summarize(weeks, rows, span, name, cfg) for name, _ in COSTS}
        for span in cfg.spans
    }
    return {
        "rows": rows,
        "summary": summ,
        "judgment": judge(summ[OFFICIAL], cnt[OFFICIAL]),
        "cases": cases(weeks, rows),
    }
