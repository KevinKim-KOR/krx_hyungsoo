"""POC8-10 「사팔 검토 후보 고르기」 — 주 마감 흐름 · 거래소 종가 대조 · KODEX 200 가격 근거(설계 V1 §3 · PLAN 판정 §1 · §2).

읽기만 한다(새 외부 조회 · 새 순위 · 새 점수 없음).

- 후보 · 순위 · 1개월 수익률 · 다섯 주 마감값 = 「이번 주 선별식 비교」가 이미 계산한 한 판(`selection_compare_job`).
- 흐름 = 가장 크게 내린 인접 두 주와 기준일까지의 회복. 회복은 등락률이 아니라 하락 전 주 마감값을 되찾았는지로 정한다.
- 하루 하락 = 첫 주 마감일 ~ 기준일의 저장 종가로 이웃한 두 거래일을 견준 것(판정 Q6). 순위 · 통과 신호로 쓰지 않는다.
- 거래소 공식 종가 = OCI 아침 수집본(PC 사본). 저장 시세의 주 마감값과 견주기만 하고 값을 섞어 계산하지 않는다.
- KODEX 200 가격 근거 = 「사팔 모의 점검」과 같은 가격판. 이번 비교 기간의 거래일마다 그 판의 상태를 옮긴다.
"""

from __future__ import annotations

import logging
import math
from datetime import datetime
from fractions import Fraction
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional, Sequence

from app import trading_day_once as TD
from app.candidate_compare.texts import WEEK_GAP_TEXT
from app.ml_evidence import store
from app.weekly_grid_review_text import (
    kodex_text,
    range_text,
    row_text,
    source_text,
)

logger = logging.getLogger(__name__)

BASE = "069500"  # 비교 기준 KODEX 200
WEEKS = 5
KRX_TABLE = "krx_etf_close"
KRX_ROW = ("KRX_OPEN_API", "UNADJUSTED_TRADED_PRICE")  # 출처 · 가격 기준
USABLE = ("OK", "PARTIAL", "SKIPPED_NO_NEW")

# 흐름 상태(판정 §2 표)
NO_DROP, LAST, FULL, PART, FLAT, UNKNOWN = (
    "no_drop",  # 내린 주 없음
    "last",  # 가장 크게 내린 주가 마지막 주 — 회복을 볼 다음 주 자료 없음
    "full",  # 하락 전 주 마감값 회복
    "part",  # 일부 회복
    "flat",  # 기준일에 회복 없음
    "unknown",  # 필요한 주가 빠짐
)
DROP, NO_DAY = "drop", "none"  # 하루 하락 상태 — 있음 · 내린 날 없음(그 밖은 UNKNOWN)
MIXED_GAP = "종가가 없거나 마감 뒤에 저장된 값이 아님"  # 빈 날마다 사유가 다름
DAY_GAP_TEXT = {
    "no_price": "저장 종가 없음",
    "intraday_close": "장중에 저장된 값",
    "unknown_close": "저장 시각을 알 수 없는 값",
    "mixed": MIXED_GAP,
}
# 종가 대조 상태 — 없음 · 형식이 다름 · 못 읽음 · 저장 시세 쪽이 빔을 구분한다
SAME, DIFFER, NONE, ODD, UNREAD, BLANK = (
    "same",
    "differ",
    "none",
    "odd",
    "unread",
    "blank",
)


# ---------------------------------------------------------------- 흐름


def _price(v: object) -> Optional[Fraction]:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return Fraction(str(v)) if v > 0 else None


def flow(
    dates: Sequence[str], closes: Sequence[Any], gap: Optional[str] = None
) -> dict[str, Any]:
    """가장 크게 내린 인접 두 주(폭이 정확히 같으면 앞선 구간)와 그 뒤 기준일까지. 등락률은 % · 반올림하지 않음."""
    out: dict[str, Any] = {
        "state": UNKNOWN,
        "from": None,
        "to": None,
        "drop": None,
        "after": None,
        "missing": [],
        "why": "",
    }
    if len(dates) != WEEKS or len(closes) != WEEKS:
        return out | {"why": WEEK_GAP_TEXT["weekly_unavailable"]}
    px = [_price(c) for c in closes]
    if None in px:
        lost = [d for d, p in zip(dates, px) if p is None]
        text = WEEK_GAP_TEXT | {"mixed": MIXED_GAP}
        why = text.get(gap or "no_price", text["no_price"])
        return out | {"missing": lost, "why": why}
    best: Optional[tuple[Fraction, int]] = None
    for i in range(WEEKS - 1):
        fall = (px[i] - px[i + 1]) / px[i]  # type: ignore[operator]
        if fall > 0 and (best is None or fall > best[0]):
            best = (fall, i)
    if best is None:
        return out | {"state": NO_DROP}
    fall, i = best
    out |= {"from": dates[i], "to": dates[i + 1], "drop": float(-fall * 100)}
    if i + 1 == WEEKS - 1:
        return out | {"state": LAST}
    before, low, end = px[i], px[i + 1], px[-1]
    state = FULL if end >= before else PART if end > low else FLAT  # type: ignore[operator]
    return out | {"state": state, "after": float((end / low - 1) * 100)}  # type: ignore[operator]


def day_drop(
    days: Sequence[str], closes: Sequence[Any], gap: Optional[str] = None
) -> dict[str, Any]:
    """가장 크게 내린 하루 — 이웃한 두 거래일의 저장 종가(폭이 정확히 같으면 앞선 날). 등락률은 % · 반올림하지 않음.

    `days` 는 빠짐없는 거래일이어야 한다. 종가가 빈 날이 하나라도 있으면 확인 불가(그날을 건너뛴 변화를 세지 않음).
    """
    out: dict[str, Any] = {
        "state": UNKNOWN,
        "from": None,
        "to": None,
        "drop": None,
        "missing": [],
        "why": "",
    }
    px = [_price(c) for c in closes]
    if len(days) < 2 or len(px) != len(days):
        return out | {"why": "하루 하락을 볼 거래일을 정하지 못함"}
    if None in px:
        lost = [d for d, p in zip(days, px) if p is None]
        why = DAY_GAP_TEXT.get(gap or "no_price", DAY_GAP_TEXT["no_price"])
        return out | {"missing": lost, "why": why}
    best: Optional[tuple[Fraction, int]] = None
    for i in range(len(days) - 1):
        fall = (px[i] - px[i + 1]) / px[i]  # type: ignore[operator]
        if fall > 0 and (best is None or fall > best[0]):
            best = (fall, i)
    if best is None:
        return out | {"state": NO_DAY}
    fall, i = best
    return out | {
        "state": DROP,
        "from": days[i],
        "to": days[i + 1],
        "drop": float(-fall * 100),
    }


# ---------------------------------------------------------------- 기간 · 거래소 종가


def period_days(start: str, end: str) -> list[str]:
    """비교 기간의 거래일(양 끝 포함 · 공통 거래일 계약)."""
    return TD.between(start, end, TD.once())


def _received(v: object) -> Optional[str]:
    """받은 시각 — 읽을 수 없으면 모름(표시만 하는 값이라 이 때문에 기록이 막히지 않게 여기서 거른다)."""
    try:
        store.parse_iso(v)
    except ValueError:
        return None
    return v  # type: ignore[return-value]


def _day_rows(rows: Any) -> dict[str, Optional[float]]:
    """수집본의 하루치 → 종목코드별 종가(형식 · 출처 · 가격 기준이 약속과 다르거나 값이 둘이면 None).

    한 줄이 짧으면 그 종목만 None · 어느 종목인지도 모르는 줄이면 예외(그날을 읽지 못함)."""
    out: dict[str, Optional[float]] = {}
    for r in rows:
        code, close, src, basis = (*r, *(None,) * 4)[:4]
        if not isinstance(code, str):
            raise ValueError("종목코드를 알 수 없는 줄")
        ok = _price(close) is not None and (src, basis) == KRX_ROW
        value = float(close) if ok else None
        out[code] = value if out.get(code, value) == value else None
    return out


def _book(manifest: Mapping[str, Any]) -> Optional[dict[str, Any]]:
    """묶음이 담은 날짜별 거래소 종가의 위치 — 없으면 빈 것 · 모양이 다르면 None(그 묶음을 읽지 못함)."""
    try:
        table = (manifest.get("sources") or {}).get(KRX_TABLE) or {}
        book = table.get("map") or {}
    except AttributeError:
        return None
    return book if isinstance(book, dict) else None


def official(root: Path, days: Iterable[str]) -> dict[str, Any]:
    """OCI 수집본의 거래소 공식 종가 — 날짜마다 그 날짜를 담은 가장 새 묶음의 값.

    `days` = 날짜 → 종목별 종가 · None = 그날 자료를 읽지 못함 · 없는 날짜 = 받은 묶음에 없음.
    `unread_runs` = 읽지 못한 묶음 중 이 날짜들의 값을 바꿀 수 있던 수(쓴 묶음보다 새것 · 빠진 날이 있으면 전부)."""
    ev = root / store.EVIDENCE_ROOT
    runs, problems = store.list_runs(ev)
    runs = [
        r
        for r in runs
        if r.manifest["kind"] == "DAILY_COLLECTION" and r.manifest["status"] in USABLE
    ]
    runs.sort(
        key=lambda r: (store.parse_iso(r.manifest["published_at"]), r.run_id),
        reverse=True,
    )
    want, got, refs = set(days), {}, {}
    last_day, oldest = None, ""
    broken = [p.split(":")[0] for p in problems]  # 읽지 못한 묶음 번호
    for r in runs:
        book = _book(r.manifest)
        if book is None:
            broken.append(r.run_id)
            continue
        last_day = max([*book, *([last_day] if last_day else [])], default=None)
        for d in want & set(book) - set(refs):
            refs[d], oldest = book[d], r.run_id
    lines: dict[str, Optional[dict[str, Any]]] = {}
    for d, ref in refs.items():
        try:
            sha = ref["obj"]
            if sha not in lines:
                lines[sha] = {x["key"]: x["rows"] for x in store.read_jsonl_gz(ev, sha)}
            rows = lines[sha][d]  # type: ignore[index]
            if store.sha256_bytes(store.canonical(rows)) != ref["h"]:
                raise ValueError("수집본의 하루치 해시가 다름")
            got[d] = _day_rows(rows)
        except Exception:  # noqa: BLE001 — 그 날짜만 '읽지 못함'(다른 날짜는 그대로)
            logger.exception("grid review: official close of %s unreadable", d)
            got[d] = None
    receipt = runs[0].receipt if runs else None
    received = receipt.get("copied_at_pc") if isinstance(receipt, dict) else None
    since = oldest if want <= set(refs) else ""
    unread = sum(b > since for b in broken)
    return {
        "days": got,
        "last_day": last_day,
        "received_at": _received(received),
        "unread_runs": unread,
    }


def week_state(mine: Any, close: Any) -> str:
    """주 마감 한 날 — 거래소 종가가 있을 때 저장 시세와의 대조 결과."""
    a, b = _price(mine), _price(close)
    return BLANK if a is None else SAME if a == b else DIFFER


def check_closes(
    book: Mapping[str, Any],
    days: Sequence[str],
    dates: Sequence[str],
    code: str,
    closes: Sequence[Any],
) -> dict[str, Any]:
    """한 종목의 거래소 종가 — 기간 거래일마다 있는지 세고, 주 마감 다섯 날은 저장 시세와 견준다."""

    def at(d: str) -> tuple[str, Optional[float]]:
        if d not in book:
            return NONE, None
        if book[d] is None:
            return UNREAD, None
        if code not in book[d]:
            return NONE, None
        v = book[d][code]
        return (ODD, None) if v is None else (SAME, v)

    out: dict[str, Any] = {"need": len(days), "have": 0, NONE: [], ODD: [], UNREAD: []}
    for d in days:
        kind, _ = at(d)
        if kind == SAME:
            out["have"] += 1
        else:
            out[kind].append(d)
    week = []
    for d, c in zip(dates, closes):
        kind, v = at(d)
        if kind == SAME:
            kind = week_state(c, v)
        week.append({"day": d, "state": kind, "close": v})
    return out | {"week": week}


# ---------------------------------------------------------------- KODEX 200 가격 근거


def kodex_status(
    root: Path, now: datetime, bundle: bool, days: Sequence[str]
) -> dict[str, Any]:
    """「사팔 모의 점검」의 같은 가격판에서 비교 기간의 거래일마다 상태 · 지금까지 확인된 구간 · 최근 모의 설정."""
    from app.grid_compare import basis as BS
    from app.grid_compare import view as V

    try:
        ctx = V.Context.load(root, now)
        st = V.state(ctx, bundle)
    except Exception as e:  # noqa: BLE001 — 이 칸에만 사유(후보 목록은 그대로)
        logger.exception("grid review: grid state failed")
        return {
            "error": f"「사팔 모의 점검」의 가격 상태를 읽지 못함({type(e).__name__})"
        }
    ok, ex, stuck = 0, [], []
    for d in days:
        x = ctx.board.days.get(d)
        if x is not None and x.status in (BS.OK, BS.EX):
            ok += 1
            if x.status == BS.EX:
                # 무엇으로 정한 분배락인지(코드 · 공시 · 직접 · 추정)도 그대로 옮긴다
                ex.append({"day": d, "by": x.by})
        else:
            why = "" if x is None else x.why
            stuck.append({"day": d, "why": why or "가격 근거 없음"})
    span = st["segments"][0] if st["segments"] else None
    plans = sorted(st["plans"], key=lambda p: p["confirmed_at"])
    return {
        "error": None,
        "need": len(days),
        "ok": ok,
        "ex": ex,
        "stuck": stuck,
        "span": span and {k: span[k] for k in ("first", "last", "days")},
        "received_at": _received(st["price"]["evidence"]["received_at"]),
        "plan": plans
        and {k: plans[-1][k] for k in ("start_day", "budget", "setting")}
        or None,
    }


# ---------------------------------------------------------------- 응답


def _row(
    x: Mapping[str, Any], review: Mapping[str, Any], days: Sequence[str], book: Any
) -> dict[str, Any]:
    dates = review["dates"]
    row = {
        **{k: x[k] for k in ("code", "name", "rank", "ret", "closes", "day_closes")},
        "flow": flow(dates, x["closes"], x["week_gap"]),
        "day_drop": day_drop(review["days"], x["day_closes"], x["day_gap"]),
        "official": (
            None
            if book is None
            else check_closes(book, days, dates, x["code"], x["closes"])
        ),
    }
    return row | {"text": row_text(row, dates[-1], review["days"])}


def _stop(code: str, text: str, detail: Optional[str] = None) -> dict[str, Any]:
    return {"state": "blocked", "code": code, "text": text, "detail": detail}


def build(
    status: Mapping[str, Any],
    cur: Optional[Mapping[str, Any]],
    root: Path,
    now: datetime,
    bundle: bool,
) -> dict[str, Any]:
    """`status` = 「이번 주 선별식 비교」 응답(막힌 사유를 그대로 씀) · `cur` = 그 응답을 만든 계산 결과."""
    cmp_ = status["compare"]
    if cmp_["state"] != "ok" or cur is None:
        return {k: cmp_.get(k) for k in ("state", "code", "text", "detail")}
    review, month = cur["review"], cur.get("month") or {}
    if review["base"] is None:
        return _stop(
            "NO_BASE", "비교 기준인 KODEX 200의 이번 주 값이 없어 비교하지 않았습니다"
        )
    if not month.get("start") or month.get("end") != cur["signal"]:
        return _stop("NO_PERIOD", "1개월 비교 기간을 정하지 못해 비교하지 않았습니다")
    days = period_days(month["start"], month["end"])
    if days[:1] != [month["start"]]:  # 거래일 파일에 없는 날의 시세로 시작한 기간
        return _stop("NO_PERIOD", "1개월 비교 기간을 정하지 못해 비교하지 않았습니다")
    try:
        off = official(root, {*days, *review["dates"]})
        why = None
    except Exception as e:  # noqa: BLE001 — 대조 칸에만 사유
        logger.exception("grid review: official closes failed")
        off, why = None, f"거래소 종가 수집본을 읽지 못함({type(e).__name__})"
    book = off and off["days"]
    ranges = cur["ranges"]
    period = {"start": month["start"], "end": month["end"]}
    source = {
        "error": why,
        "last_day": off and off["last_day"],
        "received_at": off and off["received_at"],
        "unread_runs": off["unread_runs"] if off else 0,
    }
    kodex = kodex_status(root, now, bundle, days)
    return {
        "state": "ok",
        "code": "OK",
        "signal": cur["signal"],
        "dates": review["dates"],
        "daily_days": review["days"],
        "month": period,
        "days": days,
        "n_pop": cur["n_pop"],
        "ranges": {r: ranges[r]["codes"] for r in ranges},
        "range_text": {
            r: range_text(
                r,
                len(ranges[r]["codes"]),
                cur["median_positive"],
                cur["high_has_negative"],
            )
            for r in ranges
        },
        "base": _row(review["base"], review, days, book),
        "rows": [_row(x, review, days, book) for x in review["rows"]],
        "official": source | {"text": source_text(source)},
        "kodex": kodex | {"text": kodex_text(kodex, period)},
    }
