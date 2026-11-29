"""평가 · 탐색 · 요약 · 판정 — 범위마다 따로(PLAN V1 §0-2 · 판정 Q4 ~ Q7).

```text
묶음      POC7-03 `study.basket` 그대로(세 자리 · 같은 원금 · 편입 D+1 합성 시가 · 평가 e2 공통 시가 · 비용 · 기본 / 대안 결측)
Δ         실험식 묶음 − 기존식 묶음(같은 종목 집합 = 0 · 순서만 다른 경우는 선택 변경 아님)
탐색      범위마다 아홉 식 · 기존식 모두 평가 가능한 주(같은 주 집합)에서 Δ 평균 → 두 범위 같은 비중 평균 최대
          동률 = 작은 w → 작은 k
요약      예정 주(주 OK) · 유효 주 · 선정 부족 · 가격 미확인 · 확인 불가 자리 · Δ 평균 · 13주 블록 95% 구간
          · 하위 기간 · 선택이 바뀐 유효 주 · 교체(지난 주 목록에서 빠진 수) · 상위 5주 제외 · KODEX 200 대비
판정      자료 기준 미달 = 판정 불가 → Δ ≤ 0 = 효용 미관측 → 연구 후보 조건 모두(대안 결측도) = 연구 후보 → 그 밖 = 회고 설명
```
"""

from __future__ import annotations

from typing import Any, Optional, Sequence

from app.candidate_compare import population as PO
from app.candidate_compare import rules as RU
from app.candidate_compare import study as CS
from app.candidate_scoring.protocol import (
    ALT_COST,
    COMBOS,
    COST,
    DIFF_WEEKS_MIN,
    GAIN_MIN,
    GRID_K,
    GRID_W,
    RANGES,
    SUB_WINS_MIN,
    TOP_EXCLUDE,
    TURN_MORE_MAX,
    UNCONFIRMED_SHARE_MAX,
    VALID_SHARE_MIN,
    VERDICTS,
    combo_of,
)
from app.entry_timing.study import bootstrap

KEYS = {"base": (COST, False), "alt": (COST, True), "cost40": (ALT_COST, False)}


def _pos(data: PO.Data, w: dict[str, Any]) -> tuple[int, int]:
    pos = {d: i for i, d in enumerate(data.axis)}
    return pos[w["entry"]], pos[w["exit"]]


def pair(
    data: PO.Data,
    w: dict[str, Any],
    r: str,
    cid: str,
    cost: float,
    alt: bool,
    cache: Optional[dict] = None,
) -> dict[str, Any]:
    """한 주 · 한 범위 — 기존식 · 실험식 묶음 · Δ · KODEX 200."""
    rg = w["ranges"][r]
    out: dict[str, Any] = {
        "status": rg["status"],
        "ret_base": None,
        "ret_exp": None,
        "d": None,
    }
    if rg["status"] != "OK":
        return out
    e1, e2 = _pos(data, w)

    def bk(codes: list[str]) -> dict[str, Any]:
        key = (tuple(codes), cost, alt)
        if cache is not None and key in cache:
            return cache[key]
        got = CS.basket(data, codes, e1, e2, cost, alt)
        if cache is not None:
            cache[key] = got
        return got

    base, exp = rg["base"], rg["exp"][cid]
    a, b = bk(base), bk(exp)
    same = set(base) == set(exp)
    out.update(same=same, slots_base=a["slots"], slots_exp=b["slots"])
    if a["ret"] is None or b["ret"] is None:
        out["status"] = "INVALID"
        return out
    out.update(
        ret_base=a["ret"],
        ret_exp=b["ret"],
        d=0.0 if same else b["ret"] - a["ret"],
        kodex=CS.kodex(data, e1, e2, cost),
    )
    return out


def explore(data: PO.Data, weeks: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """탐색 — 범위마다 아홉 식이 모두 평가 가능한 주에서 Δ 평균 · 두 범위 평균 최대(기본 결측 · 20bp)."""
    per: dict[str, dict[str, Any]] = {}
    for r in RANGES:
        rows, dropped = [], {"few": 0, "invalid": 0}
        for w in weeks:
            if w["span"] != "explore" or w["status"] != "OK":
                continue
            if w["ranges"][r]["status"] != "OK":
                dropped["few"] += 1
                continue
            cache: dict = {}
            ds = {cid: pair(data, w, r, cid, COST, False, cache)["d"] for cid in COMBOS}
            if any(v is None for v in ds.values()):
                dropped["invalid"] += 1
                continue
            rows.append({"signal": w["signal"], "d": ds})
        n = len(rows)
        per[r] = {
            "weeks": n,
            "dropped": dropped,
            "mean": {
                cid: (sum(x["d"][cid] for x in rows) / n if n else None)
                for cid in COMBOS
            },
            "rows": rows,
        }
    table = {}
    for cid in COMBOS:
        ms = [per[r]["mean"][cid] for r in RANGES]
        table[cid] = None if any(m is None for m in ms) else sum(ms) / len(ms)
    ranked = sorted(
        (cid for cid in COMBOS if table[cid] is not None),
        key=lambda c: (-table[c], combo_of(c)[0], combo_of(c)[1]),
    )
    return {
        "per_range": {
            r: {k: v for k, v in per[r].items() if k != "rows"} for r in RANGES
        },
        "weekly": {r: per[r]["rows"] for r in RANGES},
        "score": table,
        "chosen": ranked[0] if ranked else None,
        "grid": {"w": list(GRID_W), "k": list(GRID_K)},
    }


def evaluate(
    data: PO.Data, weeks: Sequence[dict[str, Any]], cid: str, span: str = "confirm"
) -> dict[str, Any]:
    """확인 — 잠근 식 하나 · 기본 / 대안 / 참고 40bp · 범위마다 교체.

    교체 = 바로 앞 신호 주(그 범위가 선정 OK)의 목록에서 빠진 수 · 앞 주가 선정 부족 · 주 상태 OK 아님이면 None
    (POC7-03 과 같이 연속한 두 OK 주에서만 · 반박 검토 사소 5)."""
    prev: dict[str, Optional[dict]] = {r: None for r in RANGES}
    rows = []
    for w in weeks:
        if w["span"] != span:
            continue
        row: dict[str, Any] = {
            "signal": w["signal"],
            "sub": w["sub"],
            "status": w["status"],
            "ranges": {},
        }
        if w["status"] != "OK":
            prev = {r: None for r in RANGES}
        else:
            for r in RANGES:
                rg = w["ranges"][r]
                cache: dict = {}
                ev = {
                    key: pair(data, w, r, cid, cost, alt, cache)
                    for key, (cost, alt) in KEYS.items()
                }
                tb = te = None
                last = prev[r]
                if rg["status"] == "OK" and last is not None:
                    tb = RU.changed_count(rg["base"], last["base"])
                    te = RU.changed_count(rg["exp"][cid], last["exp"][cid])
                prev[r] = rg if rg["status"] == "OK" else None
                row["ranges"][r] = {**ev, "turn_base": tb, "turn_exp": te}
        rows.append(row)
    summary = {r: {key: summarize(rows, r, key) for key in KEYS} for r in RANGES}
    return {
        "rows": rows,
        "summary": summary,
        "judge": {r: judge(summary[r]["base"], summary[r]["alt"]) for r in RANGES},
    }


def _mean(xs: Sequence[float]) -> Optional[float]:
    return float(sum(xs) / len(xs)) if xs else None


def _slot_ret(s: dict[str, Any], cost: float) -> Optional[float]:
    if s.get("value") == "CASH":
        return 0.0
    if s.get("entry_px") is None or s.get("exit_px") is None:
        return None
    return s["exit_px"] * (1.0 - cost) / (s["entry_px"] * (1.0 + cost)) - 1.0


def summarize(rows: Sequence[dict[str, Any]], r: str, key: str) -> dict[str, Any]:
    cost, alt = KEYS[key]
    sched = [x for x in rows if x["status"] == "OK"]
    ev = [x["ranges"][r][key] for x in sched]
    valid = [e for e in ev if e["d"] is not None]
    bad = total = 0
    for e in ev:
        if e["status"] not in ("OK", "INVALID"):
            continue
        for s in e.get("slots_base", []) + e.get("slots_exp", []):
            total += 1
            bad += (
                int(s["entry"] == CS.ENTRY_OK and s["exit"] == CS.EXIT_UNKNOWN)
                if alt
                else int(CS.unknown(s))
            )
    subs: dict[str, Any] = {}
    for k in sorted({x["sub"] for x in sched if x["sub"] is not None}):
        ds = [
            x["ranges"][r][key]["d"]
            for x in sched
            if x["sub"] == k and x["ranges"][r][key]["d"] is not None
        ]
        subs[str(k)] = {"weeks": len(ds), "delta": _mean(ds)}
    ds = sorted((e["d"] for e in valid), reverse=True)
    # 교체 = 연속한 두 선정 OK 주(가격 결측과 무관 · 분모 = 잠금의 turn_pairs · 검증자 r1 F3)
    pairs = [
        (x["ranges"][r]["turn_base"], x["ranges"][r]["turn_exp"])
        for x in sched
        if x["ranges"][r]["turn_exp"] is not None
        and x["ranges"][r]["turn_base"] is not None
    ]
    turns = [te - tb for tb, te in pairs]
    kx = [e for e in valid if e.get("kodex") is not None]
    hits = {"base": [0, 0], "exp": [0, 0]}
    for e in kx:
        for side in ("base", "exp"):
            for s in e[f"slots_{side}"]:
                v = _slot_ret(s, cost)
                if v is not None:
                    hits[side][0] += int(v > e["kodex"])
                    hits[side][1] += 1
    return {
        "scheduled": len(sched),
        "valid": len(valid),
        "few": sum(1 for e in ev if e["status"] == "FEW"),
        "invalid": sum(1 for e in ev if e["status"] == "INVALID"),
        "unconfirmed": [bad, total],
        "unconfirmed_share": bad / total if total else None,
        "delta": _mean([e["d"] for e in valid]),
        "bootstrap": bootstrap([e["d"] for e in ev]),
        "subs": subs,
        "sub_wins": sum(
            1 for v in subs.values() if v["delta"] is not None and v["delta"] > 0
        ),
        "diff_weeks": sum(1 for e in valid if not e["same"]),
        "turn_more": _mean(turns),
        "turn_weeks": len(turns),
        "turn_base_mean": _mean([tb for tb, _ in pairs]),
        "turn_exp_mean": _mean([te for _, te in pairs]),
        "top_excluded": _mean(ds[TOP_EXCLUDE:]),
        "mean_base": _mean([e["ret_base"] for e in valid]),
        "mean_exp": _mean([e["ret_exp"] for e in valid]),
        "kodex": {
            "weeks": len(kx),
            "base_excess": _mean([e["ret_base"] - e["kodex"] for e in kx]),
            "exp_excess": _mean([e["ret_exp"] - e["kodex"] for e in kx]),
            "base_hit": hits["base"][0] / hits["base"][1] if hits["base"][1] else None,
            "exp_hit": hits["exp"][0] / hits["exp"][1] if hits["exp"][1] else None,
        },
    }


def data_ok(s: dict[str, Any]) -> bool:
    return (
        s["scheduled"] > 0
        and s["valid"] >= VALID_SHARE_MIN * s["scheduled"]
        and s["unconfirmed_share"] is not None
        and s["unconfirmed_share"] <= UNCONFIRMED_SHARE_MAX
    )


def conditions(s: dict[str, Any]) -> dict[str, bool]:
    lo = s["bootstrap"]["lo"]
    return {
        "lo_positive": lo is not None and lo > 0,
        "gain_min": s["delta"] is not None and s["delta"] >= GAIN_MIN,
        "sub_wins": s["sub_wins"] >= SUB_WINS_MIN,
        "diff_weeks": s["diff_weeks"] >= DIFF_WEEKS_MIN,
        "turn_more": s["turn_more"] is not None and s["turn_more"] <= TURN_MORE_MAX,
    }


def judge(base: dict[str, Any], alt: dict[str, Any]) -> dict[str, Any]:
    if not data_ok(base):
        code = "UNDECIDABLE"
    elif base["delta"] is None or base["delta"] <= 0:
        code = "NOT_OBSERVED"
    else:
        cond = conditions(base)
        alt_ok = data_ok(alt) and all(conditions(alt).values())
        code = "CANDIDATE" if all(cond.values()) and alt_ok else "RETRO"
    return {
        "code": code,
        "label": VERDICTS[code],
        "data_ok": data_ok(base),
        "conditions": conditions(base),
        "alt_data_ok": data_ok(alt),
        "alt_conditions": conditions(alt),
    }
