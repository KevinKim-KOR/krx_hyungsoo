"""POC7-06 공통 판정(gate) · 수동 명령 쓰기 잠금 · 두 DB 연결 경합 · 시장 갱신 시작 때 중단 정리(PLAN §0-2 · §0-3).

임시 시세 DB 만 쓴다(라이브 DB 를 열지 않음). 판정 순서는 계약 표(§0-2)에서 — 걸리는 조건 둘을 함께 두고 앞 사유가
이기는지(순서 뒤집기 변이로 잡히게) 본다.
"""

from __future__ import annotations

import fcntl
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app import candidate_input_writes as CW
from app import market_refresh_service as MRS
from app import market_timeseries_refresh_state_store as TS
from app.candidate_scoring import gate as GT
from app.candidate_scoring import snapshot as SN
from app.market_data_store import init_db
from tests._poc7_04_support import trading
from tests._poc7_06_support import (
    FINISHED,
    REFRESH_ID,
    STARTED,
    put_manual,
    put_refresh,
)
from tests.test_poc7_05_candidate_scoring_current import make_market

KST = timezone(timedelta(hours=9))
REPO = Path(__file__).resolve().parents[1]
M = {
    "refresh_id": REFRESH_ID,
    "status": "completed",
    "started_at": STARTED,
    "finished_at": FINISHED,
    "asof": "2026-11-23",
    "attempted": 50,
    "success": 49,
    "fail": 1,
}
READY = {
    "state": "ready",
    "expected": "2026-11-20",
    "w0": "2026-11-20",
    "price_end": "2026-11-23",
    "why": None,
}
NOT_READY = {**READY, "state": "not_ready", "w0": "2026-11-13", "why": "사유"}
BEFORE = "2026-11-20T00:00:00Z"  # 시장 갱신 시작(11-21 06:58Z) 전
AFTER = "2026-11-21T08:00:00Z"


def rows(market=M, manual=None, alive=None, error=None):
    return {"market": market, "manual": manual or {}, "alive": alive, "error": error}


def man(status="ok", started=BEFORE, finished=BEFORE, error=None):
    return {
        "status": status,
        "started_at": started,
        "finished_at": finished,
        "error": error,
    }


@pytest.fixture(scope="module")
def base_db(tmp_path_factory):
    return make_market(tmp_path_factory.mktemp("p706g").resolve())


@pytest.fixture
def db(base_db, tmp_path):
    p = tmp_path / "market_data.sqlite"
    shutil.copy(base_db, p)
    return p


# ── 판정 하나하나 ───────────────────────────────────────────


@pytest.mark.parametrize(
    "r,week,code",
    [
        (rows(), READY, "OK"),
        (rows(error="OperationalError: no such table"), READY, "UNKNOWN"),
        (rows(market=None), READY, "MARKET_NONE"),
        (rows(market={**M, "status": "running"}), READY, "MARKET_RUNNING"),
        (rows(market={**M, "status": "failed"}), READY, "MARKET_NOT_DONE"),
        (rows(market={**M, "status": "idle"}), READY, "MARKET_NOT_DONE"),
        (rows(market={**M, "started_at": None}), READY, "UNKNOWN"),
        (rows(market={**M, "finished_at": "어제"}), READY, "UNKNOWN"),
        (rows(market={**M, "refresh_id": ""}), READY, "UNKNOWN"),
        (rows(market={**M, "fail": None}), READY, "UNKNOWN"),
        (rows(market={**M, "fail": True}), READY, "UNKNOWN"),
        (rows(market={**M, "fail": -1}), READY, "UNKNOWN"),
        (
            rows(market={**M, "success": 42, "fail": 8}),
            READY,
            "OK",
        ),  # 판정 Q2 — 일부 가격 실패 허용
        # 검증 r1 F2 — 입증할 수 없는 줄은 UNKNOWN
        (rows(market={**M, "status": "halfway"}), READY, "UNKNOWN"),
        (rows(market={**M, "finished_at": "2026-11-21T06:57:59Z"}), READY, "UNKNOWN"),
        (rows(market={**M, "attempted": None}), READY, "UNKNOWN"),
        (rows(market={**M, "success": True}), READY, "UNKNOWN"),
        (rows(market={**M, "success": 50, "fail": 1}), READY, "UNKNOWN"),
        # 검증 r2 F6 — 정상 완료로 성립할 수 없는 개수
        (
            rows(market={**M, "attempted": 50, "success": 49, "fail": 0}),
            READY,
            "UNKNOWN",
        ),
        (
            rows(market={**M, "attempted": 50, "success": 0, "fail": 50}),
            READY,
            "UNKNOWN",
        ),
        (rows(market={**M, "attempted": 0, "success": 0, "fail": 0}), READY, "UNKNOWN"),
        (rows(manual={"krx_ingest": man(status="paused")}), READY, "UNKNOWN"),
        (rows(manual={"daily_prices": man(started=None)}), READY, "UNKNOWN"),
        (
            rows(manual={"daily_prices": man(started=AFTER, finished=BEFORE)}),
            READY,
            "UNKNOWN",
        ),
        (rows(manual={"daily_prices": man()}), READY, "OK"),  # 시장 갱신 전에 끝남
        (
            rows(manual={"krx_ingest": man(status="failed")}),
            READY,
            "OK",
        ),  # 앞 실패 이력
        (
            rows(manual={"daily_prices": man(status="running")}, alive=True),
            READY,
            "MANUAL_RUNNING",
        ),
        (
            rows(manual={"krx_ingest": man(status="running")}, alive=False),
            READY,
            "MANUAL_INTERRUPTED",
        ),
        (rows(manual={"daily_prices": man(finished=AFTER)}), READY, "MANUAL_AFTER"),
        (
            rows(manual={"krx_ingest": man(finished=STARTED)}),
            READY,
            "MANUAL_AFTER",
        ),  # 같은 초 = 겹침
        (
            rows(manual={"daily_prices": man(started=BEFORE, finished=AFTER)}),
            READY,
            "MANUAL_AFTER",
        ),
        (rows(manual={"daily_prices": man(finished=None)}), READY, "UNKNOWN"),
        (
            rows(
                manual={
                    "daily_prices": man(
                        status="failed",
                        finished=STARTED,
                        error=CW.cleanup_text(REFRESH_ID),
                    )
                }
            ),
            READY,
            "OK",
        ),  # 이 시장 갱신이 시작할 때 정리한 줄(같은 초라도)
        (
            rows(
                manual={
                    "daily_prices": man(
                        status="failed",
                        finished=AFTER,
                        error=CW.cleanup_text("r-other"),
                    )
                }
            ),
            READY,
            "MANUAL_AFTER",
        ),  # 다른 갱신의 정리 표식은 인정하지 않음
        (rows(), NOT_READY, "WEEK_NOT_READY"),
        (rows(), {**READY, "state": "unknown", "why": "시계"}, "WEEK_UNKNOWN"),
    ],
)
def test_judge_each_reason(r, week, code):
    got = GT.judge(r, week)
    assert got["code"] == code and got["ok"] == (code == "OK")
    assert got["text"] and (code == "OK" or got["next"])


@pytest.mark.parametrize(
    "r,week,code",
    [
        # 앞 사유가 이긴다(계약 표 순서) — 순서를 바꾸면 이 표가 깨진다
        (rows(market=None, error="x"), READY, "UNKNOWN"),
        (
            rows(
                market={**M, "status": "running"},
                manual={"daily_prices": man(status="running")},
                alive=True,
            ),
            READY,
            "MARKET_RUNNING",
        ),
        (
            rows(
                market={**M, "status": "failed"},
                manual={"daily_prices": man(finished=AFTER)},
            ),
            NOT_READY,
            "MARKET_NOT_DONE",
        ),
        (
            rows(
                market={**M, "started_at": None},
                manual={"daily_prices": man(status="running")},
                alive=True,
            ),
            READY,
            "MANUAL_RUNNING",  # 리뷰 F11 — 살아 있는 쓰기(4)가 시장 줄 형식 확인(7)보다 앞
        ),
        (
            rows(
                market={**M, "started_at": None},
                manual={"daily_prices": man(finished=AFTER)},
            ),
            READY,
            "UNKNOWN",  # 끝 시각 비교(6)는 시장 시작 시각이 있어야 함
        ),
        (
            rows(manual={"daily_prices": man(status="running")}, alive=True),
            NOT_READY,
            "MANUAL_RUNNING",
        ),
        (
            rows(
                manual={
                    "daily_prices": man(finished=AFTER),
                    "krx_ingest": man(status="running"),
                },
                alive=False,
            ),
            READY,
            "MANUAL_INTERRUPTED",  # 남은 running(5)이 끝 시각 비교(6)보다 앞
        ),
        (
            rows(
                manual={"daily_prices": man(), "krx_ingest": man(status="running")},
                alive=False,
            ),
            READY,
            "MANUAL_INTERRUPTED",
        ),
        (rows(manual={"daily_prices": man(finished=AFTER)}), NOT_READY, "MANUAL_AFTER"),
        (rows(manual={"daily_prices": man(finished=None)}), NOT_READY, "UNKNOWN"),
    ],
)
def test_judge_order_earlier_reason_wins(r, week, code):
    assert GT.judge(r, week)["code"] == code


def test_judge_refresh_fields_for_display_and_record():
    got = GT.judge(rows(), READY)
    assert got["refresh"] == {
        "refresh_id": REFRESH_ID,
        "status": "completed",
        "started_at": STARTED,
        "finished_at": FINISHED,
        "attempted": 50,
        "success": 49,
        "fail": 1,
    }
    assert GT.judge(rows(market=None), READY)["refresh"] is None


def test_week_not_ready_text_names_the_day():
    got = GT.judge(rows(), NOT_READY)
    assert (
        got["text"] == "11/20(금) 장 마감 뒤 가격이 아직 없습니다"
        and got["detail"] == "사유"
    )


# ── 최근 완료 주(달력) ────────────────────────────────────


@pytest.mark.parametrize(
    "now,want",
    [
        (datetime(2026, 11, 27, 15, 29, tzinfo=KST), "2026-11-20"),  # 금 장 마감 전
        (datetime(2026, 11, 27, 15, 30, tzinfo=KST), "2026-11-27"),  # 금 15:30
        (datetime(2026, 11, 28, 10, 0, tzinfo=KST), "2026-11-27"),  # 토
        (datetime(2026, 11, 30, 8, 0, tzinfo=KST), "2026-11-27"),  # 월 장 전
        (
            datetime(2026, 11, 30, 16, 0, tzinfo=KST),
            "2026-11-27",
        ),  # 월 장 뒤 — 이번 주는 안 끝남
        (
            datetime(2026, 11, 27, 6, 30, tzinfo=timezone.utc),
            "2026-11-27",
        ),  # = 15:30 KST
    ],
)
def test_expected_week(now, want):
    assert GT.expected_week(now, trading) == want


def test_expected_week_follows_trading_calendar():
    friday_off = lambda d: trading(d) and d != "2026-11-27"  # noqa: E731
    assert (
        GT.expected_week(datetime(2026, 11, 26, 15, 31, tzinfo=KST), friday_off)
        == "2026-11-26"
    )
    assert (
        GT.expected_week(datetime(2026, 11, 26, 15, 29, tzinfo=KST), friday_off)
        == "2026-11-20"
    )


# ── 판의 기준 주 ↔ 최근 완료 주(실제 임시 DB) ───────────────


def _week(db, now):
    w = SN.read_wide(db, None)
    return GT.week_of_market(SN.cut(w, w["end"]), now, trading)


def test_week_ready_and_not_ready_reasons(db):
    sun = datetime(2026, 11, 22, 12, tzinfo=KST)
    assert _week(db, sun)["state"] == "ready" and _week(db, sun)["w0"] == "2026-11-20"
    later = _week(
        db, datetime(2026, 11, 28, 12, tzinfo=KST)
    )  # 11/27 주를 기대하는데 가격 끝일 11/23
    assert (
        later["state"] == "not_ready"
        and later["why"] == "11/27(금) 가격이 아직 없음(가격 끝일 11/23(월))"
    )
    with sqlite3.connect(db) as con:  # 11/20 KODEX 200 = 장중 저장값
        con.execute(
            "UPDATE etf_daily_price SET fetched_at = '2026-11-20T03:00:00+00:00'"
            " WHERE ticker = '069500' AND date = '2026-11-20'"
        )
    got = _week(db, sun)
    assert got["state"] == "not_ready" and got["w0"] == "2026-11-13"
    assert got["why"] == "11/20(금) KODEX 200 가격이 장 마감 전 저장값"
    with sqlite3.connect(db) as con:
        con.execute(
            "UPDATE etf_daily_price SET fetched_at = ''"
            " WHERE ticker = '069500' AND date = '2026-11-20'"
        )
    assert (
        _week(db, sun)["why"] == "11/20(금) KODEX 200 가격의 저장 시각을 확인하지 못함"
    )


def test_week_after_expected_is_unknown(db):
    got = _week(
        db, datetime(2026, 11, 20, 12, tzinfo=KST)
    )  # 금 장중 — 기대 11/13 인데 판은 11/20
    assert got["state"] == "unknown" and "보다 뒤" in got["why"]


def test_read_rows_inside_snapshot(db):
    w = SN.read_wide(db, None)
    assert w["gate"]["market"]["status"] == "completed" and w["gate"]["error"] is None
    assert w["gate"]["manual"] == {} and w["gate"]["alive"] is False  # 잠금은 늘 확인
    with sqlite3.connect(db) as con:
        con.execute("DROP TABLE market_refresh_state")
    assert "no such table" in SN.read_wide(db, None)["gate"]["error"]


# ── 두 DB 연결: 완료 판을 먼저 읽음 / 갱신이 먼저 시작 ────────


def test_reader_snapshot_first_then_refresh_waits(db, monkeypatch):
    """기록의 읽기 트랜잭션이 열린 동안 시장 갱신의 'running' 커밋은 기다린다 → 판 = 완료 판 그대로(delete 저널)."""
    with sqlite3.connect(db) as con:
        assert con.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    inside, release, wrote = threading.Event(), threading.Event(), {}
    real = GT.read_rows

    def slow(con, d, *rest):  # rest = 서버의 묶음 작업 확인(hold · 명령어는 없음)
        got = real(con, d, *rest)
        inside.set()
        release.wait(10)
        return got

    monkeypatch.setattr(GT, "read_rows", slow)
    out = {}
    reader = threading.Thread(target=lambda: out.update(w=SN.read_wide(db, None)))
    reader.start()
    assert inside.wait(10)

    def writer():
        con = sqlite3.connect(db, timeout=10)
        con.execute(
            "UPDATE market_refresh_state SET last_attempt_status = 'running'"
            " WHERE refresh_scope = 'market_data'"
        )
        con.execute(
            "UPDATE etf_daily_price SET close = 1.0 WHERE ticker = '069500' AND date = '2026-11-20'"
        )
        con.commit()
        wrote["at"] = time.monotonic()
        con.close()

    w = threading.Thread(target=writer)
    w.start()
    time.sleep(0.4)
    assert "at" not in wrote  # 아직 커밋 못 함
    released = time.monotonic()
    release.set()
    reader.join(10)
    w.join(10)
    assert wrote["at"] >= released
    wide = out["w"]
    assert wide["gate"]["market"]["status"] == "completed"
    assert [r.close for r in wide["kodex_full"] if r.date == "2026-11-20"] != [1.0]
    assert (
        GT.week_of_market(
            SN.cut(wide, wide["end"]), datetime(2026, 11, 22, 12, tzinfo=KST), trading
        )["state"]
        == "ready"
    )
    with sqlite3.connect(db) as con:
        assert (
            con.execute(
                "SELECT last_attempt_status FROM market_refresh_state"
            ).fetchone()[0]
            == "running"
        )


def test_refresh_started_first_is_seen_running(db):
    with sqlite3.connect(db) as con:
        con.execute("UPDATE market_refresh_state SET last_attempt_status = 'running'")
    w = SN.read_wide(db, None)
    week = GT.week_of_market(
        SN.cut(w, w["end"]), datetime(2026, 11, 22, 12, tzinfo=KST), trading
    )
    assert GT.judge(w["gate"], week)["code"] == "MARKET_RUNNING"


# ── 수동 명령 쓰기 잠금 · 상태 ─────────────────────────────


def _row(db, scope):
    return TS.read_state(db_path=db, scope=scope)


def test_manual_write_own_state_ok_and_lock_held_inside(db):
    with CW.manual_write(db, CW.KRX_INGEST_SCOPE, own_state=True) as run:
        assert _row(db, "krx_ingest").last_attempt_status == "running"
        assert CW.writer_alive(db) is True
        w = SN.read_wide(db, None)
        assert (
            w["gate"]["manual"]["krx_ingest"]["status"] == "running"
            and w["gate"]["alive"] is True
        )
        run.status = "ok"
    r = _row(db, "krx_ingest")
    assert (
        r.last_attempt_status == "ok"
        and r.last_attempt_finished_at
        and r.last_success_at
    )
    assert CW.writer_alive(db) is False
    assert _row(db, "daily_prices") is None  # 다른 줄은 그대로


@pytest.mark.parametrize("exc", [RuntimeError, KeyboardInterrupt, SystemExit])
def test_manual_write_marks_failed_on_any_exit(db, exc):
    with pytest.raises(exc):
        with CW.manual_write(db, CW.KRX_INGEST_SCOPE, own_state=True):
            raise exc()
    r = _row(db, "krx_ingest")
    assert (
        r.last_attempt_status == "failed" and r.error_summary == f"중단({exc.__name__})"
    )
    assert CW.writer_alive(db) is False


def test_manual_write_without_status_is_failed(db):
    with CW.manual_write(db, CW.KRX_INGEST_SCOPE, own_state=True):
        pass
    assert _row(db, "krx_ingest").last_attempt_status == "failed"


def test_manual_write_not_own_state_closes_left_running(db):
    with CW.manual_write(db, CW.DAILY_PRICES_SCOPE, own_state=False):
        put_manual(db, "daily_prices", status="running", started=AFTER, finished=None)
    r = _row(db, "daily_prices")
    assert r.last_attempt_status == "failed" and r.error_summary == "끝 표시 없이 끝남"
    with CW.manual_write(db, CW.DAILY_PRICES_SCOPE, own_state=False):
        put_manual(db, "daily_prices", status="ok", started=AFTER, finished=AFTER)
    assert (
        _row(db, "daily_prices").last_attempt_status == "ok"
    )  # 명령이 남긴 끝 상태 그대로


def test_second_writer_waits_then_busy(db):
    holder = os.open(CW.lock_path(db), os.O_RDWR | os.O_CREAT)
    fcntl.flock(holder, fcntl.LOCK_EX)
    try:
        assert CW.writer_alive(db) is True
        with pytest.raises(CW.WriterBusy):
            with CW.manual_write(db, CW.KRX_INGEST_SCOPE, own_state=True, wait=0.3):
                pass
        assert _row(db, "krx_ingest") is None  # 잠금을 못 잡으면 상태 줄도 안 씀
    finally:
        os.close(holder)
    with pytest.raises(ValueError):
        with CW.manual_write(db, "market_data", own_state=True):
            pass


def test_killed_writer_is_interrupted_then_cleaned_by_next_refresh(db):
    """강제 종료(SIGKILL) — 잠금은 운영체제가 풀고 running 줄만 남음 → 중단 → 다음 시장 갱신 시작 때 정리 → 통과."""
    code = (
        "import sys, time\n"
        f"sys.path.insert(0, {str(REPO)!r})\n"
        "from pathlib import Path\n"
        "from app.candidate_input_writes import manual_write\n"
        f"with manual_write(Path({str(db)!r}), 'krx_ingest', own_state=True):\n"
        "    print('ready', flush=True)\n"
        "    time.sleep(60)\n"
    )
    p = subprocess.Popen(
        [sys.executable, "-c", code], stdout=subprocess.PIPE, text=True
    )
    try:
        assert p.stdout.readline().strip() == "ready"
        w = SN.read_wide(db, None)
        assert GT.judge(w["gate"], READY)["code"] == "MANUAL_RUNNING"
        assert CW.cleanup_dead(db, "r-x") == []  # 살아 있으면 정리하지 않음
    finally:
        p.kill()
        p.wait(10)
        p.stdout.close()
    w = SN.read_wide(db, None)
    assert (
        w["gate"]["alive"] is False
        and GT.judge(w["gate"], READY)["code"] == "MANUAL_INTERRUPTED"
    )
    assert CW.cleanup_dead(db, "r-next") == ["krx_ingest"]
    r = _row(db, "krx_ingest")
    assert r.last_attempt_status == "failed" and r.error_summary == CW.cleanup_text(
        "r-next"
    )
    put_refresh(  # 같은 초에 시작해 끝난 갱신
        db,
        refresh_id="r-next",
        started=r.last_attempt_finished_at,
        finished=r.last_attempt_finished_at,
    )
    assert GT.judge(SN.read_wide(db, None)["gate"], READY)["code"] == "OK"


def test_cleanup_without_lock_file_cleans_old_style_rows(db):
    put_manual(db, "daily_prices", status="running", started=BEFORE, finished=None)
    assert not CW.lock_path(db).exists()
    assert CW.cleanup_dead(db, "r-y") == ["daily_prices"]
    assert CW.lock_path(db).exists()  # 리뷰 F3 — 정리는 잠금 파일을 만들어 잡은 뒤에만


# ── 시장 갱신 시작 때 정리('running' 을 남기기 전) ──────────


@pytest.fixture
def mrs_db(tmp_path, monkeypatch):
    p = tmp_path / "m" / "market_data.sqlite"
    p.parent.mkdir()
    init_db(p)
    monkeypatch.setattr("app.market_data_store.DEFAULT_DB_PATH", p, raising=True)
    monkeypatch.setattr("app.market_refresh_service.DEFAULT_DB_PATH", p, raising=True)
    MRS.reset_state_for_testing(db_path=p)
    yield p
    MRS.reset_state_for_testing(db_path=p)


def test_refresh_start_cleans_dead_rows_before_running(mrs_db, monkeypatch):
    put_manual(mrs_db, "daily_prices", status="running", started=BEFORE, finished=None)
    seen = []
    real = MRS._persist_current_state

    def persist(p):
        seen.append(_row(p, "daily_prices").error_summary)
        real(p)

    monkeypatch.setattr(MRS, "_persist_current_state", persist)
    got = MRS.start_refresh_job(
        db_path=mrs_db, cooldown_hours=6, thread_runner=lambda r: None
    )
    assert got.status == "accepted"
    assert seen[0] == CW.cleanup_text(
        got.refresh_id
    )  # 첫 'running' 저장 때 이미 정리됨


def test_refresh_start_keeps_live_writer_row(mrs_db):
    put_manual(mrs_db, "krx_ingest", status="running", started=BEFORE, finished=None)
    holder = os.open(CW.lock_path(mrs_db), os.O_RDWR | os.O_CREAT)
    fcntl.flock(holder, fcntl.LOCK_EX)
    try:
        MRS.start_refresh_job(
            db_path=mrs_db, cooldown_hours=6, thread_runner=lambda r: None
        )
    finally:
        os.close(holder)
    assert _row(mrs_db, "krx_ingest").last_attempt_status == "running"


def test_refresh_start_survives_cleanup_failure(mrs_db, monkeypatch):
    def boom(*a, **k):
        raise OSError("x")

    monkeypatch.setattr(MRS, "cleanup_dead", boom)
    assert (
        MRS.start_refresh_job(
            db_path=mrs_db, cooldown_hours=6, thread_runner=lambda r: None
        ).status
        == "accepted"
    )


# ── 수동 명령 두 개가 쓰기 구간을 지나는지 ───────────────────


def _load(name):
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        f"p706_{name}", REPO / "scripts" / f"{name}.py"
    )
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod  # 명령 파일의 dataclass 가 자기 모듈을 찾게
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize(
    "name,cmd,fn,scope",
    [
        ("ingest_krx_timeseries", "benchmark", "_cmd_benchmark", "krx_ingest"),
        ("ingest_krx_timeseries", "etf", "_cmd_etf", "krx_ingest"),
        ("refresh_market_timeseries", "benchmark", "_cmd_benchmark", "daily_prices"),
        ("refresh_market_timeseries", "initial", "_cmd_initial", "daily_prices"),
        (
            "refresh_market_timeseries",
            "incremental",
            "_cmd_incremental",
            "daily_prices",
        ),
    ],
)
def test_manual_commands_write_inside_lock(db, monkeypatch, name, cmd, fn, scope):
    mod = _load(name)
    seen = {}

    def fake(args):
        seen["alive"] = CW.writer_alive(args.db_path)
        seen["db"] = args.db_path
        return 0

    monkeypatch.setattr(mod, fn, fake)
    argv = [cmd, "--db-path", str(db)]
    if name == "ingest_krx_timeseries":
        csv = db.parent / "one.csv"
        csv.write_text(
            "종목코드,일자,종가\n", encoding="utf-8"
        )  # 있는 CSV(없으면 쓰기 구간 밖)
        argv += ["--csv", str(csv), "--price-basis", "x"]
        if cmd == "benchmark":
            argv += ["--benchmark-id", "b", "--benchmark-name", "b"]
    if name == "refresh_market_timeseries" and cmd == "initial":
        argv.append("--all")
    try:
        rc = mod.main(argv)
    except SystemExit as e:  # 인자 형식이 다르면 여기서 알 수 있게
        pytest.fail(f"인자 확인 필요: {e}")
    assert rc == 0 and seen["alive"] is True and Path(seen["db"]) == db
    if scope == "krx_ingest":
        assert _row(db, "krx_ingest").last_attempt_status == "ok"
    assert CW.writer_alive(db) is False


def test_status_command_does_not_take_lock(db, monkeypatch):
    mod = _load("refresh_market_timeseries")
    monkeypatch.setattr(mod, "_cmd_status", lambda args: 0)
    assert mod.main(["status", "--db-path", str(db)]) == 0
    assert not CW.lock_path(db).exists()


# ── 리뷰 F1 · F8 · F3 — 잠금은 늘 · 잠금 없는 정리 금지 · 주 일정 사유 ─────────


def test_live_writer_refused_even_when_row_not_running(db):
    """다른 곳이 잠금 없이 줄을 failed 로 바꿔도(정규화) 살아 있는 쓰기는 판정이 거부한다."""
    with CW.manual_write(db, CW.DAILY_PRICES_SCOPE, own_state=False):
        put_manual(db, "daily_prices", status="failed", started=BEFORE, finished=BEFORE)
        put_refresh(db)  # 그 뒤 완료된 시장 갱신(수동 줄 끝 BEFORE 보다 뒤에 시작)
        got = GT.judge(SN.read_wide(db, None)["gate"], READY)
        assert (
            got["code"] == "MANUAL_RUNNING"
            and got["detail"] == "수동 수집 쓰기 잠금이 잡혀 있음"
        )
    assert GT.judge(SN.read_wide(db, None)["gate"], READY)["code"] == "OK"


def test_normalize_skips_live_writer_row(db):
    """status 명령 · ML 근거 갱신의 정규화 — 살아 있는 수동 명령의 running 줄은 바꾸지 않는다."""
    holder = os.open(CW.lock_path(db), os.O_RDWR | os.O_CREAT)
    fcntl.flock(holder, fcntl.LOCK_EX)
    try:
        put_manual(db, "daily_prices", status="running", started=BEFORE, finished=None)
        assert TS.normalize_running_to_failed(db_path=db) is False
        assert _row(db, "daily_prices").last_attempt_status == "running"
    finally:
        os.close(holder)
    assert (
        TS.normalize_running_to_failed(db_path=db) is True
    )  # 프로세스가 없으면 기존대로 정리
    assert _row(db, "daily_prices").last_attempt_status == "failed"


def test_status_command_does_not_change_live_writer_row(db, monkeypatch):
    mod = _load("refresh_market_timeseries")
    with CW.manual_write(db, CW.DAILY_PRICES_SCOPE, own_state=False):
        put_manual(db, "daily_prices", status="running", started=AFTER, finished=None)
        assert mod.main(["status", "--db-path", str(db)]) == 0
        assert _row(db, "daily_prices").last_attempt_status == "running"


def test_week_gap_reason_text():
    got = GT.judge(
        rows(), {**NOT_READY, "kind": "gap", "why": "주 일정을 확인하지 못함(x)"}
    )
    assert got["text"] == "이번 주 자료의 주 일정을 확인하지 못했습니다"
    assert got["next"] == GT.TEXTS["UNKNOWN"][1]
    price = GT.judge(rows(), {**NOT_READY, "kind": "price"})
    assert price["text"] == "11/20(금) 장 마감 뒤 가격이 아직 없습니다"


def test_cooldown_note_on_refresh_advice():
    for code in ("MARKET_NOT_DONE", "MANUAL_INTERRUPTED", "MANUAL_AFTER"):
        assert GT.COOLDOWN in GT.TEXTS[code][1]


def test_manual_write_creates_missing_db_folder(tmp_path):
    """검증 r1 F3 — 시세 DB 폴더가 아직 없어도 잠금 · 상태를 쓴다(기존 init_db 와 같이 폴더를 만듦)."""
    db = tmp_path / "없음" / "market" / "market_data.sqlite"
    with CW.manual_write(db, CW.KRX_INGEST_SCOPE, own_state=True) as run:
        run.status = "ok"
    assert (
        CW.lock_path(db).exists() and _row(db, "krx_ingest").last_attempt_status == "ok"
    )
    other = tmp_path / "또없음" / "market_data.sqlite"
    assert CW.cleanup_dead(other, "r") == [] and CW.lock_path(other).exists()


# ── r1 정정 검토 — 미래 시각 · 줄 순서 · 보통 파일이 아닌 잠금 자리 ─────────

NOW = datetime(2026, 11, 30, 5, 0, tzinfo=timezone.utc)
FUTURE = {
    **M,
    "started_at": "2027-01-05T00:00:00Z",
    "finished_at": "2027-01-05T00:05:00Z",
}


@pytest.mark.parametrize(
    "r,code_without_now",
    [
        (
            rows(
                market=FUTURE,
                manual={
                    "krx_ingest": man(
                        started="2026-11-30T03:00:00Z", finished="2026-11-30T03:10:00Z"
                    )
                },
            ),
            "OK",
        ),
        (
            rows(
                manual={
                    "daily_prices": man(
                        started="2026-11-22T00:00:00Z", finished="2027-01-01T00:00:00Z"
                    )
                }
            ),
            "MANUAL_AFTER",
        ),
    ],
)
def test_future_times_are_unknown_when_request_time_given(r, code_without_now):
    assert (
        GT.judge(r, READY)["code"] == code_without_now
    )  # 시각을 모르면 앞 판정 그대로
    assert GT.judge(r, READY, NOW)["code"] == "UNKNOWN"


@pytest.mark.parametrize(
    "manual",
    [
        {"daily_prices": man(status="paused"), "krx_ingest": man(finished=AFTER)},
        {"daily_prices": man(finished=AFTER), "krx_ingest": man(status="paused")},
        {"daily_prices": man(finished=AFTER), "krx_ingest": man(started=None)},
    ],
)
def test_manual_unknown_wins_regardless_of_row_order(manual):
    assert GT.judge(rows(manual=manual), READY)["code"] == "UNKNOWN"


def _quick(fn):
    """멈추면 실패(FIFO 자리에서 멈추지 않는지) — 3초 안에 끝나야 함."""
    out = {}

    def run():
        try:
            out["v"] = fn()
        except BaseException as e:  # noqa: BLE001
            out["e"] = e

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(3)
    assert not t.is_alive(), "멈춤"
    return out


def test_lock_slot_that_is_not_a_file_is_unknown_and_never_hangs(db):
    os.mkfifo(CW.lock_path(db))
    got = _quick(lambda: CW.writer_alive(db))
    assert isinstance(got.get("e"), OSError)
    w = _quick(lambda: SN.read_wide(db, None))["v"]
    assert w["gate"]["error"] and GT.judge(w["gate"], READY)["code"] == "UNKNOWN"
    busy = _quick(
        lambda: CW.manual_write(db, CW.KRX_INGEST_SCOPE, own_state=True).__enter__()
    )
    assert isinstance(busy.get("e"), CW.WriterBusy)
    assert isinstance(_quick(lambda: CW.cleanup_dead(db, "r")).get("e"), CW.WriterBusy)
    put_manual(db, "daily_prices", status="running", started=BEFORE, finished=None)
    assert _quick(lambda: TS.normalize_running_to_failed(db_path=db))["v"] is False
    assert _row(db, "daily_prices").last_attempt_status == "running"


def test_read_error_detail_stays_within_200_chars():
    """읽기 오류 문구(200자)에 앞말이 붙어도 세부 문구는 200자까지(반박 검토 r2)."""
    got = GT.judge(rows(None, error="E" * 200), READY)
    assert got["code"] == "UNKNOWN" and got["detail"].startswith("읽지 못함 · ")
    assert len(got["detail"]) == 200
