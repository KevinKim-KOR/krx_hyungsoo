"""POC7-09 주간 ETF 후보의 변동성 반영 효과 — 맥북 연구 CLI(설계 V1 · PLAN V1 · 설계자 PLAN 판정 2026-12-02).

```text
count                  분모(선정 · 짝 · 변동성 비교까지 · 가격 평가 없음) — 기록만
lock [--reason R]      잠금(판정 값 · 설정 · 코드 · 환경 · 봉인 · 분모 · 주 기록)
run                    공식 실행 한 번(잠금과 같을 때만 · 당시 코드 보관)
verify                 독립 재계산 대조
check                  AC1 — POC7-05 정정 잠금 실행과 기존식 칸 대조(읽기만)
```
마지막 줄 = `RESULT {json}` · 종료 코드 0 = 됨 · 2 = 확인 필요:
  CheckRequired · 그 밖의 예외(표준 오류에 자세한 사유) · verify / check 의 MISMATCH
"""

from __future__ import annotations

import argparse
import json
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from app.candidate_volatility import flow as FL  # noqa: E402
from app.candidate_volatility.protocol import CheckRequired, Config  # noqa: E402


def _brief(cmd: str, out: dict) -> dict:
    if cmd in ("count", "lock"):
        return {"id": out["id"], "counts": out["counts"]}
    if cmd == "run":
        rep = out["report"]
        per = rep["spans"][rep["official"]]
        return {
            "run": out["run"]["id"],
            "judge": {r: g["judge"]["label"] for r, g in per.items()},
        }
    return {
        "id": out["id"],
        "status": out["status"],
        "checked": out["checked"],
        "mismatches": out["mismatches"][:10],
    }


def needs_check(cmd: str, brief: dict) -> bool:
    """RESULT 를 냈어도 확인이 필요한 결과 — 종료 코드만 보는 호출자도 놓치지 않게."""
    return cmd in ("verify", "check") and brief["status"] != "MATCH"


def _check_required(why: str) -> int:
    print(
        "RESULT "
        + json.dumps({"status": "CHECK_REQUIRED", "error": why}, ensure_ascii=False)
    )
    return 2


def main(argv: list[str] | None = None, cfg: Config | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=("count", "lock", "run", "verify", "check"))
    ap.add_argument("--reason")
    a = ap.parse_args(argv)
    cfg = cfg or Config()
    now = datetime.now(timezone.utc)
    try:
        if a.cmd == "count":
            out = FL.count(cfg, now)
        elif a.cmd == "lock":
            out = FL.lock(cfg, now, a.reason)
        elif a.cmd == "run":
            out = FL.run(cfg, now)
        elif a.cmd == "verify":
            from app.candidate_volatility import verify as VF

            out = VF.verify(cfg, now)
        else:
            from app.candidate_volatility import crosscheck as CC

            out = CC.check(cfg, now)
    except CheckRequired as e:
        return _check_required(str(e))
    # 어떤 실패든 RESULT 줄 + 종료 코드 2 · 자세한 사유는 표준 오류로
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        return _check_required(f"{type(e).__name__}: {e}")
    brief = _brief(a.cmd, out)
    print("RESULT " + json.dumps(brief, ensure_ascii=False, default=str))
    return 2 if needs_check(a.cmd, brief) else 0


if __name__ == "__main__":
    raise SystemExit(main())
