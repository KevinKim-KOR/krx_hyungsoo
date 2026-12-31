"""POC 1단계 FastAPI (Step 3 OCI 실연결 구조).

엔드포인트:
- POST /runs/generate        : 새 run_id 로 초안 생성
- GET  /runs                 : 모든 run 조회
- GET  /runs/{run_id}        : 단일 run 조회 + DELIVERING 인 경우
                               OCI outbox 1회 reconciliation 시도
- POST /runs/{run_id}/reject : PENDING_APPROVAL -> REJECTED
- POST /runs/{run_id}/approve: PENDING_APPROVAL -> DELIVERING 즉시 진입 후
                               BackgroundTasks 가 SCP 로 OCI inbox 에 큐잉

상태 결정 책임 분리:
- _execute_delivery (BackgroundTasks):
  · SCP 성공 → status 그대로 DELIVERING 유지 (큐잉만 완료)
  · SCP 실패 / DeliveryConfigError → FAILED 즉시 종결
- _try_reconcile_with_oci_outbox (GET /runs/{run_id} 시점):
  · OCI consumer (poc1_consume_inbox.sh) 가 outbox 에 쓴 결과 파일을
    SSH cat 으로 1회 조회. status 가 COMPLETED / FAILED 이면 store 갱신
  · DeliveryConfigError → FAILED 마킹 (DELIVERING 영구 고정 차단)

즉 동기 응답으로 COMPLETED 까지 가지 않는다. 최종 상태는 OCI 측 처리 +
프론트의 느린 polling(12s) 또는 수동 새로고침을 통해 도달한다.
APPROVED 상태는 존재하지 않는다.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Optional

from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

# 윈도우에 없는 것(fcntl 등)을 채운다 — 잠금을 쓰는 app 모듈보다 먼저(맥북 · OCI 에서는 아무 일도 하지 않음).
from app import windows_compat  # noqa: F401  # side-effect import

# `app.config` import 자체가 .env 자동 로드를 트리거한다.
# 환경변수에 의존하는 어떤 모듈보다 먼저 import 되어야 한다.
from app import config  # noqa: F401  # side-effect import (load_dotenv)
from app import (
    delivery,
    draft,
    holdings as holdings_module,
    holdings_capital,
    holdings_enrich,
    holdings_quote_refresh,
    market_cache,
    market_data_store,
    oci_startup_status,
    store,
)
from app.api_decision_draft_preview import router as decision_draft_preview_router
from app.api_decision_ledger import router as decision_ledger_router
from app.api_etf_compare import router as etf_compare_router  # POC6-28
from app.api_decision_sessions import router as decision_sessions_router
from app.api_weekly_review import router as weekly_review_router  # POC6-32
from app.api_etf_constituents import router as etf_constituents_router
from app.api_holdings import CapitalViewResponse, router as holdings_router
from app.api_holdings_history import router as holdings_history_router
from app.api_holdings_market_evidence import router as holdings_market_evidence_router
from app.api_holdings_oci_apply import router as holdings_oci_apply_router
from app.api_market_topn import router as market_topn_router
from app.api_ml_baseline import router as ml_baseline_router
from app.intraday_config import startup as intraday_startup
from app.api_ml_jobs import router as ml_jobs_router
from app.api_ml_forward_comparison import router as ml_forward_comparison_router
from app.api_ml_relative_upside import router as ml_relative_upside_router
from app.api_ml_readiness import router as ml_readiness_router
from app.api_ml_sanity import router as ml_sanity_router
from app.api_nav_discount import router as nav_discount_router
from app.api_oci_startup_status import router as oci_startup_status_router
from app.api_supply_fx_oil import router as market_flow_router
from app.api_price_series import router as price_series_router
from app.api_intraday_config import router as intraday_config_router
from app.api_three_push_param import router as three_push_param_router
from app.api_universe import router as universe_router
from app.pc_refresh_all import router as refresh_all_router  # POC6-29
from app.api_forward_record import router as forward_record_router  # POC7-06
from app.api_selection_compare import router as selection_compare_router  # POC7-08
from app.api_weekly_grid_review import router as weekly_grid_review_router  # POC8-10
from app.api_grid_paper import router as grid_paper_router  # POC7-17
from app.api_grid_compare import router as grid_compare_router  # POC8-08
from app.pc_quick_quotes import router as quick_quotes_router  # POC6-29 보완
from app.pc_morning_basis import router as morning_basis_router  # POC6-29 보완 2차
from app.pc_short_flows import router as short_flows_router  # POC6-29 보완 2차
from app.api_market_evidence import router as market_evidence_router  # POC6-32 V2
from app.holdings import HoldingsValidationError
from app.models import Run
from app.state import InvalidTransition, validate_transition

logger = logging.getLogger(__name__)


@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """PC 백엔드 기동 시 OCI 상태를 1회만 읽는다(설계자 Q2, POC3-07).

    실패해도 예외를 올리지 않아 기동을 막지 않는다(oci_startup_status 내부에서
    UNKNOWN 스냅샷을 남긴다). 이후 요청·새로고침으로 재조회하지 않는다.
    """
    try:
        snap = oci_startup_status.refresh_snapshot()
        logger.info(
            "OCI 기동 상태 읽기 완료: reachable=%s overall=%s",
            snap.reachable,
            snap.overall,
        )
    except Exception as e:  # noqa: BLE001 - 기동을 절대 막지 않는다
        logger.warning("OCI 기동 상태 읽기 중 예외(무시): %s", e)

    # POC3-02C-OPS-01 §10-3(2) — 장중 설정 미수행 작업 catch-up. 기동을 막지
    # 않는 책임은 helper 안에 있다.
    intraday_startup.catch_up()
    yield


app = FastAPI(title="POC 1단계 승인 루프", lifespan=_lifespan)

# Next.js dev(3000) 프론트에서 직접 호출 허용.
# Next.js API Routes/Proxy 를 거치지 않고 프론트 ↔ FastAPI 분리 연결이
# 이번 단계의 확정 설계. 운영 배포 시 origin 화이트리스트 재정의 대상.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=False,
    # POC2 Step 1: PUT /holdings 추가됨. preflight OPTIONS 통과 위해 PUT 허용.
    allow_methods=["GET", "POST", "PUT"],
    allow_headers=["*"],
)

# POC2 Step 6 — universe momentum 엔드포인트는 별도 라우터로 분리 (app.api_universe).
# KS-10 근접 해소 + 1개 책임 1개 파일.
app.include_router(universe_router)
app.include_router(market_topn_router)
app.include_router(etf_compare_router)  # POC6-28 「ETF 비교하기」 요약(PC · 읽기 전용)
app.include_router(decision_sessions_router)
app.include_router(weekly_review_router)  # POC6-32 「주간 ETF 점검」(읽기 전용)
app.include_router(decision_ledger_router)  # POC5-03 받은 알림 기록
app.include_router(etf_constituents_router)
# POC2 Holdings × Market Discovery Evidence 1차 (2026-06-03) —
# read-only GET /holdings/market-evidence/latest. 외부 fetch X, 신규 저장 X.
app.include_router(holdings_market_evidence_router)
app.include_router(holdings_router)  # POC5-05 Q-D GET/PUT /holdings(api.py 에서 이전)
app.include_router(holdings_history_router)  # POC5-05 GET/PUT /holdings/trade-history
# POC2 NAV / Discount Display FIX (2026-06-08) —
# read-only GET /market/nav-discount/latest. 저장된 etf_nav_daily 만 read.
app.include_router(nav_discount_router)
# POC3-02 REMEDIATION-1 (2026-07-28) — read-only GET /market/price-series.
# 기존 etf_daily_price 저장값을 fetch_price_history 로 반환 (신규 수집·산식 없음).
app.include_router(price_series_router)
# POC3-02C-OPS-01 — 장중 알림 설정 번들 (2026-09-16). 후보 조회·승인/기각·
# OCI 적용. 최초 번들은 enabled=false 라 러너 동작을 바꾸지 않는다.
app.include_router(intraday_config_router)
# POC2 ML 최소 데이터 레인 (2026-06-08) —
# read-only GET /ml/readiness/latest. etf_ml_feature_daily / market_risk_feature_daily
# row 수 + latest asof 만 read. 외부 source 호출 X.
app.include_router(ml_readiness_router)
# POC2 ML Feature Sanity Check (2026-06-08) — read-only
# GET /ml/feature-sanity/latest. state/ml/ml_feature_sanity_latest.json 만 read.
app.include_router(ml_sanity_router)
# POC2 ML Baseline v0 룩백 검증 (2026-06-11) — read-only
# GET /ml/baseline-v0/latest. state/ml/ml_baseline_v0_report_latest.json 만 read.
app.include_router(ml_baseline_router)
# POC2 UI 안전실행 (2026-06-11) — POST /ml/jobs/evidence-refresh + GET /ml/jobs/latest.
# 3단계 (feature → sanity → baseline) background job runner + read-only status.
app.include_router(ml_jobs_router)
# POC2 ML 축1 — 상대상승 참고점수 실행 UI 연결 (2026-06-21):
# POST /market/relative-upside/run — 사용자가 CLI 없이 화면에서 점수 계산.
# 기존 GET /market/topn/latest 후보 응답 구조 유지. 새 모델 / 새 feature 0건.
app.include_router(ml_relative_upside_router)
# POC6-14 전향 ML 비교 결과의 PC 조회(2026-10-30): GET /ml/forward-comparison — 06 연구 기록 읽기만
app.include_router(ml_forward_comparison_router)
# POC2 PUSH 사용자 표현 정리 + PARAM 적용 UI 연결 (2026-06-20, Phase B):
# GET /three-push/param/state + POST /three-push/param/apply — CLI 없이 UI 한
# 번으로 현재 운영 기준을 OCI 에 적용. 신규 DB / scheduler 0건.
app.include_router(three_push_param_router)
# POC2 Decision Draft Preview v1 (2026-07-03) —
# POST /decision-draft/preview: 선택 ETF 임시 판단 근거 미리보기.
# 기존 PENDING draft 저장 경로와 분리. 승인/OCI/Telegram 연결 X. 부작용 0건.
app.include_router(decision_draft_preview_router)
# POC3-07 (2026-08-05) — OCI 기동 시 상태 스냅샷 조회 (읽기 전용).
# GET /oci/startup-status: 기동 시 1회 읽은 프로세스 로컬 캐시 반환(재조회 없음).
# POC3-02D-OPS-04: '운영 기준 활성' 행만 요청 때 PC 운영 기준 JSON 과 비교해 붙인다(OCI 재조회 없음).
# OCI runner·crontab 미수정. 요청·새로고침·타이머마다 SSH 재실행 안 함(설계자 Q2).
app.include_router(oci_startup_status_router)
# POC3-07 (2026-08-05) — Holdings OCI 명시적 적용 (전송 → 검증 → 원자 적용).
# POST /holdings/apply: 사용자 명시 클릭에서만. 저장(PUT /holdings)과 별도 동작.
# 실패 시 기존 OCI active 보존. secret/target/raw 미노출.
app.include_router(holdings_oci_apply_router)
# POC6-01 — 시장 흐름(수급 · 환율 · 유가) 읽기 전용 조회.
app.include_router(market_flow_router)
# POC6-29 — [최신 자료 갱신] 묶음 작업(빠른 시세 → 보유 현재가 → 기존 시장 갱신 시작) · 상태 읽기.
app.include_router(refresh_all_router)
app.include_router(forward_record_router)  # POC7-06 전향 기록 확정(PC 전용)
app.include_router(selection_compare_router)  # POC7-08 선별식 비교(읽기)
app.include_router(weekly_grid_review_router)  # POC8-10 사팔 검토 후보 고르기
app.include_router(grid_paper_router)  # POC7-17 사팔 모의 점검(PC 전용 · 일봉 모의)
app.include_router(grid_compare_router)  # POC8-08 나의 사팔 전략 설정 및 비교(PC 전용)
# POC6-29 보완 — 빠른 시세(네이버 코스피 · 코스닥 · KODEX 200) 저장값 읽기 · 외부 조회 없음(받는 때 = 위 묶음 작업 ⓪).
app.include_router(quick_quotes_router)
app.include_router(morning_basis_router)
app.include_router(short_flows_router)
app.include_router(market_evidence_router)  # POC6-32 V2 공통 시장 근거 · 공식 기준정보
# POC2 3-PUSH Message Contract 정렬 (2026-06-12, FIX r2 — 설계자 수용):
# 신규 PUSH endpoint 신설 금지선 (§3 / §11) 준수.
# PUSH-1 / PUSH-3 은 기존 POST /runs/generate 의 input_data.push_kind 분기로 통합.
# PUSH-2 (holdings_briefing) 는 기존 POST /runs/generate-from-holdings 재정의.


class GenerateDraftRequest(BaseModel):
    # input_data 는 필수 dict. 빈 dict 또는 sample_draft 필수 키 누락은
    # draft 레이어에서 SampleDraftInputError → FAILED run 으로 귀결된다.
    # 즉 "실패 → FAILED 단일 규칙" 이며 이 단계에서 400 으로 거절하지 않는다.
    input_data: dict[str, Any] = Field(
        ...,
        description=(
            "draft 생성 입력. 필수 dict. 빈 dict / 필수 키 누락 시 FAILED run 으로 저장"
        ),
    )


class RunResponse(BaseModel):
    run_id: str
    asof: str
    status: str
    draft_payload: Optional[dict[str, Any]] = None
    # POC2 Step 2D: 신규 run 은 generate 시점에 백엔드가 빌드한 message_text 를
    # 응답에 그대로 포함한다. 과거 run 은 None.
    # 프론트엔드는 이 값을 opaque string 으로 받아 그대로 렌더링한다 (조립 금지).
    message_text: Optional[str] = None
    # POC2 3-PUSH Message Contract 정렬 (2026-06-11) — 3종 PUSH 구분 식별자.
    # 과거 run 은 None. delivery / OCI consumer 는 본 필드를 읽지 않는다.
    push_kind: Optional[str] = None

    @classmethod
    def from_run(cls, run: Run) -> "RunResponse":
        return cls(
            run_id=run.run_id,
            asof=run.asof,
            status=run.status,
            draft_payload=run.draft_payload,
            message_text=run.message_text,
            push_kind=run.push_kind,
        )


@app.post("/runs/generate", response_model=RunResponse)
def post_generate(req: GenerateDraftRequest) -> RunResponse:
    # 원 지시(POC1): GenerateDraft 실패 → FAILED 단일 규칙.
    # 빈 dict / 필수 키 누락 등 모든 draft 생성 실패는 draft.generate_draft
    # 내부에서 FAILED run 으로 저장되며 200 응답으로 돌려준다.
    # POC2 Step 1 부터 이 엔드포인트는 샘플 입력(개발/테스트용) 전용.
    # 운영 흐름은 POST /runs/generate-from-holdings 사용.
    run = draft.generate_draft(req.input_data)
    return RunResponse.from_run(run)


# ─── POC2 Step 1: holdings — GET/PUT /holdings 는 app/api_holdings.py(POC5-05 Q-D) ───


class EtfNameLookupResponse(BaseModel):
    """POC3-08 (A): 종목코드 → 종목명 조회 결과.

    found=True 이면 etf_master 에 존재(ETF) · name 채움.
    found=False 이면 etf_master 에 없음(개별주 또는 미등록) · name=None.
      → 프론트는 found=False 를 "저장 차단"이 아니라 "경고(개별주일 수 있음)"로 표시.
    형식(영숫자 6자)은 프론트에서 1차 검사하고, 저장 시 백엔드가 최종 차단한다.
    """

    ticker: str
    found: bool
    name: str | None = None


@app.get("/holdings/etf-name", response_model=EtfNameLookupResponse)
def get_etf_name_lookup(ticker: str) -> EtfNameLookupResponse:
    """종목코드로 etf_master 종목명을 조회(읽기 전용). 신규 DB·수집 없음.

    입력 화면에서 종목코드 입력 시 종목명 자동 표시용. etf_master 에 없으면
    found=False 로 반환(개별주는 여기 없음 — 저장은 허용, 프론트 경고).
    """
    t = ticker.strip().upper()
    name = market_data_store.get_etf_name(t) if t else None
    return EtfNameLookupResponse(ticker=t, found=name is not None, name=name)


@app.post("/runs/generate-from-holdings", response_model=RunResponse)
def post_generate_from_holdings() -> RunResponse:
    """저장된 holdings 기반 draft 생성 (POC2 Step 1 운영 진입점).

    holdings 가 비어있거나 손상되면 422 — run 생성 차단 (FAILED run 만들지 않음).
    이후는 기존 승인 루프(PENDING_APPROVAL / Approve / Reject) 가 동일하게 처리.

    POC2 Step 2: 시장데이터 캐시(market_cache)를 조회해 draft 에 주입한다.
    - 캐시는 사용자가 명시적으로 POST /holdings/market/refresh 를 눌렀을 때만 채워진다.
      (2026-05-18: namespace 정정 — 기존 /market/refresh 가 ETF universe SQLite refresh
      엔드포인트로 이동하면서 holdings naver 시세 갱신은 /holdings/market/refresh 로 분리.)
    - 캐시가 비어있거나 일부만 있으면 그 부분은 시세 없이 표시된다 (price_missing).
    - 이 엔드포인트가 자동으로 외부 fetch 를 트리거하지 않는다.
    """
    try:
        loaded = holdings_module.load()
    except HoldingsValidationError as e:
        raise HTTPException(status_code=500, detail=f"holdings 저장 파일 손상: {e}")
    if not loaded:
        raise HTTPException(
            status_code=422,
            detail="holdings 가 비어 있습니다. 먼저 보유 종목을 입력 후 저장해 주세요.",
        )
    # 캐시에서 holdings 종목에 해당하는 시세만 추출 (전체 캐시 노출 방지).
    all_quotes = market_cache.get_all()
    relevant_quotes = {
        h.ticker: all_quotes[h.ticker] for h in loaded if h.ticker in all_quotes
    }
    run = draft.generate_draft_from_holdings(loaded, market_quotes=relevant_quotes)
    return RunResponse.from_run(run)


# POC2 3-PUSH Message Contract (2026-06-12, FIX r2 — 설계자 수용):
# 신규 PUSH endpoint 신설 금지선 (§3 / §11) 준수. PUSH-1 / PUSH-3 은 위의
# POST /runs/generate 가 input_data.push_kind 로 분기 처리한다 (draft.generate_
# draft 가 draft_three_push 모듈로 위임). PUSH-2 (holdings_briefing) 는 위의
# POST /runs/generate-from-holdings 가 재정의되어 동일 계약을 따른다.


# ─── POC2 Step 2: market data ──────────────────────────────────────────


class MarketQuoteResponse(BaseModel):
    ticker: str
    name: Optional[str] = None
    current_price: Optional[float] = None
    price_asof: Optional[str] = None
    price_source: Optional[str] = None


class MarketRefreshResponse(BaseModel):
    ok_count: int
    fail_count: int
    items: list[MarketQuoteResponse]
    failures: list[dict[str, str]]


class EnrichedHoldingResponse(BaseModel):
    ticker: str
    name: Optional[str] = None
    quantity: float
    avg_buy_price: float
    invested_amount: float
    current_price: Optional[float] = None
    price_asof: Optional[str] = None
    price_source: Optional[str] = None
    eval_amount: Optional[float] = None
    pnl_amount: Optional[float] = None
    pnl_rate_pct: Optional[float] = None
    buy_weight_pct: Optional[float] = None
    market_weight_pct: Optional[float] = None
    price_missing: bool
    calc_missing: bool
    # POC2 Step 2C: 표시/그룹용 라벨 + UI key 안정성을 위한 행 위치.
    account_group: str = "일반"
    source_index: int = 0
    cash_inclusive_weight_pct: Optional[float] = None  # POC6-24 행 ÷ 합계 T


class EnrichedHoldingsResponse(BaseModel):
    items: list[EnrichedHoldingResponse]
    capital: Optional[CapitalViewResponse] = None  # POC6-24 자금 기준


@app.post("/holdings/market/refresh", response_model=MarketRefreshResponse)
def post_market_refresh() -> MarketRefreshResponse:
    """저장된 holdings 의 모든 ticker 에 대해 Naver 시세를 조회 + 캐시에 반영.

    POC2 Step 2 설계자 결정:
    - 사용자가 명시적으로 호출했을 때만 외부 fetch 발생 (page load / polling /
      draft 조회 / 새로고침에서는 호출하지 않는다)
    - 1차 소스 Naver 만 사용. pykrx / yfinance fallback 은 POC2-Step2A 로 이연.
    - 단일 종목 실패는 격리 (다른 종목 진행)
    - 결과 요약 + 실패 사유 반환

    2026-05-18 namespace 정정 — 경로 `/market/refresh` 에서 `/holdings/market/refresh`
    로 이동. 이유: Market Discovery SQLite Direct Refresh STEP 의 새 endpoint 가
    ETF universe 전체 갱신용 `/market/refresh` 를 사용. 본 endpoint 는 holdings 시세
    갱신이라 의미 namespace 가 `/holdings/*` 가 맞다 (backward compatibility alias 없음).

    POC6-29 — 본문은 `app/holdings_quote_refresh.py`(한 번에 하나 · 겹친 호출은 같은 결과). 경로 · 응답 그대로.
    """
    try:
        result = holdings_quote_refresh.refresh_holdings_quotes()
    except holdings_quote_refresh.HoldingsRefreshRejected as e:
        raise HTTPException(status_code=e.status_code, detail=e.detail)
    return MarketRefreshResponse(
        ok_count=result.ok_count,
        fail_count=result.fail_count,
        items=[
            MarketQuoteResponse(
                ticker=q.ticker,
                name=q.name,
                current_price=q.current_price,
                price_asof=q.price_asof,
                price_source=q.price_source,
            )
            for q in result.quotes
        ],
        failures=result.failures,
    )


@app.get("/holdings/enriched", response_model=EnrichedHoldingsResponse)
def get_holdings_enriched() -> EnrichedHoldingsResponse:
    """holdings × market_cache 조합 결과 조회. 외부 fetch 트리거 없음.

    캐시가 비어있어도 200 으로 holdings 단독 데이터(시세 없는 형태)를 반환한다.
    UI 가 price_missing / calc_missing 플래그를 보고 적절히 표시한다.
    """
    try:
        loaded = holdings_module.load()
    except HoldingsValidationError as e:
        raise HTTPException(status_code=500, detail=f"holdings 저장 파일 손상: {e}")
    all_quotes = market_cache.get_all()
    relevant_quotes = {
        h.ticker: all_quotes[h.ticker] for h in loaded if h.ticker in all_quotes
    }
    enriched = holdings_enrich.enrich_holdings(loaded, relevant_quotes)
    cv = holdings_capital.view(enriched, holdings_capital.load_status())
    with_cash = holdings_capital.with_cash_pct  # 자금 읽기 실패여도 보유 응답은 200
    return EnrichedHoldingsResponse(
        capital=cv,
        items=[
            EnrichedHoldingResponse(
                ticker=e.ticker,
                name=e.name,
                quantity=e.quantity,
                avg_buy_price=e.avg_buy_price,
                invested_amount=e.invested_amount,
                current_price=e.current_price,
                price_asof=e.price_asof,
                price_source=e.price_source,
                eval_amount=e.eval_amount,
                pnl_amount=e.pnl_amount,
                pnl_rate_pct=e.pnl_rate_pct,
                buy_weight_pct=e.buy_weight_pct,
                market_weight_pct=e.market_weight_pct,
                price_missing=e.price_missing,
                calc_missing=e.calc_missing,
                account_group=e.account_group,
                source_index=e.source_index,
                cash_inclusive_weight_pct=with_cash(e.eval_amount, cv),
            )
            for e in enriched
        ],
    )


@app.get("/runs", response_model=list[RunResponse])
def get_runs() -> list[RunResponse]:
    return [RunResponse.from_run(r) for r in store.list_runs()]


def _try_reconcile_with_oci_outbox(run: Run) -> Run:
    """DELIVERING 상태인 run 에 한해 OCI outbox 결과를 1회 조회하여 갱신.

    설계자 결정: 별도 worker/scheduler 를 만들지 않고, 프론트의 느린 polling
    이 GET /runs/{run_id} 를 호출할 때마다 동기적으로 SSH cat 1회 시도.
    outbox 파일이 있으면 store 갱신, 없으면 DELIVERING 유지.

    outbox 파일 규약(소비자 poc1_consume_inbox.sh 가 작성):
    {
      "run_id": "...",
      "status": "COMPLETED" | "FAILED",
      "processed_at": "ISO-8601",
      "telegram_message_id": "...optional..."
    }
    """
    if run.status != "DELIVERING":
        return run
    try:
        outbox = delivery.fetch_outbox_result(run.run_id)
    except delivery.DeliveryConfigError as e:
        # 환경변수 누락은 silent swallow 금지 (Codex B-1).
        # DELIVERING 영구 고정을 막기 위해 즉시 FAILED 로 종결한다.
        # 사용자가 .env 를 설정하지 않은 상태라면 동일한 누락으로 _execute_delivery
        # 단계에서도 FAILED 가 됐어야 정상이며, 여기 도달했다는 것은 SCP 시점에는
        # 환경변수가 있었으나 이후 사라진 비정상 상태이므로 명시적 실패 처리.
        logger.error(
            f"[reconcile] OCI 환경변수 누락으로 outbox 조회 불가 → FAILED "
            f"run_id={run.run_id}: {e}"
        )
        run.status = "FAILED"
        store.save(run)
        return run
    if not outbox:
        return run
    new_status = outbox.get("status")
    if new_status not in ("COMPLETED", "FAILED"):
        logger.warning(
            f"outbox status 가 비정상: run_id={run.run_id} status={new_status!r}. "
            "DELIVERING 유지."
        )
        return run
    try:
        validate_transition(run.status, new_status)
    except InvalidTransition as e:
        logger.warning(f"outbox 결과 무시 (전이 위반): {e}")
        return run
    run.status = new_status
    store.save(run)
    logger.info(f"[reconcile] OCI outbox 결과 반영 run_id={run.run_id} → {new_status}")
    return run


@app.get("/runs/{run_id}", response_model=RunResponse)
def get_run(run_id: str) -> RunResponse:
    try:
        run = store.load(run_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"run_id not found: {run_id}")
    run = _try_reconcile_with_oci_outbox(run)
    return RunResponse.from_run(run)


@app.post("/runs/{run_id}/reject", response_model=RunResponse)
def post_reject(run_id: str) -> RunResponse:
    try:
        run = store.load(run_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"run_id not found: {run_id}")
    try:
        validate_transition(run.status, "REJECTED")
    except InvalidTransition as e:
        raise HTTPException(status_code=409, detail=str(e))
    run.status = "REJECTED"
    store.save(run)
    return RunResponse.from_run(run)


def _execute_delivery(run_id: str) -> None:
    """BackgroundTasks 에서 실행되는 전달 워커 (POC1 Step 3 OCI 연결 구조).

    deliver() 의 책임은 'OCI inbox 에 SCP 로 artifact 를 큐잉' 까지이며,
    그것만으로는 최종 COMPLETED 가 아니다. 실제 처리(Telegram 발송) 는 OCI
    측 daily_ops.sh → poc1_consume_inbox.sh 가 수행하고 그 결과를 outbox 에
    파일로 남긴다. 로컬 GET /runs/{run_id} 가 그 outbox 를 조회해
    COMPLETED 또는 FAILED 로 reconciliation 한다.

    따라서 이 함수의 분기는:
    - SCP 성공 → status 그대로(DELIVERING). store.save 만 (asof 는 변경 없음)
    - SCP 실패(또는 환경 설정 누락) → status FAILED 로 즉시 종결
    """
    try:
        run = store.load(run_id)
    except KeyError:
        logger.error(f"background delivery: run_id 조회 실패 {run_id}")
        return
    if run.status != "DELIVERING":
        logger.warning(
            f"background delivery: 상태가 DELIVERING 이 아님 "
            f"(run_id={run_id}, status={run.status}). 전달 건너뜀."
        )
        return
    try:
        delivery.deliver(run)
        # SCP 성공 = OCI inbox 에 큐잉 완료. 최종 결과는 outbox reconciliation 에서.
        logger.info(
            f"background delivery: SCP 큐잉 완료 (run_id={run_id}). DELIVERING 유지."
        )
    except delivery.DeliveryError as e:
        logger.error(f"delivery 실패 run_id={run.run_id}: {e}")
        run.status = "FAILED"
        store.save(run)
    except delivery.DeliveryConfigError as e:
        # 환경변수 미설정 — 검증 환경에서는 stub 으로 우회되지만,
        # 실 운영에서 누락되면 즉시 FAILED 로 마킹해야 사용자가 알 수 있음.
        logger.error(f"delivery 환경 설정 누락 run_id={run.run_id}: {e}")
        run.status = "FAILED"
        store.save(run)


@app.post("/runs/{run_id}/approve", response_model=RunResponse)
def post_approve(run_id: str, background_tasks: BackgroundTasks) -> RunResponse:
    """Approve 요청.

    - PENDING_APPROVAL → DELIVERING 상태 저장 후 '즉시' DELIVERING 응답을 반환
    - 실제 외부 전달은 BackgroundTasks 로 위임 (별도 태스크)
    - 클라이언트는 polling 또는 수동 새로고침으로 COMPLETED / FAILED 최종 상태를 확인
    """
    try:
        run = store.load(run_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"run_id not found: {run_id}")
    try:
        validate_transition(run.status, "DELIVERING")
    except InvalidTransition as e:
        raise HTTPException(status_code=409, detail=str(e))

    run.status = "DELIVERING"
    store.save(run)

    # 현 시점 스냅샷을 응답으로 고정 (background 가 언제 실행되든 상관 없음)
    snapshot = RunResponse.from_run(run)

    # 외부 전달은 비동기로 진행. 결과는 store 업데이트.
    background_tasks.add_task(_execute_delivery, run_id)

    return snapshot
