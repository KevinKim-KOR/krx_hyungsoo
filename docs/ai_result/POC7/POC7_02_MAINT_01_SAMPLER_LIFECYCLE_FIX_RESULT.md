# POC7-02-MAINT-01 로컬 요약 실행기 Sampler 종료 처리 보완 · 개발 결과서

2026-12-10 ~ 12-11(KST) · **구현 → 검증자 r1 REJECTED(F1 표본 시작 중 Ctrl+C · F2 멈추는 중 두 번째 Ctrl+C) → 개발자 r1 정정(§9 · 경계 다시 정의) → 검증자 r2 REJECTED(F3 합성 점검 모델 호출 직전 Ctrl+C 한 번에 요청이 나감 · F1 · F2 해결 확인) → 개발자 r2 정정(§10) → 검증자 r3 VERIFIED(2026-12-11) → 설계자 RESULT PASS(2026-12-11 · §9-3 수용) → 마감 전체 회귀 1회 9,795 passed · 2 skipped · 실패 0(2026-12-11) → 사용자 커밋 · push 승인 · 종료(2026-12-11) — Sampler 누수 고침(시험 확인) · 잠금 실패 인과는 미확정(이번 작업이 확인하지 않음)**

- 설계(원문 보관): `docs/ai_design/POC7/POC7_02_MAINT_01_SAMPLER_LIFECYCLE_FIX_DESIGN_V1_2026-12-10.md`(sha256 `86a8f732…6f52` · 받은 파일과 같은 바이트)
- 설계자 RESULT 판정(원문 보관): `docs/ai_design/POC7/POC7_02_MAINT_01_SAMPLER_LIFECYCLE_FIX_RESULT_DECISION_2026-12-11.md`(sha256 `eba17e71…c5ea` · 받은 파일과 같은 바이트) = RESULT PASS · 검증자 r3 VERIFIED 수용 · Sampler 결함 정정 · 잠금 실패 인과 미확정 · §9-3 수용 · 추가 코드 변경 · Windows 실측 없음 · 마감 전체 회귀 1회 뒤 사용자 승인
- 관련 결정: POC7-02 종료 판정 `docs/ai_design/POC7/POC7_02_WEEKLY_REVIEW_LOCAL_AI_SUMMARY_RESULT_DECISION_2026-11-24.md` · POC8-01 전향 도구 RESULT 판정 `docs/ai_design/POC8/POC8_01_FORWARD_OBSERVATION_RESULT_DECISION_2026-12-10.md`
- 범위
  - 이전 연구 도구(POC7-02 Windows 실행기)의 종료 결함만 고친다. 연구 결과 · 판정은 다시 평가하지 않는다.
  - 운영 경로 · 화면 · 3000 · 8000 · 시세 DB · OCI · Telegram 은 건드리지 않는다. 실제 Windows GPU 추론은 다시 하지 않는다.
  - 공통 잠금(`candidate_compare.flow.run_lock`)은 바꾸지 않는다.

## 0. 결론과 수용 기준

| 항목 | 상태 | 근거 |
| --- | --- | --- |
| **Sampler 누수(결함 정정)** | **고침 · 시험 확인** | 두 재현 경로와 검증자 r1 F1 · F2(표본 시작 중 · 멈추는 중 실제 Ctrl+C 신호)에서 실행이 끝나면 표본 스레드 0 · 2.5초 동안 `nvidia-smi` 자식 추가 0(§4-1 · §9). POC7-02 시험 전체 뒤 남은 Sampler = 수정 전 2개 → 수정 뒤 0개(§5) |
| **잠금 실패 인과** | **미확정** | 이번 작업은 원인을 확인하는 작업이 아니다. 누수가 사라졌다는 사실도, 앞으로 전체 회귀가 통과해도 인과를 확정하지 않는다(설계 §3 AC4) |
| AC1 결함 정정 | 충족(검증자 r3 VERIFIED) | §4-1 · 수정 전 코드로 되돌리면 두 재현 경로 시험이, r1 코드로 되돌리면 F1 · F2 시험이 실패(§4-2) · 시험 정리 훅 없음 |
| AC2 기존 실행 계약 유지 | 충족(검증자 r3 VERIFIED · 합성 점검 Ctrl+C 시점 변화는 설계자 RESULT 판정 §2 에서 수용 · §9-3) | 결과 상태 · 시작 표지 · 받은 원문 · 본 호출 횟수 · 같은 묶음/새 묶음 규칙 · 원래 예외 · 종료 대기 · 합성 점검 호출 중 Ctrl+C 는 지금처럼 바로 끊음 · 호출 직전(모델 호출 줄 전 모든 줄) Ctrl+C 도 요청 0(검증자 r2 F3 · §10)(§4-1 · §4-3 · §3-2 · §9 · §10) |
| AC3 시험 | 충족 | 전용 시험 15건 · 변이 15종 중 14 잡힘(N6 는 결과가 같은 변이 · §4-2) · POC7-02 시험 435건 · 잠금 관련 시험 301건(한 세션 751 passed) · 전후 측정 · 구문 · KS-10(§4 · §5 · §7) · Windows GPU 실행 없음 |
| AC4 판정 분리 | 충족(설계자 RESULT 판정 · 마감 전체 회귀 1회 결과 기록) | §6 |

## 1. 직접 호출 경로 · 변경 예정 범위(수정 전 기록 · 설계 §5)

### 1-1. 호출 경로(현재 코드 · 읽어서 확인)

- `runner_win.main` → `execute` → `generate` 를 두 번 부른다.
  - 합성 점검: `generate(ol, inp, inp["trial"], tools, trial)` — Ctrl+C 를 미루지 않는다(`deferred=None`).
  - 본 요약: `generate(ol, inp, inp["main"], tools, main, raw=raw, deferred=(hits, old))` — 부르는 쪽이 시작 표지 전에 Ctrl+C 를 미뤄 두고, `execute` 의 `try/finally` 가 다시 푼다.
- `generate` 안 순서
  1. `smp = io.Sampler(tools["smi"])` → `_diag(rec, "gpu_sampler", smp.start)`(시작 실패는 기록만).
  2. `try:` 본 호출 `ol.chat(...)` — `except Exception` 만 받는다.
  3. 받은 원문 쓰기(`write_x` · `OSError` 만 받음).
  4. `rec["gpu_samples"] = _diag(rec, "gpu_samples", smp.finish)` → `_received`(받은 값 · `wall_s` · `ended_at`).
  5. `finally: _restore_sigint(old)` → 미룬 Ctrl+C 가 있으면 `KeyboardInterrupt`.
- 부르는 쪽 처리: `main` 이 `KeyboardInterrupt` 를 `INTERRUPTED` 로, `Exception` 을 `RUNNER_ERROR` 로 결과에 남긴 뒤 결과 파일을 쓰고, 중단이면 다시 올린다.
- Sampler 종료 계약(`ollama_io.Sampler` · 바꾸지 않음): 데몬 스레드 · 1초마다 `gpu_sample`(`nvidia-smi` 자식 · 시간 제한 5초) · `finish()` = `halt.set()` → `join(timeout=10)` → 표본 반환.
- Sampler 를 만드는 곳은 `generate` 한 곳뿐이다(`grep "Sampler("` 실측).

### 1-2. 결함 경로

- 4번 `smp.finish()` 가 `finally` 밖에 있다. 아래 경우 이 줄에 닿지 않아 스레드가 남고, 세션 끝까지 1초마다 `nvidia-smi` 자식을 띄운다.
  - 본 호출 중 `KeyboardInterrupt`(`BaseException` · `except Exception` 이 받지 않음). 시험 재현 = 합성 점검 호출 중(`states.py::test_no_new_bundle_after_interrupt_before_main`) · 본 호출 중(`recovery.py::test_f1_interrupt_during_main_call`).
  - 원문 쓰기 · `_received` 에서 난 `OSError` 아닌 예외.
  - 1번 `smp.start` 가 끝난 뒤 `try:` 에 들어가기 전의 중단(합성 점검은 Ctrl+C 를 미루지 않는다).

### 1-3. 변경 예정 범위

- `app/review_summary/runner_win.py` 의 `generate` 한 함수
  - Sampler 시작을 바깥 `try` 안으로 옮긴다(`hits, old` 는 그 앞에서 정한다 · 시작 → `t0` 순서는 그대로).
  - `finally` 에서 **위 4번 `finish` 를 건너뛴 경우에만**(스레드가 살아 있고 `halt` 가 아직 안 걸림) `_diag(rec, "gpu_samples", smp.finish)` 를 부른다.
    - 표본은 기록에 넣지 않는다(중단 · 예외 결과 기록 모양 그대로).
    - `finish` 실패는 `_diag` 가 진단으로만 남긴다 — 원래 중단 · 예외를 바꾸지 않는다.
    - 표본을 멈춘 **뒤에** Ctrl+C 를 푼다(안쪽 `try/finally` · 멈추는 사이 눌러도 본 요약 쪽은 미뤄져 원래 예외가 그대로).
  - 정상 경로는 그대로다: 원문 쓰기 → `finish` 한 번 → `_received`(`wall_s` · `ended_at` 계산 위치 같음). 이미 멈췄으면 다시 기다리지 않는다(종료 대기 최대 = Sampler 자체 `join(timeout=10)` 한 번).
- 시험: 수정 전 계획은 `tests/test_poc7_02_review_summary_boundaries.py` 의 Sampler 시험 옆에 더하기(새 시험 파일 없음)였다. r1 정정에서 그 파일이 KS-10 기준(1,500줄)을 넘게 되어 이 작업 전용 시험 파일 `tests/test_poc7_02_maint_01_sampler_lifecycle.py` 로 옮겼다(경계 시험 파일은 HEAD 그대로 · §3-3).
- 바꾸지 않는 것: `ollama_io.Sampler` · 공통 잠금 · 묶음 · 병합 코드 · 기존 시험 · POC7-02 공식 실행 · 회수 기록 · 과거 묶음.
- 묶음 영향: 이 뒤로 새로 만드는 묶음의 `run_summary.py` 가 고친 코드다. 과거 묶음 · 병합 기록은 그대로다. 과거 묶음을 다시 병합하면 정보 칸 `repo_code_same_as_bundle` 이 false 가 된다(`merge.py` · 막는 조건 아님 · 판정 영향 없음).

## 2. 조사 보고 원문(2026-12-10 15:24 ~ 15:54 KST · 설계자에게 넘긴 본문 그대로)

> 대상: 설계자
>
> **반복되는 잠금 시험 실패 — 읽기 전용 원인 조사 결과(2026-12-10 15:24 ~ 15:54 KST · 30분)**
>
> **1. 증상(지금까지 6번)**
> - 증상은 모두 같습니다. 2026-12-05 ~ 12-10 마감 회귀에서 POC7-03 · POC7-10 · POC7-18 시험이 `candidate_compare.flow.run_lock` 의 '다른 실행이 진행 중'(Errno 35)으로 멈췄고, 매번 그 시험 하나만 실패했습니다. 따로 다시 돌리면 통과했습니다.
> - 이번 실패 지점: 한 시험 안에서 `FL.lock` 이 잠금을 잡았다 놓은 직후, `FL.run` 이 같은 잠금 파일을 다시 잡으려다 막혔습니다.
> - 두 함수 모두 `with` 블록 안에서 동기로 잠금을 잡고 놓습니다. 그래서 그 순간 다른 무언가가 같은 잠금을 쥐고 있었다는 뜻입니다.
>
> **2. 확인된 사실: 시험 환경 결함 1건**
> - POC7-02 시험 2건이 GPU 표본 스레드(`app/review_summary/ollama_io.Sampler`)를 멈추지 않고 남깁니다.
>   - `test_poc7_02_review_summary_recovery.py::test_f1_interrupt_during_main_call`
>   - `test_poc7_02_review_summary_states.py::test_no_new_bundle_after_interrupt_before_main`
> - 남은 스레드는 시험 세션이 끝날 때까지 1초마다 가짜 `nvidia-smi` 를 자식 프로세스로 띄웁니다.
> - 원인은 `runner_win.py` 에서 `smp.finish()` 가 `finally` 밖에 있는 것입니다. 본 호출 중 `KeyboardInterrupt` 가 나면 이 줄에 닿지 않습니다.
> - 확인 방법: 저장소 밖 관찰 장치로 POC7-02 시험 435건을 돌렸고, 끝날 때 살아 있는 스레드는 정확히 이 Sampler 2개였습니다.
> - POC7-19 때 관찰한 "POC7-03 시험 시작 때 시작 함수 이름 없는 데몬 스레드 2개"와 같은 모습입니다.
> - 실패한 잠금 시험은 모두 실행 순서상 POC7-02 뒤에 돕니다.
>
> **3. 유력 가설과 근거(인과는 미확정)**
> - 가설: 다른 스레드가 자식 프로세스를 띄우는 순간, 자식이 잠금 파일 핸들의 사본을 잠깐 쥡니다. 그 사이에 잠금을 놓고 곧바로 다시 잡으면 막힙니다.
> - tmp 폴더에서 저장소 `run_lock` 을 그대로 써서 확인한 결과입니다.
>
> | 실험 | 결과 |
> | --- | --- |
> | 1GB 프로세스 · 잠금을 쥔 동안 다른 스레드가 자식 생성 · 놓은 직후 다시 잡기 | 200회 중 2회 막힘 · 최대 0.18ms |
> | Sampler 와 같은 빈도(2개 · 1초마다) · 잡고 놓기 반복 | 약 1만 1천 번 중 1회 같은 문구 · 배경 스레드 없는 통제는 0회 |
> | 작은 프로세스 · 같은 조건 | 0회 |
> | 실제 POC7-18 잠금 시험 58건 · 배경 자식 생성 잡음 약 750회 × 2번 | 0회 |
>
> - 체계가 실제로 있다는 것은 확인했습니다. 다만 막히는 시간이 1ms 미만으로 아주 짧습니다.
> - 실제 시험에서 잡음을 키워도 재현되지 않았습니다. 그래서 "회귀 한 번에 1건 정도"라는 관측 빈도를 이 가설만으로 다 설명하지는 못합니다.
> - 회귀 뒤 남은 자식 프로세스(멈춘 자식)는 없었습니다.
>
> **4. 판정 표 기준 분류**
> - 시험 환경 결함(Sampler 누수): 확인됨. 고친다면 범위는 두 가지 중 하나입니다.
>   - `runner_win.py` 의 `finish` 를 `finally` 안으로 옮기기. 운영 밖 연구 코드 한 줄입니다.
>   - 시험 정리 단계에서 남은 Sampler 를 멈추기.
> - 잠금 실패와 이 누수의 인과: 가설은 유력하지만 확인하지 못했습니다.
> - 공통 잠금 로직은 설계대로("기다리지 않음") 동작했고, 결함은 찾지 못했습니다.
> - 건너뜀 2건(LightGBM 시험)은 그대로 둡니다.
>
> **5. 하지 않은 것**
> - 저장소 코드 수정, 전체 회귀 반복, 잠금 재설계는 하지 않았습니다.
> - 실제 실행(Windows 실행기)에서 이 누수가 미치는 영향은 확인하지 않았습니다.

- 설계자 판정(설계 §1 · §2): 누수는 고칠 결함 · 잠금 실패와의 인과는 미확정 · 위 4번의 두 안 중 실행 코드 `finally` 안을 수용하고 시험 정리 훅 안은 기각.

## 3. 변경 내용

### 3-1. 코드(`app/review_summary/runner_win.py` · `_trial_sigint` 새 함수 + `generate` 한 함수 · 그 밖 코드 변경 0 · 검증자 r1 · r2 정정 포함 최종)

```diff
diff --git a/app/review_summary/runner_win.py b/app/review_summary/runner_win.py
index 8394b294..158d293c 100644
--- a/app/review_summary/runner_win.py
+++ b/app/review_summary/runner_win.py
@@ -107,6 +107,23 @@ def _restore_sigint(old: Any) -> None:
         signal.signal(signal.SIGINT, old)


+def _trial_sigint(hits: list[int], live: dict[str, bool]) -> Any:
+    """합성 점검 — Ctrl+C 는 모델 호출 중에만 지금처럼 바로 끊고(한 번), 표본 시작 · 기록 · 멈춤 사이에는 미뤘다가
+    정리 뒤에 멈춘다(시작 · 멈춤이 끊겨 표본 스레드가 남지 않게 · POC7-02-MAINT-01 r1)."""
+
+    def on_int(*_: Any) -> None:
+        # 끊는 것은 한 번 — 그 뒤 Ctrl+C 는 정리를 마친 뒤로
+        if live.pop("call", False):
+            raise KeyboardInterrupt
+        hits.append(1)
+
+    try:
+        return signal.signal(signal.SIGINT, on_int)
+    # 주 스레드가 아니면 Ctrl+C 가 이 스레드를 끊지 않는다
+    except (ValueError, OSError):
+        return None
+
+
 def _diag(rec: dict[str, Any], name: str, fn: Any) -> Any:
     """진단 하나 — 실패해도(중단 제외) 기록만 하고 계속한다(받은 원문을 잃지 않게 · 검증자 r1 F1)."""
     try:
@@ -136,12 +153,19 @@ def generate(
     )
     start = io.log_size(tools["log"])
     smp = io.Sampler(tools["smi"])
-    _diag(rec, "gpu_sampler", smp.start)  # 표본을 못 떠도 본 호출은 한다(기록만)
-    t0 = time.monotonic()
     got: dict[str, Any] = {}
+    live: dict[str, bool] = {}  # 합성 점검 모델 호출 중(이때만 Ctrl+C 로 바로 끊음)
     hits, old = deferred if deferred is not None else ([], None)
+    if deferred is None:  # 본 요약은 부르는 쪽이 이미 다 미뤘다
+        old = _trial_sigint(hits, live)
     try:
+        _diag(rec, "gpu_sampler", smp.start)  # 표본을 못 떠도 본 호출은 한다(기록만)
+        t0 = time.monotonic()
         try:
+            # 합성 점검 — 호출 중 표시 먼저(이 뒤 Ctrl+C 는 바로 끊음) · 그 전에 미룬 Ctrl+C 면 부르지 않음(r2 F3)
+            live["call"] = deferred is None
+            if hits and deferred is None:
+                raise KeyboardInterrupt
             r = ol.chat(
                 {
                     "model": model,
@@ -156,6 +180,8 @@ def generate(
         # 끊긴 응답(IncompleteRead 등)도 기술 실패로 남긴다(진단 보존)
         except Exception as e:  # noqa: BLE001
             got = {"call_error": io.describe(e)}
+        finally:
+            live.pop("call", None)
         if raw is not None:  # 다른 무엇보다 먼저 — 받은 원문을 디스크에(검증자 r1 F1)
             body = {"run_id": raw["run_id"], "received_at": now(), **got}
             try:
@@ -165,7 +191,16 @@ def generate(
         rec["gpu_samples"] = _diag(rec, "gpu_samples", smp.finish)
         _received(rec, got, t0)
     finally:
-        _restore_sigint(old)
+        # 중단 · 예외로 위 finish 를 건너뛰었을 때만 — 정지 신호부터(아직 시작 중인 스레드도 첫 확인에서
+        # 멈춤) · 살아 있으면 기다린다. 표본은 기록하지 않고 실패는 진단만 · 그사이 Ctrl+C 는 미뤄 둔 채라
+        # 원래 중단 · 예외가 그대로다 · 다 멈춘 뒤에 Ctrl+C 처리를 되돌린다(POC7-02-MAINT-01)
+        try:
+            if not smp.halt.is_set():
+                smp.halt.set()
+                if smp.is_alive():
+                    _diag(rec, "gpu_samples", smp.finish)
+        finally:
+            _restore_sigint(old)
     # 기다리는 동안 누른 Ctrl+C — 원문 · 받은 값을 다 쓴 뒤에 멈춘다(진단은 건너뜀)
     if hits:
         raise KeyboardInterrupt
```

- 줄 수 584 → 619(`wc -l` 실측 · r2 정정은 줄 수 변화 없음). sha256 수정 전(HEAD) `31be9148…e673` → 최종 `c4f16692…fcd1`(r1 제출본 `89a0bc04…58dd` · r2 제출본 `3e56c157…3477`).
- `ollama_io.Sampler` 의 종료 계약(`halt` · `join(timeout=10)` · 표본 반환)은 바꾸지 않았다.

### 3-2. 경로별 동작(수정 전 → 수정 뒤)

| 경로 | 수정 전 | 수정 뒤 |
| --- | --- | --- |
| 정상(받은 원문 쓰기 → 진단 계속) | `finish` 1회 · 표본 기록 · `wall_s` · `ended_at` | 같음(`finally` 조건 = `halt` 이미 걸림 → 다시 부르지 않음 · `join` 시간 초과로 살아 있어도 다시 기다리지 않음) · 합성 점검은 이 사이 Ctrl+C 를 미뤘다가 끝에서 중단(§9) |
| 미룬 Ctrl+C(본 요약 · 응답 받은 뒤 멈춤) | `finish` 1회 뒤 중단 | 같음 |
| 본 호출 중 `KeyboardInterrupt`(합성 점검 · 본 요약) | `finish` 안 함 → 스레드 남음 | `finally` 에서 정지 신호 → `finish`(표본 기록 안 함) → 원래 중단 그대로 · 합성 점검 호출 중 실제 Ctrl+C 는 지금처럼 바로 끊음 |
| 원문 쓰기 · `_received` 의 `OSError` 아닌 예외 | `finish` 안 함 → 스레드 남음 | `finally` 에서 `finish` → 원래 예외 그대로(`RUNNER_ERROR` · 같은 문구) |
| 표본 시작 직후 · `try` 앞 중단(합성 점검) | 스레드 남음 | 시작이 `try` 안 → `finally` 에서 멈춤 |
| 표본 시작 중(스레드를 만든 뒤 준비 신호 전) 실제 Ctrl+C(합성 점검 · 검증자 r1 F1) | 스레드 남음 | 미룸 → 시작 마침 → 모델 부르기 전 중단 → 멈춤(§9) |
| 표본 시작 뒤 · 모델 호출 직전 실제 Ctrl+C(합성 점검 · 검증자 r2 F3) | 바로 중단 · 스레드 남음 | 호출 중 표시를 켜기 전이면 미룸 → 표시 켠 뒤 검사에서 중단 · 켠 뒤면 바로 중단 → 둘 다 모델 요청 0 → 멈춤(§10) |
| 멈추는 중 · 정지 신호 전 실제 Ctrl+C(합성 점검 · 검증자 r1 F2) | 스레드 남음 | 미룸 → 멈춤 마침 → 원래 중단 · 예외 그대로(§9) |
| 표본 시작 실패 | 진단 `gpu_sampler` 기록 | 같음(정지 신호만 걸고 살아 있지 않으니 기다리지 않음 · 기록 더하지 않음) |
| 중단 · 예외 뒤 멈춤 실패 | (해당 없음) | `_diag` 가 진단 `gpu_samples` 로만 남김 · 원래 중단 · 예외 그대로 |

- 받은 원문은 지금처럼 `finish` 보다 먼저 쓴다(`finally` 는 그 뒤). 이미 받은 원문을 늦추거나 잃지 않는다.
- 종료 대기: 정상 경로는 지금과 같다(한 번 부를 때 최대 `join(timeout=10)` 한 번). 중단 · 예외 경로에는 표본 멈춤 대기가 새로 생긴다 — 같은 `finish()` 의 상한(10초) 안이고, 보통은 진행 중인 `nvidia-smi` 한 번(시간 제한 5초) 이내다. 설계 §2 가 승인한 '`finish()` 를 중단 · 예외 때도 수행'의 결과다.

### 3-3. 시험(`tests/test_poc7_02_maint_01_sampler_lifecycle.py` · 이 작업 전용 focused 시험 파일)

- r1 에서는 `tests/test_poc7_02_review_summary_boundaries.py` 에 더했으나, 검증자 r1 정정 시험까지 더하면 그 파일이 1,518줄이 되어 KS-10 트리거 1(시험 파일 1,500줄 초과 + 여러 Step 시험 섞임)에 걸린다. 그래서 이 작업의 시험 전체를 새 파일로 옮기고 경계 시험 파일은 HEAD 그대로 되돌렸다(최종 변경 0).
- 기존 POC7-02 시험은 고치지 않았다. 준비물(가짜 Ollama · 도구 · 묶음)은 POC7-02 흐름 · 회복 시험에서 가져다 쓴다.
- 시험 정리 훅(teardown · fixture 정리 · conftest)으로 스레드를 멈추지 않는다. 시험은 실행이 끝난 뒤 남은 스레드를 **세기만** 한다.

## 4. 시험

### 4-1. focused 시험 15건(`tests/test_poc7_02_maint_01_sampler_lifecycle.py` · 통과)

| 시험 | 경우 | 확인 |
| --- | --- | --- |
| `test_sampler_stops_when_interrupted` | `trial_call`(= `states` 재현 경로) · `main_call`(= `recovery` F1 재현 경로) · `trial_start`(표본 시작 직후 중단) · `main_call_no_sampler`(표본 시작 실패 + 본 호출 중 중단) | 실행 뒤 이 실행의 표본 스레드 0 · 2.5초(표본 간격 1초의 두 배 넘게) 동안 가짜 `nvidia-smi` 호출 수 그대로 · `INTERRUPTED` · 모델 호출 0 / 1 / 3 / 3회 · 기록에 `gpu_samples` 없음 · 진단 없음(시작 실패 경우는 `gpu_sampler` 하나만) · 시작 표지 = 본 호출 경우만 · 받은 원문 없음 · 만든 표본 모두 정지 신호 걸림(못 띄운 표본 포함 · 검증자 r1 F1 의 '`is_alive()` 에 기대지 않음') |
| `test_sampler_stops_on_runner_error_and_keeps_the_error` | Ctrl+C 없음 · 멈추는 사이 Ctrl+C | 원문 쓰기 `ValueError` → rc 2 · `RUNNER_ERROR` · 오류 문구 `ValueError: 원문 쓰기 이상` 그대로 · `finish` 2회(합성 · 본) · 표본 스레드 0 · 호출 3회 · 기록에 `gpu_samples` 없음 |
| `test_sampler_stop_failure_does_not_hide_the_interrupt` | 중단 뒤 `finish` 실패 | `KeyboardInterrupt` 그대로 · `INTERRUPTED` · 진단 = `{"gpu_samples": "RuntimeError: 표본 멈춤 실패"}` 만 |
| `test_stuck_sampler_is_waited_once_per_call` | 정상 · 중단 | 표본이 `nvidia-smi` 에서 멈춰 `join` 이 시간을 넘겨도 `finish` 2회(한 번 부를 때 한 번 · 다시 기다리지 않음) · 남은 스레드는 `halt` 걸림 · 막힘을 풀면 스스로 끝남 |
| `test_ctrl_c_while_sampler_thread_starts`(검증자 r1 F1) | 합성 점검 표본 · 본 요약 표본 | 표본 스레드를 OS 에 만든 직후 · 준비 신호 전(새 스레드 0.3초 지연으로 `is_alive()` 거짓 상태를 늘 만듦)에 실제 Ctrl+C 신호 → 실행 뒤 표본 스레드 0 · 자식 추가 0 · Ctrl+C 처리기 원래대로 · `INTERRUPTED` · 합성 점검 = 모델 요청 0 · 받은 원문 없음 / 본 요약 = 모델 요청 3 · 받은 원문 있음(지금처럼 미룸) |
| `test_ctrl_c_while_trial_sampler_stops`(검증자 r1 F2) | 호출 중 중단 뒤 정리 · 정상 멈춤 | 합성 점검 표본에 정지 신호를 처음 걸기 직전 실제 Ctrl+C 신호 → 표본 스레드 0 · 자식 추가 0 · 처리기 원래대로 · `INTERRUPTED` · 호출 중 중단 뒤 = 모델 요청 0 · 받은 값 없음 / 정상 멈춤 = 모델 요청 1 · 받은 값 · 표본 · `ended_at` 남음 |
| `test_ctrl_c_before_trial_call_sends_no_request`(검증자 r2 F3) | 합성 점검 `generate` 에서 모델 호출 줄과, 그 전까지 실제로 지나가는 줄 하나하나 | 줄 추적(`sys.settrace` · 첫 `generate` 만)으로 그 줄을 실행하기 직전에 실제 Ctrl+C 신호(줄마다 새 묶음 사본) → 모든 줄에서 `KeyboardInterrupt` · 모델 요청 0 · 표본 스레드 0 · 처리기 원래대로 · `INTERRUPTED` · 받은 값(`ended_at`) 없음 · 끝에 자식 추가 0 · 지나간 줄 6개 넘음 확인(실측 18줄 = `generate` 첫 줄 149 ~ 모델 호출 줄 169 · 처리기 설치 160 · 표본 시작 162 · 표시 켜기 166 · 검사 167 포함 · 저장소 밖 임시 시험으로 목록 출력) · 추적 함수는 시험 안에서 원래대로 되돌림 |
| `test_ctrl_c_during_trial_call_still_stops_at_once` | 합성 점검 모델 호출 중 실제 Ctrl+C | 지금처럼 바로 끊음 → 모델 요청 0 · 받은 값 · 표본 없음 · 표본 스레드 0 · 처리기 원래대로 |

### 4-2. 변이 15종(바뀐 코드 · 하나씩 · 14종 잡힘 · 1종 결과 같음 · 2026-12-10 23:16:40 ~ 23:23:59)

방법: 한 번에 하나 · 고유 기준 문자열 · 복원 = 내용 + 시각(utime) · `PYTHONDONTWRITEBYTECODE=1` · 끝에 sha256 대조(`runner_win.py: OK` · 시험 파일 `OK`). 실행 = 새 시험 파일 15건 전체.

| 변이 | 결과 | 잡은 시험 |
| --- | --- | --- |
| N0 수정 전(HEAD) 코드로 되돌림 | 잡힘(13 실패) | 두 재현 경로(`trial_call` · `main_call`) 포함 · 통과 2건 = 정상 경로 · 멈춘 표본(정상) |
| N1 r1 제출 코드로 되돌림(검증자 r1 재현 대상) | 잡힘(5 실패) | F1 `test_ctrl_c_while_sampler_thread_starts[1]` · F2 `[call_interrupted]` · `[normal_stop]` · `main_call_no_sampler`(정지 신호) · F3 `test_ctrl_c_before_trial_call_sends_no_request` |
| N13 r2 제출본으로 되돌림(검증자 r2 F3 재현 대상) | 잡힘(1 실패) | `test_ctrl_c_before_trial_call_sends_no_request`(미룬 Ctrl+C 검사 다음 줄에서 누르면 모델 요청 1) |
| N14 호출 중 표시를 미룬 Ctrl+C 검사 뒤에 켬(r2 순서만) | 잡힘(1 실패) | 같은 시험 |
| N2 합성 점검 Ctrl+C 처리기 설치 안 함 | 잡힘(4 실패) | F1 `[1]` · F2 두 건 · F3 |
| N3 합성 점검 호출 중에도 미룸 | 잡힘(2 실패) | `test_ctrl_c_during_trial_call_still_stops_at_once` · F3 |
| N4 미룬 Ctrl+C 를 호출 전에 확인 안 함 | 잡힘(2 실패) | F1 `[1]`(모델 요청 1) · F3 |
| N5 호출 뒤 '호출 중' 표시를 안 지움 | 잡힘(2 실패) | F2 두 건 |
| N6 처리기가 끊은 뒤 표시를 안 지움(`pop` → `get`) | **살아남음(결과 같음)** | — §8: 호출 뒤 표시 지우기(`finally`)가 같은 일을 한다. 처리기 쪽 지우기는 '코드로 난 첫 중단 직후 그 `finally` 줄 앞 + 멈추는 중'에 Ctrl+C 가 겹치는 몇 바이트코드 사이만 막는 방어라 신호를 넣을 수 있는 지점에서는 결과가 같다 |
| N7 정지 신호를 살아 있을 때만(정지 신호 먼저 없음) | 잡힘 | `main_call_no_sampler`(못 띄운 표본에 정지 신호 없음) |
| N8 Ctrl+C 처리를 먼저 되돌리고 멈춤 | 잡힘(rc 2 · 5 passed 뒤 시험 안 `KeyboardInterrupt` 로 세션 중단) | `test_sampler_stops_on_runner_error_and_keeps_the_error[True]`(123줄 · 멈추는 사이 신호가 원래 `ValueError` 를 중단으로 덮음) |
| N9 정상 멈춤 뒤에도 다시 멈춤(두 번 기다림) | 잡힘 | `test_stuck_sampler_is_waited_once_per_call[False]` |
| N10 `finally` 에서 `_diag` 없이 `finish`(멈춤 실패가 원래 중단을 덮음) | 잡힘 | `test_sampler_stop_failure_does_not_hide_the_interrupt` |
| N11 표본 시작을 `try` 밖에 | 잡힘(2 실패) | `test_sampler_stops_when_interrupted[trial_start]` · F3 |
| N12 `finally` 에서 표본 기록 | 잡힘(7 실패) | 중단 · 예외 기록 모양 시험들 |

- F1 시험은 처음(경계 시험 파일 안 · 지연 없음) r1 코드에서도 통과했다 — 새 스레드가 준비 신호를 너무 빨리 걸어 검증자 재현 상태(`is_alive()` 거짓)가 생기지 않았다. 새 스레드를 0.3초 늦춰 그 상태를 늘 만들도록 고친 뒤 N1 에서 실패함을 확인했다.
- F3 시험은 코드를 고치기 전에 r2 제출본에서 먼저 돌려 실패(모델 호출 줄 바로 앞 `try:` 줄 · 모델 요청 1)를 확인한 뒤 코드를 고쳤다.

### 4-3. 관련 시험 묶음 · 잠금 관련 시험

- 한 세션 실행(2026-12-10 23:23:59 ~ 23:35:11 KST · 검증자 r2 정정 최종 코드 · 전체 회귀와 같은 순서 · §5 수정 뒤 측정과 같은 실행) = **751 passed** · 1 warning · 670.03초 · 실패 0
  - 시간이 앞 실행(236.20초)의 약 세 배다. 같은 시간대에 다른 프로그램(영상 렌더링)이 CPU 를 크게 썼다(끝난 직후 부하 평균 36.56). 새 F3 시험이 줄 추적을 남겨 느려졌을 가능성은 따로 확인해 없앴다 — 저장소 밖 관찰 장치로 시험마다 끝난 뒤 `sys.gettrace()` 를 적었을 때 남은 추적 함수 0 · 세션 끝 `None`.
  - 이 작업 전용 시험 15건(`tests/test_poc7_02_maint_01_sampler_lifecycle.py`)
  - POC7-02 다섯 파일 435건(고치지 않음)
  - 잠금 관련 다섯 파일 301건 = `test_poc7_03_candidate_compare.py` 48 · `test_poc7_03_verify.py` 139 · `test_poc7_10_anchor.py` 26 · `test_poc7_10_records.py` 30 · `test_poc7_18_continuous_replace_flow.py` 58(파일별 수 = `--collect-only` 실측). 과거 간헐 실패 6건이 난 파일(POC7-03 `verify` · POC7-10 `anchor` · `records` · POC7-18 흐름)과 같은 잠금을 쓰는 POC7-03 비교 시험이다.
- AC2 같은 묶음/새 묶음 규칙 · 시작 표지 · 받은 원문: 두 재현 시험(`recovery.py::test_f1_interrupt_during_main_call` = 시작 표지 있음 · 받은 원문 없음 · `INTERRUPTED` · 같은 폴더 다시 실행 `ALREADY_RAN` · 회수 · `states.py::test_no_new_bundle_after_interrupt_before_main` = 중단 뒤 새 묶음 막힘)과 미룬 Ctrl+C · 표본 시작 실패 시험(`test_ctrl_c_between_marker_and_call_is_deferred` · `test_sampler_start_failure_does_not_consume_attempt`)을 고치지 않은 그대로 통과했다(위 435건 안).
- 이 한 번의 통과는 잠금 실패 원인 판단 근거가 아니다(간헐 · 단독 재실행은 원래 통과 · §6).
- 앞 실행(같은 방식): r1 제출 코드 = 17:54 · 745 passed(그때는 새 시험 9건이 경계 시험 파일 안) · r1 정정 코드 = 22:25 · 750 passed · 둘 다 남은 Sampler 0.

## 5. Sampler 누수 전후 측정(저장소 밖 관찰 장치 · 시험 동작 바꾸지 않음)

- 장치: 시험마다 끝난 뒤 살아 있는 `ollama_io.Sampler` 를 세고, 세션 끝에 남은 스레드를 적는 pytest 플러그인(scratchpad · git 밖 · `-p sampler_probe`). 스레드를 멈추지 않는다.
- 대상: POC7-02 시험 다섯 파일(`test_poc7_02_review_summary.py` · `_boundaries.py` · `_recovery.py` · `_states.py` · `_units.py`) — 수정 뒤에는 같은 세션에 이 작업 전용 시험 · 잠금 관련 시험도 함께 돌렸다(시험마다 새로 남은 Sampler 를 적으므로 비교 가능).

| | 수정 전(2026-12-10 조사 · POC7-02 435건) | 수정 뒤(2026-12-10 23:24 · r2 정정 최종 코드 · 전용 15 + POC7-02 435 + 잠금 관련 301 = 751건 한 세션 · §4-3) |
| --- | --- | --- |
| 새로 남은 Sampler 를 낸 시험 | `recovery.py::test_f1_interrupt_during_main_call` 1개 · `states.py::test_no_new_bundle_after_interrupt_before_main` 1개 | 없음 |
| 세션 끝 살아 있는 Sampler | 2개(`Thread-2241` · `Thread-3957`) | **0개** |
| 세션 끝 전체 스레드 | `MainThread` + Sampler 2개 | `MainThread` 하나 |

수정 전 출력(그대로):

```text
NEW-LEAK tests/test_poc7_02_review_summary_recovery.py::test_f1_interrupt_during_main_call new=1 alive=1 ['Thread-2241']
NEW-LEAK tests/test_poc7_02_review_summary_states.py::test_no_new_bundle_after_interrupt_before_main new=1 alive=2 ['Thread-3957']
END alive_samplers=2 names=['Thread-2241', 'Thread-3957']
END all_threads=[('MainThread', '_MainThread', False), ('Thread-2241', 'Sampler', True), ('Thread-3957', 'Sampler', True)]
```

수정 뒤 출력(그대로):

```text
END alive_samplers=0 names=[]
END all_threads=[('MainThread', '_MainThread', False)]
```

## 6. 판정 분리(AC4)

- **Sampler 결함 수정 여부**: 고쳤다. 개발자 시험(§4 · §5) 및 검증자 r3 VERIFIED 확인(아래) · 설계자 RESULT PASS(2026-12-11).
- **잠금 실패 원인 확인 여부**: **확인하지 않았다 · 미확정.** 이번 작업은 원인 조사가 아니다. 공통 잠금 · 잠금 시험은 바꾸지 않았다. 마감 전체 회귀가 통과해도 인과를 확정했다고 적지 않는다.
- 검증자 확인 결과: r1 REJECTED(F1 · F2 · §9) → r2 REJECTED(F1 · F2 해결 확인 · 새 F3 · §10) → **r3 VERIFIED(2026-12-11)**
  - F3: 수정본의 모델 호출 전 바이트코드 경계 92곳에 실제 SIGINT 를 하나씩 → 모두 모델 요청 0 · 남은 Sampler 0 · 신호 처리기 복구. 직전 제출본은 같은 지점에서 요청 1.
  - F1 · F2 · 본 요약 시작 표지 · 받은 원문 보존 시험 통과 · 변경 파일 · 줄 수 · 설계 원문 해시 일치 · 안전성 LOW · 범위 폭주 NONE.
  - 검증자 표기: 751건 통과 · 변이 14/15 는 개발자 보고값(검증자는 수집 수 대조 · 격리 사본 · 가짜 Ollama 에서 확인). 잠금 실패 원인은 미확정 그대로.
- 설계자 RESULT 판정: **PASS**(2026-12-11 · `docs/ai_design/POC7/POC7_02_MAINT_01_SAMPLER_LIFECYCLE_FIX_RESULT_DECISION_2026-12-11.md`) — AC1 ~ AC3 충족 · AC4 충족(마감 전체 회귀 기록 대기) · §9-3 수용 · 추가 코드 변경 없음 · 잠금 실패 인과 미확정 · `runner_win.py` 619줄 분리는 이번에 요구하지 않음(다음에 이 파일을 바꾸는 PLAN 에서 검토).
- 마감 전체 회귀 1회 결과(2026-12-11 00:43:01 ~ 01:29:42 KST · 검증자 r3 확인 구현판 = `runner_win.py` sha256 `c4f16692…fcd1` · 시험 파일 `1e8d859b…4d34` · `pytest tests/`): **9,795 passed · 2 skipped · 1 warning · 실패 0** · 2,798.87초
  - 건너뜀 2건 = `tests/test_poc6_11_flow.py` 733 · 762줄(사유 '실제 LightGBM 시험은 별도 프로세스(아래 실행기)에서만') — 설계 §4 의 의도된 LightGBM 건너뜀. 두 시험만 따로 `-rs` 로 돌려 사유를 출력했고, 이 둘은 전체 회귀에서 늘 건너뛰므로 전체 건너뜀 2 = 이 둘이다.
  - 잠금 오류는 이번 회귀에서 다시 나지 않았다. 이 통과는 잠금 실패 원인의 확증이 아니다(간헐 · 바로 앞 마감 회귀 2026-12-10 은 POC7-18 잠금 시험 1 failed).
  - 관찰 장치(시험 동작을 바꾸지 않음 · §5 와 같은 장치) = 새로 남은 Sampler 를 낸 시험 0 · 세션 끝 살아 있는 Sampler 0 · 세션 끝 스레드 `MainThread` 하나.
- 마감: 사용자 커밋 · push 승인 · 종료(2026-12-11). 설계자 판정 §4 대로 추가 안정화 개발은 멈추고 전향 관측으로 돌아간다.
- 보류 위험(설계 §4): 마감 회귀에서 같은 잠금 오류가 다시 나면 실패한 시험 · 경로 · 당시 관찰 기록을 보존해 설계자에게 보고한다. 마감 예외는 미리 승인된 것이 아니다.

## 7. 검사 · 범위

- `black --check`(두 파일 unchanged) · `flake8`(통과) · `py_compile`(두 파일 OK)
- KS-10
  - `runner_win.py` 584 → **619줄** — 백엔드 임계 650 아래 · **근접(600 이상) 진입**. 이번 작업에서 더 늘리지 않는다. 다음에 이 파일을 바꿀 일이 생기면 분리부터 검토할 대상이다.
  - 새 시험 파일 397줄 · `tests/test_poc7_02_review_summary_boundaries.py` 는 HEAD 그대로(1,211줄 · 변경 0 · §3-3).
- 실제 Windows GPU 추론 · 실행 묶음 만들기 · 공식 기록 · 과거 묶음 · 운영 화면 · 시세 DB · OCI · Telegram 변경 0
- 새 의존성 0 · 잠금 대기 · 재시도 · sleep · 시험 skip/완화 0(시험 안 `time.sleep(2.5)` 는 남은 자식 생성을 지켜보는 관찰 시간 · F1 시험의 0.3초는 재현 상태를 만드는 지연이다 · F3 시험의 줄 추적은 시험 안에서만 켜고 원래대로 되돌린다)

## 8. 알려진 한계

- 중단 · 예외 경로에 표본 멈춤 대기가 새로 생긴다(§3-2 · 최대 `join(timeout=10)` · 보통 `nvidia-smi` 한 번 이내). 실제 Windows 에서 이 대기를 재지 않았다(GPU 실행 없음).
- 합성 점검의 모델 호출 밖 Ctrl+C 는 정리 뒤 멈춘다(§9-3 · 결과 상태는 같음 · 설계자 수용).
- 모델 요청 수(0 · 1)는 가짜 Ollama 에서 잰 값이다. 이미 외부 모델에 전달된 요청까지 취소된다는 뜻으로 Windows 에 일반화하지 않는다(설계자 RESULT 판정 §2).
- 변이 N6(처리기가 끊은 뒤 호출 중 표시를 지우지 않음)은 살아남는다. 그 표시 지우기는 '코드로 난 첫 중단 직후, 호출 뒤 표시 지우기 줄 바로 앞에 Ctrl+C 가 오고, 멈추는 중 또 Ctrl+C 가 오는' 몇 바이트코드 사이 겹침만 막는 방어다. 신호를 넣을 수 있는 지점에서는 결과가 같다(§4-2).
- F3 시험은 줄 단위로 신호를 넣는다(한 줄 안 바이트코드 사이는 넣지 못함). 줄 안 사이는 개발자가 코드 읽기로, 검증자 r3 가 바이트코드 경계 92곳 실제 신호로 확인했다(§6) — 호출 중 표시를 저장하기 전에 온 Ctrl+C 는 미뤄져 다음 검사에서 멈추고, 저장한 뒤에 온 Ctrl+C 는 처리기가 바로 끊는다. 둘 사이에 요청이 나가는 자리는 없다(§10-2).
- 과거 POC7-02 묶음을 다시 병합하면 정보 칸 `repo_code_same_as_bundle` 이 false 다(§1-3 · 막는 조건 아님).
- 잠금 간헐 실패의 원인은 여전히 모른다(§6).

## 9. 검증자 r1 REJECTED(2026-12-10) · 개발자 r1 정정

### 9-1. 지적

- **F1 · P2** 합성 점검 표본 스레드를 OS 에 만든 뒤 · 준비 신호 전에 Ctrl+C → `start()` 가 끊기고 `is_alive()` 가 거짓이라 멈춤을 건너뜀 → 모델 호출 0회로 중단이 돌아온 뒤 가짜 `nvidia-smi` 2회. 제출 시험 `trial_start` 는 `start()` 가 돌아온 다음에 중단을 넣었다.
- **F2 · P3** 합성 점검의 첫 중단을 정리하는 중 `finish()` 가 정지 신호를 걸기 직전 두 번째 Ctrl+C → 두 번째 중단이 올라가고 표본은 정지 신호 없이 남음 → 반환 뒤 `nvidia-smi` 0 → 2회.

### 9-2. 경계 다시 정의(같은 종류 일괄)

실제 Ctrl+C(SIGINT)는 주 스레드에서 Python 처리기가 `KeyboardInterrupt` 를 올리는 어느 지점에서나 들어온다. 본 요약은 부르는 쪽이 시작 표지 앞부터 Ctrl+C 를 미뤄 두므로 표본 시작 · 멈춤이 끊기지 않는다. 구멍은 **합성 점검(미루지 않음)에서 모델 호출 밖 구간**이었다. 그래서 Ctrl+C 가 들어오는 지점을 모두 열거해 한 규칙으로 정했다.

| Ctrl+C 지점 | 합성 점검 r1 | 합성 점검 최종(r1 · r2 정정 뒤) | 본 요약(부르는 쪽이 미룸 · 변경 없음) |
| --- | --- | --- | --- |
| 표본 만들기 전(처리기 설치 전) | 바로 중단 · 스레드 없음 | 같음 | 미룸 |
| 표본 시작 중(F1) | 끊김 → 스레드 남음 | 미룸 → 시작 마침 → 모델 부르기 전 중단 → 멈춤 | 미룸 |
| 표본 시작 뒤 · 모델 호출 직전(검증자 r2 F3) | 바로 중단 → 멈춤 | 호출 중 표시를 켜기 전 = 미룸 → 켠 뒤 검사에서 중단 · 켠 뒤 = 바로 중단 → 둘 다 모델 요청 0 → 멈춤(r1 정정 제출본은 이 칸이 없어 미룸 → 요청 1 → 응답 뒤 중단 · §10) | 미룸 |
| 모델 호출 중 | 바로 중단 → 멈춤 | **같음(바로 · 한 번)** → 멈춤 | 미룸 → 원문 · 받은 값 뒤 중단 |
| 받은 값 기록 · 정상 멈춤 중 | 끊김 → `finally` 멈춤 | 미룸 → 받은 값 다 씀 → 끝에서 중단 | 미룸 |
| 중단 · 예외 뒤 멈춤 중(F2) | 끊김 → 스레드 남음 | 미룸 → 멈춤 마침 → 원래 중단 · 예외 그대로 | 미룸 → 원래 그대로 |
| 처리기 되돌린 뒤 | 바로 중단(이미 멈춤) | 같음 | 부르는 쪽 처리기 |

- 구현(`runner_win.py` 만)
  - `_trial_sigint`: 합성 점검에서만 설치하는 Ctrl+C 처리기. 모델 호출 중 표시가 있으면 표시를 지우고 한 번 끊고(지금처럼), 아니면 눌림만 기록한다.
  - `generate`: 모델 호출 중 표시를 **먼저** 켠 뒤 그 전에 미룬 눌림이 있으면 모델을 부르지 않고 중단한다(검증자 r2 F3 정정 · §10) · 표시는 호출이 어떻게 끝나든 끈다 · 끝에서 지금처럼 `if hits: raise KeyboardInterrupt`.
  - 멈춤(`finally`): 위 `finish` 를 못 거쳤으면 **정지 신호부터** 걸고(아직 시작 중인 스레드도 첫 확인에서 멈춤 · `is_alive()` 에 기대지 않음) 살아 있으면 `finish` 로 기다린다 → 그 뒤 처리기를 되돌린다.
- 주 스레드가 아니면 처리기를 바꿀 수 없지만, Ctrl+C 가 그 스레드를 끊지도 않는다(Python 신호 처리는 주 스레드에서만).
- 남는 경우: 표본이 `nvidia-smi` 에서 멈춰 Sampler 자체 `join(timeout=10)` 이 시간을 넘기면, 정지 신호가 걸린 채 그 `nvidia-smi`(시간 제한 5초)가 끝난 뒤 스스로 끝난다(Sampler 계약 그대로 · 새 자식 없음).

### 9-3. 행동 변화(합성 점검 · 결과 상태는 같음) — 설계자 수용(RESULT 판정 §2 · 2026-12-11)

- 합성 점검의 **모델 호출 밖** Ctrl+C 는 바로 끊지 않고 정리 뒤 멈춘다.
  - 표본 시작 중이면 모델을 부르기 전에 멈춘다(호출 0회 · r1 과 같음).
  - 받은 값 기록 · 정상 멈춤 중이면 받은 값을 다 쓴 뒤 멈춘다 — 합성 점검 기록에 받은 값 · 표본 · `ended_at` 이 남는다(r1 은 그 자리에서 끊겨 비어 있었음). 상태는 둘 다 `INTERRUPTED`.
- 중단 · 예외를 정리하는 중 누른 Ctrl+C 는 원래 중단 · 예외를 바꾸지 않는다(본 요약과 같은 규칙 · r1 §4-1 예외 시험과 같음).
- 모델 호출 중 Ctrl+C 는 지금처럼 바로 끊는다(모델 요청 0 · 받은 값 없음 · 시험으로 고정).
- 설계자 판정(RESULT 판정 §2): 설계 §2 의 '중단 · 결과 보관 계약'의 **제한적인 변경**에 해당하며, Sampler 종료 결함을 고치면서 필요한 정리와 기존 결과 보존을 위한 변경이라 **수용**.
  - 받은 값이 남았다는 이유로 정상 완료로 바꾸거나 새 본 호출로 이어지지 않는다(상태 `INTERRUPTED`).
  - 종료 대기는 기존 `join(timeout=10)` 상한을 한 호출당 한 번 — 전체 Ctrl+C 응답 10초를 Windows 에서 보장한다는 뜻이 아니며, 실제 Windows 종료 대기는 미측정이다.

## 10. 검증자 r2 REJECTED(2026-12-10) · 개발자 r2 정정

### 10-1. 지적

- F1 · F2 는 해결 확인(격리 재검증 · 모델 요청 0 · 남은 스레드 0 · 이후 가짜 `nvidia-smi` 0).
- **F3 · P3** 합성 점검에서 미룬 Ctrl+C 를 검사한 직후 · 모델 호출 중 표시를 켜기 직전에 실제 Ctrl+C → 처리기가 눌림만 기록(표시가 아직 없음) → 가짜 모델 1회 호출 → 응답을 받은 약 0.36초 뒤 중단. r1 제출본은 같은 지점에서 요청 0회로 중단했다. Sampler 는 두 사본 모두 0개.

### 10-2. 원인과 정정

- 원인: r1 정정이 '미룬 눌림 검사'와 '호출 중 표시 켜기'를 그 순서로 두어, 둘 사이에 온 Ctrl+C 가 어느 쪽에도 걸리지 않았다. §9-2 표가 '표본 시작 중'과 '모델 호출 중' 사이의 이 경계를 칸으로 두지 않았다.
- 정정(`runner_win.generate` · 순서만 바꿈 · 줄 수 그대로): 호출 중 표시를 먼저 켜고, 그 다음 미룬 눌림을 검사한다. 둘 다 안쪽 `try` 첫 줄로 옮겨 표시는 호출이 어떻게 끝나든 지운다.
  - 표시 저장 전에 온 Ctrl+C → 처리기가 눌림만 기록 → 바로 다음 검사에서 중단(모델 요청 0).
  - 표시 저장 뒤에 온 Ctrl+C → 처리기가 표시를 지우고 바로 끊음(모델 요청 0 · 호출 중과 같은 규칙).
  - Python 신호 처리기는 바이트코드 사이에서만 돌고 표시 저장은 한 바이트코드라, 둘 사이에 요청이 나가는 자리는 없다.
- 본 요약은 그대로다(표시 = 거짓 · 검사 조건이 합성 점검만 · 부르는 쪽이 미룸).

### 10-3. 시험 · 확인

- 새 시험 `test_ctrl_c_before_trial_call_sends_no_request`(§4-1): 특정 한 지점이 아니라 **모델 호출 줄과 그 전까지 실제로 지나가는 모든 줄**에서 하나씩 실제 Ctrl+C 를 넣는다(실측 18줄 · 표본 만들기 전 · 처리기 설치 · 표본 시작 · 표시 켜기 · 검사 포함 · §4-1).
- r2 제출본에서 먼저 돌려 실패를 확인했다(검사 다음 `try:` 줄 · 모델 요청 1). 고친 뒤 통과 · N13(r2 제출본) · N14(순서만 되돌림)에서 실패(§4-2).
- 전용 시험 15건 · 변이 15종 중 14 잡힘 · 한 세션 751 passed · 남은 Sampler 0(§4 · §5).
