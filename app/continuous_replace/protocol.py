"""POC7-18 고정값 · 판정 수치 · 사전 기대값 · 설정(PLAN V1 §1 ~ §7 · 설계자 PLAN 판정 2026-12-08 §1 ~ §3).

```text
경로     계속 보유(069500 끝까지) · 월간 우위 교체(C ≠ H · C 1개월 − H 1개월 > 0)
         · 최근 우위까지 확인(위 + C 5거래일 − H 5거래일 > 0) — 차이 0 = 유지
후보 C   신호일 전체 후보 P(POC7-03 population · 1개월 내림차순 → 종목코드)의 상위 30 첫 종목
시점     신호일(ISO 주 마지막 거래일) 종가까지로 판단 고정 → 다음 거래일 합성 시가 O* 체결
체결     H 매도 · C 편입 둘 다 exec_ok · H 매도일 가격 구간 = 산 날 구간(판정 §3) · 아니면 교체 안 함
계좌     출발 = 첫 체결일 시가 직전 069500 평가액 100 · 현금 0 · 교체 = 매도 비용 V·c · 매수 대금 V·k(c)
         · 매수 비용 V·k(c)·c · k(c) = (1 − c) ÷ (1 + c) · 매일 가치 = 수량 × 연결 종가 · 청산 비용 없음
판정     20bp 최근 우위 − 계속 보유 연복리 차이(판정 §2 R1 ~ R5 · 순서)
```
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from app.candidate_compare import protocol as CP
from app.entry_timing import protocol as EP

CheckRequired = EP.CheckRequired

PROTOCOL_ID = "poc7-18-v1"
SCHEMA = {
    "count": "poc7_18_count_v1",
    "lock": "poc7_18_lock_v1",
    "run": "poc7_18_run_v1",
    "report": "poc7_18_report_v1",
    "weeks": "poc7_18_weeks_v1",
    "archive": "poc7_18_archive_v1",
    "verify": "poc7_18_verify_v1",
    "check": "poc7_18_check_v1",
}
REPO = EP.REPO
ROOT = REPO / "state" / "ml" / "research" / "poc7_18"

A = CP.BENCH  # 069500
TOP_N = 30
LOOKBACK_1M = CP.LOOKBACK_1M  # 30일(운영 1개월 규칙)
RECENT_DAYS = 5
START = 100.0
COSTS = (("c0", 0.0), ("c20", 0.002), ("c40", 0.004))
BASE, HIGH, ZERO = "c20", "c40", "c0"
PATHS = ("hold", "monthly", "recent")
PATH_NAMES = {
    "hold": "KODEX 200 계속 보유",
    "monthly": "월간 우위 교체",
    "recent": "최근 우위까지 확인",
}
SPAN = ("2021-01-01", "2026-08-21")
SUBS = CP.SUBS  # 신호일 기준 2021–22 · 2023–24 · 2025–26/08
SUB_NAMES = ("2021–22", "2023–24", "2025–26/08")
CASES = (
    ("first_switch", "2021-01-08", "첫 교체 주"),
    ("same_held", "2021-01-15", "거래 0 주(후보 = 현재 보유)"),
    ("recent_hold", "2021-10-15", "최근 우위 아님 · 유지 주"),
)

CHANGE_MIN = 26  # 최근 우위 경로 실제 모의 교체 최소 건수(판정 §2 순서 1)
CAGR_MIN = 0.026  # R1 · 20bp 연복리 차이 ≥ +2.60%p(사전 판단값)
MDD_ALLOW = 0.10  # R3 · 최근 우위 최대낙폭 ≤ 계속 보유 + 10.00%p(사전 판단값)
SUB_WINS_MIN = 2  # R4
K_TOL = 1e-9  # 비용 대조 V(c) ÷ V(0bp) ÷ k^n − 1 의 허용 상대 오차(계산 확인용 · 판정 값 아님)
VERDICTS = {
    "UNDECIDABLE": "판정 불가",
    "NOT_OBSERVED": "추가 효용 미관측",
    "CANDIDATE": "연구 후보",
    "RETRO": "회고 설명",
}
CRITERIA = (
    ("r1", "R1 · 20bp 연복리 차이 ≥ +2.60%p"),
    ("r2", "R2 · 20bp 주별 로그 차이 평균 95% 하한 > 0"),
    ("r3", "R3 · 20bp 최대낙폭 ≤ 계속 보유 + 10.00%p"),
    ("r4", "R4 · 하위 세 구간 중 둘 이상 20bp 연복리 차이 > 0"),
    ("r5", "R5 · 40bp 연복리 차이 > 0"),
)
REASONS = {
    "HOLD_PATH": "계속 보유 경로",
    "NO_CAND": "후보 없음",
    "SAME_HELD": "후보 = 현재 보유 · 거래 0",
    "H_1M_MISSING": "현재 보유 1개월 값 결측",
    "M_NOT_ADV": "1개월 우위 아님",
    "H_5D_MISSING": "현재 보유 5거래일 값 결측",
    "C_5D_MISSING": "후보 5거래일 값 결측",
    "R_NOT_ADV": "최근 5거래일 우위 아님",
    "BLOCKED": "시가 체결 불가 · 두 거래 보류",
    "SELL_SEG_BREAK": "매도 시가 가격 구간 끊김 · 교체 안 함",
    "SWITCH": "교체",
}
PRICE_NOTE = "봉인 KRX 기준가 연결 가격 모의 · 분배금 현금흐름 별도 계상 없음"
ZERO_NAME = "거래비용 0bp 연결가격 비교"
AVAILABILITY = (
    "신호일 자료 = KRX OPEN API 공개 일정상 다음 거래일 08:00(공식 FAQ) · 체결 = 같은 날 09:00 시가 · "
    "과거 각 주의 실제 수신 시각과 정정 이력은 미확인 · 봉인 판 값 = 당시 공개 값으로 가정"
)
SCOPE = (
    "보유와 수량을 실제 교체 때까지 이어 가는 연속 계좌 · 회고 확인 · 운영 채택 아님"
)
R2_NOTE = "이 회고 표본의 주별 로그 차이 평균에 대한 구간"

# 잠금 대상 = 실행 경로가 불러오는 계산 코드
CODE_FILES = (
    "app/__init__.py",
    "app/continuous_replace/__init__.py",
    "app/continuous_replace/protocol.py",
    "app/continuous_replace/study.py",
    "app/continuous_replace/summary.py",
    "app/continuous_replace/flow.py",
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
    "app/drawdown_allocation/__init__.py",
    "app/drawdown_allocation/account.py",
    "app/drawdown_allocation/protocol.py",
    "app/drawdown_reentry/__init__.py",
    "app/drawdown_reentry/protocol.py",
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
    "app/continuous_replace/verify.py",
    "app/continuous_replace/verify_calc.py",
    "app/continuous_replace/crosscheck.py",
    "app/replace_confirm/verify.py",
    "app/replace_confirm/crosscheck.py",
    "app/candidate_compare/recompute_weeks.py",
    "scripts/run_continuous_replace.py",
)

# 사전 기대값 — count 실측(선정 시점 값 · 행 · 체결 가능 · 가격 구간만 · 결과 전 고정). lock · run 이 다시 세어 다르면 멈춘다.
# count 20261208T021401Z_9a7b7665(2026-12-08 KST · 반박 검토 M2 로 하위 구간별 이유 추가) 의 counts 그대로
EXPECTED: Optional[dict[str, Any]] = {
    "a_in_top": 0,
    "calendar_days": 2055,
    "cand_changes": 192,
    "cand_same_prev": 101,
    "diverge": {
        "spans": [
            ["2021-10-15", "2021-10-15", 1],
            ["2021-12-30", "2021-12-30", 1],
            ["2022-03-25", "2022-03-25", 1],
            ["2022-07-22", "2022-07-22", 1],
            ["2022-09-16", "2022-09-16", 1],
            ["2022-11-18", "2022-11-18", 1],
            ["2022-12-29", "2022-12-29", 1],
            ["2023-05-19", "2023-05-19", 1],
            ["2024-05-17", "2024-05-17", 1],
            ["2024-09-13", "2024-09-13", 1],
            ["2024-12-13", "2024-12-13", 1],
            ["2025-01-31", "2025-01-31", 1],
            ["2025-04-04", "2025-04-04", 1],
            ["2025-04-18", "2025-04-18", 1],
            ["2025-08-14", "2025-08-14", 1],
            ["2025-11-07", "2025-11-07", 1],
            ["2026-02-06", "2026-02-06", 1],
            ["2026-06-05", "2026-06-12", 2],
        ],
        "weeks": 19,
    },
    "eval_days": 1381,
    "eval_first": "2021-01-11",
    "eval_last": "2026-08-28",
    "first": "2021-01-08",
    "last": "2026-08-21",
    "no_cand": 0,
    "paths": {
        "hold": {
            "blocked": 0,
            "distinct": 1,
            "gap_days": [],
            "gaps": 0,
            "sell_seg_break": 0,
            "switches": 0,
            "switches_by_sub": [0, 0, 0],
            "why": {"HOLD_PATH": 294},
            "why_by_sub": [{"HOLD_PATH": 104}, {"HOLD_PATH": 104}, {"HOLD_PATH": 86}],
        },
        "monthly": {
            "blocked": 0,
            "distinct": 114,
            "gap_days": [],
            "gaps": 0,
            "sell_seg_break": 0,
            "switches": 193,
            "switches_by_sub": [75, 61, 57],
            "why": {"SAME_HELD": 101, "SWITCH": 193},
            "why_by_sub": [
                {"SAME_HELD": 29, "SWITCH": 75},
                {"SAME_HELD": 43, "SWITCH": 61},
                {"SAME_HELD": 29, "SWITCH": 57},
            ],
        },
        "recent": {
            "blocked": 0,
            "distinct": 107,
            "gap_days": [],
            "gaps": 0,
            "sell_seg_break": 0,
            "switches": 179,
            "switches_by_sub": [70, 58, 51],
            "why": {"R_NOT_ADV": 19, "SAME_HELD": 96, "SWITCH": 179},
            "why_by_sub": [
                {"R_NOT_ADV": 7, "SAME_HELD": 27, "SWITCH": 70},
                {"R_NOT_ADV": 4, "SAME_HELD": 42, "SWITCH": 58},
                {"R_NOT_ADV": 8, "SAME_HELD": 27, "SWITCH": 51},
            ],
        },
    },
    "recent_not_adv_weeks": [
        "2021-10-15",
        "2021-12-30",
        "2022-03-25",
        "2022-07-22",
        "2022-09-16",
        "2022-11-18",
        "2022-12-29",
        "2023-05-19",
        "2024-05-17",
        "2024-09-13",
        "2024-12-13",
        "2025-01-31",
        "2025-04-04",
        "2025-04-18",
        "2025-08-14",
        "2025-11-07",
        "2026-02-06",
        "2026-06-05",
        "2026-06-12",
    ],
    "subs": [
        [104, "2021-01-08", "2022-12-29"],
        [104, "2023-01-06", "2024-12-27"],
        [86, "2025-01-03", "2026-08-21"],
    ],
    "weeks": 294,
}
# 판정서 §3 이 적은 사전 기대값(코드 count 와 따로 · 잠금 때 기대값에서 뽑은 값과 대조)
DECIDED: Optional[dict[str, int]] = {
    "weeks": 294,
    "eval_days": 1381,
    "monthly_switches": 193,
    "recent_switches": 179,
    "recent_not_adv": 19,
    "blocked": 0,
    "gaps": 0,
}


def decided_view(cnt: dict[str, Any]) -> dict[str, Any]:
    """분모에서 판정서 §3 의 일곱 값을 뽑는다(잠금 · 검산이 판정서 값과 대조)."""
    ps = cnt["paths"]
    return {
        "weeks": cnt["weeks"],
        "eval_days": cnt["eval_days"],
        "monthly_switches": ps["monthly"]["switches"],
        "recent_switches": ps["recent"]["switches"],
        "recent_not_adv": ps["recent"]["why"].get("R_NOT_ADV", 0),
        "blocked": sum(ps[k]["blocked"] for k in PATHS),
        "gaps": sum(ps[k]["gaps"] for k in PATHS),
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
    span: tuple = SPAN
    subs: tuple = SUBS
    cases: tuple = CASES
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
    """결과 전 잠금 설정 — 실행 · 검산이 같은 값을 쓴다(PLAN §2 ~ §7 · 판정 §1 ~ §3)."""
    return {
        "protocol": PROTOCOL_ID,
        "a": A,
        "population": "POC7-03 population.population(신호일 · 1개월 시작일 행 · 같은 가격 구간 · 연결값 유효 · "
        "그날 이름 제외 낱말 인버스 · 레버리지 · 2X · 2배 · 합성 · 선물) · 1개월 내림차순 → 종목코드",
        "candidate": f"P 의 1개월 상위 {TOP_N} 첫 종목 · 없으면 두 교체 경로 유지",
        "window_1m": f"신호일 − {LOOKBACK_1M}일 이후 첫 거래일 연결 종가 → 신호일 연결 종가(C · H 같은 날짜 · 같은 구간)",
        "recent": f"신호일 {RECENT_DAYS}거래일 전 연결 종가 → 신호일 연결 종가 · 같은 가격 구간",
        "rules": {
            "hold": f"{A} 끝까지 보유",
            "monthly": "C ≠ H 이고 C 1개월 − H 1개월 > 0 → 교체",
            "recent": "C ≠ H 이고 1개월 차이 > 0 이고 C 5거래일 − H 5거래일 > 0 → 교체",
            "tie": "차이 0 = 유지",
        },
        "timing": "신호일 = ISO 주 마지막 거래일 · 체결 = 다음 거래일 합성 시가 O* · 평가 = 매일 연결 종가 I",
        "exec": "H 매도 · C 편입 둘 다 exec_ok(POC7-01) · 아니면 두 거래 보류 · H 매도일 가격 구간 ≠ 산 날 구간 = 교체 안 함",
        "account": f"출발 = 첫 체결일 시가 직전 {A} 평가액 {START} · 현금 0 · 교체 V = q_H·O*_H · 매도 비용 V·c · "
        "매수 대금 V·k(c) · 매수 비용 매수 대금·c · q_C = 매수 대금 ÷ O*_C · 같은 보유 = 수량 승계 · 비용 0",
        "valuation": "매일 가치 = 수량 × 연결 종가 · 행 없음 · 연결 종가 없음 · 산 날과 다른 가격 구간 = 평가 불가",
        "end": "마지막 신호 다음 주 마지막 거래일 종가 · 청산 비용 없음",
        "costs": dict(COSTS),
        "base_cost": BASE,
        "start_value": START,
        "span": list(cfg.span),
        "subs": [list(s) for s in cfg.subs],
        "cases": [list(c) for c in cfg.cases],
        "metrics": {
            "cagr": "(V_끝 ÷ V_시작)^(1 ÷ 연수) − 1 · 연수 = 달력일 ÷ 365.25(drawdown_allocation.account)",
            "mdd": "시작 값 + 매일 종가 가치 · 고점 대비 최대 하락(account.drawdown · TIE 1e-12)",
            "weekly": "V(주 평가일 종가) ÷ V(앞 주 평가일 종가) − 1 · 첫 주 앞 = 출발 100",
            "subs": "같은 계좌를 신호일 기준으로 자름 · 앞 구간 끝 가치 = 다음 구간 시작",
            "decompose": "가격 몫 = 0bp 연복리 차이 · 비용 몫 = 비용 후 − 0bp(같은 경로)",
            "k_check": f"매일 V(c) ÷ V(0bp) = k(c)^그날까지 교체 수 · 상대 오차 ≤ {K_TOL} · "
            "계속 보유와 같아지는 비용 전 연 성장 배수 비 = (1 ÷ k^교체 수)^(1 ÷ 연수)",
        },
        "bootstrap": {
            "block_weeks": EP.BLOCK_WEEKS,
            "draws": EP.DRAWS,
            "seed": EP.SEED,
            "function": "app.entry_timing.study.bootstrap · "
            "주별 ln(1 + 최근 우위 주 수익) − ln(1 + 계속 보유 주 수익)",
        },
        "criteria": {
            "change_min": CHANGE_MIN,
            "cagr_min": CAGR_MIN,
            "mdd_allow": MDD_ALLOW,
            "sub_wins_min": SUB_WINS_MIN,
            "candidate": [c for c, _ in CRITERIA],
            "order": "판정 불가(연속 평가 불가 · 최근 우위 교체 < 26) → 추가 효용 미관측(20bp 차이 ≤ 0 · R3 미달)"
            " → 연구 후보(R1 ~ R5) → 회고 설명(못 미친 조건)",
        },
        "price_note": PRICE_NOTE,
        "availability": AVAILABILITY,
    }
