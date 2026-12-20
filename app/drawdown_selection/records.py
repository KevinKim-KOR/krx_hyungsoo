"""POC8-07 기록 — POC8-06 기록 계약 그대로(잠금 · 공식 1회 · 실행 코드 보관 · 읽는 곳 엄격 검사).

일반 절차(엄격 JSON · 해시 고정 읽기 · 덮어쓰기 없음 · 불러온 코드 목록)는 POC8-06 `records` 를 그대로
부른다. 이 연구 것이어야 하는 곳(경로 검사 · 실행 흔적 · 시도 기록 · 코드 보관 · 보관본 읽기 · 잠금 읽기 ·
실행 폴더 읽기)만 여기 둔다(새 범용 인증 · 잠금 틀을 만들지 않음 · PLAN 판정 §4).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

from app.drawdown_entry import records as RC6
from app.drawdown_selection import protocol as P
from app.ml_evidence import store

CheckRequired = P.CheckRequired
LOCK, ATT, SUMS = RC6.LOCK, RC6.ATT, RC6.SUMS
LOCK_NAME, SUM_LINE = RC6.LOCK_NAME, RC6.SUM_LINE
OUT = ("config.json", "weeks.json", "result.json", "report.md")
dump, norm, put, short = RC6.dump, RC6.norm, RC6.put, RC6.short
strict, pinned, plain = RC6.strict, RC6.pinned, RC6.plain
run_dirs, no_run_traces = RC6.run_dirs, RC6.no_run_traces
inventory, code_hashes, lock_files = RC6.inventory, RC6.code_hashes, RC6.lock_files


def safe_paths(root: Path) -> None:
    """기록 · 보관 경로 검사 한 곳(lock · run · verify 공통 · 쓰기 전) — 연구 폴더 아래 네 칸(기록 폴더 ·
    잠금 파일 · 시도 기록 · 보관 폴더)이 연결(끊긴 연결 포함)이면 거절 · 있으면 폴더 · 보통 파일이어야 함.
    기록 폴더를 먼저 본다(연결된 폴더 안을 따라가 보지 않음). 연구 폴더와 그 위는 환경이라 보지 않는다."""
    root = Path(root)
    keep = root.parent / P.KEEP.name
    for p, folder in (
        (root, True),
        (keep, True),
        (root / LOCK, False),
        (root / ATT, False),
    ):
        if p.is_symlink():
            raise CheckRequired(f"기록 경로가 연결(심볼릭 링크): {p.name}")
        if p.exists() and not (p.is_dir() if folder else p.is_file()):
            raise CheckRequired(f"기록 경로 종류 이상(폴더 · 보통 파일 아님): {p.name}")


def keep_names(top: Path) -> list[str]:
    """코드 보관 폴더에 들어 있는 이름(실행 폴더를 지워도 남는 흔적) — safe_paths 뒤에만 부른다."""
    k = Path(top) / P.KEEP.name
    return sorted(p.name for p in k.iterdir()) if k.is_dir() else []


def no_traces(root: Path) -> None:
    """쓰기 전 검사 한 곳 — 경로(safe_paths) · 실행 흔적(실행 폴더 · 시도 기록 · 코드 보관본)."""
    safe_paths(root)
    no_run_traces(root)
    old = keep_names(Path(root).parent)
    if old:
        raise CheckRequired(
            f"공식 실행 흔적이 이미 있음(코드 보관본 · 1회 한정): {old[:5]}"
        )


def attempt(root: Path, rid: str, stage: str, err: BaseException) -> None:
    """공식 계산 시작 뒤 실패 = 실행 폴더 밖 시도 기록 한 줄(POC8-06 과 같은 줄 꼴 · 마지막 칸이 연결이면
    열지 않음 = O_NOFOLLOW · 연결을 따라 다른 곳에 쓰지 않는다)."""
    line = {"at": store.iso(store.utc_now()), "run": rid, "stage": stage}
    line["error"] = short(f"{type(err).__name__}: {err}", 300)
    d = Path(root) / rid
    line["present"] = sorted(p.name for p in d.iterdir()) if d.is_dir() else []
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW
    with os.fdopen(
        os.open(Path(root) / ATT, flags, 0o644), "a", encoding="utf-8"
    ) as fh:
        fh.write(json.dumps(line, ensure_ascii=False) + "\n")


def archive(top: Path, rid: str, repo: Path, code: dict[str, str]) -> None:
    """잠금한 코드 목록을 실행 ID 아래에 복사 · 복사본 해시 = 잠금 해시 · SHA256SUMS 는 마지막."""
    d = Path(top) / P.KEEP.name / rid
    d.mkdir(parents=True)
    for x, sha in sorted(code.items()):
        f = d / x
        f.parent.mkdir(parents=True, exist_ok=True)
        if put(f, (Path(repo) / x).read_bytes()) != sha:
            raise CheckRequired(f"보관한 코드가 잠금 해시와 다름: {x}")
    lines = "".join(f"{sha}  {x}\n" for x, sha in sorted(code.items()))
    put(d / SUMS, lines.encode("utf-8"))


def archived(top: Path, rid: str) -> dict[str, str]:
    """보관본을 읽는 곳 한 곳 — SHA256SUMS 줄 꼴 · 중복 없음 · 파일 바이트 해시 = 줄 값 · 연결 없음."""
    names = keep_names(top)
    if names != [rid]:
        raise CheckRequired(f"실행 코드 보관본이 공식 실행 하나가 아님: {names[:5]}")
    d = Path(top) / P.KEEP.name / rid
    if not plain(d / SUMS, top):
        raise CheckRequired(f"실행 코드 보관본 없음 또는 경로에 연결: {rid}")
    try:
        lines = (d / SUMS).read_bytes().decode("utf-8").split("\n")
    except UnicodeDecodeError:
        lines = ["?"]
    rows = [SUM_LINE.fullmatch(x) for x in lines[:-1]]
    sums = {m.group(2): m.group(1) for m in rows if m}
    if lines[-1] or not rows or not all(rows) or len(sums) != len(rows):
        raise CheckRequired(f"실행 코드 보관본 SHA256SUMS 줄 꼴 · 중복 이상: {rid}")
    for x in sums:
        if not plain(d / x, top) or store.sha256_file(d / x) != sums[x]:
            raise CheckRequired(f"실행 코드 보관본 파일이 SHA256SUMS 와 다름: {x}")
    return sums


def read_lock(
    root: Path, lid: Optional[str] = None, sha: Optional[str] = None
) -> tuple[str, dict]:
    """잠금 기록 — lid 를 주면 그 잠금(가장 최신이어야 함) · 없으면 가장 최신. (sha256, 내용)."""
    files = lock_files(root)
    if not files:
        raise CheckRequired("잠금 기록 없음 — lock 을 먼저 실행")
    f = files[-1]
    if lid is not None and f.name != f"lock_{lid}.json":
        raise CheckRequired(f"설정의 잠금이 가장 최신 잠금이 아님: {lid}")
    if not plain(f, Path(root).parent):
        raise CheckRequired(f"잠금 기록이 보통 파일 아님(연결 포함): {f.name}")
    raw = f.read_bytes() if sha is None else pinned(f, sha)
    doc = strict(raw)
    want = LOCK_NAME.fullmatch(f.name).group(1)
    if (
        not isinstance(doc, dict)
        or doc.get("schema") != P.SCHEMA["lock"]
        or doc.get("id") != want
    ):
        raise CheckRequired(f"잠금 기록 꼴 이상: {f.name}")
    return store.sha256_bytes(raw), doc


def the_run(root: Path) -> tuple[Path, dict[str, bytes]]:
    """실행 폴더 하나 · run.json · 산출물 4개를 각각 한 번 읽은 바이트로 확인해 돌려준다."""
    dirs = run_dirs(root)
    if len(dirs) != 1:
        raise CheckRequired(f"공식 실행 폴더가 하나가 아님: {[p.name for p in dirs]}")
    d = dirs[0]
    if (Path(root) / ATT).exists(follow_symlinks=False):
        raise CheckRequired(f"실패 시도 기록이 완료 실행 옆에 있음: {ATT}")
    if not all(plain(d / n, Path(root).parent) for n in ("run.json", *OUT)):
        raise CheckRequired(
            f"공식 실행 파일 없음 또는 보통 파일 아님(경로 연결 포함): {d.name}"
        )
    extra = sorted(p.name for p in d.iterdir() if p.name not in ("run.json", *OUT))
    if extra:
        raise CheckRequired(f"공식 실행 폴더에 다른 파일: {extra[:5]}")
    raw = (d / "run.json").read_bytes()
    meta = strict(raw)
    files = meta.get("files") if isinstance(meta, dict) else None
    want = {"schema": P.SCHEMA["run"], "id": d.name, "status": "OK", "files": files}
    if meta != want or not isinstance(files, dict) or set(files) != set(OUT):
        raise CheckRequired("공식 실행 기록 이상(run.json)")
    got = {"run.json": raw}
    for n in OUT:
        if not isinstance(files[n], str):
            raise CheckRequired(f"공식 실행 기록 해시 형식: {n}")
        got[n] = pinned(d / n, files[n])
    return d, got
