"""POC8-08 — PC 「사팔 모의 점검」의 나의 사팔 전략 설정 및 비교(PLAN §8).

- `GET  /grid-compare/state`        : 가격판 · 가능한 연속 구간과 막힌 구간 · 앞으로 모의 기준 · 보관한 비교 · 계획 목록. 쓰기 0.
- `GET  /grid-compare/steps`        : 한 설정의 배정표와 예상 단계표. 쓰기 0.
- `GET  /grid-compare/compare`      : 공통 조건 + A · B → 6행 · 보조 3개 · 차이 · 부호 바뀜 · 상세. 쓰기 0.
  `?id=` 이면 보관한 비교를 그때 저장한 행 · 설정으로 다시 계산해 연다.
- `POST /grid-compare/comparisons`  : 비교와 선택 보관(모의는 시작하지 않음).
- `POST /grid-compare/plans`        : 앞으로 모의 시작(계획 1건).
- `GET  /grid-compare/plan`         : 계획 평가 + 그 계획의 보관한 관찰. 쓰기 0.
- `POST /grid-compare/observations` : 결과 보관(관찰 1건).

PC 실행 환경 · 묶음 작업 확인은 기존 `/grid-paper/*` 와 같은 함수(`app.api_forward_record`)를 쓴다. 기존 경로와 따로 둔다.
입력 오류는 `input_error`(+ 칸별 `fields`) · 예상 밖 오류는 `error`(500 아님). 쓰기 결과는 `outcome` 칸 HTTP 200.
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


class ComparisonRequest(BaseModel):
    request_id: Any = None
    budget: Any = None
    a: Any = None
    b: Any = None
    first: Any = None
    last: Any = None
    choice: Any = None
    reason: Any = None
    fingerprint: Any = None
    board_id: Any = None


class PlanRequest(BaseModel):
    request_id: Any = None
    budget: Any = None
    setting: Any = None
    source: Any = None
    change_reason: Any = None
    copied_from: Any = None
    seen_board: Any = None
    seen_base_day: Any = None


class ObservationRequest(BaseModel):
    request_id: Any = None
    plan: Any = None
    end_day: Any = None
    fingerprint: Any = None
    board_id: Any = None
    seen_at: Any = None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _root() -> Path:
    return Path(__file__).resolve().parents[1]


def _read(what: str, fn) -> dict[str, Any]:
    from app.grid_compare.view import ViewError

    try:
        body = fn()
    except ViewError as e:
        return {"input_error": str(e), "fields": e.fields}
    except Exception as e:  # noqa: BLE001 — 화면에 사유를 보인다(500 아님)
        logger.exception("grid compare: %s failed", what)
        return {
            "error": f"{what}을 만들지 못함({type(e).__name__}) — 개발자에게 알려 주세요"
        }
    if FR._jsonable(body):
        return body
    return {"error": f"{what} 응답으로 보낼 수 없는 값이 듦 — 개발자에게 알려 주세요"}


def _ctx():
    from app.grid_compare import view as V

    return V.Context.load(_root(), _now())


def _state() -> dict[str, Any]:
    from app.grid_compare import view as V

    return _read("상태", lambda: V.state(_ctx(), FR._bundle_running()))


@router.get("/grid-compare/state")
def get_state(request: Request) -> dict[str, Any]:
    FR._pc_request(request, write=False)
    return _state()


@router.get("/grid-compare/steps")
def get_steps(
    request: Request,
    budget: Optional[str] = None,
    gap_pct: Optional[str] = None,
    levels: Optional[str] = None,
    first_weight: Optional[str] = None,
    entry: Optional[str] = None,
    first: Optional[str] = None,
) -> dict[str, Any]:
    FR._pc_request(request, write=False)
    from app.grid_compare import view as V

    q = {
        "budget": budget,
        "gap_pct": gap_pct,
        "levels": levels,
        "first_weight": first_weight,
        "entry": entry,
        "first": first,
    }
    return _read("단계표", lambda: V.steps_view(_ctx(), q))


@router.get("/grid-compare/compare")
def get_compare(request: Request) -> dict[str, Any]:
    FR._pc_request(request, write=False)
    from app.grid_compare import view as V

    keys = ["budget", "first", "last"] + [
        f"{s}_{k}"
        for s in ("a", "b")
        for k in ("gap_pct", "levels", "first_weight", "entry")
    ]
    rid = request.query_params.get("id")
    if rid is not None:
        return _read("보관한 비교", lambda: V.saved_view(_ctx(), rid))
    q = {k: request.query_params.get(k) for k in keys}
    return _read("비교 결과", lambda: V.compare_view(_ctx(), q))


@router.get("/grid-compare/plan")
def get_plan(request: Request, id: Optional[str] = None) -> dict[str, Any]:
    FR._pc_request(request, write=False)
    from app.grid_compare import planning as P

    return _read("모의 평가", lambda: P.plan_view(_ctx(), id))


def _write(kind: str, body: dict[str, Any]) -> dict[str, Any]:
    from app.grid_compare import actions as AC

    def hold() -> None:
        if FR._bundle_running():
            raise AC.Refused()

    fn = {
        "comparison": AC.save_comparison,
        "plan": AC.save_plan,
        "observation": AC.save_observation,
    }[kind]
    try:
        res = fn(_root(), body, _now, hold)
        out = {
            "outcome": res.outcome,
            "code": res.code,
            "message": res.message,
            "request_id": res.request_id,
            **(res.extra or {}),
        }
    except AC.Refused:
        out = {
            "outcome": "refused",
            "code": "BUNDLE_RUNNING",
            "message": BUNDLE_TEXT,
            "request_id": None,
        }
    except Exception as e:  # noqa: BLE001 — 결과 칸 + 그 뒤 실제 상태(500 아님)
        logger.exception("grid compare: save %s failed", kind)
        out = {
            "outcome": "error",
            "code": "UNEXPECTED",
            "message": f"예상하지 못한 오류로 저장하지 못했습니다 — 개발자에게 알려 주세요(오류 종류 {type(e).__name__})",
            "request_id": None,
        }
    if not FR._jsonable(out):
        out = {
            "outcome": out.get("outcome"),
            "code": out.get("code"),
            "message": "결과 문구를 보낼 수 없습니다 — 개발자에게 알려 주세요",
            "request_id": None,
        }
    out["state"] = _state()
    return out


@router.post("/grid-compare/comparisons")
def post_comparison(body: ComparisonRequest, request: Request) -> dict[str, Any]:
    FR._pc_request(request, write=True)
    return _write("comparison", body.model_dump())


@router.post("/grid-compare/plans")
def post_plan(body: PlanRequest, request: Request) -> dict[str, Any]:
    FR._pc_request(request, write=True)
    return _write("plan", body.model_dump())


@router.post("/grid-compare/observations")
def post_observation(body: ObservationRequest, request: Request) -> dict[str, Any]:
    FR._pc_request(request, write=True)
    return _write("observation", body.model_dump())
