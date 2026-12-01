"""연구판(POC7-04 · 8770 · POC7-08 종료 · `check` 에 계속 씀) 카드 계산 — 이번 주 · 공식 요약 · 전향 기록.

```text
공식 요약   마지막 잠금의 확인 실행 보고(엄격히 읽음) · 정정 잠금 사유 · 검산 상태 · 실행 전 = pending
설정 바꿈   순위 개선 가중치 0.25(지금이 0.25 면 0.75) · 같은 k(화면 · CLI check 같은 사례 · 검증자 r1 F5)
캐시       같은 문맥 · 같은 연구 폴더 상태(잠금 · 실행 · 기록 · 검산 파일)일 때만 다시 씀(반박 검토 1)
```
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional

from app.candidate_scoring import current as CUR
from app.candidate_scoring import flow as FL
from app.candidate_scoring import forward as FW
from app.candidate_scoring import records as RS
from app.candidate_scoring.protocol import (
    RANGES,
    SCHEMA,
    CheckRequired,
    Config,
    combo_id,
    combo_of,
)
from app.entry_timing.protocol import real_root
from app.ml_evidence import store
from app.weekly_decision import history as H

VERDICT_CODES = ("UNDECIDABLE", "NOT_OBSERVED", "CANDIDATE", "RETRO")


def _num(v: Any) -> bool:
    return v is None or (
        isinstance(v, (int, float))
        and not isinstance(v, bool)
        and v == v
        and abs(v) != float("inf")
    )


def _verify_status(snap: RS.Snap, lid: str, rid: str) -> str:
    """마지막으로 쓴 검산 기록 하나로 판정(이름 순서 = 쓴 순서 · 검산이 늘 앞 이름들 뒤로 씀 · r6 F20).

    검산 기록 폴더에 기록이 아닌 이름이 있거나 기록을 엄격히 못 읽으면 broken(쓰기와 같은 규칙 · records.record_names).
    마지막 기록이
      이 잠금 · 실행의 검산 → 지문(`tree` · 탐색 · 잠금 · 실행 아래 모든 폴더 · 파일)이 이 판과 같으면 그 결과 ·
                               다르면 changed(검산 뒤 바뀜) · 지문 없음 = old(옛 형식)
      앞 잠금의 검산        → 없음(이 실행은 검산 전)
      이 실행을 정하기 전에 멈춘 검산(잠금 모름 · 실행 모름) → 지문 없음 = unfinished(근거를 못 읽고 멈춤) ·
                               같은 지문의 어긋남 = MISMATCH · 다른 지문 = changed(다시 검산 필요)
    기록 · 지문 모두 카드가 읽은 한 판에서(r4 F16).
    """
    k = snap.kind("verify")
    if k is None:
        return "없음"
    if k != "dir":
        return "broken"
    good, bad = RS.record_names(snap, "verify")
    if bad:
        return "broken"
    last = None
    for vid in good:
        try:
            v = RS.loads(snap.read(f"verify/{vid}.json"))
        except (OSError, ValueError):
            return "broken"
        if not isinstance(v, dict) or v.get("id") != vid:
            return "broken"
        last = v
    if last is None:
        return "없음"
    st, n, diffs = last.get("status"), last.get("n_diffs"), last.get("diffs")
    if (
        last.get("schema") != SCHEMA["verify"]
        or not isinstance(n, int)
        or isinstance(n, bool)
        or not isinstance(diffs, list)
        or not (
            (st == "MATCH" and n == 0 and diffs == [])
            or (st == "MISMATCH" and n >= 1 and diffs)
        )
    ):
        return "broken"
    same = "tree" in last and last["tree"] == snap.digest(RS.EVIDENCE_SUBS)
    if (last.get("lock"), last.get("run")) == (lid, rid):
        if "tree" not in last:
            return "old"
        return st if same else "changed"
    if last.get("lock") not in (None, lid):
        return "없음"  # 앞 잠금의 검산 — 이 실행은 아직 검산 전(검토 D4)
    if "tree" not in last:
        return "unfinished"  # 근거를 읽지 못하고 멈춘 마지막 검산
    if (
        same
    ):  # 같은 근거를 본 마지막 검산이 이 실행을 정하기 전에 멈춤(실행 둘 · 잠금 자리 손상 등)
        return "MISMATCH" if st == "MISMATCH" else "broken"
    return "changed"  # 그 뒤 근거가 바뀜 — 다시 검산 필요(검토 D3)


def _runs_summary(prev: dict) -> dict[str, int]:
    out: dict[str, int] = {}
    for rs in prev.values():
        for s in rs.values():
            out[s] = out.get(s, 0) + 1
    return out


def official_summary(
    cfg: Config, snap: Optional[RS.Snap] = None
) -> Optional[dict[str, Any]]:
    """마지막 잠금의 확인 실행 보고(범위마다 판정 · Δ · 95% 구간 · 유효 주) · 다시 잠금의 사실 · 검산 상태.

    state = ok · pending(마지막 잠금의 실행 없음) · failed(끝나지 않은 실행 상태) · broken(why) ·
    changed(잠금 · 보고 파일이 실행 기록의 해시와 다름) · 잠금이 없으면 None(읽기만 · 폴더를 만들지 않음).
    잠금 기록은 흐름과 같은 엄격 검사(latest_lock) · 잠금 · 실행 · 보고 · 검산 기록 모두 카드가 읽은 한 판에서(r4 F16)."""
    snap = read_snap(cfg) if snap is None else snap
    if snap.kind("locks") is None or not RS.lock_ids(snap):
        return None
    lid, lock = RS.latest_lock(snap)
    head = {
        "lock": lid,
        "reason": lock["reason"],
        "previous_lock": lock["previous_lock"],
        "previous_runs": _runs_summary(lock["previous_runs"]),
        "explore_drift": lock["explore_drift"],
    }
    runs = RS.run_ids(snap, lid)
    if not runs:
        return {**head, "state": "pending"}
    if len(runs) != 1:
        return {
            **head,
            "state": "broken",
            "why": "마지막 잠금의 실행 폴더가 하나가 아님",
        }
    rid = runs[0]
    rd = f"locks/{lid}/runs/{rid}"
    st = RS.run_status(snap, lid, rid)
    if st != "OK":
        return {**head, "state": "failed", "status": st}
    try:
        raw = {k: snap.read(f"{rd}/{k}") for k in ("run.json", "report.json")}
        raw["lock.json"] = snap.read(f"locks/{lid}/lock.json")
    except OSError:
        return {**head, "state": "broken", "why": "실행은 끝났는데 보고 파일이 없음"}
    try:
        run = RS.loads(raw["run.json"])
        sha = {k: store.sha256_bytes(v) for k, v in raw.items()}
        if (
            run.get("lock_sha256") != sha["lock.json"]
            or (run.get("files") or {}).get("report.json") != sha["report.json"]
        ):
            return {**head, "state": "changed"}
        rep = RS.loads(raw["report.json"])
        out = {
            **head,
            "state": "ok",
            "run": rid,
            "chosen": str(rep["chosen"]),
            "verify": _verify_status(snap, lid, rid),
            "ranges": {},
        }
        for r in RANGES:
            s, j = rep["summary"][r]["base"], rep["judge"][r]
            x = {
                "label": j["label"],
                "code": j["code"],
                "delta": s["delta"],
                "lo": s["bootstrap"]["lo"],
                "hi": s["bootstrap"]["hi"],
                "valid": s["valid"],
                "scheduled": s["scheduled"],
                "failed": [k for k, ok in j["conditions"].items() if not ok],
                "alt_ok": bool(j["alt_data_ok"]) and all(j["alt_conditions"].values()),
            }
            if (
                x["code"] not in VERDICT_CODES
                or not isinstance(x["label"], str)
                or not all(_num(x[k]) for k in ("delta", "lo", "hi"))
                or not all(
                    isinstance(x[k], int) and not isinstance(x[k], bool)
                    for k in ("valid", "scheduled")
                )
                or not all(isinstance(k, str) for k in x["failed"])
            ):
                return {**head, "state": "broken", "why": "보고 값 형식이 맞지 않음"}
            out["ranges"][r] = x
        return out
    except (ValueError, KeyError, TypeError, AttributeError):
        return {**head, "state": "broken", "why": "보고를 읽을 수 없음"}


def _forward_lock(
    fw: dict[str, Any], snap: RS.Snap, lid: str, lock: dict[str, Any]
) -> dict[str, Any]:
    """전향 기록의 잠금 근거 — 있는 잠금(엄격 읽기 · 실행 때 해시) · 지금 잠금이거나 그 앞 · 같은 설정 해시(반박 검토 N7)."""
    if fw.get("state") != "ok":
        return fw
    try:  # 기록이 가리키는 잠금도 엄격히(기록 명령과 같은 조건 · 검토 D4)
        known = fw["lock"] in RS.lock_ids(snap)
        if known:
            RS.read_lock(snap, fw["lock"])
    except CheckRequired:
        known = False
    ok = (
        known
        and fw["lock"] <= lid
        and fw["recipe_sha256"] == store.sha256_bytes(FL.dumps(lock["recipe"]))
    )
    return {**fw, "lock_ok": ok}


def alt_combo(combo: str) -> str:
    """설정을 바꾼 사례(화면 · 목업 V1 '설정을 바꾸면') — 순위 개선 가중치 0.25(지금이 0.25 면 0.75) · 같은 k."""
    w, k = combo_of(combo)
    return combo_id(0.75 if w == 0.25 else 0.25, k)


def changed_case(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """식 a → 식 b 로 바꿨을 때 범위마다 들어온 · 빠진 후보 · 그 후보의 두 식 항목 점수 · 순서."""
    out = {}
    for r in RANGES:
        ra, rb = a["ranges"][r], b["ranges"][r]
        if ra["status"] != "OK" or rb["status"] != "OK":
            out[r] = {"status": [ra["status"], rb["status"]]}
            continue
        moved = sorted(set(ra["exp"]) ^ set(rb["exp"]))
        out[r] = {
            "status": ["OK", "OK"],
            "exp_a": ra["exp"],
            "exp_b": rb["exp"],
            "in": sorted(set(rb["exp"]) - set(ra["exp"])),
            "out": sorted(set(ra["exp"]) - set(rb["exp"])),
            "why": {
                c: {
                    "name": ra["details"][c]["name"],
                    "a": ra["scores"][c],
                    "b": rb["scores"][c],
                    "a_rank": ra["order_exp"].index(c) + 1,
                    "b_rank": rb["order_exp"].index(c) + 1,
                }
                for c in moved
            },
        }
    return out


def read_snap(cfg: Config) -> RS.Snap:
    """카드가 기대는 연구 폴더 한 판(탐색 · 잠금 · 실행 · 전향 기록 · 검산 기록 · 읽기만 · 폴더를 만들지 않음)."""
    root = Path(cfg.root)
    if os.path.lexists(root / "locks"):
        root = real_root(
            root
        )  # 잠금 자리가 있을 때만(없는 연구 폴더를 만들지 않게 · 끊긴 링크도 있음)
    return RS.read_tree(root, RS.ALL_SUBS)


def screen(
    ctx: H.Context, cfg: Config, snap: Optional[RS.Snap] = None
) -> dict[str, Any]:
    """연구판 카드용 — 이번 주(잠근 식 · 없으면 가안) + 공식 결과 요약. 계산 실패는 state=error(화면은 계속).

    snap = 연구 폴더 한 판 — 식 · 공식 요약 · 검산 상태 · 전향 기록을 모두 이 판에서(r4 F16)."""
    try:
        snap = read_snap(cfg) if snap is None else snap
        combo, kind, lid = CUR.chosen_combo(cfg, snap)
        # 카드 = 한 저장판(같은 끝일) — 그 판 지문이 화면 문맥 지문과 같을 때만(검증자 r2 F7)
        sctx = CUR.context(ctx.db, ctx.end, ctx.is_trading, ctx.filters)
        if sctx.fingerprint != ctx.fingerprint:
            return {
                "state": "error",
                "why": "자료를 읽는 사이 시세 자료가 바뀜 — 다시 열어 주세요",
            }
        week = CUR.this_week(sctx, combo, kind)
        if week["state"] != "ok":
            return week
        alt = alt_combo(combo)
        other = CUR.this_week(sctx, alt, "research")
        week["lock"] = lid
        week["official"] = official_summary(cfg, snap) if kind == "official" else None
        week["forward"] = None
        if kind == "official":
            _lid, lock = RS.latest_lock(snap)
            week["forward"] = _forward_lock(
                FW.forward_view(cfg, week["signal"], snap), snap, lid, lock
            )
        week["alt"] = {
            "combo": alt,
            "weights": other["weights"],
            "ranges": changed_case(week, other),
        }
        return week
    except Exception as e:  # 카드 계산 실패가 POC7-04 검토 화면을 막지 않게
        return {"state": "error", "why": f"{type(e).__name__}: {e}"[:200]}


class ScreenCache:
    """연구판 카드 제공자 — 같은 문맥 · 같은 연구 폴더 상태면 다시 쓰고, 잠금 · 실행 · 기록이 바뀌면 다시 계산
    (반박 검토 1 · 판정 Q8 '일반 화면은 기록을 조회한다').

    연구 폴더는 부를 때마다 한 번만 읽고(한 판) 그 판의 지문을 캐시 열쇠로 · 카드도 그 판으로 계산한다 —
    열쇠와 카드가 같은 바이트에서 나옴 · 읽기 실패(쓰기와 겹침 등)는 오류 카드(페이지는 계속 · r4 F16)."""

    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self._key: Optional[tuple] = None
        self._ctx: Optional[H.Context] = None
        self._week: Optional[dict[str, Any]] = None

    def __call__(self, ctx: H.Context) -> dict[str, Any]:
        try:
            snap = read_snap(self.cfg)
            key = (ctx.fingerprint, snap.digest(RS.ALL_SUBS))
        except Exception as e:  # 열쇠 계산 실패도 카드 오류로(페이지 전체 오류 아님)
            self._key = self._ctx = self._week = None
            return {"state": "error", "why": f"{type(e).__name__}: {e}"[:200]}
        if self._ctx is not ctx or self._key != key or self._week is None:
            week = screen(ctx, self.cfg, snap)
            if (
                week.get("state") == "error"
            ):  # 오류는 저장하지 않음(다음 요청에서 다시 계산)
                self._key = self._ctx = self._week = None
                return week
            self._week = week
            self._ctx, self._key = ctx, key
        return self._week


def for_ticker(week: dict[str, Any], ticker: str) -> Optional[dict[str, Any]]:
    """① 선별식 줄 — 그 ETF 가 든 범위마다 근거(선별 기준일 값) · 두 범위 밖이면 None."""
    if week.get("state") != "ok":
        return None
    rs = {}
    for r in RANGES:
        rg = week["ranges"][r]
        if ticker not in rg["codes"]:
            continue
        d = (rg.get("details") or {}).get(ticker)
        why = next((m[1] for m in rg["missing"] if m[0] == ticker), None)
        rs[r] = {
            "n_range": rg["n_range"],
            "n_comp": rg["n_comp"],
            "status": rg["status"],
            "missing": why,
            "in_base": ticker in (rg.get("base") or []),
            "in_exp": ticker in (rg.get("exp") or []),
            "detail": d,
        }
    if not rs:
        return None
    keys = (
        "signal",
        "detail_end",
        "combo",
        "kind",
        "weights",
        "n_pop",
        "lock",
        "high_has_negative",
    )
    return {**{k: week.get(k) for k in keys}, "ranges": rs}
