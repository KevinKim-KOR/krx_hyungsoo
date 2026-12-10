"""POC8-01 전향 모의 관측 — 맥북 주간 CLI(관측 기준 · PLAN V1 · 설계자 PLAN 판정 2026-12-10).

```text
check [--week YYYY-MM-DD]          주간 판단 기록(기본 = 이미 금요일에 이른 가장 최근 주) · 반등이면 두 sha256 을 개장 전 보고
report --week D --at ISO --ref R --body SHA --seal SHA
                                   개장 전 보고 연결(대화에 남긴 시각 · 그때 보고한 두 해시)
report --week D --none --ref R     개장 전 보고 없음 기록(→ 확정 근거 미확보)
                                   보고 시각이 개장 정각 · 뒤면 → 개장 뒤 확인(전향 아님)
score                              첫 전향 사례 10일째 채점(PC 시세 동일 수집판 가격 손익 모의)
```
마지막 줄 = `RESULT {json}` · 종료 코드 0 = 됨 · 2 = 확인 필요(CheckRequired · 그 밖의 예외)
"""

from __future__ import annotations

import argparse
import json
import sys
import traceback
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from app.regime_compare import forward as FW  # noqa: E402
from app.regime_compare import forward_records as FR  # noqa: E402
from app.regime_compare import forward_score as FS  # noqa: E402
from app.regime_compare.protocol import CheckRequired  # noqa: E402

WORDS = {
    "none": "기록 없음",
    "interrupted": "중단(확정 파일 없음)",
    "no_data": "대기 · 자료 미확보",
    "not_met": "대기 · 반등 조건 아님",
    "after_open": "반등 · 개장 뒤 확인(확정 · 보고가 개장 정각이거나 뒤 · 전향 아님)",
    "report_wait": "반등 · 개장 전 확정 · 보고 연결 전",
    "forward": "전향 확정",
    "unproven": "반등 · 확정 근거 미확보(개장 전 보고를 확인할 수 없음)",
    "damaged": "확인 필요(기록 손상)",
}
SCORE_WORDS = {
    "no_case": "전향 확정 사례 없음",
    "not_yet": "10번째 거래일 코스피 행 아직 없음",
    "held": "평가 보류",
    "done": "채점 완료",
}


def week_line(o: dict) -> str:
    """한 줄 결론(예: 2026-12-11 = 대기 · 반등 조건 아님 · 열린 사례 안 +10% 회복 뒤(2026-11-30))."""
    head = f"{o['j'] or o['monday'] + ' 주'} = {WORDS[o['state']]}"
    if o["state"] == "damaged":
        return f"{head} · {o['error']}"
    if o["status"] == "no_data":
        return f"{head} · {o['problems'][0]}"
    c = o["cls"]
    if c is None:
        return head
    if c["case"] is None:
        why = "열린 급락 사례 없음"
    elif c["reached_10"]:
        why = f"열린 사례({c['case']}) 안 +10% 회복 뒤({c['first_10']})"
    else:
        why = f"사례 {c['case']} · 저점 {c['low']} · 회복률 {c['recovery'] * 100:.2f}%"
    return f"{head} · {why} · 분류 {c['regime']}"


def score_line(o: dict) -> str:
    head = f"채점 = {SCORE_WORDS[o['state'] or o['result']]}"
    if o["state"] == "held":
        return f"{head} · {o['problems'][0]}"
    if o["state"] == "done":
        t = o["result_table"]
        now, wait = t["now"], t["wait"]
        ch = o["schedule"]["changes"]
        moved = f" · 일정 변경 {len(ch)}건(예정 ↔ 실제)" if ch else ""
        return (
            f"{head} · 바로 진입 {now['ret'] * 100:.2f}% (낙폭 {now['mdd'] * 100:.2f}%)"
            f" · 한 주 대기 {wait['ret'] * 100:.2f}% (낙폭 {wait['mdd'] * 100:.2f}%)"
            f" · 차이 {t['diff_ret'] * 100:.2f}%p{moved} · {o['label']}"
        )
    return head


def _check_required(why: str) -> int:
    print(
        "RESULT "
        + json.dumps({"status": "CHECK_REQUIRED", "error": why}, ensure_ascii=False)
    )
    return 2


def _at(s: str) -> datetime:
    t = FR.when(s)
    if t is None:
        raise CheckRequired(f"--at 은 시간대가 있는 ISO 시각이어야 함: {s}")
    return t


def main(
    argv: list[str] | None = None, cfg: FW.FConfig | None = None, now=FW.clock
) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=("check", "report", "score"))
    ap.add_argument("--week")
    ap.add_argument("--at")
    ap.add_argument("--none", action="store_true")
    ap.add_argument("--ref")
    ap.add_argument("--body")
    ap.add_argument("--seal")
    a = ap.parse_args(argv)
    cfg = cfg or FW.FConfig()
    try:
        wk = None if a.week is None else FR.day(a.week)
        if a.week is not None and wk is None:
            raise CheckRequired(f"--week 은 YYYY-MM-DD: {a.week}")
        if a.cmd == "check":
            out = FW.check(cfg, wk, now)
            text = week_line(out)
        elif a.cmd == "report":
            full, some = bool(a.at and a.body and a.seal), bool(
                a.at or a.body or a.seal
            )
            if wk is None or not a.ref or (a.none and some) or not (a.none or full):
                raise CheckRequired(
                    "report 는 --week · --ref 와 (--at · --body · --seal) 또는 --none"
                )
            at = None if a.none else _at(a.at or "")
            out = FW.report(cfg, wk, at, a.ref, a.body, a.seal, now)
            text = week_line(out)
        else:
            out = FS.score(cfg, now)
            text = score_line(out)
    except CheckRequired as e:
        return _check_required(str(e))
    except Exception as e:  # noqa: BLE001 — 어떤 실패든 RESULT 줄 + 종료 코드 2
        traceback.print_exc()
        return _check_required(f"{type(e).__name__}: {e}")
    print(text)
    print("RESULT " + json.dumps(out, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
