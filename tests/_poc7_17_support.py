"""POC7-17 시험 도구 — 임시 저장소(시세 DB · POC7-16 가격 근거 · POC7-17 근거 기록 · 거래일 파일).

라이브 DB · 연구 폴더를 열지 않는다. 실제 값은 아래 고정 목록(12/5 14:41:58 수집판 069500 · 2026-12-07 근거 기록과 같은 값).
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date, timedelta
from pathlib import Path
from typing import Iterable, Optional

BATCH = "2026-12-05T05:41:58Z"
SEED_RID = "d9ed7459fd02a122cf6efb2da0a1d02f"

# (날짜, 시가, 고가, 저가, 종가) — 고정 목록(코드 상수를 가져다 쓰지 않음)
ROWS = [
    ("2026-10-29", 95610, 97550, 92410, 94465),
    ("2026-10-30", 91495, 91885, 88590, 90800),
    ("2026-11-02", 89280, 93855, 88850, 92945),
    ("2026-11-03", 90320, 90805, 88810, 89325),
    ("2026-11-04", 91660, 92625, 85555, 89715),
    ("2026-11-05", 87890, 87970, 83900, 84610),
    ("2026-11-06", 77065, 81925, 76460, 79005),
    ("2026-11-09", 78715, 81145, 78000, 78490),
    ("2026-11-10", 82495, 83310, 81105, 82000),
    ("2026-11-11", 81835, 84650, 81510, 84540),
    ("2026-11-12", 84745, 86140, 83375, 84240),
    ("2026-11-13", 85800, 86835, 82680, 83115),
    ("2026-11-16", 83350, 83770, 79350, 79900),
    ("2026-11-17", 78510, 79770, 77645, 77780),
    ("2026-11-18", 79725, 80680, 77465, 79400),
    ("2026-11-19", 80100, 80630, 77795, 80630),
    ("2026-11-20", 77370, 77900, 75585, 76210),
    ("2026-11-23", 74200, 74620, 71710, 73770),
    ("2026-11-24", 78760, 79830, 77660, 78660),
    ("2026-11-25", 75295, 75565, 72745, 73140),
    ("2026-11-26", 73870, 75235, 72245, 73395),
    ("2026-11-27", 73620, 77045, 73010, 76705),
    ("2026-11-30", 78410, 81665, 78385, 81665),
    ("2026-12-01", 83075, 85175, 82000, 83095),
    ("2026-12-02", 84840, 86120, 83575, 84135),
    ("2026-12-03", 84135, 87490, 84135, 86900),
    ("2026-12-04", 88755, 89940, 82170, 82330),
]
HOLIDAYS_2026 = {"2026-12-25", "2026-12-31"}

DDL = (
    "CREATE TABLE etf_daily_price (ticker TEXT, date TEXT, open REAL, high REAL, low REAL,"
    " close REAL, volume INTEGER, change REAL, source TEXT, fetched_at TEXT,"
    " PRIMARY KEY (ticker, date))"
)


def put_rows(
    root: Path,
    rows: Iterable[tuple],
    fetched_at: str = BATCH,
    *,
    source: str = "FinanceDataReader",
    ticker: str = "069500",
) -> None:
    """행을 넣거나 바꾼다(같은 날짜는 덮어씀 · 갱신 흉내)."""
    db = root / "state" / "market" / "market_data.sqlite"
    db.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db) as con:
        con.execute(DDL.replace("CREATE TABLE", "CREATE TABLE IF NOT EXISTS"))
        for r in rows:
            con.execute(
                "INSERT OR REPLACE INTO etf_daily_price VALUES (?, ?, ?, ?, ?, ?, 1000, 0, ?, ?)",
                (ticker, r[0], *r[1:5], source, fetched_at),
            )


def put_calendar(root: Path) -> None:
    d = date(2026, 1, 1)
    days = []
    while d.year == 2026:
        if d.weekday() < 5 and d.isoformat() not in HOLIDAYS_2026:
            days.append(d.isoformat())
        d += timedelta(days=1)
    p = root / "state" / "market_meta" / "krx_trading_days_2026.csv"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        "date,source\n" + "".join(f"{x},TEST\n" for x in days), encoding="utf-8"
    )


def put_basis(
    root: Path,
    *,
    ex_from: str = "2026-10-29",
    ex_through: str = "2026-12-04",
    ex_dates: Optional[list] = None,
) -> None:
    p = root / "state" / "ml" / "research" / "poc7_16" / "price_basis.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    rec = {
        "schema": "poc7_16_price_basis_v1",
        "ticker": "069500",
        "batches": [
            {
                "fetched_at": BATCH,
                "raw_from": "2026-10-29",
                "raw_through": "2026-12-04",
                "ex_dates": ["2026-10-29"] if ex_dates is None else ex_dates,
                "ex_checked_from": ex_from,
                "ex_checked_through": ex_through,
                "evidence": ["시험 근거"],
                "recorded_at": "2026-12-06T15:34:14+09:00",
            }
        ],
    }
    p.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")


def evidence_rec(
    rid: str = SEED_RID,
    rows: Optional[list] = None,
    *,
    fetched_at: str = BATCH,
    ex_check: Optional[dict] = None,
    recorded_at: str = "2026-12-07T09:24:26+09:00",
) -> dict:
    return {
        "schema": "poc7_17_price_evidence_v1",
        "ticker": "069500",
        "source": "FinanceDataReader",
        "fetched_at": fetched_at,
        "rows": [list(r) for r in (ROWS if rows is None else rows)],
        "ex_check": ex_check,
        "evidence": ["시험 근거"],
        "recorded_at": recorded_at,
        "recorded_by": "시험",
        "request_id": rid,
    }


def put_evidence(root: Path, rec: dict, name: Optional[str] = None) -> Path:
    p = (
        root
        / "state"
        / "ml"
        / "research"
        / "poc7_17"
        / "evidence"
        / f"{name or rec['request_id']}.json"
    )
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
    return p


def make_root(root: Path, *, seed: bool = True, basis: bool = True) -> Path:
    put_rows(root, ROWS)
    put_calendar(root)
    if basis:
        put_basis(root)
    if seed:
        put_evidence(root, evidence_rec())
    return root


def tree(root: Path) -> dict[str, tuple[int, int]]:
    """파일 이름 → (크기, 수정 시각 ns) — 쓰기 0 확인용."""
    return {
        str(p.relative_to(root)): (p.stat().st_size, p.stat().st_mtime_ns)
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


FIXTURE = (
    Path(__file__).resolve().parents[1]
    / "frontend/app/components/grid_paper/gridPaperFixtures.json"
)


def frontend_fixtures(root: Path) -> dict:
    """프런트 시험 고정 응답 — 임시 저장소에서 화면 응답 함수를 실제로 돌린 출력(지어 쓴 값 없음)."""
    from datetime import datetime, timedelta, timezone

    from app.grid_paper import actions as AC
    from app.grid_paper import view as V

    kst = timezone(timedelta(hours=9))
    t0 = datetime(2026, 12, 7, 16, 0, tzinfo=kst)
    make_root(root)
    ctx = V.Context.load(root, t0)
    plan_in = {
        "base_price": "82330",
        "step_pct": "2.0",
        "levels": "10",
        "budget": "10000000",
    }
    out = {
        "state": V.state(ctx, False),
        "plan": V.plan_view(ctx, plan_in),
        "c1": V.replay_view(ctx, {"case": "c1"}),
        "c2": V.replay_view(ctx, {"case": "c2"}),
        "c3": V.replay_view(ctx, {"case": "c3"}),
    }
    body = {"request_id": "1" * 32, **plan_in, "batch": out["state"]["batch"]}
    res = AC.save_plan(root, body, lambda: t0, lambda: None)
    assert res.outcome == "recorded", res
    out["saved_state"] = V.state(V.Context.load(root, t0), False)
    out["waiting"] = V.replay_view(V.Context.load(root, t0), {"plan": "1" * 32})
    new = [
        ("2026-12-07", 82100, 83600, 81500, 83000),
        ("2026-12-08", 83200, 84000, 80500, 81000),
    ]
    put_rows(root, new, "2026-12-08T07:00:00Z")
    t1 = datetime(2026, 12, 8, 17, 0, tzinfo=kst)
    out["hold"] = V.replay_view(V.Context.load(root, t1), {"plan": "1" * 32})
    out["hold_state"] = V.state(V.Context.load(root, t1), False)
    out["plan_after_refresh"] = V.plan_view(V.Context.load(root, t1), plan_in)
    # 근거가 필요한 날짜가 떨어진 상태(검증자 r1 F2) — 12/8 만 근거가 있고 12/7 · 12/9 가 필요
    put_evidence(
        root,
        evidence_rec(
            "3" * 32,
            [new[1]],
            fetched_at="2026-12-08T07:00:00Z",
            ex_check={"from": "2026-12-08", "through": "2026-12-08", "ex_dates": []},
            recorded_at="2026-12-08T17:30:00+09:00",
        ),
    )
    row9 = ("2026-12-09", 81000, 82000, 80000, 81500)
    put_rows(root, [row9], "2026-12-09T07:00:00Z")
    t2 = datetime(2026, 12, 9, 17, 0, tzinfo=kst)
    out["gap_state"] = V.state(V.Context.load(root, t2), False)
    # 12/4 기준 회고(검증자 r2 F6) — 보류(12/7 · 12/9 근거 필요) → 12/7 근거 뒤 → 12/9 근거 뒤 평가 완료
    retro_q = {"base_date": "2026-12-04", "end": None, **plan_in}
    out["retro_hold"] = V.replay_view(V.Context.load(root, t2), retro_q)
    for name, rid, row in (("mid", "4" * 32, new[0]), ("done", "5" * 32, row9)):
        put_evidence(
            root,
            evidence_rec(
                rid,
                [row],
                fetched_at="2026-12-09T07:00:00Z",
                ex_check={"from": row[0], "through": row[0], "ex_dates": []},
                recorded_at="2026-12-09T16:30:00+09:00",
            ),
        )
        ctx2 = V.Context.load(root, t2)
        out[f"retro_{name}"] = V.replay_view(ctx2, retro_q)
        out[f"retro_{name}_state"] = V.state(ctx2, False)
    return out
