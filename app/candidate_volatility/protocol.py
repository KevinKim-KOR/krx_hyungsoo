"""POC7-09 고정 설정 · 판정 값 · 잠금 대상 코드 — PLAN V1 §3 · §4(설계자 PLAN 판정 2026-12-02 · M1 ~ M15).

```text
입력   봉인 KRX krx_etf_universe_v1(POC7-01 · 03 · 05 · 07 과 같은 판) · 주 기록 = POC7-05 `weeks.week_record`
기존식 범위(많이 오른 · 소폭 오른)마다 비교 가능 후보의 1개월 수익률 위 3(POC7-05 그대로)
변동성 기존 1 → 2 → 3위 순서로 원래 3개 밖 차순위 후보 중 |1개월 차이| ≤ 1.00%p 인 가장 가까운 하나와 짝
       → 같은 날짜 일간 수익률(무거래 구간은 양쪽에서 뺌)의 모집단 표준편차가 엄밀히 낮으면 바꿈
       공통 일간 날짜 < 예정 일간 날짜의 80% · 짝 없음 · 같음 = 기존 후보
평가   신호 다음 거래일 합성 시가 → 5거래일 뒤 시가 · 편입 · 청산 각 20bp · 기본 / 대안 결측(POC7-03)
       하락폭 = 원금 대비(편입 비용 포함 보유 중 종가 5개 + 청산 비용 포함 마지막 시가) · 현금 자리 = 1
판정   범위마다 공통 유효 주(수익 · 하락폭 모두 산출)에서: 자료 기준 → 평균 → 95% 하한 · 대안 결측도(M14)
```
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Any, Optional

from app.candidate_compare import protocol as CP
from app.candidate_scoring import protocol as SP
from app.entry_timing import protocol as EP

CheckRequired = SP.CheckRequired
PROTOCOL_ID = "poc7-09-v1"
SCHEMA = {
    "count": "poc7_09_count_v1",
    "lock": "poc7_09_lock_v1",
    "run": "poc7_09_run_v1",
    "report": "poc7_09_report_v1",
    "archive": "poc7_09_archive_v1",
    "verify": "poc7_09_verify_v1",
    "check": "poc7_09_check_v1",
}
REPO = SP.REPO
ROOT = REPO / "state" / "ml" / "research" / "poc7_09"
REF_ROOT = SP.ROOT  # POC7-05 연구 폴더(AC1 대조 · 읽기만)
REF = {"lock": "20261128T004257Z_9b2b78d5", "run": "20261128T004406Z_e736f685"}

RANGES = SP.RANGES
BENCH = SP.BENCH
N_PICK = SP.N_PICK
HOLD_DAYS = SP.HOLD_DAYS
OFFICIAL = "confirm"  # 공식 회고 확인 구간(판정 M1) · 나머지 구간 = 같은 규칙의 참고
SPANS = dict(SP.SPANS)
SUBS = SP.SUBS
COST, ALT_COST = SP.COST, SP.ALT_COST
# 결측 처리 · 비용 — 기본 · 대안(판정 대상) · 0bp · 40bp(민감도 참고)
KEYS = {
    "base": (COST, False),
    "alt": (COST, True),
    "cost0": (0.0, False),
    "cost40": (ALT_COST, False),
}

# ── 판정으로 확정한 값(설계자 PLAN 판정 2026-12-02) — 결과를 본 뒤 바꾸지 않는다 ─────────────
TAU = Fraction(1, 100)  # M2 · 1개월 수익률 절대 차이 1.00%p 이하(경계 포함)
DAILY_SHARE = Fraction(4, 5)  # M5 · 공통 일간 날짜 ≥ 예정 일간 날짜의 80%
LOSS_MAX = 0.0005  # M10 · 비용 후 수익 차이 허용 하한 = −0.05%p/주
GAIN_MIN = 0.0005  # M10 · 하락폭 개선 최소 = +0.05%p/주
COMMON_SHARE_MIN = Fraction(4, 5)  # M10 · 공통 유효 주 ≥ 예정 주의 80%
CHANGED_MIN = 26  # M10 · 공통 유효 주 중 후보가 달라진 주
UNCONFIRMED_MAX = 0.05  # M10 · 미확인 자리 비율(두 묶음 자리 합 분모)
DECIDED = {
    "tau": "1/100",
    "daily_share": "4/5",
    "loss_max": 0.0005,
    "gain_min": 0.0005,
    "common_share_min": "4/5",
    "changed_min": 26,
    "unconfirmed_max": 0.05,
    "no_trade": "exclude_interval_both",
    "official_span": "confirm",
    "keys": {
        "base": [0.002, False],
        "alt": [0.002, True],
        "cost0": [0.0, False],
        "cost40": [0.004, False],
    },
}


def working_values() -> dict[str, Any]:
    """지금 쓰는 판정 값 — `DECIDED`(PLAN 판정 값)와 같아야 잠금 · 실행한다."""
    return {
        "tau": f"{TAU.numerator}/{TAU.denominator}",
        "daily_share": f"{DAILY_SHARE.numerator}/{DAILY_SHARE.denominator}",
        "loss_max": LOSS_MAX,
        "gain_min": GAIN_MIN,
        "common_share_min": f"{COMMON_SHARE_MIN.numerator}/{COMMON_SHARE_MIN.denominator}",
        "changed_min": CHANGED_MIN,
        "unconfirmed_max": UNCONFIRMED_MAX,
        "no_trade": "exclude_interval_both",
        "official_span": OFFICIAL,
        "keys": {k: [c, alt] for k, (c, alt) in KEYS.items()},
    }


def check_decided() -> None:
    if working_values() != DECIDED:
        raise CheckRequired(
            "판정 값이 PLAN 판정으로 확정한 값과 다름 — 잠금 · 실행 거부"
        )


VERDICTS = {
    "UNDECIDABLE": "판정 불가",
    "NOT_OBSERVED": "추가 효용 미관측",
    "CANDIDATE": "연구 후보",
    "RETRO": "회고 설명",
}
WHY = {
    "LOWER": "대체 후보 변동성이 더 낮아 교체",
    "HIGHER": "대체 후보 변동성이 더 높아 유지",
    "EQUAL": "변동성이 같아 유지",
    "SHORT": "공통 일간 자료 부족으로 유지",
    "NO_PAIR": "허용 차이 안 짝 없음으로 유지",
}
PRICE_NOTE = (
    "봉인 KRX 기준가 연결 가격 모의 · 분배금 현금흐름 별도 계상 없음 · 비용 후 · 실제 계좌 성과 아님 · "
    "확인 구간(2021 ~ 2026-08)은 회고 확인(POC7-03 · 05 · 07 에서 이미 본 기간) · 운영 채택 아님"
)

# 분모(선정까지 · 가격 평가 전) — count 명령 실측을 적는다. lock 이 다시 세어 다르면 멈춘다.
# count 20261202T015310Z_e3fadfa6(2026-12-02 KST · 봉인 krx_etf_universe_v1)
# 선정 · 짝 · 변동성 비교까지 · 수익 · 하락폭 미계산
# weeks = POC7-05 EXPECTED 와 같음(확인 294 · 탐색 358 · 교체 분모 293 · 353)
EXPECTED: Optional[dict[str, Any]] = {
    "pairs": {
        "confirm": {
            "high": {
                "enough": 224,
                "equal": 0,
                "no_trade_cut": 1,
                "no_trade_cut_short": 0,
                "no_trade_cut_swaps": 1,
                "paired": 224,
                "paired_weeks": 169,
                "short": 0,
                "slots": 882,
                "swap_weeks": 113,
                "swaps": 144,
                "weeks": 294,
            },
            "small": {
                "enough": 818,
                "equal": 0,
                "no_trade_cut": 98,
                "no_trade_cut_short": 56,
                "no_trade_cut_swaps": 22,
                "paired": 874,
                "paired_weeks": 293,
                "short": 56,
                "slots": 882,
                "swap_weeks": 249,
                "swaps": 428,
                "weeks": 294,
            },
        },
        "explore": {
            "high": {
                "enough": 311,
                "equal": 0,
                "no_trade_cut": 64,
                "no_trade_cut_short": 31,
                "no_trade_cut_swaps": 13,
                "paired": 342,
                "paired_weeks": 254,
                "short": 31,
                "slots": 1062,
                "swap_weeks": 149,
                "swaps": 173,
                "weeks": 354,
            },
            "small": {
                "enough": 848,
                "equal": 0,
                "no_trade_cut": 333,
                "no_trade_cut_short": 207,
                "no_trade_cut_swaps": 75,
                "paired": 1055,
                "paired_weeks": 354,
                "short": 207,
                "slots": 1062,
                "swap_weeks": 295,
                "swaps": 473,
                "weeks": 354,
            },
        },
    },
    "weeks": {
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
        "explore": {
            "boundary": 2,
            "first": "2014-02-07",
            "high": {
                "few_weeks": 4,
                "missing": 265,
                "n_comp_min": 0,
                "n_range_min": 30,
                "turn_pairs": 353,
            },
            "high_negative_weeks": 20,
            "immature": 0,
            "lag_short": 5,
            "last": "2020-12-18",
            "overlap_weeks": 99,
            "scheduled": 358,
            "small": {
                "few_weeks": 4,
                "missing": 382,
                "n_comp_min": 0,
                "n_range_min": 11,
                "turn_pairs": 353,
            },
            "weeks": 365,
        },
    },
}

# 잠금 해시 대상 = 계산 경로 파일만(PLAN §6 · 기록 · 글 · 명령 파일은 실행 때 보관만)
CODE_FILES = (
    "app/candidate_volatility/__init__.py",
    "app/candidate_volatility/protocol.py",
    "app/candidate_volatility/select.py",
    "app/candidate_volatility/evaluate.py",
    "app/candidate_volatility/study.py",
    "app/candidate_volatility/flow.py",
    "app/candidate_scoring/protocol.py",
    "app/candidate_scoring/score.py",
    "app/candidate_scoring/weeks.py",
    "app/candidate_compare/population.py",
    "app/candidate_compare/study.py",
    "app/candidate_compare/rules.py",
    "app/candidate_compare/protocol.py",
    "app/krx_sealed_reader.py",
    "app/entry_timing/data.py",
    "app/entry_timing/protocol.py",
    "app/entry_timing/study.py",
    "app/entry_timing/weekly.py",
    "app/entry_timing/classify.py",
)
# 실행 때 당시 코드로 보관하는 나머지(잠금 해시 밖 · 기록 · 글 · 명령 · 기반 도구)
ARCHIVE_EXTRA = (
    "app/candidate_volatility/records.py",
    "app/candidate_volatility/report.py",
    "scripts/run_candidate_volatility.py",
    "app/candidate_scoring/records.py",
    "app/candidate_compare/flow.py",
    "app/candidate_compare/report.py",
    "app/ml_evidence/store.py",
    "app/ml_baseline_snapshot.py",
    "app/__init__.py",
    "app/candidate_compare/__init__.py",
    "app/candidate_scoring/__init__.py",
    "app/entry_timing/__init__.py",
    "app/ml_evidence/__init__.py",
)


@dataclass(frozen=True)
class Config:
    """경로 · 기간 묶음. 시험은 tmp 경로 · 짧은 기간 · 자기 기대값을 넣는다(라이브 DB 를 열지 않는다)."""

    db: Path = EP.DB
    version: str = EP.VERSION
    file_sha: Optional[str] = EP.FILE_SHA
    content_sha: Optional[str] = EP.CONTENT_SHA
    root: Path = ROOT
    ref_root: Path = REF_ROOT
    repo: Path = REPO
    spans: dict = field(default_factory=lambda: dict(SPANS))
    subs: tuple = SUBS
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
            confirm_start=self.spans[OFFICIAL][0],
            expected=None,
        )


def recipe(cfg: Config) -> dict[str, Any]:
    """결과 전 잠금 설정 — 실행 · 검산이 같은 값을 쓴다."""
    return {
        "protocol": PROTOCOL_ID,
        "decided": working_values(),
        "base": "범위 비교 가능 후보(1 · 2 · 4주 전 순위 모두 있음) 1개월 내림차순 · 같으면 종목코드 · 위 3(POC7-05)",
        "pairing": "기존 1 → 2 → 3위 순서로, 기존 3개 밖 비교 가능 후보 중 아직 짝짓지 않았고 "
        "|1개월 차이| ≤ τ(경계 포함 · 분수 비교)인 가장 가까운 하나 · 차이가 같으면 순위가 높은 후보",
        "daily": "같은 1개월 창의 일간 수익률 float(I[t]) / float(I[t−1]) − 1 · t − 1 · t 모두 행 · 같은 구간 · 유효 "
        "연결 종가 · 거래량 > 0 · 짝의 두 종목 교집합",
        "enough": "공통 날짜 n_c · 예정 n_s = i − s · 5 n_c ≥ 4 n_s",
        "volatility": "모집단 표준편차 · 평균 · 제곱 편차 합 = 입력 부동소수의 정확한 분수 · 대체 후보가 엄밀히 낮을 때만 교체",
        "entry": "신호 다음 거래일 합성 시가(O*)",
        "exit": f"편입일 = 0일 · {HOLD_DAYS}거래일 뒤 합성 시가",
        "availability": CP.AVAILABILITY,
        "costs": {k: v[0] for k, v in KEYS.items()},
        "missing": "POC7-03 PLAN 판정 §2(기본 = 미확인 자리가 있으면 그 범위 · 주 두 묶음 평가 불가 · "
        "대안 = 현금 · 참고 평가액)",
        "drawdown": "원금 1 · 세 자리 1/3 · 보유 중 종가 e1 ~ e2 − 1 = I[t] ÷ O*[e1] ÷ (1 + c) · "
        "마지막 = X(1 − c) ÷ (O*[e1](1 + c)) · 현금 = 1 · max(0, 1 − 가장 낮은 묶음 가치)",
        "common": "범위 · 결측 처리마다 두 묶음 수익 · 하락폭이 모두 산출된 주(판정 M9)",
        "turnover": "바로 앞 신호 주(그 범위 선정 OK)의 목록에서 빠진 종목 수 · 앞 주가 아니면 없음(POC7-05)",
        "turn_cost": "교체 수 차이 × 편도 비용률 × 2 ÷ 3(참고 · 판정 M15)",
        "spans": cfg.spans,
        "official": OFFICIAL,
        "subs": [list(s) for s in cfg.subs],
        "bootstrap": {
            "block_weeks": EP.BLOCK_WEEKS,
            "draws": EP.DRAWS,
            "seed": EP.SEED,
            "function": "app.entry_timing.study.bootstrap(POC7-01 · 03 · 05 · 07 과 같음)",
        },
        "order": "판정 불가 → 추가 효용 미관측(평균) → 연구 후보(95% 하한) → 회고 설명 · "
        "연구 후보는 기본 · 대안 결측 모두일 때만(판정 M14)",
        "price_note": PRICE_NOTE,
    }
