"""POC7-05 연구판 화면 — 카드 · 드롭다운 '실험식 후보' · ① 선별식 줄 · 카드에서 같은 ETF 검토 · 저장 · 다시 열기(tmp DB)."""

from __future__ import annotations

import copy
import dataclasses
import json
import html as HT
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.candidate_scoring import card as CARD
from app.candidate_scoring import current as CUR
from app.candidate_scoring import forward as FW
from app.candidate_scoring import flow as FL
from app.candidate_scoring import records as RS
from app.candidate_scoring import verify as VF
from app.candidate_scoring import screen as SCR
from app.candidate_scoring.protocol import DRAFT, RANGES, CheckRequired, combo_id
from app.weekly_decision import lines as L
from app.weekly_decision import page_saved as PS
from app.weekly_decision import store as ST
from app.weekly_decision import server as SV
from tests._poc7_04_support import FILTERS, FakeReader, _bid, _decision, trading
from tests.test_poc7_05_candidate_scoring import make_cfg
from tests.test_poc7_05_candidate_scoring_current import SIGNAL, make_market

NOW = datetime(2026, 11, 27, tzinfo=timezone.utc)


RT = " · 확정에 쓴 시장 자료 갱신 11/21 16:00 완료(가격 못 받음 1개)"  # POC7-06 판정 Q5 — 새 형식 기록의 갱신 근거


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("p705p").resolve()
    db = make_market(tmp)
    cfg = make_cfg(tmp, tmp / "locked")
    FL.explore(cfg, NOW)
    lock = FL.prepare(cfg, NOW.replace(minute=1))
    run_cfg = dataclasses.replace(cfg, root=tmp / "ran")
    shutil.copytree(cfg.root, run_cfg.root)
    FL.run(run_cfg, NOW.replace(minute=2))
    return {
        "tmp": tmp,
        "db": db,
        "draft": dataclasses.replace(cfg, root=tmp / "none"),
        "locked": cfg,
        "ran": run_cfg,
        "lock": lock,
    }


def _app(env, tmp_path: Path, cfg, end=None, selection=None) -> SV.App:
    root = tmp_path / "root"
    root.mkdir(exist_ok=True)
    return SV.App(
        db=env["db"],
        decision_db=_decision(tmp_path, []),
        root=root,
        end=end,
        filters=FILTERS,
        sources=lambda: ({}, None),
        reader=FakeReader(),
        is_trading=trading,
        selection=selection or CARD.ScreenCache(cfg),  # 연구 서버와 같은 제공자
    )


def _text(html: str) -> str:
    return re.sub(r"[ \t]+", " ", HT.unescape(re.sub(r"<[^>]+>", " ", html)))


def _week(app: SV.App):
    return app.week(app.context())


def test_card_dropdown_and_one_line_draft(env, tmp_path):
    app = _app(env, tmp_path, env["draft"])
    week = _week(app)
    assert week["kind"] == "draft" and week["combo"] == combo_id(*DRAFT)
    tk = week["ranges"]["high"]["exp"][0]
    page = app.page(tk)
    card = page.split('<div class="sel">', 1)[1].split('<div class="pick">', 1)[0]
    t = _text(card)
    assert "이번 주 선별식 비교" in t and "연구 계산(가안" in t and "공식 결과 전" in t
    assert "선별 기준 11/20(금) 마감" in t and "아래 검토 기준일은 11/23" in t
    for r in RANGES:
        rg = week["ranges"][r]
        assert f"범위 {rg['n_range']}개 · 비교 가능 {rg['n_comp']}개" in t
        for c in set(rg["base"]) | set(rg["exp"]):
            assert f'href="/?ticker={c}"' in card
    assert "비교에서 빠진 ETF" in t and "LATE01" in card  # 4주 전 순위 없는 새 상장
    assert "실험식에만" in t or "같은 3개를 골랐습니다" in t
    group = re.search(
        r'<optgroup label="실험식 후보\(연구 계산 · 11/20 마감\)">(.*?)</optgroup>',
        page,
    ).group(1)
    want = [c for r in RANGES for c in week["ranges"][r]["exp"]]
    assert (
        re.findall(r'<option value="([^"]+)">', group) == want
        and "selected" not in group
    )
    one = page.split('<span class="step">1</span>', 1)[1]
    t1 = _text(one.split("같은 기간 KODEX 200", 1)[0])
    assert (
        "선별식(11/20 마감 기준)" in t1
        and "실험식 선정" in t1
        and "연구 계산(가안) · 이 줄은 11/20 마감 값" in t1
    )
    d = week["ranges"]["high"]["details"][tk]
    assert (
        f"순위 {L.md(d['lag']['date'])} {d['lag']['rank']}위({d['lag']['n']}개 중)"
        in t1
    )


def test_official_card_has_result_line_and_reason(env, tmp_path):
    app = _app(env, tmp_path, env["ran"])
    week = _week(app)
    off = week["official"]
    assert week["kind"] == "official" and off["chosen"] == env["lock"]["chosen"]
    t = _text(app.page(week["ranges"]["high"]["base"][0]))
    assert "실험식 = 잠근 식(" in t and "실험식 후보(잠근 식 · 11/20 마감)" in app.page(
        None
    )
    for r in RANGES:
        o = off["ranges"][r]
        assert f"지난 기간 결과: {o['label']} — " in t and f"유효 {o['valid']}주" in t


def test_locked_without_run_says_unread(env, tmp_path):
    t = _text(_app(env, tmp_path, env["locked"]).page(None))
    assert "지난 기간 결과: 마지막 잠금의 확인 실행 전 — 앞 실행 결과는 쓰지 않음" in t


@pytest.mark.parametrize(
    "o,want",
    [
        (
            {"code": "UNDECIDABLE", "label": "판정 불가"},
            "유효 주 · 확인 가능한 자리가 기준에 못 미침",
        ),
        (
            {"code": "NOT_OBSERVED", "label": "효용 미관측", "delta": -0.001},
            "높지 않음(주당 −0.100%p)",
        ),
        (
            {"code": "CANDIDATE", "label": "연구 후보", "delta": 0.001},
            "95% 구간도 0 보다 큼",
        ),
        (
            {
                "code": "RETRO",
                "label": "회고 설명",
                "delta": 0.001,
                "failed": ["lo_positive", "turn_more"],
                "alt_ok": False,
            },
            "0 을 포함 · 교체가",
        ),
        (
            {
                "code": "RETRO",
                "label": "회고 설명",
                "delta": 0.001,
                "failed": [],
                "alt_ok": False,
            },
            "결측을 달리 처리하면",
        ),
    ],
)
def test_official_reason_sentence(o, want):
    base = {
        "delta": 0.001,
        "lo": -0.001,
        "hi": 0.002,
        "valid": 10,
        "scheduled": 10,
        "failed": ["lo_positive"],
        "alt_ok": True,
    }
    week = {
        "kind": "official",
        "official": {
            "state": "ok",
            "verify": "MATCH",
            "ranges": {"high": {**base, **o}},
        },
    }
    head = SCR._official_lines(week, "high")[0]
    assert head.startswith(f"지난 기간 결과: {o['label']} — ") and want in head
    if o["code"] == "RETRO" and o["failed"]:
        assert (
            "결측을 달리" not in head
        )  # 기본 조건 미달이 있으면 대안 문구는 덧붙이지 않음


def test_card_name_opens_same_etf_review_and_save_reopen(env, tmp_path):
    """판정 §3 — 카드 · 드롭다운으로 고른 ETF 의 기존 상세 · AI 질문 · 저장 · 다시 열기로 이어짐(① 줄도 함께 고정)."""
    app = _app(env, tmp_path, env["ran"])
    week = _week(app)
    tk = week["ranges"]["small"]["exp"][0]
    page = app.page(tk)
    assert (
        f'<option value="{tk}" selected>' in page
    )  # 원래 묶음에서 그 ETF 가 골라져 있음
    bid = _bid(page)
    snap = app.builds[bid]
    assert (
        snap["ticker"] == tk
        and snap["review"]["selection"]["ranges"]["small"]["in_exp"] is True
    )
    assert "선별식(" not in snap["copy"]  # AI 질문 글은 POC7-04 계약 그대로
    code, out = app.save(
        {
            "build_id": bid,
            "ticker": tk,
            "verdict": "hold",
            "reason": "",
            "next_check": "",
        }
    )
    assert code == 200
    doc = ST.load(app.root, out["review_id"])
    assert "선별식(11/20 마감 기준)" in doc["snapshot"]["screen"]["one"]
    assert "선별식(11/20 마감 기준)" in _text(PS.render_saved(doc))


def test_etf_outside_ranges_has_no_line(env, tmp_path):
    app = _app(env, tmp_path, env["draft"])
    week = _week(app)
    inside = set(week["ranges"]["high"]["codes"]) | set(
        week["ranges"]["small"]["codes"]
    )
    out = next(
        x["ticker"] for x in app.context().build["items"] if x["ticker"] not in inside
    )
    page = app.page(out)
    assert "선별식(" not in page and "selection" not in app.builds[_bid(page)]["review"]
    miss = CARD.for_ticker(week, "LATE01")
    assert (
        miss["ranges"]["high"]["detail"] is None
        and "4주 전" in miss["ranges"]["high"]["missing"]
    )
    assert "비교에서 빠짐(" in _text(SCR.fact_html(miss)[1])


def test_selection_failure_keeps_review_page(env, tmp_path, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("계산 오류")

    monkeypatch.setattr(CUR, "this_week", boom)
    app = _app(env, tmp_path, env["draft"])
    page = app.page(None)
    assert (
        "이번 주 선별식 비교를 계산하지 못했습니다(RuntimeError: 계산 오류)"
        in _text(page)
    )
    assert "실험식 후보(" not in page and '<span class="step">1</span>' in page


def test_no_selection_means_poc7_04_page_unchanged(env, tmp_path):
    a = _app(env, tmp_path, env["draft"])
    b = SV.App(
        db=env["db"],
        decision_db=_decision(tmp_path, []),
        root=tmp_path / "root",
        end=None,
        filters=FILTERS,
        sources=lambda: ({}, None),
        reader=FakeReader(),
        is_trading=trading,
    )
    pa, pb = a.page("E00001"), b.page("E00001")
    assert (
        "이번 주 선별식 비교" in pa
        and "이번 주 선별식 비교" not in pb
        and "선별식(" not in pb
    )


def test_signal_equals_detail_end_shows_one_date(env, tmp_path):
    app = _app(env, tmp_path, env["draft"], end=SIGNAL)
    t = _text(app.page(None))
    assert "선별 기준 11/20(금) 마감" in t and "아래 검토 기준일은" not in t


# ── 검증자 r1 F5 · F6 · 판정 Q8 ─────────────────────────────


def test_changed_setting_case_on_card(env, tmp_path):
    """F5 — 카드 '설정을 바꾸면' 펼침 = 두 식의 3개 · 들어온 · 빠진 후보의 순서와 항목 점수."""
    app = _app(env, tmp_path, env["draft"])
    week = _week(app)
    assert week["alt"]["combo"] == "w0.25_k2" == CARD.alt_combo(week["combo"])
    assert CARD.alt_combo("w0.25_k4") == "w0.75_k4"
    page = app.page(None)
    t = _text(page)
    assert t.count("설정을 바꾸면(순위 개선 가중치 0.25 · 같은 2주)") == 2
    assert "연구 계산 — 판정에 쓰지 않음" in t
    for r in RANGES:
        c = week["alt"]["ranges"][r]
        for x in c["in"]:
            y = c["why"][x]
            assert (
                f"{y['name']} 들어옴 — 지금 식 {y['a_rank']}위 → 바꾼 식 {y['b_rank']}위"
                in t
            )
            assert f"합계 {y['a']['total']:.2f} → {y['b']['total']:.2f}" in t
        for x in c["out"]:
            assert f"{c['why'][x]['name']} 빠짐 — 지금 식" in t


def test_top30_title_when_negative_inside(env, tmp_path):
    """F6 — 상위 30에 1개월 0% 이하가 든 주의 제목 = '1개월 수익률 상위 30'(드롭다운 · ① 줄 이름도)."""
    week = copy.deepcopy(_week(_app(env, tmp_path, env["draft"])))
    week["high_has_negative"] = True
    card = SCR.card_html(week)
    assert "<h3>1개월 수익률 상위 30</h3>" in card and "많이 오른 범위 —" not in card
    assert "상위 30 · 실험식 1 · " in SCR.optgroup_html(week)
    sel = CARD.for_ticker(week, week["ranges"]["high"]["exp"][0])
    assert _text(SCR.fact_html(sel)[1]).startswith("상위 30 범위")
    week["high_has_negative"] = False
    assert "<h3>많이 오른 범위 — 1개월 수익률 상위 30</h3>" in SCR.card_html(week)


def _forward_cfg(env, name):
    cfg = dataclasses.replace(env["ran"], root=env["tmp"] / name)
    shutil.copytree(env["ran"].root, cfg.root)
    return cfg


def _reseal(cfg, edit_body):
    """본문을 고치고 확정 파일 해시만 맞춤(자료가 바뀐 뒤 · 다른 잠금으로 남긴 기록을 흉내)."""
    import hashlib

    body_p = cfg.root / "forward" / f"{SIGNAL}.json"
    seal_p = cfg.root / "forward" / f"{SIGNAL}.seal.json"
    body = json.loads(body_p.read_text())
    edit_body(body)
    raw = json.dumps(body).encode()
    body_p.write_bytes(raw)
    seal = json.loads(seal_p.read_text())
    seal["record_sha256"] = hashlib.sha256(raw).hexdigest()
    seal_p.write_text(json.dumps(seal))


def test_card_shows_forward_record_states(env, tmp_path):
    """판정 Q8 — 일반 화면은 기록을 조회한다(없음 · 확정 전 · 전향 · 회고 · 읽지 못함 · 후보 다름 · 앞 잠금)."""

    def line(cfg):
        page = _app(env, tmp_path, cfg).page(None)
        subs = re.findall(r'<div class="sub">([^<]*)</div>', page)
        return next(x for x in subs if x.startswith("이 주 전향 기록"))

    cfg = _forward_cfg(env, "fw_none")
    assert line(cfg).startswith("이 주 전향 기록: 아직 없음")
    early = datetime(2026, 11, 22, 12, tzinfo=CUR.KST)
    FW.record(env["db"], cfg, lambda: early, is_trading=trading)
    body_raw = (cfg.root / "forward" / f"{SIGNAL}.json").read_bytes()
    want = "이 주 전향 기록: 11/22 12:00 확정 · 편입 시가(11/23 09:00) 전 → 전향"
    assert line(cfg) == want + RT
    seal = cfg.root / "forward" / f"{SIGNAL}.seal.json"
    raw = seal.read_text()
    seal.write_text(raw.replace('"confirmed_at": "', '"confirmed_at": "x'))
    assert line(cfg).startswith("이 주 전향 기록을 읽지 못함 — 엄격 읽기 실패")
    seal.write_text(raw)
    _reseal(cfg, lambda b: b.update({"lock": "20200101T000000Z_00000000"}))  # 없는 잠금
    assert line(cfg) == want + " · 기록의 잠금 근거가 지금 잠금과 맞지 않음" + RT
    _reseal(
        cfg, lambda b: b.update({"lock": "29991231T000000Z_ffffffff"})
    )  # 지금보다 뒤 잠금
    assert line(cfg) == want + " · 기록의 잠금 근거가 지금 잠금과 맞지 않음" + RT
    lid = next((cfg.root / "locks").iterdir()).name
    _reseal(
        cfg, lambda b: b.update({"lock": lid, "recipe_sha256": "0" * 64})
    )  # 다른 설정
    assert line(cfg) == want + " · 기록의 잠금 근거가 지금 잠금과 맞지 않음" + RT
    seal.write_text(raw)
    (cfg.root / "forward" / f"{SIGNAL}.json").write_bytes(body_raw)
    _reseal(
        cfg,
        lambda b: b["ranges"]["high"].update({"exp": b["ranges"]["high"]["exp"][::-1]}),
    )
    assert line(cfg).endswith(
        "지금 화면 계산과 후보가 다름(자료가 바뀌었을 수 있음)" + RT
    )
    seal.unlink()
    assert "확정 기록이 없어 전향으로 치지 않음" in line(cfg)
    cfg2 = _forward_cfg(env, "fw_late")
    FW.record(
        env["db"],
        cfg2,
        lambda: datetime(2026, 11, 23, 9, 30, tzinfo=CUR.KST),
        is_trading=trading,
    )
    assert line(cfg2).endswith("편입 시가(11/23 09:00) 뒤 → 회고" + RT)
    t = _text(_app(env, tmp_path, env["draft"]).page(None))
    assert "이 주 전향 기록" not in t  # 잠금 전(가안)은 기록 줄 없음


def test_same_app_sees_new_lock_run_and_record(env, tmp_path):
    """반박 검토 1 — 같은 연구 서버(같은 App · 같은 시세)에서 잠금 · 실행 · 기록 · 검산이 생기면 카드가 다시 계산."""
    cfg = dataclasses.replace(env["ran"], root=env["tmp"] / "same_app")
    cfg.root.mkdir()
    shutil.copytree(env["locked"].root / "explore", cfg.root / "explore")
    shutil.copytree(env["locked"].root / "explore_weeks", cfg.root / "explore_weeks")
    app = _app(env, tmp_path, cfg)
    assert "연구 계산(가안" in _text(app.page(None))
    FL.prepare(cfg, NOW.replace(minute=5))
    assert "마지막 잠금의 확인 실행 전" in _text(app.page(None))
    FL.run(cfg, NOW.replace(minute=6))
    t = _text(app.page(None))
    assert (
        "지난 기간 결과: " in t
        and "독립 검산 전" in t
        and "이 주 전향 기록: 아직 없음" in t
    )
    VF.verify(cfg, NOW.replace(minute=7))
    assert "독립 검산 일치" in _text(app.page(None))
    assert "정정 잠금" not in _text(app.page(None))  # 첫 잠금은 정정 줄 없음
    FW.record(
        env["db"],
        cfg,
        lambda: datetime(2026, 11, 22, 12, tzinfo=CUR.KST),
        is_trading=trading,
    )
    page = app.page(None)
    assert "이 주 전향 기록: 11/22 12:00 확정" in _text(page)


def _run_of(cfg):
    (run,) = (
        next(d for d in (cfg.root / "locks").iterdir() if (d / "runs").exists())
        / "runs"
    ).iterdir()
    return run


def _rehash_run(cfg, name):
    """보고를 고친 뒤 실행 기록의 파일 해시까지 맞춤(일관되게 고친 경우를 흉내)."""
    import hashlib

    run = _run_of(cfg)
    rec = json.loads((run / "run.json").read_text())
    rec["files"][name] = hashlib.sha256((run / name).read_bytes()).hexdigest()
    (run / "run.json").write_text(json.dumps(rec))


def test_report_changed_after_run_or_verify_is_not_shown_as_verified(env, tmp_path):
    """검증자 r2 F10 — 검산 뒤 보고 수치를 바꾸면 '독립 검산 일치'를 붙이지 않음(파일 해시로 묶음)."""
    cfg = _forward_cfg(env, "f10")
    VF.verify(cfg, NOW.replace(minute=8))
    app = _app(env, tmp_path, cfg)
    assert _text(app.page(None)).count("독립 검산 일치") == 2
    run = _run_of(cfg)
    rep = json.loads((run / "report.json").read_text())
    rep["summary"]["high"]["base"]["delta"] = 0.025
    (run / "report.json").write_text(json.dumps(rep))
    t = _text(app.page(None))  # 같은 카드 인스턴스
    assert (
        "지난 기간 결과: 잠금 · 보고 파일이 확인 실행 기록과 다름" in t
        and "독립 검산 일치" not in t
    )
    _rehash_run(cfg, "report.json")  # 실행 기록까지 맞춰 고쳐도
    t = _text(app.page(None))
    assert (
        "+2.500%p" in t
        and "검산 뒤 기록이 바뀜 — 다시 검산 필요" in t
        and "독립 검산 일치" not in t
    )


def test_broken_report_and_drawing_failure_keep_page(env, tmp_path):
    """반박 검토 5 — 보고가 손상돼도 · 그리기가 실패해도 검토 화면은 열림."""
    cfg = _forward_cfg(env, "broken_rep")
    run = _run_of(cfg)
    rep = json.loads((run / "report.json").read_text())
    rep["summary"]["high"]["base"]["delta"] = "x"
    (run / "report.json").write_text(json.dumps(rep))
    _rehash_run(cfg, "report.json")  # 실행 기록과 같은 바이트인데 값이 손상
    t = _text(_app(env, tmp_path, cfg).page(None))
    assert "지난 기간 결과: 확인 실행 보고를 읽지 못함" in t and "왜 이번에 보나" in t
    week = copy.deepcopy(_week(_app(env, tmp_path, env["draft"])))
    week["ranges"]["high"]["details"] = None  # 예상 밖 값
    assert "그리지 못했습니다(TypeError)" in SCR.card_html(week)
    assert SCR.optgroup_html({"state": "ok", "ranges": None}) == ""
    assert SCR.fact_html({"ranges": None}) is None


def test_broken_lock_is_not_shown_as_draft(env, tmp_path):
    """잠금 기록이 손상되면 '연구 계산(가안)'으로 바꾸지 않고 카드에 사유(손상을 가안 표시로 덮지 않음)."""
    cfg = _forward_cfg(env, "broken_lock")
    lock = next(d for d in (cfg.root / "locks").iterdir()) / "lock.json"
    lock.write_bytes(lock.read_bytes()[:20])
    t = _text(_app(env, tmp_path, cfg).page(None))
    assert (
        "연구 계산(가안" not in t and "이번 주 선별식 비교를 계산하지 못했습니다" in t
    )


def test_check_uses_same_changed_case_as_card(env, tmp_path, monkeypatch):
    """반박 검토 7 — CLI check 의 설정 바꾼 사례 = 화면 펼침과 같은 식."""
    from app.candidate_scoring import crosscheck as XC

    monkeypatch.setattr(
        XC,
        "operating_at",
        lambda db, t: {
            "status": "ok",
            "end_date": t,
            "period": [None, None],
            "filters": {},
            "population": 0,
            "top": [],
        },
    )
    cfg = dataclasses.replace(env["draft"], root=env["tmp"] / "chk_root")
    rec = XC.check(env["db"], cfg, NOW, fetch=lambda p: {}, is_trading=trading)
    assert (
        rec["changed"]["to"]
        == CARD.alt_combo(rec["combo"])
        == _week(_app(env, tmp_path, env["draft"]))["alt"]["combo"]
    )


def test_correction_lock_reason_shown_once(env, tmp_path):
    week = copy.deepcopy(_week(_app(env, tmp_path, env["ran"])))
    week["official"].update(
        previous_lock="20261127T000000Z_aaaaaaaa",
        reason="교체 분모 정정",
        previous_runs={"OK": 1},
        explore_drift=["코드 a.py", "코드 b.py"],
    )
    t = _text(SCR.card_html(week))
    assert (
        t.count(
            "다시 잠근 잠금 — 앞 실행: 끝남 1 · 탐색 뒤 바뀐 곳: 코드 2파일 · 사유: 교체 분모 정정"
        )
        == 1
    )
    week["official"].update(
        previous_runs={"FAILED": 1}, explore_drift=["설정"]
    )  # 반박 검토 N3 — 사실대로
    t = _text(SCR.card_html(week))
    assert (
        "앞 실행: 실패 1 · 탐색 뒤 바뀐 곳: 설정 · 사유" in t and "코드만 고침" not in t
    )
    assert t.count("독립 검산") == 2


EVIDENCE_OF = {
    "explore.json": lambda root: next((root / "explore").iterdir()),
    "explore_weeks.json": lambda root: next((root / "explore_weeks").iterdir()),
    "lock.json": lambda root: next((root / "locks").iterdir()) / "lock.json",
    "weeks.json": lambda root: next((root / "locks").iterdir()) / "weeks.json",
    **{
        n: (lambda root, n=n: _run_of_root(root) / n)
        for n in ("report.json", "report.md", "rows.json", "run.json", "started.json")
    },
}


def _run_of_root(root):
    (run,) = (
        next(d for d in (root / "locks").iterdir() if (d / "runs").exists()) / "runs"
    ).iterdir()
    return run


@pytest.mark.parametrize("name", sorted(EVIDENCE_OF))
def test_any_evidence_change_drops_verified_mark(env, tmp_path, name):
    """검증자 r3 F11 — 검산이 읽은 근거 9개 중 하나라도 바뀌면(같은 연구 서버 · 다시 열기) '독립 검산 일치'를 내림."""
    cfg = _forward_cfg(env, f"f11_{name}")
    VF.verify(cfg, NOW.replace(minute=9))
    app = _app(env, tmp_path, cfg)
    assert _text(app.page(None)).count("독립 검산 일치") == 2
    path = EVIDENCE_OF[name](cfg.root)
    path.write_bytes(
        path.read_bytes() + b"\n"
    )  # 해석은 같고 바이트만 다름(해시 묶음만 시험)
    t = _text(app.page(None))
    assert "독립 검산 일치" not in t
    if (
        name == "lock.json"
    ):  # 실행 뒤 바뀐 잠금 = 엄격 읽기에서 멈춤(모든 경로 같은 검사 · r5 F17)
        assert "잠금 기록이 그 실행 때와 다름" in t
    else:
        assert (
            "검산 뒤 기록이 바뀜 — 다시 검산 필요" in t or "확인 실행 기록과 다름" in t
        )


def test_lock_json_missing_with_run_is_error_not_draft(env, tmp_path):
    """검증자 r3 F13 — 실행 흔적이 남았는데 잠금 기록이 없으면 가안이 아니라 손상(카드 · 기록 · 잠금 · 검산 모두)."""
    cfg = _forward_cfg(env, "f13")
    (next((cfg.root / "locks").iterdir()) / "lock.json").unlink()
    t = _text(_app(env, tmp_path, cfg).page(None))
    assert "연구 계산(가안" not in t and "잠금 기록이 없는데 실행 흔적이 있음" in t
    with pytest.raises(CheckRequired, match="잠금 기록이 없는데 실행 흔적"):
        FW.record(
            env["db"],
            cfg,
            lambda: datetime(2026, 11, 22, tzinfo=CUR.KST),
            is_trading=trading,
        )
    with pytest.raises(CheckRequired, match="잠금 기록이 없는데 실행 흔적"):
        FL.prepare(cfg, NOW.replace(minute=10), reason="x")
    with pytest.raises(CheckRequired, match="검산 어긋남"):
        VF.verify(cfg, NOW.replace(minute=11))
    rec = json.loads(sorted((cfg.root / "verify").iterdir())[-1].read_text())
    assert rec["status"] == "MISMATCH" and rec["diffs"][0].startswith(
        "/locks: 잠금 기록이 없는데"
    )


@pytest.mark.parametrize(
    "status,want",
    [
        ("RESULTS", "실행 기록 없이 결과 파일만 남음"),
        ("BROKEN", "실행 기록 손상"),
        ("STARTED", "계산 중 멈춤"),
    ],
)
def test_unfinished_run_states_in_plain_words(env, tmp_path, status, want):
    cfg = _forward_cfg(env, f"run_{status}")
    run = _run_of(cfg)
    if status == "RESULTS":
        (run / "run.json").unlink()
    elif status == "BROKEN":
        (run / "run.json").write_text("{")
    else:
        for n in ("run.json", "rows.json", "report.json", "report.md"):
            (run / n).unlink()
    t = _text(_app(env, tmp_path, cfg).page(None))
    if (
        status == "BROKEN"
    ):  # 손상 실행 기록 = 잠금을 대조할 수 없어 엄격 읽기에서 멈춤(r5 반박 검토 D1)
        assert "실행 기록을 읽을 수 없어 잠금을 대조하지 못함" in t
    else:
        assert (
            f"지난 기간 결과: 마지막 확인 실행이 끝나지 않음({want}) — 확인 필요" in t
        )


@pytest.mark.parametrize(
    "act,want",
    [
        (
            lambda c: (_run_of(c) / "notes.txt").write_text("x"),
            "검산 뒤 기록이 바뀜",
        ),  # N1 E1
        (
            lambda c: (_run_of(c).parent / "29991231T000000Z_ffffffff").mkdir(),
            "실행 폴더가 하나가 아님",
        ),  # N1 E2 · N2
        (
            lambda c: (_run_of(c).parent / "00000000T000000Z_00000000").mkdir(),
            "실행 폴더가 하나가 아님",
        ),  # N1 E2b
        (
            lambda c: (c.root / "explore" / "extra").mkdir(),
            "검산 뒤 기록이 바뀜",
        ),  # 폴더만 생김
    ],
)
def test_folder_level_changes_drop_verified_mark_on_same_app(env, tmp_path, act, want):
    """반박 검토 N1 · N2 — 파일 · 폴더 어떤 변화든(같은 연구 서버) '독립 검산 일치'를 내림(연구 폴더 지문)."""
    cfg = _forward_cfg(
        env, f"tree_{abs(hash(want)) % 10**6}_{len(list(env['tmp'].iterdir()))}"
    )
    VF.verify(cfg, NOW.replace(minute=12))
    app = _app(env, tmp_path, cfg)
    assert _text(app.page(None)).count("독립 검산 일치") == 2
    act(cfg)
    t = _text(app.page(None))
    assert "독립 검산 일치" not in t and want in t


def test_mismatch_verify_shown_as_mismatch_and_missing_report(env, tmp_path):
    """반박 검토 N8 — 근거가 빠져 생긴 MISMATCH 는 그대로 '어긋남' · 실행은 끝났는데 보고가 없으면 그 사유."""
    cfg = _forward_cfg(env, "n8")
    (_run_of(cfg) / "rows.json").unlink()
    with pytest.raises(CheckRequired, match="검산 어긋남"):
        VF.verify(cfg, NOW.replace(minute=13))
    assert _text(_app(env, tmp_path, cfg).page(None)).count("독립 검산 어긋남") == 2
    cfg2 = _forward_cfg(env, "n8b")
    (_run_of(cfg2) / "report.json").unlink()
    t = _text(_app(env, tmp_path, cfg2).page(None))
    assert "확인 실행 보고를 읽지 못함 — 실행은 끝났는데 보고 파일이 없음" in t


@pytest.mark.parametrize(
    "edit",
    [
        lambda v: v.update({"n_diffs": 1, "diffs": ["x"]}),  # MATCH 인데 어긋남 칸
        lambda v: v.update({"id": "다른 id"}),  # id ≠ 파일 이름
        lambda v: v.update({"status": "OK"}),
    ],
)
def test_inconsistent_verify_record_is_not_trusted(env, tmp_path, edit):
    """반박 검토 N9 — 검산 기록 자체의 앞뒤(상태 · 어긋남 수 · id)가 맞아야 그 결과를 보임."""
    cfg = _forward_cfg(env, f"n9_{len(list(env['tmp'].iterdir()))}")
    VF.verify(cfg, NOW.replace(minute=14))
    (vf,) = (cfg.root / "verify").iterdir()
    v = json.loads(vf.read_text())
    edit(v)
    vf.write_text(json.dumps(v))
    t = _text(_app(env, tmp_path, cfg).page(None))
    assert "검산 기록을 읽지 못함" in t and "독립 검산 일치" not in t


# ── r4 F16 — 연구 폴더 읽기 실패 · 쓰기와 겹침이 페이지를 막지 않음 ─────────


@pytest.mark.parametrize(
    "err", [CheckRequired("연구 폴더가 읽는 사이 계속 바뀜"), PermissionError("막힘")]
)
def test_tree_read_failure_is_error_card_not_page_error(
    env, tmp_path, monkeypatch, err
):
    """캐시 열쇠(폴더 지문) 계산이 실패해도 카드 오류 · POC7-04 검토 화면은 그대로 · 다시 읽히면 정상."""
    cache = CARD.ScreenCache(env["ran"])
    app = _app(env, tmp_path, env["ran"], selection=cache)

    def boom(*a, **k):
        raise err

    with monkeypatch.context() as m:
        m.setattr(RS, "read_tree", boom)
        page = app.page(None)
        assert "이번 주 선별식 비교를 계산하지 못했습니다(" in _text(page)
        assert '<span class="step">1</span>' in page
    assert "지난 기간 결과: " in _text(app.page(None))


def test_forward_write_racing_card_read_keeps_page(env, tmp_path, monkeypatch):
    """전향 기록 쓰기의 임시 파일이 목록과 읽기 사이에 사라져도(이름 바꿈) 다시 읽어 정상 카드 · 같은 한 판."""
    cfg = _forward_cfg(env, "race")
    tmp = cfg.root / "forward" / f".{SIGNAL}.json.{'c' * 32}.tmp"
    tmp.parent.mkdir(exist_ok=True)
    tmp.write_text("{}")
    real = Path.read_bytes

    def vanish(self):
        if self == tmp:
            tmp.unlink()
            raise FileNotFoundError(self)
        return real(self)

    got = {}
    real_screen = CARD.screen

    def spy(ctx, c, snap=None):
        got["snap"] = snap
        return real_screen(ctx, c, snap)

    cache = CARD.ScreenCache(cfg)
    app = _app(env, tmp_path, cfg, selection=cache)
    with monkeypatch.context() as m:
        m.setattr(Path, "read_bytes", vanish)
        m.setattr(CARD, "screen", spy)
        t = _text(app.page(None))
    assert "이 주 전향 기록: 아직 없음" in t and "계산하지 못했습니다" not in t
    assert cache._key[1] == got["snap"].digest(RS.ALL_SUBS)  # 열쇠와 카드가 같은 판


def test_card_reads_everything_from_the_one_snapshot(env, tmp_path):
    """r4 F16 — 카드는 받은 한 판으로만(식 · 공식 요약 · 검산 상태 · 전향 기록) — 판을 읽은 뒤 생긴 잠금 · 실행 ·
    검산 · 전향 기록은 그 카드에 섞이지 않고 · 새로 읽은 판에서만 보임."""
    cfg = dataclasses.replace(env["ran"], root=env["tmp"] / "one_snap")
    cfg.root.mkdir()
    shutil.copytree(env["locked"].root / "explore", cfg.root / "explore")
    shutil.copytree(env["locked"].root / "explore_weeks", cfg.root / "explore_weeks")
    ctx = _app(env, tmp_path, cfg).context()
    snaps = [CARD.read_snap(cfg)]
    FL.prepare(cfg, NOW.replace(minute=5))
    snaps.append(CARD.read_snap(cfg))
    FL.run(cfg, NOW.replace(minute=6))
    snaps.append(CARD.read_snap(cfg))
    VF.verify(cfg, NOW.replace(minute=7))
    FW.record(
        env["db"],
        cfg,
        lambda: datetime(2026, 11, 22, 12, tzinfo=CUR.KST),
        is_trading=trading,
    )
    got = [CARD.screen(ctx, cfg, s) for s in snaps] + [CARD.screen(ctx, cfg)]
    assert [g["kind"] for g in got] == ["draft", "official", "official", "official"]
    assert [g["official"] and g["official"]["state"] for g in got] == [
        None,
        "pending",
        "ok",
        "ok",
    ]
    assert [g["official"]["verify"] for g in got[2:]] == ["없음", "MATCH"]
    assert [g["forward"] and g["forward"]["state"] for g in got] == [
        None,
        "none",
        "none",
        "ok",
    ]


def _forward_line(env, tmp_path, cfg):
    page = _app(env, tmp_path, cfg).page(None)
    subs = re.findall(r'<div class="sub">([^<]*)</div>', page)
    return next(x for x in subs if x.startswith("이 주 전향 기록"))


@pytest.mark.parametrize("edit", ["drop_field", "change_hash"])
def test_forward_lock_not_strictly_readable_is_not_lock_evidence(
    env, tmp_path, monkeypatch, edit
):
    """검토 D4 — 확정 기록이 가리키는 앞선 잠금이 엄격 읽기 · 실행 때 잠금 해시를 통과하지 못하면 잠금 근거 아님."""
    cfg = _forward_cfg(env, f"d4_{edit}")
    FW.record(
        env["db"],
        cfg,
        lambda: datetime(2026, 11, 22, 12, tzinfo=CUR.KST),
        is_trading=trading,
    )
    lid1 = json.loads((cfg.root / "forward" / f"{SIGNAL}.json").read_text())["lock"]
    real = FL.code_hashes
    monkeypatch.setattr(
        FL,
        "code_hashes",
        lambda repo: {**real(repo), "app/candidate_scoring/evaluate.py": "e" * 64},
    )
    FL.prepare(cfg, NOW.replace(minute=9), reason="정정")
    want = "이 주 전향 기록: 11/22 12:00 확정 · 편입 시가(11/23 09:00) 전 → 전향"
    assert (
        _forward_line(env, tmp_path, cfg)
        == want + " · 앞 잠금(같은 식 · 같은 설정)으로 남긴 기록" + RT
    )
    p = cfg.root / "locks" / lid1 / "lock.json"
    o = json.loads(p.read_text())
    if edit == "drop_field":
        o.pop("code")
    else:
        k = sorted(o["code"])[0]
        o["code"][k] = "0" * 64
    p.write_text(json.dumps(o))
    assert (
        _forward_line(env, tmp_path, cfg)
        == want + " · 기록의 잠금 근거가 지금 잠금과 맞지 않음" + RT
    )


def test_page_computes_selection_once(env, tmp_path):
    """검토 D7 — 한 화면 요청에서 선별 카드 계산 한 번(① 줄 · 카드가 같은 판)."""
    cache = CARD.ScreenCache(env["ran"])
    calls = []

    def sel(ctx):
        calls.append(1)
        return cache(ctx)

    _app(env, tmp_path, env["ran"], selection=sel).page(None)
    assert len(calls) == 1


# ── r5 F17 · F18 ─────────────────────────────────────────


def test_record_refuses_new_body_when_lock_differs_from_its_run(env, tmp_path):
    """r5 F17 — 후보 · 확정 파일이 없는 주에 새로 기록할 때도 잠금은 같은 엄격 읽기(실행 때 잠금 해시) — 거부 ·
    아무 파일도 쓰지 않음 · 카드도 같은 사유로 오류 한 줄."""
    cfg = _forward_cfg(env, "f17_new")
    p = next((cfg.root / "locks").iterdir()) / "lock.json"
    p.write_bytes(p.read_bytes() + b"\n")
    with pytest.raises(CheckRequired, match="그 실행 때와 다름"):
        FW.record(
            env["db"],
            cfg,
            lambda: datetime(2026, 11, 22, 12, tzinfo=CUR.KST),
            is_trading=trading,
        )
    fw = cfg.root / "forward"
    assert not fw.exists() or not [
        x for x in fw.iterdir() if not x.name.startswith(".")
    ]
    t = _text(_app(env, tmp_path, cfg).page(None))
    assert "잠금 기록이 그 실행 때와 다름" in t and "이 주 전향 기록" not in t


def _slot_cfg(env, name, base):
    cfg = dataclasses.replace(env["ran"], root=env["tmp"] / name)
    if base == "explore":
        cfg.root.mkdir()
        shutil.copytree(env["locked"].root / "explore", cfg.root / "explore")
        shutil.copytree(
            env["locked"].root / "explore_weeks", cfg.root / "explore_weeks"
        )
        (cfg.root / "locks").mkdir()
    else:
        shutil.copytree(env["ran"].root, cfg.root)
        VF.verify(cfg, NOW.replace(minute=9))
    return cfg


@pytest.mark.parametrize(
    "slot,base,before,after",
    [
        (
            "locks",
            "explore",
            "연구 계산(가안",
            "실제 폴더가 아니거나 읽을 수 없음: locks",
        ),
        ("verify", "ran", "독립 검산 일치", "검산 기록을 읽지 못함"),
        ("forward", "ran", "이 주 전향 기록: 아직 없음", "이 주 전향 기록을 읽지 못함"),
    ],
)
def test_same_app_shows_slot_damage_after_cache(
    env, tmp_path, slot, base, before, after
):
    """r5 F18 — 같은 연구 서버에서 한 번 연 뒤 맨 위 자리가 파일 · 링크로 바뀌면 다시 열 때 손상 표시(이전 화면 재사용 안 함)."""
    cfg = _slot_cfg(env, f"f18_{slot}", base)
    app = _app(env, tmp_path, cfg)
    assert before in _text(app.page(None))
    p = cfg.root / slot
    if p.is_dir():
        shutil.rmtree(p)
    if slot == "forward":
        p.symlink_to(cfg.root / "nowhere")
    else:
        p.write_text("x")
    t = _text(app.page(None))
    assert after in t and before not in t


def test_error_card_is_not_cached(env, tmp_path, monkeypatch):
    """r5 반박 검토 — 계산 오류(일시적 오류 등)는 캐시에 남기지 않음: 같은 연구 서버 · 같은 상태에서도 다음 요청은 다시 계산."""
    app = _app(env, tmp_path, env["ran"])

    def boom(*a, **k):
        raise RuntimeError("일시적 오류")

    with monkeypatch.context() as m:
        m.setattr(CUR, "this_week", boom)
        assert "계산하지 못했습니다(RuntimeError: 일시적 오류)" in _text(app.page(None))
    t = _text(app.page(None))
    assert "계산하지 못했습니다" not in t and "지난 기간 결과: " in t


def test_record_and_card_refuse_lock_tamper_with_run_hash_dropped(env, tmp_path):
    """검토 D1 — 잠금을 바꾸고 실행 기록의 해시 칸을 지우면 새 전향 기록 · 카드 모두 멈춤(바뀐 식을 공식으로 쓰지 않음)."""
    cfg = _forward_cfg(env, "d1_record")
    lp = next((cfg.root / "locks").iterdir()) / "lock.json"
    o = json.loads(lp.read_text())
    o["chosen"] = (
        combo_id(0.25, 1) if o["chosen"] != combo_id(0.25, 1) else combo_id(0.75, 4)
    )
    lp.write_text(json.dumps(o))
    rj = _run_of(cfg) / "run.json"
    r = json.loads(rj.read_text())
    r.pop("lock_sha256")
    rj.write_text(json.dumps(r))
    with pytest.raises(CheckRequired, match="잠금 해시가 없음"):
        FW.record(
            env["db"],
            cfg,
            lambda: datetime(2026, 11, 22, 12, tzinfo=CUR.KST),
            is_trading=trading,
        )
    assert not (cfg.root / "forward" / f"{SIGNAL}.json").exists()
    t = _text(_app(env, tmp_path, cfg).page(None))
    assert "잠금 해시가 없음" in t and "이 주 전향 기록" not in t
