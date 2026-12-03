"""POC7-09 기록 흐름 · 시간 순서 · 사전 등록 · 당시 코드 보관 · 독립 검산 대조 · 명령(합성 봉인 DB · 라이브 DB 안 엶)."""

from __future__ import annotations

import dataclasses
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pytest

from app.candidate_volatility import flow as FL
from app.candidate_volatility import protocol as P
from app.candidate_volatility import records as RR
from app.candidate_volatility import study as ST
from app.candidate_volatility import verify as VF
from app.candidate_volatility.protocol import CheckRequired, Config
from app.entry_timing.protocol import dumps
from tests import _krx_fixture as KF

NOW = datetime(2026, 12, 2, tzinfo=timezone.utc)
REPO = Path(__file__).resolve().parents[1]


def _at(minute: int) -> datetime:
    return NOW.replace(minute=minute)


def _sealed(tmp: Path, name: str = "sealed.sqlite", bump_from: int | None = None):
    """합성 봉인 DB — 무거래 날 · 보유 중 빈 날 · 상장 폐지 종목을 넣는다.

    bump_from = 그 위치 이후 가격만 바꾼 판(시간 순서 시험)."""
    dates = KF.trading_dates(260, start=20210104)
    rng = np.random.default_rng(7)
    specs = {"069500": ("KODEX 200", 0.0003, 0.012)}
    for k in range(60):
        specs[f"T{k:05d}"] = (
            f"TEST {k}",
            rng.normal(0, 0.002),
            (0.004, 0.008, 0.016)[k % 3],
        )
    maps = []
    for code, (nm, drift, sd) in specs.items():
        r = drift + rng.normal(0, sd, len(dates))
        if bump_from is not None:
            r[bump_from:] += np.random.default_rng(hash(code) % 1000).normal(
                0, 0.03, len(dates) - bump_from
            )
        closes = list(np.round(10000 * np.cumprod(1 + r), 0))
        vols = [
            0 if (code.endswith("7") and i % 9 == 4) else 1000
            for i in range(len(dates))
        ]
        keep = list(range(len(dates)))
        if code.endswith("3") and code != "069500":
            keep = [i for i in keep if i % 23 != 11]  # 보유 중 빈 날
        if code == "T00058":
            keep = [i for i in keep if i < 200]  # 상장 폐지
        maps.append(
            KF.series_rows(
                code,
                [dates[i] for i in keep],
                [closes[i] for i in keep],
                volumes=[vols[i] for i in keep],
                name=nm,
            )
        )
    db = tmp / name
    return db, KF.build_sealed_db(db, KF.rows_by_date(*maps))


def make_cfg(tmp: Path, root: Path, **kw) -> Config:
    db, content = _sealed(tmp, **kw)
    return Config(
        db=db,
        file_sha=None,
        content_sha=content,
        root=root,
        ref_root=tmp / "ref",
        spans={
            "explore": ("2021-01-01", "2021-05-31"),
            "confirm": ("2021-06-01", "2021-12-17"),
        },
        subs=(
            ("2021-06-01", "2021-08-15"),
            ("2021-08-16", "2021-10-31"),
            ("2021-11-01", "2021-12-17"),
        ),
        expected=None,
    )


def build_flow(tmp: Path) -> dict:
    """합성 봉인 DB 로 count → lock → run → verify 한 판(이 파일 · AC1 대조 시험 파일이 같이 씀)."""
    cfg = make_cfg(tmp, tmp / "out")
    cnt = FL.count(cfg, _at(0))
    cfg = dataclasses.replace(cfg, expected=cnt["counts"])
    out = {"cfg": cfg, "tmp": tmp, "count": cnt, "lock": FL.lock(cfg, _at(1))}
    shutil.copytree(cfg.root, tmp / "pre_run")
    out["run"] = FL.run(cfg, _at(2))
    out["verify"] = VF.verify(cfg, _at(3))
    return out


@pytest.fixture(scope="module")
def flow(tmp_path_factory):
    return build_flow(tmp_path_factory.mktemp("p709").resolve())


def _copy(flow, name: str, src: str = "out") -> Config:
    dst = flow["tmp"] / name
    shutil.copytree(flow["cfg"].root if src == "out" else flow["tmp"] / src, dst)
    return dataclasses.replace(flow["cfg"], root=dst)


def _run_dir(cfg: Config) -> Path:
    lid, _ = RR.latest_lock(RR.DiskFS(cfg.root))
    return cfg.root / "locks" / lid / "run"


def _rewrite(cfg: Config, name: str, edit) -> None:
    """검증자 재현과 같은 판 — 결과 파일을 바꾸고 실행 기록의 그 해시도 함께 바꿈(해시 검사로는 못 잡음)."""
    d = _run_dir(cfg)
    raw = edit((d / name).read_bytes())
    (d / name).write_bytes(raw)
    rec = json.loads((d / "run.json").read_bytes())
    rec["files"][name] = RR.sha(raw)
    (d / "run.json").write_bytes(dumps(rec))


def _json(fn):
    def go(raw: bytes) -> bytes:
        obj = json.loads(raw)
        fn(obj)
        return dumps(obj)

    return go


def _rows(flow) -> dict:
    return json.loads((_run_dir(flow["cfg"]) / "rows.json").read_bytes())


# ── 한 판 · 상태 범위 ─────────────────────────────────────────


def test_flow_end_to_end_and_verify_match(flow):
    v = flow["verify"]
    assert v["status"] == "MATCH", v["mismatches"][:5]
    assert v["checked"] > 5000
    rep = flow["run"]["report"]
    assert set(rep["spans"]) == {"explore", "confirm"}
    for r in P.RANGES:
        assert "judge" in rep["spans"]["confirm"][r]
        assert "judge" not in rep["spans"]["explore"][r]
        sm = rep["spans"]["confirm"][r]["summary"]
        assert set(sm) == set(P.KEYS)
        assert (
            sm["base"]["common"]
            + sm["base"]["ret_only"]
            + sm["base"]["invalid"]
            + sm["base"]["few"]
            == sm["base"]["scheduled"]
        )


def test_rows_cover_every_state_and_reason(flow):
    seen, why = set(), set()
    for xs in _rows(flow).values():
        for x in xs:
            for g in x["ranges"].values():
                for k in P.KEYS:
                    e = g[k]
                    seen.add((k in ("alt",), e["status"]))
                    for s in e.get("slots_base", []) + e.get("slots_vol", []):
                        why.add((s["why"], s.get("value"), s["exit"]))
    assert {
        (False, "OK"),
        (False, "INVALID"),
        (False, "FEW"),
        (False, "RET_ONLY"),
    } <= seen
    assert ("NO_TRADE_E1", "CASH", None) in why
    assert any(w[2] == "REFERENCE" for w in why)
    assert any(w[0] in ("NO_ROW_E2", "NOT_EXEC_E2") for w in why)


def test_turn_denominator_matches_lock(flow):
    lk = flow["lock"]
    rep = flow["run"]["report"]
    for span in ("explore", "confirm"):
        for r in P.RANGES:
            want = lk["counts"]["weeks"][span][r]["turn_pairs"]
            assert rep["spans"][span][r]["turnover"]["weeks"] == want > 0


def test_count_has_no_outcome_fields(flow):
    cnt = flow["count"]["counts"]
    assert set(cnt) == {"weeks", "pairs"}
    text = json.dumps(cnt)
    for word in ("ret_vol", "dd_", '"d"', "kodex", "slots_base", "entry_px"):
        assert word not in text
    for span in ("explore", "confirm"):
        for r in P.RANGES:
            p = cnt["pairs"][span][r]
            assert (
                p["swaps"] <= p["enough"] <= p["paired"] <= p["slots"] == 3 * p["weeks"]
            )
            assert p["swap_weeks"] <= p["paired_weeks"]


def test_prices_after_signal_do_not_change_selection(tmp_path):
    a = make_cfg(tmp_path, tmp_path / "a")
    b = make_cfg(tmp_path, tmp_path / "b", name="bumped.sqlite", bump_from=180)
    wa = ST.build_weeks(FL.load(a), a)
    wb = ST.build_weeks(FL.load(b), b)
    cut = KF.trading_dates(260, start=20210104)[180]
    cut = f"{cut[:4]}-{cut[4:6]}-{cut[6:]}"
    before = [w for w in wa if w["signal"] < cut]
    assert len(before) > 20
    assert any(
        w["status"] == "OK"
        and any(g.get("vol", {}).get("changed") for g in w["ranges"].values())
        for w in before
    )
    assert dumps(before) == dumps([w for w in wb if w["signal"] < cut])
    assert dumps(wa) != dumps(wb)


# ── 사전 등록 · 잠금 · 실행 ────────────────────────────────────


def test_lock_needs_expected_and_matching_counts(flow):
    cfg = _copy(flow, "noexp", "pre_run")
    shutil.rmtree(cfg.root / "locks")
    with pytest.raises(CheckRequired, match="기대값이 비어"):
        FL.lock(dataclasses.replace(cfg, expected=None), _at(5))
    bad = json.loads(json.dumps(cfg.expected))
    bad["pairs"]["confirm"]["small"]["swaps"] += 1
    with pytest.raises(CheckRequired, match="기대값과 다름"):
        FL.lock(dataclasses.replace(cfg, expected=bad), _at(5))


@pytest.mark.parametrize("cmd", ["count", "lock", "run"])
def test_changed_decided_value_refused_everywhere(flow, monkeypatch, cmd):
    cfg = _copy(flow, f"decided_{cmd}", "pre_run")
    monkeypatch.setattr(P, "TAU", P.TAU * 2)
    with pytest.raises(CheckRequired, match="PLAN 판정"):
        getattr(FL, cmd)(cfg, _at(6))


def test_relock_rules(flow):
    cfg = _copy(flow, "relock")
    with pytest.raises(CheckRequired, match="사유"):
        FL.lock(cfg, _at(7))
    with pytest.raises(CheckRequired, match="코드가 앞 잠금"):
        FL.lock(cfg, _at(7), reason="정정")
    with pytest.raises(CheckRequired, match="이미 실행"):
        FL.run(cfg, _at(8))


def test_run_refuses_changed_setting_and_weeks(flow):
    cfg = _copy(flow, "changed_set", "pre_run")
    other = dataclasses.replace(
        cfg, subs=cfg.subs[:2] + (("2021-11-01", "2021-12-31"),)
    )
    with pytest.raises(CheckRequired, match="설정이 잠금과 다름"):
        FL.run(other, _at(9))
    lid, _ = RR.latest_lock(RR.DiskFS(cfg.root))
    p = cfg.root / "locks" / lid / "weeks.json"
    p.write_bytes(p.read_bytes().replace(b"\n", b" \n", 1))
    with pytest.raises(CheckRequired, match="잠금 주 기록 파일"):
        FL.run(cfg, _at(9))


def test_archive_holds_code_of_the_run(flow):
    cfg = flow["cfg"]
    lid = flow["lock"]["id"]
    base = cfg.root / "code_archive" / lid
    raw = (base / "manifest.json").read_bytes()
    assert RR.sha(raw) == flow["run"]["run"]["archive_sha256"]
    man = json.loads(raw)
    assert set(man["files"]) == set(P.CODE_FILES) | set(P.ARCHIVE_EXTRA)
    assert RR.archived_code(cfg.root, lid) == flow["lock"]["code"]
    for rel, h in man["files"].items():
        assert RR.sha((base / "files" / rel).read_bytes()) == h


def test_archive_list_covers_every_module_the_run_path_imports():
    code = (
        "import sys, json, importlib.util\n"
        "from pathlib import Path\n"
        "import app.candidate_volatility.flow, app.candidate_volatility.records, "
        "app.candidate_volatility.report\n"
        "s = importlib.util.spec_from_file_location('cli', 'scripts/run_candidate_volatility.py')\n"
        "s.loader.exec_module(importlib.util.module_from_spec(s))\n"
        "root = Path('.').resolve()\n"
        "print(json.dumps(sorted(str(Path(m.__file__).resolve().relative_to(root)) "
        "for m in list(sys.modules.values()) if getattr(m, '__file__', None) "
        "and str(Path(m.__file__).resolve()).startswith(str(root / 'app')))))\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
    )
    got = set(json.loads(out.stdout))
    assert got <= set(P.CODE_FILES) | set(P.ARCHIVE_EXTRA)
    calc = {
        f
        for f in got
        if not f.endswith(
            (
                "records.py",
                "report.py",
                "flow.py",
                "store.py",
                "snapshot.py",
                "__init__.py",
            )
        )
    }
    assert calc <= set(P.CODE_FILES)


# ── 독립 검산 대조 ─────────────────────────────────────────────

TAGS: dict = {}


def _del_row(o):
    o["confirm"].pop(3)


def _dup_row(o):
    o["confirm"].insert(4, o["confirm"][4])


def _del_field(o):
    x = next(x for x in o["confirm"] if x["status"] == "OK")
    del x["ranges"]["small"]["base"]["g"]


def _nudge(o):
    x = next(
        x for x in o["confirm"] if x["ranges"].get("small", {}).get("base", {}).get("d")
    )
    x["ranges"]["small"]["base"]["d"] += 1e-9


def _flip_changed(o):
    x = next(x for x in o["confirm"] if x["status"] == "OK")
    x["ranges"]["high"]["changed"] = not x["ranges"]["high"]["changed"]


def _bool_to_int(o):
    x = next(x for x in o["confirm"] if x["status"] == "OK")
    x["ranges"]["high"]["changed"] = int(x["ranges"]["high"]["changed"])


def _int_to_float(o):
    x = next(
        x
        for x in o["confirm"]
        if (x["ranges"].get("high") or {}).get("turn_base") is not None
    )
    x["ranges"]["high"]["turn_base"] = float(x["ranges"]["high"]["turn_base"])


def _worked(o):
    o["worked"]["ranges"]["high"]["vol"].reverse()


def _label(o):
    o["spans"]["confirm"]["high"]["judge"]["label"] = "연구 후보"


def _explore(o):
    o["spans"]["explore"]["small"]["summary"]["cost0"]["common"] += 1


@pytest.mark.parametrize(
    "name, edit, where",
    [
        ("rows.json", _json(_del_row), "rows.confirm: 길이"),
        ("rows.json", _json(_dup_row), "rows.confirm"),
        ("rows.json", _json(_del_field), "칸 다름"),
        ("rows.json", _json(_nudge), ".d:"),
        ("rows.json", _json(_flip_changed), "changed"),
        ("rows.json", lambda raw: dumps([1, 2]), "rows"),
        ("report.json", _json(_worked), "report.worked"),
        ("report.json", _json(_label), "report.spans.confirm.high.judge.label"),
        ("report.json", _json(_explore), "report.spans.explore"),
        (
            "report.md",
            lambda raw: raw.replace("판정 사유".encode(), "판정 이유".encode(), 1),
            "report.md",
        ),
        (
            "rows.json",
            lambda raw: raw.replace(
                b'{\n "confirm"', b'{\n "confirm": [],\n "confirm"', 1
            ),
            "모양",
        ),
        ("rows.json", _json(_bool_to_int), "형식 int ≠ bool"),
        ("rows.json", _json(_int_to_float), "형식 float ≠ int"),
    ],
)
def test_verify_catches_rehashed_edits(flow, name, edit, where):
    cfg = _copy(flow, f"edit_{TAGS.setdefault((name, where), len(TAGS))}")
    _rewrite(cfg, name, edit)
    rec = VF.verify(cfg, _at(20))
    assert rec["status"] == "MISMATCH"
    assert any(where in m for m in rec["mismatches"]), rec["mismatches"][:5]
    if name == "report.json":
        assert any("report.md" in m for m in rec["mismatches"])


def test_verify_catches_extra_file_and_archive_edit(flow):
    cfg = _copy(flow, "extra")
    (_run_dir(cfg) / "notes.json").write_bytes(b"{}\n")
    lid = flow["lock"]["id"]
    f = cfg.root / "code_archive" / lid / "files" / "app/candidate_volatility/study.py"
    f.write_bytes(f.read_bytes() + b"# x\n")
    rec = VF.verify(cfg, _at(21))
    assert rec["status"] == "MISMATCH"
    assert any("실행 폴더 파일 목록" in m for m in rec["mismatches"])
    assert any("보관 코드 파일 해시 다름" in m for m in rec["mismatches"])


def test_verify_refuses_changed_weeks_or_unrehashed_result(flow):
    cfg = _copy(flow, "weeks_edit")
    lid = flow["lock"]["id"]
    p = cfg.root / "locks" / lid / "weeks.json"
    p.write_bytes(p.read_bytes().replace(b"\n", b" \n", 1))
    with pytest.raises(CheckRequired, match="주 기록 파일 해시"):
        VF.verify(cfg, _at(22))
    cfg2 = _copy(flow, "rows_edit")
    q = _run_dir(cfg2) / "rows.json"
    q.write_bytes(q.read_bytes().replace(b"\n", b" \n", 1))
    with pytest.raises(CheckRequired, match="해시가 다름"):
        VF.verify(cfg2, _at(22))


def test_verify_record_shape_and_order(flow):
    cfg = _copy(flow, "order")
    a = VF.verify(cfg, _at(30))
    b = VF.verify(cfg, datetime(2020, 1, 1, tzinfo=timezone.utc))  # 시계가 뒤로 가도
    assert a["status"] == b["status"] == "MATCH" and b["id"] > a["id"]
    for rec in (a, b):
        raw = (cfg.root / "verify" / f"{rec['id']}.json").read_bytes()
        assert RR.verify_shape(RR.strict_loads(raw, "v"), rec["id"]) == []
    assert a["files"] == {
        k: RR.sha((cfg.root / RR._rel(flow["lock"]["id"], k)).read_bytes())
        for k in RR.SNAP_FILES
    }


def test_strict_loads_refuses_duplicate_keys_and_nan():
    with pytest.raises(CheckRequired):
        RR.strict_loads(b'{\n "a": 1,\n "a": 2\n}\n', "x")
    with pytest.raises(CheckRequired):
        RR.strict_loads(b'{\n "a": NaN\n}\n', "x")
    with pytest.raises(CheckRequired):
        RR.strict_loads(b'{"a": 1}', "x")
    assert RR.strict_loads(dumps({"a": 1}), "x") == {"a": 1}


# ── 명령 ───────────────────────────────────────────────────────


def _cli(argv, cfg, capsys):
    sys.path.insert(0, str(REPO / "scripts"))
    try:
        import run_candidate_volatility as CLI
    finally:
        sys.path.remove(str(REPO / "scripts"))
    code = CLI.main(argv, cfg=cfg)
    line = capsys.readouterr().out.strip().splitlines()[-1]
    assert line.startswith("RESULT ")
    return code, json.loads(line[7:])


def test_cli_result_line_and_exit_codes(flow, capsys):
    cfg = _copy(flow, "cli")
    code, got = _cli(["verify"], cfg, capsys)
    assert code == 0 and got["status"] == "MATCH"
    _rewrite(cfg, "report.md", lambda raw: raw + b"x\n")
    code, got = _cli(["verify"], cfg, capsys)
    assert code == 2 and got["status"] == "MISMATCH"
    empty = dataclasses.replace(cfg, root=flow["tmp"] / "cli_empty")
    (flow["tmp"] / "cli_empty").mkdir()
    code, got = _cli(["run"], empty, capsys)
    assert code == 2 and got["status"] == "CHECK_REQUIRED" and "잠금" in got["error"]


# ── 검토 지적에서 더한 시험(잠금 · 보관 위조 · 교체 분모 · 잠금 바뀜 · 수익만 사유) ─────────


def _relock(cfg: Config, edit) -> None:
    """잠금 파일을 고치고 실행 기록의 잠금 해시를 다시 맞춤(해시 연결로는 못 잡는 판)."""
    lid = RR.latest_lock(RR.DiskFS(cfg.root))[0]
    p = cfg.root / "locks" / lid / "lock.json"
    obj = json.loads(p.read_bytes())
    edit(obj)
    p.write_bytes(dumps(obj))
    d = _run_dir(cfg)
    rec = json.loads((d / "run.json").read_bytes())
    rec["lock_sha256"] = RR.sha(p.read_bytes())
    (d / "run.json").write_bytes(dumps(rec))


def _swaps(o):
    o["counts"]["pairs"]["confirm"]["high"]["swaps"] += 1


def _recipe(o):
    o["recipe"]["daily"] += " "


def _seal(o):
    o["seal"]["first_date"] = "2000-01-01"


@pytest.mark.parametrize(
    "edit, where",
    [(_swaps, "분모(독립 셈)"), (_recipe, "검산 설정"), (_seal, "봉인 판")],
)
def test_verify_catches_rehashed_lock_edits(flow, edit, where):
    """검토 MUT-V1 — 잠금의 분모 · 설정 · 봉인을 고치고 해시를 맞춰도 어긋남."""
    cfg = _copy(flow, f"lock_{edit.__name__}")
    _relock(cfg, edit)
    rec = VF.verify(cfg, _at(23))
    assert rec["status"] == "MISMATCH"
    assert any(where in m for m in rec["mismatches"]), rec["mismatches"][:5]


def _manifest(cfg: Config, lid: str, edit) -> None:
    """보관 목록을 고치고 실행 기록의 보관 해시를 다시 맞춤."""
    p = cfg.root / "code_archive" / lid / "manifest.json"
    obj = json.loads(p.read_bytes())
    edit(obj, cfg.root / "code_archive" / lid / "files")
    p.write_bytes(dumps(obj))
    d = _run_dir(cfg)
    rec = json.loads((d / "run.json").read_bytes())
    rec["archive_sha256"] = RR.sha(p.read_bytes())
    (d / "run.json").write_bytes(dumps(rec))


def _arch_code(o, base):
    f = base / "app/candidate_volatility/study.py"
    f.write_bytes(f.read_bytes() + b"# x\n")
    o["files"]["app/candidate_volatility/study.py"] = RR.sha(f.read_bytes())


def _arch_drop(o, base):
    for rel in P.ARCHIVE_EXTRA:
        o["files"].pop(rel)
        (base / rel).unlink()


def _arch_lock(o, base):
    o["lock"] = "20990101T000000Z_deadbeef"


def _arch_extra(o, base):
    (base / "app" / "extra.py").write_bytes(b"x = 1\n")


@pytest.mark.parametrize(
    "edit, where",
    [
        (_arch_code, "보관 코드가 잠금 코드 해시와 다름"),
        (_arch_drop, "보관 코드 파일 목록 다름"),
        (_arch_lock, "보관 코드 목록의 칸 · 잠금"),
        (_arch_extra, "보관 폴더 파일이 목록과 다름"),
    ],
)
def test_verify_catches_rehashed_archive_edits(flow, edit, where):
    """검토 REC-2 · VP-1 · MUT-V2 — 해시를 맞춘 보관 위조도 어긋남."""
    cfg = _copy(flow, f"arch_{edit.__name__}")
    _manifest(cfg, flow["lock"]["id"], edit)
    rec = VF.verify(cfg, _at(24))
    assert rec["status"] == "MISMATCH"
    assert any(where in m for m in rec["mismatches"]), rec["mismatches"][:5]


def test_run_stops_when_turn_denominator_differs(flow, monkeypatch):
    """검토 MUT-R6 — 실행이 교체 분모를 잠금과 대조한다(다르면 FAILED)."""
    cfg = _copy(flow, "turn_mid", "pre_run")
    real = FL.compute

    def more(data, weeks, c):
        got = real(data, weeks, c)
        got["spans"]["confirm"]["high"]["turnover"]["weeks"] += 1
        return got

    monkeypatch.setattr(FL, "compute", more)
    with pytest.raises(CheckRequired, match="교체 분모"):
        FL.run(cfg, _at(26))
    lid = RR.latest_lock(RR.DiskFS(cfg.root))[0]
    assert RR.run_state(RR.DiskFS(cfg.root), lid) == "FAILED"


def test_check_turns_refuses_other_denominator():
    """검토 MUT-R6 — 교체 분모가 잠금과 다르면 실행이 멈춘다."""
    rep = {"spans": {"confirm": {r: {"turnover": {"weeks": 5}} for r in P.RANGES}}}
    lk = {"counts": {"weeks": {"confirm": {r: {"turn_pairs": 5} for r in P.RANGES}}}}
    FL._check_turns(rep, lk)
    lk["counts"]["weeks"]["confirm"]["small"]["turn_pairs"] = 6
    with pytest.raises(CheckRequired, match="교체 분모"):
        FL._check_turns(rep, lk)


def test_run_fails_if_lock_changes_during_run(flow, monkeypatch):
    """검토 REC-4 — 확인한 잠금 바이트와 실행 끝의 잠금 바이트가 다르면 멈춤(FAILED)."""
    cfg = _copy(flow, "lock_mid", "pre_run")
    real = FL.compute

    def touch(data, weeks, c):
        lid = RR.latest_lock(RR.DiskFS(cfg.root))[0]
        p = cfg.root / "locks" / lid / "lock.json"
        obj = json.loads(p.read_bytes())
        obj["env"]["python"] = "2.7.18"
        p.write_bytes(dumps(obj))
        return real(data, weeks, c)

    monkeypatch.setattr(FL, "compute", touch)
    with pytest.raises(CheckRequired, match="실행 중 바뀜"):
        FL.run(cfg, _at(25))
    lid = RR.latest_lock(RR.DiskFS(cfg.root))[0]
    assert RR.run_state(RR.DiskFS(cfg.root), lid) == "FAILED"


def test_ret_only_rows_keep_gap_reason(flow):
    """검토 RUN-1 — 수익만 산출된 주는 하락폭 확인 불가 사유(자리 · 날짜 · 사유)를 남긴다."""
    n = 0
    for xs in _rows(flow).values():
        for x in xs:
            for g in x["ranges"].values():
                for k in P.KEYS:
                    e = g[k]
                    if e["status"] != "RET_ONLY":
                        assert "dd_gaps" not in e
                        continue
                    n += 1
                    assert e["dd_gaps"]
                    for h in e["dd_gaps"]:
                        assert h[0] in ("base", "vol")
                        assert h[3] in ("NO_ROW", "SEG_BREAK", "NO_CLOSE")
    assert n > 0
    rep = flow["run"]["report"]["spans"]
    tot = sum(
        sum(rep[s][r]["summary"][k]["ret_only_why"].values())
        for s in rep
        for r in P.RANGES
        for k in P.KEYS
    )
    assert tot >= n


def _true_to_one(o):
    o["recipe"]["decided"]["keys"]["alt"][1] = 1


def _int_to_float_lock(o):
    o["counts"]["pairs"]["confirm"]["high"]["swaps"] = float(
        o["counts"]["pairs"]["confirm"]["high"]["swaps"]
    )


@pytest.mark.parametrize(
    "edit, where",
    [(_true_to_one, "검산 설정"), (_int_to_float_lock, "분모(독립 셈)")],
)
def test_verify_lock_compare_sees_type(flow, edit, where):
    """검토 B1 — 잠금의 설정 · 분모는 형식까지(참거짓 ↔ 정수 ↔ 소수) 대조."""
    cfg = _copy(flow, f"locktype_{edit.__name__}")
    _relock(cfg, edit)
    rec = VF.verify(cfg, _at(27))
    assert rec["status"] == "MISMATCH"
    assert any(where in m for m in rec["mismatches"]), rec["mismatches"][:5]


def test_verify_checks_started_marker(flow):
    cfg = _copy(flow, "started_edit")
    p = _run_dir(cfg) / "started.json"
    obj = json.loads(p.read_bytes())
    obj["at"] = "2000-01-01T00:00:00+00:00"
    p.write_bytes(dumps(obj))
    rec = VF.verify(cfg, _at(28))
    assert "실행 시작 표지가 실행 기록과 다름" in rec["mismatches"]
