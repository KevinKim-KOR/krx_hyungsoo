"""POC8-07 집계 · 판정 — 범위 × 상황 × 비용 · 결측 처리(PLAN §3-2 · §4 · 판정 §2 · §3).

```text
공통 주   두 묶음 수익(d 있음)과 KODEX 200 수익이 모두 있는 주 · 낙폭 공통 = 기본 공통 중 세 경로 모두 있음
초과수익  주마다 묶음 비용 후 수익 − KODEX 200 비용 후 수익(정확 분수 평균 · 출력할 때만 실수)
앞섬     묶음 수익 > KODEX 200(세 종목 평균 기준 주 비율 · POC7-05 자리 단위 base_hit 와 다름)
묶음     그 상황 공통 주가 하나 이상인 하락 묶음 · 묶음 평균 → 동일 가중 평균 · 양수 · 0 · 음수 ·
         최고 · 최저(동률 = 첫날이 이른 묶음) · 두 기간에 공통 주가 있으면 기간 걸침(기간별 수에서 제외)
자료 기준  예정 > 0 · 공통 ≥ 80% · 확인 불가 자리 ≤ 5%(두 식 배정 자리) · 낙폭 공통 ≥ 80%(기본만)
판정     자료 부족 → 추가 효용 미관측 → 상충 / 방어 → 후속 전향 확인 후보(조건 모두) → 회고 설명
```
"""

from __future__ import annotations

from fractions import Fraction
from typing import Any, Optional

from app.drawdown_selection import protocol as P

ZERO = Fraction(0)


def _mean(xs: list) -> Optional[Fraction]:
    return sum((Fraction(x) for x in xs), ZERO) / len(xs) if xs else None


def _pos(x: Optional[Fraction]) -> bool:
    return x is not None and x > 0


def _share(n: int, of: int, lim: tuple) -> bool:
    return of > 0 and n * lim[1] >= of * lim[0]


def _clusters(com: list[dict], r: str, m: str) -> tuple[list, dict]:
    by: dict[str, list[dict]] = {}
    for x in com:
        by.setdefault(x["cl"], []).append(x)
    rows = []
    for cid in sorted(by):
        xs = by[cid]
        rows.append(
            {
                "id": cid,
                "n": len(xs),
                "periods": sorted({x["period"] for x in xs}),
                "excess": {
                    sel: _mean([_ex(x, r, m, sel) for x in xs]) for sel in P.SELS
                },
            }
        )
    one = [c for c in rows if len(c["periods"]) == 1]
    summ: dict[str, Any] = {
        "n": len(rows),
        "cross": len(rows) - len(one),
        **{p: sum(c["periods"] == [p] for c in one) for p in P.PERIODS},
    }
    for key in ("eq", "sign", "best", "worst"):
        summ[key] = {}
    for sel in P.SELS:
        v = [(c["excess"][sel], c["id"], c["n"]) for c in rows]
        summ["eq"][sel] = _mean([x for x, _i, _n in v])
        summ["sign"][sel] = [
            sum(x > 0 for x, _i, _n in v),
            sum(x == 0 for x, _i, _n in v),
            sum(x < 0 for x, _i, _n in v),
        ]
        if v:
            hi = min(v, key=lambda t: (-t[0], t[1]))
            lo = min(v, key=lambda t: (t[0], t[1]))
            summ["best"][sel] = [hi[1], hi[2], hi[0]]
            summ["worst"][sel] = [lo[1], lo[2], lo[0]]
        else:
            summ["best"][sel] = summ["worst"][sel] = None
    return rows, summ


def _md(x: dict, r: str, m: str) -> dict:
    return x["ranges"][r]["modes"][m]


def _ex(x: dict, r: str, m: str, sel: str) -> Fraction:
    e = _md(x, r, m)
    return Fraction(e["ret"][sel]) - Fraction(e["kodex"])


def group(tab: list[dict], r: str, s: str, m: str) -> dict[str, Any]:
    """한 범위 · 상황 · 비용 결측 처리의 모든 집계(정확 분수) — 출력은 plain 으로 실수."""
    sched = [x for x in tab if x["situ"] == s]
    com = [
        x
        for x in sched
        if _md(x, r, m)["d"] is not None and _md(x, r, m)["kodex"] is not None
    ]
    bad = sum(_md(x, r, m)["unknown"][sel] for x in sched for sel in P.SELS)
    tot = sum(_md(x, r, m)["slots"][sel] for x in sched for sel in P.SELS)
    g: dict[str, Any] = {
        "sched": len(sched),
        "common": len(com),
        "unknown": [bad, tot],
        "cash": {sel: sum(_md(x, r, m)["cash"][sel] for x in sched) for sel in P.SELS},
        "idle": {
            sel: _mean([Fraction(_md(x, r, m)["cash"][sel], 3) for x in com])
            for sel in P.SELS
        },
        "mean": {
            "kodex": _mean([_md(x, r, m)["kodex"] for x in com]),
            **{sel: _mean([_md(x, r, m)["ret"][sel] for x in com]) for sel in P.SELS},
        },
        "excess": {sel: _mean([_ex(x, r, m, sel) for x in com]) for sel in P.SELS},
        "d": _mean([_md(x, r, m)["d"] for x in com]),
        "hits": {},
        "pos": {
            "kodex": sum(_md(x, r, m)["kodex"] > 0 for x in com),
            **{sel: sum(_md(x, r, m)["ret"][sel] > 0 for x in com) for sel in P.SELS},
        },
        "period": {},
    }
    for sel in P.SELS:
        v = [_ex(x, r, m, sel) for x in com]
        g["hits"][sel] = [sum(e > 0 for e in v), sum(e == 0 for e in v)]
        g["hits"][sel].append(len(v) - sum(g["hits"][sel]))
    for p in P.PERIODS:
        xs = [x for x in com if x["period"] == p]
        g["period"][p] = {
            "n": len(xs),
            "excess": {sel: _mean([_ex(x, r, m, sel) for x in xs]) for sel in P.SELS},
        }
    g["clusters"], g["cl"] = _clusters(com, r, m) if s in P.SITS else ([], None)
    g["dd"] = None
    gate = {
        "sched": len(sched) > 0,
        "common": _share(len(com), len(sched), P.SHARE_MIN),
        "unknown": tot > 0 and bad * P.UNKNOWN_MAX[1] <= tot * P.UNKNOWN_MAX[0],
    }
    if m == "base":
        dd = [x for x in com if None not in x["ranges"][r]["dd"].values()]
        mean = {
            k: _mean([x["ranges"][r]["dd"][k] for x in dd]) for k in ("kodex", *P.SELS)
        }
        g["dd"] = {
            "n": len(dd),
            "mean": mean,
            "improve": {
                sel: None if not dd else mean[sel] - mean["kodex"] for sel in P.SELS
            },
            "excess": {sel: _mean([_ex(x, r, m, sel) for x in dd]) for sel in P.SELS},
        }
        gate["dd"] = _share(len(dd), len(sched), P.SHARE_MIN)
    gate["ok"] = all(gate.values())
    g["gate"] = gate
    return g


def verdict(gb: dict, ga: dict, g40: dict, sel: str, cls_ok: bool) -> dict[str, Any]:
    """많이 오른 범위의 한 하락 상황 · 한 식 — 순서대로 처음 맞는 판정(정확값 부호)."""
    cl = gb["cl"]
    cl_ok = (
        cl is not None
        and cl["n"] >= P.MIN_CL["all"]
        and all(cl[p] >= P.MIN_CL[p] for p in P.PERIODS)
    )
    out: dict[str, Any] = {
        "data_ok": bool(cls_ok and gb["gate"]["ok"]),
        "cluster_ok": bool(cl_ok),
        "kind": None,
        "conditions": None,
    }
    if not (out["data_ok"] and cl_ok):
        code = "SHORT_DATA"
    else:
        ex, imp = gb["excess"][sel], gb["dd"]["improve"][sel]
        cond = {
            "gain": ex >= Fraction(*P.GAIN_MIN),
            "periods": all(_pos(gb["period"][p]["excess"][sel]) for p in P.PERIODS),
            "eq": _pos(cl["eq"][sel]),
            "majority": 2 * cl["sign"][sel][0] > cl["n"],
            "cost40": bool(g40["gate"]["ok"] and _pos(g40["excess"][sel])),
            "alt": bool(ga["gate"]["ok"] and _pos(ga["excess"][sel])),
            "dd": bool(_pos(gb["dd"]["excess"][sel]) and imp >= 0),
        }
        out["conditions"] = cond
        if ex <= 0 and imp <= 0:
            code = "NOT_OBSERVED"
        elif ex < 0 < imp:
            code, out["kind"] = "TRADEOFF", "defense"
        elif imp < 0 < ex:
            code, out["kind"] = "TRADEOFF", "risk"
        elif ex == 0 and imp > 0:
            code, out["kind"] = "TRADEOFF", "defense_only"
        else:
            code = "CANDIDATE" if all(cond.values()) else "RETRO"
    out.update(code=code, label=P.VERDICTS[code])
    return out


def situ_diff(groups: dict, sel: str) -> dict[str, Any]:
    """같은 식 · 많이 오른 범위 · 기본 20bp — (회복 또는 보합 − 약세) 전체 · 두 기간 · 방향."""
    w, n = groups["weak"]["base"], groups["nonweak"]["base"]

    def sub(a: Optional[Fraction], b: Optional[Fraction]) -> Optional[Fraction]:
        return None if a is None or b is None else a - b

    out: dict[str, Any] = {"all": sub(n["excess"][sel], w["excess"][sel])}
    for p in P.PERIODS:
        out[p] = sub(n["period"][p]["excess"][sel], w["period"][p]["excess"][sel])
    a, b = out["A"], out["B"]
    if a is not None and b is not None and a > 0 and b > 0:
        out["status"] = "up"
    elif a is not None and b is not None and a < 0 and b < 0:
        out["status"] = "down"
    else:
        out["status"] = "unconfirmed"
    return out


def result(tab: list[dict]) -> dict[str, Any]:
    """전체 집계 · 판정 · 상황 차이(분수 그대로 · plain 으로 실수)."""
    groups = {
        r: {s: {m: group(tab, r, s, m) for m in P.MODES} for s in P.GROUPS}
        for r in P.RANGES
    }
    n_cls = sum(x["situ"] != "check" for x in tab)
    cls = {"n": n_cls, "of": len(tab), "ok": _share(n_cls, len(tab), P.SHARE_MIN)}
    hg = groups["high"]
    verdicts = {
        s: {
            sel: verdict(hg[s]["base"], hg[s]["alt"], hg[s]["cost40"], sel, cls["ok"])
            for sel in P.SELS
        }
        for s in P.SITS
    }
    diff = {sel: situ_diff(hg, sel) for sel in P.SELS}
    return {"classified": cls, "groups": groups, "verdicts": verdicts, "diff": diff}


def plain(x: Any) -> Any:
    """분수 → 실수(기록 · 보고용) · 나머지는 그대로."""
    if isinstance(x, Fraction):
        return float(x)
    if isinstance(x, dict):
        return {k: plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [plain(v) for v in x]
    return x
