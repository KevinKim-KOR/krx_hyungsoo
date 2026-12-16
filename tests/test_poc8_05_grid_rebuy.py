"""POC8-05 분할 매수 후 보유(A) · 분할 사팔(B) 짝 비교 — 합성 손계산 · 계산 = 독립 검산 · 손익 전 대조 · 실행 1회."""

from __future__ import annotations

import contextlib
import copy
import json
import random
from datetime import date, timedelta
from decimal import Decimal as D
from functools import reduce
from fractions import Fraction as Fr
from pathlib import Path
from statistics import mean

import pytest

from app.box_grid import compare as C4
from app.grid_rebuy import compare as CP
from app.grid_rebuy import verify as VF
from app.ml_evidence import store
from scripts import run_grid_rebuy as CLI

# 합성 30주 = 미매수 14 · 매수만 7 · 매도 9 · 미확인 4주(매수만 1 · 25 · 매도 3 · 135)
# 51 은 두 번(가장 큰 불이익 동률 → 이른 판단일) · 135 = 같은 날 매도 뒤 재매수 · "tie" = 매도한 주 동률
SEEDS = [2, 38, 6, 152, 10, 51, 11, 1, 17, 102, 23, 170, 24, 149, 27, 176, 33, 207]
SEEDS += [35, 177, 36, 51, 40, 180, 43, "tie", 50, 25, 3, 135]
FLIP = list(SEEDS)  # 미확인 없는 26주 평균은 양수 · 30주 전체는 음수(첫 문장 방향 안내)
FLIP[5], FLIP[21], FLIP[28], FLIP[29] = 95, 182, 13, 15
TIE = [[9900, 9950, 9790, 9850], [9950, 10010, 9900, 9980]]
TIE += [[9950, 9990, 9900, 9950]] * 7
TIE += [[9950, 10000, 9900, 10000]]  # 1차 9,800 매수 → 10,000 매도 · 10일째 종가 10,000


def walk(seed: int, base: int = 10000) -> list[list[int]]:
    """결정적 합성 일봉(5원 단위 · 저가 ≤ 시가 · 종가 ≤ 고가)."""
    rng, out, c = random.Random(seed), [], base
    for _ in range(10):
        o = round(c * (1 + (rng.random() - 0.5) * 0.03) / 5) * 5
        cl = round(o * (1 + (rng.random() - 0.5) * 0.05) / 5) * 5
        h = round(max(o, cl) * (1 + rng.random() * 0.012) / 5) * 5 + 5
        lo = round(min(o, cl) * (1 - rng.random() * 0.012) / 5) * 5 - 5
        out.append([o, h, lo, (c := cl)])
    return out


def days(n: int) -> list[str]:
    d, out = date(2021, 1, 4), []
    while len(out) < n:
        out += [d.isoformat()] * (d.weekday() < 5)
        d += timedelta(days=1)
    return out


AXIS = [d.replace("-", "") for d in days(len(SEEDS) * 11)]  # 봉인 축 330일(r1 F2)
SEALED = {"file_sha256": C4.SEALED_FILE_SHA, "content_sha256": C4.SEALED_CONTENT_SHA}
SEALED.update(member_dates=len(AXIS), first_date=AXIS[0], last_date=AXIS[-1])
norm = VF.norm  # 비교 전 JSON 꼴로(두 쪽에 같은 변환)
src = pytest.fixture(scope="module", name="src")(lambda: records())  # 합성 입력 한 벌
CORRUPT = [  # 입력 손상(편집 · 멈춤 사유)
    (lambda s: s["run04"].update(status="FAIL"), "run.json"),
    (lambda s: s["verify04"].update(status="MISMATCH"), "최종 검산"),
    (lambda s: s["px"].update({s["cal"][0]: [1, 1, 1, 1]}), "원가격"),
    (lambda s: s["weeks04"]["rows"][3]["bars"][0].__setitem__(4, 1), "원가격"),
    (lambda s: _g(s, 1)["plan"][0].__setitem__(3, 9), "단계표"),
    (lambda s: s["config04"]["counts"]["j"].reverse(), "판단일"),
    (lambda s: _g(s, 1).update(group="none"), "집단"),
]


def records(seeds=tuple(SEEDS)) -> dict:
    """POC8-04 공식 기록 5개 · 봉인 축과 같은 꼴(B · 보유 = POC8-04 계산 함수)."""
    cal, px, rows = days(len(seeds) * 11), {}, []
    for i, s in enumerate(seeds):
        j, dd = cal[i * 11], cal[i * 11 + 1 : i * 11 + 11]  # noqa: E203
        bars = [[d, *p] for d, p in zip(dd, TIE if s == "tie" else walk(s))]
        px[j] = [10100, 10150, 9950, 10000]
        px.update({b[0]: b[1:] for b in bars})
        hold = C4.simple(bars, C4.acts("hold", True, True))
        ch = {"hold": hold, "grid": C4.grid(10000, bars)}
        rows.append(dict(j=j, period="pre2024", base=10000, bars=bars, overlap=[]))
        rows[-1].update(trend=[True, True], kospi={}, choices=ch, diff={})
    rows = json.loads(json.dumps(rows))
    ks = ("ret", "mdd", "trades")
    grid = {k: str(mean(Fr(r["choices"]["grid"][k]) for r in rows)) for k in ks}
    hold = {"mdd": str(mean(Fr(r["choices"]["hold"]["mdd"]) for r in rows))}
    files = {n: CP.SHA[k] for n, k in CP.FILES04.items()}
    run = {"id": CP.RUN04, "status": "OK", "files": {**files, "report.md": "0" * 64}}
    out = {"run04": run, "config04": {"counts": {"j": [r["j"] for r in rows]}}}
    out["weeks04"] = {"rows": rows}
    out["result04"] = {"table": {"grid": grid, "hold": hold}, "held": [{"j": "x"}] * 7}
    out["result04"]["overlap"] = {"pairs": [], "weeks": 0}
    v = {"status": "MATCH", "run": CP.RUN04, "problems": []}
    out["verify04"] = {**v, "files": {"run.json": CP.SHA["run04"], **files}}
    return {**out, "cal": cal, "px": px}


def cp_src(src: dict) -> dict:
    px = {d: tuple(v) for d, v in src["px"].items()}
    return {**copy.deepcopy(src), "px": px, "sealed": dict(SEALED)}


def hand_bars():
    """판정 §3 예시 — 98,000 매수 → 100,000 매도 → 98,000 재매수 → 100,000 매도 → 105,000 평가."""
    rows = [(2, 99000, 99500, 97900, 98500), (3, 99000, 100100, 98800, 100000)]
    rows += [(6, 99000, 99200, 97950, 98100), (7, 99500, 100200, 99000, 100100)]
    rows += [(d, 101000, 105500, 100500, 105000) for d in (8, 9, 10, 13, 14, 15)]
    return [[f"2025-01-{d:02d}", *p] for d, *p in rows]


def test_decision_example_two_sale_types_sum_to_b_minus_a():
    bars = hand_bars()
    g = C4.grid(100000, bars, step=2, levels=1, budget=100000)
    assert (g["plan"][0][3], g["realized"], g["trades"]) == (1, "3208.000", 4)
    sl, free = CP.sales({"j": "2025-01-01", "bars": bars, "choices": {"grid": g}})
    assert [s["kind"] for s in sl] == ["rebuy", "no_rebuy"]
    assert [s["diff"] for s in sl] == ["1604.000", "-4990.000"]
    want = [("2025-01-02", "2025-01-03", "2025-01-06")]
    want += [("2025-01-06", "2025-01-07", "2025-01-15")]
    assert [(s["opened"], s["sell_day"], s["to_day"]) for s in sl] == want
    assert VF.pairs(norm(g), bars) == (norm(sl), free) and free == []
    a = CP.split_hold(g["plan"], bars)
    assert (a["trades"], a["realized"], a["remaining"]) == (1, "0.000", "6594.000")
    assert D(g["pnl"]) - D(a["pnl"]) == D("-3386")


def test_split_hold_open_intraday_touch_d10_and_engine_first_buys():
    bars = [["2025-02-03", 10000, 10050, 9800, 9900]]
    bars += [["2025-02-04", 9700, 9750, 9550, 9600]]
    bars += [["2025-02-05", 9400, 9450, 9400, 9420]]
    bars += [[f"2025-02-{d:02d}", 9500, 9550, 9450, 9500] for d in range(6, 13)]
    bars += [["2025-02-13", 9300, 9350, 9150, 9300]]
    g = C4.grid(10000, bars)
    a = CP.split_hold(g["plan"], bars)
    got = [(d["day"], f[1], f[3], f[5]) for d in a["days"] for f in d["fills"]]
    want = [("2025-02-04", 1, "open", 9700), ("2025-02-04", 2, "intraday", 9600)]
    want += [("2025-02-13", 3, "open", 9300), ("2025-02-13", 4, "intraday", 9200)]
    assert got == want
    assert a["days"][0]["notes"] == [["price_touch", 1, "buy", 9800, "intraday"]]
    assert a["days"][2]["notes"] == [["price_touch", 3, "buy", 9400, "open"]]
    row = {"j": "2025-01-31", "choices": {"grid": g}}
    assert g["group"] == "buy_only" and CP.ac1(row, a) == []
    q = [p[3] for p in g["plan"]]
    want = {k: (d, px, q[k - 1]) for d, k, _at, px in want}
    assert {k: v[:3] for k, v in CP.first_buys(g["plan"], bars).items()} == want
    close, cost = D(9300), {f[1]: D(f[7]) for d in a["days"] for f in d["fills"]}
    left = sum(g["plan"][k - 1][3] * close * D("0.998") - cost[k] for k in cost)
    assert D(a["remaining"]) == left and a["trades"] == 4
    assert norm(a) == norm(VF.a_book(10000, bars))
    with pytest.raises(CP.CheckRequired, match="실현"):  # 현금 · 원가가 어긋나면 AC2
        CP.finish([D(10**7)], D(10**7), D(0), D(1), 0)
    with pytest.raises(VF.VerifyStop, match="실현"):
        VF._end([Fr(10**7)], Fr(10**7), Fr(1), Fr(0), 0)


def _fill(side, k, px, order="pre_open", at="intraday", cost=None):
    rate = D("1.002") if side == "buy" else D("0.998")
    amt = CP.money(D(px) * rate)
    gain = None if side == "buy" else CP.money(D(amt) - cost)
    return [side, k, order, at, px, px, 1, amt, gain]


def test_unknown_windows_inclusive_shared_note_and_unlinked():
    c1 = D(98000) * D("1.002")
    dd = [f"2025-03-{d:02d}" for d in range(3, 15) if date(2025, 3, d).weekday() < 5]
    gd = [{"day": d, "fills": [], "notes": []} for d in dd]
    gd[0]["fills"] = [_fill("buy", 1, 98000)]
    gd[2]["fills"] = [_fill("sell", 1, 100000, at="open", cost=c1)]
    gd[2]["fills"] += [_fill("buy", 1, 98000, order="after_open_fill")]
    gd[2]["notes"] = [["unknown_order", 1, "sell", 100000, "intraday"]]
    gd[4]["fills"] = [_fill("buy", 2, 96000)]
    gd[4]["notes"] = [["unknown_order", 2, "sell", 98000, "intraday"]]
    gd[5]["fills"] = [_fill("sell", 1, 100000, cost=c1)]
    bars = [[d, 100000, 100500, 99500, 100000] for d in dd]
    sl, free = CP.sales(dict(j="2025-02-28", bars=bars, choices={"grid": {"days": gd}}))
    mark = [[dd[2], "매도 순서 미확인"]]
    got = [(s["kind"], s["opened"], s["to_day"], s["marks"]) for s in sl]
    # 재매수일 = 다음 구간 시작일(같은 기록을 두 행이 참조)
    assert got == [("rebuy", dd[0], dd[2], mark), ("no_rebuy", dd[2], dd[-1], mark)]
    assert free == [[dd[4], 2, "매도 순서 미확인"]]
    assert VF.pairs({"days": gd}, bars) == (norm(sl), free)


def test_compute_equals_independent_recompute_and_aggregate(src):
    rows, res = CP.compute(cp_src(src))
    vrows, vres, vc = VF.recompute(copy.deepcopy(src))
    assert VF.diff_tree(norm(rows), norm(vrows), "rows") == []
    assert VF.diff_tree(norm(res), norm(vres), "res") == []
    assert norm(CP.pre_counts(cp_src(src))) == norm(vc)
    assert vc["first_buys"] == 300 and vc["cells"] == 1230 and vc["clean_sold"] == 7
    t, ld, js = res["table"], res["lead"], [r["j"] for r in rows]
    assert t["b"]["ties"] == {"no_sell": 21, "sold": 1} and t["b"]["vs_a"][1] == 22
    assert ld["sold_ahead"] == t["b"]["vs_a"][0] and sum(t["b"]["vs_a"]) == 30
    assert "22(매도 없는 주 21 · 매도한 주 1)" in CLI._table(t)[1][4]
    assert (ld["sold_weeks"], res["daily"]["unknown"]["weeks"]) == (9, 4)
    rw = sum(any(s["kind"] == "rebuy" for s in r["sales"]) for r in rows)
    assert ld["rebuy_weeks"] == rw
    assert res["cases"]["worst"]["j"] == js[5] and js[5] != js[21]  # 동률 → 이른 판단일
    assert res["cases"]["best"]["j"] == js[28]
    per = sum(Fr(v["per30"]) for v in res["sales"].values())
    assert per == Fr(ld["won"]) == sum(Fr(D(r["diff"]["won"])) for r in rows) / 30
    f = {k: Fr(v) for k, v in res["drawdown"].items()}
    assert f["a_h"] + f["b_a"] == f["b_h"] == f["b"] - f["hold"]
    same = [r for r in rows if r["b"]["group"] != "sold"]
    assert all(r["diff"]["won"] == "0.000" and r["sales"] == [] for r in same)
    # 같은 날 재매수
    assert any(s["to_day"] == s["sell_day"] for s in rows[29]["sales"])
    assert any(r["unlinked"] for r in rows) and res["marked"] == [js[28], js[29]]


def _g(s: dict, i: int) -> dict:  # POC8-04 B 장부 한 주
    return s["weeks04"]["rows"][i]["choices"]["grid"]


@pytest.mark.parametrize("edit, want", CORRUPT)
def test_input_corruption_stops_both_sides(src, edit, want):
    s = copy.deepcopy(src)
    edit(s)
    with pytest.raises(CP.CheckRequired, match=want):
        CP.pre_counts(cp_src(s))
    with pytest.raises(VF.VerifyStop):
        VF.counts(VF.rebuild(s))


def test_b_fill_and_known_values_and_clean_floor(src, monkeypatch):
    s = copy.deepcopy(src)
    g = s["weeks04"]["rows"][1]["choices"]["grid"]
    f = next(f for d in g["days"] for f in d["fills"] if f[0] == "sell")
    f[5] += 5  # 체결가 · 금액이 어긋남
    assert any("B 체결 기록" in x for x in CP.check_inputs(cp_src(s)))
    s = copy.deepcopy(src)
    s["result04"]["table"]["grid"]["ret"] = s["result04"]["table"]["hold"]["mdd"] = "0"
    bk = CP.b_known(cp_src(s))
    assert bk == ["B 평균 ret 가 POC8-04 result.json 과 다름", bk[1]] and len(bk) == 2
    assert bk[1] == "바로 보유 평균 낙폭이 POC8-04 result.json 과 다름"
    with pytest.raises(VF.VerifyStop, match="B 평균"):
        VF.recompute(s)
    monkeypatch.setattr(CP, "MIN_CLEAN_SOLD", 8)
    monkeypatch.setattr(VF, "MIN_CLEAN_SOLD", 8)
    with pytest.raises(CP.CheckRequired, match="26주"):
        CP.pre_counts(cp_src(src))
    with pytest.raises(VF.VerifyStop, match="26주"):
        VF.counts(VF.rebuild(copy.deepcopy(src)))


FMT = [(CLI._lead, CLI._drawdown, CLI._case, CLI.fix, CLI._daily)]  # 실행 쪽 = 검산 쪽
FMT += [(VF.text_lead, VF.text_drawdown, VF.text_case, VF.num, VF.text_daily)]


@pytest.mark.parametrize("lead_f, dd_f, case_f, fix_f, day_f", FMT)
def test_first_page_note_rounding_empty_case(lead_f, dd_f, case_f, fix_f, day_f):
    res = {"weeks": 30, "table": {"b": {"ties": {"no_sell": 21, "sold": 1}}}}
    res["lead"] = {"won": "100", "ret": "1/100000", "sign": 1, "sold_weeks": 9}
    res["lead"].update(sold_ahead=3, rebuy_weeks=4, clean_sign=-1, note=True)
    cl = {"weeks": 26, "sold": 7, "won": "-50", "ret": "-1/200000", "sign": -1}
    res["daily"] = {"clean": cl}
    lead = lead_f(res)  # +1 = 공식 결과의 갈래(−1 은 합성 30주에서 두 서식 같은 글)
    assert lead[0].startswith("순서 미확인이 없던 26주만") and "전 음수)" in lead[0]
    assert "100.00원 더 남겼다" in lead[1] and lead[2].endswith("추가 수익이 관측됐다.")
    res["lead"].update(note=False, won="0", ret="0", sign=0, clean_sign=0)
    res["daily"]["clean"].update(won="0", sign=0)
    t = lead_f(res)  # 동률(0)이면 '관측됐다'가 아니라 '근거는 … 관측되지 않았다'
    assert t[0].endswith("반올림 전 0).") and "같았다" in t[0] and "근거는" in t[1]
    d = {"hold": "-3/100", "a": "-399/20000", "b": "-99/10000"}
    d.update(a_h="201/20000", b_a="201/20000", b_h="201/10000")
    text = dd_f({"drawdown": d})
    assert "+1.01%p + +1.01%p = +2.02%p" in text[3] and "반올림" in text[3]
    d = {"hold": "-3/100", "a": "-2/100", "b": "-1/100", "a_h": "1/100", "b_a": "1/100"}
    assert len(dd_f({"drawdown": {**d, "b_h": "2/100"}})) == 4
    # 표시 합이 B − 보유 표시 · 표시된 두 평균의 차 중 하나와만 달라도 한 줄(두 경우 모두)
    d = {"hold": "-3004/100000", "a": "-2004/100000", "b": "-995/100000"}
    d.update(a_h="1/100", b_a="1009/100000", b_h="2009/100000")
    note = dd_f({"drawdown": d})[3]
    assert "= +2.01%p" in note and "차이는 +2.00%p다" in note
    d.update(a="-2/100", b="-996/100000", a_h="1004/100000", b_a="1004/100000")
    d.update(b_h="2008/100000")
    assert "+1.00%p + +1.00%p = +2.00%p" in dd_f({"drawdown": d})[3]
    assert case_f(None, "B 가 가장 앞선 주") == "B 가 가장 앞선 주: 없음"
    assert fix_f(Fr(-5, 1000)) == "-0.01" and fix_f(Fr(-4, 1000)) == "0.00"
    x = {"weeks": 4, "sold": 0, "won": None, "sign": 0}
    day = day_f({"daily": {"clean": x, "unknown": x}, "marked": []})
    assert day[-1].endswith("판단일: 없음") and "해당 주 없음" in day[0]


@pytest.fixture
def rig(monkeypatch, tmp_path, src):
    monkeypatch.setattr(CP, "read_inputs", lambda base, db=None: cp_src(src))
    monkeypatch.setattr(VF, "load", lambda base, db=None: copy.deepcopy(src))
    monkeypatch.setattr(VF, "ANCHOR", {})  # 공식 실행 전(고정값 등록 전)
    return tmp_path / "poc8_05", tmp_path


def _run(root: Path, base: Path, mp=None, **kw) -> dict:
    """공식 실행 + 실행 코드 보관(실행 직후 · CODE + SHA256SUMS · PLAN §4) · mp 면 고정값 등록."""
    out = CLI.run(root, base, **kw)
    if mp:
        mp.setattr(VF, "ANCHOR", {k: out[k] for k in ("run", "run_json_sha256")})
    keep, sums = root.parent / CLI.KEEP / out["run"], []
    for rel in CLI.CODE:
        (keep / rel).parent.mkdir(parents=True, exist_ok=True)
        (keep / rel).write_bytes((CLI.REPO / rel).read_bytes())
        sums.append(f"{store.sha256_file(keep / rel)}  {rel}\n")
    (keep / "SHA256SUMS").write_text("".join(sums), encoding="utf-8")
    return out


def _reseal(mp, d: Path, name: str, data: bytes) -> None:
    (d / name).write_bytes(data)
    meta = json.loads((d / "run.json").read_bytes())
    meta["files"][name] = store.sha256_bytes(data)
    (d / "run.json").write_bytes(raw := CLI._dump(meta))
    pin = {"run": d.name, "run_json_sha256": store.sha256_bytes(raw)}  # 고정값도 맞춤
    mp.setattr(VF, "ANCHOR", pin)


def _records(root: Path) -> dict[str, list]:
    rs = [json.loads(p.read_bytes()) for p in root.glob("verify_*.json")]
    return {k: [r for r in rs if r["status"] == k] for k in {r["status"] for r in rs}}


def test_count_then_run_once_then_anchor_gates_verify(rig, monkeypatch):
    root, base = rig
    c = CLI.count(base)
    got = (c["status"], c["first_buys"], c["cells"], c["independent"])
    assert got == ("OK", 300, 1230, "MATCH")
    assert not root.exists()  # count 는 기록을 남기지 않음
    out = _run(root, base)
    d = root / out["run"]
    assert sorted(p.name for p in d.iterdir()) == sorted(CLI.OUT + ("run.json",))
    cfg = json.loads((d / "config.json").read_bytes())
    assert set(cfg["code"]) == set(CLI.CODE) and cfg["sealed"] == SEALED
    lead = json.loads((d / "result.json").read_bytes())["first_page"]["lead"]
    report = (d / "report.md").read_text(encoding="utf-8").splitlines()
    assert report[4 : 4 + len(lead)] == [f"- {x}" for x in lead]  # noqa: E203
    with pytest.raises(CP.CheckRequired, match="1회 한정"):
        CLI.run(root, base)
    with pytest.raises(CP.CheckRequired, match="고정값"):
        CLI.verify(root, base)
    monkeypatch.setattr(VF, "ANCHOR", {k: out[k] for k in ("run", "run_json_sha256")})
    keep = {"verify", "main", "_compare", "_the_run", "_dirs", "_config_problems"}
    keep |= {"_archived", "_plain", "_dump", "_put"}  # 그 밖 실행 쪽 함수는 막음
    for m, n, f in [(m, n, f) for m in (CP, CLI) for n, f in vars(m).items()]:
        if hasattr(f, "__code__") and f.__module__ == m.__name__ and n not in keep:
            monkeypatch.setattr(m, n, lambda *a, **k: pytest.fail("실행 쪽 함수 금지"))
    rec = CLI.verify(root, base)
    assert (rec["status"], rec["weeks"], rec["problems"]) == ("MATCH", 30, [])
    got = {k: len(v) for k, v in _records(root).items()}
    assert got == {"CHECK_REQUIRED": 1, "MATCH": 1}
    assert CLI.main(["verify"], root=root, base=base) == 0


CODE1, AT = "app/grid_rebuy/compare.py", "config.created_at 형식"
TAMPER = [  # (파일, 칸 경로, 값, 문제 줄 앞) · 설정 칸은 검산 쪽 기대값과 대조(검증자 r1 F2)
    ("result.json", ["weeks"], 30.0, "result.weeks 종류 다름 float ≠ int"),
    ("weeks.json", ["rows", 1, "a", "trades"], 9, "weeks.rows[1].a.trades"),
    ("weeks.json", ["rows", 28, "sales", 0, "marks"], [], "weeks.rows[28]"),
    ("result.json", ["first_page", "lead", 0], "x", "result.first_page.lead"),
    ("result.json", ["drawdown", "a_h"], "0", "result.drawdown.a_h"),
    ("config.json", ["rules", "days"], 11, "config.rules.days"),
    ("config.json", ["counts", "clean_sold"], 6, "config.counts.clean_sold"),
    ("config.json", ["sealed", "member_dates"], True, "config.sealed.member_dates"),
    ("config.json", ["sealed", "first_date"], "2099-01-01", "config.sealed.first"),
    ("config.json", ["sealed", "last_date"], [], "config.sealed.last_date"),
    ("config.json", ["code", CODE1], "0" * 64, "config.code." + CODE1),
    ("config.json", ["inputs", "sealed", 0], "x.sqlite", "config.inputs.sealed"),
    ("config.json", ["created_at"], "2026-12-15T13:08:57Z", AT),  # 마이크로초 없음
    ("config.json", ["created_at"], "２０２６-12-15T13:08:57.000000Z", AT),
]
STATES = ["empty", "other_sha", "two", "no_root", "status"]
STATES += ["extra", "att", "link", "dirlink"]  # r2: run.json 내용 · 실패 기록 · 연결


@pytest.mark.parametrize("name, path, value, want", TAMPER)
def test_tampered_outputs_mismatch(rig, monkeypatch, name, path, value, want):
    root, base = rig
    d = root / _run(root, base)["run"]
    doc = json.loads((d / name).read_bytes())
    reduce(lambda o, k: o[k], path[:-1], doc)[path[-1]] = value
    _reseal(monkeypatch, d, name, CLI._dump(doc))
    with pytest.raises(CP.CheckRequired, match="불일치"):
        CLI.verify(root, base)
    (rec,) = _records(root)["MISMATCH"]
    assert any(p.startswith(want) for p in rec["problems"])


def test_normal_record_passes_contradictions_fail(rig, monkeypatch):
    root, base = rig  # 정상 기록은 받고 서로 어긋난 기록은 거름(검증자 r2 F3 · F4)
    t0 = (store.utc_now() - timedelta(hours=1)).replace(microsecond=999999)
    clock, us = iter([t0, t0 + timedelta(seconds=7.05)]), timedelta(microseconds=1)
    d = root / _run(root, base, monkeypatch, now=lambda: next(clock))["run"]
    keep = root.parent / CLI.KEEP / d.name  # ↑ ID · created_at 따로 잼(간격 무관)
    f, sums = keep / CODE1, keep / "SHA256SUMS"
    ok, real, one = sums.read_bytes(), f.read_bytes(), sums.read_bytes().split(b"\n")[0]
    # 틀린 값 먼저 · 두 번 · 끝 LF 없음 · 빈 줄 · 대문자 · BOM · 비 UTF-8 · 공백 하나 · * · CRLF · 빠짐 · 빈 · 꼬리
    bad = [b"0" * 64 + one[64:] + b"\n" + ok, ok + one + b"\n", ok[:-1], ok + b"\n"]
    bad += [one[:64].upper() + ok[64:], b"\xef\xbb\xbf" + ok, ok + b"\xff\n"]
    bad += [ok.replace(b"  ", b" ", 1), ok.replace(b"  ", b" *", 1), ok + b"x"]
    bad += [ok.replace(b"\n", b"\r\n"), ok.split(b"\n", 1)[1], b"", ok + b"junk\n"]
    [(x / ".DS_Store").write_bytes(b"") for x in (d, keep)]  # 목록 밖 파일은 안 읽음
    for x in bad + [ok]:  # 끝은 정상 목록으로 되돌림 = MATCH
        sums.write_bytes(x)
        assert CLI.main(["verify"], root=root, base=base) == 2 * (x != ok)
    top = root.parent  # 연구 폴더(환경) = 연결이어도 그 아래가 보통이면 받음(r3)
    (e := top / "env").symlink_to(top)  # ↓ '..' 로 끝나는 경로도 글자 정리 뒤 받음
    assert CLI.main(["verify"], root=e / root.name / d.name / "..", base=base) == 0
    links = [(sums, keep / "s"), (f, keep / "c"), (keep / "app", keep / "a")]
    links += [(keep, top / "k"), (keep.parent, top / "kk"), (root, top / "r")]
    links += [(d / x, top / x) for x in ("run.json", *CLI.OUT)]  # 실행 기록 파일마다
    for x, to in links:  # 같은 바이트 연결(파일 · 보관 칸마다 · 기록 폴더) = 확인 필요
        n = len(list(root.glob("verify_*")))
        x.rename(to)
        x.symlink_to(to)
        assert CLI.main(["verify"], root=root, base=base) == 2
        x.unlink()
        to.rename(x)
        assert len(list(root.glob("verify_*"))) == n + (x != root)  # 연결 너머엔 안 씀
    s, t = t0.replace(microsecond=0), t0 + timedelta(hours=1)  # 실행 ID · 검산 시각
    monkeypatch.setattr(store, "utc_now", lambda: t)
    for at, code in [(s - us, 2), (t + us, 2), (t, 0), (s, 0)]:
        doc = json.loads((d / "config.json").read_bytes())
        doc["created_at"] = store.iso(at)
        _reseal(monkeypatch, d, "config.json", CLI._dump(doc))
        assert CLI.main(["verify"], root=root, base=base) == code
    for act in (lambda: f.write_bytes(real + b"#"), f.unlink, sums.unlink):
        act()  # 보관 파일만 바뀜 · 보관 파일 없음(SHA256SUMS 줄은 있음) · 목록 없음
        assert CLI.main(["verify"], root=root, base=base) == 2
    got = _records(root)
    errs = " | ".join(r["error"] for r in got["CHECK_REQUIRED"])
    assert errs.count("줄 꼴") == len(bad) and errs.count("보관본 없음") == 4
    assert errs.count("파일이 SHA256SUMS 와 다름") == 4 and len(got["MATCH"]) == 4
    assert {r["problems"][0][:20] for r in got["MISMATCH"]} == {"config.created_at 이 "}


def test_report_bytes_serializer_drop_and_missing_hash(rig, monkeypatch):
    root, base = rig
    real, cut = CLI._dump, {"first_page"}  # 실행 쪽 직렬화가 칸을 빠뜨림(검산 중에도)
    monkeypatch.setattr(CLI, "_dump", lambda o: real({k: o[k] for k in o.keys() - cut}))
    d = root / _run(root, base)["run"]
    _reseal(monkeypatch, d, "report.md", (d / "report.md").read_bytes() + b" ")
    with pytest.raises(CP.CheckRequired, match="불일치"):
        CLI.verify(root, base)
    (rec,) = _records(root)["MISMATCH"]
    assert "report.md 가 검산 쪽에서 다시 그린 글과 다름" in rec["problems"]
    assert any(p.startswith("result") and "first_page" in p for p in rec["problems"])
    (d / "weeks.json").write_bytes(b"{}")
    assert CLI.main(["verify"], root=root, base=base) == 2
    (rec,) = _records(root)["CHECK_REQUIRED"]
    assert "해시 다름 weeks.json" in rec["error"]


def test_lock_and_trace_before_lock_refuse_run_without_reading(rig, monkeypatch):
    root, base = rig
    root.mkdir()
    monkeypatch.setattr(CLI, "prepare", lambda *a, **k: pytest.fail("입력 금지"))
    with store.file_lock(root / CLI.LOCK) as got:
        assert got
        with pytest.raises(CP.CheckRequired, match="진행 중"):
            CLI.run(root, base)
    assert list(root.iterdir()) == [root / CLI.LOCK]
    real = store.file_lock

    @contextlib.contextmanager
    def late(path, **kw):  # 잠금 전 검사 뒤 · 잠금 사이에 생긴 흔적
        (root / "20261215T000000Z_00000000").mkdir(parents=True, exist_ok=True)
        with real(path, **kw) as got:
            yield got

    monkeypatch.setattr(store, "file_lock", late)
    with pytest.raises(CP.CheckRequired, match="흔적"):
        CLI.run(root, base)


def test_failure_after_config_is_logged_outside_and_blocks_rerun(rig, monkeypatch):
    root, base = rig
    boom = RuntimeError("계산 실패")
    monkeypatch.setattr(CP, "compute", lambda *a: (_ for _ in ()).throw(boom))
    with pytest.raises(RuntimeError):
        CLI.run(root, base)
    line = json.loads((root / "attempts.jsonl").read_text(encoding="utf-8"))
    assert (line["stage"], line["present"]) == ("compute", ["config.json"])
    with pytest.raises(CP.CheckRequired, match="1회 한정"):
        CLI.run(root, base)


def test_anchor_or_trace_refuses_run_before_reading_or_writing(monkeypatch, tmp_path):
    for name in ("prepare", "_run_locked"):
        monkeypatch.setattr(CLI, name, lambda *a, **k: pytest.fail("입력 · 계산 금지"))
    sha = "ad71dcec383a8efd7e63704a575eaf13b24996e2fd67cda1e7461bfecb3ff5da"
    assert VF.ANCHOR == {"run": "20261215T130857Z_86a471d3", "run_json_sha256": sha}
    # 저장소 고정값 그대로 = 폴더가 없거나 비어도 입력 · 쓰기 0
    root = tmp_path / "poc8_05"
    for make in (lambda: None, root.mkdir):  # 기록 폴더 없음 · 빈 기록 폴더
        make()
        before = sorted(tmp_path.rglob("*"))
        with pytest.raises(CP.CheckRequired, match="고정값이 이미 등록됨"):
            CLI.run(root, tmp_path)
        assert CLI.main(["run"], root=root, base=tmp_path) == 2
        assert sorted(tmp_path.rglob("*")) == before
    monkeypatch.setattr(VF, "ANCHOR", {})
    for i, trace in enumerate(("20261215T000000Z_00000000/config.json", CLI.ATT)):
        r = tmp_path / f"t{i}"
        (r / trace).parent.mkdir(parents=True)
        (r / trace).write_text("{}\n", encoding="utf-8")
        before = sorted(r.rglob("*"))
        with pytest.raises(CP.CheckRequired, match="흔적.*" + trace.split("/")[0]):
            CLI.run(r, tmp_path)
        assert sorted(r.rglob("*")) == before


@pytest.mark.parametrize("state", STATES)
def test_verify_refuses_before_reading_or_recomputing(rig, monkeypatch, state):
    root, base = rig
    out = CLI.run(root, base)
    pin = {"run": out["run"], "run_json_sha256": out["run_json_sha256"]}
    bad = {"empty": {}, "other_sha": dict(pin, run_json_sha256="0" * 64)}
    monkeypatch.setattr(VF, "ANCHOR", bad.get(state, pin))
    d = root / out["run"]
    rj, meta = d / "run.json", json.loads((d / "run.json").read_bytes())
    more = meta["files"] | {"x": ""}  # 목록 밖 파일 하나 더
    edit = {"status": {"status": "FAILED"}, "extra": {"files": more}}
    if state in edit:  # 고정값 대조보다 먼저 내용에서 거절
        rj.write_bytes(CLI._dump(meta | edit[state]))
    if state in ("link", "dirlink"):  # 같은 바이트를 옮기고 연결
        x = d / "weeks.json" if state == "link" else d
        x.rename(to := root.parent / state)
        x.symlink_to(to)
    if state in ("two", "att"):  # 두 번째 폴더 · 실패 시도 기록(성공한 실행은 안 남김)
        (root / "x").mkdir() if state == "two" else (root / CLI.ATT).touch()
    root = root.parent / "missing" if state == "no_root" else root
    for name in ("load", "rebuild", "recompute"):
        monkeypatch.setattr(VF, name, lambda *a, **k: pytest.fail("다시 계산 금지"))
    assert CLI.main(["verify"], root=root, base=base) == 2
    if state == "no_root":
        assert not root.exists()
        return
    (rec,) = _records(root)["CHECK_REQUIRED"]
    why = {"two": "하나가 아님", "att": "실패 시도", "status": "기록 이상"}
    why |= {"extra": "기록 이상", "link": "보통 파일", "dirlink": "보통 파일"}
    assert (rec["weeks"], rec["problems"]) == (None, [])
    assert why.get(state, "고정값") in rec["error"]


def test_guards_identity_aggregate_b_ledger_and_want(src, rig, monkeypatch):
    root, base = rig
    real = CP.sales
    monkeypatch.setattr(CP, "sales", lambda r: (lambda sl, fr: (sl[:-1], fr))(*real(r)))
    with pytest.raises(CP.CheckRequired, match="매도별 대조 합"):
        CP.compute(cp_src(src))
    monkeypatch.setattr(CP, "sales", real)
    for edit, why in (
        (lambda x: x["table"]["hold"].update(mdd="0"), "낙폭 나눔|보유"),
        (lambda x: x.update(overlap={"pairs": [["a", "b", 1]], "weeks": 2}), "겹침"),
        (lambda x: x["table"]["grid"].update(trades="0"), "B 평균"),  # 계산 안 B 평균
    ):
        s = copy.deepcopy(src)
        edit(s["result04"])
        with pytest.raises(CP.CheckRequired, match=why):
            CP.compute(cp_src(s))
    real = VF.counts  # 독립 손익 전 수가 다르면 손익 계산 전에 멈춤
    monkeypatch.setattr(VF, "counts", lambda w: {**real(w), "first_buys": 299})
    monkeypatch.setattr(CP, "compute", lambda *a: pytest.fail("손익 계산 금지"))
    with pytest.raises(CP.CheckRequired, match="독립 손익 전 수"):
        CLI.count(base)
    monkeypatch.setattr(CLI, "WANT", {**CLI.WANT, "cells": 1229})
    with pytest.raises(CP.CheckRequired, match="count.cells"):
        CLI.prepare(base)
    s = copy.deepcopy(src)
    _g(s, 1)["days"][9]["value"] = "1.000"  # 체결 밖 칸 → 검산 쪽 B 재현이 먼저 멈춤
    monkeypatch.setattr(CP, "read_inputs", lambda base, db=None: cp_src(s))
    monkeypatch.setattr(VF, "load", lambda base, db=None: copy.deepcopy(s))
    with pytest.raises(VF.VerifyStop, match="B 독립 재현"):
        CLI.prepare(base)


def test_flip_note_first_same_text_and_checked_apart_from_run_side(rig, monkeypatch):
    root, base = rig
    s = records(tuple(FLIP))
    rows, res = CP.compute(cp_src(s))
    vrows, vres, _ = VF.recompute(copy.deepcopy(s))
    assert VF.diff_tree(norm([rows, res]), norm([vrows, vres]), "flip") == []
    ld, fp = res["lead"], CLI.first_page(res)
    assert (ld["sign"], ld["clean_sign"], ld["note"]) == (-1, 1, True)
    assert fp["lead"][0].startswith("순서 미확인이 없던 26주만")
    assert VF.first_page(vres) == fp
    assert VF.report_md(vres, vrows, fp) == CLI.report_md(res, rows, fp)
    for r in rows + vrows:  # 미연결 표시가 없으면 두 쪽 모두 '—' 한 줄
        r["unlinked"] = []
    assert VF.report_md(vres, vrows, fp) == CLI.report_md(res, rows, fp)
    monkeypatch.setattr(CP, "read_inputs", lambda base, db=None: cp_src(s))
    monkeypatch.setattr(VF, "load", lambda base, db=None: copy.deepcopy(s))
    real = CLI._lead
    monkeypatch.setattr(CLI, "_lead", lambda res: real(res)[1:])  # 필수 첫 문장 뺌
    _run(root, base, monkeypatch)
    with pytest.raises(CP.CheckRequired, match="불일치"):
        CLI.verify(root, base)
    (rec,) = _records(root)["MISMATCH"]
    assert "report.md 가 검산 쪽에서 다시 그린 글과 다름" in rec["problems"]
    assert any(p.startswith("result.first_page.lead") for p in rec["problems"])


def test_ac1_first_buy_and_b_record_guards_direct(src):
    r = copy.deepcopy(src["weeks04"]["rows"][3])  # 매수만 한 주
    g = r["choices"]["grid"]
    a = CP.split_hold(g["plan"], r["bars"])
    assert g["group"] == "buy_only" and CP.ac1(r, a) == []
    w = {**r, "grid": g}
    g["days"][9]["cash"] = "1.000"
    assert CP.ac1(r, a) == [f"AC1 매도 없는 주 일별 현금 · 수량 · 평가액 다름 {r['j']}"]
    with pytest.raises(VF.VerifyStop, match="AC1 매도 없는 주"):
        VF.one(w)
    f = next(f for d in g["days"] for f in d["fills"])
    f[7] = CP.money(D(f[7]) + 1)
    assert f"AC1 첫 매수가 A · B 에서 다름 {r['j']}" in CP.ac1(r, a)
    with pytest.raises(VF.VerifyStop, match="AC1 첫 매수"):
        VF.one(w)
    s = copy.deepcopy(src)
    g = s["weeks04"]["rows"][3]["choices"]["grid"]
    next(f for d in g["days"] for f in d["fills"])[5] -= 5  # 첫 매수 가격만 다름
    assert CP.count_first_buys(cp_src(s)) == 299
    weeks = [{**x, "grid": x["choices"]["grid"]} for x in s["weeks04"]["rows"]]
    assert VF.counts(weeks)["first_buys"] == 299


@pytest.mark.parametrize("what", ["realized", "range", "trades", "unknown", "twice"])
def test_b_record_contract_each_field(src, what):
    s = copy.deepcopy(src)
    g = s["weeks04"]["rows"][1]["choices"]["grid"]
    day, f = next((d, f) for d in g["days"] for f in d["fills"] if f[0] == "sell")
    want = f"B 체결 기록 형식 {s['weeks04']['rows'][1]['j']}"
    if what == "realized":
        f[8] = CP.money(D(f[8]) + 1)
    elif what == "range":  # 금액 · 실현은 맞춰도 그날 고가 위 체결가
        cost = D(f[7]) - D(f[8])
        bar = next(b for b in s["weeks04"]["rows"][1]["bars"] if b[0] == day["day"])
        f[5] = bar[2] + 5
        f[7] = CP.money(f[6] * D(f[5]) * D("0.998"))
        f[8] = CP.money(D(f[7]) - cost)
    elif what == "trades":
        g["trades"] += 1
        want = "B 집단 · 매매 횟수 다름"
    elif what == "twice":  # 같은 차수 매수 두 번(교대 깨짐 · 매매 횟수는 맞춤)
        d0 = next(d for d in g["days"] if d["fills"])
        d0["fills"].insert(0, copy.deepcopy(d0["fills"][0]))
        g["trades"] += 1
    else:
        s["weeks04"]["rows"][0]["choices"]["grid"]["unknown"] = 1
        want = "POC8-04 집단 · 미확인 주 수 다름"
    assert any(x.startswith(want) for x in CP.check_inputs(cp_src(s)))
