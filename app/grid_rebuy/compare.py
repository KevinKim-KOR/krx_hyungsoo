"""POC8-05 계산 쪽 — A 분할 매수 후 보유를 새로 계산하고 B = POC8-04 공식 사팔 장부와 짝짓는다.

```text
입력    POC8-04 공식 실행 run.json(고정값) → config · weeks · result 해시 · 최종 검산 MATCH 기록 · 봉인 KRX
A       같은 단계표 · 원가격 일봉 · 차수마다 첫 매수 한 번(시가 < 매수선 → 시가 · 저가 < 매수선 → 매수선
        · 같은 값 = 대기) · 팔지 않음 · 현금 이자 0
B       POC8-04 공식 `grid` 장부 그대로(다시 계산하지 않음 · 검산에서만 독립 재현과 대조)
대조    매도 한 건 ↔ 같은 차수 바로 다음 매수(재매수) 또는 같은 수량 D10 순평가액(미재매수) · 합 = 주마다 B − A
```
PLAN V1 §3 · §8 · 설계자 PLAN 판정(2026-12-15). 금액 = Decimal 정확값(1/1000원) · 비율 · 평균 = 분수.
"""

from __future__ import annotations

from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any, Optional, Sequence

from app.box_grid import compare as C4
from app.grid_paper.plan import BUY_RATE, SELL_RATE, make_plan

CheckRequired = C4.CheckRequired
money = C4.money
PRINCIPAL, STEP, LEVELS, DAYS = C4.PRINCIPAL, C4.STEP, C4.LEVELS, C4.DAYS
R04 = Path("state/ml/research/poc8_04")
RUN04 = "20261215T050936Z_472c1ac8"
D04 = R04 / RUN04
REL = {
    "run04": D04 / "run.json",
    "config04": D04 / "config.json",
    "weeks04": D04 / "weeks.json",
    "result04": D04 / "result.json",
    "verify04": R04 / "verify_20261215T054712Z_4f87edea.json",
}
SHA = {
    "run04": "e163e7011e4b31f60330fc65e2069eda1e8abda58ad3a843406b426348a8aed9",
    "config04": "a9111f5fe986046faf66a05d4b11c602a52b944d18a3121eef17cec5d25c3d21",
    "weeks04": "bb12d26c3d7a9e97d25ec45bd2b4bd65b01df7f347a1d8c3f8fe9bf2fbf0ea2a",
    "result04": "34f4d97d6e4da03f6c7057b0967c0ad14bd1a92ff7f550bbe3d92d50f51fa3d5",
    "verify04": "95785e585ff020edb94d0103f615d3d735086d3153b433efdd4e7e84a9fa7d3e",
}
PINS = {k: (REL[k], SHA[k]) for k in REL}
FILES04 = {
    "config.json": "config04",
    "weeks.json": "weeks04",
    "result.json": "result04",
}
DB = Path("state/ml/research/krx_etf_universe.sqlite")
WEEKS, UNKNOWN_WEEKS, MIN_CLEAN_SOLD = 30, 4, 5
GROUPS = {"none": 14, "buy_only": 7, "sold": 9}
LABEL = {"sell": "매도 순서 미확인", "buy": "재매수 순서 미확인"}
D0, F0 = Decimal(0), Fraction(0)


# ── 입력(손익 전) ─────────────────────────────────────────────────────────────────
def read_inputs(base: Path, db: Path = DB) -> dict[str, Any]:
    """POC8-04 기록 = 파일마다 한 번 읽은 바이트로 해시 확인 · 봉인 KRX = 앞뒤 확인(POC8-04 함수)."""
    src = C4.read_sources(base, PINS)
    cal, px, info = C4.read_sealed(Path(base) / db)
    return {**src, "cal": list(cal), "px": px, "sealed": info}


def _first_b(g: dict) -> dict[int, list]:
    out: dict[int, list] = {}
    for d in g["days"]:
        for f in d["fills"]:
            if f[0] == "buy" and f[1] not in out:
                out[f[1]] = [d["day"], *f]
    return out


def b_contract(r: dict) -> list[str]:
    """B 체결 기록 — 차수별 매수 → 매도 교대 · 수량 · 계획가 · 체결가 범위 · 금액 정확값 · 집단 · 항등식."""
    g, j, bad = r["choices"]["grid"], r["j"], []
    lines, bars = {x[0]: x for x in g["plan"]}, {b[0]: b for b in r["bars"]}
    held, cost, n = {k: False for k in lines}, {k: D0 for k in lines}, 0
    for d in g["days"]:
        b = bars.get(d["day"])
        for f in d["fills"]:
            n += 1
            side, k, _o, _at, plan_px, px, qty, amt, gain = f
            ln, buy = lines.get(k), side == "buy"
            ok = ln is not None and b is not None and side in ("buy", "sell")
            ok = (
                ok
                and held[k] != buy
                and qty == ln[3]
                and plan_px == ln[1 if buy else 2]
            )
            ok = ok and b[3] <= px <= b[2] and (px <= ln[1] if buy else px >= ln[2])
            rate = BUY_RATE if buy else SELL_RATE
            ok = ok and amt == money(qty * Decimal(px) * rate)
            ok = ok and gain == (None if buy else money(Decimal(amt) - cost[k]))
            if not ok:
                bad.append(f"B 체결 기록 형식 {j} {d['day']} 차수 {k}")
                return bad
            held[k], cost[k] = buy, Decimal(amt) if buy else D0
    sold = any(f[0] == "sell" for d in g["days"] for f in d["fills"])
    if (g["group"], g["trades"]) != (
        "sold" if sold else ("buy_only" if n else "none"),
        n,
    ):
        bad.append(f"B 집단 · 매매 횟수 다름 {j}")
    pnl = Decimal(g["pnl"])
    if (
        Decimal(g["realized"]) + Decimal(g["remaining"]) != pnl
        or Decimal(g["end"]) - PRINCIPAL != pnl
    ):
        bad.append(f"B 실현 + 남은 보유 ≠ 종료 − 원금 {j}")
    return bad


def check_inputs(src: dict) -> list[str]:
    """POC8-04 기록 사슬 · 30주 · 원가격 = 봉인 KRX · 단계표 재계산 · B 체결 기록 · 집단 수."""
    bad, run, v4 = [], src["run04"], src["verify04"]
    files = run.get("files") if isinstance(run, dict) else None
    want = {n: SHA[k] for n, k in FILES04.items()}
    same = isinstance(files, dict) and all(files.get(n) == h for n, h in want.items())
    if not same or (run.get("id"), run.get("status")) != (RUN04, "OK"):
        bad.append("POC8-04 run.json 의 실행 id · 파일 해시가 고정값과 다름")
    v4f = (v4.get("files") if isinstance(v4, dict) else None) or {}
    pair = (v4.get("status"), v4.get("run"), v4.get("problems"))
    hashes = [v4f.get("run.json")] + [v4f.get(n) for n in FILES04]
    if pair != ("MATCH", RUN04, []) or hashes != [SHA["run04"]] + list(want.values()):
        bad.append("POC8-04 최종 검산 기록이 고정 실행의 MATCH 가 아님")
    rows, cal, px = src["weeks04"]["rows"], src["cal"], src["px"]
    if len(rows) != WEEKS or [r["j"] for r in rows] != src["config04"]["counts"]["j"]:
        bad.append("POC8-04 30주 판단일 목록이 설정 기록과 다름")
    at = {d: i for i, d in enumerate(cal)}
    for r in rows:
        j, i = r["j"], at.get(r["j"], -1)
        days = cal[i + 1 : i + 1 + DAYS] if i >= 0 else []  # noqa: E203
        bars = [[d, *px[d]] for d in days if px.get(d)]
        if px.get(j) is None or r["base"] != px[j][3] or r["bars"] != bars:
            bad.append(f"원가격 · 평가일이 봉인 KRX 와 다름 {j}")
        elif len(bars) != DAYS:
            bad.append(f"평가일 수 다름 {j}")
        lines = make_plan(r["base"], STEP, LEVELS, PRINCIPAL).lines
        mine = [[x.k, x.buy, x.sell, x.qty, money(x.need)] for x in lines]
        if mine != r["choices"]["grid"]["plan"]:
            bad.append(f"단계표 다시 계산 다름 {j}")
        bad += b_contract(r)
    grp = {g: sum(r["choices"]["grid"]["group"] == g for r in rows) for g in GROUPS}
    unk = sum(r["choices"]["grid"]["unknown"] > 0 for r in rows)
    if grp != GROUPS or unk != UNKNOWN_WEEKS:
        bad.append(f"POC8-04 집단 · 미확인 주 수 다름 {grp} · {unk}")
    return bad


def b_known(src: dict) -> list[str]:
    """POC8-04 에 이미 공개된 값만(B · 바로 보유 · 겹침) — result.json 과 같은지(손익 계산 전)."""
    rows, t4 = src["weeks04"]["rows"], src["result04"]["table"]
    bad = []
    for k in ("ret", "mdd", "trades"):
        x = sum((Fraction(r["choices"]["grid"][k]) for r in rows), F0) / len(rows)
        bad += [f"B 평균 {k} 가 POC8-04 result.json 과 다름"] * (
            str(x) != t4["grid"][k]
        )
    h = sum((Fraction(r["choices"]["hold"]["mdd"]) for r in rows), F0) / len(rows)
    bad += ["바로 보유 평균 낙폭이 POC8-04 result.json 과 다름"] * (
        str(h) != t4["hold"]["mdd"]
    )
    pairs = sorted([r["j"], o, k] for r in rows for o, k in r["overlap"] if r["j"] < o)
    ov = {"pairs": pairs, "weeks": len({x for p in pairs for x in p[:2]})}
    return bad + ["평가 기간 겹침이 POC8-04 와 다름"] * (
        ov != src["result04"]["overlap"]
    )


def pre_counts(src: dict) -> dict:
    """`count` — 손익 없는 수만(주 · 집단 · 미확인 · 26주 매도 주 · 봉인 칸 · 첫 매수 300개 차수)."""
    bad = check_inputs(src) + b_known(src)
    if bad:
        raise CheckRequired(f"입력 확인 필요(손익 계산 전) {len(bad)}곳: {bad[:8]}")
    rows = src["weeks04"]["rows"]
    clean = [r for r in rows if r["choices"]["grid"]["unknown"] == 0]
    out = {"weeks": len(rows), "groups": dict(GROUPS), "unknown_weeks": UNKNOWN_WEEKS}
    out["clean_sold"] = sum(r["choices"]["grid"]["group"] == "sold" for r in clean)
    out["unknown_sold"] = GROUPS["sold"] - out["clean_sold"]
    out["cells"] = len(rows) + 4 * sum(len(r["bars"]) for r in rows)
    out["first_buys"] = count_first_buys(src)
    if out["clean_sold"] < MIN_CLEAN_SOLD:
        raise CheckRequired(
            f"미확인 없는 26주의 매도 주 {out['clean_sold']}주 < {MIN_CLEAN_SOLD}"
        )
    return out


def first_buys(plan: Sequence[Sequence], bars: Sequence[Sequence]) -> dict[int, tuple]:
    """A 첫 매수(차수마다 한 번) — 엄격 비교: 시가 < 매수선 → 시가 · 아니면 저가 < 매수선 → 매수선."""
    out = {}
    for k, buy, _sell, qty, _need in plan:
        for d, o, _h, lo, _c in bars:
            if o < buy or lo < buy:
                out[k] = (
                    d,
                    o if o < buy else buy,
                    qty,
                    "open" if o < buy else "intraday",
                )
                break
    return out


def count_first_buys(src: dict) -> int:
    """`count` — 300개 차수의 미매수 여부 · 첫 매수 날짜 · 가격 · 수량만 대조(금액 없음)."""
    same = 0
    for r in src["weeks04"]["rows"]:
        g = r["choices"]["grid"]
        a, b = first_buys(g["plan"], r["bars"]), _first_b(g)
        for k, *_ in g["plan"]:
            x, y = a.get(k), b.get(k)
            same += (x is None and y is None) or (
                x is not None and y is not None and list(x[:3]) == [y[0], y[6], y[7]]
            )
    return same


# ── A 장부 · 매도별 대조 ──────────────────────────────────────────────────────────
def finish(vals: Sequence[Decimal], end: Decimal, real: Decimal, left: Decimal, n: int):
    pnl = end - PRINCIPAL
    if real + left != pnl:
        raise CheckRequired("A 실현 손익 + 남은 보유 순평가 손익 ≠ 종료액 − 원금")
    peak, low = Decimal(PRINCIPAL), F0
    for v in (*vals, end):
        peak = max(peak, v)
        low = min(low, Fraction(v - peak) / Fraction(peak))
    out = {"end": money(end), "pnl": money(pnl), "ret": str(Fraction(pnl) / PRINCIPAL)}
    out.update(mdd=str(low), trades=n, realized=money(real))
    return {**out, "remaining": money(left)}


def split_hold(plan: Sequence[Sequence], bars: Sequence[Sequence]) -> dict:
    """A 일별 장부 — 평가액 = 현금 + 보유 주 × 종가(D1 ~ D10 · B 와 같은 정의) · 종료 = D10 순평가."""
    fb, cash, got = first_buys(plan, bars), Decimal(PRINCIPAL), {}
    days, vals = [], []
    for d, o, _h, lo, c in bars:
        fills, notes = [], []
        for k, buy, _sell, qty, _need in plan:
            x = fb.get(k)
            if x is not None and x[0] == d:
                cost = qty * Decimal(x[1]) * BUY_RATE
                if cost > cash:
                    raise CheckRequired(f"A 현금 부족 {d} 차수 {k} — 예상 밖이라 멈춤")
                cash, got[k] = cash - cost, (d, x[1], qty, cost)
                fills.append(
                    ["buy", k, "pre_open", x[3], buy, x[1], qty, money(cost), None]
                )
            elif k not in got and buy in (o, lo):
                notes.append(
                    ["price_touch", k, "buy", buy, "open" if o == buy else "intraday"]
                )
        qty_all = sum(x[2] for x in got.values())
        vals.append(cash + qty_all * c)
        row = {"day": d, "fills": fills, "notes": notes, "cash": money(cash)}
        days.append({**row, "held": len(got), "qty": qty_all, "value": money(vals[-1])})
    close = Decimal(bars[-1][4])
    val = {k: x[2] * close * SELL_RATE for k, x in got.items()}
    left = sum((val[k] - got[k][3] for k in got), D0)
    out = finish(vals[:-1], cash + sum(val.values(), D0), D0, left, len(got))
    out["buys"] = [[k, *got[k][:3], money(got[k][3])] for k in sorted(got)]
    return {**out, "days": days}


def ac1(r: dict, a: dict) -> list[str]:
    """AC1 — 첫 매수(날짜 · 체결 기록 전체 · 비용 포함 금액) · 매도 없는 주는 10일 장부 · 종료액까지 같음."""
    g, j, bad = r["choices"]["grid"], r["j"], []
    mine = {f[1]: [d["day"], *f] for d in a["days"] for f in d["fills"]}
    if mine != _first_b(g):
        bad.append(f"AC1 첫 매수가 A · B 에서 다름 {j}")
    if g["group"] != "sold":
        pick = [[x["cash"], x["qty"], x["value"]] for x in a["days"]]
        if pick != [[x["cash"], x["qty"], x["value"]] for x in g["days"]]:
            bad.append(f"AC1 매도 없는 주 일별 현금 · 수량 · 평가액 다름 {j}")
        if a["end"] != g["end"]:
            bad.append(f"AC1 매도 없는 주 종료액 다름 {j}")
    return bad


def sales(r: dict) -> tuple[list[dict], list[list]]:
    """매도별 대조 — 같은 차수 기록 순서 · 미확인 표시 = 판 보유를 연 매수 날 ~ 짝 날(양 끝 포함 · 근거표용)."""
    g, d10, close = r["choices"]["grid"], r["bars"][-1][0], r["bars"][-1][4]
    seq: dict[int, list] = {}
    marks: dict[int, list] = {}
    for d in g["days"]:
        for f in d["fills"]:
            seq.setdefault(f[1], []).append((d["day"], f))
        for n in d["notes"]:
            if n[0] == "unknown_order":
                marks.setdefault(n[1], []).append([d["day"], LABEL[n[2]]])
    out, used = [], set()
    for k in sorted(seq):
        lst = seq[k]
        for i, (day, f) in enumerate(lst):
            if f[0] != "sell":
                continue
            nxt = lst[i + 1] if i + 1 < len(lst) else None
            if nxt is not None:
                kind, to, to_px, other = "rebuy", nxt[0], nxt[1][5], Decimal(nxt[1][7])
            else:
                kind, to, to_px = "no_rebuy", d10, close
                other = f[6] * Decimal(close) * SELL_RATE
            opened = lst[i - 1][0]
            mk = [m for m in marks.get(k, []) if opened <= m[0] <= to]
            used.update((k, *m) for m in mk)
            row = {"k": k, "opened": opened, "sell_day": day, "sell_px": f[5]}
            row.update(qty=f[6], got=f[7], kind=kind, to_day=to, to_px=to_px)
            row.update(other=money(other), diff=money(Decimal(f[7]) - other), marks=mk)
            out.append(row)
    free = [[m[0], k, m[1]] for k in marks for m in marks[k] if (k, *m) not in used]
    return out, sorted(free)


B_KEYS = ("end", "pnl", "ret", "mdd", "trades", "realized", "remaining", "unknown")
B_KEYS += ("group", "days")


def week(r: dict) -> dict:
    g = r["choices"]["grid"]
    a = split_hold(g["plan"], r["bars"])
    bad = ac1(r, a)
    if bad:
        raise CheckRequired(f"같은 매수 계획 확인 실패: {bad}")
    sl, free = sales(r)
    diff = Decimal(g["end"]) - Decimal(a["end"])
    if sum((Decimal(s["diff"]) for s in sl), D0) != diff:
        raise CheckRequired(f"매도별 대조 합 ≠ B − A {r['j']}")
    h = r["choices"]["hold"]
    out = {"j": r["j"], "period": r["period"], "base": r["base"], "bars": r["bars"]}
    out.update(
        overlap=r["overlap"], plan=g["plan"], hold={"ret": h["ret"], "mdd": h["mdd"]}
    )
    out.update(a=a, b={k: g[k] for k in B_KEYS}, sales=sl, unlinked=free)
    return {**out, "diff": {"won": money(diff), "ret": str(Fraction(diff) / PRINCIPAL)}}


# ── 집계 · 첫 장 수치 ─────────────────────────────────────────────────────────────
def _avg(xs: Sequence[Fraction]) -> Optional[Fraction]:
    return sum(xs, F0) / len(xs) if xs else None


def _s(x: Optional[Fraction]) -> Optional[str]:
    return None if x is None else str(x)


def _sign(x: Optional[Fraction]) -> Optional[int]:
    return None if x is None else (x > 0) - (x < 0)


def _won(r: dict) -> Fraction:
    return Fraction(Decimal(r["diff"]["won"]))


def _case(r: dict) -> dict:
    sl = r["sales"]
    kinds = {
        k: [Decimal(s["diff"]) for s in sl if s["kind"] == k]
        for k in ("rebuy", "no_rebuy")
    }
    out = {"j": r["j"], "won": r["diff"]["won"], "ret": r["diff"]["ret"]}
    out.update(b_pnl=r["b"]["pnl"], a_pnl=r["a"]["pnl"], b_realized=r["b"]["realized"])
    for k, v in kinds.items():
        out[k] = [len(v), money(sum(v, D0))]
    return {**out, "marked": sum(bool(s["marks"]) for s in sl)}


def aggregate(rows: list[dict], result04: dict) -> dict:
    n, sold = len(rows), [r for r in rows if r["b"]["group"] == "sold"]
    dw = [_won(r) for r in rows]
    tally = [sum(x > 0 for x in dw), sum(x == 0 for x in dw), sum(x < 0 for x in dw)]
    ties = {"no_sell": sum(_won(r) == 0 for r in rows if r not in sold)}
    ties["sold"] = sum(_won(r) == 0 for r in sold)
    table = {}
    for s in ("a", "b"):
        table[s] = {
            k: _s(_avg([Fraction(r[s][k]) for r in rows])) for k in ("ret", "mdd")
        }
        table[s]["trades"] = _s(_avg([Fraction(r[s]["trades"]) for r in rows]))
    table["b"].update(vs_a=tally, ties=ties)
    t4 = result04["table"]
    if [table["b"][k] for k in ("ret", "mdd", "trades")] != [
        t4["grid"][k] for k in ("ret", "mdd", "trades")
    ]:
        raise CheckRequired("B 평균이 POC8-04 result.json 사팔 행과 다름")
    lw = _avg(dw)
    lead = {
        "won": _s(lw),
        "ret": _s(lw / PRINCIPAL),
        "sign": _sign(lw),
        "sold_weeks": len(sold),
    }
    lead["sold_ahead"] = sum(_won(r) > 0 for r in sold)
    lead["rebuy_weeks"] = sum(
        any(s["kind"] == "rebuy" for s in r["sales"]) for r in rows
    )
    agg = {}
    for kind in ("rebuy", "no_rebuy"):
        xs = [Decimal(s["diff"]) for r in rows for s in r["sales"] if s["kind"] == kind]
        tot = sum(xs, D0)
        agg[kind] = {"n": len(xs), "sum": money(tot), "per30": str(Fraction(tot) / n)}
    if sum((Fraction(v["per30"]) for v in agg.values()), F0) != lw:
        raise CheckRequired("매도 두 유형 평균 기여 합 ≠ 30주 평균 B − A")
    h = _avg([Fraction(r["hold"]["mdd"]) for r in rows])
    a, b = Fraction(table["a"]["mdd"]), Fraction(table["b"]["mdd"])
    if (a - h) + (b - a) != b - h or str(h) != t4["hold"]["mdd"]:
        raise CheckRequired(
            "낙폭 나눔 정확값이 맞지 않음 · 또는 보유 평균이 POC8-04 와 다름"
        )
    dd = {"hold": str(h), "a": str(a), "b": str(b)}
    dd.update(a_h=str(a - h), b_a=str(b - a), b_h=str(b - h))
    dl = {}
    for key, part in (
        ("clean", [r for r in rows if r["b"]["unknown"] == 0]),
        ("unknown", [r for r in rows if r["b"]["unknown"] > 0]),
    ):
        m = _avg([_won(r) for r in part])
        dl[key] = {"weeks": len(part), "sold": sum(r in sold for r in part)}
        dl[key].update(
            won=_s(m), ret=_s(None if m is None else m / PRINCIPAL), sign=_sign(m)
        )
    if (
        dl["clean"]["sold"] + dl["unknown"]["sold"] != len(sold)
        or dl["clean"]["sold"] < MIN_CLEAN_SOLD
    ):
        raise CheckRequired(f"26주 · 4주 매도 주 수가 판정 하한과 맞지 않음: {dl}")
    lead["clean_sign"] = dl["clean"]["sign"]
    lead["note"] = dl["clean"]["sign"] != lead["sign"]
    up = sorted((r for r in sold if _won(r) > 0), key=lambda r: (-_won(r), r["j"]))
    down = sorted((r for r in sold if _won(r) < 0), key=lambda r: (_won(r), r["j"]))
    cases = {
        "best": _case(up[0]) if up else None,
        "worst": _case(down[0]) if down else None,
    }
    marked = [r["j"] for r in sold if any(s["marks"] for s in r["sales"])]
    pairs = sorted([r["j"], o, k] for r in rows for o, k in r["overlap"] if r["j"] < o)
    ov = {"pairs": pairs, "weeks": len({x for p in pairs for x in p[:2]})}
    if ov != result04["overlap"]:
        raise CheckRequired("평가 기간 겹침이 POC8-04 result.json 과 다름")
    out = {"weeks": n, "table": table, "lead": lead, "sales": agg, "drawdown": dd}
    out.update(daily=dl, cases=cases, marked=marked, overlap=ov)
    return {**out, "held": len(result04["held"])}


def compute(src: dict) -> tuple[list[dict], dict]:
    rows = [week(r) for r in src["weeks04"]["rows"]]
    return rows, aggregate(rows, src["result04"])


def rules() -> dict:
    out = {"principal": PRINCIPAL, "cost_one_way": "2/1000", "days": DAYS}
    out["grid"] = {"step_pct": STEP, "levels": LEVELS, "per_level": PRINCIPAL // LEVELS}
    out["a"] = (
        "차수마다 첫 매수 한 번(시가 < 매수선 → 시가 · 저가 < 매수선 → 매수선 · 같은 값 = 대기) · 팔지 않음"
    )
    out["b"] = f"POC8-04 공식 사팔 장부 그대로({RUN04})"
    out["pair"] = (
        "매도 ↔ 같은 차수 바로 다음 매수 또는 같은 수량 D10 순평가액 · 같은 날은 기록 순서"
    )
    out["end"] = "현금 + 남은 수량 × D10 종가 × 0.998(매매 횟수 · 실현 손익에서 뺌)"
    out["mdd"] = (
        "[원금, D1 ~ D9 현금 + 수량 × 종가, D10 순종료액] 앞선 최고 대비 가장 깊은 비율"
    )
    out.update(
        tie="종료액 정확값이 같을 때만",
        money="1/1000원 정확값",
        ratio="분수 · 표시에서만 반올림",
    )
    out.update(unknown_split="POC8-04 주별 unknown > 0", min_clean_sold=MIN_CLEAN_SOLD)
    return out
