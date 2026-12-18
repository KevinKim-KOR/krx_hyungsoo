"""POC8-06 독립 다시 계산(PLAN §7) — 실행 쪽 sample · events · model · ledger · study 를 부르지 않는다.

```text
입력   코스피 고정 사본(해시) · 봉인 KRX(앞뒤 확인 · load_panel 연결값 · 원시 행 직접 해석) · 분배락 상태(해시)
상황   정수 다시 계산(60행 최대 · 5행 전) · 구간 · 묶음 · 경계 걸침
사건   정확 분수 · 폭 · 수익률은 분수 → 실수
```
ML · 장부(결과 쪽 다시 계산)는 verify_outcome(파일 크기 상한으로 나눔).
"""

from __future__ import annotations

import hashlib
import json
import math
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any, Optional

from app import krx_sealed_reader as K
from app.drawdown_entry import protocol as P
from app.grid_data.verify import sealed as sealed_rows


class VerifyStop(Exception):
    """독립 검산이 입력을 믿을 수 없을 때."""


SITS, EVS = ("weak", "nonweak"), ("a", "b")
SEAL_KEYS = ("file_sha256", "content_sha256", "member_dates", "first_date", "last_date")


def _pinned_json(path: Path, sha: str) -> Any:
    data = Path(path).read_bytes()
    if hashlib.sha256(data).hexdigest() != sha:
        raise VerifyStop(f"입력 해시 다름: {Path(path).name}")
    return json.loads(data.decode("utf-8"))


def _int_px(v: Any) -> Optional[int]:
    s = v.replace(",", "").strip() if isinstance(v, str) else ""
    return int(s) if s.isascii() and s.isdigit() and int(s) > 0 else None


def load(base: Path) -> dict[str, Any]:
    b = Path(base)
    doc = _pinned_json(b / P.KOSPI_SRC, P.KOSPI_SHA)
    kos = {}
    for d, c, *_ in doc["rows"]:
        if d > P.AXIS_END:
            continue
        x = Decimal(repr(float(c))) * 100
        if x != x.to_integral_value():
            raise VerifyStop(f"코스피 종가 소수 둘째 자리 아래: {d}")
        kos[d] = int(x)
    dist = _pinned_json(b / P.DIST, P.DIST_SHA)["dates"]
    db = b / P.SEALED_DB
    before = K.verify_sealed_source(db, expected_content_sha256=P.SEALED_CONTENT_SHA)
    if before["file_sha256"] != P.SEALED_FILE_SHA:
        raise VerifyStop("봉인 파일 해시 다름")
    panel = K.load_panel(db)
    cal, raw = sealed_rows(db)
    K.assert_same_source(
        before, K.verify_sealed_source(db, expected_content_sha256=P.SEALED_CONTENT_SHA)
    )
    s = panel.series[P.BENCH]
    start = min(kos)
    if start not in s.index:
        raise VerifyStop("첫 코스피 날짜가 069500 축에 없음")
    axis = [d for d in s.dates[s.index[start] :] if d <= P.AXIS_END]  # noqa: E203
    if axis != sorted(kos) or axis[-1] != P.AXIS_END:
        raise VerifyStop("코스피 날짜와 069500 축이 다름")
    I, O, ok, seg, px = [], [], [], [], {}
    for d in axis:
        i = s.index[d]
        r = raw[d]
        o, h, lo, c = (
            _int_px(r.get(f))
            for f in ("TDD_OPNPRC", "TDD_HGPRC", "TDD_LWPRC", "TDD_CLSPRC")
        )
        ch = s.chain[i] if s.close_status[i] == K.CLOSE_OK else None
        I.append(ch)
        good = None not in (o, h, lo, c) and s.close[i] and ch
        O.append(o * (ch / s.close[i]) if good else None)
        vol = s.volume[i]
        ok.append(
            bool(
                good
                and vol
                and vol > 0
                and h >= max(o, c)
                and 0 < lo <= min(o, c)
                and s.relation_ok[i]
            )
        )
        seg.append(s.segment[i])
    for d, r in raw.items():
        v = [
            _int_px(r.get(f))
            for f in ("TDD_OPNPRC", "TDD_HGPRC", "TDD_LWPRC", "TDD_CLSPRC")
        ]
        if None not in v and v[2] <= min(v[0], v[3]) and v[1] >= max(v[0], v[3]):
            px[d] = tuple(v)
    seal = {k: before[k] for k in SEAL_KEYS}
    return {
        "axis": axis,
        "k": [kos[d] for d in axis],
        "I": I,
        "O": O,
        "ok": ok,
        "seg": seg,
        "px": px,
        "dist": dist,
        "seal": seal,
    }


def _period(d: str) -> str:
    return "prep" if d < "2021-01-01" else ("A" if d < "2024-01-01" else "B")


def structure(src: dict) -> dict[str, Any]:
    d, k, n = src["axis"], src["k"], len(src["axis"])
    h60 = [max(k[t - 59 : t + 1]) if t >= 59 else None for t in range(n)]  # noqa: E203
    situ = []
    for t in range(n):
        if h60[t] is None:
            situ.append("check")
        elif not 10 * k[t] <= 9 * h60[t]:
            situ.append("out")
        else:
            situ.append("weak" if k[t] < k[t - 5] else "nonweak")
    I, O = src["I"], src["O"]

    def why(t):
        if t + 20 >= n:
            return "axis_end"
        for u in range(t, t + 21):
            if (
                I[u] is None
                or not (math.isfinite(I[u]) and I[u] > 0)
                or src["seg"][u] != src["seg"][t]
            ):
                return "close_or_seg"
        if not (
            src["ok"][t + 1]
            and O[t + 1] is not None
            and math.isfinite(O[t + 1])
            and O[t + 1] > 0
        ):
            return "d1_open"
        return None

    ws = [why(t) for t in range(n)]
    ins = [t for t in range(n) if situ[t] in SITS]
    runs = []
    for t in ins:
        if runs and runs[-1][1] == t - 1:
            runs[-1][1] = t
        else:
            runs.append([t, t])
    cl: dict[int, int] = {}
    c = -1
    prev_end = None
    for a, b in runs:
        if prev_end is None or a - prev_end > 20:
            c += 1
        for u in range(a, b + 1):
            cl[u] = c
        prev_end = b
    valid = [t for t in ins if ws[t] is None]
    span: dict[int, list[str]] = {}
    for t in valid:
        lo, hi = span.get(cl[t], [d[t], d[t + 20]])
        span[cl[t]] = [min(lo, d[t]), max(hi, d[t + 20])]
    return {
        "d": d,
        "k": k,
        "n": n,
        "h60": h60,
        "situ": situ,
        "why": ws,
        "runs": runs,
        "cl": cl,
        "valid": valid,
        "span": span,
    }


def crosses(st: dict, c: int, split: str = "2024-01-01") -> bool:
    lo, hi = st["span"][c]
    return lo < split <= hi


def raw_windows(st: dict, src: dict) -> dict[int, dict]:
    EVd, NOd = ("교차대조 확인", "공시 적용일 확인"), (
        "없음 확인",
        "공시 확인 · 사건 없음",
    )
    out = {}
    for t in st["valid"]:
        days = st["d"][t + 1 : t + 21]  # noqa: E203
        if days[0] < P.RAW_FIRST or days[-1] > P.RAW_LAST:
            continue
        stt = [(src["dist"].get(x) or {}).get("status") for x in days]
        bars = [src["px"].get(x) for x in days]
        ex = [x for x, v in zip(days, stt) if v in EVd]
        if any(v not in EVd and v not in NOd for v in stt):
            kind = "unknown"
        elif None in bars:
            kind = "missing"
        elif not ex:
            kind = "clean"
        elif ex == [days[0]]:
            kind = "d1_only"
        else:
            kind = "ex_d2_20"
        out[t] = {
            "kind": kind,
            "ex": ex,
            "bars": [(x, *b) for x, b in zip(days, bars)] if None not in bars else [],
        }
    return out


def x_of(st: dict, t: int) -> tuple[float, float]:
    k = st["k"]
    return float(Fraction(k[t], st["h60"][t]) - 1), float(Fraction(k[t], k[t - 5]) - 1)


def events(st: dict, src: dict) -> dict[int, dict]:
    out = {}
    for t in st["valid"]:
        ij = Fraction(src["I"][t])
        lo = min(Fraction(v) for v in src["I"][t + 1 : t + 21])  # noqa: E203
        o1, i20 = Fraction(src["O"][t + 1]), Fraction(src["I"][t + 20])
        x1, x2 = x_of(st, t)
        a, b = 20 * lo <= 19 * ij, 998 * i20 > 1002 * o1
        out[t] = {
            "j": st["d"][t],
            "d1": st["d"][t + 1],
            "d20": st["d"][t + 20],
            "situ": st["situ"][t],
            "period": _period(st["d"][t]),
            "cl": st["cl"][t],
            "k": st["k"][t],
            "h60": st["h60"][t],
            "k5": st["k"][t - 5],
            "x1": x1,
            "x2": x2,
            "drop": float(min(Fraction(0), lo / ij - 1)),
            "ret": float(998 * i20 / (1002 * o1) - 1),
            "a": a,
            "b": b,
            "both": a and b,
        }
    return out


def freq(st: dict, ev: dict[int, dict]) -> dict:
    out = {}
    for sit in SITS:
        rs = [ev[t] for t in sorted(ev) if ev[t]["situ"] == sit]
        per = {}
        for rng in ("all", "prep", "A", "B"):
            xs = [r for r in rs if rng == "all" or r["period"] == rng]
            if not xs:
                per[rng] = {"n": 0, "clusters": 0}
                continue
            cs = {r["cl"] for r in xs}
            if rng in ("A", "B"):
                cs = {c for c in cs if not crosses(st, c)}
            row = {
                "n": len(xs),
                "clusters": len(cs),
                "a": sum(r["a"] for r in xs),
                "b": sum(r["b"] for r in xs),
                "both": sum(r["both"] for r in xs),
            }
            for key in ("drop", "ret"):
                v = sorted(r[key] for r in xs)
                m = len(v)
                row[f"{key}_mean"] = math.fsum(v) / m
                row[f"{key}_median"] = (
                    v[m // 2] if m % 2 else (v[m // 2 - 1] + v[m // 2]) / 2
                )
            per[rng] = row
        out[sit] = {
            "ranges": per,
            "worst_drop": [
                [r["j"], r["drop"]]
                for r in sorted(rs, key=lambda r: (r["drop"], r["j"]))[:3]
            ],
            "worst_ret": [
                [r["j"], r["ret"]]
                for r in sorted(rs, key=lambda r: (r["ret"], r["j"]))[:3]
            ],
            "x1": [min(r["x1"] for r in rs), max(r["x1"] for r in rs)],
            "x2": [min(r["x2"] for r in rs), max(r["x2"] for r in rs)],
            "first": rs[0]["j"],
            "last": rs[-1]["j"],
        }
    return out


def counts(st: dict, raw: dict[int, dict]) -> dict:
    d, situ, valid = st["d"], st["situ"], st["valid"]
    ins = [t for t in range(st["n"]) if situ[t] in SITS]
    first = next(t for t in range(st["n"]) if situ[t] != "check")
    inc: dict[str, int] = {}
    for t in ins:
        if st["why"][t]:
            inc[st["why"][t]] = inc.get(st["why"][t], 0) + 1
    out: dict[str, Any] = {
        "axis": {"days": st["n"], "first": d[0], "last": d[-1]},
        "first_decidable": d[first],
        "situ": {x: situ.count(x) for x in ("check", "out", "weak", "nonweak")},
        "valid": {x: sum(1 for t in valid if situ[t] == x) for x in SITS},
        "incomplete": dict(sorted(inc.items())),
        "runs": len(st["runs"]),
        "clusters": len(set(st["cl"].values())),
    }
    out["by_period"] = {
        p: {
            x: sum(1 for t in valid if situ[t] == x and _period(d[t]) == p)
            for x in SITS
        }
        for p in ("prep", "A", "B")
    }
    years = sorted({d[t][:4] for t in valid})
    out["by_year"] = {
        y: {x: sum(1 for t in valid if situ[t] == x and d[t][:4] == y) for x in SITS}
        for y in years
    }
    cbs = {}
    for x in SITS:
        mine = [t for t in valid if situ[t] == x]
        row = {
            p: len({st["cl"][t] for t in mine if _period(d[t]) == p})
            for p in ("prep", "A", "B")
        }
        ab = [t for t in mine if _period(d[t]) != "prep"]
        row["AB_once"] = len({st["cl"][t] for t in ab})
        row["cross"] = len({st["cl"][t] for t in ab if crosses(st, st["cl"][t])})
        cbs[x] = row
    out["clusters_by_situ"] = cbs
    out["cross_2021"] = len(
        {st["cl"][t] for t in valid if crosses(st, st["cl"][t], "2021-01-01")}
    )
    wf = {}
    for y in range(2021, 2027):
        f = next(t for t in range(st["n"]) if d[t][:4] == str(y))
        row = {"first_day": d[f]}
        for x in SITS:
            mine = [t for t in valid if situ[t] == x]
            te = [t for t in mine if d[t][:4] == str(y)]
            row[x] = {
                "train": sum(1 for t in mine if t + 20 < f),
                "test": len(te),
                "test_clusters": len({st["cl"][t] for t in te}),
            }
        wf[str(y)] = row
    out["walk_forward"] = wf
    out["final_fit"] = dict(out["valid"])
    out["final_fit_last_j"] = d[max(valid)]
    rw = {}
    for x in SITS:
        for p in ("A", "B"):
            ts = [t for t in raw if situ[t] == x and _period(d[t]) == p]
            kinds = [raw[t]["kind"] for t in ts]
            clean = [t for t in ts if raw[t]["kind"] == "clean"]
            rw[f"{x}:{p}"] = {
                "clean": len(clean),
                "clean_clusters": len({st["cl"][t] for t in clean}),
                **{
                    k: kinds.count(k)
                    for k in ("d1_only", "ex_d2_20", "missing", "unknown")
                },
            }
    out["raw"] = rw
    out["raw_d1_only"] = [
        [d[t], d[t + 1], situ[t]] for t in sorted(raw) if raw[t]["kind"] == "d1_only"
    ]
    out["raw_clean"] = {
        x: {
            "days": sum(1 for t in raw if raw[t]["kind"] == "clean" and situ[t] == x),
            "clusters": len(
                {st["cl"][t] for t in raw if raw[t]["kind"] == "clean" and situ[t] == x}
            ),
        }
        for x in SITS
    }
    out["linked_from_2021"] = {
        x: sum(1 for t in valid if situ[t] == x and d[t] >= "2021-01-01") for x in SITS
    }
    return out
