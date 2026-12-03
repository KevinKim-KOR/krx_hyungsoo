"""기록 흐름 — 분모 세기 → 잠금 → 실행(잠금마다 한 번) · 계산 경로만(PLAN §4 · §6 · 기록 · 글은 다른 파일).

```text
count   봉인 → 주 기록(선정 · 짝 · 변동성 비교까지 · 가격 평가 없음) → 분모 + 짝 수 → counts/<id>.json
lock    판정 값 = PLAN 판정 값 · 분모 = protocol.EXPECTED(결과를 보기 전 고정) · 앞 잠금이 있으면 사유
        결과를 본 잠금 뒤에는 코드 결함 정정만 → locks/<id>/weeks.json · lock.json
run     마지막 잠금 · 실행 폴더 없음 · 판정 값 · 코드 · 환경 · 설정 · 봉인 · 주 기록이 잠금과 같을 때만
        → started.json → 당시 코드 보관 → rows · report.json · report.md → run.json(OK · 해시)
        중단 · 오류 = run.json(FAILED) · 다시 하려면 사유를 적은 새 잠금
모든 쓰기  연구 폴더 파일 잠금(.run.lock) 안 · 새 파일만 · 원자적
```
"""

from __future__ import annotations

import contextlib
import importlib.metadata
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from app.candidate_compare import population as PO
from app.candidate_compare.flow import run_lock
from app.candidate_volatility import evaluate as EV
from app.candidate_volatility import records as RR
from app.candidate_volatility import report as RP
from app.candidate_volatility import study as ST
from app.candidate_volatility.protocol import (
    CODE_FILES,
    OFFICIAL,
    PRICE_NOTE,
    RANGES,
    SCHEMA,
    CheckRequired,
    Config,
    check_decided,
    recipe,
)
from app.entry_timing import data as DA
from app.entry_timing.protocol import dumps, inside, new_id, write_once
from app.ml_evidence import store


def code_hashes(repo: Path) -> dict[str, str]:
    return {rel: store.sha256_file(Path(repo) / rel) for rel in CODE_FILES}


def env() -> dict[str, Any]:
    out: dict[str, Any] = {"python": sys.version.split()[0]}
    try:
        out["numpy"] = importlib.metadata.version("numpy")
    except importlib.metadata.PackageNotFoundError:
        out["numpy"] = None
    return out


def norm(obj: Any) -> Any:
    return json.loads(dumps(obj))


SEAL_KEYS = ("file_sha256", "content_sha256", "member_dates", "first_date", "last_date")


def seal(cfg: Config) -> dict[str, Any]:
    """봉인 판 요약(POC7-05 `flow.seal` 과 같은 칸 · 그 파일을 부르지 않음 — 잠금 대상 밖 의존을 줄임)."""
    got = DA._verify(cfg.scoring().compare().entry_timing())
    return {k: got[k] for k in SEAL_KEYS}


def load(cfg: Config) -> PO.Data:
    return PO.load(cfg.scoring().compare())


def _write(root: Path, path: Path, obj: Any) -> str:
    inside(root, path.parent, make=True)
    return write_once(root, path, dumps(obj))


def count(cfg: Config, now: datetime) -> dict[str, Any]:
    """분모 — 가격 평가 없이 주 기록 · 범위 · 비교 가능 후보 · 짝 · 변동성 비교(선정 시점)까지."""
    check_decided()
    with run_lock(cfg.root) as root:
        data = load(cfg)
        weeks = ST.build_weeks(data, cfg)
        rid = new_id(now)
        rec = {
            "schema": SCHEMA["count"],
            "id": rid,
            "created_at": now.isoformat(),
            "seal": seal(cfg),
            "counts": ST.counts(weeks, cfg),
            "code": code_hashes(cfg.repo),
        }
        _write(root, root / "counts" / f"{rid}.json", rec)
        return rec


SEEN = ("OK", "RESULTS", "BROKEN")  # 결과를 보았을 수 있는 실행 상태


def _relock_guard(fs: Any, prev: list[str], rec: dict[str, Any]) -> None:
    """결과를 본 뒤의 정정 잠금 = 코드 결함 정정만(설정 · 봉인 · 환경 · 분모 같음 · 코드는 앞 잠금 모두와 다름)."""
    seen = [p for p in prev if RR.run_state(fs, p) in SEEN]
    if not seen:
        return
    for p in prev:
        _, pl = RR.read_lock(fs, p)
        if p in seen and any(
            pl[k] != rec[k] for k in ("recipe", "seal", "env", "counts")
        ):
            raise CheckRequired(
                f"결과를 본 잠금({p}) 뒤에는 설정 · 봉인 · 환경 · 분모를 바꿀 수 없음 — 코드 결함 정정만"
            )
        if pl["code"] == rec["code"]:
            raise CheckRequired(
                f"코드가 앞 잠금({p})과 같음 — 결과를 본 뒤의 정정 잠금은 코드 결함 정정만"
            )


def lock(cfg: Config, now: datetime, reason: Optional[str] = None) -> dict[str, Any]:
    """잠금 — 판정 값 = PLAN 판정 · 분모 = 기대값 · 앞 잠금이 있으면 사유 · 결과를 본 뒤면 코드 결함 정정만."""
    check_decided()
    with run_lock(cfg.root) as root:
        fs = RR.DiskFS(root)
        prev = RR.ids(fs, "locks", dirs=True) if fs.kind("locks") else []
        if prev and not reason:
            raise CheckRequired("앞 잠금이 있음 — 다시 잠그려면 사유(--reason)")
        if reason and not prev:
            raise CheckRequired("앞 잠금이 없는데 사유를 적음")
        if cfg.expected is None:
            raise CheckRequired(
                "분모 기대값이 비어 있음 — count 실측을 protocol.EXPECTED 에 적은 뒤"
            )
        data = load(cfg)
        weeks = ST.build_weeks(data, cfg)
        cnt = norm(ST.counts(weeks, cfg))
        if cnt != norm(cfg.expected):
            raise CheckRequired(
                "분모가 기대값과 다름 — 결과를 보기 전 고정한 값과 맞춰야 잠금"
            )
        lid = new_id(now)
        if prev and lid <= prev[-1]:
            raise CheckRequired("새 잠금 id 가 마지막 순서가 아님(시계 확인)")
        body = dumps(weeks)
        rec = {
            "schema": SCHEMA["lock"],
            "id": lid,
            "created_at": now.isoformat(),
            "reason": reason,
            "previous_lock": prev[-1] if prev else None,
            "previous_run": RR.run_state(fs, prev[-1]) if prev else None,
            "recipe": recipe(cfg),
            "seal": seal(cfg),
            "code": code_hashes(cfg.repo),
            "env": env(),
            "counts": cnt,
            "weeks_sha256": store.sha256_bytes(body),
        }
        _relock_guard(fs, prev, norm(rec))
        bad = RR.lock_shape(norm(rec), lid)
        if bad:
            raise CheckRequired(f"잠금 형식: {bad[0]}")
        d = root / "locks" / lid
        inside(root, d, make=True)
        write_once(root, d / "weeks.json", body)
        _write(root, d / "lock.json", rec)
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


def _check_turns(rep: dict, lk: dict) -> None:
    """교체 분모 = 잠금 분모(가격 결과가 바꾸지 못함 · 연속 예정 신호 주가 모두 선정 OK)."""
    for span, per in rep["spans"].items():
        for r in RANGES:
            want = lk["counts"]["weeks"][span][r]["turn_pairs"]
            got = per[r]["turnover"]["weeks"]
            if got != want:
                raise CheckRequired(f"{span} {r} 교체 분모 {got} ≠ 잠금 {want}")


def compute(data: PO.Data, weeks: list[dict], cfg: Config) -> dict[str, Any]:
    """구간마다 행 · 요약 · (공식 구간) 판정 · 손 계산 사례."""
    rows = {span: EV.evaluate(data, weeks, span) for span in cfg.spans}
    return {
        "rows": rows,
        "spans": {s: ST.span_report(weeks, rows[s], s) for s in cfg.spans},
        "worked": ST.worked(data, weeks, rows[OFFICIAL]),
    }


def run(cfg: Config, now: datetime) -> dict[str, Any]:
    """실행 — 잠금과 같은 입력일 때만 · 잠금마다 한 번 · 범위마다 판정."""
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
        if lk["recipe"] != norm(recipe(cfg)):
            raise CheckRequired("설정이 잠금과 다름")
        data = load(cfg)
        if lk["seal"] != norm(seal(cfg)):
            raise CheckRequired("봉인 판이 잠금과 다름")
        weeks = ST.build_weeks(data, cfg)
        body = dumps(weeks)
        if store.sha256_bytes(body) != lk["weeks_sha256"]:
            raise CheckRequired("주 기록이 잠금과 다름")
        try:
            locked = fs.read(f"locks/{lid}/weeks.json")
        except OSError as e:
            raise CheckRequired(f"잠금 주 기록 파일을 읽을 수 없음: {lid}") from e
        if locked != body:
            raise CheckRequired("잠금 주 기록 파일이 다시 만든 주 기록과 다름")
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
            got = compute(data, weeks, cfg)
            _check_turns(got, lk)
            report = {
                "schema": SCHEMA["report"],
                "lock": lid,
                "run": rid,
                "created_at": now.isoformat(),
                "note": PRICE_NOTE,
                "official": OFFICIAL,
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
            }
            bad = RR.run_shape(norm(run_rec), lid)
            if bad:
                raise CheckRequired(f"실행 기록 형식: {bad[0]}")
            _write(root, d / "run.json", run_rec)
        except BaseException as e:  # Ctrl-C · 쓰기 실패 포함
            _failed(root, d, rid, lid, now, e)
            raise
        return {"run": run_rec, "report": report}
