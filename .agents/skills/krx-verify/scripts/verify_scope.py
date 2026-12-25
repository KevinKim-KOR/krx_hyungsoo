"""운영 파일을 읽지 않고 검증 소스 범위와 최종 판정을 기록한다."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
from datetime import datetime, timezone

USER_DOCUMENT = "docs/handoff/INVESTMENT_MODEL_V2_MASTER_HANDOFF_2026-07-26.md"
DENIED_DIRS = {
    "state",
    "logs",
    "znotes",
    "secret",
    "backup",
    "data",
    "reports",
    ".git",
    ".venv",
    "venv",
    "node_modules",
    ".next",
    ".aws",
}
DENIED_SUFFIXES = {".db", ".sqlite", ".sqlite3", ".pem", ".key", ".p12"}
# 연도별 KRX 거래일 파일은 제출본의 경로와 해시만 기록한다(POC8-08 Q3 판정).
# excluded()의 제외 판정은 그대로이며 capture()의 변경 기록에만 적용한다.
KRX_CALENDAR = re.compile(r"state/market_meta/krx_trading_days_[0-9]{4}\.csv")
REGULAR_STAGE = re.compile(r"100(?:644|755) ([0-9a-f]+) 0")
# 폴더를 한 단계씩 링크 없이 열 수 있는 환경인지. 아니면 거래일 예외를 주지 않는다.
NO_FOLLOW = os.open in os.supports_dir_fd and hasattr(os, "O_NOFOLLOW")
VERDICTS = (
    "VERIFIED",
    "VERIFIED_WITH_NOTES",
    "PARTIALLY_VERIFIED",
    "REJECTED",
    "BLOCKED",
)
PASS_VERDICTS = set(VERDICTS[:3])


class ScopeError(Exception):
    """누락되거나 변한 검증 근거."""


def git(repo, *args):
    result = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, timeout=8, check=False
    )
    if result.returncode:
        raise ScopeError("Git 조회 실패: " + " ".join(args[:2]))
    return result.stdout.decode("utf-8", errors="surrogateescape")


def repo_root(path):
    return Path(git(Path(path), "rev-parse", "--show-toplevel").strip()).resolve()


def safe_relative(name):
    path = Path(name)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        raise ScopeError("저장소 내부 상대 경로가 필요합니다: " + str(name))
    return path.as_posix()


def excluded(name):
    path = Path(name)
    return (
        name == USER_DOCUMENT
        or bool(set(path.parts) & DENIED_DIRS)
        or (path.name.startswith(".env") and path.name != ".env.example")
        or path.suffix.lower() in DENIED_SUFFIXES
        or any(path.name.endswith(suffix) for suffix in ("-wal", "-shm", "-journal"))
    )


def status_entries(repo):
    chunks = iter(
        git(repo, "status", "--porcelain=v1", "-z", "--untracked-files=all").split("\0")
    )
    entries = {}
    for chunk in chunks:
        if not chunk:
            continue
        code, name = chunk[:2], safe_relative(chunk[3:])
        entries[name] = {"status": code}
        if "R" in code or "C" in code:
            entries[name]["from"] = safe_relative(next(chunks))
    return entries


def file_facts(repo, name):
    path = repo
    for part in Path(name).parts:
        path = path / part
        if path.is_symlink():
            return {"problem": "심볼릭 링크는 따라 읽지 않음"}
    if not path.exists():
        return {"deleted": True}
    if not path.is_file():
        return {"problem": "일반 파일이 아님"}
    try:
        content = path.read_bytes()
    except OSError:
        return {"problem": "파일 해시 조회 실패"}
    facts = {"sha256": hashlib.sha256(content).hexdigest(), "bytes": len(content)}
    if path.suffix in {".py", ".ts", ".tsx", ".md"}:
        facts["lines"] = content.count(b"\n")  # wc -l과 같은 기준
    return facts


def read_without_links(repo, name):
    """링크를 따라가지 않고 한 번만 읽은 내용. 일반 파일이 아니거나 읽을 수 없으면 None."""
    if not NO_FOLLOW:
        return None
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    parts = Path(name).parts
    kinds = [os.O_DIRECTORY] * (len(parts) - 1) + [0]
    try:
        descriptor = os.open(repo, flags | os.O_DIRECTORY)
        try:
            for part, kind in zip(parts, kinds):
                following = os.open(part, flags | kind, dir_fd=descriptor)
                os.close(descriptor)
                descriptor = following
            if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                return None
            with os.fdopen(descriptor, "rb", closefd=False) as handle:
                return handle.read()
        finally:
            os.close(descriptor)
    except OSError:
        return None


def calendar_facts(repo, name, entry, stages):
    """제출된 연도별 거래일 파일의 실측값. 예외 대상이 아니면 None."""
    if not KRX_CALENDAR.fullmatch(name) or not entry or len(stages) != 1:
        return None
    stage = REGULAR_STAGE.fullmatch(stages[0])
    content = read_without_links(repo, name) if stage else None
    if content is None:
        return None
    facts = {"sha256": hashlib.sha256(content).hexdigest(), "bytes": len(content)}
    # 읽은 내용의 Git blob ID를 직접 계산해 stage 값과 대조한다(저장된 객체를 믿지 않음).
    algorithm = "sha1" if len(stage[1]) == 40 else "sha256"
    blob = hashlib.new(algorithm, b"blob %d\0" % len(content) + content).hexdigest()
    if blob != stage[1] or entry["status"][1] != " ":
        facts["problem"] = "제출본(stage)과 작업 파일이 다름"
    return facts


def records_exception(files):
    return any(excluded(name) for name in files)


def capture(repo, inputs):
    entries = status_entries(repo)
    index = {}
    for item in git(repo, "ls-files", "--stage", "-z").split("\0"):
        if item:
            meta, name = item.split("\t", 1)
            index.setdefault(name, []).append(meta)
    files, problems, omitted = {}, [], []
    for name in sorted(set(entries) | set(inputs)):
        name = safe_relative(name)
        if excluded(name):
            facts = calendar_facts(repo, name, entries.get(name), index.get(name, []))
            if facts is None:
                omitted.append(name)
                if entries.get(name, {}).get("status") != "??":
                    problems.append(name + ": 읽기 제외된 변경 또는 입력")
                continue
        else:
            facts = file_facts(repo, name)
        files[name] = {
            "status": entries.get(name, {}).get("status", "  "),
            "index": index.get(name, []),
            "file": facts,
        }
        if "from" in entries.get(name, {}):
            files[name]["from"] = entries[name]["from"]
        if files[name]["status"] == "??":
            problems.append(name + ": Git 비추적 산출물(배포 경로에 없음)")
        if "U" in files[name]["status"] or any(
            not stage.endswith(" 0") for stage in files[name]["index"]
        ):
            problems.append(name + ": 병합 충돌 미해결")
        if facts.get("problem"):
            problems.append(name + ": " + facts["problem"])
        if name in inputs and facts.get("deleted"):
            problems.append(name + ": 입력 문서가 없음")
    if records_exception(files):
        # status에 드러나지 않은 제외 대상 변경이 예외와 함께 통과하지 않게 한다.
        # (이름 바꾸기·추적 해제·하위 저장소 무시 설정·교체된 Git 객체)
        options = ["-z", "--name-only", "--no-renames", "--ignore-submodules=none"]
        changed = git(repo, "--no-replace-objects", "diff", *options, "HEAD")
        for name in changed.split("\0"):
            problem = name + ": 읽기 제외된 변경 또는 입력"
            if name and excluded(name) and name not in files:
                if problem not in problems:
                    problems.append(problem)
    totals = {
        "staged": sum(
            value["status"][0] not in {" ", "?"} for value in entries.values()
        ),
        "unstaged": sum(
            value["status"][1] not in {" ", "?"} for value in entries.values()
        ),
        "untracked": sum(value["status"] == "??" for value in entries.values()),
    }
    return {
        "head": git(repo, "rev-parse", "HEAD").strip(),
        "files": files,
        "totals": totals,
        "omitted": omitted,
        "problems": problems,
        "head_changes": [
            name
            for name in git(repo, "diff", "--name-only", "-z", "HEAD").split("\0")
            if name and (name in files or not excluded(name))
        ],
    }


def differences(before, after, accepted_docs=()):
    changes = []
    if before["head"] != after["head"]:
        changes.append("HEAD 변경")
    for name in sorted(set(before["files"]) | set(after["files"])):
        if name not in accepted_docs and before["files"].get(name) != after[
            "files"
        ].get(name):
            changes.append(name)
    return changes


def record_path(repo, session_id, storage=None):
    if not session_id or not session_id.strip():
        raise ScopeError("CODEX_THREAD_ID가 없으면 --session-id를 명시하세요")
    root = (
        Path(storage)
        if storage
        else Path(tempfile.gettempdir()).resolve() / "krx-codex-verify"
    )
    if root.is_symlink() or repo == root.resolve() or repo in root.resolve().parents:
        raise ScopeError("검증 근거 경로는 저장소 밖 일반 디렉터리여야 합니다")
    repo_key = hashlib.sha256(str(repo).encode()).hexdigest()[:16]
    session_key = hashlib.sha256(session_id.encode()).hexdigest()[:24]
    return root / repo_key / session_key / "session.json"


def read_record(path):
    if path.is_symlink() or any(parent.is_symlink() for parent in path.parents):
        raise ScopeError("검증 근거의 심볼릭 링크는 허용하지 않습니다")
    if not path.exists():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        snapshot = value["snapshot"]
        if (
            value["phase"] not in {"verifying", "finished"}
            or not isinstance(value["inputs"], list)
            or not all(isinstance(name, str) for name in value["inputs"])
            or not isinstance(snapshot["head"], str)
            or not isinstance(snapshot["files"], dict)
            or not isinstance(snapshot["problems"], list)
            or (value["phase"] == "finished" and value["verdict"] not in VERDICTS)
        ):
            raise ValueError
        return value
    except (OSError, ValueError, KeyError, TypeError):
        raise ScopeError("검증 근거 파일 손상") from None


def write_record(path, value):
    for directory in reversed(list(path.parents)[:3]):
        if directory.is_symlink():
            raise ScopeError("검증 근거 경로에 심볼릭 링크가 있습니다")
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if hasattr(os, "getuid") and directory.stat().st_uid != os.getuid():
            raise ScopeError("검증 근거 경로의 소유자가 다릅니다")
        directory.chmod(0o700)
    descriptor, temporary = tempfile.mkstemp(
        dir=path.parent, prefix=".record-", suffix=".tmp"
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=True, indent=2)
            handle.write("\n")
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def start(repo, path, inputs):
    previous = read_record(path)
    if previous and previous["phase"] == "verifying":
        raise ScopeError(
            "이미 진행 중인 검증이 있습니다. 먼저 finish로 판정을 기록하세요"
        )
    if not inputs:
        raise ScopeError("설계·PLAN·결과서 등 실제 입력 경로를 --input으로 명시하세요")
    names = [safe_relative(name) for name in inputs]
    if any(excluded(name) for name in names):
        raise ScopeError("읽기 금지 경로를 검증 입력으로 사용할 수 없습니다")
    snapshot = capture(repo, names)
    if any(snapshot["files"][name]["file"].get("deleted") for name in names):
        raise ScopeError("입력 파일이 없습니다")
    record = {"phase": "verifying", "inputs": names, "snapshot": snapshot}
    record["started_at"] = datetime.now(timezone.utc).isoformat()
    write_record(path, record)
    return record


def check(repo, path):
    record = read_record(path)
    if record is None:
        raise ScopeError("검증 시작 기록이 없습니다")
    current = capture(repo, record["inputs"])
    changes = differences(record["snapshot"], current)
    return record, current, changes


def late_changes(repo, inputs, snapshot):
    """전체를 다시 재서 snapshot과 달라진 것과 통과할 수 없는 문제를 돌려준다."""
    after = capture(repo, inputs)
    return differences(snapshot, after) + after["problems"]


def save_confirmed(repo, path, previous, record):
    """저장 직전과 직후에 다시 재서 그대로일 때만 통과 기록을 남긴다.

    앞뒤 측정이 같으면 저장한 순간의 상태도 기록과 같다(그 사이 바뀌었다가 원래대로
    돌아온 변경은 볼 수 없다). 직전 확인이 끝나기 전에 멈추면 통과 기록은 없다.
    """
    inputs, snapshot = record["inputs"], record["snapshot"]
    late = late_changes(repo, inputs, snapshot)
    if late:
        raise ScopeError("통과 기록 불가(검사 중 변경): " + "; ".join(late))
    write_record(path, record)
    late = ["다시 재지 못함"]
    try:
        late = late_changes(repo, inputs, snapshot)
    finally:
        if late:
            write_record(path, previous)
    if late:
        raise ScopeError("통과 기록 취소(저장 중 변경): " + "; ".join(late))


def finish(repo, path, verdict, accepted_docs=(), reason=""):
    record, current, changes = check(repo, path)
    if verdict not in VERDICTS:
        raise ScopeError("허용되지 않은 판정")
    accepted = [safe_relative(name) for name in accepted_docs]
    for name in accepted:
        if (
            excluded(name)
            or Path(name).suffix != ".md"
            or not reason.strip()
            or name not in record["snapshot"]["files"]
            or name not in current["files"]
            or current["files"][name]["file"].get("deleted")
            or current["files"][name].get("from")
        ):
            raise ScopeError(
                "문서 정정은 기존 검증 범위의 .md 파일과 정정 사유만 허용합니다"
            )
    pending = differences(record["snapshot"], current, accepted)
    if verdict in PASS_VERDICTS and (pending or current["problems"]):
        raise ScopeError("통과 기록 불가: " + "; ".join(pending + current["problems"]))
    previous = dict(record)
    record.update(
        phase="finished",
        verdict=verdict,
        snapshot=current,
        scope_changes=changes,
        doc_corrections={name: reason for name in accepted},
        finished_at=datetime.now(timezone.utc).isoformat(),
    )
    if verdict in PASS_VERDICTS and records_exception(current["files"]):
        save_confirmed(repo, path, previous, record)
    else:
        write_record(path, record)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("begin", "check", "finish"))
    parser.add_argument("--repo", default=".")
    parser.add_argument("--session-id", default=os.environ.get("CODEX_THREAD_ID"))
    parser.add_argument("--input", action="append", default=[])
    parser.add_argument("--verdict", choices=VERDICTS)
    parser.add_argument("--accept-doc", action="append", default=[])
    parser.add_argument("--doc-reason", default="")
    args = parser.parse_args()
    try:
        repo = repo_root(args.repo)
        path = record_path(repo, args.session_id)
        if args.action == "begin":
            record = start(repo, path, args.input)
        elif args.action == "finish":
            record = finish(repo, path, args.verdict, args.accept_doc, args.doc_reason)
        else:
            record, current, changes = check(repo, path)
            print(
                json.dumps(
                    {"changes": changes, "problems": current["problems"]},
                    ensure_ascii=False,
                )
            )
            return int(bool(changes or current["problems"]))
        print(json.dumps({"record": str(path), **record}, ensure_ascii=False, indent=2))
        return 0
    except (ScopeError, OSError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
