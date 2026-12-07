"""POC7-17 — 평가에 쓸 일봉 모으기(PLAN V2 §0 C1 · C4 · C7). 시세 DB 는 읽기 전용.

날짜마다 이 순서로 본다. 처음 걸리는 날에서 멈추고 그 앞날까지 평가한다.

1. 정규장 시각(예외일 표 · POC7-16 `session`) — 모르면 보류.
2. 확정 행 — 그날 장 마감 ≤ 받은 시각 ≤ 관찰 시각(판정 Q1). 그 뒤 날짜 행이 있으면 '자료 부족'(보류) ·
   없으면 '수신 기다림'(진행 중).
3. 값 — 시가 · 고가 · 저가 · 종가가 모두 양수이고 서로 맞음.
4. 분배락 확인 — 기준일 다음 날 ~ 그날의 거래일이 확인 기간(POC7-16 근거 · POC7-17 연장 기록 합집합) 안 ·
   그 사이 분배락이 없음.
5. 가격 근거 — 같은 종목 · 출처의 근거 기록에 그날 네 값이 모두 같게 있음(이어받기 · 판정 Q8).
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Mapping, Optional, Sequence

from app.grid_paper.records import Evidence, check_bar
from app.grid_paper.replay import Bar
from app.market_briefing.calendar import TradingCalendar, is_fallback_trading_day
from app.range_paper import inputs as IN
from app.range_paper.availability import KST, Batch, parse_time, session

TICKER = IN.TICKER
DB = IN.DB

PROGRESS, HOLD, END = "progress", "hold", "end"


@dataclass(frozen=True)
class PRow:
    day: str
    open: Optional[float]
    high: Optional[float]
    low: Optional[float]
    close: Optional[float]
    fetched_at: str
    source: str

    def values(self) -> Optional[tuple[float, float, float, float]]:
        v = (self.open, self.high, self.low, self.close)
        if any(
            isinstance(x, bool) or not isinstance(x, (int, float)) or not x > 0
            for x in v
        ):
            return None
        o, h, lo, c = (float(x) for x in v)  # type: ignore[arg-type]
        return (o, h, lo, c) if check_bar(o, h, lo, c) else None


@dataclass(frozen=True)
class Stop:
    kind: str  # 진행 중 · 보류 · 끝 날짜
    day: Optional[str]
    reason: str
    needed: tuple[str, ...] = ()  # 가격 근거 · 분배락 확인이 필요한 날짜


@dataclass
class Coverage:
    """분배락 확인 기간(합집합) · 분배락 날짜(합집합)."""

    spans: list[tuple[str, str]] = field(default_factory=list)
    ex_dates: set[str] = field(default_factory=set)

    def covers(self, day: str) -> bool:
        return any(a <= day <= b for a, b in self.spans)

    def through(self) -> Optional[str]:
        return max((b for _, b in self.spans), default=None)


def read_rows(root: Path, start: str = "2000-01-01") -> dict[str, PRow]:
    """069500 의 `start` 이후 행(읽기 전용 `mode=ro`)."""
    db = root / DB
    if not db.is_file():
        raise IN.InputError(f"시세 DB 가 없음: {DB}")
    uri = db.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as con:
        cur = con.execute(
            "SELECT date, open, high, low, close, fetched_at, source FROM etf_daily_price"
            " WHERE ticker = ? AND date >= ? ORDER BY date",
            (TICKER, start),
        )
        return {r[0]: PRow(*r) for r in cur.fetchall()}


def batch_of(rows: Mapping[str, PRow], obs: datetime) -> Optional[str]:
    """자료판 = 관찰 시각까지 받은 이 종목 행의 가장 늦은 받은 시각(갱신하면 바뀐다).
    관찰 시각 뒤에 받은 행은 화면이 쓰지 않으므로(`closed_row`) 자료판에도 넣지 않는다 — 자료판 ≤ 관찰 시각."""
    best: Optional[tuple[datetime, str]] = None
    for r in rows.values():
        t = parse_time(r.fetched_at)
        if t is not None and t <= obs and (best is None or t > best[0]):
            best = (t, r.fetched_at)
    return best[1] if best else None


def is_trading(day: str, cal: Optional[TradingCalendar]) -> bool:
    """거래일 파일이 그 해를 덮으면 그것 · 아니면 공통 거래일 계약(평일 · 5월 1일 · 12월 31일 휴장 · 사용자 확정 ·
    `app.market_briefing.calendar.is_fallback_trading_day`) — 공통 `check_trading_day` 와 같은 규칙(파일 우선).
    이 도구의 거래일 판정은 이 한 곳뿐이다. 읽는 곳은 거래일을 다시 판정하지 않는다(파일이 나중에 바뀔 수 있음).
    """
    d = date.fromisoformat(day)
    if cal is not None and cal.covers(d.year):
        return day in cal.days
    return is_fallback_trading_day(d)


def next_day(day: str, cal: Optional[TradingCalendar]) -> str:
    d = date.fromisoformat(day)
    for _ in range(30):
        d += timedelta(days=1)
        if is_trading(d.isoformat(), cal):
            return d.isoformat()
    raise IN.InputError("30일 안에 다음 거래일이 없음")


def first_open_after(
    t: datetime, cal: Optional[TradingCalendar]
) -> tuple[str, datetime]:
    """시각 `t` 뒤 첫 정규장 (거래일, 시가 시각). 예외일 시각을 모르면 InputError."""
    day = t.astimezone(KST).date().isoformat()
    if not is_trading(day, cal):
        day = next_day(day, cal)
    for _ in range(30):
        s = session(day)
        if s is None:
            raise IN.InputError(f"{day} 정규장 시각 미확인")
        if s[0] > t:
            return day, s[0]
        day = next_day(day, cal)
    raise IN.InputError("다음 정규장을 찾지 못함")


def closed_row(row: PRow, obs: datetime) -> bool:
    """그날 장 마감 ≤ 받은 시각 ≤ 관찰 시각."""
    s, got = session(row.day), parse_time(row.fetched_at)
    return s is not None and got is not None and s[1] <= got <= obs


def latest_closed(rows: Mapping[str, PRow], obs: datetime) -> Optional[PRow]:
    """관찰 시각에 확정된(장 마감 뒤 받은) 가장 늦은 행 · 값이 맞는 행만."""
    for day in sorted(rows, reverse=True):
        r = rows[day]
        if closed_row(r, obs) and r.values() is not None:
            return r
    return None


def coverage(batches: Mapping[str, Batch], evidence: Sequence[Evidence]) -> Coverage:
    cov = Coverage()
    for b in batches.values():
        cov.spans.append((b.ex_from, b.ex_through))
        cov.ex_dates.update(b.ex_dates)
    for e in evidence:
        if e.ex_check is not None:
            cov.spans.append((e.ex_check.start, e.ex_check.through))
            cov.ex_dates.update(e.ex_check.ex_dates)
    return cov


def raw_index(
    evidence: Sequence[Evidence],
) -> dict[tuple[str, str], list[tuple[float, float, float, float]]]:
    """(날짜, 출처) → 근거 기록의 네 값 목록."""
    idx: dict[tuple[str, str], list[tuple[float, float, float, float]]] = {}
    for e in evidence:
        for day, v in e.rows.items():
            idx.setdefault((day, e.source), []).append(v)
    return idx


def is_raw(row: PRow, idx: Mapping[tuple[str, str], list]) -> bool:
    v = row.values()
    if v is None:
        return False
    return any(
        all(IN.same_price(a, b) for a, b in zip(v, known))
        for known in idx.get((row.day, row.source), ())
    )


def _dec(x: float) -> Decimal:
    return Decimal(repr(x))


def _needed(
    rows: Mapping[str, PRow],
    since: str,
    obs: datetime,
    idx: Mapping,
    cov: Coverage,
) -> tuple[str, ...]:
    """`since` 부터 확정 행 가운데 가격 근거 또는 분배락 확인이 없는 날짜."""
    return tuple(
        d
        for d in sorted(rows)
        if d >= since
        and closed_row(rows[d], obs)
        and rows[d].values() is not None
        and (not is_raw(rows[d], idx) or not cov.covers(d))
    )


def collect(
    rows: Mapping[str, PRow],
    *,
    base: str,
    start: str,
    end: Optional[str],
    obs: datetime,
    cal: Optional[TradingCalendar],
    idx: Mapping,
    cov: Coverage,
) -> tuple[list[Bar], Stop]:
    """기준일 `base` · 첫 평가일 `start` ~ 끝 날짜(없으면 쓸 수 있는 마지막 확정 종가)의 일봉과 멈춘 이유."""
    today = obs.astimezone(KST).date().isoformat()
    last_row = max(rows) if rows else None
    bars: list[Bar] = []
    # 기준일 다음 날 ~ 첫 평가일 앞 거래일(전향 계획의 빈 날)도 분배락 확인 대상 — 첫 평가일 값이 준비됐을 때 본다
    gap: list[str] = []
    g = next_day(base, cal)
    while g < start:
        gap.append(g)
        g = next_day(g, cal)
    d = start
    while True:
        if end is not None and d > end:
            return bars, Stop(END, end, "끝 날짜까지 평가")
        if d > today:
            return bars, Stop(PROGRESS, d, f"{_md(d)} 장 마감 뒤 확정 자료로 평가")
        s = session(d)
        if s is None:
            return bars, Stop(HOLD, d, f"{_md(d)} 정규장 시각 미확인")
        later = last_row is not None and last_row > d
        row = rows.get(d)
        if obs < s[1] and not later:
            return bars, Stop(
                PROGRESS, d, f"{_md(d)} 장 마감({s[1]:%H:%M}) 뒤 확정 자료로 평가"
            )
        if row is None:
            if later:
                return bars, Stop(HOLD, d, f"{_md(d)} 시세 행 없음(자료 부족)")
            return bars, Stop(PROGRESS, d, f"{_md(d)} 확정 시세 수신 기다림")
        if not closed_row(row, obs):
            got = parse_time(row.fetched_at)
            if got is not None and got > obs:
                return bars, Stop(HOLD, d, f"{_md(d)} 관찰 시각 뒤에 받은 자료만 있음")
            if later:
                return bars, Stop(
                    HOLD, d, f"{_md(d)} 장 마감 전에 받은 행만 있음(자료 부족)"
                )
            return bars, Stop(
                PROGRESS, d, f"{_md(d)} 확정 시세 수신 기다림(장 마감 전에 받은 행)"
            )
        v = row.values()
        if v is None:
            return bars, Stop(
                HOLD, d, f"{_md(d)} 시가 · 고가 · 저가 · 종가가 비었거나 서로 맞지 않음"
            )
        for x in gap:
            if not cov.covers(x):
                return bars, Stop(
                    HOLD,
                    x,
                    f"{_md(x)} 분배락 확인 기간 밖",
                    _needed(rows, x, obs, idx, cov),
                )
            if x in cov.ex_dates:
                return bars, Stop(HOLD, x, f"기준일 뒤 분배락 {_md(x)}")
        gap = []
        if d in cov.ex_dates and d > base:
            return bars, Stop(HOLD, d, f"기준일 뒤 분배락 {_md(d)}")
        raw, covered = is_raw(row, idx), cov.covers(d)
        if not (raw and covered):
            what = (
                "가격 근거"
                if covered
                else "분배락 확인" if raw else "분배락 확인 · 가격 근거"
            )
            return bars, Stop(
                HOLD, d, f"{_md(d)} {what} 필요", _needed(rows, d, obs, idx, cov)
            )
        bars.append(Bar(d, *(_dec(x) for x in v)))
        d = next_day(d, cal)


def _md(day: str) -> str:
    dd = date.fromisoformat(day)
    return f"{dd.month}/{dd.day}({'월화수목금토일'[dd.weekday()]})"


def md(day: Optional[str]) -> str:
    return _md(day) if day else ""
