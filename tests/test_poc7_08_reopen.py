"""POC7-08 8770 종료(serve) · 저장한 판단 정적 내보내기(reopen) — PLAN V1 §3-4 · 판정 M12 · M13 · §3.

가상 저장 기록만 쓴다(임시 폴더 · 실제 저장 기록 · 라이브 DB 를 열지 않음).
"""

from __future__ import annotations

import hashlib
import html
import importlib.util
import json
import socket
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.weekly_decision import export_saved as EX
from app.weekly_decision import page_saved as PS
from app.weekly_decision import store as ST
from tests._poc7_04_support import _snap

REPO = Path(__file__).resolve().parents[1]
KST = timezone(timedelta(hours=9))
NOW = datetime(2027, 1, 5, 10, 0, tzinfo=KST)
DEC = {
    "verdict": "continue",
    "reason": "가상 이유 <b>굵게</b> & 기호",
    "next_check": "가상 다음 확인",
    "used": ["rank_flow", "ai_answer"],
    "ais": [
        {"name": "GPT", "answer": '가상 답 G\n둘째 줄 <a href="/x">링크 글</a>'},
        {"name": "Claude", "answer": "가상 답 C", "helpful": True},
    ],
    "ai_excerpt": "가상 대목",
}


def _script():
    spec = importlib.util.spec_from_file_location(
        "run_weekly_decision_p708", REPO / "scripts" / "run_weekly_decision.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _save(root, at, ticker="AAA001", dec=DEC, screen=None):
    snap = _snap(ticker)
    if screen:
        snap["screen"] = {**snap["screen"], **screen}
    clean = ST.clean_decision(dec)
    # 질문 출처는 서버가 저장 때 판정해 단다(store._checked 가 요구) — 가상 사례는 '이 화면의 복사문'
    clean["ais"] = [{**x, "asked": {"state": "this_screen"}} for x in clean["ais"]]
    return ST.save(root, at, snap, clean)["review_id"]


def _tree(root):
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def _result(out: str) -> dict:
    last = out.strip().splitlines()[-1]
    assert last.startswith("RESULT ")
    return json.loads(last.removeprefix("RESULT "))


# ── serve 종료(M12) ─────────────────────────────────────────


@pytest.mark.parametrize(
    "argv", [["serve"], ["serve", "--no-open"], ["serve", "--port", "8771"]]
)
def test_serve_is_retired_before_opening_a_port(argv, monkeypatch, capsys):
    mod = _script()

    def no_port(*a, **k):
        raise AssertionError("포트를 열면 안 됨")

    monkeypatch.setattr(socket.socket, "bind", no_port)
    monkeypatch.setattr(mod.H, "load_context", no_port)  # 문맥(약 15초)도 만들지 않음
    assert mod.main(argv) == 2
    out = capsys.readouterr().out
    assert "8770 연구 화면은 끝났습니다(POC7-08)" in out
    assert "3000 「주간 ETF 점검」" in out and "reopen" in out
    assert _result(out) == {"status": "RETIRED"}


def test_script_has_no_server_start_path():
    src = (REPO / "scripts" / "run_weekly_decision.py").read_text(encoding="utf-8")
    for gone in ("SV.serve", "serve_forever", "webbrowser", "SV.App("):
        assert gone not in src


# ── reopen 내보내기(M13 · 판정 §3) ─────────────────────────────


def test_export_pages_index_relative_links_and_text(tmp_path):
    a = _save(tmp_path, NOW)
    b = _save(tmp_path, NOW + timedelta(minutes=5), "BBB002", {"verdict": "hold"})
    before = _tree(tmp_path / "reviews")
    got = EX.export(tmp_path, NOW + timedelta(hours=1))
    assert got["status"] == "OK" and got["count"] == 2
    assert (got["broken"], got["blocked"]) == (0, 0)
    out = Path(got["dir"])
    assert out.parent == tmp_path / "exports"
    assert sorted(p.name for p in out.iterdir()) == sorted(
        [EX.INDEX, f"{a}.html", f"{b}.html"]
    )
    assert _tree(tmp_path / "reviews") == before  # 원본 그대로
    index = (out / EX.INDEX).read_text(encoding="utf-8")
    assert f'href="{b}.html"' in index and f'href="{a}.html"' in index
    assert index.index(b) < index.index(a)  # 최근 저장 먼저
    assert "검토 화면으로" not in index
    page = (out / f"{a}.html").read_text(encoding="utf-8")
    assert 'href="index.html">저장 목록' in page and "지금 검토 화면" not in page
    for h in (index, page):
        assert not EX.needs_server(h)
        assert "http://" not in h and "https://" not in h
    # 기록 당시 내용을 글자로(이스케이프 · 다시 그리지 않음)
    text = html.unescape(page)
    for want in (
        "검토 계속",
        "가상 이유 <b>굵게</b> & 기호",
        "가상 다음 확인",
        "순위 흐름 · AI 답",
        '가상 답 G\n둘째 줄 <a href="/x">링크 글</a>',
        "가상 답 C",
        "가상 대목",
        "1/5 10:00 저장",
    ):
        assert want in text
    assert "&lt;b&gt;굵게" in page  # 답 · 이유 속 태그는 글자(링크가 되지 않음)


def test_each_export_is_new_folder_no_overwrite(tmp_path):
    _save(tmp_path, NOW)
    one = EX.export(tmp_path, NOW)["dir"]
    two = EX.export(tmp_path, NOW)["dir"]
    assert one != two and Path(one).is_dir() and Path(two).is_dir()


def test_broken_original_is_listed_and_check(tmp_path):
    a = _save(tmp_path, NOW)
    (tmp_path / "reviews" / "20270105T000000Z_cccccccc.json").write_text(
        "{", encoding="utf-8"
    )
    got = EX.export(tmp_path, NOW)
    assert got["status"] == "CHECK" and got["count"] == 1 and got["broken"] == 1
    index = Path(got["index"]).read_text(encoding="utf-8")
    assert "읽지 못한 기록 1건" in index and "20270105T000000Z_cccccccc.json" in index
    assert f'href="{a}.html"' in index


def test_fragment_needing_server_is_not_written(tmp_path):
    ok = _save(tmp_path, NOW)
    bad = _save(
        tmp_path,
        NOW + timedelta(minutes=1),
        "CCC003",
        screen={"one": '<a href="/?ticker=CCC003">x</a>'},
    )
    got = EX.export(tmp_path, NOW)
    assert got["status"] == "CHECK" and got["blocked"] == 1 and got["count"] == 1
    out = Path(got["dir"])
    assert not (out / f"{bad}.html").exists() and (out / f"{ok}.html").exists()
    index = (out / EX.INDEX).read_text(encoding="utf-8")
    assert f"{bad}(서버 필요)" in index and not EX.needs_server(index)


@pytest.mark.parametrize(
    "frag,needs",
    [
        ('<a href="/reviews">', True),
        ("<a href='https://x.example'>", True),
        ('<img src="//cdn.example/x.png">', True),
        ('<form action="/api">', True),
        ('<a href="index.html">', False),
        ('<a href="20270105T010000Z_aaaaaaaa.html">', False),
        ("글 속 href=&quot;/x&quot;", False),
        ("<a href=/reviews>", True),  # 따옴표 없는 실제 속성
        ("<A HREF = 'HTTPS://x'>", True),
        ("<img srcset='//cdn/x.png 2x'>", True),
        (
            "<pre>\n답 src=https://x.example/a.png · href=/x</pre>",
            False,
        ),  # 글 속 글자(속성 아님)
        ("<!-- <a href=/x> -->", False),
    ],
)
def test_needs_server_rule(frag, needs):
    assert EX.needs_server(frag) is needs


def test_only_one_and_not_found(tmp_path):
    a = _save(tmp_path, NOW)
    _save(tmp_path, NOW + timedelta(minutes=1), "BBB002")
    got = EX.export(tmp_path, NOW, only=a)
    assert got["count"] == 1
    assert sorted(p.name for p in Path(got["dir"]).iterdir()) == sorted(
        [EX.INDEX, f"{a}.html"]
    )
    miss = EX.export(tmp_path, NOW, only="20270101T000000Z_00000000")
    assert miss["status"] == "NOT_FOUND" and miss["dir"] is None
    assert (
        len(list((tmp_path / "exports").iterdir())) == 1
    )  # 없는 판단은 폴더도 안 만듦


def test_text_with_link_like_words_is_exported(tmp_path):
    dec = {**DEC, "reason": "이유 속 src=https://x.example/a.png 와 href=/x 글자"}
    rid = _save(tmp_path, NOW, dec=dec)
    got = EX.export(tmp_path, NOW)
    assert got["status"] == "OK" and got["blocked"] == 0
    page = (Path(got["dir"]) / f"{rid}.html").read_text(encoding="utf-8")
    assert "이유 속 src=https://x.example/a.png 와 href=/x 글자" in html.unescape(page)


def test_only_broken_original_is_unreadable_not_missing(tmp_path, monkeypatch, capsys):
    _save(tmp_path, NOW)
    bad = "20270105T000000Z_cccccccc"
    (tmp_path / "reviews" / f"{bad}.json").write_text("{", encoding="utf-8")
    (tmp_path / "reviews" / "20270105T000001Z_dddddddd.json").write_text(
        "{", encoding="utf-8"
    )
    got = EX.export(tmp_path, NOW, only=bad)
    assert got["status"] == "CHECK" and got["count"] == 0 and got["broken"] == 1
    index = Path(got["index"]).read_text(encoding="utf-8")
    assert "읽지 못한 기록 1건" in index and f"{bad}.json" in index
    assert "dddddddd" not in index  # 고르지 않은 손상은 싣지 않음
    mod = _script()
    monkeypatch.setattr(mod, "ROOT", tmp_path)
    assert mod.main(["reopen", "--id", bad]) == 2
    out = capsys.readouterr().out
    assert "그 판단 기록이 없습니다" not in out and "읽지 못한 기록 1건" in out
    assert _result(out)["status"] == "CHECK"


def test_script_reopen_result_and_exit(tmp_path, monkeypatch, capsys):
    mod = _script()
    _save(tmp_path, NOW)
    monkeypatch.setattr(mod, "ROOT", tmp_path)
    assert mod.main(["reopen"]) == 0
    res = _result(capsys.readouterr().out)
    assert res["status"] == "OK" and res["count"] == 1
    assert Path(res["index"]).is_file()
    (tmp_path / "reviews" / "20270105T000000Z_cccccccc.json").write_text(
        "{", encoding="utf-8"
    )
    assert mod.main(["reopen"]) == 2
    assert _result(capsys.readouterr().out)["status"] == "CHECK"


def test_script_reopen_without_folder_creates_nothing(tmp_path, monkeypatch, capsys):
    mod = _script()
    root = tmp_path / "nothing"
    monkeypatch.setattr(mod, "ROOT", root)
    assert mod.main(["reopen"]) == 2
    assert _result(capsys.readouterr().out)["status"] == "NOT_FOUND"
    assert not root.exists()


def test_server_rendering_keeps_server_links(tmp_path):
    rid = _save(tmp_path, NOW)
    page = PS.render_saved(ST.load(tmp_path, rid))
    assert 'href="/reviews">저장 목록' in page and "지금 검토 화면" in page
    lst = PS.render_list(ST.list_reviews(tmp_path))
    assert f'href="/reviews/{rid}"' in lst and "검토 화면으로" in lst
