"""POC8-06 보완 집계 — 5 · 10 · 15 · 20거래일 과거 진입 · 100만 원 방식 비교(설계 AC5 V3 §3 · PLAN §16).

```text
입력   공식 실행과 같은 봉인 입력 · 같은 판단일(valid) · 같은 분배락 없는 원가격 창
       기존 sample · events · ledger 그대로
진입   h 마다 순수익 = 998·I[J+h] ÷ (1002·O*[J+1]) − 1(부호 = 정확 분수)
       추가 하락 = min(0, min(I[J+1..J+h]) ÷ I[J] − 1) · 5% 이상 = 20·min ≤ 19·I[J]
방식   기존 장부의 체결 기록 그대로 · D_h 종가 뒤 (현금 + 보유 × 종가 × 0.998) ÷ 원금 − 1
       (가상 평가 · 장부 · 이후 체결 안 바꿈)
20일   판단일마다 공식 days.json · 집계는 result.json(빈도 · 장부 요약 · 쌍별)과 같아야 MATCH
```
이 기록은 공식 결과의 새 판이 아니다(공식 실행 폴더 밖 · 출처 실행 해시로만 연결).
"""

from __future__ import annotations

import json
import math
from datetime import datetime
from fractions import Fraction
from pathlib import Path
from typing import Any, Optional, Sequence

from app.drawdown_entry import events as E
from app.drawdown_entry import ledger as LG
from app.drawdown_entry import protocol as P
from app.drawdown_entry import records as RC
from app.drawdown_entry import report as R
from app.drawdown_entry import sample as S
from app.ml_evidence import store

CheckRequired = P.CheckRequired
HORIZONS = (5, 10, 15, 20)
ROOT = P.RESEARCH / "poc8_06_horizon"  # 보완 기록 · 대조 기록(git 제외)
SCHEMA = {"horizon": "poc8_06_horizon_v1", "check": "poc8_06_horizon_check_v1"}
KIND = "보완 집계 · 공식 결과의 새 판 아님"
CODE = ("horizon", "sample", "events", "ledger", "report", "records", "protocol")
# 공식 설정의 입력 칸 = 연구 고정값(세 입력 · 독립 대조 `_fields` 와 같은 조건)
FIXED = {
    "kospi": [str(P.KOSPI_SRC), P.KOSPI_SHA],
    "dist": [str(P.DIST), P.DIST_SHA],
    "sealed": [str(P.SEALED_DB), P.SEALED_FILE_SHA, P.SEALED_CONTENT_SHA],
}


def _sign(q: Fraction) -> int:
    return (q > 0) - (q < 0)


def _mean(xs: Sequence[float]) -> Optional[float]:
    return math.fsum(xs) / len(xs) if xs else None


def _fmean(xs: Sequence[Fraction]) -> Optional[Fraction]:
    return sum(xs, Fraction(0)) / len(xs) if xs else None


# ── 판단일별 경로 ─────────────────────────────────────────────────────────────────────
def event_paths(s: S.Sample) -> dict[int, dict[str, Any]]:
    """연결가격 — 판단일마다 h 별 순수익 · 부호 · 추가 하락 · 5% 이상."""
    a_num, a_den = P.EVENT_A
    buy, sell = P.COST
    out: dict[int, dict[str, Any]] = {}
    for t in s.valid:
        ij, o1 = Fraction(s.I[t]), Fraction(s.O[t + 1])
        hs = {}
        for h in HORIZONS:
            lo = min(Fraction(v) for v in s.I[t + 1 : t + h + 1])  # noqa: E203
            ih = Fraction(s.I[t + h])
            hs[h] = {
                "ret": float(sell * ih / (buy * o1)) - 1.0,
                "sign": _sign(sell * ih - buy * o1),
                "drop": min(0.0, float(lo / ij) - 1.0),
                "a": bool(a_den * lo <= a_num * ij),
            }
        out[t] = {"j": s.dates[t], "situ": s.situ[t], "cl": s.cl[t], "h": hs}
    return out


def value_at(acc: dict, bars: Sequence[tuple], h: int) -> int:
    """D_h 종가 뒤 순평가액(밀) — 그날까지의 체결만 · 남은 보유는 종가 × 0.998(매도 비용)."""
    _buy, sell = P.COST
    day = bars[h - 1][0]
    done = [x for x in acc["log"] if x[0] <= day]
    cash = P.PRINCIPAL * LG.MIL - sum(x[5] for x in done)
    held = sum(x[3] for x in done)
    return cash + held * bars[h - 1][4] * sell


def ledger_paths(win: dict, raw: dict) -> dict[int, dict[str, dict[int, Fraction]]]:
    """원가격 — 판단일 × 방식마다 h 별 원금 대비 순수익(정확 분수)."""
    start = P.PRINCIPAL * LG.MIL
    out: dict[int, dict[str, dict[int, Fraction]]] = {}
    for t, w in win.items():
        bars = [tuple(b) for b in raw[t]["bars"]]
        out[t] = {
            c: {
                h: Fraction(value_at(w["choices"][c], bars, h) - start, start)
                for h in HORIZONS
            }
            for c in P.CHOICES
        }
    return out


# ── 상황별 집계 ─────────────────────────────────────────────────────────────────────
def event_summary(s: S.Sample, ev: dict) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for sit in P.SITS:
        ts = [t for t in sorted(ev) if ev[t]["situ"] == sit]
        by = {}
        for h in HORIZONS:
            xs = [ev[t]["h"][h] for t in ts]
            by[str(h)] = {
                "pos": sum(x["sign"] > 0 for x in xs),
                "neg": sum(x["sign"] < 0 for x in xs),
                "zero": sum(x["sign"] == 0 for x in xs),
                "ret_mean": _mean([x["ret"] for x in xs]),
                "gain_mean": _mean([x["ret"] for x in xs if x["sign"] > 0]),
                "loss_mean": _mean([x["ret"] for x in xs if x["sign"] < 0]),
                "a": sum(x["a"] for x in xs),
                "drop_mean": _mean([x["drop"] for x in xs]),
            }
        out[sit] = {"n": len(ts), "clusters": E.clusters(s, ts, "all"), "by": by}
    return out


def ledger_summary(win: dict, lp: dict) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for sit in P.SITS:
        ts = [t for t in sorted(win) if win[t]["situ"] == sit]
        by: dict[str, Any] = {}
        for c in P.CHOICES:
            by[c] = {}
            for h in HORIZONS:
                xs = [lp[t][c][h] for t in ts]
                by[c][str(h)] = {
                    "pos": sum(x > 0 for x in xs),
                    "neg": sum(x < 0 for x in xs),
                    "zero": sum(x == 0 for x in xs),
                    "ret_mean": _fmean(xs),
                    "gain_mean": _fmean([x for x in xs if x > 0]),
                    "loss_mean": _fmean([x for x in xs if x < 0]),
                }
        out[sit] = {"n": len(ts), "clusters": len({win[t]["cl"] for t in ts}), "by": by}
    return out


# ── 20일 대조(공식 기록과) ────────────────────────────────────────────────────────────
DAY_KEYS = ("j", "d1", "d20", "situ", "period", "cl", "k", "h60", "k5")
DAY_KEYS += ("x1", "x2", "drop", "ret", "a", "b", "both")


def _same(bad: list, where: str, got: Any, want: Any) -> None:
    if RC.norm(R.plain(got)) != want:
        bad.append(where)


def reconcile(s, ev, win, lp, days: dict, res: dict) -> tuple[list[str], dict]:
    """판단일마다 · 집계마다 공식 기록과 같아야 — 다른 곳 목록 · 대조한 수."""
    bad: list[str] = []
    rows = E.day_rows(s)
    off = {r["j"]: r for r in days["rows"]}
    if sorted(off) != sorted(rows[t]["j"] for t in rows):
        bad.append("판단일 목록")
    led = 0
    for t, r in rows.items():
        o = off.get(r["j"])
        if o is None:
            continue
        _same(
            bad,
            f"{r['j']} 사건 칸",
            {k: r[k] for k in DAY_KEYS},
            {k: o[k] for k in DAY_KEYS},
        )
        h20 = ev[t]["h"][20]
        if (h20["ret"], h20["drop"], h20["a"], h20["sign"] > 0) != (
            o["ret"],
            o["drop"],
            o["a"],
            o["b"],
        ):
            bad.append(f"{r['j']} 20일 경로")
        if (t in win) != (o["ledger"] is not None):
            bad.append(f"{r['j']} 원가격 창 여부")
            continue
        if t not in win:
            continue
        led += 1
        for c in P.CHOICES:
            acc = win[t]["choices"][c]
            _same(bad, f"{r['j']} {c} 장부", R.ledger_day(acc), o["ledger"][c])
            if lp[t][c][20] != acc["ret"]:
                bad.append(f"{r['j']} {c} 20일 평가")
    freq = E.freq(s, rows)
    _same(bad, "result.freq", freq, res["freq"])
    _same(bad, "result.ledger.summary", LG.summary(s, win), res["ledger"]["summary"])
    _same(bad, "result.ledger.pairs", LG.pairs(s, win), res["ledger"]["pairs"])
    return bad, {"days": len(off), "ledger_days": led}


def check_d20(es: dict, ls: dict, res: dict) -> list[str]:
    """집계의 20일 칸 = 공식 결과 칸(약세 197/71 · 비하락 106/30 · 사건 건수 · 평균 · 네 방식)."""
    bad = []
    for sit in P.SITS:
        f, e = res["freq"][sit]["ranges"]["all"], es[sit]
        b = e["by"]["20"]
        if (e["n"], e["clusters"]) != (f["n"], f["clusters"]):
            bad.append(f"{sit} 진입 표본")
        if f["n"] and (b["pos"], b["a"], b["ret_mean"], b["drop_mean"]) != (
            f["b"],
            f["a"],
            f["ret_mean"],
            f["drop_mean"],
        ):
            bad.append(f"{sit} 진입 20일")
        g, m = res["ledger"]["summary"][sit]["all"], ls[sit]
        if (m["n"], m["clusters"]) != (g["n"], g["clusters"]):
            bad.append(f"{sit} 방식 표본")
        for c in P.CHOICES if g["n"] else ():
            if R.plain(m["by"][c]["20"]["ret_mean"]) != g[c]["ret"]:
                bad.append(f"{sit} {c} 20일 평균")
        w5 = m["by"]["wait"]["5"]
        if m["n"] and (w5["zero"], w5["pos"], w5["neg"]) != (m["n"], 0, 0):
            bad.append(f"{sit} 대기 5일 0% 아님")
    return bad


# ── 기록 한 벌 ──────────────────────────────────────────────────────────────────────
def _eq(a: Any, b: Any) -> bool:
    """자료형까지 같은지(303 ≠ 303.0 · true ≠ 1) — 칸 순서는 보지 않음."""
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def source(root: Path, now: datetime) -> dict[str, Any]:
    """출처 공식 실행 — 독립 대조(`_official` · `_fields` 출처 칸)와 같은 조건 · 하나라도 아니면 확인 필요(검증자 r2 F5).

    공식 읽는 곳 한 곳(RC.the_run: 실행 폴더 하나 · 보통 파일 · 산출물 = run.json 해시) → 실행 고정값 → 화면 연구판 참조 →
    검산 기록(보통 파일 · 등록 해시 · 꼴 · MATCH · 문제 0 · 오류 없음 · 증명 파일 = 지금 run.json 사슬 · 판단일 수 ·
    검산 시각 ≤ 지금) → 설정 입력 = 연구 고정값. 꼴이 다른 기록(빈 고정값 · 칸 없음 · 묶음 아님)도 확인 필요."""
    try:
        return _source(Path(root), now)
    except CheckRequired:
        raise
    except (KeyError, TypeError, ValueError, AttributeError, OSError) as e:
        raise CheckRequired(f"출처 기록 꼴이 다름({type(e).__name__})") from e


def _source(root: Path, now: datetime) -> dict[str, Any]:
    d, got = RC.the_run(root)
    run_sha = store.sha256_bytes(got["run.json"])
    files = RC.strict(got["run.json"])["files"]
    if (d.name, run_sha) != (P.RUN_ANCHOR["run"], P.RUN_ANCHOR["run_json_sha256"]):
        raise CheckRequired("출처 run.json 이 실행 고정값과 다름")
    ref = P.SCREEN_REF
    if (ref["run"], ref["result_sha256"]) != (d.name, files["result.json"]):
        raise CheckRequired("화면 연구판 참조가 출처 실행과 다름")
    vp = root / ref["verify"]
    vb = vp.read_bytes() if RC.plain(vp, root) else b""
    if store.sha256_bytes(vb) != ref["verify_sha256"]:
        raise CheckRequired("출처 검산 기록이 보통 파일이 아니거나 등록 해시와 다름")
    vr = RC.strict(vb)
    vr = vr if isinstance(vr, dict) else {}
    docs = {n: RC.strict(got[n]) for n in ("config.json", "days.json", "result.json")}
    want = {"schema": P.SCHEMA["verify"], "status": "MATCH", "run": d.name}
    want.update(problems=[], error=None, files={"run.json": run_sha, **files})
    want["days"] = len(docs["days.json"]["rows"])
    off = sorted(k for k, v in want.items() if not _eq(vr.get(k), v))
    if off:
        raise CheckRequired(f"출처 검산 기록 칸 다름: {off}")
    try:
        va: Optional[datetime] = store.parse_iso(vr.get("at"))
    except ValueError:
        va = None
    if va is None or va > now:
        raise CheckRequired("출처 검산 시각이 없거나 지금 뒤")
    if not _eq(docs["config.json"].get("inputs"), FIXED):
        raise CheckRequired("출처 설정 입력이 연구 고정값과 다름")
    link = {"run": d.name, "run_json_sha256": run_sha}
    link.update({f"{n.split('.')[0]}_sha256": files[n] for n in docs})
    link.update(verify=ref["verify"], verify_sha256=ref["verify_sha256"])
    return {"link": link, "docs": docs}


def code_hashes(repo: Path, cfg_code: dict) -> dict[str, list]:
    out = {}
    for m in CODE:
        p = f"app/drawdown_entry/{m}.py"
        sha = store.sha256_bytes((Path(repo) / p).read_bytes())
        out[p] = [sha, cfg_code.get(p) == sha]
    return out


def build(base: Path, root: Path, repo: Path, now: datetime) -> dict[str, Any]:
    """기록 한 벌(값은 20일 대조 MATCH 일 때만) — 쓰지는 않는다. 출처가 어긋나면 계산 전에 멈춤."""
    src_doc = source(root, now)
    cfg, days, res = (
        src_doc["docs"][n] for n in ("config.json", "days.json", "result.json")
    )
    src = S.read_inputs(base)
    # 대조 `_fields` 와 같은 자료형까지 비교
    if not _eq(RC.norm(src["seal"]), cfg["sealed"]):
        raise CheckRequired("봉인 확인값이 출처 실행 설정과 다름")
    s = S.classify(src["line"])
    raw = S.raw_windows(s, src["px"], src["dist"])
    ev = event_paths(s)
    win = LG.windows(s, raw)
    lp = ledger_paths(win, raw)
    es, ls = event_summary(s, ev), ledger_summary(win, lp)
    bad, seen = reconcile(s, ev, win, lp, days, res)
    bad += check_d20(es, ls, res)
    rec: dict[str, Any] = {"schema": SCHEMA["horizon"], "kind": KIND}
    rec.update(
        source=src_doc["link"], inputs={"files": cfg["inputs"], "sealed": cfg["sealed"]}
    )
    rec.update(code=code_hashes(repo, cfg["code"]), horizons=list(HORIZONS))
    rec["reconcile"] = {
        "status": "MISMATCH" if bad else "MATCH",
        **seen,
        "problems": bad,
    }
    if not bad:
        rec["events"], rec["ledger"] = R.plain(es), R.plain(ls)
    return rec
