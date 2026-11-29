"""POC7-05 주간 ETF 선별식 비교 — 점수 · 범위 · 탐색 · 판정 · 기록 흐름(합성 봉인 DB · 라이브 DB 안 엶)."""

from __future__ import annotations

import dataclasses
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pytest

from app.candidate_scoring import evaluate as EV
from app.candidate_scoring import flow as FL
from app.candidate_scoring import recompute as RC
from app.candidate_scoring import recompute_judge as RJ
from app.candidate_scoring import score as SC
from app.candidate_scoring import verify as VF
from app.candidate_scoring import weeks as WS
from app.candidate_scoring.protocol import (
    COMBOS,
    DIFF_WEEKS_MIN,
    GAIN_MIN,
    TURN_MORE_MAX,
    UNCONFIRMED_SHARE_MAX,
    VALID_SHARE_MIN,
    CheckRequired,
    Config,
    LAGS,
    combo_id,
    combo_of,
)
from tests import _krx_fixture as KF

NOW = datetime(2026, 11, 27, tzinfo=timezone.utc)


def _at(minute: int) -> datetime:
    return NOW.replace(minute=minute)


# ── 점수 · 범위 ──────────────────────────────────────────────


@pytest.mark.parametrize(
    "rank,n,want",
    [
        (1, 5, 1.0),
        (5, 5, 0.0),
        (3, 5, 0.5),
        (1, 1, None),
        (None, 5, None),
        (6, 5, None),
        (0, 5, None),
        (2, None, None),
    ],
)
def test_rank_pct(rank, n, want):
    assert SC.rank_pct(rank, n) == want


def test_within_pct_average_ties_and_single():
    assert SC.within_pct({"a": 1.0, "b": 1.0, "c": 3.0}) == {
        "a": 0.25,
        "b": 0.25,
        "c": 1.0,
    }
    assert SC.within_pct({"a": 2.0, "b": 1.0, "c": 3.0}) == {
        "a": 0.5,
        "b": 0.0,
        "c": 1.0,
    }
    assert SC.within_pct({"a": 7.0}) == {"a": 0.5}


def _pop(rets):
    return [{"code": f"C{i:02d}", "ret": r} for i, r in enumerate(rets)]


def test_ranges_small_is_positive_up_to_median_with_ties():
    rg = SC.ranges(_pop([0.05, 0.04, 0.03, 0.03, 0.02, 0.0, -0.01]))
    assert rg["median_positive"] == 0.03
    assert rg["small"] == ["C02", "C03", "C04"]  # 같은 값 포함 · 0 · 음수 제외
    assert rg["n_positive"] == 5
    assert rg["high"] == [f"C{i:02d}" for i in range(7)]  # 30 보다 적으면 전부
    assert rg["overlap"] == 3 and rg["high_has_negative"] is True


def test_ranges_even_median_and_top30():
    rets = [0.5 - 0.01 * i for i in range(35)]  # 모두 양수 · 35개
    rg = SC.ranges(_pop(rets))
    assert len(rg["high"]) == 30 and rg["high"][0] == "C00" and rg["high"][-1] == "C29"
    assert rg["median_positive"] == pytest.approx(rets[17])
    assert rg["small"] == [f"C{i:02d}" for i in range(17, 35)]
    assert rg["high_has_negative"] is False
    assert (
        SC.ranges(_pop([-0.1, 0.0]))["small"] == []
        and SC.ranges(_pop([-0.1]))["median_positive"] is None
    )


def _c(ret, i1, i2, i4, rank=1):
    return {"ret": ret, "rank": rank, "imp": {1: i1, 2: i2, 4: i4}}


def test_comparable_needs_all_three_lags():
    cands = {
        "A": _c(0.1, 0.1, 0.2, 0.3),
        "B": _c(0.2, None, None, 0.1),
        "C": _c(0.3, 0.0, 0.0, None),
    }
    comp, missing = SC.comparable(["A", "B", "C"], cands)
    assert list(comp) == ["A"]
    assert missing == [["B", "1·2주 전 순위 미확인"], ["C", "4주 전 순위 미확인"]]


def test_select_few_when_under_three():
    comp = {"A": _c(0.1, 0, 0, 0), "B": _c(0.2, 0, 0, 0)}
    assert SC.select(comp, COMBOS) == {"status": "FEW", "base": [], "exp": {}}


def test_base_and_experiment_pick_and_tie_order():
    comp = {
        "A": _c(0.10, 0.00, 0.00, 0.00),
        "B": _c(0.09, 0.30, 0.30, 0.30),
        "C": _c(0.08, 0.20, 0.20, 0.20),
        "D": _c(0.07, 0.10, 0.10, 0.10),
        "E": _c(0.07, 0.10, 0.10, 0.10),
    }
    assert SC.pick_base(comp) == ["A", "B", "C"]
    sc = SC.scores(comp, SC.terms_of(0.5, 2))
    # 1개월 백분위 A 1 · B .75 · C .5 · D=E .125 / 2주 개선 백분위 B 1 · C .75 · D=E .375 · A 0
    assert sc["B"]["items"] == {"month": 0.75, "rank_up_2": 1.0}
    assert sc["B"]["total"] == pytest.approx(0.875)
    assert SC.order_exp(comp, sc) == [
        "B",
        "C",
        "A",
        "D",
        "E",
    ]  # D · E 합계 같음 → 1개월 같음 → 코드
    assert SC.pick_exp(comp, 0.5, 2) == ["B", "C", "A"]
    assert SC.pick_exp(comp, 0.25, 2)[0] == "B"  # 0.75 × .75 + .25 × 1 = .8125 > A 0.75


def test_item_registry_new_item_is_one_function(monkeypatch):
    """ASSUMPTIONS Q1 — 새 항목 = 함수 하나 + 등록 한 줄."""
    comp = {"A": _c(0.1, 0, 0, 0), "B": _c(0.2, 0, 0, 0), "C": _c(0.3, 0, 0, 0)}
    monkeypatch.setitem(SC.ITEMS, "flat", lambda comp, _p: {c: 0.5 for c in comp})
    sc = SC.scores(comp, [("month", 0.5, None), ("flat", 0.5, None)])
    assert sc["C"]["items"] == {"month": 1.0, "flat": 0.5} and sc["C"][
        "total"
    ] == pytest.approx(0.75)
    assert set(SC.ITEMS) >= {"month", "rank_up"}


# ── 정확한 동률(반박 검토 치명 1) ────────────────────────────


def test_rank_up_ties_are_exact():
    """같은 칸 수만큼 오른 ETF 는 개선이 정확히 같다(N = 1000 · 8→5 · 53→50 · 4→1)."""
    moves = {"A": (8, 5), "B": (53, 50), "C": (4, 1)}
    imps = {
        c: SC.rank_pct(now, 1000) - SC.rank_pct(then, 1000)
        for c, (then, now) in moves.items()
    }
    assert len(set(imps.values())) == 1
    assert SC.within_pct(imps) == {"A": 0.5, "B": 0.5, "C": 0.5}
    nums = {c: RC._imp_num(now, 1000, then, 1000) for c, (then, now) in moves.items()}
    assert set(nums.values()) == {3 * 999}


class _NoPrice:
    def has(self, code, d):
        return False


def _oracle(comp, w, k):
    """정수만 쓰는 손 계산 — 같은 값 = 평균 순위 분자 2 × 작은 수 + 같은 수 − 1."""

    def pos(vals):
        return {
            c: 2 * sum(v < x for v in vals.values())
            + sum(v == x for v in vals.values())
            - 1
            for c, x in vals.items()
        }

    mon = pos({c: v["ret"] for c, v in comp.items()})
    up = pos({c: v["imp"][k] for c, v in comp.items()})
    q = int(w * 4)
    tot = {c: (4 - q) * mon[c] + q * up[c] for c in comp}
    return sorted(comp, key=lambda c: (-tot[c], -comp[c]["ret"], c))


@pytest.mark.parametrize("seed", range(40))
def test_exact_order_matches_integer_oracle_and_recompute(seed):
    rng = np.random.default_rng(seed)
    n, m = 200, 30
    nl = {1: n, 2: n, 4: n + 3}
    ranks = sorted(rng.choice(np.arange(1, n - 10), size=m, replace=False).tolist())
    comp, rc_imp, lag_rank = {}, {}, {k: {} for k in LAGS}
    for j, r in enumerate(ranks):
        code = f"C{j:03d}"
        ret = round(0.3 - r * 0.001, 2)  # 이웃 순위끼리 같은 1개월 값이 생김
        imp, num = {}, {}
        for k in LAGS:
            rl = int(min(nl[k], max(1, r + rng.integers(-3, 4))))
            lag_rank[k][code] = rl
            imp[k] = SC.rank_pct(r, n) - SC.rank_pct(rl, nl[k])
            num[k] = (RC._imp_num(r, n, rl, nl[k]), (nl[k] - 1) * (n - 1))
        comp[code] = {"ret": ret, "rank": r, "imp": imp}
        rc_imp[code] = num
    ctx = {
        "rets": {c: v["ret"] for c, v in comp.items()},
        "imp": rc_imp,
        "rank": {c: v["rank"] for c, v in comp.items()},
        "lp": {k: {"rank": lag_rank[k], "n": nl[k]} for k in LAGS},
        "d": "2020-01-03",
        "lag_d": {k: "2019-12-01" for k in LAGS},
    }
    for cid in COMBOS:
        w, k = combo_of(cid)
        want = _oracle(comp, w, k)
        sc = SC.scores(comp, SC.terms_of(w, k))
        assert SC.order_exp(comp, sc) == want
        got = RC._range(_NoPrice(), sorted(comp), ctx, (cid,))
        assert got["exp"][cid] == want[:3] and got["order_exp"] == want[:10]
        assert {c: SC.view(sc)[c] for c in got["scores"]} == got["scores"]


# ── 교체 수(반박 검토 사소 5) ────────────────────────────────


def _tw(i, status):
    rg = {
        "status": status,
        "base": [f"B{i}", "X", "Y"] if status == "OK" else [],
        "exp": {"w0.5_k2": ["E", "X", "Y"]} if status == "OK" else {},
    }
    return {
        "signal": f"2021-01-{i + 4:02d}",
        "span": "confirm",
        "sub": 0,
        "status": "OK",
        "ranges": {"high": rg, "small": dict(rg)},
    }


def test_turnover_only_between_consecutive_ok_weeks(monkeypatch):
    weeks = [_tw(0, "OK"), _tw(1, "FEW"), _tw(2, "OK"), _tw(3, "OK")]
    weeks.insert(3, {**_tw(9, "OK"), "status": "IMMATURE"})
    fake = {
        "status": "OK",
        "ret_base": 0.0,
        "ret_exp": 0.0,
        "d": 0.0,
        "same": False,
        "slots_base": [],
        "slots_exp": [],
    }
    monkeypatch.setattr(EV, "pair", lambda *a, **k: dict(fake))
    monkeypatch.setattr(RC, "_pair", lambda *a, **k: dict(fake))
    main = [
        x["ranges"].get("high", {}).get("turn_base")
        for x in EV.evaluate(None, weeks, "w0.5_k2")["rows"]
    ]
    mine = [
        x["ranges"].get("high", {}).get("turn_base")
        for x in RC.evaluate(None, weeks, "w0.5_k2")
    ]
    assert (
        main == mine == [None, None, None, None, None]
    )  # FEW · 상태 OK 아님 다음은 None
    weeks = [_tw(0, "OK"), _tw(1, "OK")]
    assert [
        x["ranges"]["high"]["turn_base"]
        for x in EV.evaluate(None, weeks, "w0.5_k2")["rows"]
    ] == [None, 1]


# ── 탐색 고르기 ──────────────────────────────────────────────


def _xweeks(n):
    ok = {"status": "OK", "base": ["A"], "exp": {c: ["B"] for c in COMBOS}}
    return [
        {
            "signal": f"2015-01-{i + 1:02d}",
            "span": "explore",
            "status": "OK",
            "ranges": {"high": dict(ok), "small": dict(ok)},
        }
        for i in range(n)
    ]


def test_explore_tie_goes_to_smaller_w_then_k(monkeypatch):
    monkeypatch.setattr(EV, "pair", lambda *a, **k: {"d": 0.001})
    assert EV.explore(None, _xweeks(3))["chosen"] == combo_id(0.25, 1)


def test_explore_mean_of_two_ranges_on_common_weeks(monkeypatch):
    table = {c: 0.0 for c in COMBOS}
    table[combo_id(0.5, 2)] = 0.002

    def fake(data, w, r, cid, cost, alt, cache=None):
        if r == "small" and w["signal"] == "2015-01-02" and cid == combo_id(0.75, 4):
            return {
                "d": None
            }  # 한 식이라도 평가 불가 = 그 범위 · 그 주는 아홉 식 모두 뺌
        if r == "small" and w["signal"] == "2015-01-02":
            return {"d": 9.0}
        return {"d": table[cid]}

    monkeypatch.setattr(EV, "pair", fake)
    res = EV.explore(None, _xweeks(3))
    assert (
        res["per_range"]["high"]["weeks"] == 3
        and res["per_range"]["small"]["weeks"] == 2
    )
    assert res["per_range"]["small"]["dropped"] == {"few": 0, "invalid": 1}
    assert res["score"][combo_id(0.5, 2)] == pytest.approx(0.002)
    assert res["chosen"] == combo_id(0.5, 2)


def test_turnover_denominator_ignores_missing_prices(monkeypatch):
    """F3 — 평가 시가만 빠진 주도 교체 분모에 듦(연속한 두 선정 OK 주 · 실행 · 재계산 같음)."""

    def wk(i, base, exp):
        rg = {
            "status": "OK",
            "base": base,
            "exp": {"w0.5_k2": exp},
            "n_range": 3,
            "n_comp": 3,
            "missing": [],
        }
        return {
            "signal": f"2021-01-{i + 4:02d}",
            "span": "confirm",
            "sub": 0,
            "status": "OK",
            "overlap": 0,
            "high_has_negative": False,
            "ranges": {"high": rg, "small": dict(rg)},
        }

    weeks = [
        wk(0, ["A", "X", "Y"], ["E", "X", "Y"]),
        wk(1, ["B", "X", "Y"], ["E", "X", "Y"]),
        wk(2, ["C", "X", "Y"], ["F", "X", "Y"]),
    ]

    def fake(*a, **k):
        w = a[1]
        bad = w["signal"] == "2021-01-05"
        return {
            "status": "INVALID" if bad else "OK",
            "ret_base": None if bad else 0.0,
            "ret_exp": None if bad else 0.0,
            "d": None if bad else 0.0,
            "same": False,
            "slots_base": [],
            "slots_exp": [],
        }

    monkeypatch.setattr(EV, "pair", fake)
    monkeypatch.setattr(RC, "_pair", fake)
    main = EV.evaluate(None, weeks, "w0.5_k2")["summary"]["high"]["base"]
    mine = RJ.summary(RC.evaluate(None, weeks, "w0.5_k2"), "high", "base")
    for s in (main, mine):
        assert s["turn_weeks"] == 2 and s["turn_more"] == pytest.approx(-0.5)
        assert s["turn_base_mean"] == 1 and s["turn_exp_mean"] == pytest.approx(0.5)
    assert (
        WS.turn_pairs(weeks, "high")
        == RJ.counts(weeks, {"confirm": None})["confirm"]["high"]["turn_pairs"]
        == 2
    )


def test_turn_pairs_count_consecutive_selected_weeks():
    ws = [
        _tw(0, "OK"),
        _tw(1, "OK"),
        _tw(2, "FEW"),
        _tw(3, "OK"),
        {**_tw(4, "OK"), "status": "IMMATURE", "ranges": {}},
        _tw(5, "OK"),
        _tw(6, "OK"),
    ]
    for w in ws:
        w.setdefault("overlap", 0)
        w.setdefault("high_has_negative", False)
        for rg in w["ranges"].values():
            rg.update(n_range=3, n_comp=3, missing=[])
    assert WS.turn_pairs(ws, "high") == 2  # (0,1) · (5,6)
    assert WS.counts(ws, {"confirm": None})["confirm"]["high"]["turn_pairs"] == 2
    assert RJ.counts(ws, {"confirm": None}) == WS.counts(ws, {"confirm": None})


# ── 판정 순서 · 경계 ─────────────────────────────────────────


def _s(**kw):
    base = {
        "scheduled": 100,
        "valid": 90,
        "unconfirmed_share": 0.01,
        "delta": 0.001,
        "bootstrap": {"lo": 0.0001},
        "sub_wins": 2,
        "diff_weeks": 30,
        "turn_more": 0.2,
    }
    return base | kw


def test_judge_order():
    assert EV.judge(_s(valid=79, delta=-0.01), _s())["code"] == "UNDECIDABLE"
    assert EV.judge(_s(unconfirmed_share=0.051), _s())["code"] == "UNDECIDABLE"
    assert EV.judge(_s(unconfirmed_share=None), _s())["code"] == "UNDECIDABLE"
    assert EV.judge(_s(scheduled=0, valid=0), _s())["code"] == "UNDECIDABLE"
    assert EV.judge(_s(delta=0.0), _s())["code"] == "NOT_OBSERVED"
    assert EV.judge(_s(delta=None), _s())["code"] == "NOT_OBSERVED"
    assert EV.judge(_s(), _s())["code"] == "CANDIDATE"
    assert EV.judge(_s(), _s(valid=10))["code"] == "RETRO"  # 대안 결측 자료 미달
    assert EV.judge(_s(), _s(diff_weeks=1))["code"] == "RETRO"  # 대안 조건 미달


@pytest.mark.parametrize(
    "kw",
    [
        {"bootstrap": {"lo": 0.0}},
        {"bootstrap": {"lo": None}},
        {"delta": GAIN_MIN * 0.99},
        {"sub_wins": 1},
        {"diff_weeks": DIFF_WEEKS_MIN - 1},
        {"turn_more": TURN_MORE_MAX + 0.01},
        {"turn_more": None},
    ],
)
def test_judge_each_condition_alone_makes_retro(kw):
    assert EV.judge(_s(**kw), _s())["code"] == "RETRO"


def test_judge_boundaries_inclusive():
    edge = _s(
        valid=int(VALID_SHARE_MIN * 100),
        unconfirmed_share=UNCONFIRMED_SHARE_MAX,
        delta=GAIN_MIN,
        diff_weeks=DIFF_WEEKS_MIN,
        turn_more=TURN_MORE_MAX,
    )
    assert EV.judge(edge, edge)["code"] == "CANDIDATE"


# ── 기록 흐름(합성 봉인) ─────────────────────────────────────


def _sealed(tmp: Path) -> tuple[Path, str]:
    dates = KF.trading_dates(170, start=20210104)
    rng = np.random.default_rng(7)
    specs = {"069500": ("KODEX 200", 0.0003)}
    for k in range(40):
        specs[f"T{k:05d}"] = (f"TEST {k}", rng.normal(0, 0.002))
    specs["T09999"] = ("TEST 인버스", 0.004)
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
        spans={
            "explore": ("2021-02-15", "2021-04-30"),
            "confirm": ("2021-05-03", "2021-08-20"),
        },
        subs=(
            ("2021-05-03", "2021-06-15"),
            ("2021-06-16", "2021-07-15"),
            ("2021-07-16", "2021-08-20"),
        ),
        confirm_start="2021-05-03",
        expected=None,
    )


def make_flow(tmp_path_factory):
    """흐름 고정물 본문(count → explore → prepare → run → verify · 실행 전 사본 pre_run) — 시험 파일 둘이 같이 씀."""
    tmp = tmp_path_factory.mktemp("p705").resolve()
    cfg = make_cfg(tmp, tmp / "out")
    out = {
        "cfg": cfg,
        "tmp": tmp,
        "count": FL.count(cfg, _at(0)),
        "explore": FL.explore(cfg, _at(1)),
        "lock": FL.prepare(cfg, _at(2)),
    }
    shutil.copytree(cfg.root, tmp / "pre_run")
    out["run"] = FL.run(cfg, _at(3))
    out["verify"] = VF.verify(cfg, _at(4))
    return out


@pytest.fixture(scope="module")
def flow(tmp_path_factory):
    return make_flow(tmp_path_factory)


def _copy(flow, name: str, src: str = "pre_run") -> Config:
    dst = flow["tmp"] / name
    shutil.copytree(flow["tmp"] / src if src != "out" else flow["cfg"].root, dst)
    return dataclasses.replace(flow["cfg"], root=dst)


def test_flow_end_to_end_and_verify_match(flow):
    cnt = flow["count"]["counts"]
    assert set(cnt) == {"explore", "confirm"}
    assert flow["explore"]["result"]["chosen"] in COMBOS
    assert flow["lock"]["chosen"] == flow["explore"]["result"]["chosen"]
    assert flow["run"]["run"]["status"] == "OK"
    assert set(flow["run"]["report"]["judge"]) == {"high", "small"}
    assert flow["verify"]["status"] == "MATCH" and flow["verify"]["n_diffs"] == 0
    root = flow["cfg"].root
    weeks = json.loads(
        next((root / "locks").iterdir()).joinpath("weeks.json").read_text()
    )
    assert weeks and all(w["span"] == "confirm" for w in weeks)
    ok = [w for w in weeks if w["status"] == "OK"]
    assert ok and all(set(w["ranges"]) == {"high", "small"} for w in ok)
    for w in ok:
        for r in ("high", "small"):
            rg = w["ranges"][r]
            assert rg["n_comp"] + len(rg["missing"]) == rg["n_range"]
            if rg["status"] == "OK":
                assert (
                    list(rg["exp"]) == [flow["lock"]["chosen"]] and len(rg["base"]) == 3
                )


def test_explore_only_once(flow):
    with pytest.raises(CheckRequired, match="탐색 기록이 이미 있음"):
        FL.explore(flow["cfg"], _at(10))


def test_expected_counts_mismatch_refuses(flow):
    cnt = flow["count"]["counts"]
    WS.check_expected(cnt, cnt)
    bad = json.loads(json.dumps(cnt))
    bad["confirm"]["weeks"] = bad["confirm"].get("weeks", 0) + 1
    with pytest.raises(CheckRequired):
        WS.check_expected(cnt, bad)


def _run_dir(cfg: Config) -> Path:
    (lock_dir,) = [d for d in (cfg.root / "locks").iterdir() if (d / "runs").exists()]
    (run_dir,) = (lock_dir / "runs").iterdir()
    return run_dir


def test_run_only_once_and_no_relock_after_run(flow):
    with pytest.raises(CheckRequired, match="이미 실행함"):
        FL.run(flow["cfg"], _at(11))
    with pytest.raises(CheckRequired, match="확인 실행이 이미 끝남"):
        FL.prepare(flow["cfg"], _at(12), reason="결과 본 뒤 다시")
    with pytest.raises(CheckRequired, match="확인 실행이 이미 끝남"):
        FL.prepare(flow["cfg"], _at(12))


def test_run_refuses_when_inputs_differ_from_lock(flow, monkeypatch):
    cfg = _copy(flow, "refuse")
    with monkeypatch.context() as m:
        m.setattr(FL, "code_hashes", lambda repo: {"x": "y"})
        with pytest.raises(CheckRequired, match="코드가 잠금과 다름"):
            FL.run(cfg, _at(20))
    with monkeypatch.context() as m:
        m.setattr(FL, "env", lambda: {"python": "0"})
        with pytest.raises(CheckRequired, match="환경이 잠금과 다름"):
            FL.run(cfg, _at(21))
    with pytest.raises(CheckRequired, match="설정이 잠금과 다름"):
        FL.run(dataclasses.replace(cfg, subs=(("2021-05-03", "2021-08-20"),)), _at(22))
    with monkeypatch.context() as m:
        real = FL.confirm_weeks
        m.setattr(FL, "confirm_weeks", lambda *a: real(*a)[1:])
        with pytest.raises(CheckRequired, match="주 기록이 잠금과 다름"):
            FL.run(cfg, _at(23))
    (lock_dir,) = (cfg.root / "locks").iterdir()
    good = (lock_dir / "weeks.json").read_bytes()
    (lock_dir / "weeks.json").write_bytes(good.replace(b'"n_pop"', b'"n_pop" ', 1))
    with pytest.raises(CheckRequired, match="잠금 주 기록 파일"):
        FL.run(cfg, _at(24))
    (lock_dir / "weeks.json").write_bytes(good)
    assert not (lock_dir / "runs").exists()  # 거부 = 아무것도 쓰지 않음


@pytest.mark.parametrize("err", [RuntimeError("평가 중 오류"), KeyboardInterrupt()])
def test_failed_or_interrupted_run_then_correction_lock(
    flow, monkeypatch, err, request
):
    """치명 2 — 실패 · 중단(Ctrl-C) = FAILED 기록 · 같은 잠금 다시 실행 거부 · 사유 적은 정정 잠금 → 실행."""
    cfg = _copy(flow, f"failed_{request.node.callspec.id}")

    def boom(*a, **k):
        raise err

    with monkeypatch.context() as m:
        m.setattr(EV, "evaluate", boom)
        with pytest.raises(type(err)):
            FL.run(cfg, _at(30))
    run_dir = _run_dir(cfg)
    assert (run_dir / "started.json").exists()
    rec = json.loads((run_dir / "run.json").read_text())
    assert rec["status"] == "FAILED" and type(err).__name__ in rec["error"]
    with pytest.raises(CheckRequired, match="이미 실행함"):
        FL.run(cfg, _at(31))
    with pytest.raises(CheckRequired, match="사유가 필요"):
        FL.prepare(cfg, _at(32))
    lock = FL.prepare(cfg, _at(33), reason="평가 중 중단 — 결과 보기 전")
    assert lock["previous_lock"] and lock["reason"].startswith("평가 중")
    assert list(lock["previous_runs"][lock["previous_lock"]].values()) == ["FAILED"]
    assert FL.run(cfg, _at(34))["run"]["status"] == "OK"
    assert VF.verify(cfg, _at(35))["status"] == "MATCH"


def test_run_without_run_json_is_started_and_blocks(flow, monkeypatch):
    """실패 기록조차 못 남긴 경우(강제 종료) — run.json 없음 = STARTED · 다시 실행 거부 · 검산 거부."""
    cfg = _copy(flow, "started")

    def boom(*a, **k):
        raise KeyboardInterrupt()

    with monkeypatch.context() as m:
        m.setattr(EV, "evaluate", boom)
        m.setattr(FL, "_failed", lambda *a, **k: None)
        with pytest.raises(KeyboardInterrupt):
            FL.run(cfg, _at(36))
    run_dir = _run_dir(cfg)
    assert not (run_dir / "run.json").exists()
    assert (
        FL.run_status(cfg.root, run_dir.parent.parent.name, run_dir.name) == "STARTED"
    )
    with pytest.raises(CheckRequired, match="이미 실행함"):
        FL.run(cfg, _at(37))
    with pytest.raises(
        CheckRequired, match="검산 어긋남"
    ):  # 끝나지 않은 실행 = 어긋남 기록(멈추지 않음)
        VF.verify(cfg, _at(38))
    rec = json.loads(sorted((cfg.root / "verify").iterdir())[-1].read_text())
    assert (
        rec["status"] == "MISMATCH" and "/run.json: 파일을 읽을 수 없음" in rec["diffs"]
    )
    assert FL.prepare(cfg, _at(39), reason="강제 종료")["previous_runs"]


def test_prepare_needs_reason_when_changed_after_explore(flow, monkeypatch):
    """보통 4 — 탐색 뒤 코드가 바뀌면 사유 없이 잠그지 않는다 · 사유를 적으면 바뀐 파일을 남긴다."""
    tmp = flow["tmp"] / "drift"
    shutil.copytree(flow["tmp"] / "pre_run", tmp)
    shutil.rmtree(tmp / "locks")
    cfg = dataclasses.replace(flow["cfg"], root=tmp)
    real = FL.code_hashes
    monkeypatch.setattr(
        FL,
        "code_hashes",
        lambda repo: {**real(repo), "app/candidate_scoring/score.py": "0" * 64},
    )
    with pytest.raises(CheckRequired, match="탐색 뒤 바뀜.*score.py"):
        FL.prepare(cfg, _at(40))
    lock = FL.prepare(cfg, _at(41), reason="정정")
    assert lock["explore_drift"] == ["코드 app/candidate_scoring/score.py"]
    with pytest.raises(CheckRequired, match="사유가 필요"):
        FL.prepare(cfg, _at(42))  # 잠금이 있으면 다시 잠글 때도 사유


def test_lock_dir_without_lock_json_is_not_a_lock(flow):
    cfg = _copy(flow, "half_lock")
    (cfg.root / "locks" / "29991231T000000Z_deadbeef").mkdir()
    (cfg.root / "locks" / "29991231T000000Z_deadbeef" / "weeks.json").write_text("[]")
    assert FL.latest_lock(cfg.root)[0] == flow["lock"]["id"]


def _tamper(flow, name, path_of, edit):
    cfg = _copy(flow, name, src="out")
    path = path_of(cfg)
    obj = json.loads(path.read_text())
    edit(obj)
    path.write_text(json.dumps(obj))
    with pytest.raises(CheckRequired, match="검산 어긋남"):
        VF.verify(cfg, _at(50))
    return json.loads(sorted((cfg.root / "verify").iterdir())[-1].read_text())


def _ok_range(weeks):
    return next(
        w["ranges"]["high"]
        for w in weeks
        if w["status"] == "OK" and w["ranges"]["high"]["status"] == "OK"
    )


def test_verify_detects_changed_row(flow):
    def edit(rows):
        hit = next(
            x
            for x in rows
            if x["status"] == "OK" and x["ranges"]["high"]["base"]["d"] is not None
        )
        hit["ranges"]["high"]["base"]["ret_exp"] += 1e-9

    rec = _tamper(flow, "tamper_row", lambda c: _run_dir(c) / "rows.json", edit)
    assert rec["status"] == "MISMATCH" and any("ret_exp" in d for d in rec["diffs"])


@pytest.mark.parametrize(
    "field",
    ["picks_rank", "picks_change", "scores_total", "order_exp", "order_base"],
)
def test_verify_detects_changed_evidence_in_lock_weeks(flow, field):
    """보통 3 — 후보 상세 · 점수 · 순서를 바꾸면 검산이 잡는다(파일 해시 + 칸)."""

    def edit(weeks):
        rg = _ok_range(weeks)
        c = sorted(rg["picks"])[0]
        if field == "picks_rank":
            rg["picks"][c]["lags"]["2"]["rank"] = 777
        elif field == "picks_change":
            rg["picks"][c]["lags"]["4"]["change"] = {"value": 9.99, "why": None}
        elif field == "scores_total":
            rg["scores"][c]["total"] -= 1
        elif field == "order_exp":
            rg["order_exp"].reverse()
        else:
            rg["order_base"].reverse()

    def where(cfg):
        (lock_dir,) = (cfg.root / "locks").iterdir()
        return lock_dir / "weeks.json"

    rec = _tamper(flow, f"tamper_{field}", where, edit)
    assert "/weeks: 파일 해시가 기록과 다름" in rec["diffs"] and len(rec["diffs"]) >= 2


def test_verify_detects_changed_explore_weeks(flow):
    def edit(weeks):
        rg = _ok_range(weeks)
        rg["picks"][sorted(rg["picks"])[0]]["rank"] += 1

    rec = _tamper(
        flow, "tamper_xw", lambda c: next((c.root / "explore_weeks").iterdir()), edit
    )
    assert "/explore_weeks: 파일 해시가 기록과 다름" in rec["diffs"]
    assert any(d.startswith("/explore_weeks[") for d in rec["diffs"])


def test_verify_detects_changed_explore_choice(flow, monkeypatch):
    cfg = _copy(flow, "tamper_x", src="out")
    real = VF.RC.rebuild

    def other(c):
        got = real(c)
        got["explore"]["chosen"] = next(
            x for x in COMBOS if x != got["explore"]["chosen"]
        )
        return got

    monkeypatch.setattr(VF.RC, "rebuild", other)
    with pytest.raises(CheckRequired, match="검산 어긋남"):
        VF.verify(cfg, _at(41))


def test_run_fails_when_turn_denominator_differs_from_lock(flow):
    """F3 — 실행의 교체 분모가 잠금 분모와 다르면 FAILED(가격 결과가 분모를 바꾸지 못함)."""
    cfg = _copy(flow, "turn_lock")
    (lock_dir,) = (cfg.root / "locks").iterdir()
    lock = json.loads((lock_dir / "lock.json").read_text())
    lock["counts"]["confirm"]["high"]["turn_pairs"] += 1
    (lock_dir / "lock.json").write_text(json.dumps(lock))
    with pytest.raises(CheckRequired, match="교체 분모"):
        FL.run(cfg, _at(45))
    rec = json.loads((_run_dir(cfg) / "run.json").read_text())
    assert rec["status"] == "FAILED" and "교체 분모" in rec["error"]


def test_relock_after_ok_run_only_for_code_fix(flow, monkeypatch):
    """정정 잠금 — OK 실행 뒤에는 사유 · 코드만 바뀜(설정 · 봉인 · 환경 X) · 앞선 모든 잠금과 다른 코드일 때만 · 식은 탐색 그대로."""
    cfg = _copy(flow, "relock", src="out")
    with pytest.raises(CheckRequired, match="코드 결함 정정 사유"):
        FL.prepare(cfg, _at(46))
    with pytest.raises(CheckRequired, match="코드가 앞선 잠금과 같음"):
        FL.prepare(cfg, _at(46), reason="같은 코드로 다시")
    real = FL.code_hashes
    fixed = {"app/candidate_scoring/evaluate.py": "f" * 64}
    monkeypatch.setattr(FL, "code_hashes", lambda repo: {**real(repo), **fixed})
    sub2 = dataclasses.replace(cfg, subs=(("2021-05-03", "2021-08-20"),))
    with pytest.raises(CheckRequired, match="코드 밖이 바뀜.*설정"):
        FL.prepare(
            sub2, _at(46), reason="하위 기간도 바꿈"
        )  # 결과를 본 뒤 Q7 잠금 칸 변경 금지
    lock = FL.prepare(cfg, _at(47), reason="교체 분모 정정")
    assert lock["chosen"] == flow["explore"]["result"]["chosen"]
    assert lock["previous_lock"] == flow["lock"]["id"]
    assert list(lock["previous_runs"][flow["lock"]["id"]].values()) == ["OK"]
    assert "코드 app/candidate_scoring/evaluate.py" in lock["explore_drift"]
    assert FL.run(cfg, _at(48))["run"]["status"] == "OK"
    assert VF.verify(cfg, _at(49))["status"] == "MATCH"  # 마지막 잠금의 실행을 검산
    monkeypatch.setattr(
        FL, "code_hashes", real
    )  # 처음 코드로 되돌려 다시 잠그기 = 거부
    with pytest.raises(CheckRequired, match="코드가 앞선 잠금과 같음"):
        FL.prepare(cfg, _at(50), reason="되돌림")


def _tamper_raw(flow, name, path_of, fn):
    cfg = _copy(flow, name, src="out")
    path = path_of(cfg)
    path.write_bytes(fn(path.read_bytes()))
    with pytest.raises(CheckRequired, match="검산 어긋남"):
        VF.verify(cfg, _at(55))
    return json.loads(sorted((cfg.root / "verify").iterdir())[-1].read_text())


def _json_edit(fn):
    def go(raw: bytes) -> bytes:
        obj = json.loads(raw)
        fn(obj)
        return json.dumps(obj).encode()

    return go


def _lock_json(cfg):
    (lock_dir,) = (cfg.root / "locks").iterdir()
    return lock_dir / "lock.json"


def _explore_json(cfg):
    return next((cfg.root / "explore").iterdir())


@pytest.mark.parametrize(
    "name,path_of,fn,want",
    [
        (
            "run_hash",
            lambda c: _run_dir(c) / "run.json",
            _json_edit(lambda o: o["files"].update({"report.md": "0" * 64})),
            "/run/files/report.md",
        ),
        (
            "report_md",
            lambda c: _run_dir(c) / "report.md",
            lambda b: b.replace("판정".encode(), "결론".encode(), 1),
            "/report.md",
        ),
        (
            "report_case",
            lambda c: _run_dir(c) / "report.json",
            _json_edit(lambda o: o.update({"worked_case": {}})),
            "/report/worked_case",
        ),
        (
            "report_note",
            lambda c: _run_dir(c) / "report.json",
            _json_edit(lambda o: o.update({"note": "x"})),
            "/report/note",
        ),
        (
            "started",
            lambda c: _run_dir(c) / "started.json",
            _json_edit(lambda o: o.update({"id": "x"})),
            "/started",
        ),
        (
            "lock_recipe",
            _lock_json,
            _json_edit(lambda o: o["recipe"].update({"n_pick": 4})),
            "/lock/recipe",
        ),
        (
            "lock_counts",
            _lock_json,
            _json_edit(lambda o: o["counts"]["confirm"].update({"weeks": 1})),
            "/lock/counts",
        ),
        (
            "explore_recipe",
            _explore_json,
            _json_edit(lambda o: o["recipe"].update({"n_pick": 4})),
            "/explore/recipe",
        ),
        (
            "explore_counts",
            _explore_json,
            _json_edit(lambda o: o["counts"]["explore"].update({"weeks": 1})),
            "/explore/counts",
        ),
    ],
)
def test_verify_detects_changed_records(flow, name, path_of, fn, want):
    """F4 — 실행 기록 해시 · 보고 글 · 보고 전체 · 시작 표지 · 잠금 · 탐색 설정 · 분모를 바꾸면 검산이 잡음."""
    rec = _tamper_raw(flow, f"tamper_{name}", path_of, fn)
    assert rec["status"] == "MISMATCH" and any(
        d.startswith(want) for d in rec["diffs"]
    ), rec["diffs"][:5]


@pytest.mark.parametrize(
    "name,act,want",
    [
        (
            "lock_code",
            lambda c: _rewrite(_lock_json(c), lambda o: o["code"].update({"x": "y"})),
            "/run/lock_sha256",
        ),
        (
            "lock_hist",
            lambda c: _rewrite(
                _lock_json(c), lambda o: o.update({"previous_runs": {"x": {}}})
            ),
            "/run/lock_sha256",
        ),
        (
            "extra_file",
            lambda c: (_run_dir(c) / "extra.txt").write_text("x"),
            "/run/dir",
        ),
        ("no_started", lambda c: (_run_dir(c) / "started.json").unlink(), "/started"),
        (
            "files_list",
            lambda c: _rewrite(
                _run_dir(c) / "run.json", lambda o: o.update({"files": []})
            ),
            "/run/files",
        ),
        (
            "no_recipe",
            lambda c: _rewrite(_explore_json(c), lambda o: o.pop("recipe")),
            "/explore",
        ),
        (
            "report_text",
            lambda c: _rewrite(
                _run_dir(c) / "report.json", lambda o: o.update({"summary": "x"})
            ),
            "/report",
        ),
    ],
)
def test_verify_reports_broken_records_without_stopping(flow, name, act, want):
    """반박 검토 4 — 잠금 기록 전체 · 실행 폴더 · 손상된 기록도 멈추지 않고 MISMATCH 로 남김."""
    cfg = _copy(flow, f"broken_{name}", src="out")
    act(cfg)
    with pytest.raises(CheckRequired, match="검산 어긋남"):
        VF.verify(cfg, _at(56))
    rec = json.loads(sorted((cfg.root / "verify").iterdir())[-1].read_text())
    assert rec["status"] == "MISMATCH" and any(
        d.startswith(want) for d in rec["diffs"]
    ), rec["diffs"][:5]


def _rewrite(path, fn):
    obj = json.loads(path.read_text())
    fn(obj)
    path.write_text(json.dumps(obj))


def test_verify_old_explore_counts_without_turn_pairs():
    """r1 앞 탐색 기록(교체 분모 칸 없음) — 그 칸만 빼고 나머지 칸은 정확히 대조."""
    new = {"explore": {"weeks": 3, "high": {"missing": 1, "turn_pairs": 2}}}
    old = {"explore": {"weeks": 3, "high": {"missing": 1}}}
    assert VF._has_turn(new) and not VF._has_turn(old)
    assert VF._strip_turn(new) == old
    assert VF.diff(
        old,
        VF._strip_turn(
            {"explore": {"weeks": 4, "high": {"missing": 1, "turn_pairs": 2}}}
        ),
    )


def _cut_json(path):
    raw = path.read_bytes()
    path.write_bytes(raw[: len(raw) // 2])


@pytest.mark.parametrize(
    "name,act,want",
    [
        ("cut_explore", lambda c: _cut_json(_explore_json(c)), "/explore.json"),
        ("cut_lock", lambda c: _cut_json(_lock_json(c)), "/lock.json"),
        ("cut_run", lambda c: _cut_json(_run_dir(c) / "run.json"), "/run.json"),
        (
            "run_schema",
            lambda c: _rewrite(
                _run_dir(c) / "run.json", lambda o: o.update({"schema": "x"})
            ),
            "/run",
        ),
        (
            "run_time",
            lambda c: _rewrite(
                _run_dir(c) / "run.json", lambda o: o.update({"created_at": "어제"})
            ),
            "/run",
        ),
        (
            "started_time",
            lambda c: _rewrite(_run_dir(c) / "started.json", lambda o: o.pop("at")),
            "/started",
        ),
        (
            "lock_reason",
            lambda c: _rewrite(
                _lock_json(c), lambda o: o.update({"previous_lock": "x"})
            ),
            "/lock/previous_lock",
        ),
        (
            "explore_time",
            lambda c: _rewrite(_explore_json(c), lambda o: o.update({"created_at": 1})),
            "/explore/record",
        ),
    ],
)
def test_verify_records_mismatch_for_broken_entry_records(flow, name, act, want):
    """검증자 r2 F9 — 탐색 · 잠금 · 실행 기록이 끊기거나 형식 · 시각이 틀려도 멈추지 않고 MISMATCH 기록."""
    cfg = _copy(flow, f"entry_{name}", src="out")
    act(cfg)
    with pytest.raises(CheckRequired, match="검산 어긋남"):
        VF.verify(cfg, _at(57))
    rec = json.loads(sorted((cfg.root / "verify").iterdir())[-1].read_text())
    assert rec["status"] == "MISMATCH" and any(
        d.startswith(want) for d in rec["diffs"]
    ), rec["diffs"][:5]


def test_verify_record_keeps_file_hashes(flow):
    """검증자 r2 F10 — 검산 기록에 읽은 파일 해시(카드가 지금 파일과 대조)."""
    rec = flow["verify"]
    assert set(rec["files"]) == {
        "explore.json",
        "explore_weeks.json",
        "lock.json",
        "weeks.json",
        "report.json",
        "report.md",
        "rows.json",
        "run.json",
        "started.json",
    }
    assert all(len(v) == 64 for v in rec["files"].values())


def test_broken_run_record_counts_as_seen_for_relock(flow):
    """실행 기록이 손상되면 '결과를 보았을 수 있음'(BROKEN) · 잠금을 실행 때 해시로 대조할 수 없어 다시 잠그지 않음
    (r5 반박 검토 D1 — 손상 실행 기록은 대조를 건너뛰지 않고 멈춤 · 코드를 바꿔도 거부)."""
    cfg = _copy(flow, "broken_run_relock", src="out")
    _cut_json(_run_dir(cfg) / "run.json")
    assert FL.run_status(cfg.root, flow["lock"]["id"], _run_dir(cfg).name) == "BROKEN"
    with pytest.raises(CheckRequired, match="잠금을 대조하지 못함"):
        FL.prepare(cfg, _at(58), reason="손상 뒤 다시")


@pytest.mark.parametrize("failed_written", [False, True])
def test_results_written_but_run_record_lost_counts_as_seen(
    flow, monkeypatch, failed_written, request
):
    """검증자 r3 F12 — 보고 세 파일을 쓴 뒤 마지막 실행 기록(OK)을 못 쓰면 '결과를 보았을 수 있음' — 같은 코드 재잠금 거부."""
    cfg = _copy(flow, f"f12_{request.node.callspec.id}")
    real = FL._write

    def lose(root, path, obj):
        if str(path).endswith("run.json") and (
            obj.get("status") == "OK" or not failed_written
        ):
            raise OSError("디스크 오류")
        return real(root, path, obj)

    with monkeypatch.context() as m:
        m.setattr(FL, "_write", lose)
        with pytest.raises(OSError):
            FL.run(cfg, _at(52))
    run = _run_dir(cfg)
    assert all((run / n).exists() for n in ("rows.json", "report.json", "report.md"))
    assert (run / "run.json").exists() is failed_written
    assert FL.run_status(cfg.root, run.parent.parent.name, run.name) == "RESULTS"
    with pytest.raises(CheckRequired, match="코드가 앞선 잠금과 같음"):
        FL.prepare(cfg, _at(53), reason="실행 기록 없음 — 다시")


def test_failed_without_results_still_allows_relock(flow, monkeypatch):
    """결과 파일이 하나도 없는 실패(FAILED) · 중단(STARTED)만 같은 코드로 다시 잠글 수 있음(결과를 보지 않음)."""
    cfg = _copy(flow, "f12_clean_fail")

    def boom(*a, **k):
        raise RuntimeError("평가 중 오류")

    with monkeypatch.context() as m:
        m.setattr(EV, "evaluate", boom)
        with pytest.raises(RuntimeError):
            FL.run(cfg, _at(54))
    run = _run_dir(cfg)
    assert FL.run_status(cfg.root, run.parent.parent.name, run.name) == "FAILED"
    assert FL.prepare(cfg, _at(55), reason="평가 오류 — 결과 없음")["previous_runs"]


@pytest.mark.parametrize("drop", ["counts", "recipe", "code", "reason"])
def test_malformed_lock_refused_everywhere_before_writing(flow, drop):
    """반박 검토 N5 — 칸이 빠진 잠금은 흐름(실행)도 검산과 같은 검사로 확인 필요 · 시작 표지도 쓰지 않음."""
    cfg = _copy(flow, f"n5_{drop}")
    _rewrite(_lock_json(cfg), lambda o: o.pop(drop))
    with pytest.raises(CheckRequired, match="잠금 형식이 맞지 않음"):
        FL.run(cfg, _at(56))
    (lock_dir,) = (cfg.root / "locks").iterdir()
    assert not (lock_dir / "runs").exists()


@pytest.mark.parametrize(
    "act", ["drop_key", "list_result", "no_weeks", "weeks_changed"]
)
def test_explore_record_checked_by_flow(flow, act):
    """반박 검토 N11 — 탐색 기록 형식 · 탐색 주 기록 파일(해시)을 흐름도 확인(검산과 같은 기준)."""
    cfg = _copy(flow, f"n11_{act}")
    xp = _explore_json(cfg)
    xw = next((cfg.root / "explore_weeks").iterdir())
    if act == "drop_key":
        _rewrite(xp, lambda o: o.pop("seal"))
    elif act == "list_result":
        _rewrite(xp, lambda o: o.update({"result": []}))
    elif act == "no_weeks":
        xw.unlink()
    else:
        xw.write_bytes(xw.read_bytes() + b"\n")
    with pytest.raises(CheckRequired, match="탐색"):
        FL.read_explore(cfg.root)


def test_temp_result_file_counts_as_seen(flow, monkeypatch):
    """반박 검토 N10 — 결과 파일을 임시 이름으로 다 쓴 뒤 끊겨도 '결과 있음'(같은 코드 재잠금 거부)."""
    cfg = _copy(flow, "n10")

    def boom(*a, **k):
        raise RuntimeError("평가 중 오류")

    with monkeypatch.context() as m:
        m.setattr(EV, "evaluate", boom)
        with pytest.raises(RuntimeError):
            FL.run(cfg, _at(57))
    run = _run_dir(cfg)
    (run / f".rows.json.{'a' * 32}.tmp").write_text("[]")
    assert FL.run_status(cfg.root, run.parent.parent.name, run.name) == "RESULTS"
    with pytest.raises(CheckRequired, match="코드가 앞선 잠금과 같음"):
        FL.prepare(cfg, _at(58), reason="임시 파일 남음")


def test_prepare_refuses_when_clock_goes_back(flow, monkeypatch):
    """반박 검토 N12 — 새 잠금 id 가 마지막 순서가 아니면(시계가 뒤로 감) 잠그지 않음."""
    cfg = _copy(flow, "n12")
    (
        cfg.root / "locks" / "29991231T000000Z_ffffffff"
    ).mkdir()  # 앞서 만든 미래 이름 폴더(중단된 prepare)
    with pytest.raises(CheckRequired, match="마지막 순서가 아님"):
        FL.prepare(cfg, _at(59), reason="다시")
