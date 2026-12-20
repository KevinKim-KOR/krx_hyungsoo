"""POC8-07 검산 쪽 글 — 첫 장(first_page) · 보고서(report.md)를 실행 쪽 report 를 부르지 않고 다시 그린다.

숫자 서식은 분수 반올림(가장 가까운 짝수)으로 따로 낸다 · 음수가 0 으로 반올림되면 '-0.00' 그대로.
"""

from __future__ import annotations

from fractions import Fraction
from typing import Any, Optional

NAME = {
    "weak": "하락장 · 최근 약세",
    "nonweak": "하락장 · 최근 회복 또는 보합",
    "out": "그 외 시장(참고)",
    "check": "자료 확인 필요",
    "high": "많이 오른 범위",
    "small": "소폭 오른 범위",
    "base": "기본 20bp",
    "alt": "대안 결측 20bp",
    "cost40": "기본 40bp",
    "A": "2021 ~ 2023",
    "B": "2024 이후",
}
SEL = {"base": "기존식", "exp": "50:50"}
KIND = {
    "defense": "수익은 시장보다 낮고 낙폭은 얕음",
    "risk": "수익은 시장보다 높고 낙폭은 깊음",
    "defense_only": "수익은 시장과 같고 낙폭만 얕음",
}
WAY = {
    "up": "일관 · 두 기간 모두 회복 또는 보합 쪽이 높음",
    "down": "일관 · 두 기간 모두 약세 쪽이 높음",
    "unconfirmed": "일관성 미확인",
}
GATE = (
    ("sched", "예정 없음"),
    ("common", "공통 80% 미만"),
    ("unknown", "확인 불가 자리 5% 초과"),
    ("dd", "낙폭 공통 80% 미만"),
)
SITS, SELS, PERIODS = ("weak", "nonweak"), ("base", "exp"), ("A", "B")
ALL3 = ("weak", "nonweak", "out")


def _num(x: Any, places: int, sign: str) -> str:
    q = Fraction(x)
    n = round(abs(q) * 10**places)
    head = "-" if q < 0 else sign
    a, b = divmod(n, 10**places)
    return f"{head}{a}.{b:0{places}d}" if places else f"{head}{a}"


def pc(x: Any) -> str:
    return "—" if x is None else _num(Fraction(x) * 100, 2, "+") + "%"


def pp(x: Any) -> str:
    return "—" if x is None else _num(Fraction(x) * 100, 3, "+") + "%p"


def dp(x: Any) -> str:
    return "—" if x is None else _num(Fraction(x) * 100, 2, "") + "%"


def ix(v: Optional[int]) -> str:
    if v is None:
        return "—"
    a, b = divmod(v, 100)
    return f"{a:,}.{b:02d}"


def _clN(g: dict) -> str:
    return "—" if g["cl"] is None else f"{g['cl']['n']}묶음"


def _one(v: dict, g: dict, k: str) -> str:
    t = v["label"] + (f"({KIND[v['kind']]})" if v["kind"] else "")
    imp = None if not g["dd"] else g["dd"]["improve"][k]
    return f"{t}(시장 대비 {pp(g['excess'][k])} · 낙폭 개선 {pp(imp)})"


def _tab1(gs: dict) -> dict:
    head = ["상황", "공통 평가 주 / 예정 주 · 하락 묶음", "KODEX 200 평균 순수익"]
    head += ["기존식 평균 순수익(시장 대비)", "50:50 평균 순수익(시장 대비)"]
    rows = []
    for s in ALL3:
        g = gs[s]["base"]
        row = [
            NAME[s],
            f"{g['common']} / {g['sched']} · {_clN(g)}",
            pc(g["mean"]["kodex"]),
        ]
        rows.append(row + [f"{pc(g['mean'][k])}({pp(g['excess'][k])})" for k in SELS])
    return {"head": head, "rows": rows}


def _tab2(gs: dict) -> dict:
    head = ["상황", "시장보다 앞섬 · 동률 · 뒤짐(기존식 / 50:50)"]
    head += ["평균 최대낙폭 KODEX 200 · 기존식 · 50:50(낙폭 공통 주)", "50:50 − 기존식"]
    rows = []
    for s in ALL3:
        g = gs[s]["base"]
        h = [" · ".join(map(str, g["hits"][k])) for k in SELS]
        dd = [dp(g["dd"]["mean"][k]) for k in ("kodex", "base", "exp")]
        rows.append(
            [NAME[s], " / ".join(h), " · ".join(dd) + f"({g['dd']['n']}주)", pp(g["d"])]
        )
    return {"head": head, "rows": rows}


def _ends(c: Optional[list]) -> str:
    return "—" if c is None else f"{c[0]}({c[1]}주 · {pp(c[2])})"


def _tab3(gs: dict) -> dict:
    head = ["상황 · 식", NAME["A"], NAME["B"], "묶음 동일 가중", "양수 · 0 · 음수 묶음"]
    head.append("최고 · 최저 묶음(묶음 ID · 유효 주 · 평균 초과수익)")
    rows = []
    for s in SITS:
        g = gs[s]["base"]
        c = g["cl"]
        for k in SELS:
            sg = c["sign"][k]
            tail = ""
            if c["n"] and sg[0] == c["n"]:
                tail = " · 모두 양수"
            if c["n"] and sg[2] == c["n"] and not tail:
                tail = " · 모두 음수"
            per = [
                f"{pp(g['period'][p]['excess'][k])}({g['period'][p]['n']}주)"
                for p in PERIODS
            ]
            ends = f"{_ends(c['best'][k])} · {_ends(c['worst'][k])}{tail}"
            rows.append(
                [
                    f"{NAME[s]} · {SEL[k]}",
                    *per,
                    pp(c["eq"][k]),
                    " · ".join(map(str, sg)),
                    ends,
                ]
            )
    return {"head": head, "rows": rows}


def _tab4(df: dict) -> dict:
    rows = []
    for k in SELS:
        rows.append(
            [
                SEL[k],
                pp(df[k]["all"]),
                pp(df[k]["A"]),
                pp(df[k]["B"]),
                WAY[df[k]["status"]],
            ]
        )
    return {"head": ["식", "전체", NAME["A"], NAME["B"], "방향"], "rows": rows}


def first_page(res: dict) -> dict[str, Any]:
    hg, vd, df = res["groups"]["high"], res["verdicts"], res["diff"]
    lead = []
    for s in SITS:
        g = hg[s]["base"]
        both = [f"{SEL[k]} = {_one(vd[s][k], g, k)}" for k in SELS]
        lead.append(f"{NAME[s]}(공통 {g['common']}주 · {_clN(g)}): " + " · ".join(both))
    ways = []
    for k in SELS:
        x = df[k]
        ways.append(
            f"{SEL[k]} = {WAY[x['status']]}({NAME['A']} {pp(x['A'])} · {NAME['B']} {pp(x['B'])})"
        )
    lead.append(
        "상황 차이(회복 또는 보합 − 약세 · 시장 대비) 방향: "
        + " · ".join(ways)
        + " — 같은 방향이어도 상황별 매매 정책 효용 검증 아님"
    )
    lead.append(
        "운영 미채택 · 새 매수 지시 · 확률 · 선별식 아님 · 좋은 결과는 후속 전향 확인 후보로만 보관 · "
        "50:50 의 시장 대비 이점만으로 기존 선별식을 대체하지 않음"
    )
    sp = res["span"]
    notes = [
        f"POC7-05 예정 {sp['n']}주(J {sp['first']} ~ {sp['last']}) · J 다음 거래일 시가 진입 · "
        "5거래일 뒤 공통 시가 평가 · 편입 · 청산 각 20bp · 매주 원금 100 독립 모의(연속 운용 · 연복리 아님)",
        "시장 대비 = 같은 주 세 종목 평균 비용 후 수익 − KODEX 200 비용 후 수익 · 앞섬 = 세 종목 평균이 "
        "KODEX 200 보다 큰 주(개별 ETF 승률 아님 · 손실이 더 작았던 주도 앞섬)",
        "낙폭 = 비용 전 경로(D0 시가 · D0 ~ D4 종가 · D5 평가 값)의 최대 하락률(음수 또는 0) · "
        "낙폭 개선 = 후보 − 시장(양수 = 얕음)",
    ]
    sg = res["groups"]["small"]
    return {
        "title": "결론 — 하락장 신규 자금: KODEX 200 대 기존 선별 3종(많이 오른 범위 · 회고 · 비용 후 가격 모의)",
        "lead": lead,
        "t1": _tab1(hg),
        "t2": _tab2(hg),
        "t3": _tab3(hg),
        "t4": _tab4(df),
        "small_t1": _tab1(sg),
        "small_t2": _tab2(sg),
        "notes": notes,
    }


def _md(t: dict) -> list[str]:
    lines = [
        "| " + " | ".join(t["head"]) + " |",
        "| " + " | ".join(["---"] * len(t["head"])) + " |",
    ]
    return lines + ["| " + " | ".join(r) + " |" for r in t["rows"]]


PAGE = (
    ("t1", "표 1 · 평균 순수익(기본 20bp · 주당 · 공통 주)"),
    ("t2", "표 2 · 시장보다 앞섬 · 동률 · 뒤짐과 평균 최대낙폭(기본 20bp)"),
    ("t3", "표 3 · 반복성(많이 오른 범위 · 기본 20bp · 시장 대비 · 기간은 J 로 귀속)"),
    ("t4", "표 4 · 상황 차이(회복 또는 보합 − 약세 · 시장 대비 · 기본 20bp)"),
    ("small_t1", "참고 — 소폭 오른 범위 표 1(같은 양식 · 판정 없음)"),
    ("small_t2", "참고 — 소폭 오른 범위 표 2(같은 양식 · 판정 없음)"),
)


def _page(fp: dict) -> list[str]:
    out = [f"## 1. {fp['title']}", ""] + [f"- {x}" for x in fp["lead"]] + [""]
    for key, name in PAGE:
        out += [f"### {name}", ""] + _md(fp[key]) + [""]
    return out + [f"- {x}" for x in fp["notes"]] + [""]


def _gate(g: dict) -> str:
    gt = g["gate"]
    if gt["ok"]:
        return "충족"
    return "미달(" + " · ".join(t for k, t in GATE if k in gt and not gt[k]) + ")"


def _s2(res: dict) -> list[str]:
    rows = []
    for r in ("high", "small"):
        for s in ALL3:
            for m in ("base", "alt", "cost40"):
                g = res["groups"][r][s][m]
                dd = "—" if g["dd"] is None else str(g["dd"]["n"])
                unk = f"{g['unknown'][0]} / {g['unknown'][1]}"
                rows.append(
                    [
                        NAME[r],
                        NAME[s],
                        NAME[m],
                        str(g["sched"]),
                        str(g["common"]),
                        unk,
                        dd,
                        _gate(g),
                    ]
                )
    c = res["classified"]
    out = [
        f"## 2. 자료 기준 · 분모(예정 {res['span']['n']}주 · 범위 · 상황 · 비용 결측 처리)",
        "",
    ]
    out.append(
        f"- 시장 분류 확인 {c['n']} / {c['of']}주({'충족' if c['ok'] else '미달'} · 기준 80%)"
    )
    for s in SITS:
        q = res["groups"]["high"][s]["base"]["cl"]
        out.append(
            f"- 묶음 기준(많이 오른 범위 · {NAME[s]}): 평가 묶음 {q['n']} · {NAME['A']} {q['A']} · "
            f"{NAME['B']} {q['B']} · 기간 걸침 {q['cross']}(기준 전체 4 · 기간별 2)"
        )
    head = [
        "범위",
        "상황",
        "처리",
        "예정",
        "공통",
        "확인 불가 자리",
        "낙폭 공통",
        "자료 기준",
    ]
    return out + [""] + _md({"head": head, "rows": rows}) + [""]


def _s3(res: dict) -> list[str]:
    rows = []
    for r in ("high", "small"):
        for s in ALL3:
            for m in ("alt", "cost40"):
                g = res["groups"][r][s][m]
                row = [
                    NAME[r],
                    NAME[s],
                    NAME[m],
                    str(g["common"]),
                    pc(g["mean"]["kodex"]),
                ]
                row += [f"{pc(g['mean'][k])}({pp(g['excess'][k])})" for k in SELS]
                rows.append(row + [pp(g["d"])])
    head = [
        "범위",
        "상황",
        "처리",
        "공통",
        "KODEX 200",
        "기존식(시장 대비)",
        "50:50(시장 대비)",
        "50:50 − 기존식",
    ]
    return (
        ["## 3. 민감도(대안 결측 20bp · 기본 40bp)", ""]
        + _md({"head": head, "rows": rows})
        + [""]
    )


def _s4(res: dict) -> list[str]:
    keys = ("gain", "periods", "eq", "majority", "cost40", "alt", "dd")
    rows = []
    for s in SITS:
        for k in SELS:
            v = res["verdicts"][s][k]
            c = v["conditions"] or {}
            yn = [
                "—" if c.get(q) is None else ("예" if c[q] else "아니오") for q in keys
            ]
            label = v["label"] + (f"({KIND[v['kind']]})" if v["kind"] else "")
            ok = "충족" if v["data_ok"] and v["cluster_ok"] else "미달"
            rows.append([f"{NAME[s]} · {SEL[k]}", label, ok] + yn)
    head = ["상황 · 식", "판정", "자료 · 묶음 기준", "주당 +0.05%p 이상"]
    head += ["두 기간 양수", "묶음 동일 가중 양수", "과반 묶음 양수", "40bp 양수"]
    head += ["대안 결측 양수", "낙폭 공통 주 양수 · 낙폭 얕거나 같음"]
    out = [
        "## 4. 판정 조건(많이 오른 범위 · 하락 두 상황 × 두 식 · 위에서 먼저 맞는 판정)",
        "",
    ]
    out += _md({"head": head, "rows": rows})
    out += ["", "손익 표본과 낙폭 표본(기본 20bp · 다르면 낙폭 공통 주의 수익 비교):"]
    out.append("")
    diff = []
    for r in ("high", "small"):
        for s in ALL3:
            g = res["groups"][r][s]["base"]
            n, m = g["common"], g["dd"]["n"]
            if n != m:
                ex = f"기존식 {pp(g['dd']['excess']['base'])} · 50:50 {pp(g['dd']['excess']['exp'])}"
                diff.append(
                    f"- {NAME[r]} · {NAME[s]}: 손익 공통 {n}주 · 낙폭 공통 {m}주"
                    f" — 낙폭 공통 주의 시장 대비 {ex}"
                )
    if not diff:
        diff = [
            "- 모든 범위 · 상황에서 손익 공통 주 = 낙폭 공통 주(수익 비교 = 위 대표값)"
        ]
    return out + diff + [""]


def _s5(res: dict) -> list[str]:
    idx = {
        s: {c["id"]: c for c in res["groups"]["high"][s]["base"]["clusters"]}
        for s in SITS
    }
    rows = []
    for c in res["counts"]["clusters"]:
        row = [c["id"], NAME[c["period"]] if c["period"] in PERIODS else "두 기간"]
        for s in SITS:
            x = idx[s].get(c["id"])
            row.append(str(x["n"]) if x else "0")
            row += [pp(x["excess"][k]) if x else "—" for k in SELS]
        rows.append(row)
    head = ["묶음 ID", "기간", "약세 주", "약세 기존식", "약세 50:50"]
    head += ["회복 또는 보합 주", "회복 기존식", "회복 50:50"]
    return (
        ["## 5. 하락 묶음별(많이 오른 범위 · 기본 20bp · 시장 대비 평균)", ""]
        + _md({"head": head, "rows": rows})
        + [""]
    )


def _s5b(tab: list) -> list[str]:
    rows = []
    for x in tab:
        if x["situ"] not in SITS:
            continue
        e, dd = x["ranges"]["high"]["modes"]["base"], x["ranges"]["high"]["dd"]
        row = [x["j"], NAME[x["situ"]], x["cl"] if x["cl"] else "—", pc(e["kodex"])]
        row += [pc(e["ret"][k]) for k in SELS] + [pp(e["ex"][k]) for k in SELS]
        if dd is None:
            row.append("—")
        else:
            row.append(f"{dp(dd['kodex'])} · {dp(dd['base'])} · {dp(dd['exp'])}")
        rows.append(row + [f"{e['cash']['base']} / {e['cash']['exp']}"])
    head = ["J", "상황", "묶음", "KODEX 200", "기존식", "50:50", "기존식 초과"]
    head += ["50:50 초과", "최대낙폭(KODEX 200 · 기존식 · 50:50)"]
    head.append("현금 자리(기존식 / 50:50)")
    top = "### 5-2. 하락 주별 상세(많이 오른 범위 · 기본 20bp · 비용 후 · 전체 주 · "
    out = [top + "두 범위 · 세 변형은 weeks.json)", ""]
    return (
        out + (_md({"head": head, "rows": rows}) if rows else ["- 하락 주 없음"]) + [""]
    )


def _s6(res: dict) -> list[str]:
    rows = []
    for r in ("high", "small"):
        for s in ALL3:
            g = res["groups"][r][s]["base"]
            idle = " / ".join(
                (
                    "—"
                    if g["idle"][k] is None
                    else _num(Fraction(g["idle"][k]) * 100, 2, "") + "%"
                )
                for k in SELS
            )
            pos = (
                " · ".join(str(g["pos"][k]) for k in ("kodex", "base", "exp"))
                + f"({g['common']}주 중)"
            )
            rows.append(
                [
                    NAME[r],
                    NAME[s],
                    f"{g['cash']['base']} / {g['cash']['exp']}",
                    idle,
                    pos,
                ]
            )
    head = [
        "범위",
        "상황",
        "현금 자리(예정 주 · 기존식 / 50:50)",
        "평균 미투입 비중(공통 주 · 기존식 / 50:50)",
    ]
    head.append("절대 수익 발생 주(KODEX 200 · 기존식 · 50:50)")
    out = ["## 6. 현금 자리 · 평균 미투입 비중 · 절대 수익 발생(기본 20bp)", ""]
    return out + _md({"head": head, "rows": rows}) + [""]


def _s7(res: dict) -> list[str]:
    out = ["## 7. 빠진 주와 사유", ""]
    for r in ("high", "small"):
        for m in ("base", "alt", "cost40"):
            xs = res["missing"][r][m]
            body = " · ".join(f"{a}({NAME[b]} · {c})" for a, b, c in xs) or "없음"
            out.append(f"- {NAME[r]} · {NAME[m]}: {len(xs)}주 — {body}")
    return out + [""]


def _route(xs: Optional[list]) -> str:
    return "—" if xs is None else " → ".join(_num(v, 4, "") for v in xs)


def _s8(res: dict) -> list[str]:
    h = res["counts"]["hand"]
    out = [
        "## 8. 손검산 주(AC2 · 첫 평가 가능 하락 주 · 두 식 선정이 달라진 첫 평가 가능 하락 주)",
        "",
    ]
    out.append(
        f"- 첫 평가 가능 하락 주 = {h['first_dd']} · 두 식 선정이 달라진 첫 하락 주 = "
        f"{NAME['high']} {h['first_diff']['high']} · {NAME['small']} {h['first_diff']['small']}"
    )
    x = res["hand"]
    if x is None:
        return out + [""]
    bp = round(Fraction(x["cost"]) * 10000)
    out.append(
        f"- {x['j']}({NAME[x['situ']]} · 묶음 {x['cl']}) · D0 {x['d0']} · D5 {x['d5']} · "
        f"코스피 {ix(x['k'])} · 60거래일 최고 {ix(x['h60'])} · 5거래일 전 {ix(x['k5'])} · "
        f"고점 대비 {pc(x['x1'])} · 5거래일 변화 {pc(x['x2'])} · 비용 편입 · 청산 각 {bp}bp"
    )
    for r in ("high", "small"):
        y = x["ranges"][r]
        if "note" in y:
            out.append(f"  - {NAME[r]}: {y['note']}")
            continue
        out.append(
            f"  - {NAME[r]} · KODEX 200 {pc(y['kodex'])} · 낙폭 {dp(y['kodex_dd'])} · "
            f"경로 {_route(y['kodex_path'])}"
        )
        for k in SELS:
            z = y["sel"][k]
            parts = []
            for s in z["slots"]:
                if s["value"] == "CASH":
                    parts.append(f"{s['code']} 현금")
                else:
                    parts.append(
                        f"{s['code']} {_num(s['entry_px'], 4, '')} → {_num(s['exit_px'], 4, '')}"
                    )
            out.append(
                f"    - {SEL[k]}: {' · '.join(parts)} · 비용 후 {pc(z['ret'])} · "
                f"시장 대비 {pp(z['excess'])} · 낙폭 {dp(z['dd'])} · 경로 {_route(z['path'])}"
            )
        out.append(f"    - 50:50 − 기존식 {pp(y['d'])}")
    return out + [""]


def _s9(res: dict) -> list[str]:
    rows = []
    for r in ("high", "small"):
        for m in ("base", "alt", "cost40"):
            x = res["reconcile"][r][m]
            k = x["kodex"]
            hits = [
                ("—" if k[q] is None else _num(Fraction(k[q]) * 100, 2, "") + "%")
                for q in ("base_hit", "exp_hit")
            ]
            rows.append(
                [
                    NAME[r],
                    NAME[m],
                    f"{x['scheduled']} · {x['valid']} · {x['invalid']}",
                    pc(x["mean_base"]),
                    pc(x["mean_exp"]),
                    pp(x["delta"]),
                    f"{pp(k['base_excess'])} · {pp(k['exp_excess'])}({k['weeks']}주)",
                    " · ".join(hits),
                ]
            )
    rv = res["counts"]["repro_valid"]
    valid = " · ".join(
        f"{NAME[r]} {rv[r]['base']}/{rv[r]['alt']}/{rv[r]['cost40']}"
        for r in ("high", "small")
    )
    out = [
        "## 9. POC7-05 원래 요약 대조(AC2 · 기존 함수로 다시 낸 값 = report.json)",
        "",
    ]
    out.append(
        f"- 주별 기록 행(두 범위 × 기본 · 대안 결측 · 40bp × {res['span']['n']}주)을 가격판에서 다시 내"
        f" 칸마다 같음 · 유효 주 {valid}"
    )
    out.append(
        "- 자리 단위 시장 대비 비율은 POC7-05 원래 정의(자리 수익 > KODEX 200 · 현금 = 0 · 수익 모르는 자리 제외)"
    )
    head = [
        "범위",
        "처리",
        "예정 · 유효 · 무효",
        "기존식 평균",
        "50:50 평균",
        "Δ 평균",
        "KODEX 200 대비(기존식 · 50:50)",
    ]
    head.append("자리 단위 시장 대비 비율(기존식 · 50:50)")
    return out + [""] + _md({"head": head, "rows": rows}) + [""]


def _s10(res: dict) -> list[str]:
    hg = res["groups"]["high"]
    w, n = hg["weak"]["base"]["sched"], hg["nonweak"]["base"]["sched"]
    unk = hg["weak"]["base"]["unknown"][0] + hg["nonweak"]["base"]["unknown"][0]
    two = f"많이 오른 범위 하락 주의 확인 불가 자리 {unk}개"
    if not unk:
        two += " → 대안 결측 20bp = 기본 20bp(독립 강건성 근거로 세지 않음)"
    lines = [
        f"하락장 표본이 작다({NAME['weak']} {w}주 · {NAME['nonweak']} {n}주 · "
        f"서로 다른 하락 묶음 {len(res['counts']['clusters'])}개)",
        two,
        "최소 자료 조건 충족은 예측력 · 통계적 안정성의 입증이 아님 · 통계 검정 · 추정 확률 없음",
        "J 확정 종가를 다음 개장 전에 쓸 수 있었다는 기존 회고 가정 · 실제 과거 수신 시각 입증 아님",
        "후보 모집단은 POC7-05 그대로(해외지수 · 채권형 포함) · 모든 편입 ETF 의 기초시장이 하락장이라는 뜻 아님",
        "그 외 시장 · 소폭 오른 범위는 참고 · 새 효용 판정 · 추가 가설 선택에 쓰지 않음",
    ]
    return ["## 10. 해석 한계", ""] + [f"- {x}" for x in lines]


def report_md(res: dict, fp: dict, tab: list) -> str:
    out = [
        "# POC8-07 하락장에서 어떤 ETF를 선택할 것인가 — 공식 결과(회고 · 운영 미채택)",
        "",
    ]
    out += _page(fp)
    for part in (_s2, _s3, _s4, _s5):
        out += part(res)
    out += _s5b(tab)
    for part in (_s6, _s7, _s8, _s9, _s10):
        out += part(res)
    return "\n".join(out) + "\n"
