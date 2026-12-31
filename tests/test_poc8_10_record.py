"""POC8-10 저장 규칙(판정 §3) — 임시 DB · 실제 API 왕복(POST → 목록 · 상세). 라이브 기록 DB 를 열지 않는다."""

from __future__ import annotations

import copy
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Iterator

import pytest
from fastapi.testclient import TestClient

from app import api as api_module
from app import api_decision_sessions, decision_evidence_store
from app import weekly_grid_review_record as RR
from app.weekly_grid_review_pack import MINE, stamp
from tests._poc8_10_support import (
    CYBER,
    FILTERS,
    POWER,
    grid_review,
    made,
    payload,
    row,
    view,
)

URL = "/decision/sessions"


@pytest.fixture
def client(tmp_path, monkeypatch):
    db = tmp_path / "decision_evidence.sqlite"
    monkeypatch.setattr(decision_evidence_store, "DEFAULT_DB_PATH", db)
    monkeypatch.setattr(api_decision_sessions, "DEFAULT_DB_PATH", db, raising=False)
    return TestClient(api_module.app)


def refused(client, p) -> str:
    r = client.post(URL, json=p)
    assert r.status_code in (400, 422), r.text
    assert client.get(URL).json()["records"] == []
    return r.text


# ── 저장 → 목록 → 상세 ─────────────────────────────────────────────


def test_round_trip_keeps_every_value(client):
    g = grid_review()
    rid = client.post(URL, json=payload(g)).json()["id"]
    full = client.get(f"{URL}/{rid}").json()["record"]
    assert full["data_quality_snapshot"] == {"grid_review": g}
    assert full["question_text"] == g["question"]
    assert full["gpt_answer_text"] == "비교 요약 …"
    assert (full["user_verdict"], full["next_checks"]) == (
        "unrecorded",
        ["12/31 주 마감값"],
    )
    one = client.get(URL).json()["records"][0]
    assert one["target_label"] == "TIGER 글로벌AI사이버보안(418670)"
    assert one["source_screen"] == RR.SOURCE_SCREEN


# ── 네 칸은 비워도 저장(Q4 ~ Q6 판정 §2) ───────────────────────────

NONE = {"choice": None, "ai_use": None}


@pytest.mark.parametrize("memo", ["", "  "])
@pytest.mark.parametrize("checks", [[], [""]])
def test_all_four_may_be_blank(client, memo, checks):
    g = grid_review(final=NONE)
    p = payload(g, user_memo=memo, next_checks=checks)
    rid = client.post(URL, json=p).json()["id"]
    full = client.get(f"{URL}/{rid}").json()["record"]
    assert full["data_quality_snapshot"]["grid_review"]["final"] == NONE
    assert (full["user_memo"], full["next_checks"]) == (memo, checks)
    assert full["gpt_answer_text"] == "비교 요약 …"
    one = client.get(URL).json()["records"][0]
    assert one["target_label"] == "선택 안 함"
    assert one["summary"] == "이유 적지 않음", "AI 답이 내 이유처럼 보이지 않는다"


@pytest.mark.parametrize("blank", ["choice", "ai_use", "memo", "next"])
@pytest.mark.parametrize("choice", ["hold", "418670"])
def test_each_one_may_be_blank_alone(client, blank, choice):
    final = {"choice": choice, "ai_use": "read_only"}
    if blank in final:
        final[blank] = None
    p = payload(grid_review(final=final))
    p |= {"memo": {"user_memo": ""}, "next": {"next_checks": []}}.get(blank, {})
    assert client.post(URL, json=p).status_code == 200
    got = client.get(URL).json()["records"][0]
    name = {"hold": "모두 보류", "418670": "TIGER 글로벌AI사이버보안(418670)"}
    want = "선택 안 함" if blank == "choice" else name[choice]
    assert got["target_label"] == want
    memo = "이유 적지 않음" if blank == "memo" else "하락 뒤 하락 전 값을 되찾음"
    assert got["summary"] == memo


def test_blank_memo_of_other_sources_keeps_the_answer_summary(client):
    p = payload(source_screen="market_discovery", user_verdict="hold", user_memo="")
    p["data_quality_snapshot"] = {"n": 1}
    assert client.post(URL, json=p).status_code == 200
    assert client.get(URL).json()["records"][0]["summary"] == "비교 요약 …"


# ── 같은 저장이 두 번 오면 한 건(답을 받지 못해 다시 누른 때) ─────────


def test_the_same_save_twice_is_one_record(client):
    p = payload(grid_review(final=NONE), user_memo="", next_checks=[])
    first = client.post(URL, json=p).json()
    assert client.post(URL, json=p).json() == first
    assert len(client.get(URL).json()["records"]) == 1
    # 하나라도 다르면 다른 기록이다 — 고쳐 보낸 답이나 의견이 조용히 버려지지 않는다
    hold = grid_review(final={"choice": "hold", "ai_use": None})
    others = [
        p | {"claude_answer_text": "다른 답"},
        p | {"gemini_answer_text": "다른 답"},
        p | {"gpt_answer_text": "다른 답"},
        p | {"user_memo": "이유"},
        p | {"next_checks": ["12/30"]},
        payload(hold, user_memo="", next_checks=[]),
    ]
    ids = {first["id"], *(client.post(URL, json=x).json()["id"] for x in others)}
    assert len(ids) == len(client.get(URL).json()["records"]) == 1 + len(others)


def test_the_same_save_at_the_same_time_is_one_record(client):
    p = payload(grid_review())
    with ThreadPoolExecutor(8) as pool:
        got = list(pool.map(lambda _: client.post(URL, json=p).json(), range(16)))
    assert len({x["id"] for x in got}) == 1
    assert len(client.get(URL).json()["records"]) == 1


def test_other_sources_may_save_the_same_text_twice(client):
    p = payload(source_screen="market_discovery", user_verdict="hold")
    p["data_quality_snapshot"] = {"n": 1}
    ids = {client.post(URL, json=p).json()["id"] for _ in range(2)}
    assert len(ids) == len(client.get(URL).json()["records"]) == 2


def test_weekly_decision_tool_does_not_call_it_unrecorded(client):
    """그 도구는 기존 판정 칸만 읽는다 — 직접 고른 '모두 보류'도 '미기록'으로 보이지 않게 어디서 보는지 적는다."""
    from app.weekly_decision import history as H
    from app.weekly_decision import lines as L
    from app.weekly_decision import page as PG

    hold = grid_review(final={"choice": "hold", "ai_use": None})
    client.post(URL, json=payload(hold))
    rec = H.read_sessions(decision_evidence_store.DEFAULT_DB_PATH)["records"][0]
    entry = H.entry_of(rec, "418670")
    cite = H.cite_judge(rec, None, {}, None)
    html = PG._record_html({"record": rec, "entry": entry, "cite_why": cite})
    assert html.count("최종 선택은 「AI 투자 세션」에서 봄") == 2
    assert "미기록" not in html
    old = L.verdict_text("unrecorded", "unrecorded", "today_weekly_review")
    assert old == "사용자 판단 미기록"


def test_one_candidate_and_changed_mind_are_allowed(client):
    g = grid_review(
        picks=[row(POWER)],
        pre={"choice": "hold", "at": "2026-12-29T09:00:00Z"},
        final={"choice": "487240", "ai_use": "used"},
    )
    assert client.post(URL, json=payload(g)).status_code == 200


def test_verdict_defaults_to_unrecorded(client):
    p = payload()
    del p["user_verdict"]
    rid = client.post(URL, json=p).json()["id"]
    got = client.get(f"{URL}/{rid}").json()["record"]
    assert got["user_verdict"] == "unrecorded"


def test_answer_is_required(client):
    refused(client, payload(gpt_answer_text=" "))
    refused(client, payload(grid_review(final=NONE), gpt_answer_text=""))


# ── 서버가 만든 값 — 확인 표시 하나로 그대로인지 본다(형수님 기준 2026-12-30) ──

CHANGED = "질문과 근거가 서버가 만든 것과 다름"


def rich() -> dict[str, Any]:
    """칸이 고루 찬 묶음 — 확인 안 된 날 · 분배락일 · 거래소 종가가 빠지고 다른 날 · 참 · 거짓 · 정확히 1 인 값."""
    seen = view()
    seen["kodex"] |= {
        "ok": 22,
        "stuck": [{"day": "2026-12-22", "why": "가격 근거 없음"}],
        "ex": [{"day": "2026-12-01", "by": "guess"}],
    }
    seen["official"]["unread_runs"] = 1
    cyber = next(r for r in seen["rows"] if r["code"] == "418670")
    cyber["flow"]["after"] = 1.0  # 검증자 r2 F4 의 출발값
    cyber["official"]["none"] = ["2026-12-02"]
    cyber["official"]["week"][4] |= {"state": "differ", "close": 24700.0}
    return made(seen, budget_in_question=True) | {
        k: v for k, v in grid_review().items() if k in MINE
    }


def leaves(o: Any, at: tuple = ()) -> Iterator[tuple]:
    yield at
    if isinstance(o, (dict, list)):
        for k, v in o.items() if isinstance(o, dict) else enumerate(o):
            yield from leaves(v, (*at, k))


def others(v: Any) -> list[Any]:
    """그 칸에 대신 넣어 볼 값 — 파이썬이 같다고 보는 참 · 거짓과 0 · 1 의 바꿔치기도."""
    out: list[Any] = [None, "2026-12-27", 900, True, False, [], {}]
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        out += [v + 1, -v, str(v)]
    if isinstance(v, str):
        out += [f"{v}9", v[:-1]]
    if isinstance(v, list):
        out += [v[:-1], v[::-1], [*v, *v[:1]]]
    if isinstance(v, dict):
        out += [v | {"more": 1}]
    plain = json.dumps(v)
    return [x for x in out if json.dumps(x) != plain]


def put(o: Any, at: tuple, v: Any, drop: bool = False) -> Any:
    out = copy.deepcopy(o)
    x = out
    for k in at[:-1]:
        x = x[k]
    if drop:
        del x[at[-1]]
    else:
        x[at[-1]] = v
    return out


def why(g: Any, good: Any = None) -> Any:
    """저장 검사의 답(None = 저장함). `good` = 바깥 칸을 옮겨 올 묶음."""
    p = payload(good or g)
    return RR.error(
        asof=p["asof"],
        source_screen=p["source_screen"],
        filters=p["filters"],
        candidate_snapshot=p["candidate_snapshot"],
        question_text=p["question_text"],
        user_verdict=p["user_verdict"],
        user_memo=p["user_memo"],
        next_checks=p["next_checks"],
        snapshots={"data_quality_snapshot": {RR.KEY: g}},
    )


def test_any_change_to_a_server_value_is_refused():
    """서버가 보낸 칸은 어느 것이든 바꾸거나 빼거나 더하면 저장하지 않는다(모든 칸 · 칸마다 여러 값)."""
    g = rich()
    assert why(g) is None
    tried = 0
    for at in leaves(g):
        if not at or at[0] in MINE:
            continue
        old: Any = g
        for k in at:
            old = old[k]
        for bad in [*(put(g, at, v) for v in others(old)), put(g, at, None, True)]:
            assert why(bad, g) is not None, (at, old)
            tried += 1
    assert tried > 3000
    assert why(g | {"memo": "묶음 밖의 말"}, g) == CHANGED


@pytest.mark.parametrize(
    "name,change",
    [
        ("F4 숫자 1 을 참으로", lambda g: g["picks"][0]["flow"].update(after=True)),
        ("F5 KODEX 200 순위", lambda g: g["base"].update(rank=900)),
        (
            "F6 확인된 구간의 끝이 일요일",
            lambda g: g["kodex"]["span"].update(last="2026-12-27"),
        ),
        (
            "r1 F3 하루 하락 수치",
            lambda g: g["picks"][0]["day_drop"].update(drop=-43.21),
        ),
    ],
)
def test_values_that_disagree_are_not_saved(client, name, change):
    """검증자 r1 · r2 가 저장해 보인 묶음 — 저장 요청까지 막힌다."""
    g = rich()
    good = payload(g)
    change(g)
    p = good | {"data_quality_snapshot": {"grid_review": g}}
    assert CHANGED in refused(client, p)


def test_question_and_table_are_one_piece(client):
    """질문만, 또는 질문과 바깥 칸을 함께 고쳐도 저장하지 않는다."""
    g = grid_review()
    q = g["question"].replace("−3.42%", "−43.21%")
    assert q != g["question"]
    assert "묶음과 다름" in refused(client, payload(g, question_text=q))
    assert CHANGED in refused(client, payload(g | {"question": q}))


def test_what_the_browser_does_to_numbers_is_not_a_change(client):
    """브라우저를 다녀오면 1.0 이 1 로, -0.0 이 0 으로 바뀐다 — 고친 것이 아니다."""
    g = rich()

    def browser(v: Any) -> Any:
        if isinstance(v, dict):
            return {
                k: browser(x) for k, x in reversed(v.items())
            }  # 칸 차례도 뜻이 없다
        if isinstance(v, list):
            return [browser(x) for x in v]
        return int(v) if isinstance(v, float) and v.is_integer() else v

    sent = browser(g)
    assert type(sent["picks"][0]["flow"]["after"]) is int
    assert client.post(URL, json=payload(sent)).status_code == 200
    assert stamp({"a": -0.0, "b": 2}) == stamp({"b": 2.0, "a": 0})
    assert stamp({"a": 1}) != stamp({"a": True}) != stamp({"a": "1"})


@pytest.mark.parametrize(
    "version", ["poc8_10_review_v2", "poc8_10_review_v1", "x", None]
)
def test_other_versions_are_not_saved(client, version):
    assert "판이 다름" in refused(client, payload(grid_review(version=version)))


# ── 내가 고르고 적은 칸 ─────────────────────────────────────────────


@pytest.mark.parametrize(
    "over,why",
    [
        ({"pre": {"choice": "", "at": "x"}}, "AI 보기 전 선택"),
        (
            {"pre": {"choice": "005930", "at": "2026-12-29T09:00:00Z"}},
            "AI 보기 전 선택",
        ),
        (
            {"pre": {"choice": "418670", "at": "2026-12-29T09:02:00Z"}},
            "선택보다 질문이 먼저",
        ),
        ({"pre": {"choice": "418670", "at": "2026-12-29T09:00:00"}}, "시간대"),
        ({"pre": {"choice": "418670", "at": "어제"}}, "선택 시각을 읽을 수 없음"),
        (
            {"pre": {"choice": "418670", "at": "2026-12-23T14:59:59Z"}},
            "기준일보다 앞섬",
        ),
        ({"pre": None}, "형식"),
        ({"pre": {"choice": "hold"}}, "형식"),
        ({"fixed_at": None}, "선택 시각을 읽을 수 없음"),
        ({"final": {"choice": "005930", "ai_use": None}}, "최종 선택"),
        ({"final": {"choice": "", "ai_use": "used"}}, "최종 선택"),
        ({"final": {"choice": "hold", "ai_use": ""}}, "AI 의견"),
        ({"final": {"ai_use": "used"}}, "형식"),
        ({"final": {"choice": "hold"}}, "형식"),
        ({"final": {"choice": "hold", "ai_use": None, "more": 1}}, "형식"),
        ({"final": None}, "형식"),
    ],
)
def test_my_choices_must_be_known_ones(client, over, why):
    assert why in refused(client, payload(grid_review(**over)))


def test_choice_on_the_base_day_is_allowed(client):
    """12/24 0시(한국 시각)에 고름 — 기준일 당일이다."""
    g = grid_review(pre={"choice": "hold", "at": "2026-12-23T15:00:00Z"})
    assert client.post(URL, json=payload(g)).status_code == 200


def shown(x: dict[str, Any], **over: Any) -> dict[str, Any]:
    one = {"rank": x["rank"], "ticker": x["code"], "name": x["name"]}
    return one | {"one_month_return_pct": x["ret"]} | over


@pytest.mark.parametrize(
    "over,why",
    [
        ({"asof": "2026-12-18"}, "묶음과 다름"),
        ({"question_text": "다른 질문"}, "묶음과 다름"),
        ({"filters": FILTERS | {"exclude_futures": False}}, "묶음과 다름"),
        ({"candidate_snapshot": [shown(row(CYBER))]}, "묶음과 다름"),
        (
            {"candidate_snapshot": [shown(row(CYBER), rank=1), shown(row(POWER))]},
            "묶음과 다름",
        ),
        (
            {
                "candidate_snapshot": [
                    shown(row(CYBER), one_month_return_pct=1.0),
                    shown(row(POWER)),
                ]
            },
            "묶음과 다름",
        ),
        ({"user_verdict": "hold"}, "'미기록'"),
        ({"user_memo": "한 줄\n두 줄"}, "이유는 한 줄로"),
        ({"next_checks": ["하나", "둘"]}, "한 가지"),
        ({"next_checks": ["", ""]}, "한 가지"),
        ({"next_checks": ["한 줄\n두 줄"]}, "한 가지"),
        ({"data_quality_snapshot": None}, "묶음 하나만"),
        ({"data_quality_snapshot": {"grid_review": None}}, "형식"),
        ({"data_quality_snapshot": {"grid_review": 3}}, "형식"),
        ({"market_context_snapshot": {"a": 1}}, "묶음 하나만"),
    ],
)
def test_outer_fields_must_match_bundle(client, over, why):
    assert why in refused(client, payload(**over))


def test_extra_key_beside_bundle_is_refused(client):
    p = payload()
    p["data_quality_snapshot"]["more"] = 1
    assert "묶음 하나만" in refused(client, p)


def test_other_sources_keep_their_rules(client):
    p = payload(source_screen="market_discovery", user_verdict="hold")
    assert "grid_review" in refused(client, p)
    p["data_quality_snapshot"] = {"n": 1}
    p["next_checks"] = []
    assert client.post(URL, json=p).status_code == 200
    one = client.get(URL).json()["records"][0]
    assert (one["target_label"], one["user_verdict"]) == (None, "hold")
    # '미기록'은 여전히 두 출처에서만
    p["user_verdict"] = "unrecorded"
    assert client.post(URL, json=p).status_code == 422


def test_label_never_breaks_the_list():
    for bad in (None, {}, {"grid_review": None}, {"grid_review": {"final": {}}}):
        assert RR.label(RR.SOURCE_SCREEN, bad) == "최종 선택 확인 필요"
    assert RR.label("market_discovery", None) is None


# ── 앞선 판(글을 담지 않던 때)의 기록 다시 열기 ─────────────────────


def older(version: str) -> dict[str, Any]:
    """v2 = 글 · 확인 표시 없음 · v1 = 하루 하락도 없음."""
    g = grid_review(final={"choice": "hold", "ai_use": None})
    g["version"] = version
    del g["stamp"]
    for part in (g["base"], *g["picks"], g["kodex"], g["official"]):
        del part["text"]
    if version.endswith("v1"):
        del g["daily_days"]
        for r in (g["base"], *g["picks"]):
            del r["day_closes"], r["day_drop"]
    return g


def keep(client, g: dict[str, Any]) -> str:
    """지금은 저장할 수 없는 앞선 판 묶음을 기록에 바로 넣는다."""
    rid = client.post(URL, json=payload()).json()["id"]
    with sqlite3.connect(decision_evidence_store.DEFAULT_DB_PATH) as con:
        con.execute(
            "UPDATE ai_session_records SET data_quality_snapshot_json = ?",
            (json.dumps({"grid_review": g}, ensure_ascii=False),),
        )
    return rid


@pytest.mark.parametrize("version", ["poc8_10_review_v1", "poc8_10_review_v2"])
def test_older_records_open_with_their_own_values(client, version):
    g = older(version)
    rid = keep(client, g)
    full = client.get(f"{URL}/{rid}").json()["record"]
    got = full["data_quality_snapshot"]["grid_review"]
    new = grid_review()
    first = version.endswith("v1")
    for mine, now in zip((got["base"], *got["picks"]), (new["base"], *new["picks"])):
        want = now["text"] | ({"day": None, "day_prices": None} if first else {})
        assert mine.pop("text") == want
    assert got["kodex"].pop("text") == new["kodex"]["text"]
    assert got["official"].pop("text") is None
    assert got == g, "저장한 값은 그대로"
    assert client.get(URL).json()["records"][0]["target_label"] == "모두 보류"
    with sqlite3.connect(decision_evidence_store.DEFAULT_DB_PATH) as con:
        kept = con.execute("SELECT data_quality_snapshot_json FROM ai_session_records")
        assert json.loads(kept.fetchone()[0]) == {"grid_review": g}, "기록은 안 바뀜"


def test_first_version_keeps_its_wording(client):
    g = older("poc8_10_review_v1")
    g["base"]["flow"] = dict.fromkeys(g["base"]["flow"]) | {"state": "no_drop"}
    rid = keep(client, g)
    got = client.get(f"{URL}/{rid}").json()["record"]["data_quality_snapshot"]
    assert got["grid_review"]["base"]["text"]["flow"] == ["내린 주 없음"]


@pytest.mark.parametrize(
    "spoil",
    [
        lambda g: g.pop("base"),
        lambda g: g.update(picks=3),
        lambda g: g.update(signal="어제"),
        lambda g: g.update(version=[]),
    ],
)
def test_an_unreadable_older_record_is_returned_as_stored(client, spoil):
    g = older("poc8_10_review_v2")
    spoil(g)
    rid = keep(client, g)
    r = client.get(f"{URL}/{rid}")
    assert r.status_code == 200
    assert r.json()["record"]["data_quality_snapshot"] == {"grid_review": g}
