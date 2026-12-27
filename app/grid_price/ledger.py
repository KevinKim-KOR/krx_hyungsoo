"""POC8-09 근거 이력 — OCI 한 곳이 쌓고 맥북 · PC 는 읽기만 한다(PLAN §6 · 판정 §3).

이력 하나 = JSON object 하나(내용 해시 = 근거 식별값). 일일 수집 묶음의 `sources.grid_price.ledger` 가 가리킨다.

    looks     {묶음 번호: {observed_at, response}}      새 내용이 들어온 응답(받은 시각 · 원문 object 해시)
    days      {날짜: [{rows: [원문 칸 8개 …], look}]}   받은 순서 · 내용이 앞과 다를 때만 뒤에 더함(앞 값은 지우지 않음)
    official  {날짜: [{close, source, price_basis, collected_at, observed_at, run_id}]}   거래소 공식 종가
    notices   {날짜: {base, title, url}}   확인된 분배락 공시(적용일 · 기준가격) — `notices` 표에서 옮김

두 기기가 같은 이력을 읽으면 중간 묶음을 놓쳤어도 가격 · 충돌 · 권리 변경이 똑같다. 기기마다 다른 것(받은 시각)은
이력에 넣지 않고 묶음의 receipt 에서 읽는다. 여기서는 모양만 엄격히 보고, 뜻(정상 · 분배락 · 보류)은 `judge` 가 정한다.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from app.market_briefing.calendar import parse_date
from app.ml_evidence import store

SCHEMA = "poc8_09_grid_price_ledger_v1"
SECTION = "grid_price"  # 묶음 manifest 의 sources 칸 이름
UNREAD = "가져온 묶음 기록을 읽지 못함"
LOST = "OCI 수집본에 가격 근거 이력이 없음"
AHEAD = "가격 근거를 받은 시각이 지금보다 뒤"
KIND = "DAILY_COLLECTION"
SITE = "OCI"
TICKER = "069500"
FROM = "2026-10-28"  # 대조용 첫 날(가격 판은 2026-10-29 부터 쓴다)
# 이 묶음 번호보다 앞에는 근거 이력이 있을 수 없다(기능이 생기기 전) — 옛 묶음 하나가 깨져도 가격 판을 막지 않는다
SINCE = "20261205T000000Z"
FIELDS = (
    "open_pric",
    "high_pric",
    "low_pric",
    "cur_prc",
    "pred_pre",
    "pred_pre_sig",
    "upd_stkpc_tp",
    "upd_rt",
)
_OFFICIAL_KEYS = {
    "close",
    "source",
    "price_basis",
    "collected_at",
    "observed_at",
    "run_id",
}


# 문제를 푸는 길: 다시 가져오면 되살아남(이력 파일) · 다음 수집본이 와야 풀림(묶음 기록은 가져오기가 고쳐 쓰지 않음)
# · 이 기기 시계 확인 · 개발자 확인
FIX_PULL, FIX_NEXT, FIX_CLOCK, FIX_CHECK = "pull", "next", "clock", "check"


class LedgerError(ValueError):
    """이력을 믿을 수 없음 — 앞 이력으로 몰래 돌아가지 않는다."""


@dataclass(frozen=True)
class Look:
    run_id: str
    observed_at: datetime
    response: str


@dataclass(frozen=True)
class Version:
    """그날 받은 원문 한 벌 — 보통 한 행. 같은 응답에 같은 날이 겹치면 겹친 그대로 둔다."""

    rows: tuple[Mapping[str, Any], ...]
    look: Look


@dataclass(frozen=True)
class Official:
    close: int
    observed_at: datetime
    run_id: str


@dataclass(frozen=True)
class Notice:
    """확인된 분배락 공시 — 적용일의 기준가격."""

    base: int
    title: str
    url: str


@dataclass(frozen=True)
class Ledger:
    sha: str
    days: Mapping[str, tuple[Version, ...]]
    official: Mapping[str, tuple[Official, ...]]
    payload: Mapping[str, Any] = field(repr=False)
    notices: Mapping[str, Notice] = field(default_factory=dict)

    def last_day(self) -> Optional[str]:
        return max(self.days) if self.days else None


def empty_payload() -> dict[str, Any]:
    return {
        "schema": SCHEMA,
        "ticker": TICKER,
        "from": FROM,
        "looks": {},
        "days": {},
        "official": {},
        "notices": {},
    }


def _must(ok: bool, what: str) -> None:
    if not ok:
        raise LedgerError(f"가격 근거 이력 모양이 약속과 다름({what})")


def _day(v: Any) -> str:
    _must(isinstance(v, str) and parse_date(v) is not None and v >= FROM, "날짜")
    return v


def _at(v: Any) -> datetime:
    try:
        return store.parse_iso(v)
    except ValueError:
        raise LedgerError("가격 근거 이력 모양이 약속과 다름(시각)") from None


def _row(v: Any) -> Mapping[str, Any]:
    """원문 칸 그대로 — 칸 없음과 빈 글자를 구별해 둔다. 값의 뜻은 `judge` 가 본다(이상한 값 = 그날만 확인 필요)."""
    _must(isinstance(v, dict) and set(v) <= set(FIELDS), "원문 칸")
    return v


def parse(raw: bytes) -> Ledger:
    """바이트 → 이력. 칸 하나라도 약속과 다르면 `LedgerError`."""
    try:
        p = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise LedgerError("가격 근거 이력을 읽을 수 없음") from None
    _must(isinstance(p, dict) and set(p) == set(empty_payload()), "칸")
    _must(store.canonical(p) == raw, "정규 모양")
    _must((p["schema"], p["ticker"], p["from"]) == (SCHEMA, TICKER, FROM), "판")
    maps = ("looks", "days", "official", "notices")
    _must(all(isinstance(p[k], dict) for k in maps), "목록")
    looks: dict[str, Look] = {}
    for rid, x in p["looks"].items():
        _must(store.run_id_ok(rid), "묶음 번호")
        _must(isinstance(x, dict) and set(x) == {"observed_at", "response"}, "조회 칸")
        sha = x["response"]
        _must(isinstance(sha, str) and bool(store.HEX64.match(sha)), "응답 해시")
        looks[rid] = Look(rid, _at(x["observed_at"]), sha)
    days: dict[str, tuple[Version, ...]] = {}
    used = set()
    for d, vs in p["days"].items():
        _must(isinstance(vs, list) and bool(vs), "날짜 값")
        out: list[Version] = []
        for v in vs:
            _must(isinstance(v, dict) and set(v) == {"rows", "look"}, "값 칸")
            _must(isinstance(v["rows"], list) and bool(v["rows"]), "원문 행")
            _must(v["look"] in looks, "조회 번호")
            out.append(Version(tuple(_row(r) for r in v["rows"]), looks[v["look"]]))
            used.add(v["look"])
        _must(_ordered([x.look.observed_at for x in out]), "받은 순서")
        days[_day(d)] = tuple(out)
    _must(used == set(looks), "쓰지 않는 조회")
    official: dict[str, tuple[Official, ...]] = {}
    for d, xs in p["official"].items():
        _must(isinstance(xs, list) and bool(xs), "공식 종가")
        got: list[Official] = []
        for x in xs:
            _must(isinstance(x, dict) and set(x) == _OFFICIAL_KEYS, "공식 종가 칸")
            c = x["close"]
            _must(_won(c), "공식 종가 값")
            _must(store.run_id_ok(x["run_id"]), "공식 종가 묶음")
            got.append(Official(c, _at(x["observed_at"]), x["run_id"]))
        _must(_ordered([x.observed_at for x in got]), "공식 종가 순서")
        official[_day(d)] = tuple(got)
    notices: dict[str, Notice] = {}
    for d, x in p["notices"].items():
        _must(isinstance(x, dict) and set(x) == {"base", "title", "url"}, "공시 칸")
        _must(_won(x["base"]), "공시 기준가격")
        _must(all(isinstance(x[k], str) and x[k] for k in ("title", "url")), "공시 글")
        notices[_day(d)] = Notice(x["base"], x["title"], x["url"])
    return Ledger(store.sha256_bytes(raw), days, official, p, notices)


def _won(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v > 0


def _ordered(ts: Sequence[datetime]) -> bool:
    return all(a < b for a, b in zip(ts, ts[1:]))


def pick(row: Mapping[str, Any]) -> dict[str, Any]:
    """응답 행에서 근거 칸만(받은 글자 그대로 · 없는 칸은 만들지 않음).

    저장할 수 없는 글자가 든 칸은 '있으나 읽지 못함'(None)으로 둔다 — 한 칸 때문에 응답 전체를 버리지 않는다."""

    def keep(v: Any) -> Any:
        try:
            json.dumps(v, ensure_ascii=False).encode("utf-8")
        except UnicodeEncodeError:
            return None
        return v

    return {k: keep(row[k]) for k in FIELDS if k in row}


def extend(
    prev: Optional[Ledger],
    *,
    run_id: str,
    rows: Optional[Mapping[str, Sequence[Mapping[str, Any]]]] = None,
    observed_at: Optional[datetime] = None,
    response: Optional[str] = None,
    official: Optional[Mapping[str, Mapping[str, Any]]] = None,
    official_at: Optional[datetime] = None,
    notices: Optional[Mapping[str, Mapping[str, Any]]] = None,
) -> bytes:
    """앞 이력 + 이번에 받은 것 → 새 이력 바이트. 마지막 값과 같으면 더하지 않는다(그대로면 같은 바이트).

    `notices` = 확인된 공시 표. 표에서 빠진 날도 앞 이력에 있던 공시는 남긴다(확인한 분배락이 사라지지 않게)."""
    p = json.loads(store.canonical(prev.payload)) if prev else empty_payload()
    for d, got in sorted((rows or {}).items()):
        new = [pick(r) for r in got]
        old = p["days"].setdefault(d, [])
        if old and old[-1]["rows"] == new:
            continue
        p["looks"][run_id] = {
            "observed_at": store.iso(observed_at),  # type: ignore[arg-type]
            "response": response,
        }
        old.append({"rows": new, "look": run_id})
    for d, x in sorted((official or {}).items()):
        olds = p["official"].setdefault(d, [])
        if olds and olds[-1]["close"] == x["close"]:
            continue
        olds.append(
            dict(x, observed_at=store.iso(official_at), run_id=run_id)  # type: ignore[arg-type]
        )
    p["notices"].update({d: dict(x) for d, x in (notices or {}).items()})
    raw = store.canonical(p)
    parse(raw)  # 스스로 읽지 못할 이력은 쓰지 않는다
    return raw


@dataclass(frozen=True)
class Found:
    """이 장소(OCI · 맥북 · PC)에서 본 가장 최근 이력."""

    ledger: Optional[Ledger] = None
    problem: str = ""  # 비어 있지 않으면 이력을 믿을 수 없음(없음과 구분)
    fix: str = ""  # 그 문제를 푸는 길 — 아래 FIX_* (문제가 없으면 빈 글자)
    run_id: Optional[str] = None  # 이력을 가리킨 묶음
    published_at: Optional[str] = None
    received_at: Optional[str] = None  # 이 기기가 그 묶음을 받은 시각
    newest_run: Optional[str] = None  # 가장 최근 일일 수집 묶음
    newest_published_at: Optional[str] = None
    section: Optional[Mapping[str, Any]] = None  # 그 묶음의 가격 근거 칸(없으면 None)


def section_of(manifest: Mapping[str, Any]) -> Optional[Mapping[str, Any]]:
    src = manifest.get("sources")
    s = src.get(SECTION) if isinstance(src, dict) else None
    return s if isinstance(s, dict) else None


def latest(
    root: Path, now: datetime, *, site: str = SITE, building: bool = False
) -> Found:
    """가장 최근 묶음부터 거꾸로 — 이력을 가리킨 첫 묶음의 이력을 읽는다.

    그보다 뒤 묶음의 기록을 읽지 못하거나 이력 파일이 손상 · 미래 시각이면 `problem` — 더 앞 이력으로 바꿔 쓰지 않는다
    (그 사이에 발견한 충돌이 숨을 수 있음). 이력이 한 번도 없었으면 `ledger` · `problem` 모두 빈값.
    가장 최근 수집본의 이력 칸이 비었으면(앞 이력을 잇지 못함) 받는 기기에서는 앞 묶음이 있든 없든 `problem` 이다.
    공개 시각이 지금보다 뒤인 묶음이 있으면 어느 것이 최근인지 믿을 수 없어 `problem` — OCI 도 새로 쌓지 않는다.
    `building` = 이력을 쌓는 OCI — 앞 회차가 잇지 못했어도 읽을 수 있는 마지막 이력에서 다시 잇는다."""
    base = root / "runs"
    try:
        names = sorted(
            (d.name for d in base.iterdir() if store.run_id_ok(d.name)), reverse=True
        )
    except FileNotFoundError:
        return Found()
    except OSError as e:
        why = f"보관 묶음 폴더를 읽지 못함({type(e).__name__})"
        return Found(problem=why, fix=FIX_CHECK)
    unread = ""
    newest: Optional[dict[str, Any]] = None
    sec0: Optional[Mapping[str, Any]] = None
    for name in names:
        if name < SINCE and newest is not None:
            break
        try:
            m = json.loads((base / name / "manifest.json").read_bytes())
        except (OSError, ValueError):
            unread = unread or (name if name >= SINCE else "")
            continue
        if store.validate_manifest(m) or m["run_id"] != name:
            unread = unread or (name if name >= SINCE else "")
            continue
        if m["kind"] != KIND or m.get("site") != site:
            continue
        s = section_of(m)
        if newest is None:
            newest, sec0 = m, s
        if name >= SINCE and _made(m) > now:
            return Found(
                problem=AHEAD,
                fix=FIX_CLOCK,
                newest_run=newest["run_id"],
                newest_published_at=newest["published_at"],
                section=sec0,
            )
        if s is None or not s.get("ledger"):
            continue
        ref = {
            "run_id": name,
            "published_at": m["published_at"],
            "received_at": _received(base / name),
            "newest_run": newest["run_id"],
            "newest_published_at": newest["published_at"],
            "section": sec0,
        }
        if unread:
            return Found(problem=UNREAD, fix=FIX_NEXT, **ref)
        if not building and (lost := _lost(sec0)):
            return Found(problem=lost, fix=FIX_CHECK, **ref)
        try:
            led = parse(store.read_object(root, s["ledger"]))
        except (OSError, TypeError, store.EvidenceError, LedgerError):
            why = "가격 근거 이력 파일이 없거나 손상됨"
            return Found(problem=why, fix=FIX_PULL, **ref)
        if _latest_time(led) > now:
            return Found(problem=AHEAD, fix=FIX_CLOCK, **ref)
        return Found(ledger=led, **ref)
    bad = {"problem": UNREAD, "fix": FIX_NEXT} if unread else {}
    if not bad and not building and (lost := _lost(sec0)):
        bad = {"problem": lost, "fix": FIX_CHECK}
    if newest is None:
        return Found(**bad)  # type: ignore[arg-type]
    return Found(
        **bad,  # type: ignore[arg-type]
        newest_run=newest["run_id"],
        newest_published_at=newest["published_at"],
        section=sec0,
    )


def _lost(section: Optional[Mapping[str, Any]]) -> str:
    """가격 근거 단계는 돌았는데 이력을 남기지 못한 수집본 — 그 이유(아니면 빈 글자)."""
    if section is None or section.get("ledger"):
        return ""
    why = section.get("reason")
    return f"{LOST} · {why}" if isinstance(why, str) and why else LOST


def _made(m: Mapping[str, Any]) -> datetime:
    """그 묶음을 만들기 시작한 시각(이름)과 공개한 시각 중 늦은 쪽."""
    began = datetime.strptime(m["run_id"][:16] + "+0000", "%Y%m%dT%H%M%SZ%z")
    return max(began, store.parse_iso(m["published_at"]))


def _latest_time(led: Ledger) -> datetime:
    ts = [v.look.observed_at for vs in led.days.values() for v in vs]
    ts += [x.observed_at for xs in led.official.values() for x in xs]
    return max(ts) if ts else datetime.min.replace(tzinfo=store.utc_now().tzinfo)


def _received(run_dir: Path) -> Optional[str]:
    """이 기기가 받은 시각(receipt) — 표시만. OCI 에는 없다."""
    try:
        r = json.loads((run_dir / "receipt.json").read_bytes())
    except (OSError, ValueError):
        return None
    v = r.get("copied_at_pc") if isinstance(r, dict) else None
    return v if isinstance(v, str) else None
