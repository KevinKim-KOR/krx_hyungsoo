"""POC7-11 급락 신호 비중 조절과 고정 비중 비교 — 맥북 연구 CLI(설계 V1 · PLAN V1 확정 · 설계자 PLAN 판정 2026-12-04).

```text
count                  분모(자료 점검 · 준비 구간 재생 · 고정 비중 · 확인 구간 달력 · 성과 미계산) — 기록만
lock [--reason R]      잠금(판정 값 · 설정 · 코드 · 환경 · 봉인 · 입력 사본 · 분모)
run                    공식 실행 한 번(잠금과 같을 때만 · 잠긴 입력 사본 · 당시 코드 보관)
verify                 독립 재계산 대조(잠긴 입력 사본 · 기록 밖 고정값)
```
마지막 줄 = `RESULT {json}` · 종료 코드 0 = 됨 · 2 = 확인 필요:
  CheckRequired(자료 무결성 실패 포함) · 그 밖의 예외(표준 오류에 자세한 사유) · verify 의 MISMATCH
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

from app.drawdown_allocation import flow as FL  # noqa: E402
from app.drawdown_allocation.protocol import CheckRequired, Config  # noqa: E402


def _brief(cmd: str, out: dict) -> dict:
    if cmd in ("count", "lock"):
        p = out["counts"]["prep"]
        return {
            "id": out["id"],
            "w_fix": p["w_fix"],
            "prep_cases": len(p["cases"]),
            "prep_trades": p["trades"],
            "first_open_target": p["first_open_target"],
        }
    if cmd == "run":
        j = out["report"]["judge"]
        return {"run": out["run"]["id"], "judge": j["label"], "why": j["why"]}
    return {
        "id": out["id"],
        "status": out["status"],
        "checked": out["checked"],
        "mismatches": out["mismatches"][:10],
    }


def needs_check(cmd: str, brief: dict) -> bool:
    """RESULT 를 냈어도 확인이 필요한 결과 — 종료 코드만 보는 호출자도 놓치지 않게."""
    return cmd == "verify" and brief["status"] != "MATCH"


def _check_required(why: str) -> int:
    print(
        "RESULT "
        + json.dumps({"status": "CHECK_REQUIRED", "error": why}, ensure_ascii=False)
    )
    return 2


def main(argv: list[str] | None = None, cfg: Config | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=("count", "lock", "run", "verify"))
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
        else:
            from app.drawdown_allocation import verify as VF

            out = VF.verify(cfg, now)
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
