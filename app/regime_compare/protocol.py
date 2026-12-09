"""POC8-01 고정 설정 · 판정 값 · 잠금 대상 코드 — 설계 V1 · PLAN V1 · 설계자 PLAN 판정(2026-12-09 · Q1 (b) · Q2 (a)).

```text
주 비교표  판단일 = 공통 축에서 달력 주(월 ~ 일)마다 마지막 거래일 · 2021-01-08 ~ 2026-08-21
           코스피 = POC6-19 사본(POC7-10 · 11 과 같은 판) · 069500 = 봉인 KRX 연결 종가 I · 합성 시가 O* · 체결 가능
상황       앞 10일 = j−19 ~ j−10 · 최근 10일 = j−9 ~ j · 반등 우선(판정 Q1 (b)) → 상승 · 박스 중 하나만 → 아니면 유보
선택       1일째 = 판단일 다음 거래일 · 바로 진입 = 1일째 시가 · 한 주 대기 = 6일째 시가 · 추세 = 판단일 · 5일째 종가에
           60·k > 60일 합 이면 보유(다음 시가에 필요한 거래만) · 10일째 종가에 남은 보유를 순청산 · 편도 0.2% · 원금 100
사팔표     맥 시세 DB 코스피 · 069500 행 + POC7-16 가격 근거 · POC7-17 근거 기록(자료판 고정) · 깔때기 수와 사유만(판정 Q2 (a))
```
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from app.drawdown_reentry import protocol as DP
from app.entry_timing import protocol as EP

CheckRequired = EP.CheckRequired
PROTOCOL_ID = "poc8-01-v1"
SCHEMA = {
    "count": "poc8_01_count_v1",
    "market": "poc8_01_market_v1",
    "lock": "poc8_01_lock_v1",
    "run": "poc8_01_run_v1",
    "report": "poc8_01_report_v1",
    "rows": "poc8_01_rows_v1",
    "archive": "poc8_01_archive_v1",
    "verify": "poc8_01_verify_v1",
}
REPO = EP.REPO
ROOT = REPO / "state" / "ml" / "research" / "poc8_01"
KOSPI_SRC = DP.KOSPI_SRC
KOSPI_SHA = DP.KOSPI_SHA
AXIS_END = DP.AXIS_END
BENCH = DP.BENCH
INPUT_FILE = (
    "kospi_used.json"  # POC7-10 입력 사본 형식 그대로(drawdown_reentry.data.input_doc)
)
MARKET_FILE = "market_rows.json"  # 맥 시세 DB 에서 쓴 코스피 · 069500 행(사팔표)
EV_DIR = "evidence_root"  # 근거 파일 사본(저장소와 같은 상대 경로)
MARKET_DB = Path("state/market/market_data.sqlite")
EV_FILES = (
    "state/ml/research/poc7_16/price_basis.json",
    "state/ml/research/poc7_17/evidence",  # 폴더 안 *.json 전부
)

# ── 판정으로 확정한 값(설계 V1 §2 ~ §5 · PLAN V1 §3 · §5 · §7 · 판정 Q1 · Q2) — 결과를 본 뒤 바꾸지 않는다 ────
WIN = 10  # 앞 10일 · 최근 10일
BOX = (2, 1)  # 2·겹친 길이 ≥ 1·20일 폭
PEAK_DAYS = 60  # POC7-10 · 급락 = 10·k ≤ 9·max(60일)
DROP = (9, 10)
EARLY = (105, 100)  # 반등 = 100·k ≥ 105·L
CONFIRM = (11, 10)  # 반등 끝 = 10·k ≥ 11·L
HORIZON = 60  # E = S + 60거래일
PRIORITY = "rebound_first"  # 판정 Q1 (b)
TREND_DAYS = 60  # 60·k[t] > sum(k[t−59 .. t])
HOLD = 10  # 10일째 종가 평가
WAIT = 5  # 처음 5거래일 현금 · 6일째 시가 매수 · 추세 두 번째 확인 = 5일째 종가
COST = 0.002  # 편도
PRINCIPAL = 100.0
TIE = 1e-12  # 같은 주 두 선택의 비용 후 수익 차이 |차| ≤ TIE = 동률(계산 규칙)
J_FIRST, J_LAST = "2021-01-08", "2026-08-21"
SAPAL_FIRST, SAPAL_LAST = "2021-01-08", "2026-12-04"
SAPAL_OBS = "2026-12-07T07:24:49Z"  # PLAN §2 069500 자료판 = 관찰 시각(이 뒤 받은 행 · 기록은 쓰지 않음)
KOSPI_BOARD = "2026-12-05T05:43:53Z"  # PLAN §2 맥 시세 DB 코스피 마지막 받은 시각
GRID = {
    "step_pct": 2.0,
    "levels": 10,
    "budget": 10_000_000,
}  # 사팔 한 벌(설계 §3 · 이번에는 재생 안 함)
DECIDED = {
    "win": 10,
    "box": [2, 1],
    "peak_days": 60,
    "drop": [9, 10],
    "early": [105, 100],
    "confirm": [11, 10],
    "horizon": 60,
    "priority": "rebound_first",
    "trend_days": 60,
    "hold": 10,
    "wait": 5,
    "cost": 0.002,
    "principal": 100.0,
    "tie": 1e-12,
    "weeks": ["2021-01-08", "2026-08-21"],
    "sapal_weeks": ["2021-01-08", "2026-12-04"],
    "sapal_obs": "2026-12-07T07:24:49Z",
    "kospi_board": "2026-12-05T05:43:53Z",
    "grid": {"step_pct": 2.0, "levels": 10, "budget": 10_000_000},
}


def working_values() -> dict[str, Any]:
    """지금 쓰는 값 — `DECIDED`(PLAN 판정 값)와 같아야 잠금 · 실행한다."""
    return {
        "win": WIN,
        "box": list(BOX),
        "peak_days": PEAK_DAYS,
        "drop": list(DROP),
        "early": list(EARLY),
        "confirm": list(CONFIRM),
        "horizon": HORIZON,
        "priority": PRIORITY,
        "trend_days": TREND_DAYS,
        "hold": HOLD,
        "wait": WAIT,
        "cost": COST,
        "principal": PRINCIPAL,
        "tie": TIE,
        "weeks": [J_FIRST, J_LAST],
        "sapal_weeks": [SAPAL_FIRST, SAPAL_LAST],
        "sapal_obs": SAPAL_OBS,
        "kospi_board": KOSPI_BOARD,
        "grid": dict(GRID),
    }


def check_decided() -> None:
    if working_values() != DECIDED:
        raise CheckRequired(
            "판정 값이 PLAN 판정으로 확정한 값과 다름 — 잠금 · 실행 거부"
        )
    reused = {
        "peak_days": DP.PEAK_DAYS,
        "drop": list(DP.DROP),
        "early": list(DP.EARLY),
        "confirm": list(DP.CONFIRM),
        "horizon": DP.HORIZON,
    }
    if reused != {k: DECIDED[k] for k in reused}:
        raise CheckRequired("불러 쓰는 POC7-10 급락 사례 문턱이 이번 확정 값과 다름")


REGIMES = ("rebound", "up", "box", "defer")
REGIME_NAMES = {
    "rebound": "급락 후 반등",
    "up": "상승 흐름",
    "box": "박스권",
    "defer": "분류 유보",
}
GROUPS = ("rebound", "up", "box", "defer", "all")
GROUP_NAMES = {**REGIME_NAMES, "all": "전체"}
WHY = {
    "none": "조건 없음",
    "overlap": "겹침(상승 · 박스)",
    "flat": "20일 폭 0",
    "short20": "자료 부족(20거래일 미만)",
    "short60": "자료 부족(60거래일 미만)",
}
CHOICES = ("now", "wait", "trend")
CHOICE_NAMES = {"now": "바로 진입", "wait": "한 주 대기", "trend": "추세 확인"}
PATTERNS = {
    "HH": "보유-보유(= 바로 진입)",
    "CH": "현금-보유(= 한 주 대기)",
    "HC": "보유-현금",
    "CC": "현금-현금",
}
PRICE_NOTE = (
    "연결 종가 · 합성 시가를 사용한 모의(봉인 KRX 069500 · 분배금 다시 얹지 않음) · 상황 = 코스피 종가 · "
    "원금 100 · 비례 수량 · 현금 이자 0 · 편도 0.2% · 실제 계좌 성과 아님"
)
READ_NOTE = "10거래일 평가 창이 서로 겹치고 한 번의 급락이 여러 주를 만든다 — 주 수와 급락 사례 수를 함께 읽는다"
ADOPTION = "2021 ~ 2026 회고 설명 · 운영 채택 · 자동 매매 판정 아님"
# 계산상 분류가 당시 형수님 판단(횡보 아님)과 달랐던 판단일(판정 §1) — 겹친 비율은 사팔표 계산값으로 글을 만든다
CASE_DAY = "2026-12-04"

# count 실측(성과 계산 전) — lock 이 다시 세어 다르면 멈춘다. 비어 있으면 잠금 거부.
# count 20261209T062415Z_10da2487(2026-12-09 KST · 봉인 krx_etf_universe_v1 · POC6-19 코스피 사본
# · 맥 시세 DB 자료판)
# 294주 = 반등 25(급락 11번) · 상승 102 · 박스 37 · 유보 130 · 제외 0 · 가린 재분류 차이 0 · 사팔 39 → 38 → 0 → 0
EXPECTED: Optional[dict[str, Any]] = {
    "case_starts": 18,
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
        "market": {
            "copy_vs_db": {"cents_diff": 0, "common": 3054, "diff_first": []},
            "etf": {"first": "2014-04-09", "last": "2026-12-07", "rows": 3106},
            "etf_dropped": 0,
            "kospi": {"first": "2014-04-10", "last": "2026-12-04", "rows": 3104},
            "kospi_dropped": 0,
        },
    },
    "evaluable": {"box": 37, "defer": 130, "rebound": 25, "up": 102},
    "excluded": {},
    "masked": {"case": 0, "regime": 0, "trend1": 0, "trend2": 0},
    "rebound": {
        "cases": 11,
        "overlap": {"alone": 10, "box": 3, "up": 12},
        "starts": [
            "2021-10-06",
            "2022-01-25",
            "2022-06-15",
            "2022-09-26",
            "2023-01-02",
            "2023-10-20",
            "2024-08-05",
            "2024-11-13",
            "2025-04-07",
            "2026-03-04",
            "2026-06-08",
        ],
    },
    "regimes": {"box": 37, "defer": 130, "rebound": 25, "up": 102},
    "sapal": {
        "box": 39,
        "evidence": {
            "batches": 1,
            "ex_dates": ["2026-10-29"],
            "raw_days": 27,
            "raw_first": "2026-10-29",
            "raw_last": "2026-12-04",
            "records": 1,
            "spans": [["2026-10-29", "2026-12-04"]],
        },
        "full_raw": [
            ["2026-10-30", "defer"],
            ["2026-11-06", "defer"],
            ["2026-11-13", "rebound"],
            ["2026-11-20", "defer"],
        ],
        "order": 0,
        "range": ["2021-01-08", "2026-12-04"],
        "raw": 0,
        "recent": [
            ["2026-10-30", "defer", 3, 10, None],
            ["2026-11-06", "defer", 3, 10, None],
            ["2026-11-13", "rebound", 3, 10, None],
            ["2026-11-20", "defer", 3, 10, None],
            [
                "2026-11-27",
                "defer",
                1,
                5,
                "11/30 ~ 12/7 가격 행 중 12/7부터 원가격 · 분배락 확인 근거가 없고, 12/11까지의 평가 창도 미완료",
            ],
            [
                "2026-12-04",
                "box",
                1,
                0,
                "12/7 가격 행은 있으나 원가격 · 분배락 확인 근거가 없고, 12/18까지의 평가 창도 미완료",
            ],
        ],
        "regimes": {"box": 39, "defer": 141, "rebound": 26, "up": 103},
        "stops": {"판단일 원가격 근거 · 분배락 확인 없음": 38, "평가 창 미완료": 1},
        "weeks": 309,
        "window": 38,
    },
    "trend": {
        "box": {"CC": 13, "CH": 3, "HC": 2, "HH": 19},
        "defer": {"CC": 73, "CH": 9, "HC": 9, "HH": 39},
        "rebound": {"CC": 5, "CH": 4, "HH": 16},
        "up": {"CC": 10, "HC": 5, "HH": 87},
    },
    "weeks": {"first": "2021-01-08", "last": "2026-08-21", "n": 294},
    "why": {"none": 114, "overlap": 16},
    "years": {
        "2021": {"box": 9, "defer": 27, "rebound": 3, "up": 13},
        "2022": {"box": 6, "defer": 32, "rebound": 6, "up": 8},
        "2023": {"box": 6, "defer": 25, "rebound": 4, "up": 17},
        "2024": {"box": 6, "defer": 27, "rebound": 2, "up": 17},
        "2025": {"box": 7, "defer": 8, "rebound": 8, "up": 29},
        "2026": {"box": 3, "defer": 11, "rebound": 2, "up": 18},
    },
}

# 첫 공식 잠금(20261209T062523Z_acc1fca0)이 쓴 잠금 해시 목록 — 정정 잠금 뒤에도 그 잠금을 읽기 위해 남긴다
CODE_FILES_V1 = (
    "app/regime_compare/__init__.py",
    "app/regime_compare/protocol.py",
    "app/regime_compare/inputs.py",
    "app/regime_compare/regimes.py",
    "app/regime_compare/weekly.py",
    "app/regime_compare/sapal.py",
    "app/regime_compare/study.py",
    "app/regime_compare/flow.py",
    "app/drawdown_reentry/__init__.py",
    "app/drawdown_reentry/protocol.py",
    "app/drawdown_reentry/data.py",
    "app/drawdown_reentry/signals.py",
    "app/grid_paper/prices.py",
    "app/grid_paper/records.py",
    "app/range_paper/inputs.py",
    "app/range_paper/availability.py",
    "app/__init__.py",
    "app/entry_timing/__init__.py",
    "app/entry_timing/data.py",
    "app/entry_timing/protocol.py",
    "app/krx_sealed_reader.py",
    "app/ml_evidence/__init__.py",
    "app/ml_evidence/store.py",
)
# 잠금 해시 대상 = 계산 경로 파일 + flow.py(계산 모듈이 불러오는 app 모듈 전부 · 빈 __init__ 포함 ·
# 시험 test_code_files_cover_calc_imports 가 새 프로세스에서 실측해 대조 · V1 에서 빠졌던 8개를 더함)
CODE_FILES = CODE_FILES_V1 + (
    "app/grid_paper/__init__.py",
    "app/grid_paper/plan.py",
    "app/grid_paper/replay.py",
    "app/market_briefing/__init__.py",
    "app/market_briefing/calendar.py",
    "app/ml_baseline_snapshot.py",
    "app/range_paper/__init__.py",
    "app/range_paper/rules.py",
)
# 잠금 id → 그 잠금이 쓴 해시 목록(여기 없는 잠금은 CODE_FILES)
LOCK_CODE_FILES = {"20261209T062523Z_acc1fca0": CODE_FILES_V1}
# 실행 때 늘 보관하는 나머지(잠금 해시 밖) — 실행 끝에 불러와 있던 app.* 모듈 전체를 더한다
ARCHIVE_EXTRA = (
    "app/regime_compare/records.py",
    "app/regime_compare/report.py",
    "scripts/run_regime_compare.py",
)
# 검산 기록에 해시를 남기는 검산 쪽 코드
VERIFY_CODE = (
    "app/regime_compare/verify.py",
    "app/regime_compare/verify_calc.py",
    "app/regime_compare/records.py",
    "app/regime_compare/report.py",
    "app/regime_compare/protocol.py",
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
    market_db: Path = REPO / MARKET_DB
    ev_root: Path = (
        REPO  # 근거 파일을 읽을 저장소(count · lock) · 실행 · 검산은 잠금 사본
    )
    root: Path = ROOT
    repo: Path = REPO
    expected: Optional[dict] = None
    use_expected: bool = True

    def want(self) -> Optional[dict]:
        """잠금이 대조할 분모 기대값 — 시험이 넣은 값 · 없으면 protocol.EXPECTED."""
        if self.expected is not None:
            return self.expected
        return EXPECTED if self.use_expected else None

    def dd(self) -> DP.Config:
        """POC7-10 자료 함수(read_source · input_doc · parse_input · load_etf · make_line)에 넘길 설정."""
        return DP.Config(
            db=self.db,
            version=self.version,
            file_sha=self.file_sha,
            content_sha=self.content_sha,
            kospi_src=self.kospi_src,
            kospi_sha=self.kospi_sha,
            axis_end=self.axis_end,
            root=self.root,
            repo=self.repo,
        )


def recipe(cfg: Config) -> dict[str, Any]:
    """결과 전 잠금 설정 — 실행 · 검산이 같은 값을 쓴다."""
    return {
        "protocol": PROTOCOL_ID,
        "decided": working_values(),
        "kospi": {
            "source": DP.rel_src(cfg.dd()),
            "sha256": cfg.kospi_sha,
            "axis_end": cfg.axis_end,
        },
        "week": "판단일 = 공통 축에서 ISO 달력 주(월 ~ 일)마다 마지막 거래일 · 범위 안",
        "shape": "앞 = k[j−19 .. j−10] · 최근 = k[j−9 .. j] · k = round(100 × 코스피 종가) · "
        "상승 = H2 > H1 그리고 L2 > L1 · "
        "박스 = 2·겹친 길이 ≥ 20일 폭 그리고 (H2 < H1 그리고 L2 < L1) 아님 · 폭 0 = 유보",
        "rebound": "POC7-10 사례(10·k ≤ 9·60일 고점 · 전날 미충족 → 당일 충족 · 앞 E 뒤 · E = S + 60) "
        "안 S < j ≤ E · "
        "L = min(k[S .. j]) · 100·k[j] ≥ 105·L · (S, j] 에 10·k ≥ 11·L 인 날 없음",
        "classify": "반등이면 반등 · 아니면 상승 · 박스 중 하나만 맞을 때 그 행 · 둘 다 · 둘 다 아님 · 폭 0 = 유보 · "
        "20 · 60거래일 미만 = 유보(사유)",
        "trend": "판단일 · 5일째 종가에 60·k > sum(k[t−59 .. t]) 면 보유 · 같거나 낮으면 현금 · 다음 거래일 시가에 필요한 거래만",
        "trade": "매수 = 현금 W 로 x = W ÷ (1 + 0.002) 어치 · 수량 = x ÷ O* · "
        "매도 = 수량 × O* × (1 − 0.002) · 수량 반올림 없음",
        "value": "1 ~ 9일째 = 현금 + 수량 × I · 10일째 = 현금 + 수량 × I × (1 − 0.002)(순청산)",
        "mdd": "시작 원금 100 → 1 ~ 9일째 종가 평가액 → 10일째 순청산액에서 앞선 최고액 대비 가장 깊은 비율(음수 · 없으면 0)",
        "trades": "모의 체결 수 + 10일째 남은 보유의 종료 가정 매도 1회",
        "exclude": "1 · 6일째 시가(유한 양수 · 체결 가능) · 1 ~ 10일째 종가(행 · 유한 양수) · 판단일 ~ 10일째 연결 구간 하나 · "
        "판단일 · 5일째 추세 신호 · 축 끝 — 하나라도 없으면 세 선택 모두 제외(사유)",
        "tie": "|바로 진입 − 대기| ≤ 1e-12 = 동률 · 판정 전 반올림 없음 · 평균 = math.fsum ÷ 주 수 · "
        "가장 불리한 주 = 바로 진입 − 대기 최소(같으면 앞 날짜) · 낙폭 가장 깊은 주 = 최솟값(같으면 앞 날짜)",
        "sapal": "판단일 = 맥 시세 DB 코스피 축의 달력 주 마지막 거래일(2021-01-08 ~ 2026-12-04) · 같은 상황 규칙 · "
        "박스 → 10일 창(코스피 · 069500 날짜 합집합 다음 10일)이 모두 확정 행(장 마감 ≤ 받은 시각 ≤ 관찰 시각) → "
        "판단일 · 10일 모두 네 값 맞음 · 원가격 근거(POC7-17 근거 기록 네 값 같음) · 분배락 확인 기간 안 · "
        "판단일 뒤 분배락 없음 → 체결 순서(확인 대상 0주 · 판정 Q2 (a))",
        "price_note": PRICE_NOTE,
        "read_note": READ_NOTE,
        "adoption": ADOPTION,
    }
