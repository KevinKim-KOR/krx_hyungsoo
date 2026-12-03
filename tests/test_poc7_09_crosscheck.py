"""POC7-09 AC1 대조(app/candidate_volatility/crosscheck.py) — 같은 합성 봉인 자료에 POC7-05 실행 계산
(`weeks.build_weeks` · `evaluate.evaluate`)을 돌려 만든 기준 파일과 대조(라이브 DB · 실제 연구 폴더 안 씀)."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest

from app.candidate_scoring import evaluate as E5
from app.candidate_scoring import protocol as SP
from app.candidate_scoring import weeks as W5
from app.candidate_volatility import crosscheck as CC
from app.candidate_volatility import flow as FL
from app.candidate_volatility import records as RR
from app.candidate_volatility import shapes as SH
from app.candidate_volatility.protocol import REF, CheckRequired
from app.entry_timing.protocol import dumps
from tests.test_poc7_09_flow import _at, _copy, _json, _rewrite, build_flow

CID = SP.combo_id(0.5, 4)


def build_ref_flow(tmp):
    """합성 흐름 + 같은 자료에 POC7-05 계산을 돌린 기준(주 기록 · 성과 행 · 분모) — 다른 시험 파일도 씀."""
    out = build_flow(tmp)
    cfg = out["cfg"]
    data = FL.load(cfg)
    ws = W5.build_weeks(data, cfg.scoring(), {s: (CID,) for s in cfg.spans})
    out["ref_weeks"] = [w for w in ws if w["span"] == "confirm"]
    out["ref_rows"] = E5.evaluate(data, ws, CID, span="confirm")["rows"]
    out["ref_counts"] = W5.counts(ws, cfg.spans)["confirm"]
    return out


@pytest.fixture(scope="module")
def flow(tmp_path_factory):
    return build_ref_flow(tmp_path_factory.mktemp("p709cc").resolve())


def _write_ref(root: Path, weeks, rows, **over) -> dict[str, str]:
    """기준 네 파일(쓰기 형식 · 서로의 해시 연결)을 쓰고 그 해시를 돌려준다(over = 바이트를 바꿔 끼움)."""
    w = weeks if isinstance(weeks, bytes) else dumps(weeks)
    x = rows if isinstance(rows, bytes) else dumps(rows)
    lk = over.get("lock", dumps({"id": REF["lock"], "weeks_sha256": RR.sha(w)}))
    rn = dumps(
        {
            "id": REF["run"],
            "lock": REF["lock"],
            "status": "OK",
            "lock_sha256": RR.sha(lk),
            "files": {"rows.json": RR.sha(x)},
        }
    )
    files = {"lock.json": lk, "run.json": rn, "weeks.json": w, "rows.json": x}
    for name, rel in CC._paths(REF["lock"], REF["run"]).items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(files[name])
    return {k: RR.sha(v) for k, v in files.items()}


def _setup(flow, monkeypatch, name: str, weeks=None, rows=None, **over):
    cfg = _copy(flow, name)
    ref = flow["tmp"] / f"{name}_ref"
    cfg = dataclasses.replace(cfg, ref_root=ref)
    sha = _write_ref(
        ref,
        flow["ref_weeks"] if weeks is None else weeks,
        flow["ref_rows"] if rows is None else rows,
        **over,
    )
    monkeypatch.setattr(CC, "REF_SHA", sha)
    monkeypatch.setattr(CC, "E5", {"confirm": flow["ref_counts"]})
    return cfg


def test_check_matches_poc7_05_calculation(flow, monkeypatch):
    cfg = _setup(flow, monkeypatch, "ok")
    rec = CC.check(cfg, _at(40))
    assert rec["status"] == "MATCH", rec["mismatches"][:5]
    assert (
        rec["checked"] > 1500
        and rec["counts_same"]
        and all(rec["counts_same"].values())
    )
    assert set(rec["skipped"]) == {"base", "alt", "cost40"}
    raw = (cfg.root / "checks" / f"{rec['id']}.json").read_bytes()
    assert (
        RR.result_shape(
            RR.strict_loads(raw, "c"), rec["id"], "poc7_09_check_v1", RR.CHECK_KEYS
        )
        == []
    )


def _clone(x):
    return json.loads(json.dumps(x))


def _ok_row(rows):
    return next(
        x
        for x in rows
        if x["status"] == "OK" and x["ranges"]["small"]["base"]["status"] == "OK"
    )


@pytest.mark.parametrize(
    "what, where",
    [
        ("ret", "기준 상태 · 수익이 자리 가격과 맞지 않음"),  # 기준 안 연결(검토 B4)
        ("slot", "자리 상태 · 사유 · 가격"),  # 체결 자리에 사유(검토 A5)
        ("turn", "기존식 교체"),
        ("base", "기준 주 기록 모양이 다름"),  # 순위 앞부분 ≠ 기존 3(형식표 뒤 연결)
        ("order", "기준 주 기록 모양이 다름"),  # 순위 앞부분 길이
        ("pick", "기존 3 후보 상세"),
        ("drop_row", "성과 행 목록"),
        ("dup_week", "기준 주 기록이 겹침"),
        ("keys", "기준 성과 행 모양이 다름"),
        ("price", "기존식 자리"),  # 검토 MUT-V8
        ("few", "base 상태"),  # 검토 MUT-V10
    ],
)
def test_check_catches_forged_reference_with_matching_hashes(
    flow, monkeypatch, what, where
):
    ws, xs = _clone(flow["ref_weeks"]), _clone(flow["ref_rows"])
    x = _ok_row(xs)
    w = next(w for w in ws if w["signal"] == x["signal"])
    if what == "ret":
        x["ranges"]["small"]["base"]["ret_base"] += 1e-9
    elif what == "slot":
        x["ranges"]["small"]["alt"]["slots_base"][0]["why"] = "NO_ROW_E2"
    elif what == "turn":
        y = next(
            y for y in xs if y["ranges"].get("small", {}).get("turn_base") is not None
        )
        y["ranges"]["small"]["turn_base"] += 1
    elif what == "base":
        w["ranges"]["small"]["base"].reverse()
    elif what == "order":
        w["ranges"]["small"]["order_base"].pop()
    elif what == "pick":  # 기록 안 연결은 맞는 값(변화 값)만 바꿔 칸 대조가 잡는지
        c = w["ranges"]["small"]["base"][0]
        w["ranges"]["small"]["picks"][c]["lags"]["1"]["change"]["value"] += 1e-9
    elif what == "drop_row":
        xs.pop(2)
    elif what == "dup_week":
        ws.insert(1, ws[1])
    elif (
        what == "price"
    ):  # 같은 종목 자리 사본 모두(키 · 두 묶음) 바꿔 칸 대조가 잡는지
        code = x["ranges"]["small"]["base"]["slots_base"][0]["code"]
        for k in ("base", "alt", "cost40"):
            for side in ("slots_base", "slots_exp"):
                for sl in x["ranges"]["small"][k][side]:
                    if sl["code"] == code and "entry_px" in sl:
                        sl["entry_px"] += 1e-9
    elif what == "few":
        # 칸 목록까지 맞춘 선정 부족(기준 모양 통과) — 우리 쪽 OK 와 상태가 달라 어긋남
        for k in ("base", "alt", "cost40"):
            x["ranges"]["small"][k] = {
                "status": "FEW", "ret_base": None, "ret_exp": None, "d": None
            }  # fmt: skip
    else:
        del x["ranges"]["small"]["turn_exp"]
    cfg = _setup(flow, monkeypatch, f"forged_{what}", weeks=ws, rows=xs)
    rec = CC.check(cfg, _at(41))
    assert rec["status"] == "MISMATCH"
    assert any(where in m for m in rec["mismatches"]), rec["mismatches"][:5]


def test_check_refuses_reference_not_the_pinned_one(flow, monkeypatch):
    cfg = _setup(flow, monkeypatch, "pinned")
    p = cfg.ref_root / CC._paths(REF["lock"], REF["run"])["rows.json"]
    p.write_bytes(p.read_bytes().replace(b"\n", b" \n", 1))
    with pytest.raises(CheckRequired, match="고정한 판과 다름"):
        CC.check(cfg, _at(42))


def test_check_refuses_broken_links_and_duplicate_keys(flow, monkeypatch):
    cfg = _setup(
        flow, monkeypatch, "links", lock=dumps({"id": "x", "weeks_sha256": "0" * 64})
    )
    with pytest.raises(CheckRequired, match="연결"):
        CC.check(cfg, _at(43))
    dup = dumps(flow["ref_rows"]).replace(b"[\n {", b'[\n {\n  "status": "OK",', 1)
    cfg2 = _setup(flow, monkeypatch, "dupkey", rows=dup)
    with pytest.raises(CheckRequired, match="쓰기 형식"):
        CC.check(cfg2, _at(43))


def test_check_our_side_row_duplicate_and_unreadable_row_are_mismatch(
    flow, monkeypatch
):
    cfg = _setup(flow, monkeypatch, "ours")

    def dup(o):
        o["confirm"].insert(3, o["confirm"][3])

    _rewrite(cfg, "rows.json", _json(dup))
    rec = CC.check(cfg, _at(44))
    assert rec["status"] == "MISMATCH"
    assert any("성과 행이 겹침" in m for m in rec["mismatches"])

    cfg2 = _setup(flow, monkeypatch, "ours2")

    def broken(o):
        x = _ok_row(o["confirm"])
        x["ranges"]["small"]["base"] = 3

    _rewrite(cfg2, "rows.json", _json(broken))
    rec2 = CC.check(cfg2, _at(45))
    assert rec2["status"] == "MISMATCH"
    assert any("POC7-09 쪽 성과 행 모양이 다름" in m for m in rec2["mismatches"])


def test_check_counts_difference_is_mismatch(flow, monkeypatch):
    cfg = _setup(flow, monkeypatch, "counts")
    bad = dict(flow["ref_counts"], scheduled=-1)
    monkeypatch.setattr(CC, "E5", {"confirm": bad})
    rec = CC.check(cfg, _at(46))
    assert rec["mismatches"] == ["확인 구간 분모 다름: scheduled"]


def _slot(code="A", px=True, **kw):
    s = {"code": code, "entry": "OK", "exit": "OK", "why": None}
    if px:
        s.update(entry_px=100.0, exit_px=101.0)
    return {**s, **kw}


def _pair_rows(mine: dict, ref: dict) -> tuple[dict, dict]:
    g = {"status": "OK", "turn_base": None, "base": mine, "alt": mine, "cost40": mine}
    per = {"base": ref, "alt": ref, "cost40": ref, "turn_base": None, "turn_exp": None}
    x = {"status": "OK", "sub": 0, "ranges": {"small": g}}
    return x, {"status": "OK", "sub": 0, "ranges": {"small": per}}


def _tally() -> dict:
    return {k: {"exp": 0, "base": 0, "weeks": []} for k in ("base", "alt", "cost40")}


def test_base_return_compared_from_base_slots_even_if_vol_side_invalid():
    """REC-1 — 변동성 쪽 묶음이 미확인이라 우리 행 ret_base 가 비어도 기존식 수익은 기존식 자리 가격으로 대조."""
    slots = [
        _slot("A"),
        _slot("B", px=False, value="CASH", entry="CASH", exit=None),
        _slot("C"),
    ]
    want = CC.own_ret(slots, 0.002)
    assert want == pytest.approx((2 * (101.0 * 0.998 / (100.0 * 1.002) - 1.0)) / 3)
    mine = {"status": "INVALID", "slots_base": slots, "ret_base": None}
    ref = {"status": "OK", "slots_base": slots, "ret_base": want}
    x, rx = _pair_rows(mine, ref)
    bad: list[str] = []
    CC._row(x, rx, "2021-06-04", bad, _tally())
    assert [b for b in bad if "수익" in b] == ["2021-06-04 small cost40 기존식 수익"]
    ref40 = dict(ref, ret_base=CC.own_ret(slots, 0.004))
    rx["ranges"]["small"]["cost40"] = ref40
    bad = []
    CC._row(x, rx, "2021-06-04", bad, _tally())
    assert bad == []
    rx["ranges"]["small"]["base"] = dict(ref, ret_base=want + 1e-9)
    CC._row(x, rx, "2021-06-04", bad, _tally())
    assert bad == ["2021-06-04 small base 기존식 수익"]


def test_reference_empty_return_reason_from_reference_slots():
    """기준이 수익값을 비운 주 — 사유는 기준 쪽 기존식 자리로(우리 쪽 상태와 무관 · REC-1)."""
    ok = [_slot("A"), _slot("B"), _slot("C")]
    mine = {"status": "INVALID", "slots_base": ok, "ret_base": None}
    x, rx = _pair_rows(mine, {"status": "INVALID", "slots_base": ok, "ret_base": None})
    tally, bad = _tally(), []
    CC._row(x, rx, "2022-05-27", bad, tally)
    assert bad == []
    assert tally["base"] == {
        "exp": 1,
        "base": 0,
        "weeks": [["2022-05-27", "small", "exp"]],
    }
    broken = [
        _slot("A"),
        _slot("B", px=False, exit="UNKNOWN", why="NO_ROW_E2"),
        _slot("C"),
    ]
    mine2 = {"status": "INVALID", "slots_base": broken, "ret_base": None}
    x2, rx2 = _pair_rows(
        mine2, {"status": "INVALID", "slots_base": broken, "ret_base": None}
    )
    CC._row(x2, rx2, "2022-08-26", bad, tally)
    assert bad == [] and tally["base"]["base"] == 1
    assert tally["base"]["weeks"][-1] == ["2022-08-26", "small", "base"]


def _bump(v):
    if isinstance(v, bool):
        return not v
    if isinstance(v, int):
        return v + 1
    if isinstance(v, float):
        return v + 1e-6
    if isinstance(v, str):
        return v + "x"
    if isinstance(v, list):
        return v + ["x"]
    if isinstance(v, dict):
        return {**v, "x": 1}
    return "x"


def test_check_catches_every_week_field(flow, monkeypatch):
    """검토 MUT-V9 — 주 칸 13개 하나하나를 바꾼 기준(해시 맞춤)이 모두 어긋남."""
    keys = [
        "signal", "span", "sub", "entry", "exit", "status", "window", "n_pop", "lags",
        "n_positive", "median_positive", "overlap", "high_has_negative",
    ]  # fmt: skip
    assert keys == list(
        CC.WEEK_KEYS
    )  # 코드 상수가 줄어도 시험은 고정 목록으로(재검 V9)
    for key in keys:
        ws = _clone(flow["ref_weeks"])
        w = next(w for w in ws if w["status"] == "OK")
        w[key] = _bump(w[key])
        if key == "signal":
            continue  # 신호를 바꾸면 목록 대조로 잡힘(아래 시험)
        cfg = _setup(flow, monkeypatch, f"wk_{key}", weeks=ws)
        rec = CC.check(cfg, _at(47))
        assert rec["status"] == "MISMATCH", key
        want = (f"{w['signal']} {key}", f"{w['signal']} 기준 주 기록 모양이 다름")
        assert any(m.startswith(want) for m in rec["mismatches"]), (
            key,
            rec["mismatches"][:3],
        )
    ws = _clone(flow["ref_weeks"])
    ws[0]["signal"] = "2000-01-07"
    cfg = _setup(flow, monkeypatch, "wk_signal", weeks=ws)
    rec = CC.check(cfg, _at(48))
    assert "확인 구간 주 목록이 다름" in rec["mismatches"]


def test_check_price_within_tolerance_is_same(flow, monkeypatch):
    xs = _clone(flow["ref_rows"])
    _ok_row(xs)["ranges"]["small"]["base"]["slots_base"][0]["entry_px"] += 1e-13
    cfg = _setup(flow, monkeypatch, "px_tol", rows=xs)
    assert CC.check(cfg, _at(49))["status"] == "MATCH"


# ── 검증자 r1 F1 — 빠진 칸 · 형식이 다른 칸 · 연결이 끊긴 성과 행은 AC1 어긋남 ─────────────


def _paths(obj, path=()):
    """지울 수 있는 모든 자리(사전 칸 · 자리 목록의 원소 · 빈칸 목록 원소의 원소) — 값에서 직접 만든 목록."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield path + (k,)
            yield from _paths(v, path + (k,))
    elif isinstance(obj, list) and path and path[-1] in ("slots_base", "slots_vol"):
        for i, v in enumerate(obj):
            yield path + (i,)
            yield from _paths(v, path + (i,))
    elif isinstance(obj, list) and path and isinstance(path[-1], int) and len(obj) == 4:
        for i in range(4):
            yield path + (i,)  # dd_gaps 한 원소(자리 · 종목 · 날짜 · 사유)의 칸


def _drop(obj, path):
    out = _clone(obj)
    cur = out
    for p in path[:-1]:
        cur = cur[p]
    del cur[path[-1]]
    return out


def _our_rows(flow) -> dict:
    lid = flow["lock"]["id"]
    raw = (flow["cfg"].root / "locks" / lid / "run" / "rows.json").read_bytes()
    return json.loads(raw)


def _our_weeks(flow) -> list:
    lid = flow["lock"]["id"]
    return json.loads((flow["cfg"].root / "locks" / lid / "weeks.json").read_bytes())


def test_writer_rows_all_pass_strict_shape(flow):
    rows = _our_rows(flow)
    seen = set()
    for xs in rows.values():
        for x in xs:
            assert SH.row_shape(x) == [], (x["signal"], SH.row_shape(x))
            for g in x["ranges"].values():
                seen |= {g[k]["status"] for k in ("base", "alt", "cost0", "cost40")}
    assert seen == {"OK", "RET_ONLY", "INVALID", "FEW"}
    for x in flow["ref_rows"]:
        assert CC.ref_row_shape(x) == []


def test_every_field_deleted_from_our_rows_is_caught(flow):
    """우리 쪽 행 · 범위 · 결측 처리 · 자리 · 빈칸 사유의 칸을 하나씩 지우면 모두 모양 다름(상태 넷 모두)."""
    rows = _our_rows(flow)
    picked: dict = {}
    for xs in rows.values():
        for x in xs:
            for g in x["ranges"].values():
                for k in ("base", "alt", "cost0", "cost40"):
                    picked.setdefault(g[k]["status"], x)
    assert set(picked) == {"OK", "RET_ONLY", "INVALID", "FEW"}
    n = 0
    for st, x in picked.items():
        for path in _paths(x):
            assert SH.row_shape(_drop(x, path)), (st, path)
            n += 1
    assert n > 200


def test_every_field_deleted_from_reference_rows_is_caught(flow):
    x = next(
        x
        for x in flow["ref_rows"]
        if x["status"] == "OK" and x["ranges"]["small"]["base"]["status"] == "OK"
    )
    paths = [
        p
        for p in _paths(x)
        if not (
            len(p) > 4 and p[3] in ("slots_base", "slots_exp")
        )  # 자리 안쪽은 자리 대조가 봄
    ]
    for path in paths:
        assert CC.ref_row_shape(_drop(x, path)), path
    gone = _clone(x)
    gone["ranges"]["small"]["base"]["status"] = "INVALID"
    del gone["ranges"]["small"]["base"]["kodex"]
    gone["ranges"]["small"]["base"]["ret_base"] = None
    assert CC.ref_row_shape(gone)  # 평가 안 됨인데 d · ret_exp 값이 남음
    # 정상 '평가 안 됨' — 실험식에만 있는 자리 하나가 청산 미확인(기본 · 40bp) · 대안은 참고 평가액(키 사이 변환)
    per = _clone(x)["ranges"]["small"]
    code = next(
        s["code"]
        for s in per["base"]["slots_exp"]
        if s["code"] not in {t["code"] for t in per["base"]["slots_base"]}
    )
    for k in ("base", "cost40"):
        e = per[k]
        for sl in e["slots_exp"]:
            if sl["code"] == code:
                del sl["entry_px"], sl["exit_px"]
                sl.update(exit="UNKNOWN", why="NO_ROW_E2")
        del e["kodex"]
        e.update(status="INVALID", ret_base=None, ret_exp=None, d=None)
    for sl in per["alt"]["slots_exp"]:
        if sl["code"] == code:
            sl.update(exit="REFERENCE", why="NO_ROW_E2", ref_date="2021-06-10")
    ok = _clone(x)
    ok["ranges"]["small"] = per
    assert CC.ref_row_shape(ok) == []
    only_base = _clone(ok)
    only_base["ranges"]["small"]["cost40"] = x["ranges"]["small"]["cost40"]
    assert "비용만 다른 결측 처리" in CC.ref_row_shape(only_base)[0]  # 검토 C2


def _cmp(flow, rows=None, weeks=None, ref_rows=None):
    return CC.compare_ref(
        weeks if weeks is not None else _our_weeks(flow),
        rows if rows is not None else _our_rows(flow),
        flow["ref_weeks"],
        ref_rows if ref_rows is not None else flow["ref_rows"],
        flow["cfg"].spans,
        flow["cfg"].subs,
    )


def _first(rows, pred):
    return next(x for x in rows["confirm"] if pred(x))


def test_compare_ref_normal_is_match_and_every_deleted_field_is_mismatch(flow):
    n, bad, _ = _cmp(flow)
    assert bad == [] and n > 0
    rows = _our_rows(flow)
    x = _first(rows, lambda x: x["status"] == "OK")
    i = rows["confirm"].index(x)
    for path in list(_paths(x))[:: max(1, len(list(_paths(x))) // 40)]:
        broken = _clone(rows)
        broken["confirm"][i] = _drop(x, path)
        _, bad, _ = _cmp(flow, rows=broken)
        assert any(x["signal"] in m for m in bad), path


def _reverse_all(g):
    """한 범위 네 결측 처리의 두 묶음 자리 순서를 함께 뒤집음 — 기록 안 사본은 맞고 주 기록 순서만 어긋남."""
    for k in ("base", "alt", "cost0", "cost40"):
        g["high"][k]["slots_base"].reverse()
        g["high"][k]["slots_vol"].reverse()


@pytest.mark.parametrize(
    "edit, where",
    [
        # 검증자 r1 재현 두 가지
        (lambda g: g["high"].pop("turn_base"), "성과 행 모양이 다름"),
        (lambda g: g["high"]["base"].pop("status"), "성과 행 모양이 다름"),
        # 빈 값 ↔ 형식
        (lambda g: g["high"].__setitem__("changed", 1), "성과 행 모양이 다름"),
        (lambda g: g["high"]["base"].__setitem__("ret_base", "0.1"), "성과 행 모양이 다름"),
        (lambda g: g["high"]["base"].__setitem__("cash_base", 0.0), "성과 행 모양이 다름"),
        (lambda g: g["high"]["base"].__setitem__("d", None), "성과 행 모양이 다름"),
        # 연결(모양은 맞음)
        (_reverse_all, "자리 종목이 주 기록과 다름"),
        (lambda g: g["high"].__setitem__("changed", not g["high"]["changed"]), "바뀜이 주 기록과 다름"),
        (lambda g: g["high"]["alt"].__setitem__("ret_base", g["high"]["alt"]["ret_base"] + 1e-9),
         "수익 · d 가 자리 가격과 맞지 않음"),
        (lambda g: g["high"]["base"].__setitem__("same", not g["high"]["base"]["same"]),
         "same: 자리 종목과 맞지 않음"),
    ],
)  # fmt: skip
def test_our_side_missing_or_wrong_field_is_mismatch(flow, edit, where):
    rows = _our_rows(flow)
    x = _first(
        rows,
        lambda x: x["status"] == "OK"
        and all(x["ranges"]["high"][k]["status"] == "OK" for k in ("base", "alt")),
    )
    edit(x["ranges"])
    _, bad, _ = _cmp(flow, rows=rows)
    assert any(x["signal"] in m and where in m for m in bad), bad[:3]


def test_our_status_flip_with_values_nulled_is_mismatch(flow):
    """모양은 맞게 OK → INVALID 로 바꿔도 자리 가격이 모두 있으면 어긋남(상태 ↔ 자리 연결)."""
    rows = _our_rows(flow)
    x = _first(
        rows,
        lambda x: x["status"] == "OK"
        and x["ranges"]["small"]["base"]["status"] == "OK",
    )
    e = x["ranges"]["small"]["base"]
    for k in ("cash_base", "cash_vol", "kodex"):
        del e[k]
    e.update(
        status="INVALID",
        ret_base=None,
        ret_vol=None,
        d=None,
        dd_base=None,
        dd_vol=None,
        g=None,
    )
    assert SH.row_shape(x) == [
        "small.base: 평가 불가인데 두 묶음 자리 가격이 모두 있음"
    ]
    _, bad, _ = _cmp(flow, rows=rows)
    assert any("평가 불가인데 두 묶음 자리 가격이 모두 있음" in m for m in bad), bad[:3]


def test_check_reproduces_verifier_cases_on_disk(flow, monkeypatch):
    """검증자 r1 재현 그대로 — 파일 해시를 맞춘 사본에서 check 가 MISMATCH · 종료 코드 2 가 되는 판."""
    for name, edit in (
        ("f1_turn", lambda x: x["ranges"]["high"].pop("turn_base")),
        ("f1_status", lambda x: x["ranges"]["high"]["base"].pop("status")),
    ):
        cfg = _setup(flow, monkeypatch, name)

        def go(o, edit=edit):
            edit(o["confirm"][0])

        _rewrite(cfg, "rows.json", _json(go))
        rec = CC.check(cfg, _at(50))
        assert rec["status"] == "MISMATCH"
        assert any("POC7-09 쪽 성과 행 모양이 다름" in m for m in rec["mismatches"])


def test_rows_span_list_must_match(flow):
    rows = _our_rows(flow)
    rows["extra"] = []
    _, bad, _ = _cmp(flow, rows=rows)
    assert bad == ["POC7-09 쪽 성과 파일의 구간 목록이 다름"]


# ── 제출 전 반박 검토(검증자 r1 갈래 전체) — 기록 안 연결 · 주 기록 · 탐색 구간 · 분모 · 검산 형식 ─────


def _ok_entry(rows, pred=None):
    """확인 구간에서 조건에 맞는 (행, 범위, 결측 처리 키)."""
    for x in rows["confirm"]:
        for r, g in x["ranges"].items():
            for k in ("base", "alt", "cost0", "cost40"):
                if pred(g[k], g, k):
                    return x, r, k
    raise AssertionError("조건에 맞는 칸 없음")


def _diff(e, g, k):
    return e["status"] == "OK" and not e["same"]


def _same_set(e, g, k):
    return e["status"] == "OK" and e["same"]


def _ret_only(e, g, k):
    return e["status"] == "RET_ONLY" and len(e["dd_gaps"]) >= 1


def _priced(e, g, k):
    return (
        e["status"] == "OK"
        and k == "base"
        and all("entry_px" in s for s in e["slots_vol"])
    )


def _a1(e):
    e["g"] += 0.05


def _a1_same(e):
    e["g"] = 0.03


def _a2(e):
    e["cash_base"] = 2


def _a4(e):
    e["slots_base"][1]["entry_px"] = int(e["slots_base"][1]["entry_px"])


def _a4_d(e):
    e["d"] = 0


def _a5_why(e):
    e["slots_vol"][0]["why"] = "NO_ROW_E2"


def _a5_ref(e):
    # 사유 · 날짜까지 대안 참고 평가액 꼴 — 대안이 아닌 결측 처리라서만 어긋남(재검 S10)
    e["slots_vol"][1].update(exit="REFERENCE", ref_date="2021-06-10", why="NO_ROW_E2")


def _a6_dup(e):
    e["dd_gaps"].append(list(e["dd_gaps"][0]))


def _a6_code(e):
    e["dd_gaps"][0][1] = "NOPE"


def _a6_side(e):
    e["dd_gaps"][0][0] = "vol" if e["dd_gaps"][0][0] == "base" else "base"


@pytest.mark.parametrize(
    "pred, edit, where",
    [
        (_diff, _a1, "g: 하락폭 차와 맞지 않음"),
        (_same_set, _a1_same, "g: 하락폭 차와 맞지 않음"),
        (_diff, _a2, "cash_base: 현금 자리 수와 맞지 않음"),
        (_diff, _a4, "entry_px: 형식(float)"),
        (_same_set, _a4_d, "d: 형식(float)"),
        (_priced, _a5_why, "자리 상태 · 사유 · 가격"),
        (_priced, _a5_ref, "자리 상태 · 사유 · 가격"),
        (_ret_only, _a6_dup, "dd_gaps: 자리 · 순서 · 쪽이 맞지 않음"),
        (_ret_only, _a6_code, "dd_gaps: 자리 · 순서 · 쪽이 맞지 않음"),
        (_ret_only, _a6_side, "dd_gaps: 자리 · 순서 · 쪽이 맞지 않음"),
    ],
)
def test_internal_consistency_of_our_rows(flow, pred, edit, where):
    """검토 A1 · A2 · A4 · A5 · A6 — 기록 안에서 맞춰 볼 수 있는 값이 어긋나면 모양 다름."""
    rows = _our_rows(flow)
    try:
        x, r, k = _ok_entry(rows, pred)
    except AssertionError:
        pytest.skip("합성 확인 구간에 이 상태가 없음")
    edit(x["ranges"][r][k])
    got = SH.row_shape(x)
    assert any(where in m for m in got), got
    _, bad, _ = _cmp(flow, rows=rows)
    assert any(x["signal"] in m and "성과 행 모양이 다름" in m for m in bad), bad[:3]


def test_ret_only_entry_exists_in_confirm(flow):
    rows = _our_rows(flow)
    assert _ok_entry(rows, _ret_only)


def test_turn_vol_must_match_weeks(flow):
    """검토 A3 — 교체 수는 주 기록으로 다시 센 값과 같아야 함(범위 0 ~ 3 안이어도)."""
    rows = _our_rows(flow)
    x = next(
        x for x in rows["confirm"] if (x["ranges"].get("high") or {}).get("turn_vol")
    )
    x["ranges"]["high"]["turn_vol"] = 3 - x["ranges"]["high"]["turn_vol"] or 2
    assert SH.row_shape(x) == []
    _, bad, _ = _cmp(flow, rows=rows)
    assert f"{x['signal']} high 교체 수가 주 기록으로 센 값과 다름" in bad
    x["ranges"]["high"]["turn_vol"] = -5
    assert SH.row_shape(x)


def _wk_ok(weeks):
    return next(w for w in weeks if w["span"] == "confirm" and w["status"] == "OK")


@pytest.mark.parametrize(
    "edit, where",
    [
        (lambda w: w["ranges"]["high"].pop("exp"), "ranges.high: 칸 목록"),
        (lambda w: w["ranges"]["high"]["vol"].pop("pairs"), "vol: 칸 목록"),
        (
            lambda w: w["ranges"]["small"]["vol"]["pairs"][0].pop("why"),
            "pairs[0]: 칸 목록",
        ),
        (lambda w: w.__setitem__("extra", 1), "주: 칸 목록"),
        (lambda w: w["ranges"]["high"].__setitem__("extra", 1), "ranges.high: 칸 목록"),
        (lambda w: w["ranges"]["high"]["vol"].__setitem__("extra", 1), "vol: 칸 목록"),
        (
            lambda w: w["ranges"]["high"]["vol"].__setitem__("changed", 1),
            "changed: 형식(bool)",
        ),
        (lambda w: w["ranges"]["small"]["vol"]["picks"].reverse(), "vol: 목록"),
    ],
)
def test_our_weeks_strict_shape(flow, edit, where):
    """검토 B2 — 우리 주 기록의 빠진 칸 · 더한 칸 · 연결 어긋남도 AC1 어긋남."""
    weeks = _our_weeks(flow)
    w = _wk_ok(weeks)
    edit(w)
    got = SH.week_shape(w, flow["cfg"].spans)
    assert any(where in m for m in got), got
    _, bad, _ = _cmp(flow, weeks=weeks)
    assert any("주 기록" in m and "모양이 다름" in m for m in bad), bad[:3]


@pytest.mark.parametrize("junk", [3, {"signal": "2021-07-02"}])
def test_our_weeks_odd_element_is_mismatch_not_filtered(flow, junk):
    weeks = _our_weeks(flow) + [junk]
    _, bad, _ = _cmp(flow, weeks=weeks)
    assert any("POC7-09 쪽 주 기록" in m and "모양이 다름" in m for m in bad), bad[:3]


def test_reference_week_extra_field_is_mismatch(flow):
    ref_w = _clone(flow["ref_weeks"])
    ref_w[0]["extra"] = 1
    _, bad, _ = CC.compare_ref(
        _our_weeks(flow), _our_rows(flow), ref_w, flow["ref_rows"], flow["cfg"].spans
    )
    assert any("기준 주 기록 모양이 다름" in m for m in bad), bad[:3]


def test_explore_rows_are_read_strictly_too(flow):
    """검토 B3 — 탐색 구간 성과 행도 엄격 모양 · 목록 대조."""
    rows = _our_rows(flow)
    x = next(x for x in rows["explore"] if x["status"] == "OK")
    del x["ranges"]["high"]["turn_base"]
    _, bad, _ = _cmp(flow, rows=rows)
    assert any(x["signal"] in m and "성과 행 모양이 다름" in m for m in bad), bad[:3]
    rows = _our_rows(flow)
    rows["explore"] = [{"junk": 1}]
    _, bad, _ = _cmp(flow, rows=rows)
    assert "explore 성과 행 목록이 주 기록과 다름" in bad


def test_counts_extra_key_is_mismatch(flow, monkeypatch):
    """검토 B5 — 확인 구간 분모 칸 목록까지 대조."""
    from tests.test_poc7_09_flow import _relock

    cfg = _setup(flow, monkeypatch, "counts_extra")

    def more(o):
        o["counts"]["weeks"]["confirm"]["foo"] = 1

    _relock(cfg, more)
    rec = CC.check(cfg, _at(51))
    assert "확인 구간 분모 칸 목록이 다름" in rec["mismatches"]


def test_reference_slot_shape_allowed_only_in_alt():
    sl = {"code": "A", "entry": "OK", "exit": "REFERENCE", "why": "NO_ROW_E2"}
    sl.update(entry_px=100.0, exit_px=99.0, ref_date="2021-06-10")
    assert SH.slot_shape(sl, True, "x") == []
    assert SH.slot_shape(sl, False, "x") == ["x: 자리 상태 · 사유 · 가격"]
    cash = {
        "code": "A",
        "entry": "UNKNOWN",
        "exit": None,
        "why": "NO_ROW_E1",
        "value": "CASH",
    }
    assert SH.slot_shape(cash, True, "x") == []
    assert SH.slot_shape(cash, False, "x") == ["x: 자리 상태 · 사유 · 가격"]
