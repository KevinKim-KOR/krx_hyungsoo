"""두 묶음 평가 — 비용 후 수익 · 원금 대비 하락폭 · 주 비교 · 교체(PLAN §3-3 · §3-4 · 판정 M7 ~ M9).

```text
묶음     POC7-03 `study.basket` 그대로(세 자리 · 같은 원금 · 편입 · 청산 상태 · 기본 / 대안 결측 · 비용)
하락폭   자리 가치(편입 비용 포함): 보유 중 종가 e1 ~ e2 − 1 = I[t] ÷ O*[e1] ÷ (1 + c)
         마지막 = X(1 − c) ÷ (O*[e1](1 + c))(X = 청산 시가 · 대안 참고 평가액) · 현금 자리 = 1
         묶음 = 세 자리 평균 · 하락폭 = max(0, 1 − 가장 낮은 값) · 보유 중 종가가 빠지면 확인 불가(None)
         `study._path` 를 부르지 않는다(편입 시가 점 1.0 을 넣지 않음 · PLAN §2-3)
주       상태 OK = 공통 유효(두 묶음 수익 · 하락폭 모두) · RET_ONLY = 수익만(dd_gaps = 자리 · 첫 공백 날짜 · 사유)
         · INVALID = 수익 미산출 · FEW
         d = 변동성 반영 − 기존식 · g = 기존식 하락폭 − 변동성 반영 하락폭 · 같은 종목 집합 = 둘 다 0
교체     바로 앞 신호 주(그 범위 선정 OK)의 목록에서 빠진 종목 수 · 주 상태 OK 아님 = 연결 끊김(POC7-05)
```
"""

from __future__ import annotations

import math
from typing import Any, Optional, Sequence

from app.candidate_compare import population as PO
from app.candidate_compare import rules as RU
from app.candidate_compare import study as CS
from app.candidate_volatility.protocol import KEYS, RANGES


def _pos(data: PO.Data, w: dict[str, Any]) -> tuple[int, int]:
    pos = {d: i for i, d in enumerate(data.axis)}
    return pos[w["entry"]], pos[w["exit"]]


def slot_path(
    data: PO.Data, s: dict[str, Any], e1: int, e2: int, cost: float
) -> Optional[list[float]]:
    """한 자리의 시점별 가치(보유 중 종가 5개 + 마지막) · 현금 = 1 · 값이 빠지면 None."""
    n = e2 - e1 + 1
    if s.get("value") == "CASH":
        return [1.0] * n
    if s.get("entry_px") is None or s.get("exit_px") is None:
        return None
    p = data.panel
    j = p.ci[s["code"]]
    seg = p.seg[j, e1]
    o1 = float(s["entry_px"])
    out = []
    for t in range(e1, e2):
        v = float(p.I[j, t])
        if not (p.has_row[j, t] and p.seg[j, t] == seg and math.isfinite(v)):
            return None
        out.append(v / o1 / (1.0 + cost))
    out.append(float(s["exit_px"]) * (1.0 - cost) / (o1 * (1.0 + cost)))
    return out


def gap(data: PO.Data, s: dict[str, Any], e1: int, e2: int) -> Optional[list]:
    """체결한 자리의 첫 보유 중 종가 공백 [날짜, 사유] — NO_ROW · SEG_BREAK · NO_CLOSE · 없으면 None."""
    if s.get("value") == "CASH" or s.get("entry_px") is None:
        return None
    p = data.panel
    j = p.ci[s["code"]]
    for t in range(e1, e2):
        if not p.has_row[j, t]:
            return [p.axis[t], "NO_ROW"]
        if p.seg[j, t] != p.seg[j, e1]:
            return [p.axis[t], "SEG_BREAK"]
        if not math.isfinite(float(p.I[j, t])):
            return [p.axis[t], "NO_CLOSE"]
    return None


def drawdown(
    data: PO.Data, slots: Sequence[dict[str, Any]], e1: int, e2: int, cost: float
) -> tuple[Optional[float], Optional[list[float]]]:
    """(하락폭, 묶음 가치 경로) — 한 자리라도 경로가 빠지면 (None, None)."""
    paths = [slot_path(data, s, e1, e2, cost) for s in slots]
    if not paths or any(pt is None for pt in paths):
        return None, None
    agg = [sum(pt[t] for pt in paths) / len(paths) for t in range(e2 - e1 + 1)]
    return max(0.0, 1.0 - min(agg)), agg


def cash_count(slots: Sequence[dict[str, Any]]) -> int:
    return sum(1 for s in slots if s.get("value") == "CASH")


def pair(
    data: PO.Data,
    w: dict[str, Any],
    r: str,
    cost: float,
    alt: bool,
    paths: bool = False,
) -> dict[str, Any]:
    """한 주 · 한 범위 · 한 결측 처리 — 두 묶음 수익 · 하락폭 · d · g · KODEX 200."""
    rg = w["ranges"][r]
    if rg["status"] != "OK":
        return {"status": rg["status"]}
    e1, e2 = _pos(data, w)
    base, vol = rg["base"], rg["vol"]["picks"]
    a = CS.basket(data, base, e1, e2, cost, alt)
    b = CS.basket(data, vol, e1, e2, cost, alt)
    same = set(base) == set(vol)
    out: dict[str, Any] = {
        "status": "INVALID",
        "same": same,
        "slots_base": a["slots"],
        "slots_vol": b["slots"],
        "ret_base": None,
        "ret_vol": None,
        "d": None,
        "dd_base": None,
        "dd_vol": None,
        "g": None,
    }
    if a["ret"] is None or b["ret"] is None:
        return out
    dda, pa = drawdown(data, a["slots"], e1, e2, cost)
    ddb, pb = drawdown(data, b["slots"], e1, e2, cost)
    out.update(
        status="OK" if dda is not None and ddb is not None else "RET_ONLY",
        ret_base=a["ret"],
        ret_vol=b["ret"],
        d=0.0 if same else b["ret"] - a["ret"],
        dd_base=dda,
        dd_vol=ddb,
        g=(0.0 if same else dda - ddb) if dda is not None and ddb is not None else None,
        cash_base=cash_count(a["slots"]),
        cash_vol=cash_count(b["slots"]),
        kodex=CS.kodex(data, e1, e2, cost),
    )
    if out["status"] == "RET_ONLY":  # 하락폭 확인 불가 사유(판정 §2-1 · PLAN §3-5)
        out["dd_gaps"] = [
            [side, sl["code"], *got]
            for side, bk in (("base", a), ("vol", b))
            for sl in bk["slots"]
            if (got := gap(data, sl, e1, e2)) is not None
        ]
    if paths:
        out.update(path_base=pa, path_vol=pb)
    return out


def evaluate(
    data: PO.Data, weeks: Sequence[dict[str, Any]], span: str
) -> list[dict[str, Any]]:
    """한 구간의 모든 주 — 범위마다 네 결측 처리 · 비용(KEYS) · 교체."""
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
            rows.append(row)
            continue
        for r in RANGES:
            rg = w["ranges"][r]
            got: dict[str, Any] = {
                key: pair(data, w, r, cost, alt) for key, (cost, alt) in KEYS.items()
            }
            last = prev[r]
            tb = tv = None
            if rg["status"] == "OK" and last is not None:
                tb = RU.changed_count(rg["base"], last["base"])
                tv = RU.changed_count(rg["vol"]["picks"], last["vol"]["picks"])
            prev[r] = rg if rg["status"] == "OK" else None
            row["ranges"][r] = {
                "status": rg["status"],
                "changed": rg["vol"]["changed"] if rg["status"] == "OK" else None,
                "turn_base": tb,
                "turn_vol": tv,
                **got,
            }
        rows.append(row)
    return rows
