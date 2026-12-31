"""POC8-10 — 한 번만 읽는 거래일 판정이 `check_trading_day` 와 날마다 같다 · 한 조회가 거래일 파일을 되풀이해 읽지 않는다."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app import api_forward_record as FR
from app import api_selection_compare as SC
from app import selection_compare_job as JOB
from app import trading_day_once as TD
from app.candidate_compare import current as CU
from app.market_briefing import calendar as CAL
from tests import test_poc7_08_selection_compare as S

base, env = S.base, S.env
# 아래 조회 시험은 시험 달력(env)이 아니라 실제 판정으로 — 연결이 빠지면 날마다 파일을 읽는 기본 판정이 쓰인다
ONCE, DEFAULT = TD.once, CU.default_is_trading

DAYS = [
    (date(2024, 12, 20) + timedelta(days=i)).isoformat() for i in range(0, 1500)
]  # 연도 파일 앞 · 안 · 뒤
ODD = ["", "2026-02-30", "20260918", "2026-09-18junk", "2026-09-18T09:00:00", "날짜"]


def _file(folder, year: int, rows: list[str], head: str = "date") -> None:
    (folder / f"krx_trading_days_{year}.csv").write_text(
        "\n".join([head, *rows]) + "\n", encoding="utf-8"
    )


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(CAL, "CALENDAR_DIR", tmp_path)
    return tmp_path


def _same() -> None:
    f = TD.once()
    assert [f(d) for d in DAYS + ODD] == [
        CAL.check_trading_day(d).ok for d in DAYS + ODD
    ]


@pytest.mark.parametrize("years", [(), (2026,), (2026, 2027)])
def test_same_as_check_trading_day(folder, years):
    for y in years:  # 셋째 주 금요일을 뺀 평일 — 평일 규칙과 다른 목록이어야 구별된다
        rows = [
            d
            for d in DAYS
            if d.startswith(str(y))
            and date.fromisoformat(d).weekday() < 5
            and not (date.fromisoformat(d).weekday() == 4 and 15 <= int(d[8:]) <= 21)
        ]
        _file(folder, y, rows)
    _same()


@pytest.mark.parametrize(
    "rows, head",
    [
        ([], "date"),  # 머리만
        (["2026-01-02"], "day"),  # 다른 머리
        (["not-a-date", "20260918"], "date"),  # 읽을 날짜 없음
        (["2026-01-02", "20260918", "2026-13-01"], "date"),  # 섞임
    ],
)
def test_broken_file_same_as_check_trading_day(folder, rows, head):
    _file(folder, 2026, rows, head)
    _same()


def test_unreadable_folder_same_as_check_trading_day(folder, monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("읽기 실패")

    monkeypatch.setattr(CAL, "load_calendar", boom)
    _same()


def test_next_request_reads_the_new_file(folder):
    _file(folder, 2026, ["2026-01-02"])
    first = TD.once()
    _file(folder, 2026, ["2026-01-02", "2026-01-05"])
    assert first("2026-01-05") is False  # 한 요청 동안은 한 판
    assert TD.once()("2026-01-05") is True


@pytest.mark.parametrize("name", ["전향 기록", "비교 상태", "비교 계산"])
def test_one_read_does_not_reread_the_files(env, monkeypatch, name):
    """기준 주 계산이 KODEX 200 날짜 수만큼 파일을 다시 읽지 않는다(화면 10초 제한 초과의 원인)."""
    monkeypatch.setattr(TD, "once", ONCE)
    monkeypatch.setattr(CU, "default_is_trading", DEFAULT)
    real, n = CAL.load_calendar, []
    monkeypatch.setattr(
        CAL, "load_calendar", lambda *a, **k: (n.append(1), real(*a, **k))[1]
    )
    if name == "전향 기록":
        monkeypatch.setattr(FR, "_normalize", lambda db: None)
        monkeypatch.setattr(FR, "_now", lambda: S.SUN)
        assert FR._status(env["db"], env["cfg"])["week"]["expected"]
    elif name == "비교 상태":
        monkeypatch.setattr(SC, "_run_job", lambda db, chosen: {"state": "x"})
        assert SC._status(env["db"], env["cfg"])["week"]["expected"]
    else:
        chosen = SC._lock_of(env["cfg"])[1]
        assert JOB.compute(env["db"], chosen)
    assert len(n) <= 3
