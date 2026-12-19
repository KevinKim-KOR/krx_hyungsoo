"""VIX 서브커맨드 helper (2026-07-03 Market Risk Reference v1).

Cleanup / FIX r7 Round 2 에서 `scripts/refresh_market_timeseries.py` 로부터
분리. VIX 일별 Close 를 FDR 로 조회해 market_benchmark_daily_price 에 적재.

지시문 §5.1 / §5.2:
- 최초 실행: 2014-04-09 ~ 최신 반환일.
- 이후 실행: SQLite 마지막 저장일 다음 날짜 ~ 최신 반환일.
- 실행당 1회, 자동 재시도 없음.
- KODEX200 호출 X, ETF universe 순회 X, ML 호출 X.
- 지시문 §4.2: 기존 값과 다른 새 값은 자동 덮어쓰지 않는다 (conflict → return 2).

POC5-12-MAINT-01(설계 V1 · PLAN 판정 2026-12-18) — 마지막 저장일 재확인 예외:
- 조회 시작(다음 날 00:00 로컬)이 한국 시간대에서는 UTC 로 그 전날 미국 세션 중이라, 자료원이
  마지막 저장일 행을 함께 돌려준다(조회 범위는 그대로 · PLAN Q3).
- 그 한 행만 종가가 다르고 기존 행이 승인 출처(`FDR_VIX`)이며 두 값이 모두 유한한 양수면, 기존 행은
  건드리지 않고 차이 근거를 DB 옆 `vix_recheck_differences.jsonl` 에 **먼저** 남긴 뒤 새 날짜를
  이어서 저장한다. 근거를 못 남기면 0건 저장 · rc 2 다.
- 다른 날짜 · 다른 출처의 충돌은 예전처럼 0건 저장 · rc 2 다. 허용 크기는 두지 않는다(1e-9 비교).
- 한 응답에 같은 날짜가 다른 값으로 두 번 오면 0건 저장 · rc 2 다(같은 값이면 하나로 줄인다).
- 쓰기는 `fill_empty_benchmark_dates` 한 곳에서 한다. 쓰기 잠금 안에서 날짜마다 지금 값을 다시 읽어, 비교 뒤
  다른 실행이 다른 값을 먼저 넣었으면 한 행도 쓰지 않고 rc 2(`conflict_at_write`) · 같은 값이면 건너뛴다.
- 호출자가 `report` 사전을 넘기면 사유 · 저장 건수 · 날짜 구간 · 재확인 내용을 채운다.
"""

from __future__ import annotations

import json
import math
import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

VIX_ID = "VIX"
VIX_SOURCE = "FDR_VIX"
RECHECK_RECORD_NAME = "vix_recheck_differences.jsonl"
_SAME = 1e-9


def recheck_record_path(db_path: Path) -> Path:
    """재수신 차이 근거 파일 — DB 와 같은 폴더(운영 = `state/market/`).

    DB 위치를 따르므로 임시 DB 를 쓰는 시험은 실운영 기록에 쓰지 않는다.
    """
    return Path(db_path).parent / RECHECK_RECORD_NAME


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _usable(value: Any) -> bool:
    return isinstance(value, float) and math.isfinite(value) and value > 0


def _append_record(path: Path, payload: dict[str, Any]) -> None:
    """한 줄 덧붙이고 디스크까지 내린다. 실패는 예외로 올린다(호출자가 0건 · rc 2)."""
    line = json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n"
    with open(path, "a", encoding="utf-8") as f:
        f.write(line)
        f.flush()
        os.fsync(f.fileno())


def run_vix_ingest(
    db_path: Path,
    max_date: Optional[date] = None,
    report: Optional[dict[str, Any]] = None,
) -> int:
    """VIX ingestion 실행. 반환값 = CLI exit code (0 ok, 2 error/conflict).

    `max_date`(POC5-11 · PC 수동 갱신만 넘김): 이 날짜보다 뒤 행은 저장하지 않는다(진행 중인
    미국 세션 값이 확정 종가처럼 저장돼 다음 증분에서 다시 고쳐지지 않는 것을 막음).
    None(기본 · CLI · OCI 배치)이면 예전 동작 그대로다.

    `report`(POC5-12-MAINT-01): 넘기면 `reason`(모든 반환 경로 + DB 쓰기 · 저장 뒤 확인 예외) ·
    `written` · `written_range` · `recheck`(마지막 저장일을 다시 받았을 때) 를 채운다. 반환값 뜻은
    그대로다.
    """
    import FinanceDataReader as fdr

    from app.market_benchmark_store import (
        fetch_benchmark_row,
        fetch_existing_benchmark_close_map,
        fill_empty_benchmark_dates,
        latest_benchmark_date,
    )

    rep: dict[str, Any] = report if report is not None else {}

    default_vix_start = date(2014, 4, 9)
    latest = latest_benchmark_date(VIX_ID, db_path=db_path)
    if latest:
        try:
            start = date.fromisoformat(latest) + timedelta(days=1)
        except ValueError:
            # FIX r1 (기존 계약 유지): 기존 latest 파싱 실패는 명확한 실패로 종료.
            # 자동 fallback 시 사용자가 데이터 손상을 감지하지 못한다.
            rep["reason"] = "latest_unparseable"
            print(
                f"[vix] existing latest VIX date is unparseable: {latest!r} -- "
                "manual check required. Aborting without fallback.",
                file=sys.stderr,
            )
            return 2
    else:
        start = default_vix_start
    end = date.today()
    if start > end:
        rep["reason"] = "up_to_date"
        print(f"[vix] already up to date -- latest={latest}")
        return 0
    if max_date is not None and start > max_date:
        rep["reason"] = "up_to_date"
        print(
            f"[vix] already up to date -- latest={latest} (settled through {max_date})"
        )
        return 0
    if max_date is not None and not any(
        (start + timedelta(days=i)).weekday() < 5
        for i in range((max_date - start).days + 1)
    ):
        # 주말만 남았다(새 미국 거래일 없음) — 조회하면 빈 응답이 실패(rc 2)로 잡힌다.
        # 요일만 본다(거래일 달력 없음 · 미국 평일 휴장은 남는다).
        rep["reason"] = "no_new_weekday"
        print(f"[vix] no new weekday through {max_date} -- latest={latest}")
        return 0

    try:
        df = fdr.DataReader("VIX", start, end)
    except Exception as e:  # noqa: BLE001
        rep["reason"] = "fetch_failed"
        print(f"[vix] fetch failed: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    # 재수신 시각 = 응답을 받은 직후(DB `created_at` = 실제 적재 시각과 다르다 · 판정 §2).
    rechecked_at = _utcnow_iso()

    if df is None or len(df) == 0 or "Close" not in df.columns:
        rep["reason"] = "empty_response"
        print("[vix] empty response or missing Close column", file=sys.stderr)
        return 2

    rows: list[tuple[str, float]] = []
    for idx, raw in df.iterrows():
        try:
            dt = idx.strftime("%Y-%m-%d") if hasattr(idx, "strftime") else str(idx)[:10]
        except Exception:  # noqa: BLE001
            continue
        close_raw = raw["Close"]
        try:
            if close_raw is None:
                continue
            close = float(close_raw)
            if close != close or close <= 0:  # NaN or non-positive
                continue
        except (TypeError, ValueError):
            continue
        rows.append((dt, close))

    if max_date is not None and rows:
        settled = [(dt, close) for dt, close in rows if dt <= max_date.isoformat()]
        if not settled:
            rep["reason"] = "no_settled_rows"
            print(
                f"[vix] no settled rows yet (fetched={len(rows)}, settled through {max_date})"
            )
            return 0
        rows = settled

    if not rows:
        rep["reason"] = "no_valid_rows"
        print("[vix] no valid rows after filter", file=sys.stderr)
        return 2

    # 한 응답에 같은 날짜가 두 번 오면: 같은 값은 하나로 줄이고, 다른 값은 어느 쪽도 고르지 않고
    # 0건 저장 · rc 2(재확인 근거를 덮어쓰거나 저장 건수를 잘못 세지 않게 · `refresh_us_index` 의
    # duplicate_date 거절과 같은 방향).
    unique: dict[str, float] = {}
    for dt, close in rows:
        if dt in unique:
            if abs(unique[dt] - close) > _SAME:
                rep["reason"] = "duplicate_date_conflict"
                print(
                    f"[vix] response has {dt} twice with different closes "
                    f"({unique[dt]!r}, {close!r}) -- aborting without writing",
                    file=sys.stderr,
                )
                return 2
            continue
        unique[dt] = close
    rows = list(unique.items())

    # 지시문 §4.2: 기존 값과 다른 새 값은 자동 덮어쓰지 않는다.
    existing = fetch_existing_benchmark_close_map(VIX_ID, db_path=db_path)
    latest_row = (
        fetch_benchmark_row(VIX_ID, latest, db_path=db_path) if latest else None
    )
    appendable: list[tuple[str, float]] = []
    conflicts: list[str] = []
    recheck: Optional[dict[str, Any]] = None
    for dt, close in rows:
        prior = existing.get(dt)
        if prior is None or prior <= 0:
            appendable.append((dt, close))
            continue
        same = abs(prior - close) <= _SAME
        if dt == latest and latest_row is not None:
            # 마지막 저장일 재확인(POC5-12-MAINT-01). 같은 값이면 예전처럼 건너뛴다.
            recheck = {
                "date": dt,
                "source": latest_row["source"],
                "old_close": latest_row["close"],
                "old_created_at": latest_row["created_at"],
                "new_close": close,
                "rechecked_at": rechecked_at,
                "differs": not same,
            }
            if same:
                continue
            if (
                latest_row["source"] == VIX_SOURCE
                and _usable(latest_row["close"])
                and _usable(close)
            ):
                continue  # 기존 행 보존 · 아래에서 근거를 먼저 남긴다.
            conflicts.append(dt)
            continue
        if same:
            continue  # 동일 값 skip
        conflicts.append(dt)
    if recheck is not None:
        rep["recheck"] = recheck

    if conflicts:
        rep["reason"] = (
            "conflict_latest_ineligible"
            if conflicts == [latest]
            else "conflict_other_date"
        )
        sample = ",".join(conflicts[:3])
        print(
            f"[vix] conflict with existing prices on {len(conflicts)} dates -- "
            f"aborting without overwrite (e.g. {sample})",
            file=sys.stderr,
        )
        return 2

    differs = bool(recheck and recheck["differs"])
    if differs:
        # 마지막 날짜를 넘어가기 전에 차이 근거를 영속 파일에 남긴다(판정 §2).
        record_path = recheck_record_path(db_path)
        payload = {
            "kind": "vix_recheck_difference",
            "series": VIX_ID,
            "date": recheck["date"],
            "source": recheck["source"],
            "old_close": recheck["old_close"],
            "old_created_at": recheck["old_created_at"],
            "new_close": recheck["new_close"],
            "rechecked_at": rechecked_at,
            "fetch_start": start.isoformat(),
            "fetch_end": end.isoformat(),
            "max_date": max_date.isoformat() if max_date is not None else None,
        }
        try:
            _append_record(record_path, payload)
        except Exception as e:  # noqa: BLE001
            rep["reason"] = "recheck_record_failed"
            print(
                f"[vix] latest-day recheck differs on {recheck['date']} but the "
                f"difference record could not be saved ({type(e).__name__}: {e}) -- "
                "aborting without writing new rows",
                file=sys.stderr,
            )
            return 2
        recheck["record_path"] = str(record_path)
        print(
            f"[vix] latest-day recheck differs: series={VIX_ID} date={recheck['date']} "
            f"source={recheck['source']} old={recheck['old_close']!r} "
            f"(stored {recheck['old_created_at']}) new={recheck['new_close']!r} "
            f"(rechecked {rechecked_at}) -- stored row kept, record={record_path}"
        )

    if not appendable:
        rep["reason"] = "recheck_differs_no_new_rows" if differs else "no_new_rows"
        rep["written"] = 0
        print(
            f"[vix] no new rows to write (already up to date, fetched={len(rows)}) "
            f"reason={rep['reason']} latest={latest}"
        )
        return 0

    try:
        # 위 비교 뒤 다른 실행이 같은 날짜를 먼저 저장했을 수 있다 — 쓰기 잠금 안에서 다시 확인하고
        # 빈 날짜에만 쓴다(검증 r1 F1 · 다른 값이 있으면 한 행도 쓰지 않음). 한 트랜잭션이다.
        outcome = fill_empty_benchmark_dates(
            benchmark_id=VIX_ID,
            benchmark_name=VIX_ID,
            rows=appendable,
            source=VIX_SOURCE,
            db_path=db_path,
            same_tolerance=_SAME,
        )
    except Exception:
        # 예외는 예전처럼 호출자에게 올린다.
        rep["reason"] = "db_write_failed"
        raise
    if outcome["conflicts"]:
        rep["reason"] = "conflict_at_write"
        print(
            f"[vix] another run stored different prices on {len(outcome['conflicts'])} "
            "dates after this run's check -- aborting without overwrite "
            f"(e.g. {','.join(outcome['conflicts'][:3])})",
            file=sys.stderr,
        )
        return 2
    written = outcome["written"]
    same_elsewhere = len(outcome["same"])

    # 반환 건수 · 구간은 저장 뒤 다시 읽어, 이번에 쓴 행 중 맞은 것만 센다(판정 §3).
    try:
        after = fetch_existing_benchmark_close_map(VIX_ID, db_path=db_path)
        new_latest = latest_benchmark_date(VIX_ID, db_path=db_path)
    except Exception:
        # 저장은 끝났을 수 있으나 확인하지 못했다 — 성공으로 보고하지 않고 쓰기 실패와 가른다.
        rep["reason"] = "readback_failed"
        raise
    planned = dict(appendable)
    stored = [
        dt
        for dt in written
        if after.get(dt) is not None and abs(after[dt] - planned[dt]) <= _SAME
    ]
    rep["written"] = len(stored)
    # 구간 = 실제 저장한 날짜의 처음 · 끝(응답 순서와 무관 · 검증 r1 F2).
    rep["written_range"] = [min(stored), max(stored)] if stored else None
    if len(stored) != len(written):
        rep["reason"] = "readback_mismatch"
        print(
            f"[vix] read-back mismatch: expected {len(written)} rows, "
            f"found {len(stored)} -- latest={new_latest}",
            file=sys.stderr,
        )
        return 2
    if not stored:
        # 쓸 날짜를 모두 다른 실행이 먼저 같은 값으로 넣었다.
        rep["reason"] = "recheck_differs_no_new_rows" if differs else "no_new_rows"
        print(
            f"[vix] no new rows to write (another run stored the same prices on "
            f"{same_elsewhere} dates) reason={rep['reason']} latest={new_latest}"
        )
        return 0
    rep["reason"] = "recheck_differs_appended" if differs else "appended"
    first, last = rep["written_range"]
    print(
        f"[vix] source={VIX_SOURCE} written={len(stored)} range={first}~{last} "
        f"latest={new_latest} same_by_other_run={same_elsewhere} reason={rep['reason']}"
    )
    return 0
