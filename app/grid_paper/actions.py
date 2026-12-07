"""POC7-17 — 쓰기 두 가지: 전향 모의 계획 저장 · 가격 근거 추가(PLAN V2 §0 C6 · C7).

결과는 `Outcome(outcome, code, message, request_id)`:
recorded(새로 저장) · already(같은 요청 id 로 이미 저장 · 같은 내용) · stale(화면이 본 자료판과 지금 자료판이 다름)
· invalid(입력이 틀림) · error(같은 요청 id 에 다른 내용 · 확정 종가 없음 등).
묶음 작업 중 거절(refused): 새 저장만 처음 · 쓰기 직전 두 번 `hold()` 로 확인한다. 이미 저장한 번호의 재시도는
묶음 작업 중에도 저장된 결과를 그대로 돌려준다(판정 Q7 — '저장하지 않았습니다'로 답하지 않음).
같은 번호 규칙은 `_same_number` 한 곳 — 새 저장이 저장하지 못했다고 답할 때도(예상 밖 예외 제외) 그 사이 완성된 같은 번호 기록이
있으면 그 기록으로 답한다.

- 쓰기 전 = 읽는 규칙(`RC.check_plan` · `RC.check_evidence`)으로 검사한 바이트만 — 저장했다고 답한 기록은 다시 읽힌다.
- 전향 계획(Q5 보완 판정 2026-12-07): 묶음 작업 · 화면 자료판 대조 → 계획 내용 고정 → 쓰기 직전 묶음 작업 재확인
  → 확정 시각을 잰다 → 그보다 엄격히 뒤 첫 정규장 시가를 적용 시작으로 같은 기록에 고정 → 완성된 파일 하나를 쓴다.
  쓰기가 늦어 파일이 그 시가 뒤에 이름을 얻어도 기록대로 평가한다(판정이 허용 · 확정 표시 파일 없음).
- 같은 저장 번호: 완성된 계획이 있으면 저장된 기록 그대로(already · 다른 내용 = ID_CONFLICT · 검사 · 쓰기 없음).
  없으면(저장 전 실패 · 서버 중단) 새 저장 — 묶음 작업 · 자료판을 다시 검사하고 확정 시각도 새로 잰다.
  파일은 지우거나 고쳐 쓰지 않는다.
- 같은 내용 기준: 계획 = 기준가 · 간격 · 단계 수 · 예산(`_same_plan`) · 가격 근거 = 날짜 · 네 값 · 분배락 날짜 · 출처 글
  (`_same_evidence`). 하나라도 다르면 ID_CONFLICT · 저장된 파일 그대로. 자료판은 저장 당시 상황이라 둘 다 비교하지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

from app.grid_paper import prices as PR
from app.grid_paper import records as RC
from app.grid_paper.plan import Plan, PlanInputError, make_plan
from app.grid_paper.view import Context
from app.range_paper import inputs as IN
from app.range_paper.availability import KST, parse_time

RECORDED_BY = "사용자(PC 「사팔 모의 점검」 화면)"
MAX_SOURCE = 200


@dataclass(frozen=True)
class Outcome:
    outcome: str
    code: str
    message: str
    request_id: Optional[str] = None


class Refused(Exception):
    """묶음 작업 중 — 저장하지 않음."""


def _rid(v: object) -> Optional[str]:
    return v if isinstance(v, str) and RC.RID.fullmatch(v) else None


def _same_plan(rec: RC.PlanRecord, body: dict[str, Any]) -> bool:
    try:
        p = make_plan(
            body.get("base_price"),
            body.get("step_pct"),
            body.get("levels"),
            body.get("budget"),
        )
    except PlanInputError:
        return False
    q = rec.plan
    return (p.base_price, p.step_pct, p.levels, p.budget) == (
        q.base_price,
        q.step_pct,
        q.levels,
        q.budget,
    )


def _broken(rid: str, e: Exception) -> Outcome:
    return Outcome(
        "error",
        "RECORD_BROKEN",
        f"같은 저장 번호의 저장 기록을 읽지 못함({e})",
        rid,
    )


def _stored_plan(path: Path, body: dict[str, Any], rid: str, created: bool) -> Outcome:
    """완성된 계획 파일이 있음 — 그 기록 그대로(같은 계획이면 recorded/already · 다르면 ID_CONFLICT)."""
    try:
        rec = RC.read_plan(path)
    except (IN.RecordError, OSError) as e:
        return _broken(rid, e)
    if not _same_plan(rec, body):
        return Outcome(
            "error",
            "ID_CONFLICT",
            "같은 저장 번호로 다른 계획이 이미 저장돼 있음 — 화면을 다시 열어 주세요",
            rid,
        )
    at = parse_time(rec.start_open_at).astimezone(KST)
    when = f"{at.month}/{at.day} {at:%H:%M} 시가부터 적용"
    if created:
        return Outcome(
            "recorded", "RECORDED", f"모의 계획을 저장했습니다 — {when}", rid
        )
    return Outcome(
        "already", "ALREADY", f"이미 저장한 계획입니다(같은 요청) — {when}", rid
    )


def _same_number(
    root: Path,
    folder: Path,
    rid: str,
    stored: Callable[[], Outcome],
    new: Callable[[], Outcome],
) -> Outcome:
    """같은 저장 번호 규칙(판정 Q7) — 완성된 기록이 있으면 그 기록 그대로(검사 · 쓰기 없음) · 없으면 새 저장.
    새 저장이 답을 내고 끝났는데 저장하지 못했으면(stale · invalid · error · 묶음 작업 거절 `Refused`) 같은 번호가
    그 사이 완성됐는지 다시 보고, 있으면 그 기록으로 답한다. 예상 밖 예외는 다시 보지 않고 그대로 올린다(API 가
    `UNEXPECTED` 로 알림 · 같은 버튼을 다시 누르면 첫 줄 확인으로 저장된 기록을 받음 · 결과서 §5)."""
    if RC.exists(root, folder, rid):
        return stored()
    try:
        res = new()
    except Refused:
        if RC.exists(root, folder, rid):
            return stored()
        raise
    if res.outcome in ("recorded", "already") or not RC.exists(root, folder, rid):
        return res
    return stored()


def save_plan(
    root: Path,
    body: dict[str, Any],
    now: Callable[[], datetime],
    hold: Callable[[], None],
) -> Outcome:
    """전향 모의 계획 저장 — 계획만(판정 Q7 (a)). `hold()` 는 묶음 작업이면 `Refused`."""
    rid = _rid(body.get("request_id"))
    if rid is None:
        return Outcome(
            "invalid",
            "BAD_REQUEST_ID",
            "저장 번호 형식이 아님 — 화면을 다시 열어 주세요",
        )
    try:
        plan = make_plan(
            body.get("base_price"),
            body.get("step_pct"),
            body.get("levels"),
            body.get("budget"),
        )
    except PlanInputError as e:
        return Outcome("invalid", "BAD_INPUT", str(e), rid)
    path = root / RC.PLANS_DIR / f"{rid}.json"
    return _same_number(
        root,
        RC.PLANS_DIR,
        rid,
        lambda: _stored_plan(path, body, rid, created=False),
        lambda: _new_plan(root, body, rid, plan, path, now, hold),
    )


def _new_plan(
    root: Path,
    body: dict[str, Any],
    rid: str,
    plan: Plan,
    path: Path,
    now: Callable[[], datetime],
    hold: Callable[[], None],
) -> Outcome:
    """새 계획 저장 — 묶음 작업 · 자료판 확인 → 내용 고정 → 묶음 작업 재확인 → 확정 시각 → 쓰기."""
    hold()  # 새 저장 — 처음 확인
    t = now()
    ctx = Context.load(root, t)
    if body.get("batch") != ctx.batch:
        return Outcome(
            "stale",
            "STALE_VIEW",
            "화면을 연 뒤 시세가 새로 들어왔습니다 — 새 값으로 다시 확인해 주세요",
            rid,
        )
    latest = PR.latest_closed(ctx.rows, t)
    if latest is None:
        return Outcome(
            "error", "NO_CLOSE", "확정 종가가 없어 기준일을 정할 수 없음", rid
        )
    kind = "확정 종가" if plan.base_price == latest.close else "직접 입력"
    # 여기까지 계획 내용 고정(t 까지의 자료만) → 쓰기 직전 묶음 작업 재확인 → 확정 시각
    hold()
    confirmed = now()
    try:
        start, start_at = PR.first_open_after(confirmed, ctx.cal)
    except IN.InputError as e:
        return Outcome("error", "NO_SESSION", str(e), rid)
    data = RC.plan_bytes(
        rid=rid,
        plan=plan,
        base_date=latest.day,
        base_kind=kind,
        base_day=latest.day if kind == "확정 종가" else None,
        base_fetched_at=latest.fetched_at if kind == "확정 종가" else None,
        confirmed_at=confirmed.astimezone(KST).isoformat(),
        start_day=start,
        start_open_at=start_at.isoformat(),
        batch=ctx.batch or "",
    )
    try:
        RC.check_plan(data, rid)
    except IN.RecordError as e:
        return _unreadable(rid, e)
    created = RC.write_once(path, data)  # 같은 번호가 먼저 완성됐으면 그 기록을 따른다
    return _stored_plan(path, body, rid, created=created)


def _unreadable(rid: str, e: Exception) -> Outcome:
    return Outcome(
        "error",
        "RECORD_CHECK",
        f"저장할 기록이 읽는 규칙에 맞지 않아 저장하지 않음({e}) — 개발자에게 알려 주세요",
        rid,
    )


def _rows_in(v: object) -> Optional[list[tuple[str, tuple[float, ...]]]]:
    if not isinstance(v, list) or not 0 < len(v) <= RC.EVIDENCE_MAX_ROWS:
        return None
    out = []
    for r in v:
        if (
            not isinstance(r, list)
            or len(r) != 5
            or not isinstance(r[0], str)
            or not IN.DAY.fullmatch(r[0])
        ):
            return None
        vals = r[1:]
        if any(isinstance(x, bool) or not isinstance(x, (int, float)) for x in vals):
            return None
        out.append((r[0], tuple(float(x) for x in vals)))
    days = [d for d, _ in out]
    return out if days == sorted(set(days)) else None


def _evidence_content(
    rows: Sequence[tuple[str, tuple[float, ...]]], exs: Sequence[str], source: str
) -> tuple[RC.ExCheck, list[str]]:
    """사용자가 확인한 내용 → 기록의 (분배락 확인, 근거 문장). 저장과 같은 요청 비교가 이 한 함수를 쓴다."""
    ex = RC.ExCheck(rows[0][0], rows[-1][0], tuple(sorted(exs)))
    text = source.strip()
    return ex, [
        f"{text} 와 시가 · 고가 · 저가 · 종가 대조 일치(PC 화면 확인)",
        f"분배락 확인 {ex.start} ~ {ex.through}: {', '.join(ex.ex_dates) or '없음'}(PC 화면 확인)",
    ]


def _same_evidence(
    e: RC.Evidence,
    rows: Sequence[tuple[str, tuple[float, ...]]],
    exs: Sequence[str],
    source: str,
) -> bool:
    """같은 요청 = 사용자가 확인한 내용 전부가 같다 — 날짜 · 네 값 · 분배락 날짜 · 출처 글.
    자료판(fetched_at)은 확인 내용이 아니라 저장 당시 상황이라 비교하지 않는다(계획의 `_same_plan` 과 같은 기준)."""
    ex, lines = _evidence_content(rows, exs, source)
    return (
        [d for d, _ in rows] == list(e.rows)
        and all(all(IN.same_price(a, b) for a, b in zip(e.rows[d], v)) for d, v in rows)
        and e.ex_check == ex
        and list(e.evidence) == lines
    )


def save_evidence(
    root: Path,
    body: dict[str, Any],
    now: Callable[[], datetime],
    hold: Callable[[], None],
) -> Outcome:
    """가격 근거 추가 — 확인한 날짜의 네 값 · 출처 · 그 기간 분배락 확인(판정 Q8)."""
    rid = _rid(body.get("request_id"))
    if rid is None:
        return Outcome(
            "invalid",
            "BAD_REQUEST_ID",
            "저장 번호 형식이 아님 — 화면을 다시 열어 주세요",
        )
    rows = _rows_in(body.get("rows"))
    if rows is None:
        return Outcome(
            "invalid",
            "BAD_ROWS",
            "확인할 날짜 목록이 약속과 다름 — 화면을 다시 열어 주세요",
            rid,
        )
    source = body.get("source")
    if not isinstance(source, str) or not source.strip() or len(source) > MAX_SOURCE:
        return Outcome(
            "invalid",
            "NO_SOURCE",
            "대조한 출처를 적어 주세요(예: 증권사 앱 일별 시세)",
            rid,
        )
    if body.get("confirm_price") is not True or body.get("confirm_ex") is not True:
        return Outcome(
            "invalid",
            "NOT_CONFIRMED",
            "가격 대조와 분배락 확인 두 칸을 모두 확인해 주세요",
            rid,
        )
    days = [d for d, _ in rows]
    exs = body.get("ex_dates", [])
    if (
        not isinstance(exs, list)
        or any(e not in days for e in exs)
        or len(set(exs)) != len(exs)
    ):
        return Outcome(
            "invalid",
            "BAD_EX",
            "분배락 날짜는 확인한 날짜 가운데서만 고를 수 있음",
            rid,
        )
    path = root / RC.EVIDENCE_DIR / f"{rid}.json"
    return _same_number(
        root,
        RC.EVIDENCE_DIR,
        rid,
        lambda: _stored_evidence(path, rows, exs, source, rid),
        lambda: _new_evidence(root, body, rid, rows, exs, source, path, now, hold),
    )


def _new_evidence(
    root: Path,
    body: dict[str, Any],
    rid: str,
    rows: list[tuple[str, tuple[float, ...]]],
    exs: list[str],
    source: str,
    path: Path,
    now: Callable[[], datetime],
    hold: Callable[[], None],
) -> Outcome:
    """새 근거 저장 — 묶음 작업 · 자료판 · 지금 확정 행 대조 → 쓰기 직전 묶음 작업 재확인 → 쓰기."""
    days = [d for d, _ in rows]
    hold()  # 새 저장 — 처음 확인
    t = now()
    ctx = Context.load(root, t)
    if body.get("batch") != ctx.batch:
        return Outcome(
            "stale",
            "STALE_VIEW",
            "화면을 연 뒤 시세가 새로 들어왔습니다 — 새 값으로 다시 확인해 주세요",
            rid,
        )
    srcs = set()
    for d, v in rows:
        r = ctx.rows.get(d)
        cur = r.values() if r is not None and PR.closed_row(r, t) else None
        if cur is None or not all(IN.same_price(a, b) for a, b in zip(cur, v)):
            return Outcome(
                "stale",
                "STALE_ROWS",
                f"{d} 값이 지금 자료와 다름 — 화면을 다시 열어 주세요",
                rid,
            )
        srcs.add(r.source)  # type: ignore[union-attr]
    if len(srcs) != 1:
        return Outcome(
            "invalid",
            "MIXED_SOURCE",
            "출처가 다른 행이 섞여 있음 — 날짜를 나눠 확인해 주세요",
            rid,
        )
    for a, b in zip(days, days[1:]):
        if PR.next_day(a, ctx.cal) != b:
            return Outcome(
                "invalid",
                "GAP",
                "빠진 거래일 없이 이어진 날짜만 한 번에 확인할 수 있음",
                rid,
            )
    ex, lines = _evidence_content(rows, exs, source)
    recorded = now().astimezone(KST).isoformat()
    data = RC.evidence_bytes(
        rid=rid,
        source=srcs.pop(),
        fetched_at=ctx.batch or "",
        rows=[[d, *v] for d, v in rows],
        ex_check=ex,
        evidence=lines,
        recorded_at=recorded,
        recorded_by=RECORDED_BY,
    )
    try:
        RC.check_evidence(data, rid)
    except IN.RecordError as e:
        return _unreadable(rid, e)
    hold()
    if not RC.write_once(path, data):
        return _stored_evidence(path, rows, exs, source, rid)
    return Outcome(
        "recorded", "RECORDED", f"가격 근거 {len(rows)}일을 저장했습니다", rid
    )


def _stored_evidence(path: Path, rows, exs, source: str, rid: str) -> Outcome:
    try:
        e = RC.read_evidence(path)
    except (IN.RecordError, OSError) as err:
        return Outcome(
            "error",
            "RECORD_BROKEN",
            f"같은 저장 번호의 저장 기록을 읽지 못함({err})",
            rid,
        )
    if not _same_evidence(e, rows, exs, source):
        return Outcome(
            "error",
            "ID_CONFLICT",
            "같은 저장 번호로 다른 근거가 이미 저장돼 있음 — 화면을 다시 열어 주세요",
            rid,
        )
    return Outcome("already", "ALREADY", "이미 저장한 근거입니다(같은 요청)", rid)
