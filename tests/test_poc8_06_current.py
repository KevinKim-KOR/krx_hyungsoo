"""POC8-06 화면 공통 근거 한 벌(`app/drawdown_entry/current.py`) · 응답 연결 시험(PLAN §6 · §9 AC4 백엔드).

라이브 DB · 실제 연구 기록을 열지 않는다: 시장 DB = 아침 기준 시험의 합성 DB(+ 코스피 모양만 다시 씀) ·
연구판 = 합성 자료(`tests/_poc8_06_fixture.make`)로 계산한 결과를 임시 폴더에 쓰고 해시로 등록한 참조.
"""

from __future__ import annotations

import copy
import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import api_weekly_review as W
from app import market_evidence as ME
from app import pc_morning_basis as mb
from app.drawdown_entry import current as DE
from app.drawdown_entry import current_text as DT
from app.drawdown_entry import horizon as H
from app.drawdown_entry import ledger as LG
from app.drawdown_entry import protocol as P
from app.drawdown_entry import report as R
from app.drawdown_entry import study as ST
from app.grid_paper import records as RC
from app import market_benchmark_store as MBS
from app.market_benchmark_store import KOSPI_SOURCE, upsert_benchmark_prices
from app.weekly_review_answers import parse_question
from app.weekly_review_text import DRAWDOWN_HEAD
from tests import _poc8_06_fixture as F
from tests.test_poc6_29_morning_basis import _seed, _weekdays
from tests.test_poc6_32_weekly_review import client  # noqa: F401 — 주간 경로 장치

NOW = datetime(
    2026, 10, 30, 0, 30, tzinfo=timezone.utc
)  # 10/30 09:30 KST → 기대 J 10/29
J = "2026-10-29"
# 합성 코스피 저장 시각(고정) = J 다음 날 09:00 KST · 조회 시각(NOW) 30분 전 — 실제 KRX 행처럼 그날이 끝난 뒤 ·
# 조회 전에 받은 확정 종가(판정 Q2 · 검증자 r2 F4 · 저장 시각을 실제 시계로 두면 조회 시각 뒤에 받은 행이 된다)
SAVED = "2026-10-30T00:00:00Z"
RID = "20261201T000000Z_aaaaaaaa"
# 합성 검산 · 보완 대조 기록 시각 = 조회 시각(NOW) 20분 전(검증자 r2 독립 검토: 기록 시각도 조회 시각과 같은 규칙)
VR_AT, CK_AT = "2026-10-30T00:10:01Z", "2026-10-30T00:10:03.000000Z"
HID, H2, H3 = (f"20261201T000001Z_{c * 8}" for c in "cde")  # 보완 집계 기록 ID
FIX = json.loads(
    (Path(__file__).parent / "fixtures" / "poc6_32_weekly_1116.json").read_text(
        encoding="utf-8"
    )
)
NONE_LAST = {"status": "none", "message": "이 화면에서 저장한 기록 없음"}


@lru_cache(maxsize=1)
def _result_json() -> str:
    """합성 자료 연구 결과(실행 쪽과 같은 꼴 · 실자료 아님) — 한 번만 계산."""
    days, res = ST.compute(F.make(7))
    body = {"schema": P.SCHEMA["result"], "run": RID, **res}
    body["first_page"] = R.first_page(res)
    return json.dumps(R.plain(body), ensure_ascii=False, allow_nan=False)


def result() -> dict:
    return json.loads(_result_json())


def _h(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def write_research(
    root: Path,
    res: dict | None = None,
    status: str = "MATCH",
    run_kw: dict | None = None,
    vr_kw: dict | None = None,
) -> dict:
    """공식 실행 꼴 연구판(result · run.json · 검산 기록)을 쓰고 실행 고정값을 그 run.json 으로 맞춘 뒤
    화면 참조(실행 ID · 결과 해시 · 검산 기록 해시)를 돌려준다. 실행 고정값 = `env` 가 바꿔 둔 P.RUN_ANCHOR."""
    base = root / P.ROOT
    (base / RID).mkdir(parents=True, exist_ok=True)
    raw = json.dumps(result() if res is None else res, ensure_ascii=False).encode()
    (base / RID / "result.json").write_bytes(raw)
    files = {"config.json": "c" * 64, "days.json": "d" * 64, "report.md": "e" * 64}
    files["result.json"] = _h(raw)
    run = {"schema": P.SCHEMA["run"], "id": RID, "status": "OK", "files": files}
    run.update(run_kw or {})
    run_b = json.dumps(run).encode()
    (base / RID / "run.json").write_bytes(run_b)
    P.RUN_ANCHOR = {"run": RID, "run_json_sha256": _h(run_b)}
    rec = {"schema": P.SCHEMA["verify"], "id": "20261201T000001Z_ffffffff"}
    rec.update(status=status, run=RID, days=303)
    rec.update(files={"run.json": _h(run_b), **run["files"]}, problems=[], error=None)
    rec["at"] = VR_AT  # 조회 시각(NOW) 전 — 화면은 검산 시각 ≤ 조회 시각만 읽음
    rb = json.dumps({**rec, **(vr_kw or {})}).encode()
    (base / "verify_x.json").write_bytes(rb)
    return {
        "run": RID,
        "result_sha256": _h(raw),
        "verify": "verify_x.json",
        "verify_sha256": _h(rb),
    }


@lru_cache(maxsize=1)
def _horizon_json() -> str:
    """합성 자료 보완 집계(실행 쪽 horizon 함수 · 연구 결과와 같은 합성 자료) — 한 번만 계산."""
    s, raw, _c = ST.pre(F.make(7))
    win = LG.windows(s, raw)
    body = {
        "events": H.event_summary(s, H.event_paths(s)),
        "ledger": H.ledger_summary(win, H.ledger_paths(win, raw)),
    }
    return json.dumps(R.plain(body), ensure_ascii=False, allow_nan=False)


def _horizon_body() -> dict:
    return json.loads(_horizon_json())


def write_horizon(
    root: Path,
    ref: dict,
    hid: str = HID,
    check: str = "MATCH",
    check_horizon: str | None = None,
    doc: dict | None = None,
    check_kw: dict | None = None,
    src_kw: dict | None = None,
) -> dict:
    """보완 기록 · 대조 기록을 쓰고 화면 참조(기록 ID · 해시 · 대조 기록 · 해시)를 돌려준다.

    출처 = 지금 연구판(검산 기록이 증명한 run.json · 산출물 해시 · 검산 기록 이름 · 해시) — 실제 기록 꼴."""
    top = root / H.ROOT
    (top / hid).mkdir(parents=True, exist_ok=True)
    base = root / P.ROOT
    fs = json.loads((base / ref["verify"]).read_bytes())["files"]
    src = {"run": ref["run"], "run_json_sha256": fs["run.json"]}
    src.update(config_sha256=fs["config.json"], days_sha256=fs["days.json"])
    src.update(result_sha256=fs["result.json"], verify=ref["verify"])
    src["verify_sha256"] = ref["verify_sha256"]
    src.update(src_kw or {})
    body = {"schema": H.SCHEMA["horizon"], "id": hid, "kind": H.KIND, "source": src}
    body.update(reconcile={"status": "MATCH"}, **_horizon_body())
    body.update(doc or {})
    raw = json.dumps(body, ensure_ascii=False).encode()
    (top / hid / "horizon.json").write_bytes(raw)
    sha = hashlib.sha256(raw).hexdigest()
    rec = {"schema": H.SCHEMA["check"], "id": "20261201T000002Z_ffffffff"}
    rec.update(status=check, horizon=check_horizon or hid, horizon_sha256=sha)
    rec.update(problems=[], error=None, at=CK_AT)
    rb = json.dumps({**rec, **(check_kw or {})}).encode()
    (top / f"check_{hid}.json").write_bytes(rb)
    return {
        "id": hid,
        "sha256": sha,
        "check": f"check_{hid}.json",
        "check_sha256": hashlib.sha256(rb).hexdigest(),
    }


def kospi(db: Path, last: float, five_ago: float, peak: float = 10000.0) -> None:
    """J 까지 60거래일 이상 · 고점 `peak` → J 값 `last` · 5거래일 전 `five_ago`(나머지는 고점과 J 사이)."""
    days = _weekdays("2026-06-01", J)
    vals = {}
    for i, d in enumerate(days):
        vals[d] = peak if i == len(days) - 40 else peak * 0.95
    vals[days[-6]] = five_ago
    vals[J] = last
    upsert_benchmark_prices(
        benchmark_id="KOSPI",
        benchmark_name="KOSPI",
        rows=sorted(vals.items()),
        source=KOSPI_SOURCE,
        db_path=db,
    )


@pytest.fixture
def env(tmp_path, monkeypatch):
    """합성 시장 DB(약세 모양 · 코스피 저장 시각 = SAVED) · 연구판 · 작업 폴더 = 임시 뿌리(화면 연구판 기본 읽기 경로)."""
    monkeypatch.setattr(MBS, "_utcnow_iso", lambda: SAVED)
    db = _seed(tmp_path)
    kospi(db, 8500.0, 8800.0)
    root = tmp_path / "root"
    monkeypatch.setattr(
        P, "RUN_ANCHOR", {}
    )  # write_research 가 그 run.json 으로 다시 맞춤(끝나면 되돌림)
    ref = write_research(root)
    monkeypatch.setattr(P, "SCREEN_REF", ref)
    monkeypatch.setattr(DE, "HORIZON_REF", write_horizon(root, ref))
    monkeypatch.chdir(root)
    return {"db": db, "root": root, "ref": ref, "cal": tmp_path / "no_calendar"}


def de(env, expected=J, **kw):
    return DE.build(env["db"], expected, NOW, root=env["root"], **kw)


# ── 상황 · 상태 ─────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    "last,five,sit,status",
    [
        (8500.0, 8800.0, "weak", "ok"),
        (8500.0, 8400.0, "nonweak", "ok"),
        (9500.0, 9600.0, "out", "out_of_scope"),
        (9000.0, 9100.0, "weak", "ok"),  # 10·k = 9·H60 경계 = 범위 안
    ],
)
def test_situation_uses_research_integer_rule(env, last, five, sit, status):
    kospi(env["db"], last, five)
    got = de(env)
    assert (got["j"], got["situation"], got["status"]) == (J, sit, status)
    assert got["market"]["h60_day"] < J and got["kospi"]["n"] == P.PEAK_DAYS
    if status == "out_of_scope":
        assert (
            "events" not in got
            and "ledger" not in got
            and got["flip"] == DE.FLIP["out"]
        )


def test_values_come_from_the_research_record(env):
    got, res = de(env), result()
    f = res["freq"]["weak"]["ranges"]["all"]
    assert got["sample"] == {"days": f["n"], "clusters": f["clusters"]}
    assert [e["rate"] for e in got["events"]] == [
        DE.rate(f[k], f["n"]) for k in ("a", "b", "both")
    ]
    assert got["events"][2]["ml"] is None  # 동시 발생 = ML 칸 없음
    g = res["ledger"]["summary"]["weak"]["all"]
    assert got["ledger"]["days"] == g["n"]
    assert [r["key"] for r in got["ledger"]["rows"]] == list(P.CHOICES)
    assert got["research"]["run"] == RID and got["research_reason"] is None


def test_expected_day_missing_shows_previous_day_values_as_check_required(env):
    got = de(env, expected="2026-10-30")  # 코스피 10/30 행 없음
    assert got["status"] == "check_required" and got["previous"] is True
    assert (got["expected_j"], got["j"]) == ("2026-10-30", J)
    assert got["reason"] == "코스피 확정 종가 미수신"
    assert got["events"]  # 이전 기준일 값은 기준일과 함께 남김
    assert "확인 필요(기대 10/30 · 코스피 확정 종가 미수신)" in DE.copy_items(got)[0]


def test_window_too_short_is_check_required_without_values(env, tmp_path):
    (tmp_path / "short").mkdir()
    db = _seed(tmp_path / "short")  # 코스피 9/1 ~ 10/29 = 60거래일 미만
    got = DE.build(db, J, NOW, root=env["root"])
    assert got["status"] == "check_required" and got["j"] is None
    assert got["reason"] == "코스피 60거래일 창 확인 불가"
    assert DE.copy_items(got) == ["확인 필요: 코스피 60거래일 창 확인 불가"]


@pytest.mark.parametrize(
    "case,why",
    [
        ("unregistered", "연구판 미등록"),
        ("missing", "연구 기록 없음"),
        ("result_changed", "연구 결과 해시 다름"),
        ("verify_changed", "검산 기록 해시 다름"),
        ("not_match", "검산 일치 기록 아님"),
        ("bad_json", "연구 기록 형식 오류"),
    ],
)
def test_no_research_keeps_market_position_only(env, case, why):
    ref = dict(env["ref"])
    base = env["root"] / P.ROOT
    if case == "unregistered":
        ref = {}
    elif case == "missing":
        (base / RID / "result.json").unlink()
    elif case == "result_changed":
        (base / RID / "result.json").write_bytes(b'{"run": "x"}')
    elif case == "verify_changed":
        (base / "verify_x.json").write_bytes(b'{"status": "MATCH"}')
    elif case == "not_match":
        ref = write_research(env["root"], status="MISMATCH")
    elif case == "bad_json":
        raw = b"{not json"
        (base / RID / "result.json").write_bytes(raw)
        ref["result_sha256"] = hashlib.sha256(raw).hexdigest()
    got = de(env, ref=ref)
    assert got["status"] == "no_research" and got["research_reason"] == why
    assert got["situation"] == "weak" and got["market"]["h60_text"] == "-15.00%"
    assert "events" not in got and "ledger" not in got and "shares" not in got
    assert DE.copy_items(got)[-1] == f"연구 근거 확인 필요: {why}"


# ── 연구판 증명 사슬(판정 §4 · 검증자 r1 F3) — 한 고리만 어긋남 × 나머지 정상 ─────────────────────
def test_research_rejects_result_the_verify_record_did_not_prove(env):
    """검증자 r1 F3 재현: 검산 뒤 결과의 일괄 평균 수익률을 50% 로 바꾸고 화면 참조 해시만 새로 등록 → 연구 값 안 씀."""
    res = result()
    res["ledger"]["summary"]["weak"]["all"]["lump"]["ret"] = "1/2"
    raw = json.dumps(res, ensure_ascii=False).encode()
    (env["root"] / P.ROOT / RID / "result.json").write_bytes(raw)
    got = de(env, ref={**env["ref"], "result_sha256": _h(raw)})
    assert (got["status"], got["research_reason"]) == (
        "no_research",
        "검산 일치 기록 아님",
    )
    assert "ledger" not in got and "view" in got


def _rewrite_verify(env, **kw) -> dict:
    """검산 기록 칸을 바꿔 다시 쓰고 그 해시로 다시 등록한 화면 참조."""
    p = env["root"] / P.ROOT / "verify_x.json"
    rec = {**json.loads(p.read_bytes()), **kw}
    rb = json.dumps(rec).encode()
    p.write_bytes(rb)
    return {**env["ref"], "verify_sha256": _h(rb)}


NO_MATCH = "검산 일치 기록 아님"
VR_LATE = "검산 기록 시각이 없거나 조회 시각 뒤"
AFTER_NOW = "2026-10-30T00:30:00.000001Z"  # 조회 시각(NOW) 1마이크로초 뒤


@pytest.mark.parametrize(
    "case,why",
    [
        ("vr_problems", NO_MATCH),
        ("vr_error", NO_MATCH),
        ("vr_schema", NO_MATCH),
        ("vr_run", NO_MATCH),
        ("vr_files_result", NO_MATCH),
        ("vr_files_run", NO_MATCH),
        ("vr_files_extra", NO_MATCH),
        ("run_status", NO_MATCH),
        ("run_schema", NO_MATCH),
        ("run_id", NO_MATCH),
        ("run_files_result", NO_MATCH),
        ("run_reanchored", NO_MATCH),
        ("anchor_hash", "공식 실행 고정값 다름"),
        ("anchor_run", "공식 실행 고정값 다름"),
        ("run_missing", "연구 기록 없음"),
        ("run_bad_json", "연구 기록 형식 오류"),
        ("vr_dup_key", "연구 기록 형식 오류"),
        ("vr_at_after", VR_LATE),
        ("vr_at_none", VR_LATE),
        ("vr_at_no_tz", VR_LATE),
        ("res_run", NO_MATCH),
        ("run_files_self", NO_MATCH),
        ("run_files_extra", NO_MATCH),
        ("run_extra_key", NO_MATCH),
        ("run_files_extra_proved", NO_MATCH),
    ],
)
def test_research_needs_every_link_of_the_proof_chain(env, case, why):
    """화면 참조 → 실행 고정값(run.json) → 검산 기록(MATCH · 문제 0 · 오류 없음 · 증명 파일) → result 해시."""
    base, ref = env["root"] / P.ROOT, env["ref"]
    fs = json.loads((base / "verify_x.json").read_bytes())["files"]
    if case == "vr_problems":
        ref = _rewrite_verify(env, problems=["x"])
    elif case == "vr_error":
        ref = _rewrite_verify(env, error="x")
    elif case == "vr_schema":
        ref = _rewrite_verify(env, schema="x")
    elif case == "vr_run":
        ref = _rewrite_verify(env, run="x")
    elif case == "vr_files_result":
        ref = _rewrite_verify(env, files={**fs, "result.json": "0" * 64})
    elif case == "vr_files_run":
        ref = _rewrite_verify(env, files={**fs, "run.json": "0" * 64})
    elif case == "vr_files_extra":
        ref = _rewrite_verify(env, files={**fs, "x.json": "0" * 64})
    elif case.startswith("vr_at_"):
        at = {"vr_at_after": AFTER_NOW, "vr_at_none": None}
        ref = _rewrite_verify(env, at=at.get(case, "2026-10-30 09:00:00"))
    elif case in ("run_files_self", "run_files_extra", "run_extra_key"):
        # run.json 만 바꾸고 실행 고정값만 다시 등록 · 검산 기록 · 화면 참조는 그대로
        p = base / RID / "run.json"
        old = p.read_bytes()
        run = json.loads(old)
        if case == "run_files_self":  # 자기 files 에 검산이 증명한 옛 run.json 해시
            run["files"]["run.json"] = _h(old)
        elif case == "run_files_extra":
            run["files"]["x.json"] = "0" * 64
        else:
            run["note"] = "x"
        p.write_bytes(json.dumps(run).encode())
        P.RUN_ANCHOR = {"run": RID, "run_json_sha256": _h(p.read_bytes())}
    elif case.startswith("run_") and case not in ("run_missing", "run_bad_json"):
        kw = {"run_status": {"status": "FAILED"}, "run_schema": {"schema": "x"}}
        kw["run_id"] = {"id": "x"}
        files = {k: v for k, v in fs.items() if k != "run.json"}
        kw["run_files_result"] = {"files": {**files, "result.json": "0" * 64}}
        kw["run_reanchored"] = {"files": {**files, "report.md": "0" * 64}}
        # 산출물 이름이 하나 더 · 검산 기록도 그 이름까지 증명(산출물 이름 = OUT 검사만 잡음)
        kw["run_files_extra_proved"] = {"files": {**files, "x.json": "0" * 64}}
        ref = write_research(env["root"], run_kw=kw[case])
        if case == "run_reanchored":
            # run.json · 고정값만 새로 · 검산 기록은 앞 run.json 증명 그대로
            vb = (base / "verify_x.json").read_bytes()
            rec = json.loads(vb)
            rec["files"] = {**rec["files"], "run.json": fs["run.json"]}
            ref = _rewrite_verify(env, **rec)
    elif case == "anchor_hash":
        P.RUN_ANCHOR = {**P.RUN_ANCHOR, "run_json_sha256": "0" * 64}
    elif case == "anchor_run":
        P.RUN_ANCHOR = {**P.RUN_ANCHOR, "run": "x"}
    elif case == "run_missing":
        (base / RID / "run.json").unlink()
    elif case == "res_run":
        # 다른 실행의 결과 · 사슬(run.json · 검산 기록)은 그 결과 해시로 맞춤
        ref = write_research(env["root"], res={**result(), "run": "x"})
    elif case == "run_bad_json":
        (base / RID / "run.json").write_bytes(b"{x")
        P.RUN_ANCHOR = {"run": RID, "run_json_sha256": _h(b"{x")}
    else:
        p = base / "verify_x.json"
        rb = p.read_bytes()[:-1] + b', "status": "MATCH"}'
        p.write_bytes(rb)
        ref = {**ref, "verify_sha256": _h(rb)}
    got = de(env, ref=ref)
    assert (got["status"], got["research_reason"]) == ("no_research", why)
    assert got["market"]["h60_text"] == "-15.00%" and "ledger" not in got


def test_hold_keeps_values_but_marks_check_required(env):
    got = de(env, hold="후보 가격 10/29 마감 여부 확인 불가")
    assert got["status"] == "check_required" and got["previous"] is False
    assert got["reason"] == "후보 가격 10/29 마감 여부 확인 불가" and got["events"]


def test_read_failure_is_this_field_only(env, monkeypatch):
    def boom(db):
        raise OSError("x")

    monkeypatch.setattr(DE, "kospi_rows", boom)
    got = de(env)
    assert got["status"] == "check_required" and got["j"] is None
    assert got["reason"] == "하락 점검 근거를 읽지 못함(OSError)"
    assert len(got["fingerprint"]) == 16


# ── ML 표시(연구 조건 1 ~ 5 + 지금 조건 6 ~ 8) ─────────────────────────────────────────────
def _ml_ready(res: dict, x1=(-0.5, 0.0), x2=(-0.3, 0.1)) -> dict:
    for ev in P.EVENTS:
        m = res["ml"]["weak"][ev]
        for c in m["conditions"]:
            c.update(ok=True, why=None)
        m["train_range"].update(x1=list(x1), x2=list(x2))
        for b in m["ranges"]["all"]["bins"]:
            b.update(n=10, pos=3, clusters=3, gap=0.01)
    return res


def test_ml_shown_only_when_all_conditions_and_same_bin_evidence(env):
    ref = write_research(env["root"], _ml_ready(result()))
    got = de(env, ref=ref)
    a = got["events"][0]["ml"]
    assert a["shown"] is True and a["text"].endswith("%") and a["why"] is None
    assert a["same"] == "같은 확률대 실제 발생 30.0% (3/10일 · 3묶음)"
    assert "ML " + a["text"] + "(전향 미확인 · " in DE.copy_items(got)[3]


@pytest.mark.parametrize(
    "change,why",
    [
        ("condition", None),  # 연구 조건 미충족 사유(첫 미충족)
        ("x_range", "과거 입력 범위 밖"),
        ("bin_clusters", "같은 확률대 과거 근거 부족"),
        ("bin_gap", "같은 확률대 과거 근거 부족"),
    ],
)
def test_ml_hidden_with_reason_never_as_number(env, change, why):
    res = _ml_ready(result())
    m = res["ml"]["weak"]["a"]
    if change == "condition":
        m["conditions"][3].update(ok=False, why=list(R.WHY)[0])
        why = R.WHY[list(R.WHY)[0]]
    elif change == "x_range":
        m["train_range"]["x1"] = [-0.12, -0.10]  # 지금 x1 = −15%
    elif change == "bin_clusters":
        for b in m["ranges"]["all"]["bins"]:
            b["clusters"] = 1
    else:
        for b in m["ranges"]["all"]["bins"]:
            b["gap"] = 0.2
    got = de(env, ref=write_research(env["root"], res))
    a = got["events"][0]["ml"]
    assert a == {"shown": False, "text": "미확인", "why": why}
    assert f" · ML 미확인({why})" in DE.copy_items(got)[3]
    # 첫 화면 = 목표별 쉬운 말(수익 발생은 표시 허용 · 추가 하락만 미표시)
    ml = _sec(got, "ml")
    assert ml["head"] == "ML 예측:"
    assert ml["lines"][1] == f"추가 하락 위험 · {DT.ML_PLAIN[why]}"


def test_ml_not_applied_on_or_before_training_end(env, tmp_path):
    (tmp_path / "old").mkdir()
    db = _seed(tmp_path / "old", kospi_last="2026-09-21")
    days = _weekdays("2026-06-01", "2026-09-21")
    top = len(days) - 40
    rows = [(d, 10000.0 if i == top else 9500.0) for i, d in enumerate(days)]
    rows[-1], rows[-6] = (days[-1], 8500.0), (days[-6], 8800.0)
    upsert_benchmark_prices(
        benchmark_id="KOSPI",
        benchmark_name="KOSPI",
        rows=rows,
        source=KOSPI_SOURCE,
        db_path=db,
    )
    ref = write_research(env["root"], _ml_ready(result()))
    got = DE.build(db, P.TRAIN_END, NOW, root=env["root"], ref=ref)
    assert got["j"] == P.TRAIN_END
    assert {e["ml"]["why"] for e in got["events"][:2]} == {"학습 끝 전 기준일"}
    assert got["ml_note"] == "ML 추정 미확인 · 학습 끝 전 기준일"
    assert _sec(got, "ml") == {
        "key": "ml",
        "head": "ML 예측:",
        "text": " 기준일이 학습 기간 안이라 예측을 쓰지 않음.",
        "lines": [],
        "table": None,
        "note": None,
    }


# ── 같은 입력 = 같은 칸 · 지문 ───────────────────────────────────────────────────────
def test_same_inputs_same_field_and_corrected_same_day_value_changes_fingerprint(env):
    a, b = de(env), de(env)
    assert a == b and len(a["fingerprint"]) == 16
    kospi(env["db"], 8501.0, 8800.0)  # 같은 날짜 값 정정
    c = de(env)
    assert c["j"] == a["j"] and c["fingerprint"] != a["fingerprint"]
    d = de(env, ref=write_research(env["root"], _ml_ready(result())))
    assert d["fingerprint"] != c["fingerprint"]  # 연구판이 다르면 다름


def test_shares_need_raw_price_evidence(env):
    got = de(env)
    assert got["shares"]["status"] == "check_required"
    assert got["shares"]["text"] == "주수 확인 필요"
    assert not any("첫 매수 주수" in x for x in DE.copy_items(got))


def test_shares_ok_when_j_row_matches_raw_evidence(env, monkeypatch):
    """판정 Q5 정상 경로 — J 행이 마감 뒤 저장이고 가격 근거 기록과 네 값이 같으면 주수(비용 포함 · 정수)."""
    vals = (34100.0, 34300.0, 33900.0, 34000.0)
    con = sqlite3.connect(env["db"])
    con.execute(
        "UPDATE etf_daily_price SET open=?, high=?, low=?, close=?, fetched_at=?"
        " WHERE ticker='069500' AND date=?",
        (*vals, "2026-10-29T07:00:00Z", J),
    )
    con.commit()
    con.close()
    ev = SimpleNamespace(source="TEST", rows={J: vals})
    monkeypatch.setattr(RC, "load_evidence", lambda root, now: ([ev], []))
    got = de(env)
    sh = got["shares"]
    # 100만 원 · 20만 원 · 10만 원 ÷ (34,000원 × 1.002) 버림 = 29 · 5 · 2
    assert (sh["status"], sh["lump"], sh["split5"], sh["split10"]) == ("ok", 29, 5, 2)
    assert sh["text"] == "일괄 29주 · 5분할 5주 · 10분할 2주(10/29 원가격 34,000원)"
    assert sh["through"] == J
    want = "모의 100만 원 지금 첫 매수 주수(비용 포함): " + sh["text"]
    assert want in DE.copy_items(got)
    assert not any("지금 주수:" in x for s in got["detail"] for x in s["lines"])
    # 첫 매수 주수는 첫 화면이 아니라 상세(카드 · 설계 AC5 V3 §2)
    assert "첫 매수" not in json.dumps(got["view"], ensure_ascii=False)
    # 한 값이라도 다르면 확인 필요(근거와 같은 행만)
    bad = SimpleNamespace(source="TEST", rows={J: (*vals[:3], 34005.0)})
    monkeypatch.setattr(RC, "load_evidence", lambda root, now: ([bad], []))
    assert de(env)["shares"]["status"] == "check_required"
    # J 행 받은 시각 = 그날 장 마감 뒤 · 조회 시각 전(`closed_row` · 코스피 행과 같은 조회 시각 상한 · 검증자 r2 F4)
    monkeypatch.setattr(RC, "load_evidence", lambda root, now: ([ev], []))
    assert de(env)["shares"]["status"] == "ok"
    for at in ("2026-10-30T00:31:00Z", "2026-10-29T06:00:00Z"):
        with sqlite3.connect(env["db"]) as con:
            con.execute(
                "UPDATE etf_daily_price SET fetched_at=? WHERE ticker='069500' AND date=?",
                (at, J),
            )
        assert de(env)["shares"]["status"] == "check_required", at


# ── 주간 기준일(판정 Q2) ─────────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    "state,want",
    [
        (
            {"intraday_count": 2, "after_close_count": 5},
            ("2026-10-28", "후보 기준일 10/29 장중 → 전 거래일", None),
        ),
        (
            {"intraday_count": 0, "after_close_count": 7, "unknown_count": 0},
            (J, None, None),
        ),
        (
            {"intraday_count": 0, "after_close_count": 6, "unknown_count": 1},
            (J, None, "후보 가격 10/29 마감 여부 확인 불가"),
        ),
        ({}, (J, None, "후보 가격 10/29 마감 여부 확인 불가")),
    ],
)
def test_weekly_basis_rule(state, want, tmp_path):
    got = DE.weekly_basis({"end_date": J, "price_state": state}, tmp_path / "no_cal")
    assert (got["expected"], got["note"], got["hold"]) == want


def test_weekly_basis_without_end_date_is_hold():
    assert DE.weekly_basis({})["hold"] == "후보 가격 기준일 없음"


# ── 응답 연결: 오늘(아침 기준 · 공통 근거 · 일일 복사) · 주간(같은 J 면 같은 칸) ───────────────────
def test_morning_basis_and_daily_copy_carry_the_same_field(env):
    body = mb.build_morning_basis(
        db_path=env["db"], now=NOW, evidence_root=env["root"] / "ev"
    )
    assert body["status"] == "ok" and body["expected_date"] == J
    got = body["drawdown_entry"]
    assert got == DE.build(env["db"], J, NOW) and got["status"] == "ok"
    out = ME.build_market_evidence(now=NOW, db_path=env["db"])
    assert out["fields"]["drawdown_entry"] == got
    assert (out["basis"]["drawdown_j"], out["basis"]["drawdown_fingerprint"]) == (
        J,
        got["fingerprint"],
    )
    block = "\n".join(DE.copy_lines(got)) + "\n"
    assert out["daily_text"].endswith("\n\n" + block)
    # 근거 줄(주간 시장 [근거 n] 이 쓰는 줄)에는 넣지 않음 — 한 응답에 J 둘 방지
    assert not any(DE.COPY_HEAD in i["text"] for i in out["evidence_items"])


def _weekly(mev: dict) -> dict:
    return W.assemble(
        summary=FIX["summary"],
        selected=None,
        exposure=None,
        exposure_error=False,
        last=NONE_LAST,
        generated_at="2026-10-30T09:30:00+09:00",
        market_evidence=mev,
    )


def test_weekly_same_j_same_field_and_numbers_continue(env):
    today = mb.build_morning_basis(
        db_path=env["db"], now=NOW, evidence_root=env["root"] / "ev"
    )["drawdown_entry"]
    summary = {"end_date": J, "price_state": {"after_close_count": 3}}
    mev = ME.build_market_evidence(
        now=NOW, db_path=env["db"], drawdown=DE.weekly_basis(summary)
    )
    r = _weekly(mev)
    assert r["drawdown_entry"] == today  # 같은 J · 같은 코스피 행 · 같은 연구판
    plain = copy.deepcopy(mev)
    del plain["fields"]["drawdown_entry"]
    r0 = _weekly(plain)
    assert r0["drawdown_entry"] is None and DE.COPY_HEAD not in r0["copy_text"]
    n0 = len(r0["evidence"])
    assert r["evidence"][:n0] == r0["evidence"]  # 기존 번호 · 글 그대로
    new = r["evidence"][n0:]
    assert [e["no"] for e in new] == list(range(n0 + 1, n0 + 1 + len(new)))
    assert [e["text"] for e in new] == DE.copy_items(today)
    assert all(e["group"] == "drawdown" and e["tickers"] == [] for e in new)
    assert r["answer_targets"] == r0["answer_targets"]  # ETF 관련 근거에 안 들어감
    text = r["copy_text"]
    assert text.index("[고른 ETF와 내 보유의 겹침") < text.index(DRAWDOWN_HEAD)
    assert text.index("[하락장 신규 진입 점검") < text.index("[답 형식")
    assert {e["no"] for e in new} <= parse_question(text)["valid"]  # AI 가 인용 가능


def test_weekly_intraday_uses_previous_trading_day(env):
    summary = {"end_date": J, "price_state": {"intraday_count": 1}}
    mev = ME.build_market_evidence(
        now=NOW, db_path=env["db"], drawdown=DE.weekly_basis(summary)
    )
    got = _weekly(mev)["drawdown_entry"]
    assert (got["expected_j"], got["j"], got["basis_note"]) == (
        "2026-10-28",
        "2026-10-28",
        "후보 기준일 10/29 장중 → 전 거래일",
    )
    assert DE.copy_items(got)[0].startswith(
        "기준일: 10/28 코스피 확정 종가(후보 기준일 10/29 장중 → 전 거래일) · 평가: KODEX 200"
    )


# ── 프런트 시험 고정 자료 = 서버 출력(합성 자료) ──────────────────────────────────────
FRONT = (
    Path(__file__).parent.parent / "frontend" / "lib" / "drawdownEntryTestFixtures.json"
)


def front_cases(env) -> dict:
    """화면 시험이 쓰는 사례 — 모두 `DE.build` 출력 그대로(저장 시각만 고정)."""
    kospi(env["db"], 8500.0, 8800.0)
    out = {"weak": de(env), "previous": de(env, expected="2026-10-30")}
    out["no_research"] = de(env, ref={})
    kospi(env["db"], 8500.0, 8400.0)
    out["nonweak"] = de(env)
    kospi(env["db"], 9500.0, 9600.0)
    out["out"] = de(env)
    kospi(env["db"], 8500.0, 8800.0)
    out["no_horizon"] = de(env, href={})
    ref = write_research(env["root"], _ml_ready(result()))
    out["ml_shown"] = de(env, ref=ref, href=write_horizon(env["root"], ref, hid=H3))
    return json.loads(json.dumps(out, ensure_ascii=False))


def test_front_fixture_matches_server_build(env, monkeypatch):
    monkeypatch.setattr(MBS, "_utcnow_iso", lambda: SAVED)
    got = front_cases(env)
    assert json.loads(FRONT.read_text(encoding="utf-8")) == got
    assert got["weak"]["status"] == "ok" and got["ml_shown"]["events"][0]["ml"]["shown"]
    assert {got[k]["status"] for k in ("previous", "no_research", "out")} == {
        "check_required",
        "no_research",
        "out_of_scope",
    }


def test_weekly_route_passes_weekly_basis(client):  # noqa: F811
    """주간 경로 = 후보 가격 기준일 규칙(`weekly_basis`)으로 공통 시장 근거를 만든다(오늘 기준 칸 그대로 아님)."""
    client.get("/weekly/etf-check")
    got = client.calls["mev"][0]["drawdown"]
    assert got == DE.weekly_basis(FIX["summary"]) and got["expected"]


# ── 실패 격리(이 칸만) · 상세 항목(PLAN §6-3 · 판정 Q7 · Q8) ───────────────────────────────
@pytest.mark.parametrize(
    "summary",
    [
        {"end_date": "2026-1x-29", "price_state": {"intraday_count": 1}},
        {"end_date": "2026-1x-29", "price_state": {"unknown_count": 1}},
        {"end_date": "2026-10-29", "price_state": "bad"},
    ],
)
def test_weekly_basis_failure_stays_in_this_field(env, summary):
    got = DE.weekly_basis(summary)
    assert got["expected"] is None and got["note"] is None
    assert got["hold"].startswith("후보 가격 기준일 확인 불가(")
    for b in (got, "not a dict"):
        de_ = DE.with_basis({"drawdown_entry": None, "x": 1}, env["db"], NOW, b)
        assert de_["x"] == 1 and de_["drawdown_entry"]["status"] == "check_required"


@pytest.mark.parametrize(
    "field",
    [
        {"j": J, "status": "ok", "market": None},
        {"j": J, "status": "ok", "market": {}, "situation_text": "x"},
        "not a dict",
    ],
)
def test_copy_failure_stays_in_this_block(field):
    want = "확인 필요: 하락 점검 복사 글을 만들지 못함("
    got = DE.copy_items(field)
    assert len(got) == 1 and got[0].startswith(want)
    assert DE.copy_lines(field) == [DE.COPY_HEAD, "- " + got[0]]


def test_detail_shows_bins_book_pairs_from_result(env):
    got = de(env)
    res = result()
    sec = {s["title"]: s["lines"] for s in got["detail"]}
    titles = [s["title"] for s in got["detail"]]
    assert titles == [
        "학습 · 평가 기간",
        "확률 비교(Brier · 낮을수록 좋음)",
        "확률 구간별 대조(시간순 시험 전체 · ML)",
        "ML 표시 조건 1 ~ 5(연구 때)",
        "100만 원 비교의 뜻",
        "방식 비교(같은 판단일 차이 · 반올림 전 · 자동 승자 없음)",
        "한계 · 불리했던 사례",
        "쓴 자료",
    ]
    ml = res["ml"]["weak"]
    bins = sec["확률 구간별 대조(시간순 시험 전체 · ML)"]
    assert len(bins) == 6
    for i, e in enumerate(("a", "b")):
        for k, b in enumerate(ml[e]["ranges"]["all"]["bins"]):
            line = bins[i * 3 + k]
            assert line.startswith(
                f"{R.EVN[e]} · {('0 ~ 1/3', '1/3 ~ 2/3', '2/3 ~ 1')[k]}: "
            )
            if b["n"]:
                gap = R.fix(Fraction(b["gap"]) * 100, 1, True)
                assert line.endswith(
                    f": 예측 평균 {DE.p1(b['mean'])} · 실제 {DE.rate(b['pos'], b['n'])}"
                    f" · {b['clusters']}묶음 · 예측 평균 − 실제 {gap}%p"
                )
            else:
                assert line.endswith("시험일 없음")
    g = res["ledger"]["summary"]["weak"]["all"]
    use = sec["100만 원 비교의 뜻"]
    assert use[-2] == "평균 매수 횟수: " + " · ".join(
        f"{R.CHN[c]} {R.fix(Fraction(g[c]['buys']), 2)}" for c in P.CHOICES
    )
    assert use[-1] == "모두 사용 · 현금 0원 · 0주 차수: " + " / ".join(
        f"{R.CHN[c]} {g[c]['all_used']} · {g[c]['cash_zero']} · {g[c]['zero_levels']}"
        for c in ("split5", "split10")
    )
    pp = res["ledger"]["pairs"]["weak"]
    lines = sec["방식 비교(같은 판단일 차이 · 반올림 전 · 자동 승자 없음)"]
    assert len(lines) == 2 * len(pp)
    for i, (key, p) in enumerate(pp.items()):
        x, y = key.split(":")
        r, m = p["days"]["ret"], p["days"]["mdd"]
        st = {"x": f"{R.CHN[x]} 앞섬", "y": f"{R.CHN[y]} 앞섬", "conflict": "엇갈림"}
        st.update(tie="동률", empty="표본 없음")
        names = (
            ("all", "전체"),
            ("A", "확인 A"),
            ("B", "확인 B"),
            ("cl", "묶음 같은 비중"),
        )
        assert lines[2 * i] == f"{R.CHN[x]} 대 {R.CHN[y]} · 기간별: " + " · ".join(
            f"{lab} {st[p['ranges'][k]['state']]}" for k, lab in names
        ) + (" · 묶음 부족" if p["verdict"] == "sample_short" else "")
        assert lines[2 * i + 1].endswith(
            f"순수익률 높음 {r[0]} · 같음 {r[1]} · 낮음 {r[2]}"
            f" / 최대낙폭 얕음 {m[0]} · 같음 {m[1]} · 깊음 {m[2]}"
        )
    lost = [
        x
        for x in sec["한계 · 불리했던 사례"]
        if x.startswith("100만 원 가장 많이 잃은 날")
    ]
    assert lost == [
        f"100만 원 가장 많이 잃은 날 · {R.CHN[c]}: {g[c]['worst'][0]}"
        f" {R.fix(Fraction(g[c]['worst'][1]), 0)}원"
        for c in ("lump", "wait", "split5", "split10")
    ]


def test_detail_book_keeps_all_used_cash_zero_zero_levels_order(env):
    """세 값이 서로 다를 때도 공식 보고서 4절 순서(모두 사용 · 현금 0원 · 0주 차수)."""
    res = result()
    g = res["ledger"]["summary"]["weak"]["all"]
    g["split5"].update(all_used=1, cash_zero=2, zero_levels=3)
    g["split10"].update(all_used=4, cash_zero=5, zero_levels=6)
    got = de(env, ref=write_research(env["root"], res))
    sec = {s["title"]: s["lines"] for s in got["detail"]}
    assert sec["100만 원 비교의 뜻"][-1] == (
        "모두 사용 · 현금 0원 · 0주 차수: 5분할 1 · 2 · 3 / 10분할 4 · 5 · 6"
    )


# ── 카드 첫 화면 구역(설계 AC5 V3 §2 · §3) ─────────────────────────────────────────────
KEYS = ["market", "entry", "method", "ml"]
PAIRS = ("split10:split5", "split5:lump", "split5:wait", "split10:lump", "split10:wait")
NEED3 = ["확인 필요"] * 3


def _sec(got: dict, key: str) -> dict:
    return next(x for x in got["view"] if x["key"] == key)


def _line(m: dict) -> str:
    return (
        f"최근 5거래일 {m['r5_text']} / 최근 20거래일 {m['r20_text']}"
        f" / 60거래일 고점 대비 {m['h60_text']}"
    )


def test_view_order_market_head_and_20_day_line(env):
    """순서 현재 시장 → 진입 판단 → 진입 방식 → ML · 20거래일 = J 종가 ÷ 20거래일 앞 종가 − 1(표시만)."""
    got = de(env)
    assert [x["key"] for x in got["view"]] == KEYS
    m = got["market"]
    assert m["r20_text"] == DT.p2(
        Fraction(850000, 950000) - 1, True
    )  # J 8500 · 앞 9500
    assert m["k20_day"] < J and m["k5_day"] > m["k20_day"]
    assert _sec(got, "market") == {
        "key": "market",
        "head": "현재 시장: 약세장",
        "text": "",
        "lines": [_line(m)],
        "table": None,
        "note": None,
    }
    assert "최근 20거래일" not in json.dumps(DE.copy_items(got), ensure_ascii=False)
    kospi(env["db"], 8500.0, 8400.0)
    got = de(env)
    assert got["situation"] == "nonweak"
    assert _sec(got, "market")["head"] == "현재 시장: 고점 대비 하락 · 최근 비하락"


def test_20_day_base_is_exactly_20_trading_days_before_j(env):
    """J 앞 20거래일째 종가가 기준 — 19 · 21거래일째 값이 달라도 그 날만 쓴다."""
    days = _weekdays("2026-06-01", J)
    upsert_benchmark_prices(
        benchmark_id="KOSPI",
        benchmark_name="KOSPI",
        rows=[(days[-22], 9700.0), (days[-21], 9000.0), (days[-20], 9900.0)],
        source=KOSPI_SOURCE,
        db_path=env["db"],
    )
    m = de(env)["market"]
    assert m["k20_day"] == days[-21]
    assert m["r20_text"] == DT.p2(Fraction(8500, 9000) - 1, True)


def test_entry_table_20_from_research_short_horizons_from_supplement(env):
    got = de(env)
    f = result()["freq"]["weak"]["ranges"]["all"]
    ev = _horizon_body()["events"]["weak"]
    n, by = f["n"], ev["by"]
    assert (ev["n"], ev["clusters"]) == (n, f["clusters"]) and n
    assert (by["20"]["pos"], by["20"]["a"]) == (f["b"], f["a"])
    e = _sec(got, "entry")
    assert e["head"] == "진입 판단:"
    assert e["table"]["cols"] == [
        "과거 KODEX 200 일괄 진입 기준",
        "5거래일",
        "10거래일",
        "15거래일",
        "20거래일",
    ]
    hs = ("5", "10", "15")
    rows = {r[0]: r[1:] for r in e["table"]["rows"]}
    assert rows == {
        "수익 발생 비율": [DT.p1(Fraction(by[h]["pos"], n)) for h in hs]
        + [DT.p1(Fraction(f["b"], n))],
        "평균 수익률(비용 후)": [DT.p2(by[h]["ret_mean"], True) for h in hs]
        + [DT.p2(f["ret_mean"], True)],
        "5% 이상 추가 하락한 비율": [DT.p1(Fraction(by[h]["a"], n)) for h in hs]
        + [DT.p1(Fraction(f["a"], n))],
        "평균 추가 하락폭": [DT.p2(by[h]["drop_mean"]) for h in hs]
        + [DT.p2(f["drop_mean"])],
    }
    assert e["note"] == (
        f"과거 {n}일(겹치는 기간을 묶어 {f['clusters']}구간) 기준. 현재 수익 확률은 아님."
        " 추가 하락폭은 기준일 가격보다 기간 중 얼마나 더 떨어졌는지를 뜻함."
    )
    assert got["horizon"] == {"id": HID, "reason": None}


@pytest.mark.parametrize(
    "n,b,text",
    [
        (10, 6, "손실보다 수익이 난 경우가 많았음."),
        (1, 1, "손실보다 수익이 난 경우가 많았음."),
        (10, 5, "수익이 난 경우와 나지 않은 경우가 같았음."),
        (10, 4, "수익이 난 경우가 절반보다 적었음."),
        (3, 0, "수익이 난 경우가 절반보다 적었음."),
    ],
)
def test_entry_sentence_says_more_only_when_profit_days_outnumber(n, b, text):
    f = {"n": n, "b": b, "a": 1, "clusters": 1, "ret_mean": 0.01, "drop_mean": -0.02}
    x = DT.entry_sec(f, None, "보완 집계 미등록")
    assert x["text"] == f" 과거 비슷한 하락장에서 일괄매수했을 때 20거래일 후 {text}"
    assert [r[1:4] for r in x["table"]["rows"]] == [NEED3] * 4
    assert x["note"].endswith(" 5·10·15거래일 값은 확인 필요(보완 집계 미등록).")


def test_entry_without_observation_is_not_made():
    x = DT.entry_sec({"n": 0, "b": 0, "a": 0, "clusters": 0}, None, None)
    assert x["text"] == " 과거 같은 조건 관측 없음(판단 보류)" and x["table"] is None


def test_order_uses_unrounded_means_and_marks_ties():
    g = {
        c: {"ret": r, "mdd": m}
        for c, r, m in (
            ("lump", "3/100", "-6/100"),
            ("wait", "1/100", "-5/100"),
            ("split5", "10001/1000000", "-1/100"),
            ("split10", "10001/1000000", "-1/100"),
        )
    }
    assert DT.order(g, "ret", "수익률 높은 순") == (
        "수익률 높은 순(20일): 일괄 +3.00% / 5분할 +1.00% = 10분할 +1.00%(동률)"
        " / 5거래일 대기 +1.00%"
    )
    assert DT.order(g, "mdd", "낙폭 작은 순") == (
        "낙폭 작은 순(20일): 5분할 -1.00% = 10분할 -1.00%(동률)"
        " / 5거래일 대기 -5.00% / 일괄 -6.00%"
    )


def test_method_table_20_from_research_short_from_supplement(env):
    got = de(env)
    g = result()["ledger"]["summary"]["weak"]["all"]
    lv = _horizon_body()["ledger"]["weak"]
    n = g["n"]
    assert (lv["n"], lv["clusters"]) == (n, g["clusters"]) and n
    x = _sec(got, "method")
    assert x["head"] == "진입 방식: 같은 기간 100만 원 비교"
    assert x["lines"] == [
        DT.order(g, "ret", "수익률 높은 순"),
        DT.order(g, "mdd", "낙폭 작은 순"),
    ]
    assert x["table"]["cols"] == [
        "방식",
        "5일 수익률",
        "10일 수익률",
        "15일 수익률",
        "20일 수익률",
        "20일 수익 발생 비율",
        "20일 최대낙폭",
        "매수에 사용하지 않은 현금",
        "20일 후 총액",
    ]
    # 20일 후 총액 독립 대조 = 날짜별 장부 끝 금액(쓰지 않은 현금 + D20 종가 매도 · 매도 비용)의 평균
    s, raw, _c = ST.pre(F.make(7))
    win = LG.windows(s, raw)
    weak = [w for _t, w in sorted(win.items()) if w["situ"] == "weak"]
    assert len(weak) == n
    for row, c in zip(x["table"]["rows"], P.CHOICES):
        by = lv["by"][c]
        ends = [Fraction(w["choices"][c]["end"], LG.MIL) for w in weak]
        total = sum(ends, Fraction(0)) / n
        assert row == [
            R.CHN[c],
            *(DT.p2(Fraction(by[h]["ret_mean"]), True) for h in ("5", "10", "15")),
            DT.p2(Fraction(g[c]["ret"]), True),
            DT.p1(Fraction(by["20"]["pos"], n)),
            DT.p2(Fraction(g[c]["mdd"])),
            R.fix(Fraction(g[c]["cash"]), 0) + "원",
            R.fix(total, 0) + "원",
        ]
        assert total == 1_000_000 * (1 + Fraction(g[c]["ret"]))
        assert Fraction(by["20"]["ret_mean"]) == Fraction(g[c]["ret"])
    # 방식마다 다른 값
    assert len({r[-1] for r in x["table"]["rows"]}) == len(P.CHOICES)
    assert x["table"]["rows"][1][1] == "0.00%"  # 5거래일 대기의 5일 = 현금
    assert x["note"].startswith(
        f"과거 원가격 비교 {n}일({g['clusters']}구간)의 평균. 5거래일 대기의 첫 5일은"
        " 현금 상태이므로 규칙상 0%. 분할의 작은 낙폭에는 현금을 많이 남긴 영향도 있음. "
    )


NO_ADV = "수익과 낙폭을 함께 고려했을 때 분할 방식이 더 좋다는 근거는 확인되지 않음."


@pytest.mark.parametrize(
    "verdicts,text",
    [
        ({}, NO_ADV),
        ({"split10:split5": "tie", "split5:lump": "partial"}, NO_ADV),
        (dict.fromkeys(PAIRS, "sample_short"), NO_ADV),
        # 공식 최근 비하락과 같은 모양 — 10분할은 5분할에 대해서만(일괄 · 대기 대비는 미확인)
        (
            {"split10:split5": "x_adv"},
            "10분할 > 5분할만 회고상 상대 우위"
            " · 10분할의 일괄·5거래일 대기 대비 우위는 미확인(수익·낙폭 상충).",
        ),
        (
            {"split10:split5": "y_adv"},
            "5분할 > 10분할만 회고상 상대 우위"
            " · 5분할의 일괄·5거래일 대기 대비 우위는 미확인(수익·낙폭 상충).",
        ),
        (
            {"split5:lump": "x_adv"},
            "5분할 > 일괄만 회고상 상대 우위"
            " · 5분할의 10분할·5거래일 대기 대비 우위는 미확인(수익·낙폭 상충).",
        ),
        (
            {
                "split10:split5": "x_adv",
                "split10:lump": "x_adv",
                "split10:wait": "x_adv",
            },
            "10분할 > 5분할 · 10분할 > 일괄 · 10분할 > 5거래일 대기만 회고상 상대 우위"
            " · 나머지 비교의 우위는 미확인(수익·낙폭 상충).",
        ),
        (
            dict.fromkeys(PAIRS, "x_adv"),
            "10분할 > 5분할 · 5분할 > 일괄 · 5분할 > 5거래일 대기"
            " · 10분할 > 일괄 · 10분할 > 5거래일 대기 회고상 상대 우위.",
        ),
    ],
)
def test_method_note_follows_q8_verdicts_without_new_winner(env, verdicts, text):
    """Q8 비교 쌍 결론 그대로 · 우위 쌍의 이긴 방식이 확정 못 한 상대를 이름으로(전체 승자 문장 없음)."""
    res = result()
    pp = res["ledger"]["pairs"]["weak"]
    assert tuple(pp) == PAIRS and set(verdicts) <= set(pp)
    for k in pp:
        pp[k]["verdict"] = verdicts.get(k, "conflict")
    got = de(env, ref=write_research(env["root"], res))
    note = _sec(got, "method")["note"]
    tail = " 기간별 수익률 · 수익 발생 비율은 확인 필요(보완 집계 출처 연구판 다름)."
    assert note.endswith(" " + text + tail)  # 결과가 바뀌면 보완 집계 연결도 끊김
    assert f"비교 결론: {got['ledger']['text']}" in DE.copy_items(got)


def test_ml_section_plain_words_per_target(env):
    """두 목표 함께 미표시 · 같은 사유면 한 줄 · 다르면 목표별 쉬운 말 · 숫자는 표시 허용일 때만."""
    res = result()
    res["ml"]["weak"]["a"]["conditions"][0].update(ok=False, why="one_class")
    got = de(env, ref=write_research(env["root"], res))
    b = got["events"][1]["ml"]["why"]
    assert b != "학습에 한쪽 결과만"
    x = _sec(got, "ml")
    assert x["text"] == "" and x["lines"] == [
        f"수익 발생 · {DT.ML_PLAIN[b]}",
        "추가 하락 위험 · 과거 결과가 한쪽뿐이라 예측을 만들지 못함",
    ]
    got = de(env, ref=write_research(env["root"], _ml_ready(result())))
    ev = {e["key"]: e["ml"] for e in got["events"]}
    assert _sec(got, "ml")["lines"] == [
        f"{lab} · ML 추정 {ev[k]['text']} · 전향 미확인 · {ev[k]['same']}"
        for k, lab in (("b", "수익 발생"), ("a", "추가 하락 위험"))
    ]


def test_ml_plain_words_cover_every_reason_the_view_can_give():
    """쉬운 말 표 = 연구 조건 사유 전부 + 지금 값 사유 전부(`ml_view` 글자) · 모르는 사유는 원래 글자 그대로."""
    import inspect
    import re

    told = set(re.findall(r'"why": "([^"]+)"', inspect.getsource(DE.ml_view)))
    assert told == {
        "학습 끝 전 기준일",
        "과거 입력 범위 밖",
        "같은 확률대 과거 근거 부족",
    }
    assert set(DT.ML_PLAIN) == set(R.WHY.values()) | told
    assert DT._plain("새 사유") == "예측 미확인(새 사유)"
    assert DT._plain(None) == "예측 미확인(사유 확인 불가)"


def test_view_market_only_without_research_or_in_out_of_scope(env):
    """연구 근거 확인 필요 · 범위 밖 = 현재 시장만(판단 · 표 없음) · 기준일을 못 읽으면 구역 없음."""
    got = de(env, ref={})
    assert got["view"] == [
        {
            "key": "market",
            "head": "현재 시장: 약세장",
            "text": "",
            "lines": [_line(got["market"])],
            "table": None,
            "note": None,
        }
    ]
    assert "horizon" not in got and "horizon_detail" not in got
    kospi(env["db"], 9500.0, 9600.0)
    got = de(env)
    assert got["status"] == "out_of_scope"
    assert [x["head"] for x in got["view"]] == ["현재 시장: 연구 범위 밖"]
    assert "view" not in de(env, expected=None)


def test_view_without_book_says_no_raw_price_days(env):
    res = result()
    res["ledger"]["summary"]["weak"]["all"]["n"] = 0
    got = de(env, ref=write_research(env["root"], res))
    assert got["ledger"] is None and [x["key"] for x in got["view"]] == KEYS
    x = _sec(got, "method")
    assert x["text"] == " · 원가격 비교일 없음" and x["table"] is None


def test_view_previous_day_keeps_values_under_check_required(env):
    got = de(env, expected="2026-10-30")
    assert got["status"] == "check_required" and got["previous"] is True
    assert [x["key"] for x in got["view"]] == KEYS
    assert got["horizon"]["id"] == HID


def test_record_times_exactly_at_query_time_are_ok(env):
    """검산 · 보완 대조 기록 시각 = 조회 시각이면 읽음(코스피 행과 같은 경계 포함 · `got_by`)."""
    ref = _rewrite_verify(env, at="2026-10-30T00:30:00.000000Z")
    kw = {"at": "2026-10-30T00:30:00.000000Z"}
    href = write_horizon(env["root"], ref, hid=H2, check_kw=kw)
    got = de(env, ref=ref, href=href)
    assert (got["status"], got["research_reason"], got["horizon"]) == (
        "ok",
        None,
        {"id": H2, "reason": None},
    )


CK_LATE = "보완 대조 기록 시각이 없거나 조회 시각 뒤"


@pytest.mark.parametrize(
    "case,why",
    [
        ("unregistered", "보완 집계 미등록"),
        ("missing", "보완 집계 없음"),
        ("hash", "보완 집계 해시 다름"),
        ("check_hash", "대조 기록 해시 다름"),
        ("check_status", "보완 집계 대조 일치 기록 아님"),
        ("check_other", "보완 집계 대조 일치 기록 아님"),
        ("reconcile", "보완 집계 대조 일치 기록 아님"),
        ("kind", "보완 집계 대조 일치 기록 아님"),
        ("source", "보완 집계 출처 연구판 다름"),
        ("source_config", "보완 집계 출처 연구판 다름"),
        ("source_verify", "보완 집계 출처 연구판 다름"),
        ("source_extra", "보완 집계 출처 연구판 다름"),
        ("source_run", "보완 집계 출처 연구판 다름"),
        ("source_run_json", "보완 집계 출처 연구판 다름"),
        ("source_days", "보완 집계 출처 연구판 다름"),
        ("source_result", "보완 집계 출처 연구판 다름"),
        ("source_verify_sha", "보완 집계 출처 연구판 다름"),
        ("check_problems", "보완 집계 대조 일치 기록 아님"),
        ("check_error", "보완 집계 대조 일치 기록 아님"),
        ("check_schema", "보완 집계 대조 일치 기록 아님"),
        ("check_at_after", CK_LATE),
        ("check_at_none", CK_LATE),
        ("doc_schema", "보완 집계 대조 일치 기록 아님"),
        ("form", "보완 집계 형식 오류"),
    ],
)
def test_supplement_link_failure_blanks_only_new_cells(env, case, why):
    """연결이 어긋나거나 없으면 5 · 10 · 15거래일 칸 · 방식 20일 수익 발생 비율만 확인 필요 · 나머지 그대로."""
    base = de(env)
    root, ref = env["root"], env["ref"]
    href = dict(DE.HORIZON_REF)
    if case == "unregistered":
        href = {}
    elif case == "missing":
        href["id"] = "없음"
    elif case == "hash":
        href["sha256"] = "0" * 64
    elif case == "check_hash":
        href["check_sha256"] = "0" * 64
    elif case == "check_status":
        href = write_horizon(root, ref, hid=H2, check="CHECK_REQUIRED")
    elif case == "check_other":
        href = write_horizon(root, ref, hid=H2, check_horizon=HID)
    elif case == "reconcile":
        href = write_horizon(
            root, ref, hid=H2, doc={"reconcile": {"status": "MISMATCH"}}
        )
    elif case == "kind":
        href = write_horizon(root, ref, hid=H2, doc={"kind": "공식 결과"})
    elif case == "source":
        src = {"run": RID, "result_sha256": "0" * 64}
        href = write_horizon(root, ref, hid=H2, doc={"source": src})
    elif case.startswith("source_"):
        kw = {
            "source_config": {"config_sha256": "0" * 64},
            "source_verify": {"verify": "verify_z.json"},
            "source_extra": {"x": 1},
            "source_run": {"run": "x"},
            "source_run_json": {"run_json_sha256": "0" * 64},
            "source_days": {"days_sha256": "0" * 64},
            "source_result": {"result_sha256": "0" * 64},
            "source_verify_sha": {"verify_sha256": "0" * 64},
        }[case]
        href = write_horizon(root, ref, hid=H2, src_kw=kw)
    elif case.startswith("check_"):
        kw = {"check_problems": {"problems": ["x"]}, "check_error": {"error": "x"}}
        kw["check_schema"] = {"schema": "x"}
        kw.update(check_at_after={"at": AFTER_NOW}, check_at_none={"at": None})
        href = write_horizon(root, ref, hid=H2, check_kw=kw[case])
    elif case == "doc_schema":
        href = write_horizon(root, ref, hid=H2, doc={"schema": "x"})
    else:
        href = write_horizon(root, ref, hid=H2, doc={"events": {}})
    got = de(env, href=href)
    assert got["horizon"] == {"id": None, "reason": why}
    e, e0 = _sec(got, "entry"), _sec(base, "entry")
    assert [r[1:4] for r in e["table"]["rows"]] == [NEED3] * 4
    assert [(r[0], r[4]) for r in e["table"]["rows"]] == [
        (r[0], r[4]) for r in e0["table"]["rows"]
    ]
    assert e["text"] == e0["text"] and e["note"].endswith(f"확인 필요({why}).")
    m, m0 = _sec(got, "method"), _sec(base, "method")
    for r, r0 in zip(m["table"]["rows"], m0["table"]["rows"]):
        assert r[1:4] == NEED3 and r[5] == "확인 필요"
        assert (r[0], r[4], r[6], r[7], r[8]) == (r0[0], r0[4], r0[6], r0[7], r0[8])
        assert len(r) == 9 and "확인 필요" not in r[6:]
    assert m["lines"] == m0["lines"]
    assert got["horizon_detail"] == [] and len(base["horizon_detail"]) == 2
    assert DE.copy_items(got) == DE.copy_items(base) and got["status"] == "ok"


def test_supplement_with_other_sample_count_blanks_new_cells(env):
    body = _horizon_body()
    body["events"]["weak"]["n"] += 1
    href = write_horizon(
        env["root"], env["ref"], hid=H2, doc={"events": body["events"]}
    )
    got = de(env, href=href)
    e = _sec(got, "entry")
    assert e["table"]["rows"][0][1:4] == NEED3
    assert e["note"].endswith(" 5·10·15거래일 값은 확인 필요(보완 집계 표본 다름).")
    assert _sec(got, "method")["table"]["rows"][0][1] != "확인 필요"
    assert [d["title"] for d in got["horizon_detail"]] == [
        "기간별 100만 원 비교(원가격)"
    ]


def test_horizon_detail_counts_ratios_and_means(env):
    got = de(env)
    hz = _horizon_body()
    ev, lv = hz["events"]["weak"], hz["ledger"]["weak"]
    n, nl = ev["n"], lv["n"]
    d0, d1 = got["horizon_detail"]
    assert d0["title"] == "기간별 과거 관측(일괄 진입 · 연결가격)"
    assert d0["table"]["cols"] == [
        "기간",
        "수익",
        "손실",
        "0%",
        "최종 손실 비율",
        "수익일 평균",
        "손실일 평균",
    ]
    for row, h in zip(d0["table"]["rows"], ("5", "10", "15", "20")):
        x = ev["by"][h]
        assert row == [
            f"{h}거래일",
            f"{x['pos']}일",
            f"{x['neg']}일",
            f"{x['zero']}일",
            DT.p1(Fraction(x["neg"], n)),
            DT._pct(x["gain_mean"], True),
            DT._pct(x["loss_mean"]),
        ]
        assert x["pos"] + x["neg"] + x["zero"] == n
    assert d1["table"]["cols"] == ["방식", "5일", "10일", "15일", "20일"]
    assert [r[0] for r in d1["table"]["rows"]] == [R.CHN[c] for c in P.CHOICES]
    assert d1["table"]["rows"][1][1] == f"수익 0일(0.0%)\n손실 0일(0.0%)\n0% {nl}일"
