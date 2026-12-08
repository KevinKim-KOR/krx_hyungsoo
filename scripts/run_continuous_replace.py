"""POC7-18 주간 ETF 유지 · 교체의 연속 계좌 검증 — 맥북 연구 CLI(설계 V1 · PLAN V1 · PLAN 판정 2026-12-08).

```text
count                  분모(선정 시점 값 · 행 · 체결 가능 · 가격 구간 · 계좌 값 없음) — 기록만
lock [--reason R]      잠금(설정 · 봉인 · 코드 · 보관 파일 · 환경 · 분모 = 코드 기대값 · 판정서 §3 일곱 값)
run                    공식 실행 한 번(잠금과 같을 때만 · 당시 코드 보관)
verify                 독립 재계산 대조(다른 읽기 경로 · 모든 칸 · 기록 밖 고정값)
check                  AC1 대조(POC7-15 공식 주 기록의 B · 신호일 뒤 값을 지운 자료로 같은 판단인지)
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

from app.continuous_replace import flow as FL  # noqa: E402
from app.continuous_replace.protocol import BASE, CheckRequired, Config  # noqa: E402


def _brief(cmd: str, out: dict) -> dict:
    if cmd in ("count", "lock"):
        return {"id": out["id"], "counts": out["counts"]}
    if cmd == "run":
        rp = out["report"]
        j = rp["judgment"]
        s = rp["summary"]
        return {
            "run": out["run"]["id"],
            "judgment": j["label"],
            "failed": j["failed"],
            "diff": (
                None if s is None else {k: s[k]["diff"] for k in ("c0", "c20", "c40")}
            ),
            "base": BASE,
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
            from app.continuous_replace import verify as VF

            out = VF.verify(cfg, now)
        else:
            from app.continuous_replace import crosscheck as CC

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
