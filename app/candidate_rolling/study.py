"""주 기록 · 네 묶음 평가 · 재선택 · 비교 요약 · 판정 — PLAN V1 §0-2 · §3.

```text
주 기록   POC7-05 weeks.build_weeks(식 = w0.25 · 0.5 · 0.75 × k4) — 후보 자격 · 순위 · 공통 후보군 같음
묶음      POC7-03 study.basket(종목코드 순 · 기본 / 대안 결측 · 20bp / 40bp) · KODEX 200 같은 날
결과      주마다 기본 규칙 Δ(그 비중 − 1개월 순위 · 같은 종목 집합 = 0) → 창(window.choose)
행        확인 구간 주마다 다섯 방식(1개월 · 세 비중 · 재선택) 수익 · 자리 · 고른 식
요약      비교마다 POC7-05 행 모양으로 바꿔 evaluate.summarize(평가 주 = 네 묶음 공통 · 쌍 집합 = 두 묶음)
판정      범위마다 두 비교(재선택 − 1개월 · 재선택 − 50:50) · 26주 = 재선택 ≠ 50:50 한 번 · 대안 결측도
```
"""

from __future__ import annotations

from typing import Any, Mapping, Optional, Sequence

from app.candidate_compare import population as PO
from app.candidate_compare import rules as RU
from app.candidate_compare import study as CS
from app.candidate_rolling import window as WN
from app.candidate_rolling.protocol import (
    BASE,
    COMBOS,
    COMPARISONS,
    DEFAULT,
    KEYS,
    METHODS,
    PAIRSET,
    RANGES,
    ROLL,
    VERDICTS,
    CheckRequired,
    Config,
)
from app.candidate_scoring import evaluate as EV
from app.candidate_scoring import weeks as WS
from app.candidate_scoring.protocol import DIFF_WEEKS_MIN


def build_weeks(data: PO.Data, cfg: Config) -> list[dict[str, Any]]:
    """기간 안 모든 신호 주 기록(선정까지 · 가격 평가 없음)."""
    return WS.build_weeks(data, cfg.scoring(), {s: COMBOS for s in cfg.spans})


def picks(rg: Mapping[str, Any]) -> dict[str, list[str]]:
    return {BASE: list(rg["base"]), **{c: list(rg["exp"][c]) for c in COMBOS}}


def evaluate(data: PO.Data, weeks: Sequence[dict[str, Any]]) -> dict[str, dict]:
    """주 OK 인 신호 주마다 범위 · 결측 처리마다 네 묶음 — {신호일: {범위: {status, picks, key: {ret, slots, kodex}}}}."""
    pos = {d: i for i, d in enumerate(data.axis)}
    out: dict[str, dict] = {}
    for w in weeks:
        if w["status"] != "OK":
            continue
        e1, e2 = pos[w["entry"]], pos[w["exit"]]
        cache: dict = {}
        per: dict[str, Any] = {}
        for r in RANGES:
            rg = w["ranges"][r]
            if rg["status"] != "OK":
                per[r] = {"status": rg["status"]}
                continue
            pk = picks(rg)
            ev: dict[str, Any] = {"status": "OK", "picks": pk}
            for key, (cost, alt) in KEYS.items():
                rets, slots = {}, {}
                for m, codes in pk.items():
                    ck = (tuple(sorted(codes)), cost, alt)
                    if ck not in cache:
                        cache[ck] = CS.basket(data, list(ck[0]), e1, e2, cost, alt)
                    rets[m], slots[m] = cache[ck]["ret"], cache[ck]["slots"]
                ev[key] = {
                    "ret": rets,
                    "slots": slots,
                    "kodex": CS.kodex(data, e1, e2, cost),
                }
            if ev["base"]["ret"].keys() != ev["cost40"]["ret"].keys() or any(
                (ev["base"]["ret"][m] is None) != (ev["cost40"]["ret"][m] is None)
                for m in METHODS
            ):  # 판정 M4 — 40bp 는 기본과 같은 주(비용은 평가 가능 여부를 바꾸지 않음)
                raise CheckRequired(f"{w['signal']} {r} 40bp 평가 주가 기본과 다름")
            per[r] = ev
        out[w["signal"]] = per
    return out


def diff(a: Sequence[str], b: Sequence[str], ra: float, rb: float) -> float:
    """같은 종목 집합이면 0(순서만 다른 경우 포함 · POC7-05 와 같은 규칙)."""
    return 0.0 if set(a) == set(b) else ra - rb


def _all(ev: Mapping[str, Any], key: str) -> bool:
    return all(ev[key]["ret"][m] is not None for m in METHODS)


def results(
    weeks: Sequence[dict[str, Any]], evals: Mapping[str, dict]
) -> dict[str, dict]:
    """창에 쓰는 주별 결과(기본 결측 · 20bp) — USED 면 범위 · 비중마다 Δ."""
    out: dict[str, dict] = {}
    for w in weeks:
        s = w["signal"]
        if w["status"] == "IMMATURE":
            out[s] = {"state": "IMMATURE"}
            continue
        if w["status"] != "OK":
            out[s] = {"state": "WEEK"}
            continue
        per = evals[s]
        if any(per[r]["status"] != "OK" for r in RANGES):
            out[s] = {"state": "FEW"}
            continue
        if not all(_all(per[r], "base") for r in RANGES):
            out[s] = {"state": "PRICE"}
            continue
        d = {}
        for r in RANGES:
            pk, ret = per[r]["picks"], per[r]["base"]["ret"]
            d[r] = {c: diff(pk[c], pk[BASE], ret[c], ret[BASE]) for c in COMBOS}
        out[s] = {"state": "USED", "d": d}
    return out


def choices(
    calendar: Sequence[str],
    weeks: Sequence[dict[str, Any]],
    res: Mapping[str, dict],
    cfg: Config,
    span: str,
) -> dict[str, dict]:
    """기간 span 의 신호 주마다 선택(달력 = 봉인 축 · 신호 주 규칙은 주 기록과 같음)."""
    ms = WN.metas(calendar)
    if [m["signal"] for m in ms if m["signal"] in res] != [
        w["signal"] for w in weeks if w["signal"] in res
    ]:
        raise CheckRequired("달력의 신호 주가 주 기록과 다름")
    return {
        w["signal"]: WN.choose(w["signal"], ms, res, cfg.window, cfg.min_valid)
        for w in weeks
        if w["span"] == span
    }


def rows(
    weeks: Sequence[dict[str, Any]],
    evals: Mapping[str, dict],
    ch: Mapping[str, dict],
    span: str = "confirm",
) -> list[dict[str, Any]]:
    """확인 구간 주마다 다섯 방식 — 재선택 = 그 주에 고른 식의 묶음."""
    out = []
    for w in weeks:
        if w["span"] != span:
            continue
        c = ch[w["signal"]]
        row: dict[str, Any] = {
            "signal": w["signal"],
            "sub": w["sub"],
            "status": w["status"],
            "chosen": c["chosen"],
            "default": c["default"],
            "ranges": {},
        }
        if w["status"] == "OK":
            for r in RANGES:
                ev = evals[w["signal"]][r]
                if ev["status"] != "OK":
                    row["ranges"][r] = {"status": ev["status"]}
                    continue
                g: dict[str, Any] = {
                    "status": "OK",
                    "picks": {**ev["picks"], ROLL: ev["picks"][c["chosen"]]},
                }
                for key in KEYS:
                    k = ev[key]
                    g[key] = {
                        "ret": {**k["ret"], ROLL: k["ret"][c["chosen"]]},
                        "slots": {**k["slots"], ROLL: k["slots"][c["chosen"]]},
                        "kodex": k["kodex"],
                        "all": _all(ev, key),
                    }
                row["ranges"][r] = g
        out.append(row)
    return out


def shaped(
    rs: Sequence[dict[str, Any]], a: str, b: str, key: str, pair: bool = False
) -> list[dict[str, Any]]:
    """비교 (a − b) 를 POC7-05 행 모양으로 — 평가 주 = 네 묶음 공통(pair = 두 묶음) · 교체 = 연속 선정 OK 주."""
    prev: dict[str, Optional[dict]] = {r: None for r in RANGES}
    out = []
    for x in rs:
        y: dict[str, Any] = {
            "signal": x["signal"],
            "sub": x["sub"],
            "status": x["status"],
            "ranges": {},
        }
        if x["status"] != "OK":
            prev = {r: None for r in RANGES}
            out.append(y)
            continue
        for r in RANGES:
            g = x["ranges"][r]
            if g["status"] != "OK":
                y["ranges"][r] = {
                    key: {"status": g["status"], "d": None},
                    "turn_base": None,
                    "turn_exp": None,
                }
                prev[r] = None
                continue
            pa, pb = g["picks"][a], g["picks"][b]
            k = g[key]
            ok = (
                k["ret"][a] is not None and k["ret"][b] is not None
                if pair
                else k["all"]
            )
            same = set(pa) == set(pb)
            e: dict[str, Any] = {
                "status": "OK" if ok else "INVALID",
                "same": same,
                "slots_base": k["slots"][b],
                "slots_exp": k["slots"][a],
                "ret_base": k["ret"][b] if ok else None,
                "ret_exp": k["ret"][a] if ok else None,
                "d": diff(pa, pb, k["ret"][a], k["ret"][b]) if ok else None,
            }
            if ok:
                e["kodex"] = k["kodex"]
            last = prev[r]
            tb = None if last is None else RU.changed_count(pb, last[b])
            te = None if last is None else RU.changed_count(pa, last[a])
            prev[r] = g["picks"]
            y["ranges"][r] = {key: e, "turn_base": tb, "turn_exp": te}
        out.append(y)
    return out


def summaries(rs: Sequence[dict[str, Any]]) -> dict[str, dict]:
    """범위 → 비교 → 결측 처리 → 요약(evaluate.summarize) · 쌍 집합(50:50 − 1개월 · POC7-05 주 집합)."""
    out: dict[str, dict] = {r: {} for r in RANGES}
    for name, (a, b) in COMPARISONS.items():
        for key in KEYS:
            sh = shaped(rs, a, b, key)
            for r in RANGES:
                out[r].setdefault(name, {})[key] = EV.summarize(sh, r, key)
    for key in KEYS:
        sh = shaped(rs, DEFAULT, BASE, key, pair=True)
        for r in RANGES:
            out[r].setdefault(PAIRSET, {})[key] = EV.summarize(sh, r, key)
    return out


def _cond(s: Mapping[str, Any]) -> dict[str, bool]:
    c = EV.conditions(dict(s))
    c.pop("diff_weeks")  # 26주 = 재선택 ≠ 50:50 한 번(판정 M5)
    return c


def _full(sm: Mapping[str, Any], key: str) -> dict[str, Any]:
    rb, rf = sm["roll_base"][key], sm["roll_fixed"][key]
    return {
        "data_ok": EV.data_ok(dict(rb)) and EV.data_ok(dict(rf)),
        "roll_base": _cond(rb),
        "roll_fixed": _cond(rf),
        "diff_weeks_fixed": rf["diff_weeks"] >= DIFF_WEEKS_MIN,
    }


def _all_ok(c: Mapping[str, Any]) -> bool:
    return (
        c["data_ok"]
        and all(c["roll_base"].values())
        and all(c["roll_fixed"].values())
        and c["diff_weeks_fixed"]
    )


def judge(sm: Mapping[str, Any]) -> dict[str, Any]:
    """범위 하나 — 자료 기준 → 두 비교 중 하나라도 Δ ≤ 0 → 연구 후보 조건(대안도) → 회고 설명."""
    base, alt = _full(sm, "base"), _full(sm, "alt")
    deltas = [sm["roll_base"]["base"]["delta"], sm["roll_fixed"]["base"]["delta"]]
    if not base["data_ok"]:
        code = "UNDECIDABLE"
    elif any(d is None or d <= 0 for d in deltas):
        code = "NOT_OBSERVED"
    elif _all_ok(base) and _all_ok(alt):
        code = "CANDIDATE"
    else:
        code = "RETRO"
    return {"code": code, "label": VERDICTS[code], "base": base, "alt": alt}


def selection_stats(ch: Mapping[str, dict], span_weeks: Sequence[str]) -> dict:
    """확인 구간 선택 — 비중별 주 수 · 기본값 주 수 · 동률로 정한 주 · 선택이 바뀐 횟수."""
    seq = [ch[s] for s in span_weeks]
    counts = {c: sum(1 for x in seq if x["chosen"] == c) for c in COMBOS}
    return {
        "weeks": len(seq),
        "chosen": counts,
        "default": sum(1 for x in seq if x["default"]),
        "tie_decided": sum(1 for x in seq if len(x["ties"]) > 1),
        "switches": sum(1 for a, b in zip(seq, seq[1:]) if a["chosen"] != b["chosen"]),
        "not_yet_weeks": [
            x["signal"] for x in seq if any(s["state"] == "NOT_YET" for s in x["slots"])
        ],
        "n_used_min": min((x["n_used"] for x in seq), default=None),
    }
