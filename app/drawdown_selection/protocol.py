"""POC8-07 고정 설정 — PLAN V1 확정판(설계자 PLAN 판정 2026-12-19 · Q1 ~ Q3 (a) · 착수 조건 보완 판정 2026-12-19).

```text
원본   POC7-05 정정 잠금 · 공식 실행 · 마지막 검산(MATCH) / POC8-06 공식 실행 · 검산(MATCH) / 코스피 고정 사본 / 봉인 판
상황   POC8-06 분류 그대로(J 까지의 코스피 정수 k · H60 · 5거래일 전) — 약세 · 회복 또는 보합 · 그 외 · 확인 필요
묶음   하락 구간 = 범위 안(약세 · 회복 또는 보합) 연속일 · 하락 주의 닫힌 창 [J, D5] 이 다른 구간의 거래일에 닿으면 연결
       (연쇄 합침 · 겹침만 봄) · 묶음 ID = 이어진 구간의 첫날
비교   KODEX 200 · 기존식 · 50:50 — POC7-05 주별 기록(기본 20bp · 대안 결측 20bp · 기본 40bp) 그대로
낙폭   POC7-03 비용 전 경로(D0 시가 1 · D0 ~ D4 종가 · D5 평가 값) · 기본 20bp 공통 주 · 표시 = 음수 또는 0
판정   자료 부족 → 추가 효용 미관측 → 수익 · 낙폭 상충 / 방어 → 후속 전향 확인 후보 → 회고 설명
       (많이 오른 범위 × 하락 두 상황 × 두 식 = 4건 · 그 외 시장 · 소폭 오른 범위 = 참고 · 판정 없음)
```
결과를 본 뒤 이 값들을 바꾸지 않는다(DECIDED 와 같아야 잠금 · 실행).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.drawdown_entry import protocol as P6

CheckRequired = P6.CheckRequired  # POC8-06 기록 · 표본 코드와 같은 예외(한 갈래로 멈춤)

PROTOCOL_ID = "poc8-07-v1"
SCHEMA = {
    k: f"poc8_07_{k}_v1"
    for k in ("count", "lock", "config", "weeks", "result", "run", "verify")
}

# ── 입력(저장소 기준 상대 경로 · 실행한 폴더의 state 를 읽는다) ─────────────────────────────
RESEARCH = Path("state/ml/research")
ROOT = RESEARCH / "poc8_07"  # 잠금 · 실행 · 검산 기록(git 제외)
KEEP = RESEARCH / "poc8_07_run_code"  # 실행 코드 보관(실행 ID 아래 · SHA256SUMS)
SEALED_DB = RESEARCH / "krx_etf_universe.sqlite"
SEALED_FILE_SHA = "fe3022e98d861beb70ead529c7efc678f5197eb20a754af48541f221656dacf2"
SEALED_CONTENT_SHA = "c1a877762b9b1f296365801030641c86bc4508f4c2643f1a6793e39119f9bb4c"
KOSPI_SRC = RESEARCH / "poc6_19/20261103T171931Z_b0ea4fcf/inputs/kospi_close.json"
KOSPI_SHA = "3d86f79666409a0cbd190ab30fe7fc6fa9de0e0cdac4f1bc9f27b86aef3ab282"

P5_LOCK_ID = "20261128T004257Z_9b2b78d5"
P5_RUN_ID = "20261128T004406Z_e736f685"
P5_DIR = RESEARCH / "poc7_05/locks" / P5_LOCK_ID
P5_RUN_DIR = P5_DIR / "runs" / P5_RUN_ID
P5_LOCK_SHA = "cd9f3bf04c732b77ccd3b3d43056deaaf31e8068baff6c573bda76457e784e90"
P5_WEEKS_SHA = "9ac52fff2df7a426c7e51fc5e0630bc6d4010701bcdc35ab12702900eb3dca7d"
P5_RUN_SHA = "484306f5c6d010d8fcdad149cee590c5be25427921b5df640300e8a88244367a"
P5_VERIFY = RESEARCH / "poc7_05/verify/20261129T135636Z_162b907f.json"
P5_VERIFY_SHA = "799521f0aed182ee7de9c3400aa851859607254371b759fe9d82c53d01bee3ff"
P6_RUN_ID = "20261216T044543Z_05ae952d"
P6_RUN_DIR = RESEARCH / "poc8_06" / P6_RUN_ID
P6_RUN_SHA = "78d6e4e887aa6e5f1e0e2a4d41fd2da42b7ca7143ab97d0efa4aae19969f5743"
P6_VERIFY = RESEARCH / "poc8_06/verify_20261216T044552Z_8492c4a8.json"
P6_VERIFY_SHA = "02544a508af9e9ef670773b2fa78176603ab04fd7d8f6e389d0387ac77901034"

CID = "w0.5_k4"  # POC7-05 확정 50:50
BENCH = "069500"
RANGES = ("high", "small")
MODES = ("base", "alt", "cost40")  # POC7-05 evaluate.KEYS 와 같은 이름
SELS = ("base", "exp")  # 기존식 · 50:50
SITS = ("weak", "nonweak")
GROUPS = ("weak", "nonweak", "out")
SITU_ALL = ("weak", "nonweak", "out", "check")
PERIODS = ("A", "B")

# ── 판정으로 확정한 값 ─────────────────────────────────────────────────────────────────
WEEKS = 294
SPLIT_B = "2024-01-01"  # 2021 ~ 2023(A) | 2024 이후(B) · J 로 귀속
SINCE = "2021-01-01"  # 하락 구간 '2021 년 이후' 세기(구간 끝 ≥ 이 날)
SHARE_MIN = (4, 5)  # 분류 확인 · 공통 수익 · 낙폭 공통 ≥ 예정의 80%
UNKNOWN_MAX = (1, 20)  # 확인 불가 자리 ≤ 두 식 배정 자리의 5%
MIN_CL = {
    "all": 4,
    "A": 2,
    "B": 2,
}  # 평가 묶음 하한(기간 걸침은 전체에서 한 번 · 기간에서 제외)
GAIN_MIN = (1, 2000)  # 후속 전향 확인 후보: 기본 20bp 평균 초과수익 ≥ 주당 +0.05%p

DECIDED: dict[str, Any] = {
    "weeks": 294,
    "cid": "w0.5_k4",
    "bench": "069500",
    "split_b": "2024-01-01",
    "since": "2021-01-01",
    "share_min": [4, 5],
    "unknown_max": [1, 20],
    "min_cl": {"all": 4, "A": 2, "B": 2},
    "gain_min": [1, 2000],
    "link": "closed [J, D5] window of a drawdown week touches another run",
    "dd": "POC7-03 cost-before path · base 20bp common weeks · shown as 0 - size",
}

LABEL = {
    "weak": "하락장 · 최근 약세",
    "nonweak": "하락장 · 최근 회복 또는 보합",
    "out": "그 외 시장(참고)",
    "check": "자료 확인 필요",
    "high": "많이 오른 범위",
    "small": "소폭 오른 범위",
    "base": "기본 20bp",
    "alt": "대안 결측 20bp",
    "cost40": "기본 40bp",
    "A": "2021 ~ 2023",
    "B": "2024 이후",
}
SEL_LABEL = {"base": "기존식", "exp": "50:50"}
VERDICTS = {
    "SHORT_DATA": "자료 부족",
    "NOT_OBSERVED": "추가 효용 미관측",
    "TRADEOFF": "수익 · 낙폭 상충 / 방어 효과 관측",
    "CANDIDATE": "후속 전향 확인 후보",
    "RETRO": "회고 설명",
}
TRADEOFF_KIND = {
    "defense": "수익은 시장보다 낮고 낙폭은 얕음",
    "risk": "수익은 시장보다 높고 낙폭은 깊음",
    "defense_only": "수익은 시장과 같고 낙폭만 얕음",
}


def rules() -> dict[str, Any]:
    """지금 쓰는 값 — DECIDED 와 같아야 잠금 · 실행한다."""
    return {
        "weeks": WEEKS,
        "cid": CID,
        "bench": BENCH,
        "split_b": SPLIT_B,
        "since": SINCE,
        "share_min": list(SHARE_MIN),
        "unknown_max": list(UNKNOWN_MAX),
        "min_cl": dict(MIN_CL),
        "gain_min": list(GAIN_MIN),
        "link": DECIDED["link"],
        "dd": DECIDED["dd"],
    }


def check_decided() -> None:
    if rules() != DECIDED:
        raise CheckRequired(
            "판정 값이 PLAN 판정으로 확정한 값과 다름 — 잠금 · 실행 거부"
        )


def period(day: str) -> str:
    return "A" if day < SPLIT_B else "B"


def _den(sched: int, common: tuple, dd: int, unk: list, cash: int, same: int) -> dict:
    keys = ("base", "alt", "cost40")
    return {
        "sched": sched,
        "common": dict(zip(keys, common)),
        "dd": dd,
        "unknown_base": unk,
        "cash_base": cash,
        "same": same,
    }


# ── PLAN §2 사전 집계(날짜 · 분류 · 칸 유무 · 분모 · 묶음만 · count 가 이 값과 같아야 잠금 · 실행) ──────────
PRECOUNT: dict[str, Any] = {
    "weeks": 294,
    "periods": {"A": 156, "B": 138},
    "situ": {"weak": 27, "nonweak": 12, "out": 255, "check": 0},
    "situ_by_period": {
        "weak": {"A": 12, "B": 15},
        "nonweak": {"A": 7, "B": 5},
        "out": {"A": 137, "B": 118},
        "check": {"A": 0, "B": 0},
    },
    "mask_changed": 0,
    "p806_situ": {"check": 59, "out": 2672, "weak": 207, "nonweak": 116},
    "axis": {"days": 3054, "first": "2014-04-10", "last": "2026-09-21"},
    "denominators": {
        "high": {
            "weak": _den(27, (27, 27, 27), 27, [0, 162], 0, 1),
            "nonweak": _den(12, (12, 12, 12), 12, [0, 72], 0, 1),
            "out": _den(255, (255, 255, 255), 255, [0, 1530], 1, 12),
        },
        "small": {
            "weak": _den(27, (27, 27, 27), 27, [0, 162], 2, 0),
            "nonweak": _den(12, (12, 12, 12), 12, [0, 72], 0, 0),
            "out": _den(255, (245, 255, 245), 245, [12, 1530], 26, 2),
        },
    },
    "invalid_small_base": [
        "2021-04-30",
        "2021-07-09",
        "2021-09-10",
        "2021-12-24",
        "2022-05-27",
        "2022-08-26",
        "2023-01-06",
        "2024-07-19",
        "2024-12-13",
        "2025-04-11",
    ],
    "cash_high_base": ["2021-12-17"],
    "runs": {"axis": 38, "since_2021": 27, "with_j": 17},
    "clusters": [
        {"id": "2021-10-08", "weak": 1, "nonweak": 0, "period": "A"},
        {"id": "2022-01-25", "weak": 1, "nonweak": 0, "period": "A"},
        {"id": "2022-02-22", "weak": 2, "nonweak": 2, "period": "A"},
        {"id": "2022-06-15", "weak": 4, "nonweak": 2, "period": "A"},
        {"id": "2022-09-26", "weak": 2, "nonweak": 3, "period": "A"},
        {"id": "2023-10-20", "weak": 2, "nonweak": 0, "period": "A"},
        {"id": "2024-08-05", "weak": 1, "nonweak": 0, "period": "B"},
        {"id": "2024-09-04", "weak": 2, "nonweak": 3, "period": "B"},
        {"id": "2024-11-13", "weak": 1, "nonweak": 0, "period": "B"},
        {"id": "2024-12-20", "weak": 1, "nonweak": 0, "period": "B"},
        {"id": "2026-03-04", "weak": 4, "nonweak": 0, "period": "B"},
        {"id": "2026-07-02", "weak": 6, "nonweak": 2, "period": "B"},
    ],
    "clusters_by_situ": {
        "weak": {"all": 12, "A": 6, "B": 6, "cross": 0},
        "nonweak": {"all": 5, "A": 3, "B": 2, "cross": 0},
    },
    "hand": {
        "first_dd": "2021-10-08",
        "first_diff": {"high": "2021-10-08", "small": "2021-10-08"},
    },
    "repro_valid": {
        "high": {"base": 294, "alt": 294, "cost40": 294},
        "small": {"base": 284, "alt": 294, "cost40": 284},
    },
}

# ── 공식 실행 고정값(판정 §4 · 기존 계약) ─────────────────────────────────────────────────
# 공식 계산이 끝나면 실행 ID · run.json 해시를 등록 → 등록 뒤 run · lock 은 입력 전에 거절.
RUN_ANCHOR: dict[str, str] = {
    "run": "20261219T131159Z_8f30839f",
    "run_json_sha256": "ae0f8b9160e29cb3db0213c7c5ae357ca8f73367373ffc0341a52a7a570add96",
}
