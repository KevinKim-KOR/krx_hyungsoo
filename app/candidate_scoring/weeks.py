"""봉인 KRX → 신호 주마다 두 범위 · 공통 후보군 · 두 식 선정(선정 뒤 가격은 보지 않는다 · PLAN V1 §0-2).

```text
P(i)      신호일 i 의 전체 후보 — POC7-03 `population.population` 그대로(1개월 순위 · 그날 이름 제외 · 같은 구간)
시차      k주 전 = 신호 목록에서 k 칸 앞 신호일 · 그날 P 의 순위 백분위 · 1 · 2 · 4주 모두 있어야 비교 가능
주        탐색 = 2014 ~ 2020 이면서 평가 끝(e2)이 확인 구간 시작 전 · 확인 = 2021 ~ 2026-08-21
          4주 전 신호가 없는 앞 주 = LAG_SHORT · 평가 끝이 축 밖 = IMMATURE · 탐색 끝 경계 = BOUNDARY
편입      e1 = 신호 다음 거래일 · e2 = e1 + 5 거래일
```
"""

from __future__ import annotations

import math
from typing import Any, Optional, Sequence

from app.candidate_compare import population as PO
from app.candidate_scoring import score as SC
from app.candidate_scoring.protocol import (
    BENCH,
    HOLD_DAYS,
    LAGS,
    LOOKBACK_1M,
    RANGES,
    CheckRequired,
    Config,
    combo_of,
)
from app.entry_timing import data as DA
from app.entry_timing import weekly as WK

ORDER_KEEP = 10  # 주 기록에 남기는 두 식 순서의 앞부분(손 계산 · 화면 이유용)


def populations(
    data: PO.Data, sig: Sequence[int]
) -> dict[int, Optional[dict[str, Any]]]:
    """신호일마다 P — {n, rank: {code: 순위}, list: [{code, ret}](순위순)} · 1개월 창 없음 = None."""
    panel = data.panel
    out: dict[int, Optional[dict[str, Any]]] = {}
    for i in sig:
        s = DA.window_start(panel.axis, i, LOOKBACK_1M)
        if s is None:
            out[i] = None
            continue
        pop = PO.population(panel, i, s, [i])
        out[i] = {
            "n": len(pop),
            "start": s,
            "rank": {p["code"]: p["orig_rank"] for p in pop},
            "list": [{"code": p["code"], "ret": p["ret"]} for p in pop],
        }
    return out


def _change(data: PO.Data, code: str, i0: int, i1: int) -> dict[str, Any]:
    """두 신호일 사이 연결 가격 변화(같은 구간 · 유효 값일 때만) 또는 미확인 사유."""
    p = data.panel
    j = p.ci[code]
    if not (p.has_row[j, i0] and p.has_row[j, i1]):
        return {"value": None, "why": "가격 행 없음"}
    if p.seg[j, i0] != p.seg[j, i1]:
        return {"value": None, "why": "가격 구간 바뀜"}
    a, b = float(p.I[j, i0]), float(p.I[j, i1])
    if not (math.isfinite(a) and math.isfinite(b) and a > 0 and b > 0):
        return {"value": None, "why": "가격 값 없음"}
    return {"value": b / a - 1.0, "why": None}


def _cands(
    pt: dict[str, Any], lag_pops: dict[int, Optional[dict]]
) -> dict[str, dict[str, Any]]:
    n = pt["n"]
    out = {}
    for row in pt["list"]:
        code = row["code"]
        rank = pt["rank"][code]
        now = SC.rank_pct(rank, n)
        imp: dict[int, Optional[float]] = {}
        for k, lp in lag_pops.items():
            then = None if lp is None else SC.rank_pct(lp["rank"].get(code), lp["n"])
            imp[k] = None if now is None or then is None else now - then
        out[code] = {"ret": row["ret"], "rank": rank, "imp": imp}
    return out


def _detail(
    data: PO.Data,
    code: str,
    c: dict[str, Any],
    i: int,
    lag_i: dict[int, int],
    lag_pops: dict,
) -> dict:
    return {
        "rank": c["rank"],
        "ret": c["ret"],
        "lags": {
            str(k): {
                "rank": lag_pops[k]["rank"].get(code) if lag_pops[k] else None,
                "n": lag_pops[k]["n"] if lag_pops[k] else None,
                "imp": SC.num(c["imp"][k]),
                "change": _change(data, code, lag_i[k], i),
            }
            for k in LAGS
        },
    }


def week_record(
    data: PO.Data,
    k: int,
    sig: Sequence[int],
    pops: dict[int, Optional[dict]],
    cfg: Config,
    combos: Sequence[str],
) -> Optional[dict[str, Any]]:
    """신호 k 의 주 기록(기간 밖 = None)."""
    axis = data.panel.axis
    i = sig[k]
    d = axis[i]
    span = WK.span_of(d, cfg.spans)
    if span is None:
        return None
    e1, e2 = i + 1, i + 1 + HOLD_DAYS
    rec: dict[str, Any] = {
        "signal": d,
        "span": span,
        "sub": WK.sub_of(d, cfg.subs) if span == "confirm" else None,
        "entry": axis[e1] if e1 < len(axis) else None,
        "exit": axis[e2] if e2 < len(axis) else None,
    }
    pt = pops.get(i)
    if k < max(LAGS) or pt is None:
        rec.update(status="LAG_SHORT", ranges={})
        return rec
    lag_i = {lag: sig[k - lag] for lag in LAGS}
    lag_pops = {lag: pops.get(j) for lag, j in lag_i.items()}
    rec.update(
        window=[axis[pt["start"]], d],
        n_pop=pt["n"],
        lags={
            str(lag): {
                "date": axis[j],
                "n": lag_pops[lag]["n"] if lag_pops[lag] else None,
            }
            for lag, j in lag_i.items()
        },
    )
    if e2 >= len(axis):
        rec.update(status="IMMATURE", ranges={})
        return rec
    if span == "explore" and axis[e2] >= cfg.confirm_start:
        rec.update(status="BOUNDARY", ranges={})
        return rec
    cands = _cands(pt, lag_pops)
    rg = SC.ranges(pt["list"])
    rec.update(
        status="OK",
        n_positive=rg["n_positive"],
        median_positive=rg["median_positive"],
        overlap=rg["overlap"],
        high_has_negative=rg["high_has_negative"],
        ranges={},
    )
    for r in RANGES:
        comp, missing = SC.comparable(rg[r], cands)
        sel = SC.select(comp, combos)
        out: dict[str, Any] = {
            "n_range": len(rg[r]),
            "n_comp": len(comp),
            "missing": missing,
            **sel,
        }
        if sel["status"] == "OK":
            picks = set(sel["base"]).union(*sel["exp"].values())
            out["picks"] = {
                c: _detail(data, c, comp[c], i, lag_i, lag_pops) for c in sorted(picks)
            }
            out["order_base"] = [
                c
                for c, _ in sorted(comp.items(), key=lambda x: (-x[1]["ret"], x[0]))[
                    :ORDER_KEEP
                ]
            ]
            if len(combos) == 1:
                w, kk = combo_of(combos[0])
                sc = SC.scores(comp, SC.terms_of(w, kk))
                order = SC.order_exp(comp, sc)
                out["order_exp"] = order[:ORDER_KEEP]
                out["scores"] = SC.view(
                    {c: sc[c] for c in sorted(set(order[:ORDER_KEEP]) | picks)}
                )
        rec["ranges"][r] = out
    return rec


def build_weeks(
    data: PO.Data, cfg: Config, combos_by_span: dict[str, Sequence[str]]
) -> list[dict[str, Any]]:
    """기간 안 모든 신호 주 기록(달력 순) — combos_by_span = 기간마다 실험식 목록."""
    panel = data.panel
    if BENCH not in panel.ci:
        raise CheckRequired(f"벤치마크 {BENCH} 행이 없음")
    sig = DA.weekly_signals(panel.axis)
    pops = populations(data, sig)
    out = []
    for k in range(len(sig)):
        span = WK.span_of(panel.axis[sig[k]], cfg.spans)
        if span is None:
            continue
        rec = week_record(data, k, sig, pops, cfg, combos_by_span.get(span, ()))
        if rec is not None:
            out.append(rec)
    return out


def _sel_ok(w: dict[str, Any], r: str) -> bool:
    return w["status"] == "OK" and w["ranges"][r]["status"] == "OK"


def turn_pairs(ws: Sequence[dict[str, Any]], r: str) -> int:
    """교체 분모 — 바로 앞 신호 주와 둘 다 선정 OK 인 주 수(가격 결과와 무관 · 잠금에 남김)."""
    return sum(1 for a, b in zip(ws, ws[1:]) if _sel_ok(a, r) and _sel_ok(b, r))


def counts(weeks: Sequence[dict[str, Any]], spans: dict) -> dict[str, dict[str, Any]]:
    """분모(선정 뒤 가격을 보기 전 수) — 기간 · 범위마다."""
    out: dict[str, dict[str, Any]] = {}
    for span in spans:
        ws = [w for w in weeks if w["span"] == span]
        ok = [w for w in ws if w["status"] == "OK"]
        row: dict[str, Any] = {
            "weeks": len(ws),
            "scheduled": len(ok),
            "lag_short": sum(1 for w in ws if w["status"] == "LAG_SHORT"),
            "immature": sum(1 for w in ws if w["status"] == "IMMATURE"),
            "boundary": sum(1 for w in ws if w["status"] == "BOUNDARY"),
            "overlap_weeks": sum(1 for w in ok if w["overlap"] > 0),
            "high_negative_weeks": sum(1 for w in ok if w["high_has_negative"]),
            "first": ok[0]["signal"] if ok else None,
            "last": ok[-1]["signal"] if ok else None,
        }
        for r in RANGES:
            rs = [w["ranges"][r] for w in ok]
            row[r] = {
                "few_weeks": sum(1 for x in rs if x["status"] == "FEW"),
                "missing": sum(len(x["missing"]) for x in rs),
                "n_range_min": min((x["n_range"] for x in rs), default=None),
                "n_comp_min": min((x["n_comp"] for x in rs), default=None),
                "turn_pairs": turn_pairs(ws, r),
            }
        out[span] = row
    return out


def check_expected(cnt: dict, expected: Optional[dict]) -> None:
    if not expected:
        return
    for span, want in expected.items():
        for key, v in want.items():
            got = cnt.get(span, {}).get(key)
            if got != v:
                raise CheckRequired(
                    f"분모가 기록과 다름: {span}.{key} = {got}(기대 {v})"
                )
