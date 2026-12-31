"""POC8-10 「사팔 검토 후보 고르기」 한 묶음 — 근거 · 조건 · 질문을 서버가 만들고 확인 표시를 붙인다(쓰기 0).

화면은 받은 묶음을 그대로 보이고, 저장할 때 내가 고르고 적은 칸(`MINE`)만 더해 그대로 돌려보낸다. 저장 검사는 확인 표시 하나로
'서버가 만든 그대로인지'를 본다 — 칸마다 다시 계산하거나 견주지 않는다(형수님 기준 2026-12-30: 계산과 글은 서버 한 곳 ·
서버 값은 표시 하나로 확인).

확인 표시는 묶음 내용의 해시다. 앞뒤 자료가 섞이거나 값이 깨지거나 빠진 묶음을 알아본다. 사람이 일부러 표시까지 다시 계산해
붙인 요청은 막지 않는다(혼자 쓰는 PC 프로그램이라 막을 상대가 없음).
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections import deque
from typing import Any, Mapping, Optional, Sequence

from app.weekly_grid_review import BASE
from app.weekly_grid_review_text import question

VERSION = "poc8_10_review_v3"  # v3 = 서버가 만들고 확인 표시를 붙임
OLD = ("poc8_10_review_v1", "poc8_10_review_v2")  # 다시 열기만
MINE = ("pre", "fixed_at", "final")  # 화면이 더하는 칸 — 내가 고르고 정한 것
COPIED = "signal dates daily_days month n_pop base official".split()

_views: deque[tuple[str, dict[str, Any]]] = deque(maxlen=4)  # 화면이 최근 읽은 응답


class PackError(ValueError):
    """묶음을 만들지 못한 이유(화면에 보이는 문장)."""


def remember(view: dict[str, Any]) -> str:
    """화면에 보낸 후보 자료를 기억한다 — 묶음은 화면이 보고 있는 그 자료로만 만든다."""
    read_id = uuid.uuid4().hex
    _views.append((read_id, view))
    return read_id


def recall(read_id: str) -> Optional[dict[str, Any]]:
    return next((v for i, v in tuple(_views) if i == read_id), None)


def _plain(v: Any) -> Any:
    """화면에 다녀오면 1.0 이 1 로 바뀐다 — 숫자는 모두 같은 표기로. 참 · 거짓은 숫자가 아니다."""
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v) + 0.0  # -0.0 → 0.0
    return v


def canonical(v: Any) -> str:
    return json.dumps(_plain(v), ensure_ascii=False, sort_keys=True, allow_nan=False)


def stamp(pack: Mapping[str, Any]) -> str:
    """확인 표시 — 내가 고르고 적은 칸을 뺀 모든 칸(이름 · 값 · 순서)."""
    made = {k: v for k, v in pack.items() if k not in (*MINE, "stamp")}
    return hashlib.sha256(canonical(made).encode("utf-8")).hexdigest()


def make(
    view: Mapping[str, Any],
    *,
    range_name: str,
    codes: Sequence[str],
    budget: Any,
    setting: Mapping[str, Any],
    budget_in_question: bool,
) -> dict[str, Any]:
    """화면이 보고 있는 자료(`view`)와 고른 것 · 내 조건으로 한 묶음. 잘못된 조건은 `SettingError`."""
    from app.grid_compare.settings import parse_budget, parse_setting

    allowed = set(view["ranges"].get(range_name) or ()) - {BASE}
    if not 1 <= len(codes) <= 2 or len(set(codes)) != len(codes):
        raise PackError("후보는 한 종목 또는 두 종목을 골라 주세요")
    if not set(codes) <= allowed:
        raise PackError("고른 후보가 지금 범위에 없습니다 — 다시 골라 주세요")
    rows = {r["code"]: r for r in view["rows"]}
    pack = {k: view[k] for k in COPIED} | {
        "version": VERSION,
        "days": len(view["days"]),
        "range": range_name,
        "range_title": view["range_text"][range_name]["full"],
        "picks": [rows[c] for c in codes],
        # 지난 모의 설정은 근거가 아니라서 묶음에 넣지 않는다
        "kodex": {k: v for k, v in view["kodex"].items() if k != "plan"},
        "budget": parse_budget(budget),
        "setting": parse_setting(setting).to_dict(),
        "budget_in_question": budget_in_question,
    }
    pack["question"] = question(pack)
    return pack | {"stamp": stamp(pack)}
