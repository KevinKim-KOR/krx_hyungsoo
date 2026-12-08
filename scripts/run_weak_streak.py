"""POC7-19 주간 보유 ETF의 연속 상대 약세와 후속 하락폭(D20) — 맥북 연구 CLI(설계 V1 · PLAN V1 · PLAN 판정 2026-12-08).

```text
count                  신호 시점 분모(두 분류 변형 · 대상 · 대표 · 그룹 · 짝 · 이후 행 유무만 · D20 없음) — 기록만
lock [--reason R]      잠금(설정 · 봉인 · 코드 · 보관 파일 · 환경 · 분모 = 코드 기대값)
run                    공식 실행 한 번(잠금과 같을 때만 · 당시 코드 보관 · 두 변형 같은 실행)
verify                 독립 재계산 대조(다른 읽기 경로 · 모든 칸 · 기록 밖 고정값)
check                  AC1 대조(신호일 뒤 행을 지운 자료로 대상 · 대표 · 그룹 · 짝이 같은지)
```
마지막 줄 = `RESULT {json}` · 종료 코드 0 = 됨
· 2 = 확인 필요(CheckRequired · 그 밖의 예외 · verify · check 의 MISMATCH)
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

from app.weak_streak import flow as FL  # noqa: E402
from app.weak_streak.protocol import VARIANTS, CheckRequired, Config  # noqa: E402


def _counts(c: dict) -> dict:
    return {
        v: {
            "weeks_evaluable": c["variants"][v]["weeks_evaluable"],
            "pairs_evaluable": c["variants"][v]["totals"]["pairs_evaluable"],
            "subs": [s["weeks_evaluable"] for s in c["variants"][v]["subs"]],
            "pairs_sha": c["variants"][v]["pairs_sha"],
        }
        for v in VARIANTS
    } | {"weeks": c["weeks"], "weeks_sha": c["weeks_sha"]}


def _brief(cmd: str, out: dict) -> dict:
    if cmd in ("count", "lock"):
        return {"id": out["id"], "counts": _counts(out["counts"])}
    if cmd == "run":
        rp = out["report"]
        fp = rp["first_page"]
        return {
            "run": out["run"]["id"],
            "verdict": fp["verdict"],
            "variants": {
                v: {
                    k: fp["variants"][v][k]
                    for k in ("weeks", "pairs", "overall", "lo", "hi", "verdict")
                }
                for v in VARIANTS
            },
            "direction_same": fp["direction_same"],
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
            from app.weak_streak import verify as VF

            out = VF.verify(cfg, now)
        else:
            from app.weak_streak import crosscheck as CC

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
