"""지표 · 블록 비교 · 판정 · 두 변형 비교 · 결과 첫 장 · 사례(PLAN §3 · §5 · §6 · 판정 Q2 · Q4 ~ Q6 · §2-3).

```text
지표     예정 주 자리(294) · 유효 주 = 평가 가능한 쌍이 있는 주 · 전체 = 유효 주 값의 평균(같은 비중)
         · 하위 구간 평균 · 쌍 수 · 연속 약세 쪽 하락폭이 더 큰 쌍 수 · 두 그룹 D20 주평균
블록     POC7-01 study.bootstrap(주 자리 · 빈 자리 유지 · 13주 순환 · 2,000회 · 시드 20261122 · 2.5 · 97.5)
판정     판정 불가(자료 요건) → 추가 효용 미관측(전체 ≤ 0) → 연구 후보(c1 · c2 · c3) → 회고 설명 · 반올림 전 값
         · 공식 판정 = MAIN · OFFICIAL 은 같은 규칙의 참고값 · 두 방향이 다르면 첫 장에 표시
사례     첫 평가 가능한 주(표본 기준 · 결과 전 고정)의 짝 전부 · 고정 정렬 첫 평가 가능 쌍의 창 끝 · 20거래일 경로
```
"""

from __future__ import annotations

from typing import Any, Optional

from app.entry_timing import data as DA
from app.entry_timing import study as ES
from app.weak_streak import outcome as OC
from app.weak_streak import protocol as P


def stats(outs: list[dict], n_subs: int) -> dict[str, Any]:
    vals = [o["value"] for o in outs]
    valid = [x for x in vals if x is not None]
    ok = [r for o in outs for r in o["pairs"] if r is not None]
    subs = []
    for k in range(n_subs):
        sv = [o for o in outs if o["sub"] == k]
        xs = [o["value"] for o in sv if o["value"] is not None]
        subs.append(
            {
                "slots": len(sv),
                "weeks": len(xs),
                "pairs": sum(o["n"] for o in sv),
                "mean": OC.mean(xs),
            }
        )
    return {
        "slots": len(vals),
        "weeks": len(valid),
        "pairs": len(ok),
        "overall": OC.mean(valid),
        "bootstrap": ES.bootstrap(vals),
        "turn_d20": OC.mean([o["turn"] for o in outs if o["turn"] is not None]),
        "persist_d20": OC.mean(
            [o["persist"] for o in outs if o["persist"] is not None]
        ),
        "pairs_pos": sum(1 for r in ok if r[2] > 0),
        "pairs_zero": sum(1 for r in ok if r[2] == 0),
        "pairs_neg": sum(1 for r in ok if r[2] < 0),
        "subs": subs,
    }


def verdict(st: dict[str, Any]) -> dict[str, Any]:
    """판정 순서 그대로 · 조건 값은 순서와 관계없이 모두 기록."""
    ov, lo = st["overall"], st["bootstrap"]["lo"]
    req = {
        "weeks": st["weeks"] >= P.WEEKS_MIN,
        "pairs": st["pairs"] >= P.PAIRS_MIN,
        "subs": all(s["weeks"] >= P.SUB_WEEKS_MIN for s in st["subs"]),
    }
    sub_pos = sum(1 for s in st["subs"] if s["mean"] is not None and s["mean"] > 0)
    crit = {
        "c1": ov is not None and ov >= P.DIFF_MIN,
        "c2": sub_pos >= P.SUB_WINS_MIN,
        "c3": lo is not None and lo > 0,
    }
    if not all(req.values()) or ov is None:
        code = "UNDECIDABLE"
    elif ov <= 0:
        code = "NOT_OBSERVED"
    elif all(crit.values()):
        code = "CANDIDATE"
    else:
        code = "RETRO"
    return {
        "code": code,
        "name": P.VERDICTS[code],
        "requirements": req,
        "criteria": crit,
        "sub_positive": sub_pos,
    }


def direction(st: dict[str, Any]) -> Optional[str]:
    ov = st["overall"]
    return None if ov is None else ("POS" if ov > 0 else "NONPOS")


def _point(p: DA.Panel, j: int, i: Optional[int]) -> Optional[list]:
    """[날짜, 연결 종가, 원 종가, 가격 구간] — 손 계산 · 원시 행 대조용."""
    if i is None:
        return None
    return [p.axis[i], float(p.I[j, i]), float(p.C[j, i]), int(p.seg[j, i])]


def _detail(p: DA.Panel, j: int, i: int, ip: int, s: int, sp: int) -> dict[str, Any]:
    return {
        "code": p.codes[j],
        "name": str(p.name[j, i]),
        "window": [_point(p, j, s), _point(p, j, i)],
        "window_prev": [_point(p, j, sp), _point(p, j, ip)],
        "path": [_point(p, j, i + k) for k in range(P.HORIZON + 1)],
    }


def cases(
    p: DA.Panel, weeks: list[dict], outs: dict[str, list[dict]]
) -> dict[str, Any]:
    """첫 평가 가능한 주(MAIN · 표본의 평가 가능 짝 수로 결과 전에 정해짐)의 짝 전부 + 첫 평가 가능 쌍 경로."""
    name = P.BASE_VARIANT
    k = next(
        (
            n
            for n, w in enumerate(weeks)
            if w["status"] == "OK"
            and w["variants"][name]["counts"]["pairs_evaluable"] > 0
        ),
        None,
    )
    if k is None:
        return {"week": None, "pairs": [], "first_pair": None}
    w, o = weeks[k], outs[name][k]
    pos = {d: n for n, d in enumerate(p.axis)}
    ci = {c: j for j, c in enumerate(p.codes)}
    i, ip = pos[w["signal"]], pos[w["prev"]]
    rows = []
    for pr, r in zip(w["variants"][name]["pairs"], o["pairs"]):
        rows.append(
            {
                "turn": pr["turn"],
                "turn_name": str(p.name[ci[pr["turn"][0]], i]),
                "persist": pr["persist"],
                "persist_name": str(p.name[ci[pr["persist"][0]], i]),
                "diff": pr["diff"],
                "hold": pr["hold"],
                "d20": r,
            }
        )
    first = next((n for n, pr in enumerate(rows) if pr["hold"] is None), None)
    fp = None
    if first is not None:
        s, sp = pos[w["window"][0]], pos[w["window_prev"][0]]
        pr = rows[first]
        fp = {
            "order": first,
            "turn": _detail(p, ci[pr["turn"][0]], i, ip, s, sp),
            "persist": _detail(p, ci[pr["persist"][0]], i, ip, s, sp),
            "bench": {
                "code": P.BENCH,
                "window": [_point(p, ci[P.BENCH], s), _point(p, ci[P.BENCH], i)],
                "window_prev": [_point(p, ci[P.BENCH], sp), _point(p, ci[P.BENCH], ip)],
            },
            "d20": rows[first]["d20"],
        }
    return {
        "week": w["signal"],
        "prev": w["prev"],
        "window": w["window"],
        "window_prev": w["window_prev"],
        "d20_days": w["d20_days"],
        "week_value": o["value"],
        "pairs": rows,
        "first_pair": fp,
    }


def first_page(
    st: dict[str, dict], judg: dict[str, dict], counts: dict[str, Any]
) -> dict[str, Any]:
    """결과 첫 장(AC3) — 답 · 적용 대상 · 두 변형 나란히 · 방향 차이 표시 · 기준 묶음 제외 · 한계 · 가격 기준."""
    base = judg[P.BASE_VARIANT]["code"]
    dirs = {v: direction(st[v]) for v in P.VARIANTS}
    same = len(set(dirs.values())) == 1
    side = {
        v: {
            "name": P.VARIANT_NAMES[v],
            "weeks": st[v]["weeks"],
            "pairs": st[v]["pairs"],
            "overall": st[v]["overall"],
            "lo": st[v]["bootstrap"]["lo"],
            "hi": st[v]["bootstrap"]["hi"],
            "verdict": judg[v]["name"],
            "direction": None if dirs[v] is None else P.DIRECTION[dirs[v]],
        }
        for v in P.VARIANTS
    }
    bg = counts["variants"][P.BASE_VARIANT]["bench_group"]
    return {
        "verdict": judg[P.BASE_VARIANT]["name"],
        "answer": P.ANSWERS[base],
        "scope": P.SCOPE,
        "diff_note": P.DIFF_NOTE,
        "variants": side,
        "direction_same": same,
        "direction_note": (
            None
            if same
            else "두 분류 변형의 결과 방향이 다름 — 공식 판정은 MAIN(공식 일치 + 명칭 추정)"
        ),
        "bench_excluded": bg,
        "limits": list(P.LIMITS),
        "price_note": P.PRICE_NOTE,
    }


def compute(
    p: DA.Panel, weeks: list[dict], counts: dict[str, Any], n_subs: int
) -> dict[str, Any]:
    outs = OC.evaluate(p, weeks)
    st = {v: stats(outs[v], n_subs) for v in P.VARIANTS}
    judg = {v: verdict(st[v]) for v in P.VARIANTS}
    return {
        "outcomes": outs,
        "stats": st,
        "judgment": judg,
        "first_page": first_page(st, judg, counts),
        "cases": cases(p, weeks, outs),
    }
