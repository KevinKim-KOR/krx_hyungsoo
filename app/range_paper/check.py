"""POC7-16 — 한 주 점검(적용 여부 · 박스 선택 · 새 주 박스 고정 · 상태 · 평가).

PLAN V1 §2 · §2-1 · §2-2 · §3. 시세 DB 는 읽기만 하고, 새 파일은 로컬 연구 폴더에만 쓴다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import Path
from typing import Mapping, Optional

from app.market_briefing.calendar import TradingCalendar
from app.range_paper import availability as AV
from app.range_paper import inputs as IN
from app.range_paper import rules as RU

EXCLUDED = "사전 제외"
FORWARD = "전향 평가 대상"
PENDING = "적용 여부 미정"
RULE_CHECK = "규칙 검산"

Hours = Optional[Mapping[str, Optional[tuple[time, time]]]]


@dataclass(frozen=True)
class Week:
    base: str
    box_days: tuple[str, ...]
    days: tuple[str, ...]
    end: str


@dataclass
class Report:
    base: str
    obs: datetime
    now: datetime
    week: Optional[Week] = None
    hold: Optional[str] = None  # 그 주 전체 보류(거래일 · 기록 이상 · 폭 0)
    t0: Optional[datetime] = None  # 첫 시가(0일 정규장 시작)
    applicability: Optional[str] = None
    applicability_why: str = ""
    judgment: Optional[IN.Judgment] = None  # 관찰 기준 시각까지 원본 시각인 판단만
    judgment_used: bool = False
    judgment_later: Optional[str] = None  # 그 뒤 판단의 원본 시각(내용은 읽지 않음)
    box_later: tuple[
        tuple[str, str], ...
    ] = ()  # 그 뒤 고정한 박스 기록(경로 · 확정 시각)
    record: Optional[IN.BoxRecord] = None
    record_note: str = ""
    record_written: bool = False
    box: Optional[RU.Box] = None
    box_problem: Optional[str] = None  # 있으면 모의 상태 · 손익 보류
    # (날짜 · 고정 기록 종가 · 관찰 기준 시각까지 받은 DB 종가 · 못 쓰면 사유)
    box_diffs: tuple[tuple[str, float, Optional[float], str], ...] = ()
    box_unseen: tuple[str, ...] = ()  # 관찰 기준 시각 뒤에 다시 받아 대조 못 한 날
    box_fetched: tuple[str, ...] = ()  # 박스 종가의 받은 시각
    base_batch: Optional[AV.Batch] = None  # 기준일 행의 가격 근거
    batches: dict = field(default_factory=dict)
    basis_note: str = ""
    walk: Optional[RU.Walk] = None
    evaluation: Optional[RU.Evaluation] = None

    def used_values(self) -> list[AV.Value]:
        """모의 상태 · 평가에 쓴 값(날짜 · 시가/종가 순)."""
        out: dict[tuple[str, str], AV.Value] = {}
        w, ev = self.walk, self.evaluation
        for v in [
            *(w.closes.values() if w else ()),
            w.entry if w else None,
            w.exit if w else None,
            ev.start if ev else None,
            *(ev.closes.values() if ev else ()),
            ev.end if ev else None,
        ]:
            if v is not None and v.ok:
                out[(v.day, v.field)] = v
        return [out[k] for k in sorted(out, key=lambda k: (k[0], k[1] != "open"))]

    def fill_values(self) -> list[AV.Value]:
        """체결일 시가(거래량을 확인한 값)."""
        w, ev = self.walk, self.evaluation
        vals = [
            w.entry if w else None,
            w.exit if w else None,
            ev.start if ev else None,
            ev.end if ev else None,
        ]
        return [v for v in vals if v is not None and v.ok]


def plan_week(
    cal: Optional[TradingCalendar], base: str
) -> tuple[Optional[Week], Optional[str]]:
    """박스 20일 · 평가 5일 · 공통 종료를 거래일 파일로 정한다(PLAN 판정 Q2)."""
    if not isinstance(base, str) or not IN.DAY.fullmatch(base):
        raise IN.InputError("기준일은 YYYY-MM-DD")
    try:
        date.fromisoformat(base)
    except ValueError:
        raise IN.InputError(f"없는 날짜: {base}") from None
    if cal is None:
        return None, "거래일 파일을 읽을 수 없음"
    if not cal.covers(int(base[:4])):
        return None, f"거래일 파일이 {base[:4]}년을 덮지 않음"
    if base not in cal.days:
        raise IN.InputError(f"{base} 는 거래일이 아님")
    days = sorted(cal.days)
    i = days.index(base)
    if i < 19 or i + 6 >= len(days):
        return None, "거래일 파일이 박스 20일 · 평가 5일 · 공통 종료를 다 덮지 않음"
    first, nxt, last = i - 19, i + 1, i + 6
    box_days, week, end = days[first:nxt], days[nxt:last], days[last]
    for y in range(int(box_days[0][:4]), int(end[:4]) + 1):
        if not cal.covers(y):
            return None, f"거래일 파일이 {y}년을 덮지 않음"
    iso = date.fromisoformat
    if iso(week[0]).isocalendar()[:2] == iso(base).isocalendar()[:2]:
        raise IN.InputError(
            f"{base} 는 그 주 마지막 거래일이 아님(다음 거래일 {week[0]})"
        )
    return Week(base, tuple(box_days), tuple(week), end), None


def _db_box(rows, week: Week, obs, last_day, batches, hours):
    """지금 DB 에서 관찰 기준 시각까지 받은 종가 20개 → (20쌍 · 문제 · 근거 · 받은 시각)."""
    vals = [
        AV.value_at(rows, d, "close", obs, last_day=last_day, hours=hours)
        for d in week.box_days
    ]
    bad = next((v for v in vals if not v.ok), None)
    if bad is not None:
        return None, f"박스 종가를 만들 수 없음 — {AV.explain(bad)}", None, ()
    pairs = [(v.day, v.value) for v in vals]
    fetched = tuple(sorted({v.row.fetched_at for v in vals}))
    if len(fetched) != 1:
        return pairs, "박스 종가 20개가 한 수집판(같은 받은 시각)이 아님", None, fetched
    gap = AV.basis_gap(week.base, fetched[0], week.base, batches)
    if gap is not None:
        return pairs, f"기준일 원종가 미확인({gap[1]})", None, fetched
    return pairs, None, batches[fetched[0]], fetched


def _fix_box(root: Path, rep: Report, rows, hours) -> None:
    """`--at` 없이 첫 시가 전에 실행했고 기록이 없으면 박스를 한 번 고정한다(PLAN §2-1)."""
    week, now = rep.week, rep.now
    last_day = AV.last_seen(rows, now, hours)
    pairs, problem, batch, _ = _db_box(rows, week, now, last_day, rep.batches, hours)
    if problem is not None:
        rep.record_note = f"박스를 고정하지 않음 — {problem}"
        return
    if RU.make_box(pairs).width <= 0:
        rep.record_note = "박스 폭 0 → 고정하지 않음"
        return
    data = IN.box_record_bytes(
        base=week.base,
        pairs=pairs,
        ratio=1.0,
        batch=batch,
        source_column=rows[week.base].source,
        week_days=week.days,
        end=week.end,
        confirmed_at=rep.now.astimezone(AV.KST).isoformat(timespec="seconds"),
    )
    IN.write_new(root / IN.RESEARCH / "boxes" / f"{week.base}.json", data)
    rep.record_written = True


def _record_time_problem(record: IN.BoxRecord, base: str, hours) -> Optional[str]:
    """박스 자료는 기준일 정규장 마감 뒤에 받은 값이어야 한다(판정 Q5).

    받은 시각 ≤ 확정 시각은 기록 읽기에서, 확정 시각 ≤ 관찰 기준 시각은 `run` 에서 본다.
    """
    s = AV.session(base, hours)
    if s is None:
        return "기준일 정규장 시각 미확인"
    if AV.parse_time(record.source_fetched_at) < s[1]:
        return "기준일 장 마감 전에 받은 자료로 만든 박스"
    return None


def _use_record(rep: Report, record: IN.BoxRecord, rows, last_day, hours) -> None:
    """고정 박스를 쓰고, 관찰 기준 시각까지 받은 DB 종가와만 대조한다(판정 Q4 · Q5).

    관찰 기준 시각 뒤에 다시 받은 행은 그 시각에 없던 값이라 대조하지 않는다. 기준일 원종가
    근거는 지금 DB 행이 아니라 박스를 만든 수집판(기록의 받은 시각)으로 찾는다.
    """
    rep.record, rep.box = record, record.box
    rep.box_fetched = (record.source_fetched_at,)
    diffs, unseen = [], []
    for day, close in record.raw_pairs:
        v = AV.value_at(rows, day, "close", rep.obs, last_day=last_day, hours=hours)
        if v.kind == AV.UNRESTORABLE:
            unseen.append(day)
        elif not v.ok:
            diffs.append((day, close, None, AV.reason(v.kind)))
        elif not IN.same_price(close, v.value):
            diffs.append((day, close, v.value, ""))
    rep.box_diffs, rep.box_unseen = tuple(diffs), tuple(unseen)
    if diffs:
        rep.box_problem = "고정 박스와 관찰 기준 시각까지 받은 DB 종가가 다름"
        return
    fetched = record.source_fetched_at
    gap = AV.basis_gap(rep.base, fetched, rep.base, rep.batches)
    if gap is not None:
        rep.box_problem = f"기준일 원종가 미확인({gap[1]})"
        return
    rep.base_batch = rep.batches[fetched]
    if record.base_raw_close is not None and not IN.same_price(
        record.base_raw_close, record.raw_pairs[-1][1]
    ):
        # 그 수집판에서 기준일 종가가 원가격이면 배율은 1 이어야 한다.
        rep.box_problem = "기록의 기준일 원종가가 박스 수집판의 원종가와 다름"


def _applicability(rep: Report) -> None:
    j, t0, obs = rep.judgment, rep.t0, rep.obs
    jt = AV.parse_time(j.judged_at) if j is not None else None
    rep.judgment_used = jt is not None  # 기록 읽기가 관찰 기준 시각까지의 판단만 준다
    fixed = rep.record is not None and AV.parse_time(rep.record.confirmed_at) < t0
    if rep.judgment_used and jt < t0 and j.answer == "아니오":
        rep.applicability, rep.applicability_why = EXCLUDED, "첫 시가 전 '아니오' 판단"
    elif rep.judgment_used and jt < t0 and j.answer == "예" and fixed:
        rep.applicability = FORWARD
        rep.applicability_why = "첫 시가 전 '예' 판단 · 첫 시가 전 박스 고정"
    elif obs < t0:
        wait = []
        if not (rep.judgment_used and jt < t0):
            wait.append("횡보 판단")
        if not fixed:
            wait.append("박스 고정")
        rep.applicability = PENDING
        rep.applicability_why = f"첫 시가 전 · {' · '.join(wait)} 기다림"
    else:
        rep.applicability = RULE_CHECK
        if not rep.judgment_used:
            why = "사전 횡보 판단 없음"
        elif jt >= t0:
            why = "판단이 첫 시가 뒤"
        else:
            why = "'예' 판단이지만 첫 시가 전에 고정한 박스 없음"
        rep.applicability_why = f"{why} · 성과 근거 아님"


def run(
    root: Path,
    base: str,
    *,
    now: datetime,
    at: Optional[datetime] = None,
    hours: Hours = None,
) -> Report:
    """한 주 점검. `at` = 관찰 기준 시각(없으면 실행 시각 `now`)."""
    if now.tzinfo is None or (at is not None and at.tzinfo is None):
        raise IN.InputError("시각에는 시간대가 있어야 함")
    if at is not None and at > now:
        raise IN.InputError("관찰 기준 시각이 실행 시각보다 뒤")
    obs = at or now
    week, hold = plan_week(IN.calendar(root), base)
    rep = Report(base=base, obs=obs, now=now, week=week, hold=hold)
    if week is None:
        return rep
    s0 = AV.session(week.days[0], hours)
    if s0 is None:
        rep.hold = "0일 정규장 시각을 확인하지 못함"
        return rep
    rep.t0 = s0[0]
    # 모든 입력은 관찰 기준 시각에 있던 것만 내용을 읽는다(시세 행 = 받은 시각 · 판단 =
    # 원본 시각 · 박스 기록 = 확정 시각 · 가격 근거 = 그 수집판의 받은 시각).
    rows = IN.read_rows(root, week.box_days[0])
    last_day = AV.last_seen(rows, obs, hours)
    try:
        rep.batches = IN.read_basis(root, obs)
    except (IN.RecordError, OSError) as e:
        rep.basis_note = f"가격 근거 기록을 읽을 수 없음({e})"
    try:
        rep.judgment, rep.judgment_later = IN.read_judgment(root, base, obs)
    except (IN.RecordError, OSError) as e:
        rep.hold = f"판단 기록을 믿을 수 없음({e})"
        return rep
    try:
        pick = IN.read_box(root, base, week.box_days, week.days, week.end, obs)
        if not pick.any_file and at is None and now < rep.t0:
            _fix_box(root, rep, rows, hours)
            if rep.record_written:
                pick = IN.read_box(root, base, week.box_days, week.days, week.end, obs)
    except (IN.RecordError, OSError) as e:
        rep.hold = f"박스 기록을 믿을 수 없음({e})"
        return rep
    record, rep.box_later = pick.record, pick.later
    if pick.later:
        rep.record_note = "관찰 기준 시각 뒤에 고정한 박스 기록은 읽지 않음"
    bad = _record_time_problem(record, base, hours) if record is not None else None
    if bad is not None:
        rep.hold = f"박스 기록을 믿을 수 없음({bad})"
        return rep
    if record is not None:
        _use_record(rep, record, rows, last_day, hours)
    else:
        pairs, problem, batch, fetched = _db_box(
            rows, week, obs, last_day, rep.batches, hours
        )
        rep.box = RU.make_box(pairs) if pairs else None
        rep.box_problem, rep.base_batch, rep.box_fetched = problem, batch, fetched
    _applicability(rep)
    if rep.applicability == EXCLUDED or rep.box is None or rep.box_problem:
        return rep
    if rep.box.width <= 0:
        rep.hold = "박스 폭 0 → 이 주 제외"
        return rep

    def get(i: int, fld: str, fill: bool) -> AV.Value:
        day = week.days[i] if i < 5 else week.end
        v = AV.value_at(rows, day, fld, obs, last_day=last_day, hours=hours)
        v = AV.with_basis(v, base, rep.batches)
        return AV.with_volume(v) if fill else v

    rep.walk = RU.walk(rep.box, get)
    rep.evaluation = RU.evaluate(rep.walk, get)
    return rep


def save_summary(root: Path, rep: Report, text: str) -> Path:
    """요약 한 장을 새 파일로(`summaries/<기준일>_<실행 시각>.md`)."""
    stamp = rep.now.astimezone(AV.KST).strftime("%Y%m%dT%H%M%S")
    path = root / IN.RESEARCH / "summaries" / f"{rep.base}_{stamp}.md"
    IN.write_new(path, text.encode("utf-8"))
    return path
