"""독립 재계산 — 실행 쪽(행렬 · select · evaluate · study · POC7-05 weeks · score · population)을 부르지 않는다(D5).

```text
자료     봉인 reader 계열(POC7-03 `recompute_weeks.Src` · CodeSeries + 원시 행)
주 기록  POC7-05 독립 경로 `recompute.weeks`(실험식 없음) · 분모 = `recompute_judge.counts`
짝       비교 가능 = 범위 구성원(`recompute._pop` · `_small`) − 세 시차 미확인 · 짝 · 일간 · 변동성은 여기서 따로
         제곱 편차 합 = Σx² − (Σx)² ÷ n(정확한 분수 · 실행 쪽 평균 편차 식과 같은 값)
묶음     POC7-03 `recompute_weeks._basket`(reader 계열) · 하락폭 · d · g · 손 계산 사례 = 여기서 따로
요약     분모 · 요약 · 판정 = verify_judge(KS-10 으로 나눔 · 실행 쪽 study 를 부르지 않음)
```
"""

from __future__ import annotations

import math
from fractions import Fraction
from typing import Any, Optional

from app.candidate_compare import recompute_weeks as RW
from app.candidate_scoring import recompute as RC
from app.candidate_scoring.protocol import TOP_N
from app.candidate_volatility import verify_judge as VJ
from app.candidate_volatility.protocol import (
    BENCH,
    DAILY_SHARE,
    HOLD_DAYS,
    KEYS,
    N_PICK,
    OFFICIAL,
    RANGES,
    TAU,
    CheckRequired,
    Config,
)

# ── 짝 · 일간 변동성 ────────────────────────────────────────────────────────


def _span_days(src: RW.Src, first: str, last: str) -> list[str]:
    """축 날짜 first ~ last(양 끝 포함)."""
    return [d for d in src.axis if first <= d <= last]


def _hold_days(src: RW.Src, e1: str) -> list[str]:
    """편입일부터 거래일 HOLD_DAYS 개(e1 ~ e2 전날)."""
    return [d for d in src.axis if d >= e1][:HOLD_DAYS]


def _order(src: RW.Src, w: dict, r: str, pt: dict) -> list[tuple[str, float]]:
    rets = dict(pt["rows"])
    if r == "high":
        members = [c for c, _ in pt["rows"][:TOP_N]]
    else:
        thr, _ = RC._small(list(rets.values()))
        members = [c for c, v in pt["rows"] if thr is not None and 0 < v <= thr]
    rg = w["ranges"][r]
    gone = {m[0] for m in rg["missing"]}
    out = sorted(
        ((c, rets[c]) for c in members if c not in gone), key=lambda x: (-x[1], x[0])
    )
    if [c for c, _ in out[:N_PICK]] != rg["base"] or len(out) != rg["n_comp"]:
        raise CheckRequired(f"검산 비교 가능 후보가 주 기록과 다름: {w['signal']} {r}")
    return out


def _match(order: list[tuple[str, float]]) -> list[Optional[int]]:
    """기존 k 의 짝 위치(없으면 None) — 차이 · 위치가 가장 작은 아직 안 쓴 대체 후보."""
    exact = [Fraction(v) for _, v in order]
    taken: list[int] = []
    got: list[Optional[int]] = []
    for k in range(N_PICK):
        cands = [
            (abs(exact[k] - exact[a]), a)
            for a in range(N_PICK, len(order))
            if a not in taken and abs(exact[k] - exact[a]) <= TAU
        ]
        pick = min(cands)[1] if cands else None
        if pick is not None:
            taken.append(pick)
        got.append(pick)
    return got


def _usable(src: RW.Src, code: str, ds: list[str], seg: int) -> list[bool]:
    """날짜마다 — 연결 종가(같은 구간) · 거래량 > 0 이 모두 있음 / 가격만."""
    out = []
    raw = src.raw.get(code, {})
    for d in ds:
        ch = src.chain(code, d)
        v = raw.get(d, (None,) * 5)[4]
        out.append(
            (
                ch is not None and ch[1] == seg and v is not None and v > 0,
                ch is not None and ch[1] == seg,
            )
        )
    return out


def _flags(src: RW.Src, code: str, ds: list[str]) -> tuple[list[bool], list[bool]]:
    """일간 수익률 날짜(ds[1:])마다 셀 수 있음 / 가격만 갖춤 — 앞날과 그날 모두."""
    seg = src.seg(code, ds[-1])
    u = _usable(src, code, ds, seg)
    return (
        [u[n - 1][0] and u[n][0] for n in range(1, len(ds))],
        [u[n - 1][1] and u[n][1] for n in range(1, len(ds))],
    )


def _rets(src: RW.Src, code: str, ds: list[str], idx: list[int]) -> list[float]:
    return [
        src.chain(code, ds[n])[0] / src.chain(code, ds[n - 1])[0] - 1.0 for n in idx
    ]


def _ss(xs: list[float]) -> Fraction:
    q = [Fraction(x) for x in xs]
    s = sum(q, Fraction(0))
    return sum((x * x for x in q), Fraction(0)) - s * s / len(q)


def _one_pair(src: RW.Src, b: str, a: str, ds: list[str]) -> dict[str, Any]:
    fb, pb = _flags(src, b, ds)
    fa, pa = _flags(src, a, ds)
    idx = [n + 1 for n in range(len(fb)) if fb[n] and fa[n]]
    n_s, n_c = len(ds) - 1, len(idx)
    ok = n_c > 0 and Fraction(n_c) >= DAILY_SHARE * n_s
    rec: dict[str, Any] = {
        "n_sched": n_s,
        "n_price": sum(1 for x, y in zip(pb, pa) if x and y),
        "n_common": n_c,
        "enough": ok,
        "sd_base": None,
        "sd_alt": None,
    }
    if not ok:
        return {**rec, "swap": False, "why": "SHORT"}
    sb, sa = _ss(_rets(src, b, ds, idx)), _ss(_rets(src, a, ds, idx))
    why = "LOWER" if sa < sb else "EQUAL" if sa == sb else "HIGHER"
    return {
        **rec,
        "sd_base": math.sqrt(float(sb / n_c)),
        "sd_alt": math.sqrt(float(sa / n_c)),
        "swap": why == "LOWER",
        "why": why,
    }


def _vol(src: RW.Src, order: list[tuple[str, float]], ds: list[str]) -> dict:
    prs, picks = [], []
    for k, a in enumerate(_match(order)):
        b = order[k][0]
        if a is None:
            p: dict[str, Any] = {
                "base": b,
                "rank": k + 1,
                "alt": None,
                "swap": False,
                "why": "NO_PAIR",
            }
        else:
            p = {
                "base": b,
                "rank": k + 1,
                "alt": order[a][0],
                "alt_rank": a + 1,
                "ret_base": order[k][1],
                "ret_alt": order[a][1],
                "gap": float(abs(Fraction(order[k][1]) - Fraction(order[a][1]))),
                **_one_pair(src, b, order[a][0], ds),
            }
        prs.append(p)
        picks.append(p["alt"] if p["swap"] else b)
    base = [c for c, _ in order[:N_PICK]]
    return {"pairs": prs, "picks": picks, "changed": sorted(picks) != sorted(base)}


def weeks(src: RW.Src, cfg: Config) -> list[dict]:
    scfg = cfg.scoring()
    ws = RC.weeks(src, scfg, {s: () for s in scfg.spans})
    at = {d: n for n, d in enumerate(src.axis)}
    for w in ws:
        if w["status"] != "OK":
            continue
        i = at[w["signal"]]
        pt = RC._pop(src, i)
        ds = _span_days(src, w["window"][0], w["signal"])
        for r in RANGES:
            if w["ranges"][r]["status"] == "OK":
                w["ranges"][r]["vol"] = _vol(src, _order(src, w, r, pt), ds)
    return ws


# ── 두 묶음 · 하락폭 ────────────────────────────────────────────────────────


def _path(src: RW.Src, s: dict, days: list[str], e1: str, c: float) -> Optional[list]:
    if s.get("value") == "CASH":
        return [1.0] * (len(days) + 1)
    if "entry_px" not in s or "exit_px" not in s:
        return None
    o1, seg, vals = s["entry_px"], src.seg(s["code"], e1), []
    for d in days:
        got = src.chain(s["code"], d)
        if got is None or got[1] != seg:
            return None
        vals.append(got[0] / (o1 * (1.0 + c)))
    return vals + [s["exit_px"] * (1.0 - c) / (o1 * (1.0 + c))]


def _hole(src: RW.Src, s: dict, days: list[str], e1: str) -> Optional[list]:
    if s.get("value") == "CASH" or "entry_px" not in s:
        return None
    seg = src.seg(s["code"], e1)
    for d in days:
        if not src.has(s["code"], d):
            return [d, "NO_ROW"]
        if src.seg(s["code"], d) != seg:
            return [d, "SEG_BREAK"]
        if src.chain(s["code"], d) is None:
            return [d, "NO_CLOSE"]
    return None


def _dd(src: RW.Src, slots: list, days: list, e1: str, c: float) -> tuple:
    ps = [_path(src, s, days, e1, c) for s in slots]
    if not ps or None in ps:
        return None, None
    v = [sum(col) / len(ps) for col in zip(*ps)]
    low = min(v)
    return (1.0 - low if low < 1.0 else 0.0), v


def _kodex(src: RW.Src, e1: str, e2: str, c: float) -> Optional[float]:
    o1, o2 = src.open_star(BENCH, e1), src.open_star(BENCH, e2)
    if o1 is None or o2 is None or src.seg(BENCH, e1) != src.seg(BENCH, e2):
        return None
    return o2 * (1.0 - c) / (o1 * (1.0 + c)) - 1.0


def _eval(src: RW.Src, w: dict, r: str, c: float, alt: bool, paths=False) -> dict:
    g = w["ranges"][r]
    if g["status"] != "OK":
        return {"status": g["status"]}
    e1, e2 = w["entry"], w["exit"]
    days = _hold_days(src, e1)
    one, two = g["base"], g["vol"]["picks"]
    x = RW._basket(src, one, e1, e2, days, c, alt)
    y = RW._basket(src, two, e1, e2, days, c, alt)
    same = sorted(one) == sorted(two)
    out: dict[str, Any] = {
        "status": "INVALID",
        "same": same,
        "slots_base": x["slots"],
        "slots_vol": y["slots"],
    }
    out.update(
        {k: None for k in ("ret_base", "ret_vol", "d", "dd_base", "dd_vol", "g")}
    )
    if x["ret"] is None or y["ret"] is None:
        return out
    da, pa = _dd(src, x["slots"], days, e1, c)
    db, pb = _dd(src, y["slots"], days, e1, c)
    both = da is not None and db is not None
    out.update(
        status="OK" if both else "RET_ONLY",
        ret_base=x["ret"],
        ret_vol=y["ret"],
        d=0.0 if same else y["ret"] - x["ret"],
        dd_base=da,
        dd_vol=db,
        g=(0.0 if same else da - db) if both else None,
        cash_base=[s.get("value") for s in x["slots"]].count("CASH"),
        cash_vol=[s.get("value") for s in y["slots"]].count("CASH"),
        kodex=_kodex(src, e1, e2, c),
    )
    if not both:
        out["dd_gaps"] = [
            [tag, sl["code"]] + h
            for tag, bk in (("base", x), ("vol", y))
            for sl in bk["slots"]
            for h in [_hole(src, sl, days, e1)]
            if h is not None
        ]
    if paths:
        out.update(path_base=pa, path_vol=pb)
    return out


def rows(src: RW.Src, ws: list[dict], span: str) -> list[dict]:
    out: list[dict] = []
    last: dict[str, Optional[dict]] = {}
    for w in (w for w in ws if w["span"] == span):
        y: dict[str, Any] = {
            "signal": w["signal"],
            "sub": w["sub"],
            "status": w["status"],
            "ranges": {},
        }
        if w["status"] == "OK":
            for r in RANGES:
                g = w["ranges"][r]
                p = last.get(r)
                ok = g["status"] == "OK"
                y["ranges"][r] = {
                    "status": g["status"],
                    "changed": g["vol"]["changed"] if ok else None,
                    "turn_base": (
                        len(set(p["base"]) - set(g["base"])) if ok and p else None
                    ),
                    "turn_vol": (
                        len(set(p["vol"]["picks"]) - set(g["vol"]["picks"]))
                        if ok and p
                        else None
                    ),
                    **{k: _eval(src, w, r, *KEYS[k]) for k in KEYS},
                }
                last[r] = g if ok else None
        else:
            last = {}
        out.append(y)
    return out


# ── 손 계산 사례 · 전체 ─────────────────────────────────────────────────────


def _case(src: RW.Src, w: dict, r: str) -> dict[str, Any]:
    g = w["ranges"][r]
    p = [x for x in g["vol"]["pairs"] if x["swap"]][0]
    ds = _span_days(src, w["window"][0], w["signal"])
    fb, _ = _flags(src, p["base"], ds)
    fa, _ = _flags(src, p["alt"], ds)
    idx = [n + 1 for n in range(len(fb)) if fb[n] and fa[n]]
    full = _eval(src, w, r, *KEYS["base"], paths=True)
    return {
        "signal": w["signal"],
        "window": w["window"],
        "entry": w["entry"],
        "exit": w["exit"],
        "order_base": g["order_base"],
        "pairs": g["vol"]["pairs"],
        "base": g["base"],
        "vol": g["vol"]["picks"],
        "daily": {
            "dates": [ds[n] for n in idx],
            p["base"]: _rets(src, p["base"], ds, idx),
            p["alt"]: _rets(src, p["alt"], ds, idx),
        },
        "result": full,
    }


def worked(src: RW.Src, ws: list[dict], rs: list[dict]) -> dict[str, Any]:
    by = {w["signal"]: w for w in ws if w["span"] == OFFICIAL}

    def good(x: dict, r: str) -> bool:
        g = x["ranges"].get(r)
        return bool(g and g["changed"] and g["base"]["status"] == "OK")

    cand = [x for x in rs if x["status"] == "OK"]
    for x in cand:
        if good(x, "high") and good(x, "small"):
            w = by[x["signal"]]
            return {"rule": "BOTH", "ranges": {r: _case(src, w, r) for r in RANGES}}
    per: dict[str, Any] = {}
    for r in RANGES:
        hit = [x for x in cand if good(x, r)]
        per[r] = _case(src, by[hit[0]["signal"]], r) if hit else None
    return {"rule": "PER_RANGE", "ranges": per}


def recompute(cfg: Config) -> dict[str, Any]:
    """처음부터 — 주 기록 · 분모 · 구간마다 행 · 요약 · (공식 구간) 판정 · 손 계산 사례."""
    src = RW.Src(cfg.scoring().compare())
    ws = weeks(src, cfg)
    rs = {span: rows(src, ws, span) for span in cfg.spans}
    spans: dict[str, Any] = {}
    for span in cfg.spans:
        per: dict[str, Any] = {}
        for r in RANGES:
            sm = {k: VJ.summary(rs[span], r, k) for k in KEYS}
            prs = [p for g in VJ.ok_ranges(ws, span, r) for p in g["vol"]["pairs"]]
            got = [p for p in prs if p["alt"] is not None]
            sw = [p for p in got if p["swap"]]
            per[r] = {
                "pairs": {
                    **VJ.pair_counts(ws, span, r),
                    "gap_paired": VJ.spread([p["gap"] for p in got]),
                    "gap_swapped": VJ.spread([p["gap"] for p in sw]),
                    "sd_drop_swapped": VJ.spread(
                        [p["sd_base"] - p["sd_alt"] for p in sw]
                    ),
                },
                "summary": sm,
                "turnover": VJ.turn(rs[span], r),
            }
            if span == OFFICIAL:
                per[r]["judge"] = VJ.final(sm["base"], sm["alt"])
        spans[span] = per
    return {
        "seal": src.seal,
        "weeks": ws,
        "counts": VJ.counts(ws, cfg),
        "rows": rs,
        "spans": spans,
        "worked": worked(src, ws, rs[OFFICIAL]),
    }
