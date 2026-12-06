"""POC7-16 — 박스 · 날짜별 모의 상태 · 평가(입출력 없는 계산).

규칙 = PLAN V1 §2 · §3(설계 §2 · POC7-12 PLAN 판정 §2 ~ §3).

값은 `get(i, field, fill)` 로 받는다. i = 평가 주 0 ~ 4일 · 5 = 공통 종료(시가만). `fill=True` 는
체결일 값이다(거래량 확인 포함). 쓸 수 없는 값이 나오면 그 자리에서 멈추고 그 값을 남긴다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional, Sequence

from app.range_paper.availability import Value

COSTS = (0.002, 0.004)

WAIT = "대기"
ENTRY_DUE = "진입 예정"
HOLDING = "모의 보유"
EXIT_DUE = "청산 예정"
EXITED = "청산 완료 · 공통 종료 대기"
CLOSED = "진입 기회 종료"
DONE = "평가 완료"

BELOW_LOW = "below_low"  # 진입 신호 전 종가 < 하단
NO_SIGNAL = "no_signal"  # 4일까지 진입 신호 없음
LAST_DAY_SIGNAL = "last_day_signal"  # 4일 진입 신호 → 체결 시가 = 공통 종료 → 현금
MID = "mid"  # 청산 사유 · 종가 ≥ 중간값
LOW = "low"  # 청산 사유 · 종가 < 하단

Getter = Callable[[int, str, bool], Value]


@dataclass(frozen=True)
class Box:
    low: float
    low_day: str
    high: float
    high_day: str
    mid: float
    width: float
    entry_top: float
    last_close: float
    last_day: str


def make_box(pairs: Sequence[tuple[str, float]]) -> Box:
    """종가 20쌍 → 박스. 같은 최저 · 최고가 여러 날이면 앞 날짜."""
    days = [d for d, _ in pairs]
    closes = [c for _, c in pairs]
    low, high = min(closes), max(closes)
    width = high - low
    return Box(
        low=low,
        low_day=days[closes.index(low)],
        high=high,
        high_day=days[closes.index(high)],
        mid=(low + high) / 2,
        width=width,
        entry_top=low + width / 4,
        last_close=closes[-1],
        last_day=days[-1],
    )


@dataclass
class Walk:
    state: str = WAIT
    closes: dict[int, Value] = field(default_factory=dict)
    entry_signal: Optional[Value] = None
    entry_i: Optional[int] = None
    entry: Optional[Value] = None
    exit_signal: Optional[Value] = None
    exit_why: Optional[str] = None
    exit_i: Optional[int] = None
    exit: Optional[Value] = None
    closed_why: Optional[str] = None
    closed_at: Optional[Value] = None
    stop: Optional[Value] = None  # 상태를 멈춘 값(진행 중 또는 보류)


def walk(box: Box, get: Getter) -> Walk:
    """0일 종가부터 하루씩 — 쓸 수 있는 값까지만 상태를 만든다(PLAN §3)."""
    w = Walk()
    prev = box.last_close
    for k in range(5):
        c = get(k, "close", False)
        if not c.ok:
            w.stop = c
            return w
        w.closes[k] = c
        px = c.value
        if w.state == WAIT:
            if px < box.low:
                w.state, w.closed_why, w.closed_at = CLOSED, BELOW_LOW, c
                return w
            if box.low <= px <= box.entry_top and px > prev:
                w.entry_signal = c
                if k == 4:
                    w.state, w.closed_why, w.closed_at = CLOSED, LAST_DAY_SIGNAL, c
                    return w
                w.state = ENTRY_DUE
                o = get(k + 1, "open", True)
                if not o.ok:
                    w.stop = o
                    return w
                w.entry, w.entry_i, w.state = o, k + 1, HOLDING
            prev = px
        elif px >= box.mid or px < box.low:
            w.exit_signal, w.state = c, EXIT_DUE
            w.exit_why = MID if px >= box.mid else LOW
            o = get(k + 1, "open", True)
            if not o.ok:
                w.stop = o
                return w
            w.exit, w.exit_i, w.state = o, k + 1, EXITED
            return w
    if w.state == WAIT:
        w.state, w.closed_why = CLOSED, NO_SIGNAL
    return w


@dataclass(frozen=True)
class Path:
    ret: float
    mdd: float
    mdd_from: Optional[
        int
    ]  # 계좌 값 위치 · 0 = 원금 · 1 ~ 5 = 0 ~ 4일 종가 · 6 = 청산 뒤
    mdd_to: Optional[int]
    values: tuple[float, ...]


@dataclass(frozen=True)
class Split:
    move: float  # ① 편입 시가 → 신호 종가
    gap: float  # ② 신호 종가 → 청산 시가
    entry_cost: float
    exit_cost: float
    net: float


@dataclass(frozen=True)
class CostResult:
    cost: float
    sapal: Path
    hold: Path
    diff: float
    split: Optional[Split]


@dataclass
class Evaluation:
    stop: Optional[Value] = None
    start: Optional[Value] = None
    end: Optional[Value] = None
    closes: dict[int, Value] = field(default_factory=dict)
    waiting: Optional[float] = None
    results: tuple[CostResult, ...] = ()

    @property
    def done(self) -> bool:
        return self.stop is None and bool(self.results)


def _drawdown(vals: Sequence[float]) -> tuple[float, Optional[int], Optional[int]]:
    peak, peak_i = vals[0], 0
    worst, frm, to = 0.0, None, None
    for i, v in enumerate(vals):
        if v > peak:
            peak, peak_i = v, i
        dd = v / peak - 1
        if dd < worst:
            worst, frm, to = dd, peak_i, i
    return worst, frm, to


def _path(
    cost: float,
    closes: Sequence[float],
    end_px: float,
    entry: Optional[tuple[int, float]],
    exit_: Optional[tuple[int, float]],
) -> Path:
    """원금 1 · 원금 → 0 ~ 4일 종가 평가액 → 공통 종료 시가 청산 뒤(PLAN §2 최대 낙폭)."""
    vals = [1.0]
    if entry is None:
        vals += [1.0] * 6
        mdd, frm, to = _drawdown(vals)
        return Path(0.0, mdd, frm, to, tuple(vals))
    entry_i, entry_px = entry
    shares = 1 / (entry_px * (1 + cost))
    exit_i, exit_px = exit_ if exit_ is not None else (5, end_px)
    cash = shares * exit_px * (1 - cost)
    for i in range(5):
        if i >= exit_i:
            vals.append(cash)
        elif i >= entry_i:
            vals.append(shares * closes[i])
        else:
            vals.append(1.0)
    vals.append(cash)
    mdd, frm, to = _drawdown(vals)
    return Path(cash - 1, mdd, frm, to, tuple(vals))


def _split(cost: float, entry_px: float, signal_px: float, exit_px: float) -> Split:
    shares = 1 / (entry_px * (1 + cost))
    move = (signal_px - entry_px) * shares
    gap = (exit_px - signal_px) * shares
    entry_cost = cost / (1 + cost)
    exit_cost = cost * exit_px * shares
    return Split(move, gap, entry_cost, exit_cost, move + gap - entry_cost - exit_cost)


def evaluate(w: Walk, get: Getter) -> Evaluation:
    """공통 종료 시가까지 들어왔으면 두 경로를 비교한다. 아니면 멈춘 값을 남긴다."""
    ev = Evaluation()
    if w.stop is not None:
        ev.stop = w.stop
        return ev
    order: list[tuple[str, Value]] = [("start", get(0, "open", True))]
    order += [(f"c{i}", get(i, "close", False)) for i in range(5)]
    order.append(("end", get(5, "open", True)))
    for _, v in order:
        if not v.ok:
            ev.stop = v
            return ev
    got = dict(order)
    ev.start, ev.end = got["start"], got["end"]
    ev.closes = {i: got[f"c{i}"] for i in range(5)}
    closes = [ev.closes[i].value for i in range(5)]
    o0, end_px = ev.start.value, ev.end.value
    entry = (w.entry_i, w.entry.value) if w.entry is not None else None
    exit_ = (w.exit_i, w.exit.value) if w.exit is not None else None
    ev.waiting = (entry[1] if entry else end_px) / o0 - 1
    out = []
    for c in COSTS:
        sapal = _path(c, closes, end_px, entry, exit_)
        hold = _path(c, closes, end_px, (0, o0), None)
        split = None
        if w.exit_signal is not None and entry is not None and exit_ is not None:
            split = _split(c, entry[1], w.exit_signal.value, exit_[1])
        out.append(CostResult(c, sapal, hold, sapal.ret - hold.ret, split))
    ev.results = tuple(out)
    return ev
