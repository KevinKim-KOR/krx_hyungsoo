"""연구 기록 형식표 — 모든 깊이의 칸 목록 · 형식 · 목록 길이 · 정해진 값(검증자 r2 F2 · shapes.py 1단계).

```text
형식표   실행이 쓴 기록 실측 그대로(우리 주 기록 · 성과 행 · 기준 주 기록 · 성과 행)
         참거짓 ≠ 정수 ≠ 소수 · 날짜 꼴 · 빠진 칸 · 더한 칸 · 목록 길이 · 상태값 = 어긋남
fit      어긋난 첫 자리 문장 · 어떤 값이 와도 예외를 내지 않는다(배열 상태값 등 · r2 행 단위 오류 기록)
```
shapes.py 에서 나눔(KS-10 · 600줄 아래).
"""

from __future__ import annotations

import math
import re
from typing import Any

from app.candidate_volatility.protocol import KEYS, N_PICK, RANGES

TOL = 1e-12
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
ORDER_KEEP = 10  # POC7-05 weeks.ORDER_KEEP(순위 앞부분)
LAG_NAMES = ("1", "2", "4")


def real(v: Any) -> bool:
    """유한한 소수(실행 쪽이 늘 float 로 쓰는 칸 · 정수 · 참거짓 아님)."""
    return isinstance(v, float) and math.isfinite(v)


def whole(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def near(a: Any, b: Any) -> bool:
    return real(a) and real(b) and abs(a - b) <= TOL


# ── 1단계 형식표 ────────────────────────────────────────────────────────────
# "str" · "date" · "int" · "float" · "bool" · "none" · ("opt", 표) · ("enum", 값들)
# ("list", 표, 길이|None)
# ("tuple", 표들) · ("obj", {칸: 표})(칸 목록 정확히) · ("map", 표)(글자 키 · 값 표) · ("by", 칸, {값: 표})
# ("oneof", 표들)(칸 목록이 다른 객체 표 중 하나)

_LEAF = {
    "str": lambda v: isinstance(v, str),
    "date": lambda v: isinstance(v, str) and DATE.fullmatch(v) is not None,
    "int": whole,
    "float": real,
    "bool": lambda v: isinstance(v, bool),
    "none": lambda v: v is None,
}


def _fit(v: Any, spec: Any, path: str) -> list[str]:
    if isinstance(spec, str):
        return [] if _LEAF[spec](v) else [f"{path}: 형식({spec})"]
    kind = spec[0]
    if kind == "opt":
        return [] if v is None else _fit(v, spec[1], path)
    if kind == "enum":
        return [] if isinstance(v, str) and v in spec[1] else [f"{path}: 값"]
    if kind in ("list", "tuple"):
        n = spec[2] if kind == "list" else len(spec[1])
        if not isinstance(v, list) or (n is not None and len(v) != n):
            return [f"{path}: 목록 길이 · 형식"]
        for i, x in enumerate(v):
            got = _fit(x, spec[1] if kind == "list" else spec[1][i], f"{path}[{i}]")
            if got:
                return got
        return []
    if kind == "obj":
        if not isinstance(v, dict) or set(v) != set(spec[1]):
            return [f"{path}: 칸 목록"]
        for k, s in spec[1].items():
            got = _fit(v[k], s, f"{path}.{k}")
            if got:
                return got
        return []
    if kind == "map":
        if not isinstance(v, dict):
            return [f"{path}: 칸 목록"]
        for k, x in v.items():
            got = _fit(x, spec[1], f"{path}.{k}")
            if got:
                return got
        return []
    if kind == "by":
        tag = v.get(spec[1]) if isinstance(v, dict) else None
        if not isinstance(tag, str) or tag not in spec[2]:
            return [f"{path}.{spec[1]}: 상태"]
        return _fit(v, spec[2][tag], path)
    if kind == "oneof":
        hit = [s for s in spec[1] if isinstance(v, dict) and set(v) == set(s[1])]
        return _fit(v, hit[0], path) if hit else [f"{path}: 칸 목록"]
    raise ValueError(f"형식표 종류 모름: {kind}")


def fit(v: Any, spec: Any, path: str = "") -> list[str]:
    """형식표 대조 — 어긋난 첫 자리 문장(없으면 빈 목록). 어떤 값이 와도 예외를 내지 않는다."""
    try:
        return _fit(v, spec, path)
    except Exception as e:  # noqa: BLE001 — 형식표 자체 결함도 어긋남으로(멈추지 않음)
        return [f"{path}: 읽을 수 없음({type(e).__name__})"]


def _o(**kw: Any) -> tuple:
    return ("obj", kw)


_SU = {"code": "str", "entry": "str", "exit": ("opt", "str"), "why": ("opt", "str")}
SLOT = (
    "oneof",
    (
        ("obj", dict(_SU)),
        ("obj", {**_SU, "value": "str"}),
        ("obj", {**_SU, "entry_px": "float", "exit_px": "float"}),
        ("obj", {**_SU, "entry_px": "float", "exit_px": "float", "ref_date": "date"}),
    ),
)
_GAP = (
    "tuple",
    (
        ("enum", ("base", "vol")),
        "str",
        "date",
        ("enum", ("NO_ROW", "SEG_BREAK", "NO_CLOSE")),
    ),
)
_SLOTS = ("list", SLOT, N_PICK)
_PERF = {
    "status": "str",
    "same": "bool",
    "slots_base": _SLOTS,
    "slots_vol": _SLOTS,
    "ret_base": "float",
    "ret_vol": "float",
    "d": "float",
    "dd_base": "float",
    "dd_vol": "float",
    "g": "float",
    "cash_base": "int",
    "cash_vol": "int",
    "kodex": ("opt", "float"),
}
_NONE6 = dict.fromkeys(("ret_base", "ret_vol", "d", "dd_base", "dd_vol", "g"), "none")
PERF = (
    "by",
    "status",
    {
        "FEW": _o(status="str"),
        "INVALID": (
            "obj",
            {k: _PERF[k] for k in ("status", "same", "slots_base", "slots_vol")}
            | _NONE6,
        ),
        "OK": ("obj", _PERF),
        "RET_ONLY": (
            "obj",
            _PERF
            | {
                "dd_base": ("opt", "float"),
                "dd_vol": ("opt", "float"),
                "g": "none",
                "dd_gaps": ("list", _GAP, None),
            },
        ),
    },
)
_RANGE_ROW = (
    "obj",
    {
        "status": ("enum", ("OK", "FEW")),
        "changed": ("opt", "bool"),
        "turn_base": ("opt", "int"),
        "turn_vol": ("opt", "int"),
    }
    | dict.fromkeys(KEYS, PERF),
)
_ROW_HEAD = {"signal": "date", "sub": ("opt", "int"), "status": "str"}
ROW = (
    "by",
    "status",
    {
        "OK": (
            "obj",
            _ROW_HEAD | {"ranges": ("obj", dict.fromkeys(RANGES, _RANGE_ROW))},
        ),
        **{
            st: ("obj", _ROW_HEAD | {"ranges": ("obj", {})})
            for st in ("LAG_SHORT", "IMMATURE", "BOUNDARY")
        },
    },
)
# 주 기록(POC7-05 week_record · 실험식 없음 + 변동성 짝) · 기준 주 기록(실험식 하나)
_LAG = _o(date="date", n=("opt", "int"))
_LAGS = ("obj", dict.fromkeys(LAG_NAMES, _LAG))
_PICK_LAG = _o(
    rank="int",
    n="int",
    imp="float",
    change=_o(value=("opt", "float"), why=("opt", "str")),
)
PICK = _o(rank="int", ret="float", lags=("obj", dict.fromkeys(LAG_NAMES, _PICK_LAG)))
_PAIR_NONE = _o(
    base="str", rank="int", alt="none", swap="bool", why=("enum", ("NO_PAIR",))
)
_PAIR_FULL = _o(
    base="str",
    rank="int",
    alt="str",
    alt_rank="int",
    ret_base="float",
    ret_alt="float",
    gap="float",
    n_sched="int",
    n_price="int",
    n_common="int",
    enough="bool",
    sd_base=("opt", "float"),
    sd_alt=("opt", "float"),
    swap="bool",
    why=("enum", ("LOWER", "HIGHER", "EQUAL", "SHORT")),
)
_PAIR = ("oneof", (_PAIR_NONE, _PAIR_FULL))
_VOL = _o(pairs=("list", _PAIR, N_PICK), picks=("list", "str", N_PICK), changed="bool")
_RF = {
    "n_range": "int",
    "n_comp": "int",
    "missing": ("list", ("tuple", ("str", "str")), None),
}
_R_FEW = (
    "obj",
    _RF
    | {"status": ("enum", ("FEW",)), "base": ("list", "str", 0), "exp": ("obj", {})},
)
_R_OK = _RF | {
    "status": ("enum", ("OK",)),
    "base": ("list", "str", N_PICK),
    "picks": ("map", PICK),
    "order_base": ("list", "str", None),
}
_RANGE_OURS = (
    "by",
    "status",
    {"OK": ("obj", _R_OK | {"exp": ("obj", {}), "vol": _VOL}), "FEW": _R_FEW},
)
_SCORE = _o(items=("map", "float"), total="float")
_RANGE_REF = (
    "by",
    "status",
    {
        "OK": (
            "obj",
            _R_OK
            | {
                "exp": ("map", ("list", "str", N_PICK)),
                "order_exp": ("list", "str", None),
                "scores": ("map", _SCORE),
            },
        ),
        "FEW": _R_FEW,
    },
)
_WH = {
    "signal": "date",
    "span": "str",
    "sub": ("opt", "int"),
    "entry": "date",
    "exit": ("opt", "date"),
    "status": "str",
}
_WW = _WH | {"window": ("tuple", ("date", "date")), "n_pop": "int", "lags": _LAGS}
_WOK = _WW | {
    "n_positive": "int",
    "median_positive": ("opt", "float"),
    "overlap": "int",
    "high_has_negative": "bool",
}


def _week_spec(rng: Any) -> tuple:
    return (
        "by",
        "status",
        {
            "LAG_SHORT": ("obj", _WH | {"ranges": ("obj", {})}),
            "IMMATURE": ("obj", _WW | {"exit": "none", "ranges": ("obj", {})}),
            "BOUNDARY": ("obj", _WW | {"exit": "date", "ranges": ("obj", {})}),
            "OK": (
                "obj",
                _WOK | {"exit": "date", "ranges": ("obj", dict.fromkeys(RANGES, rng))},
            ),
        },
    )


WEEK, REF_WEEK = _week_spec(_RANGE_OURS), _week_spec(_RANGE_REF)
_RPF = {"status": "str", "ret_base": "none", "ret_exp": "none", "d": "none"}
_RPI = _RPF | {"same": "bool", "slots_base": _SLOTS, "slots_exp": _SLOTS}
REF_PERF = (
    "by",
    "status",
    {
        "FEW": ("obj", _RPF),
        "INVALID": ("obj", _RPI),
        "OK": (
            "obj",
            _RPI
            | {
                "ret_base": "float",
                "ret_exp": "float",
                "d": "float",
                "kodex": ("opt", "float"),
            },
        ),
    },
)
REF_KEYS = ("base", "alt", "cost40")
_REF_RANGE_ROW = (
    "obj",
    {"turn_base": ("opt", "int"), "turn_exp": ("opt", "int")}
    | dict.fromkeys(REF_KEYS, REF_PERF),
)
REF_ROW = (
    "by",
    "status",
    {
        "OK": (
            "obj",
            _ROW_HEAD | {"ranges": ("obj", dict.fromkeys(RANGES, _REF_RANGE_ROW))},
        ),
        **{
            st: ("obj", _ROW_HEAD | {"ranges": ("obj", {})})
            for st in ("LAG_SHORT", "IMMATURE", "BOUNDARY")
        },
    },
)
