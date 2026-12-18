"""POC8-06 독립 검산 — 검산 쪽 다시 계산 · 기록 꼴 · 첫 장 · 보고서 글 · 대조(실행 쪽 report · study 를 부르지 않음).

실수는 |차이| ≤ 1e-9 · 그 밖(정수 · 글자 · 참거짓 · 분수 글자)은 같아야 한다. JSON 종류(정수 · 실수 · 참거짓)도 대조한다.
"""

from __future__ import annotations

from fractions import Fraction
from pathlib import Path
from typing import Any

from app.drawdown_entry import verify_calc as VC
from app.drawdown_entry import verify_outcome as VO

TOL = 1e-9
SITN = {"weak": "고점 대비 하락 · 최근 약세", "nonweak": "고점 대비 하락 · 최근 비하락"}
EVT = {
    "a": "20일 내 추가 5% 하락(최저 종가)",
    "b": "20일 뒤 비용 후 수익 양수",
    "both": "둘 다(동시 발생)",
}
CH = {"lump": "일괄", "wait": "5거래일 대기", "split5": "5분할", "split10": "10분할"}
RG = {
    "all": "전체",
    "prep": "준비(~2020)",
    "A": "확인 A(2021~2023)",
    "B": "확인 B(2024~)",
    "cl": "묶음 같은 비중",
}
WY = {
    "no_rows": "학습 행 없음",
    "one_class": "학습에 한쪽 결과만",
    "convergence": "수렴 경고",
    "cluster_short": "시험 묶음 부족",
    "missing_pred": "예측 없는 시험일",
    "no_gain": "과거 비율 대비 개선 부족",
    "calibration": "예측 평균과 실제 비율 차이 큼",
}
VD = {
    "x_adv": "{x} 회고상 상대 우위(네 범위 모두 수익 · 낙폭 불리하지 않음)",
    "y_adv": "{y} 회고상 상대 우위(네 범위 모두 수익 · 낙폭 불리하지 않음)",
    "conflict": "수익과 낙폭이 엇갈림 · 우위 미확인",
    "partial": "일부 범위만 앞섬 · 우위 미확인",
    "tie": "동률 · 우위 미확인",
    "sample_short": "묶음 부족 · 우위 미확인",
}
CHOICES = ("lump", "wait", "split5", "split10")


# ── 기록 꼴(검산 쪽) ─────────────────────────────────────────────────────────────────
def _w(mil: int) -> str:
    return f"{'-' if mil < 0 else ''}{abs(mil) // 1000}.{abs(mil) % 1000:03d}"


def norm(x: Any) -> Any:
    if x is None or isinstance(x, (bool, int, float, str)):
        return x
    if isinstance(x, Fraction):
        return f"{x.numerator}/{x.denominator}"
    if isinstance(x, dict):
        return {str(k): norm(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [norm(v) for v in x]
    raise TypeError(type(x).__name__)


def _acct_json(a: dict) -> dict:
    out = {
        "end": _w(a["end"]),
        "pnl": _w(a["pnl"]),
        "ret": a["ret"],
        "mdd": a["mdd"],
        "buys": a["buys"],
        "cash": _w(a["cash"]),
        "held": a["held"],
        "log": [[d, i, p, q, h, _w(s)] for d, i, p, q, h, s in a["log"]],
    }
    for k in ("plan", "zero_levels", "bought_levels", "all_used", "cash_zero"):
        if k in a:
            out[k] = a[k]
    return out


def recompute(base: Path) -> tuple[list, dict, dict]:
    """(판단일별 근거표 · 결과 · 손익 전 수) — JSON 꼴."""
    return from_src(VC.load(base))


def pre_counts(src: dict) -> dict:
    """손익 전 사전 집계만(사건 · 예측 · 장부를 계산하지 않음 · count · lock · run 의 독립 다시 셈)."""
    st = VC.structure(src)
    return norm(VC.counts(st, VC.raw_windows(st, src)))


def from_src(src: dict) -> tuple[list, dict, dict]:
    st = VC.structure(src)
    raw = VC.raw_windows(st, src)
    pre = VC.counts(st, raw)
    ev = VC.events(st, src)
    ml, preds = VO.ml(st, ev)
    win, summ, pairs = VO.ledger(st, raw)
    days = []
    for t in sorted(ev):
        r = dict(ev[t])
        r["pred"] = {}
        for e in ("a", "b"):
            p = preds.get((r["situ"], e, r["j"]))
            r["pred"][e] = (
                None if p is None else {"base": p["base"], "model": p["model"]}
            )
        r["raw"] = (
            None if t not in raw else {"kind": raw[t]["kind"], "ex": raw[t]["ex"]}
        )
        r["ledger"] = (
            None
            if t not in win
            else {c: _acct_json(a) for c, a in win[t]["choices"].items()}
        )
        r["base_open"] = None if t not in win else win[t]["base"]
        days.append(r)
    res = {
        "counts": pre,
        "freq": VC.freq(st, ev),
        "ml": ml,
        "ledger": {"summary": summ, "pairs": pairs},
    }
    return norm(days), norm(res), norm(pre)


# ── 첫 장 · 보고서(검산 쪽 서식) ──────────────────────────────────────────────────────
def _r(x: Fraction, places: int) -> int:
    n = int((2 * abs(x) * 10**places + 1) // 2)
    return -n if x < 0 else n


def _fx(x: Any, places: int = 2, plus: bool = False) -> str:
    n = _r(Fraction(x), places)
    s = "-" if n < 0 else ("+" if plus and n > 0 else "")
    a, b = divmod(abs(n), 10**places)
    return f"{s}{a:,}.{b:0{places}d}" if places else f"{s}{a:,}"


def _pc(x: Any) -> str:
    return _fx(Fraction(x) * 100) + "%"


def _ppt(x: Any) -> str:
    return _fx(Fraction(x) * 100, 2, True) + "%p"


def _rate(k: int, n: int) -> str:
    return f"{_pc(Fraction(k, n))} ({k}/{n}일)" if n else "해당 없음"


def _won0(x: Any) -> str:
    return _fx(Fraction(x), 0) + "원"


def first_page(res: dict) -> dict:
    lead, evs, mls, lgs, prs = [], {}, {}, {}, {}
    for sit in ("weak", "nonweak"):
        f = res["freq"][sit]["ranges"]["all"]
        lead.append(
            f"{SITN[sit]}: 과거 {f['n']}일({f['clusters']}묶음 · 연결가격) 중 "
            "20일 내 추가 5% 하락 "
            f"{_rate(f['a'], f['n'])} · 20일 뒤 비용 후 수익 양수 {_rate(f['b'], f['n'])} · "
            f"둘 다 {_rate(f['both'], f['n'])}."
        )
        evs[sit] = [[EVT[e], _rate(f[e], f["n"])] for e in ("a", "b", "both")]
        evs[sit].append(
            [
                "추가 하락폭 평균 · 중앙값",
                f"{_pc(f['drop_mean'])} · {_pc(f['drop_median'])}",
            ]
        )
        evs[sit].append(
            [
                "20일 순수익률 평균 · 중앙값",
                f"{_pc(f['ret_mean'])} · {_pc(f['ret_median'])}",
            ]
        )
        rows = []
        for e in ("a", "b"):
            m = res["ml"][sit][e]
            if m["show"]:
                txt = "표시 조건 1 ~ 5 충족(지금 값은 화면에서 조건 6 ~ 8 확인)"
            else:
                txt = "미확인 · " + " · ".join(
                    f"조건 {c['no']} {WY[c['why']]}"
                    for c in m["conditions"]
                    if not c["ok"]
                )
            rows.append([EVT[e], txt])
        mls[sit] = rows
        g = res["ledger"]["summary"][sit]["all"]
        lgs[sit] = {
            "sample": (
                f"원가격 {g['n']}일 · {g['clusters']}묶음"
                if g["n"]
                else "원가격 창 없음"
            ),
            "rows": (
                [
                    [
                        CH[c],
                        _pc(g[c]["ret"]),
                        _pc(g[c]["mdd"]),
                        _won0(g[c]["cash"]),
                        _fx(g[c]["buys"]),
                    ]
                    for c in CHOICES
                ]
                if g["n"]
                else []
            ),
        }
        lines = []
        for key, p in res["ledger"]["pairs"][sit].items():
            x, y = key.split(":")
            v = VD[p["verdict"]].format(x=CH[x], y=CH[y])
            a = p["ranges"]["all"]
            line = f"{CH[x]} 대 {CH[y]}: {v}"
            if a["ret"] is not None:
                line += f" · 전체 평균 차이 순수익률 {_ppt(a['ret'])} · 최대낙폭 {_ppt(a['mdd'])}"
            lines.append(line)
        prs[sit] = lines
    notes = [
        "POC8-01 의 18/25 는 '바로 진입 대 한 주 대기' 상대 성과 빈도다. 이번 발생 비율(수익 양수인 날의 비율)과 다른 값이다.",
        "연결가격은 분배금을 현금으로 따로 얹지 않는 가격 모의다. 100만 원 장부는 원가격 · 정수 주수다(분모가 다름).",
        "분배락이 평가 20일 안에 든 원가격 창은 네 선택 모두에서 뺐다. 사후 자료 조건이며 그 분배락을 피했다는 뜻이 아니다.",
        "분할의 낙폭 감소에는 적게 · 늦게 투자한 영향이 들어 있다.",
        "한 번의 하락이 여러 판단일을 만들고 20일 창이 겹친다. 판단일 수를 독립 사건 수로 읽지 않는다.",
    ]
    return {
        "lead": lead,
        "events": evs,
        "ml": mls,
        "ledger": lgs,
        "pairs": prs,
        "notes": notes,
    }


def _tb(head, rows) -> list[str]:
    out = [
        "| " + " | ".join(head) + " |",
        "| " + " | ".join("---" for _ in head) + " |",
    ]
    return out + ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]


def report_md(res: dict, fp: dict) -> str:
    out = [
        "# POC8-06 하락장 신규 진입 점검과 분할 매수 비교 · 공식 연구 보고",
        "",
        "## 1. 결과 첫 장",
        "",
    ]
    out += [f"- {x}" for x in fp["lead"]] + [""]
    for sit in ("weak", "nonweak"):
        out += (
            [f"### {SITN[sit]}", ""]
            + _tb(("사건", "과거 발생 비율"), fp["events"][sit])
            + [""]
        )
        out += _tb(("ML 참고 추정", "표시 조건"), fp["ml"][sit]) + [""]
        out += [f"- 100만 원 진입 방식 비교 · {fp['ledger'][sit]['sample']}", ""]
        out += _tb(
            (
                "방식",
                "평균 순수익률",
                "평균 최대낙폭",
                "평균 미투입 현금",
                "평균 매수 횟수",
            ),
            fp["ledger"][sit]["rows"],
        ) + [""]
        out += [f"- {x}" for x in fp["pairs"][sit]] + [""]
    out += ["### 읽는 법 · 한계", ""] + [f"- {x}" for x in fp["notes"]] + [""]
    out += ["## 2. 상황 · 범위별 발생 빈도(연결가격)", ""]
    rows = []
    for sit in ("weak", "nonweak"):
        for rng in ("all", "prep", "A", "B"):
            f = res["freq"][sit]["ranges"][rng]
            if not f["n"]:
                rows.append([SITN[sit], RG[rng], 0, 0] + ["—"] * 5)
            else:
                rows.append(
                    [
                        SITN[sit],
                        RG[rng],
                        f["n"],
                        f["clusters"],
                        _rate(f["a"], f["n"]),
                        _rate(f["b"], f["n"]),
                        _rate(f["both"], f["n"]),
                        _pc(f["drop_mean"]),
                        _pc(f["ret_mean"]),
                    ]
                )
    out += _tb(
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
    out += ["", "## 3. ML 시간순 평가(Brier · 낮을수록 좋음)", ""]
    rows = []
    for sit in ("weak", "nonweak"):
        for e in ("a", "b"):
            for rng in ("all", "A", "B"):
                m = res["ml"][sit][e]["ranges"][rng]
                b, c, g = m["brier"], m["brier_cl"], m["gap"]
                rows.append(
                    [
                        SITN[sit],
                        EVT[e],
                        RG[rng],
                        m["n"],
                        m["clusters"],
                        m["missing"],
                        (
                            "—"
                            if b is None
                            else f"{_fx(b['base'], 4)} / {_fx(b['model'], 4)}"
                        ),
                        (
                            "—"
                            if c is None
                            else f"{_fx(c['base'], 4)} / {_fx(c['model'], 4)}"
                        ),
                        "—" if g is None else _ppt(g["model"]),
                    ]
                )
    out += _tb(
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
    out += ["", "## 4. 100만 원 네 선택(원가격)", ""]
    rows = []
    for sit in ("weak", "nonweak"):
        for rng in ("all", "A", "B", "cl"):
            g = res["ledger"]["summary"][sit][rng]
            if not g["n"]:
                continue
            for c in CHOICES:
                x = g[c]
                use = (
                    f"{x['all_used']} · {x['cash_zero']} · {x['zero_levels']}"
                    if c.startswith("split")
                    else "—"
                )
                rows.append(
                    [
                        SITN[sit],
                        RG[rng],
                        g["n"],
                        CH[c],
                        _pc(x["ret"]),
                        _pc(x["mdd"]),
                        _won0(x["cash"]),
                        _fx(x["buys"]),
                        f"{x['worst'][0]} {_won0(x['worst'][1])}",
                        use,
                    ]
                )
    out += _tb(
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
    out += ["", "## 5. 비교 쌍(같은 J 차이 · 낙폭은 얕아지면 양수)", ""]
    rows = []
    for sit in ("weak", "nonweak"):
        for key, p in res["ledger"]["pairs"][sit].items():
            x, y = key.split(":")
            for rng in ("all", "A", "B", "cl"):
                r = p["ranges"][rng]
                rows.append(
                    [
                        SITN[sit],
                        f"{CH[x]} − {CH[y]}",
                        RG[rng],
                        r["n"],
                        "—" if r["ret"] is None else _ppt(r["ret"]),
                        "—" if r["mdd"] is None else _ppt(r["mdd"]),
                        r["state"],
                    ]
                )
    out += _tb(
        ("상황", "쌍", "범위", "판단일", "순수익률 차이", "최대낙폭 차이", "상태"), rows
    )
    out += ["", "## 6. 분배락으로 뺀 창 · D1 만 분배락", ""]
    out += [
        f"- J {j} → D1 {d1} · {SITN[s]}" for j, d1, s in res["counts"]["raw_d1_only"]
    ] + [""]
    return "\n".join(out)


# ── 대조 ───────────────────────────────────────────────────────────────────────────
def diff(a: Any, b: Any, path: str = "") -> list[str]:
    """a = 기록 · b = 검산 기대값. 실수만 1e-9 허용 · 종류까지 같아야 함."""
    if isinstance(b, bool) or isinstance(a, bool):
        return [] if type(a) is type(b) and a == b else [f"{path}: {a!r} ≠ {b!r}"]
    if isinstance(b, float) or isinstance(a, float):
        if type(a) is not float or type(b) is not float:
            return [f"{path}: 종류 {type(a).__name__} ≠ {type(b).__name__}"]
        return [] if abs(a - b) <= TOL else [f"{path}: {a!r} ≠ {b!r}"]
    if isinstance(b, dict):
        if not isinstance(a, dict):
            return [f"{path}: 종류 다름"]
        out = [f"{path}.{k}: 칸 다름" for k in sorted(set(a) ^ set(b))]
        for k in sorted(set(a) & set(b)):
            out += diff(a[k], b[k], f"{path}.{k}")
        return out
    if isinstance(b, list):
        if not isinstance(a, list) or len(a) != len(b):
            return [f"{path}: 목록 길이 · 종류 다름"]
        out = []
        for i, (x, y) in enumerate(zip(a, b)):
            out += diff(x, y, f"{path}[{i}]")
        return out
    return [] if type(a) is type(b) and a == b else [f"{path}: {a!r} ≠ {b!r}"]
