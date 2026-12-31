"""Decision Evidence API — AI Sessions / Context Bridge (POC2).

엔드포인트:
- POST /decision/sessions       : AI 질문 / GPT·Gemini·Claude 3개 답변 / 메모 /
  1차 판정 / 스냅샷 저장.
- GET  /decision/sessions       : 최근 기록 목록 (요약 + has_* 플래그).
- GET  /decision/sessions/{id}  : 특정 기록 상세 (3 답변 분리).

2026-05-21 변경: 단일 answer_text → gpt_answer_text / gemini_answer_text /
claude_answer_text 3 분리. 본 router 는 매매 자동화 / Telegram 전송 / OCI
PUSH / AI API 직접 호출과 완전히 분리된 read/write 경로다.
"""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, model_validator

from app.api_decision_draft_preview import PreviewEvidenceAsOf
from app.api_market_topn_models import SamePeriodKodex200
from app.decision_evidence_store import (
    ALLOWED_USER_VERDICTS,
    DEFAULT_DB_PATH,
    UNRECORDED_SOURCE_SCREENS,
    UNRECORDED_USER_VERDICT,
    DecisionValidationError,
    default_user_verdict,
    get_record,
    insert_record,
    list_recent_records,
)
from app.weekly_grid_review_record import readable

UserVerdictLiteral = Literal[
    "useful", "needs_constituents", "needs_market_compare", "hold", "unrecorded"
]

router = APIRouter()


class DecisionFiltersModel(BaseModel):
    # 4 필드 모두 required (default 없음) — snapshot 핵심 데이터 fail-loud.
    exclude_inverse: bool = Field(...)
    exclude_leveraged: bool = Field(...)
    exclude_synthetic: bool = Field(...)
    exclude_futures: bool = Field(...)


class SelectedPreviewSnapshot(BaseModel):
    # POC5-24 — 「보유와 비교」 판단 근거 미리보기 응답 그대로(원문 · 대상 종류 · 생성 시각 · 근거 날짜).
    # 저장 = candidate_snapshot_json 안 선택 필드 · 선택 근거 모드 규칙은 app.decision_selected_preview.
    target_kind: Literal["holding", "candidate"]
    generated_at: str = Field(..., min_length=1)
    evidence_as_of: Optional[PreviewEvidenceAsOf] = None
    preview_text: str = Field(..., min_length=1)


class DecisionCandidateSnapshot(BaseModel):
    rank: Optional[int] = None
    ticker: Optional[str] = None
    name: Optional[str] = None
    daily_return_pct: Optional[float] = None
    one_month_return_pct: Optional[float] = None
    three_month_return_pct: Optional[float] = None
    tags: list[str] = []
    # POC5-22 — 화면 · 질문 본문과 같은 동일 기간 KODEX200 비교 객체(선택 · 저장 JSON 안 · 과거 기록은 없음).
    same_period_kodex200: Optional[SamePeriodKodex200] = None
    # POC5-24 — 선택 근거 모드 기록의 처음 넘긴 미리보기(선택 · 과거 기록은 없음).
    selected_preview: Optional[SelectedPreviewSnapshot] = None


class CreateDecisionSessionRequest(BaseModel):
    asof: str = Field(..., min_length=1)
    source_screen: str = Field(..., min_length=1)
    filters: DecisionFiltersModel
    candidate_snapshot: list[DecisionCandidateSnapshot]
    question_text: str = Field(..., min_length=1)
    # 3 답변 모두 default "" — 최소 1개 이상 채워야 한다는 정책은 store 가
    # DecisionValidationError 로 검증한다 (단일 필드의 empty 와 그룹 필수의 구분).
    gpt_answer_text: str = ""
    gemini_answer_text: str = ""
    claude_answer_text: str = ""
    user_memo: str = ""
    # POC6-32 V2 Q4 — 빠지면 출처별 값(주간 기록 출처 = 'unrecorded' 미기록 · 그 밖 = 'hold' 지금 그대로) ·
    # 명시한 null 은 거부 · 'unrecorded' 는 주간 기록 출처에서만(아래 검사 · 저장소도 같은 검사).
    user_verdict: Optional[UserVerdictLiteral] = None
    next_checks: list[str] = []
    linked_market_refresh_id: Optional[str] = None
    # 2026-05-22 Market Regime & Benchmark Context — 저장 시점 시장 문맥 스냅샷.
    # 자유 schema dict (frontend 가 보낸 그대로 저장). None / 빈 dict 모두 허용.
    market_context_snapshot: Optional[dict] = None
    # 2026-05-27 ETF Constituents & Overlap 1차 — 저장 시점 구성종목 / 중복률.
    constituent_snapshot: Optional[dict] = None
    overlap_snapshot: Optional[dict] = None
    # 2026-06-01 Market Discovery Evidence Closeout 1차 — 단기 흐름 + 데이터 품질.
    short_term_momentum_snapshot: Optional[dict] = None
    data_quality_snapshot: Optional[dict] = None
    # 2026-06-11 ML Baseline Evidence Draft Integration — 저장된 ML baseline 룩백
    # report 의 snapshot. baseline 재계산 / feature 재생성 / 외부 호출 / ML 학습
    # 0건. status / candidate_summary / risk_summary / leakage_summary /
    # limitations / external_context_checklist 포함.
    ml_baseline_evidence_snapshot: Optional[dict] = None

    @model_validator(mode="after")
    def _verdict_by_source(self) -> "CreateDecisionSessionRequest":
        if "user_verdict" not in self.model_fields_set:
            self.user_verdict = default_user_verdict(self.source_screen)  # type: ignore[assignment]
        elif self.user_verdict is None:
            raise ValueError("user_verdict must not be null")
        elif (
            self.user_verdict == UNRECORDED_USER_VERDICT
            and self.source_screen not in UNRECORDED_SOURCE_SCREENS
        ):
            raise ValueError(
                f"user_verdict 'unrecorded' is only for source_screen {UNRECORDED_SOURCE_SCREENS}"
            )
        return self


class CreateDecisionSessionResponse(BaseModel):
    status: str  # "ok"
    id: str
    created_at: str


class DecisionSessionSummary(BaseModel):
    id: str
    created_at: str
    asof: str
    source_screen: str
    user_verdict: str
    summary: str
    candidate_count: int
    has_gpt_answer: bool
    has_gemini_answer: bool
    has_claude_answer: bool
    # POC5-24 — 선택 근거 모드 기록만 '이름(티커)' · 그 밖 None.
    target_label: Optional[str] = None


class ListDecisionSessionsResponse(BaseModel):
    status: str  # "ok"
    records: list[DecisionSessionSummary]


class DecisionSessionDetail(BaseModel):
    id: str
    created_at: str
    updated_at: str
    asof: str
    source_screen: str
    filters: DecisionFiltersModel
    candidate_snapshot: list[DecisionCandidateSnapshot]
    question_text: str
    gpt_answer_text: str
    gemini_answer_text: str
    claude_answer_text: str
    user_memo: str
    user_verdict: str
    next_checks: list[str]
    linked_market_refresh_id: Optional[str] = None
    # 2026-05-22 — 저장 시점 시장 문맥 (free dict, frontend 가 보낸 그대로).
    market_context_snapshot: dict = {}
    # 2026-05-27 — 저장 시점 구성종목 / 중복률 스냅샷 (free dict).
    constituent_snapshot: dict = {}
    overlap_snapshot: dict = {}
    # 2026-06-01 — 저장 시점 단기 흐름 / 데이터 품질 스냅샷.
    short_term_momentum_snapshot: dict = {}
    data_quality_snapshot: dict = {}
    # 2026-06-11 — 저장 시점 ML baseline 룩백 evidence 스냅샷.
    ml_baseline_evidence_snapshot: dict = {}


class GetDecisionSessionResponse(BaseModel):
    status: str
    record: Optional[DecisionSessionDetail] = None
    message: Optional[str] = None


@router.post("/decision/sessions", response_model=CreateDecisionSessionResponse)
def post_decision_session(
    req: CreateDecisionSessionRequest,
) -> CreateDecisionSessionResponse:
    try:
        saved = insert_record(
            asof=req.asof,
            source_screen=req.source_screen,
            filters=req.filters.model_dump(),
            candidate_snapshot=[c.model_dump() for c in req.candidate_snapshot],
            question_text=req.question_text,
            gpt_answer_text=req.gpt_answer_text,
            gemini_answer_text=req.gemini_answer_text,
            claude_answer_text=req.claude_answer_text,
            user_memo=req.user_memo,
            # 요청 검사를 거치지 않은 모델(model_construct 등)도 출처별 값으로 · 출처 검사는 저장소가 다시 함
            user_verdict=req.user_verdict or default_user_verdict(req.source_screen),
            next_checks=list(req.next_checks),
            linked_market_refresh_id=req.linked_market_refresh_id,
            market_context_snapshot=req.market_context_snapshot,
            constituent_snapshot=req.constituent_snapshot,
            overlap_snapshot=req.overlap_snapshot,
            short_term_momentum_snapshot=req.short_term_momentum_snapshot,
            data_quality_snapshot=req.data_quality_snapshot,
            ml_baseline_evidence_snapshot=req.ml_baseline_evidence_snapshot,
            db_path=DEFAULT_DB_PATH,
        )
    except DecisionValidationError as e:
        raise HTTPException(status_code=422, detail=str(e))
    return CreateDecisionSessionResponse(
        status="ok", id=saved["id"], created_at=saved["created_at"]
    )


@router.get("/decision/sessions", response_model=ListDecisionSessionsResponse)
def get_decision_sessions(
    limit: int = Query(default=10, ge=1, le=200),
    source_screen: Optional[str] = Query(default=None, min_length=1),
) -> ListDecisionSessionsResponse:
    rows = list_recent_records(
        limit=limit, db_path=DEFAULT_DB_PATH, source_screen=source_screen
    )
    return ListDecisionSessionsResponse(
        status="ok",
        records=[DecisionSessionSummary(**r) for r in rows],
    )


@router.get("/decision/sessions/{record_id}", response_model=GetDecisionSessionResponse)
def get_decision_session_detail(record_id: str) -> GetDecisionSessionResponse:
    record = get_record(record_id, db_path=DEFAULT_DB_PATH)
    if record is None:
        return GetDecisionSessionResponse(
            status="not_found",
            record=None,
            message="Decision session not found.",
        )
    return GetDecisionSessionResponse(
        status="ok",
        record=DecisionSessionDetail(
            id=record["id"],
            created_at=record["created_at"],
            updated_at=record["updated_at"],
            asof=record["asof"],
            source_screen=record["source_screen"],
            filters=DecisionFiltersModel(**record["filters"]),
            candidate_snapshot=[
                DecisionCandidateSnapshot(**c) for c in record["candidate_snapshot"]
            ],
            question_text=record["question_text"],
            gpt_answer_text=record["gpt_answer_text"],
            gemini_answer_text=record["gemini_answer_text"],
            claude_answer_text=record["claude_answer_text"],
            user_memo=record["user_memo"],
            user_verdict=record["user_verdict"],
            next_checks=list(record["next_checks"]),
            linked_market_refresh_id=record["linked_market_refresh_id"],
            market_context_snapshot=record.get("market_context_snapshot") or {},
            constituent_snapshot=record.get("constituent_snapshot") or {},
            overlap_snapshot=record.get("overlap_snapshot") or {},
            short_term_momentum_snapshot=(
                record.get("short_term_momentum_snapshot") or {}
            ),
            data_quality_snapshot=readable(record.get("data_quality_snapshot") or {}),
            ml_baseline_evidence_snapshot=(
                record.get("ml_baseline_evidence_snapshot") or {}
            ),
        ),
    )


__all__ = [
    "router",
    "ALLOWED_USER_VERDICTS",
]
