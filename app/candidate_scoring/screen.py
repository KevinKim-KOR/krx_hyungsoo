"""연구판(POC7-04 · 8770) 화면 조각 — 이번 주 선별식 비교 카드 · 드롭다운 '실험식 후보' 묶음 · ① 선별식 줄(목업 V2).

```text
카드     선별 기준일(최근 완료 주 마감) · 검토 기준일과 다르면 둘 다 · 실험식 = 잠근 식(공식) 또는 연구 계산(가안)
         범위마다 범위 수 · 비교 가능 수 · 기존식 3 ↔ 실험식 3(둘 다 · 실험식에만 · 기존식에만) · 지난 기간 결과 한 줄
         · 점수 표 펼침(실험식 순 위 12개 표시 · 전체 수) · 비교에서 빠진 ETF 펼침 · 겹친 수 · 정의 차이
드롭다운  맨 앞 '실험식 후보' 묶음(두 범위 실험식 3개씩 · 이름을 고르면 그 ETF 검토로)
①        그 ETF 가 든 범위마다 실험식 · 기존식 몇 위 · 점수 식 · 순위 변화(두 날짜 · 그날 분모) · 같은 두 마감일 사이 가격
```
계산은 `current.screen` · `current.for_ticker` — 이 모듈은 그리기만 한다(값이 없으면 그리지 않는다).
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Optional

from app.candidate_scoring.protocol import N_PICK, RANGES
from app.weekly_decision import lines as L
from app.weekly_decision.page_base import esc

KST = timezone(timedelta(hours=9))

TABLE_ROWS = 12
BOND = re.compile(r"채|국고|국채|금리|머니|MMF|CD|KOFR|SOFR|단기|회사채|통안|크레딧")

CSS = """<style>
.sel { border:2px solid #d98b3a; border-radius:10px; padding:12px 14px; margin:10px 0 12px;
  display:grid; gap:4px; }
.sel h2 { margin:0; }
.sel h3 { margin:10px 0 2px; font-size:15px; }
.sel-concl { font-weight:600; margin:6px 0; }
.sel-two { display:grid; grid-template-columns:1fr 1fr; gap:12px; }
.sel-two > div { min-width:0; }
.sel-two ol { margin:4px 0 0; padding-left:20px; display:grid; gap:8px; }
.sel-two .k { font-size:13px; color:var(--mute); }
.sel .nm { word-break:keep-all; }
.sel .code { font-size:12px; color:var(--mute); }
.tg { font-size:11px; padding:1px 6px; border-radius:8px; border:1px solid currentColor;
  white-space:nowrap; }
.tg.new { color:#b5532b; }
.tg.same { color:#2f6f5e; }
.tg.gone { color:var(--mute); }
.sel .tw { overflow-x:auto; }
.sel table { border-collapse:collapse; font-size:13px; width:100%;
  font-variant-numeric:tabular-nums; }
.sel th, .sel td { padding:4px 6px; border-bottom:1px solid var(--line); text-align:right;
  white-space:nowrap; }
.sel th.l, .sel td.l { text-align:left; white-space:normal; }
@media (max-width:600px) { .sel-two { grid-template-columns:1fr; } }
</style>"""

LABEL = {
    "high": "많이 오른 범위 — 1개월 수익률 상위 30",
    "small": "소폭 오른 범위",
}
SHORT = {"high": "많이 오른", "small": "소폭 오른"}
TOP30 = "1개월 수익률 상위 30"  # 상위 30에 1개월 0% 이하가 든 주의 제목(판정 Q2)


def title_of(week: Mapping[str, Any], r: str) -> str:
    if r == "high" and week.get("high_has_negative"):
        return TOP30
    return LABEL[r]


def short_of(week: Mapping[str, Any], r: str) -> str:
    if r == "high" and week.get("high_has_negative"):
        return "상위 30"
    return SHORT[r]


def _pct(v: Optional[float]) -> str:
    return "미확인" if v is None else L.pct(v * 100)


def _pp(v: Optional[float]) -> str:
    return "—" if v is None else L.pct(v * 100, 3) + "p"


def _formula(week: Mapping[str, Any]) -> str:
    w = week["weights"]
    return f"월간 × {w['month']:g} + {w['k']}주 순위 개선 × {w['rank_up']:g}"


def _kind_line(week: Mapping[str, Any]) -> str:
    if week["kind"] == "official":
        return f"실험식 = 잠근 식({esc(_formula(week))}) — 2014 ~ 2020 탐색에서 고른 뒤 잠금"
    return f"실험식 = 연구 계산(가안 · {esc(_formula(week))}) — 공식 식은 탐색 뒤 잠금"


def _lag_line(d: Mapping[str, Any], week: Mapping[str, Any]) -> str:
    lg = d["lag"]
    then = "미확인" if lg["rank"] is None else f"{lg['rank']}위({lg['n']}개 중)"
    return (
        f"순위 {L.md(lg['date'])} {then} → {L.md(week['signal'])} "
        f"{d['rank']}위({week['n_pop']}개 중)"
    )


def _price_line(d: Mapping[str, Any], week: Mapping[str, Any]) -> str:
    ch = d["change"]
    v = _pct(ch["value"]) if ch["value"] is not None else f"미확인({ch['why']})"
    return f"같은 기간({L.md(d['lag']['date'])} → {L.md(week['signal'])}) 가격 {v}"


def _score_line(d: Mapping[str, Any], week: Mapping[str, Any]) -> str:
    it, w = d["score"]["items"], week["weights"]
    up = next(v for k, v in it.items() if k.startswith("rank_up"))
    return (
        f"점수 {d['score']['total']:.2f} = 월간 {it['month']:.2f} × {w['month']:g}"
        f" + 순위 개선 {up:.2f} × {w['rank_up']:g}"
    )


def _li(c: str, rg: Mapping[str, Any], week: Mapping[str, Any], kind: str) -> str:
    d = rg["details"][c]
    other = rg["exp"] if kind == "base" else rg["base"]
    only = c not in other
    tag = ("실험식에만" if kind == "exp" else "기존식에만") if only else "둘 다"
    cls = "new" if (only and kind == "exp") else ("gone" if only else "same")
    first = (
        f"1개월 {_pct(d['ret'])} · 전체 {d['rank']}위"
        if kind == "base"
        else _score_line(d, week)
    )
    sub = "".join(
        f'<div class="sub">{esc(t)}</div>'
        for t in (first, _lag_line(d, week), _price_line(d, week))
    )
    return (
        f'<li><a class="nm" href="/?ticker={esc(c)}"><b>{esc(d["name"])}</b></a> '
        f'<span class="code">{esc(c)}</span> <span class="tg {cls}">{tag}</span>{sub}</li>'
    )


RUN_STATE = {
    "STARTED": "계산 중 멈춤",
    "FAILED": "실패",
    "RESULTS": "실행 기록 없이 결과 파일만 남음",
    "BROKEN": "실행 기록 손상",
}
FAILED_TEXT = {
    "lo_positive": "95% 구간이 0 을 포함",
    "gain_min": "차이가 주당 0.05%p 미만",
    "sub_wins": "세 하위 기간 중 양수가 2개 미만",
    "diff_weeks": "선택이 달라진 주가 26주 미만",
    "turn_more": "교체가 주당 0.5개보다 많이 늘어남",
}


def _official_lines(week: Mapping[str, Any], r: str) -> list[str]:
    """지난 기간 결과 — 결론(판정 · 이유) 한 줄 + 범위 · 기준 한 줄."""
    off = week.get("official")
    if week["kind"] != "official":
        return ["지난 기간 결과: 공식 결과 전(탐색 → 식 잠금 → 확인 뒤 이 자리에 결과)"]
    st = (off or {}).get("state")
    if st == "pending":
        return ["지난 기간 결과: 마지막 잠금의 확인 실행 전 — 앞 실행 결과는 쓰지 않음"]
    if st == "failed":
        state = RUN_STATE.get(off.get("status"), "상태 모름")
        return [f"지난 기간 결과: 마지막 확인 실행이 끝나지 않음({state}) — 확인 필요"]
    if st == "changed":
        return [
            "지난 기간 결과: 잠금 · 보고 파일이 확인 실행 기록과 다름 — 다시 확인 필요"
        ]
    if st != "ok":
        return [
            f"지난 기간 결과: 확인 실행 보고를 읽지 못함 — {(off or {}).get('why', '사유 모름')}"
        ]
    o = off["ranges"][r]
    d = _pp(o["delta"])
    if o["code"] == "UNDECIDABLE":
        why = "유효 주 · 확인 가능한 자리가 기준에 못 미침"
    elif o["code"] == "NOT_OBSERVED":
        why = f"실험식이 기존식보다 높지 않음(주당 {d})"
    elif o["code"] == "CANDIDATE":
        why = f"실험식이 주당 {d} 높고 95% 구간도 0 보다 큼"
    else:
        miss = [FAILED_TEXT.get(k, k) for k in o["failed"]]
        if not miss and not o["alt_ok"]:  # 기본 조건은 다 넘고 대안 처리만 못 넘음
            miss.append("결측을 달리 처리하면 조건 미달")
        why = f"실험식이 주당 {d} 높았지만 " + " · ".join(miss)
    ver = {
        "MATCH": "독립 검산 일치",
        "MISMATCH": "독립 검산 어긋남",
        "changed": "검산 뒤 기록이 바뀜 — 다시 검산 필요",
        "broken": "검산 기록을 읽지 못함",
        "old": "검산 기록이 옛 형식 — 다시 검산 필요",
        "unfinished": "마지막 검산이 근거를 읽지 못하고 멈춤 — 다시 검산 필요",
    }.get(off["verify"], "독립 검산 전")
    return [
        f"지난 기간 결과: {o['label']} — {why}",
        f"(2021 ~ 2026-08 회고 확인 · 다음 5거래일 · 비용 후 · 유효 {o['valid']}주"
        f" · 95% 구간 {_pp(o['lo'])} ~ {_pp(o['hi'])} · {ver})",
    ]


def _range_head(week: Mapping[str, Any], r: str) -> tuple[str, list[str]]:
    rg = week["ranges"][r]
    if r == "high":
        subs = ["「주간 ETF 점검」 상위 30과 같은 목록"]
        if week["high_has_negative"]:
            subs.append(
                "이번 주 상위 30에 1개월 0% 이하 ETF 가 들어 있어 '많이 오른 범위' 대신 이 제목"
            )
        return title_of(week, r), subs
    med = week["median_positive"]
    title = f"{LABEL[r]} — 1개월 0% 초과 · {_pct(med)} 이하"
    n_bond = sum(
        1 for c in rg["codes"] if BOND.search((rg.get("names") or {}).get(c) or "")
    )
    subs = [
        f"1개월 수익률이 0% 초과인 ETF {week['n_positive']}개의 중앙값({_pct(med)}) 이하"
        " · 경계 같은 값 포함 · 채권 · 금리형도 포함"
    ]
    if rg.get("names"):
        subs.append(f"이름으로 본 채권 · 금리형 {n_bond}개(관찰 · 공식 분류 아님)")
    return title, subs


def _block(week: Mapping[str, Any], r: str) -> str:
    rg = week["ranges"][r]
    title, subs = _range_head(week, r)
    head = "".join(f'<div class="sub">{esc(s)}</div>' for s in subs)
    count = (
        f"범위 {rg['n_range']}개 · 비교 가능 {rg['n_comp']}개"
        "(1 · 2 · 4주 전 순위가 모두 있는 ETF)"
    )
    parts = [
        f'<div class="sel-range"><h3>{esc(title)}</h3>{head}',
        f'<div class="sub">{esc(count)}</div>',
        *(f'<div class="sub">{esc(x)}</div>' for x in _official_lines(week, r)),
    ]
    if rg["status"] != "OK":
        parts.append(
            f'<p class="sel-concl">비교 가능한 ETF 가 {N_PICK}개보다 적어 이번 주는 고르지 않았습니다</p></div>'
        )
        return "".join(parts)
    n_diff = len(set(rg["exp"]) - set(rg["base"]))
    concl = (
        f"3개 중 {n_diff}개를 다르게 골랐습니다" if n_diff else "같은 3개를 골랐습니다"
    )
    base = "".join(_li(c, rg, week, "base") for c in rg["base"])
    exp = "".join(_li(c, rg, week, "exp") for c in rg["exp"])
    rows = "".join(
        f"<tr><td>{i}</td><td class=\"l\">{esc(rg['details'][c]['name'])}</td>"
        f"<td>{esc(_pct(rg['details'][c]['ret']))}</td>"
        f"<td>{esc(_lag_rank(rg['details'][c]))} → {rg['details'][c]['rank']}</td>"
        f"<td>{rg['scores'][c]['items']['month']:.2f}</td>"
        f"<td>{_up(rg['scores'][c]):.2f}</td>"
        f"<td><b>{rg['scores'][c]['total']:.2f}</b></td></tr>"
        for i, c in enumerate(rg["order_exp"][:TABLE_ROWS], 1)
    )
    shown = min(TABLE_ROWS, rg["n_comp"])
    k_date = L.md(week["lags"][str(week["weights"]["k"])]["date"])
    parts += [
        f'<p class="sel-concl">기존식과 실험식이 {esc(concl)}</p>',
        '<div class="sel-two">',
        f'<div><div class="k">기존식 · 1개월 수익률 순</div><ol>{base}</ol></div>',
        f'<div><div class="k">실험식 · {esc(_formula(week))}</div><ol>{exp}</ol></div>',
        "</div>",
        f"<details><summary>이 범위 점수 보기(실험식 순 위 {shown}개 표시 · 전체 {rg['n_comp']}개)</summary>"
        '<div class="tw"><table><thead><tr><th>실험 순</th><th class="l">ETF</th><th>1개월</th>'
        f"<th>순위 {esc(k_date)} → {esc(L.md(week['signal']))}</th><th>월간 점수</th>"
        f"<th>개선 점수</th><th>합계</th></tr></thead><tbody>{rows}</tbody></table></div></details>",
    ]
    parts.append(_alt_html(week, r))
    if rg["missing"]:
        names = rg.get("names") or {}
        miss = "".join(
            f'<li>{esc(names.get(c) or c)} <span class="code">{esc(c)}</span> — {esc(why)}</li>'
            for c, why in rg["missing"]
        )
        parts.append(
            f"<details><summary>비교에서 빠진 ETF {len(rg['missing'])}개</summary>"
            f'<ul class="lines">{miss}</ul></details>'
        )
    parts.append("</div>")
    return "".join(parts)


def _alt_html(week: Mapping[str, Any], r: str) -> str:
    """설정을 바꾼 사례(목업 V1 '설정을 바꾸면' · PLAN §8 · 검증자 r1 F5) — 두 식의 3개 · 들어온 · 빠진 후보의 항목 점수."""
    alt = week.get("alt")
    if not alt or alt["ranges"][r].get("status") != ["OK", "OK"]:
        return ""
    c = alt["ranges"][r]
    w = alt["weights"]
    label = f"월간 × {w['month']:g} + {w['k']}주 순위 개선 × {w['rank_up']:g}"
    n = len(c["in"])
    head = f"3개 중 {n}개 바뀜" if n else "같은 3개"
    names = {
        x: week["ranges"][r]["details"][x]["name"]
        for x in set(c["exp_a"]) | set(c["exp_b"])
    }

    def ol(codes: list[str]) -> str:
        return "".join(
            f'<li>{esc(names[x])} <span class="code">{esc(x)}</span></li>'
            for x in codes
        )

    def why(x: str, tag: str) -> str:
        y = c["why"][x]
        return (
            f"<li><b>{esc(y['name'])}</b> {tag} — 지금 식 {y['a_rank']}위 → 바꾼 식 {y['b_rank']}위"
            f"<div class=\"sub\">월간 {y['a']['items']['month']:.2f} · 순위 개선 {_up(y['a']):.2f}"
            f" · 합계 {y['a']['total']:.2f} → {y['b']['total']:.2f}</div></li>"
        )

    moved = "".join(why(x, "들어옴") for x in c["in"]) + "".join(
        why(x, "빠짐") for x in c["out"]
    )
    return (
        f"<details><summary>설정을 바꾸면(순위 개선 가중치 {w['rank_up']:g} · 같은 {w['k']}주)"
        f" — {esc(head)}</summary>"
        f'<div class="sub">연구 계산 — 판정에 쓰지 않음 · 같은 범위 · 같은 비교 가능 ETF · 같은 선별 기준일</div>'
        '<div class="sel-two">'
        f'<div><div class="k">지금 식 · {esc(_formula(week))}</div><ol>{ol(c["exp_a"])}</ol></div>'
        f'<div><div class="k">바꾼 식 · {esc(label)}</div><ol>{ol(c["exp_b"])}</ol></div></div>'
        + (f'<ul class="lines">{moved}</ul>' if moved else "")
        + "</details>"
    )


RUN_WORD = {
    "OK": "끝남",
    "RESULTS": "결과 파일 남음",
    "BROKEN": "기록 손상",
    "FAILED": "실패",
    "STARTED": "계산 중 멈춤",
}


def _relock_line(off: Mapping[str, Any]) -> str:
    """다시 잠근 잠금의 사실 — 잠금 기록에 적힌 앞 실행 상태 · 탐색 뒤 바뀐 곳 · 사유(반박 검토 N3 · 고정 문장 아님)."""
    runs = (
        " · ".join(
            f"{RUN_WORD.get(k, k)} {n}"
            for k, n in sorted(off.get("previous_runs", {}).items())
        )
        or "없음"
    )
    drift = off.get("explore_drift") or []
    code = sum(1 for d in drift if d.startswith("코드 "))
    other = [d for d in drift if not d.startswith("코드 ")]
    changed = " · ".join(([f"코드 {code}파일"] if code else []) + other) or "없음"
    return f"다시 잠근 잠금 — 앞 실행: {runs} · 탐색 뒤 바뀐 곳: {changed} · 사유: {off.get('reason')}"


def _forward_line(week: Mapping[str, Any]) -> Optional[str]:
    """이 주 전향 기록(판정 Q8 '일반 화면은 기록을 조회한다') — 잠근 식일 때만."""
    fw = week.get("forward")
    if week["kind"] != "official" or fw is None:
        return None
    st = fw["state"]
    if st == "none":
        return (
            "이 주 전향 기록: 아직 없음 — 편입 시가 전에 기록 명령(record)으로 남깁니다"
        )
    if st == "unsealed":
        return "이 주 전향 기록: 후보는 남았으나 확정 기록이 없어 전향으로 치지 않음 — 기록 명령을 다시 돌리면 그 시각으로 확정"
    if st == "broken":
        return f"이 주 전향 기록을 읽지 못함 — {fw.get('why', '손상')}"
    when = f"{L.md(fw['confirmed_at'][:10])} {fw['confirmed_at'][11:16]}"
    opn = f"{L.md(fw['entry_open_at'][:10])} {fw['entry_open_at'][11:16]}"
    kind = (
        f"편입 시가({opn}) 전 → 전향"
        if fw["kind"] == "prospective"
        else f"편입 시가({opn}) 뒤 → 회고"
    )
    same = fw["chosen"] == week["combo"] and all(
        fw["ranges"][r]["base"] == week["ranges"][r].get("base")
        and fw["ranges"][r]["exp"] == week["ranges"][r].get("exp")
        for r in RANGES
    )
    if not fw.get(
        "lock_ok"
    ):  # 없는 잠금 · 지금보다 뒤 잠금 · 다른 설정 해시(반박 검토 N7)
        tail = " · 기록의 잠금 근거가 지금 잠금과 맞지 않음"
    elif not same:
        tail = " · 지금 화면 계산과 후보가 다름(자료가 바뀌었을 수 있음)"
    elif fw["lock"] != week.get("lock"):
        tail = " · 앞 잠금(같은 식 · 같은 설정)으로 남긴 기록"
    else:
        tail = ""
    return f"이 주 전향 기록: {when} 확정 · {kind}{tail}{_refresh_tail(fw)}"


def _refresh_tail(fw: Mapping[str, Any]) -> str:
    """POC7-06 판정 Q5 — 확정에 쓴 완료 시장 갱신(새 형식) · 이전 형식은 미기록."""
    r = fw.get("refresh")
    if not r:
        return " · 확정에 쓴 시장 자료 갱신: 미기록(이전 형식 기록)"
    t = datetime.fromisoformat(r["finished_at"].replace("Z", "+00:00")).astimezone(KST)
    return (
        f" · 확정에 쓴 시장 자료 갱신 {t.month}/{t.day} {t:%H:%M} 완료"
        f"(가격 못 받음 {r['price_fail_count']}개)"
    )


def _lag_rank(d: Mapping[str, Any]) -> str:
    return "미확인" if d["lag"]["rank"] is None else str(d["lag"]["rank"])


def _up(s: Mapping[str, Any]) -> float:
    return next(v for k, v in s["items"].items() if k.startswith("rank_up"))


def _safe(fn, fallback):
    """그리기 실패가 POC7-04 검토 화면 전체를 막지 않게(반박 검토 5)."""

    def run(*a):
        try:
            return fn(*a)
        except Exception as e:  # 손상된 기록 · 예상 밖 값 — 이 조각만 대신 보임
            return fallback(e)

    return run


def card_html(week: Optional[Mapping[str, Any]]) -> str:
    return _card_safe(week)


def _card_error(e: Exception) -> str:
    return (
        f'{CSS}<div class="sel"><h2>이번 주 선별식 비교</h2>'
        f'<div class="sub">이번 주 선별식 비교를 그리지 못했습니다({esc(type(e).__name__)})'
        " — 아래 검토는 그대로 씁니다</div></div>"
    )


def _card(week: Optional[Mapping[str, Any]]) -> str:
    """카드 — 값이 없으면(선별 계산 안 붙임) 빈 글."""
    if week is None:
        return ""
    if week.get("state") != "ok":
        why = week.get("why") or "사유 미상"
        return (
            f'{CSS}<div class="sel"><h2>이번 주 선별식 비교</h2>'
            f'<div class="sub">이번 주 선별식 비교를 계산하지 못했습니다({esc(why)}) — 아래 검토는 그대로 씁니다</div></div>'
        )
    lines = [
        f"선별 기준 {L.mdw(week['signal'])} 마감 · 「주간 ETF 점검」 조건 · 전체 {week['n_pop']}개",
    ]
    if week["detail_end"] != week["signal"]:
        lines.append(
            f"아래 검토 기준일은 {L.md(week['detail_end'])} — 이 카드의 값은 {L.md(week['signal'])} 마감 기준"
        )
    off = week.get("official") or {}
    if week["kind"] == "official" and off.get("previous_lock"):
        lines.append(_relock_line(off))
    fwd = _forward_line(week)
    if fwd:
        lines.append(fwd)
    sub = "".join(f'<div class="sub">{esc(x)}</div>' for x in lines)
    tail = f"두 범위가 겹친 ETF {week['overlap']}개 · ETF 이름을 누르면 아래 검토로 바뀝니다"
    return (
        f'{CSS}<div class="sel"><h2>이번 주 선별식 비교</h2>{sub}'
        f'<div class="sub">{_kind_line(week)}</div>'
        + "".join(_block(week, r) for r in RANGES)
        + f'<div class="sub">{esc(tail)}</div>'
        f"<div class=\"sub\">{esc(week['definition_note'])}</div></div>"
    )


def _optgroup(week: Optional[Mapping[str, Any]]) -> str:
    """드롭다운 맨 앞 묶음 — 두 범위 실험식 후보(선택 표시는 원래 묶음에만)."""
    if not week or week.get("state") != "ok":
        return ""
    opts = []
    for r in RANGES:
        rg = week["ranges"][r]
        for i, c in enumerate(rg.get("exp") or [], 1):
            name = rg["details"][c]["name"]
            opts.append(
                f'<option value="{esc(c)}">{short_of(week, r)} · 실험식 {i} · '
                f"{esc(name)} ({esc(c)})</option>"
            )
    if not opts:
        return ""
    label = "잠근 식" if week["kind"] == "official" else "연구 계산"
    return (
        f'<optgroup label="실험식 후보({label} · {esc(L.md(week["signal"]))} 마감)">'
        + "".join(opts)
        + "</optgroup>"
    )


def _fact(sel: Optional[Mapping[str, Any]]) -> Optional[tuple[str, str]]:
    """① 첫 줄(키 · 값 HTML) — 그 ETF 가 두 범위 밖이면 None."""
    if not sel:
        return None
    week = sel
    rows = []
    for r in RANGES:
        x = sel["ranges"].get(r)
        if x is None:
            continue
        d = x["detail"]
        if d is None:
            why = x["missing"] or ("선정 부족" if x["status"] != "OK" else "비교 불가")
            rows.append(f"{short_of(sel, r)} 범위 안 · 비교에서 빠짐({why})")
            continue
        base = "기존식 선정" if x["in_base"] else f"기존식 {d['base_rank']}위(3개 밖)"
        exp = "실험식 선정" if x["in_exp"] else f"실험식 {d['exp_rank']}위(3개 밖)"
        rows += [
            f"{short_of(sel, r)} 범위 {x['n_comp']}개 중 {exp} · {base}",
            _score_line(d, week),
            _lag_line(d, week),
            _price_line(d, week),
        ]
    kind = "잠근 식" if sel["kind"] == "official" else "연구 계산(가안)"
    note = f"{kind} · 이 줄은 {L.md(sel['signal'])} 마감 값"
    if sel["detail_end"] != sel["signal"]:
        note += f" · 검토 기준일은 {L.md(sel['detail_end'])}"
    val = (
        "<br>".join(esc(t) for t in rows) + f'<br><span class="src">{esc(note)}</span>'
    )
    return f"선별식({L.md(sel['signal'])} 마감 기준)", val


_card_safe = _safe(_card, _card_error)
optgroup_html = _safe(_optgroup, lambda e: "")
fact_html = _safe(_fact, lambda e: None)
