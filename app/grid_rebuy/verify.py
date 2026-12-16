"""POC8-05 독립 다시 계산 — `grid_rebuy.compare` · `grid_paper` 를 쓰지 않는다.

```text
입력    POC8-04 공식 기록 5개(파일마다 한 번 읽은 바이트로 해시 확인 · 엄격 JSON) · 봉인 KRX(POC8-04 검산 읽기)
B       POC8-04 독립 검산 구현(`app/box_grid/verify.py` 의 plan · grid)으로 원가격에서 다시 재생 → 공식 B 와 칸마다 대조
A       분할 매수 후 보유 · 매도와 재매수의 짝 · 차이 · 집계 = 이 모듈에서 분수로 새로 짬(PLAN 판정 §1)
고정값  ANCHOR = 결과를 본 POC8-05 공식 실행의 run.json sha256(실행 직후 등록 · POC7-18 RESULT 판정 §3-1)
```
"""

from __future__ import annotations

import json
from fractions import Fraction
from pathlib import Path
from typing import Any, Optional

from app.box_grid import verify as V4

ANCHOR: dict[str, str] = {  # 결과를 본 공식 실행(2026-12-15 KST · 실행 직후 등록)
    "run": "20261215T130857Z_86a471d3",
    "run_json_sha256": "ad71dcec383a8efd7e63704a575eaf13b24996e2fd67cda1e7461bfecb3ff5da",
}
VerifyStop = V4.VerifyStop
short, strict, pinned, diff_tree = V4.short, V4.strict, V4.pinned, V4.diff_tree
SEALED_DB = V4.SEALED_DB
P, STEP, LEVELS, DAYS = V4.PRINCIPAL, V4.STEP, V4.LEVELS, V4.DAYS
BUY_R, SELL_R, F0 = Fraction(1002, 1000), Fraction(998, 1000), Fraction(0)
RUN04 = "20261215T050936Z_472c1ac8"
R04 = "state/ml/research/poc8_04/"
REL = {
    "run04": R04 + RUN04 + "/run.json",
    "config04": R04 + RUN04 + "/config.json",
    "weeks04": R04 + RUN04 + "/weeks.json",
    "result04": R04 + RUN04 + "/result.json",
    "verify04": R04 + "verify_20261215T054712Z_4f87edea.json",
}
SHA = {
    "run04": "e163e7011e4b31f60330fc65e2069eda1e8abda58ad3a843406b426348a8aed9",
    "config04": "a9111f5fe986046faf66a05d4b11c602a52b944d18a3121eef17cec5d25c3d21",
    "weeks04": "bb12d26c3d7a9e97d25ec45bd2b4bd65b01df7f347a1d8c3f8fe9bf2fbf0ea2a",
    "result04": "34f4d97d6e4da03f6c7057b0967c0ad14bd1a92ff7f550bbe3d92d50f51fa3d5",
    "verify04": "95785e585ff020edb94d0103f615d3d735086d3153b433efdd4e7e84a9fa7d3e",
}
GROUPS = {"none": 14, "buy_only": 7, "sold": 9}
UNKNOWN_WEEKS, MIN_CLEAN_SOLD = 4, 5
LABEL = {"sell": "매도 순서 미확인", "buy": "재매수 순서 미확인"}


def _stop(why: str) -> Any:
    raise VerifyStop(f"입력 확인 필요: {why}")


def money(x: Any) -> str:
    return V4.money(Fraction(x))


def F(x: Any) -> Fraction:
    return Fraction(x)


def load(base: Path, db: Path = SEALED_DB) -> dict:
    src = {k: strict(pinned(Path(base) / REL[k], SHA[k])) for k in REL}
    src["cal"], src["px"] = V4.sealed(Path(base) / db)
    return src


# ── 입력 다시 세우기 · B 재현 ─────────────────────────────────────────────────────
def rebuild(src: dict) -> list[dict]:
    """POC8-04 기록 사슬 · 30주 축 · 원가격(봉인) · B 재생 = 공식 B 장부(칸마다)."""
    run, v4 = src["run04"], src["verify04"]
    names = {
        "config.json": "config04",
        "weeks.json": "weeks04",
        "result.json": "result04",
    }
    want = {n: SHA[k] for n, k in names.items()}
    if (run.get("id"), run.get("status")) != (RUN04, "OK") or any(
        (run.get("files") or {}).get(n) != h for n, h in want.items()
    ):
        _stop("POC8-04 run.json 이 고정 실행과 다름")
    vf = v4.get("files") or {}
    if (v4.get("status"), v4.get("run"), v4.get("problems")) != ("MATCH", RUN04, []):
        _stop("POC8-04 최종 검산이 MATCH 가 아님")
    if vf.get("run.json") != SHA["run04"] or any(
        vf.get(n) != h for n, h in want.items()
    ):
        _stop("POC8-04 최종 검산 기록의 파일 해시가 고정값과 다름")
    rows, cal, px = src["weeks04"]["rows"], src["cal"], src["px"]
    js = [r["j"] for r in rows]
    if len(rows) != 30 or js != src["config04"]["counts"]["j"]:
        _stop("30주 판단일이 POC8-04 설정과 다름")
    pos, out = {d: i for i, d in enumerate(cal)}, []
    for r in rows:
        i = pos.get(r["j"])
        dd = cal[i + 1 : i + 1 + DAYS] if i is not None else []  # noqa: E203
        cells = [px.get(d) for d in [r["j"], *dd]]
        if len(dd) != DAYS or None in cells:
            _stop(f"봉인 KRX 평가 10일 · 가격 칸 없음 {r['j']}")
        base, bars = cells[0][3], [[d, *c] for d, c in zip(dd, cells[1:])]
        if r["base"] != base or r["bars"] != bars:
            _stop(f"원가격이 봉인 KRX 와 다름 {r['j']}")
        g = V4.grid(base, bars)
        bad = diff_tree(g, r["choices"]["grid"], f"B {r['j']}")
        if bad:
            _stop(f"B 독립 재현이 POC8-04 공식 장부와 다름: {bad[:3]}")
        out.append({**r, "grid": g})
    grp = {k: sum(w["grid"]["group"] == k for w in out) for k in GROUPS}
    if grp != GROUPS or sum(w["grid"]["unknown"] > 0 for w in out) != UNKNOWN_WEEKS:
        _stop(f"POC8-04 집단 · 미확인 주 수 다름 {grp}")
    return out


def counts(weeks: list[dict]) -> dict:
    """손익 없는 수 — 주 · 집단 · 미확인 · 26주 매도 주 · 봉인 칸 · 첫 매수 300개 차수."""
    clean = [w for w in weeks if w["grid"]["unknown"] == 0]
    out = {"weeks": len(weeks), "groups": dict(GROUPS), "unknown_weeks": UNKNOWN_WEEKS}
    out["clean_sold"] = sum(w["grid"]["group"] == "sold" for w in clean)
    out["unknown_sold"] = GROUPS["sold"] - out["clean_sold"]
    out["cells"] = len(weeks) + 4 * sum(len(w["bars"]) for w in weeks)
    same = 0
    for w in weeks:
        lines, first = V4.plan(w["base"], STEP, LEVELS, P), {}
        for d in w["grid"]["days"]:
            for f in d["fills"]:
                first.setdefault(f[1], (d["day"], f[5], f[6]))
        for ln in lines:
            hit = next(
                (
                    (b[0], b[1] if b[1] < ln["buy"] else ln["buy"])
                    for b in w["bars"]
                    if min(b[1], b[3]) < ln["buy"]
                ),
                None,
            )
            got = first.get(ln["k"])
            same += (hit, got) == (None, None) or (
                hit is not None and got == (hit[0], hit[1], ln["qty"])
            )
    out["first_buys"] = same
    if out["clean_sold"] < MIN_CLEAN_SOLD:
        _stop(f"미확인 없는 26주의 매도 주가 {out['clean_sold']}주(< {MIN_CLEAN_SOLD})")
    return out


# ── A · 짝 · 주별 ─────────────────────────────────────────────────────────────────
def _end(vals: list, end: Fraction, left: Fraction, real: Fraction, n: int) -> dict:
    pnl = end - P
    if real + left != pnl:
        _stop("A 실현 + 남은 보유 ≠ 종료 − 원금")
    peak, low = Fraction(P), F0
    for v in vals + [end]:
        peak = v if v > peak else peak
        low = min(low, (v - peak) / peak)
    out = {"end": money(end), "pnl": money(pnl), "ret": str(pnl / P), "mdd": str(low)}
    return {**out, "trades": n, "realized": money(real), "remaining": money(left)}


def a_book(base: int, bars: list) -> dict:
    lines, cash, own = V4.plan(base, STEP, LEVELS, P), Fraction(P), {}
    days, vals = [], []
    for d, o, _h, lo, c in bars:
        fills, notes = [], []
        for ln in lines:
            k, b, q = ln["k"], ln["buy"], ln["qty"]
            if k in own:
                continue
            if o < b or lo < b:
                px, at = (o, "open") if o < b else (b, "intraday")
                cost = q * px * BUY_R
                cash = cash - cost if cost <= cash else _stop(f"A 현금 부족 {d}")
                own[k] = [d, px, q, cost]
                fills.append(["buy", k, "pre_open", at, b, px, q, money(cost), None])
            elif o == b or lo == b:
                notes.append(
                    ["price_touch", k, "buy", b, "open" if o == b else "intraday"]
                )
        shares = sum(x[2] for x in own.values())
        vals.append(cash + shares * c)
        row = {"day": d, "fills": fills, "notes": notes, "cash": money(cash)}
        days.append({**row, "held": len(own), "qty": shares, "value": money(vals[-1])})
    last = bars[-1][4]
    worth = sum((x[2] * last * SELL_R for x in own.values()), F0)
    left = sum((x[2] * last * SELL_R - x[3] for x in own.values()), F0)
    out = _end(vals[:-1], cash + worth, left, F0, len(own))
    out["buys"] = [[k, *own[k][:3], money(own[k][3])] for k in sorted(own)]
    return {**out, "days": days}


def pairs(g: dict, bars: list) -> tuple[list, list]:
    per: dict[int, list] = {}
    unk = []
    for d in g["days"]:
        for f in d["fills"]:
            per.setdefault(f[1], []).append((d["day"], f))
        unk += [
            (d["day"], n[1], LABEL[n[2]]) for n in d["notes"] if n[0] == "unknown_order"
        ]
    d10, close, rows, seen = bars[-1][0], bars[-1][4], [], set()
    for k in sorted(per):
        seq = per[k]
        for i in range(1, len(seq), 2):  # 교대 = 홀수 자리가 매도
            (o_day, b0), (s_day, s) = seq[i - 1], seq[i]
            if s[0] != "sell" or b0[0] != "buy":
                _stop(f"B 체결 교대 아님 차수 {k}")
            if i + 1 < len(seq):
                kind, t_day, t_px, other = (
                    "rebuy",
                    seq[i + 1][0],
                    seq[i + 1][1][5],
                    F(seq[i + 1][1][7]),
                )
            else:
                kind, t_day, t_px, other = "no_rebuy", d10, close, s[6] * close * SELL_R
            mk = [[x[0], x[2]] for x in unk if x[1] == k and o_day <= x[0] <= t_day]
            seen.update((x[0], k, x[1]) for x in mk)
            row = {
                "k": k,
                "opened": o_day,
                "sell_day": s_day,
                "sell_px": s[5],
                "qty": s[6],
            }
            row.update(
                got=s[7], kind=kind, to_day=t_day, to_px=t_px, other=money(other)
            )
            rows.append({**row, "diff": money(F(s[7]) - other), "marks": mk})
    left = sorted([x[0], x[1], x[2]] for x in unk if (x[0], x[1], x[2]) not in seen)
    return rows, left


B_KEYS = (
    "end",
    "pnl",
    "ret",
    "mdd",
    "trades",
    "realized",
    "remaining",
    "unknown",
    "group",
    "days",
)


def one(w: dict) -> dict:
    g, a = w["grid"], a_book(w["base"], w["bars"])
    firsts = {}
    for d in g["days"]:
        for f in d["fills"]:
            firsts.setdefault(f[1], [d["day"], *f])
    if firsts != {f[1]: [d["day"], *f] for d in a["days"] for f in d["fills"]}:
        _stop(f"AC1 첫 매수 다름 {w['j']}")
    if g["group"] != "sold":
        for x, y in zip(a["days"], g["days"]):
            if (x["cash"], x["qty"], x["value"]) != (y["cash"], y["qty"], y["value"]):
                _stop(f"AC1 매도 없는 주 일별 장부 다름 {w['j']}")
        if a["end"] != g["end"]:
            _stop(f"AC1 매도 없는 주 종료액 다름 {w['j']}")
    sl, left = pairs(g, w["bars"])
    gap = F(g["end"]) - F(a["end"])
    if sum((F(s["diff"]) for s in sl), F0) != gap:
        _stop(f"매도별 대조 합 ≠ B − A {w['j']}")
    h = w["choices"]["hold"]
    out = {"j": w["j"], "period": w["period"], "base": w["base"], "bars": w["bars"]}
    out.update(
        overlap=w["overlap"], plan=g["plan"], hold={"ret": h["ret"], "mdd": h["mdd"]}
    )
    out.update(a=a, b={k: g[k] for k in B_KEYS}, sales=sl, unlinked=left)
    return {**out, "diff": {"won": money(gap), "ret": str(gap / P)}}


# ── 집계 ──────────────────────────────────────────────────────────────────────────
def _mean(xs: list) -> Optional[Fraction]:
    return None if not xs else sum(xs, F0) / len(xs)


def _txt(x: Optional[Fraction]) -> Optional[str]:
    return None if x is None else str(x)


def _sg(x: Optional[Fraction]) -> Optional[int]:
    return None if x is None else (0 if x == 0 else (1 if x > 0 else -1))


def _row(r: dict) -> dict:
    out = {"j": r["j"], "won": r["diff"]["won"], "ret": r["diff"]["ret"]}
    out.update(b_pnl=r["b"]["pnl"], a_pnl=r["a"]["pnl"], b_realized=r["b"]["realized"])
    for kind in ("rebuy", "no_rebuy"):
        xs = [F(s["diff"]) for s in r["sales"] if s["kind"] == kind]
        out[kind] = [len(xs), money(sum(xs, F0))]
    return {**out, "marked": len([s for s in r["sales"] if s["marks"]])}


def summary(rows: list[dict], r04: dict) -> dict:
    n, won = len(rows), {r["j"]: F(r["diff"]["won"]) for r in rows}
    sold = [r for r in rows if r["b"]["group"] == "sold"]
    quiet = [r for r in rows if r["b"]["group"] != "sold"]
    table = {}
    for s in ("a", "b"):
        table[s] = {
            k: _txt(_mean([F(r[s][k]) for r in rows])) for k in ("ret", "mdd", "trades")
        }
    vals = list(won.values())
    table["b"]["vs_a"] = [
        len([x for x in vals if x > 0]),
        vals.count(F0),
        len([x for x in vals if x < 0]),
    ]
    table["b"]["ties"] = {
        "no_sell": len([r for r in quiet if won[r["j"]] == 0]),
        "sold": len([r for r in sold if won[r["j"]] == 0]),
    }
    if any(table["b"][k] != r04["table"]["grid"][k] for k in ("ret", "mdd", "trades")):
        _stop("B 평균이 POC8-04 사팔 행과 다름")
    m = _mean(vals)
    lead = {"won": _txt(m), "ret": _txt(m / P), "sign": _sg(m), "sold_weeks": len(sold)}
    lead["sold_ahead"] = len([r for r in sold if won[r["j"]] > 0])
    lead["rebuy_weeks"] = len(
        [r for r in rows if "rebuy" in {s["kind"] for s in r["sales"]}]
    )
    sales = {}
    for kind in ("rebuy", "no_rebuy"):
        xs = [F(s["diff"]) for r in rows for s in r["sales"] if s["kind"] == kind]
        sales[kind] = {
            "n": len(xs),
            "sum": money(sum(xs, F0)),
            "per30": str(sum(xs, F0) / n),
        }
    if F(sales["rebuy"]["per30"]) + F(sales["no_rebuy"]["per30"]) != m:
        _stop("두 유형 평균 기여 합 ≠ 평균 B − A")
    hm = _mean([F(r["hold"]["mdd"]) for r in rows])
    am, bm = F(table["a"]["mdd"]), F(table["b"]["mdd"])
    if str(hm) != r04["table"]["hold"]["mdd"] or (am - hm) + (bm - am) != bm - hm:
        _stop("낙폭 나눔 정확값 · 보유 평균 낙폭 불일치")
    dd = {"hold": str(hm), "a": str(am), "b": str(bm)}
    dd.update(a_h=str(am - hm), b_a=str(bm - am), b_h=str(bm - hm))
    daily = {}
    for key, part in (
        ("clean", [r for r in rows if r["b"]["unknown"] == 0]),
        ("unknown", [r for r in rows if r["b"]["unknown"] != 0]),
    ):
        x = _mean([won[r["j"]] for r in part])
        daily[key] = {
            "weeks": len(part),
            "sold": len([r for r in part if r["b"]["group"] == "sold"]),
        }
        daily[key].update(
            won=_txt(x), ret=None if x is None else str(x / P), sign=_sg(x)
        )
    if daily["clean"]["sold"] < MIN_CLEAN_SOLD or daily["clean"]["sold"] + daily[
        "unknown"
    ]["sold"] != len(sold):
        _stop("26주 · 4주 매도 주 수 불일치")
    lead["clean_sign"] = daily["clean"]["sign"]
    lead["note"] = lead["clean_sign"] != lead["sign"]
    up = sorted(
        (r for r in sold if won[r["j"]] > 0), key=lambda r: (-won[r["j"]], r["j"])
    )
    down = sorted(
        (r for r in sold if won[r["j"]] < 0), key=lambda r: (won[r["j"]], r["j"])
    )
    cases = {
        "best": _row(up[0]) if up else None,
        "worst": _row(down[0]) if down else None,
    }
    marked = [r["j"] for r in sold if [s for s in r["sales"] if s["marks"]]]
    prs = sorted([r["j"], o, k] for r in rows for o, k in r["overlap"] if o > r["j"])
    ov = {"pairs": prs, "weeks": len({p[0] for p in prs} | {p[1] for p in prs})}
    if ov != r04["overlap"]:
        _stop("겹침이 POC8-04 와 다름")
    out = {"weeks": n, "table": table, "lead": lead, "sales": sales, "drawdown": dd}
    out.update(daily=daily, cases=cases, marked=marked, overlap=ov)
    return {**out, "held": len(r04["held"])}


def recompute(src: dict) -> tuple[list[dict], dict, dict]:
    weeks = rebuild(src)
    c = counts(weeks)
    rows = [one(w) for w in weeks]
    return rows, summary(rows, src["result04"]), c


# ── 설정 기대값(검산 쪽 상수 · 직접 읽은 봉인 축 — 기록 값을 기대값으로 쓰지 않음) ────────
def norm(x: Any) -> Any:
    """검산 쪽 JSON 꼴 — 기대값은 실행 쪽 직렬화(`_dump` · `_norm`)를 거치지 않는다."""
    return json.loads(json.dumps(x, ensure_ascii=False, allow_nan=False))


def rules() -> dict:
    out = {"principal": P, "cost_one_way": "2/1000", "days": DAYS}
    out["grid"] = {"step_pct": STEP, "levels": LEVELS, "per_level": P // LEVELS}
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
    out.update(tie="종료액 정확값이 같을 때만", money="1/1000원 정확값")
    out.update(
        ratio="분수 · 표시에서만 반올림", unknown_split="POC8-04 주별 unknown > 0"
    )
    return {**out, "min_clean_sold": MIN_CLEAN_SOLD}


def inputs() -> dict:
    out: dict[str, list] = {k: [REL[k], SHA[k]] for k in REL}
    db = Path(SEALED_DB).as_posix()  # 기록 글은 '/' 구분(운영체제와 무관)
    return {**out, "sealed": [db, V4.SEALED_FILE, V4.SEALED_CONTENT]}


def sealed_info(cal: list[str]) -> dict:
    """봉인 확인값 — 해시 2개는 읽을 때 확인한 고정값 · 수 · 첫 · 끝 날짜는 읽은 회원 날짜 목록에서."""
    ends = [d.replace("-", "") for d in cal[:1] + cal[-1:]] if cal else [None, None]
    out = {"file_sha256": V4.SEALED_FILE, "content_sha256": V4.SEALED_CONTENT}
    return dict(out, member_dates=len(cal), first_date=ends[0], last_date=ends[-1])


# ── 첫 장 · 보고서 글(검산 쪽에서 따로 씀 · 실행 쪽 서식 함수를 부르지 않음 · PLAN 판정 §1) ──
# 조건 · 반올림 · 숫자는 이 모듈의 수치에서 낸다. 문장 틀은 공식 글과 같아야 바이트가 맞는다
# (공식 글의 조사 오류 2곳 '…음수)로' · '…원다' 도 그대로 · 결과서 §5).
SG = {1: "양수", 0: "0", -1: "음수"}
TITLE = (
    "# POC8-05 분할 매수한 뒤, 반등할 때 팔고 다시 사는 편이 나았나 · 일봉 비교 보고"
)
HEAD = "계좌|평균 순수익률|평균 최대낙폭|평균 매매 횟수|A 대비 앞섬 · 동률 · 뒤짐"
WH = "판단일|2024|A 순수익률|B 순수익률|B − A|A 낙폭|B 낙폭|보유 낙폭|B 집단|다시 산 매도"
WH += "|다시 사지 않은 매도|미확인 표시 매도"
SH = "판단일|차수|보유 시작|매도일|매도가|수량|짝|짝 날|짝 가격|차이|순서 미확인 표시"
PARTS = [["매도별 대조(줄 1)", "sales"], ["낙폭 나눔(줄 2)", "drawdown"]]
PARTS += [["일봉 순서 한계(줄 3)", "daily_limit"], ["이익 · 불이익 사례", "cases"]]
PARTS += [["해석 한계", "limits"]]
RULES_MD = [
    "1,000만 원 · 편도 0.2% · 판단일 원종가 · 2% · 10단계 · 차수당 100만 원 · 이자 0 · 판단일마다 새 계좌.",
    "A = 차수마다 첫 매수 한 번(시가 < 매수선 → 시가 · 저가 < 매수선 → 매수선 · 같은 값 = 대기) · 팔지 않음.",
    "B = POC8-04 공식 사팔 장부 그대로(다시 계산하지 않음 · 검산에서 원가격으로 다시 재생해 칸마다 대조).",
    "매도 한 건 ↔ 같은 차수 바로 다음 매수, 없으면 같은 수량 10일째 종가 × 0.998 · 같은 날은 기록 순서.",
    "낙폭 = [원금, 1 ~ 9일째 현금 + 보유 × 종가, 10일째 순종료액]의 앞선 최고 대비 가장 깊은 비율.",
    "금액 · 비율은 정확값으로 계산하고 이 보고서 표시에서만 반올림했다. 일별 장부는 weeks.json.",
]


def rnd(x: Any, k: int = 2) -> int:
    """정확값 → 10^k 배 정수 · 0.5 는 0 에서 먼 쪽(나눗셈 나머지로 판단)."""
    f = F(x)
    q, r = divmod(abs(f.numerator) * 10**k, f.denominator)
    n = q + (2 * r >= f.denominator)
    return -n if f < 0 else n


def num(x: Any, plus: bool = False) -> str:
    n = rnd(x)
    head = "-" if n < 0 else ("+" if plus and n else "")
    return f"{head}{abs(n) // 100:,}.{abs(n) % 100:02d}"


def pc(x: Any) -> str:
    return num(F(x) * 100) + "%"


def pt(x: Any) -> str:
    return num(F(x) * 100, True) + "%p"


def wn(x: Any, plus: bool = True) -> str:
    return num(x, plus) + "원"


def text_lead(res: dict) -> list[str]:
    ld, cl, n = res["lead"], res["daily"]["clean"], res["weeks"]
    ti, s, out = res["table"]["b"]["ties"], ld["sign"], []
    if cl["sign"] != s:  # 미확인 없는 26주의 부호가 30주와 다르면 첫 문장(PLAN §3)
        out.append(
            f"순서 미확인이 없던 {cl['weeks']}주만 보면 평균 B − A 가 {wn(cl['won'])}"
            f"(반올림 전 {SG[cl['sign']]})로, {n}주 전체(반올림 전 {SG[s]})와 방향이 다르다."
        )
    verb = {1: "더 남겼다", 0: "같았다", -1: "덜 남겼다"}[s]
    out.append(
        f"박스권 {n}주에서 반등 때 팔고 다시 산 분할 사팔(B)은 같은 분할 매수 뒤 보유(A)보다 "
        f"1,000만 원당 평균 {wn(abs(F(ld['won'])), False)} {verb}(B − A = {wn(ld['won'])} · "
        f"순수익률 {pt(ld['ret'])} · 반올림 전 {SG[s]})."
    )
    yes = "이 표본에서 매도 · 재매수의 추가 수익이 관측됐다."
    no = "매도 · 재매수가 평균 수익을 더했다는 근거는 이 표본에서 관측되지 않았다."
    out.append(yes if s == 1 else no)
    sw = ld["sold_weeks"]
    out.append(
        f"매도가 있었던 주는 {sw}주이고, 그중 B 가 A 보다 앞선 주는 {ld['sold_ahead']}주였다. "
        f"매도 뒤 같은 차수를 다시 산 주는 {ld['rebuy_weeks']}주였다."
    )
    out.append(
        f"매도가 없던 {n - sw}주는 두 계좌의 일별 장부가 같았다"
        f"(동률 {ti['no_sell']}주 · 매도한 주 안의 동률 {ti['sold']}주)."
    )
    return out


def text_table(tb: dict) -> list[list[str]]:
    (x, y, z), ti = tb["b"]["vs_a"], tb["b"]["ties"]
    vs = f"{x} · {y}(매도 없는 주 {ti['no_sell']} · 매도한 주 {ti['sold']}) · {z}"
    names = [["a", "A · 분할 매수 후 보유", "기준"]]
    names += [["b", "B · 분할 사팔(POC8-04 그대로)", vs]]
    return [
        [nm, pc(tb[s]["ret"]), pc(tb[s]["mdd"]), num(tb[s]["trades"]), last]
        for s, nm, last in names
    ]


def text_sales(res: dict) -> list[str]:
    s, ld, n = res["sales"], res["lead"], res["weeks"]
    r, nr = s["rebuy"], s["no_rebuy"]
    return [
        f"다시 산 매도 {r['n']}건: 매도 수입 − 같은 차수 재매수 지출의 합 {wn(r['sum'])}"
        f" · {n}주 평균 기여 {wn(r['per30'])}",
        f"다시 사지 않은 매도 {nr['n']}건: 매도 수입 − 같은 수량 10일째 순평가액의 합 "
        f"{wn(nr['sum'])} · {n}주 평균 기여 {wn(nr['per30'])}",
        f"두 기여의 합은 반올림 전 정확히 평균 B − A {wn(ld['won'])}다. "
        f"매도한 {ld['sold_weeks']}주 중 재매수까지 한 주는 {ld['rebuy_weeks']}주다.",
    ]


def text_drawdown(res: dict) -> list[str]:
    d = res["drawdown"]
    sh = {k: rnd(F(v) * 100) for k, v in d.items()}
    out = [
        f"평균 최대낙폭은 바로 보유 {pc(d['hold'])}, A {pc(d['a'])}, B {pc(d['b'])}였다.",
        f"분할 매수로 바꾼 차이(A − 바로 보유) {pt(d['a_h'])}, 여기에 매도 · 재매수를 더한 차이"
        f"(B − A) {pt(d['b_a'])}다(양수 = 낙폭이 얕아짐).",
        f"두 차이의 합은 반올림 전 정확히 B − 바로 보유({pt(d['b_h'])})다.",
    ]
    parts, gap = sh["a_h"] + sh["b_a"], sh["b"] - sh["hold"]
    if sh["b_h"] != parts or gap != parts:  # 표시 합이 다르면 한 줄(판정 §2)
        out.append(
            f"표시값으로는 {pt(d['a_h'])} + {pt(d['b_a'])} = {num(Fraction(parts, 100), True)}%p"
            f"이고, 표시된 B · 바로 보유 평균 낙폭의 차이는 {num(Fraction(gap, 100), True)}%p다. "
            "어긋남은 반올림 때문이다."
        )
    out.append(
        "두 차이 모두 주식에 넣은 금액과 보유 기간의 변화를 포함한다. A 는 매수선까지 내려오지 "
        "않은 차수를 현금으로 남기고, B 는 매도한 만큼 현금이 늘어 낙폭이 얕아질 수 있다."
    )
    return out


def text_daily(res: dict) -> list[str]:
    out = []
    for key, name in (("clean", "없던"), ("unknown", "있던")):
        x = res["daily"][key]
        avg = "해당 주 없음"
        if x["won"] is not None:
            avg = f"{wn(x['won'])}(반올림 전 {SG[x['sign']]})"
        out.append(
            f"POC8-04 순서 미확인이 {name} {x['weeks']}주: 매도한 주 {x['sold']}주 · 평균 B − A {avg}"
        )
    out.append(
        "미확인이 없던 주도 분봉으로 체결 순서를 확인한 자료가 아니다. 미확인이 있던 주에 차이가 "
        "몰려도 순서 미확인이 그 차이를 만들었다고 단정하지 않는다."
    )
    marked = " · ".join(res["marked"]) or "없음"
    return out + [f"매도 근거표에 순서 미확인 표시가 붙은 판단일: {marked}"]


def text_case(x: Optional[dict], title: str) -> str:
    if x is None:
        return f"{title}: 없음"
    (rn, rs), (nn, ns) = x["rebuy"], x["no_rebuy"]
    return (
        f"{title} {x['j']}: B − A {wn(x['won'])}({pt(x['ret'])}) · 다시 산 매도 {rn}건 {wn(rs)}"
        f" · 다시 사지 않은 매도 {nn}건 {wn(ns)} · B 실현 손익 {wn(x['b_realized'])}"
        f" · 순서 미확인 표시가 붙은 매도 {x['marked']}건"
    )


def text_limits(res: dict) -> list[str]:
    n, ov = res["weeks"], res["overlap"]
    return [
        "매도한 주는 결과를 보고 나눈 사후 집단이다.",
        f"평가 기간이 겹친 {len(ov['pairs'])}쌍 {ov['weeks']}주가 있어 {n}주가 독립 {n}회 검증은 아니다.",
        f"평가 기간에 분배락이 든 {res['held']}주는 POC8-04 와 같이 빠져 있다(사후 조건).",
        "일봉으로 장중 체결 순서를 가정했다. 같은 날 매수 · 매도 순서가 다르면 B 결과가 달라질 수 있다.",
        "판단일마다 새 계좌로 본 회고 설명이다. 연속 계좌 · 설정 재탐색 · 운영 전략 변경이 아니다.",
    ]


def first_page(res: dict) -> dict:
    cs = res["cases"]
    out = {"lead": text_lead(res), "table": text_table(res["table"])}
    out.update(sales=text_sales(res), drawdown=text_drawdown(res))
    out["daily_limit"] = text_daily(res)
    out["cases"] = [text_case(cs["best"], "B 가 가장 앞선 주")]
    out["cases"] += [text_case(cs["worst"], "B 가 가장 뒤진 주")]
    return {**out, "limits": text_limits(res)}


def _grid_md(head: str, rows: list) -> list[str]:
    cols = head.split("|")
    out = ["| " + " | ".join(cols) + " |", "|" + " --- |" * len(cols)]
    return out + ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]


def _week(r: dict) -> list:
    a, b, n = r["a"], r["b"], [0, 0, 0]
    for s in r["sales"]:
        n[0 if s["kind"] == "rebuy" else 1] += 1
        n[2] += bool(s["marks"])
    gk = {"none": "미매수", "buy_only": "매수만", "sold": "매도 있음"}[b["group"]]
    pd = "이전" if r["period"] == "pre2024" else "부터"
    x = [r["j"], pd, pc(a["ret"]), pc(b["ret"]), wn(r["diff"]["won"])]
    return x + [pc(a["mdd"]), pc(b["mdd"]), pc(r["hold"]["mdd"]), gk, *n]


def _sale(j: str, s: dict) -> list:
    mk = " · ".join(f"{d} {t}" for d, t in s["marks"]) or "—"
    kind = "재매수" if s["kind"] == "rebuy" else "10일째 평가"
    x = [j, s["k"], s["opened"], s["sell_day"], f"{s['sell_px']:,}", s["qty"], kind]
    return x + [s["to_day"], f"{s['to_px']:,}", wn(s["diff"]), mk]


def report_md(res: dict, rows: list[dict], fp: dict) -> str:
    out = [TITLE, "", "## 1. 결과 첫 장", "", *[f"- {x}" for x in fp["lead"]], ""]
    out += _grid_md(HEAD, fp["table"]) + [""]
    for title, key in PARTS:
        out += [f"### {title}", "", *[f"- {x}" for x in fp[key]], ""]
    out += ["## 2. 주별 근거(B − A = 같은 판단일 종료액 차이)", ""]
    out += _grid_md(WH, [_week(r) for r in rows]) + ["", "## 3. 매도별 대조", ""]
    sales = [_sale(r["j"], s) for r in rows for s in r["sales"]] or [["—"] * 11]
    out += _grid_md(SH, sales) + ["", "## 4. 매도에 연결되지 않은 순서 미확인 표시", ""]
    free = [[r["j"], *u] for r in rows for u in r["unlinked"]] or [["—"] * 4]
    out += _grid_md("판단일|날짜|차수|표시", free) + ["", "## 5. 계산 규칙", ""]
    return "\n".join(out + [f"- {x}" for x in RULES_MD] + [""])
