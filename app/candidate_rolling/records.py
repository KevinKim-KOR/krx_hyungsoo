"""기록 형식 · 엄격 읽기 — 쓰기 전 검사와 읽기가 같은 함수(PLAN V1 §4 · D7).

```text
counts/<id>.json                 분모(달력 · 선정까지)
locks/<id>/lock.json · weeks.json 잠금(설정 · 판정 수치 · 코드 · 환경 · 봉인 · 분모 · 주 기록 해시)
locks/<id>/run/                  잠금마다 실행 하나 — started.json → 결과 파일 → run.json(OK · 파일 해시 · 잠금 해시)
                                 run.json 없음 = STARTED(결과 파일이 있으면 RESULTS = 결과를 보았을 수 있음) · FAILED
verify/<id>.json · checks/<id>.json  검산 · AC1 대조
```
읽는 쪽: 링크 · 폴더 아님 · 해석 실패 · 칸 목록 다름 · 해시 다름 = 확인 필요(CheckRequired) — 화면 · 검산 · 실행이 같은 판정.
공식 실행 한 판(`snapshot`): 근거 파일 8개를 한 번씩만 읽고 해석 · 해시 · 대조를 그 바이트로(검산 · AC1 대조 · 화면 · r2 F4).
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime
from typing import Any, Optional

from app.candidate_rolling.protocol import SCHEMA, CheckRequired
from app.candidate_scoring import records as RS
from app.entry_timing.protocol import dumps

ID = re.compile(r"\d{8}T\d{6}Z_[0-9a-f]{8}")
HEX = re.compile(r"[0-9a-f]{64}")
LOCK_KEYS = {
    "schema", "id", "created_at", "reason", "previous_lock", "previous_run", "recipe",
    "seal", "code", "env", "counts", "weeks_sha256",
}  # fmt: skip
RUN_OK_KEYS = {"schema", "id", "lock", "status", "created_at", "files", "lock_sha256"}
RUN_FAIL_KEYS = {"schema", "id", "lock", "status", "created_at", "error"}
RUN_FILES = ("deltas.json", "choices.json", "rows.json", "report.json", "report.md")
VERIFY_KEYS = {
    "schema", "id", "created_at", "lock", "run", "status", "checked", "mismatches", "files",
}  # fmt: skip
CHECK_KEYS = {
    "schema", "id", "created_at", "lock", "run", "reference", "status", "checked",
    "mismatches", "counts_same",
}  # fmt: skip

DiskFS = RS.DiskFS


def strict_loads(raw: bytes, name: str) -> Any:
    """연구 기록 해석 — 쓰기 함수(`dumps` · 키 정렬 · NaN 금지)로 다시 쓴 바이트와 같을 때만(r4).

    겹친 칸 이름(해석하면 하나가 사라짐) · NaN · Infinity · 손으로 고친 꼴 = 확인 필요. POC7-07 기록 · POC7-05 기준
    파일을 읽는 곳이 모두 이 한 함수를 쓴다(실측: 지금 기록 19개 · 기준 파일 4개 모두 쓰기 형식 그대로)."""
    try:
        obj = RS.loads(raw)
        same = dumps(obj) == raw
    # 해석 실패 · NaN · inf(쓰기 함수가 거부) · 깊은 중첩(다시 쓰기에서 · r6)
    except (ValueError, CheckRequired, RecursionError) as e:
        raise CheckRequired(f"근거 파일을 해석할 수 없음: {name}({e})"[:300]) from e
    if not same:
        raise CheckRequired(
            f"근거 파일이 쓰기 형식 그대로가 아님(겹친 칸 이름 · 손으로 고친 꼴 등): {name}"
        )
    return obj


def record(fs: Any, rel: str) -> tuple[bytes, dict[str, Any]]:
    """기록 한 개(바이트 · 해석) — 없음 · 해석 실패 · 쓰기 형식 아님 · 객체 아님 = 확인 필요(`strict_loads`)."""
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


def lock_shape(lk: Any, lid: str) -> list[str]:
    bad = _keys(lk, LOCK_KEYS, "lock")
    if bad:
        return bad
    if lk["schema"] != SCHEMA["lock"] or lk["id"] != lid:
        bad.append("lock: schema · id")
    if not RS.tz(lk["created_at"]):
        bad.append("lock: created_at")
    if not (isinstance(lk["weeks_sha256"], str) and HEX.fullmatch(lk["weeks_sha256"])):
        bad.append("lock: weeks_sha256")
    for k in ("recipe", "seal", "code", "env", "counts"):
        if not isinstance(lk[k], dict):
            bad.append(f"lock: {k}")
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
        elif not all(isinstance(v, str) and HEX.fullmatch(v) for v in files.values()):
            bad.append("run: files 해시")
        if not (
            isinstance(rec["lock_sha256"], str) and HEX.fullmatch(rec["lock_sha256"])
        ):
            bad.append("run: lock_sha256")
    return bad


def ids(fs: Any, rel: str, dirs: bool) -> list[str]:
    """기록 이름 목록(이름 순 = 쓴 순서) — 이름 꼴 · 종류가 다른 것이 있으면 확인 필요."""
    out = []
    for n in fs.names(rel):
        if n.startswith("."):
            continue
        stem = n if dirs else n.removesuffix(".json")
        want = "dir" if dirs else "file"
        if not ID.fullmatch(stem) or (not dirs and not n.endswith(".json")):
            raise CheckRequired(f"기록 폴더에 기록이 아닌 이름: {rel}/{n}")
        try:  # 날짜가 틀린 시각 꼴 이름 = 손상(새 id 규칙 `RS.next_id` 가 세지 않는 이름 · r1 재검토)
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


def latest_lock(fs: Any) -> tuple[str, dict[str, Any]]:
    got = ids(fs, "locks", dirs=True)
    if not got:
        raise CheckRequired("잠금이 없음 — lock 먼저")
    lid = got[-1]
    return lid, read_lock(fs, lid)[1]


def run_state(fs: Any, lid: str) -> str:
    """NONE(실행 폴더 없음) · STARTED · RESULTS(run.json 없이 결과 파일) · OK · FAILED · BROKEN."""
    d = f"locks/{lid}/run"
    k = fs.kind(d)
    if k is None:
        return "NONE"
    if k != "dir":
        return "BROKEN"
    # 결과 파일 또는 그 쓰기 임시 파일(이름에 결과 파일 이름이 들어감)이 하나라도 = 결과를 보았을 수 있음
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


# 공식 실행 한 판의 근거 파일(잠금 · 실행 기록 · 주 기록 · 결과 다섯) — 검산 기록 files 칸 · 화면 '일치' 의 범위(r1 F3)
SNAP_FILES = ("lock.json", "run.json", "weeks.json", *RUN_FILES)
VERIFY_FILES = set(SNAP_FILES)
# r1 정정 앞 형식(잠금 · 결과 다섯만) — 읽기는 하되 지금 판의 검산으로 보지 않는다(OLD)
VERIFY_FILES_OLD = {"lock.json", *RUN_FILES}


def _rel(lid: str, name: str) -> str:
    if name in ("lock.json", "weeks.json"):
        return f"locks/{lid}/{name}"
    return f"locks/{lid}/run/{name}"


def load(snap: dict[str, Any], name: str) -> Any:
    """한 판의 JSON 해석(파일마다 한 번 · 같은 바이트) — 해석 실패 · 쓰기 형식 아님 = 확인 필요(r2 F5 · r4)."""
    got = snap["json"]
    if name not in got:
        got[name] = strict_loads(snap["raw"][name], name)
    return got[name]


def snapshot(fs: Any, lid: str) -> dict[str, Any]:
    """OK 실행 한 판 — 근거 파일 8개를 한 번씩만 읽고, 형식 · 해시 · 해석 · 대조를 모두 그 바이트로 한다(r2 F4).

    검산 · AC1 대조 · 화면이 이 함수 하나로 읽는다. 검산 기록의 files 칸 = `sha`(대조에 쓴 바로 그 바이트의 해시).
    읽기 · 해석 실패 · 형식 · 해시 다름 = 확인 필요(r2 F5).
    반환: lid · raw(이름 → 바이트) · sha(이름 → 해시) · lock · run(해석) · json(해석 캐시 · `load`)."""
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
    for name in RUN_FILES:
        if snap["sha"][name] != rec["files"][name]:
            raise CheckRequired(f"실행 결과 파일 해시가 다름: {name}")
    snap["lock"], snap["run"] = lk, rec
    return snap


def verify_shape(rec: Any, vid: str) -> list[str]:
    """검산 기록 엄격 형식 — 일치 = 어긋남 없음 · 불일치 = 어긋남 있음 · 읽은 근거 파일 해시(r1 F3)."""
    bad = _keys(rec, VERIFY_KEYS, "verify")
    if bad:
        return bad
    if rec["schema"] != SCHEMA["verify"] or rec["id"] != vid:
        bad.append("verify: schema · id")
    if not (ID.fullmatch(str(rec["lock"])) and ID.fullmatch(str(rec["run"]))):
        bad.append("verify: lock · run")
    if not RS.tz(rec["created_at"]):
        bad.append("verify: created_at")
    n, ms = rec["checked"], rec["mismatches"]
    if not isinstance(n, int) or isinstance(n, bool) or n < 0:
        bad.append("verify: checked")
    if not (isinstance(ms, list) and all(isinstance(m, str) for m in ms)):
        bad.append("verify: mismatches")
    elif not (
        (rec["status"] == "MATCH" and not ms) or (rec["status"] == "MISMATCH" and ms)
    ):
        bad.append("verify: status 와 어긋남 목록이 맞지 않음")
    files = rec["files"]
    if not (
        isinstance(files, dict)
        and set(files) in (VERIFY_FILES, VERIFY_FILES_OLD)
        and all(isinstance(v, str) and HEX.fullmatch(v) for v in files.values())
    ):
        bad.append("verify: files")
    return bad


def latest_verify(fs: Any, lid: str, rid: str) -> Optional[dict[str, Any]]:
    """그 실행을 대조한 마지막 검산 기록(없으면 None) · 형식이 틀리면 확인 필요.

    마지막 = 이름 순서 = 쓴 순서(검산은 늘 앞 이름들 뒤로 씀 · `RS.next_id` · 시계가 뒤로 가도 · r1 F3)."""
    if fs.kind("verify") is None:
        return None
    got = None
    for vid in ids(fs, "verify", dirs=False):
        _, rec = record(fs, f"verify/{vid}.json")
        bad = verify_shape(rec, vid)
        if bad:
            raise CheckRequired(f"검산 기록 형식이 맞지 않음({vid}): {bad[0]}")
        if rec["lock"] == lid and rec["run"] == rid:
            got = rec
    return got


def verify_view(fs: Any, lid: str, snap: dict[str, Any]) -> Optional[dict[str, Any]]:
    """화면에 붙일 검산 상태 — None = 검산 전 · MATCH · MISMATCH · CHANGED · OLD(r1 F3).

    CHANGED = 그 실행의 마지막 검산이 대조한 근거 파일 8개의 해시가 화면이 읽은 한 판(`snapshot`)과 다름 —
    검산 도중 · 뒤에 바뀐 판이라 그 검산 결과를 붙이지 않는다(다시 검산 필요 · r2 F4).
    OLD = r1 정정 앞 형식의 검산(주 기록 · 실행 기록 해시 없음) — 지금 판을 덮는지 알 수 없어 결과를 붙이지 않는다."""
    ver = latest_verify(fs, lid, snap["run"]["id"])
    if ver is None:
        return None
    if set(ver["files"]) != VERIFY_FILES:
        st = "OLD"
    elif ver["files"] != snap["sha"]:
        st = "CHANGED"
    else:
        st = ver["status"]
    return {"id": ver["id"], "status": st}
