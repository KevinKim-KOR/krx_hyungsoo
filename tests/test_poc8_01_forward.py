"""POC8-01 전향 모의 관측 — 주간 판단 · 개장 전 확정 · 보고 연결 · 채점 · 엄격 읽기(PLAN V1 §8).

tmp 합성 시세 DB · tmp 거래일 목록 · tmp 기록 폴더만 연다(라이브 DB · 실제 연구 폴더 · state/market_meta 를 열지 않음).
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from app.entry_timing.protocol import dumps
from app.market_briefing.calendar import is_fallback_trading_day
from app.regime_compare import forward as FW
from app.regime_compare import forward_records as FR
from app.regime_compare import forward_score as FS
from app.regime_compare import regimes as RG
from app.regime_compare.protocol import CheckRequired
from scripts import run_regime_forward as CLI

KST = FR.KST
FETCH = (
    "2026-12-28T15:00:00Z"  # 12/28 자료판 = 12/29 00:00 KST 에 받은 069500 한 수신판
)
SRC = "FinanceDataReader"
HOL26 = {"2026-12-25"}  # 합성 2026 거래일 목록에서 뺀 휴장
W1 = date(2026, 12, 7)  # J = 12/11 · 개장 12/14 09:00
W2 = date(2026, 12, 14)
J26 = {  # 12/04 급락 시작(880 ≤ 0.9·1000) · 저점 850 · 12/11 900 = +5.88% · +10% 전
    "2026-12-03": 950.0,
    "2026-12-04": 880.0,
    "2026-12-07": 860.0,
    "2026-12-08": 850.0,
    "2026-12-09": 870.0,
    "2026-12-10": 890.0,
    "2026-12-11": 900.0,
}
J27 = {  # 목록 없는 해 · 01/14 급락 시작 · 01/22(금) 905 = 반등
    "2027-01-13": 950.0,
    "2027-01-14": 880.0,
    "2027-01-15": 860.0,
    "2027-01-18": 850.0,
    "2027-01-19": 870.0,
    "2027-01-20": 890.0,
    "2027-01-21": 900.0,
    "2027-01-22": 905.0,
}


def _weekdays(a: str, b: str) -> list[str]:
    d, end, out = date.fromisoformat(a), date.fromisoformat(b), []
    while d <= end:
        if is_fallback_trading_day(d):
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


DAYS = [
    d for d in _weekdays("2026-03-02", "2027-03-31") if d not in HOL26 | {"2027-01-01"}
]


def kst(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=KST)


def clk(*ts: str):
    """부를 때마다 다음 시각(마지막은 반복)."""
    seq = [kst(t) for t in ts]

    def now() -> datetime:
        return seq.pop(0) if len(seq) > 1 else seq[0]

    return now


def write_db(path: Path, kospi: dict, etf: dict, kat=None) -> Path:
    if path.exists():
        path.unlink()
    with closing(sqlite3.connect(path)) as con:
        con.execute(
            "CREATE TABLE market_benchmark_daily_price(benchmark_id TEXT, benchmark_name TEXT,"
            " date TEXT, close REAL, source TEXT, created_at TEXT)"
        )
        con.execute(
            "CREATE TABLE etf_daily_price(ticker TEXT, date TEXT, open REAL, high REAL,"
            " low REAL, close REAL, fetched_at TEXT, source TEXT)"
        )
        for d, c in sorted(kospi.items()):
            con.execute(
                "INSERT INTO market_benchmark_daily_price VALUES('KOSPI','코스피',?,?,'KRX',?)",
                (d, c, (kat or {}).get(d, f"{d}T15:00:00Z")),  # 다음 날 00:00 KST
            )
        for d, (o, c, src, at) in sorted(etf.items()):
            con.execute(
                "INSERT INTO etf_daily_price VALUES('069500',?,?,?,?,?,?,?)",
                (d, o, max(o, c), min(o, c), c, at, src),
            )
        con.commit()
    return path


def market(
    upto: str, path: dict, drop=(), etf_over=None, etf_drop=(), fetch=None
) -> tuple:
    """코스피 = 행마다 다음 날 00:00 KST 에 받음 · 069500 = 마지막 날 다음 00:00 의 한 수신판."""
    ds = [d for d in DAYS if d <= upto and d not in drop]
    fetch = fetch or f"{ds[-1]}T15:00:00Z"
    kos = {d: path.get(d, 1000.0) for d in ds}
    etf = {d: (10000.0, 10000.0, SRC, fetch) for d in ds if d not in etf_drop}
    etf.update(etf_over or {})
    return kos, etf


def setup(tmp: Path, upto: str, path=J26, cal=True, kat=None, **kw) -> FW.FConfig:
    cal_dir = tmp / "cal"
    cal_dir.mkdir(exist_ok=True)
    if cal:
        rows = [d for d in DAYS if d.startswith("2026")]
        (cal_dir / "krx_trading_days_2026.csv").write_text(
            "date\n" + "\n".join(rows) + "\n"
        )
    db = write_db(tmp / "m.sqlite", *market(upto, path, **kw), kat=kat)
    return FW.FConfig(root=tmp / "fwd", market_db=db, cal_dir=cal_dir)


def refresh(cfg: FW.FConfig, upto: str, path=J26, kat=None, **kw) -> None:
    write_db(cfg.market_db, *market(upto, path, **kw), kat=kat)


def wdir(cfg: FW.FConfig, mon: date) -> Path:
    return cfg.root / "weeks" / mon.isoformat()


def forward_case(tmp: Path) -> FW.FConfig:
    cfg = setup(tmp, "2026-12-11")
    r = FW.check(cfg, None, clk("2026-12-12T10:00:00", "2026-12-12T10:00:01"))
    assert r["state"] == "report_wait"
    r = FW.report(
        cfg,
        W1,
        kst("2026-12-12T10:05:00"),
        "dev chat 12/12",
        r["body_sha256"],
        r["seal_sha256"],
        clk("2026-12-12T10:06:00"),
    )
    assert r["state"] == "forward"
    return cfg


# ── 주간 판단 · 개장 전 확정 ────────────────────────────────────────────────


def test_rebound_week_before_open_then_report_is_forward(tmp_path):
    cfg = setup(tmp_path, "2026-12-11")
    r = FW.check(cfg, None, clk("2026-12-12T10:00:00", "2026-12-12T10:00:01"))
    assert r["result"] == "written" and r["monday"] == "2026-12-07"
    assert r["j"] == "2026-12-11" and r["state"] == "report_wait"
    assert r["open_at"] == "2026-12-14T09:00:00.000000+09:00"
    c = r["cls"]
    assert c["regime"] == "rebound" and c["case"] == "2026-12-04" and c["low"] == 850.0
    assert c["close"] == 900.0 and not c["reached_10"]
    assert abs(c["recovery"] - (900 / 850 - 1)) < 1e-15
    # 12/25 = 목록 휴장 → 10일째 예정 = 12/28
    assert (
        r["planned"]["days"][-1] == "2026-12-28"
        and "2026-12-25" not in r["planned"]["days"]
    )
    assert r["planned"]["basis"] == ["list"] * 10
    seal = json.loads((wdir(cfg, W1) / "1.seal.json").read_text())
    assert seal["kind"] == "before_open" and seal["at"].startswith(
        "2026-12-12T10:00:01"
    )
    rep = FW.report(
        cfg,
        W1,
        kst("2026-12-12T10:05:00"),
        "chat",
        r["body_sha256"],
        r["seal_sha256"],
        clk("2026-12-12T11:00:00"),
    )
    assert rep["state"] == "forward" and rep["report"]["at"].startswith(
        "2026-12-12T10:05"
    )


def test_open_boundary_second_before_is_forward_and_exact_open_is_after(tmp_path):
    cfg = setup(tmp_path, "2026-12-11")
    r = FW.check(cfg, W1, clk("2026-12-14T08:59:58", "2026-12-14T08:59:59"))
    assert r["state"] == "report_wait"
    rep = FW.report(
        cfg,
        W1,
        kst("2026-12-14T08:59:59.500000"),
        "c",
        r["body_sha256"],
        r["seal_sha256"],
        clk("2026-12-14T09:30:00"),
    )
    assert rep["state"] == "forward"
    (tmp_path / "b").mkdir()
    cfg2 = setup(tmp_path / "b", "2026-12-11")
    r2 = FW.check(cfg2, W1, clk("2026-12-14T08:59:59", "2026-12-14T09:00:00"))
    assert r2["state"] == "after_open"  # 정각 = 개장 뒤 · 확정 도중 개장을 지남
    seal2 = json.loads((wdir(cfg2, W1) / "1.seal.json").read_text())
    assert seal2["kind"] == "after_open"  # 확정 파일 자체가 정각 = 개장 뒤로 적힘
    assert not (wdir(cfg2, W1) / "report.json").exists()  # 도구 기록은 개장 전 확정에만
    with pytest.raises(CheckRequired, match="보고 연결 대상 아님"):
        FW.report(
            cfg2,
            W1,
            kst("2026-12-14T08:59:59"),
            "c",
            r2["body_sha256"],
            r2["seal_sha256"],
            clk("2026-12-14T09:30:00"),
        )


def test_report_at_open_or_late_is_after_open_and_none_is_unproven(tmp_path):
    for i, (at, none, want) in enumerate(
        [
            ("2026-12-14T09:00:00", False, "after_open"),
            ("2026-12-15T10:00:00", False, "after_open"),
            (None, True, "unproven"),
        ]
    ):
        (tmp_path / str(i)).mkdir()
        cfg = setup(tmp_path / str(i), "2026-12-11")
        r = FW.check(cfg, W1, clk("2026-12-12T10:00:00"))
        when = None if none else kst(at)
        rep = FW.report(
            cfg,
            W1,
            when,
            "chat",
            None if none else r["body_sha256"],
            None if none else r["seal_sha256"],
            clk("2026-12-16T00:00:00"),
        )
        assert rep["state"] == want and rep["report"]["kind"] == (
            "none" if none else "chat"
        )


# ── 개장 경계 — 두 파일을 다 쓴 뒤 다시 잰 시각(F3 · 사용자 확정 2026-12-10) ─────────


def test_seal_written_across_open_is_after_open_by_tool_record(tmp_path):
    cfg = setup(tmp_path, "2026-12-11")
    t = ("2026-12-14T08:59:58", "2026-12-14T08:59:59", "2026-12-14T09:00:01")
    r = FW.check(cfg, W1, clk(*t))
    assert r["state"] == "after_open"
    seal = json.loads((wdir(cfg, W1) / "1.seal.json").read_text())
    assert seal["kind"] == "before_open" and seal["at"].startswith(
        "2026-12-14T08:59:59"
    )
    rep = json.loads((wdir(cfg, W1) / "report.json").read_text())
    assert rep["kind"] == "tool_late" and rep["ref"] == FR.LATE_REF
    assert rep["at"].startswith("2026-12-14T09:00:01")
    assert (
        rep["body_sha256"] == r["body_sha256"]
        and rep["seal_sha256"] == r["seal_sha256"]
    )
    with pytest.raises(CheckRequired, match="보고 연결 대상 아님"):
        FW.report(
            cfg,
            W1,
            kst("2026-12-14T08:59:59.500000"),
            "c",
            r["body_sha256"],
            r["seal_sha256"],
            clk("2026-12-14T09:30:00"),
        )
    assert FS.score(cfg, clk("2026-12-29T10:00:00"))["result"] == "no_case"


@pytest.mark.parametrize(
    "done, want",
    [
        ("2026-12-14T09:00:00", "after_open"),
        ("2026-12-14T08:59:59.999999", "report_wait"),
    ],
)
def test_post_write_time_boundary(tmp_path, done, want):
    cfg = setup(tmp_path, "2026-12-11")
    r = FW.check(cfg, W1, clk("2026-12-14T08:59:58", "2026-12-14T08:59:59", done))
    assert r["state"] == want
    assert (wdir(cfg, W1) / "report.json").exists() is (want == "after_open")


def test_interrupted_retry_also_measures_after_write(tmp_path):
    cfg = setup(tmp_path, "2026-12-11")
    _interrupt(cfg)
    t = ("2026-12-14T08:59:58", "2026-12-14T08:59:59", "2026-12-14T09:00:00")
    r = FW.check(cfg, W1, clk(*t))
    assert r["result"] == "sealed_retry" and r["state"] == "after_open"
    rep = json.loads((wdir(cfg, W1) / "report.json").read_text())
    assert rep["kind"] == "tool_late" and rep["n"] == 1


def test_crash_after_seal_leaves_report_wait_and_late_chat_is_after_open(tmp_path):
    cfg = setup(tmp_path, "2026-12-11")
    seq = [kst("2026-12-14T08:59:58"), kst("2026-12-14T08:59:59")]
    with pytest.raises(CheckRequired, match="시간대 없는"):
        FW.check(cfg, W1, lambda: seq.pop(0) if seq else datetime(2026, 12, 14, 9))
    assert sorted(os.listdir(wdir(cfg, W1))) == ["1.json", "1.seal.json"]
    v = FR.view(cfg.root, W1)
    assert v["state"] == "report_wait"
    rep = FW.report(
        cfg,
        W1,
        kst("2026-12-14T09:00:05"),
        "chat",
        v["last"]["body_sha"],
        v["last"]["seal_sha"],
        clk("2026-12-14T09:10:00"),
    )
    assert rep["state"] == "after_open" and rep["report"]["kind"] == "chat"


def test_tool_record_is_never_forward(tmp_path):
    cfg = setup(tmp_path, "2026-12-11")
    t = ("2026-12-14T08:59:58", "2026-12-14T08:59:59", "2026-12-14T09:00:01")
    FW.check(cfg, W1, clk(*t))
    _dump(  # 도구 기록 시각을 개장 전으로 바꿔도(확정 파일 시각 이상) 전향이 되지 않음
        wdir(cfg, W1) / "report.json",
        lambda o: o.update(at="2026-12-14T08:59:59.500000+09:00"),
    )
    assert FR.view(cfg.root, W1)["state"] == "after_open"


REPORT_BAD = {
    "tool_before_seal": (
        lambda o: o.update(at="2026-12-14T08:59:58.500000+09:00"),
        "보고 시각",
    ),
    "tool_other_ref": (lambda o: o.update(ref="x"), "도구 기록"),
    "kind_none_with_time": (lambda o: o.update(kind="none"), "종류"),
    "kind_unknown": (lambda o: o.update(kind="late"), "종류"),
}


@pytest.mark.parametrize("name", sorted(REPORT_BAD))
def test_reader_checks_report_kind_and_tool_record(tmp_path, name):
    cfg = setup(tmp_path, "2026-12-11")
    FW.check(
        cfg,
        W1,
        clk("2026-12-14T08:59:58", "2026-12-14T08:59:59", "2026-12-14T09:00:01"),
    )
    edit, msg = REPORT_BAD[name]
    _dump(wdir(cfg, W1) / "report.json", edit)
    with pytest.raises(CheckRequired, match=msg):
        FR.view(cfg.root, W1)


def test_report_refuses_wrong_hash_before_seal_future_and_second_report(tmp_path):
    cfg = setup(tmp_path, "2026-12-11")
    r = FW.check(cfg, W1, clk("2026-12-12T10:00:00", "2026-12-12T10:00:05"))
    b, s = r["body_sha256"], r["seal_sha256"]
    late = clk("2026-12-12T12:00:00")
    with pytest.raises(CheckRequired, match="해시가 기록과 다름"):
        FW.report(cfg, W1, kst("2026-12-12T10:10:00"), "c", b, "0" * 64, late)
    with pytest.raises(CheckRequired, match="보고 시각"):
        FW.report(
            cfg, W1, kst("2026-12-12T10:00:01"), "c", b, s, late
        )  # 확정 파일보다 앞
    with pytest.raises(CheckRequired, match="지금보다 뒤"):
        FW.report(cfg, W1, kst("2026-12-12T13:00:00"), "c", b, s, late)
    with pytest.raises(CheckRequired, match="시간대 없는"):
        FW.report(cfg, W1, datetime(2026, 12, 12, 10, 10), "c", b, s, late)
    assert not (wdir(cfg, W1) / "report.json").exists()
    FW.report(cfg, W1, kst("2026-12-12T10:10:00"), "c", b, s, late)
    with pytest.raises(CheckRequired, match="보고 연결 대상 아님"):
        FW.report(cfg, W1, kst("2026-12-12T10:11:00"), "c", b, s, late)


def test_not_met_week_and_check_once_per_week(tmp_path):
    cfg = setup(tmp_path, "2026-12-18", path={**J26, "2026-12-14": 1000.0})
    r = FW.check(cfg, W2, clk("2026-12-19T10:00:00"))
    assert r["state"] == "not_met" and r["j"] == "2026-12-18"
    assert r["cls"]["reached_10"] and r["cls"]["first_10"] == "2026-12-14"
    seal = json.loads((wdir(cfg, W2) / "1.seal.json").read_text())
    assert seal["kind"] == "n/a"
    again = FW.check(cfg, W2, clk("2026-12-19T11:00:00"))
    assert again["result"] == "already" and sorted(os.listdir(wdir(cfg, W2))) == [
        "1.json",
        "1.seal.json",
    ]
    out = CLI.week_line(r)
    assert out.startswith(
        "2026-12-18 = 대기 · 반등 조건 아님 · 열린 사례(2026-12-04) 안 +10% 회복 뒤(2026-12-14)"
    )


def test_body_keeps_classification_rows_and_matches_poc8_01_classify(tmp_path):
    cfg = setup(tmp_path, "2026-12-11")
    FW.check(cfg, W1, clk("2026-12-12T10:00:00"))
    body = json.loads((wdir(cfg, W1) / "1.json").read_text())
    used = body["used"]
    assert used[-1] == ["2026-12-11", 900.0, "2026-12-11T15:00:00Z"]
    assert used[0][0] == DAYS[0]
    k = [round(c * 100) for _, c, _ in used]
    ss = RG.cases(k)
    c = RG.classify(k, len(k) - 1, ss)
    assert c["regime"] == body["cls"]["regime"] == "rebound"
    assert used[c["case"]][0] == body["cls"]["case"]
    assert body["kospi"]["rows"] == len(used) and body["kospi"]["sources"] == ["KRX"]
    assert body["calendar"] == {
        "files": ["krx_trading_days_2026.csv"],
        "years": [2026],
        "days_sha256": _days_sha(d for d in DAYS if d.startswith("2026")),
    }


# ── 확정 종가 — 그날이 끝난 뒤(다음 날 00:00 KST 이후) 받은 행(F1 · 사용자 확정 2026-12-10) ──


def test_settled_rule_boundaries():
    assert not FR.settled("2026-12-11", "2026-12-11T14:59:59Z")  # 23:59:59 KST
    assert FR.settled("2026-12-11", "2026-12-11T15:00:00Z")  # 12/12 00:00 KST
    assert FR.settled("2026-12-11", "2026-12-12T00:00:00+09:00")
    assert not FR.settled("2026-12-11", "2026-12-11T23:59:59.999999+09:00")
    for bad in ("not-a-time", "2026-12-12T10:00:00", None, 5):
        assert not FR.settled("2026-12-11", bad)
    assert not FR.settled("2026-12-32", "2027-01-05T00:00:00Z")


def test_intraday_j_row_is_no_data_then_settled_close_decides(tmp_path):
    kat = {"2026-12-11": "2026-12-11T05:00:00Z"}  # 12/11 14:00 KST(장중)
    cfg = setup(tmp_path, "2026-12-11", kat=kat, fetch="2026-12-11T06:00:00Z")
    r = FW.check(cfg, W1, clk("2026-12-11T18:00:00"))
    assert r["state"] == "no_data" and r["problems"] == [
        "2026-12-11 코스피 행을 그날이 끝나기 전에 받음(2026-12-11T05:00:00Z · 확정 종가 아님)"
    ]
    refresh(cfg, "2026-12-11", path={**J26, "2026-12-11": 860.0})
    r2 = FW.check(cfg, W1, clk("2026-12-12T10:00:00"))
    assert r2["n"] == 2 and r2["state"] == "not_met" and r2["cls"]["close"] == 860.0


@pytest.mark.parametrize(
    "at, want",
    [("2026-12-11T14:59:59Z", "no_data"), ("2026-12-11T15:00:00Z", "report_wait")],
)
def test_j_row_received_at_midnight_boundary(tmp_path, at, want):
    cfg = setup(tmp_path, "2026-12-11", kat={"2026-12-11": at})
    assert FW.check(cfg, W1, clk("2026-12-12T10:00:00"))["state"] == want


def test_older_unsettled_row_in_window_is_no_data(tmp_path):
    cfg = setup(tmp_path, "2026-12-11", kat={"2026-12-03": "2026-12-03T07:00:00Z"})
    r = FW.check(cfg, W1, clk("2026-12-12T10:00:00"))
    assert r["state"] == "no_data" and r["problems"][0].startswith(
        "2026-12-03 코스피 행을"
    )


def test_unreadable_kospi_received_time_stops_before_write(tmp_path):
    cfg = setup(tmp_path, "2026-12-11", kat={"2026-12-10": "not-a-time"})
    with pytest.raises(CheckRequired, match="받은 시각을 읽을 수 없음"):
        FW.check(cfg, W1, clk("2026-12-12T10:00:00"))
    assert not cfg.root.exists()


def test_reader_rejects_unsettled_row_even_with_matching_hashes(tmp_path):
    cfg = setup(tmp_path, "2026-12-11")
    FW.check(cfg, W1, clk("2026-12-12T10:00:00"))
    d = wdir(cfg, W1)

    def late(o):
        o["used"][-1][2] = "2026-12-11T05:00:00Z"
        o["kospi"]["sha256"] = FR.sha(dumps(o["used"]))

    _dump(d / "1.json", late)
    _dump(
        d / "1.seal.json",
        lambda o: o.update(body_sha256=FR.sha((d / "1.json").read_bytes())),
    )
    with pytest.raises(CheckRequired, match="확정 종가"):
        FR.view(cfg.root, W1)


# ── 자료 시각 — 확인할 때 이미 받은 행만(F5) ─────────────────────────────────


def test_row_received_after_check_time_stops_before_write(tmp_path):
    # 검증자 재현: 12/14 10:30 에 받은 행으로 12/12 10:05 확인
    cfg = setup(tmp_path, "2026-12-11", kat={"2026-12-11": "2026-12-14T01:30:00Z"})
    with pytest.raises(CheckRequired, match="확인 시각.*뒤에 받음"):
        FW.check(cfg, W1, clk("2026-12-12T10:05:00"))
    assert not cfg.root.exists()


@pytest.mark.parametrize(
    "now, ok", [("2026-12-12T10:00:00", True), ("2026-12-12T09:59:59.999999", False)]
)
def test_received_time_equal_to_check_time_is_usable(tmp_path, now, ok):
    cfg = setup(tmp_path, "2026-12-11", kat={"2026-12-11": "2026-12-12T01:00:00Z"})
    if ok:
        assert FW.check(cfg, W1, clk(now))["state"] == "report_wait"
    else:
        with pytest.raises(CheckRequired, match="뒤에 받음"):
            FW.check(cfg, W1, clk(now))


def test_report_and_score_also_refuse_rows_received_after_now(tmp_path):
    cfg = setup(tmp_path, "2026-12-11")
    r = FW.check(cfg, W1, clk("2026-12-12T10:00:00"))
    refresh(cfg, "2026-12-11", kat={"2026-12-10": "2026-12-13T00:00:00Z"})
    with pytest.raises(CheckRequired, match="뒤에 받음"):
        _report(cfg, r, "2026-12-12T10:05:00", "2026-12-12T11:00:00")
    assert not (wdir(cfg, W1) / "report.json").exists()
    (tmp_path / "b").mkdir()
    cfg = forward_case(tmp_path / "b")
    refresh(cfg, "2026-12-28", etf_over=PRICES)  # 12/29 00:00 KST 수신판
    with pytest.raises(CheckRequired, match="뒤에 받음"):
        FS.score(cfg, clk("2026-12-28T14:05:00"))  # 검증자 재현
    assert not (cfg.root / "score").exists()


def test_reader_rejects_row_received_after_requested_time(tmp_path):
    cfg = setup(tmp_path, "2026-12-11")
    FW.check(cfg, W1, clk("2026-12-12T10:00:00"))
    d = wdir(cfg, W1)

    def later(o):
        o["used"][-1][2] = "2026-12-13T00:00:00Z"  # 확정 종가지만 확인 시각 뒤
        o["kospi"]["sha256"] = FR.sha(dumps(o["used"]))

    _dump(d / "1.json", later)
    _dump(
        d / "1.seal.json",
        lambda o: o.update(body_sha256=FR.sha((d / "1.json").read_bytes())),
    )
    with pytest.raises(CheckRequired, match="확인 시각에 받은 값"):
        FR.view(cfg.root, W1)


# ── 한 실행 — 쓰는 동안 다른 실행이 읽거나 잇지 못함(F6) ────────────────────


def test_second_run_during_write_is_refused_then_tool_record(tmp_path):
    cfg = setup(tmp_path, "2026-12-11")
    seen = []
    seq = [kst("2026-12-14T08:59:58"), kst("2026-12-14T08:59:59")]

    def a_clock():
        if seq:
            return seq.pop(0)
        b = clk("2026-12-14T08:59:59.500000")  # 첫 실행이 다 쓴 뒤 시각을 재기 직전
        for run in (
            lambda: FW.check(cfg, W1, b),
            lambda: _report(
                cfg,
                {"body_sha256": "0", "seal_sha256": "0"},
                "2026-12-14T08:59:59.400000",
                "2026-12-14T08:59:59.500000",
            ),
            lambda: FS.score(cfg, b),
        ):
            with pytest.raises(CheckRequired, match="다른 실행"):
                run()
            seen.append(1)
        return kst("2026-12-14T09:00:01")

    r = FW.check(cfg, W1, a_clock)
    assert len(seen) == 3 and r["state"] == "after_open"
    assert (
        json.loads((wdir(cfg, W1) / "report.json").read_text())["kind"] == "tool_late"
    )
    assert FW.check(cfg, W1, clk("2026-12-14T09:10:00"))["state"] == "after_open"


def test_held_lock_refuses_before_any_write(tmp_path):
    cfg = setup(tmp_path, "2026-12-11")
    cfg.root.mkdir()
    fd = os.open(cfg.root, os.O_RDONLY)
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        with pytest.raises(CheckRequired, match="다른 실행"):
            FW.check(cfg, W1, clk("2026-12-12T10:00:00"))
        assert os.listdir(cfg.root) == []
    finally:
        os.close(fd)
    assert FW.check(cfg, W1, clk("2026-12-12T10:01:00"))["state"] == "report_wait"


# ── 거래일 · 휴장 · 자료 미확보 ──────────────────────────────────────────────


def test_no_data_then_recheck_keeps_first_attempt(tmp_path):
    cfg = setup(tmp_path, "2026-12-10")  # 금요일 행이 아직 없음
    r = FW.check(cfg, W1, clk("2026-12-12T08:00:00"))
    assert (
        r["state"] == "no_data"
        and "2026-12-11 거래일 목록에 있는데 코스피 행 없음" in r["problems"][0]
    )
    first = (wdir(cfg, W1) / "1.json").read_bytes()
    refresh(cfg, "2026-12-11")
    r2 = FW.check(cfg, W1, clk("2026-12-12T10:00:00"))
    assert r2["n"] == 2 and r2["state"] == "report_wait"
    assert (wdir(cfg, W1) / "1.json").read_bytes() == first
    body2 = json.loads((wdir(cfg, W1) / "2.json").read_text())
    assert body2["prev"] == {
        "n": 1,
        "sha256": FR.sha(first),
        "why": "자료 미확보 재확인",
    }


def test_list_year_friday_holiday_moves_j_and_open(tmp_path):
    drop = ("2026-12-11",)
    cfg = setup(tmp_path, "2026-12-11", path={**J26, "2026-12-10": 900.0}, drop=drop)
    (cfg.cal_dir / "krx_trading_days_2026.csv").write_text(
        "date\n"
        + "\n".join(d for d in DAYS if d.startswith("2026") and d not in drop)
        + "\n"
    )
    r = FW.check(cfg, W1, clk("2026-12-11T18:00:00"))
    assert r["j"] == "2026-12-10" and r["state"] == "report_wait"
    assert r["open_at"].startswith("2026-12-14T09:00")


def test_list_year_row_on_unlisted_day_is_no_data(tmp_path):
    cfg = setup(tmp_path, "2026-12-11")
    (cfg.cal_dir / "krx_trading_days_2026.csv").write_text(
        "date\n"
        + "\n".join(d for d in DAYS if d.startswith("2026") and d != "2026-12-09")
        + "\n"
    )
    r = FW.check(cfg, W1, clk("2026-12-12T10:00:00"))
    assert (
        r["state"] == "no_data"
        and "2026-12-09 거래일 목록에 없는데 코스피 행 있음" in r["problems"]
    )


def _chain_path() -> tuple[dict, list, int]:
    """사례 사슬 반례(반박 검토): 판단일 142행 앞 급락 · 61 · 121행 뒤 급락 · 그 뒤 저점 850 · 판단일 900."""
    upto = [d for d in DAYS if d <= "2026-12-11"]
    a = len(upto) - 1 - 142  # 앞에 60일 고점 이력이 있어야 사례가 열림
    path = {d: 880.0 for i, d in enumerate(upto) if i in (a, a + 61, a + 121)}
    for i, d in enumerate(upto[a + 122 :], 1):  # noqa: E203
        path[d] = {1: 860.0, 2: 850.0}.get(i, min(900.0, 855.0 + (i % 9) * 5))
    path["2026-12-11"] = 900.0
    return path, upto, a + 1


@pytest.mark.parametrize("kind", ["row_missing", "row_on_unlisted_day"])
def test_kospi_row_far_before_j_changes_class_and_is_no_data(tmp_path, kind):
    """분류는 첫 행부터 사례 사슬을 잇는다 → 확인 구간 = 시세 DB 첫 코스피 행부터(판정 §3 계산 구간)."""
    path, upto, g = _chain_path()
    gap = upto[g]
    assert len(upto) - 1 - g > 140  # 앞 라운드 확인 구간(J 앞 140행) 밖
    kos = [[d, path.get(d, 1000.0), "t"] for d in upto]
    no_gap = [r for r in kos if r[0] != gap]
    assert (
        FR.classify(kos)["regime"] != FR.classify(no_gap)["regime"]
    )  # 한 행이 분류를 바꿈
    whole = tmp_path / "whole"
    whole.mkdir()
    assert (
        FW.check(setup(whole, "2026-12-11", path=path), W1, clk("2026-12-12T10:00:00"))[
            "state"
        ]
        == "not_met"
    )
    if kind == "row_missing":
        cfg = setup(tmp_path, "2026-12-11", path=path, drop=(gap,))
        want = f"{gap} 거래일 목록에 있는데 코스피 행 없음"
    else:
        cfg = setup(tmp_path, "2026-12-11", path=path)
        listed = [d for d in DAYS if d.startswith("2026") and d != gap]
        (cfg.cal_dir / "krx_trading_days_2026.csv").write_text(
            "date\n" + "\n".join(listed) + "\n"
        )
        want = f"{gap} 거래일 목록에 없는데 코스피 행 있음"
    r = FW.check(cfg, W1, clk("2026-12-12T10:00:00"))
    assert r["state"] == "no_data" and r["problems"] == [want] and r["cls"] is None
    body = json.loads((wdir(cfg, W1) / "1.json").read_text())
    assert body["status"] == "no_data" and body["used"] == []


def test_non_list_year_midweek_holiday_inferred_from_both_series(tmp_path):
    path = {k: v for k, v in J27.items() if k != "2027-01-19"}
    cfg = setup(tmp_path, "2027-01-22", path=path, drop=("2027-01-19",))
    r = FW.check(cfg, date(2027, 1, 18), clk("2027-01-23T10:00:00"))
    assert r["j"] == "2027-01-22" and r["state"] == "report_wait"
    assert r["planned"]["basis"] == ["weekday"] * 10
    body = json.loads((wdir(cfg, date(2027, 1, 18)) / "1.json").read_text())
    assert [h[0] for h in body["holidays"]] == ["2027-01-01", "2027-01-19"]


def test_non_list_year_etf_row_without_kospi_is_missing(tmp_path):
    cfg = setup(tmp_path, "2027-01-22", path=J27, drop=("2027-01-20",))
    refresh(
        cfg,
        "2027-01-22",
        path=J27,
        drop=("2027-01-20",),
        etf_over={"2027-01-20": (1.0, 1.0, SRC, FETCH)},
    )
    r = FW.check(cfg, date(2027, 1, 18), clk("2027-01-23T10:00:00"))
    assert (
        r["state"] == "no_data"
        and "2027-01-20 069500 행만 있고 코스피 행 없음" in r["problems"]
    )


def test_non_list_year_friday_holiday_cannot_be_known_before_open(tmp_path):
    mon = date(2027, 1, 18)
    path = {k: v for k, v in J27.items() if k != "2027-01-22"}
    cfg = setup(tmp_path, "2027-01-21", path=path, drop=("2027-01-22",))
    r = FW.check(cfg, mon, clk("2027-01-23T10:00:00"))
    assert (
        r["state"] == "no_data"
        and "2027-01-22 코스피 · 069500 행 없음" in r["problems"][0]
    )
    refresh(cfg, "2027-01-25", path=path, drop=("2027-01-22",))
    r2 = FW.check(cfg, mon, clk("2027-01-26T08:00:00"))
    assert r2["n"] == 2 and r2["j"] == "2027-01-21" and r2["state"] == "after_open"
    body = json.loads((wdir(cfg, mon) / "2.json").read_text())
    assert [
        "2027-01-22",
        "거래일 목록 없음 · 두 시세 모두 행 없음 · 뒤 날짜 행 있음",
    ] in body["holidays"]
    assert r2["open_at"].startswith(
        "2027-01-22T09:00"
    )  # 평일 기준 예정 = 실제보다 이르게(보수)


def test_year_end_week_uses_list_then_weekday(tmp_path):
    mon = date(2026, 12, 28)
    cfg = setup(tmp_path, "2027-01-04")
    r = FW.check(cfg, mon, clk("2027-01-05T08:00:00"))
    # 12/31 = 2026 목록에 없음 · 1/1 = 목록 없는 해 평일 기준 예정(실제 개장보다 이르게 · 보수)
    assert r["j"] == "2026-12-30" and r["open_at"].startswith("2027-01-01T09:00")
    assert r["planned"]["days"][:2] == ["2027-01-01", "2027-01-04"]
    assert r["planned"]["basis"] == ["weekday"] * 10
    body = json.loads((wdir(cfg, mon) / "1.json").read_text())
    assert [h[0] for h in body["holidays"]] == [
        "2027-01-01"
    ]  # 1/4 행이 있어 휴장으로 봄


def test_year_end_week_checked_on_saturday_before_next_rows_is_no_data(tmp_path):
    cfg = setup(tmp_path, "2026-12-30")
    r = FW.check(cfg, date(2026, 12, 28), clk("2027-01-02T10:00:00"))
    assert r["state"] == "no_data" and r["problems"][0].startswith(
        "2027-01-01 코스피 · 069500 행 없음"
    )


# ── 거절 · 순서 · 재진입 ────────────────────────────────────────────────────


def test_refusals_happen_before_any_write(tmp_path):
    cfg = setup(tmp_path, "2026-12-11")
    with pytest.raises(CheckRequired, match="첫 주"):
        FW.check(cfg, date(2026, 11, 30), clk("2026-12-12T10:00:00"))
    with pytest.raises(CheckRequired, match="금요일에 이르지 않음"):
        FW.check(cfg, W1, clk("2026-12-10T23:59:59"))
    with pytest.raises(CheckRequired, match="시간대 없는"):
        FW.check(cfg, W1, lambda: datetime(2026, 12, 12, 10))
    assert not cfg.root.exists()


def test_default_week_is_latest_week_whose_friday_arrived():
    assert FW.default_week(date(2026, 12, 11)) == W1
    assert FW.default_week(date(2026, 12, 13)) == W1
    assert FW.default_week(date(2026, 12, 14)) == W1
    assert FW.default_week(date(2026, 12, 17)) == W1
    assert FW.default_week(date(2026, 12, 18)) == W2


def test_earlier_report_wait_blocks_later_week(tmp_path):
    cfg = setup(tmp_path, "2026-12-18", path={**J26, "2026-12-14": 1000.0})
    refresh(cfg, "2026-12-11")
    FW.check(cfg, W1, clk("2026-12-12T10:00:00"))
    refresh(cfg, "2026-12-18", path={**J26, "2026-12-14": 1000.0})
    with pytest.raises(CheckRequired, match="보고 연결"):
        FW.check(cfg, W2, clk("2026-12-19T10:00:00"))
    assert not wdir(cfg, W2).exists()


def test_after_forward_check_returns_record_without_writing(tmp_path):
    cfg = forward_case(tmp_path)
    refresh(cfg, "2026-12-18", path={**J26, "2026-12-14": 1000.0})
    r = FW.check(cfg, W2, clk("2026-12-19T10:00:00"))
    assert r["result"] == "already_forward" and r["monday"] == "2026-12-07"
    assert not wdir(cfg, W2).exists()


def _interrupt(cfg: FW.FConfig) -> None:
    def naive_second():
        calls.append(1)
        return (
            kst("2026-12-12T10:00:00")
            if len(calls) == 1
            else datetime(2026, 12, 12, 10, 0, 1)
        )

    calls: list = []
    with pytest.raises(CheckRequired, match="시간대 없는"):
        FW.check(cfg, W1, naive_second)
    assert sorted(os.listdir(wdir(cfg, W1))) == ["1.json"]
    assert FR.view(cfg.root, W1)["state"] == "interrupted"


def test_interrupted_same_input_is_sealed_at_retry_time(tmp_path):
    cfg = setup(tmp_path, "2026-12-11")
    _interrupt(cfg)
    r = FW.check(cfg, W1, clk("2026-12-14T08:30:00", "2026-12-14T08:30:01"))
    assert r["result"] == "sealed_retry" and r["n"] == 1 and r["state"] == "report_wait"
    seal = json.loads((wdir(cfg, W1) / "1.seal.json").read_text())
    assert seal["at"].startswith("2026-12-14T08:30:01")
    again = FW.check(cfg, W1, clk("2026-12-14T08:31:00"))
    assert again["result"] == "already"


def test_interrupted_changed_board_is_new_attempt(tmp_path):
    cfg = setup(tmp_path, "2026-12-11")
    _interrupt(cfg)
    refresh(cfg, "2026-12-11", fetch="2026-12-13T00:00:00+00:00")
    r = FW.check(cfg, W1, clk("2026-12-13T10:00:00"))
    assert r["n"] == 2 and r["state"] == "report_wait"
    assert sorted(os.listdir(wdir(cfg, W1))) == ["1.json", "2.json", "2.seal.json"]
    body2 = json.loads((wdir(cfg, W1) / "2.json").read_text())
    assert body2["prev"]["why"] == "중단 · 자료판 다름"


def test_attempt_chain_hash_is_checked(tmp_path):
    cfg = setup(tmp_path, "2026-12-10")
    FW.check(cfg, W1, clk("2026-12-12T08:00:00"))
    refresh(cfg, "2026-12-11")
    FW.check(cfg, W1, clk("2026-12-12T10:00:00"))
    d = wdir(cfg, W1)
    _dump(d / "2.json", lambda o: o["prev"].update(sha256="a" * 64))
    _dump(
        d / "2.seal.json",
        lambda o: o.update(body_sha256=FR.sha((d / "2.json").read_bytes())),
    )
    with pytest.raises(CheckRequired, match="시도 사슬"):
        FR.view(cfg.root, W1)


# ── 손상 · 엄격 읽기 ───────────────────────────────────────────────────────


def _two_weeks(tmp: Path) -> FW.FConfig:
    cfg = setup(tmp, "2026-12-18", path={**J26, "2026-12-11": 1000.0})
    FW.check(cfg, W1, clk("2026-12-19T10:00:00"))
    FW.check(cfg, W2, clk("2026-12-19T10:01:00"))
    return cfg


def _days_sha(ds) -> str:
    """적용한 거래일 집합 해시(기록 칸 days_sha256 와 같은 계산)."""
    return FR.sha(dumps(sorted(ds)))


def _dump(p: Path, edit) -> None:
    o = json.loads(p.read_text())
    edit(o)
    p.write_bytes(dumps(o))


DAMAGE = {
    "body_bytes": lambda d: (d / "1.json").write_bytes(
        (d / "1.json").read_bytes() + b" "
    ),
    "body_status": lambda d: _dump(d / "1.json", lambda o: o.update(status="no_data")),
    "seal_at": lambda d: _dump(
        d / "1.seal.json", lambda o: o.update(at="2026-12-01T00:00:00.000000+09:00")
    ),
    "seal_missing_body": lambda d: (d / "1.json").unlink(),
    "extra_file": lambda d: (d / "note.txt").write_text("x"),
    "symlink": lambda d: (d / "1.json").unlink()
    or os.symlink(d / "1.seal.json", d / "1.json"),
    "report_on_not_met": lambda d: (d / "report.json").write_bytes(b"{}"),
    "zero_number": lambda d: (d / "01.json").write_bytes((d / "1.json").read_bytes()),
}


@pytest.mark.parametrize("name", sorted(DAMAGE))
def test_damage_in_one_week_marks_only_that_week(tmp_path, name):
    cfg = _two_weeks(tmp_path)
    DAMAGE[name](wdir(cfg, W1))
    views = {v["monday"]: v for v in FR.all_views(cfg.root, None)}
    assert views["2026-12-07"]["state"] == "damaged" and views["2026-12-07"]["error"]
    assert views["2026-12-14"]["state"] == "not_met"
    with pytest.raises(CheckRequired, match="손상"):
        FW.check(cfg, W1, clk("2026-12-20T10:00:00"))


def test_damage_blocks_later_weeks_but_not_earlier(tmp_path):
    cfg = _two_weeks(tmp_path)
    DAMAGE["body_bytes"](wdir(cfg, W1))
    refresh(cfg, "2026-12-25", path={**J26, "2026-12-11": 1000.0})
    with pytest.raises(CheckRequired, match="앞 주 기록 손상"):
        FW.check(cfg, date(2026, 12, 21), clk("2026-12-26T10:00:00"))
    assert not wdir(cfg, date(2026, 12, 21)).exists()
    (tmp_path / "x").mkdir()
    cfg2 = setup(tmp_path / "x", "2026-12-18", path={**J26, "2026-12-11": 1000.0})
    FW.check(cfg2, W2, clk("2026-12-19T10:00:00"))
    DAMAGE["body_bytes"](wdir(cfg2, W2))
    r = FW.check(
        cfg2, W1, clk("2026-12-19T10:01:00")
    )  # 뒤 주 손상은 앞 주 소급 기록을 막지 않음
    assert r["result"] == "written" and r["state"] == "not_met"


def test_unknown_entry_in_weeks_folder_stops_everything(tmp_path):
    cfg = _two_weeks(tmp_path)
    (cfg.root / "weeks" / "2026-12-08").mkdir()
    with pytest.raises(CheckRequired, match="모르는 자리"):
        FR.all_views(cfg.root, None)


def test_oversized_and_non_canonical_body_are_damage(tmp_path, monkeypatch):
    cfg = _two_weeks(tmp_path)
    monkeypatch.setattr(FR, "MAX_BYTES", 10)
    assert FR.all_views(cfg.root, None)[0]["error"].endswith("크기 초과")
    monkeypatch.undo()
    p = wdir(cfg, W1) / "1.json"
    p.write_bytes(json.dumps(json.loads(p.read_text())).encode())
    assert "정규 형식" in FR.all_views(cfg.root, None)[0]["error"]


def test_reader_recomputes_classification_even_with_matching_seal(tmp_path):
    cfg = setup(tmp_path, "2026-12-11")
    FW.check(cfg, W1, clk("2026-12-12T10:00:00"))
    d = wdir(cfg, W1)
    _dump(d / "1.json", lambda o: o["cls"].update(low=800.0))
    _dump(
        d / "1.seal.json",
        lambda o: o.update(body_sha256=FR.sha((d / "1.json").read_bytes())),
    )
    with pytest.raises(CheckRequired, match="분류가 쓴 코스피로 다시 낸 값과 다름"):
        FR.view(cfg.root, W1)


def test_reader_rejects_shape_errors_as_damage(tmp_path, monkeypatch):
    cfg = setup(tmp_path, "2026-12-11")
    FW.check(cfg, W1, clk("2026-12-12T10:00:00"))
    d = wdir(cfg, W1)
    _dump(d / "1.json", lambda o: o["planned"].update(days=5))
    _dump(
        d / "1.seal.json",
        lambda o: o.update(body_sha256=FR.sha((d / "1.json").read_bytes())),
    )
    with pytest.raises(CheckRequired, match="예정 10거래일"):
        FR.view(cfg.root, W1)

    def boom(*a):
        raise TypeError("예상 못 한 오류")

    monkeypatch.setattr(FR, "planned_ok", boom)
    with pytest.raises(CheckRequired, match=r"모양 다름\(TypeError\)"):
        FR.view(cfg.root, W1)


def test_empty_week_folder_is_no_record(tmp_path):
    cfg = setup(tmp_path, "2026-12-11")
    wdir(cfg, W1).mkdir(parents=True)
    assert FR.view(cfg.root, W1)["state"] == "none"
    assert FW.check(cfg, W1, clk("2026-12-12T10:00:00"))["state"] == "report_wait"


# ── 채점 ────────────────────────────────────────────────────────────────────

AX = [
    "2026-12-14",
    "2026-12-15",
    "2026-12-16",
    "2026-12-17",
    "2026-12-18",
    "2026-12-21",
    "2026-12-22",
    "2026-12-23",
    "2026-12-24",
    "2026-12-28",
]
OPN = [100.0, 102.0, 101.0, 99.0, 98.0, 97.0, 99.5, 101.5, 103.0, 104.0]
CLS = [101.0, 100.5, 99.0, 98.5, 97.5, 98.0, 100.0, 102.0, 103.5, 105.0]
PRICES = {d: (o, c, SRC, FETCH) for d, o, c in zip(AX, OPN, CLS)}


def expected(d0: int) -> tuple[float, float]:
    units = 100 / 1.002 / OPN[d0 - 1]
    vals = [100.0] + [100.0 if d < d0 else units * CLS[d - 1] for d in range(1, 10)]
    vals.append(units * CLS[9] * 0.998)
    peak, worst = vals[0], 0.0
    for v in vals:
        peak = max(peak, v)
        worst = min(worst, v / peak - 1)
    return vals[-1] / 100 - 1, worst


def test_score_hand_calculation_and_done_is_final(tmp_path):
    cfg = forward_case(tmp_path)
    refresh(cfg, "2026-12-28", etf_over=PRICES)
    r = FS.score(cfg, clk("2026-12-29T10:00:00"))
    assert r["result"] == "written" and r["state"] == "done" and r["axis"] == AX
    t = r["result_table"]
    for c, d0 in (("now", 1), ("wait", 6)):
        ret, mdd = expected(d0)
        assert abs(t[c]["ret"] - ret) < 1e-12 and abs(t[c]["mdd"] - mdd) < 1e-12
    assert abs(t["diff_ret"] - (expected(1)[0] - expected(6)[0])) < 1e-12
    assert t["entry_open"] == {"now": 100.0, "wait": 97.0} and t["exit_close"] == 105.0
    assert r["label"] == "PC 시세 동일 수집판 가격 손익 모의" and r["board"] == [
        [SRC, FETCH]
    ]
    assert r["rows"][0] == ["2026-12-14", 100.0, 101.0, SRC, FETCH]
    link = r["link"]
    v = FR.view(cfg.root, W1)
    assert (
        link["body_sha256"] == v["last"]["body_sha"]
        and link["report_sha256"] == v["report_sha"]
    )
    again = FS.score(cfg, clk("2026-12-30T10:00:00"))
    assert again["result"] == "already" and os.listdir(
        cfg.root / "score" / "2026-12-07"
    ) == ["1.json"]
    assert "바로 진입" in CLI.score_line(r)


def test_score_not_yet_writes_nothing(tmp_path):
    cfg = forward_case(tmp_path)
    refresh(
        cfg,
        "2026-12-24",
        etf_over={
            d: p for d, p in _board("2026-12-24T15:00:00Z").items() if d <= "2026-12-24"
        },
    )
    r = FS.score(cfg, clk("2026-12-26T10:00:00"))  # 12/25 휴장 · 12/28 행 전
    assert r["result"] == "not_yet" and not (cfg.root / "score").exists()


def test_score_missing_etf_row_holds_without_shifting_days(tmp_path):
    cfg = forward_case(tmp_path)
    del_px = {d: p for d, p in PRICES.items() if d != "2026-12-16"}
    refresh(cfg, "2026-12-28", etf_over=del_px, etf_drop=("2026-12-16",))
    r = FS.score(cfg, clk("2026-12-29T10:00:00"))
    assert r["state"] == "held" and r["axis"] == AX and r["rows"][2] is None
    assert r["problems"] == ["2026-12-16 069500 행 없음(결측)"]


def test_score_mixed_board_holds_then_rescores_as_new_attempt(tmp_path):
    cfg = forward_case(tmp_path)
    mixed = dict(PRICES)
    mixed["2026-12-15"] = (102.0, 100.5, SRC, "2026-12-16T00:00:00+00:00")
    refresh(cfg, "2026-12-28", etf_over=mixed)
    r = FS.score(cfg, clk("2026-12-29T10:00:00"))
    assert r["state"] == "held" and "한 수신판 아님" in r["problems"][0]
    first = (cfg.root / "score" / "2026-12-07" / "1.json").read_bytes()
    refresh(cfg, "2026-12-28", etf_over=PRICES)
    r2 = FS.score(cfg, clk("2026-12-30T10:00:00"))
    assert r2["n"] == 2 and r2["state"] == "done"
    rec = json.loads((cfg.root / "score" / "2026-12-07" / "2.json").read_text())
    assert rec["prev"] == {"n": 1, "sha256": FR.sha(first), "why": "보류 뒤 재채점"}
    assert (cfg.root / "score" / "2026-12-07" / "1.json").read_bytes() == first


@pytest.mark.parametrize("bad, other", [(None, "None"), ("", SRC)])
def test_score_board_source_must_be_text(tmp_path, bad, other):
    """출처 없음(NULL) · 빈 글자는 같은 수신판인지 알 수 없음(NULL 과 'None' 이 묶이던 반례 · 반박 검토)."""
    cfg = forward_case(tmp_path)
    px = {d: (o, c, other, FETCH) for d, (o, c, _, _) in PRICES.items()}
    px["2026-12-14"] = (PRICES["2026-12-14"][0], PRICES["2026-12-14"][1], bad, FETCH)
    refresh(cfg, "2026-12-28", etf_over=px)
    r = FS.score(cfg, clk("2026-12-29T10:00:00"))
    assert r["state"] == "held"
    assert f"2026-12-14 069500 출처를 읽을 수 없음({bad!r})" in r["problems"]


def test_score_without_forward_case(tmp_path):
    cfg = setup(tmp_path, "2026-12-11")
    assert FS.score(cfg, clk("2026-12-29T10:00:00"))["result"] == "no_case"
    FW.check(cfg, W1, clk("2026-12-14T09:00:00"))  # 개장 뒤 확인
    assert FS.score(cfg, clk("2026-12-29T10:00:00"))["result"] == "no_case"


def test_score_record_damage_and_link_change_are_check_required(tmp_path):
    cfg = forward_case(tmp_path)
    refresh(cfg, "2026-12-28", etf_over=PRICES)
    FS.score(cfg, clk("2026-12-29T10:00:00"))
    p = cfg.root / "score" / "2026-12-07" / "1.json"
    good = p.read_bytes()
    _dump(p, lambda o: o["result"]["now"].update(ret=0.5))
    with pytest.raises(CheckRequired, match="다시 낸 값과 다름"):
        FS.score(cfg, clk("2026-12-30T10:00:00"))
    p.write_bytes(good)
    _dump(p, lambda o: o["link"].update(report_at="2026-12-12T10:04:00.000000+09:00"))
    with pytest.raises(CheckRequired, match="전향 기록 연결"):
        FS.score(cfg, clk("2026-12-30T10:00:00"))
    p.write_bytes(good)
    (cfg.root / "score" / "2026-12-14").mkdir()
    with pytest.raises(
        CheckRequired,
        match=r"밖 자리 — 2026-12-14 채점 기록 0건\(마지막 = 없음\(연결 확인 못 함\)\) · 그 주 판단 기록 없음",
    ):
        FS.score(cfg, clk("2026-12-30T10:00:00"))


def test_score_rechecks_forward_record_before_scoring(tmp_path):
    cfg = forward_case(tmp_path)
    refresh(cfg, "2026-12-28", etf_over=PRICES)
    _dump(wdir(cfg, W1) / "report.json", lambda o: o.update(seal_sha256="0" * 64))
    with pytest.raises(CheckRequired, match="손상"):
        FS.score(cfg, clk("2026-12-29T10:00:00"))
    assert not (cfg.root / "score").exists()


def test_score_chain_hash_is_checked(tmp_path):
    cfg = forward_case(tmp_path)
    mixed = dict(PRICES)
    mixed["2026-12-15"] = (102.0, 100.5, SRC, "2026-12-16T00:00:00+00:00")
    refresh(cfg, "2026-12-28", etf_over=mixed)
    FS.score(cfg, clk("2026-12-29T10:00:00"))
    refresh(cfg, "2026-12-28", etf_over=PRICES)
    FS.score(cfg, clk("2026-12-30T10:00:00"))
    _dump(
        cfg.root / "score" / "2026-12-07" / "2.json",
        lambda o: o["prev"].update(sha256="b" * 64),
    )
    with pytest.raises(CheckRequired, match="^2026-12-07 주 채점 2번 앞 시도 사슬$"):
        FS.score(cfg, clk("2026-12-31T10:00:00"))


def test_no_new_score_attempt_after_done(tmp_path):
    cfg = _scored(tmp_path)
    d = _s1(cfg).parent
    raw1 = _s1(cfg).read_bytes()
    (d / "2.json").write_bytes(raw1)
    prev = {"n": 1, "sha256": FR.sha(raw1), "why": FS.WHY}
    _dump(d / "2.json", lambda o: o.update(n=2, prev=prev))  # 사슬은 맞음 · 1번 = 완료
    with pytest.raises(CheckRequired, match="^2026-12-07 주 채점 1번 뒤 새 시도 불가$"):
        FS.score(cfg, clk("2026-12-30T10:00:00"))


def test_score_holds_when_kospi_axis_misses_a_listed_day(tmp_path):
    cfg = forward_case(tmp_path)
    kos, etf = market("2026-12-29", J26, etf_over=PRICES)
    kos.pop("2026-12-16")  # 목록 거래일인데 코스피 행이 빠짐 → 축이 하루 밀리면 안 됨
    write_db(cfg.market_db, kos, etf)
    r = FS.score(cfg, clk("2026-12-30T10:00:00"))
    assert r["state"] == "held" and "2026-12-16" not in r["axis"]
    assert "2026-12-16 거래일 목록에 있는데 코스피 행 없음" in r["problems"]


# ── 채점 확정 종가(F2) · 일정 변경 기록(F4) ─────────────────────────────────


def _board(at: str, over=None) -> dict:
    px = {d: (o, c, SRC, at) for d, o, c in zip(AX, OPN, CLS)}
    px.update(over or {})
    return px


def test_score_intraday_board_holds_then_settled_close_is_scored(tmp_path):
    cfg = forward_case(tmp_path)
    mid = "2026-12-28T05:00:00Z"  # 12/28 14:00 KST(장중) · 코스피 12/28 행도 장중
    refresh(cfg, "2026-12-28", etf_over=_board(mid), fetch=mid, kat={"2026-12-28": mid})
    r = FS.score(cfg, clk("2026-12-28T15:00:00"))
    assert r["state"] == "held" and r["problems"] == [
        "10일째(2026-12-28)가 끝나기 전에 받은 수신판(2026-12-28T05:00:00Z · 확정 종가 아님)"
    ]
    over = {"2026-12-28": (104.0, 115.0, SRC, FETCH)}
    refresh(cfg, "2026-12-28", etf_over=_board(FETCH, over))
    r2 = FS.score(cfg, clk("2026-12-29T10:00:00"))
    assert r2["n"] == 2 and r2["state"] == "done"
    assert r2["result_table"]["exit_close"] == 115.0


@pytest.mark.parametrize(
    "at, want", [("2026-12-28T14:59:59Z", "held"), ("2026-12-28T15:00:00Z", "done")]
)
def test_score_board_must_be_received_after_day_10(tmp_path, at, want):
    cfg = forward_case(tmp_path)
    refresh(cfg, "2026-12-28", etf_over=_board(at), fetch=at)
    r = FS.score(cfg, clk("2026-12-29T10:00:00"))
    assert r["state"] == want


def test_score_unreadable_board_time_stops_before_write(tmp_path):
    cfg = forward_case(tmp_path)
    refresh(cfg, "2026-12-28", etf_over=_board("not-a-time"))
    with pytest.raises(CheckRequired, match="받은 시각을 읽을 수 없음"):
        FS.score(cfg, clk("2026-12-29T10:00:00"))
    assert not (cfg.root / "score").exists()


def test_score_reader_rejects_done_record_with_unsettled_board(tmp_path):
    cfg = forward_case(tmp_path)
    refresh(cfg, "2026-12-28", etf_over=PRICES)
    FS.score(cfg, clk("2026-12-29T10:00:00"))
    late = "2026-12-28T05:00:00Z"

    def edit(o):
        for x in o["rows"]:
            x[4] = late
        o["board"] = [[SRC, late]]

    _dump(cfg.root / "score" / "2026-12-07" / "1.json", edit)
    with pytest.raises(CheckRequired, match="확정 종가"):
        FS.score(cfg, clk("2026-12-30T10:00:00"))


def test_score_reader_rejects_board_received_after_requested_time(tmp_path):
    cfg = forward_case(tmp_path)
    refresh(cfg, "2026-12-28", etf_over=PRICES)
    FS.score(cfg, clk("2026-12-29T10:00:00"))
    later = "2026-12-30T00:00:00Z"  # 확정 종가지만 채점 요청 시각 뒤

    def edit(o):
        for x in o["rows"]:
            x[4] = later
        o["board"] = [[SRC, later]]

    _dump(cfg.root / "score" / "2026-12-07" / "1.json", edit)
    with pytest.raises(CheckRequired, match="확인 시각에 받은 수신판"):
        FS.score(cfg, clk("2026-12-31T10:00:00"))


def test_score_reader_rejects_done_record_without_text_source(tmp_path):
    cfg = forward_case(tmp_path)
    refresh(cfg, "2026-12-28", etf_over=PRICES)
    FS.score(cfg, clk("2026-12-29T10:00:00"))

    def edit(o):
        for x in o["rows"]:
            x[3] = None
        o["board"] = [["None", FETCH]]

    _dump(cfg.root / "score" / "2026-12-07" / "1.json", edit)
    with pytest.raises(CheckRequired, match="출처"):
        FS.score(cfg, clk("2026-12-31T10:00:00"))


AX2 = [d for d in AX if d != "2026-12-16"] + ["2026-12-29"]


def _calendar_drops_1216(tmp: Path) -> FW.FConfig:
    cfg = forward_case(tmp)
    (cfg.cal_dir / "krx_trading_days_2026.csv").write_text(
        "date\n"
        + "\n".join(d for d in DAYS if d.startswith("2026") and d != "2026-12-16")
        + "\n"
    )
    b29 = "2026-12-29T15:00:00Z"  # 12/30 00:00 KST 한 수신판
    px = {d: (o, c, SRC, b29) for d, o, c in zip(AX2, OPN, CLS)}
    refresh(cfg, "2026-12-29", drop=("2026-12-16",), etf_over=px)
    return cfg


def test_score_records_calendar_change_after_confirmation(tmp_path):
    cfg = _calendar_drops_1216(tmp_path)
    r = FS.score(cfg, clk("2026-12-30T10:00:00"))
    assert r["state"] == "done" and r["axis"] == AX2
    sch = r["schedule"]
    assert sch["planned"] == AX and sch["calendar_changed"] is True
    assert sch["changes"] == [
        {"day": "2026-12-16", "change": "dropped", "why": FS.DROP["list"]},
        {"day": "2026-12-29", "change": "added", "why": FS.ADD["late"]},
    ]
    rec = json.loads((cfg.root / "score" / "2026-12-07" / "1.json").read_text())
    body = FR.view(cfg.root, W1)["last"]["body"]
    assert rec["calendar"]["years"] == [2026]
    no16 = [d for d in DAYS if d.startswith("2026") and d != "2026-12-16"]
    assert rec["calendar"]["days_sha256"] == _days_sha(no16)
    assert body["calendar"]["days_sha256"] == _days_sha(
        DAYS[: DAYS.index("2027-01-04")]
    )
    assert r["result_table"]["exit_close"] == 105.0 and r["rows"][-1][0] == "2026-12-29"
    assert "일정 변경 2건" in CLI.score_line(r)


def test_score_calendar_record_is_the_list_applied(tmp_path, monkeypatch):
    """검증자 재현(F9): 12/16 을 뺀 목록을 읽은 직후 원래 목록으로 바꿔도 기록 = 적용한 목록."""
    cfg = _calendar_drops_1216(tmp_path)
    f = cfg.cal_dir / "krx_trading_days_2026.csv"
    full = "date\n" + "\n".join(d for d in DAYS if d.startswith("2026")) + "\n"
    real = FW.CAL.load_calendar

    def swap(d):
        cal = real(d)
        f.write_text(full)
        return cal

    monkeypatch.setattr(FW.CAL, "load_calendar", swap)
    r = FS.score(cfg, clk("2026-12-30T10:00:00"))
    assert r["state"] == "done" and r["axis"] == AX2
    assert r["schedule"]["calendar_changed"] is True
    rec = json.loads((cfg.root / "score" / "2026-12-07" / "1.json").read_text())
    no16 = [d for d in DAYS if d.startswith("2026") and d != "2026-12-16"]
    assert rec["calendar"]["days_sha256"] == _days_sha(no16)
    assert FS.score(cfg, clk("2026-12-30T10:01:00"))["result"] == "already"


def test_score_unchanged_schedule_has_no_changes(tmp_path):
    cfg = forward_case(tmp_path)
    refresh(cfg, "2026-12-28", etf_over=PRICES)
    r = FS.score(cfg, clk("2026-12-29T10:00:00"))
    assert r["schedule"]["changes"] == [] and r["schedule"]["calendar_changed"] is False
    assert "일정 변경" not in CLI.score_line(r)


def test_score_non_list_year_inferred_holiday_in_window(tmp_path):
    mon = date(2027, 1, 18)
    cfg = setup(tmp_path, "2027-01-22", path=J27)
    r = FW.check(cfg, mon, clk("2027-01-23T10:00:00"))
    FW.report(
        cfg,
        mon,
        kst("2027-01-23T10:05:00"),
        "c",
        r["body_sha256"],
        r["seal_sha256"],
        clk("2027-01-23T10:06:00"),
    )
    plan = r["planned"]["days"]
    ax = [d for d in plan if d != "2027-01-27"] + ["2027-02-08"]
    b = "2027-02-08T15:00:00Z"  # 2/9 00:00 KST 한 수신판
    px = {d: (o, c, SRC, b) for d, o, c in zip(ax, OPN, CLS)}
    refresh(cfg, "2027-02-08", path=J27, drop=("2027-01-27",), etf_over=px)
    s = FS.score(cfg, clk("2027-02-09T10:00:00"))
    assert s["state"] == "done" and s["axis"] == ax
    assert s["schedule"]["changes"] == [
        {"day": "2027-01-27", "change": "dropped", "why": FS.DROP["hol"]},
        {"day": "2027-02-08", "change": "added", "why": FS.ADD["late"]},
    ]
    assert s["schedule"]["calendar_changed"] is False


# ── 실제 개장(F7) — 세 명령이 같은 함수(FR.opened)로 · 지금 증거(거래일 · 시세 행) ──


def _list_without(cfg: FW.FConfig, *gone: str) -> str:
    """2026 거래일 목록에서 날짜를 빼고 원래 내용을 돌려준다."""
    f = cfg.cal_dir / "krx_trading_days_2026.csv"
    full = f.read_text()
    f.write_text("".join(x for x in full.splitlines(True) if x.strip() not in gone))
    return full


def _wait_week(tmp: Path, check_at: str, *gone: str) -> tuple:
    cfg = setup(tmp, "2026-12-11")
    full = _list_without(cfg, *gone)
    r = FW.check(cfg, W1, clk(check_at))
    return cfg, full, r


def _report(cfg, r, at: str, now: str) -> dict:
    return FW.report(
        cfg, W1, kst(at), "c", r["body_sha256"], r["seal_sha256"], clk(now)
    )


@pytest.mark.parametrize(
    "report_at, want",
    [
        ("2026-12-14T08:59:59", "forward"),
        ("2026-12-14T09:00:00", "after_open"),
        ("2026-12-14T09:40:00", "after_open"),
    ],
)
def test_list_changed_before_report_moves_open_for_report(tmp_path, report_at, want):
    cfg, full, r = _wait_week(tmp_path, "2026-12-13T10:00:00", "2026-12-14")
    assert r["open_at"].startswith("2026-12-15T09:00") and r["state"] == "report_wait"
    (cfg.cal_dir / "krx_trading_days_2026.csv").write_text(full)  # 보고 전 12/14 추가
    rep = _report(cfg, r, report_at, report_at)
    assert rep["state"] == want and rep["opened"].startswith("2026-12-14T09:00")
    refresh(cfg, "2026-12-18", path={**J26, "2026-12-14": 1000.0})
    w2 = FW.check(cfg, W2, clk("2026-12-19T10:00:00"))
    assert w2["result"] == ("already_forward" if want == "forward" else "written")


def test_market_row_on_unlisted_day_moves_open(tmp_path):
    cfg, _, r = _wait_week(tmp_path, "2026-12-13T10:00:00", "2026-12-14")
    refresh(
        cfg, "2026-12-14"
    )  # 목록에 없는 12/14 에 코스피 · 069500 행(12/15 00:00 받음)
    rep = _report(cfg, r, "2026-12-14T09:40:00", "2026-12-15T10:00:00")
    assert rep["state"] == "after_open" and rep["opened"].startswith("2026-12-14T09:00")


def test_evidence_after_report_turns_forward_into_after_open_everywhere(tmp_path):
    cfg, full, r = _wait_week(tmp_path, "2026-12-14T08:50:00", "2026-12-14")
    assert _report(cfg, r, "2026-12-14T09:40:00", "2026-12-14T09:41:00")["state"] == (
        "forward"  # 보고 때 증거 = 목록 · 행 모두 12/14 없음 → 예정 12/15
    )
    (cfg.cal_dir / "krx_trading_days_2026.csv").write_text(full)
    refresh(cfg, "2026-12-28", etf_over=PRICES)
    assert FS.score(cfg, clk("2026-12-29T10:00:00"))["result"] == "no_case"
    assert not (cfg.root / "score").exists()
    w2 = FW.check(cfg, W2, clk("2026-12-29T10:01:00"))  # 첫 사례로 막지 않음
    assert w2["result"] == "written" and w2["monday"] == "2026-12-14"
    v = FR.view(cfg.root, W1, FW.evidence(cfg, kst("2026-12-29T10:02:00")))
    assert v["state"] == "after_open"


@pytest.mark.parametrize(
    "check_at, report_at", [("2026-12-13T10:00:00", "2026-12-13T10:05:00")]
)
def test_report_before_real_open_scores_with_added_first_day(
    tmp_path, check_at, report_at
):
    cfg, full, r = _wait_week(tmp_path, check_at, "2026-12-14")
    assert _report(cfg, r, report_at, report_at)["state"] == "forward"
    (cfg.cal_dir / "krx_trading_days_2026.csv").write_text(full)
    refresh(cfg, "2026-12-28", etf_over=PRICES)
    s = FS.score(cfg, clk("2026-12-29T10:00:00"))
    assert s["state"] == "done" and s["axis"] == AX
    assert {"day": "2026-12-14", "change": "added", "why": FS.ADD["new"]} in (
        s["schedule"]["changes"]
    )


def test_scored_case_made_void_by_later_trading_day_is_check_required(tmp_path):
    """검증자 재현(F8): 예정 12/15 로 채점 완료 → 목록에 12/14 추가 → 개장 뒤 확인 · score 는 무효를 알림."""
    cfg, full, r = _wait_week(tmp_path, "2026-12-12T10:00:00", "2026-12-14")
    assert _report(cfg, r, "2026-12-14T09:40:00", "2026-12-14T09:41:00")["state"] == (
        "forward"
    )
    ax = AX[1:] + ["2026-12-29"]
    b = "2026-12-29T15:00:00Z"
    px = {d: (o, c, SRC, b) for d, o, c in zip(ax, OPN, CLS)}
    refresh(cfg, "2026-12-29", drop=("2026-12-14",), etf_over=px)
    s = FS.score(cfg, clk("2026-12-30T10:00:00"))
    assert s["state"] == "done" and s["axis"] == ax
    (cfg.cal_dir / "krx_trading_days_2026.csv").write_text(full)  # 12/14 거래일로 정정
    assert FW.check(cfg, W1, clk("2026-12-30T10:01:00"))["state"] == "after_open"
    files = {p: p.read_bytes() for p in (cfg.root / "score").rglob("*.json")}
    want = (
        r"밖 자리 — 2026-12-07 채점 기록 1건\(마지막 = 완료\) · 그 주는 지금 after_open"
        r"\(실제 개장 2026-12-14T09:00.*\) → 채점 무효 · 기록은 그대로 둠"
    )
    with pytest.raises(CheckRequired, match=want):
        FS.score(cfg, clk("2026-12-30T10:02:00"))
    assert {p: p.read_bytes() for p in (cfg.root / "score").rglob("*.json")} == files
    assert CLI.main(["score"], cfg, clk("2026-12-30T10:03:00")) == 2


def _scored(tmp: Path) -> FW.FConfig:
    cfg = forward_case(tmp)
    refresh(cfg, "2026-12-28", etf_over=PRICES)
    assert FS.score(cfg, clk("2026-12-29T10:00:00"))["state"] == "done"
    return cfg


def _bad_score(o):
    o["status"] = "weird"


SCORED_WEEK_BROKEN = {  # 채점한 주의 판단 기록이 깨짐 → score 는 채점 자리 상태와 함께 멈춤(반박 검토)
    "body_bytes": (
        lambda cfg: (wdir(cfg, W1) / "1.json").write_bytes(
            (wdir(cfg, W1) / "1.json").read_bytes() + b" "
        ),
        r"첫 전향 사례를 정할 수 없음\(앞 주 기록 손상.*\) — 2026-12-07 채점 기록 1건"
        r"\(마지막 = 완료\(연결 확인 못 함\)\) · 그 주 판단 기록 손상\(.*\) → 채점 유효 여부",
    ),
    "report_gone": (
        lambda cfg: (wdir(cfg, W1) / "report.json").unlink(),
        r"밖 자리 — 2026-12-07 채점 기록 1건\(마지막 = 완료\(연결 확인 못 함\)\)"
        r" · 그 주는 지금 report_wait\(.*\) → 채점 무효",
    ),
    "weeks_unknown": (
        lambda cfg: (cfg.root / "weeks" / ".DS_Store").write_bytes(b""),
        r"첫 전향 사례를 정할 수 없음\(weeks 에 모르는 자리.*\) — 2026-12-07 채점 기록 1건"
        r"\(마지막 = 완료\(연결 확인 못 함\)\) · 판단 기록 전체를 읽을 수 없음",
    ),
    "score_status_too": (
        lambda cfg: (
            (wdir(cfg, W1) / "report.json").unlink(),
            _dump(cfg.root / "score" / "2026-12-07" / "1.json", _bad_score),
        ),
        r"2026-12-07 채점 기록 읽기 실패\(2026-12-07 주 채점 1번 상태\) · 그 주는 지금 report_wait",
    ),
}


@pytest.mark.parametrize("name", sorted(SCORED_WEEK_BROKEN))
def test_scored_week_with_broken_decision_record_still_reports_score(tmp_path, name):
    cfg = _scored(tmp_path)
    breaking, want = SCORED_WEEK_BROKEN[name]
    breaking(cfg)
    files = {p: p.read_bytes() for p in (cfg.root / "score").rglob("*.json")}
    with pytest.raises(CheckRequired, match=want):
        FS.score(cfg, clk("2026-12-30T10:00:00"))
    assert {p: p.read_bytes() for p in (cfg.root / "score").rglob("*.json")} == files


# ── 채점 안내는 어떤 손상 조합에서도 멈춘 이유 · 주 · 파일(번호) · 사유를 남김(F10) ──────────
CAN_LOCK = hasattr(os, "geteuid") and os.geteuid() != 0  # root 는 권한을 무시함
DEEP = b"[" * 100_000 + b"]" * 100_000  # json 해독 깊이 초과(RecursionError)


def _s1(cfg: FW.FConfig) -> Path:
    return cfg.root / "score" / "2026-12-07" / "1.json"


def _raw_token(p: Path, key: str, token: bytes) -> None:
    """정규 형식 그대로 두고 한 칸 값만 JSON 밖 글자로 바꿈."""
    o = json.loads(p.read_text())
    o[key] = "__TOKEN__"
    raw = dumps(o)
    assert raw.count(b'"__TOKEN__"') == 1
    p.write_bytes(raw.replace(b'"__TOKEN__"', token))


def _shut(paths: list) -> None:
    for x in paths:
        os.chmod(x, 0)


def _open_again(paths: list) -> None:
    for x in reversed(paths):
        os.chmod(x, 0o700 if x.is_dir() else 0o600)


DECISION_BROKEN = {  # 판단 기록 손상: (고침, 권한 닫을 자리, 머리, 판단 쪽 꼬리)
    "body_bytes": (
        lambda cfg: (wdir(cfg, W1) / "1.json").write_bytes(
            (wdir(cfg, W1) / "1.json").read_bytes() + b" "
        ),
        None,
        r"첫 전향 사례를 정할 수 없음\(앞 주 기록 손상\(\['2026-12-07 주 1번 본문 바이트가"
        r" 정규 형식과 다름'\]\)\) — ",
        r" · 그 주 판단 기록 손상\(2026-12-07 주 1번 본문 바이트가 정규 형식과 다름\)"
        r" → 채점 유효 여부를 정할 수 없음 · 기록은 그대로 둠",
    ),
    "body_deep": (
        lambda cfg: (wdir(cfg, W1) / "1.json").write_bytes(DEEP),
        None,
        r"첫 전향 사례를 정할 수 없음\(앞 주 기록 손상\(\['2026-12-07 주 1번 본문 JSON 아님'\]\)\) — ",
        r" · 그 주 판단 기록 손상\(2026-12-07 주 1번 본문 JSON 아님\) → 채점 유효 여부를 정할 수 없음",
    ),
    "body_inf": (
        lambda cfg: _raw_token(wdir(cfg, W1) / "1.json", "holidays", b"-1e400"),
        None,
        r"첫 전향 사례를 정할 수 없음\(앞 주 기록 손상\(\['2026-12-07 주 1번 본문 JSON 아님'\]\)\) — ",
        r" · 그 주 판단 기록 손상\(2026-12-07 주 1번 본문 JSON 아님\) → 채점 유효 여부를 정할 수 없음",
    ),
    "report_gone": (
        lambda cfg: (wdir(cfg, W1) / "report.json").unlink(),
        None,
        r"score 에 첫 전향 사례 주 밖 자리 — ",
        r" · 그 주는 지금 report_wait\(실제 개장 .*\) → 채점 무효 · 기록은 그대로 둠",
    ),
    "weeks_unknown": (
        lambda cfg: (cfg.root / "weeks" / ".DS_Store").write_bytes(b""),
        None,
        r"첫 전향 사례를 정할 수 없음\(weeks 에 모르는 자리: \.DS_Store\) — ",
        r" · 판단 기록 전체를 읽을 수 없음 → 채점 유효 여부를 정할 수 없음",
    ),
    "week_dir_shut": (
        lambda cfg: None,
        lambda cfg: [wdir(cfg, W1)],
        r"첫 전향 사례를 정할 수 없음\(앞 주 기록 손상\(\['\S*weeks/2026-12-07 목록 읽기 실패"
        r"\(PermissionError\)'\]\)\) — ",
        r" · 그 주 판단 기록 손상\(\S*weeks/2026-12-07 목록 읽기 실패\(PermissionError\)\)"
        r" → 채점 유효 여부를 정할 수 없음",
    ),
}
SCORE_BROKEN = {  # 채점 파일 손상: (고침, 권한 닫을 자리, 그 자리 읽기 실패 사유)
    "status_list": (
        lambda cfg: _dump(_s1(cfg), lambda o: o.update(status=[])),
        None,
        r"2026-12-07 주 채점 1번 상태",
    ),
    "status_dict": (
        lambda cfg: _dump(_s1(cfg), lambda o: o.update(status={})),
        None,
        r"2026-12-07 주 채점 1번 상태",
    ),
    "n_true": (
        lambda cfg: _dump(_s1(cfg), lambda o: o.update(n=True)),
        None,
        r"2026-12-07 주 채점 1번 상태",
    ),
    "deep": (
        lambda cfg: _s1(cfg).write_bytes(DEEP),
        None,
        r"2026-12-07 주 채점 1번 JSON 아님",
    ),
    "deep_value": (
        lambda cfg: _raw_token(_s1(cfg), "problems", b"[" * 5000 + b"]" * 5000),
        None,
        r"2026-12-07 주 채점 1번 JSON 아님",
    ),
    "big_int": (
        lambda cfg: _raw_token(_s1(cfg), "n", b"1" * 5000),
        None,
        r"2026-12-07 주 채점 1번 JSON 아님",
    ),
    "nan": (
        lambda cfg: _raw_token(_s1(cfg), "result", b"NaN"),
        None,
        r"2026-12-07 주 채점 1번 JSON 아님",
    ),
    "inf": (
        lambda cfg: _raw_token(_s1(cfg), "result", b"1e999"),
        None,
        r"2026-12-07 주 채점 1번 JSON 아님",
    ),
    "odd_name": (
        lambda cfg: (_s1(cfg).parent / ".DS_Store").write_bytes(b""),
        None,
        r"\S*score/2026-12-07 모르는 파일 · 끊긴 번호\(\['\.DS_Store'\]\)",
    ),
    "file_shut": (
        lambda cfg: None,
        lambda cfg: [_s1(cfg)],
        r"\S*score/2026-12-07/1\.json 읽기 실패\(PermissionError\)",
    ),
    "slot_shut": (
        lambda cfg: None,
        lambda cfg: [_s1(cfg).parent],
        r"\S*score/2026-12-07 목록 읽기 실패\(PermissionError\)",
    ),
}


def _broken_pair(tmp_path, dname, sname):
    dfix, dshut, head, tail = DECISION_BROKEN[dname]
    sfix, sshut, why = SCORE_BROKEN[sname]
    if (dshut or sshut) and not CAN_LOCK:
        pytest.skip("권한 시험은 root 가 아닐 때만")
    cfg = _scored(tmp_path)
    sfix(cfg)
    dfix(cfg)
    files = {p: p.read_bytes() for p in (cfg.root / "score").rglob("*.json")}
    shut = (dshut(cfg) if dshut else []) + (sshut(cfg) if sshut else [])
    return (
        cfg,
        files,
        shut,
        head + r"2026-12-07 채점 기록 읽기 실패\(" + why + r"\)" + tail,
    )


@pytest.mark.parametrize("sname", sorted(SCORE_BROKEN))
@pytest.mark.parametrize("dname", sorted(DECISION_BROKEN))
def test_score_notice_names_week_file_and_reason_for_any_broken_pair(
    tmp_path, dname, sname
):
    cfg, files, shut, want = _broken_pair(tmp_path, dname, sname)
    _shut(shut)
    try:
        with pytest.raises(CheckRequired, match=want):
            FS.score(cfg, clk("2026-12-30T10:00:00"))
    finally:
        _open_again(shut)
    assert {p: p.read_bytes() for p in (cfg.root / "score").rglob("*.json")} == files


def test_cli_prints_the_notice_for_the_verifier_f10_pair(tmp_path, capsys):
    cfg, files, shut, want = _broken_pair(tmp_path, "body_bytes", "status_list")
    assert CLI.main(["score"], cfg, clk("2026-12-30T10:00:00")) == 2
    out = capsys.readouterr().out.strip().splitlines()[-1]
    assert out.startswith("RESULT ")
    res = json.loads(out[len("RESULT ") :])  # noqa: E203
    assert res["status"] == "CHECK_REQUIRED" and re.search(want, res["error"])
    assert "TypeError" not in res["error"]
    assert {p: p.read_bytes() for p in (cfg.root / "score").rglob("*.json")} == files


@pytest.mark.skipif(not CAN_LOCK, reason="권한 시험은 root 가 아닐 때만")
@pytest.mark.parametrize("dname", sorted(DECISION_BROKEN))
def test_unreadable_score_folder_keeps_the_original_reason(tmp_path, dname):
    dfix, dshut, head, tail = DECISION_BROKEN[dname]
    cfg = _scored(tmp_path)
    dfix(cfg)
    shut = (dshut(cfg) if dshut else []) + [cfg.root / "score"]
    if dname == "report_gone":  # 첫 사례는 정해짐(없음) → 그 사실과 함께
        want = (
            r"^첫 전향 사례 = 없음 — score 폴더 읽기 실패\(\S*score 목록 읽기 실패"
            r"\(PermissionError\)\) → 채점 유효 여부를 정할 수 없음"
        )
    else:
        want = (
            head
            + r"score 폴더 읽기 실패\(\S*score 목록 읽기 실패\(PermissionError\)\) → 채점 유효"
        )
    _shut(shut)
    try:
        with pytest.raises(CheckRequired, match=want):
            FS.score(cfg, clk("2026-12-30T10:00:00"))
    finally:
        _open_again(shut)


@pytest.mark.skipif(not CAN_LOCK, reason="권한 시험은 root 가 아닐 때만")
def test_unreadable_score_folder_names_the_first_case(tmp_path):
    cfg = _scored(tmp_path)
    shut = [cfg.root / "score"]
    want = (
        r"^첫 전향 사례 = 2026-12-07\(지금 forward\) — score 폴더 읽기 실패\(\S*score"
        r" 목록 읽기 실패\(PermissionError\)\) → 채점 유효 여부를 정할 수 없음 · 기록은 그대로 둠"
    )
    _shut(shut)
    try:
        with pytest.raises(CheckRequired, match=want):
            FS.score(cfg, clk("2026-12-30T10:00:00"))
    finally:
        _open_again(shut)


def _rows9(o):
    o["rows"][9][2] = 1e9  # 10일째 종가(정규 형식 그대로) → 분수 대조 어긋남


LINKED_BROKEN = {  # 판단 기록 그대로(첫 사례 주) · 채점 파일만 손상 → 엄격 읽기 문구에 주 · 번호 · 자리
    "status_list": (None, r"^2026-12-07 주 채점 1번 상태$"),
    "n_true": (None, r"^2026-12-07 주 채점 1번 머리$"),
    "deep_value": (None, r"^2026-12-07 주 채점 1번 JSON 아님$"),
    "inf": (None, r"^2026-12-07 주 채점 1번 JSON 아님$"),
    "file_shut": (None, r"score/2026-12-07/1\.json 읽기 실패\(PermissionError\)$"),
    "odd_name": (
        None,
        r"score/2026-12-07 모르는 파일 · 끊긴 번호\(\['\.DS_Store'\]\)$",
    ),
    "holidays_bad": (
        lambda cfg: _dump(_s1(cfg), lambda o: o.update(holidays=[[1]])),
        r"^2026-12-07 주 채점 1번 칸$",
    ),
    "holidays_one": (  # 날짜는 맞고 쌍이 아님
        lambda cfg: _dump(_s1(cfg), lambda o: o.update(holidays=[["2026-12-16"]])),
        r"^2026-12-07 주 채점 1번 칸$",
    ),
    "holidays_reason": (  # 날짜는 맞고 사유가 글자 아님
        lambda cfg: _dump(_s1(cfg), lambda o: o.update(holidays=[["2026-12-16", 1]])),
        r"^2026-12-07 주 채점 1번 칸$",
    ),
    "problems_bad": (
        lambda cfg: _dump(_s1(cfg), lambda o: o.update(problems=[1])),
        r"^2026-12-07 주 채점 1번 칸$",
    ),
    "paths_gap": (
        lambda cfg: _dump(_s1(cfg), _rows9),
        r"^2026-12-07 주 채점 1번: 채점 \S+ \S+ 가 분수 계산과 \S+ 다름$",
    ),
}


@pytest.mark.parametrize("sname", sorted(LINKED_BROKEN))
def test_first_case_score_reader_names_week_and_file(tmp_path, sname):
    own, want = LINKED_BROKEN[sname]
    sfix, sshut, _ = SCORE_BROKEN[sname] if own is None else (own, None, "")
    if sshut and not CAN_LOCK:
        pytest.skip("권한 시험은 root 가 아닐 때만")
    cfg = _scored(tmp_path)
    sfix(cfg)
    shut = sshut(cfg) if sshut else []
    _shut(shut)
    try:
        with pytest.raises(CheckRequired, match=want):
            FS.score(cfg, clk("2026-12-30T10:00:00"))
    finally:
        _open_again(shut)


@pytest.mark.parametrize(
    "name", [".DS_Store", "note.txt", "01.json", "3.json", "\u0662.json"]
)
def test_score_slot_names_must_be_exactly_numbered(tmp_path, name):
    cfg = _scored(tmp_path)
    (_s1(cfg).parent / name).write_bytes(b"")
    want = rf"score/2026-12-07 모르는 파일 · 끊긴 번호\(\[{re.escape(repr(name))}\]\)$"
    with pytest.raises(CheckRequired, match=want):
        FS.score(cfg, clk("2026-12-30T10:00:00"))


def test_unexpected_failures_still_give_the_notice(tmp_path, monkeypatch):
    cfg = _scored(tmp_path)
    (wdir(cfg, W1) / "report.json").unlink()  # 연결 없음 → 모양만 읽기

    def boom(*a):
        raise RuntimeError("뜻밖")

    monkeypatch.setattr(FS, "_shape_only", boom)
    want = r"밖 자리 — 2026-12-07 채점 기록 읽기 실패\(RuntimeError: 뜻밖\) · 그 주는 지금 report_wait"
    with pytest.raises(CheckRequired, match=want):
        FS.score(cfg, clk("2026-12-30T10:00:00"))
    monkeypatch.setattr(FR, "all_views", boom)
    want = (
        r"첫 전향 사례를 정할 수 없음\(RuntimeError: 뜻밖\) — 2026-12-07 채점 기록 읽기 실패"
        r"\(RuntimeError: 뜻밖\) · 판단 기록 전체를 읽을 수 없음"
    )
    with pytest.raises(CheckRequired, match=want):
        FS.score(cfg, clk("2026-12-30T10:00:00"))


READERS = {  # 안쪽 함수가 낸 실패 → 그 파일(주 · 번호)을 단 문구
    "body": (FR, "_parse_body", "2026-12-07 주 1번 본문"),
    "seal": (FR, "_parse_seal", "2026-12-07 주 1번 확정 파일"),
    "report": (FR, "_parse_report", "2026-12-07 주 보고 연결"),
    "score": (FS, "_parse", "2026-12-07 주 채점 1번"),
}


@pytest.mark.parametrize("err", [CheckRequired, OverflowError, RuntimeError])
@pytest.mark.parametrize("name", sorted(READERS))
def test_every_reader_names_its_file_for_any_failure(tmp_path, monkeypatch, name, err):
    cfg = _scored(tmp_path)
    mod, attr, w = READERS[name]

    def boom(*a):
        raise err("뜻밖")

    monkeypatch.setattr(mod, attr, boom)
    want = f"{w}: 뜻밖" if err is CheckRequired else f"{w} 모양 다름({err.__name__})"
    if name == "score":
        with pytest.raises(CheckRequired, match=f"^{re.escape(want)}$"):
            FS.score(cfg, clk("2026-12-30T10:00:00"))
    else:
        v = FR.all_views(cfg.root, None)[0]
        assert v["state"] == "damaged" and v["error"] == want


@pytest.mark.parametrize("err", [CheckRequired, OverflowError])
def test_shape_only_reader_names_its_file_for_any_failure(tmp_path, monkeypatch, err):
    cfg = _scored(tmp_path)
    (wdir(cfg, W1) / "report.json").unlink()  # 연결 없음 → 채점 파일 모양만 읽기

    def boom(*a):
        raise err("뜻밖")

    monkeypatch.setattr(FS, "_status", boom)
    w = "2026-12-07 주 채점 1번"
    why = f"{w}: 뜻밖" if err is CheckRequired else f"{w} 모양 다름({err.__name__})"
    want = rf"2026-12-07 채점 기록 읽기 실패\({re.escape(why)}\) · 그 주는 지금 report_wait"
    with pytest.raises(CheckRequired, match=want):
        FS.score(cfg, clk("2026-12-30T10:00:00"))


@pytest.mark.parametrize("err", [CheckRequired, OverflowError])
def test_week_reader_failure_outside_files_names_the_week(tmp_path, monkeypatch, err):
    cfg = _scored(tmp_path)

    def boom(*a):
        raise err("뜻밖")

    monkeypatch.setattr(FR, "opened", boom)  # 파일 읽기 밖(상태 내기) 실패
    v = FR.all_views(cfg.root, None)[0]
    other = "2026-12-07 주 기록 모양 다름(OverflowError)"
    assert v["state"] == "damaged"
    assert v["error"] == ("2026-12-07 주: 뜻밖" if err is CheckRequired else other)


def test_lower_level_message_without_place_gets_the_file(tmp_path):
    cfg = setup(tmp_path, "2026-12-11")
    FW.check(cfg, W1, clk("2026-12-12T10:00:00"))
    d = wdir(cfg, W1)

    def cents(o):  # 해시까지 맞춘 뒤 분류 단계(하위 모듈)에서 나는 자리 없는 문구
        o["used"][-1][1] = 890.001
        o["kospi"]["sha256"] = FR.sha(FR.dumps(o["used"]))

    _dump(d / "1.json", cents)
    sha = FR.sha((d / "1.json").read_bytes())
    _dump(d / "1.seal.json", lambda o: o.update(body_sha256=sha))
    v = FR.all_views(cfg.root, None)[0]
    assert v["state"] == "damaged"
    assert v["error"].startswith(
        "2026-12-07 주 1번 본문: 코스피 종가가 소수 둘째 자리 아래"
    )


@pytest.mark.skipif(not CAN_LOCK, reason="권한 시험은 root 가 아닐 때만")
def test_permission_error_is_not_read_as_no_record(tmp_path):
    cfg = _scored(tmp_path)
    weeks = cfg.root / "weeks"
    os.chmod(weeks, 0o600)  # 이름은 읽히지만 안으로 들어갈 수 없음
    try:
        v = FR.all_views(cfg.root, None)[0]
        with pytest.raises(CheckRequired, match="확인 실패\\(PermissionError\\)"):
            FW.check(cfg, W2, clk("2026-12-30T10:00:00"))
    finally:
        os.chmod(weeks, 0o700)
    assert v["state"] == "damaged" and v["error"].endswith(
        "weeks/2026-12-07 확인 실패(PermissionError)"
    )


def test_seal_after_real_open_is_after_open_and_report_refused(tmp_path):
    cfg, full, r = _wait_week(tmp_path, "2026-12-14T09:30:00", "2026-12-14")
    assert r["state"] == "report_wait"  # 확인 때 증거로는 예정 12/15
    (cfg.cal_dir / "krx_trading_days_2026.csv").write_text(full)
    with pytest.raises(CheckRequired, match="보고 연결 대상 아님"):
        _report(cfg, r, "2026-12-14T09:40:00", "2026-12-14T09:41:00")
    assert FW.check(cfg, W1, clk("2026-12-14T09:42:00"))["state"] == "after_open"


def test_post_write_time_uses_real_open(tmp_path):
    cfg = setup(tmp_path, "2026-12-14")
    _list_without(cfg, "2026-12-14", "2026-12-15")  # 예정 개장 12/16
    t = ("2026-12-15T10:00:00", "2026-12-15T10:00:01", "2026-12-15T10:00:02")
    r = FW.check(cfg, W1, clk(*t))  # 12/14 행 = 실제 개장 12/14 09:00
    assert r["open_at"].startswith("2026-12-16T09:00") and r["state"] == "after_open"
    rep = json.loads((wdir(cfg, W1) / "report.json").read_text())
    assert rep["kind"] == "tool_late" and rep["at"].startswith("2026-12-15T10:00:02")


SCHED_BAD = {
    "changes_dropped": (lambda s: s.update(changes=s["changes"][1:]), "바뀐 날이"),
    "calendar_flag": (lambda s: s.update(calendar_changed=False), "거래일 자료 바뀜"),
    "why": (lambda s: s["changes"][0].update(why=FS.DROP["hol"]), "사유"),
    "why_row_on_done": (
        lambda s: s["changes"][0].update(why=FS.DROP["row"]),
        "완료 기록에",
    ),
    "planned": (lambda s: s["planned"].reverse(), "번 예정$"),
    "extra_key": (lambda s: s.update(actual=[]), "일정 칸"),
}


@pytest.mark.parametrize("name", sorted(SCHED_BAD))
def test_score_reader_checks_schedule(tmp_path, name):
    cfg = _calendar_drops_1216(tmp_path)
    FS.score(cfg, clk("2026-12-30T10:00:00"))
    edit, msg = SCHED_BAD[name]
    _dump(cfg.root / "score" / "2026-12-07" / "1.json", lambda o: edit(o["schedule"]))
    with pytest.raises(CheckRequired, match=msg):
        FS.score(cfg, clk("2026-12-31T10:00:00"))


CAL_BAD = {
    "not_dict": lambda c: [],
    "old_shape": lambda c: {"files": [[c["files"][0], "0" * 64]], "years": c["years"]},
    "bad_hash": lambda c: {**c, "days_sha256": "x"},
    "no_hash": lambda c: {**c, "days_sha256": None},
    "years_bool": lambda c: {**c, "years": [True]},
    "files_unsorted": lambda c: {**c, "files": ["b.csv", "a.csv"]},
}


@pytest.mark.parametrize("name", sorted(CAL_BAD))
def test_score_reader_checks_calendar_shape(tmp_path, name):
    cfg = forward_case(tmp_path)
    refresh(cfg, "2026-12-28", etf_over=PRICES)
    FS.score(cfg, clk("2026-12-29T10:00:00"))
    p = cfg.root / "score" / "2026-12-07" / "1.json"
    _dump(p, lambda o: o.update(calendar=CAL_BAD[name](o["calendar"])))
    with pytest.raises(CheckRequired, match="채점 1번 거래일 자료$"):
        FS.score(cfg, clk("2026-12-30T10:00:00"))


@pytest.mark.parametrize("name", sorted(CAL_BAD))
def test_body_reader_checks_calendar_shape_even_with_matching_hashes(tmp_path, name):
    cfg = setup(tmp_path, "2026-12-11")
    FW.check(cfg, W1, clk("2026-12-12T10:00:00"))
    d = wdir(cfg, W1)
    _dump(d / "1.json", lambda o: o.update(calendar=CAL_BAD[name](o["calendar"])))
    _dump(
        d / "1.seal.json",
        lambda o: o.update(body_sha256=FR.sha((d / "1.json").read_bytes())),
    )
    with pytest.raises(CheckRequired, match=" 거래일 자료$"):
        FR.view(cfg.root, W1)


def test_calendar_file_names_with_commas_are_recorded_exactly(tmp_path):
    cfg = setup(tmp_path, "2026-12-11")
    odd = tmp_path / "x,y"
    odd.mkdir()
    name = "krx_trading_days_2026,rev2.csv"
    (odd / name).write_bytes((cfg.cal_dir / "krx_trading_days_2026.csv").read_bytes())
    cfg2 = FW.FConfig(root=cfg.root, market_db=cfg.market_db, cal_dir=odd)
    FW.check(cfg2, W1, clk("2026-12-12T10:00:00"))
    assert FR.view(cfg.root, W1)["last"]["body"]["calendar"]["files"] == [name]


def test_calendar_names_must_rebuild_the_loaded_paths(tmp_path):
    cfg = setup(tmp_path, "2026-12-11")
    cal = FW.CAL.load_calendar(cfg.cal_dir.absolute())
    with pytest.raises(CheckRequired, match="파일 이름을 읽을 수 없음"):
        FW.Days(cal, tmp_path / "elsewhere").meta()


PLANNED_BAD = {  # 본문 예정 10거래일 칸 손상(확정 파일 해시까지 맞춤 · 반박 검토)
    "basis_bogus": (lambda o: o["planned"].update(basis=["bogus"] * 10), "예정"),
    "extra_key": (lambda o: o["planned"].update(x=1), "예정"),
    "basis_missing": (lambda o: o["planned"].pop("basis"), "예정"),
    "day_not_date": (lambda o: o["planned"]["days"].__setitem__(3, 5), "예정"),
    "out_of_order": (
        lambda o: o["planned"]["days"].__setitem__(3, "2026-12-13"),
        "예정",
    ),
    "calendar_empty": (
        lambda o: o.update(calendar={"files": [], "years": [], "days_sha256": None}),
        "예정",
    ),
    "weekend_weekday_basis": (
        lambda o: (
            o.update(calendar={"files": [], "years": [], "days_sha256": None}),
            o["planned"].update(basis=["weekday"] * 10),
            o["planned"]["days"].__setitem__(9, "2026-12-26"),
        ),
        "예정",
    ),
    "open_time": (
        lambda o: o.update(open_at="2026-12-14T10:00:00.000000+09:00"),
        "개장일",
    ),
}


@pytest.mark.parametrize("name", sorted(PLANNED_BAD))
def test_reader_checks_planned_days_even_with_matching_hashes(tmp_path, name):
    cfg = setup(tmp_path, "2026-12-11")
    FW.check(cfg, W1, clk("2026-12-12T10:00:00"))
    d = wdir(cfg, W1)
    edit, msg = PLANNED_BAD[name]
    _dump(d / "1.json", edit)
    _dump(
        d / "1.seal.json",
        lambda o: o.update(body_sha256=FR.sha((d / "1.json").read_bytes())),
    )
    with pytest.raises(CheckRequired, match=f"1번 본문 {msg}"):
        FR.view(cfg.root, W1)


def test_no_calendar_file_is_recorded_as_empty(tmp_path):
    cfg = setup(tmp_path, "2026-12-11", cal=False)
    FW.check(cfg, W1, clk("2026-12-12T10:00:00"))
    body = FR.view(cfg.root, W1)["last"]["body"]
    assert body["calendar"] == {"files": [], "years": [], "days_sha256": None}


# ── 실행 스크립트 ───────────────────────────────────────────────────────────


def test_cli_exit_codes_and_result_line(tmp_path, capsys):
    cfg = setup(tmp_path, "2026-12-11")
    assert CLI.main(["check"], cfg, clk("2026-12-12T10:00:00")) == 0
    out = capsys.readouterr().out.strip().splitlines()
    assert out[0].startswith(
        "2026-12-11 = 반등 · 개장 전 확정 · 보고 연결 전 · 사례 2026-12-04 · 저점 850.0"
    )
    res = json.loads(out[-1].removeprefix("RESULT "))
    assert res["state"] == "report_wait"
    args = [
        "report",
        "--week",
        "2026-12-07",
        "--at",
        "2026-12-12T10:05:00+09:00",
        "--ref",
        "chat",
    ]
    assert CLI.main(args, cfg, clk("2026-12-12T11:00:00")) == 2  # 해시 없음
    assert "CHECK_REQUIRED" in capsys.readouterr().out
    full = args + ["--body", res["body_sha256"], "--seal", res["seal_sha256"]]
    naive = full[:4] + ["2026-12-12T10:05:00"] + full[5:]
    assert CLI.main(naive, cfg, clk("2026-12-12T11:00:00")) == 2
    capsys.readouterr()
    assert CLI.main(full, cfg, clk("2026-12-12T11:00:00")) == 0
    assert "전향 확정" in capsys.readouterr().out
    assert (
        CLI.main(["check", "--week", "2026-12-7"], cfg, clk("2026-12-12T11:00:00")) == 2
    )
    assert (
        CLI.main(
            [
                "report",
                "--week",
                "2026-12-07",
                "--none",
                "--ref",
                "x",
                "--at",
                "2026-12-12T10:05:00+09:00",
            ],
            cfg,
        )
        == 2
    )
    assert CLI.main(["score"], cfg, clk("2026-12-12T12:00:00")) == 0
    assert "채점 = 10번째 거래일 코스피 행 아직 없음" in capsys.readouterr().out
