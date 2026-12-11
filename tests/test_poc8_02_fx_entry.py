"""POC8-02 원/달러 흐름에 따른 진입 비교 — 합성 손계산 · 경계 · 가림 · 독립 검산 · 실행 1회 가드."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
from pathlib import Path

import pytest

from app.market_context_value import market_inputs as MI
from app.regime_compare import fx_entry as FX
from app.regime_compare import fx_verify as FV
from app.regime_compare.protocol import CheckRequired as RCCheck
from app.weekly_selection.data import CheckRequired
from scripts import run_regime_fx as CLI

REPO = Path(__file__).resolve().parents[1]
KEY = f"{MI.MACRO_RUN}/{MI.MACRO_FILE}"
HEAD = "series_id,symbol,phase,window,obs_date,timezone,raw_timestamp_utc,"
HEAD += "close,unit,flag,canonical,raw_file"
KEEP = ("j", "regime", "case", "now", "wait", "trend", "diff")
TOP = [("2024-01-05", 0.03), ("2023-01-06", 0.03)]
TOP += [("2023-02-03", 0.01), ("2023-03-03", 0.02)]


def wk(j, g, s, d, *, case=None, wait=0.0, nm=-0.01, wm=-0.02, tr=0.0, tm=-0.01):
    """판단일 · 상황 · 부호 · Δ 로 합친 행(바로 진입 = wait + Δ)."""
    now = wait + d
    fx = {"value": None, "reasons": [], "evidence": {}, "lag_days": None}
    row = {"j": j, "regime": g, "case": case, "period": FX.period(j), "sign": s}
    row.update(fx=fx, now={"ret": now, "mdd": nm}, wait={"ret": wait, "mdd": wm})
    row.update(trend={"ret": tr, "mdd": tm}, diff=now - wait)
    return row


def _keep(x):
    return {k: x[k] for k in KEEP}


HAND = [
    wk("2023-01-06", "box", "up", 0.01),
    wk("2023-01-13", "box", "down", 0.04),
    wk("2023-02-03", "up", "up", -0.01),
    wk("2023-02-10", "up", "down", 0.0),
    wk("2023-03-03", "defer", "up", 0.01),
    wk("2023-04-07", "rebound", "up", 0.02, case="2023-04-03"),
    wk("2023-04-14", "rebound", "down", 0.01, case="2023-04-03"),
    wk("2023-05-05", "box", "zero", 0.03),
    wk("2023-06-02", "up", "missing", 0.07),
    wk("2024-01-05", "box", "up", 0.02),
    wk("2024-01-12", "box", "down", 0.03),
    wk("2024-01-19", "box", "down", 0.05),
    wk("2024-02-02", "up", "up", 0.02),
    wk("2024-02-09", "up", "down", -0.02),
    wk("2024-03-01", "defer", "up", 0.01),
    wk("2024-04-05", "rebound", "up", 0.03, case="2024-04-01"),
]


# ── 부호 · 기간 · 동률 · 얇은 칸 ──────────────────────────────────────────────────────
def test_sign_zero_exact_and_period_boundary_2024_01_01():
    got = [FX.sign(x) for x in (0.0, 1e-13, -1e-13, None)]
    assert got == ["zero", "up", "down", "missing"]
    assert (FX.period("2023-12-31"), FX.period("2024-01-01")) == ("pre2024", "post2024")


def test_cell_tie_width_and_thin_flag():
    a = [wk("2023-01-06", "up", "up", 1e-13), wk("2023-01-13", "up", "up", 2e-12)]
    c, c2 = FX.cell(a), FX.cell([wk("2023-01-20", "up", "up", -2e-12)])
    assert (c["ahead"], c["tie"], c["behind"], c2["behind"]) == (1, 1, 0, 1)
    rows = [wk(f"2023-02-0{i}", "up", "up", 0.01) for i in range(1, 6)]
    assert FX.cell(rows[:4])["thin"] and not FX.cell(rows)["thin"]
    assert not FX.cell([])["thin"] and FX.cell([])["diff_mean"] is None


# ── 같은 상황 안 차이 · 공통 상황 · 가중치 · 종합(손계산) ─────────────────────────────
def test_hand_table_within_common_weights_combined():
    r = FX.compute(HAND)
    t = r["table"]
    assert (t["box"]["all"]["zero"], t["up"]["all"]["missing"]) == (1, 1)
    bp = t["box"]["post2024"]["down"]
    assert bp["thin"] and bp["weeks"] == 2
    d = r["within"]
    assert d["box"]["all"] == pytest.approx(0.04 - 0.015)
    assert d["box"]["pre2024"] == pytest.approx(0.03)
    assert d["box"]["post2024"] == pytest.approx(0.02)
    assert d["up"]["all"] == pytest.approx(-0.01 - 0.005)
    assert d["up"]["post2024"] == pytest.approx(-0.04)
    assert d["defer"]["all"] is None and d["rebound"]["post2024"] is None
    assert r["common"] == ["up", "box"]
    # 변화 없음 · 미확보 주는 가중치에 없음
    assert r["weights"] == {"up": 4 / 9, "box": 5 / 9}
    c = r["combined"]
    assert c["all"] == pytest.approx((5 * 0.025 + 4 * -0.015) / 9)
    assert c["pre2024"] == pytest.approx((5 * 0.03 + 4 * 0.01) / 9)
    assert c["post2024"] == pytest.approx((5 * 0.02 + 4 * -0.04) / 9)
    assert r["judgment"] == {"step": 2, "code": "direction_not_met", "close": True}
    top = r["concentration"]["top_week"]
    assert (top["j"], top["regime"], top["sign"]) == ("2024-01-19", "box", "down")
    assert top["contribution"] == pytest.approx(5 / 9 * 0.05 / 3)
    cases = {x["case"]: x for x in r["concentration"]["rebound_cases"]}
    assert cases["2023-04-03"]["both"] and not cases["2024-04-01"]["both"]
    assert cases["2023-04-03"]["diff_sum"] == pytest.approx(0.03)


# ── 행동 가정 장부 ───────────────────────────────────────────────────────────────────
def test_action_accounting_by_hand():
    w = [
        wk("2023-01-06", "up", "up", -0.03, wait=0.01),  # 손실 피함
        wk("2023-01-13", "up", "up", -0.02, wait=-0.01),  # 손실 줄임
        wk("2023-01-20", "up", "up", 0.03, wait=-0.01),  # 놓친 이익
        wk("2023-01-27", "up", "up", 5e-13, wait=0.01),  # 동률(이익 · 동률)
        wk("2023-02-03", "up", "up", 0.01, wait=-0.01),  # 바로 진입 0 · 대기 불리
        wk("2023-02-24", "up", "up", -0.01, wait=0.01),  # 바로 진입 0 · 대기 유리
        wk("2023-02-10", "up", "down", 0.04),  # 바꾸지 않음
        wk("2023-02-17", "up", "missing", 0.5),  # 두 쪽에서 제외
    ]
    assert w[4]["now"]["ret"] == 0.0 and w[5]["now"]["ret"] == 0.0
    a = FX.action(w)
    got = (a["weeks"], a["changed"], a["better"], a["tie"], a["worse"])
    assert got == (7, 6, 3, 1, 2)
    assert a["grid"] == {
        "loss": {"better": 2, "tie": 0, "worse": 0},
        "zero": {"better": 1, "tie": 0, "worse": 1},
        "gain": {"better": 0, "tie": 1, "worse": 1},
    }
    assert (a["loss_avoided"], a["loss_reduced"], a["missed_gain"]) == (1, 1, 1)
    assert a["gain_sum"] == pytest.approx(0.06) and a["loss_sum"] == pytest.approx(0.04)
    now = [x["now"]["ret"] for x in w[:7]]
    rule = [x["wait"]["ret"] for x in w[:6]] + [w[6]["now"]["ret"]]
    assert a["ret_gain"] == pytest.approx(sum(rule) / 7 - sum(now) / 7)
    assert a["mdd_gain"] == pytest.approx(6 / 7 * (-0.02 - -0.01))
    assert a["base"]["ret"] == pytest.approx(sum(now) / 7)


def test_concentration_top3_ties_earlier_date_and_empty():
    x = FX._top3(TOP)
    assert [w["j"] for w in x["weeks"]] == ["2023-01-06", "2024-01-05", "2023-03-03"]
    assert x["share"] == pytest.approx(0.08 / 0.09) and FV._top(TOP) == x
    e = FX._top3([])
    assert e["share"] is None and FX._share(e) == "해당 없음"


# ── 판정 순서 ───────────────────────────────────────────────────────────────────────
POS = {"all": 0.01, "pre2024": 0.02, "post2024": 0.03}
P2 = {**POS, "post2024": 1e-13}


@pytest.mark.parametrize(
    "com,comb,rg,mg,want",
    [
        ([], POS, 0.01, 0.01, (1, "data_short", None)),
        (["up"], P2, 0.01, 0.01, (2, "direction_not_met", None)),
        (["up"], {**POS, "all": -0.01}, 0.01, 0.01, (2, "direction_not_met", None)),
        (["up"], POS, 0.0, -0.01, (3, "no_action_value", None)),
        (["up"], POS, 1e-13, 1e-13, (3, "no_action_value", None)),
        (["up"], POS, 1e-13, 0.01, (4, "tradeoff", True)),
        (["up"], POS, -0.01, 0.01, (4, "tradeoff", False)),
        (["up"], POS, 0.01, -0.01, (4, "tradeoff", False)),
        (["up"], POS, 0.01, 1e-13, (5, "candidate", None)),
        (["up"], POS, 0.01, 0.01, (5, "candidate", None)),
    ],
)
def test_judge_steps_both_implementations(com, comb, rg, mg, want):
    act = {"ret_gain": rg, "mdd_gain": mg}
    for j in (FX.judge(com, comb, act), FV._judge(com, comb, act)):
        assert (j["step"], j["code"], j.get("ret_same")) == want


def test_first_page_uses_ret_same_wording_and_thin_list():
    r = FX.compute(HAND)
    r["judgment"] = {"step": 4, "code": "tradeoff", "close": False, "ret_same": True}
    fp = FX.first_page(r)
    txt = " ".join(fp["action"])
    assert "수익 같음" in txt and "수익 희생" not in txt
    assert "순수익 개선" not in fp["action"][0]
    r["judgment"] = {"step": 4, "code": "tradeoff", "close": False, "ret_same": False}
    assert "순수익 개선" in FX.first_page(r)["action"][0]
    assert fp["headline"].startswith("회고 설명 · 운영 채택 아님")
    assert "박스권 · post2024 · 하락 2주" in fp["limits"][1]
    assert len(fp["table"]) == 4 and fp["table"][0]["cases"] == [2, 1]
    md = FX.report_md(r, fp)
    assert "표본 적음" in md and "상황 구성 차이" in md


# ── 입력 확인(해시 · 형식 · 분모 · 공표 요약) ─────────────────────────────────────────
def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _official_dir(tmp_path, n=294, bad_j=None):
    base = tmp_path / "run"
    base.mkdir()
    rows = []
    for i in range(n):
        j = (dt.date(2019, 1, 4) + dt.timedelta(weeks=i)).isoformat()
        g = "rebound" if i % 4 == 0 else "up"
        x = wk(j, g, "up", 0.01, case=j if g == "rebound" else None)
        x["diff"] = 0.5 if j == bad_j else x["diff"]  # bad_j = 저장 diff 다름
        rows.append(_keep(x))
    doc = {"schema": "poc8_01_rows_v1", "run": FX.RUN_ID, "rows": rows}
    (base / "rows.json").write_text(json.dumps(doc), encoding="utf-8")
    (base / "report.json").write_text("{}", encoding="utf-8")
    sha = {f: _sha(base / f) for f in ("rows.json", "report.json")}
    run = {"id": FX.RUN_ID, "status": "OK", "files": dict(sha)}
    (base / "run.json").write_text(json.dumps(run), encoding="utf-8")
    sha["run.json"] = _sha(base / "run.json")
    return base, sha


@pytest.mark.parametrize("break_", ["none", "rows_sha", "run_files", "diff", "count"])
def test_load_rows_accepts_pinned_rows_and_stops_on_input_problems(tmp_path, break_):
    bad = "2019-01-11" if break_ == "diff" else None
    base, sha = _official_dir(tmp_path, 293 if break_ == "count" else 294, bad)
    if break_ == "none":
        rows = FX.load_rows(base, sha)
        assert len(rows) == 294 and rows[0]["case"] == rows[0]["j"]
        return
    if break_ == "rows_sha":
        sha = {**sha, "rows.json": "0" * 64}
    if break_ == "run_files":
        run = json.loads((base / "run.json").read_text())
        run["files"]["rows.json"] = "0" * 64
        (base / "run.json").write_text(json.dumps(run))
        sha = {**sha, "run.json": _sha(base / "run.json")}
    with pytest.raises(CheckRequired, match="입력 확인 필요"):
        FX.load_rows(base, sha)


def test_check_counts_expected_and_mismatch():
    E, S = FX.EXPECTED, FX.SIGNS
    ok = {g: {p: dict(zip(S, E[g][p])) for p in FX.PERIODS} for g in FX.REGIMES}
    FX.check_counts(ok)
    ok["box"]["post2024"]["down"] = 3
    with pytest.raises(CheckRequired, match="확정 분모"):
        FX.check_counts(ok)


def test_poc8_01_summary_by_hand_and_reconcile_detects_change():
    rs = [wk("2023-01-06", "up", "up", 0.02), wk("2023-01-13", "up", "up", -0.01)]
    rs.append(wk("2023-01-20", "up", "up", 0.0))
    s = FX.poc8_01_summary(rs, "up")
    assert (s["ahead"], s["behind"], s["tie"], s["cases"]) == (1, 1, 1, None)
    assert s["worst"]["j"] == "2023-01-13" and s["diff_mean"] == pytest.approx(0.01 / 3)
    groups = {g: [r for r in rs if r["regime"] == g] for g in FX.REGIMES}
    groups["all"] = rs
    rep = {"summary": {g: FX.poc8_01_summary(x, g) for g, x in groups.items()}}
    assert FX.reconcile(rs, rep) == []
    rep["summary"]["up"]["ahead"] = 2
    del rep["summary"]["all"]["worst"]
    assert FX.reconcile(rs, rep) == ["up.ahead", "all.worst"]


# ── 원/달러 값 · 마감 뒤 관측 가림(두 구현) ───────────────────────────────────────────
def _obs(start=dt.date(2020, 11, 2), days=1300, f=None):
    f = f or (lambda i: 1100.0 + 40.0 * math.sin(i / 7.0) + 0.25 * i)
    day = [(start + dt.timedelta(days=i)).isoformat() for i in range(days)]
    return [
        dict(obs_date=d, timezone="Europe/London", close=float(f(i)), flag="OK")
        for i, d in enumerate(day)
    ]


def _src(obs):
    return MI.Sources({}, {}, {MI.KRW: obs, MI.WTI: []}, {KEY: FX.SHA["macro.csv"]})


def _csv(path: Path, obs) -> str:
    lines = [HEAD]
    for o in obs:
        d, tz = o["obs_date"], o["timezone"]
        lines += [
            f"{MI.KRW},KRW=X,B,w,{d},{tz},t,{o['close']!r},KRW/USD,{o['flag']},1,raw",
            f"{MI.KRW},KRW=X,A,w,{d},{tz},t,9999.0,KRW/USD,OK,0,raw",  # 정본 아님
            f"{MI.WTI},CL=F,B,w,{d},{tz},t,70.0,USD/BBL,OK,1,raw",
        ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return _sha(path)


def test_fx_uses_latest_obs_up_to_j_minus_2_and_masks_later(tmp_path):
    obs, j, cut = _obs(), "2021-06-11", "2021-06-09"
    row = [wk(j, "up", "up", 0.0)]
    f = FX.fx_values(row, _src(obs))[0]
    assert f["evidence"]["latest"][0] == cut and f["lag_days"] == 2
    assert f["evidence"]["base"][0] == "2021-05-20"
    k = [o["obs_date"] for o in obs].index(cut)
    assert f["value"] == obs[k]["close"] / obs[k - 20]["close"] - 1.0
    later = [dict(o, close=o["close"] * 3) if o["obs_date"] > cut else o for o in obs]
    assert FX.fx_values(row, _src(later))[0]["value"] == f["value"]
    m = tmp_path / "m.csv"
    v = FV.fx_at(j, FV.read_fx(m, _csv(m, later)))
    # 값 · 사유 · 근거(가용 시각 · 표시) · 경과일 모두 같음
    assert v == json.loads(json.dumps(f))


def test_fx_short_missing_unpinned_and_bad_close(tmp_path):
    obs, m = _obs(), tmp_path / "m.csv"
    f = FX.fx_values([wk("2020-11-20", "up", "up", 0.0)], _src(obs))[0]
    assert f["value"] is None and f["reasons"] == [f"MACRO_SHORT {MI.KRW}"]
    assert FX.sign(f["value"]) == "missing"
    got = FV.fx_at("2020-11-20", FV.read_fx(m, _csv(m, obs)))
    assert got == json.loads(json.dumps(f))
    src = MI.Sources({}, {}, {MI.KRW: obs, MI.WTI: []}, {})  # 고정 해시 칸 없음
    with pytest.raises(CheckRequired, match="원/달러 원본 해시"):
        FX.fx_values([wk("2021-06-11", "up", "up", 0.0)], src)
    obs[3]["close"] = math.inf  # 검산 쪽 종가도 유한 실수만(r2 F4)
    with pytest.raises(FV.VerifyStop, match="실수 범위 밖"):
        FV.read_fx(m, _csv(m, obs))


def test_fx_equal_closes_give_zero_sign_in_both(tmp_path):
    obs, m, r = _obs(f=lambda i: 1000.0), tmp_path / "m.csv", tmp_path / "r.json"
    obs[-30]["close"] = 1000.0000000001
    j = obs[-1]["obs_date"]
    zero = FX.fx_values([wk(j, "up", "up", 0.0)], _src(obs))[0]["value"]
    d30 = dt.date.fromisoformat(obs[-30]["obs_date"])
    jj = (d30 + dt.timedelta(days=2)).isoformat()
    tiny = FX.fx_values([wk(jj, "up", "up", 0.0)], _src(obs))[0]["value"]
    assert FX.sign(zero) == "zero" and 0 < tiny < 1e-12 and FX.sign(tiny) == "up"
    msha = _csv(m, obs)
    fv = FV.read_fx(m, msha)
    assert FV.fx_at(j, fv)["value"] == 0.0 and FV.fx_at(jj, fv)["value"] == tiny
    rows = [_keep(wk(d, "up", "up", 0.0)) for d in (jj, j)]
    doc = {"schema": "poc8_01_rows_v1", "run": FV.RUN_ID, "rows": rows}
    r.write_text(json.dumps(doc), encoding="utf-8")
    mine = FV.recompute(r, m, rows=_sha(r), macro=msha)
    assert mine["signs"] == {jj: "up", j: "zero"}
    assert mine["table"]["up"]["all"]["zero"] == 1


# ── 독립 검산 대조(모든 칸 · 실수 유한 · 완전히 같음 · r1 F2) ─────────────────────────
def _synthetic(tmp_path: Path):
    """합성 원본 파일 두 개 + 같은 자료로 만든 공식 쪽 행(w)."""
    obs = _obs(days=1700)
    rows = []
    for i in range(200):
        j = (dt.date(2020, 11, 20) + dt.timedelta(weeks=i)).isoformat()
        g = FX.REGIMES[i % 4]
        case = j[:8] + "01" if g == "rebound" else None
        x = wk(j, g, "up", 0.013 * math.cos(i * 1.3), wait=0.007 * math.sin(i))
        x.update(case=case, trend={"ret": 0.001 * i, "mdd": -0.01 - 0.001 * (i % 5)})
        rows.append(_keep(x))
    rb, mb = tmp_path / "in", tmp_path / "mk" / MI.MACRO_RUN / MI.MACRO_FILE
    rb.mkdir()
    mb.parent.mkdir(parents=True)
    doc = {"schema": "poc8_01_rows_v1", "run": FV.RUN_ID, "rows": rows}
    (rb / "rows.json").write_text(json.dumps(doc))
    msha = _csv(mb, obs)
    w = FX.join(rows, FX.fx_values(rows, _src(obs)))
    return w, rb, mb, {"rows": _sha(rb / "rows.json"), "macro": msha}


def _official(w):
    """실행 스크립트와 같은 모양의 공식 결과(첫 장 포함) · 행 문서."""
    res = FX.compute(w)
    res.update(schema="poc8_02_result_v1", run="R", first_page=FX.first_page(res))
    rows = {"schema": "poc8_02_rows_v1", "run": "R", "rows": CLI._rows_out(w)}
    return json.loads(CLI._dump(res)), json.loads(CLI._dump(rows))


DEL = object()


def _set(o, path, v):
    for k in path[:-1]:
        o = o[k]
    v = v(o[path[-1]]) if callable(v) else v
    o.pop(path[-1]) if v is DEL else o.__setitem__(path[-1], v)


EDITS = [  # (대상 r = result · x = rows_fx, 칸 경로, 새 값)
    ("r", ("action", "better"), -1),
    ("r", ("weights", "up"), 0.5),
    ("r", ("first_page", "headline"), "다른 결론"),
    ("r", ("first_page", "action", 0), "다른 행동 비교"),
    ("r", ("combined", "all"), float("nan")),
    ("r", ("table", "box", "pre2024", "up", "worst"), DEL),
    ("r", ("extra",), 1),
    ("x", ("rows", 30, "sign"), "zero"),
    ("x", ("rows", 40, "fx", "evidence", "latest", 0), "2000-01-01"),
    ("x", ("rows", 50, "now", "ret"), 0.5),
    ("x", ("rows", 60, "fx", "evidence", "flags"), ["X"]),
    ("x", ("rows", 0, "fx", "reasons"), []),
    ("x", ("rows", 70, "diff"), 0.25),
    ("x", ("rows", 80, "case"), "2000-01-01"),
    ("x", ("rows", 90, "extra"), 1),
]


def test_independent_recompute_matches_all_fields_and_detects_each_change(tmp_path):
    w, rb, mb, sha = _synthetic(tmp_path)
    assert {r["sign"] for r in w} >= {"up", "down", "missing"}
    result, rows_fx = _official(w)
    assert result["common"] and "up" in result["weights"]
    assert rows_fx["rows"][0]["fx"]["reasons"]
    mine = FV.recompute(rb / "rows.json", mb, **sha)
    fp = json.loads(CLI._dump(FX.first_page(mine)))

    def bad(r, x):
        return FV.compare_result(r, mine, "R", fp) + FV.compare_rows(x, mine, "R")

    assert bad(result, rows_fx) == []
    for i, (who, path, v) in enumerate(EDITS):
        r2, x2 = json.loads(json.dumps(result)), json.loads(json.dumps(rows_fx))
        _set(r2 if who == "r" else x2, path, v)
        assert bad(r2, x2) != [], i
    pairs = [(0.1, 0.1 + 1e-15), (math.nan,) * 2, (1, 1.0), (True, 1), (0.0, -0.0)]
    pairs += [(10**400, 1.0), (10**400, 10**400 + 1), ((1,), [1]), (None, 0)]
    assert all(FV.diff_tree(a, b, "x") for a, b in pairs)  # 종류 · 값(r2 F4)
    assert FV.diff_tree(10**400, 10**400, "x") == [] == FV.diff_tree([0.5], [0.5], "x")
    with pytest.raises(FV.VerifyStop, match="해시"):
        FV.recompute(rb / "rows.json", mb, rows="0" * 64, macro=sha["macro"])


BAD_JSON = [b'{"a": NaN}', b'{"a": -Infinity}', b'{"a": 1, "a": 1}', b"\xff"]
BAD_JSON += [b'{"a": 1e400}', b"[" * 99999 + b"]" * 99999, b"[" + b"9" * 5000 + b"]"]


@pytest.mark.parametrize("text", BAD_JSON, ids=range(len(BAD_JSON)))
def test_strict_json_rejects_bad_numbers_duplicates_depth_and_utf8(text):
    with pytest.raises(FV.VerifyStop, match="입력 확인 필요"):
        FV.strict_json(text)


# ── 해시를 확인한 바이트 = 해석한 바이트(r1 F3) ───────────────────────────────────────
def _swap_after_read(monkeypatch, target: Path, new: bytes) -> None:
    """target 을 처음 읽은 직후 내용을 바꿔치기(확인과 해석 사이 교체 재현)."""
    real, done = Path.read_bytes, []

    def fake(self):
        data = real(self)
        if not done and self.resolve() == target.resolve():
            done.append(1)
            target.write_bytes(new)
        return data

    monkeypatch.setattr(Path, "read_bytes", fake)


def test_verify_readers_parse_the_bytes_they_hashed(monkeypatch, tmp_path):
    _, rb, mb, sha = _synthetic(tmp_path)
    r = rb / "rows.json"
    new = r.read_bytes().replace(b'"mdd": -0.02', b'"mdd": -0.99')
    _swap_after_read(monkeypatch, r, new)
    assert {x["wait"][1] for x in FV.read_rows(r, sha["rows"])} == {-0.02}
    assert b"-0.99" in r.read_bytes()  # 원본은 바뀌었음
    bad = r.read_bytes().replace(b'"ret": 0.0,', b'"ret": 0,', 1)  # 정수 0(r2 F4)
    r.write_bytes(bad)
    with pytest.raises(FV.VerifyStop, match="실수 칸 아님"):
        FV.read_rows(r, hashlib.sha256(bad).hexdigest())
    # 정본 표시를 모두 지움
    _swap_after_read(monkeypatch, mb, mb.read_bytes().replace(b",1,raw", b",0,raw"))
    assert len(FV.read_fx(mb, sha["macro"])) == 1700


def _six_inputs(monkeypatch, tmp_path):
    rb, mb = tmp_path / "p8", tmp_path / "p6"
    rb.mkdir()
    for n in CLI.POC8_01_FILES:
        (rb / n).write_bytes(n.encode() * 3)
        monkeypatch.setitem(FX.SHA, n, _sha(rb / n))
    for run, rel in CLI.MI_FILES:
        f = mb / run / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(rel.encode() * 3)
        monkeypatch.setitem(MI.SHA, rel, _sha(f))
    return rb, mb


def test_prepare_loaders_read_private_copy_of_hashed_bytes(monkeypatch, tmp_path):
    rb, mb = _six_inputs(monkeypatch, tmp_path)
    orig = (rb / "rows.json").read_bytes()
    _swap_after_read(monkeypatch, rb / "rows.json", b"swapped")
    seen = {}

    def rows(b):
        seen.update(b8=b, rows=(b / "rows.json").read_bytes())

    monkeypatch.setattr(FX, "load_rows", rows)
    monkeypatch.setattr(FX, "load_report", lambda b: None)

    def src(b6):
        seen.update(b6=b6, macro=(b6 / MI.MACRO_RUN / MI.MACRO_FILE).read_bytes())
        raise LookupError("stop")

    monkeypatch.setattr(MI, "load_sources", src)
    with pytest.raises(LookupError):
        CLI.prepare(rb, mb)
    assert seen["rows"] == orig and (rb / "rows.json").read_bytes() == b"swapped"
    assert seen["macro"] == (mb / MI.MACRO_RUN / MI.MACRO_FILE).read_bytes()
    assert rb not in seen["b8"].parents and seen["b8"] != rb and not seen["b8"].exists()
    assert seen["b6"] != mb and not seen["b6"].exists()  # 시장 원본도 사본만
    monkeypatch.setitem(FX.SHA, "rows.json", "0" * 64)
    with pytest.raises(FV.VerifyStop, match="해시 다름"):
        CLI.prepare(rb, mb)


# ── 실행 스크립트(공식 1회 · 잠금 · 설정 먼저 · 시도 기록 · 다시 해시한 변조 · 두 CheckRequired) ──
def _wire(monkeypatch, tmp_path):
    w, rb, mb, sha = _synthetic(tmp_path)
    files = {f"{run}/{rel}": MI.SHA[rel] for run, rel in CLI.MI_FILES}
    src = MI.Sources({}, {}, {}, files)
    monkeypatch.setattr(CLI, "prepare", lambda a, b: (w, FX.counts(w), src))
    monkeypatch.setattr(FV, "ROWS_SHA", sha["rows"])
    monkeypatch.setattr(FV, "MACRO_SHA", sha["macro"])
    monkeypatch.setitem(FX.SHA, "rows.json", sha["rows"])
    monkeypatch.setitem(FX.SHA, "macro.csv", sha["macro"])
    return tmp_path / "root", rb, tmp_path / "mk"


def _main(cmd, root, rb, mb):
    return CLI.main([cmd], root=root, rows_base=rb, macro_base=mb)


def _run_dir(root: Path) -> Path:
    (d,) = [p for p in root.iterdir() if p.is_dir()]
    return d


def test_run_once_then_verify_match(monkeypatch, tmp_path, capsys):
    root, rb, mb = _wire(monkeypatch, tmp_path)
    assert _main("verify", root, rb, mb) == 2 and not root.exists()  # 기록 폴더 없음
    assert _main("run", root, rb, mb) == 0
    d = _run_dir(root)
    meta = json.loads((d / "run.json").read_text())
    assert sorted(meta["files"]) == sorted(CLI.OUT)
    assert all(_sha(d / n) == h for n, h in meta["files"].items())
    cfg = json.loads((d / "config.json").read_text())
    assert cfg["rules"]["tie"] == 1e-12 and set(cfg["code"]) == set(CLI.CODE)
    assert _main("verify", root, rb, mb) == 0
    (v,) = root.glob("verify_*.json")
    assert json.loads(v.read_text())["status"] == "MATCH"
    assert not (d / "verify.json").exists()
    monkeypatch.setattr(CLI, "prepare", lambda a, b: pytest.fail("입력 다시 읽음"))
    assert _main("run", root, rb, mb) == 2
    assert "이미 있음" in capsys.readouterr().out.splitlines()[-1]
    with monkeypatch.context() as m:  # 예상 밖 예외도 확인 필요 기록 1개(r2 F4)
        m.setattr(FV, "recompute", lambda *a, **k: [][0])
        assert _main("verify", root, rb, mb) == 2
    # 같은 JSON · 다른 바이트로 바꿔치기: 이번 검산은 확인한 바이트만 해석(MATCH)
    res = d / "result.json"
    _swap_after_read(monkeypatch, res, res.read_bytes() + b"\n")
    assert _main("verify", root, rb, mb) == 0
    assert _main("verify", root, rb, mb) == 2  # 다음 검산: run.json 해시와 다름
    got = [json.loads(p.read_bytes()) for p in root.glob("verify_*.json")]
    assert sorted(g["status"] for g in got) == ["CHECK_REQUIRED"] * 2 + ["MATCH"] * 2
    errs = sorted(str(g["error"]).split(":")[0] for g in got)
    assert errs == ["CheckRequired", "IndexError", "None", "None"]


def test_second_run_during_first_is_refused_by_lock(monkeypatch, tmp_path):
    root, rb, mb = _wire(monkeypatch, tmp_path)
    real, inner = CLI.prepare, []

    def prep(a, b):  # 첫 실행이 입력을 준비하는 사이 두 번째 실행(r1 F1)
        if not inner:
            inner.append(_main("run", root, rb, mb))
        return real(a, b)

    monkeypatch.setattr(CLI, "prepare", prep)
    assert _main("run", root, rb, mb) == 0
    assert inner == [2] and _run_dir(root).is_dir()


TAMPER = {  # 기대 M 불일치 · K 종류 다름 · C 대조 전 멈춤(모두 기록 1개 · r2 F4)
    "headline": ("result.json", ("first_page", "headline"), "x", "M"),
    "nan": ("result.json", ("combined", "all"), float("nan"), "C"),
    "now_ret": ("rows_fx.json", ("rows", 50, "now", "ret"), 0.5, "M"),
    "rules": ("config.json", ("rules", "thin"), 4, "M"),
    "counts": ("config.json", ("counts", "box", "all", "zero"), 1, "M"),
    "inputs": ("config.json", ("inputs", "report.json"), "0" * 64, "M"),
    "report": ("report.md", None, ("박스권".encode(), "상자".encode()), "M"),
    "run_status": ("run.json", ("status",), "FAIL", "C"),
    "count_float": ("config.json", ("counts", "box", "all", "up"), float, "K"),
    "huge_int": ("result.json", ("combined", "all"), lambda x: 10**400, "K"),
    "bool_int": ("result.json", ("judgment", "close"), int, "K"),
    "inf_text": ("result.json", None, (b'"step": 2', b'"step": 1e400'), "C"),
    "dup_key": ("result.json", None, (b"{", b'{"\\ud800":0,"\\ud800":0,', 1), "C"),
}


@pytest.mark.parametrize("case", sorted(TAMPER))
def test_verify_catches_tamper_with_rehashed_run_json(monkeypatch, tmp_path, case):
    root, rb, mb = _wire(monkeypatch, tmp_path)
    assert _main("run", root, rb, mb) == 0
    d = _run_dir(root)
    name, path, v, want = TAMPER[case]
    raw = (d / name).read_bytes()
    if path is None:
        data = raw.replace(*v)
    else:
        o = json.loads(raw)
        _set(o, path, v)
        data = json.dumps(o).encode()
    assert data != raw
    (d / name).write_bytes(data)
    if name != "run.json":
        meta = json.loads((d / "run.json").read_text())
        meta["files"][name] = hashlib.sha256(data).hexdigest()
        (d / "run.json").write_text(json.dumps(meta))
    assert _main("verify", root, rb, mb) == 2
    (rec,) = [json.loads(p.read_bytes()) for p in root.glob("verify_*.json")]
    assert rec["status"] == ("CHECK_REQUIRED" if want == "C" else "MISMATCH")
    assert want != "K" or any("종류 다름" in p for p in rec["problems"])


def test_failed_run_logged_outside_and_blocks_rerun(monkeypatch, tmp_path):
    root, rb, mb = _wire(monkeypatch, tmp_path)
    boom = RuntimeError("boom")
    monkeypatch.setattr(FX, "compute", lambda w: (_ for _ in ()).throw(boom))
    assert _main("run", root, rb, mb) == 2
    (line,) = (root / "attempts.jsonl").read_text().splitlines()
    rec = json.loads(line)
    assert (rec["stage"], rec["present"]) == ("compute", ["config.json"])
    assert "boom" in rec["error"]
    assert _main("run", root, rb, mb) == 2


@pytest.mark.parametrize("cls", [CheckRequired, RCCheck, FV.VerifyStop])
def test_check_required_classes_exit_2(monkeypatch, capsys, cls):
    err = cls("입력 확인 필요: x")
    monkeypatch.setattr(CLI, "count", lambda a, b: (_ for _ in ()).throw(err))
    assert CLI.main(["count"]) == 2
    out = json.loads(capsys.readouterr().out.splitlines()[-1].removeprefix("RESULT "))
    assert out == {"status": "CHECK_REQUIRED", "error": "입력 확인 필요: x"}


# ── 실제 입력(읽기 전용 · 있으면) — 분모 · 공표 요약 · 손계산 3행만(환율 조건 성과 아님) ──
REAL = (REPO / FX.POC8_01_RUN / "rows.json").is_file()
REAL = REAL and (REPO / MI.RESEARCH / MI.MACRO_RUN / MI.MACRO_FILE).is_file()
HANDS = """2021-01-08 up 2021-01-06 1086.449951171875 2020-12-09 1084.8599853515625
2023-10-27 down 2023-10-25 1343.6400146484375 2023-09-27 1353.75
2026-08-21 down 2026-08-19 1413.5799560546875 2026-07-22 1479.719970703125"""


@pytest.mark.skipif(not REAL, reason="POC8-01 · POC6-19 원본이 이 기기에 없음")
def test_real_inputs_match_plan_denominators_and_hand_rows():
    out = CLI.count(REPO / FX.POC8_01_RUN, REPO / MI.RESEARCH)
    assert out["weeks"] == 294 and out["lag_days"] == {2: 293, 3: 1}
    got = {s["j"]: s for s in out["samples"]}
    for line in HANDS.splitlines():
        j, s, ld, lc, bd, bc = line.split()
        g, lc, bc = got[j], float(lc), float(bc)
        assert (g["sign"], g["latest"], g["base"]) == (s, [ld, lc], [bd, bc])
        assert g["value"] == lc / bc - 1.0
