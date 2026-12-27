"""POC8-09 날짜별 판정 — 근거 이력의 원문 값만으로 정한다(PLAN §5-1 · 판정 §2).

두 기기가 같은 이력을 이 한 곳으로 판정하므로 이력만의 판정 표는 같다(`settle.OciPrices.own`). 이력에 판정을 적어 두지 않는다.
그날을 열지는 이 기기의 직접 확인까지 견줘 정하므로 기기마다 다를 수 있다(출처와 함께 보임).

    ok        정상(직전 원종가와 이어지고 권리 정보가 비어 있음)
    ex        분배락일과 같은 구간 경계 — 무엇으로 정했는지는 `by`(Q7 판정 §3)
                code    분배락 확인 · 키움 근거(차이 · 수정구분 4 · 수정비율이 모두 맞음)
                notice  분배락 확인 · 공시 근거(수정구분만 빈칸 · 차이와 비율이 맞고 공시 기준가격과 같음)
                guess   권리 변동 추정(수정구분만 빈칸 · 차이와 비율이 맞음 · 확인된 근거 없음)
    review    확인 필요 — 네 가격이 같은 직접 확인 기록으로 풀 수 있음
    conflict  보류 — 직접 저장으로 풀 수 없음(원가격 · 공식 종가 · 권리 판정 충돌)
    none      키움 원가격 없음(미수신)

읽은 칸은 모두 대조에 쓴다 — 한 칸이 빠지거나 걸린 행도 나머지 칸(가격 · 전일 대비 · 부호 · 권리 표시)은 증거로 남는다.

직전 거래일의 종가는 믿는 만큼만 쓴다(PLAN §5-1 '확정된 직전 종가') — 정하는 곳은 `grid_compare.crosscheck.standing` 하나.

    SURE   확정 — 키움 판정이 정상 · 분배락일이고 그날의 모든 근거와 맞음. 이때만 다음 날의 분배락 표시를 지울 수 있음
    LOOSE  종가는 하나로 읽혔지만 그날이 확인 필요 · 보류 — 이어짐 · 차이를 셈하는 데만 씀(분배락 표시는 남음)
    HELD   근거끼리 종가가 다르거나 읽지 못한 근거가 있음 — 직전 종가로 쓰지 않음
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Callable, Mapping, Optional, Sequence

from app.grid_price.ledger import Ledger, Notice, Version

OK, EX, REVIEW, CONFLICT, NONE = "ok", "ex", "review", "conflict", "none"
BY_CODE, BY_NOTICE, BY_GUESS = "code", "notice", "guess"
SURE, LOOSE, HELD = "sure", "loose", "held"
EX_WHY = {BY_GUESS: "권리 변동 추정"}  # 나머지는 '분배락일'
Ohlc = tuple[int, int, int, int]
Seen = tuple[Optional[int], ...]  # 네 가격 자리 — 읽지 못한 칸은 None
# 이력 밖의 근거(직접 확인 · 보관 원천)가 말한 종가와 그것을 안 시각(None = 읽지 못한 값)
Others = Sequence[tuple[Optional[int], datetime]]
_INT = re.compile(r"[+-]?[0-9]{1,12}")
_DEC = re.compile(r"[+-]?[0-9]+(\.[0-9]+)?")
_SIGN = {"1": 1, "2": 1, "3": 0, "4": -1, "5": -1}
# 네 가격 · 종가가 서로 달라 보류한 이유(나머지 보류는 분배락 여부 · 기준가)
TWO_OFFICIAL = "거래소 공식 종가가 서로 다름"
TWO_PRICES = "원가격이 서로 다름"
NOT_OFFICIAL = "키움 종가와 거래소 공식 종가가 다름"
NO_PREV = "직전 거래일 키움 값이 확정되지 않아 이어지는지 확인하지 못함"
GAP = "직전 종가와 차이"
OTHER_RIGHTS = "앞서 있던 권리 정보와 다름"
MARK_GONE = "앞서 온 분배락 표시가 빠짐"
MARK_FLAT = "권리 정보가 있는데 직전 종가와 이어짐"
MARK_KEPT = "분배락 표시가 있는데 직전 거래일 키움 값이 확정되지 않음"
EX_CODE = "4"  # 수정구분 — 분배락(다른 값 · 여러 값은 자동으로 정하지 않음)
RATIO_ERR = Decimal("0.005")  # 수정비율은 소수 둘째 자리까지 온다


@dataclass(frozen=True)
class Row:
    """원문 한 행 — 읽은 만큼만(None = 칸이 없거나 읽지 못함). 걸린 행(`bad`)이라도 읽은 칸은 지우지 않는다."""

    seen: Seen  # 시가 · 고가 · 저가 · 종가
    pp: Optional[int] = None  # 전일 대비(부호 포함)
    step: Optional[int] = None  # 부호 구분의 방향(1 상승 · 0 보합 · −1 하락)
    code: Optional[str] = None  # 수정구분(빈 글자 = 비어 있음)
    ratio: Optional[str] = None  # 수정비율
    bad: str = ""  # 이 행만으로 걸린 이유(빈 글자 = 없음)
    close: Optional[int] = (
        None  # 기준가를 셈할 종가 — 이 행에 없으면 그날의 다른 근거에서 채움
    )

    @property
    def ohlc(self) -> Optional[Ohlc]:
        return None if None in self.seen else self.seen  # type: ignore[return-value]

    @property
    def torn(self) -> bool:
        """전일 대비 숫자는 0 인데 부호 구분은 상승 · 하락."""
        return self.pp == 0 and bool(self.step)

    @property
    def bases(self) -> tuple[int, ...]:
        """기준가 = 종가 − 전일 대비. 숫자의 부호와 부호 구분이 어긋나면 두 쪽 모두(어느 쪽인지 모름).

        숫자가 0 인데 상승 · 하락이라고 오면 얼마나 움직였는지 알 수 없다 — 기준가를 읽지 못한 것으로 본다."""
        if self.close is None or (self.pp is None and self.step != 0) or self.torn:
            return ()  # 보합이면 숫자가 없어도 기준가 = 종가
        pp = self.pp or 0
        moves = {pp, pp if self.step is None else self.step * abs(pp)}
        return tuple(sorted(self.close - m for m in moves))

    @property
    def base(self) -> Optional[int]:
        return self.bases[0] if len(self.bases) == 1 else None

    def denies(self, base: int) -> bool:
        """읽은 칸이 그 기준가와 맞지 않나 — 전일 대비 숫자가 없으면 부호 구분의 방향만 본다."""
        if self.bases:
            return base not in self.bases
        if self.close is None or self.step is None:
            return False
        way = (self.close > base) - (self.close < base)
        return way != self.step and not (self.torn and way == 0)

    def cells(self) -> tuple[Any, ...]:
        return (*self.seen, self.pp, self.step, self.code, self.ratio)


@dataclass(frozen=True)
class Claim:
    """그날 키움 원가격(OCI)의 판정."""

    day: str
    kind: str
    ohlc: Optional[Ohlc] = None  # 하나로 정해진 네 값(충돌이면 None)
    why: str = ""
    note: str = ""  # 화면 상세 한 줄(숫자)
    by: str = ""  # ex 를 무엇으로 정했나(code · notice · guess)
    must_ex: Optional[bool] = (
        None  # 받은 근거가 말하는 분배락 여부 — 직접 확인도 이와 같아야 함
    )
    ex_seen: bool = (
        False  # 분배락이라고 말한 행이 있음(보류한 날 포함 · 공시는 이력에서 셈)
    )
    prev_close: Optional[int] = None
    base: Optional[int] = None
    change: str = ""  # 응답 사이에 바뀐 것(기준가 · 권리 표시)을 나란히 — 화면용
    unsure: tuple[str, ...] = ()  # 차이가 있는데 자동으로 정하지 못한 까닭 · 받은 표시
    rows: tuple[Row, ...] = ()  # 받은 행 전부(읽은 만큼)
    values: tuple[tuple[Ohlc, datetime], ...] = ()  # 서로 다른 네 값과 처음 받은 시각
    partial: tuple[
        tuple[Seen, datetime], ...
    ] = ()  # 일부 칸만 읽은 행(충돌 대조 · 화면)
    official: tuple[tuple[int, datetime], ...] = ()  # 거래소 공식 종가(받은 순서)
    version: Optional[Version] = None  # 판정에 쓴 마지막 값

    def differs(self, v: Sequence[Any]) -> bool:
        """받은 키움 가격 가운데 `v` 와 다른 칸이 하나라도 있나(일부만 읽은 행 포함)."""
        got = [x for x, _ in (*self.values, *self.partial)]
        return any(a is not None and a != b for x in got for a, b in zip(x, v))


def _num(v: Any) -> Optional[int]:
    if not isinstance(v, str) or not _INT.fullmatch(v.strip()):
        return None
    return int(v.strip())


def bar_ok(x: Ohlc) -> bool:
    o, h, lo, c = x
    return lo <= o <= h and lo <= c <= h


def _mark(v: Any) -> Optional[str]:
    return v.strip() if isinstance(v, str) else None


def read_row(r: Mapping[str, Any]) -> Row:
    """원문 한 행 읽기 — 칸 없음과 빈 값을 구별한다(빈 권리 칸은 정상 · 칸이 없으면 걸림)."""
    vals = [_num(r.get(k)) for k in ("open_pric", "high_pric", "low_pric", "cur_prc")]
    pp, sig = _num(r.get("pred_pre")), r.get("pred_pre_sig")
    step = _SIGN.get(sig) if isinstance(sig, str) else None
    code, ratio = _mark(r.get("upd_stkpc_tp")), _mark(r.get("upd_rt"))
    if ratio and not _DEC.fullmatch(ratio):
        ratio = None  # 숫자가 아닌 비율 = 읽지 못함(다른 비율이 온 것이 아님)
    seen = tuple(abs(v) if v else None for v in vals)
    x = Row(seen, pp, step, code, ratio, close=seen[3])
    bad = ""
    if x.ohlc is None:
        bad = "키움 가격을 읽을 수 없음"
    elif not bar_ok(x.ohlc):
        bad = "시가 · 고가 · 저가 · 종가가 서로 맞지 않음"
    elif "pred_pre" not in r or "pred_pre_sig" not in r:
        bad = "전일 대비 칸이 없음"
    elif pp is None or step is None:
        bad = "전일 대비를 읽을 수 없음"
    elif (pp > 0) - (pp < 0) != step:
        bad = "전일 대비 부호가 맞지 않음"
    elif "upd_stkpc_tp" not in r or "upd_rt" not in r:
        bad = "수정구분 · 수정비율 칸이 없음"
    elif code is None or ratio is None:
        bad = "수정구분 · 수정비율을 읽을 수 없음"
    return replace(x, bad=bad)


def merged(rows: Sequence[Row]) -> list[Row]:
    """같은 날 행들이 말하는 것 — 읽은 칸이 서로 어긋나지 않으면 한 행으로 합친다(못 읽은 칸을 서로 채움).

    어긋나는 칸이 있으면 합치지 않고, 읽은 칸이 다른 행에 모두 들어 있는 행만 뺀다(새로 하는 말이 없음).
    한 행의 일부만 온 사본이 온전한 행과 다른 말을 하는 것으로 읽히지 않게 한다."""
    if not rows:
        return []
    got = [{x.cells()[i] for x in rows} - {None} for i in range(8)]
    if all(len(g) <= 1 for g in got):
        one = [next(iter(g), None) for g in got]
        bad = rows[0].bad if all(x.bad for x in rows) else ""
        return [Row(tuple(one[:4]), *one[4:], bad, one[3] or rows[0].close)]

    def inside(x: Row, y: Row) -> bool:
        a, b = x.cells(), y.cells()
        return a != b and all(i is None or i == j for i, j in zip(a, b))

    return [x for x in rows if not any(inside(x, y) for y in rows)]


def acquired(v: Optional[Version]) -> bool:
    """그날 가격을 받았다고 볼 수 있나 — 한 행이고 네 가격이 읽힘.

    권리 정보는 따지지 않는다(OCI 가 다시 조회할지 · 이 기기에 왔는지 정할 때 쓴다)."""
    if v is None or len(v.rows) != 1:
        return False
    x = read_row(v.rows[0]).ohlc
    return x is not None and bar_ok(x)


def ratio_fits(ratio: str, prev: int, base: int) -> bool:
    """수정비율이 직전 종가 → 기준가 차이의 방향 · 크기와 맞나(보관 응답의 분배락 31일과 같은 식)."""
    if not _DEC.fullmatch(ratio):
        return False
    got, exact = Decimal(ratio), Decimal(base - prev) / prev * 100
    return got < 0 and exact < 0 and abs(got - exact) <= RATIO_ERR


def marked(x: Row) -> bool:
    """분배락 표시가 있나 — 수정구분에 4 가 있음, 또는 구분이 비었는데(못 읽음 포함) 수정비율이 음수.

    수정구분 4 는 수정비율이 비었거나 맞지 않아도 표시다(비율이 맞는지는 '분배락 확인'을 정할 때만 본다)."""
    if x.code:
        return EX_CODE in [t.strip() for t in x.code.split(",")]
    return bool(x.ratio) and Decimal(x.ratio) < 0  # type: ignore[arg-type]


def says(x: Row, prev: Optional[int], sure: bool) -> Optional[str]:
    """그 행이 권리에 대해 말하는 것 — 정상(이어짐) · 분배락 · 추정 · None(말 없음).

    충돌을 볼 때 쓴다. 분배락 표시는 다른 칸이 비었거나 빠졌거나 맞지 않아도 남는다. 힘을 잃는 것은 걸린 데 없는 온전한 행의
    기준가가 확정된(`sure`) 직전 종가와 같을 때뿐이다(표시와 숫자가 서로 다른 말 = 해석 불가). '분배락' 확인은 걸린 데 없고
    비율까지 맞는 행만 한다."""
    if marked(x):
        if sure and not x.bad and x.bases == (prev,):
            return None
        whole = x.code == EX_CODE and not x.bad and prev is not None
        if whole and ratio_fits(x.ratio or "", prev, x.base):  # type: ignore[arg-type]
            return EX
        return BY_GUESS
    if x.code or x.ratio:
        return None
    return OK if prev is not None and prev in x.bases else None


def gap_note(prev: int, base: int) -> str:
    gap = abs(prev - base)
    return f"직전 종가 {prev:,}원 · 키움 기준가 {base:,}원 · 차이 {gap:,}원"


def base_note(rows: Sequence[Row]) -> str:
    """행마다 읽은 기준가(다른 것만). 전일 대비 숫자가 없는 행은 그 기준가와 맞지 않을 때만 부호가 말하는 방향을 적는다."""
    told = sorted({x.bases for x in rows if x.bases})
    out = [
        " 또는 ".join(f"{b:,}원" for b in bs)
        + ("(전일 대비 부호가 맞지 않음)" if len(bs) > 1 else "")
        for bs in told
    ]
    ways = {
        (x.close, x.step, x.torn)
        for x in rows
        if not x.bases and x.close and x.step
        if not told or any(all(x.denies(b) for b in bs) for bs in told)
    }
    out += [
        f"{c:,}원보다 {'낮음(상승' if up > 0 else '높음(하락'} 표시"  # type: ignore
        + (" · 전일 대비는 0)" if torn else ")")
        for c, up, torn in sorted(ways)  # type: ignore[type-var]
    ]
    return "키움 기준가 " + " ↔ ".join(out) if out else ""


def mark_note(rows: Sequence[Row]) -> str:
    """행마다 읽은 권리 표시(다른 것만)."""
    told = {(x.code, x.ratio) for x in rows if (x.code, x.ratio) != (None, None)}
    text = [
        " · ".join(
            f"{name} {'못 읽음' if v is None else v or '빈칸'}"
            for name, v in (("수정구분", code), ("수정비율", ratio))
        )
        for code, ratio in sorted(told, key=lambda t: (t[0] or "", t[1] or ""))
    ]
    return " ↔ ".join(text)


def unsure(x: Row, prev: int) -> tuple[str, ...]:
    """직전 종가와 차이가 있는데 자동으로 정하지 못한 까닭 한 줄 · 받은 권리 표시 한 줄(`_verdict` 가 GAP 일 때)."""
    if x.base > prev:  # type: ignore[operator]
        why = "키움 기준가가 직전 종가보다 높음"
    elif x.code not in ("", EX_CODE):
        why = "분배락만 뜻하는 수정구분이 아님"
    elif x.ratio:
        why = "수정비율이 이 차이와 맞지 않음"
    else:
        why = "수정비율이 비어 있음" if x.code else "권리 정보가 함께 오지 않음"
    return why, f"받은 표시 · {mark_note([x])}"


def _verdict(x: Row, prev: Optional[int]) -> tuple[str, str, str]:
    """한 벌의 판정 — (종류 또는 추정, 이유, 상세). 가격 충돌 · 공식 종가 · 공시는 밖에서 본다."""
    if x.bad or x.base is None:
        far = prev is not None and x.base not in (None, prev)
        return REVIEW, x.bad, gap_note(prev, x.base) if far else ""  # type: ignore
    if prev is None:
        return REVIEW, NO_PREV, ""
    gap = prev - x.base
    if gap == 0:
        if x.code or x.ratio:
            return REVIEW, MARK_FLAT, mark_note([x])
        return OK, "", ""
    note = gap_note(prev, x.base)
    fits = gap > 0 and ratio_fits(x.ratio or "", prev, x.base)
    # 빈칸 = 추정(공시가 있으면 `judge_day` 가 확인으로 바꿈)
    if fits and x.code in (EX_CODE, ""):
        return (EX if x.code else BY_GUESS), "분배락일", note
    return REVIEW, GAP, note


def judge_day(
    day: str,
    versions: Sequence[Version],
    official: Sequence[tuple[int, datetime]],
    prev: Optional[int],
    near: Optional[tuple[int, datetime]] = None,
    notice: Optional[Notice] = None,
    close: Optional[int] = None,
    sure: bool = True,
) -> Claim:
    """그날 받은 값 전부(받은 순서) + 공식 종가 + 직전 거래일 원종가 → 판정 하나.

    `sure` = `prev` 가 확정된 종가인가. 아니면 이어짐 · 차이는 그대로 셈하되 분배락 표시를 지우는 데는 쓰지 않는다.
    `near` = 직전 종가로 확정하지 못한 직전일에서 읽은 (종가, 그 종가에 다툼이 생긴 시각) — 새 판정에는 쓰지 않고, 그 전에 받은
    행이 권리에 대해 말하는 것을 듣는 데만 쓴다(직전일이 걸려도 권리 충돌이 직접 저장으로 풀리지 않게).
    `notice` = 그날의 확인된 분배락 공시 — 확인된 권리 판정 하나로 친다(반대되는 판정이 있으면 보류).
    `close` = 이력에 그날 종가가 하나도 없을 때 기준가를 셈할 종가(직접 확인 · 봉인 원천 · 보관된 응답) — 값 대조에는 쓰지 않는다.
    충돌은 받은 행 전부로 본다 — 한 응답에 같은 날이 겹쳐 와도 행 순서에 따라 결과가 달라지지 않는다."""
    off = tuple(official)
    read = [[read_row(r) for r in v.rows] for v in versions]
    seen: dict[Seen, datetime] = {}
    for v, rows in zip(versions, read):
        for x in rows:
            seen.setdefault(x.seen, v.look.observed_at)
    values = tuple((x, at) for x, at in seen.items() if None not in x)
    part = tuple((x, at) for x, at in seen.items() if None in x and any(x))
    told4 = [{x[i] for x in seen} - {None} for i in range(4)]  # 칸마다 받은 값
    # 종가 칸을 못 읽은 행의 기준가 — 그날 종가가 하나로 정해져 있으면 그 종가로 셈한다
    ends = told4[3] | {c for c, _ in off} or {close}
    spot = next(iter(ends)) if len(ends) == 1 else None
    read = [
        [x if x.close else replace(x, close=spot) for x in rows]  # type: ignore
        for rows in read
    ]
    every = [x for rows in read for x in rows]
    if prev is None and near is not None:
        # 다툼이 생기기 전에 받은 행은 그때 읽은 직전 종가로 듣는다(그 뒤에 받은 행은 직전 종가를 모르는 것으로).
        # 확정된 값이 아니므로 어느 쪽이든 분배락 표시는 남는다.
        # 앞뒤를 나눠 합친다 — 앞에 온 반쪽 행이 뒤에 온 표시를 지우지 않게
        when = [v.look.observed_at for v, rows in zip(versions, read) for _ in rows]
        old = [x for x, at in zip(every, when) if at < near[1]]
        new = [x for x, at in zip(every, when) if at >= near[1]]
        kinds = {says(x, near[0], False) for x in merged(old)}
        kinds |= {says(x, None, False) for x in merged(new)}
    else:
        kinds = {says(x, prev, sure) for x in merged(every)}  # 한 번이라도 나온 말
    said = True if notice else None
    base = Claim(day, NONE, why="키움 원가격 없음", official=off, must_ex=said)
    base = _with(base, values=values, partial=part, rows=tuple(every))
    base = _with(base, ex_seen=bool(kinds & {EX, BY_GUESS}))
    if len({c for c, _ in off}) > 1:
        return _with(base, kind=CONFLICT, why=TWO_OFFICIAL)
    if any(len(x) > 1 for x in told4):
        return _with(base, kind=CONFLICT, why=TWO_PRICES)
    if not versions:
        return base
    ohlc = values[0][0] if values else None
    base = _with(base, ohlc=ohlc, prev_close=prev, version=versions[-1])
    if off and told4[3] - {off[-1][0]}:
        return _with(base, kind=CONFLICT, why=NOT_OFFICIAL, ohlc=None)
    told = base_note(every)
    if notice:
        told = f"공시 기준가격 {notice.base:,}원" + (f" · {told}" if told else "")
    if OK in kinds and (kinds & {EX, BY_GUESS} or notice):
        why = "분배락 여부가 공시와 다름" if notice else "분배락 판정이 서로 다름"
        # 기준가는 같고 권리 표시만 다른 날 — 이유에 두 쪽을 보인다
        if len({x.bases for x in every if x.bases}) == 1 and not notice:
            told += " · 분배락 표시 없음 ↔ 있음"
        return _with(base, kind=CONFLICT, why=why, note=told, ohlc=None)
    if notice and any(x.denies(notice.base) for x in every):
        why = "키움 기준가가 분배락 공시의 기준가격과 다름"
        return _with(base, kind=CONFLICT, why=why, note=told, ohlc=None)
    # 앞서 나온 권리 판정 — 직접 확인으로 풀 때도 이와 같아야 한다(확인된 판정이 추정보다 먼저)
    must = said
    if must is None and kinds & {OK, EX, BY_GUESS}:
        must = OK not in kinds
    base = _with(base, must_ex=must)
    diff = (base_note(every), mark_note(every))  # 행 사이에 다른 것이 있을 때만 화면에
    if len(read[-1]) > 1:
        same = {x.base for x in read[-1]}
        one = same.pop() if len(same) == 1 else None
        text = " · ".join(x for x in diff if "↔" in x)
        why = "같은 날 행이 둘 이상"
        return _with(base, kind=REVIEW, why=why, base=one, change=text)
    last = read[-1][0]
    kind, why, note = _verdict(last, prev)
    if why == MARK_FLAT and must and not sure:
        why = MARK_KEPT  # 이어져 보여도 직전 종가가 확정되지 않아 표시가 남은 날
    base = _with(base, why=why, note=note, base=last.base)
    if last.bad:
        return _with(base, kind=REVIEW, change=diff[0] if len(last.bases) > 1 else "")
    earlier = [x for rows in read[:-1] for x in rows]  # 겹친 행 · 걸린 행도 본다
    if any(x.denies(last.base) for x in earlier):  # type: ignore[arg-type]
        return _with(base, kind=REVIEW, why="전일 대비가 뒤에 바뀜", change=diff[0])
    # 앞 응답에 다른 코드나 다른 비율이 있었으면 마지막 것만 믿고 정하지 않는다
    if kind in (EX, BY_GUESS) and any(_other_rights(x, last) for x in earlier):
        return _with(base, kind=REVIEW, why=OTHER_RIGHTS, change=diff[1])
    if kind == EX:
        return _with(base, kind=EX, by=BY_CODE)
    if kind == BY_GUESS:
        # 수정구분 4 로 확인했던 날은 그 확인을 그대로 둔다(기준가 · 비율이 같고 구분만 빈칸으로 바뀜)
        how = BY_CODE if EX in kinds else (BY_NOTICE if notice else BY_GUESS)
        return _with(base, kind=EX, by=how, why=EX_WHY.get(how, why))
    if prev is not None and kinds & {EX, BY_GUESS} and "↔" in diff[1]:
        why = OTHER_RIGHTS if last.code or last.ratio else MARK_GONE
        return _with(base, kind=REVIEW, why=why, change=diff[1])
    if why == GAP:
        base = _with(base, unsure=unsure(last, prev))  # type: ignore[arg-type]
    if kind == OK and any(x.code or x.ratio for x in earlier):
        why = "앞서 있던 권리 정보가 빠짐"
        return _with(base, kind=REVIEW, why=why, change=diff[1])
    return _with(base, kind=kind)


def _other_rights(x: Row, last: Row) -> bool:
    return bool(x.code and x.code != EX_CODE or x.ratio and x.ratio != last.ratio)


def _near(c: Claim, others: Others = ()) -> Optional[tuple[int, datetime]]:
    """직전 종가로 확정하지 못한 날에서 이력이 먼저 읽은 종가(키움 · 공식)와, 다툼이 생긴 시각(없으면 끝없이).

    다툼 = 다른 종가를 말하는 근거가 하나라도 생긴 때(이력 밖의 `others` 포함). 그때까지 나온 권리 판정은 잊지 않되, 그 뒤에
    받은 행은 직전 종가를 모르는 것으로 듣는다."""
    told = [(at, x[3]) for x, at in (*c.values, *c.partial) if x[3]]
    told = sorted(told + [(at, close) for close, at in c.official])
    if not told:
        return None
    since, first = told[0]
    never = datetime.max.replace(tzinfo=timezone.utc)
    odd = [at for at, close in told if close != first]
    odd += [at for close, at in others if close != first]
    until = min(odd, default=never)
    return (first, until) if since < until else None  # type: ignore[return-value]


def alone(c: Claim) -> str:
    """이력만으로 볼 때 그날 종가를 얼마나 믿나(네 가격이 하나로 읽힌 날)."""
    return SURE if c.kind in (OK, EX) else LOOSE


def _with(c: Claim, **kw: Any) -> Claim:
    return replace(c, **kw)


def judge(
    led: Ledger,
    days: Sequence[str],
    close_at: Callable[[str], Optional[datetime]],
    closes: Mapping[str, int] = {},
    stand: Optional[Callable[[Claim], tuple[str, Others]]] = None,
) -> dict[str, Claim]:
    """이어진 거래일 목록(대조용 첫 날부터)을 차례로 판정한다.

    그날 정규장 마감보다 먼저 받은 값은 장중 값이라 쓰지 않는다. 직전 원종가는 바로 앞 거래일의 값만 쓴다
    (빈 날을 건너뛰어 잇지 않음 · 앞날이 보류이거나 네 가격이 맞지 않으면 직전 종가로 쓰지 않음).
    `closes` = 이력 밖의 근거가 말하는 종가(날짜별) — `judge_day` 의 `close`.
    `stand` = 그날의 판정을 이력 밖의 근거(직접 확인 · 보관 원천)와도 대조해 (그 종가를 얼마나 믿는지, 그 근거들이 말한 종가).
    하루씩 차례로 묻는다 — 한 날에 생긴 다툼이 그다음 날 판정에 들어가게. 없으면 이력만으로 정한다."""
    out: dict[str, Claim] = {}
    prev: Optional[int] = None
    near: Optional[tuple[int, datetime]] = None
    sure = False
    for d in days:
        end = close_at(d)
        vs = [
            v
            for v in led.days.get(d, ())
            if end is not None and v.look.observed_at >= end
        ]
        off = [
            (x.close, x.observed_at)
            for x in led.official.get(d, ())
            if end is not None and x.observed_at >= end
        ]
        note, close = led.notices.get(d), closes.get(d)
        c = out[d] = judge_day(d, vs, off, prev, near, note, close, sure)
        trust, others = stand(c) if stand else (alone(c), ())
        prev, near, sure = None, _near(c, others), False
        if c.kind == CONFLICT or c.ohlc is None or not bar_ok(c.ohlc):
            continue
        if trust != HELD:
            prev, near, sure = c.ohlc[3], None, trust == SURE
    return out
