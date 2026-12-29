"""POC7-08 — 「이번 주 선별식 비교」 후보 계산을 8000 서버 밖 별도 프로세스에서(api_selection_compare._run_job 이 부름).

같은 프로세스에서 돌리면 약 10초 동안 CPU 를 쥐어 같은 화면의 다른 조회를 늦춘다(2026-12-01 실측: 전향 기록 상태
2.2 → 4.4초 · 주간 검토 0.5 → 1.3초 · 실화면에서 서버 첫 조회와 겹쳐 10초 제한 초과). 별도 프로세스면 서버는 기다리기만
하고, 계산에 쓴 한 판 문맥(약 55MB)도 프로세스와 함께 사라진다.

읽기만(시세 DB 한 판 · 쓰기 0) · 표준 출력 마지막 줄 = 계산 결과 JSON(ASCII).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from app import windows_compat  # noqa: F401  # 윈도우 보충 — 잠금을 쓰는 모듈보다 먼저


def compute(db: Path, chosen: str) -> dict[str, Any]:
    """잠근 식으로 이번 주 두 범위 · 두 식(POC7-05 current.context + this_week 그대로) + 1개월 기간."""
    from app.candidate_scoring import current as CUR

    ctx = CUR.context(Path(db), None)
    try:
        cur = CUR.this_week(ctx, chosen, "official")
        if cur.get("state") == "ok":
            build = CUR.snap(ctx, cur["signal"])["build"]
            one = (build.get("kodex") or {}).get("one_month") or {}
            cur["month"] = {"start": one.get("start"), "end": one.get("end")}
        return cur
    finally:
        CUR._SNAPS.pop(
            id(ctx), None
        )  # 같은 프로세스에서 부를 때(시험)도 문맥을 남기지 않음


def main(argv: list[str]) -> int:
    db, chosen = argv
    print(json.dumps(compute(Path(db), chosen)), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
