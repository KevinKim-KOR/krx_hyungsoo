# POC5-12-MAINT-01 VIX 증분 수집 중단 방지 · 개발 결과서

2026-12-19 ~ 21 KST · 개발자 · **설계 V1 → PLAN V1 → 설계자 PLAN 판정 PASS(Q2 보완) → 격리 작업본 구현 → 관련 시험 · 변이 → 검증자 r1 REJECTED(F1 · F2) → 정정 → 검증자 r2 VERIFIED → 최종 코드 전체 회귀 1회(실패 0) → 설계자 RESULT PASS(2026-12-19 · AC1 ~ AC4 충족) → 사용자 운영 반영 승인 → main 반영 · 커밋 · push(2026-12-19) → 형수님 OCI pull(2026-12-19 · 개발자 읽기 전용 확인) · AC5 운영 확인 충족(2026-12-21 08:10 OCI 배치 · 개발자 읽기 전용 확인 · §7-1) · 사용자 커밋 · push 승인 · 종료(2026-12-21)** · 맥북(PC) · OCI 모두 새 규칙 코드로 VIX 를 이어서 수집

- 설계 V1: `docs/ai_design/POC5/POC5-12-MAINT-01_VIX_INCREMENTAL_COLLECTION_DESIGN_V1_2026-12-18.md`(원문 보관 · sha256 `3e98c0cf…a42dd9d7` = 받은 파일)
- 개발 PLAN V1: `docs/ai_plan/POC5/POC5-12-MAINT-01_VIX_INCREMENTAL_COLLECTION_PLAN_V1.md`(판정 반영)
- 설계자 PLAN 판정: `docs/ai_design/POC5/POC5-12-MAINT-01_VIX_INCREMENTAL_COLLECTION_PLAN_DECISION_2026-12-18.md`(원문 보관 · sha256 `826f6860…f2a2de0a` = 받은 파일)
- 설계자 RESULT 판정: `docs/ai_design/POC5/POC5-12-MAINT-01_VIX_INCREMENTAL_COLLECTION_RESULT_DECISION_2026-12-19.md`(원문 보관 · sha256 `757ed074…8c0a70de` = 받은 파일 · 판정 근거 결과서 = 판정 전 이 문서 `137e7f72…dfe66091`)
- **코드 위치**
  - 구현 · 검증 · 판정 대상은 격리 작업본 `/Users/hyungsookim/projects/wt_poc5_12_maint01`(가지 `poc5-12-maint01` · 시작 `41a396bc` · 커밋 없음 · 수정 7 · 새 시험 파일 1)이었다. 맥북 운영 서버(3000 · 8000)가 main 작업본을 자동으로 다시 읽기 때문이다(§6 운영 노출 기록).
  - 2026-12-19 형수님 운영 반영 승인 뒤 같은 바이트를 main 에 옮겼다(8개 파일 해시 = 회귀 때 기록한 해시 · 8000 다시 읽기 · 응답 200 · black · flake8 · py_compile 통과). 작업본 폴더와 가지는 반영 뒤 지웠다.

## 0. 결론 먼저

- **AC5 운영 확인 충족(2026-12-21 · §7-1).** OCI 08:10 배치가 11/19 ~ 12/18 22행을 이어서 저장했다. 11/18 기존 행과 ≤ 11/18 3,177행 해시가 복구 전과 같다. 차이 기록은 1줄(기존 24.69 · 재수신 24.56 · 기존 값 보존)이다. NYSE 세션 21일이 모두 채워졌고 맥북과 새 구간 값이 같다.
- **OCI VIX 를 11/18 에 멈추게 한 규칙을 고쳤다.**
  - 마지막 저장일 한 행만 같은 출처(`FDR_VIX`)이고 두 값이 모두 유한한 양수인데 종가가 다르면, 기존 행을 그대로 둔다.
  - 그 차이를 DB 옆 기록 파일에 **먼저** 남긴 뒤 새 날짜를 이어서 저장한다.
  - 그 밖의 충돌 · 실패는 예전처럼 0건 저장 · 실패다.
  - 한 응답에 같은 날짜가 다른 값으로 두 번 오면 0건 저장 · 실패다(지시문 외 변경 · §5).
- **고친 곳은 공통 함수(`run_vix_ingest`)와 그 쓰기 한 곳(`fill_empty_benchmark_dates`)이다.** OCI 08:10 배치, PC 전체 갱신 · VIX 다시 받기 · 전일 보충, 수동 CLI 다섯 경로가 같은 규칙 · 같은 기록 · 같은 쓰기를 거친다. 다섯 경로 모두 실제 함수로 시험했다(AC4).
- **두 실행이 겹쳐도 먼저 저장된 값을 덮지 않는다(검증 r1 F1).** 쓰기 잠금을 잡은 뒤 날짜마다 지금 값을 다시 읽어 빈 날짜에만 쓴다. 비교 뒤 다른 실행이 다른 값을 먼저 넣었으면 한 행도 쓰지 않고 실패(`conflict_at_write`)다. 같은 값이면 건너뛰고 건수에 넣지 않는다.
- **반환 · 로그의 날짜 구간은 실제로 저장한 날짜의 처음 · 끝이다(검증 r1 F2).** 응답 순서와 상관없다.
- **OCI 실제 사례를 격리 DB 로 다시 만들어 확인했다(AC1).**
  - 11/18 = 24.69(수신 2026-11-18T23:10:29Z) 위에 24.56 과 11/19 · 11/20 · 11/23 을 줬다.
  - 결과: 11/18 행 6칸이 그대로 남고, 새 3행이 저장되고, 차이 기록 1줄이 남는다.
  - 새 프로세스에서 다시 읽어도 기록 파일과 행이 그대로다.
- **설계자 RESULT PASS(2026-12-19 · AC1 ~ AC4 충족 · AC5 운영 확인 대기 · §11).** §10 의 세 항목(OCI 기록 파일 · 같은 날짜 다른 값 거절 · 승인 전 운영 노출 처리)이 모두 수용됐다. 승인 전 운영 노출은 절차 위반으로 기록을 남긴다.
- **검증자 r2 VERIFIED(F1 · F2 해소 · 추가 반려 없음 · 위험 LOW · 범위 NONE).**
- **최종 코드 전체 백엔드 회귀 1회: 10,287 passed · 2 skipped · 실패 0(§4-4).**
  - 전체 실행에서 화면 스크립트 시험 65건이 작업본에 화면 시험 도구(`frontend/node_modules`)가 없어 건너뛰어졌다. 도구를 잠시 연결해 그 두 파일(128건)을 같은 코드로 다시 돌려 모두 통과했다.
  - 남은 2 skipped 는 POC8-06 마감 회귀와 같은 LightGBM 실제 실행 시험이다.
- **시험 · 변이(작업본 최종 코드)**
  - 새 시험 36건(함수 31개) · VIX 직접 관련 8개 파일 252건 · 관련 시험 넓은 묶음 77개 파일 3,058건이 모두 통과했다(2 건너뜀 · 실패 0).
  - 변이 24종을 모두 잡았다(§4-2).
  - 넓은 묶음과 전체 회귀는 맥북 OpenMP 라이브러리 충돌로 파이썬이 비정상 종료(코드 139)해, `OMP_NUM_THREADS=1` 환경 설정으로 돌렸다. 고치기 전 코드에서도 같은 충돌이 났다. 코드는 바꾸지 않았다(§4-3).
- **개발자 독립 검토(읽기 전용 2관점)를 한 번 돌려 지적 6건을 확인했다.** 코드 결함 3건을 고쳤다: 예외 때 기준일 · 저장 뒤 확인 예외 사유 · 같은 날짜 중복. 결과서 문구 · 숫자 3건도 바로잡았다.
- **운영 반영:** 2026-12-19 형수님 승인 → main 반영 · 커밋 · push. 맥북 운영 서버는 12:48 KST 부터 새 코드다.
  - OCI 는 같은 날 형수님이 `git pull` 했다. 개발자 읽기 전용 확인: OCI 코드 = 이 유지보수 커밋 · 추적 파일 변경 0 · 08:10 크론은 매번 새 프로세스로 실행되어 다음 배치부터 새 규칙이다.
- **아직 안 한 것**: 없음(사용자 커밋 · push 승인 · 종료(2026-12-21)).

## 1. 수용 기준 대조

| AC | 내용 | 상태 | 근거 |
| --- | --- | --- | --- |
| AC1 | 11/18 24.69 · 수신 시각 보존 + 24.56 재수신 + 이후 거래일 → 기존 행 그대로 · 새 행 저장 · 차이 기록 | 충족(격리 · 설계자 수용) | §3-3 `test_ac1_*` 2건 |
| AC2 | 같은 값 · 같은 차이 재수신 · 이후 자료 없음 · 중복 실행 · 실패 재시도 → 기존 날짜 · 값 보존 · 중복 0 | 충족(격리 · 겹친 실행 포함 · 설계자 수용) | `test_ac2_*` 4건 · 겹친 실행 `test_f1_*` 5건(§3-3) |
| AC3 | 다른 날짜 · 출처 · 잘못된 값 · 미확정 날짜 · 조회 실패 · 빈 응답 · DB 실패 · 기록 실패 → 기존 계약 · 실제 갱신 여부 정확 | 충족(격리 · 설계자 수용) | `test_ac3_*` 함수 13개 · 18건 + DB 쓰기 실패 기준일은 `test_ac2_db_failure_*` |
| AC4 | PC 전체 갱신 · VIX 다시 받기 · 전일 보충 · OCI 배치 · CLI 가 같은 규칙 · 기존 상태 · 경고 · 배치 결과 시험 | 충족(격리 · 설계자 수용) · 넓은 묶음 §4-3 · 전체 회귀 §4-4 | `test_ac4_*` 6건 · 기존 VIX 관련 시험 |
| AC5 | 운영 반영 뒤 OCI 실제 복구 · PC 같은 경로 확인 | 충족(2026-12-21 08:10 OCI 배치 · 개발자 읽기 전용 확인) | §7-1(계획 = §7 · 설계자 판정 §3 반영) |

## 2. 공통 호출 경로와 실패 재현(PLAN §1 · §2 요약)

| 경로 | 사슬 | 결과가 남는 곳 |
| --- | --- | --- |
| OCI 08:10 배치 | `_benchmark_stage` → `refresh_benchmarks` → `refresh_vix` → `run_vix_ingest` | 배치 로그(`[vix]` 줄 · 실행 끝 JSON `benchmark_refresh.vix`) · 차이 기록 파일 |
| PC 전체 갱신 · VIX 다시 받기 · 전일 보충 | 각 서비스 → `refresh_pc_vix` → `refresh_vix` → `run_vix_ingest` | 서버 로그 · 차이 기록 파일 |
| 수동 CLI | `refresh_market_timeseries.py vix` → `run_vix_ingest` | 표준 출력 · 차이 기록 파일 |

- 재현: 고치기 전 코드에서 같은 사례가 `status=failed` · `exit_code=2` · `error=None` · `[vix] conflict … (e.g. 2026-11-18)` · 0건이었다(OCI 로그와 같은 문구).
- 11/18 을 다시 받는 이유
  - 조회 시작은 '마지막 저장일 다음 날 00:00(로컬)'이다. 한국 시간대에서는 이 시각이 UTC 로 2026-11-18T15:00Z 다.
  - 그래서 자료원이 11/18 행을 함께 돌려준다. OCI · 맥북 모두 한국 시간대다.
  - 조회 범위는 그대로 뒀다(판정 Q3).

## 3. 변경 내용(작업본 · 수정 7 · 새 시험 파일 1)

### 3-1. 코드

| 파일 | 변경 |
| --- | --- |
| `scripts/_market_refresh/vix_ingest.py` | 마지막 저장일 재확인 예외 · 차이 기록 파일(새 날짜 저장 전 `fsync`) · `report` 선택 인자(반환 정수 rc 그대로) · 모든 반환 경로와 DB 쓰기 · 저장 뒤 확인 예외의 `reason` · 쓰기 = `fill_empty_benchmark_dates` 한 곳 · 쓰기 시점 충돌 사유 · 저장 뒤 다시 읽어 이번에 쓴 행 중 맞은 것만 `written` · `written_range` = 그 날짜들의 처음 · 끝 · 한 응답의 같은 날짜 중복 처리 |
| `app/market_benchmark_batch.py` | `refresh_vix` 가 `report` 를 넘기고 결과에 `reason` · `written` · `written_range` · `recheck` 를 더함(예외 경로 포함 · 기존 칸 이름 · 뜻 그대로) · 예외 경로의 `as_of_date` 도 실제 저장된 마지막 날(`_vix_stored_as_of`) |
| `app/market_benchmark_store.py` | `fetch_benchmark_row`(한 날짜의 close · source · created_at 읽기만) · `fill_empty_benchmark_dates`(아래 '쓰기 한 곳') 추가 · upsert SQL 을 모듈 상수 `_UPSERT_SQL` 로 옮김(`upsert_benchmark_prices` 동작 그대로) |
| `app/pc_vix_refresh.py` | 성공 · 실패 로그 끝에 `reason` 등 칸 추가(반환 문구 · 계약 그대로) |
| `.gitignore` | `state/market/vix_recheck_differences.jsonl` 한 줄(판정 §2 · `state/market/` 는 파일별 제외 규칙) |

- **예외 조건(판정 §3)**: 다음 넷을 모두 만족할 때만 예외다. 하나라도 어긋나면 예전처럼 0건 저장 · rc 2 다(`reason=conflict_latest_ineligible` 또는 `conflict_other_date`).
  - 관측일이 이번 실행 시작 때 읽은 마지막 저장일이다.
  - 기존 행 출처가 `FDR_VIX` 다.
  - 기존 값과 새 값이 모두 유한한 양수다.
  - 두 값 차이가 `1e-9` 보다 크다(같으면 예전처럼 건너뜀).
- **예외 조건보다 먼저 도는 기존 규칙(바꾸지 않음)**
  - 새 값이 NaN · 0 · 음수인 행은 비교 전에 버린다.
  - 저장된 종가가 비었거나(NULL) 0 이하인 날은 '빈 날'로 보고 새 값으로 덮는다(rc 0 · 차이 기록 없음 · 출처도 `FDR_VIX` 로 바뀜). 고치기 전 코드도 같다. SQLite 는 NaN 을 NULL 로 저장한다. 그래서 '기존 값 유한한 양수' 조건이 실제로 막는 것은 저장값 inf 다.
- **한 응답에 같은 날짜가 두 번 오면**
  - 값이 같으면(1e-9 안) 하나로 줄인다. 건수 · 구간도 하나로 센다.
  - 값이 다르면 어느 쪽도 고르지 않고 0건 저장 · rc 2 · 차이 기록 없음이다(`reason=duplicate_date_conflict`).
  - 마지막 저장일이 두 값으로 오면 재확인 근거를 덮어써 차이를 놓칠 수 있고, 새 날짜가 두 값으로 오면 저장 뒤 다시 읽기가 어긋난다. 그래서 막았다(§5 지시문 외 변경).
- **쓰기 한 곳 — `fill_empty_benchmark_dates`(검증 r1 F1)**
  - 비교(응답을 받은 뒤 기존 행 읽기)와 쓰기 사이에 다른 실행이 같은 날짜를 저장할 수 있었다. 예전 쓰기(`upsert`)는 그 값 · 적재 시각을 조용히 덮었다.
  - 이제 `BEGIN IMMEDIATE` 로 쓰기 잠금을 먼저 잡고, 날짜마다 지금 값을 다시 읽는다.
    - 행 없음 · 종가 NULL · 0 이하 → 쓴다(예전 '빈 날' 규칙 그대로)
    - 같은 값(1e-9) → 쓰지 않는다. 건수 · 구간에 넣지 않는다(로그 `same_by_other_run=N`).
    - 다른 값 → 이번 묶음은 한 행도 쓰지 않는다(되돌림) · `reason=conflict_at_write` · rc 2
  - 쓸 날짜를 모두 다른 실행이 같은 값으로 먼저 넣었으면 rc 0 · `no_new_rows`(차이가 있었으면 `recheck_differs_no_new_rows`) · `written` 0 이다.
  - 다섯 경로가 모두 이 한 곳을 거친다. 막는 자리가 프로세스 밖(DB 잠금)이라 PC 서버 · OCI 배치 · CLI 가 서로 겹쳐도 같다.

  | VIX 를 쓰는 곳 | 프로세스 | 예전 보호 | 지금 |
  | --- | --- | --- | --- |
  | OCI 08:10 배치 | OCI 배치 | 코드 안 잠금 없음 | 쓰기 잠금 안 재확인 |
  | PC 전체 갱신 · VIX 다시 받기 · 전일 보충 | PC 8000 서버 | 서버 안 스레드 잠금(서로만 막음 · CLI 는 못 막음) | 쓰기 잠금 안 재확인 |
  | 수동 CLI `refresh_market_timeseries.py vix` | 별도 | 없음(기존 CLI 쓰기 잠금은 ETF 후보 자료용 · VIX 아님) | 쓰기 잠금 안 재확인 |
  | CSV 수동 적재 `ingest_krx_timeseries.py benchmark`(VIX 를 이름으로 줄 때만) | 별도 | 자체 사전 비교 후 upsert | 바꾸지 않음 · VIX 수집 경로가 아님(§8) |

- **예외(던짐) 경로**
  - DB 쓰기 예외: `reason=db_write_failed` · 한 트랜잭션이라 0건 · `as_of_date` = 그대로인 마지막 저장일
  - 저장 뒤 다시 읽기 예외: `reason=readback_failed` · `written` 없음 · `as_of_date` = 다시 읽을 수 있으면 지금 실제 마지막 저장일(새 행이 이미 저장됐을 수 있음), 못 읽으면 None
  - 그 밖의 예외(수집기 가져오기 · 조회 전 DB 읽기)는 예전처럼 `error` 만 남고 `reason` 은 없다. `refresh_vix` 자체의 가져오기 실패도 예전처럼 `as_of_date` None 이다.
- **차이 기록(판정 §2)**
  - 위치: `recheck_record_path(db_path)` = DB 와 같은 폴더의 `vix_recheck_differences.jsonl`(운영 = `state/market/`). 시험은 임시 DB 옆에 쓰므로 실운영 기록에 쓰지 않는다.
  - 칸: `kind` · `series` · `date` · `source` · `old_close` · `old_created_at`(DB 의 실제 적재 시각) · `new_close` · `rechecked_at`(응답 직후 UTC · 재수신 시각) · `fetch_start` · `fetch_end` · `max_date`
  - 차이가 있을 때만 쓴다. 새 날짜가 0건이어도 쓴다. 쓸 때마다 한 줄씩 덧붙인다.
  - 못 쓰면 `reason=recheck_record_failed` · rc 2 · 새 날짜 0건이다.
- **사유 값(`reason`)**
  - 성공(rc 0): `appended` · `recheck_differs_appended` · `no_new_rows` · `recheck_differs_no_new_rows` · `up_to_date` · `no_new_weekday` · `no_settled_rows`
  - 실패(rc 2): `conflict_other_date` · `conflict_latest_ineligible` · `conflict_at_write` · `duplicate_date_conflict` · `recheck_record_failed` · `readback_mismatch` · `fetch_failed` · `empty_response` · `no_valid_rows` · `latest_unparseable`
  - 실패(예외): `db_write_failed` · `readback_failed`
  - 새 날짜 0건의 정상 반환(rc 0)은 최신성 충족이 아니다. 최신성은 기존 함수(PC `vix_freshness` · OCI `vix_as_of`)가 실제 마지막 관측일로 판정한다.
- **바꾸지 않은 것**
  - 조회 범위 · 주말 생략 · 미국 마감 전 날짜 제외 · 20초 시간 제한 · PC 잠금
  - OCI 배치 상태 파일 꼴 · 화면 · 문구 · 알림 · 다른 지수 · 수급
  - ML 근거 수집 코드
  - `upsert_benchmark_prices` 의 동작(VIX 는 더 이상 쓰지 않는다 · KOSPI · 미국 지수 등은 그대로)

### 3-2. 기존 시험 2건 기대값 변경 · 시험 공통 가드 1곳

| 시험 | 바꾼 이유 · 내용 |
| --- | --- |
| `tests/test_pc_vix_refresh.py::test_conflict_does_not_overwrite_and_returns_message` | '마지막 저장일(10-09) 값 차이 → 실패'가 이번에 바꾸는 계약이다. 충돌 날짜를 마지막 저장일 앞날(10-08)로 옮겨 '그 밖의 날짜 충돌 → 실패 · 기존 값 그대로'를 계속 지킨다(판정 §4 수용) |
| `tests/test_pc_vix_refresh.py::test_refresh_vix_default_call_is_unchanged` | OCI 호출이 `((db,), {})` 에서 `((db,), {"report": {}})` 로 바뀐다. `max_date` 를 넘기지 않는 점은 그대로 지킨다(PLAN 때 못 센 1건 · §5) |

- `tests/test_vix_cli_and_api.py::test_vix_cli_conflict_does_not_overwrite` 는 기존 출처가 `TEST` 라 새 규칙에서도 실패가 맞다. 바꾸지 않았고 통과한다.
- `tests/conftest.py::_block_live_benchmark_refresh`: 시험이 라이브 시장 DB 에 지수 값을 쓰면 막는 가드다. 저장 계층의 `upsert_benchmark_prices` 에만 걸려 있었고, 같은 가드를 새 쓰기 함수 `fill_empty_benchmark_dates` 에도 건다(VIX 쓰기가 가드 밖으로 빠지지 않게 · 판정 문구와 막는 조건은 그대로). 그 아래 층의 `_live_guard`(라이브 DB 연결 차단)는 원래 두 함수 모두 덮는다.

### 3-3. 새 시험 `tests/test_poc5_12_maint01_vix_recheck.py`(함수 31개 · 36건 · AC1 2 · AC2 4 · AC3 18 · 검증 r1 F1 5 · F2 1 · AC4 6)

- 가짜 수집기는 실측 경계를 흉내 낸다. 시작 전날 ~ 끝 날짜의 행을 돌려준다.
- AC1
  - `test_ac1_latest_difference_keeps_row_records_then_appends`: 행 6칸 보존 · 새 3행 · `created_at` = 실제 적재 시각 · 기록 1줄의 모든 칸 · 출력 줄 · 반환 칸
  - `test_ac1_record_and_rows_survive_recall_and_new_process`: 재호출(11/18 다시 안 봄 · 기록 그대로) · 새 파이썬 프로세스가 디스크에서 같은 행 · 기록을 읽음
- AC2
  - 같은 값이면 기록 파일 없음
  - 같은 차이 + 새 날짜 0건을 두 번: 기록 2줄 · 행 그대로 · `as_of_date` 11/18
  - 복구 뒤 같은 응답 두 번: 중복 0
  - DB 쓰기 실패 → 재시도: 실패 때 0건 · `as_of_date` 11/18 그대로 · 재시도에서 1회만 저장 · 기록 2줄
- AC3
  - 다른 날짜 충돌
  - 다른 출처 2종
  - 새 값 inf · 저장값 inf
  - NaN · 0 · 음수는 기존 거르기로 버림
  - PC 미확정 날짜 제외
  - 조회 예외 · 빈 응답
  - 기록 쓰기 실패: 바꿔 끼운 실패와, 같은 이름 폴더로 만든 실제 쓰기 실패
  - 다시 읽은 값이 다르면 맞은 행만 센다
  - 저장 뒤 다시 읽기 예외: `failed` · `reason=readback_failed` · `written` 없음 · 실제로 저장된 11/23 이 `as_of_date`
  - 한 응답에 같은 날짜 두 값(마지막 저장일 · 새 날짜 2건): 0건 · 기록 없음 · `duplicate_date_conflict`
  - 한 응답에 같은 날짜 같은 값: 하나로 세어 `written` 1
- 검증 r1 F1(겹친 실행 · 다른 실행 B 를 A 의 비교 뒤 · 쓰기 전에 끼워 넣음)
  - B 가 11/19 를 다른 값(23.20)으로 먼저 저장: A 는 `conflict_at_write` · rc 2 · A 의 새 행 0(11/20 · 11/23 도 안 씀) · 11/19 = B 의 값 · 적재 시각 그대로 · `as_of_date` 11/19 · 11/18 행 그대로
  - B 가 같은 값(23.1)으로 먼저 저장: A 는 11/20 · 11/23 만 씀 · `written` 2 · 구간 11/20 ~ 11/23 · 11/19 적재 시각 = B 그대로
  - B 가 새 날짜를 모두 같은 값으로 먼저 저장: A 는 rc 0 · `recheck_differs_no_new_rows` · `written` 0
  - 진짜 SQLite 잠금: B 가 쓰기 잠금을 쥔 채 다른 값을 넣는 중(아직 커밋 전이라 A 의 비교에는 안 보임) → A 는 잠금을 기다리고, B 커밋 뒤 그 값을 보고 `conflict_at_write` · 0행. 5번 연속 실행 모두 통과.
  - 쓰기 함수 단독: 다른 값이 한 날짜라도 있으면 빈 날짜도 0행 · 행 없음 · NULL · 0 은 채움 · 같은 값은 그대로
- 검증 r1 F2: 응답 순서 11/23 · 11/18 · 11/19 · 11/20 → `written_range` · 로그 구간 = 11/19 ~ 11/23
- AC4
  - OCI `_benchmark_stage` record(실행 끝 JSON)에 VIX 칸이 실린다
  - CLI
  - PC 전체 갱신 서비스(진짜 `refresh_pc_vix`)
  - VIX 다시 받기 서비스
  - 전일 보충(`run_prevday_fill`)
  - 다른 날짜 충돌 때 PC 실패 문구가 그대로다

## 4. 시험

### 4-1. 새 시험 · VIX 직접 관련 시험(작업본 · 최종 코드)

- 새 시험: 36 passed
- 직접 관련 8개 파일 = 252 passed
  - 새 시험 · `test_pc_vix_refresh` · `test_vix_cli_and_api` · `test_market_vix_retry` · `test_poc6_29_prevday_fill` · `test_market_benchmark_freshness` · `test_poc3_02d_ops03_kospi` · `test_poc3_02d_ops03_kospi_retry`
- 검사: black · flake8 · py_compile 통과(바뀐 코드 4 · 시험 3 · 컴파일 결과물은 임시 폴더로 · 작업본 `__pycache__` 0)
- 줄 수(KS-10): `vix_ingest.py` 361 · `market_benchmark_batch.py` 345 · `market_benchmark_store.py` 618 · `pc_vix_refresh.py` 121 · `tests/conftest.py` 743 · `test_pc_vix_refresh.py` 655 · 새 시험 884. 모두 상한(백엔드 650 · 시험 1,500) 아래다.
  - `market_benchmark_store.py` 는 근접 구간(600 이상)에 들어갔다(HEAD 537 → 618 · 읽기 함수 1 · 쓰기 함수 1). 같은 책임(지수 시세 저장)이라 이번에는 나누지 않았다(§8).

### 4-2. 변이 24종 · 모두 잡힘(작업본 최종 코드 · 하나씩 · 새 시험 파일 · 복원 = 내용 쓰기 + 시각 · 복원 해시 같음 · 컴파일 파일 0)

| 변이 | 잡은 시험 |
| --- | --- |
| M1 예외를 마지막 저장일 밖으로 | `test_ac3_conflict_on_other_date_fails_without_record` |
| M2 출처 검사 뺌 | `test_ac3_latest_difference_with_other_source_fails[TEST]` |
| M3 기존 값 유한 검사 뺌 | `test_ac3_infinite_stored_value_on_latest_is_not_exempt` |
| M4 새 값 유한 검사 뺌 | `test_ac3_infinite_new_value_on_latest_is_not_exempt` |
| M5 기록 쓰기 실패 무시 | `test_ac3_record_write_failure_writes_no_new_rows` |
| M6 기록 파일 안 씀 | `test_ac1_latest_difference_keeps_row_records_then_appends` |
| M7 저장 건수를 계획 건수로 | `test_ac3_readback_counts_only_matching_rows` |
| M8 0건 사유를 일반 사유로(새 날짜 없음) | `test_ac2_same_difference_without_new_rows_records_each_time_rows_kept` |
| M8b 0건 사유를 일반 사유로(다른 실행이 다 채움) | `test_f1_other_run_filled_every_date_reports_no_new_rows` |
| M9 결과에 기록 칸 안 옮김 | `test_ac1_latest_difference_keeps_row_records_then_appends` |
| M10 차이 비교를 늘 같음으로 | `test_ac1_latest_difference_keeps_row_records_then_appends` |
| M11 DB 쓰기 실패 사유 안 남김 | `test_ac2_db_failure_then_retry_appends_once` |
| M12 기록을 새 날짜 저장 뒤로 | `test_ac2_same_difference_without_new_rows_records_each_time_rows_kept` |
| M13 같은 날짜 다른 값 검사 뺌 | `test_ac3_same_date_twice_with_different_values_writes_nothing[dup0]` |
| M14 같은 날짜 같은 값을 줄이지 않음 | `test_ac3_same_date_twice_with_same_value_counts_once` |
| M15 같은 날짜 같은 값도 실패로 | `test_ac3_same_date_twice_with_different_values_writes_nothing[dup0]` |
| M16 저장 뒤 확인 예외 사유 안 남김 | `test_ac3_readback_exception_after_commit_is_failed_with_own_reason` |
| M17 예외 경로 기준일 안 읽음 | `test_ac2_db_failure_then_retry_appends_once` |
| M18 쓰기 잠금 안 재확인 뺌 | `test_f1_other_run_different_value_after_check_is_kept` |
| M19 충돌이어도 빈 날짜는 씀 | `test_f1_other_run_different_value_after_check_is_kept` |
| M20 같은 값도 다시 씀 | `test_f1_other_run_same_value_is_skipped_and_not_counted` |
| M21 구간을 응답 순서로 | `test_f2_written_range_is_actual_stored_span_for_unsorted_response` |
| M22 쓰기 시점 충돌 사유 안 남김 | `test_f1_other_run_different_value_after_check_is_kept` |
| M23 쓰기 잠금 없이 시작(`BEGIN`) | `test_f1_recheck_runs_inside_the_write_lock` |

### 4-3. 관련 시험 넓은 묶음(77개 파일 · 최종 코드 3,058 passed · 2 skipped · 실패 0)

- 범위: VIX · 시장 갱신 · 전일 보충 · OCI 배치 · 저장 · ML 근거 모듈을 import 하는 시험 파일 전부(grep · 77개).
- 작업본 실행 환경: main 의 git 제외 자료(`state/` 등 6,942개)를 작업본에 APFS 복제로 넣고 돌렸다(POC8-06 과 같은 방법). 끝난 뒤 목록대로 모두 지웠다(남은 제외 파일 0).
- **최종 실행(작업본 최종 코드 · 검증 r1 정정 뒤 · `OMP_NUM_THREADS=1`)**: 3,058 passed · 2 skipped · 20분 41초 · 실행 전후 코드 8개 파일 해시 같음.
- **`OMP_NUM_THREADS=1` 을 쓴 이유 = 맥북 환경의 파이썬 비정상 종료(코드 139 · Segmentation fault)**
  - 설정 없이 다섯 번 돌려 다섯 번 모두 중간에 죽었다. 죽은 곳이 매번 달랐다.
    - main 작업본: 33% 지점
    - 작업본: `test_poc6_02_d20_pooled.py::test_pc_runner_main_paths_ok_input_code_nan_oom`
    - 작업본(그 파일을 뺌): 36% 지점
    - 작업본(출력 가로채기 끔): `test_poc6_06_forward_flow.py::test_bootstrap_one_request_per_ticker_no_retry_and_refuses_second` · 출력에 `OMP: Error #179: Function pthread_mutex_init failed`
  - **고치기 전 코드(HEAD · main)에서도 같은 d20 시험에서 같은 방식으로 죽었다.** 그 시험과 d20 파일은 단독으로 돌리면 통과한다. VIX 코드를 부르지 않는다.
  - 맥 충돌 보고서 5개(`~/Library/Logs/DiagnosticReports/python3.12-2026-12-18-13*.ips`)는 모두 `libomp.dylib` 의 `__kmp_suspend_initialize_thread` 에서 멈췄다. 한 프로세스에 OpenMP 라이브러리가 두 벌(가상환경 패키지 것 · `/opt/homebrew` 것) 올라와 서로 호출하고 있었다.
  - 병렬 스레드를 1개로 묶는 환경 설정만 바꿨고 코드 · 시험 · 패키지는 바꾸지 않았다. 이 설정으로 돌린 세 번(76개 파일 2,941 passed · 77개 파일 3,052 passed · 검증 r1 정정 뒤 77개 파일 3,058 passed)이 모두 끝까지 통과했다.
  - 마감 전 전체 회귀도 같은 설정으로 돌렸다(§4-4).

### 4-4. 최종 코드 전체 백엔드 회귀 1회(검증자 r2 VERIFIED 뒤 · 판정 Q4 · 10,287 passed · 2 skipped · 실패 0)

- 대상: 작업본 최종 코드 · `tests/` 전체 10,289건(POC8-06 마감 회귀 10,253건 + 새 시험 36건)
- 실행: 2026-12-19 01:20:37 ~ 02:32:19 KST · pytest 기준 46분 46초 · rc 0
  - 환경: `OMP_NUM_THREADS=1` · 컴파일 파일 쓰기 끔 · 잠자기 방지
  - 01:42 ~ 02:07 에 맥북이 잠들어 잠시 멈췄다가 깬 뒤 이어서 끝까지 돌았다. 날짜는 바뀌지 않았다.
  - 자료: main 의 git 제외 자료 6,942개를 APFS 복제로 넣고 돌렸다(§4-3 과 같은 방법).
- 결과: 10,222 passed · 67 skipped · 실패 0
- 늘어난 건너뜀 65건 = 화면 스크립트 시험
  - 해당 파일: `test_poc7_04_weekly_decision_browser.py` 64건 · `test_poc7_04_weekly_decision_cite.py` 1건
  - 이유: 작업본에 `frontend/node_modules`(jsdom)가 없어 시험이 스스로 건너뛴다(`node · jsdom(frontend/node_modules) 없음`).
  - 조치: main 의 `frontend/node_modules` 를 작업본에 임시 링크로 걸고 두 파일을 같은 코드 · 같은 자료로 다시 돌렸다 → 128 passed · 0 skipped. 링크는 바로 지웠다.
  - VIX 코드와 무관한 주간 점검 화면 시험이다.
- 합친 결과: **10,287 passed · 2 skipped · 실패 0**
  - 남은 2 skipped: `test_poc6_11_flow.py` 의 LightGBM 실제 실행 시험 2건(시험 조건상 건너뜀 · POC8-06 마감 회귀도 2 skipped)
- 실행 전후 코드 8개 파일 해시가 같다.
- 정리
  - 복제 자료 6,942개를 목록대로 모두 지웠다(남은 제외 파일 0).
  - 시험 안의 하위 프로세스가 만든 컴파일 파일 75개(`__pycache__` 9개 폴더)도 지웠다.

## 5. 범위 · 지시문 외 변경

- 지시문 외 변경 1건: **한 응답의 같은 날짜 중복 처리(§3-1)**
  - 무엇: 같은 날짜가 다른 값으로 두 번 오면 0건 저장 · rc 2(`duplicate_date_conflict`), 같은 값이면 하나로 줄인다.
  - 왜: 개발자 독립 검토(읽기 전용 2관점)가 찾은 두 결함을 막으려면 필요했다.
    - 마지막 저장일이 두 값으로 오면 재확인 근거가 뒤 행으로 덮여, 차이 기록 없이 새 날짜로 넘어간다. 판정 §2 '마지막 날짜를 넘어가기 전 기록'을 깬다.
    - 새 날짜가 두 값으로 오면 이번에 더한 '저장 뒤 다시 읽기'가 어긋나 저장 뒤 실패가 된다. 같은 값 두 번이면 `written` 을 2로 센다. 판정 §3 '반환 건수 = 실제 저장'을 깬다.
  - 예전과 달라지는 점: 고치기 전 코드는 새 날짜의 두 값 중 뒤 값을 저장하고 rc 0 이었다. 이제는 0건 · rc 2 다. 같은 모듈의 `refresh_us_index` 는 같은 날짜가 두 번 오면 값과 상관없이 거절한다(`duplicate_date`). 이번에는 같은 값 중복은 받아들여 그보다 넓게 뒀다.
  - 실제 응답에서 본 적은 없다. 자료원 쪽 날짜 정규화 뒤 중복을 지우는 단계가 없어 가능성만 있다.
- `.gitignore` 한 줄은 판정 §2 '저장소 제외 규칙 활용'에 따른 것이다.
- 기존 시험 2건 변경은 판정 §4 · 설계 §4 '관련 시험' 범위다. 단 PLAN §6 은 1건으로 적었다. OCI 호출 모양을 지키는 시험(§3-2 둘째 줄)은 구현 중에 찾았다.
- 검증 r1 F1 정정으로 PLAN 파일 목록 밖 1곳을 고쳤다: `tests/conftest.py` 의 라이브 DB 쓰기 가드를 새 쓰기 함수에도 건다(§3-2). 저장 모듈의 upsert SQL 을 상수로 옮긴 것은 두 쓰기 함수가 같은 SQL 을 쓰게 하려는 것이다(동작 그대로).
- 예외 경로의 `as_of_date` 를 실제 저장값으로 채운 것은 PLAN §6 AC3 'DB 쓰기 예외 → `as_of_date` 그대로'를 맞춘 것이다(고치기 전 코드는 예외면 None).
- 신규 의존성 · 외부 호출 · DB 표 변경 · 파일 삭제: 없음
  - 외부 호출은 0이다(가짜 수집기 · 임시 DB).
  - main 에 잠깐 만든 새 시험 파일은 작업본으로 옮겼다(§6).

## 6. 운영 노출 기록(맥북 · 승인 전 코드가 운영 서버에 잠깐 올라감)

- 무엇: 처음에는 main 작업본에서 코드를 고쳤다. 맥북 운영 서버 8000 은 `app` · `scripts` 를 감시해 자동으로 다시 읽으므로, 승인 전 코드가 운영 서버에 올라갔다.
- 구간
  - 시작: 13:06:19 KST(첫 수정 파일 시각 · 서버 로그에 '다시 읽기' 기록)
  - 끝: 13:14:35 KST(main 코드를 HEAD 로 되돌림 · 서버 다시 읽기 · 응답 200)
- 영향: 없음
  - 그 사이 시세 갱신 · VIX 다시 받기 · 전일 보충은 한 번도 돌지 않았다. `market_refresh_log` 의 마지막 행이 10:09 KST 이고, 갱신 상태 행의 마지막 시작은 09:16 KST 다.
  - 운영 기록 파일 `state/market/vix_recheck_differences.jsonl` 은 없다.
  - VIX 를 읽는 화면 경로(최신성 판정)는 바뀐 코드가 아니다.
- 조치
  - 코드 7개 파일을 해시와 함께 보관했다.
  - 격리 작업본으로 옮겨 바이트를 대조했다.
  - main 코드 6개 파일은 HEAD 로 되돌렸고, main 에 만든 새 시험 파일은 지웠다(작업본에 같은 파일이 있음).
- 같은 일이 다시 없게, 이후 구현 · 시험 · 변이는 모두 작업본에서 한다.

## 7. AC5 운영 확인 계획(형수님 운영 반영 승인 뒤 · 설계자 RESULT 판정 §3)

- 복구 전 기준값(2026-12-18 09:56 KST 읽기 전용)
  - OCI VIX 3,177행(≤ 11/18) 해시 `31558d45…1f7a0e33`
  - 맥북 ≤ 11/18 3,177행 `33aec42a…f97d71bf`
  - 맥북 ≤ 12/17 3,198행 `a95d8413…248c4d01d`
  - 해시 = `benchmark_name · date · close · source · created_at` 의 `repr` 를 줄로 이은 sha256 · 스크립트 = 개발자 임시 폴더 `vix_hash.py`
- 순서
  1. (완료 2026-12-19) 형수님 운영 반영 승인 → 작업본 코드 바이트 그대로 main 반영(8개 해시 같음 · 8000 12:48 KST 다시 읽기 · 응답 200) → 커밋 · push
     - 승인된 검증판과 같은 바이트이므로 §4-4 전체 회귀를 마감 검사 근거로 썼다(판정 §3 · 다시 돌리지 않음).
  2. (완료 2026-12-19) 형수님 OCI `git pull` → 개발자 읽기 전용 확인: OCI 코드 = 이 유지보수 커밋 · 추적 파일 변경 0 · 08:10 크론 = 매번 새 프로세스(`scripts/run_oci_market_data_batch.py`)
  3. 12/21(월) 08:10 배치 뒤 개발자 읽기 확인
     - 로그의 `[vix]` 줄 · 배치 반환 기록 `benchmark_refresh.vix`(`reason` · `written` · `written_range`)
     - 11/19 이후 저장 날짜 목록 · 건수 · 최종 관측일 · 실제 적재 시각
     - NYSE 달력 세션 대비 남은 빈 날 · 세션이 아닌 날의 행(11/26 등)을 따로 적고 필요 세션 충족 여부 판정
     - 11/18 행(값 · 적재 시각)과 ≤ 11/18 3,177행 해시 대조
     - 실제 응답에 11/18 재수신 차이가 있으면 OCI 기록 파일의 기존 값 · 새 값 · 시각 확인
     - 값이 같아졌거나 11/18 이 다시 오지 않으면 그 정상 경로의 결과를 그대로 기록
     - 필요한 세션이 비면 '운영 복구 미완료'로 기록
     - 늦게 복구된 행의 적재 시각과, 그동안 쌓인 ML 근거 객체는 각각 기존 계약대로 둔다(고치지 않음)
  4. PC: 맥북 기존 경계까지의 행 해시 대조 · 다음 [최신 자료 갱신] 로그의 `reason` · 최신성 상태
  5. 기존 행 보존과 정규 수집 복구가 확인되면 AC5 완료 · 마감 → 2026-12-21 확인 완료(§7-1)
- 2026-12-19 OCI pull 에는 POC8-02 ~ 06 반영분과 이 유지보수가 함께 들어갔다. 실제 복구는 AC5 에서 따로 적는다(§7-1).

### 7-1. AC5 확인 결과(2026-12-21 08:56 ~ 09:00 KST · 개발자 읽기 전용 · OCI · 맥북 쓰기 0)

| 항목 | 결과(실측) |
| --- | --- |
| OCI 코드 · 크론 | 이 유지보수 커밋 · 추적 파일 변경 0 · 평일 08:10 `scripts/run_oci_market_data_batch.py` |
| OCI 배치 로그(12/21 08:10) | `benchmark 갱신: kospi=ok(as_of=2026-12-18) vix=ok(as_of=2026-12-18) -> ok` · `[vix] latest-day recheck differs: series=VIX date=2026-11-18 source=FDR_VIX old=24.690000534057617 (stored 2026-11-18T23:10:29Z) new=24.559999465942383 (rechecked 2026-12-20T23:10:18Z) -- stored row kept` · `[vix] source=FDR_VIX written=22 range=2026-11-19~2026-12-18 latest=2026-12-18 same_by_other_run=0 reason=recheck_differs_appended` |
| 배치 반환 `benchmark_refresh.vix` | `status` ok · `as_of_date` 2026-12-18 · `exit_code` 0 · `reason` `recheck_differs_appended` · `written` 22 · `written_range` 2026-11-19 ~ 2026-12-18 · `recheck`(11/18 · 기존 24.690000534057617 · 새 24.559999465942383 · `differs` true) |
| OCI 차이 기록 파일 | `state/market/vix_recheck_differences.jsonl` 1줄(12/21 08:10 생성) = 11/18 · `FDR_VIX` · 기존 24.690000534057617(적재 2026-11-18T23:10:29Z) · 새 24.559999465942383(재확인 2026-12-20T23:10:18Z) · 조회 11/19 ~ 12/21 |
| OCI 11/18 행 | 24.690000534057617 · `FDR_VIX` · 2026-11-18T23:10:29Z 그대로 |
| OCI ≤ 11/18 3,177행 해시 | `31558d45…1f7a0e33` = 복구 전 기준값(같음) |
| OCI 11/19 이후 | 22행 · 11/19 ~ 12/18 · 출처 `FDR_VIX` · 적재 시각 모두 2026-12-20T23:10:18Z(= 12/21 08:10 KST) · VIX 전체 3,199행 |
| NYSE 세션 대비 | 11/19 ~ 12/18 평일 22일 중 세션 21일(11/26 추수감사절 휴장) · 21일 모두 있음 · 빈 세션 0 · 최종 관측일 12/18(금) = 확인 시각 기준 마지막 세션 |
| 세션이 아닌 날의 행 | 11/26 = 26.799999237060547 · 맥북에도 같은 값으로 있음(맥북 적재 2026-11-27) · 자료처가 준 행이라 기존 계약대로 둔다(필요 세션 판정에 넣지 않음) |
| OCI · 맥북 새 구간 대조 | 11/19 ~ 12/18 22행(날짜 · 종가 · 출처) 같음(두 곳 해시 같음) |
| 맥북(PC) | ≤ 11/18 3,177행 `33aec42a…f97d71bf` · ≤ 12/17 3,198행 `a95d8413…248c4d01d` = 복구 전 기준값(같음) · 12/18 행 적재 2026-12-19T04:00:21Z(새 코드 반영 12:48 KST 뒤) · 서버 로그 `[vix] source=FDR_VIX written=1 range=2026-12-18~2026-12-18 latest=2026-12-18 same_by_other_run=0 reason=appended` · 다음 갱신 `[vix] no new weekday through 2026-12-19 -- latest=2026-12-18` · 맥북 차이 기록 파일 없음(차이 없었음) · VIX 3,199행 · 최신 12/18 |
| 늦게 복구된 행 · ML 근거 | 22행의 적재 시각(12/20T23:10:18Z)과 멈춘 동안 쌓인 ML 근거 객체는 기존 계약대로 둔다(고치지 않음) |

- **판정: AC5 충족.** 기존 행이 보존됐고(11/18 행 · ≤ 11/18 해시 같음), 정규 08:10 배치에서 수집이 이어졌다(필요 세션 21일 모두 · 맥북과 같은 값). 11/18 재수신 차이는 기록 파일 한 줄로 남았다.

## 8. 알려진 한계

- PC 의 건수 · 구간 · 사유는 서버 로그(`/private/tmp/krx_backend.log`)에만 남는다. 맥북을 다시 켜면 지워진다. 차이 근거 자체는 기록 파일에 남는다(판정 §2).
- 차이 기록은 같은 차이가 반복되면 실행마다 한 줄씩 쌓인다.
  - 쌓이는 경우: 차이가 있는데 마지막 저장일이 앞으로 가지 못한 실행이다. 새 날짜가 없을 때와, 새 날짜가 있어도 DB 쓰기 실패 · 다시 읽기 어긋남 · 다시 읽기 예외로 끝난 때다.
  - 새 날짜가 저장되면 다음 조회는 그 날을 다시 보지 않으므로 더 쌓이지 않는다.
  - PC 에서 DB 잠금 같은 쓰기 실패가 계속되면 갱신 한 번에 한 줄씩 늘어난다.
- OCI 의 ML 근거 수집은 이 기록 파일을 담지 않는다(설계 범위 밖 · ML 코드 변경 없음). 근거 객체의 VIX 행 시각은 'DB 마지막 쓰기 시각' 계약대로 복구 시각으로 담긴다.
- 휴장일 행(맥북 11/26)의 뜻 · 정합성은 이번에 정하지 않았다(판정 §3 · BACKLOG 후보 'VIX 관측일 · 휴장일 정합성').
- 11/18 값이 왜 바뀌었는지는 외부 공식 자료로 확인하지 않았다(설계 §1).
- CSV 수동 적재(`scripts/ingest_krx_timeseries.py benchmark`)는 아무 지수 이름이나 받아 upsert 로 쓴다. VIX 를 이름으로 주면 자체 사전 비교 뒤 쓰므로 F1 과 같은 겹침 창이 남는다. VIX 수집 경로가 아니고 정기 실행도 없어 이번 설계 범위 밖으로 두었다.
- `app/market_benchmark_store.py` 618줄 · KS-10 근접 구간이다. 다음에 이 파일에 책임을 더하면 쓰기 함수 묶음을 나누는 것부터 검토해야 한다.

## 9. 검증자에게

- 검증 대상은 작업본 `/Users/hyungsookim/projects/wt_poc5_12_maint01` 이었다(커밋 없음 · 8개 파일 stage = 작업 트리 · 그때 main 에는 문서만). 운영 반영 뒤 작업본은 지웠고, 같은 바이트가 main 반영 커밋에 있다.
- 특히 볼 곳
  - 예외 조건 네 개와 그 순서(충돌 검사 → 기록 → 저장)
  - 기록 실패 때 0건인지
  - `written` 이 다시 읽은 값 기준인지
  - 기존 시험 2건 기대값 변경이 계약 변경과 맞는지
  - F1: `fill_empty_benchmark_dates` 의 `BEGIN IMMEDIATE` · 날짜별 다시 읽기 · 충돌이면 되돌림(부분 쓰기 0) · 같은 값 건너뜀 · 위 '쓰기 한 곳' 표의 경로 전수
  - F2: `written_range` = 이번에 저장한 날짜의 최솟값 · 최댓값
- 기록 파일은 OCI 에도 생긴다. 공통 함수라서이고, 판정 §2 의 'OCI 는 기존 배치 로그 · 반환 기록 재사용'과 함께 쓴다. 판정 문장이 PC 만 말하는지 해석이 갈릴 수 있어 사용자 확인 항목에도 올렸다.
- 같은 날짜 중복 거절(§5)은 지시문 외 변경이다. 예전 동작(새 날짜 두 값 → 뒤 값 저장 · rc 0)을 바꾼다.
- 예외 경로 중 `reason` 이 없는 곳: 수집기 가져오기 실패 · 조회 전 DB 읽기 실패 · `refresh_vix` 의 가져오기 실패(이것만 `as_of_date` 도 None). 예전 그대로 뒀다.
- 저장된 종가가 NULL · 0 이하인 날은 예전처럼 새 값으로 덮인다(§3-1). 예외 조건과 별개의 기존 규칙이다.

## 10. 사용자 확인이 필요한 항목

- OCI `git pull`: 형수님이 2026-12-19 에 했다(POC8-02 ~ 06 반영분 포함). 12/21(월) 08:10 배치에서 VIX 가 이어서 채워진 것을 AC5 로 확인했다(§7-1).
- 마감 커밋 · push(이 결과서 · STATE · PROGRAM_TRUTH)는 사용자 승인(2026-12-21)으로 했다.
- 아래 세 항목은 설계자 RESULT 판정 §2 에서 수용됐다(형수님께 알림).
  - 차이 기록 파일이 OCI 에도 생긴다(공통 함수 · 차이가 있을 때만 한 줄 · git 제외).
  - 같은 날짜가 다른 값으로 두 번 오면 VIX 갱신이 0건 실패가 된다(§5 · 지시문 외 변경 · 실제로 본 적 없음).
  - §6 승인 전 운영 노출(13:06 ~ 13:14 · 영향 없음)은 처리를 수용하고 절차 위반 기록은 남긴다.

## 11. 설계자 RESULT 판정 요약(2026-12-19 · 원문 = 위 보관 경로)

- **RESULT PASS · 코드 수용(AC1 ~ AC4) · 사용자 운영 반영 승인 대기 · AC5 운영 확인 미실시**
- 수용한 수치: 새 시험 36 · 직접 관련 252 · 넓은 관련 3,058 · 변이 24종 · 전체 회귀 10,287 passed · 2 skipped · 실패 0(첫 실행 10,222 · 67 skipped + 화면 스크립트 두 파일 128건 재확인 · 코드 8개 해시 같음)
- `OMP_NUM_THREADS=1` 회귀는 시험 환경 운용 조치로 수용한다. OpenMP 충돌의 원인을 없앤 것으로 기록하지 않는다. 절전 뒤 이어서 끝난 실행도 수용한다.
- 알려진 한계로 수용: 기존 결측 · 0 이하 종가를 빈 날로 채우는 기존 계약 · 수집 전 예외의 기존 `error` 경로 · 저장 뒤 다시 읽기 실패 때 실패 사유와 확인 가능한 저장 기준일을 그대로 기록
- 후속 검토 대상: `market_benchmark_store.py` 618줄(KS-10 근접 · 다음 수정 때 구조 분리 검토) · CSV 수동 적재 경로는 이번 동시 쓰기 보완 범위와 따로 기록
