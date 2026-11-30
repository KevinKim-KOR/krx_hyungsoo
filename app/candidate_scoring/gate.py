"""POC7-06 공통 판정 — 전향 기록 확정 전 '정상 완료 자료 한 판'(설계자 PLAN 판정 §2 · PLAN §0-2).

```text
읽기   read_rows(con, db) — 후보 입력(가격 · ETF 목록)과 같은 읽기 트랜잭션 안에서 부른다:
       시장 갱신 줄(market_refresh_state 'market_data')
       · 수동 두 줄(market_timeseries_refresh_state 'daily_prices'
       · 'krx_ingest') · running 인 수동 줄이 있으면 쓰기 잠금이 살아 있는지(candidate_input_writes.writer_alive)
주     week_of_market(market, now) — 판의 기준 주 W0(운영 build 와 같은 weekly_dates) ↔ 지금 시각의 최근 완료 주
       (달력 · 그 주 마지막 거래일 15:30 지남 · 프로젝트 거래일 계약)
판정   judge(rows, week, now) — 순서 1 ~ 9 · 앞에서 걸리면 그 사유 · OK 일 때만 확정(서버 · 명령어 같은 함수)
       · 서버만의 앞 단계 BUNDLE_RUNNING = rows["bundle"](판을 읽기 직전 · 직후 묶음 작업 확인값 bundle_mark ·
       bundle_during · 트랜잭션 밖에서 잼 · 판정 Q7 · 검증 r3 F9)
```
갱신이 'running' 을 첫 쓰기 전에 커밋하고(시장 갱신 · 수동 명령 모두), delete 저널의 읽기 트랜잭션 동안 다른 연결은
커밋하지 못하므로, 같은 트랜잭션에서 completed 를 본 판 = 끝난 갱신 뒤의 판이다(PLAN §3-2).
"""

from __future__ import annotations

import datetime as dt
import math
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

from app import candidate_input_writes as CW
from app.candidate_compare import current as CU
from app.candidate_scoring.protocol import CheckRequired
from app.pc_etf_compare_periods import (
    SESSION_CLOSE,
    STATE_AFTER_CLOSE,
    STATE_INTRADAY,
    price_state,
)
from app.same_period_kodex200 import valid_close

KST = timezone(timedelta(hours=9))
MARKET_SCOPE = "market_data"
WD = "월화수목금토일"
# 리뷰 F4 — 마지막 성공 뒤 6시간 안이면 [최신 자료 갱신]이 시작하지 않는다(기존 간격 그대로)
COOLDOWN = "(마지막 갱신 뒤 6시간 간격 대기 중이면 다음 갱신 가능 시각 뒤에)."
_MARKET_COLS = (
    "refresh_id",
    "status",
    "started_at",
    "finished_at",
    "asof",
    "attempted",
    "success",
    "fail",
)
_MANUAL_COLS = ("status", "started_at", "finished_at", "error")
FUTURE_SLACK = timedelta(minutes=1)  # 같은 맥북 시계 — 이보다 뒤 시각은 입증할 수 없음
MANUAL_DONE = (
    "ok",
    "failed",
)  # 수동 줄의 끝난 상태(market_timeseries_refresh_state_store) · running 은 앞에서
TEXTS = {
    "OK": ("확정할 수 있습니다", ""),
    "BUNDLE_RUNNING": (
        "최신 자료 갱신이 진행 중입니다",
        "갱신이 모두 끝나면 누를 수 있습니다.",
    ),
    "MARKET_NONE": (
        "시장 자료 갱신 기록이 없습니다",
        "위 [최신 자료 갱신]을 누르고, 끝난 뒤 확정하세요.",
    ),
    "MARKET_RUNNING": (
        "시장 자료를 갱신하는 중입니다",
        "갱신이 끝나면 누를 수 있습니다(PC 서버가 갱신 도중 꺼졌다면 서버를 다시 켜면 정리됩니다).",
    ),
    "MARKET_NOT_DONE": (
        "마지막 시장 자료 갱신이 끝나지 못했습니다",
        "위 [최신 자료 갱신]을 다시 누르고, 끝난 뒤 확정하세요" + COOLDOWN,
    ),
    "MANUAL_RUNNING": (
        "수동 수집 명령이 시세 자료를 쓰는 중입니다",
        "그 명령이 끝난 뒤 위 [최신 자료 갱신]을 누르고, 끝난 뒤 확정하세요.",
    ),
    "MANUAL_INTERRUPTED": (
        "수동 수집 명령이 중단된 채 남아 있습니다",
        "위 [최신 자료 갱신]이 실제로 시작되면 정리되고, 그 갱신이 끝난 뒤 확정할 수 있습니다"
        + COOLDOWN,
    ),
    "MANUAL_AFTER": (
        "마지막 시장 자료 갱신 뒤에 수동 수집이 있었습니다",
        "위 [최신 자료 갱신]을 다시 누르고, 끝난 뒤 확정하세요" + COOLDOWN,
    ),
    "UNKNOWN": (
        "자료 준비 여부를 확인할 수 없습니다",
        "개발자에게 알려 주세요(자료는 바뀌지 않았습니다).",
    ),
    "WEEK_NOT_READY": (
        "이번 주 마감 자료가 아직 없습니다",
        "장 마감(15:30) 뒤 위 [최신 자료 갱신]을 누르고, 끝난 뒤 확정하세요.",
    ),
    "WEEK_UNKNOWN": (
        "자료의 기준 주를 지금 시각과 맞출 수 없습니다",
        "개발자에게 알려 주세요(자료는 바뀌지 않았습니다).",
    ),
}


class GateRefused(CheckRequired):
    """공통 판정 거부 — gate = judge 결과(사유 코드 · 문구 · 다음 행동 · 세부)."""

    def __init__(self, gate: Mapping[str, Any]) -> None:
        tail = f" ({gate['detail']})" if gate.get("detail") else ""
        super().__init__(f"{gate['text']}{tail} — {gate['next']}")
        self.gate = dict(gate)


def mdw(d: str) -> str:
    x = dt.date.fromisoformat(d)
    return f"{x.month}/{x.day}({WD[x.weekday()]})"


def _safe(v: Any) -> Any:
    """화면 · 응답용 — 글자 · 정수 · 유한 실수 · 없음만 그대로, 그 밖(손상 BLOB · 무한대 등)은 None."""
    if v is None or isinstance(v, str):
        return v
    if isinstance(v, int) and not isinstance(v, bool):
        return v
    if isinstance(v, float) and math.isfinite(v):
        return v
    return None


def _show(v: Any) -> str:
    """판정 세부 문구에 넣는 값 — 짧게(반박 검토 r2)."""
    return repr(v)[:60]


def _count(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def _parse(ts: Any) -> Optional[datetime]:
    """시각 엄격 읽기 — 글자 · ISO · 시간대 있음 · UTC 와 KST 로 바꿀 수 있음(범위 끝 값 = 못 읽음) · UTC 로 돌려줌."""
    if not isinstance(ts, str) or not ts:
        return None
    try:
        t = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        if t.tzinfo is None:
            return None
        # 반박 검토 r2 — 표시(KST) 때 범위를 넘는 값도 여기서 못 읽음으로
        t.astimezone(KST)
        return t.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def read_rows(con: sqlite3.Connection, db: Path) -> dict[str, Any]:
    """같은 읽기 트랜잭션 안에서 상태 세 줄 · 쓰기 잠금. 읽기 실패 = error(판정 UNKNOWN)."""
    out: dict[str, Any] = {"market": None, "manual": {}, "alive": None, "error": None}
    try:
        r = con.execute(
            "SELECT refresh_id, last_attempt_status, last_attempt_started_at,"
            " last_attempt_finished_at, asof, price_attempted_count, price_success_count,"
            " price_fail_count FROM market_refresh_state WHERE refresh_scope = ?",
            (MARKET_SCOPE,),
        ).fetchone()
        if r is not None:
            out["market"] = dict(zip(_MARKET_COLS, r))
        for scope in CW.MANUAL_SCOPES:
            m = con.execute(
                "SELECT last_attempt_status, last_attempt_started_at,"
                " last_attempt_finished_at, error_summary"
                " FROM market_timeseries_refresh_state WHERE refresh_scope = ?",
                (scope,),
            ).fetchone()
            if m is not None:
                out["manual"][scope] = dict(zip(_MANUAL_COLS, m))
        # 리뷰 F1 — 줄 상태와 상관없이 늘 잠금을 본다(다른 곳이 잠금 없이 줄을 바꿔도 살아 있는 쓰기를 놓치지 않음)
        out["alive"] = CW.writer_alive(Path(db))
    except (sqlite3.Error, OSError) as e:
        out["error"] = f"상태 줄 · {type(e).__name__}: {e}"[:200]
    return out


Mark = Optional[tuple[bool, Optional[str]]]


def bundle_mark(hold: Optional[Callable[[], tuple[bool, Optional[str]]]]) -> Mark:
    """서버의 묶음 작업 확인값(진행 중인가, 작업 id) — 판 읽기 트랜잭션 밖에서 잰다(다른 잠금을 기다리며 판의
    읽기 잠금을 쥐지 않음 · 반박 검토 r3). 확인하지 못하면 진행 중으로 본다. 명령어(hold 없음) = None."""
    if hold is None:
        return None
    try:
        running, job = hold()
    except Exception:  # noqa: BLE001
        return (True, None)
    return (bool(running), job)


def bundle_during(before: Mark, after: Mark) -> bool:
    """판을 읽기 직전 · 직후 확인값으로 그사이 묶음 작업이 돌았는가(판정 Q7 · 검증 r3 F9). 둘 다 돌지 않고 작업
    id 가 같아야 '돌지 않음' — 그사이 시작해 끝난 작업도 id 가 바뀌어 잡힌다. 명령어(둘 다 None) = 보지 않음."""
    if before is None and after is None:
        return False
    if before is None or after is None:
        return True
    return before[0] or after[0] or before[1] != after[1]


def expected_week(now: datetime, is_trading: Callable[[str], bool]) -> Optional[str]:
    """지금 시각의 최근 완료 주 = 그 주 일정상 마지막 거래일이 오늘 전이거나, 오늘이면 장 마감(15:30)이 지난 가장 최근 주."""
    t = now.astimezone(KST)
    today = t.date()
    for back in range(6):
        day = (today - timedelta(days=7 * back)).isoformat()
        last = CU._scheduled_last(CU._iso(day), is_trading)
        if last is None:
            continue
        ld = dt.date.fromisoformat(last)
        if ld < today or (ld == today and (t.hour, t.minute) >= SESSION_CLOSE):
            return last
    return None


def unknown_week(
    now: datetime, is_trading: Callable[[str], bool], why: str
) -> dict[str, Any]:
    """가격 자료로 기준 주를 계산하지 못함(손상 등 · 반박 검토 r2) — 최근 완료 주만 달력으로 · 상태 unknown."""
    try:
        expected = expected_week(now, is_trading)
    except Exception:  # noqa: BLE001 — 달력도 못 읽으면 주 없음
        expected = None
    return {
        "expected": expected,
        "w0": None,
        "price_end": None,
        "state": "unknown",
        "why": why,
    }


def week_of_market(
    market: Mapping[str, Any], now: datetime, is_trading: Callable[[str], bool]
) -> dict[str, Any]:
    """판의 기준 주(운영 build 와 같은 계산 — 1개월 공통 구간 · weekly_dates) ↔ 최근 완료 주 · 늦으면 사유."""
    end = market.get("end")
    kodex = list(market.get("kodex_full") or [])
    valid = [(r.date, float(r.close)) for r in kodex if valid_close(r.close)]
    states = {
        r.date: price_state(r.date, r.fetched_at)["state"]
        for r in kodex
        if valid_close(r.close)
    }
    weekly: Mapping[str, Any] = {}
    if end and CU._windows(valid, end)["one_month"] is not None:
        weekly = CU.weekly_dates([d for d, _ in valid], end, states, is_trading)
    expected = expected_week(now, is_trading)
    w0 = weekly.get("w0")
    base = {"expected": expected, "w0": w0, "price_end": end}
    if expected is None:
        return {
            **base,
            "state": "unknown",
            "why": "최근 완료 주를 정하지 못함(거래일 계약)",
        }
    if w0 == expected:
        return {**base, "state": "ready", "why": None}
    if w0 is not None and w0 > expected:
        why = f"자료의 기준 주 {mdw(w0)}가 지금 시각의 최근 완료 주 {mdw(expected)}보다 뒤"
        return {**base, "state": "unknown", "why": why}
    st = states.get(expected)
    if not end or end < expected:
        kind = "price"
        why = (
            f"{mdw(expected)} 가격이 아직 없음(가격 끝일 {mdw(end) if end else '없음'})"
        )
    elif st == STATE_INTRADAY:
        kind, why = "intraday", f"{mdw(expected)} KODEX 200 가격이 장 마감 전 저장값"
    elif st != STATE_AFTER_CLOSE:
        kind = "stamp"
        why = f"{mdw(expected)} KODEX 200 가격의 저장 시각을 확인하지 못함"
    else:
        gap = weekly.get("gap") or {}
        kind = "gap"
        why = f"주 일정을 확인하지 못함({gap.get('why') or '1개월 공통 구간 없음'})"
    return {**base, "state": "not_ready", "kind": kind, "why": why}


def _res(
    code: str, refresh: Optional[dict], detail: Optional[str] = None
) -> dict[str, Any]:
    text, nxt = TEXTS[code]
    return {
        "ok": code == "OK",
        "code": code,
        "text": text,
        "next": nxt,
        "detail": None if detail is None else str(detail)[:200],
        "refresh": refresh,
    }


def judge(
    rows: Mapping[str, Any], week: Mapping[str, Any], now: Optional[datetime] = None
) -> dict[str, Any]:
    """PLAN §0-2 판정 순서. refresh = 화면 · 기록에 쓰는 시장 갱신 칸(줄이 있으면 늘).

    now = 요청 받은 시각(있으면 · 갱신 · 수동 줄의 시각이 그보다 뒤면 시계 이상 = UNKNOWN)."""
    m = rows.get("market")
    refresh = (
        None
        if m is None
        else {
            k: _safe(
                m[k]
            )  # 검증 r2 F7 — 응답에 실을 수 있는 값만(손상 값 = None · 판정은 원값으로)
            for k in (
                "refresh_id",
                "status",
                "started_at",
                "finished_at",
                "attempted",
                "success",
                "fail",
            )
        }
    )
    # 서버만의 앞 단계(판정 Q7) — 이 판을 읽는 동안 묶음 작업이 돌았음(bundle_during)
    if rows.get("bundle"):
        return _res("BUNDLE_RUNNING", refresh)
    if rows.get("error"):
        return _res("UNKNOWN", refresh, f"읽지 못함 · {rows['error']}")
    if m is None:
        return _res("MARKET_NONE", None)
    if m["status"] == "running":
        return _res("MARKET_RUNNING", refresh)
    if m["status"] in ("failed", "idle"):
        return _res("MARKET_NOT_DONE", refresh, f"상태 {m['status']}")
    if m["status"] != "completed":  # 검증 r1 F2 — 모르는 상태는 끝난 것으로 치지 않음
        return _res(
            "UNKNOWN", refresh, f"시장 갱신 상태를 알 수 없음: {_show(m['status'])}"
        )
    if rows.get("alive"):
        return _res("MANUAL_RUNNING", refresh, "수동 수집 쓰기 잠금이 잡혀 있음")
    for scope in CW.MANUAL_SCOPES:
        w = rows["manual"].get(scope)
        if w is not None and w["status"] == "running":
            return _res("MANUAL_INTERRUPTED", refresh, f"줄 {scope}")
    ms, mf = _parse(m["started_at"]), _parse(m["finished_at"])
    counts = [m["attempted"], m["success"], m["fail"]]
    if (
        ms is None
        or mf is None
        or mf < ms  # 검증 r1 F2 — 끝이 시작보다 앞선 줄은 완료를 입증하지 못함
        or not (isinstance(m["refresh_id"], str) and m["refresh_id"])
        or not all(_count(x) for x in counts)
        # 검증 r2 F6 — 기존 수집기: 실패 = 시도 − 성공 · 완료는 성공 1 이상(그래서 시도도 1 이상 · 시도 0 =
        # 가격을 받지 않은 완료는 거부)
        or m["success"] + m["fail"] != m["attempted"]
        or m["success"] < 1
    ):
        return _res(
            "UNKNOWN",
            refresh,
            "시장 갱신 줄의 식별값 · 시각 · 개수가 정상 완료와 맞지 않음",
        )
    # 검증 r1 정정 검토 — 수동 줄은 먼저 모두 형식 · 시각을 보고(줄 순서와 상관없이 같은 사유), 그다음 뒤 비교
    late = None if now is None else now + FUTURE_SLACK
    if late is not None and (ms > late or mf > late):
        return _res("UNKNOWN", refresh, "시장 갱신 줄의 시각이 지금보다 뒤(시계 확인)")
    checked = {}
    for scope in CW.MANUAL_SCOPES:
        w = rows["manual"].get(scope)
        if w is None:
            continue
        if (
            w["status"] not in MANUAL_DONE
        ):  # 검증 r1 F2 — 모르는 상태 = 끝난 것으로 치지 않음
            return _res(
                "UNKNOWN",
                refresh,
                f"줄 {scope} 의 상태를 알 수 없음: {_show(w['status'])}",
            )
        ws, wf = _parse(w["started_at"]), _parse(w["finished_at"])
        if ws is None or wf is None or wf < ws or (late is not None and wf > late):
            return _res("UNKNOWN", refresh, f"줄 {scope} 의 시작 · 끝 시각을 읽지 못함")
        checked[scope] = (w, wf)
    for scope, (w, wf) in checked.items():
        if w["error"] == CW.cleanup_text(m["refresh_id"]):
            continue  # 이 시장 갱신이 시작할 때 정리한 줄 — 갱신 시작 전(같은 초라도)
        if wf >= ms:
            when = wf.astimezone(KST).strftime("%m/%d %H:%M")
            return _res("MANUAL_AFTER", refresh, f"줄 {scope} · 수동 수집 끝 {when}")
    if week.get("state") == "not_ready":
        res = _res("WEEK_NOT_READY", refresh, week.get("why"))
        if (
            week.get("kind") == "gap"
        ):  # 리뷰 F8 — 가격은 있는데 주 일정이 맞지 않음(갱신으로 안 풀림)
            res["text"] = "이번 주 자료의 주 일정을 확인하지 못했습니다"
            res["next"] = TEXTS["UNKNOWN"][1]
        elif week.get("expected"):
            res["text"] = f"{mdw(week['expected'])} 장 마감 뒤 가격이 아직 없습니다"
        return res
    if week.get("state") != "ready":
        return _res("WEEK_UNKNOWN", refresh, week.get("why"))
    return _res("OK", refresh)


def bundle(reason_code: str = "BUNDLE_RUNNING") -> dict[str, Any]:
    """서버만의 앞 단계(판정 Q7) — 묶음 작업 진행 중."""
    return _res(reason_code, None)
