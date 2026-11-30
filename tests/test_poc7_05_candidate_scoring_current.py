"""POC7-05 이번 주 두 범위 · 두 식(tmp 시세 DB) · 전향 기록 시각 경계 · CLI(라이브 DB 안 엶)."""

from __future__ import annotations

import dataclasses
import hashlib
import importlib.util
import json
import shutil
import sqlite3
import statistics
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pytest

from app.candidate_scoring import card as CARD
from app.candidate_scoring import current as CUR
from app.candidate_compare import current as CU
from app.candidate_scoring import forward as FW
from app.candidate_scoring import snapshot as SN
from app.weekly_decision import history as H
from app.candidate_scoring import flow as FL
from app.entry_timing import protocol as EP
from app.candidate_scoring.protocol import (
    COMBOS,
    DRAFT,
    LAGS,
    CheckRequired,
    combo_id,
    combo_of,
)
from app.market_data_store import init_db
from tests._poc7_04_support import DAYS, END, _put, trading
from tests._poc7_06_support import put_refresh
from tests.test_poc7_05_candidate_scoring import make_cfg

KST = timezone(timedelta(hours=9))
SIGNAL = "2026-11-20"  # END(11-23 월) 주는 거래 중 → 최근 완료 주 마감 = 11-20 금
WEEKS = ["2026-10-23", "2026-10-30", "2026-11-06", "2026-11-13", "2026-11-20"]


def make_market(tmp: Path) -> Path:
    """45개 무작위 가격 · KODEX 200 · 인버스(제외) · 국고채(작은 상승) · 늦은 상장(4주 전 순위 없음)."""
    db = tmp / "market_data.sqlite"
    init_db(db)
    rng = np.random.default_rng(11)
    names = {
        "069500": "KODEX 200",
        "INV001": "테스트 인버스",
        "BND001": "테스트 국고채3년",
        "LATE01": "테스트 늦은상장",
    }
    series = {
        "069500": [100.0 + 0.01 * i for i in range(90)],
        "INV001": [100.0 + 0.5 * i for i in range(90)],
    }
    series["BND001"] = [100.0 + 0.004 * i for i in range(90)]
    series["LATE01"] = [100.0 + 2.0 * i for i in range(28)]
    for k in range(45):
        tk = f"E{k:05d}"
        names[tk] = f"테스트 {k}"
        r = rng.normal(0.0005 * (k % 7 - 2), 0.015, 90)
        series[tk] = [round(float(x), 2) for x in 100 * np.cumprod(1 + r)]
    with sqlite3.connect(db) as con:
        con.executemany(
            "INSERT INTO etf_master(ticker, name, category, price, volume, market_cap, source,"
            " last_seen_at)"
            " VALUES (?,?,NULL,NULL,NULL,NULL,'test','2026-11-10T00:00:00Z')",
            list(names.items()),
        )
    for tk, closes in series.items():
        _put(db, tk, closes)
    put_refresh(
        db
    )  # POC7-06 — 완료된 시장 갱신 줄(공통 판정 통과 조건 · 11-23 15:58 ~ 16:00 KST)
    return db


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("p705c").resolve()
    db = make_market(tmp)
    cfg = make_cfg(tmp, tmp / "locked")
    now = datetime(2026, 11, 27, tzinfo=timezone.utc)
    FL.explore(cfg, now)
    lock = FL.prepare(cfg, now.replace(minute=1))
    return {
        "tmp": tmp,
        "db": db,
        "cfg": cfg,
        "lock": lock,
        "nolock": dataclasses.replace(cfg, root=tmp / "none"),
    }


def _cur(env, cfg=None, end=None, research=None):
    now = datetime(2026, 11, 23, tzinfo=KST)
    return CUR.current(
        env["db"], cfg or env["nolock"], end, now, research=research, is_trading=trading
    )


# ── 손 계산(세기만 · 엔진 함수를 쓰지 않음) ─────────────────


def _book(ctx, d):
    items = sorted(ctx.restore(d)["build"]["items"], key=lambda x: x["rank"])
    return {x["ticker"]: (x["rank"], x["one_month"]["value"]) for x in items}


def _within(vals):
    xs = list(vals.values())
    m = len(xs)
    return {
        c: (
            0.5
            if m == 1
            else (sum(1 for y in xs if y < v) + (sum(1 for y in xs if y == v) - 1) / 2)
            / (m - 1)
        )
        for c, v in vals.items()
    }


def oracle(env, combo):
    ctx = CUR.context(env["db"], None, trading)
    now = _book(ctx, SIGNAL)
    n = len(now)
    lag = {k: _book(ctx, WEEKS[4 - k]) for k in LAGS}
    imp = {}
    for c, (r, _v) in now.items():
        imp[c] = {
            k: (
                None
                if c not in lag[k]
                else (1 - (r - 1) / (n - 1))
                - (1 - (lag[k][c][0] - 1) / (len(lag[k]) - 1))
            )
            for k in LAGS
        }
    order = list(now)
    med = statistics.median([now[c][1] for c in order if now[c][1] > 0])
    rgs = {"high": order[:30], "small": [c for c in order if 0 < now[c][1] <= med]}
    w, k = combo_of(combo)
    out = {}
    for r, codes in rgs.items():
        comp = [c for c in codes if all(imp[c][j] is not None for j in LAGS)]
        mon = _within({c: now[c][1] for c in comp})
        up = _within({c: imp[c][k] for c in comp})
        tot = {c: (1 - w) * mon[c] + w * up[c] for c in comp}
        base = sorted(comp, key=lambda c: (-now[c][1], c))[:3]
        exp = sorted(comp, key=lambda c: (-tot[c], -now[c][1], c))[:3]
        out[r] = {"codes": codes, "comp": comp, "base": base, "exp": exp}
    return out, ctx


# ── 이번 주 ─────────────────────────────────────────────────


def test_this_week_matches_hand_count_and_operating_top30(env):
    got = _cur(env)
    assert got["state"] == "ok" and got["signal"] == SIGNAL and got["detail_end"] == END
    assert (
        got["kind"] == "draft"
        and got["combo"] == combo_id(*DRAFT)
        and got["lock"] is None
    )
    assert got["lags"] == {
        "1": {"date": WEEKS[3], "n": got["lags"]["1"]["n"]},
        "2": {"date": WEEKS[2], "n": got["lags"]["2"]["n"]},
        "4": {"date": WEEKS[0], "n": got["lags"]["4"]["n"]},
    }
    want, ctx = oracle(env, got["combo"])
    top30 = [
        x["ticker"]
        for x in sorted(ctx.restore(SIGNAL)["build"]["items"], key=lambda x: x["rank"])
        if x["top30"]
    ]
    assert got["ranges"]["high"]["codes"] == top30  # AC1 — 운영 상위 30 과 같은 대상
    for r in ("high", "small"):
        g = got["ranges"][r]
        assert g["codes"] == want[r]["codes"] and g["n_comp"] == len(want[r]["comp"])
        assert g["base"] == want[r]["base"] and g["exp"] == want[r]["exp"]
        assert g["n_range"] == g["n_comp"] + len(g["missing"])
        for c in set(g["base"]) | set(g["exp"]):
            p = g["details"][c]
            assert p["lag"]["date"] == WEEKS[4 - combo_of(got["combo"])[1]]
            assert p["exp_rank"] == g["order_exp"].index(c) + 1


def test_exclusions_bonds_and_late_listing(env):
    got = _cur(env)
    allc = set(got["ranges"]["high"]["codes"]) | set(got["ranges"]["small"]["codes"])
    assert "INV001" not in allc  # 인버스 = 운영 네 제외 조건
    assert "BND001" in got["ranges"]["small"]["codes"]  # 채권형도 작은 상승 범위에 포함
    late = dict((c, why) for c, why in got["ranges"]["high"]["missing"])
    assert "LATE01" in late and "4주 전" in late["LATE01"]


def test_selection_ignores_prices_after_signal(env):
    a, b = _cur(env), _cur(env, end=SIGNAL)
    assert b["detail_end"] == SIGNAL and b["signal"] == SIGNAL
    for r in ("high", "small"):
        for key in ("codes", "base", "exp", "missing"):
            assert a["ranges"][r][key] == b["ranges"][r][key]


def test_research_combo_and_unknown(env):
    got = _cur(env, research=combo_id(0.75, 4))
    assert got["kind"] == "research" and got["combo"] == "w0.75_k4"
    assert got["weights"] == {"month": 0.25, "rank_up": 0.75, "k": 4}
    want, _ = oracle(env, "w0.75_k4")
    assert got["ranges"]["high"]["exp"] == want["high"]["exp"]
    with pytest.raises(CheckRequired, match="알 수 없는 식"):
        _cur(env, research="w0.6_k3")


def test_locked_combo_is_official(env):
    got = _cur(env, cfg=env["cfg"])
    assert (
        got["kind"] == "official"
        and got["combo"] == env["lock"]["chosen"]
        and got["lock"] == env["lock"]["id"]
    )


def test_no_research_folder_is_not_created(env):
    _cur(env)
    assert not env["nolock"].root.exists()


def test_unavailable_when_weeks_missing(env):
    got = _cur(env, end=DAYS[12])
    assert got["state"] == "unavailable" and got["why"]


# ── 전향 기록 ────────────────────────────────────────────────


def _rec(env, name, now):
    dst = env["tmp"] / name
    shutil.copytree(env["cfg"].root, dst)
    cfg = dataclasses.replace(env["cfg"], root=dst)
    return cfg, FW.record(env["db"], cfg, lambda: now, is_trading=trading)


@pytest.mark.parametrize(
    "now,kind",
    [
        (datetime(2026, 11, 23, 8, 59, 59, tzinfo=KST), "prospective"),
        (
            datetime(2026, 11, 22, 23, 59, 59, tzinfo=timezone.utc),
            "prospective",
        ),  # = 11-23 08:59:59 KST
        (datetime(2026, 11, 23, 9, 0, 0, tzinfo=KST), "retrospective"),
        (
            datetime(2026, 11, 23, 0, 0, 0, tzinfo=timezone.utc),
            "retrospective",
        ),  # = 09:00 KST
    ],
)
def test_record_kind_at_entry_open(env, now, kind, request):
    cfg, rec = _rec(env, f"fw_{request.node.callspec.id}", now)
    seal = rec["seal"]
    assert (
        seal["kind"] == kind
        and rec["signal"] == SIGNAL
        and rec["entry_date"] == "2026-11-23"
    )
    assert (
        rec["entry_open_at"] == "2026-11-23T09:00:00+09:00"
        and rec["chosen"] == env["lock"]["chosen"]
    )
    body_p = cfg.root / "forward" / f"{SIGNAL}.json"
    saved = json.loads(body_p.read_text())
    assert "kind" not in saved and saved == {
        k: v for k, v in json.loads(json.dumps(rec)).items() if k != "seal"
    }
    assert seal["record_sha256"] == hashlib.sha256(body_p.read_bytes()).hexdigest()
    assert json.loads(
        (cfg.root / "forward" / f"{SIGNAL}.seal.json").read_text()
    ) == json.loads(json.dumps(seal))
    cur = _cur(env, cfg=cfg)
    for r in ("high", "small"):
        assert saved["ranges"][r]["base"] == cur["ranges"][r]["base"]
        assert saved["ranges"][r]["exp"] == cur["ranges"][r]["exp"]
    view = FW.forward_view(cfg, SIGNAL)
    assert view["state"] == "ok" and view["kind"] == kind


def test_record_once_per_week_and_needs_lock(env):
    now = datetime(2026, 11, 22, 12, tzinfo=KST)
    cfg, _ = _rec(env, "fw_twice", now)
    with pytest.raises(CheckRequired, match="이미 있음"):
        FW.record(env["db"], cfg, lambda: now, is_trading=trading)
    with pytest.raises(CheckRequired, match="잠금이 없음"):
        FW.record(
            env["db"],
            dataclasses.replace(cfg, root=env["tmp"] / "fw_nolock"),
            lambda: now,
            is_trading=trading,
        )


def test_record_time_is_measured_after_the_file_is_named(env, monkeypatch):
    """F1 — 08:59:59.900 에 시작해 후보 파일 이름이 09:00:00.100 에 붙으면 '회고'(고정 뒤 잰 시각)."""
    seq, t = [], [datetime(2026, 11, 23, 8, 59, 59, 900000, tzinfo=KST)]
    real_week, real_link = CUR.this_week, EP._link

    def week(*a, **k):
        got = real_week(*a, **k)
        seq.append("계산")
        return got

    def link(src, dst):
        if str(dst).endswith(f"{SIGNAL}.json"):
            t[0] = datetime(2026, 11, 23, 9, 0, 0, 100000, tzinfo=KST)
            seq.append("이름")
        return real_link(src, dst)

    def clock():
        seq.append("시각")
        return t[0]

    monkeypatch.setattr(CUR, "this_week", week)
    monkeypatch.setattr(EP, "_link", link)
    dst = env["tmp"] / "fw_cross"
    shutil.copytree(env["cfg"].root, dst)
    rec = FW.record(
        env["db"], dataclasses.replace(env["cfg"], root=dst), clock, is_trading=trading
    )
    # POC7-06 — 공통 판정의 '지금 시각'(최근 완료 주) 한 번이 계산 앞에 더해짐 · 확정 시각은 그대로 이름 뒤
    assert seq == ["시각", "계산", "시각", "이름", "시각"]
    assert (
        rec["created_at"].startswith("2026-11-23T08:59:59.9")
        and rec["seal"]["kind"] == "retrospective"
    )
    assert not (
        env["tmp"] / "fw_nolock"
    ).exists()  # 잠금 없는 기록 시도는 폴더를 만들지 않음


def test_record_interrupted_before_seal_is_not_prospective(env, monkeypatch):
    """F1 — 후보 파일만 남고 확정 전에 끊기면 전향으로 치지 않음 · 다시 돌리면 그때 시각으로 확정만."""
    dst = env["tmp"] / "fw_cut"
    shutil.copytree(env["cfg"].root, dst)
    cfg = dataclasses.replace(env["cfg"], root=dst)
    real = FL._write

    def cut(root, path, obj):
        if str(path).endswith(".seal.json"):
            raise KeyboardInterrupt()
        return real(root, path, obj)

    monkeypatch.setattr(FL, "_write", cut)
    early = datetime(2026, 11, 23, 8, 0, tzinfo=KST)
    with pytest.raises(KeyboardInterrupt):
        FW.record(env["db"], cfg, lambda: early, is_trading=trading)
    monkeypatch.undo()
    body = (dst / "forward" / f"{SIGNAL}.json").read_bytes()
    assert FW.forward_view(cfg, SIGNAL)["state"] == "unsealed"
    late = datetime(2026, 11, 23, 9, 30, tzinfo=KST)
    rec = FW.record(env["db"], cfg, lambda: late, is_trading=trading)
    assert rec["seal"]["kind"] == "retrospective" and rec["created_at"].startswith(
        "2026-11-23T08:00"
    )
    assert (
        dst / "forward" / f"{SIGNAL}.json"
    ).read_bytes() == body  # 후보 파일은 그대로


def _old_body(env, ctx):
    lid, lock = env["lock"]["id"], env["lock"]
    cur = CUR.this_week(ctx, lock["chosen"], "official")
    open_at = datetime(2026, 11, 23, 9, tzinfo=KST)
    body = FW._body_of(cur, lid, lock, "2026-11-23", open_at, {})
    body = {
        k: v for k, v in body.items() if k != "refresh"
    }  # POC7-05 옛 형식 = v1(갱신 칸 없음)
    return {
        **body,
        "schema": FW.SCHEMA["forward"],
        "kind": "prospective",
        "created_at": "2026-11-21T16:31:00+09:00",
    }


def test_old_format_record_is_sealed_only_when_it_matches(env):
    """옛 형식(본문에 kind · 입력 지문 없음) — 지금 계산과 같은 자료판 · 잠금 · 식 · 후보면 확정만 · 다르면 거부."""
    dst = env["tmp"] / "fw_old"
    shutil.copytree(env["cfg"].root, dst)
    cfg = dataclasses.replace(env["cfg"], root=dst)
    (dst / "forward").mkdir()
    body = _old_body(env, CUR.context(env["db"], None, trading))
    path = dst / "forward" / f"{SIGNAL}.json"
    path.write_text(json.dumps(FL.norm(body)))
    rec = FW.record(
        env["db"],
        cfg,
        lambda: datetime(2026, 11, 22, 10, tzinfo=KST),
        is_trading=trading,
    )
    assert rec["seal"]["kind"] == "prospective" and "kind" not in rec
    assert FW.forward_view(cfg, SIGNAL)["state"] == "ok"
    for name, edit in (
        ("schema", lambda b: b.update({"schema": "garbage"})),
        ("lock", lambda b: b.update({"lock": "nope"})),
        ("recipe", lambda b: b.update({"recipe_sha256": "0" * 64})),
        ("chosen", lambda b: b.update({"chosen": "w0.75_k4"})),
        ("open", lambda b: b.update({"entry_open_at": "2099-01-01T09:00:00+09:00"})),
        ("picks", lambda b: b["ranges"]["high"].update({"exp": []})),
        ("print", lambda b: b.update({"fingerprint": "0" * 64})),
    ):
        d2 = env["tmp"] / f"fw_old_{name}"
        shutil.copytree(env["cfg"].root, d2)
        (d2 / "forward").mkdir()
        bad = json.loads(json.dumps(FL.norm(body)))
        edit(bad)
        (d2 / "forward" / f"{SIGNAL}.json").write_text(json.dumps(bad))
        with pytest.raises(CheckRequired, match="지금 계산|손상"):
            FW.record(
                env["db"],
                dataclasses.replace(env["cfg"], root=d2),
                lambda: datetime(2026, 11, 22, tzinfo=KST),
                is_trading=trading,
            )
        assert not (d2 / "forward" / f"{SIGNAL}.seal.json").exists()


def test_forward_view_is_strict(env):
    """반박 검토 5 — 확정 파일의 기준 주 · 편입 시각 · 시각 형식 · 구분(시각으로 다시 판정)이 맞아야 ok."""
    cfg, _ = _rec(env, "fw_strict", datetime(2026, 11, 22, 12, tzinfo=KST))
    seal_p = cfg.root / "forward" / f"{SIGNAL}.seal.json"
    good = json.loads(seal_p.read_text())
    for edit in (
        lambda o: o.update(
            {"confirmed_at": "2026-12-01T10:00:00+09:00"}
        ),  # 늦은 시각인데 prospective
        lambda o: o.update({"confirmed_at": 123}),
        lambda o: o.update({"confirmed_at": "2026-11-22T12:00:00"}),  # 시간대 없음
        lambda o: o.update({"signal": "2026-11-13"}),
        lambda o: o.update({"entry_open_at": "2026-11-30T09:00:00+09:00"}),
        lambda o: o.update({"kind": "retrospective"}),
    ):
        bad = dict(good)
        edit(bad)
        seal_p.write_text(json.dumps(bad))
        assert FW.forward_view(cfg, SIGNAL)["state"] == "broken", bad
    seal_p.write_text(json.dumps(good))
    assert FW.forward_view(cfg, SIGNAL)["state"] == "ok"


def _moving_db(env, name: str) -> Path:
    db = env["tmp"] / f"{name}.sqlite"
    shutil.copyfile(env["db"], db)
    return db


def _stable(env, db):
    ctx = CUR.context(db, None, trading)
    week = CUR.this_week(ctx, env["lock"]["chosen"], "official")
    return ctx.fingerprint, {
        r: (week["ranges"][r]["base"], week["ranges"][r]["exp"])
        for r in ("high", "small")
    }


def _change_during_compute(monkeypatch, db: Path, revert: bool):
    """F7 — 한 저장판을 읽은 뒤(계산 중) 기준일 종가를 바꿈 · revert = 계산이 끝나기 전에 되돌림(ABA)."""
    real = CUR.this_week

    def week(ctx, *a, **k):
        with sqlite3.connect(db) as con:
            con.execute(
                "UPDATE etf_daily_price SET close = close * 3 WHERE ticker='E00000' AND date=?",
                (SIGNAL,),
            )
        try:
            return real(ctx, *a, **k)
        finally:
            if revert:
                with sqlite3.connect(db) as con:
                    con.execute(
                        "UPDATE etf_daily_price SET close = close / 3"
                        " WHERE ticker='E00000' AND date=?",
                        (SIGNAL,),
                    )

    monkeypatch.setattr(CUR, "this_week", week)


@pytest.mark.parametrize("revert", [False, True])
def test_record_uses_one_snapshot_when_data_changes(env, monkeypatch, revert, request):
    """검증자 r2 F7 — 계산 중 저장이 바뀌어도(되돌려도) 후보 · 지문 = 처음 읽은 한 저장판."""
    db = _moving_db(env, f"moving_rec_{request.node.callspec.id}")
    fp, picks = _stable(env, db)
    dst = env["tmp"] / f"fw_moving_{request.node.callspec.id}"
    shutil.copytree(env["cfg"].root, dst)
    _change_during_compute(monkeypatch, db, revert)
    rec = FW.record(
        db,
        dataclasses.replace(env["cfg"], root=dst),
        lambda: datetime(2026, 11, 22, tzinfo=KST),
        is_trading=trading,
    )
    assert rec["fingerprint"] == fp
    assert {
        r: (rec["ranges"][r]["base"], rec["ranges"][r]["exp"]) for r in picks
    } == picks


def test_current_uses_one_snapshot_and_screen_refuses_other_snapshot(env, monkeypatch):
    db = _moving_db(env, "moving_cur")
    fp, picks = _stable(env, db)
    _change_during_compute(monkeypatch, db, revert=True)
    got = CUR.current(
        db, env["cfg"], None, datetime(2026, 11, 23, tzinfo=KST), is_trading=trading
    )
    assert (
        got["fingerprint"] == fp
        and {r: (got["ranges"][r]["base"], got["ranges"][r]["exp"]) for r in picks}
        == picks
    )
    monkeypatch.undo()
    db2 = _moving_db(env, "moving_scr")
    ctx = H.load_context(
        db2,
        None,
        filters=CUR.FILTERS,
        official=None,
        dictionary=None,
        is_trading=trading,
    )
    with sqlite3.connect(db2) as con:
        con.execute(
            "UPDATE etf_daily_price SET close = close * 1.5 WHERE ticker='E00001' AND date=?",
            (SIGNAL,),
        )
    got = CARD.screen(ctx, env["nolock"])
    assert got["state"] == "error" and "자료를 읽는 사이" in got["why"]


@pytest.mark.parametrize("d", WEEKS + [END])
def test_snapshot_cut_equals_separate_read(env, d):
    """한 저장판에서 자른 날짜 모양 = 운영 read_market(db, d) 를 따로 읽은 것(같은 저장 상태)."""
    wide = SN.read_wide(env["db"], END)
    a, b = SN.cut(wide, d), CU.read_market(env["db"], d)
    assert (
        a["end"] == b["end"]
        and a["names"] == b["names"]
        and a["kodex_full"] == b["kodex_full"]
    )
    assert a["raw"] == dict(b["raw"]) and CU.fingerprint(a) == CU.fingerprint(b)


def test_few_range_record_is_written_and_read_by_same_rule(env, monkeypatch):
    """검증자 r2 F8 — 선정 부족 범위(빈 목록)도 쓰기 · 확정 · 조회가 같은 검사 · 빈 값(None)은 쓰기 전에 거부."""
    real = CUR.this_week

    def few(ctx, combo, kind):
        w = real(ctx, combo, kind)
        w["ranges"]["small"].update(status="FEW", base=[], exp=[], n_comp=1)
        return w

    monkeypatch.setattr(CUR, "this_week", few)
    cfg, rec = _rec(env, "fw_few", datetime(2026, 11, 22, tzinfo=KST))
    assert rec["ranges"]["small"] == {
        "status": "FEW",
        "n_range": rec["ranges"]["small"]["n_range"],
        "n_comp": 1,
        "base": [],
        "exp": [],
    }
    assert FW.forward_view(cfg, SIGNAL)["state"] == "ok"

    def nulls(ctx, combo, kind):
        w = few(ctx, combo, kind)
        w["ranges"]["small"].update(base=None, exp=None)
        return w

    monkeypatch.setattr(CUR, "this_week", nulls)
    dst = env["tmp"] / "fw_null"
    shutil.copytree(env["cfg"].root, dst)
    with pytest.raises(CheckRequired, match="형식이 맞지 않음.*쓰지 않음"):
        FW.record(
            env["db"],
            dataclasses.replace(env["cfg"], root=dst),
            lambda: datetime(2026, 11, 22, tzinfo=KST),
            is_trading=trading,
        )
    assert not (dst / "forward").exists() or not any((dst / "forward").iterdir())


def test_record_keeps_input_fingerprints(env):
    cfg, rec = _rec(env, "fw_inputs", datetime(2026, 11, 22, tzinfo=KST))
    ctx = CUR.context(env["db"], None, trading)
    assert set(rec["inputs"]) == set(WEEKS[:1] + WEEKS[2:])  # 기준일 · 1 · 2 · 4주 전
    assert rec["inputs"] == {d: ctx.restore(d)["fingerprint"] for d in rec["inputs"]}
    assert rec["fingerprint"] == ctx.fingerprint


def test_next_trading_skips_weekend():
    assert CUR.next_trading("2026-11-20", trading) == "2026-11-23"
    with pytest.raises(CheckRequired):
        CUR.next_trading("2026-11-20", lambda d: False)


# ── CLI ─────────────────────────────────────────────────────


def _cli():
    path = Path(__file__).resolve().parents[1] / "scripts" / "run_candidate_scoring.py"
    spec = importlib.util.spec_from_file_location("p705_cli", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_cli_current_and_check_required(env, monkeypatch, capsys):
    mod = _cli()
    monkeypatch.setattr(mod, "MARKET_DB", env["db"])
    monkeypatch.setattr(mod, "Config", lambda: env["nolock"])
    real_ctx = CUR.context
    monkeypatch.setattr(
        CUR,
        "context",
        lambda db, end, is_trading=None, filters=None: real_ctx(
            db, end, trading, filters
        ),
    )
    assert mod.main(["current"]) == 0
    out = json.loads(
        capsys.readouterr().out.strip().splitlines()[-1].removeprefix("RESULT ")
    )
    assert out["state"] == "ok" and out["kind"] == "draft"
    assert mod.main(["record"]) == 2
    out = json.loads(
        capsys.readouterr().out.strip().splitlines()[-1].removeprefix("RESULT ")
    )
    assert out["status"] == "CHECK_REQUIRED" and "잠금" in out["error"]
    assert set(COMBOS) >= {out.get("combo", combo_id(*DRAFT))}


# ── AC1 · AC2 확인 ───────────────────────────────────────────


@pytest.fixture
def no_meta(monkeypatch):
    from app import api_etf_compare as AE

    monkeypatch.setattr(AE, "_official", lambda: ({}, {"status": "unavailable"}))
    monkeypatch.setattr(AE, "_dictionary", lambda: (None, {"status": "unavailable"}))


def test_signal_top30_matches_operating_summary(env, no_meta):
    from app.candidate_scoring import crosscheck as XC

    ctx = CUR.context(env["db"], None, trading)
    week = CUR.this_week(ctx, combo_id(*DRAFT), "draft")
    op = XC.operating_at(env["db"], SIGNAL)
    assert op["status"] == "ok" and op["end_date"] == SIGNAL and len(op["top"]) == 30
    got = XC.at_signal(ctx, week, op)
    assert got["status"] == "SAME", got["same"]
    bad = json.loads(json.dumps(op))
    bad["top"][3][0] += 1
    assert XC.at_signal(ctx, week, bad)["same"]["top30"] is False
    bad = json.loads(json.dumps(op))
    bad["top"][0][2] += 0.0001
    assert XC.at_signal(ctx, week, bad)["status"] == "DIFFERENT"


def test_check_records_again_and_changed_case(env, no_meta):
    from app.candidate_scoring import crosscheck as XC

    cfg = dataclasses.replace(env["nolock"], root=env["tmp"] / "checks_root")
    rec = XC.check(
        env["db"],
        cfg,
        datetime(2026, 11, 27, tzinfo=timezone.utc),
        research="w0.75_k4",
        fetch=lambda p: {},
        is_trading=trading,
    )
    assert (
        rec["end"]["status"] == "DATA_CHANGED"
    )  # 서버 응답이 없으면 같음으로 치지 않음
    assert rec["at_signal"]["status"] == "SAME" and rec["again"]["same"] is True
    ch = rec["changed"]
    assert ch["from"] == combo_id(*DRAFT) and ch["to"] == "w0.75_k4"
    for r in ("high", "small"):
        c = ch["ranges"][r]
        assert sorted(set(c["exp_a"]) ^ set(c["exp_b"])) == sorted(c["why"])
        for code, why in c["why"].items():
            assert set(why["a"]["items"]) == {"month", "rank_up_2"} and set(
                why["b"]["items"]
            ) == {"month", "rank_up_4"}
    saved = json.loads(next((cfg.root / "checks").iterdir()).read_text())
    assert saved["id"] == rec["id"] and saved["schema"] == "poc7_05_check_v1"


def test_old_body_sealed_after_correction_lock_same_formula(env):
    """정정 잠금(같은 식 · 같은 설정) 뒤에도 앞 잠금으로 남긴 후보 파일은 확정할 수 있음 · 없는 잠금 id 는 거부."""
    dst = env["tmp"] / "fw_relock"
    shutil.copytree(env["cfg"].root, dst)
    cfg = dataclasses.replace(env["cfg"], root=dst)
    (dst / "forward").mkdir()
    body = _old_body(env, CUR.context(env["db"], None, trading))
    (dst / "forward" / f"{SIGNAL}.json").write_text(json.dumps(FL.norm(body)))
    new = FL.prepare(cfg, datetime(2026, 11, 27, 1, tzinfo=timezone.utc), reason="정정")
    assert new["id"] != body["lock"] and new["chosen"] == body["chosen"]
    rec = FW.record(
        env["db"], cfg, lambda: datetime(2026, 11, 22, tzinfo=KST), is_trading=trading
    )
    assert rec["lock"] == body["lock"] and rec["seal"]["kind"] == "prospective"


def test_seal_without_body_or_dir_is_broken_for_both_record_and_view(env):
    """반박 검토 N4 — 확정 파일만 남음 · 자리가 폴더 = 화면 · 기록 명령 모두 손상(한 함수 forward_state)."""
    for name, make in (
        ("seal_only", lambda d: (d / f"{SIGNAL}.seal.json").write_text("{}")),
        (
            "seal_dir",
            lambda d: (
                (d / f"{SIGNAL}.json").write_text("{}"),
                (d / f"{SIGNAL}.seal.json").mkdir(),
            ),
        ),
    ):
        dst = env["tmp"] / f"fw_{name}"
        shutil.copytree(env["cfg"].root, dst)
        (dst / "forward").mkdir()
        make(dst / "forward")
        cfg = dataclasses.replace(env["cfg"], root=dst)
        assert FW.forward_view(cfg, SIGNAL)["state"] == "broken"
        with pytest.raises(CheckRequired, match="손상"):
            FW.record(
                env["db"],
                cfg,
                lambda: datetime(2026, 11, 22, tzinfo=KST),
                is_trading=trading,
            )


def test_seal_before_body_created_is_broken(env):
    """반박 검토 N6 — 확정 시각이 후보 파일 생성 시각보다 앞서면 손상."""
    cfg, _ = _rec(env, "fw_order", datetime(2026, 11, 22, 12, tzinfo=KST))
    body_p = cfg.root / "forward" / f"{SIGNAL}.json"
    seal_p = cfg.root / "forward" / f"{SIGNAL}.seal.json"
    body = json.loads(body_p.read_text())
    body["created_at"] = "2026-11-23T10:00:00+09:00"
    raw = json.dumps(body).encode()
    body_p.write_bytes(raw)
    seal = json.loads(seal_p.read_text())
    seal["record_sha256"] = hashlib.sha256(raw).hexdigest()
    seal_p.write_text(json.dumps(seal))
    assert FW.forward_view(cfg, SIGNAL)["state"] == "broken"


@pytest.mark.parametrize("edit", ["drop_field", "add_entry"])
def test_record_refuses_when_its_lock_is_not_strictly_readable(env, edit):
    """검토 D4 — 후보 파일이 가리키는 (앞선) 잠금이 엄격 읽기를 통과하지 못하면 확정하지 않음."""
    dst = env["tmp"] / f"fw_d4_{edit}"
    shutil.copytree(env["cfg"].root, dst)
    cfg = dataclasses.replace(env["cfg"], root=dst)
    (dst / "forward").mkdir()
    body = _old_body(env, CUR.context(env["db"], None, trading))
    (dst / "forward" / f"{SIGNAL}.json").write_text(json.dumps(FL.norm(body)))
    FL.prepare(cfg, datetime(2026, 11, 27, 1, tzinfo=timezone.utc), reason="정정")
    p = dst / "locks" / body["lock"] / "lock.json"
    o = json.loads(p.read_text())
    if edit == "drop_field":
        o.pop("code")
    else:
        o["code"]["app/extra.py"] = "0" * 64
    p.write_text(json.dumps(o))
    with pytest.raises(CheckRequired, match="가리키는 잠금을 엄격히 읽지 못함"):
        FW.record(
            env["db"],
            cfg,
            lambda: datetime(2026, 11, 22, tzinfo=KST),
            is_trading=trading,
        )
    assert not (dst / "forward" / f"{SIGNAL}.seal.json").exists()


def test_forward_folder_slot_that_is_a_link_is_broken(env):
    """검토 D1 · D2 — 전향 기록 폴더 자리가 링크면 '아직 없음'이 아니라 손상(디스크 · 한 판 같은 판정)."""
    from app.candidate_scoring import records as RS

    cfg, _ = _rec(env, "fw_d1_link", datetime(2026, 11, 22, 12, tzinfo=KST))
    (cfg.root / "forward").rename(cfg.root / "forward_moved")
    (cfg.root / "forward").symlink_to(cfg.root / "forward_moved")
    assert FW.forward_view(cfg, SIGNAL)["state"] == "broken"
    snap = RS.read_tree(cfg.root)
    assert FW.forward_view(cfg, SIGNAL, snap)["state"] == "broken"
    with pytest.raises(CheckRequired):
        FW.record(
            env["db"],
            cfg,
            lambda: datetime(2026, 11, 22, 13, tzinfo=KST),
            is_trading=trading,
        )
