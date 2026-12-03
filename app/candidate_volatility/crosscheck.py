"""AC1 대조 — POC7-05 정정 잠금 실행과 기존식의 주 기록 · 자리 근거 · 수익 · 교체를 칸마다(읽기만 · PLAN §5).

```text
우리 쪽   마지막 잠금의 OK 실행 한 판(records.snapshot) — 주 기록 · 성과 행(모든 구간)
기준 쪽   POC7-05 정정 잠금 · 실행 네 파일(고정 해시 · 쓰기 형식 그대로 · id · 잠금 · 상태 · 해시 연결)
엄격 읽기 대조 전에 양쪽 기록을 모든 깊이까지 읽는다(검증자 r1 F1 · r2 F2 · schema.py 형식표 → shapes.py 연결)
          우리 주 기록 · 성과 행 = shapes.week_shape · row_shape(모든 구간 · 객체 아님 · 구간 없음도 어긋남)
          기준 주 기록 · 성과 행 = shapes.ref_week_shape · ref_row_shape(상태 ↔ 자리 가격 포함)
          참거짓 ≠ 정수 ≠ 소수 · 빠진 칸 · 더한 칸 · 목록 길이 · 이상한 상태값도 예외 없이 그 주의 어긋남
목록      우리 주 기록 = 신호일 엄격 증가(구간을 가로질러 · 겹침 · 순서) · 성과 행 목록 = 구간마다 주 기록 목록 그대로
          확인 구간 주 · 성과 행 목록 = 기준 목록(빠짐 · 남음 · 겹침 · 순서)
우리 연결  상태 · 기간 · 범위 상태 · 바뀜 · 자리 종목 순서 · 빈칸 날짜 = 보유 기간 · 교체 수 = 주 기록으로 다시 센 값
대조 칸   주: 신호 · 구간 · 하위 기간 · 편입 · 청산 · 상태 · 창 · P 수 · 시차 · 양수 수 · 중앙값 · 겹침 · 음수 여부
          범위: 구성 수 · 비교 가능 수 · 빠진 후보 · 상태 · 기존 3 · 순위 위 10 · 기존 3 후보 상세
          성과(base · alt · cost40): 상태 · 기존식 자리(코드 · 편입 · 청산 상태 · 사유 · 가격 1e-12) ·
          기존식 수익(기준 상태 OK 인 주만 · 우리 쪽 = 기존식 자리 가격으로 · 변동성 쪽과 무관) · 교체(기존식)
          기준이 수익값을 비운 주 = 기준 쪽 자리로 사유(실험식 쪽 · 기존식 쪽)를 가려 주 · 수를 따로 셈(판정 §3)
          분모: 확인 구간 칸 목록 · 값(POC7-05 기대값과 형식까지)
범위 밖   시세가 있어야 정해지는 값(하락폭 경로 · 공통 유효 ↔ 수익만 · KODEX · 일간 변동성 · 대체 후보 1개월 수익)은
          독립 검산(verify)이 지킨다 — 이 대조의 일치만으로 기록 전체가 맞다고 보지 않는다(verify 일치가 함께 필요)
기록      checks/<id>.json(MATCH · MISMATCH · 이름 = 쓴 순서)
```
"""

from __future__ import annotations

import math
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from app.candidate_compare.flow import run_lock
from app.candidate_scoring import records as RS
from app.candidate_scoring.protocol import EXPECTED as E5
from app.candidate_volatility import crosscheck_links as CL
from app.candidate_volatility import records as RR
from app.candidate_volatility import shapes as SH
from app.candidate_volatility.protocol import (
    KEYS,
    OFFICIAL,
    REF,
    SCHEMA,
    CheckRequired,
    Config,
)

TOL = 1e-12
SHAPE_ERRORS = (Exception,)
WEEK_KEYS = (
    "signal", "span", "sub", "entry", "exit", "status", "window", "n_pop", "lags",
    "n_positive", "median_positive", "overlap", "high_has_negative",
)  # fmt: skip
RANGE_KEYS = ("n_range", "n_comp", "missing", "status", "base", "order_base")
REF_KEYS = ("base", "alt", "cost40")  # POC7-05 결측 처리 · 비용(우리 쪽 같은 이름)
# POC7-05 기준 실행 파일 네 개의 해시(POC7-07 AC1 에서 실측 · 고정 · 끝난 실행이라 바뀌지 않음)
REF_SHA = {
    "lock.json": "cd9f3bf04c732b77ccd3b3d43056deaaf31e8068baff6c573bda76457e784e90",
    "run.json": "484306f5c6d010d8fcdad149cee590c5be25427921b5df640300e8a88244367a",
    "weeks.json": "9ac52fff2df7a426c7e51fc5e0630bc6d4010701bcdc35ab12702900eb3dca7d",
    "rows.json": "ed645a0f7323ede2331f0e24e999bb7adb03f9117baa665b7e100608f26e8621",
}


def _eq(a: Any, b: Any) -> bool:
    """값 · 형식이 모두 같다(참거짓 · 정수 · 소수가 서로 다르면 다름 · 목록 순서 그대로)."""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return set(a) == set(b) and all(_eq(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(_eq(x, y) for x, y in zip(a, b))
    return bool(a == b)


def _close(a: Any, b: Any) -> bool:
    if a is None or b is None:
        return a is None and b is None
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (a, b)):
        return False
    try:
        return math.isclose(float(a), float(b), rel_tol=0.0, abs_tol=TOL)
    except OverflowError:
        return False


def _same_slots(a: Any, b: Any) -> bool:
    if not (isinstance(a, list) and isinstance(b, list)) or len(a) != len(b):
        return False
    for x, y in zip(a, b):
        if not (isinstance(x, dict) and isinstance(y, dict)) or set(x) != set(y):
            return False
        for k in x:
            px = k in ("entry_px", "exit_px")
            if (px and not _close(x[k], y[k])) or (not px and not _eq(x[k], y[k])):
                return False
    return True


own_ret = SH.own_ret  # 자리 세 개의 묶음 수익(엄격 모양 · 대조가 같은 함수)


def _paths(lid: str, rid: str) -> dict[str, str]:
    run = f"locks/{lid}/runs/{rid}"
    return {
        "lock.json": f"locks/{lid}/lock.json",
        "run.json": f"{run}/run.json",
        "weeks.json": f"locks/{lid}/weeks.json",
        "rows.json": f"{run}/rows.json",
    }


def reference(cfg: Config) -> tuple[Any, Any, dict[str, str]]:
    """POC7-05 기준 네 파일 — 한 번씩만 읽어 고정 해시와 같은 바이트만 · 그 바이트로 해석 · 연결 확인."""
    fs = RS.DiskFS(Path(cfg.ref_root))
    lid, rid = REF["lock"], REF["run"]
    raw: dict[str, bytes] = {}
    for name, rel in _paths(lid, rid).items():
        try:
            raw[name] = fs.read(rel)
        except OSError as e:
            raise CheckRequired(
                f"POC7-05 기준 파일을 읽을 수 없음: {name}({type(e).__name__})"
            ) from e
        if RR.sha(raw[name]) != REF_SHA[name]:
            raise CheckRequired(f"POC7-05 기준 파일이 고정한 판과 다름: {name}")
    got = {k: RR.strict_loads(v, f"POC7-05 {k}") for k, v in raw.items()}
    lk, run = got["lock.json"], got["run.json"]
    if not (
        isinstance(lk, dict)
        and isinstance(run, dict)
        and lk.get("id") == lid
        and lk.get("weeks_sha256") == RR.sha(raw["weeks.json"])
        and run.get("id") == rid
        and run.get("lock") == lid
        and run.get("status") == "OK"
        and run.get("lock_sha256") == RR.sha(raw["lock.json"])
        and isinstance(run.get("files"), dict)
        and run["files"].get("rows.json") == RR.sha(raw["rows.json"])
    ):
        raise CheckRequired(
            "POC7-05 기준 실행의 id · 잠금 연결 · 상태 · 파일 해시가 맞지 않음"
        )
    hashes = {f"{k.removesuffix('.json')}_sha256": RR.sha(v) for k, v in raw.items()}
    return got["weeks.json"], got["rows.json"], hashes


def _signals(xs: Any) -> list[Optional[str]]:
    if not isinstance(xs, list):
        return []
    return [
        (
            x["signal"]
            if isinstance(x, dict) and isinstance(x.get("signal"), str)
            else None
        )
        for x in xs
    ]


def _lists(mine_w: list, mine_x: list, ws: list, xs: list, bad: list[str]) -> int:
    for got, tag in (
        (mine_w, "POC7-09 쪽 확인 구간 주가 겹침"),
        (mine_x, "POC7-09 쪽 성과 행이 겹침"),
        (ws, "기준 주 기록이 겹침"),
        (xs, "기준 성과 행이 겹침"),
    ):
        if len(set(got)) != len(got):
            bad.append(tag)
    if None in ws or None in xs:
        bad.append("기준 기록의 신호 주 모양이 다름")
    for mine, ref, tag in ((mine_w, ws, "주"), (mine_x, xs, "성과 행")):
        if sorted(mine) != sorted(map(str, ref)):
            bad.append(f"확인 구간 {tag} 목록이 다름")
        elif mine != ref:
            bad.append(f"확인 구간 {tag} 순서가 다름")
    if mine_x != mine_w:
        bad.append("POC7-09 쪽 성과 행 목록이 확인 구간 주와 다름")
    return 9


def _same(a: dict, b: dict, k: str) -> bool:
    return (k in a) == (k in b) and _eq(a.get(k), b.get(k))


def _week(w: dict, rw: dict, s: str, bad: list[str]) -> int:
    """주 기록 한 주 대조 — 두 쪽 모두 엄격 모양을 통과한 뒤에만."""
    n = len(WEEK_KEYS) + 1
    bad += [f"{s} {k}" for k in WEEK_KEYS if not _same(w, rw, k)]
    if set(w["ranges"]) != set(rw["ranges"]):
        bad.append(f"{s} 범위 목록")
        return n
    for r, b in rw["ranges"].items():
        a = w["ranges"][r]
        n += len(RANGE_KEYS)
        bad += [f"{s} {r} {k}" for k in RANGE_KEYS if not _same(a, b, k)]
        if b["status"] == "OK":
            n += len(b["base"])
            if any(
                c not in a["picks"]
                or c not in b["picks"]
                or not _eq(a["picks"][c], b["picks"][c])
                for c in b["base"]
            ):
                bad.append(f"{s} {r} 기존 3 후보 상세")
    return n


ref_row_shape = SH.ref_row_shape  # 기준 성과 행 엄격 읽기(shapes · 형식표 + 연결)


def _row(x: dict, rx: dict, s: str, bad: list[str], tally: dict) -> int:
    """기준 성과 행 한 주와 대조 — 두 행 모두 엄격 모양을 통과한 뒤에만 부른다."""
    n = 2
    if not (_same(x, rx, "status") and _same(x, rx, "sub")):
        bad.append(f"{s} 행 상태 · 기간")
    if set(x["ranges"]) != set(rx["ranges"]):
        bad.append(f"{s} 행 범위 목록")
        return n
    for r, per in rx["ranges"].items():
        g = x["ranges"][r]
        n += 1
        if not _eq(g["turn_base"], per["turn_base"]):
            bad.append(f"{s} {r} 기존식 교체")
        for key in REF_KEYS:
            e, mine = per[key], g[key]
            n += 1
            if e["status"] == "FEW" or g["status"] != "OK":
                if not (e["status"] == g["status"] == mine["status"]):
                    bad.append(f"{s} {r} {key} 상태")
                continue
            n += 2
            cost = KEYS[key][0]
            if not _same_slots(mine["slots_base"], e["slots_base"]):
                bad.append(f"{s} {r} {key} 기존식 자리")
            if e["status"] == "OK":
                # 우리 쪽 기존식 수익 = 기존식 자리 가격으로(변동성 쪽 묶음 상태와 무관 · 판정 §3 · 검토 REC-1)
                if not _close(own_ret(mine["slots_base"], cost), e["ret_base"]):
                    bad.append(f"{s} {r} {key} 기존식 수익")
            else:
                # 기준이 수익값을 비운 주(INVALID) — 사유 = 기준 쪽 기존식 자리로 가림(실험식 쪽 · 기존식 쪽)
                side = "base" if own_ret(e["slots_base"], cost) is None else "exp"
                tally[key][side] += 1
                tally[key]["weeks"].append([s, r, side])
    return n


def compare_ref(
    weeks: Any, rows: Any, ref_w: Any, ref_x: Any, spans: Any, subs: Any = None
) -> tuple[int, list, dict]:
    """확인 구간 칸 대조 — (대조한 칸 수, 어긋남, 기준 수익값 없는 주 셈).

    우리 주 기록 · 성과 행(모든 구간)과 기준 성과 · 주 기록은 엄격 모양을 먼저 통과해야 대조한다. 통과 못 한
    주 · 행은 그 주의 어긋남으로 남기고(예외로 끝나지 않음) 그 칸 대조는 건너뛴다."""
    tally = {k: {"exp": 0, "base": 0, "weeks": []} for k in REF_KEYS}
    if not (isinstance(weeks, list) and isinstance(rows, dict)):
        return 0, ["POC7-09 쪽 기록 모양이 다름"], tally
    if set(rows) != set(spans) or not all(isinstance(rows[sp], list) for sp in spans):
        return 0, ["POC7-09 쪽 성과 파일의 구간 목록이 다름"], tally
    if not (isinstance(ref_w, list) and isinstance(ref_x, list)):
        return 0, ["기준 기록 모양이 다름(목록 아님)"], tally
    bad: list[str] = []
    n, good, mine = CL.ours(weeks, rows, spans, bad, subs)
    mw = [w["signal"] for w in mine]
    mx = [
        x["signal"]
        for x in rows[OFFICIAL]
        if isinstance(x, dict) and isinstance(x.get("signal"), str)
    ]
    n += _lists(mw, mx, _signals(ref_w), _signals(ref_x), bad)
    by_w = {w["signal"]: w for w in mine}
    ref_by: dict = {}
    ref_rows: dict = {}
    for rw, s in zip(ref_w, _signals(ref_w)):
        if s is None or s not in by_w:
            continue
        got = SH.ref_week_shape(rw, spans)
        n += 1
        if got:
            bad.append(f"{s} 기준 주 기록 모양이 다름({got[0]})")
            continue
        ref_by[s] = rw
        try:
            n += _week(by_w[s], rw, s, bad)
        except SHAPE_ERRORS as e:
            bad.append(f"{s} 주 기록을 대조할 수 없음(모양 · {type(e).__name__})")
    for rx, s in zip(ref_x, _signals(ref_x)):
        if s is None or s not in good:
            continue
        got = ref_row_shape(rx)
        n += 1
        if got:
            bad.append(f"{s} 기준 성과 행 모양이 다름({got[0]})")
            continue
        try:
            n += CL.ref_link(rx, ref_by.get(s), s, bad)
            n += _row(good[s], rx, s, bad, tally)
            ref_rows[s] = rx
        except SHAPE_ERRORS as e:
            bad.append(f"{s} 성과 행을 대조할 수 없음(모양 · {type(e).__name__})")
    try:
        n += CL.ref_turns(
            ref_rows, sorted(ref_by.values(), key=lambda w: w["signal"]), bad
        )
    except SHAPE_ERRORS as e:
        bad.append(f"기준 교체를 다시 셀 수 없음({type(e).__name__})")
    return n, bad, tally


def check(cfg: Config, now: datetime) -> dict[str, Any]:
    """AC1 — 같은 봉인 자료로 POC7-05 기존식의 주 기록 · 자리 · 수익 · 교체가 재현되는가."""
    with run_lock(cfg.root) as root:
        fs = RR.DiskFS(root)
        lid, _ = RR.latest_lock(fs)
        snap = RR.snapshot(fs, lid)
        lk = snap["lock"]
        weeks = RR.load(snap, "weeks.json")
        rows = RR.load(snap, "rows.json")
        ref_w, ref_x, hashes = reference(cfg)
        try:
            n, bad, tally = compare_ref(weeks, rows, ref_w, ref_x, cfg.spans, cfg.subs)
        except SHAPE_ERRORS as e:
            n, bad, tally = 0, [f"대조 중 모양 오류({type(e).__name__}: {e})"[:200]], {}
        try:
            conf = lk["counts"]["weeks"][OFFICIAL]
            want = (E5 or {}).get("confirm", {})
            if not isinstance(conf, dict) or set(conf) != set(want):
                bad.append("확인 구간 분모 칸 목록이 다름")
            same = {k: k in conf and _eq(conf[k], v) for k, v in want.items()}
        except SHAPE_ERRORS as e:
            same = {}
            bad.append(f"우리 잠금의 분모 칸 모양이 다름({type(e).__name__})")
        n += len(same) + 2
        bad += [f"확인 구간 분모 다름: {k}" for k, v in same.items() if not v]
        bad += CL.recount(weeks, lk, cfg)
        if not same:
            bad.append("확인 구간 분모를 대조하지 못함")
        cid = RS.next_id(fs, "checks", now)
        rec = {
            "schema": SCHEMA["check"],
            "id": cid,
            "created_at": now.isoformat(),
            "lock": lid,
            "run": snap["run"]["id"],
            "reference": {**REF, **hashes},
            "status": "MATCH" if not bad else "MISMATCH",
            "checked": n,
            "mismatches": bad[:200],
            "counts_same": same,
            "skipped": tally,
        }
        RR.write_record(
            root,
            "checks",
            rec,
            RR.result_shape(rec, cid, SCHEMA["check"], RR.CHECK_KEYS),
        )
        return rec
