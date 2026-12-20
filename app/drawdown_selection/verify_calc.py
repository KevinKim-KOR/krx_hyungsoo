"""POC8-07 독립 다시 계산(PLAN §6) — 실행 쪽 inputs · weeks · summary · study · report 와 POC7-03 study ·
population · POC7-05 evaluate · POC8-06 sample · drawdown_allocation 을 부르지 않는다.

```text
입력   두 공식 기록(hashlib 해시 사슬 · 검산 MATCH) · 코스피 고정 사본(Decimal → 정수 ×100) ·
       봉인 판(앞뒤 확인 · load_panel 연결값 · 원시 행 직접 해석 · 합성 시가 = 시가 × 연결값 ÷ 종가 · 분수)
분류   J 까지의 코스피 정수(60행 최대 · 5행 전 · 10 × k ≤ 9 × 최고) · 하락 구간 = 하락일 연속 ·
       묶음 = 하락 주의 닫힌 창 [J, D5] 이 닿는 구간을 모두 합침 · ID = 합친 구간 중 가장 앞 구간의 첫날
자리   편입 · 청산 판정 · 비용 후 수익(분수) → POC7-05 기록 행과 칸마다 대조(실수 1e-9 · 종류까지)
낙폭   비용 전 경로(편입 시가 1 · 보유 중 연결 종가 · 평가 값 · 현금 = 1) · 최대 하락(분수)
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
from typing import Any, NamedTuple, Optional

from app import krx_sealed_reader as K
from app.drawdown_entry import protocol as P6
from app.drawdown_selection import protocol as P

TOL = 1e-9
COSTS = {"base": (Fraction(2, 1000), False), "alt": (Fraction(2, 1000), True)}
COSTS["cost40"] = (Fraction(4, 1000), False)
SEAL_KEYS = ("file_sha256", "content_sha256", "member_dates", "first_date", "last_date")
RAW = ("TDD_OPNPRC", "TDD_HGPRC", "TDD_LWPRC", "TDD_CLSPRC", "ACC_TRDVOL")


class VerifyStop(Exception):
    """독립 검산이 입력을 믿을 수 없을 때."""


class Bar(NamedTuple):
    I: Optional[Fraction]  # noqa: E741 — 연결 종가
    O: Optional[Fraction]  # 합성 시가
    ok: bool  # 체결 가능
    seg: int
    vol: Optional[Fraction]


# ── 기록 읽기 ──────────────────────────────────────────────────────────────────────────
def _const(x: str) -> Any:
    raise ValueError(f"JSON 수 아님: {x}")


def _pairs(xs: list) -> dict:
    if len({k for k, _ in xs}) != len(xs):
        raise ValueError("JSON 칸 이름 중복")
    return dict(xs)


def _read(base: Path, rel: Path, sha: Any) -> Any:
    top = Path(base) / P.RESEARCH
    f = Path(base) / rel
    parts = f.relative_to(top).parts
    if any(top.joinpath(*parts[: i + 1]).is_symlink() for i in range(len(parts))):
        raise VerifyStop(f"입력 경로에 연결: {rel}")
    if not f.is_file():
        raise VerifyStop(f"입력 파일 없음: {rel}")
    data = f.read_bytes()
    if not isinstance(sha, str) or hashlib.sha256(data).hexdigest() != sha:
        raise VerifyStop(f"입력 해시 다름: {rel}")
    try:
        return json.loads(
            data.decode("utf-8"), parse_constant=_const, object_pairs_hook=_pairs
        )
    except (UnicodeDecodeError, ValueError) as e:
        raise VerifyStop(f"입력 JSON 꼴 이상: {rel}: {e}") from e


def records(base: Path) -> dict[str, Any]:
    """POC7-05 잠금 → weeks → 실행 → rows · report → 검산 MATCH · POC8-06 실행 → 설정 → 검산 MATCH."""
    lock = _read(base, P.P5_DIR / "lock.json", P.P5_LOCK_SHA)
    if (lock.get("id"), lock.get("weeks_sha256"), lock.get("chosen")) != (
        P.P5_LOCK_ID,
        P.P5_WEEKS_SHA,
        P.CID,
    ):
        raise VerifyStop("POC7-05 잠금 칸 다름")
    weeks = _read(base, P.P5_DIR / "weeks.json", lock["weeks_sha256"])
    run = _read(base, P.P5_RUN_DIR / "run.json", P.P5_RUN_SHA)
    fs = run.get("files") or {}
    if (run.get("id"), run.get("lock_sha256"), run.get("status")) != (
        P.P5_RUN_ID,
        P.P5_LOCK_SHA,
        "OK",
    ):
        raise VerifyStop("POC7-05 실행 칸 다름")
    rows = _read(base, P.P5_RUN_DIR / "rows.json", fs.get("rows.json"))
    report = _read(base, P.P5_RUN_DIR / "report.json", fs.get("report.json"))
    ver = _read(base, P.P5_VERIFY, P.P5_VERIFY_SHA)
    want = {"lock.json": P.P5_LOCK_SHA, "weeks.json": P.P5_WEEKS_SHA}
    want.update({"run.json": P.P5_RUN_SHA, "rows.json": fs.get("rows.json")})
    want["report.json"] = fs.get("report.json")
    vf = ver.get("files") or {}
    if (ver.get("status"), ver.get("lock"), ver.get("run")) != (
        "MATCH",
        P.P5_LOCK_ID,
        P.P5_RUN_ID,
    ) or {k: vf.get(k) for k in want} != want:
        raise VerifyStop("POC7-05 검산 기록이 MATCH 아님 또는 파일 해시 다름")
    if len(weeks) != P.WEEKS or len(rows) != P.WEEKS:
        raise VerifyStop("POC7-05 예정 주 수 다름")
    for w, x in zip(weeks, rows):
        if (w["signal"], w["status"], w["span"], x["status"]) != (
            x["signal"],
            "OK",
            "confirm",
            "OK",
        ):
            raise VerifyStop(f"POC7-05 주 기록 다름: {w['signal']}")
    run6 = _read(base, P.P6_RUN_DIR / "run.json", P.P6_RUN_SHA)
    cfg6 = _read(
        base, P.P6_RUN_DIR / "config.json", (run6.get("files") or {}).get("config.json")
    )
    ver6 = _read(base, P.P6_VERIFY, P.P6_VERIFY_SHA)
    if (
        ver6.get("status"),
        ver6.get("run"),
        (ver6.get("files") or {}).get("run.json"),
    ) != (
        "MATCH",
        P.P6_RUN_ID,
        P.P6_RUN_SHA,
    ):
        raise VerifyStop("POC8-06 검산 기록이 MATCH 아님")
    if cfg6["inputs"]["kospi"] != [str(P.KOSPI_SRC), P.KOSPI_SHA]:
        raise VerifyStop("POC8-06 코스피 입력이 고정 사본과 다름")
    sealed = {k: cfg6["sealed"].get(k) for k in ("file_sha256", "content_sha256")}
    if sealed != {
        "file_sha256": P.SEALED_FILE_SHA,
        "content_sha256": P.SEALED_CONTENT_SHA,
    }:
        raise VerifyStop("POC8-06 봉인 판이 고정값과 다름")
    p6 = {"situ": cfg6["counts"]["situ"], "axis": cfg6["counts"]["axis"]}
    return {"weeks": weeks, "rows": rows, "summary": report["summary"], "p6": p6}


# ── 코스피 · 봉인 판 ──────────────────────────────────────────────────────────────────────
def kospi(base: Path) -> dict[str, int]:
    doc = _read(base, P.KOSPI_SRC, P.KOSPI_SHA)
    out = {}
    for d, c, *_ in doc["rows"]:
        if d > P6.AXIS_END:
            continue
        x = Decimal(repr(float(c))) * 100
        if x != x.to_integral_value():
            raise VerifyStop(f"코스피 종가 소수 둘째 자리 아래: {d}")
        out[d] = int(x)
    return out


def _num(v: Any) -> Optional[Fraction]:
    text = "" if v is None else str(v).replace(",", "").strip()
    if not text:
        return None
    try:
        f = float(text)
    except ValueError:
        return None
    if not math.isfinite(f):
        raise VerifyStop("원시 값 비유한")
    return Fraction(text)


def _raw(db: Path, codes: list[str]) -> dict[str, dict[str, tuple]]:
    q = (
        "SELECT m.bas_dd, d.isu_cd, d.row_json FROM krx_dataset_member m JOIN krx_etf_daily_raw d"
        " ON d.response_id = m.response_id WHERE m.version_id = ? AND d.isu_cd IN ("
        + ",".join("?" * len(codes))
        + ")"
    )
    out: dict[str, dict[str, tuple]] = {}
    con = sqlite3.connect(f"file:{Path(db).resolve()}?mode=ro&immutable=1", uri=True)
    try:
        for b, code, js in con.execute(q, (K.SEALED_VERSION, *codes)):
            d = f"{b[:4]}-{b[4:6]}-{b[6:]}"
            per = out.setdefault(code, {})
            if d in per:
                raise VerifyStop(f"원시 행 둘 이상: {code} {d}")
            row = json.loads(js)
            per[d] = tuple(_num(row.get(k)) for k in RAW)
    finally:
        con.close()
    return out


def _bar(s: Any, i: int, raw: tuple) -> Bar:
    o, h, lo, c, v = raw
    if (c is None) != (s.close[i] is None) or (
        c is not None and c != Fraction(s.close[i])
    ):
        raise VerifyStop(f"원시 종가가 판독값과 다름: {s.code} {s.dates[i]}")
    ch = s.chain[i] if s.close_status[i] == K.CLOSE_OK else None
    if ch is None:
        return Bar(None, None, False, s.segment[i], v)
    if not (math.isfinite(ch) and ch > 0):
        raise VerifyStop(f"연결값 비유한 · 0 이하: {s.code} {s.dates[i]}")
    I = Fraction(ch)  # noqa: E741
    O = None if o is None else o * I / c  # noqa: E741
    ok = (
        v is not None
        and v > 0
        and o is not None
        and o > 0
        and h is not None
        and lo is not None
        and h >= max(o, c)
        and 0 < lo <= min(o, c)
        and bool(s.relation_ok[i])
    )
    return Bar(I, O, ok, s.segment[i], v)


def market(base: Path, codes: list[str]) -> dict[str, Any]:
    db = Path(base) / P.SEALED_DB
    before = K.verify_sealed_source(db, expected_content_sha256=P.SEALED_CONTENT_SHA)
    if before["file_sha256"] != P.SEALED_FILE_SHA:
        raise VerifyStop("봉인 파일 해시 다름")
    panel = K.load_panel(db)
    raw = _raw(db, codes)
    K.assert_same_source(
        before, K.verify_sealed_source(db, expected_content_sha256=P.SEALED_CONTENT_SHA)
    )
    px = {}
    for code in codes:
        s = panel.series.get(code)
        if s is None or sorted(raw.get(code, {})) != list(s.dates):
            raise VerifyStop(f"원시 행 날짜가 판독 날짜와 다름: {code}")
        px[code] = {d: _bar(s, i, raw[code][d]) for i, d in enumerate(s.dates)}
    return {
        "axis": list(panel.dates),
        "px": px,
        "seal": {k: before[k] for k in SEAL_KEYS},
    }


def _codes(weeks: list[dict]) -> list[str]:
    out = {P.BENCH}
    for w in weeks:
        for r in P.RANGES:
            g = w["ranges"][r]
            if g["status"] == "OK":
                out |= set(g["base"]) | set(g["exp"][P.CID])
    return sorted(out)


def load(base: Path) -> dict[str, Any]:
    """검산 쪽 입력 전부 — 기록 · 코스피(069500 축과 같은 날짜) · 필요한 종목의 봉인 행."""
    rec = records(base)
    kos = kospi(base)
    mk = market(base, _codes(rec["weeks"]))
    axis = mk["axis"]
    start = axis.index(min(kos)) if min(kos) in axis else None
    if start is None:
        raise VerifyStop("첫 코스피 날짜가 가격판 축에 없음")
    days = [d for d in axis[start:] if d <= P6.AXIS_END]
    if days != sorted(kos):
        raise VerifyStop("코스피 날짜와 069500 축이 다름")
    return {**rec, **mk, "dates": days, "k": [kos[d] for d in days]}


# ── 분류 · 구간 · 묶음 ───────────────────────────────────────────────────────────────────
def situ_at(k: list[int], t: int) -> str:
    if t < 59:
        return "check"
    h = max(k[t - 59 : t + 1])  # noqa: E203
    if 10 * k[t] > 9 * h:
        return "out"
    return "weak" if k[t] < k[t - 5] else "nonweak"


def structure(src: dict) -> dict[str, Any]:
    d, k = src["dates"], src["k"]
    situ = [situ_at(k, t) for t in range(len(d))]
    runs: list[list[int]] = []
    for t, s in enumerate(situ):
        if s in P.SITS:
            if runs and runs[-1][1] == t - 1:
                runs[-1][1] = t
            else:
                runs.append([t, t])
    at = {}
    for i, (a, b) in enumerate(runs):
        for u in range(a, b + 1):
            at[u] = i
    pos = {x: t for t, x in enumerate(d)}
    group = list(range(len(runs)))  # 묶음 = 가장 앞 구간 번호
    seen = set()
    for w in src["weeks"]:
        t, t5 = pos[w["signal"]], pos[w["exit"]]
        if situ[t] not in P.SITS:
            continue
        seen.add(at[t])
        touch = {group[at[u]] for u in range(t, t5 + 1) if u in at}
        lo = min(touch)
        group = [lo if g in touch else g for g in group]
    cl = {}
    for w in src["weeks"]:
        t = pos[w["signal"]]
        if situ[t] in P.SITS:
            cl[w["signal"]] = d[runs[group[at[t]]][0]]
    n_runs = {
        "axis": len(runs),
        "since_2021": sum(d[b] >= P.SINCE for _a, b in runs),
        "with_j": len(seen),
    }
    mask = sum(
        situ_at(k[: pos[w["signal"]] + 1], pos[w["signal"]]) != situ[pos[w["signal"]]]
        for w in src["weeks"]
    )
    return {"situ": situ, "pos": pos, "cl": cl, "runs": n_runs, "mask": mask}


# ── 자리 · 묶음 · 비교 행(POC7-05 계약을 독립 구현) ───────────────────────────────────────
def slot(src: dict, code: str, e1: int, e2: int) -> dict[str, Any]:
    rows, ax = src["px"][code], src["axis"]
    a, b = rows.get(ax[e1]), rows.get(ax[e2])
    out: dict[str, Any] = {"code": code, "entry": "UNKNOWN", "exit": None}
    if a is not None and a.ok:
        out["entry"], out["why"] = "OK", None
    elif a is not None and a.vol is not None and a.vol <= 0:
        out["entry"], out["why"] = "CASH", "NO_TRADE_E1"
    else:
        out["why"] = "NO_ROW_E1" if a is None else "NOT_EXEC_E1"
    if out["entry"] != "OK":
        return out
    if b is None:
        out.update(exit="UNKNOWN", why="NO_ROW_E2")
    elif b.seg != a.seg:
        out.update(exit="UNKNOWN", why="SEG_BREAK")
    elif not b.ok:
        out.update(exit="UNKNOWN", why="NOT_EXEC_E2")
    else:
        out["exit"] = "OK"
    return out


def _path(src: dict, code: str, e1: int, e2: int, x: Fraction) -> Optional[list]:
    rows, ax = src["px"][code], src["axis"]
    a = rows[ax[e1]]
    out = [Fraction(1)]
    for t in range(e1, e2):
        r = rows.get(ax[t])
        if r is None or r.seg != a.seg or r.I is None:
            return None
        out.append(r.I / a.O)
    return out + [x / a.O]


def mdd(path: list) -> Fraction:
    peak, worst = path[0], Fraction(0)
    for v in path:
        peak = max(peak, v)
        worst = max(worst, 1 - v / peak)
    return worst


def basket(src: dict, codes: list[str], e1: int, e2: int, mode: str) -> dict[str, Any]:
    cost, alt = COSTS[mode]
    ax = src["axis"]
    slots, rets, paths, ok = [], [], [], True
    for code in codes:
        s = slot(src, code, e1, e2)
        rows = src["px"][code]
        rec = dict(s)
        if s["entry"] == "CASH" or (alt and s["entry"] == "UNKNOWN"):
            rec["value"] = "CASH"
            rets.append(Fraction(0))
            paths.append("cash")
        elif s["entry"] == "UNKNOWN":
            ok = False
        else:
            a = rows[ax[e1]]
            if s["exit"] == "OK":
                x = rows[ax[e2]].O
            elif alt:
                ref = next(
                    (
                        t
                        for t in range(e2, e1 - 1, -1)
                        if ax[t] in rows
                        and rows[ax[t]].seg == a.seg
                        and rows[ax[t]].I is not None
                        and rows[ax[t]].I > 0
                    ),
                    None,
                )
                if ref is None:
                    ok = False
                    slots.append(rec)
                    continue
                x = rows[ax[ref]].I
                rec.update(exit="REFERENCE", ref_date=ax[ref])
            else:
                ok = False
                slots.append(rec)
                continue
            rets.append(x * (1 - cost) / (a.O * (1 + cost)) - 1)
            paths.append(_path(src, code, e1, e2, x))
            rec.update(entry_px=a.O, exit_px=x)
        slots.append(rec)
    out: dict[str, Any] = {"slots": slots, "ret": None, "mdd": None, "path": None}
    if not ok or len(rets) != len(codes):
        return out
    out["ret"] = sum(rets, Fraction(0)) / len(rets)
    if all(p is not None for p in paths):
        n = e2 - e1 + 2
        agg = [
            sum((Fraction(1) if p == "cash" else p[t] for p in paths), Fraction(0))
            / len(paths)
            for t in range(n)
        ]
        out["mdd"], out["path"] = mdd(agg), agg
    return out


def kodex(src: dict, e1: int, e2: int, mode: str) -> Optional[Fraction]:
    cost = COSTS[mode][0]
    rows, ax = src["px"][P.BENCH], src["axis"]
    a, b = rows.get(ax[e1]), rows.get(ax[e2])
    if a is None or b is None or not (a.ok and b.ok) or a.seg != b.seg:
        return None
    return b.O * (1 - cost) / (a.O * (1 + cost)) - 1


def pair(src: dict, w: dict, r: str, mode: str) -> dict[str, Any]:
    g = w["ranges"][r]
    out: dict[str, Any] = {"status": g["status"], "ret_base": None, "ret_exp": None}
    out["d"] = None
    if g["status"] != "OK":
        return out
    pa = src["apos"]
    e1, e2 = pa[w["entry"]], pa[w["exit"]]
    base, exp = g["base"], g["exp"][P.CID]
    a, b = basket(src, base, e1, e2, mode), basket(src, exp, e1, e2, mode)
    same = set(base) == set(exp)
    out.update(same=same, slots_base=a["slots"], slots_exp=b["slots"])
    if a["ret"] is None or b["ret"] is None:
        out["status"] = "INVALID"
        return out
    out.update(ret_base=a["ret"], ret_exp=b["ret"])
    out.update(
        d=Fraction(0) if same else b["ret"] - a["ret"], kodex=kodex(src, e1, e2, mode)
    )
    return out


def plain(x: Any) -> Any:
    if isinstance(x, Fraction):
        return float(x)
    if isinstance(x, dict):
        return {k: plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [plain(v) for v in x]
    return x


def diff(a: Any, b: Any, path: str = "") -> list[str]:
    """a = 기록 · b = 검산 기대값. 실수만 1e-9 허용 · 종류까지 같아야 함(POC8-06 계약)."""
    if isinstance(b, bool) or isinstance(a, bool):
        return [] if type(a) is type(b) and a == b else [f"{path}: {a!r} ≠ {b!r}"]
    if isinstance(b, float) or isinstance(a, float):
        if type(a) is not float or type(b) is not float:
            return [f"{path}: 종류 {type(a).__name__} ≠ {type(b).__name__}"]
        return [] if abs(a - b) <= TOL else [f"{path}: {a!r} ≠ {b!r}"]
    if isinstance(b, dict):
        if not isinstance(a, dict):
            return [f"{path}: 종류 다름"]
        out = [f"{path}.{k}: 칸 다름" for k in sorted(set(a) ^ set(b))]
        for k in sorted(set(a) & set(b)):
            out += diff(a[k], b[k], f"{path}.{k}")
        return out
    if isinstance(b, list):
        if not isinstance(a, list) or len(a) != len(b):
            return [f"{path}: 목록 길이 · 종류 다름"]
        out = []
        for i, (x, y) in enumerate(zip(a, b)):
            out += diff(x, y, f"{path}[{i}]")
        return out
    return [] if type(a) is type(b) and a == b else [f"{path}: {a!r} ≠ {b!r}"]


# ── 주별 표(검산 쪽) ───────────────────────────────────────────────────────────────────
def _mode(e: dict, mode: str) -> dict[str, Any]:
    counted = e["status"] in ("OK", "INVALID")
    sl = {sel: e.get(f"slots_{sel}", []) for sel in P.SELS}

    def bad(s: dict) -> bool:
        if mode == "alt":
            return s["entry"] == "OK" and s["exit"] == "UNKNOWN"
        return s["entry"] == "UNKNOWN" or s["exit"] == "UNKNOWN"

    ret, kx = {sel: e[f"ret_{sel}"] for sel in P.SELS}, e.get("kodex")
    ex = {
        sel: None if ret[sel] is None or kx is None else ret[sel] - kx for sel in P.SELS
    }
    return {
        "status": e["status"],
        "ret": ret,
        "kodex": kx,
        "ex": ex,
        "d": e["d"],
        "unknown": {sel: sum(map(bad, sl[sel])) if counted else 0 for sel in P.SELS},
        "slots": {sel: len(sl[sel]) if counted else 0 for sel in P.SELS},
        "cash": {sel: sum(s.get("value") == "CASH" for s in sl[sel]) for sel in P.SELS},
    }


def table(src: dict) -> tuple[list[dict], dict]:
    """주별 근거표 · 기록 행 재계산 대조 · POC7-05 요약 재집계 — 다르면 VerifyStop."""
    st = structure(src)
    pos, situ, k = st["pos"], st["situ"], src["k"]
    src["apos"] = {x: i for i, x in enumerate(src["axis"])}
    if src["axis"][src["apos"][src["dates"][0]] :] != src["dates"]:  # noqa: E203
        raise VerifyStop("코스피 축이 가격판 축의 뒷부분과 다름")
    tab, bad, rows = [], [], {}
    for w, x in zip(src["weeks"], src["rows"]):
        t = pos[w["signal"]]
        pa = src["apos"]
        e1, e2 = pa[w["entry"]], pa[w["exit"]]
        rec: dict[str, Any] = {"j": w["signal"], "d0": w["entry"], "d5": w["exit"]}
        rec.update(period="A" if w["signal"] < P.SPLIT_B else "B", situ=situ[t])
        h60 = max(k[t - 59 : t + 1]) if t >= 59 else None  # noqa: E203
        rec.update(k=k[t], h60=h60)
        rec.update(
            k5=k[t - 5] if t >= 5 else None, cl=st["cl"].get(w["signal"]), ranges={}
        )
        for r in P.RANGES:
            g = w["ranges"][r]
            ok = g["status"] == "OK"
            own = {m: pair(src, w, r, m) for m in P.MODES}
            rows[(w["signal"], r)] = own
            for m in P.MODES:
                bad += diff(x["ranges"][r][m], plain(own[m]), f"{w['signal']}.{r}.{m}")
            one: dict[str, Any] = {"sel": g["status"], "dd": None}
            one["codes"] = {"base": g["base"], "exp": g["exp"][P.CID]} if ok else None
            one["same"] = set(g["base"]) == set(g["exp"][P.CID]) if ok else None
            one["modes"] = {m: _mode(own[m], m) for m in P.MODES}
            if ok:
                dd = {"kodex": basket(src, [P.BENCH], e1, e2, "base")["mdd"]}
                for sel in P.SELS:
                    dd[sel] = basket(src, one["codes"][sel], e1, e2, "base")["mdd"]
                one["dd"] = {kk: None if v is None else -v for kk, v in dd.items()}
            rec["ranges"][r] = one
        tab.append(rec)
    if bad:
        raise VerifyStop(
            f"POC7-05 기록 행이 독립 재계산과 다름 {len(bad)}곳: {bad[:4]}"
        )
    return tab, {"st": st, "rows": rows}
