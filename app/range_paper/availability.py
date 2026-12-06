"""POC7-16 — 관찰 기준 시각에 값을 쓸 수 있는가(정규장 시각 · 받은 시각 · 가격 근거).

PLAN V1 §2-1 · §2-2(PLAN 판정 Q4 · Q5). 입출력 없는 판정만 둔다.

- 시가 · 종가 각각 `정규장 시각 ≤ 행 받은 시각 ≤ 관찰 기준 시각` 일 때만 쓴다.
- 손익에 쓰는 값은 그 수집판(받은 시각)의 원가격 확인 범위 안이어야 하고, 기준일 다음 날 ~
  그 날짜가 분배락 확인 범위 안이며 그 사이 분배락이 없어야 한다.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta, timezone
from typing import Mapping, Optional

KST = timezone(timedelta(hours=9))
NORMAL_HOURS = (time(9, 0), time(15, 30))

# 정규장 시각이 보통과 다른 날. 값 None = 예외일인데 시각을 확인하지 못함(보류).
# 표에 없는 예외일은 잡지 못한다(PLAN §2-2 알려진 한계).
EXCEPTION_HOURS: dict[str, Optional[tuple[time, time]]] = {
    # 2026 대학수학능력시험일 · KRX 공시 2026-11-05(kind.krx.co.kr) · PLAN 판정 Q5
    "2026-11-19": (time(10, 0), time(16, 30)),
}

OK = "ok"
NOT_YET = "not_yet"  # 관찰 기준 시각 < 정규장 시각(진행 중)
WAIT_FETCH = "wait_fetch"  # 시각은 지났지만 그 뒤에 받은 행이 아직 없음(진행 중)
UNRESTORABLE = "unrestorable"  # 관찰 기준 시각 뒤에 받은 판만 남음(보류)
MISSING = "missing"  # 그 뒤 날짜는 있는데 이 날 행 · 값이 빠짐(보류)
NO_VOLUME = "no_volume"  # 체결일 거래량 0 · 빈칸(보류)
SESSION_UNKNOWN = "session_unknown"  # 예외일 정규장 시각 미확인(보류)
NO_BASIS = "no_basis"  # 가격 근거 확인 범위 밖(보류)
EX_DATE = "ex_date"  # 기준일 다음 날 ~ 그 날짜에 분배락(보류)

PROGRESS = frozenset({NOT_YET, WAIT_FETCH})


@dataclass(frozen=True)
class Row:
    day: str
    open: Optional[float]
    close: Optional[float]
    volume: Optional[int]
    fetched_at: str
    source: str


@dataclass(frozen=True)
class Batch:
    """한 수집판(받은 시각)의 가격 근거 — `price_basis.json` 의 한 항목."""

    fetched_at: str
    raw_from: str
    raw_through: str
    ex_dates: tuple[str, ...]
    ex_from: str
    ex_through: str
    evidence: tuple[str, ...]
    recorded_at: str


@dataclass(frozen=True)
class Value:
    kind: str
    day: str
    field: str  # "open" · "close"
    at: Optional[datetime] = None  # 그 값의 정규장 시각
    value: Optional[float] = None
    row: Optional[Row] = None
    note: str = ""

    @property
    def ok(self) -> bool:
        return self.kind == OK


def parse_time(text: object) -> Optional[datetime]:
    """시간대가 붙은 ISO 시각만 읽는다. 못 읽으면 None."""
    if not isinstance(text, str):
        return None
    try:
        t = datetime.fromisoformat(text)
    except ValueError:
        return None
    return t if t.tzinfo is not None else None


def session(
    day: str, hours: Optional[Mapping[str, Optional[tuple[time, time]]]] = None
) -> Optional[tuple[datetime, datetime]]:
    """그날 정규장 (시가 시각, 종가 시각) KST. 시각을 모르는 예외일이면 None."""
    table = EXCEPTION_HOURS if hours is None else hours
    pair = table[day] if day in table else NORMAL_HOURS
    if pair is None:
        return None
    d = date.fromisoformat(day)
    return datetime.combine(d, pair[0], KST), datetime.combine(d, pair[1], KST)


def _number(v: object) -> bool:
    return (
        isinstance(v, (int, float))
        and not isinstance(v, bool)
        and math.isfinite(v)
        and v > 0
    )


def value_at(
    rows: Mapping[str, Row],
    day: str,
    field: str,
    obs: datetime,
    *,
    last_day: Optional[str],
    hours: Optional[Mapping[str, Optional[tuple[time, time]]]] = None,
) -> Value:
    """관찰 기준 시각 `obs` 에 `day` 의 시가 · 종가를 쓸 수 있는가(PLAN §2-2)."""
    s = session(day, hours)
    if s is None:
        return Value(SESSION_UNKNOWN, day, field, note="예외일 정규장 시각 미확인")
    at = s[0] if field == "open" else s[1]
    if obs < at:
        return Value(NOT_YET, day, field, at)
    later = last_day is not None and last_day > day
    row = rows.get(day)
    if row is None:
        return Value(MISSING if later else WAIT_FETCH, day, field, at, note="행 없음")
    got = parse_time(row.fetched_at)
    if got is None:
        return Value(MISSING, day, field, at, row=row, note="받은 시각을 읽을 수 없음")
    if got > obs:
        return Value(
            UNRESTORABLE,
            day,
            field,
            at,
            row=row,
            note="관찰 기준 시각 뒤에 받은 판만 있음",
        )
    if got < at:
        kind = MISSING if later else WAIT_FETCH
        return Value(kind, day, field, at, row=row, note="정규장 시각 전에 받은 행")
    v = getattr(row, field)
    if not _number(v):
        return Value(MISSING, day, field, at, row=row, note="값이 비었거나 0 이하")
    return Value(OK, day, field, at, float(v), row)


def last_seen(
    rows: Mapping[str, Row],
    obs: datetime,
    hours: Optional[Mapping[str, Optional[tuple[time, time]]]] = None,
) -> Optional[str]:
    """관찰 기준 시각에 쓸 수 있던 행 가운데 가장 늦은 날짜.

    쓸 수 있던 행 = 그날 정규장 시작 ≤ 받은 시각 ≤ 관찰 기준 시각. 그 밖의 행은 그 시각의
    자료가 아니다. 빠진 날이 '자료 부족'인지 '수신 기다림'인지는 이 날짜로 가른다.
    """
    seen = []
    for d, r in rows.items():
        s, got = session(d, hours), parse_time(r.fetched_at)
        if s is not None and got is not None and s[0] <= got <= obs:
            seen.append(d)
    return max(seen) if seen else None


def with_volume(v: Value) -> Value:
    """체결일 값 — 그 행의 거래량이 0 · 빈칸이면 보류."""
    if not v.ok or v.row is None:
        return v
    vol = v.row.volume
    if isinstance(vol, bool) or not isinstance(vol, int) or vol <= 0:
        return replace(v, kind=NO_VOLUME, note="체결일 거래량 0 또는 빈칸")
    return v


def basis_gap(
    day: str, fetched_at: str, base: str, batches: Mapping[str, Batch]
) -> Optional[tuple[str, str]]:
    """`day` 값이 원가격이고 기준일 뒤 분배락이 없음을 확인할 수 없으면 (종류, 사유)."""
    b = batches.get(fetched_at)
    if b is None:
        return NO_BASIS, f"받은 시각 {fetched_at} 수집판의 가격 근거 기록 없음"
    if not b.raw_from <= day <= b.raw_through:
        return NO_BASIS, f"원가격 확인 범위({b.raw_from} ~ {b.raw_through}) 밖"
    if day > base:
        first = (date.fromisoformat(base) + timedelta(days=1)).isoformat()
        if b.ex_from > first or day > b.ex_through:
            return NO_BASIS, f"분배락 확인 범위({b.ex_from} ~ {b.ex_through}) 밖"
        hit = [e for e in b.ex_dates if base < e <= day]
        if hit:
            return EX_DATE, f"기준일 뒤 분배락 {hit[0]}"
    return None


def with_basis(v: Value, base: str, batches: Mapping[str, Batch]) -> Value:
    if not v.ok or v.row is None:
        return v
    gap = basis_gap(v.day, v.row.fetched_at, base, batches)
    if gap is None:
        return v
    return replace(v, kind=gap[0], note=gap[1])


_WHY = {
    NOT_YET: "아직 시각 전",
    WAIT_FETCH: "수신 기다림",
    UNRESTORABLE: "관찰 기준 시각 뒤에 받은 자료만 있어 그 시각 상태를 다시 만들 수 없음",
    MISSING: "자료 부족",
    NO_VOLUME: "체결일 거래량 0 또는 빈칸",
    SESSION_UNKNOWN: "정규장 시각 미확인",
    NO_BASIS: "가격 근거 미확인",
    EX_DATE: "평가 구간 분배락",
}


def reason(kind: str) -> str:
    """값을 쓸 수 없는 사유 짧은 말(표 칸용)."""
    return _WHY.get(kind, kind)


def explain(v: Value, label: Optional[str] = None) -> str:
    """값을 쓸 수 없는 사유 한 줄. `label` 이 없으면 날짜 · 시가/종가."""
    what = label or f"{v.day} {'시가' if v.field == 'open' else '종가'}"
    why = _WHY.get(v.kind, v.kind)
    if v.kind == NOT_YET and v.at is not None:
        return f"{what} {why}({v.at:%m/%d %H:%M} 뒤)"
    if v.kind == WAIT_FETCH and v.row is not None:
        got = parse_time(v.row.fetched_at)
        at = (
            f"마지막으로 받은 시각 {got.astimezone(KST):%m/%d %H:%M}" if got else v.note
        )
        return f"{what} {why}({at} · {v.note})"
    detail = f"({v.note})" if v.note and v.kind not in (NO_VOLUME, UNRESTORABLE) else ""
    return f"{what}: {why}{detail}"
