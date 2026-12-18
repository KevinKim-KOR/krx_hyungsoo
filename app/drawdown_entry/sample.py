"""POC8-06 표본 — 입력 읽기 · 상황 분류 · 하락 구간과 묶음 · 연도별 나눔 · 원가격 창(PLAN §2 · §3-1).

J 뒤 가격은 '자료가 있나(행 · 체결 가능 · 연결 구간 · 분배락 상태)'만 본다. 값으로 쓰는 것은 J 까지의
코스피 정수 k 뿐이다(사건 · 장부는 events · ledger).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any, Optional

from app.box_grid import compare as C4
from app.drawdown_allocation import data as DAD
from app.drawdown_reentry import protocol as DP
from app.drawdown_reentry import signals as SG
from app.entry_timing import protocol as EP
from app.regime_compare import fx_verify as FV
from app.drawdown_entry import protocol as P

CheckRequired = P.CheckRequired
EV = ("교차대조 확인", "공시 적용일 확인")  # POC8-03 분배락 있음
NONE = ("없음 확인", "공시 확인 · 사건 없음")  # POC8-03 분배락 없음


def config(base: Path) -> DP.Config:
    """POC7-10 읽기 설정 — 경로를 모두 base 기준으로 넘긴다(모듈 위치 기본값을 쓰지 않음)."""
    b = Path(base)
    return DP.Config(
        db=b / P.SEALED_DB,
        file_sha=P.SEALED_FILE_SHA,
        content_sha=P.SEALED_CONTENT_SHA,
        kospi_src=b / P.KOSPI_SRC,
        kospi_sha=P.KOSPI_SHA,
        axis_end=P.AXIS_END,
        root=b / P.ROOT,
        repo=b,
        use_expected=False,
    )


def read_inputs(base: Path) -> dict[str, Any]:
    """코스피 고정 사본 · 봉인 069500(연결 · 원가격) · POC8-03 분배락 상태 — 해시 확인 뒤 해석."""
    b = Path(base)
    try:
        doc, etf, line = DAD.from_source(config(b))
        raw = FV.pinned_bytes(b / P.DIST, P.DIST_SHA)
        dist = FV.strict_json(raw)["dates"]
        cal, px, seal = C4.read_sealed(b / P.SEALED_DB)
    except (EP.CheckRequired, C4.CheckRequired, FV.VerifyStop, KeyError) as e:
        raise CheckRequired(f"입력 확인 필요: {type(e).__name__}: {e}"[:300]) from e
    cal, dd = list(cal), list(line.dates)
    if not dd or dd[0] not in cal or cal[cal.index(dd[0]) :] != dd:  # noqa: E203
        raise CheckRequired("봉인 원가격 달력의 공통 축 구간이 공통 축과 다름")
    if not isinstance(dist, dict):
        raise CheckRequired("분배락 상태 dates 형식")
    return {"doc": doc, "line": line, "dist": dist, "px": px, "seal": seal}


@dataclass
class Sample:
    dates: list[str]
    k: list[int]
    I: list[float]
    O: list[float]
    h60: list[Optional[int]]
    situ: list[str]  # check · out · weak · nonweak
    why: list[Optional[str]]  # 평가 결측 사유(None = 20일 평가 완비)
    cl: list[Optional[int]]  # 묶음 번호(범위 안인 날만)
    runs: list[tuple[int, int]]
    valid: list[int]  # 범위 안 · 20일 평가 완비
    span: dict[int, list[str]]  # 묶음 → [창 첫날, 창 끝날]

    def x(self, t: int) -> tuple[float, float]:
        """입력 x1 = k/H60 − 1 · x2 = k/k[J−5] − 1(정확 분수 → 실수)."""
        k, h = self.k, self.h60[t]
        assert h is not None
        x1 = Fraction(k[t], h) - 1
        x2 = Fraction(k[t], k[t - P.WEAK_LAG]) - 1
        return float(x1), float(x2)


def _situ(k: list[int], h60: list, defense: list, t: int) -> str:
    if h60[t] is None or t < P.WEAK_LAG:
        return "check"
    if not defense[t]:
        return "out"
    return "weak" if k[t] < k[t - P.WEAK_LAG] else "nonweak"


def _why(line: Any, t: int, n: int) -> Optional[str]:
    """20일 평가 결측 사유 — J ~ J+20 연결 종가(같은 연결 구간) · D1 합성 시가 체결 가능."""
    if t + P.H > n - 1:
        return "axis_end"
    seg0 = line.seg[t]
    if not all(DAD.close_ok(line, u, seg0) for u in range(t, t + P.H + 1)):
        return "close_or_seg"
    if not DAD.open_ok(line, t + 1):
        return "d1_open"
    return None


def classify(line: Any) -> Sample:
    d, k = list(line.dates), list(line.k)
    n = len(d)
    h60 = SG.peaks(k, P.PEAK_DAYS)
    dfn = SG.defense(k, P.PEAK_DAYS)
    situ = [_situ(k, h60, dfn, t) for t in range(n)]
    why = [_why(line, t, n) for t in range(n)]
    runs: list[tuple[int, int]] = []
    t = 0
    while t < n:
        if situ[t] in P.SITS:
            s = t
            while t + 1 < n and situ[t + 1] in P.SITS:
                t += 1
            runs.append((s, t))
        t += 1
    cl: list[Optional[int]] = [None] * n
    cid = -1
    for i, (s, e) in enumerate(runs):
        if i == 0 or s - runs[i - 1][1] > P.GAP:
            cid += 1
        for u in range(s, e + 1):
            cl[u] = cid
    valid = [t for t in range(n) if situ[t] in P.SITS and why[t] is None]
    span: dict[int, list[str]] = {}
    for t in valid:
        c = cl[t]
        assert c is not None
        lo, hi = span.get(c, [d[t], d[t + P.H]])
        span[c] = [min(lo, d[t]), max(hi, d[t + P.H])]
    return Sample(
        d, k, list(line.I), list(line.O), h60, situ, why, cl, runs, valid, span
    )


def crosses(s: Sample, c: int, split: str = P.SPLIT_B) -> bool:
    """묶음의 평가 창이 두 확인 구간 경계를 걸치나(전체에서 한 번 · 구간 하한에서 제외)."""
    lo, hi = s.span[c]
    return lo < split <= hi


def walk_forward(s: Sample) -> dict[int, dict[str, Any]]:
    """연도별 — 학습 = 같은 상황 유효 J 중 D20 < 시험 연도 첫 거래일 · 시험 = 그 연도 유효 J."""
    out: dict[int, dict[str, Any]] = {}
    for y in P.YEARS:
        first = next((t for t, x in enumerate(s.dates) if x[:4] == str(y)), None)
        if first is None:
            raise CheckRequired(f"시험 연도 {y} 첫 거래일이 축에 없음")
        row: dict[str, Any] = {"first": first}
        for sit in P.SITS:
            mine = [t for t in s.valid if s.situ[t] == sit]
            row[sit] = {
                "train": [t for t in mine if t + P.H < first],
                "test": [t for t in mine if s.dates[t][:4] == str(y)],
            }
        out[y] = row
    return out


def raw_windows(s: Sample, px: dict, dist: dict) -> dict[int, dict[str, Any]]:
    """유효 J 중 D1 ~ D20 이 원가격 확인 구간 안인 창 — 분배락 상태 · 원가격 네 값(D1 ~ D20)."""
    out: dict[int, dict[str, Any]] = {}
    for t in s.valid:
        days = s.dates[t + 1 : t + P.H + 1]  # noqa: E203
        if days[0] < P.RAW_FIRST or days[-1] > P.RAW_LAST:
            continue
        st = [(dist.get(x) or {}).get("status") for x in days]
        bars = [px.get(x) for x in days]
        ex = [x for x, v in zip(days, st) if v in EV]
        if any(v not in EV and v not in NONE for v in st):
            kind = "unknown"
        elif None in bars:
            kind = "missing"
        elif not ex:
            kind = "clean"
        else:
            kind = "d1_only" if ex == [days[0]] else "ex_d2_20"
        rows = [(x, *b) for x, b in zip(days, bars)] if None not in bars else []
        out[t] = {"kind": kind, "ex": ex, "bars": rows}
    return out


def _cl_count(s: Sample, ts: list[int]) -> int:
    return len({s.cl[t] for t in ts})


def counts(s: Sample, raw: dict[int, dict]) -> dict[str, Any]:
    """§2 사전 집계(날짜 · 상황 · 결측 · 묶음 · 나눔 · 원가격 창) — 결과 값 없음."""
    d = s.dates
    first = next(t for t, x in enumerate(s.situ) if x != "check")
    sc = Counter(s.situ)
    inscope = [t for t, x in enumerate(s.situ) if x in P.SITS]
    out: dict[str, Any] = {
        "axis": {"days": len(d), "first": d[0], "last": d[-1]},
        "first_decidable": d[first],
        "situ": {x: sc.get(x, 0) for x in ("check", "out", *P.SITS)},
        "valid": {x: sum(s.situ[t] == x for t in s.valid) for x in P.SITS},
        "incomplete": dict(
            sorted(Counter(s.why[t] for t in inscope if s.why[t]).items())
        ),
        "runs": len(s.runs),
        "clusters": len({c for c in s.cl if c is not None}),
    }
    out["by_period"] = {
        p: {
            x: sum(s.situ[t] == x and P.period(d[t]) == p for t in s.valid)
            for x in P.SITS
        }
        for p in ("prep", "A", "B")
    }
    yr = Counter((d[t][:4], s.situ[t]) for t in s.valid)
    years = sorted({y for y, _ in yr})
    out["by_year"] = {y: {x: yr.get((y, x), 0) for x in P.SITS} for y in years}
    cl: dict[str, Any] = {}
    for x in P.SITS:
        mine = [t for t in s.valid if s.situ[t] == x]
        row = {
            p: _cl_count(s, [t for t in mine if P.period(d[t]) == p])
            for p in ("prep", "A", "B")
        }
        ab = [t for t in mine if P.period(d[t]) in ("A", "B")]
        row["AB_once"] = _cl_count(s, ab)
        row["cross"] = len({s.cl[t] for t in ab if crosses(s, s.cl[t])})
        cl[x] = row
    out["clusters_by_situ"] = cl
    out["cross_2021"] = len(
        {s.cl[t] for t in s.valid if crosses(s, s.cl[t], P.SPLIT_A)}
    )
    wf = walk_forward(s)
    out["walk_forward"] = {
        str(y): {
            "first_day": d[r["first"]],
            **{
                x: {
                    "train": len(r[x]["train"]),
                    "test": len(r[x]["test"]),
                    "test_clusters": _cl_count(s, r[x]["test"]),
                }
                for x in P.SITS
            },
        }
        for y, r in wf.items()
    }
    out["final_fit"] = {x: out["valid"][x] for x in P.SITS}
    out["final_fit_last_j"] = d[max(s.valid)]
    rw: dict[str, Any] = {}
    for x in P.SITS:
        for p in ("A", "B"):
            ts = [t for t in raw if s.situ[t] == x and P.period(d[t]) == p]
            kinds = Counter(raw[t]["kind"] for t in ts)
            clean = [t for t in ts if raw[t]["kind"] == "clean"]
            rw[f"{x}:{p}"] = {
                "clean": len(clean),
                "clean_clusters": _cl_count(s, clean),
                **{
                    k: kinds.get(k, 0)
                    for k in ("d1_only", "ex_d2_20", "missing", "unknown")
                },
            }
    out["raw"] = rw
    out["raw_d1_only"] = [
        [d[t], d[t + 1], s.situ[t]] for t in sorted(raw) if raw[t]["kind"] == "d1_only"
    ]
    out["raw_clean"] = {
        x: {
            "days": sum(raw[t]["kind"] == "clean" and s.situ[t] == x for t in raw),
            "clusters": _cl_count(
                s, [t for t in raw if raw[t]["kind"] == "clean" and s.situ[t] == x]
            ),
        }
        for x in P.SITS
    }
    out["linked_from_2021"] = {
        x: sum(s.situ[t] == x and d[t] >= P.SPLIT_A for t in s.valid) for x in P.SITS
    }
    return out
