"""POC7-17 — PC 「사팔 모의 점검」 API(PLAN V2 §0 C6 · C7 · §7). 임시 저장소 · 라우터만 붙인 앱 + TestClient."""

from __future__ import annotations

import json
import sys
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import api_forward_record as FR
from app import api_grid_paper as API
from app.grid_paper import records as RC
from tests._poc7_17_support import BATCH, ROWS, make_root, put_basis, put_rows, tree

KST = timezone(timedelta(hours=9))
T0 = datetime(
    2026, 12, 7, 16, 0, tzinfo=KST
)  # 12/7(월) 장 마감 뒤 · 12/7 행은 아직 없음
RID = "1" * 32
NEW_BATCH = "2026-12-08T07:00:00Z"  # 12/8 16:00 KST 갱신
NEW_ROWS = [
    ("2026-12-07", 82100, 83600, 81500, 83000),
    ("2026-12-08", 83200, 84000, 80500, 81000),
]

_WRITES: list = []
_WATCH: list = []


def _audit(event, args):
    if event == "open" and _WATCH and args[0] is not None:
        mode = args[1] if isinstance(args[1], str) else ""
        flags = args[2] if len(args) > 2 and isinstance(args[2], int) else 0
        import os

        writing = any(c in mode for c in "wax+") or flags & (
            os.O_WRONLY | os.O_RDWR | os.O_CREAT
        )
        if writing and str(args[0]).startswith(str(_WATCH[-1])):
            _WRITES.append(str(args[0]))


sys.addaudithook(_audit)


@contextmanager
def no_writes(root: Path):
    before = tree(root)
    _WRITES.clear()
    _WATCH.append(root)
    try:
        yield
    finally:
        _WATCH.pop()
    assert _WRITES == [] and tree(root) == before


@pytest.fixture
def env(tmp_path, monkeypatch):
    root = make_root(tmp_path)
    now = {"t": T0}
    monkeypatch.setattr(API, "_root", lambda: root)
    monkeypatch.setattr(API, "_now", lambda: now["t"])
    monkeypatch.setattr(FR, "LOOPBACK_CLIENTS", {"testclient"})
    monkeypatch.setattr(FR, "_bundle_running", lambda: False)
    app = FastAPI()
    app.include_router(API.router)
    return {
        "root": root,
        "now": now,
        "c": TestClient(app, base_url="http://127.0.0.1:8000"),
    }


def plans(root: Path) -> list[str]:
    d = root / RC.PLANS_DIR
    return sorted(p.name for p in d.iterdir()) if d.is_dir() else []


def body(**over):
    b = {
        "request_id": RID,
        "base_price": 82330,
        "step_pct": "2.0",
        "levels": 10,
        "budget": 10_000_000,
        "batch": BATCH,
    }
    b.update(over)
    return b


# ── 조회(쓰기 0) ─────────────────────────────────────


def test_state_first_screen(env):
    st = env["c"].get("/grid-paper/state").json()
    assert (
        st["latest"]["day"] == "2026-12-04"
        and st["latest"]["close"] == 82330
        and st["latest"]["raw"] is True
    )
    assert st["defaults"] == {
        "base_price": 82330,
        "base_date": "2026-12-04",
        "step_pct": "2.0",
        "levels": 10,
        "budget": None,
    }
    assert st["next_open"] == {"day": "2026-12-08", "at": "2026-12-08T09:00:00+09:00"}
    assert [c["id"] for c in st["cases"]] == ["c1", "c2", "c3"] and st["plans"] == []
    assert (
        st["batch"] == BATCH
        and st["evidence"]["needed"] == []
        and st["evidence"]["ex_through"] == "2026-12-04"
    )


def test_gets_write_nothing(env):
    c = env["c"]
    with no_writes(env["root"]):
        assert c.get("/grid-paper/state").status_code == 200
        assert (
            c.get(
                "/grid-paper/plan",
                params={
                    "base_price": 82330,
                    "step_pct": 2,
                    "levels": 10,
                    "budget": 10_000_000,
                },
            ).json()["plan"]["lines"][0]["buy"]
            == 80680
        )
        for cid in ("c1", "c2", "c3"):
            assert (
                c.get("/grid-paper/replay", params={"case": cid}).json()["summary"]
                is not None
            )
        assert (
            c.get(
                "/grid-paper/replay",
                params={
                    "base_date": "2026-11-20",
                    "step_pct": 2,
                    "levels": 2,
                    "budget": 2_000_000,
                },
            ).json()["status"]
            == "all_sold"
        )
        assert (
            "input_error" in c.get("/grid-paper/replay", params={"case": "zz"}).json()
        )


def test_cases_via_api(env):
    c = env["c"]
    r1 = c.get("/grid-paper/replay", params={"case": "c1"}).json()
    assert (
        r1["basis"] == "일봉 모의"
        and r1["base"]["date"] == "2026-11-20"
        and r1["plan"]["budget"] == 2_000_000
    )
    assert (
        r1["summary"]["total"] == 124153.12
        and r1["status"] == "all_sold"
        and r1["stop"]["kind"] == "end"
    )
    assert [(f["plan_px"], f["px"]) for f in r1["fills"]] == [
        (74685, 74200.0),
        (73160, 73160.0),
        (76210, 78760.0),
        (74685, 78760.0),
    ]
    r2 = c.get("/grid-paper/replay", params={"case": "c2"}).json()
    assert (
        r2["unknown_count"] == 2
        and r2["summary"]["unrealized"] == -50451.28
        and r2["unknown_days"] == ["2026-12-04"]
    )
    r3 = c.get("/grid-paper/replay", params={"case": "c3"}).json()
    s = r3["summary"]
    assert (s["realized"], s["unrealized"], s["total"], s["hold"]["total"]) == (
        583091.78,
        -281638.6,
        301453.18,
        -1036878.85,
    )
    assert (
        r3["marks"]["full_then_down"] == ["2026-11-23", "2026-11-25", "2026-11-26"]
        and r3["unknown_count"] == 17
    )
    assert [b["k"] for b in r3["next"]["buy"] if b["above_close"]] == [
        4
    ]  # 4차 86,905 > 12/4 종가 82,330


def test_cases_survive_refresh_with_changed_values(env):
    """사례는 검산 자료판(근거 기록 값)으로 재생 — 갱신으로 DB 값이 바뀌어도 같은 결과(C9 개발자 해석)."""
    put_rows(
        env["root"],
        [(d, o + 5, h + 5, lo + 5, c + 5) for d, o, h, lo, c in ROWS],
        NEW_BATCH,
    )
    env["now"]["t"] = datetime(2026, 12, 8, 17, 0, tzinfo=KST)
    r = env["c"].get("/grid-paper/replay", params={"case": "c1"}).json()
    assert r["summary"]["total"] == 124153.12


def test_cases_ignore_other_batch_evidence(env):
    """사례는 검산 고정 수집판(12/5 14:41:58) 근거만 — 다른 수집판 근거 기록의 다른 값과 섞지 않는다."""
    from tests._poc7_17_support import evidence_rec, put_evidence

    changed = [
        (d, o + 5, h + 5, lo + 5, c + 5) for d, o, h, lo, c in ROWS if d >= "2026-11-20"
    ]
    put_rows(env["root"], changed, NEW_BATCH)
    put_evidence(
        env["root"],
        evidence_rec(
            "3" * 32,
            changed,
            fetched_at=NEW_BATCH,
            recorded_at="2026-12-08T16:30:00+09:00",
        ),
    )
    env["now"]["t"] = datetime(2026, 12, 8, 17, 0, tzinfo=KST)
    st = env["c"].get("/grid-paper/state").json()
    assert st["evidence"]["records"] == 2 and st["evidence"]["bad"] == []
    r = env["c"].get("/grid-paper/replay", params={"case": "c1"}).json()
    assert r["summary"]["total"] == 124153.12


def test_input_errors_are_messages(env):
    c = env["c"]
    assert (
        "모의 예산"
        in c.get(
            "/grid-paper/plan",
            params={"base_price": 82330, "step_pct": 2, "levels": 10},
        ).json()["input_error"]
    )
    assert (
        "기준일"
        in c.get(
            "/grid-paper/replay",
            params={
                "base_date": "2026-12-05",
                "step_pct": 2,
                "levels": 2,
                "budget": 2_000_000,
            },
        ).json()["input_error"]
    )
    assert (
        "끝 날짜"
        in c.get(
            "/grid-paper/replay",
            params={
                "base_date": "2026-11-20",
                "step_pct": 2,
                "levels": 2,
                "budget": 2_000_000,
                "end": "2026-11-20",
            },
        ).json()["input_error"]
    )


def test_retro_blank_price_off_tick_close_says_why(env):
    """기준가를 비웠는데 그날 종가가 호가 단위에 안 맞으면(분배 조정값) 이유를 말하고 직접 입력을 받는다."""
    put_rows(env["root"], [("2026-10-27", 88793, 90631, 88499, 88779)])
    q = {"base_date": "2026-10-27", "step_pct": 2, "levels": 2, "budget": 2_000_000}
    msg = env["c"].get("/grid-paper/replay", params=q).json()["input_error"]
    assert msg == (
        "10/27(화) 종가 88,779원은 호가 단위(5원)에 맞지 않음"
        " — 분배 조정값일 수 있어 기준가를 직접 넣어 주세요"
    )
    r = env["c"].get("/grid-paper/replay", params={**q, "base_price": 88780}).json()
    assert "input_error" not in r and r["base"]["kind"] == "직접 입력"


def test_unexpected_read_error_is_not_500(env, monkeypatch):
    from app.grid_paper import view as V

    monkeypatch.setattr(V, "state", lambda *a: 1 / 0)
    r = env["c"].get("/grid-paper/state")
    assert r.status_code == 200 and "ZeroDivisionError" in r.json()["error"]


# ── 전향 모의 계획 저장 ───────────────────────────────


def test_save_plan_recorded_already_conflict(env):
    c, root = env["c"], env["root"]
    r = c.post("/grid-paper/plans", json=body()).json()
    assert r["outcome"] == "recorded" and "12/8 09:00 시가부터" in r["message"]
    rec = json.loads((root / RC.PLANS_DIR / f"{RID}.json").read_text(encoding="utf-8"))
    assert rec["base_source"] == {
        "kind": "확정 종가",
        "day": "2026-12-04",
        "fetched_at": BATCH,
    }
    assert (
        rec["start_day"] == "2026-12-08"
        and rec["confirmed_at"] == "2026-12-07T16:00:00+09:00"
    )
    assert rec["batch"] == BATCH and rec["lines"][0] == {
        "k": 1,
        "buy": 80680,
        "sell": 82330,
        "qty": 12,
        "need": "970096.320",
    }
    assert [p["request_id"] for p in r["state"]["plans"]] == [RID]
    raw = (root / RC.PLANS_DIR / f"{RID}.json").read_bytes()
    again = c.post("/grid-paper/plans", json=body()).json()
    assert again["outcome"] == "already" and plans(root) == [f"{RID}.json"]
    assert "12/8 09:00 시가부터" in again["message"]
    assert (root / RC.PLANS_DIR / f"{RID}.json").read_bytes() == raw
    other = c.post("/grid-paper/plans", json=body(budget=5_000_000)).json()
    assert other["outcome"] == "error" and other["code"] == "ID_CONFLICT"
    assert (root / RC.PLANS_DIR / f"{RID}.json").read_bytes() == json.dumps(
        rec, ensure_ascii=False, indent=2
    ).encode() + b"\n"


def test_save_plan_direct_input(env):
    r = env["c"].post("/grid-paper/plans", json=body(base_price=82000)).json()
    assert r["outcome"] == "recorded"
    rec = RC.read_plan(env["root"] / RC.PLANS_DIR / f"{RID}.json")
    assert (rec.base_kind, rec.base_day, rec.base_date) == (
        "직접 입력",
        None,
        "2026-12-04",
    )


def test_save_plan_stale_view(env):
    r = (
        env["c"]
        .post("/grid-paper/plans", json=body(batch="2026-12-01T00:00:00Z"))
        .json()
    )
    assert r["outcome"] == "stale" and plans(env["root"]) == []


def test_save_uses_the_batch_the_plan_table_was_drawn_with(env):
    """검증자 r1 F1 — 단계표를 그린 응답의 자료판으로 저장. 그 사이 새 시세가 오면 stale(쓰기 0) ·
    다시 계산한 단계표(지금 자료판)로 저장하면 그 단계표에 보인 기준가 출처 · 기준일 그대로 기록."""
    c, root = env["c"], env["root"]
    q = {"base_price": 82330, "step_pct": "2.0", "levels": 10, "budget": 10_000_000}
    v1 = c.get("/grid-paper/plan", params=q).json()
    assert v1["batch"] == BATCH and v1["base_kind"] == "확정 종가"
    put_rows(root, NEW_ROWS, NEW_BATCH)
    env["now"]["t"] = datetime(2026, 12, 8, 17, 0, tzinfo=KST)
    r = c.post("/grid-paper/plans", json=body(batch=v1["batch"])).json()
    assert (r["outcome"], r["code"]) == ("stale", "STALE_VIEW") and plans(root) == []
    assert r["state"]["batch"] == NEW_BATCH
    v2 = c.get("/grid-paper/plan", params=q).json()
    assert (v2["batch"], v2["base_kind"], v2["latest"]["day"]) == (
        NEW_BATCH,
        "직접 입력",
        "2026-12-08",
    )
    assert (
        c.post("/grid-paper/plans", json=body(batch=v2["batch"])).json()["outcome"]
        == "recorded"
    )
    rec = RC.read_plan(root / RC.PLANS_DIR / f"{RID}.json")
    assert (rec.base_kind, rec.base_date, rec.batch) == (
        v2["base_kind"],
        v2["latest"]["day"],
        v2["batch"],
    )


def test_row_fetched_after_obs_is_not_the_batch(env):
    """검증자 r1 F3 — 관찰 시각 뒤에 받은 행이 있어도 화면 자료판은 관찰 시각까지의 행 · 그 자료판으로 저장한
    계획은 같은 응답의 목록에 오르고 다시 열린다(쓰기와 읽기가 같은 규칙)."""
    c, root = env["c"], env["root"]
    put_rows(
        root, [NEW_ROWS[0]], "2026-12-07T08:00:00Z"
    )  # 12/7 17:00 KST > 지금(16:00)
    st = c.get("/grid-paper/state").json()
    assert st["batch"] == BATCH and st["latest"]["day"] == "2026-12-04"
    r = c.post("/grid-paper/plans", json=body(batch=st["batch"])).json()
    assert r["outcome"] == "recorded"
    assert [p["request_id"] for p in r["state"]["plans"]] == [RID]
    assert r["state"]["bad_plans"] == []
    w = c.get("/grid-paper/replay", params={"plan": RID}).json()
    assert "input_error" not in w and w["kind"] == "forward" and w["batch"] == BATCH


def test_evidence_with_row_fetched_after_obs_is_readable(env):
    """F3 같은 갈래(근거 기록) — 근거의 받은 시각 = 관찰 시각까지의 자료판 → 기록 시각보다 앞 · 다시 읽힘."""
    c, root = env["c"], env["root"]
    put_rows(root, NEW_ROWS, NEW_BATCH)
    put_rows(root, [("2026-12-09", 81000, 82000, 80000, 81500)], "2026-12-09T07:00:00Z")
    env["now"]["t"] = datetime(2026, 12, 8, 17, 0, tzinfo=KST)
    st = c.get("/grid-paper/state").json()
    assert st["batch"] == NEW_BATCH
    r = c.post("/grid-paper/evidence", json=ev_body(batch=st["batch"])).json()
    assert r["outcome"] == "recorded"
    assert (
        r["state"]["evidence"]["bad"] == [] and r["state"]["evidence"]["records"] == 2
    )


def test_save_plan_refuses_record_the_reader_would_reject(env):
    """쓰기 전 = 읽는 규칙 — 서버 시계가 뒤로 가 확정 시각이 자료판보다 앞이면 기록하지 않고 알린다."""
    from app.grid_paper import actions as AC

    times = iter([T0, datetime(2026, 12, 5, 10, 0, tzinfo=KST)])
    res = AC.save_plan(env["root"], body(), lambda: next(times), lambda: None)
    assert (res.outcome, res.code) == ("error", "RECORD_CHECK")
    assert "시세 시각" in res.message and plans(env["root"]) == []


def test_save_evidence_refuses_record_the_reader_would_reject(env):
    put_rows(env["root"], NEW_ROWS, NEW_BATCH, source="")
    env["now"]["t"] = datetime(2026, 12, 8, 17, 0, tzinfo=KST)
    before = tree(env["root"])
    r = env["c"].post("/grid-paper/evidence", json=ev_body()).json()
    assert (r["outcome"], r["code"]) == ("error", "RECORD_CHECK")
    assert tree(env["root"]) == before


class _Killed(BaseException):
    """서버 프로세스 중단 흉내 — 저장 코드의 어떤 except 도 잡지 않는다."""


def _on_write(monkeypatch, folder, before=None, after=None):
    """`folder` 의 첫 쓰기 앞 · 뒤에 한 번 끼어든다(앞 = 파일 이름이 생기기 전 · 뒤 = 완성 직후). 쓴 내용을 모은다."""
    from app.range_paper import inputs as IN

    real, seen, n = IN.write_new, [], {"calls": 0}

    def hooked(path, data):
        if path.parent.name != folder:
            return real(path, data)
        n["calls"] += 1
        first = n["calls"] == 1
        if first and before:
            before()
        real(path, data)
        seen.append(json.loads(data))
        if first and after:
            after()

    monkeypatch.setattr(IN, "write_new", hooked)
    return seen


# ── Q5 보완 판정(2026-12-07) §3 — 개장 경계 · 저장 중 조회 · 중단 뒤 재시도 · 동시 저장 ──


def _rec(root: Path):
    return RC.read_plan(root / RC.PLANS_DIR / f"{RID}.json")


def _open(day: str) -> datetime:
    return datetime.fromisoformat(f"{day}T09:00:00+09:00")


@pytest.mark.parametrize(
    "confirmed,start,said",
    [
        (datetime(2026, 12, 8, 8, 59, 59, 999999, tzinfo=KST), "2026-12-08", "12/8"),
        (datetime(2026, 12, 8, 9, 0, tzinfo=KST), "2026-12-09", "12/9"),
        (datetime(2026, 12, 8, 9, 0, 0, 1, tzinfo=KST), "2026-12-09", "12/9"),
    ],
)
def test_start_is_first_open_strictly_after_confirmed(env, confirmed, start, said):
    """개장 경계 직전 · 정확히 · 직후 — 확정 시각과 같은 시가는 쓰지 않고 그 뒤 첫 정규장 시가부터."""
    from app.grid_paper import actions as AC

    c, root = env["c"], env["root"]
    res = AC.save_plan(root, body(), lambda: confirmed, lambda: None)
    assert res.outcome == "recorded" and f"{said} 09:00 시가부터" in res.message
    rec = _rec(root)
    assert datetime.fromisoformat(rec.confirmed_at) == confirmed
    assert (rec.start_day, datetime.fromisoformat(rec.start_open_at)) == (
        start,
        _open(start),
    )
    env["now"]["t"] = confirmed
    w = c.get("/grid-paper/replay", params={"plan": RID}).json()
    assert w["kind"] == "forward" and w["window"]["start_day"] == start


def test_confirmed_time_is_measured_last_right_before_write(env, monkeypatch):
    """확정 순서 — 묶음 작업 확인 → 시각 t → 내용 고정(t 까지 자료를 읽음) → 묶음 작업 재확인 → 확정 시각 → 쓰기.
    내용을 읽은 뒤 · 확정 전에 들어온 행(받은 시각 ≤ t)은 계획 근거에 쓰지 않는다(기준일 · 자료판은 읽은 그대로)."""
    from app.grid_paper import actions as AC
    from app.grid_paper import view as V

    root, ev = env["root"], []
    times = iter([T0 - timedelta(minutes=1), T0 + timedelta(minutes=30)])

    def now():
        ev.append("now")
        return next(times)

    def hold():
        ev.append("hold")
        if (
            ev.count("hold") == 2
        ):  # 내용을 읽은 뒤 · 확정 전에 12/7 종가(15:58 받음)가 DB 에 들어옴
            put_rows(
                root,
                [("2026-12-07", 82100, 83600, 81500, 83000)],
                "2026-12-07T06:58:00Z",
            )

    real_load, real_write = V.Context.load.__func__, RC.write_once

    def load(cls, r, t):
        ev.append("load")
        return real_load(cls, r, t)

    def write(path, data):
        ev.append("write")
        return real_write(path, data)

    monkeypatch.setattr(V.Context, "load", classmethod(load))
    monkeypatch.setattr(RC, "write_once", write)
    res = AC.save_plan(root, body(), now, hold)
    assert res.outcome == "recorded"
    assert ev == ["hold", "now", "load", "hold", "now", "write"]
    rec = _rec(root)
    assert (rec.base_date, rec.batch, rec.start_day) == (
        "2026-12-04",
        BATCH,
        "2026-12-08",
    )
    assert rec.confirmed_at == "2026-12-07T16:30:00+09:00"


def test_start_follows_confirmed_time_not_content_time(env):
    """내용은 08:59:59 자료로 고정 · 확정 시각이 09:00:00 이면 그 시가는 쓰지 않고 다음 시가(12/9)부터."""
    from app.grid_paper import actions as AC

    times = iter(
        [
            datetime(2026, 12, 8, 8, 59, 59, tzinfo=KST),
            datetime(2026, 12, 8, 9, 0, tzinfo=KST),
        ]
    )
    res = AC.save_plan(env["root"], body(), lambda: next(times), lambda: None)
    assert res.outcome == "recorded" and "12/9 09:00 시가부터" in res.message
    rec = _rec(env["root"])
    assert (rec.confirmed_at, rec.start_day) == (
        "2026-12-08T09:00:00+09:00",
        "2026-12-09",
    )


def test_plan_file_landing_after_open_keeps_recorded_start(env, monkeypatch):
    """판정 예시 — 08:59:59 확정 · 파일 이름이 09:00:01 에 생겨도 같은 날 09:00 시가부터.
    이름이 생기기 전 조회 = 계획 없음 · 완성 직후(응답 전) 조회 · 같은 번호 재시도 = 저장된 기록 그대로."""
    from app.grid_paper import actions as AC

    c, root, clock = env["c"], env["root"], env["now"]
    clock["t"] = datetime(2026, 12, 8, 8, 59, 59, tzinfo=KST)
    got = {}

    def before():
        clock["t"] = datetime(2026, 12, 8, 9, 0, 1, tzinfo=KST)
        st = c.get("/grid-paper/state").json()
        w = c.get("/grid-paper/replay", params={"plan": RID}).json()
        got["before"] = (st["plans"], st["bad_plans"], w["input_error"])

    def after():
        st = c.get("/grid-paper/state").json()
        w = c.get("/grid-paper/replay", params={"plan": RID}).json()
        got["after"] = (
            [p["request_id"] for p in st["plans"]],
            w["window"]["start_day"],
        )
        got["retry"] = c.post("/grid-paper/plans", json=body()).json()

    seen = _on_write(monkeypatch, "plans", before=before, after=after)
    res = AC.save_plan(root, body(), lambda: clock["t"], lambda: None)
    assert got["before"] == ([], [], "저장한 계획이 없음")
    assert got["after"] == ([RID], "2026-12-08")
    assert got["retry"]["outcome"] == "already"
    assert "12/8 09:00 시가부터" in got["retry"]["message"]
    assert res.outcome == "recorded" and "12/8 09:00 시가부터" in res.message
    assert [(d["confirmed_at"], d["start_day"]) for d in seen] == [
        ("2026-12-08T08:59:59+09:00", "2026-12-08")
    ]
    assert _rec(root).start_day == "2026-12-08"


@pytest.mark.parametrize("left", [False, True])
@pytest.mark.parametrize("then", ["retry", "bundle", "new_data"])
def test_stop_before_plan_completes_then_retry_is_a_new_save(
    env, monkeypatch, left, then
):
    """완성 전 서버 중단(이름이 생기기 전 · 임시 파일이 남은 경우 포함): 목록 · 다시 열기에 없음.
    같은 번호 재시도 = 새 저장 — 묶음 작업 · 자료판을 다시 검사하고 확정 시각을 새로 잰다."""
    from app.grid_paper import actions as AC

    c, root, clock = env["c"], env["root"], env["now"]
    clock["t"] = datetime(2026, 12, 8, 8, 59, 59, tzinfo=KST)
    target = root / RC.PLANS_DIR / f"{RID}.json"

    def stop():
        if left:  # 임시 파일까지 쓰고 이름을 얻기 전에 멈춤
            target.parent.mkdir(parents=True, exist_ok=True)
            (target.parent / f".{RID}.json.{'0' * 32}.tmp").write_bytes(b"{")
        raise _Killed()

    _on_write(monkeypatch, "plans", before=stop)
    with pytest.raises(_Killed):
        AC.save_plan(root, body(), lambda: clock["t"], lambda: None)
    st = c.get("/grid-paper/state").json()
    w = c.get("/grid-paper/replay", params={"plan": RID}).json()
    assert (st["plans"], st["bad_plans"], w["input_error"]) == (
        [],
        [],
        "저장한 계획이 없음",
    )
    clock["t"] = datetime(2026, 12, 8, 9, 0, 1, tzinfo=KST)
    if then == "retry":
        r = c.post("/grid-paper/plans", json=body()).json()
        assert r["outcome"] == "recorded" and "12/9 09:00 시가부터" in r["message"]
        rec = _rec(root)
        assert (rec.confirmed_at, rec.start_day) == (
            "2026-12-08T09:00:01+09:00",
            "2026-12-09",
        )
    elif then == "bundle":
        monkeypatch.setattr(FR, "_bundle_running", lambda: True)
        r = c.post("/grid-paper/plans", json=body()).json()
        assert (r["outcome"], r["code"]) == ("refused", "BUNDLE_RUNNING")
        assert not target.exists()
    else:
        put_rows(root, NEW_ROWS, NEW_BATCH)
        clock["t"] = datetime(2026, 12, 8, 17, 0, tzinfo=KST)
        r = c.post("/grid-paper/plans", json=body()).json()
        assert (r["outcome"], r["code"]) == ("stale", "STALE_VIEW")
        assert not target.exists()
        r = c.post("/grid-paper/plans", json=body(batch=NEW_BATCH)).json()
        assert r["outcome"] == "recorded"
        rec = _rec(root)
        assert (rec.base_date, rec.batch, rec.start_day) == (
            "2026-12-08",
            NEW_BATCH,
            "2026-12-09",
        )


@pytest.mark.parametrize("then", ["after_open", "bundle", "new_data"])
def test_stop_after_plan_completes_retry_returns_stored_record(env, monkeypatch, then):
    """완성 직후 서버 중단 · 응답 유실: 같은 번호 재시도 = 저장된 기록 그대로 — 시가 뒤 · 묶음 작업 중 ·
    자료가 바뀐 뒤에도 already · 같은 적용일 · 파일 무변경."""
    from app.grid_paper import actions as AC

    c, root, clock = env["c"], env["root"], env["now"]
    clock["t"] = datetime(2026, 12, 8, 8, 59, 59, tzinfo=KST)

    def stop():
        raise _Killed()

    _on_write(monkeypatch, "plans", after=stop)
    with pytest.raises(_Killed):
        AC.save_plan(root, body(), lambda: clock["t"], lambda: None)
    raw = (root / RC.PLANS_DIR / f"{RID}.json").read_bytes()
    clock["t"] = datetime(2026, 12, 8, 9, 0, 1, tzinfo=KST)
    if then == "bundle":
        monkeypatch.setattr(FR, "_bundle_running", lambda: True)
    elif then == "new_data":
        put_rows(root, NEW_ROWS, NEW_BATCH)
        clock["t"] = datetime(2026, 12, 8, 17, 0, tzinfo=KST)
    r = c.post("/grid-paper/plans", json=body()).json()
    assert r["outcome"] == "already" and "12/8 09:00 시가부터" in r["message"]
    assert (root / RC.PLANS_DIR / f"{RID}.json").read_bytes() == raw
    assert plans(root) == [f"{RID}.json"]
    st = c.get("/grid-paper/state").json()
    assert [(p["request_id"], p["start_day"]) for p in st["plans"]] == [
        (RID, "2026-12-08")
    ]


def test_same_number_saved_twice_at_once_has_one_record(env, monkeypatch):
    """같은 번호 동시 저장 — 원래 요청이 확정 시각(08:59:58)을 잰 뒤 쓰기 전에, 같은 번호 재시도가 시가 뒤(09:00:01)
    먼저 완성: 기록은 먼저 완성된 하나 · 원래 요청도 그 기록으로 답한다(같은 번호에 두 적용일이 나가지 않음)."""
    from app.grid_paper import actions as AC

    root, clock = env["root"], env["now"]
    clock["t"] = datetime(2026, 12, 8, 8, 59, 58, tzinfo=KST)
    got = {}

    def retry_first():
        clock["t"] = datetime(2026, 12, 8, 9, 0, 1, tzinfo=KST)
        got["retry"] = AC.save_plan(root, body(), lambda: clock["t"], lambda: None)

    checked = []
    real_check = RC.check_plan

    def check(data, rid):
        checked.append(json.loads(data))
        return real_check(data, rid)

    monkeypatch.setattr(RC, "check_plan", check)
    seen = _on_write(monkeypatch, "plans", before=retry_first)
    res = AC.save_plan(root, body(), lambda: clock["t"], lambda: None)
    assert [(d["confirmed_at"], d["start_day"]) for d in checked] == [
        ("2026-12-08T08:59:58+09:00", "2026-12-08"),  # 원래 요청 — 쓰지 못함
        ("2026-12-08T09:00:01+09:00", "2026-12-09"),  # 재시도 — 먼저 완성
    ]
    assert got["retry"].outcome == "recorded"
    assert "12/9 09:00 시가부터" in got["retry"].message
    assert res.outcome == "already" and "12/9 09:00 시가부터" in res.message
    assert [d["start_day"] for d in seen] == ["2026-12-09"]
    assert plans(root) == [f"{RID}.json"] and _rec(root).start_day == "2026-12-09"


@pytest.mark.parametrize("how", ["stale", "refused"])
def test_inflight_same_number_answers_with_plan_completed_meanwhile(env, how):
    """반박 검토 r3 — 같은 번호 요청 A 가 완성 확인을 지난 뒤 같은 번호 B 가 먼저 완성: A 가 자료판 대조(stale) ·
    묶음 작업 재확인(refused)에서 멈춰도 완성된 기록으로 답한다(already · 같은 적용일 · 기록 하나)."""
    from app.grid_paper import actions as AC

    root, got, n = env["root"], {}, {"hold": 0}

    def hold():
        n["hold"] += 1
        if n["hold"] == 1:
            got["b"] = AC.save_plan(root, body(), lambda: T0, lambda: None)
            if how == "stale":  # 12/7 종가(15:59 받음)가 들어와 A 의 자료판이 낡음
                put_rows(
                    root,
                    [("2026-12-07", 82100, 83600, 81500, 83000)],
                    "2026-12-07T06:59:00Z",
                )
        elif how == "refused":
            raise AC.Refused()

    res = AC.save_plan(root, body(), lambda: T0, hold)
    assert got["b"].outcome == "recorded" and "12/8 09:00 시가부터" in got["b"].message
    assert (res.outcome, res.code) == ("already", "ALREADY")
    assert "12/8 09:00 시가부터" in res.message and plans(root) == [f"{RID}.json"]


@pytest.mark.parametrize("how", ["stale", "refused"])
def test_inflight_same_number_evidence_answers_with_record_completed_meanwhile(
    env, how
):
    """같은 규칙을 근거 저장에도 — 진행 중이던 같은 번호 요청이 stale · refused 로 멈춰도 완성된 기록으로 답한다."""
    from app.grid_paper import actions as AC

    root, got, n = env["root"], {}, {"hold": 0}
    put_rows(root, NEW_ROWS, NEW_BATCH)
    t = datetime(2026, 12, 8, 17, 0, tzinfo=KST)

    def hold():
        n["hold"] += 1
        if n["hold"] == 1:
            got["b"] = AC.save_evidence(root, ev_body(), lambda: t, lambda: None)
            if how == "stale":  # 12/8 값이 다시 들어와(16:30 받음) A 의 자료판이 낡음
                put_rows(
                    root,
                    [("2026-12-08", 83200, 84000, 80500, 81100)],
                    "2026-12-08T07:30:00Z",
                )
        elif how == "refused":
            raise AC.Refused()

    res = AC.save_evidence(root, ev_body(), lambda: t, hold)
    assert got["b"].outcome == "recorded"
    assert (res.outcome, res.code) == ("already", "ALREADY")
    d = root / RC.EVIDENCE_DIR
    assert sorted(p.name for p in d.iterdir()).count(f"{'2' * 32}.json") == 1


@pytest.mark.parametrize("how", ["stale", "refused"])
def test_inflight_without_completed_record_keeps_its_answer(env, how):
    """같은 번호가 완성되지 않았으면 원래 답(stale · refused) 그대로 · 쓰기 0."""
    from app.grid_paper import actions as AC

    root, n = env["root"], {"hold": 0}

    def hold():
        n["hold"] += 1
        if n["hold"] == 1 and how == "stale":
            put_rows(
                root,
                [("2026-12-07", 82100, 83600, 81500, 83000)],
                "2026-12-07T06:59:00Z",
            )
        elif n["hold"] == 2 and how == "refused":
            raise AC.Refused()

    if how == "refused":
        with pytest.raises(AC.Refused):
            AC.save_plan(root, body(), lambda: T0, hold)
    else:
        res = AC.save_plan(root, body(), lambda: T0, hold)
        assert (res.outcome, res.code) == ("stale", "STALE_VIEW")
    assert plans(root) == []


def test_retry_of_completed_record_runs_no_checks(env, monkeypatch):
    """완성된 기록의 재시도 = 검사 없이 저장 기록 그대로 — 시세를 읽을 수 없어도 already(계획 · 근거)."""
    from app.grid_paper import actions as AC
    from app.grid_paper import view as V

    root = env["root"]
    put_rows(root, NEW_ROWS, NEW_BATCH)
    t = datetime(2026, 12, 8, 17, 0, tzinfo=KST)
    plan = AC.save_plan(root, body(batch=NEW_BATCH), lambda: t, lambda: None)
    ev = AC.save_evidence(root, ev_body(), lambda: t, lambda: None)
    assert (plan.outcome, ev.outcome) == ("recorded", "recorded")

    def broken(cls, r, obs):
        raise OSError("시세 DB 를 열 수 없음")

    monkeypatch.setattr(V.Context, "load", classmethod(broken))
    again = AC.save_plan(root, body(batch=NEW_BATCH), lambda: t, lambda: None)
    assert (again.outcome, again.message) == (
        "already",
        "이미 저장한 계획입니다(같은 요청) — 12/9 09:00 시가부터 적용",
    )
    assert AC.save_evidence(root, ev_body(), lambda: t, lambda: None).outcome == (
        "already"
    )


def test_retry_on_broken_stored_plan_is_reported_not_overwritten(env):
    c, root = env["c"], env["root"]
    p = root / RC.PLANS_DIR / f"{RID}.json"
    p.parent.mkdir(parents=True)
    p.write_text("{}", encoding="utf-8")
    r = c.post("/grid-paper/plans", json=body()).json()
    assert (r["outcome"], r["code"]) == ("error", "RECORD_BROKEN")
    assert p.read_text(encoding="utf-8") == "{}"
    assert r["state"]["plans"] == [] and r["state"]["bad_plans"][0]["file"] == (
        f"{RID}.json"
    )


def test_retry_of_saved_number_while_bundle_runs_returns_stored_result(
    env, monkeypatch
):
    """반박 검토 — 묶음 작업 중이라도 이미 저장한 번호의 재시도는 '저장하지 않았습니다'가 아니라 저장된 결과.
    새 저장은 그대로 refused."""
    c = env["c"]
    assert c.post("/grid-paper/plans", json=body()).json()["outcome"] == "recorded"
    put_rows(env["root"], NEW_ROWS, NEW_BATCH)
    env["now"]["t"] = datetime(2026, 12, 8, 17, 0, tzinfo=KST)
    ev = c.post("/grid-paper/evidence", json=ev_body()).json()
    assert ev["outcome"] == "recorded"
    monkeypatch.setattr(FR, "_bundle_running", lambda: True)
    r = c.post("/grid-paper/plans", json=body()).json()
    assert (r["outcome"], r["request_id"]) == ("already", RID)
    assert "12/8 09:00 시가부터" in r["message"]
    assert c.post("/grid-paper/evidence", json=ev_body()).json()["outcome"] == "already"
    new = c.post("/grid-paper/plans", json=body(request_id="2" * 32)).json()
    assert (new["outcome"], new["code"]) == ("refused", "BUNDLE_RUNNING")
    assert plans(env["root"]) == [f"{RID}.json"]


def _deep(n: int) -> str:
    return "[" * n + "]" * n


@pytest.mark.parametrize(
    "edit,why",
    [
        (lambda d: d.update(step_pct="1e30"), "간격"),
        (lambda d: d["lines"][0].update(need="x"), "해석할 수 없음"),
        (lambda d: d.update(lines=json.loads(_deep(900))), "다시 계산한 값과 다름"),
        (None, "JSON 으로 읽을 수 없음"),  # 64KiB 안 깊은 중첩 파일 전체
    ],
)
def test_one_broken_plan_never_breaks_the_screen(env, edit, why):
    """반박 검토 — 계획 파일 한 건이 어떤 모양으로 망가져도 그 한 건만 '읽지 못한 기록' · 상태 · 재생은 그대로."""
    c, root = env["c"], env["root"]
    assert c.post("/grid-paper/plans", json=body()).json()["outcome"] == "recorded"
    assert (
        c.post("/grid-paper/plans", json=body(request_id="2" * 32)).json()["outcome"]
        == "recorded"
    )
    p = root / RC.PLANS_DIR / f"{'2' * 32}.json"
    if edit is None:
        p.write_text(_deep(20000), encoding="utf-8")
    else:
        d = json.loads(p.read_text(encoding="utf-8"))
        edit(d)
        p.write_text(json.dumps(d), encoding="utf-8")
    st = c.get("/grid-paper/state").json()
    assert "error" not in st, st
    assert [x["request_id"] for x in st["plans"]] == [RID]
    assert st["bad_plans"][0]["file"] == f"{'2' * 32}.json" and why in (
        st["bad_plans"][0]["why"]
    )
    assert c.get("/grid-paper/replay", params={"plan": RID}).json()["kind"] == "forward"


def test_one_broken_evidence_never_breaks_the_screen(env):
    """가격 근거 파일 한 건이 깊은 중첩(256KiB 안)이어도 그 한 건만 빠지고 상태 · 단계표 · 저장은 그대로."""
    c, root = env["c"], env["root"]
    p = root / RC.EVIDENCE_DIR / f"{'9' * 32}.json"
    p.write_text(_deep(60000), encoding="utf-8")
    st = c.get("/grid-paper/state").json()
    assert "error" not in st, st
    assert st["evidence"]["bad"][0]["file"] == f"{'9' * 32}.json"
    assert st["evidence"]["records"] == 1
    assert c.post("/grid-paper/plans", json=body()).json()["outcome"] == "recorded"


def test_broken_poc7_16_basis_is_a_note_not_a_broken_screen(env):
    """같은 규칙 · 다른 층 — POC7-16 공통 가격 근거 파일이 깊은 중첩이어도 화면은 안내문 · 저장은 그대로."""
    p = env["root"] / "state/ml/research/poc7_16/price_basis.json"
    p.write_text(_deep(20000), encoding="utf-8")
    st = env["c"].get("/grid-paper/state").json()
    assert "error" not in st, st
    assert st["evidence"]["basis_note"].startswith("POC7-16 가격 근거를 읽지 못함(")
    assert (
        env["c"].post("/grid-paper/plans", json=body()).json()["outcome"] == "recorded"
    )


def test_huge_step_is_an_input_error(env):
    q = {"base_price": 82330, "step_pct": "1e30", "levels": 10, "budget": 10_000_000}
    v = env["c"].get("/grid-paper/plan", params=q).json()
    assert v["input_error"] == "간격은 0.5% ~ 10% 사이로 넣어 주세요"
    r = env["c"].post("/grid-paper/plans", json=body(step_pct="1e30")).json()
    assert (r["outcome"], r["code"]) == ("invalid", "BAD_INPUT")


def test_retry_after_refresh_returns_stored_result(env):
    c = env["c"]
    assert c.post("/grid-paper/plans", json=body()).json()["outcome"] == "recorded"
    put_rows(env["root"], NEW_ROWS, NEW_BATCH)
    env["now"]["t"] = datetime(2026, 12, 8, 17, 0, tzinfo=KST)
    assert c.post("/grid-paper/plans", json=body()).json()["outcome"] == "already"


@pytest.mark.parametrize("first", [True, False])
def test_save_plan_refused_while_bundle_runs(env, monkeypatch, first):
    calls = {"n": 0}

    def running():
        calls["n"] += 1
        return first or calls["n"] >= 2  # 처음부터 · 쓰기 직전에 시작

    monkeypatch.setattr(FR, "_bundle_running", running)
    r = env["c"].post("/grid-paper/plans", json=body()).json()
    assert (
        r["outcome"] == "refused"
        and r["code"] == "BUNDLE_RUNNING"
        and plans(env["root"]) == []
    )


@pytest.mark.parametrize(
    "over,code",
    [
        ({"request_id": "x"}, "BAD_REQUEST_ID"),
        ({"budget": None}, "BAD_INPUT"),
        ({"levels": 0}, "BAD_INPUT"),
    ],
)
def test_save_plan_invalid(env, over, code):
    r = env["c"].post("/grid-paper/plans", json=body(**over)).json()
    assert r["outcome"] == "invalid" and r["code"] == code and plans(env["root"]) == []


def test_save_unexpected_error_is_outcome(env, monkeypatch):
    from app.grid_paper import actions as AC

    monkeypatch.setattr(AC, "save_plan", lambda *a: 1 / 0)
    r = env["c"].post("/grid-paper/plans", json=body())
    assert (
        r.status_code == 200
        and r.json()["outcome"] == "error"
        and r.json()["code"] == "UNEXPECTED"
    )


@pytest.mark.parametrize(
    "headers,client_host",
    [
        ({}, "1.2.3.4"),
        ({"host": "example.com"}, "testclient"),
        ({"origin": "http://evil.example"}, "testclient"),
        ({"origin": "http://127.0.0.1:3001"}, "testclient"),
    ],
)
def test_pc_only(env, monkeypatch, headers, client_host):
    if client_host != "testclient":
        monkeypatch.setattr(FR, "LOOPBACK_CLIENTS", {"127.0.0.1"})
    c = env["c"]
    assert c.get("/grid-paper/state", headers=headers).status_code == 403
    assert (
        c.get("/grid-paper/replay", params={"case": "c1"}, headers=headers).status_code
        == 403
    )
    assert c.post("/grid-paper/plans", json=body(), headers=headers).status_code == 403
    assert c.post("/grid-paper/evidence", json={}, headers=headers).status_code == 403
    assert plans(env["root"]) == []


def test_post_needs_json(env):
    r = env["c"].post(
        "/grid-paper/plans",
        content=json.dumps(body()),
        headers={"content-type": "text/plain", "origin": "http://localhost:3000"},
    )
    assert r.status_code in (403, 422) and plans(env["root"]) == []


# ── 전향 흐름 · 가격 근거 추가 ─────────────────────────


def ev_body(rows=NEW_ROWS, **over):
    b = {
        "request_id": "2" * 32,
        "batch": NEW_BATCH,
        "rows": [list(r) for r in rows],
        "source": "증권사 앱 일별 시세",
        "ex_dates": [],
        "confirm_price": True,
        "confirm_ex": True,
    }
    b.update(over)
    return b


def test_forward_flow_wait_then_evidence_then_replay(env):
    c, root = env["c"], env["root"]
    assert c.post("/grid-paper/plans", json=body()).json()["outcome"] == "recorded"
    w = c.get("/grid-paper/replay", params={"plan": RID}).json()
    assert (
        w["status"] == "waiting"
        and w["stop"]["kind"] == "progress"
        and w["summary"] is None
    )
    assert w["next"]["next_open"] == {
        "day": "2026-12-08",
        "at": "2026-12-08T09:00:00+09:00",
    }
    put_rows(root, NEW_ROWS, NEW_BATCH)
    env["now"]["t"] = datetime(2026, 12, 8, 17, 0, tzinfo=KST)
    h = c.get("/grid-paper/replay", params={"plan": RID}).json()
    assert h["status"] == "hold" and [n["day"] for n in h["stop"]["needed"]] == [
        "2026-12-07",
        "2026-12-08",
    ]
    st = c.get("/grid-paper/state").json()
    assert [n["day"] for n in st["evidence"]["needed"]] == ["2026-12-07", "2026-12-08"]
    before = tree(root)
    assert (
        c.post("/grid-paper/evidence", json=ev_body()).json()["outcome"] == "recorded"
    )
    assert sorted(set(tree(root)) - set(before)) == [
        f"state/ml/research/poc7_17/evidence/{'2' * 32}.json"
    ]
    ev = RC.read_evidence(root / RC.EVIDENCE_DIR / f"{'2' * 32}.json")
    assert (ev.ex_check.start, ev.ex_check.through, ev.ex_check.ex_dates) == (
        "2026-12-07",
        "2026-12-08",
        (),
    )
    assert ev.fetched_at == NEW_BATCH and "증권사 앱 일별 시세" in ev.evidence[0]
    r = c.get("/grid-paper/replay", params={"plan": RID}).json()
    assert [d["day"] for d in r["days"]] == ["2026-12-08"] and r["status"] == "running"
    # 12/8 시가 83,200 > 1차 80,680 · 저가 80,500 < 80,680 → 장중 지정가 매수 · 고가 84,000 > 매도 82,330 → 미확인
    assert [(f["k"], f["side"], f["at"], f["px"]) for f in r["fills"]] == [
        (1, "buy", "intraday", 80680.0)
    ]
    assert [(n["k"], n["kind"], n["side"]) for n in r["notes"]] == [
        (1, "unknown_order", "sell")
    ]
    assert c.post("/grid-paper/evidence", json=ev_body()).json()["outcome"] == "already"


def test_evidence_ex_date_holds_plan(env):
    c, root = env["c"], env["root"]
    c.post("/grid-paper/plans", json=body())
    put_rows(root, NEW_ROWS, NEW_BATCH)
    env["now"]["t"] = datetime(2026, 12, 8, 17, 0, tzinfo=KST)
    assert (
        c.post("/grid-paper/evidence", json=ev_body(ex_dates=["2026-12-08"])).json()[
            "outcome"
        ]
        == "recorded"
    )
    r = c.get("/grid-paper/replay", params={"plan": RID}).json()
    assert (
        r["status"] == "hold"
        and "분배락 12/8" in r["stop"]["reason"]
        and r["days"] == []
    )


@pytest.mark.parametrize(
    "over,outcome,code",
    [
        ({"confirm_ex": False}, "invalid", "NOT_CONFIRMED"),
        ({"source": " "}, "invalid", "NO_SOURCE"),
        ({"ex_dates": ["2026-12-09"]}, "invalid", "BAD_EX"),
        (
            {
                "rows": [
                    ["2026-12-08", 83200, 84000, 80500, 81000],
                    ["2026-12-07", 82100, 83600, 81500, 83000],
                ]
            },
            "invalid",
            "BAD_ROWS",
        ),
        ({"rows": [["2026-12-07", 82100, 83600, 81500, 83005]]}, "stale", "STALE_ROWS"),
        ({"batch": BATCH}, "stale", "STALE_VIEW"),
        ({"request_id": "z"}, "invalid", "BAD_REQUEST_ID"),
        (  # 서로 다른 날짜 201일 — 한 번 상한(200일) 초과
            {
                "rows": [
                    [str(date(2026, 1, 1) + timedelta(i)), 1, 1, 1, 1]
                    for i in range(201)
                ]
            },
            "invalid",
            "BAD_ROWS",
        ),
    ],
)
def test_evidence_rejections_write_nothing(env, over, outcome, code):
    put_rows(env["root"], NEW_ROWS, NEW_BATCH)
    env["now"]["t"] = datetime(2026, 12, 8, 17, 0, tzinfo=KST)
    before = tree(env["root"])
    r = env["c"].post("/grid-paper/evidence", json=ev_body(**over)).json()
    assert (r["outcome"], r["code"]) == (outcome, code) and tree(env["root"]) == before


def test_evidence_mixed_source_rejected(env):
    """근거 한 건 = 한 출처 — 날짜마다 출처가 다르면 나눠 확인하게 하고 아무것도 쓰지 않는다."""
    put_rows(env["root"], NEW_ROWS[:1], NEW_BATCH)
    put_rows(env["root"], NEW_ROWS[1:], NEW_BATCH, source="KRX")
    env["now"]["t"] = datetime(2026, 12, 8, 17, 0, tzinfo=KST)
    before = tree(env["root"])
    r = env["c"].post("/grid-paper/evidence", json=ev_body()).json()
    assert (r["outcome"], r["code"]) == ("invalid", "MIXED_SOURCE")
    assert tree(env["root"]) == before


def test_evidence_gap_days_rejected(env):
    put_rows(
        env["root"],
        NEW_ROWS + [("2026-12-09", 81000, 82000, 80000, 81500)],
        NEW_BATCH.replace("12-08", "12-09"),
    )
    env["now"]["t"] = datetime(2026, 12, 9, 17, 0, tzinfo=KST)
    rows = [NEW_ROWS[0], ("2026-12-09", 81000, 82000, 80000, 81500)]
    r = (
        env["c"]
        .post("/grid-paper/evidence", json=ev_body(rows, batch="2026-12-09T07:00:00Z"))
        .json()
    )
    assert r["code"] == "GAP"


def test_separated_needed_days_complete_in_groups(env):
    """검증자 r1 F2 — 12/8 만 근거가 있고 12/7 · 12/9 가 필요하면 화면이 서버 거래일로 묶음을 나눌 수 있게
    행마다 출처 · 다음 거래일을 준다. 묶음마다 따로 저장하면 둘 다 받아들여 보류가 풀린다."""
    from tests._poc7_17_support import evidence_rec, put_evidence

    c, root = env["c"], env["root"]
    assert c.post("/grid-paper/plans", json=body()).json()["outcome"] == "recorded"
    put_rows(root, NEW_ROWS, NEW_BATCH)
    put_evidence(
        root,
        evidence_rec(
            "3" * 32,
            [NEW_ROWS[1]],
            fetched_at=NEW_BATCH,
            ex_check={"from": "2026-12-08", "through": "2026-12-08", "ex_dates": []},
            recorded_at="2026-12-08T17:30:00+09:00",
        ),
    )
    d9 = ("2026-12-09", 81000, 82000, 80000, 81500)
    put_rows(root, [d9], "2026-12-09T07:00:00Z")
    env["now"]["t"] = datetime(2026, 12, 9, 17, 0, tzinfo=KST)
    st = c.get("/grid-paper/state").json()
    need = st["evidence"]["needed"]
    assert [(n["day"], n["next_day"], n["source"]) for n in need] == [
        ("2026-12-07", "2026-12-08", "FinanceDataReader"),
        ("2026-12-09", "2026-12-10", "FinanceDataReader"),
    ]
    assert st["evidence"]["max_rows"] == RC.EVIDENCE_MAX_ROWS == 200
    b = st["batch"]
    both = c.post(
        "/grid-paper/evidence", json=ev_body([NEW_ROWS[0], d9], batch=b)
    ).json()
    assert both["code"] == "GAP"
    one = c.post(
        "/grid-paper/evidence",
        json=ev_body([NEW_ROWS[0]], batch=b, request_id="4" * 32),
    ).json()
    two = c.post(
        "/grid-paper/evidence", json=ev_body([d9], batch=b, request_id="5" * 32)
    ).json()
    assert one["outcome"] == two["outcome"] == "recorded"
    assert two["state"]["evidence"]["needed"] == []
    r = c.get("/grid-paper/replay", params={"plan": RID}).json()
    assert [d["day"] for d in r["days"]] == ["2026-12-08", "2026-12-09"]


def test_needed_row_next_day_follows_server_calendar(env):
    """다음 거래일 = 서버 거래일 파일(12/25 휴장 · 주말) — 화면이 이 값으로만 이어짐을 판단한다."""
    from dataclasses import replace

    from app.grid_paper import view as V

    ctx = V.Context.load(env["root"], T0)
    row = V._needed_json(ctx, replace(ctx.rows["2026-12-04"], day="2026-12-24"))
    assert row["next_day"] == "2026-12-28" and row["source"] == "FinanceDataReader"


def test_forward_on_fixed_past_data_matches_retro(env, tmp_path, monkeypatch):
    """판정 §3 — 날짜가 지나야 얻는 결과는 고정한 과거 자료로 대조: 11/20 16:00 뒤 저장 → 11/23 시가부터."""
    from tests._poc7_17_support import (
        SEED_RID,
        evidence_rec,
        put_calendar,
        put_evidence,
    )

    root = tmp_path / "past"
    put_rows(root, [r for r in ROWS if r[0] <= "2026-11-20"], "2026-11-20T07:00:00Z")
    put_calendar(root)
    put_basis(root)
    monkeypatch.setattr(API, "_root", lambda: root)
    env["now"]["t"] = datetime(2026, 11, 20, 17, 0, tzinfo=KST)
    c = env["c"]
    r = c.post(
        "/grid-paper/plans",
        json=body(
            base_price=76210, levels=2, budget=2_000_000, batch="2026-11-20T07:00:00Z"
        ),
    ).json()
    assert r["outcome"] == "recorded" and "11/23 09:00" in r["message"]
    put_rows(root, ROWS, BATCH)  # 12/5 갱신(같은 값)
    put_evidence(root, evidence_rec(SEED_RID))
    env["now"]["t"] = datetime(2026, 12, 7, 17, 0, tzinfo=KST)
    f = c.get("/grid-paper/replay", params={"plan": RID}).json()
    g = c.get(
        "/grid-paper/replay",
        params={
            "base_date": "2026-11-20",
            "step_pct": 2,
            "levels": 2,
            "budget": 2_000_000,
        },
    ).json()
    assert (
        f["kind"] == "forward"
        and f["fills"] == g["fills"]
        and f["summary"] == g["summary"]
    )
    assert f["summary"]["total"] == 220345.06 and [x["px"] for x in f["fills"][:4]] == [
        74200.0,
        73160.0,
        78760.0,
        78760.0,
    ]


def test_broken_plan_listed_and_not_replayed(env):
    p = env["root"] / RC.PLANS_DIR / f"{RID}.json"
    p.parent.mkdir(parents=True)
    p.write_text("{}", encoding="utf-8")
    st = env["c"].get("/grid-paper/state").json()
    assert st["plans"] == [] and st["bad_plans"][0]["file"] == f"{RID}.json"
    assert (
        "읽지 못함"
        in env["c"]
        .get("/grid-paper/replay", params={"plan": RID})
        .json()["input_error"]
    )


def test_frontend_fixture_is_current_backend_output(tmp_path):
    """프런트 시험 고정 응답(gridPaperFixtures.json) = 지금 백엔드 출력 — 낡은 고정 응답을 잡는다."""
    from tests._poc7_17_support import FIXTURE, frontend_fixtures

    want = json.loads(json.dumps(frontend_fixtures(tmp_path), ensure_ascii=False))
    assert json.loads(FIXTURE.read_text(encoding="utf-8")) == want


# ── 검증자 r4 F9 · F10 — 거래일 파일 없음 · 같은 번호 근거의 내용 비교 ──


@pytest.mark.parametrize(
    "t,row,start,said",
    [
        (
            datetime(2026, 12, 30, 16, 0, tzinfo=KST),
            ("2026-12-30", 82000, 83000, 81000, 82500),
            "2027-01-01",  # 12/31 고정 휴장 · 1/1 은 공통 계약상 거래일(연 2~3회 오판 허용)
            "1/1",
        ),
        (
            datetime(2026, 4, 30, 16, 0, tzinfo=KST),
            ("2026-04-30", 82000, 83000, 81000, 82500),
            "2026-05-04",  # 5/1 고정 휴장 · 5/2~3 주말
            "5/4",
        ),
    ],
)
def test_no_calendar_file_start_skips_fixed_holidays_on_every_screen(
    env, t, row, start, said
):
    """검증자 r4 F9 재현 — 거래일 파일이 없을 때 첫 화면 '지금 시작하면' · 저장 답 · 기록 · 다시 열기 · 목록이
    모두 같은 시작일(12/31 · 5/1 아님)."""
    c, root = env["c"], env["root"]
    (root / "state" / "market_meta" / "krx_trading_days_2026.csv").unlink()
    fetched = t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    put_rows(root, [row], fetched)
    env["now"]["t"] = t
    st = c.get("/grid-paper/state").json()
    assert st["batch"] == fetched
    assert st["next_open"] == {"day": start, "at": f"{start}T09:00:00+09:00"}
    res = c.post(
        "/grid-paper/plans", json=body(base_price=row[4], batch=fetched)
    ).json()
    assert res["outcome"] == "recorded" and f"{said} 09:00 시가부터" in res["message"]
    rec = _rec(root)
    assert (rec.start_day, rec.start_open_at) == (start, f"{start}T09:00:00+09:00")
    env["now"]["t"] = t + timedelta(minutes=1)
    w = c.get("/grid-paper/replay", params={"plan": RID}).json()
    assert w["kind"] == "forward" and w["window"]["start_day"] == start
    st = c.get("/grid-paper/state").json()
    assert [p["start_day"] for p in st["plans"]] == [start] and st["bad_plans"] == []


@pytest.mark.parametrize(
    "over,code",
    [
        ({"ex_dates": ["2026-12-08"]}, "ID_CONFLICT"),
        ({"source": "다른 출처 화면"}, "ID_CONFLICT"),
        ({"rows": [list(r) for r in NEW_ROWS[:1]]}, "ID_CONFLICT"),
        (
            {"rows": [list(NEW_ROWS[0]), ["2026-12-08", 83200, 84000, 80500, 81005]]},
            "ID_CONFLICT",
        ),
        (
            {"source": "  증권사 앱 일별 시세 "},
            "ALREADY",
        ),  # 앞뒤 빈칸만 다름 = 기록되는 글이 같음
        (
            {"batch": "2026-12-08T07:30:00Z"},
            "ALREADY",
        ),  # 자료판 = 저장 당시 상황(계획과 같은 기준)
    ],
)
@pytest.mark.parametrize("path", ["entry", "inflight"])
def test_evidence_same_number_compares_all_confirmed_content(env, over, code, path):
    """검증자 r4 F10 — 같은 저장 번호의 근거는 날짜 · 네 값 · 분배락 날짜 · 출처 글이 모두 같아야 같은 요청.
    하나라도 다르면 ID_CONFLICT · 저장된 파일 바이트 그대로. 입구(이미 완성) · 진행 중(그 사이 완성) 두 경로."""
    from app.grid_paper import actions as AC

    root, got = env["root"], {}
    put_rows(root, NEW_ROWS, NEW_BATCH)
    t = datetime(2026, 12, 8, 17, 0, tzinfo=KST)
    p = root / RC.EVIDENCE_DIR / f"{'2' * 32}.json"

    def first():
        got["b"] = AC.save_evidence(root, ev_body(), lambda: t, lambda: None)
        got["saved"] = p.read_bytes()

    if path == "entry":
        first()
        res = AC.save_evidence(root, ev_body(**over), lambda: t, lambda: None)
    else:  # 다른 내용 요청 A 가 첫 확인을 지나는 사이 같은 번호 B(원래 내용)가 완성됨

        def hold():
            if "b" not in got:
                first()

        res = AC.save_evidence(root, ev_body(**over), lambda: t, hold)
    assert got["b"].outcome == "recorded"
    assert res.code == code and res.outcome == (
        "error" if code == "ID_CONFLICT" else "already"
    )
    assert p.read_bytes() == got["saved"]
    assert (
        len(list((root / RC.EVIDENCE_DIR).iterdir())) == 2
    )  # 처음 근거 + 이 번호 하나


def test_evidence_same_number_compares_stored_ex_check_field(env):
    """평가가 쓰는 것은 기록의 분배락 확인 칸(`ex_check`)이다 — 근거 문장이 요청과 같아도 그 칸이 다르면
    같은 요청이 아니다(ID_CONFLICT · 파일 그대로)."""
    from app.grid_paper import actions as AC

    root = env["root"]
    put_rows(root, NEW_ROWS, NEW_BATCH)
    t = datetime(2026, 12, 8, 17, 0, tzinfo=KST)
    assert AC.save_evidence(root, ev_body(), lambda: t, lambda: None).outcome == (
        "recorded"
    )
    p = root / RC.EVIDENCE_DIR / f"{'2' * 32}.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    d["ex_check"]["ex_dates"] = [
        "2026-12-08"
    ]  # 문장은 '없음' 그대로 · 칸만 다름(읽는 규칙은 통과)
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    assert RC.read_evidence(p).ex_check.ex_dates == ("2026-12-08",)
    saved = p.read_bytes()
    res = AC.save_evidence(root, ev_body(), lambda: t, lambda: None)
    assert (res.outcome, res.code) == (
        "error",
        "ID_CONFLICT",
    ) and p.read_bytes() == saved
