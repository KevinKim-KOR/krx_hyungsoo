"""POC7-10 기록 강화 · 실행 방어 — 해시를 다시 맞춘 손편집 · 폴더 · 보관 코드 · 입력 사본 재고정 · 정정 잠금(PLAN §5 · §2-6)."""

from __future__ import annotations

import dataclasses
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.drawdown_reentry import flow as FL
from app.drawdown_reentry import protocol as P
from app.drawdown_reentry import records as RR
from app.drawdown_reentry import verify as VF
from app.drawdown_reentry.protocol import INPUT_FILE, CheckRequired
from app.entry_timing.protocol import dumps
from scripts import run_drawdown_reentry as CLI
from tests import _poc7_10_fixture as FX

NOW = datetime(2026, 12, 3, tzinfo=timezone.utc)


def _at(minute: int) -> datetime:
    return NOW.replace(minute=minute)


def _ready(tmp: Path, **kw):
    cfg = FX.flow_cfg(tmp, **kw)
    cnt = FL.count(cfg, _at(0))["counts"]
    return dataclasses.replace(cfg, expected=cnt)


PINS: dict = {}  # 연구 폴더 → 실행 직후 잰 기록 밖 고정값(손편집 전)


def _pin(cfg) -> None:
    PINS[str(cfg.root)] = FX.pins(cfg)


def _v(cfg, minute: int) -> dict:
    return VF.verify(cfg, _at(minute), anchors=PINS[str(cfg.root)])


@pytest.fixture()
def done(tmp_path):
    cfg = _ready(tmp_path)
    lk = FL.lock(cfg, _at(1))
    FL.run(cfg, _at(2))
    _pin(cfg)
    return cfg, lk["id"]


def _rd(cfg, rel) -> Path:
    return Path(cfg.root) / rel


def _rehash_result(cfg, lid: str, name: str, body: bytes) -> None:
    """결과 파일을 바꾸고 run.json 의 파일 해시를 맞춘다(해시 연결은 그대로 성립)."""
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


@pytest.mark.parametrize(
    "edit",
    ["delete_row", "dup_row", "drop_field", "bool_to_int", "float_to_int", "reorder"],
)
def test_rehashed_row_edits_are_mismatch(done, edit):
    cfg, lid = done
    rows = _rows(cfg, lid)
    if edit == "delete_row":
        rows.pop()
    elif edit == "dup_row":
        rows.append(rows[0])
    elif edit == "drop_field":
        del rows[0]["costs"]["cost20"]["wait_missed"]
    elif edit == "bool_to_int":
        rows[0]["split"] = int(rows[0]["split"])
    elif edit == "float_to_int":
        rows[0]["costs"]["cost20"]["fees_a"] = 0
    else:
        rows.reverse()
    _rehash_result(cfg, lid, "rows.json", dumps(rows))
    rec = _v(cfg, 5)
    assert rec["status"] == "MISMATCH" and rec["mismatches"]


def test_rehashed_report_edits_are_mismatch(done):
    cfg, lid = done
    p = _rd(cfg, f"locks/{lid}/run/report.json")
    rep = json.loads(p.read_bytes())
    del rep["spans"]["prep"]["boot_cases"]
    _rehash_result(cfg, lid, "report.json", dumps(rep))
    rec = _v(cfg, 5)
    assert rec["status"] == "MISMATCH"
    assert any("형식표" in m for m in rec["mismatches"])


def test_rehashed_report_md_one_char_is_mismatch(done):
    cfg, lid = done
    md = (
        _rd(cfg, f"locks/{lid}/run/report.md")
        .read_bytes()
        .replace("보유".encode(), "보우".encode(), 1)
    )
    _rehash_result(cfg, lid, "report.md", md)
    rec = _v(cfg, 5)
    assert rec["status"] == "MISMATCH" and any(
        "report.md" in m for m in rec["mismatches"]
    )


def test_extra_files_and_marker_edits_are_mismatch(done):
    cfg, lid = done
    _rd(cfg, f"locks/{lid}/stray.txt").write_text("x")
    _rd(cfg, f"locks/{lid}/run/extra.json").write_text("{}")
    st = _rd(cfg, f"locks/{lid}/run/started.json")
    st.write_bytes(st.read_bytes().replace(b'"at"', b'"at" ', 1))
    rec = _v(cfg, 5)
    got = " | ".join(rec["mismatches"])
    assert (
        "잠금 폴더 파일 목록" in got
        and "실행 폴더 파일 목록" in got
        and "시작 표지" in got
    )


def test_archive_edits_are_mismatch(done):
    cfg, lid = done
    base = _rd(cfg, f"code_archive/{lid}")
    target = base / "files" / "app/drawdown_reentry/report.py"
    target.write_text("# forged\n")
    man = json.loads((base / "manifest.json").read_bytes())
    man["files"]["app/drawdown_reentry/report.py"] = RR.sha(b"# forged\n")
    body = dumps(man)
    (base / "manifest.json").write_bytes(body)
    run_p = _rd(cfg, f"locks/{lid}/run/run.json")
    run = json.loads(run_p.read_bytes())
    run["archive_sha256"] = RR.sha(body)
    run_p.write_bytes(dumps(run))
    rec = _v(cfg, 5)
    assert any("기록 · 글 · 명령" in m for m in rec["mismatches"])


def test_lock_field_edits_are_mismatch(done):
    cfg, lid = done
    lk = json.loads(_rd(cfg, f"locks/{lid}/lock.json").read_bytes())
    lk["input"]["rows"] += 1
    _rehash_lock(cfg, lid, lk)
    rec = _v(cfg, 5)
    assert any("입력 사본 칸" in m for m in rec["mismatches"])


def test_input_copy_edit_with_consistent_hashes_is_caught(done):
    cfg, lid = done
    p = _rd(cfg, f"locks/{lid}/{INPUT_FILE}")
    doc = json.loads(p.read_bytes())
    doc["rows"][5][1] = round(doc["rows"][5][1] + 1.0, 2)
    body = dumps(doc)
    p.write_bytes(body)
    lk = json.loads(_rd(cfg, f"locks/{lid}/lock.json").read_bytes())
    lk["input"]["sha256"] = RR.sha(body)
    _rehash_lock(cfg, lid, lk)
    rec = _v(cfg, 5)
    assert rec["status"] == "MISMATCH"
    assert any("원본에서 다시 뽑은 행" in m for m in rec["mismatches"])


def test_input_copy_edit_between_lock_and_run_blocks_run(tmp_path):
    cfg = _ready(tmp_path)
    lk = FL.lock(cfg, _at(1))
    lid = lk["id"]
    p = _rd(cfg, f"locks/{lid}/{INPUT_FILE}")
    doc = json.loads(p.read_bytes())
    doc["rows"][5][1] = round(doc["rows"][5][1] + 1.0, 2)
    body = dumps(doc)
    p.write_bytes(body)
    lk["input"]["sha256"] = RR.sha(body)
    _rd(cfg, f"locks/{lid}/lock.json").write_bytes(dumps(lk))
    with pytest.raises(CheckRequired, match="원본에서 다시 만든 사본"):
        FL.run(cfg, _at(2))


def test_reformatted_input_copy_blocks_run(tmp_path):
    cfg = _ready(tmp_path)
    lk = FL.lock(cfg, _at(1))
    lid = lk["id"]
    p = _rd(cfg, f"locks/{lid}/{INPUT_FILE}")
    body = json.dumps(
        json.loads(p.read_bytes()), ensure_ascii=False
    ).encode()  # 내용 같음 · 꼴 다름
    p.write_bytes(body)
    lk["input"]["sha256"] = RR.sha(body)
    _rd(cfg, f"locks/{lid}/lock.json").write_bytes(dumps(lk))
    with pytest.raises(CheckRequired, match="쓰기 형식"):
        FL.run(cfg, _at(2))


def test_source_absent_at_run_then_restored_for_verify(tmp_path):
    """검증자 r1 F1 반대 방향 — 원본 없이 실행 · 원본이 돌아온 뒤 검산 = 일치(원본과 다시 대조)."""
    cfg = _ready(tmp_path)
    FL.lock(cfg, _at(1))
    src = Path(cfg.kospi_src)
    src.rename(tmp_path / "moved.json")
    out = FL.run(cfg, _at(2))
    _pin(cfg)
    assert out["run"]["source_checked"] is False
    rec = _v(cfg, 3)
    assert rec["status"] == "MATCH", rec["mismatches"]
    assert rec["source_checked"] is False
    assert set(rec["code"]) == set(P.VERIFY_CODE)
    (tmp_path / "moved.json").rename(src)
    back = _v(cfg, 4)
    assert back["status"] == "MATCH", back["mismatches"]
    assert back["source_checked"] is True


def test_source_removed_or_changed_after_run_still_reproduces(done, tmp_path):
    """검증자 r1 F1 — 원본과 함께 실행 · 검산 때 원본이 없어지거나 바뀌어도 잠긴 사본으로 일치."""
    cfg, _ = done
    src = Path(cfg.kospi_src)
    keep = src.read_bytes()
    src.rename(tmp_path / "gone.json")
    gone = _v(cfg, 5)
    assert gone["status"] == "MATCH", gone["mismatches"]
    assert gone["source_checked"] is False
    src.write_bytes(keep.replace(b'"test"', b'"other"'))  # 같은 자리 · 다른 내용
    changed = _v(cfg, 6)
    assert changed["status"] == "MATCH", changed["mismatches"]
    assert changed["source_checked"] is False
    src.write_bytes(keep)
    again = _v(cfg, 7)
    assert again["status"] == "MATCH" and again["source_checked"] is True


def test_verify_record_has_code_and_source_checked(done):
    cfg, _ = done
    rec = _v(cfg, 5)
    assert rec["status"] == "MATCH" and rec["source_checked"] is True
    bad = dict(rec, status="MATCH", mismatches=["x"])
    assert RR.verify_shape(bad, rec["id"])
    assert RR.verify_shape(dict(rec, code={}), rec["id"])
    assert RR.verify_shape(dict(rec, source_checked="yes"), rec["id"])


def test_missing_result_file_is_check_required(done):
    cfg, lid = done
    _rd(cfg, f"locks/{lid}/run/rows.json").unlink()
    with pytest.raises(CheckRequired):
        _v(cfg, 5)
    assert CLI.main(["verify"], cfg) == 2


def test_strict_loads_refuses_duplicates_nan_and_hand_edits():
    for raw in (b'{"a": 1, "a": 2}', b'{"a": NaN}', b'{"a":1}'):
        with pytest.raises(CheckRequired):
            RR.strict_loads(raw, "x")


@pytest.mark.parametrize("what", ["decided", "env", "recipe", "code", "aux", "want"])
def test_run_refuses_changed_inputs(tmp_path, monkeypatch, what):
    cfg = _ready(tmp_path)
    FL.lock(cfg, _at(1))
    if what == "decided":
        monkeypatch.setattr(P, "GAIN_BA", 0.003)
    elif what == "env":
        monkeypatch.setattr(FL, "env", lambda: {"python": "0", "numpy": "0"})
    elif what == "recipe":
        monkeypatch.setattr(FL, "recipe", lambda c: {"x": 1})
    elif what == "code":
        monkeypatch.setattr(FL, "code_hashes", lambda r: {"x": "0" * 64})
    elif what == "aux":
        monkeypatch.setattr(FL, "aux_hashes", lambda r: {"x": "0" * 64})
    else:
        cfg = dataclasses.replace(cfg, expected={"spans": {}})
    with pytest.raises(CheckRequired):
        FL.run(cfg, _at(2))
    assert not _rd(cfg, "code_archive").exists()


def test_lock_is_atomic_and_leaves_no_temp(tmp_path):
    cfg = _ready(tmp_path)
    lk = FL.lock(cfg, _at(1))
    names = sorted(p.name for p in _rd(cfg, "locks").iterdir())
    assert names == [lk["id"]]
    assert sorted(p.name for p in _rd(cfg, f"locks/{lk['id']}").iterdir()) == [
        "kospi_used.json",
        "lock.json",
    ]


def test_relock_after_results_even_if_run_folder_deleted(done):
    cfg, lid = done
    shutil.rmtree(_rd(cfg, f"locks/{lid}/run"))
    with pytest.raises(CheckRequired, match="코드가 앞 잠금"):
        FL.lock(cfg, _at(9), reason="정정 시험")


def test_relock_refuses_orphan_archive(done):
    cfg, lid = done
    shutil.rmtree(_rd(cfg, f"locks/{lid}"))
    with pytest.raises(CheckRequired, match="당시 코드 보관"):
        FL.lock(cfg, _at(9))


def test_relock_after_results_cannot_change_counts(done, monkeypatch):
    cfg, _ = done
    monkeypatch.setattr(
        FL, "code_hashes", lambda r: {k: "1" * 64 for k in P.CODE_FILES}
    )
    monkeypatch.setattr(FL.ST, "counts", lambda cases, line: {"spans": {}})
    bad = dataclasses.replace(cfg, expected={"spans": {}})
    with pytest.raises(CheckRequired, match="분모"):
        FL.lock(bad, _at(9), reason="정정 시험")


def test_lock_shape_checks_env_and_previous_run(done):
    cfg, lid = done
    lk = json.loads(_rd(cfg, f"locks/{lid}/lock.json").read_bytes())
    assert not RR.lock_shape(lk, lid)
    assert RR.lock_shape(dict(lk, env={"python": "3"}), lid)
    assert RR.lock_shape(dict(lk, previous_run={"x": 1}), lid)
    assert RR.lock_shape(dict(lk, aux_code={}), lid)
