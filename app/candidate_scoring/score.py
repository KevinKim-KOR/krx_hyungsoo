"""두 범위 · 점수 항목 · 두 식의 선정 — 봉인 자료(회고) · PC 시세 DB(이번 주)가 함께 쓰는 한 곳(PLAN V1 §0-2).

```text
순위 백분위   1 − (순위 − 1) ÷ (그날 전체 후보 수 − 1) · 수 < 2 = 미확인(None)
범위          high = 1개월 순위 위 30 · small = 1개월 > 0 이고 양수 중앙값 이하(같은 값 포함)
공통 후보군   지금 · 1 · 2 · 4주 전 순위 백분위가 모두 있는 ETF(범위 ∩ 공통 = 비교 가능)
항목          month = 비교 가능 안 1개월 백분위 · rank_up(k) = (지금 − k주 전 순위 백분위)의 비교 가능 안 백분위
              (백분위 = 같은 값 평균 순위 · 높을수록 1 · 하나뿐이면 0.5)
식            기존 = 1개월 내림차순 · 종목코드 · 실험 = Σ 가중치 × 항목 내림차순 · 1개월 · 종목코드 · 위 3
정확한 계산   순위 백분위 · 개선 · 항목 백분위 · 가중 합계 · 중앙값 비교 = 분수(Fraction) — 같은 값이 소수 꼬리로
              갈리지 않게(반박 검토 치명 1) · 기록에는 분수를 소수로 바꾼 값(`num`)만 남긴다
```

항목은 `ITEMS` 에 이름 → 계산 함수로 등록한다 — 새 항목 = 함수 하나 + 등록 한 줄(ASSUMPTIONS Q1 측정 기회).
"""

from __future__ import annotations

import statistics
from bisect import bisect_left, bisect_right
from fractions import Fraction
from typing import Any, Callable, Mapping, Optional, Sequence

from app.candidate_scoring.protocol import LAGS, N_PICK, TOP_N, combo_of

Comp = Mapping[
    str, Mapping[str, Any]
]  # 종목코드 → {"ret", "rank", "imp": {k: 순위 백분위 변화(분수)}}


def num(x: Any) -> Any:
    """기록용 — 분수를 소수로(나머지는 그대로)."""
    return float(x) if isinstance(x, Fraction) else x


def rank_pct(rank: Optional[int], n: Optional[int]) -> Optional[Fraction]:
    if rank is None or n is None or n < 2 or not 1 <= rank <= n:
        return None
    return 1 - Fraction(rank - 1, n - 1)


def within_pct(values: Mapping[str, Any]) -> dict[str, Fraction]:
    """비교 가능 안 백분위(같은 값 = 평균 순위 · 높을수록 1 · 하나뿐 = 1/2) — 정확한 분수."""
    vals = sorted(values.values())
    n = len(vals)
    out = {}
    for code, v in values.items():
        less = bisect_left(vals, v)
        eq = bisect_right(vals, v) - less
        out[code] = Fraction(1, 2) if n == 1 else (less + Fraction(eq - 1, 2)) / (n - 1)
    return out


def _month(comp: Comp, _param: Any) -> dict[str, Fraction]:
    return within_pct({c: v["ret"] for c, v in comp.items()})


def _rank_up(comp: Comp, k: int) -> dict[str, Fraction]:
    return within_pct({c: v["imp"][k] for c, v in comp.items()})


ITEMS: dict[str, Callable[[Comp, Any], dict[str, Fraction]]] = {
    "month": _month,
    "rank_up": _rank_up,
}


def terms_of(w: float, k: int) -> list[tuple[str, Fraction, Any]]:
    """실험식 = (1 − w) × month + w × rank_up(k) — 가중치도 정확한 분수(0.25 · 0.5 · 0.75)."""
    fw = Fraction(w)
    return [("month", 1 - fw, None), ("rank_up", fw, k)]


def scores(
    comp: Comp, terms: Sequence[tuple[str, Any, Any]]
) -> dict[str, dict[str, Any]]:
    """항목별 점수 · 합계(항목 점수는 같은 비교 가능 집합 안 백분위 · 분수)."""
    parts = {(name, param): ITEMS[name](comp, param) for name, _w, param in terms}
    out: dict[str, dict[str, Any]] = {}
    for code in comp:
        each = {
            f"{name}" if param is None else f"{name}_{param}": parts[(name, param)][
                code
            ]
            for name, _w, param in terms
        }
        total = sum(
            (Fraction(w) * parts[(name, param)][code] for name, w, param in terms),
            Fraction(0),
        )
        out[code] = {"items": each, "total": total}
    return out


def view(sc: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """점수 기록용(소수)."""
    return {
        c: {
            "items": {k: num(v) for k, v in s["items"].items()},
            "total": num(s["total"]),
        }
        for c, s in sc.items()
    }


def pick_base(comp: Comp) -> list[str]:
    return [
        c for c, _ in sorted(comp.items(), key=lambda x: (-x[1]["ret"], x[0]))[:N_PICK]
    ]


def order_exp(comp: Comp, sc: Mapping[str, Mapping[str, Any]]) -> list[str]:
    return [
        c for c in sorted(comp, key=lambda c: (-sc[c]["total"], -comp[c]["ret"], c))
    ]


def pick_exp(comp: Comp, w: float, k: int) -> list[str]:
    return order_exp(comp, scores(comp, terms_of(w, k)))[:N_PICK]


def median_positive(rets: Sequence[float]) -> Optional[Fraction]:
    """양수 1개월의 중앙값 — 정확한 분수(짝수 개 = 가운데 두 값의 정확한 평균)."""
    pos = [Fraction(r) for r in rets if r > 0]
    return statistics.median(pos) if pos else None


def ranges(pop: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """전체 후보 P(1개월 순위순 · {code, ret}) → 두 범위의 종목코드(P 순서) · 양수 수 · 중앙값."""
    rets = [p["ret"] for p in pop]
    med = median_positive(rets)
    small = [
        p["code"]
        for p in pop
        if med is not None and 0 < p["ret"] and Fraction(p["ret"]) <= med
    ]
    high = [p["code"] for p in pop[:TOP_N]]
    return {
        "high": high,
        "small": small,
        "n_positive": sum(1 for r in rets if r > 0),
        "median_positive": num(med),
        "overlap": len(set(high) & set(small)),
        "high_has_negative": any(p["ret"] <= 0 for p in pop[:TOP_N]),
    }


def comparable(
    codes: Sequence[str], cands: Mapping[str, Mapping[str, Any]]
) -> tuple[dict, list]:
    """범위 → (비교 가능 = 세 시차 모두 있는 것, 빠진 [code, 사유])."""
    comp, missing = {}, []
    for c in codes:
        v = cands[c]
        lost = [k for k in LAGS if v["imp"].get(k) is None]
        if lost:
            missing.append([c, f"{'·'.join(str(k) for k in lost)}주 전 순위 미확인"])
        else:
            comp[c] = v
    return comp, missing


def select(comp: Comp, combos: Sequence[str]) -> dict[str, Any]:
    """한 범위 · 한 주 — 기존식 3 · 식마다 실험식 3(비교 가능 < 3 = 선정 부족)."""
    if len(comp) < N_PICK:
        return {"status": "FEW", "base": [], "exp": {}}
    return {
        "status": "OK",
        "base": pick_base(comp),
        "exp": {cid: pick_exp(comp, *combo_of(cid)) for cid in combos},
    }
