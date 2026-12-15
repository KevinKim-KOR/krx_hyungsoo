"""POC8-04 박스권 사팔 · 일봉 비교 — 입력 · 네 선택 · 집계(PLAN V1 §9 · 판정 2026-12-15).

```text
주     POC8-01 정정 공식 행 박스 37 → POC8-03 ④ 창에 사건 없음 30(파일 칸 s3) · 평가 중 분배락 7 보류
가격   봉인 KRX 069500 원가격(실행 앞뒤 확인) · 판단일 J 다음 10거래일 D1 ~ D10
돈     1,000만 원 · 편도 0.2% · 비용 포함 정수 주 · 이자 0 · 금액 Decimal 정확값 · 비율 분수 정확값
선택   hold = D1 시가 · wait = D6 시가 · trend = J · D5 코스피 > 60일 평균이면 보유(D1 · D6 시가에
       바뀔 때만 전량) · grid = POC7-17 make_plan(J 종가, 2%, 10, 1,000만) + replay(D1 ~ D10) 그대로
낙폭   [원금, D1 ~ D9 종가 평가(이미 낸 비용만), D10 순종료액] — 앞선 최고 대비 가장 깊은 비율(음수 · 없으면 0)
Q1     호가 단위 밖 고가 날 = 같은 앞 날짜 위에 원고가 · 내림 고가 일봉을 하루씩 재생해 그날 차이만 기록
```
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any, Optional, Sequence

from app.drawdown_reentry.data import cents
from app.grid_data.verify import sealed
from app.grid_paper.plan import BUY_RATE, SELL_RATE, floor_tick, make_plan
from app.grid_paper.replay import (
    BUY,
    CASH_SHORT,
    PRICE_TOUCH,
    SELL,
    UNKNOWN_ORDER,
    Bar,
    hold_path,
    replay,
)
from app.krx_sealed_reader import assert_same_source, verify_sealed_source
from app.regime_compare import fx_verify as FV
from app.regime_compare.protocol import TREND_DAYS
from app.regime_compare.regimes import trend

PRINCIPAL = 10_000_000
STEP, LEVELS, DAYS, WAIT = 2, 10, 10, 5
SPLIT = "2024-01-01"
CHOICES = ("hold", "wait", "trend", "grid")
NAMES = {
    "hold": "바로 진입 후 보유",
    "wait": "한 주 대기",
    "trend": "추세 확인",
    "grid": "분할 사팔",
}
GROUPS3 = ("none", "buy_only", "sold")
P01 = Path("state/ml/research/poc8_01/locks/20261209T071329Z_785e87a0")
P03 = Path("state/ml/research/poc8_03")
R03 = P03 / "report_20261214T125917Z_0791ffc0"
REL = {
    "rows": P01 / "run" / "rows.json",
    "report01": P01 / "run" / "report.json",
    "kospi": P01 / "kospi_used.json",
    "stages": R03 / "stages.json",
    "dist": R03 / "distribution.json",
    "daily": R03 / "daily.json",
    "plan03": P03 / "plan.json",
    "verify03": P03 / "verify_20261214T125921Z_621a3d7e.json",
    "raw03": P03 / "fetch_20261213T142343Z_9ac5d3d4" / "kiwoom_raw.jsonl",
}
SHA = {
    "rows": "8ff6f75991eb25c2f5b35138b3f0ca668558d247aff9c34df7684535acfc6a80",
    "report01": "25177e29098f952b47e183fb7255facf2ea5a409650f2a6bd1fc7749c5fb00a7",
    "kospi": "051b30162d58fb93e459133ce80ec8bee5734fae162fed16963400ef13a2632a",
    "stages": "4447963c325b030b0224a9918a5ee9f54777a41ad98ec303b739cca686fda485",
    "dist": "a000658efbd940e3bb8e3f324a081a6662ef25e50b813f5e35c34ab14d1f96bc",
    "daily": "6597fe6881e8b6d7c963379142714df0a10148fa26244ff8210e9b3e47237028",
    "plan03": "52ef54d3cdc107fdfb518329df3dba38ccaa58fa7b88d23aef771613f116f40f",
    "verify03": "a00a4d0820ffec7fb143639677950bfbc4b950d6646e582b2ae99507210e2739",
    "raw03": "eb3f85ba7f6100e77a3dfa0b2fb08df08874aacff21097581278120a592aebee",
}
PINS: dict[str, tuple[Path, str]] = {k: (REL[k], SHA[k]) for k in REL}
SEALED_FILE_SHA = "fe3022e98d861beb70ead529c7efc678f5197eb20a754af48541f221656dacf2"
SEALED_CONTENT_SHA = "c1a877762b9b1f296365801030641c86bc4508f4c2643f1a6793e39119f9bb4c"
SEALED_KEYS = ("file_sha256", "content_sha256", "member_dates", "first_date")
SEALED_KEYS += ("last_date",)
PX = ("TDD_OPNPRC", "TDD_HGPRC", "TDD_LWPRC", "TDD_CLSPRC")
D0 = Decimal(0)


class CheckRequired(Exception):
    """입력 · 계산 확인 필요 — 손익 계산 전 · 중 어느 쪽이든 멈춘다."""


# ── 입력 ──────────────────────────────────────────────────────────────────────────


def read_sources(base: Path, pins: dict = PINS) -> dict[str, Any]:
    """파일마다 한 번 읽은 바이트로 해시 확인 → 그 바이트만 해석(JSON 엄격 · 원자료는 줄마다)."""
    out: dict[str, Any] = {}
    for name, (rel, sha) in pins.items():
        try:
            data = FV.pinned_bytes(Path(base) / rel, sha)
            if Path(rel).suffix == ".jsonl":
                out[name] = [FV.strict_json(x) for x in data.splitlines() if x]
            else:
                out[name] = FV.strict_json(data)
        except FV.VerifyStop as e:
            raise CheckRequired(f"{name}: {e}") from e
    return out


def parse_px(row: Any) -> Optional[tuple[int, int, int, int]]:
    """봉인 행 네 가격 → 양의 정수 · 저가 ≤ 시가 · 종가 ≤ 고가(아니면 None)."""
    out = []
    for f in PX:
        v = row.get(f) if isinstance(row, dict) else None
        s = v.replace(",", "").strip() if isinstance(v, str) else ""
        if not (s.isascii() and s.isdigit()) or int(s) <= 0:
            return None
        out.append(int(s))
    o, h, lo, c = out
    return (o, h, lo, c) if lo <= min(o, c) and h >= max(o, c) else None


def read_sealed(db: Path, check=verify_sealed_source, read=sealed):
    """봉인 KRX — 앞 확인(파일 · 내용 해시 · 무결성) → 읽기 → 뒤 확인이 앞과 같아야 함."""
    before = check(Path(db), expected_content_sha256=SEALED_CONTENT_SHA)
    if before["file_sha256"] != SEALED_FILE_SHA:
        raise CheckRequired("봉인 KRX 파일 해시가 PLAN 과 다름")
    cal, rows = read(Path(db))
    after = check(Path(db), expected_content_sha256=SEALED_CONTENT_SHA)
    assert_same_source(before, after)
    px = {d: parse_px(r) for d, r in rows.items()}
    return list(cal), px, {k: before[k] for k in SEALED_KEYS}


@dataclass(frozen=True)
class Week:
    j: str
    period: str
    base: int
    days: tuple[tuple[str, int, int, int, int], ...]
    trend: tuple[bool, bool]
    kospi: dict
    overlap: tuple[tuple[str, int], ...]


def select(src: dict) -> tuple[list[str], list[dict]]:
    """POC8-01 박스 → ③ 연구용 유효(s2) 확인 → ④ 창에 사건 없음(s3) 유지 · 평가 중 분배락 보류."""
    box = [r["j"] for r in src["rows"]["rows"] if r["regime"] == "box"]
    st = {r["j"]: r for r in src["stages"]["rows"]}
    win = src["dist"]["windows"]
    keep: list[str] = []
    held: list[dict] = []
    for j in box:
        s, w = st.get(j), win.get(j)
        if not s or not w or s["regime"] != "box" or s["s2"] is not True:
            raise CheckRequired(f"POC8-03 ③ 연구용 유효 기록이 다름: {j}")
        if s["s3"] is True and s["dist"] == w["status"] == "사건 없음":
            keep.append(j)
        elif s["s3"] is False and s["dist"] == w["status"] == "분배락" and w["why"]:
            held.append({"j": j, "ex": list(w["why"])})
        else:
            raise CheckRequired(f"POC8-03 ④ · 분배락 기록이 서로 다름: {j}")
    return keep, held


def spans(keep: Sequence[str], cal: Sequence[str]) -> dict[str, list[str]]:
    pos = {d: i for i, d in enumerate(cal)}
    out = {}
    for j in keep:
        i = pos.get(j)
        dd = list(cal[i + 1 : i + 1 + DAYS]) if i is not None else []  # noqa: E203
        if len(dd) != DAYS:
            raise CheckRequired(f"평가 10거래일이 봉인 축에 없음: {j}")
        out[j] = dd
    return out


def build(src: dict, cal: Sequence[str], px: dict) -> tuple[list[Week], list[dict]]:
    keep, held = select(src)
    sp = spans(keep, cal)
    krows = src["kospi"]["rows"]
    kpos = {r[0]: i for i, r in enumerate(krows)}
    k = [cents(r[1]) for r in krows]
    weeks = []
    for j in keep:
        dd = sp[j]
        cells = [px.get(d) for d in (j, *dd)]
        if None in cells:
            raise CheckRequired(f"원가격 칸이 없거나 형식이 틀림: {j}")
        ev, marks = {}, []
        for name, t in (("j", j), ("d5", dd[WAIT - 1])):
            x = kpos.get(t)
            s = trend(k, x) if x is not None else None
            if s is None:
                raise CheckRequired(f"코스피 60거래일이 없음: {t}")
            ev[name] = [t, k[x], sum(k[x - TREND_DAYS + 1 : x + 1])]  # noqa: E203
            marks.append(s)
        lap = tuple(
            (o, len(set(dd) & set(sp[o])))
            for o in keep
            if o != j and set(dd) & set(sp[o])
        )
        bars = tuple((d, *c) for d, c in zip(dd, cells[1:]))
        period = "pre2024" if j < SPLIT else "post2024"
        weeks.append(Week(j, period, cells[0][3], bars, (marks[0], marks[1]), ev, lap))
    return weeks, held


# ── 네 선택 ───────────────────────────────────────────────────────────────────────


def money(x: Decimal) -> str:
    """1/1000원 정확값 글자(소수 셋째 자리 고정) — 그 아래 자리가 있으면 멈춤."""
    m = x * 1000
    if m != m.to_integral_value():
        raise CheckRequired(f"1/1000원 아래 금액: {x}")
    n = int(m)
    return f"{'-' if n < 0 else ''}{abs(n) // 1000}.{abs(n) % 1000:03d}"


def buy_all(cash: Decimal, px: int) -> tuple[int, Decimal]:
    """남은 현금 안에서 비용 포함 정수 주(정수 나눗셈 · 정확)."""
    qty = int(cash * 1000) // (px * 1002)
    return qty, qty * px * BUY_RATE


def _finish(vals, end, realized, left, trades, budget) -> dict:
    pnl = end - budget
    if realized + left != pnl:
        raise CheckRequired("실현 손익 + 남은 보유 순평가 손익 ≠ 종료액 − 원금")
    peak, low = Decimal(budget), Fraction(0)
    for v in (*vals, end):
        peak = max(peak, v)
        low = min(low, Fraction(v - peak) / Fraction(peak))
    return {
        "end": money(end),
        "pnl": money(pnl),
        "ret": str(Fraction(pnl) / budget),
        "mdd": str(low),
        "trades": trades,
        "realized": money(realized),
        "remaining": money(left),
    }


def acts(name: str, s0: bool, s1: bool) -> dict[int, str]:
    """시가 거래 계획(0 = D1 · WAIT = D6)."""
    if name == "hold":
        return {0: BUY}
    if name == "wait":
        return {WAIT: BUY}
    out = {0: BUY} if s0 else {}
    if s1 != s0:
        out[WAIT] = SELL if s0 else BUY
    return out


def simple(bars: Sequence[tuple], plan: dict[int, str]) -> dict:
    """보유 · 대기 · 추세 — 시가 전량 매수 · 전량 매도만."""
    cash, qty, cost, realized, n = Decimal(PRINCIPAL), 0, D0, D0, 0
    days, vals = [], []
    for i, (d, o, _h, _lo, c) in enumerate(bars):
        act, did = plan.get(i), []
        if act == BUY and qty == 0:
            q, paid = buy_all(cash, o)
            if q:
                cash, qty, cost = cash - paid, q, paid
                did.append([BUY, o, q, money(paid), None])
        elif act == SELL and qty:
            got = qty * o * SELL_RATE
            realized += got - cost
            did.append([SELL, o, qty, money(got), money(got - cost)])
            cash, qty, cost = cash + got, 0, D0
        n += len(did)
        v = cash + qty * c
        vals.append(v)
        days.append(
            {
                "day": d,
                "trades": did,
                "cash": money(cash),
                "qty": qty,
                "value": money(v),
            }
        )
    left = qty * bars[-1][4] * SELL_RATE
    return {
        **_finish(vals[:-1], cash + left, realized, left - cost, n, PRINCIPAL),
        "days": days,
    }


def _bar(b: Sequence) -> Bar:
    return Bar(b[0], *(Decimal(x) for x in b[1:]))


def _fill(f) -> list:
    gain = None if f.realized is None else money(f.realized)
    return [
        f.side,
        f.k,
        f.order,
        f.at,
        f.plan_px,
        int(f.px),
        f.qty,
        money(f.amount),
    ] + [gain]


def _note(n) -> list:
    return [n.kind, n.k, n.side, n.price, n.at]


def grid(base: int, bars, step=STEP, levels=LEVELS, budget=PRINCIPAL) -> dict:
    """POC7-17 단계표 · 재생 그대로 → 일별 장부 · 차수별 손익 · 현금 · 미확인."""
    plan = make_plan(base, step, levels, budget)
    res = replay(plan, [_bar(b) for b in bars])
    if any(n.kind == CASH_SHORT for n in res.notes):
        raise CheckRequired("사팔 현금 부족 기록 — 예상 밖이라 멈춤(원인 확인)")
    shares, days, vals = 0, [], []
    for row in res.days:
        d = row.bar.day
        fs = [f for f in res.fills if f.day == d]
        shares += sum(f.qty if f.side == BUY else -f.qty for f in fs)
        v = row.cash + shares * row.bar.close
        vals.append(v)
        days.append(
            {
                "day": d,
                "fills": [_fill(f) for f in fs],
                "notes": [_note(n) for n in res.notes if n.day == d],
                "cash": money(row.cash),
                "held": row.held,
                "qty": shares,
                "value": money(v),
            }
        )
    close = Decimal(bars[-1][4])
    end = res.cash + sum((t.value(close) for t in res.tranches), D0)
    if end - budget != res.days[-1].total:
        raise CheckRequired("사팔 종료액이 엔진 마지막 날 평가와 다름")
    out = _finish(
        vals[:-1], end, res.realized, res.unrealized(close), len(res.fills), budget
    )
    low = min(((r.cash, r.bar.day) for r in res.days), key=lambda x: x[0])
    sold = any(f.side == SELL for f in res.fills)
    out.update(
        days=days,
        plan=[[ln.k, ln.buy, ln.sell, ln.qty, money(ln.need)] for ln in plan.lines],
        tranches=[
            {
                "k": t.line.k,
                "trips": t.trips,
                "realized": money(t.realized),
                "held": t.held,
                "cost": money(t.cost),
                "remaining": money(t.value(close) - t.cost),
            }
            for t in res.tranches
        ],
        unknown=res.unknown_count,
        touch=sum(1 for n in res.notes if n.kind == PRICE_TOUCH),
        max_held=max(r.held for r in res.days),
        full_days=[r.bar.day for r in res.days if r.held == levels],
        min_cash=[money(low[0]), low[1]],
        zero_days=[r.bar.day for r in res.days if r.cash == 0],
        group="sold" if sold else ("buy_only" if res.fills else "none"),
    )
    return out


def _by_k(res, day: str) -> dict[int, dict]:
    out: dict[int, dict] = {}
    for f in res.fills:
        if f.day == day:
            out.setdefault(f.k, {"fills": [], "notes": []})["fills"].append(_fill(f))
    for n in res.notes:
        if n.day == day:
            out.setdefault(n.k, {"fills": [], "notes": []})["notes"].append(_note(n))
    return out


def q1(week: Week) -> tuple[list[list], list[dict]]:
    """호가 단위 밖 고가 칸 · 그날 직접 영향(앞 날짜는 같게 · 그날만 원고가 ↔ 5원 내림 고가)."""
    plan = make_plan(week.base, STEP, LEVELS, PRINCIPAL)
    bars = [_bar(b) for b in week.days]
    cells, hits, none = [], [], {"fills": [], "notes": []}
    for i, b in enumerate(bars):
        cut_h = floor_tick(b.high)
        if cut_h == b.high:
            continue
        cells.append([week.j, i + 1, b.day, int(b.high), cut_h])
        cut = Bar(b.day, b.open, Decimal(cut_h), b.low, b.close)
        a = _by_k(replay(plan, bars[: i + 1]), b.day)
        z = _by_k(replay(plan, bars[:i] + [cut]), b.day)
        for k in sorted(set(a) | set(z)):
            x, y = a.get(k, none), z.get(k, none)
            if x == y:
                continue
            ux = [n for n in x["notes"] if n[0] == UNKNOWN_ORDER]
            uy = [n for n in y["notes"] if n[0] == UNKNOWN_ORDER]
            kind = "fill" if x["fills"] != y["fills"] else "unknown_only"
            kind = kind if kind == "fill" or ux != uy else "other"
            hits.append(
                {
                    "j": week.j,
                    "d": i + 1,
                    "day": b.day,
                    "k": k,
                    "high": int(b.high),
                    "floor": cut_h,
                    "line": plan.lines[k - 1].sell,
                    "type": kind,
                    "raw": x,
                    "floored": y,
                }
            )
    return cells, hits


def compute(weeks: Sequence[Week], held: list[dict]) -> tuple[list[dict], dict]:
    rows, cells, hits = [], [], []
    for w in weeks:
        ch = {n: simple(w.days, acts(n, *w.trend)) for n in CHOICES[:3]}
        h = hold_path(PRINCIPAL, _bar(w.days[0]))
        first = ch["hold"]["days"][0]["trades"][0]
        if (h.qty, money(h.cost)) != (first[2], first[3]):
            raise CheckRequired(f"바로 보유 수량이 POC7-17 hold_path 와 다름: {w.j}")
        ch["grid"] = grid(w.base, w.days)
        c, hi = q1(w)
        cells, hits = cells + c, hits + hi
        g = Fraction(ch["grid"]["ret"])
        rows.append(
            {
                "j": w.j,
                "period": w.period,
                "base": w.base,
                "bars": [list(b) for b in w.days],
                "trend": list(w.trend),
                "kospi": w.kospi,
                "overlap": [list(x) for x in w.overlap],
                "choices": ch,
                "diff": {n: str(g - Fraction(ch[n]["ret"])) for n in CHOICES[:3]},
            }
        )
    return rows, aggregate(rows, held, cells, hits)


# ── 집계 ──────────────────────────────────────────────────────────────────────────


def _avg(xs: Sequence[Fraction]) -> Optional[Fraction]:
    return sum(xs, Fraction(0)) / len(xs) if xs else None


def _s(x: Optional[Fraction]) -> Optional[str]:
    return None if x is None else str(x)


def _sign(x: Optional[Fraction]) -> Optional[int]:
    return None if x is None else (x > 0) - (x < 0)


def _tally(xs: Sequence[Fraction]) -> list[int]:
    return [sum(x > 0 for x in xs), sum(x == 0 for x in xs), sum(x < 0 for x in xs)]


def _dif(rows: Sequence[dict], n: str = "hold") -> list[Fraction]:
    return [Fraction(r["diff"][n]) for r in rows]


def _table(rows: Sequence[dict]) -> Optional[dict]:
    if not rows:
        return None
    out = {}
    for n in CHOICES:
        c = [r["choices"][n] for r in rows]
        vs = None
        if n != "hold":
            vs = _tally(
                [
                    Fraction(x["ret"]) - Fraction(r["choices"]["hold"]["ret"])
                    for x, r in zip(c, rows)
                ]
            )
        out[n] = {
            "ret": _s(_avg([Fraction(x["ret"]) for x in c])),
            "mdd": _s(_avg([Fraction(x["mdd"]) for x in c])),
            "trades": _s(_avg([Fraction(x["trades"]) for x in c])),
            "vs_hold": vs,
        }
    return out


def aggregate(rows: list[dict], held: list[dict], cells: list, hits: list) -> dict:
    def g(r: dict) -> dict:
        return r["choices"]["grid"]

    def pnl(r: dict, n: str) -> Decimal:
        return Decimal(r["choices"][n]["pnl"])

    clean = [r for r in rows if g(r)["unknown"] == 0]
    d_all, d_sub = _avg(_dif(rows)), _avg(_dif(clean))
    three = {k: [r for r in rows if g(r)["group"] == k] for k in GROUPS3}
    if sum(len(v) for v in three.values()) != len(rows):
        raise CheckRequired("미매수 · 매수만 · 매도 세 집단의 합이 주 수와 다름")
    hp = [pnl(r, "hold") for r in three["none"]]
    cash_side = {
        k: {"weeks": len(v), "diff": _s(_avg(_dif(v)))} for k, v in three.items()
    }
    cash_side["none"].update(
        hold_loss=[sum(x < 0 for x in hp), money(sum((x for x in hp if x < 0), D0))],
        hold_gain=[sum(x > 0 for x in hp), money(sum((x for x in hp if x > 0), D0))],
        hold_zero=sum(x == 0 for x in hp),
    )
    lo = min(
        ((Decimal(g(r)["min_cash"][0]), r["j"], g(r)["min_cash"][1]) for r in rows),
        key=lambda x: x[0],
    )
    w = min(rows, key=lambda r: Fraction(r["diff"]["hold"]))
    parts = (
        ("pre2024", [r for r in rows if r["period"] == "pre2024"]),
        ("post2024", [r for r in rows if r["period"] == "post2024"]),
        ("unknown", [r for r in rows if g(r)["unknown"] > 0]),
        ("clean", clean),
    )
    pairs = sorted(
        {tuple(sorted((r["j"], o))) + (n,) for r in rows for o, n in r["overlap"]}
    )
    kinds = ("fill", "unknown_only", "other")
    return {
        "weeks": len(rows),
        "held": held,
        "overlap": {
            "pairs": [list(p) for p in pairs],
            "weeks": len({x for p in pairs for x in p[:2]}),
        },
        "table": _table(rows),
        "lead": {
            "diff": _s(d_all),
            "sign": _sign(d_all),
            "won": _s(_avg([Fraction(pnl(r, "grid") - pnl(r, "hold")) for r in rows])),
            "unknown_weeks": len(rows) - len(clean),
        },
        "sub": {
            "weeks": len(clean),
            "table": _table(clean),
            "diff": _s(d_sub),
            "sign": _sign(d_sub),
            "note": not clean or _sign(d_sub) != _sign(d_all),
        },
        "cash_side": cash_side,
        "realized_vs_total": {
            "realized_plus_total_minus": sum(
                Decimal(g(r)["realized"]) > 0 and pnl(r, "grid") < 0 for r in rows
            ),
            "full_weeks": sum(bool(g(r)["full_days"]) for r in rows),
            "min_cash": [money(lo[0]), lo[1], lo[2]],
            "zero_weeks": sum(bool(g(r)["zero_days"]) for r in rows),
        },
        "worst": {
            "j": w["j"],
            "diff": w["diff"]["hold"],
            "grid_pnl": g(w)["pnl"],
            "hold_pnl": w["choices"]["hold"]["pnl"],
            "realized": g(w)["realized"],
            "remaining": g(w)["remaining"],
            "max_held": g(w)["max_held"],
            "unknown": g(w)["unknown"],
        },
        "groups": {k: {"weeks": len(v), "diff": _s(_avg(_dif(v)))} for k, v in parts},
        "vs_others": {
            n: {"diff": _s(_avg(_dif(rows, n))), "tally": _tally(_dif(rows, n))}
            for n in ("wait", "trend")
        },
        "q1": {
            "cells": [list(x) for x in sorted({(c[2], c[3], c[4]) for c in cells})],
            "windows": [[c[0], c[1]] for c in cells],
            "hits": hits,
            "types": {
                t: {
                    "hits": sum(h["type"] == t for h in hits),
                    "weeks": sorted({h["j"] for h in hits if h["type"] == t}),
                }
                for t in kinds
            },
            "weeks": sorted({h["j"] for h in hits}),
        },
    }


def rules() -> dict:
    return {
        "principal": PRINCIPAL,
        "cost_one_way": "0.002",
        "grid": {
            "step_pct": STEP,
            "levels": LEVELS,
            "budget": PRINCIPAL,
            "base": "J 원종가",
        },
        "days": DAYS,
        "wait": WAIT,
        "trend_days": TREND_DAYS,
        "split": SPLIT,
        "tie": "종료액 정확값이 같을 때만",
        "mdd": "[원금, D1 ~ D9 종가 평가(이미 낸 비용만), D10 순종료액] 앞선 최고 대비 최저 비율",
        "money": "1/1000원 정확값 글자",
        "ratio": "분수 정확값 글자(분자/분모)",
        "display": "표시만 반올림 · 0.5 는 0 에서 먼 쪽 · % · %p · 원 소수 둘째 자리",
    }
