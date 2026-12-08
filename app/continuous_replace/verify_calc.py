"""독립 재계산 — 실행 쪽 study · summary · population · Panel 을 쓰지 않고 봉인 판을 다른 읽기 경로로 처음부터.

```text
읽기     candidate_compare.recompute_weeks.Src(reader 계열 + 원시 OHLCV · 봉인 확인 전후)
후보     replace_confirm.verify.Calc.pop · r5(POC7-15 검산 쪽 · 날짜 문자열과 종목코드만)
다시 셈  ISO 주 신호 · 1개월 창 · 공통 후보 · 세 경로 판단 · 체결(합성 시가 · 매도일 가격 구간) · 매일 보유
         · 비용별 수량 · 가치 · 교체 기록 · 분모 · 지표 · 하위 구간 · 비용 대조 · 판정 · 사례 · 표시 문구
고정값   이 파일의 상수(실행 쪽 protocol 과 따로 · 판정서 §2 · PLAN §2 ~ §7)
부트스트랩 = entry_timing.study.bootstrap(잠금 설정이 방법을 이 함수로 고정) · 넣는 주별 값은 여기서 다시 셈
```
"""

from __future__ import annotations

import datetime as dt
import math
from typing import Any, Optional

from app.candidate_compare.recompute_weeks import Src
from app.continuous_replace import protocol as P
from app.entry_timing.study import bootstrap
from app.replace_confirm.verify import Calc

A_CODE, TOP, RECENT, LOOKBACK, START = "069500", 30, 5, 30, 100.0
COSTS = (("c0", 0.0), ("c20", 0.002), ("c40", 0.004))
PATHS = ("hold", "monthly", "recent")
SUBN = ("2021–22", "2023–24", "2025–26/08")
GAIN, ALLOW, NCHG, NSUB, TOL, TIE = 0.026, 0.10, 26, 2, 1e-9, 1e-12
LABEL = {
    "r1": "R1 · 20bp 연복리 차이 ≥ +2.60%p",
    "r2": "R2 · 20bp 주별 로그 차이 평균 95% 하한 > 0",
    "r3": "R3 · 20bp 최대낙폭 ≤ 계속 보유 + 10.00%p",
    "r4": "R4 · 하위 세 구간 중 둘 이상 20bp 연복리 차이 > 0",
    "r5": "R5 · 40bp 연복리 차이 > 0",
}
NAMES = {
    "UNDECIDABLE": "판정 불가",
    "NOT_OBSERVED": "추가 효용 미관측",
    "CANDIDATE": "연구 후보",
    "RETRO": "회고 설명",
}
DKEYS = (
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


def _wk(d: str) -> tuple[int, int]:
    y, w, _ = dt.date.fromisoformat(d).isocalendar()
    return (y, w)


def _days(a: str, b: str) -> int:
    return (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days


def _years(a: str, b: str) -> float:
    return _days(a, b) / 365.25


def _cagr(mult: float, years: float) -> float:
    return mult ** (1.0 / years) - 1.0


def _mdd(v: list[float], labels: list[str]) -> dict[str, Any]:
    peak, dd = v[0], []
    for x in v:
        peak = max(peak, x)
        dd.append(1.0 - x / peak)
    worst = max(dd)
    tr = next(i for i, d in enumerate(dd) if d >= worst - TIE)
    top = max(v[: tr + 1])
    pk = next(i for i in range(tr + 1) if v[i] >= top - TIE)
    rec = next((i for i in range(tr + 1, len(v)) if v[i] >= top - TIE), None)
    return {
        "mdd": worst,
        "peak": labels[pk],
        "trough": labels[tr],
        "recovery": None if rec is None else labels[rec],
        "peak_value": v[pk],
        "trough_value": v[tr],
    }


class Re:
    """다시 셈 — 날짜 문자열과 종목코드만으로."""

    def __init__(self, src: Src, cfg: P.Config) -> None:
        self.src, self.cfg = src, cfg
        self.calc = Calc(src, None)  # pop · r5 만 쓴다(구간 설정 불필요)
        self.ax = src.axis

    def weeks(self) -> list[dict[str, Any]]:
        ax, lo, hi = self.ax, self.cfg.span[0], self.cfg.span[1]
        sig = [i for i in range(len(ax) - 1) if _wk(ax[i]) != _wk(ax[i + 1])]
        out = []
        for n, i in enumerate(sig):
            d = ax[i]
            if not lo <= d <= hi:
                continue
            target = (
                dt.date.fromisoformat(d) - dt.timedelta(days=LOOKBACK)
            ).isoformat()
            if target < ax[0] or i < RECENT or n + 1 >= len(sig):
                raise P.CheckRequired(f"검산: {d} 창 · 5거래일 · 다음 주 없음")
            s = next(x for x in ax[: i + 1] if x >= target)
            pop = self.calc.pop(d, s)
            rank = {c: r for r, (c, _) in enumerate(pop, 1)}
            sub = next(
                (q for q, (a, b) in enumerate(self.cfg.subs) if a <= d <= b), None
            )
            out.append(
                {
                    "signal": d,
                    "sub": sub,
                    "window": [s, d],
                    "recent_from": ax[i - RECENT],
                    "start": ax[i + 1],
                    "end": ax[sig[n + 1]],
                    "n_pop": len(pop),
                    "cand": pop[0][0] if pop else None,
                    "cand_ret_1m": pop[0][1] if pop else None,
                    "a_rank": rank.get(A_CODE),
                }
            )
        return out

    def _decide(self, w: dict, held: str, path: str) -> dict[str, Any]:
        r: dict[str, Any] = {k: None for k in DKEYS}
        r["held"] = held
        c = w["cand"]
        if path == "hold":
            r["why"] = "HOLD_PATH"
        elif c is None:
            r["why"] = "NO_CAND"
        elif c == held:
            r["why"] = "SAME_HELD"
        else:
            rh, why = self.calc.r5(held, w["window"][0], w["signal"])
            r["held_ret_1m"] = rh
            if rh is None:
                r.update(why="H_1M_MISSING", detail=why)
                return r
            r["d_1m"] = w["cand_ret_1m"] - rh
            if not r["d_1m"] > 0:
                r["why"] = "M_NOT_ADV"
                return r
            if path == "recent":
                a, wa = self.calc.r5(held, w["recent_from"], w["signal"])
                b, wb = self.calc.r5(c, w["recent_from"], w["signal"])
                r.update(held_ret_5d=a, cand_ret_5d=b)
                if a is None:
                    r.update(why="H_5D_MISSING", detail=wa)
                    return r
                if b is None:
                    r.update(why="C_5D_MISSING", detail=wb)
                    return r
                r["d_5d"] = b - a
                if not r["d_5d"] > 0:
                    r["why"] = "R_NOT_ADV"
                    return r
            r["why"] = "WANT"
        return r

    def walk(self, weeks: list[dict]) -> dict[str, dict]:
        src, ax = self.src, self.ax
        pos = {d: n for n, d in enumerate(ax)}
        out = {}
        for path in PATHS:
            held, seg = A_CODE, src.seg(A_CODE, weeks[0]["start"])
            decs, days = [], []
            for w in weeks:
                r = self._decide(w, held, path)
                e1 = w["start"]
                if r["why"] == "WANT":
                    ok_s = src.open_star(held, e1) is not None
                    ok_b = src.open_star(w["cand"], e1) is not None
                    if not (ok_s and ok_b):
                        side = [
                            n for n, ok in (("매도", ok_s), ("편입", ok_b)) if not ok
                        ]
                        r.update(
                            why="BLOCKED", detail=" · ".join(side) + " 시가 체결 불가"
                        )
                    elif src.seg(held, e1) != seg:
                        r.update(
                            why="SELL_SEG_BREAK", detail="매도일 가격 구간 ≠ 산 날 구간"
                        )
                    else:
                        r["why"] = "SWITCH"
                        held, seg = w["cand"], src.seg(w["cand"], e1)
                r["after"] = held
                decs.append(r)
                for d in ax[pos[e1] : pos[w["end"]] + 1]:  # noqa: E203
                    if not src.has(held, d):
                        st, cl = "NO_ROW", None
                    elif src.seg(held, d) != seg:
                        st, cl = "SEG_BREAK", None
                    else:
                        ch = src.chain(held, d)
                        st, cl = ("OK", ch[0]) if ch is not None else ("NO_VALUE", None)
                    days.append([d, held, seg, st, cl])
            out[path] = {"weeks": decs, "days": days}
        return out

    def account(self, weeks: list[dict], wp: dict, c: float) -> dict[str, Any]:
        src = self.src
        k = (1.0 - c) / (1.0 + c)
        q = START / src.open_star(A_CODE, weeks[0]["start"])
        qs, vals, trades = [], [], []
        it = iter(wp["days"])
        for w, r in zip(weeks, wp["weeks"]):
            if r["why"] == "SWITCH":
                oh = src.open_star(r["held"], w["start"])
                oc = src.open_star(r["after"], w["start"])
                v = q * oh
                buy = v * k
                qn = buy / oc
                trades.append(
                    {
                        "signal": w["signal"],
                        "date": w["start"],
                        "sell": r["held"],
                        "buy": r["after"],
                        "q_sell": q,
                        "open_sell": oh,
                        "value_open": v,
                        "sell_cost": v * c,
                        "buy_amount": buy,
                        "buy_cost": buy * c,
                        "open_buy": oc,
                        "q_buy": qn,
                    }
                )
                q = qn
            n = self.ax.index(w["end"]) - self.ax.index(w["start"]) + 1
            for _ in range(n):
                day = next(it)
                qs.append(q)
                vals.append(None if day[4] is None else q * day[4])
        return {"q": qs, "value": vals, "trades": trades}


def counts(weeks: list[dict], wk: dict, cfg: P.Config) -> dict[str, Any]:
    days = wk["hold"]["days"]
    same = 0
    for a, b in zip(weeks, weeks[1:]):
        same += int(b["cand"] is not None and b["cand"] == a["cand"])
    paths = {}
    for path in PATHS:
        decs = wk[path]["weeks"]
        why: dict[str, int] = {}
        for r in decs:
            why[r["why"]] = why.get(r["why"], 0) + 1
        bad = [d for d in wk[path]["days"] if d[3] != "OK"]
        paths[path] = {
            "why": why,
            "switches": why.get("SWITCH", 0),
            "blocked": why.get("BLOCKED", 0),
            "sell_seg_break": why.get("SELL_SEG_BREAK", 0),
            "gaps": len(bad),
            "gap_days": [d[:4] for d in bad[:20]],
            "distinct": len({d[1] for d in wk[path]["days"]}),
            "switches_by_sub": [
                sum(
                    1
                    for w, r in zip(weeks, decs)
                    if w["sub"] == q and r["why"] == "SWITCH"
                )
                for q in range(len(cfg.subs))
            ],
            "why_by_sub": [],
        }
        for q in range(len(cfg.subs)):
            per: dict[str, int] = {}
            for w, r in zip(weeks, decs):
                if w["sub"] == q:
                    per[r["why"]] = per.get(r["why"], 0) + 1
            paths[path]["why_by_sub"].append(per)
    div = [
        n
        for n, (a, b) in enumerate(zip(wk["monthly"]["weeks"], wk["recent"]["weeks"]))
        if a["after"] != b["after"]
    ]
    spans: list[list[Any]] = []
    for n in div:
        if spans and spans[-1][3] == n - 1:
            spans[-1][1], spans[-1][2], spans[-1][3] = (
                weeks[n]["signal"],
                spans[-1][2] + 1,
                n,
            )
        else:
            spans.append([weeks[n]["signal"], weeks[n]["signal"], 1, n])
    subs = []
    for q in range(len(cfg.subs)):
        ws = [w for w in weeks if w["sub"] == q]
        subs.append(
            [len(ws), ws[0]["signal"], ws[-1]["signal"]] if ws else [0, None, None]
        )
    return {
        "weeks": len(weeks),
        "first": weeks[0]["signal"],
        "last": weeks[-1]["signal"],
        "eval_days": len(days),
        "eval_first": days[0][0],
        "eval_last": days[-1][0],
        "calendar_days": _days(days[0][0], days[-1][0]),
        "subs": subs,
        "no_cand": sum(1 for w in weeks if w["cand"] is None),
        "a_in_top": sum(
            1 for w in weeks if w["a_rank"] is not None and w["a_rank"] <= TOP
        ),
        "cand_same_prev": same,
        "cand_changes": len(weeks) - 1 - same,
        "paths": paths,
        "recent_not_adv_weeks": [
            w["signal"]
            for w, r in zip(weeks, wk["recent"]["weeks"])
            if r["why"] == "R_NOT_ADV"
        ],
        "diverge": {"weeks": len(div), "spans": [s[:3] for s in spans]},
    }


def _stats(ac: dict, days: list, nw: int, years: float) -> dict[str, Any]:
    v, tr = ac["value"], ac["trades"]
    sc = sum(t["sell_cost"] for t in tr)
    bc = sum(t["buy_cost"] for t in tr)
    out = {
        "end": v[-1],
        "cum": v[-1] / START - 1.0,
        "cagr": _cagr(v[-1] / START, years),
    }
    out.update(_mdd([START] + v, [f"{days[0][0]} 시가 전"] + [d[0] for d in days]))
    out.update(
        switches=len(tr),
        switches_per_year=len(tr) / years,
        switch_week_share=len(tr) / nw,
        sell_cost=sc,
        buy_cost=bc,
        cost=sc + bc,
    )
    return out


def _subs(weeks: list, days: list, ends: list, acs: dict, nsub: int) -> list[dict]:
    out = []
    for q in range(nsub):
        idx = [n for n, w in enumerate(weeks) if w["sub"] == q]
        if not idx:
            out.append({"name": SUBN[q], "weeks": 0})
            continue
        a, b = idx[0], idx[-1]
        lo, hi = (0 if a == 0 else ends[a - 1] + 1), ends[b]
        d0 = days[0][0] if a == 0 else days[ends[a - 1]][0]
        lab = f"{days[0][0]} 시가 전" if a == 0 else d0
        yrs = _years(d0, days[hi][0])
        row: dict[str, Any] = {
            "name": SUBN[q],
            "weeks": len(idx),
            "signals": [weeks[a]["signal"], weeks[b]["signal"]],
            "start": lab,
            "end": days[hi][0],
            "years": yrs,
            "paths": {},
        }
        for p in PATHS:
            v = acs[p]["value"]
            v0 = START if a == 0 else v[ends[a - 1]]
            x = {"start_value": v0, "end_value": v[hi], "cagr": _cagr(v[hi] / v0, yrs)}
            part = v[lo : hi + 1]  # noqa: E203
            labs = [lab] + [d[0] for d in days[lo : hi + 1]]  # noqa: E203
            x.update(_mdd([v0] + part, labs))
            row["paths"][p] = x
        row["recent_hold"] = (
            row["paths"]["recent"]["cagr"] - row["paths"]["hold"]["cagr"]
        )
        row["monthly_hold"] = (
            row["paths"]["monthly"]["cagr"] - row["paths"]["hold"]["cagr"]
        )
        out.append(row)
    return out


def _kchk(ac: dict, z: dict, days: list, c: float, yrs: float) -> dict[str, Any]:
    k = (1.0 - c) / (1.0 + c)
    dates = [t["date"] for t in ac["trades"]]
    worst = 0.0
    for t, d in enumerate(days):
        n = sum(1 for x in dates if x <= d[0])
        worst = max(worst, abs(ac["value"][t] / z["value"][t] / k**n - 1.0))
    return {
        "switches": len(dates),
        "factor": ac["value"][-1] / z["value"][-1],
        "k_pow": k ** len(dates),
        "breakeven": (1.0 / k ** len(dates)) ** (1.0 / yrs),
        "max_rel": worst,
        "ok": worst <= TOL,
    }


def _ci(xs: list) -> dict[str, Any]:
    b = bootstrap(xs)
    return {k: b[k] for k in ("mean", "lo", "hi", "n_slots", "n_valid", "draws_used")}


def summary(weeks: list, wk: dict, acs: dict, cfg: P.Config) -> dict[str, Any]:
    days = wk["hold"]["days"]
    at = {d[0]: n for n, d in enumerate(days)}
    ends = [at[w["end"]] for w in weeks]
    yrs = _years(days[0][0], days[-1][0])
    wret: dict[str, dict] = {}
    for p in PATHS:
        wret[p] = {}
        for name, _ in COSTS:
            v, prev, xs = acs[p][name]["value"], START, []
            for e in ends:
                xs.append(v[e] / prev - 1.0)
                prev = v[e]
            wret[p][name] = xs
    out: dict[str, Any] = {
        "years": yrs,
        "start": f"{days[0][0]} 시가 전",
        "end": days[-1][0],
    }
    c0 = {p: _cagr(acs[p]["c0"]["value"][-1] / START, yrs) for p in PATHS}
    pairs = (("recent_hold", "recent", "hold"), ("monthly_hold", "monthly", "hold"))
    for name, c in COSTS:
        ps = {p: _stats(acs[p][name], days, len(weeks), yrs) for p in PATHS}
        row: dict[str, Any] = {"paths": ps, "diff": {}, "mdd_diff": {}, "ci": {}}
        for key, a, b in pairs + (("recent_monthly", "recent", "monthly"),):
            row["diff"][key] = ps[a]["cagr"] - ps[b]["cagr"]
        for key, a, b in pairs:
            row["mdd_diff"][key] = ps[a]["mdd"] - ps[b]["mdd"]
            xs = [
                math.log1p(x) - math.log1p(y)
                for x, y in zip(wret[a][name], wret[b][name])
            ]
            row["ci"][key] = _ci(xs)
        row["decompose"] = {
            p: {"price": c0[p] - ps["hold"]["cagr"], "cost": ps[p]["cagr"] - c0[p]}
            for p in ("monthly", "recent")
        }
        row["k_check"] = {
            p: _kchk(acs[p][name], acs[p]["c0"], days, c, yrs) for p in PATHS
        }
        row["subs"] = _subs(
            weeks, days, ends, {p: acs[p][name] for p in PATHS}, len(cfg.subs)
        )
        out[name] = row
    out["weekly"] = wret
    return out


def judge(s: Optional[dict], cnt: dict) -> dict[str, Any]:
    gaps = sum(cnt["paths"][p]["gaps"] for p in PATHS)
    n = cnt["paths"]["recent"]["switches"]
    why = []
    if gaps or s is None:
        why.append(f"연속 평가 불가(평가 불가 날 {gaps})")
    if n < NCHG:
        why.append(f"최근 우위 경로 실제 모의 교체 {n} < {NCHG}")
    if why:
        return {
            "verdict": "UNDECIDABLE",
            "label": NAMES["UNDECIDABLE"],
            "conditions": None,
            "failed": why,
        }
    b = s["c20"]
    d = b["diff"]["recent_hold"]
    lo = b["ci"]["recent_hold"]["lo"]
    cond = {
        "r1": d >= GAIN,
        "r2": lo is not None and lo > 0,
        "r3": b["paths"]["recent"]["mdd"] <= b["paths"]["hold"]["mdd"] + ALLOW,
        "r4": sum(1 for x in b["subs"] if x.get("recent_hold", 0.0) > 0) >= NSUB,
        "r5": s["c40"]["diff"]["recent_hold"] > 0,
    }
    if d <= 0 or not cond["r3"]:
        failed = (["20bp 연복리 차이 ≤ 0"] if d <= 0 else []) + (
            [LABEL["r3"]] if not cond["r3"] else []
        )
        v = "NOT_OBSERVED"
    else:
        failed = [LABEL[k] for k in ("r1", "r2", "r3", "r4", "r5") if not cond[k]]
        v = "RETRO" if failed else "CANDIDATE"
    return {"verdict": v, "label": NAMES[v], "conditions": cond, "failed": failed}


def cases(weeks: list, wk: dict, acs: dict, cfg: P.Config) -> dict[str, Any]:
    days = wk["hold"]["days"]
    at = {d[0]: n for n, d in enumerate(days)}
    ends = [at[w["end"]] for w in weeks]
    out: dict[str, Any] = {}
    for key, sig, label in cfg.cases:
        n = next((i for i, w in enumerate(weeks) if w["signal"] == sig), None)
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
        for p in PATHS:
            per = {}
            for name, _ in COSTS:
                v = acs[p][name]["value"]
                v0 = START if n == 0 else v[ends[n - 1]]
                v1 = v[ends[n]]
                tr = [t for t in acs[p][name]["trades"] if t["signal"] == sig]
                per[name] = {
                    "v_prev": v0,
                    "v_end": v1,
                    "ret": None if v0 is None or v1 is None else v1 / v0 - 1.0,
                    "trade": tr[0] if tr else None,
                }
            row["paths"][p] = {"decision": wk[p]["weeks"][n], "costs": per}
        out[key] = row
    return out


def label_of(cnt: dict) -> str:
    why = cnt["paths"]["monthly"]["why"]
    n = cnt["paths"]["monthly"]["switches"]
    other = sum(v for k, v in why.items() if k not in ("SWITCH", "SAME_HELD"))
    if other == 0:
        return f"월간 우위 교체 · 이 표본에서 후보가 현재 보유와 다른 {n}주 모두 교체"
    return f"월간 우위 교체 · 후보가 현재 보유와 다른 {n + other}주 중 {n}주 교체"


def recompute(cfg: P.Config) -> dict[str, Any]:
    src = Src(cfg.compare())
    re_ = Re(src, cfg)
    weeks = re_.weeks()
    wk = re_.walk(weeks)
    acs = {p: {name: re_.account(weeks, wk[p], c) for name, c in COSTS} for p in PATHS}
    cnt = counts(weeks, wk, cfg)
    ok = all(v is not None for p in PATHS for v in acs[p]["c0"]["value"])
    s = summary(weeks, wk, acs, cfg) if ok else None
    return {
        "seal": src.seal,
        "weeks": weeks,
        "walk": wk,
        "accounts": acs,
        "counts": cnt,
        "summary": s,
        "judgment": judge(s, cnt),
        "cases": cases(weeks, wk, acs, cfg) if ok else None,
        "monthly_label": label_of(cnt),
    }
