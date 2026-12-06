"""POC7-15 보유 ETF 교체에서 최근 상대 강도 확인 — 맥북 연구 CLI(설계 V1 · PLAN V1 확정 · 설계자 PLAN 판정 2026-12-06).

```text
count                  분모(선정 시점 값 · 시작 · 평가 근거 여부 · 성과 미계산) — 기록만
lock [--reason R]      잠금(설정 · 봉인 · 코드 · 보관 파일 · 환경 · 분모 = 코드 기대값)
run                    공식 실행 한 번(잠금과 같을 때만 · 당시 코드 보관)
verify                 독립 재계산 대조(다른 읽기 경로 · 모든 칸 · 기록 밖 고정값)
check                  AC1 대조(POC7-05 정정 잠금 실행의 주 기록 · 고정 해시 · 읽기만)
```
마지막 줄 = `RESULT {json}` · 종료 코드 0 = 됨 · 2 = 확인 필요(CheckRequired · 그 밖의 예외 · verify 의 MISMATCH)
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

from app.replace_confirm import flow as FL  # noqa: E402
from app.replace_confirm.protocol import OFFICIAL, CheckRequired, Config  # noqa: E402


def _brief(cmd: str, out: dict) -> dict:
    if cmd in ("count", "lock"):
        return {"id": out["id"], "counts": out["counts"]}
    if cmd == "run":
        j = out["report"]["judgment"]
        s = out["report"]["summary"][OFFICIAL]
        return {
            "run": out["run"]["id"],
            "judgment": j["label"],
            "failed": j["failed"],
            "D": {k: v["D"] for k, v in s.items()},
            "G": {k: v["G"] for k, v in s.items()},
        }
    return {
        "id": out["id"],
        "status": out["status"],
        "checked": out["checked"],
        "mismatches": out["mismatches"][:10],
    }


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
            from app.replace_confirm import verify as VF

            out = VF.verify(cfg, now)
        else:
            from app.replace_confirm import crosscheck as CC

            out = CC.check(cfg, now)
    except CheckRequired as e:
        print(
            "RESULT "
            + json.dumps(
                {"status": "CHECK_REQUIRED", "error": str(e)}, ensure_ascii=False
            )
        )
        return 2
    except Exception as e:  # noqa: BLE001 — 어떤 실패든 RESULT 줄 + 종료 코드 2
        traceback.print_exc()
        print(
            "RESULT "
            + json.dumps(
                {"status": "CHECK_REQUIRED", "error": f"{type(e).__name__}: {e}"},
                ensure_ascii=False,
            )
        )
        return 2
    brief = _brief(a.cmd, out)
    print("RESULT " + json.dumps(brief, ensure_ascii=False, default=str))
    return 2 if a.cmd in ("verify", "check") and brief["status"] != "MATCH" else 0


if __name__ == "__main__":
    raise SystemExit(main())
