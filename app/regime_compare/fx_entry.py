"""POC8-02 원/달러 흐름에 따른 시장 진입 비교 — POC8-01 공식 결과 행 × POC6-20 `USDKRW_CHG_20` 부호.

```text
입력   POC8-01 공식 정정 실행 rows.json 294행(읽기 전용 · run.json · report.json 해시 연결)
       POC6-19 낮 실행 macro.csv 장기(B) 원/달러 — POC6-20 market_inputs 를 고치지 않고 불러 씀
부호   USDKRW_CHG_20 > 0 상승 · < 0 하락 · == 0 변화 없음 · 값 없음 = 미확보(사유 보존 · 메우지 않음)
Δ      바로 진입 순수익률 − 대기 순수익률(저장된 diff · 비용 다시 빼지 않음)
비교   같은 상황 안 차이 = 하락 평균 Δ − 상승 평균 Δ · 종합 = 전체 기간 가중치 × 차이 합(세 기간 같은 가중치)
행동   상승 주만 한 주 대기 · 나머지 바로 진입 vs 모두 바로 진입
판정   1 자료 부족 → 2 방향 미충족 · 불일치 → 3 행동 근거 없음 → 4 상충 → 5 후속 검토 후보(회고 설명)
```

설계 V1 2026-12-11 · PLAN V1(판정 반영 · 2026-12-11) · 입력 확인 실패(CheckRequired)는 자료 부족으로 바꾸지 않는다.
"""

from __future__ import annotations

import datetime as dt
import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any, Optional

from app.market_context_value import market_inputs as MI
from app.ml_evidence import store
from app.weekly_selection.data import CheckRequired

POC8_01_RUN = Path("state/ml/research/poc8_01/locks/20261209T071329Z_785e87a0/run")
RUN_ID = "20261209T071407Z_51a3474a"
SHA = {
    "rows.json": "8ff6f75991eb25c2f5b35138b3f0ca668558d247aff9c34df7684535acfc6a80",
    "run.json": "6647af2ffcff6bd4e70f42a6f33a5b5fe59e46079c1f7ddb3ecc84d468e05fee",
    "report.json": "25177e29098f952b47e183fb7255facf2ea5a409650f2a6bd1fc7749c5fb00a7",
    "macro.csv": "60be6c20fd453c187995672238e62b155454a15eca762af69a6694d11c7e9ef0",
}
TIE = 1e-12  # 손익 · 낙폭 비교 · 판정의 0 폭(환율 부호의 0 에는 쓰지 않음)
SPLIT = "2024-01-01"  # 판단일 J < SPLIT = 2024 이전
THIN = 5  # 이 주 수 미만 칸 = '표본 적음' 표시만(판정 · 가중치 영향 없음)
REGIMES = ("rebound", "up", "box", "defer")
PERIODS = ("all", "pre2024", "post2024")
NAMES = {
    "rebound": "급락 후 반등",
    "up": "상승 흐름",
    "box": "박스권",
    "defer": "분류 유보",
    "all": "전체(상황 섞임)",
}
# PLAN §2 확정 분모(상승 · 하락 · 변화 없음 · 미확보) — 다르면 입력 확인 필요
EXPECTED = {
    "rebound": {
        "all": (14, 11, 0, 0),
        "pre2024": (8, 5, 0, 0),
        "post2024": (6, 6, 0, 0),
    },
    "up": {
        "all": (47, 55, 0, 0),
        "pre2024": (13, 25, 0, 0),
        "post2024": (34, 30, 0, 0),
    },
    "box": {"all": (28, 9, 0, 0), "pre2024": (14, 7, 0, 0), "post2024": (14, 2, 0, 0)},
    "defer": {
        "all": (97, 33, 0, 0),
        "pre2024": (65, 19, 0, 0),
        "post2024": (32, 14, 0, 0),
    },
}
SIGNS = ("up", "down", "zero", "missing")


def rules() -> dict[str, Any]:
    """성과를 보기 전에 고정한 규칙(실행 설정에 먼저 쓴다)."""
    return {
        "sign": "USDKRW_CHG_20 > 0 상승 · < 0 하락 · == 0 변화 없음 · None 미확보(반올림 없음)",
        "fx": "POC6-20 market_inputs._macro · 마감 J 23:59:59 KST · 관측일 + 2일 00:00(원천 시간대)",
        "delta": "now.ret − wait.ret(저장 diff 와 같아야 함)",
        "within": "하락 평균 Δ − 상승 평균 Δ",
        "weights": "공통 상황 전체 기간 (상승 + 하락) 주 수 / 합 · 세 기간 같은 가중치",
        "tie": TIE,
        "split": SPLIT,
        "thin": THIN,
        "action": "상승 주 = 대기 · 하락 · 변화 없음 = 바로 진입 · 미확보 제외",
        "expected": EXPECTED,
    }


# ── 입력(읽기 전용 · 해시 확인) ──────────────────────────────────────────────────────


def _sha(path: Path, want: str) -> str:
    if not path.is_file():
        raise CheckRequired(f"입력 확인 필요: 파일 없음 {path}")
    got = store.sha256_file(path)
    if got != want:
        raise CheckRequired(f"입력 확인 필요: 해시 다름 {path.name} {got}")
    return got


def _num(v: Any, what: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise CheckRequired(f"입력 확인 필요: 수 아님 {what} {v!r}")
    return float(v)


def load_rows(base: Path = POC8_01_RUN, sha: dict[str, str] = SHA) -> list[dict]:
    """공식 결과 행 → 필요한 칸만(판단일 · 상황 · 사례 · 세 선택의 ret · mdd · Δ)."""
    _sha(base / "run.json", sha["run.json"])
    run = json.loads((base / "run.json").read_text(encoding="utf-8"))
    files = run.get("files") or {}
    if (
        run.get("id") != RUN_ID
        or run.get("status") != "OK"
        or files.get("rows.json") != sha["rows.json"]
        or files.get("report.json") != sha["report.json"]
    ):
        raise CheckRequired("입력 확인 필요: run.json 이 공식 실행 · 파일 해시와 다름")
    _sha(base / "rows.json", sha["rows.json"])
    d = json.loads((base / "rows.json").read_text(encoding="utf-8"))
    if d.get("schema") != "poc8_01_rows_v1" or d.get("run") != RUN_ID:
        raise CheckRequired("입력 확인 필요: rows.json 형식 · 실행이 다름")
    out = []
    for r in d.get("rows") or []:
        j, reg, case = r.get("j"), r.get("regime"), r.get("case")
        if reg not in REGIMES or (reg == "rebound") != isinstance(case, str):
            raise CheckRequired(f"입력 확인 필요: 상황 · 사례 이상 {j}")
        row = {"j": dt.date.fromisoformat(j).isoformat(), "regime": reg, "case": case}
        for c in ("now", "wait", "trend"):
            x = r.get(c) or {}
            row[c] = {k: _num(x.get(k), f"{j} {c}.{k}") for k in ("ret", "mdd")}
        row["diff"] = _num(r.get("diff"), f"{j} diff")
        if row["diff"] != row["now"]["ret"] - row["wait"]["ret"]:
            raise CheckRequired(f"입력 확인 필요: 저장 diff ≠ now − wait {j}")
        out.append(row)
    js = [r["j"] for r in out]
    if len(out) != 294 or js != sorted(set(js)):
        raise CheckRequired("입력 확인 필요: 공식 행 294 · 날짜 오름차순 아님")
    return out


def load_report(base: Path = POC8_01_RUN, sha: dict[str, str] = SHA) -> dict:
    _sha(base / "report.json", sha["report.json"])
    return json.loads((base / "report.json").read_text(encoding="utf-8"))


def fx_values(rows: list[dict], src: MI.Sources) -> list[dict]:
    """판단일마다 POC6-20 USDKRW_CHG_20(값 · 사유 · 근거) — 기존 함수 그대로."""
    if src.files.get(f"{MI.MACRO_RUN}/{MI.MACRO_FILE}") != SHA["macro.csv"]:
        raise CheckRequired("입력 확인 필요: 원/달러 원본 해시 다름")
    avail = {
        s: [MI.macro_available(o["obs_date"], o["timezone"]) for o in obs]
        for s, obs in src.macro.items()
    }
    axis = [r["j"] for r in rows]
    out = []
    for i, j in enumerate(axis):
        v, why, ev = MI._macro("USDKRW_CHG_20", i, axis, src, avail)
        lag = None
        if ev:
            lag = (
                dt.date.fromisoformat(j) - dt.date.fromisoformat(ev["latest"][0])
            ).days
        out.append({"value": v, "reasons": list(why), "evidence": ev, "lag_days": lag})
    return out


def sign(v: Optional[float]) -> str:
    if v is None:
        return "missing"
    return "up" if v > 0 else ("down" if v < 0 else "zero")


def period(j: str) -> str:
    return "pre2024" if j < SPLIT else "post2024"


def join(rows: list[dict], fx: list[dict]) -> list[dict]:
    return [
        {**r, "period": period(r["j"]), "sign": sign(f["value"]), "fx": f}
        for r, f in zip(rows, fx, strict=True)
    ]


# ── 분모 · 공표 결과 대조(성과 조건표 아님) ────────────────────────────────────────────


def counts(w: list[dict]) -> dict[str, dict[str, dict[str, int]]]:
    out: dict = {g: {p: {s: 0 for s in SIGNS} for p in PERIODS} for g in REGIMES}
    for r in w:
        for p in ("all", r["period"]):
            out[r["regime"]][p][r["sign"]] += 1
    return out


def check_counts(c: dict) -> None:
    got = {g: {p: tuple(c[g][p][s] for s in SIGNS) for p in PERIODS} for g in REGIMES}
    if got != EXPECTED:
        raise CheckRequired(f"입력 확인 필요: 확정 분모와 다름 {got}")


def _m(xs: list[float]) -> Optional[float]:
    return math.fsum(xs) / len(xs) if xs else None


def poc8_01_summary(rs: list[dict], g: str) -> dict[str, Any]:
    """POC8-01 verify_calc.summary 와 같은 칸(공표 결과 대조용 · 사례 수는 반등만)."""
    n = len(rs)
    ch = ("now", "wait", "trend")
    out: dict[str, Any] = {
        "weeks": n,
        "cases": len({r["case"] for r in rs}) if g == "rebound" else None,
        "ahead": len([r for r in rs if r["diff"] > TIE]),
        "behind": len([r for r in rs if r["diff"] < -TIE]),
        "diff_mean": _m([r["diff"] for r in rs]),
        "ret_mean": {c: _m([r[c]["ret"] for r in rs]) for c in ch},
        "mdd_mean": {c: _m([r[c]["mdd"] for r in rs]) for c in ch},
    }
    out["tie"] = n - out["ahead"] - out["behind"]
    out["mdd_diff"] = (
        None if not n else out["mdd_mean"]["now"] - out["mdd_mean"]["wait"]
    )
    w = min(rs, key=lambda r: (r["diff"], r["j"])) if rs else None
    out["worst"] = (
        None
        if w is None
        else {
            "j": w["j"],
            "now": w["now"]["ret"],
            "wait": w["wait"]["ret"],
            "diff": w["diff"],
        }
    )
    return out


def reconcile(rows: list[dict], report: dict) -> list[str]:
    """공식 행으로 다시 낸 상황별 요약 ↔ POC8-01 report.json summary — 다른 칸 이름 목록."""
    bad = []
    groups = {g: [r for r in rows if r["regime"] == g] for g in REGIMES}
    groups["all"] = rows
    for g, rs in groups.items():
        mine, pub = poc8_01_summary(rs, g), (report.get("summary") or {}).get(g) or {}
        for k, v in mine.items():
            if k not in pub or _diff(v, pub[k]):
                bad.append(f"{g}.{k}")
    return bad


def _diff(a: Any, b: Any) -> bool:
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() != b.keys() or any(_diff(a[k], b[k]) for k in a)
    if isinstance(a, float) and isinstance(b, (int, float)) and not isinstance(b, bool):
        return abs(a - b) > TIE
    return a != b


# ── 환율 조건 집계(공식 실행에서 1회) ─────────────────────────────────────────────────


def cell(rs: list[dict]) -> dict[str, Any]:
    n = len(rs)
    mn, mw = _m([r["now"]["mdd"] for r in rs]), _m([r["wait"]["mdd"] for r in rs])
    w = min(rs, key=lambda r: (r["diff"], r["j"])) if rs else None
    return {
        "weeks": n,
        "cases": len({r["case"] for r in rs if r["case"]}),
        "thin": 0 < n < THIN,
        "ahead": len([r for r in rs if r["diff"] > TIE]),
        "tie": len([r for r in rs if abs(r["diff"]) <= TIE]),
        "behind": len([r for r in rs if r["diff"] < -TIE]),
        "diff_mean": _m([r["diff"] for r in rs]),
        "mdd_mean": {"now": mn, "wait": mw},
        "mdd_diff": None if not n else mn - mw,
        "worst": (
            None
            if w is None
            else {"j": w["j"], "now": w["now"]["ret"], "wait": w["wait"]["ret"]}
        ),
    }


def table(w: list[dict]) -> dict[str, dict[str, dict[str, Any]]]:
    """상황(+ 전체) × 기간 × 환율 방향(상승 · 하락) 칸."""
    out: dict = {}
    for g in REGIMES + ("all",):
        out[g] = {}
        for p in PERIODS:
            sel = [
                r for r in w if g in ("all", r["regime"]) and p in ("all", r["period"])
            ]
            out[g][p] = {
                s: cell([r for r in sel if r["sign"] == s]) for s in ("up", "down")
            }
            out[g][p]["zero"] = len([r for r in sel if r["sign"] == "zero"])
            out[g][p]["missing"] = len([r for r in sel if r["sign"] == "missing"])
    return out


def within(t: dict) -> dict[str, dict[str, Optional[float]]]:
    out: dict = {}
    for g in REGIMES + ("all",):
        out[g] = {}
        for p in PERIODS:
            u, d = t[g][p]["up"]["diff_mean"], t[g][p]["down"]["diff_mean"]
            out[g][p] = None if u is None or d is None else d - u
    return out


def common(t: dict) -> list[str]:
    return [
        g
        for g in REGIMES
        if all(
            t[g][p][s]["weeks"] > 0
            for p in ("pre2024", "post2024")
            for s in ("up", "down")
        )
    ]


def weights(t: dict, com: list[str]) -> dict[str, float]:
    n = {g: t[g]["all"]["up"]["weeks"] + t[g]["all"]["down"]["weeks"] for g in com}
    tot = sum(n.values())
    return {g: n[g] / tot for g in com} if tot else {}


def combined(d: dict, w: dict[str, float]) -> dict[str, Optional[float]]:
    if not w:
        return {p: None for p in PERIODS}
    return {p: math.fsum(w[g] * d[g][p] for g in w) for p in PERIODS}


def action(w: list[dict]) -> dict[str, Any]:
    """상승 주만 대기 vs 모두 바로 진입(같은 유효 주)."""
    v = [r for r in w if r["sign"] != "missing"]
    ch = [r for r in v if r["sign"] == "up"]
    rule = [r["wait"] if r["sign"] == "up" else r["now"] for r in v]
    base_ret, base_mdd = _m([r["now"]["ret"] for r in v]), _m(
        [r["now"]["mdd"] for r in v]
    )
    rule_ret, rule_mdd = _m([x["ret"] for x in rule]), _m([x["mdd"] for x in rule])
    better = [r for r in ch if r["diff"] < -TIE]
    worse = [r for r in ch if r["diff"] > TIE]
    grid: dict = {
        a: {b: 0 for b in ("better", "tie", "worse")} for a in ("loss", "zero", "gain")
    }
    for r in ch:
        a = (
            "loss"
            if r["now"]["ret"] < 0
            else ("gain" if r["now"]["ret"] > 0 else "zero")
        )
        b = "better" if r["diff"] < -TIE else ("worse" if r["diff"] > TIE else "tie")
        grid[a][b] += 1
    lb = [r for r in better if r["now"]["ret"] < 0]
    return {
        "weeks": len(v),
        "changed": len(ch),
        "base": {"ret": base_ret, "mdd": base_mdd},
        "rule": {"ret": rule_ret, "mdd": rule_mdd},
        "ret_gain": None if not v else rule_ret - base_ret,
        "mdd_gain": None if not v else rule_mdd - base_mdd,
        "better": len(better),
        "tie": len(ch) - len(better) - len(worse),
        "worse": len(worse),
        "gain_sum": math.fsum(-r["diff"] for r in better),
        "loss_sum": math.fsum(r["diff"] for r in worse),
        "grid": grid,
        "loss_avoided": len([r for r in lb if r["wait"]["ret"] >= 0]),
        "loss_reduced": len([r for r in lb if r["wait"]["ret"] < 0]),
        "missed_gain": grid["gain"]["worse"],
        "trend": {
            "ret": _m([r["trend"]["ret"] for r in v]),
            "mdd": _m([r["trend"]["mdd"] for r in v]),
        },
    }


def _top3(items: list[tuple[str, float]]) -> dict[str, Any]:
    tot = math.fsum(x for _, x in items)
    top = sorted(items, key=lambda t: (-t[1], t[0]))[:3]
    share = None if tot <= 0 else math.fsum(x for _, x in top) / tot
    return {
        "total": tot,
        "share": share,
        "weeks": [{"j": j, "size": x} for j, x in top],
    }


def concentration(w: list[dict], t: dict, wt: dict[str, float]) -> dict[str, Any]:
    ch = [r for r in w if r["sign"] == "up"]
    cases: dict = defaultdict(
        lambda: {"weeks": 0, "up": 0, "down": 0, "zero": 0, "missing": 0, "d": []}
    )
    for r in w:
        if r["regime"] == "rebound":
            c = cases[r["case"]]
            c["weeks"] += 1
            c[r["sign"]] += 1
            c["d"].append(r["diff"])
    reb = [
        {
            "case": k,
            "weeks": c["weeks"],
            "up": c["up"],
            "down": c["down"],
            "both": c["up"] > 0 and c["down"] > 0,
            "diff_sum": math.fsum(c["d"]),
        }
        for k, c in sorted(cases.items())
    ]
    top = None
    for r in w:
        g, s = r["regime"], r["sign"]
        if g not in wt or s not in ("up", "down"):
            continue
        c = wt[g] * r["diff"] / t[g]["all"][s]["weeks"] * (1 if s == "down" else -1)
        if top is None or abs(c) > abs(top["contribution"]):
            top = {"j": r["j"], "regime": g, "sign": s, "contribution": c}
    return {
        "gain": _top3([(r["j"], -r["diff"]) for r in ch if r["diff"] < -TIE]),
        "loss": _top3([(r["j"], r["diff"]) for r in ch if r["diff"] > TIE]),
        "rebound_cases": reb,
        "top_week": top,
    }


def judge(com: list[str], comb: dict, act: dict) -> dict[str, Any]:
    """PLAN §3 판정 순서 — 첫 번째로 맞는 단계."""
    if not com or any(comb[p] is None for p in PERIODS):
        return {"step": 1, "code": "data_short", "close": True}
    if any(comb[p] <= TIE for p in PERIODS):
        return {"step": 2, "code": "direction_not_met", "close": True}
    rg, mg = act["ret_gain"], act["mdd_gain"]
    if rg <= TIE and mg <= TIE:
        return {"step": 3, "code": "no_action_value", "close": True}
    if (rg <= TIE and mg > TIE) or (rg > TIE and mg < -TIE):
        same = abs(rg) <= TIE
        return {"step": 4, "code": "tradeoff", "close": False, "ret_same": same}
    return {"step": 5, "code": "candidate", "close": False}


def compute(w: list[dict]) -> dict[str, Any]:
    t = table(w)
    d = within(t)
    com = common(t)
    wt = weights(t, com)
    comb = combined(d, wt)
    act = action(w)
    return {
        "signs": {r["j"]: r["sign"] for r in w},
        "table": t,
        "within": d,
        "common": com,
        "weights": wt,
        "combined": comb,
        "action": act,
        "concentration": concentration(w, t, wt),
        "judgment": judge(com, comb, act),
    }


# ── 결과 첫 장 · 보고서 ───────────────────────────────────────────────────────────────


def pct(x: Optional[float]) -> str:
    return "—" if x is None else f"{x * 100:+.2f}%"


def pp(x: Optional[float]) -> str:
    return "—" if x is None else f"{x * 100:+.2f}%p"


VERDICT = {
    "data_short": "자료 부족 — 이번 환율 가설에 대한 후속 근거가 부족한 것으로 닫는다",
    "direction_not_met": "사전 가설 방향이 전체 · 두 구간에서 함께 나타나지 않았다 — 후속 근거 부족으로 닫는다",
    "no_action_value": "상승 주 대기 가정이 순수익 · 낙폭을 함께 개선하지 못했다 — 후속 근거 부족으로 닫는다",
    "tradeoff": "방향은 맞았지만 상승 주 대기는 수익과 낙폭이 엇갈렸다 — 상충 결과로 남기고 자동 채택하지 않는다",
    "candidate": "방향과 대기 가정이 모두 양호했다 — 기존 회고에 근거한 후속 검토 후보일 뿐이다",
}


def first_page(res: dict[str, Any]) -> dict[str, Any]:
    t, d, c, a, j = (
        res["table"],
        res["within"],
        res["combined"],
        res["action"],
        res["judgment"],
    )
    rows = []
    for g in REGIMES:
        u, dn = t[g]["all"]["up"], t[g]["all"]["down"]
        rows.append(
            {
                "situation": NAMES[g],
                "up": [u["weeks"], pp(u["diff_mean"])]
                + (["표본 적음"] if u["thin"] else []),
                "down": [dn["weeks"], pp(dn["diff_mean"])]
                + (["표본 적음"] if dn["thin"] else []),
                "down_minus_up": pp(d[g]["all"]),
                "cases": [u["cases"], dn["cases"]] if g == "rebound" else None,
                "zero_missing": [t[g]["all"]["zero"], t[g]["all"]["missing"]],
            }
        )
    thin = [
        f"{NAMES[g]} · {p} · {'상승' if s == 'up' else '하락'} {t[g][p][s]['weeks']}주"
        for g in REGIMES
        for p in ("pre2024", "post2024")
        for s in ("up", "down")
        if t[g][p][s]["thin"]
    ]
    ret_word = "수익 같음" if j.get("ret_same") else f"순수익 개선 {pp(a['ret_gain'])}"
    return {
        "headline": "회고 설명 · 운영 채택 아님 — " + VERDICT[j["code"]],
        "table": rows,
        "periods": {
            "combined": {p: pp(c[p]) for p in PERIODS},
            "by_situation": {
                NAMES[g]: {p: pp(d[g][p]) for p in ("pre2024", "post2024")}
                for g in REGIMES
            },
            "common": [NAMES[g] for g in res["common"]],
            "weights": {NAMES[g]: round(x, 6) for g, x in res["weights"].items()},
        },
        "action": [
            f"상승 주 {a['changed']}주만 한 주 대기 vs 모두 바로 진입({a['weeks']}주): {ret_word}",
            f"평균 낙폭 개선 {pp(a['mdd_gain'])}(덜 음수 = 개선)",
            f"대기가 유리 {a['better']} · 동률 {a['tie']} · 불리 {a['worse']}",
            f"이득 몫 {pp(a['gain_sum'])} · 손해 몫 {pp(a['loss_sum'])}(주별 합)",
            f"손실 피함 {a['loss_avoided']} · 손실 줄임 {a['loss_reduced']} · 놓친 이익 {a['missed_gain']}",
            f"참고 추세 확인 경로: 평균 순수익 {pct(a['trend']['ret'])} · 평균 낙폭 {pct(a['trend']['mdd'])}",
        ],
        "limits": [
            "294주는 서로 겹치는 10거래일 평가 창이다 — 같은 급락 · 같은 환율 흐름이 여러 주에 이어진다(주 수 ≠ 독립 사례)",
            "표본 적음(5주 미만): "
            + (" · ".join(thin) if thin else "없음")
            + " — 판정 · 가중치는 바꾸지 않음",
            "원/달러는 POC6-20 회고 이용 시각 가정(관측일 + 2일 런던 00:00)의 Yahoo 일봉 — 한국장 마감 환율 · 당시 공개 원본 아님",
            "원/달러는 광의 달러지수도 글로벌 유동성 전체도 아니다 — 미관측을 유동성 연구 전체의 무효로 넓히지 않음",
            "연결 종가 · 합성 시가 · 편도 20bp 의 POC8-01 저장 결과 재사용 · 새 미사용 검증 기간 · 통계적 예측력 아님",
        ],
    }


SIDE = {"up": "상승", "down": "하락"}


def _row(*cells: Any) -> str:
    return "| " + " | ".join(str(c) for c in cells) + " |"


def report_md(res: dict[str, Any], fp: dict[str, Any]) -> str:
    out = [
        "# POC8-02 원/달러 흐름에 따른 진입 비교 — 결과 한 장",
        "",
        fp["headline"],
        "",
    ]
    out += [
        _row(
            "상황",
            "원/달러 상승 주 · 평균 Δ",
            "원/달러 하락 주 · 평균 Δ",
            "하락 − 상승",
        ),
        _row(*["---"] * 4),
    ]
    for r in fp["table"]:
        up, dn = " · ".join(map(str, r["up"])), " · ".join(map(str, r["down"]))
        out.append(_row(r["situation"], up, dn, r["down_minus_up"]))
    c = fp["periods"]["combined"]
    out += [
        "",
        f"종합(하락 − 상승 · 같은 가중치): 전체 {c['all']}"
        f" · 2024 이전 {c['pre2024']} · 2024 이후 {c['post2024']}",
    ]
    out += ["", "대기 가정:"] + [f"- {x}" for x in fp["action"]]
    out += ["", "한계:"] + [f"- {x}" for x in fp["limits"]]
    head = ("상황", "기간", "방향", "주", "평균 Δ", "앞섬 · 동률 · 뒤짐")
    head += ("바로 진입 · 대기 평균 낙폭", "가장 불리한 주")
    out += ["", "## 상세(상황 × 기간 × 환율 방향)", "", _row(*head), _row(*["---"] * 8)]
    for g in REGIMES + ("all",):
        for p in PERIODS:
            for s in ("up", "down"):
                x = res["table"][g][p][s]
                wr = x["worst"]
                ws = (
                    "—"
                    if wr is None
                    else f"{wr['j']} {pct(wr['now'])} / {pct(wr['wait'])}"
                )
                n = f"{x['weeks']}{' (표본 적음)' if x['thin'] else ''}"
                abt = f"{x['ahead']} · {x['tie']} · {x['behind']}"
                md = f"{pct(x['mdd_mean']['now'])} · {pct(x['mdd_mean']['wait'])}"
                out.append(
                    _row(NAMES[g], p, SIDE[s], n, pp(x["diff_mean"]), abt, md, ws)
                )
    out += [
        "",
        "'전체(상황 섞임)' 행은 상황 구성 차이가 섞여 있어 추가 정보의 효과로 읽지 않는다.",
        "",
    ]
    cc = res["concentration"]
    out += ["## 집중도", "", f"- 이득 몫 상위 3주: {_share(cc['gain'])}"]
    out += [f"- 손해 몫 상위 3주: {_share(cc['loss'])}"]
    tw = cc["top_week"]
    if tw:
        who = f"{tw['j']} · {NAMES[tw['regime']]} · {SIDE[tw['sign']]}"
        out.append(f"- 종합 차이 최대 기여 주: {who} · {pp(tw['contribution'])}")
    out += ["- 반등 사례별(시작일 · 주 · 상승 · 하락 · Δ 합 · 양쪽 걸침):"]
    for x in cc["rebound_cases"]:
        both = "예" if x["both"] else "아니오"
        out.append(
            f"  - {x['case']} · {x['weeks']} · {x['up']} · {x['down']}"
            f" · {pp(x['diff_sum'])} · {both}"
        )
    return "\n".join(out) + "\n"


def _share(x: dict[str, Any]) -> str:
    if x["share"] is None:
        return "해당 없음"
    ws = ", ".join(f"{w['j']} {pp(w['size'])}" for w in x["weeks"])
    return f"{x['share'] * 100:.1f}%({ws} / 합 {pp(x['total'])})"
