"""POC8-02 독립 다시 계산 — `fx_entry` · `market_inputs` 를 쓰지 않는다(표준 라이브러리만).

```text
입력   POC8-01 공식 rows.json · POC6-19 macro.csv 를 직접 읽는다(파일마다 한 번 읽은 바이트로 해시 확인 · 해석)
가림   판단일 J 마다 '이용 가능 시각 > J 23:59:59 KST' 인 관측을 지운 목록에서 계산
값     지운 목록의 마지막 관측 종가 ÷ 그보다 20개 앞 관측 종가 − 1(21개 미만 = 값 없음)
대조   주별 행 · 결과의 모든 칸(칸 이름 집합 · 목록 길이 · JSON 종류 · 값)
       JSON 종류 = 없음 · 참거짓 · 정수 · 실수 · 글자 · 목록 · 객체(정수 ≠ 실수 · 참거짓 ≠ 정수 · r2 F4)
       실수 = 유한하고 완전히 같음(0 의 부호까지) · 정수 = 실수로 바꾸지 않고 그대로 비교
       결과 첫 장 · 보고서 글은 부르는 쪽이 독립 수치로 다시 그린 것을 넘겨 대조(r1 F2)
```
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import json
import math
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
SERIES = "YAHOO_KRW_X_CLOSE_KRW_PER_USD"
RUN_ID = "20261209T071407Z_51a3474a"
ROWS_SHA = "8ff6f75991eb25c2f5b35138b3f0ca668558d247aff9c34df7684535acfc6a80"
MACRO_SHA = "60be6c20fd453c187995672238e62b155454a15eca762af69a6694d11c7e9ef0"
GAP, LAG_DAYS, TIE, SPLIT, THIN = 20, 2, 1e-12, "2024-01-01", 5
GROUPS = ("rebound", "up", "box", "defer")
PERIODS = ("all", "pre2024", "post2024")
RESULT_KEYS = ("signs", "table", "within", "common", "weights", "combined")
RESULT_KEYS += ("action", "concentration", "judgment")


class VerifyStop(Exception):
    """독립 검산이 입력을 믿을 수 없을 때(입력 확인 필요)."""


def pinned_bytes(path: Path, want: str) -> bytes:
    """파일을 한 번만 읽고 그 바이트의 sha256 을 확인해 돌려준다(확인한 바이트 = 해석할 바이트 · r1 F3)."""
    p = Path(path)
    if not p.is_file():
        raise VerifyStop(f"입력 확인 필요: 파일 없음 {p}")
    data = p.read_bytes()
    h = hashlib.sha256(data).hexdigest()
    if h != want:
        raise VerifyStop(f"입력 확인 필요: 해시 다름 {p.name} {h}")
    return data


def _no_const(x: str) -> Any:
    raise VerifyStop(f"입력 확인 필요: JSON 수 아님 {x}")


def _finite_float(x: str) -> float:
    v = float(x)
    if not math.isfinite(v):  # 1e400 같은 글자는 float 로 inf 가 된다
        raise VerifyStop(f"입력 확인 필요: 실수 범위 밖 {x[:40]}")
    return v


def _no_dup(pairs: list[tuple[str, Any]]) -> dict:
    out: dict = {}
    for k, v in pairs:
        if k in out:
            raise VerifyStop(f"입력 확인 필요: JSON 중복 칸 {k}")
        out[k] = v
    return out


def strict_json(data: bytes) -> Any:
    """엄격 JSON — 읽는 곳 한 곳에서 UTF-8 · NaN · Infinity · 범위 밖 실수 · 중복 칸 ·
    너무 긴 정수(파이썬 한도 4300자리) · 너무 깊은 중첩을 모두 입력 확인 필요로 멈춘다."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as e:
        raise VerifyStop("입력 확인 필요: UTF-8 아님") from e
    try:
        return json.loads(
            text,
            parse_constant=_no_const,
            parse_float=_finite_float,
            object_pairs_hook=_no_dup,
        )
    except (ValueError, RecursionError) as e:
        raise VerifyStop(f"입력 확인 필요: JSON 형식 {_short(str(e))}") from e


def _real(x: Any, what: str) -> float:
    """입력 실수 칸 — 실수 종류 · 유한만(정수 · 글자를 실수로 바꾸지 않음)."""
    if type(x) is not float or not math.isfinite(x):
        raise VerifyStop(f"입력 확인 필요: 실수 칸 아님 {what}")
    return x


def _pair(x: dict, what: str) -> dict[str, float]:
    return {"ret": _real(x["ret"], what), "mdd": _real(x["mdd"], what)}


def read_rows(path: Path, sha: str = ROWS_SHA) -> list[dict]:
    doc = strict_json(pinned_bytes(path, sha))
    if doc.get("schema") != "poc8_01_rows_v1" or doc.get("run") != RUN_ID:
        raise VerifyStop("입력 확인 필요: rows.json 형식 · 실행이 다름")
    out = []
    for r in doc["rows"]:
        now, wait, trend = (
            _pair(r[k], f"{r['j']} {k}") for k in ("now", "wait", "trend")
        )
        d = now["ret"] - wait["ret"]
        if d != _real(r["diff"], f"{r['j']} diff"):
            raise VerifyStop(f"입력 확인 필요: diff 다름 {r['j']}")
        out.append(
            {
                "j": r["j"],
                "g": r["regime"],
                "case": r["case"],
                "d": d,
                "now": (now["ret"], now["mdd"]),
                "wait": (wait["ret"], wait["mdd"]),
                "trend": (trend["ret"], trend["mdd"]),
                "out": {"now": now, "wait": wait, "trend": trend},
            }
        )
    return out


def read_fx(path: Path, sha: str = MACRO_SHA) -> list[dict]:
    """원/달러 정본 관측(날짜 · 시간대 · 종가 · 표시 · 이용 가능 시각 KST)."""
    text = pinned_bytes(path, sha).decode("utf-8")
    obs = []
    for r in csv.DictReader(io.StringIO(text, newline="")):
        if r["series_id"] != SERIES or r["canonical"] != "1":
            continue
        day = dt.date.fromisoformat(r["obs_date"]) + dt.timedelta(days=LAG_DAYS)
        tz = ZoneInfo(r["timezone"])
        at = dt.datetime(day.year, day.month, day.day, tzinfo=tz).astimezone(KST)
        obs.append(
            {
                "date": r["obs_date"],
                "tz": r["timezone"],
                "close": _finite_float(r["close"]),
                "flag": r["flag"],
                "at": at,
            }
        )
    if [o["date"] for o in obs] != sorted({o["date"] for o in obs}):
        raise VerifyStop("입력 확인 필요: 원/달러 날짜 순서 · 중복")
    return obs


def fx_at(j: str, obs: list[dict]) -> dict[str, Any]:
    """J 마감 뒤 관측을 지운 목록으로 값 · 사유 · 근거 · 경과일(공식 행의 `fx` 칸과 같은 모양)."""
    y, m, d = (int(x) for x in j.split("-"))
    cut = dt.datetime(y, m, d, 23, 59, 59, tzinfo=KST)
    seen = [o for o in obs if o["at"] <= cut]
    if len(seen) < GAP + 1:
        return {
            "value": None,
            "reasons": [f"MACRO_SHORT {SERIES}"],
            "evidence": {},
            "lag_days": None,
        }
    a, b = seen[-1], seen[-1 - GAP]
    days = dt.date.fromisoformat(a["date"]) - dt.date.fromisoformat(b["date"])
    return {
        "value": a["close"] / b["close"] - 1.0,
        "reasons": [],
        "evidence": {
            "series": SERIES,
            "timezone": a["tz"],
            "latest": [a["date"], a["close"], a["at"].isoformat()],
            "base": [b["date"], b["close"], b["at"].isoformat()],
            "calendar_days": days.days,
            "flags": sorted({o["flag"] for o in seen[-1 - GAP :]}),  # noqa: E203
        },
        "lag_days": (dt.date(y, m, d) - dt.date.fromisoformat(a["date"])).days,
    }


def _avg(xs: list[float]) -> Optional[float]:
    return None if not xs else math.fsum(xs) / len(xs)


def _cell(ws: list[dict]) -> dict[str, Any]:
    n = len(ws)
    up = sum(1 for w in ws if w["d"] > TIE)
    down = sum(1 for w in ws if w["d"] < -TIE)
    worst = None
    for w in ws:
        if worst is None or (w["d"], w["j"]) < (worst["d"], worst["j"]):
            worst = w
    a, b = _avg([w["now"][1] for w in ws]), _avg([w["wait"][1] for w in ws])
    return {
        "weeks": n,
        "cases": len({w["case"] for w in ws if w["case"] is not None}),
        "thin": n > 0 and n < THIN,
        "ahead": up,
        "tie": n - up - down,
        "behind": down,
        "diff_mean": _avg([w["d"] for w in ws]),
        "mdd_mean": {"now": a, "wait": b},
        "mdd_diff": None if n == 0 else a - b,
        "worst": (
            None
            if worst is None
            else {"j": worst["j"], "now": worst["now"][0], "wait": worst["wait"][0]}
        ),
    }


def _top(pairs: list[tuple[str, float]]) -> dict[str, Any]:
    total = math.fsum(v for _, v in pairs)
    order = sorted(pairs, key=lambda t: (-t[1], t[0]))[:3]
    return {
        "total": total,
        "share": (math.fsum(v for _, v in order) / total) if total > 0 else None,
        "weeks": [{"j": j, "size": v} for j, v in order],
    }


def recompute(rows_path: Path, macro_path: Path, **sha: str) -> dict[str, Any]:
    rows = read_rows(rows_path, sha.get("rows", ROWS_SHA))
    obs = read_fx(macro_path, sha.get("macro", MACRO_SHA))
    for r in rows:
        f = fx_at(r["j"], obs)
        v = f["value"]
        r["fx"] = f
        r["s"] = (
            "missing" if v is None else ("up" if v > 0 else "down" if v < 0 else "zero")
        )
        r["p"] = "pre2024" if r["j"] < SPLIT else "post2024"
    table: dict = {}
    within: dict = {}
    for g in GROUPS + ("all",):
        table[g], within[g] = {}, {}
        for p in PERIODS:
            sel = [
                r
                for r in rows
                if (g == "all" or r["g"] == g) and (p == "all" or r["p"] == p)
            ]
            cu = _cell([r for r in sel if r["s"] == "up"])
            cd = _cell([r for r in sel if r["s"] == "down"])
            table[g][p] = {
                "up": cu,
                "down": cd,
                "zero": sum(1 for r in sel if r["s"] == "zero"),
                "missing": sum(1 for r in sel if r["s"] == "missing"),
            }
            ok = cu["diff_mean"] is not None and cd["diff_mean"] is not None
            within[g][p] = cd["diff_mean"] - cu["diff_mean"] if ok else None
    common = [
        g
        for g in GROUPS
        if min(table[g][p][s]["weeks"] for p in PERIODS[1:] for s in ("up", "down"))
        >= 1
    ]
    size = {
        g: table[g]["all"]["up"]["weeks"] + table[g]["all"]["down"]["weeks"]
        for g in common
    }
    tot = sum(size.values())
    weights = {g: size[g] / tot for g in common} if tot else {}
    combined = {
        p: (math.fsum(weights[g] * within[g][p] for g in weights) if weights else None)
        for p in PERIODS
    }
    act = _action(rows)
    return {
        "signs": {r["j"]: r["s"] for r in rows},
        "rows": [
            {
                "j": r["j"],
                "regime": r["g"],
                "case": r["case"],
                "period": r["p"],
                "sign": r["s"],
                "fx": r["fx"],
                **r["out"],
                "diff": r["d"],
            }
            for r in rows
        ],
        "table": table,
        "within": within,
        "common": common,
        "weights": weights,
        "combined": combined,
        "action": act,
        "concentration": _concentration(rows, table, weights),
        "judgment": _judge(common, combined, act),
    }


def _action(rows: list[dict]) -> dict[str, Any]:
    v = [r for r in rows if r["s"] != "missing"]
    ch = [r for r in v if r["s"] == "up"]
    pick = [r["wait"] if r["s"] == "up" else r["now"] for r in v]
    br, bm = _avg([r["now"][0] for r in v]), _avg([r["now"][1] for r in v])
    rr, rm = _avg([x[0] for x in pick]), _avg([x[1] for x in pick])
    grid = {a: {"better": 0, "tie": 0, "worse": 0} for a in ("loss", "zero", "gain")}
    avoided = reduced = 0
    gains, losses = [], []
    for r in ch:
        n0, w0, d = r["now"][0], r["wait"][0], r["d"]
        row = "loss" if n0 < 0 else "gain" if n0 > 0 else "zero"
        col = "better" if d < -TIE else "worse" if d > TIE else "tie"
        grid[row][col] += 1
        if col == "better":
            gains.append(-d)
            if n0 < 0:
                avoided += w0 >= 0
                reduced += w0 < 0
        elif col == "worse":
            losses.append(d)
    nb = sum(grid[x]["better"] for x in grid)
    nw = sum(grid[x]["worse"] for x in grid)
    return {
        "weeks": len(v),
        "changed": len(ch),
        "base": {"ret": br, "mdd": bm},
        "rule": {"ret": rr, "mdd": rm},
        "ret_gain": None if not v else rr - br,
        "mdd_gain": None if not v else rm - bm,
        "better": nb,
        "tie": len(ch) - nb - nw,
        "worse": nw,
        "gain_sum": math.fsum(gains),
        "loss_sum": math.fsum(losses),
        "grid": grid,
        "loss_avoided": avoided,
        "loss_reduced": reduced,
        "missed_gain": grid["gain"]["worse"],
        "trend": {
            "ret": _avg([r["trend"][0] for r in v]),
            "mdd": _avg([r["trend"][1] for r in v]),
        },
    }


def _concentration(rows: list[dict], table: dict, weights: dict) -> dict[str, Any]:
    ch = [r for r in rows if r["s"] == "up"]
    cases: dict[str, dict] = {}
    for r in rows:
        if r["g"] != "rebound":
            continue
        c = cases.setdefault(r["case"], {"weeks": 0, "up": 0, "down": 0, "d": []})
        c["weeks"] += 1
        if r["s"] in ("up", "down"):
            c[r["s"]] += 1
        c["d"].append(r["d"])
    best = None
    for r in rows:
        if r["g"] not in weights or r["s"] not in ("up", "down"):
            continue
        sgn = 1.0 if r["s"] == "down" else -1.0
        x = weights[r["g"]] * r["d"] / table[r["g"]]["all"][r["s"]]["weeks"] * sgn
        if best is None or abs(x) > abs(best["contribution"]):
            best = {"j": r["j"], "regime": r["g"], "sign": r["s"], "contribution": x}
    return {
        "gain": _top([(r["j"], -r["d"]) for r in ch if r["d"] < -TIE]),
        "loss": _top([(r["j"], r["d"]) for r in ch if r["d"] > TIE]),
        "rebound_cases": [
            {
                "case": k,
                "weeks": c["weeks"],
                "up": c["up"],
                "down": c["down"],
                "both": bool(c["up"] and c["down"]),
                "diff_sum": math.fsum(c["d"]),
            }
            for k, c in sorted(cases.items())
        ],
        "top_week": best,
    }


def _judge(common: list[str], comb: dict, act: dict) -> dict[str, Any]:
    if not common or None in comb.values():
        return {"step": 1, "code": "data_short", "close": True}
    if min(comb.values()) <= TIE:
        return {"step": 2, "code": "direction_not_met", "close": True}
    r, m = act["ret_gain"], act["mdd_gain"]
    if r <= TIE and m <= TIE:
        return {"step": 3, "code": "no_action_value", "close": True}
    if (r <= TIE < m) or (r > TIE and m < -TIE):
        return {
            "step": 4,
            "code": "tradeoff",
            "close": False,
            "ret_same": abs(r) <= TIE,
        }
    return {"step": 5, "code": "candidate", "close": False}


# ── 대조 ────────────────────────────────────────────────────────────────────────────


def _short(text: str, n: int = 120) -> str:
    """기록 · 메시지 글 — 길이 제한 · UTF-8 로 쓸 수 없는 글자(짝 없는 대리 문자)는 \\u 표기로."""
    text = text.encode("utf-8", "backslashreplace").decode("utf-8")
    return text if len(text) <= n else text[:n] + f"…(+{len(text) - n}자)"


KINDS = ((bool, "bool"), (int, "int"), (float, "float"), (str, "str"))
KINDS += ((list, "list"), (dict, "dict"))


def _kind(x: Any) -> str:
    """JSON 종류(참거짓을 정수보다 먼저 · 그 밖의 파이썬 종류는 이름 그대로 = 어떤 JSON 과도 다름)."""
    if x is None:
        return "null"
    for t, name in KINDS:
        if type(x) is t:
            return name
    return f"python:{type(x).__name__}"


def _same(a: Any, b: Any, path: str, bad: list[str]) -> None:
    """칸 이름 집합 · 길이 · JSON 종류 · 값이 모두 같아야 함(r1 F2 · r2 F4).

    실수는 둘 다 유한 · 같은 값 · 같은 0 부호. 정수는 실수로 바꾸지 않고 그대로 비교(큰 정수도 넘침 없음).
    재귀는 두 쪽이 같은 종류의 목록 · 객체일 때만 내려가므로 깊이는 기대값(독립 계산)의 깊이를 넘지 않는다.
    """
    ka, kb = _kind(a), _kind(b)
    if ka != kb:
        bad.append(f"{path} 종류 다름 {ka} ≠ {kb}")
    elif ka == "dict":
        if set(a) != set(b):
            gap = sorted(_short(str(k), 40) for k in set(a) ^ set(b))
            bad.append(f"{path} 칸 다름 {gap[:10]}")
            return
        for k in a:
            _same(a[k], b[k], f"{path}.{k}", bad)
    elif ka == "list":
        if len(a) != len(b):
            bad.append(f"{path} 길이 다름 {len(a)} ≠ {len(b)}")
            return
        for i, (x, y) in enumerate(zip(a, b)):
            _same(x, y, f"{path}[{i}]", bad)
    elif ka == "float":
        ok = math.isfinite(a) and math.isfinite(b) and a == b
        if not (ok and math.copysign(1.0, a) == math.copysign(1.0, b)):
            bad.append(f"{path} {_short(repr(a))} ≠ {_short(repr(b))}")
    elif a != b:
        bad.append(f"{path} {_short(repr(a))} ≠ {_short(repr(b))}")


def diff_tree(a: Any, b: Any, path: str) -> list[str]:
    """두 값의 다른 곳 목록(빈 목록 = 같음 · `_same` 규칙)."""
    bad: list[str] = []
    _same(a, b, path, bad)
    return bad


def compare_rows(doc: Any, mine: dict, run_id: str) -> list[str]:
    """공식 rows_fx.json 전체 ↔ 독립 다시 계산한 주별 행(모든 칸)."""
    bad: list[str] = []
    want = {"schema": "poc8_02_rows_v1", "run": run_id, "rows": mine["rows"]}
    if not isinstance(doc, dict):
        return ["rows_fx 형식 아님"]
    _same(doc, want, "rows_fx", bad)
    return bad


def compare_result(doc: Any, mine: dict, run_id: str, first_page: dict) -> list[str]:
    """공식 result.json 전체 ↔ 독립 다시 계산 · 독립 수치로 다시 그린 결과 첫 장(모든 칸)."""
    bad: list[str] = []
    want = {"schema": "poc8_02_result_v1", "run": run_id, "first_page": first_page}
    want.update({k: mine[k] for k in RESULT_KEYS})
    if not isinstance(doc, dict):
        return ["result 형식 아님"]
    _same(doc, want, "result", bad)
    return bad
