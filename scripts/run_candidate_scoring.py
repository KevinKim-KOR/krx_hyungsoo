"""POC7-05 주간 ETF 선별식 비교 — 맥북 연구 CLI(설계 V1 · PLAN V1 §0-2 · 설계자 PLAN 판정 2026-11-27).

```text
count                  분모(선정까지 · 가격 평가 없음) — 기록만
explore                탐색 한 번(2014 ~ 2020 · 아홉 식 · 고른 식)
prepare [--reason R]   잠금(고른 식 · 확인 주 기록 · 코드 · 환경 · 봉인)
run                    확인 실행 한 번(잠금과 같을 때만)
verify                 독립 재계산 대조
current [--end D]      이번 주 두 범위 · 두 식(PC 시세 DB 읽기 전용 · 잠근 식 · 없으면 연구 계산 가안)
record                 전향 기록(잠근 식 · 편입 시가 관측 전이면 '전향' · 지났으면 '회고')
check [--research C]   AC1 · AC2 확인(운영 상위 30 대조 · 같은 설정 다시 계산 · 다른 식 C 사례) — 기록만
```
마지막 줄 = `RESULT {json}` · 종료 코드 0 = 됨 · 2 = 확인 필요(CheckRequired).
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from app.candidate_scoring import flow as FL  # noqa: E402
from app.candidate_scoring.protocol import CheckRequired, Config  # noqa: E402

MARKET_DB = REPO / "state" / "market" / "market_data.sqlite"


def _brief(cmd: str, out: dict) -> dict:
    if cmd == "count":
        return {"id": out["id"], "counts": out["counts"]}
    if cmd == "explore":
        res = out["result"]
        return {
            "id": out["id"],
            "chosen": res["chosen"],
            "score": res["score"],
            "per_range": res["per_range"],
        }
    if cmd == "prepare":
        return {"id": out["id"], "chosen": out["chosen"], "counts": out["counts"]}
    if cmd == "check":
        return {
            "id": out["id"],
            "end": out["end"]["status"],
            "at_signal": out["at_signal"]["status"],
            "again": out["again"]["same"],
            "changed": out["changed"]["to"],
        }
    if cmd == "run":
        return {
            "run": out["run"]["id"],
            "judge": {r: j["label"] for r, j in out["report"]["judge"].items()},
        }
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "cmd",
        choices=(
            "count",
            "explore",
            "prepare",
            "run",
            "verify",
            "current",
            "record",
            "check",
        ),
    )
    ap.add_argument("--reason")
    ap.add_argument("--end")
    ap.add_argument("--research")
    a = ap.parse_args(argv)
    cfg = Config()
    now = datetime.now(timezone.utc)
    try:
        if a.cmd == "count":
            out = FL.count(cfg, now)
        elif a.cmd == "explore":
            out = FL.explore(cfg, now)
        elif a.cmd == "prepare":
            out = FL.prepare(cfg, now, a.reason)
        elif a.cmd == "run":
            out = FL.run(cfg, now)
        elif a.cmd == "verify":
            from app.candidate_scoring import verify as VF

            out = VF.verify(cfg, now)
        elif a.cmd == "check":
            from app.candidate_scoring import crosscheck as XC

            out = XC.check(MARKET_DB, cfg, now, research=a.research)
        else:
            from app.candidate_scoring import current as CUR

            if a.cmd == "current":
                out = CUR.current(MARKET_DB, cfg, a.end, now, research=a.research)
            else:
                from app.candidate_scoring import forward as FW

                try:
                    out = FW.record(MARKET_DB, cfg)
                except (
                    FW.Already
                ) as e:  # POC7-06 PLAN §4-3 — 같은 주는 보관된 내용(종료 코드 0)
                    body = {"status": "ALREADY", "signal": e.signal, **e.view}
                    print("RESULT " + json.dumps(body, ensure_ascii=False, default=str))
                    return 0
    except CheckRequired as e:
        print(
            "RESULT "
            + json.dumps(
                {"status": "CHECK_REQUIRED", "error": str(e)}, ensure_ascii=False
            )
        )
        return 2
    print("RESULT " + json.dumps(_brief(a.cmd, out), ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
