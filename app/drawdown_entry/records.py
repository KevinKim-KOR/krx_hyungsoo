"""POC8-06 기록 — 잠금 · 공식 1회 · 실행 코드 보관 · 읽는 곳 엄격 검사(PLAN §7 · POC8-04 · 05 방식).

읽는 곳은 한 곳씩: 기록 JSON(strict) · 실행 폴더(the_run) · 잠금(read_lock) · 코드 보관본(archived).
연구 폴더(state/ml/research) 아래 기록 폴더 · 실행 폴더 · 보관 폴더 · 파일은 이 절차가 직접 만든다
→ 한 칸이라도 연결(심볼릭 링크)이면 받지 않는다(plain).
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any, Iterable, Optional

from app.drawdown_entry import protocol as P
from app.ml_evidence import store

CheckRequired = P.CheckRequired
LOCK = ".run.lock"  # 기록 폴더 잠금 파일(실행 폴더 세기에 안 들어감)
ATT = "attempts.jsonl"  # 공식 계산이 시작된 뒤 실패한 시도(실행 폴더 밖 · 지워도 남는 흔적)
OUT = ("config.json", "days.json", "result.json", "report.md")
SUMS = "SHA256SUMS"
SUM_LINE = re.compile(r"([0-9a-f]{64})  (\S+)")  # shasum -a 256 출력 꼴
LOCK_NAME = re.compile(r"lock_(\d{8}T\d{6}Z_[0-9a-f]{8})\.json")
TOPS = ("app", "scripts")  # 실행 코드 목록 = 이 두 폴더에서 실제로 불러온 .py 전부


def dump(obj: Any) -> bytes:
    text = json.dumps(obj, ensure_ascii=False, indent=1, allow_nan=False)
    return (text + "\n").encode("utf-8")


def norm(obj: Any) -> Any:
    return json.loads(dump(obj))


def put(path: Path, data: bytes) -> str:
    with open(path, "xb") as fh:  # 덮어쓰기 없음
        fh.write(data)
    return store.sha256_bytes(data)


def short(text: str, n: int) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"


def _no_const(name: str) -> Any:
    raise ValueError(f"JSON 수 아님: {name}")


def _no_dup(pairs: list) -> dict:
    keys = [k for k, _ in pairs]
    if len(keys) != len(set(keys)):
        raise ValueError("JSON 칸 이름 중복")
    return dict(pairs)


def strict(raw: bytes) -> Any:
    """기록 JSON — UTF-8 · NaN · Infinity 없음 · 칸 이름 중복 없음. 아니면 확인 필요."""
    try:
        return json.loads(
            raw.decode("utf-8"), parse_constant=_no_const, object_pairs_hook=_no_dup
        )
    except (UnicodeDecodeError, ValueError) as e:
        raise CheckRequired(f"기록 JSON 꼴 이상: {e}") from e


def pinned(path: Path, sha: str) -> bytes:
    data = Path(path).read_bytes()
    if store.sha256_bytes(data) != sha:
        raise CheckRequired(f"기록 해시 다름: {Path(path).name}")
    return data


def plain(p: Path, top: Path) -> bool:
    """p = 보통 파일 · top(연구 폴더) 아래 p 까지 모든 칸이 연결 아님. top 과 그 위는 환경이라 보지 않는다."""
    rel = Path(p).relative_to(top).parts
    links = (Path(top).joinpath(*rel[:i]).is_symlink() for i in range(1, len(rel) + 1))
    return Path(p).is_file() and not any(links)


def run_dirs(root: Path) -> list[Path]:
    return (
        sorted(p for p in Path(root).iterdir() if p.is_dir())
        if Path(root).is_dir()
        else []
    )


def no_run_traces(root: Path) -> None:
    old = [p.name for p in run_dirs(root)] + [ATT] * (Path(root) / ATT).exists()
    if old:
        raise CheckRequired(f"공식 실행 흔적이 이미 있음(1회 한정): {old}")


def attempt(root: Path, rid: str, stage: str, err: BaseException) -> None:
    line = {"at": store.iso(store.utc_now()), "run": rid, "stage": stage}
    line["error"] = short(f"{type(err).__name__}: {err}", 300)
    d = Path(root) / rid
    line["present"] = sorted(p.name for p in d.iterdir()) if d.is_dir() else []
    with open(Path(root) / ATT, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(line, ensure_ascii=False) + "\n")


# ── 실행 코드 — 불러온 모듈 목록(런타임) · 해시 · 보관 ─────────────────────────────────────
def inventory(repo: Path) -> list[str]:
    """지금 프로세스가 불러온 저장소 코드(app/ · scripts/ 아래 .py) — 정적 import 세기가 아님(POC8-05 교훈)."""
    top = Path(repo).resolve()
    out = set()
    for m in list(sys.modules.values()):
        f = getattr(m, "__file__", None)
        if not f:
            continue
        p = Path(f).resolve()
        try:
            rel = p.relative_to(top)
        except ValueError:
            continue
        if rel.parts and rel.parts[0] in TOPS and p.suffix == ".py":
            out.add(rel.as_posix())
    return sorted(out)


def code_hashes(repo: Path, paths: Iterable[str]) -> dict[str, str]:
    out = {}
    for x in sorted(paths):
        f = Path(repo) / x
        if not f.is_file() or f.is_symlink():
            raise CheckRequired(f"실행 코드 파일 없음 또는 연결: {x}")
        out[x] = store.sha256_file(f)
    return out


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
    d = Path(top) / P.KEEP.name / rid
    if not plain(d / SUMS, top):
        raise CheckRequired(f"실행 코드 보관본 없음 또는 경로에 연결: {rid}")
    try:
        lines = (d / SUMS).read_bytes().decode("utf-8").split("\n")
    except UnicodeDecodeError:
        lines = ["?"]
    rows = [SUM_LINE.fullmatch(x) for x in lines[:-1]]
    sums = {m.group(2): m.group(1) for m in rows if m}
    if lines[-1] or not rows or len(sums) != len(rows):
        raise CheckRequired(f"실행 코드 보관본 SHA256SUMS 줄 꼴 · 중복 이상: {rid}")
    for x in sums:
        if not plain(d / x, top) or store.sha256_file(d / x) != sums[x]:
            raise CheckRequired(f"실행 코드 보관본 파일이 SHA256SUMS 와 다름: {x}")
    return sums


# ── 잠금(결과를 열기 전 고정) ─────────────────────────────────────────────────────────────
def lock_files(root: Path) -> list[Path]:
    if not Path(root).is_dir():
        return []
    return sorted(p for p in Path(root).iterdir() if LOCK_NAME.fullmatch(p.name))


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


# ── 공식 실행 폴더(읽는 곳 한 곳) ─────────────────────────────────────────────────────────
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
