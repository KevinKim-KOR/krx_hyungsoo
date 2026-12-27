"""POC8-09 근거 이력 — 모양 엄격 · 같은 내용은 늘지 않음 · 두 기기가 같은 이력으로 같은 판정(AC3)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from app.grid_compare.schedule import Schedule
from app.grid_price import arrival as AR
from app.grid_price import judge as J
from app.grid_price import ledger as LG
from app.grid_price import notices as NT
from app.grid_price import settle as ST
from app.ml_evidence import store
from tests._poc8_08_fixture import kst
from tests._poc8_09_support import (
    BARS,
    EV,
    Kiwoom,
    body,
    calendar,
    carry,
    collect,
    publish,
    raw_row,
    rows_of,
)

# 시험 시각은 이 기능이 생긴 뒤(묶음 번호 하한)여야 한다 → 12월 초의 거래일을 쓴다
DAYS = ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-07"]


def bars(n: int, base: int = 80000) -> list[tuple]:
    """10/28 부터 이어진 거래일 전부 + 12월 앞부분 — 거래일 파일의 날을 그대로 쓴다."""
    from app.ml_evidence.daily_price import trading_days
    from tests._live_guard import PROJECT_ROOT

    days = trading_days(LG.FROM, DAYS[n - 1], PROJECT_ROOT / "state/market_meta")
    return [
        (
            d,
            base + i * 10,
            base + i * 10 + 500,
            base + i * 10 - 500,
            base + i * 10 + 100,
        )
        for i, d in enumerate(days)
    ]


def closes(bs) -> dict[str, float]:
    return {b[0]: float(b[4]) for b in bs}


def claims(root: Path, now: str, last: str) -> dict[str, tuple]:
    calendar(root)
    p = ST.load(root, kst(now), Schedule.load(root), "2026-10-29", last)
    assert not p.problem, p.problem
    return {d: (c.kind, c.ohlc, c.why, c.official, c.by) for d, c in p.claims.items()}


# ---------------------------------------------------------------- 이력 자체


def test_same_content_does_not_grow_and_new_content_is_appended():
    rows = LG.extend(
        None,
        run_id="20261205T000000Z_00000001",
        rows={"2026-12-04": [raw_row("2026-12-04", BARS[0][1:], 0)]},
        observed_at=kst("2026-12-05T08:42:00"),
        response="a" * 64,
    )
    a = LG.parse(rows)
    again = LG.extend(
        a,
        run_id="20261206T000000Z_00000002",
        rows={"2026-12-04": [raw_row("2026-12-04", BARS[0][1:], 0)]},
        observed_at=kst("2026-12-06T08:42:00"),
        response="b" * 64,
    )
    assert again == rows and set(a.payload["looks"]) == {"20261205T000000Z_00000001"}
    changed = LG.extend(
        a,
        run_id="20261206T000000Z_00000002",
        rows={"2026-12-04": [raw_row("2026-12-04", BARS[0][1:], 0, "4", "-0.14")]},
        observed_at=kst("2026-12-06T08:42:00"),
        response="b" * 64,
    )
    b = LG.parse(changed)
    assert [v.look.run_id for v in b.days["2026-12-04"]] == [
        "20261205T000000Z_00000001",
        "20261206T000000Z_00000002",
    ]
    assert b.days["2026-12-04"][0].rows == a.days["2026-12-04"][0].rows


def test_changed_official_close_is_appended_not_replaced():
    def add(prev, n, close):
        x = {"close": close, "source": "s", "price_basis": "b", "collected_at": "c"}
        raw = LG.extend(
            prev,
            run_id=f"2026120{n}T000000Z_0000000{n}",
            official={"2026-12-04": x},
            official_at=kst(f"2026-12-0{n}T08:42:00"),
        )
        return LG.parse(raw)

    a = add(None, 5, 100)
    assert add(a, 6, 100).sha == a.sha
    b = add(a, 6, 101)
    got = [(x.close, x.run_id[:8]) for x in b.official["2026-12-04"]]
    assert got == [(100, "20261205"), (101, "20261206")]
    c = J.judge(b, ["2026-12-04"], lambda d: kst(d + "T15:30:00"))["2026-12-04"]
    assert (c.kind, c.why) == (J.CONFLICT, "거래소 공식 종가가 서로 다름")


def test_missing_field_is_kept_missing_not_blank():
    r = raw_row("2026-12-04", BARS[0][1:], 0, upd_rt=...)
    raw = LG.extend(
        None,
        run_id="20261205T000000Z_00000001",
        rows={"2026-12-04": [r]},
        observed_at=kst("2026-12-05T08:42:00"),
        response="a" * 64,
    )
    kept = LG.parse(raw).days["2026-12-04"][0].rows[0]
    assert (
        "upd_rt" not in kept and kept["upd_stkpc_tp"] == "" and "trde_qty" not in kept
    )


@pytest.fixture()
def one() -> dict:
    raw = LG.extend(
        None,
        run_id="20261205T000000Z_00000001",
        rows={"2026-12-04": [raw_row("2026-12-04", BARS[0][1:], 0)]},
        observed_at=kst("2026-12-05T08:42:00"),
        response="a" * 64,
        official={
            "2026-12-04": {
                "close": 100,
                "source": "s",
                "price_basis": "p",
                "collected_at": "c",
            }
        },
        official_at=kst("2026-12-05T08:42:01"),
        notices={"2026-12-04": {"base": 100, "title": "t", "url": "u"}},
    )
    return json.loads(raw)


def _v(p):
    return p["days"]["2026-12-04"][0]


@pytest.mark.parametrize(
    "spoil",
    [
        lambda p: p.update(schema="other"),
        lambda p: p.update(ticker="114800"),
        lambda p: p.update({"from": "2026-10-27"}),
        lambda p: p.update(extra=1),
        lambda p: p.pop("official"),
        lambda p: p["days"].update({"2026-13-01": p["days"]["2026-12-04"]}),
        lambda p: p["days"].update({"2026-10-27": p["days"]["2026-12-04"]}),
        lambda p: p["days"].update({"20261203": p["days"]["2026-12-04"]}),
        lambda p: p["days"].update({"2026-12-03": []}),
        lambda p: _v(p).update(rows=[]),
        lambda p: _v(p).update(rows=[{"volume": "1"}]),
        lambda p: _v(p).update(rows=[["1"]]),
        lambda p: _v(p).update(look="20261206T000000Z_00000002"),
        lambda p: _v(p).update(more=1),
        lambda p: p["looks"].update(
            {"x": {"observed_at": "2026-12-05T00:00:00.000000Z", "response": "a" * 64}}
        ),
        lambda p: p["looks"].update(
            {
                "20261206T000000Z_00000002": {
                    "observed_at": "2026-12-05T00:00:00.000000Z",
                    "response": "a" * 64,
                }
            }
        ),
        lambda p: p["looks"]["20261205T000000Z_00000001"].update(
            observed_at="2026-12-05T08:42:00+09:00"
        ),
        lambda p: p["looks"]["20261205T000000Z_00000001"].update(response="zz"),
        lambda p: p["days"]["2026-12-04"].append(_v(p)),  # 받은 시각이 늘지 않음
        lambda p: p["official"]["2026-12-04"][0].update(close=0),
        lambda p: p["official"]["2026-12-04"][0].update(close=True),
        lambda p: p["official"]["2026-12-04"][0].update(close=100.0),
        lambda p: p["official"]["2026-12-04"][0].pop("source"),
        lambda p: p["official"]["2026-12-04"][0].update(run_id="x"),
        lambda p: p["official"].update({"2026-12-04": []}),
        lambda p: p.pop("notices"),
        lambda p: p.update(notices=[]),
        lambda p: p["notices"].update({"2026-10-27": p["notices"]["2026-12-04"]}),
        lambda p: p["notices"].update({"2026-12-04": []}),
        lambda p: p["notices"]["2026-12-04"].pop("url"),
        lambda p: p["notices"]["2026-12-04"].update(more=1),
        lambda p: p["notices"]["2026-12-04"].update(base=0),
        lambda p: p["notices"]["2026-12-04"].update(base=True),
        lambda p: p["notices"]["2026-12-04"].update(base="100"),
        lambda p: p["notices"]["2026-12-04"].update(title=""),
        lambda p: p["notices"]["2026-12-04"].update(url=None),
    ],
)
def test_one_wrong_field_rejects_the_ledger(one, spoil):
    LG.parse(store.canonical(one))
    spoil(one)
    with pytest.raises(LG.LedgerError):
        LG.parse(store.canonical(one))


def test_non_canonical_bytes_rejected(one):
    with pytest.raises(LG.LedgerError):
        LG.parse(json.dumps(one).encode())
    with pytest.raises(LG.LedgerError):
        LG.parse(b"\xff")


# ---------------------------------------------------------------- 확인된 공시


def test_notice_reaches_the_ledger_and_is_never_lost(tmp_path, monkeypatch):
    """OCI 가 공시 표를 이력에 담는다 — 표가 바뀌면 새 이력 · 표에서 빠져도 앞에 담은 공시는 남음."""
    b = bars(4)
    c = Kiwoom(body(rows_of(b)))
    collect(tmp_path, "2026-12-05T08:42:00", c, closes=closes(b))
    a = LG.latest(tmp_path / EV, kst("2026-12-05T09:00:00")).ledger
    assert {d: x.base for d, x in a.notices.items()} == {"2026-10-29": 95515}
    more = {"2026-12-04": {"base": 80350, "title": "t", "url": "u"}}
    monkeypatch.setattr("app.ml_evidence.daily_price.NOTICES", more)
    none = Kiwoom(AssertionError("조회 금지"))
    _, sec = collect(tmp_path, "2026-12-05T09:41:00", none, closes=closes(b))
    assert sec["ledger_changed"] and sec["calls"] == {"token": 0, "chart": 0}
    b2 = LG.latest(tmp_path / EV, kst("2026-12-05T10:00:00")).ledger
    assert {d: x.base for d, x in b2.notices.items()} == {
        "2026-10-29": 95515,
        "2026-12-04": 80350,
    }
    monkeypatch.setattr("app.ml_evidence.daily_price.NOTICES", {})
    _, sec = collect(tmp_path, "2026-12-05T09:50:00", none, closes=closes(b))
    assert not sec["ledger_changed"] and sec["ledger"] == b2.sha


def test_devices_read_the_notice_from_the_ledger_not_from_their_code(
    tmp_path, monkeypatch
):
    """같은 이력을 받은 두 기기는 자기 코드의 공시 표가 달라도 판정이 같다."""
    b = bars(4)
    last, before = b[-1][4], b[-2][4]
    ex = {"pred": last - before + 80, "code": "", "ratio": "-0.10"}
    note = {"2026-12-04": {"base": before - 80, "title": "t", "url": "u"}}
    oci, got = tmp_path / "oci", []
    monkeypatch.setattr("app.ml_evidence.daily_price.NOTICES", note)
    rid, _ = collect(
        oci,
        "2026-12-05T08:42:00",
        Kiwoom(body(rows_of(b, d20261204=ex))),
        closes=closes(b),
    )
    for name, table in (("mac", note), ("pc", {})):
        monkeypatch.setattr(NT, "NOTICES", table)
        monkeypatch.setattr("app.ml_evidence.daily_price.NOTICES", table)
        carry(oci, tmp_path / name, rid, "2026-12-05T10:00:00")
        got.append(claims(tmp_path / name, "2026-12-05T11:00:00", "2026-12-04"))
    assert got[0] == got[1]
    assert (got[0]["2026-12-04"][0], got[0]["2026-12-04"][4]) == (J.EX, "notice")


# ---------------------------------------------------------------- 두 기기


def _five_days(oci: Path) -> list[str]:
    """OCI 다섯 회차 — 종가 정정(충돌) · 권리 정보가 뒤에 채워짐 · 공식 종가가 뒤에 붙음."""
    rids = []
    a = bars(3)
    rids.append(
        collect(
            oci, "2026-12-04T08:42:00", Kiwoom(body(rows_of(a))), closes=closes(a[:-1])
        )[0]
    )
    # 공식 종가만 뒤에 붙음(키움 조회 없음)
    rids.append(
        collect(
            oci,
            "2026-12-04T09:41:00",
            Kiwoom(AssertionError("조회 금지")),
            closes=closes(a),
        )[0]
    )
    # 12/4 분 — 12/2 종가가 5원 달라짐(원가격 충돌) · 12/4 는 권리 정보 없이 차이만
    b = bars(4)
    d2 = next(i for i, x in enumerate(b) if x[0] == "2026-12-02")
    b[d2] = (*b[d2][:4], b[d2][4] + 5)
    gap = b[-1][4] - b[-2][4] + 80  # 기준가 = 직전 종가 − 80원
    exrow = {"pred": gap, "code": "", "ratio": "-0.10"}
    rids.append(
        collect(
            oci,
            "2026-12-05T08:42:00",
            Kiwoom(body(rows_of(b, d20261204=exrow))),
            closes=closes(bars(4)),
        )[0]
    )
    # 12/7 분 — 12/4 권리 정보가 채워짐
    c = bars(5)
    filled = dict(exrow, code="4")
    rids.append(
        collect(
            oci,
            "2026-12-08T08:42:00",
            Kiwoom(body(rows_of(c, d20261204=filled))),
            closes=closes(c),
        )[0]
    )
    return rids


def test_sequential_and_skipping_devices_agree(tmp_path):
    oci, mac, pc = (tmp_path / n for n in ("oci", "mac", "pc"))
    rids = _five_days(oci)
    for i, r in enumerate(rids):
        carry(oci, mac, r, f"2026-12-0{4 + i}T10:00:00")
    carry(oci, pc, rids[-1], "2026-12-08T11:00:00")  # 중간 묶음을 모두 놓친 기기
    now = "2026-12-08T11:30:00"
    fm, fp = (LG.latest(r / EV, kst(now)) for r in (mac, pc))
    assert fm.ledger.sha == fp.ledger.sha and fm.received_at != fp.received_at
    a, b = claims(mac, now, "2026-12-07"), claims(pc, now, "2026-12-07")
    assert a == b
    assert a["2026-12-02"][0] == J.CONFLICT
    # 12/4 직전일(12/3)은 가격이 하나라 직전 종가로 쓰임 · 구분이 뒤에 채워져 키움 근거
    assert (a["2026-12-04"][0], a["2026-12-04"][4]) == (J.EX, "code")
    assert a["2026-12-03"][0] == J.REVIEW  # 앞날이 보류라 이어지는지 확인 못 함
    assert a["2026-12-07"][0] == J.OK and a["2026-12-07"][3]
    # 출처 칸(저장 기록에 들어감)도 같다 — 기기별 받은 시각은 들어가지 않음
    src = [
        ST.load(r, kst(now), Schedule.load(r), "2026-10-29", "2026-12-07").source()
        for r in (mac, pc)
    ]
    assert src[0] == src[1] and "received" not in json.dumps(src[0])


def test_older_bundle_arriving_later_does_not_win(tmp_path):
    oci, pc = tmp_path / "oci", tmp_path / "pc"
    rids = _five_days(oci)
    carry(oci, pc, rids[-1], "2026-12-08T11:00:00")
    want = claims(pc, "2026-12-08T12:00:00", "2026-12-07")
    carry(oci, pc, rids[0], "2026-12-08T11:50:00")  # 앞 묶음을 뒤늦게 받음
    assert claims(pc, "2026-12-08T12:00:00", "2026-12-07") == want


def test_partial_pull_shows_previous_ledger_then_same_result(tmp_path):
    """일부만 받은 묶음(manifest 없음)은 보이지 않는다 → 다시 받으면 같은 결과."""
    oci, pc = tmp_path / "oci", tmp_path / "pc"
    rids = _five_days(oci)
    carry(oci, pc, rids[0], "2026-12-04T10:00:00")
    m = json.loads((oci / EV / "runs" / rids[-1] / "manifest.json").read_bytes())
    sha = m["objects"][0]["sha256"]
    store.put_file(
        pc / EV, store.object_path(oci / EV, sha), sha
    )  # object 하나만 받고 끊김
    assert LG.latest(pc / EV, kst("2026-12-08T12:00:00")).run_id == rids[0]
    carry(oci, pc, rids[-1], "2026-12-08T12:10:00")
    assert LG.latest(pc / EV, kst("2026-12-08T12:20:00")).run_id == rids[-1]
    before = claims(pc, "2026-12-08T12:20:00", "2026-12-07")
    carry(oci, pc, rids[-1], "2026-12-08T12:30:00")  # 같은 묶음 다시 받기
    assert claims(pc, "2026-12-08T12:40:00", "2026-12-07") == before


# ---------------------------------------------------------------- 읽지 못할 때


@pytest.fixture()
def pc(tmp_path) -> tuple[Path, list[str]]:
    oci, dst = tmp_path / "oci", tmp_path / "pc"
    rids = _five_days(oci)
    for r in rids:
        carry(oci, dst, r, "2026-12-08T10:00:00")
    return dst, rids


NOW = "2026-12-08T12:00:00"


def test_damaged_newest_ledger_is_a_problem_not_a_fallback(pc):
    root, _ = pc
    sha = LG.latest(root / EV, kst(NOW)).ledger.sha
    p = store.object_path(root / EV, sha)
    raw = p.read_bytes()
    p.write_bytes(raw[:-1] + b" ")
    f = LG.latest(root / EV, kst(NOW))
    assert f.ledger is None and f.problem == "가격 근거 이력 파일이 없거나 손상됨"
    assert f.fix == LG.FIX_PULL  # 다시 가져오면 되살아남
    p.unlink()
    assert LG.latest(root / EV, kst(NOW)).problem
    p.write_bytes(raw)  # 다시 받으면 풀림
    assert LG.latest(root / EV, kst(NOW)).ledger.sha == sha


def test_unreadable_newer_manifest_is_a_problem_but_old_one_is_not(pc):
    root, rids = pc
    m = root / EV / "runs" / rids[-1] / "manifest.json"
    keep = m.read_bytes()
    m.write_bytes(b"{")
    f = LG.latest(root / EV, kst(NOW))
    # 가져오기는 묶음 기록을 고쳐 쓰지 않는다 — 다음 수집본이 와야 풀림
    assert (f.problem, f.fix) == ("가져온 묶음 기록을 읽지 못함", LG.FIX_NEXT)
    m.write_bytes(keep)
    old = root / EV / "runs" / "20261101T000000Z_00000001"
    old.mkdir()
    (old / "manifest.json").write_bytes(b"{")
    f = LG.latest(root / EV, kst(NOW))
    assert (f.problem, f.fix) == ("", "")


def test_only_unreadable_bundle_is_a_problem_and_old_unreadable_is_not(tmp_path):
    d = tmp_path / EV / "runs" / "20261208T000000Z_00000001"
    d.mkdir(parents=True)
    (d / "manifest.json").write_bytes(b"{")
    assert LG.latest(tmp_path / EV, kst(NOW)).problem
    d.rename(d.parent / "20261201T000000Z_00000001")
    f = LG.latest(tmp_path / EV, kst(NOW))
    assert f.problem == "" and f.ledger is None


def test_time_after_now_is_a_problem(pc):
    root, _ = pc
    assert LG.latest(root / EV, kst("2026-12-08T08:41:59")).problem == (
        "가격 근거를 받은 시각이 지금보다 뒤"
    )
    assert LG.latest(root / EV, kst("2026-12-08T08:42:00")).problem == ""


def test_other_kind_or_site_bundles_are_not_used(pc):
    root, rids = pc
    want = LG.latest(root / EV, kst(NOW))
    when = kst("2026-12-08T11:00:00")
    sec = {"ledger": "f" * 64, "target_day": "2026-12-07"}
    publish(root / EV, "20261208T020000Z_0000000a", when, sec, [], site="PC")
    publish(
        root / EV,
        "20261208T020100Z_0000000b",
        when,
        sec,
        [],
        kind="RESEARCH_REGISTRATION",
    )
    got = LG.latest(root / EV, kst(NOW))
    assert (got.run_id, got.newest_run) == (want.run_id, rids[-1])


def test_newer_bundle_that_lost_the_ledger_is_a_problem_here_but_oci_goes_on(pc):
    """OCI 가 앞 이력을 잇지 못했다고 적은 수집본 — 기기는 더 앞 이력으로 조용히 돌아가지 않는다(그 사이 충돌이 숨음)."""
    root, rids = pc
    rid, when = "20261208T234200Z_0000000a", kst("2026-12-09T08:42:00")
    now = kst("2026-12-09T10:00:00")
    for why, text in (
        ("기록을 읽지 못함", f"{LG.LOST} · 기록을 읽지 못함"),
        (None, LG.LOST),
    ):
        sec = {"ledger": None, "target_day": "2026-12-08", "reason": why}
        root2 = root.parent / f"copy{bool(why)}"
        shutil.copytree(root / EV, root2 / EV)
        publish(root2 / EV, rid, when, sec, [])
        f = LG.latest(root2 / EV, now)
        assert (f.ledger, f.problem, f.fix) == (None, text, LG.FIX_CHECK)
        assert (f.run_id, f.newest_run) == (rids[-1], rid)
        # 이력을 쌓는 OCI 는 읽을 수 있는 마지막 이력에서 다시 잇는다
        f = LG.latest(root2 / EV, now, building=True)
        assert f.problem == "" and f.ledger.sha == LG.latest(root / EV, now).ledger.sha
    # 가격 근거 칸이 아예 없는 수집본(기능 전 판)은 잃은 것이 아니다
    publish(root / EV, rid, when, None, [])
    f = LG.latest(root / EV, now)
    assert (f.problem, f.newest_run) == ("", rid) and f.ledger is not None


def test_no_store_and_old_bundles_mean_no_ledger(tmp_path):
    assert LG.latest(tmp_path / EV, kst(NOW)) == LG.Found()
    publish(
        tmp_path / EV, "20261207T234200Z_0000000a", kst("2026-12-08T08:42:00"), None, []
    )
    f = LG.latest(tmp_path / EV, kst(NOW))
    assert (f.ledger, f.problem, f.section) == (None, "", None) and f.newest_run


# ---------------------------------------------------------------- 마감 · 이어짐


def test_intraday_values_are_ignored(tmp_path):
    b = bars(4)
    collect(tmp_path, "2026-12-05T08:42:00", Kiwoom(body(rows_of(b))), closes=closes(b))
    led = LG.latest(tmp_path / EV, kst(NOW)).ledger
    days = [x[0] for x in b]
    end = {d: kst(d + "T15:30:00") for d in days}
    seen = led.days["2026-12-04"][0].look.observed_at
    assert J.judge(led, days, end.get)["2026-12-04"].kind == J.OK
    assert (
        J.judge(led, days, dict(end, **{"2026-12-04": seen}).get)["2026-12-04"].kind
        == J.OK
    )
    late = dict(end, **{"2026-12-04": kst("2026-12-05T08:42:01")})
    c = J.judge(led, days, late.get)["2026-12-04"]
    assert (c.kind, c.official) == (J.NONE, ())
    assert J.judge(led, days, lambda d: None)["2026-12-04"].kind == J.NONE


def test_missing_day_is_not_bridged(tmp_path):
    b = bars(4)
    rows = [r for r in rows_of(b) if r["dt"] != "20261202"]
    _, sec = collect(
        tmp_path, "2026-12-05T08:42:00", Kiwoom(body(rows)), closes=closes(b)
    )
    assert (sec["status"], sec["missing_days"]) == ("PARTIAL", ["2026-12-02"])
    a = claims(tmp_path, NOW, "2026-12-04")
    assert [a[d][0] for d in ("2026-12-02", "2026-12-03", "2026-12-04")] == [
        J.NONE,
        J.REVIEW,
        J.OK,
    ]


def test_missing_day_is_not_bridged_even_when_prices_happen_to_continue(tmp_path):
    """빠진 날의 앞 종가가 뒤 기준가와 우연히 같아도 이어진 것으로 보지 않음."""
    b = [
        ("2026-12-01", 100, 110, 90, 100),
        ("2026-12-02", 100, 110, 90, 100),
        ("2026-12-03", 100, 110, 90, 105),
    ]
    rows = [r for r in rows_of(b) if r["dt"] != "20261202"]
    collect(tmp_path, "2026-12-05T08:42:00", Kiwoom(body(rows)))
    led = LG.latest(tmp_path / EV, kst(NOW)).ledger
    c = J.judge(led, [x[0] for x in b], lambda d: kst(d + "T15:30:00"))["2026-12-03"]
    assert (c.kind, c.prev_close) == (J.REVIEW, None)


def test_last_day_counts_only_days_with_readable_prices(tmp_path):
    b = bars(4)
    rows = rows_of(b)
    rows[0]["cur_prc"] = ""  # 가장 최근 날(12/4) 종가가 빈 채로 옴
    collect(tmp_path, "2026-12-05T08:42:00", Kiwoom(body(rows)))
    found = LG.latest(tmp_path / EV, kst(NOW))
    assert found.ledger.last_day() == "2026-12-04"
    assert AR.last_day(found) == "2026-12-03"
    assert not AR.has_day(found, "2026-12-04")
