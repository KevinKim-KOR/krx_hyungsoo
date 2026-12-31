"""POC8-10 주 마감 흐름(판정 §2 표) · 거래소 종가 대조 — 기대값은 손으로 적은 고정 목록이다."""

from __future__ import annotations

import gzip
import json
from datetime import timedelta

import pytest

from app import weekly_grid_review as GR
from app.ml_evidence import store
from tests._poc8_08_fixture import kst
from tests._poc8_10_support import DAILY, DAYS

W = ["2026-11-27", "2026-12-04", "2026-12-11", "2026-12-18", "2026-12-24"]

# (이름, 다섯 주 마감값, 상태, 시작 주, 내린 주, 하락 %, 이후 %)
FLOWS = [
    ("KODEX 200", (76705, 82330, 78885, 80075, 81495), "part", 1, 2, -4.18438, 3.30861),
    (
        "하락 전 회복",
        (19825, 22440, 21510, 22920, 24665),
        "full",
        1,
        2,
        -4.14439,
        14.6676,
    ),
    ("하락 전 값과 같음", (100, 90, 95, 97, 100), "full", 0, 1, -10.0, 11.11111),
    # 화면 반올림으로는 -10.0 · +11.1 로 같아 보여도 1원 모자라면 '일부'
    ("1원 모자람", (100000, 90000, 95000, 97000, 99999), "part", 0, 1, -10.0, 11.11),
    ("1원 회복", (100000, 90000, 95000, 97000, 90001), "part", 0, 1, -10.0, 0.00111),
    ("내린 값 그대로", (100, 90, 95, 97, 90), "flat", 0, 1, -10.0, 0.0),
    ("더 내림", (100, 80, 79, 78, 77), "flat", 0, 1, -20.0, -3.75),
    ("마지막 주가 가장 큼", (100, 99, 105, 110, 90), "last", 3, 4, -18.18182, None),
    ("계속 오름", (100, 101, 102, 103, 104), "no_drop", None, None, None, None),
    ("보합", (100, 100, 100, 100, 100), "no_drop", None, None, None, None),
    # 폭이 정확히 같으면 앞선 구간(10% 두 번) — 소수 계산 오차로 뒤집히지 않음
    ("같은 폭", (100, 90, 110, 99, 105), "full", 0, 1, -10.0, 16.66667),
    ("같은 폭 · 마지막 주", (100, 90, 200, 1000, 900), "full", 0, 1, -10.0, 900.0),
    # 여러 주에 걸친 하락(100 → 81)이 아니라 인접 두 주에서 가장 큰 폭
    ("이어서 내림", (100, 95, 85, 81, 90), "part", 1, 2, -10.52632, 5.88235),
]


@pytest.mark.parametrize("name,closes,state,a,b,drop,after", FLOWS)
def test_flow_table(name, closes, state, a, b, drop, after):
    f = GR.flow(W, [float(c) for c in closes])
    assert f["state"] == state and f["missing"] == [] and f["why"] == ""
    assert (f["from"], f["to"]) == (
        (W[a], W[b]) if a is not None and b is not None else (None, None)
    )
    for key, want in (("drop", drop), ("after", after)):
        if want is None:
            assert f[key] is None, "없는 값을 0% 로 채우지 않는다"
        else:
            assert f[key] == pytest.approx(want, abs=1e-4)


@pytest.mark.parametrize("bad", [None, 0, -5.0, float("nan"), float("inf"), "100"])
@pytest.mark.parametrize("at", range(5))
def test_any_missing_week_stops_flow(bad, at):
    closes = [100.0, 90.0, 95.0, 97.0, 99.0]
    closes[at] = bad
    f = GR.flow(W, closes, "no_price")
    assert (f["state"], f["missing"], f["why"]) == (
        "unknown",
        [W[at]],
        "주 마감 가격 없음",
    )
    assert (f["from"], f["to"], f["drop"], f["after"]) == (None,) * 4


def test_flow_reason_follows_weekly_gap_and_length():
    c = [None, 90.0, 95.0, 97.0, 99.0]
    assert GR.flow(W, c, "intraday_close")["why"] == "주 마감값이 장중 저장"
    f = GR.flow(W[:4], c[:4], "weekly_unavailable")
    assert (f["state"], f["why"]) == ("unknown", "주 마감 날짜를 정하지 못함")


# ── 가장 큰 하루 하락(저장 종가 · Q4 ~ Q6 판정 §3) ──────────────────


@pytest.mark.parametrize(
    "code,a,b,p0,p1",
    [
        ("069500", "2026-12-10", "2026-12-11", 83695, 78885),
        ("0207G0", "2026-12-03", "2026-12-04", 7970, 7150),
        ("418670", "2026-12-07", "2026-12-08", 23220, 22425),
        ("487240", "2026-12-03", "2026-12-04", 30105, 27280),
    ],
)
def test_day_drop_of_real_closes(code, a, b, p0, p1):
    closes = [float(x) for x in DAILY[code].split()]
    d = GR.day_drop(DAYS, closes)
    assert (d["state"], d["from"], d["to"]) == ("drop", a, b)
    assert d["drop"] == pytest.approx((p1 / p0 - 1) * 100)
    assert (d["missing"], d["why"]) == ([], "")


def test_no_weekly_drop_can_hide_a_daily_drop():
    """12/24 실제 사례 — 주 마감 다섯 값은 오르기만 했지만 12/4 하루에 −10.29%."""
    closes = [float(x) for x in DAILY["0207G0"].split()]
    week = [closes[DAYS.index(d)] for d in W]
    assert GR.flow(W, week)["state"] == "no_drop"
    assert round(GR.day_drop(DAYS, closes)["drop"], 2) == -10.29


def test_day_drop_tie_takes_the_earlier_pair_and_ignores_rounding():
    d5 = DAYS[:5]
    d = GR.day_drop(d5, [100.0, 90.0, 100.0, 90.0, 95.0])
    assert (d["from"], d["to"], d["drop"]) == (d5[0], d5[1], -10.0)
    # 화면에는 둘 다 −10.00% 로 보이지만 뒤가 조금 더 크다
    d = GR.day_drop(d5, [100000.0, 90001.0, 100000.0, 90000.0, 95.0e3])
    assert (d["from"], d["to"]) == (d5[2], d5[3])


@pytest.mark.parametrize("closes", [[1.0, 1.0, 2.0], [3.0, 3.0, 3.0]])
def test_no_day_drop(closes):
    d = GR.day_drop(DAYS[:3], closes)
    assert (d["state"], d["from"], d["to"], d["drop"]) == ("none", None, None, None)


@pytest.mark.parametrize("bad", [None, 0, -5.0, float("nan"), float("inf"), "100"])
@pytest.mark.parametrize("at", range(4))
def test_a_missing_day_is_never_skipped(bad, at):
    closes = [100.0, 60.0, 50.0, 90.0]
    closes[at] = bad
    d = GR.day_drop(DAYS[:4], closes, "no_price")
    assert (d["state"], d["missing"], d["why"]) == (
        "unknown",
        [DAYS[at]],
        "저장 종가 없음",
    )
    assert (d["from"], d["to"], d["drop"]) == (None,) * 3


def test_day_drop_reasons():
    c = [None, 1.0, None]
    d = GR.day_drop(DAYS[:3], c, "intraday_close")
    assert (d["missing"], d["why"]) == ([DAYS[0], DAYS[2]], "장중에 저장된 값")
    assert (
        GR.day_drop(DAYS[:3], c, "unknown_close")["why"] == "저장 시각을 알 수 없는 값"
    )
    for days, closes in (([], []), (DAYS[:1], [1.0]), (DAYS[:3], [1.0, 2.0])):
        assert GR.day_drop(days, closes)["state"] == "unknown"


def test_period_days_use_common_calendar():
    days = GR.period_days("2026-12-23", "2027-01-05")
    assert days == [
        "2026-12-23",
        "2026-12-24",
        "2026-12-28",
        "2026-12-29",
        "2026-12-30",
        "2027-01-04",
        "2027-01-05",
    ]


# ── 거래소 종가(수집본) ───────────────────────────────────────────────

KRX = ("KRX_OPEN_API", "UNADJUSTED_TRADED_PRICE")


def rows(d, book, src=KRX):
    return [[c, v, *src, d + "T23:10:00Z"] for c, v in sorted(book.items())]


def bundle(root, at, table, *, status="OK", kind="DAILY_COLLECTION", spoil=()):
    """수집본 한 묶음 — `table` = 날짜 → 종목별 종가. `spoil` = 해시를 틀리게 적을 날짜."""
    ev = root / store.EVIDENCE_ROOT
    when = kst(at)
    body, book, objects = b"", {}, []
    if table:
        lines = {d: rows(d, v) if isinstance(v, dict) else v for d, v in table.items()}
        body = gzip.compress(
            b"".join(
                store.canonical({"key": d, "rows": r}) + b"\n" for d, r in lines.items()
            ),
            mtime=0,
        )
        info = store.put_bytes(ev, body)
        objects = [
            {
                "sha256": info["sha256"],
                "bytes": info["bytes"],
                "role": "krx_etf_close",
                "format": "jsonl.gz",
            }
        ]
        book = {
            d: {
                "obj": info["sha256"],
                "h": (
                    "0" * 64 if d in spoil else store.sha256_bytes(store.canonical(r))
                ),
            }
            for d, r in lines.items()
        }
    m = {
        "schema": store.SCHEMA,
        "run_id": store.new_run_id(when),
        "kind": kind,
        "site": "OCI",
        "status": status,
        "today_kst": when.date().isoformat(),
        "sources": {"krx_etf_close": {"map": book}},
        "objects": objects,
    }
    data = json.dumps(m)
    store.publish_run(ev, json.loads(data), clock=lambda: when)
    return ev


def test_official_takes_newest_bundle_per_day(tmp_path):
    bundle(tmp_path, "2026-12-11T08:42:00", {W[1]: {"A": 10.0}, W[2]: {"A": 11.0}})
    bundle(tmp_path, "2026-12-25T08:42:00", {W[2]: {"A": 12.0}, W[4]: {"A": 14.0}})
    # 실패 회차 · 다른 종류의 묶음은 더 새것이어도 쓰지 않는다
    bundle(tmp_path, "2026-12-26T08:42:00", {W[4]: {"A": 99.0}}, status="FAILED")
    bundle(
        tmp_path,
        "2026-12-27T08:42:00",
        {W[4]: {"A": 98.0}},
        kind="RESEARCH_REGISTRATION",
    )
    got = GR.official(tmp_path, W)
    assert got["days"] == {W[1]: {"A": 10.0}, W[2]: {"A": 12.0}, W[4]: {"A": 14.0}}
    assert got["last_day"] == W[4]


def test_unreadable_day_stays_unread_not_older_value(tmp_path):
    bundle(tmp_path, "2026-12-11T08:42:00", {W[1]: {"A": 10.0}, W[2]: {"A": 11.0}})
    bundle(
        tmp_path,
        "2026-12-25T08:42:00",
        {W[2]: {"A": 12.0}, W[3]: {"A": 13.0}},
        spoil=(W[2],),
    )
    got = GR.official(tmp_path, W)["days"]
    assert got == {W[1]: {"A": 10.0}, W[2]: None, W[3]: {"A": 13.0}}


def test_no_bundle_is_empty_not_error(tmp_path):
    assert GR.official(tmp_path, W) == {
        "days": {},
        "last_day": None,
        "received_at": None,
        "unread_runs": 0,
    }


def test_check_closes_separates_every_state(tmp_path):
    odd = [["B", 5.0, *KRX, "x"], ["B", 6.0, *KRX, "x"], ["A", 11.0, *KRX, "x"]]
    adjusted = [["A", 12.0, "FDR", "ADJUSTED", "x"]]
    bundle(
        tmp_path,
        "2026-12-25T08:42:00",
        {
            W[0]: {"A": 10.0, "B": 4.0},
            W[1]: odd,
            W[2]: adjusted,
            W[3]: {"A": 13.0},
        },
        spoil=(W[3],),
    )
    book = GR.official(tmp_path, W)["days"]
    a = GR.check_closes(book, W, W, "A", [10.0, 11.5, 12.0, 13.0, 14.0])
    assert (a["need"], a["have"]) == (5, 2)
    assert (a["odd"], a["unread"], a["none"]) == ([W[2]], [W[3]], [W[4]])
    assert [x["state"] for x in a["week"]] == [
        "same",
        "differ",
        "odd",
        "unread",
        "none",
    ]
    assert [x["close"] for x in a["week"]] == [10.0, 11.0, None, None, None]
    # 같은 날 값이 둘이면 어느 쪽도 고르지 않고 · 저장 시세가 비면 '같음'이 아니다
    b = GR.check_closes(book, W, W, "B", [None, 5.0, 1.0, 1.0, 1.0])
    assert [x["state"] for x in b["week"]] == ["blank", "odd", "none", "unread", "none"]


def test_newest_receipt_time_is_reported(tmp_path):
    ev = bundle(tmp_path, "2026-12-25T08:42:00", {W[4]: {"A": 1.0}})
    run = store.list_runs(ev)[0][0]
    at = store.iso(kst("2026-12-25T10:00:00") + timedelta(seconds=1))
    (ev / "runs" / run.run_id / "receipt.json").write_text(
        json.dumps({"copied_at_pc": at}), encoding="utf-8"
    )
    got = GR.official(tmp_path, [])
    # 찾는 날이 없어도 수집본의 마지막 날은 그대로 말한다
    assert (got["received_at"], got["last_day"]) == (at, W[4])


@pytest.mark.parametrize("at", ["어제", "", 3, None, "2026-13-01T00:00:00Z"])
def test_unreadable_receipt_time_is_unknown(tmp_path, at):
    """받은 시각은 표시만 하는 값이다 — 깨져 있으면 '모름'이고 종가와 저장은 그대로다."""
    ev = bundle(tmp_path, "2026-12-25T08:42:00", {W[4]: {"A": 1.0}})
    run = store.list_runs(ev)[0][0]
    (ev / "runs" / run.run_id / "receipt.json").write_text(
        json.dumps({"copied_at_pc": at}), encoding="utf-8"
    )
    got = GR.official(tmp_path, W)
    assert got["received_at"] is None and got["days"] == {W[4]: {"A": 1.0}}


def test_last_day_is_the_newest_of_all_bundles(tmp_path):
    """새 묶음이 앞 날짜만 다시 담아도 자료의 마지막 날이 뒤로 가지 않는다."""
    bundle(tmp_path, "2026-12-25T08:42:00", {W[4]: {"A": 14.0}})
    bundle(tmp_path, "2026-12-26T08:42:00", {W[3]: {"A": 13.0}})
    got = GR.official(tmp_path, W)
    assert got["last_day"] == W[4] and set(got["days"]) == {W[3], W[4]}


def test_unreadable_bundles_are_counted_when_they_could_matter(tmp_path):
    d0, d1 = "2026-12-11", "2026-12-18"
    ev = bundle(tmp_path, "2026-12-12T08:42:00", {d0: {"A": 11.0}})
    old = bundle(tmp_path, "2026-12-21T08:42:00", {d1: {"A": 18.0}})
    assert old == ev
    runs = sorted((ev / "runs").iterdir())
    assert GR.official(tmp_path, [d1])["unread_runs"] == 0
    # 더 새 묶음을 읽지 못함 — 값이 달라졌을 수 있다
    bundle(tmp_path, "2026-12-22T08:42:00", {d1: {"A": 19.0}})
    newest = sorted((ev / "runs").iterdir())[-1]
    (newest / "manifest.json").write_text("{", encoding="utf-8")
    got = GR.official(tmp_path, [d1])
    assert (got["days"][d1], got["unread_runs"]) == ({"A": 18.0}, 1)
    # 목록의 모양만 다른 묶음도 그 묶음만 못 읽은 것으로
    m = json.loads((runs[1] / "manifest.json").read_text(encoding="utf-8"))
    m["sources"]["krx_etf_close"]["map"] = [d1]
    (newest / "manifest.json").write_text(
        json.dumps(m | {"run_id": newest.name}), encoding="utf-8"
    )
    got = GR.official(tmp_path, [d1])
    assert (got["days"][d1], got["unread_runs"]) == ({"A": 18.0}, 1)
    # 쓴 묶음보다 옛 묶음을 못 읽은 것은 상관없지만, 빠진 날이 있으면 센다
    (runs[0] / "manifest.json").write_text("{", encoding="utf-8")
    assert GR.official(tmp_path, [d1])["unread_runs"] == 1
    got = GR.official(tmp_path, [d0, d1])
    assert d0 not in got["days"] and got["unread_runs"] == 2


def test_one_short_row_or_odd_receipt_stays_with_itself(tmp_path):
    d = "2026-12-18"
    good = rows(d, {"A": 1.0})
    ev = bundle(tmp_path, "2026-12-21T08:42:00", {d: [*good, ["B"], ["C", 3.0]]})
    run = next((ev / "runs").iterdir())
    (run / "receipt.json").write_text("[1]", encoding="utf-8")
    got = GR.official(tmp_path, [d])
    assert got["days"][d] == {"A": 1.0, "B": None, "C": None}
    assert got["received_at"] is None
    for hour, lost in enumerate(([], [123, 1.0, *KRX]), 8):
        bundle(tmp_path, f"2026-12-22T{hour:02d}:42:00", {d: [*good, lost]})
        assert GR.official(tmp_path, [d])["days"][d] is None, "어느 종목인지 모르는 줄"
