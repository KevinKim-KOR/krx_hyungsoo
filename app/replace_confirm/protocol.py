"""POC7-15 고정값 · 판정 수치 · 분모 기대값 · 설정(PLAN V1 §2 ~ §6 · 설계자 PLAN 판정 2026-12-06).

```text
A        KODEX 200(069500) · 매주 모의 보유
B        신호일 전체 후보 P(POC7-03 population · 1개월 내림차순 → 종목코드)의 상위 30 에서 A 를 뺀 첫 종목
선택     월간 우위 = 1개월 차이 > 0 → B · 최근 우위 추가 = 1개월 차이 > 0 이고 5거래일 차이 > 0 → B
시점     신호일(ISO 주 마지막 거래일) 종가까지로 선택 고정 → 다음 거래일 합성 시가 시작 → 같은 주 마지막 거래일 연결 종가 평가
비용     A 유지 0 · B 교체 = k(c) × B 평가배수 · k(c) = (1 − c) ÷ (1 + c) · c = 0 · 0.002 · 0.004
판정     공식 구간(2021-01-08 ~ 2026-08-21 신호)만 · 참고 구간(2014 ~ 2020 · 평가일까지 2020년 안)은 판정 없음
```
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from app.candidate_compare import protocol as CP
from app.entry_timing import protocol as EP

CheckRequired = EP.CheckRequired

PROTOCOL_ID = "poc7-15-v1"
SCHEMA = {
    "count": "poc7_15_count_v1",
    "lock": "poc7_15_lock_v1",
    "run": "poc7_15_run_v1",
    "report": "poc7_15_report_v1",
    "weeks": "poc7_15_weeks_v1",
    "archive": "poc7_15_archive_v1",
    "verify": "poc7_15_verify_v1",
}
REPO = EP.REPO
ROOT = REPO / "state" / "ml" / "research" / "poc7_15"

A = CP.BENCH  # 069500
TOP_N = 30
LOOKBACK_1M = CP.LOOKBACK_1M  # 30일(운영 1개월 규칙)
RECENT_DAYS = 5  # 신호일 5거래일 전 종가 → 신호일 종가
COSTS = (("c0", 0.0), ("c20", 0.002), ("c40", 0.004))
BASE = "c20"
OFFICIAL, REFERENCE = "official", "reference"
SPANS = {
    OFFICIAL: ("2021-01-01", "2026-08-21"),
    REFERENCE: ("2014-01-01", "2020-12-31"),
}
SUBS = CP.SUBS  # 2021–22 · 2023–24 · 2025–26/08

VALID_NUM, VALID_DEN = 4, 5  # 공통 유효 주 ≥ 예정 주의 80%(정수 비교 · 같은 값 충족)
CHANGE_MIN = 26
GAIN_MIN = 0.0005  # 주당 +0.05%p(비율)
SUB_WINS_MIN = 2
VERDICTS = {
    "UNDECIDABLE": "판정 불가",
    "NOT_OBSERVED": "추가 효용 미관측",
    "CANDIDATE": "연구 후보",
    "RETRO": "회고 설명",
}
CRITERIA = (
    ("d20_gain", "20bp D ≥ +0.05%p/주"),
    ("d20_lo", "20bp D 95% 하한 > 0"),
    ("g20", "20bp G ≥ 0(표본 평균)"),
    ("subs", "하위 세 기간 중 둘 이상 20bp D > 0"),
    ("d40", "40bp D > 0"),
    ("g40", "40bp G ≥ 0"),
    ("d0", "0bp D > 0(거래비용 0bp 연결가격 비교)"),
)
PRICE_NOTE = "봉인 KRX 기준가 연결 가격 모의 · 분배금 현금흐름 별도 계상 없음"
ZERO_NAME = "거래비용 0bp 연결가격 비교"
AVAILABILITY = (
    "신호일 자료 = KRX OPEN API 공개 일정상 다음 거래일 08:00(공식 FAQ) · 시작 = 같은 날 09:00 시가 · "
    "과거 각 주의 실제 수신 시각과 정정 이력은 미확인 · 봉인 판 값 = 당시 공개 값으로 가정"
)
SCOPE = "한 주의 선택과 평가 · 매주 A 로 다시 시작(연속 보유 장부 아님) · 회고 확인 · 운영 채택 아님"

# 잠금 대상 = 실행 경로가 불러오는 계산 코드(시험이 하위 프로세스로 빠짐 없음을 확인)
CODE_FILES = (
    "app/__init__.py",
    "app/replace_confirm/__init__.py",
    "app/replace_confirm/protocol.py",
    "app/replace_confirm/study.py",
    "app/replace_confirm/flow.py",
    "app/candidate_compare/__init__.py",
    "app/candidate_compare/population.py",
    "app/candidate_compare/protocol.py",
    "app/candidate_compare/rules.py",
    "app/candidate_compare/flow.py",
    "app/candidate_compare/report.py",
    "app/candidate_compare/study.py",
    "app/entry_timing/__init__.py",
    "app/entry_timing/classify.py",
    "app/entry_timing/data.py",
    "app/entry_timing/protocol.py",
    "app/entry_timing/study.py",
    "app/entry_timing/weekly.py",
    "app/krx_sealed_reader.py",
    "app/ml_baseline_snapshot.py",
    "app/ml_evidence/__init__.py",
    "app/ml_evidence/store.py",
)
# 보관만(잠금 해시 밖 · 결과 뒤 검산 쪽 정정 허용)
ARCHIVE_EXTRA = (
    "app/replace_confirm/verify.py",
    "app/replace_confirm/crosscheck.py",
    "app/candidate_compare/recompute_weeks.py",
    "scripts/run_replace_confirm.py",
)

# 분모 기대값 — count 실측(선정 시점 값 · 행 존재 여부만 · 결과 전 고정). lock · run 이 다시 세어 다르면 멈춘다.
# count 20261205T181820Z_be91947f(2026-12-06 KST) 의 counts 그대로
EXPECTED: Optional[dict[str, Any]] = {
    "official": {
        "a_in_top": 0,
        "change": 56,
        "change_by_sub": [17, 21, 18],
        "common": 294,
        "first": "2021-01-08",
        "hold_days": {"1": 2, "2": 4, "3": 11, "4": 47, "5": 230},
        "holds": {},
        "last": "2026-08-21",
        "monthly_swaps": 294,
        "recent_swaps": 238,
        "same_b_as_prev": 101,
        "scheduled": 294,
        "status": {"SELECTED": 294},
        "weeks": 294,
    },
    "reference": {
        "a_in_top": 7,
        "change": 70,
        "change_by_sub": None,
        "common": 357,
        "first": "2014-02-07",
        "hold_days": {"2": 8, "3": 13, "4": 50, "5": 286},
        "holds": {"091230:NO_TRADE_START": 1, "161550:NO_TRADE_START": 1},
        "last": "2020-12-24",
        "monthly_swaps": 357,
        "recent_swaps": 287,
        "same_b_as_prev": 122,
        "scheduled": 359,
        "status": {"BOUNDARY": 1, "NO_WINDOW": 5, "SELECTED": 359},
        "weeks": 365,
    },
}
# 판정서 §4 · PLAN §2 가 적은 공식 구간 분모(코드 count 와 따로 · 잠금 때 기대값과 대조 — 붙여 넣기 자기 확인 방지)
DECIDED: Optional[dict[str, dict[str, Any]]] = {
    OFFICIAL: {
        "scheduled": 294,
        "common": 294,
        "change": 56,
        "change_by_sub": [17, 21, 18],
    },
}


@dataclass(frozen=True)
class Config:
    """경로 · 고정값 묶음. 시험은 tmp 경로와 자기 기대값을 넣는다(라이브 DB 를 열지 않는다)."""

    db: Path = EP.DB
    version: str = EP.VERSION
    file_sha: Optional[str] = EP.FILE_SHA
    content_sha: Optional[str] = EP.CONTENT_SHA
    root: Path = ROOT
    repo: Path = REPO
    spans: dict = field(default_factory=lambda: dict(SPANS))
    subs: tuple = SUBS
    expected: Optional[dict] = field(default_factory=lambda: EXPECTED)
    decided: Optional[dict] = field(default_factory=lambda: DECIDED)

    def compare(self) -> CP.Config:
        """봉인 읽기(POC7-03 `population.load` · 검산 `recompute_weeks.Src`)에 넘길 설정 — 경로 · 해시만."""
        return CP.Config(
            db=self.db,
            version=self.version,
            file_sha=self.file_sha,
            content_sha=self.content_sha,
            root=self.root,
            repo=self.repo,
            expected=None,
        )


def k_of(c: float) -> float:
    return (1.0 - c) / (1.0 + c)


def recipe(cfg: Config) -> dict[str, Any]:
    """결과 전 잠금 설정 — 실행 · 검산이 같은 값을 쓴다(PLAN §2 ~ §6 · 판정 §1 · §2)."""
    return {
        "protocol": PROTOCOL_ID,
        "a": A,
        "population": "POC7-03 population.population(신호일 · 1개월 시작일 행 · 같은 가격 구간 · 연결값 유효 · "
        "그날 이름 제외 낱말 인버스 · 레버리지 · 2X · 2배 · 합성 · 선물) · 1개월 내림차순 → 종목코드",
        "b": f"P 의 1개월 상위 {TOP_N} 에서 {A} 를 뺀 첫 종목 · 없으면 세 경로 A 유지",
        "window_1m": f"신호일 − {LOOKBACK_1M}일 이후 첫 거래일 연결 종가 → 신호일 연결 종가(A · B 같은 날짜)",
        "recent": f"신호일 {RECENT_DAYS}거래일 전 연결 종가 → 신호일 연결 종가 · 같은 가격 구간 · 아니면 판단 자료 결측",
        "rules": {
            "keep": "A",
            "monthly": "1개월 차이 > 0 → B",
            "recent": "1개월 차이 > 0 이고 5거래일 차이 > 0 → B",
        },
        "timing": "신호일 = ISO 주 마지막 거래일 · 시작 = 다음 거래일 합성 시가 O* · 평가 = 같은 ISO 주 마지막 거래일 연결 종가 I",
        "start_ok": "그날 행 · 거래량 > 0 · 시가 > 0 · 고가 · 저가가 시가 · 종가를 감쌈 · 연결 관계 정상(POC7-01 exec_ok)",
        "end_ok": "평가일 행 · 시작일과 같은 가격 구간 · 연결 종가 유효",
        "hold": "선택에 쓰는 A 나 B 중 하나라도 시작 · 평가 근거가 없으면 그 주 세 경로 모두 공통 평가에서 뺌",
        "costs": dict(COSTS),
        "base_cost": BASE,
        "path_returns": "A 유지 = V_A − 1 · B 교체 = k(c) × V_B − 1 · V = I[평가] ÷ O*[시작] · 청산 비용 없음",
        "decompose": "선택이 갈린 주 D = (V_A − V_B) + (1 − k) × V_B",
        "spans": cfg.spans,
        "reference_end_rule": "참고 구간은 평가일까지 구간 끝 안인 주만(넘으면 BOUNDARY)",
        "subs": [list(s) for s in cfg.subs],
        "bootstrap": {
            "block_weeks": EP.BLOCK_WEEKS,
            "draws": EP.DRAWS,
            "seed": EP.SEED,
            "function": "app.entry_timing.study.bootstrap · 달력 자리 = 그 구간 예정 주(빈 자리 = 공통 평가 밖)",
        },
        "criteria": {
            "valid": f"공통 유효 주 × {VALID_DEN} ≥ 예정 주 × {VALID_NUM}",
            "change_min": CHANGE_MIN,
            "gain_min": GAIN_MIN,
            "sub_wins_min": SUB_WINS_MIN,
            "candidate": [c for c, _ in CRITERIA],
            "order": "판정 불가 → 20bp D ≤ 0 추가 효용 미관측 → 연구 후보(모두) → 회고 설명(못 미친 조건)",
        },
        "price_note": PRICE_NOTE,
        "availability": AVAILABILITY,
    }
