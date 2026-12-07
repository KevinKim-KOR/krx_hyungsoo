"""POC7-17 — 로컬 기록 엄격 읽기 · 평가 일봉 모으기(PLAN V2 §0 C1 · C4 · C6 · C7). 임시 저장소만."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.grid_paper import prices as PR
from app.grid_paper import records as RC
from app.grid_paper.plan import make_plan
from app.range_paper import inputs as IN
from tests._poc7_17_support import (
    BATCH,
    ROWS,
    SEED_RID,
    evidence_rec,
    make_root,
    put_basis,
    put_evidence,
    put_rows,
)

KST = timezone(timedelta(hours=9))
NOW = datetime(
    2026, 12, 7, 10, 0, tzinfo=KST
)  # 12/7(월) 장중 · 초기 근거 기록(09:24) 뒤
RID2 = "a" * 32


def ctx(root: Path, obs: datetime = NOW):
    rows = PR.read_rows(root)
    ev, bad = RC.load_evidence(root, obs)
    cov = PR.coverage(IN.read_basis(root, obs), ev)
    return rows, IN.calendar(root), PR.raw_index(ev), cov, bad


def collect(root, base, start, end=None, obs=NOW):
    rows, cal, idx, cov, _ = ctx(root, obs)
    return PR.collect(
        rows, base=base, start=start, end=end, obs=obs, cal=cal, idx=idx, cov=cov
    )


# ── 가격 근거 기록 ───────────────────────────────────


def test_seed_evidence_reads(tmp_path):
    make_root(tmp_path)
    ev, bad = RC.load_evidence(tmp_path, NOW)
    assert bad == [] and len(ev) == 1 and len(ev[0].rows) == 27
    assert ev[0].rows["2026-11-23"] == (74200.0, 74620.0, 71710.0, 73770.0)


@pytest.mark.parametrize(
    "change,why",
    [
        (lambda d: d.update(request_id="b" * 32), "파일 이름"),
        (lambda d: d.update(schema="x"), "종류"),
        (lambda d: d.update(extra=1), "칸이 약속과 다름"),
        (
            lambda d: d["rows"].__setitem__(
                0, ["2026-10-29", 95610, 90000, 92410, 94465]
            ),
            "서로 맞지 않음",
        ),
        (lambda d: d["rows"].append(["2026-12-07", 1, 1, 1, 1]), "받은 날짜보다 뒤"),
        (lambda d: d["rows"].insert(0, ["2026-11-01", 1, 1, 1, 1]), "순서대로가 아니"),
        (lambda d: d["rows"].__setitem__(1, ["2026-10-30", 0, 1, 1, 1]), "양수가 아님"),
        (
            lambda d: d.update(recorded_at="2026-12-05T10:00:00+09:00"),
            "받은 시각보다 앞",
        ),
        (
            lambda d: d.update(
                ex_check={"from": "2026-12-05", "through": "2026-12-08", "ex_dates": []}
            ),
            "기록 날짜보다 뒤",
        ),
        (
            lambda d: d.update(
                ex_check={
                    "from": "2026-12-01",
                    "through": "2026-12-04",
                    "ex_dates": ["2026-11-30"],
                }
            ),
            "확인 기간 밖",
        ),
        (lambda d: d.update(evidence=[]), "근거 문장"),
    ],
)
def test_broken_evidence_only_skips_that_file(tmp_path, change, why):
    make_root(tmp_path)
    d = evidence_rec(RID2)
    change(d)
    put_evidence(tmp_path, d, name=RID2)
    ev, bad = RC.load_evidence(tmp_path, NOW)
    assert [e.request_id for e in ev] == [SEED_RID]  # 정상 한 건은 그대로
    assert len(bad) == 1 and bad[0][0] == f"{RID2}.json" and why in bad[0][1]


def test_duplicate_key_and_bad_utf8_are_broken(tmp_path):
    make_root(tmp_path)
    p = put_evidence(tmp_path, evidence_rec(RID2))
    p.write_text(
        p.read_text(encoding="utf-8").replace(
            '"ticker": "069500"', '"ticker": "069500", "ticker": "069500"'
        ),
        encoding="utf-8",
    )
    q = tmp_path / RC.EVIDENCE_DIR / ("c" * 32 + ".json")
    q.write_bytes(b"\xff\xfe")
    _, bad = RC.load_evidence(tmp_path, NOW)
    assert sorted(w for _, w in bad) == [
        "JSON 으로 읽을 수 없음(UnicodeDecodeError)",
        "중복 칸 ticker",
    ]


def test_evidence_with_overflowing_number_is_one_bad_record(tmp_path):
    """반박 검토 — 근거 파일 한 건의 값이 실수로 바꿀 수 없는 큰 정수여도(OverflowError) 그 한 건만 '읽지 못함'."""
    make_root(tmp_path)
    put_evidence(tmp_path, evidence_rec("e" * 32, [("2026-12-04", 10**400, 1, 1, 1)]))
    ev, bad = RC.load_evidence(tmp_path, NOW)
    assert [e.request_id for e in ev] == [SEED_RID]
    assert bad == [("e" * 32 + ".json", "값을 해석할 수 없음(OverflowError)")]


def test_evidence_recorded_after_obs_is_not_used(tmp_path):
    make_root(tmp_path)
    ev, _ = RC.load_evidence(tmp_path, datetime(2026, 12, 7, 9, 0, tzinfo=KST))
    assert ev == []


# ── 계획 기록 ────────────────────────────────────────


def plan_file(root: Path, rid: str = RID2, **over) -> Path:
    plan = make_plan(82330, "2", 10, 10_000_000)
    kw = dict(
        rid=rid,
        plan=plan,
        base_date="2026-12-04",
        base_kind="확정 종가",
        base_day="2026-12-04",
        base_fetched_at=BATCH,
        confirmed_at="2026-12-07T16:00:00+09:00",
        start_day="2026-12-08",
        start_open_at="2026-12-08T09:00:00+09:00",
        batch=BATCH,
    )
    kw.update(over)
    p = root / RC.PLANS_DIR / f"{rid}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    data = RC.plan_bytes(**kw)
    p.write_bytes(data)
    return p


def test_plan_record_roundtrip(tmp_path):
    rec = RC.read_plan(plan_file(tmp_path))
    assert (
        rec.plan.lines[0].buy == 80680
        and rec.start_day == "2026-12-08"
        and rec.base_kind == "확정 종가"
    )


@pytest.mark.parametrize(
    "edit,why",
    [
        (lambda d: d["lines"][0].update(qty=13), "다시 계산한 값과 다름"),
        (lambda d: d["lines"][0].update(need="1.0"), "다시 계산한 값과 다름"),
        (lambda d: d.update(cost="0.004"), "적용 비용"),
        (lambda d: d.update(step_pct="2"), "간격 표기"),
        (
            lambda d: d.update(start_open_at="2026-12-08T10:00:00+09:00"),
            "정규장 시가 시각과 다름",
        ),
        (lambda d: d.update(confirmed_at="2026-12-08T09:30:00+09:00"), "확정 시각"),
        (
            lambda d: d.update(confirmed_at="2026-12-08T09:00:00+09:00"),
            "확정 시각",
        ),  # 확정 시각 = 적용 시가 — 엄격히 뒤가 아님(Q5 보완 판정)
        (lambda d: d.update(batch="2026-12-08T00:00:00Z"), "시세 시각"),
        (lambda d: d["base_source"].update(kind="모름"), "출처 종류"),
        (lambda d: d["base_source"].update(day="2026-12-03"), "출처 날짜"),
        (  # 화면이 본 시세 시각(12/5 14:41:58) 뒤에 받은 기준가
            lambda d: d["base_source"].update(fetched_at="2026-12-05T06:00:00Z"),
            "기준가를 받은 시각",
        ),
        (  # 기준일 장 마감(12/4 15:30) 전에 받은 값 = 확정 종가 아님
            lambda d: d["base_source"].update(fetched_at="2026-12-04T05:00:00Z"),
            "기준가를 받은 시각",
        ),
        (lambda d: d.update(budget=0), "양의 정수"),
    ],
)
def test_broken_plan_is_reported_not_replayed(tmp_path, edit, why):
    plan_file(tmp_path, "d" * 32)
    p = plan_file(tmp_path)
    d = json.loads(p.read_text(encoding="utf-8"))
    edit(d)
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    good, bad = RC.load_plans(tmp_path)
    assert [r.request_id for r in good] == ["d" * 32]
    assert len(bad) == 1 and why in bad[0][1]


def test_direct_input_plan_has_no_source_day(tmp_path):
    p = plan_file(tmp_path, base_kind="직접 입력", base_day=None, base_fetched_at=None)
    assert RC.read_plan(p).base_kind == "직접 입력"
    bad = plan_file(tmp_path, "e" * 32, base_kind="직접 입력")
    with pytest.raises(IN.RecordError, match="직접 입력"):
        RC.read_plan(bad)


def test_write_side_check_uses_reader_rules(tmp_path):
    """쓰기 전 검사 = 읽는 규칙 — 읽는 곳이 거절하는 바이트는 쓰는 곳도 거절(저장 = 다시 읽힘)."""
    good = plan_file(tmp_path).read_bytes()
    assert RC.check_plan(good, RID2).start_day == "2026-12-08"
    for bad, why in [
        (
            good.replace(
                b'"batch": "2026-12-05T05:41:58Z"', b'"batch": "2026-12-08T00:00:00Z"'
            ),
            "시세 시각",
        ),
        (good.replace(b'"cost": "0.002"', b'"cost": "0.004"'), "적용 비용"),
        (good[:-3], "JSON"),
        (b'{"a": 1, "a": 2}', "중복 칸"),
        (b"[" * 30000 + b"]" * 30000, "JSON"),  # 깊은 중첩 — 읽는 곳과 같은 '읽지 못함'
        (b'{"a": ' + b"[" * 3000 + b"]" * 3000 + b"}", "JSON"),
    ]:
        with pytest.raises(IN.RecordError, match=why):
            RC.check_plan(bad, RID2)
    with pytest.raises(IN.RecordError, match="파일 이름"):
        RC.check_plan(good, "d" * 32)
    ev = RC.evidence_bytes(
        rid="e" * 32,
        source="",
        fetched_at=BATCH,
        rows=[list(ROWS[-1])],
        ex_check=None,
        evidence=["시험"],
        recorded_at="2026-12-07T09:00:00+09:00",
        recorded_by="시험",
    )
    with pytest.raises(IN.RecordError, match="source"):
        RC.check_evidence(ev, "e" * 32)
    ok = ev.replace(b'"source": ""', b'"source": "FinanceDataReader"')
    assert RC.check_evidence(ok, "e" * 32).source == "FinanceDataReader"


@pytest.mark.parametrize("kind", ["확정 종가", "직접 입력"])
def test_plan_basis_after_confirmed_time_is_rejected(tmp_path, kind):
    """반박 검토 r3 — 확정 시각(12/8 10:00) 뒤에야 생기는 기준일(12/8 · 15:30 마감) 자료로 만든 기록은 읽지 않는다.
    계획 근거 = 확정 시각까지의 자료만(Q5 보완 판정) · 적용 시작(12/9)이 맞아도 거절."""
    direct = kind == "직접 입력"
    p = plan_file(
        tmp_path,
        base_date="2026-12-08",
        base_kind=kind,
        base_day=None if direct else "2026-12-08",
        base_fetched_at=None if direct else "2026-12-08T08:00:00Z",
        confirmed_at="2026-12-08T10:00:00+09:00",
        start_day="2026-12-09",
        start_open_at="2026-12-09T09:00:00+09:00",
        batch="2026-12-08T00:30:00Z",
    )
    with pytest.raises(IN.RecordError, match="기준일 장 마감"):
        RC.read_plan(p)
    good, bad = RC.load_plans(tmp_path)
    assert good == [] and len(bad) == 1


def test_files_over_cap_are_reported_not_silently_dropped(tmp_path, monkeypatch):
    """반박 검토 r3 — 상한을 넘은 기록은 조용히 빼지 않고 '읽지 못한 기록' 한 줄로 알린다(계획 · 근거 같은 규칙)."""
    monkeypatch.setattr(RC, "MAX_FILES", 2)
    for rid in ("b" * 32, "c" * 32, "d" * 32):
        plan_file(tmp_path, rid)
    good, bad = RC.load_plans(tmp_path)
    assert [r.request_id for r in good] == ["b" * 32, "c" * 32]
    assert bad == [("1개", "기록 3개 중 2개만 읽음 — 1개는 목록에 없음")]
    make_root(tmp_path)
    monkeypatch.setattr(RC, "MAX_FILES", 0)
    ev, bad_ev = RC.load_evidence(tmp_path, NOW)
    assert ev == [] and bad_ev == [
        ("1개", "기록 1개 중 0개만 읽음 — 1개는 목록에 없음")
    ]


def test_write_once_never_overwrites(tmp_path):
    p = tmp_path / "x" / ("f" * 32 + ".json")
    assert RC.write_once(p, b"one") is True
    assert RC.write_once(p, b"two") is False and p.read_bytes() == b"one"


# ── 평가 일봉 모으기 ─────────────────────────────────


def test_collect_all_confirmed_until_end(tmp_path):
    make_root(tmp_path)
    bars, stop = collect(tmp_path, "2026-11-20", "2026-11-23", end="2026-11-24")
    assert [b.day for b in bars] == ["2026-11-23", "2026-11-24"] and stop.kind == PR.END


def test_collect_stops_waiting_for_next_trading_day(tmp_path):
    make_root(tmp_path)
    bars, stop = collect(tmp_path, "2026-12-03", "2026-12-04")
    assert [b.day for b in bars] == ["2026-12-04"]
    assert (
        stop.kind == PR.PROGRESS
        and stop.day == "2026-12-07"
        and "장 마감" in stop.reason
    )


def test_collect_today_row_received_before_close_is_waiting(tmp_path):
    make_root(tmp_path)
    put_evidence(
        tmp_path,
        evidence_rec(
            RID2,
            [("2026-12-07", 82000, 83000, 81000, 82500)],
            fetched_at="2026-12-07T06:00:00Z",
            ex_check={"from": "2026-12-07", "through": "2026-12-07", "ex_dates": []},
            recorded_at="2026-12-07T16:00:00+09:00",
        ),
    )
    put_rows(
        tmp_path, [("2026-12-07", 82000, 83000, 81000, 82500)], "2026-12-07T05:00:00Z"
    )  # 14:00 KST(장중)
    obs = datetime(2026, 12, 7, 17, 0, tzinfo=KST)
    bars, stop = collect(tmp_path, "2026-12-03", "2026-12-04", obs=obs)
    assert [b.day for b in bars] == ["2026-12-04"]
    assert stop.kind == PR.PROGRESS and "장 마감 전에 받은 행" in stop.reason


def test_collect_missing_row_with_later_rows_is_hold(tmp_path):
    rows = [r for r in ROWS if r[0] != "2026-11-24"]
    put_rows(tmp_path, rows)
    make_root(tmp_path, seed=True)
    import sqlite3

    with sqlite3.connect(tmp_path / "state/market/market_data.sqlite") as con:
        con.execute("DELETE FROM etf_daily_price WHERE date = '2026-11-24'")
    bars, stop = collect(tmp_path, "2026-11-20", "2026-11-23")
    assert [b.day for b in bars] == ["2026-11-23"]
    assert (
        stop.kind == PR.HOLD and stop.day == "2026-11-24" and "자료 부족" in stop.reason
    )


def test_collect_changed_value_needs_evidence_and_lists_days(tmp_path):
    make_root(tmp_path)
    put_rows(
        tmp_path, [("2026-11-25", 75295, 75565, 72745, 73145)]
    )  # 종가가 근거와 다름
    bars, stop = collect(tmp_path, "2026-11-20", "2026-11-23")
    assert [b.day for b in bars] == ["2026-11-23", "2026-11-24"]
    assert (
        stop.kind == PR.HOLD
        and "가격 근거 필요" in stop.reason
        and stop.needed == ("2026-11-25",)
    )


def test_collect_inherits_evidence_from_new_batch_with_same_values(tmp_path):
    """판정 Q8 — 새 수집판이라도 네 값이 모두 같으면 근거를 이어받는다."""
    make_root(tmp_path)
    put_rows(tmp_path, ROWS, "2026-12-07T07:00:00Z")
    bars, stop = collect(
        tmp_path,
        "2026-10-29",
        "2026-10-30",
        obs=datetime(2026, 12, 7, 17, 0, tzinfo=KST),
    )
    assert len(bars) == 26 and stop.kind == PR.PROGRESS


def test_collect_other_source_does_not_inherit(tmp_path):
    make_root(tmp_path)
    put_rows(tmp_path, [ROWS[-1]], source="naver")
    _, stop = collect(tmp_path, "2026-12-03", "2026-12-04")
    assert stop.kind == PR.HOLD and stop.needed == ("2026-12-04",)


def test_collect_outside_ex_check_and_new_day_needs_both(tmp_path):
    make_root(tmp_path)
    put_rows(
        tmp_path, [("2026-12-07", 82000, 83000, 81000, 82500)], "2026-12-07T07:00:00Z"
    )
    obs = datetime(2026, 12, 7, 17, 0, tzinfo=KST)
    bars, stop = collect(tmp_path, "2026-12-03", "2026-12-04", obs=obs)
    assert [b.day for b in bars] == ["2026-12-04"]
    assert "분배락 확인 · 가격 근거 필요" in stop.reason and stop.needed == (
        "2026-12-07",
    )
    put_evidence(
        tmp_path,
        evidence_rec(
            RID2,
            [("2026-12-07", 82000, 83000, 81000, 82500)],
            fetched_at="2026-12-07T07:00:00Z",
            ex_check={"from": "2026-12-07", "through": "2026-12-07", "ex_dates": []},
            recorded_at="2026-12-07T16:30:00+09:00",
        ),
    )
    bars, stop = collect(tmp_path, "2026-12-03", "2026-12-04", obs=obs)
    assert [b.day for b in bars] == [
        "2026-12-04",
        "2026-12-07",
    ] and stop.kind == PR.PROGRESS


def test_collect_ex_date_after_base_holds(tmp_path):
    make_root(tmp_path, basis=False)
    put_basis(tmp_path, ex_dates=["2026-10-29", "2026-11-24"])
    bars, stop = collect(tmp_path, "2026-11-20", "2026-11-23")
    assert (
        [b.day for b in bars] == ["2026-11-23"]
        and stop.kind == PR.HOLD
        and "분배락 11/24" in stop.reason
    )
    # 기준일이 분배락 날짜와 같으면 보류 아님(기준일 다음 날부터 봄)
    bars, _ = collect(tmp_path, "2026-11-24", "2026-11-25", end="2026-11-25")
    assert [b.day for b in bars] == ["2026-11-25"]


def test_collect_without_basis_holds_from_first_day(tmp_path):
    make_root(tmp_path, basis=False)
    bars, stop = collect(tmp_path, "2026-11-20", "2026-11-23")
    assert bars == [] and stop.kind == PR.HOLD and "분배락 확인 필요" in stop.reason


def test_collect_gap_day_between_base_and_start_is_checked(tmp_path):
    """전향 계획 — 기준일(12/4) 뒤 · 첫 평가일(12/8) 앞 거래일(12/7)도 분배락 확인 대상."""
    make_root(tmp_path)
    put_rows(
        tmp_path,
        [
            ("2026-12-07", 82000, 83000, 81000, 82500),
            ("2026-12-08", 82500, 83500, 81500, 83000),
        ],
        "2026-12-08T07:00:00Z",
    )
    obs = datetime(2026, 12, 8, 17, 0, tzinfo=KST)
    bars, stop = collect(tmp_path, "2026-12-04", "2026-12-08", obs=obs)
    assert (
        bars == [] and stop.day == "2026-12-07" and "분배락 확인 기간 밖" in stop.reason
    )
    assert stop.needed == ("2026-12-07", "2026-12-08")


def test_collect_ex_date_on_gap_day_holds(tmp_path):
    """전향 계획의 빈 날(12/7)이 확인 기간 안의 분배락 날짜면 첫 평가일(12/8) 값이 준비돼도 보류."""
    make_root(tmp_path, basis=False)
    put_basis(tmp_path, ex_through="2026-12-08", ex_dates=["2026-10-29", "2026-12-07"])
    put_rows(
        tmp_path,
        [
            ("2026-12-07", 82000, 83000, 81000, 82500),
            ("2026-12-08", 82500, 83500, 81500, 83000),
        ],
        "2026-12-08T07:00:00Z",
    )
    obs = datetime(2026, 12, 8, 17, 0, tzinfo=KST)
    bars, stop = collect(tmp_path, "2026-12-04", "2026-12-08", obs=obs)
    assert bars == [] and (stop.kind, stop.day, stop.reason) == (
        PR.HOLD,
        "2026-12-07",
        "기준일 뒤 분배락 12/7(월)",
    )


def test_collect_exception_day_session_close(tmp_path):
    """11/19(수능일) 정규장 10:00 ~ 16:30 — 16:00 에 받은 11/19 행은 확정 행이 아님(보통 날이면 확정)."""
    from tests._poc7_17_support import put_calendar

    put_rows(
        tmp_path, [r for r in ROWS if r[0] <= "2026-11-19"], "2026-11-19T07:00:00Z"
    )  # 16:00 KST
    put_calendar(tmp_path)
    put_basis(tmp_path)
    obs = datetime(2026, 11, 19, 17, 0, tzinfo=KST)
    bars, stop = collect(tmp_path, "2026-11-18", "2026-11-19", obs=obs)
    assert bars == [] and stop.kind == PR.PROGRESS and stop.day == "2026-11-19"
    assert "장 마감 전에 받은 행" in stop.reason
    _, early = collect(
        tmp_path,
        "2026-11-18",
        "2026-11-19",
        obs=datetime(2026, 11, 19, 16, 10, tzinfo=KST),
    )
    assert early.kind == PR.PROGRESS and "16:30" in early.reason


def test_first_open_after():
    cal = None
    f = PR.first_open_after
    assert f(datetime(2026, 12, 7, 16, 0, tzinfo=KST), cal)[0] == "2026-12-08"
    assert f(datetime(2026, 12, 7, 8, 59, tzinfo=KST), cal)[0] == "2026-12-07"
    assert f(datetime(2026, 12, 7, 9, 0, tzinfo=KST), cal)[0] == "2026-12-08"
    # 개장 경계 직전 · 직후(Q5 보완 판정 — 확정 시각보다 엄격히 뒤 첫 시가)
    assert (
        f(datetime(2026, 12, 7, 8, 59, 59, 999999, tzinfo=KST), cal)[0] == "2026-12-07"
    )
    assert f(datetime(2026, 12, 7, 9, 0, 0, 1, tzinfo=KST), cal)[0] == "2026-12-08"
    assert f(datetime(2026, 12, 4, 20, 0, tzinfo=KST), cal)[0] == "2026-12-07"
    assert (
        f(datetime(2026, 11, 19, 9, 30, tzinfo=KST), cal)[1].hour == 10
    )  # 예외일 시가 10:00


def test_first_open_after_skips_calendar_holiday(tmp_path):
    make_root(tmp_path)
    cal = IN.calendar(tmp_path)
    assert (
        PR.first_open_after(datetime(2026, 12, 24, 16, 0, tzinfo=KST), cal)[0]
        == "2026-12-28"
    )
    assert (
        PR.is_trading("2027-01-01", cal) is True
    )  # 거래일 파일이 덮지 않는 해 = 공통 거래일 계약(1/1 은 고정 휴장 아님 · 사용자 확정)


# 공통 거래일 계약(app.market_briefing.calendar · 2026-09-11 사용자 확정) — 고정 목록(코드 상수를 가져다 쓰지 않음)
NO_FILE_DAYS = [
    ("2026-04-30", True),
    ("2026-05-01", False),  # 5월 1일 고정 휴장(평일)
    ("2026-12-30", True),
    ("2026-12-31", False),  # 12월 31일 고정 휴장(평일)
    ("2026-12-26", False),  # 토요일
    ("2027-01-01", True),  # 고정 휴장 아님 — 연 2~3회 오판 허용(사용자 확정)
    ("2027-05-01", False),  # 토요일이자 고정 휴장
    ("2027-12-31", False),
]


@pytest.mark.parametrize("day,trading", NO_FILE_DAYS)
def test_is_trading_without_calendar_file_follows_common_contract(day, trading):
    """검증자 r4 F9 — 거래일 파일이 없으면 평일만이 아니라 공통 계약(5월 1일 · 12월 31일 휴장)."""
    assert PR.is_trading(day, None) is trading


@pytest.mark.parametrize(
    "t,start",
    [
        (datetime(2026, 12, 30, 16, 0, tzinfo=KST), "2027-01-01"),
        (datetime(2026, 12, 31, 10, 0, tzinfo=KST), "2027-01-01"),
        (datetime(2026, 4, 30, 16, 0, tzinfo=KST), "2026-05-04"),
        (datetime(2026, 5, 1, 8, 0, tzinfo=KST), "2026-05-04"),
    ],
)
def test_first_open_after_without_calendar_file_skips_fixed_holidays(t, start):
    day, at = PR.first_open_after(t, None)
    assert (day, at) == (start, datetime.fromisoformat(f"{start}T09:00:00+09:00"))
    assert PR.next_day("2026-12-30", None) == "2027-01-01"
    assert PR.next_day("2026-04-30", None) == "2026-05-04"


@pytest.mark.parametrize("with_file", [True, False])
def test_is_trading_equals_common_check_trading_day(tmp_path, with_file):
    """거래일 판정 = 공통 `check_trading_day` 와 같은 답(파일이 그 해를 덮으면 파일 우선 · 아니면 공통 계약).
    2026 파일만 있는 해 경계(2027 = 공통 계약)까지 2년 모든 날짜."""
    from datetime import date

    from app.market_briefing.calendar import check_trading_day

    if with_file:
        make_root(tmp_path)
    meta = tmp_path / "state" / "market_meta"
    cal = IN.calendar(tmp_path)
    assert (cal is not None) is with_file
    d = date(2026, 1, 1)
    while d.year < 2028:
        day = d.isoformat()
        assert PR.is_trading(day, cal) is check_trading_day(day, directory=meta).ok, day
        d += timedelta(days=1)


def test_latest_closed_and_batch(tmp_path):
    make_root(tmp_path)
    rows = PR.read_rows(tmp_path)
    assert PR.batch_of(rows, NOW) == BATCH
    # 검증자 r1 F3 — 관찰 시각 뒤에 받은 행은 자료판이 아님(화면이 쓰지 않는 행) · 그 시각이 되면 자료판
    late = "2026-12-07T08:00:00Z"  # 12/7 17:00 KST
    put_rows(tmp_path, [("2026-12-07", 82100, 83600, 81500, 83000)], late)
    rows = PR.read_rows(tmp_path)
    assert PR.batch_of(rows, datetime(2026, 12, 7, 16, 59, 59, tzinfo=KST)) == BATCH
    assert PR.batch_of(rows, datetime(2026, 12, 7, 17, 0, tzinfo=KST)) == late
    assert PR.batch_of(rows, datetime(2026, 12, 5, 14, 0, tzinfo=KST)) is None
    assert PR.latest_closed(rows, NOW).day == "2026-12-04"
    assert PR.latest_closed(rows, datetime(2026, 12, 5, 14, 0, tzinfo=KST)) is None
