"""POC7-19 기록 흐름 · 잠금 가드 · 독립 검산 · AC1 대조 시험 — 합성 봉인 DB(tmp) 만.

라이브 DB · 실제 연구 폴더(state/ml/research/poc7_19) · 봉인 DB 를 열지 않는다.
POC7-18 기록 계약 시험을 같은 계약으로 옮겼다(새 패키지 · 새 표본).
"""

from __future__ import annotations

import csv
import dataclasses
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from fractions import Fraction
from pathlib import Path

import pytest

from app.entry_timing import classify as CL
from app.entry_timing import protocol as EP
from app.ml_evidence import store
from app.weak_streak import crosscheck as CC
from app.weak_streak import flow as FL
from app.weak_streak import protocol as P
from app.weak_streak import verify as VF
from app.weak_streak import verify_calc as VC
from scripts import run_weak_streak as CLI
from tests import _krx_fixture as KF

REPO = Path(__file__).resolve().parents[1]
T0 = datetime(2026, 12, 8, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _no_official_anchors():
    """합성 연구 폴더에는 공식 잠금이 없다 — 기본 기록 밖 고정값을 비움(시험 안 monkeypatch.undo 와 따로)."""
    with pytest.MonkeyPatch.context() as m:
        m.setattr(VF, "ANCHORS", {})
        yield


def at(sec: int) -> datetime:
    return T0 + timedelta(seconds=sec)


def _walk(n, seed, drift):
    out, v, r = [], 100.0, seed
    for _ in range(n):
        r = (r * 1103515245 + 12345) % (2**31)
        v = round(v * (1 + drift + ((r % 2001) - 1000) / 125000.0), 2)
        out.append(v)
    return out


CSV_ROWS = [
    ("코스피 200", "국내", "주식"),
    ("S&P 500", "해외", "주식"),
    ("코스피 선물 롱", "국내", "주식"),
] + [(f"국내 지수 {k:02d}", "국내", "주식") for k in range(24)]
SPECS = [  # 코드 · 이름 · 지수명 · 씨앗 · 하루 치우침
    ("069500", "KODEX 200", "코스피 200", 1, 0.0),
    (
        "000010",
        "TEST 코스피200",
        "코스피 200",
        2,
        0.0005,
    ),  # 기준 묶음 · 069500 보다 코드 앞
    ("200000", "TEST 추정", "코스닥 추정 지수", 3, -0.001),  # 명칭 추정(MAIN 만)
    ("300000", "TEST 해외", "S&P 500", 4, 0.0),
    ("400000", "TEST 화학", "FnGuide 화학 지수", 5, 0.0),  # 미확인
    ("500000", "TEST 레버리지", "국내 지수 23", 6, 0.0),  # 이름 제외
    ("600000", "TEST 롱", "코스피 선물 롱", 7, 0.0),  # 지수명 선물(이름은 통과)
    ("100001", "TEST 0B", "국내 지수 00", 40, 0.0),  # 100000 과 같은 지수(대표 아님)
] + [
    (f"1{k:02d}000", f"TEST {k}", f"국내 지수 {k:02d}", 10 + k, (k - 10) * 0.0001)
    for k in range(20)
]
GAP = "111000"  # gap=True 면 70 · 71 · 95번째 날 행 없음


def sealed_cfg(tmp: Path, gap: bool = False, **kw) -> P.Config:
    """합성 봉인 DB(125 거래일 · 2014-01-02 ~ 06-25) · 신호 2014-02-14 ~ 06-20(마지막 주들은 20거래일 없음)."""
    tmp.mkdir(parents=True, exist_ok=True)
    dates = KF.trading_dates(125)
    n = len(dates)
    holes = {dates[70], dates[71], dates[95]} if gap else set()
    maps = []
    for code, name, idx, seed, drift in SPECS:
        ds = [d for d in dates if not (code == GAP and d in holes)]
        cl = [c for d, c in zip(dates, _walk(n, seed, drift)) if d in ds]
        rows = KF.series_rows(code, ds, cl, name=name)
        for row in rows.values():
            row["IDX_IND_NM"] = idx
        maps.append(rows)
    db = tmp / "sealed.sqlite"
    content = KF.build_sealed_db(db, KF.rows_by_date(*maps))
    csv_path = tmp / "basic.csv"
    with open(csv_path, "w", encoding="cp949", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["기초지수명", "기초시장분류", "기초자산분류"])
        w.writerows(CSV_ROWS)
    kw.setdefault("expected", None)  # 실제 분모(protocol.EXPECTED)가 아닌 합성 자료
    kw.setdefault("span", ("2014-02-14", "2014-06-20"))
    kw.setdefault(
        "subs",
        (
            ("2014-02-14", "2014-03-31"),
            ("2014-04-01", "2014-05-15"),
            ("2014-05-16", "2014-06-20"),
        ),
    )
    return P.Config(
        db=db,
        file_sha=None,
        content_sha=content,
        csv_path=csv_path,
        csv_sha=None,
        root=tmp / "root",
        **kw,
    )


def ready(tmp: Path, **kw) -> P.Config:
    """count → 기대값 고정 → 잠금 → 실행 1회."""
    cnt = FL.count(sealed_cfg(tmp / "count", **kw), T0)["counts"]
    cfg = sealed_cfg(tmp / "main", expected=cnt, **kw)
    FL.lock(cfg, at(1))
    FL.run(cfg, at(2))
    return cfg


def pin(cfg: P.Config) -> dict:
    root = Path(cfg.root).resolve()
    lid = FL.lock_ids(root)[-1]
    d = root / "locks" / lid
    return {
        lid: {
            "lock_sha256": store.sha256_file(d / "lock.json"),
            "run_sha256": store.sha256_file(d / "run" / "run.json"),
        }
    }


def run_dir(cfg: P.Config) -> Path:
    root = Path(cfg.root).resolve()
    return root / "locks" / FL.lock_ids(root)[-1] / "run"


def doc(cfg: P.Config, name: str) -> dict:
    return json.loads((run_dir(cfg) / name).read_text("utf-8"))


def rewrite(path: Path, body: bytes) -> None:
    os.unlink(path)
    path.write_bytes(body)


# ── 실행 · 검산 일치 ────────────────────────────────────────────────────────


def test_run_records_and_verify_match(tmp_path):
    cfg = ready(tmp_path)
    wk = doc(cfg, "weeks.json")
    rp = doc(cfg, "report.json")
    cnt = rp["counts"]
    m, o = cnt["variants"]["MAIN"], cnt["variants"]["OFFICIAL"]
    assert cnt["weeks"] == len(wk["weeks"]) == 19 and cnt["weeks_bench_invalid"] == 0
    assert m["totals"]["pairs"] > 10 and m["totals"]["hold_AXIS_SHORT"] > 0
    assert cnt["common"]["ex_name"] == cnt["common"]["ex_not_de"] == cnt["weeks"]
    assert cnt["common"]["ex_unknown"] == cnt["weeks"]
    assert m["totals"]["ex_futures_index"] == cnt["weeks"]
    assert m["bench_group"]["reps_not_bench"] == ["000010"]
    assert m["totals"]["ex_bench_index"] == 2 * cnt["weeks"]
    assert m["totals"]["valid_estimated"] > 0 and o["totals"]["valid_estimated"] == 0
    assert o["totals"]["ex_estimated"] == m["totals"]["valid_estimated"]
    assert m["weeks_evaluable"] == sum(s["weeks_evaluable"] for s in m["subs"])
    st = rp["stats"]["MAIN"]
    assert st["slots"] == cnt["weeks"] and st["weeks"] == m["weeks_evaluable"]
    assert st["pairs"] == m["totals"]["pairs_evaluable"]
    assert rp["judgment"]["MAIN"]["code"] == "UNDECIDABLE"  # 합성 19주 < 52
    assert rp["first_page"]["verdict"] == "판정 불가"
    assert rp["cases"]["week"] == m["first_week"]
    fp = rp["cases"]["first_pair"]
    assert len(fp["turn"]["path"]) == P.HORIZON + 1 and fp["d20"][2] == (
        fp["d20"][0] - fp["d20"][1]
    )
    v = VF.verify(cfg, at(3), anchors=pin(cfg))
    assert v["status"] == "MATCH" and v["mismatches"] == [] and v["checked"] > 5000
    assert v["judgment"] == rp["judgment"]


def test_gap_scenario_holds_and_verify_matches(tmp_path):
    cfg = ready(tmp_path, gap=True)
    cnt = doc(cfg, "report.json")["counts"]
    t = cnt["variants"]["MAIN"]["totals"]
    assert t["ex_no_now"] + t["ex_no_prev"] + t["hold_NO_ROW"] > 0
    assert VF.verify(cfg, at(3), anchors=pin(cfg))["status"] == "MATCH"


def test_report_first_page_and_limits(tmp_path):
    cfg = ready(tmp_path)
    rp = doc(cfg, "report.json")
    fp = rp["first_page"]
    assert set(fp["variants"]) == set(P.VARIANTS)
    assert fp["price_note"] == rp["note"] == P.PRICE_NOTE
    assert fp["limits"] == rp["limits"] == list(P.LIMITS)
    assert fp["bench_excluded"] == rp["counts"]["variants"]["MAIN"]["bench_group"]
    assert fp["direction_same"] is (fp["direction_note"] is None)


def test_verify_needs_anchor_and_catches_tamper_and_recompute_change(
    tmp_path, monkeypatch
):
    cfg = ready(tmp_path)
    v = VF.verify(cfg, at(3), anchors={})
    assert v["status"] == "MISMATCH" and "기록 밖 고정값" in v["mismatches"][0]
    good = pin(cfg)
    monkeypatch.setattr(VC, "low20", lambda src, code, n: 0.0)
    v = VF.verify(cfg, at(4), anchors=good)
    assert v["status"] == "MISMATCH"
    assert any(m.startswith("weeks.outcomes") for m in v["mismatches"])
    monkeypatch.undo()
    rp = run_dir(cfg) / "report.json"
    body = json.loads(rp.read_text("utf-8"))
    body["stats"]["MAIN"]["overall"] += 1e-9
    rewrite(rp, json.dumps(body, ensure_ascii=False).encode("utf-8"))
    v = VF.verify(cfg, at(5), anchors=good)
    assert v["status"] == "MISMATCH"
    assert any("run.files" in m for m in v["mismatches"])
    assert any("report.stats.MAIN.overall" in m for m in v["mismatches"])
    root = Path(cfg.root).resolve()
    arch = root / "code_archive" / FL.lock_ids(root)[-1] / "files"
    os.unlink(arch / "app/weak_streak/outcome.py")  # 보관 파일 하나 빠짐(남은 짝 없음)
    v = VF.verify(cfg, at(6), anchors=good)
    assert any("보관 폴더 파일이 manifest 와 다름" in m for m in v["mismatches"])


def _fix_run(cfg: P.Config) -> dict:
    """위조를 기록 밖 고정값까지 맞춤 — 지금 결과 · 보관 · 잠금 파일 해시를 run.json 에 다시 적고 새 고정값."""
    root = Path(cfg.root).resolve()
    lid = FL.lock_ids(root)[-1]
    d = run_dir(cfg)
    run = json.loads((d / "run.json").read_text("utf-8"))
    run["files"] = {n: store.sha256_file(d / n) for n in run["files"]}
    run["lock_sha256"] = store.sha256_file(root / "locks" / lid / "lock.json")
    man = root / "code_archive" / lid / "manifest.json"
    run["archive_sha256"] = store.sha256_file(man)
    rewrite(d / "run.json", json.dumps(run, ensure_ascii=False).encode("utf-8"))
    return pin(cfg)


TIME_CASES = (
    ("started", "at", None, "started.at"),
    ("started", "at", "2000-01-01T00:00:00+00:00", "started.at"),
    ("run", "created_at", "2000-01-01T00:00:00+00:00", "run.created_at"),
    ("manifest", "created_at", "2000-01-01T00:00:00+00:00", "manifest.created_at"),
    ("report", "created_at", None, "report.created_at"),
    ("lock", "created_at", "2000-01-01T00:00:00+00:00", "lock.created_at"),
    ("lock", "previous_lock", "20261201T000000Z_00000000", "lock.previous_lock"),
    ("lock", "reason", "사유", "lock.reason"),
)


def test_verify_catches_each_time_and_order_field(tmp_path):
    """검증자 r1 F2 — 칸이 있는지만 보던 시각 · 순서 칸을 하나씩 바꾸고 고정값까지 맞춰도 MISMATCH."""
    cfg = ready(tmp_path)
    root = Path(cfg.root).resolve()
    lid = FL.lock_ids(root)[-1]
    d = run_dir(cfg)
    files = {
        "started": d / "started.json",
        "run": d / "run.json",
        "report": d / "report.json",
        "manifest": root / "code_archive" / lid / "manifest.json",
        "lock": root / "locks" / lid / "lock.json",
    }
    orig = {k: f.read_bytes() for k, f in files.items()}
    assert VF.verify(cfg, at(3), anchors=pin(cfg))["status"] == "MATCH"
    for k, (name, key, value, want) in enumerate(TIME_CASES):
        body = json.loads(orig[name].decode("utf-8"))
        assert key in body
        body[key] = value
        rewrite(files[name], json.dumps(body, ensure_ascii=False).encode("utf-8"))
        v = VF.verify(cfg, at(10 + k), anchors=_fix_run(cfg))
        assert v["status"] == "MISMATCH", (name, key)
        assert any(want in m for m in v["mismatches"]), (want, v["mismatches"])
        assert not any("고정값" in m or "run.files" in m for m in v["mismatches"])
        for f_name, f in files.items():
            rewrite(f, orig[f_name])
    # 실행 시각 네 칸을 같은 다른 시각으로 함께 바꿈 → 실행 id 앞자리만 잡는다
    other = "2026-12-08T00:00:09+00:00"
    for name, key in (
        ("started", "at"),
        ("run", "created_at"),
        ("manifest", "created_at"),
        ("report", "created_at"),
    ):
        body = json.loads(files[name].read_text("utf-8"))
        body[key] = other
        rewrite(files[name], json.dumps(body, ensure_ascii=False).encode("utf-8"))
    v = VF.verify(cfg, at(29), anchors=_fix_run(cfg))
    assert v["status"] == "MISMATCH"
    assert len(v["mismatches"]) == 1 and "실행 id 시각" in v["mismatches"][0]
    for f_name, f in files.items():
        rewrite(f, orig[f_name])
    assert VF.verify(cfg, at(30), anchors=pin(cfg))["status"] == "MATCH"


def test_verify_relock_record_needs_previous_lock_and_reason(tmp_path):
    cnt = FL.count(sealed_cfg(tmp_path / "count"), T0)["counts"]
    cfg = sealed_cfg(tmp_path / "main", expected=cnt)
    root = Path(cfg.root).resolve()
    FL.lock(cfg, at(1))
    FL.lock(cfg, at(2), reason="실행 전 다시 잠금")  # 앞 잠금은 실행 없음
    FL.run(cfg, at(3))
    ids = FL.lock_ids(root)
    assert len(ids) == 2
    assert VF.verify(cfg, at(4), anchors=pin(cfg))["status"] == "MATCH"
    lockf = root / "locks" / ids[-1] / "lock.json"
    orig = lockf.read_bytes()
    for k, (key, value, want) in enumerate(
        (("reason", None, "사유가 없음"), ("previous_lock", None, "previous_lock"))
    ):
        body = json.loads(orig.decode("utf-8"))
        body[key] = value
        rewrite(lockf, json.dumps(body, ensure_ascii=False).encode("utf-8"))
        v = VF.verify(cfg, at(5 + k), anchors=_fix_run(cfg))
        assert v["status"] == "MISMATCH" and any(want in m for m in v["mismatches"])
        rewrite(lockf, orig)


def test_verify_catches_run_started_before_lock(tmp_path, monkeypatch):
    cnt = FL.count(sealed_cfg(tmp_path / "count"), T0)["counts"]
    cfg = sealed_cfg(tmp_path / "main", expected=cnt)
    FL.lock(cfg, at(10))
    with pytest.raises(P.CheckRequired, match="잠금 작성 시각보다 앞"):
        FL.run(cfg, at(5))  # 쓰는 쪽이 먼저 거부(r2) · 실행 폴더 없음
    root = Path(cfg.root).resolve()
    assert FL.run_state(root, FL.lock_ids(root)[-1]) == "NONE"
    monkeypatch.setattr(FL, "_after_lock", lambda now, lk: None)  # 검사 없는 옛 쓰기
    FL.run(cfg, at(5))  # 시계가 뒤로 간 실행 — 실행 id · 시작 시각은 서로 맞음
    v = VF.verify(cfg, at(11), anchors=pin(cfg))
    assert v["status"] == "MISMATCH"
    assert len(v["mismatches"]) == 1 and "잠금 시각보다 앞" in v["mismatches"][0]


# ── 잠금 · 실행 가드 ────────────────────────────────────────────────────────


def test_lock_guards_expected_and_counts(tmp_path):
    cfg0 = sealed_cfg(tmp_path / "a")
    cnt = FL.count(cfg0, T0)["counts"]
    with pytest.raises(P.CheckRequired, match="기대값이 비어"):
        FL.lock(cfg0, T0)
    off = json.loads(json.dumps(cnt))
    off["variants"]["OFFICIAL"]["totals"]["pairs"] += 1
    with pytest.raises(P.CheckRequired, match="분모가 기대값과 다름"):
        FL.lock(sealed_cfg(tmp_path / "c", expected=off), T0)
    off = json.loads(json.dumps(cnt))
    off["variants"]["MAIN"]["pairs_sha"] = "0" * 64  # 짝 목록 고정값(판정 Q5)
    with pytest.raises(P.CheckRequired, match="분모가 기대값과 다름"):
        FL.lock(sealed_cfg(tmp_path / "e", expected=off), T0)
    cfg = sealed_cfg(tmp_path / "d", expected=cnt)
    with pytest.raises(P.CheckRequired, match="사유"):
        FL.lock(cfg, T0, reason="x")
    FL.lock(cfg, at(1))
    with pytest.raises(P.CheckRequired, match="앞 잠금이 있음"):
        FL.lock(cfg, at(2))


@pytest.mark.parametrize("bad", ["", "   ", " \t ", "\t\n"])
def test_lock_reason_rule_matches_verify(tmp_path, capsys, bad):
    """검증자 r2 F3 — 검산이 거부할 사유(빈칸 · 공백만 · 첫 잠금 사유)는 잠금이 먼저 거부 · 명령 종료 코드 2."""
    cnt = FL.count(sealed_cfg(tmp_path / "count"), T0)["counts"]
    cfg = sealed_cfg(tmp_path / "main", expected=cnt)
    root = Path(cfg.root).resolve()
    with pytest.raises(P.CheckRequired, match="앞 잠금이 없는데 사유"):
        FL.lock(cfg, at(1), reason=bad)
    FL.lock(cfg, at(1))
    for r in (bad, None):
        with pytest.raises(P.CheckRequired, match="다시 잠그려면 사유"):
            FL.lock(cfg, at(2), reason=r)
    assert CLI.main(["lock", "--reason", bad], cfg) == 2
    assert "다시 잠그려면 사유" in capsys.readouterr().out
    assert len(FL.lock_ids(root)) == 1
    FL.lock(cfg, at(3), reason=" 실행 전 다시 잠금 ")
    FL.run(cfg, at(4))
    assert VF.verify(cfg, at(5), anchors=pin(cfg))["status"] == "MATCH"


def test_writers_refuse_time_without_zone(tmp_path):
    naive = datetime(2026, 12, 8, 1, 2, 3)
    cfg0 = sealed_cfg(tmp_path / "a")
    with pytest.raises(P.CheckRequired, match="시간대"):
        FL.count(cfg0, naive)
    cnt = FL.count(cfg0, T0)["counts"]
    cfg = sealed_cfg(tmp_path / "main", expected=cnt)
    root = Path(cfg.root).resolve()
    with pytest.raises(P.CheckRequired, match="시간대"):
        FL.lock(cfg, naive)
    assert FL.lock_ids(root) == []
    FL.lock(cfg, at(1))
    with pytest.raises(P.CheckRequired, match="시간대"):
        FL.run(cfg, naive)
    assert FL.run_state(root, FL.lock_ids(root)[-1]) == "NONE"
    # 잠금과 같은 순간(검산도 잠금 시각 ≤ 시작 시각 허용) · 한국 시간대 표기
    FL.run(cfg, at(1).astimezone(timezone(timedelta(hours=9))))
    assert VF.verify(cfg, at(3), anchors=pin(cfg))["status"] == "MATCH"


def test_run_once_and_relock_after_seen_needs_code_fix(tmp_path):
    cfg = ready(tmp_path)
    with pytest.raises(P.CheckRequired, match="이미 실행"):
        FL.run(cfg, at(5))
    with pytest.raises(P.CheckRequired, match="코드가 앞 잠금"):
        FL.lock(cfg, at(6), reason="다시")


def _repo_copy(tmp: Path) -> Path:
    repo = tmp / "repo"
    for rel in sorted(set(P.CODE_FILES) | set(P.ARCHIVE_EXTRA)):
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / rel, repo / rel)
    return repo


def _repo_cfg(tmp: Path, monkeypatch) -> tuple[P.Config, Path]:
    """저장소 복사본을 설정 · 실행 코드 저장소 둘 다로(flow._bound 가 둘이 같아야 잠금 · 실행)."""
    cnt = FL.count(sealed_cfg(tmp / "count"), T0)["counts"]
    repo = _repo_copy(tmp)
    monkeypatch.setattr(FL, "CODE_REPO", repo)
    cfg = dataclasses.replace(sealed_cfg(tmp / "main", expected=cnt), repo=repo)
    return cfg, repo


def test_relock_after_seen_needs_calc_code_change_not_aux_only(tmp_path, monkeypatch):
    """검증자 r1 F1 — 실행 뒤 보관 파일만 바뀌면(ANCHORS 등록 같은) 다시 잠금 거부 · 계산 코드가 바뀌면 허용."""
    cfg, repo = _repo_cfg(tmp_path, monkeypatch)
    root = Path(cfg.root).resolve()
    FL.lock(cfg, at(1))
    FL.run(cfg, at(2))
    vf = repo / "app/weak_streak/verify.py"
    vf.write_bytes(vf.read_bytes() + b"\nANCHORS_TEST = 1\n")
    with pytest.raises(P.CheckRequired, match="계산 코드가 앞 잠금"):
        FL.lock(cfg, at(3), reason="검산 파일만 바뀜")
    assert len(FL.lock_ids(root)) == 1
    sm = repo / "app/weak_streak/summary.py"
    before = sm.read_bytes()
    sm.write_bytes(before + "\n# 결함 정정 자리\n".encode("utf-8"))
    first = FL.lock_ids(root)[0]
    assert FL.lock(cfg, at(4), reason="계산 코드 정정")["previous_lock"] == first
    sm.write_bytes(before)  # 결과를 본 첫 잠금과 같은 계산 코드로 되돌림 → 거부
    with pytest.raises(P.CheckRequired, match=f"계산 코드가 앞 잠금\\({first}"):
        FL.lock(cfg, at(5), reason="되돌림")
    assert len(FL.lock_ids(root)) == 2


def test_run_refuses_code_change_after_lock(tmp_path, monkeypatch):
    cfg, repo = _repo_cfg(tmp_path, monkeypatch)
    FL.lock(cfg, at(1))
    p = repo / "app/weak_streak/summary.py"
    p.write_bytes(p.read_bytes() + b"\n# test edit\n")
    with pytest.raises(P.CheckRequired, match="코드가 잠금과 다름"):
        FL.run(cfg, at(2))
    assert (
        FL.run_state(
            Path(cfg.root).resolve(), FL.lock_ids(Path(cfg.root).resolve())[-1]
        )
        == "NONE"
    )


def test_writers_refuse_repo_other_than_running_code(tmp_path, monkeypatch):
    """반박 검토 C1 — 설정 저장소 ≠ 실행 코드 저장소면 잠금 · 실행 거부(해시 · 보관이 돌아가는 코드와 어긋남)."""
    cnt = FL.count(sealed_cfg(tmp_path / "count"), T0)["counts"]
    repo = _repo_copy(tmp_path)
    cfg = dataclasses.replace(sealed_cfg(tmp_path / "main", expected=cnt), repo=repo)
    root = Path(cfg.root).resolve()
    with pytest.raises(P.CheckRequired, match="실행 코드 저장소"):
        FL.lock(cfg, at(1))
    assert FL.lock_ids(root) == []
    monkeypatch.setattr(FL, "CODE_REPO", repo)
    FL.lock(cfg, at(1))
    monkeypatch.setattr(FL, "CODE_REPO", REPO)
    with pytest.raises(P.CheckRequired, match="실행 코드 저장소"):
        FL.run(cfg, at(2))
    assert FL.run_state(root, FL.lock_ids(root)[-1]) == "NONE"


@pytest.mark.parametrize(
    "rel", ["app/weak_streak/summary.py", "app/weak_streak/verify.py"]
)
def test_run_rechecks_archived_code_against_lock(tmp_path, monkeypatch, rel):
    """반박 검토 A2 — 시작 검사 뒤 · 보관 전에 파일이 바뀌면 결과 쓰기 전 멈춤(FAILED · 결과 안 봄).

    결과를 보지 않았으므로 사유만으로 다시 잠금(검산 파일만 바뀐 경우 계산 코드가 같아도 허용) → 검산 MATCH.
    """
    cfg, repo = _repo_cfg(tmp_path, monkeypatch)
    root = Path(cfg.root).resolve()
    FL.lock(cfg, at(1))
    real = FL.load

    def load_then_edit(c):
        out = real(c)
        f = repo / rel
        f.write_bytes(f.read_bytes() + b"\n# race\n")
        return out

    monkeypatch.setattr(FL, "load", load_then_edit)
    with pytest.raises(P.CheckRequired, match="보관한 코드가 잠금 해시와 다름"):
        FL.run(cfg, at(2))
    monkeypatch.setattr(FL, "load", real)
    first = FL.lock_ids(root)[-1]
    rec = json.loads((run_dir(cfg) / "run.json").read_text("utf-8"))
    assert rec["status"] == "FAILED" and rec["results_written"] is False
    assert not FL._seen(root, first)
    assert not (run_dir(cfg) / "weeks.json").exists()
    FL.lock(cfg, at(3), reason="실행 중 파일 바뀜 — 결과 안 봄")
    FL.run(cfg, at(4))
    assert VF.verify(cfg, at(5), anchors=pin(cfg))["status"] == "MATCH"


def test_leftover_temp_twin_is_tolerated_other_strays_are_not(tmp_path, monkeypatch):
    """반박 검토 A1 — 임시 이름 정리 실패(discard 가 넘김)로 남은 '같은 파일' 짝 = 검산 MATCH.

    같은 이름 꼴이어도 다른 파일(내용이 같은 복사본) · 정해진 파일이 아닌 짝 = MISMATCH(실행 · 보관 폴더 모두).
    """

    def fail(path):
        raise OSError("정리 실패 흉내")

    cnt = FL.count(sealed_cfg(tmp_path / "count"), T0)["counts"]
    cfg = sealed_cfg(tmp_path / "main", expected=cnt)
    root = Path(cfg.root).resolve()
    FL.lock(cfg, at(1))
    monkeypatch.setattr(EP, "_unlink", fail)
    assert FL.run(cfg, at(2))["run"]["status"] == "OK"
    monkeypatch.undo()
    d = run_dir(cfg)
    lid = FL.lock_ids(root)[-1]
    arch = root / "code_archive" / lid / "files"
    twins = sorted(q for q in d.iterdir() if q.name.endswith(".tmp"))
    assert len(twins) == 4  # started · weeks · report · run
    flow_twin = list((arch / "app/weak_streak").glob(".flow.py.*.tmp"))
    assert len(flow_twin) == 1
    good = pin(cfg)
    assert VF.verify(cfg, at(3), anchors=good)["status"] == "MATCH"
    k = 4
    for tw, want in (
        (twins[0], "실행 폴더 파일 목록"),
        (flow_twin[0], "보관 폴더 파일"),
    ):
        base = tw.with_name(tw.name[1:].rsplit(".", 2)[0])  # .{이름}.{32자}.tmp → 이름
        assert os.path.samefile(tw, base)
        rewrite(tw, tw.read_bytes())  # 같은 내용 · 다른 파일
        v = VF.verify(cfg, at(k), anchors=good)
        assert v["status"] == "MISMATCH" and any(want in m for m in v["mismatches"])
        os.unlink(tw)
        os.link(base, tw)
        assert VF.verify(cfg, at(k + 1), anchors=good)["status"] == "MATCH"
        k += 2
    odd = d / f".extra.json.{'0' * 32}.tmp"  # 정해진 파일이 아닌 이름(임시 이름 꼴)
    odd.write_bytes((d / "weeks.json").read_bytes())
    v = VF.verify(cfg, at(k), anchors=good)
    assert v["status"] == "MISMATCH" and "실행 폴더 파일 목록" in v["mismatches"][0]
    os.unlink(odd)
    os.link(
        d / "weeks.json", odd
    )  # 정해진 파일과 이어진 짝이 아닌 하드 링크 = 읽기 거부
    with pytest.raises(P.CheckRequired, match="하드 링크"):
        VF.verify(cfg, at(k + 1), anchors=good)


def test_verify_rechecks_relock_rule_from_records(tmp_path, monkeypatch):
    """반박 검토 B1 — 쓰는 쪽 재잠금 검사를 건너뛴 기록(옛 쓰기 흉내)을 검산이 기록만으로 잡음.

    정정 잠금(계산 코드 바뀜) = MATCH · 결과를 본 잠금과 계산 코드가 같음 · 설정이 다름 = MISMATCH.
    """
    cfg, repo = _repo_cfg(tmp_path, monkeypatch)
    root = Path(cfg.root).resolve()
    FL.lock(cfg, at(1))
    FL.run(cfg, at(2))
    p1 = pin(cfg)  # 앞 잠금도 기록 밖 고정값에 둠(맞는 기록이면 그대로 통과)
    sm = repo / "app/weak_streak/summary.py"
    before = sm.read_bytes()
    sm.write_bytes(before + "\n# 결함 정정 자리\n".encode("utf-8"))
    FL.lock(cfg, at(3), reason="계산 코드 정정", anchors=p1)
    FL.run(cfg, at(4))
    assert VF.verify(cfg, at(5), anchors={**p1, **pin(cfg)})["status"] == "MATCH"
    second = FL.lock_ids(root)[-1]
    monkeypatch.setattr(FL, "_relock_guard", lambda *a: None)
    FL.lock(cfg, at(6), reason="같은 계산 코드")
    FL.run(cfg, at(7))
    v = VF.verify(cfg, at(8), anchors=pin(cfg))
    assert v["status"] == "MISMATCH" and len(v["mismatches"]) == 1
    assert f"결과를 본 잠금({second})과 같음" in v["mismatches"][0]
    sm.write_bytes(before)
    subs2 = (cfg.subs[0], (cfg.subs[1][0], cfg.subs[2][1]))
    cnt2 = FL.count(sealed_cfg(tmp_path / "count2", subs=subs2), T0)["counts"]
    cfg2 = dataclasses.replace(cfg, subs=subs2, expected=cnt2)
    FL.lock(cfg2, at(9), reason="설정 바꿈")
    FL.run(cfg2, at(10))
    v = VF.verify(cfg2, at(11), anchors=pin(cfg2))
    assert v["status"] == "MISMATCH"
    first = FL.lock_ids(root)[0]
    assert any(
        m.startswith(f"다시 잠금 recipe ≠ 결과를 본 잠금 {first}")
        for m in v["mismatches"]
    )
    assert any(f"결과를 본 잠금({first})과 같음" in m for m in v["mismatches"])


@pytest.mark.parametrize(
    "how",
    ["started_only", "failed_after_write", "failed_no_tmp", "killed_after_write"],
)
def test_verify_seen_matches_writer_definition(tmp_path, monkeypatch, how):
    """반박 검토 B1 — 검산의 '결과를 봄' 판정이 쓰는 쪽과 같음.

    시작 표지만(결과 안 봄) → 같은 계산 코드로 다시 잠가도 MATCH. 결과 쓰기 뒤 실패(봄 · 결과 임시 파일 남음 /
    임시 파일도 없음 = 실행 기록의 results_written 으로만 앎) · 결과 쓰기 뒤 실패 기록 전에 꺼짐(실행 기록 없음 ·
    결과 임시 파일 남음 = 봄) → 검사 건너뛴 기록 MISMATCH.
    """

    def stage_fail(root, path, data):
        # 결과 파일 임시 쓰기 자체가 실패(임시 파일 없음 · written = True 뒤)
        if Path(path).name == "weeks.json":
            raise OSError("x")
        return real_stage(root, path, data)

    def boom(*a):
        raise OSError("x")

    def link_fail(root, tmp, path):
        # 결과 파일 이름 붙이기에서만 실패(written = True 뒤)
        if Path(path).name == "weeks.json":
            raise OSError("x")
        return real(root, tmp, path)

    cfg, repo = _repo_cfg(tmp_path, monkeypatch)
    root = Path(cfg.root).resolve()
    real, real_stage = EP.link_name, EP.stage_once
    FL.lock(cfg, at(1))
    if how not in ("failed_after_write", "failed_no_tmp"):
        # 실패 기록 전에 꺼진 실행 흉내
        monkeypatch.setattr(FL, "_failed", lambda *a: None)
    if how == "started_only":
        monkeypatch.setattr(FL, "archive", boom)
    elif how == "failed_no_tmp":
        monkeypatch.setattr(EP, "stage_once", stage_fail)
    else:
        monkeypatch.setattr(EP, "link_name", link_fail)
    with pytest.raises(OSError):
        FL.run(cfg, at(2))
    monkeypatch.undo()
    monkeypatch.setattr(FL, "CODE_REPO", repo)
    first = FL.lock_ids(root)[-1]
    assert FL._seen(root, first) is (how != "started_only")
    assert (run_dir(cfg) / "run.json").exists() is how.startswith("failed")
    if how == "failed_no_tmp":
        assert sorted(q.name for q in run_dir(cfg).iterdir()) == [
            "run.json",
            "started.json",
        ]
    monkeypatch.setattr(FL, "_relock_guard", lambda *a: None)
    FL.lock(cfg, at(3), reason="같은 계산 코드")
    FL.run(cfg, at(4))
    v = VF.verify(cfg, at(5), anchors=pin(cfg))
    if how == "started_only":
        assert v["status"] == "MATCH"
    else:
        assert v["status"] == "MISMATCH" and len(v["mismatches"]) == 1
        assert f"결과를 본 잠금({first})과 같음" in v["mismatches"][0]


REL = "app/weak_streak/summary.py"
CHAIN_CASES = (  # 이름 · 앞 실행 종류 · 앞 잠금을 기록 밖 고정값에 둠 · 쓰는 쪽 멈춤 문구 · 검산 불일치 문구
    ("lock_code", "ok", False, "run.lock_sha256 ≠ lock.json", "run.lock_sha256"),
    ("lock_and_run", "ok", False, "manifest ↔ lock.code", "manifest ↔ lock.code"),
    ("aux_code", "ok", False, "manifest ↔ lock.aux_code", "manifest ↔ lock.aux_code"),
    ("archive_sha", "ok", False, "run.archive_sha256", "run.archive_sha256"),
    ("manifest_run", "ok", False, "manifest.run ≠ started.id", "manifest.run"),
    ("run_id", "ok", False, "run.id ≠ started.id", "run.id ≠ started.id"),
    ("started_lock", "ok", False, "started.lock", "started.lock"),
    ("manifest_lock", "ok", False, "manifest.lock", "manifest.lock"),
    ("run_lock", "ok", False, "run.lock", "'run.lock'"),
    ("lock_run_manifest", "ok", False, f"보관 {REL}", f"보관 {REL}"),
    ("no_manifest", "ok", False, "보관 manifest 없음", "보관 manifest 없음"),
    (
        "failed_lock_code",
        "failed",
        False,
        "manifest ↔ lock.code",
        "manifest ↔ lock.code",
    ),
    (
        "killed_lock_code",
        "killed",
        False,
        "manifest ↔ lock.code",
        "manifest ↔ lock.code",
    ),
    (
        "anchored_full_forge",
        "ok",
        True,
        "기록 밖 고정값과 다름",
        "lock.json 이 기록 밖",
    ),
    (
        "anchored_unseen_flip",
        "ok",
        True,
        "기록 밖 고정값과 다름",
        "run.json 이 기록 밖",
    ),
)


def _jrw(path: Path, fn, indent=None) -> None:
    body = json.loads(path.read_text("utf-8"))
    fn(body)
    rewrite(path, json.dumps(body, ensure_ascii=False, indent=indent).encode("utf-8"))


def _tamper(root: Path, p: str, name: str) -> None:
    """앞 잠금 p 의 기록 사슬에서 한 고리를 끊는다(나머지는 그 고리에 맞춰 다시 씀)."""
    lockf = root / "locks" / p / "lock.json"
    d = root / "locks" / p / "run"
    man = root / "code_archive" / p / "manifest.json"
    arch = root / "code_archive" / p / "files" / REL
    sha = store.sha256_file

    def repin():
        _jrw(
            d / "run.json",
            lambda b: b.update(lock_sha256=sha(lockf), archive_sha256=sha(man)),
        )

    x = "0" * 64
    if name in ("lock_code", "failed_lock_code", "killed_lock_code"):
        _jrw(lockf, lambda b: b["code"].__setitem__(REL, x))
    elif name == "lock_and_run":
        _jrw(lockf, lambda b: b["code"].__setitem__(REL, x))
        repin()
    elif name == "aux_code":
        _jrw(lockf, lambda b: b["aux_code"].__setitem__(sorted(b["aux_code"])[0], x))
        repin()
    elif name == "archive_sha":
        _jrw(man, lambda b: None, indent=1)  # 같은 내용 · 다른 바이트
    elif name == "manifest_run":
        _jrw(man, lambda b: b.update(run="20000101T000000Z_00000000"))
        repin()
    elif name == "started_lock":
        _jrw(d / "started.json", lambda b: b.update(lock="20000101T000000Z_00000000"))
    elif name == "manifest_lock":
        _jrw(man, lambda b: b.update(lock="20000101T000000Z_00000000"))
        repin()
    elif name == "run_lock":
        _jrw(d / "run.json", lambda b: b.update(lock="20000101T000000Z_00000000"))
    elif name == "run_id":
        _jrw(d / "run.json", lambda b: b.update(id="20000101T000000Z_00000000"))
    elif name == "lock_run_manifest":
        _jrw(lockf, lambda b: b["code"].__setitem__(REL, x))
        _jrw(man, lambda b: b["files"].__setitem__(REL, x))
        repin()
    elif name == "no_manifest":
        os.unlink(man)
    elif (
        name == "anchored_full_forge"
    ):  # 사슬 전체를 일관되게 다시 씀 — 기록 밖 고정값만 잡음
        body = arch.read_bytes() + b"\n# forged\n"
        rewrite(arch, body)
        y = store.sha256_bytes(body)
        _jrw(lockf, lambda b: b["code"].__setitem__(REL, y))
        _jrw(man, lambda b: b["files"].__setitem__(REL, y))
        repin()
    elif (
        name == "anchored_unseen_flip"
    ):  # 결과를 안 본 실행처럼 — 결과 지우고 실패 기록으로
        os.unlink(d / "weeks.json")
        os.unlink(d / "report.json")
        _jrw(
            d / "run.json",
            lambda b: b.update(status="FAILED", results_written=False, error="x"),
        )
    else:
        raise AssertionError(name)


@pytest.mark.parametrize("name,kind,anchored,stop,miss", CHAIN_CASES)
def test_prior_lock_chain_must_hold_for_relock_and_verify(
    tmp_path, monkeypatch, name, kind, anchored, stop, miss
):
    """검증자 r3 F4 — 결과를 본 앞 잠금의 기록 사슬이 어긋나면 쓰는 쪽은 다시 잠금을 멈추고 검산은 MISMATCH.

    같은 계산 코드로 다시 잠그는 경우다. 앞 잠금의 코드 해시만 바꿔 '계산 코드 정정'처럼 보이게 하거나,
    결과를 안 본 실행처럼 꾸며도 두 쪽이 같은 근거(기록 밖 고정값 → 실행 기록 → 보관 manifest → 보관
    파일 바이트)로 같은 판정을 낸다.
    """
    cnt = FL.count(sealed_cfg(tmp_path / "count"), T0)["counts"]
    cfg = sealed_cfg(tmp_path / "main", expected=cnt)
    root = Path(cfg.root).resolve()
    FL.lock(cfg, at(1))
    if kind == "ok":
        FL.run(cfg, at(2))
    else:
        real = EP.link_name

        def link_fail(r, tmp, path):
            if Path(path).name == "weeks.json":
                raise OSError("x")
            return real(r, tmp, path)

        with monkeypatch.context() as m:
            m.setattr(EP, "link_name", link_fail)
            if kind == "killed":
                m.setattr(FL, "_failed", lambda *a: None)
            with pytest.raises(OSError):
                FL.run(cfg, at(2))
    first = FL.lock_ids(root)[0]
    anchors = pin(cfg) if anchored else {}
    _tamper(root, first, name)
    with pytest.raises(P.CheckRequired, match=re.escape(stop)):
        FL.lock(cfg, at(3), reason="같은 계산 코드", anchors=anchors)
    assert FL.lock_ids(root) == [first]
    monkeypatch.setattr(FL, "_relock_guard", lambda *a: None)  # 검사 없는 옛 쓰기
    FL.lock(cfg, at(3), reason="같은 계산 코드", anchors=anchors)
    FL.run(cfg, at(4))
    v = VF.verify(cfg, at(5), anchors={**anchors, **pin(cfg)})
    assert v["status"] == "MISMATCH"
    assert any(miss in m and first in m for m in v["mismatches"]), v["mismatches"]


def _bypass(monkeypatch) -> None:
    """검사 없는 옛 쓰기 흉내 — 숨긴 앞 잠금 · 재잠금 검사를 건너뜀."""
    monkeypatch.setattr(FL, "_present", lambda *a: None)
    monkeypatch.setattr(FL, "_relock_guard", lambda *a: None)


@pytest.mark.parametrize(
    "name", ["anchored_deleted", "anchored_renamed_earlier", "archive_leftover"]
)
def test_hidden_prior_lock_stops_relock_and_verify(tmp_path, monkeypatch, name):
    """반박 검토 r3 F1 — 기록 밖 고정값의 잠금 · 당시 코드 보관 폴더가 잠금 목록에 없으면(숨긴 앞 잠금)
    쓰는 쪽은 잠금을 멈추고 검산은 MISMATCH."""
    cnt = FL.count(sealed_cfg(tmp_path / "count"), T0)["counts"]
    cfg = sealed_cfg(tmp_path / "main", expected=cnt)
    root = Path(cfg.root).resolve()
    FL.lock(cfg, at(1))
    FL.run(cfg, at(2))
    first = FL.lock_ids(root)[0]
    anchors = {} if name == "archive_leftover" else pin(cfg)
    if name == "anchored_renamed_earlier":
        os.rename(root / "locks" / first, root / "locks" / "20000101T000000Z_00000000")
    else:
        shutil.rmtree(root / "locks" / first)
    with pytest.raises(P.CheckRequired, match="잠금 목록에 없는 앞 잠금 기록"):
        FL.lock(cfg, at(3), reason="같은 계산 코드", anchors=anchors)
    with pytest.raises(P.CheckRequired, match="잠금 목록에 없는 앞 잠금 기록"):
        FL.lock(cfg, at(3), anchors=anchors)  # 첫 잠금처럼(사유 없음)도
    _bypass(monkeypatch)
    renamed = name == "anchored_renamed_earlier"
    FL.lock(cfg, at(3), reason="같은 계산 코드" if renamed else None, anchors=anchors)
    FL.run(cfg, at(4))
    v = VF.verify(cfg, at(5), anchors={**anchors, **pin(cfg)})
    assert v["status"] == "MISMATCH"
    assert any("당시 코드 보관 폴더가 잠금 목록에 없음" in m for m in v["mismatches"])
    if anchors:
        assert any(
            "기록 밖 고정값의 잠금이 잠금 목록에 없음" in m for m in v["mismatches"]
        )


@pytest.mark.parametrize("where", ["code", "aux"])
def test_relock_fix_may_change_file_lists(tmp_path, monkeypatch, where):
    """반박 검토 r3 F2 — 계산 코드 정정이 잠금 대상 · 보관 파일 목록을 바꿔도 앞 잠금은 그 잠금 자신의 목록으로
    대조 → 다시 잠금 허용 · 검산 MATCH."""
    cfg, repo = _repo_cfg(tmp_path, monkeypatch)
    FL.lock(cfg, at(1))
    FL.run(cfg, at(2))
    p1 = pin(cfg)
    sm = repo / "app/weak_streak/summary.py"
    sm.write_bytes(sm.read_bytes() + "\n# 결함 정정 자리\n".encode("utf-8"))
    new = "app/weak_streak/new_helper.py"
    (repo / new).write_text("X = 1\n", encoding="utf-8")
    key = "CODE_FILES" if where == "code" else "ARCHIVE_EXTRA"
    lst = tuple(getattr(P, key)) + (new,)
    monkeypatch.setattr(FL, key, lst)
    monkeypatch.setattr(P, key, lst)
    rec = FL.lock(cfg, at(3), reason="계산 코드 정정 · 파일 하나 더함", anchors=p1)
    assert new in rec["code" if where == "code" else "aux_code"]
    FL.run(cfg, at(4))
    assert VF.verify(cfg, at(5), anchors={**p1, **pin(cfg)})["status"] == "MATCH"


ODD_CASES = (  # 이름 · 쓰는 쪽 멈춤 문구 · 검산 불일치 문구
    ("status_none_kept", "계산 코드가 앞 잠금", "계산 코드가 결과를 본 잠금"),
    ("status_started_cleared", "계산 코드가 앞 잠금", "계산 코드가 결과를 본 잠금"),
    ("garbage_lock_unseen", "기록을 읽을 수 없음", "기록 읽기 · 대조 중 오류"),
    ("wrong_schema_unseen", "잠금 형식이 다름", "lock.json 형식 · id 가 다름"),
)


@pytest.mark.parametrize("name,stop,miss", ODD_CASES)
def test_prior_lock_odd_states_same_on_both_sides(
    tmp_path, monkeypatch, name, stop, miss
):
    """반박 검토 r3 F3 · F4 — 앞 잠금의 이상한 상태(실행 기록 상태 글자 · 깨진 lock.json)를 쓰는 쪽과 검산이
    같게 본다(쓰는 쪽 멈춤 ⇔ 검산 MISMATCH)."""
    cnt = FL.count(sealed_cfg(tmp_path / "count"), T0)["counts"]
    cfg = sealed_cfg(tmp_path / "main", expected=cnt)
    root = Path(cfg.root).resolve()
    FL.lock(cfg, at(1))
    first = FL.lock_ids(root)[0]
    lockf = root / "locks" / first / "lock.json"
    d = root / "locks" / first / "run"
    if name.startswith("status"):
        FL.run(cfg, at(2))
        if name == "status_started_cleared":
            os.unlink(d / "weeks.json")
            os.unlink(d / "report.json")
        state = "NONE" if name == "status_none_kept" else "STARTED"
        _jrw(d / "run.json", lambda b: b.update(status=state))
        assert FL._seen(root, first) and VF._seen(root, first)
    elif name == "garbage_lock_unseen":
        rewrite(lockf, b"{")
    else:
        _jrw(lockf, lambda b: b.update(schema="other"))
    with pytest.raises(P.CheckRequired, match=stop):
        FL.lock(cfg, at(3), reason="같은 계산 코드", anchors={})
    _bypass(monkeypatch)
    FL.lock(cfg, at(3), reason="같은 계산 코드", anchors={})
    FL.run(cfg, at(4))
    v = VF.verify(cfg, at(5), anchors=pin(cfg))
    assert v["status"] == "MISMATCH" and any(miss in m for m in v["mismatches"])


def test_prior_run_record_link_refused_on_both_sides(tmp_path, monkeypatch):
    """반박 검토 r3 F3 — 앞 실행 기록이 링크(가리키는 곳 없음)면 쓰는 쪽 · 검산 모두 거부(보통 파일만)."""
    cnt = FL.count(sealed_cfg(tmp_path / "count"), T0)["counts"]
    cfg = sealed_cfg(tmp_path / "main", expected=cnt)
    root = Path(cfg.root).resolve()
    FL.lock(cfg, at(1))
    FL.run(cfg, at(2))
    d = root / "locks" / FL.lock_ids(root)[0] / "run"
    for n in ("weeks.json", "report.json", "run.json"):
        os.unlink(d / n)
    os.symlink(d / "nowhere.json", d / "run.json")
    with pytest.raises(P.CheckRequired, match="보통 파일"):
        FL.lock(cfg, at(3), reason="같은 계산 코드", anchors={})
    _bypass(monkeypatch)
    FL.lock(cfg, at(3), reason="같은 계산 코드", anchors={})
    FL.run(cfg, at(4))
    with pytest.raises(P.CheckRequired, match="보통 파일"):
        VF.verify(cfg, at(5), anchors=pin(cfg))


@pytest.mark.parametrize("how", ["started_only", "failed_before_results"])
def test_finder_files_do_not_mark_results_seen(tmp_path, monkeypatch, how):
    """반박 검토 r3 F5 — 결과를 보지 않은 실행 폴더의 Finder 파일(.DS_Store · ._*)은 '결과를 봄'이 아님 → 사유만으로
    다시 잠금(같은 계산 코드) · 검산 MATCH."""

    def boom(*a):
        raise OSError("x")

    cnt = FL.count(sealed_cfg(tmp_path / "count"), T0)["counts"]
    cfg = sealed_cfg(tmp_path / "main", expected=cnt)
    root = Path(cfg.root).resolve()
    FL.lock(cfg, at(1))
    with monkeypatch.context() as m:
        if how == "started_only":
            m.setattr(FL, "_failed", lambda *a: None)
        m.setattr(FL, "archive", boom)
        with pytest.raises(OSError):
            FL.run(cfg, at(2))
    first = FL.lock_ids(root)[0]
    d = root / "locks" / first / "run"
    (d / ".DS_Store").write_bytes(b"x")
    (d / "._started.json").write_bytes(b"x")
    (root / "code_archive").mkdir(
        exist_ok=True
    )  # 보관 폴더의 Finder 파일도 잠금 목록 대조에서 뺌
    (root / "code_archive" / ".DS_Store").write_bytes(b"x")
    assert not FL._seen(root, first) and not VF._seen(root, first)
    FL.lock(cfg, at(3), reason="결과 안 봄", anchors={})
    FL.run(cfg, at(4))
    assert VF.verify(cfg, at(5), anchors=pin(cfg))["status"] == "MATCH"


def test_lock_default_anchors_are_verify_anchors(tmp_path, monkeypatch, capsys):
    """`flow.lock` · 명령 `lock` 은 anchors 를 받지 않으면 검산 · 대조와 같은 `verify.ANCHORS` 를 쓴다."""
    cnt = FL.count(sealed_cfg(tmp_path / "count"), T0)["counts"]
    cfg = sealed_cfg(tmp_path / "main", expected=cnt)
    other = {"20000101T000000Z_00000000": {"lock_sha256": "0", "run_sha256": "0"}}
    monkeypatch.setattr(VF, "ANCHORS", other)
    with pytest.raises(P.CheckRequired, match="잠금 목록에 없는 앞 잠금 기록"):
        FL.lock(cfg, at(1))
    assert CLI.main(["lock"], cfg) == 2
    assert "잠금 목록에 없는 앞 잠금 기록" in capsys.readouterr().out
    assert FL.lock_ids(Path(cfg.root).resolve()) == []


def test_verify_pins_decided_values_apart_from_protocol(tmp_path, monkeypatch):
    """반박 검토 4 — 판정 결정값은 검산 파일 고정값과 대조(protocol 상수가 함께 바뀌어도 MISMATCH)."""
    monkeypatch.setattr(
        P, "BAND", Fraction(1, 50)
    )  # 실행 · 검산 · 잠금 설정이 함께 바뀜
    cfg = ready(tmp_path)
    v = VF.verify(cfg, at(3), anchors=pin(cfg))
    assert v["status"] == "MISMATCH"
    assert [m.split(":")[0] for m in v["mismatches"]] == ["lock 판정 결정값.band"]


def test_verify_pins_span_and_slots_for_official_seal(tmp_path, monkeypatch):
    """공식 봉인 판을 읽은 잠금이면 기간 · 예정 주 자리(294)도 검산 파일 고정값과 대조."""
    cfg = ready(tmp_path)
    assert VF.verify(cfg, at(3), anchors=pin(cfg))["status"] == "MATCH"
    root = Path(cfg.root).resolve()
    lk = json.loads((root / "locks" / FL.lock_ids(root)[-1] / "lock.json").read_text())
    monkeypatch.setattr(
        VF, "OFFICIAL_SEAL", lk["seal"]["file_sha256"]
    )  # 합성 판을 공식으로
    v = VF.verify(cfg, at(3), anchors=pin(cfg))
    got = sorted(m.split(":")[0] for m in v["mismatches"])
    want = ["first", "last", "slots", "span[0]", "span[1]"]
    assert v["status"] == "MISMATCH"
    assert got == ["lock 판정 기간 · 주 자리." + k for k in want]


def test_verify_takes_only_writer_time_form(tmp_path):
    """반박 검토 B2 — 같은 순간이라도 쓰는 쪽 isoformat 꼴이 아닌 시각 글자 = MISMATCH."""
    cfg = ready(tmp_path)
    root = Path(cfg.root).resolve()
    lid = FL.lock_ids(root)[-1]
    d = run_dir(cfg)
    man = root / "code_archive" / lid / "manifest.json"
    run_files = ((d / "started.json", "at"), (d / "report.json", "created_at"))
    run_files += ((d / "run.json", "created_at"), (man, "created_at"))
    origs = {f: f.read_bytes() for f, _ in run_files}
    for f, key in run_files:
        body = json.loads(origs[f].decode("utf-8"))
        assert body[key] == at(2).isoformat()
        body[key] = "2026-12-08T00:00:02Z"  # 같은 순간 · 다른 꼴
        rewrite(f, json.dumps(body, ensure_ascii=False).encode("utf-8"))
    v = VF.verify(cfg, at(3), anchors=_fix_run(cfg))
    assert v["status"] == "MISMATCH" and len(v["mismatches"]) == 1
    assert v["mismatches"][0].startswith("started.at 이 실행 id 시각과 다름")
    for f, b in origs.items():
        rewrite(f, b)
    lockf = root / "locks" / lid / "lock.json"
    body = json.loads(lockf.read_text("utf-8"))
    body["created_at"] = "2026-12-08T00:00:01Z"  # 같은 순간 · 다른 꼴
    rewrite(lockf, json.dumps(body, ensure_ascii=False).encode("utf-8"))
    v = VF.verify(cfg, at(4), anchors=_fix_run(cfg))
    assert v["status"] == "MISMATCH"
    assert any(
        m.startswith("lock.created_at 이 잠금 id 시각과 다름") for m in v["mismatches"]
    )


# ── AC1 대조 ────────────────────────────────────────────────────────────────


def test_check_matches_masked_record(tmp_path):
    cfg = ready(tmp_path)
    out = CC.check(cfg, at(3), anchors=pin(cfg))
    assert out["status"] == "MATCH" and out["mismatches"] == [], out["mismatches"]
    assert out["weeks"] == 19 and out["checked"] > 2000
    with pytest.raises(P.CheckRequired, match="기록 밖 고정값"):
        CC.check(cfg, at(4), anchors={})


SEL_TOP = (
    "signal",
    "prev",
    "window",
    "window_prev",
    "sub",
    "bench",
    "status",
    "common",
    "unknown",
)
SEL_VAR = (
    "counts", "bench_group", "bench_group_rep", "targets_sha", "reps_sha",
    "turn", "persist", "pairs",
)  # fmt: skip


def _poke(x):
    """한 칸을 다른 값으로 — 글자 · 수 · 목록 · 사전 모두."""
    if isinstance(x, str):
        return x + "X"
    if isinstance(x, bool) or x is None:
        return "X"
    if isinstance(x, (int, float)):
        return x + 1
    if isinstance(x, list):
        return (x[:-1] + [_poke(x[-1])]) if x else ["X"]
    k = sorted(x)[0]
    return {**x, k: _poke(x[k])}


def test_compare_masked_checks_every_selection_field(tmp_path):
    """AC1 ③ — 신호 시점 칸은 하나만 바꿔도 잡고, 다음 날 자료 칸(보류 · 20거래일 날짜 · 신호 뒤 수)은 대조 밖."""
    cfg = ready(tmp_path)
    rec = doc(cfg, "weeks.json")
    panel, _, _, _ = FL.load(cfg)
    dic = CL.load_dictionary(cfg.csv_path)
    bad: list[str] = []
    assert CC.compare_masked(panel, dic, rec["weeks"], cfg, bad) > 0 and bad == []
    k = next(
        n
        for n, w in enumerate(rec["weeks"])
        if all(
            w["variants"][v]["turn"] and w["variants"][v]["pairs"] for v in P.VARIANTS
        )
    )
    day = rec["weeks"][k]["signal"]
    for key in SEL_TOP:
        ws = json.loads(json.dumps(rec["weeks"]))
        ws[k][key] = _poke(ws[k][key])
        bad = []
        CC.compare_masked(panel, dic, ws, cfg, bad)
        assert len(bad) == 1 and bad[0].startswith(f"{day} 지운 자료.{key}"), (key, bad)
    for v in P.VARIANTS:
        for key in SEL_VAR:
            ws = json.loads(json.dumps(rec["weeks"]))
            if key == "counts":
                ws[k]["variants"][v]["counts"]["turn"] += 1
            else:
                ws[k]["variants"][v][key] = _poke(ws[k]["variants"][v][key])
            bad = []
            CC.compare_masked(panel, dic, ws, cfg, bad)
            want = f"{day} 지운 자료.variants.{v}.{key}"
            assert len(bad) == 1 and bad[0].startswith(want), (v, key, bad)
    bad = []
    CC.compare_masked(panel, dic, rec["weeks"][:-1], cfg, bad)
    n = len(rec["weeks"])
    assert bad == [f"신호 주 수: 다시 셈 {n} ≠ 기록 {n - 1}"]
    ws = json.loads(json.dumps(rec["weeks"]))
    vv = ws[k]["variants"]["MAIN"]
    vv["pairs"][0]["hold"] = "NO_ROW"
    vv["counts"]["pairs_evaluable"] += 5
    vv["counts"]["hold_SEG_BREAK"] += 1
    ws[k]["d20_days"] = None
    bad = []
    CC.compare_masked(panel, dic, ws, cfg, bad)
    assert bad == []


# ── 명령 ───────────────────────────────────────────────────────────────────


def test_cli_codes(tmp_path, capsys):
    cfg = sealed_cfg(tmp_path)
    assert CLI.main(["count"], cfg) == 0
    assert capsys.readouterr().out.strip().splitlines()[-1].startswith("RESULT {")
    assert CLI.main(["verify"], cfg) == 2
    assert "잠금이 없음" in capsys.readouterr().out
    assert CLI.main(["lock"], cfg) == 2  # 기대값 없음


# ── 잠금 대상이 실행 경로의 모든 모듈을 덮음(반박 검토 B1) ─────────────────────


def _loaded(mods: str) -> set[str]:
    code = (
        f"import json, sys; import {mods}; "
        "print(json.dumps(sorted(m.__file__ for n, m in list(sys.modules.items()) "
        "if (n == 'app' or n.startswith('app.')) and getattr(m, '__file__', None))))"
    )
    out = subprocess.run(
        [sys.executable, "-c", code],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
    )
    return {
        Path(f).resolve().relative_to(REPO).as_posix() for f in json.loads(out.stdout)
    }


def test_lock_covers_every_loaded_module():
    listed = set(P.CODE_FILES) | set(P.ARCHIVE_EXTRA)
    assert all((REPO / f).is_file() for f in listed)
    every = _loaded(
        "app.weak_streak.flow, app.weak_streak.verify, app.weak_streak.crosscheck"
    )
    assert every - listed == set()
    assert _loaded("app.weak_streak.flow") - set(P.CODE_FILES) == set()
    assert set(P.CODE_FILES) - _loaded("app.weak_streak.flow") == set()
    assert "scripts/run_weak_streak.py" in P.ARCHIVE_EXTRA
