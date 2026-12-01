"""POC7-07 가중치 재선택 — 창 · 선택 · 시간 순서 · 교체 · 판정 · 기록 흐름 · 검산(합성 봉인 DB · 라이브 DB 안 엶)."""

from __future__ import annotations

import dataclasses
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pytest

from app.candidate_rolling import crosscheck as CC
from app.candidate_rolling import flow as FL
from app.candidate_rolling import records as RR
from app.candidate_rolling import study as ST
from app.candidate_rolling import verify as VF
from app.candidate_rolling import window as WN
from app.candidate_rolling.protocol import (
    BASE,
    COMBOS,
    DEFAULT,
    ROLL,
    TIE_EPS,
    CheckRequired,
    Config,
)
from tests import _krx_fixture as KF

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)
W25, W50, W75 = COMBOS


def _at(minute: int) -> datetime:
    return NOW.replace(minute=minute)


def _cal(n: int, start: str = "2024-01-01") -> list[str]:
    """평일 달력(시험용)."""
    from datetime import date, timedelta

    d, out = date.fromisoformat(start), []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def _used(d: dict[str, dict[str, float]] | None = None) -> dict:
    d = d or {r: {c: 0.0 for c in COMBOS} for r in ("high", "small")}
    return {"state": "USED", "d": d}


def _flat(v25: float, v50: float, v75: float) -> dict:
    return _used({r: {W25: v25, W50: v50, W75: v75} for r in ("high", "small")})


# ── 창 · 자리 ─────────────────────────────────────────────────


def test_metas_signal_is_last_trading_day_and_exit_is_plus_six():
    cal = _cal(30)
    ms = WN.metas(cal)
    assert [m["signal"] for m in ms][:2] == ["2024-01-05", "2024-01-12"]
    m = ms[0]
    i = cal.index(m["signal"])
    assert m["exit"] == cal[i + 6] and m["after"] == cal[i + 7]


def test_slots_exit_on_t_is_not_yet_and_exit_after_t_is_not_scheduled():
    cal = _cal(40)
    ms = WN.metas(cal)
    t = ms[4]["signal"]
    sl = WN.slots(ms, t, 52)
    # 두 주 전 = 청산일이 이번 주 월요일 → 사용 가능 · 한 주 전 = 청산일이 다음 주 → 예정 아님
    assert sl[-1]["signal"] == ms[2]["signal"] and sl[-1]["available"]
    assert all(s["signal"] != ms[3]["signal"] for s in sl)
    # 청산일 = t 인 경계(연휴로 t 주 금요일에 청산) — 예정이지만 결과 공개 전
    ms2 = [dict(m) for m in ms]
    ms2[3] = {**ms2[3], "exit": t, "after": cal[cal.index(t) + 1]}
    sl2 = WN.slots(ms2, t, 52)
    edge = [s for s in sl2 if s["signal"] == ms[3]["signal"]][0]
    assert not edge["available"] and edge["exit_at"] == f"{t}T09:00:00+09:00"
    assert WN.state_of(edge, {ms[3]["signal"]: _used()}) == "NOT_YET"


def test_slots_keep_last_window_oldest_first():
    ms = WN.metas(_cal(200))
    t = ms[30]["signal"]
    sl = WN.slots(ms, t, 6)
    assert len(sl) == 6
    assert [s["signal"] for s in sl] == [m["signal"] for m in ms[23:29]]


def test_state_precedence_after_sealed_and_reasons():
    s = {"signal": "x", "available": True}
    assert WN.state_of(s, {}) == "AFTER_SEALED"
    assert WN.state_of(s, {"x": {"state": "IMMATURE"}}) == "AFTER_SEALED"
    for st in ("WEEK", "FEW", "PRICE", "USED"):
        assert WN.state_of(s, {"x": {"state": st}}) == st
    assert WN.state_of({**s, "available": False}, {}) == "NOT_YET"


# ── 선택 ─────────────────────────────────────────────────────


def _res(ms, f):
    return {m["signal"]: f(i) for i, m in enumerate(ms)}


def test_choose_short_uses_default_and_counts_used():
    ms = WN.metas(_cal(200))
    t = ms[20]["signal"]
    res = _res(ms, lambda i: _flat(0.01, 0.0, 0.0) if i % 2 else {"state": "PRICE"})
    got = WN.choose(t, ms, res, 10, 6)
    assert got["n_scheduled"] == 10 and got["n_used"] == 5
    assert got["default"] and got["chosen"] == DEFAULT and got["ties"] == []
    got2 = WN.choose(t, ms, res, 10, 5)
    assert not got2["default"] and got2["chosen"] == W25


def test_choose_score_is_mean_of_range_means():
    ms = WN.metas(_cal(100))
    t = ms[10]["signal"]
    d = {
        "high": {W25: 0.004, W50: 0.0, W75: -0.001},
        "small": {W25: -0.006, W50: 0.001, W75: 0.0},
    }
    res = _res(ms, lambda i: _used(d))
    got = WN.choose(t, ms, res, 4, 4)
    assert got["score"][W25] == pytest.approx(-0.001)
    assert got["score"][W50] == pytest.approx(0.0005)
    assert got["chosen"] == W50


@pytest.mark.parametrize(
    "vals,want",
    [
        ((0.001, 0.001, 0.001), W50),  # 셋 같음 → 50
        ((0.002, 0.001, 0.002), W25),  # 25 · 75 같음 → 25
        ((0.001, 0.0005, 0.001 + TIE_EPS / 2), W25),  # eps 안 → 동률
        ((0.001, 0.0005, 0.001 + 3 * TIE_EPS), W75),  # eps 밖 → 큰 값
    ],
)
def test_choose_tie_order_within_eps(vals, want):
    ms = WN.metas(_cal(100))
    t = ms[10]["signal"]
    got = WN.choose(t, ms, _res(ms, lambda i: _flat(*vals)), 4, 4)
    assert got["chosen"] == want


def test_choose_ignores_results_of_t_and_later():
    """시간 순서 — t 날짜 이후(t 포함) 결과를 바꿔도 과거 점수 · 선택이 같다(판정 §2 불변 대상)."""
    ms = WN.metas(_cal(200))
    t = ms[25]["signal"]
    rng = np.random.default_rng(1)
    base = _res(ms, lambda i: _flat(*rng.normal(0, 0.01, 3)))
    got = WN.choose(t, ms, base, 8, 6)
    changed = {s: (_flat(9.0, -9.0, 9.0) if s >= t else v) for s, v in base.items()}
    # 청산일이 t 인 주도 결과를 바꿔 본다(결과 공개 전 자리)
    again = WN.choose(t, ms, changed, 8, 6)
    assert again["chosen"] == got["chosen"] and again["score"] == got["score"]
    assert again["means"] == got["means"]


def test_last_computable_goes_back_to_enough_weeks():
    ms = WN.metas(_cal(200))
    res = _res(ms, lambda i: _flat(0.0, 0.0, 0.01) if i < 20 else {"state": "IMMATURE"})
    t = ms[35]["signal"]
    assert WN.choose(t, ms, res, 6, 4)["default"]
    last = WN.last_computable(t, ms, res, 6, 4)
    assert last is not None and not last["default"] and last["chosen"] == W75
    assert last["signal"] < t
    assert WN.last_computable(ms[3]["signal"], ms, res, 6, 4) is None


# ── 묶음 · 교체 · 판정 ─────────────────────────────────────────


def _row(sig, chosen, picks_by, all_ok=True, status="OK"):
    rng = {}
    for r in ("high", "small"):
        pk = {**picks_by, ROLL: picks_by[chosen]}
        ret = {m: 0.01 for m in pk}
        slots = {
            m: [{"code": c, "entry": "OK", "exit": "OK", "why": None} for c in v]
            for m, v in pk.items()
        }
        rng[r] = {"status": "OK", "picks": pk}
        for key in ("base", "alt", "cost40"):
            rng[r][key] = {
                "ret": dict(ret),
                "slots": slots,
                "kodex": 0.0,
                "all": all_ok,
            }
    return {
        "signal": sig,
        "sub": "2021-01-01",
        "status": status,
        "chosen": chosen,
        "default": False,
        "ranges": rng,
    }


def test_rolling_turnover_compares_weeks_each_with_its_own_chosen_weight():
    a = {
        BASE: ["A", "B", "C"],
        W25: ["A", "B", "D"],
        W50: ["E", "F", "G"],
        W75: ["E", "F", "G"],
    }
    b = {
        BASE: ["A", "B", "C"],
        W25: ["A", "B", "D"],
        W50: ["E", "F", "H"],
        W75: ["E", "F", "G"],
    }
    rs = [_row("2021-01-08", W25, a), _row("2021-01-15", W50, b)]
    sh = ST.shaped(rs, ROLL, DEFAULT, "base")
    t = sh[1]["ranges"]["high"]
    # 재선택: 앞 주 W25 [A,B,D] → 이번 주 W50 [E,F,H] = 3 개 새로 · 50:50: [E,F,G] → [E,F,H] = 1 개
    assert (t["turn_exp"], t["turn_base"]) == (3, 1)
    assert sh[0]["ranges"]["high"]["turn_exp"] is None


def test_turnover_pairs_kept_when_prices_missing_and_reset_on_bad_week():
    p = {
        BASE: ["A", "B", "C"],
        W25: ["A", "B", "D"],
        W50: ["A", "B", "D"],
        W75: ["A", "B", "D"],
    }
    rs = [
        _row("w1", W50, p),
        _row("w2", W50, p, all_ok=False),  # 가격 결측 — 교체 쌍은 남김
        _row("w3", W50, p, status="LAG_SHORT"),
        _row("w4", W50, p),
    ]
    rs[2]["ranges"] = {}
    sh = ST.shaped(rs, ROLL, BASE, "base")
    assert sh[1]["ranges"]["high"]["turn_exp"] == 0
    assert sh[1]["ranges"]["high"]["base"]["d"] is None  # 평가 주는 아님
    assert sh[3]["ranges"]["high"]["turn_exp"] is None  # 앞 주가 OK 아님 → 쌍 없음


def test_same_set_different_order_is_zero_difference():
    assert ST.diff(["A", "B", "C"], ["C", "A", "B"], 0.5, 0.1) == 0.0
    assert ST.diff(["A", "B", "D"], ["C", "A", "B"], 0.5, 0.1) == pytest.approx(0.4)


def _s(
    delta=0.001,
    lo=0.0001,
    sub_wins=2,
    diff_weeks=30,
    turn_more=0.1,
    valid=100,
    scheduled=100,
    unc=0.0,
):
    return {
        "delta": delta, "bootstrap": {"lo": lo, "hi": 0.01}, "sub_wins": sub_wins,
        "diff_weeks": diff_weeks, "turn_more": turn_more, "valid": valid,
        "scheduled": scheduled, "unconfirmed_share": unc,
    }  # fmt: skip


def _sm(rb=None, rf=None, rba=None, rfa=None):
    return {
        "roll_base": {"base": rb or _s(), "alt": rba or _s()},
        "roll_fixed": {"base": rf or _s(), "alt": rfa or _s()},
    }


def test_judge_order_and_conditions():
    assert ST.judge(_sm())["code"] == "CANDIDATE"
    assert ST.judge(_sm(rb=_s(valid=79)))["code"] == "UNDECIDABLE"
    assert ST.judge(_sm(rf=_s(unc=0.06)))["code"] == "UNDECIDABLE"
    assert ST.judge(_sm(rf=_s(delta=0.0)))["code"] == "NOT_OBSERVED"
    assert ST.judge(_sm(rb=_s(delta=-0.001)))["label"] == "추가 효용 미관측"
    assert ST.judge(_sm(rb=_s(lo=-0.001)))["code"] == "RETRO"
    assert ST.judge(_sm(rf=_s(turn_more=0.6)))["code"] == "RETRO"
    assert ST.judge(_sm(rfa=_s(sub_wins=1)))["code"] == "RETRO"


def test_judge_26_weeks_counted_once_against_fixed():
    # 1개월 비교의 달라진 주는 26 미만이어도 연구 후보 조건이 아님(판정 M5 · 50:50 대비 한 번)
    assert ST.judge(_sm(rb=_s(diff_weeks=3)))["code"] == "CANDIDATE"
    assert ST.judge(_sm(rf=_s(diff_weeks=25)))["code"] == "RETRO"
    assert ST.judge(_sm(rfa=_s(diff_weeks=25)))["code"] == "RETRO"
    assert ST.judge(_sm(rf=_s(diff_weeks=26)))["code"] == "CANDIDATE"


# ── 기록 흐름(합성 봉인 DB) ─────────────────────────────────────


def _sealed(tmp: Path) -> tuple[Path, str]:
    dates = KF.trading_dates(170, start=20210104)
    rng = np.random.default_rng(7)
    specs = {"069500": ("KODEX 200", 0.0003)}
    for k in range(40):
        specs[f"T{k:05d}"] = (f"TEST {k}", rng.normal(0, 0.002))
    maps = []
    for code, (name, drift) in specs.items():
        r = drift + rng.normal(0, 0.012, len(dates))
        maps.append(
            KF.series_rows(
                code, dates, list(np.round(10000 * np.cumprod(1 + r), 0)), name=name
            )
        )
    db = tmp / "sealed.sqlite"
    return db, KF.build_sealed_db(db, KF.rows_by_date(*maps))


def make_cfg(tmp: Path, root: Path) -> Config:
    db, content = _sealed(tmp)
    return Config(
        db=db,
        file_sha=None,
        content_sha=content,
        root=root,
        ref_root=tmp / "no_ref",
        spans={
            "history": ("2021-01-01", "2021-03-31"),
            "confirm": ("2021-04-01", "2021-07-30"),
            "after": ("2021-07-31", "2021-12-31"),
        },
        subs=(
            ("2021-04-01", "2021-05-15"),
            ("2021-05-16", "2021-06-30"),
            ("2021-07-01", "2021-07-30"),
        ),
        window=6,
        min_valid=4,
        expected=None,
    )


def build_flow(tmp: Path) -> dict:
    """합성 봉인 DB 로 count → lock → run → verify 한 판(이 파일 · AC1 대조 시험 파일이 같이 씀)."""
    cfg = make_cfg(tmp, tmp / "out")
    cnt = FL.count(cfg, _at(0))
    cfg = dataclasses.replace(cfg, expected=cnt["counts"])
    out = {"cfg": cfg, "tmp": tmp, "count": cnt, "lock": FL.lock(cfg, _at(1))}
    shutil.copytree(cfg.root, tmp / "pre_run")
    out["run"] = FL.run(cfg, _at(2))
    out["verify"] = VF.verify(cfg, _at(3))
    return out


@pytest.fixture(scope="module")
def flow(tmp_path_factory):
    return build_flow(tmp_path_factory.mktemp("p707").resolve())


def _copy(flow, name: str, src: str = "pre_run") -> Config:
    dst = flow["tmp"] / name
    shutil.copytree(flow["tmp"] / src if src != "out" else flow["cfg"].root, dst)
    return dataclasses.replace(flow["cfg"], root=dst)


def test_flow_end_to_end_and_verify_match(flow):
    assert flow["verify"]["status"] == "MATCH", flow["verify"]["mismatches"][:5]
    rep = flow["run"]["report"]
    sel = rep["selection"]
    assert sel["weeks"] == sum(sel["chosen"].values()) > 0
    for r in ("high", "small"):
        assert rep["judge"][r]["code"] in (
            "UNDECIDABLE",
            "NOT_OBSERVED",
            "CANDIDATE",
            "RETRO",
        )
        sm = rep["summary"][r]
        assert set(sm) == {
            "roll_base",
            "roll_fixed",
            "w0.25_base",
            "w0.5_base",
            "w0.75_base",
            "w0.5_base_pairset",
        }
        # 40bp 는 기본과 같은 평가 주 · 대안은 따로 셈
        assert sm["roll_base"]["cost40"]["valid"] == sm["roll_base"]["base"]["valid"]
    w = rep["worked"]
    assert w["slots"] and all(
        (s["d"] is None) == (s["state"] != "USED") for s in w["slots"]
    )


def test_rows_rolling_is_chosen_weight_basket(flow):
    fs = RR.DiskFS(flow["cfg"].root)
    lid, _ = RR.latest_lock(fs)
    files = RR.snapshot(fs, lid)["raw"]
    rows = json.loads(files["rows.json"])
    ch = json.loads(files["choices.json"])
    seen = 0
    for x in rows:
        assert x["chosen"] == ch[x["signal"]]["chosen"]
        for g in x["ranges"].values():
            if g.get("status") != "OK":
                continue
            assert g["picks"][ROLL] == g["picks"][x["chosen"]]
            assert g["base"]["ret"][ROLL] == g["base"]["ret"][x["chosen"]]
            seen += 1
    assert seen > 0


def test_lock_needs_expected_and_matching_counts(flow):
    cfg = _copy(flow, "noexp", "pre_run")
    shutil.rmtree(cfg.root / "locks")
    with pytest.raises(CheckRequired, match="기대값이 비어"):
        FL.lock(dataclasses.replace(cfg, expected=None), _at(5))
    bad = json.loads(json.dumps(flow["cfg"].expected))
    bad["window"]["weeks"] += 1
    with pytest.raises(CheckRequired, match="기대값과 다름"):
        FL.lock(dataclasses.replace(cfg, expected=bad), _at(6))


def test_relock_needs_reason_and_run_only_once(flow):
    cfg = _copy(flow, "again", "out")
    with pytest.raises(CheckRequired, match="사유"):
        FL.lock(cfg, _at(7))
    with pytest.raises(CheckRequired, match="이미 실행"):
        FL.run(cfg, _at(8))
    # 결과를 본 뒤(OK) — 같은 코드 · 바뀐 설정은 거부(반박 검토 1 · POC7-05 prepare 규칙)
    with pytest.raises(CheckRequired, match="코드가 앞 잠금"):
        FL.lock(cfg, _at(9), reason="시험 정정")
    with pytest.raises(CheckRequired, match="설정 · 봉인 · 환경 · 분모"):
        FL.lock(dataclasses.replace(cfg, min_valid=2), _at(10), reason="기준 바꿈")


def test_relock_after_results_only_for_code_fix(flow, monkeypatch):
    cfg = _copy(flow, "codefix", "out")
    real = FL.code_hashes
    monkeypatch.setattr(
        FL,
        "code_hashes",
        lambda repo: {**real(repo), "app/candidate_rolling/study.py": "f" * 64},
    )
    lk = FL.lock(cfg, _at(11), reason="코드 결함 정정")
    assert lk["previous_lock"] and lk["previous_run"] == "OK"


def test_relock_after_failed_run_needs_only_reason(flow, monkeypatch):
    cfg = _copy(flow, "afterfail", "pre_run")
    monkeypatch.setattr(
        ST, "summaries", lambda rs: (_ for _ in ()).throw(RuntimeError("중단"))
    )
    with pytest.raises(RuntimeError):
        FL.run(cfg, _at(12))
    monkeypatch.undo()
    lk = FL.lock(dataclasses.replace(cfg, min_valid=3), _at(13), reason="실패 뒤 다시")
    assert lk["previous_run"] == "FAILED"


def test_new_lock_id_must_sort_last(flow, monkeypatch):
    cfg = _copy(flow, "order", "pre_run")
    monkeypatch.setattr(FL, "new_id", lambda now: "20000101T000000Z_00000000")
    with pytest.raises(CheckRequired, match="마지막 순서"):
        FL.lock(cfg, _at(14), reason="시계 뒤로")


def test_run_refuses_when_inputs_differ(flow, monkeypatch):
    cfg = _copy(flow, "differ", "pre_run")
    monkeypatch.setattr(FL, "code_hashes", lambda repo: {"x": "0" * 64})
    with pytest.raises(CheckRequired, match="코드가 잠금과 다름"):
        FL.run(cfg, _at(10))
    monkeypatch.undo()
    with pytest.raises(CheckRequired, match="설정이 잠금과 다름"):
        FL.run(dataclasses.replace(cfg, min_valid=3), _at(11))


def test_failed_run_blocks_rerun(flow, monkeypatch):
    cfg = _copy(flow, "fail", "pre_run")

    def boom(*a, **k):
        raise RuntimeError("중단")

    monkeypatch.setattr(ST, "summaries", boom)
    with pytest.raises(RuntimeError):
        FL.run(cfg, _at(12))
    fs = RR.DiskFS(cfg.root)
    lid, _ = RR.latest_lock(fs)
    assert RR.run_state(fs, lid) == "FAILED"
    monkeypatch.undo()
    with pytest.raises(CheckRequired, match="이미 실행"):
        FL.run(cfg, _at(13))


def test_run_state_started_results_and_hash_check(flow):
    cfg = _copy(flow, "states", "out")
    fs = RR.DiskFS(cfg.root)
    lid, _ = RR.latest_lock(fs)
    d = cfg.root / "locks" / lid / "run"
    (d / "run.json").unlink()
    assert RR.run_state(fs, lid) == "RESULTS"
    for n in RR.RUN_FILES:
        (d / n).unlink()
    assert RR.run_state(fs, lid) == "STARTED"
    cfg2 = _copy(flow, "tamper", "out")
    fs2 = RR.DiskFS(cfg2.root)
    lid2, _ = RR.latest_lock(fs2)
    p = cfg2.root / "locks" / lid2 / "run" / "report.md"
    p.write_text(p.read_text(encoding="utf-8") + "x", encoding="utf-8")
    with pytest.raises(CheckRequired, match="해시"):
        RR.snapshot(fs2, lid2)


def test_verify_catches_changed_result(flow, monkeypatch):
    cfg = _copy(flow, "vbad", "out")
    rc = VF.recompute(cfg)
    t = next(iter(rc["choices"]))
    rc["choices"][t]["chosen"] = W75 if rc["choices"][t]["chosen"] != W75 else W25
    got = VF.verify(cfg, _at(14), got=rc)
    assert got["status"] == "MISMATCH" and any(
        "choices" in m for m in got["mismatches"]
    )


def _ev(ret_high: dict, ret_small: dict) -> dict:
    def g(ret):
        pk = {
            BASE: ["A", "B", "C"],
            W25: ["A", "B", "D"],
            W50: ["A", "D", "E"],
            W75: ["D", "E", "F"],
        }
        return {"status": "OK", "picks": pk, "base": {"ret": ret}}

    return {"high": g(ret_high), "small": g(ret_small)}


def test_results_need_all_four_baskets_in_both_ranges():
    full = {BASE: 0.01, W25: 0.02, W50: 0.03, W75: 0.04}
    weeks = [{"signal": s, "status": "OK"} for s in ("w1", "w2", "w3")]
    evals = {
        "w1": _ev(full, full),
        "w2": _ev(full, {**full, W75: None}),  # 소폭 오른 범위 한 묶음만 가격 미확인
        "w3": {"high": {"status": "FEW"}, "small": _ev(full, full)["small"]},
    }
    got = ST.results(weeks, evals)
    assert got["w1"]["state"] == "USED"
    assert got["w1"]["d"]["high"][W25] == pytest.approx(0.01)
    assert got["w2"] == {"state": "PRICE"}
    assert got["w3"] == {"state": "FEW"}
    assert ST.results([{"signal": "w4", "status": "IMMATURE"}], {}) == {
        "w4": {"state": "IMMATURE"}
    }


def test_run_refuses_when_turn_denominator_differs_from_lock(flow, monkeypatch):
    cfg = _copy(flow, "turns", "pre_run")
    real = ST.summaries

    def off_by_one(rs):
        sm = real(rs)
        sm["high"]["roll_base"]["base"]["turn_weeks"] += 1
        return sm

    monkeypatch.setattr(ST, "summaries", off_by_one)
    with pytest.raises(CheckRequired, match="교체 분모"):
        FL.run(cfg, _at(15))


# ── 연휴 달력(결과 공개 전 자리를 처음부터 끝까지 · 반박 검토 권고) ──────────────

HOLIDAYS = {
    "20210610",
    "20210611",
    "20210614",
    "20210615",
    "20210923",
    "20210924",
    "20210927",
    "20210928",
}


def _holiday_cfg(tmp: Path) -> Config:
    dates = [d for d in KF.trading_dates(300, start=20210104) if d not in HOLIDAYS]
    rng = np.random.default_rng(5)
    r = 0.0003 + rng.normal(0, 0.01, len(dates))
    maps = [
        KF.series_rows(
            "069500",
            dates,
            list(np.round(10000 * np.cumprod(1 + r), 0)),
            name="KODEX 200",
        )
    ]
    for k in range(40):
        r = rng.normal(0, 0.003) + rng.normal(0, 0.015, len(dates))
        maps.append(
            KF.series_rows(
                f"T{k:05d}",
                dates,
                list(np.round(10000 * np.cumprod(1 + r), 0)),
                name=f"TEST {k}",
            )
        )
    db = tmp / "h.sqlite"
    content = KF.build_sealed_db(db, KF.rows_by_date(*maps))
    return Config(
        db=db,
        file_sha=None,
        content_sha=content,
        root=tmp / "out",
        ref_root=tmp / "ref",
        spans={
            "history": ("2021-01-01", "2021-04-30"),
            "confirm": ("2021-05-01", "2021-12-31"),
            "after": ("2022-01-01", "2022-12-31"),
        },
        subs=(
            ("2021-05-01", "2021-07-15"),
            ("2021-07-16", "2021-09-30"),
            ("2021-10-01", "2021-12-31"),
        ),
        window=8,
        min_valid=5,
        expected=None,
    )


def _holiday_run(tmp: Path) -> tuple[Config, dict]:
    cfg = _holiday_cfg(tmp)
    cfg = dataclasses.replace(cfg, expected=FL.count(cfg, _at(0))["counts"])
    FL.lock(cfg, _at(1))
    FL.run(cfg, _at(2))
    return cfg, VF.verify(cfg, _at(3))


def test_holiday_not_yet_slot_end_to_end(tmp_path):
    cfg, ver = _holiday_run(tmp_path)
    assert cfg.expected["window"][
        "not_yet"
    ], "연휴 달력에 결과 공개 전 자리가 있어야 함"
    assert ver["status"] == "MATCH", ver["mismatches"][:3]
    fs = RR.DiskFS(cfg.root)
    lid, _ = RR.latest_lock(fs)
    files = RR.snapshot(fs, lid)["raw"]
    ch = json.loads(files["choices.json"])
    t, s = cfg.expected["window"]["not_yet"][0]
    slot = [x for x in ch[t]["slots"] if x["signal"] == s][0]
    assert slot["state"] == "NOT_YET" and slot["exit"] == t


def test_holiday_lookahead_bug_is_caught_by_verify(tmp_path, monkeypatch):
    real = WN.slots

    def leaky(ms, t, window):
        out = real(ms, t, window)
        for x in out:
            x["available"] = True  # 공표 시각을 무시하는 결함
        return out

    monkeypatch.setattr(WN, "slots", leaky)
    _, ver = _holiday_run(tmp_path)
    assert ver["status"] == "MISMATCH"


# ── 검증자 r1 F1 ~ F3(2026-12-01) ──────────────────────────────


def _rewrite(cfg: Config, name: str, edit) -> None:
    """검증자 재현과 같은 판 — 결과 파일을 바꾸고 실행 기록의 그 해시도 함께 바꿈(해시 검사로는 못 잡음)."""
    from app.entry_timing.protocol import dumps

    lid, _ = RR.latest_lock(RR.DiskFS(cfg.root))
    d = cfg.root / "locks" / lid / "run"
    raw = edit((d / name).read_bytes())
    (d / name).write_bytes(raw)
    rec = json.loads((d / "run.json").read_bytes())
    rec["files"][name] = RR.sha(raw)
    (d / "run.json").write_bytes(dumps(rec))


def _json_edit(fn):
    from app.entry_timing.protocol import dumps

    def go(raw: bytes) -> bytes:
        obj = json.loads(raw)
        fn(obj)
        return dumps(obj)

    return go


def _bump_worked(o: dict) -> None:
    o["worked"]["n_used"] += 1


@pytest.mark.parametrize(
    "name, edit, where",
    [
        (
            "report.md",
            lambda raw: raw.replace(
                "## high — ".encode(), "## high — 연구 후보 · ".encode(), 1
            ),
            "report.md",
        ),
        ("report.json", _json_edit(_bump_worked), "report.worked.n_used"),
        ("report.json", _json_edit(lambda o: o.update(extra=1)), "report: 칸 다름"),
        ("report.json", _json_edit(lambda o: o.update(note="다른 글")), "report.note"),
        (
            "report.json",
            _json_edit(lambda o: o.update(created_at="2026-01-01T00:00:00+00:00")),
            "report.created_at",
        ),
        ("deltas.json", _json_edit(lambda o: o.update(schema="x")), "deltas.schema"),
    ],
    ids=["md", "worked", "extra", "note", "created", "deltas"],
)
def test_verify_covers_every_run_file_field(flow, request, name, edit, where):
    cfg = _copy(flow, "cover_" + request.node.callspec.id, "out")
    _rewrite(cfg, name, edit)
    got = VF.verify(cfg, _at(20))
    assert got["status"] == "MISMATCH" and any(
        where in m for m in got["mismatches"]
    ), got["mismatches"][:5]


def test_verify_catches_runner_writing_wrong_report_text_or_worked(flow, monkeypatch):
    real_md, real_worked = FL.report_md, FL.worked_case
    monkeypatch.setattr(
        FL,
        "report_md",
        lambda rep: real_md(rep).replace("## high — ", "## high — 연구 후보 · ", 1),
    )
    cfg = _copy(flow, "runner_md", "pre_run")
    FL.run(cfg, _at(21))
    got = VF.verify(cfg, _at(22))
    assert got["status"] == "MISMATCH" and any(
        m.startswith("report.md") for m in got["mismatches"]
    ), got["mismatches"][:5]

    def wrong(ch, res):
        w = real_worked(ch, res)
        w["chosen"] = W75 if w["chosen"] != W75 else W25
        return w

    monkeypatch.setattr(FL, "report_md", real_md)
    monkeypatch.setattr(FL, "worked_case", wrong)
    cfg2 = _copy(flow, "runner_worked", "pre_run")
    FL.run(cfg2, _at(23))
    got = VF.verify(cfg2, _at(24))
    assert got["status"] == "MISMATCH" and any(
        "report.worked.chosen" in m for m in got["mismatches"]
    ), got["mismatches"][:5]


def test_verify_record_sorts_last_even_if_clock_goes_back(flow):
    from app.candidate_rolling import page as PG

    cfg = _copy(flow, "clockback", "out")
    fs = RR.DiskFS(cfg.root)
    old = RR.ids(fs, "verify", dirs=False)
    rc = VF.recompute(cfg)
    t = next(iter(rc["choices"]))
    rc["choices"][t]["chosen"] = W75 if rc["choices"][t]["chosen"] != W75 else W25
    back = datetime(2020, 1, 1, tzinfo=timezone.utc)  # 시계가 뒤로 감
    got = VF.verify(cfg, back, got=rc)
    assert got["status"] == "MISMATCH" and got["id"] > max(old)
    assert got["created_at"] == back.isoformat()  # 실제 시각은 기록에 그대로
    lid, _ = RR.latest_lock(fs)
    snap = RR.snapshot(fs, lid)
    assert RR.verify_view(fs, lid, snap)["status"] == "MISMATCH"
    assert PG.official(cfg)["verify"]["status"] == "MISMATCH"


@pytest.mark.parametrize("what", ["report", "lock", "weeks", "runjson"])
def test_match_not_reused_after_run_files_change(flow, what):
    from app.candidate_rolling import page as PG
    from app.entry_timing.protocol import dumps

    cfg = _copy(flow, "changed_" + what, "out")
    fs = RR.DiskFS(cfg.root)
    lid, _ = RR.latest_lock(fs)
    if what == "report":
        _rewrite(cfg, "report.md", lambda raw: raw + "덧붙임\n".encode())
    elif what == "weeks":  # 화면은 쓰지 않지만 검산이 읽은 근거(재검토 D2)
        p = cfg.root / "locks" / lid / "weeks.json"
        p.write_bytes(p.read_bytes() + b"\n")
    elif what == "runjson":  # 보고 created_at 의 근거(재검토 D2)
        rp = cfg.root / "locks" / lid / "run" / "run.json"
        rec = json.loads(rp.read_bytes())
        rec["created_at"] = "2021-01-01T00:00:00+00:00"
        rp.write_bytes(dumps(rec))
    else:
        p = cfg.root / "locks" / lid / "lock.json"
        lk = json.loads(p.read_bytes())
        lk["created_at"] = "2021-01-01T00:00:00+00:00"
        p.write_bytes(dumps(lk))
        rp = cfg.root / "locks" / lid / "run" / "run.json"
        rec = json.loads(rp.read_bytes())
        rec["lock_sha256"] = RR.sha(p.read_bytes())
        rp.write_bytes(dumps(rec))
    snap = RR.snapshot(fs, lid)  # 해시가 서로 맞는 다른 판
    assert RR.verify_view(fs, lid, snap)["status"] == "CHANGED"
    assert PG.official(cfg)["verify"]["status"] == "CHANGED"


def test_verify_record_status_must_agree_with_mismatches(flow):
    from app.candidate_rolling import page as PG
    from app.entry_timing.protocol import dumps

    cfg = _copy(flow, "vshape", "out")
    fs = RR.DiskFS(cfg.root)
    vid = RR.ids(fs, "verify", dirs=False)[-1]
    p = cfg.root / "verify" / f"{vid}.json"
    rec = json.loads(p.read_bytes())
    assert rec["status"] == "MATCH"
    rec["mismatches"] = ["x"]
    p.write_bytes(dumps(rec))
    lid, _ = RR.latest_lock(fs)
    snap = RR.snapshot(fs, lid)
    with pytest.raises(CheckRequired, match="status 와 어긋남"):
        RR.verify_view(fs, lid, snap)
    assert PG.official(cfg)["state"] == "error"


def test_cli_exit_code_two_when_result_needs_check(monkeypatch, capsys):
    from app.candidate_rolling import page as PG
    from scripts import run_candidate_rolling as CLI

    def rec(st):
        return {
            "id": "x",
            "status": st,
            "checked": 1,
            "mismatches": [] if st == "MATCH" else ["y"],
        }

    for st, code in (("MATCH", 0), ("MISMATCH", 2)):
        monkeypatch.setattr(VF, "verify", lambda cfg, now, st=st: rec(st))
        monkeypatch.setattr(CC, "check", lambda cfg, now, st=st: rec(st))
        assert CLI.main(["verify"]) == code
        assert CLI.main(["check"]) == code
    ok_rep = {"judge": {}}
    cases = [
        ({"state": "none"}, 0),
        ({"state": "error", "why": "x"}, 2),
        ({"state": "ok", "verify": None, "report": ok_rep}, 2),
        (
            {
                "state": "ok",
                "verify": {"id": "v", "status": "MISMATCH"},
                "report": ok_rep,
            },
            2,
        ),
        (
            {
                "state": "ok",
                "verify": {"id": "v", "status": "CHANGED"},
                "report": ok_rep,
            },
            2,
        ),
        (
            {"state": "ok", "verify": {"id": "v", "status": "MATCH"}, "report": ok_rep},
            0,
        ),
    ]
    for off, code in cases:
        data = {
            "week": {},
            "gate": {"code": "OK"},
            "official": off,
            "selection": None,
            "last": None,
            "candidates": None,
        }
        monkeypatch.setattr(PG, "latest", lambda cfg, db, now, data=data: data)
        assert CLI.main(["page"]) == code, off
    out = capsys.readouterr().out.strip().splitlines()
    assert all(x.startswith("RESULT ") for x in out)


@pytest.mark.parametrize(
    "field, want",
    [
        ("recipe", "검산 설정이 잠금 설정과 다름"),
        ("weeks_sha256", "잠금 주 기록 파일 해시"),
    ],
)
def test_verify_checks_lock_recipe_and_weeks_hash(flow, field, want):
    from app.entry_timing.protocol import dumps

    cfg = _copy(flow, "lockfield_" + field, "out")
    lid, _ = RR.latest_lock(RR.DiskFS(cfg.root))
    p = cfg.root / "locks" / lid / "lock.json"
    lk = json.loads(p.read_bytes())
    if field == "recipe":
        lk["recipe"][next(iter(lk["recipe"]))] = "다름"
    else:
        lk["weeks_sha256"] = "0" * 64
    p.write_bytes(dumps(lk))
    rp = cfg.root / "locks" / lid / "run" / "run.json"
    rec = json.loads(rp.read_bytes())
    rec["lock_sha256"] = RR.sha(p.read_bytes())
    rp.write_bytes(dumps(rec))
    got = VF.verify(cfg, _at(40))
    assert got["status"] == "MISMATCH" and any(
        m.startswith(want) for m in got["mismatches"]
    ), got["mismatches"][:5]


def test_record_name_with_impossible_date_is_damage(flow):
    from app.candidate_rolling import page as PG
    from app.entry_timing.protocol import dumps

    cfg = _copy(flow, "baddate", "out")
    fs = RR.DiskFS(cfg.root)
    vid = RR.ids(fs, "verify", dirs=False)[-1]
    rec = json.loads((cfg.root / "verify" / f"{vid}.json").read_bytes())
    rec["id"] = "20261399T000000Z_00000000"  # 13월 99일 — 새 id 규칙이 세지 않는 이름
    (cfg.root / "verify" / f"{rec['id']}.json").write_bytes(dumps(rec))
    off = PG.official(cfg)
    assert off["state"] == "error" and "날짜" in off["why"]


def test_old_format_verify_record_is_not_shown_as_match(flow):
    from app.candidate_rolling import page as PG
    from app.entry_timing.protocol import dumps

    cfg = _copy(flow, "oldfmt", "out")
    fs = RR.DiskFS(cfg.root)
    vid = RR.ids(fs, "verify", dirs=False)[-1]
    p = cfg.root / "verify" / f"{vid}.json"
    rec = json.loads(p.read_bytes())
    assert rec["status"] == "MATCH" and set(rec["files"]) == RR.VERIFY_FILES
    for k in ("weeks.json", "run.json"):
        del rec["files"][k]  # r1 정정 앞 형식
    p.write_bytes(dumps(rec))
    assert PG.official(cfg)["verify"]["status"] == "OLD"
    assert VF.verify(cfg, _at(41))["status"] == "MATCH"  # 다시 검산하면 그 판의 일치
    assert PG.official(cfg)["verify"]["status"] == "MATCH"


def test_page_refuses_settings_different_from_lock(flow):
    from app.candidate_rolling import page as PG

    cfg = _copy(flow, "page_recipe", "out")
    assert PG.official(cfg)["state"] == "ok"
    off = PG.official(dataclasses.replace(cfg, window=cfg.window + 1))
    assert off["state"] == "error" and "설정" in off["why"]


@pytest.mark.parametrize(
    "a, b, same",
    [
        (14.0, 14, False),
        (14, 14.0, False),
        (True, 1, False),
        (1, True, False),
        (0.1, 0.1 + 1e-13, True),
        (0.1, 0.1 + 1e-11, False),
        (None, None, True),
        ({"x": [1, 2.0]}, {"x": [1, 2.0]}, True),
        ({"x": [1, 2]}, {"x": [1, 2.0]}, False),
    ],
)
def test_cmp_compares_types_too(a, b, same):
    bad: list[str] = []
    VF._cmp(a, b, "p", bad, [0])
    assert (not bad) == same, bad


# ── 검증자 r2 F4 · F5(2026-12-01) ──────────────────────────────


@pytest.mark.parametrize("k", [1, 2, 3])
def test_match_only_for_the_bytes_verify_compared(flow, monkeypatch, k):
    """검산 도중 run.json 이 바뀌어도(그 파일 k 번째 읽기 직후) 화면 '일치' = 지금 판을 다시 검산해도 일치(r2 F4)."""
    from app.candidate_rolling import page as PG
    from app.entry_timing.protocol import dumps

    cfg = _copy(flow, f"midway_{k}", "out")
    lid, _ = RR.latest_lock(RR.DiskFS(cfg.root))
    target = cfg.root / "locks" / lid / "run" / "run.json"
    real = RR.DiskFS.read
    seen = [0]

    def read(self, rel):
        raw = real(self, rel)
        if Path(self.root) / rel == target:
            seen[0] += 1
            if seen[0] == k:  # 이 읽기 바로 뒤 실행 시각만 바꿈(형식은 그대로)
                rec = json.loads(raw)
                rec["created_at"] = "2021-01-01T00:00:00+00:00"
                target.write_bytes(dumps(rec))
        return raw

    monkeypatch.setattr(RR.DiskFS, "read", read)
    VF.verify(cfg, _at(50))
    monkeypatch.undo()
    shown = PG.official(cfg)["verify"]["status"]
    again = VF.verify(cfg, _at(51))["status"]
    assert shown != "MATCH" or again == "MATCH", (k, seen[0], shown, again)


@pytest.mark.parametrize("name", ["report.json", "rows.json", "deltas.json"])
def test_unreadable_json_with_matching_hash_is_check_required(flow, name):
    """해시는 맞지만 해석할 수 없는 결과 파일 = 확인 필요(검산 · 대조 · 화면 · r2 F5)."""
    from app.candidate_rolling import page as PG

    cfg = _copy(flow, "badjson_" + name.split(".")[0], "out")
    _rewrite(cfg, name, lambda raw: b"{not json")
    with pytest.raises(CheckRequired, match="해석할 수 없음: " + name):
        VF.verify(cfg, _at(52))
    # 대조는 rows.json 만 해석(나머지는 POC7-05 기준 기록을 읽다 확인 필요 · 합성 폴더엔 기준 기록 없음)
    with pytest.raises(
        CheckRequired,
        match="해석할 수 없음" if name == "rows.json" else "기준 파일을 읽을 수 없음",
    ):
        CC.check(cfg, _at(53))
    off = PG.official(
        cfg
    )  # 화면은 report · deltas 만 해석 — rows 가 바뀐 판은 '검산 뒤 바뀜'
    if name == "rows.json":
        assert off["state"] == "ok" and off["verify"]["status"] == "CHANGED"
    else:
        assert off["state"] == "error" and "해석할 수 없음" in off["why"]


def test_cli_reports_any_failure_as_result_line_and_two(flow, monkeypatch, capsys):
    """확인 필요 · 그 밖의 예외 모두 마지막 줄 RESULT + 종료 코드 2(PLAN §4 · r2 F5)."""
    from scripts import run_candidate_rolling as CLI

    cfg = _copy(flow, "cli_badjson", "out")
    _rewrite(cfg, "report.json", lambda raw: b"{not json")
    monkeypatch.setattr(CLI, "Config", lambda: cfg)
    for cmd in ("verify", "check"):
        assert CLI.main([cmd]) == 2
        last = capsys.readouterr().out.strip().splitlines()[-1]
        got = json.loads(last.removeprefix("RESULT "))
        assert last.startswith("RESULT ") and got["status"] == "CHECK_REQUIRED"

    def boom(cfg, now):
        raise KeyError("x")

    monkeypatch.setattr(VF, "verify", boom)
    assert CLI.main(["verify"]) == 2
    out = capsys.readouterr()
    last = out.out.strip().splitlines()[-1]
    assert json.loads(last.removeprefix("RESULT "))["error"].startswith("KeyError")
    assert "Traceback" in out.err


def test_missing_evidence_file_is_check_required(flow):
    from app.candidate_rolling import page as PG

    cfg = _copy(flow, "noweeks", "out")
    lid, _ = RR.latest_lock(RR.DiskFS(cfg.root))
    (cfg.root / "locks" / lid / "weeks.json").unlink()  # 시험 사본에서만
    with pytest.raises(CheckRequired, match="읽을 수 없음: weeks.json"):
        VF.verify(cfg, _at(54))
    with pytest.raises(CheckRequired, match="읽을 수 없음: weeks.json"):
        CC.check(cfg, _at(55))
    assert PG.official(cfg)["state"] == "error"


# ── r4 — 연구 기록은 쓰기 형식 그대로만(겹친 칸 이름 · NaN · 손으로 고친 꼴) ─────────


def _dup_key(raw: bytes) -> bytes:
    i = (
        raw.index(b'\n "', 0) + 1
    )  # 첫 칸 앞에 같은 이름의 칸을 하나 더(JSON 은 읽히지만 하나가 사라짐)
    j = raw.index(b'": ', i)
    return raw[:i] + raw[i:j] + b'": null,\n' + raw[i:]


def _nan(raw: bytes) -> bytes:
    import re

    num = rb"(?<=: )-?[0-9]+[.][0-9]+(e-?[0-9]+)?"  # 첫 소수 값(칸 이름 안의 숫자 말고)
    return re.sub(num, b"NaN", raw, count=1)


@pytest.mark.parametrize(
    "name, edit, want",
    [
        ("report.json", _dup_key, "쓰기 형식 그대로가 아님"),
        ("deltas.json", _nan, "해석할 수 없음"),
        (
            "choices.json",
            lambda raw: raw.replace(b"\n", b"\n ", 3),
            "쓰기 형식 그대로가 아님",
        ),
    ],
    ids=["dup_key", "nan", "spaces"],
)
def test_research_json_must_be_written_form(flow, name, edit, want):
    from app.candidate_rolling import page as PG

    cfg = _copy(flow, "strict_" + name.split(".")[0], "out")
    _rewrite(cfg, name, edit)  # 실행 기록 해시까지 맞춘 판
    with pytest.raises(CheckRequired, match=want):
        VF.verify(cfg, _at(45))
    if name != "choices.json":  # 화면은 report · deltas 만 해석
        off = PG.official(cfg)
        assert off["state"] == "error" and want in off["why"]


def test_verify_and_lock_records_must_be_written_form(flow):
    from app.candidate_rolling import page as PG
    from app.entry_timing.protocol import dumps

    cfg = _copy(flow, "strict_records", "out")
    fs = RR.DiskFS(cfg.root)
    vid = RR.ids(fs, "verify", dirs=False)[-1]
    p = cfg.root / "verify" / f"{vid}.json"
    p.write_bytes(_dup_key(p.read_bytes()))  # 검산 기록 칸 이름 겹침
    off = PG.official(cfg)
    assert off["state"] == "error" and "쓰기 형식" in off["why"]
    cfg2 = _copy(flow, "strict_lock", "out")
    lid, _ = RR.latest_lock(RR.DiskFS(cfg2.root))
    lp = cfg2.root / "locks" / lid / "lock.json"
    raw = lp.read_bytes().replace(b"\n", b"\n ", 2)  # 손으로 고친 꼴(해시는 맞춤)
    lp.write_bytes(raw)
    rp = cfg2.root / "locks" / lid / "run" / "run.json"
    rec = json.loads(rp.read_bytes())
    rec["lock_sha256"] = RR.sha(raw)
    rp.write_bytes(dumps(rec))
    with pytest.raises(CheckRequired, match="쓰기 형식"):
        RR.latest_lock(RR.DiskFS(cfg2.root))
    assert PG.official(cfg2)["state"] == "error"
