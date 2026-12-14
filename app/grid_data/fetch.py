"""POC8-03 — 조회 계획 고정 · 키움 일봉 · 1분봉 연속조회 · 원자료 기록(PLAN V1 §4 · 판정 §3).

- `make_plan`: POC8-01 공식 294주(`rows.json` 고정 해시) · 봉인 KRX 달력으로 조회 대상 · 상한을 조회 전에 고정.
- `run_fetch`: 키움 토큰(`au10001`) 한 세션 1회 · `ka11081`(일봉) · `ka11080`(1분봉) · 원주가(0) · 069500 만
  (사건 확인용 수정주가(1) 일봉은 원주가 응답에 수정구분자가 하나도 없을 때만). 요청 묶음은 `specs(plan)` 한 곳.
- 막는 곳 `Wire._guard`: 묶음 상한(앞 세션 사용량 · 재시도 포함) → 같은 공급자 1초 간격 대기(앞 세션 마지막
  요청부터) → 보내기 직전 전체 경과 60분 · 연구 폴더 합계 · 시간대(응답 대기 여유까지). 연결 · 시간 초과 · 5xx 만
  1회 재시도 · 호출 제한 · 인증 거절 = 키움 중단 · 연속 요청 실패 3회 = 중단. 공개 자료도 `public_halt` 로 같게.
- 연구 폴더 합계 `room`: 모든 쓰기가 쓰기 직전에 폴더 전체를 다시 잰다(1MiB = 조회 마감 기록 자리).
- 원자료: 요청마다 한 줄(fsync) · IP 꼴 글자는 가림 · 키 · 토큰 값 없음 · 폴더 상한에 걸린 응답은 표시 줄(`dropped`).
  토큰 줄 = HTTP 상태 · 응답 코드 · 발급 꼴(`issued`)만 · 토큰 단계 판정은 이 줄 값만 · 세션 토큰은 만료 시계 안 봄.
- 기록 증명은 `scripts/run_grid_data.py::audit` — 기록 응답을 이 `run_fetch` 에 다시 넣어 쓸 줄 = 기록 줄인지 본다.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

import requests

from app import kiwoom_investor_flow as KW
from app.krx_sealed_reader import DEFAULT_SEALED_DB, readonly_uri
from app.market_history import normalize as N

KST = timezone(timedelta(hours=9))
REPO = Path(__file__).resolve().parents[2]
ROOT = REPO / "state" / "ml" / "research" / "poc8_03"
LOCK_DIR = REPO / "state/ml/research/poc8_01/locks/20261209T071329Z_785e87a0"
ROWS_PATH = LOCK_DIR / "run" / "rows.json"
ROWS_SHA = "8ff6f75991eb25c2f5b35138b3f0ca668558d247aff9c34df7684535acfc6a80"
MARKET_ROWS = (
    "market_rows.json",
    "a82791cc2cc5b76e710062072cb9cf5021767af2c9d20b9ac5b6424a1238f050",
)
PRICE_BASIS = (
    "evidence_root/state/ml/research/poc7_16/price_basis.json",
    "7b383c18d99f2c6df184c2df96431cc04779eaf291fb200f4514e2652146e00d",
)
SEALED_VERSION = "krx_etf_universe_v1"
SEALED_KEYS = ("file_sha256", "content_sha256", "member_dates", "first_date")
SEALED_KEYS += ("last_date",)
TICKER = "069500"
CHART_PATH = "/api/dostk/chart"
DAILY_TR, MINUTE_TR = "ka11081", "ka11080"
RAW, ADJ = "0", "1"
LIST_KEYS = ("result_list", "stk_dt_pole_chart_qry", "stk_min_pole_chart_qry")
RANGE = ("2021-01-01", "2026-09-21")
DAILY_BASE, DAILY_STOP = "2026-12-04", "2021-01-01"
DAILY_PROBES = ("2021-02-05", "2024-04-12", "2026-03-20", "2026-08-21")
RECENT = ("2026-10-28", "2026-10-29", "2026-11-23", "2026-11-24", "2026-12-04")
MINUTE_PROBES = ("2021-02-08", "2024-04-15", "2026-03-23", "2026-08-24") + RECENT
CAPS = dict(token=1, daily_probe=4, daily_range=40, minute_probe=27, minute_box=600)
CAPS.update(samsung=3, kind=20)
PROBE_PAGES = 3
GAP_S, SESSION_S, MAX_BYTES, MAX_FAILS = 1.0, 3600.0, 256 * 1024**2, 3
# 조회 마감 기록(표시 줄 · fetch.json · 공개 자료 줄) 자리 — 다른 쓰기는 이만큼 남긴다
RESERVE = 1024**2
# 보낸 뒤 응답 대기 — 이만큼도 허용 범위여야 보낸다
SEND_MARGIN_S = 2 * KW.REQUEST_TIMEOUT_S
PUBLIC_TIMEOUT_S = 30
APPROVED_PLAN_SHA = "52ef54d3cdc107fdfb518329df3dba38ccaa58fa7b88d23aef771613f116f40f"
EXPECTED = {"weeks": 294, "box_days": 337, "clusters": 26}
EXPECTED["regimes"] = {"rebound": 25, "up": 102, "box": 37, "defer": 130}
PUBLIC_HOSTS = dict(samsung=("www.samsungfund.com", "m.samsungfund.com"))
PUBLIC_HOSTS["kind"] = ("kind.krx.co.kr",)
CODE_FILES = ("app/grid_data/fetch.py", "app/grid_data/build.py")
CODE_FILES += ("app/grid_data/verify.py", "scripts/run_grid_data.py")
RETRO = "이번 회고 확보 자료 · 당시 수신본 아님"
_RETRYABLE = (requests.ConnectionError, requests.Timeout)
_RETRYABLE += (requests.exceptions.ChunkedEncodingError,)
_DROP = ("body", "return_code", "msg_code")  # 폴더 상한 표시 줄에서 빼는 칸
_STAMP = {"day": (8, "%Y%m%d"), "min": (14, "%Y%m%d%H%M%S")}
_DIGITS = re.compile(r"[0-9]+")


class CheckRequired(RuntimeError):
    """입력 · 계획 · 원자료 확인 실패(종료 코드 2)."""


class Stop(Exception):
    """조회 중단 — scope = kiwoom(공급자) · session(세션 전체) · bucket(그 상한만)."""

    def __init__(self, scope: str, reason: str):
        super().__init__(reason)
        self.scope, self.reason = scope, reason


def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def iso(yyyymmdd: str) -> str:
    return f"{yyyymmdd[:4]}-{yyyymmdd[4:6]}-{yyyymmdd[6:8]}"


def compact(day: str) -> str:
    return day.replace("-", "")


def stamp(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def now_utc() -> str:
    return stamp(datetime.now(timezone.utc))


def jline(obj: dict) -> bytes:
    """기록 줄 한 개(원자료 · 공개 자료 공용 형식)."""
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True) + "\n").encode()


def used_bytes(root: Path) -> int:
    """연구 폴더 전체 파일 크기 합(링크는 따라가지 않는다 · 폴더가 없으면 0)."""
    walk = os.walk(root)
    return sum(os.lstat(os.path.join(d, f)).st_size for d, _, fs in walk for f in fs)


def room(root: Path, add: int, reserve: Optional[int] = None) -> Optional[str]:
    """add 바이트를 더 써도 (남길 자리까지) 연구 폴더 합계 상한 안인지 — 아니면 사유."""
    used, keep = used_bytes(root), RESERVE if reserve is None else reserve
    if used + add + keep <= MAX_BYTES:
        return None
    return (
        f"연구 폴더 합계 {MAX_BYTES}바이트 상한(지금 {used} · 더할 {add} · 남길 {keep})"
    )


def pinned(path: Path, sha: str) -> bytes:
    """한 번 읽은 바이트로 해시를 확인한다(다르면 멈춤)."""
    data = Path(path).read_bytes()
    if sha_bytes(data) != sha:
        raise CheckRequired(f"입력 해시 불일치: {path}")
    return data


def code_hashes() -> dict[str, str]:
    return {f: sha_bytes((REPO / f).read_bytes()) for f in CODE_FILES}


def load_krx(db_path: Path = DEFAULT_SEALED_DB) -> tuple[list[str], dict[str, dict]]:
    """봉인 KRX 달력(member 날짜)과 069500 원 행(`row_json` 그대로 · ISO 날짜 키)."""
    con = sqlite3.connect(readonly_uri(Path(db_path)), uri=True)
    try:
        q = "SELECT bas_dd FROM krx_dataset_member WHERE version_id = ? ORDER BY 1"
        cal = [iso(b) for (b,) in con.execute(q, (SEALED_VERSION,))]
        rows: dict[str, dict] = {}
        for b, j in con.execute(
            "SELECT r.bas_dd, r.row_json FROM krx_etf_daily_raw r JOIN "
            "krx_dataset_member m ON m.response_id = r.response_id AND "
            "m.version_id = ? WHERE r.isu_cd = ? ORDER BY r.bas_dd",
            (SEALED_VERSION, TICKER),
        ):
            if iso(b) in rows:
                raise CheckRequired(f"봉인 069500 같은 날짜 두 행: {b}")
            rows[iso(b)] = json.loads(j)
    finally:
        con.close()
    return cal, rows


def clusters(days: list[str], cal: list[str]) -> list[list[str]]:
    pos = {d: i for i, d in enumerate(cal)}
    out: list[list[str]] = []
    for d in sorted(days):
        if out and pos[d] == pos[out[-1][-1]] + 1:
            out[-1].append(d)
        else:
            out.append([d])
    return out


def make_plan(rows_bytes: bytes, cal: list[str], sealed: dict) -> dict:
    """조회 전 고정 계획 — 분모 · 평가일 · 박스 덩어리 · 확인일 · 상한."""
    weeks = []
    pos = {d: i for i, d in enumerate(cal)}
    for r in json.loads(rows_bytes)["rows"]:
        j, days = r["j"], list(r["px"]["days"])
        a = pos.get(j, -99) + 1
        b = a + 10
        if j not in pos or cal[a:b] != days:
            raise CheckRequired(f"{j} 평가일이 봉인 달력의 다음 10거래일과 다름")
        weeks.append({"j": j, "regime": r["regime"], "days": days})
    regimes: dict[str, int] = {}
    for w in weeks:
        regimes[w["regime"]] = regimes.get(w["regime"], 0) + 1
    box = sorted({d for w in weeks if w["regime"] == "box" for d in w["days"]})
    runs = clusters(box, cal)
    got = dict(weeks=len(weeks), regimes=regimes, box_days=len(box), clusters=len(runs))
    if got != EXPECTED:
        raise CheckRequired(f"분모가 PLAN 과 다름: {got}")
    for d in DAILY_PROBES + MINUTE_PROBES[:4]:
        if d not in pos:
            raise CheckRequired(f"확인일이 봉인 거래일이 아님: {d}")
    return {
        "schema": "poc8_03_plan_v1",
        "created_at": now_utc(),
        "ticker": TICKER,
        "inputs": {
            "rows": {"path": str(ROWS_PATH.relative_to(REPO)), "sha256": ROWS_SHA},
            "market_rows": {"path": MARKET_ROWS[0], "sha256": MARKET_ROWS[1]},
            "price_basis": {"path": PRICE_BASIS[0], "sha256": PRICE_BASIS[1]},
            "sealed": {k: sealed[k] for k in SEALED_KEYS},
        },
        "range": list(RANGE),
        "weeks": weeks,
        "box": {
            "days": box,
            "clusters": [{"first": c[0], "last": c[-1], "n": len(c)} for c in runs],
        },
        "daily": {"probes": list(DAILY_PROBES), "base": DAILY_BASE, "stop": DAILY_STOP},
        "minute": {"probes": list(MINUTE_PROBES), "probe_pages": PROBE_PAGES},
        "recent": list(RECENT),
        "caps": dict(CAPS),
        "limits": {"gap_s": GAP_S, "session_s": SESSION_S, "max_bytes": MAX_BYTES},
        "code": code_hashes(),
    }


def allowed_span(start: datetime, span_s: float) -> Optional[str]:
    """보내는 순간과 그 뒤 span_s 초 모두 허용 시간대인지(금지 구간은 60분 이상이라 양 끝만 보면 된다)."""
    return allowed_now(start) or allowed_now(start + timedelta(seconds=span_s))


def allowed_now(now: datetime) -> Optional[str]:
    """실행 시각 거절 사유(없으면 None) — 09:30 ~ 10:30 KST 금지 · 평일은 15:45 뒤 · 08:00 전만."""
    k = now.astimezone(KST)
    hm = k.hour * 60 + k.minute
    if 9 * 60 + 30 <= hm < 10 * 60 + 30:
        return "09:30 ~ 10:30 KST(OCI 일일 수집 시간대)"
    if k.weekday() < 5 and 8 * 60 <= hm < 15 * 60 + 45:
        return "평일 08:00 ~ 15:45 KST(장중 · 장 전후)"
    return None


def _header(r, name: str) -> Optional[str]:
    for k, v in (getattr(r, "headers", None) or {}).items():
        if str(k).lower() == name:
            return str(v)
    return None


class Wire:
    """`KiwoomClient` 에 넣는 전송 — 상한 · 간격 · 재시도 · 중단 · 원자료 줄 기록."""

    def __init__(self, raw_path, *, root, prior=None, post=None, after=None, **timing):
        self.path, self.root, self._post = raw_path, Path(root), post
        self.prior = {k: (prior or {}).get(k, 0) for k in CAPS if k != "token"}
        self.sleep = timing.get("sleep") or time.sleep
        self.mono = timing.get("mono") or time.monotonic
        self.clock = timing.get("clock") or (lambda: datetime.now(timezone.utc))
        self.t0, self.w0 = self.mono(), time.time()
        self.counts = {k: 0 for k in CAPS}
        self.bytes = self.seq = self.fails = 0
        # (단조 시각, 보낸 벽시계 시각) — 앞 세션 마지막 요청(after)은 벽시계로만 잰다
        self.last: Optional[tuple] = None if after is None else (float("-inf"), after)
        self.tag: dict = {}
        self.cont: Optional[str] = None
        self.next_key: Optional[str] = None

    def elapsed(self) -> float:
        return max(self.mono() - self.t0, time.time() - self.w0)

    def _guard(self, bucket: str) -> str:
        """상한(앞 세션 포함) → 간격 대기(단조 · 벽시계 둘 다) → 보내기 직전 경과 · 폴더 합계 · 시각.

        대기 중에 넘은 상한도 여기서 막는다. 보낸 시각(원자료 `requested_at`)을 돌려준다."""
        if self.counts[bucket] + self.prior.get(bucket, 0) >= CAPS[bucket]:
            scope = "kiwoom" if bucket == "token" else "bucket"
            raise Stop(scope, f"{bucket} 상한 {CAPS[bucket]}회(앞 세션 포함)")
        if self.last is not None:
            gone = (self.clock() - self.last[1]).total_seconds()
            wait = GAP_S - min(self.mono() - self.last[0], gone)
            if wait > 0:
                self.sleep(wait)
        if self.elapsed() + SEND_MARGIN_S > SESSION_S:
            raise Stop(
                "session", f"전체 경과 {int(SESSION_S)}초 상한(응답 대기 여유 포함)"
            )
        full = room(self.root, 0)
        if full:
            raise Stop("session", full)
        at = self.clock()
        why = allowed_span(at, SEND_MARGIN_S)
        if why:
            raise Stop("session", f"실행 시각 벗어남({why})")
        self.counts[bucket] += 1
        self.last = (self.mono(), at)
        return stamp(at)

    def _write(self, line: dict) -> None:
        """쓰기 직전 폴더 합계 — 넘으면 본문 · 응답 코드를 뺀 표시 줄만(남긴 자리 안) 쓰고 세션 중단."""
        data = jline(line)
        full = room(self.root, len(data))
        if full:
            mark = {k: v for k, v in line.items() if k not in _DROP}
            data = jline({**mark, "dropped": full})
            if room(self.root, len(data), 0):
                raise Stop("session", f"{full} · 표시 줄도 못 씀")
        with open(self.path, "ab") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        self.bytes += len(data)
        if full:
            raise Stop("session", full)

    def _send(self, url, json, headers, timeout):
        return (self._post or KW._default_post)(
            url, json=json, headers=headers, timeout=timeout
        )

    def __call__(self, url, json=None, headers=None, timeout=None):
        if url.endswith(KW.TOKEN_PATH):
            return self._token(url, json, headers, timeout)
        return self._data(url, json, headers or {}, timeout)

    def _token(self, url, payload, headers, timeout):
        line = {"kind": "token", "requested_at": self._guard("token")}
        try:
            r = self._send(url, payload, headers, timeout)
        except requests.RequestException as e:
            line.update(error=type(e).__name__, received_at=stamp(self.clock()))
            self._write(line)
            raise Stop("kiwoom", f"토큰 요청 통신 오류({type(e).__name__})") from e
        try:
            parsed = r.json()
        except ValueError:
            parsed = None
        d = parsed if isinstance(parsed, dict) else {}
        line.update(
            http_status=r.status_code,
            return_code=d.get("return_code"),
            msg_code=N.message_code(parsed),
            issued=issued(d),
            received_at=stamp(self.clock()),
        )
        self._write(line)
        # 토큰 단계 판정 = 방금 쓴 줄 값만(다시 넣기도 같은 값으로 같은 판정)
        if (line["http_status"], line["return_code"], line["issued"]) != (200, 0, True):
            raise Stop("kiwoom", "토큰 거절(응답 코드는 원자료 토큰 줄)")
        return r

    def _data(self, url, payload, headers, timeout):
        bucket = self.tag["bucket"]
        self.cont = self.next_key = None
        for attempt in (1, 2):
            at = self._guard(bucket)
            self.seq += 1
            line: dict[str, Any] = {
                "kind": "data",
                "seq": self.seq,
                **self.tag,
                "attempt": attempt,
                "api_id": headers.get("api-id"),
                "params": dict(payload or {}),
                "sent_cont_yn": headers.get("cont-yn"),
                "sent_next_key": headers.get("next-key"),
                "requested_at": at,
            }
            try:
                r = self._send(url, payload, headers, timeout)
            except requests.RequestException as e:
                line.update(error=type(e).__name__, received_at=stamp(self.clock()))
                self._write(line)
                if attempt == 1 and isinstance(e, _RETRYABLE):
                    continue
                return self._failed()
            body = N.redact(getattr(r, "text", "") or "")
            try:
                parsed = json.loads(body)
            except ValueError:
                parsed = None
            code = parsed.get("return_code") if isinstance(parsed, dict) else None
            msg = N.message_code(parsed)
            line.update(
                received_at=stamp(self.clock()),
                http_status=r.status_code,
                return_code=code,
                msg_code=msg,
                cont_yn=_header(r, "cont-yn"),
                next_key=_header(r, "next-key"),
                body_sha256=sha_bytes(body.encode("utf-8")),
                body=body,
            )
            self._write(line)
            self.cont, self.next_key = line["cont_yn"], line["next_key"]
            kind, st = N.code_kind(code, msg), r.status_code
            why = "호출 제한" if st == 429 or kind == "호출 제한 응답" else None
            if why or st in (401, 403) or kind == "인증 거절":
                why = why or "인증 거절"
                raise Stop("kiwoom", f"{why}(HTTP {st} · {code} · {msg})")
            if attempt == 1 and r.status_code >= 500:
                continue
            if r.status_code != 200 or code != 0:
                return self._failed()
            self.fails = 0
            return parsed
        return self._failed()

    def _failed(self) -> None:
        self.fails += 1
        if self.fails >= MAX_FAILS:
            raise Stop("kiwoom", f"연속 요청 실패 {MAX_FAILS}회")
        return None


def issued(d: dict) -> bool:
    """발급 꼴 = 기존 클라이언트가 받는 꼴 그대로(토큰 값 있음 · 만료 값이 그 시각 꼴로 읽힘)."""
    try:
        datetime.strptime(str(d.get("expires_dt")), _STAMP["min"][1])
    except ValueError:
        return False
    return bool(d.get("token"))


class ChartClient(KW.KiwoomClient):
    """기존 승인 토큰 클라이언트 상속 — 차트 TR 읽기만(주문 · 계좌 · 잔고 없음)."""

    def _token_value(self) -> str:
        """세션 토큰 1개 — 만료 시계를 다시 보지 않는다(만료되면 키움 인증 거절 응답 = 기록 · 중단)."""
        return self._token or super()._token_value()

    def ensure_token(self) -> None:
        self._token_value()

    def chart(self, api_id: str, body: dict, next_key: Optional[str] = None):
        headers = {
            "Content-Type": "application/json;charset=UTF-8",
            "authorization": f"Bearer {self._token_value()}",
            "api-id": api_id,
        }
        if next_key:
            headers.update({"cont-yn": "Y", "next-key": next_key})
        url = KW.HOST + CHART_PATH
        return self._post(url, json=body, headers=headers, timeout=KW.REQUEST_TIMEOUT_S)


def rows_of(parsed: Any) -> Optional[list]:
    """응답의 차트 목록 — 알려진 목록 이름이 정확히 하나일 때만(아니면 None = 형식 미확인)."""
    if not isinstance(parsed, dict):
        return None
    found = [parsed[k] for k in LIST_KEYS if isinstance(parsed.get(k), list)]
    return found[0] if len(found) == 1 else None


def stamp_of(row: Any, unit: str) -> Optional[str]:
    """날짜 · 봉 시각 — ASCII 숫자 · 실제 있는 날짜 · 시각만(1분봉은 초 00). 아니면 None = 형식 미확인."""
    raw = (
        row.get("dt" if unit == "day" else "cntr_tm") if isinstance(row, dict) else None
    )
    s = raw.strip() if isinstance(raw, str) else ""
    size, fmt = _STAMP[unit]
    if len(s) != size or not _DIGITS.fullmatch(s) or unit == "min" and s[12:] != "00":
        return None
    try:
        datetime.strptime(s, fmt)
    except ValueError:
        return None
    return s


def page_chain(client, wire, *, bucket, chain, api_id, body, unit, stop, pages=None):
    """연속조회 한 묶음 — 첫 응답 날짜 확인 · 시각 역전 · 그 날짜 앞까지 내려가면 완료."""
    out = {"chain": chain, "bucket": bucket, "requests": 0, "pages": 0, "flagged": 0}
    out.update(base=iso(body["base_dt"]), stop=stop, upd=body.get("upd_stkpc_tp"))
    key, low_prev = None, None
    while True:
        wire.tag = {"bucket": bucket, "chain": chain, "page": out["pages"]}
        before = wire.seq
        try:
            parsed = client.chart(api_id, body, key)
        finally:
            out["requests"] += wire.seq - before
        if parsed is None:
            return {**out, "outcome": "요청 실패"}
        rows = rows_of(parsed)
        stamps = [stamp_of(x, unit) for x in rows or []]
        if rows is None or None in stamps:
            return {**out, "outcome": "형식 미확인"}
        if not rows:
            return {**out, "outcome": "빈 응답"}
        top, low = max(stamps), min(stamps)
        if parsed.get("stk_cd") not in (None, "", TICKER):
            return {**out, "outcome": "종목 불일치"}
        if out["pages"] == 0 and top[:8] != body["base_dt"]:
            return {**out, "outcome": "날짜 불일치", "top": top}
        if low_prev is not None and top >= low_prev:
            return {**out, "outcome": "페이지 순서 이상"}
        out["pages"] += 1
        out["flagged"] += sum(
            1 for x in rows if str(x.get("upd_stkpc_tp") or "").strip()
        )
        out.setdefault("first", top)
        out["last"], low_prev = low, low
        if iso(low[:8]) < stop:
            return {**out, "outcome": "완료"}
        if wire.cont != "Y" or not wire.next_key:
            return {**out, "outcome": "공급자 끝"}
        if pages is not None and out["pages"] >= pages:
            return {**out, "outcome": "페이지 상한"}
        key = wire.next_key


def _spec(chain, bucket, day, upd, stop, minute=False, pages=None) -> dict:
    body = {"stk_cd": TICKER, "base_dt": compact(day), "upd_stkpc_tp": upd}
    if minute:
        body["tic_scope"] = "1"
    api_id, unit = (MINUTE_TR, "min") if minute else (DAILY_TR, "day")
    spec = dict(chain=chain, bucket=bucket, api_id=api_id, body=body, unit=unit)
    return {**spec, "stop": stop, "pages": pages}


def specs(plan: dict) -> dict[str, dict]:
    """계획에서 나오는 요청 묶음 전부(조회 순서 · dr-adj 는 조건부)."""
    d, m, box = plan["daily"], plan["minute"], plan["box"]["clusters"]
    out = [_spec(f"dp-{x}", "daily_probe", x, RAW, x, pages=1) for x in d["probes"]]
    for name, upd in (("dr-raw", RAW), ("dr-adj", ADJ)):
        out.append(_spec(name, "daily_range", d["base"], upd, d["stop"]))
    n = m["probe_pages"]
    for x in m["probes"]:
        out.append(_spec(f"mp-{x}", "minute_probe", x, RAW, x, minute=True, pages=n))
    for c in reversed(box):
        out.append(
            _spec(f"mb-{c['last']}", "minute_box", c["last"], RAW, c["first"], 1)
        )
    return {s["chain"]: s for s in out}


def run_fetch(plan: dict, client, wire: Wire) -> dict:
    """확인일 → 일봉 전 범위(필요하면 사건 확인용 수정주가) → 분봉 확인일 → 박스 덩어리(최근부터)."""
    steps, stops, dead = [], [], []  # type: list[dict], list[dict], list[str]

    def halt(where: str, scope: str, reason: str) -> None:
        stops.append({"at": where, "scope": scope, "reason": reason})
        if scope != "bucket":
            dead.append(reason)

    def go(spec: dict):
        brief = {"chain": spec["chain"], "bucket": spec["bucket"]}
        if dead:
            steps.append({**brief, "outcome": "미요청(중단 뒤)"})
            return None
        try:
            res = page_chain(client, wire, **spec)
        except Stop as e:
            halt(spec["chain"], e.scope, e.reason)
            res = {**brief, "outcome": f"중단({e.reason})"}
        steps.append(res)
        return res

    try:
        client.ensure_token()
    except Stop as e:
        halt("token", e.scope, e.reason)
    raw_range = None
    for name, spec in specs(plan).items():
        if name == "dr-adj" and not (
            raw_range and raw_range.get("pages") and not raw_range.get("flagged")
        ):
            continue
        res = go(spec)
        raw_range = res if name == "dr-raw" else raw_range
    return {"steps": steps, "stops": stops}


def public_halt(rows: list, purpose: str) -> Optional[str]:
    """그 공급자(purpose) 앞 기록(시각 순)으로 더 받지 않을 사유 — 호출 제한 · 인증 거절 응답 · 끝에서 연속 실패 3회."""
    rows = [x for x in rows if x.get("purpose") == purpose]
    if any(x.get("http_status") in (401, 403, 429) for x in rows):
        return "호출 제한 · 인증 거절 응답 뒤"
    tail = 0
    for x in rows:
        tail = 0 if "error" not in x and x.get("http_status") == 200 else tail + 1
    return f"연속 요청 실패 {MAX_FAILS}회 뒤" if tail >= MAX_FAILS else None


def fetch_public(folder, purpose, url, *, approved, get=None, clock=None, sleep=None):
    """(조건부) 운용사 분배금 목록 · KIND 공시 한 건 — 주소 · 승인 · 상한(누적) · 중단 · 간격 · 시각 · 폴더 합계."""
    host = urlparse(url).hostname or ""
    if purpose not in PUBLIC_HOSTS or host not in PUBLIC_HOSTS[purpose]:
        raise CheckRequired(f"허용되지 않은 주소 · 목적: {purpose} · {host}")
    if not str(approved).strip():
        raise CheckRequired("사용자 승인 문장이 비었음")
    root, log, now = folder.parent, folder / "public.jsonl", clock or datetime.now
    logs = {
        q: [json.loads(x) for x in q.read_text("utf-8").splitlines() if x]
        for q in root.glob("fetch_*/public.jsonl")
    }
    seen = [x for v in logs.values() for x in v]
    seen.sort(key=lambda x: x["requested_at"])
    if sum(x["purpose"] == purpose for x in seen) >= CAPS[purpose]:
        raise CheckRequired(f"{purpose} 상한 {CAPS[purpose]}회(세션 누적)")
    why = public_halt(seen, purpose)
    if why:
        raise CheckRequired(f"{purpose} 더 받지 않음({why})")
    if seen:
        last_at = datetime.strptime(seen[-1]["requested_at"], "%Y-%m-%dT%H:%M:%S.%fZ")
        gone = now(timezone.utc) - last_at.replace(tzinfo=timezone.utc)
        if GAP_S - gone.total_seconds() > 0:
            (sleep or time.sleep)(GAP_S - gone.total_seconds())
    full, at = room(root, 0), now(timezone.utc)
    why = full or allowed_span(at, 2 * PUBLIC_TIMEOUT_S)
    if why:
        raise CheckRequired(f"지금은 받지 않음: {why}")
    n = len(logs.get(log, [])) + 1
    line: dict[str, Any] = dict(seq=n, purpose=purpose, url=url, approved=approved)
    line["requested_at"] = stamp(at)
    try:
        r = (get or requests.get)(url, timeout=PUBLIC_TIMEOUT_S, allow_redirects=False)
    except requests.RequestException as e:
        line.update(error=type(e).__name__)
    else:
        line.update(http_status=r.status_code, content_type=_header(r, "content-type"))
        line.update(bytes=len(r.content), sha256=sha_bytes(r.content))
        full = room(root, len(r.content))
        if full:
            line["dropped"] = f"원본 안 씀({full})"
        else:
            rel = f"public/{n:02d}_{purpose}.bin"
            (folder / "public").mkdir(exist_ok=True)
            (folder / rel).write_bytes(r.content)
            line["file"] = rel
    line["received_at"] = stamp(now(timezone.utc))
    data = jline(line)
    if room(root, len(data), 0):
        raise CheckRequired("공개 자료 기록 줄도 못 씀(연구 폴더 합계 상한)")
    with open(log, "ab") as fh:
        fh.write(data)
    halt = public_halt(seen + [line], purpose)
    ok = line.get("file") and line.get("http_status") == 200  # 429 · 5xx 보관 ≠ 받음
    status = "SAVED" if ok else "STOPPED" if halt else "FAILED"
    return {"status": status, **line, "halt": halt}


def new_id(now: Optional[datetime] = None) -> str:
    t = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    return f"{t:%Y%m%dT%H%M%SZ}_{secrets.token_hex(4)}"
