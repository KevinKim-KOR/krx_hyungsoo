"""결과 글(report.md) — report.json · rows.json 만으로 쓴다(검산이 같은 함수로 다시 써 바이트 대조).

```text
1. 결과 첫 장(first_page 그대로)   2. 상황별 요약 · 낙폭 가장 깊은 주   3. 분모 · 제외 · 추세 행동
4. 사팔 깔때기 · 박스 판단일별 사유   5. 주별 근거(판단일 · 상황 · 추세 행동 · 세 선택 순수익 · 최대낙폭 · 매매 횟수)
```
"""

from __future__ import annotations

from typing import Any

from app.regime_compare.protocol import (
    CHOICE_NAMES,
    CHOICES,
    GROUP_NAMES,
    PATTERNS,
    REGIME_NAMES,
    WHY,
)
from app.regime_compare.study import pct, pp


def _tbl(rows: list[list[str]]) -> list[str]:
    out = [
        "| " + " | ".join(rows[0]) + " |",
        "| " + " | ".join("---" for _ in rows[0]) + " |",
    ]
    out += ["| " + " | ".join(r) + " |" for r in rows[1:]]
    return out


def _f(x: Any) -> str:
    return "—" if x is None else f"{x:.2f}"


def first_page_md(fp: dict[str, Any]) -> list[str]:
    out = [fp["headline"], "", fp["worst"], ""]
    out += _tbl(fp["table"])
    out += ["", fp["outside"], ""]
    out += [f"- {x}" for x in fp["trend"]]
    out += [""] + [f"- {x}" for x in fp["sapal"]]
    out += [""] + [f"- {x}" for x in fp["scope"]]
    return out


def _summary(summ: dict[str, Any]) -> list[str]:
    head = ["행", "주", "평균 매매 횟수 바로 · 대기 · 추세"] + [
        f"낙폭 가장 깊은 주 · {CHOICE_NAMES[c]}" for c in CHOICES
    ]
    rows = [head]
    for g in ("rebound", "up", "box", "defer", "all"):
        s = summ[g]
        t = s["trades_mean"]
        deep = [
            (
                "—"
                if s["deepest"][c] is None
                else f"{s['deepest'][c]['j']}({pct(s['deepest'][c]['mdd'])})"
            )
            for c in CHOICES
        ]
        rows.append(
            [
                GROUP_NAMES[g],
                str(s["weeks"]),
                f"{_f(t['now'])} · {_f(t['wait'])} · {_f(t['trend'])}",
                *deep,
            ]
        )
    return _tbl(rows)


def _counts(c: dict[str, Any]) -> list[str]:
    reg = " · ".join(
        f"{REGIME_NAMES[k]} {c['regimes'].get(k, 0)}"
        for k in ("rebound", "up", "box", "defer")
    )
    why = " · ".join(f"{WHY[k]} {v}" for k, v in c["why"].items())
    ov = c["rebound"]["overlap"]
    out = [
        f"- 판단일 {c['weeks']['n']}주({c['weeks']['first']} ~ {c['weeks']['last']}) = {reg}",
        f"- 유보 사유: {why or '없음'}",
        f"- 반등 행 원래 조건: 반등 단독 {ov.get('alone', 0)} · 상승과 겹침 {ov.get('up', 0)} · 박스와 겹침 "
        f"{ov.get('box', 0)} · 상승 · 박스 둘 다와 겹침 {ov.get('up+box', 0)} · "
        f"서로 다른 급락 {c['rebound']['cases']}번"
        f"({' · '.join(c['rebound']['starts'])})",
        f"- 자료 제외: {sum(c['excluded'].values())}주"
        + (
            "".join(f" · {k} {v}" for k, v in c["excluded"].items())
            if c["excluded"]
            else ""
        ),
        f"- 판단일 뒤 종가를 가린 재분류 차이: 상황 {c['masked']['regime']} · 사례 시작일 {c['masked']['case']} · "
        f"첫 추세 결정 {c['masked']['trend1']} · 5일째 추세 결정 {c['masked']['trend2']}",
        "",
    ]
    rows = [["상황", *PATTERNS.values()]]
    for k in ("rebound", "up", "box", "defer"):
        t = c["trend"].get(k, {})
        rows.append([REGIME_NAMES[k], *(str(t.get(p, 0)) for p in PATTERNS)])
    out += _tbl(rows)
    years = [["연도", "상승 / 박스 / 반등 / 유보"]]
    for y, v in c["years"].items():
        years.append(
            [y, " / ".join(str(v.get(k, 0)) for k in ("up", "box", "rebound", "defer"))]
        )
    return out + [""] + _tbl(years)


def _sapal(f: dict[str, Any]) -> list[str]:
    out = [
        f"- 판단일 {f['weeks']}주({f['range'][0]} ~ {f['range'][1]} · 맥 시세 DB 코스피) · 상황 "
        + " · ".join(f"{REGIME_NAMES[k]} {v}" for k, v in f["regimes"].items()),
        f"- 박스 {f['box']} → 10일 창 확정 행 {f['window']} → 원가격 · 분배락 근거 {f['raw']} "
        f"→ 체결 순서 확인 대상 {f['order']}",
        "- 멈춘 사유: " + " · ".join(f"{k} {v}" for k, v in f["stops"].items()),
        "",
    ]
    rows = [["박스 판단일", "통과 단계", "사유"]]
    rows += [[r["j"], str(r["stage"]), r["detail"] or "—"] for r in f["box_weeks"]]
    out += _tbl(rows) + [""]
    rows = [["판단일(근거 첫날 이후)", "상황", "1일째부터 근거가 이어진 날", "사유"]]
    rows += [
        [
            r["j"],
            REGIME_NAMES[r["regime"]],
            str(r["raw_run"]),
            r["detail"] or "10일 모두 근거",
        ]
        for r in f["recent"]
    ]
    return out + _tbl(rows)


def _rows(rows: list[dict[str, Any]]) -> list[str]:
    head = ["판단일", "상황", "급락 시작", "추세 행동"]
    head += [f"{CHOICE_NAMES[c]} 순수익 · 최대낙폭 · 매매" for c in CHOICES] + [
        "바로 − 대기"
    ]
    out = [head]
    for r in rows:
        cells = [r["j"], REGIME_NAMES[r["regime"]], r["case"] or "—", r["pattern"]]
        cells += [
            f"{pct(r[c]['ret'])} · {pct(r[c]['mdd'])} · {r[c]['trades']}"
            for c in CHOICES
        ]
        out.append(cells + [pp(r["diff"])])
    return _tbl(out)


def report_md(report: dict[str, Any], rows: dict[str, Any]) -> str:
    out = [
        "# POC8-01 상황별 전략 비교 — 공식 실행 결과",
        "",
        f"잠금 `{report['lock']}` · 실행 `{report['run']}` · {report['created_at']}",
        "",
        "## 1. 결과 첫 장",
        "",
        *first_page_md(report["first_page"]),
        "",
        "## 2. 상황별 매매 횟수 · 낙폭 가장 깊은 주",
        "",
        *_summary(report["summary"]),
        "",
        "## 3. 분모 · 제외 · 추세 행동(성과 계산 전 고정)",
        "",
        *_counts(report["counts"]),
        "",
        "## 4. 박스권 사팔 깔때기(수와 사유만 · 판정 Q2 (a))",
        "",
        *_sapal(report["sapal"]),
        "",
        "## 5. 주별 근거",
        "",
        *_rows(rows["rows"]),
        "",
        f"- {report['note']}",
        f"- {report['read_note']}",
        f"- {report['adoption']}",
    ]
    return "\n".join(out) + "\n"
