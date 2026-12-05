"""POC7-11 고정 설정 · 판정 값 · 잠금 대상 코드 — PLAN V1 확정(설계자 PLAN 판정 2026-12-04 · M1 ~ M11 · §3 · §4).

```text
입력   코스피 종가 = POC6-19 입력 사본(해시 고정 · POC7-10 과 같은 판) · 069500 = 봉인 KRX 연결 종가 I · 합성 시가 O*
신호   POC7-10 확정 문턱(방어 −10% · 조기 +5% · 확인 +10% · 무효화) · 사례 = 100% 체결 뒤 미충족 → 충족 전환(M1 (a1))
       같은 날 = 방어 사건 또는 무효화 → 확인 → 조기 · 사례 중 새 방어 사건 날 복귀 보류(판정 §4-1)
구간   준비 = 2021-01-01 앞(고정 비중 산출 · 신호 상태 승계) · 확인 = 그 뒤 첫날 시가 ~ 축 끝 종가(공식)
경로   계속 보유 · 고정 비중(첫날 · 매월 첫 거래일 시가) · 신호 대응(신호 다음 거래일 시가) · 같은 원금 1 · 현금 0%
판정   20bp T1 ~ T4 → (충족이면) T5 · 40bp T1 ~ T4 · M9 완결 사례 ≥ 1 · 결측 = 판정 불가
```
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from app.drawdown_reentry import protocol as DP
from app.entry_timing import protocol as EP

CheckRequired = EP.CheckRequired
PROTOCOL_ID = "poc7-11-v1"
SCHEMA = {
    "count": "poc7_11_count_v1",
    "input": "poc7_11_input_v1",
    "lock": "poc7_11_lock_v1",
    "run": "poc7_11_run_v1",
    "report": "poc7_11_report_v1",
    "archive": "poc7_11_archive_v1",
    "verify": "poc7_11_verify_v1",
}
REPO = EP.REPO
ROOT = REPO / "state" / "ml" / "research" / "poc7_11"
KOSPI_SRC = DP.KOSPI_SRC
KOSPI_SHA = DP.KOSPI_SHA
AXIS_END = "2026-09-21"
BENCH = "069500"
INPUT_FILE = "kospi_used.json"

# ── 판정으로 확정한 값(설계자 PLAN 판정 2026-12-04) — 결과를 본 뒤 바꾸지 않는다 ─────────────
PEAK_DAYS = 60  # POC7-10 M3
DROP = (9, 10)  # 10·k ≤ 9·max(60일)
EARLY = (105, 100)  # 100·k ≥ 105·L
CONFIRM = (11, 10)  # 10·k ≥ 11·L
W_DEF, W_EARLY, W_FULL = 0.5, 0.75, 1.0
COSTS = {"cost0": 0.0, "cost20": 0.002, "cost40": 0.004}  # 편도
BASE = "cost20"  # 본판정 · 노출(M10)
CHECK = "cost40"  # 연구 후보 재확인(M5)
SPLIT = "2021-01-01"  # 준비 < · 확인 ≥
YEAR_DAYS = 365.25  # M3 · 연수 = 달력일 ÷ 365.25
T1_MDD_FIX = 0.03  # 고정 비중 대비 최대낙폭 개선 ≥ +3.00%p
T2_CAGR_FIX = -0.005  # 고정 비중 대비 연복리 차이 ≥ −0.50%p
T3_CAGR_HOLD = -0.015  # 계속 보유 대비 연복리 차이 ≥ −1.50%p
T4_MDD_HOLD = 0.0  # 계속 보유 대비 최대낙폭 개선 > 0%p(엄격)
T5_EXPO = 0.05  # |신호 평균 비중 − 고정 평균 비중| ≤ 5.00%p(20bp 값)
MIN_COMPLETE = 1  # M9 · 완결 사례(실제 50% 감축 + 100% 복귀 체결) 최소 수
TIE = 1e-12  # 계산 규칙(판정 값 아님) — 최대낙폭 날짜 고르기의 같은 값
DECIDED = {
    "peak_days": 60,
    "drop": [9, 10],
    "early": [105, 100],
    "confirm": [11, 10],
    "weights": [0.5, 0.75, 1.0],
    "costs": {"cost0": 0.0, "cost20": 0.002, "cost40": 0.004},
    "base": "cost20",
    "check": "cost40",
    "split": "2021-01-01",
    "year_days": 365.25,
    "t1_mdd_fix": 0.03,
    "t2_cagr_fix": -0.005,
    "t3_cagr_hold": -0.015,
    "t4_mdd_hold": 0.0,
    "t5_expo": 0.05,
    "min_complete": 1,
}


def working_values() -> dict[str, Any]:
    """지금 쓰는 값 — `DECIDED`(PLAN 판정 값)와 같아야 잠금 · 실행한다."""
    return {
        "peak_days": PEAK_DAYS,
        "drop": list(DROP),
        "early": list(EARLY),
        "confirm": list(CONFIRM),
        "weights": [W_DEF, W_EARLY, W_FULL],
        "costs": dict(COSTS),
        "base": BASE,
        "check": CHECK,
        "split": SPLIT,
        "year_days": YEAR_DAYS,
        "t1_mdd_fix": T1_MDD_FIX,
        "t2_cagr_fix": T2_CAGR_FIX,
        "t3_cagr_hold": T3_CAGR_HOLD,
        "t4_mdd_hold": T4_MDD_HOLD,
        "t5_expo": T5_EXPO,
        "min_complete": MIN_COMPLETE,
    }


def reused_values() -> dict[str, Any]:
    """불러 쓰는 POC7-10 신호 문턱(signals.defense 가 쓰는 값) — 이번 확정 값과 같아야 한다."""
    return {
        "peak_days": DP.PEAK_DAYS,
        "drop": list(DP.DROP),
        "early": list(DP.EARLY),
        "confirm": list(DP.CONFIRM),
        "weights": [DP.W_DEF, DP.W_EARLY, DP.W_FULL],
    }


def check_decided() -> None:
    if working_values() != DECIDED:
        raise CheckRequired(
            "판정 값이 PLAN 판정으로 확정한 값과 다름 — 잠금 · 실행 거부"
        )
    mine = {k: DECIDED[k] for k in reused_values()}
    if reused_values() != mine:
        raise CheckRequired("불러 쓰는 POC7-10 신호 문턱이 이번 확정 값과 다름")


VERDICTS = {
    "UNDECIDABLE": "판정 불가",
    "NOT_OBSERVED": "추가 효용 미관측",
    "CANDIDATE": "연구 후보",
    "RETRO": "회고 설명",
}
PATHS = ("hold", "fixed", "signal")
PATH_NAMES = {"hold": "계속 보유", "fixed": "고정 비중", "signal": "신호 대응"}
CONDS = ("t1", "t2", "t3", "t4")
COND_NAMES = {
    "t1": "T1 고정 비중 대비 최대낙폭 개선 ≥ +3.00%p",
    "t2": "T2 고정 비중 대비 연복리 차이 ≥ −0.50%p",
    "t3": "T3 계속 보유 대비 연복리 차이 ≥ −1.50%p",
    "t4": "T4 계속 보유 대비 최대낙폭 개선 > 0%p",
    "t5": "T5 실제 평균 ETF 비중 차이(절댓값 · 20bp) ≤ 5.00%p",
}
PRICE_NOTE = (
    "봉인 KRX 기준가 연결 가격 모의 · 분배금 현금흐름 별도 계상 없음 · 신호 = 코스피 종합지수 종가 · "
    "체결 · 평가 = KODEX 200(069500) · 비용 후 · 현금 수익 0 · 실제 계좌 성과 아님 · 2021 ~ 2026 회고 · 운영 채택 아님"
)
AVAILABILITY = "코스피 종가는 그날 장 마감 뒤 공표 · 다음 거래일 시가 전 이용 가능 가정 · 과거 실제 수신 시각 미복원"
ADOPTION = "운영 채택은 이 연구로 정하지 않음 — 전향 근거와 별도 채택 판정을 따름"

# count 실측(결과 전 · 확인 구간 신호 · 성과 · 노출 미계산) — lock 이 다시 세어 다르면 멈춘다.
# count 20261205T023401Z_213e828e(2026-12-05 KST · 봉인 krx_etf_universe_v1 · POC6-19 코스피 사본)
# 준비 구간 사례 5 · 체결 17 · 고정 비중 0.9121560091352707(사전 조사값 재현 · M6) · 2020년 끝 = 100%
EXPECTED: Optional[dict[str, Any]] = {
    "confirm": {
        "calendar_days": 2086,
        "data": {
            "close_ok": 1402,
            "days": 1402,
            "first": "2021-01-04",
            "last": "2026-09-21",
            "missing_close": [],
            "missing_open": [],
            "open_days": 1402,
            "open_ok": 1402,
            "segments": 1,
        },
        "month_firsts": [
            "2021-01-04",
            "2021-02-01",
            "2021-03-02",
            "2021-04-01",
            "2021-05-03",
            "2021-06-01",
            "2021-07-01",
            "2021-08-02",
            "2021-09-01",
            "2021-10-01",
            "2021-11-01",
            "2021-12-01",
            "2022-01-03",
            "2022-02-03",
            "2022-03-02",
            "2022-04-01",
            "2022-05-02",
            "2022-06-02",
            "2022-07-01",
            "2022-08-01",
            "2022-09-01",
            "2022-10-04",
            "2022-11-01",
            "2022-12-01",
            "2023-01-02",
            "2023-02-01",
            "2023-03-02",
            "2023-04-03",
            "2023-05-02",
            "2023-06-01",
            "2023-07-03",
            "2023-08-01",
            "2023-09-01",
            "2023-10-04",
            "2023-11-01",
            "2023-12-01",
            "2024-01-02",
            "2024-02-01",
            "2024-03-04",
            "2024-04-01",
            "2024-05-02",
            "2024-06-03",
            "2024-07-01",
            "2024-08-01",
            "2024-09-02",
            "2024-10-02",
            "2024-11-01",
            "2024-12-02",
            "2025-01-02",
            "2025-02-03",
            "2025-03-04",
            "2025-04-01",
            "2025-05-02",
            "2025-06-02",
            "2025-07-01",
            "2025-08-01",
            "2025-09-01",
            "2025-10-01",
            "2025-11-03",
            "2025-12-01",
            "2026-01-02",
            "2026-02-02",
            "2026-03-03",
            "2026-04-01",
            "2026-05-04",
            "2026-06-01",
            "2026-07-01",
            "2026-08-03",
            "2026-09-01",
        ],
        "months": 69,
        "years": 5.711156741957564,
    },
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
    "prep": {
        "cases": [
            {
                "confirm": "2015-10-08",
                "days_to_confirm": 32,
                "early": "2015-08-28",
                "events": ["2015-09-04"],
                "held": [],
                "invalid": None,
                "low": 1829.81,
                "low_day": "2015-08-24",
                "peak": 2114.8,
                "peak_day": "2015-05-29",
                "s": "2015-08-21",
            },
            {
                "confirm": "2016-04-21",
                "days_to_confirm": 61,
                "early": "2016-03-02",
                "events": [],
                "held": [],
                "invalid": None,
                "low": 1835.28,
                "low_day": "2016-02-12",
                "peak": 2052.77,
                "peak_day": "2015-11-04",
                "s": "2016-01-20",
            },
            {
                "confirm": "2019-01-30",
                "days_to_confirm": 140,
                "early": "2018-09-27",
                "events": ["2018-10-23", "2018-12-04"],
                "held": [],
                "invalid": "2018-10-10",
                "low": 1993.7,
                "low_day": "2019-01-03",
                "peak": 2515.38,
                "peak_day": "2018-04-30",
                "s": "2018-07-05",
            },
            {
                "confirm": "2019-09-24",
                "days_to_confirm": 80,
                "early": "2019-06-19",
                "events": ["2019-08-06", "2019-08-26"],
                "held": [],
                "invalid": "2019-08-01",
                "low": 1909.71,
                "low_day": "2019-08-07",
                "peak": 2248.63,
                "peak_day": "2019-04-16",
                "s": "2019-05-29",
            },
            {
                "confirm": "2020-03-24",
                "days_to_confirm": 17,
                "early": "2020-03-20",
                "events": ["2020-03-06"],
                "held": [],
                "invalid": None,
                "low": 1457.64,
                "low_day": "2020-03-19",
                "peak": 2267.25,
                "peak_day": "2020-01-22",
                "s": "2020-02-28",
            },
        ],
        "data": {
            "close_ok": 1593,
            "days": 1593,
            "first": "2014-07-09",
            "last": "2020-12-30",
            "missing_close": [],
            "missing_open": [],
            "open_days": 1592,
            "open_ok": 1592,
            "segments": 1,
        },
        "end_state": "FULL",
        "first_eligible": "2014-07-09",
        "first_open_signal": False,
        "first_open_target": 1.0,
        "last": "2020-12-30",
        "orders": [
            ["defense", "2015-08-21", "2015-08-24", 0.5],
            ["early", "2015-08-28", "2015-08-31", 0.75],
            ["confirm", "2015-10-08", "2015-10-12", 1.0],
            ["defense", "2016-01-20", "2016-01-21", 0.5],
            ["early", "2016-03-02", "2016-03-03", 0.75],
            ["confirm", "2016-04-21", "2016-04-22", 1.0],
            ["defense", "2018-07-05", "2018-07-06", 0.5],
            ["early", "2018-09-27", "2018-09-28", 0.75],
            ["invalid", "2018-10-10", "2018-10-11", 0.5],
            ["confirm", "2019-01-30", "2019-01-31", 1.0],
            ["defense", "2019-05-29", "2019-05-30", 0.5],
            ["early", "2019-06-19", "2019-06-20", 0.75],
            ["invalid", "2019-08-01", "2019-08-02", 0.5],
            ["confirm", "2019-09-24", "2019-09-25", 1.0],
            ["defense", "2020-02-28", "2020-03-02", 0.5],
            ["early", "2020-03-20", "2020-03-23", 0.75],
            ["confirm", "2020-03-24", "2020-03-25", 1.0],
        ],
        "reason": None,
        "target_days": {"0.5": 228, "0.75": 102, "1.0": 1263},
        "trades": 17,
        "w_fix": 0.9121560091352707,
    },
}

# 잠금 해시 대상 = 계산 경로 파일(불러오는 모듈 실측 · 빈 __init__ 포함 · PLAN §6)
CODE_FILES = (
    "app/drawdown_allocation/__init__.py",
    "app/drawdown_allocation/protocol.py",
    "app/drawdown_allocation/data.py",
    "app/drawdown_allocation/rules.py",
    "app/drawdown_allocation/account.py",
    "app/drawdown_allocation/study.py",
    "app/drawdown_allocation/flow.py",
    "app/drawdown_reentry/__init__.py",
    "app/drawdown_reentry/protocol.py",
    "app/drawdown_reentry/data.py",
    "app/drawdown_reentry/signals.py",
    "app/__init__.py",
    "app/entry_timing/__init__.py",
    "app/entry_timing/data.py",
    "app/entry_timing/protocol.py",
    "app/krx_sealed_reader.py",
    "app/ml_baseline_snapshot.py",
    "app/ml_evidence/__init__.py",
    "app/ml_evidence/store.py",
)
# 실행 때 늘 보관하는 나머지(잠금 해시 밖) — 여기에 실행 끝에 불러와 있던 app.* 모듈 전체를 더한다
ARCHIVE_EXTRA = (
    "app/drawdown_allocation/records.py",
    "app/drawdown_allocation/report.py",
    "scripts/run_drawdown_allocation.py",
)
# 검산 기록에 해시를 남기는 검산 쪽 코드
VERIFY_CODE = (
    "app/drawdown_allocation/verify.py",
    "app/drawdown_allocation/verify_calc.py",
    "app/drawdown_allocation/verify_sum.py",
    "app/drawdown_allocation/verify_md.py",
    "app/drawdown_allocation/records.py",
    "app/drawdown_allocation/protocol.py",
    "app/drawdown_reentry/verify_calc.py",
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
        "case": "평시(100%)에서 방어 사건(전날 미충족 · 판단 없음 포함 → 당일 충족) · 마지막 100% 체결일(시가 적용일 · "
        "거래 없어도) 이후 · 그날 종가 포함 · 체결 전후 계속 충족 = 새 사례 아님 · 사례는 확인 복귀 신호로만 끝남",
        "low": "L[t] = min(k[S .. t]) · 60거래일이 지나도 L · L_e · 조기 사용 여부를 잇는다",
        "early": "100·k[t] ≥ 105·L[t] · 방어 상태 · 사례당 한 번",
        "confirm": "10·k[t] ≥ 11·L[t]",
        "invalid": "조기 복귀 상태에서 k[t] < L_e(조기 신호일 L) → 50% · 다음 복귀는 확인에서만",
        "priority": "S 당일 = 방어 사건(회복 신호 보지 않음) · 같은 날 = 방어 사건 또는 무효화 → 확인 → 조기 · "
        "사례 중 새 방어 사건 날 = 기록 · 회복 신호 보류 · 새 사례 · 추가 감축 없음 · 계속 충족은 새 사건 아님",
        "fill": "종가 t 신호 → t+1 합성 시가 O* · 목표가 바뀔 때만 · 축 마지막 날 신호 = 체결 없음(기록)",
        "trade": "줄일 때 R' = w(W − cR)/(1 − wc) · 늘릴 때 R' = w(W + cR)/(1 + wc) · "
        "비용 = c|R' − R| · 현금 0%",
        "prep": "첫 판단 가능일 종가 100% 출발 · 신호 대응 체결만 · 20bp · 매일 종가 u·I ÷ V 산술평균(math.fsum) = 고정 비중",
        "start": "확인 구간 첫날 시가 체결 직전 원금 1 · 069500 100%(u = 1 ÷ O*) · 처음 편입 비용 없음",
        "fixed": "첫날 시가 · 매월 첫 거래일 시가에 잠근 전체 정밀도 고정 비중으로 되돌림(허용 폭 없음)",
        "signal": "첫날 시가 목표 = 준비 구간 마지막 종가까지의 상태(100% 아니면 첫 시가 거래 · 비용) · 이후 신호 다음날",
        "value": "V[t] = u·I[t] + m · 마지막 날 종가 평가 · 청산 비용 없음",
        "cagr": "(V_끝 ÷ 1)^(1/연수) − 1 · 연수 = (마지막 날 − 첫날) 달력일 ÷ 365.25",
        "mdd": "시작 직전 원금과 종가 가치의 고점 대비 최대 하락(양수) · 저점 = 하락 ≥ 최대 − 1e-12 인 첫 날 · "
        "고점 = 그 앞 가치 ≥ 최고 − 1e-12 인 첫 날 · 회복 = 저점 뒤 가치 ≥ 고점 값 − 1e-12 인 첫 날",
        "weight": "종가 u·I ÷ V 산술평균(math.fsum · 시작 직전 원금 제외)",
        "trades": "R' ≠ R(정확 비교)인 체결 수 · 비용 합(원금 1 대비)",
        "years": "해 수익 = 그해 마지막 종가 가치 ÷ 전해 마지막 종가 가치(첫해 = 원금 1) − 1 · 해 최대낙폭 = 그 시작 값 + 그해 종가",
        "complete": "완결 사례 = 확인 구간 시가의 실제 50% 체결(사례 시작 · 무효화 · 첫 시가 단순 승계 제외 · "
        "준비 구간 마지막 종가 새 사례의 첫 시가 감축 포함) + 확인 구간 시가의 100% 복귀 체결",
        "case_change": "참고(M11) · S 종가(이월 = 원금 1) → 100% 복귀 체결일 시가 거래 직후(미복귀 = 마지막 종가) 세 경로 변화율",
        "judge": "판정 불가(결측 · 완결 사례 0) → 20bp T1 ~ T4 미달 = 추가 효용 미관측 → "
        "20bp T5 · 40bp T1 ~ T4 모두 충족 = "
        "연구 후보 · 아니면 회고 설명 · 반올림 전 값 · 같으면 충족(T4 만 > 0)",
        "availability": AVAILABILITY,
        "price_note": PRICE_NOTE,
    }
