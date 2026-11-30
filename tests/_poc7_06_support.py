"""POC7-06 시험 도구 — 임시 시세 DB 에 갱신 상태 줄(시장 갱신 · 수동 두 줄)을 넣는다(라이브 DB 를 열지 않음)."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Optional

REFRESH_ID = "r-test-0001"
STARTED = "2026-11-21T06:58:00Z"  # 11-21(토) 15:58 KST — 시험의 '지금'(11-22 ~)보다 앞(미래 시각 검사)
FINISHED = "2026-11-21T07:00:00Z"


def put_refresh(
    db: Path,
    *,
    status: str = "completed",
    started: Optional[str] = STARTED,
    finished: Optional[str] = FINISHED,
    refresh_id: Optional[str] = REFRESH_ID,
    attempted: Optional[int] = 50,
    success: Optional[int] = 49,
    fail: Optional[int] = 1,
) -> None:
    with sqlite3.connect(db) as con:
        con.execute(
            "INSERT INTO market_refresh_state(refresh_scope, refresh_id, last_attempt_started_at,"
            " last_attempt_finished_at, last_attempt_status, price_attempted_count,"
            " price_success_count, price_fail_count, updated_at)"
            " VALUES ('market_data', ?, ?, ?, ?, ?, ?, ?, '2026-11-21T07:00:00Z')"
            " ON CONFLICT(refresh_scope) DO UPDATE SET refresh_id = excluded.refresh_id,"
            " last_attempt_started_at = excluded.last_attempt_started_at,"
            " last_attempt_finished_at = excluded.last_attempt_finished_at,"
            " last_attempt_status = excluded.last_attempt_status,"
            " price_attempted_count = excluded.price_attempted_count,"
            " price_success_count = excluded.price_success_count,"
            " price_fail_count = excluded.price_fail_count",
            (refresh_id, started, finished, status, attempted, success, fail),
        )


def put_manual(
    db: Path,
    scope: str,
    *,
    status: str,
    started: Optional[str],
    finished: Optional[str],
    error: Optional[str] = None,
) -> None:
    with sqlite3.connect(db) as con:
        con.execute(
            "INSERT INTO market_timeseries_refresh_state(refresh_scope, last_attempt_started_at,"
            " last_attempt_finished_at, last_attempt_status, eligible_ticker_count,"
            " excluded_ticker_count, error_summary, updated_at)"
            " VALUES (?, ?, ?, ?, 0, 0, ?, '2026-11-21T07:00:00Z')"
            " ON CONFLICT(refresh_scope) DO UPDATE SET"
            " last_attempt_started_at = excluded.last_attempt_started_at,"
            " last_attempt_finished_at = excluded.last_attempt_finished_at,"
            " last_attempt_status = excluded.last_attempt_status,"
            " error_summary = excluded.error_summary",
            (scope, started, finished, status, error),
        )
