"""POC8-07 실행 쪽 순서 — 사전 집계(손익 전) → 집계 · 판정 → 손검산 주 · POC7-05 대조(PLAN §2 · §3 · §6).

```text
pre      주별 근거표 · J 뒤 지움 분류 · POC7-05 기록 재현 · POC8-06 분류 수 대조 → §2 사전 집계(값 없음)
compute  summary.result(집계 · 판정 · 상황 차이) + 손검산 주(AC2) + POC7-05 요약 대조 값 + 빠진 주
```
"""

from __future__ import annotations

from collections import Counter
from fractions import Fraction
from typing import Any, Optional

from app.candidate_compare import study as CS
from app.candidate_compare.protocol import COST
from app.drawdown_selection import protocol as P
from app.drawdown_selection import summary as SM
from app.drawdown_selection import weeks as W

CheckRequired = P.CheckRequired
RECON = ("scheduled", "valid", "invalid", "mean_base", "mean_exp", "delta", "kodex")


def _md(x: dict, r: str, m: str) -> dict:
    return x["ranges"][r]["modes"][m]


def _common(x: dict, r: str, m: str) -> bool:
    return _md(x, r, m)["d"] is not None and _md(x, r, m)["kodex"] is not None


def _dd_common(x: dict, r: str) -> bool:
    dd = x["ranges"][r]["dd"]
    return _common(x, r, "base") and dd is not None and None not in dd.values()


def counts(tab: list[dict], extra: dict, mask: int, repro: dict) -> dict[str, Any]:
    """§2 사전 집계 — 날짜 · 분류 · 칸 유무 · 분모 · 묶음만(수익 · 낙폭 값 없음)."""
    s = extra["sample"]
    sc = Counter(x["situ"] for x in tab)
    out: dict[str, Any] = {
        "weeks": len(tab),
        "periods": {p: sum(x["period"] == p for x in tab) for p in P.PERIODS},
        "situ": {k: sc.get(k, 0) for k in P.SITU_ALL},
        "situ_by_period": {
            k: {
                p: sum(x["situ"] == k and x["period"] == p for x in tab)
                for p in P.PERIODS
            }
            for k in P.SITU_ALL
        },
        "mask_changed": mask,
        "p806_situ": {k: Counter(s.situ).get(k, 0) for k in ("check", "out", *P.SITS)},
        "axis": {"days": len(s.dates), "first": s.dates[0], "last": s.dates[-1]},
        "denominators": {},
    }
    for r in P.RANGES:
        out["denominators"][r] = {}
        for g in P.GROUPS:
            xs = [x for x in tab if x["situ"] == g]
            out["denominators"][r][g] = {
                "sched": len(xs),
                "common": {m: sum(_common(x, r, m) for x in xs) for m in P.MODES},
                "dd": sum(_dd_common(x, r) for x in xs),
                "unknown_base": [
                    sum(
                        _md(x, r, "base")["unknown"][sel] for x in xs for sel in P.SELS
                    ),
                    sum(_md(x, r, "base")["slots"][sel] for x in xs for sel in P.SELS),
                ],
                "cash_base": sum(
                    _md(x, r, "base")["cash"][sel] for x in xs for sel in P.SELS
                ),
                "same": sum(x["ranges"][r]["same"] is True for x in xs),
            }
    out["invalid_small_base"] = [
        x["j"] for x in tab if _md(x, "small", "base")["status"] == "INVALID"
    ]
    out["cash_high_base"] = [
        x["j"]
        for x in tab
        if any(_md(x, "high", "base")["cash"][sel] for sel in P.SELS)
    ]
    out["runs"] = extra["runs"]
    cls = sorted({x["cl"] for x in tab if x["cl"] is not None})
    rows = []
    for c in cls:
        xs = [x for x in tab if x["cl"] == c]
        per = sorted({x["period"] for x in xs})
        rows.append(
            {
                "id": c,
                **{k: sum(x["situ"] == k for x in xs) for k in P.SITS},
                "period": per[0] if len(per) == 1 else "AB",
            }
        )
    out["clusters"] = rows
    cbs = {}
    for k in P.SITS:
        com = [x for x in tab if x["situ"] == k and _common(x, "high", "base")]
        per: dict[str, set] = {}
        for x in com:
            per.setdefault(x["cl"], set()).add(x["period"])
        one = [v for v in per.values() if len(v) == 1]
        cbs[k] = {"all": len(per), **{p: sum(v == {p} for v in one) for p in P.PERIODS}}
        cbs[k]["cross"] = len(per) - len(one)
    out["clusters_by_situ"] = cbs
    dd = sorted(
        x["j"] for x in tab if x["situ"] in P.SITS and _common(x, "high", "base")
    )
    diff = {
        r: next(
            (
                x["j"]
                for x in tab
                if x["situ"] in P.SITS
                and _common(x, r, "base")
                and x["ranges"][r]["same"] is False
            ),
            None,
        )
        for r in P.RANGES
    }
    out["hand"] = {"first_dd": dd[0] if dd else None, "first_diff": diff}
    out["repro_valid"] = repro
    return out


def pre(src: dict) -> tuple[list[dict], dict]:
    """손익 전 — 근거표 · 재현 · 분류 대조 · 사전 집계(PLAN §2 와 같아야 다음으로)."""
    P.check_decided()
    p5 = src["p5"]
    tab, extra = W.table(src)
    mask = W.mask_changed(extra["sample"], p5["weeks"])
    repro = W.reproduce(src["data"], p5["weeks"], p5["rows"], p5["summary"])
    c = counts(tab, extra, mask, repro)
    if c["p806_situ"] != src["p6"]["situ"] or c["axis"] != src["p6"]["axis"]:
        raise CheckRequired("POC8-06 공식 분류 수 · 축이 다시 센 값과 다름")
    return tab, c


# ── 결과(손검산 주 · POC7-05 대조 · 빠진 주) ───────────────────────────────────────────────
def _agg_path(data: Any, codes: list[str], e1: int, e2: int) -> Optional[list[float]]:
    """POC7-03 basket 의 비용 전 경로(세 자리 같은 원금 · 현금 = 1 유지) — 손검산 표시용."""
    p = data.panel
    paths: list[Optional[list[float]]] = []
    for code in codes:
        s = CS.slot(data, code, e1, e2)
        if s["entry"] == CS.ENTRY_CASH:
            paths.append(None)
            continue
        if s["entry"] != CS.ENTRY_OK or s["exit"] != CS.EXIT_OK:
            return None
        j = p.ci[code]
        pt = CS._path(data, j, e1, e2, float(p.O[j, e2]))
        if pt is None:
            return None
        paths.append(pt)
    n = e2 - e1 + 2
    return [
        sum(1.0 if pt is None else pt[t] for pt in paths) / len(paths) for t in range(n)
    ]


def hand(src: dict, tab: list[dict], j: Optional[str]) -> Optional[dict]:
    """손검산 주(AC2) — 분류 입력 · 세 선택 자리 가격 · 비용 후 수익 · 초과수익 · 낙폭 경로."""
    if j is None:
        return None
    data, rows = src["data"], src["p5"]["rows"]
    i = next(n for n, x in enumerate(tab) if x["j"] == j)
    x, row = tab[i], rows[i]
    pa = {d: n for n, d in enumerate(data.axis)}
    e1, e2 = pa[x["d0"]], pa[x["d5"]]
    out: dict[str, Any] = {
        k: x[k] for k in ("j", "d0", "d5", "situ", "cl", "k", "h60", "k5")
    }
    out["x1"] = float(Fraction(x["k"], x["h60"]) - 1)
    out["x2"] = float(Fraction(x["k"], x["k5"]) - 1)
    out["ranges"] = {}
    for r in P.RANGES:
        e = row["ranges"][r]["base"]
        if not _dd_common(x, r):
            out["ranges"][r] = {"note": f"평가 불가 주({e['status']})"}
            continue
        one: dict[str, Any] = {"kodex": e["kodex"], "d": e["d"], "sel": {}}
        kp = _agg_path(data, [P.BENCH], e1, e2)
        if kp is None or W._neg(CS.mdd_size(kp)) != x["ranges"][r]["dd"]["kodex"]:
            raise CheckRequired(
                f"손검산 KODEX 200 경로의 낙폭이 근거표와 다름: {j} {r}"
            )
        one["kodex_path"] = kp
        for sel in P.SELS:
            codes = x["ranges"][r]["codes"][sel]
            path = _agg_path(data, codes, e1, e2)
            mdd = CS.mdd_size(path) if path is not None else None
            if W._neg(mdd) != x["ranges"][r]["dd"][sel]:
                raise CheckRequired(
                    f"손검산 경로의 낙폭이 근거표와 다름: {j} {r} {sel}"
                )
            one["sel"][sel] = {
                "slots": [
                    {k: s.get(k) for k in ("code", "entry_px", "exit_px", "value")}
                    for s in e[f"slots_{sel}"]
                ],
                "ret": e[f"ret_{sel}"],
                "excess": float(Fraction(e[f"ret_{sel}"]) - Fraction(e["kodex"])),
                "path": path,
                "dd": x["ranges"][r]["dd"][sel],
            }
        one["kodex_dd"] = x["ranges"][r]["dd"]["kodex"]
        out["ranges"][r] = one
    out["cost"] = COST
    return out


def missing(tab: list[dict]) -> dict[str, Any]:
    """빠진 주와 사유 — 범위 · 비용 결측 처리별(분류 확인 필요 · 무효 · KODEX 200 없음 · 낙폭 경로 없음)."""
    out: dict[str, Any] = {}
    for r in P.RANGES:
        out[r] = {}
        for m in P.MODES:
            rows = []
            for x in tab:
                e = _md(x, r, m)
                if x["situ"] == "check":
                    rows.append([x["j"], x["situ"], "시장 분류 확인 필요"])
                elif e["d"] is None:
                    rows.append([x["j"], x["situ"], f"묶음 평가 불가({e['status']})"])
                elif e["kodex"] is None:
                    rows.append([x["j"], x["situ"], "KODEX 200 값 없음"])
                elif m == "base" and not _dd_common(x, r):
                    rows.append([x["j"], x["situ"], "낙폭 경로 없음"])
            out[r][m] = rows
    return out


def compute(src: dict, tab: list[dict], c: dict) -> dict[str, Any]:
    res = SM.result(tab)
    res["span"] = {"n": len(tab), "first": tab[0]["j"], "last": tab[-1]["j"]}
    res["counts"] = c
    res["hand"] = hand(src, tab, c["hand"]["first_dd"])
    res["missing"] = missing(tab)
    summ = src["p5"]["summary"]
    res["reconcile"] = {
        r: {m: {k: summ[r][m][k] for k in RECON} for m in P.MODES} for r in P.RANGES
    }
    return res
