"""POC8-04 독립 다시 계산 — `compare` · `grid_paper` · `regime_compare` 를 쓰지 않는다(표준 라이브러리만).

```text
입력    POC8-01 rows · kospi_used / POC8-03 stages · distribution · daily · plan — 파일마다 한 번 읽은 바이트로
        해시 확인 · 그 바이트만 엄격 해석 / 봉인 KRX = 파일 해시를 읽기 앞뒤로 · 내용 해시를 직접 계산
재생    POC7-17 PLAN 판정 V2 §1 문장대로 다시 짠 일봉 재생(분수) · 보유 · 대기 · 추세 · 집계 · Q1 그날 영향
대조    diff_tree = 칸 이름 집합 · 길이 · JSON 종류(정수 ≠ 실수 · 참거짓 ≠ 정수) · 값
고정값  ANCHOR = 결과를 본 공식 실행의 run.json sha256(실행 직후 등록 · POC7-18 RESULT 판정 §3-1)
```
"""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any, Optional

ANCHOR: dict[str, str] = {  # 결과를 본 공식 실행(2026-12-15 KST · 실행 직후 등록)
    "run": "20261215T050936Z_472c1ac8",
    "run_json_sha256": "e163e7011e4b31f60330fc65e2069eda1e8abda58ad3a843406b426348a8aed9",
}
PRINCIPAL, STEP, LEVELS, DAYS, WAIT, TREND = 10_000_000, 2, 10, 10, 5, 60
SPLIT = "2024-01-01"
CHOICES = ("hold", "wait", "trend", "grid")
BUY_R, SELL_R = Fraction(1002, 1000), Fraction(998, 1000)
F0 = Fraction(0)
P01 = "state/ml/research/poc8_01/locks/20261209T071329Z_785e87a0/"
P03 = "state/ml/research/poc8_03/"
R03 = P03 + "report_20261214T125917Z_0791ffc0/"
REL = {
    "rows": P01 + "run/rows.json",
    "kospi": P01 + "kospi_used.json",
    "stages": R03 + "stages.json",
    "dist": R03 + "distribution.json",
    "daily": R03 + "daily.json",
    "plan03": P03 + "plan.json",
}
SHA = {
    "rows": "8ff6f75991eb25c2f5b35138b3f0ca668558d247aff9c34df7684535acfc6a80",
    "kospi": "051b30162d58fb93e459133ce80ec8bee5734fae162fed16963400ef13a2632a",
    "stages": "4447963c325b030b0224a9918a5ee9f54777a41ad98ec303b739cca686fda485",
    "dist": "a000658efbd940e3bb8e3f324a081a6662ef25e50b813f5e35c34ab14d1f96bc",
    "daily": "6597fe6881e8b6d7c963379142714df0a10148fa26244ff8210e9b3e47237028",
    "plan03": "52ef54d3cdc107fdfb518329df3dba38ccaa58fa7b88d23aef771613f116f40f",
}
SEALED_DB = Path("state/ml/research/krx_etf_universe.sqlite")
SEALED_FILE = "fe3022e98d861beb70ead529c7efc678f5197eb20a754af48541f221656dacf2"
SEALED_CONTENT = "c1a877762b9b1f296365801030641c86bc4508f4c2643f1a6793e39119f9bb4c"
VERSION, TICKER = "krx_etf_universe_v1", "069500"
PXF = ("TDD_OPNPRC", "TDD_HGPRC", "TDD_LWPRC", "TDD_CLSPRC")


class VerifyStop(Exception):
    """독립 검산이 입력을 믿을 수 없을 때(입력 확인 필요)."""


# ── 읽기 ──────────────────────────────────────────────────────────────────────────


def short(text: str, n: int = 160) -> str:
    """기록 · 메시지 글 — 길이 제한 · UTF-8 로 못 쓰는 글자는 \\u 표기."""
    text = text.encode("utf-8", "backslashreplace").decode("utf-8")
    return text if len(text) <= n else text[:n] + f"…(+{len(text) - n}자)"


def _stop(why: str) -> Any:
    raise VerifyStop(f"입력 확인 필요: {why}")


def _pairs(items: list) -> dict:
    out: dict = {}
    for k, v in items:
        out[k] = v if k not in out else _stop(f"JSON 같은 칸 두 번 {short(str(k), 40)}")
    return out


def _real(x: str) -> float:
    v = float(x)
    return v if math.isfinite(v) else _stop(f"실수 범위 밖 {x[:40]}")


def strict(data: bytes, exact: bool = False) -> Any:
    """엄격 JSON — UTF-8 · NaN · Infinity · 범위 밖 실수 · 같은 칸 두 번 · 너무 긴 정수 · 깊은 중첩 = 멈춤.
    `exact` = 소수를 Decimal 로(코스피 1/100 단위 확인용)."""
    try:
        return json.loads(
            data.decode("utf-8"),
            parse_constant=lambda x: _stop(f"JSON 수 아님 {x}"),
            parse_float=Decimal if exact else _real,
            object_pairs_hook=_pairs,
        )
    except (UnicodeDecodeError, ValueError, RecursionError) as e:
        raise VerifyStop(f"입력 확인 필요: JSON 형식 {short(str(e))}") from e


def pinned(path: Path, want: str) -> bytes:
    p = Path(path)
    data = p.read_bytes() if p.is_file() else _stop(f"파일 없음 {p}")
    ok = hashlib.sha256(data).hexdigest() == want
    return data if ok else _stop(f"해시 다름 {p.name}")


def _file_sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _price(v: Any) -> Optional[int]:
    s = v.replace(",", "").strip() if isinstance(v, str) else ""
    return int(s) if s.isascii() and s.isdigit() and int(s) > 0 else None


def sealed(db: Path) -> tuple[list[str], dict]:
    """봉인 KRX 직접 읽기 — 파일 해시(앞 · 뒤) · 봉인 상태 · 내용 해시를 이 모듈이 계산."""
    db = Path(db)
    if not db.is_file() or _file_sha(db) != SEALED_FILE:
        _stop("봉인 KRX 파일 해시 다름")
    con = sqlite3.connect(f"file:{db.resolve()}?mode=ro&immutable=1", uri=True)
    try:
        q = "SELECT status, content_sha256 FROM krx_dataset_version WHERE version_id=?"
        status, stored = con.execute(q, (VERSION,)).fetchone()
        q = "SELECT m.bas_dd, r.payload_sha256 FROM krx_dataset_member m JOIN "
        q += "krx_raw_response r ON r.response_id = m.response_id "
        mem = con.execute(q + "WHERE m.version_id=? ORDER BY m.bas_dd", (VERSION,))
        mem = mem.fetchall()
        q = "SELECT d.bas_dd, d.row_json FROM krx_etf_daily_raw d JOIN krx_dataset_member"
        q += " m ON m.response_id = d.response_id WHERE m.version_id=? AND d.isu_cd=?"
        rows = con.execute(q, (VERSION, TICKER)).fetchall()
    finally:
        con.close()
    text = "".join(f"{d}|{h}\n" for d, h in mem).encode("utf-8")
    digest = hashlib.sha256(text).hexdigest()
    if (status, stored, digest) != ("SEALED", SEALED_CONTENT, SEALED_CONTENT):
        _stop("봉인 상태 · 내용 해시 다름")
    if _file_sha(db) != SEALED_FILE:
        _stop("읽는 동안 봉인 KRX 파일이 바뀜")
    px: dict[str, Any] = {}
    for b, row in rows:
        d = f"{b[:4]}-{b[4:6]}-{b[6:]}"
        r = strict(row.encode("utf-8")) if d not in px else _stop(f"봉인 같은 날 {d}")
        p = [_price(r.get(f)) for f in PXF]
        ok = None not in p and p[2] <= min(p[0], p[3]) and p[1] >= max(p[0], p[3])
        px[d] = p if ok else None
    return [f"{d[:4]}-{d[4:6]}-{d[6:]}" for d, _ in mem], px


def load(base: Path, db: Path = SEALED_DB) -> dict:
    src = {k: strict(pinned(Path(base) / REL[k], SHA[k]), k == "kospi") for k in REL}
    src["cal"], src["px"] = sealed(Path(base) / db)
    return src


# ── 주 · 입력 다시 세우기 ─────────────────────────────────────────────────────────


def rebuild(src: dict) -> tuple[list[dict], list[dict]]:
    box = [r["j"] for r in src["rows"]["rows"] if r["regime"] == "box"]
    st, win = {r["j"]: r for r in src["stages"]["rows"]}, src["dist"]["windows"]
    keep, held = [], []
    for j in box:
        s, w = st[j], win[j]
        if s["s2"] is not True:
            _stop(f"③ 아님 {j}")
        if s["s3"] is True and s["dist"] == "사건 없음" == w["status"]:
            keep.append(j)
        elif s["s3"] is False and s["dist"] == "분배락" == w["status"] and w["why"]:
            held.append({"j": j, "ex": list(w["why"])})
        else:
            _stop(f"④ 기록이 서로 다름 {j}")
    cal, px = src["cal"], src["px"]
    at = {d: i for i, d in enumerate(cal)}
    sp = {j: cal[at[j] + 1 : at[j] + 1 + DAYS] for j in keep}  # noqa: E203
    k = []
    for r in src["kospi"]["rows"]:
        c = Decimal(r[1]) * 100
        k.append(int(c) if c == c.to_integral_value() else _stop(f"코스피 {r[0]}"))
    kat = {r[0]: i for i, r in enumerate(src["kospi"]["rows"])}
    weeks = []
    for j in keep:
        dd = sp[j]
        if len(dd) != DAYS or any(px.get(d) is None for d in (j, *dd)):
            _stop(f"평가일 · 가격 칸 {j}")
        ev, marks = {}, []
        for name, t in (("j", j), ("d5", dd[WAIT - 1])):
            x = kat[t] if kat.get(t, -1) >= TREND - 1 else _stop(f"코스피 60일 {t}")
            total = sum(k[x - TREND + 1 : x + 1])  # noqa: E203
            ev[name] = [t, k[x], total]
            marks.append(TREND * k[x] > total)
        lap = [[o, len(set(dd) & set(sp[o]))] for o in keep if o != j]
        w = {"j": j, "period": "pre2024" if j < SPLIT else "post2024"}
        w.update(base=px[j][3], days=[[d, *px[d]] for d in dd], trend=marks)
        weeks.append({**w, "kospi": ev, "overlap": [x for x in lap if x[1]]})
    return weeks, held


# ── 재생(POC7-17 판정 V2 §1 문장대로) ─────────────────────────────────────────────


def money(x: Fraction) -> str:
    m = Fraction(x) * 1000
    n = m.numerator if m.denominator == 1 else _stop(f"1/1000원 아래 금액 {x}")
    return f"{'-' if n < 0 else ''}{abs(n) // 1000}.{abs(n) % 1000:03d}"


def plan(base: int, step: int, levels: int, budget: int) -> list[dict]:
    out, prev = [], base
    for k in range(1, levels + 1):
        raw = Fraction(base * (100 - step * k), 100)
        t = 1 if raw < 2000 else 5
        buy = math.floor(raw / t) * t
        qty = budget * 1000 // (levels * buy * 1002)
        out.append(
            {"k": k, "buy": buy, "sell": prev, "qty": qty, "need": qty * buy * BUY_R}
        )
        prev = buy
    return out


def _past(side: str, price: int, v: int) -> bool:
    return v < price if side == "buy" else v > price


class Book:
    """한 계좌 — 차수마다 하루 한 번 시가 → 장중 순서로 본다."""

    def __init__(self, lines: list[dict], budget: int) -> None:
        self.lines, self.cash = lines, Fraction(budget)
        self.st = [{"held": False, "cost": F0, "real": F0, "trips": 0} for _ in lines]
        self.fills: list[tuple[str, list]] = []
        self.notes: list[tuple[str, list]] = []

    def note(self, day, k, kind, side, price, at) -> None:
        self.notes.append((day, [kind, k, side, price, at]))

    def trade(self, day: str, i: int, side: str, px: int, order: str, at: str) -> bool:
        ln, t = self.lines[i], self.st[i]
        row = [side, ln["k"], order, at, ln[side], px, ln["qty"]]
        if side == "buy":
            cost = ln["qty"] * px * BUY_R
            if cost > self.cash:
                self.note(day, ln["k"], "cash_short", "buy", ln["buy"], at)
                return False
            self.cash -= cost
            t.update(held=True, cost=cost)
            row += [money(cost), None]
        else:
            got = ln["qty"] * px * SELL_R
            gain = got - t["cost"]
            self.cash += got
            t.update(held=False, cost=F0, real=t["real"] + gain, trips=t["trips"] + 1)
            row += [money(got), money(gain)]
        self.fills.append((day, row))
        return True

    def day(self, bar: list) -> None:
        d, o, h, lo, _c = bar
        for i, ln in enumerate(self.lines):
            held, k = self.st[i]["held"], ln["k"]
            side, other = ("sell", "buy") if held else ("buy", "sell")
            price, oprice = ln[side], ln[other]
            far, back = (h, lo) if held else (lo, h)
            if _past(
                side, price, o
            ):  # 시가 체결 → 반대 주문 그날 1회 → 그다음은 미확인
                if not self.trade(d, i, side, o, "pre_open", "open"):
                    continue
                if _past(other, oprice, back):
                    ok = self.trade(d, i, other, oprice, "after_open_fill", "intraday")
                    if ok and _past(side, price, far):
                        self.note(d, k, "unknown_order", side, price, "intraday")
                elif back == oprice:
                    self.note(d, k, "price_touch", other, oprice, "intraday")
            elif _past(side, price, far):  # 장중 체결 → 반대 가격도 지났으면 미확인
                ok = self.trade(d, i, side, price, "pre_open", "intraday")
                if ok and _past(other, oprice, back):
                    self.note(d, k, "unknown_order", other, oprice, "intraday")
            elif o == price or far == price:  # 같은 값만 = 대기
                at = "open" if o == price else "intraday"
                self.note(d, k, "price_touch", side, price, at)


def _finish(vals: list, end, real, left, trades: int, budget: int) -> dict:
    pnl = end - budget
    if real + left != pnl:
        raise VerifyStop("실현 + 남은 보유 ≠ 종료액 − 원금")
    peak, low = Fraction(budget), F0
    for v in (*vals, end):
        peak = max(peak, v)
        low = min(low, (v - peak) / peak)
    out = {"end": money(end), "pnl": money(pnl), "ret": str(pnl / budget)}
    out.update(mdd=str(low), trades=trades, realized=money(real))
    return {**out, "remaining": money(left)}


def grid(base: int, bars: list, step=STEP, levels=LEVELS, budget=PRINCIPAL) -> dict:
    lines = plan(base, step, levels, budget)
    bk, days, vals, eod = Book(lines, budget), [], [], []
    for bar in bars:
        bk.day(bar)
        d, on = bar[0], [t["held"] for t in bk.st]
        qty = sum(ln["qty"] for ln, x in zip(lines, on) if x)
        vals.append(bk.cash + qty * bar[4])
        eod.append((bk.cash, d, sum(on)))
        row = {"day": d, "fills": [r for x, r in bk.fills if x == d]}
        row["notes"] = [r for x, r in bk.notes if x == d]
        row.update(cash=money(bk.cash), held=sum(on), qty=qty, value=money(vals[-1]))
        days.append(row)
    if any(n[0] == "cash_short" for _, n in bk.notes):
        raise VerifyStop("사팔 현금 부족 기록")
    c = bars[-1][4]
    val = [ln["qty"] * c * SELL_R if t["held"] else F0 for ln, t in zip(lines, bk.st)]
    left = [v - t["cost"] for v, t in zip(val, bk.st)]
    real = sum((t["real"] for t in bk.st), F0)
    out = _finish(vals[:-1], bk.cash + sum(val), real, sum(left), len(bk.fills), budget)
    low, sides = min(eod, key=lambda x: x[0]), {r[0] for _, r in bk.fills}
    out["days"] = days
    out["plan"] = [
        [x["k"], x["buy"], x["sell"], x["qty"], money(x["need"])] for x in lines
    ]
    out["tranches"] = [
        {"k": ln["k"], "trips": t["trips"], "realized": money(t["real"])}
        | {"held": t["held"], "cost": money(t["cost"]), "remaining": money(x)}
        for ln, t, x in zip(lines, bk.st, left)
    ]
    out["unknown"] = len({(x, n[1]) for x, n in bk.notes if n[0] == "unknown_order"})
    out["touch"] = sum(n[0] == "price_touch" for _, n in bk.notes)
    out["max_held"] = max(x[2] for x in eod)
    out["full_days"] = [x[1] for x in eod if x[2] == levels]
    out["min_cash"] = [money(low[0]), low[1]]
    out["zero_days"] = [x[1] for x in eod if x[0] == 0]
    out["group"] = "sold" if "sell" in sides else ("buy_only" if sides else "none")
    return out


def simple(bars: list, acts: dict[int, str]) -> dict:
    cash, qty, cost, real, n = Fraction(PRINCIPAL), 0, F0, F0, 0
    days, vals = [], []
    for i, (d, o, _h, _lo, c) in enumerate(bars):
        did = []
        if acts.get(i) == "buy" and qty == 0:
            q = int(cash * 1000) // (o * 1002)
            if q:
                paid = q * o * BUY_R
                cash, qty, cost = cash - paid, q, paid
                did.append(["buy", o, q, money(paid), None])
        elif acts.get(i) == "sell" and qty:
            got = qty * o * SELL_R
            real += got - cost
            did.append(["sell", o, qty, money(got), money(got - cost)])
            cash, qty, cost = cash + got, 0, F0
        n += len(did)
        vals.append(cash + qty * c)
        row = {"day": d, "trades": did, "cash": money(cash), "qty": qty}
        days.append({**row, "value": money(vals[-1])})
    left = qty * bars[-1][4] * SELL_R
    out = _finish(vals[:-1], cash + left, real, left - cost, n, PRINCIPAL)
    return {**out, "days": days}


def plan_acts(name: str, s0: bool, s1: bool) -> dict[int, str]:
    if name in ("hold", "wait"):
        return {0 if name == "hold" else WAIT: "buy"}
    out = {0: "buy"} if s0 else {}
    if s1 != s0:
        out[WAIT] = "sell" if s0 else "buy"
    return out


def _view(bk: Book, d: str) -> dict[int, dict]:
    v: dict[int, dict] = {}
    for key, items in (("fills", bk.fills), ("notes", bk.notes)):
        for x, r in items:
            if x == d:
                v.setdefault(r[1], {"fills": [], "notes": []})[key].append(r)
    return v


def q1(w: dict) -> tuple[list, list]:
    """호가 단위 밖 고가 날 — 같은 앞 날짜 + 그날 원고가 / 5원 내림 고가로 각각 재생해 그날만 비교."""
    lines, cells, hits = plan(w["base"], STEP, LEVELS, PRINCIPAL), [], []
    for i, bar in enumerate(w["days"]):
        d, o, h, lo, c = bar
        if h < 2000 or h % 5 == 0:
            continue
        cut = h - h % 5
        cells.append([w["j"], i + 1, d, h, cut])
        views = []
        for last in (bar, [d, o, cut, lo, c]):
            bk = Book(lines, PRINCIPAL)
            for b in w["days"][:i] + [last]:
                bk.day(b)
            views.append(_view(bk, d))
        a, z = views
        for k in sorted(set(a) | set(z)):
            x, y = (v.get(k, {"fills": [], "notes": []}) for v in (a, z))
            if x == y:
                continue
            ux, uy = (
                [n for n in v["notes"] if n[0] == "unknown_order"] for v in (x, y)
            )
            kind = "unknown_only" if ux != uy else "other"
            hit = {"j": w["j"], "d": i + 1, "day": d, "k": k, "high": h, "floor": cut}
            hit.update(line=lines[k - 1]["sell"])
            hit["type"] = "fill" if x["fills"] != y["fills"] else kind
            hits.append({**hit, "raw": x, "floored": y})
    return cells, hits


# ── 집계(계산 쪽과 같은 칸 · 같은 순서) ─────────────────────────────────────────────


def _avg(xs: list) -> Optional[Fraction]:
    return sum(xs, F0) / len(xs) if xs else None


def _st(x: Optional[Fraction]) -> Optional[str]:
    return None if x is None else str(x)


def _sg(x: Optional[Fraction]) -> Optional[int]:
    return None if x is None else (x > 0) - (x < 0)


def _ct(xs: list) -> list[int]:
    return [sum(x > 0 for x in xs), sum(x == 0 for x in xs), sum(x < 0 for x in xs)]


def _df(rows: list, n: str = "hold") -> list[Fraction]:
    return [Fraction(r["diff"][n]) for r in rows]


def _tab(rows: list) -> Optional[dict]:
    if not rows:
        return None
    out = {}
    for n in CHOICES:
        c = [r["choices"][n] for r in rows]
        h = [Fraction(r["choices"]["hold"]["ret"]) for r in rows]
        vs = _ct([Fraction(x["ret"]) - y for x, y in zip(c, h)])
        out[n] = {k: _st(_avg([Fraction(x[k]) for x in c])) for k in ("ret", "mdd")}
        out[n]["trades"] = _st(_avg([Fraction(x["trades"]) for x in c]))
        out[n]["vs_hold"] = None if n == "hold" else vs
    return out


def _avg_d(rows: list, n: str = "hold") -> dict:
    return {"weeks": len(rows), "diff": _st(_avg(_df(rows, n)))}


def recompute(weeks: list[dict], held: list[dict]) -> tuple[list[dict], dict]:
    rows, cells, hits = [], [], []
    for w in weeks:
        ch = {n: simple(w["days"], plan_acts(n, *w["trend"])) for n in CHOICES[:3]}
        ch["grid"] = grid(w["base"], w["days"])
        c, h = q1(w)
        cells, hits = cells + c, hits + h
        g = Fraction(ch["grid"]["ret"])
        row = {k: w[k] for k in ("j", "period", "base")}
        row.update(bars=w["days"], trend=w["trend"], kospi=w["kospi"])
        row.update(overlap=w["overlap"], choices=ch)
        row["diff"] = {n: str(g - Fraction(ch[n]["ret"])) for n in CHOICES[:3]}
        rows.append(row)
    G = [r["choices"]["grid"] for r in rows]
    hold = [r["choices"]["hold"] for r in rows]
    clean = [r for r, g in zip(rows, G) if g["unknown"] == 0]
    a, s = _avg(_df(rows)), _avg(_df(clean))
    three = {
        k: [r for r, g in zip(rows, G) if g["group"] == k]
        for k in ("none", "buy_only", "sold")
    }
    hp = [Fraction(r["choices"]["hold"]["pnl"]) for r in three["none"]]
    cash = {k: _avg_d(v) for k, v in three.items()}
    loss, gain = [x for x in hp if x < 0], [x for x in hp if x > 0]
    cash["none"]["hold_loss"] = [len(loss), money(sum(loss, F0))]
    cash["none"]["hold_gain"] = [len(gain), money(sum(gain, F0))]
    cash["none"]["hold_zero"] = sum(x == 0 for x in hp)
    lows = [
        (Fraction(g["min_cash"][0]), r["j"], g["min_cash"][1]) for r, g in zip(rows, G)
    ]
    lo = min(lows, key=lambda x: x[0])
    wi = min(range(len(rows)), key=lambda i: Fraction(rows[i]["diff"]["hold"]))
    w, wg = rows[wi], G[wi]
    pairs = sorted([r["j"], o, n] for r in rows for o, n in r["overlap"] if r["j"] < o)
    parts = {"pre2024": [r for r in rows if r["period"] == "pre2024"]}
    parts["post2024"] = [r for r in rows if r["period"] == "post2024"]
    parts["unknown"] = [r for r, g in zip(rows, G) if g["unknown"] > 0]
    parts["clean"] = clean
    won = [Fraction(g["pnl"]) - Fraction(x["pnl"]) for g, x in zip(G, hold)]
    rv = sum(Fraction(g["realized"]) > 0 and Fraction(g["pnl"]) < 0 for g in G)
    worst = {"j": w["j"], "diff": w["diff"]["hold"], "grid_pnl": wg["pnl"]}
    worst.update(hold_pnl=w["choices"]["hold"]["pnl"], realized=wg["realized"])
    worst.update({k: wg[k] for k in ("remaining", "max_held", "unknown")})
    types = {}
    for t in ("fill", "unknown_only", "other"):
        mine = [x for x in hits if x["type"] == t]
        types[t] = {"hits": len(mine), "weeks": sorted({x["j"] for x in mine})}
    res = {"weeks": len(rows), "held": held}
    res["overlap"] = {"pairs": pairs, "weeks": len({x for p in pairs for x in p[:2]})}
    res["table"] = _tab(rows)
    res["lead"] = {"diff": _st(a), "sign": _sg(a), "won": _st(_avg(won))}
    res["lead"]["unknown_weeks"] = len(rows) - len(clean)
    res["sub"] = {"weeks": len(clean), "table": _tab(clean), "diff": _st(s)}
    res["sub"].update(sign=_sg(s), note=not clean or _sg(s) != _sg(a))
    res["cash_side"] = cash
    res["realized_vs_total"] = {"realized_plus_total_minus": rv}
    res["realized_vs_total"]["full_weeks"] = sum(bool(g["full_days"]) for g in G)
    res["realized_vs_total"]["min_cash"] = [money(lo[0]), lo[1], lo[2]]
    res["realized_vs_total"]["zero_weeks"] = sum(bool(g["zero_days"]) for g in G)
    res["worst"] = worst
    res["groups"] = {k: _avg_d(v) for k, v in parts.items()}
    res["vs_others"] = {
        n: {"diff": _st(_avg(_df(rows, n))), "tally": _ct(_df(rows, n))}
        for n in ("wait", "trend")
    }
    q = {"cells": [list(x) for x in sorted({(c[2], c[3], c[4]) for c in cells})]}
    q.update(windows=[[c[0], c[1]] for c in cells], hits=hits, types=types)
    res["q1"] = {**q, "weeks": sorted({x["j"] for x in hits})}
    return rows, res


# ── 대조 ──────────────────────────────────────────────────────────────────────────


KINDS = ((bool, "bool"), (int, "int"), (float, "float"), (str, "str"))
KINDS += ((list, "list"), (dict, "dict"))


def _kind(x: Any) -> str:
    """JSON 종류(참거짓을 정수보다 먼저 · 그 밖의 파이썬 종류는 이름 그대로 = 어떤 JSON 과도 다름)."""
    if x is None:
        return "null"
    return next((n for t, n in KINDS if type(x) is t), f"python:{type(x).__name__}")


def _same(a: Any, b: Any, path: str, bad: list[str]) -> None:
    ka, kb = _kind(a), _kind(b)
    if ka != kb:
        bad.append(f"{path} 종류 다름 {ka} ≠ {kb}")
    elif ka == "dict" and set(a) != set(b):
        gap = sorted(short(str(k), 40) for k in set(a) ^ set(b))
        bad.append(f"{path} 칸 다름 {gap[:10]}")
    elif ka == "dict":
        for k in a:
            _same(a[k], b[k], f"{path}.{k}", bad)
    elif ka == "list" and len(a) != len(b):
        bad.append(f"{path} 길이 다름 {len(a)} ≠ {len(b)}")
    elif ka == "list":
        for i, (x, y) in enumerate(zip(a, b)):
            _same(x, y, f"{path}[{i}]", bad)
    elif ka == "float":
        ok = math.isfinite(a) and math.isfinite(b) and a == b
        if not (ok and math.copysign(1.0, a) == math.copysign(1.0, b)):
            bad.append(f"{path} {short(repr(a))} ≠ {short(repr(b))}")
    elif a != b:
        bad.append(f"{path} {short(repr(a))} ≠ {short(repr(b))}")


def diff_tree(a: Any, b: Any, path: str) -> list[str]:
    """다른 곳 목록(빈 목록 = 같음) — 칸 이름 · 길이 · JSON 종류 · 값(정수는 실수로 바꾸지 않음)."""
    bad: list[str] = []
    _same(a, b, path, bad)
    return bad
