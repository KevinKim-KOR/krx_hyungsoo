"""POC8-08 — 일정 계약 · 가격판 · 9/22 ~ 10/28 키움 원가격 검사.

출처 충돌 · 조정가격 혼입(PLAN §4 · §7-2 · §10 AC3 · AC4)."""

from __future__ import annotations

import copy
import json
from collections import Counter
from datetime import datetime, time
from pathlib import Path

import pytest

from app.grid_compare import basis as BS
from app.grid_compare import schedule as SC
from app.grid_compare.schedule import CLOSED, OPEN, UNKNOWN, Schedule, Unconfirmed
from app.range_paper import availability as AV
from tests._poc8_08_fixture import CAL, EVID, KW, P3, kst, make_root

NOW = kst("2026-12-23T10:00:00")


@pytest.fixture
def root(tmp_path):
    return make_root(tmp_path)


# ---------------------------------------------------------------- 일정 계약(판정 §3)


def test_schedule_holds_hour_tables_of_its_read(root, monkeypatch):
    """한 번 읽은 일정 = 그때 확인 표 · 예외 시각 표 · 보통 시각(PLAN §7-2 근거 ① ~ ③) — 뒤에 표가 바뀌어도
    판정 · 근거 그대로 · 기록 근거로 같은 시각을 다시 정함(반박 검토)."""
    s = Schedule.load(root)
    ev = s.evidence()
    assert ev["exceptions"] == {"2026-11-19": ["10:00:00", "16:30:00"]}
    assert ev["normal"] == ["09:00:00", "15:30:00"]
    for day in ("2026-11-19", "2026-12-24", "2027-01-04"):
        o, c = s.session(day)
        assert SC.hours_in(ev, day) == (o.time(), c.time())
    monkeypatch.setitem(AV.EXCEPTION_HOURS, "2026-12-24", (time(10), time(16, 30)))
    assert s.session("2026-12-24")[0].hour == 9 and s.evidence() == ev
    s2 = Schedule.load(root)
    assert s2.session("2026-12-24")[0].hour == 10 and s2.evidence() != ev
    assert SC.hours_in(s2.evidence(), "2026-12-24") == (time(10), time(16, 30))


@pytest.mark.parametrize(
    "t,base,start,want",
    [
        ("2026-12-23T10:00:00+09:00", "2026-12-22", "2026-12-24", {"2026-12-23"}),
        ("2026-12-23T01:00:00Z", "2026-12-22", "2026-12-24", {"2026-12-23"}),
        ("2026-12-23T08:00:00+09:00", "2026-12-22", "2026-12-23", set()),
        ("2026-12-24T17:00:00+09:00", "2026-12-24", "2026-12-28", set()),
    ],
)
def test_gap_window_is_confirmed_day_only(t, base, start, want):
    assert SC.gap_window(t, base, start) == want


def test_between_stop_uses_reader_rule(root):
    """계획 평가의 기준일 · 첫 적용 사이 확인 = 관찰 기록 읽기와 같은 규칙(확정일 하나 · 사이 분배락일 없음)."""
    from types import SimpleNamespace as NS

    from app.grid_compare import planning as P

    b = BS.build(root, NOW, Schedule.load(root))
    at = "2026-11-04T10:00:00+09:00"
    odd = NS(confirmed_at=at, base_day="2026-11-02", start_day="2026-11-05")
    assert "2026-11-03 은 계획 확정일이 아닌데" in P.between_stop(b, odd)
    ok = NS(confirmed_at=at, base_day="2026-11-03", start_day="2026-11-05")
    assert P.between_stop(b, ok) == ""
    rng = {"from": "2026-11-01", "through": "2026-11-30", "ex_dates": ["2026-11-04"]}
    b.sources = b.sources + [{"name": BS.SRC_RANGE, **rng}]
    assert "사이 분배락일 2026-11-04" in P.between_stop(b, ok)


@pytest.mark.parametrize(
    "t,day,at",
    [
        ("2026-12-24T15:30:00", "2026-12-28", "09:00"),  # 12/25 휴장
        (
            "2026-12-30T15:30:00",
            "2027-01-04",
            "10:00",
        ),  # 12/31 ~ 1/3 휴장 · 연초 개장 1시간 늦게
        ("2027-01-04T09:59:59", "2027-01-04", "10:00"),
        ("2026-12-23T08:59:59", "2026-12-23", "09:00"),
        ("2026-12-23T09:00:00", "2026-12-24", "09:00"),
        ("2026-11-18T15:30:00", "2026-11-19", "10:00"),  # 기존 예외 시각 표
    ],
)
def test_first_open_after_boundaries(root, t, day, at):
    d, when = Schedule.load(root).first_open_after(kst(t))
    assert (d, when.strftime("%H:%M")) == (day, at)


def test_after_first_2027_open_is_unconfirmed(root):
    with pytest.raises(Unconfirmed) as e:
        Schedule.load(root).first_open_after(kst("2027-01-04T10:00:00"))
    assert e.value.day == "2027-01-05"


def test_statuses_and_no_weekday_fallback(root):
    sc = Schedule.load(root)
    assert [
        sc.status(d)
        for d in ("2026-12-25", "2026-12-31", "2027-01-01", "2027-01-04", "2027-01-05")
    ] == [CLOSED, CLOSED, CLOSED, OPEN, UNKNOWN]
    assert sc.status("2027-01-02") == CLOSED  # 주말


def test_last_closed_boundaries(root):
    sc = Schedule.load(root)
    assert sc.last_closed(kst("2026-12-24T15:29:59")) == "2026-12-23"
    assert sc.last_closed(kst("2026-12-24T15:30:00")) == "2026-12-24"
    assert sc.last_closed(kst("2026-11-19T16:29:59")) == "2026-11-18"
    assert sc.last_closed_confirmed(kst("2027-01-06T12:00:00")) == (
        "2027-01-04",
        "2027-01-05",
    )


def test_damaged_calendar_file_is_not_confirmed(root):
    p = root / CAL
    p.write_text(p.read_text(encoding="utf-8") + "20261231\n", encoding="utf-8")
    sc = Schedule.load(root)
    assert sc.file_years == () and sc.status("2026-12-23") == UNKNOWN


def test_schedule_evidence_lists_file_hash_and_table(root):
    ev = Schedule.load(root).evidence()
    assert ev["files"][0]["path"] == str(CAL) and len(ev["files"][0]["sha256"]) == 64
    assert ev["confirmed"]["2027-01-04"]["hours"] == ["10:00:00", "15:30:00"]


# ---------------------------------------------------------------- 가격판(실제 원천)


def test_real_board_segments_and_sources(root):
    b = BS.build(root, NOW, Schedule.load(root))
    segs = b.segments()
    assert len(segs) == 25 and b.unread == []
    s = next(x for x in segs if x.first == "2026-07-31")
    assert (s.last, s.days, s.base_day, s.base_close) == (
        "2026-10-28",
        59,
        "2026-07-30",
        87635,
    )
    s = next(x for x in segs if x.first == "2026-10-30")
    assert (s.last, s.days, s.base_close) == ("2026-12-04", 26, 94465)
    s = next(x for x in segs if x.first == "2026-04-30")
    assert s.last == "2026-07-29"
    assert b.kiwoom["passed"][0] == "2026-09-22" and len(b.kiwoom["passed"]) == 23
    assert b.days["2026-09-22"].ohlc[3] - 180 == 111700  # 9/21 봉인 원종가와 이어짐
    need = [d for d in b.order if b.days[d].status == BS.NEED]
    assert need[0] == "2026-12-07" and need[-1] == "2026-12-22"
    assert Counter(s.days for s in segs)[17] == 1


def test_window_blocks_across_ex_date_and_missing_evidence(root):
    b = BS.build(root, NOW, Schedule.load(root))
    assert b.window("2026-07-28", "2026-08-05") == (None, "2026-07-30 분배락일")
    assert b.window("2026-12-01", "2026-12-08") == (None, "2026-12-07 가격 근거 필요")
    assert b.window("2026-07-31", "2026-10-28")[0].days == 59


def test_db_values_are_never_read(root, monkeypatch):
    import sqlite3

    def boom(*a, **k):
        raise AssertionError("가격판이 시세 DB 를 열었음")

    monkeypatch.setattr(sqlite3, "connect", boom)
    assert len(BS.build(root, NOW, Schedule.load(root)).segments()) == 25


@pytest.mark.parametrize("rel", [P3 / "daily.json", P3 / "distribution.json"])
def test_sealed_report_hash_mismatch_holds_its_range_only(root, rel):
    p = root / rel
    p.write_bytes(p.read_bytes() + b" ")
    b = BS.build(root, NOW, Schedule.load(root))
    assert b.unread and b.unread[0][0] == "POC8-03 봉인 보고"
    assert b.days["2026-07-01"].status == BS.HOLD  # 2026 거래일은 판에 남고 보류
    assert "2021-01-05" not in b.days
    assert all(s.first >= "2026-10-30" for s in b.segments())


def test_kiwoom_hash_mismatch_holds_window_not_bridge(root):
    p = root / KW
    p.write_bytes(p.read_bytes() + b"\n")
    b = BS.build(root, NOW, Schedule.load(root))
    assert ("키움 원가격 응답", "kiwoom_raw.jsonl 고정 해시가 다름") in b.unread
    assert all(
        b.days[d].status == BS.HOLD
        for d in b.order
        if "2026-09-22" <= d <= "2026-10-28"
    )
    s = next(x for x in b.segments() if x.first == "2026-07-31")
    assert s.last == "2026-09-21" and s.days == 36


def test_symlinked_source_is_rejected(root, tmp_path_factory):
    other = tmp_path_factory.mktemp("o") / "daily.json"
    p = root / P3 / "daily.json"
    other.write_bytes(p.read_bytes())
    p.unlink()
    p.symlink_to(other)
    b = BS.build(root, NOW, Schedule.load(root))
    assert b.unread and "보통 파일이 아님" in b.unread[0][1]


# ---------------------------------------------------------------- 키움 원가격 검사(§4-3)


def _kw_rows(root: Path) -> dict:
    return BS.kiwoom_rows((root / KW).read_bytes())


def _cal(root, a, b):
    return Schedule.load(root).open_days(a, b)


def test_real_window_passes_all_seven_checks(root):
    got = BS.kiwoom_check(
        _kw_rows(root), _cal(root, "2026-09-22", "2026-10-28"), 111700
    )
    assert len(got) == 23 and all(d.status == BS.OK for d in got.values())


def test_real_7_30_and_10_29_are_caught(root):
    rows = _kw_rows(root)
    got = BS.kiwoom_check(rows, _cal(root, "2026-07-29", "2026-07-30"), 88685)
    assert (
        got["2026-07-30"].status == BS.HOLD
        and "권리 사건 신호" in got["2026-07-30"].why
    )
    got = BS.kiwoom_check(rows, _cal(root, "2026-10-28", "2026-10-29"), 95705)
    assert (
        got["2026-10-29"].status == BS.HOLD
        and "수정비율 '-0.14'" in got["2026-10-29"].why
    )


def _mut(root, day, **change):
    rows = copy.deepcopy(_kw_rows(root))
    key = day.replace("-", "")
    r = rows[key][0]
    for k, v in change.items():
        if v == "FLIP":
            v = "5" if r["pred_pre_sig"] in ("1", "2") else "2"
        if v == "PLUS5":
            n = int(r["pred_pre"])
            v = f"{n + 5:+d}" if n > 0 else f"{n - 5:+d}"
        if v is None:
            rows[key][0].pop(k)
        else:
            rows[key][0][k] = v
    return rows


@pytest.mark.parametrize(
    "change,why",
    [
        ({"high_pric": "1"}, "서로 맞지 않음"),
        ({"cur_prc": "x"}, "가격을 읽을 수 없음"),
        ({"pred_pre_sig": "FLIP"}, "부호 코드가 다름"),
        ({"pred_pre": "PLUS5"}, "이어지지 않음"),
        ({"upd_stkpc_tp": "", "upd_rt": "-0.14"}, "권리 사건 신호"),
        ({"upd_stkpc_tp": "4"}, "권리 사건 신호"),
        ({"upd_rt": None}, "칸이 없음"),
        ({"upd_stkpc_tp": None}, "칸이 없음"),
    ],
)
def test_check_failures_hold_that_day(root, change, why):
    rows = _mut(root, "2026-10-07", **change)
    got = BS.kiwoom_check(rows, _cal(root, "2026-09-22", "2026-10-28"), 111700)
    assert got["2026-10-07"].status == BS.HOLD and why in got["2026-10-07"].why
    assert got["2026-09-22"].status == BS.OK


def test_missing_extra_and_conflicting_days(root):
    rows = copy.deepcopy(_kw_rows(root))
    rows.pop("20261007")
    rows["20261005"] = [dict(rows["20261002"][0], dt="20261005")]  # 대체 휴장일 행
    rows["20261008"].append(dict(rows["20261008"][0], cur_prc="1"))
    got = BS.kiwoom_check(rows, _cal(root, "2026-09-22", "2026-10-28"), 111700)
    assert got["2026-10-07"].why == "키움 원가격 행이 없음"
    assert got["2026-10-05"].why == "거래일 파일에 없는 날"
    assert got["2026-10-08"].why == "같은 날 다른 값"


def test_request_filter_wrong_ticker_option_status(root):
    lines = (root / KW).read_bytes().decode("utf-8").splitlines()
    bad = []
    for line in lines:
        d = json.loads(line)
        if d.get("api_id") == "ka11081":
            d["params"]["upd_stkpc_tp"] = "1"
        bad.append(json.dumps(d))
    assert BS.kiwoom_rows("\n".join(bad).encode()) == {}
    bad = []
    for line in lines:
        d = json.loads(line)
        if d.get("api_id") == "ka11081":
            d["http_status"] = 500
        bad.append(json.dumps(d))
    assert BS.kiwoom_rows("\n".join(bad).encode()) == {}


def test_9_22_compared_with_sealed_9_21_close(root):
    got = BS.kiwoom_check(
        _kw_rows(root), _cal(root, "2026-09-22", "2026-09-23"), 111705
    )
    assert got["2026-09-22"].status == BS.HOLD and got["2026-09-23"].status == BS.OK


# ---------------------------------------------------------------- 가격 근거 기록 · 충돌 · 조정 의심


def _ev(root):
    return json.loads((root / EVID).read_text(encoding="utf-8"))


def test_two_evidence_records_differ_hold_that_day(root):
    from tests._poc8_08_fixture import add_evidence

    rec = _ev(root)
    rows = [list(r) for r in rec["rows"] if r[0] == "2026-11-10"]
    rows[0][4] += 5
    add_evidence(
        root,
        "1" * 32,
        rows,
        fetched_at=rec["fetched_at"],
        recorded_at="2026-12-06T10:00:00+09:00",
    )
    b = BS.build(root, NOW, Schedule.load(root))
    assert (
        b.days["2026-11-10"].status == BS.HOLD
        and b.days["2026-11-10"].why == "가격 근거 기록끼리 값이 다름"
    )
    assert b.window("2026-10-30", "2026-12-04")[0] is None


def test_same_values_in_two_records_are_fine(root):
    from tests._poc8_08_fixture import add_evidence

    rec = _ev(root)
    rows = [list(r) for r in rec["rows"] if r[0] == "2026-11-10"]
    add_evidence(
        root,
        "2" * 32,
        rows,
        fetched_at=rec["fetched_at"],
        recorded_at="2026-12-06T10:00:00+09:00",
    )
    assert BS.build(root, NOW, Schedule.load(root)).days["2026-11-10"].status == BS.OK


def test_row_before_known_ex_date_fetched_after_is_suspect(root):
    """조정가격 혼입 — 알려진 분배락일(10/29)보다 앞 날짜 값을 그 뒤에 받았으면 보류."""
    from tests._poc8_08_fixture import add_evidence

    # 10/28 은 키움 구간 — 가격 근거 기록 값은 쓰지 않고(§4-3 ⑦ 경계) 키움 값과 같은지만 본다(§4-1 출처 충돌)
    kw = BS.build(root, NOW, Schedule.load(root)).days["2026-10-28"].ohlc
    add_evidence(
        root,
        "3" * 32,
        [["2026-10-28", *kw]],
        fetched_at="2026-10-28T07:00:00Z",
        recorded_at="2026-10-28T16:30:00+09:00",
    )
    b = BS.build(root, NOW, Schedule.load(root))
    assert (
        b.days["2026-10-28"].source == BS.SRC_KW
        and b.days["2026-10-28"].status == BS.OK
        and b.days["2026-10-28"].ohlc == kw
    )
    # 10/29 뒤 분배락이 새로 알려지면 그 앞 날짜를 그 뒤에 받은 값은 의심
    rec = _ev(root)
    ex = {"from": "2026-12-07", "through": "2026-12-20", "ex_dates": ["2026-12-15"]}
    add_evidence(
        root,
        "4" * 32,
        [["2026-12-10", 82000, 82500, 81500, 82100]],
        fetched_at="2026-12-20T05:00:00Z",
        recorded_at="2026-12-20T15:00:00+09:00",
        ex=ex,
    )
    b = BS.build(root, NOW, Schedule.load(root))
    assert b.unread == []
    assert (
        b.days["2026-12-10"].status == BS.HOLD
        and "조정값일 수 있음" in b.days["2026-12-10"].why
    )
    assert rec  # 기존 기록은 그대로


@pytest.mark.parametrize("day", ["2026-10-28", "2026-08-03"])
def test_early_evidence_differing_from_board_holds_day(root, day):
    """10/29 앞 날짜의 가격 근거 기록 값이 키움 · 봉인 값과 다르면 그날 보류 — 어느 한쪽을 골라 쓰지 않음."""
    from tests._poc8_08_fixture import add_evidence

    o, h, lo, c = BS.build(root, NOW, Schedule.load(root)).days[day].ohlc
    add_evidence(
        root,
        "6" * 32,
        [[day, o, h + 5, lo, c]],
        fetched_at=f"{day}T07:00:00Z",
        recorded_at=f"{day}T16:30:00+09:00",
    )
    b = BS.build(root, NOW, Schedule.load(root))
    assert b.days[day].status == BS.HOLD and b.days[day].why == "출처끼리 값이 다름"


def test_source_conflict_with_kiwoom_holds_day(root):
    rec = _ev(root)
    for r in rec["rows"]:
        if r[0] == "2026-11-10":
            r[4] += 5
    (root / EVID).write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
    b = BS.build(root, NOW, Schedule.load(root))
    assert (
        b.days["2026-11-10"].status == BS.HOLD
        and b.days["2026-11-10"].why == "출처끼리 값이 다름"
    )


def test_board_id_changes_with_new_evidence(root):
    from tests._poc8_08_fixture import add_evidence

    a = BS.build(root, NOW, Schedule.load(root)).board_id
    add_evidence(
        root,
        "5" * 32,
        [["2026-12-07", 82400, 82800, 81800, 82000]],
        fetched_at="2026-12-08T07:00:00Z",
        recorded_at="2026-12-08T16:00:00+09:00",
        ex={"from": "2026-12-07", "through": "2026-12-07", "ex_dates": []},
    )
    b = BS.build(root, NOW, Schedule.load(root))
    assert b.board_id != a and b.days["2026-12-07"].status == BS.OK


def test_board_is_stable_for_same_inputs(root):
    assert (
        BS.build(root, NOW, Schedule.load(root)).board_id
        == BS.build(root, NOW, Schedule.load(root)).board_id
    )


def test_evidence_recorded_after_now_is_not_used(root):
    b = BS.build(
        root, datetime.fromisoformat("2026-12-05T10:00:00+09:00"), Schedule.load(root)
    )
    assert all(b.days[d].status != BS.OK for d in b.order if d >= "2026-10-29")
