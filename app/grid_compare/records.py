"""POC8-08 기록 세 종류 — 비교 · 계획 · 관찰(PLAN §7-1).

- 읽는 곳 한 곳 · 엄격 검사: 칸 · 종류 · 날짜 · 값 · 설정을 확인하고, 저장된 행과 설정으로 결과를 다시 계산해 기록과 맞춘다.
  틀린 기록은 '읽지 못한 기록'으로 따로 세고 쓰지 않는다.
- 덮어쓰지 않는다(새 파일만). 경로의 폴더 · 파일이 연결(링크)이거나 종류가 틀리면 읽기 · 쓰기 전에 거절한다.
- 공식 연구 기록과 구별한다 — 모든 기록에 '개인 비교(회고)'.
- 기록마다 내용 해시(`content_sha256` · 그 칸을 뺀 정규 글자의 sha256)를 둔다. 다시 계산할 수 없는 칸
  (가격판 · 일정 근거 · 기준일 등)이 바뀐 기록도 읽지 않음으로 센다. 해시까지 다시 맞춘 고의 수정은 막지 못한다.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

from app.grid_compare import compare as C
from app.grid_compare import schedule as SC
from app.grid_compare.store import (  # noqa: F401 — 부르는 쪽은 records 이름으로 쓴다
    COMP_DIR,
    MAX_FILES,
    OBS_DIR,
    PLAN_DIR,
    RESEARCH,
    PathError,
    check_file,
    exists,
    files,
    record_path,
    write_once,
)
from app.grid_compare.record_fields import (  # noqa: F401 — 상수는 부르는 쪽이 records 이름으로 쓴다
    BOARD_ID,
    REASON_MAX,
    RID,
    SIDES,
    base_ev as _base_ev,
    board_ev as _board_ev,
    budget_of as _budget,
    ex_dates_all as _ex_dates_all,
    hex_of as _hex,
    int_of as _int,
    rid_of as _rid,
    rows_of as _rows,
    schedule_ev as _schedule_ev,
    setting_of as _setting,
    source_of as _source,
    str_of as _str,
    time_of as _time,
)
from app.grid_compare.settings import (
    COST_TEXT,
    RULE,
    TICKER,
    Setting,
    allocate,
)
from app.range_paper import inputs as IN
from app.range_paper.availability import KST, parse_time
from app.range_paper.inputs import RecordError

COMP_SCHEMA = "poc8_08_comparison_v1"
PLAN_SCHEMA = "poc8_08_plan_v1"
OBS_SCHEMA = "poc8_08_observation_v1"
KIND = "개인 비교(회고)"
MAX_BYTES = 2 * 1024 * 1024
DIGEST = "content_sha256"
CHOICES = ("A", "B", "both_hold", "undecided")
CHOICE_TEXT = {"A": "A", "B": "B", "both_hold": "둘 다 보류", "undecided": "아직 미정"}
DIFF_FIELDS = ("budget", "gap_pct", "levels", "first_weight", "entry")

COMP_KEYS = (
    "schema kind ticker request_id rule cost budget a b first last base_day base_close"
    " rows board schedule result fingerprint choice reason saved_at content_sha256"
).split()
PLAN_KEYS = (
    "schema kind ticker request_id rule cost schedule budget allocations unallocated setting"
    " base_day base_close base_evidence seen_board seen_base_day source diff choice reason"
    " change_reason copied_from confirmed_at start_day start_open_at saved_at content_sha256"
).split()
OBS_KEYS = (
    "schema kind ticker request_id plan end_day board_id board schedule gap_days rows result"
    " fingerprint seen_at saved_at content_sha256"
).split()


@dataclass(frozen=True)
class Comparison:
    request_id: str
    budget: int
    a: Setting
    b: Setting
    first: str
    last: str
    base_day: str
    base_close: int
    rows: tuple[tuple[str, tuple[int, int, int, int]], ...]
    board: dict[str, Any]
    schedule: dict[str, Any]
    result: dict[str, Any]
    fingerprint: str
    choice: str
    reason: str
    saved_at: str

    def setting_of(self, side: str) -> Setting:
        return self.a if side == "A" else self.b


@dataclass(frozen=True)
class PlanRec:
    request_id: str
    budget: int
    setting: Setting
    base_day: str
    base_close: int
    base_evidence: dict[str, Any]
    seen_board: str
    seen_base_day: str
    source: Optional[dict[str, Any]]
    diff: tuple[dict[str, Any], ...]
    choice: str
    reason: str
    change_reason: str
    copied_from: Optional[str]
    confirmed_at: str
    start_day: str
    start_open_at: str
    saved_at: str
    schedule: dict[str, Any]


@dataclass(frozen=True)
class Observation:
    request_id: str
    plan: str
    end_day: Optional[str]
    board_id: str
    rows: tuple[tuple[str, tuple[int, int, int, int]], ...]
    result: dict[str, Any]
    fingerprint: str
    seen_at: str
    saved_at: str
    board: dict[str, Any]
    schedule: dict[str, Any]
    gap_days: tuple[str, ...]


# ---------------------------------------------------------------- 공통 검사


def _read(path: Path) -> dict:
    d, _ = IN.read_json(path, strict=True, max_bytes=MAX_BYTES)
    return d


def _sealed(rec: dict[str, Any]) -> bytes:
    """기록 글자 = 내용 해시를 붙인 정규 글자 + 줄바꿈."""
    body = dict(rec)
    body[DIGEST] = hashlib.sha256(C.canonical(rec)).hexdigest()
    return C.canonical(body) + b"\n"


def _head(d: dict, keys: list[str], schema: str, stem: Optional[str]) -> str:
    IN._keys(d, keys, "기록")
    if d["schema"] != schema or d["kind"] != KIND or d["ticker"] != TICKER:
        raise RecordError("기록의 종류 · 종목이 다름")
    rid = _rid(d["request_id"], stem)
    want = hashlib.sha256(
        C.canonical({k: v for k, v in d.items() if k != DIGEST})
    ).hexdigest()
    if not isinstance(d[DIGEST], str) or d[DIGEST] != want:
        raise RecordError("기록 내용 해시가 다름(바뀌었거나 손상)")
    return rid


def summary(result: dict[str, Any]) -> dict[str, Any]:
    """기록에 두는 결과 — 일별 장부(다시 계산 가능)를 뺀 정규 글자."""
    return C.plain({k: v for k, v in result.items() if k != "detail"})


# ---------------------------------------------------------------- 비교


def comparison_bytes(**kw: Any) -> bytes:
    rec = {
        "schema": COMP_SCHEMA,
        "kind": KIND,
        "ticker": TICKER,
        "request_id": kw["rid"],
        "rule": RULE,
        "cost": COST_TEXT,
        "budget": kw["budget"],
        "a": kw["a"].to_dict(),
        "b": kw["b"].to_dict(),
        "first": kw["rows"][0][0],
        "last": kw["rows"][-1][0],
        "base_day": kw["base_day"],
        "base_close": kw["base_close"],
        "rows": [[d, *ohlc] for d, ohlc in kw["rows"]],
        "board": kw["board"],
        "schedule": kw["schedule"],
        "result": summary(kw["result"]),
        "fingerprint": kw["result"]["fingerprint"],
        "choice": kw["choice"],
        "reason": kw["reason"],
        "saved_at": kw["saved_at"],
    }
    return _sealed(rec)


def _comparison(d: dict, stem: Optional[str]) -> Comparison:
    rid = _head(d, COMP_KEYS, COMP_SCHEMA, stem)
    if d["rule"] != RULE or d["cost"] != COST_TEXT:
        raise RecordError("규칙 판 · 비용이 지금 읽는 규칙과 다름")
    budget = _budget(d["budget"])
    a, b = _setting(d["a"], "A"), _setting(d["b"], "B")
    rows = _rows(d["rows"])
    base_day = IN._day(d["base_day"], "base_day")
    base_close = _int(d["base_close"], "base_close")
    if (
        d["first"] != rows[0][0]
        or d["last"] != rows[-1][0]
        or not base_day < rows[0][0]
    ):
        raise RecordError("기간 · 기준일이 행과 맞지 않음")
    _board_ev(d["board"], [x for x, _ in rows])
    _schedule_ev(d["schedule"])
    if d["choice"] not in CHOICES:
        raise RecordError("선택 값이 약속과 다름")
    reason = _str(d["reason"], "reason", empty=True)
    saved = _time(d["saved_at"], "saved_at")
    res = C.compute(budget, a, b, base_close, rows)
    if res["fingerprint"] != d["fingerprint"] or summary(res) != d["result"]:
        raise RecordError("저장된 행 · 설정으로 다시 계산한 결과가 기록과 다름")
    return Comparison(
        rid,
        budget,
        a,
        b,
        rows[0][0],
        rows[-1][0],
        base_day,
        base_close,
        rows,
        d["board"],
        d["schedule"],
        d["result"],
        d["fingerprint"],
        d["choice"],
        reason,
        saved,
    )


def check_comparison(data: bytes, rid: str) -> Comparison:
    return _comparison(_from_bytes(data), rid)


def read_comparison(path: Path) -> Comparison:
    return _comparison(_read(path), path.stem)


# ---------------------------------------------------------------- 계획


def plan_diff(
    source: Optional[dict[str, Any]], budget: int, s: Setting
) -> list[dict[str, Any]]:
    """가져온 비교의 설정 · 예산 ↔ 실제 적용 — 다른 칸(이전 값 · 새 값). 비교 없이 시작하면 빈 목록."""
    if source is None:
        return []
    before = dict(source["setting"], budget=source["budget"])
    after = dict(s.to_dict(), budget=budget)
    return [
        {"field": f, "before": before[f], "after": after[f]}
        for f in DIFF_FIELDS
        if before[f] != after[f]
    ]


def plan_bytes(**kw: Any) -> bytes:
    s: Setting = kw["setting"]
    amounts, free = allocate(kw["budget"], s)
    rec = {
        "schema": PLAN_SCHEMA,
        "kind": KIND,
        "ticker": TICKER,
        "request_id": kw["rid"],
        "rule": RULE,
        "cost": COST_TEXT,
        "schedule": kw["schedule"],
        "budget": kw["budget"],
        "allocations": list(amounts),
        "unallocated": free,
        "setting": s.to_dict(),
        "base_day": kw["base_day"],
        "base_close": kw["base_close"],
        "base_evidence": kw["base_evidence"],
        "seen_board": kw["seen_board"],
        "seen_base_day": kw["seen_base_day"],
        "source": kw["source"],
        "diff": plan_diff(kw["source"], kw["budget"], s),
        "choice": kw["choice"],
        "reason": kw["reason"],
        "change_reason": kw["change_reason"],
        "copied_from": kw["copied_from"],
        "confirmed_at": kw["confirmed_at"],
        "start_day": kw["start_day"],
        "start_open_at": kw["start_open_at"],
        "saved_at": kw["saved_at"],
    }
    return _sealed(rec)


def _plan(d: dict, stem: Optional[str]) -> PlanRec:
    rid = _head(d, PLAN_KEYS, PLAN_SCHEMA, stem)
    if d["rule"] != RULE or d["cost"] != COST_TEXT:
        raise RecordError("규칙 판 · 비용이 지금 읽는 규칙과 다름")
    budget = _budget(d["budget"])
    s = _setting(d["setting"], "설정")
    amounts, free = allocate(budget, s)
    if d["allocations"] != list(amounts) or d["unallocated"] != free:
        raise RecordError("회차 배정이 예산 · 설정과 맞지 않음")
    _schedule_ev(d["schedule"])
    base_day = IN._day(d["base_day"], "base_day")
    base_close = _int(d["base_close"], "base_close")
    _base_ev(d["base_evidence"], base_close)
    seen_base = IN._day(d["seen_base_day"], "seen_base_day")
    if seen_base != base_day:
        raise RecordError("화면이 본 기준일과 기록 기준일이 다름")
    _hex(d["seen_board"], BOARD_ID, "seen_board")
    source = _source(d["source"])
    if d["diff"] != plan_diff(source, budget, s):
        raise RecordError("비교와 다른 칸 목록이 다시 대조한 값과 다름")
    choice = d["choice"]
    if source is None:
        if choice is not None:
            raise RecordError("비교 없이 시작한 계획에 선택이 있음")
    elif choice != source["side"]:
        raise RecordError("계획 선택과 가져온 쪽이 다름")
    reason = _str(d["reason"], "reason", empty=True)
    change = _str(d["change_reason"], "change_reason", empty=True)
    copied = None if d["copied_from"] is None else _rid(d["copied_from"], None)
    confirmed = _time(d["confirmed_at"], "confirmed_at")
    start_day = IN._day(d["start_day"], "start_day")
    start_at = _time(d["start_open_at"], "start_open_at")
    saved = _time(d["saved_at"], "saved_at")
    if not (parse_time(confirmed) < parse_time(start_at)) or not base_day < start_day:
        raise RecordError("확정 시각 · 적용 시가 · 기준일 순서가 맞지 않음")
    if parse_time(start_at).astimezone(KST).date().isoformat() != start_day:
        raise RecordError("적용 거래일과 적용 시가 시각의 날짜가 다름")
    if base_day > parse_time(confirmed).astimezone(KST).date().isoformat():
        raise RecordError("기준일이 확정 시각보다 뒤")
    if parse_time(saved) < parse_time(confirmed):
        raise RecordError("저장 시각이 확정 시각보다 앞")
    return PlanRec(
        rid,
        budget,
        s,
        base_day,
        base_close,
        d["base_evidence"],
        d["seen_board"],
        seen_base,
        source,
        tuple(d["diff"]),
        choice,
        reason,
        change,
        copied,
        confirmed,
        start_day,
        start_at,
        saved,
        d["schedule"],
    )


def check_plan(data: bytes, rid: str) -> PlanRec:
    return _plan(_from_bytes(data), rid)


def read_plan(path: Path) -> PlanRec:
    return _plan(_read(path), path.stem)


# ---------------------------------------------------------------- 관찰


def observation_bytes(**kw: Any) -> bytes:
    rec = {
        "schema": OBS_SCHEMA,
        "kind": KIND,
        "ticker": TICKER,
        "request_id": kw["rid"],
        "plan": kw["plan"],
        "end_day": kw["end_day"],
        "board_id": kw["board"]["board_id"],
        "board": kw["board"],
        "schedule": kw["schedule"],
        "gap_days": list(kw["gap_days"]),
        "rows": [[d, *ohlc] for d, ohlc in kw["rows"]],
        "result": summary(kw["result"]),
        "fingerprint": kw["result"]["fingerprint"],
        "seen_at": kw["seen_at"],
        "saved_at": kw["saved_at"],
    }
    return _sealed(rec)


def _observation(
    d: dict, stem: Optional[str], plan_of: Callable[[str], PlanRec]
) -> Observation:
    rid = _head(d, OBS_KEYS, OBS_SCHEMA, stem)
    plan = plan_of(_rid(d["plan"], None))
    rows = _rows(d["rows"], allow_empty=True)
    end = None if d["end_day"] is None else IN._day(d["end_day"], "end_day")
    if (rows and (end != rows[-1][0] or rows[0][0] != plan.start_day)) or (
        not rows and end is not None
    ):
        raise RecordError("평가 끝 날 · 시작일이 행과 맞지 않음")
    _hex(d["board_id"], BOARD_ID, "board_id")
    gap = d["gap_days"]
    if not isinstance(gap, list) or gap != sorted(set(gap)):
        raise RecordError("시작 전 거래일 목록이 약속과 다름")
    allowed = SC.gap_window(plan.confirmed_at, plan.base_day, plan.start_day)
    for x in gap:
        if not plan.base_day < IN._day(x, "gap_days") < plan.start_day:
            raise RecordError("시작 전 거래일이 기준일 · 첫 적용 거래일 사이가 아님")
        if x not in allowed:
            raise RecordError("시작 전 거래일이 계획 확정일이 아님")
    if gap and not rows:
        raise RecordError("평가한 날이 없는데 시작 전 거래일 기록이 있음")
    board = _board_ev(d["board"], gap + [x for x, _ in rows])
    if board["board_id"] != d["board_id"]:
        raise RecordError("가격판 근거의 식별값이 기록의 식별값과 다름")
    ex = _ex_dates_all(board["sources"], board["ex_dates"])
    if rows and any(plan.base_day < e < plan.start_day for e in ex):
        raise RecordError(
            "기준일 · 첫 적용 거래일 사이 분배락일이 있는데 평가한 날이 있음"
        )
    sched = _schedule_ev(d["schedule"])
    seen = _time(d["seen_at"], "seen_at")
    saved = _time(d["saved_at"], "saved_at")
    if parse_time(saved) < parse_time(seen):
        raise RecordError("보관 시각이 화면이 평가를 받은 시각보다 앞")
    floor = SC.seen_floor(sched, plan.confirmed_at, end)
    if floor is None:
        raise RecordError("평가 끝 날 정규장 시각을 일정 근거로 정할 수 없음")
    if parse_time(seen) < floor:
        raise RecordError(
            "화면이 평가를 받은 시각이 계획 확정 · 평가 끝 날 마감보다 앞"
        )
    res = C.forward(plan.budget, plan.setting, plan.base_close, rows)
    if res["fingerprint"] != d["fingerprint"] or summary(res) != d["result"]:
        raise RecordError("저장된 행 · 계획으로 다시 계산한 결과가 기록과 다름")
    return Observation(
        rid,
        plan.request_id,
        end,
        d["board_id"],
        rows,
        d["result"],
        d["fingerprint"],
        seen,
        saved,
        d["board"],
        d["schedule"],
        tuple(gap),
    )


def check_observation(
    data: bytes, rid: str, plan_of: Callable[[str], PlanRec]
) -> Observation:
    return _observation(_from_bytes(data), rid, plan_of)


def read_observation(path: Path, plan_of: Callable[[str], PlanRec]) -> Observation:
    return _observation(_read(path), path.stem, plan_of)


# ---------------------------------------------------------------- 목록


def _from_bytes(data: bytes) -> dict:
    import json

    if len(data) > MAX_BYTES:
        raise RecordError("기록이 너무 큼")
    try:
        d = json.loads(
            data.decode("utf-8"),
            object_pairs_hook=IN._pairs_hook,
            parse_constant=IN._Bad,
        )
    except (UnicodeDecodeError, ValueError) as e:
        raise RecordError(f"JSON 으로 읽을 수 없음({type(e).__name__})") from None
    if not isinstance(d, dict):
        raise RecordError("JSON 객체가 아님")
    IN._clean(d)
    return d


ERRORS = (
    RecordError,
    OSError,
    ArithmeticError,
    ValueError,
    TypeError,
    KeyError,
    RecursionError,
)


def load(
    root: Path, folder: Path, reader: Callable[[Path], Any]
) -> tuple[list[Any], list[tuple[str, str]]]:
    good: list[Any] = []
    try:
        paths, bad = files(root, folder)
    except PathError as e:
        return [], [(str(folder.name), str(e))]
    for p in paths:
        try:
            check_file(p)
            good.append(reader(p))
        except ERRORS as e:
            bad.append((p.name, str(e) or type(e).__name__))
    return good, bad


def plan_reader(
    root: Path, known: Optional[list[PlanRec]] = None
) -> Callable[[str], PlanRec]:
    """한 요청 안의 계획 읽기 — 같은 계획 기록은 한 번만 읽고 그 값을 다시 쓴다(검증자 r2 F4 · 같은 요청 같은 근거).

    `known` 을 주면(목록을 이미 읽은 요청) 그 목록에 있는 계획만 쓰고 파일을 다시 읽지 않는다."""
    seen = {} if known is None else {p.request_id: p for p in known}

    def of(rid: str) -> PlanRec:
        if rid not in seen:
            if known is not None:
                raise RecordError("계획 기록을 읽지 못함(목록에 없음)")
            seen[rid] = read_plan(record_path(root, PLAN_DIR, rid))
        return seen[rid]

    return of
