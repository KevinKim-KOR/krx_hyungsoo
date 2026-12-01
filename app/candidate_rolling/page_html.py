"""결과 한 장 그리기(POC7-08 8770 종료 뒤 = `page --out`) — 결론 먼저 · 쉬운 한국어 · 항목마다 줄.

① 지금 시험해 볼 숫자 → ② 이번 주에 볼 ETF → ③ 그 숫자가 쓸 만했나 → 계산 방법 · 자료 시점.
값이 없으면 그 자리에 사유를 적는다(빈 칸 대신).
"""

from __future__ import annotations

from typing import Any, Mapping, Optional

from app.candidate_rolling.page_text import (
    CMP_NAME,
    COND_NAME,
    CSS,
    LABEL,
    RANGE_NAME,
    esc,
    etf,
    kst,
    md,
    pct,
    pp,
)
from app.candidate_rolling.protocol import (
    COMBOS,
    COMPARISONS,
    DEFAULT,
    PAIRSET,
    PRICE_NOTE,
    RANGES,
    SLOT_STATES,
)

# ---------------- 머리 ----------------


def _verdict_reason(j: Mapping[str, Any], sm: Mapping[str, Any]) -> str:
    code = j["code"]
    if code == "UNDECIDABLE":
        return "평가할 수 있었던 주가 모자라거나 가격을 확인하지 못한 자리가 많아 판정하지 않습니다."
    if code == "NOT_OBSERVED":
        bad = [
            CMP_NAME[k]
            for k in ("roll_base", "roll_fixed")
            if (sm[k]["base"]["delta"] or 0) <= 0
        ]
        return " · ".join(bad) + " 의 주당 평균 차이가 0 이하입니다."
    if code == "CANDIDATE":
        return "두 기준 모두보다 앞섰고 조건을 모두 채웠습니다. 다만 이미 본 기간이라 앞으로의 기록으로 다시 확인해야 합니다."
    miss = []
    for side, tag in (("base", ""), ("alt", "(가격이 빠진 자리를 현금으로 볼 때)")):
        c = j[side]
        if not c["data_ok"]:
            miss.append(f"자료 기준 미달{tag}")
        for k in ("roll_base", "roll_fixed"):
            for cond, ok in c[k].items():
                if not ok:
                    miss.append(f"{CMP_NAME[k]}: {COND_NAME[cond]} 아님{tag}")
        if not c["diff_weeks_fixed"]:
            miss.append(f"고정 50:50 과 후보가 달랐던 주 26 주 미만{tag}")
    return "평균은 앞섰지만 채우지 못한 조건: " + " · ".join(dict.fromkeys(miss)) + "."


VERIFY_NOT_OK = {
    None: "독립 검산 전 — 아직 확정한 숫자가 아닙니다",
    "MISMATCH": "독립 검산 불일치 — 이 숫자를 쓰지 마세요",
    "CHANGED": "검산 뒤 결과 파일이 바뀜 — 다시 검산하기 전에는 이 숫자를 쓰지 마세요",
    "OLD": "예전 형식의 검산 기록뿐 — 다시 검산하기 전에는 이 숫자를 쓰지 마세요",
}


def _verify_caveat(off: Mapping[str, Any]) -> str:
    """공식 결과의 독립 검산이 일치가 아니면 숫자 옆에 붙이는 말(반박 검토 7 · r1 F3 검산 뒤 바뀜)."""
    if off.get("state") != "ok":
        return ""
    ver = off.get("verify")
    st = None if ver is None else ver.get("status")
    if st == "MATCH":
        return ""
    return VERIFY_NOT_OK.get(st, "독립 검산 상태를 알 수 없음 — 이 숫자를 쓰지 마세요")


def head(data: Mapping[str, Any]) -> str:
    off = data["official"]
    wk = data["week"]
    sel = data.get("selection")
    rf = data.get("refresh") or {}
    caveat = _verify_caveat(off)
    lines = []
    if off.get("state") == "ok":
        rep = off["report"]
        if caveat:  # 판정 줄에도(이번 주 숫자를 계산하지 못한 때 포함 · r1 재검토)
            lines.append(
                f"<li><b>{esc(caveat)}</b> — 아래 지난 기간 판정에도 해당합니다.</li>"
            )
        for r in RANGES:
            lines.append(
                f"<li>지난 기간 회고(2021-01 ~ 2026-08) — {esc(RANGE_NAME[r].split(' —')[0])}: "
                f"<b>{esc(rep['judge'][r]['label'])}</b></li>"
            )
        lines.append(
            "<li>회고 확인입니다. 이 기간은 POC7-03 · 05 에서 이미 본 기간이라, 좋은 결과가 나와도 앞으로의 기록으로 다시 확인해야 합니다.</li>"
        )
    elif off.get("state") == "error":
        lines.append(
            f"<li>공식 실행 기록을 읽지 못했습니다({esc(off.get('why'))}).</li>"
        )
    else:
        lines.append("<li>공식 실행 전입니다 — 지난 기간 결과가 아직 없습니다.</li>")
    if sel is None:
        lead = "이번 주에 시험해 볼 숫자: 계산하지 못함(공식 실행 결과 없음)"
    elif sel["default"]:
        lead = "이번 주에 시험해 볼 숫자: 자료 부족 — 고정 50:50 을 씁니다"
    else:
        lead = f"이번 주에 시험해 볼 숫자: 순위 개선 비중 {LABEL[sel['chosen']]}"
    if sel is not None and caveat:
        lead += f" ({caveat})"
    elif sel is not None and off.get("state") == "ok":
        codes = {j["code"] for j in off["report"]["judge"].values()}
        if (
            "CANDIDATE" not in codes
        ):  # 지난 기간에 효용이 확인되지 않은 규칙의 숫자 — 참고용임을 함께
            lead += " — 참고용(지난 기간 회고에서 추가 효용이 확인되지 않음)"
    return (
        '<div class="card"><h1>주간 ETF 선별 가중치 다시 고르기</h1>'
        f'<div class="sub">선별 기준 주 {esc(md(wk.get("expected")))} 마감(그 주 마지막 거래일) · '
        f'시세 기준일 {esc(md(wk.get("price_end")))} · '
        f'PC 시세 마지막 갱신 {esc(kst(rf.get("finished_at")))}</div>'
        '<div class="sub">연구 계산 · 운영 미채택 · 실제 「주간 ETF 점검」 순위는 바뀌지 않습니다</div>'
        f'<p class="lead">{esc(lead)}</p><ul class="lines">{"".join(lines)}</ul></div>'
    )


# ---------------- ① ----------------


def _weights_table(sel: Mapping[str, Any]) -> str:
    rows = []
    for c in COMBOS:
        cls = ' class="chosen"' if (not sel["default"] and c == sel["chosen"]) else ""
        mark = "← 고름" if cls else ""
        rows.append(
            f"<tr{cls}><td>{LABEL[c]}</td><td class=num>{pp(sel['means']['high'][c])}</td>"
            f"<td class=num>{pp(sel['means']['small'][c])}</td>"
            f"<td class=num>{pp(sel['score'][c])}</td><td>{mark}</td></tr>"
        )
    return (
        '<div class="scroll"><table><thead><tr><th>순위 개선 비중<br>(월간 상승폭은 나머지)</th>'
        "<th class=num>많이 오른 범위<br>평균 차이</th><th class=num>소폭 오른 범위<br>평균 차이</th>"
        "<th class=num>비교 점수<br>(두 범위 평균)</th><th></th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table></div>"
    )


def _slot_counts(sel: Mapping[str, Any]) -> str:
    n: dict[str, int] = {}
    for s in sel["slots"]:
        n[s["state"]] = n.get(s["state"], 0) + 1
    return (
        " · ".join(f"{SLOT_STATES[k]} {v}주" for k, v in n.items() if k != "USED")
        or "없음"
    )


def _used_span(sel: Mapping[str, Any]) -> str:
    used = [s["signal"] for s in sel["slots"] if s["state"] == "USED"]
    if not used:
        return "없음"
    return f"봉인 KRX 자료의 {used[0]} ~ {used[-1]} 마감 주 {len(used)}주"


def one(data: Mapping[str, Any]) -> str:
    sel = data.get("selection")
    if sel is None:
        body = '<p class="note">공식 실행 결과가 없어 이번 주 숫자를 계산하지 못했습니다.</p>'
    else:
        first, last = sel["slots"][0]["signal"], sel["slots"][-1]["signal"]
        span = f"최근 {sel['n_scheduled']}주({esc(first)} ~ {esc(last)} 마감 주)"
        count = (
            f"<li>{span} 가운데 쓸 수 있는 주 <b>{sel['n_used']}주</b> — 기준 42주 미만</li>"
            if sel["default"]
            else f"<li>{span} 가운데 <b>{sel['n_used']}주</b>로 계산했습니다(기준 42주 이상).</li>"
        )
        items = [
            count,
            f"<li>가중치 계산에 쓴 자료: {esc(_used_span(sel))}</li>",
            f"<li>빠진 주: {esc(_slot_counts(sel))}</li>",
        ]
        if sel["default"]:
            items.append(
                "<li><b>자료 부족 — 고정 50:50 을 씁니다.</b> 봉인 자료 뒤 주는 자료를 받은 시각을 확인할 수 없어 쓰지 않습니다.</li>"
            )
            last_ok = data.get("last")
            if last_ok:
                items.append(
                    f"<li>숫자를 계산할 수 있었던 가장 최근 기준 주: {esc(md(last_ok['signal']))} · "
                    f"그 주에 고른 숫자 {LABEL[last_ok['chosen']]}({last_ok['n_used']}주로 계산)</li>"
                )
            else:
                items.append("<li>숫자를 계산할 수 있었던 기준 주가 없습니다.</li>")
            items.append(
                "<li>봉인 자료가 더 늘지 않아, 앞으로의 기준 주도 계속 자료 부족으로 표시됩니다.</li>"
            )
        elif len(sel["ties"]) > 1:
            items.append(
                "<li>최고 점수가 같은 숫자가 있어 50% → 25% → 75% 순서로 골랐습니다.</li>"
            )
        tbl = "" if sel["default"] else _weights_table(sel)
        body = (
            f'<ul class="lines">{"".join(items)}</ul>{tbl}'
            '<p class="note">평균 차이 = 그 비중으로 고른 3개의 5거래일 수익 − 1개월 수익률 상위 3개의 수익'
            "(편입 · 청산 각 0.2% 비용 뒤 · 분배금 미반영). 비교 점수가 가장 높은 숫자를 두 범위에 함께 씁니다.</p>"
        )
    caveat = _verify_caveat(data["official"]) if sel is not None else ""
    if caveat:
        body = f'<p class="note"><b>{esc(caveat)}.</b></p>' + body
    return f'<div class="card"><h2><span class="step">1</span>지금 시험해 볼 숫자</h2>{body}</div>'


# ---------------- ② ----------------


def _ol(codes: list[str], names: Mapping[str, str]) -> str:
    return "<ol>" + "".join(f"<li>{etf(c, names.get(c))}</li>" for c in codes) + "</ol>"


def _range_block(
    r: str,
    g: Mapping[str, Any],
    names: Mapping[str, str],
    chosen: str,
    tag: str,
    ref: str,
) -> str:
    """tag = 다시 고른 칸 제목(고른 숫자 · 자료 부족 · 실행 전) · ref = 들어오고 빠짐의 기준 이름."""
    head_ = (
        f"<h3>{esc(RANGE_NAME[r])}</h3><div class=sub>{g['n_range']}개 중 "
        f"4주 전 순위까지 비교 가능 {g['n_comp']}개</div>"
    )
    if g["status"] != "OK":
        return (
            head_
            + '<p class="note">비교할 수 있는 ETF 가 3개보다 적어 이 범위는 고르지 않았습니다.</p>'
        )
    roll = (
        _ol(g["chosen"], names)
        if ref != "고정 50:50"
        else '<p class="note">공식 실행 결과가 있어야 고릅니다.</p>'
    )
    cards = (
        '<div class="methods">'
        f'<div class="m"><div class="t">1개월 순위</div>{_ol(g["base"], names)}</div>'
        f'<div class="m"><div class="t">고정 50:50</div>{_ol(g["fixed"], names)}</div>'
        f'<div class="m re"><div class="t">다시 고른 숫자 {esc(tag)}</div>'
        f"{roll}</div></div>"
    )
    mv = []
    for c in COMBOS:
        m = g["moves"][c]
        if c == chosen:
            txt = f"— ({esc(ref)})"
        elif not m["in"]:
            txt = "같음"
        else:
            txt = (
                '<span class="in">들어옴</span> '
                f'{" · ".join(esc(names.get(x, x)) for x in m["in"])}<br>'
                f'<span class="out">빠짐</span> {" · ".join(esc(names.get(x, x)) for x in m["out"])}'
            )
        mv.append(
            f"<tr><td>{LABEL[c]}</td>"
            f"<td>{' · '.join(esc(names.get(x, x)) for x in g['by'][c])}</td>"
            f"<td>{txt}</td></tr>"
        )
    moves = (
        '<div class="scroll"><table><thead><tr><th>순위 개선 비중</th>'
        f"<th>고른 3개</th><th>{esc(ref)}와 비교</th></tr></thead>"
        f"<tbody>{''.join(mv)}</tbody></table></div>"
    )
    rows = []
    for x in g["rows"]:
        cls = "up" if (x["ret"] or 0) > 0 else "down"
        rows.append(
            f"<tr><td>{esc(x['name'])}</td><td class='num {cls}'>{pct(x['ret'])}</td>"
            f"<td class=num>{esc(x['lag_rank'] if x['lag_rank'] is not None else '—')}"
            f" → {esc(x['rank'])}위</td>"
            f"<td class=num>{x['month']:.3f}</td><td class=num>{x['rank_up']:.3f}</td>"
            + "".join(f"<td class=num>{x['total'][c]:.3f}</td>" for c in COMBOS)
            + "</tr>"
        )
    detail = (
        '<div class="scroll"><table><thead><tr><th>ETF</th><th class=num>1개월</th>'
        "<th class=num>순위<br>4주 전 → 지금</th>"
        "<th class=num>월간<br>점수</th><th class=num>순위 개선<br>점수</th>"
        + "".join(f"<th class=num>합계<br>{LABEL[c]}</th>" for c in COMBOS)
        + f"</tr></thead><tbody>{''.join(rows)}</tbody></table></div>"
    )
    return head_ + cards + moves + detail


def _forward(f: Optional[Mapping[str, Any]]) -> str:
    if not f:
        return ""
    rec = f["record"]
    st = rec.get("state")
    if st == "ok":
        when = "전향" if rec.get("kind") == "prospective" else "회고"
        msg = f"{kst(rec.get('confirmed_at'))} 확정({when})"
        if f.get("same") is not None:
            msg += " · 지금 계산과 후보 " + ("같음" if f["same"] else "다름")
    elif st == "none":
        msg = "아직 확정 기록이 없습니다"
    elif st == "unsealed":
        msg = "후보 파일만 있고 확정 파일이 없습니다"
    else:
        msg = f"기록을 읽지 못했습니다({esc(rec.get('why'))})"
    return (
        f'<p class="note">고정 50:50 전향 기록(이 주): 확정 마감 {esc(kst(f["deadline"]))}'
        f"(편입 시가) · {esc(msg)}. 이 기록은 읽기만 합니다.</p>"
    )


def two(data: Mapping[str, Any]) -> str:
    cand = data.get("candidates")
    gate = data["gate"]
    if cand is None:
        why = data.get("candidates_why")
        if not gate.get("ok"):
            body = (
                f'<p class="note"><b>{esc(gate["text"])}</b> — {esc(gate["next"])}'
                " 자료가 준비되면 후보를 보입니다.</p>"
            )
        else:
            body = (
                f'<p class="note">이번 주 후보를 계산하지 못했습니다({esc(why)}).</p>'
            )
        return (
            '<div class="card"><h2><span class="step">2</span>이번 주에 볼 ETF</h2>'
            f'{body}{_forward(data.get("forward"))}</div>'
        )
    sel = data.get("selection")
    if sel is None:
        tag = (
            "— 공식 실행 기록을 읽지 못함"
            if data["official"].get("state") == "error"
            else "— 공식 실행 전"
        )
        chosen, ref = DEFAULT, "고정 50:50"
    elif sel["default"]:
        chosen, tag, ref = (
            DEFAULT,
            "— 자료 부족 · 고정 50:50",
            "고른 숫자(자료 부족 · 50%)",
        )
    else:
        chosen, tag, ref = sel["chosen"], LABEL[sel["chosen"]], "고른 숫자"
    lag = cand["lag"]
    sub = (
        f"전체 후보 {cand['n_pop']}개 · 1개월 수익률이 0%보다 큰 ETF {cand['n_positive']}개 · "
        f"그 중앙값 {pct(cand['median_positive'])} · 4주 전 비교일 {md(lag['date'])}(후보 {lag['n']}개)"
    )
    blocks = "".join(
        _range_block(r, cand["ranges"][r], data["names"][r], chosen, tag, ref)
        for r in RANGES
    )
    return (
        '<div class="card"><h2><span class="step">2</span>이번 주에 볼 ETF</h2>'
        f'<div class="sub">{esc(sub)}</div>{blocks}'
        '<p class="note">순위는 전체 후보 안 1개월 수익률 순위입니다. 점수는 그 범위의 비교 가능 ETF 안에서 0 ~ 1 로 바꾼 값이고, '
        "합계 = 월간 점수 × (1 − 비중) + 순위 개선 점수 × 비중입니다.</p>"
        f"{_forward(data.get('forward'))}"
        '<p class="note">ETF 이름을 누르면 연구판의 그 ETF 검토'
        "(① 왜 이번에 보나 → 지난 네 주 → AI 질문 → 내 판단)로 갑니다.</p></div>"
    )


# ---------------- ③ ----------------


def _dirs(s: Mapping[str, Any]) -> str:
    out = []
    for v in s["subs"].values():
        d = v["delta"]
        out.append("—" if d is None else ("+" if d > 0 else ("0" if d == 0 else "−")))
    return " · ".join(out)


def _turn(v: Optional[float]) -> str:
    if v is None:
        return "—"
    x = round(v, 2)
    return f"{0.0 if x == 0 else x:+.2f}개"


def _cmp_rows(sm: Mapping[str, Any]) -> str:
    rows = []
    for name in COMPARISONS:
        s = sm[name]["base"]
        b = s["bootstrap"]
        bold = name in ("roll_base", "roll_fixed")
        label = (
            f"<b>{CMP_NAME[name]}</b>"
            if bold
            else f"<span class=sub>{CMP_NAME[name]}</span>"
        )
        rows.append(
            f"<tr><td>{label}</td><td class=num>{pp(s['delta'])}</td>"
            f"<td class=num>{pp(b['lo'])} ~ {pp(b['hi'])}</td>"
            f"<td class=num>{_dirs(s)}</td><td class=num>{s['diff_weeks']}</td>"
            f"<td class=num>{_turn(s['turn_more'])}</td>"
            f"<td class=num>{pp(s['top_excluded'])}</td></tr>"
        )
    return "".join(rows)


def _range_result(r: str, rep: Mapping[str, Any]) -> str:
    sm = rep["summary"][r]
    j = rep["judge"][r]
    rb, rf, ps = sm["roll_base"]["base"], sm["roll_fixed"]["base"], sm[PAIRSET]["base"]
    sel = rep["selection"]
    tbl = (
        '<div class="scroll"><table><thead><tr><th>비교</th><th class=num>주당 평균<br>차이</th>'
        "<th class=num>불확실성<br>범위(95%)</th><th class=num>기간별 방향<br>21–22 · 23–24 · 25–26</th>"
        "<th class=num>후보가<br>달라진 주</th><th class=num>교체<br>증가</th>"
        "<th class=num>가장 유리한<br>5주 뺀 평균</th></tr></thead>"
        f"<tbody>{_cmp_rows(sm)}</tbody></table></div>"
    )
    kx = rb["kodex"]
    items = [
        "<li>고른 숫자: "
        + " · ".join(f"{LABEL[c]} {n}주" for c, n in sel["chosen"].items())
        + f" · 자료 부족 기본값 {sel['default']}주 · 숫자가 바뀐 횟수 {sel['switches']}회</li>",
        f"<li>평가한 주 {rb['valid']} / 예정 {rb['scheduled']} · "
        f"빠진 주: 가격 미확인 {rb['invalid']} · 선정 부족 {rb['few']}</li>",
        f"<li>KODEX 200 대비(주당): 1개월 순위 {pp(kx['base_excess'])} · "
        f"고정 50:50 {pp(rf['kodex']['base_excess'])} · "
        f"다시 고르기 {pp(kx['exp_excess'])}</li>",
        f"<li>고정 50:50 − 1개월 순위를 POC7-05 와 같은 주 집합(두 묶음이 평가된 {ps['valid']}주)으로 보면 {pp(ps['delta'])}"
        f"(95% {pp(ps['bootstrap']['lo'])} ~ {pp(ps['bootstrap']['hi'])})"
        " — 위 표는 네 묶음이 모두 평가된 주만 셉니다.</li>",
    ]
    ref = []
    for key, tag in (
        ("cost40", "비용을 편입 · 청산 각 0.4% 로 올리면"),
        ("alt", "가격이 빠진 자리를 현금으로 보면"),
    ):
        a, b = sm["roll_base"][key], sm["roll_fixed"][key]
        ref.append(
            f"<li>{tag}: 1개월 순위 대비 {pp(a['delta'])}"
            f"(95% {pp(a['bootstrap']['lo'])} ~ {pp(a['bootstrap']['hi'])} · {a['valid']}주) · "
            f"고정 50:50 대비 {pp(b['delta'])}"
            f"(95% {pp(b['bootstrap']['lo'])} ~ {pp(b['bootstrap']['hi'])})</li>"
        )
    return (
        f"<h3>{esc(RANGE_NAME[r].split(' —')[0])}</h3>{tbl}<ul class='lines'>{''.join(items)}</ul>"
        f"<div class='verdict'>결론: {esc(j['label'])} — {esc(_verdict_reason(j, sm))}</div>"
        "<details><summary>참고: 비용을 올리거나 · 빠진 가격을 현금으로 볼 때</summary>"
        f"<ul class='lines'>{''.join(ref)}</ul>"
        "<p class='note'>다시 고른 숫자는 그대로 두고 그 주 성적만 다시 계산합니다.</p></details>"
    )


def three(data: Mapping[str, Any]) -> str:
    off = data["official"]
    if off.get("state") != "ok":
        why = (
            f"공식 실행 기록을 읽지 못했습니다({esc(off.get('why'))}) — 개발자에게 알려 주세요."
            if off.get("state") == "error"
            else "공식 실행 전이라 지난 기간 결과가 없습니다."
        )
        return (
            '<div class="card"><h2><span class="step">3</span>그 숫자가 쓸 만했나</h2>'
            f'<p class="note">{why}</p></div>'
        )
    rep = off["report"]
    vtxt = _verify_caveat(off) or "독립 검산 일치"
    return (
        '<div class="card"><h2><span class="step">3</span>그 숫자가 쓸 만했나</h2>'
        '<div class="sub">2021-01-08 ~ 2026-08-21 기준 주(회고 확인) · '
        "다음 거래일 시가에 사서 5거래일 뒤 시가에 판 것으로 계산 · "
        f"편입 · 청산 각 0.2% 비용 · 분배금 미반영 · 봉인 KRX 자료 · {esc(vtxt)}</div>"
        + "".join(_range_result(r, rep) for r in RANGES)
        + "</div>"
    )


def method(data: Mapping[str, Any]) -> str:
    off = data["official"]
    sealed_end = data.get("sealed_end") or "—"
    rf = data.get("refresh") or {}
    run = "" if off.get("state") != "ok" else f" · 공식 실행 {esc(off['run'])}"
    return (
        '<div class="card"><details open><summary>어떻게 계산했나</summary><ul class="lines">'
        "<li>매주 그 주 마지막 거래일 마감(15:30) 전에 결과를 알 수 있던 최근 52주만 봅니다.</li>"
        "<li>결과를 알 수 있는 때 = 판 날의 다음 거래일 아침 8시(거래소 공개 일정 · 실제로 받은 시각은 기록이 없음).</li>"
        "<li>두 범위 모두 네 방식(1개월 순위 · 25 · 50 · 75%)을 평가할 수 있었던 주만 셉니다. 42주보다 적으면 고정 50:50 을 씁니다.</li>"
        "<li>정한 숫자는 그 주의 두 범위에 함께 씁니다. 숫자 후보와 52주 · 42주는 결과를 보기 전에 고정했습니다.</li>"
        "</ul></details><details><summary>숫자마다 자료 시점</summary><ul class='lines'>"
        f"<li>지난 기간 성적 · 52주 채점: 봉인 KRX 자료(~{esc(sealed_end)}){run}</li>"
        f"<li>이번 주 후보 · 순위 · 점수: PC 시세 · 선별 기준일 {esc(md(data['week'].get('w0')))}"
        f" · 마지막 갱신 {esc(kst(rf.get('finished_at')))}</li>"
        "<li>봉인 자료 뒤 주: 자료를 받은 시각을 확인할 수 없어 52주 채점에 넣지 않음</li>"
        f"<li>{esc(PRICE_NOTE)}</li></ul></details></div>"
    )


def render(data: Mapping[str, Any]) -> str:
    body = head(data) + one(data) + two(data) + three(data) + method(data)
    return (
        '<!doctype html><html lang="ko"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>가중치 다시 고르기 · 연구</title>{CSS}</head><body><div class='wrap'>"
        '<div class="sub"><a class="etf" href="/">‹ 연구 화면(관심 ETF 검토)으로</a></div>'
        f"{body}</div></body></html>"
    )


def render_error(why: str) -> str:
    return render_shell(
        '<div class="card"><h1>가중치 다시 고르기</h1>'
        f'<p class="note">이 화면을 만들지 못했습니다 — {esc(why)}</p></div>'
    )


def render_shell(inner: str) -> str:
    return (
        '<!doctype html><html lang="ko"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>가중치 다시 고르기 · 연구</title>{CSS}</head>"
        f"<body><div class='wrap'>{inner}</div></body></html>"
    )
