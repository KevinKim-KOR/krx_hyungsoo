"""POC8-07 주별 근거표 — 시장 구분 · 하락 묶음 · 기존 기록 재현 · 낙폭 칸(PLAN §2 · §3-1 · 판정 Q1).

```text
상황   POC8-06 sample.classify(J 까지의 코스피 정수) · J 뒤 값을 지운 줄로 다시 분류해 같은지 셈(AC1)
묶음   하락 구간 = classify 의 범위 안 연속일 · 하락 주(예정 294주 중 J 가 범위 안)의 닫힌 창 [J, D5] 이
       닿는 구간을 모두 잇는다(합집합 · 연쇄) · ID = 이어진 구간 중 가장 앞 구간의 첫날
재현   POC7-05 evaluate.pair 를 가격판에서 다시 불러 기록 행(기본 · 대안 · 40bp)과 칸마다 같아야 함 ·
       evaluate.summarize 로 다시 낸 요약 = report.json summary(AC2) · KODEX 200 한 자리 묶음 = kodex
낙폭   POC7-03 study.basket(비용 전 경로 · 대안 아님)의 mdd — 세 선택 · 표시 = 0 − 크기
```
수익 · KODEX 200 값은 POC7-05 기록값을 그대로 쓴다(다시 계산은 같은지 확인용).
"""

from __future__ import annotations

from collections import Counter
from fractions import Fraction
from typing import Any, Optional

from app.candidate_compare import study as CS
from app.candidate_compare.protocol import ALT_COST, COST
from app.candidate_scoring import evaluate as EV
from app.drawdown_entry import protocol as P6
from app.drawdown_entry import sample as SA
from app.drawdown_reentry import signals as SG
from app.drawdown_selection import protocol as P
from app.drawdown_selection import records as RC

CheckRequired = P.CheckRequired


def _neg(x: Optional[float]) -> Optional[float]:
    return None if x is None else 0.0 - x


def _bad(s: dict, mode: str) -> bool:
    """POC7-05 summarize 의 확인 불가 자리(기본 · 40bp = 미확인 · 대안 = 편입 OK · 청산 미확인)."""
    if mode == "alt":
        return s["entry"] == CS.ENTRY_OK and s["exit"] == CS.EXIT_UNKNOWN
    return CS.unknown(s)


def mask_changed(s: SA.Sample, weeks: list[dict]) -> int:
    """J 뒤 코스피 값을 지운 줄로 다시 분류해 바뀐 주 수(0 이어야 함 · AC1)."""
    pos = {d: i for i, d in enumerate(s.dates)}
    n = 0
    for w in weeks:
        t = pos[w["signal"]]
        k = s.k[: t + 1]
        h, dfn = SG.peaks(k, P6.PEAK_DAYS), SG.defense(k, P6.PEAK_DAYS)
        n += SA._situ(k, h, dfn, t) != s.situ[t]
    return n


def link(s: SA.Sample, weeks: list[dict]) -> tuple[dict[str, str], dict[str, int]]:
    """하락 주 J → 묶음 ID · 하락 구간 수(축 전체 · 2021 년 이후 · J 를 포함한 구간)."""
    pos = {d: i for i, d in enumerate(s.dates)}
    run_of = {u: i for i, (a, b) in enumerate(s.runs) for u in range(a, b + 1)}
    parent = list(range(len(s.runs)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    dd = []
    for w in weeks:
        t = pos[w["signal"]]
        if s.situ[t] not in P.SITS:
            continue
        t5 = pos.get(w["exit"])
        if t5 is None or t5 < t:
            raise CheckRequired(f"하락 주의 D5 가 코스피 축에 없음: {w['signal']}")
        dd.append((w["signal"], t))
        for u in range(t, t5 + 1):
            if u in run_of:
                a, b = find(run_of[t]), find(run_of[u])
                if a != b:
                    parent[max(a, b)] = min(a, b)
    cl = {j: s.dates[s.runs[find(run_of[t])][0]] for j, t in dd}
    runs = {
        "axis": len(s.runs),
        "since_2021": sum(s.dates[b] >= P.SINCE for _a, b in s.runs),
        "with_j": len({run_of[t] for _j, t in dd}),
    }
    return cl, runs


def reproduce(data: Any, weeks: list[dict], rows: list[dict], summary: dict) -> dict:
    """POC7-05 기록 행 · 요약을 기존 함수로 다시 내 같은지(정확히 · 칸마다) — 다르면 확인 필요."""
    pa = {d: i for i, d in enumerate(data.axis)}
    bad: list[str] = []
    valid = {r: Counter() for r in P.RANGES}
    for w, row in zip(weeks, rows):
        e1, e2 = pa[w["entry"]], pa[w["exit"]]
        for r in P.RANGES:
            cache: dict = {}
            for m, (cost, alt) in EV.KEYS.items():
                got = RC.norm(EV.pair(data, w, r, P.CID, cost, alt, cache))
                if got != row["ranges"][r][m]:
                    bad.append(f"{w['signal']} {r} {m}")
                valid[r][m] += got["d"] is not None
        for cost in (COST, ALT_COST):
            one = CS.basket(data, [P.BENCH], e1, e2, cost, False)["ret"]
            if one != CS.kodex(data, e1, e2, cost):
                bad.append(f"{w['signal']} KODEX 200 한 자리 묶음 ≠ kodex({cost})")
    for r in P.RANGES:
        for m in EV.KEYS:
            if RC.norm(EV.summarize(rows, r, m)) != summary.get(r, {}).get(m):
                bad.append(f"요약 {r} {m}")
    if bad:
        raise CheckRequired(f"POC7-05 기록 재현 불일치 {len(bad)}곳: {bad[:6]}")
    return {r: {m: valid[r][m] for m in EV.KEYS} for r in P.RANGES}


def _mode(e: dict, mode: str) -> dict[str, Any]:
    slots = {sel: e.get(f"slots_{sel}", []) for sel in P.SELS}
    counted = e["status"] in ("OK", "INVALID")
    ret, kx = {sel: e[f"ret_{sel}"] for sel in P.SELS}, e.get("kodex")
    return {
        "status": e["status"],
        "ret": ret,
        "kodex": kx,
        "ex": {  # 초과수익 = 묶음 − KODEX 200(비용 후 · 정확값)
            sel: (
                None
                if ret[sel] is None or kx is None
                else Fraction(ret[sel]) - Fraction(kx)
            )
            for sel in P.SELS
        },
        "d": e["d"],
        "unknown": {
            sel: sum(_bad(x, mode) for x in slots[sel]) if counted else 0
            for sel in P.SELS
        },
        "slots": {sel: len(slots[sel]) if counted else 0 for sel in P.SELS},
        "cash": {
            sel: sum(x.get("value") == "CASH" for x in slots[sel]) for sel in P.SELS
        },
    }


def table(src: dict) -> tuple[list[dict], dict]:
    """주별 근거표(294주) · 사전 집계에 쓰는 재료(분류 · 묶음 · 재현)."""
    p5, data = src["p5"], src["data"]
    weeks, rows = p5["weeks"], p5["rows"]
    s = SA.classify(src["line"])
    pos = {d: i for i, d in enumerate(s.dates)}
    pa = {d: i for i, d in enumerate(data.axis)}
    if any(w["signal"] not in pos or w["exit"] not in pos for w in weeks):
        raise CheckRequired("예정 주의 J · D5 가 코스피 축에 없음")
    if list(data.axis[pa[s.dates[0]] :]) != list(s.dates):  # noqa: E203
        raise CheckRequired("코스피 축이 가격판 축의 뒷부분과 다름")
    cl, runs = link(s, weeks)
    out = []
    for w, row in zip(weeks, rows):
        t = pos[w["signal"]]
        e1, e2 = pa[w["entry"]], pa[w["exit"]]
        rec: dict[str, Any] = {
            "j": w["signal"],
            "d0": w["entry"],
            "d5": w["exit"],
            "period": P.period(w["signal"]),
            "situ": s.situ[t],
            "k": s.k[t],
            "h60": s.h60[t],
            "k5": s.k[t - P6.WEAK_LAG] if t >= P6.WEAK_LAG else None,
            "cl": cl.get(w["signal"]),
            "ranges": {},
        }
        for r in P.RANGES:
            wr = w["ranges"][r]
            ok = wr["status"] == "OK"
            one: dict[str, Any] = {
                "sel": wr["status"],
                "codes": {"base": wr["base"], "exp": wr["exp"][P.CID]} if ok else None,
                "same": set(wr["base"]) == set(wr["exp"][P.CID]) if ok else None,
                "modes": {m: _mode(row["ranges"][r][m], m) for m in P.MODES},
                "dd": None,
            }
            if ok:
                cs = one["codes"]
                kd = CS.basket(data, [P.BENCH], e1, e2, COST, False)["mdd"]
                one["dd"] = {
                    "kodex": _neg(kd),
                    **{
                        sel: _neg(CS.basket(data, cs[sel], e1, e2, COST, False)["mdd"])
                        for sel in P.SELS
                    },
                }
            rec["ranges"][r] = one
        out.append(rec)
    return out, {"sample": s, "runs": runs}
