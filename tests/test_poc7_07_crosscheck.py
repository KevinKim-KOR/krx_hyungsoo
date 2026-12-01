"""POC7-07 AC1 대조(app/candidate_rolling/crosscheck.py) 시험 — r1 ~ r5 검증자 정정 포함.

test_poc7_07_rolling.py 에서 옮김(r5 · 시험 파일 줄 수 · 모듈과 같은 단위). 합성 흐름 `flow` · 도우미는 그 파일 것을 쓴다.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from app.candidate_rolling import crosscheck as CC
from app.candidate_rolling import records as RR
from app.candidate_rolling import study as ST
from app.candidate_rolling.protocol import BASE, DEFAULT, REF, CheckRequired, Config
from tests.test_poc7_07_rolling import _at, _copy, _json_edit, _rewrite, build_flow


@pytest.fixture(scope="module")
def flow(tmp_path_factory):
    return build_flow(tmp_path_factory.mktemp("p707cc").resolve())


def test_check_refuses_changed_locked_weeks(flow):
    cfg = _copy(flow, "chk", "out")
    fs = RR.DiskFS(cfg.root)
    lid, _ = RR.latest_lock(fs)
    p = cfg.root / "locks" / lid / "weeks.json"
    p.write_bytes(p.read_bytes().replace(b"\n", b" \n", 1))
    with pytest.raises(CheckRequired, match="주 기록 파일 해시"):
        CC.check(cfg, _at(15))


def test_check_counts_difference_is_mismatch(flow, monkeypatch):
    from app.candidate_scoring import protocol as P5

    cfg = _copy(flow, "chk_counts", "out")
    monkeypatch.setattr(CC, "_reference", lambda cfg: ([], [], {}))
    monkeypatch.setattr(CC, "compare_ref", lambda *a: (3, []))
    conf = RR.latest_lock(RR.DiskFS(cfg.root))[1]["counts"]["weeks"]["confirm"]
    k = next(x for x in conf if x not in ("high", "small"))
    monkeypatch.setattr(P5, "EXPECTED", {"confirm": {k: conf[k]}})
    ok = CC.check(cfg, _at(30))
    assert ok["status"] == "MATCH" and ok["checked"] == 4
    monkeypatch.setattr(P5, "EXPECTED", {"confirm": {k: "다름"}})
    bad = CC.check(cfg, datetime(2020, 1, 1, tzinfo=timezone.utc))
    assert bad["status"] == "MISMATCH"
    assert bad["mismatches"] == [f"확인 구간 분모 다름: {k}"] and bad["id"] > ok["id"]


@pytest.mark.parametrize("bad", ["missing", "json", "weeks_form"])
def _ref_files(**over) -> dict[str, bytes]:
    """서로 연결이 맞는 쓰기 형식의 기준 파일 네 개(합성) — over 로 한 파일을 바꾸되, 그 파일을 가리키는 해시는
    다시 맞춘다(검증자 재현처럼 해시까지 맞춘 위조 · 바꾼 칸 하나만 연결 검사에 걸리게)."""
    from app.entry_timing.protocol import dumps

    def made(key: str, obj):
        v = over.get(key.replace(".", "_"), ...)
        if v is ...:
            return dumps(obj)
        if callable(v):
            v(obj)
            return dumps(obj)
        return v  # 바이트 그대로(또는 None = 없는 파일)

    weeks = made("weeks.json", [])
    rows = made("rows.json", [])
    lock = made("lock.json", {"id": REF["lock"], "weeks_sha256": RR.sha(weeks or b"")})
    run = made(
        "run.json",
        {
            "id": REF["run"],
            "lock": REF["lock"],
            "status": "OK",
            "lock_sha256": RR.sha(lock or b""),
            "files": {"rows.json": RR.sha(rows or b"")},
        },
    )
    return {"lock.json": lock, "run.json": run, "weeks.json": weeks, "rows.json": rows}


def _fake_reference(monkeypatch, files: dict, pin: bool = True) -> None:
    """기준 폴더 흉내 — pin = 고정 해시를 이 파일들의 해시로 바꿈(아니면 실제 고정 해시 그대로)."""
    from app.candidate_scoring import records as RS5

    class FakeFS:
        def __init__(self, root):
            pass

        def read(self, rel):
            name = rel.rsplit("/", 1)[-1]
            if files.get(name) is None:
                raise FileNotFoundError(rel)
            return files[name]

    monkeypatch.setattr(RS5, "DiskFS", FakeFS)
    if pin:
        sha = {k: RR.sha(v) for k, v in files.items() if v is not None}
        monkeypatch.setattr(CC, "REF_SHA", {**CC.REF_SHA, **sha})


def _cfg(tmp_path) -> Config:
    return Config(root=tmp_path / "r", ref_root=tmp_path / "ref")


@pytest.mark.parametrize(
    "files, pin, want",
    [
        (_ref_files(), True, None),
        (_ref_files(), False, "고정한 판과 다름"),
        (_ref_files(rows_json=None), True, "기준 파일을 읽을 수 없음: rows.json"),
        (_ref_files(rows_json=b"{not json"), True, "해석할 수 없음"),
        (_ref_files(weeks_json=b"[ ]\n"), True, "해석할 수 없음"),
        (_ref_files(run_json=lambda r: r.update(id="20261128T004406Z_00000000")), True, "id"),
        (_ref_files(run_json=lambda r: r.update(lock="20261128T004257Z_00000000")), True, "id"),
        (_ref_files(lock_json=lambda r: r.update(id="20261128T004257Z_00000000")), True, "id"),
        (_ref_files(run_json=lambda r: r.update(status="FAILED")), True, "상태"),
        (_ref_files(run_json=lambda r: r.update(lock_sha256="0" * 64)), True, "잠금 연결"),
        (_ref_files(run_json=lambda r: r["files"].update({"rows.json": "0" * 64})), True, "파일 해시"),
        (_ref_files(lock_json=lambda r: r.update(weeks_sha256="0" * 64)), True, "파일 해시"),
    ],
    ids=[
        "ok", "not_pinned", "missing", "json", "weeks_form", "run_id", "run_lock",
        "lock_id", "failed", "lock_sha", "rows_sha", "weeks_sha",
    ],
)  # fmt: skip
def test_reference_is_the_pinned_run_with_matching_links(
    tmp_path, monkeypatch, files, pin, want
):
    """r6 F12 — 기준 = 고정 해시의 네 파일 · 그 바이트의 id · 잠금 연결 · 상태 · 해시(고정 해시를 바꿔도 연결 검사)."""
    _fake_reference(monkeypatch, files, pin)
    if want is None:
        got = CC._reference(_cfg(tmp_path))
        assert got[0] == [] and got[1] == []
        assert set(got[2]) == {
            "lock_sha256",
            "run_sha256",
            "weeks_sha256",
            "rows_sha256",
        }
        assert not set(got[2]) & set(
            REF
        )  # 대조 기록에서 기준 잠금 · 실행 id 를 덮지 않음
        return
    with pytest.raises(CheckRequired, match=want):
        CC._reference(_cfg(tmp_path))


def test_reference_dup_status_is_not_written_form(tmp_path, monkeypatch):
    """r5 F10 — 실행 기록 상태 칸 겹침(FAILED 뒤 OK) = 쓰기 형식 아님(고정 해시를 그 바이트로 바꿔도)."""
    files = _ref_files()
    files["run.json"] = files["run.json"].replace(
        b' "status": "OK"', b' "status": "FAILED",\n "status": "OK"', 1
    )
    assert json.loads(files["run.json"])["status"] == "OK"
    _fake_reference(monkeypatch, files)
    with pytest.raises(CheckRequired, match="해석할 수 없음"):
        CC._reference(_cfg(tmp_path))


def test_real_reference_pins_are_the_measured_files():
    """고정 해시 = 실측 값(실제 POC7-05 기준 폴더가 있으면 그 파일과 같은지 · 읽기만)."""
    from pathlib import Path

    from app.candidate_rolling.protocol import Config as C

    root = Path(C().ref_root)
    paths = CC._ref_paths(REF["lock"], REF["run"])
    if not all((root / p).is_file() for p in paths.values()):
        pytest.skip("실제 POC7-05 기준 폴더 없음")
    for name, rel in paths.items():
        assert RR.sha((root / rel).read_bytes()) == CC.REF_SHA[name], name


def _ref_like(weeks: list[dict], rs: list[dict]) -> tuple[list[dict], list[dict]]:
    """합성 흐름의 주 기록 · 행을 POC7-05 기준 기록 꼴로(evaluate.pair 상태별 칸 · 1개월 · 50:50 후보 상세만)."""
    import copy

    from app.candidate_rolling.protocol import KEYS

    ref_weeks = []
    for w in (w for w in weeks if w["span"] == "confirm"):
        rw = {k: copy.deepcopy(w[k]) for k in CC.WEEK_KEYS if k in w}
        rw["ranges"] = {}
        for r, g in w.get("ranges", {}).items():
            b = {k: copy.deepcopy(g[k]) for k in CC.RANGE_KEYS if k in g}
            if g["status"] == "OK":
                need = set(g["base"]) | set(g["exp"][DEFAULT])
                b["exp"] = {DEFAULT: list(g["exp"][DEFAULT])}
                b["picks"] = {c: copy.deepcopy(g["picks"][c]) for c in need}
            rw["ranges"][r] = b
        ref_weeks.append(rw)
    turns = {
        key: {x["signal"]: x for x in ST.shaped(rs, DEFAULT, BASE, key, pair=True)}
        for key in KEYS
    }
    ref_rows = []
    for x in rs:
        s = x["signal"]
        rx = {"signal": s, "status": x["status"], "sub": x["sub"], "ranges": {}}
        for r, g in x["ranges"].items():
            per: dict = {}
            for key in KEYS:
                if g["status"] != "OK":
                    per[key] = {
                        "status": g["status"],
                        "ret_base": None,
                        "ret_exp": None,
                        "d": None,
                    }
                    continue
                k = g[key]
                ok = k["ret"][BASE] is not None and k["ret"][DEFAULT] is not None
                e = {
                    "status": "OK" if ok else "INVALID",
                    "ret_base": k["ret"][BASE] if ok else None,
                    "ret_exp": k["ret"][DEFAULT] if ok else None,
                    "d": turns[key][s]["ranges"][r][key]["d"],
                    "same": set(g["picks"][BASE]) == set(g["picks"][DEFAULT]),
                    "slots_base": copy.deepcopy(k["slots"][BASE]),
                    "slots_exp": copy.deepcopy(k["slots"][DEFAULT]),
                }
                if ok:
                    e["kodex"] = k["kodex"]
                per[key] = e
            t = turns["base"][s]["ranges"][r]
            per["turn_base"], per["turn_exp"] = t["turn_base"], t["turn_exp"]
            rx["ranges"][r] = per
        ref_rows.append(rx)
    return ref_weeks, ref_rows


def _flow_records(flow) -> tuple[list[dict], list[dict]]:
    fs = RR.DiskFS(flow["cfg"].root)
    snap = RR.snapshot(fs, RR.latest_lock(fs)[0])
    return RR.load(snap, "weeks.json"), RR.load(snap, "rows.json")


def _ok_entry(rows: list[dict]) -> tuple[int, str]:
    for i, x in enumerate(rows):
        for r, p in x["ranges"].items():
            if p["base"]["status"] == "OK":
                return i, r
    raise AssertionError("OK 성과 칸 없음")


def _drop_pick(ws: list[dict], rows: list[dict]) -> None:
    for w in ws:
        for b in w["ranges"].values():
            if b.get("status") == "OK":
                del b["picks"][b["base"][0]]
                return
    raise AssertionError("OK 범위 없음")


def _drop(key: str):
    def go(ws, rows):
        i, r = _ok_entry(rows)
        del rows[i]["ranges"][r][key]

    return go


def _drop_field(field: str):
    def go(ws, rows):
        i, r = _ok_entry(rows)
        del rows[i]["ranges"][r]["base"][field]

    return go


def _flip_same(ws, rows):
    i, r = _ok_entry(rows)
    e = rows[i]["ranges"][r]["base"]
    e["same"] = not e["same"]


def _break_entry(ws, rows):
    i, r = _ok_entry(rows)
    rows[i]["ranges"][r]["base"] = None


@pytest.mark.parametrize(
    "edit, want",
    [
        (lambda ws, rows: rows.pop(), "성과 행 목록이 다름"),
        (lambda ws, rows: rows.clear(), "성과 행 목록이 다름"),
        (lambda ws, rows: rows.append(dict(rows[0])), "성과 행 목록이 다름"),
        (lambda ws, rows: ws.pop(), "신호 주 목록이 다름"),
        (lambda ws, rows: rows[0]["ranges"].pop("small"), "행 범위 목록"),
        (lambda ws, rows: ws[0]["ranges"].pop("small"), "범위 목록"),
        (_drop("alt"), "성과 칸 목록"),
        (_drop("turn_exp"), "성과 칸 목록"),
        (_drop_field("kodex"), "칸 목록"),
        (_drop_field("same"), "칸 목록"),
        (_flip_same, "수익 · 자리"),
        (_drop_pick, "후보 상세"),
        (_break_entry, "대조할 수 없음"),
    ],
    ids=[
        "row", "rows", "dup", "week", "row_range", "week_range", "alt",
        "turn", "kodex", "same_field", "same", "pick", "broken",
    ],
)  # fmt: skip
def test_compare_ref_needs_every_reference_row_and_field(flow, edit, want):
    weeks, rows = _flow_records(flow)
    ref_weeks, ref_rows = _ref_like(weeks, rows)
    n0, bad0 = CC.compare_ref(weeks, rows, ref_weeks, ref_rows)
    assert bad0 == [] and n0 > 0  # 빠짐없는 기준 = 일치
    edit(ref_weeks, ref_rows)
    _, bad = CC.compare_ref(weeks, rows, ref_weeks, ref_rows)
    assert any(want in m for m in bad), bad[:5]


def test_check_mismatch_when_reference_rows_missing(flow, monkeypatch):
    from app.candidate_scoring import protocol as P5

    cfg = _copy(flow, "chk_rows", "out")
    weeks, rows = _flow_records(flow)
    ref_weeks, ref_rows = _ref_like(weeks, rows)
    monkeypatch.setattr(P5, "EXPECTED", None)
    monkeypatch.setattr(CC, "_reference", lambda cfg: (ref_weeks, ref_rows, {}))
    assert CC.check(cfg, _at(56))["status"] == "MATCH"
    monkeypatch.setattr(CC, "_reference", lambda cfg: (ref_weeks, ref_rows[:-1], {}))
    got = CC.check(cfg, _at(57))
    assert (
        got["status"] == "MISMATCH"
        and "확인 구간 성과 행 목록이 다름" in got["mismatches"]
    )
    monkeypatch.setattr(CC, "_reference", lambda cfg: (ref_weeks, [], {}))
    assert CC.check(cfg, _at(58))["status"] == "MISMATCH"


def test_same_key_treats_missing_field_as_different():
    assert CC._same_key({"k": None}, {"k": None}, "k")
    assert not CC._same_key({"k": None}, {}, "k")  # 빠진 칸 ≠ None
    assert not CC._same_key({}, {"k": None}, "k")
    assert CC._same_key({}, {}, "k")


def _dup_my_week(weeks, rows):
    weeks.append(dict(next(w for w in weeks if w["span"] == "confirm")))


@pytest.mark.parametrize(
    "edit_mine, edit_ref, want",
    [
        (_dup_my_week, None, "POC7-07 쪽 확인 구간 주가 겹침"),
        (lambda ws, rs: rs.append(dict(rs[1])), None, "POC7-07 쪽 성과 행이 겹침"),
        (
            lambda ws, rs: rs.pop(),
            None,
            "POC7-07 쪽 성과 행 목록이 확인 구간 주와 다름",
        ),
        (
            lambda ws, rs: rs.append(dict(rs[1])),
            lambda rws, rrs: rrs.append(dict(rrs[1])),
            "기준 성과 행이 겹침",
        ),
        (
            None,
            lambda rws, rrs: rrs[0].update(signal=[rrs[0]["signal"]]),
            "신호 주 모양",
        ),
        (None, lambda rws, rrs: rws[0].update(signal=None), "신호 주 모양"),
        (lambda ws, rs: ws.append([1]), None, "POC7-07 쪽 기록 모양이 다름"),
    ],
    ids=[
        "my_week",
        "my_row",
        "my_rows_short",
        "both_dup",
        "ref_signal_list",
        "ref_week_none",
        "my_not_dict",
    ],
)
def test_compare_ref_catches_duplicates_on_both_sides(flow, edit_mine, edit_ref, want):
    weeks, rows = _flow_records(flow)
    ref_weeks, ref_rows = _ref_like(weeks, rows)
    weeks, rows = [dict(w) for w in weeks], [dict(x) for x in rows]
    if edit_mine:
        edit_mine(weeks, rows)
    if edit_ref:
        edit_ref(ref_weeks, ref_rows)
    _, bad = CC.compare_ref(weeks, rows, ref_weeks, ref_rows)  # 예외로 끝나지 않음
    assert any(want in m for m in bad), bad[:5]


def test_compare_ref_reference_not_a_list_is_mismatch(flow):
    weeks, rows = _flow_records(flow)
    ref_weeks, ref_rows = _ref_like(weeks, rows)
    _, bad = CC.compare_ref(weeks, rows, ref_weeks, {"x": ref_rows})
    assert bad == ["기준 기록 모양이 다름(목록 아님)"]


@pytest.mark.parametrize("what", ["rows", "weeks"])
def test_check_mismatch_when_our_side_duplicates(flow, monkeypatch, what):
    """검증자 재현 — 우리 쪽 파일 · 해시를 서로 맞게 바꾼 판(기준 기록은 그대로)."""
    from app.candidate_scoring import protocol as P5
    from app.entry_timing.protocol import dumps

    weeks, rows = _flow_records(flow)
    ref = _ref_like(weeks, rows)
    monkeypatch.setattr(P5, "EXPECTED", None)
    monkeypatch.setattr(CC, "_reference", lambda cfg: (*ref, {}))
    cfg = _copy(flow, "dup_" + what, "out")
    lid, _ = RR.latest_lock(RR.DiskFS(cfg.root))
    if what == "rows":
        _rewrite(cfg, "rows.json", _json_edit(lambda rs: rs.append(dict(rs[1]))))
        want = "POC7-07 쪽 성과 행이 겹침"
    else:
        d = cfg.root / "locks" / lid
        ws = json.loads((d / "weeks.json").read_bytes())
        ws.append(dict(next(w for w in ws if w["span"] == "confirm")))
        (d / "weeks.json").write_bytes(dumps(ws))
        lk = json.loads((d / "lock.json").read_bytes())
        lk["weeks_sha256"] = RR.sha(dumps(ws))
        (d / "lock.json").write_bytes(dumps(lk))
        rec = json.loads((d / "run" / "run.json").read_bytes())
        rec["lock_sha256"] = RR.sha(dumps(lk))
        (d / "run" / "run.json").write_bytes(dumps(rec))
        want = "POC7-07 쪽 확인 구간 주가 겹침"
    got = CC.check(cfg, _at(59))
    assert got["status"] == "MISMATCH" and want in got["mismatches"], got["mismatches"][
        :5
    ]


# ── 검증자 r5 F11(2026-12-01) — 근거를 읽은 뒤에는 늘 대조 기록(모양 오류 = 어긋남) ─────────


def _drop_first_picks(rs: list) -> None:
    x = next(x for x in rs if x["ranges"])
    del x["ranges"]["high"]["picks"]


def _check_with_ref(flow, monkeypatch, name: str):
    from app.candidate_scoring import protocol as P5

    weeks, rows = _flow_records(flow)
    ref = _ref_like(weeks, rows)
    monkeypatch.setattr(P5, "EXPECTED", None)
    monkeypatch.setattr(CC, "_reference", lambda cfg: (*ref, {}))
    return _copy(flow, name, "out"), rows


def test_check_records_row_missing_field_as_mismatch(flow, monkeypatch):
    """검증자 재현 — 우리 성과 행 첫 행의 후보 칸(picks)만 뺀 판(해시까지 맞춤) → 그 행을 적은 불일치 기록."""
    cfg, rows = _check_with_ref(flow, monkeypatch, "f11_picks")
    s = next(x for x in rows if x["ranges"])["signal"]
    _rewrite(cfg, "rows.json", _json_edit(_drop_first_picks))
    got = CC.check(cfg, _at(40))
    assert got["status"] == "MISMATCH"
    assert any(
        m.startswith(f"{s} POC7-07 쪽 성과 행 모양이 다름") for m in got["mismatches"]
    )
    assert not any(  # 같은 행을 '대조할 수 없음' 으로 한 번 더 세지 않음
        m.startswith(f"{s} 성과 행을 대조할 수 없음") for m in got["mismatches"]
    )
    assert (cfg.root / "checks" / f"{got['id']}.json").is_file()  # 기록이 남음
    nxt = rows[[x["signal"] for x in rows].index(s) + 1]["signal"]
    assert not any(m.startswith(f"{nxt} ") for m in got["mismatches"]), got[
        "mismatches"
    ]


def test_check_records_lock_counts_shape_as_mismatch(flow, monkeypatch):
    from app.candidate_scoring import protocol as P5
    from app.entry_timing.protocol import dumps

    cfg, _ = _check_with_ref(flow, monkeypatch, "f11_counts")
    monkeypatch.setattr(P5, "EXPECTED", {"confirm": {"weeks": 1}})
    lid, _ = RR.latest_lock(RR.DiskFS(cfg.root))
    d = cfg.root / "locks" / lid
    lk = json.loads((d / "lock.json").read_bytes())
    lk["counts"]["weeks"] = {}  # 확인 구간 분모 칸 없음(잠금 형식 검사는 통과)
    (d / "lock.json").write_bytes(dumps(lk))
    rec = json.loads((d / "run" / "run.json").read_bytes())
    rec["lock_sha256"] = RR.sha(dumps(lk))
    (d / "run" / "run.json").write_bytes(dumps(rec))
    got = CC.check(cfg, _at(41))
    assert got["status"] == "MISMATCH" and any(
        "분모 칸 모양" in m for m in got["mismatches"]
    )


def test_check_records_compare_error_as_mismatch(flow, monkeypatch):
    cfg, _ = _check_with_ref(flow, monkeypatch, "f11_guard")

    def boom(*a):
        raise KeyError("x")

    monkeypatch.setattr(CC, "compare_ref", boom)
    got = CC.check(cfg, _at(42))
    assert got["status"] == "MISMATCH" and got["mismatches"][0].startswith(
        "대조 중 모양 오류"
    )
    assert (cfg.root / "checks" / f"{got['id']}.json").is_file()


# ── 검증자 r6 F13(2026-12-01) — 실수로 바꿀 수 없는 큰 수 · 빠진 행 다음 주 ─────────


def test_close_treats_overflow_and_non_numbers_as_different():
    assert CC._close(1.0, 1.0 + 1e-13) and CC._close(None, None)
    assert not CC._close(10**400, 1.0)  # OverflowError 가 아니라 '다름'
    assert not CC._close(1.0, 10**400)
    assert not CC._close(True, 1.0) and not CC._close("1", 1.0)


def test_compare_ref_reference_huge_number_is_mismatch(flow):
    weeks, rows = _flow_records(flow)
    ref_weeks, ref_rows = _ref_like(weeks, rows)
    i, r = _ok_entry(ref_rows)
    ref_rows[i]["ranges"][r]["base"]["ret_base"] = 10**400
    _, bad = CC.compare_ref(weeks, rows, ref_weeks, ref_rows)  # 예외로 끝나지 않음
    assert any(
        m.startswith(ref_rows[i]["signal"]) and "수익 · 자리" in m for m in bad
    ), bad[:5]


def test_check_records_our_huge_number_as_mismatch(flow, monkeypatch):
    """우리 성과 행 수익을 실수로 바꿀 수 없는 큰 수로(해시까지 맞춤) → 대조 기록이 남는 불일치."""
    cfg, rows = _check_with_ref(flow, monkeypatch, "f13_big")

    def big(rs):
        x = next(x for x in rs if x["ranges"])
        x["ranges"]["high"]["base"]["ret"][DEFAULT] = 10**400

    _rewrite(cfg, "rows.json", _json_edit(big))
    got = CC.check(cfg, _at(43))
    assert got["status"] == "MISMATCH" and got["mismatches"]
    assert (cfg.root / "checks" / f"{got['id']}.json").is_file()


# ── r6 제출 전 반박 검토(2026-12-01) — 형식까지 · 후보 목록 · 범위별 분모 · 순서 · 범위 밖 칸 ─────────


def _confirm(ws: list) -> dict:
    return next(w for w in ws if w.get("span") == "confirm")


def _as_float(obj: dict, k: str) -> None:
    assert type(obj[k]) is int, (k, obj[k])
    obj[k] = float(obj[k])


def _ok_range(rows: list) -> tuple[int, str]:
    for i, x in enumerate(rows):
        for r, g in x["ranges"].items():
            if g["status"] == "OK":
                return i, r
    raise AssertionError("OK 범위 없음")


def _replace_pick(W, R, RW, RR_):
    i, r = _ok_range(R)
    R[i]["ranges"][r]["picks"][BASE][0] = "999999"


def _reverse_picks(W, R, RW, RR_):
    i, r = _ok_range(R)
    R[i]["ranges"][r]["picks"][BASE].reverse()


def _turn_float(W, R, RW, RR_):
    for x in RR_:
        for per in x["ranges"].values():
            if type(per["turn_base"]) is int:
                per["turn_base"] = float(per["turn_base"])
                return
    raise AssertionError("정수 교체 칸 없음")


def _ref_pick_float(W, R, RW, RR_):
    for w in RW:
        for b in w["ranges"].values():
            if b.get("status") == "OK":
                pick = next(iter(b["picks"].values()))
                k = next(k for k, v in pick.items() if type(v) is int)
                pick[k] = float(pick[k])
                return
    raise AssertionError("정수 후보 상세 칸 없음")


def _swap(xs: list) -> None:
    xs[0], xs[1] = xs[1], xs[0]


@pytest.mark.parametrize(
    "edit, want",
    [
        (lambda W, R, RW, RR_: _as_float(_confirm(W), "n_pop"), "n_pop"),
        (lambda W, R, RW, RR_: _as_float(RW[0], "n_pop"), "n_pop"),
        (lambda W, R, RW, RR_: _as_float(R[0], "sub"), "행 상태 · 기간"),
        (_turn_float, "교체"),
        (_ref_pick_float, "후보 상세"),
        (_replace_pick, "성과 행 후보가 주 기록과 다름"),
        (_reverse_picks, "성과 행 후보가 주 기록과 다름"),
        (lambda W, R, RW, RR_: _swap(RR_), "성과 행 순서가 다름"),
        (lambda W, R, RW, RR_: _swap(RW), "신호 주 순서가 다름"),
    ],
    ids=["our_int_float", "ref_int_float", "row_sub", "turn", "ref_pick_float", "pick",
         "pick_order",
         "ref_rows_order", "ref_weeks_order"],
)  # fmt: skip
def test_compare_ref_types_picks_and_order(flow, edit, want):
    import copy

    weeks, rows = _flow_records(flow)
    ref_weeks, ref_rows = _ref_like(weeks, rows)
    weeks, rows = copy.deepcopy(weeks), copy.deepcopy(rows)
    edit(weeks, rows, ref_weeks, ref_rows)
    _, bad = CC.compare_ref(weeks, rows, ref_weeks, ref_rows)
    assert any(want in m for m in bad), bad[:5]


def test_compare_ref_our_weeks_order(flow):
    import copy

    weeks, rows = _flow_records(flow)
    ref_weeks, ref_rows = _ref_like(weeks, rows)
    weeks = copy.deepcopy(weeks)
    idx = [i for i, w in enumerate(weeks) if w["span"] == "confirm"][:2]
    weeks[idx[0]], weeks[idx[1]] = weeks[idx[1]], weeks[idx[0]]
    _, bad = CC.compare_ref(weeks, rows, ref_weeks, ref_rows)
    assert "확인 구간 신호 주 순서가 다름" in bad, bad[:5]


def test_compare_ref_ignores_fields_outside_confirm_span(flow):
    """확인 구간 밖 주의 칸은 AC1 범위 밖 — 빠져도 멈추거나 주를 모르는 불일치를 내지 않음(검산이 바이트로 봄)."""
    import copy

    weeks, rows = _flow_records(flow)
    ref_weeks, ref_rows = _ref_like(weeks, rows)
    weeks = copy.deepcopy(weeks)
    del next(w for w in weeks if w["span"] != "confirm")["span"]
    n, bad = CC.compare_ref(weeks, rows, ref_weeks, ref_rows)
    assert bad == [] and n > 0


@pytest.mark.parametrize("case", ["weeks_float", "high_changed"])
def test_check_counts_compare_all_eleven_with_types(flow, monkeypatch, case):
    from app.candidate_scoring import protocol as P5

    cfg, _ = _check_with_ref(flow, monkeypatch, "counts_" + case)
    conf = RR.latest_lock(RR.DiskFS(cfg.root))[1]["counts"]["weeks"]["confirm"]
    want = {k: v for k, v in conf.items()}
    monkeypatch.setattr(P5, "EXPECTED", {"confirm": want})
    assert (
        CC.check(cfg, _at(44))["status"] == "MATCH"
    )  # 11칸(범위별 안쪽 포함) 모두 같음
    if case == "weeks_float":
        want = {**want, "weeks": float(want["weeks"])}
        key = "weeks"
    else:
        r = next(k for k, v in want.items() if isinstance(v, dict))
        inner = dict(want[r])
        k0 = next(iter(inner))
        inner[k0] = "다름"
        want = {**want, r: inner}
        key = r
    monkeypatch.setattr(P5, "EXPECTED", {"confirm": want})
    got = CC.check(cfg, _at(45))
    assert (
        got["status"] == "MISMATCH"
        and f"확인 구간 분모 다름: {key}" in got["mismatches"]
    )
