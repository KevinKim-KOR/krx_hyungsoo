"""POC7-10 고정 설정 · 판정 값 · 잠금 대상 코드 — PLAN V1 확정(설계자 PLAN 판정 2026-12-03 · M1 ~ M17 · §3 · §4).

```text
입력   코스피 종가 = POC6-19 입력 사본(해시 고정) · 069500 = 봉인 KRX krx_etf_universe_v1(연결 종가 I · 합성 시가 O*)
신호   방어 10·k ≤ 9·max(k[t−59..t]) · 저점 L = min(k[S..t]) · 초기 회복 100·k ≥ 105·L · 추세 확인 10·k ≥ 11·L
       무효화(B 조기 복귀 상태) k < L_e · k = round(100 × 코스피 종가) 정수 비교
사례   전날 미충족 → 당일 충족 · 앞 사례 E 뒤 · E = S + 60거래일 · 사례 안 추가 경보 = 기록만(M9)
       묶음 = S 의 60거래일 기준 고점일(같은 값이면 앞날)이 앞 사례 [S, E] 안이면 앞 묶음(M17)
경로   보유 100% · A 100 → 50 → (확인) 100 · B 100 → 50 → (초기) 75 → (무효화) 50 → (확인) 100
       종가 신호 → 다음 거래일 합성 시가 체결 · 체결 뒤 비중 = 목표(비용 반영 해) · 현금 0% · E 종가 평가
판정   확인 구간(S ≥ 2021-01-01) · 20bp · 평가 가능 ≥ 8 · 실제 B ≠ A 묶음 ≥ 4 → 세 평균 → 한 사례 · 한 묶음씩 빼기 · 0 · 40bp
```
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from app.entry_timing import protocol as EP

CheckRequired = EP.CheckRequired
PROTOCOL_ID = "poc7-10-v1"
SCHEMA = {
    "count": "poc7_10_count_v1",
    "input": "poc7_10_input_v1",
    "lock": "poc7_10_lock_v1",
    "run": "poc7_10_run_v1",
    "report": "poc7_10_report_v1",
    "archive": "poc7_10_archive_v1",
    "verify": "poc7_10_verify_v1",
}
REPO = EP.REPO
ROOT = REPO / "state" / "ml" / "research" / "poc7_10"
KOSPI_SRC = (
    REPO
    / "state"
    / "ml"
    / "research"
    / "poc6_19"
    / "20261103T171931Z_b0ea4fcf"
    / "inputs"
    / "kospi_close.json"
)
KOSPI_SHA = "3d86f79666409a0cbd190ab30fe7fc6fa9de0e0cdac4f1bc9f27b86aef3ab282"
AXIS_END = "2026-09-21"
BENCH = "069500"
INPUT_FILE = "kospi_used.json"

# ── 판정으로 확정한 값(설계자 PLAN 판정 2026-12-03) — 결과를 본 뒤 바꾸지 않는다 ─────────────
PEAK_DAYS = 60  # M3 · 최근 60거래일 고점(당일 포함)
DROP = (9, 10)  # M3 · 10·k ≤ 9·P(고점 대비 −10% 이하 · 등호 충족)
EARLY = (105, 100)  # M4 · 100·k ≥ 105·L(저점 대비 +5% 이상)
CONFIRM = (11, 10)  # M5 · 10·k ≥ 11·L(저점 대비 +10% 이상)
HORIZON = 60  # M8 · E = S + 60거래일
W_DEF, W_EARLY, W_FULL = 0.5, 0.75, 1.0  # M7
COSTS = {"cost0": 0.0, "cost20": 0.002, "cost40": 0.004}  # 편도 · 기본 20bp
BASE = "cost20"
SPLIT = "2021-01-01"  # M2 · S < 이 날짜 = 준비(참고) · 이상 = 확인(공식)
SPANS = ("prep", "confirm")
OFFICIAL = "confirm"
MIN_CASES = 8  # 판정 §3 · 평가 가능 사례
MIN_EPISODES = 4  # 판정 §3 · 실제 B ≠ A 가 나온 묶음
GAIN_BA = 0.0025  # (i) B − A 평균 ≥ +0.25%p
MDD_GAIN_BH = 0.02  # (ii) 보유 최대낙폭 − B 최대낙폭 평균 ≥ +2.00%p
LOSS_BH = -0.01  # (iii) B − 보유 평균 ≥ −1.00%p
DRAWS, SEED = 2000, 20261203  # 재추출(참고)
TIE = 1e-12  # 계산 규칙(판정 값 아님) — 고르기 · 부호에서 이 차이 안은 같음으로 봄(실행 · 검산 같은 규칙)
DECIDED = {
    "peak_days": 60,
    "drop": [9, 10],
    "early": [105, 100],
    "confirm": [11, 10],
    "horizon": 60,
    "weights": [0.5, 0.75, 1.0],
    "costs": {"cost0": 0.0, "cost20": 0.002, "cost40": 0.004},
    "base": "cost20",
    "split": "2021-01-01",
    "official": "confirm",
    "min_cases": 8,
    "min_episodes": 4,
    "gain_ba": 0.0025,
    "mdd_gain_bh": 0.02,
    "loss_bh": -0.01,
    "draws": 2000,
    "seed": 20261203,
}


def working_values() -> dict[str, Any]:
    """지금 쓰는 값 — `DECIDED`(PLAN 판정 값)와 같아야 잠금 · 실행한다."""
    return {
        "peak_days": PEAK_DAYS,
        "drop": list(DROP),
        "early": list(EARLY),
        "confirm": list(CONFIRM),
        "horizon": HORIZON,
        "weights": [W_DEF, W_EARLY, W_FULL],
        "costs": dict(COSTS),
        "base": BASE,
        "split": SPLIT,
        "official": OFFICIAL,
        "min_cases": MIN_CASES,
        "min_episodes": MIN_EPISODES,
        "gain_ba": GAIN_BA,
        "mdd_gain_bh": MDD_GAIN_BH,
        "loss_bh": LOSS_BH,
        "draws": DRAWS,
        "seed": SEED,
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
CLASSES = {
    "early_confirm": "조기 복귀 → 확인",
    "early_invalid": "조기 복귀 → 무효화",
    "early_open": "조기 복귀 → 관찰 끝까지 미결",
    "same_day": "조기 · 확인 같은 날",
    "early_on_e": "조기 신호가 관찰 끝날(체결 없음)",
    "confirm_only": "확인만(조기 없이)",
    "none": "신호 미발생",
}
SPLIT_CLASSES = ("early_confirm", "early_invalid", "early_open")
POSTHOC = {
    "peak": "기준 고점 재도달",
    "flat_up": "고점 미도달 · 종료 종가 보합 이상",
    "down": "고점 미도달 · 종료 종가 하락",
}
PRICE_NOTE = (
    "봉인 KRX 기준가 연결 가격 모의 · 분배금 현금흐름 별도 계상 없음 · 신호 = 코스피 종합지수 종가 · "
    "체결 · 평가 = KODEX 200(069500) · 비용 후 · 실제 계좌 성과 아님 · 2014 ~ 2026 회고 · 운영 채택 아님"
)
AVAILABILITY = "코스피 종가는 그날 장 마감 뒤 공표 · 다음 거래일 시가 전 이용 가능 가정 · 과거 실제 수신 시각 미복원"

# count 실측(결과 전 · 성과 미계산) — lock 이 다시 세어 다르면 멈춘다.
# count 20261203T082810Z_8a55eaa6(2026-12-03 KST · 봉인 krx_etf_universe_v1 · POC6-19 코스피 사본)
# 사례 18(준비 7 · 확인 11) · 묶음 4 · 6 · 종가 신호 B ≠ A 7 · 11 · 완주 가능 마지막 2026-06-25 · 실제 마지막 2026-06-08
EXPECTED: Optional[dict[str, Any]] = {
    "cases": [
        {
            "alerts": 1,
            "complete": True,
            "episode": 1,
            "peak_day": "2015-05-29",
            "s": "2015-08-21",
            "signal": "split",
            "span": "prep",
        },
        {
            "alerts": 0,
            "complete": True,
            "episode": 1,
            "peak_day": "2015-11-04",
            "s": "2016-01-20",
            "signal": "split",
            "span": "prep",
        },
        {
            "alerts": 0,
            "complete": True,
            "episode": 2,
            "peak_day": "2018-04-30",
            "s": "2018-07-05",
            "signal": "split",
            "span": "prep",
        },
        {
            "alerts": 1,
            "complete": True,
            "episode": 2,
            "peak_day": "2018-09-27",
            "s": "2018-10-23",
            "signal": "split",
            "span": "prep",
        },
        {
            "alerts": 1,
            "complete": True,
            "episode": 3,
            "peak_day": "2019-04-16",
            "s": "2019-05-29",
            "signal": "split",
            "span": "prep",
        },
        {
            "alerts": 0,
            "complete": True,
            "episode": 3,
            "peak_day": "2019-06-27",
            "s": "2019-08-26",
            "signal": "split",
            "span": "prep",
        },
        {
            "alerts": 1,
            "complete": True,
            "episode": 4,
            "peak_day": "2020-01-22",
            "s": "2020-02-28",
            "signal": "split",
            "span": "prep",
        },
        {
            "alerts": 2,
            "complete": True,
            "episode": 5,
            "peak_day": "2021-07-15",
            "s": "2021-10-06",
            "signal": "split",
            "span": "confirm",
        },
        {
            "alerts": 4,
            "complete": True,
            "episode": 5,
            "peak_day": "2021-12-09",
            "s": "2022-01-25",
            "signal": "split",
            "span": "confirm",
        },
        {
            "alerts": 0,
            "complete": True,
            "episode": 5,
            "peak_day": "2022-04-05",
            "s": "2022-06-15",
            "signal": "split",
            "span": "confirm",
        },
        {
            "alerts": 1,
            "complete": True,
            "episode": 5,
            "peak_day": "2022-08-16",
            "s": "2022-09-26",
            "signal": "split",
            "span": "confirm",
        },
        {
            "alerts": 0,
            "complete": True,
            "episode": 5,
            "peak_day": "2022-11-11",
            "s": "2023-01-02",
            "signal": "split",
            "span": "confirm",
        },
        {
            "alerts": 0,
            "complete": True,
            "episode": 6,
            "peak_day": "2023-08-01",
            "s": "2023-10-20",
            "signal": "split",
            "span": "confirm",
        },
        {
            "alerts": 4,
            "complete": True,
            "episode": 7,
            "peak_day": "2024-07-11",
            "s": "2024-08-05",
            "signal": "split",
            "span": "confirm",
        },
        {
            "alerts": 2,
            "complete": True,
            "episode": 7,
            "peak_day": "2024-08-22",
            "s": "2024-11-13",
            "signal": "split",
            "span": "confirm",
        },
        {
            "alerts": 0,
            "complete": True,
            "episode": 8,
            "peak_day": "2025-02-19",
            "s": "2025-04-07",
            "signal": "split",
            "span": "confirm",
        },
        {
            "alerts": 1,
            "complete": True,
            "episode": 9,
            "peak_day": "2026-02-26",
            "s": "2026-03-04",
            "signal": "split",
            "span": "confirm",
        },
        {
            "alerts": 2,
            "complete": True,
            "episode": 10,
            "peak_day": "2026-06-02",
            "s": "2026-06-08",
            "signal": "split",
            "span": "confirm",
        },
    ],
    "data": {
        "axis": {
            "common_days": 3054,
            "common_first": "2014-04-10",
            "days": 3122,
            "extra_kospi": 0,
            "first": "2014-01-02",
            "first_eligible": "2014-07-09",
            "last": "2026-09-21",
            "missing_kospi": 0,
        },
        "etf": {
            "code": "069500",
            "exec_ok": 3122,
            "finite_close": 3122,
            "finite_open": 3122,
            "rows": 3122,
            "segments": 1,
        },
        "kospi": {
            "decimals": 2,
            "source": "state/ml/research/poc6_19/20261103T171931Z_b0ea4fcf/inputs/kospi_close.json",
            "source_first": "2014-04-10",
            "source_last": "2026-10-30",
            "source_rows": 3079,
            "source_sha256": "3d86f79666409a0cbd190ab30fe7fc6fa9de0e0cdac4f1bc9f27b86aef3ab282",
            "source_table": "market_benchmark_daily_price(KOSPI)",
            "sources": {
                "FinanceDataReader/KS11": 181,
                "KRX_OPEN_API/idx_kospi_dd_trd": 3,
                "NAVER_FDR": 2870,
            },
            "used_first": "2014-04-10",
            "used_last": "2026-09-21",
            "used_rows": 3054,
        },
    },
    "last_completable_start": "2026-06-25",
    "spans": {
        "confirm": {
            "cases": 11,
            "complete": 11,
            "episodes": 6,
            "first_case_start": "2021-10-06",
            "incomplete": 0,
            "last_case_start": "2026-06-08",
            "signal_classes": {"split": 11},
            "signal_split_cases": 11,
            "signal_split_episodes": 6,
        },
        "prep": {
            "cases": 7,
            "complete": 7,
            "episodes": 4,
            "first_case_start": "2015-08-21",
            "incomplete": 0,
            "last_case_start": "2020-02-28",
            "signal_classes": {"split": 7},
            "signal_split_cases": 7,
            "signal_split_episodes": 4,
        },
    },
}

# 잠금 해시 대상 = 계산 경로 파일만(PLAN §6 · 기록 · 글 · 명령 파일은 실행 때 보관만)
CODE_FILES = (
    "app/drawdown_reentry/__init__.py",
    "app/drawdown_reentry/protocol.py",
    "app/drawdown_reentry/data.py",
    "app/drawdown_reentry/signals.py",
    "app/drawdown_reentry/paths.py",
    "app/drawdown_reentry/study.py",
    "app/drawdown_reentry/flow.py",
    "app/entry_timing/data.py",
    "app/entry_timing/protocol.py",
    "app/krx_sealed_reader.py",
    "app/ml_baseline_snapshot.py",
    "app/ml_evidence/store.py",
)
# 실행 때 늘 보관하는 나머지(잠금 해시 밖) — 여기에 실행 끝에 불러와 있던 app.* 모듈 전체를 더한다
ARCHIVE_EXTRA = (
    "app/drawdown_reentry/records.py",
    "app/drawdown_reentry/report.py",
    "scripts/run_drawdown_reentry.py",
)
# 검산 기록에 해시를 남기는 검산 쪽 코드(어떤 검산 코드가 낸 일치인지)
VERIFY_CODE = (
    "app/drawdown_reentry/verify.py",
    "app/drawdown_reentry/verify_calc.py",
    "app/drawdown_reentry/verify_sum.py",
    "app/drawdown_reentry/verify_md.py",
    "app/drawdown_reentry/records.py",
    "app/drawdown_reentry/protocol.py",
)


@dataclass(frozen=True)
class Config:
    """경로 · 고정값 묶음. 시험은 tmp 경로 · 자기 기대값을 넣는다(라이브 DB · 실제 연구 폴더를 쓰지 않는다)."""

    db: Path = EP.DB
    version: str = EP.VERSION
    file_sha: Optional[str] = EP.FILE_SHA
    content_sha: Optional[str] = EP.CONTENT_SHA
    kospi_src: Path = KOSPI_SRC
    kospi_sha: Optional[str] = KOSPI_SHA
    axis_end: str = AXIS_END
    root: Path = ROOT
    repo: Path = REPO
    expected: Optional[dict] = None
    use_expected: bool = True

    def want(self) -> Optional[dict]:
        """잠금이 대조할 분모 기대값 — 시험이 넣은 값 · 없으면 protocol.EXPECTED."""
        if self.expected is not None:
            return self.expected
        return EXPECTED if self.use_expected else None

    def sealed(self) -> EP.Config:
        """봉인 패널 읽기 설정(entry_timing.data.load)."""
        return EP.Config(
            db=self.db,
            version=self.version,
            file_sha=self.file_sha,
            content_sha=self.content_sha,
        )


def rel_src(cfg: Config) -> str:
    """코스피 원본 경로(저장소 기준 · 저장소 밖이면 파일 이름만)."""
    p = Path(cfg.kospi_src)
    try:
        return p.resolve().relative_to(Path(cfg.repo).resolve()).as_posix()
    except ValueError:
        return p.name


def recipe(cfg: Config) -> dict[str, Any]:
    """결과 전 잠금 설정 — 실행 · 검산이 같은 값을 쓴다."""
    return {
        "protocol": PROTOCOL_ID,
        "decided": working_values(),
        "kospi": {
            "source": rel_src(cfg),
            "sha256": cfg.kospi_sha,
            "axis_end": cfg.axis_end,
        },
        "defense": "10·k[t] ≤ 9·max(k[t−59 .. t]) · k = round(100 × 코스피 종가) · 60개 미만 = 판단 없음",
        "case": "전날 미충족(판단 불가 = 미충족) → 당일 충족 · 앞 사례 E 뒤 · E = S + 60거래일",
        "low": "L[t] = min(k[S .. t])",
        "early": "100·k[t] ≥ 105·L[t] · B 가 방어 상태 · 사례당 한 번",
        "confirm": "10·k[t] ≥ 11·L[t]",
        "invalid": "B 조기 복귀 상태에서 k[t] < L(초기 회복 신호일) · 그날 B 의 회복 신호는 보지 않음",
        "priority": "S = 방어 사건(회복 신호 보지 않음) · 사례 안 추가 경보 = 기록만 · 무효화 > 확인 > 조기",
        "episode": "S 의 60거래일 기준 고점일(같은 값이면 앞날) ∈ [S_앞, E_앞] 이면 앞 묶음 · 결과 전 고정",
        "fill": "종가 t 신호 → t+1 합성 시가 O* · t = E 면 체결 없음(기록만)",
        "trade": "줄일 때 R' = w(W − cR)/(1 − wc) · 늘릴 때 R' = w(W + cR)/(1 + wc) · "
        "비용 = c|R' − R| · 현금 0%",
        "value": "S 종가 = 1 · V[t] = u × I[t] + m · E 종가 평가 · 청산 비용 없음 · 최대낙폭 = 종가 가치 고점 대비(시작 포함)",
        "wait": "A 확인 체결일 f 시가 체결 직전까지(S ~ f−1 종가 + f 시가 직전 가치) · 없으면 S ~ E 종가 · "
        "놓친 상승 = 끝점 (V_H − V_A) − 저점일 종가 (V_H − V_A)",
        "posthoc": "기준 고점 재도달 → 고점 미도달 · 종료 종가 보합 이상 → 고점 미도달 · 종료 종가 하락(앞 조건 우선)",
        "split": "B 가 확인 복귀보다 먼저 75% 로 실제 모의 체결된 평가 가능 사례",
        "mean": "math.fsum ÷ 사례 수 · 반올림 전 값 비교 · 등호 충족",
        "tie": "가장 나쁜 B − A 최대낙폭 차이 = 최대 − 1e-12 이상인 첫 사례 · 한 건 빼기 = 최소 + 1e-12 이하인 첫 것 · "
        "시나리오 부호 = ±1e-12 밖만 양수 · 음수(안 = 0) · 기준 아래 빼기 = 평균 < 기준인 것 전부",
        "bootstrap": "사례 · 묶음 각각 numpy.random.default_rng(seed) 새로 · "
        "integers(0, n, size=(draws, n)) · "
        "묶음 = 뽑힌 묶음의 유효 사례 모두 · 백분위 2.5 · 97.5(선형 보간) · 참고",
        "availability": AVAILABILITY,
        "price_note": PRICE_NOTE,
    }
