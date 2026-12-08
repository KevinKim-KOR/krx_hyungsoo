"""독립 다시 셈 — 공식 실행과 다른 읽기 경로 · 다른 구현으로 표본 · D20 · 지표 · 판정 · 첫 장 · 사례를 다시 만든다.

```text
읽기    봉인 확인(전후 같음) → reader 계열(K.load_panel)을 종목별 날짜 사전으로 · 그날 지수명은 원시 행(DA.read_raw)
        (공식 실행은 POC7-01 행렬 data.load 를 쓴다 — 여기서는 행렬을 만들지 않는다)
신호    ISO (연, 주) 묶음의 마지막 거래일 · 축의 마지막 날이 든 주는 뺌 · 창 = 끝 − 30일 이후 첫 축 날짜(이분 탐색)
규칙    이름 제외(weekly.name_excluded) · 분류(classify.label · is_domestic_equity)는 POC7-01 고정 규칙을 그대로 쓰고
        대상 · 대표 · 그룹 · 짝 · 보류 · D20 · 평균 · 판정은 여기서 따로 구현 · 블록 비교 = study.bootstrap(판정 Q6)
```
"""

from __future__ import annotations

import bisect
import datetime as dt
import hashlib
import json
import math
from fractions import Fraction
from pathlib import Path
from typing import Any, Optional

from app import krx_sealed_reader as K
from app.entry_timing import classify as CL
from app.entry_timing import data as DA
from app.entry_timing import protocol as EP
from app.entry_timing.study import bootstrap
from app.entry_timing.weekly import name_excluded
from app.ml_evidence import store
from app.weak_streak import protocol as P

CheckRequired = P.CheckRequired
HOLDS = tuple(P.HOLD)


class Src:
    """종목 → 날짜 → (연결 가격 · 가격 구간 · 이름 · 지수명 · 원 종가) · 시장 축 · 봉인 요약."""

    def __init__(self, axis: list[str], rows: dict[str, dict[str, tuple]], seal: dict):
        self.axis = axis
        self.rows = rows
        self.seal = seal
        self.pos = {d: n for n, d in enumerate(axis)}

    def at(self, code: str, n: Optional[int]) -> Optional[tuple]:
        return None if n is None else self.rows[code].get(self.axis[n])


def _seal(cfg: P.Config) -> dict:
    try:
        got = K.verify_sealed_source(
            cfg.db, version_id=cfg.version, expected_content_sha256=cfg.content_sha
        )
    except K.SealedSourceError as e:
        raise CheckRequired(f"봉인 판 확인 실패(검산): {e}"[:300]) from e
    if cfg.file_sha is not None and got.get("file_sha256") != cfg.file_sha:
        raise CheckRequired("봉인 파일 해시가 고정값과 다름(검산)")
    return got


def load(cfg: P.Config) -> Src:
    csv_sha = store.sha256_file(Path(cfg.csv_path))
    if cfg.csv_sha is not None and csv_sha != cfg.csv_sha:
        raise CheckRequired("기본정보 CSV 해시가 고정값과 다름(검산)")
    before = _seal(cfg)
    sp = K.load_panel(cfg.db, version_id=cfg.version)
    raw = DA.read_raw(cfg.db, cfg.version)
    try:
        K.assert_same_source(before, _seal(cfg))
    except K.SealedSourceError as e:
        raise CheckRequired(f"검산 중 봉인 판 바뀜: {e}"[:300]) from e
    rows: dict[str, dict[str, tuple]] = {}
    for code, s in sp.series.items():
        per = {}
        for n, d in enumerate(s.dates):
            ch = s.chain[n]
            price = ch if (ch is not None and s.close_status[n] == K.CLOSE_OK) else None
            if price is not None and not (math.isfinite(price) and price > 0):
                raise CheckRequired(f"{code} {d} 연결값 비유한 · 0 이하(검산)")
            per[d] = (price, s.segment[n], s.name[n], raw[code][d][5], s.close[n])
        rows[code] = per
    keep = ("file_sha256", "content_sha256", "member_dates", "first_date", "last_date")
    seal = {k: before[k] for k in keep}
    seal["csv_sha256"] = csv_sha
    return Src(list(sp.dates), rows, seal)


def signal_pairs(axis: list[str], span: tuple) -> list[tuple[int, int]]:
    """ISO 주마다 마지막 거래일(축 끝이 든 주 제외) · 범위 안 신호와 바로 앞 신호."""
    last: dict[tuple, int] = {}
    for n, d in enumerate(axis):
        last[dt.date.fromisoformat(d).isocalendar()[:2]] = n
    end_week = dt.date.fromisoformat(axis[-1]).isocalendar()[:2]
    sig = sorted(n for k, n in last.items() if k != end_week)
    out = []
    for k, n in enumerate(sig):
        if span[0] <= axis[n] <= span[1]:
            if k == 0:
                raise CheckRequired("첫 신호의 직전 신호가 없음(검산)")
            out.append((n, sig[k - 1]))
    return out


def start_of(axis: list[str], n: int) -> Optional[int]:
    target = (
        dt.date.fromisoformat(axis[n]) - dt.timedelta(days=P.LOOKBACK)
    ).isoformat()
    if target < axis[0]:
        return None
    return bisect.bisect_left(axis, target)


def price_ratio(src: Src, code: str, a: int, b: Optional[int]) -> Optional[Fraction]:
    x, y = src.at(code, a), src.at(code, b)
    if x is None or y is None or x[1] != y[1] or x[0] is None or y[0] is None:
        return None
    return Fraction(x[0]) / Fraction(y[0])


def blocked(src: Src, code: str, n: int) -> Optional[str]:
    if n + P.HORIZON >= len(src.axis):
        return "AXIS_SHORT"
    base = src.at(code, n)
    nxt = [src.at(code, n + k) for k in range(1, P.HORIZON + 1)]
    if any(r is None for r in nxt):
        return "NO_ROW"
    if any(r[1] != base[1] for r in nxt):
        return "SEG_BREAK"
    if any(r[0] is None for r in nxt):
        return "NO_PRICE"
    return None


def digest(obj: Any) -> str:
    return hashlib.sha256(EP.dumps(obj)).hexdigest()


def _variant(src: Src, n: int, de: list, bidx: str, v: str) -> dict[str, Any]:
    keys = (
        "ex_estimated",
        "ex_futures_index",
        "ex_bench_index",
        "ex_no_now",
        "ex_no_prev",
    )
    c = {k: 0 for k in keys}
    bench, bench_ok, targets, by_index = [], [], [], {}
    for code, lab, idx, now, prev in de:
        if not CL.is_domestic_equity(lab, v):
            c["ex_estimated"] += 1
        elif "선물" in idx:
            c["ex_futures_index"] += 1
        elif idx == bidx:
            c["ex_bench_index"] += 1
            bench.append(code)
            if now is not None and prev is not None:
                bench_ok.append(code)
        elif now is None:
            c["ex_no_now"] += 1
        elif prev is None:
            c["ex_no_prev"] += 1
        else:
            targets.append((code, lab))
            if idx not in by_index or code < by_index[idx][0]:
                by_index[idx] = (code, idx, now, prev, lab)
    reps = sorted(by_index.values())
    t = [r for r in reps if r[2] < 0 <= r[3]]
    q = [r for r in reps if r[2] < 0 and r[3] < 0]
    within = sorted(
        (abs(a[2] - b[2]), a[0], b[0], a, b)
        for a in t
        for b in q
        if abs(a[2] - b[2]) <= P.BAND
    )
    taken: set = set()
    pairs = []
    holds = {k: 0 for k in HOLDS}
    for d, ca, cb, a, b in within:
        if ca in taken or cb in taken:
            continue
        taken |= {ca, cb}
        why = blocked(src, ca, n) or blocked(src, cb, n)
        if why is not None:
            holds[why] += 1
        pairs.append(
            {
                "turn": [a[0], a[1], float(a[2]), float(a[3]), a[4]],
                "persist": [b[0], b[1], float(b[2]), float(b[3]), b[4]],
                "turn_seg": src.at(a[0], n)[1],
                "persist_seg": src.at(b[0], n)[1],
                "diff": float(d),
                "hold": why,
            }
        )
    n_off = sum(1 for _, lab in targets if lab == CL.OFF_DE)
    r_off = sum(1 for r in reps if r[4] == CL.OFF_DE)
    c.update(
        valid=len(targets),
        valid_official=n_off,
        valid_estimated=len(targets) - n_off,
        reps=len(reps),
        reps_official=r_off,
        reps_estimated=len(reps) - r_off,
        now_zero=sum(1 for r in reps if r[2] == 0),
        now_pos=sum(1 for r in reps if r[2] > 0),
        turn=len(t),
        persist=len(q),
        pairs=len(pairs),
        pairs_estimated=sum(
            1 for x in pairs if {x["turn"][4], x["persist"][4]} != {CL.OFF_DE}
        ),
        turn_unmatched=len(t) - len(pairs),
        persist_unmatched=len(q) - len(pairs),
        pairs_evaluable=len(pairs) - sum(holds.values()),
    )
    c.update({"hold_" + k: holds[k] for k in HOLDS})
    return {
        "counts": c,
        "bench_group": bench,
        "bench_group_rep": min(bench_ok) if bench_ok else None,
        "targets_sha": digest([x[0] for x in targets]),
        "reps_sha": digest([[r[0], r[1]] for r in reps]),
        "turn": [[r[0], r[1], float(r[2]), float(r[3]), r[4]] for r in t],
        "persist": [[r[0], r[1], float(r[2]), float(r[3]), r[4]] for r in q],
        "pairs": pairs,
    }


def week(
    src: Src, labels: dict, dic: dict, subs: tuple, n: int, m: int
) -> dict[str, Any]:
    axis = src.axis
    s, sp = start_of(axis, n), start_of(axis, m)
    bn = price_ratio(src, P.BENCH, n, s)
    bp = price_ratio(src, P.BENCH, m, sp)
    bidx = src.at(P.BENCH, n)[3]
    sub = next((k for k, (lo, hi) in enumerate(subs) if lo <= axis[n] <= hi), None)
    rec: dict[str, Any] = {
        "signal": axis[n],
        "prev": axis[m],
        "window": [None if s is None else axis[s], axis[n]],
        "window_prev": [None if sp is None else axis[sp], axis[m]],
        "sub": sub,
        "d20_days": (
            [axis[n + 1], axis[n + P.HORIZON]] if n + P.HORIZON < len(axis) else None
        ),
        "bench": {
            "index": bidx,
            "ret_now": None if bn is None else float(bn - 1),
            "ret_prev": None if bp is None else float(bp - 1),
        },
    }
    if bn is None or bp is None:
        rec.update(status="BENCH_INVALID", common=None, unknown=None)
        rec["variants"] = {v: None for v in P.VARIANTS}
        return rec
    common = {"listed": 0, "ex_name": 0, "ex_not_de": 0, "ex_unknown": 0}
    unknown: dict[str, int] = {}
    de = []
    for code in sorted(src.rows):
        r = src.at(code, n)
        if r is None:
            continue
        common["listed"] += 1
        if name_excluded(r[2]):
            common["ex_name"] += 1
            continue
        if r[3] not in labels:
            labels[r[3]] = CL.label(r[3], dic)
        lab, why = labels[r[3]]
        if lab == CL.UNKNOWN:
            common["ex_unknown"] += 1
            unknown[why] = unknown.get(why, 0) + 1
            continue
        if lab not in (CL.OFF_DE, CL.EST_DE):
            common["ex_not_de"] += 1
            continue
        now, prev = price_ratio(src, code, n, s), price_ratio(src, code, m, sp)
        de.append(
            (
                code,
                lab,
                r[3],
                None if now is None else now - bn,
                None if prev is None else prev - bp,
            )
        )
    rec.update(status="OK", common=common, unknown=unknown)
    rec["variants"] = {v: _variant(src, n, de, bidx, v) for v in P.VARIANTS}
    return rec


def denominator(weeks: list[dict], subs: tuple) -> dict[str, Any]:
    ok = [w for w in weeks if w["status"] == "OK"]
    common = {
        k: sum(w["common"][k] for w in ok)
        for k in ("listed", "ex_name", "ex_not_de", "ex_unknown")
    }
    unknown: dict[str, int] = {}
    for w in ok:
        for k, x in w["unknown"].items():
            unknown[k] = unknown.get(k, 0) + x
    out: dict[str, Any] = {
        "weeks": len(weeks),
        "weeks_bench_invalid": len(weeks) - len(ok),
        "first": weeks[0]["signal"] if weeks else None,
        "last": weeks[-1]["signal"] if weeks else None,
        "common": common,
        "unknown": unknown,
        "weeks_sha": digest(weeks),
        "variants": {},
    }
    for v in P.VARIANTS:
        vs = [(w, w["variants"][v]) for w in ok]
        keys = list(vs[0][1]["counts"]) if vs else []
        ev = [(w, x) for w, x in vs if x["counts"]["pairs_evaluable"] > 0]
        other = [w for w, x in vs if x["bench_group_rep"] not in (None, P.BENCH)]
        plist = [
            [w["signal"], pr["turn"][0], pr["persist"][0], pr["hold"]]
            for w in weeks
            if w["status"] == "OK"
            for pr in w["variants"][v]["pairs"]
        ]
        out["variants"][v] = {
            "totals": {k: sum(x["counts"][k] for _, x in vs) for k in keys},
            "weeks_with_pair": sum(1 for _, x in vs if x["counts"]["pairs"] > 0),
            "weeks_evaluable": len(ev),
            "subs": [
                {
                    "weeks": sum(1 for w in weeks if w["sub"] == k),
                    "weeks_evaluable": sum(1 for w, _ in ev if w["sub"] == k),
                    "pairs_evaluable": sum(
                        x["counts"]["pairs_evaluable"] for w, x in ev if w["sub"] == k
                    ),
                }
                for k in range(len(subs))
            ],
            "bench_group": {
                "excluded": sum(x["counts"]["ex_bench_index"] for _, x in vs),
                "weeks": sum(1 for _, x in vs if x["bench_group"]),
                "weeks_rep_not_bench": len(other),
                "first_week_rep_not_bench": other[0]["signal"] if other else None,
                "reps_not_bench": sorted(
                    {w["variants"][v]["bench_group_rep"] for w in other}
                ),
            },
            "first_week": ev[0][0]["signal"] if ev else None,
            "first_pairs": (
                [
                    [pr["turn"][0], pr["persist"][0], pr["hold"]]
                    for pr in ev[0][1]["pairs"]
                ]
                if ev
                else []
            ),
            "pairs_sha": digest(plist),
        }
    return out


def _avg(xs: list) -> Optional[float]:
    return math.fsum(xs) / len(xs) if xs else None


def low20(src: Src, code: str, n: int) -> float:
    base = src.at(code, n)[0]
    worst = 0.0
    for k in range(1, P.HORIZON + 1):
        worst = min(worst, src.at(code, n + k)[0] / base - 1.0)
    return worst


def outcomes(src: Src, weeks: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for v in P.VARIANTS:
        rows = []
        for w in weeks:
            n = src.pos[w["signal"]]
            got = []
            for pr in (
                (w["variants"][v] or {}).get("pairs", []) if w["status"] == "OK" else []
            ):
                if pr["hold"] is None:
                    a, b = low20(src, pr["turn"][0], n), low20(src, pr["persist"][0], n)
                    got.append([a, b, a - b])
                else:
                    got.append(None)
            ok = [g for g in got if g is not None]
            rows.append(
                {
                    "signal": w["signal"],
                    "sub": w["sub"],
                    "pairs": got,
                    "n": len(ok),
                    "value": _avg([g[2] for g in ok]),
                    "turn": _avg([g[0] for g in ok]),
                    "persist": _avg([g[1] for g in ok]),
                }
            )
        out[v] = rows
    return out


def stats(rows: list[dict], n_subs: int) -> dict[str, Any]:
    vals = [r["value"] for r in rows]
    have = [x for x in vals if x is not None]
    flat = [g for r in rows for g in r["pairs"] if g is not None]
    by_sub = []
    for k in range(n_subs):
        mine = [r for r in rows if r["sub"] == k]
        xs = [r["value"] for r in mine if r["value"] is not None]
        by_sub.append(
            {
                "slots": len(mine),
                "weeks": len(xs),
                "pairs": sum(r["n"] for r in mine),
                "mean": _avg(xs),
            }
        )
    return {
        "slots": len(vals),
        "weeks": len(have),
        "pairs": len(flat),
        "overall": _avg(have),
        "bootstrap": bootstrap(vals),
        "turn_d20": _avg([r["turn"] for r in rows if r["turn"] is not None]),
        "persist_d20": _avg([r["persist"] for r in rows if r["persist"] is not None]),
        "pairs_pos": sum(1 for g in flat if g[2] > 0),
        "pairs_zero": sum(1 for g in flat if g[2] == 0),
        "pairs_neg": sum(1 for g in flat if g[2] < 0),
        "subs": by_sub,
    }


def judge(st: dict[str, Any]) -> dict[str, Any]:
    ov, lo = st["overall"], st["bootstrap"]["lo"]
    req = {
        "weeks": st["weeks"] >= P.WEEKS_MIN,
        "pairs": st["pairs"] >= P.PAIRS_MIN,
        "subs": min((s["weeks"] for s in st["subs"]), default=0) >= P.SUB_WEEKS_MIN,
    }
    wins = len([s for s in st["subs"] if s["mean"] is not None and s["mean"] > 0])
    crit = {
        "c1": ov is not None and ov >= P.DIFF_MIN,
        "c2": wins >= P.SUB_WINS_MIN,
        "c3": lo is not None and lo > 0,
    }
    if ov is None or False in req.values():
        code = "UNDECIDABLE"
    elif ov <= 0:
        code = "NOT_OBSERVED"
    elif False in crit.values():
        code = "RETRO"
    else:
        code = "CANDIDATE"
    return {
        "code": code,
        "name": P.VERDICTS[code],
        "requirements": req,
        "criteria": crit,
        "sub_positive": wins,
    }


def page(st: dict, jd: dict, counts: dict) -> dict[str, Any]:
    def sign(v: str) -> Optional[str]:
        ov = st[v]["overall"]
        return None if ov is None else ("NONPOS" if ov <= 0 else "POS")

    signs = [sign(v) for v in P.VARIANTS]
    same = all(x == signs[0] for x in signs)
    return {
        "verdict": jd[P.BASE_VARIANT]["name"],
        "answer": P.ANSWERS[jd[P.BASE_VARIANT]["code"]],
        "scope": P.SCOPE,
        "diff_note": P.DIFF_NOTE,
        "variants": {
            v: {
                "name": P.VARIANT_NAMES[v],
                "weeks": st[v]["weeks"],
                "pairs": st[v]["pairs"],
                "overall": st[v]["overall"],
                "lo": st[v]["bootstrap"]["lo"],
                "hi": st[v]["bootstrap"]["hi"],
                "verdict": jd[v]["name"],
                "direction": None if sign(v) is None else P.DIRECTION[sign(v)],
            }
            for v in P.VARIANTS
        },
        "direction_same": same,
        "direction_note": (
            None
            if same
            else "두 분류 변형의 결과 방향이 다름 — 공식 판정은 MAIN(공식 일치 + 명칭 추정)"
        ),
        "bench_excluded": counts["variants"][P.BASE_VARIANT]["bench_group"],
        "limits": list(P.LIMITS),
        "price_note": P.PRICE_NOTE,
    }


def _pt(src: Src, code: str, n: int) -> list:
    r = src.at(code, n)
    return [src.axis[n], float(r[0]), float(r[4]), r[1]]


def example(src: Src, weeks: list[dict], outs: dict) -> dict[str, Any]:
    v = P.BASE_VARIANT
    hit = [
        k
        for k, w in enumerate(weeks)
        if w["status"] == "OK" and w["variants"][v]["counts"]["pairs_evaluable"]
    ]
    if not hit:
        return {"week": None, "pairs": [], "first_pair": None}
    w, o = weeks[hit[0]], outs[v][hit[0]]
    n, m = src.pos[w["signal"]], src.pos[w["prev"]]
    s, sp = src.pos[w["window"][0]], src.pos[w["window_prev"][0]]
    rows = [
        {
            "turn": pr["turn"],
            "turn_name": src.at(pr["turn"][0], n)[2],
            "persist": pr["persist"],
            "persist_name": src.at(pr["persist"][0], n)[2],
            "diff": pr["diff"],
            "hold": pr["hold"],
            "d20": g,
        }
        for pr, g in zip(w["variants"][v]["pairs"], o["pairs"])
    ]
    first = [k for k, r in enumerate(rows) if r["hold"] is None]

    def side(code: str) -> dict:
        return {
            "code": code,
            "name": src.at(code, n)[2],
            "window": [_pt(src, code, s), _pt(src, code, n)],
            "window_prev": [_pt(src, code, sp), _pt(src, code, m)],
            "path": [_pt(src, code, n + k) for k in range(P.HORIZON + 1)],
        }

    fp = None
    if first:
        r = rows[first[0]]
        fp = {
            "order": first[0],
            "turn": side(r["turn"][0]),
            "persist": side(r["persist"][0]),
            "bench": {
                "code": P.BENCH,
                "window": [_pt(src, P.BENCH, s), _pt(src, P.BENCH, n)],
                "window_prev": [_pt(src, P.BENCH, sp), _pt(src, P.BENCH, m)],
            },
            "d20": r["d20"],
        }
    return {
        "week": w["signal"],
        "prev": w["prev"],
        "window": w["window"],
        "window_prev": w["window_prev"],
        "d20_days": w["d20_days"],
        "week_value": o["value"],
        "pairs": rows,
        "first_pair": fp,
    }


def recompute(cfg: P.Config) -> dict[str, Any]:
    """공식 기록의 결과 칸을 처음부터 — 봉인 · 분모 · 표본 · 쌍 성과 · 지표 · 판정 · 첫 장 · 사례."""
    src = load(cfg)
    dic = CL.load_dictionary(Path(cfg.csv_path))
    labels: dict = {}
    weeks = [
        week(src, labels, dic, cfg.subs, n, m)
        for n, m in signal_pairs(src.axis, cfg.span)
    ]
    weeks = _round(weeks)
    counts = denominator(weeks, cfg.subs)
    outs = outcomes(src, weeks)
    st = {v: stats(outs[v], len(cfg.subs)) for v in P.VARIANTS}
    jd = {v: judge(st[v]) for v in P.VARIANTS}
    return {
        "seal": src.seal,
        "counts": counts,
        "weeks": weeks,
        "outcomes": outs,
        "stats": st,
        "judgment": jd,
        "first_page": page(st, jd, counts),
        "cases": example(src, weeks, outs),
    }


def _round(obj: Any) -> Any:
    """기록과 같은 꼴(JSON 왕복)."""
    return json.loads(EP.dumps(obj))
