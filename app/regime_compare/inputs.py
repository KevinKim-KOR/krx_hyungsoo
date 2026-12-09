"""사팔표 입력 — 맥 시세 DB(읽기 전용) 코스피 · 069500 행 + POC7-16 가격 근거 · POC7-17 근거 기록(PLAN V1 §2 · §6).

```text
시세 행   코스피 = 받은 시각 ≤ 2026-12-05 05:43:53Z · 069500 = 받은 시각 ≤ 2026-12-07 07:24:49Z(관찰 시각)
          lock 이 locks/<id>/market_rows.json 으로 복사 · run · verify 는 사본만 읽음
근거 파일  state/ml/research/poc7_16/price_basis.json · poc7_17/evidence/*.json 바이트 그대로
          locks/<id>/evidence_root/ 아래
          같은 상대 경로로 복사 · 읽기는 POC7-16 · 17 읽기 함수 그대로(관찰 시각 뒤 기록 · 수집판은 읽지 않음)
```
"""

from __future__ import annotations

import datetime as dt
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from app.drawdown_reentry import data as DD
from app.entry_timing.protocol import dumps
from app.grid_paper import prices as PR
from app.grid_paper import records as RC
from app.range_paper import inputs as RIN
from app.range_paper.availability import parse_time
from app.regime_compare.protocol import (
    BENCH,
    EV_FILES,
    KOSPI_BOARD,
    MARKET_DB,
    SAPAL_OBS,
    SCHEMA,
    CheckRequired,
    Config,
)

MARKET_KEYS = {
    "schema",
    "db",
    "kospi_board",
    "obs",
    "kospi_dropped",
    "etf_dropped",
    "kospi",
    "etf",
}
KOSPI_SQL = (
    "SELECT date, close, source, created_at FROM market_benchmark_daily_price"
    " WHERE benchmark_id = 'KOSPI' ORDER BY date"
)
ETF_SQL = (
    "SELECT date, open, high, low, close, fetched_at, source FROM etf_daily_price"
    " WHERE ticker = ? ORDER BY date"
)


def _until(text: Any, limit: str) -> bool:
    t, lim = parse_time(text), parse_time(limit)
    return t is not None and lim is not None and t <= lim


def read_market(cfg: Config) -> dict[str, Any]:
    """맥 시세 DB 에서 자료판까지의 행(읽기 전용 `mode=ro`) — count · lock 만 읽는다."""
    db = Path(cfg.market_db)
    if not db.is_file():
        raise CheckRequired(f"시세 DB 가 없음: {MARKET_DB}")
    uri = db.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as con:
        kos = con.execute(KOSPI_SQL).fetchall()
        etf = con.execute(ETF_SQL, (BENCH,)).fetchall()
    k_used = [[d, c, s] for d, c, s, at in kos if _until(at, KOSPI_BOARD)]
    e_used = [list(r) for r in etf if _until(r[5], SAPAL_OBS)]
    doc = {
        "schema": SCHEMA["market"],
        "db": MARKET_DB.as_posix(),
        "kospi_board": KOSPI_BOARD,
        "obs": SAPAL_OBS,
        "kospi_dropped": len(kos) - len(k_used),
        "etf_dropped": len(etf) - len(e_used),
        "kospi": k_used,
        "etf": e_used,
    }
    return check_market(doc)


def _day(d: Any) -> bool:
    try:
        return (
            isinstance(d, str)
            and len(d) == 10
            and dt.date.fromisoformat(d).isoformat() == d
        )
    except ValueError:
        return False


def check_market(doc: Any) -> dict[str, Any]:
    """시세 행 묶음 꼴 — 칸 · 자료판 · 코스피 행(POC7-10 check_rows) · 069500 행(7칸 · 날짜 오름차순)."""
    if not isinstance(doc, dict) or set(doc) != MARKET_KEYS:
        raise CheckRequired("시세 행 묶음 칸 목록이 다름")
    if (doc["schema"], doc["kospi_board"], doc["obs"]) != (
        SCHEMA["market"],
        KOSPI_BOARD,
        SAPAL_OBS,
    ):
        raise CheckRequired("시세 행 묶음 schema · 자료판")
    DD.check_rows(doc["kospi"], "맥 시세 DB 코스피")
    prev = None
    for r in doc["etf"]:
        if not (isinstance(r, list) and len(r) == 7 and _day(r[0])):
            raise CheckRequired("맥 시세 DB 069500 행 꼴")
        if prev is not None and r[0] <= prev:
            raise CheckRequired("맥 시세 DB 069500 날짜가 오름차순이 아님")
        prev = r[0]
    if not doc["etf"]:
        raise CheckRequired("맥 시세 DB 069500 행이 없음")
    return doc


def parse_market(raw: bytes) -> dict[str, Any]:
    """잠긴 시세 행 사본 — 쓰기 형식 바이트 그대로일 때만."""
    doc = DD._loads(raw, "잠긴 시세 행 사본")
    if dumps(doc) != raw:
        raise CheckRequired("잠긴 시세 행 사본이 쓰기 형식 그대로가 아님")
    return check_market(doc)


def etf_rows(doc: dict[str, Any]) -> dict[str, PR.PRow]:
    return {r[0]: PR.PRow(*r) for r in doc["etf"]}


def ev_files(base: Path) -> list[str]:
    """근거 파일(저장소 기준 상대 경로) — 가격 근거 1개 + 근거 기록 폴더의 *.json 전부."""
    out: list[str] = []
    for rel in EV_FILES:
        p = Path(base) / rel
        if rel.endswith(".json"):
            if not p.is_file():
                raise CheckRequired(f"근거 파일이 없음: {rel}")
            out.append(rel)
        else:
            if not p.is_dir():
                raise CheckRequired(f"근거 폴더가 없음: {rel}")
            out += sorted(f"{rel}/{x.name}" for x in p.iterdir() if x.suffix == ".json")
    return out


def load_evidence(base: Path) -> tuple[dict, PR.Coverage, dict[str, Any]]:
    """(원가격 색인, 분배락 확인 범위, 읽은 수) — POC7-16 · 17 읽기 함수 그대로 · 관찰 시각 고정."""
    obs = parse_time(SAPAL_OBS)
    assert obs is not None
    ev, bad = RC.load_evidence(Path(base), obs)
    if bad:
        raise CheckRequired(f"근거 기록을 읽지 못함: {bad[0][0]}({bad[0][1]})"[:300])
    try:
        batches = RIN.read_basis(Path(base), obs)
    except (RIN.RecordError, OSError) as e:
        raise CheckRequired(f"POC7-16 가격 근거를 읽지 못함({e})"[:300]) from e
    cov = PR.coverage(batches, ev)
    info = {
        "records": len(ev),
        "batches": len(batches),
        "raw_days": sorted({d for e in ev for d in e.rows}),
        "spans": sorted(set(cov.spans)),
        "ex_dates": sorted(cov.ex_dates),
    }
    return PR.raw_index(ev), cov, info
