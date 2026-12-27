"""POC8-09 화면 상태(정상 · 기다림 · 확인 필요 · 보류 · 받기 실패)와 두 받기 길(AC3 · PLAN §6 · §7)."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app import pc_prevday_fill as pf
from app.grid_price import arrival as AR
from app.market_data_store import log_refresh
from app.ml_evidence import store
from app.oci_flow_import import PULL_TEXT, PullOutcome
from app.supply_fx_oil_store import FLOW_PULL_LOG_SOURCE
from tests import test_poc6_05_evidence_daily as D
from tests._poc8_08_fixture import kst
from tests._poc8_09_support import (
    AUTH,
    EV,
    REFUSED,
    Kiwoom,
    body,
    carry,
    collect,
    publish,
    rows_of,
)
from tests.test_poc6_29_morning_basis import EXPECTED, _seed
from tests.test_poc6_29_prevday_fill import NOW, _fill, _never
from tests.test_poc8_09_collect import World
from tests import test_poc8_09_board as B
from tests.test_poc8_09_board import BASE, oci_run, pull, rows_through, state
from tests.test_poc8_09_ledger import bars

DB = Path("state/market/market_data.sqlite")
env = B.env


def log_pull(root: Path, at: str, *, ok: bool, reason=None, tried=1) -> None:
    """[최신 자료 갱신]의 OCI 가져오기 기록 한 줄(실제 기록 함수 · 시각만 시험 값)."""
    db = root / DB
    db.parent.mkdir(parents=True, exist_ok=True)
    rid = f"r{at}"
    log_refresh(
        run_id=rid,
        source=FLOW_PULL_LOG_SOURCE,
        asof=at[:10],
        attempted=tried,
        success=int(ok),
        fail=int(not ok),
        runtime_seconds=0.0,
        error_summary=reason,
        db_path=db,
    )
    with sqlite3.connect(db) as con:
        con.execute(
            "UPDATE market_refresh_log SET created_at=? WHERE run_id=?",
            (store.iso(kst(at)), rid),
        )


def price(env, at):
    return state(env, at)["price"]


# ---------------------------------------------------------------- 기다림 · 받기 실패


def test_waiting_after_close_until_next_morning(env):
    oci_run(env, "2026-12-22T08:42:00", "2026-12-21")
    p = price(env, "2026-12-22T17:00:00")
    assert (p["state"], p["day"], p["last_ok"]) == ("waiting", BASE, "2026-12-21")
    assert (p["expected_at"], p["due"]) == ("2026-12-23T08:45:00+09:00", False)
    assert (p["save"], p["reason"]) == ("none", "")
    p = price(env, "2026-12-23T08:44:59")
    assert (p["state"], p["due"]) == ("waiting", False)
    # 예상 시각이 지났고 아직 받지 않음 — 다음 예상 시각과 함께 기다림
    p = price(env, "2026-12-23T08:50:00")
    assert (p["state"], p["due"]) == ("waiting", True)
    assert p["expected_at"] == "2026-12-23T09:45:00+09:00"


@pytest.mark.parametrize(
    "client, reason",
    [
        (Kiwoom({}, token=AUTH), "코드 8050"),
        (Kiwoom(REFUSED), "코드 1700"),
    ],
)
def test_oci_tried_and_failed_is_failed_with_reason(env, client, reason):
    root, oci = env["root"], env["root"] / "_oci"
    oci_run(env, "2026-12-22T08:42:00", "2026-12-21")
    collect(oci, "2026-12-23T08:42:00", client)
    pull(root, oci, "2026-12-23T08:42:00")
    p = price(env, "2026-12-23T08:50:00")
    assert (p["state"], p["reason_from"]) == ("failed", "oci") and reason in p["reason"]
    assert "203.0" not in p["reason"] and p["last_ok"] == "2026-12-21"
    assert p["expected_at"] == "2026-12-23T09:45:00+09:00"
    # 09:40 회차가 채우면 정상
    c = Kiwoom(body(rows_through(root, BASE)))
    collect(oci, "2026-12-23T09:41:00", c)
    pull(root, oci, "2026-12-23T09:41:00")
    assert price(env, "2026-12-23T09:50:00")["state"] == "ok"


def test_pull_failed_after_due_is_failed_from_pull(env):
    root = env["root"]
    oci_run(env, "2026-12-22T08:42:00", "2026-12-21")
    log_pull(root, "2026-12-22T17:00:00", ok=False, reason="어제 실패")
    assert price(env, "2026-12-23T08:50:00")["state"] == "waiting"  # 예상 시각 전 기록
    log_pull(root, "2026-12-23T08:46:00", ok=False, reason="OCI 접속 실패")
    p = price(env, "2026-12-23T08:50:00")
    assert (p["state"], p["reason"], p["reason_from"]) == (
        "failed",
        "OCI 접속 실패",
        "pull",
    )
    # 저장본만 다시 쓴 기록(가져오기 시도 0)은 받기 시도로 보지 않는다
    log_pull(root, "2026-12-23T08:48:00", ok=True, tried=0)
    assert price(env, "2026-12-23T08:50:00")["reason_from"] == "pull"
    log_pull(root, "2026-12-23T08:49:00", ok=True)
    # 가져오기는 됐는데 새 수집본이 아직 없음 — 09:40 수집이 남아 있는 동안은 기다림(이유 · 다음 시각과 함께)
    p = price(env, "2026-12-23T08:50:00")
    assert (p["state"], p["reason_from"]) == ("waiting", "bundle")
    assert p["reason"] == "받은 마지막 OCI 수집본이 12/22 08:42 것"
    assert p["expected_at"] == "2026-12-23T09:45:00+09:00"
    log_pull(root, "2026-12-23T09:44:59", ok=True)
    assert price(env, "2026-12-23T09:50:00")["state"] == "waiting"
    log_pull(root, "2026-12-23T09:45:00", ok=True)
    p = price(env, "2026-12-23T09:50:00")
    assert (p["state"], p["reason_from"]) == ("failed", "bundle")
    assert p["expected_at"] == "2026-12-24T08:45:00+09:00"


def test_no_bundle_at_all(env):
    p = price(env, "2026-12-23T08:50:00")
    assert (p["state"], p["evidence"]["id"]) == ("waiting", None)
    log_pull(env["root"], "2026-12-23T08:46:00", ok=True)
    p = price(env, "2026-12-23T08:50:00")
    assert (p["state"], p["reason"]) == ("waiting", "OCI 수집본이 아직 없음")


def test_blocked_text_offers_receiving_only_when_not_received(env):
    oci_run(env, "2026-12-22T08:42:00", "2026-12-21")
    text = state(env, "2026-12-22T17:00:00")["forward"]["blocked"]
    assert text.endswith("— [최신 자료 갱신]으로 받거나 [가격 근거 저장] 뒤 시작")
    oci_run(env, "2026-12-23T08:42:00", BASE, d20261222={"pred": 180})
    text = state(env, "2026-12-23T08:50:00")["forward"]["blocked"]
    assert text.endswith("(직전 종가와 차이) — [가격 근거 저장] 뒤 시작")


def test_unreadable_kiwoom_row_says_so(env):
    """키움 값이 왔지만 읽지 못한 날 — '아직 없음'으로 적지 않는다."""
    oci_run(env, "2026-12-23T08:42:00", BASE, d20261222={"cur_prc": ""})
    p = price(env, "2026-12-23T08:50:00")
    assert (p["state"], p["why"]) == ("review", "키움 가격을 읽을 수 없음")
    r = p["rows"][0]
    assert (r["day"], r["source"], r["why"]) == (BASE, "oci", p["why"])


def test_prevday_result_counts_as_a_pull(env, monkeypatch, tmp_path):
    f = tmp_path / "prevday.json"
    monkeypatch.setattr(pf, "PREVDAY_FILE", f)
    item = {"status": "failed", "pulled": True, "reason": "OCI 접속 실패"}
    f.write_text(
        json.dumps({"finished_at": "2026-12-22T23:47:00Z", "items": {"price": item}})
    )
    p = price(env, "2026-12-23T08:50:00")
    assert (p["state"], p["reason"], p["reason_from"]) == (
        "failed",
        "OCI 접속 실패",
        "pull",
    )
    f.write_text(
        json.dumps(
            {
                "finished_at": "2026-12-22T23:47:00Z",
                "items": {"price": dict(item, pulled=False)},
            }
        )
    )
    assert price(env, "2026-12-23T08:50:00")["state"] == "waiting"


def test_rows_show_recent_twenty_and_every_stuck_day(env):
    oci_run(env, "2026-12-23T08:42:00", BASE, d20261210={"pred": 180})
    p = price(env, "2026-12-23T08:50:00")
    days = [r["day"] for r in p["rows"]]
    assert days == sorted(days, reverse=True) and days[0] == BASE and len(days) == 20
    r = next(x for x in p["rows"] if x["day"] == "2026-12-10")
    assert (r["status"], r["source"]) == ("need", "oci") and r["ohlc"] and r["why"]
    assert [x["day"] for x in p["past"]] == ["2026-12-10"]


def test_old_stuck_day_stays_in_the_table(env):
    B.only_oci(env)
    oci_run(env, "2026-12-23T08:42:00", BASE, **B.PENDING)
    p = price(env, "2026-12-23T08:50:00")
    days = [r["day"] for r in p["rows"]]
    assert len(days) == 21 and days[-1] == "2026-10-29"
    assert [x["day"] for x in p["past"]] == ["2026-10-29"]


def test_days_never_received_are_not_listed_as_left_to_check(env):
    """근거를 한 번도 받지 않은 기기 — 지난 날 전부를 '확인이 남은 날'로 늘어놓지 않음."""
    B.only_oci(env)
    p = price(env, "2026-12-23T08:50:00")
    assert (p["past"], p["last_ok"], p["state"]) == ([], None, "waiting")


def test_held_day_never_offers_saving(env):
    from app.grid_compare import price_status as PS
    from app.grid_compare import view as V

    B.manual(env, BASE, [83100, 83505, 82700, 83205])
    oci_run(env, "2026-12-23T08:42:00", BASE)
    ctx = V.Context.load(env["root"], kst("2026-12-23T08:50:00"))
    p = PS.build(env["root"], ctx.now, ctx.board, BASE, {}, {BASE: None})
    assert (p["state"], p["save"]) == ("hold", "none")


# ---------------------------------------------------------------- 도착 시각 표시


@pytest.mark.parametrize(
    "now, want",
    [
        ("2026-12-23T08:44:59", "2026-12-23T08:45:00"),
        ("2026-12-23T08:45:00", "2026-12-23T09:45:00"),
        ("2026-12-23T09:45:00", "2026-12-24T08:45:00"),
        ("2026-12-23T23:00:00", "2026-12-24T08:45:00"),
    ],
)
def test_usual_time_is_only_an_estimate_after_now(now, want):
    assert AR.usual_after(kst(now)) == kst(want)
    assert AR.first_usual("2026-12-22") == kst("2026-12-23T08:45:00")


# ---------------------------------------------------------------- 전일 자료 보충(가격 근거만 없을 때)

B2 = [
    ("2026-10-28", 100, 110, 90, 100),
    ("2026-10-29", 101, 111, 95, 105),
]


def price_bundle(tmp: Path, at="2026-10-30T08:42:00") -> tuple[Path, str]:
    oci = tmp / "oci"
    rid, sec = collect(oci, at, Kiwoom(body(rows_of(B2))))
    assert sec["status"] == "OK"
    return oci, rid


def flows_ok(tmp: Path) -> Path:
    return _seed(tmp, flows_last=EXPECTED)  # 수급은 기준일까지 있음


def ev_of(db: Path) -> Path:
    return db.parent / "evidence"


def test_price_alone_missing_still_pulls(tmp_path):
    db = flows_ok(tmp_path)
    oci, rid = price_bundle(tmp_path)
    asked = []

    def puller():
        asked.append(1)
        put(oci, ev_of(db), rid)
        return PullOutcome("ok")

    out = _fill(
        db,
        kospi_refresher=_never,
        flows_refresher=_never,
        vix_refresher=_never,
        fxwti_refresher=_never,
        price_puller=puller,
    )
    it = out["items"]
    assert it["flows"]["status"] == "already" and asked == [1]
    assert it["price"] == {
        "label": "가격 근거",
        "status": "fetched",
        "before": None,
        "after": EXPECTED,
        "reason": None,
        "pulled": True,
    }


def put(oci: Path, root: Path, rid: str) -> None:
    """`carry` 는 저장소 뿌리를 받으므로 보관소 폴더로 바로 옮긴다."""
    data = (oci / EV / "runs" / rid / "manifest.json").read_bytes()
    for o in json.loads(data)["objects"]:
        store.put_file(root, store.object_path(oci / EV, o["sha256"]), o["sha256"])
    store.publish_copied(root, data, lambda: {"copied_at_pc": store.iso(NOW)})


def test_price_already_there_is_not_pulled(tmp_path):
    db = flows_ok(tmp_path)
    oci, rid = price_bundle(tmp_path)
    put(oci, ev_of(db), rid)
    out = _fill(db, flows_refresher=_never, vix_refresher=_never, price_puller=_never)
    p = out["items"]["price"]
    assert (p["status"], p["after"], p["pulled"]) == ("already", EXPECTED, False)


def test_flow_pull_brings_price_without_second_pull(tmp_path):
    db = _seed(tmp_path, flows_last="2026-10-28")
    oci, rid = price_bundle(tmp_path)

    def flows(skip):
        assert skip is False
        put(oci, ev_of(db), rid)
        return []

    out = _fill(db, flows_refresher=flows, vix_refresher=_never, price_puller=_never)
    assert out["items"]["flows"]["via"] == "pull"
    p = out["items"]["price"]
    assert (p["status"], p["pulled"]) == ("fetched", True)


def test_flow_pull_without_price_reports_why_and_does_not_pull_again(tmp_path):
    db = _seed(tmp_path, flows_last="2026-10-28")
    out = _fill(
        db, flows_refresher=lambda s: [], vix_refresher=_never, price_puller=_never
    )
    p = out["items"]["price"]
    assert (p["status"], p["reason"]) == ("unchanged", "OCI 수집본이 아직 없음")


@pytest.mark.parametrize(
    "problems, status, reason",
    [
        (["OCI 연결 실패"], "failed", "OCI 연결 실패"),
        ([f"수급 · {PULL_TEXT['timeout']}"], "failed", PULL_TEXT["timeout"]),
        # 받은 뒤 PC 표에 반영하다 실패 — 가져오기 자체는 됐다
        (["코스피 수급 반영 실패"], "unchanged", "OCI 수집본이 아직 없음"),
    ],
)
def test_flow_pull_failure_is_told_as_a_price_failure_too(
    tmp_path, problems, status, reason
):
    """수급 단계의 가져오기가 실패했는데 가격 근거를 '그대로'로 적지 않는다."""
    db = _seed(tmp_path, flows_last="2026-10-28")
    out = _fill(
        db,
        flows_refresher=lambda s: problems,
        vix_refresher=_never,
        price_puller=_never,
    )
    p = out["items"]["price"]
    assert out["items"]["flows"]["status"] == "failed"
    assert (p["status"], p["reason"], p["pulled"]) == (status, reason, True)


def test_flow_step_crash_is_a_price_failure_too(tmp_path):
    db = _seed(tmp_path, flows_last="2026-10-28")

    def boom(skip):
        raise RuntimeError("x")

    out = _fill(db, flows_refresher=boom, vix_refresher=_never, price_puller=_never)
    p = out["items"]["price"]
    assert (p["status"], p["reason"]) == ("failed", pf.ERROR_TEXT)


@pytest.mark.parametrize(
    "puller, status, reason",
    [
        (lambda: PullOutcome("failed", "OCI 접속 실패"), "failed", "OCI 접속 실패"),
        (lambda: PullOutcome("failed"), "failed", pf.ERROR_TEXT),
        (lambda: (_ for _ in ()).throw(OSError("x")), "failed", pf.ERROR_TEXT),
        (lambda: PullOutcome("ok"), "unchanged", "OCI 수집본이 아직 없음"),
    ],
)
def test_price_failure_does_not_touch_other_items(tmp_path, puller, status, reason):
    db = flows_ok(tmp_path)
    out = _fill(db, flows_refresher=_never, vix_refresher=_never, price_puller=puller)
    it = out["items"]
    assert out["status"] == "done"
    assert (it["price"]["status"], it["price"]["reason"]) == (status, reason)
    assert it["flows"]["status"] == it["kospi"]["status"] == "already"


def test_oci_price_failure_reason_reaches_the_item(tmp_path):
    db = flows_ok(tmp_path)
    oci = tmp_path / "oci"
    rid, _ = collect(oci, "2026-10-30T08:42:00", Kiwoom({}, token=AUTH))

    def puller():
        put(oci, ev_of(db), rid)
        return PullOutcome("ok")

    out = _fill(db, flows_refresher=_never, vix_refresher=_never, price_puller=puller)
    p = out["items"]["price"]
    assert p["status"] == "unchanged" and "코드 8050" in p["reason"]


# ---------------------------------------------------------------- 새 · 옛 묶음과 받는 쪽


world = D.world


def test_flow_import_result_is_same_with_and_without_price_section(world, tmp_path):
    """수급 반영 코드(이번에 고치지 않음)는 새 칸이 든 묶음에서도 수급 칸만 본다 — 결과가 같다."""
    from app.oci_flow_import import apply_evidence_flows

    at = datetime(2026, 12, 4, 23, 42, tzinfo=timezone.utc)
    got = {}
    for name, client in (
        ("good", Kiwoom(body(rows_of(bars(4))))),
        ("bad", Kiwoom(REFUSED)),
    ):
        for part in ("collect", "pc"):
            (tmp_path / f"{name}_{part}.sqlite").write_bytes(world["db"].read_bytes())
        w = dict(world, root=tmp_path / name, db=tmp_path / f"{name}_collect.sqlite")
        _, m = World(w).run(at, client)
        assert store.validate_manifest(m) == []
        r = apply_evidence_flows(
            db_path=tmp_path / f"{name}_pc.sqlite", root=tmp_path / name, refresh_id="t"
        )
        got[name] = (
            len(r.applied),
            len(r.excluded),
            r.failed_run,
            r.fail_reason,
            r.counts,
        )
    assert got["good"] == got["bad"] and got["good"][2] is None and got["good"][0] == 1


def test_old_bundle_without_price_section_is_waiting_not_error(env):
    root = env["root"]
    publish(
        root / "_oci" / EV,
        "20261222T234200Z_0000000a",
        kst("2026-12-23T08:42:00"),
        None,
        [],
    )
    assert pull(root, root / "_oci", "2026-12-23T08:42:00")["status"] == "OK"
    p = price(env, "2026-12-23T08:50:00")
    assert (p["state"], p["reason_from"]) == ("waiting", None)
    log_pull(root, "2026-12-23T08:46:00", ok=True)
    p = price(env, "2026-12-23T08:50:00")
    assert (p["state"], p["reason"]) == (
        "waiting",
        "OCI 수집본에 가격 근거가 아직 없음",
    )


def test_carry_helper_matches_real_pull(env, tmp_path_factory):
    """시험 도구가 옮긴 모양 = 실제 가져오기가 남긴 모양(manifest 바이트 · object 목록)."""
    root, oci = env["root"], env["root"] / "_oci"
    rid, _ = oci_run(env, "2026-12-23T08:42:00", BASE)
    other = tmp_path_factory.mktemp("c")
    carry(oci, other, rid, "2026-12-23T08:47:00")
    for a in (root / EV, other / EV):
        assert (a / "runs" / rid / "manifest.json").read_bytes() == (
            oci / EV / "runs" / rid / "manifest.json"
        ).read_bytes()
        assert (
            store.damaged_objects(
                a, json.loads((a / "runs" / rid / "manifest.json").read_bytes())
            )
            == []
        )
