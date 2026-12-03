"""독립 재계산 ② 분모 · 요약 · 판정 — 실행 쪽 study(summarize · judge · pair_counts)를 부르지 않는다(D5).

```text
분모       POC7-05 독립 분모 `recompute_judge.counts` + 짝 수(선정 시점)
요약       공통 유효 주 · 변경 주 · 수익만(사유) · 미확인 자리 · d · g 와 95% 구간 · 하위 기간 · 현금 자리 · KODEX
부트스트랩 같은 함수(entry_timing.study.bootstrap · 잠금 recipe 가 방법을 이 함수로 고정 · POC7-05 · 07 검산과 같음)
판정       판정 불가 → 추가 효용 미관측(평균) → 연구 후보(95% 하한) → 회고 설명 · 최종 연구 후보 = 기본 · 대안 모두
```
verify_calc.py 에서 나눔(KS-10 · 600줄 아래).
"""

from __future__ import annotations

import statistics
from fractions import Fraction
from typing import Any, Optional

from app.candidate_scoring import recompute_judge as RJ
from app.candidate_volatility.protocol import (
    CHANGED_MIN,
    COMMON_SHARE_MIN,
    COST,
    GAIN_MIN,
    KEYS,
    LOSS_MAX,
    N_PICK,
    RANGES,
    UNCONFIRMED_MAX,
    VERDICTS,
    Config,
)
from app.entry_timing.study import bootstrap


def _avg(xs: list) -> Optional[float]:
    return sum(xs) / len(xs) if xs else None


def spread(xs: list) -> dict[str, Any]:
    if not xs:
        return {"n": 0, "mean": None, "median": None, "max": None}
    return {
        "n": len(xs),
        "mean": _avg(xs),
        "median": statistics.median(xs),
        "max": max(xs),
    }


def ok_ranges(ws: list[dict], span: str, r: str) -> list[dict]:
    return [
        w["ranges"][r]
        for w in ws
        if w["span"] == span
        and w["status"] == "OK"
        and w["ranges"][r]["status"] == "OK"
    ]


def pair_counts(ws: list[dict], span: str, r: str) -> dict[str, int]:
    gs = ok_ranges(ws, span, r)
    prs = [p for g in gs for p in g["vol"]["pairs"] if p["alt"] is not None]
    cut = [p for p in prs if p["n_price"] > p["n_common"]]
    return {
        "weeks": len(gs),
        "slots": N_PICK * len(gs),
        "paired": len(prs),
        "paired_weeks": len(
            [g for g in gs if any(p["alt"] for p in g["vol"]["pairs"])]
        ),
        "enough": [p["enough"] for p in prs].count(True),
        "short": [p["enough"] for p in prs].count(False),
        "equal": [p["why"] for p in prs].count("EQUAL"),
        "swaps": [p["swap"] for p in prs].count(True),
        "swap_weeks": len([g for g in gs if any(p["swap"] for p in g["vol"]["pairs"])]),
        "no_trade_cut": len(cut),
        "no_trade_cut_short": len([p for p in cut if not p["enough"]]),
        "no_trade_cut_swaps": len([p for p in cut if p["swap"]]),
    }


def counts(ws: list[dict], cfg: Config) -> dict[str, Any]:
    return {
        "weeks": RJ.counts(ws, cfg.spans),
        "pairs": {s: {r: pair_counts(ws, s, r) for r in RANGES} for s in cfg.spans},
    }


def _bad(s: dict, alt: bool) -> bool:
    if alt:
        return s["entry"] == "OK" and s["exit"] == "UNKNOWN"
    return s["entry"] == "UNKNOWN" or s["exit"] == "UNKNOWN"


def summary(rs: list[dict], r: str, key: str) -> dict[str, Any]:
    alt = KEYS[key][1]
    es = [x["ranges"][r][key] for x in rs if x["status"] == "OK"]
    subs_of = [x["sub"] for x in rs if x["status"] == "OK"]
    com = [e for e in es if e["status"] == "OK"]
    chg = [e for e in com if e["same"] is False]
    ret = [e for e in es if e["status"] in ("OK", "RET_ONLY")]
    slots = [
        s for e in es if e["status"] != "FEW" for s in e["slots_base"] + e["slots_vol"]
    ]
    bad = [s for s in slots if _bad(s, alt)]
    why: dict[str, int] = {}
    for s in bad:
        why[s["why"]] = why.get(s["why"], 0) + 1
    side = {"base": 0, "vol": 0, "both": 0}
    holes: dict[str, int] = {}
    for e in es:
        for h in e.get("dd_gaps", []):
            holes[h[3]] = holes.get(h[3], 0) + 1
    for e in es:
        if e["status"] == "RET_ONLY":
            k = (e["dd_base"] is None, e["dd_vol"] is None)
            side[
                {(True, True): "both", (True, False): "base", (False, True): "vol"}[k]
            ] += 1
    subs = {}
    for k in sorted({s for s in subs_of if s is not None}):
        part = [e for e, s in zip(es, subs_of) if s == k and e["status"] == "OK"]
        subs[str(k)] = {
            "weeks": len(part),
            "d": _avg([e["d"] for e in part]),
            "g": _avg([e["g"] for e in part]),
        }
    eq = [e for e in com if e["cash_base"] == e["cash_vol"]]
    kx = [e for e in com if e["kodex"] is not None]
    return {
        "scheduled": len(es),
        "few": [e["status"] for e in es].count("FEW"),
        "invalid": [e["status"] for e in es].count("INVALID"),
        "ret_only": [e["status"] for e in es].count("RET_ONLY"),
        "ret_only_side": side,
        "ret_only_why": {k: holes[k] for k in sorted(holes)},
        "common": len(com),
        "changed": len(chg),
        "unconfirmed": [len(bad), len(slots)],
        "unconfirmed_share": len(bad) / len(slots) if slots else None,
        "unconfirmed_why": {k: why[k] for k in sorted(why)},
        "d": _avg([e["d"] for e in com]),
        "g": _avg([e["g"] for e in com]),
        "d_ci": bootstrap([e["d"] if e["status"] == "OK" else None for e in es]),
        "g_ci": bootstrap([e["g"] if e["status"] == "OK" else None for e in es]),
        "changed_d": _avg([e["d"] for e in chg]),
        "changed_g": _avg([e["g"] for e in chg]),
        "ret_weeks": len(ret),
        "ret_d": _avg([e["d"] for e in ret]),
        "ret_d_ci": bootstrap(
            [e["d"] if e["status"] in ("OK", "RET_ONLY") else None for e in es]
        ),
        "subs": subs,
        "cash": {
            "base_slots": sum(e["cash_base"] for e in com),
            "vol_slots": sum(e["cash_vol"] for e in com),
            "base_weeks": len([e for e in com if e["cash_base"] > 0]),
            "vol_weeks": len([e for e in com if e["cash_vol"] > 0]),
            "same_weeks": len(eq),
            "same_d": _avg([e["d"] for e in eq]),
            "same_g": _avg([e["g"] for e in eq]),
        },
        "mean_ret_base": _avg([e["ret_base"] for e in com]),
        "mean_ret_vol": _avg([e["ret_vol"] for e in com]),
        "mean_dd_base": _avg([e["dd_base"] for e in com]),
        "mean_dd_vol": _avg([e["dd_vol"] for e in com]),
        "kodex": {
            "weeks": len(kx),
            "base_excess": _avg([e["ret_base"] - e["kodex"] for e in kx]),
            "vol_excess": _avg([e["ret_vol"] - e["kodex"] for e in kx]),
        },
    }


def turn(rs: list[dict], r: str) -> dict[str, Any]:
    tb, tv = [], []
    for x in rs:
        g = x["ranges"].get(r) or {}
        if x["status"] == "OK" and g.get("turn_base") is not None:
            tb.append(g["turn_base"])
            tv.append(g["turn_vol"])
    b, v = _avg(tb), _avg(tv)
    more = v - b if tb else None
    return {
        "weeks": len(tb),
        "base": b,
        "vol": v,
        "more": more,
        "cost_approx": None if more is None else 2 * COST * more / 3,
    }


def verdict(s: dict[str, Any]) -> dict[str, Any]:
    gate = [
        (s["scheduled"] == 0 or Fraction(s["common"]) < COMMON_SHARE_MIN * s["scheduled"],
         "공통 유효 주 < 예정 주의 80%"),
        (s["changed"] < CHANGED_MIN, f"후보 변경 주 < {CHANGED_MIN}"),
        (s["unconfirmed_share"] is None or s["unconfirmed_share"] > UNCONFIRMED_MAX,
         "미확인 자리 > 5%"),
    ]  # fmt: skip
    why = [t for hit, t in gate if hit]
    code = "UNDECIDABLE"
    if not why:
        mean = [
            (s["d"] < -LOSS_MAX, "수익 차이 평균 < −0.05%p"),
            (s["g"] < GAIN_MIN, "하락폭 개선 평균 < +0.05%p"),
        ]
        why = [t for hit, t in mean if hit]
        code = "NOT_OBSERVED"
        if not why:
            lo_d, lo_g = s["d_ci"]["lo"], s["g_ci"]["lo"]
            low = [
                (lo_d is None or lo_d < -LOSS_MAX, "수익 차이 95% 하한 < −0.05%p"),
                (lo_g is None or lo_g < GAIN_MIN, "하락폭 개선 95% 하한 < +0.05%p"),
            ]
            why = [t for hit, t in low if hit]
            code = "RETRO" if why else "CANDIDATE"
    return {"code": code, "label": VERDICTS[code], "why": why}


def final(b: dict, a: dict) -> dict[str, Any]:
    vb, va = verdict(b), verdict(a)
    if vb["code"] == "CANDIDATE" and va["code"] != "CANDIDATE":
        code, why = "RETRO", [f"대안 결측 미충족(대안 판정: {va['label']})", *va["why"]]
    else:
        code, why = vb["code"], list(vb["why"])
    return {"code": code, "label": VERDICTS[code], "why": why, "base": vb, "alt": va}
