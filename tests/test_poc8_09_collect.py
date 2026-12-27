"""POC8-09 OCI 수집 단계 — 대상일 · 상한 · 재시도 · 이상 응답 · 이력 이어가기(AC1) · 실제 수집기 연결."""

from __future__ import annotations

import gzip
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import requests

from app.grid_price import ledger as LG
from app.grid_price.notices import NOTICES
from app.kiwoom_investor_flow import KiwoomClient, KiwoomFlowError
from app.ml_evidence import daily_price as DP
from app.ml_evidence import store
from tests import test_poc6_05_evidence_daily as D
from tests._live_guard import PROJECT_ROOT
from tests._poc8_08_fixture import KW, kst
from tests._poc8_09_support import (
    AUTH,
    EV,
    REFUSED,
    Kiwoom,
    body,
    collect,
    make_db,
    raw_row,
    real_body,
    rows_of,
)
from tests.test_poc8_09_ledger import bars, closes

needs_real = pytest.mark.skipif(
    not (PROJECT_ROOT / KW).is_file(), reason="POC8-03 보관 응답이 없음(git 밖)"
)
FRI, SAT, MON, TUE = "2026-12-04", "2026-12-05", "2026-12-07", "2026-12-08"
DOWN = requests.ConnectionError("203.0.113.7 연결 끊김")
CALLS = {"token": 1, "chart": 1}


def good(n: int = 4) -> Kiwoom:
    return Kiwoom(body(rows_of(bars(n))))


def led(root: Path, now: str = "2026-12-31T12:00:00") -> LG.Ledger:
    f = LG.latest(root / EV, kst(now))
    assert not f.problem and f.ledger is not None, f.problem
    return f.ledger


# ---------------------------------------------------------------- 정상


@needs_real
def test_real_response_gives_all_days_and_prices(tmp_path):
    b = real_body(FRI)
    k = Kiwoom(b)
    _, sec = collect(tmp_path, "2026-12-05T08:42:00", k)
    assert (sec["status"], sec["target_day"], sec["missing_days"]) == ("OK", FRI, [])
    assert sec["calls"] == CALLS and k.calls == [("token",), ("chart", "069500", FRI)]
    days = led(tmp_path).days
    by = {r["dt"]: r for r in b["result_list"]}
    assert sorted(days) == DP.trading_days(LG.FROM, FRI, tmp_path / "state/market_meta")
    assert len(days) == 28  # 10/28(앞 대조용) + 10/29 ~ 12/4 27거래일
    for d, versions in days.items():
        want = by[d.replace("-", "")]
        assert list(versions[0].rows) == [{k: want[k] for k in LG.FIELDS if k in want}]
    # 받은 응답 글자는 그대로 보관
    kept = json.loads(
        gzip.decompress(store.read_object(tmp_path / EV, sec["response"]))
    )
    assert json.loads(kept["body"]) == b
    assert kept["params"] == {
        "stk_cd": "069500",
        "base_dt": "20261204",
        "upd_stkpc_tp": "0",
    }


@pytest.mark.parametrize(
    "at, target",
    [
        ("2026-12-05T08:42:00", FRI),  # 토
        ("2026-12-06T08:42:00", FRI),  # 일
        ("2026-12-07T08:42:00", FRI),  # 월 아침 — 오늘 장중 값은 요청하지 않음
        ("2026-12-08T08:42:00", MON),
        ("2026-12-26T08:42:00", "2026-12-24"),  # 성탄절 다음 날(토)
    ],
)
def test_target_is_last_closed_trading_day(tmp_path, at, target):
    k = Kiwoom(REFUSED)
    _, sec = collect(tmp_path, at, k)
    assert sec["target_day"] == target and k.calls[-1] == ("chart", "069500", target)


def test_second_run_of_the_day_does_not_ask_again(tmp_path):
    collect(tmp_path, "2026-12-05T08:42:00", good(), closes=closes(bars(3)))
    k = Kiwoom(AssertionError("조회 금지"))
    _, sec = collect(tmp_path, "2026-12-05T09:41:00", k)
    assert (sec["status"], k.calls, sec["ledger_changed"]) == (
        "SKIPPED_NO_NEW",
        [],
        False,
    )
    assert sec["ledger"] == led(tmp_path).sha
    # 공식 종가가 뒤에 도착 — 키움을 다시 부르지 않고 대조값만 더함
    _, sec = collect(tmp_path, "2026-12-06T09:41:00", k, closes=closes(bars(4)))
    assert (sec["status"], k.calls, sec["ledger_changed"]) == (
        "SKIPPED_NO_NEW",
        [],
        True,
    )
    assert [o.close for o in led(tmp_path).official[FRI]] == [int(bars(4)[-1][4])]


# ---------------------------------------------------------------- 실패 · 재시도 · 상한


def test_late_response_is_partial_then_recovered_at_0940(tmp_path):
    late = body(rows_of(bars(3)))  # 대상일(12/4)이 아직 없음
    _, sec = collect(tmp_path, "2026-12-05T08:42:00", Kiwoom(late))
    assert (sec["status"], sec["missing_days"]) == ("PARTIAL", [FRI])
    assert sec["reason"] == "키움 응답에 2026-12-04 가격이 아직 없음"
    _, sec = collect(tmp_path, "2026-12-05T09:41:00", good())
    assert (sec["status"], sec["missing_days"], sec["reason"]) == ("OK", [], None)


def test_connection_error_retried_once_in_a_run(tmp_path):
    k = Kiwoom(DOWN, body(rows_of(bars(4))))
    _, sec = collect(tmp_path, "2026-12-05T08:42:00", k)
    assert (sec["status"], sec["calls"], sec["reason"]) == (
        "OK",
        {"token": 1, "chart": 2},
        None,
    )


@pytest.mark.parametrize(
    "client, calls, word",
    [
        (Kiwoom(DOWN), {"token": 1, "chart": 2}, "연결 오류(ConnectionError)"),
        (Kiwoom(REFUSED), CALLS, "코드 1700"),
        (Kiwoom({}, token=AUTH), {"token": 1, "chart": 0}, "코드 8050"),
        (Kiwoom({}, token=DOWN), {"token": 1, "chart": 0}, "연결 오류"),
        (Kiwoom(ValueError("x")), CALLS, "키움 조회 단계 오류(ValueError)"),
    ],
)
def test_failures_keep_reason_without_address(tmp_path, client, calls, word):
    _, sec = collect(tmp_path, "2026-12-05T08:42:00", client)
    assert (sec["status"], sec["calls"], sec["days"]) == ("FAILED", calls, 0)
    assert led(tmp_path).days == {}  # 키움 값은 없음(공시 · 공식 종가만 담긴 이력)
    assert word in sec["reason"] and "203.0" not in json.dumps(sec, ensure_ascii=False)


@pytest.mark.parametrize("before", [False, True])
@pytest.mark.parametrize(
    "client",
    [
        Kiwoom({}, token=AUTH),
        Kiwoom({}, token=TypeError("x")),
        Kiwoom(REFUSED),
        Kiwoom(DOWN),
        Kiwoom(KeyError("x")),
        Kiwoom({"stk_cd": "114800"}),
        Kiwoom(body(rows_of(bars(3)))),  # 대상일 행이 없음
        None,  # 인증 정보 없음
    ],
)
def test_official_close_and_notice_are_kept_however_kiwoom_ends(
    tmp_path, monkeypatch, client, before
):
    """이미 읽은 거래소 공식 종가 · 공시는 키움 조회가 어떻게 끝나든 이력에 남는다(검증자 r1 F1)."""
    for k in ("KIWOOM_APP_KEY", "KIWOOM_APP_SECRET"):
        monkeypatch.delenv(k, raising=False)
    if before:
        collect(tmp_path, "2026-12-04T08:42:00", Kiwoom(body(rows_of(bars(3)))))
    want = closes(bars(4))
    _, sec = collect(tmp_path, "2026-12-05T08:42:00", client, closes=want)
    got = led(tmp_path)
    assert (sec["ledger"], sec["ledger_changed"]) == (got.sha, True)
    assert {d: [x.close for x in v] for d, v in got.official.items()} == {
        d: [int(c)] for d, c in want.items()
    }
    assert set(got.notices) == set(NOTICES) and FRI not in got.days
    assert (sec["status"] in ("FAILED", "PARTIAL"), sec["official_days"]) == (
        True,
        len(want),
    )
    assert FRI in sec["missing_days"] and sec["reason"]
    # 다음 회차가 키움 값을 더해도 앞에서 담은 공식 종가는 한 벌 그대로
    _, sec = collect(tmp_path, "2026-12-05T09:41:00", good())
    after = led(tmp_path)
    assert (sec["status"], after.official) == ("OK", got.official)


def test_daily_cap_counts_the_whole_day_and_resets_next_day(tmp_path):
    for at in ("08:42:00", "09:41:00"):
        _, sec = collect(tmp_path, f"2026-12-05T{at}", Kiwoom(DOWN))
        assert sec["calls"] == {"token": 1, "chart": 2}
    k = good()
    _, sec = collect(tmp_path, "2026-12-05T10:30:00", k)
    assert (sec["reason"], k.calls) == ("오늘 키움 조회 상한에 닿음", [])
    _, sec = collect(tmp_path, "2026-12-06T08:42:00", k)
    assert sec["status"] == "OK"


def test_chart_cap_alone_also_stops(tmp_path):
    collect(tmp_path, "2026-12-05T08:42:00", Kiwoom(DOWN))  # 일봉 2
    from tests._poc8_09_support import publish

    s = DP._section() | {"calls": {"token": 0, "chart": 1}, "target_day": FRI}
    publish(
        tmp_path / EV, "20261205T000000Z_00000001", kst("2026-12-05T09:00:00"), s, []
    )
    k = Kiwoom(DOWN)
    _, sec = collect(tmp_path, "2026-12-05T09:41:00", k)
    assert sec["calls"] == {"token": 1, "chart": 1}  # 남은 한 번만


def test_no_credentials_means_no_call(tmp_path, monkeypatch):
    for k in ("KIWOOM_APP_KEY", "KIWOOM_APP_SECRET"):
        monkeypatch.delenv(k, raising=False)
    _, sec = collect(tmp_path, "2026-12-05T08:42:00", None)
    assert (sec["status"], sec["reason"]) == ("FAILED", "키움 인증 정보 없음")
    assert sec["calls"] == {"token": 0, "chart": 0}


def test_gap_day_asked_twice_at_most_per_target(tmp_path):
    rows = [r for r in rows_of(bars(4)) if r["dt"] != "20261202"]
    for i, at in enumerate(("2026-12-05T08:42:00", "2026-12-05T09:41:00")):
        _, sec = collect(tmp_path, at, Kiwoom(body(rows)))
        assert (sec["status"], sec["calls"]["chart"]) == ("PARTIAL", 1), i
    k = good()
    _, sec = collect(tmp_path, "2026-12-06T08:42:00", k)
    assert (sec["status"], k.calls, sec["reason"]) == ("PARTIAL", [], "빠진 거래일 1일")
    _, sec = collect(
        tmp_path, "2026-12-08T08:42:00", good(5)
    )  # 새 대상일에서 함께 채움
    assert (sec["status"], sec["missing_days"]) == ("OK", [])


# ---------------------------------------------------------------- 이상 응답


FUTURE = raw_row(SAT, (1, 1, 1, 1), 0)


@pytest.mark.parametrize(
    "spoil, word",
    [
        (lambda b: b.update(stk_cd="114800"), "응답 종목이 다름"),
        (lambda b: b.pop("stk_cd"), "응답 종목이 다름"),
        (lambda b: b["result_list"].insert(0, FUTURE), "요청한 날보다 뒤 날짜가 섞임"),
        (lambda b: b.update(result_list=[]), "응답에 일봉이 없음"),
        (lambda b: b.update(result_list=None), "응답에 일봉이 없음"),
        (lambda b: b["result_list"][3].update(dt="20261301"), "날짜를 읽을 수 없음"),
        (lambda b: b["result_list"][3].update(dt=20261201), "날짜를 읽을 수 없음"),
        (lambda b: b["result_list"].append("x"), "날짜를 읽을 수 없음"),
    ],
)
def test_wrong_response_is_not_used_at_all(tmp_path, spoil, word):
    b = body(rows_of(bars(4)))
    spoil(b)
    _, sec = collect(tmp_path, "2026-12-05T08:42:00", Kiwoom(b), closes=closes(bars(4)))
    assert (sec["status"], led(tmp_path).days) == ("FAILED", {})
    assert word in sec["reason"] and sec["response"]  # 받은 글자는 남김
    _, sec = collect(tmp_path, "2026-12-05T09:41:00", good())
    assert sec["status"] == "OK"


def test_failed_run_carries_the_previous_ledger(tmp_path):
    _, a = collect(tmp_path, "2026-12-05T08:42:00", good())
    rid, b = collect(tmp_path, "2026-12-08T08:42:00", Kiwoom(REFUSED))
    assert (b["status"], b["ledger"], b["missing_days"]) == (
        "FAILED",
        a["ledger"],
        [MON],
    )
    m = json.loads((tmp_path / EV / "runs" / rid / "manifest.json").read_bytes())
    assert a["ledger"] in {o["sha256"] for o in m["objects"]}


def test_damaged_previous_ledger_stops_and_does_not_restart(tmp_path):
    _, a = collect(tmp_path, "2026-12-06T08:42:00", good())
    p = store.object_path(tmp_path / EV, a["ledger"])
    p.write_bytes(p.read_bytes()[:-3])
    k = good(5)
    _, sec = collect(tmp_path, "2026-12-08T08:42:00", k)
    assert (sec["status"], sec["ledger"], k.calls) == ("FAILED", None, [])
    assert sec["reason"].endswith("개발자 확인 필요")
    assert sec["official_odd"] == []  # 받기 전에 멈춘 회차도 같은 칸을 남긴다
    # 그 뒤 회차도 손상된 이력을 건너뛰어 새로 시작하지 않는다
    _, sec = collect(tmp_path, "2026-12-09T08:42:00", k)
    assert (sec["ledger"], k.calls) == (None, [])


# ---------------------------------------------------------------- 공식 종가 표


@pytest.mark.parametrize(
    "over, close, note",
    [
        ({}, 80400.0, None),
        ({"source": "OTHER"}, 80400.0, "약속과 다른 공식 종가 행 1개를 뺌"),
        ({"basis": "ADJUSTED"}, 80400.0, "약속과 다른 공식 종가 행 1개를 뺌"),
        ({}, 80400.5, "약속과 다른 공식 종가 행 1개를 뺌"),
        ({}, 0.0, "약속과 다른 공식 종가 행 1개를 뺌"),
        ({}, float("inf"), "약속과 다른 공식 종가 행 1개를 뺌"),
    ],
)
def test_only_agreed_official_rows(tmp_path, over, close, note):
    db = make_db(tmp_path / "m.sqlite", {FRI: close}, **over)
    got, why, odd = DP.official_closes(db, FRI)
    assert why == note and (set(got) == ({FRI} if note is None else set()))
    assert odd == (
        [] if note is None else [FRI]
    )  # 뺀 날짜 — 화면이 '아직 없음'이라고 적지 않게


def test_official_table_problem_is_not_a_failure(tmp_path):
    assert DP.official_closes(tmp_path / "none.sqlite", FRI) == (
        {},
        "시장 DB 없음",
        [],
    )
    (tmp_path / "oci.sqlite").write_bytes(b"not a db" * 200)
    _, sec = collect(tmp_path, "2026-12-05T08:42:00", good())
    assert sec["status"] == "OK" and "공식 종가 표를 읽지 못함" in sec["official_note"]


def test_official_rows_after_target_or_before_first_are_not_taken(tmp_path):
    db = make_db(tmp_path / "m.sqlite", {"2026-10-27": 1.0, FRI: 2.0, MON: 3.0})
    assert set(DP.official_closes(db, FRI)[0]) == {FRI}


# ---------------------------------------------------------------- 실제 수집기 · 키움 요청 모양


class World:
    def __init__(self, world):
        self.w = world

    def run(self, at: datetime, client):
        ft = D.FakeTime(at)
        d = D.deps(ft)
        d.price_client = client
        return D.daily.collect_daily(
            root=self.w["root"],
            db_path=self.w["db"],
            calendar_dir=self.w["cal"],
            deps=d,
            site="OCI",
        )


world = D.world


def test_odd_typed_cell_in_one_day_does_not_stop_the_step(tmp_path):
    """한 날의 칸이 이상한 모양이면 그날만 확인 필요 — 다른 날 이력은 그대로 쌓인다."""
    rows = rows_of(bars(4))
    odd = rows[1]["dt"]
    rows[1]["cur_prc"] = ["1"]
    rows[1]["pred_pre_sig"] = {"a": 1}
    _, sec = collect(tmp_path, "2026-12-05T08:42:00", Kiwoom(body(rows)))
    day = f"{odd[:4]}-{odd[4:6]}-{odd[6:]}"
    assert (sec["status"], sec["missing_days"]) == ("PARTIAL", [day])
    got = led(tmp_path)
    assert FRI in got.days and got.days[day][-1].rows[0]["cur_prc"] == ["1"]


def test_bundle_status_and_other_sources_do_not_change(world, tmp_path):
    """가격 근거가 성공하든 실패하든 묶음 상태와 다른 자료 칸은 같다."""
    seen = {}
    at = datetime(2026, 12, 4, 23, 42, tzinfo=timezone.utc)  # 토 08:42 KST
    for name, client in (("good", good()), ("bad", Kiwoom(REFUSED))):
        db = tmp_path / f"{name}.sqlite"
        db.write_bytes(world["db"].read_bytes())  # 앞 실행이 쓴 흐름 표가 섞이지 않게
        w = dict(world, root=tmp_path / name, db=db)
        status, m = World(w).run(at, client)
        price = m["sources"].pop(LG.SECTION)
        assert price["status"] == ("OK" if name == "good" else "FAILED")
        assert set(m["sources"]) >= {"investor_flow", "date_axis"}
        seen[name] = (status, m["status"], json.dumps(m["sources"], sort_keys=True))
    assert seen["good"][:2] == seen["bad"][:2]
    assert seen["good"][2] == seen["bad"][2]


@pytest.mark.parametrize(
    "err", [OSError("디스크"), TypeError("예상 밖"), KeyError("x")]
)
def test_other_sources_failing_does_not_stop_price(world, monkeypatch, err):
    """다른 자료가 어떤 오류로 멈춰도 묶음은 실패로 남고 가격 근거는 따로 받는다(판정 §3 '반대도 같다')."""
    monkeypatch.setattr(
        D.daily_tables,
        "read_db_snapshot",
        lambda p: (_ for _ in ()).throw(err),
    )
    at = datetime(2026, 12, 4, 23, 42, tzinfo=timezone.utc)
    status, m = World(world).run(at, good())
    assert status == "FAILED" and m["sources"][LG.SECTION]["status"] == "OK"
    assert m["integrity_error"].startswith(type(err).__name__)
    f = LG.latest(world["root"], at + timedelta(hours=1))
    assert f.problem == "" and FRI in f.ledger.days


class Resp:
    def __init__(self, body, status=200, text=None):
        self.status_code, self._b = status, body
        self.text = json.dumps(body, ensure_ascii=False) if text is None else text

    def json(self):
        return self._b


TOKEN = {"return_code": 0, "token": "T-1", "expires_dt": "20261206080000"}


def http(*answers):
    sent, left = [], list(answers)

    def post(url, json=None, headers=None, timeout=None):
        sent.append((url, json, headers))
        return left.pop(0)

    return post, sent


def test_kiwoom_request_asks_unadjusted_daily_bars_once():
    b = body(rows_of(bars(4)))
    post, sent = http(Resp(TOKEN), Resp(b))
    c = KiwoomClient("k", "s", http_post=post, now=lambda: kst("2026-12-05T08:42:00"))
    c.issue_token()
    text, got = c.etf_daily_raw("069500", FRI)
    assert got == b and json.loads(text) == b and len(sent) == 2
    url, js, head = sent[1]
    assert url == "https://api.kiwoom.com/api/dostk/chart"
    assert js == {"stk_cd": "069500", "base_dt": "20261204", "upd_stkpc_tp": "0"}
    assert (head["api-id"], head["authorization"]) == ("ka11081", "Bearer T-1")


def test_chart_call_never_issues_a_second_token():
    """발급 직후 만료가 가까워도 일봉 조회 안에서 다시 발급하지 않는다(횟수 밖 호출 금지)."""
    post, sent = http(Resp(dict(TOKEN, expires_dt="20261205084300")), Resp(body([1])))
    c = KiwoomClient("k", "s", http_post=post, now=lambda: kst("2026-12-05T08:42:00"))
    c.issue_token()
    c.etf_daily_raw("069500", FRI)
    assert [u.rsplit("/", 1)[1] for u, *_ in sent] == ["token", "chart"]


@pytest.mark.parametrize(
    "resp",
    [
        Resp({"return_code": 5, "return_msg": "x"}),
        Resp({"return_code": 0}, status=500),
        Resp({"return_msg": "코드 없음"}),
        Resp([1]),
        Resp(None, text="<html>"),
    ],
)
def test_kiwoom_bad_answers_are_errors_without_key_or_token(resp):
    post, _ = http(Resp(TOKEN), resp)
    c = KiwoomClient(
        "KEY-X", "SEC-X", http_post=post, now=lambda: kst("2026-12-05T08:42:00")
    )
    c.issue_token()
    with pytest.raises(KiwoomFlowError) as e:
        c.etf_daily_raw("069500", FRI)
    assert not any(x in str(e.value) for x in ("T-1", "KEY-X", "SEC-X"))


def test_secrets_and_address_never_reach_the_store(tmp_path, monkeypatch):
    monkeypatch.setenv("KIWOOM_APP_KEY", "SECRET-KEY-809")
    monkeypatch.setenv("KIWOOM_APP_SECRET", "SECRET-SEC-809")
    from app import kiwoom_investor_flow as kw

    refuse = {
        "return_code": 3,
        "return_msg": "인증 실패 [8050:등록 안 된 IP 203.0.113.7]",
    }
    monkeypatch.setattr(kw, "_default_post", lambda *a, **k: Resp(refuse))
    _, sec = collect(tmp_path, "2026-12-05T08:42:00", None)
    assert "8050" in sec["reason"] and "(주소 가림)" in sec["reason"]
    for p in (tmp_path / EV).rglob("*"):
        if p.is_file():
            raw = p.read_bytes()
            raw = gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw
            assert b"SECRET-" not in raw and b"203.0" not in raw
