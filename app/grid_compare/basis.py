"""POC8-08 가격판 — 원가격 일봉과 연속 구간(설계 §4 · PLAN §4-1 ~ §4-3).

읽는 곳 한 곳. 시세 DB 는 계산에 읽지 않는다(분배락 조정값 · 과거 행을 덮어씀).

- ~ 2026-09-21: POC8-03 공식 보고 `daily.json` · `distribution.json`(고정 해시 · 거래소 봉인 = 키움 대조)
- 2026-09-22 ~ 10-28: POC8-03 키움 원가격 응답(고정 해시) · §4-3 일곱 검사를 통과한 날만(판정 Q1)
- 2026-10-29 ~: 키움 원가격(OCI) 근거 이력(POC8-09 · `app/grid_price`) + POC7-17 가격 근거 기록(직접 확인)
  + POC7-16 분배락 확인 범위. 이력이 없으면 직접 확인 기록만으로 본다(기록에 적힌 값 그대로)

같은 날짜에 출처가 둘 이상이고 네 값 중 하나라도 다르면 그날은 보류다(어느 한쪽을 고르지 않음).
보류된 날을 건너뛰어 잇지 않는다. 분배락일은 평가일이 아니고, 다음 구간의 기준일(J)로만 쓴다.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from app.grid_compare import crosscheck as CC
from app.grid_compare.schedule import Schedule, Unconfirmed
from app.grid_price import settle as ST
from app.grid_paper.prices import coverage
from app.grid_paper.records import load_evidence
from app.range_paper.availability import KST, parse_time
from app.range_paper.inputs import RecordError, read_basis

VERSION = "poc8_08_board_v1"
KW_CHECK = "poc8_08_kiwoom_check_v1"
P3_DIR = Path("state/ml/research/poc8_03/report_20261214T125917Z_0791ffc0")
P3_DAILY = (
    "daily.json",
    "6597fe6881e8b6d7c963379142714df0a10148fa26244ff8210e9b3e47237028",
)
P3_DIST = (
    "distribution.json",
    "a000658efbd940e3bb8e3f324a081a6662ef25e50b813f5e35c34ab14d1f96bc",
)
KW_FILE = Path(
    "state/ml/research/poc8_03/fetch_20261213T142343Z_9ac5d3d4/kiwoom_raw.jsonl"
)
KW_SHA = "eb3f85ba7f6100e77a3dfa0b2fb08df08874aacff21097581278120a592aebee"
KW_FROM, KW_THROUGH = "2026-09-22", "2026-10-28"
P3_THROUGH = "2026-09-21"
EV_FROM = "2026-10-29"  # 가격 근거 기록을 쓰기 시작하는 날(§4-3 ⑦ 경계)
MAX_BYTES = 8 * 1024 * 1024
TICKER = "069500"

# 날 상태
OK, EX, HOLD, NEED = "ok", "ex", "hold", "need"
SRC_P3, SRC_KW, SRC_EV = "봉인 대조", "키움 원가격", "가격 근거 기록"
SRC_OCI = ST.SRC_OCI  # POC8-09 — OCI 가 아침마다 받은 키움 원가격 근거 이력
SRC_DAILY = (SRC_EV, SRC_OCI)  # 앞으로 모의 기준 · 평가에 쓰는 두 출처
SRC_RANGE = "분배락 확인 범위"  # 출처 목록의 분배락 확인 기간 칸 이름
SRC_TEXT = {
    SRC_P3: "거래소 봉인 · 키움 대조 원가격",
    SRC_KW: "키움 원가격 · 기준가 연속 확인 · 이 구간 거래소 OHLC 교차대조 없음",
    SRC_EV: "가격 근거 기록(받은 값 그대로)",
    SRC_OCI: "키움 원가격(OCI) · 마감 다음 날 아침 받음",
}
_SIGN = {"1": 1, "2": 1, "3": 0, "4": -1, "5": -1}


class BoardError(RecordError):
    """가격판 원천을 믿을 수 없음 — 그 원천 범위 전체를 쓰지 않는다."""


@dataclass(frozen=True)
class Day:
    day: str
    status: str  # ok · ex(분배락일 · 기준일로만) · hold · need(가격 근거 필요)
    ohlc: Optional[tuple[int, int, int, int]]
    source: str
    why: str = ""
    by: str = (
        ""  # 10/29 이후 분배락일을 무엇으로 정했나(code · notice · manual · guess)
    )


@dataclass(frozen=True)
class Segment:
    base_day: str  # J
    base_close: int
    first: str
    last: str
    days: int
    sources: tuple[str, ...]


@dataclass
class Board:
    days: dict[str, Day]
    order: list[str]
    sources: list[dict[str, Any]]
    kiwoom: dict[str, Any]
    unread: list[tuple[str, str]] = field(default_factory=list)
    board_id: str = ""
    ev_of: dict[str, dict[str, Any]] = field(
        default_factory=dict
    )  # 날짜 → 그 값을 담은 근거 기록
    oci: ST.OciPrices = field(default_factory=ST.OciPrices)  # 화면 상태 · 상세용
    manual: dict[str, ST.Manual] = field(default_factory=dict)
    fixed: dict[str, set[tuple[int, int, int, int]]] = field(
        default_factory=dict
    )  # 출처 충돌로 보류한 날의 고정 원천(봉인 · POC8-03 키움 응답) 값 — 화면에 두 값을 함께 보이려고
    kept: dict[str, set[Optional[tuple[int, int, int, int]]]] = field(
        default_factory=dict
    )  # POC8-03 키움 응답의 날짜별 네 값(읽지 못한 행 = None)
    kept_ex: dict[str, set[bool]] = field(
        default_factory=dict
    )  # 같은 응답이 말하는 분배락 여부(말이 없는 날은 없음 · 행끼리 반대면 둘 다)
    fixed_ex: dict[str, bool] = field(
        default_factory=dict
    )  # 고정 원천과 분배락 여부가 반대라 보류한 날 → 고정 원천이 말하는 분배락 여부
    notes: dict[str, str] = field(default_factory=dict)  # 그 밖의 대조 숫자(화면용)
    checks: list[tuple[str, str, Sequence[str]]] = field(
        default_factory=list
    )  # 직접 확인 기록의 분배락 확인(시작, 끝, 분배락일)
    ex_seen: set[str] = field(default_factory=set)  # 분배락이라고 말한 근거가 있는 날
    saved: dict[str, list[tuple[Optional[int], datetime]]] = field(
        default_factory=dict
    )  # 직접 확인 기록이 말한 종가와 저장한 시각(못 읽은 값 = None)

    def ex_days(self) -> list[str]:
        """판의 분배락일(날짜 순) — 기록 근거 · 계획 평가가 같은 목록을 쓴다."""
        return [d for d in self.order if self.days[d].status == EX]

    def segments(self) -> list[Segment]:
        out: list[Segment] = []
        run: list[str] = []

        def close(run: list[str]) -> None:
            if not run:
                return
            i = self.order.index(run[0])
            j = self.days[self.order[i - 1]] if i else None
            if j is None or j.status not in (OK, EX) or j.ohlc is None:
                if j is not None and run[0] < EV_FROM:
                    return  # 봉인 · 키움 대조 구간은 앞날과의 연결이 근거의 일부 — 끊기면 쓰지 않는다
                # 판의 첫 날이거나 (10/29 이후) 앞날이 확인 필요 · 보류 → 이 구간의 첫 날은 기준일로만 쓰고 다음 날부터
                # 평가한다(확인 안 된 날을 건너뛰지 않음 · 10/29 확인 대기가 그 뒤 구간까지 막지 않게 · POC8-09)
                j = self.days[run[0]]
                run = run[1:]
                if not run or j.ohlc is None:
                    return
            srcs = tuple(dict.fromkeys(self.days[d].source for d in run))
            out.append(Segment(j.day, j.ohlc[3], run[0], run[-1], len(run), srcs))

        for d in self.order:
            st = self.days[d].status
            if st == OK:
                run.append(d)
            else:
                close(run)
                run = []
        close(run)
        return out

    def window(self, first: str, last: str) -> tuple[Optional[Segment], str]:
        """첫 평가일 ~ 끝 거래일이 한 연속 구간 안이면 (그 구간, ''), 아니면 (None, 사유)."""
        if first not in self.days or last not in self.days or first > last:
            return None, "고른 날짜가 거래일 목록에 없거나 순서가 맞지 않음"
        for s in self.segments():
            if s.first <= first and last <= s.last:
                return s, ""
        bad = [
            self.days[d]
            for d in self.order
            if first <= d <= last and self.days[d].status != OK
        ]
        if bad:
            b = bad[0]
            return None, f"{b.day} {b.why or '평가할 수 없는 날'}"
        return None, "기준일 종가를 확인할 수 없음"

    def bars(
        self, first: str, last: str
    ) -> list[tuple[str, tuple[int, int, int, int]]]:
        return [
            (d, self.days[d].ohlc)  # type: ignore[misc]
            for d in self.order
            if first <= d <= last
        ]

    def base_of(self, first: str) -> Day:
        return self.days[self.order[self.order.index(first) - 1]]


def _regular(path: Path) -> bytes:
    """링크 · 보통 파일 아님 · 크기 초과면 거절하고 바이트를 돌려준다."""
    st = os.lstat(path)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        raise BoardError(f"{path.name} 가 보통 파일이 아님")
    if st.st_size > MAX_BYTES:
        raise BoardError(f"{path.name} 크기가 상한을 넘음")
    return path.read_bytes()


def _sealed(root: Path, rel: Path, sha: str) -> bytes:
    raw = _regular(root / rel)
    if hashlib.sha256(raw).hexdigest() != sha:
        raise BoardError(f"{rel.name} 고정 해시가 다름")
    return raw


def _pos_int(v: object) -> Optional[int]:
    if isinstance(v, bool) or not isinstance(v, int) or v <= 0:
        return None
    return v


def _bar_ok(o: int, h: int, lo: int, c: int) -> bool:
    return lo <= min(o, c) and max(o, c) <= h


def _iso(dt: str) -> Optional[str]:
    if len(dt) != 8 or not dt.isdigit():
        return None
    try:
        return date(int(dt[:4]), int(dt[4:6]), int(dt[6:])).isoformat()
    except ValueError:
        return None


def _p3(root: Path) -> tuple[dict[str, Day], list[dict[str, Any]]]:
    daily = json.loads(_sealed(root, P3_DIR / P3_DAILY[0], P3_DAILY[1]))
    dist = json.loads(_sealed(root, P3_DIR / P3_DIST[0], P3_DIST[1]))["dates"]
    if set(daily) != set(dist):
        raise BoardError("봉인 보고 두 파일의 날짜가 다름")
    out: dict[str, Day] = {}
    for d in sorted(daily):
        v, x = daily[d], dist[d]
        vals = v.get("krx") if isinstance(v, dict) else None
        ohlc = (
            tuple(_pos_int(n) for n in vals)
            if isinstance(vals, list) and len(vals) == 4
            else None
        )
        if (
            ohlc is None
            or None in ohlc
            or v.get("krx_valid") is not True
            or v.get("status") != "일치"
            or not _bar_ok(*ohlc)  # type: ignore[arg-type]
        ):
            out[d] = Day(d, HOLD, None, SRC_P3, "봉인 대조가 일치하지 않음")
            continue
        st = x.get("status") if isinstance(x, dict) else None
        if st == "없음 확인":
            out[d] = Day(d, OK, ohlc, SRC_P3)  # type: ignore[arg-type]
        elif st == "교차대조 확인":
            out[d] = Day(d, EX, ohlc, SRC_P3, "분배락일")  # type: ignore[arg-type]
        else:
            out[d] = Day(d, HOLD, None, SRC_P3, "분배락 확인 안 됨")
    src = [
        {"name": SRC_P3, "path": str(P3_DIR / n), "sha256": h, "rows": len(daily)}
        for n, h in (P3_DAILY, P3_DIST)
    ]
    return out, src


def kiwoom_rows(raw: bytes) -> dict[str, list[dict[str, Any]]]:
    """§4-3 ① — 일봉 · 069500 · 원주가 옵션 0 · HTTP 200 · 반환 0 · 응답 종목 069500 인 응답의 행만."""
    rows: dict[str, list[dict[str, Any]]] = {}
    for line in raw.decode("utf-8").splitlines():
        try:
            d = json.loads(line)
        except ValueError as e:
            raise BoardError("키움 응답 줄을 읽을 수 없음") from e
        if not isinstance(d, dict) or d.get("api_id") != "ka11081":
            continue
        p = d.get("params")
        if (
            not isinstance(p, dict)
            or p.get("stk_cd") != TICKER
            or p.get("upd_stkpc_tp") != "0"
        ):
            continue
        if d.get("http_status") != 200 or d.get("return_code") not in (0, "0"):
            continue
        try:
            body = json.loads(d["body"]) if isinstance(d.get("body"), str) else None
        except ValueError:
            body = None
        if not isinstance(body, dict) or body.get("stk_cd") != TICKER:
            continue
        if body.get("return_code") not in (0, "0"):
            continue
        for r in body.get("result_list") or []:
            if isinstance(r, dict) and isinstance(r.get("dt"), str):
                rows.setdefault(r["dt"], []).append(r)
    return rows


def _num(v: object) -> Optional[int]:
    if not isinstance(v, str):
        return None
    s = v.strip()
    body = s[1:] if s[:1] in "+-" else s
    if not body.isdigit():
        return None
    return int(s)


def _kw_row(
    r: dict[str, Any],
) -> tuple[Optional[tuple[int, int, int, int]], Optional[int], str]:
    """(원가격 네 값, 부호 있는 전일 대비, 걸린 이유)."""
    vals = [_num(r.get(k)) for k in ("open_pric", "high_pric", "low_pric", "cur_prc")]
    if any(v is None for v in vals):
        return None, None, "가격을 읽을 수 없음"
    o, h, lo, c = (abs(v) for v in vals)  # type: ignore[arg-type]
    if min(o, h, lo, c) <= 0 or not _bar_ok(o, h, lo, c):
        return None, None, "시가 · 고가 · 저가 · 종가가 서로 맞지 않음"
    pp, sig = _num(r.get("pred_pre")), r.get("pred_pre_sig")
    if pp is None or sig not in _SIGN:
        return None, None, "전일 대비 부호를 읽을 수 없음"
    if (pp > 0) - (pp < 0) != _SIGN[sig]:
        return None, None, "전일 대비 부호와 부호 코드가 다름"
    if "upd_stkpc_tp" not in r or "upd_rt" not in r:
        return None, None, "수정구분 · 수정비율 칸이 없음"
    upd, rt = r["upd_stkpc_tp"], r["upd_rt"]
    if not isinstance(upd, str) or not isinstance(rt, str):
        return None, None, "수정구분 · 수정비율을 읽을 수 없음"
    if upd.strip() or rt.strip():
        return None, None, f"권리 사건 신호(수정구분 '{upd}' · 수정비율 '{rt}')"
    return (o, h, lo, c), pp, ""


def kiwoom_check(
    rows: Mapping[str, Sequence[dict[str, Any]]],
    cal_days: Sequence[str],
    prev_close: Optional[int],
) -> dict[str, Day]:
    """§4-3 ② ~ ⑥ — 거래일 파일의 날 1:1 · 가격 · 부호 · 기준가 연속 · 수정 칸. 걸린 날은 보류."""
    out: dict[str, Day] = {}
    want = set(cal_days)
    for dt in rows:
        iso = _iso(dt)
        if iso is not None and KW_FROM <= iso <= KW_THROUGH and iso not in want:
            out[iso] = Day(iso, HOLD, None, SRC_KW, "거래일 파일에 없는 날")
    prev = prev_close
    for d in cal_days:
        vals = rows.get(d.replace("-", ""), ())
        if not vals:
            out[d], prev = Day(d, HOLD, None, SRC_KW, "키움 원가격 행이 없음"), None
            continue
        if len({json.dumps(v, sort_keys=True) for v in vals}) > 1:
            out[d], prev = Day(d, HOLD, None, SRC_KW, "같은 날 다른 값"), None
            continue
        ohlc, pp, why = _kw_row(vals[0])
        if ohlc is None:
            out[d], prev = Day(d, HOLD, None, SRC_KW, why), None
            continue
        if prev is None or ohlc[3] - pp != prev:  # type: ignore[operator]
            out[d] = Day(d, HOLD, None, SRC_KW, "기준가가 앞날 원종가와 이어지지 않음")
            prev = ohlc[3]
            continue
        out[d], prev = Day(d, OK, ohlc, SRC_KW), ohlc[3]
    return out


def _evidence_days(
    root: Path,
    sched: Schedule,
    now: datetime,
    known_ex: set[str],
    board: Board,
    early: dict[str, set[Optional[tuple[int, int, int, int]]]],
) -> tuple[dict[str, Day], list[dict[str, Any]], list[tuple[str, str]]]:
    evs, unread = load_evidence(root, now)
    try:
        batches = read_basis(root, now)
    except (RecordError, OSError) as e:
        batches = {}
        unread = unread + [("price_basis.json", str(e) or type(e).__name__)]
    board.checks = [(b.ex_from, b.ex_through, b.ex_dates) for b in batches.values()]
    board.checks += [
        (e.ex_check.start, e.ex_check.through, e.ex_check.ex_dates)
        for e in evs
        if e.ex_check is not None
    ]
    vals: dict[str, set[tuple[int, int, int, int]]] = {}
    bad: set[str] = set()
    got: dict[str, list[str]] = {}  # 날짜 → 그 값을 받은 날들
    for e in evs:
        got_day = parse_time(e.fetched_at).astimezone(KST).date().isoformat()
        for d, v in e.rows.items():
            # 그날 원천은 봉인 · 키움 — 값만 모아 출처 충돌을 본다(`crosscheck.fixed_days`)
            odd = any(float(x) != int(x) or x <= 0 for x in v)
            board.saved.setdefault(d, []).append(
                (None if odd else int(v[3]), parse_time(e.recorded_at))
            )
            if d < EV_FROM:
                early.setdefault(d, set()).add(
                    None if odd else tuple(int(x) for x in v)  # type: ignore[arg-type]
                )
                continue
            if odd:
                bad.add(d)
                continue
            vals.setdefault(d, set()).add(tuple(int(x) for x in v))  # type: ignore[arg-type]
            board.ev_of.setdefault(
                d, {"request_id": e.request_id, "fetched_at": e.fetched_at}
            )
            got.setdefault(d, []).append(got_day)
    # 보류한 날의 두 값을 함께 보이려고(판정은 `crosscheck.fixed_days`)
    for d, vs in early.items():
        board.manual[d] = ST.Manual(values=tuple(sorted(v for v in vs if v)))
    # 여기부터 거래일 일정이 필요하다 — 확인이 안 되면 위에서 모은 것으로 10/29 앞 날짜의 대조만 한다
    last_closed, _ = sched.last_closed_confirmed(now)
    closes = _closes(board, vals, early)
    cov = coverage(batches, evs)
    said = set(cov.ex_dates) | known_ex

    def manual(d: str) -> ST.Manual:
        """그날의 직접 확인(뒤 분배락일이 지난 다음에 받았는지는 아직 모름 — 키움 값이 있는 날에는 쓰지 않는 칸)."""
        if d < EV_FROM:
            return board.manual.get(d) or ST.Manual()
        two = ST.TWO_SAID if len(CC.told_ex(board, d)) > 1 else ""
        return ST.Manual(
            values=tuple(sorted(vals.get(d, ()))),
            bad="가격 근거 값이 양의 정수가 아님" if d in bad else two,
            covered=cov.covers(d),
            ex=d in said,
        )

    stand = CC.standing(board, early, manual)
    oci = board.oci = ST.load(root, now, sched, EV_FROM, last_closed, closes, stand)
    ex = board.ex_seen = said | oci.ex_days()
    after = {d for d, ts in got.items() if any(d < x <= t for t in ts for x in ex)}
    before = board.days.get(ST.LG.FROM)
    out: dict[str, Day] = {}
    for d in sched.open_days(EV_FROM, last_closed):
        m = board.manual[d] = replace(manual(d), after_ex=d in after)
        if oci.problem:
            out[d] = Day(d, HOLD, None, SRC_OCI, _broken(oci))
            continue
        close = before.ohlc[3] if before is not None and before.ohlc else None
        c = ST.linked(oci.claim(d), close)
        if d in oci.claims:
            oci.claims[d] = c
        x = ST.settle(m, c)
        src_of = SRC_OCI if x.oci else SRC_EV
        out[d] = before = Day(d, x.status, x.ohlc, src_of, x.why, x.by)
        if x.oci and x.ohlc is not None:
            board.ev_of[d] = oci.base_evidence(d)  # type: ignore[assignment]
    for d in oci.extra:
        out[d] = Day(d, HOLD, None, SRC_OCI, "거래일 파일에 없는 날")
    src = [
        {
            "name": SRC_EV,
            "request_id": e.request_id,
            "fetched_at": e.fetched_at,
            "rows": len(e.rows),
            "ex_check": (
                None
                if e.ex_check is None
                else {
                    "from": e.ex_check.start,
                    "through": e.ex_check.through,
                    "ex_dates": list(e.ex_check.ex_dates),
                }
            ),
        }
        for e in evs
    ] + [
        {
            "name": SRC_RANGE,
            "fetched_at": k,
            "ex_dates": list(b.ex_dates),
            "from": b.ex_from,
            "through": b.ex_through,
        }
        for k, b in sorted(batches.items())
    ]
    if oci.problem:
        unread = unread + [(SRC_OCI, oci.problem)]
    mine = oci.source()
    return out, src + ([mine] if mine else []), unread


def _closes(board: Board, *told: Mapping[str, set[Any]]) -> dict[str, int]:
    """이력에 종가가 없는 날 키움 기준가를 셈할 종가 — 이력 밖의 근거(직접 확인 · 봉인 원천 · 보관된 응답)가 모두 같을 때만."""
    out: dict[str, set[int]] = {}
    for src in (*told, board.kept):
        for d, vs in src.items():
            out.setdefault(d, set()).update(v[3] for v in vs if v)
    for d, x in board.days.items():
        if x.ohlc is not None:
            out.setdefault(d, set()).add(x.ohlc[3])
    return {d: next(iter(c)) for d, c in out.items() if len(c) == 1}


def _broken(oci: ST.OciPrices) -> str:
    if not oci.problem:
        return ""
    return f"키움 원가격 이력을 읽지 못함 — {ST.FIX_TEXT[oci.found.fix]}"


def _kept(
    kw: Mapping[str, Sequence[dict[str, Any]]],
) -> dict[str, set[Optional[tuple[int, int, int, int]]]]:
    """POC8-03 키움 응답의 날짜별 네 값(읽지 못한 행 = None)."""
    out: dict[str, set[Optional[tuple[int, int, int, int]]]] = {}
    for dt, rows in kw.items():
        d = _iso(dt)
        for v in rows if d is not None else ():
            n = [
                _num(v.get(k))
                for k in ("open_pric", "high_pric", "low_pric", "cur_prc")
            ]
            one = None if None in n else tuple(abs(x) for x in n)  # type: ignore[arg-type]
            out.setdefault(d, set()).add(one)  # type: ignore[arg-type]
    return out


def _fill(days: dict[str, Day], sched: Schedule, now: datetime) -> None:
    """거래일 파일이 덮는 날은 모두 판에 둔다 — 원천이 깨져 빠진 날 = 보류(앞뒤 날이 붙어 보이지 않게).
    거래일 파일에 없는 날(휴장 · 확인 범위 밖)의 행 = 보류."""
    try:
        end, _ = sched.last_closed_confirmed(now)
    except Unconfirmed:
        return
    for year in sched.file_years:
        lo = f"{year}-01-01"
        hi = min(f"{year}-12-31", end)
        if lo > hi:
            continue
        try:
            cal = sched.open_days(lo, hi)
        except Unconfirmed:
            continue
        for d in cal:
            if d not in days:
                days[d] = Day(d, HOLD, None, "", "가격 자료 없음")
        want = set(cal)
        for d in [x for x in days if lo <= x <= hi and x not in want]:
            days[d] = Day(d, HOLD, None, days[d].source, "거래일 파일에 없는 날")


def build(root: Path, now: datetime, sched: Schedule) -> Board:
    """가격판 — 원천 하나라도 믿을 수 없으면 그 원천 범위는 보류(다른 범위는 계속 씀).

    거래일 일정은 부르는 쪽이 한 번 읽은 것을 받는다 — 같은 요청의 평가 · 기록 근거와 같은 일정(검증자 r2 F4)."""
    days: dict[str, Day] = {}
    sources: list[dict[str, Any]] = []
    unread: list[tuple[str, str]] = []
    try:
        p3, src = _p3(root)
        days.update(p3)
        sources += src
    except (BoardError, OSError, ValueError, KeyError, TypeError) as e:
        unread.append(("POC8-03 봉인 보고", str(e) or type(e).__name__))
    # 2026 거래일 파일과 봉인 보고 날짜 1:1 — 빈 날 · 남는 날은 맨 끝 `_fill` 이 보류로 둔다
    kw_info: dict[str, Any] = {
        "check": KW_CHECK,
        "path": str(KW_FILE),
        "sha256": KW_SHA,
    }
    kw: dict[str, list[dict[str, Any]]] = {}
    try:
        kw = kiwoom_rows(_sealed(root, KW_FILE, KW_SHA))
        cal = sched.open_days(KW_FROM, KW_THROUGH)
        j = days.get(P3_THROUGH)
        prev = j.ohlc[3] if j is not None and j.ohlc is not None else None
        got = kiwoom_check(kw, cal, prev)
        days.update(got)
        kw_info.update(
            passed=[d for d in sorted(got) if got[d].status == OK],
            held={d: got[d].why for d in sorted(got) if got[d].status != OK},
        )
        sources.append(
            {
                "name": SRC_KW,
                "path": str(KW_FILE),
                "sha256": KW_SHA,
                "rows": len(kw),
                "check": KW_CHECK,
            }
        )
    except (BoardError, OSError, ValueError, Unconfirmed) as e:
        unread.append(("키움 원가격 응답", str(e) or type(e).__name__))
        kw_info.update(passed=[], held={})
        kw = {}
    known_ex = {d for d, v in days.items() if v.status == EX}
    board = Board(days, [], sources, kw_info, unread)
    board.kept, board.kept_ex = _kept(kw), ST.kept_rights(kw)
    early: dict[str, set[Optional[tuple[int, int, int, int]]]] = {}
    ev: dict[str, Day] = {}
    try:
        ev, src, bad = _evidence_days(root, sched, now, known_ex, board, early)
        sources += src
        unread += bad
    except Unconfirmed as e:
        unread.append(("거래일 일정", str(e)))
    CC.reference_day(board, _broken(board.oci))
    CC.fixed_days(board, early)
    days.update(ev)
    CC.kept_days(board)
    _fill(days, sched, now)
    board.order = sorted(days)
    board.board_id = board_id(board)
    return board


def board_id(b: Board) -> str:
    """가격판 식별값 — 출처 · 해시 · 행 수 · 날별 상태와 값을 한 줄로 묶은 해시 앞 16자."""
    payload = {
        "version": VERSION,
        "sources": b.sources,
        "kiwoom": {k: b.kiwoom.get(k) for k in ("check", "sha256")},
        "days": [[d, b.days[d].status, b.days[d].ohlc] for d in b.order],
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def now_kst() -> datetime:
    return datetime.now(KST)
