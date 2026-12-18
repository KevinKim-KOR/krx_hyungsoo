"""POC8-06 공식 계산 한 벌 — 표본 → 사건 · 빈도 → ML → 100만 원 장부 → 판단일별 근거표 · 결과(PLAN §3 ~ §5)."""

from __future__ import annotations

from typing import Any

from app.drawdown_entry import events as E
from app.drawdown_entry import ledger as LG
from app.drawdown_entry import model as M
from app.drawdown_entry import protocol as P
from app.drawdown_entry import report as R
from app.drawdown_entry import sample as S


def pre(src: dict) -> tuple[S.Sample, dict, dict]:
    """결과 전 — 표본 · 원가격 창 · 사전 집계(count · lock · run 공통)."""
    s = S.classify(src["line"])
    raw = S.raw_windows(s, src["px"], src["dist"])
    return s, raw, S.counts(s, raw)


def compute(src: dict) -> tuple[list[dict], dict[str, Any]]:
    """판단일별 근거표 · 결과(분수 · 실수 그대로 — 기록 꼴은 R.plain)."""
    s, raw, counts = pre(src)
    rows = E.day_rows(s)
    freq = E.freq(s, rows)
    ml = M.run_all(s, rows, S.walk_forward(s))
    win = LG.windows(s, raw)
    pred = {
        (sit, ev, p["j"]): p
        for sit in P.SITS
        for ev in P.EVENTS
        for p in ml[sit][ev]["preds"]
    }
    days = []
    for t in sorted(rows):
        r = dict(rows[t])
        sit, j = r["situ"], r["j"]
        r["pred"] = {
            ev: (
                lambda p: (
                    None if p is None else {"base": p["base"], "model": p["model"]}
                )
            )(pred.get((sit, ev, j)))
            for ev in P.EVENTS
        }
        rw = raw.get(t)
        r["raw"] = None if rw is None else {"kind": rw["kind"], "ex": rw["ex"]}
        w = win.get(t)
        r["ledger"] = (
            None if w is None else {c: R.ledger_day(a) for c, a in w["choices"].items()}
        )
        r["base_open"] = None if w is None else w["base"]
        days.append(r)
    res = {
        "counts": counts,
        "freq": freq,
        "ml": {
            sit: {
                ev: {k: v for k, v in ml[sit][ev].items() if k != "preds"}
                for ev in P.EVENTS
            }
            for sit in P.SITS
        },
        "ledger": {"summary": LG.summary(s, win), "pairs": LG.pairs(s, win)},
    }
    return days, res
