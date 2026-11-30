"""한 저장판 — PC 시세 DB 를 한 번의 읽기 트랜잭션으로 읽고, 날짜마다 잘라 운영 `read_market` 과 같은 모양을 만든다.

```text
읽기     끝일(없으면 가격 · 목록이 있는 마지막 날) − SPAN_DAYS ~ 끝일 가격 · ETF 목록 · KODEX 200 전체(끝일 이하)
         BEGIN … 한 트랜잭션 — 계산 도중 저장이 바뀌어도 이 판만 쓴다(검증자 r2 F7)
자르기   날짜 d: 가격 = d − 3개월(운영 LOOKBACK_3M) ~ d · 목록 그대로 · KODEX 200 = d 이하 · 끝일 = d
         = 같은 저장판에서 `candidate_compare.current.read_market(db, d)` 가 읽는 것과 같은 모양(시험으로 대조)
```
"""

from __future__ import annotations

import datetime as dt
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path
from typing import Any, Optional

from app import pc_etf_compare_summary as PS
from app.candidate_compare.protocol import BENCH, LOOKBACK_3M
from app.candidate_scoring import gate as GT
from app.candidate_scoring.protocol import CheckRequired

SPAN_DAYS = 160  # 4주 전 신호(최근 완료 주 − 4주 · 끝일에서 최대 약 35일) − 3개월 창(90일)보다 넉넉히


def read_wide(db: Path, end: Optional[str]) -> dict[str, Any]:
    """한 번의 읽기 트랜잭션으로 끝일 − SPAN_DAYS ~ 끝일 · 같은 트랜잭션의 갱신 상태 줄(gate · POC7-06)."""
    with closing(sqlite3.connect(f"file:{db}?mode=ro", uri=True)) as con:
        con.execute("BEGIN")
        try:
            if end is None:
                end = con.execute(
                    "SELECT MAX(p.date) FROM etf_daily_price p "
                    "JOIN etf_master m ON m.ticker = p.ticker"
                ).fetchone()[0]
            if not end:
                raise ValueError("저장된 가격이 없음")
            start = (
                dt.date.fromisoformat(end) - dt.timedelta(days=SPAN_DAYS)
            ).isoformat()
            raw: dict[str, list] = defaultdict(list)
            for tk, d, c, src, fa, ch in con.execute(
                "SELECT ticker, date, close, source, fetched_at, change FROM etf_daily_price "
                "WHERE date >= ? AND date <= ? ORDER BY ticker, date",
                (start, end),
            ):
                raw[tk].append(PS.PriceRow(d, c, src, fa, ch))
            names = dict(con.execute("SELECT ticker, name FROM etf_master"))
            kodex = [
                PS.PriceRow(d, c, s, fa, ch)
                for d, c, s, fa, ch in con.execute(
                    "SELECT date, close, source, fetched_at, change FROM etf_daily_price "
                    "WHERE ticker = ? AND date <= ? ORDER BY date",
                    (BENCH, end),
                )
            ]
            # POC7-06 — 같은 트랜잭션에서 갱신 상태 줄(공통 판정 · 이 판이 끝난 갱신 뒤의 판인지)
            gate = GT.read_rows(con, Path(db))
        finally:
            con.execute("ROLLBACK")
    return {
        "end": end,
        "start": start,
        "raw": dict(raw),
        "names": names,
        "kodex_full": kodex,
        "gate": gate,
    }


def cut(wide: dict[str, Any], d: str) -> dict[str, Any]:
    """그 저장판의 날짜 d 모양(운영 read_market(db, d) 와 같은 칸) — 판 범위 밖이면 거부."""
    if d > wide["end"]:
        raise CheckRequired(f"저장판 끝일 뒤 날짜: {d} > {wide['end']}")
    start_from = (dt.date.fromisoformat(d) - dt.timedelta(days=LOOKBACK_3M)).isoformat()
    if start_from < wide["start"]:
        raise CheckRequired(
            f"저장판 범위 밖: {d} 의 3개월 창 시작 {start_from} < {wide['start']}"
        )
    raw = {}
    for tk, rows in wide["raw"].items():
        keep = [r for r in rows if start_from <= r.date <= d]
        if keep:
            raw[tk] = keep
    return {
        "end": d,
        "raw": raw,
        "names": dict(wide["names"]),
        "kodex_full": [r for r in wide["kodex_full"] if r.date <= d],
    }
