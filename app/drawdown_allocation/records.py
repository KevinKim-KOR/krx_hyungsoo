"""기록 형식 · 엄격 읽기 · 당시 코드 보관 — 쓰기 전 검사와 읽기가 같은 함수(PLAN §4 · §6).

```text
counts/<id>.json                       분모(확인 구간 성과 · 노출 · 신호 미계산)
locks/<id>/lock.json · kospi_used.json 잠금(설정 · 판정 값 · 코드 · 환경 · 봉인 · 입력 사본 · 분모)
locks/<id>/run/                        잠금마다 실행 하나 — started.json → 결과 파일 →
                                       run.json(OK · 파일 · 잠금 · 보관 해시)
code_archive/<lock>/                   실행 당시 코드(잠금 대상 + 기록 · 글 · 명령 +
                                       불러와 있던 app.* 전체) · manifest.json
verify/<id>.json                       검산(이름 순서 = 쓴 순서)
```
POC7-10 `drawdown_reentry.records` 의 강화를 옮겨 씀 — POC7-10 기록 파일을 부르지 않는다(POC7-10 고정값에 묶여 있음).
"""

from __future__ import annotations

import hashlib
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from app.candidate_scoring import records as RS
from app.drawdown_allocation.protocol import (
    ARCHIVE_EXTRA,
    CODE_FILES,
    INPUT_FILE,
    SCHEMA,
    VERIFY_CODE,
    CheckRequired,
)
from app.entry_timing.protocol import dumps, inside, write_once

ID = re.compile(r"\d{8}T\d{6}Z_[0-9a-f]{8}")
HEX = re.compile(r"[0-9a-f]{64}")
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
LOCK_KEYS = {
    "schema", "id", "created_at", "reason", "previous_lock", "previous_run", "recipe",
    "seal", "code", "aux_code", "env", "counts", "input",
}  # fmt: skip
RUN_STATES = (None, "NONE", "STARTED", "RESULTS", "OK", "FAILED", "BROKEN")
INPUT_REC_KEYS = {"file", "sha256", "rows", "first", "last", "source_sha256"}
RUN_OK_KEYS = {
    "schema", "id", "lock", "status", "created_at", "files", "lock_sha256",
    "archive_sha256", "source_checked",
}  # fmt: skip
RUN_FAIL_KEYS = {"schema", "id", "lock", "status", "created_at", "error"}
RUN_FILES = ("rows.json", "report.json", "report.md")
SNAP_FILES = ("lock.json", INPUT_FILE, "run.json", *RUN_FILES)
VERIFY_KEYS = {
    "schema", "id", "created_at", "lock", "run", "status", "checked", "mismatches", "files",
    "code", "source_checked", "notes",
}  # fmt: skip
ARCHIVE_KEYS = {"schema", "lock", "run", "created_at", "files"}

DiskFS = RS.DiskFS
next_id = RS.next_id


def strict_loads(raw: bytes, name: str) -> Any:
    """연구 기록 해석 — 쓰기 함수(`dumps`)로 다시 쓴 바이트와 같을 때만(겹친 칸 · NaN · 손편집 = 확인 필요)."""
    try:
        obj = RS.loads(raw)
        same = dumps(obj) == raw
    except (ValueError, CheckRequired, RecursionError) as e:
        raise CheckRequired(f"근거 파일을 해석할 수 없음: {name}({e})"[:300]) from e
    if not same:
        raise CheckRequired(
            f"근거 파일이 쓰기 형식 그대로가 아님(겹친 칸 이름 · 손으로 고친 꼴 등): {name}"
        )
    return obj


def record(fs: Any, rel: str) -> tuple[bytes, dict[str, Any]]:
    try:
        raw = fs.read(rel)
    except OSError as e:
        raise CheckRequired(f"기록을 읽을 수 없음: {rel}({type(e).__name__})") from e
    rec = strict_loads(raw, rel)
    if not isinstance(rec, dict):
        raise CheckRequired(f"기록 형식이 맞지 않음: {rel}")
    return raw, rec


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _keys(obj: Any, want: set, path: str) -> list[str]:
    if not isinstance(obj, dict):
        return [f"{path}: 객체 아님"]
    if set(obj) != want:
        return [f"{path}: 칸 목록 다름 {sorted(set(obj) ^ want)}"]
    return []


def _hex(v: Any) -> bool:
    return isinstance(v, str) and HEX.fullmatch(v) is not None


def _int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def input_shape(x: Any) -> list[str]:
    bad = _keys(x, INPUT_REC_KEYS, "lock.input")
    if bad:
        return bad
    if x["file"] != INPUT_FILE:
        bad.append("lock.input: file")
    if not (_hex(x["sha256"]) and _hex(x["source_sha256"])):
        bad.append("lock.input: 해시")
    if not _int(x["rows"]) or x["rows"] == 0:
        bad.append("lock.input: rows")
    if not all(
        isinstance(x[k], str) and DAY.fullmatch(x[k]) for k in ("first", "last")
    ):
        bad.append("lock.input: first · last")
    return bad


def lock_shape(lk: Any, lid: str) -> list[str]:
    bad = _keys(lk, LOCK_KEYS, "lock")
    if bad:
        return bad
    if lk["schema"] != SCHEMA["lock"] or lk["id"] != lid:
        bad.append("lock: schema · id")
    if not RS.tz(lk["created_at"]):
        bad.append("lock: created_at")
    for k in ("recipe", "seal", "code", "env", "counts"):
        if not isinstance(lk[k], dict):
            bad.append(f"lock: {k}")
    if isinstance(lk["code"], dict) and set(lk["code"]) != set(CODE_FILES):
        bad.append("lock: code 파일 목록")
    if isinstance(lk["code"], dict) and not all(_hex(v) for v in lk["code"].values()):
        bad.append("lock: code 해시")
    aux = lk["aux_code"]
    if not (
        isinstance(aux, dict)
        and set(aux) == set(ARCHIVE_EXTRA)
        and all(_hex(v) for v in aux.values())
    ):
        bad.append("lock: aux_code")
    ev = lk["env"]
    if not (
        isinstance(ev, dict)
        and set(ev) == {"python", "numpy"}
        and isinstance(ev["python"], str)
        and (ev["numpy"] is None or isinstance(ev["numpy"], str))
    ):
        bad.append("lock: env")
    if lk["previous_run"] not in RUN_STATES:
        bad.append("lock: previous_run")
    if not (lk["reason"] is None or (isinstance(lk["reason"], str) and lk["reason"])):
        bad.append("lock: reason")
    if (lk["previous_lock"] is None) != (lk["previous_run"] is None):
        bad.append("lock: 앞 잠금과 앞 실행 상태는 함께")
    bad += input_shape(lk["input"])
    if lk["previous_lock"] is not None and not (
        isinstance(lk["previous_lock"], str) and ID.fullmatch(lk["previous_lock"])
    ):
        bad.append("lock: previous_lock")
    if (lk["previous_lock"] is None) != (lk["reason"] is None):
        bad.append("lock: 앞 잠금과 사유는 함께")
    return bad


def run_shape(rec: Any, lid: str) -> list[str]:
    if not isinstance(rec, dict):
        return ["run: 객체 아님"]
    want = RUN_OK_KEYS if rec.get("status") == "OK" else RUN_FAIL_KEYS
    bad = _keys(rec, want, "run")
    if bad:
        return bad
    if (
        rec["schema"] != SCHEMA["run"]
        or rec["lock"] != lid
        or not ID.fullmatch(str(rec["id"]))
    ):
        bad.append("run: schema · lock · id")
    if rec["status"] not in ("OK", "FAILED"):
        bad.append("run: status")
    if not RS.tz(rec["created_at"]):
        bad.append("run: created_at")
    if rec["status"] == "OK":
        files = rec["files"]
        if not isinstance(files, dict) or set(files) != set(RUN_FILES):
            bad.append("run: files")
        elif not all(_hex(v) for v in files.values()):
            bad.append("run: files 해시")
        if not (_hex(rec["lock_sha256"]) and _hex(rec["archive_sha256"])):
            bad.append("run: lock_sha256 · archive_sha256")
        if not isinstance(rec["source_checked"], bool):
            bad.append("run: source_checked")
    return bad


def ids(fs: Any, rel: str, dirs: bool) -> list[str]:
    """기록 이름 목록(이름 순 = 쓴 순서) — 이름 꼴 · 날짜 · 종류가 다른 것이 있으면 확인 필요."""
    out = []
    for n in fs.names(rel):
        if n.startswith("."):
            continue
        stem = n if dirs else n.removesuffix(".json")
        want = "dir" if dirs else "file"
        if not ID.fullmatch(stem) or (not dirs and not n.endswith(".json")):
            raise CheckRequired(f"기록 폴더에 기록이 아닌 이름: {rel}/{n}")
        try:
            datetime.strptime(stem[:16], "%Y%m%dT%H%M%SZ")
        except ValueError as e:
            raise CheckRequired(f"기록 이름의 날짜 · 시각이 틀림: {rel}/{n}") from e
        if fs.kind(f"{rel}/{n}") != want:
            raise CheckRequired(f"기록 자리가 {want} 아님: {rel}/{n}")
        out.append(stem)
    return sorted(out)


def read_lock(fs: Any, lid: str) -> tuple[bytes, dict[str, Any]]:
    raw, lk = record(fs, f"locks/{lid}/lock.json")
    bad = lock_shape(lk, lid)
    if bad:
        raise CheckRequired(f"잠금 형식이 맞지 않음({lid}): {bad[0]}")
    return raw, lk


def latest_lock_raw(fs: Any) -> tuple[str, bytes, dict[str, Any]]:
    """마지막 잠금(id · 읽은 바이트 · 해석) — 확인과 해시를 같은 바이트로."""
    got = ids(fs, "locks", dirs=True) if fs.kind("locks") else []
    if not got:
        raise CheckRequired("잠금이 없음 — lock 먼저")
    lid = got[-1]
    raw, lk = read_lock(fs, lid)
    return lid, raw, lk


def run_state(fs: Any, lid: str) -> str:
    """NONE · STARTED · RESULTS(run.json 없이 결과 파일 · 결과를 보았을 수 있음) · OK · FAILED · BROKEN."""
    d = f"locks/{lid}/run"
    k = fs.kind(d)
    if k is None:
        return "NONE"
    if k != "dir":
        return "BROKEN"
    seen = any(any(f in n for f in RUN_FILES) for n in fs.names(d))
    rk = fs.kind(f"{d}/run.json")
    if rk is None:
        return "RESULTS" if seen else "STARTED"
    if rk != "file":
        return "BROKEN"
    try:
        _, rec = record(fs, f"{d}/run.json")
    except CheckRequired:
        return "BROKEN"
    if run_shape(rec, lid):
        return "BROKEN"
    if rec["status"] == "FAILED" and seen:
        return "RESULTS"
    return str(rec["status"])


def _rel(lid: str, name: str) -> str:
    if name in ("lock.json", INPUT_FILE):
        return f"locks/{lid}/{name}"
    return f"locks/{lid}/run/{name}"


def load(snap: dict[str, Any], name: str) -> Any:
    """한 판의 JSON 해석(파일마다 한 번 · 같은 바이트)."""
    got = snap["json"]
    if name not in got:
        got[name] = strict_loads(snap["raw"][name], name)
    return got[name]


def snapshot(fs: Any, lid: str) -> dict[str, Any]:
    """OK 실행 한 판 — 근거 파일을 한 번씩만 읽고 형식 · 해시 · 해석 · 대조를 그 바이트로."""
    st = run_state(fs, lid)
    if st != "OK":
        raise CheckRequired(f"이 잠금의 실행이 OK 가 아님({lid}: {st})")
    raw: dict[str, bytes] = {}
    for name in SNAP_FILES:
        try:
            raw[name] = fs.read(_rel(lid, name))
        except OSError as e:
            raise CheckRequired(f"근거 파일을 읽을 수 없음: {name}") from e
    snap: dict[str, Any] = {
        "lid": lid,
        "raw": raw,
        "sha": {k: sha(v) for k, v in raw.items()},
        "json": {},
    }
    lk = load(snap, "lock.json")
    bad = lock_shape(lk, lid)
    if bad:
        raise CheckRequired(f"잠금 형식이 맞지 않음({lid}): {bad[0]}")
    rec = load(snap, "run.json")
    bad = run_shape(rec, lid) or ([] if rec["status"] == "OK" else ["run: status"])
    if bad:
        raise CheckRequired(f"실행 기록이 OK 형식이 아님({lid}): {bad[0]}")
    if snap["sha"]["lock.json"] != rec["lock_sha256"]:
        raise CheckRequired("잠금 파일이 실행 때와 다름")
    if snap["sha"][INPUT_FILE] != lk["input"]["sha256"]:
        raise CheckRequired("잠긴 입력 사본 해시가 잠금과 다름")
    for name in RUN_FILES:
        if snap["sha"][name] != rec["files"][name]:
            raise CheckRequired(f"실행 결과 파일 해시가 다름: {name}")
    snap["lock"], snap["run"] = lk, rec
    return snap


def verify_shape(rec: Any, vid: str) -> list[str]:
    """검산 기록 엄격 형식 — 일치 = 어긋남 없음 · 불일치 = 어긋남 있음."""
    bad = _keys(rec, VERIFY_KEYS, "기록")
    if bad:
        return bad
    if rec["schema"] != SCHEMA["verify"] or rec["id"] != vid:
        bad.append("기록: schema · id")
    if not (ID.fullmatch(str(rec["lock"])) and ID.fullmatch(str(rec["run"]))):
        bad.append("기록: lock · run")
    if not RS.tz(rec["created_at"]):
        bad.append("기록: created_at")
    n, ms = rec["checked"], rec["mismatches"]
    if not _int(n):
        bad.append("기록: checked")
    if not (isinstance(ms, list) and all(isinstance(m, str) for m in ms)):
        bad.append("기록: mismatches")
    elif not (
        (rec["status"] == "MATCH" and not ms) or (rec["status"] == "MISMATCH" and ms)
    ):
        bad.append("기록: status 와 어긋남 목록이 맞지 않음")
    files = rec["files"]
    if not (
        isinstance(files, dict)
        and set(files) == set(SNAP_FILES)
        and all(_hex(v) for v in files.values())
    ):
        bad.append("verify: files")
    code = rec["code"]
    if not (
        isinstance(code, dict)
        and set(code) == set(VERIFY_CODE)
        and all(_hex(v) for v in code.values())
    ):
        bad.append("verify: code")
    if not isinstance(rec["source_checked"], bool):
        bad.append("verify: source_checked")
    nt = rec["notes"]
    if not (isinstance(nt, list) and all(isinstance(x, str) for x in nt)):
        bad.append("verify: notes")
    return bad


def write_record(root: Path, sub: str, rec: dict[str, Any], shape: list[str]) -> None:
    """검산 기록 쓰기 — 쓰기 전 엄격 형식 검사(읽는 쪽과 같은 함수)."""
    if shape:
        raise CheckRequired(f"기록 형식: {shape[0]}")
    inside(root, root / sub, make=True)
    write_once(root, root / sub / f"{rec['id']}.json", dumps(rec))


def loaded_app_files(repo: Path) -> list[str]:
    """지금 불러와 있는 app.* 모듈 파일(저장소 기준 상대 경로 · .py)."""
    base = Path(repo).resolve()
    out = set()
    for name, mod in list(sys.modules.items()):
        if not (name == "app" or name.startswith("app.")):
            continue
        f = getattr(mod, "__file__", None)
        if not f:
            continue
        try:
            rel = Path(f).resolve().relative_to(base).as_posix()
        except ValueError:
            continue
        if rel.endswith(".py"):
            out.add(rel)
    return sorted(out)


def archive(root: Path, repo: Path, lid: str, rid: str, now: datetime) -> str:
    """실행 당시 코드 보관 — 잠금 대상 + 기록 · 글 · 명령 + 불러와 있던 app.* 전체(PLAN §6) · 반환 = manifest 해시."""
    base = root / "code_archive" / lid
    files: dict[str, str] = {}
    for rel in sorted(
        set(CODE_FILES) | set(ARCHIVE_EXTRA) | set(loaded_app_files(repo))
    ):
        body = (Path(repo) / rel).read_bytes()
        dst = base / "files" / rel
        inside(root, dst.parent, make=True)
        files[rel] = write_once(root, dst, body)
    manifest = {
        "schema": SCHEMA["archive"],
        "lock": lid,
        "run": rid,
        "created_at": now.isoformat(),
        "files": files,
    }
    return write_once(root, base / "manifest.json", dumps(manifest))


def archived_code(root: Path, lid: str) -> dict[str, str]:
    """보관한 잠금 대상 파일 해시(실행 쪽 확인 · 시험용)."""
    raw = (Path(root) / "code_archive" / lid / "manifest.json").read_bytes()
    got = strict_loads(raw, "manifest.json")["files"]
    return {k: v for k, v in got.items() if k in CODE_FILES}
