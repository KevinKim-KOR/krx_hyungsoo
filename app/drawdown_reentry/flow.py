"""기록 흐름 — 분모 → 잠금(입력 사본) → 실행(잠금마다 한 번) · 계산 경로만(PLAN §4 · §6 · 판정 §4-4 · §5).

```text
count   봉인 · 코스피 원본 해시 → 축 대조 → 사례 · 묶음 · 종가 신호 분류(성과 미계산) → counts/<id>.json
lock    판정 값 = PLAN 판정 값 · 분모 = 기대값(결과 전 고정) · 앞 잠금이 있으면 사유 · 결과를 본 뒤면 코드 결함 정정만
        → locks/<id>/kospi_used.json(축 끝까지의 행) · lock.json(입력 사본 날짜 · 행 수 · 해시)
run     마지막 잠금 · 실행 폴더 없음 · 판정 값 · 코드 · 환경 · 설정 · 봉인 · 잠긴 입력 사본 해시 · 분모가 잠금과 같을 때만
        → started.json → 당시 코드 보관 → rows · report.json · report.md → run.json(OK · 해시)
        중단 · 오류 = run.json(FAILED) · 다시 하려면 사유를 적은 새 잠금
모든 쓰기  연구 폴더 파일 잠금(.run.lock) 안 · 새 파일만 · 원자적
```
"""

from __future__ import annotations

import contextlib
import importlib.metadata
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from app.candidate_compare.flow import run_lock
from app.drawdown_reentry import data as DT
from app.drawdown_reentry import records as RR
from app.drawdown_reentry import report as RP
from app.drawdown_reentry import study as ST
from app.drawdown_reentry.protocol import (
    ARCHIVE_EXTRA,
    AVAILABILITY,
    CODE_FILES,
    INPUT_FILE,
    OFFICIAL,
    PRICE_NOTE,
    SCHEMA,
    SPANS,
    CheckRequired,
    Config,
    check_decided,
    recipe,
)
from app.entry_timing.protocol import dumps, inside, new_id, write_once
from app.ml_evidence import store


def code_hashes(repo: Path) -> dict[str, str]:
    return {rel: store.sha256_file(Path(repo) / rel) for rel in CODE_FILES}


def aux_hashes(repo: Path) -> dict[str, str]:
    """보관만 하는 파일(기록 · 글 · 명령) 해시 — 잠금에 따로 두어 결과 뒤 그 파일만의 결함 정정도 구분."""
    return {rel: store.sha256_file(Path(repo) / rel) for rel in ARCHIVE_EXTRA}


def env() -> dict[str, Any]:
    out: dict[str, Any] = {"python": sys.version.split()[0]}
    try:
        out["numpy"] = importlib.metadata.version("numpy")
    except importlib.metadata.PackageNotFoundError:
        out["numpy"] = None
    return out


def norm(obj: Any) -> Any:
    return json.loads(dumps(obj))


def _write(root: Path, path: Path, obj: Any) -> str:
    inside(root, path.parent, make=True)
    return write_once(root, path, dumps(obj))


def _from_source(cfg: Config) -> tuple[dict, dict, DT.Line]:
    """원본 → 입력 사본 내용 · 069500 · 공통 구간(count · lock)."""
    doc = DT.input_doc(cfg, DT.read_source(cfg))
    etf = DT.load_etf(cfg)
    return doc, etf, DT.make_line(etf, doc, cfg)


def count(cfg: Config, now: datetime) -> dict[str, Any]:
    """분모 — 성과 계산 없이 자료 점검 · 사례 · 묶음 · 종가 신호 분류까지."""
    check_decided()
    with run_lock(cfg.root) as root:
        _, etf, line = _from_source(cfg)
        rid = new_id(now)
        rec = {
            "schema": SCHEMA["count"],
            "id": rid,
            "created_at": now.isoformat(),
            "seal": etf["seal"],
            "counts": ST.counts(ST.build_cases(line), line),
            "code": code_hashes(cfg.repo),
        }
        _write(root, root / "counts" / f"{rid}.json", rec)
        return rec


SEEN = ("OK", "RESULTS", "BROKEN")  # 결과를 보았을 수 있는 실행 상태
FIXED = ("recipe", "seal", "env", "counts", "input")


def _seen(fs: Any, prev: list[str]) -> list[str]:
    """결과를 보았을 수 있는 잠금 — 실행 상태 · 당시 코드 보관 · 검산 기록 중 하나라도(폴더를 지워도 남는 흔적)."""
    arch = RR.ids(fs, "code_archive", dirs=True) if fs.kind("code_archive") else []
    orphan = sorted(set(arch) - set(prev))
    if orphan:
        raise CheckRequired(
            f"잠금 폴더가 없는 당시 코드 보관이 있음({orphan[0]}) — 지운 잠금 확인 필요"
        )
    checked = set()
    for vid in RR.ids(fs, "verify", dirs=False) if fs.kind("verify") else []:
        _, rec = RR.record(fs, f"verify/{vid}.json")
        checked.add(rec.get("lock"))
    return [p for p in prev if RR.run_state(fs, p) in SEEN or p in arch or p in checked]


def _relock_guard(fs: Any, prev: list[str], rec: dict[str, Any]) -> None:
    """결과를 본 뒤의 정정 잠금 = 코드 결함 정정만(설정 · 봉인 · 환경 · 분모 · 입력 같음 · 코드는 앞 잠금 모두와 다름)."""
    seen = _seen(fs, prev)
    if not seen:
        return
    for p in prev:
        _, pl = RR.read_lock(fs, p)
        if p in seen and any(pl[k] != rec[k] for k in FIXED):
            raise CheckRequired(
                f"결과를 본 잠금({p}) 뒤에는 설정 · 봉인 · 환경 · 분모 · 입력을 바꿀 수 없음 — 코드 결함 정정만"
            )
        if pl["code"] == rec["code"] and pl["aux_code"] == rec["aux_code"]:
            raise CheckRequired(
                f"코드가 앞 잠금({p})과 같음 — 결과를 본 뒤의 정정 잠금은 코드 결함 정정만"
            )


def lock(cfg: Config, now: datetime, reason: Optional[str] = None) -> dict[str, Any]:
    """잠금 — 판정 값 = PLAN 판정 · 분모 = 기대값 · 입력 사본 복사 · 앞 잠금이 있으면 사유."""
    check_decided()
    with run_lock(cfg.root) as root:
        fs = RR.DiskFS(root)
        prev = RR.ids(fs, "locks", dirs=True) if fs.kind("locks") else []
        if prev and not reason:
            raise CheckRequired("앞 잠금이 있음 — 다시 잠그려면 사유(--reason)")
        if reason and not prev:
            raise CheckRequired("앞 잠금이 없는데 사유를 적음")
        want = cfg.want()
        if want is None:
            raise CheckRequired(
                "분모 기대값이 비어 있음 — count 실측을 protocol.EXPECTED 에 적은 뒤"
            )
        doc, etf, line = _from_source(cfg)
        cnt = norm(ST.counts(ST.build_cases(line), line))
        if cnt != norm(want):
            raise CheckRequired(
                "분모가 기대값과 다름 — 결과를 보기 전 고정한 값과 맞춰야 잠금"
            )
        lid = new_id(now)
        if prev and lid <= prev[-1]:
            raise CheckRequired("새 잠금 id 가 마지막 순서가 아님(시계 확인)")
        body = dumps(doc)
        rows = doc["rows"]
        rec = {
            "schema": SCHEMA["lock"],
            "id": lid,
            "created_at": now.isoformat(),
            "reason": reason,
            "previous_lock": prev[-1] if prev else None,
            "previous_run": RR.run_state(fs, prev[-1]) if prev else None,
            "recipe": recipe(cfg),
            "seal": etf["seal"],
            "code": code_hashes(cfg.repo),
            "aux_code": aux_hashes(cfg.repo),
            "env": env(),
            "counts": cnt,
            "input": {
                "file": INPUT_FILE,
                "sha256": store.sha256_bytes(body),
                "rows": len(rows),
                "first": rows[0][0],
                "last": rows[-1][0],
                "source_sha256": doc["source_sha256"],
            },
        }
        _relock_guard(fs, prev, norm(rec))
        bad = RR.lock_shape(norm(rec), lid)
        if bad:
            raise CheckRequired(f"잠금 형식: {bad[0]}")
        # 임시 이름(점으로 시작 · 잠금 목록에 안 잡힘)에 두 파일을 다 쓴 뒤 한 번에 이름을 바꾼다(반쯤 쓴 잠금 없음)
        tmp = root / "locks" / f".{lid}.tmp"
        inside(root, tmp, make=True)
        write_once(root, tmp / INPUT_FILE, body)
        _write(root, tmp / "lock.json", rec)
        d = root / "locks" / lid
        if os.path.lexists(d):
            raise CheckRequired(f"같은 이름의 잠금 폴더가 이미 있음: {lid}")
        os.rename(tmp, d)
        inside(root, d)
        return rec


def _failed(
    root: Path, d: Path, rid: str, lid: str, now: datetime, e: BaseException
) -> None:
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
            },
        )


def locked_line(
    fs: Any, lid: str, lk: dict[str, Any], cfg: Config
) -> tuple[DT.Line, bool]:
    """잠긴 입력 사본(해시 = 잠금 · 원본 해시 = 코드 고정값) · 봉인(= 잠금) → 공통 구간 · 원본 다시 대조 여부.

    원본 파일이 있으면 그 해시가 사본의 원본 해시와 같아야 하고, 원본에서 다시 만든 사본이 바이트로 같아야 한다.
    원본이 없으면(다른 연구 폴더가 지워짐 · D2) 잠긴 사본만으로 진행하고 대조 안 함을 기록한다.
    """
    try:
        raw = fs.read(f"locks/{lid}/{INPUT_FILE}")
    except OSError as e:
        raise CheckRequired(f"잠긴 입력 사본을 읽을 수 없음: {lid}") from e
    if store.sha256_bytes(raw) != lk["input"]["sha256"]:
        raise CheckRequired("잠긴 입력 사본 해시가 잠금과 다름")
    doc = DT.parse_input(raw, cfg)
    src = doc["source_sha256"]
    if src != lk["input"]["source_sha256"] or (
        cfg.kospi_sha is not None and src != cfg.kospi_sha
    ):
        raise CheckRequired("잠긴 입력 사본의 원본 해시가 잠금 · 코드 고정값과 다름")
    checked = Path(cfg.kospi_src).is_file()
    if checked:
        if store.sha256_file(Path(cfg.kospi_src)) != src:
            raise CheckRequired("코스피 원본이 잠금 때 원본과 다름")
        if dumps(DT.input_doc(cfg, DT.read_source(cfg))) != raw:
            raise CheckRequired("잠긴 입력 사본이 원본에서 다시 만든 사본과 다름")
    etf = DT.load_etf(cfg)
    if lk["seal"] != norm(etf["seal"]):
        raise CheckRequired("봉인 판이 잠금과 다름")
    return DT.make_line(etf, doc, cfg), checked


def compute(line: DT.Line, cases: list[dict[str, Any]]) -> dict[str, Any]:
    """관찰 완료 사례 행 · 구간 요약 · (공식 구간) 판정 · 손 계산 사례."""
    rows = [ST.evaluate(line, c) for c in cases if c["e"] is not None]
    return {
        "rows": rows,
        "spans": {span: ST.summarize(rows, span) for span in SPANS},
        "worked": ST.worked(line, cases, rows),
    }


def run(cfg: Config, now: datetime) -> dict[str, Any]:
    """실행 — 잠금과 같은 입력일 때만 · 잠금마다 한 번."""
    check_decided()
    with run_lock(cfg.root) as root:
        fs = RR.DiskFS(root)
        lid, lock_raw, lk = RR.latest_lock_raw(fs)  # 확인 · 해시 = 같은 바이트
        if RR.run_state(fs, lid) != "NONE":
            raise CheckRequired(
                "이 잠금으로 이미 실행함 — 다시 실행은 사유를 적은 새 잠금으로만"
            )
        if lk["code"] != norm(code_hashes(cfg.repo)):
            raise CheckRequired("코드가 잠금과 다름")
        if lk["env"] != norm(env()):
            raise CheckRequired("환경이 잠금과 다름")
        if lk["aux_code"] != norm(aux_hashes(cfg.repo)):
            raise CheckRequired("기록 · 글 · 명령 파일이 잠금과 다름")
        if lk["recipe"] != norm(recipe(cfg)):
            raise CheckRequired("설정이 잠금과 다름")
        want = cfg.want()
        if want is not None and norm(want) != lk["counts"]:
            raise CheckRequired("코드에 고정한 분모 기대값이 잠금 분모와 다름")
        line, checked = locked_line(fs, lid, lk, cfg)
        cases = ST.build_cases(line)
        if norm(ST.counts(cases, line)) != lk["counts"]:
            raise CheckRequired("분모가 잠금과 다름")
        rid = new_id(now)
        d = root / "locks" / lid / "run"
        inside(root, d, make=True)
        write_once(
            root,
            d / "started.json",
            dumps({"id": rid, "lock": lid, "at": now.isoformat()}),
        )
        try:
            arch = RR.archive(root, cfg.repo, lid, rid, now)
            if RR.archived_code(root, lid) != lk["code"]:
                raise CheckRequired("보관한 코드가 잠금 코드와 다름")
            got = compute(line, cases)
            report = {
                "schema": SCHEMA["report"],
                "lock": lid,
                "run": rid,
                "created_at": now.isoformat(),
                "note": PRICE_NOTE,
                "availability": AVAILABILITY,
                "official": OFFICIAL,
                "counts": lk["counts"],
                "spans": got["spans"],
                "worked": got["worked"],
            }
            files = {
                "rows.json": dumps(got["rows"]),
                "report.json": dumps(report),
                "report.md": RP.report_md(norm(report)).encode("utf-8"),
            }
            if fs.read(f"locks/{lid}/lock.json") != lock_raw:
                raise CheckRequired("잠금 파일이 실행 중 바뀜")
            hashes = {name: write_once(root, d / name, b) for name, b in files.items()}
            run_rec = {
                "schema": SCHEMA["run"],
                "id": rid,
                "lock": lid,
                "status": "OK",
                "created_at": now.isoformat(),
                "files": hashes,
                "lock_sha256": RR.sha(lock_raw),
                "archive_sha256": arch,
                "source_checked": checked,
            }
            bad = RR.run_shape(norm(run_rec), lid)
            if bad:
                raise CheckRequired(f"실행 기록 형식: {bad[0]}")
            _write(root, d / "run.json", run_rec)
        except BaseException as e:  # Ctrl-C · 쓰기 실패 포함
            _failed(root, d, rid, lid, now, e)
            raise
        return {"run": run_rec, "report": report}
