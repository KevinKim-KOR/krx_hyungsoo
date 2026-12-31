"""POC8-10 한 묶음과 질문 — 서버 한 곳에서만 만든다(형수님 기준 2026-12-30 · 판정 §3 · PLAN §4).

질문 글의 기대값 = `fixtures/poc8_10_question_cases.json`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from app import weekly_grid_review_pack as PK
from app import weekly_grid_review_text as TX
from app.grid_compare.settings import SettingError
from app.market_evidence_text import LATEST_CHECK
from tests._poc8_10_support import (
    DAYS,
    SETTING,
    VIEW_FILE,
    W,
    grid_review,
    made,
    view,
)

FILE = Path(__file__).parent / "fixtures" / "poc8_10_question_cases.json"
CASES = json.loads(FILE.read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_question_text(case):
    want = [LATEST_CHECK, "", *case["question"]]
    assert TX.question(case["pack"]).split("\n") == want


def test_question_says_what_the_table_says():
    """표와 질문이 같은 글에서 나온다 — 종목마다 흐름 · 하루 하락 · 거래소 종가."""
    g = made()
    for r in (g["base"], *g["picks"]):
        t = r["text"]
        assert " · ".join(t["flow"]) in g["question"]
        assert "가장 큰 하루 하락: " + " — ".join(t["day"]) in g["question"]
    for r in g["picks"]:
        assert " · ".join(r["text"]["official"]) in g["question"]
    # KODEX 200 도 — 표에 '다름'이라고 보이면 질문에도 어느 날 얼마인지 있다(반박 검토 2026-12-30)
    for r in (g["base"], *g["picks"]):
        week = "다섯 주 마감 날의 저장 시세와 거래소 종가: " + " · ".join(
            r["text"]["week"]
        )
        assert week in g["question"]
    assert g["question"].count("다섯 주 마감 날의 저장 시세와 거래소 종가: ") == 3
    k = g["kodex"]["text"]
    assert k["head"] in g["question"] and " · ".join(k["lines"]) in g["question"]


def test_budget_only_when_asked_and_nothing_personal():
    assert "예산" not in made()["question"]
    assert " · 예산 1,000,000원" in made(budget_in_question=True)["question"]
    for word in ("보유 수량", "평단", "계좌", "보다 큼", "보다 작음", "모의 설정"):
        assert word not in made()["question"]
    # AI 보기 전 선택은 묶음을 만들 때 받지도 않는다
    assert set(PK.MINE).isdisjoint(made())


def test_screen_tests_use_this_very_response():
    """화면 시험이 보는 응답 = 지금 서버가 만드는 응답(다르면 `view()` 로 파일을 다시 쓴다)."""
    assert json.loads(VIEW_FILE.read_text(encoding="utf-8")) == view()


# ── 묶음 ────────────────────────────────────────────────────────────


def test_pack_copies_the_seen_values():
    seen = view()
    g = made(seen, codes=["487240", "418670"], budget="1,000,000", setting=SETTING)
    for k in ("signal", "dates", "daily_days", "month", "n_pop", "base", "official"):
        assert g[k] == seen[k]
    assert [p["code"] for p in g["picks"]] == ["487240", "418670"], "고른 차례"
    rows = {r["code"]: r for r in seen["rows"]}
    assert g["picks"] == [rows["487240"], rows["418670"]]
    assert "plan" not in g["kodex"]
    assert g["kodex"] | {"plan": seen["kodex"]["plan"]} == seen["kodex"]
    assert (g["days"], g["budget"], g["setting"]) == (23, 1000000, SETTING)
    assert g["range_title"] == "많이 오른 범위(1개월 상위 4개)"
    assert g["stamp"] == PK.stamp(g) == PK.stamp(g | {"pre": 1, "final": 2})


def test_pack_of_the_small_range_says_so():
    g = made(codes=["315930"], range_name="small")
    assert (g["range"], g["range_title"]) == (
        "small",
        view()["range_text"]["small"]["full"],
    )
    assert (
        g["range_title"].startswith("소폭 오른 범위(")
        and g["range_title"] in g["question"]
    )


def test_setting_is_written_the_server_way():
    loose = {"gap_pct": "3", "levels": "5", "first_weight": "1", "entry": "dip"}
    assert made(setting=loose) == made()


@pytest.mark.parametrize(
    "over,why",
    [
        ({"codes": []}, "한 종목 또는 두 종목"),
        ({"codes": ["418670", "487240", "069500"]}, "한 종목 또는 두 종목"),
        ({"codes": ["418670", "418670"]}, "한 종목 또는 두 종목"),
        ({"codes": ["069500"], "range_name": "small"}, "지금 범위에 없습니다"),
        ({"codes": ["418670"], "range_name": "small"}, "지금 범위에 없습니다"),
        ({"codes": ["005930"]}, "지금 범위에 없습니다"),
        ({"range_name": "all"}, "지금 범위에 없습니다"),
    ],
)
def test_only_candidates_of_the_chosen_range(over, why):
    with pytest.raises(PK.PackError, match=why):
        made(**over)


@pytest.mark.parametrize(
    "over",
    [
        {"budget": 0},
        {"budget": None},
        {"budget": True},
        {"budget": 10_000_000_001},
        {"setting": SETTING | {"gap_pct": "0"}},
        {"setting": SETTING | {"levels": 11}},
        {"setting": SETTING | {"entry": ""}},
        {"setting": {}},
    ],
)
def test_conditions_are_checked_once_here(over):
    with pytest.raises(SettingError):
        made(**over)


# ── 표 글 ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "v,text",
    [
        (3.3086138, "+3.31%"),
        (-4.18437, "−4.18%"),
        (0, "0.00%"),
        (0.004, "+0.01% 미만"),
        (-0.004, "−0.01% 미만"),
        (None, "확인 불가"),
    ],
)
def test_pct(v, text):
    assert TX.pct(v) == text


@pytest.mark.parametrize(
    "args,text",
    [
        (("high", 30, 0.0397, False), ("많이 오른 범위", "1개월 상위 30개")),
        (("high", 30, 0.0397, True), ("1개월 수익률 상위 범위", "30개")),
        (
            ("small", 427, 0.03968, False),
            ("소폭 오른 범위", "0% 초과 ~ 3.97% 이하 427개"),
        ),
        (("small", 3, None, False), ("소폭 오른 범위", "0% 초과 ~ 중앙값 이하 3개")),
        (
            ("small", 3, 0.00001, False),
            ("소폭 오른 범위", "0% 초과 ~ 0.01% 미만 이하 3개"),
        ),
    ],
)
def test_range_text(args, text):
    title, sub = text
    want = {"title": title, "sub": sub, "full": f"{title}({sub})"}
    assert TX.range_text(*args) == want


def texts(**over: Any) -> dict[str, Any]:
    return TX.row_text(made()["picks"][0] | over, W[-1], DAYS)


def lost(days: list[str], **more: Any) -> dict[str, Any]:
    none = dict.fromkeys(("from", "to", "drop"))
    return {"state": "unknown", **none, "missing": days, "why": "저장 종가 없음"} | more


def test_every_missing_day_is_written():
    """빠진 날을 줄여 적지 않는다(검증자 r1 F2)."""
    six = [f"2026-12-0{d}" for d in (1, 2, 3, 7, 8, 9)]
    want = "12/1 · 12/2 · 12/3 · 12/7 · 12/8 · 12/9"
    t = texts(day_drop=lost(six), flow=lost(six[:1], after=None))
    assert t["day"] == ["하루 하락 확인 불가", f"{want} 저장 종가 없음"]
    assert t["day_prices"] is None
    assert t["flow"] == ["흐름 확인 불가", "12/1 저장 종가 없음"]
    o = {"need": 23, "have": 14, "none": six, "odd": ["2026-12-02"], "week": []}
    o["unread"] = ["2026-12-03", "2026-12-04"]
    assert texts(official=o)["official"] == [
        "있음: 거래소 공식 종가 14일(23일 중)",
        f"종가 없는 날 {want}",
        "형식 확인 필요한 날 12/2",
        "읽지 못한 날 12/3 · 12/4",
    ]


def test_official_closes_day_by_day():
    """237370 의 실제 값(저장 시세는 분배락이 조정된 값)."""
    closes = [15050.0, 15085.0, 15179.0, 15195.0, None]
    real = [15090.0, None, None, 15195.0, 15485.0]
    kinds = ["differ", "none", "odd", "same", "blank"]
    week = [{"day": d, "state": s, "close": c} for d, s, c in zip(W, kinds, real)]
    o = made()["picks"][0]["official"] | {"week": week}
    t = texts(official=o, closes=closes)
    assert t["week"] == [
        "11/27 다름 — 저장 시세 15,050 · 거래소 15,090",
        "12/4 거래소 종가 없음",
        "12/11 거래소 종가 형식 확인 필요",
        "12/18 같음",
        "12/24 저장 시세가 비어 대조하지 못함",
    ]
    assert t["differ"] == "주 마감 다섯 날 중 1일은 저장 시세와 거래소 종가가 다름"
    assert t["weeks"][0] == ["15,050", None]
    assert t["weeks"][1] == ["15,085", "+0.23%"]
    assert t["weeks"][4] == ["확인 불가", None]
    zero = texts(closes=[15050.0, 0.0, 15179.0, 15195.0, 15485.0])["weeks"]
    assert [x[1] for x in zero[:4]] == [None, None, None, "+0.11%"], "0원은 견주지 않음"
    none = texts(official=None)
    assert none["official"] == ["거래소 공식 종가를 읽지 못함"]
    assert (none["week"], none["differ"]) == (["거래소 종가를 읽지 못함"], None)


def test_kodex_says_every_day():
    g = made()
    many = [
        {"day": f"2026-12-0{d}", "why": "2026-12-04 값이 다름" if d == 4 else "없음"}
        for d in (1, 2, 3, 4, 7)
    ]
    ex = [{"day": "2026-12-08", "by": "notice"}, {"day": "2026-12-09", "by": "guess"}]
    k = g["kodex"] | {"ok": 18, "stuck": many, "ex": ex, "span": None}
    t = TX.kodex_text(k, g["month"])
    assert (t["ok"], t["head"], t["span"]) == (False, "가격 확인 필요", None)
    assert t["lines"] == [
        "비교 기간 11/24 ~ 12/24 · 23거래일 중 18일 확인됨",
        "12/1 · 12/2 · 12/3 · 12/7 — 없음",
        "12/4 — 12/4(금) 값이 다름",
        "12/8 — 분배락 확인 · 공시 근거",
        "12/9 — 권리 변동 추정 · 키움 기준가와 수정비율 일치",
    ]
    assert TX.kodex_text(k | {"need": 0, "ok": 0}, g["month"])["ok"] is False
    down = TX.kodex_text({"error": "읽지 못함"}, g["month"])
    assert down == {
        "ok": False,
        "head": "원가격 확인 불가",
        "lines": ["읽지 못함"],
        "span": None,
    }


def test_unread_bundles_are_told_for_every_candidate():
    assert TX.source_text({"unread_runs": 0}) is None
    off = grid_review()["official"] | {"unread_runs": 2}
    q = grid_review(official=off)["question"]
    assert q.count("받은 수집 묶음 2개를 읽지 못해") == 2
