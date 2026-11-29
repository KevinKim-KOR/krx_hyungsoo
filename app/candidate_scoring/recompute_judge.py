"""독립 재계산 — 분모 · 요약 · 판정(실행 쪽 `weeks.counts` · `evaluate.summarize` · `judge` 를 부르지 않음).

```text
분모   신호 주 상태 목록 · 선정 OK 표시 열로 셈(교체 분모 = 연속한 두 선정 OK 주)
요약   예정 · 유효 · 선정 부족 · 가격 미확인 · 확인 불가 자리 · Δ · 13주 블록(같은 부트스트랩 함수) · 하위 기간 ·
       선택 바뀐 주 · 교체(가격 결측과 무관) · 상위 5주 제외 · KODEX 200
판정   자료 기준 → Δ ≤ 0 → 연구 후보 조건(대안 결측도) → 회고 설명
```
"""

from __future__ import annotations

from typing import Any, Optional

from app.candidate_scoring.protocol import (
    ALT_COST,
    COST,
    DIFF_WEEKS_MIN,
    GAIN_MIN,
    RANGES,
    SUB_WINS_MIN,
    TOP_EXCLUDE,
    TURN_MORE_MAX,
    UNCONFIRMED_SHARE_MAX,
    VALID_SHARE_MIN,
    VERDICTS,
)
from app.entry_timing.study import bootstrap

KEYS = {"base": (COST, False), "alt": (COST, True), "cost40": (ALT_COST, False)}


def counts(ws: list[dict], spans: dict) -> dict[str, dict[str, Any]]:
    """분모 — 실행 쪽 `weeks.counts` 와 같은 칸을 따로 셈(상태 목록 · 선정 OK 표시 열)."""
    out: dict[str, dict[str, Any]] = {}
    for span in spans:
        sw = [w for w in ws if w["span"] == span]
        st = [w["status"] for w in sw]
        ok = [w for w in sw if w["status"] == "OK"]
        row: dict[str, Any] = {
            "weeks": len(sw),
            "scheduled": st.count("OK"),
            "lag_short": st.count("LAG_SHORT"),
            "immature": st.count("IMMATURE"),
            "boundary": st.count("BOUNDARY"),
            "overlap_weeks": len([w for w in ok if w["overlap"]]),
            "high_negative_weeks": len([w for w in ok if w["high_has_negative"]]),
            "first": ok[0]["signal"] if ok else None,
            "last": ok[-1]["signal"] if ok else None,
        }
        for r in RANGES:
            rs = [w["ranges"][r] for w in ok]
            flag = [
                w["status"] == "OK" and w["ranges"][r]["status"] == "OK" for w in sw
            ]
            row[r] = {
                "few_weeks": [x["status"] for x in rs].count("FEW"),
                "missing": sum(len(x["missing"]) for x in rs),
                "n_range_min": min([x["n_range"] for x in rs]) if rs else None,
                "n_comp_min": min([x["n_comp"] for x in rs]) if rs else None,
                "turn_pairs": sum(
                    1 for i in range(1, len(flag)) if flag[i - 1] and flag[i]
                ),
            }
        out[span] = row
    return out


def _avg(xs: list[float]) -> Optional[float]:
    return sum(xs) / len(xs) if xs else None


def summary(rows: list[dict], r: str, key: str) -> dict[str, Any]:
    cost, alt = KEYS[key]
    sch = [x for x in rows if x["status"] == "OK"]
    ev = [x["ranges"][r][key] for x in sch]
    val = [e for e in ev if e["d"] is not None]
    bad = tot = 0
    for e in ev:
        if e["status"] in ("OK", "INVALID"):
            for s in e.get("slots_base", []) + e.get("slots_exp", []):
                tot += 1
                bad += (
                    (s["entry"] == "OK" and s["exit"] == "UNKNOWN")
                    if alt
                    else (s["entry"] == "UNKNOWN" or s["exit"] == "UNKNOWN")
                )
    subs = {}
    for k in sorted({x["sub"] for x in sch if x["sub"] is not None}):
        ds = [
            x["ranges"][r][key]["d"]
            for x in sch
            if x["sub"] == k and x["ranges"][r][key]["d"] is not None
        ]
        subs[str(k)] = {"weeks": len(ds), "delta": _avg(ds)}
    tp = [
        (x["ranges"][r]["turn_base"], x["ranges"][r]["turn_exp"])
        for x in sch
        if x["ranges"][r]["turn_exp"] is not None
        and x["ranges"][r]["turn_base"] is not None
    ]
    kx = [e for e in val if e.get("kodex") is not None]
    hit = {}
    for side in ("base", "exp"):
        n = m = 0
        for e in kx:
            for s in e[f"slots_{side}"]:
                v = (
                    0.0
                    if s.get("value") == "CASH"
                    else (
                        None
                        if s.get("entry_px") is None or s.get("exit_px") is None
                        else s["exit_px"]
                        * (1.0 - cost)
                        / (s["entry_px"] * (1.0 + cost))
                        - 1.0
                    )
                )
                if v is not None:
                    m += 1
                    n += int(v > e["kodex"])
        hit[side] = n / m if m else None
    top = sorted((e["d"] for e in val), reverse=True)
    return {
        "scheduled": len(sch),
        "valid": len(val),
        "few": sum(1 for e in ev if e["status"] == "FEW"),
        "invalid": sum(1 for e in ev if e["status"] == "INVALID"),
        "unconfirmed": [int(bad), tot],
        "unconfirmed_share": bad / tot if tot else None,
        "delta": _avg([e["d"] for e in val]),
        "bootstrap": bootstrap([e["d"] for e in ev]),
        "subs": subs,
        "sub_wins": sum(
            1 for v in subs.values() if v["delta"] is not None and v["delta"] > 0
        ),
        "diff_weeks": sum(1 for e in val if not e["same"]),
        "turn_more": _avg([te - tb for tb, te in tp]),
        "turn_weeks": len(tp),
        "turn_base_mean": _avg([tb for tb, _ in tp]),
        "turn_exp_mean": _avg([te for _, te in tp]),
        "top_excluded": _avg(top[TOP_EXCLUDE:]),
        "mean_base": _avg([e["ret_base"] for e in val]),
        "mean_exp": _avg([e["ret_exp"] for e in val]),
        "kodex": {
            "weeks": len(kx),
            "base_excess": _avg([e["ret_base"] - e["kodex"] for e in kx]),
            "exp_excess": _avg([e["ret_exp"] - e["kodex"] for e in kx]),
            "base_hit": hit["base"],
            "exp_hit": hit["exp"],
        },
    }


def _ok(s: dict) -> bool:
    return (
        s["scheduled"] > 0
        and s["valid"] >= VALID_SHARE_MIN * s["scheduled"]
        and s["unconfirmed_share"] is not None
        and s["unconfirmed_share"] <= UNCONFIRMED_SHARE_MAX
    )


def _cond(s: dict) -> dict[str, bool]:
    return {
        "lo_positive": s["bootstrap"]["lo"] is not None and s["bootstrap"]["lo"] > 0,
        "gain_min": s["delta"] is not None and s["delta"] >= GAIN_MIN,
        "sub_wins": s["sub_wins"] >= SUB_WINS_MIN,
        "diff_weeks": s["diff_weeks"] >= DIFF_WEEKS_MIN,
        "turn_more": s["turn_more"] is not None and s["turn_more"] <= TURN_MORE_MAX,
    }


def judge(base: dict, alt: dict) -> dict[str, Any]:
    if not _ok(base):
        code = "UNDECIDABLE"
    elif base["delta"] is None or base["delta"] <= 0:
        code = "NOT_OBSERVED"
    elif all(_cond(base).values()) and _ok(alt) and all(_cond(alt).values()):
        code = "CANDIDATE"
    else:
        code = "RETRO"
    return {
        "code": code,
        "label": VERDICTS[code],
        "data_ok": _ok(base),
        "conditions": _cond(base),
        "alt_data_ok": _ok(alt),
        "alt_conditions": _cond(alt),
    }
