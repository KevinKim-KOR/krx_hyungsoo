"""POC8-07 결과 첫 장 · 보고서 글(PLAN §5 · 판정 §3-5) — 값은 모두 공식 결과(result)에서.

첫 장(`first_page`) = report.md 1절 = 결과서 §0-1. 상세 절은 2절부터(분모 · 민감도 · 판정 조건 · 묶음별 ·
현금 · 빠진 주 · 손검산 · POC7-05 대조 · 한계).
"""

from __future__ import annotations

from typing import Any, Optional

from app.drawdown_selection import protocol as P

L, S = P.LABEL, P.SEL_LABEL
DD_HEAD = "손익 표본과 낙폭 표본(기본 20bp · 다르면 낙폭 공통 주의 수익 비교):"
DD_SAME = "- 모든 범위 · 상황에서 손익 공통 주 = 낙폭 공통 주(수익 비교 = 위 대표값)"
WEEKLY = (
    "### 5-2. 하락 주별 상세(많이 오른 범위 · 기본 20bp · 비용 후 · "
    "전체 주 · 두 범위 · 세 변형은 weeks.json)"
)
TITLE = (
    "결론 — 하락장 신규 자금: KODEX 200 대 기존 선별 3종"
    "(많이 오른 범위 · 회고 · 비용 후 가격 모의)"
)
DIR = {
    "up": "일관 · 두 기간 모두 회복 또는 보합 쪽이 높음",
    "down": "일관 · 두 기간 모두 약세 쪽이 높음",
    "unconfirmed": "일관성 미확인",
}
NOTES = [
    "J 다음 거래일 시가 진입 · 5거래일 뒤 공통 시가 평가 · 편입 · 청산 각 20bp · "
    "매주 원금 100 독립 모의(연속 운용 · 연복리 아님)",
    "시장 대비 = 같은 주 세 종목 평균 비용 후 수익 − KODEX 200 비용 후 수익 · 앞섬 = 세 종목 평균이 KODEX 200 보다 큰 주"
    "(개별 ETF 승률 아님 · 손실이 더 작았던 주도 앞섬)",
    "낙폭 = 비용 전 경로(D0 시가 · D0 ~ D4 종가 · D5 평가 값)의 최대 하락률(음수 또는 0) · 낙폭 개선 = 후보 − 시장(양수 = 얕음)",
]
CLOSE = (
    "운영 미채택 · 새 매수 지시 · 확률 · 선별식 아님 · 좋은 결과는 후속 전향 확인 후보로만 보관 · "
    "50:50 의 시장 대비 이점만으로 기존 선별식을 대체하지 않음"
)


def pct(x: Optional[float]) -> str:
    return "—" if x is None else f"{x * 100:+.2f}%"


def ppt(x: Optional[float]) -> str:
    return "—" if x is None else f"{x * 100:+.3f}%p"


def kos(v: Optional[int]) -> str:
    return "—" if v is None else f"{v // 100:,}.{v % 100:02d}"


def ddp(x: Optional[float]) -> str:
    return "—" if x is None else f"{x * 100:.2f}%"


def _ncl(g: dict) -> str:
    return "—" if g["cl"] is None else f"{g['cl']['n']}묶음"


def _verdict(v: dict, g: dict, sel: str) -> str:
    text = v["label"]
    if v["kind"]:
        text += f"({P.TRADEOFF_KIND[v['kind']]})"
    imp = g["dd"]["improve"][sel] if g["dd"] else None
    return f"{text}(시장 대비 {ppt(g['excess'][sel])} · 낙폭 개선 {ppt(imp)})"


def _t1(gs: dict) -> dict:
    head = [
        "상황",
        "공통 평가 주 / 예정 주 · 하락 묶음",
        "KODEX 200 평균 순수익",
        "기존식 평균 순수익(시장 대비)",
        "50:50 평균 순수익(시장 대비)",
    ]
    rows = []
    for s in P.GROUPS:
        g = gs[s]["base"]
        rows.append(
            [
                L[s],
                f"{g['common']} / {g['sched']} · {_ncl(g)}",
                pct(g["mean"]["kodex"]),
                *[f"{pct(g['mean'][sel])}({ppt(g['excess'][sel])})" for sel in P.SELS],
            ]
        )
    return {"head": head, "rows": rows}


def _t2(gs: dict) -> dict:
    head = [
        "상황",
        "시장보다 앞섬 · 동률 · 뒤짐(기존식 / 50:50)",
        "평균 최대낙폭 KODEX 200 · 기존식 · 50:50(낙폭 공통 주)",
        "50:50 − 기존식",
    ]
    rows = []
    for s in P.GROUPS:
        g = gs[s]["base"]
        hits = " / ".join(" · ".join(str(n) for n in g["hits"][sel]) for sel in P.SELS)
        mean = g["dd"]["mean"]
        dd = " · ".join(ddp(mean[k]) for k in ("kodex", *P.SELS))
        rows.append([L[s], hits, f"{dd}({g['dd']['n']}주)", ppt(g["d"])])
    return {"head": head, "rows": rows}


def _case(c: Optional[list]) -> str:
    return "—" if c is None else f"{c[0]}({c[1]}주 · {ppt(c[2])})"


def _t3(gs: dict) -> dict:
    head = [
        "상황 · 식",
        L["A"],
        L["B"],
        "묶음 동일 가중",
        "양수 · 0 · 음수 묶음",
        "최고 · 최저 묶음(묶음 ID · 유효 주 · 평균 초과수익)",
    ]
    rows = []
    for s in P.SITS:
        g = gs[s]["base"]
        cl = g["cl"]
        for sel in P.SELS:
            per = [
                f"{ppt(g['period'][p]['excess'][sel])}({g['period'][p]['n']}주)"
                for p in P.PERIODS
            ]
            sign = cl["sign"][sel]
            note = ""
            if cl["n"] and sign[0] == cl["n"]:
                note = " · 모두 양수"
            elif cl["n"] and sign[2] == cl["n"]:
                note = " · 모두 음수"
            rows.append(
                [
                    f"{L[s]} · {S[sel]}",
                    *per,
                    ppt(cl["eq"][sel]),
                    " · ".join(str(n) for n in sign),
                    f"{_case(cl['best'][sel])} · {_case(cl['worst'][sel])}{note}",
                ]
            )
    return {"head": head, "rows": rows}


def _t4(diff: dict) -> dict:
    head = ["식", "전체", L["A"], L["B"], "방향"]
    rows = [
        [
            S[sel],
            *[ppt(diff[sel][k]) for k in ("all", *P.PERIODS)],
            DIR[diff[sel]["status"]],
        ]
        for sel in P.SELS
    ]
    return {"head": head, "rows": rows}


def first_page(res: dict) -> dict[str, Any]:
    """결과 첫 장 — 판정 줄 · 상황 차이 · 표 1 ~ 4 · 소폭 오른 범위 참고(표 1 · 2)."""
    hg, v, diff = res["groups"]["high"], res["verdicts"], res["diff"]
    lead = []
    for s in P.SITS:
        g = hg[s]["base"]
        parts = " · ".join(
            f"{S[sel]} = {_verdict(v[s][sel], g, sel)}" for sel in P.SELS
        )
        lead.append(f"{L[s]}(공통 {g['common']}주 · {_ncl(g)}): {parts}")
    dirs = " · ".join(
        f"{S[sel]} = {DIR[diff[sel]['status']]}"
        f"({L['A']} {ppt(diff[sel]['A'])} · {L['B']} {ppt(diff[sel]['B'])})"
        for sel in P.SELS
    )
    lead.append(
        f"상황 차이(회복 또는 보합 − 약세 · 시장 대비) 방향: {dirs}"
        " — 같은 방향이어도 상황별 매매 정책 효용 검증 아님"
    )
    lead.append(CLOSE)
    sg = res["groups"]["small"]
    return {
        "title": TITLE,
        "lead": lead,
        "t1": _t1(hg),
        "t2": _t2(hg),
        "t3": _t3(hg),
        "t4": _t4(diff),
        "small_t1": _t1(sg),
        "small_t2": _t2(sg),
        "notes": [
            f"POC7-05 예정 {res['span']['n']}주(J {res['span']['first']} ~ {res['span']['last']}) · "
            + NOTES[0],
            *NOTES[1:],
        ],
    }


def table(t: dict) -> list[str]:
    out = [
        "| " + " | ".join(t["head"]) + " |",
        "| " + " | ".join("---" for _ in t["head"]) + " |",
    ]
    return out + ["| " + " | ".join(r) + " |" for r in t["rows"]]


def page_md(fp: dict) -> list[str]:
    out = [f"## 1. {fp['title']}", ""]
    out += [f"- {x}" for x in fp["lead"]] + [""]
    for key, name in (
        ("t1", "표 1 · 평균 순수익(기본 20bp · 주당 · 공통 주)"),
        ("t2", "표 2 · 시장보다 앞섬 · 동률 · 뒤짐과 평균 최대낙폭(기본 20bp)"),
        (
            "t3",
            "표 3 · 반복성(많이 오른 범위 · 기본 20bp · 시장 대비 · 기간은 J 로 귀속)",
        ),
        ("t4", "표 4 · 상황 차이(회복 또는 보합 − 약세 · 시장 대비 · 기본 20bp)"),
        ("small_t1", "참고 — 소폭 오른 범위 표 1(같은 양식 · 판정 없음)"),
        ("small_t2", "참고 — 소폭 오른 범위 표 2(같은 양식 · 판정 없음)"),
    ):
        out += [f"### {name}", ""] + table(fp[key]) + [""]
    out += [f"- {x}" for x in fp["notes"]] + [""]
    return out


# ── 상세 절 ───────────────────────────────────────────────────────────────────────────
GATE = {
    "sched": "예정 없음",
    "common": "공통 80% 미만",
    "unknown": "확인 불가 자리 5% 초과",
    "dd": "낙폭 공통 80% 미만",
}


def _gate(g: dict) -> str:
    if g["gate"]["ok"]:
        return "충족"
    miss = [GATE[k] for k in GATE if k in g["gate"] and not g["gate"][k]]
    return "미달(" + " · ".join(miss) + ")"


def _denoms(res: dict) -> list[str]:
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
    rows = []
    for r in P.RANGES:
        for s in P.GROUPS:
            for m in P.MODES:
                g = res["groups"][r][s][m]
                dd = "—" if g["dd"] is None else str(g["dd"]["n"])
                unk = f"{g['unknown'][0]} / {g['unknown'][1]}"
                rows.append(
                    [
                        L[r],
                        L[s],
                        L[m],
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
    out += [
        f"- 시장 분류 확인 {c['n']} / {c['of']}주({'충족' if c['ok'] else '미달'} · 기준 80%)"
    ]
    for s in P.SITS:
        cl = res["groups"]["high"][s]["base"]["cl"]
        out.append(
            f"- 묶음 기준(많이 오른 범위 · {L[s]}): 평가 묶음 {cl['n']} · {L['A']} {cl['A']} · "
            f"{L['B']} {cl['B']} · 기간 걸침 {cl['cross']}(기준 전체 4 · 기간별 2)"
        )
    return out + [""] + table({"head": head, "rows": rows}) + [""]


def _sens(res: dict) -> list[str]:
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
    rows = []
    for r in P.RANGES:
        for s in P.GROUPS:
            for m in ("alt", "cost40"):
                g = res["groups"][r][s][m]
                rows.append(
                    [L[r], L[s], L[m], str(g["common"]), pct(g["mean"]["kodex"])]
                    + [
                        f"{pct(g['mean'][sel])}({ppt(g['excess'][sel])})"
                        for sel in P.SELS
                    ]
                    + [ppt(g["d"])]
                )
    out = ["## 3. 민감도(대안 결측 20bp · 기본 40bp)", ""]
    return out + table({"head": head, "rows": rows}) + [""]


def _yn(x: Optional[bool]) -> str:
    return "—" if x is None else ("예" if x else "아니오")


def _conds(res: dict) -> list[str]:
    keys = ("gain", "periods", "eq", "majority", "cost40", "alt", "dd")
    head = [
        "상황 · 식",
        "판정",
        "자료 · 묶음 기준",
        "주당 +0.05%p 이상",
        "두 기간 양수",
        "묶음 동일 가중 양수",
        "과반 묶음 양수",
        "40bp 양수",
        "대안 결측 양수",
        "낙폭 공통 주 양수 · 낙폭 얕거나 같음",
    ]
    rows = []
    for s in P.SITS:
        for sel in P.SELS:
            v = res["verdicts"][s][sel]
            c = v["conditions"] or {}
            base = "충족" if v["data_ok"] and v["cluster_ok"] else "미달"
            label = v["label"] + (
                f"({P.TRADEOFF_KIND[v['kind']]})" if v["kind"] else ""
            )
            rows.append(
                [f"{L[s]} · {S[sel]}", label, base] + [_yn(c.get(k)) for k in keys]
            )
    out = [
        "## 4. 판정 조건(많이 오른 범위 · 하락 두 상황 × 두 식 · 위에서 먼저 맞는 판정)",
        "",
    ]
    out += table({"head": head, "rows": rows}) + ["", DD_HEAD, ""]
    lines = []
    for r in P.RANGES:
        for s in P.GROUPS:
            g = res["groups"][r][s]["base"]
            if g["dd"]["n"] == g["common"]:
                continue
            ex = " · ".join(f"{S[k]} {ppt(g['dd']['excess'][k])}" for k in P.SELS)
            lines.append(
                f"- {L[r]} · {L[s]}: 손익 공통 {g['common']}주 · "
                f"낙폭 공통 {g['dd']['n']}주 — 낙폭 공통 주의 시장 대비 {ex}"
            )
    return out + (lines or [DD_SAME]) + [""]


def _cl_table(res: dict) -> list[str]:
    g = {s: res["groups"]["high"][s]["base"] for s in P.SITS}
    by = {s: {c["id"]: c for c in g[s]["clusters"]} for s in P.SITS}
    head = [
        "묶음 ID",
        "기간",
        "약세 주",
        "약세 기존식",
        "약세 50:50",
        "회복 또는 보합 주",
        "회복 기존식",
        "회복 50:50",
    ]
    rows = []
    for c in res["counts"]["clusters"]:
        row = [c["id"], L.get(c["period"], "두 기간")]
        for s in P.SITS:
            x = by[s].get(c["id"])
            row += [str(x["n"]) if x else "0"] + [
                ppt(x["excess"][sel]) if x else "—" for sel in P.SELS
            ]
        rows.append(row)
    out = ["## 5. 하락 묶음별(많이 오른 범위 · 기본 20bp · 시장 대비 평균)", ""]
    return out + table({"head": head, "rows": rows}) + [""]


def _weekly(rows_in: list) -> list[str]:
    """하락 주별 상세(판정 Q2 · 개별 주의 수익 · 낙폭) — 많이 오른 범위 · 기본 20bp."""
    rows = []
    for x in rows_in:
        if x["situ"] not in P.SITS:
            continue
        e, dd = x["ranges"]["high"]["modes"]["base"], x["ranges"]["high"]["dd"]
        row = [x["j"], L[x["situ"]], x["cl"] or "—", pct(e["kodex"])]
        row += [pct(e["ret"][sel]) for sel in P.SELS]
        row += [ppt(e["ex"][sel]) for sel in P.SELS]
        row.append(
            "—" if dd is None else " · ".join(ddp(dd[k]) for k in ("kodex", *P.SELS))
        )
        row.append(" / ".join(str(e["cash"][sel]) for sel in P.SELS))
        rows.append(row)
    head = [
        "J",
        "상황",
        "묶음",
        "KODEX 200",
        "기존식",
        "50:50",
        "기존식 초과",
        "50:50 초과",
    ]
    head += ["최대낙폭(KODEX 200 · 기존식 · 50:50)", "현금 자리(기존식 / 50:50)"]
    out = [WEEKLY, ""]
    body = table({"head": head, "rows": rows}) if rows else ["- 하락 주 없음"]
    return out + body + [""]


def _cash(res: dict) -> list[str]:
    head = [
        "범위",
        "상황",
        "현금 자리(예정 주 · 기존식 / 50:50)",
        "평균 미투입 비중(공통 주 · 기존식 / 50:50)",
        "절대 수익 발생 주(KODEX 200 · 기존식 · 50:50)",
    ]
    rows = []
    for r in P.RANGES:
        for s in P.GROUPS:
            g = res["groups"][r][s]["base"]
            idle = " / ".join(pct(g["idle"][sel]).lstrip("+") for sel in P.SELS)
            pos = " · ".join(str(g["pos"][k]) for k in ("kodex", *P.SELS))
            rows.append(
                [
                    L[r],
                    L[s],
                    " / ".join(str(g["cash"][sel]) for sel in P.SELS),
                    idle,
                    f"{pos}({g['common']}주 중)",
                ]
            )
    out = ["## 6. 현금 자리 · 평균 미투입 비중 · 절대 수익 발생(기본 20bp)", ""]
    return out + table({"head": head, "rows": rows}) + [""]


def _missing(res: dict) -> list[str]:
    out = ["## 7. 빠진 주와 사유", ""]
    for r in P.RANGES:
        for m in P.MODES:
            xs = res["missing"][r][m]
            body = (
                " · ".join(f"{j}({L[s]} · {why})" for j, s, why in xs) if xs else "없음"
            )
            out.append(f"- {L[r]} · {L[m]}: {len(xs)}주 — {body}")
    return out + [""]


def _path(xs: Optional[list]) -> str:
    return "—" if xs is None else " → ".join(f"{v:.4f}" for v in xs)


def _slots(z: dict) -> str:
    return " · ".join(
        (
            f"{s['code']} 현금"
            if s.get("value") == "CASH"
            else f"{s['code']} {s['entry_px']:.4f} → {s['exit_px']:.4f}"
        )
        for s in z["slots"]
    )


def _hand(res: dict) -> list[str]:
    out = [
        "## 8. 손검산 주(AC2 · 첫 평가 가능 하락 주 · 두 식 선정이 달라진 첫 평가 가능 하락 주)",
        "",
    ]
    h = res["counts"]["hand"]
    out.append(
        f"- 첫 평가 가능 하락 주 = {h['first_dd']} · 두 식 선정이 달라진 첫 하락 주 = "
        + " · ".join(f"{L[r]} {h['first_diff'][r]}" for r in P.RANGES)
    )
    x = res["hand"]
    if x is None:
        return out + [""]
    out.append(
        f"- {x['j']}({L[x['situ']]} · 묶음 {x['cl']}) · D0 {x['d0']} · D5 {x['d5']} · "
        f"코스피 {kos(x['k'])} · 60거래일 최고 {kos(x['h60'])} · 5거래일 전 {kos(x['k5'])} · "
        f"고점 대비 {pct(x['x1'])} · 5거래일 변화 {pct(x['x2'])} · "
        f"비용 편입 · 청산 각 {x['cost'] * 10000:.0f}bp"
    )
    for r in P.RANGES:
        y = x["ranges"][r]
        if y.get("note"):
            out.append(f"  - {L[r]}: {y['note']}")
            continue
        out.append(
            f"  - {L[r]} · KODEX 200 {pct(y['kodex'])} · 낙폭 {ddp(y['kodex_dd'])} · "
            f"경로 {_path(y['kodex_path'])}"
        )
        for sel in P.SELS:
            z = y["sel"][sel]
            out.append(
                f"    - {S[sel]}: {_slots(z)} · 비용 후 {pct(z['ret'])} · "
                f"시장 대비 {ppt(z['excess'])} · 낙폭 {ddp(z['dd'])} · 경로 {_path(z['path'])}"
            )
        out.append(f"    - 50:50 − 기존식 {ppt(y['d'])}")
    return out + [""]


def _recon(res: dict) -> list[str]:
    head = [
        "범위",
        "처리",
        "예정 · 유효 · 무효",
        "기존식 평균",
        "50:50 평균",
        "Δ 평균",
        "KODEX 200 대비(기존식 · 50:50)",
        "자리 단위 시장 대비 비율(기존식 · 50:50)",
    ]
    rows = []
    for r in P.RANGES:
        for m in P.MODES:
            x = res["reconcile"][r][m]
            k = x["kodex"]
            rows.append(
                [
                    L[r],
                    L[m],
                    f"{x['scheduled']} · {x['valid']} · {x['invalid']}",
                    pct(x["mean_base"]),
                    pct(x["mean_exp"]),
                    ppt(x["delta"]),
                    f"{ppt(k['base_excess'])} · {ppt(k['exp_excess'])}({k['weeks']}주)",
                    f"{pct(k['base_hit']).lstrip('+')} · {pct(k['exp_hit']).lstrip('+')}",
                ]
            )
    rv = res["counts"]["repro_valid"]
    out = [
        "## 9. POC7-05 원래 요약 대조(AC2 · 기존 함수로 다시 낸 값 = report.json)",
        "",
    ]
    out.append(
        f"- 주별 기록 행(두 범위 × 기본 · 대안 결측 · 40bp × {res['span']['n']}주)을 가격판에서 다시 내"
        " 칸마다 같음 · 유효 주 "
        + " · ".join(
            f"{L[r]} {'/'.join(str(rv[r][m]) for m in P.MODES)}" for r in P.RANGES
        )
    )
    out.append(
        "- 자리 단위 시장 대비 비율은 POC7-05 원래 정의(자리 수익 > KODEX 200 · 현금 = 0 · 수익 모르는 자리 제외)"
    )
    return out + [""] + table({"head": head, "rows": rows}) + [""]


LIMITS = [
    "최소 자료 조건 충족은 예측력 · 통계적 안정성의 입증이 아님 · 통계 검정 · 추정 확률 없음",
    "J 확정 종가를 다음 개장 전에 쓸 수 있었다는 기존 회고 가정 · 실제 과거 수신 시각 입증 아님",
    "후보 모집단은 POC7-05 그대로(해외지수 · 채권형 포함) · 모든 편입 ETF 의 기초시장이 하락장이라는 뜻 아님",
    "그 외 시장 · 소폭 오른 범위는 참고 · 새 효용 판정 · 추가 가설 선택에 쓰지 않음",
]


def limits(res: dict) -> list[str]:
    """표본 크기 · 대안 결측의 독립성(값은 결과에서 · 고정 문구 아님)."""
    c, hg = res["counts"], res["groups"]["high"]
    n = {s: hg[s]["base"]["sched"] for s in P.SITS}
    first = (
        f"하락장 표본이 작다({L['weak']} {n['weak']}주 · {L['nonweak']} {n['nonweak']}주 · "
        f"서로 다른 하락 묶음 {len(c['clusters'])}개)"
    )
    unk = sum(hg[s]["base"]["unknown"][0] for s in P.SITS)
    second = f"많이 오른 범위 하락 주의 확인 불가 자리 {unk}개"
    if unk == 0:
        second += " → 대안 결측 20bp = 기본 20bp(독립 강건성 근거로 세지 않음)"
    return [first, second, *LIMITS]


def report_md(res: dict, fp: dict, rows: list) -> str:
    out = [
        "# POC8-07 하락장에서 어떤 ETF를 선택할 것인가 — 공식 결과(회고 · 운영 미채택)",
        "",
    ]
    out += page_md(fp)
    out += _denoms(res) + _sens(res) + _conds(res) + _cl_table(res) + _weekly(rows)
    out += _cash(res) + _missing(res) + _hand(res) + _recon(res)
    out += ["## 10. 해석 한계", ""] + [f"- {x}" for x in limits(res)]
    return "\n".join(out) + "\n"
