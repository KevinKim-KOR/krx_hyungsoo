"""주 목록(선정 시점) → 세 경로 판단 · 체결 · 매일 보유(값 없이) → 분모 · 비용별 계좌(PLAN V1 §2 ~ §4 · 판정 §3).

```text
주 목록   신호일 i 종가까지만: 1개월 창 · 전체 후보 P · 공통 후보 C(상위 30 첫 종목) · 069500 순위
판단      decide = 신호일까지의 값 + 그 경로의 현재 보유만(체결 가능 · 다음 날 값은 보지 않음)
체결      execute = 다음 거래일 exec_ok 두 쪽 · H 매도일 가격 구간 = 산 날 구간
보유      walk = 경로마다 주별 판단 · 매일 (날짜 · 보유 · 산 날 구간 · 평가 가능 여부 · 연결 종가)
계좌      account = 비용마다 수량 · 매일 가치 · 교체 기록(분모 count 는 계좌 값을 쓰지 않음)
```
"""

from __future__ import annotations

import collections
import datetime as dt
import math
from typing import Any, Optional, Sequence

from app.candidate_compare import population as PO
from app.continuous_replace.protocol import (
    COSTS,
    A,
    LOOKBACK_1M,
    PATHS,
    RECENT_DAYS,
    START,
    TOP_N,
    CheckRequired,
    Config,
    k_of,
)
from app.entry_timing import data as DA
from app.replace_confirm.study import recent

DEC_KEYS = (
    "held",
    "why",
    "detail",
    "held_ret_1m",
    "d_1m",
    "held_ret_5d",
    "cand_ret_5d",
    "d_5d",
    "after",
)


def _fin(v: float) -> bool:
    return math.isfinite(v) and v > 0


def sub_of(d: str, subs: Sequence) -> Optional[int]:
    return next((q for q, (lo, hi) in enumerate(subs) if lo <= d <= hi), None)


def week_list(data: PO.Data, cfg: Config) -> list[dict[str, Any]]:
    """공식 구간 신호 주(달력 순) — 선정 시점 값만(보유 · 체결 · 평가 값 없음)."""
    p = data.panel
    axis, ci = p.axis, p.ci
    if A not in ci:
        raise CheckRequired(f"{A} 행이 없음")
    sig = DA.weekly_signals(axis)
    out: list[dict[str, Any]] = []
    for k, i in enumerate(sig):
        d = axis[i]
        if not cfg.span[0] <= d <= cfg.span[1]:
            continue
        s = DA.window_start(axis, i, LOOKBACK_1M)
        if s is None or i < RECENT_DAYS or k + 1 >= len(sig):
            raise CheckRequired(f"{d}: 1개월 창 · 5거래일 · 다음 주 중 없는 것이 있음")
        e1, e2 = i + 1, sig[k + 1]
        if DA.week(axis[e1]) != DA.week(axis[e2]):
            raise CheckRequired(f"{d}: 체결일과 평가일이 다른 주")
        pop = PO.population(p, i, s, [i])
        c = pop[0] if pop else None
        a = next((x for x in pop if x["code"] == A), None)
        out.append(
            {
                "signal": d,
                "sub": sub_of(d, cfg.subs),
                "window": [axis[s], d],
                "recent_from": axis[i - RECENT_DAYS],
                "start": axis[e1],
                "end": axis[e2],
                "n_pop": len(pop),
                "cand": c["code"] if c else None,
                "cand_ret_1m": c["ret"] if c else None,
                "a_rank": a["orig_rank"] if a else None,
            }
        )
    if not out:
        raise CheckRequired("공식 구간 신호 주가 없음")
    return out


def ret_1m(
    p: DA.Panel, j: int, i: int, s: int
) -> tuple[Optional[float], Optional[str]]:
    """현재 보유의 1개월 수익률(C 와 같은 날짜 쌍 · 같은 가격 구간) 또는 결측 사유."""
    if not (p.has_row[j, s] and p.has_row[j, i]):
        return None, "가격 행 없음"
    if p.seg[j, s] != p.seg[j, i]:
        return None, "가격 구간 바뀜"
    x, y = float(p.I[j, s]), float(p.I[j, i])
    if not (_fin(x) and _fin(y)):
        return None, "가격 값 없음"
    return y / x - 1.0, None


def decide(
    p: DA.Panel,
    ci: dict,
    i: int,
    s: int,
    held: str,
    path: str,
    cand: Optional[str],
    cand_ret: Optional[float],
) -> dict[str, Any]:
    """신호일 i 종가까지의 값과 현재 보유만으로 판단 — why = 유지 이유 또는 WANT(교체하려 함)."""
    rec: dict[str, Any] = {k: None for k in DEC_KEYS}
    rec["held"] = held
    if path == "hold":
        return {**rec, "why": "HOLD_PATH"}
    if cand is None or cand_ret is None:
        return {**rec, "why": "NO_CAND"}
    if cand == held:
        return {**rec, "why": "SAME_HELD"}
    rh, why = ret_1m(p, ci[held], i, s)
    rec["held_ret_1m"] = rh
    if rh is None:
        return {**rec, "why": "H_1M_MISSING", "detail": why}
    rec["d_1m"] = cand_ret - rh
    if not rec["d_1m"] > 0:
        return {**rec, "why": "M_NOT_ADV"}
    if path == "recent":
        r5h, wh = recent(p, ci[held], i)
        r5c, wc = recent(p, ci[cand], i)
        rec.update(held_ret_5d=r5h, cand_ret_5d=r5c)
        if r5h is None:
            return {**rec, "why": "H_5D_MISSING", "detail": wh}
        if r5c is None:
            return {**rec, "why": "C_5D_MISSING", "detail": wc}
        rec["d_5d"] = r5c - r5h
        if not rec["d_5d"] > 0:
            return {**rec, "why": "R_NOT_ADV"}
    return {**rec, "why": "WANT"}


def execute(
    p: DA.Panel, ci: dict, e1: int, held: str, held_seg: int, cand: str
) -> tuple[str, Optional[str]]:
    """다음 거래일 시가 체결 — SWITCH · BLOCKED(어느 쪽) · SELL_SEG_BREAK(판정 §3)."""
    sell, buy = bool(p.exec_ok[ci[held], e1]), bool(p.exec_ok[ci[cand], e1])
    if not (sell and buy):
        side = " · ".join(n for n, ok in (("매도", sell), ("편입", buy)) if not ok)
        return "BLOCKED", f"{side} 시가 체결 불가"
    if int(p.seg[ci[held], e1]) != held_seg:
        return "SELL_SEG_BREAK", "매도일 가격 구간 ≠ 산 날 구간"
    return "SWITCH", None


def day_status(p: DA.Panel, j: int, d: int, seg: int) -> str:
    if not p.has_row[j, d]:
        return "NO_ROW"
    if int(p.seg[j, d]) != seg:
        return "SEG_BREAK"
    if not _fin(float(p.I[j, d])):
        return "NO_VALUE"
    return "OK"


def walk(data: PO.Data, weeks: Sequence[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """경로마다 주별 판단 · 체결 · 매일 보유(값 없이 · 연결 종가는 평가 가능할 때만 붙임)."""
    p = data.panel
    ci = p.ci
    pos = {d: n for n, d in enumerate(p.axis)}
    first = pos[weeks[0]["start"]]
    if not p.exec_ok[ci[A], first]:
        raise CheckRequired(f"출발일 {p.axis[first]} {A} 시가 체결 불가")
    out: dict[str, dict[str, Any]] = {}
    for path in PATHS:
        held, seg = A, int(p.seg[ci[A], first])
        decs: list[dict[str, Any]] = []
        days: list[list[Any]] = []
        for w in weeks:
            i, s = pos[w["signal"]], pos[w["window"][0]]
            e1, e2 = pos[w["start"]], pos[w["end"]]
            dec = decide(p, ci, i, s, held, path, w["cand"], w["cand_ret_1m"])
            if dec["why"] == "WANT":
                why, detail = execute(p, ci, e1, held, seg, w["cand"])
                dec.update(why=why, detail=detail)
                if why == "SWITCH":
                    held, seg = w["cand"], int(p.seg[ci[w["cand"]], e1])
            dec["after"] = held
            decs.append(dec)
            j = ci[held]
            for d in range(e1, e2 + 1):
                st = day_status(p, j, d, seg)
                close = float(p.I[j, d]) if st == "OK" else None
                days.append([p.axis[d], held, seg, st, close])
        out[path] = {"weeks": decs, "days": days}
    return out


def _spans(idx: list[int], weeks: Sequence[dict[str, Any]]) -> list[list[Any]]:
    """연속 주 번호 → [첫 신호일, 마지막 신호일, 주 수]."""
    groups: list[list[int]] = []
    for n in idx:
        if groups and groups[-1][-1] == n - 1:
            groups[-1].append(n)
        else:
            groups.append([n])
    return [[weeks[g[0]]["signal"], weeks[g[-1]]["signal"], len(g)] for g in groups]


def counts(
    weeks: Sequence[dict[str, Any]], wk: dict[str, dict[str, Any]], cfg: Config
) -> dict[str, Any]:
    """분모(선정 시점 값 · 행 · 체결 가능 · 가격 구간만 · 계좌 값 없음)."""
    nsub = len(cfg.subs)
    days = wk[PATHS[0]]["days"]
    same = sum(
        1
        for a, b in zip(weeks, weeks[1:])
        if b["cand"] is not None and b["cand"] == a["cand"]
    )
    paths: dict[str, Any] = {}
    for path in PATHS:
        decs = wk[path]["weeks"]
        gaps = [d for d in wk[path]["days"] if d[3] != "OK"]
        paths[path] = {
            "why": dict(sorted(collections.Counter(d["why"] for d in decs).items())),
            "switches": sum(1 for d in decs if d["why"] == "SWITCH"),
            "blocked": sum(1 for d in decs if d["why"] == "BLOCKED"),
            "sell_seg_break": sum(1 for d in decs if d["why"] == "SELL_SEG_BREAK"),
            "gaps": len(gaps),
            "gap_days": [d[:4] for d in gaps[:20]],
            "distinct": len({d[1] for d in wk[path]["days"]}),
            "switches_by_sub": [
                sum(
                    1
                    for w, d in zip(weeks, decs)
                    if w["sub"] == q and d["why"] == "SWITCH"
                )
                for q in range(nsub)
            ],
            "why_by_sub": [
                dict(
                    sorted(
                        collections.Counter(
                            d["why"] for w, d in zip(weeks, decs) if w["sub"] == q
                        ).items()
                    )
                )
                for q in range(nsub)
            ],
        }
    m, r = wk["monthly"]["weeks"], wk["recent"]["weeks"]
    div = [n for n, (a, b) in enumerate(zip(m, r)) if a["after"] != b["after"]]
    sub_rows = []
    for q in range(nsub):
        ws = [w for w in weeks if w["sub"] == q]
        sub_rows.append(
            [len(ws), ws[0]["signal"], ws[-1]["signal"]] if ws else [0, None, None]
        )
    return {
        "weeks": len(weeks),
        "first": weeks[0]["signal"],
        "last": weeks[-1]["signal"],
        "eval_days": len(days),
        "eval_first": days[0][0],
        "eval_last": days[-1][0],
        "calendar_days": (
            dt.date.fromisoformat(days[-1][0]) - dt.date.fromisoformat(days[0][0])
        ).days,
        "subs": sub_rows,
        "no_cand": sum(1 for w in weeks if w["cand"] is None),
        "a_in_top": sum(1 for w in weeks if (w["a_rank"] or TOP_N + 1) <= TOP_N),
        "cand_same_prev": same,
        "cand_changes": len(weeks) - 1 - same,
        "paths": paths,
        "recent_not_adv_weeks": [
            w["signal"] for w, d in zip(weeks, r) if d["why"] == "R_NOT_ADV"
        ],
        "diverge": {"weeks": len(div), "spans": _spans(div, weeks)},
    }


def account(
    data: PO.Data,
    weeks: Sequence[dict[str, Any]],
    wp: dict[str, Any],
    c: float,
) -> dict[str, Any]:
    """한 경로 · 한 비용의 계좌 — 매일 수량 · 가치(평가 불가 날 = None) · 교체 기록."""
    p = data.panel
    ci = p.ci
    pos = {d: n for n, d in enumerate(p.axis)}
    k = k_of(c)
    q = START / float(p.O[ci[A], pos[weeks[0]["start"]]])
    qs: list[float] = []
    vals: list[Optional[float]] = []
    trades: list[dict[str, Any]] = []
    di = 0
    days = wp["days"]
    for w, dec in zip(weeks, wp["weeks"]):
        e1, e2 = pos[w["start"]], pos[w["end"]]
        if dec["why"] == "SWITCH":
            o_h = float(p.O[ci[dec["held"]], e1])
            o_c = float(p.O[ci[dec["after"]], e1])
            v = q * o_h
            buy = v * k
            q_new = buy / o_c
            trades.append(
                {
                    "signal": w["signal"],
                    "date": w["start"],
                    "sell": dec["held"],
                    "buy": dec["after"],
                    "q_sell": q,
                    "open_sell": o_h,
                    "value_open": v,
                    "sell_cost": v * c,
                    "buy_amount": buy,
                    "buy_cost": buy * c,
                    "open_buy": o_c,
                    "q_buy": q_new,
                }
            )
            q = q_new
        for _ in range(e1, e2 + 1):
            close = days[di][4]
            qs.append(q)
            vals.append(None if close is None else q * close)
            di += 1
    if di != len(days):
        raise CheckRequired("매일 보유 기록과 계좌 날짜 수가 다름")
    return {"q": qs, "value": vals, "trades": trades}


def accounts(
    data: PO.Data, weeks: Sequence[dict[str, Any]], wk: dict[str, dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    return {
        path: {name: account(data, weeks, wk[path], c) for name, c in COSTS}
        for path in PATHS
    }
