"""신호 시점 표본 — 대상 · 대표 · 두 그룹 · 짝 · 평가 가능 여부(PLAN §2 · 판정 Q1 ~ Q3).

```text
읽는 값   신호일 D · 직전 신호일 D′ 의 1개월 창 두 끝(행 · 가격 구간 · 연결 가격) · 그날 이름 · 그날 지수명
          · 이후 20거래일은 행 유무 · 가격 구간 · 연결 종가 유무만(값은 읽지 않음 — D20 은 outcome 이 잠금 뒤)
정확한 값 상대 수익률 = ETF 가격 비 − 069500 가격 비(두 −1 은 지워짐) · 저장 연결 가격의 유리수(Fraction)로 계산해
          부호 · 짝 폭(≤ 1/100) · 정렬을 정한다(판정 Q3 '저장 가격 기준 정확히 1.00%p') · 기록 값 = 가장 가까운 부동소수
변형      MAIN = 공식 일치 + 명칭 추정 · OFFICIAL = 공식 일치만 — 변형마다 대상 · 대표 · 짝을 따로 정한다(판정 Q2)
```
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any, NamedTuple, Optional

import numpy as np

from app.entry_timing import classify as CL
from app.entry_timing import data as DA
from app.entry_timing import protocol as EP
from app.entry_timing.weekly import name_excluded, sub_of
from app.weak_streak import protocol as P

CheckRequired = P.CheckRequired

COMMON_KEYS = ("listed", "ex_name", "ex_not_de", "ex_unknown")
VARIANT_KEYS = (
    "ex_estimated",
    "ex_futures_index",
    "ex_bench_index",
    "ex_no_now",
    "ex_no_prev",
    "valid",
    "valid_official",
    "valid_estimated",
    "reps",
    "reps_official",
    "reps_estimated",
    "now_zero",
    "now_pos",
    "turn",
    "persist",
    "pairs",
    "pairs_estimated",
    "turn_unmatched",
    "persist_unmatched",
    "pairs_evaluable",
) + tuple("hold_" + k for k in P.HOLD)


class Rep(NamedTuple):
    code: str
    j: int
    label: str
    index: str
    now: Fraction  # 이번 주 상대 수익률(정확한 값)
    prev: Fraction  # 직전 주 상대 수익률(정확한 값)


@dataclass
class Ctx:
    """한 봉인 행렬 · 기본정보 사전 · 지수명 분류 기억(같은 판 안에서만)."""

    panel: DA.Panel
    dictionary: dict
    subs: tuple
    bj: int = -1
    labels: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if P.BENCH not in self.panel.codes:
            raise CheckRequired(f"기준 {P.BENCH} 가 자료에 없음")
        self.bj = self.panel.codes.index(P.BENCH)

    def label(self, index: str) -> tuple[str, str]:
        if index not in self.labels:
            self.labels[index] = CL.label(index, self.dictionary)
        return self.labels[index]


def signals(axis: list[str], span: tuple) -> list[tuple[int, int]]:
    """범위 안 신호일 위치와 축의 바로 앞 신호일 위치 — [(i, ip)]."""
    sig = DA.weekly_signals(axis)
    out = []
    for k, i in enumerate(sig):
        if span[0] <= axis[i] <= span[1]:
            if k == 0:
                raise CheckRequired(f"{axis[i]} 의 직전 신호일이 자료 축에 없음")
            out.append((i, sig[k - 1]))
    return out


def ratio(p: DA.Panel, j: int, end: int, start: Optional[int]) -> Optional[Fraction]:
    """연결 가격 비(끝 ÷ 시작) — 두 끝에 행 · 같은 가격 구간 · 유한한 양수일 때만(정확한 값)."""
    if start is None or not (p.has_row[j, end] and p.has_row[j, start]):
        return None
    if p.seg[j, end] != p.seg[j, start]:
        return None
    a, b = float(p.I[j, end]), float(p.I[j, start])
    if not (np.isfinite(a) and np.isfinite(b) and a > 0 and b > 0):
        return None
    return Fraction(a) / Fraction(b)


def hold(p: DA.Panel, j: int, i: int) -> Optional[str]:
    """이후 20거래일 평가 가능 여부(값은 읽지 않음) — 없으면 None · 있으면 보류 사유."""
    if i + P.HORIZON > len(p.axis) - 1:
        return "AXIS_SHORT"
    sl = slice(i + 1, i + P.HORIZON + 1)
    if not p.has_row[j, sl].all():
        return "NO_ROW"
    if (p.seg[j, sl] != p.seg[j, i]).any():
        return "SEG_BREAK"
    if not np.isfinite(p.I[j, sl]).all():
        return "NO_PRICE"
    return None


def sha(obj: Any) -> str:
    return hashlib.sha256(EP.dumps(obj)).hexdigest()


def _f(x: Optional[Fraction]) -> Optional[float]:
    return None if x is None else float(x)


def _side(r: Rep) -> list:
    return [r.code, r.index, float(r.now), float(r.prev), r.label]


def match(turn: list[Rep], persist: list[Rep]) -> list[tuple[Rep, Rep, Fraction]]:
    """|이번 주 차이| ≤ 1/100 후보를 (차이, 전환 코드, 연속 코드) 순으로 — 두 종목 모두 짝이 없을 때만."""
    cand = []
    for t in turn:
        for q in persist:
            d = abs(t.now - q.now)
            if d <= P.BAND:
                cand.append((d, t.code, q.code, t, q))
    cand.sort(key=lambda x: (x[0], x[1], x[2]))
    used: set[str] = set()
    out = []
    for d, tc, qc, t, q in cand:
        if tc in used or qc in used:
            continue
        used.update((tc, qc))
        out.append((t, q, d))
    return out


def variant(
    ctx: Ctx, i: int, de: list[tuple], bidx: str, name: str, future: bool = True
) -> dict[str, Any]:
    """한 분류 변형의 대상 → 대표 → 두 그룹 → 짝 → 평가 가능 여부(future=False 면 보류를 보지 않음)."""
    p = ctx.panel
    cnt = dict.fromkeys(VARIANT_KEYS, 0)
    bench_group: list[str] = []
    bench_valid: list[str] = []
    targets: list[str] = []
    groups: dict[str, list[Rep]] = {}
    for code, j, lab, idx, now, prev in de:
        if not CL.is_domestic_equity(lab, name):
            cnt["ex_estimated"] += 1
            continue
        if "선물" in idx:
            cnt["ex_futures_index"] += 1
            continue
        if idx == bidx:
            cnt["ex_bench_index"] += 1
            bench_group.append(code)
            if now is not None and prev is not None:
                bench_valid.append(code)
            continue
        if now is None:
            cnt["ex_no_now"] += 1
            continue
        if prev is None:
            cnt["ex_no_prev"] += 1
            continue
        cnt["valid"] += 1
        cnt["valid_official" if lab == CL.OFF_DE else "valid_estimated"] += 1
        targets.append(code)
        groups.setdefault(idx, []).append(Rep(code, j, lab, idx, now, prev))
    reps = sorted(
        (min(m, key=lambda r: r.code) for m in groups.values()), key=lambda r: r.code
    )
    cnt["reps"] = len(reps)
    cnt["reps_official"] = sum(1 for r in reps if r.label == CL.OFF_DE)
    cnt["reps_estimated"] = cnt["reps"] - cnt["reps_official"]
    cnt["now_zero"] = sum(1 for r in reps if r.now == 0)
    cnt["now_pos"] = sum(1 for r in reps if r.now > 0)
    turn = [r for r in reps if r.now < 0 and r.prev >= 0]
    persist = [r for r in reps if r.now < 0 and r.prev < 0]
    cnt["turn"], cnt["persist"] = len(turn), len(persist)
    pairs = []
    for t, q, d in match(turn, persist):
        why = None
        if future:
            why = hold(p, t.j, i) or hold(p, q.j, i)
        pairs.append(
            {
                "turn": _side(t),
                "persist": _side(q),
                "turn_seg": int(p.seg[t.j, i]),
                "persist_seg": int(p.seg[q.j, i]),
                "diff": float(d),
                "hold": why,
            }
        )
        if future:
            if why is None:
                cnt["pairs_evaluable"] += 1
            else:
                cnt["hold_" + why] += 1
    cnt["pairs"] = len(pairs)
    cnt["pairs_estimated"] = sum(
        1 for x in pairs if x["turn"][4] != CL.OFF_DE or x["persist"][4] != CL.OFF_DE
    )
    cnt["turn_unmatched"] = cnt["turn"] - cnt["pairs"]
    cnt["persist_unmatched"] = cnt["persist"] - cnt["pairs"]
    return {
        "counts": cnt,
        "bench_group": bench_group,
        "bench_group_rep": min(bench_valid) if bench_valid else None,
        "targets_sha": sha(targets),
        "reps_sha": sha([[r.code, r.index] for r in reps]),
        "turn": [_side(r) for r in turn],
        "persist": [_side(r) for r in persist],
        "pairs": pairs,
    }


def week(ctx: Ctx, i: int, ip: int, future: bool = True) -> dict[str, Any]:
    """한 신호 주(D = 축 i · D′ = 축 ip)의 두 변형 표본(신호일 마감까지의 값 + 이후 행 유무만)."""
    p = ctx.panel
    axis = p.axis
    s = DA.window_start(axis, i, P.LOOKBACK)
    sp = DA.window_start(axis, ip, P.LOOKBACK)
    bn = ratio(p, ctx.bj, i, s)
    bp = ratio(p, ctx.bj, ip, sp)
    bidx = str(p.index_name[ctx.bj, i])
    rec: dict[str, Any] = {
        "signal": axis[i],
        "prev": axis[ip],
        "window": [axis[s] if s is not None else None, axis[i]],
        "window_prev": [axis[sp] if sp is not None else None, axis[ip]],
        "sub": sub_of(axis[i], ctx.subs),
        "d20_days": (
            [axis[i + 1], axis[i + P.HORIZON]]
            if future and i + P.HORIZON <= len(axis) - 1
            else None
        ),
        "bench": {
            "index": bidx,
            "ret_now": _f(None if bn is None else bn - 1),
            "ret_prev": _f(None if bp is None else bp - 1),
        },
    }
    if bn is None or bp is None:
        rec.update(status="BENCH_INVALID", common=None, unknown=None)
        rec["variants"] = {v: None for v in P.VARIANTS}
        return rec
    common = dict.fromkeys(COMMON_KEYS, 0)
    unknown: dict[str, int] = {}
    de = []
    for j, code in enumerate(p.codes):
        if not p.has_row[j, i]:
            continue
        common["listed"] += 1
        if name_excluded(p.name[j, i]):
            common["ex_name"] += 1
            continue
        idx = str(p.index_name[j, i])
        lab, why = ctx.label(idx)
        if lab in (CL.OFF_NOT, CL.EST_NOT):
            common["ex_not_de"] += 1
            continue
        if lab == CL.UNKNOWN:
            common["ex_unknown"] += 1
            unknown[why] = unknown.get(why, 0) + 1
            continue
        now = ratio(p, j, i, s)
        prev = ratio(p, j, ip, sp)
        de.append(
            (
                code,
                j,
                lab,
                idx,
                None if now is None else now - bn,
                None if prev is None else prev - bp,
            )
        )
    rec.update(status="OK", common=common, unknown=unknown)
    rec["variants"] = {v: variant(ctx, i, de, bidx, v, future) for v in P.VARIANTS}
    return rec


def population(ctx: Ctx, span: tuple) -> list[dict[str, Any]]:
    """범위 안 모든 신호 주(시간순)."""
    return [week(ctx, i, ip) for i, ip in signals(ctx.panel.axis, span)]


def pair_list(weeks: list[dict], name: str) -> list[list]:
    """짝 목록 고정값 — [신호일, 약세 전환, 연속 약세, 보류 사유]."""
    out = []
    for w in weeks:
        v = (w.get("variants") or {}).get(name)
        for pr in (v or {}).get("pairs", []):
            out.append([w["signal"], pr["turn"][0], pr["persist"][0], pr["hold"]])
    return out


def denominator(weeks: list[dict], subs: tuple) -> dict[str, Any]:
    """신호 시점 분모(결과 전 고정 · 사전 기대값과 대조)."""
    out: dict[str, Any] = {
        "weeks": len(weeks),
        "weeks_bench_invalid": sum(1 for w in weeks if w["status"] != "OK"),
        "first": weeks[0]["signal"] if weeks else None,
        "last": weeks[-1]["signal"] if weeks else None,
        "common": dict.fromkeys(COMMON_KEYS, 0),
        "unknown": {},
        "variants": {},
        "weeks_sha": sha(weeks),
    }
    ok = [w for w in weeks if w["status"] == "OK"]
    for w in ok:
        for k in COMMON_KEYS:
            out["common"][k] += w["common"][k]
        for k, n in w["unknown"].items():
            out["unknown"][k] = out["unknown"].get(k, 0) + n
    for name in P.VARIANTS:
        tot = dict.fromkeys(VARIANT_KEYS, 0)
        for w in ok:
            for k in VARIANT_KEYS:
                tot[k] += w["variants"][name]["counts"][k]
        ev = [w for w in ok if w["variants"][name]["counts"]["pairs_evaluable"] > 0]
        excl = [w for w in ok if w["variants"][name]["bench_group"]]
        other = [
            w
            for w in ok
            if w["variants"][name]["bench_group_rep"] not in (None, P.BENCH)
        ]
        first = ev[0] if ev else None
        out["variants"][name] = {
            "totals": tot,
            "weeks_with_pair": sum(
                1 for w in ok if w["variants"][name]["counts"]["pairs"] > 0
            ),
            "weeks_evaluable": len(ev),
            "subs": [
                {
                    "weeks": sum(1 for w in weeks if w["sub"] == k),
                    "weeks_evaluable": sum(1 for w in ev if w["sub"] == k),
                    "pairs_evaluable": sum(
                        w["variants"][name]["counts"]["pairs_evaluable"]
                        for w in ev
                        if w["sub"] == k
                    ),
                }
                for k in range(len(subs))
            ],
            "bench_group": {
                "excluded": tot["ex_bench_index"],
                "weeks": len(excl),
                "weeks_rep_not_bench": len(other),
                "first_week_rep_not_bench": other[0]["signal"] if other else None,
                "reps_not_bench": sorted(
                    {w["variants"][name]["bench_group_rep"] for w in other}
                ),
            },
            "first_week": first["signal"] if first else None,
            "first_pairs": (
                [
                    [pr["turn"][0], pr["persist"][0], pr["hold"]]
                    for pr in first["variants"][name]["pairs"]
                ]
                if first
                else []
            ),
            "pairs_sha": sha(pair_list(weeks, name)),
        }
    return out
