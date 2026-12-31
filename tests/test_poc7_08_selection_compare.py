"""POC7-08 「이번 주 선별식 비교」 조회(GET /weekly/selection-compare · PLAN V1 §3-2 · 판정 §2).

임시 시세 DB · 임시 연구 폴더만 쓴다(라이브 DB 를 열지 않음). 서버는 라우터만 붙인 앱 + TestClient.
확인: 현재 계산 = POC7-05 this_week 그대로 · 공통 판정 막힘이면 계산 0회 · 보관 기록은 계산과 상관없이 보임 ·
캐시(같은 판 = 다시 씀 · 지난 날짜 가격 · 잠금이 바뀌면 다시 계산) · 읽는 사이 바뀜 · 문맥 놓아 줌 · 대조 규칙 · 응답 경계.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import shutil
import subprocess
import sqlite3
import sys
import threading
import time
from datetime import datetime, timezone

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app import api_forward_record as FR
from app import api_selection_compare as SC
from app import selection_compare_job as JOB
from app import trading_day_once as TD
from app.candidate_scoring import current as CUR
from app.candidate_scoring import flow as FL
from app.candidate_scoring import forward as FW
from app.candidate_scoring import snapshot as SN
from app.candidate_scoring.protocol import RANGES
from tests._poc7_04_support import trading
from tests._poc7_06_support import put_refresh
from tests.test_poc7_05_candidate_scoring import make_cfg
from tests.test_poc7_05_candidate_scoring_current import SIGNAL, make_market
from tests.test_poc7_06_forward_record import SUN

URL = "/weekly/selection-compare"
REAL_RUN_JOB = SC._run_job
REAL_BUNDLE_MARK = FR._bundle_mark
REAL_BUNDLE_RUNNING = FR._bundle_running


@pytest.fixture(scope="module")
def base(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("p708s").resolve()
    db = make_market(tmp)
    cfg = make_cfg(tmp, tmp / "locked")
    now = datetime(2026, 11, 27, tzinfo=timezone.utc)
    FL.explore(cfg, now)
    FL.prepare(cfg, now.replace(minute=1))
    return {"db": db, "cfg": cfg}


@pytest.fixture
def env(base, tmp_path, monkeypatch):
    db = tmp_path / "market_data.sqlite"
    shutil.copy(base["db"], db)
    root = tmp_path / "research"
    shutil.copytree(base["cfg"].root, root)
    cfg = dataclasses.replace(base["cfg"], root=root)
    SC._reset_cache()
    monkeypatch.setattr(FR, "LOOPBACK_CLIENTS", {"testclient"})
    monkeypatch.setattr(FR, "paths", lambda: (db, cfg))
    monkeypatch.setattr(FR, "_bundle_running", lambda: False)
    monkeypatch.setattr(FR, "_bundle_mark", lambda: (False, None))
    monkeypatch.setattr(SC, "_now", lambda: SUN)
    monkeypatch.setattr(CUR.CU, "default_is_trading", trading)
    monkeypatch.setattr(TD, "once", lambda: trading)  # 조회 · 계산의 판정(POC8-10)
    # 계산은 같은 프로세스로(시험 달력 · 아래 별도 프로세스 시험은 따로) — 계산 함수는 같은 것(JOB.compute)
    monkeypatch.setattr(SC, "_run_job", lambda db, chosen: JOB.compute(db, chosen))
    yield {"db": db, "cfg": cfg}
    SC._reset_cache()


@pytest.fixture
def client(env):
    app = FastAPI()
    app.include_router(SC.router)
    return TestClient(app, base_url="http://127.0.0.1:8000")


@pytest.fixture
def spy(monkeypatch):
    """_compute 부른 횟수(원래 함수 그대로 부름)."""
    real, n = SC._compute, {"n": 0}

    def wrapped(db, chosen):
        n["n"] += 1
        return real(db, chosen)

    monkeypatch.setattr(SC, "_compute", wrapped)
    return n


def record(env):
    return FW.record(env["db"], env["cfg"], lambda: SUN, is_trading=trading)


def tree(root):
    return sorted(
        (str(p.relative_to(root)), hashlib.sha256(p.read_bytes()).hexdigest())
        for p in root.rglob("*")
        if p.is_file()
    )


# ── 현재 계산 = POC7-05 this_week 그대로 ─────────────────────────────


def test_ok_compare_is_this_week_of_locked_combo(client, env):
    body = client.get(URL).json()
    assert body["status_error"] is None and body["gate"]["code"] == "OK"
    cmp = body["compare"]
    assert cmp["state"] == "ok" and cmp["signal"] == SIGNAL and cmp["reused"] is False
    want = CUR.current(env["db"], env["cfg"], None, SUN, is_trading=trading)
    assert cmp["combo"] == want["combo"] and body["lock"]["id"] == want["lock"]
    k = want["weights"]["k"]
    assert cmp["lag"] == {
        "k": k,
        "date": want["lags"][str(k)]["date"],
        "n": want["lags"][str(k)]["n"],
    }
    assert cmp["n_pop"] == want["n_pop"]
    for r in RANGES:
        got, rg = cmp["ranges"][r], want["ranges"][r]
        assert got["status"] == rg["status"] == "OK"
        assert (got["base"], got["exp"]) == (rg["base"], rg["exp"])
        assert (got["n_range"], got["n_comp"]) == (rg["n_range"], rg["n_comp"])
        assert got["missing"] == [
            {"code": c, "name": rg["names"][c], "why": why} for c, why in rg["missing"]
        ]
        assert got["n_diff"] == len(set(rg["exp"]) - set(rg["base"]))
        # 다르게 고른 후보 먼저(1개월만 → 고정 50:50 만) → 둘 다
        ways = [x["way"] for x in got["rows"]]
        assert ways == sorted(ways, key=["base", "exp", "both"].index)
        assert {x["code"] for x in got["rows"]} == set(rg["base"]) | set(rg["exp"])
        for x in got["rows"] + got["table"]:
            d = rg["details"][x["code"]]
            assert x["name"] == d["name"] and x["ret"] == d["ret"]
            assert (x["rank"], x["base_rank"], x["exp_rank"]) == (
                d["rank"],
                d["base_rank"],
                d["exp_rank"],
            )
            assert x["month"] == d["score"]["items"]["month"]
            assert x["rank_up"] == d["score"]["items"][f"rank_up_{k}"]
            assert x["total"] == d["score"]["total"]
            assert x["lag_rank"] == d["lag"]["rank"]
            assert (x["change"], x["change_why"]) == (
                d["change"]["value"],
                d["change"]["why"],
            )
        assert [x["code"] for x in got["table"]] == rg["order_exp"][: SC.TABLE_ROWS]


def test_month_window_is_signal_build_one_month(client, env):
    cmp = client.get(URL).json()["compare"]
    ctx = CUR.context(env["db"], None)
    try:
        one = CUR.snap(ctx, SIGNAL)["build"]["kodex"]["one_month"]
    finally:
        CUR._SNAPS.pop(id(ctx), None)
    assert cmp["month"] == {"start": one["start"], "end": one["end"]}
    assert cmp["month"]["end"] == SIGNAL


# ── 쓰기 0(PLAN §3-2 · 검증자 r1 F2) — 대역 없이 실제 함수로 · 파일 · 이름 · DB 쓰기 열기를 모두 감시 ──
# 감시 = 파이썬 감사 훅(open 쓰기 모드 · os 쓰기 계열 · 읽기 전용 아닌 sqlite3.connect). 바이트코드 캐시(__pycache__)만 뺀다.
_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC
_OS_WRITES = {
    "os.mkdir",
    "os.rename",
    "os.replace",
    "os.remove",
    "os.rmdir",
    "os.link",
    "os.symlink",
    "os.truncate",
    "os.chmod",
    "os.utime",
    "shutil.copyfile",
    "shutil.move",
    "shutil.rmtree",
}
_AUDIT = {"on": False, "events": []}


def _audit(event, args):
    if not _AUDIT["on"]:
        return
    hit = None
    if event == "open":
        path, mode, flags = args
        if (isinstance(mode, str) and set(mode) & set("wax+")) or (
            mode is None and isinstance(flags, int) and flags & _WRITE_FLAGS
        ):
            hit = (event, str(path), mode)
    elif event in _OS_WRITES:
        hit = (event, str(args[0]) if args else "")
    elif event == "sqlite3.connect" and "mode=ro" not in str(args[0]):
        hit = (event, str(args[0]))
    if hit and "__pycache__" not in hit[1]:
        _AUDIT["events"].append(hit)


sys.addaudithook(_audit)


def watched(fn):
    """fn 을 부르는 동안의 쓰기 사건 목록."""
    _AUDIT["events"] = []
    _AUDIT["on"] = True
    try:
        fn()
    finally:
        _AUDIT["on"] = False
    return list(_AUDIT["events"])


def side_files(db):
    return sorted(p.name for p in db.parent.iterdir() if p.name != db.name)


def state_of(db):
    with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as con:
        return con.execute(
            "SELECT last_attempt_status FROM market_refresh_state WHERE refresh_scope='market_data'"
        ).fetchone()[0]


def test_audit_watch_catches_writes(tmp_path):
    """감시 자체가 쓰기를 잡는가(가드가 스스로를 만족시키지 않게)."""
    db = tmp_path / "x.sqlite"

    def write():
        (tmp_path / "a.txt").write_text("x")
        with sqlite3.connect(db) as con:
            con.execute("CREATE TABLE t(x)")
        os.replace(tmp_path / "a.txt", tmp_path / "b.txt")

    kinds = {e[0] for e in watched(write)}
    assert kinds == {
        "open",
        "sqlite3.connect",
        "os.rename",
    }  # os.replace 의 감사 이름 = os.rename


@pytest.mark.parametrize("case", ["stale_running", "computed", "cache_hit", "error"])
def test_get_writes_nothing_with_real_functions(client, env, monkeypatch, case):
    """F2 — 갱신 '진행 중' 이 남은 DB(서버 첫 읽기 전) 포함 · 상태 정리 · 묶음 확인 · 판정 · 기록 · 잠금 · 계산 모두 실제."""
    from app import market_refresh_service

    monkeypatch.setattr(FR, "_bundle_mark", REAL_BUNDLE_MARK)
    monkeypatch.setattr(FR, "_bundle_running", REAL_BUNDLE_RUNNING)
    record(env)
    if case == "stale_running":
        put_refresh(env["db"], status="running")  # 서버가 갱신 도중 꺼진 것처럼
        # 이 임시 DB 는 시장 갱신 서비스가 아직 읽지 않았다(시험마다 새 경로) = 검증자 r1 F2 재현 조건
        assert market_refresh_service._service.loaded_for_db != str(env["db"].resolve())
    if case == "cache_hit":
        client.get(URL)
    if case == "error":

        def boom(db, chosen):
            raise RuntimeError("x")

        monkeypatch.setattr(SC, "_run_job", boom)
    db_sha = hashlib.sha256(env["db"].read_bytes()).hexdigest()
    before = (tree(env["cfg"].root), side_files(env["db"]), db_sha)
    status_before = state_of(env["db"])
    got = {}
    events = watched(lambda: got.update(body=client.get(URL).json()))
    assert events == []
    assert (tree(env["cfg"].root), side_files(env["db"])) == before[:2]
    assert hashlib.sha256(env["db"].read_bytes()).hexdigest() == db_sha
    assert state_of(env["db"]) == status_before
    body = got["body"]
    if case == "stale_running":
        assert (
            status_before == "running" and body["compare"]["code"] == "MARKET_RUNNING"
        )
    elif case == "error":
        assert body["compare"]["state"] == "error"
    else:
        assert body["compare"]["state"] == "ok"
        assert body["compare"]["reused"] is (case == "cache_hit")
    assert body["record"]["state"] == "ok"


def test_context_released_after_compute(client, env):
    # 개수가 아니라 '새 문맥이 남지 않았는가'(앞 시험이 모듈 메모리를 최대 8개까지 채워 두면 새 문맥이 들어올 때
    # 가장 오래된 것이 밀려나 개수만 줄어든다 — 전체 회귀 2026-12-01 에서 순서 의존 실패로 드러남)
    before = set(CUR._SNAPS)
    assert client.get(URL).json()["compare"]["state"] == "ok"
    assert set(CUR._SNAPS) <= before  # 한 판 약 55MB — 서버에 쌓이지 않음


# ── 보관 기록(판정 §2-1) ─────────────────────────────────────


def test_record_none_then_ok_and_same(client, env):
    first = client.get(URL).json()
    assert first["record"] == {"state": "none"}
    assert first["match"]["state"] == "na"
    record(env)
    body = client.get(URL).json()
    rec = body["record"]
    assert rec["state"] == "ok" and rec["kind"] == "prospective"
    for r in RANGES:
        for w in ("base", "exp"):
            assert rec["ranges"][r][w] == body["compare"]["ranges"][r][w]
    assert body["match"]["state"] == "same"
    assert {c["state"] for c in body["match"]["cells"]} == {"same"}
    # 이름 = 같은 판의 ETF 목록(확정 코드 기준)
    with sqlite3.connect(env["db"]) as con:
        names = dict(con.execute("SELECT ticker, name FROM etf_master"))
    codes = {c for r in rec["ranges"].values() for x in r.values() for c in x}
    assert body["names"] == {c: names[c] for c in codes}


def test_record_shown_when_gate_blocks_and_no_compute(client, env, spy):
    record(env)
    put_refresh(env["db"], status="running")
    body = client.get(URL).json()
    assert body["gate"]["code"] == "MARKET_RUNNING"
    assert body["compare"] == {
        "state": "blocked",
        "code": "MARKET_RUNNING",
        "text": body["gate"]["text"],
        "detail": None,
    }
    assert body["record"]["state"] == "ok" and body["match"]["state"] == "na"
    assert spy["n"] == 0


def test_bundle_running_blocks_without_compute(client, env, spy, monkeypatch):
    monkeypatch.setattr(FR, "_bundle_running", lambda: True)
    body = client.get(URL).json()
    assert body["bundle_running"] is True
    assert body["gate"]["code"] == body["compare"]["code"] == "BUNDLE_RUNNING"
    assert spy["n"] == 0


def test_bundle_during_read_blocks(client, env, spy, monkeypatch):
    marks = iter([(False, "a"), (False, "b")])  # 판을 읽는 사이 다른 작업이 돌고 끝남
    monkeypatch.setattr(FR, "_bundle_mark", lambda: next(marks))
    body = client.get(URL).json()
    assert body["compare"]["code"] == "BUNDLE_RUNNING" and spy["n"] == 0


def test_week_not_ready_blocks_with_reason(client, env, spy, monkeypatch):
    monkeypatch.setattr(
        SC, "_now", lambda: datetime(2026, 11, 28, 3, tzinfo=timezone.utc)
    )
    body = client.get(URL).json()
    assert body["week"]["expected"] == "2026-11-27"
    assert body["compare"]["state"] == "blocked"
    assert body["compare"]["code"] == "WEEK_NOT_READY" and spy["n"] == 0
    assert body["record"] == {"state": "none"}  # 그 주(11/27) 기록 조회


def test_market_read_failure_is_unknown_and_record_kept(client, env, spy, monkeypatch):
    record(env)

    def boom(db, end):
        raise sqlite3.DatabaseError("file is not a database")

    monkeypatch.setattr(SN, "read_wide", boom)
    body = client.get(URL).json()
    assert body["status_error"] is None and body["gate"]["code"] == "UNKNOWN"
    assert "시세 자료를 읽지 못함(DatabaseError)" in body["gate"]["detail"]
    assert body["compare"]["state"] == "blocked" and spy["n"] == 0
    assert (
        body["record"]["state"] == "ok" and body["names"] == {}
    )  # 이름 없으면 화면은 코드


def test_lock_unreadable_blocks_compare_only(client, env, spy, monkeypatch):
    record(env)

    def bad(cfg):
        raise ValueError("잠금 손상")

    monkeypatch.setattr(SC, "_lock_of", bad)
    body = client.get(URL).json()
    assert (
        body["compare"]["code"] == "LOCK" and "잠금 손상" in body["compare"]["detail"]
    )
    assert body["record"]["state"] == "ok" and spy["n"] == 0


def test_compute_error_is_compare_error_and_record_kept(client, env, monkeypatch):
    record(env)

    def boom(db, chosen):
        raise RuntimeError("x")

    monkeypatch.setattr(SC, "_compute", boom)
    body = client.get(URL).json()
    assert body["compare"]["state"] == "error"
    assert body["compare"]["text"] == "계산하지 못했습니다(RuntimeError)"
    assert body["record"]["state"] == "ok" and body["status_error"] is None


def test_calc_unavailable_blocks(client, env, monkeypatch):
    monkeypatch.setattr(
        SC, "_compute", lambda db, chosen: {"state": "unavailable", "why": "주 일정"}
    )
    cmp = client.get(URL).json()["compare"]
    assert cmp["code"] == "CALC_UNAVAILABLE" and cmp["detail"] == "주 일정"
    assert SC._CACHE is None


def test_no_lock_folder_is_not_created(env):
    cfg = dataclasses.replace(env["cfg"], root=env["cfg"].root.parent / "nothing")
    with pytest.raises(Exception):
        SC._lock_of(cfg)
    assert not cfg.root.exists()


# ── 캐시(판정 §2-3 · PLAN D6) ───────────────────────────────


def test_same_data_reuses_without_compute(client, env, spy):
    a = client.get(URL).json()["compare"]
    b = client.get(URL).json()["compare"]
    assert spy["n"] == 1 and a["reused"] is False and b["reused"] is True
    assert {k: v for k, v in a.items() if k != "reused"} == {
        k: v for k, v in b.items() if k != "reused"
    }


def test_old_price_change_outside_end_window_recomputes(client, env, spy):
    client.get(URL)
    # 끝일 판의 3개월 창(끝 − 90일) 밖 · 4주 전 판의 창 안 날짜 — 끝일 지문은 같고 입력 지문만 바뀜
    with sqlite3.connect(env["db"]) as con:
        end = con.execute("SELECT MAX(date) FROM etf_daily_price").fetchone()[0]
        d = con.execute(
            "SELECT MIN(date) FROM etf_daily_price WHERE date >= date(?, '-110 days')",
            (end,),
        ).fetchone()[0]
        con.execute(
            "UPDATE etf_daily_price SET close = close * 1.5 WHERE date = ? AND ticker LIKE 'E%'",
            (d,),
        )
    wide = SN.read_wide(env["db"], None)
    assert (
        SC._cut_fp(wide, end) == SC._CACHE["cur"]["fingerprint"]
    )  # 끝일 지문은 그대로
    body = client.get(URL).json()["compare"]
    assert spy["n"] == 2 and body["reused"] is False


def test_end_price_change_recomputes(client, env, spy):
    client.get(URL)
    with sqlite3.connect(env["db"]) as con:
        con.execute(
            "UPDATE etf_daily_price SET close = close * 1.01 WHERE ticker = 'E00001'"
            " AND date = (SELECT MAX(date) FROM etf_daily_price)"
        )
    client.get(URL)
    assert spy["n"] == 2


def test_lock_change_recomputes(client, env, spy, monkeypatch):
    client.get(URL)
    real = SC._lock_of
    monkeypatch.setattr(SC, "_lock_of", lambda cfg: real(cfg)[:2] + ("0" * 64,))
    client.get(URL)
    assert spy["n"] == 2


def test_changed_between_reads_not_used_nor_cached(client, env, monkeypatch):
    real = SC._compute

    def moved(db, chosen):
        cur = real(db, chosen)
        return {**cur, "fingerprint": "0" * 64}

    monkeypatch.setattr(SC, "_compute", moved)
    cmp = client.get(URL).json()["compare"]
    assert cmp["code"] == "CHANGED" and SC._CACHE is None


def test_week_mismatch_blocks(client, env, monkeypatch):
    real = SC._compute
    monkeypatch.setattr(
        SC, "_compute", lambda db, chosen: {**real(db, chosen), "signal": "2026-11-13"}
    )
    cmp = client.get(URL).json()["compare"]
    assert cmp["code"] == "WEEK_MISMATCH"
    assert cmp["detail"] == f"자료 2026-11-13 · 최근 완료 주 {SIGNAL}"


def test_one_compute_at_a_time(env, monkeypatch):
    real, n = SC._compute, {"n": 0}

    def slow(db, chosen):
        n["n"] += 1
        time.sleep(0.3)
        return real(db, chosen)

    monkeypatch.setattr(SC, "_compute", slow)
    wide = SN.read_wide(env["db"], None)
    lock = SC._lock_of(env["cfg"])
    week = {"w0": SIGNAL, "expected": SIGNAL}
    got = []
    ts = [
        threading.Thread(
            target=lambda: got.append(SC._current(env["db"], wide, lock, week))
        )
        for _ in range(2)
    ]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert n["n"] == 1 and sorted(g["reused"] for g in got) == [False, True]


# ── 대조 규칙(판정 §2-1) ─────────────────────────────────────


def _rec(high_base, chosen="w0.5_k4", recipe="r"):
    return {
        "state": "ok",
        "chosen": chosen,
        "recipe_sha256": recipe,
        "ranges": {
            "high": {"base": high_base, "exp": ["d", "e", "f"]},
            "small": {"base": [], "exp": []},
        },
    }


VIEW = {
    "ranges": {
        "high": {"base": ["a", "b", "c"], "exp": ["d", "e", "f"]},
        "small": {"base": [], "exp": []},
    }
}
LOCK = ("L", "w0.5_k4", "r")


def test_match_same_order_diff_skip():
    assert SC._match(_rec(["a", "b", "c"]), VIEW, LOCK)["state"] == "same"
    # 판정 §2-1 — 같은 후보(집합) · 순서만 다름 = order(다르다고 하지 않음)
    m = SC._match(_rec(["b", "a", "c"]), VIEW, LOCK)
    assert m["state"] == "order"
    assert m["cells"][0] == {
        "range": "high",
        "way": "base",
        "state": "order",
        "out": [],
        "in": [],
        "n_saved": 3,
        "n_now": 3,
    }
    m = SC._match(_rec(["a", "b", "x"]), VIEW, LOCK)
    assert m["state"] == "differ" and m["cells"][0]["state"] == "diff"
    assert (m["cells"][0]["out"], m["cells"][0]["in"]) == (["x"], ["c"])
    assert [c["state"] for c in m["cells"][1:]] == ["same", "same", "same"]
    for rec in (_rec(["a", "b", "c"], chosen="w0.25_k4"), _rec(["a"], recipe="z")):
        m = SC._match(rec, VIEW, LOCK)
        assert m["state"] == "skip" and m["cells"] == []
    assert SC._match(None, VIEW, LOCK)["state"] == "na"
    assert SC._match({"state": "unsealed"}, VIEW, LOCK)["state"] == "na"


def test_match_few_counts_and_order_with_diff_is_differ():
    m = SC._match(_rec(["a", "b", "c"]), VIEW, LOCK)
    small = [c for c in m["cells"] if c["range"] == "small"]
    assert m["state"] == "same"
    assert all(c["n_saved"] == 0 and c["n_now"] == 0 for c in small)  # 둘 다 선정 부족
    view = {"ranges": {**VIEW["ranges"], "small": {"base": ["p", "q", "r"], "exp": []}}}
    m = SC._match(
        _rec(["b", "a", "c"]), view, LOCK
    )  # 순서만 다른 칸 + 다른 칸 = differ
    assert m["state"] == "differ"
    cell = next(c for c in m["cells"] if c["range"] == "small" and c["way"] == "base")
    assert (cell["state"], cell["n_saved"], cell["n_now"], cell["in"]) == (
        "diff",
        0,
        3,
        ["p", "q", "r"],
    )


def test_few_range_has_no_rows():
    rg = {
        "status": "FEW",
        "n_range": 4,
        "n_comp": 2,
        "base": [],
        "exp": [],
        "names": {"X": "엑스"},
        "missing": [["X", "4주 전 순위 미확인"]],
    }
    got = SC._range(rg, 4)
    assert got["rows"] == [] and got["table"] == [] and got["n_diff"] is None
    assert got["missing"] == [
        {"code": "X", "name": "엑스", "why": "4주 전 순위 미확인"}
    ]


# ── PC 전용 · 응답 경계 ───────────────────────────────────────


def test_pc_only(env, monkeypatch):
    app = FastAPI()
    app.include_router(SC.router)
    monkeypatch.setattr(
        FR, "LOOPBACK_CLIENTS", {"127.0.0.1"}
    )  # TestClient 주소 = testclient
    c = TestClient(app, base_url="http://127.0.0.1:8000")
    assert c.get(URL).status_code == 403
    monkeypatch.setattr(FR, "LOOPBACK_CLIENTS", {"testclient"})
    assert c.get(URL, headers={"origin": "http://evil.example"}).status_code == 403
    assert c.get(URL, headers={"origin": "http://localhost:3000"}).status_code == 200

    def no_env():
        raise HTTPException(status_code=403, detail="PC 실행 환경이 아님")

    monkeypatch.setattr(FR, "paths", no_env)
    assert c.get(URL).status_code == 403


def test_unsendable_value_answers_minimal_not_500(client, env, monkeypatch):
    real = SC._status
    monkeypatch.setattr(
        SC, "_status", lambda db, cfg: {**real(db, cfg), "x": float("nan")}
    )
    r = client.get(URL)
    assert r.status_code == 200
    body = r.json()
    assert body["status_error"] == "비교 상태를 만들지 못함(ValueError)"
    assert body["compare"]["state"] == "error" and body["record"] is None


# ── 별도 프로세스 계산(8000 서버의 다른 조회를 늦추지 않게) ──────────────


def test_job_in_separate_process_gives_same_result(base, tmp_path):
    db = tmp_path / "market_data.sqlite"
    shutil.copy(base["db"], db)
    chosen = SC._lock_of(base["cfg"])[1]
    n0 = len(CUR._SNAPS)
    sha, side = hashlib.sha256(db.read_bytes()).hexdigest(), side_files(db)
    other = REAL_RUN_JOB(db, chosen)  # 진짜 별도 프로세스(같은 기본 달력)
    assert len(CUR._SNAPS) == n0  # 서버 프로세스에는 문맥이 생기지 않음
    # 별도 프로세스도 쓰기 0 — DB 바이트 · 옆 파일(저널 · WAL) 그대로
    assert (hashlib.sha256(db.read_bytes()).hexdigest(), side_files(db)) == (sha, side)
    here = JOB.compute(db, chosen)
    assert other == json.loads(json.dumps(here))
    assert other["state"] == here["state"]


def test_job_failure_timeout_empty_are_compare_error(client, env, monkeypatch):
    record(env)
    monkeypatch.setattr(SC, "_run_job", REAL_RUN_JOB)
    cases = [
        (
            lambda *a, **k: subprocess.CompletedProcess(a, 1, "", "boom"),
            "계산하지 못했습니다(RuntimeError)",
        ),
        (
            lambda *a, **k: subprocess.CompletedProcess(a, 0, "", ""),
            "계산하지 못했습니다(RuntimeError)",
        ),
    ]

    def slow(*a, **k):
        raise subprocess.TimeoutExpired(cmd="job", timeout=SC.JOB_TIMEOUT)

    cases.append((slow, f"계산이 제한 시간({SC.JOB_TIMEOUT}초) 안에 끝나지 않았습니다"))
    for run, want in cases:
        SC._reset_cache()
        monkeypatch.setattr(SC.subprocess, "run", run)
        body = client.get(URL).json()
        assert body["compare"]["state"] == "error" and body["compare"]["text"] == want
        assert body["record"]["state"] == "ok" and SC._CACHE is None


def test_job_command_is_read_only_module_with_timeout(monkeypatch, tmp_path):
    seen = {}

    def fake(cmd, **k):
        seen.update(cmd=cmd, **k)
        return subprocess.CompletedProcess(
            cmd, 0, 'noise\n{"state": "unavailable", "why": "x"}\n', ""
        )

    monkeypatch.setattr(SC.subprocess, "run", fake)
    monkeypatch.delenv(
        "PYTHONDONTWRITEBYTECODE", raising=False
    )  # 서버 환경에 없어도 계산 프로세스에는 들어가야 함
    got = REAL_RUN_JOB(tmp_path / "m.sqlite", "w0.5_k4")
    assert got == {"state": "unavailable", "why": "x"}  # 마지막 줄 = 결과
    assert seen["cmd"][1:] == [
        "-m",
        "app.selection_compare_job",
        str(tmp_path / "m.sqlite"),
        "w0.5_k4",
    ]
    assert seen["timeout"] == SC.JOB_TIMEOUT and seen["cwd"] == str(SC.REPO_ROOT)
    assert (
        seen["env"]["PYTHONDONTWRITEBYTECODE"] == "1"
    )  # 계산 프로세스도 캐시 파일을 쓰지 않음
