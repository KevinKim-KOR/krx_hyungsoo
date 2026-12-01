"""POC7-07 고정 설정 · 판정 수치 · 코드 해시 대상 — PLAN V1 §0-2(설계자 PLAN 판정 2026-11-30).

```text
입력   봉인 KRX krx_etf_universe_v1(POC7-01 · 03 · 05 와 같은 판) · 주 기록 = POC7-05 `weeks.week_record`
방식   1개월 순위 · 고정 순위 개선 비중 25 · 50 · 75%(k = 4주) · 재선택(그 주에 고른 하나)
창     기준 주 t(그 주 마지막 거래일 마감 15:30) 앞 신호 주 중 청산일 X ≤ t 인 최근 52개 = 예정 자리
       쓰는 주 = 결과 사용 가능(X 다음 거래일 08:00 ≤ t 15:30) · 주 OK · 두 범위 선정 OK ·
       두 범위 네 묶음 모두 기본 결측 규칙으로 평가됨
선택   가중치마다 범위별 Δ(그 묶음 − 1개월 순위 · 비용 후 · 같은 종목 집합 = 0) 평균 → 두 범위 같은 비중
       쓰는 주 < 42 = 50% 기본값 · 동률 = 최고 점수에서 1e-12 이내 → 50 → 25 → 75%
평가   확인 구간 2021-01-08 ~ 2026-08-21 · 범위마다 네 묶음 공통 주 · 대안 결측 = 그 규칙의 공통 주 · 40bp = 기본과 같은 주
판정   범위마다: 자료 기준 → 두 비교 중 하나라도 Δ ≤ 0 = 추가 효용 미관측 → 연구 후보 조건(26주 = 재선택 ≠ 50:50 한 번)
       → 회고 설명(모두 '회고 확인')
```
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from app.candidate_compare import protocol as CP
from app.candidate_scoring import protocol as SP
from app.entry_timing import protocol as EP

CheckRequired = SP.CheckRequired
PROTOCOL_ID = "poc7-07-v1"
SCHEMA = {
    "count": "poc7_07_count_v1",
    "lock": "poc7_07_lock_v1",
    "run": "poc7_07_run_v1",
    "deltas": "poc7_07_deltas_v1",
    "report": "poc7_07_report_v1",
    "verify": "poc7_07_verify_v1",
    "check": "poc7_07_check_v1",
}
REPO = SP.REPO
ROOT = REPO / "state" / "ml" / "research" / "poc7_07"
REF_ROOT = SP.ROOT  # POC7-05 연구 폴더(AC1 대조 · 읽기만)
REF = {"lock": "20261128T004257Z_9b2b78d5", "run": "20261128T004406Z_e736f685"}

K = 4
COMBOS = tuple(SP.combo_id(w, K) for w in SP.GRID_W)  # w0.25_k4 · w0.5_k4 · w0.75_k4
DEFAULT = SP.combo_id(0.5, K)
TIE_ORDER = (SP.combo_id(0.5, K), SP.combo_id(0.25, K), SP.combo_id(0.75, K))
TIE_EPS = 1e-12
SCORE_UNIT = "비용 후 수익률 차이의 소수(0.01 = 1%p)"
WINDOW = 52
MIN_VALID = 42
BASE, ROLL = "base", "roll"
METHODS = (BASE,) + COMBOS
RANGES = SP.RANGES
KEYS = {
    "base": (SP.COST, False),
    "alt": (SP.COST, True),
    "cost40": (SP.ALT_COST, False),
}
# 비교 이름 → (실험 쪽, 기준 쪽) · 이웃 가중치(M7) = 고정 세 비중의 1개월 순위 대비
COMPARISONS = {
    "roll_base": (ROLL, BASE),
    "roll_fixed": (ROLL, DEFAULT),
    "w0.25_base": (COMBOS[0], BASE),
    "w0.5_base": (COMBOS[1], BASE),
    "w0.75_base": (COMBOS[2], BASE),
}
PAIRSET = "w0.5_base_pairset"  # 고정 50:50 − 1개월 순위를 POC7-05 두 묶음 주 집합에서(판정 §2)
CLOSE_AT, OPEN_AT, PUBLISH_AT = "15:30:00+09:00", "09:00:00+09:00", "08:00:00+09:00"
AVAILABILITY = CP.AVAILABILITY
SPANS = {
    "history": (
        "2014-01-01",
        "2020-12-31",
    ),  # 창 계산용('explore' 가 아님 = 탐색 끝 경계 없음)
    "confirm": ("2021-01-01", "2026-08-21"),  # 공식 비교
    "after": ("2026-08-22", "2026-12-31"),  # 확인 뒤 봉인 주(최신 주 창 계산용)
}
SUBS = SP.SUBS
VERDICTS = {
    "UNDECIDABLE": "판정 불가",
    "NOT_OBSERVED": "추가 효용 미관측",
    "CANDIDATE": "연구 후보",
    "RETRO": "회고 설명",
}
SLOT_STATES = {
    "USED": "사용",
    "NOT_YET": "결과 공개 전",
    "AFTER_SEALED": "봉인 자료 뒤(자료 시각 확인 불가)",
    "WEEK": "주 기록 없음(앞 시차 부족 등)",
    "FEW": "선정 부족",
    "PRICE": "가격 미확인",
}
PRICE_NOTE = (
    "비용 후 가격 모의 결과 — 봉인 KRX 기준가 연결 가격(분배금 미반영) · 실제 계좌 성과 아님 · "
    "확인 구간(2021 ~ 2026-08)은 회고 확인(POC7-03 · 05 에서 이미 본 기간) · 운영 채택 아님"
)

# 분모(선정까지 · 가격을 보기 전) — count 명령 실측을 적는다. lock 이 다시 세어 다르면 멈춘다.
# count 20261130T151648Z_983f304d(2026-12-01 KST · 봉인 krx_etf_universe_v1 · 가격 평가 없음)
EXPECTED: Optional[dict[str, Any]] = {
    "weeks": {
        "after": {
            "boundary": 0,
            "first": "2026-08-28",
            "high": {
                "few_weeks": 0,
                "missing": 1,
                "n_comp_min": 29,
                "n_range_min": 30,
                "turn_pairs": 2,
            },
            "high_negative_weeks": 0,
            "immature": 1,
            "lag_short": 0,
            "last": "2026-09-11",
            "overlap_weeks": 0,
            "scheduled": 3,
            "small": {
                "few_weeks": 0,
                "missing": 12,
                "n_comp_min": 174,
                "n_range_min": 178,
                "turn_pairs": 2,
            },
            "weeks": 4,
        },
        "confirm": {
            "boundary": 0,
            "first": "2021-01-08",
            "high": {
                "few_weeks": 0,
                "missing": 271,
                "n_comp_min": 24,
                "n_range_min": 30,
                "turn_pairs": 293,
            },
            "high_negative_weeks": 5,
            "immature": 0,
            "lag_short": 0,
            "last": "2026-08-21",
            "overlap_weeks": 17,
            "scheduled": 294,
            "small": {
                "few_weeks": 0,
                "missing": 913,
                "n_comp_min": 11,
                "n_range_min": 11,
                "turn_pairs": 293,
            },
            "weeks": 294,
        },
        "history": {
            "boundary": 0,
            "first": "2014-02-07",
            "high": {
                "few_weeks": 4,
                "missing": 265,
                "n_comp_min": 0,
                "n_range_min": 30,
                "turn_pairs": 355,
            },
            "high_negative_weeks": 20,
            "immature": 0,
            "lag_short": 5,
            "last": "2020-12-30",
            "overlap_weeks": 99,
            "scheduled": 360,
            "small": {
                "few_weeks": 4,
                "missing": 386,
                "n_comp_min": 0,
                "n_range_min": 11,
                "turn_pairs": 355,
            },
            "weeks": 365,
        },
    },
    "window": {
        "not_yet": [
            ["2023-10-06", "2023-09-22"],
            ["2025-01-31", "2025-01-17"],
            ["2025-02-07", "2025-01-24"],
            ["2025-10-17", "2025-10-02"],
        ],
        "short": 0,
        "weeks": 294,
    },
}

CODE_FILES = (
    "app/candidate_rolling/__init__.py",
    "app/candidate_rolling/protocol.py",
    "app/candidate_rolling/window.py",
    "app/candidate_rolling/study.py",
    "app/candidate_rolling/records.py",
    "app/candidate_rolling/flow.py",
    "scripts/run_candidate_rolling.py",
    "app/candidate_scoring/protocol.py",
    "app/candidate_scoring/score.py",
    "app/candidate_scoring/weeks.py",
    "app/candidate_scoring/evaluate.py",
    "app/candidate_compare/population.py",
    "app/candidate_compare/study.py",
    "app/candidate_compare/rules.py",
    "app/candidate_compare/protocol.py",
    "app/krx_sealed_reader.py",
    "app/entry_timing/data.py",
    "app/entry_timing/protocol.py",
    "app/entry_timing/study.py",
    "app/entry_timing/weekly.py",
)


@dataclass(frozen=True)
class Config:
    """경로 · 고정값 묶음. 시험은 tmp 경로 · 작은 창 · 자기 기대값을 넣는다(라이브 DB 를 열지 않는다)."""

    db: Path = EP.DB
    version: str = EP.VERSION
    file_sha: Optional[str] = EP.FILE_SHA
    content_sha: Optional[str] = EP.CONTENT_SHA
    root: Path = ROOT
    ref_root: Path = REF_ROOT
    repo: Path = REPO
    spans: dict = field(default_factory=lambda: dict(SPANS))
    subs: tuple = SUBS
    window: int = WINDOW
    min_valid: int = MIN_VALID
    expected: Optional[dict] = field(default_factory=lambda: EXPECTED)

    def scoring(self) -> SP.Config:
        """POC7-05 주 기록 · 봉인 읽기에 넘길 설정(기간 · 하위 기간 · 봉인 경로)."""
        return SP.Config(
            db=self.db,
            version=self.version,
            file_sha=self.file_sha,
            content_sha=self.content_sha,
            root=self.root,
            repo=self.repo,
            spans=dict(self.spans),
            subs=self.subs,
            confirm_start=self.spans["confirm"][0],
            expected=None,
        )


def recipe(cfg: Config) -> dict[str, Any]:
    """결과 전 잠금 설정 — 실행 · 검산이 같은 값을 쓴다."""
    return {
        "protocol": PROTOCOL_ID,
        "methods": {
            BASE: "범위 공통 후보군 1개월 내림차순 · 같으면 종목코드 · 위 3(POC7-05 기존식)",
            "fixed": "(1 − w) × 월간 점수 + w × 4주 순위 개선 점수 · w ∈ {0.25 · 0.5 · 0.75}(POC7-05 실험식)",
            ROLL: "그 주에 고른 w 의 3개(두 범위 같은 w)",
        },
        "combos": list(COMBOS),
        "default": DEFAULT,
        "window": cfg.window,
        "min_valid": cfg.min_valid,
        "schedule": "기준 주 t 앞 신호 주 중 청산일 X ≤ t(X 09:00 < t 15:30)인 최근 window 개",
        "available": "X 다음 거래일 08:00 ≤ t 15:30(공표 가정) · X = t 이면 결과 공개 전(빈 자리)",
        "used": "결과 사용 가능 · 주 OK · 두 범위 선정 OK · 두 범위 네 묶음 모두 기본 결측 규칙으로 평가됨(M2)",
        "score": "가중치마다 범위별 Δ 평균(창 안 오래된 주부터 더함) → 두 범위 평균의 평균",
        "score_unit": SCORE_UNIT,
        "tie": {
            "eps": TIE_EPS,
            "order": list(TIE_ORDER),
            "rule": "최고 점수에서 eps 이내 → 순서",
        },
        "short": f"쓰는 주 < min_valid = {DEFAULT}(자료 부족으로 기본값 사용)",
        "basket": "종목코드 순으로 넘겨 계산(같은 세 종목 = 같은 수익) · POC7-03 study.basket",
        "evaluation": {
            "base": "범위마다 네 묶음 모두 기본 결측으로 평가된 주",
            "alt": "범위마다 네 묶음 모두 대안 결측으로 평가된 주(선택값은 기본 규칙 그대로)",
            "cost40": "기본과 같은 주(비용만 다름)",
            PAIRSET: "1개월 순위 · 고정 50:50 두 묶음이 평가된 주(POC7-05 주 집합)",
        },
        "comparisons": {k: list(v) for k, v in COMPARISONS.items()},
        "turnover": "각 방식의 직전 신호 주 대비 새로 들어온 종목 수 · 분모 = 연속 예정 신호 주가 모두 그 범위 선정 OK",
        "diff_weeks_rule": "연구 후보의 26주 = 재선택과 고정 50:50 의 후보 집합이 달랐던 유효 주(결측 처리마다 그 평가 주)",
        "availability": AVAILABILITY,
        "times": {"close": CLOSE_AT, "exit_open": OPEN_AT, "publish": PUBLISH_AT},
        "costs": {
            "base": SP.COST,
            "reference": SP.ALT_COST,
            "legs": "편입 · 청산 각각",
        },
        "spans": cfg.spans,
        "subs": [list(s) for s in cfg.subs],
        "bootstrap": {
            "block_weeks": EP.BLOCK_WEEKS,
            "draws": EP.DRAWS,
            "seed": EP.SEED,
            "function": "app.entry_timing.study.bootstrap(POC7-01 · 03 · 05 와 같음)",
        },
        "criteria": {
            "valid_share_min": SP.VALID_SHARE_MIN,
            "unconfirmed_share_max": SP.UNCONFIRMED_SHARE_MAX,
            "unconfirmed_scope": "공통 주 필터 전의 예정 주 · 비교하는 두 묶음의 자리",
            "gain_min": SP.GAIN_MIN,
            "sub_wins_min": SP.SUB_WINS_MIN,
            "diff_weeks_min": SP.DIFF_WEEKS_MIN,
            "turn_more_max": SP.TURN_MORE_MAX,
            "order": "판정 불가 → 추가 효용 미관측(두 비교 중 하나라도 Δ ≤ 0) → 연구 후보(두 비교 · 대안도) → 회고 설명",
        },
        "top_exclude": SP.TOP_EXCLUDE,
    }
