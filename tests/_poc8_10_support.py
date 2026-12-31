"""POC8-10 시험 도구 — 화면이 읽은 후보 자료와 서버가 만든 묶음 한 건(값은 2026-12-24 실제 주 마감 가격)."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from app.weekly_grid_review import check_closes, day_drop, flow, period_days
from app.weekly_grid_review_pack import make, stamp
from app.weekly_grid_review_record import SOURCE_SCREEN
from app.weekly_grid_review_text import (
    kodex_text,
    question,
    range_text,
    row_text,
    source_text,
)

W = ["2026-11-27", "2026-12-04", "2026-12-11", "2026-12-18", "2026-12-24"]
DAYS = period_days(W[0], W[-1])  # 20거래일
MONTH_DAYS = period_days("2026-11-24", W[-1])  # 23거래일
# 그 20일의 실제 저장 종가(2026-12-29 저장 시세)
DAILY = {
    "069500": "76705 81665 83095 84135 86900 82330 81760 83250 82025 83695 "
    "78885 79655 77510 78300 80220 80075 82410 80160 80785 81495",
    "418670": "19825 20105 20250 19820 21000 22440 23220 22425 22880 22160 "
    "21510 21675 21805 22440 22855 22920 24610 24435 24305 24665",
    "487240": "21805 23770 24925 26700 30105 27280 27610 27925 27125 27585 "
    "26000 26100 26160 26615 27430 27395 28005 27315 27910 27750",
    "0207G0": "7075 7430 7315 7380 7970 7150 7255 7565 7540 7710 "
    "7740 8065 8410 8175 8220 8225 8335 8460 8470 8600",
    "476000": "3855 4020 4045 4025 4310 4045 3925 4050 4110 4165 "
    "4015 4155 4420 4370 4395 4535 4700 4600 4500 4360",
    "0132D0": "8620 8655 8700 8750 8750 8590 8635 8500 8635 8770 "
    "8690 8840 8700 8645 8590 8535 8440 8550 8690 8490",
    "315930": "58400 61690 62190 62355 64025 61795 61395 62480 62015 62845 "
    "59420 59970 57910 58100 59370 59660 62315 61225 61575 62575",
}
# 종목코드 · 이름 · 전체 순위 · 1개월 수익률 %
BASE = ("069500", "KODEX 200", 469, 3.6041189931350193)
SOL = ("0207G0", "SOL 우주항공밸류체인", 1, 47.00854700854702)
CYBER = ("418670", "TIGER 글로벌AI사이버보안", 7, 29.001046025104603)
POWER = ("487240", "KODEX AI전력핵심설비", 12, 26.423690205011386)
IPO = ("476000", "UNICORN 포스트IPO액티브", 22, 23.338048090523333)
PLUS = ("315930", "KODEX Top5PlusTR", 430, 3.9624522345904634)
CULTURE = ("0132D0", "KoAct 글로벌K컬처밸류체인액티브", 461, 3.663003663003672)
MEDIAN = 0.03968238064257901  # 오른 종목의 1개월 수익률 가운데값(비율)
FILTERS = {
    "exclude_inverse": True,
    "exclude_leveraged": True,
    "exclude_synthetic": True,
    "exclude_futures": True,
}


def row(x: tuple) -> dict[str, Any]:
    """거래소 종가 = 저장 종가와 같음(첫 주 마감일 앞 사흘은 시험 값 1원)."""
    code, name, rank, ret = x
    daily = [float(v) for v in DAILY[code].split()]
    at = dict(zip(DAYS, daily))
    closes = [at[d] for d in W]
    book = {d: {code: at.get(d, 1.0)} for d in MONTH_DAYS}
    r = {
        "code": code,
        "name": name,
        "rank": rank,
        "ret": ret,
        "closes": closes,
        "flow": flow(W, closes),
        "day_closes": daily,
        "day_drop": day_drop(DAYS, daily),
        "official": check_closes(book, MONTH_DAYS, W, code, closes),
    }
    return r | {"text": row_text(r, W[-1], DAYS)}


MONTH = {"start": "2026-11-24", "end": W[-1]}
KODEX = {
    "error": None,
    "need": 23,
    "ok": 23,
    "ex": [],
    "stuck": [],
    "span": {"first": "2026-10-30", "last": "2026-12-28", "days": 41},
    "received_at": "2026-12-29T01:05:50.026430Z",
}
OFFICIAL = {
    "error": None,
    "last_day": "2026-12-28",
    "received_at": "2026-12-29T01:05:50.026430Z",
    "unread_runs": 0,
}
SETTING = {"gap_pct": "3.00", "levels": 5, "first_weight": "1.00", "entry": "dip"}


PLAN = {"start_day": "2026-12-29", "budget": 1000000, "setting": SETTING}
VIEW_FILE = Path(__file__).parent / "fixtures" / "poc8_10_view.json"


def view(**over: Any) -> dict[str, Any]:
    """화면이 읽은 후보 자료(`GET /weekly/grid-review`) — 화면 시험도 이 응답을 쓴다(`fixtures/poc8_10_view.json`)."""
    high, small = (SOL, CYBER, POWER, IPO), (PLUS, CULTURE, BASE)
    v = {
        "now": "2026-12-29T09:08:45+00:00",
        "read_id": "r0",
        "state": "ok",
        "code": "OK",
        "signal": W[-1],
        "dates": list(W),
        "daily_days": list(DAYS),
        "month": dict(MONTH),
        "days": list(MONTH_DAYS),
        "n_pop": 979,
        # KODEX 200 도 실제로 소폭 범위에 있다
        "ranges": {"high": [x[0] for x in high], "small": [x[0] for x in small]},
        "range_text": {
            r: range_text(r, len(xs), MEDIAN, False)
            for r, xs in (("high", high), ("small", small))
        },
        "base": row(BASE),
        "rows": [row(x) for x in (*high, *small)],
        "official": OFFICIAL | {"text": source_text(OFFICIAL)},
        "kodex": KODEX | {"text": kodex_text(KODEX, MONTH), "plan": PLAN},
    }
    return copy.deepcopy(v | over)


def made(seen: Any = None, **over: Any) -> dict[str, Any]:
    """서버가 만든 묶음 그대로(내가 고른 칸이 아직 없음)."""
    ask: dict[str, Any] = {
        "range_name": "high",
        "codes": ["418670", "487240"],
        "budget": 1000000,
        "setting": SETTING,
        "budget_in_question": False,
    }
    return copy.deepcopy(make(seen or view(), **(ask | over)))


def grid_review(**over: Any) -> dict[str, Any]:
    """화면이 저장할 때 보내는 묶음. `over` = 처음부터 그 값으로 만든 묶음(질문과 확인 표시도 그 값으로)."""
    mine = {
        "pre": {"choice": "418670", "at": "2026-12-29T09:00:00.000Z"},
        "fixed_at": "2026-12-29T09:01:00.000Z",
        "final": {"choice": "418670", "ai_use": "used"},
    }
    g = copy.deepcopy(made() | mine | over)
    if set(over) - set(mine):
        g["question"] = question(g)
        g["stamp"] = stamp(g)
    return g


def payload(g: Any = None, **over: Any) -> dict[str, Any]:
    """저장 요청 — 바깥 칸은 묶음에서 옮긴다."""
    g = grid_review() if g is None else g
    p = {
        "asof": g["signal"],
        "source_screen": SOURCE_SCREEN,
        "filters": FILTERS,
        "candidate_snapshot": [
            {
                "rank": x["rank"],
                "ticker": x["code"],
                "name": x["name"],
                "one_month_return_pct": x["ret"],
            }
            for x in g["picks"]
        ],
        "question_text": g["question"],
        "gpt_answer_text": "비교 요약 …",
        "user_memo": "하락 뒤 하락 전 값을 되찾음",
        "user_verdict": "unrecorded",
        "next_checks": ["12/31 주 마감값"],
        "data_quality_snapshot": {"grid_review": g},
    }
    return p | over
