"""POC7-06 판정 Q3 (b) · §2 — 후보 입력(etf_daily_price · etf_master)을 쓰는 수동 명령의 쓰기 잠금 · 진행 상태 · 중단 정리.

```text
쓰기 잠금   시세 DB 옆 `<DB 이름>.write.lock`(flock · 프로세스가 끝나면 운영체제가 풀어 줌)
수동 명령   잠금 → 'running' 커밋 → 자료 쓰기 → 종료 상태 커밋 → 잠금 풀기(manual_write)
            · daily_prices = refresh_market_timeseries(자기 _mark_running · _mark_finished
              · 여기서는 잠금 · 중단만)
            · krx_ingest   = ingest_krx_timeseries(여기서 running · ok · failed 를 남김)
            · 예외 · Ctrl+C · SystemExit 로 끝나도 줄이 running 이면 failed(중단 사유)
살아 있음   writer_alive — 잠금이 잡혀 있으면 살아 있는 수동 명령(판정은 같은 읽기 트랜잭션 안에서 부름)
중단 정리   cleanup_dead — 시장 갱신 시작 때('running' 을 남기기 전) 잠금을 잡을 수 있으면 남은 running 줄을
            failed(정리 표식 = 그 시장 갱신 id)로 · 잡지 못하면(살아 있는 명령) 그대로 둔다
```
시장 갱신 작업(8000 `market_refresh_service`)은 이 잠금을 잡지 않는다 — 그 진행 · 종료는 `market_refresh_state` 줄이
같은 DB 에 첫 쓰기 전 · 모든 단계 뒤에 남는다(POC7-06 PLAN §2-2 · §3-1).
"""

from __future__ import annotations

import os
import stat
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Optional

from app import windows_compat  # 윈도우 보충 — fcntl 보다 먼저
from app import market_timeseries_refresh_state_store as TS

import fcntl

DAILY_PRICES_SCOPE = TS.REFRESH_SCOPE  # 'daily_prices' = refresh_market_timeseries
KRX_INGEST_SCOPE = "krx_ingest"  # ingest_krx_timeseries(POC7-06 에서 새로 남김)
MANUAL_SCOPES = (DAILY_PRICES_SCOPE, KRX_INGEST_SCOPE)
WAIT_SECONDS = 10.0  # 다른 수동 명령 · 판정의 잠깐 확인을 기다리는 상한
NOT_FILE = "쓰기 잠금 자리가 보통 파일이 아님(확인 필요)"


class WriterBusy(RuntimeError):
    """다른 수동 수집 명령이 쓰기 잠금을 잡고 있음."""


def lock_path(db_path: Path) -> Path:
    p = Path(db_path)
    return p.with_name(p.name + ".write.lock")


def cleanup_text(refresh_id: str) -> str:
    """중단 정리 표식 — 판정이 '이 시장 갱신 시작 전에 정리됨'을 같은 초라도 구분한다(PLAN §0-3)."""
    return f"중단 정리 — 시장 자료 갱신 {refresh_id} 시작 때(그 수동 명령은 이미 끝나 있었음)"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _flock(fd: int, op: int) -> None:
    """잡기 · 풀기 — 윈도우에서 알 수 없는 잠금 오류도 OSError 로(부르는 쪽은 OSError 를 '읽지 못함'으로 다룬다)."""
    try:
        fcntl.flock(fd, op)
    except windows_compat.LockBroken as e:
        raise OSError(str(e)) from e


def _try_lock(fd: int) -> bool:
    try:
        _flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def _open_lock(db_path: Path) -> int:
    """쓰기 잠금 파일을 연다 — 시세 DB 폴더가 아직 없으면 만든다(기존 DB 초기화 `init_db` 와 같음 · 검증 r1 F3)."""
    path = lock_path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    windows_compat.refuse_link(path)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o644)
    if not stat.S_ISREG(
        os.fstat(fd).st_mode
    ):  # 정정 검토 — FIFO 등 보통 파일이 아닌 자리
        os.close(fd)
        raise WriterBusy(NOT_FILE)
    return fd


def writer_alive(db_path: Path) -> bool:
    """수동 명령이 쓰기 잠금을 잡고 있나(잠금 파일이 없으면 잡은 적 없음 = False) · 만들지 않고 읽기로만 연다."""
    path = lock_path(db_path)
    if not os.path.lexists(path):
        return False
    windows_compat.refuse_link(path)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        if not stat.S_ISREG(
            os.fstat(fd).st_mode
        ):  # 정정 검토 — 멈추지 않고 '읽지 못함'(판정 UNKNOWN)
            raise OSError(NOT_FILE)
        if _try_lock(fd):
            _flock(fd, fcntl.LOCK_UN)
            return False
        return True
    finally:
        os.close(fd)


def _write(db_path: Path, scope: str, row: TS.TimeseriesRefreshStateRow) -> None:
    TS.write_state(row, db_path=db_path, scope=scope)


def _finish(db_path: Path, scope: str, status: str, error: Optional[str]) -> None:
    row = TS.read_state(db_path=db_path, scope=scope) or TS.TimeseriesRefreshStateRow()
    now = _now()
    row.last_attempt_status = status
    row.last_attempt_finished_at = now
    row.error_summary = error
    if status == TS.STATUS_OK:
        row.last_success_at = now
    _write(db_path, scope, row)


def _finish_if_running(db_path: Path, scope: str, error: str) -> None:
    row = TS.read_state(db_path=db_path, scope=scope)
    if row is not None and row.last_attempt_status == TS.STATUS_RUNNING:
        _finish(db_path, scope, TS.STATUS_FAILED, error)


class Run:
    """manual_write 안에서 명령이 채우는 결과(own_state 일 때만 씀) — status 없이 끝나면 failed."""

    def __init__(self) -> None:
        self.status: Optional[str] = None
        self.error: Optional[str] = None


@contextmanager
def manual_write(
    db_path: Path, scope: str, *, own_state: bool, wait: float = WAIT_SECONDS
) -> Iterator[Run]:
    """수동 명령의 쓰기 구간 — 잠금(기다림 상한 wait) → (own_state 면) running 커밋 → 명령 → 종료 상태 → 잠금 풀기."""
    if scope not in MANUAL_SCOPES:
        raise ValueError(f"모르는 수동 명령 줄: {scope}")
    fd = _open_lock(db_path)
    try:
        deadline = time.monotonic() + wait
        while not _try_lock(fd):
            if time.monotonic() >= deadline:
                raise WriterBusy(
                    "다른 수동 수집 명령이 시세 DB 에 쓰는 중 — 끝난 뒤 다시 실행"
                )
            time.sleep(0.1)
        if own_state:
            prior = TS.read_state(db_path=db_path, scope=scope)
            _write(
                db_path,
                scope,
                TS.TimeseriesRefreshStateRow(
                    target_asof_date=None,
                    benchmark_asof_date=prior.benchmark_asof_date if prior else None,
                    last_attempt_started_at=_now(),
                    last_attempt_finished_at=None,
                    last_attempt_status=TS.STATUS_RUNNING,
                    last_success_at=prior.last_success_at if prior else None,
                    eligible_ticker_count=0,
                    excluded_ticker_count=0,
                    error_summary=None,
                ),
            )
        run = Run()
        try:
            yield run
        except (
            BaseException
        ) as e:  # Ctrl+C · SystemExit 포함 — 줄이 running 으로 남지 않게
            _finish_if_running(db_path, scope, f"중단({type(e).__name__})")
            raise
        if own_state:
            _finish(db_path, scope, run.status or TS.STATUS_FAILED, run.error)
        else:
            _finish_if_running(db_path, scope, "끝 표시 없이 끝남")
    finally:
        os.close(fd)  # 닫으면 잠금이 풀린다


def cleanup_dead(db_path: Path, refresh_id: str) -> list[str]:
    """시장 갱신 시작 때 — 살아 있는 수동 명령이 없으면 남은 running 줄을 failed(정리 표식)로 · 정리한 줄 이름."""
    # 리뷰 F3 — 잠금 파일이 없어도 만들어 잡은 뒤에만 정리(확인과 정리 사이에 새 명령이 끼어들지 않게)
    fd = _open_lock(db_path)
    try:
        if not _try_lock(fd):
            return []
        done = []
        for scope in MANUAL_SCOPES:
            row = TS.read_state(db_path=db_path, scope=scope)
            if row is not None and row.last_attempt_status == TS.STATUS_RUNNING:
                row.last_attempt_status = TS.STATUS_FAILED
                row.last_attempt_finished_at = _now()
                row.error_summary = cleanup_text(refresh_id)
                _write(db_path, scope, row)
                done.append(scope)
        return done
    finally:
        os.close(fd)
