"""POC8-08 · POC8-09 출처끼리 대조 — 같은 날을 말하는 근거가 하나라도 어긋나면 그날은 보류다(어느 한쪽을 고르지 않음).

가격판(`basis.build`)이 원천을 다 읽은 뒤 한 번씩 부른다. 견주는 것은 네 가격 · 종가 · 분배락 여부 · 기준가이고,
키움 원가격(OCI) 이력과 견주는 법은 직접 확인 기록과 같은 한 곳(`settle.clash`)이다.
날이 아직 열리지 않았어도(확인 필요 · 근거 필요) 견준다 — 저장해도 풀리지 않을 날에 저장을 권하지 않게.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Callable, Iterable, Mapping, Optional

from app.grid_price import judge as J
from app.grid_price import settle as ST

if TYPE_CHECKING:
    from app.grid_compare.basis import Board, Day

Ohlc = J.Ohlc
Early = Mapping[
    str, set[Optional[Ohlc]]
]  # 10/29 앞 날짜의 직접 확인 값(None = 못 읽음)
Odd = tuple[str, Optional[bool], str]  # 어긋난 이유 · 맞선 분배락 여부 · 숫자(화면용)
FINE: Odd = ("", None, "")
_BEFORE = datetime.min.replace(tzinfo=timezone.utc)  # 이력보다 먼저 있던 원천


def told_ex(board: "Board", d: str) -> set[bool]:
    """그날의 분배락 여부를 확인한 직접 확인 기록 · 확인 범위가 말하는 것(엇갈리면 둘 다)."""
    return {d in ex for a, b, ex in board.checks if a <= d <= b}


def _hold(
    board: "Board",
    d: str,
    why: str,
    values: Iterable[Ohlc] = (),
    ex: Optional[bool] = None,
    note: str = "",
) -> None:
    """그날을 보류하고 맞선 고정 원천의 값 · 분배락 여부 · 숫자를 화면용으로 남긴다."""
    board.fixed.setdefault(d, set()).update(values)
    if ex is not None:
        board.fixed_ex[d] = ex
    if note:
        board.notes[d] = note
    board.days[d] = replace(board.days[d], status=ST.HOLD, ohlc=None, why=why, by="")


def standing(
    board: "Board", early: Early, manual: Callable[[str], ST.Manual]
) -> Callable[[J.Claim], tuple[str, J.Others]]:
    """그날의 종가를 다음 날의 직전 종가로 얼마나 믿나 — '확정된 직전 종가'를 정하는 곳은 여기 하나다(PLAN §5-1).

    `judge.judge` 가 날마다 차례로 부른다. 판이 그날을 보류할 근거(직접 확인 · 봉인 원천 · 보관된 응답)와 모두 견주므로,
    한 날에 생긴 다툼이 그다음 날의 권리 판정에 들어간다. 종가가 서로 다르거나 읽지 못한 근거가 있으면 쓰지 않고(HELD),
    종가는 같은데 다른 것이 어긋나 보류한 날은 확정이 아닌 것(LOOSE)으로 둔다. 그 근거들이 말한 종가와 안 시각도 함께 준다
    (보관 원천은 이력보다 먼저 있던 것). `manual` = 그날의 직접 확인.
    고정 원천은 지금 값을 떠 둔다 — 뒤에 판이 보류로 바꾼 다음에 다시 물어도 같은 답이 나오게."""
    fixed = dict(board.days)

    def stand(c: J.Claim) -> tuple[str, J.Others]:
        d, m = c.day, manual(c.day)
        ref = fixed.get(d) if d <= ST.LG.FROM else None  # 대조용 첫 날의 고정 원천
        known = ref is not None and ref.ohlc is not None
        stored = [*board.kept.get(d, ()), *([ref.ohlc] if known else [])]
        others = [(v and v[3], _BEFORE) for v in stored] + board.saved.get(d, [])
        return _trust(c, m, ref if known else None, {x for x, _ in others}), others

    def _trust(
        c: J.Claim, m: ST.Manual, ref: "Optional[Day]", closes: set[Optional[int]]
    ) -> str:
        d = c.day
        if c.ohlc is None or closes - {c.ohlc[3]}:
            return J.HELD
        if d > ST.LG.FROM:
            x = ST.settle(m, c)
            held = x.status == ST.HOLD or _kept_odd(board, d, x, m, c) != FINE
            return J.LOOSE if held else J.alone(c)
        # 이력에는 이날의 앞날이 없어 '직전 거래일을 모름'이 온전한 행의 판정이다 — 다른 까닭이면 걸린 행
        if ref is None or c.why != J.NO_PREV:
            return J.LOOSE
        odd = (
            _reference_odd(fixed, c),
            _fixed_odd(board, early, d, ref),
            _kept_odd(board, d, ref, m, c),
        )
        return J.SURE if odd == (FINE, FINE, FINE) else J.LOOSE

    return stand


def reference_day(board: "Board", broken: str) -> None:
    """대조용 첫 날(10/28) — 값은 봉인 원천을 쓰지만, 이력과 어긋나거나 이력을 못 읽으면(`broken`) 함께 보류한다."""
    d = ST.LG.FROM
    x = board.days.get(d)
    if x is None or x.ohlc is None:
        return
    if broken:
        board.days[d] = replace(x, status=ST.HOLD, ohlc=None, why=broken)
        return
    why, ex, note = _reference_odd(board.days, board.oci.claim(d))
    if why:
        _hold(board, d, why, [x.ohlc], ex, note)


def _reference_odd(days: Mapping[str, "Day"], c: J.Claim) -> Odd:
    """대조용 첫 날의 고정 원천이 이력과 다른 점.

    키움 행을 못 받은 날에도 공식 종가 · 공시와 견준다. 이날은 직접 확인으로 정하는 날이 아니므로, 다른 날이면 '확인 필요'일
    차이(기준가 · 권리 표시)도 어긋난 것이다."""
    x = days[c.day]
    ex = x.status == ST.EX
    if odd := ST.clash(x.ohlc, ex, c):
        return ST.WHY_FIXED[odd], ex if odd == ST.RIGHTS else None, ""
    before = days.get(max((k for k in days if k < c.day), default=""))
    prev = before.ohlc[3] if before is not None and before.ohlc else None
    if odd := ST.odd_row(c, prev):
        note = J.mark_note(c.rows)
        if odd == ST.BASE:
            note = f"앞서 보관한 직전 종가 {prev:,}원 · {J.base_note(c.rows)}"
        return ST.WHY_FIXED[odd], None, note
    return FINE


def fixed_days(board: "Board", early: Early) -> None:
    """고정 원천(봉인 · POC8-03 키움)을 쓰는 날짜 — 직접 확인 기록의 네 값 · 분배락 여부와 다르면 그날 보류.

    조정값이 섞인 기록 · 틀린 값도 여기서 걸린다(PLAN §4-1).
    10/29 이후 날짜를 판에 넣기 전에 부른다(그 날짜들은 `settle` 이 견줌)."""
    for d, x in list(board.days.items()):
        if x.ohlc is None:
            continue
        why, ex, _ = _fixed_odd(board, early, d, x)
        if why:
            _hold(board, d, why, [x.ohlc], ex)


def _fixed_odd(board: "Board", early: Early, d: str, x: "Day") -> Odd:
    ex = x.status == ST.EX
    if early.get(d, {x.ohlc}) != {x.ohlc}:
        return ST.WHY_FIXED[ST.PRICE], None, ""
    return (ST.ODD_FIXED, ex, "") if told_ex(board, d) - {ex} else FINE


def kept_days(board: "Board") -> None:
    """POC8-03 키움 응답(네 값 `board.kept` · 분배락 여부 `board.kept_ex`)이 그날의 다른 근거와 다르면 그날 보류.

    다른 이유로 이미 보류한 날은 보관한 값을 화면에 함께 보이려고 남기기만 한다."""
    for d, raw in board.kept.items():
        x = board.days.get(d)
        if x is None:
            continue
        good = [v for v in raw if v]
        if x.status == ST.HOLD:
            if d > ST.LG.FROM and not board.oci.problem:
                board.fixed.setdefault(d, set()).update(good)
            continue
        m = board.manual.get(d) or ST.Manual()
        why, ex, _ = _kept_odd(board, d, x, m, board.oci.claim(d))
        if why:
            _hold(board, d, why, good, ex)


def _kept_odd(
    board: "Board", d: str, x: "Day | ST.Settled", m: ST.Manual, c: J.Claim
) -> Odd:
    """아직 보류하지 않은 날의 판정 `x` 가 보관된 키움 응답과 다른 점.

    한 날의 행이 서로 다르거나 못 읽은 행이 있으면 어떤 값을 저장해도 같아질 수 없으므로, 열리기 전이라도 다른 것이다."""
    raw = board.kept.get(d)
    if not raw:
        return FINE
    good, says = [v for v in raw if v], board.kept_ex.get(d, set())
    if None in raw or len(good) != 1 or x.ohlc not in (None, good[0]):
        return ST.WHY_FIXED[ST.PRICE], None, ""
    if len(says) > 1:
        return ST.TWO_KEPT, None, ""
    said = told_ex(board, d)
    if x.status in (ST.OK, ST.EX):
        said = said | {x.status == ST.EX}
    if odd := _against_kept(board, d, m, c, said):
        return ST.WHY_FIXED[odd], next(iter(says)) if odd == ST.RIGHTS else None, ""
    return FINE


def _against_kept(
    board: "Board", d: str, m: ST.Manual, c: J.Claim, said: set[bool]
) -> str:
    """보관된 키움 응답이 직접 확인 `m` · 이력 `c` · 그날의 분배락 여부 `said` 와 어긋나는 점(보관된 것이 없으면 빈 글자)."""
    v = next(iter(board.kept.get(d, ())), None)
    ex = next(iter(board.kept_ex.get(d, ())), None)
    if v is None:
        return ""
    if any(mine != v for mine in m.values):
        return ST.PRICE
    if odd := ST.clash(v, ex, c):
        return odd
    return ST.RIGHTS if ex is not None and said - {ex} else ""


def opens(board: "Board", d: str, v: Ohlc, late: bool) -> dict[bool, str]:
    """그 네 값을 '분배락 없음'(False) · '분배락일'(True)로 저장하면 열리는 답 → 그 답을 이미 말하는 근거(없으면 빈 글자).

    저장 전 안내는 모두 여기서 나온다. 판을 만들 때와 같은 규칙(`settle` · 보관된 응답과의 대조)을 저장한 뒤의 값으로 미리
    돌리므로, 안내와 저장한 결과가 다르지 않다. `late` = 뒤 분배락일이 지난 다음에 받은 값."""
    c = board.oci.with_close(d, v[3])  # 이력에 종가가 없으면 저장할 종가로 셈한다
    m = board.manual.get(d) or ST.Manual()
    told = told_ex(board, d)
    out = {}
    for ex in (False, True):
        if told - {ex}:
            continue  # 이미 있는 기록과 반대 — 기록끼리 다름
        mine = replace(
            m,
            values=tuple(sorted({*m.values, v})),
            after_ex=m.after_ex or late,
            covered=True,
            ex=ex,
        )
        x = ST.settle(mine, c)
        if x.status not in (ST.OK, ST.EX):
            continue
        if not _against_kept(board, d, mine, c, {ex, x.status == ST.EX}):
            out[ex] = _teller(board, d, c, ex)
    return out


def _teller(board: "Board", d: str, c: J.Claim, ex: bool) -> str:
    """그날의 분배락 여부가 `ex` 라고 이미 말하는 근거 하나(공시 → 키움 이력 → 보관된 응답 → 직접 확인 · 없으면 빈 글자)."""
    led = board.oci.found.ledger
    if c.must_ex is ex:
        return "notice" if led is not None and d in led.notices else "oci"
    if ex in board.kept_ex.get(d, ()):
        return "fixed"
    return "manual" if ex in told_ex(board, d) else ""
