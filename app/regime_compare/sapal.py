"""박스권 사팔 깔때기 — 수와 사유만(설계 V1 §4 · PLAN V1 §6 · 판정 Q2 (a)) · 손익 재생 없음.

```text
판단일   맥 시세 DB 코스피 축의 달력 주 마지막 거래일 · 2021-01-08 ~ 2026-12-04 · 주 비교표와 같은 상황 규칙
1단계    박스 판단일
2단계    10일 창(코스피 · 069500 날짜 합집합에서 판단일 다음 10일)이 모두 확정 행(POC7-17 closed_row = 장 마감 ≤ 받은 시각
         ≤ 관찰 시각 · PLAN V1 §6 '확정 행 안')
3단계    판단일 · 10일 모두 네 값 맞음 · 원가격 근거(POC7-17 is_raw) · 분배락 확인 기간 안 · 판단일 뒤 ~ 10일째 분배락 없음
4단계    체결 순서 — 3단계가 0주라 확인 대상 0주(3단계가 0이 아니면 판정 범위 밖이라 멈춤)
덧붙임   3단계를 갖춘 모든 판단일(상황 무관)과 원가격 근거 첫날 이후 판단일의 근거 범위
```
"""

from __future__ import annotations

from collections import Counter
from datetime import date, timedelta
from typing import Any, Optional

from app.drawdown_reentry import data as DD
from app.grid_paper import prices as PR
from app.market_briefing.calendar import is_fallback_trading_day
from app.range_paper.availability import parse_time
from app.regime_compare import regimes as RG
from app.regime_compare.inputs import etf_rows
from app.regime_compare.protocol import (
    HOLD,
    SAPAL_FIRST,
    SAPAL_LAST,
    SAPAL_OBS,
    CheckRequired,
)


def _after(day: str, n: int) -> str:
    """공통 거래일 계약(평일 fallback)으로 n 거래일 뒤 — 자료 축 끝 뒤 창 이름만."""
    d = date.fromisoformat(day)
    while n > 0:
        d += timedelta(days=1)
        if is_fallback_trading_day(d):
            n -= 1
    return d.isoformat()


def _md(day: str) -> str:
    d = date.fromisoformat(day)
    return f"{d.month}/{d.day}"


class _Days:
    def __init__(self, market: dict[str, Any], idx: dict, cov: PR.Coverage) -> None:
        self.rows = etf_rows(market)
        self.obs = parse_time(SAPAL_OBS)
        self.idx, self.cov = idx, cov

    def closed(self, d: str) -> bool:
        r = self.rows.get(d)
        return r is not None and PR.closed_row(r, self.obs)

    def lack(self, d: str) -> list[str]:
        """확정 행에서 3단계에 모자란 것(없으면 빈 목록)."""
        r = self.rows[d]
        out = []
        if r.values() is None:
            out.append("시가 · 고가 · 저가(종가만 있거나 네 값이 맞지 않음)")
        if not PR.is_raw(r, self.idx):
            out.append("원가격 근거")
        if not self.cov.covers(d):
            out.append("분배락 확인")
        return out

    def raw(self, d: str) -> bool:
        return self.closed(d) and not self.lack(d)


def _stage(
    J: str, days: list[str], dd: _Days, ax_last: str
) -> tuple[int, Optional[str], Optional[str], int]:
    """(통과한 마지막 단계 1 ~ 3 · 사유 묶음 · 사유 · 1일째부터 근거가 이어진 날 수)."""
    run = 0
    for d in days:
        if not dd.raw(d):
            break
        run += 1
    if len(days) < HOLD:
        d10 = _md(_after(ax_last, HOLD - len(days)))
        if not days:
            return 1, "평가 창 미완료", f"가격 행이 없고 {d10}까지의 평가 창 미완료", 0
        have = _md(days[0]) if len(days) == 1 else f"{_md(days[0])} ~ {_md(days[-1])}"
        noraw = [d for d in days if not dd.raw(d)]
        if not noraw:
            why = f"{have} 가격 행 · 근거는 있으나 {d10}까지의 평가 창 미완료"
        elif len(noraw) == len(days):
            why = f"{have} 가격 행은 있으나 원가격 · 분배락 확인 근거가 없고, {d10}까지의 평가 창도 미완료"
        else:
            why = f"{have} 가격 행 중 {_md(noraw[0])}부터 원가격 · 분배락 확인 근거가 없고, {d10}까지의 평가 창도 미완료"
        return 1, "평가 창 미완료", why, run
    for n, d in enumerate(days, 1):
        if not dd.closed(d):
            return 1, "확정 행 없음", f"{n}일째({_md(d)}) 확정 행 없음", run
    if not dd.closed(J):
        return 2, "판단일 확정 행 없음", f"판단일({_md(J)}) 확정 행 없음", run
    if dd.lack(J):
        return (
            2,
            "판단일 원가격 근거 · 분배락 확인 없음",
            f"판단일({_md(J)}) {' · '.join(dd.lack(J))} 없음",
            run,
        )
    if run < HOLD:
        d = days[run]
        why = f"{run + 1}일째({_md(d)})부터 {' · '.join(dd.lack(d))} 없음"
        return 2, "평가 창 원가격 근거 · 분배락 확인 없음", why, run
    ex = sorted(x for x in dd.cov.ex_dates if J < x <= days[-1])
    if ex:
        return 2, "판단일 뒤 분배락", f"판단일 뒤 분배락 {_md(ex[0])}", run
    return 3, None, None, run


def funnel(
    market: dict[str, Any], idx: dict, cov: PR.Coverage, info: dict[str, Any]
) -> dict[str, Any]:
    kd = [r[0] for r in market["kospi"]]
    k = [DD.cents(r[1]) for r in market["kospi"]]
    ss = RG.cases(k)
    js = RG.week_ends(kd, SAPAL_FIRST, SAPAL_LAST)
    dd = _Days(market, idx, cov)
    ax = sorted(set(kd) | set(dd.rows))
    pos = {d: i for i, d in enumerate(ax)}
    first_raw = info["raw_days"][0] if info["raw_days"] else None
    regimes: Counter = Counter()
    box, full, recent = [], [], []
    for j in js:
        J = kd[j]
        cls = RG.classify(k, j, ss)
        regimes[cls["regime"]] += 1
        days = ax[pos[J] + 1 : pos[J] + 1 + HOLD]  # noqa: E203
        st, group, why, run = _stage(J, days, dd, ax[-1])
        sh = cls.get("shape")  # 20 · 60거래일 미만 유보는 모양 칸 없음
        row = {
            "j": J,
            "regime": cls["regime"],
            "why": cls["why"],
            "stage": st,
            "stop": group,
            "detail": why,
            "raw_run": run,
            "overlap": None if sh is None else sh["overlap"] / 100,
            "total": None if sh is None else sh["total"] / 100,
        }
        if cls["regime"] == "box":
            box.append(row)
        if st == 3:
            full.append(row)
        if first_raw is not None and J >= first_raw:
            recent.append(row)
    n2 = sum(1 for r in box if r["stage"] >= 2)
    n3 = sum(1 for r in box if r["stage"] >= 3)
    if n3:
        raise CheckRequired(
            "사팔 비교 가능한 박스 주가 생김 — 판정 Q2 (a) 범위 밖(설계자 확인 필요)"
        )
    return {
        "range": [kd[js[0]], kd[js[-1]]],
        "weeks": len(js),
        "regimes": dict(sorted(regimes.items())),
        "box": len(box),
        "window": n2,
        "raw": n3,
        "order": 0,
        "stops": dict(sorted(Counter(r["stop"] for r in box if r["stop"]).items())),
        "box_weeks": box,
        "full_raw": full,
        "recent": recent,
        "evidence": info,
        "kospi": {"first": kd[0], "last": kd[-1], "rows": len(kd)},
        "etf": {
            "first": market["etf"][0][0],
            "last": market["etf"][-1][0],
            "rows": len(market["etf"]),
        },
    }
