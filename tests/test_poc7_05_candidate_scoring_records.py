"""POC7-05 기록 읽기 · 검산 손상 처리 시험(검증자 r4 F14 ~ F16 · r5 F17 ~ F19 · 반박 검토) — tmp 연구 폴더만.

`tests/test_poc7_05_candidate_scoring.py` 에서 나눔(KS-10 시험 파일 줄 수 · 고정물 · 도우미는 그 파일에서 불러옴).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from datetime import timedelta
from pathlib import Path

import pytest

from app.candidate_scoring import card as CARD
from app.candidate_scoring import current as CUR
from app.candidate_scoring import flow as FL
from app.candidate_scoring import recompute as RC
from app.candidate_scoring import records as RS
from app.candidate_scoring import verify as VF
from app.candidate_scoring.protocol import COMBOS, CheckRequired
from tests.test_poc7_05_candidate_scoring import (
    _at,
    _copy,
    _cut_json,
    _explore_json,
    _lock_json,
    _rewrite,
    _run_dir,
    make_flow,
)


@pytest.fixture(scope="module")
def flow(tmp_path_factory):
    return make_flow(tmp_path_factory)


# ── r4 F14 · F15 · F16 ─────────────────────────────────────────


def test_verify_checks_and_fingerprints_the_same_read(flow, monkeypatch):
    """r4 F14 — 검산한 바이트 = 지문의 바이트: 한 판을 읽은 뒤 근거 파일이 바뀌어도 검산 · 지문은 그 판 ·
    판을 읽은 뒤 근거를 디스크에서 다시 읽지 않음 · 화면은 지금 지문과 달라 '바뀜'(일치 표시 안 함)."""
    cfg = _copy(flow, "f14", src="out")
    run = _run_dir(cfg)
    lid, rid = run.parent.parent.name, run.name
    real_tree, real_read = RS.read_tree, Path.read_bytes
    seen: dict = {"after": []}

    def tree_then_write(root, subs=RS.ALL_SUBS, tries=3):
        snap = real_tree(root, subs, tries)
        seen["snap"] = snap
        p = run / "report.md"  # 판을 읽은 바로 뒤 쓰기가 겹침
        p.write_bytes(real_read(p) + b"\n")
        # 판 뒤에 생긴 잠금 흔적(lock.json 없는 실행 폴더)도 이 검산에 섞이지 않음
        (cfg.root / "locks" / "29991231T000000Z_ffffffff" / "runs").mkdir(parents=True)
        seen["armed"] = True
        return snap

    def watch(self):
        if seen.get("armed"):
            rel = (
                self.relative_to(cfg.root).parts
                if self.is_relative_to(cfg.root)
                else ()
            )
            if rel and rel[0] in RS.EVIDENCE_SUBS:
                seen["after"].append(str(self))
        return real_read(self)

    monkeypatch.setattr(RS, "read_tree", tree_then_write)
    monkeypatch.setattr(Path, "read_bytes", watch)
    rec = VF.verify(cfg, _at(5))
    monkeypatch.undo()
    snap = seen["snap"]
    assert rec["status"] == "MATCH" and seen["after"] == []
    assert rec["tree"] == snap.digest(RS.EVIDENCE_SUBS)
    assert (
        rec["files"]["report.md"]
        == hashlib.sha256(snap.read(f"locks/{lid}/runs/{rid}/report.md")).hexdigest()
    )
    assert rec["tree"] != RS.tree_digest(cfg.root)
    assert CARD._verify_status(RS.read_tree(cfg.root), lid, rid) == "changed"


CODE_EDITS = ["drop_field", "drop_entry", "add_entry", "change_hash"]


def _edit_code(kind):
    """앞선 잠금 코드 칸 변형 — 칸 빠짐 · 파일 하나 빠짐 · 가짜 파일 더함 · 해시 하나 바꿈(검토 D3)."""

    def go(o):
        c = o["code"]
        k = sorted(c)[0]
        if kind == "drop_field":
            o.pop("code")
        elif kind == "drop_entry":
            c.pop(k)
        elif kind == "add_entry":
            c["app/extra.py"] = "0" * 64
        else:
            c[k] = ("1" if c[k][0] != "1" else "2") + c[k][1:]

    return go


@pytest.mark.parametrize("edit", CODE_EDITS)
def test_prepare_refuses_when_earlier_lock_code_is_damaged(flow, edit):
    """r4 F15 · 검토 D3 — 앞선 잠금의 코드 칸이 빠지거나 바뀌면 '다른 코드'로 치지 않고 확인 필요
    (형식 검사 · 그 실행이 남긴 잠금 해시) — 같은 코드로 다시 잠그지 않음."""
    cfg = _copy(flow, f"f15_prepare_{edit}", src="out")
    _rewrite(_lock_json(cfg), _edit_code(edit))
    with pytest.raises(CheckRequired, match="잠금 형식이 맞지 않음|그 실행 때와 다름"):
        FL.prepare(cfg, _at(5), reason="같은 코드로 다시")
    assert len(list((cfg.root / "locks").iterdir())) == 1


def test_prepare_refuses_lock_that_its_reader_would_reject(flow, monkeypatch):
    """r4 F15 — 쓸 잠금도 읽기와 같은 검사(형식이 틀린 잠금을 써서 다음 잠금 · 검산이 막히는 일 없게)."""
    cfg = _copy(flow, "f15_write")
    shutil.rmtree(cfg.root / "locks")
    real = FL.code_hashes
    monkeypatch.setattr(
        FL,
        "code_hashes",
        lambda repo: {**real(repo), "app/candidate_scoring/score.py": "x"},
    )
    with pytest.raises(CheckRequired, match="읽기 검사를 통과하지 못함"):
        FL.prepare(cfg, _at(5), reason="정정")
    assert RS.lock_ids(RS.DiskFS(cfg.root)) == []


@pytest.mark.parametrize("edit", CODE_EDITS)
def test_verify_reports_earlier_lock_code_damage(flow, monkeypatch, edit):
    """r4 F15 · 검토 D3 — 검산도 앞선 잠금을 엄격히(형식 · 실행 때 잠금 해시) — 어긋나면 잠금 규칙 단계 어긋남."""
    cfg = _copy(flow, f"f15_verify_{edit}", src="out")
    real = FL.code_hashes
    fixed = {"app/candidate_scoring/evaluate.py": "e" * 64}
    monkeypatch.setattr(FL, "code_hashes", lambda repo: {**real(repo), **fixed})
    FL.prepare(cfg, _at(5), reason="교체 분모 정정")
    FL.run(cfg, _at(6))
    assert VF.verify(cfg, _at(7))["status"] == "MATCH"
    _rewrite(cfg.root / "locks" / flow["lock"]["id"] / "lock.json", _edit_code(edit))
    with pytest.raises(CheckRequired, match="검산 어긋남"):
        VF.verify(cfg, _at(8))
    rec = json.loads(sorted((cfg.root / "verify").iterdir())[-1].read_text())
    assert rec["status"] == "MISMATCH" and any(
        d.startswith("/lock/record") and ("잠금 형식" in d or "그 실행 때와 다름" in d)
        for d in rec["diffs"]
    ), rec["diffs"]


@pytest.mark.parametrize(
    "err", [FileNotFoundError, IsADirectoryError, NotADirectoryError]
)
def test_read_tree_retries_when_a_file_vanishes_then_refuses(flow, monkeypatch, err):
    """r4 F16 — 목록에 있던 파일이 읽기 전에 사라지면(쓰기 명령의 임시 이름) 다시 읽음 · 계속 바뀌면 확인 필요."""
    cfg = _copy(flow, f"f16_tree_{err.__name__}", src="out")
    want = RS.read_tree(cfg.root).digest(RS.ALL_SUBS)
    tmp = _run_dir(cfg) / f".rows.json.{'b' * 32}.tmp"
    tmp.write_text("[]")
    real = Path.read_bytes

    def vanish(self):
        if self == tmp:
            tmp.unlink()  # 이름을 바꿔 사라짐 · 자리가 폴더로 바뀜 등
            raise err(self)
        return real(self)

    with monkeypatch.context() as m:
        m.setattr(Path, "read_bytes", vanish)
        assert RS.read_tree(cfg.root).digest(RS.ALL_SUBS) == want

    def always(self):
        raise FileNotFoundError(self)

    with monkeypatch.context() as m:
        m.setattr(Path, "read_bytes", always)
        with pytest.raises(CheckRequired, match="계속 바뀜"):
            RS.read_tree(cfg.root)


@pytest.mark.parametrize(
    "slot",
    [
        "runs_file",
        "runs_link",
        "run_link",
        "run_file",
        "locks_file",
        "locks_link",
        "lock_link",
        "lock_file",
    ],
)
def test_folder_slot_that_is_not_a_real_folder_is_damage(flow, slot):
    """검토 D1 — 폴더 자리에 파일 · 링크가 있으면 빈 폴더로 보지 않고 손상: 잠금 거부 · 검산 어긋남 기록 ·
    카드 계산 확인 필요(가안 · 실행 전으로 보이지 않음) — 디스크 · 한 판 모두."""
    cfg = _copy(flow, f"d1_{slot}", src="out")
    locks = cfg.root / "locks"
    (lock_dir,) = locks.iterdir()
    if slot == "runs_file":
        shutil.rmtree(lock_dir / "runs")
        (lock_dir / "runs").write_text("x")
    elif slot == "runs_link":
        (lock_dir / "runs").rename(cfg.root / "runs_moved")
        (lock_dir / "runs").symlink_to(cfg.root / "runs_moved")
    elif slot == "run_link":
        (run,) = (lock_dir / "runs").iterdir()
        run.rename(cfg.root / "run_moved")
        run.symlink_to(cfg.root / "run_moved")
    elif slot == "run_file":
        (lock_dir / "runs" / "stray.json").write_text("{}")
    elif slot == "locks_file":
        shutil.rmtree(locks)
        locks.write_text("x")
    elif slot == "locks_link":
        locks.rename(cfg.root / "locks_moved")
        locks.symlink_to(cfg.root / "locks_moved")
    elif slot == "lock_file":  # 잠금 폴더 자리에 같은 이름 파일(검토 D6)
        lock_dir.rename(cfg.root / "lock_moved")
        lock_dir.write_text("x")
    else:
        (cfg.root / "store").mkdir()
        lock_dir.rename(cfg.root / "store" / lock_dir.name)
        lock_dir.symlink_to(cfg.root / "store" / lock_dir.name)
    with pytest.raises(CheckRequired):
        FL.prepare(cfg, _at(5), reason="같은 코드로 다시")
    with pytest.raises(CheckRequired, match="검산 어긋남"):
        VF.verify(cfg, _at(6))
    rec = json.loads(sorted((cfg.root / "verify").iterdir())[-1].read_text())
    assert rec["status"] == "MISMATCH" and rec["lock"] is None

    def card_reads(fs):
        CUR.chosen_combo(cfg, fs)
        CARD.official_summary(cfg, fs)

    for fs in (RS.DiskFS(cfg.root), RS.read_tree(cfg.root)):
        with pytest.raises(CheckRequired):
            card_reads(fs)


def test_disk_and_snapshot_classify_the_same(tmp_path):
    """검토 D2 — 디스크 읽기와 한 판이 링크(폴더 · 파일 · 끊긴 링크) · 폴더 자리 파일 · 링크 아래 경로를
    같은 종류 · 같은 목록(또는 같은 손상) · 같은 바이트로 본다."""
    root, out = tmp_path / "r", tmp_path / "outside"
    (root / "locks" / "a" / "runs" / "r1").mkdir(parents=True)
    (root / "locks" / "a" / "lock.json").write_text("{}")
    (root / "locks" / "a" / "runs" / "r1" / "run.json").write_text("{}")
    (out / "runs" / "r2").mkdir(parents=True)
    (out / "x.json").write_text("{}")
    (root / "locks" / "b").symlink_to(out)
    (root / "locks" / "a" / "link.json").symlink_to(out / "x.json")
    (root / "locks" / "a" / "dangling").symlink_to(tmp_path / "nope")
    (root / "explore").write_text("x")
    (root / "forward").symlink_to(out)
    (root / "locks" / "a" / "runs" / "r1" / "rows.json").write_text("[]")
    (root / "locks" / "a" / "runs" / "r1" / "rows.json").chmod(0)  # 읽을 수 없는 파일
    (root / "locks" / "c" / "runs").mkdir(parents=True)
    (root / "locks" / "c").chmod(0)  # 열 수 없는 폴더
    try:
        _classify_same(root, out)
    finally:
        (root / "locks" / "c").chmod(0o755)
        (root / "locks" / "a" / "runs" / "r1" / "rows.json").chmod(0o644)


def _classify_same(root: Path, out: Path) -> None:
    disk, snap = RS.DiskFS(root), RS.read_tree(root)
    rels = set(RS.ALL_SUBS)
    for dp, dns, fns in os.walk(root, followlinks=True):
        rels |= {str((Path(dp) / n).relative_to(root)) for n in dns + fns}
    assert "locks/b/runs/r2" in rels  # 링크 아래 경로도 대조
    rels |= {"locks/c", "locks/c/runs", "locks/a/runs/r1/rows.json"}
    # 대소문자만 다른 이름(대소문자를 가리지 않는 파일 시스템에서도 판과 같게 · 검토 D2)
    rels |= {"LOCKS", "locks/A", "locks/a/Lock.json", "locks/a/runs/R1/run.json"}
    rels |= {"locks/a/runs/r1/Run.json", "Explore"}
    assert (
        snap.kind("locks/c") == snap.kind("locks/a/runs/r1/rows.json") == "unreadable"
    )

    def names(fs, rel):
        try:
            return fs.names(rel)
        except CheckRequired:
            return "손상"

    def read(fs, rel):
        try:
            return fs.read(rel)
        except OSError:
            return None

    for rel in sorted(rels):
        assert disk.kind(rel) == snap.kind(rel), rel
        assert names(disk, rel) == names(snap, rel), rel
        assert read(disk, rel) == read(snap, rel), rel
    for fs in (disk, snap):
        with pytest.raises(CheckRequired, match="잠금 자리"):
            RS.lock_ids(fs)


def test_verify_slot_that_is_not_a_folder_is_broken_mark(flow):
    """검토 D1 — 검산 기록 자리가 폴더가 아니면 '검산 전'이 아니라 '검산 기록 손상'."""
    cfg = _copy(flow, "d1_verify_slot", src="out")
    run = _run_dir(cfg)
    lid, rid = run.parent.parent.name, run.name
    assert CARD._verify_status(RS.read_tree(cfg.root), lid, rid) == "MATCH"
    shutil.rmtree(cfg.root / "verify")
    assert CARD._verify_status(RS.read_tree(cfg.root), lid, rid) == "없음"
    (cfg.root / "verify").write_text("x")
    assert CARD._verify_status(RS.read_tree(cfg.root), lid, rid) == "broken"


# ── r5 F17 · F18 · F19 ─────────────────────────────────────────


def test_lock_changed_after_run_is_refused_on_every_path(flow):
    """r5 F17 — 실행 뒤 바뀐 잠금(실행 때 잠금 해시와 다름)은 잠금을 읽는 모든 경로에서 같은 엄격 읽기로 멈춤:
    잠금 · 실행 · 마지막 잠금 · 고른 식(디스크 · 한 판) · 카드 공식 요약 / 검산은 어긋남 기록."""
    cfg = _copy(flow, "f17_all", src="out")
    p = _lock_json(cfg)
    p.write_bytes(p.read_bytes() + b"\n")
    snap = RS.read_tree(cfg.root)
    for name, call in (
        ("prepare", lambda: FL.prepare(cfg, _at(5), reason="같은 코드로 다시")),
        ("run", lambda: FL.run(cfg, _at(6))),
        ("latest_lock", lambda: FL.latest_lock(cfg.root)),
        ("chosen_disk", lambda: CUR.chosen_combo(cfg)),
        ("chosen_snap", lambda: CUR.chosen_combo(cfg, snap)),
        ("official", lambda: CARD.official_summary(cfg, snap)),
    ):
        with pytest.raises(CheckRequired, match="그 실행 때와 다름"):
            call()
    with pytest.raises(CheckRequired, match="검산 어긋남"):
        VF.verify(cfg, _at(7))
    rec = json.loads(sorted((cfg.root / "verify").iterdir())[-1].read_text())
    assert rec["status"] == "MISMATCH" and any(
        d.startswith("/run/lock_sha256") for d in rec["diffs"]
    ), rec["diffs"]


def _old_tree_digest(root: Path, subs: tuple) -> str:
    """r4 앞 지문 계산(정상 폴더 대조용 참조 구현 · records.py 를 부르지 않음)."""
    h = hashlib.sha256()
    for sub in subs:
        base = root / sub
        h.update(f"<{sub}:{int(base.exists())}>".encode())
        if not base.is_dir():
            continue
        for q in sorted(base.rglob("*")):
            rel = str(q.relative_to(root))
            if q.is_dir():
                h.update(f"D|{rel}\n".encode())
            elif q.is_file():
                h.update(
                    f"F|{rel}|".encode()
                    + hashlib.sha256(q.read_bytes()).digest()
                    + b"\n"
                )
            else:
                h.update(f"O|{rel}\n".encode())
    return h.hexdigest()


def test_top_level_slot_kind_is_in_fingerprint(flow, tmp_path):
    """r5 F18 — 맨 위 자리의 종류(없음 · 빈 폴더 · 파일 · 다른 내용 파일 · 링크 · 읽을 수 없음)가 바뀌면 지문이 바뀜 ·
    정상 폴더(폴더 · 없음)는 이전 지문 계산과 같은 값(옛 검산 기록과 대조 가능)."""
    cfg = _copy(flow, "f18_compat", src="out")
    for subs in (RS.EVIDENCE_SUBS, RS.ALL_SUBS):
        assert RS.read_tree(cfg.root, subs).digest(subs) == _old_tree_digest(
            cfg.root, subs
        )
    for sub in RS.ALL_SUBS:
        root = tmp_path / sub
        root.mkdir()
        slot = root / sub
        got = {}
        got["missing"] = RS.read_tree(root).digest(RS.ALL_SUBS)
        slot.mkdir()
        got["empty_dir"] = RS.read_tree(root).digest(RS.ALL_SUBS)
        slot.rmdir()
        slot.write_text("x")
        got["file_x"] = RS.read_tree(root).digest(RS.ALL_SUBS)
        slot.write_text("y")
        got["file_y"] = RS.read_tree(root).digest(RS.ALL_SUBS)
        slot.unlink()
        slot.symlink_to(tmp_path / "nowhere")
        got["link"] = RS.read_tree(root).digest(RS.ALL_SUBS)
        slot.unlink()
        slot.mkdir()
        slot.chmod(0)
        try:
            got["unreadable_dir"] = RS.read_tree(root).digest(RS.ALL_SUBS)
        finally:
            slot.chmod(0o755)
        assert len(set(got.values())) == len(got), (sub, got)


@pytest.mark.parametrize(
    "case",
    ["rows_unreadable", "explore_file", "tree_fails", "recompute_fails", "two_runs"],
)
def test_verify_records_mismatch_when_evidence_cannot_be_read(flow, monkeypatch, case):
    """r5 F19 — 근거를 읽을 수 없거나(권한 · 탐색 자리 파일 · 연구 폴더를 못 읽음) 재계산 실패 · 실행이 둘이어도
    검산은 멈추기 전에 어긋남 기록을 하나 남김(읽은 판이 있으면 그 지문 · 잠금 · 실행)."""
    cfg = _copy(flow, f"f19_{case}", src="out")
    run = _run_dir(cfg)
    lid, rid = run.parent.parent.name, run.name
    want = {"lock": lid, "run": rid}
    prefix = {
        "rows_unreadable": "/rows.json: 파일을 읽을 수 없음",
        "explore_file": "/explore: ",
        "tree_fails": "/tree: 연구 폴더를 읽을 수 없음",
        "recompute_fails": "/recompute: 독립 재계산 실패",
        "two_runs": f"/locks/{lid}/runs: 실행이 하나가 아님",
    }[case]
    n0 = len(list((cfg.root / "verify").iterdir()))

    def boom(*a, **k):
        raise (
            CheckRequired("연구 폴더가 읽는 사이 계속 바뀜")
            if case == "tree_fails"
            else (RuntimeError("봉인 자료 읽기 실패"))
        )

    try:
        if case == "rows_unreadable":
            (run / "rows.json").chmod(0)
        elif case == "explore_file":
            shutil.rmtree(cfg.root / "explore")
            (cfg.root / "explore").write_text("x")
        elif case == "tree_fails":
            monkeypatch.setattr(RS, "read_tree", boom)
            want = {"lock": None, "run": None}
        elif case == "recompute_fails":
            monkeypatch.setattr(RC, "rebuild", boom)
        else:
            (run.parent / "29991231T000000Z_ffffffff").mkdir()
            want = {"lock": lid, "run": None}
        with pytest.raises(CheckRequired, match="검산 어긋남"):
            VF.verify(cfg, _at(5))
        monkeypatch.undo()
        recs = sorted((cfg.root / "verify").iterdir())
        assert len(recs) == n0 + 1
        rec = json.loads(recs[-1].read_text())
        assert (
            rec["status"] == "MISMATCH" and {k: rec[k] for k in ("lock", "run")} == want
        ), rec
        assert any(d.startswith(prefix) for d in rec["diffs"]), rec["diffs"]
        # 카드 = 마지막으로 쓴 검산 기록 하나(r6 F20): 같은 판 지문의 어긋남 · 근거를 못 읽고 멈춤 = 다시 검산 필요
        want_card = "unfinished" if case == "tree_fails" else "MISMATCH"
        assert CARD._verify_status(RS.read_tree(cfg.root), lid, rid) == want_card
        if case != "tree_fails":  # 읽은 판이 있으면 손상 기록에도 그 지문
            snap = RS.read_tree(cfg.root, RS.EVIDENCE_SUBS)
            assert rec["tree"] == snap.digest(RS.EVIDENCE_SUBS)
    finally:
        if (run / "rows.json").exists():
            (run / "rows.json").chmod(0o644)


def test_prepare_refuses_when_explore_changed_since_earlier_lock(flow):
    """r5 반박 검토 — 앞선 잠금이 본 탐색 기록(해시)과 지금 탐색 기록이 다르면 다시 잠그지 않음(형식은 맞아도)."""
    cfg = _copy(flow, "f15_explore_moved")
    xp = _explore_json(cfg)
    xp.write_bytes(xp.read_bytes() + b"\n")  # 해석은 같고 바이트만 다름
    FL.read_explore(cfg.root)  # 형식 검사는 통과
    with pytest.raises(CheckRequired, match="탐색 기록이 앞선 잠금 때와 다름"):
        FL.prepare(cfg, _at(5), reason="다시")
    assert len(list((cfg.root / "locks").iterdir())) == 1


def test_verify_reports_earlier_lock_explore_differs(flow, monkeypatch):
    """r5 반박 검토 — 검산도 앞선 잠금이 본 탐색 기록 해시를 지금 탐색 기록과 대조(마지막 잠금은 따로 대조)."""
    cfg = _copy(flow, "f15_verify_explore", src="out")
    real = FL.code_hashes
    fixed = {"app/candidate_scoring/evaluate.py": "e" * 64}
    monkeypatch.setattr(FL, "code_hashes", lambda repo: {**real(repo), **fixed})
    FL.prepare(cfg, _at(5), reason="교체 분모 정정")
    FL.run(cfg, _at(6))
    lp = cfg.root / "locks" / flow["lock"]["id"] / "lock.json"
    _rewrite(lp, lambda o: o["explore"].update({"sha256": "0" * 64}))
    (run1,) = (
        lp.parent / "runs"
    ).iterdir()  # 실행 때 해시도 맞춤(옛 형식처럼 해시 대조로는 못 잡는 경우)
    _rewrite(
        run1 / "run.json",
        lambda o: o.update(
            {"lock_sha256": hashlib.sha256(lp.read_bytes()).hexdigest()}
        ),
    )
    with pytest.raises(CheckRequired, match="검산 어긋남"):
        VF.verify(cfg, _at(7))
    rec = json.loads(sorted((cfg.root / "verify").iterdir())[-1].read_text())
    assert rec["diffs"] == [
        f"/lock/previous_explore: 앞선 잠금 {flow['lock']['id']} 때 탐색 기록과 다름"
    ], rec["diffs"]


def test_read_tree_marks_file_unreadable_when_read_fails_after_check(flow, monkeypatch):
    """r5 F19 — 권한 확인 뒤 읽는 사이 권한이 바뀌어도(읽기 실패) 판 읽기는 멈추지 않고 '읽을 수 없음' 칸 → 검산 어긋남 칸."""
    cfg = _copy(flow, "f19_race", src="out")
    rows = _run_dir(cfg) / "rows.json"
    rel = str(rows.relative_to(cfg.root))
    rows.chmod(0)
    try:
        monkeypatch.setattr(RS.os, "access", lambda *a, **k: True)  # 확인은 통과
        snap = RS.read_tree(cfg.root)
        assert snap.kind(rel) == "unreadable"
    finally:
        rows.chmod(0o644)


# ── r5 반박 검토 D1 ~ D8 ─────────────────────────────────────────


@pytest.mark.parametrize("disable", ["drop_key", "cut", "unreadable", "dir"])
def test_lock_tamper_with_run_record_disabled_is_refused(flow, disable):
    """검토 D1 — 실행 뒤 잠금을 바꾸고 실행 기록의 해시 칸을 지우거나 · 깨거나 · 읽을 수 없게 · 폴더로 바꿔도
    엄격 잠금 읽기는 대조를 건너뛰지 않고 멈춤(마지막 잠금 · 고른 식 · 카드 공식 요약 · 다시 잠그기)."""
    cfg = _copy(flow, f"d1_{disable}", src="out")
    lp = _lock_json(cfg)
    _rewrite(
        lp, lambda o: o.update({"chosen": next(c for c in COMBOS if c != o["chosen"])})
    )
    rj = _run_dir(cfg) / "run.json"
    if disable == "drop_key":
        _rewrite(rj, lambda o: o.pop("lock_sha256"))
    elif disable == "cut":
        _cut_json(rj)
    elif disable == "unreadable":
        rj.chmod(0)
    else:
        rj.unlink()
        rj.mkdir()
    try:
        snap = RS.read_tree(cfg.root)
        for call in (
            lambda: FL.latest_lock(cfg.root),
            lambda: CUR.chosen_combo(cfg),
            lambda: CUR.chosen_combo(cfg, snap),
            lambda: CARD.official_summary(cfg, snap),
            lambda: FL.prepare(cfg, _at(5), reason="다시"),
        ):
            with pytest.raises(CheckRequired, match="잠금 해시가 없음|대조하지 못함"):
                call()
    finally:
        if rj.is_file():
            rj.chmod(0o644)


def test_legacy_run_without_lock_hash_only_when_named(flow, monkeypatch):
    """검토 D1 — 잠금 해시 칸이 없는 완료 실행은 이름으로 적은 옛 형식 실행만 받음(그 밖에는 손상)."""
    cfg = _copy(flow, "d1_legacy", src="out")
    run = _run_dir(cfg)
    _rewrite(run / "run.json", lambda o: o.pop("lock_sha256"))
    with pytest.raises(CheckRequired, match="완료 실행 기록에 잠금 해시가 없음"):
        FL.latest_lock(cfg.root)
    monkeypatch.setattr(RS, "LEGACY_UNANCHORED_RUNS", frozenset({run.name}))
    assert FL.latest_lock(cfg.root)[0] == run.parent.parent.name


@pytest.mark.parametrize(
    "name,depth",
    [
        ("rows.json", 50000),
        ("rows.json", 5000),
        ("run.json", 50000),
        ("lock.json", 50000),
    ],
)
def test_deeply_nested_record_is_damage_not_crash(flow, name, depth):
    """검토 D3 — 아주 깊이 중첩된 기록(해석 · 대조 중 재귀 한계)도 손상: 검산은 어긋남 기록 · 잠금 명령은 확인 필요."""
    cfg = _copy(flow, f"d3_{name}_{depth}", src="out")
    target = _lock_json(cfg) if name == "lock.json" else _run_dir(cfg) / name
    target.write_bytes(b"[" * depth + b"]" * depth)
    n0 = len(list((cfg.root / "verify").iterdir()))
    with pytest.raises(CheckRequired, match="검산 어긋남"):
        VF.verify(cfg, _at(5))
    assert len(list((cfg.root / "verify").iterdir())) == n0 + 1
    if name != "rows.json":
        with pytest.raises(CheckRequired):
            FL.prepare(cfg, _at(6), reason="다시")


def test_dangling_locks_link_is_damage_not_draft(flow):
    """검토 D4 — 잠금 자리가 끊긴 링크면 '가안'이 아니라 손상(디스크 · 판 · 이번 주 계산 같은 판정)."""
    cfg = _copy(flow, "d4_dangling", src="out")
    shutil.rmtree(cfg.root / "locks")
    (cfg.root / "locks").symlink_to(cfg.root / "nowhere")
    for call in (
        lambda: CUR.chosen_combo(cfg),
        lambda: CUR.chosen_combo(cfg, CARD.read_snap(cfg)),
    ):
        with pytest.raises(CheckRequired):
            call()


def test_run_refuses_linked_lock_weeks(flow):
    """검토 D5 — 실행 명령도 판과 같은 분류: 잠금 주 기록이 링크면(같은 바이트여도) 확인 필요 · 실행 폴더 안 만듦."""
    cfg = _copy(flow, "d5_weeks_link")
    (lock_dir,) = (cfg.root / "locks").iterdir()
    wk = lock_dir / "weeks.json"
    wk.rename(cfg.root / "weeks_moved.json")
    wk.symlink_to(cfg.root / "weeks_moved.json")
    with pytest.raises(CheckRequired, match="잠금 주 기록 파일을 읽을 수 없음"):
        FL.run(cfg, _at(5))
    assert not (lock_dir / "runs").exists()


def test_explore_again_refused_when_locks_exist(flow):
    """검토 D7 — 탐색 기록이 없어져도 잠금이 있으면 다시 탐색하지 않음(잠금이 본 탐색이 사라짐 = 확인 필요)."""
    cfg = _copy(flow, "d7_reexplore", src="out")
    shutil.rmtree(cfg.root / "explore")
    with pytest.raises(CheckRequired, match="잠금이 이미 있음"):
        FL.explore(cfg, _at(5))


def test_non_utf8_names_do_not_stop_digest_or_record(flow, monkeypatch):
    """검토 D8 — UTF-8 이 아닌 이름(운영체제 바이트)도 지문 계산 · 검산 기록 쓰기가 멈추지 않음."""
    odd = os.fsdecode(b"locks/\xff")
    snap = RS.Snap(
        {"locks": ("dir", None), odd: ("dir", None)},
        {s: s == "locks" for s in RS.EVIDENCE_SUBS},
    )
    assert len(snap.digest(RS.EVIDENCE_SUBS)) == 64
    cfg = _copy(flow, "d8_odd", src="out")

    def boom(fs):
        raise CheckRequired(f"잠금 자리 손상: {odd}")

    monkeypatch.setattr(RS, "lock_ids", boom)
    with pytest.raises(CheckRequired, match="검산 어긋남"):
        VF.verify(cfg, _at(5))
    rec = json.loads(sorted((cfg.root / "verify").iterdir())[-1].read_text())
    assert rec["status"] == "MISMATCH" and "\\udcff" in rec["diffs"][0]


# ── r6 F20 — 쓴 순서 = 이름 순서 · 카드는 마지막으로 쓴 검산 하나 ─────────


@pytest.mark.parametrize("back", [timedelta(minutes=1), timedelta(0)])
def test_later_verify_after_clock_back_is_last_and_shown(flow, monkeypatch, back):
    """r6 F20 — 일치 검산 뒤 시계가 뒤로 가거나(같은 초 포함) 다시 검산이 어긋나면, 새 기록 이름이 앞 기록 뒤 ·
    실제 시각은 created_at 그대로 · 카드는 '어긋남'(이전 '일치'를 보이지 않음)."""
    cfg = _copy(flow, f"f20_back_{back.seconds}", src="out")
    run = _run_dir(cfg)
    lid, rid = run.parent.parent.name, run.name
    assert CARD._verify_status(RS.read_tree(cfg.root), lid, rid) == "MATCH"
    before = sorted(p.name for p in (cfg.root / "verify").iterdir())

    def boom(*a, **k):
        raise RuntimeError("봉인 자료 읽기 실패")

    monkeypatch.setattr(RC, "rebuild", boom)
    when = _at(4) - back
    with pytest.raises(CheckRequired, match="검산 어긋남"):
        VF.verify(cfg, when)
    monkeypatch.undo()
    names = sorted(p.name for p in (cfg.root / "verify").iterdir())
    new = [n for n in names if n not in before]
    assert len(new) == 1 and names[-1] == new[0]
    rec = json.loads((cfg.root / "verify" / new[0]).read_text())
    assert rec["status"] == "MISMATCH" and rec["created_at"] == when.isoformat()
    assert CARD._verify_status(RS.read_tree(cfg.root), lid, rid) == "MISMATCH"


def test_broken_verify_after_clock_back_is_last_and_unfinished(flow, monkeypatch):
    """r6 F20 — 근거를 못 읽고 멈춘 손상 검산 기록도 앞 기록 뒤 이름 · 카드는 '다시 검산 필요'(이전 일치 아님)."""
    cfg = _copy(flow, "f20_broken_back", src="out")
    run = _run_dir(cfg)
    lid, rid = run.parent.parent.name, run.name

    def boom(*a, **k):
        raise CheckRequired("연구 폴더가 읽는 사이 계속 바뀜")

    monkeypatch.setattr(RS, "read_tree", boom)
    with pytest.raises(CheckRequired, match="검산 어긋남"):
        VF.verify(cfg, _at(1))
    monkeypatch.undo()
    names = sorted(p.name for p in (cfg.root / "verify").iterdir())
    rec = json.loads((cfg.root / "verify" / names[-1]).read_text())
    assert rec["lock"] is None and rec["created_at"] == _at(1).isoformat()
    assert CARD._verify_status(RS.read_tree(cfg.root), lid, rid) == "unfinished"


def test_next_id_after_all_records_ignores_other_names(tmp_path):
    """r6 F20 — 새 id 는 그 폴더의 모든 기록 id 뒤(숨김 · 다른 이름 무시 · 같은 초 · 앞 시각이면 1초 뒤 · 뒤 시각이면 그 시각)."""
    d = tmp_path / "verify"
    d.mkdir()
    last = _at(4).strftime("%Y%m%dT%H%M%SZ") + "_aaaaaaaa"
    for n in (f"{last}.json", "notes.json", ".x.json.0123.tmp", "zzz.txt"):
        (d / n).write_text("{}")
    fs = RS.DiskFS(tmp_path)
    one_after = (_at(4) + timedelta(seconds=1)).strftime("%Y%m%dT%H%M%SZ_")
    assert RS.next_id(fs, "verify", _at(1)).startswith(one_after)  # 시계가 뒤로
    for _ in range(20):  # 같은 초 — 뒤 문자(난수)와 관계없이 늘 앞 기록 뒤
        assert RS.next_id(fs, "verify", _at(4)) > last
    later = _at(30).strftime("%Y%m%dT%H%M%SZ_")
    assert RS.next_id(fs, "verify", _at(30)).startswith(later)  # 보통
    assert RS.next_id(RS.DiskFS(tmp_path / "none"), "verify", _at(1)).startswith(
        _at(1).strftime("%Y%m%dT%H%M%SZ_")
    )


def test_card_verify_mark_after_correction_lock_is_not_yet(flow, monkeypatch):
    """r6 F20 — 마지막 검산 기록이 앞 잠금의 것이면(정정 잠금 · 실행 뒤 검산 전) '검산 전'(앞 잠금의 일치 아님)."""
    cfg = _copy(flow, "f20_relock", src="out")
    real = FL.code_hashes
    fixed = {"app/candidate_scoring/evaluate.py": "e" * 64}
    monkeypatch.setattr(FL, "code_hashes", lambda repo: {**real(repo), **fixed})
    lock2 = FL.prepare(cfg, _at(5), reason="교체 분모 정정")
    FL.run(cfg, _at(6))
    (run2,) = (cfg.root / "locks" / lock2["id"] / "runs").iterdir()
    assert CARD._verify_status(RS.read_tree(cfg.root), lock2["id"], run2.name) == "없음"


# ── r6 반박 검토 D1 ~ D4 — 검산 기록 가리기 한 규칙 ─────────


@pytest.mark.parametrize("junk", ["dir", "json", "txt", "json_record"])
def test_verify_still_records_with_bad_date_name_and_card_is_broken(flow, junk):
    """검토 D1 — 검산 기록 폴더에 날짜가 틀린 시각 꼴 이름이 있어도 검산은 멈추지 않고 기록 · 카드는 손상(기록 아닌 이름)."""
    cfg = _copy(flow, f"r6d1_{junk}", src="out")
    run = _run_dir(cfg)
    lid, rid = run.parent.parent.name, run.name
    bad = cfg.root / "verify" / "20261199T000000Z_00000000"
    if junk == "dir":
        bad.mkdir()
    elif (
        junk == "json_record"
    ):  # 올바른 일치 기록 내용 · 날짜가 틀린 이름(이름 순서로는 맨 뒤)
        rec = json.loads(sorted((cfg.root / "verify").iterdir())[-1].read_text())
        rec["id"] = bad.name
        bad.with_suffix(".json").write_text(json.dumps(rec))
    else:
        bad.with_suffix(f".{junk}").write_text("{}")
    n0 = len(list((cfg.root / "verify").iterdir()))
    assert VF.verify(cfg, _at(5))["status"] == "MATCH"
    assert len(list((cfg.root / "verify").iterdir())) == n0 + 1
    assert CARD._verify_status(RS.read_tree(cfg.root), lid, rid) == "broken"


def test_verify_refuses_when_last_name_cannot_be_followed(flow):
    """검토 D1 — 더 뒤 이름을 만들 수 없는 시각(9999-12-31 23:59:59)이면 확인 필요(프로그램 오류 아님)."""
    cfg = _copy(flow, "r6d1_overflow", src="out")
    (cfg.root / "verify" / "99991231T235959Z_00000000.json").write_text("{}")
    with pytest.raises(CheckRequired, match="너무 뒤 시각"):
        VF.verify(cfg, _at(5))


def test_unreadable_later_record_still_ordered_before_new(flow, monkeypatch):
    """검토 D2 — 뒤 시각 기록이 읽을 수 없는 동안 시계가 뒤로 간 검산이 어긋나도, 새 이름은 그 기록 뒤 · 읽을 수 없는
    동안 카드 = 손상 · 권한을 되돌리면 카드 = 어긋남(옛 일치 아님)."""
    cfg = _copy(flow, "r6d2_unreadable", src="out")
    run = _run_dir(cfg)
    lid, rid = run.parent.parent.name, run.name
    later = VF.verify(cfg, _at(10))
    lp = cfg.root / "verify" / f"{later['id']}.json"
    lp.chmod(0)
    try:

        def boom(*a, **k):
            raise RuntimeError("봉인 자료 읽기 실패")

        monkeypatch.setattr(RC, "rebuild", boom)
        with pytest.raises(CheckRequired, match="검산 어긋남"):
            VF.verify(cfg, _at(5))
        monkeypatch.undo()
        names = sorted(p.name for p in (cfg.root / "verify").iterdir())
        assert names[-1] > lp.name
        assert CARD._verify_status(RS.read_tree(cfg.root), lid, rid) == "broken"
    finally:
        lp.chmod(0o644)
    assert CARD._verify_status(RS.read_tree(cfg.root), lid, rid) == "MISMATCH"


def test_card_treats_non_record_name_as_broken(flow):
    """검토 D2 — 시각 꼴이 아닌 이름의 기록(manual.json 등)은 카드가 '마지막'으로 고르지 않고 손상으로 봄(쓰기와 같은 규칙)."""
    cfg = _copy(flow, "r6d2_manual", src="out")
    run = _run_dir(cfg)
    lid, rid = run.parent.parent.name, run.name
    src = sorted((cfg.root / "verify").iterdir())[-1]
    rec = json.loads(src.read_text())
    rec["id"] = "manual"
    (cfg.root / "verify" / "manual.json").write_text(json.dumps(rec))
    assert CARD._verify_status(RS.read_tree(cfg.root), lid, rid) == "broken"


def test_card_after_broken_record_then_repair_is_changed(flow):
    """검토 D3 — 마지막 검산이 잠금 자리 손상으로 멈춘 뒤 손상이 고쳐지면 '검산 전'이 아니라 '다시 검산 필요'."""
    cfg = _copy(flow, "r6d3_repair", src="out")
    run = _run_dir(cfg)
    lid, rid = run.parent.parent.name, run.name
    orphan = cfg.root / "locks" / "29991231T000000Z_ffffffff"
    (orphan / "runs").mkdir(parents=True)
    with pytest.raises(CheckRequired, match="검산 어긋남"):
        VF.verify(cfg, _at(5))
    shutil.rmtree(orphan)
    assert CARD._verify_status(RS.read_tree(cfg.root), lid, rid) == "changed"


def test_card_last_record_of_earlier_lock_without_tree_is_not_yet(flow, monkeypatch):
    """검토 D4 — 마지막 기록이 앞 잠금의 멈춘 검산(지문 없음)이면 지금 실행은 '검산 전'(근거 못 읽음 사유 아님)."""
    cfg = _copy(flow, "r6d4_old_lock", src="out")
    real = FL.code_hashes
    fixed = {"app/candidate_scoring/evaluate.py": "e" * 64}
    monkeypatch.setattr(FL, "code_hashes", lambda repo: {**real(repo), **fixed})
    lock2 = FL.prepare(cfg, _at(5), reason="교체 분모 정정")
    FL.run(cfg, _at(6))
    (run2,) = (cfg.root / "locks" / lock2["id"] / "runs").iterdir()
    vid = RS.next_id(RS.DiskFS(cfg.root), "verify", _at(7))
    base = json.loads(sorted((cfg.root / "verify").iterdir())[-1].read_text())
    rec = {
        **{k: base[k] for k in ("schema", "notes", "files", "code")},
        "id": vid,
        "created_at": _at(7).isoformat(),
        "lock": flow["lock"]["id"],
        "run": None,
        "status": "MISMATCH",
        "n_diffs": 1,
        "diffs": ["/x: 시험"],
    }
    (cfg.root / "verify" / f"{vid}.json").write_text(json.dumps(rec))
    assert CARD._verify_status(RS.read_tree(cfg.root), lock2["id"], run2.name) == "없음"
