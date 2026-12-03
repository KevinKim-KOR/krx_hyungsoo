"""연구 기록 엄격 읽기 — AC1 대조가 읽는 기록 전부(우리 · 기준 주 기록 · 성과 행)를 한 곳에서(검증자 r1 F1 · r2 F2).

```text
1단계 형식표  schema.py — 모든 깊이의 칸 목록 · 형식(참거짓 ≠ 정수 ≠ 소수 · 글자 · 날짜) · 목록 길이 · 정해진 값
              (실행이 쓴 기록 실측 그대로 · `fit` · 예외를 내지 않음 — 어떤 손상이든 그 주의 어긋남 문장)
2단계 연결    형식표를 통과한 기록만: 자리 상태와 사유(대안 결측 전용 모양은 대안에서만) · 상태 ↔ 자리 가격 ·
              수익 · d = 자리 가격 · g = 하락폭 차 · 현금 자리 수 · 빈칸 사유(쪽 · 자리 · 순서) · 짝(순위 · 차이 ·
              80% · 교체 규칙) · 변동성 반영 목록 · 바뀜 · 창 · 시차 날짜 · 순위 목록 · 후보 상세 키
목록          주 · 성과 행 목록의 겹침 · 순서는 crosscheck 가 본다(신호일 엄격 증가)
범위 밖       시세가 있어야 정해지는 값(하락폭 경로 · 공통 유효 ↔ 수익만 · KODEX · 일간 변동성 · 1개월 수익)은
              독립 검산(verify) 몫 — AC1 일치만으로 기록 전체가 맞다고 보지 않는다(verify 일치가 함께 필요)
쓰는 곳       실행 쪽 evaluate · study · POC7-05 weeks.week_record(잠근 코드 · 바꾸지 않음) — 실행이 쓴 모든 기록이
              통과함을 시험이 확인한다
```
"""

from __future__ import annotations

from fractions import Fraction
from typing import Any, Optional

from app.candidate_volatility.protocol import DAILY_SHARE, KEYS, N_PICK, OFFICIAL, TAU
from app.candidate_volatility.schema import (  # noqa: F401 — 대조 쪽이 함께 씀
    DATE,
    LAG_NAMES,
    ORDER_KEEP,
    REF_KEYS,
    REF_ROW,
    REF_WEEK,
    ROW,
    SLOT,
    TOL,
    WEEK,
    fit,
    near,
    real,
    whole,
)


def own_ret(slots: Any, cost: float) -> Optional[float]:
    """자리 세 개의 묶음 수익(POC7-03 `study.basket` 의 식 · 현금 = 0 · 가격이 없는 자리 = None)."""
    vals = []
    for sl in slots:
        if sl.get("value") == "CASH":
            vals.append(0.0)
        elif sl.get("entry_px") is None or sl.get("exit_px") is None:
            return None
        else:
            vals.append(
                sl["exit_px"] * (1.0 - cost) / (sl["entry_px"] * (1.0 + cost)) - 1.0
            )
    return sum(vals) / len(vals) if vals else None


def _guard(fn: Any) -> Any:
    """2단계 연결 검사도 예외를 내지 않게(형식표를 통과한 기록만 들어오지만 한 겹 더)."""

    def run(*a: Any) -> list[str]:
        try:
            return fn(*a)
        except Exception as e:  # noqa: BLE001
            return [f"연결 검사 중 오류({type(e).__name__})"]

    return run


# ── 2단계 연결 · 자리 ───────────────────────────────────────────────────────
E1_WHY = ("NO_ROW_E1", "NOT_EXEC_E1")
E2_WHY = ("NO_ROW_E2", "SEG_BREAK", "NOT_EXEC_E2")


def slot_shape(sl: Any, alt: bool, path: str) -> list[str]:
    """자리 한 칸 — 형식표 + 모양 넷의 상태 · 사유 · 가격(대안 결측 전용 모양은 대안에서만)."""
    got = fit(sl, SLOT, path)
    if got:
        return got
    en, ex, why = sl["entry"], sl["exit"], sl["why"]
    px = "entry_px" in sl and sl["entry_px"] > 0 and sl["exit_px"] > 0
    if "value" in sl:
        ok = sl["value"] == "CASH" and ex is None
        ok = ok and (
            (en == "CASH" and why == "NO_TRADE_E1")
            or (alt and en == "UNKNOWN" and why in E1_WHY)
        )
    elif "ref_date" in sl:
        ok = alt and en == "OK" and ex == "REFERENCE" and why in E2_WHY and px
    elif "entry_px" in sl:
        ok = en == "OK" and ex == "OK" and why is None and px
    else:
        ok = (en == "UNKNOWN" and ex is None and why in E1_WHY and not alt) or (
            en == "OK" and ex == "UNKNOWN" and why in E2_WHY
        )
    return [] if ok else [f"{path}: 자리 상태 · 사유 · 가격"]


CHANGE_WHY = ("가격 행 없음", "가격 구간 바뀜", "가격 값 없음")  # POC7-05 weeks._change


def _copies(lists: Any, path: str) -> list[str]:
    """같은 종목 자리 사본은 같아야 함 — 자리는 종목 · 주 · 결측 처리로만 정해진다(POC7-03 study.slot)."""
    seen: dict = {}
    for sl in lists:
        for s in sl:
            if seen.setdefault(s["code"], s) != s:
                return [f"{path}: 같은 종목 자리 사본이 다름({s['code']})"]
    return []


def _alt_of(b: dict, a: dict) -> bool:
    """대안 결측 자리 = 기본 자리에서 정해진 변환만(편입 미확인 → 현금 · 청산 미확인 → 그대로 또는 참고 평가액)."""
    if b["entry"] == "UNKNOWN":
        return a == {**b, "value": "CASH"}
    if b["entry"] == "OK" and b["exit"] == "UNKNOWN":
        return a == b or (
            {k: a.get(k) for k in ("code", "entry", "why")}
            == {k: b[k] for k in ("code", "entry", "why")}
            and a.get("exit") == "REFERENCE"
        )
    return a == b


def _keys_agree(per: dict, keys: tuple, sides: tuple, path: str) -> list[str]:
    """한 범위의 결측 처리 키 사이 — 비용만 다른 키는 상태 · 자리 · 현금 · 빈칸이 같고, 대안은 정해진 변환만."""
    b = per["base"]
    same_fields = ("status", "same", *sides, "cash_base", "cash_vol", "dd_gaps")
    for k in keys:
        if k == "alt" or k == "base":
            continue
        if any(per[k].get(f) != b.get(f) for f in same_fields):
            return [f"{path}: 비용만 다른 결측 처리({k})가 기본과 다름"]
    a = per["alt"]
    if (a["status"] == "FEW") != (b["status"] == "FEW") or (
        b["status"] != "FEW"
        and (
            a["same"] is not b["same"]
            or not all(_alt_of(x, y) for sd in sides for x, y in zip(b[sd], a[sd]))
        )
    ):
        return [f"{path}: 대안 결측 자리가 기본 자리의 변환과 다름"]
    return []


def _gaps(e: dict, path: str) -> list[str]:
    """수익만 산출 — 빈칸 사유 = 하락폭이 빈 쪽의 가격 있는 자리마다 한 줄(쪽 · 자리 순서 · 겹침 없음)."""
    gaps = e["dd_gaps"]
    order = {
        (side, sl["code"]): (n, i)
        for n, side in enumerate(("base", "vol"))
        for i, sl in enumerate(e[f"slots_{side}"])
        if "entry_px" in sl
    }
    keys = [(h[0], h[1]) for h in gaps]
    if (
        not gaps
        or len(set(keys)) != len(keys)
        or any(k not in order for k in keys)
        or [order[k] for k in keys] != sorted(order[k] for k in keys)
        or {h[0] for h in gaps} != {s for s in ("base", "vol") if e[f"dd_{s}"] is None}
    ):
        return [f"{path}.dd_gaps: 자리 · 순서 · 쪽이 맞지 않음"]
    return []


def _perf(e: dict, rstat: str, key: str, path: str) -> list[str]:
    """한 결측 처리의 성과 칸(형식표 통과 뒤) — 자리 · 상태 ↔ 자리 가격 · 수익 · d · g · 현금 수 · 빈칸 사유."""
    st = e["status"]
    if (st == "FEW") != (rstat == "FEW"):
        return [f"{path}: 범위 상태와 맞지 않음({st})"]
    if st == "FEW":
        return []
    cost, alt = KEYS[key]
    bad = []
    for side in ("slots_base", "slots_vol"):
        for i, s in enumerate(e[side]):
            bad += slot_shape(s, alt, f"{path}.{side}[{i}]")
    bad += _copies((e["slots_base"], e["slots_vol"]), path)
    if bad:
        return bad
    codes = [{s["code"] for s in e[k]} for k in ("slots_base", "slots_vol")]
    if e["same"] is not (codes[0] == codes[1]):
        bad.append(f"{path}.same: 자리 종목과 맞지 않음")
    elif e["same"] and e["slots_vol"] != e["slots_base"]:
        bad.append(f"{path}: 같은 묶음인데 두 쪽 자리가 다름")
    rb, rv = own_ret(e["slots_base"], cost), own_ret(e["slots_vol"], cost)
    if st == "INVALID":
        if rb is not None and rv is not None:
            bad.append(f"{path}: 평가 불가인데 두 묶음 자리 가격이 모두 있음")
        return bad
    if rb is None or rv is None:
        return bad + [f"{path}: 평가됨인데 자리 가격이 빠짐"]
    if not (
        near(e["ret_base"], rb)
        and near(e["ret_vol"], rv)
        and near(e["d"], 0.0 if e["same"] else rv - rb)
    ):
        bad.append(f"{path}: 수익 · d 가 자리 가격과 맞지 않음")
    for side in ("base", "vol"):
        n = sum(1 for s in e[f"slots_{side}"] if s.get("value") == "CASH")
        if e[f"cash_{side}"] != n:
            bad.append(f"{path}.cash_{side}: 현금 자리 수와 맞지 않음")
    if e["same"] and not near(e["ret_vol"], e["ret_base"]):
        bad.append(f"{path}: 같은 묶음인데 두 쪽 수익이 다름")
    da, dv = e["dd_base"], e["dd_vol"]
    if any(
        d is not None and not (max(0.0, -r) - TOL <= d < 1.0)
        for d, r in ((da, rb), (dv, rv))
    ):  # 마지막 평가 가치 = 1 + 수익 → 하락폭 ≥ 손실 · 가격 > 0 → 하락폭 < 1
        bad.append(f"{path}: 하락폭이 수익과 맞지 않음")
    elif st == "OK":
        if not near(e["g"], 0.0 if e["same"] else da - dv) or (
            e["same"] and not near(da, dv)
        ):
            bad.append(f"{path}.g: 하락폭 차와 맞지 않음")
    elif da is not None and dv is not None:
        bad.append(f"{path}: 수익만 산출인데 하락폭이 모두 있음")
    else:
        bad += _gaps(e, path)
    return bad


@_guard
def row_shape(x: Any) -> list[str]:
    """우리 쪽 성과 행 한 주 — 형식표(모든 깊이) → 범위 · 결측 처리 · 자리 · 빈칸 사유 연결."""
    got = fit(x, ROW, "행")
    if got:
        return got
    bad: list[str] = []
    for r in sorted(x["ranges"]):
        g = x["ranges"][r]
        st, tb, tv = g["status"], g["turn_base"], g["turn_vol"]
        if (
            (g["changed"] is None) != (st == "FEW")
            or not all(v is None or 0 <= v <= N_PICK for v in (tb, tv))
            or (tb is None) != (tv is None)
            or (st == "FEW" and tb is not None)
        ):
            bad.append(f"{r}: 범위 상태 · 바뀜 · 교체가 맞지 않음")
            continue
        got = []
        for key in KEYS:
            got += _perf(g[key], st, key, f"{r}.{key}")
        bad += got or _keys_agree(g, tuple(KEYS), ("slots_base", "slots_vol"), r)
    return bad


def _pair(p: dict, k: int, g: dict, path: str) -> list[str]:
    base, ob = g["base"], g["order_base"]
    if p["base"] != base[k] or p["rank"] != k + 1:
        return [f"{path}: 짝 기존 후보 · 순위"]
    if p["alt"] is None:
        ok = p["swap"] is False
        return [] if ok else [f"{path}: 짝 없음인데 교체"]
    ns, npx, nc = p["n_sched"], p["n_price"], p["n_common"]
    ar = p["alt_rank"]
    if not (
        p["alt"] not in base
        and N_PICK < ar <= g["n_comp"]
        and (ob[ar - 1] == p["alt"] if ar <= len(ob) else p["alt"] not in ob)
        and p["alt"] not in [m[0] for m in g["missing"]]
        and 0 <= nc <= npx <= ns
        and abs(p["gap"] - abs(p["ret_base"] - p["ret_alt"])) <= TOL
        and p["gap"] <= float(TAU) + TOL
    ):
        return [f"{path}: 짝 차이 · 순위 · 날짜 수"]
    enough = nc > 0 and nc * DAILY_SHARE.denominator >= DAILY_SHARE.numerator * ns
    sb, sa, why = p["sd_base"], p["sd_alt"], p["why"]
    ok = p["enough"] is enough and p["swap"] is (why == "LOWER")
    if enough:
        ok = ok and sb is not None and sa is not None
        ok = ok and (
            (why == "LOWER" and sa <= sb)
            or (why == "HIGHER" and sa >= sb)
            or (why == "EQUAL" and sa == sb)
        )
    else:
        ok = ok and why == "SHORT" and sb is None and sa is None
    return [] if ok else [f"{path}: 짝 자료 기준 · 교체 규칙"]


def _pct(rank: int, n: int) -> Fraction:
    return 1 - Fraction(rank - 1, n - 1)


def _picks(w: dict, g: dict, path: str) -> list[str]:
    """후보 상세 ↔ 주 기록 — 순위 범위 · 겹침 · 시차 수 = 주 시차 수 · 개선값 = 순위 백분위 차(분수 다시 계산) ·
    변화는 값과 사유 중 하나만(POC7-05 weeks._detail · score.rank_pct)."""
    n_pop, ranks = w["n_pop"], []
    for c, d in sorted(g["picks"].items()):
        ranks.append(d["rank"])
        if not (2 <= n_pop and 1 <= d["rank"] <= n_pop):
            return [f"{path}.picks.{c}: 순위 범위"]
        for k in LAG_NAMES:
            lag, wl = d["lags"][k], w["lags"][k]
            ch = lag["change"]
            if not (
                lag["n"] == wl["n"]
                and 2 <= lag["n"]
                and 1 <= lag["rank"] <= lag["n"]
                and lag["imp"]
                == float(_pct(d["rank"], n_pop) - _pct(lag["rank"], lag["n"]))
                and (ch["value"] is None) != (ch["why"] is None)
                and (ch["why"] is None or ch["why"] in CHANGE_WHY)
            ):
                return [f"{path}.picks.{c}.lags.{k}: 시차 수 · 순위 · 개선값 · 변화"]
    return [] if len(set(ranks)) == len(ranks) else [f"{path}.picks: 순위 겹침"]


def _range_week(g: dict, path: str, ours: bool, w: dict) -> list[str]:
    base, nr, nc = g["base"], g["n_range"], g["n_comp"]
    miss = [m[0] for m in g["missing"]]
    if not (0 <= nc <= nr and len(miss) == nr - nc and len(set(miss)) == len(miss)):
        return [f"{path}: 범위 · 비교 가능 · 빠진 후보 수"]
    if g["status"] == "FEW":
        return [] if nc < N_PICK else [f"{path}: 선정 부족인데 비교 가능 3 이상"]
    ob, picks = g["order_base"], g["picks"]
    if (
        nc < N_PICK
        or len(set(base)) != N_PICK
        or ob[:N_PICK] != base
        or len(set(ob)) != len(ob)
        or len(ob) != min(ORDER_KEEP, nc)
        or set(miss) & set(ob)
        or not set(base) <= set(picks)
        or (ours and set(picks) != set(base))
    ):
        return [f"{path}: 기존 후보 · 순위 앞부분 · 후보 상세"]
    got = _picks(w, g, path)
    if got:
        return got
    # 기준(POC7-05 식 하나) — 실험식 수 · 후보 · 순위 앞부분 · 점수 대상 · 점수 항목
    if not ours and len(g["exp"]) != 1:
        return [f"{path}: 기준 실험식 수가 하나 아님"]
    if not ours:
        (cid, exp), oe, sc = *g["exp"].items(), g["order_exp"], g["scores"]
        k = cid.rsplit("_k", 1)[-1]
        ok = len(set(exp)) == N_PICK and set(picks) == set(base) | set(exp)
        ok = (
            ok and oe[:N_PICK] == exp and len(set(oe)) == len(oe) == min(ORDER_KEEP, nc)
        )
        ok = ok and set(sc) == set(oe) | set(picks)
        ok = ok and all(  # 실험식 순위 = 점수 합계 내림차순(같으면 1개월 · 종목코드)
            sc[a]["total"] >= sc[b]["total"] for a, b in zip(oe, oe[1:])
        )
        wt = float(cid[1:].split("_k")[0])
        ok = ok and all(
            set(v["items"]) == {"month", f"rank_up_{k}"}
            and all(0.0 <= x <= 1.0 for x in v["items"].values())
            and abs(
                v["total"]
                - ((1 - wt) * v["items"]["month"] + wt * v["items"][f"rank_up_{k}"])
            )
            <= TOL
            for v in sc.values()
        )
        return [] if ok else [f"{path}: 기준 실험식 후보 · 순위 · 점수"]
    vol = g["vol"]
    bad = []
    for k, p in enumerate(vol["pairs"]):
        bad += _pair(p, k, g, f"{path}.vol.pairs[{k}]")
    if bad:
        return bad
    prs = vol["pairs"]
    alts = [p["alt"] for p in prs if p["alt"] is not None]
    want = [p["alt"] if p["swap"] else p["base"] for p in prs]
    if (
        len(set(alts)) != len(alts)
        or vol["picks"] != want
        or vol["changed"] is not (set(want) != set(base))
        or any(
            p["alt"] is not None and picks[p["base"]]["ret"] != p["ret_base"]
            for p in prs
        )
    ):
        return [f"{path}.vol: 목록 · 바뀜 · 짝 겹침 · 기존 수익"]
    return []


def _week(w: Any, spans: Any, spec: Any, ours: bool) -> list[str]:
    got = fit(w, spec, "주")
    if got:
        return got
    s, st = w["signal"], w["status"]
    if w["span"] not in spans or (w["sub"] is not None and w["span"] != OFFICIAL):
        return ["주 구간 · 하위 기간"]
    if (w["entry"] is not None and w["entry"] <= s) or (
        w["exit"] is not None and (w["entry"] is None or w["exit"] <= w["entry"])
    ):
        return ["주 편입 · 청산 날짜"]
    if st != "LAG_SHORT":
        lag = [w["lags"][k]["date"] for k in reversed(LAG_NAMES)]  # 4 → 2 → 1주 전
        if not (
            w["window"][1] == s
            and w["window"][0] < s
            and lag == sorted(set(lag))
            and lag[-1] < s
        ):
            return ["주 창 · 시차 날짜"]
    if st == "OK":
        rg = w["ranges"]
        if (w["median_positive"] is None) != (w["n_positive"] == 0) or (
            any(w["lags"][k]["n"] is None for k in LAG_NAMES)
            and any(g["status"] == "OK" for g in rg.values())
        ):
            return ["주 중앙값 · 시차 수가 범위와 맞지 않음"]
    bad: list[str] = []
    for r in sorted(w["ranges"]):
        bad += _range_week(w["ranges"][r], r, ours, w)
    if not bad and ours:
        ns = {
            p["n_sched"]
            for g in w["ranges"].values()
            if g["status"] == "OK"
            for p in g["vol"]["pairs"]
            if p["alt"] is not None
        }
        if len(ns) > 1:
            bad.append("주 짝의 예정 일간 날짜 수가 서로 다름")
    return bad


@_guard
def week_shape(w: Any, spans: Any) -> list[str]:
    """우리 쪽 주 기록 한 주 — 형식표(모든 깊이) → 날짜 · 범위 · 짝 · 변동성 반영 목록 연결."""
    return _week(w, spans, WEEK, True)


@_guard
def ref_week_shape(rw: Any, spans: Any) -> list[str]:
    """기준 주 기록 한 주 — 형식표(실험식 하나 · 점수 포함) → 날짜 · 범위 · 후보 상세 키."""
    return _week(rw, spans, REF_WEEK, False)


@_guard
def ref_row_shape(rx: Any) -> list[str]:
    """기준 성과 행 한 주 — 형식표 → 자리 · 상태 ↔ 자리 가격(실험식 쪽 포함)."""
    got = fit(rx, REF_ROW, "기준 행")
    if got:
        return got
    bad = []
    for r, per in sorted(rx["ranges"].items()):
        for key in REF_KEYS:
            e, cost, alt = per[key], *KEYS[key]
            path = f"{r}.{key}"
            if e["status"] == "FEW":
                continue
            for side in ("slots_base", "slots_exp"):
                for i, s in enumerate(e[side]):
                    bad += slot_shape(s, alt, f"{path}.{side}[{i}]")
            bad += _copies((e["slots_base"], e["slots_exp"]), path)
            if bad:
                return bad
            rb, re_ = own_ret(e["slots_base"], cost), own_ret(e["slots_exp"], cost)
            codes = [{s["code"] for s in e[k]} for k in ("slots_base", "slots_exp")]
            if e["same"] is not (codes[0] == codes[1]):
                bad.append(f"{path}.same: 기준 자리 종목과 맞지 않음")
            elif e["status"] == "INVALID":
                if rb is not None and re_ is not None:
                    bad.append(
                        f"{path}: 기준 평가 안 됨인데 두 묶음 자리 가격이 모두 있음"
                    )
            elif (
                rb is None
                or re_ is None
                or not (
                    near(e["ret_base"], rb)
                    and near(e["ret_exp"], re_)
                    and near(e["d"], 0.0 if e["same"] else re_ - rb)
                )
            ):
                bad.append(f"{path}: 기준 상태 · 수익이 자리 가격과 맞지 않음")
        if not bad:
            bad += _keys_agree(per, REF_KEYS, ("slots_base", "slots_exp"), f"기준 {r}")
    return bad
