"""POC8-10 「사팔 검토 후보 고르기」 기록 규칙(설계 §4 · PLAN §5 · 판정 §3) — 저장소 `insert_record` 한 곳에서 검사한다.

저장 위치는 기존 `ai_session_records` 한 줄(새 표 · 열 없음)이다.

- `candidate_snapshot` = 제시한 후보 한둘 · `asof` = 기준일(최근 완료 주 마감) · `user_memo` = 이유 한 줄 ·
  `next_checks` = 다음 확인 한 가지 · 기존 판정 칸 = '미기록'
- `data_quality_snapshot["grid_review"]` = 처음 복사한 때의 한 묶음(`app/weekly_grid_review_pack.py` 가 만든
  근거 · 조건 · 질문)과 내가 고른 것(AI 보기 전 선택 · 정한 시각 · 최종 선택 · AI 의견 참고 여부)
- 최종 선택 · AI 의견 참고 여부 · 이유 · 다음 확인은 비워도 저장한다(Q4 ~ Q6 판정 §2). 최종 선택이 비면(None) '선택 안 함'이고
  '모두 보류'(hold)와 다르다. 꼭 있어야 하는 것은 AI 보기 전 선택과 AI 답 한 건(저장소 공통 규칙)이다.

검사는 두 가지다. 서버가 만든 값은 확인 표시 하나로 그대로인지 보고, 내가 고르고 적은 칸만 따로 본다. 다시 열 때는 저장한 값만 그린다.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Optional, Sequence

SOURCE_SCREEN = "weekly_grid_review"
KEY = "grid_review"
HOLD = "hold"  # 모두 보류
KST = timezone(timedelta(hours=9))
FILTERS = ("inverse", "leveraged", "synthetic", "futures")  # 질문에 적은 제외 조건
AI_USE = ("used", "read_only")  # 참고해서 정함 · 읽었지만 참고하지 않음


class _Bad(ValueError):
    """저장하지 않을 이유(화면에 보이는 문장)."""


def _need(ok: bool, why: str) -> None:
    if not ok:
        raise _Bad(why)


def _one_line(v: object) -> bool:
    """비었거나 한 줄."""
    return isinstance(v, str) and "\n" not in v.strip()


def _at(v: object) -> datetime:
    try:
        t = datetime.fromisoformat(v.replace("Z", "+00:00"))  # type: ignore[attr-defined]
    except (AttributeError, ValueError):
        raise _Bad("선택 시각을 읽을 수 없음") from None
    _need(t.tzinfo is not None, "선택 시각에 시간대가 없음")
    return t


def _check(
    asof: str,
    filters: Mapping[str, Any],
    candidates: Sequence[Any],
    question: str,
    verdict: str,
    memo: str,
    checks: Sequence[Any],
    g: Mapping[str, Any],
) -> None:
    from app.weekly_grid_review_pack import VERSION, canonical, stamp

    # 서버가 만든 값 — 확인 표시가 맞으면 만든 그대로다
    _need(g["version"] == VERSION, "묶음의 판이 다름")
    _need(g["stamp"] == stamp(g), "질문과 근거가 서버가 만든 것과 다름")
    picks = g["picks"]
    shown = [
        [c["rank"], c["ticker"], c["name"], c["one_month_return_pct"]]
        for c in candidates
    ]
    made = [[p["rank"], p["code"], p["name"], p["ret"]] for p in picks]
    outside = [asof, question, shown, filters]
    want = [g["signal"], g["question"], made, {f"exclude_{k}": True for k in FILTERS}]
    _need(canonical(outside) == canonical(want), "기록의 칸이 묶음과 다름")
    # 내가 고르고 적은 칸
    choices = (*(p["code"] for p in picks), HOLD)
    pre, final = g["pre"], g["final"]
    same = set(pre) == {"choice", "at"} and set(final) == {"choice", "ai_use"}
    _need(same, "당시 검토 묶음의 형식이 약속과 다름")
    _need(pre["choice"] in choices, "AI 보기 전 선택이 제시한 후보에 없음")
    picked = _at(pre["at"])
    _need(picked <= _at(g["fixed_at"]), "선택보다 질문이 먼저임")
    late = picked.astimezone(KST).date().isoformat() >= asof
    _need(late, "선택 시각이 기준일보다 앞섬")
    # 아래 네 칸은 비워도 된다 — 있으면 정해진 모양이어야 한다
    _need(final["choice"] in (None, *choices), "최종 선택이 제시한 후보에 없음")
    _need(final["ai_use"] in (None, *AI_USE), "AI 의견 참고 여부 확인 필요")
    _need(_one_line(memo), "이유는 한 줄로 적어 주세요")
    one = len(checks) <= 1 and all(map(_one_line, checks))
    _need(one, "다음에 확인할 자료는 한 가지만 적어 주세요")
    _need(verdict == "unrecorded", "이 기록의 기존 판정 칸은 '미기록'이어야 함")


def error(
    *,
    asof: str,
    source_screen: str,
    filters: Mapping[str, Any],
    candidate_snapshot: Sequence[Any],
    question_text: str,
    user_verdict: str,
    user_memo: str,
    next_checks: Sequence[Any],
    snapshots: Mapping[str, Any],
) -> Optional[str]:
    """쓰기 검사 — 어긋나면 사유 문장 · 아니면 None. 다른 출처의 기록은 그대로 통과."""
    quality = snapshots.get("data_quality_snapshot") or {}
    if source_screen != SOURCE_SCREEN:
        return f"{KEY} 칸은 {SOURCE_SCREEN} 기록에만 씀" if KEY in quality else None
    filled = sorted(k for k, v in snapshots.items() if v)
    if filled != ["data_quality_snapshot"] or set(quality) != {KEY}:
        return "이 기록은 당시 검토 묶음 하나만 담음"
    try:
        _check(
            asof,
            filters,
            candidate_snapshot,
            question_text,
            user_verdict,
            user_memo,
            next_checks,
            quality[KEY],
        )
    except _Bad as e:
        return str(e)
    except (TypeError, ValueError, AttributeError, LookupError, ArithmeticError):
        return "당시 검토 묶음의 형식이 약속과 다름"
    return None


def saved_before(
    con: sqlite3.Connection, source_screen: str, same: Mapping[str, str]
) -> Optional[dict[str, str]]:
    """묶음 · 답 · 의견이 모두 같은 기록이 이미 있으면 그 기록 — 응답을 받지 못해 다시 누른 저장이 두 건이 되지 않게.

    찾기와 저장 사이에 같은 요청이 끼어들지 못하게 쓰기 잠금부터 잡는다(호출한 쪽이 이어서 저장하고 끝낸다)."""
    if source_screen != SOURCE_SCREEN:
        return None
    con.execute("BEGIN IMMEDIATE")
    where = " AND ".join(f"{k} = ?" for k in ("source_screen", *same))
    row = con.execute(
        f"SELECT id, created_at FROM ai_session_records WHERE {where}",
        (source_screen, *same.values()),
    ).fetchone()
    return {"id": row[0], "created_at": row[1]} if row else None


def label(source_screen: object, quality: object) -> Optional[str]:
    """목록 표시용 최종 선택 — '이름(코드)' · '모두 보류' · '선택 안 함' · 그 밖의 기록은 None."""
    if source_screen != SOURCE_SCREEN:
        return None
    try:
        g = quality[KEY]  # type: ignore[index]
        choice = g["final"]["choice"]
        if choice is None:
            return "선택 안 함"
        if choice == HOLD:
            return "모두 보류"
        return next(f"{p['name']}({choice})" for p in g["picks"] if p["code"] == choice)
    except (KeyError, TypeError, StopIteration):
        return "최종 선택 확인 필요"


def summary(record: Mapping[str, Any]) -> Optional[str]:
    """목록 요약 — 이유를 비운 기록에 AI 답이 내 이유처럼 보이지 않게 한다 · 그 밖은 None(공통 규칙)."""
    blank = not record["user_memo"].strip()
    return (
        "이유 적지 않음" if record["source_screen"] == SOURCE_SCREEN and blank else None
    )


def readable(quality: Any) -> Any:
    """기록 상세 — 표 글을 담지 않던 때(v1 · v2)의 묶음이면 저장한 값으로 글을 붙인 사본을 돌려준다(기록은 그대로)."""
    from app.weekly_grid_review_pack import OLD
    from app.weekly_grid_review_text import fill_old

    try:
        if quality[KEY]["version"] not in OLD:
            return quality
        return {**quality, KEY: fill_old(quality[KEY])}
    except (KeyError, TypeError, ValueError, AttributeError, ArithmeticError):
        return quality  # 다른 출처의 기록이거나 읽을 수 없는 모양 — 저장한 그대로
