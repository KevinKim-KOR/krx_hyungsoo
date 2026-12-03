"""공식 실행 보고 글(report.md) — report.json 값으로만 쓴다(잠금 해시 밖 · 실행 때 보관 · PLAN §6).

검산(verify)은 이 함수를 부르지 않고 따로 쓴 글과 바이트 대조한다(POC7-07 r1 F2).
"""

from __future__ import annotations

from typing import Any, Optional

RANGE_NAME = {"high": "많이 오른 범위", "small": "소폭 오른 범위"}
SPAN_NAME = {"explore": "탐색 구간(2014 ~ 2020)", "confirm": "확인 구간"}
KEY_NAME = {
    "base": "기본 결측 · 20bp",
    "alt": "대안 결측 · 20bp",
    "cost0": "기본 결측 · 0bp",
    "cost40": "기본 결측 · 40bp",
}


def _pp(v: Optional[float]) -> str:
    return "—" if v is None else f"{v * 100:+.3f}%p"


def _ci(c: dict[str, Any]) -> str:
    return f"{_pp(c['lo'])} ~ {_pp(c['hi'])}"


def _num(v: Optional[float]) -> str:
    return "—" if v is None else f"{v:.3f}"


def _table(g: dict[str, Any], verdict: bool) -> list[str]:
    head = "| 결측 · 비용 | 공통 유효 주 | 변경 주 | 수익 차이 d | 95% 구간 | 하락폭 개선 g | 95% 구간 |"
    sep = "|---|---|---|---|---|---|---|"
    if verdict:
        head += " 판정 |"
        sep += "---|"
    out = [head, sep]
    for key, name in KEY_NAME.items():
        s = g["summary"][key]
        cells = [
            name,
            f"{s['common']}/{s['scheduled']}",
            str(s["changed"]),
            _pp(s["d"]),
            _ci(s["d_ci"]),
            _pp(s["g"]),
            _ci(s["g_ci"]),
        ]
        if verdict:
            j = g["judge"]
            cells.append(j[key]["label"] if key in ("base", "alt") else "—")
        out.append("| " + " | ".join(cells) + " |")
    return out


def report_md(rep: dict[str, Any]) -> str:
    lines = [
        "# POC7-09 변동성 반영 · 공식 실행 보고",
        "",
        f"- 잠금 `{rep['lock']}` · 실행 `{rep['run']}`",
        f"- 가격 기준: {rep['note']}",
        f"- 손 계산 사례 규칙: {rep['worked']['rule']}",
        "",
    ]
    official = rep["spans"][rep["official"]]
    for r, name in RANGE_NAME.items():
        g = official[r]
        j, p, t = g["judge"], g["pairs"], g["turnover"]
        lines += [
            f"## {name} — {j['label']}",
            "",
            "- 판정 사유: " + (" · ".join(j["why"]) if j["why"] else "—"),
            f"- 짝(선정 시점): 짝 가능 {p['paired']}/{p['slots']}자리 · 자료 충족 {p['enough']} · "
            f"교체 {p['swaps']}자리 · 교체 주 {p['swap_weeks']}/{p['weeks']}",
            f"- 무거래로 날짜가 줄어든 짝 {p['no_trade_cut']} · 그중 자료 미달 {p['no_trade_cut_short']} · "
            f"교체 {p['no_trade_cut_swaps']}",
            "",
            *_table(g, verdict=True),
            "",
            f"- 교체(주당 빠진 종목 수): 기존 {_num(t['base'])} · 변동성 반영 {_num(t['vol'])} · "
            f"교체 비용 근사 {_pp(t['cost_approx'])}/주(참고)",
            "",
        ]
    for span, per in rep["spans"].items():
        if span == rep["official"]:
            continue
        lines += [f"## 참고 — {SPAN_NAME.get(span, span)}(같은 규칙 · 판정 없음)", ""]
        for r, name in RANGE_NAME.items():
            lines += [f"### {name}", "", *_table(per[r], verdict=False), ""]
    return "\n".join(lines) + "\n"
