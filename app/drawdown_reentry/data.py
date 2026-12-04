"""자료 — 코스피 원본 · 잠긴 입력 사본 엄격 읽기 · 069500 봉인 패널 · 축 대조 · 자료 점검 값(PLAN §2 · 판정 §4-4).

```text
원본       POC6-19 inputs/kospi_close.json · 해시 고정 · 겹친 칸 · NaN · 날짜 꼴 · 순서 · 0 이하 = 확인 필요
입력 사본  lock 이 축 끝까지의 행만 locks/<id>/kospi_used.json 으로 복사 · run · verify 는 이 사본만 읽음
           쓰기 형식 바이트 그대로가 아니면(손편집 · 겹친 칸) 확인 필요
축 대조    코스피 날짜 = 069500 축의 첫 코스피 날짜 이후 전부(빠짐 · 남음 0) · 축 끝 = 고정 축 끝 · 아니면 확인 필요
정수       k = round(100 × 종가) · 소수 셋째 자리 이하 값이 있으면 확인 필요
```
"""

from __future__ import annotations

import datetime as dt
import json
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.drawdown_reentry.protocol import (
    BENCH,
    PEAK_DAYS,
    SCHEMA,
    CheckRequired,
    Config,
    rel_src,
)
from app.entry_timing import data as DA
from app.entry_timing.protocol import dumps
from app.ml_evidence import store

DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
SOURCE_KEYS = {"rows", "source_table"}
INPUT_KEYS = {
    "schema", "source", "source_sha256", "source_table", "source_rows", "source_first",
    "source_last", "axis_end", "rows",
}  # fmt: skip
SEAL_KEYS = ("file_sha256", "content_sha256", "member_dates", "first_date", "last_date")


def _no_dup(pairs: list) -> dict:
    out: dict = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"겹친 칸 {k}")
        out[k] = v
    return out


def _bad_const(x: str) -> Any:
    raise ValueError(f"허용하지 않는 값 {x}")


def _loads(raw: bytes, what: str) -> Any:
    try:
        return json.loads(raw, object_pairs_hook=_no_dup, parse_constant=_bad_const)
    except (ValueError, RecursionError) as e:
        raise CheckRequired(f"{what}을 해석할 수 없음({e})"[:300]) from e


def check_rows(rows: Any, what: str) -> list[list]:
    """[날짜, 종가, 출처] 목록 — 꼴 · 실제 날짜 · 엄격한 오름차순 · 유한한 양수 · 출처 글자."""
    if not isinstance(rows, list) or not rows:
        raise CheckRequired(f"{what}: 행 목록이 비었거나 목록이 아님")
    prev = None
    for i, r in enumerate(rows):
        if not (isinstance(r, list) and len(r) == 3):
            raise CheckRequired(f"{what}: {i}번째 행 꼴이 다름")
        d, c, s = r
        if not (isinstance(d, str) and DATE.fullmatch(d)):
            raise CheckRequired(f"{what}: {i}번째 행 날짜 꼴")
        try:
            dt.date.fromisoformat(d)
        except ValueError as e:
            raise CheckRequired(f"{what}: {i}번째 행 날짜가 없는 날({d})") from e
        if (
            isinstance(c, bool)
            or not isinstance(c, (int, float))
            or not math.isfinite(c)
            or c <= 0
        ):
            raise CheckRequired(f"{what}: {d} 종가가 유한한 양수가 아님")
        if not (isinstance(s, str) and s):
            raise CheckRequired(f"{what}: {d} 출처가 비었음")
        if prev is not None and d <= prev:
            raise CheckRequired(f"{what}: 날짜가 엄격한 오름차순이 아님({prev} → {d})")
        prev = d
    return rows


def cents(c: float) -> int:
    """코스피 종가 → 1/100 단위 정수(정확 비교 · PLAN §3-1)."""
    k = round(c * 100)
    if abs(c * 100 - k) > 1e-6:
        raise CheckRequired(f"코스피 종가가 소수 둘째 자리 아래 값을 가짐: {c}")
    return int(k)


def read_source(cfg: Config) -> dict[str, Any]:
    """코스피 원본 — 해시(고정값) · 엄격 해석. count · lock 만 읽는다."""
    try:
        raw = Path(cfg.kospi_src).read_bytes()
    except OSError as e:
        raise CheckRequired(f"코스피 원본을 읽을 수 없음({type(e).__name__})") from e
    h = store.sha256_bytes(raw)
    if cfg.kospi_sha is not None and h != cfg.kospi_sha:
        raise CheckRequired("코스피 원본 해시가 고정값과 다름")
    doc = _loads(raw, "코스피 원본")
    if not isinstance(doc, dict) or set(doc) != SOURCE_KEYS:
        raise CheckRequired("코스피 원본 칸 목록이 다름")
    if not (isinstance(doc["source_table"], str) and doc["source_table"]):
        raise CheckRequired("코스피 원본 source_table")
    return {
        "sha256": h,
        "table": doc["source_table"],
        "rows": check_rows(doc["rows"], "코스피 원본"),
    }


def input_doc(cfg: Config, src: dict[str, Any]) -> dict[str, Any]:
    """잠금 입력 사본 — 원본에서 축 끝까지의 행만(판정 §4-4)."""
    rows = src["rows"]
    used = [r for r in rows if r[0] <= cfg.axis_end]
    if not used:
        raise CheckRequired("축 끝까지의 코스피 행이 없음")
    return {
        "schema": SCHEMA["input"],
        "source": rel_src(cfg),
        "source_sha256": src["sha256"],
        "source_table": src["table"],
        "source_rows": len(rows),
        "source_first": rows[0][0],
        "source_last": rows[-1][0],
        "axis_end": cfg.axis_end,
        "rows": used,
    }


def parse_input(raw: bytes, cfg: Config) -> dict[str, Any]:
    """잠긴 입력 사본 — 쓰기 형식 바이트 그대로 · 칸 · 꼴 · 축 끝(run · verify 가 읽음)."""
    doc = _loads(raw, "잠긴 입력 사본")
    if dumps(doc) != raw:
        raise CheckRequired(
            "잠긴 입력 사본이 쓰기 형식 그대로가 아님(손으로 고친 꼴 등)"
        )
    if not isinstance(doc, dict) or set(doc) != INPUT_KEYS:
        raise CheckRequired("잠긴 입력 사본 칸 목록이 다름")
    if doc["schema"] != SCHEMA["input"] or doc["axis_end"] != cfg.axis_end:
        raise CheckRequired("잠긴 입력 사본 schema · 축 끝")
    n = doc["source_rows"]
    if isinstance(n, bool) or not isinstance(n, int) or n < len(doc["rows"]):
        raise CheckRequired("잠긴 입력 사본 source_rows")
    for k in ("source", "source_table", "source_first", "source_last"):
        if not (isinstance(doc[k], str) and doc[k]):
            raise CheckRequired(f"잠긴 입력 사본 {k}")
    if not (isinstance(doc["source_sha256"], str) and len(doc["source_sha256"]) == 64):
        raise CheckRequired("잠긴 입력 사본 source_sha256")
    rows = check_rows(doc["rows"], "잠긴 입력 사본")
    if rows[-1][0] > cfg.axis_end:
        raise CheckRequired("잠긴 입력 사본에 축 끝 뒤 행이 있음")
    return doc


def load_etf(cfg: Config) -> dict[str, Any]:
    """069500 봉인 패널(봉인 앞뒤 확인 · 연결 종가 I · 합성 시가 O* · 체결 가능)."""
    p = DA.load(cfg.sealed())
    ci = p.ci
    if BENCH not in ci:
        raise CheckRequired(f"봉인 판에 {BENCH} 이 없음")
    j = ci[BENCH]
    return {
        "axis": list(p.axis),
        "I": [float(x) for x in p.I[j]],
        "O": [float(x) for x in p.O[j]],
        "row": [bool(x) for x in p.has_row[j]],
        "ok": [bool(x) for x in p.exec_ok[j]],
        "seg": [int(x) for x in p.seg[j]],
        "seal": {k: p.seal[k] for k in SEAL_KEYS},
    }


@dataclass
class Line:
    """공통 구간(069500 축의 첫 코스피 날짜 ~ 축 끝) 위의 값 — 위치 = 이 목록 위치."""

    dates: list[str]
    k: list[int]
    kv: list[float]
    I: list[float]  # noqa: E741 — 연결 종가(설계 기호)
    O: list[float]
    row: list[bool]
    ok: list[bool]
    seg: list[int]
    check: dict = field(default_factory=dict)


def _fin(v: float) -> bool:
    return isinstance(v, float) and math.isfinite(v) and v > 0


def make_line(etf: dict[str, Any], doc: dict[str, Any], cfg: Config) -> Line:
    """축 대조(빠짐 · 남음 0) → 공통 구간 · 자료 점검 값."""
    axis = etf["axis"]
    if not axis or axis[-1] != cfg.axis_end:
        raise CheckRequired("069500 축 끝이 고정 축 끝과 다름")
    rows = doc["rows"]
    kd = [r[0] for r in rows]
    pos = {d: i for i, d in enumerate(axis)}
    if kd[0] not in pos:
        raise CheckRequired(f"첫 코스피 날짜({kd[0]})가 069500 축에 없음")
    a0 = pos[kd[0]]
    want = axis[a0:]
    if kd != want:
        miss = len(set(want) - set(kd))
        extra = len(set(kd) - set(want))
        raise CheckRequired(
            f"코스피 날짜가 069500 축과 다름(빠짐 {miss} · 남음 {extra} · 순서 포함)"
        )
    k = [cents(r[1]) for r in rows]
    ii, oo = etf["I"], etf["O"]
    check = {
        "kospi": {
            "source": doc["source"],
            "source_sha256": doc["source_sha256"],
            "source_table": doc["source_table"],
            "source_rows": doc["source_rows"],
            "source_first": doc["source_first"],
            "source_last": doc["source_last"],
            "used_rows": len(rows),
            "used_first": kd[0],
            "used_last": kd[-1],
            "sources": dict(sorted(Counter(r[2] for r in rows).items())),
            "decimals": 2,
        },
        "axis": {
            "days": len(axis),
            "first": axis[0],
            "last": axis[-1],
            "common_days": len(want),
            "common_first": want[0],
            "missing_kospi": 0,
            "extra_kospi": 0,
            "first_eligible": want[PEAK_DAYS - 1] if len(want) >= PEAK_DAYS else None,
        },
        "etf": {
            "code": BENCH,
            "rows": sum(etf["row"]),
            "exec_ok": sum(etf["ok"]),
            "finite_close": sum(1 for v in ii if _fin(v)),
            "finite_open": sum(1 for v in oo if _fin(v)),
            "segments": len({s for s in etf["seg"] if s >= 0}),
        },
    }
    return Line(
        dates=want,
        k=k,
        kv=[r[1] for r in rows],
        I=ii[a0:],
        O=oo[a0:],
        row=etf["row"][a0:],
        ok=etf["ok"][a0:],
        seg=etf["seg"][a0:],
        check=check,
    )
