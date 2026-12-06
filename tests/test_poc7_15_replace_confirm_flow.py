"""POC7-15 기록 흐름 · 잠금 가드 · 독립 검산 · AC1 대조 시험 — 합성 봉인 DB(tmp) 만.

라이브 DB · 실제 연구 폴더(state/ml/research/poc7_15) · 봉인 DB · POC7-05 기록을 열지 않는다.
"""

from __future__ import annotations

import dataclasses
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.ml_evidence import store
from app.replace_confirm import crosscheck as CC
from app.replace_confirm import flow as FL
from app.replace_confirm import protocol as P
from app.replace_confirm import study as ST
from app.replace_confirm import verify as VF
from tests import _krx_fixture as KF

REPO = Path(__file__).resolve().parents[1]
T0 = datetime(2026, 12, 6, tzinfo=timezone.utc)
KEYS = ("scheduled", "common", "change", "change_by_sub")


def iso(d: str) -> str:
    return f"{d[:4]}-{d[4:6]}-{d[6:]}"


def at(sec: int) -> datetime:
    return T0 + timedelta(seconds=sec)


def _walk(n, seed, drift):
    out, v, r = [], 100.0, seed
    for _ in range(n):
        r = (r * 1103515245 + 12345) % (2**31)
        v = round(v * (1 + drift + ((r % 2001) - 1000) / 40000.0), 2)
        out.append(v)
    return out


def sealed_cfg(tmp: Path, **kw) -> P.Config:
    """합성 봉인 DB(150 거래일) — 분기를 고루 지나게 만든다.

    069500  70번째 날 등락률 어긋남 → 새 가격 구간(그 주 평가 SEG_BREAK · 뒤 1개월 창 A_MISSING)
    111110  25번째 날 상장 · 100 · 101번째 날 행 없음(평가일 행 없음 · 5거래일 전 행 없음)
    222220 · 444440  이름 제외(레버리지 · 소문자 2x) · 가장 크게 오름
    666660  25번째 날 상장 · A 와 같은 종가(1개월 동률)
    333330  30번째 날 상장 · 40번째 행 거래량 0
    """
    tmp.mkdir(parents=True, exist_ok=True)
    dates = KF.trading_dates(150)
    n = len(dates)
    a = _walk(n, 1, 0.0)
    a_rows = KF.series_rows("069500", dates, a, name="KODEX 200")
    brk = a_rows[dates[70]]
    brk["FLUC_RT"] = f"{float(brk['FLUC_RT']) + 3.0:.2f}"
    late, late2 = dates[25:], dates[30:]
    gap = {dates[100], dates[101]}
    bx = [(d, c) for d, c in zip(late, _walk(len(late), 2, 0.004)) if d not in gap]
    maps = [
        a_rows,
        KF.series_rows("111110", [d for d, _ in bx], [c for _, c in bx]),
        KF.series_rows("222220", dates, _walk(n, 3, 0.01), name="TEST 레버리지"),
        KF.series_rows("444440", dates, _walk(n, 5, 0.012), name="TEST 나스닥 2x"),
        KF.series_rows("666660", late, a[25:]),
        KF.series_rows(
            "333330",
            late2,
            _walk(len(late2), 4, 0.005),
            volumes=[0 if k == 40 else 1000 for k in range(len(late2))],
        ),
    ]
    db = tmp / "sealed.sqlite"
    content = KF.build_sealed_db(db, KF.rows_by_date(*maps))
    ax = [iso(d) for d in dates]
    kw.setdefault("decided", None)
    kw.setdefault("expected", None)  # 실제 분모(protocol.EXPECTED)가 아닌 합성 자료
    kw.setdefault(
        "spans",
        {
            P.OFFICIAL: ("2014-03-06", ax[-1]),
            P.REFERENCE: ("2014-01-01", "2014-03-05"),
        },
    )
    kw.setdefault(
        "subs",
        (
            ("2014-03-06", "2014-04-15"),
            ("2014-04-16", "2014-05-31"),
            ("2014-06-01", ax[-1]),
        ),
    )
    return P.Config(db=db, file_sha=None, content_sha=content, root=tmp / "root", **kw)


def tie_cfg(tmp: Path, **kw) -> P.Config:
    """정확한 동률 합성 봉인 DB(80 거래일) — 종가가 같으면 연결 수익 0 이 정확히 0.0.

    069500  늘 100(1개월 · 5거래일 수익 0.0)
    777770  40번째 날까지 100(1개월 동률 0.0 = 0.0) → 41 ~ 50번째 날 +1 씩 → 뒤로 110(5거래일 0.0)
    888880  매일 0.1 씩 내림
    """
    tmp.mkdir(parents=True, exist_ok=True)
    dates = KF.trading_dates(80)
    n = len(dates)
    tw = [100.0 + max(0, min(t, 50) - 40) for t in range(n)]
    maps = [
        KF.series_rows("069500", dates, [100.0] * n, name="KODEX 200"),
        KF.series_rows("777770", dates, tw),
        KF.series_rows("888880", dates, [100.0 - 0.1 * t for t in range(n)]),
    ]
    db = tmp / "sealed.sqlite"
    content = KF.build_sealed_db(db, KF.rows_by_date(*maps))
    ax = [iso(d) for d in dates]
    kw.setdefault("decided", None)
    kw.setdefault("expected", None)  # 실제 분모(protocol.EXPECTED)가 아닌 합성 자료
    return P.Config(
        db=db,
        file_sha=None,
        content_sha=content,
        root=tmp / "root",
        spans={
            P.OFFICIAL: ("2014-02-01", ax[-1]),
            P.REFERENCE: ("2014-01-01", "2014-01-31"),
        },
        subs=(
            ("2014-02-01", "2014-02-28"),
            ("2014-03-01", "2014-03-31"),
            ("2014-04-01", ax[-1]),
        ),
        **kw,
    )


def ready(tmp: Path, build=sealed_cfg, **kw) -> P.Config:
    """count → 기대값 고정 → 잠금 → 실행 1회."""
    cnt = FL.count(build(tmp / "count", **kw), T0)["counts"]
    cfg = build(tmp / "main", expected=cnt, **kw)
    FL.lock(cfg, at(1))
    FL.run(cfg, at(2))
    return cfg


def pin(cfg: P.Config) -> dict:
    """기록 밖 고정값(verify.ANCHORS 한 줄) — 실행 직후 잠금 · 실행 기록 해시."""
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


def rewrite(path: Path, body: bytes) -> str:
    os.unlink(path)
    path.write_bytes(body)
    return store.sha256_bytes(body)


def repo_copy(tmp: Path) -> Path:
    dst = tmp / "repo"
    for rel in sorted(set(P.CODE_FILES) | set(P.ARCHIVE_EXTRA)):
        (dst / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / rel, dst / rel)
    return dst


def touch_code(repo: Path, rel: str) -> None:
    p = repo / rel
    p.write_bytes(p.read_bytes() + b"\n# test edit\n")


# ── 합성 봉인 DB 가 분기를 고루 지남 · 검산 일치 ─────────────────────────────


def test_rich_sealed_db_covers_branches_and_verify_matches(tmp_path):
    cfg = ready(tmp_path)
    weeks = json.loads((run_dir(cfg) / "weeks.json").read_text("utf-8"))["weeks"]
    status = {w["status"] for w in weeks}
    assert {
        "NO_WINDOW",
        "NO_B",
        "BOUNDARY",
        "SELECTED",
        "A_MISSING",
        "IMMATURE",
    } <= status
    assert "RECENT_MISSING" in status
    rm = [w for w in weeks if w["status"] == "RECENT_MISSING"]
    assert all(w["m_swap"] is False and w["r_swap"] is False for w in rm)
    holds = {v for w in weeks for v in (w.get("avail") or {}).values()} - {"OK"}
    assert {"SEG_BREAK", "NO_ROW_END"} <= holds
    sel = [w for w in weeks if w["status"] == "SELECTED"]
    assert all(w["b"] not in ("222220", "444440", P.A) for w in sel)
    cnt = json.loads((run_dir(cfg) / "report.json").read_text("utf-8"))["counts"]
    o = cnt[P.OFFICIAL]
    assert o["change"] > 0 and o["recent_swaps"] > 0 and o["common"] < o["scheduled"]
    v = VF.verify(cfg, at(3), anchors=pin(cfg))
    assert v["status"] == "MATCH" and v["mismatches"] == [] and v["checked"] > 1000


def test_reference_end_on_eval_day_and_official_end_before_axis(tmp_path):
    """참고 구간 끝 = 평가일이면 포함 · 공식 구간 끝 뒤 평가는 경계 아님(실행 · 검산 둘 다)."""
    subs = (
        ("2014-03-01", "2014-04-15"),
        ("2014-04-16", "2014-05-31"),
        ("2014-06-01", "2014-07-18"),
    )
    spans = {
        P.OFFICIAL: ("2014-03-01", "2014-07-18"),
        P.REFERENCE: ("2014-01-01", "2014-02-28"),
    }
    cfg = ready(tmp_path, spans=spans, subs=subs)
    weeks = json.loads((run_dir(cfg) / "weeks.json").read_text("utf-8"))["weeks"]
    by = {w["signal"]: w for w in weeks}
    assert by["2014-02-21"]["end"] == "2014-02-28"
    assert by["2014-02-21"]["status"] in ST.SCHEDULED
    assert by["2014-02-28"]["status"] == "BOUNDARY"
    assert by["2014-07-18"]["end"] == "2014-07-25"
    assert by["2014-07-18"]["status"] in ST.SCHEDULED
    assert VF.verify(cfg, at(3), anchors=pin(cfg))["status"] == "MATCH"


def test_exact_ties_match_on_both_paths(tmp_path):
    """1개월 차이 0.0 · 5거래일 차이 0.0 = 교체 아님(실행 · 검산이 같은 기록)."""
    cfg = ready(tmp_path, build=tie_cfg)
    weeks = json.loads((run_dir(cfg) / "weeks.json").read_text("utf-8"))["weeks"]
    sel = [w for w in weeks if w["status"] == "SELECTED"]
    tie_1m = [w for w in sel if w["d_1m"] == 0.0]
    tie_5d = [w for w in sel if w["d_1m"] > 0 and w["d_5d"] == 0.0]
    assert tie_1m and all(w["b"] == "777770" and not w["m_swap"] for w in tie_1m)
    assert tie_5d and all(w["m_swap"] and not w["r_swap"] for w in tie_5d)
    assert VF.verify(cfg, at(3), anchors=pin(cfg))["status"] == "MATCH"


def test_lock_needs_expected_and_matching_decided(tmp_path):
    cfg0 = sealed_cfg(tmp_path / "a")
    cnt = FL.count(cfg0, T0)["counts"]
    o = cnt[P.OFFICIAL]
    with pytest.raises(P.CheckRequired, match="기대값이 비어"):
        FL.lock(cfg0, T0)
    with pytest.raises(P.CheckRequired, match="앞 잠금이 없는데 사유"):
        FL.lock(sealed_cfg(tmp_path / "r", expected=cnt), T0, reason="x")
    off = {**o, "change": o["change"] + 1}
    with pytest.raises(P.CheckRequired, match="기대값과 다름"):
        FL.lock(sealed_cfg(tmp_path / "b", expected={**cnt, P.OFFICIAL: off}), T0)
    wrong = {P.OFFICIAL: {**{k: o[k] for k in KEYS}, "scheduled": o["scheduled"] + 1}}
    with pytest.raises(P.CheckRequired, match="판정서 분모와 다름"):
        FL.lock(sealed_cfg(tmp_path / "c", expected=cnt, decided=wrong), T0)
    assert FL.lock_ids(Path(tmp_path / "c" / "root").resolve()) == []
    good = {P.OFFICIAL: {k: o[k] for k in KEYS}}
    cfg = ready(tmp_path / "d", decided=good)
    assert VF.verify(cfg, at(3), anchors=pin(cfg))["status"] == "MATCH"


# ── 실행 가드(잠금과 다르면 실행 폴더를 만들지 않음) ────────────────────────


@pytest.mark.parametrize(
    "what,match",
    [
        ("code", "코드가 잠금과 다름"),
        ("aux", "보관 파일"),
        ("env", "환경이 잠금과 다름"),
        ("recipe", "설정이 잠금과 다름"),
        ("expected", "분모 기대값이 잠금 분모와 다름"),
        ("seal", "봉인 판이 잠금과 다름"),
        ("counts", "분모가 잠금과 다름"),
    ],
)
def test_run_refuses_when_anything_differs_from_lock(
    tmp_path, monkeypatch, what, match
):
    repo = repo_copy(tmp_path)
    cnt = FL.count(sealed_cfg(tmp_path / "n", repo=repo), T0)["counts"]
    cfg = sealed_cfg(tmp_path / "m", expected=cnt, repo=repo)
    FL.lock(cfg, at(1))
    if what == "code":
        touch_code(repo, "app/replace_confirm/study.py")
    elif what == "aux":
        touch_code(repo, "app/replace_confirm/verify.py")
    elif what == "env":
        real = FL.EP.env
        monkeypatch.setattr(FL.EP, "env", lambda: {**real(), "numpy": "0.0.0"})
    elif what == "recipe":
        cfg = dataclasses.replace(
            cfg, subs=cfg.subs[:2] + (("2014-06-02", "2014-08-01"),)
        )
    elif what == "expected":
        off = {**cnt[P.OFFICIAL], "weeks": cnt[P.OFFICIAL]["weeks"] + 1}
        cfg = dataclasses.replace(cfg, expected={**cnt, P.OFFICIAL: off})
    else:
        real_load = FL.load

        def fake(c):
            data, weeks, cn, seal = real_load(c)
            if what == "seal":
                return data, weeks, cn, {**seal, "content_sha256": "0" * 64}
            return (
                data,
                weeks,
                {**cn, P.REFERENCE: {**cn[P.REFERENCE], "weeks": 0}},
                seal,
            )

        monkeypatch.setattr(FL, "load", fake)
    with pytest.raises(P.CheckRequired, match=match):
        FL.run(cfg, at(2))
    root = Path(cfg.root).resolve()
    assert FL.run_state(root, FL.lock_ids(root)[-1]) == "NONE"


def test_lock_file_change_mid_run_fails_then_relock_without_results(
    tmp_path, monkeypatch
):
    cnt = FL.count(sealed_cfg(tmp_path / "n"), T0)["counts"]
    cfg = sealed_cfg(tmp_path / "m", expected=cnt)
    FL.lock(cfg, at(10))
    root = Path(cfg.root).resolve()
    lid = FL.lock_ids(root)[-1]
    real = FL.ST.compute

    def tamper(*a, **k):
        f = root / "locks" / lid / "lock.json"
        rewrite(f, f.read_bytes() + b"\n")  # 바이트만 바뀜(JSON 은 그대로 읽힘)
        return real(*a, **k)

    monkeypatch.setattr(FL.ST, "compute", tamper)
    with pytest.raises(P.CheckRequired, match="잠금 파일이 실행 중 바뀜"):
        FL.run(cfg, at(11))
    monkeypatch.setattr(FL.ST, "compute", real)
    assert FL.run_state(root, lid) == "FAILED" and FL.results_seen(root, lid) is False
    assert sorted(p.name for p in (root / "locks" / lid / "run").iterdir()) == [
        "run.json",
        "started.json",
    ]
    with pytest.raises(P.CheckRequired, match="사유"):
        FL.lock(cfg, at(12))
    with pytest.raises(P.CheckRequired, match="마지막 순서가 아님"):
        FL.lock(cfg, at(9), reason="시계 시험")
    FL.lock(cfg, at(12), reason="실행 중 잠금 파일 변경 시험 — 결과 없이 실패")
    FL.run(cfg, at(13))
    assert VF.verify(cfg, at(14), anchors=pin(cfg))["status"] == "MATCH"


def test_failed_run_that_left_result_files_counts_as_seen(tmp_path, monkeypatch):
    cnt = FL.count(sealed_cfg(tmp_path / "n"), T0)["counts"]
    cfg = sealed_cfg(tmp_path / "m", expected=cnt)
    FL.lock(cfg, at(1))
    root = Path(cfg.root).resolve()
    lid = FL.lock_ids(root)[-1]
    real = FL._write

    def boom(r, path, obj):
        if path.name == "run.json":
            raise OSError("쓰기 실패 흉내")
        return real(r, path, obj)

    monkeypatch.setattr(FL, "_write", boom)
    with pytest.raises(OSError):
        FL.run(cfg, at(2))
    monkeypatch.setattr(FL, "_write", real)
    assert FL.run_state(root, lid) == "STARTED" and FL.results_seen(root, lid) is True
    with pytest.raises(P.CheckRequired, match="코드가 앞 잠금"):
        FL.lock(cfg, at(3), reason="결과 파일이 남은 실패")
    with pytest.raises(P.CheckRequired, match="이미 실행"):
        FL.run(cfg, at(4))


def test_relock_after_results_allows_code_fix_only(tmp_path, monkeypatch):
    repo = repo_copy(tmp_path)
    cfg = ready(tmp_path, repo=repo)
    root = Path(cfg.root).resolve()
    with pytest.raises(P.CheckRequired, match="이미 실행"):
        FL.run(cfg, at(3))
    with pytest.raises(P.CheckRequired, match="코드가 앞 잠금"):
        FL.lock(cfg, at(4), reason="같은 코드")
    real = FL.EP.env
    monkeypatch.setattr(FL.EP, "env", lambda: {**real(), "python": "0"})
    touch_code(repo, "app/replace_confirm/study.py")
    with pytest.raises(P.CheckRequired, match="결과를 본 잠금"):
        FL.lock(cfg, at(5), reason="환경 바꿈")
    monkeypatch.setattr(FL.EP, "env", real)
    assert len(FL.lock_ids(root)) == 1
    rec = FL.lock(cfg, at(6), reason="코드 결함 정정 시험")
    assert rec["previous_lock"] == FL.lock_ids(root)[0] and len(FL.lock_ids(root)) == 2
    assert FL.run_state(root, rec["id"]) == "NONE"


# ── 결과를 보았을 수 있는 실행(검증자 r1 F1) — 실행 폴더 남은 항목 × 실패 기록 표 ──

HEX = "0123456789abcdef" * 2
FAILED = {"status": "FAILED", "results_written": False}


@pytest.mark.parametrize(
    "files,run_rec,seen",
    [
        ((), None, False),  # 시작 표지만(결과 계산 중 끊김)
        ((f".run.json.{HEX}.tmp",), None, False),  # 실패 기록 쓰다 끊김
        ((f".started.json.{HEX}.tmp",), None, False),
        ((f".weeks.json.{HEX}.tmp",), None, True),  # 결과 임시 파일 = 봄
        ((f".report.json.{HEX}.tmp",), None, True),
        (("weeks.json",), None, True),
        (("report.json",), None, True),
        (("notes.txt",), None, True),  # 모르는 이름 = 봄
        ((".DS_Store",), None, True),
        ((f".run.json.{HEX[:31]}.tmp",), None, True),  # 프로그램 임시 꼴 밖
        ((f".run.json.{HEX}.tmp.weeks",), None, True),  # 꼴 뒤 꼬리 = 꼴 밖
        ((), FAILED, False),  # 결과 쓰기 전 실패
        ((), {**FAILED, "results_written": True}, True),  # 결과 쓰기 시작 뒤 실패
        ((), {"status": "FAILED"}, True),  # 칸 없음 = 봄
        ((), {**FAILED, "results_written": 0}, True),  # 참거짓 아님 = 봄
        ((), {**FAILED, "status": "BROKEN"}, True),
        ((f".weeks.json.{HEX}.tmp",), FAILED, True),  # 기록과 남은 임시가 다르면 봄
        ((), {"status": "OK"}, True),
    ],
)
def test_results_seen_by_run_folder_and_failure_record(tmp_path, files, run_rec, seen):
    cnt = FL.count(sealed_cfg(tmp_path / "n"), T0)["counts"]
    cfg = sealed_cfg(tmp_path / "m", expected=cnt)
    FL.lock(cfg, at(1))
    root = Path(cfg.root).resolve()
    lid = FL.lock_ids(root)[-1]
    assert FL.results_seen(root, lid) is False  # 실행 폴더 없음
    d = root / "locks" / lid / "run"
    d.mkdir()
    if not any(n.startswith(".started") for n in files):
        (d / "started.json").write_bytes(b"{}")
    for n in files:
        (d / n).write_bytes(b'{"rows": [1]}')
    if run_rec is not None:
        (d / "run.json").write_bytes(FL.dumps(run_rec))
    assert FL.results_seen(root, lid) is seen


class Killed(BaseException):
    """프로세스 종료 흉내(실패 기록도 못 남김)."""


def test_kill_after_results_staged_blocks_reason_only_relock(tmp_path, monkeypatch):
    """검증자 r1 F1 재현 — 결과를 임시 이름에 다 쓴 직후 끊긴 실행 뒤 같은 코드로 재잠금 거부."""
    cnt = FL.count(sealed_cfg(tmp_path / "n"), T0)["counts"]
    cfg = sealed_cfg(tmp_path / "m", expected=cnt)
    FL.lock(cfg, at(1))
    root = Path(cfg.root).resolve()
    lid = FL.lock_ids(root)[-1]

    real = FL.EP.link_name

    def kill(r, tmp, path):
        if path.name in ("weeks.json", "report.json"):
            raise Killed()  # 결과 이름을 붙이기 직전 종료
        return real(r, tmp, path)

    monkeypatch.setattr(FL.EP, "link_name", kill)
    monkeypatch.setattr(FL, "_failed", lambda *a, **k: None)
    with pytest.raises(Killed):
        FL.run(cfg, at(2))
    monkeypatch.undo()
    d = root / "locks" / lid / "run"
    left = sorted(p.name for p in d.iterdir() if p.name != "started.json")
    assert [n.split(".")[1] for n in left] == ["report", "weeks"]
    tmp = json.loads((d / next(n for n in left if "weeks" in n)).read_text("utf-8"))
    assert tmp["rows"]  # 읽을 수 있는 평가 행이 남음
    assert FL.run_state(root, lid) == "STARTED" and FL.results_seen(root, lid) is True
    with pytest.raises(P.CheckRequired, match="코드가 앞 잠금"):
        FL.lock(cfg, at(3), reason="중단 뒤 다시")
    with pytest.raises(P.CheckRequired, match="이미 실행"):
        FL.run(cfg, at(4))


def test_failure_after_result_write_starts_is_recorded_as_seen(tmp_path, monkeypatch):
    cnt = FL.count(sealed_cfg(tmp_path / "n"), T0)["counts"]
    cfg = sealed_cfg(tmp_path / "m", expected=cnt)
    FL.lock(cfg, at(1))
    root = Path(cfg.root).resolve()
    lid = FL.lock_ids(root)[-1]
    real = FL.EP.link_name

    def second_fails(r, tmp, path):
        if path.name == "report.json":
            raise OSError("이름 붙이기 실패 흉내")
        return real(r, tmp, path)

    monkeypatch.setattr(FL.EP, "link_name", second_fails)
    with pytest.raises(OSError):
        FL.run(cfg, at(2))
    monkeypatch.undo()
    d = root / "locks" / lid / "run"
    rec = json.loads((d / "run.json").read_text("utf-8"))
    assert rec["status"] == "FAILED" and rec["results_written"] is True
    assert (d / "weeks.json").exists() and any(
        p.name.startswith(".report.json.") for p in d.iterdir()
    )  # 실패해도 다 쓴 임시 파일은 남김
    for p in list(d.iterdir()):
        if p.name not in ("started.json", "run.json"):
            p.unlink()  # 남은 결과를 모두 지워도 실패 기록이 '봄'을 지킨다
    assert FL.results_seen(root, lid) is True
    with pytest.raises(P.CheckRequired, match="코드가 앞 잠금"):
        FL.lock(cfg, at(3), reason="결과 쓰기 뒤 실패")


# ── 독립 검산이 기록 칸마다 위조를 잡음(해시까지 맞춘 위조 포함) ─────────────


def _forge_run(d: Path, name: str, edit) -> None:
    """name 파일을 edit 로 바꾸고 run.json 해시까지 맞춘다(기록 밖 고정값은 따로)."""
    doc = json.loads((d / name).read_text("utf-8"))
    edit(doc)
    sha = rewrite(d / name, FL.dumps(doc))
    run = json.loads((d / "run.json").read_text("utf-8"))
    run["files"][name] = sha
    rewrite(d / "run.json", FL.dumps(run))


def _weeks_row(doc):
    next(r for r in doc["rows"] if r["span"] == P.OFFICIAL)["paths"]["c20"]["D"] += 1e-6


def _weeks_bool(doc):
    doc["weeks"][0]["common"] = 0


def _report_label(doc):
    doc["monthly_label"] = doc["monthly_label"] + " "


def _report_note(doc):
    doc["note"] = "봉인 KRX 기준가"


def _report_key(doc):
    doc["extra"] = 1


def _report_summary(doc):
    doc["summary"][P.OFFICIAL]["c20"]["D"] += 1e-9


def _report_judgment(doc):
    doc["judgment"]["label"] = "연구 후보"


@pytest.mark.parametrize(
    "name,edit,needle",
    [
        ("weeks.json", _weeks_row, ".D"),
        ("weeks.json", _weeks_bool, "weeks.weeks[0].common"),
        ("report.json", _report_label, "report.monthly_label"),
        ("report.json", _report_note, "report.note"),
        ("report.json", _report_key, "report.json: 최상위 칸"),
        ("report.json", _report_summary, "report.summary.official.c20.D"),
        ("report.json", _report_judgment, "report.judgment.label"),
    ],
)
def test_verify_catches_forged_result_even_with_hash_and_anchor_refit(
    tmp_path, name, edit, needle
):
    cfg = ready(tmp_path)
    _forge_run(run_dir(cfg), name, edit)
    v = VF.verify(cfg, at(3), anchors=pin(cfg))  # 고정값까지 새로 맞춘 위조
    assert v["status"] == "MISMATCH" and any(needle in m for m in v["mismatches"])


def test_verify_catches_lock_archive_listing_and_anchor(tmp_path):
    cfg = ready(tmp_path)
    good = pin(cfg)
    lid = next(iter(good))
    d = run_dir(cfg)
    assert VF.verify(cfg, at(3), anchors={})["status"] == "MISMATCH"
    bad_pin = {lid: {**good[lid], "run_sha256": "0" * 64}}
    v = VF.verify(cfg, at(4), anchors=bad_pin)
    assert any("run.json 이 기록 밖 고정값과 다름" in m for m in v["mismatches"])
    (d / "extra.json").write_bytes(b"{}")
    v = VF.verify(cfg, at(5), anchors=good)
    assert any("실행 폴더 파일 목록" in m for m in v["mismatches"])
    os.unlink(d / "extra.json")
    arc = (
        Path(cfg.root).resolve()
        / "code_archive"
        / lid
        / "files"
        / "app/replace_confirm/study.py"
    )
    body = arc.read_bytes()
    rewrite(arc, body + b"#")
    v = VF.verify(cfg, at(6), anchors=good)
    assert any("보관 app/replace_confirm/study.py" in m for m in v["mismatches"])
    rewrite(arc, body)
    lock_f = d.parent / "lock.json"
    lk = json.loads(lock_f.read_text("utf-8"))
    lk["env"]["numpy"] = "0.0.0"
    lsha = rewrite(lock_f, FL.dumps(lk))
    run = json.loads((d / "run.json").read_text("utf-8"))
    run["lock_sha256"] = lsha
    rsha = rewrite(d / "run.json", FL.dumps(run))
    v = VF.verify(cfg, at(7), anchors={lid: {"lock_sha256": lsha, "run_sha256": rsha}})
    assert any(m.startswith("lock.env") for m in v["mismatches"])
    v = VF.verify(cfg, at(8), anchors=good)
    assert any("lock.json 이 기록 밖 고정값과 다름" in m for m in v["mismatches"])


def _forge_lock(cfg: P.Config, edit) -> dict:
    """lock.json 을 바꾸고 run.json 의 잠금 해시 · 기록 밖 고정값까지 새로 맞춘다."""
    d = run_dir(cfg)
    lk = json.loads((d.parent / "lock.json").read_text("utf-8"))
    edit(lk)
    lsha = rewrite(d.parent / "lock.json", FL.dumps(lk))
    run = json.loads((d / "run.json").read_text("utf-8"))
    run["lock_sha256"] = lsha
    rsha = rewrite(d / "run.json", FL.dumps(run))
    return {d.parent.name: {"lock_sha256": lsha, "run_sha256": rsha}}


def test_verify_catches_forged_lock_counts_code_and_result_bytes(tmp_path):
    cfg = ready(tmp_path)
    bare = dataclasses.replace(cfg, expected=None)  # 코드 기대값 대조 없이도 잡음

    def counts(lk):
        lk["counts"][P.OFFICIAL]["holds"] = {}

    v = VF.verify(bare, at(3), anchors=_forge_lock(cfg, counts))
    assert any(m.startswith("lock.counts.official.holds") for m in v["mismatches"])
    cfg = ready(tmp_path / "b")

    def code(lk):
        lk["code"]["app/replace_confirm/study.py"] = "0" * 64

    v = VF.verify(cfg, at(3), anchors=_forge_lock(cfg, code))
    assert any("lock.code ↔ 보관" in m for m in v["mismatches"])
    cfg = ready(tmp_path / "c")
    f = run_dir(cfg) / "weeks.json"
    rewrite(f, f.read_bytes() + b"\n")  # 내용은 같고 바이트만 다름
    v = VF.verify(cfg, at(3), anchors=pin(cfg))
    assert v["status"] == "MISMATCH"
    assert all(m.startswith("run.files.weeks.json") for m in v["mismatches"])


# ── AC1 대조(합성 기준 기록) ────────────────────────────────────────────────


def _ref_of(w: dict, miss: bool = False) -> dict:
    b = w.get("b")
    hi = {
        "missing": [],
        "base": [b],
        "picks": {b: {"rank": w.get("b_rank"), "ret": w.get("b_ret_1m")}},
    }
    if miss:
        hi = {"missing": [[b, "사유"]], "base": ["999990"], "picks": {}}
    return {
        "span": "confirm",
        "signal": w["signal"],
        "window": w.get("window"),
        "entry": w.get("start"),
        "n_pop": w.get("n_pop"),
        "ranges": {"high": hi},
    }


def test_compare_weeks_branches():
    mine = [
        {"signal": "2021-01-08", "span": P.OFFICIAL, "status": "SELECTED", "window": ["a", "b"],
         "start": "2021-01-11", "n_pop": 3, "b": "111110", "b_rank": 1, "b_ret_1m": 0.1},
        {"signal": "2021-01-15", "span": P.OFFICIAL, "status": "SELECTED", "window": ["c", "d"],
         "start": "2021-01-18", "n_pop": 3, "b": "222220", "b_rank": 2, "b_ret_1m": 0.05},
        {"signal": "2020-12-31", "span": P.REFERENCE, "status": "SELECTED"},
    ]  # fmt: skip
    ref = [_ref_of(mine[0]), _ref_of(mine[1], miss=True)]
    bad: list[str] = []
    assert CC.compare_weeks(mine, ref, bad) > 4 and bad == []
    ref2 = [_ref_of(mine[0]), {**_ref_of(mine[1]), "n_pop": 4}]
    ref2[0]["ranges"]["high"]["picks"]["111110"]["ret"] = 0.1000001
    CC.compare_weeks(mine, ref2, bad)
    assert any("n_pop" in m for m in bad) and any("b_ret_1m" in m for m in bad)
    bad.clear()
    CC.compare_weeks(mine, ref[:1], bad)
    assert bad and "신호 목록 다름" in bad[0]
    bad.clear()
    CC.compare_weeks([{**mine[0], "status": "NO_B"}, mine[1]], ref, bad)
    assert any("NO_B" in m for m in bad)


def test_check_writes_record_and_rejects_other_reference(tmp_path, monkeypatch):
    cfg = ready(tmp_path)
    weeks = json.loads((run_dir(cfg) / "weeks.json").read_text("utf-8"))["weeks"]
    off = [w for w in weeks if w["span"] == P.OFFICIAL]
    ref_root = tmp_path / "ref"
    f = ref_root / "locks" / CC.REF["lock"] / "weeks.json"
    f.parent.mkdir(parents=True)
    f.write_bytes(FL.dumps({"weeks": [_ref_of(w) for w in off]}))
    with pytest.raises(P.CheckRequired, match="고정한 판과 다름"):
        CC.check(cfg, at(3), ref_root=ref_root, anchors=pin(cfg))
    monkeypatch.setattr(CC, "REF_WEEKS_SHA", store.sha256_file(f))
    with pytest.raises(
        P.CheckRequired, match="고정값\\(verify.ANCHORS\\)에 이 잠금이 없음"
    ):
        CC.check(
            cfg, at(4), ref_root=ref_root
        )  # 코드 고정값에 없는 잠금 = 공식 기록 아님
    rec = CC.check(cfg, at(4), ref_root=ref_root, anchors=pin(cfg))
    others = [w for w in off if w["status"] != "SELECTED"]
    assert rec["status"] == ("MISMATCH" if others else "MATCH")
    assert len(rec["mismatches"]) == len(others)
    saved = Path(cfg.root).resolve() / "checks" / f"{rec['id']}.json"
    assert json.loads(saved.read_text("utf-8"))["status"] == rec["status"]
    assert rec["official_sha256"]["run.json"] == pin(cfg)[rec["lock"]]["run_sha256"]


def test_check_accepts_only_the_official_record(tmp_path, monkeypatch):
    """검증자 r1 F2 재현 — B 를 기준의 다른 '빠진 후보'로 바꾸고 run.json 해시까지 맞춘 사본은 대조 전 거부."""
    cfg = ready(tmp_path)
    good = pin(cfg)
    d = run_dir(cfg)
    weeks = json.loads((d / "weeks.json").read_text("utf-8"))["weeks"]
    off = [w for w in weeks if w["span"] == P.OFFICIAL]
    k = next(i for i, w in enumerate(off) if w["status"] == "SELECTED")
    ref = [_ref_of(w) for w in off]
    ref[k]["ranges"]["high"] = {
        "missing": [[off[k]["b"], "사유"], ["999990", "사유"]],
        "base": ["888880"],
        "picks": {},
    }  # B 와 다른 종목이 함께 기준의 빠진 후보
    ref_root = tmp_path / "ref"
    f = ref_root / "locks" / CC.REF["lock"] / "weeks.json"
    f.parent.mkdir(parents=True)
    f.write_bytes(FL.dumps({"weeks": ref}))
    monkeypatch.setattr(CC, "REF_WEEKS_SHA", store.sha256_file(f))
    base = CC.check(cfg, at(3), ref_root=ref_root, anchors=good)

    def swap(doc):
        next(w for w in doc["weeks"] if w["signal"] == off[k]["signal"])["b"] = "999990"

    forged = json.loads((d / "weeks.json").read_text("utf-8"))
    swap(forged)
    bad: list[str] = []
    CC.compare_weeks(forged["weeks"], ref, bad)
    assert bad == [
        m for m in base["mismatches"]
    ]  # 주 대조만으로는 못 가림 → 고정값이 필요
    rewrite(d / "weeks.json", FL.dumps(forged))
    with pytest.raises(P.CheckRequired, match="weeks.json 이 실행 기록 해시와 다름"):
        CC.check(cfg, at(4), ref_root=ref_root, anchors=good)
    run = json.loads((d / "run.json").read_text("utf-8"))
    run["files"]["weeks.json"] = store.sha256_file(d / "weeks.json")
    rewrite(d / "run.json", FL.dumps(run))  # 실행 기록 해시까지 맞춤(검증자 재현)
    with pytest.raises(P.CheckRequired, match="run.json 이 기록 밖 고정값과 다름"):
        CC.check(cfg, at(5), ref_root=ref_root, anchors=good)
    refit = pin(
        cfg
    )  # 고정값까지 새로 맞추면(코드 수정) 주 대조는 통과 — 독립 검산이 잡는다
    assert (
        CC.check(cfg, at(6), ref_root=ref_root, anchors=refit)["status"]
        == base["status"]
    )
    assert VF.verify(cfg, at(7), anchors=refit)["status"] == "MISMATCH"
    run["lock_sha256"] = "0" * 64
    rewrite(d / "run.json", FL.dumps(run))
    with pytest.raises(P.CheckRequired, match="잠금 해시와 다름"):
        CC.check(cfg, at(8), ref_root=ref_root, anchors=pin(cfg))
    lk = Path(cfg.root).resolve() / "locks" / FL.lock_ids(Path(cfg.root).resolve())[-1]
    rewrite(lk / "lock.json", (lk / "lock.json").read_bytes() + b"\n")
    with pytest.raises(P.CheckRequired, match="lock.json 이 기록 밖 고정값과 다름"):
        CC.check(cfg, at(9), ref_root=ref_root, anchors=good)


# ── 잠금 대상이 실행 경로의 모든 모듈을 덮음 ─────────────────────────────────


def test_lock_covers_every_loaded_module():
    code = (
        "import json, sys; import app.replace_confirm.flow, app.replace_confirm.verify, "
        "app.replace_confirm.crosscheck; "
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
    loaded = {
        Path(f).resolve().relative_to(REPO).as_posix() for f in json.loads(out.stdout)
    }
    listed = set(P.CODE_FILES) | set(P.ARCHIVE_EXTRA)
    assert loaded - listed == set()
    assert all((REPO / f).is_file() for f in listed)
    flow_only = subprocess.run(
        [
            sys.executable,
            "-c",
            code.replace(
                ", app.replace_confirm.verify, " "app.replace_confirm.crosscheck", ""
            ),
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
    )
    run_path = {
        Path(f).resolve().relative_to(REPO).as_posix()
        for f in json.loads(flow_only.stdout)
    }
    assert run_path - set(P.CODE_FILES) == set()
    assert ST.SCHEDULED == VF.SCHED
