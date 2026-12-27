"""POC8-08 앞으로 모의 평가 — 계획 하나를 기록에 고정한 시작점에서 지금 가격판으로 평가(설계 §7 · PLAN §7-3).

계획 보기 · [결과 보관] · 보관한 결과 다시 계산이 모두 `evaluate` 한 곳을 쓴다.

- 시작점: 기록한 확정 시각으로 지금 일정에서 기준일 · 첫 적용 거래일 · 개장 시각을 다시 정해 기록과 같아야 한다.
  거래일이 빠지거나 끼거나 개장 시각이 바뀌면 그 계획은 평가하지 않는다(고정 시작점 · 다른 날부터 이어 평가하지 않음).
- 그 뒤 `plan_rows`: 기준일 값 대조 · 시작 전 거래일 확인 · 시작일부터 이어진 평가 가능일.
"""

from __future__ import annotations

from typing import Any, Optional

from app.grid_compare import basis as BS
from app.grid_compare import compare as C
from app.grid_compare import record_fields as RF
from app.grid_compare import records as R
from app.grid_compare import schedule as SC
from app.grid_compare import view as V
from app.grid_compare.schedule import Unconfirmed
from app.range_paper.availability import KST, parse_time

STOP_NEED, STOP_BLOCKED, STOP_SCHEDULE = "need", "blocked", "schedule"
Rows = list[tuple[str, tuple[int, int, int, int]]]


def anchor_stop(ctx: V.Context, p: R.PlanRec) -> tuple[str, str]:
    """기록한 확정 시각으로 지금 일정에서 시작점을 다시 정해 기록과 대조 — (멈춘 이유, 종류) · 같으면 빈값."""
    t = parse_time(p.confirmed_at)
    try:
        base, unknown = ctx.sched.last_closed_confirmed(t)
        if unknown is not None:
            raise Unconfirmed(unknown)
        start, at = ctx.sched.first_open_after(t)
    except Unconfirmed as e:
        return (
            f"{e.day} 거래일 · 개장 시각 확인 필요 — 계획의 시작점을 다시 확인할 수 없어 평가하지 않음",
            STOP_SCHEDULE,
        )
    if (base, start) != (p.base_day, p.start_day) or at != parse_time(p.start_open_at):
        return (
            f"계획 때 정한 기준일 {p.base_day} · 첫 적용 {p.start_day} 시가가 지금 거래일 · 개장 시각과 다름"
            " — 이 계획은 평가하지 않음",
            STOP_BLOCKED,
        )
    return "", ""


def evaluate(
    ctx: V.Context, p: R.PlanRec, end: Optional[str] = None
) -> tuple[Rows, str, str]:
    """계획 평가 한 곳 — 시작점 대조 뒤 `plan_rows`."""
    stop, kind = anchor_stop(ctx, p)
    if stop:
        return [], stop, kind
    rows, why, kind = plan_rows(
        ctx.board, p.base_day, p.base_close, p.start_day, end, _unknown(ctx)
    )
    if rows:
        stop = between_stop(ctx.board, p)
        if stop:
            return [], stop, STOP_BLOCKED
    return rows, why, kind


def between_stop(board: BS.Board, p: R.PlanRec) -> str:
    """기준일 · 첫 적용 거래일 사이 확인 — 관찰 기록 읽기와 같은 규칙(멈춘 이유 · 맞으면 빈값).

    - 사이의 거래일은 계획 확정일 하나뿐이다(`SC.gap_window`).
    - 사이에 분배락일(판 · 분배락 확인 기록)이 있으면 기준 종가 뒤 값이 이어지지 않는다(`RF.ex_dates_all`)."""
    allowed = SC.gap_window(p.confirmed_at, p.base_day, p.start_day)
    odd = [d for d in gap_days(board, p) if d not in allowed]
    if odd:
        return (
            f"기준일 {p.base_day} · 첫 적용 {p.start_day} 사이 {odd[0]} 은 계획 확정일이 아닌데 가격판에 있음"
            " — 이 계획은 평가하지 않음"
        )
    try:
        ex = RF.ex_dates_all(board.sources, board.ex_days())
    except R.ERRORS:
        return "가격판의 분배락 확인 기록을 읽지 못함 — 이 계획은 평가하지 않음"
    hit = sorted(e for e in ex if p.base_day < e < p.start_day)
    if hit:
        return f"기준일 {p.base_day} · 첫 적용 {p.start_day} 사이 분배락일 {hit[0]} — 이 계획은 평가하지 않음"
    return ""


def gap_days(board: BS.Board, p: R.PlanRec) -> list[str]:
    """기준일 뒤 · 첫 적용 전 거래일(지금 가격판에 있는 것) — 관찰 기록에 확인한 날로 남긴다."""
    return [d for d in board.order if p.base_day < d < p.start_day]


def plan_rows(
    board: BS.Board,
    base_day: str,
    base_close: int,
    start_day: str,
    end: Optional[str] = None,
    unknown: Optional[str] = None,
) -> tuple[list[tuple[str, tuple[int, int, int, int]]], str, str]:
    """(평가할 행, 멈춘 이유, 멈춘 종류) — 설계 §7 · PLAN §7-2 · §7-3.

    - 기준일: 지금 판의 그날 값이 기록한 기준 종가와 같아야 한다(보류 · 출처 충돌이 생기면 평가하지 않음).
    - 기준일 뒤 · 시작 전 거래일: 가격 근거(직접 확인 · 키움 원가격(OCI)) 값이 있고 분배락 · 보류가 없어야 한다.
    - 시작일부터: 이어진 평가 가능일 — 분배락 · 보류 · 근거 필요 앞에서 멈춘다.
    - 판 끝 뒤 일정이 확인 안 됐으면(`unknown`) '거래일 확인 필요'로 멈춘다.
    """
    j = board.days.get(base_day)
    if j is None or j.status not in (BS.OK, BS.EX) or j.ohlc is None:
        why = j.why if j is not None and j.why else "값을 확인할 수 없음"
        if j is not None and j.status == BS.NEED:
            return [], f"기준일 {base_day} {why} — 근거를 저장하면 평가", STOP_NEED
        return [], f"기준일 {base_day} {why} — 이 계획은 평가하지 않음", STOP_BLOCKED
    if j.ohlc[3] != base_close:
        return (
            [],
            f"기준일 {base_day} 종가가 계획에 기록한 기준 종가와 다름 — 이 계획은 평가하지 않음",
            STOP_BLOCKED,
        )
    if start_day not in board.days and any(d > start_day for d in board.order):
        return (
            [],
            f"첫 적용 거래일 {start_day} 이 지금 가격판에 없음 — 이 계획은 평가하지 않음",
            STOP_BLOCKED,
        )
    rows: list[tuple[str, tuple[int, int, int, int]]] = []
    for d in board.order:
        if d <= base_day or (end is not None and d > end):
            continue
        x = board.days[d]
        usable = x.status == BS.OK and x.source in BS.SRC_DAILY and x.ohlc is not None
        if usable and d >= start_day:
            rows.append((d, x.ohlc))  # type: ignore[arg-type]
            continue
        if usable:
            continue  # 시작 전 거래일 — 확인만
        why = x.why or "평가할 수 없는 날"
        if d < start_day:
            if x.status == BS.NEED:
                return [], f"시작 전 거래일 {d} {why} — 근거를 저장하면 평가", STOP_NEED
            return (
                [],
                f"시작 전 거래일 {d} {why} — 기준 종가 뒤 값이 이어지지 않아 평가하지 않음",
                STOP_BLOCKED,
            )
        kind = STOP_NEED if x.status == BS.NEED else STOP_BLOCKED
        return rows, f"{d} {why} — 그 앞 날까지 평가", kind
    if unknown is not None and unknown > base_day and (end is None or unknown <= end):
        return (
            rows,
            f"{unknown} 거래일 · 개장 시각 확인 필요 — 그 앞 날까지 평가",
            STOP_SCHEDULE,
        )
    return rows, "", ""


def _unknown(ctx: V.Context) -> Optional[str]:
    """지금 마지막 마감일 뒤 처음 만나는 미확인 날(없으면 None)."""
    try:
        return ctx.sched.last_closed_confirmed(ctx.now)[1]
    except Unconfirmed as e:
        return e.day


def plan_view(ctx: V.Context, rid: Any) -> dict[str, Any]:
    if not isinstance(rid, str) or not R.RID.fullmatch(rid):
        raise V.ViewError("계획 번호 형식이 아님")
    of = R.plan_reader(ctx.root)
    try:
        p = of(rid)
    except R.ERRORS as e:
        raise V.ViewError(f"계획 기록을 읽지 못함({e})") from None
    rows, stop, kind = evaluate(ctx, p)
    res = C.forward(p.budget, p.setting, p.base_close, rows)
    obs, bad = R.load(ctx.root, R.OBS_DIR, lambda path: R.read_observation(path, of))
    mine = []
    for o in sorted(
        (o for o in obs if o.plan == rid), key=lambda o: o.saved_at, reverse=True
    ):
        again = None
        why = ""
        if o.end_day is not None:
            r2, stop2, _ = evaluate(ctx, p, o.end_day)
            if r2 and r2[-1][0] == o.end_day:
                again = C.forward(p.budget, p.setting, p.base_close, r2)
            else:
                why = stop2 or f"{o.end_day} 까지 지금 자료가 이어지지 않음"
        mine.append(
            {
                "request_id": o.request_id,
                "end_day": o.end_day,
                "saved_at": o.saved_at,
                "seen_at": o.seen_at,
                "board_id": o.board_id,
                "stored": o.result,
                "again": None if again is None else R.summary(again),
                "again_at": ctx.now.astimezone(KST).isoformat(),
                "again_why": why,
            }
        )
    return C.plain(
        {
            "plan": V.plan_item(p),
            "board_id": ctx.board.board_id,
            "now": ctx.now.astimezone(KST).isoformat(),
            "stop": stop,
            "stop_kind": kind,
            "waiting": not rows and not stop,
            "waiting_text": (
                f"시작 대기 — {p.start_day} 마감 뒤 첫 평가"
                if not rows and not stop
                else ""
            ),
            "result": res,
            "observations": mine,
            "unread": [{"file": f, "why": w} for f, w in bad],
        }
    )
