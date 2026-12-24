"""POC8-08 설정 — 입력 검사 · 회차 배정 · 호가 · 예상 단계표(설계 §2 · §3 · PLAN §3-1 · §3-2).

금액은 원 미만까지 정확히 계산한다(Decimal · 배정만 Fraction 으로 내림). 원 단위 내림은 설계가 정한 세 곳뿐이다:
회차 배정액 · 정수 주수 · 호가(PLAN §3-5).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal, InvalidOperation
from fractions import Fraction
from typing import Any, Mapping, Optional

from app.grid_paper.plan import BUDGET_MAX, BUY_RATE, SELL_RATE, floor_tick, tick

RULE = "poc8_08_linked_daily_v1"
TICKER = "069500"
NAME = "KODEX 200"
ENTRY_OPEN = "open"  # 첫 시가 참여
ENTRY_DIP = "dip"  # 첫 하락 대기
ENTRIES = (ENTRY_OPEN, ENTRY_DIP)
ENTRY_TEXT = {ENTRY_OPEN: "첫 시가 참여", ENTRY_DIP: "첫 하락 대기"}
LEVELS_MAX = 10
NUM_TEXT_MAX = 16  # 숫자 칸 글자 수 상한(읽기 안전 · 범위 규칙은 아래)
TWO = Decimal("0.01")
PLAIN_INT = re.compile(r"[0-9]+")
# 지수 · 유니코드 숫자 거절
PLAIN_DEC = re.compile(r"[+-]?([0-9]+(\.[0-9]*)?|\.[0-9]+)")
COST_TEXT = "편도 0.2% · 현금 이자 0 · 추가 입금 · 차입 없음"

__all__ = [
    "BUY_RATE",
    "SELL_RATE",
    "RULE",
    "Setting",
    "SettingError",
    "allocate",
    "ceil_tick",
    "floor_line",
    "parse_budget",
    "parse_setting",
    "steps",
]


class SettingError(ValueError):
    """칸 하나의 입력 오류 — 화면은 `field` 칸 옆에 `message` 를 보인다."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field
        self.message = message


@dataclass(frozen=True)
class Setting:
    gap_pct: Decimal  # 0 초과 100 미만 · 소수 둘째 자리까지
    levels: int  # 1 ~ 10
    first_weight: Decimal  # 0 초과 · 소수 둘째 자리까지
    entry: str  # open · dip

    @property
    def g(self) -> Decimal:
        return self.gap_pct / 100

    def to_dict(self) -> dict[str, Any]:
        return {
            "gap_pct": str(self.gap_pct),
            "levels": self.levels,
            "first_weight": str(self.first_weight),
            "entry": self.entry,
        }


def _text(v: Any, field: str) -> str:
    if isinstance(v, bool) or v is None:
        raise SettingError(field, "값이 비어 있음")
    t = str(v).strip()
    if not t:
        raise SettingError(field, "값이 비어 있음")
    if len(t) > NUM_TEXT_MAX:
        raise SettingError(field, "숫자가 너무 김")
    return t


def _dec2(v: Any, field: str) -> Decimal:
    t = _text(v, field)
    if not PLAIN_DEC.fullmatch(t):
        raise SettingError(field, "숫자가 아님")
    try:
        d = Decimal(t)
    except InvalidOperation:
        raise SettingError(field, "숫자가 아님") from None
    if not d.is_finite():
        raise SettingError(field, "숫자가 아님")
    if d != d.quantize(TWO, rounding=ROUND_FLOOR):
        raise SettingError(field, "소수 둘째 자리까지만")
    return d.quantize(TWO)


def parse_budget(v: Any, field: str = "budget") -> int:
    t = _text(v, field).replace(",", "")
    if not PLAIN_INT.fullmatch(t):
        raise SettingError(field, "양의 정수 원")
    n = int(t)
    if n <= 0:
        raise SettingError(field, "양의 정수 원")
    if n > BUDGET_MAX:
        raise SettingError(field, "100억 원 이하")
    return n


def parse_setting(d: Mapping[str, Any], prefix: str = "") -> Setting:
    """칸 이름 = `prefix + gap_pct · levels · first_weight · entry`. 첫 오류에서 `SettingError`."""
    gap = _dec2(d.get("gap_pct"), prefix + "gap_pct")
    if not Decimal(0) < gap < Decimal(100):
        raise SettingError(prefix + "gap_pct", "0 보다 크고 100 보다 작게")
    lv = _text(d.get("levels"), prefix + "levels")
    if not PLAIN_INT.fullmatch(lv) or not 1 <= int(lv) <= LEVELS_MAX:
        raise SettingError(prefix + "levels", "1 ~ 10")
    w = _dec2(d.get("first_weight"), prefix + "first_weight")
    if not w > 0:
        raise SettingError(prefix + "first_weight", "0 보다 크게")
    entry = d.get("entry")
    if entry not in ENTRIES:
        raise SettingError(prefix + "entry", "첫 진입 방식을 골라 주세요")
    return Setting(gap, int(lv), w, entry)


def field_errors(d: Mapping[str, Any], prefix: str = "") -> dict[str, str]:
    """칸마다 따로 검사한 오류 전부(화면이 칸 옆에 이유를 한 번에 보이게) — 검사 규칙은 `parse_setting` 그대로."""
    ok = {"gap_pct": "5", "levels": "1", "first_weight": "1", "entry": ENTRY_OPEN}
    out: dict[str, str] = {}
    for k in ok:
        try:
            parse_setting(dict(ok, **{k: d.get(k)}), prefix)
        except SettingError as e:
            out[e.field] = e.message
    return out


def allocate(budget: int, s: Setting) -> tuple[tuple[int, ...], int]:
    """(회차별 배정액, 배정하지 않은 현금) — 1호 ⌊C·w/(w+N−1)⌋ · 나머지 ⌊C/(w+N−1)⌋ · N = 1 이면 전액 1호."""
    n = s.levels
    if n == 1:
        return (budget,), 0
    w = Fraction(s.first_weight)
    den = w + n - 1
    first = int(Fraction(budget) * w / den)  # 양수라 int() = 내림
    rest = int(Fraction(budget) / den)
    amounts = (first,) + (rest,) * (n - 1)
    return amounts, budget - sum(amounts)


def ceil_tick(price: Decimal) -> Optional[int]:
    """계산값 이상의 유효 호가(단위는 반올림 전 값으로 정함). 0 이하 = None."""
    if not price > 0:
        return None
    t = tick(price)
    return int((price / t).to_integral_value(rounding=ROUND_CEILING)) * t


def floor_line(price: Decimal) -> Optional[int]:
    """계산값 이하의 유효 호가. 0 이하가 되면 None(체결 불가)."""
    if not price > 0:
        return None
    v = floor_tick(price)
    return v if v > 0 else None


def qty_for(avail: Decimal, price: Decimal) -> int:
    """비용 포함 살 수 있는 정수 주 — ⌊사용 가능액 ÷ (가격 × 1.002)⌋."""
    if not price > 0 or not avail > 0:
        return 0
    return int((avail / (price * BUY_RATE)).to_integral_value(rounding=ROUND_FLOOR))


def steps(budget: int, s: Setting, base_close: Decimal) -> dict[str, Any]:
    """예상 단계표(계산 전 화면 · 저장하지 않음 · 설계 §3).

    1호: 첫 시가 참여 = 기준종가로 예상 수량 · 첫 하락 대기 = 기준종가 × (1 − g) 이하 호가.
    2호부터: 앞 회차가 예상 가격에 체결된다는 가정 가격. 1주 부족 회차부터 더 깊은 회차는 주문 없음.
    """
    amounts, free = allocate(budget, s)
    rows: list[dict[str, Any]] = []
    prev: Optional[Decimal] = None
    blocked = False
    for k, amt in enumerate(amounts, start=1):
        if k == 1:
            buy = (
                base_close
                if s.entry == ENTRY_OPEN
                else floor_line(base_close * (1 - s.g))
            )
        else:
            buy = floor_line(prev * (1 - s.g)) if prev is not None else None
        row: dict[str, Any] = {"k": k, "alloc": amt, "buy": None, "sell": None}
        if buy is None:
            row.update(qty=0, need=None, state="체결 불가")
            blocked = True
            prev = None
            rows.append(row)
            continue
        buy_d = Decimal(buy)
        sell = ceil_tick(buy_d * (1 + s.g))
        q = qty_for(Decimal(amt), buy_d)
        row.update(buy=buy_d, sell=sell, qty=q)
        if blocked:
            row.update(qty=0, need=None, state="앞 회차 주문 없음")
        elif q == 0:
            row.update(need=None, one_share=buy_d * BUY_RATE, state="1주 부족")
            blocked = True
        else:
            row.update(need=q * buy_d * BUY_RATE, state="")
        prev = buy_d
        rows.append(row)
    need = sum((r["need"] for r in rows if r.get("need") is not None), Decimal(0))
    return {
        "allocations": list(amounts),
        "unallocated": free,
        "rows": rows,
        "need_total": need,
        "base_close": base_close,
    }
