"""POC8-03 — 합성 응답만 · 네트워크 차단 · 봉인 KRX 안 엶(라이브 DB 가드) · 실제 계획 수는 plan 명령으로."""

import json
import re
import socket
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
import pytest
import requests

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
import run_grid_data as R  # noqa: E402
from app.ml_evidence import store  # noqa: E402
from app.grid_data import build as B  # noqa: E402
from app.grid_data import fetch as F  # noqa: E402
from app.grid_data import verify as V  # noqa: E402

KEY, SECRET, TOKEN = "app-key-SECRET-1", "app-secret-SECRET-2", "tok-SECRET-3"
SAT = datetime(2026, 12, 12, 3, 0, tzinfo=timezone.utc)  # 토 12:00 KST
FRI = datetime(2026, 12, 11, 3, 0, tzinfo=timezone.utc)  # 금 12:00 KST(금지)
KRX_KEYS = ("TDD_OPNPRC", "TDD_HGPRC", "TDD_LWPRC", "TDD_CLSPRC", "CMPPREVDD_PRC")
BAR_KEYS = ("cntr_tm", "open_pric", "high_pric", "low_pric", "cur_prc", "trde_qty")
DT, MT = "stk_dt_pole_chart_qry", "stk_min_pole_chart_qry"
KIND, WEEKS = "https://kind.krx.co.kr/x", ((2, "box"), (12, "up"), (25, "box"))
SAMSUNG = "https://www.samsungfund.com/x"
KRX1, SEALED = {"ohlc": [1] * 4, "vol": 1, "valid": True}, {"file_sha256": "f"}
NO_NET = lambda *a, **k: pytest.fail("실제 네트워크 접속 시도")  # noqa: E731


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    monkeypatch.setattr(socket.socket, "connect", NO_NET)
    monkeypatch.setattr(F.KW, "_default_post", NO_NET)


def _days(start: date, n: int) -> list[str]:
    ds = (start + timedelta(days=i) for i in range(n * 2))
    return [d.isoformat() for d in ds if d.weekday() < 5][:n]


def Resp(body, headers=None, status=200):  # 가짜 응답
    text = body if isinstance(body, str) else json.dumps(body)
    kw = dict(content=text.encode(), status_code=status, headers=headers or {})
    return SimpleNamespace(text=text, json=lambda: json.loads(text), **kw)


CAL = _days(date(2021, 1, 4), 40)
RECENT = _days(date(2026, 12, 3), 2)  # 마지막 = 순서 예시 날
EX, EX_J = CAL[17], CAL[25]  # 둘째 주 창 안 분배락 · 셋째 주 판단일 당일 분배락
PARAMS = {"stk_cd": "069500", "base_dt": "20210108", "upd_stkpc_tp": "0"}
ADJ = {**PARAMS, "base_dt": RECENT[-1].replace("-", ""), "upd_stkpc_tp": "1"}
ADJ_LINE = {"chain": "dr-adj", "params": ADJ}  # 수정주가 기간 일봉 요청
TOK = Resp(TB := {"return_code": 0, "token": TOKEN, "expires_dt": "20991231000000"})
_jl = lambda p: [json.loads(x) for x in Path(p).read_text().splitlines()]  # noqa: E731
RESP = (*F._DROP, "http_status", "cont_yn", "next_key", "body_sha256")  # 응답 칸
_client = lambda wire: F.ChartClient(KEY, SECRET, http_post=wire)  # noqa: E731
_out = lambda rig, ro: rig["root"] / f"report_{ro['report']}"  # noqa: E731
_cr = lambda v, why: v["status"] == "CHECK_REQUIRED" and why in v["error"]  # noqa: E731
_krx = lambda gaps: {d: {**KRX1, "gap": g} for d, g in gaps.items()}  # noqa: E731
_seq = lambda *rs: Server({}, hook=lambda b, h, it=iter(rs): next(it))  # noqa: E731


def _market(flags=True):  # 날짜 → [네 가격, 키움 거래량, 수정구분자] · KRX 원 행
    px, rows, close = {}, {}, 10000
    for i, d in enumerate(CAL + RECENT):
        o, flag = close + (i % 3) * 10, "4" if flags and d in (EX, EX_J) else ""
        c = o + 50 if i % 2 else o - 50
        px[d] = [o, o + 200, o - 150, c, 50000 + i, flag]
        if d in CAL:
            chg = c - close - (100 if flag else 0)
            rows[d] = dict(zip(KRX_KEYS, map(str, (o, o + 200, o - 150, c, chg))))
            rows[d]["ACC_TRDVOL"] = str(90000 + i)
        close = c
    return px, rows


def _plan(probes=(), session_s=3600.0):
    weeks = [{"j": CAL[j], "regime": r, "days": CAL[j:][1:11]} for j, r in WEEKS]
    box = sorted({d for w in weeks if w["regime"] == "box" for d in w["days"]})
    runs = [{"first": c[0], "last": c[-1], "n": len(c)} for c in F.clusters(box, CAL)]
    out = {"range": [CAL[0], CAL[-1]], "weeks": weeks, "recent": RECENT}
    out["box"] = {"days": box, "clusters": runs}
    out["daily"] = {"probes": [], "base": RECENT[-1], "stop": CAL[0]}
    out["caps"], out["limits"] = dict(F.CAPS), {"gap_s": 1.0, "session_s": session_s}
    out["limits"]["max_bytes"] = 256 * 1024**2
    return {**out, "minute": {"probes": list(probes), "probe_pages": 3}}


def _bars(d, px, swap=None):
    o, h, lo, c, v, _ = px[d]
    ts = [f"{9 + m // 60:02d}{m % 60:02d}00" for m in range(0, 380, 20)] + ["153000"]
    shape = [(o, o, o, o)] + [(o, h, o, o), (o, o, lo, lo)] + [(c, c, c, c)] * 17
    vol = [v // len(ts)] * (len(ts) - 1) + [v - v // len(ts) * (len(ts) - 1)]
    k = d.replace("-", "")
    vals = [
        ((swap or {}).get(k + t, k + t), f"+{a}", f"+{b}", f"-{x}", f"+{y}", str(q))
        for t, (a, b, x, y), q in zip(ts, shape, vol)
    ]
    return [dict(zip(BAR_KEYS, v)) for v in vals]


class Server:
    """가짜 키움 — 일봉 쪽당 7행 · 분봉 25행 · next-key = 위치 · swap = 봉 시각 · hook 이 먼저."""

    def __init__(self, px, page_d=7, page_m=25, hook=lambda b, h: None, **kw):
        self.px, self.size, self.hook = px, (page_d, page_m), hook
        self.swap, self.t = kw.get("swap"), kw.get("t", TOK)  # t = 토큰 응답

    def __call__(self, url, json=None, headers=None, timeout=None):
        r = self.t if url.endswith("/oauth2/token") else self.hook(json, headers)
        if isinstance(r, Exception):
            raise r
        if r:
            return r
        base, key = F.iso(json["base_dt"]), int(headers.get("next-key") or 0)
        days = [d for d in sorted(self.px, reverse=True) if d <= base]
        if minute := headers["api-id"] == F.MINUTE_TR:
            items = [b for d in days for b in _bars(d, self.px, self.swap)[::-1]]
        else:
            items = [self._day(d) for d in days]
        end, name = key + self.size[minute], MT if minute else DT
        head = {"cont-yn": "Y", "next-key": str(end)} if end < len(items) else {}
        body = {"return_code": 0, "stk_cd": "069500", name: items[key:end]}
        return Resp(body, head or {"cont-yn": "N", "next-key": ""})

    def _day(self, d):  # 구분자 None = 칸 없음
        out = dict(zip(BAR_KEYS[1:], map(str, self.px[d][:5])), dt=d.replace("-", ""))
        flag = self.px[d][5]
        return out if flag is None else {**out, "upd_stkpc_tp": flag}


class Clock:
    def __init__(self, at=SAT):
        self.t, self.slept, self.at = 0.0, [], at

    def sleep(self, s):
        self.slept.append(s)
        self.t, self.at = self.t + s, self.at + timedelta(seconds=s)

    def kw(self):  # 시험 시계 — 잠 = 단조 · 벽시계를 같이 앞으로
        return {"clock": lambda: self.at, "sleep": self.sleep, "mono": lambda: self.t}

    def wire(self, path, post):
        return F.Wire(path / "raw.jsonl", root=path, post=post, **self.kw()), self


@pytest.fixture
def rig(tmp_path, monkeypatch):
    px, rows = _market()
    (root := tmp_path / "root").mkdir()
    (root / "plan.json").write_bytes(plan := R._dump(_plan()))
    mrows = {"etf": [[d, *px[d][:4], "t", "s"] for d in RECENT]}
    basis = {"batches": [{"raw_from": RECENT[0], "raw_through": RECENT[-1]}]}
    ((lock := tmp_path / "lock") / "e").mkdir(parents=True)
    (lock / "m.json").write_bytes(R._dump(mrows))
    (lock / "e" / "p.json").write_bytes(R._dump(basis))
    (db := tmp_path / "sealed.bin").write_bytes(b"sealed")
    pins = [(n, F.sha_bytes((lock / n).read_bytes())) for n in ("m.json", "e/p.json")]
    put = dict(LOCK_DIR=lock, MARKET_ROWS=pins[0], APPROVED_PLAN_SHA=F.sha_bytes(plan))
    put.update(PRICE_BASIS=pins[1], load_krx=lambda db=None: (CAL, rows))
    [monkeypatch.setattr(F, name, val) for name, val in put.items()]
    monkeypatch.setattr(R, "SEALED_FILE_SHA", V.sha_file(db))
    monkeypatch.setattr(R, "_sealed", lambda db: {**SEALED, "content_sha256": "c"})
    monkeypatch.setattr(V, "sealed", lambda db: (CAL, rows))
    monkeypatch.setenv("KIWOOM_APP_KEY", KEY)
    monkeypatch.setenv("KIWOOM_APP_SECRET", SECRET)
    return {"root": root, "db": db, "px": px, "rows": rows, "clock": Clock()}


def _fetch(rig, again="", post=None, clock=None, ap="승인", report=False):
    kw = (clock or rig["clock"]).kw()
    fo = R.cmd_fetch(rig["root"], ap, again, post=post or Server(rig["px"]), **kw)
    return (fo, R.cmd_report(rig["root"], rig["db"], fo["fetch"])) if report else fo


def _raises(why, fn, *a, exc=F.CheckRequired, **k):  # 거절 + 사유 글
    with pytest.raises(exc, match=re.escape(why) if why else None) as e:
        fn(*a, **k)
    return e.value


def _rewrite(folder, edit):  # 기록 고침 · 원자료 해시 · 크기 다시 맞춤(감사가 먼저 봄)
    ns = [n for n in ("public.jsonl", "kiwoom_raw.jsonl") if (folder / n).exists()]
    rows = {n: _jl(folder / n) for n in ns}
    m = json.loads((folder / "fetch.json").read_text())
    edit(rows["kiwoom_raw.jsonl"], m, rows.get("public.jsonl", []))
    for n in ns:  # 원자료가 마지막
        (folder / n).write_bytes(raw := b"".join(map(F.jline, rows[n])))
    m.update(raw_sha256=F.sha_bytes(raw), bytes=len(raw))
    (folder / "fetch.json").write_bytes(R._dump(m))


def _third(r, m, p, mark=False):  # 셋째 줄 → 오류 뒤 재시도 · 표시 줄
    r.insert(3, {**r[2], "attempt": 2, "seq": 3}) if not mark else None
    r[2] = {k: v for k, v in r[2].items() if k not in (F._DROP if mark else RESP)}
    r[2] |= {"dropped": "x"} if mark else {"error": "InvalidURL"}


def _next(x):  # 같은 묶음 다음 쪽(앞 응답 연속 키) — 상한이 없으면 보냈을 줄
    y = dict(x, page=x["page"] + 1, seq=x["seq"] + 1, sent_cont_yn="Y")
    return {**y, "sent_next_key": x["next_key"]}


# E2E 경우 → (전체③ · 박스③ · 박스④ · 상승 분배락 · 구분) · 분봉 통과 일수 · drop = F1 · stamp = F2
E2E = {"flags": ((2, 2, 2, 1, 1), 20), "none": ((0, 0, 0, 0, 3), 20)}
E2E.update(drop=((1, 1, 1, 1, 1), 20), stamp=((2, 2, 1, 1, 2), 13))
E2E_OUT = ("result", "distribution", "minute_days")
BUMP = {bool: lambda v: not v, int: float, float: lambda v: v + 0.5}  # 나머지 +x
LINE = "번째 줄: 승인 프로그램이 쓸 줄과 다름"  # 기록 다시 넣기(F8) — 줄 번호 · 다른 칸
TAMPER = [  # 계약 → 그 칸만 어긋난 기록(해시 · 크기 · 보고 연결은 다시 맞춤)
    ("계획 해시가 승인 계획과 다름", lambda r, m, p: m.update(plan_sha256="0" * 64)),
    ("조회 기록 번호", lambda r, m, p: m.update(id="x")),
    ("앞 세션 목록", lambda r, m, p: m.update(previous=["fetch_0"])),
    ("승인 문장 · 다시 사유", lambda r, m, p: m.update(approved=" ")),
    ("사용량 ≠ 원자료 줄 수", lambda r, m, p: m["counts"].update(token=0)),
    ("전체 경과 상한", lambda r, m, p: m.update(elapsed_s=3600.5)),
    ("경과 상한", lambda r, m, p: m.update(ended_at="2026-12-12T05:00:00.000000Z")),
    ("세션 시작 ~ 끝 밖", lambda r, m, p: m.update(ended_at=r[2]["received_at"])),
    (f" 2{LINE}(api_id", lambda r, m, p: r.insert(1, r[0])),  # 토큰 두 번
    (f" 2{LINE}(params)", lambda r, m, p: r[1].update(params=PARAMS)),  # 계획 밖 요청
    (f" 3{LINE}(page, sent_next_key, seq)", lambda r, m, p: r.pop(2)),  # 쪽 건너뜀
    (f" 3{LINE}(sent_next_key)", lambda r, m, p: r[2].update(sent_next_key="zz")),
    (f" 4{LINE}(attempt", _third),
    (" 3번째 줄: 기록된 오류 종류", lambda r, m, p: r[2].update(error="KeyError")),
    ("멈춘 뒤 요청 1줄(멈춘 까닭: 계획 끝)", lambda r, m, p: r.append(r[1])),
    ("멈춘 까닭: 호출 제한", lambda r, m, p: r[2].update(http_status=429)),
    ("멈춘 까닭: 폴더 상한 표시 줄", lambda r, m, p: _third(r, m, p, mark=True)),
    ("멈춘 까닭: 토큰 거절", lambda r, m, p: r[0].update(return_code=3, msg_code=8050)),
    ("멈춘 까닭: 토큰 거절", lambda r, m, p: r[0].update(issued=False)),  # 발급 꼴(F11)
    ("단계 · 중단 사유", lambda r, m, p: m["stops"].append(m["steps"][0])),
    ("단계 · 중단 사유", lambda r, m, p: m["steps"][-1].update(outcome="완료(x)")),
    ("단계 · 중단 사유", lambda r, m, p: r.pop()),  # 원자료 끝을 잘라 냄
    (f" 8{LINE}(api_id", lambda r, m, p: r.insert(7, {**r[1], **ADJ_LINE})),
    ("시간대 밖", lambda r, m, p: r[3].update(requested_at=F.stamp(FRI))),
    ("요청 간격", lambda r, m, p: r[3].update(requested_at=r[2]["requested_at"])),
    ("허용 주소", lambda r, m, p: p[0].update(url="https://example.com/x")),
    ("보관 원본 해시", lambda r, m, p: p[0].update(sha256="0" * 64)),
    ("2번 요청 간격", lambda r, m, p: p[1].update(requested_at=p[0]["requested_at"])),
    ("samsung 상한 3회", lambda r, m, p: p.append({**p[2], "seq": 4})),
    ("공개 자료 1: 승인 문장", lambda r, m, p: p[0].update(approved=" ")),  # F10
    ("samsung: 공급자 중단", lambda r, m, p: p[0].update(http_status=429)),
]


TOKENS = dict(ok=TOK, old=Resp({**TB, "expires_dt": "20000101000000"}))  # 둘만 진행
TOKENS.update(no_tok=Resp({**TB, "token": None}), lst=Resp("[1]"), html=Resp("<html>"))
TOKENS.update(bad_exp=Resp({**TB, "expires_dt": "20991399"}), e500=Resp(TB, status=500))
TOKENS.update(code3=Resp({**TB, "return_code": 3}), conn=requests.ConnectionError("x"))


@pytest.mark.parametrize("case", sorted(E2E))
def test_end_to_end_match_and_category(rig, case):
    px, k = rig["px"] if case != "none" else _market(False)[0], CAL[8].replace("-", "")
    px[CAL[5]][5] = None if case == "drop" else px[CAL[5]][5]
    swap = {k + "092000": k + "096000"} if case == "stamp" else {}
    fo, ro = _fetch(rig, post=Server(px, swap=swap), report=True)
    out = {n: json.loads((_out(rig, ro) / f"{n}.json").read_text()) for n in E2E_OUT}
    st, box = out["result"]["counts"], out["result"]["counts"]["box"]
    got = (st["all"]["s3"], box["s3"], box["s4"], st["up"]["dist_분배락"])
    assert fo["status"] == "FETCHED" and got + (st["category"],) == E2E[case][0]
    assert out["result"]["first_page"]["minute_harvest"]["passed_days"] == E2E[case][1]
    dist, day8 = out["distribution"]["dates"][CAL[5]], out["minute_days"][CAL[8]]
    assert dist["status"] == ("없음 확인" if case in ("flags", "stamp") else "공백")
    assert (day8["status"] == "완전 대조 통과") is (case != "stamp")
    assert R.cmd_verify(rig["root"], rig["db"], ro["report"])["status"] == "MATCH"


def test_verify_compares_every_field_and_byte(rig, monkeypatch):  # F4
    def rehash(name, text):  # 그 파일 해시를 보고 기록에 다시 맞춤
        (folder / name).write_text(text)
        run = json.loads((folder / "run.json").read_text())
        run["files"][name] = F.sha_bytes((folder / name).read_bytes())
        (folder / "run.json").write_text(json.dumps(run, ensure_ascii=False, indent=1))

    def _leaves(x, path=()):  # 모든 칸 경로
        if not (isinstance(x, (dict, list)) and x):
            return [path]
        pairs = x.items() if isinstance(x, dict) else enumerate(x)
        return [q for k, v in pairs for q in _leaves(v, path + (k,))]

    (_, ro), root = _fetch(rig, report=True), rig["root"]
    folder, go = _out(rig, ro), lambda: R.cmd_verify(root, rig["db"], ro["report"])
    seen, orig = {}, V.compare
    monkeypatch.setattr(V, "compare", lambda m, r: seen.update(m=m, r=r) or orig(m, r))
    assert go()["status"] == "MATCH"
    assert set(seen["r"]) == set(seen["m"]) == set(V.OUTPUTS)
    for name, data in seen["r"].items():
        if isinstance(data, bytes):  # report.md · minute.jsonl = 바이트 하나만 달라도
            for i in range(0, len(data), 7):
                bad = data[:i] + bytes([data[i] ^ 1]) + data[i:][1:]
                assert orig(seen["m"], {**seen["r"], name: bad}), (name, i)
            continue
        for path in _leaves(data):  # 모든 칸 — 값 · 종류(정수 → 실수)
            copy = node = json.loads(json.dumps(data))
            for key in path[:-1]:
                node = node[key]
            old = node[path[-1]]
            node[path[-1]] = BUMP.get(type(old), lambda v: f"{v}x")(old)
            assert orig(seen["m"], {**seen["r"], name: copy}), (name, path)
    assert len(_leaves(seen["r"])) > 1000
    text, old = (folder / "result.json").read_text(), '"passed_days": 20'  # 검증자 재현
    rehash("result.json", text.replace(old, '"passed_days": 0', 1))  # 해시 맞춰도
    assert old in text and go()["status"] == "MISMATCH"
    rehash("result.json", text)
    (folder / "report.md").write_text("바뀜")
    assert _cr(go(), "해시 불일치: report.md")
    rehash("report.md", "바뀜")
    raw = next(root.glob("fetch_*")) / "kiwoom_raw.jsonl"
    raw.write_bytes((keep := raw.read_bytes()) + b"\n")
    assert _cr(go(), "원자료")
    raw.write_bytes(keep)
    with store.file_lock(root / R.LOCK):  # 다른 쓰기 중 = 기록 없이 확인 필요
        assert _cr(go(), "쓰는 중")
    rehash("stages.json", '{"rows": NaN}')
    assert _cr(go(), "NaN") and len(list(root.glob("verify_*.json"))) == 1 + 1 + 3
    monkeypatch.setattr(F, "ROOT", root)
    assert R.main(["verify", "--report", "없는것"]) == 2
    assert len(list(root.glob("verify_*.json"))) == 1 + 1 + 4


def test_records_must_prove_approval(rig, monkeypatch):  # F5 · F7 · F8 · F10 · F11
    root, (fo, ro) = rig["root"], _fetch(rig, report=True)
    folder, args = root / f"fetch_{fo['fetch']}", ("samsung", SAMSUNG)
    kw = dict(approved="승인", get=lambda u, **k: Resp("분배금"))
    for at in (SAT + timedelta(minutes=5, seconds=2 * i) for i in range(3)):
        F.fetch_public(folder, *args, **kw, clock=lambda tz, at=at: at)
    _raises("상한 3회", F.fetch_public, root / "x", *args, **kw, clock=lambda tz: at)
    _raises("조회 세션이 없음", R.cmd_public, root, "x", "kind", KIND, "승인")
    for d, k, v in ((F.CAPS, "kind", 21), (vars(F), "GAP_S", 0.5)):  # 코드 ≠ 승인 → 0회
        with monkeypatch.context() as mp:
            mp.setitem(d, k, v)
            _raises("코드 상한", _fetch, rig, "다시")
    keep = {q: q.read_bytes() for q in root.glob("*_*/*.json*")}
    for why, edit in TAMPER:
        _rewrite(folder, edit)
        _raises(why, R.cmd_report, root, rig["db"], fo["fetch"])
        _raises(why, _fetch, rig, "다시")  # 앞 기록이 어긋나면 0회
        _raises(why, R.cmd_public, root, fo["fetch"], "kind", KIND, "승인")
        assert _cr(R.cmd_verify(root, rig["db"], ro["report"]), why), why
        [q.write_bytes(data) for q, data in keep.items()]  # 원래대로
    assert R.cmd_verify(root, rig["db"], ro["report"])["status"] == "MATCH"
    for case, resp in TOKENS.items():  # F11 — 판정 = 그 줄 값만 · 앞 기록이 안 막음
        rig["clock"].sleep(1)  # 다시 승인한 다음 세션 · 감사 = 앞 세션 모두 다시 넣음
        f2, r2 = _fetch(rig, case, Server(rig["px"], t=resp), report=True)
        raw = (a := root / f"fetch_{f2['fetch']}") / "kiwoom_raw.jsonl"
        seen = "error" if case == "conn" else "http_status return_code msg_code issued"
        assert set(_jl(raw)[0]) == set(f"kind requested_at received_at {seen}".split())
        ok, n = case in ("ok", "old"), len(_jl(raw))  # 그 밖 = 토큰 줄 하나로 중단
        assert (n > 9, f2["status"] == "FETCHED") == (ok, ok) and (ok or n == 1), case
        assert all(x not in raw.read_text() for x in (TOKEN, KEY, SECRET)), case
        assert R.cmd_verify(root, rig["db"], r2["report"])["status"] == "MATCH", case
        _rewrite(a, lambda r, m, p: r[0].pop("issued", 0))  # r0 ~ r3 옛 토큰 줄 꼴
    good = (root / "plan.json").read_bytes()  # 승인 목록 밖 계획 · 보고 해시도 맞춤
    (root / "plan.json").write_bytes(bad := good.replace(b"[]", b'["x"]', 1))
    run = json.loads((rd := _out(rig, ro) / "run.json").read_text())
    rd.write_bytes(R._dump({**run, "plan_sha256": F.sha_bytes(bad)}))
    assert _cr(R.cmd_verify(root, rig["db"], ro["report"]), "승인 계획과 다름")
    _raises("승인 계획과 다름", _fetch, rig, "다시")
    assert len(list(root.glob("fetch_*"))) == 1 + len(TOKENS)


def test_folder_total_cap_every_write(rig, monkeypatch, tmp_path):  # F6 — 상수 그대로
    def fill(left):  # 성긴 파일로 연구 폴더 합계를 '상한 − left' 바이트로
        with open(pad, "wb") as fh:
            fh.truncate(F.MAX_BYTES - left - F.used_bytes(root))

    root, calls, (fo, ro) = rig["root"], [], _fetch(rig, report=True)
    srv, pad = Server(rig["px"]), root / "pad.bin"
    post = lambda *a, **k: calls.append(a) or srv(*a, **k)  # noqa: E731
    fill(F.RESERVE - 1)  # 남은 자리 < 남길 자리
    _raises("조회 시작 안 함", _fetch, rig, "둘째", post)
    _raises("보고 안 씀", R.cmd_report, root, rig["db"], fo["fetch"])
    assert _cr(R.cmd_verify(root, rig["db"], ro["report"]), "검산 기록 안 씀")
    assert not calls and F.used_bytes(root) == F.MAX_BYTES - F.RESERVE + 1
    fill(F.RESERVE + 400)  # 토큰 줄만 들어감
    out = _fetch(rig, "둘째", post)
    lines = _jl((new := root / f"fetch_{out['fetch']}") / "kiwoom_raw.jsonl")
    assert "연구 폴더 합계" in out["stops"][0] and len(calls) == len(lines) == 2
    assert "dropped" in lines[-1] and "body" not in lines[-1]  # fetch.json = 아래 감사
    assert R.audit(root, (root / "plan.json").read_bytes())["used"]["daily_range"] == 7
    fill(-1)  # 상한 + 1 — 감사도 폴더 합계를 본다
    _raises("바이트 > 상한", R.cmd_report, root, rig["db"], fo["fetch"])
    assert _cr(R.cmd_verify(root, rig["db"], ro["report"]), "바이트 > 상한")
    pub = dict(approved="승인", clock=lambda tz: SAT)
    _raises("연구 폴더 합계", F.fetch_public, new, "kind", KIND, **pub)
    pad.unlink()
    with monkeypatch.context() as mp:  # 조회는 끝났는데 fetch.json 자리만 없음
        mp.setattr(F, "room", lambda r, a, k=None: k == 0 and a > 999)
        _raises("fetch.json 못 씀", _fetch, rig, "셋째", post)
    monkeypatch.setattr(F, "MAX_BYTES", 10)
    monkeypatch.setattr(F, "make_plan", lambda *a: _plan())
    monkeypatch.setattr(F, "pinned", lambda p, s: p.exists() and p.read_bytes() or b"")
    _raises("plan.json 안 씀", R.cmd_plan, tmp_path / "new", rig["db"], F.ROWS_PATH)
    assert not (tmp_path / "new").exists()


def test_sessions_refusals_caps_pages_gap(rig, monkeypatch):  # F5 · F7 · F8 · F9
    root, plan = rig["root"], _plan([CAL[20], CAL[30]], 100.0)  # 쪽 3 · 20봉 = 4쪽
    (root / "plan.json").write_bytes(pb := R._dump(plan))
    for k, v in (("SESSION_S", 100.0), ("APPROVED_PLAN_SHA", F.sha_bytes(pb))):
        monkeypatch.setattr(F, k, v)  # 보내기 전 경과 중단 = 기록 끝
    flaky = iter([requests.ConnectionError("x")])  # 첫 1분봉 요청 → 재시도
    hook = lambda b, h: h["api-id"] == F.MINUTE_TR and next(flaky, None)  # noqa: E731
    srv = Server(rig["px"], page_d=1, page_m=5, hook=hook)  # 기간 일봉 42쪽 > 40
    _raises("시각", _fetch, rig, clock=Clock(FRI))
    _raises("승인", _fetch, rig, ap=" ")
    with store.file_lock(root / R.LOCK):
        _raises("쓰는 중", _fetch, rig)
    a = root / f"fetch_{_fetch(rig, post=srv)['fetch']}"
    _raises("--again", _fetch, rig)
    rig["clock"].at -= timedelta(seconds=0.75)  # 앞 세션 마지막 요청 0.25초 뒤 시작
    b = root / f"fetch_{_fetch(rig, '토큰 만료', srv)['fetch']}"
    meta = json.loads((b / "fetch.json").read_text())
    assert meta["previous"] == [a.name] and "전체 경과" in meta["stops"][-1]["reason"]
    one, two = _jl(a / "kiwoom_raw.jsonl"), _jl(b / "kiwoom_raw.jsonl")
    dr = [sum(x.get("bucket") == "daily_range" for x in r) for r in (one, two)]
    mp = [x for x in one if x.get("chain") == f"mp-{CAL[20]}"]
    pages = [(x["page"], x["attempt"]) for x in mp]
    assert dr == [40, 0] and pages == [(0, 1), (0, 2), (1, 1), (2, 1)]
    t = R._at(one[-1]["requested_at"])  # 첫 세션 마지막 요청
    assert R._at(two[0]["requested_at"]) - t >= timedelta(seconds=1)  # F9 막기
    assert R.audit(root, pb)["last_at"] == R._at(two[-1]["requested_at"])
    keep, i = {q: q.read_bytes() for q in root.glob("fetch_*/*")}, one.index(mp[-1])
    late = {"requested_at": F.stamp(t + timedelta(seconds=0.75))}  # 다음 토큰 0.25초 앞
    late["received_at"] = F.stamp(t + timedelta(seconds=0.8))  # 앞 세션 끝(t + 1초) 안
    for f, edit, why in [  # 41회째 · 앞 세션 40회 뒤 · 3쪽 묶음 넷째 쪽 · 세션 사이
        (a, lambda r, m, p: r.insert(41, _next(r[40])), f"{a.name} 42{LINE}"),
        (b, lambda r, m, p: r.insert(1, one[1]), f"{b.name} 2{LINE}"),
        (a, lambda r, m, p: r.insert(i + 1, _next(mp[-1])), f"{a.name} {i + 2}{LINE}"),
        (a, lambda r, m, p: r[-1].update(late), "키움 세션 사이: 토큰번 요청 간격"),
        (b, lambda r, m, p: m.update(again=None), "다시 사유"),
    ]:
        _rewrite(f, edit)
        _raises(why, R.audit, root, pb)
        _raises(why, _fetch, rig, "셋째", srv)  # 앞 기록이 어긋나면 0회
        [q.write_bytes(data) for q, data in keep.items()]  # 원래대로
    _raises("시계가 앞 세션보다 앞섬", _fetch, rig, "다시", clock=Clock())
    monkeypatch.delenv("KIWOOM_APP_KEY")
    _raises("환경변수", _fetch, rig, "다시")
    _raises("한 번만", R.cmd_plan, root, rig["db"], F.ROWS_PATH)
    assert len(list(root.glob("fetch_*"))) == 2
    cases = "12 0945 N · 12 1030 Y · 11 1544 N · 11 1545 Y · 11 0759 Y · 11 0800 N"
    for case in cases.split(" · "):  # 12/12 토 · 12/11 금(KST) — 감사 쪽 규칙도 같게
        now = datetime.strptime(case[:7], "%d %H%M").replace(2026, 12, tzinfo=F.KST)
        assert (F.allowed_now(now) is None) is R._open(now) is case.endswith("Y"), case


def test_wire_stops_retry_chains_pacing_and_bytes(tmp_path, monkeypatch):
    def _chart(wire, bucket="daily_probe"):  # 요청 한 번(토큰은 첫 번만)
        wire.tag = {"bucket": bucket, "chain": "c", "page": 0}
        wire.client = getattr(wire, "client", None) or _client(wire)
        return wire.client.chart(F.DAILY_TR, PARAMS)

    w = lambda post: Clock().wire(tmp_path, post)[0]  # noqa: E731
    for resp, reason in [
        (Resp({"return_code": 5, "return_msg": "[1700:제한]"}), "호출 제한"),
        (Resp({"return_code": 3, "return_msg": "[8005:토큰]"}), "인증 거절"),
        (Resp("{}", status=403), "인증 거절"),
    ]:
        assert _raises(reason, _chart, w(_seq(resp)), exc=F.Stop).scope == "kiwoom"
    (tmp_path / "raw.jsonl").unlink()  # 재시도 1회(연결 · 5xx) · 연속 실패 3회 = 중단
    e500, d0 = Resp("{}", status=500), Resp({"return_code": 0, DT: []})
    seq = _seq(requests.ConnectionError("x"), e500, d0, *[e500] * 6)  # 성공 = 다시 셈
    wire, _ = Clock().wire(tmp_path, seq)
    got = [_chart(wire, "minute_box") is None for _ in range(4)]
    assert got == [True, False, True, True] and wire.fails == 2
    _raises("연속 요청 실패", _chart, wire, "minute_box", exc=F.Stop)
    lines = [x for x in _jl(tmp_path / "raw.jsonl") if x["kind"] == "data"]
    assert [x["attempt"] for x in lines] == [1, 2, 1, 1, 2, 1, 2, 1, 2]
    assert lines[0]["error"] == "ConnectionError"
    wire, _ = Clock().wire(tmp_path, _seq(Resp("{}", status=404)))
    assert _chart(wire, "minute_box") is None and wire.counts["minute_box"] == 1
    for flags in (False, True):  # 원주가 범위에 수정구분자가 없을 때만 수정주가 1묶음
        out = F.run_fetch(_plan(), _client(wire := w(Server(_market(flags)[0]))), wire)
        adj = [s["upd"] for s in out["steps"] if s["chain"] == "dr-adj"]
        assert adj == ([] if flags else [F.ADJ])  # 묶음 단위 = 다시 넣기 시험
    REJECT = {"빈 응답": {DT: [], "msg": "from 10.1.2.3"}, "형식 미확인": {"x": []}}
    REJECT["날짜 불일치"] = {DT: [{"dt": "20210201"}]}
    REJECT["종목 불일치"] = {DT: [{"dt": CAL[5].replace("-", "")}], "stk_cd": "005930"}
    for outcome, body in REJECT.items():
        wire = w(Server({}, hook=lambda b, h, r=Resp({"return_code": 0, **body}): r))
        spec = F._spec("x", "daily_probe", CAL[5], F.RAW, CAL[0])
        assert F.page_chain(_client(wire), wire, **spec)["outcome"] == outcome
    assert "10.1.2.3" not in (tmp_path / "raw.jsonl").read_text()  # IP 꼴 글자 가림
    ok, stop = Resp({"return_code": 0, DT: []}), {"exc": F.Stop}  # 간격 · 상한 · 시각
    wire, c = Clock().wire(tmp_path, _seq(*[ok] * 4))
    for i in range(4):
        c.t += 5 if i == 3 else 0  # 넷째 = 단조 시계만 감 → 벽시계로도 1초
        _chart(wire)
    assert max(c.slept) <= 1 and len(c.slept) == wire.counts["daily_probe"] == 4
    wire, clock = Clock().wire(tmp_path, _seq())
    clock.t = F.SESSION_S - F.SEND_MARGIN_S + 0.5  # 응답 대기 여유까지 상한 안 (F3)
    _raises("응답 대기 여유", _chart, wire, **stop)
    wire, clock = Clock().wire(tmp_path, _seq(ok))
    sent, post = [], wire._post
    wire._post = lambda *a, **k: sent.append(clock.at) or post(*a, **k)
    clock.at = datetime(2026, 12, 11, 7, 59, 29, 500000, tzinfo=F.KST)  # 금
    _raises("실행 시각 벗어남", _chart, wire, **stop)  # 토큰만 · 1초 뒤 30초 여유 없음
    assert len(sent) == 1 and F.allowed_span(sent[0], F.SEND_MARGIN_S) is None
    assert clock.at.second == 30 and wire.counts["daily_probe"] == 0
    (wire := w(_seq())).counts["token"] = 1  # 세션 토큰 상한 1회
    assert _raises("", _client(wire).ensure_token, **stop).scope == "kiwoom"
    (tmp_path / "raw.jsonl").unlink()  # 폴더 합계는 보내기 전 · 쓰기 전 (F3 · F6)
    [monkeypatch.setattr(F, k, v) for k, v in (("RESERVE", 0), ("MAX_BYTES", 1200))]
    big = Resp({"return_code": 0, DT: [{"dt": "20210105", "cur_prc": "9" * 40}] * 50})
    wire, _ = Clock().wire(tmp_path, _seq(big))
    _raises("연구 폴더 합계", _chart, wire, **stop)
    last = _jl(tmp_path / "raw.jsonl")[-1]
    assert "dropped" in last and "body" not in last and "return_code" not in last
    assert F.used_bytes(tmp_path) <= 1200 and wire.counts["daily_probe"] == 1
    (tmp_path / "pad").write_bytes(b"x" * 600)  # 보내기 전에 이미 상한 — 보내지 않음
    _raises("연구 폴더 합계", _chart, w(lambda *a, **k: pytest.fail("보냄")), **stop)
    (tmp_path / "pad").unlink()
    monkeypatch.setattr(F, "MAX_BYTES", (n := F.used_bytes(tmp_path)) + 100)
    _raises("표시 줄도 못 씀", _chart, w(_seq()), **stop)  # 토큰 줄 · 표시 줄 자리 없음
    assert F.used_bytes(tmp_path) == n
    monkeypatch.setattr(F, "MAX_BYTES", n + 1000)
    calls, f = [], tmp_path / "fetch_f"
    get = lambda u, **k: calls.append(u) or Resp("x" * 2000)  # noqa: E731
    pub = dict(approved="승인", get=get, clock=lambda tz: SAT, sleep=calls.append)
    _raises("평일", F.fetch_public, f, "kind", KIND, **{**pub, "clock": lambda tz: FRI})
    _raises("허용되지 않은 주소", F.fetch_public, f, "kind", "https://a.b/x", **pub)
    f.mkdir()
    line = F.fetch_public(f, "kind", KIND, **pub)
    assert calls == [KIND] and "dropped" in line and not (f / "public").exists()
    monkeypatch.setattr(F, "MAX_BYTES", F.used_bytes(tmp_path) + 50)  # 줄 자리 없음
    _raises("기록 줄", F.fetch_public, f, "kind", KIND, **pub)  # 같은 시각 → 1초 기다림
    assert calls == [KIND, 1.0, KIND]
    monkeypatch.setattr(F, "MAX_BYTES", 10**9)  # 공급자 중단(F10)
    for n, st, purpose, url in ((3, 500, "kind", KIND), (1, 429, "samsung", SAMSUNG)):
        bad = {**pub, "get": lambda u, **k: Resp("x", status=st)}
        got = [F.fetch_public(f, purpose, url, **bad) for _ in range(n)]
        why = "연속 요청 실패 3회 뒤" if n == 3 else "호출 제한 · 인증 거절 응답 뒤"
        assert [x["status"] for x in got] == ["FAILED"] * (n - 1) + ["STOPPED"]
        assert got[-1]["halt"] == why and got[0]["file"]  # 본문은 보관 · 받음 아님
        _raises(f"더 받지 않음({why}", F.fetch_public, f, purpose, url, **pub)
    _raises("승인 문장", F.fetch_public, f, "kind", KIND, **{**pub, "approved": " "})
    assert len(_jl(f / "public.jsonl")) == 1 + 3 + 1  # 거절은 보내지 않음


def _line(page, body, *, api=F.DAILY_TR, params=PARAMS, sent=(None, None), nk=None):
    ln = dict(kind="data", chain="c", page=page, attempt=1, api_id=api)
    ln.update(params=params, sent_cont_yn=sent[0], sent_next_key=sent[1])
    return ln | dict(http_status=200, return_code=0, next_key=nk, body=json.dumps(body))


def _days_body(*dts, stk="069500"):
    one = {"open_pric": "1", "high_pric": "1", "low_pric": "1", "cur_prc": "1"}
    return {"return_code": 0, "stk_cd": stk, DT: [{"dt": d, **one} for d in dts]}


K1, D5, D87 = ("Y", "k1"), _days_body("20210105"), _days_body("20210108", "20210107")
CHAIN = {  # 둘째 쪽 → 묶음 사용 판정
    "사용": _line(1, D5, sent=K1),
    "제외(종목 불일치)": _line(1, _days_body("20210105", stk="005930"), sent=K1),
    "제외(페이지 시각 역전)": _line(1, _days_body("20210107"), sent=K1),
    "제외(연속 키가 이어지지 않음)": _line(1, D5, sent=("Y", "zz")),
    "제외(요청 값이 이어지지 않음)": _line(1, D5, sent=K1, params={}),
    "1쪽에서 끝(응답 실패)": {**_line(1, {}), "http_status": 500},
}


def test_chain_distribution_minute_ordering_rules():
    def row(regime, s3, s4=False):  # 판단일 단계 행(③ · ④)
        r = {"j": "2021-01-08", "regime": regime, "s1": True, "x": "일치", "s2": True}
        r.update(single=False, dist="사건 없음" if s3 else "분배락", s3=s3)
        box = dict(min_days=10 if s4 else 3, all10=s4, s4=s4) if regime == "box" else {}
        return r | box

    def _mday(px, d, edit=lambda rows: None, extra=()):  # 1분봉 하루 판정
        edit(rs := _bars(d, px) + list(extra))  # 그날 봉 + 앞 날 봉(최신부터)
        params = {**PARAMS, "base_dt": d.replace("-", ""), "tic_scope": "1"}
        body = {"return_code": 0, MT: rs[::-1] + _bars(CAL[CAL.index(d) - 1], px)[::-1]}
        line = _line(0, body, api=F.MINUTE_TR, params=params)
        bars, conf, comp, dups = B.minute_bars(B.chains([line]))
        return B.minute_day(d, bars, conf, comp, px[d][:4], px[d][4]), dups

    for use, second in CHAIN.items():
        ch = B.chains([_line(0, D87, nk="k1"), second])["c"]
        n = {"사용": 3, "1쪽에서 끝(응답 실패)": 2}.get(use, 0)
        assert ch["use"] == use and len(ch["rows"]) == n, use
    ch = B.chains([_line(0, _days_body("20210107"))])["c"]
    assert ch["use"] == "제외(첫 응답 날짜 불일치)" and ch["rows"] == []
    spec = "T 4 교차대조 확인 · T - 미확인 · F 4 미확인 · T 41 미확인 · T N 미확인"
    spec += " · F N 공백 · T X 미확인 · F X 공백 · F - 없음 확인 · U - 미확인"
    gaps = {"T": True, "F": False, "U": None}
    codes = {"4": frozenset({4}), "41": frozenset({1, 4}), "-": frozenset(), "N": None}
    for case in spec.split(" · "):  # - = 빈 구분자 · N = 칸 없음 · X = 행 없음
        g, c, status = case.split(maxsplit=2)
        cs = {"a": frozenset({4}), **({"b": codes[c]} if c != "X" else {})}
        out = B.distribution(_krx({"a": True, "b": gaps[g]}), ["a", "b"], cs, {})
        assert out["dates"]["b"]["status"] == status, case
    krx = _krx({"a": True, "b": False})
    out = B.distribution(krx, ["a", "b"], {"a": frozenset(), "b": frozenset()}, {})
    assert not out["meaningful"] and out["dates"]["b"]["status"] == "공백"
    res = B.distribution(krx, ["a", "b"], {"b": frozenset()}, {"a": "공시 적용일 확인"})
    assert res["dates"]["a"]["status"] == "공시 적용일 확인"
    st = "교차대조 확인 · 없음 확인 · 공백 · 교차대조 확인".split(" · ")
    dist = {k: {"status": s} for k, s in zip(("j", "d1", "d2", "d3"), st)}
    for n, want in ((2, "사건 없음"), (3, "미확인"), (4, "분배락")):
        assert B.window(list(dist)[1:n], dist)["status"] == want
    for fn in (B.codes_of, V.kcodes):  # F1 — 칸 없음 · 숫자 아닌 값 = None
        got = [fn({"upd_stkpc_tp": v} if v else {}) for v in ("4, 1", "４", 4, None)]
        assert got == [{1, 4}, None, None, None]
    for t in "20210230 2021010５ 20210105096000 20210105090030 202101050900".split():
        assert F.stamp_of({"dt": t, "cntr_tm": t}, ("day", "min")[len(t) > 8]) is None
        assert V.stamp({"dt": t, "cntr_tm": t}, len(t) > 8) is None, t  # F2
    assert F.stamp_of({"cntr_tm": "20210105153000"}, "min") == "20210105153000"
    bar = {"open_pric": "-100", "high_pric": "+120", "low_pric": "90", "cur_prc": "110"}
    assert B.bar_of({**bar, "trde_qty": "5"}) == (100, 120, 90, 110, 5)
    assert B.bar_of({**bar, "trde_qty": "-5"}) is None
    assert B.bar_of({**bar, "high_pric": "105", "trde_qty": "5"}) is None
    (px, _), d = _market(), CAL[5]
    assert _mday(px, d)[0]["status"] == "완전 대조 통과"
    same, dups = _mday(px, d, extra=[_bars(d, px)[3]])
    assert same["status"] == "완전 대조 통과" and dups[d] == 1
    edits = {
        "같은 시각 다른 값": lambda r: r.append({**r[3], "trde_qty": "1"}),
        "15:30 밖": lambda r: r[-1].update(cntr_tm=r[-1]["cntr_tm"][:8] + "153100"),
        "거래량 합": lambda r: r[0].update(trde_qty=str(int(r[0]["trde_qty"]) + 1)),
        "묶은 네 가격 ≠ 확정": lambda r: r[2].update(low_pric="1"),
    }
    for want, edit in edits.items():
        assert any(want in w for w in _mday(px, d, edit)[0]["why"]), want
    out = B.minute_day(d, {d: {"090000": (1,) * 5}}, set(), set(), [1, 1, 1, 1], None)
    why = "연속조회가 그날 앞 날짜까지 내려가지 않음 · 키움 일봉 없음(거래량 대조 불가)"
    assert set(out["why"]) == set(why.split(" · "))
    bars = [(86000, 86000, 85160, 85500), (85500, 86900, 85400, 86800)]
    bars += [(86800, 87000, 83000, 84000)]  # 09:00 · 09:10 · 09:20 봉(거래량 1)
    day = {f"09{m}000": b + (1,) for m, b in zip("012", bars)}
    keys = ("매수 조건", "같은 봉 매도 조건", "뒤 매도")
    pick = {(r["차수"], r["방식"]): [r[x] for x in keys] for r in B.ordering(day)}
    assert pick[(1, "닿음")] == ["090000", False, "091000"]
    assert pick[(1, "엄격")] == ["092000", True, None]
    assert pick[(2, "엄격")][0] == "092000"
    up, box2 = row("up", True), row("box", True, True)
    for rows, cat in [([row("up", False)], 3), ([up], 2), ([box2, up], 1)]:
        assert B.counts(rows, {}, [])["category"] == cat
    assert B.counts([box2, row("box", True)], {}, [])["category"] == 2
    for bad in (b'{"a": 1, "a": 2}', b'{"a": Infinity}'):
        _raises("", V.strict, bad, exc=V.Bad)
    assert not V.same(1, 1.0) and not V.same(True, 1) and not V.same(10**400, 1e308)
    assert V.same({"a": [1, "x"]}, {"a": [1, "x"]})
    src = (REPO / "app/grid_data/verify.py").read_text("utf-8")
    mods = set(re.findall(r"^(?:from|import) (\w+)", src, re.M))
    assert mods <= set("__future__ hashlib json re sqlite3 pathlib datetime".split())
