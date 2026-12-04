"""POC7-10 기록 흐름 · 잠긴 입력 사본 · 자료 무결성 · 사전 등록 · 당시 코드 보관 · 독립 검산 대조 · 명령
(합성 봉인 DB · 합성 코스피 파일 · 라이브 DB · 실제 연구 폴더 안 씀 · 판정 §4-4 · §5)."""

from __future__ import annotations

import dataclasses
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.drawdown_reentry import flow as FL
from app.drawdown_reentry import protocol as P
from app.drawdown_reentry import records as RR
from app.drawdown_reentry import verify as VF
from app.drawdown_reentry import verify_sum as VS
from app.drawdown_reentry.protocol import INPUT_FILE, CheckRequired
from app.entry_timing.protocol import dumps
from scripts import run_drawdown_reentry as CLI
from tests import _krx_fixture as KF
from tests import _poc7_10_fixture as FX

NOW = datetime(2026, 12, 3, tzinfo=timezone.utc)


def _at(minute: int) -> datetime:
    return NOW.replace(minute=minute)


def _ready(tmp: Path, **kw):
    """count → 기대값을 그 실측으로 둔 설정."""
    cfg = FX.flow_cfg(tmp, **kw)
    cnt = FL.count(cfg, _at(0))["counts"]
    return dataclasses.replace(cfg, expected=cnt), cnt


@pytest.fixture()
def done(tmp_path):
    cfg, cnt = _ready(tmp_path)
    lk = FL.lock(cfg, _at(1))
    out = FL.run(cfg, _at(2))
    return cfg, cnt, lk, out


def test_count_records_denominators_without_results(tmp_path):
    cfg = FX.flow_cfg(tmp_path)
    rec = FL.count(cfg, _at(0))
    c = rec["counts"]
    assert c["data"]["axis"]["common_days"] == len(FX.CASE_PATH)
    assert c["data"]["axis"]["days"] == len(FX.CASE_PATH) + 3
    assert c["data"]["kospi"]["used_rows"] == len(FX.CASE_PATH)
    assert (
        c["data"]["kospi"]["source_rows"] == len(FX.CASE_PATH) + 2
    )  # 축 끝 뒤 행은 쓰지 않음
    assert [x["signal"] for x in c["cases"]] == [
        "split",
        "split",
        "split",
        "same_day",
        "none",
    ]
    assert c["spans"]["confirm"]["signal_split_episodes"] == 1
    assert (tmp_path / "root" / "counts" / f"{rec['id']}.json").is_file()
    assert not (tmp_path / "root" / "locks").exists()


def test_lock_needs_expected_and_matching_counts(tmp_path):
    cfg = FX.flow_cfg(tmp_path)
    with pytest.raises(CheckRequired, match="기대값이 비어"):
        FL.lock(cfg, _at(1))
    bad = dataclasses.replace(cfg, expected={"spans": {}})
    with pytest.raises(CheckRequired, match="분모가 기대값과 다름"):
        FL.lock(bad, _at(1))


def test_lock_copies_input_and_records_it(done):
    cfg, cnt, lk, _ = done
    d = Path(cfg.root) / "locks" / lk["id"]
    body = (d / INPUT_FILE).read_bytes()
    doc = json.loads(body)
    assert doc["rows"][-1][0] == cfg.axis_end and len(doc["rows"]) == len(FX.CASE_PATH)
    assert (
        lk["input"]["rows"] == len(FX.CASE_PATH) and lk["input"]["last"] == cfg.axis_end
    )
    assert lk["input"]["sha256"] == RR.sha(body)
    assert lk["counts"] == json.loads(dumps(cnt))
    assert set(lk["code"]) == set(P.CODE_FILES)


def test_run_once_and_files(done):
    cfg, _, lk, out = done
    run = out["run"]
    assert run["status"] == "OK" and set(run["files"]) == set(RR.RUN_FILES)
    rep = out["report"]
    assert rep["spans"]["confirm"]["judge"]["code"] == "UNDECIDABLE"  # 합성 3건 · 1묶음
    assert rep["spans"]["prep"]["judge"] is None
    with pytest.raises(CheckRequired, match="이미 실행"):
        FL.run(cfg, _at(3))
    man = json.loads(
        (Path(cfg.root) / "code_archive" / lk["id"] / "manifest.json").read_text()
    )
    assert set(P.CODE_FILES) | set(P.ARCHIVE_EXTRA) <= set(man["files"])


def test_verify_match_and_records(done):
    cfg, *_ = done
    rec = VF.verify(cfg, _at(4), anchors=FX.pins(cfg))
    assert rec["status"] == "MATCH", rec["mismatches"]
    assert rec["checked"] > 500
    assert set(rec["files"]) == set(RR.SNAP_FILES)


def test_verify_detects_changed_recompute(done):
    cfg, _, lk, _ = done
    snap_raw = (Path(cfg.root) / "locks" / lk["id"] / INPUT_FILE).read_bytes()
    rc = VS.recompute(cfg, snap_raw)
    rc["rows"][0]["costs"]["cost20"]["d_ba"] += 1e-6
    rec = VF.verify(cfg, _at(5), got=rc, anchors=FX.pins(cfg))
    assert rec["status"] == "MISMATCH"
    assert any("rows[0].costs.cost20.d_ba" in m for m in rec["mismatches"])
    rc2 = VS.recompute(cfg, snap_raw)
    rc2["spans"]["confirm"]["judge"]["why"] = ["full:d_ba"]
    assert VF.verify(cfg, _at(6), got=rc2, anchors=FX.pins(cfg))["status"] == "MISMATCH"


def test_report_md_matches_independent_writer(done):
    cfg, _, lk, out = done
    md = (Path(cfg.root) / "locks" / lk["id"] / "run" / "report.md").read_text(
        encoding="utf-8"
    )
    assert md == VF.report_text(json.loads(dumps(out["report"])))
    assert "조기 복귀 → 무효화" in md and "손 계산 사례" in md


def test_tampered_result_or_input_is_check_required(done):
    cfg, _, lk, _ = done
    md = Path(cfg.root) / "locks" / lk["id"] / "run" / "report.md"
    md.write_bytes(md.read_bytes() + b" ")
    with pytest.raises(CheckRequired, match="해시가 다름"):
        VF.verify(cfg, _at(7))
    assert CLI.main(["verify"], cfg) == 2


def test_tampered_input_copy_blocks_run(tmp_path):
    cfg, _ = _ready(tmp_path)
    lk = FL.lock(cfg, _at(1))
    p = Path(cfg.root) / "locks" / lk["id"] / INPUT_FILE
    p.write_bytes(p.read_bytes().replace(b'"TEST"', b'"TESX"', 1))
    with pytest.raises(CheckRequired, match="입력 사본 해시"):
        FL.run(cfg, _at(2))


def test_source_integrity_failures(tmp_path):
    cfg = FX.flow_cfg(tmp_path)
    with pytest.raises(CheckRequired, match="원본 해시"):
        FL.count(dataclasses.replace(cfg, kospi_sha="0" * 64), _at(0))
    doc = json.loads(Path(cfg.kospi_src).read_text())
    del doc["rows"][100]  # 하루 빠짐
    p1 = tmp_path / "k1.json"
    p1.write_text(json.dumps(doc))
    with pytest.raises(CheckRequired, match="069500 축과 다름"):
        FL.count(dataclasses.replace(cfg, kospi_src=p1, kospi_sha=None), _at(0))
    doc = json.loads(Path(cfg.kospi_src).read_text())
    doc["rows"][10][1] = 2000.001  # 소수 셋째 자리
    p2 = tmp_path / "k2.json"
    p2.write_text(json.dumps(doc))
    with pytest.raises(CheckRequired, match="소수 둘째 자리"):
        FL.count(dataclasses.replace(cfg, kospi_src=p2, kospi_sha=None), _at(0))
    p3 = tmp_path / "k3.json"
    p3.write_text(
        '{"rows": [["2020-01-07", 1.0, "T"]], "rows": [], "source_table": "t"}'
    )
    with pytest.raises(CheckRequired, match="해석할 수 없음"):
        FL.count(dataclasses.replace(cfg, kospi_src=p3, kospi_sha=None), _at(0))


def test_decided_values_guard(tmp_path, monkeypatch):
    cfg = FX.flow_cfg(tmp_path)
    monkeypatch.setattr(P, "GAIN_BA", 0.001)
    with pytest.raises(CheckRequired, match="판정 값"):
        FL.count(cfg, _at(0))


def test_relock_rules(done):
    cfg, *_ = done
    with pytest.raises(CheckRequired, match="사유"):
        FL.lock(cfg, _at(8))
    with pytest.raises(CheckRequired, match="코드가 앞 잠금"):
        FL.lock(cfg, _at(9), reason="정정 시험")


def test_case_level_missing_excludes_case_and_verify_matches(tmp_path):
    probe = FX.flow_cfg(tmp_path / "a")
    cnt0 = FL.count(probe, _at(0))["counts"]
    first = cnt0["cases"][0]["s"]
    days = [FX.iso(d) for d in KF.trading_dates(len(FX.CASE_PATH) + 3, start=20200102)]
    fill = days.index(first) + 1  # S 다음날 축소 체결일
    cfg, _ = _ready(tmp_path / "b", zero_vol=(fill,))
    FL.lock(cfg, _at(1))
    out = FL.run(cfg, _at(2))
    sm = out["report"]["spans"]["prep"]
    assert sm["evaluable"] == sm["complete"] - 1
    assert list(sm["unevaluable"].values()) == [1] and "체결 불가" in next(
        iter(sm["unevaluable"])
    )
    assert VF.verify(cfg, _at(3), anchors=FX.pins(cfg))["status"] == "MATCH"


def test_cli_count_prints_result_and_needs_check():
    assert CLI.needs_check("verify", {"status": "MISMATCH"}) is True
    assert CLI.needs_check("run", {"status": "x"}) is False


def test_cli_count_exit_zero(tmp_path, capsys):
    cfg = FX.flow_cfg(tmp_path)
    assert CLI.main(["count"], cfg) == 0
    last = capsys.readouterr().out.strip().splitlines()[-1]
    assert last.startswith("RESULT ") and "confirm" in json.loads(last[7:])["spans"]
