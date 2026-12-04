"""POC7-10 본 계산(signals · paths · study) ↔ 독립 검산(verify_calc · verify_sum) 칸 대조 — 경계 사례 경로 · 무작위 경로.

경계 경로: 정확히 −10% · +5% · +10% · 저점과 같은 종가(무효화 아님) · 저점 동률 · E 날 새 경보(같은 사례) · S + 61 새 사례 ·
E 하루 전 조기 · E 날 확인 · E 날 무효화 · 중간 무효화 → 확인 · 이어진 묶음 · 시가 틈 · 체결 불가일 · 구간 끊김.
"""

from __future__ import annotations

import json

import numpy as np
import pytest

from app.drawdown_reentry import study as ST
from app.drawdown_reentry import verify as VF
from app.drawdown_reentry import verify_calc as VC
from app.drawdown_reentry import verify_sum as VS
from app.drawdown_reentry.data import Line
from app.drawdown_reentry.protocol import SPANS
from app.entry_timing.protocol import dumps
from tests import _krx_fixture as KF
from tests import _poc7_10_fixture as FX

TOP = 200000


def hostile() -> tuple[list[int], dict[str, int]]:
    """경계 사례 경로(1/100 정수) · 표시 위치."""
    k: list[int] = []
    at: dict[str, int] = {}

    def flat(n: int, v: int = TOP) -> None:
        k.extend([v] * n)

    flat(61)
    at["exact"] = len(
        k
    )  # 정확히 −10% · 저점 동률 · 정확히 +5% · L_e 와 같은 종가 · 정확히 +10%
    k.extend([180000, 180000, 189000, 180000, 198000])
    flat(56, 198000)
    flat(61)
    at["flip_e"] = len(k)  # S + 60 = E 날 새 경보(같은 사례) · S + 62 새 사례
    k.append(179000)
    flat(59)
    k += [179000, TOP, 179000]
    at["late"] = len(k) - 1  # E − 1 조기 · E 확인
    flat(58, 179000)
    k += [188000, 197000]
    flat(61)
    at["s61"] = len(k)  # S + 61 새 사례 · 그 사례 E 날 무효화
    k.append(179000)
    flat(60)
    k += [179000, 188000]
    flat(58, 185000)
    k.append(178000)
    flat(61)
    at["mid"] = len(k)  # 중간 무효화 → 확인
    k += [179000, 188000, 170000, 187000]
    flat(57, 187000)
    flat(61)
    at["chain"] = len(k)  # E 날 조기(체결 없음) · E 날 고점 → 이어진 묶음 · 신호 미발생
    k.append(179000)
    flat(59, 179000)
    k += [190000, 180000, 171000]
    flat(60, 171000)
    flat(61)
    at["noexec"] = len(k)  # 체결 불가일(축소 체결일)
    k += [179000, 188000, 198000]
    flat(58, 198000)
    flat(61)
    at["segbreak"] = len(k)  # 구간 끊김
    k += [179000, 188000, 198000]
    flat(58, 198000)
    flat(30)
    return k, at


def _line(k: list[int], gap: bool = True) -> Line:
    days = [FX.iso(d) for d in KF.trading_dates(len(k), start=20200102)]
    ii = [v / 100 * 5.0 for v in k]
    oo = [x * (1 + 0.004 * ((i % 7) - 3)) if gap else x for i, x in enumerate(ii)]
    return Line(
        dates=days,
        k=list(k),
        kv=[v / 100 for v in k],
        I=ii,
        O=oo,
        row=[True] * len(k),
        ok=[True] * len(k),
        seg=[0] * len(k),
        check={},
    )


def _as_l(line: Line) -> dict:
    return {
        "d": line.dates,
        "k": line.k,
        "kv": line.kv,
        "I": line.I,
        "O": line.O,
        "row": line.row,
        "ok": line.ok,
        "seg": line.seg,
        "check": line.check,
    }


def both(line: Line) -> tuple[dict, dict]:
    cases = ST.build_cases(line)
    rows = [ST.evaluate(line, c) for c in cases if c["e"] is not None]
    main = {
        "counts": ST.counts(cases, line),
        "rows": rows,
        "spans": {s: ST.summarize(rows, s) for s in SPANS},
        "worked": ST.worked(line, cases, rows),
    }
    L = _as_l(line)
    cs = VC.cases(L)
    rv = [VC.row(L, c) for c in cs if c["e"] is not None]
    ver = {
        "counts": VC.counts(cs, L),
        "rows": rv,
        "spans": {s: VS.summary(rv, s) for s in SPANS},
        "worked": VS.worked(L, cs, rv),
    }
    return main, ver


def _diff(a: dict, b: dict) -> list[str]:
    bad: list[str] = []
    VF._cmp(json.loads(dumps(a)), json.loads(dumps(b)), "x", bad, [0])
    return bad


@pytest.fixture(scope="module")
def hard():
    k, at = hostile()
    line = _line(k)
    s_noexec = at["noexec"]
    line.ok[s_noexec + 1] = False  # 그 사례 축소 체결일
    line.seg = [0] * at["segbreak"] + [1] * (len(k) - at["segbreak"] - 10) + [2] * 10
    line.seg[at["segbreak"] + 5 :] = [2] * (len(k) - at["segbreak"] - 5)  # noqa: E203
    return line, at, both(line)


def test_hostile_path_hits_intended_edges(hard):
    line, at, (main, _) = hard
    rows = {line.dates.index(r["s"]): r for r in main["rows"]}
    ex = rows[at["exact"]]
    assert ex["class"] == "early_confirm" and ex["signals"]["invalid"] is None
    assert ex["signals"]["early"] == line.dates[at["exact"] + 2]  # 정확히 +5%
    assert ex["signals"]["confirm_a"] == line.dates[at["exact"] + 4]  # 정확히 +10%
    assert ex["signals"]["low_day"] == line.dates[at["exact"]]  # 저점 동률 = 앞날
    f = at["flip_e"]
    assert (
        f in rows and f + 60 not in rows and f + 62 in rows
    )  # E 날 새 경보 = 같은 사례
    late = rows[at["late"]]
    assert late["class"] == "early_open" and late["signals"]["confirm_a"] == late["e"]
    s61 = at["s61"] + 61
    assert at["s61"] in rows and s61 in rows
    assert (
        rows[s61]["signals"]["invalid"] == rows[s61]["e"]
        and rows[s61]["class"] == "early_open"
    )
    assert rows[at["mid"]]["class"] == "early_invalid"
    ch = rows[at["chain"]]
    assert ch["class"] == "early_on_e"
    nxt = rows[at["chain"] + 62]
    assert nxt["episode"] == ch["episode"] and nxt["class"] == "none"  # 이어진 묶음
    assert (
        rows[at["noexec"]]["evaluable"] is False
        and "체결 불가" in rows[at["noexec"]]["reason"]
    )
    assert (
        rows[at["segbreak"]]["evaluable"] is False
        and "구간" in rows[at["segbreak"]]["reason"]
    )
    eps = [r["episode"] for r in main["rows"]]
    assert eps == sorted(eps)  # 평가 불가 사례가 있어도 번호를 다시 매기지 않음
    assert {r["span"] for r in main["rows"]} == {"prep", "confirm"}


def test_hostile_path_main_equals_independent(hard):
    _, _, (main, ver) = hard
    assert main["counts"] == ver["counts"]
    assert _diff(main, ver) == []


def _walk_path(seed: int) -> list[int]:
    rng = np.random.default_rng(seed)
    v, out = 250000.0, []
    for i in range(900):
        r = rng.normal(0.0004, 0.011)
        if rng.random() < 0.012:
            r -= rng.uniform(0.03, 0.08)
        v = max(50000.0, v * (1 + r))
        out.append(int(round(v)))
    return out


@pytest.mark.parametrize("seed", range(10))
def test_random_paths_main_equals_independent(seed):
    line = _line(_walk_path(seed))
    rng = np.random.default_rng(1000 + seed)
    line.I = [x * (1 + rng.normal(0, 0.002)) for x in line.I]  # noqa: E741
    line.O = [x * (1 + rng.normal(0, 0.006)) for x in line.I]  # noqa: E741
    for t in rng.integers(0, len(line.k), size=3):
        line.ok[int(t)] = False
    main, ver = both(line)
    assert main["counts"] == ver["counts"]
    assert _diff(main, ver) == []
