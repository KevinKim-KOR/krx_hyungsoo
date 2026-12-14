"""POC8-03 — 원자료 · 봉인 KRX 로 일봉 대조 · 분배락 · 분봉 완전성 · 단계 · 결과 첫 장(외부 호출 없음).

규칙(PLAN V1 §5 · 조회 전 고정 · 판정 Q1 · Q4 · 분배락 범위 보완 판정):
- 일봉: 봉인 KRX 네 가격 유효 = 'KRX 원가격 유효' · 키움 원주가와 네 가격 같음 = 일치 · 다름(키움 내부 충돌
  포함) = 불일치(그 날 보류) · 키움 행 없음 = 대조 자료 미확보(KRX 단일 원천 · 빼지 않음).
- 분배락: 봉인 기준가 불연속일 = 키움 수정구분자 4 → 교차대조 확인. 어긋남 · 다른 코드 · 행 없음 = 미확인.
  기준가 = 전일 종가이고 키움 행의 구분자가 비었을 때, 구분자 4 가 불연속일과 한 번 이상 맞았을 때만 '없음 확인'.
  구분자 칸이 없거나 문자열이 아니면 형식 미확인 = 불연속일이면 미확인 · 아니면 공백(사건 없음으로 읽지 않음).
  창(판단일 다음 거래일 ~ 평가 끝날): 확인된 분배락 = 분배락 · 미확인 · 공백 = 미확인 · 모두 없음 = 사건 없음.
- 분봉 하루 '완전 대조 통과': 요청 069500 · 1분 · 원주가 · 연속조회가 그날 앞 날짜까지 · 같은 시각 다른 값 없음 ·
  봉 시작 09:00 ~ 15:30 · 봉 값 유효 · 묶은 네 가격 = 확정 일봉 · 봉별 거래량 합 = 키움 원주가 일봉 거래량.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Optional

from app.grid_data import fetch as F

EVENT = ("교차대조 확인", "공시 적용일 확인")
NONE = ("없음 확인", "공시 확인 · 사건 없음")
_INT = re.compile(r"[+-]?[0-9]+")
_VOL = re.compile(r"\+?[0-9]+")
_CODE = re.compile(r"[0-9]+")
SESSION = ("090000", "153000")
TRANCHES = ((85160, 86900), (83420, 85160))


def _price(v: Any) -> Optional[int]:
    s = v.strip() if isinstance(v, str) else ""
    return abs(int(s)) if _INT.fullmatch(s) else None


def _vol(v: Any) -> Optional[int]:
    s = v.strip() if isinstance(v, str) else ""
    return int(s) if _VOL.fullmatch(s) else None


def bar_of(row: dict) -> Optional[tuple]:
    """(시가, 고가, 저가, 종가, 거래량) — 값이 유효할 때만."""
    o, h, low, c = (
        _price(row.get(k)) for k in ("open_pric", "high_pric", "low_pric", "cur_prc")
    )
    v = _vol(row.get("trde_qty"))
    if None in (o, h, low, c, v) or min(o, h, low, c) <= 0:
        return None
    if h < max(o, c) or low > min(o, c):
        return None
    return (o, h, low, c, v)


def codes_of(row: dict) -> Optional[frozenset]:
    """수정구분자(쉼표 여러 코드) — 칸 없음 · 문자열 아님 · 숫자 아님 = None(형식 미확인)."""
    raw = row.get("upd_stkpc_tp")
    if not isinstance(raw, str):
        return None
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    ok = all(_CODE.fullmatch(p) for p in parts)
    return frozenset(int(p) for p in parts) if ok else None


def read_lines(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text("utf-8").splitlines() if x.strip()]


def chains(lines: list[dict]) -> dict[str, dict]:
    """원자료 줄 → 연속조회 묶음별 유효 행.

    첫 응답 날짜 ≠ 기준일자 · 다른 종목 · 페이지 시각 역전 · 요청 값이나 연속 키가 이어지지 않음 = 묶음 전체 제외.
    응답 실패 · 형식 미확인 = 그 앞 페이지까지만 쓴다(완료 근거는 그 앞 날짜까지만 생긴다).
    """
    final: dict[tuple, dict] = {}
    for ln in lines:
        if ln.get("kind") == "data":
            k = (ln["chain"], ln["page"])
            if k not in final or ln["attempt"] > final[k]["attempt"]:
                final[k] = ln
    out: dict[str, dict] = {}
    for name in sorted({c for c, _ in final}):
        first = final.get((name, 0))
        if first is None:
            continue
        unit = "min" if first["api_id"] == F.MINUTE_TR else "day"
        ch = {"api_id": first["api_id"], "params": first["params"], "unit": unit}
        ch.update(rows=[], pages=0, use="사용")
        low_prev, prev_key, page = None, None, 0
        while (name, page) in final:
            ln = final[(name, page)]
            if ln.get("http_status") != 200 or ln.get("return_code") != 0:
                ch["use"] = f"{page}쪽에서 끝(응답 실패)"
                break
            parsed = json.loads(ln["body"])
            rows = F.rows_of(parsed)
            stamps = [F.stamp_of(x, unit) for x in rows or []]
            if not rows or None in stamps:
                ch["use"] = f"{page}쪽에서 끝(빈 응답 · 형식 미확인)"
                break
            sent = (ln.get("sent_cont_yn"), ln.get("sent_next_key"))
            bad = None
            if ln["params"] != first["params"] or ln["api_id"] != first["api_id"]:
                bad = "요청 값이 이어지지 않음"
            elif page and sent != ("Y", prev_key) or not page and sent[1]:
                bad = "연속 키가 이어지지 않음"
            elif parsed.get("stk_cd") not in (None, "", F.TICKER):
                bad = "종목 불일치"
            elif page == 0 and max(stamps)[:8] != first["params"]["base_dt"]:
                bad = "첫 응답 날짜 불일치"
            elif low_prev is not None and max(stamps) >= low_prev:
                bad = "페이지 시각 역전"
            if bad:
                ch.update(rows=[], pages=0, use=f"제외({bad})")
                break
            ch["rows"] += list(zip(stamps, rows))
            low_prev, prev_key, page = min(stamps), ln.get("next_key"), page + 1
            ch["pages"] = page
        out[name] = ch
    return out


def _raw_price(ch: dict, minute: bool) -> bool:
    p = ch["params"]
    ok = p.get("stk_cd") == F.TICKER and p.get("upd_stkpc_tp") == F.RAW
    if minute:
        return ok and ch["unit"] == "min" and p.get("tic_scope") == "1"
    return ok and ch["unit"] == "day"


def kiwoom_daily(chs: dict) -> tuple[dict, set, dict, str]:
    """키움 일봉(원주가) 날짜별 값 · 충돌 날짜 · 수정구분자 · 구분자 출처."""
    vals: dict[str, set] = {}
    raw_codes: dict[str, Optional[frozenset]] = {}
    adj_codes: dict[str, Optional[frozenset]] = {}
    for ch in chs.values():
        if ch["unit"] != "day" or ch["params"].get("stk_cd") != F.TICKER:
            continue
        upd = ch["params"].get("upd_stkpc_tp")
        for stamp, row in ch["rows"]:
            d = F.iso(stamp)
            if upd == F.RAW:
                vals.setdefault(d, set()).add(bar_of(row))
                raw_codes[d] = _merge(raw_codes, d, codes_of(row))
            elif upd == F.ADJ:
                adj_codes[d] = _merge(adj_codes, d, codes_of(row))
    daily = {d: next(iter(v)) for d, v in vals.items() if len(v) == 1 and None not in v}
    conflicts = {d for d, v in vals.items() if len(v) > 1 or None in v}
    if any(c for c in raw_codes.values()):
        return daily, conflicts, raw_codes, "원주가 응답"
    if any(c for c in adj_codes.values()):
        return daily, conflicts, adj_codes, "수정주가 응답(사건 확인 전용)"
    return daily, conflicts, raw_codes, "구분자 없음"


def _merge(seen: dict, d: str, codes: Optional[frozenset]) -> Optional[frozenset]:
    if d in seen and seen[d] != codes:
        return None  # 같은 날 다른 구분자 = 형식 미확인 취급
    return codes


def _int(v: Any) -> Optional[int]:
    s = str(v).replace(",", "").strip()
    return int(s) if _INT.fullmatch(s) else None


def krx_table(cal: list[str], rows: dict) -> dict[str, dict]:
    """봉인 KRX 날짜별 네 가격 · 거래량 · 유효 · 기준가 불연속(True · False · None)."""
    out: dict[str, dict] = {}
    prev_close = None
    for d in cal:
        r = rows.get(d) or {}
        f = [_int(r.get(k)) for k in ("TDD_OPNPRC", "TDD_HGPRC", "TDD_LWPRC")]
        c, chg, v = (
            _int(r.get(k)) for k in ("TDD_CLSPRC", "CMPPREVDD_PRC", "ACC_TRDVOL")
        )
        ohlc = (*f, c)
        valid = None not in ohlc and min(ohlc) > 0
        valid = valid and ohlc[1] >= max(ohlc[0], c) and ohlc[2] <= min(ohlc[0], c)
        gap = None
        if None not in (c, chg, prev_close):
            gap = (c - chg) != prev_close
        out[d] = {"ohlc": list(ohlc), "vol": v, "valid": bool(valid), "gap": gap}
        prev_close = c
    return out


def daily_compare(krx: dict, days: list[str], kd: dict, conflicts: set) -> dict:
    out = {}
    for d in days:
        k, w = krx[d], kd.get(d)
        if d in conflicts or (w is not None and list(w[:4]) != k["ohlc"]):
            st = "불일치"
        elif w is None:
            st = "대조 자료 미확보"
        else:
            st = "일치"
        out[d] = {
            "krx": k["ohlc"],
            "krx_vol": k["vol"],
            "krx_valid": k["valid"],
            "kiwoom": list(w) if w else None,
            "status": st,
        }
    return out


def distribution(krx: dict, days: list[str], codes: dict, resolved: dict) -> dict:
    """날짜별 분배락 상태 — 발생 확인 · 없음 확인 · 미확인 · 공백."""
    meaningful = any(krx[d]["gap"] and 4 in (codes.get(d) or ()) for d in days)
    out = {}
    for d in days:
        gap, c = krx[d]["gap"], codes.get(d, "행 없음")
        if gap is None:
            st, why = "미확인", "기준가 계산 불가"
        elif c == "행 없음":
            st, why = (
                ("미확인", "불연속일 · 키움 행 없음")
                if gap
                else ("공백", "키움 행 없음")
            )
        elif c is None:
            st, why = (
                ("미확인", "불연속일 · 수정구분자 형식 미확인")
                if gap
                else ("공백", "수정구분자 칸 없음 · 형식 미확인")
            )
        elif c - {4}:
            st, why = "미확인", f"수정구분자 {sorted(c)}"
        elif gap and 4 in c:
            st, why = "교차대조 확인", ""
        elif gap or 4 in c:
            st, why = "미확인", "불연속일 · 구분자 4 어긋남"
        elif meaningful:
            st, why = "없음 확인", ""
        else:
            st, why = "공백", "수정구분자 의미 미확인"
        if st in ("미확인", "공백") and d in resolved:
            st, why = resolved[d], "KIND 공시(결의 파일)"
        out[d] = {"gap": gap, "codes": sorted(c) if isinstance(c, frozenset) else c}
        out[d].update(status=st, why=why)
    return {"meaningful": meaningful, "dates": out}


def window(days: list[str], dist: dict) -> dict:
    sts = [(d, dist[d]["status"]) for d in days]
    if any(s in EVENT for _, s in sts):
        return {"status": "분배락", "why": [d for d, s in sts if s in EVENT]}
    bad = [f"{d} {s}" for d, s in sts if s not in NONE]
    return (
        {"status": "미확인", "why": bad} if bad else {"status": "사건 없음", "why": []}
    )


def minute_bars(chs: dict) -> tuple[dict, set, set, dict]:
    """1분봉(원주가 · 069500 · 1분) 날짜별 시각 → 값 · 충돌 날짜 · 연속조회 완료 날짜 · 같은 값 중복 수."""
    bars: dict[str, dict] = {}
    conflicts, complete, dups = set(), set(), {}
    for ch in chs.values():
        if not _raw_price(ch, True) or not ch["rows"]:
            continue
        low = min(s for s, _ in ch["rows"])[:8]
        for stamp, row in ch["rows"]:
            d, t, b = F.iso(stamp[:8]), stamp[8:], bar_of(row)
            day = bars.setdefault(d, {})
            if t in day:
                if day[t] == b:
                    dups[d] = dups.get(d, 0) + 1
                else:
                    conflicts.add(d)
            day[t] = b
            if stamp[:8] > low:
                complete.add(d)
    return bars, conflicts, complete, dups


def minute_day(d, bars, conflicts, complete, ref, kvol) -> dict:
    day = bars.get(d) or {}
    if not day:
        return {"status": "자료 없음", "why": ["받은 봉 없음"], "bars": 0}
    ts = sorted(day)
    good = [day[t] for t in ts if day[t] is not None]
    why = []
    if d in conflicts:
        why.append("같은 시각 다른 값")
    if d not in complete:
        why.append("연속조회가 그날 앞 날짜까지 내려가지 않음")
    out_t = [t for t in ts if not SESSION[0] <= t <= SESSION[1]]
    if out_t:
        why.append(f"09:00 ~ 15:30 밖 봉 {len(out_t)}개")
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
    if kvol is None:
        why.append("키움 일봉 없음(거래량 대조 불가)")
    elif vsum != kvol:
        why.append("봉별 거래량 합 ≠ 키움 일봉 거래량")
    st = "미통과" if why else "완전 대조 통과"
    res = {"status": st, "why": why, "bars": len(ts), "first": ts[0], "last": ts[-1]}
    return {**res, "agg": agg, "vol_sum": vsum, "kiwoom_vol": kvol}


def ordering(day: dict) -> list[dict]:
    """12/4 두 차수 — 닿음 · 엄격별 최초 매수 조건 봉과 그 뒤 처음 매도 조건 봉의 시각."""
    ts = [t for t in sorted(day) if day[t] is not None]
    out = []
    for n, (buy, sell) in enumerate(TRANCHES, 1):
        for mode, strict in (("닿음", False), ("엄격", True)):
            hit_b = [t for t in ts if (day[t][2] < buy if strict else day[t][2] <= buy)]
            row = {"차수": n, "매수선": buy, "매도선": sell, "방식": mode}
            if not hit_b:
                out.append(
                    {
                        **row,
                        "매수 조건": None,
                        "같은 봉 매도 조건": None,
                        "뒤 매도": None,
                    }
                )
                continue
            b0 = hit_b[0]

            def sold(t: str) -> bool:
                return day[t][1] > sell if strict else day[t][1] >= sell

            later = [t for t in ts if t > b0 and sold(t)]
            row.update({"매수 조건": b0, "같은 봉 매도 조건": sold(b0)})
            out.append({**row, "뒤 매도": later[0] if later else None})
    return out


def stages(weeks: list[dict], dcmp: dict, wins: dict, mdays: dict) -> list[dict]:
    rows = []
    for w in weeks:
        span = [w["j"]] + w["days"]
        sts = [dcmp[d]["status"] for d in span]
        s1 = all(dcmp[d]["krx_valid"] for d in span)
        if all(s == "일치" for s in sts):
            x = "일치"
        else:
            x = "불일치" if "불일치" in sts else "대조 자료 미확보"
        s2 = s1 and x != "불일치"
        s3 = s2 and wins[w["j"]]["status"] == "사건 없음"
        row = {"j": w["j"], "regime": w["regime"], "s1": s1, "x": x, "s2": s2}
        row.update(single=s2 and x == "대조 자료 미확보", dist=wins[w["j"]]["status"])
        row["s3"] = s3
        if w["regime"] == "box":
            full = [d for d in w["days"] if mdays[d]["status"] == "완전 대조 통과"]
            row.update(min_days=len(full), all10=len(full) == 10)
            row["s4"] = s3 and len(full) == 10
        rows.append(row)
    return rows


def counts(rows: list[dict], mdays: dict, box_days: list[str]) -> dict:
    out: dict[str, Any] = {}
    for g in ("rebound", "up", "box", "defer", "all"):
        rs = [r for r in rows if g == "all" or r["regime"] == g]
        c = {"n": len(rs)}
        for k in ("s1", "s2", "single", "s3"):
            c[k] = sum(r[k] for r in rs)
        for x in ("일치", "불일치", "대조 자료 미확보"):
            c[f"x_{x}"] = sum(r["x"] == x for r in rs)
        for x in ("사건 없음", "분배락", "미확인"):
            c[f"dist_{x}"] = sum(r["dist"] == x for r in rs)
        if g == "box":
            c["s4"], c["all10"] = sum(r["s4"] for r in rs), sum(r["all10"] for r in rs)
        out[g] = c
    box = [r for r in rows if r["regime"] == "box"]
    out["box_period"] = {
        p: {
            k: sum(r[k] for r in box if (r["j"] < "2024-01-01") == (p == "pre2024"))
            for k in ("s2", "s3", "s4", "all10")
        }
        for p in ("pre2024", "post2024")
    }
    st = [mdays[d]["status"] for d in box_days]
    out["minute"] = {s: st.count(s) for s in ("완전 대조 통과", "미통과", "자료 없음")}
    out["minute"]["target"] = len(box_days)
    s3b, s4b = out["box"]["s3"], out["box"]["s4"]
    if out["all"]["s3"] == 0:
        out["category"] = 3
    else:
        out["category"] = 1 if s3b >= 1 and s4b == s3b else 2
    return out


def recent(kd: dict, conflicts: set, mrows: dict, ex: dict, days: list) -> list[dict]:
    """최근 대조일 — 키움 원주가 일봉 ↔ POC8-01 잠금 사본(FDR) · 원가격 근거 범위 표시."""
    out = []
    for d in days:
        w, m = (None if d in conflicts else kd.get(d)), mrows.get(d)
        raw = ex["raw_from"] <= d <= ex["raw_through"]
        row = {"date": d, "kiwoom": list(w[:4]) if w else None, "lock": m}
        row["lock_basis"] = (
            "원가격 근거 범위(POC7-16)" if raw else "근거 범위 밖(조정값 가능)"
        )
        if w is None or m is None:
            row["status"] = "대조 자료 미확보"
        else:
            row["status"] = "같음" if list(w[:4]) == m else "다름"
        out.append(row)
    return out


def _reason(r: dict) -> str:
    if not r["s1"]:
        return "KRX 원가격 무효"
    if not r["s2"]:
        return "독립 대조 불일치"
    if r["dist"] != "사건 없음":
        return f"창 안 {r['dist']}"
    return "⑤ 통과" if r["all10"] else "분봉 완전 대조 미통과 날 있음"


def sources(plan, dcmp, kd, mdays, bars, meta) -> list[dict]:
    rng = sorted(dcmp)
    have = [d for d in rng if dcmp[d]["kiwoom"] is not None]
    miss = [d for d in rng if dcmp[d]["status"] == "대조 자료 미확보"]
    got = [d for d in plan["box"]["days"] if mdays[d]["bars"]]
    ok = [d for d in plan["box"]["days"] if mdays[d]["status"] == "완전 대조 통과"]
    stops = "; ".join(s["reason"] for s in meta.get("stops", [])) or "없음"
    every = sorted(bars)
    return [
        {
            "출처": "봉인 KRX 일봉(krx_etf_universe_v1)",
            "요청 기간": f"{rng[0]} ~ {rng[-1]}",
            "실제 확보": f"{rng[0]} ~ {rng[-1]}(기존 봉인 · 다시 받지 않음)",
            "정상": sum(dcmp[d]["krx_valid"] for d in rng),
            "누락 거래일": sum(not dcmp[d]["krx_valid"] for d in rng),
            "장중 해상도": "없음(일봉)",
            "가격 종류": "원가격 네 가격 · 거래량",
            "권한/비용": "기존 보유 · 0원",
            "중단 이유": "해당 없음",
        },
        {
            "출처": "키움 ka11081 원주가 일봉",
            "요청 기간": f"{plan['daily']['stop']} ~ {plan['daily']['base']}",
            "실제 확보": f"{min(kd)} ~ {max(kd)}" if kd else "없음",
            "정상": len(have),
            "누락 거래일": len(miss),
            "장중 해상도": "없음(일봉)",
            "가격 종류": "원주가(0) 정규장",
            "권한/비용": "기존 앱키 · 0원",
            "중단 이유": stops,
        },
        {
            "출처": "키움 ka11080 원주가 1분봉",
            "요청 기간": f"박스 {len(plan['box']['days'])}거래일 + 확인일",
            "실제 확보": (
                f"{every[0]} ~ {every[-1]}({len(every)}일)" if every else "없음"
            ),
            "정상": len(ok),
            "누락 거래일": len(plan["box"]["days"]) - len(got),
            "장중 해상도": "1분",
            "가격 종류": "원주가(0) 정규장",
            "권한/비용": "기존 앱키 · 0원",
            "중단 이유": stops,
        },
    ]


def first_page(plan, cnt, rows, srcs, dist, order, rec, m1204) -> dict:
    box = [r for r in rows if r["regime"] == "box"]
    reasons: dict[str, int] = {}
    for r in box:
        reasons[_reason(r)] = reasons.get(_reason(r), 0) + 1
    gaps = [
        d for d, x in dist["dates"].items() if x["gap"] and x["status"] not in EVENT
    ]
    blank = [d for d, x in dist["dates"].items() if x["status"] == "공백"]
    seen = [d for d, x in dist["dates"].items() if x["codes"] != "행 없음"]
    text = {
        1: "(1) 장중 비교 입력 준비",
        2: "(2) 일봉 · 분배락 자료 또는 일부 장중 창만 확보",
        3: "(3) 필요한 자료 부족",
    }
    m = cnt["minute"]
    return {
        "category": cnt["category"],
        "category_text": text[cnt["category"]],
        "sources": srcs,
        "stages": {g: cnt[g] for g in ("rebound", "up", "box", "defer", "all")},
        "box_period": cnt["box_period"],
        "box_reasons": dict(sorted(reasons.items())),
        "minute_harvest": {
            "target_days": m["target"],
            "received_days": m["target"] - m["자료 없음"],
            "passed_days": m["완전 대조 통과"],
            "box_windows_all10": cnt["box"]["all10"],
            "s4_box": cnt["box"]["s4"],
        },
        "distribution": {
            "meaningful": dist["meaningful"],
            "checked": [seen[0], seen[-1]] if seen else None,
            "unresolved_gap_days": gaps,
            "blank_days": len(blank),
            "event_days": [d for d, x in dist["dates"].items() if x["status"] in EVENT],
        },
        "ordering_1204": {"minute_status": m1204, "rows": order},
        "recent": rec,
        "notes": [
            "어느 구분도 공식 수익 비교 · 운영 채택 PASS 가 아니다.",
            "자료가 없어 못 한 비교를 전략 실패 · 효과 미관측으로 쓰지 않는다.",
            "분봉 대조는 거래 자료 완전성 확인이며 체결 · 한 봉 안 가격 순서 증명이 아니다.",
            F.RETRO,
        ],
    }


def build(plan, lines, cal, krx_rows, mrows, ex, resolved, meta) -> dict:
    """원자료 줄 · 봉인 · 계획 → 보고 산출물(파일 쓰기는 실행 명령이 한다)."""
    chs = chains(lines)
    kd, kconf, codes, code_src = kiwoom_daily(chs)
    krx = krx_table(cal, krx_rows)
    rng = [d for d in cal if plan["range"][0] <= d <= plan["range"][1]]
    dcmp = daily_compare(krx, rng, kd, kconf)
    dist = distribution(krx, rng, codes, resolved)
    dist["code_source"] = code_src
    wins = {w["j"]: window(w["days"], dist["dates"]) for w in plan["weeks"]}
    bars, mconf, mcomp, dups = minute_bars(chs)

    def kvol(d):
        return None if d in kconf or d not in kd else kd[d][4]

    mdays = {}
    for d in plan["box"]["days"]:
        ref = krx[d]["ohlc"] if krx[d]["valid"] else None
        mdays[d] = minute_day(d, bars, mconf, mcomp, ref, kvol(d))
    for d in plan["recent"]:
        ref = None if d in kconf or d not in kd else list(kd[d][:4])
        mdays[d] = minute_day(d, bars, mconf, mcomp, ref, kvol(d))
    for d in sorted(set(bars) - set(mdays)):
        ok = d in krx and krx[d]["valid"]
        ref = (
            krx[d]["ohlc"] if ok else (list(kd[d][:4]) if kvol(d) is not None else None)
        )
        mdays[d] = {**minute_day(d, bars, mconf, mcomp, ref, kvol(d)), "target": False}
    for d, n in dups.items():
        mdays[d]["dups"] = n
    rows = stages(plan["weeks"], dcmp, wins, mdays)
    cnt = counts(rows, mdays, plan["box"]["days"])
    last = plan["recent"][-1]
    day = bars.get(last) or {}
    order = ordering(day) if day and last not in mconf else None
    rec = recent(kd, kconf, mrows, ex, plan["recent"])
    srcs = sources(plan, dcmp, kd, mdays, bars, meta)
    m1204 = mdays[last]["status"]
    page = first_page(plan, cnt, rows, srcs, dist, order, rec, m1204)
    norm = [
        {"date": d, "time": t, "bar": list(b) if b else None}
        for d in sorted(bars)
        for t, b in sorted(bars[d].items())
    ]
    return {
        "daily": dcmp,
        "distribution": {**dist, "windows": wins},
        "minute_days": mdays,
        "minute": norm,
        "stages": {"rows": rows, "counts": cnt},
        "result": {"first_page": page, "counts": cnt},
    }


SRC_KEYS = (
    "출처",
    "요청 기간",
    "실제 확보",
    "정상",
    "누락 거래일",
    "장중 해상도",
    "가격 종류",
    "권한/비용",
    "중단 이유",
)
GROUPS = ("rebound", "up", "box", "defer", "all")


def _j(x: Any) -> str:
    return json.dumps(x, ensure_ascii=False, sort_keys=True)


def report_md(res: dict, ident: dict) -> str:
    """결과 첫 장만으로 쓰는 보고서(칸 순서 고정 · 묶음 값은 정렬 JSON — 검산이 따로 다시 쓴다)."""
    p = res["result"]["first_page"]
    out = ["# POC8-03 사팔 백테스트용 과거 시세 확보 · 보고", ""]
    out += [f"- 보고 {ident['report']} · 조회 {ident['fetch']} · {F.RETRO}"]
    out += [f"- **판단 구분: {p['category_text']}**", "", "## 출처별 확보", ""]
    out += ["| " + " | ".join(SRC_KEYS) + " |", "|" + " --- |" * len(SRC_KEYS)]
    out += ["| " + " | ".join(str(r[k]) for k in SRC_KEYS) + " |" for r in p["sources"]]
    out += ["", "## 단계(① KRX 유효 · ③ 연구용 유효 · ④ 창에 사건 없음 · ⑤ 분봉 10일)"]
    out += ["", "| 상황 | 주 | ① | 일치 | 불일치 | 미확보 | ③ | KRX 단일 | ④ | ⑤ |"]
    out += ["|" + " --- |" * 10]
    for g in GROUPS:
        c = p["stages"][g]
        cells = [
            g,
            c["n"],
            c["s1"],
            c["x_일치"],
            c["x_불일치"],
            c["x_대조 자료 미확보"],
        ]
        cells += [c["s2"], c["single"], c["s3"], c.get("s4", "—")]
        out.append("| " + " | ".join(str(x) for x in cells) + " |")
    out += ["", f"- 박스 2024 이전 · 이후: {_j(p['box_period'])}"]
    out += [f"- 박스 사유별: {_j(p['box_reasons'])}"]
    out += [
        f"- 분봉 수집: {_j(p['minute_harvest'])}",
        f"- 분배락: {_j(p['distribution'])}",
    ]
    o = p["ordering_1204"]
    out += ["", "## 12/4 순서 예시", "", f"- 12/4 분봉 상태: {o['minute_status']}"]
    out += [f"- {_j(r)}" for r in o["rows"] or []]
    out += ["", "## 최근 대조일", ""] + [f"- {_j(r)}" for r in p["recent"]]
    return "\n".join(out + ["", "## 주의", ""] + [f"- {n}" for n in p["notes"]]) + "\n"
