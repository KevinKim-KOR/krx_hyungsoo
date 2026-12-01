"""POC7-07 결과 한 장 — 그리기 상태 · 후보 · 달력 · 공식 결과 읽기 · 연구 서버 경로(라이브 DB 안 엶)."""

from __future__ import annotations

import dataclasses
import datetime as dt
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.candidate_rolling import page as PG
from app.candidate_rolling import page_html as PH
from app.candidate_rolling import window as WN
from app.candidate_rolling.protocol import COMBOS, DEFAULT
from app.weekly_decision import page_live as PL
from app.weekly_decision import server as SV

W25, W50, W75 = COMBOS
NOW = datetime(2026, 12, 1, 1, 0, tzinfo=timezone.utc)


def _detail(name, rank, ret, lag, month, up, base_rank):
    return {
        "name": name,
        "rank": rank,
        "ret": ret,
        "base_rank": base_rank,
        "lag": {"rank": lag, "n": 961, "date": "2026-10-30"},
        "score": {"items": {"month": month, "rank_up_4": up}, "total": None},
    }


def _views():
    names = {"A": "에이", "B": "비", "C": "씨", "D": "디", "E": "이"}
    det = {
        "A": _detail("에이", 1, 0.2, 200, 1.0, 0.1, 1),
        "B": _detail("비", 2, 0.19, 300, 0.9, 0.3, 2),
        "C": _detail("씨", 3, 0.18, 100, 0.8, 0.2, 3),
        "D": _detail("디", 4, 0.17, 700, 0.7, 0.9, 4),
        "E": _detail("이", 5, 0.16, 800, 0.6, 1.0, 5),
    }
    exp = {W25: ["A", "B", "D"], W50: ["D", "A", "E"], W75: ["E", "D", "A"]}
    out = {}
    for c in COMBOS:
        w = {0.25: 0.25, 0.5: 0.5, 0.75: 0.75}[{W25: 0.25, W50: 0.5, W75: 0.75}[c]]
        d = {
            k: {
                **v,
                "score": {
                    **v["score"],
                    "total": (1 - w) * v["score"]["items"]["month"]
                    + w * v["score"]["items"]["rank_up_4"],
                },
            }
            for k, v in det.items()
        }
        rng = {
            "status": "OK",
            "n_range": 30,
            "n_comp": 30,
            "base": ["A", "B", "C"],
            "exp": exp[c],
            "names": names,
            "details": d,
        }
        out[c] = {
            "state": "ok",
            "signal": "2026-11-27",
            "n_pop": 972,
            "n_positive": 264,
            "median_positive": 0.0119,
            "lags": {"4": {"date": "2026-10-30", "n": 961}},
            "ranges": {"high": rng, "small": dict(rng)},
        }
    return out


def test_candidates_three_methods_and_moves_against_chosen():
    got = PG.candidates(_views(), W75)
    g = got["ranges"]["high"]
    assert g["base"] == ["A", "B", "C"] and g["fixed"] == ["D", "A", "E"]
    assert g["chosen"] == ["E", "D", "A"]
    assert g["moves"][W25] == {"in": ["B"], "out": ["E"]}
    assert g["moves"][W50] == {"in": [], "out": []}
    assert [x["code"] for x in g["rows"]] == ["A", "B", "C", "D", "E"]
    assert g["rows"][0]["total"][W25] == pytest.approx(0.775)


def test_calendar_extends_with_trading_contract_only():
    def trading(d: str) -> bool:  # 평일 · 9/24 휴장(시험 달력)
        from datetime import date

        return date.fromisoformat(d).weekday() < 5 and d != "2026-09-24"

    cal = PG.calendar(["2026-09-17", "2026-09-18", "2026-09-21"], "2026-09-25", trading)
    assert cal[:3] == ["2026-09-17", "2026-09-18", "2026-09-21"]
    assert "2026-09-24" not in cal and "2026-09-26" not in cal and "2026-09-25" in cal
    assert cal[-1] > "2026-09-25"


def _sel(default=False, chosen=W50, ties=None):
    ms = WN.metas([f"2026-0{m}-{d:02d}" for m in (1, 2) for d in range(1, 29)])
    sl = [
        {
            "signal": ms[0]["signal"],
            "exit": "x",
            "exit_at": "x",
            "avail_at": None,
            "available": True,
            "state": "USED",
        }
    ]
    return {
        "signal": "2026-11-27",
        "slots": sl + [{**sl[0], "state": "AFTER_SEALED"}],
        "n_scheduled": 2,
        "n_used": 1,
        "means": {r: {c: 0.001 for c in COMBOS} for r in ("high", "small")},
        "score": {c: 0.001 for c in COMBOS},
        "ties": ties or [],
        "chosen": chosen,
        "default": default,
    }


def _data(**kw):
    d = {
        "now": NOW.isoformat(),
        "official": {"state": "none"},
        "week": {
            "expected": "2026-11-27",
            "w0": "2026-11-27",
            "price_end": "2026-11-27",
        },
        "gate": {"code": "OK", "ok": True, "text": ("확정할 수 있습니다", "")},
        "refresh": {"finished_at": "2026-11-29T07:31:04+00:00"},
        "selection": None,
        "last": None,
        "candidates": PG.candidates(_views(), DEFAULT),
        "names": {
            r: {"A": "에이", "B": "비", "C": "씨", "D": "디", "E": "이"}
            for r in ("high", "small")
        },
        "forward": {
            "deadline": "2026-11-30T09:00:00+09:00",
            "entry": "2026-11-30",
            "record": {
                "state": "ok",
                "kind": "prospective",
                "confirmed_at": "2026-11-29T12:56:42+00:00",
            },
            "same": True,
        },
    }
    d.update(kw)
    return d


def test_render_before_official_run_says_so_and_not_short():
    page = PH.render(_data())
    assert "공식 실행 전" in page and "자료 부족" not in page
    assert "고정 50:50와 비교" in page and "공식 실행 결과가 있어야 고릅니다" in page
    # 전향 기록 구분 = forward.py 의 prospective(POC7-05 기록 계약)
    assert "11/29 21:56 확정(전향)" in page and "확정 마감 11/30 09:00" in page


def test_render_retrospective_record_label():
    d = _data()
    d["forward"]["record"]["kind"] = "retrospective"
    assert "확정(회고)" in PH.render(d)


def test_render_short_window_shows_default_and_last_computable():
    last = {**_sel(chosen=W75), "signal": "2026-12-04", "n_used": 42}
    page = PH.render(_data(selection=_sel(default=True, chosen=DEFAULT), last=last))
    assert "자료 부족 — 고정 50:50 을 씁니다" in page
    assert (
        "가장 최근 기준 주: 12/4" in page
        and "그 주에 고른 숫자 75%(42주로 계산)" in page
    )
    assert "앞으로의 기준 주도 계속 자료 부족" in page
    assert '<tr class="chosen">' not in page  # 기본값이면 표의 고른 줄 강조 없음


def test_render_chosen_weight_and_tie_note():
    page = PH.render(_data(selection=_sel(chosen=W25, ties=[W50, W25][::-1])))
    assert "순위 개선 비중 25%" in page and "← 고름" in page
    assert "50% → 25% → 75% 순서" in page


def test_render_gate_blocked_hides_candidates_with_reason():
    gate = PG.gate_view(
        {
            "code": "BUNDLE_RUNNING",
            "ok": False,
            "text": "최신 자료 갱신이 진행 중입니다",
            "next": "누를 수 있습니다.",
        }
    )
    page = PH.render(_data(candidates=None, gate=gate))
    assert "최신 자료 갱신이 진행 중입니다" in page and "에이" not in page
    assert (
        "그 작업이 끝난 뒤 이 화면을 다시 여세요" in page
        and "누를 수 있습니다" not in page
    )


def test_gate_view_keeps_judge_text_and_developer_hint():
    from app.candidate_scoring import gate as GT

    # 판정이 바꾼 글(주 일정 확인 실패)은 그대로 · 이 화면에 없는 버튼 안내는 하지 않음(반박 검토 2)
    gap = {
        "code": "WEEK_NOT_READY",
        "ok": False,
        "text": "이번 주 자료의 주 일정을 확인하지 못했습니다",
        "next": "개발자에게 알려 주세요",
    }
    got = PG.gate_view(gap)
    assert got["text"] == gap["text"] and got["next"] == "개발자에게 알려 주세요"
    plain = PG.gate_view(
        {
            "code": "MARKET_NOT_DONE",
            "ok": False,
            **dict(zip(("text", "next"), GT.TEXTS["MARKET_NOT_DONE"])),
        }
    )
    assert "「주간 ETF 점검」" in plain["next"] and "확정하세요" not in plain["next"]
    assert (
        PG.gate_view({"code": "OK", "ok": True, "text": "", "next": ""})["ok"] is True
    )


def test_forward_same_when_a_range_is_few(monkeypatch):
    rec = {
        "state": "ok",
        "kind": "prospective",
        "confirmed_at": "2026-11-29T12:56:42+00:00",
        "ranges": {
            "high": {"base": ["A", "B", "C"], "exp": ["D", "A", "E"]},
            "small": {"base": [], "exp": []},
        },
    }
    monkeypatch.setattr(PG.FW, "forward_view", lambda cfg, t: rec)
    cand = PG.candidates(_views(), DEFAULT)
    cand["ranges"]["small"] = {"n_range": 2, "n_comp": 2, "status": "FEW"}
    got = PG.forward_line("2026-11-27", cand, lambda d: True)
    assert got["same"] is True


def test_render_failed_official_is_not_shown_as_before_run():
    d = _data(
        official={
            "state": "error",
            "why": "CheckRequired: 이 잠금의 실행이 OK 가 아님(x: FAILED)",
        }
    )
    page = PH.render(d)
    assert "공식 실행 기록을 읽지 못했습니다" in page and "공식 실행 전이라" not in page
    assert "— 공식 실행 기록을 읽지 못함" in page


def test_render_default_wording_and_verify_caveat():
    off = {
        "state": "ok",
        "run": "r",
        "verify": None,
        "report": {
            "judge": {
                r: {"label": "회고 설명", "code": "RETRO"} for r in ("high", "small")
            }
        },
    }
    sel = {**_sel(default=True, chosen=DEFAULT), "n_used": 41}
    page = PH.head(_data(official=off, selection=sel)) + PH.one(
        _data(official=off, selection=sel)
    )
    assert (
        "쓸 수 있는 주 <b>41주</b> — 기준 42주 미만" in page
        and "41주</b>로 계산했습니다" not in page
    )
    assert "독립 검산 전" in page
    bad = {**off, "verify": {"id": "v", "status": "MISMATCH"}}
    assert "이 숫자를 쓰지 마세요" in PH.head(
        _data(official=bad, selection=_sel(chosen=W25))
    )
    good = {**off, "verify": {"id": "v", "status": "MATCH"}}
    assert "독립 검산" not in PH.head(_data(official=good, selection=_sel(chosen=W25)))
    # 이번 주 숫자를 계산하지 못해도(선택 없음) 판정 줄에 경고(r1 재검토)
    for st in ("MISMATCH", "CHANGED", "OLD"):
        h = PH.head(_data(official={**off, "verify": {"id": "v", "status": st}}))
        assert "이 숫자를 쓰지 마세요</b> — 아래 지난 기간 판정에도" in h, st


def test_official_reads_flow_folder_and_none(tmp_path):
    from app.candidate_rolling.protocol import Config

    cfg = Config(root=tmp_path / "none")
    assert PG.official(cfg)["state"] == "none"
    (tmp_path / "bad" / "locks" / "x").mkdir(parents=True)
    got = PG.official(Config(root=tmp_path / "bad"))
    assert got["state"] == "error" and "기록이 아닌 이름" in got["why"]


def test_official_from_real_flow(tmp_path_factory):
    from tests.test_poc7_07_rolling import _at, make_cfg
    from app.candidate_rolling import flow as FL
    from app.candidate_rolling import verify as VF

    tmp = tmp_path_factory.mktemp("p707page").resolve()
    cfg = make_cfg(tmp, tmp / "out")
    cfg = dataclasses.replace(cfg, expected=FL.count(cfg, _at(0))["counts"])
    FL.lock(cfg, _at(1))
    assert PG.official(cfg)["state"] == "none"
    FL.run(cfg, _at(2))
    got = PG.official(cfg)
    assert got["state"] == "ok" and got["verify"] is None
    VF.verify(cfg, _at(3))
    got = PG.official(cfg)
    assert got["verify"]["status"] == "MATCH"
    page = PH.render(_data(official={k: v for k, v in got.items() if k != "deltas"}))
    assert "독립 검산 일치" in page and "다시 고르기 − 고정 50:50" in page
    # 공식 결과 줄에 판정 두 범위
    for r in ("high", "small"):
        assert got["report"]["judge"][r]["label"] in page
    # r1 F3 — 검산 뒤 결과 파일이 바뀐 판(해시가 서로 맞게 바꿈)에는 앞 검산의 '일치' 를 붙이지 않음
    from tests.test_poc7_07_rolling import _rewrite

    _rewrite(cfg, "report.md", lambda raw: raw + "덧붙임\n".encode())
    got = PG.official(cfg)
    assert got["verify"]["status"] == "CHANGED"
    off = {k: v for k, v in got.items() if k != "deltas"}
    page = PH.render(_data(official=off, selection=_sel(chosen=W25)))
    assert "독립 검산 일치" not in page
    assert (
        page.count("검산 뒤 결과 파일이 바뀜 — 다시 검산하기 전에는") >= 2
    )  # 머리 · ③


def test_provider_error_page_on_failure(tmp_path):
    from app.candidate_rolling.protocol import Config

    pr = PG.Provider(Config(root=tmp_path / "r"), tmp_path / "missing.sqlite")
    html = pr(NOW)
    assert "이 화면을 만들지 못했습니다" in html


def _app(tmp_path, rolling=None):
    return SV.App(
        db=tmp_path / "m.sqlite",
        decision_db=tmp_path / "d.sqlite",
        root=tmp_path,
        end=None,
        filters={},
        sources=lambda: (None, None),
        rolling=rolling,
    )


def test_server_rolling_page_and_absent_provider(tmp_path):
    seen = []
    app = _app(tmp_path, rolling=lambda now: seen.append(now) or "<p>한 장</p>")
    assert app.rolling_page() == "<p>한 장</p>" and len(seen) == 1
    assert _app(tmp_path).rolling_page() is None


def test_live_page_link_only_when_provider(monkeypatch):
    monkeypatch.setattr(
        PL, "screen_parts", lambda rv: {"sub": "s", "one": "", "weeks": ""}
    )
    monkeypatch.setattr(PL, "ask_html", lambda rv, live: "")
    monkeypatch.setattr(PL, "_form", lambda rv, live: "")
    monkeypatch.setattr(PL, "_past", lambda reviews: "")
    rv = {"ticker": "T", "end": "2026-11-27", "name": "N"}
    on = PL.render_live(rv, build_id="b", candidates=[], reviews=[], rolling=True)
    off = PL.render_live(rv, build_id="b", candidates=[], reviews=[])
    static = PL.render_live(rv, build_id=None, candidates=[], reviews=[], rolling=True)
    assert 'href="/rolling"' in on
    assert 'href="/rolling"' not in off and 'href="/rolling"' not in static


def test_server_route_404_without_provider(tmp_path):
    import http.client
    import threading

    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    app = _app(tmp_path)
    httpd = SV.serve(app, port)
    th = threading.Thread(target=httpd.serve_forever, daemon=True)
    th.start()
    try:
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request("GET", "/rolling", headers={"Host": f"127.0.0.1:{port}"})
        assert c.getresponse().status == 404
        app.rolling = lambda now: "<p>ok</p>"
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request("GET", "/rolling", headers={"Host": f"127.0.0.1:{port}"})
        r = c.getresponse()
        assert r.status == 200 and b"<p>ok</p>" in r.read()
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_sel_helper_shape_is_window_choose_shape():
    ms = WN.metas([f"2024-01-{d:02d}" for d in range(1, 32)] + ["2024-02-01"])
    got = WN.choose(ms[-1]["signal"], ms, {}, 4, 2)
    assert set(_sel()) == set(got) - {"close_at"}
    assert Path  # 형식 확인용


def test_lead_says_reference_only_when_no_range_is_candidate():
    off = {
        "state": "ok",
        "run": "r",
        "verify": {"id": "v", "status": "MATCH"},
        "report": {
            "judge": {
                r: {"label": "추가 효용 미관측", "code": "NOT_OBSERVED"}
                for r in ("high", "small")
            }
        },
    }
    page = PH.head(_data(official=off, selection=_sel(chosen=W25)))
    assert "순위 개선 비중 25% — 참고용" in page
    off["report"]["judge"]["small"] = {"label": "연구 후보", "code": "CANDIDATE"}
    assert "참고용" not in PH.head(_data(official=off, selection=_sel(chosen=W25)))
    assert PH._turn(-0.003) == "+0.00개" and PH._turn(0.399) == "+0.40개"


# ── 검증자 r3 F7(2026-12-01) — JSON 은 읽히지만 칸이 빠진 공식 기록 ─────────


def _drop_summary(rep):
    del rep["summary"]


def _bad_code(rep):
    rep["judge"]["high"]["code"] = "?"


def _str_delta(rep):
    rep["summary"]["small"]["roll_fixed"]["alt"]["delta"] = "x"


def _no_bootstrap_hi(rep):
    del rep["summary"]["high"]["w0.5_base_pairset"]["base"]["bootstrap"]["hi"]


def _str_bootstrap(rep):
    rep["summary"]["high"]["roll_base"]["base"]["bootstrap"]["lo"] = "x"


def _short_chosen(rep):
    rep["selection"]["chosen"].pop(W75)


def _used_without_d(d):
    w = next(v for v in d["weeks"].values() if v["state"] == "USED")
    del w["d"]


def _calendar_numbers(d):
    d["calendar"] = [1, 2]


@pytest.mark.parametrize(
    "name, edit",
    [
        ("report.json", _drop_summary),
        ("report.json", _bad_code),
        ("report.json", _str_delta),
        ("report.json", _no_bootstrap_hi),
        ("report.json", _str_bootstrap),
        ("report.json", _short_chosen),
        ("deltas.json", _used_without_d),
        ("deltas.json", _calendar_numbers),
    ],
    ids=["summary", "code", "delta", "bootstrap", "lo", "chosen", "used_d", "calendar"],
)
def test_missing_fields_shown_as_unreadable_record_not_500(page_flow, name, edit):
    import shutil

    from tests.test_poc7_07_rolling import _json_edit, _rewrite

    root = page_flow["tmp"] / f"f7_{name.split('.')[0]}_{edit.__name__}"
    shutil.copytree(page_flow["cfg"].root, root)
    cfg = dataclasses.replace(page_flow["cfg"], root=root)
    _rewrite(cfg, name, _json_edit(edit))  # 실행 기록 해시까지 맞춘 판
    off = PG.official(cfg)
    assert off["state"] == "error" and f"{name} 칸이" in off["why"], off.get("why")
    page = PH.render(_data(official=off))
    assert "공식 실행 기록을 읽지 못했습니다" in page and "이번 주에 볼 ETF" in page


def test_render_failure_on_report_side_keeps_this_week(monkeypatch, tmp_path):
    """공식 결과 쪽 그리기 실패 = 그 부분만 '읽지 못함' · 이번 주 후보는 고정 50:50 기준으로 그대로(r4 F9)."""
    from app.candidate_rolling.protocol import Config

    bad = _data(
        official={"state": "ok", "verify": None, "report": {"judge": {}}},
        selection=_sel(chosen=W25),
        candidates=PG.candidates(_views(), W25),
    )
    with pytest.raises(KeyError):
        PH.render(bad)  # 엄격 검사를 피한 판이라도
    html, used = PG.render_page(bad)
    assert (
        used["official"]["state"] == "error" and "KeyError" in used["official"]["why"]
    )
    assert "공식 실행 기록을 읽지 못했습니다" in html and "이번 주에 볼 ETF" in html
    assert "이 화면을 만들지 못했습니다" not in html and used["selection"] is None
    for g in used["candidates"][
        "ranges"
    ].values():  # latest 가 공식 결과 없이 만드는 값과 같게
        if g["status"] == "OK":
            assert g["chosen"] == g["by"][DEFAULT]
            assert g["moves"][DEFAULT] == {"in": [], "out": []}
    pr = PG.Provider(Config(root=tmp_path / "r"), tmp_path / "x.sqlite")
    monkeypatch.setattr(PG, "latest", lambda *a, **k: bad)
    assert "공식 실행 기록을 읽지 못했습니다" in pr(NOW)
    worse = {**bad, "candidates": {"ranges": None}}  # 공식 결과와 상관없는 곳이 깨짐
    monkeypatch.setattr(PG, "latest", lambda *a, **k: worse)
    html = pr(NOW)  # 낮춰도 못 그림 = 사유 화면(500 아님)
    assert "이 화면을 만들지 못했습니다" in html and "AttributeError" in html


@pytest.fixture(scope="module")
def page_flow(tmp_path_factory):
    from tests.test_poc7_07_rolling import _at, make_cfg
    from app.candidate_rolling import flow as FL
    from app.candidate_rolling import verify as VF

    tmp = tmp_path_factory.mktemp("p707f7").resolve()
    cfg = make_cfg(tmp, tmp / "out")
    cfg = dataclasses.replace(cfg, expected=FL.count(cfg, _at(0))["counts"])
    FL.lock(cfg, _at(1))
    FL.run(cfg, _at(2))
    VF.verify(cfg, _at(3))
    assert PG.official(cfg)["state"] == "ok"
    return {"cfg": cfg, "tmp": tmp}


# ── 검증자 r4 F9(2026-12-01) — 칸이 '있어야' 함 · 검사 자체가 예외로 끝나지 않음 ─────────


def _del(path: str):
    def go(obj):
        *head, last = path.split("/")
        for k in head:
            obj = obj[k]
        del obj[last]

    go.__name__ = "del_" + path.split("/")[-1]
    return go


def _set(path: str, v):
    def go(obj):
        *head, last = path.split("/")
        for k in head:
            obj = obj[k]
        obj[last] = v

    go.__name__ = "set_" + path.split("/")[-1]
    return go


def _used_d_list(d):
    next(v for v in d["weeks"].values() if v["state"] == "USED")["d"] = []


def _d_int_huge(d):
    next(v for v in d["weeks"].values() if v["state"] == "USED")["d"]["high"][W50] = (
        10**400
    )


def _calendar_dup(d):
    d["calendar"] = [d["calendar"][0]] + d["calendar"]


def _calendar_bad_date(d):
    d["calendar"][0] = "2021-02-30"


def _week_key_bad(d):
    k = next(iter(d["weeks"]))
    d["weeks"]["2021-13-01"] = d["weeks"].pop(k)


@pytest.mark.parametrize(
    "name, edit, cell",
    [
        (
            "report.json",
            _del("summary/high/roll_base/base/delta"),
            "summary.high.roll_base.base",
        ),
        (
            "report.json",
            _del("summary/high/roll_base/base/turn_more"),
            "summary.high.roll_base.base",
        ),
        (
            "report.json",
            _del("summary/small/w0.5_base_pairset/alt/top_excluded"),
            "summary.small.w0.5_base_pairset.alt",
        ),
        (
            "report.json",
            _set("summary/high/roll_base", []),
            "summary.high.roll_base.base",
        ),
        ("report.json", _set("judge", []), "report: judge"),
        (
            "report.json",
            _set("summary/high/roll_fixed/base/subs", []),
            "summary.high.roll_fixed.base",
        ),
        ("deltas.json", _used_d_list, "deltas.weeks."),
        ("deltas.json", _d_int_huge, "deltas.weeks."),
        ("deltas.json", _calendar_dup, "deltas: calendar"),
        ("deltas.json", _calendar_bad_date, "deltas: calendar"),
        ("deltas.json", _week_key_bad, "deltas.weeks.2021-13-01"),
    ],
    ids=[
        "delta",
        "turn_more",
        "top_excluded",
        "summary_list",
        "judge_list",
        "subs_list",
        "d_list",
        "d_int_huge",
        "cal_dup",
        "cal_date",
        "week_key",
    ],
)
def test_missing_or_misshaped_field_keeps_this_week(page_flow, name, edit, cell):
    import shutil

    from tests.test_poc7_07_rolling import _json_edit, _rewrite

    root = page_flow["tmp"] / f"f9_{name.split('.')[0]}_{edit.__name__}_{id(edit)}"
    shutil.copytree(page_flow["cfg"].root, root)
    cfg = dataclasses.replace(page_flow["cfg"], root=root)
    _rewrite(cfg, name, _json_edit(edit))  # 실행 기록 해시까지 맞춘 판
    off = PG.official(cfg)  # 예외로 끝나지 않음 · 빠진 칸 이름을 사유에
    assert off["state"] == "error" and f"{name} 칸이" in off["why"], off.get("why")
    assert cell in off["why"], off["why"]
    html, used = PG.render_page(_data(official=off))
    assert used["official"] is off  # 낮출 필요 없음(이미 '읽지 못함')
    assert "공식 실행 기록을 읽지 못했습니다" in html and "이번 주에 볼 ETF" in html


def test_shape_check_that_raises_is_unreadable_not_crash(page_flow, monkeypatch):
    def boom(rep):
        raise RuntimeError("검사 결함")

    monkeypatch.setattr(PG, "report_shape", boom)
    off = PG.official(page_flow["cfg"])
    assert off["state"] == "error" and "모양 검사 중 RuntimeError" in off["why"]


def test_cli_page_with_report_render_failure_writes_lowered_page_and_two(
    monkeypatch, tmp_path, capsys
):
    import json

    from scripts import run_candidate_rolling as CLI

    bad = _data(
        official={
            "state": "ok",
            "verify": {"id": "v", "status": "MATCH"},
            "report": {"judge": {}},
        },
        selection=_sel(chosen=W25),
    )
    monkeypatch.setattr(PG, "latest", lambda *a, **k: bad)
    out = tmp_path / "page.html"
    assert CLI.main(["page", "--out", str(out)]) == 2
    got = json.loads(
        capsys.readouterr().out.strip().splitlines()[-1].removeprefix("RESULT ")
    )
    assert got["official"] == "error"
    html = out.read_text(encoding="utf-8")
    assert "공식 실행 기록을 읽지 못했습니다" in html and "이번 주에 볼 ETF" in html


# ── r6 제출 전 반박 검토(2026-12-01) — 검사를 지난 극단 값 · 깊은 중첩 · 그 밖의 예외도 화면 안 '읽지 못함' ─────────


def _sealed_args(page_flow):
    off = PG.official(page_flow["cfg"])
    assert off["state"] == "ok"
    used = [k for k, v in off["deltas"]["weeks"].items() if v["state"] == "USED"]
    return off, used[-1], (lambda d: dt.date.fromisoformat(d).weekday() < 5)


def test_sealed_week_ok_then_extreme_values_lower_official(page_flow):
    import copy

    off, t, trading = _sealed_args(page_flow)
    low, got = PG.sealed_week(off, t, trading, page_flow["cfg"])
    assert low is off and got["selection"] is not None
    bad = copy.deepcopy(off)
    for v in bad["deltas"][
        "weeks"
    ].values():  # 유한 소수라 검사는 지나지만 평균이 넘침(inf → 동률 없음)
        if v["state"] == "USED":
            for r in v["d"]:
                v["d"][r] = {c: 1e308 for c in v["d"][r]}
    assert PG.deltas_shape(bad["deltas"]) == []
    low, got = PG.sealed_week(bad, t, trading, page_flow["cfg"])
    assert low["state"] == "error" and "이번 주 숫자를 계산하지 못함" in low["why"]
    assert got == {"selection": None, "sealed_end": None, "last": None}
    page = PH.render(_data(official=low, **got))
    assert "공식 실행 기록을 읽지 못했습니다" in page and "이번 주에 볼 ETF" in page


def test_official_turns_any_reading_error_into_unreadable(page_flow, monkeypatch):
    def boom(fs, lid):
        raise RecursionError("깊은 중첩")

    monkeypatch.setattr(PG.RR, "snapshot", boom)
    off = PG.official(page_flow["cfg"])
    assert off["state"] == "error" and "RecursionError" in off["why"]


def test_deep_nesting_is_check_required():
    from app.candidate_rolling import records as RR
    from app.candidate_rolling.protocol import CheckRequired

    with pytest.raises(CheckRequired, match="해석할 수 없음"):
        RR.strict_loads(b"[" * 1200 + b"]" * 1200 + b"\n", "x.json")


def test_latest_lowers_official_when_this_week_cannot_be_computed(
    page_flow, monkeypatch, tmp_path
):
    """latest 연결 — 검사를 지난 극단 Δ 로 이번 주 계산이 실패하면 공식 결과만 '읽지 못함'(시세 쪽만 흉내)."""
    import shutil

    from tests.test_poc7_07_rolling import _json_edit, _rewrite

    root = page_flow["tmp"] / "latest_low"
    shutil.copytree(page_flow["cfg"].root, root)
    cfg = dataclasses.replace(page_flow["cfg"], root=root)

    def huge(d):
        for v in d["weeks"].values():
            if v["state"] == "USED":
                for r in v["d"]:
                    v["d"][r] = {c: 1e308 for c in v["d"][r]}

    _rewrite(cfg, "deltas.json", _json_edit(huge))
    off = PG.official(cfg)
    assert off["state"] == "ok"
    t = [k for k, v in off["deltas"]["weeks"].items() if v["state"] == "USED"][-1]

    class Ctx:
        market = None
        fingerprint = "fp"
        is_trading = staticmethod(lambda d: dt.date.fromisoformat(d).weekday() < 5)

    week = {"expected": t, "w0": t, "price_end": t, "state": "ready", "why": None}
    monkeypatch.setattr(PG.CUR, "context", lambda db, x, it: Ctx)
    monkeypatch.setattr(PG.CUR, "gate_rows", lambda ctx: [])
    monkeypatch.setattr(PG.GT, "week_of_market", lambda m, now, it: week)
    gate = {"ok": False, "code": "STALE", "text": "자료 준비 전", "next": "갱신"}
    monkeypatch.setattr(PG.GT, "judge", lambda rows, w, now: gate)
    monkeypatch.setattr(PG, "forward_line", lambda t, c, it: None)
    data = PG.latest(cfg, tmp_path / "x.sqlite", NOW)
    assert data["official"]["state"] == "error"
    assert "이번 주 숫자를 계산하지 못함" in data["official"]["why"]
    assert data["selection"] is None and data["last"] is None
    assert "공식 실행 기록을 읽지 못했습니다" in PH.render(data)
