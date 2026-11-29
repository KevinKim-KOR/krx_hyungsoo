"""POC7-05 고정 설정(recipe) · 판정 수치 · 코드 해시 대상 — PLAN V1 §0-2(설계자 PLAN 판정 2026-11-27).

```text
입력   봉인 KRX krx_etf_universe_v1(POC7-01 · 03 과 같은 판 · 파일 · 내용 해시)
범위   많이 오른 = 전체 후보 P 의 1개월 상위 30 · 소폭 오른 = P 중 1개월 > 0 이고 그 주 양수 중앙값 이하(같은 값 포함)
공통   세 시차(1 · 2 · 4주 전) 순위 백분위를 모두 계산할 수 있는 ETF 만 두 식이 비교(판정 Q4)
식     기존 = 범위 안 1개월 내림차순 · 실험 = (1 − w) × 월간 점수 + w × k주 순위 개선 점수(범위 안 백분위)
탐색   w {0.25 · 0.5 · 0.75} × k {1 · 2 · 4} — 2014 ~ 2020(평가 끝 가격까지 2021 전) · 두 범위 Δ 평균의 평균 최대
확인   2021-01-01 ~ 2026-08-21(회고 확인) · 잠근 식으로 한 번
평가   신호 다음 거래일 합성 시가(0일) → 5거래일 뒤 공통 시가 · 편입 · 청산 각 20bp(40bp 참고) · 분배금 미반영
판정   범위마다: 자료 기준 → Δ ≤ 0 → 연구 후보 조건 → 회고 설명(결과를 보고 바꾸지 않는다)
```
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from app.candidate_compare import protocol as CP
from app.entry_timing import protocol as EP

CheckRequired = EP.CheckRequired
PROTOCOL_ID = "poc7-05-v1"
SCHEMA = {
    "count": "poc7_05_count_v1",
    "explore": "poc7_05_explore_v1",
    "lock": "poc7_05_lock_v1",
    "run": "poc7_05_run_v1",
    "report": "poc7_05_report_v1",
    "verify": "poc7_05_verify_v1",
    "forward": "poc7_05_forward_v1",
    "forward_seal": "poc7_05_forward_seal_v1",
    "check": "poc7_05_check_v1",
}
REPO = EP.REPO
ROOT = REPO / "state" / "ml" / "research" / "poc7_05"
BENCH = CP.BENCH
LOOKBACK_1M = CP.LOOKBACK_1M

N_PICK = 3
TOP_N = 30
HOLD_DAYS = 5  # 편입일 = 0일 · 5거래일 뒤 공통 시가
LAGS = (1, 2, 4)  # 공통 후보군 = 세 시차 모두 계산 가능
GRID_W = (0.25, 0.5, 0.75)
GRID_K = LAGS
DRAFT = (0.5, 2)  # 공식 식을 잠그기 전 화면의 '연구 계산' 가안(PLAN 목업)
COST, ALT_COST = CP.COST, CP.ALT_COST
RANGES = ("high", "small")
RANGE_LABEL = {
    "high": "많이 오른 범위 — 1개월 수익률 상위 30",
    "small": "소폭 오른 범위 — 1개월 0% 초과 · 양수 중앙값 이하",
}
CONFIRM_START = "2021-01-01"
SPANS = {
    "explore": ("2014-01-01", "2020-12-31"),
    "confirm": (CONFIRM_START, "2026-08-21"),
}
SUBS = CP.SUBS  # 확인 구간 하위 기간(2021–22 · 2023–24 · 2025–26/08)
VALID_SHARE_MIN = 0.80
UNCONFIRMED_SHARE_MAX = 0.05
GAIN_MIN = 0.0005  # 주당 0.05%p(이번에 사전 고정하는 연구 기준 · 판정 Q7)
SUB_WINS_MIN = 2
DIFF_WEEKS_MIN = 26
TURN_MORE_MAX = 0.5
TOP_EXCLUDE = 5
VERDICTS = {
    "UNDECIDABLE": "판정 불가",
    "NOT_OBSERVED": "효용 미관측",
    "CANDIDATE": "연구 후보",
    "RETRO": "회고 설명",
}
PRICE_NOTE = (
    "비용 후 가격 모의 결과 — 봉인 KRX 기준가 연결 가격(분배금 미반영) · 실제 계좌 성과 아님 · "
    "확인 구간(2021 ~ 2026-08)은 회고 확인(POC7-03 에서 기존식 결과를 본 기간) · 운영 채택 아님"
)
AVAILABILITY = CP.AVAILABILITY

# 분모(선정 뒤 가격을 보기 전 수) — count 명령 실측을 적는다. prepare · explore 가 다시 세어 다르면 멈춘다.
# 분모 기대값 — count 20261128T004125Z_3588dd6f(교체 분모 turn_pairs 추가)
# 나머지 칸 = 앞 count 20261127T055244Z_477c26a5 와 같음
EXPECTED: Optional[dict[str, dict[str, Any]]] = {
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
}

CODE_FILES = (
    "app/candidate_scoring/__init__.py",
    "app/candidate_scoring/protocol.py",
    "app/candidate_scoring/score.py",
    "app/candidate_scoring/weeks.py",
    "app/candidate_scoring/evaluate.py",
    "app/candidate_scoring/flow.py",
    "scripts/run_candidate_scoring.py",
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


def combo_id(w: float, k: int) -> str:
    return f"w{w:g}_k{k}"


COMBOS = tuple(combo_id(w, k) for w in GRID_W for k in GRID_K)


def combo_of(cid: str) -> tuple[float, int]:
    w, k = cid[1:].split("_k")
    return float(w), int(k)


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
    confirm_start: str = CONFIRM_START
    expected: Optional[dict] = field(default_factory=lambda: EXPECTED)

    def compare(self) -> CP.Config:
        """POC7-03 봉인 읽기(`population.load`)에 넘길 설정 — 봉인 경로 · 해시만 쓴다."""
        return CP.Config(
            db=self.db,
            version=self.version,
            file_sha=self.file_sha,
            content_sha=self.content_sha,
            root=self.root,
            repo=self.repo,
            spans=dict(self.spans),
            subs=self.subs,
            expected=None,
        )


def recipe(cfg: Config, chosen: Optional[str] = None) -> dict[str, Any]:
    """결과 전 잠금 설정 — 탐색 · 실행 · 검산이 같은 값을 쓴다(chosen = 탐색이 고른 식)."""
    return {
        "protocol": PROTOCOL_ID,
        "window_1m": f"끝 − {LOOKBACK_1M}일 이후 {BENCH} 첫 거래일 ~ 신호일(운영 1개월 규칙)",
        "population": "신호일 · 1개월 시작일에 행 · 같은 가격 구간 · 유효 연결값 · 그날 이름 제외 낱말 아님(POC7-03 P)",
        "ranges": {
            "high": f"P 의 1개월 내림차순(같으면 종목코드) 위 {TOP_N}",
            "small": "P 중 1개월 > 0 이고 그 주 P 양수 1개월의 중앙값 이하(같은 값 포함)",
        },
        "common": "세 시차(1 · 2 · 4주 전 신호일) P 의 순위 백분위가 모두 있는 ETF(두 식 같은 집합)",
        "rank_pct": "1 − (순위 − 1) ÷ (그날 P 수 − 1) · P 수 < 2 = 미확인",
        "items": {
            "month": "범위 공통 후보군 안 1개월 백분위(같은 값 = 평균 순위)",
            "rank_up": "지금 순위 백분위 − k주 전 순위 백분위 → 범위 공통 후보군 안 백분위",
        },
        "base": "범위 공통 후보군 1개월 내림차순 · 같으면 종목코드 · 위 3",
        "experiment": "(1 − w) × month + w × rank_up_k 내림차순 · 같으면 1개월 · 종목코드 · 위 3",
        "arithmetic": "순위 백분위 · 개선 · 항목 백분위 · 가중 합계 · 중앙값 비교 = 정확한 분수(기록 = 소수 변환값)",
        "turnover": "바로 앞 신호 주(그 범위 선정 OK)의 목록에서 빠진 종목 수 · 앞 주가 아니면 없음",
        "grid": {"w": list(GRID_W), "k": list(GRID_K)},
        "explore_rule": "범위별 아홉 식 모두 평가 가능한 주에서 Δ 평균 → 두 범위 같은 비중 평균 최대 · 동률 = 작은 w → 작은 k",
        "chosen": chosen,
        "n_pick": N_PICK,
        "entry": "신호 다음 거래일 합성 시가(O*)",
        "exit": f"편입일 = 0일 · {HOLD_DAYS}거래일 뒤 공통 합성 시가",
        "availability": AVAILABILITY,
        "costs": {"base": COST, "reference": ALT_COST, "legs": "편입 · 청산 각각"},
        "missing": "POC7-03 PLAN 판정 §2(기본 = 미확인 자리가 있으면 그 범위 · 주 두 묶음 평가 불가 · 대안 = 현금 · 참고 평가액)",
        "spans": cfg.spans,
        "confirm_start": cfg.confirm_start,
        "subs": [list(s) for s in cfg.subs],
        "bootstrap": {
            "block_weeks": EP.BLOCK_WEEKS,
            "draws": EP.DRAWS,
            "seed": EP.SEED,
            "function": "app.entry_timing.study.bootstrap(POC7-01 · 03 과 같음)",
        },
        "criteria": {
            "valid_share_min": VALID_SHARE_MIN,
            "unconfirmed_share_max": UNCONFIRMED_SHARE_MAX,
            "gain_min": GAIN_MIN,
            "sub_wins_min": SUB_WINS_MIN,
            "diff_weeks_min": DIFF_WEEKS_MIN,
            "turn_more_max": TURN_MORE_MAX,
            "order": "판정 불가 → 효용 미관측(Δ ≤ 0) → 연구 후보(조건 모두 · 대안도) → 회고 설명",
        },
        "top_exclude": TOP_EXCLUDE,
    }
