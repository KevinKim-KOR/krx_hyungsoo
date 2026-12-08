"""AC1 대조 — 신호일 뒤 행을 지운 자료로 대상 · 대표 · 두 그룹 · 짝을 다시 정해 공식 기록과 같은지(읽기만).

```text
우리 쪽  공식 기록만 — 기록 밖 고정값(verify.ANCHORS)과 같은 lock.json · run.json 바이트 → run.json 의 weeks.json
         해시와 같은 바이트 · 하나라도 다르면 대조하지 않고 멈춤
지움     주마다 봉인 행렬을 신호일 열까지만 남긴 자료(cut)로 그 주 표본을 다시 만듦(이후 행을 보지 않음)
대조     신호일 · 직전 신호일 · 두 창 · 하위 구간 · 기준 상대 값 · 공통 제외 수 · 미확인 사유 · 두 변형의
         대상 · 대표 해시 · 기준 묶음 · 두 그룹(값 포함) · 짝(순서 · 값 · 가격 구간) · 신호 시점 수
         (평가 보류 · 20거래일 날짜는 다음 날 자료라 대조 밖)
기록     checks/<id>.json(MATCH · MISMATCH)
```
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from app.entry_timing import classify as CL
from app.entry_timing import data as DA
from app.entry_timing import protocol as EP
from app.ml_evidence import store
from app.weak_streak import flow as FL
from app.weak_streak import population as PO
from app.weak_streak import protocol as P
from app.weak_streak import verify as VF

AFTER = ("pairs_evaluable",) + tuple(
    "hold_" + k for k in P.HOLD
)  # 다음 날 자료로 정해지는 수


def cut(p: DA.Panel, i: int) -> DA.Panel:
    """신호일 열까지만 남긴 행렬(뒤 열을 지움 · 보기만 · 복사 없음)."""
    sl = slice(0, i + 1)
    return DA.Panel(
        axis=p.axis[sl],
        codes=p.codes,
        I=p.I[:, sl],
        O=p.O[:, sl],
        C=p.C[:, sl],
        seg=p.seg[:, sl],
        has_row=p.has_row[:, sl],
        exec_ok=p.exec_ok[:, sl],
        name=p.name[:, sl],
        index_name=p.index_name[:, sl],
        seal=p.seal,
    )


def official(root: Path, lid: str, anchors: dict) -> tuple[dict, bytes, dict]:
    """공식 기록 바이트만 — 고정값 → lock.json · run.json → weeks.json · 반환 = 실행 기록 · 주 기록 · 해시."""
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


def selection(w: dict[str, Any]) -> dict[str, Any]:
    """신호일 마감까지의 값으로 정해지는 칸만(보류 · 20거래일 날짜 · 신호 뒤 수 제외)."""
    out = {
        k: w[k]
        for k in ("signal", "prev", "window", "window_prev", "sub", "bench", "status")
    }
    out["common"], out["unknown"] = w["common"], w["unknown"]
    out["variants"] = {}
    for name, v in (w["variants"] or {}).items():
        if v is None:
            out["variants"][name] = None
            continue
        out["variants"][name] = {
            "counts": {k: n for k, n in v["counts"].items() if k not in AFTER},
            "bench_group": v["bench_group"],
            "bench_group_rep": v["bench_group_rep"],
            "targets_sha": v["targets_sha"],
            "reps_sha": v["reps_sha"],
            "turn": v["turn"],
            "persist": v["persist"],
            "pairs": [
                {k: x for k, x in pr.items() if k != "hold"} for pr in v["pairs"]
            ],
        }
    return out


def compare_masked(
    panel: DA.Panel, dic: dict, weeks: list[dict], cfg: P.Config, bad: list[str]
) -> int:
    """신호 목록은 봉인 축에서 다시 만들고(기록의 날짜를 믿지 않음) 주마다 지운 자료로 다시 정해 순서대로 대조."""
    sig = PO.signals(panel.axis, cfg.span)
    n = 1
    if len(sig) != len(weeks):
        bad.append(f"신호 주 수: 다시 셈 {len(sig)} ≠ 기록 {len(weeks)}")
    labels: dict = {}
    for (i, ip), w in zip(sig, weeks):
        ctx = PO.Ctx(cut(panel, i), dic, cfg.subs, labels=labels)
        got = FL.norm(selection(PO.week(ctx, i, ip, future=False)))
        n += VF.compare(got, selection(w), f"{panel.axis[i]} 지운 자료", bad)
    return n


def check(cfg: P.Config, now: datetime, anchors: dict | None = None) -> dict[str, Any]:
    with FL.run_lock(cfg.root) as root:
        ids = FL.lock_ids(root)
        if not ids or FL.run_state(root, ids[-1]) != "OK":
            raise P.CheckRequired("마지막 잠금의 OK 실행이 없음")
        lid = ids[-1]
        run, raw, sha = official(root, lid, VF.ANCHORS if anchors is None else anchors)
        rec = json.loads(raw.decode("utf-8"))
        panel, _, _, _ = FL.load(cfg)
        dic = CL.load_dictionary(Path(cfg.csv_path))
        bad: list[str] = []
        n = compare_masked(panel, dic, rec["weeks"], cfg, bad)
        cid = EP.new_id(now)
        out = {
            "schema": P.SCHEMA["check"],
            "id": cid,
            "created_at": now.isoformat(),
            "lock": lid,
            "run": run["id"],
            "official_sha256": sha,
            "weeks": len(rec["weeks"]),
            "status": "MATCH" if not bad else "MISMATCH",
            "checked": n,
            "mismatches": bad[:200],
        }
        FL._write(root, root / "checks" / f"{cid}.json", out)
        return out
