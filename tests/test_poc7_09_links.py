"""POC7-09 AC1 목록 · 기록 안 연결 — 검증자 r2 F2 뒤 제출 전 반박 검토(A-1 ~ A-5 · B1 ~ B6 · C1 ~ C4) 재현 시험.

모든 위조는 저장 기록만으로 알 수 있는 모순이다. 시세가 있어야 정해지는 같은 형식의 값은 독립 검산 몫이라 넣지 않는다.
"""

from __future__ import annotations

import json

import pytest

from app.candidate_volatility import crosscheck as CC
from app.candidate_volatility import shapes as SH
from tests.test_poc7_09_crosscheck import (
    _cmp,
    _our_rows,
    _our_weeks,
    _setup,
    build_ref_flow,
)
from tests.test_poc7_09_flow import _at, _json, _rewrite
from tests.test_poc7_09_shapes import _reweek, _walk


@pytest.fixture(scope="module")
def flow(tmp_path_factory):
    return build_ref_flow(tmp_path_factory.mktemp("p709ln").resolve())


def _clone(x):
    return json.loads(json.dumps(x))


def _has(bad, *words):
    return any(all(w in m for w in words) for m in bad)


# ── A-1 · A-3 · 탐색 구간 목록(빠짐 · 더함 · 상태 바꿈) ─────────────────────────


def _drop_explore(o):
    o[:] = [w for w in o if w["span"] != "explore"]


def _drop_first(o):
    del o[0]


def _flip_boundary(o):
    i = [k for k, w in enumerate(o) if w["span"] == "explore" and w["status"] == "OK"][
        3
    ]
    w = o[i]
    for k in ("n_positive", "median_positive", "overlap", "high_has_negative"):
        del w[k]
    w.update(status="BOUNDARY", ranges={})


@pytest.mark.parametrize(
    "wk, rows",
    [
        (_drop_explore, lambda r: r.__setitem__("explore", [])),
        (_drop_first, lambda r: r["explore"].pop(0)),
    ],
)
def test_explore_weeks_dropped_on_disk_is_mismatch(flow, monkeypatch, wk, rows):
    """검토 A-1 — 두 파일에서 탐색 주를 함께 지워도 분모 다시 세기가 잡는다."""
    cfg = _setup(flow, monkeypatch, f"a1_{wk.__name__}")
    _reweek(cfg, wk)
    _rewrite(cfg, "rows.json", _json(rows))
    rec = CC.check(cfg, _at(53))
    assert rec["status"] == "MISMATCH"
    assert "분모 · 짝 수를 주 기록으로 다시 센 값이 잠금과 다름" in rec["mismatches"]


def test_status_flip_in_the_middle_breaks_sequence(flow):
    """검토 A-3 — 탐색 중간 OK 주를 경계 주로 바꾸면 목록 규칙이 잡는다."""
    weeks = _our_weeks(flow)
    _flip_boundary(weeks)
    _, bad, _ = _cmp(flow, weeks=weeks)
    assert _has(bad, "주 기록 목록 규칙"), bad[:3]


def test_middle_week_removed_breaks_lag_chain(flow):
    weeks = _our_weeks(flow)
    i = [
        k for k, w in enumerate(weeks) if w["span"] == "explore" and w["status"] == "OK"
    ][4]
    sig = weeks.pop(i)["signal"]
    rows = _our_rows(flow)
    rows["explore"] = [x for x in rows["explore"] if x["signal"] != sig]
    _, bad, _ = _cmp(flow, weeks=weeks, rows=rows)
    assert _has(bad, "시차 날짜가 목록 앞 신호와 다름"), bad[:3]


def _ok_range_week(flow, span="explore"):
    return _clone(
        next(
            w
            for w in _our_weeks(flow)
            if w["span"] == span
            and w["status"] == "OK"
            and any(g["status"] == "OK" for g in w["ranges"].values())
        )
    )


# ── A-2 · B6 · 상태별 빈 값 ──────────────────────────────────────────────────


@pytest.mark.parametrize(
    "path, want",
    [
        (("exit",), "주.exit: 형식(date)"),
        (("entry",), "주.entry: 형식(date)"),
        (("median_positive",), "중앙값"),
        (("lags", "4", "n"), "시차 수"),
    ],
)
def test_ok_week_null_where_writer_never_writes_null(flow, path, want):
    w = _ok_range_week(flow)
    cur = w
    for p in path[:-1]:
        cur = cur[p]
    cur[path[-1]] = None
    got = SH.week_shape(w, flow["cfg"].spans)
    assert any(want in m for m in got), got


def test_change_value_and_why_exactly_one(flow):
    w = _ok_range_week(flow)
    g = next(g for g in w["ranges"].values() if g["status"] == "OK")
    ch = next(iter(g["picks"].values()))["lags"]["1"]["change"]
    ch["value"] = None  # 값 · 사유 둘 다 없음
    assert SH.week_shape(w, flow["cfg"].spans)
    ch["why"] = "가격 행 없음"  # 사유만 = 정상 꼴
    assert SH.week_shape(w, flow["cfg"].spans) == []
    ch["why"] = "모르는 사유"
    assert SH.week_shape(w, flow["cfg"].spans)
    ch["value"], ch["why"] = 0.1, "가격 행 없음"  # 둘 다 있음
    assert SH.week_shape(w, flow["cfg"].spans)


def test_confirm_week_sub_must_match_setting(flow):
    weeks = _our_weeks(flow)
    w = next(w for w in weeks if w["span"] == "confirm" and w["status"] == "OK")
    w["sub"] = None
    _, bad, _ = _cmp(flow, weeks=weeks)
    assert _has(bad, w["signal"], "하위 기간이 설정과 다름"), bad[:3]


# ── A-4 · B1 · C1 · 행 상태만 다를 때 예외 없이 그 주 ───────────────────────────


@pytest.mark.parametrize("span", ["confirm", "explore"])
@pytest.mark.parametrize("st", ["LAG_SHORT", "IMMATURE", "BOUNDARY"])
def test_row_status_differs_from_week_is_per_week(flow, span, st):
    rows = _our_rows(flow)
    x = next(x for x in rows[span] if x["status"] == "OK")
    x.update(status=st, ranges={})
    rows["confirm"][-1]["ranges"]["high"][
        "turn_base"
    ] = 3  # 다른 주 어긋남도 함께 남는지
    n, bad, _ = _cmp(flow, rows=rows)
    assert n > 1000
    assert _has(bad, x["signal"], "성과 행 상태 · 기간이 주 기록과 다름"), bad[:3]
    assert _has(bad, rows["confirm"][-1]["signal"], "교체"), bad[:5]
    # 상태가 다른 행은 교체 대조에 넣지 않음(예외 방어에 기대지 않음 · 재검 U12)
    assert not _has(bad, "교체 수를 대조할 수 없음"), bad[:5]


# ── A-5 · 짝 연결 ───────────────────────────────────────────────────────────


def _pair_week(flow):
    weeks = _our_weeks(flow)
    for w in weeks:
        if w["status"] != "OK":
            continue
        for r, g in w["ranges"].items():
            if g["status"] == "OK" and any(p["alt"] for p in g["vol"]["pairs"]):
                return w, g, next(p for p in g["vol"]["pairs"] if p["alt"])
    raise AssertionError


@pytest.mark.parametrize(
    "edit, want",
    [
        (lambda g, p: p.__setitem__("alt_rank", 65), "짝 차이 · 순위 · 날짜 수"),
        (
            lambda g, p: p.__setitem__("alt_rank", p["alt_rank"] + 1),
            "짝 차이 · 순위 · 날짜 수",
        ),
        (lambda g, p: p.__setitem__("alt", "ZZZZZZ"), "짝 차이 · 순위 · 날짜 수"),
    ],
)
def test_pair_links_to_order(flow, edit, want):
    w, g, p = _pair_week(flow)
    edit(g, p)
    got = SH.week_shape(w, flow["cfg"].spans)
    assert any(want in m for m in got), got


def test_pairs_share_one_scheduled_day_count(flow):
    w, g, p = _pair_week(flow)
    p["n_sched"] += 1
    p["n_price"] = min(p["n_price"], p["n_sched"])
    got = SH.week_shape(w, flow["cfg"].spans)
    assert got, got


# ── B2 · B3 · B5 · 성과 칸 사본 · 키 사이 · 하락폭 ────────────────────────────────


def _entry(flow, pred):
    rows = _our_rows(flow)
    for x in rows["confirm"] + rows["explore"]:
        for r, g in x["ranges"].items():
            if pred(g["base"]):
                return rows, x, g
    raise AssertionError


def test_same_basket_vol_copy_changed(flow):
    rows, x, g = _entry(flow, lambda e: e["status"] == "OK" and e["same"])
    e = g["base"]
    e["slots_vol"][0]["exit_px"] *= 1.2
    e["ret_vol"] = SH.own_ret(e["slots_vol"], 0.002)
    assert SH.row_shape(x)


def test_shared_code_copy_changed(flow):
    def shared(e):
        return (
            e["status"] == "OK"
            and not e["same"]
            and {s["code"] for s in e["slots_base"]}
            & {s["code"] for s in e["slots_vol"]}
            and all("entry_px" in s for s in e["slots_vol"])
        )

    rows, x, g = _entry(flow, shared)
    e = g["base"]
    code = (
        {s["code"] for s in e["slots_base"]} & {s["code"] for s in e["slots_vol"]}
    ).pop()
    sl = next(s for s in e["slots_vol"] if s["code"] == code)
    sl["entry_px"] *= 0.9
    e["ret_vol"] = SH.own_ret(e["slots_vol"], 0.002)
    e["d"] = e["ret_vol"] - e["ret_base"]
    assert any("같은 종목 자리 사본이 다름" in m for m in SH.row_shape(x))


def test_cost_keys_must_agree(flow):
    rows, x, g = _entry(
        flow,
        lambda e: e["status"] == "OK" and all("entry_px" in s for s in e["slots_base"]),
    )
    e = g["cost0"]
    for side in ("slots_base", "slots_vol"):
        for s in e[side]:
            if "entry_px" in s:
                s["entry_px"] *= 0.5
    e["ret_base"] = SH.own_ret(e["slots_base"], 0.0)
    e["ret_vol"] = SH.own_ret(e["slots_vol"], 0.0)
    e["d"] = 0.0 if e["same"] else e["ret_vol"] - e["ret_base"]
    assert any("비용만 다른 결측 처리" in m for m in SH.row_shape(x))


def test_drawdown_not_below_loss(flow):
    rows, x, g = _entry(
        flow, lambda e: e["status"] == "OK" and e["ret_base"] < -0.001 and not e["same"]
    )
    e = g["base"]
    e["dd_base"] = 0.0
    e["g"] = e["dd_base"] - e["dd_vol"]
    assert any("하락폭이 수익과 맞지 않음" in m for m in SH.row_shape(x))


# ── B4 · 참고 평가액 날짜 ───────────────────────────────────────────────────


def test_reference_date_outside_holding(flow):
    rows = _our_rows(flow)
    for x in rows["confirm"] + rows["explore"]:
        for r, g in x["ranges"].items():
            e = g["alt"]
            refs = [
                s
                for sd in ("slots_base", "slots_vol")
                for s in e.get(sd, [])
                if "ref_date" in s
            ]
            if refs:
                for s in e["slots_base"] + e["slots_vol"]:  # 같은 종목 사본 모두
                    if s["code"] == refs[0]["code"]:
                        s["ref_date"] = "1999-01-04"
                _, bad, _ = _cmp(flow, rows=rows)
                assert _has(bad, x["signal"], "참고 평가액 날짜"), bad[:3]
                return
    pytest.skip("합성 자료에 참고 평가액 자리가 없음")


# ── C2 ~ C4 · 기준 쪽 ───────────────────────────────────────────────────────


def test_reference_turn_exp_recount(flow):
    ref_x = _clone(flow["ref_rows"])
    x = next(
        x for x in ref_x if x["ranges"].get("small", {}).get("turn_exp") is not None
    )
    x["ranges"]["small"]["turn_exp"] = -1
    _, bad, _ = _cmp(flow, ref_rows=ref_x)
    assert _has(bad, x["signal"], "기준 교체"), bad[:3]


def test_reference_slot_codes_link_to_reference_week(flow):
    ref_x = _clone(flow["ref_rows"])
    x = next(
        x
        for x in ref_x
        if x["status"] == "OK" and x["ranges"]["small"]["base"]["status"] == "OK"
    )
    per = x["ranges"]["small"]
    base_codes = {s["code"] for s in per["base"]["slots_base"]}
    code = next(
        s["code"] for s in per["base"]["slots_exp"] if s["code"] not in base_codes
    )
    for k in ("base", "alt", "cost40"):
        for s in per[k]["slots_exp"]:
            if s["code"] == code:
                s["code"] = "ZZZZZZ"
    _, bad, _ = _cmp(flow, ref_rows=ref_x)
    assert _has(bad, x["signal"], "기준 자리 종목"), bad[:3]


@pytest.mark.parametrize(
    "edit",
    [
        lambda d, v: d["lags"]["1"].__setitem__("n", 0),
        lambda d, v: d["lags"]["1"].__setitem__("imp", 0.5),
        lambda d, v: d["lags"]["1"].__setitem__("change", {"value": None, "why": None}),
        lambda d, v: v.__setitem__("total", -0.5),
    ],
)
def test_reference_picks_and_scores_links(flow, edit):
    w = _clone(next(w for w in flow["ref_weeks"] if w["status"] == "OK"))
    g = w["ranges"]["high"]
    exp_only = next(c for c in next(iter(g["exp"].values())) if c not in g["base"])
    edit(g["picks"][exp_only], g["scores"][exp_only])
    assert SH.ref_week_shape(w, flow["cfg"].spans)


def test_reference_order_exp_follows_total(flow):
    w = _clone(next(w for w in flow["ref_weeks"] if w["status"] == "OK"))
    oe = w["ranges"]["high"]["order_exp"]
    sc = w["ranges"]["high"]["scores"]
    i = next(
        i for i in range(3, len(oe) - 1) if sc[oe[i]]["total"] > sc[oe[i + 1]]["total"]
    )
    oe[i], oe[i + 1] = oe[i + 1], oe[i]
    assert SH.ref_week_shape(w, flow["cfg"].spans)


# ── 모든 칸을 빈 값으로 — AC1 대조 전체에 넣어 어딘가에서 잡혀야 함(상태 넷 · 우리 · 기준) ────────────

NULL_OK = {
    "kodex"
}  # KODEX 200 체결 불가 주는 그 열만 비움(쓰는 쪽이 같은 상태에서 정상으로 씀)


def _places(flow):
    """상태마다 하나씩 — (종류, 상태) → (목록 이름, 위치)."""
    out = {}
    for i, w in enumerate(_our_weeks(flow)):
        out.setdefault(("week", w["status"]), ("weeks", i))
    for sp, xs in _our_rows(flow).items():
        for i, x in enumerate(xs):
            for g in x["ranges"].values():
                for k in ("base", "alt", "cost0", "cost40"):
                    out.setdefault(("row", g[k]["status"]), (sp, i))
    for i, w in enumerate(flow["ref_weeks"]):
        out.setdefault(("ref_week", w["status"]), ("ref_weeks", i))
    for i, x in enumerate(flow["ref_rows"]):
        if x["ranges"]["small"]["base"]["status"] == "OK":
            out.setdefault(("ref_row", "OK"), ("ref_rows", i))
    return out


def test_every_non_null_field_set_to_null_is_caught_by_ac1(flow):
    weeks0, rows0 = _our_weeks(flow), _our_rows(flow)
    n = 0
    for (kind, st), (where, i) in _places(flow).items():
        base = {
            "weeks": weeks0,
            "ref_weeks": flow["ref_weeks"],
            "ref_rows": flow["ref_rows"],
        }.get(where) or rows0[where]
        for path, v in _walk(base[i]):
            if v is None or (isinstance(path[-1], str) and path[-1] in NULL_OK):
                continue
            weeks, rows = _clone(weeks0), _clone(rows0)
            ref_w, ref_x = _clone(flow["ref_weeks"]), _clone(flow["ref_rows"])
            tgt = {"weeks": weeks, "ref_weeks": ref_w, "ref_rows": ref_x}.get(where)
            cur = (tgt if tgt is not None else rows[where])[i]
            for p in path[:-1]:
                cur = cur[p]
            cur[path[-1]] = None
            _, bad, _ = CC.compare_ref(
                weeks, rows, ref_w, ref_x, flow["cfg"].spans, flow["cfg"].subs
            )
            assert bad, (kind, st, path)
            n += 1
    assert n > 1500


def test_same_basket_order_differs_is_caught_by_row_shape(flow):
    """같은 묶음이면 두 쪽 자리 순서까지 같음 — 네 결측 처리 모두 바꿔도 행 모양 검사가 잡음(재검 U6)."""
    rows, x, g = _entry(flow, lambda e: e["status"] == "OK" and e["same"])
    for k in ("base", "alt", "cost0", "cost40"):
        g[k]["slots_vol"].reverse()
    assert any("같은 묶음인데 두 쪽 자리가 다름" in m for m in SH.row_shape(x))
