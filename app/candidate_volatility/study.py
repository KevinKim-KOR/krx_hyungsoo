"""주 기록 · 분모 · 요약 · 판정 · 손 계산 사례 — 범위마다 따로(PLAN §3-5 · §3-6 · 판정 M1 · M9 · M10 · M14).

```text
주 기록   POC7-05 `weeks.week_record`(실험식 없음) + 범위마다 `vol`(짝 · 비교 · 변동성 반영 목록 · 바뀜)
분모      POC7-05 `weeks.counts` + 구간 · 범위마다 짝 수(선정 시점 · 가격 평가 없음 · 판정 M12 상한 참고)
요약      예정 주 · 선정 부족 · 수익 미산출(사유) · 수익만(사유) · 공통 유효 주 · 변경 주 · 미확인 자리
          · d · g 평균과 13주 블록 95% 구간(공통 유효 주 · 예정 주 달력) · 변경 주만 · 수익만 참고
          · 하위 기간 · 현금 자리 · KODEX 200 · 평균 수익 · 평균 하락폭
판정      공통 유효 주 < 80% · 변경 주 < 26 · 미확인 > 5% = 판정 불가 → d 평균 < −m 또는 g 평균 < x = 추가 효용
          미관측 → d 하한 ≥ −m 이고 g 하한 ≥ x = 연구 후보 → 그 밖 회고 설명 · 최종 연구 후보 = 기본 · 대안 모두
```
"""

from __future__ import annotations

import statistics
from typing import Any, Optional, Sequence

from app.candidate_compare import population as PO
from app.candidate_compare import study as CS
from app.candidate_scoring import score as SC
from app.candidate_scoring import weeks as WS
from app.candidate_volatility import evaluate as EV
from app.candidate_volatility import select as SE
from app.candidate_volatility.protocol import (
    BENCH,
    CHANGED_MIN,
    COMMON_SHARE_MIN,
    COST,
    GAIN_MIN,
    KEYS,
    LOSS_MAX,
    N_PICK,
    OFFICIAL,
    RANGES,
    UNCONFIRMED_MAX,
    VERDICTS,
    CheckRequired,
    Config,
)
from app.entry_timing import data as DA
from app.entry_timing import weekly as WK
from app.entry_timing.study import bootstrap


def _order(rg: dict[str, Any], members: Sequence[str], ret: dict) -> list:
    """비교 가능 후보 (code, 1개월) — 범위 구성원 중 세 시차가 빠진 것(missing)을 뺀 것 · (−수익, 코드) 순."""
    lost = {c for c, _ in rg["missing"]}
    comp = [c for c in members if c not in lost]
    order = sorted(((c, ret[c]) for c in comp), key=lambda x: (-x[1], x[0]))
    if len(comp) != rg["n_comp"] or [c for c, _ in order[:N_PICK]] != rg["base"]:
        raise CheckRequired("비교 가능 후보가 POC7-05 주 기록과 다름")
    return order


def build_weeks(data: PO.Data, cfg: Config) -> list[dict[str, Any]]:
    """기간 안 모든 신호 주 기록 — POC7-05 주 기록 + 범위마다 변동성 짝(선정 시점 자료만)."""
    scfg = cfg.scoring()
    panel = data.panel
    if BENCH not in panel.ci:
        raise CheckRequired(f"벤치마크 {BENCH} 행이 없음")
    sig = DA.weekly_signals(panel.axis)
    pops = WS.populations(data, sig)
    out = []
    for k in range(len(sig)):
        if WK.span_of(panel.axis[sig[k]], scfg.spans) is None:
            continue
        rec = WS.week_record(data, k, sig, pops, scfg, ())
        if rec is None:
            continue
        if rec["status"] == "OK":
            pt = pops[sig[k]]
            members = SC.ranges(pt["list"])
            ret = {x["code"]: x["ret"] for x in pt["list"]}
            for r in RANGES:
                rg = rec["ranges"][r]
                if rg["status"] == "OK":
                    order = _order(rg, members[r], ret)
                    rg["vol"] = SE.select(data, order, pt["start"], sig[k])
        out.append(rec)
    return out


def _sel(weeks: Sequence[dict], span: str, r: str) -> list[dict]:
    return [
        w["ranges"][r]
        for w in weeks
        if w["span"] == span
        and w["status"] == "OK"
        and w["ranges"][r]["status"] == "OK"
    ]


def pair_counts(weeks: Sequence[dict], span: str, r: str) -> dict[str, int]:
    """선정 시점 짝 수(정수 · 잠금 분모) — 교체 주는 판정 전 상한 참고(판정 M12)."""
    gs = _sel(weeks, span, r)
    prs = [p for g in gs for p in g["vol"]["pairs"]]
    got = [p for p in prs if p["alt"] is not None]
    cut = [p for p in got if p["n_common"] < p["n_price"]]
    return {
        "weeks": len(gs),
        "slots": len(prs),
        "paired": len(got),
        "paired_weeks": sum(1 for g in gs if any(p["alt"] for p in g["vol"]["pairs"])),
        "enough": sum(1 for p in got if p["enough"]),
        "short": sum(1 for p in got if not p["enough"]),
        "equal": sum(1 for p in got if p["why"] == "EQUAL"),
        "swaps": sum(1 for p in got if p["swap"]),
        "swap_weeks": sum(1 for g in gs if g["vol"]["changed"]),
        "no_trade_cut": len(cut),
        "no_trade_cut_short": sum(1 for p in cut if not p["enough"]),
        "no_trade_cut_swaps": sum(1 for p in cut if p["swap"]),
    }


def counts(weeks: Sequence[dict], cfg: Config) -> dict[str, Any]:
    """분모(선정까지 · 가격 평가 없음) — POC7-05 분모 + 짝 수."""
    return {
        "weeks": WS.counts(weeks, cfg.spans),
        "pairs": {s: {r: pair_counts(weeks, s, r) for r in RANGES} for s in cfg.spans},
    }


def _mean(xs: Sequence[float]) -> Optional[float]:
    return float(sum(xs) / len(xs)) if xs else None


def _dist(xs: Sequence[float]) -> dict[str, Any]:
    if not xs:
        return {"n": 0, "mean": None, "median": None, "max": None}
    return {
        "n": len(xs),
        "mean": _mean(xs),
        "median": float(statistics.median(xs)),
        "max": float(max(xs)),
    }


def pair_stats(weeks: Sequence[dict], span: str, r: str) -> dict[str, Any]:
    """짝 · 교체의 1개월 수익 차이 · 변동성 차이 분포(선정 시점)."""
    prs = [p for g in _sel(weeks, span, r) for p in g["vol"]["pairs"]]
    got = [p for p in prs if p["alt"] is not None]
    sw = [p for p in got if p["swap"]]
    return {
        **pair_counts(weeks, span, r),
        "gap_paired": _dist([p["gap"] for p in got]),
        "gap_swapped": _dist([p["gap"] for p in sw]),
        "sd_drop_swapped": _dist([p["sd_base"] - p["sd_alt"] for p in sw]),
    }


def summarize(rows: Sequence[dict], r: str, key: str) -> dict[str, Any]:
    """한 범위 · 한 결측 처리(비용) — 공통 유효 주 기준 요약(판정 M9)."""
    alt = KEYS[key][1]
    sched = [x for x in rows if x["status"] == "OK"]
    ev = [x["ranges"][r][key] for x in sched]
    com = [e for e in ev if e["status"] == "OK"]
    ret = [e for e in ev if e["status"] in ("OK", "RET_ONLY")]
    bad = total = 0
    why: dict[str, int] = {}
    only = {"base": 0, "vol": 0, "both": 0}
    gaps: dict[str, int] = {}
    for e in ev:
        if e["status"] == "FEW":
            continue
        for s in e["slots_base"] + e["slots_vol"]:
            total += 1
            gone = (
                s["entry"] == CS.ENTRY_OK and s["exit"] == CS.EXIT_UNKNOWN
                if alt
                else CS.unknown(s)
            )
            if gone:
                bad += 1
                why[s["why"]] = why.get(s["why"], 0) + 1
        if e["status"] == "RET_ONLY":
            nb, nv = e["dd_base"] is None, e["dd_vol"] is None
            only["both" if nb and nv else ("base" if nb else "vol")] += 1
            for g in e["dd_gaps"]:
                gaps[g[3]] = gaps.get(g[3], 0) + 1
    chg = [e for e in com if not e["same"]]
    subs: dict[str, Any] = {}
    for k in sorted({x["sub"] for x in sched if x["sub"] is not None}):
        es = [x["ranges"][r][key] for x in sched if x["sub"] == k]
        es = [e for e in es if e["status"] == "OK"]
        subs[str(k)] = {
            "weeks": len(es),
            "d": _mean([e["d"] for e in es]),
            "g": _mean([e["g"] for e in es]),
        }
    eq = [e for e in com if e["cash_base"] == e["cash_vol"]]
    kx = [e for e in com if e["kodex"] is not None]
    return {
        "scheduled": len(sched),
        "few": sum(1 for e in ev if e["status"] == "FEW"),
        "invalid": sum(1 for e in ev if e["status"] == "INVALID"),
        "ret_only": sum(1 for e in ev if e["status"] == "RET_ONLY"),
        "ret_only_side": only,
        "ret_only_why": dict(sorted(gaps.items())),
        "common": len(com),
        "changed": len(chg),
        "unconfirmed": [bad, total],
        "unconfirmed_share": bad / total if total else None,
        "unconfirmed_why": dict(sorted(why.items())),
        "d": _mean([e["d"] for e in com]),
        "g": _mean([e["g"] for e in com]),
        "d_ci": bootstrap([e["d"] if e["status"] == "OK" else None for e in ev]),
        "g_ci": bootstrap([e["g"] if e["status"] == "OK" else None for e in ev]),
        "changed_d": _mean([e["d"] for e in chg]),
        "changed_g": _mean([e["g"] for e in chg]),
        "ret_weeks": len(ret),
        "ret_d": _mean([e["d"] for e in ret]),
        "ret_d_ci": bootstrap(
            [e["d"] if e["status"] in ("OK", "RET_ONLY") else None for e in ev]
        ),
        "subs": subs,
        "cash": {
            "base_slots": sum(e["cash_base"] for e in com),
            "vol_slots": sum(e["cash_vol"] for e in com),
            "base_weeks": sum(1 for e in com if e["cash_base"]),
            "vol_weeks": sum(1 for e in com if e["cash_vol"]),
            "same_weeks": len(eq),
            "same_d": _mean([e["d"] for e in eq]),
            "same_g": _mean([e["g"] for e in eq]),
        },
        "mean_ret_base": _mean([e["ret_base"] for e in com]),
        "mean_ret_vol": _mean([e["ret_vol"] for e in com]),
        "mean_dd_base": _mean([e["dd_base"] for e in com]),
        "mean_dd_vol": _mean([e["dd_vol"] for e in com]),
        "kodex": {
            "weeks": len(kx),
            "base_excess": _mean([e["ret_base"] - e["kodex"] for e in kx]),
            "vol_excess": _mean([e["ret_vol"] - e["kodex"] for e in kx]),
        },
    }


def turnover(rows: Sequence[dict], r: str) -> dict[str, Any]:
    """교체(POC7-05 정의 · 가격 결측과 무관) · 교체 비용 근사(참고 · 판정 M15)."""
    ps = [
        (x["ranges"][r]["turn_base"], x["ranges"][r]["turn_vol"])
        for x in rows
        if x["status"] == "OK" and x["ranges"][r]["turn_base"] is not None
    ]
    mb, mv = _mean([a for a, _ in ps]), _mean([b for _, b in ps])
    more = None if mb is None or mv is None else mv - mb
    return {
        "weeks": len(ps),
        "base": mb,
        "vol": mv,
        "more": more,
        "cost_approx": None if more is None else more * COST * 2 / 3,
    }


def one(s: dict[str, Any]) -> dict[str, Any]:
    """한 결측 처리의 판정 순서(판정 §2) · 사유 = 걸린 조건."""
    why = []
    if not (s["scheduled"] > 0 and s["common"] >= COMMON_SHARE_MIN * s["scheduled"]):
        why.append("공통 유효 주 < 예정 주의 80%")
    if s["changed"] < CHANGED_MIN:
        why.append(f"후보 변경 주 < {CHANGED_MIN}")
    share = s["unconfirmed_share"]
    if share is None or share > UNCONFIRMED_MAX:
        why.append("미확인 자리 > 5%")
    if why:
        code = "UNDECIDABLE"
    else:
        if s["d"] < -LOSS_MAX:
            why.append("수익 차이 평균 < −0.05%p")
        if s["g"] < GAIN_MIN:
            why.append("하락폭 개선 평균 < +0.05%p")
        if why:
            code = "NOT_OBSERVED"
        else:
            lo_d, lo_g = s["d_ci"]["lo"], s["g_ci"]["lo"]
            if lo_d is None or lo_d < -LOSS_MAX:
                why.append("수익 차이 95% 하한 < −0.05%p")
            if lo_g is None or lo_g < GAIN_MIN:
                why.append("하락폭 개선 95% 하한 < +0.05%p")
            code = "RETRO" if why else "CANDIDATE"
    return {"code": code, "label": VERDICTS[code], "why": why}


def judge(base: dict[str, Any], alt: dict[str, Any]) -> dict[str, Any]:
    """최종 — 기본 결측 판정 · 연구 후보는 대안도 연구 후보일 때만(판정 M14)."""
    b, a = one(base), one(alt)
    code, why = b["code"], list(b["why"])
    if code == "CANDIDATE" and a["code"] != "CANDIDATE":
        code = "RETRO"
        why = [f"대안 결측 미충족(대안 판정: {a['label']})"] + a["why"]
    return {"code": code, "label": VERDICTS[code], "why": why, "base": b, "alt": a}


def span_report(weeks: Sequence[dict], rows: Sequence[dict], span: str) -> dict:
    """한 구간 — 범위마다 짝 통계 · 결측 처리별 요약 · 교체 · (공식 구간이면) 판정."""
    out: dict[str, Any] = {}
    for r in RANGES:
        sm = {key: summarize(rows, r, key) for key in KEYS}
        g: dict[str, Any] = {
            "pairs": pair_stats(weeks, span, r),
            "summary": sm,
            "turnover": turnover(rows, r),
        }
        if span == OFFICIAL:
            g["judge"] = judge(sm["base"], sm["alt"])
        out[r] = g
    return out


def _case(data: PO.Data, w: dict, r: str) -> dict[str, Any]:
    """한 범위의 손 계산 근거 — 짝 · 첫 교체 짝의 일간 수익률 · 두 묶음 수익 · 하락폭 경로."""
    rg = w["ranges"][r]
    pos = {d: i for i, d in enumerate(data.axis)}
    s, i = pos[w["window"][0]], pos[w["signal"]]
    sw = next(p for p in rg["vol"]["pairs"] if p["swap"])
    ci = data.panel.ci
    okb, _ = SE.days(data, ci[sw["base"]], s, i)
    oka, _ = SE.days(data, ci[sw["alt"]], s, i)
    ts = sorted(okb & oka)
    full = EV.pair(data, w, r, *KEYS["base"], paths=True)
    return {
        "signal": w["signal"],
        "window": w["window"],
        "entry": w["entry"],
        "exit": w["exit"],
        "order_base": rg["order_base"],
        "pairs": rg["vol"]["pairs"],
        "base": rg["base"],
        "vol": rg["vol"]["picks"],
        "daily": {
            "dates": [data.axis[t] for t in ts],
            sw["base"]: SE.daily(data, ci[sw["base"]], ts),
            sw["alt"]: SE.daily(data, ci[sw["alt"]], ts),
        },
        "result": {k: full[k] for k in sorted(full)},
    }


def worked(data: PO.Data, weeks: Sequence[dict], rows: Sequence[dict]) -> dict:
    """손 계산 사례(잠금 전 고정 규칙 · PLAN §5) — 공식 구간에서 두 범위 모두 교체가 있고 기본 결측 공통 유효인
    첫 주 · 없으면 범위마다 그런 첫 주(그 사실을 rule 에 남김)."""
    by = {w["signal"]: w for w in weeks if w["span"] == OFFICIAL}

    def fit(x: dict, r: str) -> bool:
        g = x["ranges"].get(r) or {}
        return bool(g.get("changed")) and g["base"]["status"] == "OK"

    ok = [x for x in rows if x["status"] == "OK"]
    both = next((x for x in ok if all(fit(x, r) for r in RANGES)), None)
    if both is not None:
        return {
            "rule": "BOTH",
            "ranges": {r: _case(data, by[both["signal"]], r) for r in RANGES},
        }
    out: dict[str, Any] = {"rule": "PER_RANGE", "ranges": {}}
    for r in RANGES:
        x = next((x for x in ok if fit(x, r)), None)
        out["ranges"][r] = None if x is None else _case(data, by[x["signal"]], r)
    return out
