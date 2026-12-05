"""POC7-11 기록 흐름 · 잠긴 입력 사본 · 자료 무결성 · 당시 코드 보관 · 독립 검산 · 기록 밖 고정값 · 명령
(합성 봉인 DB · 합성 코스피 파일 · 라이브 DB · 실제 연구 폴더 안 씀 · PLAN §4 · AC1 · AC4)."""

from __future__ import annotations

import dataclasses
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.drawdown_allocation import flow as FL
from app.drawdown_allocation import protocol as P
from app.drawdown_allocation import records as RR
from app.drawdown_allocation import verify as VF
from app.drawdown_allocation import verify_sum as VS
from app.drawdown_allocation.protocol import INPUT_FILE, CheckRequired
from app.entry_timing.protocol import dumps
from scripts import run_drawdown_allocation as CLI
from tests import _poc7_11_fixture as FX

NOW = datetime(2026, 12, 5, tzinfo=timezone.utc)
PINS: dict = {}


def _at(minute: int) -> datetime:
    return NOW.replace(minute=minute)


def _ready(tmp: Path, **kw):
    """count → 기대값을 그 실측으로 둔 설정."""
    cfg = FX.flow_cfg(tmp, **kw)
    cnt = FL.count(cfg, _at(0))["counts"]
    return dataclasses.replace(cfg, expected=cnt), cnt


@pytest.fixture()
def done(tmp_path):
    cfg, cnt = _ready(tmp_path, skip=3)
    lk = FL.lock(cfg, _at(1))
    out = FL.run(cfg, _at(2))
    PINS[str(cfg.root)] = FX.pins(cfg)
    return cfg, cnt, lk, out


def _v(cfg, minute: int, **kw) -> dict:
    return VF.verify(cfg, _at(minute), anchors=PINS[str(cfg.root)], **kw)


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


# ── 분모 · 잠금 · 실행 ───────────────────────────────────────────────────────


def test_count_has_no_confirm_span_signals_or_results(tmp_path):
    cfg = FX.flow_cfg(tmp_path, skip=3)
    rec = FL.count(cfg, _at(0))
    c = rec["counts"]
    assert set(c) == {"data", "prep", "confirm"}
    assert set(c["confirm"]) == {
        "data",
        "months",
        "month_firsts",
        "calendar_days",
        "years",
    }
    assert c["data"]["axis"]["common_days"] == len(FX.PATH)
    assert c["data"]["axis"]["days"] == len(FX.PATH) + 3
    p = c["prep"]
    assert len(p["cases"]) == 1 and p["trades"] == 3 and 0.9 < p["w_fix"] < 1.0
    assert all(o[2] is None or o[2] < "2021-01-01" for o in p["orders"])
    assert (tmp_path / "root" / "counts" / f"{rec['id']}.json").is_file()
    assert not (tmp_path / "root" / "locks").exists()


def test_lock_needs_expected_and_matching_counts(tmp_path):
    cfg = FX.flow_cfg(tmp_path)
    with pytest.raises(CheckRequired, match="기대값이 비어"):
        FL.lock(cfg, _at(1))
    with pytest.raises(CheckRequired, match="분모가 기대값과 다름"):
        FL.lock(dataclasses.replace(cfg, expected={"prep": {}}), _at(1))


def test_lock_copies_input_and_records_it(done):
    cfg, cnt, lk, _ = done
    d = _rd(cfg, f"locks/{lk['id']}")
    body = (d / INPUT_FILE).read_bytes()
    doc = json.loads(body)
    assert doc["schema"] == P.SCHEMA["input"] and doc["rows"][-1][0] == cfg.axis_end
    assert lk["input"]["rows"] == len(FX.PATH) and lk["input"]["sha256"] == RR.sha(body)
    assert lk["counts"] == json.loads(dumps(cnt))
    assert set(lk["code"]) == set(P.CODE_FILES)
    assert lk["recipe"]["decided"] == P.DECIDED


def test_run_once_files_and_archive(done):
    cfg, _, lk, out = done
    run = out["run"]
    assert run["status"] == "OK" and set(run["files"]) == set(RR.RUN_FILES)
    rep = out["report"]
    assert rep["w_fix"] == lk["counts"]["prep"]["w_fix"] and rep["complete"] == 2
    rows = json.loads(_rd(cfg, f"locks/{lk['id']}/run/rows.json").read_bytes())
    assert rows["dates"][0] >= "2021-01-01" and set(rows["curve"]) == set(P.COSTS)
    with pytest.raises(CheckRequired, match="이미 실행"):
        FL.run(cfg, _at(3))
    man = json.loads(_rd(cfg, f"code_archive/{lk['id']}/manifest.json").read_text())
    assert set(P.CODE_FILES) | set(P.ARCHIVE_EXTRA) <= set(man["files"])


def test_code_files_cover_loaded_calc_modules():
    """잠금 대상 = 계산 경로가 실제로 부르는 app 모듈 전부(기록 · 글 · 검산 · 잠금 도구 제외)."""
    import subprocess
    import sys

    code = (
        "import sys; import app.drawdown_allocation.study, app.drawdown_allocation.flow;"
        "print('\\n'.join(sorted(m.__file__ for n, m in sys.modules.items()"
        " if (n == 'app' or n.startswith('app.')) and getattr(m, '__file__', None))))"
    )
    out = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        cwd=str(P.REPO),
        check=True,
    ).stdout.split()
    rel = {Path(f).resolve().relative_to(P.REPO).as_posix() for f in out}
    tools = {
        "app/drawdown_allocation/records.py",
        "app/drawdown_allocation/report.py",
    }
    skip = (
        "app/candidate_",
        "app/entry_timing/classify",
        "app/entry_timing/study",
        "app/entry_timing/weekly",
    )
    calc = {r for r in rel if not r.startswith(skip)}
    assert calc - tools == set(P.CODE_FILES)


def test_report_md_matches_independent_writer(done):
    cfg, _, lk, out = done
    md = _rd(cfg, f"locks/{lk['id']}/run/report.md").read_text(encoding="utf-8")
    assert md == VF.report_text(json.loads(dumps(out["report"])))
    assert "## 7. 사례(확인 구간 · 완결 2건)" in md and "(60 초과)" in md


# ── 검산 ────────────────────────────────────────────────────────────────────


def test_verify_match_and_record(done):
    cfg, *_ = done
    rec = _v(cfg, 4)
    assert rec["status"] == "MATCH", rec["mismatches"]
    assert rec["checked"] > 5000 and set(rec["files"]) == set(RR.SNAP_FILES)
    assert set(rec["code"]) == set(P.VERIFY_CODE) and rec["source_checked"] is True


def test_verify_detects_changed_recompute(done):
    cfg, _, lk, _ = done
    raw = _rd(cfg, f"locks/{lk['id']}/{INPUT_FILE}").read_bytes()
    rc = VS.recompute(cfg, raw)
    rc["rows"]["curve"]["cost20"]["signal"]["values"][5] += 1e-6
    assert _v(cfg, 5, got=rc)["status"] == "MISMATCH"
    rc = VS.recompute(cfg, raw)
    rc["counts"]["prep"]["w_fix"] += 1e-9
    rec = _v(cfg, 6, got=rc)
    assert rec["status"] == "MISMATCH" and any("분모" in m for m in rec["mismatches"])


def test_verify_names_boundary_difference(done):
    """값이 허용차 안이어도 기준 충족 여부가 갈리면 '경계 차이'로 밝힌다(판정 §3)."""
    cfg, _, lk, out = done
    raw = _rd(cfg, f"locks/{lk['id']}/{INPUT_FILE}").read_bytes()
    rc = VS.recompute(cfg, raw)
    t1 = rc["report"]["conds"]["cost20"]["t1"]
    rc["report"]["conds"]["cost20"]["t1"] = not t1
    rec = _v(cfg, 5, got=rc)
    assert rec["status"] == "MISMATCH"
    assert any(m.startswith("경계 차이") for m in rec["mismatches"])


def test_tampered_result_without_rehash_is_check_required(done):
    cfg, _, lk, _ = done
    md = _rd(cfg, f"locks/{lk['id']}/run/report.md")
    md.write_bytes(md.read_bytes() + b" ")
    with pytest.raises(CheckRequired, match="해시가 다름"):
        _v(cfg, 7)
    assert CLI.main(["verify"], cfg) == 2


@pytest.mark.parametrize("edit", ["rows", "report", "md"])
def test_rehashed_result_edits_are_mismatch(done, edit):
    cfg, _, lk, _ = done
    lid = lk["id"]
    if edit == "rows":
        rows = json.loads(_rd(cfg, f"locks/{lid}/run/rows.json").read_bytes())
        rows["curve"]["cost40"]["fixed"]["weights"][10] += 1e-9
        _rehash_result(cfg, lid, "rows.json", dumps(rows))
    elif edit == "report":
        rep = json.loads(_rd(cfg, f"locks/{lid}/run/report.json").read_bytes())
        rep["cases"][0]["complete"] = False
        _rehash_result(cfg, lid, "report.json", dumps(rep))
    else:
        p = _rd(cfg, f"locks/{lid}/run/report.md")
        body = p.read_bytes().replace("완결 2건".encode(), "완결 3건".encode(), 1)
        _rehash_result(cfg, lid, "report.md", body)
    rec = VF.verify(cfg, _at(5), anchors=FX.pins(cfg))  # 고정값도 새 바이트에 맞춰도
    assert rec["status"] == "MISMATCH"


def _source_state(cfg, tmp: Path, state: str) -> None:
    src = Path(cfg.kospi_src)
    if state == "absent":
        src.rename(tmp / "away.json")
    elif state == "changed":
        src.write_bytes(src.read_bytes().replace(b'"test"', b'"other"'))


def _tamper(cfg, lid: str, kind: str) -> None:
    if kind == "input":
        p = _rd(cfg, f"locks/{lid}/{INPUT_FILE}")
        doc = json.loads(p.read_bytes())
        doc["rows"][0][1] = round(doc["rows"][0][1] + 0.01, 2)
        body = dumps(doc)
        p.write_bytes(body)
        lk = json.loads(_rd(cfg, f"locks/{lid}/lock.json").read_bytes())
        lk["input"]["sha256"] = RR.sha(body)
        _rehash_lock(cfg, lid, lk)
    elif kind == "results":
        rep = json.loads(_rd(cfg, f"locks/{lid}/run/report.json").read_bytes())
        rep["complete"] += 1
        _rehash_result(cfg, lid, "report.json", dumps(rep))
    elif kind == "lock_env":
        lk = json.loads(_rd(cfg, f"locks/{lid}/lock.json").read_bytes())
        lk["env"]["numpy"] = "0.0.0"
        _rehash_lock(cfg, lid, lk)


@pytest.mark.parametrize("state", ["checked", "absent", "changed"])
@pytest.mark.parametrize("kind", ["none", "input", "results", "lock_env"])
def test_anchor_matrix_source_state_by_rehashed_tamper(done, tmp_path, state, kind):
    cfg, _, lk, _ = done
    _tamper(cfg, lk["id"], kind)
    _source_state(cfg, tmp_path, state)
    rec = _v(cfg, 5)
    if kind == "none":
        assert rec["status"] == "MATCH", rec["mismatches"]
        assert rec["source_checked"] is (state == "checked")
        return
    assert rec["status"] == "MISMATCH"
    want = "run.json 이 기록 밖" if kind == "results" else "lock.json 이 기록 밖"
    assert want in " | ".join(rec["mismatches"])


def test_no_anchor_or_newer_anchor_cannot_match(done):
    cfg, _, lk, _ = done
    rec = VF.verify(cfg, _at(5), anchors={})
    assert any(
        "기록 밖 고정값(verify.ANCHORS)에 이 잠금이 없음" in m
        for m in rec["mismatches"]
    )
    fake = {"lock_sha256": "1" * 64, "run_sha256": "2" * 64}
    later = dict(PINS[str(cfg.root)], **{"29991231T000000Z_deadbeef": fake})
    got = " | ".join(VF.verify(cfg, _at(6), anchors=later)["mismatches"])
    assert "고정값의 마지막 잠금" in got and "고정값에 있는 잠금 폴더가 없음" in got


def test_official_anchors_shape():
    for pin in VF.ANCHORS.values():
        assert set(pin) == VF.ANCHOR_KEYS and all(len(x) == 64 for x in pin.values())


def test_traces_and_extra_files(done):
    cfg, _, lk, _ = done
    lid = lk["id"]
    (_rd(cfg, f"locks/{lid}/run") / ".DS_Store").write_bytes(b"x")
    assert _v(cfg, 5)["status"] == "MATCH"
    (_rd(cfg, f"locks/{lid}/run") / ".hidden").write_bytes(b"x")
    assert _v(cfg, 6)["status"] == "MISMATCH"
    os.remove(_rd(cfg, f"locks/{lid}/run") / ".hidden")
    _rd(cfg, "code_archive/20261206T000000Z_deadbeef").mkdir()
    rec = _v(cfg, 7)
    assert any("잠금 폴더가 없는 당시 코드 보관" in m for m in rec["mismatches"])


def test_unreadable_source_reproduces_from_locked_copy(done):
    cfg, *_ = done
    src = Path(cfg.kospi_src)
    os.chmod(src, 0)
    try:
        rec = _v(cfg, 5)
    finally:
        os.chmod(src, 0o644)
    assert rec["status"] == "MATCH", rec["mismatches"]
    assert rec["source_checked"] is False


def test_source_path_wording_is_not_identity(done, tmp_path):
    cfg, *_ = done
    moved = tmp_path / "elsewhere" / "kospi_moved.json"
    moved.parent.mkdir()
    shutil.copy(cfg.kospi_src, moved)
    rec = VF.verify(
        dataclasses.replace(cfg, kospi_src=moved), _at(5), anchors=PINS[str(cfg.root)]
    )
    assert rec["status"] == "MATCH", rec["mismatches"]


# ── 자료 무결성 · 다시 잠금 · 판정 값 ─────────────────────────────────────────


def test_tampered_input_copy_blocks_run(tmp_path):
    cfg, _ = _ready(tmp_path)
    lk = FL.lock(cfg, _at(1))
    p = _rd(cfg, f"locks/{lk['id']}/{INPUT_FILE}")
    p.write_bytes(p.read_bytes().replace(b'"TEST"', b'"TESX"', 1))
    with pytest.raises(CheckRequired, match="입력 사본 해시"):
        FL.run(cfg, _at(2))


def test_source_integrity_failures(tmp_path):
    cfg = FX.flow_cfg(tmp_path)
    with pytest.raises(CheckRequired, match="원본 해시"):
        FL.count(dataclasses.replace(cfg, kospi_sha="0" * 64), _at(0))
    doc = json.loads(Path(cfg.kospi_src).read_text())
    del doc["rows"][100]
    p1 = tmp_path / "k1.json"
    p1.write_text(json.dumps(doc))
    with pytest.raises(CheckRequired, match="069500 축과 다름"):
        FL.count(dataclasses.replace(cfg, kospi_src=p1, kospi_sha=None), _at(0))
    doc = json.loads(Path(cfg.kospi_src).read_text())
    doc["rows"][10][1] = 2000.001
    p2 = tmp_path / "k2.json"
    p2.write_text(json.dumps(doc))
    with pytest.raises(CheckRequired, match="소수 둘째 자리"):
        FL.count(dataclasses.replace(cfg, kospi_src=p2, kospi_sha=None), _at(0))


def test_missing_etf_day_is_undecidable_not_stop(tmp_path):
    """069500 결측(입력은 일치) = 판정 '판정 불가' · 자료 무결성 실패와 다르게 멈추지 않음(PLAN §3-4)."""
    probe = FX.flow_cfg(tmp_path / "a")
    mf = FL.count(probe, _at(0))["counts"]["confirm"]["month_firsts"]
    days = [FX.iso(d) for d in FX.KF.trading_dates(len(FX.PATH), start=FX.START)]
    cfg, _ = _ready(tmp_path / "b", zero_vol=(days.index(mf[2]),))
    FL.lock(cfg, _at(1))
    out = FL.run(cfg, _at(2))
    assert out["report"]["judge"]["code"] == "UNDECIDABLE"
    assert out["report"]["summary"] is None and "시가" in out["report"]["missing"][0]
    assert VF.verify(cfg, _at(3), anchors=FX.pins(cfg))["status"] == "MATCH"


def test_decided_values_guard(tmp_path, monkeypatch):
    cfg = FX.flow_cfg(tmp_path)
    monkeypatch.setattr(P, "T1_MDD_FIX", 0.02)
    with pytest.raises(CheckRequired, match="판정 값"):
        FL.count(cfg, _at(0))


def test_reused_threshold_guard(tmp_path, monkeypatch):
    from app.drawdown_reentry import protocol as DP

    cfg = FX.flow_cfg(tmp_path)
    monkeypatch.setattr(DP, "DROP", (8, 10))
    with pytest.raises(CheckRequired, match="POC7-10 신호 문턱"):
        FL.count(cfg, _at(0))


def test_relock_rules(done):
    cfg, *_ = done
    with pytest.raises(CheckRequired, match="사유"):
        FL.lock(cfg, _at(8))
    with pytest.raises(CheckRequired, match="코드가 앞 잠금"):
        FL.lock(cfg, _at(9), reason="정정 시험")


def test_run_refuses_changed_settings(tmp_path, monkeypatch):
    cfg, _ = _ready(tmp_path)
    FL.lock(cfg, _at(1))
    monkeypatch.setattr(FL, "env", lambda: {"python": "0.0", "numpy": "0"})
    with pytest.raises(CheckRequired, match="환경이 잠금과 다름"):
        FL.run(cfg, _at(2))


# ── 명령 ────────────────────────────────────────────────────────────────────


def test_cli_needs_check_and_count(tmp_path, capsys):
    assert CLI.needs_check("verify", {"status": "MISMATCH"}) is True
    assert CLI.needs_check("run", {"status": "x"}) is False
    cfg = FX.flow_cfg(tmp_path)
    assert CLI.main(["count"], cfg) == 0
    last = capsys.readouterr().out.strip().splitlines()[-1]
    got = json.loads(last[7:])
    assert (
        last.startswith("RESULT ")
        and got["prep_cases"] == 1
        and got["prep_trades"] == 3
    )


def test_cli_lock_without_expected_is_check_required(tmp_path, capsys):
    cfg = FX.flow_cfg(tmp_path)
    assert CLI.main(["lock"], cfg) == 2
    assert "CHECK_REQUIRED" in capsys.readouterr().out


def test_fixed_target_must_equal_locked_value_bit_for_bit(done):
    """M6 — 월초 체결 목표가 잠근 값과 1e-15 만 달라도(허용차 안) 불일치."""
    cfg, _, lk, _ = done
    lid = lk["id"]
    rows = json.loads(_rd(cfg, f"locks/{lid}/run/rows.json").read_bytes())
    rows["curve"]["cost20"]["fixed"]["fills"][3][1] += 1e-15
    _rehash_result(cfg, lid, "rows.json", dumps(rows))
    rec = VF.verify(cfg, _at(5), anchors=FX.pins(cfg))
    assert rec["status"] == "MISMATCH"
    assert any("고정 비중 체결 목표" in m for m in rec["mismatches"])


def test_verify_record_has_empty_notes_on_regular_data(done):
    cfg, *_ = done
    rec = _v(cfg, 4)
    assert rec["status"] == "MATCH" and rec["notes"] == []
