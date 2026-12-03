"""POC7-09 기록 엄격 읽기(schema.py 형식표 · shapes.py 연결) — 검증자 r2 F2 갈래 전체.

실제 합성 실행 기록(우리 주 기록 · 성과 행 · POC7-05 계산으로 만든 기준 주 기록 · 성과 행)의 모든 칸 · 모든 깊이를
하나씩 지우거나 다른 형식으로 바꾸면 모두 어긋남이어야 하고, 어떤 값이 와도 예외로 끝나지 않아야 한다.
"""

from __future__ import annotations

import json

import pytest

from app.candidate_volatility import crosscheck as CC
from app.candidate_volatility import records as RR
from app.candidate_volatility import shapes as SH
from app.entry_timing.protocol import dumps
from tests.test_poc7_09_crosscheck import (
    _cmp,
    _our_rows,
    _our_weeks,
    _setup,
    build_ref_flow,
)
from tests.test_poc7_09_flow import _at, _relock


@pytest.fixture(scope="module")
def flow(tmp_path_factory):
    return build_ref_flow(tmp_path_factory.mktemp("p709sh").resolve())


def _clone(x):
    return json.loads(json.dumps(x))


def _walk(obj, path=()):
    """모든 자리(사전 칸 · 목록 원소) — 값에서 직접 만든 목록(코드 상수를 따르지 않음)."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield path + (k,), v
            yield from _walk(v, path + (k,))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield path + (i,), v
            yield from _walk(v, path + (i,))


def _set(obj, path, value=..., drop=False):
    out = _clone(obj)
    cur = out
    for p in path[:-1]:
        cur = cur[p]
    if drop:
        del cur[path[-1]]
    else:
        cur[path[-1]] = value
    return out


def _other(v):
    """다른 형식의 값(참거짓 ↔ 정수 ↔ 소수 ↔ 글자 ↔ 빈 값 ↔ 목록 ↔ 객체)."""
    if isinstance(v, bool):
        return 1
    if isinstance(v, int):
        return True
    if isinstance(v, float):
        return int(v) if v == int(v) else str(v)
    if isinstance(v, str):
        return [v]
    if v is None:
        return True
    if isinstance(v, list):
        return {}
    return []


def _samples(flow):
    """상태마다 하나씩 — 우리 주(OK · 비 OK) · 우리 행(성과 넷) · 기준 주 · 기준 행."""
    weeks, rows = _our_weeks(flow), _our_rows(flow)
    out = {}
    for w in weeks:
        out.setdefault(("week", w["status"]), w)
    for xs in rows.values():
        for x in xs:
            for g in x["ranges"].values():
                for k in ("base", "alt", "cost0", "cost40"):
                    out.setdefault(("row", g[k]["status"]), x)
    out[("ref_week", "OK")] = next(w for w in flow["ref_weeks"] if w["status"] == "OK")
    out[("ref_row", "OK")] = next(
        x
        for x in flow["ref_rows"]
        if x["status"] == "OK" and x["ranges"]["small"]["base"]["status"] == "OK"
    )
    return out


def _check(kind, x, spans):
    if kind == "week":
        return SH.week_shape(x, spans)
    if kind == "row":
        return SH.row_shape(x)
    if kind == "ref_week":
        return SH.ref_week_shape(x, spans)
    return SH.ref_row_shape(x)


def _data_dependent(path):
    """저장 기록만으로는 알 수 없는 원소 — 같은 쪽 빈칸 사유가 둘 이상일 때 하나를 지운 판(시세 몫)."""
    return "dd_gaps" in path and isinstance(path[-1], int)


def test_samples_cover_every_state(flow):
    got = set(_samples(flow))
    for want in (("week", "OK"), ("week", "LAG_SHORT"), ("week", "BOUNDARY")):
        assert want in got
    for st in ("OK", "RET_ONLY", "INVALID", "FEW"):
        assert ("row", st) in got
    for (kind, _), x in _samples(flow).items():
        assert _check(kind, x, flow["cfg"].spans) == [], (
            kind,
            _check(kind, x, flow["cfg"].spans),
        )


def test_every_field_deleted_at_every_depth_is_caught(flow):
    n = 0
    for (kind, st), x in _samples(flow).items():
        for path, _ in _walk(x):
            if _data_dependent(path):
                continue
            got = _check(kind, _set(x, path, drop=True), flow["cfg"].spans)
            assert got, (kind, st, path)
            # 형식 문제는 형식표 · 연결 검사가 이름 붙여 잡는다(예외 방어막에 기대지 않음 · 재검 T2)
            assert not any("연결 검사 중 오류" in m for m in got), (kind, st, path, got)
            n += 1
    assert n > 1500


def test_every_field_with_another_type_is_caught(flow):
    """참거짓 ↔ 정수(검증자 r2 순위 true) · 정수 ↔ 소수 · 글자 ↔ 목록 · 빈 값 ↔ 참거짓 · 목록 ↔ 객체."""
    n = 0
    for (kind, st), x in _samples(flow).items():
        for path, v in _walk(x):
            got = _check(kind, _set(x, path, _other(v)), flow["cfg"].spans)
            assert got, (kind, st, path, v)
            assert not any("연결 검사 중 오류" in m for m in got), (kind, st, path, got)
            n += 1
    assert n > 1500


@pytest.mark.parametrize("bad", [[1], {"a": 1}, True, None, 1.5, "OKAY"])
def test_odd_status_value_never_raises(flow, bad):
    """상태값이 배열 · 객체 등이어도 예외 없이 그 주의 어긋남(검증자 r2 행 단위 오류 기록)."""
    weeks, rows = _our_weeks(flow), _our_rows(flow)
    weeks[3]["status"] = bad
    rows["confirm"][2]["ranges"]["high"]["base"]["status"] = bad
    n, mism, _ = _cmp(flow, rows=rows, weeks=weeks)
    assert n > 1000  # 다른 주 · 행 대조는 계속됨
    assert any("POC7-09 쪽 주 기록 4번째" in m for m in mism), mism[:3]
    assert any(
        rows["confirm"][2]["signal"] in m and "성과 행 모양이 다름" in m for m in mism
    ), mism[:3]


def test_week_duplicate_or_order_is_mismatch(flow):
    weeks = _our_weeks(flow)
    i = next(i for i, w in enumerate(weeks) if w["status"] == "BOUNDARY")
    dup = list(weeks)
    dup.insert(i + 1, weeks[i])
    _, bad, _ = _cmp(flow, weeks=dup)
    assert any("주 기록 순서 · 겹침" in m for m in bad), bad[:3]
    swap = list(weeks)
    swap[1], swap[2] = swap[2], swap[1]
    _, bad, _ = _cmp(flow, weeks=swap)
    assert any("주 기록 순서 · 겹침" in m for m in bad), bad[:3]


def _reweek(cfg, edit) -> None:
    """주 기록을 고치고 잠금의 주 기록 해시 · 실행의 잠금 해시를 다시 맞춤(검증자 r2 재현 방식)."""
    lid = RR.latest_lock(RR.DiskFS(cfg.root))[0]
    p = cfg.root / "locks" / lid / "weeks.json"
    obj = json.loads(p.read_bytes())
    edit(obj)
    p.write_bytes(dumps(obj))
    _relock(cfg, lambda o: o.__setitem__("weeks_sha256", RR.sha(p.read_bytes())))


def _rank_true(ws):
    w = next(w for w in ws if w["span"] == "confirm" and w["status"] == "OK")
    w["ranges"]["high"]["vol"]["pairs"][0]["rank"] = True


def _lag_gone(ws):
    w = next(w for w in ws if w["span"] == "explore" and w["status"] == "OK")
    del w["lags"]["4"]


def _boundary_twice(ws):
    i = next(i for i, w in enumerate(ws) if w["status"] == "BOUNDARY")
    ws.insert(i + 1, _clone(ws[i]))


@pytest.mark.parametrize("edit", [_rank_true, _lag_gone, _boundary_twice])
def test_verifier_r2_cases_on_disk(flow, monkeypatch, edit):
    """검증자 r2 재현 그대로(디스크 사본 · 해시 맞춤) → check MISMATCH."""
    cfg = _setup(flow, monkeypatch, f"r2_{edit.__name__}")
    _reweek(cfg, edit)
    rec = CC.check(cfg, _at(52))
    assert rec["status"] == "MISMATCH", rec["mismatches"][:3]


def _ok_week(flow, span="confirm"):
    return _clone(
        next(w for w in _our_weeks(flow) if w["span"] == span and w["status"] == "OK")
    )


def _w_window(w):
    w["window"][1] = w["window"][0]


def _w_lags(w):
    w["lags"]["1"]["date"], w["lags"]["4"]["date"] = (
        w["lags"]["4"]["date"],
        w["lags"]["1"]["date"],
    )


def _w_entry(w):
    w["entry"] = w["signal"]


def _w_exit(w):
    w["exit"] = w["entry"]


def _w_sub(w):
    w["sub"] = 0  # 탐색 구간에 하위 기간


def _w_span(w):
    w["span"] = "after"


def _w_order_dup(w):
    w["ranges"]["high"]["order_base"][-1] = w["ranges"]["high"]["order_base"][0]


def _w_miss_count(w):
    w["ranges"]["small"]["n_range"] += 1


def _w_pick_ret(w):
    g = next(
        g for g in w["ranges"].values() if any(p["alt"] for p in g["vol"]["pairs"])
    )
    p = next(p for p in g["vol"]["pairs"] if p["alt"])
    g["picks"][p["base"]]["ret"] += 1e-9


def _w_alt_in_base(w):
    g = next(
        g for g in w["ranges"].values() if any(p["alt"] for p in g["vol"]["pairs"])
    )
    p = next(p for p in g["vol"]["pairs"] if p["alt"])
    p["alt"] = g["base"][2] if p["base"] != g["base"][2] else g["base"][0]


@pytest.mark.parametrize(
    "edit, span, want",
    [
        (_w_window, "confirm", "창 · 시차"),
        (_w_lags, "confirm", "창 · 시차"),
        (_w_entry, "confirm", "편입 · 청산"),
        (_w_exit, "confirm", "편입 · 청산"),
        (_w_sub, "explore", "구간 · 하위 기간"),
        (_w_span, "confirm", "구간 · 하위 기간"),
        (_w_order_dup, "confirm", "순위 앞부분"),
        (_w_miss_count, "confirm", "빠진 후보 수"),
        (_w_pick_ret, "confirm", "기존 수익"),
        (_w_alt_in_base, "confirm", "짝 차이 · 순위"),
    ],
)
def test_week_value_links(flow, edit, span, want):
    """같은 형식의 값만 바꿔도 주 기록 안 연결이 어긋나면 모양 다름(연결 검사 하나하나)."""
    w = _ok_week(flow, span)
    assert SH.week_shape(w, flow["cfg"].spans) == []
    edit(w)
    got = SH.week_shape(w, flow["cfg"].spans)
    assert any(want in m for m in got), got


def _r_order_exp(w):
    g = w["ranges"]["high"]
    g["order_exp"][0], g["order_exp"][1] = g["order_exp"][1], g["order_exp"][0]


def _r_scores(w):
    g = w["ranges"]["high"]
    g["scores"]["ZZZZZZ"] = next(iter(g["scores"].values()))


def _r_items(w):
    v = next(iter(w["ranges"]["high"]["scores"].values()))
    v["items"]["rank_up_2"] = v["items"].pop("rank_up_4")


@pytest.mark.parametrize("edit", [_r_order_exp, _r_scores, _r_items])
def test_reference_week_value_links(flow, edit):
    w = _clone(next(w for w in flow["ref_weeks"] if w["status"] == "OK"))
    assert SH.ref_week_shape(w, flow["cfg"].spans) == []
    edit(w)
    got = SH.ref_week_shape(w, flow["cfg"].spans)
    assert any("기준 실험식 후보 · 순위 · 점수" in m for m in got), got
