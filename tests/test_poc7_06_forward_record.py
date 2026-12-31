"""POC7-06 기록 경로(공통 판정 연결 · 형식 v2 · 이미 있음 · 화면이 본 것 · 마감) · 상태 조회 · PC 서버 요청 · 명령어.

임시 시세 DB · 임시 연구 폴더만 쓴다(라이브 DB 를 열지 않음). 서버는 라우터만 붙인 앱 + TestClient.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import shutil
import sqlite3
import threading
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import api_forward_record as API
from app import trading_day_once as TD
from app.candidate_compare.flow import run_lock
from app.candidate_scoring import current as CUR
from app.candidate_scoring import flow as FL
from app.candidate_scoring import forward as FW
from app.candidate_scoring import gate as GT
from app.candidate_scoring.protocol import SCHEMA, CheckRequired
from tests._poc7_04_support import trading
from tests._poc7_06_support import FINISHED, REFRESH_ID, put_manual, put_refresh
from tests.test_poc7_05_candidate_scoring import make_cfg
from tests.test_poc7_05_candidate_scoring_current import SIGNAL, make_market

# 시험 fixture 가 바꿔 끼우기 전 원래 함수 — 실제 묶음 작업 상태 · 서버 첫 복구
REAL_BUNDLE_RUNNING = API._bundle_running
REAL_BUNDLE_MARK = API._bundle_mark
REAL_NORMALIZE = API._normalize
KST = timezone(timedelta(hours=9))
SUN = datetime(2026, 11, 22, 12, tzinfo=KST)  # 기대 주 11/20 · 마감 11/23 09:00
OPEN = datetime(2026, 11, 23, 9, tzinfo=KST)


@pytest.fixture(scope="module")
def base(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("p706r").resolve()
    db = make_market(tmp)
    cfg = make_cfg(tmp, tmp / "locked")
    now = datetime(2026, 11, 27, tzinfo=timezone.utc)
    FL.explore(cfg, now)
    FL.prepare(cfg, now.replace(minute=1))
    return {"tmp": tmp, "db": db, "cfg": cfg}


@pytest.fixture
def env(base, tmp_path):
    db = tmp_path / "market_data.sqlite"
    shutil.copy(base["db"], db)
    root = tmp_path / "research"
    shutil.copytree(base["cfg"].root, root)
    return {"db": db, "cfg": dataclasses.replace(base["cfg"], root=root)}


def rec(env, now=SUN, **kw):
    return FW.record(env["db"], env["cfg"], lambda: now, is_trading=trading, **kw)


def files(env):
    d = env["cfg"].root / "forward"
    return sorted(p.name for p in d.iterdir()) if d.exists() else []


# ── 기록 경로 ─────────────────────────────────────────────


def test_record_writes_v2_with_refresh_and_reads_back(env):
    out = rec(env)
    body = json.loads((env["cfg"].root / "forward" / f"{SIGNAL}.json").read_text())
    assert body["schema"] == FW.SCHEMA_V2 and "kind" not in body
    assert body["refresh"] == {
        "id": REFRESH_ID,
        "finished_at": FINISHED,
        "price_fail_count": 1,
    }
    seal = json.loads((env["cfg"].root / "forward" / f"{SIGNAL}.seal.json").read_text())
    raw = (env["cfg"].root / "forward" / f"{SIGNAL}.json").read_bytes()
    assert (
        seal["record_sha256"] == hashlib.sha256(raw).hexdigest()
    )  # 갱신 칸도 본문 해시로 보호
    assert out["seal"]["kind"] == "prospective"
    view = FW.forward_view(env["cfg"], SIGNAL)
    assert (
        view["state"] == "ok"
        and view["refresh"] == body["refresh"]
        and view["schema"] == FW.SCHEMA_V2
    )


@pytest.mark.parametrize(
    "setup,code",
    [
        (lambda db: put_refresh(db, status="running"), "MARKET_RUNNING"),
        (lambda db: put_refresh(db, status="failed"), "MARKET_NOT_DONE"),
        (
            lambda db: put_manual(
                db,
                "krx_ingest",
                status="ok",
                started="2026-11-21T07:30:00Z",
                finished="2026-11-21T07:40:00Z",
            ),
            "MANUAL_AFTER",
        ),
        (
            lambda db: put_manual(
                db,
                "daily_prices",
                status="running",
                started="2026-11-22T00:00:00Z",
                finished=None,
            ),
            "MANUAL_INTERRUPTED",
        ),
        (lambda db: put_refresh(db, fail=None), "UNKNOWN"),
    ],
)
def test_gate_refusal_writes_nothing(env, setup, code):
    setup(env["db"])
    with pytest.raises(GT.GateRefused) as e:
        rec(env)
    assert e.value.gate["code"] == code and files(env) == []


def test_market_none_refused(env):
    with sqlite3.connect(env["db"]) as con:
        con.execute("DELETE FROM market_refresh_state")
    with pytest.raises(GT.GateRefused, match="시장 자료 갱신 기록이 없습니다"):
        rec(env)


def test_week_not_ready_refused_with_reason(env):
    later = datetime(2026, 11, 28, 12, tzinfo=KST)  # 11/27 주를 기대 · 가격 끝일 11/23
    with pytest.raises(GT.GateRefused) as e:
        rec(env, later)
    assert e.value.gate[
        "code"
    ] == "WEEK_NOT_READY" and "11/27(금) 가격이 아직 없음" in str(e.value)
    assert files(env) == []


def test_partial_price_failure_is_recorded_in_body(env):
    put_refresh(env["db"], fail=8, success=42)
    out = rec(env)
    assert out["refresh"]["price_fail_count"] == 8


def test_already_shows_kept_content_before_gate(env):
    first = rec(env)
    put_refresh(
        env["db"], status="running"
    )  # 갱신 중이어도 이미 있는 기록은 그대로 보여 줌
    with pytest.raises(FW.Already, match="이미 있음") as e:
        rec(env)
    assert e.value.signal == SIGNAL and e.value.view["state"] == "ok"
    assert e.value.view["confirmed_at"] == first["seal"]["confirmed_at"]
    assert files(env) == [f"{SIGNAL}.json", f"{SIGNAL}.seal.json"]


@pytest.mark.parametrize(
    "expect",
    [
        {"signal": "2026-11-13", "refresh_id": REFRESH_ID},
        {"signal": SIGNAL, "refresh_id": "r-old"},
        {"signal": SIGNAL, "refresh_id": None},
    ],
)
def test_stale_view_writes_nothing(env, expect):
    with pytest.raises(FW.StaleView):
        rec(env, expect=expect)
    assert files(env) == []


def test_screen_request_refused_after_deadline_but_cli_records_retrospective(env):
    with pytest.raises(FW.DeadlinePassed):
        rec(
            env,
            OPEN,
            expect={"signal": SIGNAL, "refresh_id": REFRESH_ID},
            before_deadline=True,
        )
    assert files(env) == []
    out = rec(env, OPEN + timedelta(minutes=30))  # 명령어 = 판정 Q4 (a) 회고로 기록
    assert out["seal"]["kind"] == "retrospective"


def test_deadline_crossed_during_processing_is_retrospective(env):
    """화면 요청 — 요청 받은 시각(판정 · 마감) 08:59:58 · 확정 시각 09:00:00.1 → POC7-05 규칙대로 회고."""
    times = iter(
        [
            OPEN
            - timedelta(
                seconds=2
            ),  # 요청 받은 시각(최근 완료 주 · 마감 판정 · 검증 r1 F1)
            OPEN - timedelta(milliseconds=500),  # 생성 시각
            OPEN + timedelta(milliseconds=100),  # 확정 시각
        ]
    )
    out = FW.record(
        env["db"],
        env["cfg"],
        lambda: next(times),
        is_trading=trading,
        expect={"signal": SIGNAL, "refresh_id": REFRESH_ID},
        before_deadline=True,
    )
    assert out["seal"]["kind"] == "retrospective"


def test_unsealed_v2_body_sealed_only_with_same_refresh(env, monkeypatch):
    real = FL._write

    def stop_at_seal(root, path, obj):
        if str(path).endswith(".seal.json"):
            raise OSError("멈춤")
        return real(root, path, obj)

    monkeypatch.setattr(FL, "_write", stop_at_seal)
    with pytest.raises(OSError):
        rec(env)
    monkeypatch.setattr(FL, "_write", real)
    assert FW.forward_view(env["cfg"], SIGNAL)["state"] == "unsealed"
    put_refresh(env["db"], refresh_id="r-new")  # 같은 자료 · 다른 완료 갱신
    with pytest.raises(CheckRequired, match="지금 계산"):
        rec(env)
    put_refresh(env["db"])
    assert rec(env)["seal"]["kind"] == "prospective"


# ── 형식 v1 / v2 엄격 읽기 ─────────────────────────────────


def _body(env):
    rec(env)
    return json.loads((env["cfg"].root / "forward" / f"{SIGNAL}.json").read_text())


@pytest.mark.parametrize(
    "edit,ok",
    [
        (lambda b: b, True),
        (
            lambda b: {k: v for k, v in b.items() if k != "refresh"},
            False,
        ),  # v2 인데 갱신 칸 없음
        (lambda b: {**b, "kind": "prospective"}, False),  # v2 인데 옛 형식 칸
        (lambda b: {**b, "schema": SCHEMA["forward"]}, False),  # v1 인데 갱신 칸
        (
            lambda b: {
                **{k: v for k, v in b.items() if k != "refresh"},
                "schema": SCHEMA["forward"],
            },
            True,
        ),
        (lambda b: {**b, "refresh": {**b["refresh"], "extra": 1}}, False),
        (lambda b: {**b, "refresh": {**b["refresh"], "id": ""}}, False),
        (lambda b: {**b, "refresh": {**b["refresh"], "finished_at": "어제"}}, False),
        (
            lambda b: {
                **b,
                "refresh": {**b["refresh"], "finished_at": "2026-11-23T07:00:00"},
            },
            False,
        ),
        (lambda b: {**b, "refresh": {**b["refresh"], "price_fail_count": -1}}, False),
        (lambda b: {**b, "refresh": {**b["refresh"], "price_fail_count": True}}, False),
        (lambda b: {**b, "refresh": None}, False),
        (lambda b: {**b, "schema": "poc7_05_forward_v3"}, False),
    ],
)
def test_parse_body_is_strict_per_schema(env, edit, ok):
    raw = json.dumps(edit(_body(env))).encode()
    if ok:
        FW.parse_body(raw, SIGNAL)
    else:
        with pytest.raises((ValueError, KeyError, TypeError)):
            FW.parse_body(raw, SIGNAL)


def test_v1_sealed_record_reads_as_not_recorded_refresh(env):
    """11/27 실제 기록과 같은 이전 형식(v1) — v1 규칙으로 읽고 갱신 정보 = 미기록(None)."""
    body = _body(env)
    v1 = {
        **{k: v for k, v in body.items() if k != "refresh"},
        "schema": SCHEMA["forward"],
    }
    p = env["cfg"].root / "forward" / f"{SIGNAL}.json"
    raw = json.dumps(v1).encode()
    p.write_bytes(raw)
    sp = env["cfg"].root / "forward" / f"{SIGNAL}.seal.json"
    seal = json.loads(sp.read_text())
    sp.write_text(
        json.dumps({**seal, "record_sha256": hashlib.sha256(raw).hexdigest()})
    )
    view = FW.forward_view(env["cfg"], SIGNAL)
    assert (
        view["state"] == "ok"
        and view["refresh"] is None
        and view["schema"] == SCHEMA["forward"]
    )
    from app.candidate_scoring import screen

    week = {
        "kind": "official",
        "combo": view["chosen"],
        "lock": view["lock"],
        "ranges": {},
        "forward": {**view, "lock_ok": True},
    }
    week["ranges"] = {
        r: {"base": view["ranges"][r]["base"], "exp": view["ranges"][r]["exp"]}
        for r in view["ranges"]
    }
    assert screen._forward_line(week).endswith(
        "확정에 쓴 시장 자료 갱신: 미기록(이전 형식 기록)"
    )


# ── 화면 상태 조회(가벼움) · PC · 명령어 같은 판정 ─────────────


@pytest.mark.parametrize(
    "setup,code",
    [
        (lambda db: None, "OK"),
        (lambda db: put_refresh(db, status="running"), "MARKET_RUNNING"),
        (
            lambda db: put_manual(
                db,
                "krx_ingest",
                status="ok",
                started="2026-11-21T07:30:00Z",
                finished="2026-11-21T07:40:00Z",
            ),
            "MANUAL_AFTER",
        ),
    ],
)
def test_status_and_record_judge_the_same(env, setup, code):
    setup(env["db"])
    st = FW.status(env["db"], env["cfg"], SUN, is_trading=trading)
    assert st["gate"]["code"] == code
    if code == "OK":
        rec(env)
    else:
        with pytest.raises(GT.GateRefused) as e:
            rec(env)
        assert e.value.gate["code"] == st["gate"]["code"]


def test_status_fields_before_and_after_record(env):
    st = FW.status(env["db"], env["cfg"], SUN, is_trading=trading)
    assert st["week"]["expected"] == SIGNAL and st["week"]["state"] == "ready"
    assert st["deadline"] == {
        "signal": SIGNAL,
        "entry_date": "2026-11-23",
        "open_at": "2026-11-23T09:00:00+09:00",
        "passed": False,
    }
    assert st["record"]["state"] == "none" and st["names"] == {}
    assert st["gate"]["refresh"]["refresh_id"] == REFRESH_ID
    rec(env)
    st = FW.status(env["db"], env["cfg"], SUN, is_trading=trading)
    assert st["record"]["state"] == "ok" and st["record"]["kind"] == "prospective"
    codes = {c for r in st["record"]["ranges"].values() for x in r.values() for c in x}
    assert set(st["names"]) == codes and all(st["names"].values())
    assert (
        FW.status(env["db"], env["cfg"], OPEN, is_trading=trading)["deadline"]["passed"]
        is True
    )


# ── PC 서버 요청 ───────────────────────────────────────────


@pytest.fixture
def client(env, monkeypatch):
    app = FastAPI()
    app.include_router(API.router)
    monkeypatch.setattr(API, "LOOPBACK_CLIENTS", {"testclient"})
    monkeypatch.setattr(API, "paths", lambda: (env["db"], env["cfg"]))
    monkeypatch.setattr(API, "_normalize", lambda db: None)
    monkeypatch.setattr(API, "_bundle_running", lambda: False)
    monkeypatch.setattr(
        API, "_bundle_mark", lambda: (False, None)
    )  # 다른 시험이 남긴 묶음 상태와 무관
    monkeypatch.setattr(API, "_now", lambda: SUN)
    monkeypatch.setattr(CUR.CU, "default_is_trading", trading)
    monkeypatch.setattr(TD, "once", lambda: trading)  # 상태 조회의 판정(POC8-10)
    return TestClient(app, base_url="http://127.0.0.1:8000")


OK_BODY = {"signal": SIGNAL, "refresh_id": REFRESH_ID}


def test_api_status_then_record_then_already(client, env):
    st = client.get("/weekly/forward-record").json()
    assert st["gate"]["code"] == "OK" and st["bundle_running"] is False
    r = client.post("/weekly/forward-record", json=OK_BODY).json()
    assert r["outcome"] == "recorded" and r["status"]["record"]["state"] == "ok"
    again = client.post("/weekly/forward-record", json=OK_BODY).json()
    assert again["outcome"] == "already" and "이미 있음" in again["message"]
    assert files(env) == [f"{SIGNAL}.json", f"{SIGNAL}.seal.json"]
    # 응답을 놓친 뒤 다시 열기 = 상태 조회로 같은 기록
    assert (
        client.get("/weekly/forward-record").json()["record"]["confirmed_at"]
        == r["status"]["record"]["confirmed_at"]
    )


def test_api_bundle_running_refuses_and_status_shows_it(client, env, monkeypatch):
    monkeypatch.setattr(API, "_bundle_running", lambda: True)
    st = client.get("/weekly/forward-record").json()
    assert st["gate"]["code"] == "BUNDLE_RUNNING" and st["bundle_running"] is True
    r = client.post("/weekly/forward-record", json=OK_BODY).json()
    assert (
        r["outcome"] == "refused" and r["code"] == "BUNDLE_RUNNING" and files(env) == []
    )


@pytest.mark.parametrize(
    "body,setup,outcome,code",
    [
        ({"signal": SIGNAL, "refresh_id": "r-old"}, None, "stale", "STALE_VIEW"),
        (
            OK_BODY,
            lambda db: put_refresh(db, status="running"),
            "refused",
            "MARKET_RUNNING",
        ),
    ],
)
def test_api_refusals_write_nothing(client, env, body, setup, outcome, code):
    if setup:
        setup(env["db"])
    r = client.post("/weekly/forward-record", json=body).json()
    assert (r["outcome"], r["code"]) == (outcome, code) and files(env) == []


def test_api_deadline_uses_server_time(client, env, monkeypatch):
    monkeypatch.setattr(API, "_now", lambda: OPEN)
    r = client.post("/weekly/forward-record", json=OK_BODY).json()
    assert (
        r["outcome"] == "deadline"
        and files(env) == []
        and r["status"]["deadline"]["passed"] is True
    )


def test_api_busy_when_research_lock_held(client, env):
    with run_lock(env["cfg"].root):
        resp = client.post("/weekly/forward-record", json=OK_BODY)
    r = resp.json()
    assert resp.status_code == 409  # PLAN §4-2 · §5 S12
    assert (
        r["outcome"] == "busy"
        and r["status"]["gate"]["code"] == "OK"
        and files(env) == []
    )


def test_api_two_requests_race_leave_one_record(client, env):
    outs = []

    def go():
        outs.append(
            client.post("/weekly/forward-record", json=OK_BODY).json()["outcome"]
        )

    ts = [threading.Thread(target=go) for _ in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(60)
    assert sorted(outs) in (["already", "recorded"], ["busy", "recorded"])
    assert files(env) == [f"{SIGNAL}.json", f"{SIGNAL}.seal.json"]


@pytest.mark.parametrize(
    "headers,client_host",
    [
        ({}, "1.2.3.4"),
        ({"host": "example.com"}, "testclient"),
        ({"origin": "http://evil.example"}, "testclient"),
        ({"origin": "http://127.0.0.1:3001"}, "testclient"),
    ],
)
def test_api_pc_only(client, env, monkeypatch, headers, client_host):
    if client_host != "testclient":
        monkeypatch.setattr(API, "LOOPBACK_CLIENTS", {"127.0.0.1"})
    assert client.get("/weekly/forward-record", headers=headers).status_code == 403
    assert (
        client.post("/weekly/forward-record", json=OK_BODY, headers=headers).status_code
        == 403
    )
    assert files(env) == []


def test_api_origin_3000_and_json_only(client, env):
    ok = client.get(
        "/weekly/forward-record", headers={"origin": "http://localhost:3000"}
    )
    assert ok.status_code == 200
    plain = client.post(
        "/weekly/forward-record",
        content=json.dumps(OK_BODY),
        headers={"content-type": "text/plain", "origin": "http://localhost:3000"},
    )
    assert plain.status_code in (403, 422) and files(env) == []


def test_paths_must_match_cli_and_have_research_lock(tmp_path, monkeypatch):
    from app import market_data_store
    from app.candidate_scoring import protocol

    repo = tmp_path / "repo"
    (repo / "state" / "market").mkdir(parents=True)
    db = repo / "state" / "market" / "market_data.sqlite"
    db.write_bytes(b"")
    other = tmp_path / "other.sqlite"
    other.write_bytes(b"")
    real = protocol.Config
    monkeypatch.setattr(protocol, "REPO", repo)
    monkeypatch.setattr(
        protocol, "Config", lambda: dataclasses.replace(real(), root=repo / "research")
    )
    monkeypatch.setattr(market_data_store, "DEFAULT_DB_PATH", other)
    with pytest.raises(Exception) as e:
        API.paths()
    assert getattr(e.value, "status_code", None) == 403
    monkeypatch.setattr(market_data_store, "DEFAULT_DB_PATH", db)
    with pytest.raises(Exception) as e:
        API.paths()
    assert (
        getattr(e.value, "status_code", None) == 403 and "연구 폴더" in e.value.detail
    )
    (repo / "research" / "locks").mkdir(parents=True)
    got_db, cfg = API.paths()
    assert got_db == db and cfg.root == repo / "research"


# ── 명령어(record) — 파일 무변경 · 판정 사유가 CHECK_REQUIRED 로 ──


def test_cli_record_prints_gate_reason(env, monkeypatch, capsys):
    from tests.test_poc7_05_candidate_scoring_current import _cli

    mod = _cli()
    put_refresh(env["db"], status="running")
    monkeypatch.setattr(mod, "MARKET_DB", env["db"])
    monkeypatch.setattr(mod, "Config", lambda: env["cfg"])
    monkeypatch.setattr(CUR.CU, "default_is_trading", trading)
    monkeypatch.setattr(CUR, "_utcnow", lambda: SUN)
    monkeypatch.setattr(FW.record, "__defaults__", (lambda: SUN, None))
    assert mod.main(["record"]) == 2
    out = json.loads(
        capsys.readouterr().out.strip().splitlines()[-1].removeprefix("RESULT ")
    )
    assert (
        out["status"] == "CHECK_REQUIRED" and "시장 자료를 갱신하는 중" in out["error"]
    )
    assert files(env) == []


# ── 리뷰 F2 · F7 · F10 · C14 ────────────────────────────────


def test_cli_record_already_prints_kept_content(env, monkeypatch, capsys):
    """PLAN §4-3 — 같은 주를 다시 돌리면 ALREADY · 보관된 내용 · 종료 코드 0."""
    from tests.test_poc7_05_candidate_scoring_current import _cli

    mod = _cli()
    monkeypatch.setattr(mod, "MARKET_DB", env["db"])
    monkeypatch.setattr(mod, "Config", lambda: env["cfg"])
    monkeypatch.setattr(CUR.CU, "default_is_trading", trading)
    monkeypatch.setattr(FW.record, "__defaults__", (lambda: SUN, None))
    assert mod.main(["record"]) == 0
    capsys.readouterr()
    assert mod.main(["record"]) == 0
    out = json.loads(
        capsys.readouterr().out.strip().splitlines()[-1].removeprefix("RESULT ")
    )
    assert out["status"] == "ALREADY" and out["signal"] == SIGNAL
    assert (
        out["state"] == "ok"
        and out["kind"] == "prospective"
        and out["refresh"]["id"] == REFRESH_ID
    )


def test_api_recorded_retrospective_message(client, env, monkeypatch):
    times = iter(
        [OPEN - timedelta(seconds=2), OPEN - timedelta(seconds=1)]
        + [OPEN + timedelta(seconds=1)] * 10
    )
    monkeypatch.setattr(API, "_now", lambda: next(times))
    r = client.post("/weekly/forward-record", json=OK_BODY).json()
    assert r["outcome"] == "recorded" and "회고" in r["message"]


def test_status_marks_unsealed_body_from_other_refresh(env, monkeypatch):
    real = FL._write

    def stop_at_seal(root, path, obj):
        if str(path).endswith(".seal.json"):
            raise OSError("멈춤")
        return real(root, path, obj)

    monkeypatch.setattr(FL, "_write", stop_at_seal)
    with pytest.raises(OSError):
        rec(env)
    monkeypatch.setattr(FL, "_write", real)
    st = FW.status(env["db"], env["cfg"], SUN, is_trading=trading)
    assert st["record"]["state"] == "unsealed" and st["record"]["matches_now"] is True
    put_refresh(env["db"], refresh_id="r-new")
    st = FW.status(env["db"], env["cfg"], SUN, is_trading=trading)
    assert st["record"]["matches_now"] is False


def test_broken_record_shown_and_not_written(env, client):
    """C14 — 확정 파일만 남음 = 손상 · 상태에 보이고 확정은 쓰지 않음."""
    rec(env)
    (env["cfg"].root / "forward" / f"{SIGNAL}.json").unlink()
    st = client.get("/weekly/forward-record").json()
    assert st["record"]["state"] == "broken"
    r = client.post("/weekly/forward-record", json=OK_BODY).json()
    assert r["outcome"] == "error" and "손상" in r["message"]
    assert files(env) == [f"{SIGNAL}.seal.json"]


# ── 검증 r1 F1 · F2 · F3 ──────────────────────────────────


def _cross_during_compute(monkeypatch):
    """요청은 08:59:59 · 후보 계산이 끝나는 순간 09:00:01(검증 r1 F1 재현)."""
    t = [OPEN - timedelta(seconds=1)]
    real = CUR.this_week

    def week(*a, **k):
        got = real(*a, **k)
        t[0] = OPEN + timedelta(seconds=1)
        return got

    monkeypatch.setattr(CUR, "this_week", week)
    return lambda: t[0]


def test_deadline_crossed_during_compute_records_retrospective(env, monkeypatch):
    clock = _cross_during_compute(monkeypatch)
    out = FW.record(
        env["db"],
        env["cfg"],
        clock,
        is_trading=trading,
        expect={"signal": SIGNAL, "refresh_id": REFRESH_ID},
        before_deadline=True,
    )
    assert out["seal"]["kind"] == "retrospective"
    assert files(env) == [f"{SIGNAL}.json", f"{SIGNAL}.seal.json"]


def test_api_deadline_crossed_during_compute_records_retrospective(
    client, env, monkeypatch
):
    monkeypatch.setattr(API, "_now", _cross_during_compute(monkeypatch))
    r = client.post("/weekly/forward-record", json=OK_BODY).json()
    assert r["outcome"] == "recorded" and "회고" in r["message"]
    assert r["status"]["record"]["kind"] == "retrospective"


def test_deadline_checked_before_gate(env):
    put_refresh(env["db"], status="running")
    with pytest.raises(FW.DeadlinePassed):
        rec(env, OPEN, expect=OK_BODY, before_deadline=True)
    assert files(env) == []


@pytest.mark.parametrize(
    "setup,detail",
    [
        (
            lambda db: put_manual(
                db,
                "krx_ingest",
                status="paused",
                started="2026-11-22T00:00:00Z",
                finished="2026-11-22T00:10:00Z",
            ),
            "상태를 알 수 없음",
        ),
        (
            lambda db: put_refresh(
                db, started="2026-11-23T01:10:00Z", finished="2026-11-23T01:00:00Z"
            ),
            "시장 갱신 줄",
        ),
        (lambda db: put_refresh(db, status="halfway"), "시장 갱신 상태를 알 수 없음"),
    ],
)
def test_unprovable_rows_are_refused_unknown(env, setup, detail):
    """검증 r1 F2 재현 — 모르는 수동 상태 · 끝이 시작보다 앞선 시장 갱신 · 모르는 시장 상태 = UNKNOWN · 파일 0."""
    setup(env["db"])
    with pytest.raises(GT.GateRefused) as e:
        rec(env)
    assert e.value.gate["code"] == "UNKNOWN" and detail in e.value.gate["detail"]
    assert files(env) == []


def test_ingest_cli_creates_new_db_folder_like_before(tmp_path):
    """검증 r1 F3 재현 — 상위 폴더가 없는 새 DB 경로에서도 기존처럼 폴더 · DB 를 만들고 저장 · 'krx_ingest' ok."""
    from app import market_timeseries_refresh_state_store as TS
    from app.market_data_store import fetch_price_history
    from scripts.ingest_krx_timeseries import main as cli_main

    csv_path = tmp_path / "kodex200.csv"
    csv_path.write_text("종목코드,일자,종가\n069500,20241031,102\n", encoding="utf-8")
    db = tmp_path / "새경로" / "market" / "market_data.sqlite"
    rc = cli_main(
        [
            "benchmark",
            "--csv",
            str(csv_path),
            "--benchmark-id",
            "069500",
            "--benchmark-name",
            "KODEX 200",
            "--price-basis",
            "raw_close",
            "--db-path",
            str(db),
        ]
    )
    assert rc == 0 and len(fetch_price_history("069500", db_path=db)) == 1
    assert TS.read_state(db_path=db, scope="krx_ingest").last_attempt_status == "ok"


def test_record_refuses_refresh_rows_in_the_future(env):
    """r1 정정 검토 — 갱신 줄 시각이 요청 받은 시각보다 뒤(시계 이상) = UNKNOWN · 파일 0."""
    put_refresh(
        env["db"], started="2027-01-05T00:00:00Z", finished="2027-01-05T00:05:00Z"
    )
    with pytest.raises(GT.GateRefused) as e:
        rec(env)
    assert e.value.gate["code"] == "UNKNOWN" and files(env) == []
    assert (
        FW.status(env["db"], env["cfg"], SUN, is_trading=trading)["gate"]["code"]
        == "UNKNOWN"
    )


def test_ingest_cli_missing_csv_leaves_nothing_like_before(tmp_path):
    """r1 정정 검토 — CSV 가 없으면 쓰기 전에 끝남: 폴더 · DB · 잠금 · 상태 줄을 만들지 않음(기존 동작)."""
    from app import candidate_input_writes as CW
    from scripts.ingest_krx_timeseries import main as cli_main

    db = tmp_path / "없는" / "market_data.sqlite"
    with pytest.raises(FileNotFoundError):
        cli_main(
            [
                "benchmark",
                "--csv",
                str(tmp_path / "없음.csv"),
                "--benchmark-id",
                "069500",
                "--benchmark-name",
                "KODEX 200",
                "--price-basis",
                "raw_close",
                "--db-path",
                str(db),
            ]
        )
    assert not db.exists() and not CW.lock_path(db).exists() and not db.parent.exists()


# ── 검증 r2 F5 · F6 · F7 ──────────────────────────────────


def _bump(t):
    t[0] = OPEN + timedelta(seconds=1)


def test_api_deadline_passing_during_normalize_records_retrospective(
    client, env, monkeypatch
):
    """F5 ① — 08:59:59 접수 · 상태 정리 도중 09:00:01 → 마감 판정은 접수 시각 → 회고 확정."""
    t = [OPEN - timedelta(seconds=1)]
    monkeypatch.setattr(API, "_now", lambda: t[0])
    monkeypatch.setattr(API, "_normalize", lambda db: _bump(t))
    r = client.post("/weekly/forward-record", json=OK_BODY).json()
    assert (
        r["outcome"] == "recorded" and r["status"]["record"]["kind"] == "retrospective"
    )
    assert files(env) == [f"{SIGNAL}.json", f"{SIGNAL}.seal.json"]


def test_api_deadline_passing_during_lock_read_records_retrospective(
    client, env, monkeypatch
):
    """F5 ② — 연구 잠금 읽기 도중 마감 경과 → 회고 확정."""
    t = [OPEN - timedelta(seconds=1)]
    monkeypatch.setattr(API, "_now", lambda: t[0])
    real = FL.latest_lock

    def slow(root):
        got = real(root)
        _bump(t)
        return got

    monkeypatch.setattr(FL, "latest_lock", slow)
    r = client.post("/weekly/forward-record", json=OK_BODY).json()
    assert (
        r["outcome"] == "recorded" and r["status"]["record"]["kind"] == "retrospective"
    )


def test_record_received_is_function_start_for_cli(env, monkeypatch):
    """명령어 경로 — received 를 넘기지 않으면 함수 시작 시각(잠금 읽기 도중 마감 경과여도 그 시각으로 판정)."""
    t = [OPEN - timedelta(seconds=1)]
    real = FL.latest_lock

    def slow(root):
        got = real(root)
        _bump(t)
        return got

    monkeypatch.setattr(FL, "latest_lock", slow)
    out = FW.record(
        env["db"],
        env["cfg"],
        lambda: t[0],
        is_trading=trading,
        expect=OK_BODY,
        before_deadline=True,
    )
    assert out["seal"]["kind"] == "retrospective"


@pytest.mark.parametrize(
    "counts",
    [
        {"attempted": 50, "success": 49, "fail": 0},  # 실패 = 시도 − 성공 이 아님
        {
            "attempted": 50,
            "success": 0,
            "fail": 50,
        },  # 전량 실패는 기존 수집기에서 failed
        {"attempted": 0, "success": 0, "fail": 0},  # 가격을 받지 않은 완료
    ],
)
def test_impossible_completed_counts_refused(env, client, counts):
    """F6 — 정상 완료로 성립할 수 없는 개수 = UNKNOWN · 상태 조회 · 확정 모두 · 파일 0."""
    put_refresh(env["db"], **counts)
    with pytest.raises(GT.GateRefused) as e:
        rec(env)
    assert e.value.gate["code"] == "UNKNOWN"
    assert client.get("/weekly/forward-record").json()["gate"]["code"] == "UNKNOWN"
    r = client.post("/weekly/forward-record", json=OK_BODY).json()
    assert (r["outcome"], r["code"]) == ("refused", "UNKNOWN") and files(env) == []


@pytest.mark.parametrize(
    "sql,field",
    [
        ("UPDATE market_refresh_state SET last_attempt_status = X'FF'", "status"),
        ("UPDATE market_refresh_state SET price_fail_count = X'FF'", "fail"),
        ("UPDATE market_refresh_state SET refresh_id = X'FFFE'", "refresh_id"),
    ],
)
def test_corrupt_refresh_values_answer_unknown_not_500(env, client, sql, field):
    """F7 — 손상 BLOB 이 든 갱신 줄 = 200 + UNKNOWN · 응답의 그 칸은 비움 · 파일 0."""
    with sqlite3.connect(env["db"]) as con:
        con.execute(sql)
    g = client.get("/weekly/forward-record")
    assert g.status_code == 200
    gate_ = g.json()["gate"]
    assert gate_["code"] == "UNKNOWN" and gate_["refresh"][field] is None
    p = client.post("/weekly/forward-record", json=OK_BODY)
    assert (
        p.status_code == 200 and p.json()["outcome"] == "refused" and files(env) == []
    )


def test_undecodable_text_in_refresh_row_is_unknown(env, client):
    with sqlite3.connect(env["db"]) as con:
        con.execute(
            "UPDATE market_refresh_state SET last_attempt_status = CAST(X'FF' AS TEXT)"
        )
    g = client.get("/weekly/forward-record")
    assert g.status_code == 200 and g.json()["gate"]["code"] == "UNKNOWN"


def test_corrupt_price_date_answers_unknown_and_post_error_not_500(env, client):
    """F7 깊이 — 가격 표 날짜가 손상 BLOB → 상태 = 200 · 확인 필요 · 확정 = 200 error · 파일 0."""
    with sqlite3.connect(env["db"]) as con:
        con.execute(
            "INSERT INTO etf_daily_price(ticker, date, open, high, low, close, volume, change,"
            " source, fetched_at)"
            " VALUES ('069500', X'FF', 1, 1, 1, 1, 1, 0, 'test', '2026-11-21T07:10:00+00:00')"
        )
    g = client.get("/weekly/forward-record")
    assert g.status_code == 200 and g.json()["gate"]["ok"] is False
    p = client.post("/weekly/forward-record", json=OK_BODY)
    assert p.status_code == 200 and p.json()["outcome"] == "error" and files(env) == []


def test_corrupt_name_not_sent(env, client):
    rec(env)
    body = json.loads((env["cfg"].root / "forward" / f"{SIGNAL}.json").read_text())
    code = body["ranges"]["high"]["base"][0]
    with sqlite3.connect(env["db"]) as con:
        con.execute("UPDATE etf_master SET name = X'FF' WHERE ticker = ?", (code,))
    g = client.get("/weekly/forward-record")
    assert g.status_code == 200 and code not in g.json()["names"] and g.json()["names"]


# ── 반박 검토 r2 D1 — 손상 내용 한 건 × 응답(읽는 곳 엄격 · 서버 응답 경계 한 곳) ─────────────

U = "CAST(X'FF' AS TEXT)"  # UTF-8 로 풀 수 없는 글자(꺼내는 순간 sqlite3 오류)
EDGE = (
    "9999-12-31T23:59:59-14:00",
    "0001-01-01T00:00:00+14:00",
)  # KST 로 바꾸면 범위를 넘는 시각


def _kodex_last(con):
    return con.execute(
        "SELECT MAX(date) FROM etf_daily_price WHERE ticker = '069500'"
    ).fetchone()[0]


@pytest.mark.parametrize("col", ["date", "fetched_at", "close", "source", "change"])
def test_undecodable_kodex_value_answers_unknown_not_500(env, client, col):
    """가격 읽기 실패 = 상태 줄 읽기 실패와 같은 판정(UNKNOWN · 주 확인 불가) · 확정 = 200 error · 파일 0."""
    with sqlite3.connect(env["db"]) as con:
        con.execute(
            f"UPDATE etf_daily_price SET {col} = {U} WHERE ticker = '069500' AND date = ?",
            (_kodex_last(con),),
        )
    g = client.get("/weekly/forward-record")
    assert g.status_code == 200
    assert (
        g.json()["gate"]["code"] == "UNKNOWN" and g.json()["week"]["state"] == "unknown"
    )
    assert g.json()["week"]["expected"] == SIGNAL  # 최근 완료 주는 달력으로
    # 상태 조회 안에서 처리(서버 경계의 최소 상태가 아님) — 기록 · 마감 상태는 그대로 보임
    assert g.json()["gate"]["detail"].startswith(
        "읽지 못함 · 가격 자료 · OperationalError"
    )
    assert g.json()["week"]["why"] == "가격 자료를 읽지 못함"
    assert g.json()["record"] == {"state": "none"} and g.json()["deadline"] is not None
    p = client.post("/weekly/forward-record", json=OK_BODY)
    assert p.status_code == 200 and p.json()["outcome"] == "error" and files(env) == []


def test_undecodable_date_of_other_etf_answers_unknown_not_500(env, client):
    """가격 끝일(MAX) 이 풀 수 없는 글자 — 어느 ETF 행이든."""
    with sqlite3.connect(env["db"]) as con:
        other = con.execute(
            "SELECT ticker FROM etf_master WHERE ticker != '069500' LIMIT 1"
        ).fetchone()[0]
        con.execute(
            "INSERT INTO etf_daily_price(ticker, date, open, high, low, close, volume, change,"
            f" source, fetched_at) VALUES (?, {U}, 1, 1, 1, 1, 1, 0, 'test', '')",
            (other,),
        )
    g = client.get("/weekly/forward-record")
    assert g.status_code == 200 and g.json()["gate"]["code"] == "UNKNOWN"
    p = client.post("/weekly/forward-record", json=OK_BODY)
    assert p.status_code == 200 and p.json()["outcome"] == "error" and files(env) == []


@pytest.mark.parametrize("stamp", EDGE)
def test_kodex_stamp_out_of_range_answers_week_unknown(env, client, stamp):
    with sqlite3.connect(env["db"]) as con:
        con.execute(
            "UPDATE etf_daily_price SET fetched_at = ? WHERE ticker = '069500' AND date = ?",
            (stamp, _kodex_last(con)),
        )
    g = client.get("/weekly/forward-record")
    assert g.status_code == 200 and g.json()["gate"]["code"] == "WEEK_UNKNOWN"
    p = client.post("/weekly/forward-record", json=OK_BODY)
    assert p.status_code == 200 and p.json()["outcome"] == "error" and files(env) == []


@pytest.mark.parametrize("stamp", EDGE)
def test_refresh_and_manual_times_out_of_range_are_unknown(env, client, stamp):
    """시장 · 수동 줄 시각이 모두 범위 끝 값 — 판정이 예외 없이 UNKNOWN(시각을 못 읽음)."""
    put_refresh(env["db"], started=stamp, finished=stamp)
    put_manual(env["db"], "daily_prices", status="ok", started=stamp, finished=stamp)
    g = client.get("/weekly/forward-record")
    assert g.status_code == 200 and g.json()["gate"]["code"] == "UNKNOWN"
    p = client.post("/weekly/forward-record", json=OK_BODY)
    assert (p.json()["outcome"], p.json()["code"]) == ("refused", "UNKNOWN")
    assert files(env) == []


def test_undecodable_name_of_recorded_candidate_sends_codes_only(env, client):
    rec(env)
    body = json.loads((env["cfg"].root / "forward" / f"{SIGNAL}.json").read_text())
    code = body["ranges"]["high"]["base"][0]
    with sqlite3.connect(env["db"]) as con:
        con.execute(f"UPDATE etf_master SET name = {U} WHERE ticker = ?", (code,))
    g = client.get("/weekly/forward-record")
    assert g.status_code == 200 and g.json()["record"]["state"] == "ok"
    assert g.json()["names"] == {}  # 이름 읽기 실패 = 코드만
    # 확정 요청은 후보 입력 판 전체(이름 포함)를 먼저 읽으므로 200 error(화면은 확정된 주에 버튼이 없음)
    p = client.post("/weekly/forward-record", json=OK_BODY)
    assert p.status_code == 200 and p.json()["outcome"] == "error"
    assert p.json()["status"]["record"]["state"] == "ok"
    assert files(env) == [f"{SIGNAL}.json", f"{SIGNAL}.seal.json"]


@pytest.mark.parametrize(
    "edit",
    [
        lambda b: b["refresh"].__setitem__("id", "\ud800x"),  # 짝 없는 서로게이트
        lambda b: b.__setitem__("created_at", "0001-01-01T00:00:00+14:00"),  # 범위 끝
    ],
)
def test_unsealed_body_with_unsendable_value_is_broken(env, client, monkeypatch, edit):
    """후보 파일 값이 응답으로 보낼 수 없음 · KST 로 바꿀 수 없음 = 손상(읽는 곳 엄격) · 200 · 쓰지 않음."""
    real = FL._write

    def stop_at_seal(root, path, obj):
        if str(path).endswith(".seal.json"):
            raise OSError("멈춤")
        return real(root, path, obj)

    monkeypatch.setattr(FL, "_write", stop_at_seal)
    with pytest.raises(OSError):
        rec(env)
    monkeypatch.setattr(FL, "_write", real)
    path = env["cfg"].root / "forward" / f"{SIGNAL}.json"
    body = json.loads(path.read_text())
    edit(body)
    path.write_text(json.dumps(body))  # ASCII 이스케이프로 씀(파일은 읽힘 · 값이 손상)
    g = client.get("/weekly/forward-record")
    assert g.status_code == 200 and g.json()["record"]["state"] == "broken"
    assert (
        g.json()["deadline"] is not None
    )  # 상태 조회 안에서 손상으로 읽음(최소 상태 아님)
    p = client.post("/weekly/forward-record", json=OK_BODY)
    assert p.status_code == 200 and p.json()["outcome"] == "error"
    assert files(env) == [f"{SIGNAL}.json"]


@pytest.fixture
def real_normalize(client, monkeypatch):
    """서버 첫 복구를 실제로 돌림(시험마다 새 서버 상태 · 끝나면 되돌림)."""
    from app import market_refresh_service as MRS

    monkeypatch.setattr(MRS, "_service", MRS._ServiceState())
    monkeypatch.setattr(API, "_normalize", REAL_NORMALIZE)
    return client


def test_real_first_restore_on_undecodable_row_answers_unknown(
    env, real_normalize, caplog
):
    """서버 첫 복구(market_refresh_service)가 손상 줄로 실패해도 상태 판정으로 넘김 — 200 · UNKNOWN · 쓰지 않음."""
    with sqlite3.connect(env["db"]) as con:
        con.execute(f"UPDATE market_refresh_state SET last_attempt_status = {U}")
    g = real_normalize.get("/weekly/forward-record")
    assert g.status_code == 200 and g.json()["gate"]["code"] == "UNKNOWN"
    assert (
        "market refresh state restore failed" in caplog.text
    )  # 실제 복구가 돌았고 실패했음
    p = real_normalize.post("/weekly/forward-record", json=OK_BODY)
    assert (p.status_code, p.json()["outcome"], p.json()["code"]) == (
        200,
        "refused",
        "UNKNOWN",
    )
    assert files(env) == []


def test_real_first_restore_on_normal_row_still_records(env, real_normalize):
    """같은 실제 복구 · 정상 줄 = 확정(대조군)."""
    assert real_normalize.get("/weekly/forward-record").json()["gate"]["code"] == "OK"
    r = real_normalize.post("/weekly/forward-record", json=OK_BODY).json()
    assert r["outcome"] == "recorded"


def test_busy_409_with_infinite_count_is_valid_json(env, client):
    """무한대 개수 = 응답 칸 비움(_safe) · 409 응답도 정상 JSON."""
    with sqlite3.connect(env["db"]) as con:
        con.execute("UPDATE market_refresh_state SET price_attempted_count = 9e999")
    g = client.get("/weekly/forward-record")
    assert g.status_code == 200 and g.json()["gate"]["code"] == "UNKNOWN"
    assert g.json()["gate"]["refresh"]["attempted"] is None
    with run_lock(env["cfg"].root):
        resp = client.post("/weekly/forward-record", json=OK_BODY)
    assert resp.status_code == 409
    assert json.loads(resp.content)["status"]["gate"]["refresh"]["attempted"] is None


@pytest.mark.parametrize(
    "fake,why",
    [
        (lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")), "RuntimeError"),
        (lambda *a, **k: {"now": "\ud800"}, "ValueError"),  # 응답으로 보낼 수 없는 값
        (lambda *a, **k: {"now": float("inf")}, "ValueError"),
    ],
)
def test_status_failure_answers_minimal_unknown(env, client, monkeypatch, fake, why):
    """서버 응답 경계 — 상태를 만들지 못하거나 보낼 수 없으면 판정 UNKNOWN 최소 상태(기록 상태 모름 · 버튼 없음)."""
    monkeypatch.setattr(FW, "status", fake)
    g = client.get("/weekly/forward-record")
    assert g.status_code == 200
    st = g.json()
    assert (
        st["gate"]["code"] == "UNKNOWN"
        and st["gate"]["detail"] == f"상태를 만들지 못함({why})"
    )
    assert st["record"] is None and st["deadline"] is None and st["names"] == {}
    assert st["week"] == {
        "expected": SIGNAL,
        "w0": None,
        "price_end": None,
        "state": "unknown",
        "why": f"상태를 만들지 못함({why})",
    }
    assert st["bundle_running"] is False
    assert (
        st["status_error"] == f"상태를 만들지 못함({why})"
    )  # 검증 r3 F11 — 읽은 결과가 아님을 밝힘


def test_long_corrupt_status_detail_is_short(env, client):
    put_refresh(env["db"], status="x" * 500)
    d = client.get("/weekly/forward-record").json()["gate"]["detail"]
    assert d.startswith("시장 갱신 상태를 알 수 없음: ") and len(d) <= 200


def test_unsendable_refusal_message_is_replaced(env, client, monkeypatch):
    """안내 문구에 보낼 수 없는 글자 — 문구만 바꾸고 200(상태는 그대로)."""

    def boom(*a, **k):
        raise CheckRequired("\ud800")

    monkeypatch.setattr(FW, "record", boom)
    p = client.post("/weekly/forward-record", json=OK_BODY)
    assert p.status_code == 200 and p.json()["outcome"] == "error"
    assert (
        p.json()["message"] == "결과 문구를 보낼 수 없습니다 — 개발자에게 알려 주세요"
    )
    assert p.json()["status"]["gate"]["code"] == "OK"


# ── 검증 r3 F9 · F10 · F11 ─────────────────────────────────


@pytest.fixture
def real_bundle(client, monkeypatch):
    """실제 묶음 작업 상태(pc_refresh_all)를 보는 서버 · 단계 실행은 보류 · 끝나면 초기화."""
    from app import pc_refresh_all as PRA

    PRA.reset_for_testing()
    monkeypatch.setattr(API, "_bundle_running", REAL_BUNDLE_RUNNING)
    monkeypatch.setattr(API, "_bundle_mark", REAL_BUNDLE_MARK)

    def start():
        got = PRA.start_refresh_all(
            quick_refresher=lambda *a, **k: {},
            holdings_refresher=lambda *a, **k: {},
            market_starter=lambda *a, **k: {},
            prevday_filler=lambda *a, **k: {},
            constituents_runner=lambda *a, **k: {},
            thread_runner=lambda run: None,  # 단계는 돌리지 않음(⓪ · ① 대기 = 시장 자료 단계 pending)
            market_running=lambda rid: False,
        )
        assert got["status"] == "accepted"

    yield start
    PRA.reset_for_testing()


def test_bundle_started_before_snapshot_read_is_refused(env, real_bundle, monkeypatch):
    """F9 — 서버 첫 확인 때는 대기 · 판을 읽기 직전 묶음 작업 시작 = 판 안에서 다시 보고 BUNDLE_RUNNING · 파일 0."""
    from app.candidate_scoring import snapshot as SN

    real = SN.read_wide

    def start_then_read(*a, **k):
        real_bundle()
        return real(*a, **k)

    monkeypatch.setattr(SN, "read_wide", start_then_read)
    client = TestClient(_router_app(), base_url="http://127.0.0.1:8000")
    r = client.post("/weekly/forward-record", json=OK_BODY).json()
    assert (r["outcome"], r["code"]) == ("refused", "BUNDLE_RUNNING")
    assert r["status"]["bundle_running"] is True and files(env) == []


def test_bundle_started_after_snapshot_read_records_previous_complete(
    env, real_bundle, monkeypatch
):
    """F9 대조군 — 판을 다 읽은 뒤 시작한 묶음 작업은 그 판(직전 완료 판)으로 확정(설계 §2)."""
    real = CUR.this_week

    def start_then_compute(*a, **k):
        real_bundle()
        return real(*a, **k)

    monkeypatch.setattr(CUR, "this_week", start_then_compute)
    client = TestClient(_router_app(), base_url="http://127.0.0.1:8000")
    r = client.post("/weekly/forward-record", json=OK_BODY).json()
    assert r["outcome"] == "recorded" and r["status"]["bundle_running"] is True
    assert files(env) == [f"{SIGNAL}.json", f"{SIGNAL}.seal.json"]


def test_bundle_running_before_request_is_refused(env, real_bundle):
    real_bundle()
    client = TestClient(_router_app(), base_url="http://127.0.0.1:8000")
    r = client.post("/weekly/forward-record", json=OK_BODY).json()
    assert (r["outcome"], r["code"]) == ("refused", "BUNDLE_RUNNING") and files(
        env
    ) == []


def _router_app():
    app = FastAPI()
    app.include_router(API.router)
    return app


def test_cli_record_ignores_bundle_state(env, real_bundle):
    """Q7 — 명령어는 묶음 단계를 보지 않고 공통 DB 판정만(그때 판 = 직전 완료 판)."""
    real_bundle()
    rec(env)
    assert files(env) == [f"{SIGNAL}.json", f"{SIGNAL}.seal.json"]


def test_bundle_mark_and_during():
    """묶음 확인 = 서버만 · 확인하지 못하면 진행 중(보류) · 앞 · 뒤 중 하나라도 진행 중이거나 작업 id 가 바뀌면 돌았음."""

    def boom():
        raise RuntimeError("x")

    assert GT.bundle_mark(None) is None
    assert GT.bundle_mark(lambda: (False, "j1")) == (False, "j1")
    assert GT.bundle_mark(boom) == (True, None)
    idle = (False, "j1")
    assert GT.bundle_during(None, None) is False  # 명령어
    assert GT.bundle_during(idle, idle) is False
    assert GT.bundle_during((True, "j1"), idle) is True
    assert GT.bundle_during(idle, (True, "j2")) is True
    assert GT.bundle_during(idle, (False, "j2")) is True  # 그사이 시작해 끝남
    assert GT.bundle_during(idle, None) is True
    rows = {"market": None, "manual": {}, "alive": None, "error": "x", "bundle": True}
    assert GT.judge(rows, {})["code"] == "BUNDLE_RUNNING"  # 읽기 실패보다 앞


def test_bundle_started_and_finished_during_read_is_refused(
    env, real_bundle, monkeypatch
):
    """F9 · 반박 검토 r3 — 판을 읽는 동안 시작해 끝난 묶음 작업도(작업 id 가 바뀜) 거부."""
    from app import pc_refresh_all as PRA
    from app.candidate_scoring import snapshot as SN

    real = SN.read_wide

    def start_finish_then_read(*a, **k):
        real_bundle()
        with PRA._lock:
            PRA._job["state"] = "done"
        return real(*a, **k)

    monkeypatch.setattr(SN, "read_wide", start_finish_then_read)
    client = TestClient(_router_app(), base_url="http://127.0.0.1:8000")
    r = client.post("/weekly/forward-record", json=OK_BODY).json()
    assert (r["outcome"], r["code"]) == ("refused", "BUNDLE_RUNNING") and files(
        env
    ) == []


def test_other_week_request_is_stale_not_already(client, env):
    """F10 — 11/20 주 확정 뒤 11/13 주를 요청 = STALE_VIEW(이미 있음 아님) · 파일 그대로 · 같은 주 대조군 = ALREADY."""
    rec(env)
    other = {"signal": "2026-11-13", "refresh_id": OK_BODY["refresh_id"]}
    r = client.post("/weekly/forward-record", json=other).json()
    assert (r["outcome"], r["code"]) == ("stale", "STALE_VIEW")
    assert r["status"]["week"]["expected"] == SIGNAL
    again = client.post("/weekly/forward-record", json=OK_BODY).json()
    assert (again["outcome"], again["code"]) == ("already", "ALREADY")
    assert files(env) == [f"{SIGNAL}.json", f"{SIGNAL}.seal.json"]


def test_other_week_request_after_deadline_is_stale(client, env, monkeypatch):
    """F10 — 마감 뒤라도 화면이 본 주가 지금 주와 다르면 STALE_VIEW 가 먼저(그 주의 답을 주지 않음)."""
    monkeypatch.setattr(API, "_now", lambda: OPEN)
    other = {"signal": "2026-11-13", "refresh_id": OK_BODY["refresh_id"]}
    r = client.post("/weekly/forward-record", json=other).json()
    assert (r["outcome"], r["code"]) == ("stale", "STALE_VIEW") and files(env) == []


def test_normal_status_has_no_status_error(client):
    """F11 — 정상 상태는 status_error = None(최소 응답만 사유가 있음)."""
    assert client.get("/weekly/forward-record").json()["status_error"] is None


def test_bundle_check_never_holds_snapshot_read_lock(env):
    """반박 검토 r3 P3-1 — 묶음 확인은 판 읽기 트랜잭션 밖: 확인하는 순간 다른 연결이 바로 커밋할 수 있다
    (확인이 다른 잠금을 기다려도 시장 갱신의 상태 저장을 막지 않음 · 잠금 순환 없음)."""
    commits = []

    def hold():
        con = sqlite3.connect(env["db"], timeout=0.2)
        con.execute(
            "UPDATE market_refresh_state SET updated_at = updated_at"
            " WHERE refresh_scope = 'market_data'"
        )
        con.commit()  # 판 읽기 잠금(SHARED)을 쥔 채였다면 0.2초 뒤 'database is locked'
        con.close()
        commits.append(1)
        return (False, "j1")

    FW.record(env["db"], env["cfg"], lambda: SUN, is_trading=trading, hold=hold)
    assert len(commits) == 2  # 판 읽기 앞 · 뒤 두 번
    commits.clear()
    st = FW.status(env["db"], env["cfg"], SUN, is_trading=trading, hold=hold)
    assert len(commits) == 2 and st["record"]["state"] == "ok"


def test_bundle_started_during_compute_after_read_records_previous(
    env, real_bundle, monkeypatch
):
    """F9 대조군(T6) — 판을 다 읽은 뒤 계산(build) 중에 시작한 묶음 작업 = 직전 완료 판으로 확정(설계 §2)."""
    real = CUR.CU.build
    started = []

    def start_then_build(*a, **k):
        if not started:
            real_bundle()
            started.append(1)
        return real(*a, **k)

    monkeypatch.setattr(CUR.CU, "build", start_then_build)
    client = TestClient(_router_app(), base_url="http://127.0.0.1:8000")
    r = client.post("/weekly/forward-record", json=OK_BODY).json()
    assert r["outcome"] == "recorded" and started
    assert files(env) == [f"{SIGNAL}.json", f"{SIGNAL}.seal.json"]


def test_status_sees_bundle_job_changed_during_read(client, monkeypatch):
    """F9 — 상태 조회도 판 읽기 앞 · 뒤 확인값: 그사이 작업 id 가 바뀌면 BUNDLE_RUNNING."""
    marks = iter([(False, "j1"), (False, "j2")])
    monkeypatch.setattr(API, "_bundle_mark", lambda: next(marks))
    st = client.get("/weekly/forward-record").json()
    assert st["gate"]["code"] == "BUNDLE_RUNNING"


# ── 검증 r4 F12 — 묶음 작업 확인 자체가 실패(실제 pc_refresh_all.snapshot 예외) ──────────


def _snapshot_fails(monkeypatch, when):
    """when(n, after_record) 가 참인 호출에서만 snapshot 예외 · n = 1부터 · after_record = 기록을 마친 뒤의 호출 수."""
    from app import pc_refresh_all as PRA

    real_snap, real_record = PRA.snapshot, FW.record
    state = {"n": 0, "after": None}

    def snap():
        state["n"] += 1
        if state["after"] is not None:
            state["after"] += 1
        if when(state["n"], state["after"]):
            raise RuntimeError("묶음 상태 확인 실패")
        return real_snap()

    def record(*a, **k):
        got = real_record(*a, **k)
        state["after"] = 0
        return got

    monkeypatch.setattr(PRA, "snapshot", snap)
    monkeypatch.setattr(FW, "record", record)


def test_bundle_check_failing_on_status_answers_bundle_running(
    env, real_bundle, monkeypatch
):
    _snapshot_fails(monkeypatch, lambda n, after: True)
    g = TestClient(_router_app(), base_url="http://127.0.0.1:8000").get(
        "/weekly/forward-record"
    )
    assert g.status_code == 200 and g.json()["gate"]["code"] == "BUNDLE_RUNNING"
    assert g.json()["bundle_running"] is True and files(env) == []


def test_bundle_check_failing_first_refuses_with_reason(env, real_bundle, monkeypatch):
    _snapshot_fails(monkeypatch, lambda n, after: n == 1)  # 요청 첫 확인만
    p = TestClient(_router_app(), base_url="http://127.0.0.1:8000").post(
        "/weekly/forward-record", json=OK_BODY
    )
    assert p.status_code == 200
    assert (p.json()["outcome"], p.json()["code"]) == ("refused", "BUNDLE_RUNNING")
    assert files(env) == []


def test_bundle_check_failing_last_after_record_still_reports_recorded(
    env, real_bundle, monkeypatch
):
    """기록을 마친 뒤 응답용 상태의 마지막 확인(응답 직전)만 실패 — 결과(recorded)는 전하고 상태는 보류로."""
    _snapshot_fails(monkeypatch, lambda n, after: after == 3)
    p = TestClient(_router_app(), base_url="http://127.0.0.1:8000").post(
        "/weekly/forward-record", json=OK_BODY
    )
    assert p.status_code == 200 and p.json()["outcome"] == "recorded"
    assert p.json()["status"]["gate"]["code"] == "BUNDLE_RUNNING"
    assert p.json()["status"]["record"]["state"] == "ok"
    assert files(env) == [f"{SIGNAL}.json", f"{SIGNAL}.seal.json"]
