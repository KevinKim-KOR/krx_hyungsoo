"""POC8-01 전향 모의 — 거래일 · 시세 읽기 · 주간 판단 기록(check) · 개장 전 보고 연결(report)(관측 기준 · PLAN 판정 2026-12-10).

기록 형식 · 엄격 읽기 · 상태 · 실제 개장 · 잠금 · 쓰기 = forward_records.py(FR).

```text
판단일 J   그 주(ISO 월 ~ 일) 마지막 실제 거래일 · 거래일 = 거래일 목록(그 해 파일이 있으면) → 없으면 평일 기준
           지난 날 = 시세 DB 실제 행으로 확인: 목록 해 = 목록 날마다 코스피 행 · 목록 없는 해 = 069500 행만 있으면 결측 ·
           두 시세 모두 없고 두 시세에 뒤 날짜 행이 있으면 휴장 · 판단이 안 되면 자료 미확보(대기 · 다시 확인 가능)
확인 구간   분류가 쓰는 코스피 행 전부 = 시세 DB 첫 코스피 행 ~ J 가 든 주 끝(사례 사슬이 첫 행부터 이어져 앞 행도 결과를 바꿈)
자료 시각   시세 DB 모든 행의 받은 시각을 읽을 수 있고 명령 요청 시각 이하(read_market · 세 명령 모두 · 아니면 확인 필요)
확정 종가   그날이 끝난 뒤(다음 날 00:00 KST 이후) 받은 행만(settled · 쓰기 · 읽기 같은 함수) · 아니면 자료 미확보
분류       J 까지 확정 코스피 종가 → POC8-01 regimes.cases · classify 그대로(반등 우선)
예정 개장   J 뒤 첫 거래일 09:00 KST(특별 개장 시각 자료 없음 → 09:00 · 실제 개장보다 늦게 잡지 않음)
실제 개장   opened = 예정 · 지금 거래일 자료의 J 뒤 첫 거래일 · J 뒤 첫 시세 행 중 가장 이른 날 09:00(세 명령 같은 함수)
한 실행     check · report · score 는 기록 폴더 잠금(기다리지 않음) 안에서만 읽고 쓴다(다른 실행 = 확인 필요)
기록       weeks/<월요일>/<n>.json(본문) → 이름을 얻은 뒤 잰 시각으로 <n>.seal.json(본문 해시)
           → 두 파일을 다 쓴 뒤 다시 잰 시각이 실제 개장 정각 · 뒤면 report.json(도구 기록 · 개장 뒤 확인)
           → 아니면 개장 전 개발 대화 보고(판단일 · 두 sha256) → report 로 report.json(대화 보고 · 보고 없음)
전향 확정   반등 · 확정 파일 시각 < 실제 개장 · 다 쓴 뒤 시각 < 개장 · 확정 파일 시각 ≤ 대화 보고 시각 < 실제 개장 · 해시
           확정 파일 · 다 쓴 뒤 시각 · 보고 시각이 정각이거나 뒤 = 개장 뒤 확인 · 보고 없음 = 확정 근거 미확보
```
"""

from __future__ import annotations

import math
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Optional

from app.entry_timing.protocol import dumps
from app.market_briefing import calendar as CAL
from app.regime_compare import protocol as P
from app.regime_compare.forward_records import (
    FIRST_WEEK,
    KST,
    OPEN,
    SCHEMA,
    BODY_KEYS,
    WHY,
    _need,
    _report,
    _seal,
    _utc,
    all_views,
    classify,
    day,
    first_case,
    iso,
    locked,
    monday,
    parse_body,
    read_raw,
    settled,
    sha,
    view,
    when,
    write_new,
)
from app.regime_compare.protocol import HOLD, CheckRequired

KOSPI_SQL = (
    "SELECT date, close, source, created_at FROM market_benchmark_daily_price"
    " WHERE benchmark_id = 'KOSPI' ORDER BY date"
)
ETF_SQL = (
    "SELECT date, open, close, source, fetched_at FROM etf_daily_price"
    " WHERE ticker = ? ORDER BY date"
)
FINAL = ("not_met", "after_open", "report_wait", "forward", "unproven")


@dataclass(frozen=True)
class FConfig:
    root: Path = P.REPO / "state/ml/research/poc8_01_forward"
    market_db: Path = P.REPO / P.MARKET_DB
    cal_dir: Path = P.REPO / "state/market_meta"


@dataclass
class Market:
    kospi: list = field(default_factory=list)  # [date, close, source, created_at]
    etf: list = field(default_factory=list)  # [date, open, close, source, fetched_at]


def clock() -> datetime:
    return datetime.now(KST)


def default_week(today: date) -> date:
    """이미 금요일에 이른 가장 최근 주(주말 · 월요일 아침 점검 = 앞 주)."""
    d = today
    while d.weekday() != 4:
        d -= timedelta(days=1)
    return monday(d)


# ── 거래일 ─────────────────────────────────────────────────────────────────


class Days:
    """거래일 목록(그 해 파일) → 평일 기준(사용자 확정 계약)."""

    def __init__(self, cal: Optional[CAL.TradingCalendar], base: Path) -> None:
        self.cal, self.base = cal, base  # base = load_calendar 에 준 폴더(절대 경로)

    def listed(self, d: date) -> bool:
        return self.cal is not None and self.cal.covers(d.year)

    def trading(self, d: date) -> bool:
        if self.listed(d):
            return d.isoformat() in self.cal.days  # type: ignore[union-attr]
        return CAL.is_fallback_trading_day(d)

    def after(self, d: date, n: int) -> list[list[str]]:
        """d 뒤 n 거래일 · [날짜, 근거(list · weekday)]."""
        out, x = [], d
        while len(out) < n:
            x += timedelta(days=1)
            if self.trading(x):
                out.append([x.isoformat(), "list" if self.listed(x) else "weekday"])
        return out

    def meta(self) -> dict[str, Any]:
        """적용한 거래일 자료 = 파일 이름 · 해 · 적용한 날짜 집합 해시(읽은 그 내용 · 파일을 다시 읽지 않음 · F9)."""
        if self.cal is None:
            return {"files": [], "years": [], "days_sha256": None}
        return {
            "files": self._names(),
            "years": list(self.cal.covered_years),
            "days_sha256": sha(dumps(sorted(self.cal.days))),
        }

    def _names(self) -> list[str]:
        """load_calendar 가 str(폴더 / 이름) 을 ',' 로 이은 값 → 이름(경로 · 이름에 쉼표가 있어도 · 이름엔 '/' 없음)."""
        sp, pre = self.cal.source_path, str(self.base / "_")[:-1]  # type: ignore[union-attr]
        names = sp[len(pre) :].split("," + pre)  # noqa: E203
        ok = sp.startswith(pre) and ",".join(pre + n for n in names) == sp
        _need(ok and all(names), f"거래일 자료 파일 이름을 읽을 수 없음({sp})")
        return sorted(names)


def resolve(days: Days, mk: Market, first: date, last: date) -> dict[str, Any]:
    """[first, last] 의 날마다 거래 · 휴장 · 결측을 실제 행으로 확인."""
    kset = {r[0] for r in mk.kospi}
    eset = {r[0] for r in mk.etf}
    klast = mk.kospi[-1][0] if mk.kospi else ""
    elast = mk.etf[-1][0] if mk.etf else ""
    trade, hol, bad = [], [], []
    d = first
    while d <= last:
        s, want = d.isoformat(), days.trading(d)
        if days.listed(d):
            if want and s in kset:
                trade.append(s)
            elif want:
                bad.append(f"{s} 거래일 목록에 있는데 코스피 행 없음")
            elif s in kset:
                bad.append(f"{s} 거래일 목록에 없는데 코스피 행 있음")
        elif s in kset:
            trade.append(s)
        elif want and s in eset:
            bad.append(f"{s} 069500 행만 있고 코스피 행 없음")
        elif want and klast > s and elast > s:
            hol.append([s, "거래일 목록 없음 · 두 시세 모두 행 없음 · 뒤 날짜 행 있음"])
        elif want:
            bad.append(f"{s} 코스피 · 069500 행 없음(아직 · 휴장 판단 불가)")
        d += timedelta(days=1)
    return {"trade": trade, "holidays": hol, "problems": bad}


# ── 시세 DB(읽기 전용 · 한 읽기) ───────────────────────────────────────────


def read_market(path: Path, at: datetime) -> Market:
    """한 읽기 · 모든 행의 받은 시각 = 읽을 수 있고 요청 시각(at) 이하(확인할 때 이미 받은 자료만)."""
    p = Path(path)
    if not p.is_file():
        raise CheckRequired(f"시세 DB 없음: {p}")
    with closing(sqlite3.connect(f"{p.resolve().as_uri()}?mode=ro", uri=True)) as con:
        con.execute("BEGIN")
        kos = con.execute(KOSPI_SQL).fetchall()
        etf = con.execute(ETF_SQL, (P.BENCH,)).fetchall()
        con.execute("COMMIT")
    for name, rows in (("코스피", kos), ("069500", etf)):
        ds = [r[0] for r in rows]
        if any(day(d) is None for d in ds) or ds != sorted(set(ds)):
            raise CheckRequired(f"시세 DB {name} 날짜 형식 · 순서 · 중복")
    for d, c, _, _ in kos:
        if not isinstance(c, (int, float)) or not math.isfinite(c) or c <= 0:
            raise CheckRequired(f"시세 DB 코스피 {d} 종가가 양수가 아님")
    for name, rows in (
        ("코스피", [(r[0], r[3]) for r in kos]),
        ("069500", [(r[0], r[4]) for r in etf]),
    ):
        for d, got in rows:
            t = when(_utc(got))
            _need(t is not None, f"시세 DB {name} {d} 받은 시각을 읽을 수 없음({got})")
            _need(
                t <= at, f"시세 DB {name} {d} 를 확인 시각({iso(at)}) 뒤에 받음({got})"
            )
    return Market(kospi=[list(r) for r in kos], etf=[list(r) for r in etf])


def evidence(cfg: FConfig, at: datetime) -> tuple[Days, Market]:
    """지금 증거 = (거래일 자료, 그 시각까지 받은 시세) · 세 명령이 같은 함수로 읽는다."""
    base = Path(cfg.cal_dir).absolute()
    return Days(CAL.load_calendar(base), base), read_market(cfg.market_db, at)


# ── 판단 본문 ───────────────────────────────────────────────────────────────


def build(
    mon: date, mk: Market, days: Days, at: datetime, n: int, prev: Any
) -> dict[str, Any]:
    sun = mon + timedelta(days=6)
    body: dict[str, Any] = dict.fromkeys(BODY_KEYS)
    body.update(schema=SCHEMA["week"], week=[mon.isoformat(), sun.isoformat()], n=n)
    body.update(requested_at=iso(at), status="no_data", calendar=days.meta())
    body.update(problems=[], holidays=[], used=[], prev=prev)
    wk = resolve(days, mk, mon, sun)
    body["holidays"] = wk["holidays"]
    if wk["problems"] or not wk["trade"]:
        body["problems"] = wk["problems"] or ["그 주 거래일 행 없음"]
        return body
    j = wk["trade"][-1]
    used = [r for r in mk.kospi if r[0] <= j]
    start = used[0][0]  # 확인 구간 = 분류가 쓰는 첫 행부터(사례 사슬)
    back = resolve(days, mk, day(start), sun)  # type: ignore[arg-type] · 판단일 뒤 같은 주 휴장 포함
    body["holidays"] = back["holidays"]
    if back["problems"]:
        body["problems"] = back["problems"]
        return body
    late = [
        f"{r[0]} 코스피 행을 그날이 끝나기 전에 받음({r[3]} · 확정 종가 아님)"
        for r in used
    ]
    late = [x for x, r in zip(late, used) if not settled(r[0], r[3])]
    if late:
        body["problems"] = late
        return body
    pairs = [[r[0], r[1], r[3]] for r in used]  # 날짜 · 종가 · 받은 시각
    etf = [r for r in mk.etf if r[0] <= j]
    kos = {"rows": len(pairs), "first": pairs[0][0], "last": j}
    kos.update(sha256=sha(dumps(pairs)), sources=sorted({str(r[2]) for r in used}))
    kos["max_created_at"] = max(str(r[3]) for r in used)
    etf_at = max((str(r[4]) for r in etf), default=None)
    etf_info = {"last": etf[-1][0] if etf else None, "max_fetched_at": etf_at}
    body.update(j=j, used=pairs, kospi=kos, etf=etf_info)
    cls = classify(pairs)
    nxt = days.after(day(j), HOLD)  # type: ignore[arg-type]
    body["cls"] = cls
    body["status"] = "rebound" if cls["regime"] == "rebound" else "not_met"
    body["open_at"] = iso(datetime.combine(day(nxt[0][0]), OPEN, KST))  # type: ignore
    body["planned"] = {"days": [x[0] for x in nxt], "basis": [x[1] for x in nxt]}
    return body


# ── 명령 ────────────────────────────────────────────────────────────────────


def check(
    cfg: FConfig, week: Optional[date] = None, now: Callable[[], datetime] = clock
) -> dict[str, Any]:
    """주간 판단 기록 — 거절은 모두 쓰기 앞 · 주마다 한 번(자료 미확보 · 중단만 다시) · 전향 확정 뒤 = 조회."""
    at = now()
    iso(at)
    today = at.astimezone(KST).date()
    mon = monday(week) if week is not None else default_week(today)
    _need(mon >= FIRST_WEEK, f"관측 기준 첫 주({FIRST_WEEK}) 전 주")
    _need(mon + timedelta(days=4) <= today, f"{mon} 주가 아직 금요일에 이르지 않음")
    ev = evidence(cfg, at)
    with locked(cfg.root, True):
        return _check(cfg, mon, at, now, ev)


def _check(cfg: FConfig, mon: date, at: datetime, now: Callable, ev: Any) -> dict:
    views = all_views(cfg.root, ev)
    fwd = first_case(views, mon)
    if fwd:
        return summary(fwd, "already_forward")
    wait = [x["monday"] for x in views if x["state"] == "report_wait"]
    wait = [m for m in wait if m < mon.isoformat()]
    _need(not wait, f"앞 주({wait[:1]}) 개장 전 보고 연결(report) 먼저")
    v = next((x for x in views if x["monday"] == mon.isoformat()), None)
    v = v or view(cfg.root, mon, ev)
    _need(v["state"] != "damaged", f"{mon} 주 기록 손상: {v.get('error')}")
    if v["state"] in FINAL:
        return summary(v, "already")
    days, mk = ev
    root, d = Path(cfg.root), Path(cfg.root) / "weeks" / mon.isoformat()
    n, prev = 1, None
    if v["state"] == "interrupted":
        last = v["last"]
        again = build(mon, mk, days, at, last["n"], last["body"]["prev"])
        if {**again, "requested_at": 0} == {**last["body"], "requested_at": 0}:
            braw = read_raw(d / f"{last['n']}.json")
            _need(sha(braw) == last["body_sha"], f"{mon} 주 본문이 읽는 사이 바뀜")
            _seal(root, mon, last["body"], braw, now, ev)
            return summary(view(root, mon, ev), "sealed_retry")
        n, prev = last["n"] + 1, _prev(last, WHY[1])
    elif v["state"] == "no_data":
        n, prev = v["last"]["n"] + 1, _prev(v["last"], WHY[0])
    body = build(mon, mk, days, at, n, prev)
    write_new(d / f"{n}.json", body, lambda raw: parse_body(raw, mon, n))
    braw = read_raw(d / f"{n}.json")
    _seal(root, mon, body, braw, now, ev)  # 본문이 이름을 얻은 뒤 잰 시각부터
    return summary(view(root, mon, ev), "written")


def _prev(last: dict[str, Any], why: str) -> dict[str, Any]:
    return {"n": last["n"], "sha256": last["body_sha"], "why": why}


def report(cfg, week, at, ref, body_sha=None, seal_sha=None, now=clock) -> dict:
    """보고 연결 — 보고 시각 = 대화에 남긴 시각 · 그때 보고한 두 해시가 파일과 같을 때만.

    보고 시각 < 실제 개장(지금 증거) = 전향 · 정각 · 뒤 = 개장 뒤 확인 · at=None = 보고 없음 → 확정 근거 미확보.
    """
    mon, t = monday(week), now()
    ev = evidence(cfg, t)
    with locked(cfg.root, False):
        v = view(cfg.root, mon, ev)
        _need(
            v["state"] == "report_wait", f"{mon} 주 보고 연결 대상 아님({v['state']})"
        )
        last = v["last"]
        if at is None:
            body_sha, seal_sha = last["body_sha"], last["seal_sha"]
        _need(at is None or iso(at) <= iso(t), "보고 시각이 지금보다 뒤")
        ok = body_sha == last["body_sha"] and seal_sha == last["seal_sha"]
        _need(ok, "보고한 해시가 기록과 다름")
        _report(cfg.root, mon, last, at, "none" if at is None else "chat", ref)
        return summary(view(cfg.root, mon, ev), "reported")


def summary(v: dict[str, Any], result: str) -> dict[str, Any]:
    last = v.get("last") or {}
    b = last.get("body") or {}
    out = {"result": result, "monday": v["monday"], "state": v["state"]}
    out.update(
        {k: b.get(k) for k in ("j", "status", "problems", "cls", "open_at", "planned")}
    )
    out.update(n=last.get("n"), body_sha256=last.get("body_sha"))
    out.update(seal_sha256=last.get("seal_sha"), report=v.get("report"))
    out.update(report_sha256=v.get("report_sha"), error=v.get("error"))
    out["opened"] = v.get("opened")
    return out
