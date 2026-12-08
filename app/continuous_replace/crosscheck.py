"""AC1 대조 — ① POC7-15 공식 주 기록의 B ② 신호일 뒤 값을 지운 자료로 같은 판단인지(읽기만 · PLAN §8 AC1).

```text
우리 쪽   공식 기록만 — 기록 밖 고정값(verify.ANCHORS)과 같은 lock.json · run.json 바이트 → run.json 의 weeks.json
          해시와 같은 바이트(replace_confirm.crosscheck.official) · 하나라도 다르면 대조하지 않고 멈춤
① 기준    POC7-15 공식 잠금 실행 weeks.json(고정 해시 · 'weeks' 의 선정 값만 · 성과 'rows' 는 읽지 않음)
          · 신호 목록 · 1개월 창 · 체결일 · 평가일 · 전체 후보 수 · 069500 순위 · B = 우리 C · B 순위 1 · B 1개월
② 지움    주마다 봉인 행렬을 신호일 열까지만 남긴 자료로 그 주 후보(창 · 전체 후보 · C · 069500 순위)와
          두 교체 경로의 판단(기록된 현재 보유 · 1개월 · 5거래일 · 이유)을 다시 해 기록과 대조
          (체결 · 매도일 가격 구간은 다음 날 자료라 판단 'WANT' ↔ 기록 SWITCH · BLOCKED · SELL_SEG_BREAK)
기록      checks/<id>.json(MATCH · MISMATCH)
```
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from app.candidate_compare import population as PO
from app.continuous_replace import flow as FL
from app.continuous_replace import protocol as P
from app.continuous_replace import study as ST
from app.continuous_replace import verify as VF
from app.entry_timing import data as DA
from app.entry_timing import protocol as EP
from app.ml_evidence import store
from app.replace_confirm.crosscheck import official

REF_ROOT = P.REPO / "state" / "ml" / "research" / "poc7_15"
REF = {"lock": "20261205T181948Z_66757d59"}
REF_WEEKS_SHA = "d4e94ebc3e8ff6c0f9208962af2fd8fd577625c42e0c0cdc370a34746847c6cf"
EXEC_WHY = ("SWITCH", "BLOCKED", "SELL_SEG_BREAK")
DEC_SAME = ("held", "held_ret_1m", "d_1m", "held_ret_5d", "cand_ret_5d", "d_5d")


def _eq(a: Any, b: Any) -> bool:
    return type(a) is type(b) and a == b


def reference(ref_root: Path) -> list[dict[str, Any]]:
    raw = (Path(ref_root) / "locks" / REF["lock"] / "run" / "weeks.json").read_bytes()
    if store.sha256_bytes(raw) != REF_WEEKS_SHA:
        raise P.CheckRequired("POC7-15 기준 weeks.json 이 고정한 판과 다름")
    doc = json.loads(raw.decode("utf-8"))
    return [w for w in doc["weeks"] if w.get("span") == "official"]


def compare_b(mine: list[dict], ref: list[dict], bad: list[str]) -> int:
    a, b = [w["signal"] for w in mine], [w["signal"] for w in ref]
    if a != b:
        first = next((x for x in zip(a, b) if x[0] != x[1]), None)
        bad.append(f"신호 목록 다름: 우리 {len(a)} · 기준 {len(b)} · 첫 차이 {first}")
        return 1
    n = 1
    for w, r in zip(mine, ref):
        for key, mv, rv in (
            ("window", w["window"], r.get("window")),
            ("start", w["start"], r.get("start")),
            ("end", w["end"], r.get("end")),
            ("n_pop", w["n_pop"], r.get("n_pop")),
            ("a_rank", w["a_rank"], r.get("a_rank")),
            ("C = B", w["cand"], r.get("b")),
            ("B 순위 1", 1, r.get("b_rank")),
            ("C 1개월 = B 1개월", w["cand_ret_1m"], r.get("b_ret_1m")),
        ):
            n += 1
            if not _eq(mv, rv):
                bad.append(f"{w['signal']} {key}: 우리 {mv!r} ≠ 기준 {rv!r}")
    return n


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


def compare_masked(data: PO.Data, rec: dict, bad: list[str]) -> int:
    p = data.panel
    pos = {d: n for n, d in enumerate(p.axis)}
    n = 0
    for k, w in enumerate(rec["weeks"]):
        i = pos[w["signal"]]
        q = cut(p, i)
        s = DA.window_start(q.axis, i, P.LOOKBACK_1M)
        pop = PO.population(q, i, s, [i])
        a = next((x for x in pop if x["code"] == P.A), None)
        got = {
            "window": [q.axis[s], w["signal"]],
            "recent_from": q.axis[i - P.RECENT_DAYS],
            "n_pop": len(pop),
            "cand": pop[0]["code"] if pop else None,
            "cand_ret_1m": pop[0]["ret"] if pop else None,
            "a_rank": a["orig_rank"] if a else None,
        }
        for key, mv in got.items():
            n += 1
            if not _eq(mv, w[key]):
                bad.append(f"{w['signal']} 지운 자료 {key}: {mv!r} ≠ 기록 {w[key]!r}")
        for path in ("monthly", "recent"):
            old = rec["walk"][path]["weeks"][k]
            new = ST.decide(
                q, q.ci, i, s, old["held"], path, got["cand"], got["cand_ret_1m"]
            )
            want_why = "WANT" if old["why"] in EXEC_WHY else old["why"]
            n += 1
            if new["why"] != want_why:
                bad.append(
                    f"{w['signal']} {path} 지운 자료 이유 {new['why']} ≠ 기록 {old['why']}"
                )
            for key in DEC_SAME + (() if old["why"] in EXEC_WHY else ("detail",)):
                n += 1
                if not _eq(new[key], old[key]):
                    bad.append(
                        f"{w['signal']} {path} 지운 자료 {key}: {new[key]!r} ≠ 기록 {old[key]!r}"
                    )
    return n


def check(
    cfg: P.Config, now: datetime, ref_root: Path = REF_ROOT, anchors: dict | None = None
) -> dict[str, Any]:
    with FL.run_lock(cfg.root) as root:
        ids = FL.lock_ids(root)
        if not ids or FL.run_state(root, ids[-1]) != "OK":
            raise P.CheckRequired("마지막 잠금의 OK 실행이 없음")
        lid = ids[-1]
        run, raw, sha = official(root, lid, VF.ANCHORS if anchors is None else anchors)
        rec = json.loads(raw.decode("utf-8"))
        bad: list[str] = []
        n = compare_b(rec["weeks"], reference(ref_root), bad)
        data = PO.load(cfg.compare())
        n += compare_masked(data, rec, bad)
        cid = EP.new_id(now)
        out = {
            "schema": P.SCHEMA["check"],
            "id": cid,
            "created_at": now.isoformat(),
            "lock": lid,
            "run": run["id"],
            "official_sha256": sha,
            "reference": {**REF, "weeks_sha256": REF_WEEKS_SHA},
            "status": "MATCH" if not bad else "MISMATCH",
            "checked": n,
            "mismatches": bad[:200],
        }
        FL._write(root, root / "checks" / f"{cid}.json", out)
        return out
