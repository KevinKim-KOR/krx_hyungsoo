"""report.md — 판정 · 세 경로 첫 장 표 · 조건 · 비용 민감도 · 해별 · 하락 구간 · 사례표 · 자료(PLAN §3-6 · §3-7).

검산(verify_md)은 같은 꼴의 글을 따로 쓴 코드로 만들어 바이트를 대조한다.
"""

from __future__ import annotations

from typing import Any, Optional

from app.drawdown_allocation.protocol import (
    BASE,
    CHECK,
    COND_NAMES,
    CONDS,
    COSTS,
    PATH_NAMES,
    PATHS,
)

COST_NAMES = {"cost0": "0bp", "cost20": "20bp", "cost40": "40bp"}
KIND = {
    "defense": "감축",
    "early": "조기",
    "invalid": "무효화",
    "confirm": "복귀",
    "carry": "첫 시가 승계 조정",
}
STATUS = {
    "back": "복귀",
    "open": "미완료(마지막 상태)",
    "last_day": "마지막 날 확인 신호(체결 없음)",
}
WHERE = {
    "span": "",
    "prep": " · 준비 구간 체결",
    "none": " · 체결 없음",
    "inherit": " · 승계 체결(거래 없음)",
}
NO_CALC = "계산하지 않음(판정 불가 · 자료 결측)"


def _pc(v: float) -> str:
    return f"{v * 100:.2f}%"


def _pp(v: float) -> str:
    return f"{v * 100:+.2f}%p"


def _day(v: Optional[str]) -> str:
    if v is None:
        return "없음"
    return "2021-01-04 시가 전" if v == "start" else v


def _row(cells: list[Any]) -> str:
    return "| " + " | ".join(str(c) for c in cells) + " |"


def _why(code: str) -> str:
    if code == "no_complete_case":
        return "완결 사례 0건(실제 50% 감축 + 100% 복귀 체결 · M9)"
    if code in COND_NAMES:
        return f"{COND_NAMES[code]} 미달(20bp)"
    if ":" in code:
        cost, c = code.split(":")
        return f"{COND_NAMES[c]} 미달({COST_NAMES[cost]})"
    return code


def _paths(sm: dict[str, Any], df: dict[str, Any]) -> list[str]:
    out = [
        _row(["경로", "비용 후 연복리", "최대낙폭", "평균 실제 ETF 비중", "거래 수", "비용 합(원금 대비)", "끝 가치"]),
        _row(["---"] * 7),
    ]  # fmt: skip
    for p in PATHS:
        m = sm[p]
        out.append(
            _row([PATH_NAMES[p], _pc(m["cagr"]), _pc(m["mdd"]), _pc(m["weight"]),
                  m["trades"], f"{m['fees'] * 100:.3f}%", f"{m['end']:.4f}"])
        )  # fmt: skip
    out.append(
        _row(["신호 − 고정", _pp(df["cagr_fix"]), f"개선 {_pp(df['mdd_gain_fix'])}",
              _pp(df["expo"]), "", "", ""])
    )  # fmt: skip
    out.append(
        _row(["신호 − 보유", _pp(df["cagr_hold"]), f"개선 {_pp(df['mdd_gain_hold'])}",
              _pp(sm["signal"]["weight"] - sm["hold"]["weight"]), "", "", ""])
    )  # fmt: skip
    return out


def _conds(df: dict[str, Any], cd: dict[str, Any]) -> list[str]:
    key = {
        "t1": "mdd_gain_fix",
        "t2": "cagr_fix",
        "t3": "cagr_hold",
        "t4": "mdd_gain_hold",
    }
    ok = {True: "충족", False: "미달"}
    out = [_row(["조건", "20bp 값", "20bp", "40bp 값", "40bp"]), _row(["---"] * 5)]
    for c in CONDS:
        out.append(
            _row([COND_NAMES[c], _pp(df[BASE][key[c]]), ok[cd[BASE][c]],
                  _pp(df[CHECK][key[c]]), ok[cd[CHECK][c]]])
        )  # fmt: skip
    out.append(
        _row(
            [COND_NAMES["t5"], _pp(abs(df[BASE]["expo"])), ok[cd[BASE]["t5"]], "—", "—"]
        )
    )
    return out


def _years(ys: dict[str, list]) -> list[str]:
    out = [
        _row(["해", "기간", "보유 수익", "고정 수익", "신호 수익", "보유 낙폭", "고정 낙폭", "신호 낙폭"]),
        _row(["---"] * 8),
    ]  # fmt: skip
    for i, y in enumerate(ys["hold"]):
        r = [ys[p][i] for p in PATHS]
        out.append(
            _row([y["year"], f"{y['first']} ~ {y['last']}", *[_pc(x["ret"]) for x in r],
                  *[_pc(x["mdd"]) for x in r]])
        )  # fmt: skip
    return out


def _windows(ws: list[dict]) -> list[str]:
    out = [
        _row(["기준 경로", "고점", "저점", "회복", "그 경로 최대낙폭", "보유 변화", "고정 변화", "신호 변화"]),
        _row(["---"] * 8),
    ]  # fmt: skip
    for w in ws:
        out.append(
            _row([PATH_NAMES[w["path"]], _day(w["peak"]), _day(w["trough"]),
                  _day(w["recovery"]) if w["recovery"] else "미회복", _pc(w["mdd"]),
                  *[_pc(w["change"][q]) for q in PATHS]])
        )  # fmt: skip
    return out


def _fills(fs: list[list]) -> str:
    parts = []
    for kind, sig, fill, w, where in fs:
        parts.append(
            f"{KIND[kind]} {sig if sig else '—'} → {fill if fill else '—'} "
            f"{w * 100:g}%{WHERE[where]}"
        )
    return "<br>".join(parts)


def _cases(cs: list[dict]) -> list[str]:
    out = [
        _row(["S", "이월", "60일 고점", "저점", "체결(신호일 → 체결일 · 목표)", "S → 확인 신호(거래일)",
              "사례 중 방어 사건 · 보류", "100% 때 방어", "완결", "상태", "보유 · 고정 · 신호 변화(20bp · 참고)"]),
        _row(["---"] * 11),
    ]  # fmt: skip
    for c in cs:
        days = c["days_to_confirm"]
        span = "—" if days is None else f"{days}{' (60 초과)' if c['over60'] else ''}"
        on = {True: "충족", False: "미충족", None: "—"}[c["on_at_full"]]
        ev = f"{len(c['events'])}건 · 보류 {len(c['held'])}건"
        ch = (
            "—"
            if c["change"] is None
            else " · ".join(_pc(c["change"][p]) for p in PATHS)
        )
        out.append(
            _row([c["s"], "예" if c["carried"] else "아니오",
                  f"{c['peak']:.2f}({c['peak_day']})", f"{c['low']:.2f}({c['low_day']})",
                  _fills(c["fills"]), span, ev, on, "예" if c["complete"] else "아니오",
                  STATUS[c["status"]], ch])
        )  # fmt: skip
    return out


def _data(rep: dict[str, Any]) -> list[str]:
    cnt = rep["counts"]
    k, ax = cnt["data"]["kospi"], cnt["data"]["axis"]
    p, c = cnt["prep"], cnt["confirm"]
    pd, cdat = p["data"], c["data"]
    w = rep["w_fix"]
    out = [
        f"- 코스피 사본: `{k['source']}` · sha256 `{k['source_sha256']}` · 사용 {k['used_rows']}행"
        f"({k['used_first']} ~ {k['used_last']})",
        f"- 공통 축: {ax['common_first']} ~ {ax['last']} · {ax['common_days']}거래일 · "
        f"첫 판단 가능일 {ax['first_eligible']}",
        f"- 준비 구간: {pd['first']} ~ {pd['last']} · {pd['days']}일 · 종가 {pd['close_ok']} · "
        f"시가 {pd['open_ok']}/{pd['open_days']} · 연결 구간 {pd['segments']}",
        f"  - 연속 규칙 재생: 사례 {len(p['cases'])}건 · "
        f"체결 {p['trades'] if p['trades'] is not None else '—'}회 · "
        f"끝 상태 {p['end_state']} · 첫 시가 목표 {p['first_open_target'] * 100:g}%",
        "  - 고정 목표 비중: "
        + (
            "정할 수 없음"
            if w is None
            else f"{w * 100:.4f}%(`{w!r}` · 체결은 전체 정밀도 값)"
        ),
        f"- 확인 구간: {cdat['first']} ~ {cdat['last']} · {cdat['days']}일 · 종가 {cdat['close_ok']} · "
        f"시가 {cdat['open_ok']}/{cdat['open_days']} · 연결 구간 {cdat['segments']} · "
        f"월 첫 거래일 {c['months']}개 · "
        f"달력일 {c['calendar_days']} · 연수 {c['years']:.4f}",
        "- 결측: " + ("없음" if not rep["missing"] else " · ".join(rep["missing"])),
    ]
    return out


def report_md(rep: dict[str, Any]) -> str:
    j = rep["judge"]
    inh = rep["inherit"]
    lines = [
        "# POC7-11 급락 신호 비중 조절과 고정 비중 비교 — 공식 실행 보고",
        "",
        f"- 잠금 `{rep['lock']}` · 실행 `{rep['run']}` · 기록 시각 {rep['created_at']}",
        f"- 가격: {rep['note']}",
        f"- 이용 시각: {rep['availability']}",
        f"- 채택: {rep['adoption']}",
        "",
        "## 1. 판정",
        "",
        f"**{j['label']}**",
        "",
    ]
    lines += [f"- {_why(w)}" for w in j["why"]] or ["- 미달 조건 없음"]
    lines += [
        "- 경계 근접(기준과 차이 1e-12 안): "
        + ("없음" if not j["boundary"] else " · ".join(j["boundary"])),
        f"- 완결 사례(M9): {rep['complete']}건",
        "- 노출이 허용 범위 안이라는 사실만으로 차이 전체를 시점 선택의 효과로 해석하지 않는다.",
        "",
        "## 2. 세 경로(편도 20bp)",
        "",
    ]
    sm, df = rep["summary"], rep["diffs"]
    if sm is None:
        lines += [NO_CALC, ""]
    else:
        lines += _paths(sm[BASE], df[BASE])
        lines += [
            "",
            f"- 잠근 목표 비중(준비 구간): {rep['w_fix'] * 100:.4f}% · 확인 구간 고정 비중 실제 평균 "
            f"{_pc(sm[BASE]['fixed']['weight'])} · 신호 대응 실제 평균 {_pc(sm[BASE]['signal']['weight'])}",
            "",
        ]
    lines += [
        f"- 신호 대응 첫 시가: 승계 목표 {inh['target'] * 100:g}% · "
        + ("첫 시가 거래 있음" if inh["traded"] else "첫 시가 거래 없음")
        + (" · 준비 구간 마지막 종가 신호" if inh["signal_at_first_open"] else ""),
        "",
        "## 3. 판정 조건",
        "",
    ]
    lines += [NO_CALC] if sm is None else _conds(df, rep["conds"])
    lines += ["", "## 4. 비용 민감도", ""]
    for cost in COSTS:
        if cost == BASE:
            continue
        lines += [f"### {COST_NAMES[cost]}", ""]
        lines += [NO_CALC] if sm is None else _paths(sm[cost], df[cost])
        lines.append("")
    lines += ["## 5. 해별(20bp · 2026 은 09-21 까지 관찰값)", ""]
    lines += [NO_CALC] if rep["years"] is None else _years(rep["years"])
    lines += ["", "## 6. 가장 큰 하락 구간(20bp)", ""]
    lines += [NO_CALC] if rep["windows"] is None else _windows(rep["windows"])
    lines += ["", f"## 7. 사례(확인 구간 · 완결 {rep['complete']}건)", ""]
    lines += _cases(rep["cases"]) if rep["cases"] else ["사례 없음"]
    lines += ["", "## 8. 자료 · 분모", ""]
    lines += _data(rep)
    return "\n".join(lines) + "\n"
