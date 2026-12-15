"""POC8-04 박스권 사팔 · 일봉 비교 — 연구 CLI(PLAN V1 §5 · §9 · 설계자 PLAN 판정 2026-12-15).

```text
count   손익 전 대조(입력 해시 · 37 → 30 · 보류 7주 · ③/④ 칸 · 축 · 가격 칸 · 호가 밖 칸 · 추세 · AC1 · AC2)
run     공식 1회 — 고정값(verify.ANCHOR) · 실행 흔적(폴더 · attempts.jsonl)이 있으면 입력 전에 멈춤
        → 잠금 안 같은 대조 → 설정 먼저 → 장부 · 집계 · 첫 장 · 보고서 · 해시(실패 = 폴더 밖 기록)
verify  고정값 · 산출물 바이트 → 독립 다시 계산과 모든 칸 · 보고서 바이트 · 설정 대조 · 기록 1개(폴더 밖)
```
마지막 줄 = `RESULT {json}` · 종료 코드 0 = 됨 · 2 = 확인 필요
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import traceback
from fractions import Fraction
from pathlib import Path
from typing import Any, Optional, Sequence

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from app.box_grid import compare as CP  # noqa: E402
from app.box_grid import verify as VF  # noqa: E402
from app.drawdown_reentry.data import cents  # noqa: E402
from app.grid_paper.plan import make_plan  # noqa: E402
from app.ml_evidence import store  # noqa: E402
from app.regime_compare import fx_verify as FV  # noqa: E402
from app.regime_compare.regimes import pattern, trend  # noqa: E402

CheckRequired = CP.CheckRequired
ROOT = Path("state/ml/research/poc8_04")
DB = Path("state/ml/research/krx_etf_universe.sqlite")
LOCK = ".run.lock"  # 기록 폴더 잠금 파일(폴더 아님 · 실행 폴더 세기에 안 들어감)
ATT = "attempts.jsonl"  # 실패 시도 기록(실행 폴더 밖 · 폴더를 지워도 남는 흔적)
OUT = ("config.json", "weeks.json", "result.json", "report.md")
CODE = ("app/box_grid/__init__.py", "app/box_grid/compare.py")
CODE += ("app/box_grid/verify.py", "scripts/run_box_grid.py")
CODE += ("app/grid_paper/plan.py", "app/grid_paper/replay.py")
CODE += ("app/regime_compare/regimes.py", "app/regime_compare/protocol.py")
CODE += ("app/regime_compare/fx_verify.py", "app/drawdown_reentry/data.py")
CODE += ("app/grid_data/verify.py", "app/krx_sealed_reader.py")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
PRE = ["2021-02-05", "2021-03-26", "2021-05-21", "2021-06-04", "2021-07-09"]
PRE += ["2021-09-03", "2021-09-17", "2021-11-26", "2022-01-07", "2022-02-25"]
PRE += ["2022-08-26", "2022-12-02", "2023-02-17", "2023-05-04", "2023-06-23"]
PRE += ["2023-09-01"]
POST = ["2024-04-12", "2024-05-03", "2024-10-04", "2024-12-27", "2025-01-03"]
POST += ["2025-03-07", "2025-03-21", "2025-04-04", "2025-08-22", "2025-08-29"]
POST += ["2025-09-05", "2026-01-02", "2026-03-20", "2026-06-19"]
HELD = [("2021-07-16", "2021-07-29"), ("2022-04-15", "2022-04-28")]
HELD += [("2022-07-22", "2022-07-28"), ("2023-07-14", "2023-07-28")]
HELD += [("2023-07-21", "2023-07-28"), ("2024-10-18", "2024-10-30")]
HELD += [("2024-10-25", "2024-10-30")]
WANT = {"weeks": 30, "j": PRE + POST}
WANT["held"] = [{"j": j, "ex": [x]} for j, x in HELD]
WANT["periods"] = {"pre2024": 16, "post2024": 14}
WANT["stages"] = {"s2": 37, "s3": 30, "s4": 0}
WANT["cells"] = {"uses": 1230, "days": 283, "unique": 1155}
WANT["j_in"] = ["2021-06-04", "2021-09-17", "2025-01-03", "2025-03-21"]
WANT["j_in"] += ["2025-04-04", "2025-08-29", "2025-09-05"]
WANT["off_tick"] = [["2025-03-19", "high", 35647], ["2025-09-02", "high", 42987]]
WANT["q1_windows"] = [["2025-03-07", 8], ["2025-08-22", 7], ["2025-08-29", 2]]
WANT["pairs"] = [["2024-12-27", "2025-01-03", 7], ["2025-08-22", "2025-08-29", 5]]
WANT["pairs"] += [["2025-08-29", "2025-09-05", 5]]
WANT.update(axis_plan03=30, axis_kospi=30, j_status=["없음 확인"], j_close=30)
WANT.update(pattern=30, daily_bad=[])
# AC2 · POC7-17 결과서 §8-2 예시(시험 고정값 tests/_poc7_17_support.ROWS 와 같은 값) · 30주 밖
AC2 = {"line": 5, "head": [5, "ka11081", "dr-raw", "20261204", "0"]}
AC2.update(base_dt="20261203", base=86900)
AC2.update(bar=["2026-12-04", 88755, 89940, 82170, 82330])
AC2.update(levels=2, budget=2_000_000, unknown=2, pnl="-50451.280")
FIELDS = ("open", "high", "low", "close")
NO_MASK = {"case": 0, "regime": 0, "trend1": 0, "trend2": 0}


def _dump(obj: Any) -> bytes:
    text = json.dumps(obj, ensure_ascii=False, indent=1, allow_nan=False)
    return (text + "\n").encode("utf-8")


def _norm(obj: Any) -> Any:
    return json.loads(_dump(obj))


def _put(path: Path, data: bytes) -> str:
    with open(path, "xb") as fh:  # 덮어쓰기 없음
        fh.write(data)
    return store.sha256_bytes(data)


def _tick(v: int) -> int:
    return 1 if v < 2000 else 5


# ── 손익 전 대조(count · run 공통) ─────────────────────────────────────────────────
def week_dict(w: CP.Week) -> dict:
    out = {"j": w.j, "period": w.period, "base": w.base}
    out.update(days=[list(b) for b in w.days], trend=list(w.trend))
    out.update(kospi=w.kospi, overlap=[list(x) for x in w.overlap])
    return out


def _daily_bad(daily: dict, weeks: list[dict]) -> list[str]:
    bad = []
    for d, p in sorted({b[0]: list(b[1:]) for w in weeks for b in w["days"]}.items()):
        x = daily.get(d) or {}
        same = x.get("krx") == p and (x.get("kiwoom") or [])[:4] == p
        if x.get("status") != "일치" or not same:
            bad.append(d)
    for w in weeks:
        x = daily.get(w["j"]) or {}
        if x.get("status") != "일치" or (x.get("krx") or [0] * 4)[3] != w["base"]:
            bad.append(w["j"])
    return sorted(bad)


def counts(src: dict, weeks: list[dict], held: list[dict]) -> dict:
    """분모 · 축 · 칸 세기 — 계산 쪽 · 검산 쪽 주 목록에 똑같이 쓴다(손익 없음)."""
    js = [w["j"] for w in weeks]
    ev = [b[0] for w in weeks for b in w["days"]]
    cell, ax = {}, 0
    for w in weeks:
        cell[(w["j"], 3)] = w["base"]  # 다른 창 평가일과 같은 날이면 한 칸
        for b in w["days"]:
            cell.update({(b[0], i): v for i, v in enumerate(b[1:])})
    box = [r for r in src["stages"]["rows"] if r["regime"] == "box"]
    pat = {r["j"]: r["pattern"] for r in src["rows"]["rows"]}
    p03 = {x["j"]: x["days"] for x in src["plan03"]["weeks"]}
    kd = [r[0] for r in src["kospi"]["rows"]]
    kp = {d: i for i, d in enumerate(kd)}
    for w in weeks:  # 코스피 축 = 판단일 다음 10거래일이 봉인 축과 같음
        dd, i = [b[0] for b in w["days"]], kp.get(w["days"][0][0], 0)
        seg = kd[i - 1 : i + len(dd)]  # noqa: E203
        ax += i > 0 and seg == [w["j"], *dd]
    off = [[d, FIELDS[i], v] for (d, i), v in cell.items() if v % _tick(v)]
    q1 = []
    for w in weeks:
        q1 += [[w["j"], n + 1] for n, b in enumerate(w["days"]) if b[2] % _tick(b[2])]
    pairs = [[w["j"], o, n] for w in weeks for o, n in w["overlap"] if w["j"] < o]
    c = {"weeks": len(weeks), "j": js, "held": held}
    c["periods"] = {p: sum(w["period"] == p for w in weeks) for p in WANT["periods"]}
    c["stages"] = {k: sum(r.get(k) is True for r in box) for k in WANT["stages"]}
    c["cells"] = {"uses": len(js) + 4 * len(ev), "days": len(set(ev))}
    c["cells"]["unique"] = len(cell)
    c["j_in"] = sorted(set(js) & set(ev))
    c.update(off_tick=sorted(off), q1_windows=q1, pairs=sorted(pairs))
    c["axis_plan03"] = sum([b[0] for b in w["days"]] == p03.get(w["j"]) for w in weeks)
    c["axis_kospi"] = int(ax)
    c["j_status"] = sorted({src["dist"]["dates"][j]["status"] for j in js})
    c["j_close"] = sum(w["base"] >= 10_000 and w["base"] % 5 == 0 for w in weeks)
    c["pattern"] = sum(pattern(*w["trend"]) == pat.get(w["j"]) for w in weeks)
    c["daily_bad"] = _daily_bad(src["daily"], weeks)
    return c


def masks(src: dict, px: dict, weeks: Sequence[CP.Week]) -> list[str]:
    """AC1 — 판단일 뒤 069500 을 가린 단계표 · 판단일 / 5일째 뒤 코스피를 가린 추세 = 전체 쪽."""
    bad, rows = [], src["kospi"]["rows"]
    for w in weeks:
        cut = {d: v for d, v in px.items() if d <= w.j}
        args = (CP.STEP, CP.LEVELS, CP.PRINCIPAL)
        full = make_plan(w.base, *args).lines
        base = cut[w.j][3] if cut.get(w.j) else None
        if base is None or make_plan(base, *args).lines != full:
            bad.append(f"가림 단계표 다름 {w.j}")
        for (t, k0, sum0), s in zip(w.kospi.values(), w.trend):
            k = [cents(r[1]) for r in rows if r[0] <= t]
            if (trend(k, len(k) - 1), k[-1], sum(k[-60:])) != (s, k0, sum0):
                bad.append(f"가림 추세 다름 {w.j} · {t}")
    if src["report01"]["counts"]["masked"] != NO_MASK:
        bad.append("POC8-01 상황 · 추세 가림 대조가 0건이 아님")
    return bad


def ac2(src: dict) -> list[str]:
    """AC2 — POC8-03 공식 키움 원주가 원자료(12/3 종가 · 12/4 일봉) → 계산 · 검산 둘 다 재현."""
    x = src["raw03"][AC2["line"]]
    p = x.get("params") or {}
    head = [x.get("seq"), x.get("api_id"), x.get("chain"), p.get("base_dt")]
    if head + [p.get("upd_stkpc_tp")] != AC2["head"]:
        return ["AC2 원자료 줄이 PLAN 과 다름"]
    body = x["body"].encode("utf-8")
    if store.sha256_bytes(body) != x["body_sha256"]:
        return ["AC2 원자료 응답 해시 다름"]
    by = {r["dt"]: r for r in FV.strict_json(body)["result_list"]}
    r4 = by[AC2["bar"][0].replace("-", "")]
    keys = ("open_pric", "high_pric", "low_pric", "cur_prc")
    bar = [AC2["bar"][0]] + [abs(int(r4[k])) for k in keys]
    base = abs(int(by[AC2["base_dt"]]["cur_prc"]))
    if (base, bar) != (AC2["base"], AC2["bar"]):
        return ["AC2 12/3 종가 · 12/4 일봉이 POC7-17 시험 값과 다름"]
    bad = []
    for name, fn in (("계산", CP.grid), ("검산", VF.grid)):
        r = fn(base, [bar], CP.STEP, AC2["levels"], AC2["budget"])
        if (r["unknown"], r["pnl"]) != (AC2["unknown"], AC2["pnl"]):
            bad.append(f"AC2 {name} 재현 다름: 미확인 {r['unknown']} · 손익 {r['pnl']}")
    return bad


def prepare(base: Path, db: Path = DB) -> dict:
    """입력 확인 전부(손익 계산 전) — 하나라도 다르면 입력 확인 필요로 멈춘다."""
    src = CP.read_sources(base)
    cal, px, info = CP.read_sealed(Path(base) / db)
    weeks, held = CP.build(src, cal, px)
    ws = [week_dict(w) for w in weeks]
    c = counts(src, ws, held)
    bad = VF.diff_tree(_norm(c), _norm(WANT), "count")
    vw, vh = VF.rebuild(VF.load(base, db))
    bad += VF.diff_tree(_norm([ws, held]), _norm([vw, vh]), "독립 주 목록")
    bad += masks(src, px, weeks) + ac2(src)
    v3, r03 = src["verify03"], CP.R03.name[len("report_") :]  # noqa: E203
    if (v3.get("status"), v3.get("report")) != ("MATCH", r03):
        bad.append("POC8-03 독립 검산 기록이 MATCH 가 아님")
    if bad:
        raise CheckRequired(f"입력 확인 필요(손익 계산 전) {len(bad)}곳: {bad[:8]}")
    return {"weeks": weeks, "held": held, "counts": c, "sealed": info}


def inputs() -> dict:
    out = {k: [str(r), CP.SHA[k]] for k, r in CP.REL.items()}
    return {**out, "sealed": [str(DB), CP.SEALED_FILE_SHA, CP.SEALED_CONTENT_SHA]}


def count(base: Path, db: Path = DB) -> dict:
    p = prepare(base, db)
    out = {"status": "OK", "weeks": len(p["weeks"]), "counts": p["counts"]}
    out.update(sealed=p["sealed"], ac1="MATCH", ac2="MATCH", independent="MATCH")
    return {**out, "inputs": inputs()}


# ── 결과 첫 장 · 보고서(서식만 · 반올림은 여기서만 · 검산도 이 서식으로 독립 수치를 그림) ──
SIGN = {1: "양수", 0: "0", -1: "음수"}


def fix(x: Fraction, places: int = 2, plus: bool = False) -> str:
    """표시용 반올림(0.5 는 0 에서 먼 쪽) · 천 단위 쉼표."""
    q = 10**places
    n = int((2 * abs(x) * q + 1) // 2)
    sign = "-" if x < 0 and n else ("+" if plus and x > 0 and n else "")
    ip, fp = divmod(n, q)
    return f"{sign}{ip:,}.{fp:0{places}d}"


def pct(x: Any) -> str:
    return fix(Fraction(x) * 100) + "%"


def pp(x: Any) -> str:
    return fix(Fraction(x) * 100, plus=True) + "%p"


def won(x: Any, plus: bool = False) -> str:
    return fix(Fraction(x), plus=plus) + "원"


def _dtext(x: Optional[str]) -> str:
    return "해당 주 없음" if x is None else pp(x)


def _sub_note(res: dict) -> str:
    s, ld = res["sub"], res["lead"]
    if not s["weeks"]:
        return "순서 미확인이 없는 주는 해당 주 없음 — 미확인을 뺀 비교는 할 수 없다."
    a, b = SIGN[s["sign"]], SIGN[ld["sign"]]
    return (
        f"순서 미확인이 없는 {s['weeks']}주만 남기면 사팔 − 보유 평균 차이가 "
        f"{pp(s['diff'])}(반올림 전 {a})로 {res['weeks']}주 전체(반올림 전 {b})와"
        " 방향이 다르다."
    )


def _rows(t: dict) -> list[list[str]]:
    out = []
    for n in CP.CHOICES:
        vs = "기준" if n == "hold" else "{} · {} · {}".format(*t[n]["vs_hold"])
        out.append([CP.NAMES[n], pct(t[n]["ret"]), pct(t[n]["mdd"]), vs])
        out[-1].append(fix(Fraction(t[n]["trades"])))
    return out


GL = {"pre2024": "2024년 이전", "post2024": "2024년부터"}
GL.update(unknown="순서 미확인 있음", clean="순서 미확인 없음")


def _lead(res: dict, note: list[str]) -> list[str]:
    t, ld = res["table"], res["lead"]
    a, ti, b = t["grid"]["vs_hold"]
    g, h = pct(t["grid"]["mdd"]), pct(t["hold"]["mdd"])
    return note + [
        f"박스권 {res['weeks']}주 중 사팔이 바로 보유보다 앞선 주는 {a}주였다"
        f"(동률 {ti}주 · 뒤짐 {b}주).",
        f"사팔에서 보유를 뺀 평균 순수익 차이는 {pp(ld['diff'])}"
        f"(반올림 전 {SIGN[ld['sign']]}), 1,000만 원당 {won(ld['won'], True)}이었다.",
        f"평균 최대낙폭은 사팔 {g}, 보유 {h}였다.",
        f"순서 미확인이 있던 주는 {ld['unknown_weeks']}주였다.",
    ]


def _cash(res: dict) -> list[str]:
    cs = res["cash_side"]
    nb, bo, so = cs["none"], cs["buy_only"], cs["sold"]
    out = ["사팔이 한 번도 사지 않은 주는 해당 주 없음"]
    if nb["weeks"]:
        (ln, ls), (gn, gs) = nb["hold_loss"], nb["hold_gain"]
        out = [
            f"사팔이 한 번도 사지 않은 주 {nb['weeks']}주 — 그 주 바로 보유는 "
            f"손실 {ln}주(합 {won(ls)}) · 이익 {gn}주(합 {won(gs)}) · "
            f"0원 {nb['hold_zero']}주 · 평균 차이(사팔 − 보유) {pp(nb['diff'])}"
        ]
    out.append(f"매수만 한 주 {bo['weeks']}주 — 평균 차이 {_dtext(bo['diff'])}")
    so_d = _dtext(so["diff"])
    out.append(f"한 차수 이상 매도까지 마친 주 {so['weeks']}주 — 평균 차이 {so_d}")
    out.append(
        f"세 집단 합 {res['weeks']}주(설명용 구분 · 앞선 이유가 현금 대기인지 "
        "매매가 있던 주에도 차이가 났는지 보는 표)"
    )
    return out


def _real(rv: dict) -> list[str]:
    m = rv["min_cash"]
    return [
        f"실현 이익이 0보다 큰데 계좌 전체는 손실인 주 {rv['realized_plus_total_minus']}주",
        f"장 마감 기준 10단계를 모두 보유한 날이 있는 주 {rv['full_weeks']}주"
        "(매수 한도 도달)",
        f"장 마감 기준 최저 잔여 현금 {won(m[0])}({m[1]} 판단일 · {m[2]})",
        f"장 마감 현금 0원인 날이 있는 주 {rv['zero_weeks']}주(매수 한도 도달과 다른 칸)",
        "장중에 잠시 10단계를 모두 보유했는지는 일봉으로 단정하지 않는다.",
    ]


def _worst(w: dict) -> list[str]:
    return [
        f"판단일 {w['j']} · 사팔 − 보유 {pp(w['diff'])}",
        f"사팔 손익 {won(w['grid_pnl'], True)} · "
        f"바로 보유 손익 {won(w['hold_pnl'], True)}",
        f"사팔 실현 손익 {won(w['realized'], True)} · "
        f"남은 보유 순평가 손익 {won(w['remaining'], True)}",
        f"최대 보유 {w['max_held']}단계 · 순서 미확인 {w['unknown']}건",
    ]


def _limits(res: dict) -> list[str]:
    q, ov, ty = res["q1"], res["overlap"], res["q1"]["types"]
    return [
        "일봉으로 정한 체결 순서 가정이다. 실제 장중 체결을 보증하지 않는다.",
        "순서 미확인 거래를 미룬 결과는 수익률 하한이 아니다"
        "(미루면 뒤 보유 · 현금도 달라진다).",
        "선택마다 주식에 넣은 금액과 기간이 다르다. 차이를 반복 매매만의 효과로 보지 않는다.",
        f"평가 기간이 겹치는 주 {len(ov['pairs'])}쌍 · {ov['weeks']}주 — "
        "겹친 주 손익의 합은 한 계좌의 누적 수익이 아니다.",
        f"평가 중 분배락 {len(res['held'])}주 보류는 가격 기준을 맞추려는 사후 자료 조건이다.",
        f"호가 단위 밖 원고가 {len(q['cells'])}칸 · 쓰는 창 {len(q['windows'])}개 — "
        f"그날 직접 영향만 보면 모의 매도 체결이 달라진 경우 {ty['fill']['hits']}건 · "
        f"순서 미확인 표시만 달라진 경우 {ty['unknown_only']['hits']}건 · "
        f"영향받은 고유 주 {len(q['weeks'])}주(뒤 계좌를 다시 돌리지 않음 · "
        "손익 영향 추정 없음)",
        "낙폭 · 매매 횟수 정의가 POC8-01 표와 달라 그 표와 직접 비교하지 않는다.",
        f"박스권 {res['weeks']}주 일봉 모의의 회고 설명이다. 운영 전략 변경 · 채택이 아니다.",
    ]


def first_page(res: dict) -> dict:
    sub = res["sub"]
    note = [_sub_note(res)] if sub["note"] else []
    others = []
    for n, v in res["vs_others"].items():
        a, ti, b = v["tally"]
        others.append(
            f"사팔 − {CP.NAMES[n]}: 평균 {_dtext(v['diff'])} · "
            f"앞섬 {a} · 동률 {ti} · 뒤짐 {b}"
        )
    tail = "" if sub["table"] else " — 해당 주 없음"
    one = f"순서 미확인이 없는 주 {sub['weeks']}주만 네 선택 공통으로 다시 집계"
    lines = note + [one + tail]
    st = {"lines": lines, "rows": _rows(sub["table"]) if sub["table"] else None}
    gr = [[GL[k], v["weeks"], _dtext(v["diff"])] for k, v in res["groups"].items()]
    out = {"lead": _lead(res, note), "table": _rows(res["table"])}
    out.update(cash_side=_cash(res), realized_vs_total=_real(res["realized_vs_total"]))
    out.update(worst=_worst(res["worst"]), groups=gr, vs_others=others)
    out.update(sub_table=st, limits=_limits(res))
    return out


def _md(head: Sequence[str], rows: Sequence[Sequence[Any]]) -> list[str]:
    out = ["| " + " | ".join(head) + " |"]
    out.append("| " + " | ".join("---" for _ in head) + " |")
    return out + ["| " + " | ".join(str(x) for x in r) + " |" for r in rows]


HEAD = ("선택", "평균 순수익률", "평균 최대낙폭", "바로 보유보다 앞섬 · 동률 · 뒤짐")
HEAD += ("평균 매매 횟수",)
GK = {"none": "미매수", "buy_only": "매수만", "sold": "매도 있음"}
WH = ("판단일", "2024", "사팔", "추세", "대기", "보유", "사팔 − 보유", "사팔 낙폭")
WH += ("보유 낙폭", "사팔 매매", "미확인", "최대 보유", "집단", "추세(J · D5)", "겹침")
PARTS = (("현금으로 피한 손실과 놓친 상승", "cash_side"),)
PARTS += (("팔아서 번 돈과 계좌 전체", "realized_vs_total"),)
PARTS += (("가장 불리했던 한 주", "worst"), ("사팔과 다른 선택", "vs_others"))
QH = ("판단일", "날짜", "차수", "원고가", "내림", "매도선", "차이")
RULES = [
    "- 1,000만 원 · 편도 0.2% · 비용 포함 정수 주 · 이자 0 · 판단일마다 새 계좌.",
    "- 사팔 = POC7-17 단계표(판단일 원종가 · 2% · 10단계 · 차수당 100만 원) · "
    "일봉 재생 규칙 그대로.",
    "- 추세 = 판단일 · 5일째 코스피 종가 > 당일 포함 60거래일 평균이면 보유"
    "(1일째 · 6일째 시가에 바뀔 때만 전량).",
    "- 낙폭 = [원금, 1 ~ 9일째 종가 평가(이미 낸 비용만), 10일째 순종료액]의 "
    "앞선 최고 대비 가장 깊은 비율.",
    "- 금액 · 비율은 정확값으로 계산하고 이 보고서 표시에서만 반올림했다. "
    "일별 장부는 weeks.json.",
]


def _week_row(r: dict) -> list:
    c, g = r["choices"], r["choices"]["grid"]
    x = [r["j"], "이전" if r["period"] == "pre2024" else "부터"]
    x += [pct(c[n]["ret"]) for n in CP.CHOICES[::-1]]
    x += [pp(r["diff"]["hold"]), pct(g["mdd"]), pct(c["hold"]["mdd"])]
    x += [g["trades"], g["unknown"], g["max_held"], GK[g["group"]]]
    x += ["".join("H" if s else "C" for s in r["trend"])]
    return x + [" · ".join(f"{o}({n}일)" for o, n in r["overlap"]) or "—"]


def report_md(res: dict, rows: Sequence[dict], fp: dict) -> str:
    L = ["# POC8-04 박스권에서 사팔은 그냥 보유보다 나았나 · 일봉 비교 보고", ""]
    L += ["## 1. 결과 첫 장", ""] + [f"- {x}" for x in fp["lead"]] + [""]
    L += _md(HEAD, fp["table"]) + [""]
    for title, key in PARTS:
        L += [f"### {title}", ""] + [f"- {x}" for x in fp[key]] + [""]
    L += ["### 기간 · 순서 미확인 집단(사팔 − 보유)", ""]
    L += _md(("집단", "주 수", "평균 차이"), fp["groups"]) + [""]
    L += ["### 순서 미확인 없는 주만", ""]
    L += [f"- {x}" for x in fp["sub_table"]["lines"]]
    if fp["sub_table"]["rows"]:
        L += [""] + _md(HEAD, fp["sub_table"]["rows"])
    L += ["", "### 해석 한계", ""] + [f"- {x}" for x in fp["limits"]] + [""]
    L += ["## 2. 주별 근거(사팔 − 보유 = 같은 판단일 순수익률 차이)", ""]
    L += _md(WH, [_week_row(r) for r in rows]) + [""]
    held = [[h["j"], " · ".join(h["ex"])] for h in res["held"]]
    L += ["## 3. 보류 7주(평가 중 분배락)", ""]
    L += _md(("판단일", "창 안 분배락일"), held)
    q = res["q1"]
    L += ["", "## 4. 호가 단위 밖 고가(Q1 · 원값 유지)", ""]
    L += _md(("날짜", "원고가", "5원 내림"), q["cells"]) + [""]
    L += [f"- 쓰는 창: {' · '.join(f'{j} D{d}' for j, d in q['windows'])}", ""]
    keys = ("j", "day", "k", "high", "floor", "line", "type")
    hits = [[h[k] for k in keys] for h in q["hits"]]
    L += _md(QH, hits or [["—"] * 7])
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
    cfg = {"schema": "poc8_04_config_v1", "run": rid, "created_at": store.iso(now())}
    cfg.update(rules=CP.rules(), inputs=inputs(), sealed=p["sealed"])
    cfg["code"] = {x: store.sha256_file(REPO / x) for x in CODE}
    cfg["counts"] = p["counts"]
    files = {"config.json": _put(d / "config.json", _dump(cfg))}
    stage = "compute"
    try:
        rows, res = CP.compute(p["weeks"], p["held"])
        fp = first_page(res)
        stage = "write"
        doc = {"schema": "poc8_04_weeks_v1", "run": rid, "rows": rows}
        files["weeks.json"] = _put(d / "weeks.json", _dump(doc))
        body = {"schema": "poc8_04_result_v1", "run": rid, **res, "first_page": fp}
        files["result.json"] = _put(d / "result.json", _dump(body))
        text = report_md(res, rows, fp).encode("utf-8")
        files["report.md"] = _put(d / "report.md", text)
        meta = {"schema": "poc8_04_run_v1", "id": rid, "status": "OK", "files": files}
        sha = _put(d / "run.json", _dump(meta))
    except BaseException as e:
        _attempt(root, rid, stage, e)
        raise
    return {"status": "OK", "run": rid, "run_json_sha256": sha, "lead": fp["lead"]}


def _the_run(root: Path) -> tuple[Path, dict[str, bytes]]:
    """실행 폴더 하나 · run.json · 산출물 4개를 각각 한 번 읽은 바이트로 확인해 돌려준다."""
    dirs = _dirs(root)
    if len(dirs) != 1:
        raise CheckRequired(f"공식 실행 폴더가 하나가 아님: {[p.name for p in dirs]}")
    d = dirs[0]
    if not (d / "run.json").is_file():
        raise CheckRequired(f"공식 실행 기록 없음(run.json): {d.name}")
    raw = (d / "run.json").read_bytes()
    meta = VF.strict(raw)
    files = meta.get("files") if isinstance(meta, dict) else None
    want = {"schema": "poc8_04_run_v1", "id": d.name, "status": "OK", "files": files}
    bad = VF.diff_tree(meta, want, "run")
    if bad or not isinstance(files, dict) or set(files) != set(OUT):
        raise CheckRequired(f"공식 실행 기록 이상(run.json): {bad}")
    got = {"run.json": raw}
    for n in OUT:
        if not isinstance(files[n], str):
            raise CheckRequired(f"공식 실행 기록 해시 형식: {n}")
        got[n] = VF.pinned(d / n, files[n])
    return d, got


def _config_problems(cfg: Any, rid: str, mine: dict) -> list[str]:
    """설정 전체 — 칸 · 실행 · 시각 형식 · 고정 규칙 · 입력 · 봉인 · 독립 분모 · 코드 해시 칸."""
    keys = {"schema", "run", "created_at", "rules", "inputs", "sealed", "code"}
    keys.add("counts")
    if not isinstance(cfg, dict) or set(cfg) != keys:
        return ["config 칸 다름"]
    bad: list[str] = []
    try:
        store.parse_iso(cfg["created_at"])
    except ValueError:
        bad.append("config.created_at 형식")
    want = {"schema": "poc8_04_config_v1", "run": rid, "created_at": cfg["created_at"]}
    want.update(rules=_norm(CP.rules()), inputs=inputs(), sealed=cfg["sealed"])
    want.update(code=cfg["code"], counts=_norm(mine))
    bad += VF.diff_tree(cfg, want, "config")
    s = cfg["sealed"] if isinstance(cfg["sealed"], dict) else {}
    pair = (s.get("file_sha256"), s.get("content_sha256"))
    if pair != (VF.SEALED_FILE, VF.SEALED_CONTENT):
        bad.append("config.sealed 해시가 검산 쪽 고정값과 다름")
    same = {k: CP.SHA[k] for k in VF.SHA} == VF.SHA and DB == VF.SEALED_DB
    if not same or CP.SPLIT != VF.SPLIT:
        bad.append("고정 입력 해시 · 경로 · 기간 경계가 계산 · 검산 쪽에서 다름")
    fixed = (CP.PRINCIPAL, CP.STEP, CP.LEVELS, CP.DAYS, CP.WAIT, CP.CHOICES)
    if fixed != (VF.PRINCIPAL, VF.STEP, VF.LEVELS, VF.DAYS, VF.WAIT, VF.CHOICES):
        bad.append("고정 규칙이 계산 · 검산 쪽에서 다름")
    code = cfg["code"]
    if not isinstance(code, dict) or set(code) != set(CODE):
        bad.append("config.code 칸 다름")
    elif not all(isinstance(h, str) and HEX64.match(h) for h in code.values()):
        bad.append("config.code 해시 형식")
    return bad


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
    weeks, held = VF.rebuild(src)
    rows, mine = VF.recompute(weeks, held)
    rec["weeks"] = len(rows)
    fp = first_page(mine)  # 공식 서식 함수 · 독립 수치
    want = {"schema": "poc8_04_weeks_v1", "run": d.name, "rows": rows}
    bad = VF.diff_tree(docs["weeks.json"], _norm(want), "weeks")
    want = {"schema": "poc8_04_result_v1", "run": d.name, **mine, "first_page": fp}
    bad += VF.diff_tree(docs["result.json"], _norm(want), "result")
    if got["report.md"] != report_md(mine, rows, fp).encode("utf-8"):
        bad.append("report.md 가 독립 수치로 다시 그린 글과 다름")
    bad += _config_problems(docs["config.json"], d.name, counts(src, weeks, held))
    rec["problems"] = bad
    rec["status"] = "MISMATCH" if bad else "MATCH"


def verify(root: Path, base: Path, db: Path = DB) -> dict:
    """검산 1회 = 기록 1개(실행 폴더 밖 · 새 이름) — 결과가 어느 쪽이든 남긴다."""
    vid = store.new_run_id(store.utc_now())
    rec: dict[str, Any] = {"schema": "poc8_04_verify_v1", "id": vid}
    rec.update(status="CHECK_REQUIRED", run=None, weeks=None, files={})
    rec.update(problems=[], error=None)
    try:  # 대조 전 · 중 어떤 실패든 기록을 남기고 확인 필요
        _compare(Path(root), base, db, rec)
    except Exception as e:  # noqa: BLE001
        err = VF.short(f"{type(e).__name__}: {e}", 300)
        rec.update(status="CHECK_REQUIRED", problems=[], error=err)
    rec["at"] = store.iso(store.utc_now())
    where = "기록 없음(기록 폴더 없음)"
    if Path(root).is_dir():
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
            text = f"손익 전 대조 MATCH · {out['weeks']}주 · 보류 {len(out['counts']['held'])}주"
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
