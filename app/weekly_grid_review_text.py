"""POC8-10 「사팔 검토 후보 고르기」 글 — 표에 적는 글과 AI 질문을 모두 여기서만 만든다(읽기 · 쓰기 0).

화면은 받은 글을 그대로 그리고 복사한다. 숫자는 계산한 값 그대로 받아 표시할 때만 반올림한다.

- `row_text` · `kodex_text` · `source_text` : 종목 · KODEX 200 · 거래소 종가 수집본마다 붙는 글(응답과 묶음에 함께 담김)
- `question` : 묶음 하나의 AI 질문. AI 보기 전 선택 · 보유 · 계좌는 넣지 않고 예산은 켰을 때만 넣는다.
- `fill_old` : 글을 담지 않던 때(v1 · v2) 저장한 기록을 다시 열 때 그 값으로 글을 붙인다(저장한 값은 바꾸지 않음).
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Mapping, Optional, Sequence

from app.market_evidence_text import LATEST_CHECK

KST = timezone(timedelta(hours=9))
UNKNOWN = "확인 불가"
DAY_NOTE = "저장 종가 기준"
ENTRY_TEXT = {"open": "첫날 시가에 바로", "dip": "기준가에서 간격만큼 내리면"}
EX_TEXT = {
    "code": "분배락 확인 · 키움 근거",
    "notice": "분배락 확인 · 공시 근거",
    "manual": "분배락 확인 · 직접 확인",
    "guess": "권리 변동 추정 · 키움 기준가와 수정비율 일치",
    "": "분배락일",
}
AFTER = {
    "full": "하락 전 주 마감값 회복",
    "part": "일부 회복",
    "flat": "기준일에 회복 없음",
}
ASK = (
    "이 주에 제가 고른 후보와 KODEX 200을 아래 근거로 비교해 주세요. 제 사팔 간격과 첫 매수 조건에서 더 확인할 후보 한 종목 또는 "
    "모두 보류를 제안해 주세요. 확인을 이어 갈 이유와 반대 근거를 한 줄씩 쓰고, 결론을 바꿀 가격 자료 한 가지를 적어 주세요. "
    "관측한 가격 흐름과 실제 사팔 성과를 구별해 주세요."
)
TAIL = (
    "",
    "새로 찾은 공개 자료는 위 근거와 섞지 말고 출처와 날짜를 따로 적어 주세요.",
    "",
    "[답 형식 — 답은 AI 의견으로 기록됩니다(투자 권유 아님)]",
    "제안: 종목코드 하나 또는 모두 보류",
    "이어 갈 이유: 한 줄 · 근거 번호",
    "반대 근거: 한 줄 · 근거 번호",
    "결론을 바꿀 가격 자료: 한 가지",
)
DOT = " · "


# ---------------------------------------------------------------- 숫자 · 날짜


def _round(v: Any, unit: str) -> Decimal:
    return Decimal(v).quantize(Decimal(unit), ROUND_HALF_UP)


def pct(v: Optional[float]) -> str:
    """0 이 아닌 값이 0.00 으로 보이면 '0.01% 미만'."""
    if v is None:
        return UNKNOWN
    sign = "+" if v > 0 else "−" if v < 0 else ""
    size = _round(abs(v), "0.01")
    return f"{sign}0.01% 미만" if v and not size else f"{sign}{size}%"


def price(v: Optional[float]) -> str:
    return UNKNOWN if v is None else f"{_round(v, '1'):,}"


def _md(day: str) -> str:
    d = date.fromisoformat(day)
    return f"{d.month}/{d.day}"


def _week(day: str) -> str:
    return f"{_md(day)}({'월화수목금토일'[date.fromisoformat(day).weekday()]})"


def _days(days: Sequence[str]) -> str:
    """줄이지 않고 모두 적는다(빠진 날은 표 · 질문 · 기록에서 모두 확인할 수 있어야 함 · 판정 Q6 §3)."""
    return DOT.join(map(_md, days))


def _plain(text: str) -> str:
    return re.sub(r"\d{4}-\d{2}-\d{2}", lambda m: _week(m[0]), text)


def _trim(v: str) -> str:
    return v.rstrip("0").rstrip(".") if "." in v else v


def _received(at: str) -> str:
    t = datetime.fromisoformat(at.replace("Z", "+00:00")).astimezone(KST)
    return f"{t.month}/{t.day} {t:%H:%M} 받음"


def _lost(head: str, x: Mapping[str, Any]) -> list[str]:
    """확인 불가 — 빈 날을 모두 적고 사유를 붙인다."""
    why = " ".join(t for t in (_days(x["missing"]), x["why"]) if t)
    return [head, why] if why else [head]


# ---------------------------------------------------------------- 범위 이름


def range_text(
    name: str, n: int, median_positive: Optional[float], high_has_negative: bool
) -> dict[str, str]:
    """상위에 0% 이하가 섞인 주는 '많이 오른'이라고 부르지 않는다(「이번 주 선별식 비교」와 같은 규칙)."""
    if name == "small":
        top = median_positive
        most = "중앙값" if top is None else pct(top * 100).replace("+", "")
        title, sub = "소폭 오른 범위", f"0% 초과 ~ {most} 이하 {n}개"
    elif high_has_negative:
        title, sub = "1개월 수익률 상위 범위", f"{n}개"
    else:
        title, sub = "많이 오른 범위", f"1개월 상위 {n}개"
    return {"title": title, "sub": sub, "full": f"{title}({sub})"}


# ---------------------------------------------------------------- 근거 줄


def _flow(f: Mapping[str, Any], end: str, old: bool = False) -> list[str]:
    state = f["state"]
    if state == "no_drop":  # old = v1 기록 — 당시 화면과 질문에 적힌 글 그대로
        return ["내린 주 없음" if old else "주 마감 기준 내린 주 없음"]
    if state == "unknown":
        return _lost("흐름 확인 불가", f)
    head = f"{_md(f['from'])} → {_md(f['to'])} {pct(f['drop'])}"
    if state == "last":
        return [head, "회복을 볼 다음 주 자료 없음"]
    return [head, f"{_md(end)}까지 {pct(f['after'])}", AFTER[state]]


def _day_drop(d: Mapping[str, Any]) -> list[str]:
    if d["state"] == "none":
        return [f"{DAY_NOTE} 내린 날 없음"]
    if d["state"] == "unknown":
        return _lost("하루 하락 확인 불가", d)
    return [f"{_md(d['from'])} → {_md(d['to'])} {pct(d['drop'])} · {DAY_NOTE}"]


def _day_prices(r: Mapping[str, Any], days: Sequence[str]) -> Optional[str]:
    """가장 크게 내린 두 날의 저장 종가 — 다른 화면과 맞춰 볼 수 있게 '자세히'에만."""
    a, b = r["day_drop"]["from"], r["day_drop"]["to"]
    if not a or not b:
        return None
    at = dict(zip(days, r["day_closes"]))
    return f"{r['name']}: {_md(a)} {price(at[a])} → {_md(b)} {price(at[b])}"


def _weeks(closes: Sequence[Optional[float]]) -> list[list[Optional[str]]]:
    """주 마감 가격과 앞 주보다 얼마나 달라졌는지(견줄 값이 없으면 None)."""
    out: list[list[Optional[str]]] = []
    for i, c in enumerate(closes):
        a = closes[i - 1] if i else None
        out.append([price(c), pct((c / a - 1) * 100) if a and c else None])
    return out


def _week_check(o: Optional[Mapping[str, Any]], closes: Sequence[Any]) -> list[str]:
    """다섯 주 마감 날의 저장 시세와 거래소 종가 — 모두 같으면 한 줄, 아니면 날마다 한 줄."""
    if o is None:
        return ["거래소 종가를 읽지 못함"]
    if all(w["state"] == "same" for w in o["week"]):
        return ["다섯 날 모두 같음"]
    text = {
        "none": "거래소 종가 없음",
        "odd": "거래소 종가 형식 확인 필요",
        "unread": "거래소 종가를 읽지 못함",
        "blank": "저장 시세가 비어 대조하지 못함",
        "same": "같음",
    }
    out = []
    for w, mine in zip(o["week"], closes):
        if w["state"] == "differ":
            how = f"다름 — 저장 시세 {price(mine)} · 거래소 {price(w['close'])}"
        else:
            how = text[w["state"]]
        out.append(f"{_md(w['day'])} {how}")
    return out


def _differ(o: Optional[Mapping[str, Any]]) -> Optional[str]:
    """첫 표에 알리는 한 줄 — 까닭은 단정하지 않는다."""
    n = sum(w["state"] == "differ" for w in o["week"]) if o else 0
    return f"주 마감 다섯 날 중 {n}일은 저장 시세와 거래소 종가가 다름" if n else None


def _official(o: Optional[Mapping[str, Any]]) -> list[str]:
    """비교 기간의 거래소 공식 종가 — 있는 날 수와 빠진 날."""
    if o is None:
        return ["거래소 공식 종가를 읽지 못함"]
    part = "" if o["have"] == o["need"] else f"({o['need']}일 중)"
    out = [f"있음: 거래소 공식 종가 {o['have']}일{part}"]
    for key, name in (
        ("none", "종가 없는 날"),
        ("odd", "형식 확인 필요한 날"),
        ("unread", "읽지 못한 날"),
    ):
        if o[key]:
            out.append(f"{name} {_days(o[key])}")
    return out


def row_text(
    r: Mapping[str, Any], end: str, days: Optional[Sequence[str]]
) -> dict[str, Any]:
    """한 종목의 표 글. `days` 가 없으면(v1 기록) 하루 하락을 담지 않던 때다."""
    old = days is None
    drop = r["flow"]["drop"]
    return {
        "ret": pct(r["ret"]),
        "drop": None if drop is None else pct(-drop).replace("+", ""),
        "flow": _flow(r["flow"], end, old),
        "differ": _differ(r["official"]),
        "day": None if old else _day_drop(r["day_drop"]),
        "day_prices": None if days is None else _day_prices(r, days),
        "official": _official(r["official"]),
        "week": _week_check(r["official"], r["closes"]),
        "weeks": _weeks(r["closes"]),
    }


def source_text(o: Mapping[str, Any]) -> Optional[str]:
    """받은 묶음을 읽지 못한 것이 있으면 '있음 · 같음'이 끝까지 본 결과가 아닐 수 있다고 알린다."""
    n = o["unread_runs"]
    if not n:
        return None
    return f"받은 수집 묶음 {n}개를 읽지 못해 빠지거나 바뀐 종가가 있을 수 있음"


def kodex_text(k: Mapping[str, Any], month: Mapping[str, str]) -> dict[str, Any]:
    """KODEX 200 — 비교 기간의 거래일마다 「사팔 모의 점검」이 확인한 상태."""
    if k["error"] is not None:
        head = "원가격 확인 불가"
        return {"ok": False, "head": head, "lines": [k["error"]], "span": None}
    need, ok = k["need"], k["ok"]
    full = need > 0 and need == ok
    tail = "모두" if full else f"중 {ok}일 확인됨"
    span = f"{_md(month['start'])} ~ {_md(month['end'])}"
    out = [f"비교 기간 {span} · {need}거래일 {tail}"]
    why: dict[str, list[str]] = {}  # 이유가 같은 날끼리 한 줄로
    for x in k["stuck"]:
        why.setdefault(x["why"], []).append(x["day"])
    out += [f"{_days(days)} — {_plain(text)}" for text, days in why.items()]
    out += [f"{_md(x['day'])} — {EX_TEXT[x['by']]}" for x in k["ex"]]
    known = None
    if s := k["span"]:
        known = f"「사팔 모의 점검」에서 지금까지 확인된 구간 {_md(s['first'])} ~ {_md(s['last'])}"
        known += f" · {_received(k['received_at'])}" if k["received_at"] else ""
    head = "원가격 확인됨" if full else "가격 확인 필요"
    return {"ok": full, "head": head, "lines": out, "span": known}


# ---------------------------------------------------------------- 질문


def question(g: Mapping[str, Any]) -> str:
    """이 묶음의 AI 질문 원문."""
    s, dates, end = g["setting"], g["dates"], g["signal"]
    a, b = g["month"]["start"], g["month"]["end"]
    span = f"{_md(a)} ~ {_md(b)}"
    budget = f" · 예산 {g['budget']:,}원" if g["budget_in_question"] else ""
    unread = source_text(g["official"])

    def seen(n: int, r: Mapping[str, Any], place: str) -> str:
        closes = " → ".join(f"{_md(d)} {price(c)}" for d, c in zip(dates, r["closes"]))
        return (
            f"[근거 {n}] {r['name']}({r['code']} · {place})"
            f" · 1개월 {pct(r['ret'])}({_md(a)} → {_md(b)}) · 주 마감 {closes}"
            f" · {DOT.join(_flow(r['flow'], end))}"
            f" · 가장 큰 하루 하락: {' — '.join(_day_drop(r['day_drop']))}"
        )

    def week(r: Mapping[str, Any]) -> str:
        days = DOT.join(_week_check(r["official"], r["closes"]))
        return f"다섯 주 마감 날의 저장 시세와 거래소 종가: {days}"

    def ready(n: int, r: Mapping[str, Any]) -> str:
        have = DOT.join(_official(r["official"]) + ([unread] if unread else []))
        return (
            f"[근거 {n}] {r['name']}: 필요한 날짜 {span} · {g['days']}거래일 · {have}"
            f" · {week(r)}"
            " · 없음: 원가격 시가 · 고가 · 저가, 분배락 근거 · 사팔 성과 미확인"
        )

    k = kodex_text(g["kodex"], g["month"])
    # 추정한 날이 있으면 분배락까지 확인했다고 쓰지 않는다
    guess = any(x["by"] == "guess" for x in g["kodex"].get("ex") or [])
    what = "정규장 시가 · 고가 · 저가 · 종가" + ("" if guess else "와 분배락")
    picks = g["picks"]
    n = len(picks)
    return "\n".join(
        [
            LATEST_CHECK,
            "",
            f"[사팔 검토 후보 · 기준 {_week(end)} 장 마감 · {g['range_title']}"
            " · 인버스 · 레버리지 · 합성 · 선물 제외]",
            "",
            ASK,
            "",
            f"[내 사팔 조건] 매매 간격 {s['gap_pct']}%(더 살 때와 팔 때 모두) · 최대 보유 {s['levels']}회차"
            f" · 첫 매수 크기 {_trim(s['first_weight'])}배 · 첫 매수는 {ENTRY_TEXT[s['entry']]}{budget}",
            "",
            "[주 마감 가격 참고 — 저장 시세의 주 마감 다섯 값 · 분배락이 조정될 수 있는 값"
            " · 주중 가격 도달과 매수 · 매도 여부는 확인 불가]",
            f"[하루 하락 참고 — 같은 저장 시세의 {_md(dates[0])} ~ {_md(end)} 종가로 이웃한 두 거래일을 견준 값"
            " · 장중 움직임과 사팔 손익은 확인 불가]",
            seen(1, g["base"], "비교 기준"),
            *(seen(i + 2, r, f"전체 {r['rank']}위") for i, r in enumerate(picks)),
            "",
            "[사팔 가격 근거 — 준비 상태일 뿐 전략에 맞는지와는 다름]",
            f"[근거 {n + 2}] KODEX 200: {k['head']}({what}) · {DOT.join(k['lines'])}"
            f" · {week(g['base'])}",
            *(ready(n + 3 + i, r) for i, r in enumerate(picks)),
            *TAIL,
        ]
    )


# ---------------------------------------------------------------- 앞선 판 기록


def fill_old(g: Mapping[str, Any]) -> dict[str, Any]:
    """v1(하루 하락 없음) · v2(글 없음) 기록의 묶음에 표 글을 붙인 사본 — 저장한 값으로만 만든다."""
    end, days = g["signal"], g.get("daily_days")
    kodex = {"ex": [], "stuck": [], "span": None, "received_at": None} | g["kodex"]
    return {
        **g,
        "base": g["base"] | {"text": row_text(g["base"], end, days)},
        "picks": [r | {"text": row_text(r, end, days)} for r in g["picks"]],
        "kodex": g["kodex"] | {"text": kodex_text(kodex, g["month"])},
        "official": g["official"] | {"text": source_text(g["official"])},
    }
