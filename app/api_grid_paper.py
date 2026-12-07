"""POC7-17 — PC 「사팔 모의 점검」(KODEX 200 지정가 분할 사팔 · 일봉 모의 · PLAN V2 §0 · §7).

- `GET  /grid-paper/state`   : 첫 화면(최근 확인 가격 · 기본 입력 · 사례 · 저장한 계획 · 근거가 필요한 날짜). 쓰기 0.
- `GET  /grid-paper/plan`    : 단계표(`base_price · step_pct · levels · budget`). 쓰기 0.
- `GET  /grid-paper/replay`  : 일봉 재생(`case=` · `plan=` · 또는 `base_date= …(+ end=)` 회고 검산). 쓰기 0.
- `POST /grid-paper/plans`   : 전향 모의 계획 저장(계획만 · 새 파일). 결과 `outcome` 칸 HTTP 200.
- `POST /grid-paper/evidence`: 가격 근거 추가(새 파일). 결과 `outcome` 칸 HTTP 200.

PC 실행 환경 · 묶음 작업 확인은 POC7-06 틀(`app/api_forward_record`)의 같은 함수를 쓴다(루프백 · Host · Origin 3000 ·
쓰기는 JSON). 묶음 작업([최신 자료 갱신]) 중에는 저장하지 않는다(refused). 같은 계획 파일을 쓰는 다른 경로가 없어
잠금 대기(409)는 생기지 않는다 — 같은 요청 id 가 동시에 오면 하나는 recorded · 다른 하나는 already.
연구 코드(`app/grid_paper`)는 요청 안에서 불러온다. 입력 오류는 `input_error` · 예상 밖 오류는 `error`(500 아님).
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app import api_forward_record as FR

router = APIRouter()
logger = logging.getLogger(__name__)

BUNDLE_TEXT = (
    "[최신 자료 갱신]이 진행 중이라 저장하지 않았습니다 — 끝난 뒤 다시 확인해 주세요"
)


class PlanRequest(BaseModel):
    request_id: Any = None
    base_price: Any = None
    step_pct: Any = None
    levels: Any = None
    budget: Any = None
    batch: Optional[str] = None


class EvidenceRequest(BaseModel):
    request_id: Any = None
    batch: Optional[str] = None
    rows: Any = None
    source: Any = None
    ex_dates: Any = []
    confirm_price: Any = False
    confirm_ex: Any = False


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _root() -> Path:
    return Path(__file__).resolve().parents[1]


def _safe(body: dict[str, Any], what: str) -> dict[str, Any]:
    if FR._jsonable(body):
        return body
    return {"error": f"{what} 응답으로 보낼 수 없는 값이 듦 — 개발자에게 알려 주세요"}


def _read(what: str, fn) -> dict[str, Any]:
    from app.grid_paper.plan import PlanInputError
    from app.grid_paper.view import ViewError
    from app.range_paper.inputs import InputError

    try:
        return _safe(fn(), what)
    except (PlanInputError, ViewError, InputError) as e:
        return {"input_error": str(e)}
    except Exception as e:  # noqa: BLE001 — 화면에 사유를 보인다(500 아님)
        logger.exception("grid paper: %s failed", what)
        return {
            "error": f"{what}을 만들지 못함({type(e).__name__}) — 개발자에게 알려 주세요"
        }


def _state() -> dict[str, Any]:
    from app.grid_paper import view as V

    def make() -> dict[str, Any]:
        return V.state(V.Context.load(_root(), _now()), FR._bundle_running())

    return _read("상태", make)


@router.get("/grid-paper/state")
def get_state(request: Request) -> dict[str, Any]:
    FR._pc_request(request, write=False)
    return _state()


@router.get("/grid-paper/plan")
def get_plan(
    request: Request,
    base_price: Optional[str] = None,
    step_pct: Optional[str] = None,
    levels: Optional[str] = None,
    budget: Optional[str] = None,
) -> dict[str, Any]:
    FR._pc_request(request, write=False)
    from app.grid_paper import view as V

    q = {
        "base_price": base_price,
        "step_pct": step_pct,
        "levels": levels,
        "budget": budget,
    }
    return _read("단계표", lambda: V.plan_view(V.Context.load(_root(), _now()), q))


@router.get("/grid-paper/replay")
def get_replay(
    request: Request,
    case: Optional[str] = None,
    plan: Optional[str] = None,
    base_date: Optional[str] = None,
    base_price: Optional[str] = None,
    step_pct: Optional[str] = None,
    levels: Optional[str] = None,
    budget: Optional[str] = None,
    end: Optional[str] = None,
) -> dict[str, Any]:
    FR._pc_request(request, write=False)
    from app.grid_paper import view as V

    q = {
        "case": case,
        "plan": plan,
        "base_date": base_date,
        "base_price": base_price,
        "step_pct": step_pct,
        "levels": levels,
        "budget": budget,
        "end": end,
    }
    return _read("재생 결과", lambda: V.replay_view(V.Context.load(_root(), _now()), q))


def _write(kind: str, body: dict[str, Any]) -> dict[str, Any]:
    from app.grid_paper import actions as AC

    def hold() -> None:
        if FR._bundle_running():
            raise AC.Refused()

    try:  # 묶음 작업 확인은 저장 함수 안(새 저장만 처음 · 쓰기 직전) — 이미 저장한 번호의 재시도는 결과 그대로
        fn = AC.save_plan if kind == "plan" else AC.save_evidence
        res = fn(_root(), body, _now, hold)
        out = {
            "outcome": res.outcome,
            "code": res.code,
            "message": res.message,
            "request_id": res.request_id,
        }
    except AC.Refused:
        out = {
            "outcome": "refused",
            "code": "BUNDLE_RUNNING",
            "message": BUNDLE_TEXT,
            "request_id": None,
        }
    except Exception as e:  # noqa: BLE001 — 결과 칸 + 그 뒤 실제 상태(500 아님)
        logger.exception("grid paper: save %s failed", kind)
        out = {
            "outcome": "error",
            "code": "UNEXPECTED",
            "message": f"예상하지 못한 오류로 저장하지 못했습니다 — 개발자에게 알려 주세요(오류 종류 {type(e).__name__})",
            "request_id": None,
        }
    if not FR._jsonable(out["message"]):
        out["message"] = "결과 문구를 보낼 수 없습니다 — 개발자에게 알려 주세요"
    out["state"] = _state()
    return out


@router.post("/grid-paper/plans")
def post_plan(body: PlanRequest, request: Request) -> dict[str, Any]:
    FR._pc_request(request, write=True)
    return _write("plan", body.model_dump())


@router.post("/grid-paper/evidence")
def post_evidence(body: EvidenceRequest, request: Request) -> dict[str, Any]:
    FR._pc_request(request, write=True)
    return _write("evidence", body.model_dump())
