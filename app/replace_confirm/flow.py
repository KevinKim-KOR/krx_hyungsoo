"""기록 흐름 — 분모 → 잠금 → 실행(잠금마다 한 번) · 모든 쓰기는 연구 폴더 파일 잠금 안 · 새 파일만 · 원자적.

```text
count   봉인 확인 → 주 기록(선정 시점 · 시작 · 평가 근거 여부) → counts/<id>.json(성과 미계산)
lock    분모 = 코드 기대값(결과 전 고정) · 앞 잠금이 있으면 사유 · 결과를 보았을 수 있는 실행 뒤면 코드 결함 정정만
        → locks/<id>/lock.json(설정 · 봉인 · 코드 · 보관 파일 · 환경 · 분모)
run     마지막 잠금 · 실행 폴더 없음 · 코드 · 보관 파일 · 환경 · 설정 · 봉인 · 분모가 잠금과 같을 때만
        → started.json → 당시 코드 보관 → 두 결과를 임시 이름에 다 씀 → weeks.json · report.json 이름 붙임
        → run.json(OK · 해시) · 실패 = run.json(FAILED · 결과 쓰기를 시작했는지)
```
"""

from __future__ import annotations

import contextlib
import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from app.candidate_compare import population as PO
from app.candidate_compare.flow import run_lock
from app.entry_timing import protocol as EP
from app.entry_timing.protocol import RUN_ID, dumps, inside, new_id, write_once
from app.ml_evidence import store
from app.replace_confirm import study as ST
from app.replace_confirm.protocol import (
    ARCHIVE_EXTRA,
    AVAILABILITY,
    CODE_FILES,
    OFFICIAL,
    PRICE_NOTE,
    SCHEMA,
    SCOPE,
    ZERO_NAME,
    CheckRequired,
    Config,
    recipe,
)

FIXED = (
    "recipe",
    "seal",
    "env",
    "counts",
)  # 결과를 본 뒤 정정 잠금에서 바꿀 수 없는 칸


def norm(obj: Any) -> Any:
    return json.loads(dumps(obj))


def code_hashes(repo: Path) -> dict[str, str]:
    return {rel: store.sha256_file(Path(repo) / rel) for rel in CODE_FILES}


def aux_hashes(repo: Path) -> dict[str, str]:
    return {rel: store.sha256_file(Path(repo) / rel) for rel in ARCHIVE_EXTRA}


def _write(root: Path, path: Path, obj: Any) -> str:
    inside(root, path.parent, make=True)
    return write_once(root, path, dumps(obj))


def load(cfg: Config) -> tuple[PO.Data, list[dict[str, Any]], dict, dict]:
    """봉인 확인(전후 같음) → 주 기록 → 분모 · 봉인 요약."""
    data = PO.load(cfg.compare())
    weeks = ST.week_records(data, cfg)
    return data, weeks, norm(ST.counts(weeks, cfg)), norm(data.panel.seal)


def lock_ids(root: Path) -> list[str]:
    d = root / "locks"
    if not d.exists():
        return []
    inside(root, d)
    return sorted(
        p.name
        for p in d.iterdir()
        if RUN_ID.fullmatch(p.name) and p.is_dir() and not p.is_symlink()
    )


def read_lock(root: Path, lid: str) -> tuple[bytes, dict[str, Any]]:
    raw = EP.read_inside(root, root / "locks" / lid / "lock.json")
    rec = json.loads(raw.decode("utf-8"))
    if rec.get("schema") != SCHEMA["lock"] or rec.get("id") != lid:
        raise CheckRequired(f"잠금 형식이 다름: {lid}")
    return raw, rec


def run_state(root: Path, lid: str) -> str:
    """NONE = 실행 폴더 없음 · STARTED = 시작 표지만 · 그 밖 = run.json status."""
    d = root / "locks" / lid / "run"
    if not os.path.lexists(d):
        return "NONE"
    f = d / "run.json"
    if not f.exists():
        return "STARTED"
    return str(EP.read_json_inside(root, f).get("status"))


def count(cfg: Config, now: datetime) -> dict[str, Any]:
    with run_lock(cfg.root) as root:
        _, _, cnt, seal = load(cfg)
        rid = new_id(now)
        rec = {
            "schema": SCHEMA["count"],
            "id": rid,
            "created_at": now.isoformat(),
            "seal": seal,
            "counts": cnt,
            "code": code_hashes(cfg.repo),
        }
        _write(root, root / "counts" / f"{rid}.json", rec)
        return rec


# 결과가 없는 실행 폴더에 남을 수 있는 이름 — 시작 표지 · 실행 기록 · 그 둘의 프로그램 임시 이름(fullmatch)
QUIET = {"started.json", "run.json"}
QUIET_TMP = re.compile(r"\.(started|run)\.json\.[0-9a-f]{32}\.tmp")


def results_seen(root: Path, lid: str) -> bool:
    """결과를 보았을 수 있는 실행(검증자 r1 F1) — 아래 셋이 모두 아닐 때만 '결과를 보지 않은 실행'.

    ① OK ② 실행 폴더에 시작 표지 · 실행 기록 · 그 임시 이름 밖의 항목이 하나라도 있음(결과 임시 파일 · 조각 ·
    결과 파일 · 모르는 이름 = 봄) ③ 실행 기록이 있는데 'FAILED · 결과 쓰기 전(results_written = false)'이 아님.
    결과를 보지 않은 실행(결과 쓰기 전 실패 · 시작 표지만)은 사유만으로 다시 잠근다.
    """
    state = run_state(root, lid)
    if state == "NONE":
        return False
    if state == "OK":
        return True
    d = inside(root, root / "locks" / lid / "run")
    if any(
        p.name not in QUIET and not QUIET_TMP.fullmatch(p.name) for p in d.iterdir()
    ):
        return True
    if state == "STARTED":
        return False
    rec = EP.read_json_inside(root, d / "run.json")
    return not (rec.get("status") == "FAILED" and rec.get("results_written") is False)


def _relock_guard(root: Path, prev: list[str], rec: dict[str, Any]) -> None:
    """앞 잠금 중 결과를 보았을 수 있는 실행이 있으면 = 코드 결함 정정만(설정 · 봉인 · 환경 · 분모 같음)."""
    for p in prev:
        if not results_seen(root, p):
            continue
        _, pl = read_lock(root, p)
        if any(pl[k] != rec[k] for k in FIXED):
            raise CheckRequired(
                f"결과를 본 잠금({p}) 뒤에는 설정 · 봉인 · 환경 · 분모를 바꿀 수 없음 — 코드 결함 정정만"
            )
        if pl["code"] == rec["code"] and pl["aux_code"] == rec["aux_code"]:
            raise CheckRequired(
                f"코드가 앞 잠금({p})과 같음 — 정정 잠금은 코드 결함 정정만"
            )


def lock(cfg: Config, now: datetime, reason: Optional[str] = None) -> dict[str, Any]:
    with run_lock(cfg.root) as root:
        prev = lock_ids(root)
        if prev and not reason:
            raise CheckRequired("앞 잠금이 있음 — 다시 잠그려면 사유(--reason)")
        if reason and not prev:
            raise CheckRequired("앞 잠금이 없는데 사유를 적음")
        if cfg.expected is None:
            raise CheckRequired(
                "분모 기대값이 비어 있음 — count 실측을 protocol.EXPECTED 에 적은 뒤"
            )
        for span, want in (cfg.decided or {}).items():
            got = {k: norm(cfg.expected).get(span, {}).get(k) for k in want}
            if got != norm(want):
                raise CheckRequired(
                    f"분모 기대값이 판정서 분모와 다름({span}: {got} ≠ {want})"
                )
        _, _, cnt, seal = load(cfg)
        if cnt != norm(cfg.expected):
            raise CheckRequired(
                "분모가 기대값과 다름 — 결과를 보기 전 고정한 값과 맞춰야 잠금"
            )
        lid = new_id(now)
        if prev and lid <= prev[-1]:
            raise CheckRequired("새 잠금 id 가 마지막 순서가 아님(시계 확인)")
        rec = norm(
            {
                "schema": SCHEMA["lock"],
                "id": lid,
                "created_at": now.isoformat(),
                "reason": reason,
                "previous_lock": prev[-1] if prev else None,
                "recipe": recipe(cfg),
                "seal": seal,
                "code": code_hashes(cfg.repo),
                "aux_code": aux_hashes(cfg.repo),
                "env": EP.env(),
                "counts": cnt,
            }
        )
        _relock_guard(root, prev, rec)
        tmp = (
            root / "locks" / f".{lid}.tmp"
        )  # 점 이름 = 잠금 목록에 안 잡힘 · 다 쓴 뒤 한 번에 이름 바꿈
        _write(root, tmp / "lock.json", rec)
        d = root / "locks" / lid
        if os.path.lexists(d):
            raise CheckRequired(f"같은 이름의 잠금 폴더가 이미 있음: {lid}")
        os.rename(tmp, d)
        inside(root, d)
        return rec


def archive(root: Path, repo: Path, lid: str, rid: str, now: datetime) -> str:
    """실행 당시 코드 보관(잠금 대상 + 보관 파일) · 반환 = manifest 해시."""
    base = root / "code_archive" / lid
    files: dict[str, str] = {}
    for rel in sorted(set(CODE_FILES) | set(ARCHIVE_EXTRA)):
        dst = base / "files" / rel
        inside(root, dst.parent, make=True)
        files[rel] = write_once(root, dst, (Path(repo) / rel).read_bytes())
    manifest = {
        "schema": SCHEMA["archive"],
        "lock": lid,
        "run": rid,
        "created_at": now.isoformat(),
        "files": files,
    }
    return write_once(root, base / "manifest.json", dumps(manifest))


def _failed(
    root: Path,
    d: Path,
    rid: str,
    lid: str,
    now: datetime,
    e: BaseException,
    written: bool,
) -> None:
    """실패 기록 · written = 결과 쓰기를 시작한 뒤 실패(= 결과를 보았을 수 있음 · F1)."""
    with contextlib.suppress(Exception):
        _write(
            root,
            d / "run.json",
            {
                "schema": SCHEMA["run"],
                "id": rid,
                "lock": lid,
                "status": "FAILED",
                "created_at": now.isoformat(),
                "error": f"{type(e).__name__}: {e}"[:300],
                "results_written": written,
            },
        )


def _check_lock(cfg: Config, lk: dict[str, Any]) -> None:
    if lk["code"] != norm(code_hashes(cfg.repo)):
        raise CheckRequired("코드가 잠금과 다름")
    if lk["aux_code"] != norm(aux_hashes(cfg.repo)):
        raise CheckRequired("보관 파일(검산 · 명령)이 잠금과 다름")
    if lk["env"] != norm(EP.env()):
        raise CheckRequired("환경이 잠금과 다름")
    if lk["recipe"] != norm(recipe(cfg)):
        raise CheckRequired("설정이 잠금과 다름")
    if cfg.expected is not None and norm(cfg.expected) != lk["counts"]:
        raise CheckRequired("코드에 고정한 분모 기대값이 잠금 분모와 다름")


def report_doc(
    lk: dict, lid: str, rid: str, now: datetime, got: dict, weeks: list
) -> dict[str, Any]:
    cnt = lk["counts"][OFFICIAL]
    label = (
        f"월간 우위 교체 · 이 표본에서 {cnt['common']}주 모두 교체"
        if cnt["monthly_swaps"] == cnt["common"]
        else f"월간 우위 교체 · {cnt['common']}주 중 {cnt['monthly_swaps']}주 교체"
    )
    d1m = [
        w["d_1m"]
        for w in weeks
        if w["span"] == OFFICIAL and w["common"] and "d_1m" in w
    ]
    return {
        "schema": SCHEMA["report"],
        "lock": lid,
        "run": rid,
        "created_at": now.isoformat(),
        "note": PRICE_NOTE,
        "zero_name": ZERO_NAME,
        "availability": AVAILABILITY,
        "scope": SCOPE,
        "monthly_label": label,
        "d1m_min": min(d1m) if d1m else None,
        "counts": lk["counts"],
        "summary": got["summary"],
        "judgment": got["judgment"],
        "cases": got["cases"],
    }


def run(cfg: Config, now: datetime) -> dict[str, Any]:
    with run_lock(cfg.root) as root:
        prev = lock_ids(root)
        if not prev:
            raise CheckRequired("잠금이 없음")
        lid = prev[-1]
        lock_raw, lk = read_lock(root, lid)
        if run_state(root, lid) != "NONE":
            raise CheckRequired(
                "이 잠금으로 이미 실행함 — 다시 실행은 사유를 적은 새 잠금으로만"
            )
        _check_lock(cfg, lk)
        data, weeks, cnt, seal = load(cfg)
        if seal != lk["seal"]:
            raise CheckRequired("봉인 판이 잠금과 다름")
        if cnt != lk["counts"]:
            raise CheckRequired("분모가 잠금과 다름")
        rid = new_id(now)
        d = root / "locks" / lid / "run"
        inside(root, d, make=True)
        write_once(
            root,
            d / "started.json",
            dumps({"id": rid, "lock": lid, "at": now.isoformat()}),
        )
        written = False
        try:
            arch = archive(root, cfg.repo, lid, rid, now)
            got = ST.compute(data, weeks, lk["counts"], cfg)
            report = report_doc(lk, lid, rid, now, got, weeks)
            files = {
                "weeks.json": dumps(
                    {
                        "schema": SCHEMA["weeks"],
                        "lock": lid,
                        "run": rid,
                        "weeks": weeks,
                        "rows": got["rows"],
                    }
                ),
                "report.json": dumps(report),
            }
            if EP.read_inside(root, root / "locks" / lid / "lock.json") != lock_raw:
                raise CheckRequired("잠금 파일이 실행 중 바뀜")
            written = True  # 여기부터 실패 = 결과를 보았을 수 있는 실행(F1)
            # 두 결과를 임시 이름에 다 쓴 뒤 이름 붙임 · 실패해도 다 쓴 임시 파일은 남긴다(남은 임시 = 결과를 본 실행)
            staged = {n: EP.stage_once(root, d / n, b) for n, b in files.items()}
            for n, tmp in staged.items():
                EP.link_name(root, tmp, d / n)
            for tmp in staged.values():
                EP.discard(root, tmp)
            hashes = {n: store.sha256_bytes(b) for n, b in files.items()}
            run_rec = {
                "schema": SCHEMA["run"],
                "id": rid,
                "lock": lid,
                "status": "OK",
                "created_at": now.isoformat(),
                "files": hashes,
                "lock_sha256": store.sha256_bytes(lock_raw),
                "archive_sha256": arch,
            }
            _write(root, d / "run.json", run_rec)
        except BaseException as e:  # Ctrl-C · 쓰기 실패 포함
            _failed(root, d, rid, lid, now, e, written)
            raise
        return {"run": run_rec, "report": norm(report)}
