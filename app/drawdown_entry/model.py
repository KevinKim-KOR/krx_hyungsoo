"""POC8-06 기준선 · L2 로지스틱 회귀 한 벌 · 연도별 시간순 평가 · 표시 조건(PLAN §4-2 · 판정 Q7 · Q8).

```text
학습   같은 상황 유효 J 중 D20 < 시험 연도 첫 거래일 · 기준선 = 학습 행 발생 비율
모델   StandardScaler + LogisticRegression(C=1 · l1_ratio=0 · lbfgs · 1000 · 절편 · 가중 없음)
불가   학습 행 0 · 한쪽 결과만 · 수렴 경고 → 그 연도 그 모델 '예측 없음'
비교   Brier(판단일 평균 · 묶음 같은 비중) · 예측 평균 − 실제 비율 · 세 확률 구간 — 전체 · 확인 A · 확인 B
조건   1 최종 학습 두 결과 · 2 묶음 하한 · 3 예측 없는 날 0 · 4 여섯 비교 모두 모델 < 기준선 · 5 전체 보정 차이 ≤ 10%p
       (화면 때) 6 지금 확률 구간 묶음 ≥ 2 · 보정 차이 ≤ 10%p · 7 지금 입력이 학습 범위 안 · 8 J > 2026-09-21
```
확률은 저장한 표준화 값 · 계수로 이 파일의 prob() 가 계산한다(화면도 같은 식 · scikit-learn 을 부르지 않음).
"""

from __future__ import annotations

import math
import platform
import sys
import warnings
from fractions import Fraction
from typing import Any, Optional, Sequence

from app.drawdown_entry import protocol as P
from app.drawdown_entry.sample import Sample, crosses


def _sk():
    import numpy as np
    import sklearn
    from sklearn.exceptions import ConvergenceWarning
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler

    return np, sklearn, ConvergenceWarning, LogisticRegression, StandardScaler


def env() -> dict[str, str]:
    np, sklearn, *_ = _sk()
    return {
        "python": sys.version.split()[0],
        "numpy": np.__version__,
        "sklearn": sklearn.__version__,
        "machine": platform.machine(),
        "system": platform.system(),
    }


def estimator():
    *_, LR, _SS = _sk()
    m = P.MODEL
    return LR(
        C=m["C"],
        l1_ratio=m["l1_ratio"],
        solver=m["solver"],
        max_iter=m["max_iter"],
        fit_intercept=m["fit_intercept"],
        class_weight=m["class_weight"],
    )


def fit(xs: Sequence[tuple[float, float]], ys: Sequence[int]) -> dict[str, Any]:
    """학습 한 번 — 실패면 ok=False · 사유(행 0 · 한쪽 결과 · 수렴 경고)."""
    n, pos = len(ys), sum(ys)
    if n == 0:
        return {"ok": False, "why": "no_rows", "n": 0, "pos": 0}
    if pos in (0, n):
        return {"ok": False, "why": "one_class", "n": n, "pos": pos}
    np, _sk_mod, CW, _LR, SS = _sk()
    a = np.array(xs, dtype=float)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        sc = SS().fit(a)
        m = estimator().fit(sc.transform(a), np.array(ys, dtype=int))
    if any(issubclass(w.category, CW) for w in caught):
        return {"ok": False, "why": "convergence", "n": n, "pos": pos}
    return {
        "ok": True,
        "n": n,
        "pos": pos,
        "mean": [float(v) for v in sc.mean_],
        "scale": [float(v) for v in sc.scale_],
        "coef": [float(v) for v in m.coef_[0]],
        "intercept": float(m.intercept_[0]),
        "n_iter": int(m.n_iter_[0]),
        "warnings": sorted(
            {f"{w.category.__name__}: {w.message}"[:200] for w in caught}
        ),
    }


def prob(params: dict, x1: float, x2: float) -> float:
    """저장 계수로 확률 — 표준화 → 선형식 → 로지스틱(넘침 없는 꼴)."""
    z = params["intercept"]
    for c, x, mu, sd in zip(params["coef"], (x1, x2), params["mean"], params["scale"]):
        z += c * ((x - mu) / sd)
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


def bin_of(p: float) -> int:
    """세 확률 구간 [0, 1/3) · [1/3, 2/3) · [2/3, 1] — 정확 분수 비교."""
    q = Fraction(p)
    return 0 if q < Fraction(1, 3) else (1 if q < Fraction(2, 3) else 2)


def gap_ok(gap: Optional[float]) -> bool:
    num, den = P.CAL_GAP
    return gap is not None and Fraction(abs(gap)) <= Fraction(num, den)


def _brier(rows: Sequence[dict], key: str) -> float:
    return math.fsum((r[key] - r["y"]) ** 2 for r in rows) / len(rows)


def _brier_cl(rows: Sequence[dict], key: str) -> float:
    by: dict[Any, list[dict]] = {}
    for r in rows:
        by.setdefault(r["cl"], []).append(r)
    return math.fsum(_brier(v, key) for v in by.values()) / len(by)


def _bins(rows: Sequence[dict], key: str) -> list[dict[str, Any]]:
    out = []
    for b in range(3):
        rs = [r for r in rows if bin_of(r[key]) == b]
        if not rs:
            out.append(
                {
                    "n": 0,
                    "clusters": 0,
                    "pos": 0,
                    "mean": None,
                    "rate": None,
                    "gap": None,
                }
            )
            continue
        mean = math.fsum(r[key] for r in rs) / len(rs)
        pos = sum(r["y"] for r in rs)
        rate = pos / len(rs)
        out.append(
            {
                "n": len(rs),
                "clusters": len({r["cl"] for r in rs}),
                "pos": pos,
                "mean": mean,
                "rate": rate,
                "gap": mean - rate,
            }
        )
    return out


def metrics(s: Sample, preds: Sequence[dict], rng: str) -> dict[str, Any]:
    rows = [r for r in preds if rng == "all" or r["period"] == rng]
    cs = {r["cl"] for r in rows}
    if rng != "all":
        cs = {c for c in cs if not crosses(s, c)}
    out: dict[str, Any] = {
        "n": len(rows),
        "clusters": len(cs),
        "pos": sum(r["y"] for r in rows),
    }
    miss = [r for r in rows if r["base"] is None or r["model"] is None]
    out["missing"] = len(miss)
    if not rows or miss:
        return {
            **out,
            "brier": None,
            "brier_cl": None,
            "gap": None,
            "bins": None,
            "base_bins": None,
        }
    rate = out["pos"] / len(rows)
    out["brier"] = {k: _brier(rows, k) for k in ("base", "model")}
    out["brier_cl"] = {k: _brier_cl(rows, k) for k in ("base", "model")}
    out["gap"] = {
        k: math.fsum(r[k] for r in rows) / len(rows) - rate for k in ("base", "model")
    }
    out["bins"] = _bins(rows, "model")
    out["base_bins"] = _bins(rows, "base")
    return out


def evaluate(
    s: Sample, rows: dict[int, dict], wf: dict, sit: str, ev: str
) -> dict[str, Any]:
    """한 상황 · 한 사건 — 연도별 시간순 평가 · 최종 적합 · 표시 조건 1 ~ 5."""
    years: dict[str, Any] = {}
    preds: list[dict] = []
    for y in P.YEARS:
        tr, te = wf[y][sit]["train"], wf[y][sit]["test"]
        ys = [int(rows[t][ev]) for t in tr]
        base = (sum(ys) / len(ys)) if ys else None
        f = fit([(rows[t]["x1"], rows[t]["x2"]) for t in tr], ys)
        years[str(y)] = {
            "train": len(tr),
            "train_pos": sum(ys),
            "train_last_j": s.dates[tr[-1]] if tr else None,
            "test": len(te),
            "status": "no_test" if not te else ("ok" if f["ok"] else f["why"]),
            "base": base,
            "fit": f,
        }
        for t in te:
            r = rows[t]
            p = prob(f, r["x1"], r["x2"]) if f["ok"] else None
            preds.append(
                {
                    "j": r["j"],
                    "y": int(r[ev]),
                    "base": base,
                    "model": p,
                    "cl": r["cl"],
                    "period": r["period"],
                }
            )
    mine = [t for t in sorted(rows) if rows[t]["situ"] == sit]
    final = fit(
        [(rows[t]["x1"], rows[t]["x2"]) for t in mine], [int(rows[t][ev]) for t in mine]
    )
    rng = {k: metrics(s, preds, k) for k in ("all", "A", "B")}
    cond = conditions(final, rng)
    return {
        "years": years,
        "preds": preds,
        "ranges": rng,
        "final": final,
        "train_range": {
            "x1": [min(rows[t]["x1"] for t in mine), max(rows[t]["x1"] for t in mine)],
            "x2": [min(rows[t]["x2"] for t in mine), max(rows[t]["x2"] for t in mine)],
            "first": rows[mine[0]]["j"],
            "last": rows[mine[-1]]["j"],
            "last_label_day": rows[mine[-1]]["d20"],
        },
        "conditions": cond,
        "show": all(c["ok"] for c in cond),
    }


def conditions(final: dict, rng: dict[str, dict]) -> list[dict[str, Any]]:
    """표시 조건 1 ~ 5(연구 때 정해지는 것) — 반올림 전 값으로 판정."""
    al = rng["all"]
    c2 = al["clusters"] >= P.MIN_CL["all"] and all(
        rng[k]["clusters"] >= P.MIN_CL[k] for k in ("A", "B")
    )
    c3 = all(rng[k]["missing"] == 0 for k in ("all", "A", "B")) and al["n"] > 0
    six = []
    for k in ("all", "A", "B") if c3 else ():
        m = rng[k]
        if (
            m["brier"] is not None
        ):  # 그 구간 시험 행 없음 → 비교 빠짐 → 여섯 비교 미충족
            six += [
                m["brier"]["model"] < m["brier"]["base"],
                m["brier_cl"]["model"] < m["brier_cl"]["base"],
            ]
    c4 = c3 and len(six) == 6 and all(six)
    c5 = c3 and gap_ok(al["gap"]["model"])
    return [
        {
            "no": 1,
            "ok": bool(final["ok"]),
            "why": None if final["ok"] else final["why"],
        },
        {"no": 2, "ok": c2, "why": None if c2 else "cluster_short"},
        {"no": 3, "ok": c3, "why": None if c3 else "missing_pred"},
        {"no": 4, "ok": c4, "why": None if c4 else "no_gain", "six": six},
        {"no": 5, "ok": c5, "why": None if c5 else "calibration"},
    ]


def run_all(s: Sample, rows: dict[int, dict], wf: dict) -> dict[str, Any]:
    return {
        sit: {ev: evaluate(s, rows, wf, sit, ev) for ev in P.EVENTS} for sit in P.SITS
    }


def l2_check() -> dict[str, Any]:
    """공식 실행 전 설치본 확인(판정 §4) — 같은 합성 자료에서 C 를 줄이면 계수 크기가 줄고 경고가 없다."""
    np, _sk_mod, _CW, LR, SS = _sk()
    rng = np.random.default_rng(20261216)
    x = rng.normal(size=(400, 2))
    y = (x[:, 0] + 0.5 * x[:, 1] + rng.normal(size=400) > 0).astype(int)
    z = SS().fit_transform(x)
    norms, warned = [], []
    for c in (P.MODEL["C"], P.MODEL["C"] / 100):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            m = LR(C=c, l1_ratio=0.0, solver="lbfgs", max_iter=1000).fit(z, y)
        norms.append(float(np.linalg.norm(m.coef_)))
        warned += [str(w.message)[:200] for w in caught]
    ok = norms[1] < norms[0] and not warned
    return {
        "ok": bool(ok),
        "coef_norm": norms,
        "warnings": warned,
        "C": [P.MODEL["C"], P.MODEL["C"] / 100],
    }
