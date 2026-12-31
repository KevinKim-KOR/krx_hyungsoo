"""POC7-06 — PC 「주간 ETF 점검」에서 전향 기록 확정(설계 V1 · 설계자 PLAN 판정 2026-11-30 · PLAN §0).

- `GET  /weekly/forward-record` : 상태 — 공통 판정(서버만의 묶음 작업 단계 포함) · 이 주(최근 완료 주) · 마감 · 기록 상태 ·
  확정 후보 이름. 후보 계산 없음(가벼움).
- `POST /weekly/forward-record` : 확정 — 본문 `{signal, refresh_id}` = 화면이 본 기준 주 · 완료 갱신 id(판정 §2).
  결과는 `outcome` 칸: recorded · already(보관된 내용) · refused(공통 판정 사유) · stale(화면이 본 것과 다름)
  · deadline(마감 뒤 · 서버 시각) · error(그 밖의 확인 필요) = HTTP 200 · busy(다른 곳에서 확정 중) = HTTP 409
  (PLAN §4-2) · PC 실행 환경 위반 = 403.
- PC 실행 환경(판정 §2) = 요청 주소 · Host 가 루프백 · Origin 이 있으면 PC 화면(3000)만 · JSON 본문 · 시세 DB 가 명령어
  (`scripts/run_candidate_scoring.py record`)와 같은 실제 파일 · 연구 폴더 잠금이 있음.
- 연구 코드(`app/candidate_scoring`)는 요청 안에서 불러온다 — 서버가 켜질 때는 불러오지 않는다.
- 응답 경계(검증 r2 F7 · 반박 검토 r2): 상태를 만들지 못하거나 응답으로 보낼 수 없는 값(풀 수 없는 글자 · 무한대 등)이
  들면 판정 UNKNOWN 최소 상태로 답한다(500 아님 · 버튼 없음). 서버 첫 복구 실패도 상태 판정으로 넘긴다.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

router = APIRouter()
logger = logging.getLogger(__name__)

LOOPBACK_CLIENTS = {"127.0.0.1", "::1"}
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "[::1]"}
ALLOWED_ORIGINS = ("http://localhost:3000", "http://127.0.0.1:3000")
BUSY_TEXT = "다른 실행이 진행 중"  # POC7-03 run_lock 의 잠금 충돌 문구(app/candidate_compare/flow.py)
PC_ONLY = "PC 화면에서만 쓸 수 있습니다"


class ForwardRecordRequest(BaseModel):
    signal: str
    refresh_id: Optional[str] = None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _host_name(host: str) -> str:
    if host.startswith("["):
        return host.split("]", 1)[0] + "]"
    return host.split(":", 1)[0]


def _pc_request(request: Request, *, write: bool) -> None:
    client = request.client.host if request.client else None
    origin = request.headers.get("origin")
    if (
        client not in LOOPBACK_CLIENTS
        or _host_name(request.headers.get("host") or "") not in LOOPBACK_HOSTS
        or (origin is not None and origin not in ALLOWED_ORIGINS)
    ):
        raise HTTPException(status_code=403, detail=PC_ONLY)
    if write and "application/json" not in (request.headers.get("content-type") or ""):
        raise HTTPException(status_code=403, detail=PC_ONLY)


def paths() -> tuple[Path, Any]:
    """시세 DB · 연구 설정 — 명령어와 같은 실제 파일 · 연구 폴더 잠금이 있어야 한다(아니면 PC 실행 환경이 아님)."""
    from app.candidate_scoring.protocol import REPO, Config
    from app.market_data_store import DEFAULT_DB_PATH

    cfg = Config()
    db = Path(DEFAULT_DB_PATH)
    try:
        same = os.path.samefile(db, REPO / "state" / "market" / "market_data.sqlite")
    except OSError:
        same = False
    if not same:
        raise HTTPException(
            status_code=403,
            detail="시세 DB 가 기록 명령(record)이 쓰는 파일과 다름 — PC 실행 환경이 아님",
        )
    if not os.path.lexists(Path(cfg.root) / "locks"):
        raise HTTPException(
            status_code=403,
            detail="PC 연구 폴더(POC7-05 잠금)가 없음 — PC 실행 환경이 아님",
        )
    return db, cfg


def _normalize(db: Path) -> None:
    """이 서버의 시장 갱신 상태를 한 번 읽어 둔다(서버가 다시 켜진 뒤 남은 running 줄 정리 · 기존 동작).

    실패해도(손상 줄 등) 멈추지 않는다 — 정리는 running 을 failed 로 바꾸는 쪽(거부가 늘 뿐)이고, 판정은 같은 줄을
    스스로 읽어 UNKNOWN 등으로 답한다(반박 검토 r2)."""
    from app import market_refresh_service

    try:
        market_refresh_service.get_state_snapshot(db_path=db)
    except Exception:  # noqa: BLE001
        logger.exception("forward record: market refresh state restore failed")


def _jsonable(v: Any) -> bool:
    """응답으로 보낼 수 있는가 — JSON(무한대 · NaN 없음) · UTF-8(짝 없는 서로게이트 없음)."""
    try:
        json.dumps(v, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, OverflowError, RecursionError):
        return False
    return True


def _bundle_running() -> bool:
    return _bundle_mark()[0]


def _bundle_mark() -> tuple[bool, Optional[str]]:
    """묶음 작업(진행 중인가, 작업 id) — 요청 첫 확인 · 판 읽기 앞 · 뒤 · 응답 직전이 모두 이 함수 하나를 거친다.

    확인하지 못하면 진행 중으로 본다(보류 · 500 아님 · 검증 r4 F12)."""
    try:
        from app import pc_refresh_all

        s = pc_refresh_all.snapshot()
        return s.get("state") == "running", s.get("job_id")
    except Exception:  # noqa: BLE001
        logger.exception("forward record: bundle state check failed")
        return True, None


def _unknown_status(now: datetime, why: str) -> dict[str, Any]:
    """상태를 만들지 못했을 때(응답 경계 · 반박 검토 r2) — 판정 UNKNOWN · 버튼 없음 · 기록 상태 모름.

    status_error = 이 응답이 상태를 읽은 결과가 아님(화면은 조회 실패와 같게 · 검증 r3 F11)."""
    from app.candidate_compare import current as CU
    from app.candidate_scoring import gate as GT

    return {
        "status_error": why,
        "now": now.astimezone(GT.KST).isoformat(),
        "week": GT.unknown_week(now, CU.default_is_trading, why),
        "gate": GT._res("UNKNOWN", None, why),
        "deadline": None,
        "record": None,
        "names": {},
    }


def _status(db: Path, cfg: Any) -> dict[str, Any]:
    from app import trading_day_once as TD
    from app.candidate_scoring import forward as FW
    from app.candidate_scoring import gate as GT

    _normalize(db)
    now = _now()
    try:
        st = FW.status(db, cfg, now, TD.once(), hold=lambda: _bundle_mark())
        if not _jsonable(st):
            raise ValueError("응답으로 보낼 수 없는 값이 듦")
    except Exception as e:  # noqa: BLE001 — 상태를 만들지 못함 = 확인 필요(500 아님)
        logger.exception("forward record: status failed")
        st = _unknown_status(now, f"상태를 만들지 못함({type(e).__name__})")
    busy = _bundle_running()
    st["bundle_running"] = busy
    if busy:  # 판정 Q7 — 묶음 작업(⓪ · ① 포함) 동안 확정을 받지 않음
        st["gate"] = {**GT.bundle(), "refresh": st["gate"].get("refresh")}
    return st


def _out(
    outcome: str, db: Path, cfg: Any, *, code: Optional[str] = None, message: str = ""
) -> dict[str, Any]:
    if not _jsonable(message):
        message = "결과 문구를 보낼 수 없습니다 — 개발자에게 알려 주세요"
    return {
        "outcome": outcome,
        "code": code,
        "message": message,
        "status": _status(db, cfg),
    }


@router.get("/weekly/forward-record")
def get_forward_record(request: Request) -> dict[str, Any]:
    _pc_request(request, write=False)
    db, cfg = paths()
    return _status(db, cfg)


@router.post("/weekly/forward-record")
def post_forward_record(body: ForwardRecordRequest, request: Request) -> dict[str, Any]:
    accepted = _now()  # 검증 r2 F5 — 요청을 받은 맨 처음 시각(마감 판정 기준 · 판정 Q4)
    _pc_request(request, write=True)
    db, cfg = paths()
    from app.candidate_scoring import forward as FW
    from app.candidate_scoring import gate as GT
    from app.candidate_scoring.protocol import CheckRequired

    _normalize(db)
    if _bundle_running():
        return _out(
            "refused",
            db,
            cfg,
            code="BUNDLE_RUNNING",
            message=GT.TEXTS["BUNDLE_RUNNING"][0],
        )
    try:
        rec = FW.record(
            db,
            cfg,
            _now,  # 서버 시각(생성 · 확정 시각 · 시험은 이 함수를 바꿔 끼움)
            expect={"signal": body.signal, "refresh_id": body.refresh_id},
            before_deadline=True,
            received=accepted,
            hold=lambda: _bundle_mark(),  # 검증 r3 F9 — 판을 읽기 직전 · 직후 다시 확인
        )
    except FW.Already as e:
        return _out("already", db, cfg, code="ALREADY", message=str(e))
    except GT.GateRefused as e:
        return _out("refused", db, cfg, code=e.gate["code"], message=str(e))
    except FW.StaleView as e:
        return _out("stale", db, cfg, code="STALE_VIEW", message=str(e))
    except FW.DeadlinePassed as e:
        return _out("deadline", db, cfg, code="DEADLINE_PASSED", message=str(e))
    except CheckRequired as e:
        if (
            str(e) == BUSY_TEXT
        ):  # PLAN §4-2 · §5 S12 — 다른 곳에서 확정 중 = 409(본문은 같은 결과 칸)
            body = _out(
                "busy",
                db,
                cfg,
                code="BUSY",
                message="다른 곳(명령어 등)에서 같은 기록을 확정하는 중",
            )
            return JSONResponse(status_code=409, content=body)
        return _out("error", db, cfg, code="CHECK_REQUIRED", message=str(e))
    # 검증 r2 F7 깊이 — 예상 밖 오류도 결과 칸 + 그 뒤 실제 상태(500 아님)
    except Exception as e:  # noqa: BLE001
        logger.exception("forward record failed")
        return _out(
            "error",
            db,
            cfg,
            code="UNEXPECTED",
            message=f"예상하지 못한 오류로 확정하지 못했습니다 — 개발자에게 알려 주세요(오류 종류 {type(e).__name__})",
        )
    if rec["seal"]["kind"] == "prospective":
        msg = "전향 기록을 확정했습니다"
    else:  # 리뷰 F7 — 처리 도중 마감(편입 시가)이 지나 POC7-05 규칙대로 회고
        msg = "기록했지만 처리 도중 마감이 지나 '회고'로 확정됐습니다(전향 아님)"
    return _out("recorded", db, cfg, code="RECORDED", message=msg)
