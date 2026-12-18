"""POC8-06 고정 설정 — PLAN V1 확정판(설계자 PLAN 판정 2026-12-16 · Q1 ~ Q8).

```text
상황   코스피 정수 k = round(100 × 종가) · H60 = max(k[J−59 .. J]) · 범위 안 = 10·k ≤ 9·H60
       최근 약세 = k[J] < k[J−5] · 최근 비하락 = 그 밖 · 앞 59일 = 자료 확인 필요
사건   A = 20·min(I[J+1 .. J+20]) ≤ 19·I[J](추가 하락 5% 이상 · 상한 0)
       B = 998·I[J+20] > 1002·O*[J+1](D1 합성 시가 진입 · D20 연결 종가 · 비용 각 0.2%)
묶음   하락 구간(범위 안 연속일) · 앞 구간 마지막 J 와 다음 구간 첫 J 의 거리 ≤ 20 이면 같은 묶음
ML     상황 2 × 사건 2 · StandardScaler + L2 로지스틱 회귀 한 벌 · 2021 ~ 2026 연도별 시간순 평가
장부   원금 100만 원 · 원가격 · 일괄 D1 · 대기 D6 · 5분할(0 ~ −20% · 5%) · 10분할(0 ~ −20% · 아홉 등간격)
```
결과를 본 뒤 이 값들을 바꾸지 않는다(DECIDED 와 같아야 잠금 · 실행).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

PROTOCOL_ID = "poc8-06-v1"
SCHEMA = {
    "count": "poc8_06_count_v1",
    "lock": "poc8_06_lock_v1",
    "config": "poc8_06_config_v1",
    "days": "poc8_06_days_v1",
    "result": "poc8_06_result_v1",
    "run": "poc8_06_run_v1",
    "verify": "poc8_06_verify_v1",
}

# ── 입력(저장소 기준 상대 경로 · 실행 위치의 state 를 읽는다) ──────────────────────────────
RESEARCH = Path("state/ml/research")
ROOT = RESEARCH / "poc8_06"  # 잠금 · 실행 · 검산 기록(git 제외)
KEEP = RESEARCH / "poc8_06_run_code"  # 실행 코드 보관(실행 ID 아래 · SHA256SUMS)
SEALED_DB = RESEARCH / "krx_etf_universe.sqlite"
KOSPI_SRC = RESEARCH / "poc6_19/20261103T171931Z_b0ea4fcf/inputs/kospi_close.json"
KOSPI_SHA = "3d86f79666409a0cbd190ab30fe7fc6fa9de0e0cdac4f1bc9f27b86aef3ab282"
DIST = RESEARCH / "poc8_03/report_20261214T125917Z_0791ffc0/distribution.json"
DIST_SHA = "a000658efbd940e3bb8e3f324a081a6662ef25e50b813f5e35c34ab14d1f96bc"
SEALED_FILE_SHA = "fe3022e98d861beb70ead529c7efc678f5197eb20a754af48541f221656dacf2"
SEALED_CONTENT_SHA = "c1a877762b9b1f296365801030641c86bc4508f4c2643f1a6793e39119f9bb4c"
AXIS_END = "2026-09-21"
BENCH = "069500"

# ── 판정으로 확정한 값 ─────────────────────────────────────────────────────────────────
PEAK_DAYS = 60
DROP = (9, 10)  # 10·k ≤ 9·H60
WEAK_LAG = 5  # k[J] < k[J−5]
H = 20  # 평가 거래일
GAP = 20  # 묶음 연결 거리(창 [J, J+20] 이 가격일을 하나라도 공유)
EVENT_A = (19, 20)  # 20·min ≤ 19·I[J]
COST = (1002, 998)  # 매수 · 매도 비용 포함 배율(÷1000)
SPLIT_A = "2021-01-01"  # 준비 | 확인 A
SPLIT_B = "2024-01-01"  # 확인 A | 확인 B
YEARS = (2021, 2022, 2023, 2024, 2025, 2026)
RAW_FIRST, RAW_LAST = "2021-01-04", AXIS_END  # POC8-03 원가격 · 분배락 확인 구간
PRINCIPAL = 1_000_000
WAIT_DAY = 6  # 한 주 대기 = D6 시가
SPLITS = {
    "split5": {"levels": 5, "budget": 200_000, "num": [100, -5], "den": 100},
    "split10": {"levels": 10, "budget": 100_000, "num": [45, -1], "den": 45},
}
CHOICES = ("lump", "wait", "split5", "split10")
PAIRS = (
    ("split10", "split5"),
    ("split5", "lump"),
    ("split5", "wait"),
    ("split10", "lump"),
    ("split10", "wait"),
)
MODEL = {
    "scaler": "StandardScaler()",
    "estimator": "LogisticRegression",
    "C": 1.0,
    "l1_ratio": 0.0,
    "solver": "lbfgs",
    "max_iter": 1000,
    "fit_intercept": True,
    "class_weight": None,
    "inputs": ["x1 = k/H60 - 1", "x2 = k/k[J-5] - 1"],
}
BINS = ((0, 1), (1, 3), (2, 3), (1, 1))  # 경계 0 · 1/3 · 2/3 · 1(마지막 구간만 1 포함)
CAL_GAP = (1, 10)  # |예측 평균 − 실제 비율| ≤ 10%p
MIN_CL = {
    "all": 4,
    "A": 2,
    "B": 2,
}  # 시험 묶음 하한(경계 걸침은 전체에서 한 번 · 구간에서 제외)
MIN_BIN_CL = 2
TRAIN_END = AXIS_END  # 최종 적합 학습 라벨의 마지막 가격일 · 이 날 뒤의 J 에만 ML 적용
SITS = ("weak", "nonweak")
EVENTS = ("a", "b")
RANGES = ("all", "prep", "A", "B")

DECIDED: dict[str, Any] = {
    "peak_days": 60,
    "drop": [9, 10],
    "weak_lag": 5,
    "h": 20,
    "gap": 20,
    "event_a": [19, 20],
    "cost": [1002, 998],
    "split_a": "2021-01-01",
    "split_b": "2024-01-01",
    "years": [2021, 2022, 2023, 2024, 2025, 2026],
    "raw": ["2021-01-04", "2026-09-21"],
    "principal": 1_000_000,
    "wait_day": 6,
    "splits": {
        "split5": {"levels": 5, "budget": 200_000, "num": [100, -5], "den": 100},
        "split10": {"levels": 10, "budget": 100_000, "num": [45, -1], "den": 45},
    },
    "model": {
        "scaler": "StandardScaler()",
        "estimator": "LogisticRegression",
        "C": 1.0,
        "l1_ratio": 0.0,
        "solver": "lbfgs",
        "max_iter": 1000,
        "fit_intercept": True,
        "class_weight": None,
        "inputs": ["x1 = k/H60 - 1", "x2 = k/k[J-5] - 1"],
    },
    "bins": [[0, 1], [1, 3], [2, 3], [1, 1]],
    "cal_gap": [1, 10],
    "min_cl": {"all": 4, "A": 2, "B": 2},
    "min_bin_cl": 2,
    "axis_end": "2026-09-21",
}


# ── PLAN §2 사전 집계(날짜만 · 결과를 열기 전 · count 가 이 값과 같아야 잠금 · 실행) ──────────────────
PRECOUNT_JSON = (
    '{"axis":{"days":3054,"first":"2014-04-10","last":"2026-09-21"},"first_decidable":"20'
    '14-07-09","situ":{"check":59,"out":2672,"weak":207,"nonweak":116},"valid":{"weak":19'
    '7,"nonweak":106},"incomplete":{"axis_end":20},"runs":38,"clusters":19,"by_period":{"'
    'prep":{"weak":67,"nonweak":48},"A":{"weak":62,"nonweak":34},"B":{"weak":68,"nonweak"'
    ':24}},"by_year":{"2015":{"weak":7,"nonweak":0},"2016":{"weak":2,"nonweak":0},"2018":'
    '{"weak":30,"nonweak":18},"2019":{"weak":7,"nonweak":0},"2020":{"weak":21,"nonweak":3'
    '0},"2021":{"weak":5,"nonweak":0},"2022":{"weak":46,"nonweak":33},"2023":{"weak":11,"'
    'nonweak":1},"2024":{"weak":21,"nonweak":7},"2025":{"weak":3,"nonweak":0},"2026":{"we'
    'ak":44,"nonweak":17}},"clusters_by_situ":{"weak":{"prep":7,"A":7,"B":5,"AB_once":12,'
    '"cross":0},"nonweak":{"prep":2,"A":4,"B":3,"AB_once":7,"cross":0}},"cross_2021":0,"w'
    'alk_forward":{"2021":{"first_day":"2021-01-04","weak":{"train":67,"test":5,"test_clu'
    'sters":2},"nonweak":{"train":48,"test":0,"test_clusters":0}},"2022":{"first_day":"20'
    '22-01-03","weak":{"train":72,"test":46,"test_clusters":3},"nonweak":{"train":48,"tes'
    't":33,"test_clusters":3}},"2023":{"first_day":"2023-01-02","weak":{"train":118,"test'
    '":11,"test_clusters":2},"nonweak":{"train":81,"test":1,"test_clusters":1}},"2024":{"'
    'first_day":"2024-01-02","weak":{"train":129,"test":21,"test_clusters":2},"nonweak":{'
    '"train":82,"test":7,"test_clusters":1}},"2025":{"first_day":"2025-01-02","weak":{"tr'
    'ain":148,"test":3,"test_clusters":1},"nonweak":{"train":89,"test":0,"test_clusters":'
    '0}},"2026":{"first_day":"2026-01-02","weak":{"train":153,"test":44,"test_clusters":2'
    '},"nonweak":{"train":89,"test":17,"test_clusters":2}}},"final_fit":{"weak":197,"nonw'
    'eak":106},"final_fit_last_j":"2026-08-24","raw":{"weak:A":{"clean":30,"clean_cluster'
    's":5,"d1_only":2,"ex_d2_20":30,"missing":0,"unknown":0},"weak:B":{"clean":41,"clean_'
    'clusters":4,"d1_only":1,"ex_d2_20":26,"missing":0,"unknown":0},"nonweak:A":{"clean":'
    '12,"clean_clusters":4,"d1_only":1,"ex_d2_20":21,"missing":0,"unknown":0},"nonweak:B"'
    ':{"clean":18,"clean_clusters":3,"d1_only":0,"ex_d2_20":6,"missing":0,"unknown":0}},"'
    'raw_d1_only":[["2022-01-26","2022-01-27","weak"],["2022-07-27","2022-07-28","nonweak'
    '"],["2023-10-27","2023-10-30","weak"],["2026-07-29","2026-07-30","weak"]],"raw_clean'
    '":{"weak":{"days":71,"clusters":9},"nonweak":{"days":30,"clusters":7}},"linked_from_'
    '2021":{"weak":130,"nonweak":58}}'
)


class CheckRequired(Exception):
    """입력 · 계산 확인 필요 — 결과를 쓰지 않고 멈춘다."""


def rules() -> dict[str, Any]:
    """지금 쓰는 값 — DECIDED 와 같아야 잠금 · 실행한다."""
    return {
        "peak_days": PEAK_DAYS,
        "drop": list(DROP),
        "weak_lag": WEAK_LAG,
        "h": H,
        "gap": GAP,
        "event_a": list(EVENT_A),
        "cost": list(COST),
        "split_a": SPLIT_A,
        "split_b": SPLIT_B,
        "years": list(YEARS),
        "raw": [RAW_FIRST, RAW_LAST],
        "principal": PRINCIPAL,
        "wait_day": WAIT_DAY,
        "splits": {k: {**v, "num": list(v["num"])} for k, v in SPLITS.items()},
        "model": {**MODEL, "inputs": list(MODEL["inputs"])},
        "bins": [list(b) for b in BINS],
        "cal_gap": list(CAL_GAP),
        "min_cl": dict(MIN_CL),
        "min_bin_cl": MIN_BIN_CL,
        "axis_end": AXIS_END,
    }


def check_decided() -> None:
    if rules() != DECIDED:
        raise CheckRequired(
            "판정 값이 PLAN 판정으로 확정한 값과 다름 — 잠금 · 실행 거부"
        )


def period(day: str) -> str:
    return "prep" if day < SPLIT_A else ("A" if day < SPLIT_B else "B")


# ── 공식 실행 고정값 · 화면 연구판 참조(판정 §4 · 둘을 따로 등록) ─────────────────────────
# 실행 고정값: 공식 계산이 끝나면 실행 ID · run.json 해시를 등록 → 등록 뒤 run 은 입력 전에 거절.
RUN_ANCHOR: dict[str, str] = {
    "run": "20261216T044543Z_05ae952d",
    "run_json_sha256": "78d6e4e887aa6e5f1e0e2a4d41fd2da42b7ca7143ab97d0efa4aae19969f5743",
}
# 화면 연구판 참조: 독립 검산 MATCH 뒤 실행 ID · result.json 해시 · 검산 기록 해시를 등록.
SCREEN_REF: dict[str, str] = {
    "run": "20261216T044543Z_05ae952d",
    "result_sha256": "afc37dbbd7c121746b3df377df8ea1cfb21254cf4b68212d40dc4335d80a18c0",
    "verify": "verify_20261216T044552Z_8492c4a8.json",
    "verify_sha256": "02544a508af9e9ef670773b2fa78176603ab04fd7d8f6e389d0387ac77901034",
}
