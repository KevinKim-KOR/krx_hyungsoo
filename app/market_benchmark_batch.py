"""POC3-OPS-02B-1 — 운영 배치용 benchmark 갱신 (계약 ①).

`DEF-KOSPI-BENCHMARK-VALUE-ASOF-INTEGRITY` 의 **운영 층위**다.

OCI 07:20 배치(`run_oci_market_data_batch.py`)는 ETF 가격만 갱신하고 KOSPI·VIX
갱신을 호출하지 않았다. `refresh_kospi_benchmark` 는 `POST /market/refresh`
(Mac 수동) 경로에만, VIX 는 cron 미등록 스크립트에만 있었다. 그래서 ETF 가격이
2026-09-07 로 최신인데 KOSPI·VIX 만 2026-07-03 에 멈춰 있었다.

**설계자 확정 계약**

| # | 계약 |
|---|---|
| 1 | ETF 가격 성공과 benchmark 성공을 **별도 상태로 기록** |
| 2 | benchmark 실패를 **전체 배치 성공으로 숨기지 않는다** |
| 3 | benchmark 실패 때문에 **정상 ETF 가격 적재까지 롤백하지 않는다** |

그래서 이 모듈은 **예외를 던지지 않는다.** 각 benchmark 의 성공/실패를 dict 로
돌려주고, 판단은 배치가 한다.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Optional

BENCHMARK_KOSPI = "KOSPI"
BENCHMARK_VIX = "VIX"

# POC3-OPS-02B-2 §M-2 — 08:00 시장 브리핑이 쓰는 미국 지수 **3종만**.
# Russell 2000·USD/KRW 는 이번 Step 에 추가하지 않는다(설계자 확정).
# identity 는 OPS-02B-1 probe 에서 확인된 것만 쓴다. `SOX` 는 실패하고
# `^SOX` 로만 조회된다.
US_BENCHMARKS: tuple[tuple[str, str, str], ...] = (
    ("US500", "S&P500", "FDR_US500"),
    ("IXIC", "Nasdaq", "FDR_IXIC"),
    ("^SOX", "반도체지수", "FDR_SOX"),
)

# 1일 수익률에는 **최신·직전 두 세션**이 필요하다. 전체 과거 backfill 을 하지
# 않고 최근 구간만 조회한다.
US_LOOKBACK_DAYS = 14
US_REQUIRED_SESSIONS = 2


def _result(
    status: str, *, as_of: Optional[str] = None, error: Optional[str] = None, **extra
) -> dict[str, Any]:
    out: dict[str, Any] = {"status": status, "as_of_date": as_of, "error": error}
    out.update(extra)
    return out


def refresh_kospi(
    *, end_date: date, db_path=None, recheck_latest: bool = True
) -> dict[str, Any]:
    """KOSPI benchmark 갱신. 실패해도 예외를 올리지 않는다.

    POC3-02D-OPS-03 확정 계약 9 — 자료원은 KRX `idx/kospi_dd_trd` 공식 종가다
    (`market_benchmark_store.refresh_kospi_benchmark`). 설계자 판정 '호출량과 응답
    근거를 운영 기록에 남기십시오' — 호출 수 · 날짜별 시도 · 정정 · 증거 경로 · 전후
    건수를 배치 JSON 에 그대로 남긴다(키 · 가격 원문 없음 · 정정 값만).

    `recheck_latest=False` — 08:15 · 08:20 · 08:24 재시도가 이번 실행에서 이미 확인한
    저장 최신일을 빼고 부를 때(설계자 RESULT STEP 3 · `market_benchmark_kospi_retry`).
    """
    try:
        from app.market_benchmark_store import (
            latest_benchmark_date,
            refresh_kospi_benchmark,
        )
    except Exception as e:  # noqa: BLE001
        return _result("failed", error=f"import:{type(e).__name__}")
    try:
        kwargs = {"end_date": end_date}
        if db_path is not None:
            kwargs["db_path"] = db_path
        if not recheck_latest:
            kwargs["recheck_latest"] = False
        res = refresh_kospi_benchmark(**kwargs)
    except Exception as e:  # noqa: BLE001
        return _result("failed", error=f"{type(e).__name__}: {str(e)[:200]}")
    # `refresh_kospi_benchmark` 는 실패를 dict 로 돌려준다(예외를 올리지 않는다).
    res = res or {}
    status = res.get("status") or "failed"
    try:
        # 적재 함수가 판정에 쓴 기준일(유효 종가 마지막 날짜)을 그대로 남긴다 —
        # 화면 · API 판정과 같은 날짜다. 없으면(옛 반환) 저장 최신일.
        as_of = res.get("as_of_date") or latest_benchmark_date(
            BENCHMARK_KOSPI, **({"db_path": db_path} if db_path is not None else {})
        )
    except Exception:  # noqa: BLE001
        as_of = None
    return _result(
        "ok" if status == "ok" else "failed",
        as_of=as_of,
        error=res.get("error"),
        written=res.get("rows_written"),
        **{k: res[k] for k in _KOSPI_RECORD_KEYS if k in res},
    )


# 배치 기록에 옮기는 KOSPI 적재 근거(설계자 판정 STEP 7 · '호출량과 응답 근거').
_KOSPI_RECORD_KEYS = (
    "source",
    "expected_as_of_date",
    "calls",
    "attempts",
    "corrections",
    "replaced",
    "evidence_path",
    "before",
    "after",
    "note",
)


def refresh_vix(*, db_path=None, max_date: Optional[date] = None) -> dict[str, Any]:
    """VIX 갱신. 기존 `scripts/_market_refresh/vix_ingest.run_vix_ingest` 재사용.

    `max_date` — POC5-11 PC 수동 갱신만 넘긴다(그 뒤 날짜는 저장 안 함). None(기본 · OCI 배치)이면
    예전 호출 그대로다.
    """
    try:
        from scripts._market_refresh.vix_ingest import run_vix_ingest
    except Exception as e:  # noqa: BLE001
        return _result("failed", error=f"import:{type(e).__name__}")
    # POC5-12-MAINT-01 — 사유 · 저장 건수 · 구간 · 마지막 저장일 재확인을 결과에 더한다(기존 칸
    # status · as_of_date · error · exit_code 는 이름 · 뜻 그대로). OCI 는 실행 끝 JSON 의
    # `benchmark_refresh.vix` 로, PC 는 `refresh_pc_vix` 로그로 남는다.
    report: dict[str, Any] = {}
    try:
        if db_path is None:
            from app.market_benchmark_store import DEFAULT_DB_PATH

            db_path = DEFAULT_DB_PATH
        rc = (
            run_vix_ingest(db_path, report=report)
            if max_date is None
            else run_vix_ingest(db_path, max_date=max_date, report=report)
        )
    except Exception as e:  # noqa: BLE001
        # 예외 경로도 기준일 = 지금 실제 저장된 마지막 날(판정 §3 · 쓰기 실패면 그대로 · 저장 뒤
        # 확인 실패면 읽을 수 있을 때만 · 못 읽으면 None).
        return _result(
            "failed",
            as_of=_vix_stored_as_of(db_path),
            error=f"{type(e).__name__}: {str(e)[:200]}",
            **_vix_report_fields(report),
        )
    return _result(
        "ok" if rc in (0, None) else "failed",
        as_of=_vix_stored_as_of(db_path),
        exit_code=rc,
        **_vix_report_fields(report),
    )


def _vix_stored_as_of(db_path) -> Optional[str]:
    try:
        from app.market_benchmark_store import latest_benchmark_date

        return latest_benchmark_date(
            BENCHMARK_VIX, **({"db_path": db_path} if db_path is not None else {})
        )
    except Exception:  # noqa: BLE001
        return None


# `run_vix_ingest(report=...)` 가 채우는 칸 중 결과에 옮기는 것(POC5-12-MAINT-01).
_VIX_REPORT_KEYS = ("reason", "written", "written_range", "recheck")


def _vix_report_fields(report: dict[str, Any]) -> dict[str, Any]:
    return {k: report[k] for k in _VIX_REPORT_KEYS if k in report}


def refresh_us_index(
    symbol: str,
    name: str,
    source: str,
    *,
    end_date: date,
    db_path=None,
    price_fetcher=None,
) -> dict[str, Any]:
    """미국 지수 1종 갱신. **최근 구간만** 조회한다.

    설계자 §M-2 — 미래 날짜·중복 날짜·종가 결측·조회 실패는 **fail-closed**.
    최신·직전 **두 세션이 모두 있어야** 사용 가능(`ok`)으로 본다.
    """
    from datetime import timedelta

    try:
        from app.market_benchmark_store import (
            latest_benchmark_date,
            upsert_benchmark_prices,
        )
    except Exception as e:  # noqa: BLE001
        return _result("failed", error=f"import:{type(e).__name__}")

    if price_fetcher is None:
        try:
            from app.market_data_fdr import _default_price_fetcher

            price_fetcher = _default_price_fetcher
        except Exception as e:  # noqa: BLE001
            return _result("failed", error=f"fdr_import:{type(e).__name__}")

    start = end_date - timedelta(days=US_LOOKBACK_DAYS)
    try:
        df = price_fetcher(symbol, start, end_date)
    except Exception as e:  # noqa: BLE001
        return _result("failed", error=f"{type(e).__name__}: {str(e)[:160]}")

    rows: list[tuple[str, Optional[float]]] = []
    seen: set[str] = set()
    try:
        for idx, row in df.iterrows():
            d = idx.strftime("%Y-%m-%d")
            if d > end_date.isoformat():
                return _result("failed", as_of=None, error=f"future_date:{d}")
            if d in seen:
                return _result("failed", as_of=None, error=f"duplicate_date:{d}")
            seen.add(d)
            close = row.get("Close") if hasattr(row, "get") else row["Close"]
            if close is None or close != close or float(close) <= 0:
                continue  # 결측일은 담지 않는다. 아래 세션 수 검사에서 걸린다.
            rows.append((d, float(close)))
    except Exception as e:  # noqa: BLE001
        return _result("failed", error=f"parse:{type(e).__name__}")

    if len(rows) < US_REQUIRED_SESSIONS:
        return _result(
            "failed",
            error=f"insufficient_sessions:{len(rows)}<{US_REQUIRED_SESSIONS}",
            sessions=len(rows),
        )

    kwargs = {"db_path": db_path} if db_path is not None else {}
    try:
        written = upsert_benchmark_prices(
            benchmark_id=symbol,
            benchmark_name=name,
            rows=rows,
            source=source,
            **kwargs,
        )
        as_of = latest_benchmark_date(symbol, **kwargs)
    except Exception as e:  # noqa: BLE001
        return _result("failed", error=f"store:{type(e).__name__}")

    return _result("ok", as_of=as_of, written=written, sessions=len(rows))


def overall_status(failed_count: int, total: int) -> str:
    """개별 결과 → 전체 상태. 실패 없음 `ok` · 전부 실패 `failed` · 그 밖 `partial`.

    KOSPI 재시도 뒤 다시 셀 때도 이 규칙을 쓴다(`market_benchmark_kospi_retry`).
    """
    if not failed_count:
        return "ok"
    return "failed" if failed_count >= total else "partial"


def refresh_benchmarks(*, end_date: date, db_path=None, logger=None) -> dict[str, Any]:
    """KOSPI·VIX 를 각각 갱신하고 **개별 상태**를 돌려준다.

    반환:
        {
          "kospi": {...}, "vix": {...},
          "status": "ok" | "partial" | "failed",
          "failed": ["vix", ...],
        }

    - **예외를 올리지 않는다** — 배치가 ETF 가격 적재를 롤백하지 않게 하기 위해서다.
    - 하나만 실패하면 `partial` 이다. 배치는 이 값을 record 에 그대로 남겨
      **benchmark 실패를 전체 성공으로 숨기지 않는다.**
    """

    # 개별 함수도 내부에서 catch 하지만, **여기서 한 번 더 감싼다.** 이 경계를
    # 넘어가는 예외 하나가 배치 전체를 실패시켜 정상 ETF 가격 적재까지 되돌린다.
    def _guard(_label, _fn, *args, **kw):
        # `_label`·`_fn` 에 밑줄을 붙인다 — `refresh_us_index(symbol, name, source)`
        # 의 `name` 과 이름이 겹치면 TypeError 가 난다(테스트가 잡았다).
        try:
            return _fn(*args, **kw)
        except Exception as e:  # noqa: BLE001
            return _result(
                "failed", error=f"{_label}:{type(e).__name__}: {str(e)[:160]}"
            )
        # `BaseException`(KeyboardInterrupt·SystemExit·SIGTERM 변환 등)은 **삼키지
        # 않는다.** 프로세스 종료 신호를 "benchmark 실패" 로 바꾸면 배치가 죽는
        # 중에도 정상 종료한 것처럼 보인다 (검증자 r1 B-6).

    kospi = _guard("kospi", refresh_kospi, end_date=end_date, db_path=db_path)
    vix = _guard("vix", refresh_vix, db_path=db_path)

    # POC3-OPS-02B-2 — 미국 지수 3종. **각각 독립**이고, 실패가 KOSPI·VIX 나
    # ETF 가격 성공분을 되돌리지 않는다(설계자 §M-2).
    us: dict[str, Any] = {}
    for symbol, name, source in US_BENCHMARKS:
        us[symbol] = _guard(
            f"us:{symbol}",
            refresh_us_index,
            symbol,
            name,
            source,
            end_date=end_date,
            db_path=db_path,
        )

    pairs = [("kospi", kospi), ("vix", vix)] + [(f"us:{k}", v) for k, v in us.items()]
    failed = [n for n, r in pairs if r["status"] != "ok"]
    status = overall_status(len(failed), len(pairs))
    if logger is not None:
        logger.info(
            "benchmark 갱신: kospi=%s(as_of=%s) vix=%s(as_of=%s) -> %s",
            kospi["status"],
            kospi["as_of_date"],
            vix["status"],
            vix["as_of_date"],
            status,
        )
    return {
        "kospi": kospi,
        "vix": vix,
        "us_indices": us,
        "status": status,
        "failed": failed,
    }


__all__ = [
    "BENCHMARK_KOSPI",
    "BENCHMARK_VIX",
    "US_BENCHMARKS",
    "US_LOOKBACK_DAYS",
    "US_REQUIRED_SESSIONS",
    "overall_status",
    "refresh_us_index",
    "refresh_benchmarks",
    "refresh_kospi",
    "refresh_vix",
]
