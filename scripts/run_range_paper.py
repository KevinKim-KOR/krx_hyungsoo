"""POC7-16 KODEX 200 사팔 모의 점검 — 수동 명령(PLAN V1 확정 · 설계자 PLAN 판정 2026-12-06).

```text
--base 2026-11-20            박스 기준일(그 주 마지막 거래일)
--at 2026-12-06T13:00        관찰 기준 시각(없으면 실행 시각 · 시간대 없으면 KST)
```
터미널에 결론 최대 3줄 + 요약 한 장 경로. 요약은 `state/ml/research/poc7_16/summaries/` 에
새 파일로 쓴다. 시세 DB 는 읽기만 한다. 종료 코드 0 = 됨 · 2 = 입력 오류.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from app.range_paper import check as CK  # noqa: E402
from app.range_paper import inputs as IN  # noqa: E402
from app.range_paper import summary as SM  # noqa: E402
from app.range_paper.availability import KST  # noqa: E402


def _at(text: str) -> datetime:
    try:
        t = datetime.fromisoformat(text)
    except ValueError:
        raise IN.InputError(f"관찰 기준 시각을 읽을 수 없음: {text}") from None
    return t if t.tzinfo is not None else t.replace(tzinfo=KST)


def main(argv: list[str] | None = None, root: Path = REPO) -> int:
    p = argparse.ArgumentParser(description="KODEX 200 사팔 모의 점검(한 주)")
    p.add_argument("--base", required=True, help="박스 기준일 YYYY-MM-DD")
    p.add_argument("--at", help="관찰 기준 시각(ISO · 시간대 없으면 KST)")
    a = p.parse_args(argv)
    now = datetime.now(KST)
    try:
        rep = CK.run(root, a.base, now=now, at=_at(a.at) if a.at else None)
    except IN.InputError as e:
        print(f"입력 오류: {e}", file=sys.stderr)
        return 2
    lines, text = SM.render(rep)
    path = CK.save_summary(root, rep, text)
    for line in lines:
        print(line)
    print(f"요약 한 장: {path.relative_to(root)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
