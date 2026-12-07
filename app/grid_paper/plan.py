"""POC7-17 — 지정가 분할 사팔 단계표(PLAN V2 §0 C2 · C5 · C8 · §6).

- 매수 가격 k = 기준가 × (1 − 간격 × k) 를 호가 단위 아래로(2,000원 이상 5원 · 미만 1원 · ETF).
- 매도 가격 k = 매수 가격 k−1(1차 = 기준가).
- 예정 수량 k = (예산 ÷ 단계 수) 안에서 매수 비용(편도 20bp) 포함 정수 주.
- 필요 자금 k = 수량 × 매수 가격 × (1 + 0.2%).

금액은 Decimal 로 정확히 계산한다(원 단위 반올림은 화면에서만 · 판정 Q6).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_FLOOR, Decimal, InvalidOperation
from typing import Any

COST = Decimal("0.002")  # 편도 20bp
BUY_RATE = 1 + COST
SELL_RATE = 1 - COST
STEP_MIN, STEP_MAX = Decimal("0.5"), Decimal("10")  # 간격(%)
LEVELS_MAX = 10
BUDGET_MAX = 10_000_000_000
PRICE_MAX = 10_000_000


class PlanInputError(ValueError):
    """계획 입력이 틀림 — 화면에 그대로 보이는 쉬운 문장."""


def tick(price: Decimal) -> int:
    """ETF 호가 단위 — 2,000원 미만 1원 · 이상 5원."""
    return 1 if price < 2000 else 5


def floor_tick(price: Decimal) -> int:
    t = tick(price)
    return int((price / t).to_integral_value(rounding=ROUND_FLOOR)) * t


@dataclass(frozen=True)
class Line:
    k: int
    buy: int
    sell: int
    qty: int
    need: Decimal


@dataclass(frozen=True)
class Plan:
    base_price: int
    step_pct: Decimal
    levels: int
    budget: int
    lines: tuple[Line, ...]

    @property
    def per_level(self) -> Decimal:
        return Decimal(self.budget) / self.levels

    @property
    def need_total(self) -> Decimal:
        return sum((ln.need for ln in self.lines), Decimal(0))


def _int(v: Any, what: str) -> int:
    if isinstance(v, bool):
        raise PlanInputError(f"{what}은 숫자로 넣어 주세요")
    if isinstance(v, int):
        return v
    if isinstance(v, float) and v.is_integer():
        return int(v)
    if isinstance(v, str):
        t = v.replace(",", "").strip()
        if t.isdigit():
            return int(t)
    raise PlanInputError(f"{what}은 원 단위 정수로 넣어 주세요")


def _step(v: Any) -> Decimal:
    if isinstance(v, bool) or not isinstance(v, (int, float, str, Decimal)):
        raise PlanInputError("간격은 % 숫자로 넣어 주세요")
    try:
        d = Decimal(str(v).strip())
    except InvalidOperation:
        raise PlanInputError("간격은 % 숫자로 넣어 주세요") from None
    span = f"간격은 {STEP_MIN}% ~ {STEP_MAX}% 사이로 넣어 주세요"
    try:
        q = d.quantize(Decimal("0.1")) if d.is_finite() else None
    except InvalidOperation:  # 자릿수를 넘는 큰 값(예: 1e30)
        raise PlanInputError(span) from None
    if q is None or d != q:
        raise PlanInputError("간격은 0.1% 단위로 넣어 주세요")
    if not STEP_MIN <= d <= STEP_MAX:
        raise PlanInputError(span)
    return q


def make_plan(base_price: Any, step_pct: Any, levels: Any, budget: Any) -> Plan:
    """단계표. 입력이 틀리면 `PlanInputError`(화면 문장)."""
    base = _int(base_price, "기준가")
    if not 0 < base <= PRICE_MAX:
        raise PlanInputError("기준가는 0보다 큰 원 단위 정수로 넣어 주세요")
    if base % tick(Decimal(base)):
        raise PlanInputError(
            f"기준가는 호가 단위({tick(Decimal(base))}원)에 맞춰 주세요"
        )
    step = _step(step_pct)
    n = _int(levels, "단계 수")
    if not 1 <= n <= LEVELS_MAX:
        raise PlanInputError(f"단계 수는 1 ~ {LEVELS_MAX} 사이로 넣어 주세요")
    if budget is None or budget == "":
        raise PlanInputError("모의 예산을 넣어 주세요")
    money = _int(budget, "모의 예산")
    if not 0 < money <= BUDGET_MAX:
        raise PlanInputError("모의 예산은 0보다 크고 100억 원 이하로 넣어 주세요")
    lines: list[Line] = []
    prev = base
    for k in range(1, n + 1):
        raw = Decimal(base) * (100 - step * k) / 100
        buy = floor_tick(raw) if raw > 0 else 0
        if buy <= 0 or buy >= prev:
            raise PlanInputError(
                f"{k}차 매수 가격을 만들 수 없음 — 간격 · 단계 수를 줄여 주세요"
            )
        qty = (money * 1000) // (
            n * buy * 1002
        )  # (예산 ÷ 단계 수) ÷ (가격 × 1.002) 내림
        if qty < 1:
            raise PlanInputError(f"예산이 작아 {k}차 수량이 0주 — 예산을 늘려 주세요")
        lines.append(Line(k, buy, prev, qty, qty * buy * BUY_RATE))
        prev = buy
    return Plan(base, step, n, money, tuple(lines))
