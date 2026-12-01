"""AC1 대조 — POC7-05 정정 잠금 실행과 1개월 순위 · 고정 50:50 의 주 기록 · 후보 · 수익 · 교체를 칸마다(읽기만).

```text
우리 쪽   마지막 잠금의 OK 실행 한 판(records.snapshot) — 확인 구간 주 · 성과 행
기준 쪽   POC7-05 정정 잠금 · 실행(엄격 잠금 읽기 · 실행 OK · 파일 해시 · 쓰기 형식 그대로)
빠짐없이  주 · 성과 행 목록이 양쪽 같고 겹침 없음(r3 F6 · r4 F8) · 범위 목록 · 성과 칸 목록 · 후보 상세 전부 ·
          모양이 달라 읽지 못한 주 · 행 = 어긋남(예외로 끝나지 않음)
기록      checks/<id>.json(MATCH · MISMATCH · 이름 = 쓴 순서)
```
flow.py 에서 옮김(r4 · PLAN 600줄 목표 · KS-10) — 계산 경로(count · lock · run)와 나눔.
"""

from __future__ import annotations

import math
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from app.candidate_compare.flow import run_lock
from app.candidate_rolling import records as RR
from app.candidate_rolling import study as ST
from app.candidate_rolling.protocol import (
    BASE,
    DEFAULT,
    KEYS,
    REF,
    SCHEMA,
    CheckRequired,
    Config,
)
from app.candidate_scoring import records as RS
from app.entry_timing.protocol import dumps, inside, write_once

TOL = 1e-12


WEEK_KEYS = (
    "signal", "span", "sub", "entry", "exit", "status", "window", "n_pop", "lags",
    "n_positive", "median_positive", "overlap", "high_has_negative",
)  # fmt: skip
RANGE_KEYS = ("n_range", "n_comp", "missing", "status", "base", "order_base")


def _close(a: Any, b: Any) -> bool:
    """두 수가 1e-12 안에서 같다 — 수가 아니거나(참거짓 포함) 실수로 바꿀 수 없는 큰 수 = 다름(r6 F13)."""
    if a is None or b is None:
        return a is None and b is None
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (a, b)):
        return False
    try:
        return math.isclose(float(a), float(b), rel_tol=0.0, abs_tol=TOL)
    except OverflowError:
        return False


def _slots(xs: list[dict]) -> list[dict]:
    return sorted(xs, key=lambda s: s["code"])


def _eq(a: Any, b: Any) -> bool:
    """값 · 형식이 모두 같다(참거짓 · 정수 · 소수가 서로 다르면 다름 · 목록 순서 그대로 · 검산 `_cmp` 와 같은 규칙 · r6)."""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return set(a) == set(b) and all(_eq(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(_eq(x, y) for x, y in zip(a, b))
    return bool(a == b)


def _same_slots(a: list[dict], b: list[dict]) -> bool:
    if len(a) != len(b):
        return False
    for x, y in zip(_slots(a), _slots(b)):
        if set(x) != set(y):
            return False
        for k in x:
            if k in ("entry_px", "exit_px") and not _close(x[k], y[k]):
                return False
            if k not in ("entry_px", "exit_px") and not _eq(x[k], y[k]):
                return False
    return True


# POC7-05 기준 실행 파일 네 개의 해시 — 실측(2026-12-01 · 네 파일 모두 쓰기 형식 그대로 · 서로의 id · 해시 연결 확인).
# 이미 끝난 기준 실행이라 바뀌지 않는다. 봉인 자료 해시 · 분모 기대값을 고정하듯 기준 판을 고정해, 기준 기록을 어떻게
# 고쳐도(겹친 칸 · id · 잠금 연결 · 상태 · 값) AC1 이 받지 않게 한다(r6 F12 · 그 갈래 전체).
REF_SHA = {
    "lock.json": "cd9f3bf04c732b77ccd3b3d43056deaaf31e8068baff6c573bda76457e784e90",
    "run.json": "484306f5c6d010d8fcdad149cee590c5be25427921b5df640300e8a88244367a",
    "weeks.json": "9ac52fff2df7a426c7e51fc5e0630bc6d4010701bcdc35ab12702900eb3dca7d",
    "rows.json": "ed645a0f7323ede2331f0e24e999bb7adb03f9117baa665b7e100608f26e8621",
}


def _ref_paths(lid: str, rid: str) -> dict[str, str]:
    run = f"locks/{lid}/runs/{rid}"
    return {
        "lock.json": f"locks/{lid}/lock.json",
        "run.json": f"{run}/run.json",
        "weeks.json": f"locks/{lid}/weeks.json",
        "rows.json": f"{run}/rows.json",
    }


def _reference(cfg: Config) -> tuple[list[dict], list[dict], dict[str, str]]:
    """POC7-05 정정 잠금의 주 기록 · 실행 행 — 기준 파일 네 개를 한 번씩만 읽어 고정 해시(`REF_SHA`)와 같은 바이트만
    받고, 그 바이트로 해석 · 연결(잠금 id · 실행 id · 실행의 잠금 · 상태 OK · 잠금 해시 · 성과 행 해시 · 주 기록 해시)을
    확인한다(r6 F12 · 상태 확인 뒤 바뀐 파일도 같은 바이트 하나로 봄). 다르면 확인 필요."""
    fs = RS.DiskFS(Path(cfg.ref_root))
    lid, rid = REF["lock"], REF["run"]
    raw: dict[str, bytes] = {}
    for name, rel in _ref_paths(lid, rid).items():
        try:
            raw[name] = fs.read(rel)
        except OSError as e:
            raise CheckRequired(
                f"POC7-05 기준 파일을 읽을 수 없음: {name}({type(e).__name__})"
            ) from e
        if RR.sha(raw[name]) != REF_SHA[name]:
            raise CheckRequired(f"POC7-05 기준 파일이 고정한 판과 다름: {name}")
    try:  # 쓰기 형식 그대로만(겹친 칸 이름 · NaN · 손으로 고친 꼴 = 확인 필요 · r4)
        got = {k: RR.strict_loads(v, f"POC7-05 {k}") for k, v in raw.items()}
    except CheckRequired as e:
        raise CheckRequired(f"POC7-05 기준 파일을 해석할 수 없음: {e}") from e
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
    # 기준 id(REF 의 lock · run)를 덮지 않게 해시는 다른 칸 이름으로(r5)
    hashes = {f"{k.removesuffix('.json')}_sha256": RR.sha(v) for k, v in raw.items()}
    return got["weeks.json"], got["rows.json"], hashes


# POC7-05 성과 칸(evaluate.pair) — 범위 선정 OK 아님 · 가격 미확인(INVALID) · 평가됨(OK)
PERF_SKIP = {"status", "ret_base", "ret_exp", "d"}
PERF_INVALID = PERF_SKIP | {"same", "slots_base", "slots_exp"}
PERF_OK = PERF_INVALID | {"kodex"}
# 근거를 읽은 뒤 대조 중 어떤 예외든 어긋남으로 기록(r5 F11 · r6 F13)
SHAPE_ERRORS = (Exception,)


def _same_key(a: dict, b: dict, k: str) -> bool:
    """칸이 양쪽에 같이 있거나 같이 없고, 있으면 값이 같다(빠진 칸을 None 으로 보지 않음 · r3 F6)."""
    return (k in a) == (k in b) and _eq(a.get(k), b.get(k))


def _signals(xs: list) -> list[Optional[str]]:
    """목록의 신호 주 — 글자가 아니면 None(모양 오류로 셈 · 예외로 끝나지 않음 · r4)."""
    return [
        (
            x["signal"]
            if isinstance(x, dict) and isinstance(x.get("signal"), str)
            else None
        )
        for x in xs
    ]


def _lists(
    my_ws: list[str], my_xs: list[str], ws: list, xs: list, bad: list[str]
) -> int:
    """목록 대조 — 양쪽 모두 겹침 없음 · 우리 성과 행 = 우리 확인 구간 주 · 정렬 목록 같음(r3 F6 · r4 F8)."""
    for got, tag in (
        (my_ws, "POC7-07 쪽 확인 구간 주가 겹침"),
        (my_xs, "POC7-07 쪽 성과 행이 겹침"),
        (ws, "기준 주 기록이 겹침"),
        (xs, "기준 성과 행이 겹침"),
    ):
        if len(set(got)) != len(got):
            bad.append(tag)
    if None in ws or None in xs:
        bad.append("기준 기록의 신호 주 모양이 다름")
    if sorted(my_xs) != sorted(my_ws):
        bad.append("POC7-07 쪽 성과 행 목록이 확인 구간 주와 다름")
    if sorted(my_ws) != sorted(map(str, ws)):
        bad.append("확인 구간 신호 주 목록이 다름")
    elif my_ws != ws:  # 목록은 같고 순서만 다름(r6)
        bad.append("확인 구간 신호 주 순서가 다름")
    if sorted(my_xs) != sorted(map(str, xs)):
        bad.append("확인 구간 성과 행 목록이 다름")
    elif my_xs != xs:
        bad.append("확인 구간 성과 행 순서가 다름")
    return 10


def _cmp_week(w: dict, rw: dict, s: str, bad: list[str]) -> int:
    n = 0
    for k in WEEK_KEYS:
        n += 1
        if not _same_key(w, rw, k):
            bad.append(f"{s} {k}")
    n += 1
    if set(w.get("ranges", {})) != set(rw.get("ranges", {})):
        bad.append(f"{s} 범위 목록")
        return n
    for r, b in rw["ranges"].items():
        a = w["ranges"][r]
        for k in RANGE_KEYS:
            n += 1
            if not _same_key(a, b, k):
                bad.append(f"{s} {r} {k}")
        if b.get("status") == "OK":
            # 1개월 · 50:50 후보 전부의 상세가 기준 기록에 있어야 하고 같아야 함(빠진 후보 상세를 넘기지 않음)
            need = set(b["base"]) | set(b["exp"][DEFAULT])
            n += 1 + len(b["picks"])
            if not _eq(a["exp"][DEFAULT], b["exp"][DEFAULT]):
                bad.append(f"{s} {r} 50:50 후보")
            if not need <= set(b["picks"]) or any(
                c not in a["picks"] or not _eq(a["picks"][c], v)
                for c, v in b["picks"].items()
            ):
                bad.append(f"{s} {r} 후보 상세")
    return n


def _cmp_row(
    x: dict, rx: dict, s: str, turns: dict, bad: list[str], turn: bool = True
) -> int:
    """성과 행 한 주 — turn = 교체 대조 여부(바로 앞 우리 행이 모양 오류로 빠진 주는 교체를 대조하지 않음 · r6)."""
    n = 2
    if not (_same_key(x, rx, "status") and _same_key(x, rx, "sub")):
        bad.append(f"{s} 행 상태 · 기간")
    n += 1
    if set(x["ranges"]) != set(rx.get("ranges", {})):
        bad.append(f"{s} 행 범위 목록")
        return n
    for r, per in rx["ranges"].items():
        g = x["ranges"][r]
        n += 1
        if set(per) != set(KEYS) | {"turn_base", "turn_exp"}:
            bad.append(f"{s} {r} 성과 칸 목록")
            continue
        for key in KEYS:
            e = per[key]
            n += 1
            if g["status"] != "OK":
                if set(e) != PERF_SKIP or e["status"] != g["status"]:
                    bad.append(f"{s} {r} {key} 상태")
                continue
            k = g[key]
            ok = k["ret"][BASE] is not None and k["ret"][DEFAULT] is not None
            n += 1
            if set(e) != (PERF_OK if ok else PERF_INVALID):
                bad.append(f"{s} {r} {key} 칸 목록")
                continue
            same = set(g["picks"][BASE]) == set(g["picks"][DEFAULT])
            checks = [
                e["status"] == ("OK" if ok else "INVALID"),
                _close(e["ret_base"], k["ret"][BASE] if ok else None),
                _close(e["ret_exp"], k["ret"][DEFAULT] if ok else None),
                _close(e["d"], turns[key][s]["ranges"][r][key]["d"]),
                e["same"] is same,
                _same_slots(e["slots_base"], k["slots"][BASE]),
                _same_slots(e["slots_exp"], k["slots"][DEFAULT]),
                _close(e.get("kodex"), k["kodex"] if ok else None),
            ]
            n += len(checks)
            if not all(checks):
                bad.append(f"{s} {r} {key} 수익 · 자리")
        if not turn:
            continue
        t = turns["base"][s]["ranges"][r]
        n += 2
        if not (
            _eq(per["turn_base"], t["turn_base"])
            and _eq(per["turn_exp"], t["turn_exp"])
        ):
            bad.append(f"{s} {r} 교체")
    return n


def compare_ref(
    weeks: list[dict], rs: list[dict], ref_weeks: list[dict], ref_rows: list[dict]
) -> tuple[int, list[str]]:
    """칸 대조 — 주 기록(1개월 · 50:50 선정) · 기본 / 대안 / 40bp 수익 · Δ · 상태 · 자리 · KODEX · 교체.

    빠짐없이(r3 F6 · r4 F8): 확인 구간 주 · 성과 행 목록이 양쪽 같고 양쪽 모두 겹침 없음 · 우리 성과 행 = 우리 확인
    구간 주 · 주마다 범위 목록 · 범위마다 성과 칸 목록(POC7-05 evaluate.pair 의 상태별 칸)이 같아야 한다.
    기준 기록 모양이 달라 읽지 못한 주 · 행 = 어긋남(예외로 끝나지 않음)."""
    if not (
        isinstance(weeks, list)
        and isinstance(rs, list)
        and all(isinstance(x, dict) for x in weeks + rs)
    ):
        return 0, ["POC7-07 쪽 기록 모양이 다름(목록 · 객체 아님)"]
    my_ws = [w.get("signal") for w in weeks if w.get("span") == "confirm"]
    my_xs = [x.get("signal") for x in rs]
    if not all(isinstance(s, str) for s in my_ws + my_xs):
        return 0, ["POC7-07 쪽 기록의 신호 주 모양이 다름"]
    if not (isinstance(ref_weeks, list) and isinstance(ref_rows, list)):
        return 0, ["기준 기록 모양이 다름(목록 아님)"]
    bad: list[str] = []
    ws, xs = _signals(ref_weeks), _signals(ref_rows)
    n = _lists(my_ws, my_xs, ws, xs, bad)
    # 확인 구간 밖 주의 칸은 AC1 범위 밖(검산이 주 기록 바이트로 봄) — 칸이 빠져도 여기서 멈추지 않음(r6)
    mine = {w["signal"]: w for w in weeks if w.get("span") == "confirm"}
    rows = {x["signal"]: x for x in rs}
    turns, broken = _turns(rs, bad)
    # 빠진 우리 행 바로 다음 주 — 교체의 앞 주가 사라져 교체만은 대조할 수 없음(그 주의 다른 칸은 대조)
    after = {b["signal"] for a, b in zip(rs, rs[1:]) if a["signal"] in broken}
    for rw, s in zip(ref_weeks, ws):
        if s is None or s not in mine:  # 모양 · 목록 어긋남은 위에서 셈
            continue
        try:
            n += _cmp_week(mine[s], rw, s, bad)
        except SHAPE_ERRORS as e:  # 우리 쪽 · 기준 쪽 어느 쪽이든
            bad.append(f"{s} 주 기록을 대조할 수 없음(모양 · {type(e).__name__})")
    for rx, s in zip(ref_rows, xs):
        # 빠진 칸이 있는 우리 행은 위(_turns)에서 셈
        if s is None or s not in rows or s in broken:
            continue
        try:
            n += _cmp_row(rows[s], rx, s, turns, bad, turn=s not in after)
            n += _cmp_picks(rows[s], mine.get(s), s, bad)
        except SHAPE_ERRORS as e:
            bad.append(f"{s} 성과 행을 대조할 수 없음(모양 · {type(e).__name__})")
    return n, bad


def _cmp_picks(x: dict, w: Optional[dict], s: str, bad: list[str]) -> int:
    """성과 행의 1개월 · 고정 50:50 후보 = 우리 주 기록의 후보(순서까지) — 주 기록은 기준과 대조됨(r6)."""
    n = 0
    for r, g in x["ranges"].items():
        if g.get("status") != "OK":
            continue
        a = (w or {}).get("ranges", {}).get(r) or {}
        n += 2
        if not (
            _eq(g["picks"][BASE], a.get("base"))
            and _eq(g["picks"][DEFAULT], (a.get("exp") or {}).get(DEFAULT))
        ):
            bad.append(f"{s} {r} 성과 행 후보가 주 기록과 다름")
    return n


def _turns(rs: list[dict], bad: list[str]) -> tuple[dict, set]:
    """Δ · 교체 계산(study.shaped) — 칸이 빠진 우리 쪽 행은 그 행만 '모양이 다름' 으로 기록하고 빼고 계산(r5 F11).

    행마다 따로 한 번 계산해 보고(앞 행과의 교체는 앞 행이 이미 통과한 칸만 읽음) 실패한 행을 가린다."""
    broken: set = set()
    for x in rs:
        try:
            for key in KEYS:
                ST.shaped([x], DEFAULT, BASE, key, pair=True)
        except SHAPE_ERRORS as e:
            bad.append(
                f"{x['signal']} POC7-07 쪽 성과 행 모양이 다름({type(e).__name__}: {e})"[
                    :200
                ]
            )
            broken.add(x["signal"])
    good = [x for x in rs if x["signal"] not in broken]
    turns = {
        key: {y["signal"]: y for y in ST.shaped(good, DEFAULT, BASE, key, pair=True)}
        for key in KEYS
    }
    return turns, broken


def check(cfg: Config, now: datetime) -> dict[str, Any]:
    """AC1 — 같은 봉인 자료 · 설정으로 POC7-05 기준식 · 고정 50:50 의 후보 · 수익 · 교체가 재현되는가."""
    with run_lock(cfg.root) as root:
        fs = RR.DiskFS(root)
        lid, _ = RR.latest_lock(fs)
        snap = RR.snapshot(fs, lid)  # 한 판 · 해석 실패 = 확인 필요(r2 F5)
        lk, rrec = snap["lock"], snap["run"]
        if (
            snap["sha"]["weeks.json"] != lk["weeks_sha256"]
        ):  # 반박 검토 8 — 잠금이 고정한 주 기록만
            raise CheckRequired("잠금 주 기록 파일 해시가 잠금과 다름")
        weeks = RR.load(snap, "weeks.json")
        rs = RR.load(snap, "rows.json")
        ref_weeks, ref_rows, hashes = _reference(cfg)
        # 근거를 읽은 뒤에는 늘 대조 기록을 남김 — 모양 오류도 어긋남으로(r5 F11 · 예외로 끝나지 않음)
        try:
            n, bad = compare_ref(weeks, rs, ref_weeks, ref_rows)
        except SHAPE_ERRORS as e:
            n, bad = 0, [f"대조 중 모양 오류({type(e).__name__}: {e})"[:200]]
        from app.candidate_scoring.protocol import EXPECTED as E5

        try:
            conf = lk["counts"]["weeks"]["confirm"]
            # 분모 11칸 전부(범위별 high · small 안쪽 칸 포함 · 형식까지 · r6)
            same = {
                k: k in conf and _eq(conf[k], v)
                for k, v in (E5 or {}).get("confirm", {}).items()
            }
        except SHAPE_ERRORS as e:
            same = {}
            bad.append(f"우리 잠금의 분모 칸 모양이 다름({type(e).__name__})")
        n += len(same)
        bad += [f"확인 구간 분모 다름: {k}" for k, v in same.items() if not v]  # r1 F1
        cid = RS.next_id(fs, "checks", now)  # 쓴 순서 = 이름 순서(r1 F3 과 같은 규칙)
        rec = {
            "schema": SCHEMA["check"],
            "id": cid,
            "created_at": now.isoformat(),
            "lock": lid,
            "run": rrec["id"],
            "reference": {**REF, **hashes},
            "status": "MATCH" if not bad else "MISMATCH",
            "checked": n,
            "mismatches": bad[:200],
            "counts_same": same,
        }
        inside(root, root / "checks", make=True)
        write_once(root, root / "checks" / f"{cid}.json", dumps(rec))
        return rec
