"""POC8-09 가격 근거 상태 — 정상 · 기다림 · 확인 필요(직접 확인 가능 · 보류) · 받기 실패(PLAN §7).

판정은 가격판(`basis`)이 이미 끝냈다. 여기서는 마지막 마감일이 왜 그 상태인지와 날짜별 근거를 화면에 줄 칸으로만 옮긴다.
시작할 수 있는지는 `view._forward` 가 정한다(이 모듈의 '예상 시각'은 판정에 쓰지 않음).
"""

from __future__ import annotations

import logging
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Optional

from app.grid_compare import basis as BS
from app.grid_compare import crosscheck as CC
from app.grid_price import arrival as AR
from app.grid_price import judge as J
from app.grid_price import settle as ST
from app.supply_fx_oil_store import FLOW_PULL_LOG_SOURCE

logger = logging.getLogger(__name__)

GOOD, WAITING, REVIEW, HELD, FAILED = "ok", "waiting", "review", "hold", "failed"
MARKET_DB = Path("state/market/market_data.sqlite")
ROWS_MAX = 20  # 상세 표에 늘 보이는 최근 거래일 수(그 앞의 걸린 날은 모두 함께 보임)


def _parse(text: object) -> Optional[datetime]:
    if not isinstance(text, str):
        return None
    try:
        t = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo is not None else t.replace(tzinfo=timezone.utc)


def last_pull(root: Path) -> Optional[dict[str, Any]]:
    """이 기기의 마지막 OCI 가져오기 — 전체 갱신 · 수급 보충 기록(시장 DB · 읽기만)과 가격 근거 보충 결과 중 늦은 쪽."""
    from app.pc_prevday_fill import PRICE, read_prevday

    tries: list[dict[str, Any]] = []
    db = root / MARKET_DB
    if db.is_file():
        try:
            uri = db.resolve().as_uri() + "?mode=ro"
            with closing(sqlite3.connect(uri, uri=True)) as con:
                row = con.execute(
                    "SELECT created_at, fail_count, error_summary FROM market_refresh_log "
                    "WHERE source=? AND attempted_count>0 "
                    "ORDER BY created_at DESC, rowid DESC LIMIT 1",
                    (FLOW_PULL_LOG_SOURCE,),
                ).fetchone()
        except sqlite3.Error:
            row = None
        if row and (at := _parse(row[0])):
            tries.append({"at": at, "ok": not row[1], "reason": row[2]})
    prev = read_prevday() or {}
    item = (prev.get("items") or {}).get(PRICE) or {}
    at = _parse(prev.get("finished_at"))
    if item.get("pulled") and at is not None:
        bad = item.get("status") == "failed"
        tries.append({"at": at, "ok": not bad, "reason": item.get("reason")})
    return max(tries, key=lambda x: x["at"]) if tries else None


def _officials(c: J.Claim) -> list[int]:
    """받은 거래소 공식 종가 — 서로 다른 값을 모두(받은 순서). 마지막 값 하나로 줄이면 충돌이 가려진다."""
    return list(dict.fromkeys(close for close, _ in c.official))


def _rights(board: BS.Board, day: str) -> list[tuple[str, bool]]:
    """분배락 여부가 서로 반대라 보류한 날 — 맞선 출처와 각각이 말하는 분배락 여부(그런 날이 아니면 빈 목록)."""
    c, led = board.oci.claim(day), board.oci.found.ledger
    told = "notice" if led is not None and day in led.notices else "oci"
    if (kept := board.fixed_ex.get(day)) is not None:
        other = told if c.must_ex is (not kept) else "manual"
        return [(other, not kept), ("fixed", kept)]
    why = board.days[day].why
    if why == ST.TWO_SAID:  # 직접 확인 기록끼리 반대 — 키움 · 공시가 말하는 것도 함께
        both = [("manual", True), ("manual", False)]
        return both + ([(told, c.must_ex)] if c.must_ex is not None else [])
    if why not in (ST.ODD_MANUAL, ST.ODD_KEPT):
        return []
    # 정상 = 아님 · 분배락(추정 포함) · 공시 · 앞서 확인한 분배락 = 분배락일
    said = bool(c.must_ex)
    return [(told, said), ("manual", not said)]


def _clash(board: BS.Board, day: str) -> bool:
    """키움 값이 없는데도 보류된 날(직접 확인 ↔ 공식 종가 · 공시 · 고정 원천) — 이력을 못 읽어 모두 보류한 때는 아님."""
    return not board.oci.problem and board.days[day].status == BS.HOLD


Told = Optional[
    dict[str, Any]
]  # 저장하기 전에 이미 정해져 있는 분배락 여부와 그것을 말하는 근거


def savable(
    board: BS.Board, rows: Mapping[str, tuple[Any, ...]], got_day: Optional[str]
) -> tuple[dict[str, Told], dict[str, str]]:
    """(저장 칸에 넣어도 되는 날 → 저장 전에 알릴 분배락 여부, 저장해도 풀리지 않아 빼는 날 → 까닭).

    `got_day` = 저장 기록에 남을 받은 날(KST). 저장하면 어떻게 되는지는 `crosscheck.opens` 가 판정과 같은 규칙으로 답한다.

    - `differs` 이미 있는 근거(받은 키움 원가격 · 거래소 공식 종가 · 직접 확인 기록 · POC8-03 키움 응답) 하나와라도 다르거나
      네 값이 비었거나 서로 맞지 않음
    - `late` 직접 확인 값만 쓰게 될 날인데 그 뒤 분배락일이 지난 다음에 받은 값(조정값일 수 있어 저장해도 보류)
    - `locked` 값은 같은데 분배락 여부를 어느 쪽으로 저장해도 다른 근거와 반대"""
    good: dict[str, Told] = {}
    unfit: dict[str, str] = {}
    for d, v in rows.items():
        c, m = board.oci.claim(d), board.manual.get(d)
        told = set(m.values if m else ()) | board.kept.get(d, set())
        same = not c.differs(v) and set(_officials(c)) <= {v[3]} and told <= {tuple(v)}
        if None in v or not same or not J.bar_ok(v):  # type: ignore[arg-type]
            unfit[d] = "differs"
            continue
        late = got_day is not None and any(d < x <= got_day for x in board.ex_seen)
        ways = CC.opens(board, d, v, late)  # type: ignore[arg-type]
        if not ways:
            again = late and CC.opens(board, d, v, False)  # type: ignore[arg-type]
            unfit[d] = "late" if again else "locked"
        elif len(ways) == 1:
            ((ex, who),) = ways.items()
            good[d] = {"ex": ex, "source": who}
        else:
            good[d] = None
    return good, unfit


def _values(board: BS.Board, day: str) -> list[dict[str, Any]]:
    """보류한 날의 서로 다른 값과 출처(`ex` = 분배락 여부가 서로 반대일 때 그 출처가 말하는 것)."""
    c = board.oci.claim(day)
    m = board.manual.get(day)
    out: list[dict[str, Any]] = [
        {"source": "oci", "at": at.isoformat(), "ohlc": list(v)}
        for v, at in (*c.values, *c.partial)  # 읽지 못한 칸 = None
    ]
    out += [
        {"source": "manual", "at": None, "ohlc": list(v)}
        for v in (m.values if m else ())
    ]
    # 앞서 보관한 고정 원천(봉인 · POC8-03 키움 응답)과 다른 날
    out += [
        {"source": "fixed", "at": None, "ohlc": list(v)}
        for v in sorted(board.fixed.get(day, ()))
    ]
    for name, ex in _rights(board, day):
        mine = [x for x in out if x["source"] == name and "ex" not in x]
        if not mine:
            mine = [{"source": name, "at": None}]
            out += mine
        mine[0]["ex"] = ex
    first = {close: at for close, at in reversed(c.official)}  # 그 값을 처음 받은 시각
    for close in _officials(c):
        at = first[close].isoformat()
        out.append({"source": "official", "at": at, "close": close})
    return out


def _gap(board: BS.Board, day: str) -> Optional[dict[str, Any]]:
    """직전 종가와 키움 기준가가 다른 날의 두 숫자와 그날 종가(이어지는 날 · 값이 없는 날 = None)."""
    c = board.oci.claim(day)
    if c.base is None or c.ohlc is None or c.prev_close in (None, c.base):
        return None
    return {
        "prev_day": max(d for d in board.oci.claims if d < day),
        "prev_close": c.prev_close,
        "base": c.base,
        "close": c.ohlc[3],
    }


def _note(board: BS.Board, day: str) -> str:
    """그날의 이유에 딸린 숫자 한 줄. 보류한 날은 키움 쪽 충돌 · 보관 원천과의 대조만(출처끼리 다른 값은 `values` 에 있음).

    키움의 분배락 표시가 다른 출처와 반대라 보류한 날은 키움이 보낸 표시를 그대로 적는다."""
    c = board.oci.claim(day)
    if board.days[day].status == BS.HOLD:
        if note := board.notes.get(day) or (c.note if c.kind == J.CONFLICT else ""):
            return note
        marks = J.mark_note([x for x in c.rows if J.marked(x)])
        shown = marks and ("oci", True) in _rights(board, day)
        return f"키움 분배락 표시 · {marks}" if shown else ""
    return " · ".join(x for x in (c.note, *c.unsure, c.change) if x)


def _official_lost(board: BS.Board, day: str) -> bool:
    """공식 종가 칸이 빈 까닭이 '아직 없음'이 아니라 OCI 가 읽지 못했거나 약속과 달라 뺀 것인가(마지막 수집본의 기록)."""
    sec = board.oci.found.section or {}
    if day > str(sec.get("target_day") or ""):
        return False
    odd = sec.get("official_odd") or []
    return day in odd if odd else bool(sec.get("official_note"))


def _row(board: BS.Board, day: str, told_ex: Told = None) -> dict[str, Any]:
    x, c = board.days[day], board.oci.claim(day)
    m = board.manual.get(day)
    mine = m.values[0] if m and len(m.values) == 1 else None
    # 보류한 날도 받은 키움 값이 하나면 그 값을 보인다(공식 종가와 달라 보류한 날의 '다름' 표시 · 읽지 못한 칸 = None)
    got = [v for v, _ in (*c.values, *c.partial)]
    ohlc = x.ohlc or c.ohlc or (got[0] if len(got) == 1 else None) or mine
    official = _officials(c)
    # 보이는 종가 전부와 견준다 — 하나라도 다르면 '같음'이 아니다
    told = _values(board, day)
    closes = {v["ohlc"][3] for v in told if "ohlc" in v} - {None}
    if x.status in (BS.OK, BS.EX) and x.source == BS.SRC_OCI:
        src = "both" if mine is not None else "oci"
    elif x.status in (BS.OK, BS.EX):
        src = "manual"
    elif got or mine is None:
        # 왔지만 한 칸도 읽지 못한 날도 '아직 없음'이 아님
        src = "oci" if got or c.kind == J.REVIEW else "none"
    else:
        src = "manual"
    return {
        "day": day,
        "status": x.status,
        "ohlc": list(ohlc) if ohlc else None,
        "source": src,
        "why": x.why if x.status in (BS.HOLD, BS.NEED) else "",
        "by": x.by,
        "note": _note(board, day),
        "rights": told_ex,
        # 이력을 읽지 못한 동안은 받았는지 모른다(None ≠ 아직 없음)
        "official": None if board.oci.problem and day >= ST.LG.FROM else official,
        "official_lost": not official and _official_lost(board, day),
        "official_same": (
            len(closes | set(official)) == 1 if closes and official else None
        ),
        "values": told if x.status == BS.HOLD else [],
    }


def _known(board: BS.Board, span: list[str]) -> dict[str, dict[str, Any]]:
    """받은 키움 원가격 · 공식 종가(날짜별) — 이전 고정 가격 방식의 저장 칸에서 다른 값을 미리 알리는 데만 쓴다."""
    out = {}
    for d in span:
        c = board.oci.claim(d)
        got = [list(v) for v, _ in (*c.values, *c.partial)]
        if got or c.official:
            out[d] = {"ohlc": got, "closes": _officials(c)}
    return out


def _missing(board: BS.Board, day: str, now: datetime, root: Path) -> dict[str, Any]:
    """그날 가격이 아직 없음 — 기다림인지 받기 실패인지와 이유(받은 묶음 · 가져오기 기록에 있는 사실만).

    가져오기는 됐는데 새 수집본이 없던 것은 그날의 다음 수집(09:40)이 남아 있는 동안 기다림이다."""
    found = board.oci.found
    due = AR.first_usual(day)
    out: dict[str, Any] = {
        "state": WAITING,
        "expected_at": (due if now < due else AR.usual_after(now)).isoformat(),
        "due": now >= due,
        "reason": "",
        "reason_from": None,
    }
    target = (found.section or {}).get("target_day")
    if isinstance(target, str) and target >= day:
        return out | {
            "state": FAILED,
            "reason": AR.lack_reason(found, day),
            "reason_from": "oci",
        }
    pull = last_pull(root)
    if now >= due and pull is not None and pull["at"] >= due:
        if not pull["ok"]:
            why = pull["reason"] or "가져오기 실패"
            return out | {"state": FAILED, "reason": why, "reason_from": "pull"}
        why = AR.lack_reason(found, day)
        state = FAILED if pull["at"] >= AR.last_usual(day) else WAITING
        return out | {"state": state, "reason": why, "reason_from": "bundle"}
    return out


def build(
    root: Path,
    now: datetime,
    board: BS.Board,
    base_day: Optional[str],
    unfit: Mapping[str, str],
    have_rows: Mapping[str, Told],
    rows_error: bool = False,
) -> dict[str, Any]:
    """화면의 가격 근거 칸. `have_rows` = 저장 칸에 넣을 수 있는 날(→ 저장 전에 알릴 분배락 여부) · `unfit` = 저장해도 풀리지
    않아 뺀 날과 까닭 · `rows_error` = 이 기기의 시세를 읽지 못함(행이 없는 것과 다름)."""
    oci = board.oci
    # 10/29 앞 날은 고정 원천 — 다른 출처와 값이 달라 보류한 날만 함께 보인다
    span = [d for d in board.order if d >= BS.EV_FROM or d in board.fixed]
    good = [d for d in span if board.days[d].status in (BS.OK, BS.EX)]
    stuck = [d for d in span if board.days[d].status not in (BS.OK, BS.EX)]
    recent = set(span[-ROWS_MAX:])
    out: dict[str, Any] = {
        "state": None,
        "day": base_day,
        "source": None,
        "why": "",
        "by": "",
        "note": "",
        "change": "",
        "unsure": [],
        "rights": None,
        "by_price": False,
        "gap": _gap(board, base_day) if base_day else None,
        "values": [],
        "expected_at": None,
        "due": False,
        "reason": "",
        "reason_from": None,
        "fix": oci.found.fix,
        "last_ok": good[-1] if good else None,
        "save": "none",
        "rows_error": rows_error,
        "differs": sorted(d for d, why in unfit.items() if why == "differs"),
        "late": sorted(d for d, why in unfit.items() if why == "late"),
        "locked": sorted(d for d, why in unfit.items() if why == "locked"),
        "past": [
            {"day": d, "status": board.days[d].status, "why": board.days[d].why}
            for d in stuck
            if d != base_day and (oci.claim(d).kind != J.NONE or _clash(board, d))
        ],
        "evidence": {
            "id": oci.found.ledger.sha if oci.found.ledger else None,
            "made_at": oci.found.published_at,
            "received_at": oci.found.received_at,
        },
        "rows": [
            _row(board, d, have_rows.get(d))
            for d in reversed(span)
            if d in recent or d in set(stuck)
        ],
        "known": _known(board, span),
    }
    x = board.days.get(base_day) if base_day else None
    if x is None or base_day is None:
        return out
    c = oci.claim(base_day)
    out |= {"rights": have_rows.get(base_day), "by_price": x.why in ST.BY_PRICE}
    if rows_error:
        out["save"] = "unread"
    elif base_day in have_rows:
        out["save"] = "ready"
    elif base_day in unfit:
        out["save"] = unfit[base_day]
    if oci.problem:
        return out | {
            "state": FAILED,
            "reason": oci.problem,
            "reason_from": "broken",
            "expected_at": AR.usual_after(now).isoformat(),
            "save": "none",
        }
    if x.status in (BS.OK, BS.EX):
        return out | {
            "state": GOOD,
            "source": _row(board, base_day)["source"],
            "why": x.why,
            "by": x.by,
            "note": c.note if x.status == BS.EX else "",
            "save": "none",
        }
    if x.status == BS.HOLD:
        return out | {
            "state": HELD,
            "why": x.why,
            "note": _note(board, base_day),
            "values": _values(board, base_day),
            "save": "none",
        }
    m = board.manual.get(base_day)
    if c.kind == J.REVIEW or (m is not None and m.values):
        what = {"why": x.why, "note": c.note, "change": c.change}
        what["unsure"] = list(c.unsure)
        return out | {"state": REVIEW} | what
    return out | _missing(board, base_day, now, root)
