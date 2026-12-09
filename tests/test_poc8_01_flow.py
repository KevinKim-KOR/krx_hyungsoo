"""POC8-01 사팔 깔때기 · 기록 흐름(count → lock → run → verify) · 잠긴 사본 · 기록 밖 고정값 · 명령
(합성 봉인 DB · 합성 코스피 파일 · 합성 맥 시세 DB · 합성 근거 파일 — 라이브 DB · 실제 연구 폴더 안 씀)."""

from __future__ import annotations

import dataclasses
import importlib.util
import json
import py_compile
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.entry_timing.protocol import dumps
from app.regime_compare import flow as FL
from app.regime_compare import inputs as IN
from app.regime_compare import protocol as PT
from app.regime_compare import records as RR
from app.regime_compare import sapal as SP
from app.regime_compare import study as ST
from app.regime_compare import verify as VF
from app.regime_compare import verify_calc as VC
from app.regime_compare.protocol import (
    EV_DIR,
    INPUT_FILE,
    MARKET_FILE,
    WHY,
    CheckRequired,
)
from scripts import run_regime_compare as CLI
from tests import _poc8_01_fixture as FX

NOW = datetime(2026, 12, 9, tzinfo=timezone.utc)


def _at(minute: int) -> datetime:
    return NOW.replace(minute=minute)


def _pin(monkeypatch, cfg) -> None:
    d = Path(cfg.root) / "locks"
    lid = sorted(p.name for p in d.iterdir() if not p.name.startswith("."))[-1]
    pins = {
        lid: {
            "lock_sha256": RR.sha((d / lid / "lock.json").read_bytes()),
            "run_sha256": RR.sha((d / lid / "run" / "run.json").read_bytes()),
        }
    }
    monkeypatch.setattr(VF, "ANCHORS", pins)


@pytest.fixture()
def cfg(tmp_path, monkeypatch):
    FX.ranges(monkeypatch)
    monkeypatch.setattr(VF, "ANCHORS", {})  # 공식 고정값 대신 시험 기록의 고정값만
    c = FX.flow_cfg(tmp_path)
    cnt = FL.count(c, _at(0))["counts"]
    return dataclasses.replace(c, expected=cnt)


@pytest.fixture()
def done(cfg, monkeypatch):
    lk = FL.lock(cfg, _at(1))
    out = FL.run(cfg, _at(2))
    _pin(monkeypatch, cfg)
    return cfg, lk, out


# ── 사팔 깔때기 ─────────────────────────────────────────────────────────────


class _Stub:
    def __init__(self, rows: dict, raw: set, ex=()):
        self.rows, self.rawset = rows, raw
        self.cov = type("Cov", (), {"ex_dates": set(ex)})()

    def closed(self, d):
        return d in self.rows

    def lack(self, d):
        return [] if d in self.rawset else ["원가격 근거"]

    def raw(self, d):
        return self.closed(d) and not self.lack(d)


def test_stage_incomplete_window_names_rows_and_day10():
    dd = _Stub({"2026-12-07": 1}, set())
    st, grp, why, run = SP._stage("2026-12-04", ["2026-12-07"], dd, "2026-12-07")
    assert (st, grp, run) == (1, "평가 창 미완료", 0)
    assert (
        why
        == "12/7 가격 행은 있으나 원가격 · 분배락 확인 근거가 없고, 12/18까지의 평가 창도 미완료"
    )


def test_stage_order_base_then_window_then_ex_date():
    days = [f"2026-11-{d:02d}" for d in (2, 3, 4, 5, 6, 9, 10, 11, 12, 13)]
    rows = {d: 1 for d in days + ["2026-10-30"]}
    dd = _Stub(rows, set(days))
    assert SP._stage("2026-10-30", days, dd, days[-1])[:2] == (
        2,
        "판단일 원가격 근거 · 분배락 확인 없음",
    )
    dd = _Stub(rows, set(days[:5]) | {"2026-10-30"})
    st, _, why, run = SP._stage("2026-10-30", days, dd, days[-1])
    assert (st, run) == (2, 5) and why.startswith("6일째(11/9)부터")
    dd = _Stub(rows, set(rows), ex=["2026-11-05"])
    assert SP._stage("2026-10-30", days, dd, days[-1])[2] == "판단일 뒤 분배락 11/5"
    dd = _Stub(rows, set(rows))
    assert SP._stage("2026-10-30", days, dd, days[-1]) == (3, None, None, 10)
    dd = _Stub({d: 1 for d in days[:4]}, set())
    assert SP._stage("2026-10-30", days, dd, days[-1])[:3] == (
        1,
        "확정 행 없음",
        "5일째(11/6) 확정 행 없음",
    )


def test_funnel_matches_independent_reader(cfg):
    mk = IN.read_market(cfg)
    idx, cov, info = IN.load_evidence(cfg.ev_root)
    f = SP.funnel(mk, idx, cov, info)
    ev = {r: (Path(cfg.ev_root) / r).read_bytes() for r in IN.ev_files(cfg.ev_root)}
    v = VC.funnel(json.loads(dumps(mk)), ev)
    assert f["box"] > 0 and f["window"] > 0 and f["raw"] == 0 and f["full_raw"]
    cols = ("j", "regime", "stage", "raw_run", "stop", "detail", "overlap", "total")
    assert [[r[c] for c in cols] for r in f["box_weeks"]] == v["box_weeks"]
    assert [[r[c] for c in cols] for r in f["recent"]] == v["recent"]
    assert f["stops"] == v["stops"] and all(r["detail"] for r in f["box_weeks"])
    assert [[r["j"], r["regime"]] for r in f["full_raw"]] == v["full_raw"]
    assert len(info["raw_days"]) == FX.RAW_TAIL == len(v["evidence"]["raw_days"])


def test_funnel_stops_if_a_box_week_becomes_comparable(cfg, monkeypatch):
    mk = IN.read_market(cfg)
    idx, cov, info = IN.load_evidence(cfg.ev_root)
    monkeypatch.setattr(SP, "_stage", lambda *a: (3, None, None, 10))
    with pytest.raises(CheckRequired, match="판정 Q2"):
        SP.funnel(mk, idx, cov, info)


def test_market_rows_after_board_are_dropped(cfg):
    import sqlite3

    con = sqlite3.connect(cfg.market_db)
    con.execute(
        "UPDATE etf_daily_price SET fetched_at='2026-12-08T07:00:00Z' WHERE rowid=1"
    )
    con.commit()
    con.close()
    mk = IN.read_market(cfg)
    assert mk["etf_dropped"] == 1 and mk["kospi_dropped"] == 0


# ── 분모 · 잠금 · 실행 ───────────────────────────────────────────────────────


def _keys(x):
    if isinstance(x, dict):
        for k, v in x.items():
            yield k
            yield from _keys(v)
    elif isinstance(x, list):
        for v in x:
            yield from _keys(v)


def test_count_has_no_returns(cfg):
    c = cfg.expected
    assert not {"ret", "mdd", "values", "diff_mean"} & set(_keys(c))
    assert c["masked"] == {"regime": 0, "case": 0, "trend1": 0, "trend2": 0}
    assert set(c["regimes"]) == {"rebound", "up", "box", "defer"}
    assert sum(c["regimes"].values()) == c["weeks"]["n"]
    assert not (Path(cfg.root) / "locks").exists()


def test_counts_md_shows_every_rebound_overlap_kind(cfg):
    from app.regime_compare import report as RP

    c = json.loads(json.dumps(cfg.expected))
    c["rebound"]["overlap"] = {"alone": 1, "up+box": 2}
    md = "\n".join(RP._counts(c))
    assert (
        "반등 단독 1 · 상승과 겹침 0 · 박스와 겹침 0 · 상승 · 박스 둘 다와 겹침 2" in md
    )


def test_lock_needs_expected_and_matching_counts(cfg):
    with pytest.raises(CheckRequired, match="기대값이 비어"):
        FL.lock(dataclasses.replace(cfg, expected=None), _at(1))
    bad = dict(cfg.expected, weeks={"n": 0})
    with pytest.raises(CheckRequired, match="분모가 기대값과 다름"):
        FL.lock(dataclasses.replace(cfg, expected=bad), _at(1))


def test_lock_copies_all_inputs_with_hashes(done):
    cfg, lk, _ = done
    d = Path(cfg.root) / "locks" / lk["id"]
    inp = lk["input"]
    assert RR.sha((d / INPUT_FILE).read_bytes()) == inp["kospi"]["sha256"]
    assert RR.sha((d / MARKET_FILE).read_bytes()) == inp["market"]["sha256"]
    assert len(inp["evidence"]) == 2
    for rel, h in inp["evidence"].items():
        assert (
            RR.sha((d / EV_DIR / rel).read_bytes())
            == h
            == RR.sha((Path(cfg.ev_root) / rel).read_bytes())
        )
    assert RR.lock_shape(lk, lk["id"]) == []


def test_run_once_writes_results_and_refuses_second_run(done):
    cfg, lk, out = done
    d = Path(cfg.root) / "locks" / lk["id"] / "run"
    assert sorted(p.name for p in d.iterdir()) == sorted(
        ["started.json", "run.json", *RR.RUN_FILES]
    )
    rep = out["report"]
    assert rep["counts"] == lk["counts"]
    rows = json.loads((d / "rows.json").read_bytes())["rows"]
    assert (
        len(rows)
        == rep["summary"]["all"]["weeks"]
        == sum(lk["counts"]["evaluable"].values())
    )
    fp, summ = rep["first_page"], rep["summary"]
    assert fp["headline"].startswith("급락 후 반등")
    dfr = summ["defer"]
    assert sum(dfr["why"].values()) == dfr["weeks"] > 0
    assert f"분류 유보 {dfr['weeks']}주(" in fp["outside"]
    assert "분류 유보 행과 전체 행에 들어간다" in fp["outside"]
    assert "전체 행에만" not in fp["outside"]
    for k, v in dfr["why"].items():
        assert f"{WHY[k]} {v}" in fp["outside"]
    row = next(r for r in rep["sapal"]["box_weeks"] if r["j"] == ST.CASE_DAY)
    share = int(100 * row["overlap"] / row["total"] + 0.5)
    assert any(f"계산상 박스(겹친 폭 약 {share}%)" in x for x in fp["scope"])
    md = (d / "report.md").read_text()
    assert rep["first_page"]["headline"] in md and rep["first_page"]["worst"] in md
    with pytest.raises(CheckRequired, match="이미 실행"):
        FL.run(cfg, _at(3))


def test_run_refuses_extra_file_in_locked_evidence(cfg):
    lk = FL.lock(cfg, _at(1))
    extra = (
        Path(cfg.root)
        / "locks"
        / lk["id"]
        / EV_DIR
        / "state/ml/research/poc7_17/evidence/extra.json"
    )
    extra.write_bytes(b"{}")
    with pytest.raises(CheckRequired, match="근거 사본 목록"):
        FL.run(cfg, _at(2))


def test_run_refuses_changed_locked_market_copy(cfg):
    lk = FL.lock(cfg, _at(1))
    p = Path(cfg.root) / "locks" / lk["id"] / MARKET_FILE
    p.write_bytes(p.read_bytes().replace(b'"NAVER_FDR"', b'"NAVER_FDX"', 1))
    with pytest.raises(CheckRequired, match="해시가 잠금과 다름"):
        FL.run(cfg, _at(2))


def test_lock_shape_uses_the_list_each_lock_was_written_with(cfg, monkeypatch):
    from app.regime_compare import protocol as PT

    for mod in (FL, RR):  # 첫 공식 잠금 때 목록으로 잠금을 쓴 뒤 지금 목록으로 되돌림
        monkeypatch.setattr(mod, "CODE_FILES", PT.CODE_FILES_V1)
    lk = FL.lock(cfg, _at(1))
    for mod in (FL, RR):
        monkeypatch.setattr(mod, "CODE_FILES", PT.CODE_FILES)
    fs = RR.DiskFS(Path(cfg.root))
    with pytest.raises(CheckRequired, match="lock: code"):
        RR.read_lock(fs, lk["id"])
    monkeypatch.setattr(RR, "LOCK_CODE_FILES", {lk["id"]: PT.CODE_FILES_V1})
    assert RR.read_lock(fs, lk["id"])[1]["id"] == lk["id"]
    monkeypatch.setattr(RR, "LOCK_CODE_FILES", {})
    with pytest.raises(CheckRequired, match="lock: code"):
        RR.read_lock(fs, lk["id"])


def test_relock_rules(done):
    cfg, lk, _ = done
    with pytest.raises(CheckRequired, match="사유"):
        FL.lock(cfg, _at(4))
    with pytest.raises(CheckRequired, match="코드 결함 정정만"):
        FL.lock(cfg, _at(4), reason="다시")


# ── 앞 잠금 믿기 · 정정 잠금 = 계산 코드 구문 정정 · 기록 시각 순서(검증자 r1 F1 · F2) ─────────

STUDY = "app/regime_compare/study.py"
SCRIPT = "scripts/run_regime_compare.py"


def _own_repo(cfg, tmp_path, monkeypatch):
    """잠금 · 보관 대상 코드 · 불러온 app 모듈을 tmp 저장소로 복사하고 설정 · 실행 코드 저장소 둘 다로
    (flow · verify `_bound` 가 둘이 같아야 진행 · 시험이 코드 파일을 고쳐도 실제 저장소는 그대로).
    고친 파일은 이 프로세스가 실행하지 않는다 — 계산이 바뀌지 않는 고침만 MATCH 가 된다(보관 코드 다시 계산)."""
    base = tmp_path / "repo"
    rels = set(PT.CODE_FILES) | set(PT.ARCHIVE_EXTRA) | set(PT.VERIFY_CODE)
    for rel in rels | set(RR.loaded_app_files(Path(cfg.repo))):
        dst = base / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes((Path(cfg.repo) / rel).read_bytes())
    monkeypatch.setattr(FL, "CODE_REPO", base)
    monkeypatch.setattr(VF, "CODE_REPO", base)
    return dataclasses.replace(cfg, repo=base)


def _pins(cfg) -> dict:
    d = Path(cfg.root) / "locks"
    out = {}
    for p in sorted(x.name for x in d.iterdir() if not x.name.startswith(".")):
        rf = d / p / "run" / "run.json"
        if rf.is_file():
            out[p] = {
                "lock_sha256": RR.sha((d / p / "lock.json").read_bytes()),
                "run_sha256": RR.sha(rf.read_bytes()),
            }
    return out


def _edit(cfg, rel, fn) -> None:
    f = Path(cfg.repo) / rel
    f.write_text(fn(f.read_text()))


def _rewrite(f: Path, fn) -> None:
    obj = json.loads(f.read_bytes())
    fn(obj)
    f.write_bytes(dumps(obj))


@pytest.fixture()
def own(cfg, tmp_path, monkeypatch):
    c = _own_repo(cfg, tmp_path, monkeypatch)
    lk = FL.lock(c, _at(1))
    FL.run(c, _at(2))
    monkeypatch.setattr(VF, "ANCHORS", _pins(c))
    return c, lk


def test_code_shape_ignores_comments_docstrings_and_layout_only():
    src = '''"""모듈 설명."""
X = 1


def f(a, b):
    """함수 설명."""
    if a:
        return a + b
    else:
        "홀로 선 글"
        return b
'''.encode()
    same = '''"""다른 설명."""
X = 1  # 주석
def f(a,
      b):
    if a:

        return (a +
                b)
    else:
        return b
'''.encode()
    shape = FL.code_shape(src, "x.py")
    assert FL.code_shape(same, "x.py") == shape
    assert FL.code_shape(src.replace(b"a + b", b"b + a"), "x.py") != shape
    assert FL.code_shape(src + b"Y = 2\n", "x.py") != shape
    assert FL.code_shape(b"# a", "x.md") != FL.code_shape(b"# b", "x.md")
    with pytest.raises(CheckRequired, match="해석할 수 없음"):
        FL.code_shape(b"def (", "x.py")
    utf = "X = 'é'\n".encode("utf-8")  # 인코딩 선언이 글자 값을 바꿈(반박 검토 r1-6)
    assert FL.code_shape(b"# -*- coding: latin-1 -*-\n" + utf, "x.py") != FL.code_shape(
        utf, "x.py"
    )


def test_relock_needs_a_calc_code_syntax_change(own, monkeypatch):
    """명령 파일 주석 · 계산 파일 주석 · 설명 글만 바꾼 정정 잠금 = 거절 · 계산 코드 구문이 바뀌면 통과 · 검산 일치."""
    c, lk = own
    _edit(c, SCRIPT, lambda t: t + "# 주석만\n")
    with pytest.raises(CheckRequired, match="구문상 같음"):
        FL.lock(c, _at(4), reason="명령 파일 주석")
    _edit(c, STUDY, lambda t: t.replace('"""', '"""설명 글만 · ', 1) + "\n# 주석\n")
    with pytest.raises(CheckRequired, match="구문상 같음"):
        FL.lock(c, _at(4), reason="계산 파일 주석 · 설명 글")
    _edit(c, STUDY, lambda t: t + "_CORRECTED = 1\n")
    lk2 = FL.lock(c, _at(4), reason="계산 코드 정정")
    assert lk2["previous_lock"] == lk["id"] and lk2["previous_run"] == "OK"
    FL.run(c, _at(5))
    monkeypatch.setattr(VF, "ANCHORS", _pins(c))
    rec = VF.verify(c, _at(6))
    assert rec["status"] == "MATCH", rec["mismatches"]


@pytest.mark.parametrize(
    "spoil, msg",
    [
        ("lock_code", "lock_sha256 ≠ lock.json"),
        ("archive_file", "보관 app/regime_compare/study.py"),
        ("manifest", "보관 manifest 없음"),
        ("started", "시작 표지 없음"),
        ("hidden_pin", "잠금 목록에 없는 앞 잠금"),
        ("hidden_archive", "잠금 목록에 없는 앞 잠금"),
        ("unpinned", "결과를 봤을 수 있는데 기록 밖 고정값에 없음"),
    ],
)
def test_relock_trusts_a_seen_lock_only_through_its_record_chain(
    own, monkeypatch, spoil, msg
):
    """앞 잠금 기록을 바꿔 '코드가 다름'을 꾸미면 거절(고정값을 바뀐 기록에 맞춰도 기록 사슬로) · 숨긴 앞 기록 ·
    고정값 없는 '결과를 봤을 수 있는' 앞 잠금도 거절(검증자 r3 F4 · 반박 검토 r3)."""
    c, lk = own
    root, lid = Path(c.root), lk["id"]
    if spoil == "lock_code":
        _rewrite(
            root / "locks" / lid / "lock.json",
            lambda o: o["code"].update({STUDY: "0" * 64}),
        )
    elif spoil == "archive_file":
        f = root / "code_archive" / lid / "files" / STUDY
        f.write_bytes(f.read_bytes() + b"_X = 1\n")
    elif spoil == "manifest":
        (root / "code_archive" / lid / "manifest.json").unlink()
    elif spoil == "started":
        (root / "locks" / lid / "run" / "started.json").unlink()
    elif spoil == "hidden_archive":
        (root / "code_archive" / "20261208T000000Z_deadbeef").mkdir()
    extra = {"20261208T000000Z_deadbeef": {}} if spoil == "hidden_pin" else {}
    pins = {} if spoil == "unpinned" else {**_pins(c), **extra}
    monkeypatch.setattr(VF, "ANCHORS", pins)
    with pytest.raises(CheckRequired, match=msg):
        FL.lock(c, _at(4), reason="같은 계산 코드")


def test_relock_refuses_a_prior_lock_that_differs_from_its_pin(own):
    c, lk = own
    f = Path(c.root) / "locks" / lk["id"] / "lock.json"
    _rewrite(f, lambda o: o["code"].update({STUDY: "0" * 64}))
    with pytest.raises(CheckRequired, match="기록 밖 고정값과 다름"):
        FL.lock(c, _at(4), reason="같은 계산 코드")


def test_lock_and_run_refuse_times_before_earlier_records(cfg):
    with pytest.raises(CheckRequired, match="시간대"):
        FL.lock(cfg, datetime(2026, 12, 9, 0, 1))
    FL.lock(cfg, _at(1))
    with pytest.raises(CheckRequired, match="실행 시각이 잠금 작성 시각보다 앞"):
        FL.run(cfg, _at(0))
    with pytest.raises(CheckRequired, match="시간대"):
        FL.run(cfg, datetime(2026, 12, 9, 0, 3))
    FL.run(cfg, _at(3))
    with pytest.raises(CheckRequired, match="앞 실행 시작 시각보다 앞"):
        FL.lock(cfg, _at(2), reason="시계")
    with pytest.raises(CheckRequired, match="검산 시각이 실행 시각보다 앞"):
        VF.verify(cfg, _at(2))


def test_verify_rechecks_relock_and_time_order_from_records(own, monkeypatch):
    """쓰는 쪽 검사를 끈 채 만든 기록(주석만 정정 · 앞 실행 시작 < 새 잠금 시각 아님 · 실행 시각 < 잠금 시각)
    — 검산이 기록에서 다시 잡음. 앞 잠금 = 00:01 · 앞 실행 = 00:02 · 새 잠금 = 00:01:30 · 새 실행 = 00:01:10.
    """
    c, lk = own
    monkeypatch.setattr(FL, "_relock_guard", lambda *a: None)
    monkeypatch.setattr(FL, "_not_before", lambda *a: None)
    _edit(c, SCRIPT, lambda t: t + "# 주석만\n")
    FL.lock(c, NOW.replace(minute=1, second=30), reason="명령 파일 주석")
    FL.run(c, NOW.replace(minute=1, second=10))
    monkeypatch.setattr(VF, "ANCHORS", _pins(c))
    ms = VF.verify(c, _at(6))["mismatches"]
    assert any("구문상 같음" in m for m in ms), ms
    assert any("작성 시각이 앞 실행 시작 시각보다 앞" in m for m in ms), ms
    assert any("시작 시각이 잠금 시각보다 앞" in m for m in ms), ms


def test_verify_catches_lock_id_not_matching_its_time(cfg, monkeypatch):
    real = FL.new_id
    monkeypatch.setattr(FL, "new_id", lambda now: "20261209T000059Z_0000abcd")
    FL.lock(cfg, _at(1))
    monkeypatch.setattr(FL, "new_id", real)
    FL.run(cfg, _at(2))
    _pin(monkeypatch, cfg)
    ms = VF.verify(cfg, _at(5))["mismatches"]
    assert any("작성 시각이 id 와 다름" in m for m in ms), ms


def test_run_failed_after_archive_counts_as_seen(cfg, monkeypatch):
    """결과 쓰기 전 실패라도 당시 코드 보관이 있으면 결과를 보았을 수 있음 — 같은 계산 코드로 정정 잠금 거절."""
    FL.lock(cfg, _at(1))
    monkeypatch.setattr(FL, "build", lambda *a: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        FL.run(cfg, _at(2))
    fs = RR.DiskFS(Path(cfg.root))
    lid = RR.ids(fs, "locks", dirs=True)[-1]
    assert RR.run_state(fs, lid) == "FAILED"
    rec = json.loads((Path(cfg.root) / "locks" / lid / "run" / "run.json").read_bytes())
    assert rec["archive_sha256"] and rec["results_written"] is False
    assert rec["files"] == {}
    monkeypatch.setattr(
        VF, "ANCHORS", _pins(cfg)
    )  # 결과를 봤을 수 있음 = 고정값 등록 뒤
    with pytest.raises(CheckRequired, match="구문상 같음"):
        FL.lock(cfg, _at(4), reason="같은 계산 코드")
    late = Path(cfg.root) / "locks" / lid / "run" / "rows.json"
    late.write_bytes(b"{}")  # 실패 기록 뒤에 생긴 결과 파일(반박 검토 r2-2)
    with pytest.raises(CheckRequired, match="run.json 에 없는 결과 rows.json"):
        FL.lock(cfg, _at(4), reason="같은 계산 코드")
    late.unlink()
    shutil.rmtree(
        Path(cfg.root) / "code_archive" / lid
    )  # 보관을 지워도 실패 기록대로 '봄'
    with pytest.raises(CheckRequired, match="보관 manifest 없음"):
        FL.lock(cfg, _at(4), reason="같은 계산 코드")


def test_run_stopped_after_archive_without_record_counts_as_seen(cfg, monkeypatch):
    """실행 기록 없이 멈춤(시작 표지 · 보관만) = 결과를 보았을 수 있음 — 고정값이 없거나 run.json 이 없어 보관을
    묶을 수 없으면 정정 잠금 거절(검산이 다시 계산으로 증명할 수 없음 · 반박 검토 r3)."""
    lk = FL.lock(cfg, _at(1))
    monkeypatch.setattr(FL, "build", lambda *a: 1 / 0)
    monkeypatch.setattr(FL, "_failed", lambda *a: None)
    with pytest.raises(ZeroDivisionError):
        FL.run(cfg, _at(2))
    assert RR.run_state(RR.DiskFS(Path(cfg.root)), lk["id"]) == "STARTED"
    with pytest.raises(CheckRequired, match="기록 밖 고정값에 없음"):
        FL.lock(cfg, _at(4), reason="정정")
    f = Path(cfg.root) / "locks" / lk["id"] / "lock.json"
    pin = {"lock_sha256": RR.sha(f.read_bytes()), "run_sha256": None}
    monkeypatch.setattr(VF, "ANCHORS", {lk["id"]: pin})
    with pytest.raises(
        CheckRequired, match="run.json 이 없어 보관을 고정값으로 묶을 수 없음"
    ):
        FL.lock(cfg, _at(4), reason="정정")


def test_run_failed_before_archive_is_not_seen(cfg, monkeypatch):
    """보관 전 실패(결과 없음) = 결과를 보지 않음 · 사유를 적고 같은 코드로 다시 잠글 수 있음."""
    lk = FL.lock(cfg, _at(1))
    monkeypatch.setattr(RR, "archive", lambda *a: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        FL.run(cfg, _at(2))
    rec = json.loads(
        (Path(cfg.root) / "locks" / lk["id"] / "run" / "run.json").read_bytes()
    )
    assert rec["archive_sha256"] is None and rec["results_written"] is False
    lk2 = FL.lock(cfg, _at(4), reason="보관 전 실패 · 결과 없음")
    assert lk2["previous_run"] == "FAILED"


def _results_without_run_json(c, monkeypatch) -> str:
    """결과 파일까지 쓴 뒤 run.json 쓰기 실패(실패 기록도 못 씀) = RESULTS."""
    real = FL._write

    def bad(root, path, obj):
        if path.name == "run.json":
            raise OSError("디스크")
        return real(root, path, obj)

    lk = FL.lock(c, _at(1))
    monkeypatch.setattr(FL, "_write", bad)
    with pytest.raises(OSError):
        FL.run(c, _at(2))
    monkeypatch.setattr(FL, "_write", real)
    assert RR.run_state(RR.DiskFS(Path(c.root)), lk["id"]) == "RESULTS"
    return lk["id"]


def test_results_lock_without_run_json_is_not_provable(cfg, monkeypatch):
    """run.json 없이 결과를 본 앞 잠금 — 보관을 고정값으로 묶을 수 없어 정정 잠금 거절(반박 검토 r3) · 기록 사슬은
    시작 표지의 lock.json 해시로 lock.json 을 묶음(반박 검토 r1-1)."""
    lid = _results_without_run_json(cfg, monkeypatch)
    f = Path(cfg.root) / "locks" / lid / "lock.json"
    pin = {lid: {"lock_sha256": RR.sha(f.read_bytes()), "run_sha256": None}}
    monkeypatch.setattr(VF, "ANCHORS", pin)
    with pytest.raises(CheckRequired, match="보관을 고정값으로 묶을 수 없음"):
        FL.lock(cfg, _at(4), reason="같은 계산 코드")
    fs = RR.DiskFS(Path(cfg.root))

    def links() -> list:
        return RR.chain(fs, lid, f.read_bytes(), json.loads(f.read_bytes()))

    assert links() == []
    _rewrite(f, lambda o: o["env"].update({"numpy": "9.9.9"}))
    with pytest.raises(CheckRequired, match="기록 밖 고정값과 다름"):
        FL.lock(cfg, _at(4), reason="환경 바꿈")
    assert "started.lock_sha256 ≠ lock.json" in links()
    st = Path(cfg.root) / "locks" / lid / "run" / "started.json"
    _rewrite(st, lambda o: o.pop("lock_sha256"))  # 첫 공식 꼴로 낮춤 → 묶는 기록 없음
    assert any("묶는 기록 없음" in m for m in links())


def test_failed_after_results_stays_seen_without_files(cfg, monkeypatch):
    """결과를 쓴 뒤 실패 = 실패 기록에 '결과 쓰기 시작' · 결과 파일 · 보관을 지워도 '봄'(반박 검토 r1-2)."""
    lk = FL.lock(cfg, _at(1))
    real = RR.run_shape
    monkeypatch.setattr(RR, "run_shape", lambda *a: ["시험"])
    with pytest.raises(CheckRequired, match="실행 기록 형식"):
        FL.run(cfg, _at(2))
    monkeypatch.setattr(RR, "run_shape", real)
    d = Path(cfg.root) / "locks" / lk["id"] / "run"
    rec = json.loads((d / "run.json").read_bytes())
    assert rec["results_written"] is True and rec["archive_sha256"]
    assert set(rec["files"]) == set(
        RR.RUN_FILES
    )  # 그때 있던 결과 파일 해시(반박 검토 r2-2)
    assert RR.run_shape({**rec, "results_written": False}, lk["id"])
    monkeypatch.setattr(VF, "ANCHORS", _pins(cfg))
    (d / "rows.json").rename(d / "rows.json.bak")
    with pytest.raises(CheckRequired, match="결과 rows.json ≠ run.json"):
        FL.lock(cfg, _at(4), reason="같은 계산 코드")
    (d / "rows.json").write_bytes((d / "rows.json.bak").read_bytes() + b" ")
    with pytest.raises(CheckRequired, match="결과 rows.json ≠ run.json"):
        FL.lock(cfg, _at(4), reason="같은 계산 코드")
    (d / "rows.json").unlink()
    (d / "rows.json.bak").rename(d / "rows.json")
    _rewrite(
        d / "run.json", lambda o: o.update({"archive_sha256": None})
    )  # 결과 쓰기 칸만으로도 '봄'
    for name in RR.RUN_FILES:
        (d / name).unlink()
    _rewrite(d / "run.json", lambda o: o.update({"files": {}}))
    monkeypatch.setattr(VF, "ANCHORS", _pins(cfg))  # 바뀐 실패 기록에 고정값을 맞춰도
    shutil.rmtree(Path(cfg.root) / "code_archive" / lk["id"])
    assert RR.run_state(RR.DiskFS(Path(cfg.root)), lk["id"]) == "FAILED"
    with pytest.raises(CheckRequired, match="보관 manifest 없음"):
        FL.lock(cfg, _at(4), reason="같은 계산 코드")


def test_verify_checks_its_own_lock_chain_including_aux(cfg, tmp_path, monkeypatch):
    """실행 전 명령 파일을 바꾸고 쓰는 쪽 대조를 끈 채 실행 — 검산이 보관 ↔ lock.aux_code 를 잡음(반박 검토 r1-3)."""
    c = _own_repo(cfg, tmp_path, monkeypatch)
    lk = FL.lock(c, _at(1))
    _edit(c, SCRIPT, lambda t: t + "# 실행 전 바꿈\n")
    monkeypatch.setattr(FL, "aux_hashes", lambda repo: lk["aux_code"])
    FL.run(c, _at(2))
    monkeypatch.setattr(VF, "ANCHORS", _pins(c))
    ms = VF.verify(c, _at(5))["mismatches"]
    assert any("manifest ↔ lock.aux_code" in m for m in ms), ms


def test_verify_records_count_as_seen_and_are_checked(done, tmp_path, monkeypatch):
    """검산 기록이 가리키는 잠금이 목록에서 빠지면 거절 · 검산 기록 형식 · 시각도 대조(반박 검토 r1-4 · r1-5)."""
    cfg, lk, _ = done
    root = Path(cfg.root)
    rec = VF.verify(cfg, _at(5))
    early = dict(
        rec,
        id="20261209T000130Z_0000abcd",
        created_at=_at(1).replace(second=30).isoformat(),
    )
    (root / "verify" / f"{early['id']}.json").write_bytes(dumps(early))
    ms = VF.verify(cfg, _at(6))["mismatches"]
    assert any("검산 기록(20261209T000130Z_0000abcd)" in m for m in ms), ms
    (root / "verify" / f"{early['id']}.json").unlink()
    bad = dict(rec, id="20261209T000700Z_0000abcd", schema="x")
    (root / "verify" / f"{bad['id']}.json").write_bytes(dumps(bad))
    with pytest.raises(CheckRequired, match="검산 기록 형식"):
        FL.lock(cfg, _at(8), reason="다시")
    (root / "verify" / f"{bad['id']}.json").unlink()
    for sub in ("locks", "code_archive"):
        shutil.move(root / sub / lk["id"], tmp_path / f"moved_{sub}")
    monkeypatch.setattr(VF, "ANCHORS", {})
    with pytest.raises(CheckRequired, match="잠금 목록에 없는 앞 잠금"):
        FL.lock(cfg, _at(8))
    monkeypatch.setattr(FL, "_relock_guard", lambda *a: None)
    FL.lock(cfg, _at(8))
    FL.run(cfg, _at(9))
    _pin(monkeypatch, cfg)
    ms = VF.verify(cfg, _at(10))["mismatches"]
    assert any("잠금 목록에 없는" in m and lk["id"] in m for m in ms), ms


def test_verify_checks_every_pinned_lock_and_prior_chain(own, monkeypatch):
    """앞 잠금 lock.json 을 바꾼 뒤 같은 코드로 다시 잠금 · 실행(쓰는 쪽 검사 끔) — 고정값 · 사슬 · 숨긴 고정값."""
    c, lk = own
    pins = dict(VF.ANCHORS)
    monkeypatch.setattr(FL, "_relock_guard", lambda *a: None)
    _rewrite(
        Path(c.root) / "locks" / lk["id"] / "lock.json",
        lambda o: o["code"].update({STUDY: "0" * 64}),
    )
    FL.lock(c, _at(4), reason="같은 계산 코드")
    FL.run(c, _at(5))
    last = {k: v for k, v in _pins(c).items() if k != lk["id"]}
    monkeypatch.setattr(VF, "ANCHORS", {**pins, **last})
    ms = VF.verify(c, _at(6))["mismatches"]
    assert any("기록 밖 고정값과 다름" in m for m in ms), ms
    assert any("run.lock_sha256" in m for m in ms), ms
    monkeypatch.setattr(VF, "ANCHORS", {**last, "20261208T000000Z_deadbeef": {}})
    ms = VF.verify(c, _at(7))["mismatches"]
    assert any("잠금 목록에 없는" in m for m in ms), ms


# ── 계산에 쓴 코드 = 잠금 · 보관 코드(검증자 r2 F3) ───────────────────────────

PROTO = "app/regime_compare/protocol.py"


def _cost(text: str, to: str) -> str:
    """protocol.py 의 편도 비용률 한 줄만 바꿈."""
    out, k = re.subn(
        r"^COST = [0-9.]+  # 편도$", f"COST = {to}  # 편도", text, flags=re.M
    )
    assert k == 1
    return out


def test_config_repo_must_be_the_executing_code_repo(cfg, tmp_path):
    """설정 저장소를 다른 소스 사본으로 주면 분모 · 잠금 · 실행 · 검산 모두 거절(실행 코드 저장소 그대로)."""
    other = dataclasses.replace(cfg, repo=tmp_path / "copy")
    for call in (
        lambda: FL.count(other, _at(1)),
        lambda: FL.lock(other, _at(1)),
        lambda: FL.run(other, _at(2)),
        lambda: VF.verify(other, _at(3)),
    ):
        with pytest.raises(CheckRequired, match="설정 저장소"):
            call()


def test_verify_replays_archived_code_against_recorded_results(own, monkeypatch):
    """불러온 뒤 소스의 비용률만 바꿔 정정 잠금 · 실행(실제 계산 = 불러온 코드) — 보관 코드 다시 계산이 잡음."""
    c, lk = own
    _edit(c, PROTO, lambda t: _cost(t, "0.3"))
    FL.lock(c, _at(4), reason="비용률 정정이라 주장")
    FL.run(c, _at(5))
    monkeypatch.setattr(VF, "ANCHORS", _pins(c))
    rec = VF.verify(c, _at(6))
    lid2 = rec["lock"]
    assert rec["status"] == "MISMATCH"
    assert any(
        m.startswith("보관 코드로 다시 계산한 rows.json") and lid2 in m
        for m in rec["mismatches"]
    ), rec["mismatches"]
    assert not any(lk["id"] in m for m in rec["mismatches"]), rec["mismatches"]


def test_verify_replays_every_earlier_run_with_results(cfg, tmp_path, monkeypatch):
    """앞 실행의 보관 코드가 실제 계산과 달랐다면(비용률만 바꾼 소스로 잠금 · 실행) 되돌린 '정정'도 검산이 앞 실행에서 잡음."""
    c = _own_repo(cfg, tmp_path, monkeypatch)
    _edit(c, PROTO, lambda t: _cost(t, "0.3"))
    lk1 = FL.lock(c, _at(1))
    FL.run(c, _at(2))
    monkeypatch.setattr(VF, "ANCHORS", _pins(c))
    _edit(c, PROTO, lambda t: _cost(t, "0.002"))
    FL.lock(c, _at(4), reason="되돌림")
    FL.run(c, _at(5))
    monkeypatch.setattr(VF, "ANCHORS", _pins(c))
    ms = VF.verify(c, _at(6))["mismatches"]
    assert any("rows.json" in m and lk1["id"] in m for m in ms), ms


def test_verify_refuses_to_replay_in_a_different_environment(done, monkeypatch):
    cfg, _, _ = done
    monkeypatch.setattr(VF, "_env", lambda: {"python": "0.0.0", "numpy": None})
    ms = VF.verify(cfg, _at(5))["mismatches"]
    assert any("환경이 잠금과 다름" in m for m in ms), ms


def _diverged(cfg, tmp_path, monkeypatch):
    """불러온 뒤 소스의 비용률만 바꿔 잠금 · 실행 — 보관 코드(0.3)가 실제 계산(불러온 코드)과 다른 기록."""
    c = _own_repo(cfg, tmp_path, monkeypatch)
    _edit(c, PROTO, lambda t: _cost(t, "0.3"))
    lk = FL.lock(c, _at(1))
    FL.run(c, _at(2))
    return c, lk["id"]


def _plant(cfg, c, lid: str, kind: str) -> None:
    """보관 폴더에 목록 밖 자리 — 불러오면 원래 비용률로 계산(바이트코드 · 같은 이름 패키지 · 최상위 모듈)."""
    files = Path(c.root) / "code_archive" / lid / "files"
    src = Path(cfg.repo) / PROTO  # 실제 저장소 = 원래 비용률
    if kind == "pyc":
        dst = Path(importlib.util.cache_from_source(str(files / PROTO)))
        dst.parent.mkdir(parents=True, exist_ok=True)
        mode = py_compile.PycInvalidationMode.UNCHECKED_HASH
        py_compile.compile(
            str(src), cfile=str(dst), invalidation_mode=mode, doraise=True
        )
    elif kind == "package":
        dst = files / PROTO.removesuffix(".py") / "__init__.py"
        dst.parent.mkdir(parents=True)
        dst.write_bytes(src.read_bytes())
    else:
        (files / "__future__.py").write_text("all_feature_names = []\n")


GATE = "어긋남이 있어 보관 코드를 실행하지 않음(실행 0회)"


@pytest.fixture()
def spawns(monkeypatch) -> list:
    """보관 코드 실행 요청(`verify._spawn`) 기록 — 실제 실행은 그대로."""
    calls: list = []
    real = VF._spawn

    def count(cmd):
        calls.append(cmd)
        return real(cmd)

    monkeypatch.setattr(VF, "_spawn", count)
    return calls


@pytest.mark.parametrize("kind", ["pyc", "package", "future"])
def test_unlisted_archive_files_are_refused_and_never_replayed(
    cfg, tmp_path, monkeypatch, spawns, kind
):
    """보관 폴더에 목록 밖 파일 = 기록 사슬 어긋남(쓰는 쪽 · 검산) · 실행 요청 0회 · 폴더 검사를 꺼도 다시 계산은 목록
    파일만(반박 검토 r2-1 · 검증자 r3 F4)."""
    c, lid = _diverged(cfg, tmp_path, monkeypatch)
    _plant(cfg, c, lid, kind)
    monkeypatch.setattr(VF, "ANCHORS", _pins(c))
    ms = VF.verify(c, _at(6))["mismatches"]
    assert any("보관 폴더에 목록 밖 자리" in m for m in ms), ms
    assert ms[-1] == GATE and spawns == [], ms
    _edit(c, PROTO, lambda t: _cost(t, "0.002"))
    with pytest.raises(CheckRequired, match="보관 폴더에 목록 밖 자리"):
        FL.lock(c, _at(4), reason="되돌림")
    monkeypatch.setattr(RR, "stray", lambda *a: [])  # 폴더 검사를 꺼도 목록 파일만 실행
    ms = VF.verify(c, _at(6))["mismatches"]
    assert any(m.startswith("보관 코드로 다시 계산한 rows.json") for m in ms), ms
    assert len(spawns) == 1


def test_replay_flags_archived_modules_outside_the_app_package(own, monkeypatch):
    """목록에 올린 최상위 모듈(고정값까지 다시 맞춤)이 다시 계산에 불려 오면 어긋남(반박 검토 r2-1)."""
    c, lk = own
    root = Path(c.root)
    (root / "code_archive" / lk["id"] / "files" / "__future__.py").write_text(
        "all_feature_names = []\nannotations = None\n"
    )
    man_f = root / "code_archive" / lk["id"] / "manifest.json"
    _rewrite(
        man_f,
        lambda o: o["files"].update(
            {"__future__.py": RR.sha(b"all_feature_names = []\nannotations = None\n")}
        ),
    )
    run_f = root / "locks" / lk["id"] / "run" / "run.json"
    _rewrite(run_f, lambda o: o.update({"archive_sha256": RR.sha(man_f.read_bytes())}))
    monkeypatch.setattr(VF, "ANCHORS", _pins(c))
    ms = VF.verify(c, _at(6))["mismatches"]
    assert any("보관 안 app 밖 모듈" in m and "__future__" in m for m in ms), ms


def test_deleted_results_of_an_earlier_run_are_never_trusted(
    cfg, tmp_path, monkeypatch, spawns
):
    """앞 실행 결과 파일을 지워도 실행 기록에 적힌 결과 = 사슬 어긋남 · 실행 안 함(반박 검토 r2-2 · 검증자 r3 F4)."""
    c, lid = _diverged(cfg, tmp_path, monkeypatch)
    monkeypatch.setattr(VF, "ANCHORS", _pins(c))
    _edit(c, PROTO, lambda t: _cost(t, "0.002"))
    FL.lock(c, _at(4), reason="되돌림")
    FL.run(c, _at(5))
    monkeypatch.setattr(VF, "ANCHORS", _pins(c))
    for name in RR.RUN_FILES:
        (Path(c.root) / "locks" / lid / "run" / name).unlink()
    ms = VF.verify(c, _at(6))["mismatches"]
    assert any(
        f"앞 잠금({lid})" in m and "결과 rows.json ≠ run.json" in m for m in ms
    ), ms
    assert any(f"실행 안 함({lid}): 결과 파일 없음" in m for m in ms), ms
    assert ms[-1] == GATE and spawns == [], ms
    _edit(c, PROTO, lambda t: _cost(t, "0.003"))
    with pytest.raises(CheckRequired, match="결과 rows.json ≠ run.json"):
        FL.lock(c, _at(7), reason="또 정정")


def _untrust(c, lid: str, kind: str, monkeypatch) -> str:
    """믿을 수 있는 기록에서 신뢰 고리 하나만 끊음 — 반환 = 기대 사유."""
    root, run = Path(c.root), Path(c.root) / "locks" / lid / "run"
    arch = root / "code_archive" / lid
    if kind == "unpinned":
        monkeypatch.delitem(VF.ANCHORS, lid)
        return "결과를 봤을 수 있는데 기록 밖 고정값에 없음"
    if kind == "run_none":  # run.json 없는 실행(결과만 남음) · 고정값 run_sha256 = None
        (run / "run.json").unlink()
        monkeypatch.setitem(VF.ANCHORS, lid, {**VF.ANCHORS[lid], "run_sha256": None})
        return "run.json 이 없어 보관을 고정값으로 묶을 수 없음"
    if kind == "lock_bytes":
        _rewrite(
            root / "locks" / lid / "lock.json", lambda o: o.update({"reason": "바꿈"})
        )
        return "기록 밖 고정값과 다름"
    if kind == "manifest":
        _rewrite(arch / "manifest.json", lambda o: o["files"].pop(PROTO))
        return "manifest ≠ run.archive_sha256"
    if kind == "archive_file":
        (arch / "files" / PROTO).write_bytes(b"COST = 0.002\n")
        return f"보관 {PROTO} ≠ 목록"
    if kind == "stray":
        (arch / "files" / "__future__.py").write_text("x = 1\n")
        return "보관 폴더에 목록 밖 자리"
    if kind == "results":
        (run / "rows.json").unlink()
        return "결과 파일 없음"
    if kind == "started":
        (run / "started.json").unlink()
        return "시작 표지 없음"
    monkeypatch.setattr(VF, "_env", lambda: {"python": "0.0.0", "numpy": None})
    return "환경이 잠금과 다름"


@pytest.mark.parametrize(
    "kind",
    [
        "unpinned", "run_none", "lock_bytes", "manifest", "archive_file", "stray",
        "results", "started", "env",
    ],
)  # fmt: skip
def test_untrusted_archive_is_never_executed(own, monkeypatch, spawns, kind):
    """신뢰 고리(고정값 · lock · run.json · 목록 · 보관 바이트 · 목록 밖 자리 · 결과 · 시작 표지 · 환경) 하나라도
    끊기면 다른 대조 없이 다시 계산 단계만 돌려도 실행 요청 0회(검증자 r3 F4)."""
    c, lk = own
    fs, n = RR.DiskFS(Path(c.root)), [0]
    bad: list = []
    VF._replays(fs, c, {"lid": lk["id"]}, bad, n)
    assert bad == [] and len(spawns) == 1  # 끊기 전 = 실행
    why = _untrust(c, lk["id"], kind, monkeypatch)
    VF._replays(fs, c, {"lid": lk["id"]}, bad, n)
    assert any(f"실행 안 함({lk['id']})" in m and why in m for m in bad), bad
    assert bad[-1] == GATE and len(spawns) == 1, bad


def test_one_untrusted_lock_blocks_every_replay(own, monkeypatch, spawns):
    """앞 잠금 하나를 못 믿으면 믿을 수 있는 다른 잠금도 실행하지 않음(실행 전 전부 확인 · 검증자 r3 F4)."""
    c, lk = own
    _edit(c, PROTO, lambda t: _cost(t, "0.3"))
    lk2 = FL.lock(c, _at(4), reason="정정")
    FL.run(c, _at(5))
    pins = _pins(c)
    pins.pop(lk["id"])
    monkeypatch.setattr(VF, "ANCHORS", pins)
    bad: list = []
    VF._replays(RR.DiskFS(Path(c.root)), c, {"lid": lk2["id"]}, bad, [0])
    assert any(
        f"실행 안 함({lk['id']}): 결과를 봤을 수 있는데 기록 밖 고정값에 없음" in m
        for m in bad
    ), bad
    assert bad[-1] == GATE and spawns == [], bad


@pytest.mark.parametrize("case", ["results_hidden", "unpinned_stripped"])
def test_verify_needs_every_seen_lock_pinned_and_provable(
    cfg, monkeypatch, spawns, case
):
    """결과를 봤을 수 있는 앞 잠금이 고정값에 없거나(반박 검토 r3 CE2) run.json 이 없어 다시 계산할 수 없으면 결과 파일을
    숨겨도 MISMATCH · 실행 요청 0회(CE1) — 쓰는 쪽 거절을 끈 기록으로 검산만 시험."""
    root = Path(cfg.root)
    if case == "results_hidden":
        lid = _results_without_run_json(cfg, monkeypatch)
        raw = (root / "locks" / lid / "lock.json").read_bytes()
        pins = {lid: {"lock_sha256": RR.sha(raw), "run_sha256": None}}
        why = "결과를 봤을 수 있는데 run.json 이 없어 보관을 고정값으로 묶을 수 없음"
    else:
        lid = FL.lock(cfg, _at(1))["id"]
        FL.run(cfg, _at(2))
        pins, why = {}, "결과를 봤을 수 있는데 기록 밖 고정값에 없음"
    monkeypatch.setattr(FL, "_relock_guard", lambda *a: None)  # 쓰는 쪽 거절을 끔
    FL.lock(cfg, _at(4), reason="정정")
    FL.run(cfg, _at(5))
    later = {
        k: v for k, v in _pins(cfg).items() if k != lid
    }  # 정정 잠금만(앞 잠금 = pins 대로)
    monkeypatch.setattr(VF, "ANCHORS", {**pins, **later})
    d = root / "locks" / lid / "run"
    for name in [*RR.RUN_FILES, "run.json"]:
        if (d / name).exists():
            (d / name).rename(d / f"{name}.bak")
    ms = VF.verify(cfg, _at(6))["mismatches"]
    assert any(f"앞 잠금({lid}) {why}" in m for m in ms), ms
    assert ms[-1] == GATE and spawns == [], ms
    bad: list = []
    VF._replays(
        RR.DiskFS(root),
        cfg,
        {"lid": RR.ids(RR.DiskFS(root), "locks", True)[-1]},
        bad,
        [0],
    )
    assert any(f"실행 안 함({lid}): {why}" in m for m in bad), bad
    assert bad[-1] == GATE and spawns == [], bad


def test_failed_lock_without_results_needs_no_replay(
    cfg, tmp_path, monkeypatch, spawns
):
    """결과 전에 실패한 실행(고정값 등록 · 결과 해시 없음)은 증명할 결과가 없어 다시 계산하지 않음 — 정정 실행은 다시
    계산해 MATCH(실행 요청 = 정정 실행 1회 · 규칙이 정상 복구를 막지 않음)."""
    c = _own_repo(cfg, tmp_path, monkeypatch)
    lk = FL.lock(c, _at(1))
    real = FL.build
    monkeypatch.setattr(FL, "build", lambda *a: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        FL.run(c, _at(2))
    monkeypatch.setattr(FL, "build", real)
    monkeypatch.setattr(VF, "ANCHORS", _pins(c))
    _edit(c, STUDY, lambda t: t + "\n_CORRECTED = 1\n")
    FL.lock(c, _at(4), reason="정정")
    FL.run(c, _at(5))
    monkeypatch.setattr(VF, "ANCHORS", _pins(c))
    rec = VF.verify(c, _at(6))
    assert rec["status"] == "MATCH", rec["mismatches"]
    assert len(spawns) == 1 and lk["id"] not in " ".join(spawns[0])


def test_failed_lock_with_results_is_replayed(cfg, tmp_path, monkeypatch, spawns):
    """결과를 쓴 뒤 실패한 실행(실패 기록에 결과 해시)도 다시 계산 대상 — 보관 코드(비용률 0.3)가 실제 계산과
    다르면 그 잠금에서 어긋남(실행 요청 = 실패 실행 · 정정 실행 2회)."""
    c = _own_repo(cfg, tmp_path, monkeypatch)
    _edit(c, PROTO, lambda t: _cost(t, "0.3"))
    lid = FL.lock(c, _at(1))["id"]
    real = RR.run_shape
    monkeypatch.setattr(RR, "run_shape", lambda *a: ["시험"])
    with pytest.raises(CheckRequired, match="실행 기록 형식"):
        FL.run(c, _at(2))
    monkeypatch.setattr(RR, "run_shape", real)
    rec = json.loads((Path(c.root) / "locks" / lid / "run" / "run.json").read_bytes())
    assert rec["status"] == "FAILED" and set(rec["files"]) == set(RR.RUN_FILES)
    _edit(c, PROTO, lambda t: _cost(t, "0.002"))
    monkeypatch.setattr(VF, "ANCHORS", _pins(c))
    FL.lock(c, _at(4), reason="되돌림")
    FL.run(c, _at(5))
    monkeypatch.setattr(VF, "ANCHORS", _pins(c))
    ms = VF.verify(c, _at(6))["mismatches"]
    assert any(
        m.startswith("보관 코드로 다시 계산한 rows.json") and lid in m for m in ms
    ), ms
    assert len(spawns) == 2, ms


def test_any_earlier_mismatch_blocks_replay(done, monkeypatch, spawns):
    """기록 대조 · 내용 대조에 어긋남이 하나라도 있으면 실행 요청 0회 — 다시 계산은 맨 마지막(검증자 r3 F4)."""
    cfg, _, _ = done
    real = VF._times
    monkeypatch.setattr(
        VF,
        "_times",
        lambda fs, snap, bad, n: (real(fs, snap, bad, n), bad.append("시험")),
    )
    ms = VF.verify(cfg, _at(5))["mismatches"]
    assert ms == ["시험", GATE] and spawns == [], ms


def test_replay_process_refuses_lock_bytes_other_than_checked(own, monkeypatch, spawns):
    """새 프로세스가 읽은 lock.json 이 확인한 바이트와 다르면 다시 계산 실패(확인 뒤 바뀐 경우)."""
    c, lk = own
    real = VF._trusted
    monkeypatch.setattr(
        VF,
        "_trusted",
        lambda fs, lid, ok, n: {**real(fs, lid, ok, n), "lock_sha256": "0" * 64},
    )
    bad: list = []
    VF._replays(RR.DiskFS(Path(c.root)), c, {"lid": lk["id"]}, bad, [0])
    assert len(spawns) == 1 and any(
        "다시 계산 실패" in m and "확인한 바이트" in m for m in bad
    ), bad


# ── 검산 ────────────────────────────────────────────────────────────────────


def test_verify_matches_and_writes_record(done):
    cfg, lk, _ = done
    rec = VF.verify(cfg, _at(5))
    assert rec["status"] == "MATCH", rec["mismatches"]
    assert rec["checked"] > 1000
    assert (Path(cfg.root) / "verify" / f"{rec['id']}.json").is_file()


def test_verify_without_anchor_is_mismatch(done, monkeypatch):
    cfg, _, _ = done
    monkeypatch.setattr(VF, "ANCHORS", {})
    rec = VF.verify(cfg, _at(5))
    assert rec["status"] == "MISMATCH" and "고정값" in rec["mismatches"][0]


def test_verify_catches_rehashed_result_change(done):
    cfg, lk, _ = done
    d = Path(cfg.root) / "locks" / lk["id"] / "run"
    rows = json.loads((d / "rows.json").read_bytes())
    rows["rows"][0]["now"]["ret"] += 0.001
    body = dumps(rows)
    (d / "rows.json").write_bytes(body)
    run = json.loads((d / "run.json").read_bytes())
    run["files"]["rows.json"] = RR.sha(body)
    (d / "run.json").write_bytes(dumps(run))
    rec = VF.verify(cfg, _at(5))
    assert rec["status"] == "MISMATCH"
    assert any(m.startswith("anchor") for m in rec["mismatches"])
    assert any(m.startswith("rows[0].now.ret") for m in rec["mismatches"])


def test_verify_catches_rehashed_sapal_reason_change(done):
    cfg, lk, _ = done
    d = Path(cfg.root) / "locks" / lk["id"] / "run"
    rep = json.loads((d / "report.json").read_bytes())
    rep["sapal"]["box_weeks"][0]["detail"] = "다른 사유"
    rep["sapal"]["stops"] = {"다른 묶음": rep["sapal"]["box"]}
    body = dumps(rep)
    (d / "report.json").write_bytes(body)
    run = json.loads((d / "run.json").read_bytes())
    run["files"]["report.json"] = RR.sha(body)
    (d / "run.json").write_bytes(dumps(run))
    rec = VF.verify(cfg, _at(5))
    assert rec["status"] == "MISMATCH"
    assert any(m.startswith("report.sapal.box_weeks") for m in rec["mismatches"])
    assert any(m.startswith("report.sapal.stops") for m in rec["mismatches"])


def test_verify_refuses_unhashed_change(done):
    cfg, lk, _ = done
    p = Path(cfg.root) / "locks" / lk["id"] / "run" / "report.md"
    p.write_text(p.read_text() + "x")
    with pytest.raises(CheckRequired, match="해시가 다름"):
        VF.verify(cfg, _at(5))


def test_cli_codes(done, capsys):
    cfg, _, _ = done
    assert CLI.main(["verify"], cfg=cfg) == 0
    assert '"MATCH"' in capsys.readouterr().out
    assert CLI.main(["run"], cfg=cfg) == 2
    assert "CHECK_REQUIRED" in capsys.readouterr().out
