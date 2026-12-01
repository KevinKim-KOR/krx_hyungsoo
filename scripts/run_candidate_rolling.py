"""POC7-07 주간 ETF 선별 가중치 재선택 — 맥북 연구 CLI(설계 V1 · PLAN V1 §0-2 · 설계자 PLAN 판정 2026-11-30).

```text
count                  분모(선정까지 · 달력 창 · 가격 평가 없음) — 기록만
lock [--reason R]      잠금(설정 · 판정 수치 · 동률 기준 · 코드 · 환경 · 봉인 · 분모 · 주 기록)
run                    공식 실행 한 번(잠금과 같을 때만)
verify                 독립 재계산 대조
check                  AC1 — POC7-05 정정 잠금 실행과 1개월 순위 · 50:50 칸 대조(읽기만)
page [--out F]         결과 한 장(PC 시세 DB 읽기 전용) — HTML 을 F 에 쓰거나 요약만
```
마지막 줄 = `RESULT {json}` · 종료 코드 0 = 됨 · 2 = 확인 필요(r1 F1):
  CheckRequired · 그 밖의 예외(손상 파일 해석 실패 등 · 표준 오류에 자세한 사유 · r2 F5) ·
  verify / check 의 MISMATCH · page 의 공식 기록 손상 또는 독립 검산 일치 아님(검산 전 · 불일치 · 검산 뒤 바뀜)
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

from app.candidate_rolling import crosscheck as CC  # noqa: E402
from app.candidate_rolling import flow as FL  # noqa: E402
from app.candidate_rolling.protocol import CheckRequired, Config  # noqa: E402

MARKET_DB = REPO / "state" / "market" / "market_data.sqlite"


def _brief(cmd: str, out: dict) -> dict:
    if cmd == "count":
        return {"id": out["id"], "counts": out["counts"]}
    if cmd == "lock":
        return {"id": out["id"], "counts": out["counts"]}
    if cmd == "run":
        rep = out["report"]
        return {
            "run": out["run"]["id"],
            "selection": rep["selection"],
            "judge": {r: j["label"] for r, j in rep["judge"].items()},
        }
    if cmd in ("verify", "check"):
        return {
            "id": out["id"],
            "status": out["status"],
            "checked": out["checked"],
            "mismatches": out["mismatches"][:10],
        }
    return out


def needs_check(cmd: str, brief: dict) -> bool:
    """RESULT 를 냈어도 확인이 필요한 결과(r1 F1) — 종료 코드만 보는 호출자도 놓치지 않게."""
    if cmd in ("verify", "check"):
        return brief["status"] != "MATCH"
    if cmd == "page":
        off = brief["official"]
        return off == "error" or (off == "ok" and brief["verify"] != "MATCH")
    return False


def _check_required(why: str) -> int:
    print(
        "RESULT "
        + json.dumps({"status": "CHECK_REQUIRED", "error": why}, ensure_ascii=False)
    )
    return 2


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=("count", "lock", "run", "verify", "check", "page"))
    ap.add_argument("--reason")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    cfg = Config()
    now = datetime.now(timezone.utc)
    try:
        if a.cmd == "count":
            out = FL.count(cfg, now)
        elif a.cmd == "lock":
            out = FL.lock(cfg, now, a.reason)
        elif a.cmd == "run":
            out = FL.run(cfg, now)
        elif a.cmd == "check":
            out = CC.check(cfg, now)
        elif a.cmd == "verify":
            from app.candidate_rolling import verify as VF

            out = VF.verify(cfg, now)
        else:
            from app.candidate_rolling import page as PG

            data = PG.latest(cfg, MARKET_DB, now)
            if (
                a.out
            ):  # 공식 결과 쪽 그리기 실패 = 그 부분만 낮춘 화면 · 요약도 낮춘 값(종료 2 · r4 F9)
                html, data = PG.render_page(data)
                Path(a.out).write_text(html, encoding="utf-8")
            out = PG.brief(data)
    except CheckRequired as e:
        return _check_required(str(e))
    # 어떤 실패든 RESULT 줄 + 종료 코드 2(PLAN §4 · r2 F5) · 자세한 사유는 표준 오류로
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        return _check_required(f"{type(e).__name__}: {e}")
    brief = _brief(a.cmd, out)
    print("RESULT " + json.dumps(brief, ensure_ascii=False, default=str))
    return 2 if needs_check(a.cmd, brief) else 0


if __name__ == "__main__":
    raise SystemExit(main())
