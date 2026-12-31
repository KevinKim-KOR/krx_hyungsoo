"""POC8-10 — 한 요청(또는 계산 한 번) 동안 거래일 파일을 한 번만 읽는 거래일 판정.

`calendar.check_trading_day` 는 부를 때마다 연도 파일을 모두 다시 읽는다. 「주간 ETF 점검」의 기준 주 계산은 KODEX 200
전체 날짜(약 3,150일)를 두 번씩 묻기 때문에 한 조회에 6,300번 넘게 읽었다 — 2027년 파일이 더해진 뒤 약 1.9 → 3.6초(실측).
판정 규칙은 `check_trading_day` 와 같다(연도 파일에 있으면 그 목록 · 없으면 평일 규칙 · 읽을 수 없는 날짜는 거래일 아님).
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Callable

from app.market_briefing import calendar as CAL


def once() -> Callable[[str], bool]:
    """지금 거래일 파일을 읽어 둔 판정 함수 — 요청마다 새로 만든다(파일이 바뀌면 다음 요청부터 반영)."""
    try:
        cal = CAL.load_calendar()
    except Exception:  # noqa: BLE001 — check_trading_day 와 같이 파일 없음으로 본다
        cal = None
    days = cal.days if cal else frozenset()
    years = frozenset(cal.covered_years) if cal else frozenset()

    def is_trading(d: str) -> bool:
        parsed = CAL.parse_date(d)
        if parsed is None:
            return False
        if parsed.year in years:
            return d in days
        return CAL.is_fallback_trading_day(parsed)

    return is_trading


def between(start: str, end: str, is_trading: Callable[[str], bool]) -> list[str]:
    """시작일 ~ 끝일의 거래일(양 끝 포함)."""
    d, last, out = date.fromisoformat(start), date.fromisoformat(end), []
    while d <= last:
        if is_trading(d.isoformat()):
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out
