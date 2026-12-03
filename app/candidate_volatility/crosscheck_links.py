"""AC1 대조 ② 목록 · 연결 — 우리 주 기록 · 성과 행(모든 구간)과 기준 성과 행 ↔ 기준 주 기록(검증자 r2 F2 · 반박 검토).

```text
우리 목록  주 기록 엄격 모양 → 신호일 엄격 증가(겹침 · 순서) · 상태 순서(앞 시차 부족 = 맨 앞 · 결과 미성숙 · 청산일 없음 =
           맨 뒤 · 탐색 끝 경계 = 탐색 구간 끝) · 시차 날짜 = 목록 안 1 · 2 · 4칸 앞 신호 · 성과 행 목록 = 주 기록 목록
우리 연결  성과 행 ↔ 주 기록: 상태 · 기간 · 범위 상태 · 바뀜 · 자리 종목 순서 · 빈칸 · 참고 평가액 날짜 = 보유 기간
           교체 수 = 주 기록으로 다시 센 값(상태 · 범위가 맞은 행만 · 주마다 예외 = 그 주의 어긋남)
기준 연결  기준 성과 행 ↔ 기준 주 기록: 범위 상태 · 자리 종목(기존 3 · 실험식 3) · 참고 평가액 날짜 · 두 교체 다시 세기
분모       모든 구간 분모 · 짝 수를 우리 주 기록으로 다시 세어 잠금 · 기대값과 형식까지(빠짐 · 더함 · 상태 바뀜)
```
crosscheck.py 에서 나눔(KS-10 · 600줄 아래).
"""

from __future__ import annotations

from typing import Any, Optional

from app.candidate_volatility import shapes as SH
from app.candidate_volatility import study as ST
from app.candidate_volatility.protocol import KEYS, OFFICIAL, RANGES, Config
from app.entry_timing import weekly as WK
from app.entry_timing.protocol import dumps

SHAPE_ERRORS = (Exception,)
REF_KEYS = ("base", "alt", "cost40")


def _eq(a: Any, b: Any) -> bool:
    """값 · 형식이 모두 같다(참거짓 · 정수 · 소수가 서로 다르면 다름)."""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return set(a) == set(b) and all(_eq(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(_eq(x, y) for x, y in zip(a, b))
    return bool(a == b)


def _refs_in(e: dict, sides: tuple, w: dict) -> bool:
    """대안 참고 평가액 날짜 = 편입일 ~ 청산일(POC7-03 study._ref_close 가 e2 에서 e1 쪽으로 찾음)."""
    return all(
        w["entry"] <= sl["ref_date"] <= w["exit"]
        for sd in sides
        for sl in e[sd]
        if "ref_date" in sl
    )


def _link(x: dict, w: dict, bad: list[str]) -> tuple[int, bool]:
    """우리 성과 행 ↔ 우리 주 기록(잠금 해시로 묶임) — 상태 · 기간 · 범위 상태 · 바뀜 · 자리 종목 순서 · 빈칸 ·
    참고 평가액 날짜. 반환 = (칸 수, 상태 · 범위가 맞아 교체 대조를 이어 갈 수 있음)."""
    s, n = x["signal"], 2
    if x["status"] != w["status"] or not _eq(x["sub"], w["sub"]):
        bad.append(f"{s} 성과 행 상태 · 기간이 주 기록과 다름")
        return n, False
    ok = True
    for r, g in x["ranges"].items():
        a = w["ranges"][r]
        n += 1
        if g["status"] != a["status"]:
            bad.append(f"{s} {r} 성과 행 범위 상태가 주 기록과 다름")
            ok = False
            continue
        if g["status"] != "OK":
            continue
        vol = a["vol"]
        n += 1
        if g["changed"] is not vol["changed"]:
            bad.append(f"{s} {r} 성과 행 바뀜이 주 기록과 다름")
        for key in KEYS:
            e = g[key]
            n += 3
            if [sl["code"] for sl in e["slots_base"]] != a["base"] or [
                sl["code"] for sl in e["slots_vol"]
            ] != vol["picks"]:
                bad.append(f"{s} {r} {key} 성과 행 자리 종목이 주 기록과 다름")
            if e["status"] == "RET_ONLY" and not all(
                w["entry"] <= h[2] < w["exit"] for h in e["dd_gaps"]
            ):
                bad.append(f"{s} {r} {key} 빈칸 날짜가 보유 기간 밖")
            if e["status"] != "FEW" and not _refs_in(e, ("slots_base", "slots_vol"), w):
                bad.append(f"{s} {r} {key} 참고 평가액 날짜가 보유 기간 밖")
    return n, ok


def _turns(rowmap: dict, ws: list[dict], bad: list[str]) -> int:
    """교체 수 = 주 기록으로 다시 센 값(POC7-05 정의 · 연속 두 선정 OK 주 · 앞 주 목록에서 빠진 수)."""
    n, prev = 0, {r: None for r in RANGES}
    for w in ws:
        if w["status"] != "OK":
            prev = {r: None for r in RANGES}
            continue
        x = rowmap.get(w["signal"])
        for r in RANGES:
            a, p = w["ranges"][r], prev[r]
            ok = a["status"] == "OK"
            tb = len(set(p["base"]) - set(a["base"])) if ok and p else None
            tv = (
                len(set(p["vol"]["picks"]) - set(a["vol"]["picks"]))
                if ok and p
                else None
            )
            prev[r] = a if ok else None
            if x is None:
                continue
            n += 2
            try:
                g = x["ranges"][r]
                same = _eq(g["turn_base"], tb) and _eq(g["turn_vol"], tv)
            except SHAPE_ERRORS as e:
                bad.append(
                    f"{w['signal']} {r} 교체 수를 대조할 수 없음({type(e).__name__})"
                )
                continue
            if not same:
                bad.append(f"{w['signal']} {r} 교체 수가 주 기록으로 센 값과 다름")
    return n


def _exp(a: dict) -> list:
    return next(iter(a["exp"].values()))


def ref_link(rx: dict, rw: Optional[dict], s: str, bad: list[str]) -> int:
    """기준 성과 행 ↔ 기준 주 기록 — 상태 · 기간 · 범위 상태 · 자리 종목(기존 3 · 실험식 3) · 참고 평가액 날짜."""
    if rw is None:
        bad.append(f"{s} 기준 성과 행에 맞는 기준 주 기록 없음")
        return 1
    n = 1
    if rx["status"] != rw["status"] or not _eq(rx["sub"], rw["sub"]):
        bad.append(f"{s} 기준 성과 행 상태 · 기간이 기준 주 기록과 다름")
        return n
    for r, per in rx["ranges"].items():
        a = rw["ranges"][r]
        for key in REF_KEYS:
            e = per[key]
            n += 1
            if (e["status"] == "FEW") != (a["status"] == "FEW"):
                bad.append(f"{s} {r} {key} 기준 범위 상태가 기준 주 기록과 다름")
            elif e["status"] != "FEW" and (
                [sl["code"] for sl in e["slots_base"]] != a["base"]
                or [sl["code"] for sl in e["slots_exp"]] != _exp(a)
                or not _refs_in(e, ("slots_base", "slots_exp"), rw)
            ):
                bad.append(f"{s} {r} {key} 기준 자리 종목 · 날짜가 기준 주 기록과 다름")
    return n


def ref_turns(rowmap: dict, ws: list[dict], bad: list[str]) -> int:
    """기준 교체(기존식 · 실험식) = 기준 주 기록으로 다시 센 값(POC7-05 evaluate · 연속 두 선정 OK 주)."""
    n, prev = 0, {r: None for r in RANGES}
    for w in ws:
        if w["status"] != "OK":
            prev = {r: None for r in RANGES}
            continue
        x = rowmap.get(w["signal"])
        for r in RANGES:
            a, p = w["ranges"][r], prev[r]
            ok = a["status"] == "OK"
            tb = len(set(p["base"]) - set(a["base"])) if ok and p else None
            te = len(set(_exp(p)) - set(_exp(a))) if ok and p else None
            prev[r] = a if ok else None
            if x is not None:
                n += 2
                per = x["ranges"][r]
                if not (_eq(per["turn_base"], tb) and _eq(per["turn_exp"], te)):
                    bad.append(
                        f"{w['signal']} {r} 기준 교체가 기준 주 기록으로 센 값과 다름"
                    )
    return n


def _sequence(ws: list[dict], spans: Any, bad: list[str]) -> int:
    """주 목록 규칙(POC7-05 week_record 의 상태 순서) — 앞 시차 부족은 맨 앞에만 · 결과 미성숙 · 청산일 없음은
    맨 뒤에만 · 탐색 끝 경계는 탐색 구간 끝에만(청산일 ≥ 확인 시작) · 시차 날짜 = 목록 안 1 · 2 · 4칸 앞 신호 ·
    시차 후보 수 = 그 주의 전체 후보 수."""
    start, n = spans[OFFICIAL][0], 0
    sig = [w["signal"] for w in ws]
    at = {d: i for i, d in enumerate(sig)}
    seen_ok = imm = no_exit = False
    for i, w in enumerate(ws):
        st, s = w["status"], w["signal"]
        n += 1
        why = None
        if st == "LAG_SHORT" and seen_ok:
            why = "앞 시차 부족 주가 앞쪽 밖에 있음"
        elif imm and st != "IMMATURE" or no_exit and w["exit"] is not None:
            why = "결과 미성숙 · 청산일 없음 주 뒤에 다른 주"
        elif st == "BOUNDARY" and (w["span"] == OFFICIAL or w["exit"] < start):
            why = "탐색 끝 경계가 아닌 자리의 경계 주"
        elif st == "OK" and w["span"] != OFFICIAL and w["exit"] >= start:
            why = "청산일이 확인 구간에 닿는 탐색 주가 경계 주가 아님"
        elif "lags" in w:
            for k in ("1", "2", "4"):
                d, nk = w["lags"][k]["date"], w["lags"][k]["n"]
                j = i - int(k)
                if d >= sig[0] and (j < 0 or sig[j] != d) or d in at and at[d] != j:
                    why = "시차 날짜가 목록 앞 신호와 다름"
                elif (
                    d in at and "n_pop" in ws[at[d]] and not _eq(nk, ws[at[d]]["n_pop"])
                ):
                    why = "시차 후보 수가 그 주의 전체 후보 수와 다름"
        if why:
            bad.append(f"{s} 주 기록 목록 규칙: {why}")
        seen_ok = seen_ok or st != "LAG_SHORT"
        imm = imm or st == "IMMATURE"
        no_exit = no_exit or w["exit"] is None
    return n


def ours(
    weeks: list, rows: dict, spans: Any, bad: list[str], subs: Any = None
) -> tuple[int, dict, list]:
    """우리 쪽 — 주 기록 · 성과 행(모든 구간)을 엄격 모양으로 읽고 목록 · 연결 · 교체를 대조.

    반환: (대조한 칸 수, 확인 구간 성과 행(모양 통과) {신호: 행}, 확인 구간 주 기록(모양 통과))."""
    n = 0
    ws: dict[str, list] = {sp: [] for sp in spans}
    order: list[str] = []
    for i, w in enumerate(weeks):
        got = SH.week_shape(w, spans)
        n += 1
        if got:
            sig = w.get("signal") if isinstance(w, dict) else None
            bad.append(f"POC7-09 쪽 주 기록 {i + 1}번째({sig}) 모양이 다름({got[0]})")
            continue
        ws[w["span"]].append(w)
        order.append(w["signal"])
        if subs is not None and not _eq(
            w["sub"], WK.sub_of(w["signal"], subs) if w["span"] == OFFICIAL else None
        ):
            bad.append(f"{w['signal']} 주 기록 하위 기간이 설정과 다름")
    good_w = [w for sp in spans for w in ws[sp]]
    good_w.sort(key=lambda w: w["signal"])
    for a, b in zip(order, order[1:]):  # 날짜 순 · 겹침 없음(구간을 가로질러 · r2 F2)
        n += 1
        if not a < b:
            bad.append(f"POC7-09 쪽 주 기록 순서 · 겹침: {a} 다음 {b}")
    n += _sequence(good_w, spans, bad)
    good: dict = {}
    for sp in spans:
        xs, by_w = rows[sp], {w["signal"]: w for w in ws[sp]}
        n += 1
        got_x = [x.get("signal") if isinstance(x, dict) else None for x in xs]
        if got_x != [w["signal"] for w in ws[sp]]:  # 목록 그대로(겹침 · 순서까지)
            bad.append(f"{sp} 성과 행 목록이 주 기록과 다름")
        rowmap: dict = {}
        for x in xs:
            got = SH.row_shape(x)
            n += 1
            sig = x.get("signal") if isinstance(x, dict) else None
            if got:
                bad.append(f"{sig} POC7-09 쪽 성과 행 모양이 다름({got[0]})")
                continue
            if sig not in by_w or sig in rowmap:
                continue  # 목록 어긋남 · 겹침은 위 · 아래 목록 대조가 셈
            try:
                k, linked = _link(x, by_w[sig], bad)
                n += k
            except SHAPE_ERRORS as e:
                bad.append(
                    f"{sig} 성과 행 ↔ 주 기록 연결을 대조할 수 없음({type(e).__name__})"
                )
                linked = False
            # 상태 · 범위가 주 기록과 다른 행은 교체 대조에 넣지 않음(검토 A-4 · B1 · C1)
            if linked:
                rowmap[sig] = x
        n += _turns(rowmap, ws[sp], bad)
        if sp == OFFICIAL:
            good = rowmap
    return n, good, ws.get(OFFICIAL, [])


def recount(weeks: Any, lk: dict, cfg: Config) -> list[str]:
    """분모 · 짝 수(모든 구간)를 우리 주 기록으로 다시 세어 잠금 · 기대값과 형식까지 대조 — 탐색 구간 주의
    빠짐 · 더함 · 상태 바뀜도 잡는다(검토 A-1 · A-3 · 'PLAN §2-6 기대 신호 주 집합')."""
    try:
        got = dumps(ST.counts(weeks, cfg))
    except SHAPE_ERRORS as e:
        return [f"분모 · 짝 수를 주 기록으로 다시 셀 수 없음({type(e).__name__})"]
    bad = []
    if got != dumps(lk["counts"]):
        bad.append("분모 · 짝 수를 주 기록으로 다시 센 값이 잠금과 다름")
    if cfg.expected is not None and got != dumps(cfg.expected):
        bad.append("분모 · 짝 수를 주 기록으로 다시 센 값이 기대값과 다름")
    return bad
