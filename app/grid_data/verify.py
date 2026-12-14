"""POC8-03 독립 다시 셈 — 원자료 줄 · 봉인 KRX · 고정 계획 · 조회 기록에서 보고 산출물 일곱 개를 처음부터 다시 만든다.

표준 라이브러리만 쓴다. `build` · `fetch` 를 불러 쓰지 않는다(같은 착오를 같이 하지 않기 위해 따로 쓴다).
보고 산출물은 엄격하게 읽는다(NaN · Infinity · 같은 칸 두 번 거절). 대조는 일곱 파일의 모든 칸이다 —
JSON 은 값과 JSON 종류를 함께, `report.md` · `minute.jsonl` 은 바이트 그대로.
승인 경계(계획 연결 · 요청 순서 · 상한 · 중단 · 시각 · 간격 · 폴더 합계)는 실행 명령의 `audit` 이 보고와
같은 판정으로 먼저 확인한다(기록 응답을 승인 조회 프로그램에 다시 넣어 쓸 줄 = 기록 줄인지 본다).
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path

VERSION = "krx_etf_universe_v1"
TICKER = "069500"
DAY_TR, MIN_TR = "ka11081", "ka11080"
LISTS = ("result_list", "stk_dt_pole_chart_qry", "stk_min_pole_chart_qry")
DIGITS = re.compile(r"[0-9]+")
SIGNED, PLAIN = re.compile(r"[+-]?[0-9]+"), re.compile(r"\+?[0-9]+")
FIRST, LAST = "090000", "153000"
HIT = ("교차대조 확인", "공시 적용일 확인")
CLEAR = ("없음 확인", "공시 확인 · 사건 없음")
GROUPS = ("rebound", "up", "box", "defer", "all")
LINES = ((85160, 86900), (83420, 85160))
RETRO = "이번 회고 확보 자료 · 당시 수신본 아님"
TEXT = {1: "(1) 장중 비교 입력 준비", 3: "(3) 필요한 자료 부족"}
TEXT[2] = "(2) 일봉 · 분배락 자료 또는 일부 장중 창만 확보"
NOTES = (
    "어느 구분도 공식 수익 비교 · 운영 채택 PASS 가 아니다.",
    "자료가 없어 못 한 비교를 전략 실패 · 효과 미관측으로 쓰지 않는다.",
    "분봉 대조는 거래 자료 완전성 확인이며 체결 · 한 봉 안 가격 순서 증명이 아니다.",
    RETRO,
)
COLS = ("출처", "요청 기간", "실제 확보", "정상", "누락 거래일")
COLS += ("장중 해상도", "가격 종류", "권한/비용", "중단 이유")
OUTPUTS = ("daily.json", "distribution.json", "minute_days.json", "stages.json")
OUTPUTS += ("result.json", "report.md", "minute.jsonl")


class Bad(Exception):
    """확인 필요(CHECK_REQUIRED)."""


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _pairs(items):
    seen = {}
    for k, v in items:
        if k in seen:
            raise Bad(f"같은 칸 두 번: {k}")
        seen[k] = v
    return seen


def _const(name):
    raise Bad(f"허용하지 않는 수: {name}")


def strict(data: bytes):
    return json.loads(
        data.decode("utf-8"), object_pairs_hook=_pairs, parse_constant=_const
    )


def same(a, b) -> bool:
    """값과 JSON 종류를 함께 비교(참거짓 ≠ 정수 · 정수 ≠ 실수)."""
    return not diff("", a, b)


def diff(where, a, b, out=None) -> list:
    """다른 곳 목록(경로 · 다시 셈 값 · 보고 값) — 종류까지 본다."""
    out = [] if out is None else out
    if type(a) is not type(b):
        out.append(f"{where}: 종류 {type(a).__name__} · 보고 {type(b).__name__}")
    elif isinstance(a, dict):
        for k in sorted(set(a) | set(b), key=str):
            if k in a and k in b:
                diff(f"{where}/{k}", a[k], b[k], out)
            else:
                out.append(f"{where}/{k}: 칸이 한쪽에만 있음")
    elif isinstance(a, list) and len(a) != len(b):
        out.append(f"{where}: 길이 {len(a)} · 보고 {len(b)}")
    elif isinstance(a, list):
        for i, (x, y) in enumerate(zip(a, b)):
            diff(f"{where}/{i}", x, y, out)
    elif a != b:
        out.append(f"{where}: 다시 셈 {a!r} · 보고 {b!r}")
    return out


def sealed(db: Path):
    uri = f"file:{Path(db).resolve()}?mode=ro&immutable=1"
    con = sqlite3.connect(uri, uri=True)
    try:
        q = "SELECT bas_dd FROM krx_dataset_member WHERE version_id=? ORDER BY bas_dd"
        cal = [f"{b[:4]}-{b[4:6]}-{b[6:]}" for (b,) in con.execute(q, (VERSION,))]
        q = (
            "SELECT r.bas_dd, r.row_json FROM krx_etf_daily_raw AS r, krx_dataset_member"
            " AS m WHERE m.response_id=r.response_id AND m.version_id=? AND r.isu_cd=?"
        )
        rows = {}
        for b, j in con.execute(q, (VERSION, TICKER)):
            d = f"{b[:4]}-{b[4:6]}-{b[6:]}"
            if d in rows:
                raise Bad(f"봉인 같은 날 두 행 {d}")
            rows[d] = json.loads(j)
    finally:
        con.close()
    return cal, rows


def _n(v, rx):
    if not isinstance(v, str) or not rx.fullmatch(v.strip()):
        return None
    return int(v.strip())


def kbar(row):
    if not isinstance(row, dict):
        return None
    keys = ("open_pric", "high_pric", "low_pric", "cur_prc")
    px = [_n(row.get(k), SIGNED) for k in keys]
    vol = _n(row.get("trde_qty"), PLAIN)
    if vol is None or any(x is None for x in px):
        return None
    o, h, lo, c = (abs(x) for x in px)
    if 0 in (o, h, lo, c) or h < o or h < c or lo > o or lo > c:
        return None
    return (o, h, lo, c, vol)


def kcodes(row):
    """수정구분자 — 칸 없음 · 문자열 아님 · 숫자 아님 = None(사건 없음으로 읽지 않음)."""
    v = row.get("upd_stkpc_tp") if isinstance(row, dict) else None
    if not isinstance(v, str):
        return None
    toks = [t.strip() for t in v.split(",") if t.strip()]
    if not all(DIGITS.fullmatch(t) for t in toks):
        return None
    return frozenset(int(t) for t in toks)


def stamp(row, minute):
    """실제 있는 날짜 · 시각만(1분봉은 초 00 · ASCII 숫자). 아니면 None."""
    t = row.get("cntr_tm" if minute else "dt") if isinstance(row, dict) else None
    t = t.strip() if isinstance(t, str) else ""
    if not DIGITS.fullmatch(t) or len(t) != (14 if minute else 8):
        return None
    if minute and t[12:] != "00":
        return None
    try:
        datetime.strptime(t, "%Y%m%d%H%M%S" if minute else "%Y%m%d")
    except ValueError:
        return None
    return t


def usable(lines):
    """묶음 이름 → (요청 값, 1분봉 여부, [(시각, 행)]) — 이름 순서."""
    pick = {}
    for ln in lines:
        if ln.get("kind") != "data":
            continue
        key = (ln["chain"], ln["page"])
        if key not in pick or pick[key]["attempt"] < ln["attempt"]:
            pick[key] = ln
    out = {}
    for name in sorted({k[0] for k in pick}):
        if (name, 0) not in pick:
            continue
        head = pick[(name, 0)]
        minute = head["api_id"] == MIN_TR
        got, floor, key, i = [], None, None, 0
        while (name, i) in pick:
            ln = pick[(name, i)]
            if ln.get("http_status") != 200 or ln.get("return_code") != 0:
                break
            body = json.loads(ln["body"])
            lists = [body[k] for k in LISTS if isinstance(body.get(k), list)]
            if len(lists) != 1 or not lists[0]:
                break
            ts = [stamp(r, minute) for r in lists[0]]
            if None in ts:
                break
            if i == 0:
                link = ln.get("sent_next_key") is None
            else:
                link = ln.get("sent_cont_yn") == "Y" and ln.get("sent_next_key") == key
            if (
                ln["params"] != head["params"]
                or ln["api_id"] != head["api_id"]
                or not link
                or body.get("stk_cd") not in (None, "", TICKER)
                or (i == 0 and max(ts)[:8] != head["params"]["base_dt"])
                or (floor is not None and max(ts) >= floor)
            ):
                got = []
                break
            got.extend(zip(ts, lists[0]))
            floor, key, i = min(ts), ln.get("next_key"), i + 1
        out[name] = (head["params"], minute, got)
    return out


def _iso(s):
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}"


def _toint(x):
    s = str(x).replace(",", "").strip()
    return int(s) if SIGNED.fullmatch(s) else None


def _one(m):
    return {d: (next(iter(v)) if len(v) == 1 else None) for d, v in m.items()}


def _krx(cal, krx_rows):
    k, prev = {}, None
    for d in cal:
        r = krx_rows.get(d) or {}
        f = ("TDD_OPNPRC", "TDD_HGPRC", "TDD_LWPRC", "TDD_CLSPRC", "CMPPREVDD_PRC")
        o, h, lo, c, chg = (_toint(r.get(x)) for x in f)
        ok = None not in (o, h, lo, c) and min(o, h, lo, c) > 0
        ok = ok and h >= o and h >= c and lo <= o and lo <= c
        gap = None if None in (c, chg, prev) else (c - chg != prev)
        k[d] = {"ohlc": [o, h, lo, c], "vol": _toint(r.get("ACC_TRDVOL"))}
        k[d].update(valid=bool(ok), gap=gap)
        prev = c
    return k


def _dist(days, k, codes, resolved):
    proven = any(k[d]["gap"] and 4 in (codes.get(d) or ()) for d in days)
    out = {}
    for d in days:
        gap, has, c = k[d]["gap"], d in codes, codes.get(d)
        if gap is None:
            s, why = "미확인", "기준가 계산 불가"
        elif not has:
            s, why = (
                ("미확인", "불연속일 · 키움 행 없음")
                if gap
                else ("공백", "키움 행 없음")
            )
        elif c is None and gap:
            s, why = "미확인", "불연속일 · 수정구분자 형식 미확인"
        elif c is None:
            s, why = "공백", "수정구분자 칸 없음 · 형식 미확인"
        elif any(x != 4 for x in c):
            s, why = "미확인", f"수정구분자 {sorted(c)}"
        elif gap and 4 in c:
            s, why = "교차대조 확인", ""
        elif gap or 4 in c:
            s, why = "미확인", "불연속일 · 구분자 4 어긋남"
        else:
            s, why = ("없음 확인", "") if proven else ("공백", "수정구분자 의미 미확인")
        if s in ("미확인", "공백") and d in resolved:
            s, why = resolved[d], "KIND 공시(결의 파일)"
        shown = sorted(c) if isinstance(c, frozenset) else (c if has else "행 없음")
        out[d] = {"gap": gap, "codes": shown, "status": s, "why": why}
    return proven, out


def _window(days, dates):
    ss = [(d, dates[d]["status"]) for d in days]
    if any(s in HIT for _, s in ss):
        return {"status": "분배락", "why": [d for d, s in ss if s in HIT]}
    bad = [f"{d} {s}" for d, s in ss if s not in CLEAR]
    return (
        {"status": "미확인", "why": bad} if bad else {"status": "사건 없음", "why": []}
    )


def _mday(d, mins, clash, done, ref, vol):
    day = mins.get(d) or {}
    if not day:
        return {"status": "자료 없음", "why": ["받은 봉 없음"], "bars": 0}
    ts = sorted(day)
    good = [day[t] for t in ts if day[t] is not None]
    why = ["같은 시각 다른 값"] if d in clash else []
    if d not in done:
        why.append("연속조회가 그날 앞 날짜까지 내려가지 않음")
    out_t = sum(1 for t in ts if not FIRST <= t <= LAST)
    if out_t:
        why.append(f"09:00 ~ 15:30 밖 봉 {out_t}개")
    if len(good) != len(ts):
        why.append("봉 값 무효")
    agg = vsum = None
    if good:
        agg = [good[0][0], max(b[1] for b in good), min(b[2] for b in good)]
        agg, vsum = agg + [good[-1][3]], sum(b[4] for b in good)
    if ref is None:
        why.append("확정 일봉 없음")
    elif agg != list(ref):
        why.append("묶은 네 가격 ≠ 확정 일봉")
    if vol is None:
        why.append("키움 일봉 없음(거래량 대조 불가)")
    elif vsum != vol:
        why.append("봉별 거래량 합 ≠ 키움 일봉 거래량")
    res = {"status": "미통과" if why else "완전 대조 통과", "why": why}
    res.update(bars=len(ts), first=ts[0], last=ts[-1], agg=agg)
    return {**res, "vol_sum": vsum, "kiwoom_vol": vol}


def _order(day):
    ts = [t for t in sorted(day) if day[t] is not None]
    out = []
    for n, (buy, sell) in enumerate(LINES, 1):
        for mode, hard in (("닿음", False), ("엄격", True)):
            row = {"차수": n, "매수선": buy, "매도선": sell, "방식": mode}
            b = [t for t in ts if (day[t][2] < buy if hard else day[t][2] <= buy)]
            up = [t for t in ts if (day[t][1] > sell if hard else day[t][1] >= sell)]
            row["매수 조건"] = b[0] if b else None
            row["같은 봉 매도 조건"] = (b[0] in up) if b else None
            later = [t for t in up if b and t > b[0]]
            out.append({**row, "뒤 매도": later[0] if later else None})
    return out


def _reason(r):
    if not r["s1"]:
        return "KRX 원가격 무효"
    if not r["s2"]:
        return "독립 대조 불일치"
    if r["dist"] != "사건 없음":
        return f"창 안 {r['dist']}"
    return "⑤ 통과" if r["all10"] else "분봉 완전 대조 미통과 날 있음"


def rebuild(plan, lines, cal, krx_rows, mrows, ex, resolved, meta, ident) -> dict:
    """보고 산출물 일곱 개를 처음부터 다시 만든다(이름 → 객체 · 바이트)."""
    ch = usable(lines)
    kv, kc = {}, {"0": {}, "1": {}}
    for params, minute, got in ch.values():
        if minute or params.get("stk_cd") != TICKER:
            continue
        u = params.get("upd_stkpc_tp")
        for t, r in got:
            if u == "0":
                kv.setdefault(_iso(t), set()).add(kbar(r))
            if u in kc:
                kc[u].setdefault(_iso(t), set()).add(kcodes(r))
    kd = {d: next(iter(v)) for d, v in kv.items() if len(v) == 1 and None not in v}
    bad_k = set(kv) - set(kd)
    raw_c, adj_c = _one(kc["0"]), _one(kc["1"])
    codes, src = raw_c, "구분자 없음"
    if any(raw_c.values()):
        src = "원주가 응답"
    elif any(adj_c.values()):
        codes, src = adj_c, "수정주가 응답(사건 확인 전용)"
    k = _krx(cal, krx_rows)
    days = [d for d in cal if plan["range"][0] <= d <= plan["range"][1]]
    daily = {}
    for d in days:
        w = kd.get(d)
        st = "일치" if w else "대조 자료 미확보"
        if d in bad_k or (w and list(w[:4]) != k[d]["ohlc"]):
            st = "불일치"
        daily[d] = {
            "krx": k[d]["ohlc"],
            "krx_vol": k[d]["vol"],
            "krx_valid": k[d]["valid"],
        }
        daily[d].update(kiwoom=list(w) if w else None, status=st)
    proven, dates = _dist(days, k, codes, resolved)
    wins = {w["j"]: _window(w["days"], dates) for w in plan["weeks"]}
    mins, clash, done, dups = {}, set(), set(), {}
    for params, minute, got in ch.values():
        p3 = (params.get("stk_cd"), params.get("upd_stkpc_tp"), params.get("tic_scope"))
        if not minute or not got or p3 != (TICKER, "0", "1"):
            continue
        bottom = min(t for t, _ in got)[:8]
        for t, r in got:
            d, b = _iso(t), kbar(r)
            slot = mins.setdefault(d, {})
            if t[8:] in slot and slot[t[8:]] == b:
                dups[d] = dups.get(d, 0) + 1
            elif t[8:] in slot:
                clash.add(d)
            slot[t[8:]] = b
            if t[:8] > bottom:
                done.add(d)

    def kvol(d):
        return kd[d][4] if d in kd else None

    md = {}
    for d in plan["box"]["days"]:
        ref = k[d]["ohlc"] if k[d]["valid"] else None
        md[d] = _mday(d, mins, clash, done, ref, kvol(d))
    for d in plan["recent"]:
        md[d] = _mday(
            d, mins, clash, done, list(kd[d][:4]) if d in kd else None, kvol(d)
        )
    for d in sorted(set(mins) - set(md)):
        ok = d in k and k[d]["valid"]
        ref = k[d]["ohlc"] if ok else (list(kd[d][:4]) if d in kd else None)
        md[d] = {**_mday(d, mins, clash, done, ref, kvol(d)), "target": False}
    for d, n in dups.items():
        md[d]["dups"] = n
    rows = []
    for w in plan["weeks"]:
        span = [w["j"]] + list(w["days"])
        s1 = all(k[d]["valid"] for d in span)
        xs = {daily[d]["status"] for d in span}
        x = "일치" if xs == {"일치"} else "대조 자료 미확보"
        x = "불일치" if "불일치" in xs else x
        s2 = s1 and x != "불일치"
        s3 = s2 and wins[w["j"]]["status"] == "사건 없음"
        r = {"j": w["j"], "regime": w["regime"], "s1": s1, "x": x, "s2": s2}
        r.update(
            single=s2 and x == "대조 자료 미확보", dist=wins[w["j"]]["status"], s3=s3
        )
        if w["regime"] == "box":
            n = sum(md[d]["status"] == "완전 대조 통과" for d in w["days"])
            r.update(min_days=n, all10=n == 10, s4=s3 and n == 10)
        rows.append(r)
    cnt = tally(rows, md, plan["box"]["days"])
    last = plan["recent"][-1]
    order = _order(mins[last]) if mins.get(last) and last not in clash else None
    rec = []
    for d in plan["recent"]:
        a, b = (list(kd[d][:4]) if d in kd else None), mrows.get(d)
        raw = ex["raw_from"] <= d <= ex["raw_through"]
        r = {"date": d, "kiwoom": a, "lock": b}
        r["lock_basis"] = "원가격 근거 범위(POC7-16)" if raw else "근거 범위 밖"
        r["lock_basis"] += "" if raw else "(조정값 가능)"
        st = "같음" if a == b else "다름"
        r["status"] = "대조 자료 미확보" if a is None or b is None else st
        rec.append(r)
    box = plan["box"]["days"]
    stops = "; ".join(s["reason"] for s in meta.get("stops", [])) or "없음"
    every, got_kd, won = sorted(mins), sorted(kd), ("기존 앱키 · 0원", stops)
    n_k = sum(k[d]["valid"] for d in days)
    n_x = sum(daily[d]["status"] == "대조 자료 미확보" for d in days)
    n_m = sum(md[d]["status"] == "완전 대조 통과" for d in box)
    srcs = [
        ("봉인 KRX 일봉(krx_etf_universe_v1)", f"{days[0]} ~ {days[-1]}")
        + (f"{days[0]} ~ {days[-1]}(기존 봉인 · 다시 받지 않음)", n_k, len(days) - n_k)
        + ("없음(일봉)", "원가격 네 가격 · 거래량", "기존 보유 · 0원", "해당 없음"),
        (
            "키움 ka11081 원주가 일봉",
            f"{plan['daily']['stop']} ~ {plan['daily']['base']}",
        )
        + (f"{got_kd[0]} ~ {got_kd[-1]}" if got_kd else "없음",)
        + (sum(d in kd for d in days), n_x, "없음(일봉)", "원주가(0) 정규장", *won),
        ("키움 ka11080 원주가 1분봉", f"박스 {len(box)}거래일 + 확인일")
        + (f"{every[0]} ~ {every[-1]}({len(every)}일)" if every else "없음", n_m)
        + (sum(not md[d]["bars"] for d in box), "1분", "원주가(0) 정규장", *won),
    ]
    reasons = {}
    for r in rows:
        if r["regime"] == "box":
            reasons[_reason(r)] = reasons.get(_reason(r), 0) + 1
    seen = [d for d in days if dates[d]["codes"] != "행 없음"]
    m = cnt["minute"]
    page = {"category": cnt["category"], "category_text": TEXT[cnt["category"]]}
    page["sources"] = [dict(zip(COLS, s)) for s in srcs]
    page["stages"] = {g: cnt[g] for g in GROUPS}
    page.update(box_period=cnt["box_period"], box_reasons=dict(sorted(reasons.items())))
    page["minute_harvest"] = {
        "target_days": m["target"],
        "received_days": m["target"] - m["자료 없음"],
        "passed_days": m["완전 대조 통과"],
        "box_windows_all10": cnt["box"]["all10"],
        "s4_box": cnt["box"]["s4"],
    }
    page["distribution"] = {
        "meaningful": proven,
        "checked": [seen[0], seen[-1]] if seen else None,
        "unresolved_gap_days": [
            d for d in days if dates[d]["gap"] and dates[d]["status"] not in HIT
        ],
        "blank_days": sum(dates[d]["status"] == "공백" for d in days),
        "event_days": [d for d in days if dates[d]["status"] in HIT],
    }
    page["ordering_1204"] = {"minute_status": md[last]["status"], "rows": order}
    page.update(recent=rec, notes=list(NOTES))
    norm = "".join(
        json.dumps(
            {"date": d, "time": t, "bar": list(b) if b else None}, ensure_ascii=False
        )
        + "\n"
        for d in sorted(mins)
        for t, b in sorted(mins[d].items())
    )
    return {
        "daily.json": daily,
        "distribution.json": {
            "meaningful": proven,
            "dates": dates,
            "code_source": src,
            "windows": wins,
        },
        "minute_days.json": md,
        "stages.json": {"rows": rows, "counts": cnt},
        "result.json": {"first_page": page, "counts": cnt},
        "report.md": render(page, ident).encode("utf-8"),
        "minute.jsonl": norm.encode("utf-8"),
    }


def _j(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True)


def render(p, ident) -> str:
    """보고서 글을 결과 첫 장만으로 따로 쓴다(칸 순서 고정)."""
    out = ["# POC8-03 사팔 백테스트용 과거 시세 확보 · 보고", ""]
    out += [f"- 보고 {ident['report']} · 조회 {ident['fetch']} · {RETRO}"]
    out += [f"- **판단 구분: {p['category_text']}**", "", "## 출처별 확보", ""]
    out += ["| " + " | ".join(COLS) + " |", "|" + " --- |" * len(COLS)]
    out += ["| " + " | ".join(str(r[c]) for c in COLS) + " |" for r in p["sources"]]
    out += [
        "",
        "## 단계(① KRX 유효 · ③ 연구용 유효 · ④ 창에 사건 없음 · ⑤ 분봉 10일)",
        "",
    ]
    out += ["| 상황 | 주 | ① | 일치 | 불일치 | 미확보 | ③ | KRX 단일 | ④ | ⑤ |"]
    out.append("|" + " --- |" * 10)
    for g in GROUPS:
        c = p["stages"][g]
        f = (
            "n",
            "s1",
            "x_일치",
            "x_불일치",
            "x_대조 자료 미확보",
            "s2",
            "single",
            "s3",
        )
        cells = [g] + [c[x] for x in f] + [c.get("s4", "—")]
        out.append("| " + " | ".join(str(x) for x in cells) + " |")
    out += ["", f"- 박스 2024 이전 · 이후: {_j(p['box_period'])}"]
    out += [
        f"- 박스 사유별: {_j(p['box_reasons'])}",
        f"- 분봉 수집: {_j(p['minute_harvest'])}",
    ]
    o = p["ordering_1204"]
    out += [f"- 분배락: {_j(p['distribution'])}", "", "## 12/4 순서 예시", ""]
    out += [f"- 12/4 분봉 상태: {o['minute_status']}"] + [
        f"- {_j(r)}" for r in o["rows"] or []
    ]
    out += ["", "## 최근 대조일", ""] + [f"- {_j(r)}" for r in p["recent"]]
    return "\n".join(out + ["", "## 주의", ""] + [f"- {n}" for n in p["notes"]]) + "\n"


def compare(mine: dict, rep: dict) -> list[str]:
    """일곱 파일 모두 — JSON 은 모든 칸(종류 포함) · 글 · 줄 파일은 바이트."""
    probs = []
    for name in OUTPUTS:
        a, b = mine[name], rep[name]
        if isinstance(a, bytes):
            if a != b:
                probs.append(f"{name}: 바이트가 다름")
        else:
            diff(name, a, b, probs)
    return probs


def tally(rows, minute, box_days) -> dict:
    out = {}
    for g in GROUPS:
        sel = [r for r in rows if g == "all" or r["regime"] == g]
        c = {"n": len(sel)}
        for f in ("s1", "s2", "single", "s3"):
            c[f] = sum(1 for r in sel if r[f])
        for x in ("일치", "불일치", "대조 자료 미확보"):
            c["x_" + x] = sum(1 for r in sel if r["x"] == x)
        for x in ("사건 없음", "분배락", "미확인"):
            c["dist_" + x] = sum(1 for r in sel if r["dist"] == x)
        if g == "box":
            c["s4"] = sum(1 for r in sel if r["s4"])
            c["all10"] = sum(1 for r in sel if r["all10"])
        out[g] = c
    out["box_period"] = {}
    for p, pre in (("pre2024", True), ("post2024", False)):
        sel = [
            r for r in rows if r["regime"] == "box" and (r["j"] < "2024-01-01") == pre
        ]
        out["box_period"][p] = {
            f: sum(1 for r in sel if r[f]) for f in ("s2", "s3", "s4", "all10")
        }
    st = [minute[d]["status"] for d in box_days]
    out["minute"] = {s: st.count(s) for s in ("완전 대조 통과", "미통과", "자료 없음")}
    out["minute"]["target"] = len(box_days)
    if out["all"]["s3"] == 0:
        out["category"] = 3
    elif out["box"]["s3"] >= 1 and out["box"]["s4"] == out["box"]["s3"]:
        out["category"] = 1
    else:
        out["category"] = 2
    return out
