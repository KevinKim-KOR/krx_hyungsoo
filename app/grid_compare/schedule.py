"""POC8-08 정규장 일정 — 확인된 일정만 쓴다(PLAN 판정 §3 · PLAN §7-2 '새 일정 계약').

- '연도 파일이 없으면 평일로 확정'을 쓰지 않는다. 다음 정규장의 날짜와 시각이 확인될 때만 그날을 시작 시가로 고정한다.
- 확인 근거: ① 기존 거래일 파일(`state/market_meta/krx_trading_days_*.csv` · 그 해 전체)
  ② 기존 정규장 예외 시각 표(`range_paper.availability.EXCEPTION_HOURS`) ③ 아래 '확인된 거래소 일정' 표.
- 확인 범위 밖 날 = 'unknown'(거래일 · 개장 시각 확인 필요). 주말은 늘 휴장.
- POC7-17 일정 함수(`grid_paper.prices`) · 공통 거래일 계약(평일 fallback)은 바꾸지 않고 부르지도 않는다.
"""

from __future__ import annotations

import csv
import hashlib
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Mapping, Optional

from app.market_briefing.calendar import CALENDAR_GLOB, parse_date
from app.range_paper import availability as AV
from app.range_paper.availability import KST, parse_time

VERSION = "poc8_08_schedule_v1"
CAL_DIR = Path("state/market_meta")
OPEN, CLOSED, UNKNOWN = "open", "closed", "unknown"

# 확인된 거래소 일정(날짜 → (None = 휴장 · (개장, 마감) = 정규장, 출처, 확인일)).
_KRX_NOTICE = (
    "한국거래소 공지(2026-12-17) 「연말 휴장일 : 2026. 12. 31(목)」 · "
    "「2027년 연초 개장일(1.4, 월) … 정규장은 개장시각만 1시간 연기 : 10:00~15:30」"
)
_CHECKED = "2026-12-23"
CONFIRMED: dict[str, tuple[Optional[tuple[time, time]], str, str]] = {
    "2026-12-31": (None, _KRX_NOTICE, _CHECKED),
    "2027-01-01": (
        None,
        _KRX_NOTICE + " · 연초 개장일이 1/4 이므로 1/1 휴장",
        _CHECKED,
    ),
    "2027-01-04": ((time(10, 0), time(15, 30)), _KRX_NOTICE, _CHECKED),
}
SEARCH_DAYS = 31


class Unconfirmed(ValueError):
    """거래일 · 개장 시각이 확인되지 않은 날 — 추측하지 않고 멈춘다."""

    def __init__(self, day: str) -> None:
        super().__init__(f"{day} 거래일 · 개장 시각 확인 필요")
        self.day = day


Pair = tuple[time, time]


def _pair(v: Optional[Pair]) -> Optional[list[str]]:
    return None if v is None else [v[0].isoformat(), v[1].isoformat()]


def _hours(
    confirmed: Mapping[str, Optional[Pair]],
    exceptions: Mapping[str, Optional[Pair]],
    normal: Pair,
    day: str,
) -> Optional[Pair]:
    """정규장인 날의 (개장, 마감) — 확인 표 → 예외 시각 표 → 보통 시각. 시각을 모르면 None.

    판정(`Schedule.session`)과 기록 근거로 다시 정하기(`hours_in`)가 이 한 곳을 쓴다."""
    if day in confirmed:
        return confirmed[day]
    if day in exceptions:
        return exceptions[day]
    return normal


@dataclass(frozen=True)
class Schedule:
    """한 요청의 정규장 일정 — 읽는 순간의 거래일 파일 · 확인 표 · 예외 시각 표 · 보통 시각을 한 번에 붙잡는다.

    판정과 기록에 남기는 일정 근거가 같은 값이다(검증자 r2 F4 · 반박 검토 · PLAN §7-2 확인 근거 ① ~ ③)."""

    file_days: frozenset[str]
    file_years: tuple[int, ...]
    files: tuple[tuple[str, str], ...]  # (저장소 기준 경로, sha256)
    confirmed: Mapping[str, tuple[Optional[Pair], str, str]] = field(
        default_factory=lambda: dict(CONFIRMED), hash=False
    )
    exceptions: Mapping[str, Optional[Pair]] = field(
        default_factory=lambda: dict(AV.EXCEPTION_HOURS), hash=False
    )
    normal: Pair = field(default_factory=lambda: AV.NORMAL_HOURS)

    @classmethod
    def load(cls, root: Path) -> "Schedule":
        """거래일 파일을 파일마다 한 번 읽고, 그 바이트로 날짜와 해시를 함께 만든다(검증자 r2 F4).

        한 요청은 이 일정 하나로 가격판 · 앞으로 모의 기준 · 계획 시작점 · 평가 · 기록의 일정 근거를 모두 정한다.
        읽는 규칙은 공통 `load_calendar` 와 같다(파일 이름 · `date` 머리 칸 · `YYYY-MM-DD` 행만 · 여러 파일 합침).
        파일이 없거나 · 하나라도 읽지 못하거나 · 형식이 맞지 않는 행이 하나라도 있으면 파일 범위를 확인 범위로 치지 않는다.
        """
        none = cls(frozenset(), (), ())
        base = root / CAL_DIR
        if not base.is_dir():
            return none
        days: set[str] = set()
        files = []
        for path in sorted(base.glob(CALENDAR_GLOB)):
            try:
                raw = path.read_bytes()
                rows = list(csv.DictReader(raw.decode("utf-8").splitlines()))
            except (OSError, UnicodeDecodeError, csv.Error):
                return none
            if not rows or "date" not in rows[0]:
                return none
            for r in rows:
                d = (r.get("date") or "").strip()
                if d and parse_date(d) is not None:
                    days.add(d)
                elif d:
                    return none
            files.append((str(CAL_DIR / path.name), hashlib.sha256(raw).hexdigest()))
        if not days:
            return none
        years = tuple(sorted({int(d[:4]) for d in days}))
        return cls(frozenset(days), years, tuple(files))

    def evidence(self) -> dict[str, Any]:
        """기록에 남길 일정 근거 — 판 · 거래일 파일 해시 · 확인 표 · 예외 시각 표 · 보통 시각(판정에 쓴 값 그대로)."""
        return {
            "version": VERSION,
            "files": [{"path": p, "sha256": h} for p, h in self.files],
            "file_years": list(self.file_years),
            "confirmed": {
                d: {"hours": _pair(v[0]), "source": v[1], "checked": v[2]}
                for d, v in sorted(self.confirmed.items())
            },
            "exceptions": {d: _pair(v) for d, v in sorted(self.exceptions.items())},
            "normal": _pair(self.normal),
        }

    def status(self, day: str) -> str:
        d = date.fromisoformat(day)
        if d.weekday() >= 5:
            return CLOSED
        if day in self.confirmed:
            return CLOSED if self.confirmed[day][0] is None else OPEN
        if d.year in self.file_years:
            return OPEN if day in self.file_days else CLOSED
        return UNKNOWN

    def session(self, day: str) -> Optional[tuple[datetime, datetime]]:
        """확인된 정규장 (개장, 마감) KST. 휴장 · 미확인 · 예외일 시각 미확인 = None."""
        if self.status(day) != OPEN:
            return None
        conf = {d: v[0] for d, v in self.confirmed.items()}
        h = _hours(conf, self.exceptions, self.normal, day)
        if h is None:
            return None
        d = date.fromisoformat(day)
        return datetime.combine(d, h[0], KST), datetime.combine(d, h[1], KST)

    def _must(self, day: str) -> Optional[tuple[datetime, datetime]]:
        st = self.status(day)
        if st == UNKNOWN:
            raise Unconfirmed(day)
        if st == CLOSED:
            return None
        s = self.session(day)
        if s is None:
            raise Unconfirmed(day)
        return s

    def first_open_after(self, t: datetime) -> tuple[str, datetime]:
        """시각 `t` 보다 엄격히 뒤 첫 확인된 정규장 (거래일, 개장 시각). 미확인이 끼면 `Unconfirmed`."""
        d = t.astimezone(KST).date()
        for _ in range(SEARCH_DAYS):
            s = self._must(d.isoformat())
            if s is not None and s[0] > t:
                return d.isoformat(), s[0]
            d += timedelta(days=1)
        raise Unconfirmed(d.isoformat())

    def last_closed(self, t: datetime) -> str:
        """시각 `t` 까지 정규장 마감이 끝난 가장 늦은 확인된 거래일. 미확인이 끼면 `Unconfirmed`."""
        d = t.astimezone(KST).date()
        for _ in range(SEARCH_DAYS):
            s = self._must(d.isoformat())
            if s is not None and s[1] <= t:
                return d.isoformat()
            d -= timedelta(days=1)
        raise Unconfirmed(d.isoformat())

    def last_closed_confirmed(self, t: datetime) -> tuple[str, Optional[str]]:
        """확인 범위 안에서 `t` 까지 마감이 끝난 가장 늦은 거래일과, 그 뒤 처음 만난 미확인 날(없으면 None).

        미확인 날 뒤의 마감은 쓰지 않는다 — 앞으로 모의 시작은 미확인 날이 있으면 막는다.
        """
        d = t.astimezone(KST).date()
        first_unknown: Optional[str] = None
        for _ in range(SEARCH_DAYS * 12):
            day = d.isoformat()
            st = self.status(day)
            if st == UNKNOWN or (st == OPEN and self.session(day) is None):
                first_unknown = day
            elif st == OPEN:
                s = self.session(day)
                if s is not None and s[1] <= t:
                    return day, first_unknown
            d -= timedelta(days=1)
        raise Unconfirmed(d.isoformat())

    def next_open(self, day: str) -> str:
        """`day` 다음 확인된 거래일. 미확인이 끼면 `Unconfirmed`."""
        d = date.fromisoformat(day)
        for _ in range(SEARCH_DAYS):
            d += timedelta(days=1)
            if self._must(d.isoformat()) is not None:
                return d.isoformat()
        raise Unconfirmed(d.isoformat())

    def open_days(self, a: str, b: str) -> list[str]:
        """a ~ b(포함) 확인된 거래일. 미확인이 끼면 `Unconfirmed`."""
        out, d, end = [], date.fromisoformat(a), date.fromisoformat(b)
        while d <= end:
            if self._must(d.isoformat()) is not None:
                out.append(d.isoformat())
            d += timedelta(days=1)
        return out


def _time_of(x: Any) -> time:
    return time.fromisoformat(x)


def hours_in(ev: Mapping[str, Any], day: str) -> Optional[Pair]:
    """기록한 일정 근거로 정규장인 날의 (개장, 마감) — `Schedule.session` 과 같은 순서(`_hours`)."""
    conf = {
        d: (None if v["hours"] is None else tuple(map(_time_of, v["hours"])))
        for d, v in ev["confirmed"].items()
    }
    exc = {
        d: (None if v is None else tuple(map(_time_of, v)))
        for d, v in ev["exceptions"].items()
    }
    normal = tuple(map(_time_of, ev["normal"]))
    return _hours(conf, exc, normal, day)  # type: ignore[arg-type]


def seen_floor(
    ev: Mapping[str, Any], confirmed_at: str, end_day: Optional[str]
) -> Optional[datetime]:
    """화면이 평가를 받은 시각의 하한 — 계획 확정 시각과 평가 끝 날 정규장 마감 중 늦은 쪽.

    평가 끝 날은 마감이 끝난 뒤에만 가격판에 들어오므로 그 앞 시각에 본 평가는 있을 수 없다.
    [결과 보관](쓰는 곳)과 관찰 기록 읽기(읽는 곳)가 이 한 곳을 쓴다. 끝 날 시각을 정할 수 없으면 None."""
    t = parse_time(confirmed_at)
    if t is None:
        return None
    if end_day is None:
        return t
    h = hours_in(ev, end_day)
    if h is None:
        return None
    return max(t, datetime.combine(date.fromisoformat(end_day), h[1], KST))


def gap_window(confirmed_at: str, base_day: str, start_day: str) -> set[str]:
    """기준일 · 첫 적용 거래일 사이에 올 수 있는 거래일 — 계획 확정 시각의 날 하나뿐.

    기준일 = 확정 시각까지 마감이 끝난 마지막 거래일 · 첫 적용 = 확정 시각보다 뒤에 개장하는 첫 거래일이므로,
    그 사이 거래일은 '개장 ≤ 확정 < 마감'인 날, 곧 확정 시각의 날뿐이다.
    계획 평가(쓰는 곳)와 관찰 기록 읽기(읽는 곳)가 이 한 곳을 쓴다."""
    t = parse_time(confirmed_at)
    if t is None:
        return set()
    d = t.astimezone(KST).date().isoformat()
    return {d} if base_day < d < start_day else set()
