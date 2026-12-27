"""POC8-08 화면 응답 — 상태 · 단계표 · 비교 · 계획 평가(PLAN §6 · §8).

계산에는 가격판(`basis`)만 쓴다. 시세 DB 는 '조회 종가 · 원가격 확인 전' 표시에만 읽는다.
응답의 금액 · 비율은 반올림 전 정확한 글자(Decimal) — 반올림은 화면 글자 함수가 한다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Mapping, Optional

from app.grid_compare import basis as BS
from app.grid_compare import compare as C
from app.grid_compare import price_status as PS
from app.grid_compare import records as R
from app.grid_compare.schedule import Schedule, Unconfirmed
from app.grid_compare.settings import (
    ENTRY_TEXT,
    NAME,
    RULE,
    TICKER,
    SettingError,
    field_errors,
    parse_budget,
    parse_setting,
    steps,
)
from app.grid_price import judge as J
from app.range_paper.availability import KST, parse_time

DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")  # ASCII 숫자만


class ViewError(ValueError):
    """화면 입력이 틀림 — `fields` = 칸별 이유."""

    def __init__(self, message: str, fields: Optional[dict[str, str]] = None) -> None:
        super().__init__(message)
        self.fields = fields or {}


@dataclass
class Forward:
    base_day: Optional[str]
    base_close: Optional[int]
    base_ok: bool
    base_evidence: Optional[dict[str, Any]]
    lookup_close: Optional[float]
    next_day: Optional[str]
    next_open_at: Optional[str]
    blocked: str  # 빈 글자 = 시작 가능


@dataclass
class Context:
    root: Path
    now: datetime
    board: BS.Board
    sched: Schedule
    forward: Forward

    @classmethod
    def load(cls, root: Path, now: datetime) -> "Context":
        # 거래일 파일은 한 번만 읽는다 — 가격판 · 기준 · 시작점 · 평가 · 기록 근거가 같은 일정(검증자 r2 F4)
        sched = Schedule.load(root)
        board = BS.build(root, now, sched)
        return cls(root, now, board, sched, _forward(root, now, board, sched))


def _lookup_close(root: Path, day: str) -> Optional[float]:
    """표시만 — 시세 DB 의 그날 종가(계산에 쓰지 않음)."""
    try:
        from app.grid_paper.prices import read_rows

        row = read_rows(root, day).get(day)
    except Exception:  # noqa: BLE001 — 표시용 값이 없을 뿐
        return None
    return (
        row.close if row is not None and isinstance(row.close, (int, float)) else None
    )


def _forward(root: Path, now: datetime, board: BS.Board, sched: Schedule) -> Forward:
    try:
        base_day, unknown = sched.last_closed_confirmed(now)
    except Unconfirmed as e:
        return Forward(
            None,
            None,
            False,
            None,
            None,
            None,
            None,
            f"거래일 · 개장 시각 확인 필요({e.day})",
        )
    d = board.days.get(base_day)
    ok = (
        d is not None
        and d.status in (BS.OK, BS.EX)
        and d.source in BS.SRC_DAILY
        and d.ohlc is not None
        and base_day in board.ev_of
    )
    close = d.ohlc[3] if ok else None  # type: ignore[union-attr]
    # 기준 종가 근거 = 근거 번호(직접 확인 기록 · 키움 원가격(OCI) 이력) · 받은 시각 · 그날 네 값(계획 기록이 종가를 스스로 대조)
    ev = (
        dict(board.ev_of[base_day], ohlc=list(d.ohlc))  # type: ignore[union-attr]
        if ok
        else None
    )
    blocked = ""
    if unknown is not None:
        blocked = f"{unknown} 거래일 · 개장 시각 확인 필요"
    elif not ok:
        why = d.why if d is not None and d.why else "원가격 확인 전"
        blocked = f"{base_day} 마감 원종가를 확인할 수 없음({why})"
        if d is None or d.status != BS.HOLD:
            come = board.oci.claim(base_day).kind == J.NONE  # 아직 오지 않은 날
            blocked += (
                " — [최신 자료 갱신]으로 받거나 [가격 근거 저장] 뒤 시작"
                if come
                else " — [가격 근거 저장] 뒤 시작"
            )
    nd = at = None
    try:
        nd, t = sched.first_open_after(now)
        at = t.isoformat()
    except Unconfirmed as e:
        blocked = blocked or f"다음 정규장({e.day}) 거래일 · 개장 시각 확인 필요"
    return Forward(
        base_day,
        close,
        ok,
        ev,
        None if ok else _lookup_close(root, base_day),
        nd,
        at,
        blocked,
    )


# ---------------------------------------------------------------- 상태


def _runs(board: BS.Board) -> list[dict[str, Any]]:
    """평가에 못 쓰는 날을 이어진 덩어리로 — 상태 · 이유가 같으면 묶음."""
    out: list[dict[str, Any]] = []
    for d in board.order:
        x = board.days[d]
        if x.status == BS.OK:
            continue
        if (
            out
            and out[-1]["status"] == x.status
            and out[-1]["why"] == x.why
            and out[-1]["next"] == d
        ):
            out[-1].update(to=d, days=out[-1]["days"] + 1)
        else:
            out.append(
                {
                    "from": d,
                    "to": d,
                    "days": 1,
                    "status": x.status,
                    "why": x.why,
                    "next": d,
                }
            )
        i = board.order.index(d)
        out[-1]["next"] = board.order[i + 1] if i + 1 < len(board.order) else None
    for r in out:
        r.pop("next")
    return out


def _segment(s: BS.Segment, board: BS.Board) -> dict[str, Any]:
    return {
        "first": s.first,
        "last": s.last,
        "days": s.days,
        "base_day": s.base_day,
        "base_close": s.base_close,
        "sources": [BS.SRC_TEXT[x] for x in s.sources],
        "kiwoom": BS.SRC_KW in s.sources,
        # 구간 안 날짜별 원종가 — 중간 날부터 비교할 때 화면이 그 앞날 종가를 기준으로 보인다(검증자 r1 F1)
        "closes": [[d, x[3]] for d, x in board.bars(s.first, s.last)],
    }


def _comp_item(c: R.Comparison) -> dict[str, Any]:
    rows = c.result["rows"]
    return {
        "request_id": c.request_id,
        "first": c.first,
        "last": c.last,
        "budget": c.budget,
        "a": c.a.to_dict(),
        "b": c.b.to_dict(),
        "choice": c.choice,
        "choice_text": R.CHOICE_TEXT[c.choice],
        "reason": c.reason,
        "saved_at": c.saved_at,
        "pnl": {k: rows[k]["pnl"] for k in C.ROWS},
        "board_id": c.board.get("board_id"),
    }


def plan_item(p: R.PlanRec) -> dict[str, Any]:
    return {
        "request_id": p.request_id,
        "budget": p.budget,
        "setting": p.setting.to_dict(),
        "start_day": p.start_day,
        "start_open_at": p.start_open_at,
        "base_day": p.base_day,
        "base_close": p.base_close,
        "source": p.source,
        "diff": list(p.diff),
        "choice": p.choice,
        "reason": p.reason,
        "change_reason": p.change_reason,
        "copied_from": p.copied_from,
        "confirmed_at": p.confirmed_at,
        "saved_at": p.saved_at,
    }


def _load_all(root: Path) -> dict[str, Any]:
    comps, bad_c = R.load(root, R.COMP_DIR, R.read_comparison)
    plans, bad_p = R.load(root, R.PLAN_DIR, R.read_plan)
    of = R.plan_reader(root, plans)  # 위에서 읽은 계획만(같은 요청 같은 값)
    obs, bad_o = R.load(root, R.OBS_DIR, lambda p: R.read_observation(p, of))
    return {
        "comparisons": sorted(comps, key=lambda c: c.saved_at, reverse=True),
        "plans": sorted(plans, key=lambda p: p.saved_at, reverse=True),
        "observations": sorted(obs, key=lambda o: o.saved_at, reverse=True),
        "unread": [{"file": f, "why": w} for f, w in bad_c + bad_p + bad_o],
    }


def _evidence_rows(
    root: Path, now: datetime, days: list[str], board: BS.Board
) -> tuple[dict[str, Any], dict[str, PS.Told], dict[str, str]]:
    """[가격 근거 저장] 공통 칸에 넣을 행 — 기존 사팔 화면과 같은 행 모양 · 같은 저장 묶음 값.
    기존 저장이 '장 마감 뒤 받은 행'만 받으므로 그 행만 넣는다(판정 Q2 공통 자리 · 저장 경로는 기존 그대로).
    저장해도 풀리지 않을 행(`price_status.savable`)은 넣지 않고 그 날짜를 따로 돌려준다(POC8-09). 가운데 값 = 넣은 날에 저장 전에
    알릴 분배락 여부."""
    from app.grid_paper import prices as PR
    from app.grid_paper import view as GPV

    try:
        g = GPV.Context.load(root, now)
        got = {d: g.rows[d] for d in days if d in g.rows}
        got = {d: r for d, r in got.items() if PR.closed_row(r, now)}
        t = parse_time(g.batch)
        good, unfit = PS.savable(
            board,
            {d: (r.open, r.high, r.low, r.close) for d, r in got.items()},
            None if t is None else t.astimezone(KST).date().isoformat(),
        )
        rows = [GPV._needed_json(g, r) for d, r in got.items() if d in good]
    except Exception as e:  # noqa: BLE001 — 근거 칸만 비우고 비교는 그대로 쓴다
        return {"batch": None, "rows": [], "error": type(e).__name__}, {}, {}
    return {"batch": g.batch, "rows": rows, "error": None}, good, unfit


def state(ctx: Context, bundle: bool) -> dict[str, Any]:
    b = ctx.board
    need = [d for d in b.order if b.days[d].status == BS.NEED]
    segs = [_segment(s, b) for s in reversed(b.segments())]
    recs = _load_all(ctx.root)
    f = ctx.forward
    kw = b.kiwoom
    ev, good, unfit = _evidence_rows(ctx.root, ctx.now, need, b)
    return C.plain(
        {
            "now": ctx.now.astimezone(KST).isoformat(),
            "ticker": TICKER,
            "name": NAME,
            "rule": RULE,
            "board_id": b.board_id,
            "bundle_running": bundle,
            "segments": segs,
            "blocked": _runs(b),
            "needed_evidence": need,
            "evidence_rows": ev,
            "price": PS.build(
                ctx.root,
                ctx.now,
                b,
                f.base_day,
                unfit,
                good,
                # DB 파일이 없는 것은 '아직 받지 않음' — 있는데 읽지 못한 것과 구분한다
                ev["error"] is not None and (ctx.root / PS.MARKET_DB).is_file(),
            ),
            "kiwoom": {
                "passed": len(kw.get("passed") or []),
                "from": (kw.get("passed") or [None])[0],
                "through": (kw.get("passed") or [None])[-1],
                "held": kw.get("held") or {},
                "text": BS.SRC_TEXT[BS.SRC_KW],
            },
            "sources": b.sources,
            "unread_sources": [{"what": w, "why": y} for w, y in b.unread],
            "forward": {
                "base_day": f.base_day,
                "base_close": f.base_close,
                "base_ok": f.base_ok,
                "base_evidence": f.base_evidence,
                "lookup_close": f.lookup_close,
                "next_day": f.next_day,
                "next_open_at": f.next_open_at,
                "blocked": f.blocked,
            },
            "schedule": ctx.sched.evidence(),
            "comparisons": [_comp_item(c) for c in recs["comparisons"]],
            "plans": [plan_item(p) for p in recs["plans"]],
            "observations": len(recs["observations"]),
            "unread": recs["unread"],
            "entries": ENTRY_TEXT,
        }
    )


# ---------------------------------------------------------------- 입력


def _setting(q: Mapping[str, Any], prefix: str, errs: dict[str, str]):
    d = {k: q.get(prefix + k) for k in ("gap_pct", "levels", "first_weight", "entry")}
    try:
        return parse_setting(d, prefix)
    except SettingError as e:
        errs.update(field_errors(d, prefix) or {e.field: e.message})
        return None


def _budget(q: Mapping[str, Any], errs: dict[str, str]) -> Optional[int]:
    try:
        return parse_budget(q.get("budget"))
    except SettingError as e:
        errs[e.field] = e.message
        return None


def _iso(v: object) -> Optional[str]:
    """`YYYY-MM-DD` 한 꼴만(주 날짜 `2026-W44-5` 같은 다른 ISO 꼴 거절)."""
    if not isinstance(v, str) or not DAY.fullmatch(v):
        return None
    try:
        return date.fromisoformat(v).isoformat()
    except ValueError:
        return None


def _near(board: BS.Board, day: str) -> dict[str, Optional[str]]:
    before = [d for d in board.order if d < day]
    after = [d for d in board.order if d > day]
    return {
        "before": before[-1] if before else None,
        "after": after[0] if after else None,
    }


def window(ctx: Context, q: Mapping[str, Any], errs: dict[str, str]):
    """(구간, 첫 평가일, 끝 거래일) · 막히면 ViewError(가능한 구간 · 가까운 거래일)."""
    b = ctx.board
    first, last = _iso(q.get("first")), _iso(q.get("last"))
    for key, day in (("first", first), ("last", last)):
        if day is None:
            errs[key] = "날짜를 골라 주세요" if not q.get(key) else "날짜 형식이 아님"
    if first and last and first > last:
        errs["last"] = "첫 평가일보다 앞"
    for key, day in (("first", first), ("last", last)):
        if day and key not in errs and day not in b.days:
            n = _near(b, day)
            errs[key] = (
                "거래일이 아님 — 가까운 거래일: "
                + " · ".join(x for x in n.values() if x)
                if any(n.values())
                else "거래일 목록 밖"
            )
    if errs:
        return None
    seg, why = b.window(first, last)  # type: ignore[arg-type]
    return seg, first, last, why


def _overlap(ctx: Context, first: str, last: str) -> list[dict[str, Any]]:
    return [
        _segment(s, ctx.board)
        for s in reversed(ctx.board.segments())
        if s.first <= last and first <= s.last
    ]


def compare_view(ctx: Context, q: Mapping[str, Any]) -> dict[str, Any]:
    errs: dict[str, str] = {}
    budget = _budget(q, errs)
    a = _setting(q, "a_", errs)
    bs = _setting(q, "b_", errs)
    w = window(ctx, q, errs)
    if errs or w is None:
        raise ViewError("입력을 확인해 주세요", errs)
    seg, first, last, why = w
    b = ctx.board
    if seg is None:
        needed = [
            d for d in b.order if first <= d <= last and b.days[d].status == BS.NEED
        ]
        return C.plain(
            {
                "blocked": why,
                "possible": _overlap(ctx, first, last),
                "needed_evidence": needed,
                "board_id": b.board_id,
            }
        )
    rows = b.bars(first, last)
    base = b.base_of(first)
    res = C.compute(budget, a, bs, base.ohlc[3], rows)  # type: ignore[arg-type,index]
    used = {b.days[d].source for d, _ in rows} | {base.source}
    kw = [d for d, _ in rows if b.days[d].source == BS.SRC_KW]
    return C.plain(
        {
            "blocked": "",
            "board_id": b.board_id,
            "base_day": base.day,
            "segment": _segment(seg, b),
            "sources": [BS.SRC_TEXT[x] for x in sorted(used)],
            "kiwoom_used": BS.SRC_KW in used,
            "kiwoom_range": [kw[0], kw[-1]] if kw else None,
            "a": a.to_dict(),  # type: ignore[union-attr]
            "b": bs.to_dict(),  # type: ignore[union-attr]
            "result": res,
        }
    )


def saved_view(ctx: Context, rid: Any) -> dict[str, Any]:
    """보관한 비교 열기 — 그때 저장한 행 · 설정으로 다시 계산(지금 가격판을 쓰지 않음)."""
    if not isinstance(rid, str) or not R.RID.fullmatch(rid):
        raise ViewError("비교 번호 형식이 아님")
    try:
        c = R.read_comparison(R.record_path(ctx.root, R.COMP_DIR, rid))
    except FileNotFoundError:
        raise ViewError("보관한 비교를 찾지 못함") from None
    except R.ERRORS as e:
        raise ViewError(f"비교 기록을 읽지 못함({e})") from None
    res = C.compute(c.budget, c.a, c.b, c.base_close, c.rows)
    kw = c.board.get("kiwoom") or {}
    used = kw.get("used_days") or 0
    return C.plain(
        {
            "blocked": "",
            "board_id": c.board.get("board_id"),
            "board_now": ctx.board.board_id,
            "base_day": c.base_day,
            "kiwoom_used": used > 0,
            "kiwoom_range": (
                [kw.get("used_from"), kw.get("used_through")] if used else None
            ),
            "a": c.a.to_dict(),
            "b": c.b.to_dict(),
            "result": res,
            "saved": _comp_item(c),
        }
    )


def steps_view(ctx: Context, q: Mapping[str, Any]) -> dict[str, Any]:
    errs: dict[str, str] = {}
    budget = _budget(q, errs)
    s = _setting(q, "", errs)
    base_close: Optional[int] = None
    base_day: Optional[str] = None
    if q.get("first"):
        first = _iso(q.get("first"))
        if (
            first is None
            or first not in ctx.board.days
            or ctx.board.order.index(first) == 0
        ):
            errs["first"] = "기준일을 정할 수 없는 날짜"
        else:
            j = ctx.board.base_of(first)
            if j.status in (BS.OK, BS.EX) and j.ohlc is not None:
                base_close, base_day = j.ohlc[3], j.day
            else:
                errs["first"] = f"{j.day} 원종가를 확인할 수 없음"
    else:
        base_close, base_day = ctx.forward.base_close, ctx.forward.base_day
    if errs:
        raise ViewError("입력을 확인해 주세요", errs)
    if base_close is None:
        return C.plain(
            {"blocked": ctx.forward.blocked or "기준가 없음", "base_day": base_day}
        )
    table = steps(budget, s, Decimal(base_close))  # type: ignore[arg-type]
    return C.plain({"blocked": "", "base_day": base_day, **table})
