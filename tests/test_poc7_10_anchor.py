"""POC7-10 검산 기록 밖 고정값(verify.ANCHORS) 경계 — 검증자 r2 F2 · 제출 전 반박 검토 r2 가장자리.

원본 상태(있음 · 없음 · 바뀜 · 읽기 실패) × 해시를 다시 맞춘 손상(입력 · 결과 · 보관 코드 · 잠금 칸) · 고정값 없음 ·
현재 잠금 증명(고정값의 마지막 잠금 · 지운 잠금 흔적) · 운영체제 메타 파일 · 빈 보관 폴더 · 원본 경로 표기 · 파일 시스템 오류.
"""

from __future__ import annotations

import dataclasses
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.drawdown_reentry import flow as FL
from app.drawdown_reentry import records as RR
from app.drawdown_reentry import verify as VF
from app.drawdown_reentry.protocol import INPUT_FILE, CheckRequired
from app.entry_timing.protocol import dumps
from tests import _poc7_10_fixture as FX

NOW = datetime(2026, 12, 3, tzinfo=timezone.utc)
PINS: dict = {}


def _at(minute: int) -> datetime:
    return NOW.replace(minute=minute)


@pytest.fixture()
def done(tmp_path):
    cfg = FX.flow_cfg(tmp_path)
    cfg = dataclasses.replace(cfg, expected=FL.count(cfg, _at(0))["counts"])
    lk = FL.lock(cfg, _at(1))
    FL.run(cfg, _at(2))
    PINS[str(cfg.root)] = FX.pins(cfg)
    return cfg, lk["id"]


def _v(cfg, minute: int) -> dict:
    return VF.verify(cfg, _at(minute), anchors=PINS[str(cfg.root)])


def _rd(cfg, rel) -> Path:
    return Path(cfg.root) / rel


def _rehash_result(cfg, lid: str, name: str, body: bytes) -> None:
    d = _rd(cfg, f"locks/{lid}/run")
    (d / name).write_bytes(body)
    run = json.loads((d / "run.json").read_bytes())
    run["files"][name] = RR.sha(body)
    (d / "run.json").write_bytes(dumps(run))


def _rehash_lock(cfg, lid: str, lk: dict) -> None:
    body = dumps(lk)
    _rd(cfg, f"locks/{lid}/lock.json").write_bytes(body)
    run_p = _rd(cfg, f"locks/{lid}/run/run.json")
    run = json.loads(run_p.read_bytes())
    run["lock_sha256"] = RR.sha(body)
    run_p.write_bytes(dumps(run))


def _rows(cfg, lid):
    return json.loads(_rd(cfg, f"locks/{lid}/run/rows.json").read_bytes())


# ── 기록 밖 고정값(검증자 r2 F2) — 원본 상태 × 해시를 다시 맞춘 손상 표 ─────────────────


def _source_state(cfg, tmp: Path, state: str) -> None:
    src = Path(cfg.kospi_src)
    if state == "absent":
        src.rename(tmp / "away.json")
    elif state == "changed":
        src.write_bytes(src.read_bytes().replace(b'"test"', b'"other"'))


def _tamper(cfg, lid: str, kind: str) -> None:
    """해시 연결을 모두 다시 맞춘 손상(입력 · 결과 · 보관 코드 · 잠금 칸)."""
    if (
        kind == "input"
    ):  # F2 재현: 잠긴 입력 첫 행 종가 +0.01 · 잠금 · 실행 해시를 새 바이트에 맞춤
        p = _rd(cfg, f"locks/{lid}/{INPUT_FILE}")
        doc = json.loads(p.read_bytes())
        doc["rows"][0][1] = round(doc["rows"][0][1] + 0.01, 2)
        body = dumps(doc)
        p.write_bytes(body)
        lk = json.loads(_rd(cfg, f"locks/{lid}/lock.json").read_bytes())
        lk["input"]["sha256"] = RR.sha(body)
        _rehash_lock(cfg, lid, lk)
    elif kind == "results":
        rows = _rows(cfg, lid)
        rows[0]["alerts"] += 1
        _rehash_result(cfg, lid, "rows.json", dumps(rows))
    elif kind == "archive":
        base = _rd(cfg, f"code_archive/{lid}")
        rel = "app/drawdown_reentry/signals.py"
        (base / "files" / rel).write_text("# forged\n")
        man = json.loads((base / "manifest.json").read_bytes())
        man["files"][rel] = RR.sha(b"# forged\n")
        lk = json.loads(_rd(cfg, f"locks/{lid}/lock.json").read_bytes())
        lk["code"][rel] = RR.sha(b"# forged\n")
        _rehash_lock(cfg, lid, lk)
        mbody = dumps(man)
        (base / "manifest.json").write_bytes(mbody)
        run_p = _rd(cfg, f"locks/{lid}/run/run.json")
        run = json.loads(run_p.read_bytes())
        run["archive_sha256"] = RR.sha(mbody)
        run_p.write_bytes(dumps(run))
    elif kind == "lock_env":
        lk = json.loads(_rd(cfg, f"locks/{lid}/lock.json").read_bytes())
        lk["env"]["numpy"] = "0.0.0"
        _rehash_lock(cfg, lid, lk)


@pytest.mark.parametrize("state", ["checked", "absent", "changed"])
@pytest.mark.parametrize("kind", ["none", "input", "results", "archive", "lock_env"])
def test_anchor_matrix_source_state_by_rehashed_tamper(done, tmp_path, state, kind):
    cfg, lid = done
    _tamper(cfg, lid, kind)
    _source_state(cfg, tmp_path, state)
    rec = _v(cfg, 5)
    if kind == "none":
        assert rec["status"] == "MATCH", rec["mismatches"]
        assert rec["source_checked"] is (state == "checked")
        return
    assert rec["status"] == "MISMATCH"
    got = " | ".join(rec["mismatches"])
    want = (
        "run.json 이 기록 밖"
        if kind in ("results", "archive")
        else "lock.json 이 기록 밖"
    )
    assert want in got
    if kind == "archive":
        assert "lock.json 이 기록 밖" in got  # 잠금 코드 해시까지 바꿨으므로 둘 다


@pytest.mark.parametrize("state", ["checked", "absent", "changed"])
def test_no_anchor_cannot_match(done, tmp_path, state):
    cfg, lid = done
    _source_state(cfg, tmp_path, state)
    rec = VF.verify(cfg, _at(5), anchors={})
    assert rec["status"] == "MISMATCH"
    assert any(
        "기록 밖 고정값(verify.ANCHORS)에 이 잠금이 없음" in m
        for m in rec["mismatches"]
    )
    bad_pin = {lid: {"lock_sha256": "0" * 64}}  # 칸 모자람 = 없음과 같음
    assert VF.verify(cfg, _at(6), anchors=bad_pin)["status"] == "MISMATCH"


def test_official_anchor_is_the_real_lock():
    from app.drawdown_reentry import verify as V

    assert set(V.ANCHORS) == {"20261203T082950Z_c16dd4a1"}
    for pin in V.ANCHORS.values():
        assert set(pin) == V.ANCHOR_KEYS and all(len(x) == 64 for x in pin.values())


# ── 반박 검토 r2 가장자리 ─────────────────────────────────────────────────────


def test_newest_anchor_must_be_the_verified_lock(done):
    cfg, lid = done
    later = dict(
        PINS[str(cfg.root)],
        **{
            "29991231T000000Z_deadbeef": {
                "lock_sha256": "1" * 64,
                "run_sha256": "2" * 64,
            }
        },
    )
    rec = VF.verify(cfg, _at(5), anchors=later)
    got = " | ".join(rec["mismatches"])
    assert rec["status"] == "MISMATCH"
    assert "고정값의 마지막 잠금" in got and "고정값에 있는 잠금 폴더가 없음" in got


def test_traces_of_a_deleted_lock_are_mismatch(done):
    cfg, lid = done
    _rd(cfg, "code_archive/20261205T000000Z_deadbeef").mkdir()
    rec = _v(cfg, 5)
    assert any("잠금 폴더가 없는 당시 코드 보관" in m for m in rec["mismatches"])
    shutil.rmtree(_rd(cfg, "code_archive/20261205T000000Z_deadbeef"))
    fake = json.loads(sorted(_rd(cfg, "verify").iterdir())[-1].read_bytes())
    fake.update(id="20261205T000000Z_deadbeef", lock="20261205T000000Z_cafebabe")
    _rd(cfg, "verify/20261205T000000Z_deadbeef.json").write_bytes(dumps(fake))
    rec2 = _v(cfg, 6)
    assert any("없는 잠금을 가리키는 검산 이력" in m for m in rec2["mismatches"])


def test_os_metadata_files_are_ignored_but_other_extras_are_not(done):
    cfg, lid = done
    for rel in (
        f"locks/{lid}",
        f"locks/{lid}/run",
        f"code_archive/{lid}",
        f"code_archive/{lid}/files/app",
    ):
        (_rd(cfg, rel) / ".DS_Store").write_bytes(b"x")
        (_rd(cfg, rel) / "._lock.json").write_bytes(b"x")
    rec = _v(cfg, 5)
    assert rec["status"] == "MATCH", rec["mismatches"]
    (_rd(cfg, f"locks/{lid}/run") / ".hidden").write_bytes(b"x")
    assert _v(cfg, 6)["status"] == "MISMATCH"


def test_empty_folder_inside_archive_is_mismatch(done):
    cfg, lid = done
    (_rd(cfg, f"code_archive/{lid}/files") / "empty_dir").mkdir()
    rec = _v(cfg, 5)
    assert any("보관 폴더 파일이 목록과 다름" in m for m in rec["mismatches"])


def test_unreadable_source_reproduces_from_locked_copy(done):
    cfg, lid = done
    src = Path(cfg.kospi_src)
    os.chmod(src, 0)
    try:
        rec = _v(cfg, 5)
    finally:
        os.chmod(src, 0o644)
    assert rec["status"] == "MATCH", rec["mismatches"]
    assert rec["source_checked"] is False


def test_source_path_wording_is_not_identity(done, tmp_path):
    cfg, lid = done
    moved = tmp_path / "elsewhere" / "kospi_moved.json"
    moved.parent.mkdir()
    shutil.copy(cfg.kospi_src, moved)
    rec = VF.verify(
        dataclasses.replace(cfg, kospi_src=moved), _at(5), anchors=PINS[str(cfg.root)]
    )
    assert rec["status"] == "MATCH", rec[
        "mismatches"
    ]  # 같은 해시 · 다른 경로 = 같은 원본
    assert rec["source_checked"] is True


def test_filesystem_errors_are_check_required_before_recompute(done):
    cfg, lid = done
    vdir = _rd(cfg, "verify")
    vdir.mkdir(exist_ok=True)
    os.chmod(vdir, 0o500)
    try:
        with pytest.raises(CheckRequired, match="쓸 수 없음"):
            _v(cfg, 5)
    finally:
        os.chmod(vdir, 0o755)
    lockf = _rd(cfg, ".run.lock")
    lockf.unlink()
    lockf.mkdir()
    with pytest.raises(CheckRequired):
        _v(cfg, 6)
