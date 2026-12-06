"""AC1 대조 — POC7-05 정정 잠금 실행의 주 기록과 공식 구간 주마다(읽기만 · PLAN §7 ①).

```text
기준 쪽   POC7-05 정정 잠금 실행 weeks.json(POC7-07 · 09 AC1 에서 쓴 고정 해시 · 같은 바이트만)
우리 쪽   공식 기록만(검증자 r1 F2 · 독립 검산과 같은 기준) — 기록 밖 고정값(verify.ANCHORS)과 같은 lock.json ·
          run.json 바이트 → run.json 의 weeks.json 해시와 같은 바이트 · 하나라도 다르면 대조하지 않고 멈춤
대조 칸   공식 구간 신호 목록 = 기준 확인 구간 신호 목록(빠짐 · 남음 · 순서) · 주마다 1개월 창 · 시작일(= 기준 편입일)
          · 전체 후보 수 · B 의 1개월 순위 · 수익률(B 가 기준 '비교 가능 후보'면 기존식 첫 자리 = B 이고 후보 상세의
          순위 · 수익률이 같음 · 아니면 기준의 빠진 후보 목록에 B)
범위 밖   A 의 1개월 · 5거래일 · 시작 · 평가 값은 기준 기록에 없다 — 독립 검산(verify)이 지킨다
기록      checks/<id>.json(MATCH · MISMATCH)
```
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from app.entry_timing import protocol as EP
from app.ml_evidence import store
from app.replace_confirm import flow as FL
from app.replace_confirm import protocol as P
from app.replace_confirm import verify as VF

REF_ROOT = P.REPO / "state" / "ml" / "research" / "poc7_05"
REF = {"lock": "20261128T004257Z_9b2b78d5", "run": "20261128T004406Z_e736f685"}
REF_WEEKS_SHA = "9ac52fff2df7a426c7e51fc5e0630bc6d4010701bcdc35ab12702900eb3dca7d"


def _eq(a: Any, b: Any) -> bool:
    return type(a) is type(b) and a == b


def reference(ref_root: Path) -> list[dict[str, Any]]:
    raw = (Path(ref_root) / "locks" / REF["lock"] / "weeks.json").read_bytes()
    if store.sha256_bytes(raw) != REF_WEEKS_SHA:
        raise P.CheckRequired("POC7-05 기준 weeks.json 이 고정한 판과 다름")
    doc = json.loads(raw.decode("utf-8"))
    ws = doc["weeks"] if isinstance(doc, dict) else doc
    return [w for w in ws if w.get("span") == "confirm"]


def ours_official(mine: list[dict]) -> list[dict]:
    """공식 구간 주 기록 전부(상태와 무관 · 기준 확인 구간 목록과 같은 줄)."""
    return [w for w in mine if w["span"] == P.OFFICIAL]


def compare_weeks(mine: list[dict], ref: list[dict], bad: list[str]) -> int:
    ours = ours_official(mine)
    a, b = [w["signal"] for w in ours], [w["signal"] for w in ref]
    if a != b:
        first = next((x for x in zip(a, b) if x[0] != x[1]), None)
        bad.append(f"신호 목록 다름: 우리 {len(a)} · 기준 {len(b)} · 첫 차이 {first}")
        return 1
    n = 1
    for w, r in zip(ours, ref):
        tag = w["signal"]
        if w["status"] != "SELECTED":
            bad.append(f"{tag}: 우리 상태 {w['status']} — 기준 대조는 선정된 주만")
            continue
        hi = r.get("ranges", {}).get("high", {})
        for key, mv, rv in (
            ("window", w["window"], r.get("window")),
            ("start", w["start"], r.get("entry")),
            ("n_pop", w["n_pop"], r.get("n_pop")),
        ):
            n += 1
            if not _eq(mv, rv):
                bad.append(f"{tag} {key}: 우리 {mv!r} ≠ 기준 {rv!r}")
        missing = [m[0] for m in hi.get("missing", [])]
        n += 1
        if w["b"] in missing:
            continue
        base = hi.get("base") or [None]
        pick = hi.get("picks", {}).get(w["b"], {})
        for key, mv, rv in (
            ("b = 기존식 첫 자리", w["b"], base[0]),
            ("b_rank", w["b_rank"], pick.get("rank")),
            ("b_ret_1m", w["b_ret_1m"], pick.get("ret")),
        ):
            n += 1
            if not _eq(mv, rv):
                bad.append(f"{tag} {key}: 우리 {mv!r} ≠ 기준 {rv!r}")
    return n


def official(root: Path, lid: str, anchors: dict) -> tuple[dict, bytes, dict]:
    """공식 기록 바이트만 — 고정값 → lock.json · run.json → weeks.json(F2) · 반환 = 실행 기록 · 주 기록 · 해시."""
    pin = anchors.get(lid)
    if not (isinstance(pin, dict) and set(pin) == {"lock_sha256", "run_sha256"}):
        raise P.CheckRequired(
            "기록 밖 고정값(verify.ANCHORS)에 이 잠금이 없음 — 공식 기록이라는 근거 없음"
        )
    d = root / "locks" / lid / "run"
    lock_raw = EP.read_inside(root, root / "locks" / lid / "lock.json")
    run_raw = EP.read_inside(root, d / "run.json")
    sha = {
        "lock.json": store.sha256_bytes(lock_raw),
        "run.json": store.sha256_bytes(run_raw),
    }
    if sha["lock.json"] != pin["lock_sha256"]:
        raise P.CheckRequired("lock.json 이 기록 밖 고정값과 다름")
    if sha["run.json"] != pin["run_sha256"]:
        raise P.CheckRequired("run.json 이 기록 밖 고정값과 다름")
    run = json.loads(run_raw.decode("utf-8"))
    if run.get("status") != "OK" or run.get("lock_sha256") != sha["lock.json"]:
        raise P.CheckRequired("실행 기록이 OK 아님 · 잠금 해시와 다름")
    raw = EP.read_inside(root, d / "weeks.json")
    sha["weeks.json"] = store.sha256_bytes(raw)
    if sha["weeks.json"] != run["files"]["weeks.json"]:
        raise P.CheckRequired("weeks.json 이 실행 기록 해시와 다름")
    return run, raw, sha


def check(
    cfg: P.Config,
    now: datetime,
    ref_root: Path = REF_ROOT,
    anchors: dict | None = None,
) -> dict[str, Any]:
    with FL.run_lock(cfg.root) as root:
        ids = FL.lock_ids(root)
        if not ids or FL.run_state(root, ids[-1]) != "OK":
            raise P.CheckRequired("마지막 잠금의 OK 실행이 없음")
        lid = ids[-1]
        run, raw, sha = official(root, lid, VF.ANCHORS if anchors is None else anchors)
        mine = json.loads(raw.decode("utf-8"))["weeks"]
        ref = reference(ref_root)
        bad: list[str] = []
        n = compare_weeks(mine, ref, bad)
        in_missing = sum(
            1
            for w, r in zip(ours_official(mine), ref)
            if w.get("b")
            in [m[0] for m in r.get("ranges", {}).get("high", {}).get("missing", [])]
        )
        cid = EP.new_id(now)
        rec = {
            "schema": "poc7_15_check_v1",
            "id": cid,
            "created_at": now.isoformat(),
            "lock": lid,
            "run": run["id"],
            "official_sha256": sha,
            "reference": {**REF, "weeks_sha256": REF_WEEKS_SHA},
            "status": "MATCH" if not bad else "MISMATCH",
            "checked": n,
            "b_not_comparable_in_poc7_05": in_missing,
            "mismatches": bad[:200],
        }
        FL._write(root, root / "checks" / f"{cid}.json", rec)
        return rec
