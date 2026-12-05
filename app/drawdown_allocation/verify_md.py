"""검산 쪽 보고 글 — report.json 으로 report.md 와 같은 꼴의 글을 따로 쓴 코드(실행 쪽 report 를 부르지 않음).

바이트가 같아야 보고 글이 보고 값과 맞는 것으로 본다(표 열 · 숫자 꼴 · 사유 글 · 경로 순서까지).
"""

from __future__ import annotations

from typing import Any

from app.drawdown_allocation import verify_calc as VC

WAYS = ("hold", "fixed", "signal")
NAME = {"hold": "계속 보유", "fixed": "고정 비중", "signal": "신호 대응"}
COST = {"cost0": "0bp", "cost20": "20bp", "cost40": "40bp"}
T = {
    "t1": "T1 고정 비중 대비 최대낙폭 개선 ≥ +3.00%p",
    "t2": "T2 고정 비중 대비 연복리 차이 ≥ −0.50%p",
    "t3": "T3 계속 보유 대비 연복리 차이 ≥ −1.50%p",
    "t4": "T4 계속 보유 대비 최대낙폭 개선 > 0%p",
    "t5": "T5 실제 평균 ETF 비중 차이(절댓값 · 20bp) ≤ 5.00%p",
}
SKIP = "계산하지 않음(판정 불가 · 자료 결측)"
BASE, CHECK = VC.LIT["base"], VC.LIT["check"]


def pct(x: float) -> str:
    return "{:.2f}%".format(100 * x)


def pts(x: float) -> str:
    return "{:+.2f}%p".format(100 * x)


def when(x: Any) -> str:
    return {None: "없음", "start": "2021-01-04 시가 전"}.get(x, x)


def tr(*cells: Any) -> str:
    return "| {} |".format(" | ".join(map(str, cells)))


def head(*names: str) -> list[str]:
    return [tr(*names), tr(*(["---"] * len(names)))]


def reason(c: str) -> str:
    if c == "no_complete_case":
        return "완결 사례 0건(실제 50% 감축 + 100% 복귀 체결 · M9)"
    if c in T:
        return T[c] + " 미달(20bp)"
    if ":" in c:
        a, b = c.split(":")
        return "{} 미달({})".format(T[b], COST[a])
    return c


def table(m: dict, x: dict) -> list[str]:
    out = head(
        "경로",
        "비용 후 연복리",
        "최대낙폭",
        "평균 실제 ETF 비중",
        "거래 수",
        "비용 합(원금 대비)",
        "끝 가치",
    )
    for w in WAYS:
        r = m[w]
        out.append(tr(NAME[w], pct(r["cagr"]), pct(r["mdd"]), pct(r["weight"]), r["trades"],
                      "{:.3f}%".format(100 * r["fees"]), "{:.4f}".format(r["end"])))  # fmt: skip
    out.append(
        tr(
            "신호 − 고정",
            pts(x["cagr_fix"]),
            "개선 " + pts(x["mdd_gain_fix"]),
            pts(x["expo"]),
            "",
            "",
            "",
        )
    )
    out.append(tr("신호 − 보유", pts(x["cagr_hold"]), "개선 " + pts(x["mdd_gain_hold"]),
                  pts(m["signal"]["weight"] - m["hold"]["weight"]), "", "", ""))  # fmt: skip
    return out


def conds(x: dict, c: dict) -> list[str]:
    word = ("미달", "충족")
    src = (
        ("t1", "mdd_gain_fix"),
        ("t2", "cagr_fix"),
        ("t3", "cagr_hold"),
        ("t4", "mdd_gain_hold"),
    )
    out = head("조건", "20bp 값", "20bp", "40bp 값", "40bp")
    for t, key in src:
        out.append(
            tr(
                T[t],
                pts(x[BASE][key]),
                word[c[BASE][t]],
                pts(x[CHECK][key]),
                word[c[CHECK][t]],
            )
        )
    out.append(tr(T["t5"], pts(abs(x[BASE]["expo"])), word[c[BASE]["t5"]], "—", "—"))
    return out


def years(ys: dict) -> list[str]:
    out = head(
        "해",
        "기간",
        "보유 수익",
        "고정 수익",
        "신호 수익",
        "보유 낙폭",
        "고정 낙폭",
        "신호 낙폭",
    )
    for a, b, c in zip(*(ys[w] for w in WAYS)):
        span = a["first"] + " ~ " + a["last"]
        rets = [pct(z["ret"]) for z in (a, b, c)]
        falls = [pct(z["mdd"]) for z in (a, b, c)]
        out.append(tr(a["year"], span, *rets, *falls))
    return out


def wins(ws: list) -> list[str]:
    out = head(
        "기준 경로",
        "고점",
        "저점",
        "회복",
        "그 경로 최대낙폭",
        "보유 변화",
        "고정 변화",
        "신호 변화",
    )
    for w in ws:
        rec = when(w["recovery"]) if w["recovery"] is not None else "미회복"
        out.append(tr(NAME[w["path"]], when(w["peak"]), when(w["trough"]), rec, pct(w["mdd"]),
                      *(pct(w["change"][q]) for q in WAYS)))  # fmt: skip
    return out


def fills(fs: list) -> str:
    kind = {"defense": "감축", "early": "조기", "invalid": "무효화", "confirm": "복귀"}
    kind["carry"] = "첫 시가 승계 조정"
    tail = {"span": "", "prep": " · 준비 구간 체결", "none": " · 체결 없음"}
    tail["inherit"] = " · 승계 체결(거래 없음)"
    return "<br>".join(
        "{} {} → {} {:g}%{}".format(kind[a], b or "—", c or "—", w * 100, tail[z])
        for a, b, c, w, z in fs
    )


def cases(cs: list) -> list[str]:
    out = head(
        "S",
        "이월",
        "60일 고점",
        "저점",
        "체결(신호일 → 체결일 · 목표)",
        "S → 확인 신호(거래일)",
        "사례 중 방어 사건 · 보류",
        "100% 때 방어",
        "완결",
        "상태",
        "보유 · 고정 · 신호 변화(20bp · 참고)",
    )
    state = {
        "back": "복귀",
        "open": "미완료(마지막 상태)",
        "last_day": "마지막 날 확인 신호(체결 없음)",
    }
    for c in cs:
        n = c["days_to_confirm"]
        gap = "—" if n is None else str(n) + (" (60 초과)" if c["over60"] else "")
        full = (
            "—"
            if c["on_at_full"] is None
            else ("충족" if c["on_at_full"] else "미충족")
        )
        ch = (
            "—"
            if c["change"] is None
            else " · ".join(pct(c["change"][w]) for w in WAYS)
        )
        yes = {True: "예", False: "아니오"}
        out.append(tr(c["s"], yes[c["carried"]], "{:.2f}({})".format(c["peak"], c["peak_day"]),
                      "{:.2f}({})".format(c["low"], c["low_day"]), fills(c["fills"]), gap,
                      "{}건 · 보류 {}건".format(len(c["events"]), len(c["held"])), full,
                      yes[c["complete"]], state[c["status"]], ch))  # fmt: skip
    return out


def data(r: dict) -> list[str]:
    k = r["counts"]["data"]["kospi"]
    ax = r["counts"]["data"]["axis"]
    pr = r["counts"]["prep"]
    cf = r["counts"]["confirm"]
    a, b = pr["data"], cf["data"]
    w = r["w_fix"]
    tr_n = "—" if pr["trades"] is None else pr["trades"]
    fixw = (
        "정할 수 없음"
        if w is None
        else "{:.4f}%(`{!r}` · 체결은 전체 정밀도 값)".format(w * 100, w)
    )
    return [
        "- 코스피 사본: `{}` · sha256 `{}` · 사용 {}행({} ~ {})".format(
            k["source"], k["source_sha256"], k["used_rows"], k["used_first"], k["used_last"]),
        "- 공통 축: {} ~ {} · {}거래일 · 첫 판단 가능일 {}".format(
            ax["common_first"], ax["last"], ax["common_days"], ax["first_eligible"]),
        "- 준비 구간: {} ~ {} · {}일 · 종가 {} · 시가 {}/{} · 연결 구간 {}".format(
            a["first"], a["last"], a["days"], a["close_ok"], a["open_ok"], a["open_days"],
            a["segments"]),
        "  - 연속 규칙 재생: 사례 {}건 · 체결 {}회 · 끝 상태 {} · 첫 시가 목표 {:g}%".format(
            len(pr["cases"]), tr_n, pr["end_state"], pr["first_open_target"] * 100),
        "  - 고정 목표 비중: " + fixw,
        "- 확인 구간: {} ~ {} · {}일 · 종가 {} · 시가 {}/{} · 연결 구간 {} · "
        "월 첫 거래일 {}개 · 달력일 {} · 연수 {:.4f}".format(
            b["first"], b["last"], b["days"], b["close_ok"], b["open_ok"], b["open_days"],
            b["segments"], cf["months"], cf["calendar_days"], cf["years"]),
        "- 결측: " + (" · ".join(r["missing"]) if r["missing"] else "없음"),
    ]  # fmt: skip


def report_text(r: dict) -> str:
    j, inh = r["judge"], r["inherit"]
    sm, x = r["summary"], r["diffs"]
    out = ["# POC7-11 급락 신호 비중 조절과 고정 비중 비교 — 공식 실행 보고", ""]
    out.append(
        "- 잠금 `{}` · 실행 `{}` · 기록 시각 {}".format(
            r["lock"], r["run"], r["created_at"]
        )
    )
    out += ["- 가격: " + r["note"], "- 이용 시각: " + r["availability"]]
    out += ["- 채택: " + r["adoption"], ""]
    out += ["## 1. 판정", "", "**{}**".format(j["label"]), ""]
    out += ["- " + reason(c) for c in j["why"]] if j["why"] else ["- 미달 조건 없음"]
    out.append(
        "- 경계 근접(기준과 차이 1e-12 안): "
        + (" · ".join(j["boundary"]) if j["boundary"] else "없음")
    )
    out.append("- 완결 사례(M9): {}건".format(r["complete"]))
    out += [
        "- 노출이 허용 범위 안이라는 사실만으로 차이 전체를 시점 선택의 효과로 해석하지 않는다.",
        "",
    ]
    out += ["## 2. 세 경로(편도 20bp)", ""]
    if sm is None:
        out += [SKIP, ""]
    else:
        out += table(sm[BASE], x[BASE])
        fw, sw = sm[BASE]["fixed"]["weight"], sm[BASE]["signal"]["weight"]
        note = "- 잠근 목표 비중(준비 구간): {:.4f}% · ".format(r["w_fix"] * 100)
        note += "확인 구간 고정 비중 실제 평균 {} · 신호 대응 실제 평균 {}".format(
            pct(fw), pct(sw)
        )
        out += ["", note, ""]
    first = "- 신호 대응 첫 시가: 승계 목표 {:g}% · ".format(inh["target"] * 100)
    first += "첫 시가 거래 있음" if inh["traded"] else "첫 시가 거래 없음"
    if inh["signal_at_first_open"]:
        first += " · 준비 구간 마지막 종가 신호"
    out += [first, "", "## 3. 판정 조건", ""]
    out += [SKIP] if sm is None else conds(x, r["conds"])
    out += ["", "## 4. 비용 민감도", ""]
    for cost in ("cost0", "cost40"):
        out += ["### " + COST[cost], ""]
        out += [SKIP] if sm is None else table(sm[cost], x[cost])
        out.append("")
    out += ["## 5. 해별(20bp · 2026 은 09-21 까지 관찰값)", ""]
    out += [SKIP] if r["years"] is None else years(r["years"])
    out += ["", "## 6. 가장 큰 하락 구간(20bp)", ""]
    out += [SKIP] if r["windows"] is None else wins(r["windows"])
    out += ["", "## 7. 사례(확인 구간 · 완결 {}건)".format(r["complete"]), ""]
    out += cases(r["cases"]) if r["cases"] else ["사례 없음"]
    out += ["", "## 8. 자료 · 분모", ""]
    out += data(r)
    return "\n".join(out) + "\n"
