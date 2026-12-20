"""POC8-07 기록 · 명령 — 사전 집계 · 잠금 · 공식 1회 · 실행 고정값 · 독립 검산 · 기록 손상(합성 자료 · tmp 경로)."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.drawdown_selection import inputs as IN
from app.drawdown_selection import protocol as P
from app.drawdown_selection import records as RC
from app.drawdown_selection import study as ST
from app.drawdown_selection import verify_calc as VC
from app.ml_evidence import store
from scripts import run_drawdown_selection as CLI
from tests import _poc8_07_fixture as F

SMALL = {"first": date(2022, 6, 1), "lo": "2023-01-06", "hi": "2024-06-28"}


@pytest.fixture(scope="module")
def synth():
    return F.make(7, **SMALL)


@pytest.fixture()
def rig(synth, monkeypatch, tmp_path):
    calls: list[str] = []
    F.patch(monkeypatch, synth, calls)
    monkeypatch.setattr(P, "RUN_ANCHOR", {})
    (tmp_path / "state/ml/research").mkdir(parents=True)
    return {"base": tmp_path, "root": tmp_path / P.ROOT, "calls": calls, "src": synth}


def _done(rig, monkeypatch) -> str:
    """잠금 → 공식 1회 → 실행 고정값 등록 — 실행 ID."""
    CLI.lock(rig["root"], rig["base"])
    out = CLI.run(rig["root"], rig["base"])
    pin = {"run": out["run"], "run_json_sha256": out["run_json_sha256"]}
    monkeypatch.setattr(P, "RUN_ANCHOR", pin)
    return out["run"]


def _rewrite(root: Path, rid: str, name: str, data: bytes, monkeypatch) -> None:
    """산출물 하나를 바꾸고 run.json 해시 · 실행 고정값까지 맞춘다(해시 확인을 지나 내용 대조로)."""
    d = root / rid
    (d / name).write_bytes(data)
    meta = json.loads((d / "run.json").read_bytes())
    meta["files"][name] = store.sha256_bytes(data)
    raw = RC.dump(meta)
    (d / "run.json").write_bytes(raw)
    pin = {"run": rid, "run_json_sha256": store.sha256_bytes(raw)}
    monkeypatch.setattr(P, "RUN_ANCHOR", pin)


def test_count_lock_run_once_anchor_verify_match(rig, monkeypatch, capsys):
    assert CLI.main(["count"], base=rig["base"]) == 0
    assert not rig["root"].exists()  # count 는 쓰지 않음
    assert CLI.main(["run"], base=rig["base"]) == 2  # 잠금 전
    assert not RC.run_dirs(rig["root"]) and not (rig["root"] / RC.ATT).exists()
    rid = _done(rig, monkeypatch)
    d = rig["root"] / rid
    assert sorted(p.name for p in d.iterdir()) == sorted(["run.json", *RC.OUT])
    _sha, lk = RC.read_lock(rig["root"])
    cfg = json.loads((d / "config.json").read_bytes())
    assert cfg["lock"]["id"] == lk["id"] and cfg["code"] == lk["code"]
    assert cfg["counts"] == lk["counts"] == RC.norm(P.PRECOUNT)
    for x in (
        "scripts/run_drawdown_selection.py",
        "app/drawdown_selection/verify_text.py",
        "app/candidate_compare/study.py",
        "app/candidate_scoring/evaluate.py",
        "app/drawdown_entry/sample.py",
    ):
        assert x in lk["code"]
    assert RC.archived(rig["root"].parent, rid) == lk["code"]  # 보관본 = 잠금 코드
    capsys.readouterr()
    before = list(rig["calls"])
    assert CLI.main(["run"], base=rig["base"]) == 2 and rig["calls"] == before
    assert CLI.main(["lock"], base=rig["base"]) == 2 and rig["calls"] == before
    assert CLI.main(["verify"], base=rig["base"]) == 0
    assert "독립 검산 MATCH" in capsys.readouterr().out
    recs = sorted(rig["root"].glob("verify_*.json"))
    assert len(recs) == 1 and json.loads(recs[0].read_bytes())["status"] == "MATCH"
    assert sorted(p.name for p in d.iterdir()) == sorted(["run.json", *RC.OUT])
    res = json.loads((d / "result.json").read_bytes())
    md = (d / "report.md").read_text(encoding="utf-8")
    page = md.split("## 2. ")[0]
    assert all(
        f"- {x}" in page for x in res["first_page"]["lead"]
    )  # 첫 장 = report.md 1절


def test_verify_without_anchor_records_check_required(rig, monkeypatch):
    CLI.lock(rig["root"], rig["base"])
    CLI.run(rig["root"], rig["base"])
    with pytest.raises(P.CheckRequired, match="고정값"):
        CLI.verify(rig["root"], rig["base"])
    rec = json.loads(next(rig["root"].glob("verify_*.json")).read_bytes())
    assert rec["status"] == "CHECK_REQUIRED"


TRACES = {
    "dir": lambda r: (r / "20261219T000000Z_00000000").mkdir(),
    "attempts": lambda r: (r / RC.ATT).write_text("{}\n"),
    "attempts_dangling_link": lambda r: os.symlink(r / "gone.jsonl", r / RC.ATT),
    "keep_archive": lambda r: (
        r.parent / P.KEEP.name / "20261219T000000Z_00000000"
    ).mkdir(parents=True),
    "keep_link": lambda r: (
        (r.parent / "elsewhere").mkdir(),
        os.symlink(r.parent / "elsewhere", r.parent / P.KEEP.name),
    ),
    "keep_file": lambda r: (r.parent / P.KEEP.name).write_text("x"),
}


@pytest.mark.parametrize("trace", sorted(TRACES))
def test_traces_refuse_lock_and_run_before_reading(rig, trace):
    rig["root"].mkdir(parents=True)
    TRACES[trace](rig["root"])
    for f in (CLI.lock, CLI.run):
        with pytest.raises(P.CheckRequired, match="흔적|기록 경로"):
            f(rig["root"], rig["base"])
    assert rig["calls"] == [] and not RC.run_dirs(rig["root"])[1:]


def _tree(top: Path) -> list[str]:
    out: list[str] = []
    for d, dirs, files in os.walk(top):  # 연결은 따라가지 않음
        out += [os.path.join(d, x) for x in dirs + files]
    return sorted(out)


PATHS = {
    "root_link": lambda r: (
        (r.parent / "elsewhere").mkdir(),
        os.symlink(r.parent / "elsewhere", r),
    ),
    "root_dangling": lambda r: os.symlink(r.parent / "nowhere", r),
    "root_file": lambda r: r.write_text("x"),
    "runlock_dangling": lambda r: (
        r.mkdir(),
        os.symlink(r.parent / "lock_target", r / RC.LOCK),
    ),
    "runlock_dir": lambda r: (r.mkdir(), (r / RC.LOCK).mkdir()),
    "attempts_link_file": lambda r: (
        r.mkdir(),
        (r.parent / "att_target").write_text(""),
        os.symlink(r.parent / "att_target", r / RC.ATT),
    ),
}


@pytest.mark.parametrize("case", sorted(PATHS))
def test_record_paths_refuse_lock_and_run_before_writing(rig, case):
    top = rig["root"].parent
    PATHS[case](rig["root"])
    before = _tree(top)
    for f in (CLI.lock, CLI.run):
        with pytest.raises(P.CheckRequired, match="기록 경로"):
            f(rig["root"], rig["base"])
    assert rig["calls"] == [] and _tree(top) == before


def test_failure_trace_not_written_through_link(rig, monkeypatch):
    CLI.lock(rig["root"], rig["base"])
    target = rig["root"].parent / "att_target"

    def boom(*a, **k):
        os.symlink(target, rig["root"] / RC.ATT)
        raise RuntimeError("계산 중 실패")

    monkeypatch.setattr(ST, "compute", boom)
    with pytest.raises(OSError):
        CLI.run(rig["root"], rig["base"])
    assert not target.exists() and (rig["root"] / RC.ATT).is_symlink()


T0 = datetime(2026, 12, 19, 12, 59, 59, tzinfo=timezone.utc)
T1 = datetime(2026, 12, 19, 13, 0, 1, tzinfo=timezone.utc)


def test_run_clock_before_lock_refuses_before_folder(rig):
    CLI.lock(rig["root"], rig["base"], now=lambda: T1)
    with pytest.raises(P.CheckRequired, match="잠금"):
        CLI.run(rig["root"], rig["base"], now=lambda: T0)
    assert RC.run_dirs(rig["root"]) == [] and not (rig["root"] / RC.ATT).exists()
    assert not (rig["root"].parent / P.KEEP.name).exists()


def test_clock_going_back_inside_lock_and_run_still_verifies(rig, monkeypatch):
    seq = iter([T1, T0])
    CLI.lock(rig["root"], rig["base"], now=lambda: next(seq))
    lk = RC.read_lock(rig["root"])[1]
    assert lk["created_at"] == store.iso(T1) and lk["id"].startswith("20261219T130001Z")
    t2 = T1 + timedelta(minutes=1)
    seq2 = iter([t2] + [T1 + timedelta(seconds=30)] * 3)
    out = CLI.run(rig["root"], rig["base"], now=lambda: next(seq2))
    cfg = json.loads((rig["root"] / out["run"] / "config.json").read_bytes())
    assert cfg["created_at"] == store.iso(t2) and out["run"].startswith(
        "20261219T130101Z"
    )
    pin = {"run": out["run"], "run_json_sha256": out["run_json_sha256"]}
    monkeypatch.setattr(P, "RUN_ANCHOR", pin)
    assert CLI.verify(rig["root"], rig["base"])["status"] == "MATCH"


def test_lock_with_extra_field_refuses_run_before_folder(rig):
    CLI.lock(rig["root"], rig["base"])
    f = RC.lock_files(rig["root"])[-1]
    doc = json.loads(f.read_bytes())
    doc["extra"] = 1
    f.write_bytes(RC.dump(doc))
    with pytest.raises(P.CheckRequired, match="lock 칸 다름"):
        CLI.run(rig["root"], rig["base"])
    assert RC.run_dirs(rig["root"]) == []


def test_run_folder_deleted_before_anchor_still_refuses_rerun(rig, monkeypatch):
    rid = _done(rig, monkeypatch)
    monkeypatch.setattr(P, "RUN_ANCHOR", {})
    shutil.rmtree(rig["root"] / rid)
    rig["calls"].clear()
    for f in (CLI.lock, CLI.run):
        with pytest.raises(P.CheckRequired, match="코드 보관본"):
            f(rig["root"], rig["base"])
    assert rig["calls"] == [] and RC.run_dirs(rig["root"]) == []


def test_anchor_refuses_lock_and_run_before_inputs(rig, monkeypatch):
    monkeypatch.setattr(P, "RUN_ANCHOR", {"run": "x", "run_json_sha256": "0" * 64})
    for f in (CLI.lock, CLI.run):
        with pytest.raises(P.CheckRequired, match="고정값"):
            f(rig["root"], rig["base"])
    assert rig["calls"] == [] and not rig["root"].exists()


def test_code_changed_after_lock_refuses_before_inputs_and_folder(rig, monkeypatch):
    CLI.lock(rig["root"], rig["base"])
    n = len(rig["calls"])
    real = RC.code_hashes
    monkeypatch.setattr(
        RC, "code_hashes", lambda repo, paths: {k: "0" * 64 for k in real(repo, paths)}
    )
    with pytest.raises(P.CheckRequired, match="코드가 잠금 때와 다름"):
        CLI.run(rig["root"], rig["base"])
    assert len(rig["calls"]) == n and not RC.run_dirs(rig["root"])
    assert not (rig["root"] / RC.ATT).exists()  # 계산 전 실패 = 다시 잠글 수 있음


def test_inputs_changed_after_lock_refuse_before_folder_relock_allowed(
    rig, monkeypatch
):
    CLI.lock(rig["root"], rig["base"])
    other = F.make(11, **SMALL)
    F.patch(monkeypatch, other)
    with pytest.raises(P.CheckRequired, match="잠금과 지금이 다름"):
        CLI.run(rig["root"], rig["base"])
    assert not RC.run_dirs(rig["root"]) and not (rig["root"] / RC.ATT).exists()
    monkeypatch.setattr(P, "PRECOUNT", F.precount(rig["src"]))  # PLAN §2 수와 다름
    with pytest.raises(P.CheckRequired, match="PLAN §2"):
        CLI.run(rig["root"], rig["base"])
    F.patch(monkeypatch, other)
    CLI.lock(rig["root"], rig["base"])  # 결과 전 = 다시 잠금 가능 · 최신 잠금으로 실행
    assert CLI.run(rig["root"], rig["base"])["status"] == "OK"


def test_decided_value_changed_refuses_lock(rig, monkeypatch):
    monkeypatch.setattr(P, "GAIN_MIN", (1, 1000))
    with pytest.raises(P.CheckRequired, match="확정한 값과 다름"):
        CLI.lock(rig["root"], rig["base"])
    assert not rig["root"].exists()


def test_independent_precount_mismatch_stops_count(rig, monkeypatch, capsys):
    other = dict(rig["src"]["verify"])
    w = other["weeks"][5]
    t = other["dates"].index(w["signal"])
    other["k"] = list(other["k"])
    other["k"][t] = (
        other["k"][t - 5] * 2
    )  # J 의 값을 바꾼 검산 쪽 → 분류 수가 실행 쪽과 다름
    monkeypatch.setattr(VC, "load", lambda base: dict(other))
    assert CLI.main(["count"], base=rig["base"]) == 2
    assert "독립 사전 집계" in capsys.readouterr().out
    assert not rig["root"].exists()


def test_failure_after_config_is_logged_outside_and_blocks_rerun(rig, monkeypatch):
    CLI.lock(rig["root"], rig["base"])

    def boom(src, tab, c):
        raise RuntimeError("합성 계산 실패")

    monkeypatch.setattr(ST, "compute", boom)
    with pytest.raises(RuntimeError):
        CLI.run(rig["root"], rig["base"])
    line = json.loads((rig["root"] / RC.ATT).read_text().splitlines()[0])
    assert line["stage"] == "compute" and line["present"] == ["config.json"]
    n = len(rig["calls"])
    with pytest.raises(P.CheckRequired, match="흔적"):
        CLI.run(rig["root"], rig["base"])
    assert len(rig["calls"]) == n


def _json_edit(root, rid, name, edit):
    doc = json.loads((root / rid / name).read_bytes())
    edit(doc)
    return RC.dump(doc)


def _first_dd(d):
    return next(x for x in d["rows"] if x["situ"] in P.SITS)


TAMPER = [
    ("weeks.json", lambda d: _first_dd(d).update(situ="out"), "weeks.rows"),
    (
        "weeks.json",
        lambda d: d["rows"][3]["ranges"]["high"]["modes"]["base"]["ret"].update(
            base=1.0
        ),
        "ret.base",
    ),
    ("weeks.json", lambda d: d["rows"][4].update(k=float(d["rows"][4]["k"])), "종류"),
    (
        "weeks.json",
        lambda d: _first_dd(d)["ranges"]["high"]["modes"]["base"]["ex"].update(exp=1.0),
        "ex.exp",
    ),
    (
        "result.json",
        lambda d: d["first_page"]["lead"].__setitem__(0, "다른 문장"),
        "result.first_page.lead",
    ),
    (
        "result.json",
        lambda d: d["verdicts"]["weak"]["base"].update(code="CANDIDATE"),
        "verdicts.weak.base.code",
    ),
    (
        "result.json",
        lambda d: d["groups"]["high"]["weak"]["base"].update(extra=1),
        "extra: 칸 다름",
    ),
    (
        "result.json",
        lambda d: d["groups"]["high"]["weak"]["base"].update(
            sched=float(d["groups"]["high"]["weak"]["base"]["sched"])
        ),
        "종류",
    ),
    (
        "result.json",
        lambda d: d["counts"]["runs"].update(axis=d["counts"]["runs"]["axis"] + 1),
        "result.counts.runs.axis",
    ),
    (
        "config.json",
        lambda d: d["rules"].update(gain_min=[1, 1000]),
        "config.rules.gain_min",
    ),
    (
        "config.json",
        lambda d: d["counts"]["situ"].update(weak=0),
        "config.counts.situ.weak",
    ),
]


@pytest.mark.parametrize("name, edit, where", TAMPER)
def test_tampered_outputs_mismatch(rig, monkeypatch, name, edit, where):
    rid = _done(rig, monkeypatch)
    _rewrite(
        rig["root"], rid, name, _json_edit(rig["root"], rid, name, edit), monkeypatch
    )
    with pytest.raises(P.CheckRequired, match="불일치") as e:
        CLI.verify(rig["root"], rig["base"])
    assert where in str(e.value)
    rec = json.loads(sorted(rig["root"].glob("verify_*.json"))[-1].read_bytes())
    assert rec["status"] == "MISMATCH" and rec["problems"]


def test_report_bytes_changed_mismatch(rig, monkeypatch):
    rid = _done(rig, monkeypatch)
    raw = (
        (rig["root"] / rid / "report.md")
        .read_bytes()
        .replace("일관성 미확인".encode(), "일관".encode(), 1)
    )
    raw = raw if raw != (rig["root"] / rid / "report.md").read_bytes() else raw + b"\n"
    _rewrite(rig["root"], rid, "report.md", raw, monkeypatch)
    with pytest.raises(P.CheckRequired, match="report.md"):
        CLI.verify(rig["root"], rig["base"])


def _sums(root, rid):
    return root.parent / P.KEEP.name / rid / RC.SUMS


CORRUPT = {
    "second_run_dir": lambda r, rid: (r / "20991231T000000Z_ffffffff").mkdir(),
    "attempts_beside": lambda r, rid: (r / RC.ATT).write_text("{}\n"),
    "extra_file_in_run": lambda r, rid: (r / rid / "note.txt").write_text("x"),
    "newer_lock": lambda r, rid: (
        r / "lock_20991231T000000Z_ffffffff.json"
    ).write_bytes(RC.lock_files(r)[0].read_bytes()),
    "lock_bytes": lambda r, rid: RC.lock_files(r)[0].write_bytes(
        RC.lock_files(r)[0].read_bytes() + b" "
    ),
    "sums_duplicate": lambda r, rid: _sums(r, rid).write_bytes(
        _sums(r, rid).read_bytes() + _sums(r, rid).read_bytes().split(b"\n")[0] + b"\n"
    ),
    "archive_file": lambda r, rid: (
        _sums(r, rid).parent / "app/drawdown_selection/summary.py"
    ).write_text("x"),
    "report_link": lambda r, rid: (
        os.replace(r / rid / "report.md", r / "moved.md"),
        os.symlink(r / "moved.md", r / rid / "report.md"),
    ),
    "runlock_link": lambda r, rid: (
        os.replace(r / RC.LOCK, r.parent / "moved.lock"),
        os.symlink(r.parent / "moved.lock", r / RC.LOCK),
    ),
    "second_archive": lambda r, rid: (
        r.parent / P.KEEP.name / "20991231T000000Z_ffffffff"
    ).mkdir(),
    "keep_dir_link": lambda r, rid: (
        os.replace(_sums(r, rid).parent, r.parent / "kept"),
        os.symlink(r.parent / "kept", _sums(r, rid).parent),
    ),
}


@pytest.mark.parametrize("case", sorted(CORRUPT))
def test_contradicting_records_check_required(rig, monkeypatch, case):
    rid = _done(rig, monkeypatch)
    CORRUPT[case](rig["root"], rid)
    with pytest.raises(P.CheckRequired, match="확인 필요"):
        CLI.verify(rig["root"], rig["base"])
    rec = json.loads(sorted(rig["root"].glob("verify_*.json"))[-1].read_bytes())
    assert rec["status"] == "CHECK_REQUIRED" and rec["error"]


def test_verify_writes_no_record_through_linked_root(rig, monkeypatch):
    rid = _done(rig, monkeypatch)
    real = rig["base"] / "state/ml/research/poc8_07_real"
    os.replace(rig["root"], real)
    os.symlink(real, rig["root"])
    with pytest.raises(P.CheckRequired, match="기록 없음"):
        CLI.verify(rig["root"], rig["base"])
    assert not list(real.glob("verify_*.json")) and (real / rid).is_dir()


# ── 입력 읽기(실행 쪽 · 검산 쪽 각자) — 해시 · 연결 · 엄격 JSON ─────────────────────────────────
def _put(base: Path, rel: Path, data: bytes) -> str:
    f = base / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def test_input_readers_check_hash_link_and_json(tmp_path):
    rel = P.RESEARCH / "x/a.json"
    sha = _put(tmp_path, rel, b'{"a": 1}')
    assert IN._doc(tmp_path, rel, sha) == {"a": 1} == VC._read(tmp_path, rel, sha)
    with pytest.raises(P.CheckRequired):
        IN._doc(tmp_path, rel, "0" * 64)
    with pytest.raises(VC.VerifyStop):
        VC._read(tmp_path, rel, "0" * 64)
    bad = P.RESEARCH / "x/b.json"
    for raw in (b'{"a": NaN}', b'{"a": 1, "a": 2}'):
        sha = _put(tmp_path, bad, raw)
        with pytest.raises(P.CheckRequired):
            IN._doc(tmp_path, bad, sha)
        with pytest.raises(VC.VerifyStop):
            VC._read(tmp_path, bad, sha)
    os.replace(tmp_path / P.RESEARCH / "x", tmp_path / "moved")
    os.symlink(tmp_path / "moved", tmp_path / P.RESEARCH / "x")
    sha = hashlib.sha256(b'{"a": 1}').hexdigest()
    with pytest.raises(P.CheckRequired):
        IN._doc(tmp_path, rel, sha)
    with pytest.raises(VC.VerifyStop):
        VC._read(tmp_path, rel, sha)
