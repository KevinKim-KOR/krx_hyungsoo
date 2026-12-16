"""POC8-05 분할 매수 뒤 반등 매도 · 재매수의 추가 효용 — 연구 CLI(PLAN V1 §3 · §4 · §8 · 설계자 PLAN 판정 2026-12-15).

```text
count   손익 전 대조(POC8-04 기록 사슬 · 30주 · 봉인 칸 1,230 · 단계표 · B 체결 기록 · 첫 매수 300개 차수 · B 독립 재현)
run     공식 1회 — 고정값(verify.ANCHOR) · 실행 흔적(폴더 · attempts.jsonl)이 있으면 입력 전에 멈춤
        → 잠금 안 같은 대조 → 설정 먼저 → A · B 장부 · 매도별 대조 · 집계 · 첫 장 · 보고서 · 해시(실패 = 폴더 밖 기록)
verify  고정값 · 산출물 바이트 → 독립 다시 계산 · 검산 쪽 첫 장 · 보고서 글 · 설정 칸마다 검산 쪽 기대값
        (규칙 · 입력 · 직접 읽은 봉인 · 실행 코드 보관본 · 독립 손익 전 수) 대조 · 기록 1개(폴더 밖 · 기록 폴더가 없거나 연결이면 0개)
```
마지막 줄 = `RESULT {json}` · 종료 코드 0 = 됨 · 2 = 확인 필요
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import traceback
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
from typing import Any, Optional, Sequence

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from app.grid_rebuy import compare as CP  # noqa: E402
from app.grid_rebuy import verify as VF  # noqa: E402
from app.ml_evidence import store  # noqa: E402
from app.regime_compare import fx_verify as FV  # noqa: E402

CheckRequired = CP.CheckRequired
ROOT = Path("state/ml/research/poc8_05")
DB = Path("state/ml/research/krx_etf_universe.sqlite")
LOCK = ".run.lock"  # 기록 폴더 잠금 파일(폴더 아님 · 실행 폴더 세기에 안 들어감)
ATT = "attempts.jsonl"  # 실패 시도 기록(실행 폴더 밖 · 폴더를 지워도 남는 흔적)
OUT = ("config.json", "weeks.json", "result.json", "report.md")
CODE = ("app/grid_rebuy/__init__.py", "app/grid_rebuy/compare.py")
CODE += ("app/grid_rebuy/verify.py", "scripts/run_grid_rebuy.py")
CODE += (
    "app/box_grid/__init__.py",
    "app/box_grid/compare.py",
    "app/box_grid/verify.py",
)
CODE += ("app/grid_paper/plan.py", "app/grid_paper/replay.py")
CODE += ("app/regime_compare/regimes.py", "app/regime_compare/protocol.py")
CODE += ("app/regime_compare/fx_verify.py", "app/drawdown_reentry/data.py")
CODE += ("app/grid_data/verify.py", "app/krx_sealed_reader.py")
KEEP = "poc8_05_run_code"  # 실행 코드 보관 폴더(기록 폴더 옆 · 실행 ID 아래 CODE + SHA256SUMS)
KEYS = {"schema", "run", "created_at", "rules", "inputs", "sealed", "code", "counts"}
# 보관 목록 한 줄 = 소문자 해시 64자 · 공백 둘 · 경로(shasum -a 256 출력 꼴)
SUM_LINE = re.compile(r"([0-9a-f]{64})  (\S+)")
WANT = {"weeks": 30, "groups": {"none": 14, "buy_only": 7, "sold": 9}}
WANT.update(unknown_weeks=4, cells=1230, first_buys=300)


def _dump(obj: Any) -> bytes:
    text = json.dumps(obj, ensure_ascii=False, indent=1, allow_nan=False)
    return (text + "\n").encode("utf-8")


def _norm(obj: Any) -> Any:
    return json.loads(_dump(obj))


def _put(path: Path, data: bytes) -> str:
    with open(path, "xb") as fh:  # 덮어쓰기 없음
        fh.write(data)
    return store.sha256_bytes(data)


# ── 손익 전 대조(count · run 공통) ─────────────────────────────────────────────────
def prepare(base: Path, db: Path = DB) -> dict:
    """입력 확인 전부(새 손익 계산 전) — 하나라도 다르면 입력 확인 필요로 멈춘다."""
    src = CP.read_inputs(base, db)
    c = CP.pre_counts(src)
    bad = [f"count.{k} {c.get(k)!r} ≠ {v!r}" for k, v in WANT.items() if c.get(k) != v]
    vc = VF.counts(VF.rebuild(VF.load(base, db)))
    bad += VF.diff_tree(_norm(c), _norm(vc), "독립 손익 전 수")
    if bad:
        raise CheckRequired(f"입력 확인 필요(손익 계산 전) {len(bad)}곳: {bad[:8]}")
    return {"src": src, "counts": c, "sealed": src["sealed"]}


def inputs() -> dict:
    out = {k: [str(r), CP.SHA[k]] for k, r in CP.REL.items()}
    return {**out, "sealed": [str(DB), CP.C4.SEALED_FILE_SHA, CP.C4.SEALED_CONTENT_SHA]}


def count(base: Path, db: Path = DB) -> dict:
    p = prepare(base, db)
    out = {"status": "OK", **p["counts"], "sealed": p["sealed"]}
    return {**out, "independent": "MATCH", "inputs": inputs()}


# ── 결과 첫 장 · 보고서(공식 실행의 서식 · 검산은 verify.first_page · report_md 로 따로 그림) ──
SIGN = {1: "양수", 0: "0", -1: "음수"}
VERB = {1: "더 남겼다", 0: "같았다", -1: "덜 남겼다"}


def _round(x: Fraction, places: int) -> int:
    """반올림(0.5 는 0 에서 먼 쪽) → 부호 있는 정수(10^places 배)."""
    n = int((2 * abs(x) * 10**places + 1) // 2)
    return -n if x < 0 else n


def fix(x: Any, places: int = 2, plus: bool = False) -> str:
    n = _round(Fraction(x), places)
    sign = "-" if n < 0 else ("+" if plus and n > 0 else "")
    ip, fp = divmod(abs(n), 10**places)
    return f"{sign}{ip:,}.{fp:0{places}d}"


def pct(x: Any) -> str:
    return fix(Fraction(x) * 100) + "%"


def pp(x: Any) -> str:
    return fix(Fraction(x) * 100, plus=True) + "%p"


def won(x: Any, plus: bool = False) -> str:
    return fix(Fraction(x), plus=plus) + "원"


def _shown(x: Any) -> int:
    """표시된 % 값(소수 둘째 자리)의 정수 표현."""
    return _round(Fraction(x) * 100, 2)


def _ppn(n: int) -> str:
    return fix(Fraction(n, 100), plus=True) + "%p"


def _lead(res: dict) -> list[str]:
    ld, dl, n = res["lead"], res["daily"]["clean"], res["weeks"]
    out = []
    if ld["note"]:
        out.append(
            f"순서 미확인이 없던 {dl['weeks']}주만 보면 평균 B − A 가 {won(dl['won'], True)}"
            f"(반올림 전 {SIGN[dl['sign']]})로, {n}주 전체(반올림 전 {SIGN[ld['sign']]})와 방향이 다르다."
        )
    amount = won(abs(Fraction(ld["won"])))
    out.append(
        f"박스권 {n}주에서 반등 때 팔고 다시 산 분할 사팔(B)은 같은 분할 매수 뒤 보유(A)보다 "
        f"1,000만 원당 평균 {amount} {VERB[ld['sign']]}"
        f"(B − A = {won(ld['won'], True)} · 순수익률 {pp(ld['ret'])} · 반올림 전 {SIGN[ld['sign']]})."
    )
    out.append(
        "이 표본에서 매도 · 재매수의 추가 수익이 관측됐다."
        if ld["sign"] == 1
        else "매도 · 재매수가 평균 수익을 더했다는 근거는 이 표본에서 관측되지 않았다."
    )
    out.append(
        f"매도가 있었던 주는 {ld['sold_weeks']}주이고, 그중 B 가 A 보다 앞선 주는 {ld['sold_ahead']}주였다. "
        f"매도 뒤 같은 차수를 다시 산 주는 {ld['rebuy_weeks']}주였다."
    )
    ties = res["table"]["b"]["ties"]
    out.append(
        f"매도가 없던 {n - ld['sold_weeks']}주는 두 계좌의 일별 장부가 같았다"
        f"(동률 {ties['no_sell']}주 · 매도한 주 안의 동률 {ties['sold']}주)."
    )
    return out


HEAD = (
    "계좌",
    "평균 순수익률",
    "평균 최대낙폭",
    "평균 매매 횟수",
    "A 대비 앞섬 · 동률 · 뒤짐",
)
NAMES = {"a": "A · 분할 매수 후 보유", "b": "B · 분할 사팔(POC8-04 그대로)"}


def _table(t: dict) -> list[list[str]]:
    out = []
    for s in ("a", "b"):
        x, y, z, ti = *t["b"]["vs_a"], t["b"]["ties"]
        tie = f"{y}(매도 없는 주 {ti['no_sell']} · 매도한 주 {ti['sold']})"
        vs = "기준" if s == "a" else f"{x} · {tie} · {z}"
        out.append(
            [NAMES[s], pct(t[s]["ret"]), pct(t[s]["mdd"]), fix(t[s]["trades"]), vs]
        )
    return out


def _sales(res: dict) -> list[str]:
    s, ld = res["sales"], res["lead"]
    r, nr = s["rebuy"], s["no_rebuy"]
    return [
        f"다시 산 매도 {r['n']}건: 매도 수입 − 같은 차수 재매수 지출의 합 {won(r['sum'], True)}"
        f" · {res['weeks']}주 평균 기여 {won(r['per30'], True)}",
        f"다시 사지 않은 매도 {nr['n']}건: 매도 수입 − 같은 수량 10일째 순평가액의 합 {won(nr['sum'], True)}"
        f" · {res['weeks']}주 평균 기여 {won(nr['per30'], True)}",
        f"두 기여의 합은 반올림 전 정확히 평균 B − A {won(ld['won'], True)}다. 매도한 {ld['sold_weeks']}주 중 "
        f"재매수까지 한 주는 {ld['rebuy_weeks']}주다.",
    ]


def _drawdown(res: dict) -> list[str]:
    d = res["drawdown"]
    out = [
        f"평균 최대낙폭은 바로 보유 {pct(d['hold'])}, A {pct(d['a'])}, B {pct(d['b'])}였다.",
        f"분할 매수로 바꾼 차이(A − 바로 보유) {pp(d['a_h'])}, 여기에 매도 · 재매수를 더한 차이"
        f"(B − A) {pp(d['b_a'])}다(양수 = 낙폭이 얕아짐).",
        f"두 차이의 합은 반올림 전 정확히 B − 바로 보유({pp(d['b_h'])})다.",
    ]
    parts = _shown(d["a_h"]) + _shown(d["b_a"])
    gaps = {_shown(d["b_h"]), _shown(d["b"]) - _shown(d["hold"])}
    if gaps != {parts}:
        out.append(
            f"표시값으로는 {pp(d['a_h'])} + {pp(d['b_a'])} = {_ppn(parts)}이고, 표시된 B · 바로 보유 "
            f"평균 낙폭의 차이는 {_ppn(_shown(d['b']) - _shown(d['hold']))}다. 어긋남은 반올림 때문이다."
        )
    out.append(
        "두 차이 모두 주식에 넣은 금액과 보유 기간의 변화를 포함한다. A 는 매수선까지 내려오지 않은 차수를 "
        "현금으로 남기고, B 는 매도한 만큼 현금이 늘어 낙폭이 얕아질 수 있다."
    )
    return out


def _daily(res: dict) -> list[str]:
    out = []
    for key, name in (("clean", "없던"), ("unknown", "있던")):
        x = res["daily"][key]
        avg = (
            "해당 주 없음"
            if x["won"] is None
            else f"{won(x['won'], True)}(반올림 전 {SIGN[x['sign']]})"
        )
        out.append(
            f"POC8-04 순서 미확인이 {name} {x['weeks']}주: 매도한 주 {x['sold']}주 · 평균 B − A {avg}"
        )
    out.append(
        "미확인이 없던 주도 분봉으로 체결 순서를 확인한 자료가 아니다. "
        "미확인이 있던 주에 차이가 몰려도 순서 미확인이 그 차이를 만들었다고 단정하지 않는다."
    )
    m = res["marked"]
    out.append(
        "매도 근거표에 순서 미확인 표시가 붙은 판단일: "
        + (" · ".join(m) if m else "없음")
    )
    return out


def _case(x: Optional[dict], title: str) -> str:
    if x is None:
        return f"{title}: 없음"
    r, nr = x["rebuy"], x["no_rebuy"]
    return (
        f"{title} {x['j']}: B − A {won(x['won'], True)}({pp(x['ret'])}) · 다시 산 매도 {r[0]}건 "
        f"{won(r[1], True)} · 다시 사지 않은 매도 {nr[0]}건 {won(nr[1], True)} · "
        f"B 실현 손익 {won(x['b_realized'], True)} · 순서 미확인 표시가 붙은 매도 {x['marked']}건"
    )


def _limits(res: dict) -> list[str]:
    ov = res["overlap"]
    return [
        "매도한 주는 결과를 보고 나눈 사후 집단이다.",
        f"평가 기간이 겹친 {len(ov['pairs'])}쌍 {ov['weeks']}주가 있어 "
        f"{res['weeks']}주가 독립 {res['weeks']}회 검증은 아니다.",
        f"평가 기간에 분배락이 든 {res['held']}주는 POC8-04 와 같이 빠져 있다(사후 조건).",
        "일봉으로 장중 체결 순서를 가정했다. 같은 날 매수 · 매도 순서가 다르면 B 결과가 달라질 수 있다.",
        "판단일마다 새 계좌로 본 회고 설명이다. 연속 계좌 · 설정 재탐색 · 운영 전략 변경이 아니다.",
    ]


def first_page(res: dict) -> dict:
    out = {"lead": _lead(res), "table": _table(res["table"]), "sales": _sales(res)}
    out.update(drawdown=_drawdown(res), daily_limit=_daily(res))
    out["cases"] = [
        _case(res["cases"]["best"], "B 가 가장 앞선 주"),
        _case(res["cases"]["worst"], "B 가 가장 뒤진 주"),
    ]
    return {**out, "limits": _limits(res)}


def _md(head: Sequence[str], rows: Sequence[Sequence[Any]]) -> list[str]:
    out = ["| " + " | ".join(head) + " |"]
    out.append("| " + " | ".join("---" for _ in head) + " |")
    return out + ["| " + " | ".join(str(x) for x in r) + " |" for r in rows]


PARTS = (("매도별 대조(줄 1)", "sales"), ("낙폭 나눔(줄 2)", "drawdown"))
PARTS += (("일봉 순서 한계(줄 3)", "daily_limit"), ("이익 · 불이익 사례", "cases"))
PARTS += (("해석 한계", "limits"),)
GK = {"none": "미매수", "buy_only": "매수만", "sold": "매도 있음"}
WH = (
    "판단일",
    "2024",
    "A 순수익률",
    "B 순수익률",
    "B − A",
    "A 낙폭",
    "B 낙폭",
    "보유 낙폭",
)
WH += ("B 집단", "다시 산 매도", "다시 사지 않은 매도", "미확인 표시 매도")
SH = (
    "판단일",
    "차수",
    "보유 시작",
    "매도일",
    "매도가",
    "수량",
    "짝",
    "짝 날",
    "짝 가격",
    "차이",
    "순서 미확인 표시",
)
KIND = {"rebuy": "재매수", "no_rebuy": "10일째 평가"}
RULES = [
    "- 1,000만 원 · 편도 0.2% · 판단일 원종가 · 2% · 10단계 · 차수당 100만 원 · 이자 0 · 판단일마다 새 계좌.",
    "- A = 차수마다 첫 매수 한 번(시가 < 매수선 → 시가 · 저가 < 매수선 → 매수선 · 같은 값 = 대기) · 팔지 않음.",
    "- B = POC8-04 공식 사팔 장부 그대로(다시 계산하지 않음 · 검산에서 원가격으로 다시 재생해 칸마다 대조).",
    "- 매도 한 건 ↔ 같은 차수 바로 다음 매수, 없으면 같은 수량 10일째 종가 × 0.998 · 같은 날은 기록 순서.",
    "- 낙폭 = [원금, 1 ~ 9일째 현금 + 보유 × 종가, 10일째 순종료액]의 앞선 최고 대비 가장 깊은 비율.",
    "- 금액 · 비율은 정확값으로 계산하고 이 보고서 표시에서만 반올림했다. 일별 장부는 weeks.json.",
]


def _week_row(r: dict) -> list:
    x = [r["j"], "이전" if r["period"] == "pre2024" else "부터"]
    x += [pct(r["a"]["ret"]), pct(r["b"]["ret"]), won(r["diff"]["won"], True)]
    x += [
        pct(r["a"]["mdd"]),
        pct(r["b"]["mdd"]),
        pct(r["hold"]["mdd"]),
        GK[r["b"]["group"]],
    ]
    n = {k: sum(s["kind"] == k for s in r["sales"]) for k in KIND}
    return x + [n["rebuy"], n["no_rebuy"], sum(bool(s["marks"]) for s in r["sales"])]


def _sale_row(j: str, s: dict) -> list:
    mk = " · ".join(f"{d} {t}" for d, t in s["marks"]) or "—"
    x = [
        j,
        s["k"],
        s["opened"],
        s["sell_day"],
        f"{s['sell_px']:,}",
        s["qty"],
        KIND[s["kind"]],
    ]
    return x + [s["to_day"], f"{s['to_px']:,}", won(s["diff"], True), mk]


def report_md(res: dict, rows: Sequence[dict], fp: dict) -> str:
    L = [
        "# POC8-05 분할 매수한 뒤, 반등할 때 팔고 다시 사는 편이 나았나 · 일봉 비교 보고",
        "",
    ]
    L += ["## 1. 결과 첫 장", ""] + [f"- {x}" for x in fp["lead"]] + [""]
    L += _md(HEAD, fp["table"]) + [""]
    for title, key in PARTS:
        L += [f"### {title}", ""] + [f"- {x}" for x in fp[key]] + [""]
    L += ["## 2. 주별 근거(B − A = 같은 판단일 종료액 차이)", ""]
    L += _md(WH, [_week_row(r) for r in rows]) + [""]
    sales = [_sale_row(r["j"], s) for r in rows for s in r["sales"]]
    L += ["## 3. 매도별 대조", ""] + _md(SH, sales or [["—"] * len(SH)]) + [""]
    free = [[r["j"], *u] for r in rows for u in r["unlinked"]]
    L += ["## 4. 매도에 연결되지 않은 순서 미확인 표시", ""]
    L += _md(("판단일", "날짜", "차수", "표시"), free or [["—"] * 4])
    return "\n".join(L + ["", "## 5. 계산 규칙", ""] + RULES + [""])


# ── 공식 1회 · 독립 검산 ──────────────────────────────────────────────────────────
def _dirs(root: Path) -> list[Path]:
    return sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []


def _attempt(root: Path, rid: str, stage: str, err: BaseException) -> None:
    line = {"at": store.iso(store.utc_now()), "run": rid, "stage": stage}
    line["error"] = VF.short(f"{type(err).__name__}: {err}", 300)
    line["present"] = sorted(p.name for p in (root / rid).iterdir())
    with open(root / ATT, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(line, ensure_ascii=False) + "\n")


def run(root: Path, base: Path, db: Path = DB, now=store.utc_now) -> dict:
    if VF.ANCHOR:  # 고정된 기록이 먼저 — 입력 · 폴더 · 잠금 파일 전에 거절
        raise CheckRequired(f"공식 실행 고정값이 이미 등록됨(1회 한정): {VF.ANCHOR}")
    _no_traces(root)  # 잠금 전 = 읽기만(흔적이 있으면 폴더 · 잠금 파일도 만들지 않음)
    root.mkdir(parents=True, exist_ok=True)
    with store.file_lock(root / LOCK) as got:  # 검사 · 폴더 · 쓰기를 한 잠금 안에
        if not got:
            raise CheckRequired("다른 실행이 진행 중 — 입력을 읽지 않고 멈춤")
        _no_traces(root)  # 잠금 안에서 다시(잠금 전 검사와 잠금 사이에 끝난 실행)
        return _run_locked(root, base, db, now)


def _no_traces(root: Path) -> None:
    old = [p.name for p in _dirs(root)] + [ATT] * (root / ATT).exists()
    if old:
        raise CheckRequired(f"공식 실행 흔적이 이미 있음(1회 한정): {old}")


def _run_locked(root: Path, base: Path, db: Path, now) -> dict:
    p = prepare(base, db)
    rid = store.new_run_id(now())
    d = root / rid
    d.mkdir()
    cfg = {"schema": "poc8_05_config_v1", "run": rid, "created_at": store.iso(now())}
    cfg.update(rules=CP.rules(), inputs=inputs(), sealed=p["sealed"])
    cfg["code"] = {x: store.sha256_file(REPO / x) for x in CODE}
    cfg["counts"] = p["counts"]
    files = {"config.json": _put(d / "config.json", _dump(cfg))}
    stage = "compute"
    try:
        rows, res = CP.compute(p["src"])
        fp = first_page(res)
        stage = "write"
        doc = {"schema": "poc8_05_weeks_v1", "run": rid, "rows": rows}
        files["weeks.json"] = _put(d / "weeks.json", _dump(doc))
        body = {"schema": "poc8_05_result_v1", "run": rid, **res, "first_page": fp}
        files["result.json"] = _put(d / "result.json", _dump(body))
        text = report_md(res, rows, fp).encode("utf-8")
        files["report.md"] = _put(d / "report.md", text)
        meta = {"schema": "poc8_05_run_v1", "id": rid, "status": "OK", "files": files}
        sha = _put(d / "run.json", _dump(meta))
    except BaseException as e:
        _attempt(root, rid, stage, e)
        raise
    return {"status": "OK", "run": rid, "run_json_sha256": sha, "lead": fp["lead"]}


def _the_run(root: Path) -> tuple[Path, dict[str, bytes]]:
    """실행 폴더 하나 · run.json · 산출물 4개를 각각 한 번 읽은 바이트로 확인해 돌려준다.

    정상 실행은 실패 시도 기록을 남기지 않고(성공해야 고정값 등록) 폴더 · 파일을 직접 만든다(연결 아님)
    → 실패 시도 기록이 옆에 있거나 기록 폴더 · 실행 폴더 · 파일 중 한 칸이라도 연결이면 확인 필요(_plain).
    """
    dirs = _dirs(root)
    if len(dirs) != 1:
        raise CheckRequired(f"공식 실행 폴더가 하나가 아님: {[p.name for p in dirs]}")
    d = dirs[0]
    if (root / ATT).exists(follow_symlinks=False):
        raise CheckRequired(f"실패 시도 기록이 완료 실행 옆에 있음: {ATT}")
    if not all(_plain(d / n, Path(root).parent) for n in ("run.json", *OUT)):
        raise CheckRequired(
            f"공식 실행 파일 없음 또는 보통 파일 아님(경로 연결 포함): {d.name}"
        )
    raw = (d / "run.json").read_bytes()
    meta = VF.strict(raw)
    files = meta.get("files") if isinstance(meta, dict) else None
    want = {"schema": "poc8_05_run_v1", "id": d.name, "status": "OK", "files": files}
    bad = VF.diff_tree(meta, want, "run")
    if bad or not isinstance(files, dict) or set(files) != set(OUT):
        raise CheckRequired(f"공식 실행 기록 이상(run.json): {bad or '파일 목록'}")
    got = {"run.json": raw}
    for n in OUT:
        if not isinstance(files[n], str):
            raise CheckRequired(f"공식 실행 기록 해시 형식: {n}")
        got[n] = VF.pinned(d / n, files[n])
    return d, got


def _plain(p: Path, top: Path) -> bool:
    """p = 보통 파일 · top(연구 폴더) 아래 p 까지 모든 칸이 연결(심볼릭 링크) 아님(r3 F5).

    기록 폴더 · 실행 폴더 · 보관 폴더 · 보관 하위 폴더 · 파일은 run 과 보관 절차가 연구 폴더 안에
    직접 만든다 → 한 칸이라도 연결이면 받지 않는다. 연구 폴더와 그 위는 저장소 위치(환경)라 보지 않는다.
    """
    rel = p.relative_to(top).parts
    links = (top.joinpath(*rel[:i]).is_symlink() for i in range(1, len(rel) + 1))
    return p.is_file() and not any(links)


def _archived(root: Path, rid: str) -> dict:
    """실행 코드 보관본(실행 직후 · PLAN §4)을 읽는 곳 한 곳 — 정상 보관본만 받는다(r2 F4).

    SHA256SUMS = 보통 파일 · UTF-8 · 줄마다 '소문자 해시 64자 + 공백 둘 + 경로' · LF 로 끝남 ·
    같은 경로 두 번 금지(뒤 줄이 앞 줄을 덮어쓰지 않게) · 경로 집합 = CODE. 보관 파일 = 보통 파일 ·
    바이트 해시 = 그 줄 값. 보관 폴더부터 파일까지 연결 없음(_plain). 하나라도 어긋나면 확인 필요.
    """
    top = Path(root).parent
    d = top / KEEP / rid
    if not _plain(d / "SHA256SUMS", top):
        raise CheckRequired(f"실행 코드 보관본 없음 또는 경로에 연결: {d}")
    try:
        lines = (d / "SHA256SUMS").read_bytes().decode("utf-8").split("\n")
    except UnicodeDecodeError:
        lines = ["?"]
    rows = [SUM_LINE.fullmatch(x) for x in lines[:-1]]
    sums = {m.group(2): m.group(1) for m in rows if m}
    # 꼴이 안 맞는 줄은 sums 에 안 들어가고 같은 경로 두 줄은 하나가 됨 → 수가 다르면 꼴 이상 · 중복
    if lines[-1] or len(sums) != len(rows) or set(sums) != set(CODE):
        raise CheckRequired(
            f"실행 코드 보관본 SHA256SUMS 줄 꼴 · 중복 · 목록 이상: {d}"
        )
    got = {x: store.sha256_file(d / x) for x in CODE if _plain(d / x, top)}
    if got != sums:
        raise CheckRequired(f"실행 코드 보관본 파일이 SHA256SUMS 와 다름: {d}")
    return got


def _config_problems(
    cfg: Any, rid: str, root: Path, mine: dict, cal: list
) -> list[str]:
    """설정 전체 — 칸마다 기대값을 검산 쪽에서 만든다(기록 값을 기대값으로 쓰지 않음 · 결과서 §6-1).

    created_at 만 기록 값이다. run 이 store.iso 로 쓴 꼴 그대로인지(다시 써 본 글 = 기록 글) · '실행 ID
    시각(초) ≤ created_at ≤ 검산 시각'인지 본다. run 은 ID 시각을 먼저 · created_at 을 나중에 재므로 두
    측정 간격에 상한을 두지 않는다(r2 F3 · 시계가 거꾸로 가거나 검산 기계 시계가 늦으면 거짓 거절 쪽).
    기대값 JSON 꼴은 검산 쪽 VF.norm(실행 쪽 _dump 아님).
    """
    if not isinstance(cfg, dict) or set(cfg) != KEYS:
        return ["config 칸 다름"]
    bad: list[str] = []
    try:
        at = store.parse_iso(cfg["created_at"])
        start = datetime.strptime(rid[:16], "%Y%m%dT%H%M%SZ").replace(
            tzinfo=timezone.utc
        )
        if store.iso(at) != cfg["created_at"]:  # store.iso 로 쓴 글만(다른 숫자 글자 X)
            raise ValueError("created_at 표준 꼴 아님")
        if not start <= at <= store.utc_now():
            bad.append(
                "config.created_at 이 실행 ID 시각보다 앞이거나 검산 시각보다 뒤"
            )
    except ValueError:
        bad.append("config.created_at 형식")
    want = {"schema": "poc8_05_config_v1", "run": rid, "created_at": cfg["created_at"]}
    want.update(
        rules=VF.norm(VF.rules()), inputs=VF.inputs(), sealed=VF.sealed_info(cal)
    )
    want.update(code=_archived(root, rid), counts=VF.norm(mine))
    return bad + VF.diff_tree(cfg, want, "config")


def _compare(root: Path, base: Path, db: Path, rec: dict) -> None:
    """대조 본체 — 끝까지 가야만 rec 상태를 MATCH · MISMATCH 로 정한다(중간 실패 = 예외)."""
    d, got = _the_run(root)
    rec["run"] = d.name
    rec["files"] = {n: store.sha256_bytes(b) for n, b in got.items()}
    pin = {"run": d.name, "run_json_sha256": rec["files"]["run.json"]}
    if VF.ANCHOR != pin:
        raise CheckRequired(f"결과 열람 고정값 미등록 또는 다름: {VF.ANCHOR}")
    docs = {n: VF.strict(got[n]) for n in OUT if n.endswith(".json")}
    src = VF.load(base, db)
    rows, mine, vc = VF.recompute(src)
    rec["weeks"] = len(rows)
    # 첫 장 · report.md 는 검산 쪽 서식으로 다시 그림(실행 쪽 first_page · report_md 를 부르지 않음)
    fp = VF.first_page(mine)
    want = {"schema": "poc8_05_weeks_v1", "run": d.name, "rows": rows}
    bad = VF.diff_tree(docs["weeks.json"], VF.norm(want), "weeks")
    want = {"schema": "poc8_05_result_v1", "run": d.name, **mine, "first_page": fp}
    bad += VF.diff_tree(docs["result.json"], VF.norm(want), "result")
    if got["report.md"] != VF.report_md(mine, rows, fp).encode("utf-8"):
        bad.append("report.md 가 검산 쪽에서 다시 그린 글과 다름")
    bad += _config_problems(docs["config.json"], d.name, root, vc, src["cal"])
    rec["problems"] = bad
    rec["status"] = "MISMATCH" if bad else "MATCH"


def verify(root: Path, base: Path, db: Path = DB) -> dict:
    """검산 1회 = 기록 1개(실행 폴더 밖 · 새 이름) — 결과가 어느 쪽이든 남긴다(기록 폴더가 없거나 연결이면 0개)."""
    # '.' · '..' 글자만 정리(연결은 풀지 않음) → 연구 폴더 = 기록 폴더의 부모를 바로 잡음
    root = Path(os.path.abspath(root))
    vid = store.new_run_id(store.utc_now())
    rec: dict[str, Any] = {"schema": "poc8_05_verify_v1", "id": vid}
    rec.update(status="CHECK_REQUIRED", run=None, weeks=None, files={})
    rec.update(problems=[], error=None)
    try:  # 대조 전 · 중 어떤 실패든 기록을 남기고 확인 필요
        _compare(Path(root), base, db, rec)
    except Exception as e:  # noqa: BLE001
        err = VF.short(f"{type(e).__name__}: {e}", 300)
        rec.update(status="CHECK_REQUIRED", problems=[], error=err)
    rec["at"] = store.iso(store.utc_now())
    where = "기록 없음(기록 폴더 없음 또는 연결)"  # 읽기와 같은 규칙: 연결 너머엔 안 씀
    if Path(root).is_dir() and not Path(root).is_symlink():
        _put(Path(root) / f"verify_{vid}.json", _dump(rec))
        where = f"기록 verify_{vid}.json"
    if rec["status"] == "MISMATCH":
        bad = rec["problems"]
        raise CheckRequired(f"독립 검산 불일치 {len(bad)}곳: {bad[:5]} · {where}")
    if rec["status"] != "MATCH":
        raise CheckRequired(f"독립 검산 확인 필요: {rec['error']} · {where}")
    return rec


def main(argv: Optional[list] = None, root=ROOT, base=REPO, db=DB) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=("count", "run", "verify"))
    a = ap.parse_args(argv)
    try:
        if a.cmd == "count":
            out = count(base, db)
            text = f"손익 전 대조 MATCH · {out['weeks']}주 · 첫 매수 {out['first_buys']}개 차수"
        elif a.cmd == "run":
            out = run(Path(base) / root, base, db)
            text = f"공식 실행 {out['run']} · run.json {out['run_json_sha256']}"
        else:
            out = verify(Path(base) / root, base, db)
            text = f"독립 검산 {out['status']} · {out['run']} · {out['weeks']}주"
        print(text)
        print("RESULT " + json.dumps(out, ensure_ascii=False, default=str))
        return 0
    except (CheckRequired, VF.VerifyStop, FV.VerifyStop) as e:
        why = str(e)
    except Exception as e:  # noqa: BLE001 — 어떤 실패든 RESULT 줄 + 종료 코드 2
        traceback.print_exc()
        why = f"{type(e).__name__}: {e}"
    out = {"status": "CHECK_REQUIRED", "error": VF.short(why, 600)}
    print("RESULT " + json.dumps(out, ensure_ascii=False))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
