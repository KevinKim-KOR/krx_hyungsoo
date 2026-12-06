"""POC7-16 KODEX 200 사팔 모의 점검 도구 — 시험(PLAN V1 확정 · 설계자 PLAN 판정 2026-12-06).

실제 시세 DB · 실제 연구 폴더는 열지 않는다. 임시 저장소에 시세 표 · 거래일 파일 · 기록을 만든다.
대조값 출처 = POC7-12 결과서 §8-1 · §8-2 · §8-3 · §9-2(합성 · 회고 검산) · POC7-12 PLAN V1 §2(12/4 박스).
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from datetime import datetime, time
from pathlib import Path

import pytest

from app.range_paper import availability as AV
from app.range_paper import check as CK
from app.range_paper import inputs as IN
from app.range_paper import rules as RU
from app.range_paper import summary as SM
from scripts import run_range_paper as CLI

REPO = Path(__file__).resolve().parents[1]
CAL_TEXT = (REPO / "state/market_meta/krx_trading_days_2026.csv").read_text(
    encoding="utf-8"
)
KST = AV.KST
F = "2026-12-05T05:41:58Z"  # 12/5 14:41:58 KST 수집판
NOW = datetime(2026, 12, 6, 12, 0, tzinfo=KST)
SCHEMA = (
    "CREATE TABLE etf_daily_price (ticker TEXT NOT NULL, date TEXT NOT NULL, open REAL,"
    " high REAL, low REAL, close REAL, volume INTEGER, change REAL, source TEXT NOT NULL,"
    " fetched_at TEXT NOT NULL, PRIMARY KEY (ticker, date))"
)

BOX_DAYS = [
    "2026-10-26", "2026-10-27", "2026-10-28", "2026-10-29", "2026-10-30",
    "2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06",
    "2026-11-09", "2026-11-10", "2026-11-11", "2026-11-12", "2026-11-13",
    "2026-11-16", "2026-11-17", "2026-11-18", "2026-11-19", "2026-11-20",
]  # fmt: skip
WEEK = ["2026-11-23", "2026-11-24", "2026-11-25", "2026-11-26", "2026-11-27"]
END = "2026-11-30"

# 합성 박스 — 하단 100 · 상단 108 · 중간값 104 · 진입 상한 102 · 기준일 종가 100.6(POC7-12 설계 §2)
BOX_CLOSES = [104, 108, 106, 105, 103, 102, 101, 100, 103, 104,
              105, 106, 107, 104, 103, 102, 101.5, 101, 100.8, 100.6]  # fmt: skip
CASE_PROFIT = [
    (100.5, 101.2),
    (101.5, 103.0),
    (103.2, 104.3),
    (104.0, 104.5),
    (104.2, 104.8),
]
CASE_LOSS = [(100.5, 101.2), (101.5, 99.6), (98.4, 98.0), (98.5, 98.7), (98.9, 99.0)]
CASE_NONE = [
    (102.5, 103.0),
    (103.2, 104.0),
    (104.1, 105.0),
    (104.8, 104.5),
    (104.4, 103.8),
]

# AC3 — 실제 PC DB 069500 10/26 ~ 11/30(2026-12-06 읽기 전용 실측 · 받은 시각 F)
AC3_ROWS = [
    ("2026-10-26", 86142.0, 85872.0, 25148801), ("2026-10-27", 88793.0, 88779.0, 23865245),
    ("2026-10-28", 91186.0, 95515.0, 28063012), ("2026-10-29", 95610.0, 94465.0, 36830898),
    ("2026-10-30", 91495.0, 90800.0, 30861155), ("2026-11-02", 89280.0, 92945.0, 24255617),
    ("2026-11-03", 90320.0, 89325.0, 22746346), ("2026-11-04", 91660.0, 89715.0, 34408605),
    ("2026-11-05", 87890.0, 84610.0, 28934288), ("2026-11-06", 77065.0, 79005.0, 39998943),
    ("2026-11-09", 78715.0, 78490.0, 30038414), ("2026-11-10", 82495.0, 82000.0, 28729392),
    ("2026-11-11", 81835.0, 84540.0, 25352983), ("2026-11-12", 84745.0, 84240.0, 21638160),
    ("2026-11-13", 85800.0, 83115.0, 23184508), ("2026-11-16", 83350.0, 79900.0, 22174186),
    ("2026-11-17", 78510.0, 77780.0, 22676186), ("2026-11-18", 79725.0, 79400.0, 20639336),
    ("2026-11-19", 80100.0, 80630.0, 19321397), ("2026-11-20", 77370.0, 76210.0, 21323459),
    ("2026-11-23", 74200.0, 73770.0, 29581658), ("2026-11-24", 78760.0, 78660.0, 21054600),
    ("2026-11-25", 75295.0, 73140.0, 23966356), ("2026-11-26", 73870.0, 73395.0, 19885843),
    ("2026-11-27", 73620.0, 76705.0, 19618560), ("2026-11-30", 78410.0, 81665.0, 18460291),
]  # fmt: skip

# AC1 — 12/4 박스 20쌍(POC7-12 PLAN V1 §2 · 지문 6e03aece… = POC7-12 결과서 §9-2)
DAYS_1204 = [
    "2026-11-09", "2026-11-10", "2026-11-11", "2026-11-12", "2026-11-13",
    "2026-11-16", "2026-11-17", "2026-11-18", "2026-11-19", "2026-11-20",
    "2026-11-23", "2026-11-24", "2026-11-25", "2026-11-26", "2026-11-27",
    "2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04",
]  # fmt: skip
CLOSES_1204 = [78490.0, 82000.0, 84540.0, 84240.0, 83115.0, 79900.0, 77780.0, 79400.0,
               80630.0, 76210.0, 73770.0, 78660.0, 73140.0, 73395.0, 76705.0, 81665.0,
               83095.0, 84135.0, 86900.0, 82330.0]  # fmt: skip
SHA_1204 = "6e03aece391f9edd378301e6f4bfda1bbafa2093d9b64988ced99b5018774a52"
JUDGED_1204 = "2026-12-05T15:59:48+09:00"
TEXT_1204 = "저는 지금은 횡보라고 보지 않습니다. 다음주 초가 제일 중요할 것 같네요"


def basis(fetched=F, raw=("2026-10-26", "2026-11-30"), ex=(), ex_range=None, more=()):
    ex_range = ex_range or raw
    one = {
        "fetched_at": fetched,
        "raw_from": raw[0],
        "raw_through": raw[1],
        "ex_dates": list(ex),
        "ex_checked_from": ex_range[0],
        "ex_checked_through": ex_range[1],
        "evidence": ["시험 근거"],
        "recorded_at": "2026-12-06T10:00:00+09:00",
    }
    return {"schema": IN.BASIS_SCHEMA, "ticker": IN.TICKER, "batches": [one, *more]}


AC3_BASIS = basis(raw=("2026-10-29", "2026-12-04"), ex=("2026-10-29",))


def synth(bars, end_open=105.0, fetched=F, volume=1000):
    rows = [(d, c, c, volume, fetched) for d, c in zip(BOX_DAYS, BOX_CLOSES)]
    rows += [(d, o, c, volume, fetched) for d, (o, c) in zip(WEEK, bars)]
    rows.append((END, end_open, end_open, volume, fetched))
    return rows


def ac3_rows():
    return [(d, o, c, v, F) for d, o, c, v in AC3_ROWS]


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def make_root(tmp_path, rows, *, price_basis=None, judgment=None, cal=CAL_TEXT):
    root = tmp_path / "repo"
    (root / "state/market").mkdir(parents=True)
    (root / "state/market_meta").mkdir(parents=True)
    (root / "state/market_meta/krx_trading_days_2026.csv").write_text(
        cal, encoding="utf-8"
    )
    con = sqlite3.connect(root / IN.DB)
    con.execute(SCHEMA)
    con.executemany(
        "INSERT INTO etf_daily_price VALUES (?,?,?,?,?,?,?,?,?,?)",
        [
            (IN.TICKER, d, o, None, None, c, v, None, "FinanceDataReader", f)
            for d, o, c, v, f in rows
        ],
    )
    con.commit()
    con.close()
    if price_basis is not None:
        write_json(root / IN.RESEARCH / "price_basis.json", price_basis)
    if judgment is not None:
        write_json(
            root / IN.RESEARCH / "judgments" / f"{judgment['base']}.json", judgment
        )
    return root


def judgment(base, answer, judged_at, moved="2026-12-06T10:00:00+09:00"):
    return {
        "schema": IN.JUDGMENT_SCHEMA,
        "ticker": IN.TICKER,
        "base": base,
        "answer": answer,
        "judge": "형수님",
        "text": TEXT_1204,
        "judged_at": judged_at,
        "source": "시험",
        "transcribed_at": moved,
        "transcribed_by": "시험",
    }


def legacy_1204():
    pairs = [[d, c] for d, c in zip(DAYS_1204, CLOSES_1204)]
    return {
        "schema": IN.LEGACY_SCHEMA,
        "ticker": IN.TICKER,
        "signal": "2026-12-04",
        "pairs": pairs,
        "pairs_sha256": IN.pairs_sha256(pairs),
        "pairs_sha256_recipe": IN.PAIRS_RECIPE,
        "source": {"db": str(IN.DB), "table": "etf_daily_price", "fetched_at": F},
        "computed_at": "2026-12-05T15:06:48+09:00",
        "box": {
            "low": 73140.0,
            "low_day": "2026-11-25",
            "high": 86900.0,
            "high_day": "2026-12-03",
            "mid": 80020.0,
            "width": 13760.0,
            "entry_top": 76580.0,
            "last_close": 82330.0,
        },
        "week": {
            "calendar": "state/market_meta/krx_trading_days_2026.csv",
            "days": [
                "2026-12-07",
                "2026-12-08",
                "2026-12-09",
                "2026-12-10",
                "2026-12-11",
            ],
            "end_open": "2026-12-14",
        },
        "rule": {"lookback_closes": 20},
        "saved_at": "2026-12-05T15:32:12+09:00",
    }


def rows_1204():
    return [(d, c, c, 1000, F) for d, c in zip(DAYS_1204, CLOSES_1204)]


def r4(x):
    return round(x * 100, 4)


# ---------- AC2 · 합성 사례 ----------


@pytest.mark.parametrize(
    "bars, bp20, bp40",
    [
        (CASE_PROFIT, 2.0540, 1.6466),
        (CASE_LOSS, -3.4412, -3.8267),
        (CASE_NONE, 0.0, 0.0),
    ],
)
def test_ac2_three_synthetic_weeks(tmp_path, bars, bp20, bp40):
    root = make_root(tmp_path, synth(bars), price_basis=basis())
    rep = CK.run(root, "2026-11-20", now=NOW)
    assert (rep.box.low, rep.box.high, rep.box.mid, rep.box.entry_top) == (
        100,
        108,
        104,
        102,
    )
    assert rep.box.last_close == 100.6
    ev = rep.evaluation
    assert ev.done
    assert [r4(r.sapal.ret) for r in ev.results] == [bp20, bp40]


def test_ac2_signal_and_fill_dates(tmp_path):
    root = make_root(tmp_path, synth(CASE_PROFIT), price_basis=basis())
    w = CK.run(root, "2026-11-20", now=NOW).walk
    assert (w.entry_signal.day, w.entry_signal.value) == ("2026-11-23", 101.2)
    assert (w.entry_i, w.entry.day, w.entry.field, w.entry.value) == (
        1,
        "2026-11-24",
        "open",
        101.5,
    )
    assert (w.exit_signal.day, w.exit_signal.value, w.exit_why) == (
        "2026-11-25",
        104.3,
        RU.MID,
    )
    assert (w.exit_i, w.exit.day, w.exit.value) == (3, "2026-11-26", 104.0)
    assert w.state == RU.EXITED


@pytest.mark.parametrize(
    "bars, cost, expect",
    [
        (CASE_PROFIT, 0, (2.7531, -0.2950, 0.1996, 0.2045, 2.0540)),
        (CASE_LOSS, 0, (-1.8682, -1.1799, 0.1996, 0.1935, -3.4412)),
        (CASE_PROFIT, 1, (2.7476, -0.2944, 0.3984, 0.4082, 1.6466)),
        (CASE_LOSS, 1, (-1.8645, -1.1776, 0.3984, 0.3862, -3.8267)),
    ],
)
def test_ac2_exit_split_matches_poc7_12(tmp_path, bars, cost, expect):
    root = make_root(tmp_path, synth(bars), price_basis=basis())
    r = CK.run(root, "2026-11-20", now=NOW).evaluation.results[cost]
    s = r.split
    assert (
        tuple(r4(x) for x in (s.move, s.gap, s.entry_cost, s.exit_cost, s.net))
        == expect
    )
    assert s.net == pytest.approx(r.sapal.ret, abs=1e-12)


def test_ac2_drawdown_and_waiting_follow_account_order(tmp_path):
    root = make_root(tmp_path, synth(CASE_PROFIT), price_basis=basis())
    ev = CK.run(root, "2026-11-20", now=NOW).evaluation
    c = 0.002
    shares = 1 / (101.5 * (1 + c))
    cash = shares * 104.0 * (1 - c)
    expect = [1.0, 1.0, shares * 103.0, shares * 104.3, cash, cash, cash]
    sapal = ev.results[0].sapal
    assert list(sapal.values) == pytest.approx(expect, abs=1e-12)
    assert sapal.mdd == pytest.approx(cash / (shares * 104.3) - 1, abs=1e-12)
    assert (sapal.mdd_from, sapal.mdd_to) == (3, 4)
    assert ev.waiting == pytest.approx(101.5 / 100.5 - 1, abs=1e-12)
    hold_shares = 1 / (100.5 * (1 + c))
    assert ev.results[0].hold.ret == pytest.approx(hold_shares * 105.0 * (1 - c) - 1)


def test_day4_entry_signal_ends_in_cash(tmp_path):
    bars = [(103, 103.0), (103, 104.0), (104, 105.0), (103, 101.0), (101, 101.5)]
    root = make_root(tmp_path, synth(bars), price_basis=basis())
    rep = CK.run(root, "2026-11-20", now=NOW)
    w = rep.walk
    assert (w.state, w.closed_why, w.entry) == (RU.CLOSED, RU.LAST_DAY_SIGNAL, None)
    assert w.entry_signal.day == "2026-11-27"
    assert rep.evaluation.results[0].sapal.ret == 0.0
    assert (
        "4일 진입 신호가 평가 끝과 겹침 → 현금으로 끝남 · 평가 완료"
        in SM.conclusion(rep)[0]
    )


def test_day4_exit_signal_fills_once_at_end_open(tmp_path):
    bars = [(100.5, 101.2), (101.5, 102.0), (102, 103.0), (103, 103.5), (103.5, 104.1)]
    root = make_root(tmp_path, synth(bars, end_open=104.6), price_basis=basis())
    rep = CK.run(root, "2026-11-20", now=NOW)
    w = rep.walk
    assert (w.exit_i, w.exit.day, w.exit.value, w.exit_why) == (5, END, 104.6, RU.MID)
    ret = rep.evaluation.results[0].sapal.ret
    assert ret == pytest.approx(104.6 * 0.998 / (101.5 * 1.002) - 1, abs=1e-12)
    assert "평가 끝과 겹침" in SM.conclusion(rep)[0]


def test_open_below_low_after_signal_still_fills(tmp_path):
    bars = [(100.5, 101.2), (99.0, 99.5), (99, 99.2), (99, 99.1), (99, 99.0)]
    root = make_root(tmp_path, synth(bars), price_basis=basis())
    w = CK.run(root, "2026-11-20", now=NOW).walk
    assert (w.entry.value, w.exit_signal.day, w.exit_why) == (
        99.0,
        "2026-11-24",
        RU.LOW,
    )
    _, md = SM.render(CK.run(root, "2026-11-20", now=NOW))
    assert "하단 아래 시가지만 신호 뒤라 그대로 편입" in md


def test_close_below_low_before_signal_closes_the_week(tmp_path):
    bars = [(100.5, 99.9), (99.9, 101.0), (101, 101.5), (101, 101.2), (101, 101.4)]
    root = make_root(tmp_path, synth(bars), price_basis=basis())
    w = CK.run(root, "2026-11-20", now=NOW).walk
    assert (w.state, w.closed_why, w.closed_at.day, w.entry) == (
        RU.CLOSED,
        RU.BELOW_LOW,
        "2026-11-23",
        None,
    )


def test_close_equal_to_low_stays_in_band(tmp_path):
    bars = [(100.5, 100.0), (100.2, 100.5), (100.8, 101.0), (101, 101.2), (101, 101.4)]
    root = make_root(tmp_path, synth(bars), price_basis=basis())
    w = CK.run(root, "2026-11-20", now=NOW).walk
    assert w.closed_why != RU.BELOW_LOW
    assert (w.entry_signal.day, w.entry.day) == ("2026-11-24", "2026-11-25")


def test_holding_without_exit_signal_is_closed_at_end_open(tmp_path):
    bars = [(100.5, 101.2), (101.5, 102.0), (102, 103.0), (103, 102.5), (102.5, 103.5)]
    root = make_root(tmp_path, synth(bars, end_open=103.8), price_basis=basis())
    rep = CK.run(root, "2026-11-20", now=NOW)
    assert (rep.walk.state, rep.walk.exit) == (RU.HOLDING, None)
    ret = rep.evaluation.results[0].sapal.ret
    assert ret == pytest.approx(103.8 * 0.998 / (101.5 * 1.002) - 1, abs=1e-12)
    assert SM.conclusion(rep)[0].startswith("1일 11/24(화) 시가 편입 → 청산 신호 없이")


# ---------- 보류 · 결측 ----------


def test_missing_row_with_later_rows_holds(tmp_path):
    rows = [r for r in synth(CASE_NONE) if r[0] != "2026-11-25"]
    root = make_root(tmp_path, rows, price_basis=basis())
    rep = CK.run(root, "2026-11-20", now=NOW)
    stop = rep.evaluation.stop
    assert (stop.kind, stop.day) == (AV.MISSING, "2026-11-25")
    assert (
        SM.conclusion(rep)[0]
        == "모의 상태 보류 — 2일 11/25(수) 종가: 자료 부족(행 없음)"
    )


@pytest.mark.parametrize("vol", [0, None])
def test_fill_day_volume_zero_or_blank_holds(tmp_path, vol):
    rows = [
        (d, o, c, vol if d == "2026-11-24" else v, f)
        for d, o, c, v, f in synth(CASE_PROFIT)
    ]
    root = make_root(tmp_path, rows, price_basis=basis())
    rep = CK.run(root, "2026-11-20", now=NOW)
    assert rep.walk.state == RU.ENTRY_DUE
    assert (rep.walk.stop.kind, rep.walk.stop.day) == (AV.NO_VOLUME, "2026-11-24")
    assert SM.conclusion(rep)[1].startswith("그때까지 상태: 진입 예정")


def test_volume_zero_on_non_fill_day_is_not_a_hold(tmp_path):
    rows = [
        (d, o, c, 0 if d == "2026-11-25" else v, f)
        for d, o, c, v, f in synth(CASE_NONE)
    ]
    root = make_root(tmp_path, rows, price_basis=basis())
    assert CK.run(root, "2026-11-20", now=NOW).evaluation.done


def test_blank_close_holds(tmp_path):
    rows = [
        (d, o, None if d == "2026-11-26" else c, v, f)
        for d, o, c, v, f in synth(CASE_NONE)
    ]
    root = make_root(tmp_path, rows, price_basis=basis())
    stop = CK.run(root, "2026-11-20", now=NOW).evaluation.stop
    assert (stop.kind, stop.day, stop.note) == (
        AV.MISSING,
        "2026-11-26",
        "값이 비었거나 0 이하",
    )


def test_zero_width_box_is_excluded(tmp_path):
    rows = [(d, 100.0, 100.0, 1000, F) for d in BOX_DAYS]
    root = make_root(tmp_path, rows, price_basis=basis())
    rep = CK.run(root, "2026-11-20", now=NOW)
    assert rep.hold == "박스 폭 0 → 이 주 제외"


# ---------- 관찰 시각 · 받은 시각(판정 Q5) ----------

T_1123_16 = "2026-11-23T07:00:00Z"  # 11/23 16:00 KST
T_1124_14 = "2026-11-24T05:00:00Z"  # 11/24 14:00 KST(장중)


def live_rows():
    """박스 ~ 0일은 11/23 16:00 에, 1일은 11/24 14:00(장중)에 받은 판."""
    rows = [(d, c, c, 1000, T_1123_16) for d, c in zip(BOX_DAYS, BOX_CLOSES)]
    rows.append(("2026-11-23", 100.5, 101.2, 1000, T_1123_16))
    rows.append(("2026-11-24", 101.5, 101.9, 500, T_1124_14))
    return rows


def live_basis():
    more = [basis(T_1124_14, raw=("2026-10-26", "2026-11-24"))["batches"][0]]
    return basis(T_1123_16, raw=("2026-10-26", "2026-11-23"), more=more)


def test_intraday_close_is_not_used_and_waits(tmp_path):
    root = make_root(tmp_path, live_rows(), price_basis=live_basis())
    obs = datetime(2026, 11, 24, 16, 0, tzinfo=KST)
    rep = CK.run(root, "2026-11-20", now=obs)
    w = rep.walk
    assert (w.state, w.entry.value) == (RU.HOLDING, 101.5)
    assert (w.stop.kind, w.stop.day, w.stop.field) == (
        AV.WAIT_FETCH,
        "2026-11-24",
        "close",
    )
    lines = SM.conclusion(rep)
    assert lines[0] == "모의 보유 — 1일 11/24(화) 시가 101.5 편입 · 청산 신호 아직 없음"
    assert lines[1].startswith(
        "다음 확인: 1일 11/24(화) 종가 수신 기다림(마지막으로 받은 시각 11/24 14:00"
    )


def test_value_before_its_session_time_is_not_yet(tmp_path):
    root = make_root(tmp_path, live_rows(), price_basis=live_basis())
    obs = datetime(2026, 11, 24, 8, 59, tzinfo=KST)
    rep = CK.run(root, "2026-11-20", now=obs)
    assert rep.walk.state == RU.ENTRY_DUE
    assert (rep.walk.stop.kind, rep.walk.stop.field) == (AV.NOT_YET, "open")


def test_rows_received_after_observation_are_not_restorable(tmp_path):
    root = make_root(tmp_path, synth(CASE_PROFIT), price_basis=basis())
    rep = CK.run(
        root, "2026-11-20", now=NOW, at=datetime(2026, 11, 24, 16, 0, tzinfo=KST)
    )
    assert rep.box is None and rep.walk is None
    assert "관찰 기준 시각 뒤에 받은 자료만 있어" in rep.box_problem


@pytest.mark.parametrize(
    "day, fetched_kst, kind",
    [
        ("2026-11-19", "2026-11-19T16:00:00+09:00", AV.WAIT_FETCH),  # 수능일 16:30 마감
        ("2026-11-19", "2026-11-19T16:31:00+09:00", AV.OK),
        ("2026-11-18", "2026-11-18T16:00:00+09:00", AV.OK),  # 보통 날 15:30 마감
        ("2026-11-18", "2026-11-18T15:29:00+09:00", AV.WAIT_FETCH),
    ],
)
def test_close_needs_receipt_after_actual_session_close(day, fetched_kst, kind):
    rows = {day: AV.Row(day, 100.0, 101.0, 10, fetched_kst, "x")}
    obs = datetime(2026, 11, 19, 23, 0, tzinfo=KST)
    v = AV.value_at(rows, day, "close", obs, last_day=day)
    assert v.kind == kind


def test_open_on_exception_day_starts_at_ten():
    day = "2026-11-19"
    rows = {day: AV.Row(day, 100.0, 101.0, 10, "2026-11-19T09:30:00+09:00", "x")}
    v = AV.value_at(
        rows, day, "open", datetime(2026, 11, 19, 9, 45, tzinfo=KST), last_day=day
    )
    assert v.kind == AV.NOT_YET


def test_exception_day_with_unknown_hours_holds(tmp_path):
    root = make_root(tmp_path, synth(CASE_PROFIT), price_basis=basis())
    rep = CK.run(root, "2026-11-20", now=NOW, hours={"2026-11-24": None})
    assert (rep.walk.stop.kind, rep.walk.stop.day) == (AV.SESSION_UNKNOWN, "2026-11-24")
    assert "정규장 시각 미확인" in SM.conclusion(rep)[0]


def test_missing_latest_row_waits_for_receipt(tmp_path):
    rows = [r for r in live_rows() if r[0] != "2026-11-24"]
    root = make_root(tmp_path, rows, price_basis=live_basis())
    rep = CK.run(root, "2026-11-20", now=datetime(2026, 11, 24, 16, 0, tzinfo=KST))
    assert (rep.walk.state, rep.walk.stop.kind) == (RU.ENTRY_DUE, AV.WAIT_FETCH)


def test_early_exit_shows_exit_done_and_waits_for_common_end(tmp_path):
    t = "2026-11-26T07:00:00Z"  # 11/26 16:00 KST
    rows = [r[:4] + (t,) for r in synth(CASE_PROFIT) if r[0] <= "2026-11-26"]
    root = make_root(
        tmp_path, rows, price_basis=basis(t, raw=("2026-10-26", "2026-11-26"))
    )
    rep = CK.run(root, "2026-11-20", now=datetime(2026, 11, 26, 17, 0, tzinfo=KST))
    assert rep.walk.state == RU.EXITED and not rep.evaluation.done
    lines = SM.conclusion(rep)
    assert lines[0] == "청산 완료 · 공통 종료 대기 — 3일 11/26(목) 시가 104 에 청산"
    assert lines[1] == "두 경로 비교는 공통 종료 시가가 들어온 뒤 확정한다"


@pytest.mark.parametrize(
    "at, msg",
    [
        (datetime(2026, 12, 7, 0, 0, tzinfo=KST), "관찰 기준 시각이 실행 시각보다 뒤"),
        (datetime(2026, 12, 5, 0, 0), "시간대"),
    ],
)
def test_bad_observation_time_is_rejected(tmp_path, at, msg):
    root = make_root(tmp_path, synth(CASE_NONE), price_basis=basis())
    with pytest.raises(IN.InputError, match=msg):
        CK.run(root, "2026-11-20", now=NOW, at=at)


# ---------- 가격 근거(판정 Q4) ----------


def test_without_price_basis_box_is_shown_and_held(tmp_path):
    root = make_root(tmp_path, synth(CASE_PROFIT))
    rep = CK.run(root, "2026-11-20", now=NOW)
    assert rep.box is not None and rep.walk is None
    assert rep.box_problem.startswith("기준일 원종가 미확인(받은 시각")
    assert SM.conclusion(rep)[0].startswith(
        "모의 상태 · 손익 보류 — 기준일 원종가 미확인"
    )


def test_value_outside_raw_range_holds(tmp_path):
    root = make_root(
        tmp_path, synth(CASE_NONE), price_basis=basis(raw=("2026-10-26", "2026-11-26"))
    )
    stop = CK.run(root, "2026-11-20", now=NOW).evaluation.stop
    assert (stop.kind, stop.day) == (AV.NO_BASIS, "2026-11-27")


def test_ex_date_inside_evaluation_holds(tmp_path):
    root = make_root(tmp_path, synth(CASE_NONE), price_basis=basis(ex=("2026-11-25",)))
    rep = CK.run(root, "2026-11-20", now=NOW)
    assert (rep.walk.stop.kind, rep.walk.stop.day) == (AV.EX_DATE, "2026-11-25")
    assert "평가 구간 분배락(기준일 뒤 분배락 2026-11-25)" in SM.conclusion(rep)[0]


def test_ex_date_check_must_start_right_after_base(tmp_path):
    b = basis(ex_range=("2026-11-22", "2026-11-30"))
    root = make_root(tmp_path, synth(CASE_NONE), price_basis=b)
    stop = CK.run(root, "2026-11-20", now=NOW).walk.stop
    assert (stop.kind, stop.day) == (AV.NO_BASIS, "2026-11-23")


def test_box_closes_from_two_batches_hold(tmp_path):
    rows = synth(CASE_NONE)
    rows[3] = rows[3][:4] + ("2026-12-04T07:00:00Z",)
    root = make_root(tmp_path, rows, price_basis=basis())
    rep = CK.run(root, "2026-11-20", now=NOW)
    assert rep.box_problem == "박스 종가 20개가 한 수집판(같은 받은 시각)이 아님"


def _basis_bad(kind):
    b = basis()
    one = b["batches"][0]
    if kind == "raw_order":
        one["raw_from"], one["raw_through"] = "2026-11-30", "2026-10-26"
    elif kind == "ex_outside":
        one["ex_dates"] = ["2026-12-01"]
    elif kind == "raw_after_fetch":
        one["raw_through"] = "2026-12-06"
    elif kind == "extra_key":
        one["memo"] = "x"
    elif kind == "no_tz":
        one["fetched_at"] = "2026-12-05T05:41:58"
    elif kind == "no_evidence":
        one["evidence"] = []
    elif kind == "dup_batch":
        b["batches"].append(dict(one))
    elif kind == "recorded_before_fetch":
        one["recorded_at"] = "2026-12-05T14:41:57+09:00"  # 받은 14:41:58 의 1초 앞
    return b


@pytest.mark.parametrize(
    "kind",
    [
        "raw_order",
        "ex_outside",
        "raw_after_fetch",
        "extra_key",
        "no_tz",
        "no_evidence",
        "dup_batch",
        "recorded_before_fetch",
    ],
)
def test_bad_price_basis_record_holds_everything(tmp_path, kind):
    root = make_root(tmp_path, synth(CASE_NONE), price_basis=_basis_bad(kind))
    rep = CK.run(root, "2026-11-20", now=NOW)
    assert rep.batches == {} and rep.basis_note.startswith(
        "가격 근거 기록을 읽을 수 없음"
    )
    assert rep.box_problem.startswith("기준일 원종가 미확인")


@pytest.mark.parametrize(
    "raw",
    [
        b'{"schema": "a", "schema": "b"}',
        b'{"x": NaN}',
        b"\xff\xfe",
        b"[1, 2]",
        b"{" + b'"k": "' + b"x" * (IN.MAX_BYTES) + b'"}',
    ],
)
def test_json_reader_rejects_damaged_files(tmp_path, raw):
    p = tmp_path / "x.json"
    p.write_bytes(raw)
    with pytest.raises(IN.RecordError):
        IN.read_json(p)


def test_json_reader_rejects_symlink(tmp_path):
    real = tmp_path / "real.json"
    real.write_text("{}", encoding="utf-8")
    link = tmp_path / "link.json"
    os.symlink(real, link)
    with pytest.raises(IN.RecordError, match="보통 파일이 아님"):
        IN.read_json(link)


# ---------- 적용 여부 · AC1(판정 Q3) ----------


def ac1_root(
    tmp_path, answer="아니오", judged=JUDGED_1204, legacy=True, moved=None, pb=AC3_BASIS
):
    root = make_root(
        tmp_path,
        rows_1204(),
        price_basis=pb,
        judgment=judgment(
            "2026-12-04", answer, judged, moved or "2026-12-06T10:00:00+09:00"
        ),
    )
    if legacy:
        write_json(root / IN.LEGACY_BOXES / "2026-12-04.json", legacy_1204())
    return root


def test_ac1_excluded_week_shows_box_judgment_and_data_time(tmp_path):
    rep = CK.run(ac1_root(tmp_path), "2026-12-04", now=NOW)
    assert (
        rep.applicability == CK.EXCLUDED and rep.walk is None and rep.evaluation is None
    )
    assert rep.record.pairs_sha256 == SHA_1204
    assert (rep.box.low, rep.box.mid, rep.box.high, rep.box.entry_top) == (
        73140.0,
        80020.0,
        86900.0,
        76580.0,
    )
    assert SM.conclusion(rep) == [
        "사전 제외 — 이 주는 모의 계산을 하지 않는다",
        "형수님 판단 '아니오'(2026-12-05 15:59:48 · 첫 시가 12/7 09:00 전)",
        f'"{TEXT_1204}"',
    ]
    _, md = SM.render(rep)
    assert (
        "고정 기록으로 계산(2026-12-05 15:32:12 확정)"
        " · 관찰 기준 시각까지 받은 같은 20일 DB 종가와 같음" in md
    )
    assert "쓴 값의 마지막 받은 시각: 2026-12-05 14:41:58" in md
    assert "사전 제외라 계산하지 않음" in md


def test_no_after_first_open_is_rule_check(tmp_path):
    root = ac1_root(
        tmp_path, judged="2026-12-07T10:00:00+09:00", moved="2026-12-07T11:00:00+09:00"
    )
    now = datetime(2026, 12, 8, 12, 0, tzinfo=KST)
    rep = CK.run(root, "2026-12-04", now=now)
    assert rep.applicability == CK.RULE_CHECK
    assert rep.applicability_why == "판단이 첫 시가 뒤 · 성과 근거 아님"


def test_judgment_after_observation_is_not_used(tmp_path):
    at = datetime(2026, 12, 5, 15, 0, tzinfo=KST)
    rep = CK.run(ac1_root(tmp_path), "2026-12-04", now=NOW, at=at)
    assert rep.judgment is None and rep.judgment_later == JUDGED_1204
    assert not rep.judgment_used and rep.applicability == CK.PENDING
    assert rep.record is None and rep.box_later == (
        (str(IN.LEGACY_BOXES / "2026-12-04.json"), "2026-12-05T15:32:12+09:00"),
    )
    assert rep.record_note == "관찰 기준 시각 뒤에 고정한 박스 기록은 읽지 않음"
    assert rep.applicability_why == "첫 시가 전 · 횡보 판단 · 박스 고정 기다림"
    _, md = SM.render(rep)
    assert "그 뒤 판단 기록(원본 시각 2026-12-05 15:59:48)은 읽지 않음" in md
    assert TEXT_1204 not in md and "고정 기록으로 계산" not in md


def test_yes_with_box_fixed_before_first_open_is_forward(tmp_path):
    rep = CK.run(ac1_root(tmp_path, answer="예"), "2026-12-04", now=NOW)
    assert rep.applicability == CK.FORWARD
    assert rep.walk.state == RU.WAIT and rep.walk.stop.kind == AV.NOT_YET


def test_yes_without_fixed_box_is_rule_check_after_open(tmp_path):
    root = ac1_root(tmp_path, answer="예", legacy=False)
    rep = CK.run(root, "2026-12-04", now=datetime(2026, 12, 7, 9, 30, tzinfo=KST))
    assert rep.applicability == CK.RULE_CHECK
    assert rep.applicability_why.startswith(
        "'예' 판단이지만 첫 시가 전에 고정한 박스 없음"
    )


def _judgment_bad(kind):
    j = judgment("2026-12-04", "아니오", JUDGED_1204)
    if kind == "answer":
        j["answer"] = "모름"
    elif kind == "missing":
        del j["source"]
    elif kind == "moved_before":
        j["transcribed_at"] = "2026-12-05T15:00:00+09:00"
    elif kind == "base":
        j["base"] = "2026-11-27"
    elif kind == "no_tz":
        j["judged_at"] = "2026-12-05T15:59:48"
    elif kind == "blank_text":
        j["text"] = " "
    return j


@pytest.mark.parametrize(
    "kind", ["answer", "missing", "moved_before", "base", "no_tz", "blank_text"]
)
def test_bad_judgment_record_holds_the_week(tmp_path, kind):
    root = ac1_root(tmp_path)
    write_json(
        root / IN.RESEARCH / "judgments" / "2026-12-04.json", _judgment_bad(kind)
    )
    rep = CK.run(root, "2026-12-04", now=NOW)
    assert rep.hold.startswith("판단 기록을 믿을 수 없음")
    assert SM.conclusion(rep)[0].startswith("보류 — 판단 기록을 믿을 수 없음")


# ---------- 박스 기록(판정 Q4) ----------

SAT_NOON = datetime(2026, 11, 21, 12, 0, tzinfo=KST)
T_1120_16 = "2026-11-20T07:00:00Z"


def fix_root(tmp_path, with_basis=True):
    rows = [(d, c, c, 1000, T_1120_16) for d, c in zip(BOX_DAYS, BOX_CLOSES)]
    b = basis(T_1120_16, raw=("2026-10-26", "2026-11-20")) if with_basis else None
    return make_root(tmp_path, rows, price_basis=b)


def test_box_is_fixed_once_before_first_open(tmp_path):
    root = fix_root(tmp_path)
    rep = CK.run(root, "2026-11-20", now=SAT_NOON)
    path = root / IN.RESEARCH / "boxes" / "2026-11-20.json"
    assert rep.record_written and path.is_file()
    rec = json.loads(path.read_text(encoding="utf-8"))
    assert rec["confirmed_at"] == "2026-11-21T12:00:00+09:00"
    assert rec["base_raw_close"] == 100.6 and rec["ratio"] == 1.0
    assert rec["source"]["fetched_at"] == T_1120_16
    assert rec["pairs_sha256"] == IN.pairs_sha256(rec["pairs"])
    assert rep.applicability == CK.PENDING
    assert rep.applicability_why == "첫 시가 전 · 횡보 판단 기다림"
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    again = CK.run(root, "2026-11-20", now=datetime(2026, 11, 22, 9, 0, tzinfo=KST))
    assert not again.record_written and again.record.path.endswith(
        "boxes/2026-11-20.json"
    )
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before


def test_box_is_not_fixed_with_past_observation(tmp_path):
    root = fix_root(tmp_path)
    CK.run(
        root, "2026-11-20", now=SAT_NOON, at=datetime(2026, 11, 21, 11, 0, tzinfo=KST)
    )
    assert not (root / IN.RESEARCH / "boxes").exists()


def test_box_is_not_fixed_after_first_open(tmp_path):
    root = fix_root(tmp_path)
    rep = CK.run(root, "2026-11-20", now=datetime(2026, 11, 23, 9, 0, tzinfo=KST))
    assert not (root / IN.RESEARCH / "boxes").exists()
    assert rep.applicability == CK.RULE_CHECK


def test_box_is_not_fixed_without_price_basis(tmp_path):
    root = fix_root(tmp_path, with_basis=False)
    rep = CK.run(root, "2026-11-20", now=SAT_NOON)
    assert not (root / IN.RESEARCH / "boxes").exists()
    assert rep.record_note.startswith("박스를 고정하지 않음 — 기준일 원종가 미확인")


def test_write_new_never_overwrites(tmp_path):
    p = tmp_path / "a" / "b.json"
    IN.write_new(p, b"one")
    with pytest.raises(FileExistsError):
        IN.write_new(p, b"two")
    assert p.read_bytes() == b"one"
    assert [x.name for x in p.parent.iterdir()] == ["b.json"]


def test_fixed_box_that_differs_from_db_is_shown_and_held(tmp_path):
    root = ac1_root(tmp_path, answer="예")
    con = sqlite3.connect(root / IN.DB)
    con.execute("UPDATE etf_daily_price SET close = 78378.9 WHERE date = '2026-11-09'")
    con.commit()
    con.close()
    rep = CK.run(root, "2026-12-04", now=NOW)
    assert rep.box_diffs == (("2026-11-09", 78490.0, 78378.9, ""),)
    assert rep.box_problem == DIFF_PROBLEM and rep.walk is None
    assert rep.box.low == 73140.0
    _, md = SM.render(rep)
    assert "| 11/9 | 78,490 | 78,378.9 |" in md


def _legacy_bad(kind):
    d = legacy_1204()
    if kind == "sha":
        d["pairs_sha256"] = "0" * 64
    elif kind == "count":
        d["pairs"] = d["pairs"][1:]
        d["pairs_sha256"] = IN.pairs_sha256(d["pairs"])
    elif kind == "dates":
        d["pairs"][0][0] = "2026-11-08"
        d["pairs_sha256"] = IN.pairs_sha256(d["pairs"])
    elif kind == "box":
        d["box"]["mid"] = 80000.0
    elif kind == "extra":
        d["memo"] = "x"
    elif kind == "signal":
        d["signal"] = "2026-11-27"
    elif kind == "saved_no_tz":
        d["saved_at"] = "2026-12-05T15:32:12"
    elif kind == "week":
        d["week"]["end_open"] = "2026-12-15"
    elif kind == "schema":
        d["schema"] = IN.BOX_SCHEMA
    return d


@pytest.mark.parametrize(
    "kind",
    [
        "sha",
        "count",
        "dates",
        "box",
        "extra",
        "signal",
        "saved_no_tz",
        "week",
        "schema",
    ],
)
def test_bad_box_record_holds_the_week(tmp_path, kind):
    root = ac1_root(tmp_path, legacy=False)
    write_json(root / IN.LEGACY_BOXES / "2026-12-04.json", _legacy_bad(kind))
    rep = CK.run(root, "2026-12-04", now=NOW)
    assert rep.hold.startswith("박스 기록을 믿을 수 없음")


def own_1204(root, confirmed):
    """12/4 박스를 이 도구 기록 형식으로 이 도구 위치에 쓴다(F 수집판 · 배율 1)."""
    week = CK.plan_week(IN.calendar(root), "2026-12-04")[0]
    data = IN.box_record_bytes(
        base="2026-12-04",
        pairs=list(zip(DAYS_1204, CLOSES_1204)),
        ratio=1.0,
        batch=IN.read_basis(root, DEC8)[F],
        source_column="FinanceDataReader",
        week_days=week.days,
        end=week.end,
        confirmed_at=confirmed,
    )
    IN.write_new(root / IN.RESEARCH / "boxes" / "2026-12-04.json", data)


def test_box_records_in_two_places_hold(tmp_path):
    root = ac1_root(tmp_path)
    own_1204(root, "2026-12-05T16:00:00+09:00")
    rep = CK.run(root, "2026-12-04", now=NOW)
    assert rep.hold == "박스 기록을 믿을 수 없음(같은 기준일 박스 기록이 두 곳에 있음)"


def test_second_box_record_after_observation_is_not_a_second_place(tmp_path):
    root = ac1_root(tmp_path, answer="예")
    own_1204(root, "2026-12-06T10:00:00+09:00")
    at = datetime(2026, 12, 5, 17, 0, tzinfo=KST)
    rep = CK.run(root, "2026-12-04", now=NOW, at=at)
    assert rep.hold is None and rep.record.schema == IN.LEGACY_SCHEMA
    assert rep.box_later == (
        (
            "state/ml/research/poc7_16/boxes/2026-12-04.json",
            "2026-12-06T10:00:00+09:00",
        ),
    )
    assert rep.applicability == CK.FORWARD


def test_own_box_record_round_trip_and_tamper(tmp_path):
    root = fix_root(tmp_path)
    CK.run(root, "2026-11-20", now=SAT_NOON)
    path = root / IN.RESEARCH / "boxes" / "2026-11-20.json"
    week = CK.plan_week(IN.calendar(root), "2026-11-20")[0]
    rec = IN.read_box(
        root, "2026-11-20", week.box_days, week.days, week.end, DEC8
    ).record
    assert (rec.schema, rec.ratio, rec.base_raw_close, rec.box.mid) == (
        IN.BOX_SCHEMA,
        1.0,
        100.6,
        104,
    )
    d = json.loads(path.read_text(encoding="utf-8"))
    d["base_raw_close"] = 101.0
    path.chmod(0o644)
    path.write_text(json.dumps(d), encoding="utf-8")
    with pytest.raises(IN.RecordError, match="기준일 원종가"):
        IN.read_box(root, "2026-11-20", week.box_days, week.days, week.end, DEC8)


# ---------- 거래일 · 기준일(판정 Q2) ----------


@pytest.mark.parametrize(
    "base, msg",
    [
        ("2026-11-19", "그 주 마지막 거래일이 아님"),
        ("2026-11-21", "거래일이 아님"),
        ("2026/11/20", "YYYY-MM-DD"),
        ("2026-02-30", "없는 날짜"),
    ],
)
def test_bad_base_is_rejected(tmp_path, base, msg):
    root = make_root(tmp_path, synth(CASE_NONE), price_basis=basis())
    with pytest.raises(IN.InputError, match=msg):
        CK.run(root, base, now=NOW)


@pytest.mark.parametrize(
    "base, msg",
    [
        ("2026-12-30", "다 덮지 않음"),
        ("2027-01-08", "2027년을 덮지 않음"),
        ("2026-01-09", "다 덮지 않음"),
    ],
)
def test_dates_outside_calendar_hold(tmp_path, base, msg):
    root = make_root(tmp_path, synth(CASE_NONE), price_basis=basis())
    rep = CK.run(root, base, now=datetime(2027, 1, 20, tzinfo=KST))
    assert rep.week is None and msg in rep.hold
    lines, md = SM.render(rep)
    assert lines[0].startswith("보류 — 거래일 파일이")


def test_week_plan_for_ac_weeks(tmp_path):
    cal = IN.calendar(make_root(tmp_path, []))
    w = CK.plan_week(cal, "2026-11-20")[0]
    assert (w.box_days[0], w.days, w.end) == ("2026-10-26", tuple(WEEK), END)
    w = CK.plan_week(cal, "2026-12-04")[0]
    assert (w.box_days, w.end) == (tuple(DAYS_1204), "2026-12-14")


# ---------- AC3 · 실제 자료 회고 한 주 ----------


def test_ac3_real_week_replay(tmp_path):
    root = make_root(tmp_path, ac3_rows(), price_basis=AC3_BASIS)
    rep = CK.run(root, "2026-11-20", now=NOW)
    b = rep.box
    assert (b.low, b.low_day, b.high, b.high_day) == (
        76210.0,
        "2026-11-20",
        95515.0,
        "2026-10-28",
    )
    assert (b.mid, b.entry_top) == (85862.5, 81036.25)
    w, ev = rep.walk, rep.evaluation
    assert (w.state, w.closed_why, w.closed_at.day, w.closed_at.value) == (
        RU.CLOSED,
        RU.BELOW_LOW,
        "2026-11-23",
        73770.0,
    )
    a, c = ev.results
    assert (r4(a.sapal.ret), r4(a.hold.ret), r4(c.hold.ret)) == (0.0, 5.2520, 4.8318)
    assert (r4(a.hold.mdd), a.hold.mdd_from, a.hold.mdd_to) == (-7.0175, 2, 3)
    assert r4(ev.waiting) == 5.6739
    assert rep.applicability == CK.RULE_CHECK


def test_ac3_summary_conclusion(tmp_path):
    root = make_root(tmp_path, ac3_rows(), price_basis=AC3_BASIS)
    rep = CK.run(root, "2026-11-20", now=NOW)
    assert SM.conclusion(rep) == [
        "진입 기회 종료 → 현금으로 끝남 · 평가 완료",
        "사팔 0.00% · 계속 보유 +5.25% · 차이 −5.25%p(편도 0.2%)",
        "규칙 검산이다(사전 횡보 판단 없음 · 성과 근거 아님)",
    ]
    _, md = SM.render(rep)
    for text in [
        "| 계속 보유 주중 최대 낙폭 | −7.02%(11/24 종가 → 11/25 종가) |",
        "대기 중 가격 변화: +5.67%(진입 없음 · 놓친 상승 · 비용 전)",
        "가격 기준: 박스가 10/29 분배락 앞뒤에 걸침 → 같은 판 조정종가 × 기준일 배율 1",
        "| 11/23(월) | 74,200 | 73,770 | 29,581,658 | 2026-12-05 14:41:58 |",
        "| 11/24(화) | — | 78,660 | — | 2026-12-05 14:41:58 |",
        "| 11/30(월) | 78,410 | — | 18,460,291 | 2026-12-05 14:41:58 |",
        "정규장 예외일: 11/19(목) 10:00 ~ 16:30",
    ]:
        assert text in md


# ---------- 수동 명령 · 읽기 전용 ----------


def test_cli_prints_conclusion_and_writes_one_new_summary(tmp_path, capsys):
    root = make_root(tmp_path, ac3_rows(), price_basis=AC3_BASIS)
    db = root / IN.DB
    before = hashlib.sha256(db.read_bytes()).hexdigest()
    assert CLI.main(["--base", "2026-11-20"], root=root) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "진입 기회 종료 → 현금으로 끝남 · 평가 완료"
    assert out[3].startswith(
        "요약 한 장: state/ml/research/poc7_16/summaries/2026-11-20_"
    )
    files = list((root / IN.RESEARCH / "summaries").iterdir())
    assert len(files) == 1 and files[0].read_text(encoding="utf-8").startswith(
        "# KODEX 200"
    )
    assert hashlib.sha256(db.read_bytes()).hexdigest() == before
    assert sorted(p.name for p in (root / IN.RESEARCH).iterdir()) == [
        "price_basis.json",
        "summaries",
    ]


def test_cli_input_error_returns_two_and_writes_nothing(tmp_path, capsys):
    root = make_root(tmp_path, ac3_rows(), price_basis=AC3_BASIS)
    assert CLI.main(["--base", "2026-11-19"], root=root) == 2
    assert "입력 오류" in capsys.readouterr().err
    assert not (root / IN.RESEARCH / "summaries").exists()


def test_market_db_is_opened_read_only(tmp_path, monkeypatch):
    root = make_root(tmp_path, ac3_rows(), price_basis=AC3_BASIS)
    seen = []
    real = sqlite3.connect

    def spy(target, *a, **k):
        seen.append((target, k.get("uri")))
        return real(target, *a, **k)

    monkeypatch.setattr(IN.sqlite3, "connect", spy)
    CK.run(root, "2026-11-20", now=NOW)
    assert seen and all(t.endswith("?mode=ro") and uri for t, uri in seen)


def test_session_table_has_the_confirmed_exception_only():
    assert AV.EXCEPTION_HOURS == {"2026-11-19": (time(10, 0), time(16, 30))}
    assert AV.session("2026-11-18")[1].strftime("%H:%M") == "15:30"


# ---------- 경계값 ----------


@pytest.mark.parametrize(
    "bars, signal_day",
    [
        # 종가 = 진입 상한 102 → 구간 안 → 신호
        (
            [
                (100.5, 102.0),
                (102.1, 102.5),
                (102.5, 103.0),
                (103, 103.2),
                (103, 103.5),
            ],
            WEEK[0],
        ),
        # 종가 = 전일 종가 100.6 → 신호 아님 · 다음 날 101.0 > 100.6 → 신호
        (
            [
                (100.5, 100.6),
                (100.6, 101.0),
                (101.2, 101.5),
                (101.5, 102.5),
                (102, 102.8),
            ],
            WEEK[1],
        ),
    ],
)
def test_entry_band_edges(tmp_path, bars, signal_day):
    root = make_root(tmp_path, synth(bars), price_basis=basis())
    assert CK.run(root, "2026-11-20", now=NOW).walk.entry_signal.day == signal_day


@pytest.mark.parametrize("close2, exit_why", [(104.0, RU.MID), (100.0, None)])
def test_exit_edges_mid_is_exit_low_is_not(tmp_path, close2, exit_why):
    bars = [(100.5, 101.2), (101.5, 102.0), (102, close2), (103, 103.0), (103, 103.0)]
    root = make_root(tmp_path, synth(bars), price_basis=basis())
    w = CK.run(root, "2026-11-20", now=NOW).walk
    assert w.exit_why == exit_why


@pytest.mark.parametrize(
    "fetched, obs",
    [
        ("2026-11-18T15:30:00+09:00", datetime(2026, 11, 18, 16, 0, tzinfo=KST)),
        ("2026-11-18T16:00:00+09:00", datetime(2026, 11, 18, 16, 0, tzinfo=KST)),
        ("2026-11-18T15:30:00+09:00", datetime(2026, 11, 18, 15, 30, tzinfo=KST)),
    ],
)
def test_receipt_boundaries_are_inclusive(fetched, obs):
    day = "2026-11-18"
    rows = {day: AV.Row(day, 100.0, 101.0, 10, fetched, "x")}
    assert AV.value_at(rows, day, "close", obs, last_day=day).ok


def test_judgment_exactly_at_first_open_is_not_before(tmp_path):
    root = ac1_root(
        tmp_path, judged="2026-12-07T09:00:00+09:00", moved="2026-12-07T09:10:00+09:00"
    )
    rep = CK.run(root, "2026-12-04", now=datetime(2026, 12, 8, tzinfo=KST))
    assert rep.applicability == CK.RULE_CHECK


def test_box_fixed_exactly_at_first_open_is_not_before(tmp_path):
    root = ac1_root(tmp_path, answer="예", legacy=False)
    d = legacy_1204()
    d["saved_at"] = "2026-12-07T09:00:00+09:00"
    write_json(root / IN.LEGACY_BOXES / "2026-12-04.json", d)
    rep = CK.run(root, "2026-12-04", now=datetime(2026, 12, 7, 9, 0, tzinfo=KST))
    assert rep.record is not None and rep.applicability == CK.RULE_CHECK


def test_ex_date_check_starting_the_day_after_base_is_enough(tmp_path):
    b = basis(ex_range=("2026-11-21", "2026-11-30"))
    root = make_root(tmp_path, synth(CASE_NONE), price_basis=b)
    assert CK.run(root, "2026-11-20", now=NOW).evaluation.done


def test_ex_date_on_base_day_does_not_hold_evaluation(tmp_path):
    root = make_root(tmp_path, synth(CASE_NONE), price_basis=basis(ex=("2026-11-20",)))
    assert CK.run(root, "2026-11-20", now=NOW).evaluation.done


@pytest.mark.parametrize("day", ["2026-11-23", END])
def test_common_start_and_end_need_volume(tmp_path, day):
    rows = [(d, o, c, 0 if d == day else v, f) for d, o, c, v, f in synth(CASE_NONE)]
    root = make_root(tmp_path, rows, price_basis=basis())
    stop = CK.run(root, "2026-11-20", now=NOW).evaluation.stop
    assert (stop.kind, stop.day, stop.field) == (AV.NO_VOLUME, day, "open")


def test_value_after_raw_through_holds_even_when_ex_check_covers_it(tmp_path):
    b = basis(raw=("2026-10-26", "2026-11-26"), ex_range=("2026-10-26", "2026-11-30"))
    root = make_root(tmp_path, synth(CASE_NONE), price_basis=b)
    stop = CK.run(root, "2026-11-20", now=NOW).evaluation.stop
    assert (stop.kind, stop.day) == (AV.NO_BASIS, "2026-11-27")
    assert stop.note == "원가격 확인 범위(2026-10-26 ~ 2026-11-26) 밖"


def test_base_before_raw_range_holds_box(tmp_path):
    root = make_root(
        tmp_path, synth(CASE_NONE), price_basis=basis(raw=("2026-11-21", "2026-11-30"))
    )
    rep = CK.run(root, "2026-11-20", now=NOW)
    assert (
        rep.box_problem
        == "기준일 원종가 미확인(원가격 확인 범위(2026-11-21 ~ 2026-11-30) 밖)"
    )


def test_fixed_box_without_price_basis_is_shown_and_held(tmp_path):
    rep = CK.run(ac1_root(tmp_path, answer="예", pb=None), "2026-12-04", now=NOW)
    assert rep.record is not None and rep.box.low == 73140.0 and rep.walk is None
    assert rep.box_problem.startswith("기준일 원종가 미확인(받은 시각")


def test_waiting_change_below_zero_is_avoided_drop(tmp_path):
    bars = [
        (102.0, 101.2),
        (101.5, 103.0),
        (103.2, 104.3),
        (104.0, 104.5),
        (104.2, 104.8),
    ]
    root = make_root(tmp_path, synth(bars), price_basis=basis())
    rep = CK.run(root, "2026-11-20", now=NOW)
    assert rep.evaluation.waiting == pytest.approx(101.5 / 102.0 - 1)
    _, md = SM.render(rep)
    assert (
        "대기 중 가격 변화: −0.49%(0일 시가 → 1일 11/24(화) 편입 시가 · 피한 하락 · 비용 전)"
        in md
    )


# ---------- 관찰 기준 시각 · 고정 박스 대조 · 요약 근거 · 결론 줄 수(판정 Q5 · Q4 · Q1) ----------

T_1207_16 = (
    "2026-12-07T07:00:00Z"  # 12/7 16:00 KST — 관찰 기준 시각(12/6 12:00) 뒤 수집
)
DEC8 = datetime(2026, 12, 8, 12, 0, tzinfo=KST)
DIFF_PROBLEM = "고정 박스와 관찰 기준 시각까지 받은 DB 종가가 다름"


def refetch(root, day, *, fetched=T_1207_16, close=None):
    con = sqlite3.connect(root / IN.DB)
    con.execute(
        "UPDATE etf_daily_price SET fetched_at = ? WHERE date = ?", (fetched, day)
    )
    if close is not None:
        con.execute("UPDATE etf_daily_price SET close = ? WHERE date = ?", (close, day))
    con.commit()
    con.close()


@pytest.mark.parametrize(
    "at, held",
    [
        (datetime(2026, 12, 6, 12, 0, tzinfo=KST), False),
        (datetime(2026, 12, 7, 16, 0, tzinfo=KST), True),  # 받은 시각 = 관찰 시각
    ],
)
def test_box_close_received_after_observation_is_not_compared(tmp_path, at, held):
    root = ac1_root(tmp_path, answer="예")
    refetch(root, "2026-11-09", close=78378.9)
    rep = CK.run(root, "2026-12-04", now=DEC8, at=at)
    _, md = SM.render(rep)
    assert rep.applicability == CK.FORWARD and rep.box.low == 73140.0
    if held:
        assert rep.box_diffs == (("2026-11-09", 78490.0, 78378.9, ""),)
        assert rep.box_problem == DIFF_PROBLEM and rep.walk is None
        assert "| 11/9 | 78,490 | 78,378.9 |" in md
        return
    assert (rep.box_diffs, rep.box_unseen) == ((), ("2026-11-09",))
    assert rep.box_problem is None and rep.walk.state == RU.WAIT
    assert "78,378.9" not in md
    assert "관찰 기준 시각 뒤에 다시 받은 종가는 대조하지 않음: 11/9" in md
    assert "DB 종가와 같음" in md
    assert "쓴 값의 마지막 받은 시각: 2026-12-05 14:41:58" in md


def test_base_row_received_after_observation_does_not_decide_basis(tmp_path):
    root = ac1_root(tmp_path, answer="예")
    refetch(root, "2026-12-04")  # 같은 종가 · 가격 근거 기록이 없는 뒤 수집판
    past = CK.run(root, "2026-12-04", now=DEC8, at=NOW)
    assert past.box_problem is None and past.box_unseen == ("2026-12-04",)
    assert past.base_batch.fetched_at == F and past.walk.state == RU.WAIT
    now = CK.run(root, "2026-12-04", now=DEC8)
    assert now.box_problem is None and now.box_unseen == ()
    assert now.base_batch.fetched_at == F


def test_all_box_rows_received_after_observation_cannot_be_compared(tmp_path):
    root = ac1_root(tmp_path, answer="예")
    for d in DAYS_1204:
        refetch(root, d)
    rep = CK.run(root, "2026-12-04", now=DEC8, at=NOW)
    assert rep.box_unseen == tuple(DAYS_1204) and rep.box_problem is None
    _, md = SM.render(rep)
    assert "DB 종가와 대조할 종가 없음" in md


def test_box_close_received_before_its_close_is_a_difference(tmp_path):
    root = ac1_root(tmp_path, answer="예")
    refetch(root, "2026-12-04", fetched="2026-12-04T05:00:00Z")  # 12/4 14:00 장중
    rep = CK.run(root, "2026-12-04", now=NOW)
    assert rep.box_diffs == (("2026-12-04", 82330.0, None, "수신 기다림"),)
    assert rep.box_problem == DIFF_PROBLEM
    _, md = SM.render(rep)
    assert "| 12/4 | 82,330 | 수신 기다림 |" in md


def test_box_record_built_from_later_data_is_rejected(tmp_path):
    root = ac1_root(tmp_path, answer="예", legacy=False)
    d = legacy_1204()
    d["source"]["fetched_at"] = T_1207_16
    write_json(root / IN.LEGACY_BOXES / "2026-12-04.json", d)
    rep = CK.run(root, "2026-12-04", now=DEC8)
    assert (
        rep.hold == "박스 기록을 믿을 수 없음(박스 자료 받은 시각이 확정 시각보다 뒤)"
    )
    assert rep.applicability is None and rep.walk is None


def test_own_box_record_built_from_later_data_is_rejected(tmp_path):
    root = fix_root(tmp_path)
    CK.run(root, "2026-11-20", now=SAT_NOON)
    path = root / IN.RESEARCH / "boxes" / "2026-11-20.json"
    d = json.loads(path.read_text(encoding="utf-8"))
    later = "2026-11-21T04:00:01Z"  # 확정 11/21 12:00:00 의 1초 뒤
    d["source"]["fetched_at"] = d["price_basis"]["fetched_at"] = later
    path.chmod(0o644)
    path.write_text(json.dumps(d), encoding="utf-8")
    week = CK.plan_week(IN.calendar(root), "2026-11-20")[0]
    with pytest.raises(IN.RecordError, match="박스 자료 받은 시각이 확정 시각보다 뒤"):
        IN.read_box(root, "2026-11-20", week.box_days, week.days, week.end, DEC8)
    d["source"]["fetched_at"] = d["price_basis"]["fetched_at"] = "2026-11-21T03:00:00Z"
    path.write_text(json.dumps(d), encoding="utf-8")  # 받은 시각 = 확정 시각은 통과
    assert IN.read_box(
        root, "2026-11-20", week.box_days, week.days, week.end, DEC8
    ).record


@pytest.mark.parametrize(
    "fetched, hours, why",
    [
        ("2026-12-04T06:29:59Z", None, "기준일 장 마감 전에 받은 자료로 만든 박스"),
        ("2026-12-04T06:30:00Z", None, None),  # 15:30 마감과 같은 시각은 통과
        (F, {"2026-12-04": None}, "기준일 정규장 시각 미확인"),
    ],
)
def test_box_record_needs_data_received_after_base_close(tmp_path, fetched, hours, why):
    root = ac1_root(tmp_path, answer="예", legacy=False)
    d = legacy_1204()
    d["source"]["fetched_at"] = fetched
    write_json(root / IN.LEGACY_BOXES / "2026-12-04.json", d)
    rep = CK.run(root, "2026-12-04", now=NOW, hours=hours)
    if why is None:
        assert rep.hold is None and rep.record is not None
    else:
        assert rep.hold == f"박스 기록을 믿을 수 없음({why})"


def test_own_record_ratio_must_be_one_when_base_close_is_raw(tmp_path):
    root = fix_root(tmp_path)
    week = CK.plan_week(IN.calendar(root), "2026-11-20")[0]
    data = IN.box_record_bytes(
        base="2026-11-20",
        pairs=list(zip(BOX_DAYS, BOX_CLOSES)),
        ratio=0.99858,
        batch=IN.read_basis(root, DEC8)[T_1120_16],
        source_column="FinanceDataReader",
        week_days=week.days,
        end=week.end,
        confirmed_at="2026-11-21T12:00:00+09:00",
    )
    IN.write_new(root / IN.RESEARCH / "boxes" / "2026-11-20.json", data)
    rep = CK.run(root, "2026-11-20", now=datetime(2026, 11, 22, 9, 0, tzinfo=KST))
    assert rep.box_problem == "기록의 기준일 원종가가 박스 수집판의 원종가와 다름"
    assert rep.walk is None


@pytest.mark.parametrize("hm", [(14, 5), (16, 5)])
def test_detail_table_shows_only_checked_values(tmp_path, hm):
    root = make_root(tmp_path, live_rows(), price_basis=live_basis())
    rep = CK.run(root, "2026-11-20", now=datetime(2026, 11, 24, *hm, tzinfo=KST))
    assert rep.walk.entry.value == 101.5 and rep.walk.stop.field == "close"
    _, md = SM.render(rep)
    assert "| 11/23(월) | — | 101.2 | — | 2026-11-23 16:00:00 |" in md
    assert "| 11/24(화) | 101.5 | — | 500 | 2026-11-24 14:00:00 |" in md
    assert "101.9" not in md


@pytest.mark.parametrize(
    "text, judge",
    [
        ("첫 줄\n둘째 줄", "형수님"),
        ("첫 줄\r\n\r\n둘째 줄\n", "형수님"),
        ("첫 줄\u2028둘째 줄", "형수\n님"),
    ],
)
def test_conclusion_stays_three_lines_with_line_breaks(tmp_path, capsys, text, judge):
    root = ac1_root(tmp_path)
    path = root / IN.RESEARCH / "judgments" / "2026-12-04.json"
    d = json.loads(path.read_text(encoding="utf-8"))
    d["text"], d["judge"] = text, judge
    write_json(path, d)
    lines = SM.conclusion(CK.run(root, "2026-12-04", now=NOW))
    assert len(lines) == 3 and all(len(x.splitlines()) == 1 for x in lines)
    assert lines[2] == '"첫 줄 / 둘째 줄"'
    assert CLI.main(["--base", "2026-12-04"], root=root) == 0
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 4 and out[3].startswith("요약 한 장: ")
    md = next((root / IN.RESEARCH / "summaries").iterdir()).read_text(encoding="utf-8")
    assert '  - 원문: "첫 줄 / 둘째 줄"' in md


def test_hold_reason_with_line_break_stays_on_one_line(tmp_path):
    root = ac1_root(tmp_path)
    path = root / IN.RESEARCH / "judgments" / "2026-12-04.json"
    path.write_text(
        '{"judged_at": "%s", "a\\nb": 1, "a\\nb": 2}' % JUDGED_1204, encoding="utf-8"
    )
    rep = CK.run(root, "2026-12-04", now=NOW)
    lines, md = SM.render(rep)
    assert lines[0] == "보류 — 판단 기록을 믿을 수 없음(중복 칸 a / b)"
    assert len(lines) == 2 and all(len(x.splitlines()) == 1 for x in lines)
    assert "- 보류 — 판단 기록을 믿을 수 없음(중복 칸 a / b)" in md


@pytest.mark.parametrize(
    "at, kind, head",
    [
        (datetime(2026, 11, 24, 16, 0, tzinfo=KST), AV.WAIT_FETCH, "다음 확인:"),
        (datetime(2026, 11, 25, 16, 0, tzinfo=KST), AV.MISSING, "모의 상태 보류"),
    ],
)
def test_later_rows_received_after_observation_do_not_make_missing(
    tmp_path, at, kind, head
):
    rows = [r for r in live_rows() if r[0] != "2026-11-24"]
    rows.append(("2026-11-25", 101.0, 101.0, 1000, "2026-11-25T07:00:00Z"))  # 16:00
    root = make_root(tmp_path, rows, price_basis=live_basis())
    rep = CK.run(root, "2026-11-20", now=NOW, at=at)
    w = rep.walk
    assert (w.state, w.stop.kind, w.stop.day) == (RU.ENTRY_DUE, kind, "2026-11-24")
    assert head in " ".join(SM.conclusion(rep))


# ---------- 관찰 기준 시각 뒤 기록은 시각만 읽는다(판정 Q5 · Q3 경계) ----------

AT_1205_15 = datetime(
    2026, 12, 5, 15, 0, tzinfo=KST
)  # AC3 자료로 평가 완료되는 지난 시각
AFTER = "2026-12-06T16:00:00+09:00"  # 그 뒤 기록 시각
AT_AFTER = datetime(
    2026, 12, 6, 16, 0, tzinfo=KST
)  # 기록 시각과 같은 관찰 → 그 기록이 보임
HOLD_BOX = "박스 기록을 믿을 수 없음"
HOLD_JUDGMENT = "판단 기록을 믿을 수 없음"


def _ac3_pairs():
    return [(d, c) for d, _o, c, _v in AC3_ROWS[:20]]


def _late_box_intraday(root):
    """확정은 관찰 뒤 · 자료는 기준일 장중(11/20 14:00)에 받은 이 도구 기록."""
    week = CK.plan_week(IN.calendar(root), "2026-11-20")[0]
    batch = AV.Batch(
        "2026-11-20T05:00:00Z", "2026-10-29", "2026-11-20", ("2026-10-29",),
        "2026-10-29", "2026-11-20", ("시험",), AFTER,
    )  # fmt: skip
    data = IN.box_record_bytes(
        base="2026-11-20",
        pairs=_ac3_pairs(),
        ratio=1.0,
        batch=batch,
        source_column="FinanceDataReader",
        week_days=week.days,
        end=week.end,
        confirmed_at=AFTER,
    )
    IN.write_new(root / IN.RESEARCH / "boxes" / "2026-11-20.json", data)


def _late(kind):
    """관찰(12/5 15:00) 뒤 시각을 단 망가진 기록 쓰기 · 그 기록이 보일 때의 보류 확인."""

    def box_mine(root):
        write_json(
            root / IN.RESEARCH / "boxes" / "2026-11-20.json",
            {"confirmed_at": AFTER, "schema": "아무거나"},
        )

    def box_legacy(root):
        write_json(root / IN.LEGACY_BOXES / "2026-11-20.json", {"saved_at": AFTER})

    def judgment_answer(root):
        j = judgment("2026-11-20", "모름", AFTER, moved=AFTER)
        write_json(root / IN.RESEARCH / "judgments" / "2026-11-20.json", j)

    def judgment_garbage(root):
        write_json(
            root / IN.RESEARCH / "judgments" / "2026-11-20.json", {"judged_at": AFTER}
        )

    def basis_batch(root):
        b = json.loads(json.dumps(AC3_BASIS))
        b["batches"].append({"fetched_at": "2026-12-06T07:00:00Z"})  # 12/6 16:00
        write_json(root / IN.RESEARCH / "price_basis.json", b)

    return {
        "box_mine_intraday": (
            _late_box_intraday,
            f"{HOLD_BOX}(기준일 장 마감 전에 받은 자료로 만든 박스)",
        ),
        "box_mine": (box_mine, f"{HOLD_BOX}(박스 기록 종류가 약속과 다름)"),
        "box_legacy": (box_legacy, f"{HOLD_BOX}(박스 기록 종류가 약속과 다름)"),
        "judgment_answer": (
            judgment_answer,
            f"{HOLD_JUDGMENT}(판단은 '예' 또는 '아니오'만)",
        ),
        "judgment_garbage": (
            judgment_garbage,
            f"{HOLD_JUDGMENT}(판단 기록 칸이 약속과 다름)",
        ),
        "basis_batch": (basis_batch, None),
    }[kind]


@pytest.mark.parametrize(
    "kind",
    [
        "box_mine_intraday",
        "box_mine",
        "box_legacy",
        "judgment_answer",
        "judgment_garbage",
        "basis_batch",
    ],
)
def test_damaged_record_made_after_observation_does_not_change_past_result(
    tmp_path, kind
):
    root = make_root(tmp_path, ac3_rows(), price_basis=AC3_BASIS)
    before = CK.run(root, "2026-11-20", now=DEC8, at=AT_1205_15)
    assert before.evaluation.done
    write, late_hold = _late(kind)
    write(root)
    rep = CK.run(root, "2026-11-20", now=DEC8, at=AT_1205_15)
    assert rep.hold is None and rep.basis_note == "" and rep.evaluation.done
    assert r4(rep.evaluation.results[0].hold.ret) == 5.2520
    assert SM.conclusion(rep) == SM.conclusion(before)
    seen = CK.run(root, "2026-11-20", now=DEC8, at=AT_AFTER)  # 기록 시각과 같은 관찰
    if late_hold is None:
        assert seen.basis_note.startswith("가격 근거 기록을 읽을 수 없음")
        assert not seen.evaluation or not seen.evaluation.done
    else:
        assert seen.hold == late_hold


def test_records_after_observation_show_only_their_time(tmp_path):
    root = make_root(tmp_path, ac3_rows(), price_basis=AC3_BASIS)
    _late_box_intraday(root)
    _late("judgment_answer")[0](root)
    rep = CK.run(root, "2026-11-20", now=DEC8, at=AT_1205_15)
    assert (
        rep.box_later == (("state/ml/research/poc7_16/boxes/2026-11-20.json", AFTER),)
        and rep.judgment_later == AFTER
    )
    _, md = SM.render(rep)
    assert "그 뒤 판단 기록(원본 시각 2026-12-06 16:00:00)은 읽지 않음" in md
    assert (
        "state/ml/research/poc7_16/boxes/2026-11-20.json · 확정 2026-12-06 16:00:00"
        in md
    )
    assert "모름" not in md


@pytest.mark.parametrize(
    "where, data, expect",
    [
        ("mine", {"schema": IN.BOX_SCHEMA}, "confirmed_at 가 시간대 있는 시각이 아님"),
        (
            "legacy",
            {"saved_at": "2026-12-06T16:00:00"},
            "saved_at 가 시간대 있는 시각이 아님",
        ),
        ("judgment", {"judged_at": "어제"}, "judged_at 가 시간대 있는 시각이 아님"),
        ("basis", {"fetched_at": None}, "fetched_at 가 시간대 있는 시각이 아님"),
        ("basis", "글자", "가격 근거 수집판 칸이 약속과 다름"),
    ],
)
def test_record_whose_time_cannot_be_read_holds_at_any_observation(
    tmp_path, where, data, expect
):
    root = make_root(tmp_path, ac3_rows(), price_basis=AC3_BASIS)
    if where == "basis":
        b = json.loads(json.dumps(AC3_BASIS))
        b["batches"].append(data)
        write_json(root / IN.RESEARCH / "price_basis.json", b)
    else:
        path = {
            "mine": root / IN.RESEARCH / "boxes" / "2026-11-20.json",
            "legacy": root / IN.LEGACY_BOXES / "2026-11-20.json",
            "judgment": root / IN.RESEARCH / "judgments" / "2026-11-20.json",
        }[where]
        write_json(path, data)
    rep = CK.run(root, "2026-11-20", now=DEC8, at=AT_1205_15)
    text = rep.basis_note if where == "basis" else rep.hold
    assert expect in text
    assert not rep.evaluation or not rep.evaluation.done


def test_box_is_not_fixed_when_only_a_later_record_exists(tmp_path):
    root = fix_root(tmp_path)
    path = root / IN.RESEARCH / "boxes" / "2026-11-20.json"
    write_json(path, {"confirmed_at": "2026-11-22T09:00:00+09:00", "schema": "x"})
    before = path.read_bytes()
    rep = CK.run(root, "2026-11-20", now=SAT_NOON)
    assert not rep.record_written and rep.record is None and rep.hold is None
    assert rep.record_note == "관찰 기준 시각 뒤에 고정한 박스 기록은 읽지 않음"
    assert path.read_bytes() == before


def _raw_later(kind):
    """관찰(12/5 15:00) 뒤 시각은 읽히고 JSON 수준만 손상된 기록 → (상대 경로, 바이트)."""
    later = '"fetched_at": "2026-12-06T07:00:00Z"'
    base = json.dumps(AC3_BASIS, ensure_ascii=False)
    pb = str(IN.RESEARCH / "price_basis.json")
    jd = str(IN.RESEARCH / "judgments" / "2026-11-20.json")
    if kind == "basis_dup":
        text = base[:-2] + ', {%s, "evidence": ["a"], "evidence": ["b"]}]}' % later
        return pb, text.encode()
    if kind == "basis_nan":
        return pb, (base[:-2] + ', {%s, "raw_from": NaN}]}' % later).encode()
    if kind == "basis_big":  # 형식이 맞는 뒤 수집판 400개 · 64KB 넘음
        b = json.loads(base)
        for i in range(400):
            one = dict(b["batches"][0])
            one["fetched_at"] = f"2026-12-06T07:{i // 60:02d}:{i % 60:02d}Z"
            one["recorded_at"] = "2026-12-07T00:00:00+09:00"
            b["batches"].append(one)
        return pb, json.dumps(b, ensure_ascii=False).encode()
    if kind == "judgment_dup":
        return jd, ('{"judged_at": "%s", "secret": 1, "secret": 2}' % AFTER).encode()
    if kind == "box_nan":
        path = str(IN.RESEARCH / "boxes" / "2026-11-20.json")
        return path, ('{"confirmed_at": "%s", "ratio": NaN}' % AFTER).encode()
    raise AssertionError(kind)


@pytest.mark.parametrize(
    "kind, seen_note",
    [
        ("basis_dup", "가격 근거 기록을 읽을 수 없음(중복 칸 evidence)"),
        ("basis_nan", "가격 근거 기록을 읽을 수 없음(허용하지 않는 수 NaN)"),
        ("basis_big", None),
        ("judgment_dup", f"{HOLD_JUDGMENT}(중복 칸 secret)"),
        ("box_nan", f"{HOLD_BOX}(허용하지 않는 수 NaN)"),
    ],
)
def test_json_level_damage_after_observation_does_not_change_past_result(
    tmp_path, kind, seen_note
):
    root = make_root(tmp_path, ac3_rows(), price_basis=AC3_BASIS)
    before = SM.conclusion(CK.run(root, "2026-11-20", now=DEC8, at=AT_1205_15))
    rel, data = _raw_later(kind)
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_bytes(data)
    rep = CK.run(root, "2026-11-20", now=DEC8, at=AT_1205_15)
    lines, md = SM.render(rep)
    assert rep.hold is None and rep.basis_note == "" and rep.evaluation.done
    assert lines == before and "secret" not in md
    seen = CK.run(root, "2026-11-20", now=DEC8, at=AT_AFTER)
    if seen_note is None:  # 큰 파일도 읽힘(가격 근거 상한 1MB)
        assert len(data) > IN.MAX_BYTES and seen.evaluation.done
    elif seen_note.startswith("가격"):
        assert seen.basis_note == seen_note
        assert SM.conclusion(seen)[1] == seen_note  # '기록 없음'이 아닌 실제 사유
    else:
        assert seen.hold == seen_note


@pytest.mark.parametrize(
    "rel, data, expect",
    [
        (
            "state/ml/research/poc7_12/boxes/2026-11-20.json",
            b'{"saved_at": "2026-12-06T16:00:00+09:00", "x": "\xff"}',
            f"{HOLD_BOX}(JSON 으로 읽을 수 없음(UnicodeDecodeError))",
        ),
        (
            "state/ml/research/poc7_16/judgments/2026-11-20.json",
            b'{"judged_at": "2026-12-06T16:00:00+09:00", "judged_at": "x"}',
            f"{HOLD_JUDGMENT}(중복 칸 judged_at)",
        ),
    ],
)
def test_record_file_unreadable_or_with_two_times_holds(tmp_path, rel, data, expect):
    root = make_root(tmp_path, ac3_rows(), price_basis=AC3_BASIS)
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_bytes(data)
    rep = CK.run(root, "2026-11-20", now=DEC8, at=AT_1205_15)
    assert rep.hold == expect


@pytest.mark.parametrize(
    "extra, at, kind",
    [
        # 11/30 행을 11/20 16:00 에 받음(그날 정규장 시작 전) — 그때 쓸 수 없던 행
        (("2026-11-30", 101.0, 101.0, 1000, T_1120_16), (11, 24, 16, 0), AV.WAIT_FETCH),
        # 빈 11/25 행을 11/24 20:00 에 받음(11/25 시작 전)
        (
            ("2026-11-25", None, None, 1000, "2026-11-24T11:00:00Z"),
            (11, 24, 21, 0),
            AV.WAIT_FETCH,
        ),
        # 11/25 행을 11/25 09:00(시작과 같음)에 받음 — 쓸 수 있던 뒷날 행 → 11/24 는 자료 부족
        (
            ("2026-11-25", 101.0, 101.0, 1000, "2026-11-25T00:00:00Z"),
            (11, 25, 10, 0),
            AV.MISSING,
        ),
    ],
)
def test_only_rows_usable_at_observation_decide_missing(tmp_path, extra, at, kind):
    rows = [r for r in live_rows() if r[0] != "2026-11-24"] + [extra]
    root = make_root(tmp_path, rows, price_basis=live_basis())
    rep = CK.run(root, "2026-11-20", now=NOW, at=datetime(2026, *at, tzinfo=KST))
    w = rep.walk
    assert (w.state, w.stop.kind, w.stop.day) == (RU.ENTRY_DUE, kind, "2026-11-24")


def test_conclusion_drops_terminal_control_characters(tmp_path, capsys):
    root = ac1_root(tmp_path)
    path = root / IN.RESEARCH / "judgments" / "2026-12-04.json"
    d = json.loads(path.read_text(encoding="utf-8"))
    esc, csi = chr(27), chr(0x9B)
    d["text"] = f"첫 줄{esc}E둘째{esc}[1E셋째{csi}2E넷째\t다섯"
    write_json(path, d)
    lines = SM.conclusion(CK.run(root, "2026-12-04", now=NOW))
    assert lines[2] == '"첫 줄E둘째[1E셋째2E넷째 다섯"'
    assert not any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in "".join(lines))
    assert CLI.main(["--base", "2026-12-04"], root=root) == 0
    assert len(capsys.readouterr().out.splitlines()) == 4


def test_price_basis_file_with_two_top_level_fields_is_unreadable(tmp_path):
    root = make_root(tmp_path, ac3_rows(), price_basis=AC3_BASIS)
    text = json.dumps(AC3_BASIS, ensure_ascii=False)
    text = '{"schema": "x", ' + text[1:]  # 맨 위 schema 가 두 번
    (root / IN.RESEARCH / "price_basis.json").write_text(text, encoding="utf-8")
    rep = CK.run(root, "2026-11-20", now=DEC8, at=AT_1205_15)
    assert rep.basis_note == "가격 근거 기록을 읽을 수 없음(중복 칸 schema)"


def test_row_on_a_day_with_unknown_hours_does_not_decide_missing(tmp_path):
    rows = [r for r in live_rows() if r[0] != "2026-11-24"]
    rows.append(("2026-11-25", 101.0, 101.0, 1000, "2026-11-25T07:00:00Z"))
    root = make_root(tmp_path, rows, price_basis=live_basis())
    at = datetime(2026, 11, 25, 17, 0, tzinfo=KST)
    rep = CK.run(root, "2026-11-20", now=NOW, at=at, hours={"2026-11-25": None})
    assert (rep.walk.stop.kind, rep.walk.stop.day) == (AV.WAIT_FETCH, "2026-11-24")
