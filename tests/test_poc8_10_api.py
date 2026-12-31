"""POC8-10 조회(판정 §1 · §2) — 비교와 같은 판 · 다시 계산하지 않음 · 막힌 사유 · KODEX 200 가격 근거 · 최근 기록 한 줄.

임시 시세 DB · 임시 연구 폴더 · 임시 저장소만 쓴다(시세 자료 = POC7-08 시험 것 · 가격판 = POC8-08 · 09 시험 것)."""

from __future__ import annotations

import copy
import json
import sqlite3

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import api_forward_record as FR
from app import api_selection_compare as SC
from app import api_weekly_grid_review as API
from app import decision_evidence_readonly as RO
from app import decision_evidence_store as DS
from app import trading_day_once as TD
from app import weekly_grid_review as GR
from app.selection_compare_job import review_rows
from tests import test_poc7_08_selection_compare as S
from tests import test_poc8_08_api as A8
from tests import test_poc8_09_board as B
from tests._poc8_08_fixture import kst, make_root, setting
from tests._poc8_10_support import grid_review, payload
from tests.test_poc8_10_flow import bundle

base, env, spy = S.base, S.env, S.spy
REAL_ONCE = TD.once  # 아래 `env` 는 평일 규칙으로 바꿔 끼운다
URL, RECORDS = "/weekly/grid-review", "/weekly/grid-review/records"
SIGNAL = S.SIGNAL


@pytest.fixture
def web(env, tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    monkeypatch.setattr(API, "_root", lambda: root)
    monkeypatch.setattr(API, "_now", lambda: kst("2026-11-22T12:00:00"))
    db = tmp_path / "decision_evidence.sqlite"
    monkeypatch.setattr(DS, "DEFAULT_DB_PATH", db)
    app = FastAPI()
    app.include_router(SC.router)
    app.include_router(API.router)
    c = TestClient(app, base_url="http://127.0.0.1:8000")
    return {**env, "c": c, "root": root, "records": db}


def ok(web):
    r = web["c"].get(URL)
    assert r.status_code == 200
    return r.json()


# ── 같은 주 · 같은 순위 · 한 번만 계산 ─────────────────────────────


def test_rows_are_the_same_weeks_ranks_as_selection_compare(web, spy):
    cmp = web["c"].get(S.URL).json()["compare"]
    got = ok(web)
    assert got["state"] == "ok" and got["signal"] == cmp["signal"] == SIGNAL
    assert got["month"] == cmp["month"] and got["dates"][-1] == SIGNAL
    assert spy["n"] == 1, "같은 자료면 두 칸이 한 계산을 함께 쓴다"
    by = {x["code"]: x for x in got["rows"]}
    for r, codes in got["ranges"].items():
        assert len(codes) == cmp["ranges"][r]["n_range"]
        ranks = [by[c]["rank"] for c in codes]
        assert ranks == sorted(ranks), "기존 1개월 순위 순서 그대로"
        for x in cmp["ranges"][r]["rows"]:
            assert by[x["code"]]["rank"] == x["rank"]
            # 비교 응답은 비율 · 이 칸은 % (저장한 1개월 값 그대로)
            assert by[x["code"]]["ret"] == pytest.approx(x["ret"] * 100)
            assert by[x["code"]]["name"] == x["name"]


def test_closes_and_flow_come_from_stored_prices(web):
    got = ok(web)
    with sqlite3.connect(web["db"]) as con:
        for x in [got["base"], *got["rows"]]:
            want = [
                con.execute(
                    "SELECT close FROM etf_daily_price WHERE ticker=? AND date=?",
                    (x["code"], d),
                ).fetchone()[0]
                for d in got["dates"]
            ]
            assert x["closes"] == want
            assert x["flow"] == GR.flow(got["dates"], want)
    assert got["base"]["code"] == "069500"


# ── 하루 하락 — 같은 판의 저장 종가(판정 Q6) ────────────────────────


def spoil(web, sql, *args):
    with sqlite3.connect(web["db"]) as con:
        assert con.execute(sql, args).rowcount == 1


def test_daily_closes_come_from_the_same_stored_prices(web):
    got = ok(web)
    days = got["daily_days"]
    assert days == GR.period_days(got["dates"][0], got["dates"][-1])
    with sqlite3.connect(web["db"]) as con:
        for x in [got["base"], *got["rows"]]:
            q = "SELECT close FROM etf_daily_price WHERE ticker = ? AND date = ?"
            want = [con.execute(q, (x["code"], d)).fetchone()[0] for d in days]
            assert x["day_closes"] == want
            assert [x["day_closes"][days.index(d)] for d in got["dates"]] == x["closes"]
            assert x["day_drop"] == GR.day_drop(days, want)
    assert {x["day_drop"]["state"] for x in got["rows"]} - {"unknown"}


@pytest.mark.parametrize("how", ["no_row", "no_close", "intraday", "no_time"])
def test_a_day_without_a_close_only_stops_that_etfs_daily_drop(web, how):
    first = ok(web)
    x, day = first["rows"][0], first["daily_days"][1]
    assert day not in first["dates"]
    at = "WHERE ticker = ? AND date = ?"
    sql, why = {
        "no_row": (f"DELETE FROM etf_daily_price {at}", "저장 종가 없음"),
        "no_close": (f"UPDATE etf_daily_price SET close = 0 {at}", "저장 종가 없음"),
        "intraday": (
            f"UPDATE etf_daily_price SET fetched_at = date || 'T11:00:00+09:00' {at}",
            "장중에 저장된 값",
        ),
        "no_time": (
            f"UPDATE etf_daily_price SET fetched_at = '?' {at}",
            "저장 시각을 알 수 없는 값",
        ),
    }[how]
    spoil(web, sql, x["code"], day)
    got = ok(web)
    y = next(r for r in got["rows"] if r["code"] == x["code"])
    d = y["day_drop"]
    assert (d["state"], d["missing"], d["why"]) == ("unknown", [day], why)
    assert (d["from"], d["to"], d["drop"]) == (None, None, None)
    # 주 마감 흐름 · 순위 · 다른 종목은 그대로
    assert (y["flow"], y["rank"], y["ret"]) == (x["flow"], x["rank"], x["ret"])
    rest = [r for r in first["rows"] if r["code"] != x["code"]]
    assert [r for r in got["rows"] if r["code"] != x["code"]] == rest


def test_mixed_reasons_are_not_given_to_every_day(web):
    """하루는 장중 저장, 하루는 행이 없음 — 첫 사유를 두 날 모두에 붙이지 않는다(주 마감 흐름도 같은 규칙)."""
    first = ok(web)
    x, days, weeks = first["rows"][0], first["daily_days"], first["dates"]
    gone = "DELETE FROM etf_daily_price WHERE ticker = ? AND date = ?"
    noon = (
        "UPDATE etf_daily_price SET fetched_at = date || 'T11:00:00+09:00' "
        "WHERE ticker = ? AND date = ?"
    )
    spoil(web, noon, x["code"], days[1])
    spoil(web, gone, x["code"], days[2])
    y = next(r for r in ok(web)["rows"] if r["code"] == x["code"])
    d = y["day_drop"]
    assert (d["state"], d["missing"]) == ("unknown", days[1:3])
    assert d["why"] == "종가가 없거나 마감 뒤에 저장된 값이 아님"
    assert y["flow"] == x["flow"]
    spoil(web, noon, x["code"], weeks[1])
    spoil(web, gone, x["code"], weeks[2])
    f = next(r for r in ok(web)["rows"] if r["code"] == x["code"])["flow"]
    assert (f["state"], f["missing"]) == ("unknown", weeks[1:3])
    assert f["why"] == "종가가 없거나 마감 뒤에 저장된 값이 아님"


def test_compare_response_is_the_calculation_itself(web, monkeypatch):
    raw = []
    real = SC._run_job

    def run(db, chosen):
        raw.append(copy.deepcopy(real(db, chosen)))
        return copy.deepcopy(raw[0])

    monkeypatch.setattr(SC, "_run_job", run)
    SC._reset_cache()
    ok(web)
    ok(web)
    got = web["c"].get(S.URL).json()["compare"]
    want = json.loads(json.dumps(SC._view(raw[0])))
    assert len(raw) == 1 and "review" in raw[0]
    assert {k: got[k] for k in want} == want, "후보를 읽어도 비교 응답은 그대로"
    assert set(got) == {*want, "state", "code", "reused"}


def test_blocked_reason_is_passed_through_without_calculation(web, spy, monkeypatch):
    monkeypatch.setattr(FR, "_bundle_running", lambda: True)
    cmp = web["c"].get(S.URL).json()["compare"]
    got = ok(web)
    assert (got["state"], got["code"], got["text"]) == (
        cmp["state"],
        cmp["code"],
        cmp["text"],
    )
    assert got["state"] != "ok" and "rows" not in got and spy["n"] == 0


def test_missing_kodex_or_period_is_a_reason_not_a_guess(web, monkeypatch):
    real = SC._run_job

    def without(key):
        def run(db, chosen):
            cur = real(db, chosen)
            if key == "base":
                cur["review"]["base"] = None
            elif key == "start":
                cur["month"]["start"] = None
            elif key == "closed":
                cur["month"]["start"] = "2026-10-24"  # 토요일
            else:
                cur["month"]["end"] = "2026-11-19"  # 기준 주의 마지막 거래일이 아님
            return cur

        return run

    for key, code in (
        ("base", "NO_BASE"),
        ("start", "NO_PERIOD"),
        ("closed", "NO_PERIOD"),
        ("end", "NO_PERIOD"),
    ):
        SC._reset_cache()
        monkeypatch.setattr(SC, "_run_job", without(key))
        got = ok(web)
        assert (got["state"], got["code"]) == ("blocked", code) and got["text"]


def test_only_an_ok_compare_gives_candidates(web):
    status, cur = SC.review_source(web["db"], web["cfg"])
    assert status["compare"]["state"] == "ok" and cur
    now = kst("2026-11-22T12:00:00")
    for compare, c in (
        ({"state": "error", "code": "ERROR", "text": "계산 실패"}, cur),
        (status["compare"], None),
    ):
        got = GR.build({**status, "compare": compare}, c, web["root"], now, False)
        assert "rows" not in got


def test_review_part_keeps_only_the_two_ranges_and_kodex():
    names = ("069500", "A", "B", "C")
    items = [
        {
            "ticker": t,
            "name": t,
            "rank": i,
            "one_month": {"value": 1.0},
            "closes": [1.0] * 5,
            "week_gap": None,
        }
        for i, t in enumerate(names, 1)
    ]
    cur = {"ranges": {"high": {"codes": ["A"]}, "small": {"codes": ["C"]}}}
    week = ["2026-12-18", "2026-12-24"]
    trading = TD.once()
    got = review_rows({"weekly": {"dates": week}, "items": items}, cur, {}, trading)
    assert [x["code"] for x in got["rows"]] == ["A", "C"]
    assert got["base"]["code"] == "069500" and got["dates"] == week
    assert got["days"] == GR.period_days(*week)
    assert got["base"]["day_closes"] == [None] * 5
    # 주 마감 날짜를 정하지 못한 판이어도 비교 계산을 막지 않는다
    got = review_rows({"weekly": {"dates": None}, "items": items}, cur, {}, trading)
    assert (got["dates"], got["days"]) == (None, [])
    assert got["rows"][0]["day_closes"] == []


def test_unexpected_error_is_an_answer_not_500(web, monkeypatch):
    def boom(*a):
        raise RuntimeError("x")

    monkeypatch.setattr(GR, "build", boom)
    got = ok(web)
    assert got["state"] == "error" and "RuntimeError" in got["text"]


# ── 거래소 종가 · KODEX 200 가격 근거 ──────────────────────────────


def test_no_evidence_leaves_candidates_and_says_none(web):
    got = ok(web)
    assert got["official"] == {
        "error": None,
        "last_day": None,
        "received_at": None,
        "unread_runs": 0,
        "text": None,
    }
    n = len(got["days"])
    for x in got["rows"]:
        assert (x["official"]["need"], x["official"]["have"]) == (n, 0)
        assert x["official"]["none"] == got["days"]
        assert {w["state"] for w in x["official"]["week"]} == {"none"}


def test_official_closes_are_compared_not_mixed(web):
    first = ok(web)
    x = first["rows"][0]
    d0, d1 = first["dates"][:2]
    bundle(
        web["root"],
        "2026-11-21T08:42:00",
        {d0: {x["code"]: x["closes"][0]}, d1: {x["code"]: x["closes"][1] + 1}},
    )
    got = ok(web)["rows"][0]
    assert [w["state"] for w in got["official"]["week"]][:2] == ["same", "differ"]
    assert got["closes"] == x["closes"] and got["flow"] == x["flow"]


def test_official_failure_only_empties_its_own_part(web, monkeypatch):
    def boom(*a):
        raise OSError("disk")

    monkeypatch.setattr(GR, "official", boom)
    got = ok(web)
    assert got["state"] == "ok" and "OSError" in got["official"]["error"]
    assert all(x["official"] is None for x in got["rows"])


def test_kodex_failure_only_empties_its_own_part(web, monkeypatch):
    from app.grid_compare import view as V

    def boom(*a):
        raise ValueError("x")

    monkeypatch.setattr(V, "state", boom)
    got = ok(web)
    assert got["state"] == "ok" and got["rows"]
    assert list(got["kodex"]) == ["error", "text"]
    assert "ValueError" in got["kodex"]["error"]
    assert got["kodex"]["text"]["head"] == "원가격 확인 불가"


def test_kodex_uses_the_grid_board_for_the_review_period(web, monkeypatch):
    make_root(web["root"])
    monkeypatch.setattr(API, "_now", lambda: kst("2026-12-23T17:00:00"))
    got = ok(web)
    k = got["kodex"]
    assert (k["error"], k["need"], k["ok"], k["stuck"]) == (
        None,
        len(got["days"]),
        len(got["days"]),
        [],
    )
    # 분배락일은 '확인된 날'로 세고 따로 적는다 · 이어지는 구간은 그 다음 날부터
    assert k["ex"] == [{"day": "2026-10-29", "by": "manual"}]
    assert k["span"] == {"first": "2026-10-30", "last": "2026-12-04", "days": 26}
    assert k["plan"] is None


grid = B.env


def test_kodex_days_without_evidence_are_listed(grid):
    root = grid["root"]
    B.only_oci(grid)
    B.oci_run(grid, "2026-12-22T08:42:00", "2026-12-21")
    days = GR.period_days("2026-12-17", "2026-12-23")
    k = GR.kodex_status(root, kst("2026-12-23T17:00:00"), False, days)
    assert (k["need"], k["ok"]) == (5, 3)
    assert [x["day"] for x in k["stuck"]] == ["2026-12-22", "2026-12-23"]
    assert all(x["why"] for x in k["stuck"])
    assert k["span"]["last"] == "2026-12-21" and k["received_at"]


def test_a_guessed_rights_day_stays_a_guess(grid):
    B.test_blank_code_day_without_a_notice_is_called_a_guess(grid)
    k = GR.kodex_status(grid["root"], grid["clock"]["t"], False, ["2026-12-22"])
    assert (k["ok"], k["ex"]) == (1, [{"day": "2026-12-22", "by": "guess"}])


def test_kodex_offers_latest_plan_setting(grid):
    root = grid["root"]
    B.only_oci(grid)
    B.oci_run(grid, "2026-12-23T08:42:00", "2026-12-22")
    grid["clock"]["t"] = kst("2026-12-23T08:50:00")
    s = B.get(grid, "/grid-compare/state")
    fwd = s["forward"]
    assert fwd["base_ok"] and fwd["base_day"] == "2026-12-22"
    assert GR.kodex_status(root, grid["clock"]["t"], False, [])["plan"] is None
    body = A8.plan_body(s, budget="1000000", s=setting("3", "5", "1", "dip"))
    assert B.post(grid, "/grid-compare/plans", body)["outcome"] == "recorded"
    k = GR.kodex_status(root, grid["clock"]["t"], False, ["2026-12-22"])
    assert k["plan"]["budget"] == 1000000
    assert k["plan"]["setting"] == {
        "gap_pct": "3.00",
        "levels": 5,
        "first_weight": "1.00",
        "entry": "dip",
    }
    assert k["plan"]["start_day"] == fwd["next_day"]


# ── 한 묶음 — 서버가 만들고 그대로 저장된다 ─────────────────────────

PACK = "/weekly/grid-review/pack"


def ask(got, **over):
    first = next(c for c in got["ranges"]["high"] if c != "069500")
    return {
        "read_id": got["read_id"],
        "range": "high",
        "codes": [first],
        "budget": "1,000,000",
        "setting": setting("3", "5", "1", "dip"),
        "budget_in_question": False,
    } | over


def test_pack_is_made_from_what_the_screen_read(web, spy):
    got = ok(web)
    r = web["c"].post(PACK, json=ask(got))
    assert r.status_code == 200 and spy["n"] == 1, "자료를 다시 읽거나 계산하지 않음"
    g = r.json()
    code = g["picks"][0]["code"]
    assert g["picks"] == [next(x for x in got["rows"] if x["code"] == code)]
    for k in ("signal", "dates", "daily_days", "month", "base", "official"):
        assert g[k] == got[k]
    assert g["kodex"] == {k: v for k, v in got["kodex"].items() if k != "plan"}
    assert g["range_title"] == got["range_text"]["high"]["full"]
    # 그 사이 시세가 바뀌어도 화면이 보고 있는 값으로 만든다
    spoil(
        web,
        "UPDATE etf_daily_price SET close = 1 WHERE ticker = ? AND date = ?",
        code,
        SIGNAL,
    )
    assert web["c"].post(PACK, json=ask(got)).json() == g
    new = ok(web)
    assert new["read_id"] != got["read_id"]


def test_the_pack_the_server_made_can_be_saved(web):
    got = ok(web)
    for r, codes in got["ranges"].items():
        picks = [c for c in codes if c != "069500"][:2]
        g = web["c"].post(PACK, json=ask(got, range=r, codes=picks)).json()
        at = f"{got['signal']}T12:00:00Z"
        g |= {"pre": {"choice": "hold", "at": at}, "fixed_at": at}
        g |= {"final": {"choice": None, "ai_use": None}}
        p = payload(g)
        keep = {k: v for k, v in p.items() if k != "source_screen"}
        keep |= {"gemini_answer_text": "", "claude_answer_text": ""}
        keep |= {"linked_market_refresh_id": None}
        DS.insert_record(
            source_screen=p["source_screen"], db_path=web["records"], **keep
        )


def test_a_read_the_server_no_longer_has_is_asked_again(web):
    got = ok(web)
    for _ in range(3):
        ok(web)
    assert web["c"].post(PACK, json=ask(got)).status_code == 200
    ok(web)
    for old in (got["read_id"], "", "x"):
        r = web["c"].post(PACK, json=ask(got, read_id=old))
        assert r.status_code == 409 and "다시 읽어야" in r.json()["detail"]


def test_pack_refuses_with_a_reason(web, monkeypatch):
    got = ok(web)
    bad = setting("0", "5", "1", "dip")
    for over, why in (
        ({"setting": bad}, "사팔 조건 확인 필요"),
        ({"budget": ""}, "사팔 조건 확인 필요"),
        ({"codes": []}, "한 종목 또는 두 종목"),
        ({"codes": ["069500"]}, "지금 범위에 없습니다"),
        ({"range": "all"}, "지금 범위에 없습니다"),
    ):
        r = web["c"].post(PACK, json=ask(got, **over))
        assert r.status_code == 422 and why in r.json()["detail"]
    assert web["c"].post(PACK, json=ask(got, budget_in_question=1)).status_code == 422
    monkeypatch.setattr(FR, "LOOPBACK_CLIENTS", {"127.0.0.1"})
    assert web["c"].post(PACK, json=ask(got)).status_code == 403


# ── 최근 기록 한 줄 ────────────────────────────────────────────────


def test_last_record_line_does_not_read_candidates(web, spy, monkeypatch):
    monkeypatch.setattr(TD, "once", REAL_ONCE)  # 저장할 묶음은 실제 12/24 주
    assert web["c"].get(RECORDS).json() == {"error": None, "last": None}
    assert not web["records"].exists(), "기록 파일이 없으면 만들지 않음"
    insert(web, "2026-12-24", {"choice": "hold", "ai_use": "used"}, "첫 번째")
    insert(web, "2026-12-24", {"choice": "418670", "ai_use": "used"}, "두 번째")
    other = {"user_memo": "다른 화면의 더 새 기록", "question_text": "q"}
    DS.insert_record(
        asof="2026-12-24",
        source_screen="market_discovery",
        filters=payload()["filters"],
        candidate_snapshot=[{"rank": 1, "ticker": "1", "name": "n"}],
        gpt_answer_text="답",
        gemini_answer_text="",
        claude_answer_text="",
        user_verdict="hold",
        next_checks=[],
        linked_market_refresh_id=None,
        db_path=web["records"],
        **other,
    )
    got = web["c"].get(RECORDS).json()["last"]
    assert (got["asof"], got["target_label"], got["summary"]) == (
        "2026-12-24",
        "TIGER 글로벌AI사이버보안(418670)",
        "두 번째",
    )
    insert(web, "2026-12-24", {"choice": None, "ai_use": None}, "")
    got = web["c"].get(RECORDS).json()["last"]
    assert (got["target_label"], got["summary"]) == ("선택 안 함", "")
    assert spy["n"] == 0


def insert(web, asof, final, memo):
    p = payload(grid_review(final=final), user_memo=memo)
    keep = {k: v for k, v in p.items() if k != "source_screen"}
    keep |= {"gemini_answer_text": "", "claude_answer_text": ""}
    keep |= {"linked_market_refresh_id": None}
    DS.insert_record(source_screen=p["source_screen"], db_path=web["records"], **keep)


def test_record_store_failure_is_an_answer(web, monkeypatch):
    def boom(**k):
        raise sqlite3.OperationalError("locked")

    monkeypatch.setattr(RO, "latest_record", boom)
    got = web["c"].get(RECORDS).json()
    assert got["last"] is None and "OperationalError" in got["error"]


@pytest.mark.parametrize("url", [URL, RECORDS])
def test_only_this_pc_may_read(web, monkeypatch, url):
    monkeypatch.setattr(FR, "LOOPBACK_CLIENTS", {"127.0.0.1"})
    assert web["c"].get(url).status_code == 403


def test_reading_writes_nothing(web):
    make_root(web["root"])
    ok(web)
    before = S.tree(web["root"]), S.tree(web["cfg"].root)
    ok(web)
    web["c"].get(RECORDS)
    assert web["c"].post(PACK, json=ask(ok(web))).status_code == 200
    assert (S.tree(web["root"]), S.tree(web["cfg"].root)) == before
    assert json.dumps(ok(web))
