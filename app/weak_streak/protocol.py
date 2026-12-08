"""POC7-19 고정값 · 판정 수치 · 사전 기대값 · 설정(PLAN V1 · 설계자 PLAN 판정 2026-12-08 Q1 ~ Q6 (a)).

```text
신호    ISO 주 마지막 거래일 D(069500 축) · 직전 주 D′ = 축의 바로 앞 신호일 · 범위 2021-01-08 ~ 2026-08-21
상대    1개월 연결 가격 수익률 − 같은 창의 069500 수익률 · 창 = D − 30일 이후 첫 거래일 ~ D(두 끝 행 · 같은 구간)
대상    D 에 행 · 그날 이름이 제외 낱말 아님 · 그날 지수명이 국내 주식형(MAIN = 공식 일치 + 명칭 추정 ·
        OFFICIAL = 공식 일치만) · 지수명에 '선물' 없음 · 069500 과 같은 지수명 묶음 전체 제외(판정 Q1)
대표    그날 지수명 하나 = 한 묶음 · 이번 주 · 직전 주 상대 수익률이 모두 있는 종목 중 종목코드 글자 순 첫 종목
그룹    약세 전환 = 이번 주 < 0 · 직전 주 ≥ 0 · 연속 약세 = 둘 다 < 0
짝      |이번 주 상대 수익률 차이| ≤ 0.01(포함) · (차이, 전환 코드, 연속 코드) 순 · 한 주 한 종목 한 번
D20     min(0, min_k=1..20 연결 종가(D+k) ÷ 연결 종가(D) − 1) · D+k = 069500 축 다음 k번째 거래일
        · 두 종목 모두 행 · 같은 가격 구간 · 연결 종가가 있어야 · 아니면 쌍 평가 보류(다시 고르지 않음)
지표    쌍 차이 = 전환 D20 − 연속 D20 · 주 값 = 평가 가능한 쌍 평균 · 전체 = 유효 주 평균(같은 비중)
        · 불확실성 = POC7-01 study.bootstrap(예정 주 자리 · 13주 순환 블록 · 2,000회 · 시드 20261122)
판정    자료 요건(유효 주 ≥ 52 · 쌍 ≥ 260 · 하위 구간마다 유효 주 ≥ 26) → 전체 ≤ 0 = 추가 효용 미관측
        → 전체 ≥ +1.00%p · 하위 둘 이상 > 0 · 95% 하한 > 0 = 연구 후보 → 나머지 = 회고 설명
```
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Any, Optional

from app.entry_timing import classify as CL
from app.entry_timing import protocol as EP

CheckRequired = EP.CheckRequired

PROTOCOL_ID = "poc7-19-v1"
SCHEMA = {
    "count": "poc7_19_count_v1",
    "lock": "poc7_19_lock_v1",
    "run": "poc7_19_run_v1",
    "report": "poc7_19_report_v1",
    "weeks": "poc7_19_weeks_v1",
    "archive": "poc7_19_archive_v1",
    "verify": "poc7_19_verify_v1",
    "check": "poc7_19_check_v1",
}
REPO = EP.REPO
ROOT = REPO / "state" / "ml" / "research" / "poc7_19"

BENCH = EP.BENCH  # 069500 — 상대 수익률 기준(판정 Q1 · 기준으로 계속 씀)
LOOKBACK = EP.LOOKBACK_DAYS  # 30일(운영 1개월 규칙)
BAND = Fraction(1, 100)  # 짝 폭 1.00%p(포함 · 저장 가격의 정확한 값으로 비교 · 판정 Q3)
HORIZON = 20  # D20 거래일
SPAN = ("2021-01-08", "2026-08-21")  # 신호일 범위(설계 §3)
SUBS = EP.SUBS  # 신호일 기준 2021–22 · 2023–24 · 2025–26
SUB_NAMES = ("2021–22", "2023–24", "2025–26/08")
VARIANTS = ("MAIN", "OFFICIAL")
BASE_VARIANT = "MAIN"  # 판정(판정 Q2)
VARIANT_NAMES = {
    "MAIN": "공식 일치 + 명칭 추정(판정)",
    "OFFICIAL": "공식 일치만(참고 · 대표와 짝을 다시 정함)",
}
TURN, PERSIST = "TURN", "PERSIST"
GROUP_NAMES = {TURN: "약세 전환", PERSIST: "연속 약세"}

WEEKS_MIN = 52  # 평가 가능한 짝이 있는 주(판정 Q4)
PAIRS_MIN = 260  # 평가 가능한 짝(전체)
SUB_WEEKS_MIN = 26  # 하위 구간마다 유효 주
DIFF_MIN = 0.01  # 연구 후보 최소 전체 값(+1.00%p)
SUB_WINS_MIN = 2  # 하위 세 구간 중 평균 > 0 인 구간 수
VERDICTS = {
    "UNDECIDABLE": "판정 불가",
    "NOT_OBSERVED": "추가 효용 미관측",
    "CANDIDATE": "연구 후보",
    "RETRO": "회고 설명",
}
CRITERIA = (
    ("c1", "전체 주평균 차이 ≥ +1.00%p"),
    ("c2", "하위 세 구간 중 둘 이상 평균 차이 > 0"),
    ("c3", "전체 95% 구간 하한 > 0"),
)
REQUIREMENTS = (
    ("weeks", f"평가 가능한 짝이 있는 주 ≥ {WEEKS_MIN}"),
    ("pairs", f"평가 가능한 짝 ≥ {PAIRS_MIN}"),
    ("subs", f"하위 구간마다 유효 주 ≥ {SUB_WEEKS_MIN}"),
)
HOLD = {
    "AXIS_SHORT": "자료 축 끝(20거래일 없음)",
    "NO_ROW": "이후 20거래일 중 행 없음",
    "SEG_BREAK": "이후 20거래일 중 가격 구간 끊김",
    "NO_PRICE": "이후 20거래일 중 연결 종가 없음",
}
EXCLUDE = {
    "name": "그날 이름 제외 낱말(인버스 · 레버리지 · 2X · 2배 · 합성 · 선물)",
    "not_de": "국내 주식형 아님(공식 · 명칭 추정)",
    "unknown": "분류 미확인",
    "estimated": "명칭 추정(공식 일치만 비교에서 뺌)",
    "futures_index": "지수명에 '선물'",
    "bench_index": "기준(069500)과 같은 지수 묶음(판정 Q1)",
    "no_now": "이번 주 상대 수익률 없음",
    "no_prev": "직전 주 상대 수익률 없음",
}
ANSWERS = {  # 결과 첫 장의 답(판정마다 결과 전에 고정)
    "UNDECIDABLE": "판정 불가 — 자료 요건(유효 주 · 짝 수 · 하위 구간 주 수)을 채우지 못했다",
    "NOT_OBSERVED": "근거 없음 — 같은 주 비슷한 약세 폭에서 연속 약세 쪽 후속 하락폭이 평균적으로 더 크지 않았다",
    "CANDIDATE": "연구 후보 — 같은 주 비슷한 약세 폭이면 연속 약세 쪽을 먼저 점검할 회고 근거가 기준을 모두 넘었다"
    "(운영 적용은 별도 판단)",
    "RETRO": "회고 설명 — 연속 약세 쪽 후속 하락폭이 평균적으로 더 컸지만 연구 후보 기준을 모두 넘지는 못했다",
}
DIRECTION = {
    "POS": "연속 약세 쪽 하락폭이 더 큼(차이 > 0)",
    "NONPOS": "더 크지 않음(차이 ≤ 0)",
}
PRICE_NOTE = "봉인 KRX 기준가 연결 가격 · 분배금 현금흐름 별도 계상 없음"
SCOPE = "국내 주식형 ETF 의 기초지수 대표 · 같은 주 비슷한 약세 폭(1.00%p 이내) · 회고 확인 · 운영 채택 아님"
DIFF_NOTE = "차이 = 약세 전환 D20 − 연속 약세 D20 · 양수 = 연속 약세 쪽 하락폭이 더 큼"
LIMITS = (
    "이번 주와 직전 주의 1개월 창이 겹친다",
    "회고 구간(2021 ~ 2026)은 다른 연구에서 이미 쓴 기간이다",
    "당시 자료 공개 시각(공개 일정상 다음 거래일 08:00 · 실제 수신 시각 미확인)과 분류(2026-09-27 기본정보 · "
    "명칭 추정) 복원에 한계가 있다",
    "D20 은 사후에 관측한 종가 하락폭이며, 비슷한 약세 폭에서 관측한 관계로 해석한다",
    "기준 묶음 제외(판정 Q1)는 그날 지수명이 069500 과 글자까지 같은 종목만 뺀다 · "
    "'코스피 200 TR' 처럼 이름이 다른 같은 계열 지수를 따르는 종목은 대표 · 짝에 남는다",
)


# 잠금 대상 = 실행 경로(count · lock · run)가 불러오는 계산 코드(시험이 실제 불러온 모듈과 대조)
CODE_FILES = (
    "app/__init__.py",
    "app/weak_streak/__init__.py",
    "app/weak_streak/protocol.py",
    "app/weak_streak/population.py",
    "app/weak_streak/outcome.py",
    "app/weak_streak/summary.py",
    "app/weak_streak/flow.py",
    "app/entry_timing/__init__.py",
    "app/entry_timing/classify.py",
    "app/entry_timing/data.py",
    "app/entry_timing/flow.py",
    "app/entry_timing/protocol.py",
    "app/entry_timing/report.py",
    "app/entry_timing/study.py",
    "app/entry_timing/weekly.py",
    "app/krx_sealed_reader.py",
    "app/ml_baseline_snapshot.py",
    "app/ml_evidence/__init__.py",
    "app/ml_evidence/store.py",
)
# 보관만(잠금 해시 밖 · 결과 뒤 검산 쪽 정정 허용)
ARCHIVE_EXTRA = (
    "app/weak_streak/verify.py",
    "app/weak_streak/verify_calc.py",
    "app/weak_streak/crosscheck.py",
    "scripts/run_weak_streak.py",
)

# 사전 기대값 — count 실측(신호 시점 값 · 이후 행 유무 · 가격 구간만 · 결과 전 고정). lock · run 이 다시 세어 다르면 멈춘다.
# count 20261208T114328Z_5a482173(2026-12-08 · 맥북 · 봉인 판 fe3022e9… · 기본정보 CSV 0f0c0742…)
EXPECTED: Optional[dict[str, Any]] = {
    "common": {
        "ex_name": 53130,
        "ex_not_de": 85000,
        "ex_unknown": 6445,
        "listed": 228944,
    },
    "first": "2021-01-08",
    "last": "2026-08-21",
    "unknown": {
        "제공사 이름만 · 이름만으로 판단 어려움": 6310,
        "충돌(국내 · 해외 낱말 함께)": 135,
    },
    "variants": {
        "MAIN": {
            "bench_group": {
                "excluded": 4915,
                "first_week_rep_not_bench": "2025-03-21",
                "reps_not_bench": ["0007N0"],
                "weeks": 294,
                "weeks_rep_not_bench": 75,
            },
            "first_pairs": [
                ["266390", "367740", None],
                ["139240", "325020", None],
                ["315960", "226980", None],
                ["292050", "104520", None],
                ["139220", "325010", None],
                ["289040", "213610", None],
                ["229200", "210780", None],
                ["091160", "275290", None],
                ["270800", "367760", None],
                ["234310", "337120", None],
                ["117680", "131890", None],
                ["261070", "309210", None],
            ],
            "first_week": "2021-01-08",
            "pairs_sha": "8ca5aac83aa0623b97da60d7ea570c462b38fc96e7981a92ecf113018e522a63",
            "subs": [
                {"pairs_evaluable": 1460, "weeks": 104, "weeks_evaluable": 104},
                {"pairs_evaluable": 1987, "weeks": 104, "weeks_evaluable": 104},
                {"pairs_evaluable": 1971, "weeks": 86, "weeks_evaluable": 85},
            ],
            "totals": {
                "ex_bench_index": 4915,
                "ex_estimated": 0,
                "ex_futures_index": 0,
                "ex_no_now": 915,
                "ex_no_prev": 214,
                "hold_AXIS_SHORT": 0,
                "hold_NO_PRICE": 0,
                "hold_NO_ROW": 3,
                "hold_SEG_BREAK": 0,
                "now_pos": 26954,
                "now_zero": 0,
                "pairs": 5421,
                "pairs_estimated": 82,
                "pairs_evaluable": 5418,
                "persist": 25925,
                "persist_unmatched": 20504,
                "reps": 58974,
                "reps_estimated": 444,
                "reps_official": 58530,
                "turn": 6095,
                "turn_unmatched": 674,
                "valid": 78325,
                "valid_estimated": 444,
                "valid_official": 77881,
            },
            "weeks_evaluable": 293,
            "weeks_with_pair": 293,
        },
        "OFFICIAL": {
            "bench_group": {
                "excluded": 4915,
                "first_week_rep_not_bench": "2025-03-21",
                "reps_not_bench": ["0007N0"],
                "weeks": 294,
                "weeks_rep_not_bench": 75,
            },
            "first_pairs": [
                ["266390", "367740", None],
                ["139240", "325020", None],
                ["315960", "226980", None],
                ["292050", "104520", None],
                ["139220", "325010", None],
                ["289040", "213610", None],
                ["229200", "210780", None],
                ["091160", "275290", None],
                ["270800", "367760", None],
                ["234310", "337120", None],
                ["117680", "131890", None],
                ["261070", "289480", None],
            ],
            "first_week": "2021-01-08",
            "pairs_sha": "6f088dec4a4fc809270f74076ab0ae76ec73d1b5b8d5e50c5ddcb4bc9a5fcdd6",
            "subs": [
                {"pairs_evaluable": 1436, "weeks": 104, "weeks_evaluable": 104},
                {"pairs_evaluable": 1972, "weeks": 104, "weeks_evaluable": 104},
                {"pairs_evaluable": 1971, "weeks": 86, "weeks_evaluable": 85},
            ],
            "totals": {
                "ex_bench_index": 4915,
                "ex_estimated": 444,
                "ex_futures_index": 0,
                "ex_no_now": 915,
                "ex_no_prev": 214,
                "hold_AXIS_SHORT": 0,
                "hold_NO_PRICE": 0,
                "hold_NO_ROW": 1,
                "hold_SEG_BREAK": 0,
                "now_pos": 26717,
                "now_zero": 0,
                "pairs": 5380,
                "pairs_estimated": 0,
                "pairs_evaluable": 5379,
                "persist": 25764,
                "persist_unmatched": 20384,
                "reps": 58530,
                "reps_estimated": 0,
                "reps_official": 58530,
                "turn": 6049,
                "turn_unmatched": 669,
                "valid": 77881,
                "valid_estimated": 0,
                "valid_official": 77881,
            },
            "weeks_evaluable": 293,
            "weeks_with_pair": 293,
        },
    },
    "weeks": 294,
    "weeks_bench_invalid": 0,
    "weeks_sha": "2bd66e73328aad538a00083ca4a390009eab47c591ce62aed0ab55a41e60ba4d",
}


@dataclass(frozen=True)
class Config:
    """경로 · 고정값 묶음. 시험은 tmp 경로와 자기 기대값을 넣는다(라이브 DB 를 열지 않는다)."""

    db: Path = EP.DB
    version: str = EP.VERSION
    file_sha: Optional[str] = EP.FILE_SHA
    content_sha: Optional[str] = EP.CONTENT_SHA
    csv_path: Path = EP.CSV_PATH
    csv_sha: Optional[str] = EP.CSV_SHA
    root: Path = ROOT
    repo: Path = REPO
    span: tuple = SPAN
    subs: tuple = SUBS
    expected: Optional[dict] = field(default_factory=lambda: EXPECTED)

    def entry_timing(self) -> EP.Config:
        """봉인 읽기(POC7-01 data.load)에 넘길 설정 — 경로 · 해시만."""
        return EP.Config(
            db=self.db,
            version=self.version,
            file_sha=self.file_sha,
            content_sha=self.content_sha,
            csv_path=self.csv_path,
            csv_sha=self.csv_sha,
            root=self.root,
            repo=self.repo,
            expected=None,
        )


def recipe(cfg: Config) -> dict[str, Any]:
    """결과 전 잠금 설정 — 실행 · 검산이 같은 값을 쓴다(PLAN §1 ~ §6 · 판정 §1 · §2)."""
    band = f"{BAND.numerator}/{BAND.denominator}"
    return {
        "protocol": PROTOCOL_ID,
        "bench": BENCH,
        "signal": "ISO 주 마지막 거래일(069500 축) · 직전 주 = 축의 바로 앞 신호일",
        "window": f"신호일 − {LOOKBACK}일 이후 첫 거래일 ~ 신호일 · 두 끝 행 · 같은 가격 구간 · 연결 가격 양수",
        "relative": f"ETF 1개월 연결 가격 수익률 − 같은 창 {BENCH} 수익률(이번 주 · 직전 주 각각)",
        "exact": "부호 · 짝 폭 · 정렬 = 저장 연결 가격의 정확한 유리수 값 · 기록 값 = 그 수에 가장 가까운 부동소수",
        "name_filter": "그날 이름에 인버스 · 레버리지 · 2X · 2배 · 합성 · 선물(POC7-01 weekly.name_excluded)",
        "classification": CL.rule_text(),
        "variants": VARIANT_NAMES,
        "base_variant": BASE_VARIANT,
        "futures_index": "지수명에 '선물'이 있으면 제외",
        "bench_index": f"그날 {BENCH} 과 같은 지수명 묶음 전체를 대표 · 짝에서 제외(판정 Q1)",
        "index_identity": "그날 지수명(IDX_IND_NM · 앞뒤 공백 정리) 하나 = 한 묶음",
        "representative": "이번 주 · 직전 주 상대 수익률이 모두 있는 종목 중 종목코드 글자 순 첫 종목",
        "groups": {
            TURN: "이번 주 < 0 · 직전 주 ≥ 0",
            PERSIST: "이번 주 < 0 · 직전 주 < 0",
        },
        "pairing": {
            "band": band,
            "rule": f"|이번 주 상대 수익률 차이| ≤ {band}(포함 · 반올림 없음 · 저장 연결 가격의 정확한 유리수 값으로 비교)",
            "order": "(차이, 약세 전환 종목코드, 연속 약세 종목코드) 오름차순 · 두 종목 모두 짝이 없을 때만",
        },
        "d20": {
            "horizon": HORIZON,
            "rule": "min(0, min_k=1..20 연결 종가(D+k) ÷ 연결 종가(D) − 1)",
            "days": "069500 축의 다음 20거래일(두 종목 공통)",
            "hold": HOLD,
        },
        "metric": {
            "pair": DIFF_NOTE,
            "week": "그 주 평가 가능한 쌍 차이의 평균(없으면 빈 자리)",
            "overall": "유효 주 값의 평균(주마다 같은 비중)",
        },
        "bootstrap": {
            "block_weeks": EP.BLOCK_WEEKS,
            "draws": EP.DRAWS,
            "seed": EP.SEED,
            "function": "app.entry_timing.study.bootstrap · 예정 주 자리(빈 주 = 빈 자리) · 주 값",
        },
        "criteria": {
            "weeks_min": WEEKS_MIN,
            "pairs_min": PAIRS_MIN,
            "sub_weeks_min": SUB_WEEKS_MIN,
            "diff_min": DIFF_MIN,
            "sub_wins_min": SUB_WINS_MIN,
            "order": "판정 불가(자료 요건) → 추가 효용 미관측(전체 ≤ 0) → 연구 후보(c1 · c2 · c3) → 회고 설명",
        },
        "span": list(cfg.span),
        "subs": [list(s) for s in cfg.subs],
        "price_note": PRICE_NOTE,
    }
