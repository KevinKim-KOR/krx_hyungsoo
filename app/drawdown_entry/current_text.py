"""POC8-06 화면 글자 — 형식 · [근거 자세히 보기] 항목 · 쓴 자료(`current.py` 에서 나눔 · 줄 수 관리).

상세 항목(PLAN §6-3 · 판정 Q7 · Q8) = 공식 결과 값 그대로(다시 계산하지 않음):
학습 · 평가 기간 · 확률 비교(Brier) · 확률 구간별 대조 · ML 표시 조건 · 100만 원 비교의 뜻(매수 횟수 ·
모두 사용 · 현금 0원 · 0주 차수) · 방식 비교(기간별 상태 · 판단일별 우열) · 한계 · 불리했던 사례
(사건 · 장부 가장 많이 잃은 날) · 쓴 자료.
카드 첫 화면 구역(설계 AC5 V3 §2 · §3) = `view` · 상세의 기간별 표 = `horizon_detail`
(5 · 10 · 15거래일 = 보완 집계 · 20거래일 = 공식 결과).
"""

from __future__ import annotations

from fractions import Fraction
from typing import Any, Optional

from app.drawdown_entry import protocol as P
from app.drawdown_entry.report import CHN, EVN, WHY, fix

BINS = ("0 ~ 1/3", "1/3 ~ 2/3", "2/3 ~ 1")  # model.bin_of 와 같은 세 확률 구간
RNGS = (("all", "전체"), ("A", "확인 A"), ("B", "확인 B"), ("cl", "묶음 같은 비중"))
STATE = {"conflict": "엇갈림", "tie": "동률", "empty": "표본 없음"}
# 첫 화면 글자(설계 AC5 V3 §2 · 상세 표 · 복사는 EVN · CAUSE · CHN 그대로)
# 상세 · 복사 결론 글자(첫 화면은 SUM_CAUSE)
CAUSE = {
    "conflict": "수익과 낙폭이 엇갈림",
    "partial": "기간별 방향 다름",
    "tie": "동률",
    "sample_short": "묶음 부족",
}
SUM_EVN = {"b": "수익 발생", "a": "추가 하락 위험"}
_A_PCT = fix((1 - Fraction(*P.EVENT_A)) * 100, 0)  # 사건 A 문턱(19/20 → 5%)
SUM_CAUSE = {
    "conflict": "수익·낙폭 상충",
    "partial": "기간별 방향 다름",
    "tie": "동률",
    "sample_short": "묶음 부족",
}
R20 = 20  # 현재 시장 참고 기간(설계 V3 §3 · 표시만 · 분류 · ML 입력 아님)
HS = (5, 10, 15)  # 보완 집계에서 읽는 기간(20거래일 칸 = 공식 결과)
NEED = "확인 필요"
# 방식 표 현금 두 칸 이름(설계자 회신 2026-12-17 · '남은 현금' → 매수에 쓰지 않은 현금 + 20일 후 총액)
CASH_COL = "매수에 사용하지 않은 현금"
TOTAL_COL = f"{P.H}일 후 총액"
# ML 미표시 사유 → 쉬운 말(다른 사유는 구분 · 모르는 사유는 원래 글자 그대로)
ML_PLAIN = {
    WHY["no_gain"]: "과거 통계보다 나은 예측이 확인되지 않아 예측값을 표시하지 않음",
    WHY["calibration"]: "예측 확률이 실제 발생 비율과 크게 달라 쓰지 않음",
    WHY["cluster_short"]: "시험할 과거 사례 묶음이 적어 예측을 확인하지 못함",
    WHY["missing_pred"]: "예측을 내지 못한 시험일이 있어 확인하지 못함",
    WHY["one_class"]: "과거 결과가 한쪽뿐이라 예측을 만들지 못함",
    WHY["no_rows"]: "학습할 과거 자료가 없음",
    WHY["convergence"]: "모델 학습이 안정적으로 끝나지 않아 쓰지 않음",
    "학습 끝 전 기준일": "기준일이 학습 기간 안이라 예측을 쓰지 않음",
    "과거 입력 범위 밖": "지금 시장 값이 학습한 과거 범위 밖이라 예측을 쓰지 않음",
    "같은 확률대 과거 근거 부족": "같은 확률대의 과거 사례가 부족해 예측을 쓰지 않음",
}


def md(day: Optional[str]) -> str:
    return f"{int(day[5:7])}/{int(day[8:10])}" if day else "—"


def p1(x: Any, plus: bool = False) -> str:
    return fix(Fraction(x) * 100, 1, plus) + "%"


def p2(x: Any, plus: bool = False) -> str:
    return fix(Fraction(x) * 100, 2, plus) + "%"


def rate(k: int, n: int) -> str:
    return f"{p1(Fraction(k, n))} ({k}/{n}일)" if n else "—"


def sources(pos: dict, res: dict) -> dict[str, Any]:
    k = pos["rows"]
    src = " · ".join(f"{s} {n}행" for s, n in sorted(k["sources"].items()))
    return {
        "title": "쓴 자료",
        "lines": [
            f"코스피 {md(k['first'])} ~ {md(k['last'])} {k['n']}행 · {src} · 저장 {k['saved_last']}",
            f"연구판 {res['_ref']['run']}(검산 일치)",
        ],
    }


def bins(ml: dict) -> list[str]:
    """판정 Q7 — 시간순 시험 전체의 세 확률 구간별 실제 발생 · 판단일 · 묶음 · 예측 평균과의 차이."""
    out = []
    for e in P.EVENTS:
        for i, b in enumerate(ml[e]["ranges"]["all"]["bins"]):
            head = f"{EVN[e]} · {BINS[i]}"
            if not b["n"]:
                out.append(f"{head}: 시험일 없음")
                continue
            mean = "—" if b["mean"] is None else p1(b["mean"])
            gap = (
                "—"
                if b["gap"] is None
                else fix(Fraction(b["gap"]) * 100, 1, True) + "%p"
            )
            out.append(
                f"{head}: 예측 평균 {mean} · 실제 {rate(b['pos'], b['n'])}"
                f" · {b['clusters']}묶음 · 예측 평균 − 실제 {gap}"
            )
    return out


def book(g: dict) -> tuple[list[str], list[str]]:
    """100만 원 장부(전체 범위) — (매수 횟수 · 모두 사용 줄, 가장 많이 잃은 날 줄) · 공식 보고서 4절과 같은 값."""
    if not g["n"]:
        return [], []
    buys = " · ".join(f"{CHN[c]} {fix(Fraction(g[c]['buys']), 2)}" for c in P.CHOICES)
    use = " / ".join(
        f"{CHN[c]} {g[c]['all_used']} · {g[c]['cash_zero']} · {g[c]['zero_levels']}"
        for c in P.SPLITS
    )
    worst = [
        f"100만 원 가장 많이 잃은 날 · {CHN[c]}: {g[c]['worst'][0]} {fix(Fraction(g[c]['worst'][1]), 0)}원"
        for c in P.CHOICES
    ]
    return [
        f"평균 매수 횟수: {buys}",
        f"모두 사용 · 현금 0원 · 0주 차수: {use}",
    ], worst


def pairs(pp: dict) -> list[str]:
    """판정 Q8 — 비교 쌍마다 네 범위 상태(동률 · 엇갈림 · 일부 기간 우위가 보이게)와 판단일별 우열 수."""
    out = []
    for key, p in pp.items():
        x, y = key.split(":")
        name = f"{CHN[x]} 대 {CHN[y]}"
        st = {"x": f"{CHN[x]} 앞섬", "y": f"{CHN[y]} 앞섬", **STATE}
        rng = " · ".join(f"{lab} {st[p['ranges'][k]['state']]}" for k, lab in RNGS)
        short = " · 묶음 부족" if p["verdict"] == "sample_short" else ""
        r, m = p["days"]["ret"], p["days"]["mdd"]
        out += [
            f"{name} · 기간별: {rng}{short}",
            f"{name} · 판단일별({p['ranges']['all']['n']}일 · {CHN[x]} 기준): 순수익률 높음 {r[0]}"
            f" · 같음 {r[1]} · 낮음 {r[2]} / 최대낙폭 얕음 {m[0]} · 같음 {m[1]} · 깊음 {m[2]}",
        ]
    return out


def detail(res: dict, sit: str, pos: dict) -> list[dict[str, Any]]:
    """[근거 자세히 보기] — 항목형(제목 · 줄)."""
    fr = res["freq"][sit]
    ml = res["ml"][sit]
    tr = ml["a"]["train_range"]
    rows = []
    for e in P.EVENTS:
        for k in ("all", "A", "B"):
            m = ml[e]["ranges"][k]
            if m["brier"] is None:
                rows.append(
                    f"{EVN[e]} · {k}: 시험일 {m['n']} · 예측 없음 {m['missing']}"
                )
                continue
            name = "전체" if k == "all" else "확인 " + k
            br, bc = m["brier"], m["brier_cl"]
            rows.append(
                f"{EVN[e]} · {name}: 과거 비율 {fix(br['base'], 3)} · ML {fix(br['model'], 3)}"
                f" · 묶음 같은 비중 {fix(bc['base'], 3)} · {fix(bc['model'], 3)}"
                f" · 예측 평균 − 실제 {fix(m['gap']['model'] * 100, 1, True)}%p"
            )
    conds = [
        f"{EVN[e]}: "
        + " · ".join(
            f"{c['no']} {'충족' if c['ok'] else '미충족'}" for c in ml[e]["conditions"]
        )
        for e in P.EVENTS
    ]
    worst = [f"{d} 추가 하락 {p2(v)}" for d, v in fr["worst_drop"]] + [
        f"{d} 20일 수익 {p2(v)}" for d, v in fr["worst_ret"]
    ]
    g = res["ledger"]["summary"][sit]["all"]
    use, lost = book(g)
    out = [
        {
            "title": "학습 · 평가 기간",
            "lines": [
                f"상황 판단일 {fr['first']} ~ {fr['last']} · 준비 ~2020 · 확인 A 2021 ~ 2023 · 확인 B 2024 ~",
                f"지금 쓰는 모델: 판단일 ~ {tr['last']} · 20일 결과 마지막 날 {tr['last_label_day']}",
            ],
        },
        {"title": "확률 비교(Brier · 낮을수록 좋음)", "lines": rows},
        {"title": "확률 구간별 대조(시간순 시험 전체 · ML)", "lines": bins(ml)},
        {
            "title": "ML 표시 조건 1 ~ 5(연구 때)",
            "lines": conds
            + [
                "6 같은 확률대 근거 · 7 학습 입력 범위 · 8 학습 끝 뒤 기준일은 지금 값으로 확인"
            ],
        },
        {
            "title": "100만 원 비교의 뜻",
            "lines": [
                f"{CASH_COL}(평균 미투입 현금) = 처음 100만 원 중 {P.H}일 동안 매수에 쓰지 않은"
                " 현금의 평균(매도 수입 제외)",
                f"{TOTAL_COL} = {P.H}거래일째 종가에 모두 팔았다고 본 금액의 평균"
                "(쓰지 않은 현금 포함 · 매도 비용 반영)",
                "비용 매수 · 매도 각 0.2% · D1 원시가 기준 · D20 종가 평가 · 정수 주수",
                "평가 20일 안에 분배락이 든 창은 네 방식 모두에서 뺐다(사후 조건 · 미리 피했다는 뜻 아님)",
            ]
            + use,
        },
    ]
    if g["n"]:
        out.append(
            {
                "title": "방식 비교(같은 판단일 차이 · 반올림 전 · 자동 승자 없음)",
                "lines": pairs(res["ledger"]["pairs"][sit]),
            }
        )
    return out + [
        {
            "title": "한계 · 불리했던 사례",
            "lines": worst
            + lost
            + [
                "연결가격은 분배금을 현금으로 따로 얹지 않는 가격 모의",
                "하루하루를 독립 사건으로 세지 않음 · 작은 표본 · 여러 연구에 쓴 기간",
            ],
        },
        sources(pos, res),
    ]


# ── 비교 결론(판정 Q8 · 상세 · 복사 · 첫 화면이 같은 비교 쌍 판정을 씀) ─────────────────────
def conclusion(pairs: dict) -> dict[str, Any]:
    """상세 · 복사의 비교 결론 글 · 10분할 − 5분할 차이(Q8 결론 그대로)."""
    adv, causes = verdicts(pairs)
    if adv:
        text = "회고상 상대 우위 · " + " · ".join(adv)
        if causes:
            text += " · 나머지 우위 미확인"
    else:
        text = f"분할 방식 우위 미확인({' · '.join(CAUSE[v] for v in causes)})"
    p = pairs["split10:split5"]
    a = p["ranges"]["all"]
    gap = None
    if a["ret"] is not None:
        ret, mdd = Fraction(a["ret"]), Fraction(a["mdd"])
        state = {"x_adv": "10분할 우위", "y_adv": "5분할 우위"}.get(
            p["verdict"], CAUSE.get(p["verdict"], "")
        )
        gap = (
            f"10분할 − 5분할 · 순수익률 {fix(ret * 100, 2, True)}%p · 최대낙폭 {fix(mdd * 100, 2, True)}%p"
            f"(양수 = 얕아짐) · {state}"
        )
    return {"text": text, "split_gap": gap}


def verdicts(pp: dict) -> tuple[list[str], list[str]]:
    """판정 Q8 비교 쌍 → (회고상 우위 'A > B' 목록, 우위 미확인 사유 키 · 처음 나온 순)."""
    adv: list[str] = []
    causes: list[str] = []
    for key, p in pp.items():
        x, y = key.split(":")
        v = p["verdict"]
        if v == "x_adv":
            adv.append(f"{CHN[x]} > {CHN[y]}")
        elif v == "y_adv":
            adv.append(f"{CHN[y]} > {CHN[x]}")
        elif v not in causes:
            causes.append(v)
    return adv, causes


# ── 첫 화면 구역(설계 AC5 V3 §2 · §3) ───────────────────────────────────────────────────
def _sec(key: str, head: str, text: str = "", **kw: Any) -> dict[str, Any]:
    out = {"key": key, "head": head, "text": text, "lines": [], "table": None}
    return {**out, "note": None, **kw}


def _pct(x: Any, plus: bool = False) -> str:
    return "—" if x is None else p2(x, plus)


def market_sec(de: dict) -> dict[str, Any]:
    """현재 시장 — 약세장 표기는 기존 '하락 범위 · 최근 약세'일 때만 · 나머지는 기존 상황 글자."""
    m, sit = de["market"], de["situation"]
    name = "약세장" if sit == "weak" else de["situation_text"]
    line = (
        f"최근 {P.WEAK_LAG}거래일 {m['r5_text']} / 최근 {R20}거래일 {m['r20_text']}"
        f" / {P.PEAK_DAYS}거래일 고점 대비 {m['h60_text']}"
    )
    return _sec("market", f"현재 시장: {name}", lines=[line])


def _fits(part: Optional[dict], n: int, cl: int) -> Optional[dict]:
    """보완 집계 상황 칸 — 공식 표본 수 · 묶음 수와 같을 때만(아니면 새 칸만 확인 필요)."""
    return part if part and (part["n"], part["clusters"]) == (n, cl) else None


def entry_sec(f: dict, ev: Optional[dict], why: Optional[str]) -> dict[str, Any]:
    """진입 판단 — 수익 발생일이 비발생일보다 많을 때만 '많았음' · 기간 표(20거래일 = 공식 결과)."""
    n, b, cl = f["n"], f["b"], f["clusters"]
    if not n:
        return _sec("entry", "진입 판단:", " 과거 같은 조건 관측 없음(판단 보류)")
    if 2 * b > n:
        tail = "손실보다 수익이 난 경우가 많았음."
    elif 2 * b < n:
        tail = "수익이 난 경우가 절반보다 적었음."
    else:
        tail = "수익이 난 경우와 나지 않은 경우가 같았음."
    text = f" 과거 비슷한 하락장에서 일괄매수했을 때 {P.H}거래일 후 {tail}"
    ev = _fits(ev, n, cl)

    def cells(fn) -> list[str]:
        return [fn(ev["by"][str(h)]) if ev else NEED for h in HS]

    rows = [
        [
            "수익 발생 비율",
            *cells(lambda x: p1(Fraction(x["pos"], n))),
            p1(Fraction(b, n)),
        ],
        [
            "평균 수익률(비용 후)",
            *cells(lambda x: p2(x["ret_mean"], True)),
            p2(f["ret_mean"], True),
        ],
        [
            f"{_A_PCT}% 이상 추가 하락한 비율",
            *cells(lambda x: p1(Fraction(x["a"], n))),
            p1(Fraction(f["a"], n)),
        ],
        ["평균 추가 하락폭", *cells(lambda x: p2(x["drop_mean"])), p2(f["drop_mean"])],
    ]
    cols = ["과거 KODEX 200 일괄 진입 기준", *[f"{h}거래일" for h in (*HS, P.H)]]
    note = (
        f"과거 {n}일(겹치는 기간을 묶어 {cl}구간) 기준. 현재 수익 확률은 아님."
        " 추가 하락폭은 기준일 가격보다 기간 중 얼마나 더 떨어졌는지를 뜻함."
    )
    if ev is None:
        note += f" {'·'.join(map(str, HS))}거래일 값은 확인 필요({why or '보완 집계 표본 다름'})."
    return _sec(
        "entry", "진입 판단:", text, table={"cols": cols, "rows": rows}, note=note
    )


def order(g: dict, k: str, lab: str) -> str:
    """반올림 전 20일 평균 순서(높은 순) · 같은 값은 '=' 로 묶고 (동률)."""
    v = {c: Fraction(g[c][k]) for c in P.CHOICES}
    parts = []
    for x in sorted(set(v.values()), reverse=True):
        names = [c for c in P.CHOICES if v[c] == x]
        txt = " = ".join(f"{CHN[c]} {p2(x, k == 'ret')}" for c in names)
        parts.append(txt + ("(동률)" if len(names) > 1 else ""))
    return f"{lab}({P.H}일): " + " / ".join(parts)


def adv_text(pp: dict) -> str:
    """Q8 비교 쌍 결론 그대로 — 우위 쌍이 없으면 설계 예시 문장 · 있으면 그 쌍만(전체 승자 없음)."""
    adv: list[tuple[str, str]] = []
    unsure: list[tuple[str, str]] = []
    causes: list[str] = []
    for key, p in pp.items():
        x, y = key.split(":")
        v = p["verdict"]
        if v in ("x_adv", "y_adv"):
            adv.append((x, y) if v == "x_adv" else (y, x))
            continue
        unsure.append((x, y))
        if v not in causes:
            causes.append(v)
    if not adv:
        return (
            "수익과 낙폭을 함께 고려했을 때 분할 방식이 더 좋다는 근거는 확인되지 않음."
        )
    won = " · ".join(f"{CHN[w]} > {CHN[lo]}" for w, lo in adv)
    if not unsure:
        return f"{won} 회고상 상대 우위."
    parts = []
    for w in dict.fromkeys(w for w, _lo in adv):
        opp = [y if x == w else x for x, y in unsure if w in (x, y)]
        if opp:
            parts.append(f"{CHN[w]}의 {'·'.join(CHN[o] for o in opp)} 대비")
    rest = ", ".join(parts) if parts else "나머지 비교의"
    why = " · ".join(SUM_CAUSE[v] for v in causes)
    return f"{won}만 회고상 상대 우위 · {rest} 우위는 미확인({why})."


def method_sec(
    g: dict, pp: dict, lv: Optional[dict], why: Optional[str]
) -> dict[str, Any]:
    """진입 방식 — 같은 기간 100만 원(원가격) · 순서 두 줄 · 기간 표(20일 · 낙폭 · 현금 = 공식 결과).

    20일 후 총액 = 원금 × (1 + 공식 20일 평균 수익률) · 판단일마다 원금이 같아 날짜별 20일 후 금액
    (쓰지 않은 현금 + 20거래일째 종가 매도 · 매도 비용 반영)의 평균과 정확히 같다."""
    head = "진입 방식: 같은 기간 100만 원 비교"
    n, cl = g["n"], g["clusters"]
    if not n:
        return _sec("method", head, " · 원가격 비교일 없음")
    lv = _fits(lv, n, cl)
    rows = []
    for c in P.CHOICES:
        by = lv["by"][c] if lv else None
        rows.append(
            [
                CHN[c],
                *[
                    p2(Fraction(by[str(h)]["ret_mean"]), True) if by else NEED
                    for h in HS
                ],
                p2(Fraction(g[c]["ret"]), True),
                p1(Fraction(by[str(P.H)]["pos"], n)) if by else NEED,
                p2(Fraction(g[c]["mdd"])),
                fix(Fraction(g[c]["cash"]), 0) + "원",
                fix(P.PRINCIPAL * (1 + Fraction(g[c]["ret"])), 0) + "원",
            ]
        )
    cols = ["방식", *[f"{h}일 수익률" for h in (*HS, P.H)]]
    cols += [f"{P.H}일 수익 발생 비율", f"{P.H}일 최대낙폭", CASH_COL, TOTAL_COL]
    note = (
        f"과거 원가격 비교 {n}일({cl}구간)의 평균. {CHN['wait']}의 첫 {P.WAIT_DAY - 1}일은"
        " 현금 상태이므로 규칙상 0%. 분할의 작은 낙폭에는 현금을 많이 남긴 영향도 있음. "
        + adv_text(pp)
    )
    if lv is None:
        note += f" 기간별 수익률 · 수익 발생 비율은 확인 필요({why or '보완 집계 표본 다름'})."
    lines = [order(g, "ret", "수익률 높은 순"), order(g, "mdd", "낙폭 작은 순")]
    return _sec(
        "method", head, lines=lines, table={"cols": cols, "rows": rows}, note=note
    )


def ml_sec(events: list[dict]) -> dict[str, Any]:
    """ML 예측 — 두 목표가 함께 미표시이고 사유가 같으면 한 줄 · 다르면 목표별 쉬운 말.

    숫자는 표시 허용일 때만 목표별 'ML 추정' · '전향 미확인' · 같은 확률대 실제 발생과 함께."""
    by = {e["key"]: e["ml"] for e in events if e["ml"]}
    ms = [(SUM_EVN[k], by[k]) for k in ("b", "a") if k in by]
    whys = {m["why"] for _lab, m in ms if not m["shown"]}
    if ms and all(not m["shown"] for _lab, m in ms) and len(whys) == 1:
        return _sec("ml", "ML 예측:", f" {_plain(whys.pop())}.")
    lines = [
        (
            f"{lab} · ML 추정 {m['text']} · 전향 미확인 · {m['same']}"
            if m["shown"]
            else f"{lab} · {_plain(m['why'])}"
        )
        for lab, m in ms
    ]
    return _sec("ml", "ML 예측:", lines=lines)


def _plain(why: Optional[str]) -> str:
    return ML_PLAIN.get(why or "", f"예측 미확인({why or '사유 확인 불가'})")


def view(
    de: dict,
    f: Optional[dict] = None,
    g: Optional[dict] = None,
    pp: Optional[dict] = None,
    hz: Optional[dict] = None,
    why: Optional[str] = None,
) -> list[dict[str, Any]]:
    """카드 첫 화면 — 현재 시장 → 진입 판단(기간 표) → 진입 방식(순서 · 기간 표) → ML 예측(설계 AC5 V3 §2).

    구역 = 굵은 머리(head) · 이어지는 글(text) · 줄(lines) · 표(table) · 주의(note).
    연구 값이 없으면(연구 근거 확인 필요 · 범위 밖) 현재 시장만 · 보완 집계가 없으면 그 칸만 확인 필요."""
    out = [market_sec(de)]
    if f is None:
        return out
    sit = de["situation"]
    out.append(entry_sec(f, hz["events"][sit] if hz else None, why))
    if g is not None:
        out.append(method_sec(g, pp or {}, hz["ledger"][sit] if hz else None, why))
    return out + [ml_sec(de["events"])]


def _cnt(x: dict, n: int) -> str:
    out = [
        f"{lab} {x[k]}일({p1(Fraction(x[k], n))})"
        for k, lab in (("pos", "수익"), ("neg", "손실"))
    ]
    return "\n".join(out + ([f"0% {x['zero']}일"] if x["zero"] else []))


def horizon_detail(
    f: dict, ev: Optional[dict], g: Optional[dict], lv: Optional[dict]
) -> list[dict[str, Any]]:
    """[판정 근거 펼치기] 기간별 표 — 수익 · 손실 · 0% 건수와 비율 · 최종 손실 비율 · 수익일 · 손실일 평균."""
    out = []
    ev = _fits(ev, f["n"], f["clusters"])
    if ev and f["n"]:
        n, rows = f["n"], []
        for h in (*HS, P.H):
            x = ev["by"][str(h)]
            rows.append(
                [f"{h}거래일", f"{x['pos']}일", f"{x['neg']}일", f"{x['zero']}일"]
                + [
                    p1(Fraction(x["neg"], n)),
                    _pct(x["gain_mean"], True),
                    _pct(x["loss_mean"]),
                ]
            )
        cols = [
            "기간",
            "수익",
            "손실",
            "0%",
            "최종 손실 비율",
            "수익일 평균",
            "손실일 평균",
        ]
        out.append(
            {
                "title": "기간별 과거 관측(일괄 진입 · 연결가격)",
                "lines": [f"순수익 0% 는 수익 · 손실에 넣지 않음 · {n}일 기준"],
                "table": {"cols": cols, "rows": rows},
            }
        )
    lv = _fits(lv, g["n"], g["clusters"]) if g else None
    if lv and g and g["n"]:
        n = g["n"]
        rows = [
            [CHN[c], *[_cnt(lv["by"][c][str(h)], n) for h in (*HS, P.H)]]
            for c in P.CHOICES
        ]
        out.append(
            {
                "title": "기간별 100만 원 비교(원가격)",
                "lines": [
                    f"그날 종가 뒤 평가(남은 보유는 매도 비용 반영) · {n}일 기준"
                ],
                "table": {
                    "cols": ["방식", *[f"{h}일" for h in (*HS, P.H)]],
                    "rows": rows,
                },
            }
        )
    return out
