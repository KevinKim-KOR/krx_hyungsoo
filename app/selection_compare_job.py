"""POC7-08 — 「이번 주 선별식 비교」 후보 계산을 8000 서버 밖 별도 프로세스에서(api_selection_compare._run_job 이 부름).

같은 프로세스에서 돌리면 약 10초 동안 CPU 를 쥐어 같은 화면의 다른 조회를 늦춘다(2026-12-01 실측: 전향 기록 상태
2.2 → 4.4초 · 주간 검토 0.5 → 1.3초 · 실화면에서 서버 첫 조회와 겹쳐 10초 제한 초과). 별도 프로세스면 서버는 기다리기만
하고, 계산에 쓴 한 판 문맥(약 55MB)도 프로세스와 함께 사라진다.

읽기만(시세 DB 한 판 · 쓰기 0) · 표준 출력 마지막 줄 = 계산 결과 JSON(ASCII).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Mapping

from app import windows_compat  # noqa: F401  # 윈도우 보충 — 잠금을 쓰는 모듈보다 먼저


def _gap(rows: list[Any], days: list[str]) -> Any:
    """값이 빈 날들의 사유 — 모두 같으면 그 사유, 섞였으면 'mixed'(첫 사유를 다른 날에 붙이지 않음)."""
    from app.candidate_compare import current as CU

    why = {CU._week_closes(rows, [d])[1] for d in days} - {None}
    return "mixed" if len(why) > 1 else next(iter(why), None)


def review_rows(
    build: dict[str, Any],
    cur: dict[str, Any],
    prices: Mapping[str, list[Any]],
    is_trading: Callable[[str], bool],
) -> dict[str, Any]:
    """POC8-10 「사팔 검토 후보 고르기」용 — 이미 계산한 판에서 두 범위 종목과 KODEX 200 의 값만 꺼낸다(순위 순).

    같은 화면의 두 칸이 같은 주를 두 번 계산하지 않게 비교 결과에 함께 담는다(비교 응답에는 싣지 않음).
    `days` = 첫 주 마감일 ~ 기준일의 거래일 · `day_closes` = 같은 판(`prices`)의 그날 저장 종가(판정 Q6). 종가로 보는
    조건은 주 마감값과 같다(마감 뒤 저장한 유효 값만 · 아니면 None 과 사유)."""
    from app import trading_day_once as TD
    from app.candidate_compare import current as CU

    keep = {c for r in cur["ranges"].values() for c in r["codes"]}
    dates = build["weekly"]["dates"]
    days = TD.between(dates[0], dates[-1], is_trading) if dates else []
    out: dict[str, Any] = {"dates": dates, "days": days, "base": None, "rows": []}
    for x in build["items"]:
        if x["ticker"] != "069500" and x["ticker"] not in keep:
            continue
        own = prices.get(x["ticker"], [])
        row = {
            "code": x["ticker"],
            "name": x["name"],
            "rank": x["rank"],
            "ret": x["one_month"]["value"],
            "closes": x["closes"],
            "week_gap": _gap(own, dates or []) or x["week_gap"],
            "day_closes": CU._week_closes(own, days)[0],
            "day_gap": _gap(own, days),
        }
        if row["code"] == "069500":
            out["base"] = row
        if row["code"] in keep:
            out["rows"].append(row)
    return out


def compute(db: Path, chosen: str) -> dict[str, Any]:
    """잠근 식으로 이번 주 두 범위 · 두 식(POC7-05 current.context + this_week 그대로) + 1개월 기간."""
    from app import trading_day_once as TD
    from app.candidate_scoring import current as CUR

    ctx = CUR.context(Path(db), None, TD.once())
    try:
        cur = CUR.this_week(ctx, chosen, "official")
        if cur.get("state") == "ok":
            build = CUR.snap(ctx, cur["signal"])["build"]
            one = (build.get("kodex") or {}).get("one_month") or {}
            cur["month"] = {"start": one.get("start"), "end": one.get("end")}
            cur["review"] = review_rows(build, cur, ctx.market["raw"], ctx.is_trading)
        return cur
    finally:
        CUR._SNAPS.pop(
            id(ctx), None
        )  # 같은 프로세스에서 부를 때(시험)도 문맥을 남기지 않음


def main(argv: list[str]) -> int:
    db, chosen = argv
    print(json.dumps(compute(Path(db), chosen)), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
