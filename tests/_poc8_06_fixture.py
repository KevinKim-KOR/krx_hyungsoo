"""POC8-06 시험 공용 — 합성 자료(실자료 결과를 열지 않음) · 명령을 합성 입력으로 돌리는 장치."""

from __future__ import annotations

import json
import random
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

from app.drawdown_entry import protocol as P
from app.drawdown_entry import report as R
from app.drawdown_entry import sample as S
from app.drawdown_entry import study as ST
from app.drawdown_entry import verify_calc as VC

FIRST, LAST = date(2014, 4, 10), date(2026, 9, 21)


def weekdays(first: date = FIRST, last: date = LAST) -> list[str]:
    out, x = [], first
    while x <= last:
        out += [x.isoformat()] * (x.weekday() < 5)
        x += timedelta(days=1)
    return out


def make(seed: int = 7) -> dict:
    """평일 달력 · 코스피(정수 ×100) 무작위 걸음 · 069500 연결 종가 · 합성 시가 · 원가격 일봉 · 분배락 상태."""
    rnd = random.Random(seed)
    d = weekdays()
    k, I, O = [], [], []  # noqa: E741 — 연결 종가 I · 합성 시가 O(실행 쪽 이름 그대로)
    lv, px = 200000.0, 25000.0
    for _ in d:
        shock = rnd.gauss(0, 0.013) + (-0.02 if rnd.random() < 0.01 else 0)
        lv *= 1 + shock
        k.append(int(round(lv)))
        px *= 1 + shock + rnd.gauss(0, 0.002)
        I.append(px)
        O.append(px * (1 + rnd.gauss(0, 0.004)))
    n = len(d)
    line = SimpleNamespace(
        dates=d,
        k=k,
        kv=[v / 100 for v in k],
        I=I,
        O=O,
        row=[True] * n,
        ok=[True] * n,
        seg=[0] * n,
        check={},
    )
    bars = {}
    for i, x in enumerate(d):
        c = int(round(I[i] / 5)) * 5
        o = int(round(O[i] / 5)) * 5
        bars[x] = (
            o,
            max(o, c) + 5 * rnd.randint(0, 40),
            min(o, c) - 5 * rnd.randint(0, 40),
            c,
        )
    ex = ("01", "04", "07", "10")
    dist = {
        x: {
            "status": (
                "교차대조 확인"
                if x[5:7] in ex and x[8:] in ("27", "28", "29")
                else "없음 확인"
            )
        }
        for x in d
        if x >= P.RAW_FIRST
    }
    ends = [d[0].replace("-", ""), d[-1].replace("-", "")]
    seal = {"file_sha256": P.SEALED_FILE_SHA, "content_sha256": P.SEALED_CONTENT_SHA}
    seal.update(member_dates=n, first_date=ends[0], last_date=ends[1])
    return {"doc": {}, "line": line, "px": bars, "dist": dist, "seal": seal}


def vc_src(src: dict) -> dict:
    """검산 쪽 입력 꼴(VC.load 반환과 같은 칸)."""
    L = src["line"]
    out = {
        k: list(getattr(L, a)) for k, a in (("axis", "dates"), ("k", "k"), ("I", "I"))
    }
    out.update(O=list(L.O), ok=list(L.ok), seg=list(L.seg), px=dict(src["px"]))
    return {**out, "dist": dict(src["dist"]), "seal": dict(src["seal"])}


def precount(src: dict) -> str:
    _s, _raw, c = ST.pre(src)
    return json.dumps(R.plain(c), ensure_ascii=False)


def patch(monkeypatch, src: dict, calls: list | None = None) -> None:
    """두 쪽 입력 읽기를 합성 자료로 · PLAN §2 고정 수를 합성 자료의 사전 집계로 바꾼다."""

    def read(base: Path) -> dict:
        if calls is not None:
            calls.append("read")
        return src

    def load(base: Path) -> dict:
        if calls is not None:
            calls.append("load")
        return vc_src(src)

    monkeypatch.setattr(S, "read_inputs", read)
    monkeypatch.setattr(VC, "load", load)
    monkeypatch.setattr(P, "PRECOUNT_JSON", precount(src))
