"""기록 형식 · 엄격 읽기 · 당시 코드 보관 — 쓰기 전 검사와 읽기가 같은 함수(POC7-11 records 의 꼴을 옮겨 씀).

```text
counts/<id>.json                      분모(성과 미계산)
locks/<id>/lock.json                  잠금(설정 · 판정 값 · 코드 · 환경 · 봉인 · 입력 사본 해시 · 분모)
locks/<id>/kospi_used.json            코스피 사본(POC7-10 입력 사본 형식) · market_rows.json 맥 시세 DB 행
locks/<id>/evidence_root/<상대 경로>   근거 파일 바이트 사본
locks/<id>/run/                       잠금마다 실행 하나 — started.json → 결과 파일 → run.json(OK · 해시)
code_archive/<lock>/                  실행 당시 코드 · manifest.json
verify/<id>.json                      검산(이름 순서 = 쓴 순서)
```
POC7-11 기록 파일을 부르지 않는다(POC7-11 고정값에 묶여 있음).
앞 잠금 믿기(정정 잠금 · 검산이 같은 함수 · 검증자 r1 F1 · F2): 기록 밖 고정값(`pinned`) → 기록 사슬(`chain`)
· 기록 시각 순서(`started` · `when` · `stamp`). 계산 코드 구문 지문은 정정 잠금 규칙과 함께 `flow` 에 둔다.
"""

from __future__ import annotations

import hashlib
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from app.candidate_scoring import records as RS
from app.entry_timing.protocol import REPO, dumps, inside, write_once
from app.regime_compare.protocol import (
    ARCHIVE_EXTRA,
    CODE_FILES,
    LOCK_CODE_FILES,
    EV_DIR,
    INPUT_FILE,
    MARKET_FILE,
    SCHEMA,
    VERIFY_CODE,
    CheckRequired,
)

ID = re.compile(r"\d{8}T\d{6}Z_[0-9a-f]{8}")
HEX = re.compile(r"[0-9a-f]{64}")
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
EV_REL = re.compile(r"state/ml/research/poc7_1[67]/[0-9A-Za-z_./-]+\.json")
LOCK_KEYS = {
    "schema", "id", "created_at", "reason", "previous_lock", "previous_run", "recipe",
    "seal", "code", "aux_code", "env", "counts", "input",
}  # fmt: skip
RUN_STATES = (None, "NONE", "STARTED", "RESULTS", "OK", "FAILED", "BROKEN")
KOSPI_KEYS = {"file", "sha256", "rows", "first", "last", "source_sha256"}
MARKET_KEYS = {"file", "sha256", "kospi_rows", "etf_rows"}
RUN_OK_KEYS = {
    "schema", "id", "lock", "status", "created_at", "files", "lock_sha256", "archive_sha256",
}  # fmt: skip
# 실패 기록 = 보관 해시(마쳤으면 · 아니면 null) · 결과 쓰기 시작 여부(r1-2) · 그때 있던 결과 파일 해시(r2-2)
RUN_FAIL_KEYS = RUN_OK_KEYS - {"lock_sha256"} | {"error", "results_written"}
RUN_FILES = ("rows.json", "report.json", "report.md")
VERIFY_KEYS = {
    "schema", "id", "created_at", "lock", "run", "status", "checked", "mismatches", "files", "code",
    "notes",
}  # fmt: skip
OS_META = (".DS_Store",)
SEEN = ("OK", "RESULTS", "BROKEN")  # 결과를 보았을 수 있는 실행 상태
# 결과를 본 잠금 뒤 정정 잠금에서 바뀔 수 없는 칸(설정 · 봉인 · 환경 · 분모 · 입력)
FIXED = ("recipe", "seal", "env", "counts", "input")
# 시작 표지 = 실행 id · 잠금 · 시각 · lock.json 해시(결과 쓰기 전 실패에도 잠금 바이트를 묶음 · 반박 검토 r1-1)
STARTED_KEYS = {"id", "lock", "at", "lock_sha256"}
STARTED_V1 = {"id", "lock", "at"}  # 첫 두 공식 실행(둘 다 OK · run.json 이 잠금을 묶음)
MANIFEST_KEYS = {"schema", "lock", "run", "created_at", "files"}

DiskFS = RS.DiskFS


def strict_loads(raw: bytes, name: str) -> Any:
    """연구 기록 해석 — 쓰기 함수(`dumps`)로 다시 쓴 바이트와 같을 때만(겹친 칸 · NaN · 손편집 = 확인 필요)."""
    try:
        obj = RS.loads(raw)
        same = dumps(obj) == raw
    except (ValueError, CheckRequired, RecursionError) as e:
        raise CheckRequired(f"근거 파일을 해석할 수 없음: {name}({e})"[:300]) from e
    if not same:
        raise CheckRequired(f"근거 파일이 쓰기 형식 그대로가 아님: {name}")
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
    bad = _keys(x, {"kospi", "market", "evidence"}, "lock.input")
    if bad:
        return bad
    k, m, ev = x["kospi"], x["market"], x["evidence"]
    bad += _keys(k, KOSPI_KEYS, "lock.input.kospi") + _keys(
        m, MARKET_KEYS, "lock.input.market"
    )
    if bad:
        return bad
    if k["file"] != INPUT_FILE or m["file"] != MARKET_FILE:
        bad.append("lock.input: file")
    if not (_hex(k["sha256"]) and _hex(k["source_sha256"]) and _hex(m["sha256"])):
        bad.append("lock.input: 해시")
    if not all(_int(v) and v > 0 for v in (k["rows"], m["kospi_rows"], m["etf_rows"])):
        bad.append("lock.input: 행 수")
    if not all(
        isinstance(k[f], str) and DAY.fullmatch(k[f]) for f in ("first", "last")
    ):
        bad.append("lock.input.kospi: first · last")
    if not (
        isinstance(ev, dict)
        and ev
        and all(
            isinstance(r, str) and EV_REL.fullmatch(r) and ".." not in r for r in ev
        )
        and all(_hex(v) for v in ev.values())
    ):
        bad.append("lock.input.evidence")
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
    code, aux = lk["code"], lk["aux_code"]
    if not (
        isinstance(code, dict)
        and set(code) == set(LOCK_CODE_FILES.get(lid, CODE_FILES))
        and all(_hex(v) for v in code.values())
    ):
        bad.append("lock: code")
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
    ):
        bad.append("lock: env")
    if lk["previous_run"] not in RUN_STATES:
        bad.append("lock: previous_run")
    if (lk["previous_lock"] is None) != (lk["previous_run"] is None) or (
        lk["previous_lock"] is None
    ) != (lk["reason"] is None):
        bad.append("lock: 앞 잠금 · 앞 실행 상태 · 사유는 함께")
    if lk["previous_lock"] is not None and not (
        isinstance(lk["previous_lock"], str) and ID.fullmatch(lk["previous_lock"])
    ):
        bad.append("lock: previous_lock")
    if not (lk["reason"] is None or (isinstance(lk["reason"], str) and lk["reason"])):
        bad.append("lock: reason")
    return bad + input_shape(lk["input"])


def run_shape(rec: Any, lid: str) -> list[str]:
    if not isinstance(rec, dict):
        return ["run: 객체 아님"]
    bad = _keys(rec, RUN_OK_KEYS if rec.get("status") == "OK" else RUN_FAIL_KEYS, "run")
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
        if not (
            isinstance(files, dict)
            and set(files) == set(RUN_FILES)
            and all(_hex(v) for v in files.values())
        ):
            bad.append("run: files")
        if not (_hex(rec["lock_sha256"]) and _hex(rec["archive_sha256"])):
            bad.append("run: lock_sha256 · archive_sha256")
    elif not (
        (rec["archive_sha256"] is None or _hex(rec["archive_sha256"]))
        and isinstance(rec["results_written"], bool)
        and isinstance(rec["files"], dict)
        and set(rec["files"]) <= set(RUN_FILES)
        and all(_hex(v) for v in rec["files"].values())
        and (rec["results_written"] or not rec["files"])
    ):
        bad.append("run: archive_sha256 · results_written · files")
    return bad


def ids(fs: Any, rel: str, dirs: bool) -> list[str]:
    """기록 이름 목록(이름 순 = 쓴 순서) — 이름 꼴 · 날짜 · 종류가 다른 것이 있으면 확인 필요."""
    out = []
    for n in fs.names(rel):
        if n.startswith("."):
            continue
        stem = n if dirs else n.removesuffix(".json")
        if not ID.fullmatch(stem) or (not dirs and not n.endswith(".json")):
            raise CheckRequired(f"기록 폴더에 기록이 아닌 이름: {rel}/{n}")
        try:
            datetime.strptime(stem[:16], "%Y%m%dT%H%M%SZ")
        except ValueError as e:
            raise CheckRequired(f"기록 이름의 날짜 · 시각이 틀림: {rel}/{n}") from e
        if fs.kind(f"{rel}/{n}") != ("dir" if dirs else "file"):
            raise CheckRequired(f"기록 자리 종류가 다름: {rel}/{n}")
        out.append(stem)
    return sorted(out)


def read_lock(fs: Any, lid: str) -> tuple[bytes, dict[str, Any]]:
    raw, lk = record(fs, f"locks/{lid}/lock.json")
    bad = lock_shape(lk, lid)
    if bad:
        raise CheckRequired(f"잠금 형식이 맞지 않음({lid}): {bad[0]}")
    return raw, lk


def latest_lock_raw(fs: Any) -> tuple[str, bytes, dict[str, Any]]:
    got = ids(fs, "locks", dirs=True) if fs.kind("locks") else []
    if not got:
        raise CheckRequired("잠금이 없음 — lock 먼저")
    raw, lk = read_lock(fs, got[-1])
    return got[-1], raw, lk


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


def snap_files(lk: dict[str, Any]) -> list[str]:
    """한 판 파일(잠금 폴더 기준 상대 경로) — 잠금 · 입력 사본 셋 · 근거 사본 · 실행 · 결과."""
    ev = [f"{EV_DIR}/{r}" for r in sorted(lk["input"]["evidence"])]
    return [
        "lock.json",
        INPUT_FILE,
        MARKET_FILE,
        *ev,
        "run/run.json",
        *(f"run/{n}" for n in RUN_FILES),
    ]


def snapshot(fs: Any, lid: str) -> dict[str, Any]:
    """OK 실행 한 판 — 근거 파일을 한 번씩만 읽고 형식 · 해시 · 대조를 그 바이트로."""
    st = run_state(fs, lid)
    if st != "OK":
        raise CheckRequired(f"이 잠금의 실행이 OK 가 아님({lid}: {st})")
    _, lk = read_lock(fs, lid)
    raw: dict[str, bytes] = {}
    for rel in snap_files(lk):
        try:
            raw[rel] = fs.read(f"locks/{lid}/{rel}")
        except OSError as e:
            raise CheckRequired(f"근거 파일을 읽을 수 없음: {rel}") from e
    h = {k: sha(v) for k, v in raw.items()}
    lk = strict_loads(raw["lock.json"], "lock.json")
    bad = lock_shape(lk, lid)
    if bad:
        raise CheckRequired(f"잠금 형식이 맞지 않음({lid}): {bad[0]}")
    rec = strict_loads(raw["run/run.json"], "run.json")
    bad = run_shape(rec, lid) or ([] if rec["status"] == "OK" else ["run: status"])
    if bad:
        raise CheckRequired(f"실행 기록이 OK 형식이 아님({lid}): {bad[0]}")
    if h["lock.json"] != rec["lock_sha256"]:
        raise CheckRequired("잠금 파일이 실행 때와 다름")
    inp = lk["input"]
    if (
        h[INPUT_FILE] != inp["kospi"]["sha256"]
        or h[MARKET_FILE] != inp["market"]["sha256"]
    ):
        raise CheckRequired("잠긴 입력 사본 해시가 잠금과 다름")
    for r, v in inp["evidence"].items():
        if h[f"{EV_DIR}/{r}"] != v:
            raise CheckRequired(f"잠긴 근거 사본 해시가 잠금과 다름: {r}")
    for name in RUN_FILES:
        if h[f"run/{name}"] != rec["files"][name]:
            raise CheckRequired(f"실행 결과 파일 해시가 다름: {name}")
    return {"lid": lid, "raw": raw, "sha": h, "lock": lk, "run": rec}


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
    ms = rec["mismatches"]
    if not _int(rec["checked"]):
        bad.append("기록: checked")
    if not (isinstance(ms, list) and all(isinstance(m, str) for m in ms)):
        bad.append("기록: mismatches")
    elif not (
        (rec["status"] == "MATCH" and not ms) or (rec["status"] == "MISMATCH" and ms)
    ):
        bad.append("기록: status 와 어긋남 목록이 맞지 않음")
    if not (
        isinstance(rec["files"], dict)
        and rec["files"]
        and all(_hex(v) for v in rec["files"].values())
    ):
        bad.append("verify: files")
    code = rec["code"]
    if not (
        isinstance(code, dict)
        and set(code) == set(VERIFY_CODE)
        and all(_hex(v) for v in code.values())
    ):
        bad.append("verify: code")
    if not (
        isinstance(rec["notes"], list) and all(isinstance(x, str) for x in rec["notes"])
    ):
        bad.append("verify: notes")
    return bad


def write_record(root: Path, sub: str, rec: dict[str, Any], shape: list[str]) -> None:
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
    """실행 당시 코드 보관 — 잠금 대상 + 기록 · 글 · 명령 + 불러와 있던 app.* 전체 · 반환 = manifest 해시.

    불러온 모듈 목록은 실제로 불러온 위치(`REPO`) 기준 · 바이트는 설정 저장소(`repo` · 실행 전 `_bound` 로 같음).
    """
    base = root / "code_archive" / lid
    files: dict[str, str] = {}
    for rel in sorted(
        set(CODE_FILES) | set(ARCHIVE_EXTRA) | set(loaded_app_files(REPO))
    ):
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


def archived(fs: Any, lid: str) -> dict[str, Any]:
    """보관 목록(manifest) — 엄격 읽기."""
    _, man = record(fs, f"code_archive/{lid}/manifest.json")
    if not manifest_ok(man, lid):
        raise CheckRequired(f"보관 목록 형식이 맞지 않음: {lid}")
    return man


def manifest_ok(man: Any, lid: str) -> bool:
    """보관 목록 형식 — 칸 · schema · 잠금 · 파일 경로(상대 · '..' 없음) · 해시."""
    return (
        not _keys(man, MANIFEST_KEYS, "manifest")
        and man["schema"] == SCHEMA["archive"]
        and man["lock"] == lid
        and isinstance(man["files"], dict)
        and all(_rel_ok(r) and _hex(h) for r, h in man["files"].items())
    )


def _rel_ok(rel: Any) -> bool:
    """보관 파일 상대 경로 — 글자 · 절대 경로 아님 · '..' 없음."""
    return (
        isinstance(rel, str)
        and bool(rel)
        and not rel.startswith("/")
        and ".." not in Path(rel).parts
    )


def when(v: Any) -> Optional[datetime]:
    """시간대 있는 ISO 시각 글자만 시각으로 · 그 밖 = None."""
    return datetime.fromisoformat(v) if RS.tz(v) else None


def stamp(t: datetime) -> str:
    """기록 id 앞자리(entry_timing.protocol.new_id 꼴 · UTC 초)."""
    return f"{t.astimezone(timezone.utc):%Y%m%dT%H%M%SZ}"


def started(fs: Any, lid: str) -> Optional[dict[str, Any]]:
    """시작 표지 — 없으면 None · 있으면 엄격 형식(id · lock = 이 잠금 · at = 시간대 있는 시각 · id 앞자리 = at
    · lock_sha256 = 64자 해시 · 첫 두 공식 실행 꼴은 lock_sha256 없음)."""
    rel = f"locks/{lid}/run/started.json"
    if fs.kind(rel) is None:
        return None
    _, st = record(fs, rel)
    if not isinstance(st, dict) or set(st) not in (STARTED_KEYS, STARTED_V1):
        raise CheckRequired(f"시작 표지 형식이 맞지 않음: {lid}")
    if "lock_sha256" in st and not _hex(st["lock_sha256"]):
        raise CheckRequired(f"시작 표지 형식이 맞지 않음: {lid}")
    t = when(st["at"])
    if (
        st["lock"] != lid
        or not ID.fullmatch(str(st["id"]))
        or t is None
        or stamp(t) != st["id"][:16]
    ):
        raise CheckRequired(f"시작 표지 형식이 맞지 않음: {lid}")
    return st


def verified(fs: Any) -> dict[str, dict[str, Any]]:
    """검산 기록 전부(id → 기록) — 엄격 형식 · id 앞자리 = 작성 시각이 아니면 확인 필요(반박 검토 r1-5)."""
    out = {}
    for vid in ids(fs, "verify", dirs=False) if fs.kind("verify") else []:
        _, rec = record(fs, f"verify/{vid}.json")
        bad = verify_shape(rec, vid)
        t = when(rec.get("created_at"))
        if bad or t is None or stamp(t) != vid[:16]:
            raise CheckRequired(f"검산 기록 형식 · 시각이 맞지 않음: {vid}")
        out[vid] = rec
    return out


def verified_locks(fs: Any) -> set[str]:
    """검산 기록이 가리키는 잠금 — 검산을 했다면 결과를 보았을 수 있음."""
    return {rec["lock"] for rec in verified(fs).values()}


def seen(fs: Any, lid: str, checked: set[str]) -> bool:
    """결과를 보았을 수 있는 잠금(반박 검토 r1-2).

    실행 상태 OK · RESULTS · BROKEN = 봄 · 검산 기록이 가리킴 = 봄 · 실패 기록이 있으면 그 기록대로(보관을 마쳤거나
    결과 쓰기를 시작했으면 봄 · 보관 폴더를 지워도 바뀌지 않음) · 실행 기록 없이 당시 코드 보관이 있음 = 봄.
    """
    st = run_state(fs, lid)
    if st in SEEN or lid in checked:
        return True
    if st == "FAILED":
        _, rec = record(fs, f"locks/{lid}/run/run.json")
        return rec["archive_sha256"] is not None or rec["results_written"]
    return fs.kind(f"code_archive/{lid}") is not None


def pinned(fs: Any, lid: str, raw: bytes, pin: dict[str, Any]) -> bool:
    """기록 밖 고정값 대조 — lock.json 바이트 · run.json 바이트가 등록된 sha256 과 같은가.

    run.json 없이 결과를 본 실행(RESULTS)은 run_sha256 = None 으로 등록 · 그때는 run.json 이 없어야 같다.
    """
    rel = f"locks/{lid}/run/run.json"
    if sha(raw) != pin.get("lock_sha256"):
        return False
    if pin.get("run_sha256") is None:
        return "run_sha256" in pin and fs.kind(rel) is None
    return fs.kind(rel) == "file" and sha(fs.read(rel)) == pin["run_sha256"]


def pin_gap(
    fs: Any, lid: str, raw: bytes, pin: Optional[dict], checked: set[str]
) -> Optional[str]:
    """기록 밖 고정값 문제(없음 = None) — 등록된 잠금은 바이트가 고정값과 같아야 · 결과를 봤을 수 있으면 등록 필수
    · 그때 run.json 까지 고정(보관 해시 = 다시 계산할 수 있음 · 검증자 r3 F4 · 반박 검토 r3)."""
    if pin is not None and not pinned(fs, lid, raw, pin):
        return "lock.json · run.json 이 기록 밖 고정값과 다름"
    if not seen(fs, lid, checked):
        return None
    if pin is None:
        return "결과를 봤을 수 있는데 기록 밖 고정값에 없음"
    if pin["run_sha256"] is None:
        return "결과를 봤을 수 있는데 run.json 이 없어 보관을 고정값으로 묶을 수 없음"
    return None


def chain(fs: Any, lid: str, raw: bytes, lk: dict[str, Any]) -> list[str]:
    """결과를 본 잠금의 기록 사슬에서 어긋난 고리(빈 목록 = 맞음).

    시작 표지(OK 가 아니면 lock.json 해시가 있어야) → 실행 기록(id · 시각 = 시작 · 잠금 · 보관 해시) → 보관 manifest
    (잠금 · 실행 id · 시각 = 시작 · 잠금 코드 · 보관 파일 해시) → 보관 파일 바이트. 결과는 보관 뒤에만 쓰이므로 결과를 본
    잠금에는 보관이 있어야 한다. lock.json 은 OK 실행 기록 또는 시작 표지의 해시로 묶여야 믿는다(반박 검토 r1-1).
    """
    try:
        st = started(fs, lid)
        if st is None:
            return ["시작 표지 없음"]
        out = []
        if st.get("lock_sha256", sha(raw)) != sha(raw):
            out.append("started.lock_sha256 ≠ lock.json")
        mrel = f"code_archive/{lid}/manifest.json"
        if fs.kind(mrel) != "file":
            return out + ["보관 manifest 없음"]
        man_raw, man = fs.read(mrel), archived(fs, lid)
        if man["run"] != st["id"] or man["created_at"] != st["at"]:
            out.append("manifest.run · created_at ≠ 시작 표지")
        rrel = f"locks/{lid}/run/run.json"
        ok = False
        if fs.kind(rrel) is not None:
            _, rec = record(fs, rrel)
            if run_shape(rec, lid):
                return out + ["run.json 형식"]
            ok = rec["status"] == "OK"
            if rec["id"] != st["id"] or rec["created_at"] != st["at"]:
                out.append("run.id · created_at ≠ 시작 표지")
            if ok and rec["lock_sha256"] != sha(raw):
                out.append("run.lock_sha256 ≠ lock.json")
            if rec["archive_sha256"] not in (None, sha(man_raw)) or (
                ok and rec["archive_sha256"] is None
            ):
                out.append("run.archive_sha256 ≠ manifest")
            out += results(fs, lid, rec["files"])
        if not ok and "lock_sha256" not in st:
            out.append("lock.json 을 묶는 기록 없음(OK 실행 기록 · 시작 표지 해시)")
        files, code, aux = man["files"], lk["code"], lk["aux_code"]
        out += stray(fs, lid, files)
        if not set(code) | set(aux) <= set(files):
            return out + ["manifest.files 목록"]
        if {k: files[k] for k in code} != code:
            out.append("manifest ↔ lock.code")
        if {k: files[k] for k in aux} != aux:
            out.append("manifest ↔ lock.aux_code")
        for rel in sorted(files):
            if sha(fs.read(f"code_archive/{lid}/files/{rel}")) != files[rel]:
                out.append(f"보관 {rel}")
        return out
    except (OSError, CheckRequired, ValueError, KeyError, TypeError) as e:
        return [f"기록을 읽을 수 없음({type(e).__name__})"]


def results(fs: Any, lid: str, files: dict[str, str]) -> list[str]:
    """실행 기록에 적힌 결과 파일은 그 해시 그대로 있어야 · 적히지 않은 결과 파일은 없어야(반박 검토 r2-2)."""
    d, out = f"locks/{lid}/run", []
    for nm in RUN_FILES:
        k, h = fs.kind(f"{d}/{nm}"), files.get(nm)
        if h is None and k is not None:
            out.append(f"run.json 에 없는 결과 {nm}")
        elif h is not None and (k != "file" or sha(fs.read(f"{d}/{nm}")) != h):
            out.append(f"결과 {nm} ≠ run.json")
    return out


def stray(fs: Any, lid: str, files: dict[str, str]) -> list[str]:
    """보관 폴더 안 목록 밖 자리(파일 · 폴더 · 링크 · 바이트코드) — 다시 계산이 불러오면 안 됨(반박 검토 r2-1)."""
    want = {"manifest.json", *(f"files/{r}" for r in files)}
    dirs = {p.as_posix() for r in want for p in Path(r).parents} - {"."}
    out, todo = [], [""]
    while todo:
        cur = todo.pop()
        for nm in fs.names(f"code_archive/{lid}{cur}"):
            rel = f"{cur}/{nm}".lstrip("/")
            k = fs.kind(f"code_archive/{lid}/{rel}")
            if k == "dir" and rel in dirs:
                todo.append(f"/{rel}")
            elif not (k == "file" and rel in want) and nm not in OS_META:
                out.append(f"보관 폴더에 목록 밖 자리: {rel}")
    return sorted(out)
