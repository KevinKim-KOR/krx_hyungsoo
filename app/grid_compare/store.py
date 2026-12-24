"""POC8-08 기록 폴더 · 파일 경로 검사(PLAN §7-1).

- 연구 폴더 아래 각 단계가 연결(링크)이거나 보통 폴더가 아니면, 파일이 연결이거나 보통 파일이 아니면 읽기 · 쓰기 전에 거절한다.
- 새 파일만 쓴다(덮어쓰기 없음) · 목록은 상한 개수까지만 읽는다.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

from app.range_paper import inputs as IN
from app.range_paper.inputs import RecordError

RESEARCH = Path("state/ml/research/poc8_08")
COMP_DIR = RESEARCH / "comparisons"
PLAN_DIR = RESEARCH / "plans"
OBS_DIR = RESEARCH / "observations"
MAX_FILES = 500


class PathError(RecordError):
    """기록 경로가 보통 폴더 · 파일이 아님(연결 · 종류 틀림)."""


def _check_dirs(root: Path, folder: Path) -> None:
    cur = root
    for part in folder.parts:
        cur = cur / part
        if not os.path.lexists(cur):
            return
        st = os.lstat(cur)
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            raise PathError(f"{cur.relative_to(root)} 가 보통 폴더가 아님")


def check_file(p: Path) -> None:
    st = os.lstat(p)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        raise PathError(f"{p.name} 가 보통 파일이 아님")


def record_path(root: Path, folder: Path, rid: str) -> Path:
    _check_dirs(root, folder)
    p = root / folder / f"{rid}.json"
    if os.path.lexists(p):
        check_file(p)
    return p


def exists(root: Path, folder: Path, rid: str) -> bool:
    return os.path.lexists(root / folder / f"{rid}.json")


def write_once(root: Path, folder: Path, rid: str, data: bytes) -> None:
    """새 파일만 · 폴더를 하나씩 만들며 연결 · 종류를 다시 확인한다."""
    record_path(root, folder, rid)
    cur = root
    for part in folder.parts:
        cur = cur / part
        if not os.path.lexists(cur):
            os.mkdir(cur)
        _check_dirs(root, folder)
    IN.write_new(record_path(root, folder, rid), data)


def files(root: Path, folder: Path) -> tuple[list[Path], list[tuple[str, str]]]:
    _check_dirs(root, folder)
    base = root / folder
    if not os.path.lexists(base):
        return [], []
    names = sorted(
        p for p in base.iterdir() if p.suffix == ".json" and not p.name.startswith(".")
    )
    rest = len(names) - MAX_FILES
    if rest <= 0:
        return names, []
    return names[:MAX_FILES], [
        (f"{rest}개", f"기록 {len(names)}개 중 {MAX_FILES}개만 읽음")
    ]
