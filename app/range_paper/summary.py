"""POC7-16 — 터미널 결론 최대 3줄 · Markdown 요약 한 장(PLAN V1 §4 · 판정 Q1).

쉬운 한국어 · 결론 먼저. 표 이름 · 받은 시각 · 지문 같은 기술 정보는 '자세히' 안에 둔다.
"""

from __future__ import annotations

import re
from datetime import date, datetime

from app.range_paper import availability as AV
from app.range_paper import check as CK
from app.range_paper import rules as RU

_WD = "월화수목금토일"
# str.splitlines 가 줄을 나누는 글자 전부(앞뒤 공백 포함)
_BREAKS = re.compile(r"(?:[ \t]*[\r\n\v\f\x1c\x1d\x1e\x85\u2028\u2029])+[ \t]*")


_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")  # 줄바꿈을 편 뒤 남은 제어 글자(ESC 등)


def one_line(text: str) -> str:
    """줄바꿈은 ' / ' 로 펴고 다른 제어 글자는 지운다 — 터미널 결론 줄 수(판정 Q1) · 목록 모양."""
    return _CONTROL.sub("", _BREAKS.sub(" / ", text).replace("\t", " "))


def day_md(day: str) -> str:
    d = date.fromisoformat(day)
    return f"{d.month}/{d.day}({_WD[d.weekday()]})"


def day_short(day: str) -> str:
    d = date.fromisoformat(day)
    return f"{d.month}/{d.day}"


def price(v: float) -> str:
    if float(v).is_integer():
        return f"{int(v):,}"
    return f"{v:,.4f}".rstrip("0").rstrip(".")


def _signed(x: float, unit: str, digits: int = 2) -> str:
    s = f"{x * 100:+.{digits}f}"
    if float(s) == 0:
        return f"{0:.{digits}f}{unit}"
    return s.replace("-", "−") + unit


def pct(x: float) -> str:
    return _signed(x, "%")


def pp(x: float) -> str:
    return _signed(x, "%p")


def kst(t: object) -> str:
    dt = AV.parse_time(t) if isinstance(t, str) else t
    return dt.astimezone(AV.KST).strftime("%Y-%m-%d %H:%M:%S") if dt else "알 수 없음"


def _hm(dt: datetime) -> str:
    dt = dt.astimezone(AV.KST)
    return f"{dt.month}/{dt.day} {dt:%H:%M}"


def _idx(rep: CK.Report, day: str) -> int:
    return 5 if day == rep.week.end else rep.week.days.index(day)


def _dl(rep: CK.Report, i: int) -> str:
    if i == 5:
        return f"공통 종료 {day_md(rep.week.end)}"
    return f"{i}일 {day_md(rep.week.days[i])}"


def _vl(rep: CK.Report, v: AV.Value) -> str:
    if v.day not in rep.week.days and v.day != rep.week.end:
        return f"{day_md(v.day)} {'시가' if v.field == 'open' else '종가'}"
    return f"{_dl(rep, _idx(rep, v.day))} {'시가' if v.field == 'open' else '종가'}"


def _app_line(rep: CK.Report) -> str:
    a, why = rep.applicability, rep.applicability_why
    if a == CK.FORWARD:
        return f"전향 평가 대상이다({why})"
    if a == CK.RULE_CHECK:
        return f"규칙 검산이다({why})"
    if a == CK.PENDING:
        return f"적용 여부 미정 — {why}"
    return ""


def _state_line(rep: CK.Report) -> str:
    w, b = rep.walk, rep.box
    if w.state == RU.WAIT:
        return "대기 — 진입 신호 아직 없음"
    if w.state == RU.ENTRY_DUE:
        k = _idx(rep, w.entry_signal.day)
        sig = price(w.entry_signal.value)
        return f"진입 예정 — {_dl(rep, k)} 종가 {sig} 진입 신호 · {_dl(rep, k + 1)} 시가에 편입"
    if w.state == RU.HOLDING:
        tail = (
            "청산 신호 없음 → 공통 종료 시가에 정리"
            if w.stop is None
            else "청산 신호 아직 없음"
        )
        return f"모의 보유 — {_dl(rep, w.entry_i)} 시가 {price(w.entry.value)} 편입 · {tail}"
    if w.state == RU.EXIT_DUE:
        k = _idx(rep, w.exit_signal.day)
        cond = (
            f"≥ 중간값 {price(b.mid)}"
            if w.exit_why == RU.MID
            else f"< 하단 {price(b.low)}"
        )
        sig = price(w.exit_signal.value)
        return f"청산 예정 — {_dl(rep, k)} 종가 {sig} {cond} · {_dl(rep, k + 1)} 시가에 청산"
    if w.state == RU.EXITED:
        tail = "(평가 끝과 겹침)" if w.exit_i == 5 else ""
        return f"{RU.EXITED} — {_dl(rep, w.exit_i)} 시가 {price(w.exit.value)} 에 청산{tail}"
    if w.closed_why == RU.BELOW_LOW:
        k = _idx(rep, w.closed_at.day)
        close = price(w.closed_at.value)
        return f"진입 기회 종료 — {_dl(rep, k)} 종가 {close} < 하단 {price(b.low)}"
    if w.closed_why == RU.LAST_DAY_SIGNAL:
        close = price(w.closed_at.value)
        return f"진입 기회 종료 — {_dl(rep, 4)} 종가 {close} 진입 신호가 공통 종료와 겹쳐 현금으로 끝남"
    return "진입 기회 종료 — 4일까지 진입 신호 없음"


def _done_text(rep: CK.Report) -> str:
    w = rep.walk
    if w.entry is None:
        head = {
            RU.BELOW_LOW: "진입 기회 종료",
            RU.NO_SIGNAL: "진입 신호 없음",
            RU.LAST_DAY_SIGNAL: "4일 진입 신호가 평가 끝과 겹침",
        }[w.closed_why]
        return f"{head} → 현금으로 끝남"
    head = f"{_dl(rep, w.entry_i)} 시가 편입"
    if w.exit is None:
        return f"{head} → 청산 신호 없이 공통 종료 시가에 정리"
    if w.exit_i == 5:
        return f"{head} → 4일 종가 청산 신호 · 공통 종료 시가에 청산(평가 끝과 겹침)"
    return f"{head} → {_dl(rep, w.exit_i)} 시가 청산"


def conclusion(rep: CK.Report) -> list[str]:
    """결론 최대 3줄(터미널 · 요약 맨 위 같은 문장). 기록 글자의 줄바꿈은 한 줄로 편다."""
    return [one_line(line) for line in _conclusion_lines(rep)]


def _conclusion_lines(rep: CK.Report) -> list[str]:
    if rep.hold:
        return [
            f"보류 — {rep.hold}",
            f"박스 기준일 {rep.base} · 관찰 기준 시각 {kst(rep.obs)}",
        ]
    if rep.applicability == CK.EXCLUDED:
        j = rep.judgment
        return [
            "사전 제외 — 이 주는 모의 계산을 하지 않는다",
            f"{j.judge} 판단 '{j.answer}'({kst(j.judged_at)} · 첫 시가 {_hm(rep.t0)} 전)",
            f'"{j.text.strip()}"',
        ]
    app = _app_line(rep)
    if rep.box is None or rep.box_problem:
        return [
            f"모의 상태 · 손익 보류 — {rep.box_problem}",
            rep.basis_note or "박스와 보류 사유는 아래에 적었다",
            app,
        ]
    w, ev = rep.walk, rep.evaluation
    if ev.done:
        r = ev.results[0]
        nums = f"사팔 {pct(r.sapal.ret)} · 계속 보유 {pct(r.hold.ret)} · 차이 {pp(r.diff)}(편도 0.2%)"
        return [f"{_done_text(rep)} · 평가 완료", nums, app]
    stop = ev.stop
    why = AV.explain(stop, _vl(rep, stop))
    if stop.kind not in AV.PROGRESS:
        if w.stop is not None:
            return [
                f"모의 상태 보류 — {why}",
                f"그때까지 상태: {_state_line(rep)}",
                app,
            ]
        return [_state_line(rep), f"평가 보류 — {why}", app]
    if w.stop is None:
        return [
            _state_line(rep),
            "두 경로 비교는 공통 종료 시가가 들어온 뒤 확정한다",
            app,
        ]
    return [_state_line(rep), f"다음 확인: {why}", app]


def _app_md(rep: CK.Report) -> list[str]:
    out = ["", "## 적용 여부", ""]
    if rep.applicability:
        out.append(f"- {rep.applicability} — {rep.applicability_why}")
    if rep.t0 is not None:
        out.append(f"- 첫 시가: {day_md(rep.week.days[0])} {rep.t0:%H:%M}")
    j = rep.judgment
    if j is None:
        out.append("- 횡보 판단: 관찰 기준 시각까지 기록 없음")
        if rep.judgment_later:
            out.append(
                f"  - 그 뒤 판단 기록(원본 시각 {kst(rep.judgment_later)})은 읽지 않음"
            )
        return out
    out += [
        f"- 횡보 판단: {j.judge} '{j.answer}' · 원본 시각 {kst(j.judged_at)}",
        f'  - 원문: "{j.text.strip()}"',
        f"  - 기록한 곳: {j.source}",
        f"  - 옮긴 시각: {kst(j.transcribed_at)} · {j.transcribed_by}",
    ]
    return out


def _box_md(rep: CK.Report) -> list[str]:
    days = rep.week.box_days
    out = ["", f"## 박스({day_short(days[0])} ~ {day_short(days[-1])} 종가 20개)", ""]
    b = rep.box
    if b is None:
        return out + [f"- 박스를 만들 수 없음 — {rep.box_problem}"]
    out += [
        f"- 하단 {price(b.low)}({day_short(b.low_day)}) · 중간값 {price(b.mid)}"
        f" · 상단 {price(b.high)}({day_short(b.high_day)})",
        f"- 진입 조건: 종가 {price(b.low)} ~ {price(b.entry_top)} 이고 전일 종가보다 높을 때",
        f"- 청산 조건: 편입한 날 종가부터 중간값 {price(b.mid)} 이상"
        f" 또는 하단 {price(b.low)} 아래면 다음 시가",
        f"- 기준일 종가 {price(b.last_close)}",
    ]
    rec = rep.record
    if rec is not None:
        if rep.box_diffs:
            same = "다름"
        elif len(rep.box_unseen) < len(rec.raw_pairs):
            same = "같음"
        else:
            same = "대조할 종가 없음"
        out.append(
            f"- 고정 기록으로 계산({kst(rec.confirmed_at)} 확정)"
            f" · 관찰 기준 시각까지 받은 같은 20일 DB 종가와 {same}"
        )
        if rep.box_unseen:
            unseen = ", ".join(day_short(d) for d in rep.box_unseen)
            out.append(
                f"  - 관찰 기준 시각 뒤에 다시 받은 종가는 대조하지 않음: {unseen}"
            )
    else:
        out.append("- 고정 기록 없이 지금 DB 에서 계산(관찰 기준 시각까지 받은 종가)")
    if rep.record_written:
        out.append("- 이번 실행에서 첫 시가 전 박스를 고정 기록함")
    if rep.record_note:
        out.append(f"- {rep.record_note}")
    for path, at in rep.box_later:
        out.append(f"  - {path} · 확정 {kst(at)}")
    if rep.box_diffs:
        out += ["", "| 날짜 | 고정 기록 | 관찰 시각 DB |", "| --- | ---: | ---: |"]
        for day, then, now, why in rep.box_diffs:
            cell = price(now) if now is not None else why
            out.append(f"| {day_short(day)} | {price(then)} | {cell} |")
        out.append("")
    if rep.box_problem:
        out.append(f"- 보류 사유: {rep.box_problem}")
    return out


def _no_entry_why(px: float, prev: float, b: RU.Box) -> str:
    if px > b.entry_top:
        return f"진입 상한 {price(b.entry_top)} 위"
    return f"진입 구간 안이지만 전일 {price(prev)} 보다 높지 않음"


def _flow_md(rep: CK.Report) -> list[str]:
    w, b, ev = rep.walk, rep.box, rep.evaluation
    if w is None:
        return []
    out = ["", "## 흐름", ""]
    prev, holding = b.last_close, False
    for k in range(5):
        c = w.closes.get(k)
        if c is None:
            break
        head = f"- {_dl(rep, k)} 종가 {price(c.value)}"
        if not holding:
            if w.closed_at is c and w.closed_why == RU.BELOW_LOW:
                out.append(f"{head} < 하단 {price(b.low)} → 진입 기회 종료")
                break
            if w.entry_signal is c:
                band = f"진입 구간({price(b.low)} ~ {price(b.entry_top)})"
                tail = " · 체결 시가가 공통 종료와 겹쳐 현금으로 끝남" if k == 4 else ""
                out.append(
                    f"{head} — {band} 안이고 전일 {price(prev)} 보다 높음 → 진입 신호{tail}"
                )
                if w.entry is not None:
                    low = (
                        " · 하단 아래 시가지만 신호 뒤라 그대로 편입"
                        if w.entry.value < b.low
                        else ""
                    )
                    out.append(
                        f"- {_dl(rep, w.entry_i)} 시가 {price(w.entry.value)} → 모의 편입{low}"
                    )
                    holding = True
            else:
                out.append(f"{head} — {_no_entry_why(c.value, prev, b)}")
            prev = c.value
            continue
        if w.exit_signal is c:
            cond = (
                f"≥ 중간값 {price(b.mid)}"
                if w.exit_why == RU.MID
                else f"< 하단 {price(b.low)}"
            )
            out.append(f"{head} {cond} → 청산 신호")
            if w.exit is not None:
                tail = "(평가 끝과 겹침)" if w.exit_i == 5 else ""
                out.append(
                    f"- {_dl(rep, w.exit_i)} 시가 {price(w.exit.value)} → 모의 청산{tail}"
                )
            break
        out.append(
            f"{head} — 청산 조건 아님(중간값 {price(b.mid)} 미만 · 하단 {price(b.low)} 이상)"
        )
    if w.closed_why == RU.NO_SIGNAL:
        out.append("- 4일까지 진입 신호 없음 → 진입 기회 종료")
    if w.state == RU.HOLDING and w.stop is None:
        out.append("- 4일까지 청산 신호 없음 → 공통 종료 시가에 정리")
    if ev.end is not None:
        out.append(f"- {_dl(rep, 5)} 시가 {price(ev.end.value)} = 공통 종료")
    if ev.stop is not None:
        out.append(f"- 멈춘 곳: {AV.explain(ev.stop, _vl(rep, ev.stop))}")
    return out


def _mdd(rep: CK.Report, p: RU.Path) -> str:
    if p.mdd_from is None:
        return pct(0.0)

    def lab(i: int) -> str:
        if i == 0:
            return "원금"
        if i == 6:
            return f"{day_short(rep.week.end)} 시가 청산 뒤"
        return f"{day_short(rep.week.days[i - 1])} 종가"

    return f"{pct(p.mdd)}({lab(p.mdd_from)} → {lab(p.mdd_to)})"


def _eval_md(rep: CK.Report) -> list[str]:
    out = ["", "## 평가", ""]
    ev = rep.evaluation
    if ev is None:
        why = (
            "사전 제외라 계산하지 않음" if rep.applicability == CK.EXCLUDED else "보류"
        )
        return out + [f"- {why}"]
    if not ev.done:
        if ev.stop.kind in AV.PROGRESS:
            return out + ["- 진행 중 — 공통 종료 시가가 들어오면 계산한다"]
        return out + [f"- 보류 — {AV.explain(ev.stop, _vl(rep, ev.stop))}"]
    a, b = ev.results
    out += [
        f"공통 시작 {_dl(rep, 0)} 시가 {price(ev.start.value)}"
        f" → 공통 종료 {day_md(rep.week.end)} 시가 {price(ev.end.value)}",
        "",
        "| 항목 | 편도 0.2% | 편도 0.4% |",
        "| --- | ---: | ---: |",
        f"| 사팔 | {pct(a.sapal.ret)} | {pct(b.sapal.ret)} |",
        f"| 계속 보유 | {pct(a.hold.ret)} | {pct(b.hold.ret)} |",
        f"| 차이(사팔 − 계속 보유) | {pp(a.diff)} | {pp(b.diff)} |",
        f"| 사팔 주중 최대 낙폭 | {_mdd(rep, a.sapal)} | {_mdd(rep, b.sapal)} |",
        f"| 계속 보유 주중 최대 낙폭 | {_mdd(rep, a.hold)} | {_mdd(rep, b.hold)} |",
        "",
    ]
    w = rep.walk
    sign = (
        "놓친 상승"
        if ev.waiting > 0
        else "피한 하락" if ev.waiting < 0 else "변화 없음"
    )
    where = (
        "진입 없음"
        if w.entry is None
        else f"0일 시가 → {_dl(rep, w.entry_i)} 편입 시가"
    )
    out.append(f"- 대기 중 가격 변화: {pct(ev.waiting)}({where} · {sign} · 비용 전)")
    if a.split is not None:

        def p4(x: float) -> str:
            return _signed(x, "%", 4)

        out += [
            "",
            "| 청산 손익 나눔(원금 대비) | 편도 0.2% | 편도 0.4% |",
            "| --- | ---: | ---: |",
            f"| ① 편입 시가 → 신호 종가 | {p4(a.split.move)} | {p4(b.split.move)} |",
            f"| ② 신호 종가 → 청산 시가(갭) | {p4(a.split.gap)} | {p4(b.split.gap)} |",
            f"| ③ 편입 비용 | {p4(a.split.entry_cost)} | {p4(b.split.entry_cost)} |",
            f"| ③ 청산 비용 | {p4(a.split.exit_cost)} | {p4(b.split.exit_cost)} |",
            f"| 순손익(① + ② − ③) | {p4(a.split.net)} | {p4(b.split.net)} |",
        ]
    return out


def _batch_lines(rep: CK.Report, fetched: list[str]) -> list[str]:
    out = []
    for f in fetched:
        b = rep.batches.get(f)
        if b is None:
            out.append(f"- 가격 근거: 받은 시각 {kst(f)} 수집판 — 기록 없음")
            continue
        exs = ", ".join(b.ex_dates) or "없음"
        out.append(
            f"- 가격 근거: 받은 시각 {kst(f)} 수집판 · 원가격 {b.raw_from} ~ {b.raw_through}"
            f" · 분배락 확인 {b.ex_from} ~ {b.ex_through}(적용일 {exs})"
        )
        out += [f"  - {t}" for t in b.evidence]
    return out


def _detail_md(rep: CK.Report) -> list[str]:
    wk = rep.week
    out = ["", "## 자세히", ""]
    if wk is not None:
        out.append(
            f"- 평가 주: {day_md(wk.days[0])} ~ {day_md(wk.days[4])} · 공통 종료 {day_md(wk.end)} 시가"
        )
    out.append(f"- 관찰 기준 시각: {kst(rep.obs)} · 실행 시각 {kst(rep.now)}")
    used = rep.used_values()
    fetched = sorted({v.row.fetched_at for v in used} | set(rep.box_fetched))
    if fetched:
        last = max(fetched, key=lambda f: AV.parse_time(f) or rep.now)
        out.append(f"- 쓴 값의 마지막 받은 시각: {kst(last)}")
    sources = sorted({v.row.source for v in used})
    src = f" · 출처 칸 {', '.join(sources)}" if sources else ""
    out.append(
        f"- 시세: PC DB 저장 시세(state/market/market_data.sqlite · etf_daily_price{src})"
    )
    rec = rep.record
    if rec is not None:
        out.append(f"- 박스 기록: {rec.path} · 파일 sha256 {rec.file_sha256}")
        out.append(
            f"  - 20쌍 지문 {rec.pairs_sha256} · 박스 자료 받은 시각 {kst(rec.source_fetched_at)}"
        )
        if rec.ratio is None:
            out.append("  - 이 기록에는 가격 기준 칸이 없음(POC7-12 기록)")
        else:
            out.append(
                f"  - 기록 배율 {price(rec.ratio)} · 기준일 원종가 {price(rec.base_raw_close)}"
            )
    bb = rep.base_batch
    if wk is not None and bb is not None:
        exs = [e for e in bb.ex_dates if wk.box_days[0] < e <= wk.base]
        if exs:
            ex = ", ".join(day_short(e) for e in exs)
            out.append(
                f"- 가격 기준: 박스가 {ex} 분배락 앞뒤에 걸침 → 같은 판 조정종가 × 기준일 배율 1"
            )
        else:
            out.append("- 가격 기준: 박스 20일 사이 확인된 분배락 없음 · 기준일 배율 1")
    out += _batch_lines(rep, fetched)
    if rep.basis_note:
        out.append(f"- {rep.basis_note}")
    if wk is not None:
        span = [*wk.box_days, *wk.days, wk.end]
        for d in span:
            if d in AV.EXCEPTION_HOURS:
                h = AV.EXCEPTION_HOURS[d]
                hours = f"{h[0]:%H:%M} ~ {h[1]:%H:%M}" if h else "시각 미확인"
                out.append(f"- 정규장 예외일: {day_md(d)} {hours}")
    if rep.judgment is not None:
        out.append(f"- 판단 기록: {rep.judgment.path}")
    if used:
        out += _used_table(rep, used)
    return out


def _used_table(rep: CK.Report, used: list[AV.Value]) -> list[str]:
    """계산에 쓴 값만 — 확인을 거친 시가 · 종가와 체결일에 확인한 거래량(판정 Q5)."""
    fills = {v.day for v in rep.fill_values()}
    cells: dict[str, dict[str, str]] = {}
    rows: dict[str, AV.Row] = {}
    for v in used:
        cells.setdefault(v.day, {})[v.field] = price(v.value)
        rows[v.day] = v.row
    out = [
        "- 쓴 값: — = 계산에 쓰지 않음 · 거래량은 체결일에만 확인",
        "",
        "| 날짜 | 시가 | 종가 | 체결일 거래량 | 받은 시각 |",
        "| --- | ---: | ---: | ---: | --- |",
    ]
    for day in sorted(cells):
        c, r = cells[day], rows[day]
        vol = f"{r.volume:,}" if day in fills else "—"
        out.append(
            f"| {day_md(day)} | {c.get('open', '—')} | {c.get('close', '—')}"
            f" | {vol} | {kst(r.fetched_at)} |"
        )
    return out


def render(rep: CK.Report) -> tuple[list[str], str]:
    """(터미널 결론 줄, Markdown 한 장)."""
    lines = [line for line in conclusion(rep) if line]
    title = f"{rep.base}({_WD[date.fromisoformat(rep.base).weekday()]})"
    md = [f"# KODEX 200 사팔 모의 점검 · 박스 기준일 {title}", "", "## 결론", ""]
    md += [f"- {line}" for line in lines]
    if rep.week is not None and not rep.hold:
        md += _app_md(rep) + _box_md(rep) + _flow_md(rep) + _eval_md(rep)
    md += _detail_md(rep)
    return lines, "\n".join(one_line(x) for x in md) + "\n"
