"""POC8-06 기록 · 명령 — 사전 집계 · 잠금 · 공식 1회 · 실행 고정값 · 독립 검산 · 기록 손상(합성 자료)."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from app.drawdown_entry import protocol as P
from app.drawdown_entry import records as RC
from app.drawdown_entry import study as ST
from app.ml_evidence import store
from scripts import run_drawdown_entry as CLI
from tests import _poc8_06_fixture as F


@pytest.fixture(scope="module")
def synth():
    return F.make(7)


@pytest.fixture()
def rig(synth, monkeypatch, tmp_path):
    calls: list[str] = []
    F.patch(monkeypatch, synth, calls)
    # 합성 기록은 미등록에서 시작(공식 실행 고정값은 등록돼 있음 · 등록 뒤 거절은 _done 으로 따로 시험)
    monkeypatch.setattr(P, "RUN_ANCHOR", {})
    (tmp_path / "state/ml/research").mkdir(parents=True)
    return {"base": tmp_path, "root": tmp_path / P.ROOT, "calls": calls, "src": synth}


def _done(rig, monkeypatch) -> str:
    """잠금 → 공식 1회 → 실행 고정값 등록 — 실행 ID."""
    CLI.lock(rig["root"], rig["base"])
    out = CLI.run(rig["root"], rig["base"])
    monkeypatch.setattr(
        P, "RUN_ANCHOR", {"run": out["run"], "run_json_sha256": out["run_json_sha256"]}
    )
    return out["run"]


def _rewrite(root: Path, rid: str, name: str, data: bytes, monkeypatch) -> None:
    """산출물 하나를 바꾸고 run.json 해시 · 실행 고정값까지 맞춘다(해시 확인을 지나 내용 대조로)."""
    d = root / rid
    (d / name).write_bytes(data)
    meta = json.loads((d / "run.json").read_bytes())
    meta["files"][name] = store.sha256_bytes(data)
    raw = RC.dump(meta)
    (d / "run.json").write_bytes(raw)
    monkeypatch.setattr(
        P, "RUN_ANCHOR", {"run": rid, "run_json_sha256": store.sha256_bytes(raw)}
    )


def test_count_lock_run_once_anchor_verify_match(rig, monkeypatch, capsys):
    assert CLI.main(["count"], base=rig["base"]) == 0
    assert CLI.main(["run"], base=rig["base"]) == 2  # 잠금 전
    assert not RC.run_dirs(rig["root"]) and not (rig["root"] / RC.ATT).exists()
    rid = _done(rig, monkeypatch)
    d = rig["root"] / rid
    assert sorted(p.name for p in d.iterdir()) == sorted(["run.json", *RC.OUT])
    _sha, lk = RC.read_lock(rig["root"])
    cfg = json.loads((d / "config.json").read_bytes())
    assert (
        cfg["lock"]["id"] == lk["id"]
        and cfg["code"] == lk["code"]
        and cfg["counts"] == lk["counts"]
    )
    assert (
        "scripts/run_drawdown_entry.py" in lk["code"]
        and "app/grid_rebuy/compare.py" in lk["code"]
    )
    assert RC.archived(rig["root"].parent, rid) == lk["code"]  # 보관본 = 잠금 코드
    capsys.readouterr()
    before = list(rig["calls"])
    assert (
        CLI.main(["run"], base=rig["base"]) == 2 and rig["calls"] == before
    )  # 고정값 → 입력 전 거절
    assert CLI.main(["lock"], base=rig["base"]) == 2 and rig["calls"] == before
    assert CLI.main(["verify"], base=rig["base"]) == 0
    out = capsys.readouterr().out
    assert "독립 검산 MATCH" in out
    recs = sorted(rig["root"].glob("verify_*.json"))
    assert len(recs) == 1 and json.loads(recs[0].read_bytes())["status"] == "MATCH"
    assert sorted(p.name for p in d.iterdir()) == sorted(
        ["run.json", *RC.OUT]
    )  # 실행 폴더 무변경


def test_verify_without_anchor_records_check_required(rig, monkeypatch):
    CLI.lock(rig["root"], rig["base"])
    CLI.run(rig["root"], rig["base"])
    with pytest.raises(P.CheckRequired, match="고정값"):
        CLI.verify(rig["root"], rig["base"])
    assert (
        json.loads(next(rig["root"].glob("verify_*.json")).read_bytes())["status"]
        == "CHECK_REQUIRED"
    )


@pytest.mark.parametrize("trace", ["dir", "attempts"])
def test_traces_refuse_lock_and_run_before_reading(rig, trace):
    rig["root"].mkdir(parents=True)
    if trace == "dir":
        (rig["root"] / "20261216T000000Z_00000000").mkdir()
    else:
        (rig["root"] / RC.ATT).write_text("{}\n")
    for f in (CLI.lock, CLI.run):
        with pytest.raises(P.CheckRequired, match="흔적"):
            f(rig["root"], rig["base"])
    assert rig["calls"] == []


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
    other = F.make(11)
    F.patch(monkeypatch, other)
    with pytest.raises(P.CheckRequired, match="잠금과 지금이 다름"):
        CLI.run(rig["root"], rig["base"])
    assert not RC.run_dirs(rig["root"]) and not (rig["root"] / RC.ATT).exists()
    monkeypatch.setattr(P, "PRECOUNT_JSON", F.precount(rig["src"]))  # PLAN §2 수와 다름
    with pytest.raises(P.CheckRequired, match="PLAN §2"):
        CLI.run(rig["root"], rig["base"])
    F.patch(monkeypatch, other)
    CLI.lock(rig["root"], rig["base"])  # 결과 전 = 다시 잠금 가능 · 최신 잠금으로 실행
    assert CLI.run(rig["root"], rig["base"])["status"] == "OK"


def test_failure_after_config_is_logged_outside_and_blocks_rerun(rig, monkeypatch):
    CLI.lock(rig["root"], rig["base"])

    def boom(src):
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


TAMPER = [
    (
        "days.json",
        lambda d: d["rows"][0].update(a=not d["rows"][0]["a"]),
        "days.rows[0].a",
    ),
    (
        "days.json",
        lambda d: d["rows"][3].update(x1=d["rows"][3]["x1"] + 1e-6),
        "days.rows[3].x1",
    ),
    (
        "result.json",
        lambda d: d["first_page"]["notes"].pop(),
        "result.first_page.notes",
    ),
    (
        "result.json",
        lambda d: d["counts"].update(runs=float(d["counts"]["runs"])),
        "종류",
    ),
    (
        "result.json",
        lambda d: d["ml"]["weak"]["a"].update(show=True),
        "result.ml.weak.a",
    ),
    ("config.json", lambda d: d["rules"].update(h=21), "config.rules.h"),
    (
        "config.json",
        lambda d: d["counts"]["valid"].update(weak=1),
        "config.counts.valid.weak",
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


def test_report_bytes_changed_mismatch(rig, monkeypatch):
    rid = _done(rig, monkeypatch)
    raw = (rig["root"] / rid / "report.md").read_bytes() + b"\n"
    _rewrite(rig["root"], rid, "report.md", raw, monkeypatch)
    with pytest.raises(P.CheckRequired, match="report.md"):
        CLI.verify(rig["root"], rig["base"])


def _sums(root, rid):
    return root.parent / P.KEEP.name / rid / RC.SUMS


CORRUPT = {
    "second_run_dir": lambda r, rid: (r / "20991231T000000Z_ffffffff").mkdir(),
    "attempts_beside": lambda r, rid: (r / RC.ATT).write_text("{}\n"),
    "newer_lock": lambda r, rid: (
        r / "lock_20991231T000000Z_ffffffff.json"
    ).write_bytes((r / next(f.name for f in RC.lock_files(r))).read_bytes()),
    "lock_bytes": lambda r, rid: RC.lock_files(r)[0].write_bytes(
        RC.lock_files(r)[0].read_bytes() + b" "
    ),
    "sums_duplicate": lambda r, rid: _sums(r, rid).write_bytes(
        _sums(r, rid).read_bytes() + _sums(r, rid).read_bytes().split(b"\n")[0] + b"\n"
    ),
    "archive_file": lambda r, rid: (
        _sums(r, rid).parent / "app/drawdown_entry/ledger.py"
    ).write_text("x"),
    "run_json_link": lambda r, rid: (
        os.replace(r / rid / "report.md", r / "moved.md"),
        os.symlink(r / "moved.md", r / rid / "report.md"),
    ),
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


def test_verify_writes_no_record_through_linked_root(rig, monkeypatch, tmp_path):
    rid = _done(rig, monkeypatch)
    real = rig["base"] / "state/ml/research/poc8_06_real"
    os.replace(rig["root"], real)
    os.symlink(real, rig["root"])
    with pytest.raises(P.CheckRequired, match="기록 없음"):
        CLI.verify(rig["root"], rig["base"])
    assert not list(real.glob("verify_*.json")) and (real / rid).is_dir()


def test_strict_json_and_sums_line_shape():
    with pytest.raises(P.CheckRequired):
        RC.strict(b'{"a": NaN}')
    with pytest.raises(P.CheckRequired):
        RC.strict(b'{"a": 1, "a": 2}')
    assert RC.strict(b'{"a": 1.5}') == {"a": 1.5}
