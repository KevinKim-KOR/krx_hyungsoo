"""검산 쪽 보고 글 — 실행 쪽 report.py 를 부르지 않고 report.json 값으로 따로 쓴다(바이트 대조 · POC7-07 r1 F2 교훈)."""

from __future__ import annotations

from typing import Optional

from app.drawdown_reentry.protocol import (
    CLASSES,
    GAIN_BA,
    LOSS_BH,
    MDD_GAIN_BH,
    MIN_CASES,
    MIN_EPISODES,
    POSTHOC,
)

_COST_ROWS = [("cost0", "0bp"), ("cost20", "20bp"), ("cost40", "40bp")]
_CN = [
    ("d_ba", "(i) B − A 평균", GAIN_BA),
    ("mdd_gain_bh", "(ii) B 최대낙폭 개선 평균", MDD_GAIN_BH),
    ("d_bh", "(iii) B − 보유 평균", LOSS_BH),
]
_SPAN = {
    "confirm": "확인 구간(공식 · 회고)",
    "prep": "준비 구간(참고 · 같은 규칙 · 판정 없음)",
}


def _p(v: Optional[float]) -> str:
    return "—" if v is None else "{:+.3f}%p".format(v * 100)


def _r(v: Optional[float]) -> str:
    return "—" if v is None else "{:+.2f}%".format(v * 100)


def _reason(code: str, sm: dict) -> str:
    names = {m: (nm, th) for m, nm, th in _CN}
    if code == "min_cases":
        return "평가 가능 사례 {} < {}".format(sm["evaluable"], MIN_CASES)
    if code == "min_episodes":
        return "실제 B ≠ A 묶음 {} < {}".format(sm["split_episodes"], MIN_EPISODES)
    head, m = code.split(":")
    nm, th = names[m]
    if head == "full":
        return "20bp {} {} < {}".format(
            nm, _p(sm["costs"]["cost20"]["mean"][m]), _p(th)
        )
    if head in ("loo_cases", "loo_episodes"):
        x = sm[head][m]
        kind = {"loo_cases": "사례", "loo_episodes": "묶음"}[head]
        return "{} {} 를 각각 빼면 {} 기준 {} 아래(최소 {} · {} {} 빼기)".format(
            kind,
            ", ".join(map(str, x["below"])),
            nm,
            _p(th),
            _p(x["min"]),
            kind,
            x["without"],
        )
    label = {"cost0": "0bp", "cost40": "40bp"}[head]
    return "{} {} {} < {}".format(label, nm, _p(sm["costs"][head]["mean"][m]), _p(th))


def _row(cells: list) -> str:
    return "| " + " | ".join(str(c) for c in cells) + " |"


def _part(sm: dict, cnt: dict, official: bool) -> list[str]:
    lines: list[str] = []
    if official:
        jd = sm["judge"]
        lines.append(
            "- 판정 사유: " + (" · ".join(_reason(c, sm) for c in jd["why"]) or "—")
        )
        if jd["a_values"] is not None:
            lines.append(
                "- 같은 기준의 A 값(20bp): A − 보유 평균 "
                + _p(jd["a_values"]["d_ah"])
                + " · A 최대낙폭 개선 평균 "
                + _p(jd["a_values"]["mdd_gain_ah"])
            )
    lines.append(
        "- 분모: 급락 {} · 관찰 완료 {} · 평가 가능 {} · 평가 불가 {} · 묶음 {}".format(
            cnt["cases"],
            sm["complete"],
            sm["evaluable"],
            sum(sm["unevaluable"].values()),
            sm["episodes"],
        )
    )
    lines.append(
        "- B ≠ A: 종가 신호 {}건 · {}묶음 → 실제 모의 체결 {}건 · {}묶음".format(
            cnt["signal_split_cases"],
            cnt["signal_split_episodes"],
            sm["split_cases"],
            sm["split_episodes"],
        )
    )
    lines.append(
        "- 당시 신호 분류: "
        + (
            " · ".join("{} {}".format(CLASSES[k], v) for k, v in sm["classes"].items())
            or "—"
        )
    )
    lines.append(
        "- 사후 분류: "
        + (
            " · ".join("{} {}".format(POSTHOC[k], v) for k, v in sm["posthoc"].items())
            or "—"
        )
    )
    if sm["trades"]["a"] is not None:
        lines.append(
            "- 사례당 평균 체결 수: A {:.2f} · B {:.2f}".format(
                sm["trades"]["a"], sm["trades"]["b"]
            )
        )
    lines.append("")
    lines.append(
        _row(
            [
                "급락 인식일",
                "관찰 끝",
                "묶음",
                "당시 분류",
                "사후 분류",
                "보유",
                "A",
                "B",
                "B − A",
                "B − A 최대낙폭 차이",
            ]
        )
    )
    lines.append("|" + "---|" * 10)
    for t in sm["table"]:
        if t["reason"] is not None:
            lines.append(
                _row(
                    [
                        t["s"],
                        t["e"],
                        t["episode"],
                        "평가 불가: " + t["reason"],
                        "",
                        "",
                        "",
                        "",
                        "",
                        "",
                    ]
                )
            )
        else:
            lines.append(
                _row(
                    [
                        t["s"],
                        t["e"],
                        t["episode"],
                        CLASSES[t["class"]],
                        POSTHOC[t["posthoc"]],
                        _r(t["ret_h"]),
                        _r(t["ret_a"]),
                        _r(t["ret_b"]),
                        _p(t["d_ba"]),
                        _p(t["mdd_diff_ba"]),
                    ]
                )
            )
    lines.append("")
    lines.append(
        _row(
            [
                "급락 인식일",
                "저점일",
                "조기 신호 → 체결",
                "무효화 신호 → 체결",
                "확인 신호 → 체결",
                "B 비중",
                "비용 A · B(20bp)",
            ]
        )
    )
    lines.append("|" + "---|" * 7)
    for t in sm["table"]:
        sg, fl = t["signals"], t["fills"]
        pairs = [
            (sg["early"], fl["early"]),
            (sg["invalid"], fl["invalid"]),
            (sg["confirm_a"], fl["confirm"]),
        ]
        cells = [t["s"], sg["low_day"]]
        for a, b in pairs:
            cells.append(
                "—"
                if a is None
                else "{} → {}".format(a, b if b is not None else "체결 없음")
            )
        cells.append(
            " → ".join(["100%"] + ["{:.0f}%".format(w * 100) for w in t["weights_b"]])
        )
        cells.append(
            "—"
            if t["fees_a"] is None
            else "{:.3f}% · {:.3f}%".format(t["fees_a"] * 100, t["fees_b"] * 100)
        )
        lines.append(_row(cells))
    lines.append("")
    lines.append(
        _row(
            [
                "비용",
                "(i) B − A",
                "(ii) B 낙폭 개선",
                "(iii) B − 보유",
                "A − 보유",
                "A 낙폭 개선",
                "B − A 최대낙폭 차이(평균 · 가장 나쁜)",
            ]
        )
    )
    lines.append("|" + "---|" * 7)
    for key, nm in _COST_ROWS:
        c = sm["costs"][key]
        if c is None:
            lines.append(_row([nm] + ["—"] * 6))
            continue
        a = c["mean"]
        lines.append(
            _row(
                [
                    nm,
                    _p(a["d_ba"]),
                    _p(a["mdd_gain_bh"]),
                    _p(a["d_bh"]),
                    _p(a["d_ah"]),
                    _p(a["mdd_gain_ah"]),
                    "{} · {}({})".format(
                        _p(a["mdd_diff_ba"]),
                        _p(c["worst_mdd_diff_ba"]),
                        c["worst_mdd_diff_ba_case"],
                    ),
                ]
            )
        )
    c20 = sm["costs"]["cost20"]
    if c20 is None:
        return lines
    lines.append("")
    lines.append(
        "- 20bp 사례당 평균 거래비용(원금 대비): A {:.3f}% · B {:.3f}% · 계속 보유 0".format(
            c20["mean"]["fees_a"] * 100, c20["mean"]["fees_b"] * 100
        )
    )
    lines.append("")
    lines.append(
        _row(
            [
                "조기 복귀 뒤(20bp)",
                "건수",
                "B − A 순합",
                "양수 건수 · 합",
                "음수 건수 · 합",
            ]
        )
    )
    lines.append("|" + "---|" * 5)
    for cls in ("early_confirm", "early_invalid", "early_open"):
        x = c20["scenarios"][cls]
        lines.append(
            _row(
                [
                    CLASSES[cls],
                    x["n"],
                    _p(x["sum"]),
                    "{} · {}".format(x["pos_n"], _p(x["pos_sum"])),
                    "{} · {}".format(x["neg_n"], _p(x["neg_sum"])),
                ]
            )
        )
    lines.append("")
    lines.append(
        "- B − A(20bp): 중앙값 {} · 최소 {} · 최대 {}".format(
            _p(c20["median_d_ba"]), _p(c20["min_d_ba"]), _p(c20["max_d_ba"])
        )
    )
    for key, label in (("loo_cases", "한 사례씩"), ("loo_episodes", "한 묶음씩")):
        lo = sm[key]
        if lo is None:
            lines.append("- {} 빼기: —".format(label))
        else:
            lines.append(
                "- {} 빼기 최소: ".format(label)
                + " · ".join(
                    "{} {}(빼기 {})".format(nm, _p(lo[m]["min"]), lo[m]["without"])
                    for m, nm, _ in _CN
                )
            )
    lines.append(
        "- 재추출 95%(참고 · B − A 평균): 사례 {} ~ {} · 묶음 {} ~ {}".format(
            _p(sm["boot_cases"]["lo"]),
            _p(sm["boot_cases"]["hi"]),
            _p(sm["boot_episodes"]["lo"]),
            _p(sm["boot_episodes"]["hi"]),
        )
    )
    lines.append(
        "- A 와 계속 보유(20bp · 확인 체결 직전까지): 대기 중 줄인 낙폭 평균 {} · 대기 중 놓친 상승 평균 {}".format(
            _p(c20["mean"]["wait_reduced"]), _p(c20["mean"]["wait_missed"])
        )
    )
    return lines


def report_text(rep: dict) -> str:
    cnt, off = rep["counts"], rep["official"]
    k, ax = cnt["data"]["kospi"], cnt["data"]["axis"]
    src = " · ".join("{} {}".format(a, b) for a, b in k["sources"].items())
    head = [
        "# POC7-10 급락 후 단계적 재진입 · 공식 실행 보고",
        "",
        "- 잠금 `{}` · 실행 `{}`".format(rep["lock"], rep["run"]),
        "- 가격 기준: " + rep["note"],
        "- 정보 시점: " + rep["availability"],
        "- 규칙: 코스피 60거래일 고점 대비 −10% 이하 → 다음 거래일 시가 50% · B 는 저점 대비 +5% 에서 75% · "
        "A · B 는 저점 대비 10% 회복에서 100% · B 조기 복귀 뒤 저점 이탈이면 50% · E = S + 60거래일 종가",
        (
            "- 자료: 코스피 {}행({} ~ {} · {} · sha256 {}…) · 출처 {} · 069500 축 {}일 · 공통 {}일 · "
            "첫 판단 가능일 {}"
        ).format(
            k["used_rows"],
            k["used_first"],
            k["used_last"],
            k["source"],
            k["source_sha256"][:12],
            src,
            ax["days"],
            ax["common_days"],
            ax["first_eligible"],
        ),
        "- 완주 가능한 마지막 시작일 {} · 확인 구간 실제 마지막 사례 시작일 {}".format(
            cnt["last_completable_start"], cnt["spans"][off]["last_case_start"]
        ),
        "",
        "## {} — {}".format(_SPAN[off], rep["spans"][off]["judge"]["label"]),
        "",
    ]
    body = _part(rep["spans"][off], cnt["spans"][off], True)
    for span in rep["spans"]:
        if span != off:
            body += ["", "## " + _SPAN.get(span, span), ""] + _part(
                rep["spans"][span], cnt["spans"][span], False
            )
    w = rep["worked"]
    tail = [
        "",
        "## 손 계산 사례 — " + (w["case"] or "없음"),
        "",
        "- 규칙: " + w["rule"],
    ]
    dt = w["detail"]
    if dt is not None:
        tail.append(
            "- 069500 연결 종가 S {:.4f} · E {:.4f} · 보유 끝 가치 {:.6f}".format(
                dt["close_s"], dt["close_e"], dt["end_h"]
            )
        )
        tail += [
            "",
            _row(
                [
                    "경로",
                    "체결일",
                    "합성 시가",
                    "목표 비중",
                    "체결 전 비중",
                    "비용",
                    "체결 뒤 가치",
                ]
            ),
            "|" + "---|" * 7,
        ]
        for f in dt["fills"]:
            tail.append(
                _row(
                    [
                        f["path"].upper(),
                        f["date"],
                        "{:.4f}".format(f["open"]),
                        "{:.2f}".format(f["w"]),
                        "{:.4f}".format(f["before"]),
                        "{:.6f}".format(f["fee"]),
                        "{:.6f}".format(f["after"]),
                    ]
                )
            )
        tail += [
            "",
            "- 끝 가치 A {:.6f} · B {:.6f} · B − A {}".format(
                dt["end_a"], dt["end_b"], _p(dt["d_ba"])
            ),
        ]
    return "\n".join(head + body + tail) + "\n"
