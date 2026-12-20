"""POC8-07 시험 공용 — 합성 시장(실자료 결과를 열지 않음) · 두 쪽 입력 꼴 · 명령을 합성 입력으로 돌리는 장치.

```text
시장    평일 달력 · 코스피 정수 무작위 걸음(가끔 급락) · 069500 + ETF 8종(같은 충격 × 민감도 + 잡음)
기록    POC7-05 주 기록(금요일 J · 다음 날 편입 · 5거래일 뒤 청산) · 행 · 요약 = 기존 함수로 만든 합성 '공식 기록'
구멍    현금 자리(거래량 0) · 청산일 행 없음 · 연결 구간 끊김 · KODEX 200 편입일 체결 불가 · 보유 중 연결값 없음 ·
        소폭 오른 범위 선정 부족(FEW) 2주
```
"""

from __future__ import annotations

import random
from collections import Counter
from datetime import date, timedelta
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from app.candidate_compare import population as PO
from app.candidate_scoring import evaluate as EV
from app.drawdown_entry import sample as SA
from app.drawdown_selection import inputs as IN
from app.drawdown_selection import protocol as P
from app.drawdown_selection import records as RC
from app.drawdown_selection import study as ST
from app.drawdown_selection import verify_calc as VC
from app.entry_timing import data as DA

FIRST, LAST = date(2014, 4, 10), date(2026, 9, 21)
ETFS = [f"A0000{i}" for i in range(1, 9)]
CODES = [P.BENCH, *ETFS]


def weekdays(first: date = FIRST, last: date = LAST) -> list[str]:
    out, x = [], first
    while x <= last:
        out += [x.isoformat()] * (x.weekday() < 5)
        x += timedelta(days=1)
    return out


def _weeks(d: list[str], rnd: random.Random, lo: str, hi: str) -> list[dict]:
    out = []
    for t, x in enumerate(d):
        if not lo <= x <= hi or date.fromisoformat(x).weekday() != 4 or t + 6 >= len(d):
            continue
        rg = {}
        for r in P.RANGES:
            base = rnd.sample(ETFS, 3)
            exp = list(base) if rnd.random() < 0.15 else rnd.sample(ETFS, 3)
            rg[r] = {"status": "OK", "base": base, "exp": {P.CID: exp}}
        n = len(out)
        out.append(
            {
                "signal": x,
                "entry": d[t + 1],
                "exit": d[t + 6],
                "status": "OK",
                "span": "confirm",
                "sub": n % 3,
                "ranges": rg,
            }
        )
    return out


def make(
    seed: int = 7,
    holes: bool = True,
    first: date = FIRST,
    lo: str = "2021-01-08",
    hi: str = "2026-12-31",
) -> dict:
    """합성 시장 → 실행 쪽 입력(IN.read 꼴) · 검산 쪽 입력(VC.load 꼴) · 구멍은 앞 62주 안."""
    rnd = random.Random(seed)
    d = weekdays(first)
    n, m = len(d), len(CODES)
    k, shocks, lv = [], [], 250000.0
    for _ in d:
        s = rnd.gauss(0, 0.011) + (-0.03 if rnd.random() < 0.012 else 0.0)
        lv *= 1 + s
        k.append(int(round(lv)))
        shocks.append(s)
    I = np.zeros((m, n))  # noqa: E741
    for j, code in enumerate(CODES):
        beta, px = (1.0 if j == 0 else rnd.uniform(0.2, 1.8)), 10000.0 * (j + 1)
        for t in range(n):
            px *= 1 + beta * shocks[t] + (0 if j == 0 else rnd.gauss(0, 0.006))
            I[j, t] = px
    O = I * (1 + np.array([[rnd.gauss(0, 0.003) for _ in d] for _ in CODES]))
    has_row = np.ones((m, n), dtype=bool)
    exec_ok = np.ones((m, n), dtype=bool)
    seg = np.zeros((m, n), dtype=np.int32)
    vol = np.full((m, n), 1000.0)
    weeks = _weeks(d, rnd, lo, hi)
    pos = {x: t for t, x in enumerate(d)}
    ci = {c: j for j, c in enumerate(CODES)}
    if holes:
        w = weeks[10]  # 현금 자리: 편입일 거래량 0
        w["ranges"]["high"]["base"][0] = "A00003"
        exec_ok[ci["A00003"], pos[w["entry"]]], vol[ci["A00003"], pos[w["entry"]]] = (
            False,
            0.0,
        )
        w = weeks[20]  # 청산일 행 없음 → 기본 무효 · 대안 참고 평가
        w["ranges"]["small"]["base"][0] = "A00004"
        has_row[ci["A00004"], pos[w["exit"]]] = False
        w = weeks[30]  # KODEX 200 편입일 체결 불가
        exec_ok[0, pos[w["entry"]]] = False
        w = weeks[40]  # 보유 중 연결값 없음 → 낙폭 경로 없음(수익은 있음)
        w["ranges"]["high"]["base"][1] = "A00006"
        t = pos[w["entry"]] + 2
        I[ci["A00006"], t], O[ci["A00006"], t], exec_ok[ci["A00006"], t] = (
            np.nan,
            np.nan,
            False,
        )
        w = weeks[50]  # 연결 구간 끊김
        w["ranges"]["small"]["exp"][P.CID][0] = "A00005"
        seg[ci["A00005"], pos[w["exit"]] :] = 1  # noqa: E203
        for i in (60, 61):  # 소폭 오른 범위 선정 부족
            weeks[i]["ranges"]["small"] = {"status": "FEW", "base": [], "exp": {}}
    seal = {"file_sha256": P.SEALED_FILE_SHA, "content_sha256": P.SEALED_CONTENT_SHA}
    seal.update(
        member_dates=n,
        first_date=d[0].replace("-", ""),
        last_date=d[-1].replace("-", ""),
    )
    panel = DA.Panel(
        axis=d,
        codes=CODES,
        I=I,
        O=O,
        C=I.copy(),
        seg=seg,
        has_row=has_row,
        exec_ok=exec_ok,
        name=np.full((m, n), "", dtype=object),
        index_name=np.full((m, n), "", dtype=object),
        seal=dict(seal),
    )
    data = PO.Data(panel=panel, vol=vol)
    line = SimpleNamespace(
        dates=d,
        k=k,
        kv=[v / 100 for v in k],
        I=[float(x) for x in I[0]],
        O=[float(x) for x in O[0]],
        row=[True] * n,
        ok=[True] * n,
        seg=[0] * n,
        check={},
    )
    ev = EV.evaluate(data, weeks, P.CID)
    rows = RC.norm(ev["rows"])
    summary = {
        r: {mm: RC.norm(EV.summarize(rows, r, mm)) for mm in P.MODES} for r in P.RANGES
    }
    sit = Counter(SA.classify(line).situ)
    p6 = {
        "situ": {x: sit.get(x, 0) for x in ("check", "out", "weak", "nonweak")},
        "axis": {"days": n, "first": d[0], "last": d[-1]},
    }
    p5 = {"weeks": RC.norm(weeks), "rows": rows, "summary": summary, "pins": {}}
    run_src = {"p5": p5, "p6": p6, "line": line, "data": data}
    run_src["seal"] = RC.norm({x: seal[x] for x in IN.SEAL})
    px = {}
    for j, code in enumerate(CODES):
        px[code] = {}
        for t, x in enumerate(d):
            if not has_row[j, t]:
                continue
            i_ok = np.isfinite(I[j, t])
            px[code][x] = VC.Bar(
                Fraction(float(I[j, t])) if i_ok else None,
                Fraction(float(O[j, t])) if np.isfinite(O[j, t]) else None,
                bool(exec_ok[j, t]),
                int(seg[j, t]),
                Fraction(float(vol[j, t])),
            )
    vsrc = {"weeks": p5["weeks"], "rows": rows, "summary": summary, "p6": p6}
    vsrc.update(axis=list(d), px=px, seal=dict(seal), dates=list(d), k=list(k))
    return {"run": run_src, "verify": vsrc}


def precount(src: dict) -> dict:
    return RC.norm(ST.pre(src["run"])[1])


def patch(monkeypatch, src: dict, calls: list | None = None) -> None:
    """두 쪽 입력 읽기를 합성 자료로 · PLAN §2 고정 수를 합성 자료의 사전 집계로 바꾼다."""

    def read(base: Path) -> dict:
        if calls is not None:
            calls.append("read")
        return src["run"]

    def load(base: Path) -> dict:
        if calls is not None:
            calls.append("load")
        return dict(src["verify"])

    monkeypatch.setattr(IN, "read", read)
    monkeypatch.setattr(VC, "load", load)
    monkeypatch.setattr(P, "PRECOUNT", precount(src))
