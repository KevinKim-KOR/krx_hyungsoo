"""POC8-06 결과 첫 장 · 보고서 · 기록 꼴(실행 쪽 서식 — 검산은 verify 가 따로 그림).

비율 · 평균은 반올림 전 값으로 판정하고 이 서식에서만 반올림한다(0.5 는 0 에서 먼 쪽).
분수는 'p/q' 글자 · 금액은 1/1000원 글자 · 실수는 JSON 실수로 남긴다.
"""

from __future__ import annotations

from fractions import Fraction
from typing import Any, Optional, Sequence

from app.drawdown_entry import protocol as P

SIT = {"weak": "고점 대비 하락 · 최근 약세", "nonweak": "고점 대비 하락 · 최근 비하락"}
EVN = {
    "a": "20일 내 추가 5% 하락(최저 종가)",
    "b": "20일 뒤 비용 후 수익 양수",
    "both": "둘 다(동시 발생)",
}
CHN = {"lump": "일괄", "wait": "5거래일 대기", "split5": "5분할", "split10": "10분할"}
RNG = {
    "all": "전체",
    "prep": "준비(~2020)",
    "A": "확인 A(2021~2023)",
    "B": "확인 B(2024~)",
    "cl": "묶음 같은 비중",
}
WHY = {
    "no_rows": "학습 행 없음",
    "one_class": "학습에 한쪽 결과만",
    "convergence": "수렴 경고",
    "cluster_short": "시험 묶음 부족",
    "missing_pred": "예측 없는 시험일",
    "no_gain": "과거 비율 대비 개선 부족",
    "calibration": "예측 평균과 실제 비율 차이 큼",
}
VERDICT = {
    "x_adv": "{x} 회고상 상대 우위(네 범위 모두 수익 · 낙폭 불리하지 않음)",
    "y_adv": "{y} 회고상 상대 우위(네 범위 모두 수익 · 낙폭 불리하지 않음)",
    "conflict": "수익과 낙폭이 엇갈림 · 우위 미확인",
    "partial": "일부 범위만 앞섬 · 우위 미확인",
    "tie": "동률 · 우위 미확인",
    "sample_short": "묶음 부족 · 우위 미확인",
}


# ── 기록 꼴 ─────────────────────────────────────────────────────────────────────────
def won(mil: int) -> str:
    n = int(mil)
    return f"{'-' if n < 0 else ''}{abs(n) // 1000}.{abs(n) % 1000:03d}"


def plain(obj: Any) -> Any:
    """분수 → 'p/q' · 튜플 → 목록(JSON 꼴)."""
    if isinstance(obj, bool) or obj is None or isinstance(obj, (int, float, str)):
        return obj
    if isinstance(obj, Fraction):
        return f"{obj.numerator}/{obj.denominator}"
    if isinstance(obj, dict):
        return {str(k): plain(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [plain(v) for v in obj]
    raise TypeError(f"기록 꼴 아님: {type(obj).__name__}")


def ledger_day(acc: dict) -> dict[str, Any]:
    out = {
        "end": won(acc["end"]),
        "pnl": won(acc["pnl"]),
        "ret": acc["ret"],
        "mdd": acc["mdd"],
        "buys": acc["buys"],
        "cash": won(acc["cash"]),
        "held": acc["held"],
        "log": [[d, k, px, q, how, won(sp)] for d, k, px, q, how, sp in acc["log"]],
    }
    for k in ("plan", "zero_levels", "bought_levels", "all_used", "cash_zero"):
        if k in acc:
            out[k] = acc[k]
    return out


# ── 수 글자 ─────────────────────────────────────────────────────────────────────────
def _round(x: Fraction, places: int) -> int:
    n = int((2 * abs(x) * 10**places + 1) // 2)
    return -n if x < 0 else n


def fix(x: Any, places: int = 2, plus: bool = False) -> str:
    n = _round(Fraction(x), places)
    sign = "-" if n < 0 else ("+" if plus and n > 0 else "")
    ip, fp = divmod(abs(n), 10**places)
    return f"{sign}{ip:,}.{fp:0{places}d}" if places else f"{sign}{ip:,}"


def pct(x: Any, plus: bool = False) -> str:
    return fix(Fraction(x) * 100, 2, plus) + "%"


def pp(x: Any) -> str:
    return fix(Fraction(x) * 100, 2, True) + "%p"


def rate(k: int, n: int) -> str:
    return f"{pct(Fraction(k, n))} ({k}/{n}일)" if n else "해당 없음"


def wonf(x: Any) -> str:
    return fix(Fraction(x), 0) + "원"


# ── 첫 장 ───────────────────────────────────────────────────────────────────────────
def _ml_text(m: dict) -> str:
    if m["show"]:
        return "표시 조건 1 ~ 5 충족(지금 값은 화면에서 조건 6 ~ 8 확인)"
    bad = [c for c in m["conditions"] if not c["ok"]]
    return "미확인 · " + " · ".join(f"조건 {c['no']} {WHY[c['why']]}" for c in bad)


def _pair_line(key: str, p: dict) -> str:
    x, y = key.split(":")
    v = VERDICT[p["verdict"]].format(x=CHN[x], y=CHN[y])
    a = p["ranges"]["all"]
    if a["ret"] is None:
        return f"{CHN[x]} 대 {CHN[y]}: {v}"
    return f"{CHN[x]} 대 {CHN[y]}: {v} · 전체 평균 차이 순수익률 {pp(a['ret'])} · 최대낙폭 {pp(a['mdd'])}"


def first_page(res: dict) -> dict[str, Any]:
    out: dict[str, Any] = {
        "lead": [],
        "events": {},
        "ml": {},
        "ledger": {},
        "pairs": {},
    }
    for sit in P.SITS:
        f = res["freq"][sit]["ranges"]["all"]
        lg = res["ledger"]["summary"][sit]["all"]
        out["lead"].append(
            f"{SIT[sit]}: 과거 {f['n']}일({f['clusters']}묶음 · 연결가격) 중 "
            f"20일 내 추가 5% 하락 {rate(f['a'], f['n'])} · 20일 뒤 비용 후 수익 양수 {rate(f['b'], f['n'])} · "
            f"둘 다 {rate(f['both'], f['n'])}."
        )
        out["events"][sit] = [
            [EVN[e], rate(f[e], f["n"])] for e in ("a", "b", "both")
        ] + [
            [
                "추가 하락폭 평균 · 중앙값",
                f"{pct(f['drop_mean'])} · {pct(f['drop_median'])}",
            ],
            [
                "20일 순수익률 평균 · 중앙값",
                f"{pct(f['ret_mean'])} · {pct(f['ret_median'])}",
            ],
        ]
        out["ml"][sit] = [[EVN[e], _ml_text(res["ml"][sit][e])] for e in P.EVENTS]
        out["ledger"][sit] = {
            "sample": (
                f"원가격 {lg['n']}일 · {lg['clusters']}묶음"
                if lg["n"]
                else "원가격 창 없음"
            ),
            "rows": (
                [
                    [
                        CHN[c],
                        pct(lg[c]["ret"]),
                        pct(lg[c]["mdd"]),
                        wonf(lg[c]["cash"]),
                        fix(lg[c]["buys"]),
                    ]
                    for c in P.CHOICES
                ]
                if lg["n"]
                else []
            ),
        }
        out["pairs"][sit] = [
            _pair_line(k, v) for k, v in res["ledger"]["pairs"][sit].items()
        ]
    out["notes"] = [
        "POC8-01 의 18/25 는 '바로 진입 대 한 주 대기' 상대 성과 빈도다. 이번 발생 비율(수익 양수인 날의 비율)과 다른 값이다.",
        "연결가격은 분배금을 현금으로 따로 얹지 않는 가격 모의다. 100만 원 장부는 원가격 · 정수 주수다(분모가 다름).",
        "분배락이 평가 20일 안에 든 원가격 창은 네 선택 모두에서 뺐다. 사후 자료 조건이며 그 분배락을 피했다는 뜻이 아니다.",
        "분할의 낙폭 감소에는 적게 · 늦게 투자한 영향이 들어 있다.",
        "한 번의 하락이 여러 판단일을 만들고 20일 창이 겹친다. 판단일 수를 독립 사건 수로 읽지 않는다.",
    ]
    return out


# ── 보고서 ──────────────────────────────────────────────────────────────────────────
def _md(head: Sequence[str], rows: Sequence[Sequence[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(head) + " |",
        "| " + " | ".join("---" for _ in head) + " |",
    ]
    return out + ["| " + " | ".join(str(x) for x in r) + " |" for r in rows]


def _opt(x: Optional[Any], f) -> str:
    return "—" if x is None else f(x)


def report_md(res: dict, fp: dict) -> str:
    L = [
        "# POC8-06 하락장 신규 진입 점검과 분할 매수 비교 · 공식 연구 보고",
        "",
        "## 1. 결과 첫 장",
        "",
    ]
    L += [f"- {x}" for x in fp["lead"]] + [""]
    for sit in P.SITS:
        L += (
            [f"### {SIT[sit]}", ""]
            + _md(("사건", "과거 발생 비율"), fp["events"][sit])
            + [""]
        )
        L += _md(("ML 참고 추정", "표시 조건"), fp["ml"][sit]) + [""]
        lg = fp["ledger"][sit]
        L += [f"- 100만 원 진입 방식 비교 · {lg['sample']}", ""]
        L += _md(
            (
                "방식",
                "평균 순수익률",
                "평균 최대낙폭",
                "평균 미투입 현금",
                "평균 매수 횟수",
            ),
            lg["rows"],
        ) + [""]
        L += [f"- {x}" for x in fp["pairs"][sit]] + [""]
    L += ["### 읽는 법 · 한계", ""] + [f"- {x}" for x in fp["notes"]] + [""]
    L += ["## 2. 상황 · 범위별 발생 빈도(연결가격)", ""]
    rows = []
    for sit in P.SITS:
        for rng in P.RANGES:
            f = res["freq"][sit]["ranges"][rng]
            if not f["n"]:
                rows.append([SIT[sit], RNG[rng], 0, 0, "—", "—", "—", "—", "—"])
                continue
            rows.append(
                [
                    SIT[sit],
                    RNG[rng],
                    f["n"],
                    f["clusters"],
                    rate(f["a"], f["n"]),
                    rate(f["b"], f["n"]),
                ]
                + [rate(f["both"], f["n"]), pct(f["drop_mean"]), pct(f["ret_mean"])]
            )
    L += _md(
        (
            "상황",
            "범위",
            "판단일",
            "묶음",
            "추가 하락",
            "20일 수익 양수",
            "둘 다",
            "추가 하락폭 평균",
            "순수익률 평균",
        ),
        rows,
    )
    L += ["", "## 3. ML 시간순 평가(Brier · 낮을수록 좋음)", ""]
    rows = []
    for sit in P.SITS:
        for ev in P.EVENTS:
            m = res["ml"][sit][ev]
            for rng in ("all", "A", "B"):
                r = m["ranges"][rng]
                br, bc, g = r["brier"], r["brier_cl"], r["gap"]
                rows.append(
                    [SIT[sit], EVN[ev], RNG[rng], r["n"], r["clusters"], r["missing"]]
                    + [
                        _opt(
                            br, lambda v: f"{fix(v['base'], 4)} / {fix(v['model'], 4)}"
                        )
                    ]
                    + [
                        _opt(
                            bc, lambda v: f"{fix(v['base'], 4)} / {fix(v['model'], 4)}"
                        )
                    ]
                    + [_opt(g, lambda v: pp(v["model"]))]
                )
    L += _md(
        (
            "상황",
            "사건",
            "범위",
            "시험일",
            "묶음",
            "예측 없음",
            "Brier 기준선/모델",
            "묶음 같은 비중",
            "보정 차이",
        ),
        rows,
    )
    L += ["", "## 4. 100만 원 네 선택(원가격)", ""]
    rows = []
    for sit in P.SITS:
        for rng in ("all", "A", "B", "cl"):
            g = res["ledger"]["summary"][sit][rng]
            for c in P.CHOICES:
                if not g["n"]:
                    continue
                x = g[c]
                rows.append(
                    [
                        SIT[sit],
                        RNG[rng],
                        g["n"],
                        CHN[c],
                        pct(x["ret"]),
                        pct(x["mdd"]),
                        wonf(x["cash"]),
                    ]
                    + [fix(x["buys"]), f"{x['worst'][0]} {wonf(x['worst'][1])}"]
                    + [
                        (
                            f"{x['all_used']} · {x['cash_zero']} · {x['zero_levels']}"
                            if c in P.SPLITS
                            else "—"
                        )
                    ]
                )
    L += _md(
        (
            "상황",
            "범위",
            "판단일",
            "방식",
            "순수익률",
            "최대낙폭",
            "미투입 현금",
            "매수 횟수",
            "가장 많이 잃은 날",
            "모두 사용 · 현금 0원 · 0주 차수",
        ),
        rows,
    )
    L += ["", "## 5. 비교 쌍(같은 J 차이 · 낙폭은 얕아지면 양수)", ""]
    rows = []
    for sit in P.SITS:
        for key, p in res["ledger"]["pairs"][sit].items():
            x, y = key.split(":")
            for rng in ("all", "A", "B", "cl"):
                r = p["ranges"][rng]
                rows.append(
                    [
                        SIT[sit],
                        f"{CHN[x]} − {CHN[y]}",
                        RNG[rng],
                        r["n"],
                        _opt(r["ret"], pp),
                        _opt(r["mdd"], pp),
                        r["state"],
                    ]
                )
    L += _md(
        ("상황", "쌍", "범위", "판단일", "순수익률 차이", "최대낙폭 차이", "상태"), rows
    )
    L += ["", "## 6. 분배락으로 뺀 창 · D1 만 분배락", ""]
    L += [
        f"- J {j} → D1 {d1} · {SIT[s]}" for j, d1, s in res["counts"]["raw_d1_only"]
    ] + [""]
    return "\n".join(L)
