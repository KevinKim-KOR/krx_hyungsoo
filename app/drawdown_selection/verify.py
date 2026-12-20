"""POC8-07 독립 검산 — 집계 · 판정 · 사전 집계 · 손검산 · POC7-05 요약 재집계(PLAN §6).

검산 쪽 주별 표(verify_calc.table · 분수)에서 다시 낸다. 실행 쪽 summary · study · report 를 부르지 않는다.
글(첫 장 · 보고서)은 verify_text 가 다시 그린다.
"""

from __future__ import annotations

from collections import Counter
from fractions import Fraction
from typing import Any, Optional

from app.drawdown_selection import protocol as P
from app.drawdown_selection import verify_calc as VC
from app.drawdown_selection import verify_text as VT

SITS, SELS, MODES = ("weak", "nonweak"), ("base", "exp"), ("base", "alt", "cost40")
GROUPS, RANGES, PERIODS = ("weak", "nonweak", "out"), ("high", "small"), ("A", "B")
LIM = {"share": Fraction(4, 5), "unknown": Fraction(1, 20), "gain": Fraction(1, 2000)}
MIN_CL = (4, 2, 2)
LABELS = {
    "SHORT_DATA": "자료 부족",
    "NOT_OBSERVED": "추가 효용 미관측",
    "TRADEOFF": "수익 · 낙폭 상충 / 방어 효과 관측",
    "CANDIDATE": "후속 전향 확인 후보",
    "RETRO": "회고 설명",
}


def _avg(xs: list) -> Optional[Fraction]:
    return sum(xs, Fraction(0)) / len(xs) if xs else None


def _m(x: dict, r: str, m: str) -> dict:
    return x["ranges"][r]["modes"][m]


def _com(x: dict, r: str, m: str) -> bool:
    return _m(x, r, m)["d"] is not None and _m(x, r, m)["kodex"] is not None


def _ddc(x: dict, r: str) -> bool:
    dd = x["ranges"][r]["dd"]
    return (
        _com(x, r, "base")
        and dd is not None
        and all(v is not None for v in dd.values())
    )


def _xs(x: dict, r: str, m: str, sel: str) -> Fraction:
    return _m(x, r, m)["ret"][sel] - _m(x, r, m)["kodex"]


def _ok_share(n: int, of: int) -> bool:
    return of > 0 and Fraction(n, of) >= LIM["share"]


def _cl(com: list, r: str, m: str) -> tuple[list, dict]:
    ids = sorted({x["cl"] for x in com})
    rows = []
    for c in ids:
        xs = [x for x in com if x["cl"] == c]
        rows.append(
            {
                "id": c,
                "n": len(xs),
                "periods": sorted({x["period"] for x in xs}),
                "excess": {s: _avg([_xs(x, r, m, s) for x in xs]) for s in SELS},
            }
        )
    single = [c for c in rows if len(c["periods"]) == 1]
    out: dict[str, Any] = {"n": len(rows), "cross": len(rows) - len(single)}
    for p in PERIODS:
        out[p] = len([c for c in single if c["periods"][0] == p])
    out.update(eq={}, sign={}, best={}, worst={})
    for s in SELS:
        vals = [c["excess"][s] for c in rows]
        out["eq"][s] = _avg(vals)
        out["sign"][s] = [
            len([v for v in vals if v > 0]),
            len([v for v in vals if v == 0]),
            len([v for v in vals if v < 0]),
        ]
        best = worst = None
        for c in rows:  # 날짜 순 · 엄격히 더 클 때만 바꿈 = 동률은 앞 묶음
            v = c["excess"][s]
            if best is None or v > best[2]:
                best = [c["id"], c["n"], v]
            if worst is None or v < worst[2]:
                worst = [c["id"], c["n"], v]
        out["best"][s], out["worst"][s] = best, worst
    return rows, out


def group(tab: list, r: str, s: str, m: str) -> dict[str, Any]:
    sched = [x for x in tab if x["situ"] == s]
    com = [x for x in sched if _com(x, r, m)]
    bad = sum(_m(x, r, m)["unknown"][k] for x in sched for k in SELS)
    tot = sum(_m(x, r, m)["slots"][k] for x in sched for k in SELS)
    hits = {}
    for k in SELS:
        e = [_xs(x, r, m, k) for x in com]
        up, eq = len([v for v in e if v > 0]), len([v for v in e if v == 0])
        hits[k] = [up, eq, len(e) - up - eq]
    g: dict[str, Any] = {
        "sched": len(sched),
        "common": len(com),
        "unknown": [bad, tot],
        "cash": {k: sum(_m(x, r, m)["cash"][k] for x in sched) for k in SELS},
        "idle": {
            k: _avg([Fraction(_m(x, r, m)["cash"][k], 3) for x in com]) for k in SELS
        },
        "mean": {"kodex": _avg([_m(x, r, m)["kodex"] for x in com])},
        "excess": {k: _avg([_xs(x, r, m, k) for x in com]) for k in SELS},
        "d": _avg([_m(x, r, m)["d"] for x in com]),
        "hits": hits,
        "pos": {"kodex": len([x for x in com if _m(x, r, m)["kodex"] > 0])},
        "period": {},
    }
    for k in SELS:
        g["mean"][k] = _avg([_m(x, r, m)["ret"][k] for x in com])
        g["pos"][k] = len([x for x in com if _m(x, r, m)["ret"][k] > 0])
    for p in PERIODS:
        xs = [x for x in com if x["period"] == p]
        g["period"][p] = {
            "n": len(xs),
            "excess": {k: _avg([_xs(x, r, m, k) for x in xs]) for k in SELS},
        }
    g["clusters"], g["cl"] = _cl(com, r, m) if s in SITS else ([], None)
    gate = {"sched": bool(sched), "common": _ok_share(len(com), len(sched))}
    gate["unknown"] = tot > 0 and Fraction(bad, tot) <= LIM["unknown"]
    g["dd"] = None
    if m == "base":
        dd = [x for x in com if _ddc(x, r)]
        mean = {
            k: _avg([x["ranges"][r]["dd"][k] for x in dd]) for k in ("kodex", *SELS)
        }
        imp = {k: (mean[k] - mean["kodex"]) if dd else None for k in SELS}
        exc = {k: _avg([_xs(x, r, m, k) for x in dd]) for k in SELS}
        g["dd"] = {"n": len(dd), "mean": mean, "improve": imp, "excess": exc}
        gate["dd"] = _ok_share(len(dd), len(sched))
    gate["ok"] = all(gate.values())
    g["gate"] = gate
    return g


def _gt0(x: Optional[Fraction]) -> bool:
    return x is not None and x > 0


def verdict(gb: dict, ga: dict, g40: dict, sel: str, cls_ok: bool) -> dict[str, Any]:
    cl = gb["cl"]
    enough = cl is not None and cl["n"] >= MIN_CL[0]
    enough = enough and cl["A"] >= MIN_CL[1] and cl["B"] >= MIN_CL[2]
    data_ok = bool(cls_ok and gb["gate"]["ok"])
    out: dict[str, Any] = {"data_ok": data_ok, "cluster_ok": bool(enough)}
    out.update(kind=None, conditions=None)
    if not (data_ok and enough):
        code = "SHORT_DATA"
    else:
        ex, imp = gb["excess"][sel], gb["dd"]["improve"][sel]
        out["conditions"] = {
            "gain": ex >= LIM["gain"],
            "periods": _gt0(gb["period"]["A"]["excess"][sel])
            and _gt0(gb["period"]["B"]["excess"][sel]),
            "eq": _gt0(cl["eq"][sel]),
            "majority": cl["sign"][sel][0] * 2 > cl["n"],
            "cost40": bool(g40["gate"]["ok"]) and _gt0(g40["excess"][sel]),
            "alt": bool(ga["gate"]["ok"]) and _gt0(ga["excess"][sel]),
            "dd": _gt0(gb["dd"]["excess"][sel]) and imp >= 0,
        }
        if ex <= 0 and imp <= 0:
            code = "NOT_OBSERVED"
        elif (ex < 0 and imp > 0) or (ex == 0 and imp > 0):
            code, out["kind"] = "TRADEOFF", "defense" if ex < 0 else "defense_only"
        elif ex > 0 and imp < 0:
            code, out["kind"] = "TRADEOFF", "risk"
        else:
            code = "CANDIDATE" if all(out["conditions"].values()) else "RETRO"
    out["code"], out["label"] = code, LABELS[code]
    return out


def situ_diff(hg: dict, sel: str) -> dict[str, Any]:
    w, n = hg["weak"]["base"], hg["nonweak"]["base"]

    def minus(a: Any, b: Any) -> Optional[Fraction]:
        return a - b if a is not None and b is not None else None

    out: dict[str, Any] = {"all": minus(n["excess"][sel], w["excess"][sel])}
    for p in PERIODS:
        out[p] = minus(n["period"][p]["excess"][sel], w["period"][p]["excess"][sel])
    both = [out[p] for p in PERIODS]
    if all(v is not None and v > 0 for v in both):
        out["status"] = "up"
    elif all(v is not None and v < 0 for v in both):
        out["status"] = "down"
    else:
        out["status"] = "unconfirmed"
    return out


def result(tab: list) -> dict[str, Any]:
    groups = {
        r: {s: {m: group(tab, r, s, m) for m in MODES} for s in GROUPS} for r in RANGES
    }
    n = len([x for x in tab if x["situ"] != "check"])
    cls = {"n": n, "of": len(tab), "ok": _ok_share(n, len(tab))}
    hg = groups["high"]
    v = {
        s: {
            k: verdict(hg[s]["base"], hg[s]["alt"], hg[s]["cost40"], k, cls["ok"])
            for k in SELS
        }
        for s in SITS
    }
    return {
        "classified": cls,
        "groups": groups,
        "verdicts": v,
        "diff": {k: situ_diff(hg, k) for k in SELS},
    }


# ── 사전 집계(손익 전 · 날짜 · 분류 · 칸 유무 · 분모 · 묶음) ──────────────────────────────────
def pre_counts(src: dict, tab: list, extra: dict) -> dict[str, Any]:
    st, d = extra["st"], src["dates"]
    situ = Counter(x["situ"] for x in tab)
    out: dict[str, Any] = {"weeks": len(tab)}
    out["periods"] = {p: len([x for x in tab if x["period"] == p]) for p in PERIODS}
    keys = ("weak", "nonweak", "out", "check")
    out["situ"] = {k: situ[k] for k in keys}
    out["situ_by_period"] = {
        k: {
            p: len([x for x in tab if (x["situ"], x["period"]) == (k, p)])
            for p in PERIODS
        }
        for k in keys
    }
    out["mask_changed"] = st["mask"]
    every = Counter(st["situ"])
    out["p806_situ"] = {k: every[k] for k in ("check", "out", *SITS)}
    out["axis"] = {"days": len(d), "first": d[0], "last": d[-1]}
    den: dict[str, Any] = {}
    for r in RANGES:
        den[r] = {}
        for g in GROUPS:
            xs = [x for x in tab if x["situ"] == g]
            den[r][g] = {
                "sched": len(xs),
                "common": {m: len([x for x in xs if _com(x, r, m)]) for m in MODES},
                "dd": len([x for x in xs if _ddc(x, r)]),
                "unknown_base": [
                    sum(_m(x, r, "base")["unknown"][k] for x in xs for k in SELS),
                    sum(_m(x, r, "base")["slots"][k] for x in xs for k in SELS),
                ],
                "cash_base": sum(_m(x, r, "base")["cash"][k] for x in xs for k in SELS),
                "same": len([x for x in xs if x["ranges"][r]["same"] is True]),
            }
    out["denominators"] = den
    out["invalid_small_base"] = [
        x["j"] for x in tab if _m(x, "small", "base")["status"] == "INVALID"
    ]
    out["cash_high_base"] = [
        x["j"] for x in tab if sum(_m(x, "high", "base")["cash"].values()) > 0
    ]
    out["runs"] = dict(st["runs"])
    ids = sorted({x["cl"] for x in tab if x["cl"] is not None})
    rows = []
    for c in ids:
        xs = [x for x in tab if x["cl"] == c]
        ps = sorted({x["period"] for x in xs})
        row = {
            "id": c,
            "weak": 0,
            "nonweak": 0,
            "period": ps[0] if len(ps) == 1 else "AB",
        }
        for x in xs:
            row[x["situ"]] += 1
        rows.append(row)
    out["clusters"] = rows
    by: dict[str, Any] = {}
    for k in SITS:
        per: dict[str, set] = {}
        for x in tab:
            if x["situ"] == k and _com(x, "high", "base"):
                per.setdefault(x["cl"], set()).add(x["period"])
        one = [v for v in per.values() if len(v) == 1]
        by[k] = {
            "all": len(per),
            "A": one.count({"A"}),
            "B": one.count({"B"}),
            "cross": len(per) - len(one),
        }
    out["clusters_by_situ"] = by
    dd = [x["j"] for x in tab if x["situ"] in SITS and _com(x, "high", "base")]
    first = {}
    for r in RANGES:
        hit = [
            x["j"]
            for x in tab
            if x["situ"] in SITS
            and _com(x, r, "base")
            and x["ranges"][r]["same"] is False
        ]
        first[r] = hit[0] if hit else None
    out["hand"] = {"first_dd": min(dd) if dd else None, "first_diff": first}
    rv = extra["rows"]
    out["repro_valid"] = {
        r: {
            m: len(
                [w for w in src["weeks"] if rv[(w["signal"], r)][m]["d"] is not None]
            )
            for m in MODES
        }
        for r in RANGES
    }
    return out


# ── 손검산 주 · 빠진 주 · POC7-05 요약 재집계 ───────────────────────────────────────────────
def hand(src: dict, tab: list, extra: dict, j: Optional[str]) -> Optional[dict]:
    if j is None:
        return None
    x = next(y for y in tab if y["j"] == j)
    pa = src["apos"]
    e1, e2 = pa[x["d0"]], pa[x["d5"]]
    out: dict[str, Any] = {
        k: x[k] for k in ("j", "d0", "d5", "situ", "cl", "k", "h60", "k5")
    }
    out["x1"] = Fraction(x["k"], x["h60"]) - 1
    out["x2"] = Fraction(x["k"], x["k5"]) - 1
    out["cost"], out["ranges"] = VC.COSTS["base"][0], {}
    for r in RANGES:
        e = extra["rows"][(j, r)]["base"]
        if not _ddc(x, r):
            out["ranges"][r] = {"note": f"평가 불가 주({e['status']})"}
            continue
        kb = VC.basket(src, [P.BENCH], e1, e2, "base")
        one: dict[str, Any] = {"kodex": e["kodex"], "d": e["d"], "sel": {}}
        one.update(kodex_path=kb["path"], kodex_dd=x["ranges"][r]["dd"]["kodex"])
        for k in SELS:
            b = VC.basket(src, x["ranges"][r]["codes"][k], e1, e2, "base")
            one["sel"][k] = {
                "slots": [
                    {
                        "code": s["code"],
                        "entry_px": s.get("entry_px"),
                        "exit_px": s.get("exit_px"),
                        "value": s.get("value"),
                    }
                    for s in b["slots"]
                ],
                "ret": b["ret"],
                "excess": b["ret"] - e["kodex"],
                "path": b["path"],
                "dd": x["ranges"][r]["dd"][k],
            }
        out["ranges"][r] = one
    return out


def missing(tab: list) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for r in RANGES:
        out[r] = {}
        for m in MODES:
            xs = []
            for x in tab:
                e = _m(x, r, m)
                if x["situ"] == "check":
                    xs.append([x["j"], x["situ"], "시장 분류 확인 필요"])
                elif e["d"] is None:
                    xs.append([x["j"], x["situ"], f"묶음 평가 불가({e['status']})"])
                elif e["kodex"] is None:
                    xs.append([x["j"], x["situ"], "KODEX 200 값 없음"])
                elif m == "base" and not _ddc(x, r):
                    xs.append([x["j"], x["situ"], "낙폭 경로 없음"])
            out[r][m] = xs
    return out


def _slot_ret(s: dict, cost: Fraction) -> Optional[Fraction]:
    if s.get("value") == "CASH":
        return Fraction(0)
    if s.get("entry_px") is None or s.get("exit_px") is None:
        return None
    return s["exit_px"] * (1 - cost) / (s["entry_px"] * (1 + cost)) - 1


def reconcile(src: dict, extra: dict) -> dict[str, Any]:
    """POC7-05 원래 유효 주에서 요약 칸(두 식 평균 · Δ · KODEX 200 칸)을 다시 내 report.json 과 대조."""
    out: dict[str, Any] = {}
    bad: list[str] = []
    for r in RANGES:
        out[r] = {}
        for m in MODES:
            cost = VC.COSTS[m][0]
            ev = [extra["rows"][(w["signal"], r)][m] for w in src["weeks"]]
            valid = [e for e in ev if e["d"] is not None]
            kx = [e for e in valid if e.get("kodex") is not None]
            hit = {}
            for k in SELS:
                rs = [
                    (_slot_ret(s, cost), e["kodex"])
                    for e in kx
                    for s in e[f"slots_{k}"]
                ]
                rs = [(a, b) for a, b in rs if a is not None]
                hit[k] = (
                    Fraction(len([1 for a, b in rs if a > b]), len(rs)) if rs else None
                )
            one = {
                "scheduled": len(ev),
                "valid": len(valid),
                "invalid": len([e for e in ev if e["status"] == "INVALID"]),
                "mean_base": _avg([e["ret_base"] for e in valid]),
                "mean_exp": _avg([e["ret_exp"] for e in valid]),
                "delta": _avg([e["d"] for e in valid]),
                "kodex": {
                    "weeks": len(kx),
                    "base_excess": _avg([e["ret_base"] - e["kodex"] for e in kx]),
                    "exp_excess": _avg([e["ret_exp"] - e["kodex"] for e in kx]),
                    "base_hit": hit["base"],
                    "exp_hit": hit["exp"],
                },
            }
            want = {k: src["summary"][r][m][k] for k in one}
            bad += VC.diff(want, VC.plain(one), f"summary.{r}.{m}")
            out[r][m] = one
    if bad:
        raise VC.VerifyStop(
            f"POC7-05 요약이 독립 재집계와 다름 {len(bad)}곳: {bad[:4]}"
        )
    return out


def _pre(src: dict) -> tuple[list, dict, dict]:
    tab, extra = VC.table(src)
    pre = pre_counts(src, tab, extra)
    if pre["p806_situ"] != src["p6"]["situ"] or pre["axis"] != src["p6"]["axis"]:
        raise VC.VerifyStop("POC8-06 공식 분류 수 · 축이 검산 쪽 셈과 다름")
    return tab, extra, pre


def pre_only(src: dict) -> dict:
    """잠금 전(count · lock · run 앞) — 주별 표 · 기록 행 재계산 대조 · 사전 집계만(집계 · 판정 없음)."""
    return VC.plain(_pre(src)[2])


def from_src(src: dict) -> tuple[list, dict, dict]:
    """검산 쪽 주별 표 · 결과(첫 장 전) · 사전 집계 — 모두 실수로(기록 대조용)."""
    tab, extra, pre = _pre(src)
    res = result(tab)
    res["span"] = {"n": len(tab), "first": tab[0]["j"], "last": tab[-1]["j"]}
    res["counts"] = pre
    res["hand"] = hand(src, tab, extra, pre["hand"]["first_dd"])
    res["missing"] = missing(tab)
    res["reconcile"] = reconcile(src, extra)
    return VC.plain(tab), VC.plain(res), VC.plain(pre)


first_page, report_md = VT.first_page, VT.report_md
