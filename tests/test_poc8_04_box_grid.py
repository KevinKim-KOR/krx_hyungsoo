"""POC8-04 박스권 사팔 · 일봉 비교 — 합성 손계산 · 계산 = 독립 검산 · 손익 전 대조 · 실행 1회 · 검산 기록."""

from __future__ import annotations

import contextlib
import json
from fractions import Fraction as Fr
from pathlib import Path

import pytest

from app.box_grid import compare as CP
from app.box_grid import verify as VF
from app.ml_evidence import store
from app.regime_compare import fx_verify as FV
from scripts import run_box_grid as CLI
from tests._poc7_17_support import ROWS as P717

FLAT = [(f"2025-01-{d:02d}", 10100, 10100, 10100, 10100) for d in range(6, 16)]
SEALED = {"file_sha256": VF.SEALED_FILE, "content_sha256": VF.SEALED_CONTENT}
SEALED.update(member_dates=3, first_date="2025-01-02", last_date="2025-12-30")
HELD = [{"j": "2025-07-04", "ex": ["2025-07-10"]}]


def wk(j, base, bars, trend=(True, True), overlap=()):
    """같은 자료로 계산 쪽 Week · 검산 쪽 dict 를 함께 만든다."""
    days = tuple(tuple(b) for b in bars)
    kospi = {"j": [j, 100, 6000], "d5": [days[4][0], 100, 6000]}
    per = "pre2024" if j < CP.SPLIT else "post2024"
    cw = CP.Week(j, per, base, days, tuple(trend), kospi, tuple(map(tuple, overlap)))
    return cw, CLI.week_dict(cw)


def walk(seed, base, month):
    """결정적 합성 일봉(5원 단위 · 2% 선을 자주 지나도록 100 ~ 400원 움직임)."""
    x, p, out = seed, base, []
    for i in range(10):
        x = (x * 1103515245 + 12345) % 2**31
        o = p + ((x >> 8) % 9 - 4) * 100
        c = o + ((x >> 12) % 9 - 4) * 100
        h, lo = max(o, c) + ((x >> 4) % 4) * 50, min(o, c) - ((x >> 6) % 4) * 50
        out.append((f"{month}-{i + 3:02d}", o, h, lo, c))
        p = c
    return out


def deep(month):
    """1일째 저가 = 1차 매수선(가격 도달) · 2일째 시가가 10차 아래 → 10단계 시가 매수 → 회복."""
    b = [
        (f"{month}-03", 10000, 10000, 9800, 9950),
        (f"{month}-04", 7800, 8100, 7700, 8000),
    ]
    b += [(f"{month}-{d:02d}", 8000, 8400, 7950, 8300) for d in range(5, 9)]
    b += [(f"{month}-{d:02d}", 9000, 10500, 8900, 10400) for d in range(9, 13)]
    return b


def q1_week():
    """호가 밖 고가: 1일째 = 순서 미확인 표시만 달라짐 · 3일째 = 모의 매도 체결이 달라짐."""
    b = [
        ("2025-03-03", 10000, 10002, 9750, 9900),
        ("2025-03-04", 9900, 9950, 9850, 9900),
    ]
    b += [("2025-03-05", 9900, 10003, 9850, 9950)]
    b += [(f"2025-03-{d:02d}", 9950, 9990, 9900, 9950) for d in range(6, 13)]
    return b


def build_weeks():
    ws = [wk("2023-02-03", 10000, walk(7, 10000, "2023-02"), (True, False))]
    ws += [wk("2023-05-05", 10000, walk(11, 10000, "2023-05"), (False, True))]
    ws += [wk("2024-02-02", 10000, deep("2024-02"), (False, False))]
    ws += [wk("2024-12-27", 10000, q1_week(), (True, True), [("2025-01-03", 7)])]
    ws += [wk("2025-01-03", 10100, FLAT, overlap=[("2024-12-27", 7)])]
    ws += [wk("2025-06-05", 10000, walk(29, 10000, "2025-06"))]
    return [c for c, _ in ws], [v for _, v in ws]


CW, VW = build_weeks()


@pytest.fixture(scope="module")
def both():
    return CP.compute(CW, HELD), VF.recompute(VW, HELD)


# ── 손계산 ────────────────────────────────────────────────────────────────────────


def test_hold_by_hand_and_drawdown_without_virtual_sell_cost():
    r = CP.simple(FLAT, CP.acts("hold", True, True))
    # 988주 = 10^10 // (10100 × 1002) · 비용 9,998,757.6 · 종료 = 1,242.4 + 988 × 10,079.8
    assert r["days"][0]["trades"] == [["buy", 10100, 988, "9998757.600", None]]
    assert (r["end"], r["pnl"], r["realized"]) == ("9960084.800", "-39915.200", "0.000")
    assert (r["remaining"], r["trades"]) == ("-39915.200", 1)
    assert Fr(r["mdd"]) == Fr(
        "-0.00399152"
    )  # 중간 평가는 매도 비용을 빼지 않음 · D10 만 뺌
    assert r == VF.simple([list(b) for b in FLAT], VF.plan_acts("hold", True, True))


def test_grid_by_hand_intraday_buy_with_unknown_sell():
    bars = [("2025-04-01", 10000, 10050, 9750, 9900)]
    bars += [(f"2025-04-{d:02d}", 9900, 9900, 9900, 9900) for d in range(2, 11)]
    g = CP.grid(10000, bars)
    assert g["plan"][0] == [1, 9800, 10000, 101, "991779.600"]
    assert g["days"][0]["fills"] == [
        ["buy", 1, "pre_open", "intraday", 9800, 9800, 101, "991779.600", None]
    ]
    assert g["days"][0]["notes"] == [["unknown_order", 1, "sell", 10000, "intraday"]]
    assert (g["end"], g["pnl"], g["remaining"]) == (
        "10006120.600",
        "6120.600",
        "6120.600",
    )
    assert (g["unknown"], g["trades"], g["group"], g["max_held"]) == (
        1,
        1,
        "buy_only",
        1,
    )
    assert g["min_cash"] == ["9008220.400", "2025-04-01"] and g["zero_days"] == []
    assert Fr(g["mdd"]) == Fr("-1999.8") / Fr("10008120.4")
    assert g == VF.grid(10000, [list(b) for b in bars])


def test_trend_four_patterns_and_wait():
    want = {(True, True): {0: "buy"}, (True, False): {0: "buy", 5: "sell"}}
    want.update({(False, True): {5: "buy"}, (False, False): {}})
    for (s0, s1), acts in want.items():
        assert CP.acts("trend", s0, s1) == VF.plan_acts("trend", s0, s1) == acts
    assert (
        CP.acts("wait", False, False) == VF.plan_acts("wait", True, True) == {5: "buy"}
    )
    r = CP.simple(FLAT, {})
    assert (r["pnl"], r["trades"], r["mdd"]) == ("0.000", 0, "0")  # 거래 없음


def test_drawdown_d10_uses_net_end_only():
    rise = FLAT[:9] + [("2025-01-15", 10300, 10300, 10300, 10300)]
    r = CP.simple(rise, {0: "buy"})
    assert Fr(r["mdd"]) == Fr("-0.00199576")  # 10일째 종가 평가는 낙폭 줄에 없음
    bars = [("2025-04-01", 10000, 10050, 9750, 9900)]
    bars += [(f"2025-04-{d:02d}", 9900, 9900, 9900, 9900) for d in range(2, 10)]
    bars += [("2025-04-10", 9900, 9990, 9900, 9990)]
    g = CP.grid(10000, bars)
    assert (g["end"], g["mdd"]) == ("10015192.420", "0")  # 순종료액만 · 새 최고 아님
    assert r == VF.simple([list(b) for b in rise], {0: "buy"})
    assert g == VF.grid(10000, [list(b) for b in bars])


def test_open_fill_then_after_open_opposite_once_then_unknown():
    bars = [
        ("2025-05-01", 9750, 10050, 9750, 9900),
        ("2025-05-02", 9750, 10050, 9800, 9900),
    ]
    bars += [(f"2025-05-{d:02d}", 9900, 9900, 9900, 9900) for d in range(5, 13)]
    g = CP.grid(10000, bars)
    d1, d2 = g["days"][0], g["days"][1]
    sides = [(f[0], f[2], f[3], f[5]) for f in d1["fills"]]
    assert sides == [
        ("buy", "pre_open", "open", 9750),
        ("sell", "after_open_fill", "intraday", 10000),
    ]
    assert d1["notes"] == [["unknown_order", 1, "buy", 9800, "intraday"]]
    assert [f[0] for f in d2["fills"]] == ["buy", "sell"] and d2["notes"] == []
    assert g["unknown"] == 1 and g["group"] == "sold" and g["trades"] == 4
    assert g == VF.grid(10000, [list(b) for b in bars])


def test_ac2_example_matches_poc7_17_fixture():
    assert [CLI.AC2["base_dt"][:4], CLI.AC2["base"]] == ["2026", P717[-2][4]]
    assert tuple(CLI.AC2["bar"]) == P717[-1] and P717[-2][0] == "2026-12-03"
    for fn in (CP.grid, VF.grid):
        r = fn(86900, [CLI.AC2["bar"]], 2, 2, 2_000_000)
        assert (r["unknown"], r["pnl"], r["group"]) == (2, "-50451.280", "buy_only")


def test_display_rounding_half_away_from_zero():
    assert CLI.fix(Fr(5, 1000)) == "0.01" and CLI.fix(Fr(-5, 1000)) == "-0.01"
    assert CLI.fix(Fr(-4, 1000)) == "0.00" and CLI.pp("1/400") == "+0.25%p"
    assert CLI.won("1234567.005") == "1,234,567.01원" and CLI.pct("-1/3") == "-33.33%"


# ── 계산 = 독립 검산(합성 6주 · 모든 칸 · JSON 종류) ───────────────────────────────


def test_compute_equals_independent_recompute(both):
    (rows, res), (vrows, vres) = both
    assert VF.diff_tree(CLI._norm(rows), CLI._norm(vrows), "rows") == []
    assert VF.diff_tree(CLI._norm(res), CLI._norm(vres), "res") == []
    fp, vfp = CLI.first_page(res), CLI.first_page(vres)
    assert fp == vfp and CLI.report_md(res, rows, fp) == CLI.report_md(vres, vrows, vfp)
    for r in rows:  # 사례마다 실현 + 남은 보유 = 종료 − 원금
        for c in r["choices"].values():
            assert Fr(c["realized"]) + Fr(c["remaining"]) == Fr(c["pnl"])
    gs = {r["j"]: r["choices"]["grid"] for r in rows}
    assert gs["2024-02-02"]["full_days"] and gs["2024-02-02"]["group"] == "sold"
    assert gs["2025-01-03"]["group"] == "none" and gs["2025-01-03"]["trades"] == 0
    assert any(g["unknown"] for g in gs.values()) and any(
        g["touch"] for g in gs.values()
    )
    assert sum(v["weeks"] for v in res["cash_side"].values()) == res["weeks"] == 6
    assert res["overlap"] == {"pairs": [["2024-12-27", "2025-01-03", 7]], "weeks": 2}


def test_q1_types_fill_and_unknown_only(both):
    q = both[0][1]["q1"]
    assert q["cells"] == [["2025-03-03", 10002, 10000], ["2025-03-05", 10003, 10000]]
    assert q["windows"] == [["2024-12-27", 1], ["2024-12-27", 3]]
    kinds = [(h["day"], h["k"], h["type"], h["line"]) for h in q["hits"]]
    assert kinds == [
        ("2025-03-03", 1, "unknown_only", 10000),
        ("2025-03-05", 1, "fill", 10000),
    ]
    assert q["types"]["fill"] == {"hits": 1, "weeks": ["2024-12-27"]}
    assert q["weeks"] == ["2024-12-27"] and q == both[1][1]["q1"]


def test_aggregate_signs_groups_worst_tie_and_empty():
    # 9980 에 1,000주 → 10일째 종가 10020(= 9980 × 501 / 499) = 바로 보유 손익 정확히 0원
    zero = [("2025-02-03", 9980, 10000, 9980, 10000)] + [
        (f"2025-02-{d:02d}",) + (10000,) * 4 for d in range(4, 12)
    ]
    zero += [("2025-02-12", 10000, 10020, 10000, 10020)]
    same = [wk("2025-01-03", 10100, FLAT)]
    same += [wk("2025-02-07", 10000, zero), wk("2025-02-14", 10000, zero)]
    rows, res = CP.compute([c for c, _ in same], [])
    assert rows[1]["choices"]["hold"]["pnl"] == "0.000"
    assert res["worst"]["j"] == "2025-02-07"  # 같은 값이면 앞 날짜
    assert res["groups"]["unknown"] == {"weeks": 0, "diff": None}
    assert res["sub"]["note"] is False and res["lead"]["unknown_weeks"] == 0
    assert res["table"]["grid"]["vs_hold"] == [
        1,
        2,
        0,
    ]  # 동률 = 종료액 정확히 같을 때만
    none = res["cash_side"]["none"]
    assert (none["hold_loss"], none["hold_gain"], none["hold_zero"]) == (
        [1, "-39915.200"],
        [0, "0.000"],
        2,
    )
    vres = VF.recompute([v for _, v in same], [])[1]
    assert VF.diff_tree(CLI._norm(res), CLI._norm(vres), "r") == []
    fp = CLI.first_page(res)
    assert fp["groups"][2] == ["순서 미확인 있음", 0, "해당 주 없음"]
    assert fp["cash_side"][1] == "매수만 한 주 0주 — 평균 차이 해당 주 없음"


def test_sub_note_on_first_line_when_unknown_only_or_direction_differs():
    res = {"weeks": 3, "sub": {"weeks": 0, "note": True}, "lead": {"sign": 1}}
    assert "해당 주 없음" in CLI._sub_note(res)
    res = {
        "weeks": 3,
        "sub": {"weeks": 2, "diff": "-1/100", "sign": -1},
        "lead": {"sign": 1},
    }
    assert CLI._sub_note(res).endswith("전체(반올림 전 양수)와 방향이 다르다.")
    _, r = CP.compute([CW[3]], [])  # 미확인 있는 한 주만 = 미확인 없는 주 0
    fp = CLI.first_page(r)
    assert r["sub"]["note"] is True and fp["lead"][0] == fp["sub_table"]["lines"][0]
    assert fp["sub_table"]["rows"] is None and "해당 주 없음" in fp["lead"][0]


# ── 입력 · 엄격 해석 · 손익 전 대조 ────────────────────────────────────────────────


def test_pinned_inputs_stop_on_hash_and_strict_json(tmp_path):
    (tmp_path / "a.json").write_bytes(b'{"x": 1}')
    good = store.sha256_bytes(b'{"x": 1}')
    assert CP.read_sources(tmp_path, {"a": ("a.json", good)}) == {"a": {"x": 1}}
    with pytest.raises(CP.CheckRequired):
        CP.read_sources(tmp_path, {"a": ("a.json", "0" * 64)})
    with pytest.raises(VF.VerifyStop):
        VF.pinned(tmp_path / "a.json", "0" * 64)
    for bad in (b'{"x": NaN}', b'{"x": 1, "x": 2}', b'{"x": 1e999}', b"\xff"):
        with pytest.raises(VF.VerifyStop):
            VF.strict(bad)
    assert VF.strict(b'{"k": 1.23}', exact=True)["k"] * 100 == 123


def test_type_strict_diff():
    assert VF.diff_tree({"a": 1}, {"a": 1.0}, "x") == ["x.a 종류 다름 int ≠ float"]
    assert VF.diff_tree([True], [1], "x") == ["x[0] 종류 다름 bool ≠ int"]
    assert VF.diff_tree({"a": [1, 2]}, {"a": [1]}, "x") == ["x.a 길이 다름 2 ≠ 1"]
    assert VF.diff_tree({"a": 1}, {"b": 1}, "x")[0].startswith("x 칸 다름")
    assert VF.diff_tree((1,), [1], "x") == ["x 종류 다름 python:tuple ≠ list"]


def test_read_sealed_checks_before_and_after():
    ok = {"file_sha256": CP.SEALED_FILE_SHA, "content_sha256": "c"}
    ok.update(member_dates=1, first_date="a", last_date="b")
    seen = iter([ok, dict(ok, member_dates=2)])
    rows = {"2025-01-02": {f: "10" for f in CP.PX}}
    with pytest.raises(Exception, match="바뀌었다"):
        CP.read_sealed(
            "x", check=lambda *a, **k: next(seen), read=lambda db: ([], rows)
        )
    cal, px, info = CP.read_sealed(
        "x", check=lambda *a, **k: ok, read=lambda db: (["d"], rows)
    )
    assert px == {"2025-01-02": (10, 10, 10, 10)} and info == ok
    bad = dict(ok, file_sha256="0")
    with pytest.raises(CP.CheckRequired):
        CP.read_sealed("x", check=lambda *a, **k: bad, read=lambda db: ([], rows))
    assert CP.parse_px({"TDD_OPNPRC": "10", "TDD_HGPRC": "9", "TDD_LWPRC": "8"}) is None


def _src(weeks):
    """counts 에 넣을 합성 원본(POC8-01 · 03 칸 모양 그대로 · 값은 합성 주에서)."""
    days = {b[0]: list(b[1:]) for w in weeks for b in w["days"]}
    daily = {
        d: {"status": "일치", "krx": p, "kiwoom": p + [1]} for d, p in days.items()
    }
    for w in weeks:
        daily.setdefault(w["j"], {"status": "일치", "krx": [0, 0, 0, w["base"]]})
    kd = sorted({w["j"] for w in weeks} | set(days))
    src = {"daily": daily, "kospi": {"rows": [[d, 1.0, "x"] for d in kd]}}
    src["stages"] = {"rows": [{"regime": "box", "s2": True, "s3": True} for _ in weeks]}
    src["rows"] = {"rows": [{"j": w["j"], "pattern": "HH"} for w in weeks]}
    src["plan03"] = {
        "weeks": [{"j": w["j"], "days": [b[0] for b in w["days"]]} for w in weeks]
    }
    src["dist"] = {"dates": {w["j"]: {"status": "없음 확인"} for w in weeks}}
    return src


def test_counts_cells_axis_pattern_daily():
    w1 = wk("2025-01-03", 10100, FLAT)[1]
    w2 = wk(
        "2025-01-08", 10100, [(d, 10100, 10102, 10100, 10100) for d, *_ in FLAT[3:]]
    )[1]
    w2["days"] += [
        ["2025-01-16", 10100, 10100, 10100, 10100],
        ["2025-01-17"] + [10100] * 4,
    ]
    w2["days"] += [["2025-01-20"] + [10100] * 4]
    w1["overlap"], w2["overlap"] = [["2025-01-08", 7]], [["2025-01-03", 7]]
    c = CLI.counts(_src([w1, w2]), [w1, w2], [])
    assert c["cells"] == {"uses": 2 + 80, "days": 13, "unique": 13 * 4 + 1}
    assert c["j_in"] == ["2025-01-08"] and c["pairs"] == [
        ["2025-01-03", "2025-01-08", 7]
    ]
    assert c["off_tick"][0] == ["2025-01-09", "high", 10102] and len(c["off_tick"]) == 7
    assert c["q1_windows"][:2] == [["2025-01-08", 1], ["2025-01-08", 2]]
    assert (c["axis_plan03"], c["axis_kospi"], c["pattern"], c["j_close"]) == (
        2,
        2,
        2,
        2,
    )
    assert c["stages"] == {"s2": 2, "s3": 2, "s4": 0} and c["daily_bad"] == []
    src = _src([w1, w2])
    src["daily"]["2025-01-07"]["kiwoom"][1] = 1
    src["kospi"]["rows"].insert(
        4, ["2025-01-08a", 1.0, "x"]
    )  # 판단일 08 과 첫 평가일 사이
    c = CLI.counts(src, [w1, w2], [])
    assert c["daily_bad"] == ["2025-01-07"] and c["axis_kospi"] == 0


def test_masks_and_ac2_detect_differences():
    cw = CP.Week("2025-01-03", "post2024", 10100, tuple(FLAT), (True, False), {}, ())
    rows = [[f"2024-{i:03d}", 100.0 + (i >= 59) * 50, "x"] for i in range(60)]
    rows[-1][0] = "2025-01-03"
    k = [10000] * 59 + [15000]
    cw = CP.Week(
        cw.j, cw.period, cw.base, cw.days, (True,), {"j": [cw.j, 15000, sum(k)]}, ()
    )
    src = {"kospi": {"rows": rows}, "report01": {"counts": {"masked": CLI.NO_MASK}}}
    px = {"2025-01-03": (10100, 10100, 10100, 10100), "2025-01-06": None}
    assert CLI.masks(src, px, [cw]) == []
    bad = CP.Week(cw.j, cw.period, cw.base, cw.days, (False,), cw.kospi, ())
    assert CLI.masks(src, px, [bad]) == ["가림 추세 다름 2025-01-03 · 2025-01-03"]
    src["report01"]["counts"]["masked"] = dict(CLI.NO_MASK, trend2=1)
    assert len(CLI.masks(src, px, [cw])) == 1
    body = json.dumps({"result_list": [{"dt": "20261204", "open_pric": "88755"}]})
    line = {"seq": 5, "api_id": "ka11081", "chain": "dr-raw", "body": body}
    line.update(params={"base_dt": "20261204", "upd_stkpc_tp": "0"}, body_sha256="0")
    assert CLI.ac2({"raw03": [{}] * 5 + [line]}) == ["AC2 원자료 응답 해시 다름"]
    assert CLI.ac2({"raw03": [{}] * 5 + [dict(line, seq=6)]})[0].endswith(
        "PLAN 과 다름"
    )


def test_want_matches_plan_numbers():
    w = CLI.WANT
    assert len(w["j"]) == 30 and len(set(w["j"])) == 30 and w["j"] == sorted(w["j"])
    assert sum(j < "2024" for j in w["j"]) == 16 and len(w["held"]) == 7
    assert w["cells"]["unique"] == 283 * 4 + 30 - len(w["j_in"])
    assert w["cells"]["uses"] == 30 + 300 * 4 and set(w["j_in"]) <= set(w["j"])
    assert CLI.DB == VF.SEALED_DB and {k: CP.SHA[k] for k in VF.SHA} == VF.SHA


# ── 실행 1회 · 잠금 · 시도 기록 · 검산 기록 · 고정값 ─────────────────────────────────


OFFICIAL = {  # 결과를 본 공식 실행(결과서 머리 · 고정 목록)
    "run": "20261215T050936Z_472c1ac8",
    "run_json_sha256": "e163e7011e4b31f60330fc65e2069eda1e8abda58ad3a843406b426348a8aed9",
}


@pytest.fixture
def rig(monkeypatch, tmp_path):
    cnt = {"weeks": 6, "held": HELD}
    ready = dict(weeks=CW, held=HELD, counts=cnt, sealed=SEALED)
    monkeypatch.setattr(CLI, "prepare", lambda base, db=None: ready)
    monkeypatch.setattr(VF, "load", lambda base, db=None: {"stub": 1})
    monkeypatch.setattr(VF, "rebuild", lambda src: (VW, HELD))
    monkeypatch.setattr(CLI, "counts", lambda src, weeks, held: cnt)
    monkeypatch.setattr(VF, "ANCHOR", {})  # 공식 실행 전 상태(고정값 등록 전)
    return tmp_path / "poc8_04", tmp_path


def _reseal(d: Path, name: str, data: bytes) -> str:
    """산출물을 바꾸고 run.json 해시도 맞춘다(손상 · 위조 재현)."""
    (d / name).write_bytes(data)
    meta = json.loads((d / "run.json").read_bytes())
    meta["files"][name] = store.sha256_bytes(data)
    raw = CLI._dump(meta)
    (d / "run.json").write_bytes(raw)
    return store.sha256_bytes(raw)


def _records(root: Path) -> dict[str, list]:
    """검산 기록을 상태별로(같은 초에 둘이면 이름 순서가 시각 순서가 아님)."""
    out: dict[str, list] = {}
    for p in root.glob("verify_*.json"):
        r = json.loads(p.read_bytes())
        out.setdefault(r["status"], []).append(r)
    return out


def test_run_once_then_anchor_gates_verify(rig, monkeypatch):
    root, base = rig
    out = CLI.run(root, base)
    d = root / out["run"]
    assert sorted(p.name for p in d.iterdir()) == sorted(CLI.OUT + ("run.json",))
    assert out["run_json_sha256"] == store.sha256_file(d / "run.json")
    cfg = json.loads((d / "config.json").read_bytes())
    assert set(cfg["code"]) == set(CLI.CODE) and cfg["sealed"] == SEALED
    with pytest.raises(CP.CheckRequired, match="1회 한정"):
        CLI.run(root, base)
    with pytest.raises(CP.CheckRequired, match="고정값"):
        CLI.verify(root, base)
    monkeypatch.setattr(
        VF, "ANCHOR", {"run": out["run"], "run_json_sha256": out["run_json_sha256"]}
    )
    rec = CLI.verify(root, base)
    assert (rec["status"], rec["weeks"], rec["problems"]) == ("MATCH", 6, [])
    assert {k: len(v) for k, v in _records(root).items()} == {
        "CHECK_REQUIRED": 1,
        "MATCH": 1,
    }
    assert CLI.main(["verify"], root=root, base=base) == 0


@pytest.mark.parametrize(
    "name, edit, want",
    [
        (
            "result.json",
            lambda d: d.update(weeks=6.0),
            "result.weeks 종류 다름 float ≠ int",
        ),
        (
            "weeks.json",
            lambda d: d["rows"][0]["choices"]["grid"].update(trades=99),
            "weeks.rows[0]",
        ),
        ("config.json", lambda d: d["rules"].update(days=11), "config.rules.days"),
        (
            "config.json",
            lambda d: d["code"].update({CLI.CODE[0]: "x"}),
            "config.code 해시 형식",
        ),
        (
            "result.json",
            lambda d: d["first_page"]["lead"].append("x"),
            "result.first_page.lead",
        ),
    ],
)
def test_tampered_outputs_mismatch_with_record(rig, monkeypatch, name, edit, want):
    root, base = rig
    out = CLI.run(root, base)
    d = root / out["run"]
    doc = json.loads((d / name).read_bytes())
    edit(doc)
    sha = _reseal(d, name, CLI._dump(doc))
    monkeypatch.setattr(VF, "ANCHOR", {"run": out["run"], "run_json_sha256": sha})
    with pytest.raises(CP.CheckRequired, match="불일치"):
        CLI.verify(root, base)
    (rec,) = _records(root)["MISMATCH"]
    assert any(p.startswith(want) for p in rec["problems"])


def test_report_bytes_and_missing_file_and_bad_hash(rig, monkeypatch):
    root, base = rig
    out = CLI.run(root, base)
    d = root / out["run"]
    sha = _reseal(d, "report.md", (d / "report.md").read_bytes() + b" ")
    monkeypatch.setattr(VF, "ANCHOR", {"run": out["run"], "run_json_sha256": sha})
    with pytest.raises(CP.CheckRequired, match="불일치"):
        CLI.verify(root, base)
    (rec,) = _records(root)["MISMATCH"]
    assert "report.md 가 독립 수치로 다시 그린 글과 다름" in rec["problems"]
    (d / "weeks.json").write_bytes(b"{}")  # 해시 안 맞춤 = 확인 필요
    assert CLI.main(["verify"], root=root, base=base) == 2
    (rec,) = _records(root)["CHECK_REQUIRED"]
    assert "해시 다름 weeks.json" in rec["error"]


def test_lock_refuses_second_run_without_reading(rig, monkeypatch):
    root, base = rig
    root.mkdir()
    monkeypatch.setattr(
        CLI, "prepare", lambda *a, **k: pytest.fail("입력을 읽으면 안 됨")
    )
    with store.file_lock(root / CLI.LOCK) as got:
        assert got
        with pytest.raises(CP.CheckRequired, match="진행 중"):
            CLI.run(root, base)
    assert list(root.iterdir()) == [root / CLI.LOCK]


def test_failure_after_config_is_logged_outside_and_blocks_rerun(rig, monkeypatch):
    root, base = rig

    def boom(*a):
        raise RuntimeError("계산 실패")

    monkeypatch.setattr(CP, "compute", boom)
    with pytest.raises(RuntimeError):
        CLI.run(root, base)
    line = json.loads((root / "attempts.jsonl").read_text(encoding="utf-8"))
    assert (line["stage"], line["present"]) == ("compute", ["config.json"])
    with pytest.raises(CP.CheckRequired, match="1회 한정"):
        CLI.run(root, base)
    assert CLI.main(["run"], root=root, base=base) == 2


def test_registered_anchor_refuses_run_before_reading_or_writing(monkeypatch, tmp_path):
    """F1 — 저장소 코드의 고정값 그대로면 실행 폴더가 없거나 비어도 입력 · 폴더 · 계산 0."""
    assert VF.ANCHOR == OFFICIAL
    for name in ("prepare", "_run_locked"):
        monkeypatch.setattr(CLI, name, lambda *a, **k: pytest.fail("입력 · 계산 금지"))
    monkeypatch.setattr(CP, "compute", lambda *a: pytest.fail("계산 금지"))
    root = tmp_path / "poc8_04"
    for make in (lambda: None, root.mkdir):  # 기록 폴더 없음 · 빈 기록 폴더
        make()
        before = sorted(tmp_path.rglob("*"))
        with pytest.raises(CP.CheckRequired, match="고정값이 이미 등록됨"):
            CLI.run(root, tmp_path)
        assert CLI.main(["run"], root=root, base=tmp_path) == 2
        assert sorted(tmp_path.rglob("*")) == before  # 잠금 파일도 만들지 않음
    monkeypatch.setattr(
        VF, "ANCHOR", {}
    )  # 등록 전 흔적: 강제 종료로 남은 폴더 · 시도 기록
    for i, trace in enumerate(("20261215T000000Z_00000000/config.json", CLI.ATT)):
        r = tmp_path / f"t{i}"
        (r / trace).parent.mkdir(parents=True)
        (r / trace).write_text("{}\n", encoding="utf-8")
        before = sorted(r.rglob("*"))
        with pytest.raises(CP.CheckRequired, match="흔적.*" + trace.split("/")[0]):
            CLI.run(r, tmp_path)
        assert sorted(r.rglob("*")) == before  # 잠금 파일도 만들지 않음


def test_trace_appearing_before_lock_is_rechecked_inside(rig, monkeypatch):
    """잠금 전 검사와 잠금 사이에 끝난 다른 실행 — 잠금 안 검사가 입력 전에 멈춤."""
    root, base = rig
    real = store.file_lock

    @contextlib.contextmanager
    def late(path, **kw):
        (root / "20261215T000000Z_00000000").mkdir(parents=True, exist_ok=True)
        with real(path, **kw) as got:
            yield got

    monkeypatch.setattr(store, "file_lock", late)
    monkeypatch.setattr(CLI, "prepare", lambda *a, **k: pytest.fail("입력 금지"))
    with pytest.raises(CP.CheckRequired, match="흔적"):
        CLI.run(root, base)


@pytest.mark.parametrize("state", ["empty", "official", "other_sha", "two", "no_root"])
def test_verify_refuses_before_reading_or_recomputing(rig, monkeypatch, state):
    """고정값 = 하나뿐인 실행의 run.json 일 때만 다시 계산 — 아니면 입력 · 계산 0."""
    root, base = rig
    out = CLI.run(root, base)
    pin = {"run": out["run"], "run_json_sha256": out["run_json_sha256"]}
    other = dict(pin, run_json_sha256="0" * 64)
    anchor = {"empty": {}, "official": OFFICIAL, "other_sha": other}.get(state, pin)
    monkeypatch.setattr(VF, "ANCHOR", anchor)
    if state == "two":  # 공식 폴더 뒤에 정렬되는 다른 실행 폴더
        (root / "99991231T000000Z_ffffffff").mkdir()
    root = root.parent / "missing" if state == "no_root" else root  # 기록 폴더 없음
    for name in ("load", "rebuild", "recompute"):
        monkeypatch.setattr(VF, name, lambda *a, **k: pytest.fail("다시 계산 금지"))
    assert CLI.main(["verify"], root=root, base=base) == 2
    if state == "no_root":  # POC8-02 계약 그대로: 기록 폴더가 없으면 기록 없음
        assert not root.exists()
        return
    (rec,) = _records(root)["CHECK_REQUIRED"]
    why = "하나가 아님" if state == "two" else "고정값"
    assert (rec["weeks"], rec["problems"]) == (None, []) and why in rec["error"]


def test_count_runs_after_registration_without_profit(monkeypatch, tmp_path):
    """count 는 고정값 등록 뒤에도 돈다 — 30주 손익 계산 0 · 쓰기 0."""
    assert VF.ANCHOR == OFFICIAL
    ready = dict(weeks=CW, held=HELD, counts=CLI.WANT, sealed=SEALED)
    monkeypatch.setattr(CLI, "prepare", lambda base, db=None: ready)
    for mod, name in ((CP, "compute"), (VF, "recompute")):
        monkeypatch.setattr(
            mod, name, lambda *a, **k: pytest.fail("30주 손익 계산 금지")
        )
    before = sorted(tmp_path.rglob("*"))  # 공용 시험 설정이 만든 폴더 포함
    assert CLI.main(["count"], base=tmp_path) == 0
    assert sorted(tmp_path.rglob("*")) == before


def test_prepare_stops_before_profit_when_counts_differ(monkeypatch, tmp_path):
    src = {"verify03": {"status": "MATCH", "report": CP.R03.name[7:]}}
    monkeypatch.setattr(CP, "read_sources", lambda base: src)
    monkeypatch.setattr(CP, "read_sealed", lambda db: ([], {}, SEALED))
    monkeypatch.setattr(CP, "build", lambda s, c, p: (CW, HELD))
    monkeypatch.setattr(CLI, "counts", lambda s, w, h: dict(CLI.WANT, weeks=29))
    monkeypatch.setattr(VF, "load", lambda base, db=None: {})
    monkeypatch.setattr(VF, "rebuild", lambda s: (VW, HELD))
    monkeypatch.setattr(CLI, "masks", lambda s, p, w: [])
    monkeypatch.setattr(CLI, "ac2", lambda s: [])
    monkeypatch.setattr(
        CP, "compute", lambda *a: pytest.fail("손익 계산 전에 멈춰야 함")
    )
    with pytest.raises(CP.CheckRequired, match="count.weeks"):
        CLI.prepare(tmp_path)
    monkeypatch.setattr(CLI, "counts", lambda s, w, h: CLI.WANT)
    assert CLI.prepare(tmp_path)["counts"] == CLI.WANT
    src["verify03"]["status"] = "MISMATCH"
    with pytest.raises(CP.CheckRequired, match="POC8-03"):
        CLI.prepare(tmp_path)
    assert CLI.main(["count"], base=tmp_path) == 2
    assert FV.VerifyStop is not VF.VerifyStop  # 두 쪽 예외를 모두 확인 필요로 받음
