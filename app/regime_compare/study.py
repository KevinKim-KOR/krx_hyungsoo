"""분모 · 공식 비교 · 결과 첫 장(설계 V1 §5 · PLAN V1 §3 · §5 · §6 · §8 · 판정 §3 AC1 ~ AC3).

```text
counts    성과 없이 — 판단일 · 상황(반등 우선) · 사유 · 급락 사례 · 연도 · 제외 · 추세 행동 · 가린 재분류 차이 · 사팔 깔때기
compute   같은 판단일 · 같은 현금 · 세 선택 → 주별 근거 행 · 상황별 요약 · 결과 첫 장(first_page)
```
"""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any, Optional

from app.drawdown_reentry.data import Line
from app.regime_compare import regimes as RG
from app.regime_compare import sapal as SP
from app.regime_compare import weekly as WK
from app.entry_timing.protocol import VERSION
from app.regime_compare.protocol import (
    ADOPTION,
    AXIS_END,
    KOSPI_BOARD,
    SAPAL_OBS,
    CASE_DAY,
    GROUP_NAMES,
    J_FIRST,
    J_LAST,
    PRICE_NOTE,
    READ_NOTE,
    TIE,
    WAIT,
    WHY,
    CheckRequired,
)


def _weeks(line: Line) -> tuple[list[int], list[int], dict[int, dict[str, Any]]]:
    ss = RG.cases(line.k)
    js = RG.week_ends(line.dates, J_FIRST, J_LAST)
    return js, ss, {j: RG.classify(line.k, j, ss) for j in js}


def _copy_vs_db(line: Line, market: dict[str, Any]) -> dict[str, Any]:
    """코스피 사본(공통 구간)과 맥 시세 DB 코스피 — 겹치는 날 1/100 단위 차이 수."""
    from app.drawdown_reentry.data import cents

    db = {r[0]: cents(r[1]) for r in market["kospi"]}
    both = [(d, k) for d, k in zip(line.dates, line.k) if d in db]
    diff = [d for d, k in both if db[d] != k]
    return {"common": len(both), "cents_diff": len(diff), "diff_first": diff[:5]}


def counts(
    line: Line, market: dict[str, Any], funnel: dict[str, Any]
) -> dict[str, Any]:
    """분모 — 수익 · 낙폭 계산 없음."""
    js, ss, cls = _weeks(line)
    reg, why, year = Counter(), Counter(), defaultdict(Counter)
    excl, evals, trend = Counter(), Counter(), defaultdict(Counter)
    overlap, starts = Counter(), set()
    for j in js:
        c = cls[j]
        reg[c["regime"]] += 1
        if c["why"]:
            why[c["why"]] += 1
        year[line.dates[j][:4]][c["regime"]] += 1
        if c["regime"] == "rebound":
            starts.add(line.dates[c["case"]])
            overlap["+".join(n for n in ("up", "box") if c[n]) or "alone"] += 1
        miss = WK.missing(line, j)
        if miss:
            excl[f"{c['regime']}|{miss}"] += 1
            continue
        evals[c["regime"]] += 1
        trend[c["regime"]][
            RG.pattern(RG.trend(line.k, j), RG.trend(line.k, j + WAIT))
        ] += 1
    sp = {
        k: funnel[k]
        for k in ("range", "weeks", "regimes", "box", "window", "raw", "order", "stops")
    }
    sp["full_raw"] = [[r["j"], r["regime"]] for r in funnel["full_raw"]]
    sp["recent"] = [
        [r["j"], r["regime"], r["stage"], r["raw_run"], r["detail"]]
        for r in funnel["recent"]
    ]
    ev = funnel["evidence"]
    sp["evidence"] = {
        "records": ev["records"],
        "batches": ev["batches"],
        "raw_first": ev["raw_days"][0] if ev["raw_days"] else None,
        "raw_last": ev["raw_days"][-1] if ev["raw_days"] else None,
        "raw_days": len(ev["raw_days"]),
        "spans": [list(s) for s in ev["spans"]],
        "ex_dates": ev["ex_dates"],
    }
    return {
        "data": {
            **line.check,
            "market": {
                "kospi": funnel["kospi"],
                "etf": funnel["etf"],
                "kospi_dropped": market["kospi_dropped"],
                "etf_dropped": market["etf_dropped"],
                "copy_vs_db": _copy_vs_db(line, market),
            },
        },
        "weeks": {"n": len(js), "first": line.dates[js[0]], "last": line.dates[js[-1]]},
        "case_starts": len(ss),
        "regimes": dict(sorted(reg.items())),
        "why": dict(sorted(why.items())),
        "rebound": {
            "cases": len(starts),
            "starts": sorted(starts),
            "overlap": dict(sorted(overlap.items())),
        },
        "years": {y: dict(sorted(v.items())) for y, v in sorted(year.items())},
        "excluded": dict(sorted(excl.items())),
        "evaluable": dict(sorted(evals.items())),
        "trend": {r: dict(sorted(v.items())) for r, v in sorted(trend.items())},
        "masked": RG.masked(line.k, js, ss),
        "sapal": sp,
    }


def compute(line: Line, funnel: dict[str, Any]) -> dict[str, Any]:
    """공식 비교 — 주별 근거 행 · 제외 · 상황별 요약 · 결과 첫 장."""
    js, _, cls = _weeks(line)
    rows, excluded = [], []
    for j in js:
        c = cls[j]
        miss = WK.missing(line, j)
        if miss:
            excluded.append({"j": line.dates[j], "regime": c["regime"], "why": miss})
            continue
        case = line.dates[c["case"]] if c["regime"] == "rebound" else None
        rows.append(WK.week(line, j, c, case))
    summ = WK.summaries(rows)
    return {
        "rows": rows,
        "excluded": excluded,
        "summary": summ,
        "first_page": first_page(summ, funnel, len(js)),
    }


# ── 결과 첫 장(결과서 §0-1 과 공식 report.json first_page 가 같은 글) ─────────────────────────────


def pct(x: Optional[float]) -> str:
    return "—" if x is None else f"{x * 100:+.2f}%"


def pp(x: Optional[float]) -> str:
    return "—" if x is None else f"{x * 100:+.2f}%p"


def _more(x: float, pos: str, neg: str, same: str = "같았다") -> str:
    return same if x == 0 else (pos if x > 0 else neg)


def _amount(x: float) -> str:
    """방향 말과 함께 쓰는 차이 크기(절댓값) — 둘째 자리에서 0 이 되면 '0.01%p 미만'."""
    v = f"{abs(x) * 100:.2f}"
    return "0.01%p 미만" if v == "0.00" else f"{v}%p"


def _head(s: dict[str, Any]) -> str:
    """첫 줄 — 방향 말(더 높았고 · 더 컸다)을 쓰는 차이는 절댓값으로(부호와 말이 겹치지 않게).

    |차이| ≤ 동률 폭(1e-12)이면 '같았다' · 방향 말이 붙은 크기가 0.00 으로 보이면 '0.01%p 미만'.
    """
    n, c = s["weeks"], s["cases"]
    if n == 0:
        return "급락 후 반등 주가 없어 비교하지 못했다."
    d, m, md = s["diff_mean"], s["mdd_mean"], s["mdd_diff"]
    if abs(d) <= TIE:
        ret = "비용 뒤 수익률 평균은 두 선택이 같았고"
    else:
        ret = (
            f"비용 뒤 수익률은 바로 진입이 평균 {_amount(d)} "
            f"{_more(d, '더 높았고', '더 낮았고')}"
        )
    if abs(md) <= TIE:
        dd = "두 선택의 낙폭 평균이 같았다"
    else:
        dd = f"바로 진입의 낙폭이 {_amount(md)} {_more(-md, '더 컸다', '더 작았다')}"
    return (
        f"급락 후 반등 {n}주(서로 다른 급락 {c}번)에서 바로 진입이 한 주 대기보다 앞선 주는 "
        f"{s['ahead']}주 · 동률 {s['tie']}주 · 뒤진 주 {s['behind']}주였다. {ret}, "
        f"사례별 최대낙폭 평균은 바로 진입 {pct(m['now'])} · 한 주 대기 {pct(m['wait'])}로 {dd}."
    )


def _worst(s: dict[str, Any]) -> str:
    w = s["worst"]
    if w is None:
        return "바로 진입이 가장 불리했던 주: 없음"
    tail = (
        f"{w['j']} 판단일이다 — 바로 진입 {pct(w['now'])} · "
        f"한 주 대기 {pct(w['wait'])}(차이 {pp(w['diff'])})."
    )
    if w["diff"] < -TIE:
        return f"반등 행에서 바로 진입이 가장 불리했던 주는 {tail}"
    return (
        "반등 행에서 바로 진입이 한 주 대기보다 뒤진 주는 없었다 — "
        f"차이(바로 − 대기)가 가장 작은 주는 {tail}"
    )


def _table(summ: dict[str, Any]) -> list[list[str]]:
    head = [
        "상황",
        "주(급락 사례)",
        "바로 진입 앞섬 · 동률 · 뒤짐",
        "평균 수익 차이(바로 − 대기)",
        "평균 수익 바로 · 대기 · 추세",
        "사례별 최대낙폭 평균 바로 · 대기 · 추세",
        "낙폭 평균 차이(바로 − 대기)",
        "바로 진입이 가장 불리한 주(바로 · 대기)",
    ]
    out = [head]
    for g in ("rebound", "up", "box", "defer", "all"):
        s = summ[g]
        r, m, w = s["ret_mean"], s["mdd_mean"], s["worst"]
        n = f"{s['weeks']}({s['cases']})" if s["cases"] is not None else str(s["weeks"])
        out.append(
            [
                GROUP_NAMES[g] + (" · 평가 가능한 유보 포함" if g == "all" else ""),
                n,
                f"{s['ahead']} · {s['tie']} · {s['behind']}",
                pp(s["diff_mean"]),
                f"{pct(r['now'])} · {pct(r['wait'])} · {pct(r['trend'])}",
                f"{pct(m['now'])} · {pct(m['wait'])} · {pct(m['trend'])}",
                pp(s["mdd_diff"]),
                "—" if w is None else f"{w['j']}({pct(w['now'])} · {pct(w['wait'])})",
            ]
        )
    return out


def _trend(summ: dict[str, Any]) -> list[str]:
    out = []
    for g in ("rebound", "all"):
        a, b = summ[g]["trend_vs_now"], summ[g]["trend_vs_wait"]
        out.append(
            f"{GROUP_NAMES[g]}: 추세 확인은 바로 진입과 {a['weeks']}주에서 행동이 달랐고 그 주의 비용 뒤 수익 차이"
            f"(추세 − 바로)는 평균 {pp(a['diff_mean'])}, 한 주 대기와는 {b['weeks']}주에서 달랐고 평균 "
            f"{pp(b['diff_mean'])}였다."
        )
    return out


def _sapal(f: dict[str, Any]) -> list[str]:
    ev = f["evidence"]["raw_days"]
    full = f["full_raw"]
    names = {"rebound": "반등", "up": "상승", "box": "박스", "defer": "유보"}
    cnt = Counter(names[r["regime"]] for r in full)
    out = [
        f"박스권 사팔: 박스 판단일 {f['box']}주 → 10거래일 평가 창을 채운 {f['window']}주 → 판단일과 평가 창의 "
        f"원가격 · 분배락 근거를 갖춘 {f['raw']}주 · 체결 순서 확인 대상 {f['order']}주 — 비교 가능한 주 없음.",
    ]
    if ev:
        days = " · ".join(SP._md(r["j"]) for r in full)
        kinds = " · ".join(f"{k} {v}" for k, v in sorted(cnt.items()))
        out.append(
            f"원가격 근거는 {SP._md(ev[0])} ~ {SP._md(ev[-1])} 에만 있고, 그 안에서 10거래일을 채운 판단일 "
            f"{len(full)}개({days})는 {kinds or '없음'} 이다(박스 아님)."
        )
    done = {r["j"] for r in full}
    for r in f["recent"]:
        if r["j"] not in done and r["detail"]:
            out.append(f"{r['j']} 판단일: {r['detail']}.")
    return out


def _why(s: dict[str, Any]) -> str:
    """분류 유보 행의 사유별 주 수(평가 가능 주 · 요약의 why 칸)."""
    return " · ".join(f"{WHY[k]} {v}" for k, v in s["why"].items()) or "사유 없음"


def _case(f: dict[str, Any]) -> str:
    """12/4 계산상 분류(판정 §1) — 사팔표 박스 주의 겹친 길이 ÷ 20일 폭(고정 글 아님)."""
    row = next((r for r in f["box_weeks"] if r["j"] == CASE_DAY), None)
    if row is None or not row["total"]:
        raise CheckRequired(
            f"{CASE_DAY} 판단일이 사팔표에서 박스가 아님 — 판정 §1 과 다름(설계자 확인 필요)"
        )
    share = int(100 * row["overlap"] / row["total"] + 0.5)
    return (
        f"{SP._md(CASE_DAY)} 는 계산상 박스(겹친 폭 약 {share}%)지만 당시 형수님은 횡보가 아니라고 기록 — "
        "계산상 분류가 실제 판단과 달랐던 사례(성과를 보기 전에 정한 문턱 그대로)"
    )


def first_page(
    summ: dict[str, Any], funnel: dict[str, Any], n_weeks: int
) -> dict[str, Any]:
    s_all = summ["all"]
    if s_all["weeks"] > n_weeks:
        raise CheckRequired("평가 주 수가 판단일 수보다 많음")
    return {
        "headline": _head(summ["rebound"]),
        "worst": _worst(summ["rebound"]),
        "table": _table(summ),
        "outside": f"세 상황 밖의 분류 유보 {summ['defer']['weeks']}주({_why(summ['defer'])})는 "
        f"분류 유보 행과 전체 행에 들어간다 — 반등 {summ['rebound']['weeks']} + "
        f"상승 {summ['up']['weeks']} + 박스 {summ['box']['weeks']} + "
        f"유보 {summ['defer']['weeks']} = 전체 {s_all['weeks']}주(판단일 {n_weeks}주 · 자료 제외 "
        f"{n_weeks - s_all['weeks']}주).",
        "trend": _trend(summ),
        "sapal": _sapal(funnel),
        "scope": [
            f"비교 기간: 판단일 {J_FIRST} ~ {J_LAST}(주마다 마지막 거래일) · 다음 거래일 = 1일째 · 10일째 종가 평가",
            f"자료판: 봉인 KRX {VERSION}(축 끝 {AXIS_END}) · 코스피 = POC6-19 사본 · 사팔표 = 맥 시세 DB 코스피"
            f"(받은 시각 ≤ {KOSPI_BOARD}) · 069500(받은 시각 ≤ {SAPAL_OBS}) · "
            "POC7-16 가격 근거 · POC7-17 근거 기록",
            PRICE_NOTE,
            READ_NOTE,
            _case(funnel),
            ADOPTION,
        ],
    }
