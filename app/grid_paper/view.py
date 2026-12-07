"""POC7-17 — 화면 응답(PLAN V2 §0 · §5 · §8). 읽기만 한다(쓰기 0).

- `Context` : 한 요청에서 한 번 읽는 것(시세 행 · 자료판 · 거래일 · 가격 근거 · 분배락 확인 · 저장한 계획).
- `state()` : 첫 화면(최근 확인 가격 · 기본 입력 · 사례 · 저장한 계획 · 근거가 필요한 날짜).
- `plan_view()` · `replay_view()` : 단계표 · 일봉 재생 결과.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional

from app.grid_paper import prices as PR
from app.grid_paper import records as RC
from app.grid_paper.plan import Plan, make_plan, tick
from app.grid_paper.replay import (
    MARK_FULL_THEN_DOWN,
    MARK_REALIZED_PLUS_TOTAL_MINUS,
    PRICE_TOUCH,
    SELL,
    UNKNOWN_ORDER,
    Result,
    replay,
)
from app.market_briefing.calendar import TradingCalendar
from app.range_paper import inputs as IN
from app.range_paper.availability import KST, parse_time, session

DEFAULT_STEP = "2.0"
DEFAULT_LEVELS = 10
CASE_BATCH = "2026-12-05T05:41:58Z"  # 검산에 쓴 자료판(POC7-16 가격 근거 · POC7-17 초기 근거 기록)
CASES = (
    {
        "id": "c1",
        "title": "설계 사례 1 · 11/20 기준 2단계",
        "base_date": "2026-11-20",
        "levels": 2,
        "budget": 2_000_000,
        "end": "2026-11-24",
    },
    {
        "id": "c2",
        "title": "설계 사례 2 · 12/3 기준 2단계",
        "base_date": "2026-12-03",
        "levels": 2,
        "budget": 2_000_000,
        "end": "2026-12-04",
    },
    {
        "id": "c3",
        "title": "10/29 기준 10단계",
        "base_date": "2026-10-29",
        "levels": 10,
        "budget": 10_000_000,
        "end": "2026-12-04",
    },
)


class ViewError(ValueError):
    """요청이 틀림 — 화면 문장."""


@dataclass
class Context:
    root: Path
    obs: datetime
    rows: dict[str, PR.PRow]
    batch: Optional[str]
    cal: Optional[TradingCalendar]
    evidence: list[RC.Evidence]
    bad_evidence: list[tuple[str, str]]
    basis_note: Optional[str]
    idx: dict
    cov: PR.Coverage

    @classmethod
    def load(cls, root: Path, obs: datetime) -> "Context":
        rows = PR.read_rows(root, "2026-01-01")
        ev, bad = RC.load_evidence(root, obs)
        note = None
        try:
            batches = IN.read_basis(root, obs)
        except (IN.RecordError, OSError, *RC.DECODE_ERRORS) as e:  # 손상 = 안내만
            batches, note = (
                {},
                f"POC7-16 가격 근거를 읽지 못함({e or type(e).__name__})",
            )
        return cls(
            root,
            obs,
            rows,
            PR.batch_of(rows, obs),
            IN.calendar(root),
            ev,
            bad,
            note,
            PR.raw_index(ev),
            PR.coverage(batches, ev),
        )


def _f(x: Optional[Decimal]) -> Optional[float]:
    return None if x is None else float(x)


def _kst(t: Optional[str]) -> Optional[str]:
    p = parse_time(t) if t else None
    return p.astimezone(KST).isoformat() if p else None


def _row_json(r: PR.PRow) -> dict[str, Any]:
    return {
        "day": r.day,
        "open": r.open,
        "high": r.high,
        "low": r.low,
        "close": r.close,
        "fetched_at": _kst(r.fetched_at),
    }


def _needed_json(ctx: Context, r: PR.PRow) -> dict[str, Any]:
    """근거가 필요한 날짜 행 — 화면이 저장 묶음(이어진 거래일 · 같은 출처)을 서버와 같은 거래일로 나누게
    출처 · 서버 거래일 기준 다음 거래일을 붙인다."""
    try:
        nxt: Optional[str] = PR.next_day(r.day, ctx.cal)
    except IN.InputError:
        nxt = None
    return {**_row_json(r), "source": r.source, "next_day": nxt}


def plan_json(plan: Plan) -> dict[str, Any]:
    return {
        "base_price": plan.base_price,
        "step_pct": str(plan.step_pct),
        "levels": plan.levels,
        "budget": plan.budget,
        "per_level": _f(plan.per_level),
        "need_total": _f(plan.need_total),
        "lines": [
            {
                "k": ln.k,
                "buy": ln.buy,
                "sell": ln.sell,
                "qty": ln.qty,
                "need": _f(ln.need),
            }
            for ln in plan.lines
        ],
    }


def _latest(ctx: Context) -> Optional[dict[str, Any]]:
    r = PR.latest_closed(ctx.rows, ctx.obs)
    if r is None:
        return None
    return {**_row_json(r), "raw": PR.is_raw(r, ctx.idx) and ctx.cov.covers(r.day)}


def _next_open(day: str, ctx: Context) -> dict[str, Any]:
    """평가한 마지막 날 다음 거래일 시가(아직 평가하지 않은 첫 시가)."""
    nd = PR.next_day(day, ctx.cal)
    s = session(nd)
    return {"day": nd, "at": s[0].isoformat() if s else None}


def _first_open(ctx: Context) -> Optional[dict[str, Any]]:
    """지금 저장하면 적용이 시작될 정규장 시가(판정 Q5 전향)."""
    try:
        day, at = PR.first_open_after(ctx.obs, ctx.cal)
    except IN.InputError:
        return None
    return {"day": day, "at": at.isoformat()}


def state(ctx: Context, bundle_running: bool) -> dict[str, Any]:
    latest = _latest(ctx)
    plans, bad_plans = RC.load_plans(ctx.root)
    needed: set[str] = set()
    saved = []
    for rec in plans:
        _, stop = _bars_for_plan(ctx, rec)
        needed.update(stop.needed)
        saved.append(_plan_summary(rec, stop))
    return {
        "now": ctx.obs.astimezone(KST).isoformat(),
        "bundle_running": bundle_running,
        "batch": ctx.batch,
        "batch_kst": _kst(ctx.batch),
        "latest": latest,
        "next_open": _first_open(ctx),
        "defaults": {
            "base_price": int(latest["close"]) if latest else None,
            "base_date": latest["day"] if latest else None,
            "step_pct": DEFAULT_STEP,
            "levels": DEFAULT_LEVELS,
            "budget": None,
        },
        "cases": [dict(c) for c in CASES],
        "plans": saved,
        "bad_plans": [{"file": n, "why": w} for n, w in bad_plans],
        "evidence": _evidence_json(ctx, sorted(needed)),
    }


def _evidence_json(ctx: Context, needed: list[str]) -> dict[str, Any]:
    return {
        "records": len(ctx.evidence),
        "bad": [{"file": n, "why": w} for n, w in ctx.bad_evidence],
        "basis_note": ctx.basis_note,
        "ex_through": ctx.cov.through(),
        "needed": [_needed_json(ctx, ctx.rows[d]) for d in needed if d in ctx.rows],
        "max_rows": RC.EVIDENCE_MAX_ROWS,
    }


def _plan_summary(rec: RC.PlanRecord, stop: PR.Stop) -> dict[str, Any]:
    return {
        "request_id": rec.request_id,
        "confirmed_at": _kst(rec.confirmed_at),
        "base_date": rec.base_date,
        "base_price": rec.plan.base_price,
        "base_kind": rec.base_kind,
        "step_pct": str(rec.plan.step_pct),
        "levels": rec.plan.levels,
        "budget": rec.plan.budget,
        "start_day": rec.start_day,
        "start_open_at": rec.start_open_at,
        "stop": {"kind": stop.kind, "day": stop.day, "reason": stop.reason},
    }


def plan_view(ctx: Context, q: dict[str, Any]) -> dict[str, Any]:
    plan = make_plan(
        q.get("base_price"), q.get("step_pct"), q.get("levels"), q.get("budget")
    )
    latest = _latest(ctx)
    return {
        "plan": plan_json(plan),
        "latest": latest,
        "batch": ctx.batch,
        "next_open": _first_open(ctx),
        "base_kind": (
            "확정 종가"
            if latest and plan.base_price == latest["close"]
            else "직접 입력"
        ),
    }


# ---------- 재생 ----------


def _bars_for_plan(ctx: Context, rec: RC.PlanRecord):
    return PR.collect(
        ctx.rows,
        base=rec.base_date,
        start=rec.start_day,
        end=None,
        obs=ctx.obs,
        cal=ctx.cal,
        idx=ctx.idx,
        cov=ctx.cov,
    )


def _case_rows(ctx: Context) -> dict[str, PR.PRow]:
    rows: dict[str, PR.PRow] = {}
    for e in ctx.evidence:
        if e.fetched_at != CASE_BATCH:
            continue
        for day, (o, h, lo, c) in e.rows.items():
            r = PR.PRow(day, o, h, lo, c, e.fetched_at, e.source)
            if day in rows and rows[day].values() != r.values():
                raise ViewError(f"검산용 고정 시세의 근거 기록끼리 {day} 값이 다름")
            rows[day] = r
    return rows


def replay_view(ctx: Context, q: dict[str, Any]) -> dict[str, Any]:
    if q.get("case"):
        return _case(ctx, str(q["case"]))
    if q.get("plan"):
        return _saved(ctx, str(q["plan"]))
    return _retro(ctx, q)


def _case(ctx: Context, cid: str) -> dict[str, Any]:
    case = next((c for c in CASES if c["id"] == cid), None)
    if case is None:
        raise ViewError("없는 사례")
    rows = _case_rows(ctx)
    base = rows.get(case["base_date"])
    if base is None or base.values() is None:
        raise ViewError("검산용 고정 시세의 근거 기록이 없어 사례를 열 수 없음")
    plan = make_plan(int(base.close), DEFAULT_STEP, case["levels"], case["budget"])
    start = PR.next_day(case["base_date"], ctx.cal)
    bars, stop = PR.collect(
        rows,
        base=case["base_date"],
        start=start,
        end=case["end"],
        obs=ctx.obs,
        cal=ctx.cal,
        idx=ctx.idx,
        cov=ctx.cov,
    )
    head = {
        "kind": "case",
        "title": case["title"],
        "case": cid,
        "data": {
            "label": "검산용 고정값(가격 근거 기록)",
            "fetched_at": _kst(CASE_BATCH),
        },
        "base": {
            "date": case["base_date"],
            "price": plan.base_price,
            "kind": "확정 종가",
            "fetched_at": _kst(CASE_BATCH),
        },
        "window": {
            "start_day": start,
            "start_open_at": _open_at(start),
            "end": case["end"],
        },
    }
    return _result(ctx, head, plan, bars, stop, rows)


def _saved(ctx: Context, rid: str) -> dict[str, Any]:
    if not RC.RID.fullmatch(rid):
        raise ViewError("계획 id 형식이 아님")
    path = ctx.root / RC.PLANS_DIR / f"{rid}.json"
    try:
        rec = RC.read_plan(path)
    except FileNotFoundError:
        raise ViewError("저장한 계획이 없음") from None
    except (IN.RecordError, OSError) as e:
        raise ViewError(f"저장한 계획을 읽지 못함({e})") from None
    bars, stop = _bars_for_plan(ctx, rec)
    head = {
        "kind": "forward",
        "title": "전향 모의",
        "plan_id": rid,
        "confirmed_at": _kst(rec.confirmed_at),
        "data": {"label": "지금 값", "fetched_at": _kst(ctx.batch)},
        "base": {
            "date": rec.base_date,
            "price": rec.plan.base_price,
            "kind": rec.base_kind,
            "fetched_at": _kst(rec.base_fetched_at),
        },
        "window": {
            "start_day": rec.start_day,
            "start_open_at": rec.start_open_at,
            "end": None,
        },
    }
    return _result(ctx, head, rec.plan, bars, stop, ctx.rows)


def _retro(ctx: Context, q: dict[str, Any]) -> dict[str, Any]:
    base_date = q.get("base_date")
    if not isinstance(base_date, str) or not IN.DAY.fullmatch(base_date):
        raise ViewError("기준일을 YYYY-MM-DD 로 넣어 주세요")
    row = ctx.rows.get(base_date)
    if row is None or not PR.closed_row(row, ctx.obs) or row.values() is None:
        raise ViewError(
            "기준일의 확정 시가 · 고가 · 저가 · 종가가 없음 — 다른 날을 골라 주세요"
        )
    price = q.get("base_price")
    if price in (None, ""):
        # 비우면 그날 확정 종가 — 분배 조정값처럼 호가 단위에 안 맞으면 이유를 말하고 직접 입력을 받는다
        close = Decimal(str(row.close))
        if close != close.to_integral_value() or close % tick(close):
            raise ViewError(
                f"{PR.md(base_date)} 종가 {close.normalize():,f}원은 호가 단위({tick(close)}원)에 맞지"
                " 않음 — 분배 조정값일 수 있어 기준가를 직접 넣어 주세요"
            )
        price = int(close)
    plan = make_plan(price, q.get("step_pct"), q.get("levels"), q.get("budget"))
    end = q.get("end") or None
    start = PR.next_day(base_date, ctx.cal)
    if end is not None and (not IN.DAY.fullmatch(str(end)) or end < start):
        raise ViewError("끝 날짜는 기준일 다음 거래일 이후로 넣어 주세요")
    bars, stop = PR.collect(
        ctx.rows,
        base=base_date,
        start=start,
        end=end,
        obs=ctx.obs,
        cal=ctx.cal,
        idx=ctx.idx,
        cov=ctx.cov,
    )
    head = {
        "kind": "retro",
        "title": "회고 검산",
        "data": {"label": "지금 값", "fetched_at": _kst(ctx.batch)},
        "base": {
            "date": base_date,
            "price": plan.base_price,
            "kind": "확정 종가" if plan.base_price == row.close else "직접 입력",
            "fetched_at": _kst(row.fetched_at),
        },
        "window": {"start_day": start, "start_open_at": _open_at(start), "end": end},
    }
    return _result(ctx, head, plan, bars, stop, ctx.rows)


def _open_at(day: str) -> Optional[str]:
    s = session(day)
    return s[0].isoformat() if s else None


def _status(res: Result, stop: PR.Stop, kind: str) -> str:
    if not res.days:
        if stop.kind == PR.HOLD:
            return "hold"
        return "waiting" if kind == "forward" else "no_days"
    if stop.kind == PR.HOLD:
        return "hold"
    if res.held == res.plan.levels:
        return "limit"
    if res.held == 0 and any(f.side == SELL for f in res.fills):
        return "all_sold"
    return "running"


def _result(ctx, head, plan, bars, stop, rows) -> dict[str, Any]:
    res = replay(plan, bars)
    last = res.days[-1] if res.days else None
    close = last.bar.close if last else None
    empty = [t for t in res.tranches if not t.held]
    need_empty = sum((t.line.need for t in empty), Decimal(0))
    obs_row = rows.get(last.bar.day) if last else None
    head["window"]["last_day"] = last.bar.day if last else None
    out = {
        **head,
        "batch": ctx.batch,
        "basis": "일봉 모의",
        "plan": plan_json(plan),
        "stop": {
            "kind": stop.kind,
            "day": stop.day,
            "reason": stop.reason,
            "needed": [_needed_json(ctx, rows[d]) for d in stop.needed if d in rows],
        },
        "status": _status(res, stop, head["kind"]),
        "summary": None,
        "tranches": [
            {
                "k": t.line.k,
                "buy": t.line.buy,
                "sell": t.line.sell,
                "qty": t.line.qty,
                "need": _f(t.line.need),
                "held": t.held,
                "bought_day": t.day or None,
                "px": _f(t.px) if t.held else None,
                "cost": _f(t.cost) if t.held else None,
                "realized": _f(t.realized),
                "trips": t.trips,
                "unrealized": _f(t.value(close) - t.cost) if t.held and close else None,
            }
            for t in res.tranches
        ],
        "fills": [
            {
                "day": f.day,
                "k": f.k,
                "side": f.side,
                "order": f.order,
                "at": f.at,
                "plan_px": f.plan_px,
                "px": _f(f.px),
                "qty": f.qty,
                "amount": _f(f.amount),
                "realized": _f(f.realized),
            }
            for f in res.fills
        ],
        "notes": [
            {
                "day": n.day,
                "k": n.k,
                "kind": n.kind,
                "side": n.side,
                "price": n.price,
                "at": n.at,
            }
            for n in res.notes
        ],
        "unknown_count": res.unknown_count,
        "touch_count": sum(1 for n in res.notes if n.kind == PRICE_TOUCH),
        "days": [
            {
                "day": d.bar.day,
                "open": _f(d.bar.open),
                "high": _f(d.bar.high),
                "low": _f(d.bar.low),
                "close": _f(d.bar.close),
                "held": d.held,
                "realized": _f(d.realized),
                "unrealized": _f(d.unrealized),
                "total": _f(d.total),
                "hold_total": _f(d.hold_total),
                "marks": list(d.marks),
            }
            for d in res.days
        ],
        "marks": {
            m: [d.bar.day for d in res.days if m in d.marks]
            for m in (MARK_REALIZED_PLUS_TOTAL_MINUS, MARK_FULL_THEN_DOWN)
        },
        "next": {
            "observed": (
                {
                    "day": last.bar.day,
                    "close": _f(close),
                    "fetched_at": _kst(obs_row.fetched_at) if obs_row else None,
                }
                if last
                else None
            ),
            "sell": [
                {"k": t.line.k, "price": t.line.sell, "qty": t.line.qty}
                for t in res.tranches
                if t.held
            ],
            "buy": [
                {
                    "k": t.line.k,
                    "price": t.line.buy,
                    "above_close": close is not None and t.line.buy > close,
                }
                for t in empty
            ],
            "next_open": (
                _next_open(last.bar.day, ctx)
                if last
                else {
                    "day": head["window"]["start_day"],
                    "at": head["window"]["start_open_at"],
                }
            ),
        },
    }
    if last is not None and res.hold is not None:
        out["summary"] = {
            "realized": _f(res.realized),
            "unrealized": _f(res.unrealized(close)),
            "total": _f(last.total),
            "cash": _f(res.cash),
            "held": res.held,
            "empty": len(empty),
            "sells": sum(1 for f in res.fills if f.side == SELL),
            "need_empty": _f(need_empty),
            "limit": res.held == plan.levels,
            "close": _f(close),
            "hold": {
                "day": res.hold.day,
                "px": _f(res.hold.px),
                "qty": res.hold.qty,
                "total": _f(last.hold_total),
            },
        }
    out["unknown_days"] = sorted({n.day for n in res.notes if n.kind == UNKNOWN_ORDER})
    return out
