"""POC8-09 — 일일 수집의 가격 근거 단계: KODEX 200 키움 원가격 일봉 → 근거 이력(PLAN §2 ~ §4).

기존 08:35 · 09:40 `collect-daily` 안에서 다른 자료와 떼어 돈다. 이 단계의 실패는 묶음 전체 상태 · 수급 · 시세 수집을
바꾸지 않고, 다른 자료의 실패도 이 단계를 멈추지 않는다.

- 대상일 = 직전 거래일(공통 거래일 규칙). 아침에 받으므로 오늘 장중 값은 요청에 들어가지 않는다.
- 이미 받은 날짜는 다시 조회하지 않는다. 거래소 공식 종가는 OCI 표(08:10 · 09:20 배치)를 읽기만 한다.
- 공식 종가 · 공시는 키움 조회보다 먼저 이력에 담는다 — 키움 값을 한 번도 받지 못했어도 기기의 직접 확인과 대조된다.
- 하루 상한(토큰 2 · 일봉 4)은 그날 발행된 묶음의 조회 기록으로 센다. 인증 · 거절은 다시 시도하지 않는다.
- 판정(정상 · 분배락 · 보류)은 여기서 적지 않는다 — 받는 기기가 원문 값으로 다시 정한다(`app/grid_price/judge.py`).
"""

from __future__ import annotations

import logging
import re
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence

import requests

from app.config import optional_env
from app.grid_price import judge, ledger
from app.grid_price.notices import NOTICES
from app.kiwoom_investor_flow import (
    DAILY_API,
    RAW_PRICE,
    KiwoomAuthError,
    KiwoomClient,
    KiwoomFlowError,
)
from app.market_briefing.calendar import check_trading_day, parse_date
from app.market_briefing.krx_store import PRICE_BASIS, SOURCE, TABLE
from app.ml_evidence import store
from app.trading_day_lag import expected_previous_trading_day

logger = logging.getLogger(__name__)

OK, PARTIAL, FAILED, SKIPPED = "OK", "PARTIAL", "FAILED", "SKIPPED_NO_NEW"
TOKEN_CAP, CHART_CAP = 2, 4  # 하루(KST) 상한 — 복구 회차 포함
TRIES = 2  # 한 회차의 일봉 조회(연결 오류일 때만 한 번 더)
LOOKS_PER_TARGET = 2  # 같은 대상일에서 빠진 날을 채우려고 받는 응답 수
RETRY_GAP_S = 2.0
SEMANTICS = (
    "키움 ka11081 원주가 일봉(수정주가 옵션 0) · 받은 글자 그대로 · 거래소 공식 종가는 대조용 · "
    "판정은 받는 기기가 다시 계산"
)
_ADDR = re.compile(
    r"[0-9]{1,3}(?:\.[0-9]{1,3}){3}|(?:[0-9A-Fa-f]{0,4}:){2,7}[0-9A-Fa-f]{0,4}"
)


def safe_text(text: object) -> str:
    """남길 사유 — 접속 주소로 보이는 글자를 가리고 짧게."""
    return _ADDR.sub("(주소 가림)", str(text))[:160]


def _section() -> dict[str, Any]:
    return {
        "status": FAILED,
        "reason": None,
        "target_day": None,
        "ledger": None,
        "ledger_changed": False,
        "response": None,
        "observed_at": None,
        "calls": {"token": 0, "chart": 0},
        "missing_days": [],
        "days": 0,
        "official_days": 0,
        "official_note": None,
        "official_odd": [],
        "semantics": SEMANTICS,
    }


def trading_days(first: str, last: str, calendar_dir: Optional[Path]) -> list[str]:
    out, d, end = [], date.fromisoformat(first), date.fromisoformat(last)
    while d <= end:
        if check_trading_day(d.isoformat(), directory=calendar_dir).ok:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def official_closes(
    db_path: Path, last: str
) -> tuple[dict[str, dict[str, Any]], Optional[str], list[str]]:
    """거래소 공식 종가(읽기만) — 약속한 출처 · 무조정 · 양의 정수 원만. 표를 못 읽으면 사유(실패로 보지 않음)와 뺀 날짜."""
    if not db_path.exists():
        return {}, "시장 DB 없음", []
    try:
        uri = f"file:{db_path.resolve()}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as con:
            rows = con.execute(
                f"SELECT date, close, source, price_basis, collected_at FROM {TABLE} "
                "WHERE ticker=? AND date>=? AND date<=? ORDER BY date",
                (ledger.TICKER, ledger.FROM, last),
            ).fetchall()
    except sqlite3.Error as e:
        return {}, f"공식 종가 표를 읽지 못함({type(e).__name__})", []
    out: dict[str, dict[str, Any]] = {}
    odd: list[str] = []
    for d, close, source, basis, at in rows:
        ok = (
            parse_date(d) is not None
            and isinstance(close, (int, float))
            and close > 0
            and float(close).is_integer()
            and (source, basis) == (SOURCE, PRICE_BASIS)
        )
        if not ok:
            odd.append(str(d))
            continue
        out[d] = {
            "close": int(close),
            "source": source,
            "price_basis": basis,
            "collected_at": str(at),
        }
    return out, (f"약속과 다른 공식 종가 행 {len(odd)}개를 뺌" if odd else None), odd


def read_rows(body: Mapping[str, Any], target: str) -> dict[str, list[dict[str, Any]]]:
    """응답 전체를 먼저 확인하고 대조용 첫 날 ~ 대상일 행만 날짜별로. 이상하면 통째로 쓰지 않는다(ValueError)."""
    if body.get("stk_cd") != ledger.TICKER:
        raise ValueError("응답 종목이 다름")
    rows = body.get("result_list")
    if not isinstance(rows, list) or not rows:
        raise ValueError("응답에 일봉이 없음")
    out: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        dt = r.get("dt") if isinstance(r, dict) else None
        if not isinstance(dt, str) or not re.fullmatch(r"[0-9]{8}", dt):
            raise ValueError("응답 날짜를 읽을 수 없음")
        day = f"{dt[:4]}-{dt[4:6]}-{dt[6:]}"
        if parse_date(day) is None:
            raise ValueError("응답 날짜를 읽을 수 없음")
        if day > target:
            raise ValueError("요청한 날보다 뒤 날짜가 섞임")
        if day >= ledger.FROM:
            out.setdefault(day, []).append(r)
    return out


def _spent(
    runs: Sequence[store.RunRef], today: date, target: str
) -> tuple[int, int, int]:
    """그날(KST) 이미 쓴 (토큰, 일봉) 횟수와 같은 대상일에서 받은 응답 수."""
    token = chart = looks = 0
    for r in runs:
        s = ledger.section_of(r.manifest)
        if s is None:
            continue
        if r.manifest.get("today_kst") == today.isoformat():
            c = s.get("calls") or {}
            token += int(c.get("token") or 0)
            chart += int(c.get("chart") or 0)
        if s.get("target_day") == target and s.get("response"):
            looks += 1
    return token, chart, looks


def _client(deps: Any) -> Optional[Any]:
    if deps.price_client is not None:
        return deps.price_client
    key = optional_env("KIWOOM_APP_KEY", None)
    secret = optional_env("KIWOOM_APP_SECRET", None)
    return KiwoomClient(key, secret) if key and secret else None


def _fetch(
    sec: dict[str, Any], deps: Any, target: str, spent: tuple[int, int]
) -> Optional[tuple[str, dict, datetime]]:
    """토큰 1회 + 일봉 1회(연결 오류면 한 번 더). 못 받으면 `reason` 을 남기고 None. 횟수는 부르기 전에 센다."""
    calls = sec["calls"]
    if spent[0] >= TOKEN_CAP or spent[1] >= CHART_CAP:
        sec["reason"] = "오늘 키움 조회 상한에 닿음"
        return None
    client = _client(deps)
    if client is None:
        sec["reason"] = "키움 인증 정보 없음"
        return None
    try:
        calls["token"] += 1
        client.issue_token()
    except KiwoomAuthError as e:
        sec["reason"] = safe_text(f"키움 접속 확인 실패 · {e}")
        return None
    except requests.RequestException as e:
        sec["reason"] = f"키움 접속 확인 중 연결 오류({type(e).__name__})"
        return None
    for i in range(TRIES):
        if spent[1] + calls["chart"] >= CHART_CAP:
            break
        if i:
            deps.sleep(RETRY_GAP_S)
        calls["chart"] += 1
        try:
            text, body = client.etf_daily_raw(ledger.TICKER, target)
            sec["reason"] = None  # 앞 시도의 연결 오류 사유를 남기지 않음
            return text, body, deps.now()
        except requests.RequestException as e:
            sec["reason"] = f"키움 일봉 조회 중 연결 오류({type(e).__name__})"
        except KiwoomFlowError as e:
            sec["reason"] = safe_text(f"키움 {e}")
            return None
    return None


def run_price_step(
    *,
    root: Path,
    db_path: Path,
    calendar_dir: Path,
    deps: Any,
    runs: Sequence[store.RunRef],
    today: date,
    run_id: str,
    site: str,
    add: Callable[..., Any],
) -> dict[str, Any]:
    """묶음의 `sources.grid_price` 칸. 어떤 실패도 밖으로 던지지 않는다."""
    sec = _section()
    try:
        _run(sec, root, db_path, calendar_dir, deps, runs, today, run_id, site, add)
    except Exception as e:  # noqa: BLE001 — 가격 근거 실패가 다른 수집을 멈추지 않게
        logger.exception("collect-daily 가격 근거 단계 실패")
        sec["status"] = FAILED
        sec["reason"] = f"가격 근거 단계 오류({type(e).__name__})"
    return sec


def _run(
    sec, root, db_path, calendar_dir, deps, runs, today, run_id, site, add
) -> None:
    target = expected_previous_trading_day(today.isoformat(), calendar_dir=calendar_dir)
    sec["target_day"] = target
    found = ledger.latest(root, deps.now(), site=site, building=True)
    if found.problem:
        # 앞 이력을 믿을 수 없으면 새로 시작하지 않는다(그동안 받은 충돌 · 권리 변경을 잃음)
        sec["reason"] = f"{found.problem} — 개발자 확인 필요"
        return
    prev = found.ledger
    if prev is not None:
        _keep(sec, root, add, store.canonical(prev.payload))
    if target is None or target < ledger.FROM:
        sec["reason"] = "기준 거래일 판정 불가"
        return
    want = trading_days(ledger.FROM, target, calendar_dir)
    official, sec["official_note"], sec["official_odd"] = official_closes(
        db_path, target
    )
    raw = ledger.extend(
        prev,
        run_id=run_id,
        official=official,
        official_at=deps.now(),
        notices=NOTICES,
    )
    have = prev.days if prev is not None else {}

    def missing(days: Mapping[str, Any]) -> list[str]:
        return [d for d in want if not judge.acquired((days.get(d) or (None,))[-1])]

    token, chart, looks = _spent(runs, today, target)
    lack = missing(have)
    rows = None
    if target in lack or (lack and looks < LOOKS_PER_TARGET):
        spent = (token, chart)
        raw, rows = _add_kiwoom(sec, root, deps, target, spent, run_id, add, raw)
    led = ledger.parse(raw)
    if prev is None or led.sha != prev.sha:
        sec["ledger_changed"] = True
        _keep(sec, root, add, raw)
    lack = missing(led.days)
    sec.update(missing_days=lack, days=len(led.days), official_days=len(led.official))
    if target in lack:
        sec["status"] = PARTIAL if rows else FAILED
        if rows is not None:
            sec["reason"] = f"키움 응답에 {target} 가격이 아직 없음"
        elif sec["reason"] is None:
            sec["reason"] = f"{target} 가격을 받지 못함"
    elif lack:
        sec["status"] = PARTIAL
        sec["reason"] = sec["reason"] or f"빠진 거래일 {len(lack)}일"
    else:
        sec["status"] = OK if sec["calls"]["chart"] else SKIPPED


def _add_kiwoom(
    sec, root, deps, target, spent, run_id, add, raw
) -> tuple[bytes, Optional[dict[str, list[dict[str, Any]]]]]:
    """키움 응답을 이력에 더한다 → (새 이력, 쓴 행). 어떤 오류든 사유만 남기고 받은 이력(`raw`)을 그대로 돌려준다."""
    try:
        got = _fetch(sec, deps, target, spent)
        if got is None:
            return raw, None
        text, body, at = got
        sec["observed_at"] = store.iso(at)
        response = _keep_response(sec, root, add, target, at, text)
        try:
            rows = read_rows(body, target)
        except ValueError as e:
            sec["reason"] = f"키움 응답을 쓰지 않음({e})"
            return raw, None
        new = ledger.extend(
            ledger.parse(raw),
            run_id=run_id,
            rows=rows,
            observed_at=at,
            response=response,
        )
        return new, rows
    except Exception as e:  # noqa: BLE001 — 이미 담은 공식 종가를 버리지 않게
        logger.exception("collect-daily 키움 원가격 조회 실패")
        sec["reason"] = f"키움 조회 단계 오류({type(e).__name__})"
        return raw, None


def _keep(sec: dict[str, Any], root: Path, add: Callable[..., Any], raw: bytes) -> None:
    info = store.put_bytes(root, raw)
    sec["ledger"] = add(info, "grid_price_ledger", "json")


def _keep_response(
    sec: dict[str, Any],
    root: Path,
    add: Callable[..., Any],
    target: str,
    at: datetime,
    text: str,
) -> str:
    """받은 응답 글자를 그대로 보관(쓰지 않게 되더라도 남긴다)."""
    w = store.GzJsonlWriter(root)
    try:
        w.write(
            {
                "api_id": DAILY_API,
                "params": {
                    "stk_cd": ledger.TICKER,
                    "base_dt": target.replace("-", ""),
                    "upd_stkpc_tp": RAW_PRICE,
                },
                "observed_at": store.iso(at),
                "body": text,
            }
        )
    except BaseException:
        w.abort()
        raise
    sec["response"] = add(w.finish(), "grid_price_response", "jsonl.gz")
    return sec["response"]
