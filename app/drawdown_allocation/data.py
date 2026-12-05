"""자료 — 입력 사본(이번 형식) · POC7-10 자료 함수 불러 쓰기 · 두 구간 자료 점검 · 월 첫 거래일(PLAN §2 · §3-4 · 판정 M8).

```text
원본       POC6-19 코스피 사본(해시 고정) — 엄격 읽기 · 069500 봉인 패널 · 축 대조 = POC7-10 data(고치지 않음)
입력 사본  lock 이 축 끝까지의 행만 locks/<id>/kospi_used.json 으로 복사(이번 형식 이름) · run · verify 는 사본만 읽음
구간       준비 = SPLIT 앞(첫 판단 가능일 ~ 마지막 날) · 확인 = SPLIT 이후 첫날 ~ 축 끝
점검       종가(행 · 유한 양수 · 구간 첫날과 같은 연결 구간) · 시가(체결 가능 · 유한 양수) — 신호와 무관한 상태 값만
```
"""

from __future__ import annotations

import datetime as dt
import json
import math
from typing import Any

from app.drawdown_allocation.protocol import (
    PEAK_DAYS,
    SCHEMA,
    SPLIT,
    YEAR_DAYS,
    CheckRequired,
    Config,
    rel_src,
)
from app.drawdown_reentry import data as DD
from app.drawdown_reentry.data import Line
from app.entry_timing.protocol import dumps

INPUT_KEYS = set(DD.INPUT_KEYS)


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


def input_doc(cfg: Config, src: dict[str, Any]) -> dict[str, Any]:
    """잠금 입력 사본 — 원본에서 축 끝까지의 행만."""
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
    """잠긴 입력 사본 — 쓰기 형식 바이트 그대로 · 칸 · 꼴 · 축 끝(run 이 읽음)."""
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
    rows = DD.check_rows(doc["rows"], "잠긴 입력 사본")
    if rows[-1][0] > cfg.axis_end:
        raise CheckRequired("잠긴 입력 사본에 축 끝 뒤 행이 있음")
    return doc


def from_source(cfg: Config) -> tuple[dict, dict, Line]:
    """원본 → 입력 사본 내용 · 069500 · 공통 구간(count · lock)."""
    doc = input_doc(cfg, DD.read_source(cfg))
    etf = DD.load_etf(cfg)
    return doc, etf, DD.make_line(etf, doc, cfg)


def split_at(dates: list[str]) -> int:
    """확인 구간 첫 위치 — 준비 구간에 첫 판단 가능일이 있고 확인 구간에 하루 이상 있어야 한다."""
    c0 = next((i for i, d in enumerate(dates) if d >= SPLIT), None)
    if c0 is None:
        raise CheckRequired(f"확인 구간({SPLIT} 이후) 날짜가 없음")
    if c0 < PEAK_DAYS:
        raise CheckRequired("준비 구간에 첫 판단 가능일이 없음(60거래일 미만)")
    return c0


def _fin(v: float) -> bool:
    return isinstance(v, float) and math.isfinite(v) and v > 0


def close_ok(line: Line, t: int, seg0: int) -> bool:
    return line.row[t] and _fin(line.I[t]) and line.seg[t] == seg0


def open_ok(line: Line, t: int) -> bool:
    return line.ok[t] and _fin(line.O[t])


def span_check(line: Line, lo: int, hi: int, open_lo: int) -> dict[str, Any]:
    """구간 자료 점검(신호와 무관) — 종가 lo ~ hi(lo 의 연결 구간과 같음) · 시가 open_lo ~ hi."""
    d = line.dates
    seg0 = line.seg[lo]
    bad_c = [d[t] for t in range(lo, hi + 1) if not close_ok(line, t, seg0)]
    bad_o = [d[t] for t in range(open_lo, hi + 1) if not open_ok(line, t)]
    return {
        "first": d[lo],
        "last": d[hi],
        "days": hi - lo + 1,
        "close_ok": hi - lo + 1 - len(bad_c),
        "open_ok": hi - open_lo + 1 - len(bad_o),
        "open_days": hi - open_lo + 1,
        "missing_close": bad_c[:5],
        "missing_open": bad_o[:5],
        "segments": len({line.seg[t] for t in range(lo, hi + 1)}),
    }


def month_firsts(dates: list[str], lo: int, hi: int) -> list[int]:
    """lo ~ hi 의 매월 첫 거래일 위치(lo 포함)."""
    return [t for t in range(lo, hi + 1) if t == lo or dates[t][:7] != dates[t - 1][:7]]


def calendar(dates: list[str], c0: int) -> dict[str, Any]:
    """확인 구간 달력 — 월 첫 거래일 · 달력일 · 연수(M3)."""
    hi = len(dates) - 1
    mf = month_firsts(dates, c0, hi)
    days = (dt.date.fromisoformat(dates[hi]) - dt.date.fromisoformat(dates[c0])).days
    if days <= 0:
        raise CheckRequired("확인 구간이 하루뿐 — 연복리 연수를 셀 수 없음")
    return {
        "months": len(mf),
        "month_firsts": [dates[t] for t in mf],
        "calendar_days": days,
        "years": days / YEAR_DAYS,
    }
