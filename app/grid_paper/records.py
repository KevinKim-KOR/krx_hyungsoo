"""POC7-17 — 로컬 연구 기록: 가격 근거 · 전향 모의 계획(PLAN V2 §0 C6 · C7).

- 폴더 `state/ml/research/poc7_17/` · 파일 이름 = 요청 id(32자리 16진수) · 새 파일만(바꾸지 않음).
- 읽는 곳 한 곳에서 엄격 검사(보통 파일 · 크기 · UTF-8 · 중복 칸 · 칸 이름 · 날짜 · 시각 · 값 · 재계산).
  하나라도 어긋나면 그 파일만 `RecordError` — 부르는 쪽이 그 한 건만 '읽지 못한 기록'으로 보인다.
- 쓰는 쪽은 쓰기 전에 같은 검사(`check_plan` · `check_evidence`)를 통과한 바이트만 쓴다 — 저장 = 다시 읽힘.
- 쓰기는 POC7-16 `write_new`(임시 파일 → 링크 · 같은 이름이 있으면 실패) — 완성된 파일만 이름을 얻는다.
- 전향 계획 = 완성된 계획 파일 하나(Q5 보완 판정 2026-12-07 · 별도 확정 표시 없음). 적용 시작 = 기록에 고정한
  서버 확정 시각보다 엄격히 뒤 첫 정규장 시가 — 파일이 그 시가 뒤에 이름을 얻어도 기록대로(판정이 허용).
"""

from __future__ import annotations

import functools
import json
import math
import os
import re
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Optional, TypeVar

from app.grid_paper.plan import COST, Plan, PlanInputError, make_plan
from app.range_paper import inputs as IN
from app.range_paper.availability import KST, parse_time, session
from app.range_paper.inputs import RecordError

TICKER = IN.TICKER
RESEARCH = Path("state/ml/research/poc7_17")
EVIDENCE_DIR = RESEARCH / "evidence"
PLANS_DIR = RESEARCH / "plans"
EVIDENCE_SCHEMA = "poc7_17_price_evidence_v1"
PLAN_SCHEMA = "poc7_17_plan_v1"
EVIDENCE_MAX = 256 * 1024
PLAN_MAX = IN.MAX_BYTES
MAX_FILES = 2000
EVIDENCE_MAX_ROWS = 200  # 근거 한 번에 확인하는 날짜 수 상한(화면이 이 단위로 나눔)
RID = re.compile(r"[0-9a-f]{32}")
BASE_KINDS = ("확정 종가", "직접 입력")
EV_KEYS = (
    "schema ticker source fetched_at rows ex_check evidence recorded_at"
    " recorded_by request_id"
).split()
PLAN_KEYS = (
    "schema ticker request_id base_date base_price base_source step_pct levels budget"
    " cost lines confirmed_at start_day start_open_at batch"
).split()
LINE_KEYS = ("k", "buy", "sell", "qty", "need")


@dataclass(frozen=True)
class ExCheck:
    start: str
    through: str
    ex_dates: tuple[str, ...]


@dataclass(frozen=True)
class Evidence:
    request_id: str
    source: str
    fetched_at: str
    rows: dict[str, tuple[float, float, float, float]]
    ex_check: Optional[ExCheck]
    evidence: tuple[str, ...]
    recorded_at: str


@dataclass(frozen=True)
class PlanRecord:
    request_id: str
    plan: Plan
    base_date: str
    base_kind: str
    base_day: Optional[str]
    base_fetched_at: Optional[str]
    confirmed_at: str
    start_day: str
    start_open_at: str
    batch: str


def _kst_day(t: str) -> str:
    return parse_time(t).astimezone(KST).date().isoformat()


def _num(v: object, key: str) -> float:
    if (
        isinstance(v, bool)
        or not isinstance(v, (int, float))
        or not math.isfinite(v)
        or v <= 0
    ):
        raise RecordError(f"{key} 가 양수가 아님")
    return float(v)


def _int(v: object, key: str) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or v <= 0:
        raise RecordError(f"{key} 가 양의 정수가 아님")
    return v


_F = TypeVar("_F", bound=Callable[..., Any])
# 기록 내용을 해석하다 나는 예외 — 읽는 곳 한 곳에서 '읽지 못한 기록'(그 한 건만)으로 바꾼다
DECODE_ERRORS = (ArithmeticError, ValueError, TypeError, KeyError, RecursionError)


def _one_record(fn: _F) -> _F:
    """기록 한 건 해석(`_evidence` · `_plan`) — 어떤 해석 예외도 `RecordError` 로."""

    @functools.wraps(fn)
    def run(*a: Any, **k: Any) -> Any:
        try:
            return fn(*a, **k)
        except RecordError:
            raise
        except DECODE_ERRORS as e:
            raise RecordError(f"값을 해석할 수 없음({type(e).__name__})") from None

    return run  # type: ignore[return-value]


def _read(path: Path, max_bytes: int) -> tuple[dict, str]:
    """`IN.read_json` + 깊은 중첩 등 해석 예외를 그 한 건의 `RecordError` 로."""
    try:
        return IN.read_json(path, max_bytes=max_bytes)
    except RecordError:
        raise
    except DECODE_ERRORS as e:
        raise RecordError(f"JSON 으로 읽을 수 없음({type(e).__name__})") from None


def _rid(v: object, stem: str) -> str:
    if not isinstance(v, str) or not RID.fullmatch(v) or stem != v:
        raise RecordError("저장 번호가 파일 이름과 다름")
    return v


def _from_bytes(raw: bytes, max_bytes: int) -> dict:
    """쓰기 전 바이트를 읽는 곳(`IN.read_json`)과 같은 규칙으로 — 크기 · UTF-8 · JSON 객체 · 중복 칸 · 허용 수."""
    if len(raw) > max_bytes:
        raise RecordError("파일이 너무 큼")
    try:
        data = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=IN._pairs_hook,
            parse_constant=IN._Bad,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as e:
        raise RecordError(f"JSON 으로 읽을 수 없음({type(e).__name__})") from None
    if not isinstance(data, dict):
        raise RecordError("JSON 객체가 아님")
    IN._clean(data)
    return data


def check_bar(o: float, h: float, lo: float, c: float) -> bool:
    """일봉 값이 서로 맞는가 — 저가 ≤ 시가 · 종가 ≤ 고가."""
    return lo <= min(o, c) and h >= max(o, c) and lo <= h


# ---------- 가격 근거 ----------


def _ex_check(v: object, recorded_day: str) -> Optional[ExCheck]:
    if v is None:
        return None
    IN._keys(v, ("from", "through", "ex_dates"), "분배락 확인")
    start = IN._day(v["from"], "ex_check.from")
    through = IN._day(v["through"], "ex_check.through")
    if start > through or through > recorded_day:
        raise RecordError("분배락 확인 기간이 바뀌었거나 기록 날짜보다 뒤")
    exs = v["ex_dates"]
    if not isinstance(exs, list):
        raise RecordError("ex_dates 가 목록이 아님")
    exs = [IN._day(e, "ex_dates") for e in exs]
    if exs != sorted(set(exs)) or any(not start <= e <= through for e in exs):
        raise RecordError("분배락 날짜가 확인 기간 밖이거나 중복")
    return ExCheck(start, through, tuple(exs))


def read_evidence(path: Path) -> Evidence:
    d, _ = _read(path, EVIDENCE_MAX)
    return _evidence(d, path.stem)


def check_evidence(data: bytes, rid: str) -> Evidence:
    """쓰기 전 검사 — `read_evidence` 와 같은 규칙. 어긋나면 `RecordError`."""
    return _evidence(_from_bytes(data, EVIDENCE_MAX), rid)


@_one_record
def _evidence(d: dict, stem: str) -> Evidence:
    IN._keys(d, EV_KEYS, "가격 근거 기록")
    if d["schema"] != EVIDENCE_SCHEMA or d["ticker"] != TICKER:
        raise RecordError("가격 근거 기록의 종류 · 종목이 다름")
    rid = _rid(d["request_id"], stem)
    source = IN._text(d, "source")
    fetched = IN._time(d["fetched_at"], "fetched_at")
    recorded = IN._time(d["recorded_at"], "recorded_at")
    if parse_time(recorded) < parse_time(fetched):
        raise RecordError("근거 기록 시각이 받은 시각보다 앞")
    IN._text(d, "recorded_by")
    rows = d["rows"]
    if not isinstance(rows, list) or not rows:
        raise RecordError("근거 행이 없음")
    out: dict[str, tuple[float, float, float, float]] = {}
    last = ""
    for r in rows:
        if not isinstance(r, list) or len(r) != 5:
            raise RecordError("근거 행 모양이 약속과 다름")
        day = IN._day(r[0], "rows.day")
        if day <= last or day > _kst_day(fetched):
            raise RecordError("근거 행 날짜가 순서대로가 아니거나 받은 날짜보다 뒤")
        o, h, lo, c = (_num(x, "rows.price") for x in r[1:])
        if not check_bar(o, h, lo, c):
            raise RecordError(f"{day} 시가 · 고가 · 저가 · 종가가 서로 맞지 않음")
        out[day], last = (o, h, lo, c), day
    ex = _ex_check(d["ex_check"], _kst_day(recorded))
    ev = d["evidence"]
    if not isinstance(ev, list) or not ev:
        raise RecordError("근거 문장이 없음")
    if any(not isinstance(t, str) or not t.strip() for t in ev):
        raise RecordError("근거 문장이 비었음")
    return Evidence(rid, source, fetched, out, ex, tuple(ev), recorded)


def _files(root: Path, folder: Path) -> tuple[list[Path], list[tuple[str, str]]]:
    """(읽을 파일, 읽지 않은 것 알림). 상한을 넘은 파일은 조용히 빼지 않고 한 줄로 알린다."""
    base = root / folder
    if not base.is_dir():
        return [], []
    names = sorted(p for p in base.iterdir() if p.suffix == ".json")
    rest = len(names) - MAX_FILES
    if rest <= 0:
        return names, []
    why = f"기록 {len(names)}개 중 {MAX_FILES}개만 읽음 — {rest}개는 목록에 없음"
    return names[:MAX_FILES], [(f"{rest}개", why)]


def load_evidence(
    root: Path, obs: datetime
) -> tuple[list[Evidence], list[tuple[str, str]]]:
    """(읽은 근거 기록, 읽지 못한 기록 (파일 이름, 사유)). 관찰 시각 뒤에 기록한 것은 쓰지 않는다."""
    good: list[Evidence] = []
    files, bad = _files(root, EVIDENCE_DIR)
    for p in files:
        try:
            e = read_evidence(p)
        except (RecordError, OSError) as err:
            bad.append((p.name, str(err) or type(err).__name__))
            continue
        if parse_time(e.recorded_at) <= obs:
            good.append(e)
    return good, bad


def evidence_bytes(
    *,
    rid: str,
    source: str,
    fetched_at: str,
    rows: list[list[Any]],
    ex_check: Optional[ExCheck],
    evidence: list[str],
    recorded_at: str,
    recorded_by: str,
) -> bytes:
    rec = {
        "schema": EVIDENCE_SCHEMA,
        "ticker": TICKER,
        "source": source,
        "fetched_at": fetched_at,
        "rows": rows,
        "ex_check": (
            None
            if ex_check is None
            else {
                "from": ex_check.start,
                "through": ex_check.through,
                "ex_dates": list(ex_check.ex_dates),
            }
        ),
        "evidence": evidence,
        "recorded_at": recorded_at,
        "recorded_by": recorded_by,
        "request_id": rid,
    }
    return (json.dumps(rec, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


# ---------- 전향 모의 계획 ----------


def _lines(v: object, plan: Plan) -> None:
    if not isinstance(v, list) or len(v) != len(plan.lines):
        raise RecordError("단계표 줄 수가 다시 계산한 값과 다름")
    for got, ln in zip(v, plan.lines):
        IN._keys(got, LINE_KEYS, "단계표 줄")
        need = got["need"]
        if (
            [got["k"], got["buy"], got["sell"], got["qty"]]
            != [ln.k, ln.buy, ln.sell, ln.qty]
            or not isinstance(need, str)
            or Decimal(need) != ln.need
        ):
            raise RecordError(f"{ln.k}차 단계표가 다시 계산한 값과 다름")


def read_plan(path: Path) -> PlanRecord:
    d, _ = _read(path, PLAN_MAX)
    return _plan(d, path.stem)


def check_plan(data: bytes, rid: str) -> PlanRecord:
    """쓰기 전 검사 — `read_plan` 과 같은 규칙. 어긋나면 `RecordError`."""
    return _plan(_from_bytes(data, PLAN_MAX), rid)


@_one_record
def _plan(d: dict, stem: str) -> PlanRecord:
    IN._keys(d, PLAN_KEYS, "모의 계획 기록")
    if d["schema"] != PLAN_SCHEMA or d["ticker"] != TICKER:
        raise RecordError("모의 계획 기록의 종류 · 종목이 다름")
    rid = _rid(d["request_id"], stem)
    if d["cost"] != str(COST):
        raise RecordError("적용 비용이 약속과 다름")
    if not isinstance(d["step_pct"], str):
        raise RecordError("간격이 글자가 아님")
    try:
        plan = make_plan(
            _int(d["base_price"], "base_price"),
            d["step_pct"],
            _int(d["levels"], "levels"),
            _int(d["budget"], "budget"),
        )
    except PlanInputError as e:
        raise RecordError(f"계획 값이 약속 밖({e})") from None
    if d["step_pct"] != str(plan.step_pct):
        raise RecordError("간격 표기가 약속과 다름")
    _lines(d["lines"], plan)
    base_date = IN._day(d["base_date"], "base_date")
    src = d["base_source"]
    IN._keys(src, ("kind", "day", "fetched_at"), "기준가 출처")
    if src["kind"] not in BASE_KINDS:
        raise RecordError("기준가 출처 종류가 약속 밖")
    if src["kind"] == "확정 종가":
        if IN._day(src["day"], "base_source.day") != base_date:
            raise RecordError("기준가 출처 날짜가 기준일과 다름")
        IN._time(src["fetched_at"], "base_source.fetched_at")
    elif src["day"] is not None or src["fetched_at"] is not None:
        raise RecordError("직접 입력 기준가에 출처 날짜 · 시각이 있음")
    confirmed = IN._time(d["confirmed_at"], "confirmed_at")
    batch = IN._time(d["batch"], "batch")
    start_day = IN._day(d["start_day"], "start_day")
    start_at = IN._time(d["start_open_at"], "start_open_at")
    s = session(start_day)
    if s is None or parse_time(start_at) != s[0]:
        raise RecordError("적용 시작 시각이 그날 정규장 시가 시각과 다름")
    if not parse_time(confirmed) < s[0] or base_date >= start_day:
        raise RecordError("적용 시작이 확정 시각 · 기준일보다 앞")
    if parse_time(batch) > parse_time(confirmed):
        raise RecordError("화면이 본 시세 시각이 확정 시각보다 뒤")
    # 계획 근거 = 확정 시각까지의 자료만(Q5 보완 판정): 기준일 장 마감 ≤ 기준가 받은 시각 ≤ 화면이 본 시세 시각
    b = session(base_date)
    if b is None or b[1] > parse_time(batch):
        raise RecordError("기준일 장 마감이 화면이 본 시세 시각보다 뒤")
    if src["kind"] == "확정 종가" and not (
        b[1] <= parse_time(src["fetched_at"]) <= parse_time(batch)
    ):
        raise RecordError(
            "기준가를 받은 시각이 기준일 장 마감 ~ 화면이 본 시세 시각 밖"
        )
    return PlanRecord(
        rid,
        plan,
        base_date,
        src["kind"],
        src["day"],
        src["fetched_at"],
        confirmed,
        start_day,
        start_at,
        batch,
    )


def load_plans(root: Path) -> tuple[list[PlanRecord], list[tuple[str, str]]]:
    """(완성된 계획 · 확정 시각 순서, 읽지 못한 기록 (파일 이름, 사유))."""
    good: list[PlanRecord] = []
    files, bad = _files(root, PLANS_DIR)
    for p in files:
        try:
            good.append(read_plan(p))
        except (RecordError, OSError) as err:
            bad.append((p.name, str(err) or type(err).__name__))
    good.sort(key=lambda r: (parse_time(r.confirmed_at), r.request_id))
    return good, bad


def plan_bytes(
    *,
    rid: str,
    plan: Plan,
    base_date: str,
    base_kind: str,
    base_day: Optional[str],
    base_fetched_at: Optional[str],
    confirmed_at: str,
    start_day: str,
    start_open_at: str,
    batch: str,
) -> bytes:
    rec = {
        "schema": PLAN_SCHEMA,
        "ticker": TICKER,
        "request_id": rid,
        "base_date": base_date,
        "base_price": plan.base_price,
        "base_source": {
            "kind": base_kind,
            "day": base_day,
            "fetched_at": base_fetched_at,
        },
        "step_pct": str(plan.step_pct),
        "levels": plan.levels,
        "budget": plan.budget,
        "cost": str(COST),
        "lines": [
            {
                "k": ln.k,
                "buy": ln.buy,
                "sell": ln.sell,
                "qty": ln.qty,
                "need": str(ln.need),
            }
            for ln in plan.lines
        ],
        "confirmed_at": confirmed_at,
        "start_day": start_day,
        "start_open_at": start_open_at,
        "batch": batch,
    }
    return (json.dumps(rec, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def write_once(path: Path, data: bytes) -> bool:
    """새 파일이면 True · 이미 있으면 False(덮어쓰지 않음)."""
    try:
        IN.write_new(path, data)
    except FileExistsError:
        return False
    return True


def exists(root: Path, folder: Path, rid: str) -> bool:
    return os.path.lexists(root / folder / f"{rid}.json")
