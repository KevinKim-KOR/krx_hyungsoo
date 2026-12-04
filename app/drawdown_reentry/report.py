"""공식 실행 보고 글(report.md) — report.json 값으로만 쓴다(잠금 해시 밖 · 실행 때 보관 · PLAN §6).

검산(verify)은 이 함수를 부르지 않고 따로 쓴 글과 바이트 대조한다(POC7-07 r1 F2 교훈).
"""

from __future__ import annotations

from typing import Any, Optional

from app.drawdown_reentry.protocol import (
    CLASSES,
    GAIN_BA,
    LOSS_BH,
    MDD_GAIN_BH,
    MIN_CASES,
    MIN_EPISODES,
    POSTHOC,
    SPLIT_CLASSES,
)

COSTS_NAME = (("cost0", "0bp"), ("cost20", "20bp"), ("cost40", "40bp"))
COND_NAME = {
    "d_ba": ("(i) B − A 평균", GAIN_BA),
    "mdd_gain_bh": ("(ii) B 최대낙폭 개선 평균", MDD_GAIN_BH),
    "d_bh": ("(iii) B − 보유 평균", LOSS_BH),
}
SPAN_NAME = {
    "confirm": "확인 구간(공식 · 회고)",
    "prep": "준비 구간(참고 · 같은 규칙 · 판정 없음)",
}


def _pp(v: Optional[float]) -> str:
    return "—" if v is None else f"{v * 100:+.3f}%p"


def _pc(v: Optional[float]) -> str:
    return "—" if v is None else f"{v * 100:+.2f}%"


def _why(code: str, sm: dict[str, Any]) -> str:
    if code == "min_cases":
        return f"평가 가능 사례 {sm['evaluable']} < {MIN_CASES}"
    if code == "min_episodes":
        return f"실제 B ≠ A 묶음 {sm['split_episodes']} < {MIN_EPISODES}"
    kind, m = code.split(":")
    name, th = COND_NAME[m]
    if kind == "full":
        v = sm["costs"]["cost20"]["mean"][m]
        return f"20bp {name} {_pp(v)} < {_pp(th)}"
    if kind in ("loo_cases", "loo_episodes"):
        x = sm[kind][m]
        who = "사례" if kind == "loo_cases" else "묶음"
        below = ", ".join(str(g) for g in x["below"])
        return (
            f"{who} {below} 를 각각 빼면 {name} 기준 {_pp(th)} 아래"
            f"(최소 {_pp(x['min'])} · {who} {x['without']} 빼기)"
        )
    cost = "0bp" if kind == "cost0" else "40bp"
    return f"{cost} {name} {_pp(sm['costs'][kind]['mean'][m])} < {_pp(th)}"


CASE_HEAD = [
    "급락 인식일", "관찰 끝", "묶음", "당시 분류", "사후 분류", "보유", "A", "B", "B − A",
    "B − A 최대낙폭 차이",
]  # fmt: skip
SIG_HEAD = [
    "급락 인식일", "저점일", "조기 신호 → 체결", "무효화 신호 → 체결", "확인 신호 → 체결",
    "B 비중", "비용 A · B(20bp)",
]  # fmt: skip
COST_HEAD = [
    "비용", "(i) B − A", "(ii) B 낙폭 개선", "(iii) B − 보유", "A − 보유", "A 낙폭 개선",
    "B − A 최대낙폭 차이(평균 · 가장 나쁜)",
]  # fmt: skip


def _cells(cells: list) -> str:
    return "| " + " | ".join(str(c) for c in cells) + " |"


def _sig(sig: Optional[str], fill: Optional[str]) -> str:
    if sig is None:
        return "—"
    return f"{sig} → {fill if fill is not None else '체결 없음'}"


def _fee(v: float) -> str:
    return f"{v * 100:.3f}%"


def _names(d: dict[str, int], table: dict[str, str]) -> str:
    return " · ".join(f"{table[k]} {v}" for k, v in d.items()) or "—"


def _section(sm: dict[str, Any], cnt: dict[str, Any], judged: bool) -> list[str]:
    out = []
    if judged:
        j = sm["judge"]
        out.append("- 판정 사유: " + (" · ".join(_why(c, sm) for c in j["why"]) or "—"))
        if j["a_values"] is not None:
            out.append(
                "- 같은 기준의 A 값(20bp): A − 보유 평균 {} · A 최대낙폭 개선 평균 {}".format(
                    _pp(j["a_values"]["d_ah"]), _pp(j["a_values"]["mdd_gain_ah"])
                )
            )
    bad = sum(sm["unevaluable"].values())
    out.append(
        f"- 분모: 급락 {cnt['cases']} · 관찰 완료 {sm['complete']} · 평가 가능 {sm['evaluable']} · "
        f"평가 불가 {bad} · 묶음 {sm['episodes']}"
    )
    out.append(
        f"- B ≠ A: 종가 신호 {cnt['signal_split_cases']}건 · {cnt['signal_split_episodes']}묶음 → "
        f"실제 모의 체결 {sm['split_cases']}건 · {sm['split_episodes']}묶음"
    )
    out.append("- 당시 신호 분류: " + _names(sm["classes"], CLASSES))
    out.append("- 사후 분류: " + _names(sm["posthoc"], POSTHOC))
    tr = sm["trades"]
    if tr["a"] is not None:
        out.append(f"- 사례당 평균 체결 수: A {tr['a']:.2f} · B {tr['b']:.2f}")
    out += ["", _cells(CASE_HEAD), "|" + "---|" * len(CASE_HEAD)]
    for r in sm["table"]:
        if r["reason"] is not None:
            out.append(
                _cells(
                    [r["s"], r["e"], r["episode"], f"평가 불가: {r['reason']}"]
                    + [""] * 6
                )
            )
            continue
        out.append(
            _cells(
                [
                    r["s"],
                    r["e"],
                    r["episode"],
                    CLASSES[r["class"]],
                    POSTHOC[r["posthoc"]],
                ]
                + [_pc(r[m]) for m in ("ret_h", "ret_a", "ret_b")]
                + [_pp(r["d_ba"]), _pp(r["mdd_diff_ba"])]
            )
        )
    out += ["", _cells(SIG_HEAD), "|" + "---|" * len(SIG_HEAD)]
    for r in sm["table"]:
        sg, fl = r["signals"], r["fills"]
        fee = (
            "—" if r["fees_a"] is None else f"{_fee(r['fees_a'])} · {_fee(r['fees_b'])}"
        )
        out.append(
            _cells(
                [r["s"], sg["low_day"], _sig(sg["early"], fl["early"])]
                + [
                    _sig(sg["invalid"], fl["invalid"]),
                    _sig(sg["confirm_a"], fl["confirm"]),
                ]
                + [
                    " → ".join(["100%"] + [f"{w * 100:.0f}%" for w in r["weights_b"]]),
                    fee,
                ]
            )
        )
    out += ["", _cells(COST_HEAD), "|" + "---|" * len(COST_HEAD)]
    for key, name in COSTS_NAME:
        c = sm["costs"][key]
        if c is None:
            out.append(_cells([name] + ["—"] * 6))
            continue
        mn = c["mean"]
        worst = f"{_pp(c['worst_mdd_diff_ba'])}({c['worst_mdd_diff_ba_case']})"
        out.append(
            _cells(
                [name]
                + [
                    _pp(mn[m])
                    for m in ("d_ba", "mdd_gain_bh", "d_bh", "d_ah", "mdd_gain_ah")
                ]
                + [f"{_pp(mn['mdd_diff_ba'])} · {worst}"]
            )
        )
    base = sm["costs"]["cost20"]
    if base is None:
        return out
    out.append("")
    out.append(
        f"- 20bp 사례당 평균 거래비용(원금 대비): A {_fee(base['mean']['fees_a'])} · "
        f"B {_fee(base['mean']['fees_b'])} · 계속 보유 0"
    )
    out += [
        "",
        "| 조기 복귀 뒤(20bp) | 건수 | B − A 순합 | 양수 건수 · 합 | 음수 건수 · 합 |",
        "|---|---|---|---|---|",
    ]
    for cls in SPLIT_CLASSES:
        x = base["scenarios"][cls]
        out.append(
            f"| {CLASSES[cls]} | {x['n']} | {_pp(x['sum'])} | {x['pos_n']} · {_pp(x['pos_sum'])} | "
            f"{x['neg_n']} · {_pp(x['neg_sum'])} |"
        )
    out.append("")
    out.append(
        f"- B − A(20bp): 중앙값 {_pp(base['median_d_ba'])} · 최소 {_pp(base['min_d_ba'])} · "
        f"최대 {_pp(base['max_d_ba'])}"
    )
    for kind, label in (("loo_cases", "한 사례씩"), ("loo_episodes", "한 묶음씩")):
        lo = sm[kind]
        if lo is None:
            out.append(f"- {label} 빼기: —")
            continue
        parts = [
            f"{COND_NAME[m][0]} {_pp(lo[m]['min'])}(빼기 {lo[m]['without']})"
            for m in COND_NAME
        ]
        out.append(f"- {label} 빼기 최소: " + " · ".join(parts))
    bc, be = sm["boot_cases"], sm["boot_episodes"]
    out.append(
        f"- 재추출 95%(참고 · B − A 평균): 사례 {_pp(bc['lo'])} ~ {_pp(bc['hi'])} · "
        f"묶음 {_pp(be['lo'])} ~ {_pp(be['hi'])}"
    )
    out.append(
        f"- A 와 계속 보유(20bp · 확인 체결 직전까지): 대기 중 줄인 낙폭 평균 {_pp(base['mean']['wait_reduced'])} · "
        f"대기 중 놓친 상승 평균 {_pp(base['mean']['wait_missed'])}"
    )
    return out


def report_md(rep: dict[str, Any]) -> str:
    cnt = rep["counts"]
    dk = cnt["data"]["kospi"]
    ax = cnt["data"]["axis"]
    off = rep["official"]
    j = rep["spans"][off]["judge"]
    out = [
        "# POC7-10 급락 후 단계적 재진입 · 공식 실행 보고",
        "",
        f"- 잠금 `{rep['lock']}` · 실행 `{rep['run']}`",
        "- 가격 기준: " + rep["note"],
        "- 정보 시점: " + rep["availability"],
        "- 규칙: 코스피 60거래일 고점 대비 −10% 이하 → 다음 거래일 시가 50% · B 는 저점 대비 +5% 에서 75% · "
        "A · B 는 저점 대비 10% 회복에서 100% · B 조기 복귀 뒤 저점 이탈이면 50% · E = S + 60거래일 종가",
        f"- 자료: 코스피 {dk['used_rows']}행({dk['used_first']} ~ {dk['used_last']} · {dk['source']} · "
        f"sha256 {dk['source_sha256'][:12]}…) · 출처 "
        + " · ".join(f"{k} {v}" for k, v in dk["sources"].items())
        + f" · 069500 축 {ax['days']}일 · 공통 {ax['common_days']}일 · 첫 판단 가능일 {ax['first_eligible']}",
        f"- 완주 가능한 마지막 시작일 {cnt['last_completable_start']} · 확인 구간 실제 마지막 사례 시작일 "
        f"{cnt['spans'][off]['last_case_start']}",
        "",
        f"## {SPAN_NAME[off]} — {j['label']}",
        "",
    ]
    out += _section(rep["spans"][off], cnt["spans"][off], True)
    for span, sm in rep["spans"].items():
        if span == off:
            continue
        out += ["", f"## {SPAN_NAME.get(span, span)}", ""]
        out += _section(sm, cnt["spans"][span], False)
    w = rep["worked"]
    out += ["", f"## 손 계산 사례 — {w['case'] or '없음'}", "", "- 규칙: " + w["rule"]]
    dt = w["detail"]
    if dt is not None:
        out.append(
            f"- 069500 연결 종가 S {dt['close_s']:.4f} · E {dt['close_e']:.4f} · "
            f"보유 끝 가치 {dt['end_h']:.6f}"
        )
        out += [
            "",
            "| 경로 | 체결일 | 합성 시가 | 목표 비중 | 체결 전 비중 | 비용 | 체결 뒤 가치 |",
            "|---|---|---|---|---|---|---|",
        ]
        for f in dt["fills"]:
            out.append(
                _cells(
                    [f["path"].upper(), f["date"], f"{f['open']:.4f}", f"{f['w']:.2f}"]
                    + [f"{f['before']:.4f}", f"{f['fee']:.6f}", f"{f['after']:.6f}"]
                )
            )
        out.append("")
        out.append(
            f"- 끝 가치 A {dt['end_a']:.6f} · B {dt['end_b']:.6f} · B − A {_pp(dt['d_ba'])}"
        )
    return "\n".join(out) + "\n"
