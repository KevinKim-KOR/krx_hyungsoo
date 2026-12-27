"""POC8-09 — 키움 원가격(OCI) 판정과 이 기기의 직접 확인 기록을 날짜마다 하나로(PLAN §5-2).

순서: 보류(직접 저장으로 못 푸는 충돌) → 기록끼리 · 출처끼리 값 다름 → 권리 판정 반대 → 정상 · 분배락 → 확인 필요.
어느 한쪽을 골라 덮지 않는다. 키움 값이 없는 날은 직접 확인만으로 정하되(POC8-08 규칙), 그날의 공식 종가 · 공시 · 앞서 보관한
응답과 어긋나면 보류다(보관한 응답과의 대조는 `grid_compare.crosscheck`).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence

from app.grid_price import judge as J
from app.grid_price import ledger as LG
from app.ml_evidence import store

Ohlc = J.Ohlc
SRC_OCI = "키움 원가격(OCI)"
# 가격은 같고 분배락 여부만 반대인 보류 — 화면은 두 쪽이 말하는 것을 보인다
ODD_MANUAL = "분배락 여부가 직접 확인과 다름"
ODD_KEPT = "분배락 여부가 이미 받은 근거와 다름"
ODD_FIXED = "분배락 여부가 앞서 보관한 원가격과 다름"
TWO_SAID = "직접 확인 기록끼리 분배락 여부가 다름"
TWO_KEPT = "앞서 보관한 원가격끼리 분배락 여부가 다름"
# 이력과 어긋난 점(`clash`) → 화면 글
PRICE, CLOSE, RIGHTS = "price", "close", "rights"
BASE, MARKS = "base", "marks"  # 고정 원천을 쓰는 날의 이력 행이 다른 점(`odd_row`)
WHY_MANUAL = {
    PRICE: "직접 확인과 키움 원가격이 다름",
    CLOSE: "직접 확인 종가와 거래소 공식 종가가 다름",
    RIGHTS: ODD_MANUAL,
}
WHY_FIXED = {
    PRICE: "출처끼리 값이 다름",
    CLOSE: "보관 종가와 거래소 공식 종가가 다름",
    RIGHTS: ODD_FIXED,
    BASE: "키움 기준가가 앞서 보관한 직전 종가와 다름",
    MARKS: "키움 권리 정보가 앞서 보관한 원가격과 다름",
}
GAP_UNSURE = "직전 종가와 차이 · 직전 거래일이 키움 원가격으로 확정되지 않음"
TWO_MANUAL = "가격 근거 기록끼리 값이 다름"
# 네 가격 · 종가가 달라 보류한 이유 — 화면은 이때만 '몇 원 차이'를 이유 옆에 적는다
BY_PRICE = frozenset(
    [J.TWO_OFFICIAL, J.TWO_PRICES, J.NOT_OFFICIAL, TWO_MANUAL]
    + [w[k] for w in (WHY_MANUAL, WHY_FIXED) for k in (PRICE, CLOSE)]
)
BY_MANUAL = "manual"  # 분배락을 직접 확인 기록으로 정함(나머지는 `judge.BY_*`)
# 날 상태 — `grid_compare.basis` 의 값과 같다(그 모듈이 이 모듈을 부르므로 여기서 다시 적음 · 시험이 대조)
OK, EX, HOLD, NEED = "ok", "ex", "hold", "need"
FIX_TEXT = {
    LG.FIX_PULL: "[최신 자료 갱신]으로 다시 받기",
    LG.FIX_NEXT: "다음 OCI 수집본을 받으면 풀림",
    LG.FIX_CLOCK: "이 기기의 날짜 · 시각 확인",
    LG.FIX_CHECK: "개발자 확인 필요",
}


@dataclass(frozen=True)
class Manual:
    """이 기기의 직접 확인 기록이 그날에 대해 말하는 것."""

    values: tuple[Ohlc, ...] = ()
    bad: str = ""  # 값이 양의 정수가 아님(그 기록은 쓸 수 없음)
    after_ex: bool = False  # 뒤 분배락일 이후에 받은 앞 날짜 값(조정값일 수 있음)
    covered: bool = False  # 분배락 확인 범위 안
    ex: bool = False  # 분배락일로 확인됨


@dataclass(frozen=True)
class Settled:
    status: str
    ohlc: Optional[Ohlc]
    oci: bool  # 참 = 키움 원가격(OCI) 근거 · 거짓 = 직접 확인 기록
    why: str = ""
    by: str = ""  # 분배락일을 무엇으로 정했나(ex 일 때만)


@dataclass
class OciPrices:
    """한 요청에서 쓰는 키움 원가격(OCI) — 이력 · 날짜별 판정 · 이력을 믿을 수 없을 때의 이유."""

    found: LG.Found = field(default_factory=LG.Found)
    claims: dict[str, J.Claim] = field(default_factory=dict)
    extra: tuple[str, ...] = ()  # 거래일 파일에 없는데 키움 행이 있는 날
    # 종가를 더 알 때의 판정(`with_close`) — 없으면 이력이 없는 것
    again: Optional[Callable[[Mapping[str, int]], dict[str, J.Claim]]] = None
    # 이력만의 판정 표 — 같은 이력을 받은 기기는 같다(이 기기의 직접 확인 · 보관 원천을 넣지 않음)
    own: dict[str, J.Claim] = field(default_factory=dict)

    @property
    def problem(self) -> str:
        return self.found.problem

    def ex_days(self) -> set[str]:
        """분배락이라고 말한 근거가 있는 날 — 그날 판정이 확인 필요 · 보류로 끝났어도, 아직 마감하지 않은 날의 공시도 넣는다."""
        led = self.found.ledger
        told = set(led.notices) if led is not None else set()
        return told | {d for d, c in self.claims.items() if c.ex_seen}

    def claim(self, day: str) -> J.Claim:
        return self.claims.get(day) or J.Claim(day, J.NONE, why="키움 원가격 없음")

    def with_close(self, day: str, close: int) -> J.Claim:
        """그날 종가를 `close` 로 알게 됐을 때의 판정 — 이력에 종가가 없어 기준가를 셈하지 못한 행이 있는 날만 달라진다."""
        c = self.claim(day)
        if self.again is None or all(x.close for x in c.rows):
            return c
        return self.again({day: close}).get(day) or c

    def spans(self) -> list[dict[str, Any]]:
        """분배락 여부까지 정해진 이어진 기간 — 저장 기록이 '확인 범위 안'을 대조하는 칸(직접 확인 기록과 같은 뜻).

        이력만으로 정한다 — 두 기기가 근거 식별값과 함께 대조하는 칸이므로 이 기기의 직접 확인에 따라 달라지지 않는다.

        `guess` = 분배락일 가운데 확인된 근거 없이 키움 숫자만으로 추정한 날(확인과 구분해 남긴다)."""
        out: list[dict[str, Any]] = []
        run: list[str] = []
        for d in [*sorted(self.own), ""]:
            c = self.own.get(d)
            if c is not None and c.kind in (J.OK, J.EX) and d > LG.FROM:
                run.append(d)
                continue
            if run:
                ex = [x for x in run if self.own[x].kind == J.EX]
                guess = [x for x in ex if self.own[x].by == J.BY_GUESS]
                span = {"from": run[0], "through": run[-1], "ex_dates": ex}
                out.append(span | {"guess": guess})
            run = []
        return out

    def source(self) -> Optional[dict[str, Any]]:
        """가격 판 출처 칸 — 이력 식별값과 확인 기간. 기기마다 다른 값(받은 시각 · 묶음)은 넣지 않는다."""
        if self.found.ledger is None:
            return None
        return {
            "name": SRC_OCI,
            "schema": LG.SCHEMA,
            "ledger": self.found.ledger.sha,
            "rows": sum(1 for d, c in self.claims.items() if c.values),
            "spans": self.spans(),
        }

    def base_evidence(self, day: str) -> Optional[dict[str, Any]]:
        """기준 종가 근거 칸 — 이력 식별값 · 그 값이 처음 들어온 묶음 · 받은 시각."""
        c = self.claims.get(day)
        if self.found.ledger is None or c is None or c.version is None:
            return None
        look = c.version.look
        return {
            "source": SRC_OCI,
            "ledger": self.found.ledger.sha,
            "run_id": look.run_id,
            "fetched_at": store.iso(look.observed_at).replace("Z", "+00:00"),
        }


def load(
    root: Path,
    now: datetime,
    sched: Any,
    first: str,
    last: str,
    closes: Mapping[str, int] = {},
    stand: Optional[Callable[[J.Claim], tuple[str, J.Others]]] = None,
) -> OciPrices:
    """이 기기가 받은 가장 최근 이력을 읽어 `first` 앞 대조일부터 `last` 까지 판정한다.

    `closes` = 이력 밖의 종가 · `stand` = 그날 종가를 다음 날의 직전 종가로 얼마나 믿나(`judge.judge`).

    거래일 확인이 안 되면 `Unconfirmed` 가 그대로 올라간다(부르는 쪽이 직접 확인 기록과 같게 처리)."""
    found = LG.latest(root / store.EVIDENCE_ROOT, now)
    if found.ledger is None:
        return OciPrices(found)
    days = sched.open_days(LG.FROM, last)

    def close_at(d: str) -> Optional[datetime]:
        s = sched.session(d)
        return None if s is None else s[1]

    led = found.ledger
    known = set(days)
    extra = tuple(d for d in sorted(led.days) if first <= d <= last and d not in known)
    # 거래일 파일에 없는데 키움 행이 있는 날도 줄에 넣는다 — 그날을 건너뛰어 앞뒤를 잇지 않게(마감 시각을 몰라 행은 쓰지 않음)
    days = sorted(known | set(extra))

    def again(more: Mapping[str, int]) -> dict[str, J.Claim]:
        return J.judge(led, days, close_at, {**closes, **more}, stand)

    return OciPrices(found, again({}), extra, again, J.judge(led, days, close_at))


def clash(mine: Optional[Ohlc], ex: Optional[bool], c: J.Claim) -> str:
    """이력 밖의 근거 하나(네 가격 · 분배락 여부)와 이력이 어긋나는 점 — PRICE · CLOSE · RIGHTS(없으면 빈 글자).

    직접 확인 기록도 앞서 보관한 원가격(10/28)도 이 한 곳으로 견준다. 키움 행을 받지 못했거나 일부만 읽은 날도
    이력에 있는 것(읽은 칸 · 거래소 공식 종가 · 공시)과는 견준다."""
    if mine is not None and c.differs(mine):
        return PRICE
    if mine is not None and any(close != mine[3] for close, _ in c.official):
        return CLOSE
    if ex is not None and c.must_ex is not None and ex != c.must_ex:
        return RIGHTS
    return ""


def odd_row(c: J.Claim, prev: Optional[int]) -> str:
    """보관한 원천에서 '직전 종가와 이어지고 권리 칸이 빔'을 이미 확인한 날 — 이력의 행이 그와 다르면 그 점."""
    if prev is not None and any(x.denies(prev) for x in c.rows):
        return BASE
    return MARKS if any(x.code or x.ratio for x in c.rows) else ""


def linked(c: J.Claim, close: Optional[int]) -> J.Claim:
    """이력에 직전 종가가 없어 걸린 날 — 판이 직접 확인 등으로 정한 직전 종가와 키움 기준가가 다르면 두 숫자를 보인다.

    판정(확인 필요)은 그대로다. 보지 못한 것과 보았는데 다른 것을 구분해 알린다."""
    if c.kind != J.REVIEW or c.prev_close is not None or None in (close, c.base):
        return c
    if close == c.base:
        return c
    note = J.gap_note(close, c.base)  # type: ignore[arg-type]
    why = GAP_UNSURE if c.why == J.NO_PREV else c.why
    return replace(c, prev_close=close, why=why, note=note)


def kept_rights(
    rows: Mapping[str, Sequence[Mapping[str, Any]]],
) -> dict[str, set[bool]]:
    """앞서 보관한 키움 응답(이어진 거래일 'YYYYMMDD' → 원문 행)이 말하는 분배락 여부.

    말이 없는 날은 빼고, 그날의 행끼리 반대로 말하면 둘 다 담는다. 분배락 표시는 늘 남긴다 — 이 파일만으로는 직전 종가가
    확정됐는지 알 수 없다(보관된 2,026일에 '이어짐 + 분배락 표시'인 날은 없음)."""
    out: dict[str, set[bool]] = {}
    prev: Optional[int] = None
    for dt in sorted(rows):
        got = [J.read_row(r) for r in rows[dt]]
        told = {J.says(x, prev, False) for x in got} - {None}
        if told:
            out[f"{dt[:4]}-{dt[4:6]}-{dt[6:]}"] = {k != J.OK for k in told}
        closes = {x.seen[3] for x in got}
        prev = closes.pop() if len(closes) == 1 else None
    return out


def settle(m: Manual, c: J.Claim) -> Settled:
    """하루의 판정 하나."""
    if c.kind == J.CONFLICT:
        return Settled(HOLD, None, True, c.why)
    if m.bad:
        return Settled(HOLD, None, False, m.bad)
    if len(m.values) > 1:
        return Settled(HOLD, None, False, TWO_MANUAL)
    mine = m.values[0] if m.values else None
    # 직접 확인한 권리 판정이 키움 · 공시와 반대면 가격을 더 저장해도 풀리지 않는다 — 상태를 보기 전에 보류
    if odd := clash(mine, True if m.ex else (False if m.covered else None), c):
        kept = odd == RIGHTS and c.kind not in (J.OK, J.EX)
        return Settled(HOLD, None, True, ODD_KEPT if kept else WHY_MANUAL[odd])
    if c.kind == J.OK:
        return Settled(OK, c.ohlc, True)
    if c.kind == J.EX:
        if c.by == J.BY_GUESS and m.ex:  # 추정을 직접 확인 기록이 뒷받침함
            return Settled(EX, c.ohlc, True, "분배락일", BY_MANUAL)
        return Settled(EX, c.ohlc, True, c.why, c.by)
    if c.kind == J.REVIEW and c.ohlc is not None:
        if mine is None or not m.covered:
            return Settled(NEED, None, True, c.why)
        return _manual(m, mine)
    # 키움 값이 없거나 읽히지 않는 날 — 직접 확인만 본다(POC8-08 규칙 그대로)
    if m.after_ex:
        return Settled(
            HOLD, None, False, "분배락 뒤에 받은 앞 날짜 값(조정값일 수 있음)"
        )
    if mine is None:
        if c.kind == J.REVIEW:  # 키움 값이 왔지만 읽지 못함 — 그 이유를 남긴다
            return Settled(NEED, None, True, c.why)
        return Settled(NEED, None, False, "가격 근거 필요")
    if not m.covered:
        return Settled(NEED, None, False, "분배락 확인 범위 밖")
    return _manual(m, mine)


def _manual(m: Manual, ohlc: Ohlc) -> Settled:
    if m.ex:
        return Settled(EX, ohlc, False, "분배락일", BY_MANUAL)
    return Settled(OK, ohlc, False)
