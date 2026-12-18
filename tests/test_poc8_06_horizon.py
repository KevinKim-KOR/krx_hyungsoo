"""POC8-06 보완 집계(5 · 10 · 15 · 20거래일 · 설계 AC5 V3 §3 · §4 · PLAN §16) 시험.

합성 자료(`tests/_poc8_06_fixture.make`) · 임시 폴더만 — 실제 공식 기록 · 봉인 DB · 라이브 DB 를 열지 않는다.
"""

from __future__ import annotations

import copy
import hashlib
import json
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.drawdown_entry import events as E
from app.drawdown_entry import horizon as H
from app.drawdown_entry import horizon_check as HC
from app.drawdown_entry import ledger as LG
from app.drawdown_entry import protocol as P
from app.drawdown_entry import records as RC
from app.drawdown_entry import sample as S
from app.drawdown_entry import report as R
from app.drawdown_entry import study as ST
from app.drawdown_entry import verify_calc as VC
from app.ml_evidence import store
from scripts import run_drawdown_horizon as CLI
from tests import _poc8_06_fixture as F

RID = "20261201T000000Z_bbbbbbbb"


@pytest.fixture(scope="module")
def src():
    return F.make(7)


@pytest.fixture(scope="module")
def paths(src):
    s, raw, _c = ST.pre(src)
    ev = H.event_paths(s)
    win = LG.windows(s, raw)
    before = copy.deepcopy(win)
    lp = H.ledger_paths(win, raw)
    return SimpleNamespace(s=s, raw=raw, ev=ev, win=win, before=before, lp=lp)


@pytest.fixture(scope="module")
def official(src):
    days, res = ST.compute(src)
    d = RC.norm(R.plain({"schema": P.SCHEMA["days"], "run": RID, "rows": days}))
    r = RC.norm(R.plain({"schema": P.SCHEMA["result"], "run": RID, **res}))
    return d, r


# ── 판단일별 경로 ─────────────────────────────────────────────────────────────────────
def test_d20_path_equals_official_day_rows_and_ledger_end(paths):
    rows = E.day_rows(paths.s)
    assert set(paths.ev) == set(rows) and rows
    for t, r in rows.items():
        h = paths.ev[t]["h"][20]
        assert (h["ret"], h["drop"], h["a"], h["sign"] > 0) == (
            r["ret"],
            r["drop"],
            r["a"],
            r["b"],
        )
    assert paths.win
    for t, w in paths.win.items():
        for c in P.CHOICES:
            assert paths.lp[t][c][20] == w["choices"][c]["ret"]


def test_wait_is_cash_through_day5_and_valuation_leaves_ledger_unchanged(paths):
    assert all(paths.lp[t]["wait"][5] == 0 for t in paths.lp)
    assert paths.win == paths.before  # 중간 평가가 장부 · 체결을 바꾸지 않음


def test_value_at_counts_only_fills_through_that_day():
    bars = [
        (f"2026-01-{i + 1:02d}", 10000, 10100, 9400, 10000 + 100 * i) for i in range(20)
    ]
    log = [
        [bars[0][0], 0, 10000, 3, "open", 3 * 10000 * 1002],
        [bars[2][0], 1, 9500, 2, "intraday", 2 * 9500 * 1002],
    ]
    acc = {"log": log}
    start = P.PRINCIPAL * LG.MIL
    assert H.value_at(acc, bars, 2) == start - 3 * 10000 * 1002 + 3 * 10100 * 998
    want3 = start - (3 * 10000 + 2 * 9500) * 1002 + 5 * 10200 * 998
    assert H.value_at(acc, bars, 3) == want3


def _toy(ic, op, situ="weak", cl=0):
    n = len(ic)
    return SimpleNamespace(
        valid=[0],
        I=ic,
        O=op,
        dates=[f"d{i:02d}" for i in range(n)],
        situ=[situ] * n,
        cl=[cl] * n,
    )


def test_exact_zero_is_neither_profit_nor_loss():
    ic = [1000.0] + [1002.0] * 20  # 998·1002 = 1002·998 → 0% 정확
    op = [1000.0, 998.0] + [998.0] * 19
    s = _toy(ic, op)
    ev = H.event_paths(s)
    assert {ev[0]["h"][h]["sign"] for h in H.HORIZONS} == {0}
    by = H.event_summary(s, ev)["weak"]["by"]["5"]
    assert (by["pos"], by["neg"], by["zero"]) == (0, 0, 1)
    assert by["gain_mean"] is None and by["loss_mean"] is None


def test_additional_drop_uses_lowest_close_through_each_horizon():
    ic = [1000.0, 990.0, 980.0, 970.0, 960.0, 940.0] + [1000.0] * 15
    op = [1000.0] * 21
    ev = H.event_paths(_toy(ic, op))[0]["h"]
    assert ev[5]["drop"] == pytest.approx(-0.06) and ev[5]["a"]  # 940 ≤ 950
    assert ev[10]["drop"] == pytest.approx(-0.06)
    ic2 = [1000.0, 990.0, 980.0, 970.0, 960.0, 951.0] + [1000.0] * 15
    assert not H.event_paths(_toy(ic2, op))[0]["h"][5]["a"]  # 951 > 950


# ── 독립 대조 ───────────────────────────────────────────────────────────────────────
def test_independent_values_equal_run_side(src, paths):
    run = RC.norm(
        R.plain(
            {
                "events": H.event_summary(paths.s, paths.ev),
                "ledger": H.ledger_summary(paths.win, paths.lp),
            }
        )
    )
    vs = F.vc_src(src)
    st = VC.structure(vs)
    ind = {"events": HC.events(st, vs), "ledger": HC.ledger(st, VC.raw_windows(st, vs))}
    assert HC.diff(run["events"], ind["events"], "e") == []
    assert HC.diff(run["ledger"], ind["ledger"], "l") == []
    assert run["events"]["weak"]["n"] and run["ledger"]["weak"]["n"]


def test_diff_catches_count_fraction_float_and_type():
    want = {"a": {"pos": 3, "ret": "1/3", "m": 0.5, "z": None}}
    assert HC.diff(copy.deepcopy(want), want, "x") == []
    for path, val in (
        (("a", "pos"), 4),
        (("a", "ret"), "2/6"),
        (("a", "m"), 0.5 + 1e-9),
        (("a", "pos"), 3.0),
        (("a", "z"), 0),
    ):
        got = copy.deepcopy(want)
        got[path[0]][path[1]] = val
        assert HC.diff(got, want, "x") == [f"x.{path[0]}.{path[1]}"]
    got = copy.deepcopy(want)
    got["a"]["m"] = 0.5 + 1e-14
    assert HC.diff(got, want, "x") == []


# ── 20일 대조(공식 기록과) ────────────────────────────────────────────────────────────
def test_reconcile_matches_and_catches_one_changed_day_or_aggregate(paths, official):
    days, res = official
    bad, seen = H.reconcile(paths.s, paths.ev, paths.win, paths.lp, days, res)
    assert bad == [] and seen["days"] == len(days["rows"]) and seen["ledger_days"]
    d2 = copy.deepcopy(days)
    d2["rows"][0]["ret"] += 1e-9
    bad, _ = H.reconcile(paths.s, paths.ev, paths.win, paths.lp, d2, res)
    assert any("사건 칸" in b for b in bad) and any("20일 경로" in b for b in bad)
    r2 = copy.deepcopy(res)
    r2["freq"]["weak"]["ranges"]["all"]["a"] += 1
    bad, _ = H.reconcile(paths.s, paths.ev, paths.win, paths.lp, days, r2)
    assert bad == ["result.freq"]
    es = H.event_summary(paths.s, paths.ev)
    ls = H.ledger_summary(paths.win, paths.lp)
    assert H.check_d20(es, ls, res) == []
    assert H.check_d20(es, ls, r2) == ["weak 진입 20일"]
    t = next(t for t in paths.lp if t in paths.win)
    lp2 = copy.deepcopy(paths.lp)
    lp2[t]["split5"][20] += 1
    bad, _ = H.reconcile(paths.s, paths.ev, paths.win, lp2, days, res)
    assert bad == [f"{E.day_rows(paths.s)[t]['j']} split5 20일 평가"]
    ls2 = copy.deepcopy(ls)
    sit = next(k for k in ls2 if ls2[k]["n"])
    w5 = ls2[sit]["by"]["wait"]["5"]
    w5["zero"], w5["pos"] = w5["zero"] - 1, 1
    assert H.check_d20(es, ls2, res) == [f"{sit} 대기 5일 0% 아님"]


def test_independent_d20_matches_official_and_flags_wait_day5(src, official):
    _days, res = official
    vs = F.vc_src(src)
    st = VC.structure(vs)
    ind = {"events": HC.events(st, vs), "ledger": HC.ledger(st, VC.raw_windows(st, vs))}
    assert HC.d20(ind, res) == []
    sit = next(k for k in ind["ledger"] if ind["ledger"][k]["n"])
    w5 = ind["ledger"][sit]["by"]["wait"]["5"]
    w5["zero"], w5["neg"] = w5["zero"] - 1, 1
    assert HC.d20(ind, res) == [f"{sit} 대기 5일"]


# ── 명령(build · check) ─────────────────────────────────────────────────────────────
def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


@pytest.fixture
def rig(tmp_path, monkeypatch, src, official):
    """임시 뿌리에 합성 공식 실행(run · config · days · result · 검산 기록)을 쓰고 고정값을 그 해시로."""
    days, res = official
    base = tmp_path
    d = base / P.ROOT / RID
    d.mkdir(parents=True)
    # 공식 설정 코드 칸: sample = 지금 파일 해시(같음 → 참) · events = 다른 해시(거짓) · 나머지 없음(거짓)
    code = {"app/drawdown_entry/sample.py": _sha(Path(S.__file__).read_bytes())}
    code["app/drawdown_entry/events.py"] = "0" * 64
    cfg = {"inputs": FIXED, "sealed": RC.norm(src["seal"]), "code": code}
    files = {
        "config.json": RC.dump(cfg),
        "days.json": RC.dump(days),
        "result.json": RC.dump(res),
        "report.md": b"# report\n",
    }
    for n, b in files.items():
        (d / n).write_bytes(b)
    sums = {n: _sha(b) for n, b in files.items()}
    run = RC.dump({"schema": P.SCHEMA["run"], "id": RID, "status": "OK", "files": sums})
    (d / "run.json").write_bytes(run)
    vr = RC.dump(verify_rec(_sha(run), sums, len(days["rows"])))
    (base / P.ROOT / "verify_y.json").write_bytes(vr)
    monkeypatch.setattr(P, "RUN_ANCHOR", {"run": RID, "run_json_sha256": _sha(run)})
    ref = {"run": RID, "result_sha256": _sha(files["result.json"])}
    ref.update(verify="verify_y.json", verify_sha256=_sha(vr))
    monkeypatch.setattr(P, "SCREEN_REF", ref)
    F.patch(monkeypatch, src)
    return base


# 공식 설정의 입력 칸 = 연구 고정값(검산 쪽 읽기가 고정한 세 입력 · `_fields` 가 대조)
FIXED = {
    "kospi": [str(P.KOSPI_SRC), P.KOSPI_SHA],
    "dist": [str(P.DIST), P.DIST_SHA],
    "sealed": [str(P.SEALED_DB), P.SEALED_FILE_SHA, P.SEALED_CONTENT_SHA],
}


def verify_rec(run_sha: str, sums: dict, n: int, **kw) -> dict:
    """공식 검산 기록과 같은 꼴(MATCH · 문제 0 · 오류 없음 · 증명 파일 = run.json + 산출물)."""
    rec = {"schema": P.SCHEMA["verify"], "id": "20261201T000001Z_eeeeeeee"}
    rec.update(status="MATCH", run=RID, days=n, files={"run.json": run_sha, **sums})
    rec.update(problems=[], error=None, at="2026-12-01T00:00:01.000000Z")
    return {**rec, **kw}


def _reverify(rig, monkeypatch, **kw) -> bytes:
    """검산 기록을 지금 run.json · 산출물로 다시 쓰고(칸 kw 덮어씀) 화면 참조에 그 해시를 다시 등록."""
    d = rig / P.ROOT / RID
    run_b = (d / "run.json").read_bytes()
    n = len(json.loads((d / "days.json").read_bytes())["rows"])
    vr = RC.dump(verify_rec(_sha(run_b), json.loads(run_b)["files"], n, **kw))
    (rig / P.ROOT / "verify_y.json").write_bytes(vr)
    monkeypatch.setitem(P.SCREEN_REF, "verify_sha256", _sha(vr))
    return vr


def _rerun(rig, monkeypatch, name, edit) -> None:
    """공식 산출물 하나를 고치고 run.json · 실행 고정값 · 화면 참조 · 검산 기록을 모두 다시 맞춤(사슬은 정상)."""
    d = rig / P.ROOT / RID
    doc = json.loads((d / name).read_bytes())
    edit(doc)
    (d / name).write_bytes(RC.dump(doc))
    run = json.loads((d / "run.json").read_bytes())
    run["files"][name] = _sha((d / name).read_bytes())
    (d / "run.json").write_bytes(RC.dump(run))
    run_sha = _sha((d / "run.json").read_bytes())
    monkeypatch.setattr(P, "RUN_ANCHOR", {"run": RID, "run_json_sha256": run_sha})
    monkeypatch.setitem(P.SCREEN_REF, "result_sha256", run["files"]["result.json"])
    _reverify(rig, monkeypatch)


def _other_inputs(cfg: dict) -> None:
    cfg["inputs"] = {**cfg["inputs"], "dist": ["다른 경로", "0" * 64]}


def _last(capsys) -> dict:
    line = [x for x in capsys.readouterr().out.splitlines() if x.startswith("RESULT ")]
    return json.loads(line[-1][7:])


def test_build_then_check_match_outside_official_run(rig, capsys):
    assert CLI.main(["build"], base=rig) == 0
    out = _last(capsys)
    top = rig / H.ROOT
    doc = json.loads((top / out["id"] / "horizon.json").read_text(encoding="utf-8"))
    assert doc["kind"] == H.KIND and doc["reconcile"]["status"] == "MATCH"
    assert doc["source"]["run"] == RID and doc["events"] and doc["ledger"]
    assert sorted(p.name for p in (rig / P.ROOT / RID).iterdir()) == [
        "config.json",
        "days.json",
        "report.md",
        "result.json",
        "run.json",
    ]
    assert CLI.main(["check", out["id"]], base=rig) == 0
    chk = _last(capsys)
    rec = json.loads((top / chk["record"]).read_text(encoding="utf-8"))
    assert rec["status"] == "MATCH" and rec["horizon"] == out["id"]
    assert rec["horizon_sha256"] == out["sha256"]


def test_check_mismatch_when_one_value_changes(rig, capsys):
    assert CLI.main(["build"], base=rig) == 0
    hid = _last(capsys)["id"]
    p = rig / H.ROOT / hid / "horizon.json"
    doc = json.loads(p.read_text(encoding="utf-8"))
    doc["ledger"]["weak"]["by"]["split5"]["10"]["pos"] += 1
    p.write_bytes(RC.dump(doc))
    assert CLI.main(["check", hid], base=rig) == 2
    recs = sorted((rig / H.ROOT).glob("check_*.json"))
    rec = json.loads(recs[-1].read_text(encoding="utf-8"))
    assert rec["status"] == "MISMATCH"
    assert rec["problems"] == ["ledger.weak.by.split5.10.pos"]


def test_check_flags_changed_official_source(rig, capsys):
    """공식 산출물 바이트가 run.json 과 다르면 공식 읽기(RC.the_run)에서 멈추고 그 사유를 남긴다."""
    assert CLI.main(["build"], base=rig) == 0
    hid = _last(capsys)["id"]
    p = rig / P.ROOT / RID / "result.json"
    p.write_bytes(p.read_bytes() + b"\n")
    assert CLI.main(["check", hid], base=rig) == 2
    rec = json.loads(sorted((rig / H.ROOT).glob("check_*.json"))[-1].read_text())
    assert rec["status"] == "CHECK_REQUIRED" and rec["problems"] == []
    assert "기록 해시 다름: result.json" in rec["error"]


def test_build_refuses_values_when_official_day_differs(rig, capsys, monkeypatch):
    d = rig / P.ROOT / RID
    days = json.loads((d / "days.json").read_text(encoding="utf-8"))
    days["rows"][3]["drop"] -= 1e-6
    (d / "days.json").write_bytes(RC.dump(days))
    run = json.loads((d / "run.json").read_text(encoding="utf-8"))
    run["files"]["days.json"] = _sha((d / "days.json").read_bytes())
    (d / "run.json").write_bytes(RC.dump(run))
    anchor = {"run": RID, "run_json_sha256": _sha((d / "run.json").read_bytes())}
    monkeypatch.setattr(P, "RUN_ANCHOR", anchor)
    _reverify(
        rig, monkeypatch
    )  # 출처 사슬은 정상(검산 기록도 지금 run.json 을 증명) · 값만 다름
    assert CLI.main(["build"], base=rig) == 2
    assert "20일 대조 불일치" in _last(capsys)["error"]
    (rec,) = list((rig / H.ROOT).glob("*/horizon.json"))
    doc = json.loads(rec.read_text(encoding="utf-8"))
    assert doc["reconcile"]["status"] == "MISMATCH" and "events" not in doc


def test_build_stops_before_values_when_anchor_differs(rig, capsys, monkeypatch):
    monkeypatch.setattr(P, "RUN_ANCHOR", {"run": RID, "run_json_sha256": "0" * 64})
    assert CLI.main(["build"], base=rig) == 2
    assert "실행 고정값" in _last(capsys)["error"]
    assert not (rig / H.ROOT).exists() or not list((rig / H.ROOT).iterdir())


# ── 대조 칸 표(검증자 r1 F2) — 칸 하나만 손상 × 나머지 정상 → 그 칸 사유 하나 ─────────────────
def _built(rig, capsys):
    assert CLI.main(["build"], base=rig) == 0
    hid = _last(capsys)["id"]
    return hid, rig / H.ROOT / hid / "horizon.json"


def _checked(rig, capsys, hid, code=2) -> dict:
    assert CLI.main(["check", hid], base=rig) == code
    _last(capsys)
    recs = sorted((rig / H.ROOT).glob("check_*.json"))
    return json.loads(recs[-1].read_text(encoding="utf-8"))


def _sec(stamp: str, s: int) -> str:
    return store.iso(store.parse_iso(stamp) + timedelta(seconds=s))


def _code0(d):
    k = sorted(d["code"])[0]
    d["code"][k][0] = "0" * 64


def _flag(d):
    k = sorted(d["code"])[0]
    d["code"][k][1] = not d["code"][k][1]


T_ID, T_RANGE = "기록 시각 ≠ 기록 ID", "기록 시각이 출처 검산 뒤 · 대조 시작 전이 아님"
COUNT = "대조 건수 · 문제 목록"


def _float_first_int(m: dict) -> None:
    k = next(k for k, v in m.items() if type(v) is int)
    m[k] = float(m[k])


def _flag_int(d: dict) -> None:
    k = next(iter(d["code"]))
    d["code"][k][1] = int(d["code"][k][1])


FIELD_CASES = [
    ("시각 1초 앞", lambda d: d.update(created_at=_sec(d["created_at"], -1)), [T_ID]),
    (
        "시각 꼴",
        lambda d: d.update(created_at=d["created_at"][:19] + "Z"),
        [T_ID, T_RANGE],
    ),
    (
        "입력 파일",
        lambda d: d["inputs"]["files"]["dist"].__setitem__(1, "0" * 64),
        ["입력 지문"],
    ),
    (
        "입력 봉인",
        lambda d: d["inputs"]["sealed"].update(member_dates=1),
        ["입력 지문"],
    ),
    ("입력 칸 더함", lambda d: d["inputs"].update(more=1), ["입력 지문"]),
    ("코드 해시", _code0, ["계산 코드 해시"]),
    ("코드 같음 표시", _flag, ["계산 코드 해시"]),
    (
        "코드 칸 더함",
        lambda d: d["code"].update({"app/x.py": ["0", True]}),
        ["계산 코드 해시"],
    ),
    (
        "대조 날 수",
        lambda d: d["reconcile"].update(days=d["reconcile"]["days"] + 1),
        [COUNT],
    ),
    ("대조 장부 날 수", lambda d: d["reconcile"].update(ledger_days=0), [COUNT]),
    ("대조 문제 목록", lambda d: d["reconcile"].update(problems=["x"]), [COUNT]),
    ("대조 칸 더함", lambda d: d["reconcile"].update(note="x"), [COUNT]),
    # 자료형만 바꿈(값은 같음 · 303 → 303.0 · true → 1) — 칸마다 자료형까지 대조
    ("대조 날 수 실수", lambda d: _float_first_int(d["reconcile"]), [COUNT]),
    ("기간 실수", lambda d: d.update(horizons=[5.0, 10.0, 15.0, 20.0]), ["기간 목록"]),
    ("코드 표시 정수", _flag_int, ["계산 코드 해시"]),
    (
        "입력 봉인 실수",
        lambda d: _float_first_int(d["inputs"]["sealed"]),
        ["입력 지문"],
    ),
    (
        "대조 상태",
        lambda d: d["reconcile"].update(status="MISMATCH"),
        ["기록의 20일 대조 MATCH 아님", COUNT],
    ),
    ("칸 더함", lambda d: d.update(note="x"), ["기록 칸 목록"]),
    (
        "출처 설정 해시",
        lambda d: d["source"].update(config_sha256="0" * 64),
        ["출처 연결"],
    ),
    (
        "출처 검산 이름",
        lambda d: d["source"].update(verify="verify_z.json"),
        ["출처 연결"],
    ),
    ("머리 종류", lambda d: d.update(kind="공식 결과"), ["기록 머리"]),
    ("기간 목록", lambda d: d.update(horizons=[5, 10, 20]), ["기간 목록"]),
]


@pytest.mark.parametrize("case,edit,want", FIELD_CASES, ids=[c[0] for c in FIELD_CASES])
def test_check_flags_each_record_field_alone(rig, capsys, case, edit, want):
    hid, p = _built(rig, capsys)
    doc = json.loads(p.read_text(encoding="utf-8"))
    edit(doc)
    p.write_bytes(RC.dump(doc))
    rec = _checked(rig, capsys, hid)
    assert (rec["status"], rec["problems"], rec["error"]) == ("MISMATCH", want, None)


def test_check_flags_record_made_before_source_verify(rig, capsys, monkeypatch):
    """출처 검산 시각이 보완 기록 시각보다 뒤 = 시각 범위 사유 하나(검산 기록 다시 등록 · 나머지 정상)."""
    hid, _p = _built(rig, capsys)
    run_b = (rig / P.ROOT / RID / "run.json").read_bytes()
    files = json.loads(run_b)["files"]
    days = json.loads((rig / P.ROOT / RID / "days.json").read_bytes())
    vr = RC.dump(
        verify_rec(
            _sha(run_b), files, len(days["rows"]), at="2999-01-01T00:00:00.000000Z"
        )
    )
    (rig / P.ROOT / "verify_y.json").write_bytes(vr)
    monkeypatch.setitem(P.SCREEN_REF, "verify_sha256", _sha(vr))
    doc = json.loads(_p.read_text(encoding="utf-8"))
    doc["source"]["verify_sha256"] = _sha(vr)
    _p.write_bytes(RC.dump(doc))
    rec = _checked(rig, capsys, hid)
    assert (rec["status"], rec["problems"]) == ("MISMATCH", [T_RANGE])


def test_check_flags_record_dated_after_check_start(rig, capsys):
    """기록 ID · 시각이 대조 시작 뒤(미래) = 시각 범위 사유 하나(ID 와 시각은 서로 맞음)."""
    hid, p = _built(rig, capsys)
    fut = "29990101T000000Z_ffffffff"
    (rig / H.ROOT / fut).mkdir()
    doc = json.loads(p.read_text(encoding="utf-8"))
    doc.update(id=fut, created_at="2999-01-01T00:00:00.500000Z")
    (rig / H.ROOT / fut / "horizon.json").write_bytes(RC.dump(doc))
    rec = _checked(rig, capsys, fut)
    assert (rec["status"], rec["problems"]) == ("MISMATCH", [T_RANGE])


def test_check_stops_when_config_and_days_change_but_run_json_kept(rig, capsys):
    """검증자 r1 F2 재현: 고정 run.json 그대로 · config · days 바꾸고 기록 출처 해시를 맞춤 → 공식 읽기에서 멈춤."""
    hid, p = _built(rig, capsys)
    d = rig / P.ROOT / RID
    cfg = json.loads((d / "config.json").read_bytes())
    cfg["note"] = "x"
    (d / "config.json").write_bytes(RC.dump(cfg))
    days = json.loads((d / "days.json").read_bytes())
    days["rows"][0]["drop"] -= 1e-6
    (d / "days.json").write_bytes(RC.dump(days))
    doc = json.loads(p.read_text(encoding="utf-8"))
    doc["source"]["config_sha256"] = _sha((d / "config.json").read_bytes())
    doc["source"]["days_sha256"] = _sha((d / "days.json").read_bytes())
    p.write_bytes(RC.dump(doc))
    rec = _checked(rig, capsys, hid)
    assert (rec["status"], rec["problems"]) == ("CHECK_REQUIRED", [])
    assert "기록 해시 다름: config.json" in rec["error"]


def test_check_flags_reanchored_run_json_that_verify_did_not_prove(
    rig, capsys, monkeypatch
):
    """run.json · 실행 고정값까지 새로 맞춰도 검산 기록이 증명한 파일과 다르면 '출처 검산 MATCH 아님'."""
    hid, p = _built(rig, capsys)
    d = rig / P.ROOT / RID
    cfg = json.loads((d / "config.json").read_bytes())
    cfg["note"] = "x"
    (d / "config.json").write_bytes(RC.dump(cfg))
    run = json.loads((d / "run.json").read_bytes())
    run["files"]["config.json"] = _sha((d / "config.json").read_bytes())
    (d / "run.json").write_bytes(RC.dump(run))
    run_sha = _sha((d / "run.json").read_bytes())
    monkeypatch.setattr(P, "RUN_ANCHOR", {"run": RID, "run_json_sha256": run_sha})
    doc = json.loads(p.read_text(encoding="utf-8"))
    doc["source"].update(
        run_json_sha256=run_sha, config_sha256=run["files"]["config.json"]
    )
    p.write_bytes(RC.dump(doc))
    rec = _checked(rig, capsys, hid)
    assert rec["status"] == "MISMATCH" and "출처 검산 MATCH 아님" in rec["problems"]


@pytest.mark.parametrize(
    "kw",
    [{"problems": ["x"]}, {"error": "x"}, {"status": "MISMATCH"}, {"days": 1}],
    ids=["문제", "오류", "상태", "날 수"],
)
def test_check_flags_source_verify_record_not_clean(rig, capsys, monkeypatch, kw):
    """검산 기록을 다시 등록해도 MATCH · 문제 0 · 오류 없음 · 날 수가 아니면 사유가 남는다."""
    hid, p = _built(rig, capsys)
    run_b = (rig / P.ROOT / RID / "run.json").read_bytes()
    n = len(json.loads((rig / P.ROOT / RID / "days.json").read_bytes())["rows"])
    vr = RC.dump(verify_rec(_sha(run_b), json.loads(run_b)["files"], n, **kw))
    (rig / P.ROOT / "verify_y.json").write_bytes(vr)
    monkeypatch.setitem(P.SCREEN_REF, "verify_sha256", _sha(vr))
    doc = json.loads(p.read_text(encoding="utf-8"))
    doc["source"]["verify_sha256"] = _sha(vr)
    p.write_bytes(RC.dump(doc))
    rec = _checked(rig, capsys, hid)
    want = [COUNT] if "days" in kw else ["출처 검산 MATCH 아님"]
    assert (rec["status"], rec["problems"]) == ("MISMATCH", want)


@pytest.mark.parametrize(
    "bad_id",
    ["../x", "20261201T000001Z_ccccccc", "x", "NL", "20261399T000000Z_aaaaaaaa"],
)
def test_check_refuses_malformed_record_id(rig, capsys, bad_id):
    """ID 꼴이 아니면 그 이름의 폴더에 같은 기록이 실제로 있어도 읽지 않는다(NL = 진짜 ID 끝 줄바꿈)."""
    _hid, p = _built(rig, capsys)
    if bad_id == "NL":
        bad_id = _hid + "\n"
    if bad_id != "../x":
        (rig / H.ROOT / bad_id).mkdir()
        (rig / H.ROOT / bad_id / "horizon.json").write_bytes(p.read_bytes())
    rec = _checked(rig, capsys, bad_id)
    assert rec["status"] == "CHECK_REQUIRED" and "보완 기록 ID 꼴" in rec["error"]


def test_check_refuses_linked_record_folder(rig, capsys, tmp_path):
    hid, p = _built(rig, capsys)
    real = tmp_path / "elsewhere"
    (rig / H.ROOT / hid).rename(real)
    (rig / H.ROOT / hid).symlink_to(real, target_is_directory=True)
    rec = _checked(rig, capsys, hid)
    assert rec["status"] == "CHECK_REQUIRED" and "보통 파일 아님" in rec["error"]


@pytest.mark.parametrize(
    "what,want",
    [
        ("anchor", ["출처 run.json ≠ 실행 고정값"]),
        ("screen", ["출처 result.json ≠ 화면 연구판 참조"]),
    ],
)
def test_check_flags_registration_changed_after_build(
    rig, capsys, monkeypatch, what, want
):
    """만든 뒤 실행 고정값 · 화면 연구판 참조가 지금 공식 기록과 달라지면 그 사유 하나(기록 · 공식 파일은 그대로)."""
    hid, _p = _built(rig, capsys)
    if what == "anchor":
        monkeypatch.setitem(P.RUN_ANCHOR, "run_json_sha256", "0" * 64)
    else:
        monkeypatch.setitem(P.SCREEN_REF, "result_sha256", "0" * 64)
    rec = _checked(rig, capsys, hid)
    assert (rec["status"], rec["problems"]) == ("MISMATCH", want)


VR_GONE = ["출처 검산 기록 해시", "출처 검산 MATCH 아님", T_RANGE, COUNT]


@pytest.mark.parametrize("how", ["bytes", "link"])
def test_check_needs_the_registered_verify_record_bytes_as_plain_file(rig, capsys, how):
    """검산 기록이 등록 해시와 다른 바이트(내용은 같은 MATCH)이거나 같은 바이트의 연결이면 검산 기록을 믿지 않음
    → 검산 기록에서 읽는 칸(검산 · 시각 범위 · 판단일 수)마다 사유."""
    hid, _p = _built(rig, capsys)
    vp = rig / P.ROOT / "verify_y.json"
    vb = vp.read_bytes()
    if how == "bytes":
        vp.write_bytes(vb + b"\n")
    else:
        real = rig / "elsewhere_verify.json"
        real.write_bytes(vb)
        vp.unlink()
        vp.symlink_to(real)
    rec = _checked(rig, capsys, hid)
    assert (rec["status"], rec["problems"], rec["error"]) == ("MISMATCH", VR_GONE, None)


def test_check_flags_official_config_inputs_not_research_fixed(
    rig, capsys, monkeypatch
):
    """공식 실행 · 검산 · 등록이 서로 맞아도 설정의 입력 칸이 연구 고정값과 다르면 그 사유 하나(기록의 출처 · 입력
    칸은 새 사슬에 맞춤 · 만들기 쪽은 같은 경우 계산 전에 멈춤 = `test_build_refuses_source_the_check_refuses`).
    """
    hid, p = _built(rig, capsys)
    _rerun(rig, monkeypatch, "config.json", _other_inputs)
    doc = json.loads(p.read_text(encoding="utf-8"))
    doc["source"] = CLI._official(rig)["link"]
    doc["inputs"]["files"] = json.loads(
        (rig / P.ROOT / RID / "config.json").read_bytes()
    )["inputs"]
    p.write_bytes(RC.dump(doc))
    rec = _checked(rig, capsys, hid)
    assert (rec["status"], rec["problems"]) == (
        "MISMATCH",
        ["출처 설정 입력 ≠ 연구 고정값"],
    )


def test_check_flags_independent_seal_differs(rig, capsys, monkeypatch):
    """독립 계산 쪽 봉인 확인값이 공식 설정과 다르면 그 사유 하나(값 대조는 그대로)."""
    hid, _p = _built(rig, capsys)
    orig = HC.compute

    def other(base):
        out = orig(base)
        return {**out, "seal": {**out["seal"], "member_dates": 1}}

    monkeypatch.setattr(HC, "compute", other)
    rec = _checked(rig, capsys, hid)
    assert (rec["status"], rec["problems"]) == ("MISMATCH", ["봉인 확인값"])


def test_built_record_marks_code_same_only_where_official_config_matches(rig, capsys):
    hid, p = _built(rig, capsys)
    code = json.loads(p.read_text(encoding="utf-8"))["code"]
    assert [k for k, v in code.items() if v[1]] == ["app/drawdown_entry/sample.py"]
    assert _checked(rig, capsys, hid, code=0)["status"] == "MATCH"


# ── 출처 조건 표(검증자 r2 F5) — 만들기(`horizon.source`)와 독립 대조(`_official` · `_fields`)가 같은 경우를 거절 ──
def _vr_path(rig) -> Path:
    return rig / P.ROOT / "verify_y.json"


def _vr_append(rig, mp) -> None:
    p = _vr_path(rig)
    p.write_bytes(p.read_bytes() + b"\n")


def _vr_link(rig, mp) -> None:
    p = _vr_path(rig)
    real = rig / "elsewhere_verify.json"
    real.write_bytes(p.read_bytes())
    p.unlink()
    p.symlink_to(real)


def _vr_unregistered(rig, mp) -> None:
    """검증자 r2 재현: 검산 기록을 문제 있는 내용으로 바꾸고 다시 등록하지 않음(해시 다름 · problems 오류)."""
    d = rig / P.ROOT / RID
    run_b = (d / "run.json").read_bytes()
    n = len(json.loads((d / "days.json").read_bytes())["rows"])
    rec = verify_rec(_sha(run_b), json.loads(run_b)["files"], n, problems=["x"])
    _vr_path(rig).write_bytes(RC.dump(rec))


def _vr_kw(**kw):
    return lambda rig, mp: _reverify(rig, mp, **kw)


def _vr_list(rig, mp) -> None:
    _vr_path(rig).write_bytes(b"[]")
    mp.setitem(P.SCREEN_REF, "verify_sha256", _sha(b"[]"))


def _vr_files(rig, mp) -> None:
    run_b = (rig / P.ROOT / RID / "run.json").read_bytes()
    files = {**json.loads(run_b)["files"], "days.json": "0" * 64}
    _reverify(rig, mp, files={"run.json": _sha(run_b), **files})


def _vr_days_float(rig, mp) -> None:
    n = len(json.loads((rig / P.ROOT / RID / "days.json").read_bytes())["rows"])
    _reverify(rig, mp, days=float(n))


def _anchor(rig, mp) -> None:
    mp.setitem(P.RUN_ANCHOR, "run_json_sha256", "0" * 64)


def _screen(rig, mp) -> None:
    mp.setitem(P.SCREEN_REF, "result_sha256", "0" * 64)


def _out_bytes(rig, mp) -> None:
    p = rig / P.ROOT / RID / "result.json"
    p.write_bytes(p.read_bytes() + b"\n")


def _two_runs(rig, mp) -> None:
    (rig / P.ROOT / "20261202T000000Z_cccccccc").mkdir()


V_REG = "출처 검산 기록이 보통 파일이 아니거나 등록 해시와 다름"
V_KEYS = "출처 검산 기록 칸 다름: "
SOURCE_CASES = [
    ("검산 바이트", _vr_append, V_REG),
    ("검산 연결", _vr_link, V_REG),
    ("검산 문제 미등록", _vr_unregistered, V_REG),
    ("검산 문제", _vr_kw(problems=["x"]), V_KEYS + "['problems']"),
    ("검산 오류", _vr_kw(error="x"), V_KEYS + "['error']"),
    ("검산 상태", _vr_kw(status="MISMATCH"), V_KEYS + "['status']"),
    ("검산 꼴", _vr_kw(schema="x"), V_KEYS + "['schema']"),
    ("검산 실행", _vr_kw(run="x"), V_KEYS + "['run']"),
    ("검산 증명 파일", _vr_files, V_KEYS + "['files']"),
    ("검산 날 수 실수", _vr_days_float, V_KEYS + "['days']"),
    ("검산 칸 묶음 아님", _vr_list, V_KEYS + "['days', 'files', 'problems'"),
    ("검산 시각 미래", _vr_kw(at="2999-01-01T00:00:00.000000Z"), "출처 검산 시각"),
    ("검산 시각 꼴", _vr_kw(at="2026-12-01T00:00:01Z"), "출처 검산 시각"),
    ("실행 고정값", _anchor, "실행 고정값"),
    ("화면 참조", _screen, "화면 연구판 참조"),
    (
        "설정 입력",
        lambda rig, mp: _rerun(rig, mp, "config.json", _other_inputs),
        "출처 설정 입력이 연구 고정값과 다름",
    ),
    ("산출물 바이트", _out_bytes, "기록 해시 다름: result.json"),
    ("실행 폴더 둘", _two_runs, "공식 실행 폴더가 하나가 아님"),
    # 검증자 r2 독립 검토: 봉인값 자료형(만들기도 대조처럼 자료형까지) · 꼴이 다른 기록(확인 필요 예외로)
    (
        "설정 봉인 실수",
        lambda rig, mp: _rerun(
            rig, mp, "config.json", lambda c: _float_first_int(c["sealed"])
        ),
        "봉인 확인값이 출처 실행 설정과 다름",
    ),
    (
        "빈 실행 고정값",
        lambda rig, mp: mp.setattr(P, "RUN_ANCHOR", {}),
        "출처 기록 꼴이 다름(KeyError)",
    ),
]
IDS = [c[0] for c in SOURCE_CASES]
RUN_READ = {"산출물 바이트", "실행 폴더 둘"}
ODD = {
    "빈 실행 고정값": "KeyError"
}  # 대조 = 예외 사유 기록(CHECK_REQUIRED · 문제 목록 없음)


@pytest.mark.parametrize("case,edit,why", SOURCE_CASES, ids=IDS)
def test_build_refuses_source_the_check_refuses(
    rig, capsys, monkeypatch, case, edit, why
):
    """만들기 = 계산 전에 멈춤 · 기록 0개 · 사유(검증자 r2 F5 · 'build OK · check MISMATCH' 불일치 없음)."""
    edit(rig, monkeypatch)
    assert CLI.main(["build"], base=rig) == 2
    assert why in _last(capsys)["error"]
    assert not list((rig / H.ROOT).glob("*/horizon.json"))


@pytest.mark.parametrize("case,edit,why", SOURCE_CASES, ids=IDS)
def test_check_refuses_the_same_source_cases(rig, capsys, monkeypatch, case, edit, why):
    """같은 손상을 정상 기록을 만든 뒤에 넣으면 독립 대조도 MATCH 를 내지 않는다(표 양쪽 = 같은 경우)."""
    hid, _p = _built(rig, capsys)
    edit(rig, monkeypatch)
    rec = _checked(rig, capsys, hid)
    if case in RUN_READ:  # 공식 읽는 곳에서 멈춤 = 사유 문장
        assert (rec["status"], rec["problems"]) == ("CHECK_REQUIRED", [])
        assert why in rec["error"]
    elif case in ODD:
        assert (rec["status"], rec["problems"]) == ("CHECK_REQUIRED", [])
        assert ODD[case] in rec["error"]
    else:  # 나머지 = 칸 대조 사유 목록(예외로 끝나지 않음)
        assert rec["status"] == "MISMATCH" and rec["problems"]
        assert rec["error"] is None
