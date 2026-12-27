"""POC8-09 — 기준일 원가격이 이 기기에 왔는가 · 안 왔으면 왜(전일 자료 보충 · 화면 상태가 같은 답을 쓴다)."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Optional

from app.grid_price import judge
from app.grid_price.ledger import Found
from app.ml_evidence import store

KST = timezone(timedelta(hours=9))
# OCI 수집(08:35 · 09:40 · 매일)이 묶음을 공개하는 보통 시각 — 화면의 '예상' 표시에만 쓴다(판정에는 쓰지 않음)
USUAL = (time(8, 45), time(9, 45))


def last_day(found: Found) -> Optional[str]:
    """가격을 받은 마지막 날(이력이 없거나 믿을 수 없으면 None)."""
    if found.ledger is None:
        return None
    got = [d for d, vs in found.ledger.days.items() if judge.acquired(vs[-1])]
    return max(got) if got else None


def has_day(found: Found, day: str) -> bool:
    vs = found.ledger.days.get(day) if found.ledger is not None else None
    return bool(vs) and judge.acquired(vs[-1])


def md(day: Optional[str]) -> str:
    d = date.fromisoformat(day) if day else None
    return "" if d is None else f"{d.month}/{d.day}({'월화수목금토일'[d.weekday()]})"


def lack_reason(found: Found, day: str) -> str:
    """그날 가격이 없는 이유 — 받은 묶음에 적힌 사실만."""
    if found.problem:
        return found.problem
    if found.newest_run is None:
        return "OCI 수집본이 아직 없음"
    s = found.section
    if s is None:
        return "OCI 수집본에 가격 근거가 아직 없음"
    target = s.get("target_day")
    if not isinstance(target, str) or target < day:
        made = store.parse_iso(found.newest_published_at).astimezone(KST)
        return f"받은 마지막 OCI 수집본이 {made.month}/{made.day} {made:%H:%M} 것"
    reason = s.get("reason")
    return (
        reason
        if isinstance(reason, str) and reason
        else "OCI 수집본에 그날 가격이 없음"
    )


def usual_after(t: datetime) -> datetime:
    """`t` 뒤 첫 '보통 받을 수 있는 시각'(예상)."""
    d = t.astimezone(KST).date()
    for i in range(2):
        for h in USUAL:
            at = datetime.combine(d + timedelta(days=i), h, KST)
            if at > t:
                return at
    raise AssertionError("다음 날 시각은 늘 있음")


def last_usual(day: str) -> datetime:
    """그 거래일 가격의 그날 아침 마지막 '보통 받을 수 있는 시각'(09:40 재시도 · 예상)."""
    return datetime.combine(date.fromisoformat(day) + timedelta(days=1), USUAL[-1], KST)


def first_usual(day: str) -> datetime:
    """그 거래일 가격을 보통 처음 받을 수 있는 시각(다음 날 아침 · 예상)."""
    return datetime.combine(date.fromisoformat(day) + timedelta(days=1), USUAL[0], KST)
