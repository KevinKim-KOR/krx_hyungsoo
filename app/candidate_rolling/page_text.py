"""결과 한 장의 화면 글 도구 — 스타일 · 이름표 · 숫자 표시(page_html 이 쓴다 · 쉬운 한국어)."""

from __future__ import annotations

import datetime as dt
import html
from typing import Any, Optional

LABEL = {"w0.25_k4": "25%", "w0.5_k4": "50%", "w0.75_k4": "75%"}
RANGE_NAME = {
    "high": "많이 오른 범위 — 1개월 수익률 상위 30",
    "small": "소폭 오른 범위 — 1개월 0% 초과 · 그 주 양수 중앙값 이하",
}
CMP_NAME = {
    "roll_base": "다시 고르기 − 1개월 순위",
    "roll_fixed": "다시 고르기 − 고정 50:50",
    "w0.25_base": "고정 25% − 1개월 순위",
    "w0.5_base": "고정 50% − 1개월 순위",
    "w0.75_base": "고정 75% − 1개월 순위",
}
COND_NAME = {
    "lo_positive": "95% 구간 하한이 0 보다 큼",
    "gain_min": "평균 차이 주당 0.05%p 이상",
    "sub_wins": "세 기간 중 두 기간 이상 앞섬",
    "turn_more": "교체 증가 0.5 개 이하",
}

CSS = """<style>
:root{--bg:#f6f7f9;--card:#fff;--fg:#1d2330;--mute:#5b6472;--line:#e2e6ec;
--up:#c62828;--down:#1565c0;--acc:#2f5bd3;--warn:#fff8e6;--warnb:#f0d98c;
--warnfg:#6b5200;--hold:#f1f3f7;--pick:#eef4ff;--pickb:#c9d8fb}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);
font:15px/1.6 -apple-system,"Apple SD Gothic Neo","Noto Sans KR",sans-serif;
word-break:keep-all;overflow-wrap:break-word}
.wrap{max-width:920px;margin:0 auto;padding:16px;display:flex;
flex-direction:column;gap:14px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;
padding:16px;min-width:0}
h1{font-size:20px;margin:0 0 4px}
h2{font-size:16px;margin:0 0 8px;display:flex;align-items:center;gap:8px}
h3{font-size:15px;margin:14px 0 6px}
.step{display:inline-flex;width:24px;height:24px;border-radius:50%;
background:var(--fg);color:#fff;font-size:13px;align-items:center;
justify-content:center;flex:none}
.sub{color:var(--mute);font-size:13px}
.lead{font-size:18px;font-weight:700;margin:8px 0 2px}
.lines{margin:6px 0 0;padding-left:18px}.lines li{margin:2px 0}
.scroll{overflow-x:auto;margin-top:6px}.scroll table{min-width:620px}
table{border-collapse:collapse;width:100%;font-size:14px;
font-variant-numeric:tabular-nums}
th,td{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left;
vertical-align:top}
th{color:var(--mute);font-weight:500;font-size:13px;white-space:nowrap}
td.num,th.num{text-align:right;white-space:nowrap}
tr.chosen td{background:var(--pick)}
.methods{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;
margin-top:8px}
.m{border:1px solid var(--line);border-radius:10px;padding:10px;min-width:0}
.m.re{border-color:var(--pickb);background:var(--pick)}
.m .t{font-size:13px;color:var(--mute);margin-bottom:4px}
.m ol{margin:0;padding-left:20px}
a.etf{color:var(--acc);text-decoration:none}
.in{color:var(--up);font-weight:600}.out{color:var(--down);font-weight:600}
.verdict{margin-top:10px;padding:10px 12px;border-radius:8px;
background:var(--hold);font-weight:600}
.note{font-size:13px;color:var(--mute);margin:6px 0 0}
details{margin-top:10px}summary{cursor:pointer;color:var(--acc)}
.up{color:var(--up)}.down{color:var(--down)}
@media (max-width:640px){.methods{grid-template-columns:1fr}}
</style>"""


def esc(v: Any) -> str:
    return html.escape("" if v is None else str(v))


def md(d: Optional[str]) -> str:
    if not d:
        return "—"
    x = dt.date.fromisoformat(str(d)[:10])
    return f"{x.month}/{x.day}"


def pp(v: Optional[float]) -> str:
    return "—" if v is None else f"{v * 100:+.3f}%p"


def pct(v: Optional[float]) -> str:
    return "—" if v is None else f"{v * 100:+.2f}%"


def kst(ts: Optional[str]) -> str:
    if not ts:
        return "—"
    t = dt.datetime.fromisoformat(ts).astimezone(dt.timezone(dt.timedelta(hours=9)))
    return f"{t.month}/{t.day} {t:%H:%M}"


def etf(code: str, name: Optional[str]) -> str:
    return f'<a class="etf" href="/?ticker={esc(code)}">{esc(name or code)}</a>'
