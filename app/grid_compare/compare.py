"""POC8-08 지난 기간 비교 — 같은 원금 · 기간 · 가격판으로 6행 × 계산 4개(설계 §2 · §3.2 · §5 · PLAN §3-4 · §5).

6행 = 현금 보유 · 바로 보유 · A 분할매수 후 보유 · A 사팔 · B 분할매수 후 보유 · B 사팔.
계산 4개 = 주된 계산 · 보조 (가) 시가 갭을 지정가로 · (나) 두 방향 넘은 날 매수 먼저 · (다) 매도 먼저.
모든 차이 · 부호 판정은 반올림 전 값으로 한다.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, is_dataclass
from decimal import Decimal
from typing import Any, Mapping, Sequence

from app.grid_compare import engine as E
from app.grid_compare import metrics as M
from app.grid_compare.settings import COST_TEXT, RULE, Setting

AUX = (E.LIMIT, E.BUY_FIRST, E.SELL_FIRST)
AUX_TEXT = {
    E.LIMIT: "보조 계산 (가) 시가 체결을 지정가로",
    E.BUY_FIRST: "보조 계산 (나) 두 방향 넘은 날 매수 먼저",
    E.SELL_FIRST: "보조 계산 (다) 두 방향 넘은 날 매도 먼저",
}
ROWS = ("cash", "hold", "a_split", "a_grid", "b_split", "b_grid")
ROW_TEXT = {
    "cash": "현금 보유",
    "hold": "바로 보유",
    "a_split": "A 분할매수 후 보유",
    "a_grid": "A 사팔",
    "b_split": "B 분할매수 후 보유",
    "b_grid": "B 사팔",
}
# 설계 §3.2 차이 + 요약 차이(분할 − 바로 보유)
DIFFS = (
    ("a_grid", "b_grid"),
    ("a_grid", "a_split"),
    ("b_grid", "b_split"),
    ("a_grid", "hold"),
    ("b_grid", "hold"),
    ("a_split", "hold"),
    ("b_split", "hold"),
)
FLIP_DIFFS = DIFFS[:5]
FLIP_ROWS = ("a_grid", "b_grid", "a_split", "b_split")


def sign(x: Decimal) -> int:
    return (x > 0) - (x < 0)


def _bars(rows: Sequence[tuple[str, Sequence[int]]]) -> list[E.Bar]:
    return [E.Bar(d, *(Decimal(v) for v in ohlc)) for d, ohlc in rows]


def compute(
    budget: int,
    a: Setting,
    b: Setting,
    base_close: int,
    rows: Sequence[tuple[str, Sequence[int]]],
) -> dict[str, Any]:
    """`rows` = 첫 평가일 ~ 끝 거래일 원가격 일봉(가격판 검사를 마친 값). 기준일 종가 = `base_close`."""
    bars = _bars(rows)
    days = [x.day for x in bars]
    j = Decimal(base_close)
    runs: dict[str, dict[str, E.Run]] = {}
    for v in E.VARIANTS:
        runs[v] = {
            "a_split": E.run(budget, a, j, bars, sell=False, variant=v),
            "a_grid": E.run(budget, a, j, bars, sell=True, variant=v),
            "b_split": E.run(budget, b, j, bars, sell=False, variant=v),
            "b_grid": E.run(budget, b, j, bars, sell=True, variant=v),
        }
    h = E.hold(budget, bars)
    main: dict[str, dict[str, Any]] = {
        "cash": M.summarize_cash(days, budget),
        "hold": M.summarize_hold(h, days, budget),
    }
    for k, r in runs[E.MAIN].items():
        main[k] = M.summarize_run(r)
    pnl = {
        v: {k: r.final_total - budget for k, r in runs[v].items()} for v in E.VARIANTS
    }
    hold_pnl = main["hold"]["pnl"]
    for v in E.VARIANTS:
        pnl[v]["hold"] = hold_pnl
        pnl[v]["cash"] = Decimal(0)
    diffs = {
        v: {f"{x}-{y}": pnl[v][x] - pnl[v][y] for x, y in DIFFS} for v in E.VARIANTS
    }
    flips = []
    for v in AUX:
        for x, y in FLIP_DIFFS:
            key = f"{x}-{y}"
            m, o = diffs[E.MAIN][key], diffs[v][key]
            if sign(m) != sign(o):
                flips.append(
                    {"kind": "diff", "key": key, "variant": v, "main": m, "aux": o}
                )
        for k in FLIP_ROWS:
            m, o = pnl[E.MAIN][k], pnl[v][k]
            if sign(m) != sign(o):
                flips.append(
                    {"kind": "row", "key": k, "variant": v, "main": m, "aux": o}
                )
    aux = {
        v: {
            k: {
                "final_total": runs[v][k].final_total,
                "pnl": pnl[v][k],
                "unknown_days": runs[v][k].unknown_days,
            }
            for k in FLIP_ROWS
        }
        for v in AUX
    }
    detail = {
        k: {
            "allocations": list(r.allocations),
            "unallocated": r.unallocated,
            "days": [_day_row(d) for d in r.days],
            "fills": [_fill(f) for f in r.fills],
            "pairs": M.pairs(r),
            "unknown": [
                d.bar.day for d in r.days if any(n.kind == E.UNKNOWN for n in d.notes)
            ],
        }
        for k, r in runs[E.MAIN].items()
    }
    detail["hold"] = {
        "qty": h.qty,
        "px": h.px,
        "cost": h.cost,
        "cash": h.cash,
        "totals": list(h.totals),
    }
    out = {
        "rule": RULE,
        "cost": COST_TEXT,
        "budget": budget,
        "first": days[0] if days else None,
        "last": days[-1] if days else None,
        "trading_days": len(days),
        "base_close": base_close,
        "rows": main,
        "diffs": diffs[E.MAIN],
        "aux": aux,
        "aux_diffs": {v: diffs[v] for v in AUX},
        "flips": flips,
        "detail": detail,
    }
    out["fingerprint"] = fingerprint(out)
    return out


def _fill(f: E.Fill) -> dict[str, Any]:
    return {
        "day": f.day,
        "k": f.k,
        "side": f.side,
        "qty": f.qty,
        "px": f.px,
        "how": f.how,
        "amount": f.amount,
        "pnl": f.pnl,
        "rebuy": f.rebuy,
    }


def _day_row(d: E.DayRow) -> dict[str, Any]:
    return {
        "day": d.bar.day,
        "ohlc": [d.bar.open, d.bar.high, d.bar.low, d.bar.close],
        "fill": _fill(d.fill) if d.fill else None,
        "notes": [
            {"k": n.k, "side": n.side, "kind": n.kind, "line": n.line, "need": n.need}
            for n in d.notes
        ],
        "cash": d.cash,
        "held": d.held,
        "holding_net": d.holding_net,
        "total": d.total,
        "realized": d.realized,
        "unrealized": d.unrealized,
        "avail_empty": d.avail_empty,
        "buy_line": d.buy_line,
        "sell_line": d.sell_line,
    }


def plain(x: Any) -> Any:
    """기록 · 응답용 — Decimal 은 정확한 글자(지수 없이), 데이터 묶음은 dict."""
    if isinstance(x, Decimal):
        s = format(x, "f")
        if "." in s:
            s = s.rstrip("0").rstrip(".")
        return "0" if s in ("-0", "") else s
    if is_dataclass(x) and not isinstance(x, type):
        return plain(asdict(x))
    if isinstance(x, Mapping):
        return {str(k): plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [plain(v) for v in x]
    return x


def canonical(x: Any) -> bytes:
    return json.dumps(
        plain(x), ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def fingerprint(result: Mapping[str, Any]) -> str:
    """결과 지문 — 지문 칸을 뺀 결과 전체의 정규 글자 해시."""
    body = {k: v for k, v in result.items() if k != "fingerprint"}
    return hashlib.sha256(canonical(body)).hexdigest()


FORWARD_ROWS = ("cash", "hold", "split", "grid")
FORWARD_TEXT = {
    "cash": "현금 보유",
    "hold": "바로 보유(시작 시가)",
    "split": "분할매수 후 보유",
    "grid": "사팔",
}


def forward(
    budget: int,
    s: Setting,
    base_close: int,
    rows: Sequence[tuple[str, Sequence[int]]],
) -> dict[str, Any]:
    """앞으로 모의 평가 — 저장된 시작점부터 같은 규칙으로 처음부터 다시 계산(PLAN §7-3). 행이 없으면 '시작 대기'."""
    bars = _bars(rows)
    out: dict[str, Any] = {
        "rule": RULE,
        "cost": COST_TEXT,
        "budget": budget,
        "first": bars[0].day if bars else None,
        "last": bars[-1].day if bars else None,
        "trading_days": len(bars),
        "base_close": base_close,
        "rows": None,
        "diffs": None,
        "detail": None,
    }
    if bars:
        days = [x.day for x in bars]
        j = Decimal(base_close)
        grid = E.run(budget, s, j, bars, sell=True)
        split = E.run(budget, s, j, bars, sell=False)
        h = E.hold(budget, bars)
        out["rows"] = {
            "cash": M.summarize_cash(days, budget),
            "hold": M.summarize_hold(h, days, budget),
            "split": M.summarize_run(split),
            "grid": M.summarize_run(grid),
        }
        g, sp, hp = (out["rows"][k]["pnl"] for k in ("grid", "split", "hold"))
        out["diffs"] = {
            "grid-split": g - sp,
            "split-hold": sp - hp,
            "grid-hold": g - hp,
        }
        out["detail"] = {
            k: {
                "allocations": list(r.allocations),
                "unallocated": r.unallocated,
                "days": [_day_row(d) for d in r.days],
                "fills": [_fill(f) for f in r.fills],
                "pairs": M.pairs(r),
            }
            for k, r in (("grid", grid), ("split", split))
        }
    out["fingerprint"] = fingerprint(out)
    return out
