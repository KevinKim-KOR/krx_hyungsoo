"""POC8-08 시험 고정 자료 — 임시 저장소에 실제 원천 파일을 복사해 쓴다(라이브 `state/` 쓰기 0).

원천(POC8-03 봉인 보고 · 키움 원가격 응답 · POC7-16 분배락 확인 · POC7-17 가격 근거 · 2026 거래일 파일)은 git 밖
연구 자료라, 이 저장소에 없으면 그 시험만 건너뛴다.
"""

from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Optional

import pytest

from tests._live_guard import PROJECT_ROOT
from tests._poc7_17_support import evidence_rec, put_evidence

KST_OFF = "+09:00"
P3 = Path("state/ml/research/poc8_03/report_20261214T125917Z_0791ffc0")
KW = Path("state/ml/research/poc8_03/fetch_20261213T142343Z_9ac5d3d4/kiwoom_raw.jsonl")
CAL = Path("state/market_meta/krx_trading_days_2026.csv")
BASIS = Path("state/ml/research/poc7_16/price_basis.json")
EVID = Path("state/ml/research/poc7_17/evidence/d9ed7459fd02a122cf6efb2da0a1d02f.json")
REAL = (P3 / "daily.json", P3 / "distribution.json", KW, CAL, BASIS, EVID)

DESIGN_BARS = [
    ("D1", 100000, 103000, 98000, 100000),
    ("D2", 94000, 98000, 92000, 94500),
    ("D3", 100000, 102000, 97000, 100000),
    ("D4", 100000, 106000, 94000, 100000),
    ("D5", 94500, 97000, 93000, 95000),
]


def have_real() -> bool:
    return all((PROJECT_ROOT / p).is_file() for p in REAL)


def need_real() -> None:
    if not have_real():
        pytest.skip("POC8-08 원천 연구 자료가 이 저장소에 없음")


def make_root(tmp: Path, *, skip: tuple[Path, ...] = ()) -> Path:
    """실제 원천 파일을 임시 저장소로 복사(읽기만). `skip` 은 복사하지 않는다."""
    need_real()
    for rel in REAL:
        if rel in skip:
            continue
        dst = tmp / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(PROJECT_ROOT / rel, dst)
    return tmp


def kst(text: str) -> datetime:
    return datetime.fromisoformat(text + KST_OFF)


def add_evidence(
    root: Path,
    rid: str,
    rows: list,
    *,
    fetched_at: str,
    recorded_at: str,
    ex: Optional[dict] = None,
) -> Path:
    """POC7-17 가격 근거 기록 한 건(기존 [가격 근거 저장]이 남기는 모양 그대로)."""
    return put_evidence(
        root,
        evidence_rec(
            rid, rows, fetched_at=fetched_at, ex_check=ex, recorded_at=recorded_at
        ),
    )


def tree(root: Path) -> dict[str, int]:
    return {
        str(p.relative_to(root)): p.stat().st_size
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def load_json(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def setting(
    gap: str = "5", levels: str = "10", weight: str = "1", entry: str = "open"
) -> dict:
    return {"gap_pct": gap, "levels": levels, "first_weight": weight, "entry": entry}
