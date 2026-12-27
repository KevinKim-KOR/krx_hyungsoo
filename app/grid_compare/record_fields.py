"""POC8-08 기록 칸 검사 — 읽는 곳(`records`)이 칸 하나하나에 쓰는 엄격 검사(PLAN §7-1).

`records.py` 가 KS-10 상한(650줄)을 넘지 않도록 칸 검사만 이 모듈로 나눴다. 검사 내용은 나누기 전과 같다.
"""

from __future__ import annotations

import re
from datetime import time
from typing import Any, Optional, Sequence

from app.grid_compare import basis as BS
from app.grid_compare import schedule as SC
from app.grid_compare.settings import Setting, SettingError, parse_budget, parse_setting
from app.grid_price import ledger as LG
from app.ml_evidence import store
from app.range_paper import inputs as IN
from app.range_paper.inputs import RecordError

RID = re.compile(r"[0-9a-f]{32}")
BOARD_ID = re.compile(r"[0-9a-f]{16}")
SHA = re.compile(r"[0-9a-f]{64}")
SIDES = ("A", "B")
REASON_MAX = 500


def rid_of(v: object, stem: Optional[str]) -> str:
    if (
        not isinstance(v, str)
        or not RID.fullmatch(v)
        or (stem is not None and v != stem)
    ):
        raise RecordError("저장 번호가 파일 이름과 다르거나 형식이 아님")
    return v


def int_of(v: object, key: str, *, low: int = 1) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or v < low:
        raise RecordError(f"{key} 가 약속한 정수가 아님")
    return v


def str_of(v: object, key: str, *, empty: bool = False, cap: int = REASON_MAX) -> str:
    if not isinstance(v, str) or (not empty and not v.strip()) or len(v) > cap:
        raise RecordError(f"{key} 글자가 약속과 다름")
    return v


def setting_of(v: object, key: str) -> Setting:
    if not isinstance(v, dict) or set(v) != {
        "gap_pct",
        "levels",
        "first_weight",
        "entry",
    }:
        raise RecordError(f"{key} 설정 칸이 약속과 다름")
    try:
        s = parse_setting(v)
    except SettingError as e:
        raise RecordError(f"{key} 설정이 틀림({e.message})") from None
    if s.to_dict() != v:
        raise RecordError(f"{key} 설정 글자가 정규 모양이 아님")
    return s


def budget_of(v: object) -> int:
    n = int_of(v, "budget")
    try:
        parse_budget(str(n))
    except SettingError as e:
        raise RecordError(f"예산이 틀림({e.message})") from None
    return n


def rows_of(
    v: object, *, allow_empty: bool = False
) -> tuple[tuple[str, tuple[int, int, int, int]], ...]:
    if not isinstance(v, list) or (not v and not allow_empty):
        raise RecordError("원가격 행이 없음")
    out = []
    last = ""
    for r in v:
        if not isinstance(r, list) or len(r) != 5:
            raise RecordError("원가격 행 모양이 약속과 다름")
        d = IN._day(r[0], "rows.day")
        if d <= last:
            raise RecordError("원가격 행 날짜 순서가 맞지 않음")
        o, h, lo, c = (int_of(x, "rows.price") for x in r[1:])
        if not (lo <= min(o, c) and max(o, c) <= h):
            raise RecordError(f"{d} 시가 · 고가 · 저가 · 종가가 서로 맞지 않음")
        out.append((d, (o, h, lo, c)))
        last = d
    return tuple(out)


def time_of(v: object, key: str) -> str:
    return IN._time(v, key)


def hex_of(v: object, pat: re.Pattern[str], key: str) -> str:
    if not isinstance(v, str) or not pat.fullmatch(v):
        raise RecordError(f"{key} 형식이 아님")
    return v


def _hours_of(x: object, key: str) -> None:
    """정규장 시각 한 칸 — 빈값 또는 ['HH:MM:SS', 'HH:MM:SS'](개장 < 마감)."""
    if x is None:
        return
    if not isinstance(x, list) or len(x) != 2 or not all(isinstance(y, str) for y in x):
        raise RecordError(f"{key} 시각 칸이 약속과 다름")
    try:
        a, b = (time.fromisoformat(y) for y in x)
    except ValueError:
        raise RecordError(f"{key} 시각 칸이 약속과 다름") from None
    if not a < b or [a.isoformat(), b.isoformat()] != x:
        raise RecordError(f"{key} 시각 칸이 약속과 다름")


def schedule_ev(v: object) -> dict[str, Any]:
    """일정 근거 — 판 · 거래일 파일 해시 · 확인 표 · 예외 시각 표 · 보통 시각의 칸과 종류(내용은 그때 값 그대로 둔다)."""
    if not isinstance(v, dict) or set(v) != {
        "version",
        "files",
        "file_years",
        "confirmed",
        "exceptions",
        "normal",
    }:
        raise RecordError("일정 근거 칸이 약속과 다름")
    if v["version"] != SC.VERSION:
        raise RecordError("일정 근거 판이 다름")
    if not isinstance(v["files"], list) or not isinstance(v["file_years"], list):
        raise RecordError("일정 근거 파일 목록이 약속과 다름")
    for f in v["files"]:
        if not isinstance(f, dict) or set(f) != {"path", "sha256"}:
            raise RecordError("일정 근거 파일 칸이 약속과 다름")
        str_of(f["path"], "schedule.path")
        hex_of(f["sha256"], SHA, "schedule.sha256")
    for y in v["file_years"]:
        int_of(y, "schedule.file_years")
    if not isinstance(v["confirmed"], dict):
        raise RecordError("일정 확인 표가 약속과 다름")
    for day, x in v["confirmed"].items():
        IN._day(day, "schedule.confirmed")
        if not isinstance(x, dict) or set(x) != {"hours", "source", "checked"}:
            raise RecordError("일정 확인 표 칸이 약속과 다름")
        _hours_of(x["hours"], "schedule.confirmed")
    if not isinstance(v["exceptions"], dict):
        raise RecordError("예외 시각 표가 약속과 다름")
    for day, x in v["exceptions"].items():
        IN._day(day, "schedule.exceptions")
        _hours_of(x, "schedule.exceptions")
    if v["normal"] is None:
        raise RecordError("보통 정규장 시각이 없음")
    _hours_of(v["normal"], "schedule.normal")
    return v


def _span(x: object, key: str) -> Optional[tuple[str, str, list[str]]]:
    """분배락 확인 기간 한 칸 — (시작, 끝, 분배락일) · 칸이 비면 None."""
    if x is None:
        return None
    if not isinstance(x, dict) or not {"from", "through", "ex_dates"} <= set(x):
        raise RecordError(f"{key} 분배락 확인 칸이 약속과 다름")
    a = IN._day(x["from"], f"{key}.from")
    b = IN._day(x["through"], f"{key}.through")
    ex = x["ex_dates"]
    if a > b or not isinstance(ex, list) or ex != sorted(set(ex)):
        raise RecordError(f"{key} 분배락 확인 기간 · 날짜가 약속과 다름")
    return a, b, [IN._day(d, f"{key}.ex_dates") for d in ex]


def ex_dates_all(sources: list[dict[str, Any]], ex_dates: Sequence[str]) -> set[str]:
    """가격판 근거가 아는 분배락일 전부 — 판의 분배락일 + 출처의 분배락 확인 기록.

    계획 평가(쓰는 곳)와 관찰 기록 읽기(읽는 곳)가 기준일 · 첫 적용 거래일 사이 분배락일을 이 한 곳으로 본다."""
    out = set(ex_dates)
    for _, _, x in ex_spans(sources):
        out.update(x)
    return out


def ex_spans(sources: list[dict[str, Any]]) -> list[tuple[str, str, list[str]]]:
    """출처 목록의 분배락 확인 기간 — '분배락 확인 범위' 칸 + 가격 근거 기록 · 키움 원가격(OCI)의 확인 칸."""
    out: list[tuple[str, str, list[str]]] = []
    for x in sources:
        if x["name"] == BS.SRC_RANGE:
            got = _span(x, BS.SRC_RANGE)
        elif x["name"] == BS.SRC_EV:
            if "ex_check" not in x:
                raise RecordError("가격 근거 기록 출처에 분배락 확인 칸이 없음")
            got = _span(x["ex_check"], BS.SRC_EV)
        elif x["name"] == BS.SRC_OCI:
            out += _oci_spans(x)
            continue
        else:
            continue
        if got is not None:
            out.append(got)
    return out


def _oci_spans(x: dict[str, Any]) -> list[tuple[str, str, list[str]]]:
    """키움 원가격(OCI) 출처 칸(POC8-09) — 이력 식별값과 확인 기간(여럿 · 날짜 순 · 겹치지 않음)."""
    if set(x) != {"name", "schema", "ledger", "rows", "spans"}:
        raise RecordError("키움 원가격(OCI) 출처 칸이 약속과 다름")
    if x["schema"] != LG.SCHEMA:
        raise RecordError("키움 원가격(OCI) 이력 판이 다름")
    hex_of(x["ledger"], SHA, "키움 원가격(OCI) 이력")
    int_of(x["rows"], "oci.rows", low=0)
    if not isinstance(x["spans"], list):
        raise RecordError("키움 원가격(OCI) 확인 기간이 약속과 다름")
    out: list[tuple[str, str, list[str]]] = []
    for y in x["spans"]:
        got = _span(y, BS.SRC_OCI)
        if got is None or got[0] < BS.EV_FROM or (out and got[0] <= out[-1][1]):
            raise RecordError("키움 원가격(OCI) 확인 기간이 약속과 다름")
        if any(not got[0] <= d <= got[1] for d in got[2]):
            raise RecordError("키움 원가격(OCI) 분배락일이 확인 기간 밖")
        guess = y.get("guess")
        if not isinstance(guess, list) or guess != [d for d in got[2] if d in guess]:
            raise RecordError("키움 원가격(OCI) 추정한 날이 분배락일 목록과 다름")
        out.append(got)
    return out


def board_ev(v: object, days: Sequence[str]) -> dict[str, Any]:
    """그 평가에 쓴 가격판 근거 — 칸 · 판 · 키움 검사 판과 쓴 날(날짜에서 다시 셈) · 출처 이름(쓴 날에서 필요한 것)
    · 분배락 확인(10/29 이후 쓴 날마다 확인 기간 안 · 쓴 날에 분배락일 없음)."""
    if not isinstance(v, dict) or set(v) != {
        "board_id",
        "version",
        "sources",
        "kiwoom",
        "ex_dates",
    }:
        raise RecordError("가격판 근거 칸이 약속과 다름")
    hex_of(v["board_id"], BOARD_ID, "가격판 식별값")
    if v["version"] != BS.VERSION:
        raise RecordError("가격판 판이 다름")
    src = v["sources"]
    if not isinstance(src, list) or not src:
        raise RecordError("가격판 출처 목록이 없음")
    names = set()
    for x in src:
        if not isinstance(x, dict) or not isinstance(x.get("name"), str):
            raise RecordError("가격판 출처 칸이 약속과 다름")
        names.add(x["name"])
    days = list(days)
    need = {
        BS.SRC_P3: any(d <= BS.P3_THROUGH for d in days),
        BS.SRC_KW: any(BS.KW_FROM <= d <= BS.KW_THROUGH for d in days),
    }
    if any(want and name not in names for name, want in need.items()):
        raise RecordError("쓴 날짜의 출처가 가격판 근거에 없음")
    if any(d >= BS.EV_FROM for d in days) and not names & set(BS.SRC_DAILY):
        raise RecordError("쓴 날짜의 출처가 가격판 근거에 없음")
    kw = v["kiwoom"]
    if not isinstance(kw, dict) or set(kw) != {
        "check",
        "sha256",
        "used_from",
        "used_through",
        "used_days",
        "passed",
        "held",
    }:
        raise RecordError("키움 근거 칸이 약속과 다름")
    used = [d for d in days if BS.KW_FROM <= d <= BS.KW_THROUGH]
    if (
        kw["check"] != BS.KW_CHECK
        or kw["sha256"] != BS.KW_SHA
        or kw["used_days"] != len(used)
        or kw["used_from"] != (used[0] if used else None)
        or kw["used_through"] != (used[-1] if used else None)
        or int_of(kw["passed"], "kiwoom.passed", low=0) < len(used)
        or not isinstance(kw["held"], dict)
    ):
        raise RecordError("키움 근거가 쓴 날짜와 맞지 않음")
    ex = v["ex_dates"]
    if not isinstance(ex, list) or ex != sorted(set(ex)):
        raise RecordError("분배락일 목록이 약속과 다름")
    for d in ex:
        IN._day(d, "ex_dates")
    if set(ex) & set(days):
        raise RecordError("분배락일이 비교 기간 안에 있음")
    spans = ex_spans(src)
    for d in days:
        if d < BS.EV_FROM:
            continue
        if not any(a <= d <= b for a, b, _ in spans):
            raise RecordError(f"{d} 가 분배락 확인 기간 밖")
        if any(d in x for _, _, x in spans):
            raise RecordError(f"{d} 가 분배락일(확인 기록)")
    return v


def base_ev(v: object, base_close: int) -> dict[str, Any]:
    """기준 종가 근거 — 받은 시각 · 그날 네 값(종가 = 기준 종가) · 근거 번호.

    근거 번호 = 직접 확인이면 가격 근거 기록 번호 · 키움 원가격(OCI · POC8-09)이면 이력 식별값과 수집 묶음 번호."""
    if not isinstance(v, dict):
        raise RecordError("기준 종가 근거 칸이 약속과 다름")
    if set(v) == {"source", "ledger", "run_id", "fetched_at", "ohlc"}:
        if v["source"] != BS.SRC_OCI or not store.run_id_ok(v["run_id"]):
            raise RecordError("기준 종가 근거 칸이 약속과 다름")
        hex_of(v["ledger"], SHA, "키움 원가격(OCI) 이력")
    elif set(v) == {"request_id", "fetched_at", "ohlc"}:
        rid_of(v["request_id"], None)
    else:
        raise RecordError("기준 종가 근거 칸이 약속과 다름")
    time_of(v["fetched_at"], "base_evidence.fetched_at")
    x = v["ohlc"]
    if not isinstance(x, list) or len(x) != 4:
        raise RecordError("기준일 네 값 모양이 약속과 다름")
    o, h, lo, c = (int_of(n, "base_evidence.ohlc") for n in x)
    if not (lo <= min(o, c) and max(o, c) <= h):
        raise RecordError("기준일 시가 · 고가 · 저가 · 종가가 서로 맞지 않음")
    if c != base_close:
        raise RecordError("기준 종가가 근거의 그날 종가와 다름")
    return v


def source_of(v: object) -> Optional[dict[str, Any]]:
    if v is None:
        return None
    if not isinstance(v, dict) or set(v) != {"comparison", "side", "setting", "budget"}:
        raise RecordError("가져온 곳 칸이 약속과 다름")
    rid_of(v["comparison"], None)
    if v["side"] not in SIDES:
        raise RecordError("가져온 쪽이 A · B 가 아님")
    setting_of(v["setting"], "가져온 설정")
    budget_of(v["budget"])
    return v
