"""POC8-10 — PC 「주간 ETF 점검」 「사팔 검토 후보 고르기」 조회(PLAN V1 §4 · §6 · 판정 §1).

- `GET /weekly/grid-review`         : 두 범위의 후보 · KODEX 200 · 주 마감 흐름 · 가격 근거.
  [후보 고르기 시작]을 눌렀을 때만 부른다. 이번 주 순위는 「이번 주 선별식 비교」와 같은 판정 ·
  같은 계산 결과를 다시 쓴다(같은 자료면 다시 계산하지 않음).
- `POST /weekly/grid-review/pack`   : 화면이 보고 있는 후보 자료와 고른 것 · 내 조건으로 만든 한 묶음(근거 · 질문 · 확인 표시).
  자료를 다시 읽지 않는다. 화면은 이 묶음을 그대로 보이고 복사하고 저장한다.
- `GET /weekly/grid-review/records` : 이 출처로 저장한 최근 기록 한 건의 요약(후보 자료를 읽지 않음).

모두 쓰기 0(기록 파일이 없으면 만들지 않음) · 저장은 기존 `POST /decision/sessions`
(검사 = `app/weekly_grid_review_record.py`).
PC 실행 환경 확인은 같은 화면의 다른 조회와 같은 함수를 쓴다. 예상 밖 오류는 `error` 상태로 답한다(500 아님).
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, StrictBool

from app import api_forward_record as FR
from app import api_selection_compare as SC

router = APIRouter()
logger = logging.getLogger(__name__)


class PackRequest(BaseModel):
    read_id: str
    range: str
    codes: list[str]
    budget: Any = None
    setting: dict[str, Any]
    budget_in_question: StrictBool


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _root() -> Path:
    return Path(__file__).resolve().parents[1]


def _error(text: str) -> dict[str, Any]:
    return {"state": "error", "code": "ERROR", "text": text, "detail": None}


@router.get("/weekly/grid-review")
def get_grid_review(request: Request) -> dict[str, Any]:
    FR._pc_request(request, write=False)
    db, cfg = FR.paths()
    from app import weekly_grid_review as GR
    from app import weekly_grid_review_pack as PK

    now = _now()
    try:
        status, cur = SC.review_source(db, cfg)
        out = GR.build(status, cur, _root(), now, status["bundle_running"])
        if not FR._jsonable(out):
            raise ValueError("응답으로 보낼 수 없는 값이 듦")
        if out["state"] == "ok":
            out["read_id"] = PK.remember(out)
    except Exception as e:  # noqa: BLE001 — 이 칸에만 사유(다른 칸은 그대로)
        logger.exception("grid review failed")
        out = _error(f"후보 자료를 만들지 못했습니다({type(e).__name__})")
    return {"now": now.isoformat(), **out}


@router.post("/weekly/grid-review/pack")
def post_pack(req: PackRequest, request: Request) -> dict[str, Any]:
    FR._pc_request(request, write=False)
    from app import weekly_grid_review_pack as PK
    from app.grid_compare.settings import SettingError

    view = PK.recall(req.read_id)
    if view is None:  # 서버를 다시 켰거나 그 뒤로 여러 번 다시 읽음
        raise HTTPException(409, "후보 자료를 다시 읽어야 질문을 만들 수 있습니다")
    try:
        return PK.make(
            view,
            range_name=req.range,
            codes=req.codes,
            budget=req.budget,
            setting=req.setting,
            budget_in_question=req.budget_in_question,
        )
    except SettingError as e:
        raise HTTPException(422, f"사팔 조건 확인 필요 — {e.message}") from e
    except PK.PackError as e:
        raise HTTPException(422, str(e)) from e


@router.get("/weekly/grid-review/records")
def get_last_record(request: Request) -> dict[str, Any]:
    FR._pc_request(request, write=False)
    from app import decision_evidence_readonly as RO
    from app import decision_evidence_store as DS
    from app.weekly_grid_review_record import SOURCE_SCREEN, label

    try:
        got = RO.latest_record(db_path=DS.DEFAULT_DB_PATH, source_screen=SOURCE_SCREEN)
    except Exception as e:  # noqa: BLE001
        logger.exception("grid review: last record failed")
        return {"error": f"최근 기록을 읽지 못함({type(e).__name__})", "last": None}
    if got is None:
        return {"error": None, "last": None}
    last = {k: got[k] for k in ("id", "created_at", "asof")} | {
        "target_label": label(SOURCE_SCREEN, got["data_quality_snapshot"]),
        "summary": got["user_memo"],
    }
    return {"error": None, "last": last}
