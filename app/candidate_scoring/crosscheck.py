"""AC1 · AC2 확인 — 운영 상위 30 대조 · 같은 설정 다시 계산 · 설정 바꾼 사례(읽기 전용 · 기록 = checks/<id>.json).

```text
① 끝일     PC 연구 목록 ↔ 「주간 ETF 점검」 ↔ 「후보리스트」(로컬 서버 GET · POC7-03 `crosscheck.current_week` 그대로)
② 기준일   선별 기준일 t 까지만 남긴 시세 DB 임시 사본 → 운영 요약 함수(`build_summary` · 주간 점검 조건) 상위 30
           ↔ 많이 오른 범위(코드 · 순위 · 1개월 값 · 기간 · 조건 · 전체 후보 수) · 두 식이 같은 범위 · 같은 선정 수
③ 재계산   같은 끝일 · 같은 식으로 새 문맥에서 다시 계산 → 결과 전체가 같은가
④ 설정     다른 식(research) → 범위마다 들어온 · 빠진 후보와 그 후보의 항목 점수
```
"""

from __future__ import annotations

import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

from app import api_etf_compare as AE
from app import weekly_review as wr
from app.candidate_compare import crosscheck as CC
from app.candidate_compare.flow import run_lock
from app.candidate_scoring import card as CARD
from app.candidate_scoring import current as CUR
from app.candidate_scoring import flow as FL
from app.candidate_scoring.protocol import N_PICK, RANGES, SCHEMA, CheckRequired, Config
from app.entry_timing.protocol import new_id
from app.pc_etf_compare_summary import build_summary


def operating_at(db: Path, t: str) -> dict[str, Any]:
    """운영 요약 함수를 t 까지의 시세로(임시 사본 · 원본은 읽기 전용) — 주간 점검 조건 · 상위 30 칸."""
    official, official_meta = AE._official()
    dictionary, dictionary_meta = AE._dictionary()
    with tempfile.TemporaryDirectory() as d:
        copy = Path(d) / "market_data.sqlite"
        with closing(sqlite3.connect(f"file:{db}?mode=ro", uri=True)) as src, closing(
            sqlite3.connect(copy)
        ) as dst:
            src.backup(dst)
            dst.execute("DELETE FROM etf_daily_price WHERE date > ?", (t,))
            dst.commit()
        s = build_summary(
            db_path=copy,
            basis=wr.BASIS,
            filters=dict(wr.FILTERS),
            official=official,
            official_meta=official_meta,
            dictionary=dictionary,
            dictionary_meta=dictionary_meta,
            held_tickers=[],
            holdings_status="none",
        )
    return {
        "status": s.get("status"),
        "end_date": s.get("end_date"),
        "period": [
            (s.get("period") or {}).get("start"),
            (s.get("period") or {}).get("end"),
        ],
        "filters": s.get("filters"),
        "population": (s.get("counts") or {}).get("population"),
        "top": [
            [x["rank"], x["ticker"], x["basis_return"]["value"]]
            for x in s.get("top") or []
        ],
    }


def at_signal(ctx, week: dict[str, Any], op: dict[str, Any]) -> dict[str, Any]:
    t = week["signal"]
    bt = CUR.snap(ctx, t)["build"]
    by = {x["ticker"]: x for x in bt["items"]}
    high = week["ranges"]["high"]["codes"]
    ours = [[by[c]["rank"], c, round(by[c]["one_month"]["value"], 4)] for c in high]
    checks = {
        "end_date": [op["end_date"], t],
        "period_1m": [op["period"], list(bt["windows"]["one_month"])],
        "filters": [op["filters"], dict(CUR.FILTERS)],
        "population": [op["population"], week["n_pop"]],
        "top30": [op["top"], ours],
    }
    same = {k: CC._eq(*v) for k, v in checks.items()}
    for r in RANGES:
        rg = week["ranges"][r]
        same[f"{r}_same_pool"] = rg["status"] != "OK" or (
            set(rg["base"]) | set(rg["exp"]) <= set(rg["codes"])
            and len(rg["base"]) == len(rg["exp"]) == N_PICK
        )
    return {
        "status": "SAME" if all(same.values()) else "DIFFERENT",
        "same": same,
        "checks": checks,
    }


def check(
    db: Path,
    cfg: Config,
    now: datetime,
    *,
    research: Optional[str] = None,
    fetch: Callable[[str], dict] = CC.http_fetch,
    is_trading=None,
) -> dict[str, Any]:
    """AC1 · AC2 확인 — 설정 바꾼 사례 기본값 = 화면과 같은 식(card.alt_combo) · 한 저장판 문맥 · 파일 잠금 안에서 기록."""
    combo, kind, lid = CUR.chosen_combo(cfg)
    ctx = CUR.context(db, None, is_trading)
    end_cmp = CC.current_week(fetch, lambda: ctx.build)
    a = CUR.this_week(ctx, combo, kind)
    if a["state"] != "ok":
        raise CheckRequired(f"이번 주 계산 불가: {a.get('why')}")
    sig = at_signal(ctx, a, operating_at(db, a["signal"]))
    again = CUR.this_week(CUR.context(db, ctx.end, is_trading), combo, kind)
    other = research or CARD.alt_combo(combo)
    b = CUR.this_week(ctx, other, "research")
    diffs = [] if FL.norm(a) == FL.norm(again) else ["다시 계산 결과가 다름"]
    rid = new_id(now)
    rec = {
        "schema": SCHEMA["check"],
        "id": rid,
        "created_at": now.isoformat(),
        "lock": lid,
        "combo": combo,
        "kind": kind,
        "detail_end": ctx.end,
        "signal": a["signal"],
        "end": end_cmp,
        "at_signal": sig,
        "again": {
            "same": not diffs,
            "fingerprint": [a["fingerprint"], again["fingerprint"]],
        },
        "changed": {"from": combo, "to": other, "ranges": CARD.changed_case(a, b)},
        "week": a,
    }
    with run_lock(cfg.root) as root:
        FL._write(root, root / "checks" / f"{rid}.json", rec)
    return rec
