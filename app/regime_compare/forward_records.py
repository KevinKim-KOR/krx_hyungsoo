"""POC8-01 전향 모의 — 기록 형식 · 엄격 읽기 · 상태 · 실제 개장 · 한 실행 잠금 · 새 이름 쓰기.

forward.py 에서 분리(KS-10 · 사용자 결정 2026-12-10).

```text
기록       weeks/<월요일>/<n>.json(본문) · <n>.seal.json(확정 파일 · 본문 해시)
           · report.json(대화 보고 · 보고 없음 · 도구 기록)
읽기       모든 파일 = 보통 파일 · 크기 · 정규 JSON 바이트 · 정확한 칸 · 값 다시 계산(분류 · 확정 종가 · 확인 시각에 받은 값)
상태       기록 + 지금 증거(ev = 거래일 · 시세)로 · 실제 개장 = opened(한 함수) · 손상 = 그 주만 확인 필요
한 실행     locked(기록 폴더 잠금 · 기다리지 않음) 안에서만 명령이 읽고 쓴다
```
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
import re
import stat
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

from app.drawdown_reentry import data as DD
from app.entry_timing.protocol import dumps
from app.market_briefing.calendar import is_fallback_trading_day as fallback
from app.regime_compare import regimes as RG
from app.regime_compare.protocol import HOLD, CheckRequired

KST = timezone(timedelta(hours=9))
OPEN = time(9, 0)
FIRST_WEEK = date(2026, 12, 7)  # 관측 기준 §1-1 · 2026-12-11 마감 주부터
MAX_BYTES = 4_000_000
SCHEMA = {k: f"poc8_01_fwd_{k}_v1" for k in ("week", "seal", "report", "score")}
STATUS = ("rebound", "not_met", "no_data")
BODY_KEYS = set(
    "schema week n requested_at status j problems holidays calendar kospi etf used cls"
    " open_at planned prev".split()
)
KOSPI_KEYS = {"rows", "first", "last", "sha256", "max_created_at", "sources"}
SEAL_KEYS = {"schema", "week", "n", "body_sha256", "at", "open_at", "kind"}
REPORT_KEYS = {"schema", "week", "n", "body_sha256", "seal_sha256", "at", "ref", "kind"}
REPORT_KINDS = ("chat", "none", "tool_late")  # 대화 보고 · 보고 없음 · 도구 기록
LATE_REF = "도구 기록: 두 파일을 다 쓴 뒤 잰 시각이 개장 정각이거나 뒤"
WHY = ("자료 미확보 재확인", "중단 · 자료판 다름")
NAME = re.compile(r"(\d+)\.(json|seal\.json)")


# ── 시각 · 해시 · 확정 종가 ─────────────────────────────────────────────────


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def day(s: Any) -> Optional[date]:
    if not isinstance(s, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def when(s: Any) -> Optional[datetime]:
    """시간대가 있는 ISO 시각만."""
    if not isinstance(s, str):
        return None
    try:
        t = datetime.fromisoformat(s)
    except ValueError:
        return None
    return t if t.utcoffset() is not None else None


def iso(t: datetime) -> str:
    if t.utcoffset() is None:
        raise CheckRequired("시간대 없는 시각")
    return t.astimezone(KST).isoformat(timespec="microseconds")


def _hex(v: Any) -> bool:
    return isinstance(v, str) and re.fullmatch(r"[0-9a-f]{64}", v) is not None


def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _utc(s: Any) -> Any:
    return s.replace("Z", "+00:00") if isinstance(s, str) else s


def got_by(received: Any, at: Any) -> bool:
    """그 시각(at)에 이미 받은 값인가."""
    t, a = when(_utc(received)), when(at)
    return bool(t and a) and t <= a  # type: ignore[operator]


def settled(d: Any, received: Any) -> bool:
    """확정 값 = 그날이 끝난 뒤(다음 날 00:00 KST 이후) 받은 행(장 마감 시각 자료 없음 · 사용자 확정 2026-12-10)."""
    t, x = when(_utc(received)), day(d)
    return bool(t and x) and t >= datetime.combine(x + timedelta(days=1), time(0), KST)


def _need(ok: Any, what: str) -> None:
    if not ok:
        raise CheckRequired(what)


def within(w: str, f: Callable[..., Any], *a: Any) -> Any:
    """기록 파일 하나 읽기 — 어떤 실패도 그 파일 이름 w 를 단 확인 필요(문구가 w 로 시작하면 그대로)."""
    try:
        return f(*a)
    except CheckRequired as e:
        m = str(e)
        raise CheckRequired(m if m.startswith(w) else f"{w}: {m}") from None
    except Exception as e:  # noqa: BLE001
        # 칸 모양에서 난 어떤 실패도 그 파일 손상
        raise CheckRequired(f"{w} 모양 다름({type(e).__name__})") from None


def is_n(x: Any, n: int) -> bool:
    """번호 칸 = 정수형이고 n(참거짓은 번호가 아님)."""
    return type(x) is int and x == n


def _rel(p: Path) -> str:
    """안내용 자리 — 기록 폴더 기준 끝 세 칸(예: score/2026-12-07/1.json)."""
    return "/".join(Path(p).parts[-3:])


def present(p: Path) -> bool:
    """있으면 참 · 없으면 거짓 · 권한 등 그 밖의 확인 실패 = 확인 필요(없음으로 읽지 않음)."""
    try:
        os.lstat(p)
    except FileNotFoundError:
        return False
    except OSError as e:
        raise CheckRequired(f"{_rel(p)} 확인 실패({type(e).__name__})") from None
    return True


def entries(d: Path, notdir: str) -> list[str]:
    """보통 폴더 안 이름(정렬) · 보통 폴더 아님 = notdir · 목록 읽기 실패 = 확인 필요."""
    try:
        _need(stat.S_ISDIR(os.lstat(d).st_mode), notdir)
        return sorted(os.listdir(d))
    except OSError as e:
        raise CheckRequired(f"{_rel(d)} 목록 읽기 실패({type(e).__name__})") from None


# ── 분류(쓴 코스피 행으로 다시 냄 · 쓰기 · 읽기 같은 함수) ──────────────────


def classify(pairs: list) -> dict[str, Any]:
    """J 까지 코스피 종가 → POC8-01 분류 그대로 · 회복률은 그날까지 저점 기준."""
    kd = [p[0] for p in pairs]
    k = [DD.cents(p[1]) for p in pairs]
    j = len(k) - 1
    ss = RG.cases(k)
    c = RG.classify(k, j, ss)
    rb = RG.rebound(k, j, ss)
    low, first, case = rb["low"], rb["first_confirm"], rb["case"]
    out = {"regime": c["regime"], "why": c["why"], "rebound": bool(rb["on"])}
    out.update(case=None if case is None else kd[case], close=k[j] / 100)
    out.update(low=None if low is None else low / 100, reached_10=first is not None)
    out["recovery"] = None if low is None else k[j] / low - 1.0
    out["first_10"] = None if first is None else kd[first]
    return out


# ── 엄격 읽기 · 상태 ───────────────────────────────────────────────────────


def read_raw(p: Path) -> bytes:
    """기록 파일 한 개 — 보통 파일 · 크기 상한 · 권한 등 읽기 실패 = 확인 필요(자리 = 기록 폴더 기준)."""
    try:
        st = os.lstat(p)
        if not stat.S_ISREG(st.st_mode):
            raise CheckRequired(f"{_rel(p)} 보통 파일 아님")
        if st.st_size > MAX_BYTES:
            raise CheckRequired(f"{_rel(p)} 크기 초과")
        return p.read_bytes()
    except FileNotFoundError:
        raise CheckRequired(f"{_rel(p)} 없음") from None
    except OSError as e:
        raise CheckRequired(f"{_rel(p)} 읽기 실패({type(e).__name__})") from None


def _no_const(name: str) -> None:
    """NaN · Infinity = 정규 형식으로 쓸 수 없는 값."""
    raise ValueError(f"JSON 밖 값 {name}")


def _finite(text: str) -> float:
    """1e999 · -1e400 같은 넘침 수 = 정규 형식으로 쓸 수 없는 값."""
    x = float(text)
    if not math.isfinite(x):
        raise ValueError(f"넘침 수 {text}")
    return x


def _obj(raw: bytes, keys: set, schema: str, what: str) -> dict[str, Any]:
    try:  # 글자 · 문법 · 긴 정수 = ValueError · 깊이 = RecursionError(정규 형식 다시 쓰기 포함)
        o = json.loads(
            raw.decode("utf-8"), parse_constant=_no_const, parse_float=_finite
        )
        if not isinstance(o, dict) or set(o) != keys or o.get("schema") != schema:
            raise CheckRequired(f"{what} 형식 다름")
        same = dumps(o) == raw
    except (ValueError, RecursionError):
        raise CheckRequired(f"{what} JSON 아님") from None
    _need(same, f"{what} 바이트가 정규 형식과 다름")
    return o


def cal_ok(c: Any) -> bool:
    """거래일 자료 칸 — 파일 이름 · 해 · 적용한 날짜 집합 해시(자료 없으면 셋 다 빈 값) · 본문 · 채점 같은 검사."""
    if type(c) is not dict or set(c) != {"files", "years", "days_sha256"}:
        return False
    f, y, h = c["files"], c["years"], c["days_sha256"]
    ok = type(f) is list and all(type(x) is str for x in f) and f == sorted(set(f))
    ok = ok and type(y) is list and all(type(x) is int for x in y)
    if not (ok and y == sorted(set(y))):
        return False
    return (h is None and not f and not y) or (bool(f) and bool(y) and _hex(h))


def parse_body(raw: bytes, mon: date, n: int) -> dict[str, Any]:
    return within(f"{mon} 주 {n}번 본문", _parse_body, raw, mon, n)


def _parse_body(raw: bytes, mon: date, n: int) -> dict[str, Any]:
    w = f"{mon} 주 {n}번 본문"
    b = _obj(raw, BODY_KEYS, SCHEMA["week"], w)
    sun = mon + timedelta(days=6)
    _need(
        b["week"] == [mon.isoformat(), sun.isoformat()] and is_n(b["n"], n), w + " 주"
    )
    _need(when(b["requested_at"]) and b["status"] in STATUS, w + " 상태")
    _need(type(b["problems"]) is list and type(b["holidays"]) is list, w + " 칸")
    _need(cal_ok(b["calendar"]), w + " 거래일 자료")
    _need(b["prev"] is None or _prev_ok(b["prev"], n), w + " 앞 시도")
    if b["status"] == "no_data":
        rest = [b[k] for k in ("j", "kospi", "etf", "cls", "open_at", "planned")]
        _need(b["problems"] and rest == [None] * 6 and b["used"] == [], w + " 미확보")
        return b
    j, u = day(b["j"]), b["used"]
    _need(j is not None and mon <= j <= sun and not b["problems"], w + " 판단일")
    ok = type(u) is list and u and all(_row(x, b["requested_at"]) for x in u)
    _need(ok, w + " 쓴 코스피 행 · 확정 종가 · 확인 시각에 받은 값")
    ds = [x[0] for x in u]
    _need(ds == sorted(set(ds)) and ds[-1] == b["j"], w + " 순서")
    ko = b["kospi"]
    _need(type(ko) is dict and set(ko) == KOSPI_KEYS, w + " 코스피 자료판")
    rng = [ko["rows"], ko["first"], ko["last"]]
    _need(rng == [len(u), ds[0], b["j"]], w + " 코스피 범위")
    _need(ko["sha256"] == sha(dumps(u)), w + " 쓴 코스피 해시")
    _need(b["cls"] == classify(u), w + " 분류가 쓴 코스피로 다시 낸 값과 다름")
    _need((b["cls"]["regime"] == "rebound") == (b["status"] == "rebound"), w + " 분류")
    t, pd = when(b["open_at"]), b["planned"]
    _need(planned_ok(pd, b["j"], b["calendar"]), w + " 예정 10거래일")
    first = datetime.combine(day(pd["days"][0]), OPEN, KST)  # type: ignore[arg-type]
    _need(t is not None and t == first, w + " 개장일")
    return b


def planned_ok(pd: Any, j: str, cal: dict) -> bool:
    """예정 10거래일 — 날짜 · 순서 · 판단일 뒤 · 근거(list = 거래일 자료가 덮는 해 · weekday = 그 밖의 평일)."""
    if type(pd) is not dict or set(pd) != {"days", "basis"}:
        return False
    ds, bs = pd["days"], pd["basis"]
    if not (type(ds) is list and type(bs) is list and len(ds) == len(bs) == HOLD):
        return False
    dd = [day(x) for x in ds]
    if None in dd or ds != sorted(set(ds)) or ds[0] <= j:
        return False
    want = ["list" if x.year in cal["years"] else "weekday" for x in dd]  # type: ignore
    weekday = all(b == "list" or fallback(x) for b, x in zip(bs, dd))  # type: ignore
    return bs == want and weekday


def _row(x: Any, at: str) -> bool:
    ok = type(x) is list and len(x) == 3 and settled(x[0], x[2]) and got_by(x[2], at)
    return ok and type(x[1]) in (int, float) and math.isfinite(x[1]) and x[1] > 0


def _prev_ok(p: Any, n: int) -> bool:
    ok = (
        isinstance(p, dict) and set(p) == {"n", "sha256", "why"} and is_n(p["n"], n - 1)
    )
    return ok and _hex(p["sha256"]) and p["why"] in WHY


def kind(body: dict[str, Any], at: datetime) -> str:
    if body["status"] != "rebound":
        return "n/a"
    return "before_open" if at < when(body["open_at"]) else "after_open"  # type: ignore


def parse_seal(raw: bytes, body_raw: bytes, body: dict[str, Any]) -> dict[str, Any]:
    w = f"{body['week'][0]} 주 {body['n']}번 확정 파일"
    return within(w, _parse_seal, raw, body_raw, body)


def _parse_seal(raw: bytes, body_raw: bytes, body: dict[str, Any]) -> dict[str, Any]:
    w = f"{body['week'][0]} 주 {body['n']}번 확정 파일"
    s = _obj(raw, SEAL_KEYS, SCHEMA["seal"], w)
    _need(s["week"] == body["week"] and is_n(s["n"], body["n"]), w + " 주 · 번호")
    _need(s["body_sha256"] == sha(body_raw), w + " 본문 해시")
    t = when(s["at"])
    _need(t is not None and s["open_at"] == body["open_at"], w + " 시각")
    _need(t >= when(body["requested_at"]), w + " 확정 시각 < 요청 시각")  # type: ignore
    _need(s["kind"] == kind(body, t), w + " 구분")  # type: ignore[arg-type]
    return s


def parse_report(raw: bytes, last: dict[str, Any]) -> dict[str, Any]:
    w = f"{last['body']['week'][0]} 주 보고 연결"
    return within(w, _parse_report, raw, last)


def _parse_report(raw: bytes, last: dict[str, Any]) -> dict[str, Any]:
    w = f"{last['body']['week'][0]} 주 보고 연결"
    r = _obj(raw, REPORT_KEYS, SCHEMA["report"], w)
    _need(
        r["week"] == last["body"]["week"] and is_n(r["n"], last["n"]), w + " 주 · 번호"
    )
    _need(r["body_sha256"] == last["body_sha"], w + " 본문 해시")
    _need(r["seal_sha256"] == last["seal_sha"], w + " 확정 파일 해시")
    _need(isinstance(r["ref"], str) and 0 < len(r["ref"]) <= 500, w + " 참조")
    _need(
        r["kind"] in REPORT_KINDS and (r["at"] is None) == (r["kind"] == "none"),
        w + " 종류",
    )
    if r["at"] is not None:
        t, seal_at = when(r["at"]), when(last["seal"]["at"])
        _need(t is not None and t >= seal_at, w + " 보고 시각")  # type: ignore[operator]
    _need(r["kind"] != "tool_late" or r["ref"] == LATE_REF, w + " 도구 기록")
    return r


def view(root: Path, mon: date, ev: Any = None) -> dict[str, Any]:
    """한 주 기록을 엄격히 읽어 상태를 낸다(ev = (거래일, 시세) 지금 증거 · 실제 개장) · 모양이 틀리면 확인 필요."""
    try:
        return _view(root, mon, ev)
    except CheckRequired as e:  # 손상 문구에는 늘 그 주(자리 없는 하위 문구에 붙임)
        m = str(e)
        if mon.isoformat() in m:
            raise
        raise CheckRequired(f"{mon} 주: {m}") from None
    except Exception as e:  # noqa: BLE001
        # 기록에서 난 어떤 실패도 그 주만 손상(주 단위 격리)
        raise CheckRequired(f"{mon} 주 기록 모양 다름({type(e).__name__})") from None


def _view(root: Path, mon: date, ev: Any) -> dict[str, Any]:
    d = Path(root) / "weeks" / mon.isoformat()
    out: dict[str, Any] = {"monday": mon.isoformat(), "attempts": [], "report": None}
    if not present(d):
        return {**out, "state": "none", "last": None}
    names = entries(d, f"{mon} 주 폴더가 보통 폴더 아님")
    nums = sorted({int(m.group(1)) for m in map(NAME.fullmatch, names) if m})
    allowed = {f"{i}.json" for i in nums} | {f"{i}.seal.json" for i in nums}
    _need(set(names) <= allowed | {"report.json"}, f"{mon} 주 폴더에 모르는 파일")
    _need(nums == list(range(1, len(nums) + 1)), f"{mon} 주 시도 번호 끊김")
    for i in nums:
        raw = read_raw(d / f"{i}.json")
        body = parse_body(raw, mon, i)
        a = {"n": i, "body": body, "body_sha": sha(raw), "seal": None, "seal_sha": None}
        if present(d / f"{i}.seal.json"):
            sraw = read_raw(d / f"{i}.seal.json")
            a["seal"], a["seal_sha"] = parse_seal(sraw, raw, body), sha(sraw)
        out["attempts"].append(a)
    if not out["attempts"]:  # 폴더만 만들고 본문 전에 멈춘 경우 = 기록 없음
        _need(not names, f"{mon} 주 폴더에 본문 없이 다른 파일")
        return {**out, "state": "none", "last": None}
    for a, b in zip(out["attempts"], out["attempts"][1:]):
        p = b["body"]["prev"]
        _need(p is not None and p["sha256"] == a["body_sha"], f"{mon} 주 시도 사슬")
        nd = a["seal"] and a["body"]["status"] == "no_data"
        ok = (nd and p["why"] == WHY[0]) or (a["seal"] is None and p["why"] == WHY[1])
        _need(ok, f"{mon} 주 {a['n']}번 뒤에 새 시도가 올 수 없음")
    last = out["attempts"][-1]
    _need(out["attempts"][0]["body"]["prev"] is None, f"{mon} 주 1번 앞 시도")
    rp = d / "report.json"
    if present(rp):
        ok = last["seal"] and last["seal"]["kind"] == "before_open"
        _need(ok, f"{mon} 주 보고 대상 아님")
        rraw = read_raw(rp)
        out["report"], out["report_sha"] = parse_report(rraw, last), sha(rraw)
    op = opened(last["body"], ev) if last["body"]["status"] == "rebound" else None
    out["opened"] = None if op is None else iso(op)
    return {**out, "state": state(last, out["report"], op), "last": last}


def opened(body: dict[str, Any], ev: Any) -> datetime:
    """실제 개장 = 예정 · 지금 거래일 자료의 J 뒤 첫 거래일 · J 뒤 첫 시세 행 중 가장 이른 날 09:00 KST."""
    t = when(body["open_at"])
    if ev is None:  # 기록만으로 읽을 때(명령은 늘 증거를 줌)
        return t  # type: ignore[return-value]
    days, mk = ev
    first = [days.after(day(body["j"]), 1)[0][0]]
    first += [r[0] for r in mk.kospi + mk.etf if r[0] > body["j"]]
    return min(t, datetime.combine(day(min(first)), OPEN, KST))  # type: ignore


def state(last: dict, rep: Optional[dict], op: Optional[datetime]) -> str:
    if last["seal"] is None:
        return "interrupted"
    st, s = last["body"]["status"], last["seal"]
    if st != "rebound":
        return st
    if s["kind"] == "after_open" or when(s["at"]) >= op:  # type: ignore[operator]
        return "after_open"
    if rep is None:
        return "report_wait"
    if rep["kind"] == "none":
        return "unproven"
    ok = rep["kind"] == "chat" and when(rep["at"]) < op  # type: ignore[operator]
    return "forward" if ok else "after_open"  # 도구 기록 · 정각 · 뒤 = 개장 뒤 확인


def all_views(root: Path, ev: Any) -> list[dict[str, Any]]:
    """주마다 따로 읽는다 — 손상 한 주 = 그 주만 '확인 필요'(damaged · 사유)."""
    d = Path(root) / "weeks"
    if not present(d):
        return []
    out = []
    for name in entries(d, "weeks 가 보통 폴더 아님"):
        m = day(name)
        ok = m is not None and m.weekday() == 0 and m >= FIRST_WEEK
        _need(ok, f"weeks 에 모르는 자리: {name}")
        try:
            out.append(view(root, m, ev))  # type: ignore[arg-type]
        except CheckRequired as e:
            bad = {"monday": name, "state": "damaged", "error": str(e)}
            out.append({**bad, "last": None})
    return out


def first_case(views: list, mon: Optional[date] = None) -> Optional[dict[str, Any]]:
    """첫 전향 사례 — 그보다 앞 주(없으면 mon 앞 주)에 손상이 있으면 '첫 사례'를 정할 수 없음."""
    fwd = next((v for v in views if v["state"] == "forward"), None)
    edge = fwd["monday"] if fwd else (mon.isoformat() if mon else "9999-12-31")
    bad = [v["error"] for v in views if v["state"] == "damaged" and v["monday"] < edge]
    _need(not bad, f"앞 주 기록 손상({bad[:1]})")
    return fwd


# ── 쓰기(새 이름만 · 읽기와 같은 검사 뒤 · 한 실행만) ─────────────────────────


@contextmanager
def locked(root: Path, make: bool) -> Iterator[None]:
    """기록 폴더 잠금 — 쓰는 동안 다른 실행이 읽어 해시를 내거나 보고를 잇지 못하게(기다리지 않음)."""
    if make:
        Path(root).mkdir(parents=True, exist_ok=True)
    if not os.path.isdir(root):  # 기록 없음 · 잠글 것 없음
        yield
        return
    fd = os.open(root, os.O_RDONLY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise CheckRequired("다른 실행이 기록 폴더를 쓰는 중") from None
        yield
    finally:
        os.close(fd)  # 닫으면 잠금도 풀림


def write_new(path: Path, obj: dict[str, Any], check: Callable[[bytes], Any]) -> str:
    raw = dumps(obj)
    check(raw)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    with os.fdopen(fd, "wb") as fh:
        fh.write(raw)
        fh.flush()
        os.fsync(fh.fileno())
    dfd = os.open(path.parent, os.O_RDONLY)  # 이름까지 디스크에
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)
    return sha(raw)


def _seal(
    root: Path, mon: date, body: dict, braw: bytes, now: Callable, ev: Any
) -> None:
    """확정 파일(본문이 이름을 얻은 뒤 잰 시각) → 다 쓴 뒤 다시 잰 시각이 실제 개장 정각 · 뒤면 도구 기록.

    새 시도 · 중단 재시도 모두 이 함수 · 잠금 안. 다 쓴 뒤 시각 < 개장이면 남기지 않고 대화 보고가 정한다.
    """
    at = now()
    s = {"schema": SCHEMA["seal"], "week": body["week"], "n": body["n"], "at": iso(at)}
    s.update(body_sha256=sha(braw), open_at=body["open_at"], kind=kind(body, at))
    p = Path(root) / "weeks" / mon.isoformat() / f"{body['n']}.seal.json"
    write_new(p, s, lambda raw: parse_seal(raw, braw, body))
    done = now()  # 두 파일 내용 · 이름을 디스크에 다 쓴 뒤
    if s["kind"] == "before_open" and when(iso(done)) >= opened(body, ev):
        _report(root, mon, view(root, mon)["last"], done, "tool_late", LATE_REF)


def _report(root: Path, mon: date, last: dict, at: Any, kind: str, ref: str) -> None:
    r = {"schema": SCHEMA["report"], "week": last["body"]["week"], "n": last["n"]}
    r.update(body_sha256=last["body_sha"], seal_sha256=last["seal_sha"], ref=ref)
    r.update(at=None if at is None else iso(at), kind=kind)
    p = Path(root) / "weeks" / mon.isoformat() / "report.json"
    write_new(p, r, lambda raw: parse_report(raw, last))
