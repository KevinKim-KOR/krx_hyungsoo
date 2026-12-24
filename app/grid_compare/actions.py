"""POC8-08 쓰기 세 가지 — 비교와 선택 보관 · 모의 시작(계획) · 결과 보관(관찰)(PLAN §6-2 · §7).

결과 `Outcome(outcome, code, message, request_id)` — recorded · already · stale · invalid · error.
같은 번호 규칙(POC7-17 판정 Q5 · Q7 그대로): 완성된 기록이 있으면 그 기록 그대로(같은 내용 = already · 다른 내용 =
ID_CONFLICT · 검사 · 쓰기 없음). 없으면 새 저장 — 묶음 작업 · 자료판을 다시 검사하고 시각을 새로 잰다.
'같은 내용' = 형수님이 확인한 모든 칸(자료판 · 시각은 빼고 본다).

- 쓰기 전 = 읽는 규칙(`R.check_*`)으로 검사한 바이트만 — 저장했다고 답한 기록은 다시 읽힌다.
- 보관 때 화면이 받은 결과 지문을 서버가 다시 계산한 결과와 대조한다. 다르면 저장하지 않는다.
- 계획의 '비교와 다른 칸 목록'은 서버가 가져온 비교 기록과 실제 적용 설정을 대조해 만든다.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from app.grid_compare import basis as BS
from app.grid_compare import compare as C
from app.grid_compare import planning as P
from app.grid_compare import records as R
from app.grid_compare import schedule as SC
from app.grid_compare import view as V
from app.grid_compare.schedule import Unconfirmed
from app.grid_compare.settings import (
    SettingError,
    field_errors,
    parse_budget,
    parse_setting,
)
from app.range_paper.availability import KST, parse_time


@dataclass(frozen=True)
class Outcome:
    outcome: str
    code: str
    message: str
    request_id: Optional[str] = None
    extra: Optional[dict[str, Any]] = None


class Refused(Exception):
    """묶음 작업 중 — 저장하지 않음."""


def _rid(v: object) -> Optional[str]:
    return v if isinstance(v, str) and R.RID.fullmatch(v) else None


def _iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _reason(v: object) -> Optional[str]:
    if v is None:
        return ""
    if not isinstance(v, str) or len(v) > R.REASON_MAX:
        return None
    return v.strip()


def _same_number(
    root: Path,
    folder: Path,
    rid: str,
    stored: Callable[[bool], Outcome],
    new: Callable[[], Outcome],
) -> Outcome:
    """완성된 기록이 있으면 그 기록 그대로 · 없으면 새 저장. 새 저장이 저장하지 못했는데 같은 번호가 그 사이 완성됐으면 그 기록으로."""
    if R.exists(root, folder, rid):
        return stored(False)
    try:
        res = new()
    except Refused:
        if R.exists(root, folder, rid):
            return stored(False)
        raise
    if res.outcome in ("recorded", "already") or not R.exists(root, folder, rid):
        return res
    return stored(False)


def _broken(rid: str, e: Exception) -> Outcome:
    return Outcome(
        "error", "RECORD_BROKEN", f"같은 저장 번호의 기록을 읽지 못함({e})", rid
    )


def _conflict(rid: str) -> Outcome:
    return Outcome(
        "error",
        "ID_CONFLICT",
        "같은 저장 번호로 다른 내용이 이미 저장돼 있음 — 화면을 다시 열어 주세요",
        rid,
    )


def _write(root: Path, folder: Path, rid: str, data: bytes) -> Optional[Outcome]:
    try:
        R.write_once(root, folder, rid, data)
    except FileExistsError:
        return None  # 같은 번호가 그 사이 완성됨 → 호출한 쪽이 저장된 기록으로 답함
    except R.PathError as e:
        return Outcome("error", "BAD_PATH", f"기록 경로를 쓸 수 없음({e})", rid)
    return Outcome("recorded", "RECORDED", "", rid)


# ---------------------------------------------------------------- 비교와 선택 보관


def _comp_inputs(body: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    q = {
        "budget": body.get("budget"),
        "first": body.get("first"),
        "last": body.get("last"),
    }
    for side in ("a", "b"):
        s = body.get(side) if isinstance(body.get(side), dict) else {}
        for k in ("gap_pct", "levels", "first_weight", "entry"):
            q[f"{side}_{k}"] = s.get(k)
    errs: dict[str, str] = {}
    return q, errs


def _same_comp(rec: R.Comparison, body: dict[str, Any]) -> bool:
    try:
        budget = parse_budget(body.get("budget"))
        a = parse_setting(body.get("a") or {}, "a_")
        b = parse_setting(body.get("b") or {}, "b_")
    except (SettingError, AttributeError):
        return False
    return (
        budget,
        a,
        b,
        V._iso(body.get("first")),
        V._iso(body.get("last")),
        body.get("choice"),
        _reason(body.get("reason")),
    ) == (rec.budget, rec.a, rec.b, rec.first, rec.last, rec.choice, rec.reason)


def save_comparison(
    root: Path,
    body: dict[str, Any],
    now: Callable[[], datetime],
    hold: Callable[[], None],
) -> Outcome:
    rid = _rid(body.get("request_id"))
    if rid is None:
        return Outcome(
            "invalid",
            "BAD_REQUEST_ID",
            "저장 번호 형식이 아님 — 화면을 다시 열어 주세요",
        )
    if body.get("choice") not in R.CHOICES:
        return Outcome(
            "invalid",
            "BAD_CHOICE",
            "선택(A · B · 둘 다 보류 · 아직 미정)을 골라 주세요",
            rid,
        )
    reason = _reason(body.get("reason"))
    if reason is None:
        return Outcome("invalid", "BAD_REASON", f"이유는 {R.REASON_MAX}자까지", rid)

    def stored(created: bool) -> Outcome:
        try:
            rec = R.read_comparison(R.record_path(root, R.COMP_DIR, rid))
        except R.ERRORS as e:
            return _broken(rid, e)
        if not _same_comp(rec, body):
            return _conflict(rid)
        if created:
            return Outcome(
                "recorded",
                "RECORDED",
                "비교와 선택을 보관했습니다 · 모의는 시작하지 않았습니다",
                rid,
            )
        return Outcome("already", "ALREADY", "이미 보관한 비교입니다(같은 요청)", rid)

    def new() -> Outcome:
        hold()
        t = now()
        ctx = V.Context.load(root, t)
        q, errs = _comp_inputs(body)
        try:
            view = V.compare_view(ctx, q)
        except V.ViewError as e:
            return Outcome("invalid", "BAD_INPUT", str(e), rid, {"fields": e.fields})
        if body.get("board_id") != ctx.board.board_id:
            return Outcome(
                "stale",
                "STALE_VIEW",
                "화면을 연 뒤 가격판이 바뀌었습니다 — 다시 계산해 주세요",
                rid,
            )
        if view["blocked"]:
            return Outcome(
                "error",
                "NOT_COMPLETE",
                f"완성된 결과가 아니라 보관하지 않음({view['blocked']})",
                rid,
            )
        if body.get("fingerprint") != view["result"]["fingerprint"]:
            return Outcome(
                "stale",
                "STALE_RESULT",
                "보이던 결과와 지금 계산이 다릅니다 — 다시 계산해 주세요",
                rid,
            )
        first, last = view["result"]["first"], view["result"]["last"]
        board = ctx.board
        rows = board.bars(first, last)
        base = board.base_of(first)
        a = parse_setting(body["a"], "a_")
        b = parse_setting(body["b"], "b_")
        j = base.ohlc[3]  # type: ignore[index]
        res = C.compute(parse_budget(body["budget"]), a, b, j, rows)
        hold()
        saved = now()
        data = R.comparison_bytes(
            rid=rid,
            budget=res["budget"],
            a=a,
            b=b,
            rows=rows,
            base_day=base.day,
            base_close=base.ohlc[3],
            board=_board_evidence(
                board, [d for d in board.order if first <= d <= last]
            ),
            schedule=ctx.sched.evidence(),
            result=res,
            choice=body["choice"],
            reason=reason,
            saved_at=_iso(saved),
        )
        try:
            R.check_comparison(data, rid)
        except R.ERRORS as e:
            return Outcome("error", "CHECK_FAILED", f"저장 전 검사에서 걸림({e})", rid)
        w = _write(root, R.COMP_DIR, rid, data)
        return stored(True) if w is None or w.outcome == "recorded" else w

    return _same_number(root, R.COMP_DIR, rid, stored, new)


def _board_evidence(board: BS.Board, used: list[str]) -> dict[str, Any]:
    """그 평가에 쓴 가격판 근거 — 식별값 · 출처(분배락 확인 기간 포함) · 키움 검사 판과 통과 범위(쓴 날만)."""
    kw_days = [d for d in used if board.days[d].source == BS.SRC_KW]
    return C.plain(
        {
            "board_id": board.board_id,
            "version": BS.VERSION,
            "sources": board.sources,
            "kiwoom": {
                "check": board.kiwoom.get("check"),
                "sha256": board.kiwoom.get("sha256"),
                "used_from": kw_days[0] if kw_days else None,
                "used_through": kw_days[-1] if kw_days else None,
                "used_days": len(kw_days),
                "passed": len(board.kiwoom.get("passed") or []),
                "held": board.kiwoom.get("held") or {},
            },
            "ex_dates": board.ex_days(),
        }
    )


# ---------------------------------------------------------------- 모의 시작


def _plan_body(body: dict[str, Any]) -> tuple[Optional[int], Any, dict[str, str]]:
    errs: dict[str, str] = {}
    budget = setting = None
    try:
        budget = parse_budget(body.get("budget"))
    except SettingError as e:
        errs[e.field] = e.message
    raw = body.get("setting") if isinstance(body.get("setting"), dict) else {}
    try:
        setting = parse_setting(raw)
    except SettingError as e:
        errs.update(field_errors(raw) or {e.field: e.message})
    return budget, setting, errs


def _src_key(body: dict[str, Any]) -> Optional[tuple[str, str]]:
    s = body.get("source")
    if s is None:
        return None
    if not isinstance(s, dict):
        return ("?", "?")
    return (s.get("comparison"), s.get("side"))


def _same_plan(rec: R.PlanRec, body: dict[str, Any]) -> bool:
    budget, setting, errs = _plan_body(body)
    if errs:
        return False
    src = None if rec.source is None else (rec.source["comparison"], rec.source["side"])
    return (
        budget,
        setting,
        _src_key(body),
        _reason(body.get("change_reason")),
        body.get("copied_from"),
        body.get("seen_base_day"),
    ) == (
        rec.budget,
        rec.setting,
        src,
        rec.change_reason,
        rec.copied_from,
        rec.seen_base_day,
    )


def save_plan(
    root: Path,
    body: dict[str, Any],
    now: Callable[[], datetime],
    hold: Callable[[], None],
) -> Outcome:
    rid = _rid(body.get("request_id"))
    if rid is None:
        return Outcome(
            "invalid",
            "BAD_REQUEST_ID",
            "저장 번호 형식이 아님 — 화면을 다시 열어 주세요",
        )
    budget, setting, errs = _plan_body(body)
    if errs:
        return Outcome(
            "invalid", "BAD_INPUT", "입력을 확인해 주세요", rid, {"fields": errs}
        )
    change = _reason(body.get("change_reason"))
    if change is None:
        return Outcome(
            "invalid", "BAD_REASON", f"변경 이유는 {R.REASON_MAX}자까지", rid
        )
    copied = body.get("copied_from")
    if copied is not None and _rid(copied) is None:
        return Outcome("invalid", "BAD_COPY", "복사해 온 계획 번호 형식이 아님", rid)
    sk = _src_key(body)
    if sk is not None and (_rid(sk[0]) is None or sk[1] not in R.SIDES):
        return Outcome(
            "invalid", "BAD_SOURCE", "가져온 비교 번호 · 쪽 형식이 아님", rid
        )

    def stored(created: bool) -> Outcome:
        try:
            rec = R.read_plan(R.record_path(root, R.PLAN_DIR, rid))
        except R.ERRORS as e:
            return _broken(rid, e)
        if not _same_plan(rec, body):
            return _conflict(rid)
        at = parse_time(rec.start_open_at).astimezone(KST)
        when = f"{at.month}/{at.day} {at:%H:%M} 시가부터 적용"
        if created:
            return Outcome("recorded", "RECORDED", f"모의를 시작했습니다 — {when}", rid)
        return Outcome(
            "already", "ALREADY", f"이미 시작한 계획입니다(같은 요청) — {when}", rid
        )

    def new() -> Outcome:
        hold()
        t = now()
        ctx = V.Context.load(root, t)
        if body.get("seen_board") != ctx.board.board_id:
            return Outcome(
                "stale",
                "STALE_VIEW",
                "화면을 연 뒤 가격판이 바뀌었습니다 — 다시 확인해 주세요",
                rid,
            )
        f = ctx.forward
        if f.base_day != body.get("seen_base_day"):
            return Outcome(
                "stale",
                "BASE_CHANGED",
                f"검토 중 기준일이 {f.base_day} 로 바뀌었습니다 — 새 기준일의 원가격 근거를 확인해 주세요",
                rid,
            )
        if not f.base_ok or f.base_close is None:
            return Outcome(
                "error",
                "NO_BASE",
                f.blocked or "마지막 마감일 원종가를 확인할 수 없음",
                rid,
            )
        source = choice = None
        reason = ""
        if sk is not None:
            try:
                comp = R.read_comparison(R.record_path(root, R.COMP_DIR, sk[0]))
            except R.ERRORS as e:
                return Outcome(
                    "error", "NO_COMPARISON", f"가져온 비교 기록을 읽지 못함({e})", rid
                )
            if comp.choice != sk[1]:
                return Outcome(
                    "error",
                    "CHOICE_MISMATCH",
                    "가져온 비교의 선택이 이 쪽이 아님 — 먼저 그 쪽으로 보관해 주세요",
                    rid,
                )
            source = {
                "comparison": comp.request_id,
                "side": sk[1],
                "setting": comp.setting_of(sk[1]).to_dict(),
                "budget": comp.budget,
            }
            choice, reason = sk[1], comp.reason
        if copied is not None:
            try:
                R.read_plan(R.record_path(root, R.PLAN_DIR, copied))
            except R.ERRORS as e:
                return Outcome(
                    "error", "NO_COPY", f"복사해 온 계획을 읽지 못함({e})", rid
                )
        # 내용 고정 → 쓰기 직전 묶음 작업 재확인 → 확정 시각
        hold()
        confirmed = now()
        try:
            again, unknown = ctx.sched.last_closed_confirmed(confirmed)
            if unknown is not None:
                raise Unconfirmed(unknown)
            start, start_at = ctx.sched.first_open_after(confirmed)
        except Unconfirmed as e:
            return Outcome(
                "error",
                "NO_SESSION",
                f"{e.day} 거래일 · 개장 시각 확인 필요 — 이 계획은 시작하지 않음",
                rid,
            )
        if again != f.base_day:
            return Outcome(
                "stale",
                "BASE_CHANGED",
                f"검토 중 기준일이 {again} 로 바뀌었습니다 — 새 기준일의 원가격 근거를 확인해 주세요",
                rid,
            )
        data = R.plan_bytes(
            rid=rid,
            setting=setting,
            budget=budget,
            schedule=ctx.sched.evidence(),
            base_day=f.base_day,
            base_close=f.base_close,
            base_evidence=f.base_evidence or {},
            seen_board=ctx.board.board_id,
            seen_base_day=f.base_day,
            source=source,
            choice=choice,
            reason=reason,
            change_reason=change,
            copied_from=copied,
            confirmed_at=_iso(confirmed),
            start_day=start,
            start_open_at=start_at.isoformat(),
            saved_at=_iso(max(now(), confirmed)),
        )
        try:
            R.check_plan(data, rid)
        except R.ERRORS as e:
            return Outcome("error", "CHECK_FAILED", f"저장 전 검사에서 걸림({e})", rid)
        w = _write(root, R.PLAN_DIR, rid, data)
        return stored(True) if w is None or w.outcome == "recorded" else w

    return _same_number(root, R.PLAN_DIR, rid, stored, new)


# ---------------------------------------------------------------- 결과 보관


def save_observation(
    root: Path,
    body: dict[str, Any],
    now: Callable[[], datetime],
    hold: Callable[[], None],
) -> Outcome:
    rid = _rid(body.get("request_id"))
    plan = _rid(body.get("plan"))
    if rid is None or plan is None:
        return Outcome(
            "invalid",
            "BAD_REQUEST_ID",
            "저장 번호 · 계획 번호 형식이 아님 — 화면을 다시 열어 주세요",
        )
    seen = body.get("seen_at")
    if parse_time(seen) is None:
        return Outcome(
            "invalid",
            "BAD_SEEN",
            "화면이 평가를 받은 시각이 없음 — 다시 열어 주세요",
            rid,
        )
    of = R.plan_reader(root)

    def stored(created: bool) -> Outcome:
        try:
            rec = R.read_observation(R.record_path(root, R.OBS_DIR, rid), of)
        except R.ERRORS as e:
            return _broken(rid, e)
        if (rec.plan, rec.end_day, rec.fingerprint) != (
            plan,
            body.get("end_day"),
            body.get("fingerprint"),
        ):
            return _conflict(rid)
        if created:
            return Outcome("recorded", "RECORDED", "지금 결과를 보관했습니다", rid)
        return Outcome("already", "ALREADY", "이미 보관한 결과입니다(같은 요청)", rid)

    def new() -> Outcome:
        hold()
        t = now()
        ctx = V.Context.load(root, t)
        if body.get("board_id") != ctx.board.board_id:
            return Outcome(
                "stale",
                "STALE_VIEW",
                "화면을 연 뒤 가격판이 바뀌었습니다 — 다시 열어 주세요",
                rid,
            )
        try:
            p = of(plan)
        except R.ERRORS as e:
            return Outcome("error", "NO_PLAN", f"계획 기록을 읽지 못함({e})", rid)
        # 화면 · 다시 계산과 같은 평가 한 곳(고정 시작점 대조 포함)
        rows, _, _ = P.evaluate(ctx, p)
        res = C.forward(p.budget, p.setting, p.base_close, rows)
        gap = P.gap_days(ctx.board, p) if rows else []
        end = rows[-1][0] if rows else None
        if end != body.get("end_day") or res["fingerprint"] != body.get("fingerprint"):
            return Outcome(
                "stale",
                "STALE_RESULT",
                "보이던 결과와 지금 평가가 다릅니다 — 다시 열어 주세요",
                rid,
            )
        # 화면 시각 = 계획 확정 · 평가 끝 날 마감 뒤 · 지금 앞(관찰 기록 읽기와 같은 하한 함수)
        floor = SC.seen_floor(ctx.sched.evidence(), p.confirmed_at, end)
        if floor is None or not floor <= parse_time(seen) <= t:
            return Outcome(
                "invalid",
                "BAD_SEEN",
                "화면이 결과를 받은 시각이 계획 · 평가 날짜와 맞지 않음 — 다시 열어 주세요",
                rid,
            )
        hold()
        data = R.observation_bytes(
            rid=rid,
            plan=plan,
            end_day=end,
            board=_board_evidence(ctx.board, gap + [d for d, _ in rows]),
            schedule=ctx.sched.evidence(),
            gap_days=gap,
            rows=rows,
            result=res,
            seen_at=seen,
            saved_at=_iso(now()),
        )
        try:
            R.check_observation(data, rid, of)
        except R.ERRORS as e:
            return Outcome("error", "CHECK_FAILED", f"저장 전 검사에서 걸림({e})", rid)
        w = _write(root, R.OBS_DIR, rid, data)
        return stored(True) if w is None or w.outcome == "recorded" else w

    return _same_number(root, R.OBS_DIR, rid, stored, new)
