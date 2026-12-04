"""독립 다시 계산 — 실행 쪽 data · signals · paths · study 를 부르지 않는 다른 구현(PLAN §4 · D4 · AC1 · AC3).

```text
입력     잠긴 입력 사본(Decimal 로 1/100 정수 · 정수가 아니면 확인 필요) · 069500 = 봉인 reader 계열 + 자체 SQL 원시 시가
신호     고점 = 단조 덱 · 사례 = 상태 바뀜 목록 · 사례마다 사건 목록(첫 확인 · 그 앞 첫 조기 · 그 사이 첫 무효화)
경로     체결 거래액 x = (wW − R) ÷ (1 ± wc) 꼴 · 가치 = 구간마다 numpy · 최대낙폭 = 누적 최대
판정 값  LIT = PLAN 판정 원문 사본(protocol 을 읽지 않음 · 요약 · 판정은 verify_sum)
```
"""

from __future__ import annotations

import json
import math
import sqlite3
from collections import Counter, deque
from decimal import Decimal
from itertools import accumulate
from pathlib import Path
from typing import Any, Optional

import numpy as np

from app import krx_sealed_reader as K
from app.drawdown_reentry.protocol import BENCH, SPANS, CheckRequired, Config

# PLAN 판정(2026-12-03) §2 · §3 값을 검산 쪽에 따로 옮긴 사본 — protocol 값과 다르면 확인 필요(verify_sum)
LIT = {
    "peak_days": 60,
    "drop": [9, 10],
    "early": [105, 100],
    "confirm": [11, 10],
    "horizon": 60,
    "weights": [0.5, 0.75, 1.0],
    "costs": {"cost0": 0.0, "cost20": 0.002, "cost40": 0.004},
    "base": "cost20",
    "split": "2021-01-01",
    "official": "confirm",
    "min_cases": 8,
    "min_episodes": 4,
    "gain_ba": 0.0025,
    "mdd_gain_bh": 0.02,
    "loss_bh": -0.01,
    "draws": 2000,
    "seed": 20261203,
}
HORIZON = LIT["horizon"]
PEAK_DAYS = LIT["peak_days"]
W_DEF, W_EARLY, W_FULL = LIT["weights"]
COSTS = LIT["costs"]
SPLIT = LIT["split"]

SEAL_KEYS = ("file_sha256", "content_sha256", "member_dates", "first_date", "last_date")
RAW_SQL = (
    "SELECT m.bas_dd, d.row_json FROM krx_dataset_member m JOIN krx_etf_daily_raw d "
    "ON d.response_id = m.response_id WHERE m.version_id = ? AND d.isu_cd = ? ORDER BY m.bas_dd"
)


# ── 자료 ───────────────────────────────────────────────────────────────────


def _cent(v: Any) -> int:
    q = Decimal(repr(v)) * 100
    if q != q.to_integral_value():
        raise CheckRequired(f"검산: 코스피 종가 소수 셋째 자리 이하({v})")
    return int(q)


def _num(v: Any) -> Optional[float]:
    t = "" if v is None else str(v).replace(",", "").strip()
    try:
        return float(t) if t else None
    except ValueError:
        return None


def bench(cfg: Config) -> dict[str, Any]:
    """069500 — 봉인 확인(앞뒤) · reader 연결 종가 · 자체 SQL 원시 시가 · 고가 · 저가 · 거래량."""
    try:
        before = K.verify_sealed_source(
            cfg.db, version_id=cfg.version, expected_content_sha256=cfg.content_sha
        )
    except K.SealedSourceError as e:
        raise CheckRequired(f"검산: 봉인 판 확인 실패: {e}"[:300]) from e
    if cfg.file_sha is not None and before.get("file_sha256") != cfg.file_sha:
        raise CheckRequired("검산: 봉인 파일 해시가 고정값과 다름")
    panel = K.load_panel(cfg.db, version_id=cfg.version)
    con = sqlite3.connect(K.readonly_uri(Path(cfg.db)), uri=True)
    try:
        raw = {
            f"{b[:4]}-{b[4:6]}-{b[6:]}": json.loads(j)
            for b, j in con.execute(RAW_SQL, (cfg.version, BENCH))
        }
    finally:
        con.close()
    try:
        after = K.verify_sealed_source(
            cfg.db, version_id=cfg.version, expected_content_sha256=cfg.content_sha
        )
        K.assert_same_source(before, after)
    except K.SealedSourceError as e:
        raise CheckRequired(f"검산: 실행 중 봉인 판 바뀜: {e}"[:300]) from e
    s = panel.series.get(BENCH)
    if s is None or s.dates != panel.dates or sorted(raw) != s.dates:
        raise CheckRequired("검산: 069500 날짜가 축 · 원시 행과 다름")
    out: dict[str, Any] = {
        "axis": list(s.dates),
        "I": [],
        "O": [],
        "row": [],
        "ok": [],
        "seg": list(s.segment),
    }
    for r, d in enumerate(s.dates):
        row = raw[d]
        o, h, lo = (_num(row.get(x)) for x in ("TDD_OPNPRC", "TDD_HGPRC", "TDD_LWPRC"))
        c, v = s.close[r], s.volume[r]
        ch = s.chain[r]
        out["row"].append(True)
        if ch is None or s.close_status[r] != K.CLOSE_OK:
            out["I"].append(math.nan)
            out["O"].append(math.nan)
            out["ok"].append(False)
            continue
        out["I"].append(float(ch))
        out["O"].append(o * (ch / c) if o is not None else math.nan)
        out["ok"].append(
            bool(
                v is not None
                and v > 0
                and o is not None
                and o > 0
                and h is not None
                and lo is not None
                and h >= max(o, c)
                and 0 < lo <= min(o, c)
                and s.relation_ok[r]
            )
        )
    out["seal"] = {k: before[k] for k in SEAL_KEYS}
    return out


def line(doc: dict[str, Any], b: dict[str, Any], cfg: Config) -> dict[str, Any]:
    axis = b["axis"]
    rows = doc["rows"]
    if axis[-1] != cfg.axis_end or rows[-1][0] != cfg.axis_end:
        raise CheckRequired("검산: 축 끝이 고정값과 다름")
    a0 = axis.index(rows[0][0]) if rows[0][0] in axis else None
    if a0 is None or [r[0] for r in rows] != axis[a0:]:
        raise CheckRequired("검산: 코스피 날짜가 069500 축과 다름")
    sl = slice(a0, None)
    fin = [v for v in b["I"] if math.isfinite(v) and v > 0]
    fo = [v for v in b["O"] if math.isfinite(v) and v > 0]
    check = {
        "kospi": {
            "source": doc["source"],
            "source_sha256": doc["source_sha256"],
            "source_table": doc["source_table"],
            "source_rows": doc["source_rows"],
            "source_first": doc["source_first"],
            "source_last": doc["source_last"],
            "used_rows": len(rows),
            "used_first": rows[0][0],
            "used_last": rows[-1][0],
            "sources": {k: v for k, v in sorted(Counter(r[2] for r in rows).items())},
            "decimals": 2,
        },
        "axis": {
            "days": len(axis),
            "first": axis[0],
            "last": axis[-1],
            "common_days": len(axis) - a0,
            "common_first": axis[a0],
            "missing_kospi": 0,
            "extra_kospi": 0,
            "first_eligible": (
                axis[a0 + PEAK_DAYS - 1] if len(axis) - a0 >= PEAK_DAYS else None
            ),
        },
        "etf": {
            "code": BENCH,
            "rows": sum(b["row"]),
            "exec_ok": sum(b["ok"]),
            "finite_close": len(fin),
            "finite_open": len(fo),
            "segments": len(set(x for x in b["seg"] if x >= 0)),
        },
    }
    return {
        "d": axis[sl],
        "k": [_cent(r[1]) for r in rows],
        "kv": [r[1] for r in rows],
        "I": b["I"][sl],
        "O": b["O"][sl],
        "row": b["row"][sl],
        "ok": b["ok"][sl],
        "seg": b["seg"][sl],
        "check": check,
    }


# ── 신호 · 사례 ─────────────────────────────────────────────────────────────


def _peaks(k: list[int]) -> list[Optional[int]]:
    """단조 덱 — 창 안 최댓값."""
    out: list[Optional[int]] = []
    dq: deque = deque()
    for t, v in enumerate(k):
        while dq and k[dq[-1]] <= v:
            dq.pop()
        dq.append(t)
        if dq[0] <= t - PEAK_DAYS:
            dq.popleft()
        out.append(k[dq[0]] if t >= PEAK_DAYS - 1 else None)
    return out


def _cases(k: list[int]) -> tuple[list[int], list[Optional[bool]], list[Optional[int]]]:
    pk = _peaks(k)
    on = [None if p is None else 10 * v <= 9 * p for v, p in zip(k, pk)]
    flips = [
        t for t in range(len(k)) if on[t] is True and (t == 0 or on[t - 1] is not True)
    ]
    ss: list[int] = []
    for t in flips:
        if not ss or t > ss[-1] + HORIZON:
            ss.append(t)
    return ss, on, pk


def _peak_day(k: list[int], s: int) -> int:
    win = k[s - PEAK_DAYS + 1 : s + 1]  # noqa: E203
    return s - PEAK_DAYS + 1 + win.index(max(win))


def _first(seq: Any) -> Optional[int]:
    return next(iter(seq), None)


def _events(k: list[int], s: int, e: int) -> dict[str, Any]:
    low = list(accumulate(k[s : e + 1], min))  # 위치 = t − s  # noqa: E203
    span = range(s + 1, e + 1)
    early = {t: 100 * k[t] >= 105 * low[t - s] for t in span}
    conf = {t: 10 * k[t] >= 11 * low[t - s] for t in span}
    tc = _first(t for t in span if conf[t])
    te = _first(t for t in span if early[t] and (tc is None or t < tc))
    ti = None
    if te is not None:
        le = low[te - s]
        stop = tc if tc is not None else e + 1
        ti = _first(t for t in range(te + 1, stop) if k[t] < le)
    ta = [(s + 1, W_DEF)] + ([(tc + 1, W_FULL)] if tc is not None and tc < e else [])
    tb = [(s + 1, W_DEF)]
    if te is not None and te < e:
        tb.append((te + 1, W_EARLY))
        if ti is not None and ti < e:
            tb.append((ti + 1, W_DEF))
    if tc is not None and tc < e:
        tb.append((tc + 1, W_FULL))
    if te is not None and te < e:
        if ti is not None and ti < e:
            cls = "early_invalid"
        elif tc is not None and tc < e:
            cls = "early_confirm"
        else:
            cls = "early_open"
    elif te is not None:
        cls = "early_on_e"
    elif tc is not None:
        cls = "same_day" if early[tc] else "confirm_only"
    else:
        cls = "none"
    stop = tc if tc is not None else e
    seg = k[s : stop + 1]  # noqa: E203
    return {
        "tc": tc,
        "te": te,
        "ti": ti,
        "ta": ta,
        "tb": tb,
        "split": te is not None and te < e,
        "class": cls,
        "low_day": s + seg.index(min(seg)),
    }


def cases(L: dict[str, Any]) -> list[dict[str, Any]]:
    k, d = L["k"], L["d"]
    ss, on, pk = _cases(k)
    out: list[dict[str, Any]] = []
    for s in ss:
        p = _peak_day(k, s)
        prev = out[-1] if out else None
        ep = (
            prev["episode"]
            if prev and prev["s"] <= p <= prev["s"] + HORIZON
            else (prev["episode"] + 1 if prev else 1)
        )
        e = s + HORIZON
        c = {
            "s": s,
            "episode": ep,
            "peak_day": p,
            "peak": pk[s],
            "span": "confirm" if d[s] >= SPLIT else "prep",
        }
        c["e"] = e if e <= len(k) - 1 else None
        if c["e"] is not None:
            c["alerts"] = sum(
                1
                for t in range(s + 1, e + 1)
                if on[t] is True and on[t - 1] is not True
            )
            c["ev"] = _events(k, s, e)
        out.append(c)
    return out


def counts(cs: list[dict[str, Any]], L: dict[str, Any]) -> dict[str, Any]:
    d = L["d"]
    sig = {
        id(c): ("split" if c["ev"]["split"] else c["ev"]["class"])
        for c in cs
        if c["e"] is not None
    }
    spans = {}
    for span in SPANS:
        mine = [c for c in cs if c["span"] == span]
        done = [c for c in mine if c["e"] is not None]
        sp = [c for c in done if sig[id(c)] == "split"]
        spans[span] = {
            "cases": len(mine),
            "complete": len(done),
            "incomplete": len(mine) - len(done),
            "episodes": len(set(c["episode"] for c in done)),
            "signal_split_cases": len(sp),
            "signal_split_episodes": len(set(c["episode"] for c in sp)),
            "signal_classes": {
                k: v for k, v in sorted(Counter(sig[id(c)] for c in done).items())
            },
            "first_case_start": d[mine[0]["s"]] if mine else None,
            "last_case_start": d[mine[-1]["s"]] if mine else None,
        }
    n = len(d)
    return {
        "data": L["check"],
        "last_completable_start": d[n - 1 - HORIZON] if n > HORIZON else None,
        "cases": [
            {
                "s": d[c["s"]],
                "span": c["span"],
                "episode": c["episode"],
                "peak_day": d[c["peak_day"]],
                "complete": c["e"] is not None,
                "alerts": c.get("alerts"),
                "signal": sig.get(id(c)),
            }
            for c in cs
        ],
        "spans": spans,
    }


# ── 경로 ───────────────────────────────────────────────────────────────────


def _path(
    trades: list, s: int, e: int, I: list, O: list, c: float  # noqa: E741
) -> dict[str, Any]:  # noqa: E741
    plan = {t: w for t, w in trades}
    u, m = 1.0 / I[s], 0.0
    vals = np.empty(e - s + 1)
    vals[0] = 1.0
    pre, log, fees = {}, [], []
    cuts = sorted(plan) + [e + 1]
    start = s + 1
    for cut in cuts:
        if cut > start:
            seg = np.asarray(I[start:cut], dtype=float)
            vals[start - s : cut - s] = u * seg + m  # noqa: E203
        if cut > e:
            break
        w = plan[cut]
        r = u * O[cut]
        tot = r + m
        pre[cut] = tot
        x = (
            (w * tot - r) / (1.0 + w * c)
            if w * tot >= r
            else (w * tot - r) / (1.0 - w * c)
        )
        fee = c * abs(x)
        fees.append(fee)
        log.append(
            {"t": cut, "w": w, "before": r / tot, "fee": fee, "after": tot - fee}
        )
        u = (r + x) / O[cut]
        m = tot - fee - (r + x)
        vals[cut - s] = u * I[cut] + m
        start = cut + 1
    return {"v": vals, "pre": pre, "log": log, "fees": math.fsum(fees)}


def _mdd(v: np.ndarray) -> float:
    return float(np.max(1.0 - v / np.maximum.accumulate(v)))


def _missing(L: dict[str, Any], s: int, e: int, fills: set) -> Optional[str]:
    d = L["d"]
    bad = [
        t
        for t in range(s, e + 1)
        if not (
            L["row"][t]
            and math.isfinite(L["I"][t])
            and L["I"][t] > 0
            and L["seg"][t] == L["seg"][s]
        )
    ]
    if bad:
        return f"{d[bad[0]]} 069500 종가 · 가격 구간 없음"
    nope = [
        t
        for t in sorted(fills)
        if not (L["ok"][t] and math.isfinite(L["O"][t]) and L["O"][t] > 0)
    ]
    return f"{d[nope[0]]} 069500 시가 체결 불가" if nope else None


def row(L: dict[str, Any], c: dict[str, Any]) -> dict[str, Any]:
    d, k = L["d"], L["k"]
    s, e, ev = c["s"], c["e"], c["ev"]
    name = lambda t: d[t] if t is not None else None  # noqa: E731
    reach = max(k[s + 1 : e + 1]) >= c["peak"]  # noqa: E203
    post = "peak" if reach else ("flat_up" if k[e] >= k[s] else "down")
    out: dict[str, Any] = {
        "s": d[s],
        "e": d[e],
        "span": c["span"],
        "episode": c["episode"],
        "peak_day": d[c["peak_day"]],
        "alerts": c["alerts"],
        "kospi": {
            "peak": L["kv"][c["peak_day"]],
            "s": L["kv"][s],
            "low": L["kv"][ev["low_day"]],
            "e": L["kv"][e],
        },
        "signals": {
            "early": name(ev["te"]),
            "invalid": name(ev["ti"]),
            "confirm_a": name(ev["tc"]),
            "confirm_b": name(ev["tc"]),
            "low_day": d[ev["low_day"]],
        },
        "trades": {
            "a": [[d[t], w] for t, w in ev["ta"]],
            "b": [[d[t], w] for t, w in ev["tb"]],
        },
        "class": ev["class"],
        "split": ev["split"],
        "posthoc": post,
    }
    why = _missing(L, s, e, {t for t, _ in ev["ta"] + ev["tb"]})
    if why:
        out.update(evaluable=False, reason=why, costs=None)
        return out
    I, O = L["I"], L["O"]  # noqa: E741
    vh = np.asarray(I[s : e + 1], dtype=float) / I[s]  # noqa: E203
    vh[0] = 1.0
    tc = ev["tc"]
    f = tc + 1 if tc is not None and tc < e else None
    costs = {}
    for key, cost in COSTS.items():
        a = _path(ev["ta"], s, e, I, O, cost)
        b = _path(ev["tb"], s, e, I, O, cost)
        va, vb = a["v"], b["v"]
        if f is not None:
            ph = np.append(vh[: f - s], O[f] / I[s])
            pa = np.append(va[: f - s], a["pre"][f])
            end = O[f] / I[s] - a["pre"][f]
        else:
            ph, pa = vh, va
            end = vh[-1] - va[-1]
        lo = ev["low_day"] - s
        mh, ma, mb = _mdd(vh), _mdd(va), _mdd(vb)
        costs[key] = {
            "ret_h": float(vh[-1]) - 1.0,
            "ret_a": float(va[-1]) - 1.0,
            "ret_b": float(vb[-1]) - 1.0,
            "mdd_h": mh,
            "mdd_a": ma,
            "mdd_b": mb,
            "d_ba": float(vb[-1] - va[-1]),
            "d_ah": float(va[-1] - vh[-1]),
            "d_bh": float(vb[-1] - vh[-1]),
            "mdd_gain_bh": mh - mb,
            "mdd_gain_ah": mh - ma,
            "mdd_diff_ba": mb - ma,
            "fees_a": a["fees"],
            "fees_b": b["fees"],
            "wait_reduced": _mdd(ph) - _mdd(pa),
            "wait_missed": float(end - (vh[lo] - va[lo])),
        }
    out.update(evaluable=True, reason=None, costs=costs)
    return out
