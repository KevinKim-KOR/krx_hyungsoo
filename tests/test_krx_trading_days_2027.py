"""POC8-08 Q8 — 2027 거래일 파일(PLAN V1 §5 T1 ~ T5 · 설계자 PLAN 판정 2026-12-25).

2027 = 평일 261일 − 평일 휴장 16일 = 245 거래일(실측 구간 없음 · 모두 `USER_CONFIRMED` · 판정 Q1 (a)).
기대값은 생성기 상수가 아니라 이 파일의 고정 목록이다. 모든 시험은 임시 폴더에서 돈다(라이브 `state/` 쓰기 0).
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
from datetime import date, timedelta
from pathlib import Path

import pytest

from app.grid_compare import records as R
from app.grid_compare.schedule import CLOSED, OPEN, Schedule
from app.grid_paper.prices import is_trading
from app.market_briefing.calendar import (
    SOURCE_SNAPSHOT,
    SOURCE_WEEKDAY_FALLBACK,
    check_trading_day,
    load_calendar,
)
from app.trading_day_lag import expected_previous_trading_day
from tests._live_guard import PROJECT_ROOT
from tests._poc8_08_fixture import add_evidence, kst
from tests.test_poc8_08_api import (  # noqa: F401 — env = POC8-08 API 고정 자료(임시 저장소)
    december,
    env,
    get,
    obs_body,
    plan_body,
    post,
)

META = Path("state/market_meta")
F2026 = META / "krx_trading_days_2026.csv"
F2027 = META / "krx_trading_days_2027.csv"

# 2027 평일 휴장 16일(PLAN V1 §2 · 설계자 Q8 판정 §1 · 한국천문연구원 표 대조 · KRX 12/31 규정)
CLOSED_2027 = (
    "2027-01-01",
    "2027-02-08",
    "2027-02-09",
    "2027-03-01",
    "2027-05-03",
    "2027-05-05",
    "2027-05-13",
    "2027-07-19",
    "2027-08-16",
    "2027-09-14",
    "2027-09-15",
    "2027-09-16",
    "2027-10-04",
    "2027-10-11",
    "2027-12-27",
    "2027-12-31",
)

# 직전 거래일(PLAN V1 §5 T3 · 판정 §2 4행)
PREV_2027 = {
    "2027-01-04": "2026-12-30",
    "2027-02-10": "2027-02-05",
    "2027-03-02": "2027-02-26",
    "2027-05-04": "2027-04-30",
    "2027-05-06": "2027-05-04",
    "2027-05-14": "2027-05-12",
    "2027-07-20": "2027-07-16",
    "2027-08-17": "2027-08-13",
    "2027-09-17": "2027-09-13",
    "2027-10-05": "2027-10-01",
    "2027-10-12": "2027-10-08",
    "2027-12-28": "2027-12-24",
}


def _days(year: int) -> list[date]:
    d, out = date(year, 1, 1), []
    while d.year == year:
        out.append(d)
        d += timedelta(days=1)
    return out


def _weekdays_2027() -> list[str]:
    return [d.isoformat() for d in _days(2027) if d.weekday() < 5]


def _gen():
    path = PROJECT_ROOT / "scripts" / "build_krx_trading_days.py"
    spec = importlib.util.spec_from_file_location("_build_krx_trading_days", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


def _copy(dst: Path, *rels: Path) -> Path:
    dst.mkdir(parents=True, exist_ok=True)
    for rel in rels:
        shutil.copyfile(PROJECT_ROOT / rel, dst / rel.name)
    return dst


@pytest.fixture
def both(tmp_path) -> Path:
    return _copy(tmp_path / "both", F2026, F2027)


@pytest.fixture
def only2026(tmp_path) -> Path:
    return _copy(tmp_path / "only2026", F2026)


@pytest.fixture
def root(tmp_path) -> Path:
    r = tmp_path / "root"
    _copy(r / META, F2026, F2027)
    return r


# ---------------------------------------------------------------- T1 생성기


def test_build_2027_is_weekdays_minus_16_closed_days():
    rows = _gen().build(2027)
    days = [d for d, _ in rows]
    assert len(_weekdays_2027()) == 261
    assert days == [d for d in _weekdays_2027() if d not in CLOSED_2027]
    assert len(rows) == 245 and not set(CLOSED_2027) & set(days)
    assert {s for _, s in rows} == {"USER_CONFIRMED"}  # 판정 Q1 (a) · 실측 구간 없음
    # 연초 개장일 · 수능일은 거래일(날짜만 · 개장 시각은 각 기능의 시각 표 · 판정 Q2)
    assert "2027-01-04" in days and "2027-11-18" in days


@pytest.mark.parametrize("year,rel", [(2026, F2026), (2027, F2027)])
def test_generator_output_equals_committed_file(tmp_path, capsys, year, rel):
    """커밋할 2027 파일 = 생성기 출력 · 고친 생성기로 만든 2026 = 기존 2026 파일(바이트 그대로)."""
    assert _gen().main([str(year), "--out-dir", str(tmp_path)]) == 0
    assert (tmp_path / rel.name).read_bytes() == (PROJECT_ROOT / rel).read_bytes()


def test_committed_2027_file_rows():
    lines = (PROJECT_ROOT / F2027).read_bytes().split(b"\r\n")
    assert lines[0] == b"date,source" and lines[-1] == b""
    assert len(lines[1:-1]) == 245


# ---------------------------------------------------------------- T2 공통 판정


def test_common_verdict_every_2027_day(both):
    closed = set(CLOSED_2027)
    for d in _days(2027):
        v = check_trading_day(d.isoformat(), directory=both)
        assert v.decided_by == SOURCE_SNAPSHOT, d
        assert v.ok == (d.weekday() < 5 and d.isoformat() not in closed), d


def test_2026_verdicts_do_not_change_with_2027_file(both, only2026):
    for d in _days(2026):
        a = check_trading_day(d.isoformat(), directory=only2026)
        b = check_trading_day(d.isoformat(), directory=both)
        assert (a.ok, a.decided_by) == (b.ok, b.decided_by), d


def test_without_2027_file_weekday_holidays_were_trading_days(only2026):
    """파일 전(지금 계약 그대로): 평일 기본은 5/1 · 12/31 만 뺀다 → 2027 평일 공휴일 15일 = 거래일."""
    for day in CLOSED_2027[:-1]:
        v = check_trading_day(day, directory=only2026)
        assert (v.ok, v.decided_by) == (True, SOURCE_WEEKDAY_FALLBACK), day
    v = check_trading_day("2027-12-31", directory=only2026)
    assert (v.ok, v.decided_by) == (False, SOURCE_WEEKDAY_FALLBACK)


def test_2028_stays_weekday_fallback(both):
    v = check_trading_day("2028-01-03", directory=both)
    assert (v.ok, v.decided_by) == (True, SOURCE_WEEKDAY_FALLBACK)


# ---------------------------------------------------------------- T3 직전 거래일


@pytest.mark.parametrize("today,prev", sorted(PREV_2027.items()))
def test_previous_trading_day_with_2027(both, today, prev):
    assert expected_previous_trading_day(today, calendar_dir=both) == prev


def test_previous_trading_day_after_holiday_without_file(only2026):
    """파일 전에는 공휴일 다음 날의 직전 거래일이 그 공휴일로 잡혔다(평일 기본)."""
    assert (
        expected_previous_trading_day("2027-02-10", calendar_dir=only2026)
        == "2027-02-09"
    )


# ---------------------------------------------------------------- T4 POC8-08 일정


def _hm(pair) -> tuple[str, str]:
    return pair[0].strftime("%H:%M"), pair[1].strftime("%H:%M")


def test_schedule_statuses_with_2027(root):
    sc = Schedule.load(root)
    assert sc.file_years == (2026, 2027)
    days = (
        "2026-12-30",
        "2026-12-31",
        "2027-01-01",
        "2027-01-04",
        "2027-01-05",
        "2027-11-18",
    )
    assert [sc.status(d) for d in days] == [OPEN, CLOSED, CLOSED, OPEN, OPEN, OPEN]
    assert all(sc.status(d) == CLOSED for d in CLOSED_2027)
    # 1/4 는 파일에도 거래일이지만 정규장 시각은 확인 표(10:00 ~ 15:30)가 먼저다
    assert _hm(sc.session("2027-01-04")) == ("10:00", "15:30")
    assert _hm(sc.session("2027-01-05")) == ("09:00", "15:30")
    assert _hm(sc.session("2027-11-18")) == (
        "09:00",
        "15:30",
    )  # 판정 Q2 · KRX 시각 공지 뒤 보완


@pytest.mark.parametrize(
    "t,day,at",
    [
        ("2026-12-30T15:30:00", "2027-01-04", "10:00"),
        ("2027-01-04T09:59:59", "2027-01-04", "10:00"),
        ("2027-01-04T10:00:00", "2027-01-05", "09:00"),
        ("2027-02-05T15:30:00", "2027-02-10", "09:00"),
        ("2027-12-30T15:30:00", "2028-01-03", "09:00"),
    ],
)
def test_first_open_after_with_2027(root, t, day, at):
    if day.startswith("2028"):
        # 2028 은 파일이 없다 → 확인 필요(평일 기본을 쓰지 않는 POC8-08 계약 그대로)
        from app.grid_compare.schedule import Unconfirmed

        with pytest.raises(Unconfirmed) as e:
            Schedule.load(root).first_open_after(kst(t))
        assert e.value.day == "2028-01-03"
        return
    d, when = Schedule.load(root).first_open_after(kst(t))
    assert (d, when.strftime("%H:%M")) == (day, at)


def test_last_closed_after_jan_5_is_confirmed(root):
    sc = Schedule.load(root)
    assert sc.last_closed_confirmed(kst("2027-01-06T12:00:00")) == ("2027-01-05", None)
    assert sc.last_closed_confirmed(kst("2027-02-10T08:00:00")) == ("2027-02-05", None)


def test_schedule_evidence_has_both_files(root):
    ev = Schedule.load(root).evidence()
    assert ev["file_years"] == [2026, 2027]
    assert ev["files"] == [
        {
            "path": str(rel),
            "sha256": hashlib.sha256((PROJECT_ROOT / rel).read_bytes()).hexdigest(),
        }
        for rel in (F2026, F2027)
    ]


def _add_2027(root: Path) -> None:
    shutil.copyfile(PROJECT_ROOT / F2027, root / F2027)


def _december_through_1230(root: Path) -> None:
    december(
        root,
        "2026-12-30",
        fetched="2026-12-30T07:00:00Z",
        recorded="2026-12-30T16:30:00+09:00",
    )


@pytest.mark.parametrize(
    "t,start,open_at",
    [
        ("2027-01-04T09:59:59", "2027-01-04", "2027-01-04T10:00:00+09:00"),
        ("2027-01-04T10:00:00", "2027-01-05", "2027-01-05T09:00:00+09:00"),
    ],
)
def test_plan_at_jan_4_passes_schedule_with_2027(env, t, start, open_at):  # noqa: F811
    """판정 §2 2 · 3행: 1/4 개장 정각 경계 · 1/5 이후 일정 확인 통과 · 기존 마감 · 원가격 규칙은 그대로."""
    root = env["root"]
    _add_2027(root)
    _december_through_1230(root)
    env["clock"]["t"] = kst(t)
    s = get(env, "/grid-compare/state")
    assert s["forward"]["base_day"] == "2026-12-30"
    assert s["forward"]["next_open_at"] == open_at
    assert "확인 필요" not in (s["forward"]["blocked"] or "")
    body = plan_body(s)
    assert post(env, "/grid-compare/plans", body)["outcome"] == "recorded"
    rec = json.loads((root / R.PLAN_DIR / f"{body['request_id']}.json").read_text())
    assert (rec["start_day"], rec["start_open_at"]) == (start, open_at)
    assert [f["path"] for f in rec["schedule"]["files"]] == [str(F2026), str(F2027)]


def test_plan_at_jan_4_without_base_evidence_stops_on_evidence(env):  # noqa: F811
    root = env["root"]
    _add_2027(root)
    env["clock"]["t"] = kst("2027-01-04T10:00:00")
    s = get(env, "/grid-compare/state")
    assert "확인 필요" not in (s["forward"]["blocked"] or "")
    out = post(env, "/grid-compare/plans", plan_body(s))
    assert out["code"] == "NO_BASE"


def test_plan_and_observation_made_before_file_reopen_after_file(env):  # noqa: F811
    """기존 모의 기록 다시 열기(판정 '구현 범위'): 2026 파일만 있을 때 만든 계획 · 관찰 기록이 2027 파일 뒤에도
    그대로 읽히고, 시작점이 같으며, 1/5 '확인 필요' 멈춤이 풀린다(그 뒤는 기존 원가격 근거 규칙 · need)."""
    root = env["root"]
    _december_through_1230(root)
    env["clock"]["t"] = kst("2026-12-31T12:00:00")
    s = get(env, "/grid-compare/state")
    body = plan_body(s)
    assert post(env, "/grid-compare/plans", body)["outcome"] == "recorded"
    pid = body["request_id"]
    add_evidence(
        root,
        "f" * 32,
        [["2027-01-04", 83000, 83500, 82500, 83200]],
        fetched_at="2027-01-04T07:00:00Z",
        recorded_at="2027-01-04T16:30:00+09:00",
        ex={"from": "2027-01-04", "through": "2027-01-04", "ex_dates": []},
    )
    env["clock"]["t"] = kst("2027-01-06T12:00:00")
    v = get(env, "/grid-compare/plan", id=pid)
    assert v["result"]["last"] == "2027-01-04" and v["stop_kind"] == "schedule"
    assert v["stop"].startswith("2027-01-05 거래일 · 개장 시각 확인 필요")
    ob = obs_body(pid, v)
    assert post(env, "/grid-compare/observations", ob)["outcome"] == "recorded"
    _add_2027(root)
    after = get(env, "/grid-compare/plan", id=pid)
    assert after["unread"] == [] and after["plan"]["start_day"] == "2027-01-04"
    assert after["plan"]["start_open_at"] == "2027-01-04T10:00:00+09:00"
    assert after["result"]["last"] == "2027-01-04"
    assert after["stop_kind"] == "need" and "확인 필요" not in after["stop"]
    o = after["observations"][0]
    assert o["request_id"] == ob["request_id"] and o["again_why"] == ""
    assert o["stored"] == o["again"]


# ---------------------------------------------------------------- T5 POC7-17 이전 고정 가격 방식


def test_poc7_17_is_trading_uses_2027_file(both, only2026):
    cal = load_calendar(both)
    assert all(not is_trading(d, cal) for d in CLOSED_2027)
    assert is_trading("2027-01-04", cal) and is_trading("2027-11-18", cal)
    old = load_calendar(only2026)
    assert is_trading("2027-02-08", old)  # 파일 전 = 평일 기본(지금 계약)
