"""POC7-16 — 입력 읽기와 새 파일 쓰기(PLAN V1 §2-1 · §6).

- 시세 DB 는 읽기 전용(`mode=ro`)으로만 연다.
- 판단 · 가격 근거 기록은 개발자가 옮긴 로컬 파일이다. 도구는 읽기만 한다.
- 박스 기록은 POC7-12 기록(`poc7_12_box_v1`)과 이 도구의 고정 기록(`poc7_16_box_v1`)을 읽는다.
- 기록은 읽는 곳 한 곳에서 엄격하게 검사한다(보통 파일 · 크기 · UTF-8 · 중복 키 · 칸 이름 ·
  날짜 · 시각 · 허용 값 · 지문 · 박스 값 재계산). 하나라도 어긋나면 `RecordError`.
- 쓰기는 새 파일만 한다(임시 파일 → 링크 · 이미 있으면 실패 · 덮어쓰지 않음).
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import secrets
import sqlite3
import stat
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional, Sequence

from app.market_briefing.calendar import TradingCalendar, load_calendar
from app.range_paper.availability import KST, Batch, Row, parse_time
from app.range_paper.rules import Box, make_box

TICKER = "069500"
DB = Path("state/market/market_data.sqlite")
CALENDAR_DIR = Path("state/market_meta")
RESEARCH = Path("state/ml/research/poc7_16")
LEGACY_BOXES = Path("state/ml/research/poc7_12/boxes")
MAX_BYTES = 64 * 1024
BASIS_MAX_BYTES = 1024 * 1024  # 수집판마다 쌓이는 파일
PAIRS_RECIPE = "sha256(json.dumps(pairs, separators=(',', ':')))"
BOX_SCHEMA = "poc7_16_box_v1"
LEGACY_SCHEMA = "poc7_12_box_v1"
JUDGMENT_SCHEMA = "poc7_16_judgment_v1"
BASIS_SCHEMA = "poc7_16_price_basis_v1"
ANSWERS = ("예", "아니오")
RULE = {
    "lookback_closes": 20,
    "entry_band": "low <= close <= low + width/4 and close > prev_close",
    "cancel": "close < low before entry signal",
    "exit": "close >= mid or close < low, next open",
    "cost_one_way": 0.002,
    "cost_sensitivity": 0.004,
}
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


class RecordError(ValueError):
    """로컬 기록을 믿을 수 없음 — 그 주를 보류한다."""


class InputError(ValueError):
    """명령 입력이 틀림 — 요약을 만들지 않는다."""


@dataclass(frozen=True)
class Judgment:
    answer: str
    judge: str
    text: str
    judged_at: str
    source: str
    transcribed_at: str
    transcribed_by: str
    path: str


@dataclass(frozen=True)
class BoxRecord:
    schema: str
    path: str
    file_sha256: str
    raw_pairs: tuple[tuple[str, float], ...]  # 기록 그대로(그때 DB 종가)
    pairs: tuple[tuple[str, float], ...]  # 박스 계산에 쓴 종가(배율 반영)
    pairs_sha256: str
    confirmed_at: str
    source_fetched_at: str
    ratio: Optional[float]  # POC7-12 기록에는 칸이 없다
    base_raw_close: Optional[float]
    basis: Optional[dict]
    box: Box


@dataclass(frozen=True)
class BoxPick:
    """관찰 기준 시각에 있던 박스 기록과 그 뒤에 고정한 기록(경로 · 확정 시각)."""

    record: Optional[BoxRecord]
    later: tuple[tuple[str, str], ...]
    any_file: bool  # 두 위치 가운데 한 곳이라도 파일이 있음(새 주 박스 고정 조건)


# ---------- 시세 · 거래일 ----------


def read_rows(root: Path, start: str) -> dict[str, Row]:
    """069500 의 `start` 이후 행(읽기 전용)."""
    db = root / DB
    if not db.is_file():
        raise InputError(f"시세 DB 가 없음: {DB}")
    uri = db.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as con:
        cur = con.execute(
            "SELECT date, open, close, volume, fetched_at, source FROM etf_daily_price"
            " WHERE ticker = ? AND date >= ? ORDER BY date",
            (TICKER, start),
        )
        return {r[0]: Row(*r) for r in cur.fetchall()}


def calendar(root: Path) -> Optional[TradingCalendar]:
    return load_calendar(root / CALENDAR_DIR)


# ---------- 엄격 읽기 ----------


class _Obj(dict):
    """JSON 객체 — 중복 칸 · 허용하지 않는 수는 적어만 두고 관찰 대상 기록에서 거부."""

    issues: list[str]
    dups: set[str]


class _Bad:
    def __init__(self, name: str) -> None:
        self.name = name


def _bad_in(v: Any) -> list[str]:
    if isinstance(v, _Bad):
        return [v.name]
    return [n for x in v for n in _bad_in(x)] if isinstance(v, list) else []


def _pairs_hook(items: list[tuple[str, Any]]) -> _Obj:
    out = _Obj()
    out.issues, out.dups = [], set()
    for k, v in items:
        if k in out:
            out.dups.add(k)
            out.issues.append(f"중복 칸 {k}")
        out.issues += [f"허용하지 않는 수 {n}" for n in _bad_in(v)]
        out[k] = v
    return out


def _clean(v: Any) -> None:
    """관찰 대상으로 정한 기록 — 안쪽 모든 객체의 중복 칸 · 허용하지 않는 수를 거부."""
    if isinstance(v, _Obj) and v.issues:
        raise RecordError(v.issues[0])
    inner = v.values() if isinstance(v, dict) else v if isinstance(v, list) else ()
    for x in inner:
        _clean(x)


def read_json(
    path: Path, *, strict: bool = True, max_bytes: int = MAX_BYTES
) -> tuple[dict, str]:
    """보통 파일 · 크기 상한 · UTF-8 · JSON 객체 → (내용, sha256). 느슨히 읽으면 `_clean` 은 나중."""
    st = path.lstat()
    if not stat.S_ISREG(st.st_mode):
        raise RecordError("보통 파일이 아님")
    if st.st_size > max_bytes:
        raise RecordError("파일이 너무 큼")
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8")
        data = json.loads(text, object_pairs_hook=_pairs_hook, parse_constant=_Bad)
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise RecordError(f"JSON 으로 읽을 수 없음({type(e).__name__})") from None
    if not isinstance(data, dict):
        raise RecordError("JSON 객체가 아님")
    if strict:
        _clean(data)
    return data, hashlib.sha256(raw).hexdigest()


def _keys(d: dict, keys: Sequence[str], where: str) -> None:
    if not isinstance(d, dict) or set(d) != set(keys):
        raise RecordError(f"{where} 칸이 약속과 다름")


def _text(d: dict, key: str) -> str:
    v = d.get(key)
    if not isinstance(v, str) or not v.strip():
        raise RecordError(f"{key} 가 비었거나 글자가 아님")
    return v


def _day(v: object, key: str) -> str:
    if not isinstance(v, str) or not DAY.fullmatch(v):
        raise RecordError(f"{key} 날짜 형식이 아님")
    try:
        date.fromisoformat(v)
    except ValueError:
        raise RecordError(f"{key} 없는 날짜") from None
    return v


def _time(v: object, key: str) -> str:
    if parse_time(v) is None:
        raise RecordError(f"{key} 가 시간대 있는 시각이 아님")
    return v  # type: ignore[return-value]


def _confirmed(v: object, key: str, fetched: str) -> str:
    """확정 시각 — 박스 자료를 받은 시각보다 앞일 수 없다(판정 Q5)."""
    confirmed = _time(v, key)
    if parse_time(fetched) > parse_time(confirmed):
        raise RecordError("박스 자료 받은 시각이 확정 시각보다 뒤")
    return confirmed


def _after(d: dict, key: str, obs: datetime) -> Optional[str]:
    """시각 칸만 먼저 읽는다. 관찰 기준 시각 뒤면 그 시각(내용은 읽지 않음).
    시각 칸을 못 읽으면 관찰 대상인지 정할 수 없어 기록 이상이다(판정 Q5 경계)."""
    if key in getattr(d, "dups", ()):
        raise RecordError(f"중복 칸 {key}")
    at = _time(d.get(key), key)
    return at if parse_time(at) > obs else None


def _price(v: object, key: str) -> float:
    if (
        isinstance(v, bool)
        or not isinstance(v, (int, float))
        or not math.isfinite(v)
        or v <= 0
    ):
        raise RecordError(f"{key} 가 양수가 아님")
    return float(v)


def same_price(a: float, b: object) -> bool:
    return (
        isinstance(b, (int, float))
        and not isinstance(b, bool)
        and math.isclose(a, b, rel_tol=0, abs_tol=1e-9)
    )


def pairs_sha256(pairs: Sequence[Sequence[Any]]) -> str:
    text = json.dumps([list(p) for p in pairs], separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def read_judgment(
    root: Path, base: str, obs: datetime
) -> tuple[Optional[Judgment], Optional[str]]:
    """(관찰 기준 시각까지의 판단, 그 뒤 판단의 원본 시각). 원본 시각이 기준이다(판정 Q3)."""
    path = root / RESEARCH / "judgments" / f"{base}.json"
    if not os.path.lexists(path):
        return None, None
    d, _ = read_json(path, strict=False)
    later = _after(d, "judged_at", obs)
    if later is not None:
        return None, later
    _clean(d)
    keys = (
        "schema ticker base answer judge text judged_at source"
        " transcribed_at transcribed_by"
    ).split()
    _keys(d, keys, "판단 기록")
    if d["schema"] != JUDGMENT_SCHEMA or d["ticker"] != TICKER or d["base"] != base:
        raise RecordError("판단 기록의 종류 · 종목 · 기준일이 다름")
    if d["answer"] not in ANSWERS:
        raise RecordError("판단은 '예' 또는 '아니오'만")
    judged = _time(d["judged_at"], "judged_at")
    moved = _time(d["transcribed_at"], "transcribed_at")
    if parse_time(moved) < parse_time(judged):
        raise RecordError("옮긴 시각이 원본 시각보다 앞")
    return (
        Judgment(
            answer=d["answer"],
            judge=_text(d, "judge"),
            text=_text(d, "text"),
            judged_at=judged,
            source=_text(d, "source"),
            transcribed_at=moved,
            transcribed_by=_text(d, "transcribed_by"),
            path=str(RESEARCH / "judgments" / f"{base}.json"),
        ),
        None,
    )


def read_basis(root: Path, obs: datetime) -> dict[str, Batch]:
    """수집판별 가격 근거. 파일이 없으면 빈 묶음(모든 손익 보류).

    관찰 기준 시각 뒤에 받은 수집판의 근거는 그 시각에 쓸 수 없는 값의 근거라 읽지 않는다.
    """
    path = root / RESEARCH / "price_basis.json"
    if not os.path.lexists(path):
        return {}
    d, _ = read_json(path, strict=False, max_bytes=BASIS_MAX_BYTES)
    if d.issues:
        raise RecordError(d.issues[0])
    _keys(d, ("schema", "ticker", "batches"), "가격 근거 기록")
    if d["schema"] != BASIS_SCHEMA or d["ticker"] != TICKER:
        raise RecordError("가격 근거 기록의 종류 · 종목이 다름")
    if not isinstance(d["batches"], list) or not d["batches"]:
        raise RecordError("가격 근거 수집판이 없음")
    keys = (
        "fetched_at raw_from raw_through ex_dates ex_checked_from"
        " ex_checked_through evidence recorded_at"
    ).split()
    out: dict[str, Batch] = {}
    for b in d["batches"]:
        if not isinstance(b, dict):
            raise RecordError("가격 근거 수집판 칸이 약속과 다름")
        if _after(b, "fetched_at", obs) is not None:
            continue
        _clean(b)
        _keys(b, keys, "가격 근거 수집판")
        got = parse_time(b["fetched_at"])
        raw_from = _day(b["raw_from"], "raw_from")
        raw_to = _day(b["raw_through"], "raw_through")
        ex_from = _day(b["ex_checked_from"], "ex_checked_from")
        ex_to = _day(b["ex_checked_through"], "ex_checked_through")
        if raw_from > raw_to or ex_from > ex_to:
            raise RecordError("확인 범위의 앞 · 뒤가 바뀜")
        if raw_to > got.astimezone(KST).date().isoformat():
            raise RecordError("원가격 확인 범위가 받은 날짜보다 뒤")
        exs = b["ex_dates"]
        if not isinstance(exs, list):
            raise RecordError("ex_dates 가 목록이 아님")
        exs = [_day(e, "ex_dates") for e in exs]
        if exs != sorted(set(exs)) or any(not ex_from <= e <= ex_to for e in exs):
            raise RecordError("분배락 적용일이 확인 범위 밖이거나 중복")
        ev = b["evidence"]
        if not isinstance(ev, list) or not ev:
            raise RecordError("근거 문장이 없음")
        if any(not isinstance(t, str) or not t.strip() for t in ev):
            raise RecordError("근거 문장이 비었음")
        if b["fetched_at"] in out:
            raise RecordError("같은 수집판이 두 번")
        recorded = _time(b["recorded_at"], "recorded_at")
        if parse_time(recorded) < got:
            raise RecordError("근거 기록 시각이 받은 시각보다 앞")
        out[b["fetched_at"]] = Batch(
            fetched_at=b["fetched_at"],
            raw_from=raw_from,
            raw_through=raw_to,
            ex_dates=tuple(exs),
            ex_from=ex_from,
            ex_through=ex_to,
            evidence=tuple(ev),
            recorded_at=recorded,
        )
    return out


def _box_values(d: dict, box: Box) -> None:
    _keys(
        d,
        "low low_day high high_day mid width entry_top last_close".split(),
        "박스 값",
    )
    for k in ("low", "high", "mid", "width", "entry_top", "last_close"):
        if not same_price(getattr(box, k), d[k]):
            raise RecordError(f"박스 값 {k} 가 20쌍 재계산과 다름")
    if d["low_day"] != box.low_day or d["high_day"] != box.high_day:
        raise RecordError("박스 최저 · 최고 날짜가 20쌍 재계산과 다름")


def _pairs(v: object, box_days: Sequence[str]) -> list[tuple[str, float]]:
    if not isinstance(v, list) or len(v) != 20:
        raise RecordError("종가 20쌍이 아님")
    out = []
    for p in v:
        if not isinstance(p, list) or len(p) != 2:
            raise RecordError("종가 쌍 형식이 아님")
        out.append((_day(p[0], "pairs"), _price(p[1], "pairs")))
    if [p[0] for p in out] != list(box_days):
        raise RecordError("20쌍 날짜가 거래일 파일의 박스 20일과 다름")
    return out


def read_box(
    root: Path,
    base: str,
    box_days: Sequence[str],
    week_days: Sequence[str],
    end: str,
    obs: datetime,
) -> BoxPick:
    """관찰 기준 시각에 있던 확정 박스 기록(확정 시각 칸을 먼저 읽는다).

    그 시각 뒤에 고정한 기록은 내용을 읽지 않는다. 그 시각에 있던 기록이 두 곳이면 기록 이상.
    """
    places = (
        (root / RESEARCH / "boxes" / f"{base}.json", BOX_SCHEMA, "confirmed_at"),
        (root / LEGACY_BOXES / f"{base}.json", LEGACY_SCHEMA, "saved_at"),
    )
    seen, later, any_file = [], [], False
    for path, schema, key in places:
        if not os.path.lexists(path):
            continue
        any_file = True
        d, file_sha = read_json(path, strict=False)
        rel = str(path.relative_to(root))
        at = _after(d, key, obs)
        if at is not None:
            later.append((rel, at))
            continue
        _clean(d)
        seen.append((d, file_sha, rel, schema))
    if len(seen) == 2:
        raise RecordError("같은 기준일 박스 기록이 두 곳에 있음")
    if not seen:
        return BoxPick(None, tuple(later), any_file)
    d, file_sha, rel, schema = seen[0]
    if d.get("schema") != schema:
        raise RecordError("박스 기록 종류가 약속과 다름")
    build = _my_box if schema == BOX_SCHEMA else _legacy_box
    record = build(d, file_sha, rel, base, box_days, week_days, end)
    return BoxPick(record, tuple(later), any_file)


def _legacy_box(d, file_sha, rel, base, box_days, week_days, end) -> BoxRecord:
    keys = (
        "schema ticker signal pairs pairs_sha256 pairs_sha256_recipe source"
        " computed_at box week rule saved_at"
    ).split()
    _keys(d, keys, "POC7-12 박스 기록")
    _keys(d["week"], ("calendar", "days", "end_open"), "POC7-12 평가 주")
    if d["week"]["days"] != list(week_days) or d["week"]["end_open"] != end:
        raise RecordError("기록의 평가 주가 거래일 파일과 다름")
    pairs = _pairs_checked(d, "signal", base, box_days)
    if not isinstance(d["source"], dict):
        raise RecordError("출처 칸이 객체가 아님")
    fetched = _time(d["source"].get("fetched_at"), "source.fetched_at")
    box = make_box(pairs)
    _box_values(d["box"], box)
    return BoxRecord(
        schema=LEGACY_SCHEMA,
        path=rel,
        file_sha256=file_sha,
        raw_pairs=tuple(pairs),
        pairs=tuple(pairs),
        pairs_sha256=d["pairs_sha256"],
        confirmed_at=_confirmed(d["saved_at"], "saved_at", fetched),
        source_fetched_at=fetched,
        ratio=None,
        base_raw_close=None,
        basis=None,
        box=box,
    )


def _pairs_checked(d, base_key, base, box_days) -> list[tuple[str, float]]:
    if d["ticker"] != TICKER or d[base_key] != base:
        raise RecordError("박스 기록의 종목 · 기준일이 다름")
    pairs = _pairs(d["pairs"], box_days)
    if d["pairs_sha256_recipe"] != PAIRS_RECIPE:
        raise RecordError("지문 계산 방식이 다름")
    if d["pairs_sha256"] != pairs_sha256(d["pairs"]):
        raise RecordError("20쌍 지문이 맞지 않음")
    return pairs


def _my_box(d, file_sha, rel, base, box_days, week_days, end) -> BoxRecord:
    keys = (
        "schema ticker base pairs pairs_sha256 pairs_sha256_recipe base_raw_close"
        " ratio price_basis source box week rule confirmed_at"
    ).split()
    _keys(d, keys, "박스 기록")
    _keys(d["week"], ("days", "end_open"), "평가 주")
    if d["week"]["days"] != list(week_days) or d["week"]["end_open"] != end:
        raise RecordError("기록의 평가 주가 거래일 파일과 다름")
    raw_pairs = _pairs_checked(d, "base", base, box_days)
    ratio = _price(d["ratio"], "ratio")
    base_raw = _price(d["base_raw_close"], "base_raw_close")
    if not same_price(raw_pairs[-1][1] * ratio, base_raw):
        raise RecordError("기준일 원종가가 마지막 종가 × 배율과 다름")
    _keys(
        d["price_basis"],
        (
            "fetched_at raw_from raw_through ex_dates_in_box ex_checked_from"
            " ex_checked_through"
        ).split(),
        "가격 기준",
    )
    pb = d["price_basis"]
    for k in ("raw_from", "raw_through", "ex_checked_from", "ex_checked_through"):
        _day(pb[k], k)
    if not isinstance(pb["ex_dates_in_box"], list):
        raise RecordError("ex_dates_in_box 가 목록이 아님")
    for e in pb["ex_dates_in_box"]:
        _day(e, "ex_dates_in_box")
    _keys(d["source"], ("db", "table", "source_column", "fetched_at"), "출처")
    fetched = _time(d["source"]["fetched_at"], "source.fetched_at")
    if d["price_basis"]["fetched_at"] != fetched:
        raise RecordError("가격 기준과 출처의 수집판이 다름")
    if d["rule"] != RULE:
        raise RecordError("기록의 규칙이 이 도구 규칙과 다름")
    pairs = [(day, c * ratio) for day, c in raw_pairs]
    box = make_box(pairs)
    _box_values(d["box"], box)
    return BoxRecord(
        schema=BOX_SCHEMA,
        path=rel,
        file_sha256=file_sha,
        raw_pairs=tuple(raw_pairs),
        pairs=tuple(pairs),
        pairs_sha256=d["pairs_sha256"],
        confirmed_at=_confirmed(d["confirmed_at"], "confirmed_at", fetched),
        source_fetched_at=fetched,
        ratio=ratio,
        base_raw_close=base_raw,
        basis=dict(d["price_basis"]),
        box=box,
    )


# ---------- 새 파일 쓰기 ----------


def write_new(path: Path, data: bytes) -> None:
    """새 파일만 — 같은 이름이 있으면 `FileExistsError`(덮어쓰지 않음)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(16)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.link(tmp, path)
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass


def box_record_bytes(
    *,
    base: str,
    pairs: Sequence[tuple[str, float]],
    ratio: float,
    batch: Batch,
    source_column: str,
    week_days: Sequence[str],
    end: str,
    confirmed_at: str,
) -> bytes:
    raw = [[d, c] for d, c in pairs]
    scaled = [(d, c * ratio) for d, c in pairs]
    box = make_box(scaled)
    first, last = pairs[0][0], pairs[-1][0]
    rec = {
        "schema": BOX_SCHEMA,
        "ticker": TICKER,
        "base": base,
        "pairs": raw,
        "pairs_sha256": pairs_sha256(raw),
        "pairs_sha256_recipe": PAIRS_RECIPE,
        "base_raw_close": pairs[-1][1] * ratio,
        "ratio": ratio,
        "price_basis": {
            "fetched_at": batch.fetched_at,
            "raw_from": batch.raw_from,
            "raw_through": batch.raw_through,
            "ex_dates_in_box": [e for e in batch.ex_dates if first < e <= last],
            "ex_checked_from": batch.ex_from,
            "ex_checked_through": batch.ex_through,
        },
        "source": {
            "db": str(DB),
            "table": "etf_daily_price",
            "source_column": source_column,
            "fetched_at": batch.fetched_at,
        },
        "box": {
            "low": box.low,
            "low_day": box.low_day,
            "high": box.high,
            "high_day": box.high_day,
            "mid": box.mid,
            "width": box.width,
            "entry_top": box.entry_top,
            "last_close": box.last_close,
        },
        "week": {"days": list(week_days), "end_open": end},
        "rule": RULE,
        "confirmed_at": confirmed_at,
    }
    return (json.dumps(rec, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
