"""POC5-12-MAINT-01 — VIX 마지막 저장일 재수신 차이 예외(설계 V1 §3 · §5 · PLAN V1 §3 · §4 · §6 ·
설계자 PLAN 판정 2026-12-18 §2 · §3 · §4).

격리 DB(tmp) · 가짜 수집기(`sys.modules['FinanceDataReader']` 교체)만 쓴다. 외부 호출 0 · 라이브 DB 0.
차이 근거 파일은 DB 옆(`tmp`)에 생기므로 실운영 기록(`state/market/`)에 쓰지 않는다.

가짜 수집기는 실측한 경계를 흉내 낸다: 조회 시작(마지막 저장일 다음 날 00:00 KST)은 UTC 로 그 전날
미국 세션 중이라 자료원이 **시작 전날 행을 함께** 돌려준다(PLAN §2 · 판정 Q3).
"""

from __future__ import annotations

import json
import math
import sqlite3
import subprocess
import sys
import types
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest

from app import market_benchmark_batch, market_benchmark_store, market_refresh_service
from app import pc_prevday_fill as pf
from app.market_benchmark_batch import refresh_benchmarks, refresh_vix
from app.market_benchmark_store import init_benchmark_db
from app.pc_vix_refresh import VIX_STEP_FAILED_TEXT, refresh_pc_vix
from scripts._market_refresh import vix_ingest
from scripts._market_refresh.vix_ingest import RECHECK_RECORD_NAME, recheck_record_path

OLD_1117 = ("2026-11-17", 25.459999084472656, "2026-11-17T23:10:33Z")
OLD_1118 = ("2026-11-18", 24.690000534057617, "2026-11-18T23:10:29Z")
NEW_1118 = 24.559999465942383  # 맥북 값 = 자료원 재수신 값
LATER = {"2026-11-19": 23.1, "2026-11-20": 22.4, "2026-11-23": 21.0}
SERIES = {"2026-11-17": OLD_1117[1], "2026-11-18": NEW_1118, **LATER}
TODAY = date(2026, 11, 24)  # 한국 11/24(화) 08:10 — 미국 11/23 마감 뒤
ISO_Z = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$"


class YahooLike:
    """가짜 `fdr.DataReader('VIX', start, end)` — 시작 전날 ~ 끝 날짜의 평일 행만(경계 실측 흉내)."""

    def __init__(
        self, series: dict[str, float] | None = None, raises=None, empty=False
    ):
        self.series = dict(series or {})
        self.raises = raises
        self.empty = empty
        self.calls: list[tuple[str, date, date]] = []

    def __call__(self, symbol, start, end):
        self.calls.append((symbol, start, end))
        if self.raises is not None:
            raise self.raises
        if self.empty:
            return pd.DataFrame({"Close": []})
        lo = (start - timedelta(days=1)).isoformat()
        days = sorted(d for d in self.series if lo <= d <= end.isoformat())
        idx = pd.to_datetime(days)
        return pd.DataFrame({"Close": [self.series[d] for d in days]}, index=idx)


@pytest.fixture
def fdr(monkeypatch: pytest.MonkeyPatch):
    def install(reader: YahooLike) -> YahooLike:
        monkeypatch.setitem(
            sys.modules, "FinanceDataReader", types.SimpleNamespace(DataReader=reader)
        )
        return reader

    return install


@pytest.fixture
def today(monkeypatch: pytest.MonkeyPatch):
    def install(d: date) -> None:
        class _D(date):
            @classmethod
            def today(cls):  # noqa: D401
                return d

        monkeypatch.setattr(vix_ingest, "date", _D)

    install(TODAY)
    return install


def _seed(db: Path, rows=(OLD_1117, OLD_1118), source: str = "FDR_VIX") -> None:
    init_benchmark_db(db)
    con = sqlite3.connect(str(db))
    try:
        con.executemany(
            "INSERT INTO market_benchmark_daily_price VALUES ('VIX','VIX',?,?,?,?)",
            [(d, c, source, at) for d, c, at in rows],
        )
        con.commit()
    finally:
        con.close()


def _rows(db: Path) -> list[tuple]:
    con = sqlite3.connect(str(db))
    try:
        return con.execute(
            "SELECT benchmark_id, benchmark_name, date, close, source, created_at "
            "FROM market_benchmark_daily_price WHERE benchmark_id='VIX' ORDER BY date"
        ).fetchall()
    finally:
        con.close()


def _records(db: Path) -> list[dict]:
    path = recheck_record_path(db)
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]


def _db(tmp_path: Path, name: str = "market_data.sqlite") -> Path:
    d = tmp_path / "market"
    d.mkdir()
    return d / name


# ── AC1 — 11/18 기존 행 보존 · 차이 근거 · 이후 거래일 적재 ─────────────────────
def test_ac1_latest_difference_keeps_row_records_then_appends(
    tmp_path, fdr, today, capsys
) -> None:
    db = _db(tmp_path)
    _seed(db)
    before = _rows(db)
    reader = fdr(YahooLike(SERIES))
    res = refresh_vix(db_path=db)  # OCI 08:10 배치와 같은 호출(max_date 없음)

    assert reader.calls == [("VIX", date(2026, 11, 19), TODAY)]
    assert res["status"] == "ok" and res["exit_code"] == 0 and res["error"] is None
    assert res["as_of_date"] == "2026-11-23"
    assert res["reason"] == "recheck_differs_appended"
    assert res["written"] == 3
    assert res["written_range"] == ["2026-11-19", "2026-11-23"]
    rc = res["recheck"]
    assert (rc["date"], rc["source"], rc["old_close"], rc["old_created_at"]) == (
        "2026-11-18",
        "FDR_VIX",
        OLD_1118[1],
        OLD_1118[2],
    )
    assert rc["new_close"] == NEW_1118 and rc["differs"] is True
    assert rc["record_path"] == str(db.parent / RECHECK_RECORD_NAME)
    assert pd.Series([rc["rechecked_at"]]).str.match(ISO_Z).all()

    after = _rows(db)
    assert after[:2] == before  # 11/17 · 11/18 행 6칸 그대로
    new = after[2:]
    assert [(r[2], r[3], r[4]) for r in new] == [
        ("2026-11-19", 23.1, "FDR_VIX"),
        ("2026-11-20", 22.4, "FDR_VIX"),
        ("2026-11-23", 21.0, "FDR_VIX"),
    ]
    # 뒤늦게 채운 행의 created_at = 실제 적재 시각(관측일과 다름 · 당시 수집처럼 보이지 않음)
    assert all(r[5] >= rc["rechecked_at"] and not r[5].startswith(r[2]) for r in new)
    assert len({r[5] for r in new}) == 1

    recs = _records(db)
    assert len(recs) == 1
    r0 = recs[0]
    assert r0["kind"] == "vix_recheck_difference" and r0["series"] == "VIX"
    assert (r0["date"], r0["source"]) == ("2026-11-18", "FDR_VIX")
    assert (r0["old_close"], r0["old_created_at"]) == (OLD_1118[1], OLD_1118[2])
    assert (r0["new_close"], r0["rechecked_at"]) == (NEW_1118, rc["rechecked_at"])
    assert (r0["fetch_start"], r0["fetch_end"], r0["max_date"]) == (
        "2026-11-19",
        "2026-11-24",
        None,
    )
    out = capsys.readouterr().out
    assert "[vix] latest-day recheck differs: series=VIX date=2026-11-18" in out
    assert "old=24.690000534057617 (stored 2026-11-18T23:10:29Z)" in out
    assert "new=24.559999465942383" in out
    assert "written=3 range=2026-11-19~2026-11-23" in out
    assert "reason=recheck_differs_appended" in out


def test_ac1_record_and_rows_survive_recall_and_new_process(
    tmp_path, fdr, today
) -> None:
    """판정 §2 — 재호출 · 서비스 재시작(새 프로세스)에서도 근거 파일과 기존 행이 남는다."""
    db = _db(tmp_path)
    _seed(db)
    fdr(YahooLike(SERIES))
    assert refresh_vix(db_path=db)["reason"] == "recheck_differs_appended"
    snapshot = _rows(db)
    # 재호출: 마지막 저장일이 11/23 으로 옮겨 11/18 은 다시 보지 않는다(근거 줄 · 행 변화 0).
    res = refresh_vix(db_path=db)
    assert res["reason"] == "no_new_rows" and res["written"] == 0
    assert res["recheck"]["date"] == "2026-11-23" and res["recheck"]["differs"] is False
    assert _rows(db) == snapshot and len(_records(db)) == 1
    # 새 프로세스(메모리 공유 없음)가 디스크에서 같은 내용을 읽는다.
    code = (
        "import json,sqlite3,sys;"
        "db,rec=sys.argv[1],sys.argv[2];"
        "c=sqlite3.connect(db);"
        'r=c.execute("SELECT close,source,created_at FROM market_benchmark_daily_price '
        "WHERE benchmark_id='VIX' AND date='2026-11-18'\").fetchone();"
        'n=c.execute("SELECT COUNT(*) FROM market_benchmark_daily_price '
        "WHERE benchmark_id='VIX'\").fetchone()[0];"
        "lines=open(rec,encoding='utf-8').read().splitlines();"
        "print(json.dumps({'row':list(r),'n':n,'new':json.loads(lines[0])['new_close'],"
        "'lines':len(lines)}))"
    )
    out = subprocess.run(
        [sys.executable, "-I", "-c", code, str(db), str(recheck_record_path(db))],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    got = json.loads(out)
    assert got == {
        "row": [OLD_1118[1], "FDR_VIX", OLD_1118[2]],
        "n": 5,
        "new": NEW_1118,
        "lines": 1,
    }


# ── AC2 — 같은 값 · 같은 차이 재수신 · 이후 자료 없음 · 중복 실행 · 실패 재시도 ─────
def test_ac2_same_value_recheck_writes_no_record(tmp_path, fdr, today) -> None:
    db = _db(tmp_path)
    _seed(db)
    fdr(YahooLike({**SERIES, "2026-11-18": OLD_1118[1]}))
    res = refresh_vix(db_path=db)
    assert res["reason"] == "appended" and res["written"] == 3
    assert res["recheck"]["differs"] is False and "record_path" not in res["recheck"]
    assert not recheck_record_path(db).exists()


def test_ac2_same_difference_without_new_rows_records_each_time_rows_kept(
    tmp_path, fdr, today
) -> None:
    db = _db(tmp_path)
    _seed(db)
    before = _rows(db)
    fdr(YahooLike({"2026-11-18": NEW_1118}))
    for n in (1, 2):
        res = refresh_vix(db_path=db)
        assert res["status"] == "ok" and res["exit_code"] == 0
        assert res["reason"] == "recheck_differs_no_new_rows"
        assert res["written"] == 0 and "written_range" not in res
        assert res["as_of_date"] == "2026-11-18"  # 0건 정상 반환 ≠ 최신성 충족(판정 §3)
        assert _rows(db) == before
        assert len(_records(db)) == n
    a, b = _records(db)
    assert a["new_close"] == b["new_close"] == NEW_1118


def test_ac2_same_response_twice_after_recovery_no_duplicates(
    tmp_path, fdr, today
) -> None:
    db = _db(tmp_path)
    _seed(db)
    fdr(YahooLike(SERIES))
    refresh_vix(db_path=db)
    first = _rows(db)
    second = refresh_vix(db_path=db)
    assert second["status"] == "ok" and second["written"] == 0
    assert _rows(db) == first
    assert len(first) == len({r[2] for r in first}) == 5


def test_ac2_db_failure_then_retry_appends_once(
    tmp_path, fdr, today, monkeypatch
) -> None:
    db = _db(tmp_path)
    _seed(db)
    before = _rows(db)
    fdr(YahooLike(SERIES))
    real = market_benchmark_store.fill_empty_benchmark_dates

    def boom(**kw):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(market_benchmark_store, "fill_empty_benchmark_dates", boom)
    res = refresh_vix(db_path=db)
    assert res["status"] == "failed" and "OperationalError" in res["error"]
    assert res["reason"] == "db_write_failed"
    assert "written" not in res and "written_range" not in res
    assert res["as_of_date"] == "2026-11-18"  # 기준일 = 실제 저장 그대로(PLAN AC3)
    assert _rows(db) == before
    assert len(_records(db)) == 1  # 근거는 새 날짜 저장 전에 남는다
    monkeypatch.setattr(market_benchmark_store, "fill_empty_benchmark_dates", real)
    res = refresh_vix(db_path=db)
    assert res["reason"] == "recheck_differs_appended" and res["written"] == 3
    after = _rows(db)
    assert after[:2] == before and len(after) == len({r[2] for r in after}) == 5
    assert len(_records(db)) == 2


# ── AC3 — 예외 밖 충돌 · 잘못된 값 · 미확정 날짜 · 실패는 기존 계약 ─────────────
def test_ac3_conflict_on_other_date_fails_without_record(tmp_path, fdr, today) -> None:
    db = _db(tmp_path)
    _seed(db)
    before = _rows(db)

    class Wide(YahooLike):
        def __call__(self, symbol, start, end):
            return super().__call__(symbol, start - timedelta(days=1), end)

    fdr(Wide({**SERIES, "2026-11-17": 99.0}))  # 11/17 = 마지막 저장일이 아님
    res = refresh_vix(db_path=db)
    assert res["status"] == "failed" and res["exit_code"] == 2
    assert res["reason"] == "conflict_other_date"
    assert _rows(db) == before and not recheck_record_path(db).exists()


@pytest.mark.parametrize("source", ["TEST", "FDR_VIX_OLD"])
def test_ac3_latest_difference_with_other_source_fails(
    tmp_path, fdr, today, source
) -> None:
    db = _db(tmp_path)
    _seed(db, source=source)
    before = _rows(db)
    fdr(YahooLike(SERIES))
    res = refresh_vix(db_path=db)
    assert (res["status"], res["exit_code"]) == ("failed", 2)
    assert res["reason"] == "conflict_latest_ineligible"
    assert res["recheck"]["source"] == source and res["recheck"]["differs"] is True
    assert _rows(db) == before and not recheck_record_path(db).exists()


def test_ac3_infinite_new_value_on_latest_is_not_exempt(tmp_path, fdr, today) -> None:
    db = _db(tmp_path)
    _seed(db)
    before = _rows(db)
    fdr(YahooLike({**SERIES, "2026-11-18": math.inf}))
    res = refresh_vix(db_path=db)
    assert res["reason"] == "conflict_latest_ineligible" and res["exit_code"] == 2
    assert _rows(db) == before and not recheck_record_path(db).exists()


def test_ac3_infinite_stored_value_on_latest_is_not_exempt(
    tmp_path, fdr, today
) -> None:
    """기존 행 값도 유한한 양수여야 예외다(판정 §3). 저장된 inf 는 기존 실패 계약."""
    db = _db(tmp_path)
    _seed(db, rows=(OLD_1117, (OLD_1118[0], math.inf, OLD_1118[2])))
    before = _rows(db)
    fdr(YahooLike(SERIES))
    res = refresh_vix(db_path=db)
    assert (res["reason"], res["exit_code"]) == ("conflict_latest_ineligible", 2)
    assert _rows(db) == before and not recheck_record_path(db).exists()


@pytest.mark.parametrize("bad", [math.nan, 0.0, -1.0])
def test_ac3_invalid_latest_value_is_dropped_by_existing_filter(
    tmp_path, fdr, today, bad
) -> None:
    db = _db(tmp_path)
    _seed(db)
    fdr(YahooLike({**SERIES, "2026-11-18": bad}))
    res = refresh_vix(db_path=db)
    assert res["reason"] == "appended" and res["written"] == 3
    assert "recheck" not in res and not recheck_record_path(db).exists()
    assert _rows(db)[1] == (
        "VIX",
        "VIX",
        OLD_1118[0],
        OLD_1118[1],
        "FDR_VIX",
        OLD_1118[2],
    )


def test_ac3_pc_unsettled_us_day_is_not_stored_but_difference_is(
    tmp_path, fdr, today
) -> None:
    db = _db(tmp_path)
    _seed(db)
    fdr(YahooLike(SERIES))
    # 한국 11/24 01:00 = 미국 동부 11/23(월) 11:00(장중) → 마감이 지난 마지막 날짜 11/22
    # (`last_settled_us_date` 는 주말을 거르지 않는다 · 그날 행이 없을 뿐) → 11/23 행은 저장 안 함
    now = datetime(2026, 11, 23, 16, 0, tzinfo=timezone.utc)
    assert refresh_pc_vix(db_path=db, now_utc=now) is None
    dates = [r[2] for r in _rows(db)]
    assert dates == ["2026-11-17", "2026-11-18", "2026-11-19", "2026-11-20"]
    rec = _records(db)
    assert len(rec) == 1 and rec[0]["max_date"] == "2026-11-22"


@pytest.mark.parametrize(
    ("reader", "reason"),
    [
        (YahooLike(raises=RuntimeError("boom")), "fetch_failed"),
        (YahooLike(empty=True), "empty_response"),
    ],
)
def test_ac3_fetch_failure_or_empty_keeps_rows(
    tmp_path, fdr, today, reader, reason
) -> None:
    db = _db(tmp_path)
    _seed(db)
    before = _rows(db)
    fdr(reader)
    res = refresh_vix(db_path=db)
    assert (res["status"], res["exit_code"], res["reason"]) == ("failed", 2, reason)
    assert res["as_of_date"] == "2026-11-18"
    assert _rows(db) == before and not recheck_record_path(db).exists()


def test_ac3_record_write_failure_writes_no_new_rows(
    tmp_path, fdr, today, monkeypatch, capsys
) -> None:
    db = _db(tmp_path)
    _seed(db)
    before = _rows(db)
    fdr(YahooLike(SERIES))

    def fail(path, payload):
        raise OSError("read-only file system")

    monkeypatch.setattr(vix_ingest, "_append_record", fail)
    res = refresh_vix(db_path=db)
    assert (res["status"], res["exit_code"]) == ("failed", 2)
    assert res["reason"] == "recheck_record_failed"
    assert "record_path" not in res["recheck"] and "written" not in res
    assert _rows(db) == before
    assert "difference record could not be saved" in capsys.readouterr().err


def test_ac3_unwritable_record_path_is_record_failure(tmp_path, fdr, today) -> None:
    """근거 파일 자리를 쓸 수 없으면(같은 이름의 폴더) 실제 쓰기 실패 경로로 0건이다."""
    db = _db(tmp_path)
    _seed(db)
    before = _rows(db)
    recheck_record_path(db).mkdir()  # 같은 이름의 폴더 → open(..., 'a') 실패
    fdr(YahooLike(SERIES))
    res = refresh_vix(db_path=db)
    assert res["reason"] == "recheck_record_failed" and res["exit_code"] == 2
    assert _rows(db) == before


def test_ac3_readback_counts_only_matching_rows(
    tmp_path, fdr, today, monkeypatch
) -> None:
    db = _db(tmp_path)
    _seed(db)
    fdr(YahooLike(SERIES))
    real = market_benchmark_store.fill_empty_benchmark_dates

    def skew(**kw):
        rows = list(kw.pop("rows"))
        return real(rows=[rows[0]] + [(d, c + 1.0) for d, c in rows[1:]], **kw)

    monkeypatch.setattr(market_benchmark_store, "fill_empty_benchmark_dates", skew)
    res = refresh_vix(db_path=db)
    assert (res["status"], res["reason"]) == ("failed", "readback_mismatch")
    assert res["written"] == 1 and res["written_range"] == ["2026-11-19", "2026-11-19"]


def test_ac3_readback_exception_after_commit_is_failed_with_own_reason(
    tmp_path, fdr, today, monkeypatch
) -> None:
    """저장은 끝났는데 다시 읽기가 예외 — 성공으로 보고하지 않고 쓰기 실패와 사유로 가른다."""
    db = _db(tmp_path)
    _seed(db)
    fdr(YahooLike(SERIES))
    real = market_benchmark_store.fetch_existing_benchmark_close_map
    seen = {"n": 0}

    def locked_on_readback(*a, **kw):
        seen["n"] += 1
        if seen["n"] == 2:  # 1회 = 비교용 · 2회 = 저장 뒤 다시 읽기
            raise sqlite3.OperationalError("database is locked")
        return real(*a, **kw)

    monkeypatch.setattr(
        market_benchmark_store,
        "fetch_existing_benchmark_close_map",
        locked_on_readback,
    )
    res = refresh_vix(db_path=db)
    assert res["status"] == "failed" and "database is locked" in res["error"]
    assert res["reason"] == "readback_failed"
    assert "written" not in res and "written_range" not in res
    assert [r[2] for r in _rows(db)][-1] == "2026-11-23"  # 실제로는 저장됐다
    assert res["as_of_date"] == "2026-11-23"  # 기준일 = 지금 실제 저장
    assert len(_records(db)) == 1


@pytest.mark.parametrize(
    "dup",
    [
        [("2026-11-18", NEW_1118), ("2026-11-18", OLD_1118[1])],  # 마지막 저장일 두 값
        [("2026-11-19", 23.1), ("2026-11-19", 23.5)],  # 새 날짜 두 값
    ],
)
def test_ac3_same_date_twice_with_different_values_writes_nothing(
    tmp_path, fdr, today, dup
) -> None:
    db = _db(tmp_path)
    _seed(db)
    before = _rows(db)
    rows = [("2026-11-18", NEW_1118), *dup, ("2026-11-20", 22.4)]
    idx = pd.to_datetime([d for d, _ in rows])
    frame = pd.DataFrame({"Close": [c for _, c in rows]}, index=idx)
    fdr(lambda symbol, start, end: frame)
    res = refresh_vix(db_path=db)
    assert (res["status"], res["exit_code"]) == ("failed", 2)
    assert res["reason"] == "duplicate_date_conflict"
    assert res["as_of_date"] == "2026-11-18"
    assert _rows(db) == before and _records(db) == []


def test_ac3_same_date_twice_with_same_value_counts_once(tmp_path, fdr, today) -> None:
    db = _db(tmp_path)
    _seed(db)
    rows = [
        ("2026-11-18", NEW_1118),
        ("2026-11-18", NEW_1118),
        ("2026-11-19", 23.1),
        ("2026-11-19", 23.1),
    ]
    idx = pd.to_datetime([d for d, _ in rows])
    frame = pd.DataFrame({"Close": [c for _, c in rows]}, index=idx)
    fdr(lambda symbol, start, end: frame)
    res = refresh_vix(db_path=db)
    assert (res["status"], res["reason"]) == ("ok", "recheck_differs_appended")
    assert res["written"] == 1 and res["written_range"] == ["2026-11-19", "2026-11-19"]
    assert len(_rows(db)) == 3 and len(_records(db)) == 1


# ── 검증 r1 F1 — 비교 뒤 다른 실행이 먼저 저장한 값을 덮지 않는다 · F2 — 구간 = 실제 저장 ─────
B_AT = "2026-11-24T00:00:01Z"  # 다른 실행(B)의 적재 시각


def _store_other_run(con: sqlite3.Connection, day: str, close: float) -> None:
    con.execute(
        "INSERT INTO market_benchmark_daily_price VALUES ('VIX','VIX',?,?,'FDR_VIX',?)",
        (day, close, B_AT),
    )


def _other_run_before_write(monkeypatch, db: Path, days: dict[str, float]) -> None:
    """A 의 비교가 끝난 뒤 · 쓰기 직전에 B 가 저장을 끝낸다(검증자 재현 순서)."""
    real = market_benchmark_store.fill_empty_benchmark_dates

    def interleave(**kw):
        con = sqlite3.connect(str(db))
        try:
            for day, close in days.items():
                _store_other_run(con, day, close)
            con.commit()
        finally:
            con.close()
        return real(**kw)

    monkeypatch.setattr(
        market_benchmark_store, "fill_empty_benchmark_dates", interleave
    )


def test_f1_other_run_different_value_after_check_is_kept(
    tmp_path, fdr, today, monkeypatch
) -> None:
    db = _db(tmp_path)
    _seed(db)
    fdr(YahooLike(SERIES))
    _other_run_before_write(monkeypatch, db, {"2026-11-19": 23.2})
    res = refresh_vix(db_path=db)
    assert (res["status"], res["exit_code"]) == ("failed", 2)
    assert res["reason"] == "conflict_at_write"
    assert "written" not in res and "written_range" not in res
    rows = _rows(db)
    assert [r[2] for r in rows] == ["2026-11-17", "2026-11-18", "2026-11-19"]  # A 0행
    assert rows[2] == ("VIX", "VIX", "2026-11-19", 23.2, "FDR_VIX", B_AT)
    assert rows[1] == ("VIX", "VIX", OLD_1118[0], OLD_1118[1], "FDR_VIX", OLD_1118[2])
    assert res["as_of_date"] == "2026-11-19"
    assert len(_records(db)) == 1  # 11/18 차이 근거는 쓰기 전에 남았다


def test_f1_other_run_same_value_is_skipped_and_not_counted(
    tmp_path, fdr, today, monkeypatch, capsys
) -> None:
    db = _db(tmp_path)
    _seed(db)
    fdr(YahooLike(SERIES))
    _other_run_before_write(monkeypatch, db, {"2026-11-19": LATER["2026-11-19"]})
    res = refresh_vix(db_path=db)
    assert (res["status"], res["reason"]) == ("ok", "recheck_differs_appended")
    assert res["written"] == 2 and res["written_range"] == ["2026-11-20", "2026-11-23"]
    rows = _rows(db)
    assert rows[2] == (
        "VIX",
        "VIX",
        "2026-11-19",
        23.1,
        "FDR_VIX",
        B_AT,
    )  # B 시각 그대로
    assert [r[2] for r in rows][3:] == ["2026-11-20", "2026-11-23"]
    assert "same_by_other_run=1" in capsys.readouterr().out


def test_f1_other_run_filled_every_date_reports_no_new_rows(
    tmp_path, fdr, today, monkeypatch
) -> None:
    db = _db(tmp_path)
    _seed(db)
    fdr(YahooLike(SERIES))
    _other_run_before_write(monkeypatch, db, dict(LATER))
    res = refresh_vix(db_path=db)
    assert (res["status"], res["reason"]) == ("ok", "recheck_differs_no_new_rows")
    assert res["written"] == 0 and res["written_range"] is None
    assert {r[5] for r in _rows(db)[2:]} == {B_AT}


def test_f1_recheck_runs_inside_the_write_lock(
    tmp_path, fdr, today, monkeypatch
) -> None:
    """B 가 쓰기 잠금을 쥔 채 다른 값을 넣는 중 → A 는 잠금을 기다렸다가 커밋된 값을 보고 멈춘다."""
    import threading
    import time

    db = _db(tmp_path)
    _seed(db)
    fdr(YahooLike(SERIES))
    holder = sqlite3.connect(str(db), isolation_level=None)
    holder.execute("BEGIN IMMEDIATE")
    _store_other_run(
        holder, "2026-11-19", 23.2
    )  # 아직 커밋 전 — A 의 비교에는 안 보인다
    real = market_benchmark_store.fill_empty_benchmark_dates
    entered = threading.Event()

    def spy(**kw):
        entered.set()
        return real(**kw)

    monkeypatch.setattr(market_benchmark_store, "fill_empty_benchmark_dates", spy)
    out: dict = {}
    worker = threading.Thread(target=lambda: out.update(res=refresh_vix(db_path=db)))
    worker.start()
    try:
        assert entered.wait(10)
        time.sleep(0.3)
        assert worker.is_alive()  # 쓰기 잠금을 기다리는 중
    finally:
        holder.execute("COMMIT")
        holder.close()
    worker.join(10)
    assert not worker.is_alive()
    assert out["res"]["reason"] == "conflict_at_write"
    assert _rows(db)[2] == ("VIX", "VIX", "2026-11-19", 23.2, "FDR_VIX", B_AT)
    assert len(_rows(db)) == 3


def test_f1_store_fills_only_empty_dates_and_conflict_writes_nothing(tmp_path) -> None:
    db = _db(tmp_path)
    _seed(db, rows=(("2026-11-19", None, "x"), ("2026-11-20", 0.0, "x"), OLD_1118))
    kw = dict(benchmark_id="VIX", benchmark_name="VIX", source="FDR_VIX", db_path=db)
    fill = market_benchmark_store.fill_empty_benchmark_dates
    before = _rows(db)
    out = fill(
        rows=[("2026-11-19", 23.1), ("2026-11-23", 21.0), ("2026-11-18", 9.9)], **kw
    )
    assert out == {"written": [], "same": [], "conflicts": ["2026-11-18"]}
    assert _rows(db) == before  # 빈 날짜도 쓰지 않는다(한 트랜잭션)
    out = fill(
        rows=[
            ("2026-11-19", 23.1),
            ("2026-11-20", 22.4),
            ("2026-11-18", OLD_1118[1]),
            ("2026-11-23", 21.0),
        ],
        **kw,
    )
    assert out == {
        "written": ["2026-11-19", "2026-11-20", "2026-11-23"],
        "same": ["2026-11-18"],
        "conflicts": [],
    }
    rows = {r[2]: r for r in _rows(db)}
    assert (
        rows["2026-11-18"] == before[0]
    )  # NULL · 0 은 예전처럼 채우고 같은 값은 그대로
    assert rows["2026-11-19"][3:5] == (23.1, "FDR_VIX")
    assert rows["2026-11-20"][3:5] == (22.4, "FDR_VIX")


def test_f2_written_range_is_actual_stored_span_for_unsorted_response(
    tmp_path, fdr, today, capsys
) -> None:
    db = _db(tmp_path)
    _seed(db)
    rows = [
        ("2026-11-23", 21.0),
        ("2026-11-18", NEW_1118),
        ("2026-11-19", 23.1),
        ("2026-11-20", 22.4),
    ]
    idx = pd.to_datetime([d for d, _ in rows])
    frame = pd.DataFrame({"Close": [c for _, c in rows]}, index=idx)
    fdr(lambda symbol, start, end: frame)
    res = refresh_vix(db_path=db)
    assert (res["status"], res["written"]) == ("ok", 3)
    assert res["written_range"] == ["2026-11-19", "2026-11-23"]
    assert "range=2026-11-19~2026-11-23" in capsys.readouterr().out


# ── AC4 — 다섯 경로가 같은 규칙 · 같은 기록 ────────────────────────────────────
def _assert_recovered(db: Path, last: str) -> None:
    rows = _rows(db)
    assert rows[1] == ("VIX", "VIX", OLD_1118[0], OLD_1118[1], "FDR_VIX", OLD_1118[2])
    assert rows[-1][2] == last
    recs = _records(db)
    assert len(recs) == 1 and recs[0]["old_close"] == OLD_1118[1]
    assert recs[0]["new_close"] == NEW_1118


def test_ac4_oci_benchmark_stage_records_vix_result(
    tmp_path, fdr, today, monkeypatch
) -> None:
    """OCI 08:10 — `_benchmark_stage` 의 record(실행 끝 JSON)에 VIX 칸이 그대로 실린다."""
    from scripts import run_oci_market_data_batch as batch

    db = _db(tmp_path)
    _seed(db)
    fdr(YahooLike(SERIES))
    ok = {"status": "ok", "as_of_date": "2026-11-23", "error": None}
    monkeypatch.setattr(market_benchmark_batch, "refresh_kospi", lambda **kw: dict(ok))
    monkeypatch.setattr(
        market_benchmark_batch, "refresh_us_index", lambda *a, **kw: dict(ok)
    )
    real = refresh_benchmarks
    monkeypatch.setattr(
        market_benchmark_batch,
        "refresh_benchmarks",
        lambda **kw: real(db_path=db, **kw),
    )
    record = {"stage_status": {}}

    class _Log:
        def info(self, *a, **k):
            pass

        warning = info

    batch._benchmark_stage(record, date(2026, 11, 24), _Log())
    vix = record["benchmark_refresh"]["vix"]
    assert vix["status"] == "ok" and vix["reason"] == "recheck_differs_appended"
    assert vix["written"] == 3 and vix["recheck"]["old_created_at"] == OLD_1118[2]
    assert record["vix_as_of"] == "2026-11-23"
    assert record["benchmark_status"] == "ok"
    assert "recheck_differs_appended" in json.dumps(record, ensure_ascii=False)
    _assert_recovered(db, "2026-11-23")


def test_ac4_cli_uses_same_rule(tmp_path, fdr, today) -> None:
    from scripts.refresh_market_timeseries import main as cli

    db = _db(tmp_path)
    _seed(db)
    fdr(YahooLike(SERIES))
    assert cli(["vix", "--db-path", str(db)]) == 0
    _assert_recovered(db, "2026-11-23")


def test_ac4_pc_full_refresh_uses_same_rule(tmp_path, fdr, today, monkeypatch) -> None:
    from tests.test_pc_vix_refresh import _price_fetcher, _universe_df

    db = _db(tmp_path)
    market_refresh_service.reset_state_for_testing(
        db_path=db
    )  # DB 없을 때(기존 시험 순서)
    _seed(db)
    fdr(YahooLike(SERIES))
    monkeypatch.setattr("app.market_data_store.DEFAULT_DB_PATH", db, raising=True)
    monkeypatch.setattr("app.market_refresh_service.DEFAULT_DB_PATH", db, raising=True)
    monkeypatch.setattr(
        "app.market_briefing.calendar.CALENDAR_DIR", tmp_path / "no_cal"
    )
    for name, fn in (
        ("_regenerate_intraday_config", lambda db_path: None),
        ("refresh_kospi_benchmark", lambda **kw: {"status": "ok", "error": None}),
        ("refresh_nav_universe", lambda **kw: None),
        ("_write_nav_refresh_summary", lambda s: None),
        ("refresh_holdings_equity_prices", lambda **kw: None),
        ("refresh_pc_vix", refresh_pc_vix),  # conftest 기본 stub 대신 진짜 VIX 단계
        ("_utcnow", lambda: datetime(2026, 11, 23, 23, 0, tzinfo=timezone.utc)),
    ):
        monkeypatch.setattr(market_refresh_service, name, fn)
    market_refresh_service.start_refresh_job(
        db_path=db,
        cooldown_hours=6,
        universe_fetcher=_universe_df,
        price_fetcher=_price_fetcher,
        end_date_for_prices=date(2026, 11, 23),
        thread_runner=lambda runner: runner(),
    )
    snap = market_refresh_service.get_state_snapshot(db_path=db)
    assert snap.status == "completed" and snap.error_summary is None
    _assert_recovered(db, "2026-11-23")


def test_ac4_pc_vix_retry_uses_same_rule(tmp_path, fdr, today, monkeypatch) -> None:
    from app.market_refresh_state_store import (
        VIX_RETRY_SCOPE,
        MarketRefreshStateRow,
        write_state,
    )
    from app.market_refresh_vix_retry import get_vix_retry_snapshot, start_vix_retry_job

    db = _db(tmp_path)
    market_refresh_service.reset_state_for_testing(
        db_path=db
    )  # DB 없을 때(기존 시험 순서)
    _seed(db)
    fdr(YahooLike(SERIES))
    monkeypatch.setattr("app.market_data_store.DEFAULT_DB_PATH", db, raising=True)
    monkeypatch.setattr("app.market_refresh_service.DEFAULT_DB_PATH", db, raising=True)
    monkeypatch.setattr(market_refresh_service, "refresh_pc_vix", refresh_pc_vix)
    monkeypatch.setattr(
        market_refresh_service,
        "_utcnow",
        lambda: datetime(2026, 11, 23, 23, 0, tzinfo=timezone.utc),
    )
    write_state(
        MarketRefreshStateRow(refresh_id="v", last_attempt_status="needed"),
        db_path=db,
        scope=VIX_RETRY_SCOPE,
    )
    res = start_vix_retry_job(db_path=db, cooldown_hours=6, thread_runner=lambda r: r())
    assert res.status == "accepted"
    snap = get_vix_retry_snapshot(db)
    assert snap["status"] == "completed" and snap["error_summary"] is None
    _assert_recovered(db, "2026-11-23")


def test_ac4_pc_prevday_fill_uses_same_rule(tmp_path, fdr, today) -> None:
    from tests.test_poc6_29_morning_basis import NOW, _seed as seed_basis

    db = seed_basis(tmp_path, vix_last="2026-10-26")
    # 기존 VIX 행(출처 TEST)을 지우고 같은 꼴의 사례를 10월 날짜로 둔다(마지막 저장일 10/27).
    con = sqlite3.connect(str(db))
    con.execute("DELETE FROM market_benchmark_daily_price WHERE benchmark_id='VIX'")
    con.commit()
    con.close()
    old = ("2026-10-27", 19.5, "2026-10-27T23:10:00Z")
    _seed(db, rows=(("2026-10-26", 18.0, "2026-10-26T23:10:00Z"), old))
    fdr(YahooLike({"2026-10-27": 19.25, "2026-10-28": 20.0, "2026-10-29": 21.0}))
    today(date(2026, 10, 30))
    out = pf.run_prevday_fill(
        db_path=db,
        now=NOW,
        evidence_root=db.parent / "evidence",
        kospi_refresher=lambda: pytest.fail("코스피는 이미 최신"),
        flows_refresher=lambda _c: pytest.fail("수급은 이미 최신"),
        fxwti_refresher=lambda: [],
    )
    assert out["items"]["vix"]["status"] == "fetched"
    rows = _rows(db)
    assert rows[1] == ("VIX", "VIX", old[0], old[1], "FDR_VIX", old[2])
    assert [r[2] for r in rows][-2:] == ["2026-10-28", "2026-10-29"]
    recs = _records(db)
    assert len(recs) == 1 and (recs[0]["old_close"], recs[0]["new_close"]) == (
        19.5,
        19.25,
    )


def test_ac4_pc_failure_text_unchanged_for_other_date_conflict(
    tmp_path, fdr, today
) -> None:
    db = _db(tmp_path)
    _seed(db)

    class Wide(YahooLike):
        def __call__(self, symbol, start, end):
            return super().__call__(symbol, start - timedelta(days=1), end)

    fdr(Wide({**SERIES, "2026-11-17": 99.0}))
    now = datetime(2026, 11, 23, 23, 0, tzinfo=timezone.utc)
    assert refresh_pc_vix(db_path=db, now_utc=now) == VIX_STEP_FAILED_TEXT
