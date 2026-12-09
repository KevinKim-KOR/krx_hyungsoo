"""독립 다시 계산 — 실행 쪽 inputs · regimes · weekly · sapal · study 를 부르지 않는 다른 구현(판정 §3 · AC1 · AC2).

```text
입력     잠긴 코스피 사본(Decimal 로 1/100 정수) · 069500 = POC7-10 독립 줄(봉인 reader + 자체 SQL 원시 시가)
         · 잠긴 시세 행 · 근거 파일은 JSON 을 직접 읽음(POC7-16 · 17 읽기 함수를 부르지 않음)
판단일   월요일 날짜로 묶은 주의 마지막 거래일
급락     60일 고점 = 단조 덱 · 사례 = 상태 바뀜 목록 · 사례마다 저점 표와 첫 +10% 회복 위치를 한 번에
추세     누적 합으로 60일 합
선택     보유 구간 [매수일, 매도일) 로 닫힌 꼴 — 수량 = 100 ÷ (1 + c) ÷ O* · 가치 = numpy 배열 · 최대낙폭 = 누적 최대
판정 값  LIT = PLAN 판정 원문 사본(protocol 을 읽지 않음)
```
"""

from __future__ import annotations

import json
import math
from collections import Counter, defaultdict, deque
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Optional

import numpy as np

from app.drawdown_reentry import verify_calc as V10
from app.range_paper.availability import session

# PLAN V1 · 판정(2026-12-09) 값을 검산 쪽에 따로 옮긴 사본 — 잠금 설정의 판정 값과 다르면 어긋남
LIT = {
    "win": 10,
    "box": [2, 1],
    "peak_days": 60,
    "drop": [9, 10],
    "early": [105, 100],
    "confirm": [11, 10],
    "horizon": 60,
    "priority": "rebound_first",
    "trend_days": 60,
    "hold": 10,
    "wait": 5,
    "cost": 0.002,
    "principal": 100.0,
    "tie": 1e-12,
    "weeks": ["2021-01-08", "2026-08-21"],
    "sapal_weeks": ["2021-01-08", "2026-12-04"],
    "sapal_obs": "2026-12-07T07:24:49Z",
    "kospi_board": "2026-12-05T05:43:53Z",
    "grid": {"step_pct": 2.0, "levels": 10, "budget": 10_000_000},
}
C = LIT["cost"]
OFF_DAYS = {
    (5, 1),
    (12, 31),
}  # 공통 거래일 계약(평일 fallback)의 평일 휴장 — 축 끝 뒤 평가 창 끝 날짜 이름만
WEEKS = tuple(LIT["weeks"])  # 판단일 범위(시험은 합성 축에 맞춰 이 이름만 바꿈)
SAPAL_WEEKS = tuple(LIT["sapal_weeks"])


def cent(v: Any) -> int:
    q = Decimal(repr(v)) * 100
    if q != q.to_integral_value():
        raise ValueError(f"검산: 코스피 종가 소수 셋째 자리 이하({v})")
    return int(q)


def _t(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


# ── 상황 ────────────────────────────────────────────────────────────────────


def week_ends(d: list[str], first: str, last: str) -> list[int]:
    by: dict[date, int] = {}
    for i, x in enumerate(d):
        dd = date.fromisoformat(x)
        by[dd - timedelta(days=dd.weekday())] = i
    return [i for _, i in sorted(by.items()) if first <= d[i] <= last]


def starts(k: list[int]) -> list[int]:
    dq: deque = deque()
    on: list[Optional[bool]] = []
    for t, v in enumerate(k):
        while dq and k[dq[-1]] <= v:
            dq.pop()
        dq.append(t)
        if dq[0] <= t - 60:
            dq.popleft()
        on.append(None if t < 59 else 10 * v <= 9 * k[dq[0]])
    out, free = [], 0
    for t in range(len(k)):
        if on[t] is True and (t == 0 or on[t - 1] is not True) and t >= free:
            out.append(t)
            free = t + 61
    return out


def case_table(
    k: list[int], ss: list[int]
) -> dict[int, tuple[int, dict[int, int], Optional[int]]]:
    out = {}
    for s in ss:
        e = min(s + 60, len(k) - 1)
        lows, low, fc = {}, k[s], None
        for t in range(s, e + 1):
            low = min(low, k[t])
            lows[t] = low
            if fc is None and t > s and 10 * k[t] >= 11 * low:
                fc = t
        out[s] = (s + 60, lows, fc)
    return out


def regime(k: list[int], j: int, tab: dict) -> dict[str, Any]:
    if j < 19:
        return {
            "regime": "defer",
            "why": "short20",
            "up": None,
            "box": None,
            "rebound": None,
            "case": None,
        }
    p, r = k[j - 19 : j - 9], k[j - 9 : j + 1]  # noqa: E203
    h1, l1, h2, l2 = max(p), min(p), max(r), min(r)
    hi, lo = max(h1, h2), min(l1, l2)
    ov = min(h1, h2) - max(l1, l2)
    ov = ov if ov > 0 else 0
    up = h1 < h2 and l1 < l2
    box = None if hi == lo else (ov * 2 >= hi - lo and not (h1 > h2 and l1 > l2))
    shape = {
        "h1": h1 / 100,
        "l1": l1 / 100,
        "h2": h2 / 100,
        "l2": l2 / 100,
        "overlap": ov / 100,
        "total": (hi - lo) / 100,
    }
    if j < 59:
        return {
            "regime": "defer",
            "why": "short60",
            "up": up,
            "box": box,
            "rebound": None,
            "case": None,
        }
    case, reb = None, False
    for s, (e, lows, fc) in tab.items():
        if s < j <= e:
            case = s
            reb = (fc is None or fc > j) and 100 * k[j] >= 105 * lows[j]
    if reb:
        name, why = "rebound", None
    elif box is None:
        name, why = "defer", "flat"
    elif up and box:
        name, why = "defer", "overlap"
    elif up or box:
        name, why = ("up" if up else "box"), None
    else:
        name, why = "defer", "none"
    return {
        "regime": name,
        "why": why,
        "up": up,
        "box": box,
        "rebound": reb,
        "case": case,
        "shape": shape,
    }


def trend_fn(k: list[int]):
    ps = [0]
    for v in k:
        ps.append(ps[-1] + v)

    def f(t: int) -> Optional[bool]:
        return None if t < 59 else 60 * k[t] > ps[t + 1] - ps[t - 59]

    return f


# ── 세 선택 ──────────────────────────────────────────────────────────────────


def hold(
    L: dict[str, Any], j: int, buy: Optional[int], sell: Optional[int]
) -> dict[str, Any]:
    """보유 구간 [buy, sell) — sell = None 이면 10일째 순청산."""
    I = np.array([L["I"][j + d] for d in range(1, 11)])  # noqa: E741
    if buy is None:
        vals = np.full(11, 100.0)
        return {
            "ret": 0.0,
            "mdd": 0.0,
            "trades": 0,
            "fills": [],
            "end_sell": False,
            "values": vals.tolist(),
        }
    u = 100.0 / (1 + C) / L["O"][j + buy]
    v = np.empty(11)
    v[0] = 100.0
    for d in range(1, 11):
        if d < buy:
            v[d] = 100.0
        elif sell is not None and d >= sell:
            v[d] = u * L["O"][j + sell] * (1 - C)
        else:
            v[d] = u * I[d - 1]
    if sell is None:
        v[10] = u * I[9] * (1 - C)
    peak = np.maximum.accumulate(v)
    fills = [["매수", buy, L["d"][j + buy]]] + (
        [["매도", sell, L["d"][j + sell]]] if sell else []
    )
    return {
        "ret": float(v[10] / 100.0 - 1.0),
        "mdd": float(min(0.0, (v / peak - 1.0).min())),
        "trades": 2,
        "fills": fills,
        "end_sell": sell is None,
        "values": v.tolist(),
    }


def _miss(L: dict[str, Any], j: int, tr) -> Optional[str]:
    n = len(L["d"])
    if j + 10 >= n:
        return "10일째 자료 없음(축 끝)"
    good = lambda x: isinstance(x, float) and math.isfinite(x) and x > 0  # noqa: E731
    for d in (1, 6):
        if not (good(L["O"][j + d]) and L["ok"][j + d]):
            return f"{d}일째 시가 · 체결 가능 근거 없음"
    for d in range(1, 11):
        if not (L["row"][j + d] and good(L["I"][j + d])):
            return f"{d}일째 종가 없음"
    seg = set(L["seg"][j : j + 11])  # noqa: E203
    if len(seg) != 1 or min(seg) < 0:
        return "연결 구간이 바뀜"
    if tr(j) is None or tr(j + 5) is None:
        return "추세 신호 자료 부족"
    return None


def weekly(L: dict[str, Any]) -> dict[str, Any]:
    k = L["k"]
    ss = starts(k)
    tab = case_table(k, ss)
    tr = trend_fn(k)
    js = week_ends(L["d"], *WEEKS)
    rows, excluded, cls = [], [], {}
    for j in js:
        c = regime(k, j, tab)
        cls[j] = c
        why = _miss(L, j, tr)
        if why:
            excluded.append({"j": L["d"][j], "regime": c["regime"], "why": why})
            continue
        a, b = tr(j), tr(j + 5)
        pat = ("H" if a else "C") + ("H" if b else "C")
        now, wait = hold(L, j, 1, None), hold(L, j, 6, None)
        tre = {
            "HH": now,
            "CH": wait,
            "HC": hold(L, j, 1, 6),
            "CC": hold(L, j, None, None),
        }[pat]
        rows.append(
            {
                "j": L["d"][j],
                "regime": c["regime"],
                "why": c["why"],
                "met": {"up": c["up"], "box": c["box"], "rebound": c["rebound"]},
                "case": L["d"][c["case"]] if c["regime"] == "rebound" else None,
                "shape": c["shape"],
                "pattern": pat,
                "px": {
                    "open1": L["O"][j + 1],
                    "open6": L["O"][j + 6],
                    "close": [L["I"][j + d] for d in range(1, 11)],
                    "days": [L["d"][j + d] for d in range(1, 11)],
                },
                "now": now,
                "wait": wait,
                "trend": dict(tre),
                "diff": now["ret"] - wait["ret"],
            }
        )
    return {
        "rows": rows,
        "excluded": excluded,
        "js": js,
        "ss": ss,
        "cls": cls,
        "tab": tab,
        "tr": tr,
    }


def _m(xs: list[float]) -> Optional[float]:
    return math.fsum(xs) / len(xs) if xs else None


def summary(rows: list[dict[str, Any]], cases: Optional[int]) -> dict[str, Any]:
    n = len(rows)
    tie = LIT["tie"]
    out: dict[str, Any] = {"weeks": n, "cases": cases}
    out["ahead"] = len([r for r in rows if r["diff"] > tie])
    out["behind"] = len([r for r in rows if r["diff"] < -tie])
    out["tie"] = n - out["ahead"] - out["behind"]
    out["diff_mean"] = _m([r["diff"] for r in rows])
    ch = ("now", "wait", "trend")
    out["ret_mean"] = {c: _m([r[c]["ret"] for r in rows]) for c in ch}
    out["mdd_mean"] = {c: _m([r[c]["mdd"] for r in rows]) for c in ch}
    out["trades_mean"] = {c: _m([float(r[c]["trades"]) for r in rows]) for c in ch}
    out["mdd_diff"] = (
        None if not n else out["mdd_mean"]["now"] - out["mdd_mean"]["wait"]
    )
    w = min(rows, key=lambda r: (r["diff"], r["j"])) if rows else None
    out["worst"] = (
        None
        if w is None
        else {
            "j": w["j"],
            "now": w["now"]["ret"],
            "wait": w["wait"]["ret"],
            "diff": w["diff"],
        }
    )
    out["deepest"] = {}
    why: dict[str, int] = defaultdict(int)
    for r in rows:
        if r["why"] is not None:
            why[r["why"]] += 1
    out["why"] = {x: why[x] for x in sorted(why)}
    for c in ch:
        r = min(rows, key=lambda x, c=c: (x[c]["mdd"], x["j"])) if rows else None
        out["deepest"][c] = (
            None if r is None else {"j": r["j"], "mdd": r[c]["mdd"], "ret": r[c]["ret"]}
        )
    for name, other, same in (
        ("trend_vs_now", "now", "HH"),
        ("trend_vs_wait", "wait", "CH"),
    ):
        sel = [r for r in rows if r["pattern"] != same]
        out[name] = {
            "weeks": len(sel),
            "diff_mean": _m([r["trend"]["ret"] - r[other]["ret"] for r in sel]),
        }
    return out


def summaries(rows: list[dict[str, Any]]) -> dict[str, Any]:
    out = {}
    for g in ("rebound", "up", "box", "defer", "all"):
        sel = [r for r in rows if g == "all" or r["regime"] == g]
        out[g] = summary(sel, len({r["case"] for r in sel}) if g == "rebound" else None)
    return out


# ── 분모 ─────────────────────────────────────────────────────────────────────


def masked(k: list[int], js: list[int], cls: dict[int, dict], tr) -> dict[str, int]:
    out = {"regime": 0, "case": 0, "trend1": 0, "trend2": 0}
    for j in js:
        cut = k[: j + 1]
        c = regime(cut, j, case_table(cut, starts(cut)))
        out["regime"] += (c["regime"], c["why"]) != (cls[j]["regime"], cls[j]["why"])
        out["case"] += c["case"] != cls[j]["case"]
        out["trend1"] += trend_fn(cut)(j) != tr(j)
        if j + 5 < len(k):
            out["trend2"] += trend_fn(k[: j + 6])(j + 5) != tr(j + 5)
    return out


def counts(
    L: dict[str, Any], w: dict[str, Any], market: dict[str, Any], fun: dict[str, Any]
) -> dict[str, Any]:
    d, k, js, cls, tr = L["d"], L["k"], w["js"], w["cls"], w["tr"]
    reg, why, years, excl, ev, trend, ov = (
        Counter(),
        Counter(),
        defaultdict(Counter),
        Counter(),
        Counter(),
        defaultdict(Counter),
        Counter(),
    )
    st = set()
    for j in js:
        c = cls[j]
        reg[c["regime"]] += 1
        why.update([c["why"]] if c["why"] else [])
        years[d[j][:4]][c["regime"]] += 1
        if c["regime"] == "rebound":
            st.add(d[c["case"]])
            ov["+".join(x for x in ("up", "box") if c[x]) or "alone"] += 1
        m = _miss(L, j, tr)
        if m:
            excl[f"{c['regime']}|{m}"] += 1
            continue
        ev[c["regime"]] += 1
        trend[c["regime"]][("H" if tr(j) else "C") + ("H" if tr(j + 5) else "C")] += 1
    db = {r[0]: cent(r[1]) for r in market["kospi"]}
    both = [(x, v) for x, v in zip(d, k) if x in db]
    diff = [x for x, v in both if db[x] != v]
    srt = lambda c: dict(sorted(c.items()))  # noqa: E731
    return {
        "data": {
            **L["check"],
            "market": {
                "kospi": fun["kospi"],
                "etf": fun["etf"],
                "kospi_dropped": market["kospi_dropped"],
                "etf_dropped": market["etf_dropped"],
                "copy_vs_db": {
                    "common": len(both),
                    "cents_diff": len(diff),
                    "diff_first": diff[:5],
                },
            },
        },
        "weeks": {"n": len(js), "first": d[js[0]], "last": d[js[-1]]},
        "case_starts": len(w["ss"]),
        "regimes": srt(reg),
        "why": srt(why),
        "rebound": {"cases": len(st), "starts": sorted(st), "overlap": srt(ov)},
        "years": {y: srt(v) for y, v in sorted(years.items())},
        "excluded": srt(excl),
        "evaluable": srt(ev),
        "trend": {r: srt(v) for r, v in sorted(trend.items())},
        "masked": masked(k, js, cls, tr),
    }


# ── 사팔 깔때기(수 · 단계만) ─────────────────────────────────────────────────


def _md(x: str) -> str:
    d = date.fromisoformat(x)
    return f"{d.month}/{d.day}"


def _plus(x: str, n: int) -> str:
    d = date.fromisoformat(x)
    while n > 0:
        d += timedelta(days=1)
        n -= d.weekday() < 5 and (d.month, d.day) not in OFF_DAYS
    return d.isoformat()


def _window_short(days: list[str], ok, d10: str) -> str:
    """축 끝에서 평가 창이 10일이 안 될 때의 사유 글."""
    if not days:
        return f"가격 행이 없고 {d10}까지의 평가 창 미완료"
    have = _md(days[0]) if len(days) == 1 else f"{_md(days[0])} ~ {_md(days[-1])}"
    no = [x for x in days if not ok(x)]
    if not no:
        return f"{have} 가격 행 · 근거는 있으나 {d10}까지의 평가 창 미완료"
    if len(no) == len(days):
        return f"{have} 가격 행은 있으나 원가격 · 분배락 확인 근거가 없고, {d10}까지의 평가 창도 미완료"
    return f"{have} 가격 행 중 {_md(no[0])}부터 원가격 · 분배락 확인 근거가 없고, {d10}까지의 평가 창도 미완료"


def funnel(market: dict[str, Any], ev_files: dict[str, bytes]) -> dict[str, Any]:
    obs = _t(LIT["sapal_obs"])
    spans, exd, raw = [], set(), defaultdict(list)
    n_rec = n_bat = 0
    for rel, by in sorted(ev_files.items()):
        doc = json.loads(by)
        if rel.endswith("poc7_16/price_basis.json"):
            for b in doc["batches"]:
                if _t(b["fetched_at"]) <= obs:
                    n_bat += 1
                    spans.append((b["ex_checked_from"], b["ex_checked_through"]))
                    exd |= set(b["ex_dates"])
        elif _t(doc["recorded_at"]) <= obs:
            n_rec += 1
            for r in doc["rows"]:
                raw[(r[0], doc["source"])].append(tuple(float(x) for x in r[1:]))
            if doc["ex_check"]:
                spans.append((doc["ex_check"]["from"], doc["ex_check"]["through"]))
                exd |= set(doc["ex_check"]["ex_dates"])
    rows = {r[0]: r for r in market["etf"]}

    def closed(x: str) -> bool:
        r = rows.get(x)
        s = session(x)
        return r is not None and s is not None and s[1] <= _t(r[5]) <= obs

    def isnum(v: Any) -> bool:
        return isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0

    def lack(x: str) -> list[str]:
        """확정 행에서 원가격 비교에 모자란 것(없으면 빈 목록)."""
        _, o, h, lo, c, _, src = rows[x]
        four = all(isnum(v) for v in (o, h, lo, c)) and (
            lo <= min(o, c) and h >= max(o, c) and lo <= h
        )
        hit = four and any(
            all(abs(float(a) - b) <= 1e-9 for a, b in zip((o, h, lo, c), kn))
            for kn in raw.get((x, src), [])
        )
        out = [] if four else ["시가 · 고가 · 저가(종가만 있거나 네 값이 맞지 않음)"]
        out += [] if hit else ["원가격 근거"]
        out += [] if any(a <= x <= b for a, b in spans) else ["분배락 확인"]
        return out

    def ok(x: str) -> bool:
        return closed(x) and not lack(x)

    kd = [r[0] for r in market["kospi"]]
    k = [cent(r[1]) for r in market["kospi"]]
    tab = case_table(k, starts(k))
    js = week_ends(kd, *SAPAL_WEEKS)
    ax = sorted(set(kd) | set(rows))
    pos = {x: i for i, x in enumerate(ax)}
    raw_days = sorted({x for (x, _) in raw})
    regs, box, full, recent = Counter(), [], [], []
    for j in js:
        J = kd[j]
        c = regime(k, j, tab)
        regs[c["regime"]] += 1
        days = ax[pos[J] + 1 : pos[J] + 11]  # noqa: E203
        run = 0
        for x in days:
            if not ok(x):
                break
            run += 1
        unclosed = [i for i, x in enumerate(days, 1) if not closed(x)]
        ex = sorted(x for x in exd if J < x <= (days[-1] if days else J))
        if len(days) < 10:
            stage, stop = 1, "평가 창 미완료"
            why = _window_short(days, ok, _md(_plus(ax[-1], 10 - len(days))))
        elif unclosed:
            i = unclosed[0]
            stage, stop, why = (
                1,
                "확정 행 없음",
                f"{i}일째({_md(days[i - 1])}) 확정 행 없음",
            )
        elif not closed(J):
            stage, stop, why = (
                2,
                "판단일 확정 행 없음",
                f"판단일({_md(J)}) 확정 행 없음",
            )
        elif lack(J):
            stage, stop = 2, "판단일 원가격 근거 · 분배락 확인 없음"
            why = f"판단일({_md(J)}) {' · '.join(lack(J))} 없음"
        elif run < 10:
            stage, stop = 2, "평가 창 원가격 근거 · 분배락 확인 없음"
            why = f"{run + 1}일째({_md(days[run])})부터 {' · '.join(lack(days[run]))} 없음"
        elif ex:
            stage, stop, why = 2, "판단일 뒤 분배락", f"판단일 뒤 분배락 {_md(ex[0])}"
        else:
            stage, stop, why = 3, None, None
        sh = c.get("shape")
        ov = (None, None) if sh is None else (sh["overlap"], sh["total"])
        row = [J, c["regime"], stage, run, stop, why, *ov]
        if c["regime"] == "box":
            box.append(row)
        if stage == 3:
            full.append([J, c["regime"]])
        if raw_days and J >= raw_days[0]:
            recent.append(row)
    return {
        "range": [kd[js[0]], kd[js[-1]]],
        "weeks": len(js),
        "regimes": dict(sorted(regs.items())),
        "box": len(box),
        "window": len([b for b in box if b[2] >= 2]),
        "raw": len([b for b in box if b[2] >= 3]),
        "stops": dict(sorted(Counter(b[4] for b in box if b[4]).items())),
        "box_weeks": box,
        "full_raw": full,
        "recent": recent,
        "evidence": {
            "records": n_rec,
            "batches": n_bat,
            "raw_days": raw_days,
            "spans": sorted(set(spans)),
            "ex_dates": sorted(exd),
        },
        "kospi": {"first": kd[0], "last": kd[-1], "rows": len(kd)},
        "etf": {
            "first": market["etf"][0][0],
            "last": market["etf"][-1][0],
            "rows": len(market["etf"]),
        },
    }


def calc(
    kospi_raw: bytes, market_raw: bytes, ev_files: dict[str, bytes], cfg_dd: Any
) -> dict[str, Any]:
    """잠긴 사본 바이트 → 주별 행 · 요약 · 분모 · 사팔 깔때기(독립)."""
    doc = json.loads(kospi_raw)
    L = V10.line(doc, V10.bench(cfg_dd), cfg_dd)
    market = json.loads(market_raw)
    w = weekly(L)
    fun = funnel(market, ev_files)
    return {
        "rows": w["rows"],
        "excluded": w["excluded"],
        "summary": summaries(w["rows"]),
        "counts": counts(L, w, market, fun),
        "funnel": fun,
        "n_weeks": len(w["js"]),
    }
