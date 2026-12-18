# OPEN QUESTIONS / ASSUMPTIONS

작성자: 사용자 본인
작성일: 2026-04-21
검토 주기: 매월 / 답변 발견 시
성격: 아직 확신 못 하는 것의 격리 보관

---

## 1. 상태 정의

- OPEN: 아직 검증 필요
- CHECKING: 현재 확인 작업 진행 중
- ANSWERED: 답 나옴, 다음 단계 진행 가능
- DROPPED: 더 이상 중요하지 않음 (폐기)

최대 활성 질문 수: **3개**. 4번째가 생기면 기존 하나를 해결하거나 드롭.
3개를 반드시 채울 필요는 없다 — 활성 질문은 실제 검증 트리거가 도달한 항목만 둔다.

---

## 2. 현재 Open Questions (3개)

### Q1. 여러 factor를 붙일 수 있는 구조의 엔진이 될 것인가?
- **상태**: OPEN
- **배경**: 원래 원했던 핵심 요구사항 (1년 뒤 목표와 직결)
- **확인 방법**: 새 프로젝트에서 첫 ML feature 추가 시 난이도 측정
- **판정 기준**: 새 factor 1개를 추가하는 데 10줄 이내로 가능한가
- **데드라인**: POC 1단계 완료 시점
- **첫 측정 evidence (2026-06-20, ML 축1 STEP)**: 첫 추가 factor `drawdown_20d`
  도입. 신규 모듈 `app/ml_relative_upside_features.py` 안에서 정의 (1줄
  계산 helper `_drawdown_from_peak` + rolling window 4줄 + dataclass 필드 1줄
  = 약 6줄). `FEATURE_COLUMNS` 튜플 + 모델 input dim (`nn.Linear(7,1)`) + raw
  feature → tensor 변환 (`_row_to_feature_tensor`) 까지 합치면 factor 1개 추가에
  ~10줄 안팎. 단 본 평가는 baseline 단일 회귀 수준의 evidence 이며, 향후 모델
  교체 시 재측정 필요. **본 evidence 만 기록하고 ANSWERED 로 승격하지 않는다**
  (지시문 §16 AC-14 — "아직 답이 확정되지 않은 질문을 ANSWERED 로 바꾸지
  않는다").
- **참조**: `docs/handoff/POC2/POC2_ML_RELATIVE_UPSIDE_SCORE_V0_CONCLUSION.md`.

### Q6. 위험 감지 = 위험 구간 분류 — factor / threshold / label 을 어떻게 확정할 것인가?
- **상태**: OPEN (운영 계약) · 연구 계약은 POC4-02B 용으로 고정 (2026-09-25)
  ```text
  RESEARCH_CONTRACT    = FIXED_FOR_POC4_02B
  OPERATIONAL_CONTRACT = OPEN
  ```
  연구 label 과 판정 기준을 고정했을 뿐 운영 임계·PUSH 계약은 아직 확정하지 않았다.
  연구 계약: `docs/ai_plan/POC4/POC4-02B_DOWNSIDE_EARLY_WARNING_PLAN_V1.md` (설계자 판정 2026-09-25 반영).
  **별도 연구 계약 — POC5-06 (2026-10-09 · 한정 예외 · Q6 해결 아님)**: 02B 연구 종료(REJECT_ACCEPTED)와 운영 계약 OPEN 은 그대로다.
  > 2026-10-09 POC5-06 한정 연구 예외: 사용자가 요청한 수동 재진입 검토를 위해, 선택 ETF 하나의 기존 PC 저장 가격으로 D20(이후 20일 연구 축의 최저 종가 변화)을 고정 Ridge 모델과 학습 중앙값 기준으로 연구할 수 있다. 이는 기존 Q6 운영 위험 구간 분류나 POC4-02B/03 REJECT의 재개·통과가 아니다. ASSUMPTIONS Q6 운영 계약은 OPEN, ML_OPERATION_PROMOTION은 NOT_APPROVED, CURRENT_DEPLOYABLE_ML_MODEL은 none으로 유지한다. 자동 실행·추천 모델 채택·PUSH/PARAM 변경·주문은 허용하지 않는다. 기준 문서는 POC5-06 DESIGN V1 개정 2다.
  연구 계약: `docs/ai_design/POC5/POC5-06_MANUAL_REENTRY_REVIEW_AND_ML_EVIDENCE_DESIGN_V1.md` 개정 2 §10-1 · §4 · §5.
  **별도 연구 계약 — POC5-08 (2026-10-11 · 한정 예외 · Q6 해결 아님)**: 02B 연구 종료(REJECT_ACCEPTED)와 운영 계약 OPEN 은 그대로다.
  > 2026-10-11 POC5-08 연구 예외: 사용자 요청에 따라 PC에서 수동 실행하는 알림 사후평가를 구현한다. 기존 원장 스냅샷과 확정 +5 가격 결과로 고정 Ridge와 중앙값 기준을 시간 분리 비교한다. 자동·운영 ML, 추천 모델 채택, PUSH/PARAM 변경, 주문은 승인하지 않는다. CURRENT_DEPLOYABLE_ML_MODEL=none과 ML_OPERATION_PROMOTION=NOT_APPROVED를 유지한다. POC4의 REJECT나 Q6 운영 가설의 해결을 선언하지 않는다.
  연구 계약: `docs/ai_design/POC5/POC5-08_ALERT_RETROSPECTIVE_ML_EVALUATION_DESIGN_V1.md` §2 · §5 · §6 · §12(PLAN 판정).
  **별도 연구 계약 — POC6-06 (2026-10-22 · 한정 예외 · Q6 해결 아님)**: 02B 연구 종료(REJECT_ACCEPTED)와 운영 계약 OPEN 은 그대로다.
  > 연구 한정 예외(2026-10-22, POC6-06 PLAN 판정): 보유·seed·사용자 평가와 독립된 고정 ETF 표본 최대 24종을 대상으로, PC에서 기존 MEDIAN·RIDGE·HGB·MLP의 고정 recipe를 사용한 전향 D20 예측 기록·성숙 결과 비교 및 월 최대 1회 조건부 재학습을 허용한다. MLP는 이번 단계에서 CPU로 실행한다. 초기 장기 자료의 추가 조회와 OCI 증거 보관은 명시한 사용자 승인 범위로 수행한다. OCI는 수집·보관 역할을 유지한다. 이 예외는 운영 경보·종목 추천·자동 매매의 허용이 아니며, ML_OPERATION_PROMOTION=NOT_APPROVED, CURRENT_DEPLOYABLE_ML_MODEL=none, Q6 OPEN을 유지한다. 기존 POC6-02·04 결과와 미완료 요구 #3·#55·#57·#62는 변경하지 않는다. (출처: `docs/ai_design/POC6/POC6-06_HOLDINGS_INDEPENDENT_FORWARD_MODEL_COMPARISON_PLAN_DECISION_2026-10-22.md` §1)
  연구 계약: `docs/ai_design/POC6/POC6-06_HOLDINGS_INDEPENDENT_FORWARD_MODEL_COMPARISON_DESIGN_V1.md` · PLAN 판정 §1 ~ §7.

  **별도 연구 계약 — POC6-08 (2026-10-24 · 한정 예외 · Q6 해결 아님)**: 02B 연구 종료(REJECT_ACCEPTED)와 운영 계약 OPEN 은 그대로다.
  > 연구 한정 예외: 기반 문서의 미래 하락 추정·ML 연구 제한에 대해, 본 POC6-08의 고정 표본·고정 입력 조합·PC 회고 D20 비교만 허용한다. 운영 경보·매매·새 모델 탐색 허용으로 확대하지 않는다. (출처: `docs/ai_design/POC6/POC6-08_VOLUME_AND_RELATIVE_STRENGTH_FEATURE_VALUE_PLAN_DECISION_2026-10-24.md` §5)
  연구 계약: `docs/ai_design/POC6/POC6-08_VOLUME_AND_RELATIVE_STRENGTH_FEATURE_VALUE_DESIGN_V1.md` · PLAN 판정 §1 ~ §6.
  **별도 연구 계약 — POC6-09 (2026-10-25 · 한정 예외 · Q6 해결 아님)**: 운영 계약 OPEN · 운영 ML 미승격은 그대로다. 05 일일 보관 · 06 전향 기록 · 월별 학습을 바꾸지 않는다.
  > POC6-09는 POC6-08의 고정 시험 예측·정답·기존 입력을 재학습 없이 분석하여, 큰 하락에 해당한 종목을 같은 검토 수에서 모으는 효용을 회고 비교하는 PC 연구로만 허용한다. 새 모델·입력·전향 예측·운영 위험 분류·알림 연결은 허용하지 않으며 Q6 OPEN과 운영 ML 미승격은 유지한다. (출처: `docs/ai_design/POC6/POC6-09_EXISTING_MODEL_REVIEW_PRIORITY_VALIDATION_PLAN_DECISION_2026-10-25.md` §5)
  연구 계약: `docs/ai_design/POC6/POC6-09_EXISTING_MODEL_REVIEW_PRIORITY_VALIDATION_DESIGN_V1.md` · PLAN 판정 §1 ~ §6.
  **별도 연구 계약 — POC6-10 (2026-10-26 · 한정 예외 · Q6 해결 아님)**: 운영 계약 OPEN · 운영 ML 미승격은 그대로다. 05 일일 보관 · 06 전향 기록 · 월별 학습을 바꾸지 않는다.
  > 2026-10-26 POC6-10 연구 한정 예외: 외부 참고 구조(친구 저장소는 참조만 · 코드·DB·브로커·발송 모듈 import 없음)를 바탕으로 한 고정 주간 추세 규칙 하나와 비교 기준 둘을, 봉인 KRX 한 판의 기준가 중립 합성 가격지수와 PC 연구 전용 Backtrader로 고정 공식 묶음 1회 회고 계산하는 PC 연구만 허용한다. 설계 및 PLAN 판정의 비중 축소 취소·전량 매도 이연·슬롯/현금·평가 시각 계약을 따른다. 결과는 가격지수 사례 판정이며 실제 계좌 수익·운영 매매 지시·종목 추천·PARAM·seed 변경·ML 학습·승격이 아니다. 설치는 유효한 사용자 승인, 공개 배포는 라이선스 조건 확인과 사용자 승인 범위 안에서 처리한다. 05 보관·06 전향 기록·월별 학습, Q6 OPEN, ML_OPERATION_PROMOTION=NOT_APPROVED, CURRENT_DEPLOYABLE_ML_MODEL=none을 유지한다. (출처: `docs/ai_design/POC6/POC6-10_REFERENCE_WEEKLY_TREND_BASELINE_PLAN_DECISION_2026-10-26.md` §6)
  연구 계약: `docs/ai_design/POC6/POC6-10_REFERENCE_WEEKLY_TREND_BASELINE_DESIGN_V1.md` · PLAN 판정 §1 ~ §7.
  **별도 연구 계약 — POC6-11 (2026-10-26 · 한정 예외 · Q6 해결 아님)**: 운영 계약 OPEN · 운영 ML 미승격은 그대로다. 05 일일 보관 · 06 전향 기록 · 월별 학습을 바꾸지 않는다.
  > POC6-11 H1에 한해 기존 봉인 KRX 자료로 가격·거래량 30열, 60거래일 상대성과 순위와 CPU LightGBM을 연구한다. 고정 주간 모의 운용의 합성 가격지수 결과만 비교하며 실계좌/추천 출력/OCI/PUSH/기존 전향 모델에는 적용하지 않는다. Q6 OPEN과 운영 ML 미승격은 유지한다. (출처: `docs/ai_design/POC6/POC6-11_WEEKLY_ETF_RELATIVE_RETURN_SELECTION_PLAN_DECISION_2026-10-26.md` §6)
  연구 계약: `docs/ai_design/POC6/POC6-11_WEEKLY_ETF_RELATIVE_RETURN_SELECTION_DESIGN_V1.md` · PLAN 판정 §1 ~ §7.
  **별도 연구 계약 — POC6-20 (2026-11-04 · 한정 예외 · Q6 해결 아님)**: 운영 계약 OPEN · 운영 ML 미승격은 그대로다. POC6-11 H1 예외 · H1 입력 금지는 바꾸지 않는다.
  > POC6-20에 한해 기존 봉인 KRX 자료와 POC6-19의 검증된 연구 사본을 사용하여, 가격·거래량 30열과 여기에 시장 정보 4열(외국인 수급 방향·기관계 수급 방향·원/달러 변화·WTI 가격 차이)을 추가한 입력을 동일 CPU LightGBM ML_B·공통 학습 행·주간 모의 운용 조건에서 비교한다. 대상·정보 가용 시각 가정·모델·기간·운용·비용·판정·실행 예산은 POC6-20 설계와 PLAN 판정에 따라 성과 계산 전에 고정한다. 합성 가격지수의 회고 비교이며 총수익 검증·실제 권고 채택을 뜻하지 않는다. 운영 DB·OCI·PUSH·기존 전향 모델을 변경하지 않고 새 외부 조회·공급자·설치를 추가하지 않는다. Q6 OPEN과 운영 ML 미승격을 유지한다. (출처: `docs/ai_design/POC6/POC6-20_MARKET_CONTEXT_INCREMENTAL_VALUE_PLAN_DECISION_2026-11-04.md` §2)
  연구 계약: `docs/ai_design/POC6/POC6-20_MARKET_CONTEXT_INCREMENTAL_VALUE_DESIGN_V1.md` · PLAN 판정 §1 ~ §7.
  **별도 연구 계약 — POC6-21 (2026-11-04 · 한정 예외 · Q6 해결 아님)**: 운영 계약 OPEN · 운영 ML 미승격은 그대로다. POC6-11 · POC6-20 예외는 바꾸지 않는다.
  > POC6-21에 한해, 기존 봉인 KRX 자료의 합성 가격지수·거래량으로 계산한 30열과 POC6-19의 검증된 코스피 수급·원/달러·WTI 사본으로 계산한 시장 4열(외국인 수급 방향·기관계 수급 방향·원/달러 변화·WTI 가격 차이)을 사용하여, 고정 CPU LightGBM ML_B의 60거래일 절대 로그 가격변화 추정과 단순 추세 점수를 비교한다. PC에서 주간 보유/현금 전환 및 최근 10거래일 재진입·재이탈 강화 유무의 네 모의 운용과 KODEX200 보유를 편도 20bp·40bp로 비교하며, 대상·정보 가용 시각 가정·학습/평가·운용·판정·실행 예산은 POC6-21 설계 및 설계자 판정에 따라 성과 계산 전에 고정한다. 이는 합성 가격지수의 탐색적 회고 연구이며 총수익 검증·실제 권고 채택이 아니다. 산출물은 PC의 state/ml/research/poc6_21/에만 기록하고, 새 외부 조회·공급자·설치·운영 DB 쓰기·OCI·PUSH·기존 전향 모델 변경을 추가하지 않는다. Q6 OPEN과 운영 ML 미승격을 유지한다. 이 예외는 기술 범위이며 구현·공식 실행은 유효한 사용자 승인 범위에서만 진행한다. (출처: `docs/ai_design/POC6/POC6-21_DESIGN_REVIEW_DECISION_2026-11-04.md` §A-5)
  연구 계약: `docs/ai_design/POC6/POC6-21_DESIGN_REVIEW_DECISION_2026-11-04.md`(B 통합 설계) · 원 설계 `docs/ai_design/POC6/POC6-21_TREND_PARTICIPATION_AND_RECENT_SWITCH_ML_DESIGN_V1.md`.
  **별도 연구 계약 — POC6-22 (2026-11-05 · 한정 예외 · Q6 해결 아님)**: 운영 계약 OPEN · 운영 ML 미승격은 그대로다. POC6-21 예외 · 판정은 바꾸지 않는다.
  > POC6-22에 한해, POC6-21의 검증된 PC 연구 실행에 보존된 feature·절대 정답·예측·계획·검토·거래/평가 장부·보고만 읽어, 주 평가 2021-01-04~2026-09-21의 점수 분별력과 실제 운용 경로를 일회성으로 기술 분석한다. M은 저장 예측만 사용하고 R은 저장 RET_60에서 기존 정의의 log1p 복원만 허용한다. 새 학습·모델 예측 호출·feature/정답 생성·전략 재실행·대체 행동 장부·새 외부 조회·설치·운영 DB/OCI/PUSH/기존 전향 모델 변경은 없다. 분석 정의·모집단·기간·예산은 POC6-22 설계와 PLAN 판정에 따라 분석 전에 고정하며, 분석 파일 원문·입력 지문·결과는 PC의 state/ml/research/poc6_22/에 보존한다. 이는 이미 본 합성 가격지수 연구의 사후 진단으로 원래 연구 판정·운영 채택·총수익 검증을 바꾸지 않는다. Q6 OPEN과 운영 ML 미승격을 유지한다. 이 예외는 기술 범위이며 분석 실행과 문서 반영은 유효한 사용자 승인 범위에서 진행한다.
  연구 계약: `docs/ai_design/POC6/POC6-22_SAVED_PREDICTION_AND_POLICY_DIAGNOSTIC_DESIGN_V1.md` · PLAN 판정 `docs/ai_design/POC6/POC6-22_SAVED_PREDICTION_AND_POLICY_DIAGNOSTIC_PLAN_DECISION_2026-11-05.md` §1 ~ §8.
  **별도 연구 계약 — POC6-23 (2026-11-05 · 한정 예외 · Q6 해결 아님)**: 운영 계약 OPEN · 운영 ML 미승격은 그대로다. POC6-21 · POC6-22 예외 · 판정은 바꾸지 않는다.
  > POC6-23에 한해, 기존 봉인 KRX 합성 가격지수·거래량의 30열과 POC6-19 검증 시장 사본의 4열을 사용해 PC에서 비용을 반영한 주간 의사결정 학습을 연구한다. 고정 R0 참조 상태에서 KEEP·편입·전량 이탈·1대1 교체의 허용 행동별 20한국 거래일 체결·보호·평가 경로 차이를 정답으로 삼고, 같은 70계수 선형 모형에서 MAE와 SPO+ 학습 목적의 추가 효용을 비교한다. 원본 특징과 R0 정책은 유지하며, P/S의 선형 표현에 한해 분기 학습 자료의 관측값으로 날짜 균형 평균·표준편차를 구하고 정상 특징 결측을 표준화 후 평균 위치 0으로 대치한다. 결측 지시 열은 추가하지 않으며 시장 공통 입력 공백·가격/평가 장애는 대치하지 않는다. 2018~2020 유효성 재생과 2021~2026-09-21의 P/S/R/K 모의 장부를 편도 20bp·40bp로 평가하며, 입력 시각·성숙·상태·비용·평가·수치·예산은 POC6-23 설계와 판정대로 성과 계산 전에 고정한다. 이는 이미 본 기간의 합성 가격지수 탐색 연구이며 총수익 검증·운영 채택·자동 주문이 아니다. 새 산출물은 PC의 state/ml/research/poc6_23/에만 보존하고, 새 외부 조회·설치·운영 DB 쓰기·OCI·PUSH·기존 전향 모델 변경은 하지 않는다. Q6 OPEN·운영 ML 미승격을 유지한다. 이 예외는 기술 범위이며 구현·공식 실행은 해당 단계의 유효한 사용자 승인 범위에서만 진행한다.
  연구 계약: `docs/ai_design/POC6/POC6_23_COST_AWARE_WEEKLY_DECISION_LEARNING_PLAN_DECISION_2026-11-05.md`(A 판정 · B 통합 설계 V1 개정 2) · 원 설계 `docs/ai_design/POC6/POC6_23_COST_AWARE_WEEKLY_DECISION_LEARNING_DESIGN_V1.md`.

  **별도 연구 표시 — POC8-06 (2026-12-16 · 한정 예외 · Q6 해결 아님)**: 운영 계약 OPEN · 운영 ML 미승격은 그대로다. 아래 문장은 판정서 Q6 문구 그대로다.
  > POC8-06 한정 연구 표시를 허용한다. 검증을 거쳐 승인된 로컬 공식 연구판으로 KODEX 200의 하락장 관측 근거, 100만 원 모의 비교, 표시 조건을 충족한 ML 참고 추정치를 PC의 「오늘의 투자 점검」·「주간 ETF 점검」 및 기존 AI 검토 복사에서 읽을 수 있다. ML 추정은 회고 시점 분리 평가에 기반한 전향 미확인 연구 자료다. 기존 후보 순위·보유 조치·운영 PARAM·OCI·PUSH·Telegram·실제 주문·자동 매매 결정에는 적용하지 않는다. Q6 OPEN, ML_OPERATION_PROMOTION NOT_APPROVED, CURRENT_DEPLOYABLE_ML_MODEL none을 유지한다.
  판정: `docs/ai_design/POC8/POC8_06_DRAWDOWN_ENTRY_DECISION_SUPPORT_PLAN_DECISION_2026-12-16.md` Q6 · 설계 `docs/ai_design/POC8/POC8_06_DRAWDOWN_ENTRY_DECISION_SUPPORT_DESIGN_V1_2026-12-16.md`.

  **관측 대조 — POC5-20 (2026-10-17 · Q6 해결 아님)**: 현재 보유 ETF 의 PC 저장 자료로 같은 가격 하락 구간 안 거래량(반올림 전 배수 1 초과 / 이하) × 흔들림(커짐 / 커지지 않음) 네 조합과 이후 20거래일 두 결과(끝점 · 최저 종가 변화)를 한 번 대조했다(종료일 2026-10-14 고정 · 공통 표본 1,633 · 리포트 `state/ml/research/poc5_20/2026-10-14_20261017T164233155811/` · git 추적 밖). 학습 · 예측 · 기준 탐색 · 점수 · 위험 등급은 없다. **설계자 RESULT 판정(2026-10-17 · PASS · 종료) 연구 결론: '일부 가격 구간에서 흔들림 비교와 이후 경로 차이가 함께 관측됐으나, 거래량·흔들림 조합의 보편적 위험 순서는 확인되지 않았다'** — 현재 관측 표시 유지 · 새 조합 점수 · 위험 등급 · 경보 문구 없음 · 검증된 거래량 해석 · 종합 위험 분류 완료나 운영 ML 승인으로 기록하지 않는다(P-06 · P-10 부분 완료 유지 · 판정 원문 결과서 §13). 운영 계약 OPEN · ML_OPERATION_PROMOTION NOT_APPROVED · CURRENT_DEPLOYABLE_ML_MODEL none 유지. 연구 계약: `docs/ai_design/POC5/POC5-20_OBSERVED_EVIDENCE_COMBINATION_REVIEW_DESIGN_V1.md` · PLAN 판정 `..._PLAN_DECISION_2026-10-17.md`.
  **PC 현재 상태 조합 표시 후보 — POC5-15 (2026-10-15 · Q6 해결 아님 · 운영 계약 OPEN 그대로)** — 설계자 PLAN 판정 §2 Q2 문장 그대로:
  > POC5-15 PC 현재 상태 조합 룰 — 운영 표시 후보. 기존 시장 국면(bear / bull / neutral)과 PC 하락 구간 존재를 조합하며 새 수치 임계는 없다. 시장·보유 상태의 조합을 보여 주는 표시이고, 연구 계약의 위험/정상 분류 또는 이후 손실과 대조한 타당성 검증을 완료한 것이 아니다. Q6 운영 계약 확정·ANSWERED로 승격하지 않는다.
  판정: `docs/ai_design/POC5/POC5-15_CURRENT_MARKET_HOLDINGS_RISK_COMBINATION_PLAN_DECISION_2026-10-15.md` §2 Q2 · 설계 `docs/ai_design/POC5/POC5-15_CURRENT_MARKET_HOLDINGS_RISK_COMBINATION_DESIGN_V1.md` §6.
  **PC 가격 흔들림 관측 후보 — POC5-16 (2026-10-16 · Q6 해결 아님 · 운영 계약 OPEN 그대로)**: PC 「확인 근거」 종목 상세에서 PC 저장 종가 단순 수익률의 최근 · 직전 20구간 모집단 표준편차(% · 연율화 없음)와 직전 대비 커짐 / 작아짐 / 같음을 **계산할 수 있게 된 범위**만 기록한다. 관측값이며 factor 타당성 · 운영 위험 임계 · 라벨 확정 · ML 검증 완료가 아니고, 위험 구간 분류 · 하락 구간 판정에 쓰지 않는다.
  판정: `docs/ai_design/POC5/POC5-16_STORED_PRICE_VOLATILITY_EVIDENCE_PLAN_DECISION_2026-10-16.md` §6 · 설계 `docs/ai_design/POC5/POC5-16_STORED_PRICE_VOLATILITY_EVIDENCE_DESIGN_V1.md` §8.
- **배경**: 2026-06-06 ETF Exposure Data Unfolding 1차 — ML 방향성 2축 중
  축 2 (위험 감지 = 위험 구간 분류). 사용자 목적에 더 가까운 축이지만 본 시점
  factor / threshold / label 미확정.
- **표현 정의 (불변)**: "하락 예측"이 아니라 "위험 구간 분류". 미래 하락을 미리
  맞히는 모델을 만들지 않는다.
- **선행 조건**: 시계열 적재가 먼저. 단면 데이터로는 본 축을 다룰 수 없다.
  - NAV / 괴리율 시계열 (현재 not_integrated)
  - 변동성 지표: PC 저장 종가의 최근·직전 20구간 관측값 계산 가능(POC5-16 · 2026-10-16). 운영 분류 factor 채택·타당성 검증은 미확정. (2026-06-06 기록 당시: not_calculated)
  - 거래량 / 유동성 시계열 (현재 partial)
  - 외국인 / 기관 수급 — 자료 범위(2026-10-23): 코스피 시장 전체의 투자자별 순매수는 POC6-01/05로 수집·보관한다. 종목별 외국인·기관 수급은 미수집이며 시장 전체 수급을 종목 수급으로 대체하지 않는다. Q6 운영 계약은 OPEN이고 이 자료 확보만으로 종합 위험 분류의 검증이 완료된 것은 아니다. (출처: `docs/ai_design/POC6/POC6-07_SELECTED_ETF_ENTRY_AND_HOLDING_EVIDENCE_PLAN_DECISION_2026-10-23.md` §7 · 2026-06-06 기록 당시: not_collected)
  - 시장 폭 지표 (현재 not_collected)
  - 구성종목 가격 시계열 (현재 not_integrated)
  - 일별 종가 시계열 (현재 확보 — 2026-06-30 시장 시계열 Closeout STEP 완료). 요청 시작일 2014-04-07, 네이버/FDR 실측 KODEX200 최초 관측일 2014-04-09, universe 실측 normal 1007 / missing_confirm 138 / failed 0 (missing_confirm 은 기존 저장값과 명시 소스 반환값 차이 — 지시문 §8.1 자동 덮어쓰기 금지 정책 그대로). 소스: NAVER_FDR primary (`NAVER:<ticker>`) + YAHOO_FDR secondary (`YAHOO:<ticker>.KS`).
  - VIX 일별 종가 시계열 (현재 확보 — 2026-07-03 Market Risk Reference v1 STEP 완료). FDR VIX 실측 2014-04-08 ~ 2026-07-03 / 3079 rows / `market_benchmark_daily_price` (benchmark_id='VIX'). Cboe 미사용. VIX 는 사용자 참고 evidence 로만 사용 — ML feature / 라벨 / 판단 미포함.
- **확인 방법**: 위 빈자리 중 하나가 채워진 뒤 (시계열 적재 STEP 완료),
  factor 후보 1~2개로 위험 구간 분류 정의가 가능한지 검증.
- **판정 기준**: 시계열 적재 → 단순 룰베이스 분류 → ML 분류 순서로 단계 검증.
  학습 / 모델은 본 질문 답이 나온 뒤 별도 결정.
  (2026-10-09 예외: 위 상태 블록의 POC5-06 한정 연구 계약 — Q6 운영 계약을 정한 것이 아니다.)
- **데드라인**: 빈자리 채우기 STEP 종료 후 재평가 (시점 미확정).
- **참조**: docs/PROJECT_ORIGIN_INTENT.md §9.5 ML 방향성 2축.

### Q4. "잘 올라가는 섹터/ETF 발굴"은 어떤 단위로 작동시킬 것인가?
- **상태**: OPEN
- **배경**: 사용자의 1년 목표 핵심 — "잘 올라가는 섹터를 발굴하여 AI와 대화/판단". Step6 진행 중 "섹터 단위 발굴이 자명한 개념이 아니다"가 드러남.
- **이전 정리 (2026-04-30, Step4 해석 보강)**: 잘 올라가는 섹터/ETF 발굴은 holdings 분석 factor 와 목적은 다르지만, 완전히 별도 시스템이 아니라 같은 Momentum Engine 의 universe mode 로 다룬다 — 코드 / 핸드오프 직접 근거.
- **현재 정리 (2026-05-11)**:
  - 발굴 단위는 "잘 오르는 ETF"로 1차 시작
  - "섹터/테마 판별"은 시스템 자동화 영역 아니라 사용자가 AI 투자세션에서 직접 토론하는 영역
  - 시스템 출력은 단순 모멘텀 상위 ETF 알림까지
  > 2026-11-11 POC6-28 한정(설계자 PLAN 판정 Q0 (a)): PC 「ETF 비교하기」 화면에서 같은 조건으로 뽑은 상·하위 ETF를 공식 기초지수명과 기존 사업군 사전(`state/intraday_config/token_dictionary_v1.json`)의 일치 결과로 묶어 설명용으로 보인다. 확인된 분류(공식 기초시장 · 자산 분류 · 기초지수명 · 사업군 일치)만 쓰고, 테마 해석은 사용자가 목록을 AI 세션에 복사해 묻는다. 자동 섹터/테마 판별은 이 결정으로 정해지지 않았고 Q4 는 OPEN 이다. 판정 docs/ai_design/POC6/POC6_28_ETF_COMPARISON_SECTOR_AND_HOLDINGS_PLAN_DECISION_2026-11-11.md
- **Layer A 관리 항목** (운영 첫 달 데이터로 검증할 핵심 질문 — 설계자 임의 확정 금지):
  1. **발굴 단위 세부** — "잘 오르는 ETF"를 1차 시작점으로 두되, 확정값은 아님. 운영 결과에 따라 (a) ETF 단위 유지, (b) 섹터/테마 단위 보조 추가, (c) 다른 단위로 전환 중 선택.
  2. **시간 측정 기간** — 현재 Step6 은 pykrx 1개월 수익률을 사용했으나, 1일 / 1개월 / 60일 / 120일 / 3개월 등 비교 기간은 아직 확정값이 아님. 운영 또는 백테스트 결과로 결정.
- **주의**: 위 2개 항목 모두 **"확정값 아님 / 백테스트 또는 운영 검증 필요"** 로 표시한다. 설계자가 다음 STEP 에서 임의 확정하지 않는다.
- **확인 방법**: 운영 시작 후 PUSH 3가지가 사용자 의사결정에 실제로 도움되는지
- **판정 기준**: 한 달 이상 운영 후, 받은 PUSH가 행동(매수/매도/보류)으로 연결됐는지 추적
- **데드라인**: 첫 한 달 운영 종료 시점

---

## 3. 이미 답이 나온 것 (참고용 기록)

### A-1. Phase 1 엔진 전체 구조를 살려야 하는가?
- **상태**: ANSWERED (2026-04-21)
- **답**: 아니다. ML 모듈 + OCI crontab + Telegram 연동만 살림. 나머지 새로 작성.

### A-2. MongoDB로 전환하는가?
- **상태**: REOPENED → ANSWERED (재정리) (2026-05-18)
- **이전 답 (2026-04-21)**: 아니다. JSON SSOT 유지. 향후 필요 시 SQLite/PostgreSQL 검토.
- **재오픈 사유 (2026-05-18)**: FDR + SQLite Market Data Foundation 이후 시장 시세 /
  ETF universe / 가격 이력은 SQLite 를 기준으로 관리하기로 사용자 결정이 변경되었다.
  (Market Discovery SQLite Direct Refresh STEP 의 §3.1 KS-11 문서 정합성 보정).
- **답 (2026-05-18, 이력 보존)**: 데이터 종류별 SSOT 분리.
  - **시장 데이터** (시세 / universe / 가격 이력 / TOP N 산출 기준) → SQLite
    (`state/market/market_data.sqlite`).
  - **holdings / Run / 승인 / Telegram 흐름** → 기존 JSON SSOT 유지.
  - **MongoDB / 신규 대형 DB 도입은 여전히 금지** (PROJECT_ORIGIN_INTENT §10 #2).
  - **decision evidence 저장은 BACKLOG 유지** — 본 단계에서 SQLite 에도 별도 테이블
    신설하지 않는다.

- **현재 결정 (2026-07-07 사용자 확정)**:
  - **로그를 제외한 활성 데이터는 DB 로 관리한다**.
  - **OCI SQLite 는 운영·조회 기준 DB** (`state/market/market_data.sqlite`).
  - **PC 는 OCI DB 의 분석 복제본**을 사용한다.
  - **PARAM 은 DB 로 관리** (version / approval / active pointer).
  - **JSON 은 로그 · archive · API request/response · 테스트 fixture 만 허용**.
  - 활성 JSON 은 DB 전환 대상과 순서를 먼저 측정하며, 전환 전 임의 삭제 · dual-write 금지.
  - 관련 감사 근거: `docs/handoff/POC2/POC2_OCI_ACTIVE_DATA_BOUNDARY_AUDIT_V1_CONCLUSION.md`.

### A-3. 친구 프로젝트를 뼈대로 삼는가?
- **상태**: ANSWERED (2026-04-21)
- **답**: 아니다. 참조(references/)로만 두고 UI 정보 배치 패턴만 학습.

### A-4. OCI 푸쉬 파이프라인이 실제로 동작하는가?
- **상태**: ANSWERED (2026-04-30)
- **기존 질문**: Q2. OCI 푸쉬 파이프라인이 실제로 동작하는가?
- **답**: 동작한다. POC1-Step3에서 실 OCI handoff와 Telegram 발송 end-to-end가 검증되었고, POC2-Step2D 종료 시점에도 사용자 디바이스 Telegram 수신까지 확인되었다.
- **남은 주의**: 이 답은 "승인 후 OCI handoff와 Telegram 수신 경로가 동작한다"는 의미다. spike_watch / holding_watch / 자연 cron / 복수 알림 경로 통합은 별도 BACKLOG 또는 별도 Step에서 검토한다.

### A-6. PC 와 OCI 의 장기 역할 분리는 어떻게 하는가?
- **상태**: ANSWERED (2026-06-20)
- **답**: **PC 분석 평면 / OCI 운영·조회 평면 분리**.
  - **PC = 분석·판단 평면**: 시장 데이터 SQLite 관리, ETF universe 갱신, 후보
    ETF 검토, ML 학습·백테스트·feature 실험, AI 투자세션, 사용자 승인,
    approved PARAM 과 published data snapshot 생성. PC 는 24시간 상시 실행을
    전제로 하지 않는다.
  - **OCI = 상시 운영·조회 평면**: latest approved PARAM 보관, PUSH 별 독립
    정책 (Market 평일 08:30 1회 (2026-09-29 설계자 명시 개정 · 사용자 결정 · OPS-03 배포부터 · 이전 08:00) · Holdings 평일 3 슬롯 · Spike 조건 발생형) 에
    따른 Runtime 평가·Telegram 발송. (2026-07-24 정정: 이전 "일 3회 3-PUSH"
    전역 표현은 §5.2 에 따라 제거됨.) 장기 역할 — 외부 / 모바일에서 마지막
    published 데이터와 운영 상태를 조회할 수 있는 read-only 환경으로 확장. OCI
    는 ML 학습을 수행하지 않는다.
  - **데이터 흐름**: PC SQLite 는 PC 작업용 기준 저장소로 유지. PC ML 이 OCI
    DB 를 직접 원격으로 읽지 않는다. PC 는 승인 / 발행 시점에 OCI 로 read-only
    published snapshot 을 전달한다.
- **DB 형식 (2026-06-20 초안, 이력 보존)**: published snapshot 의 구체 형식
  (versioned SQLite snapshot / read-only JSON artifact / 제한된 조회용 SQLite
  copy 등) 은 본 시점에 확정하지 않는다. **OCI read model 구현 직전의 별도
  결정**으로 남긴다. 현재 단계에서 신규 DB 나 full DB migration 은 하지 않는다.

- **현재 결정 (2026-07-07 사용자 확정)**:
  - **OCI SQLite = 활성 운영·조회 기준 DB**. PC 는 OCI publication 기반 분석
    복제본을 사용한다.
  - **PARAM 은 JSON 파일이 아닌 DB version / approval / active 상태로 관리** 한다.
  - PC 에서 계산·승인된 PARAM 은 DB 기반 발행 절차로 OCI 에 반영한다.
    JSON PARAM handoff 를 새 운영 경로로 만들지 않는다.
  - 향후 모바일 조회는 **OCI SQLite read-only 기반** 으로 구현한다.
  - 실제 활성 데이터 전수 감사와 다음 STEP 매핑 대기 항목:
    `docs/handoff/POC2/POC2_OCI_ACTIVE_DATA_BOUNDARY_AUDIT_V1_CONCLUSION.md`.
- **활성 Open Question 추가 없음**: 본 결정은 방향 앵커이며, 즉시 검증 트리거가
  발생하는 것이 아니다. DB 형식 결정 시점에 도달하면 그 때 별도 Q 로 승격.
- **참조**: `docs/handoff/OPS/PC_OCI_ARCHITECTURE_DIRECTION.md` (원본 결정 기록),
  `docs/PROJECT_ORIGIN_INTENT.md` §7 운영 원칙.

### A-5. "앞으로 못 나가는" 패턴이 재발할 것인가?
- **상태**: ANSWERED (2026-04-30)
- **기존 질문**: Q3. "앞으로 못 나가는" 패턴이 재발할 것인가?
- **답**: 적어도 POC2-Step2D 부터 Step3 종료까지는 KS-3 비건설적 핑퐁 패턴이 재발하지 않았다.
- **근거**: Step 단위 설계 → 검토 → 수용/기각 판단 → 개발 지시 → 구현 → 테스트 → Telegram/Push 확인 → conclusion 문서 작성까지 산출물 중심으로 진행되었다.
- **남은 주의**: 이 답은 "앞으로 영원히 막히지 않는다" 는 의미가 아니다. 새로운 단계에서 3턴 이상 산출물 없이 논쟁이 반복되면 KS-3 는 다시 발동할 수 있다.
- **추가 관찰 (2026-04-30, Step5D Cleanup 시점)**:
  POC2-Step5C 까지 진행하면서 KS-3 의 비건설적 핑퐁은 재발하지 않았다.
  그러나 단일 파일 책임 누적이라는 별도 구조 리스크가 재발 신호로 발견되었다.
  이 리스크는 Q3 재오픈이 아니라 KS-10 으로 별도 관리한다.
- **추가 관찰 (2026-05-11)**:
  - **상태**: ANSWERED (변형 패턴 주의)
  - **답**: KS-3 3턴 핑퐁은 발동 없이 진행. 다만 다른 형태의 막힘 패턴 발견.
  - **발견된 변형 (금번 발견)**: "결정의 닻이 흔들리는 패턴" — 새 데이터 없이 24시간 안에 기존 결정을 뒤집는 패턴. POC2-Step6 진행 중 발견되었으며, 운영 빈도 / 발굴 단위 / 점수체계 기준 등 시스템 방향 결정이 짧은 시간 안에 흔들리는 신호로 나타남.
  - **차단 장치**: KS-11 "의사결정 24시간 룰" (KILL_SWITCHES.md) — 새 데이터/근거 없이 24시간 안에 결정을 뒤집는 행위를 차단. 결정 변경 시 새 데이터/근거를 ASSUMPTIONS 또는 PROJECT_ORIGIN_INTENT 에 기록 후 변경한다.
  - **권고**: 분기 1회 PROJECT_ORIGIN_INTENT.md 재확인 — 결정의 닻이 흔들릴 때 PROJECT_ORIGIN_INTENT 원칙으로 복귀하는 reference 체크포인트.
  **남은 주의**: 명시적 KS 위반은 아니지만 비슷한 의도 흐름 약화는 발생 가능. 분기 1회 PROJECT_ORIGIN_INTENT 재확인 권고.

### A-7. 'Decision Outcome Ledger' 는 실제 판단 1건 · First Real Decision Cycle PASS 뒤에만 시작하는가?
- **상태**: ANSWERED (2026-09-26 · 문서 기록 2026-10-06 POC5-01B)
- **답**: 아니다. POC5(운영 신호·판단 결과 원장)가 기존 Decision Outcome Ledger 미결 항목을 이어받는다. 기존 선행 gate 는 superseded 다.
- **근거**: POC5-00 PLAN §1-10 실측(원장 테이블 0 · 종목 단위 연결 0%) · 설계자 보완 판정 · 사용자 승인(POC5-00 Q27). POC5 가 판단 사이클을 만들어 내는 단계라 그 통과를 선행조건으로 둘 수 없다.
- **KS-11**: 결정 변경 근거는 `docs/KILL_SWITCHES.md` KS-11 '2026-09-26 POC5-00' 기록에 있다.

---

## 4. 장기 재검토 대상 (Phase 1 교훈)

### L-1. MDD 10% 미만 달성이 현실적 목표인가?
- **상태**: DROPPED
- **사유**: 1차 목표가 MDD 숫자가 아니라 "추천 ETF 수익률"과 "KODEX 200 초과"로 재정의됨. MDD는 2차 지표.

### L-2. GPU/큰 ML이 현재 병목을 해결하는가?
- **상태**: OPEN (ML 단계에서 재확인)
- **사유**: Phase 1에서는 Track B closeout으로 부정적 결론. 새 프로젝트 구조에서 재시도 시 다시 봐야 함.
- **첫 측정 evidence (2026-06-20, ML 축1 STEP)**: 4070 SUPER 에서 torch 단일
  선형회귀 baseline 실측 — `device_name=NVIDIA GeForce RTX 4070 SUPER`,
  `cuda_available=true`, `gpu_execution_used=true`, training 35,991 행 × 200
  epochs 학습 시간 0.256 초. 본 STEP 의 baseline 은 모델이 매우 작아 GPU 의
  필요성을 검증한다기보다 **실행 환경 자체의 GPU 사용 가능성**을 확인한
  수준이다. 큰 ML / 위험 감지 ML / 더 복잡한 모델로 가야 본 질문의 본문 ("GPU 가
  현재 병목을 해결하는가") 에 답할 수 있다. **본 evidence 만 기록하고 ANSWERED
  로 승격하지 않는다** — 향후 ML 축2 또는 더 큰 모델 시 재측정.
- **참조**: `docs/handoff/POC2/POC2_ML_RELATIVE_UPSIDE_SCORE_V0_CONCLUSION.md` §5.

### L-3. AI 토론 점수체계 검증
- **상태**: BACKLOG 이관 (2026-05-11, 이전 Q5)
- **사유**: 검증 트리거가 시스템 구조 재정렬 이후, 운영 시작 + PUSH 수신 + AI 투자세션 + 첫 매매 결정 1회 이후에야 도달한다.
- **복귀 조건**: 운영 시작 후 시스템 PUSH 를 받은 뒤, AI 투자세션을 거쳐 첫 매매 결정 또는 명시적 보류 결정 1회가 발생할 때 ASSUMPTIONS 활성 질문으로 재승격한다.
- **참조**: docs/backlog/BACKLOG.md 의 "AI 토론 점수체계 검증" 항목.
- **이력 보존**: 이전 Q5 상세 (GPT/Gemini/Claude 토론 사이클, AI 투자세션 분리 채널, Step6 첫 실전 검증 기록 — pykrx 1개월 수익률 채택) 는 BACKLOG 본문에 그대로 이관됨.

---

## 5. 이 문서 사용 규칙

1. 활성 질문 최대 3개 유지
2. 새 질문 추가 시 기존 하나 해결 또는 드롭
3. 질문 답이 나오면 섹션 3으로 이동 (삭제 금지, 기록 유지)
4. 월 1회 전체 검토
5. POC 종료 시점에 전체 재평가

---

## 5. 개인 프로젝트 운영 전제 (2026-07-03)

시장 우선 운영 원칙 (`docs/handoff/POC2/POC2_MARKET_FIRST_OPERATING_DIRECTION.md`) 과 정합되는 개인 프로젝트 운영 전제:

- 주 3회 수준의 수동 실행도 허용되는 개인용 분석 도구다.
- 상시 수집·24/365 API 가용성은 목표가 아니다.
- 시장 우선 판단 후 필요한 종목만 상세 확인한다.
- 데이터의 완전성보다 사용자가 실제로 읽고 판단할 수 있는 흐름을 우선한다.

이 전제는 이미 완료된 기능들 (시장 시계열 CLI / Market Risk Reference / Decision Draft Preview) 이 갖는 **역할 범위** 를 정한다. 24시간 수집·무중단 운영·엔터프라이즈 고가용성은 후속 STEP 에서도 목표가 아니다.

## 5.1 제품 평면별 역할 · 최소 사용자 개입 원칙 (2026-07-20, Mobile Decision Operating Boundary Amendment v1)

Mobile Decision Operating Sequence Anchor (`docs/handoff/POC2/POC2_MOBILE_DECISION_OPERATING_SEQUENCE_ANCHOR.md`) 확정에 따라 다음을 운영 전제로 추가한다.

### 제품 평면별 역할

- **PC (Workbench)**:
  - 보유 관리
  - 전체 비교 · 분석
  - PENDING 초안 생성
  - 과거 판단 복기

- **Mobile (2026-07-22 정정, Mobile Decision Cockpit v1 Deferred)**:
  - 현재 운영 상태: **`TELEGRAM_PUSH_ONLY`** (Telegram Market/Holdings/Spike 정보 PUSH 수신만).
  - 모바일 Web · Decision Cockpit · 판단 write · Deep link 는 **미구현 · DEFERRED_BY_USER**.
  - 재개 트리거 4개 (PC 판단 흐름 완성 · Telegram 저빈도 운영 안정화 · 모바일 부재가 다시 운영 차단 사유 · 사용자 명시 재개 결정) 모두 충족 시에만 **Telegram Cockpit** (Web 아님) 부터 재검토.
  - 상세: `docs/backlog/POC2_MOBILE_DECISION_COCKPIT_DEFERRED_CONCLUSION.md`.

- **OCI (운영 · 조회 평면)**:
  - 상시 운영 · 조회
  - published evidence read-only
  - 사용자 판단 기록에 한해 제한적 write
  - 주문 · 자동매매 · Holdings 자동 변경 금지

- **증권 앱 (영웅문 · 카카오페이 등)**:
  - 실제 주문 · 체결

### 최소 사용자 개입 원칙

```text
정보 PUSH 는 매 발송 전 사용자 승인을 요구하지 않는다.
사용자는 매수 · 매도 · 비중 변경 · 종목 교체 · 주문 실행에서 최종 결정한다.
```

정보 PUSH 자동 정책 · 인간 승인 게이트 위치 · 매수·매도 어휘 경계 상세: `docs/MASTER_PLAN.md` "인간 승인 게이트 위치 정정" 섹션 (2026-07-19 신설).

## 5.2 Telegram PUSH 목적별 독립 운영 · 평가와 알림 구분 (2026-07-24, Telegram Push Operating Boundary Amendment v1)

### 전역 일일 횟수 제한 제거

이전 "일 3회 자동 PUSH" 전역 제한을 제거한다. PUSH 종류가 3개인 것과 전체 Telegram 알림을 하루 3회로 제한하는 것은 다르다. 각 PUSH 는 목적별 독립 운영 정책을 가진다.

### PUSH 별 운영 정책

| PUSH | 정책 | 발송 조건 |
|---|---|---|
| Market briefing | 평일 08:30 KST 1회 정기 (2026-09-29 설계자 명시 개정 · 사용자 결정 · OPS-03 배포부터 · 이전 08:00) | 정기 시각 |
| Holdings briefing | 평일 하루 3개 평가·발송 슬롯 (오전 · 장중 · 마감) | 각 슬롯 발송 · 동일 슬롯 재실행은 중복 차단 · 서로 다른 슬롯은 같은 날짜에도 발송 허용 |
| Spike/Falling Alert | 조건 발생형 예외 알림 (고정 시각·횟수 없음) | 정해진 간격 조건 평가 → 신호 없음 미발송 · 동일 신호 지속 중복 미발송 · 신규 신호만 알림 |

정확한 Holdings 슬롯 시각과 Spike 평가 간격은 다음 STEP (`Low-Frequency Telegram Push Operation v1`) 에서 확정.

### 평가 실행 ↔ 사용자 알림 구분

- **평가 실행**: 시스템이 데이터를 확인하고 조건을 계산하는 행위. Holdings 현재 평가 · Spike 조건 확인 · 데이터 최신성 확인.
- **사용자 알림**: 평가 결과 중 사용자에게 전달할 필요가 있는 결과만 Telegram 발송.

정상 사례: `Spike 평가 7회 · 신호 없음 · 알림 0회` · `Spike 평가 7회 · 신규 신호 1건 · 알림 1회`. 평가 실행 다수를 저빈도 위반으로 판정하지 않는다. 판정 기준은 **사용자에게 의미 없는 알림 반복 여부**.

### 저빈도 운영 정의

시스템 실행 횟수나 고정된 하루 메시지 수가 아니라 다음 의미로 고정:

- 사용자가 시장을 계속 감시하지 않아도 필요한 정보를 받을 수 있음
- 동일하거나 의미 없는 알림을 반복하지 않음
- 사용자의 즉각적인 행동을 계속 요구하지 않음
- 정보 PUSH 와 실제 투자 행동 분리
- 자동 주문·리밸런싱 없음

### PC · OCI 역할 경계

- **PC**: Holdings 입력·관리 · seed 생성·변경·승인 · 전략과 PARAM 작성·승인 · Market Discovery · 전체 시장 후보 탐색 · 후보 비교 · factor/threshold 결정 · 상세 evidence 생성 · PENDING 초안 · 사용자 판단·복기 · ML/백테스트
- **OCI**: PC publish 된 PARAM/evidence 보관 · Telegram runner 실행 · 발송 registry · 중복 차단 · 실행 로그 · **제한적 런타임 가격 조회 (기존 승인된 시세 출처 · Holdings 평가 재계산 · Spike 조건 재평가 · active PARAM 적용 · as-of 기록)** · **(2026-07-26 정정) 승인 대상 자율 시세 갱신·운영 artifact 생성** (아래)

**OCI 승인 대상 자율 시세 갱신·운영 artifact 생성 (2026-07-26, OCI Autonomous Market Data Boundary Amendment — 경계 정의만 · 구현 전)**:
- 승인된 seed ticker ∪ 현재 Holdings ticker 확인
- 해당 ticker 의 일별 시세 **증분** 갱신 → 운영 시장 데이터 저장소 갱신
- 승인된 seed·PARAM·기존 산식으로 운영 artifact (Universe 등) 생성
- freshness · 실패 · 중복 상태 기록
- **대상 경계**: 갱신 가능 대상 = `승인 seed ticker ∪ 현재 Holdings ticker`. 전체 시장 수집 · seed 외 종목 자동 추가 · 신규 후보 탐색 금지.
  > 2026-10-22 POC6-05 연구 증거 수집·보관 한정 예외: 기존 ETF 마스터의 유효 국내 상장 ETF를 seed·현재 보유 여부와 독립적으로 조회하여, 원천별 수신 창·실제 확보 시각·정정 판과 함께 OCI `state/ml/evidence/`에 보존할 수 있다. POC6-01의 원/달러·WTI·코스피 투자자 순매수 수집과 두 시장 흐름 표 반영, 허용된 기존 연구 증거의 추가 보관·PC 전송을 포함한다. 기존 OCI 운영 가격 표의 갱신 대상 확대, 후보 탐색, ML 학습·추론, PUSH/PARAM·선정/경보 기준 변경은 허용하지 않는다. 다른 단계의 전체 시장 수집·ML 예외로 확대하지 않는다. (출처: `docs/ai_design/POC6/POC6-05_CONTINUOUS_MARKET_DATA_AND_ML_EVIDENCE_RETENTION_PLAN_DECISION_2026-10-22.md` §2)
- 구분 원칙: `PC = 대상·기준·전략 결정` / `OCI = 승인된 대상과 기준의 반복 계산·운영`.

OCI 계속 금지: 신규 전략 · 신규 후보 선정 · **전체 시장 후보 탐색** · factor 추가 · threshold 변경 · 추천 알고리즘 변경 · ML 학습·튜닝 · Holdings 수량·평단 변경 · **seed 임의 추가·삭제** · PARAM 생성/승격 · Market Discovery 구조 변경 · Published Evidence 임의 수정 · 자동 매수·매도 · 주문 실행.

> 2026-10-20 POC5-27 한정 해석: 사용자가 PC에서 명시 승인한 현행 허용 PARAM 값을 OCI 로컬 도구가 그대로 검증·발행·활성 확인하는 경로를 허용한다. PC의 OCI DB 직접 접속·개방과 OCI의 자율 PARAM 계산·선정·생성/승격 금지는 유지한다. 근거는 POC5-27 PLAN §1~§5의 소스 대조 및 사용자 원격 쓰기 구현 승인이다. 이 허용은 새 정책 생성·ML·seed 변경·자동 발송으로 확대되지 않는다. (출처: `docs/ai_design/POC5/POC5-27_PC_TO_OCI_RUNTIME_PARAM_ACTIVATION_PLAN_DECISION_2026-10-20.md` §1)

### Published Evidence ↔ Operational Derived Evidence ↔ Runtime Evidence

- **Published Evidence** (PC 생성·승인·publish → OCI read-only): seed · active PARAM · factor · threshold · 후보 선정 규칙 · 전략/판단 기준 · Market Discovery 후보 · Universe 후보 · ML baseline · PENDING 초안 snapshot · 분석 factor 결과. OCI 가 임의 수정 X.
- **Operational Derived Evidence** (2026-07-26 신설 · OCI 가 승인된 Published Evidence 계약과 운영 데이터로 생성): 일별 시세 저장 결과 · Universe 운영 artifact · Holdings Runtime 평가 · Spike Runtime 신호 · freshness/실행 상태. **Published Evidence 를 변경·대체하지 않는다.** 승인된 seed·PARAM·산식 범위 안에서의 반복 계산 결과일 뿐이다.
- **Runtime Evidence** (OCI 발송 시점 제한적 확인·계산): 현재 가격 · Holdings 현재 평가 · 발송 시점 수익률 · Spike 조건 결과 · 데이터 조회 상태 · as-of. Published Evidence 를 대체·덮어쓰지 않음.

### OCI 운영 데이터 Fail-Closed (2026-07-26)

일별 시세 갱신 실패 · 승인 대상 데이터 누락 · freshness 기준 미달 · artifact 생성 실패 · 승인된 seed/PARAM/산식 불일치 시 → 오래된 결과를 최신으로 표시하지 않고 · 관련 artifact 와 Spike 는 Fail-Closed (Spike 미발송 · sent registry 미기록). **Market·Holdings 기존 운영은 유지**한다.

### 현재 운영 상태 (2026-07-26)

- `market_holdings_operation = ACTIVE` (OCI 운영 중)
- `spike_operation = DISABLED` (자율 시세 갱신·artifact 생성 구현 전까지 비활성)
- 위 자율 갱신·artifact 생성은 **경계 정의만** 완료 · 구현은 후속.

### 가격 조회 실패 시 원칙

오래된 값을 최신값처럼 발송하지 않는다. 상태 구분: `sent · no_signal · duplicate · partial · failed`. 조회 실패를 `no_signal` 로 처리하지 않는다. Spike 최신 시세 확보 실패 시 조건 평가 실패 · `failed` · Telegram 미발송.

상세: `docs/handoff/POC2/POC2_TELEGRAM_PUSH_OPERATING_BOUNDARY_AMENDMENT_V1_CONCLUSION.md`.

## 6. 마지막 원칙

가정을 너무 빨리 사실로 승격시키면 실패 원인 추적이 흐려진다.
이 문서는 **질문을 질문으로 남겨두는 장치**다.

답이 안 나와도 괜찮다. "OPEN" 상태 자체가 유효한 관리다.
