"""기록 형식 · 연구 폴더 지문 — 흐름(잠금 · 실행 · 기록 명령) · 검산 · 카드가 같이 쓰는 한 곳(쓰는 곳 ↔ 읽는 곳 같은 기준).

```text
형식      탐색 기록 · 잠금 기록의 칸 목록 · 형식(시각 · 해시 · id · 식 · 코드 · 환경) — 흐름은 어긋나면 확인 필요,
          검산은 어긋남으로 남김(검증자 r3 반박 검토 N5 · N11)
결과 흔적  실행 폴더에 결과 파일(평가 · 보고 · 보고 글)이나 그 임시 파일(.이름.<hex>.tmp)이 있으면 '결과를 보았을 수 있음'
지문      연구 폴더 아래 폴더 · 파일 이름과 파일 내용 해시 전부 — 검산 기록에 남기고 카드가 지금 지문과 대조
          (근거 일부만 묶던 빈틈을 통째로 막음 · r3 F11 · N1 · N2 · N8)
```
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from app.candidate_scoring.protocol import CODE_FILES, COMBOS, SCHEMA, CheckRequired
from app.entry_timing.protocol import RUN_ID, new_id

HEX = re.compile(r"[0-9a-f]{64}")
# 잠금 해시 칸(lock_sha256)이 생기기 전(r2 앞) 형식으로 쓴 완료 실행 — 이 실행만 해시 없이 받는다(이름으로 적은 예외 ·
# 그 밖의 완료 실행 기록에 해시가 없으면 손상 · r5 반박 검토 D1 · 결과서 §12 한계)
LEGACY_UNANCHORED_RUNS = frozenset({"20261127T055715Z_0a4444de"})
RESULT_FILES = ("rows.json", "report.json", "report.md")
TMP = re.compile(
    r"\.(.+)\.[0-9a-f]{32}\.tmp"
)  # entry_timing.protocol.stage_once 임시 이름
EVIDENCE_SUBS = (
    "explore",
    "explore_weeks",
    "locks",
)  # 검산이 기대는 기록(전향 · 검산 · 확인 기록 제외)
ALL_SUBS = EVIDENCE_SUBS + (
    "forward",
    "verify",
)  # 카드가 기대는 기록 전부(화면 캐시 열쇠)
EXPLORE_KEYS = {
    "schema",
    "id",
    "created_at",
    "recipe",
    "seal",
    "code",
    "env",
    "counts",
    "weeks_sha256",
    "result",
}
RESULT_KEYS = {"per_range", "weekly", "score", "chosen", "grid"}
LOCK_KEYS = {
    "schema", "id", "created_at", "reason", "previous_lock", "previous_runs", "explore",
    "explore_drift", "chosen", "recipe", "seal", "code", "env", "counts", "weeks_sha256",
}  # fmt: skip


def loads(raw: bytes) -> Any:
    """기록 해석 — 너무 깊은 중첩(RecursionError)도 해석 못 함(ValueError)으로(손상 판정 한 갈래 · r5 반박 검토 D3)."""
    try:
        return json.loads(raw)
    except RecursionError as e:
        raise ValueError("기록 중첩이 너무 깊음") from e


def tz(v: Any) -> bool:
    try:
        return isinstance(v, str) and datetime.fromisoformat(v).tzinfo is not None
    except ValueError:
        return False


def hexv(v: Any) -> bool:
    return isinstance(v, str) and bool(HEX.fullmatch(v))


def keys(obj: Any, want: set, path: str) -> list[str]:
    if not isinstance(obj, dict):
        return [f"{path}: 객체가 아님"]
    return (
        [] if set(obj) == want else [f"{path}: 칸 목록 {sorted(set(obj) ^ want)} 다름"]
    )


def code_env(obj: dict, path: str) -> list[str]:
    out = []
    code, env = obj.get("code"), obj.get("env")
    if (
        not isinstance(code, dict)
        or set(code) != set(CODE_FILES)  # 칸이 빠지거나 더해지면 손상(검토 D3 · r4 F15)
        or not all(hexv(v) for v in code.values())
    ):
        out.append(f"{path}/code: 형식이 맞지 않음")
    if (
        not isinstance(env, dict)
        or set(env) != {"python", "numpy"}
        or not isinstance(env["python"], str)
    ):
        out.append(f"{path}/env: 형식이 맞지 않음")
    return out


def explore_shape(x: Any, xid: str) -> list[str]:
    out = keys(x, EXPLORE_KEYS, "/explore/record")
    if out:
        return out
    if x["schema"] != SCHEMA["explore"] or x["id"] != xid or not RUN_ID.fullmatch(xid):
        out.append("/explore/record: 형식 · id 가 맞지 않음")
    if not tz(x["created_at"]) or not hexv(x["weeks_sha256"]):
        out.append("/explore/record: 시각 · 해시 형식이 맞지 않음")
    if (
        not isinstance(x["recipe"], dict)
        or not isinstance(x["seal"], dict)
        or not isinstance(x["counts"], dict)
    ):
        out.append("/explore/record: 설정 · 봉인 · 분모 형식이 맞지 않음")
    out += code_env(x, "/explore/record")
    out += keys(x["result"], RESULT_KEYS, "/explore/result")
    if isinstance(x["result"], dict) and x["result"].get("chosen") not in COMBOS:
        out.append("/explore/result/chosen: 식이 아님")
    return out


def lock_shape(lk: Any, lid: str) -> list[str]:
    """잠금 기록 칸 목록 · 형식(정정 잠금 규칙은 검산이 실행 상태와 함께 따로 확인)."""
    out = keys(lk, LOCK_KEYS, "/lock/record")
    if out:
        return out
    if lk["schema"] != SCHEMA["lock"] or lk["id"] != lid or lk["chosen"] not in COMBOS:
        out.append("/lock/record: 형식 · id · 식이 맞지 않음")
    if not tz(lk["created_at"]) or not hexv(lk["weeks_sha256"]):
        out.append("/lock/record: 시각 · 해시 형식이 맞지 않음")
    if (
        not isinstance(lk["recipe"], dict)
        or not isinstance(lk["seal"], dict)
        or not isinstance(lk["counts"], dict)
    ):
        out.append("/lock/record: 설정 · 봉인 · 분모 형식이 맞지 않음")
    out += code_env(lk, "/lock/record")
    ex = lk["explore"]
    if (
        not isinstance(ex, dict)
        or set(ex) != {"id", "sha256"}
        or not hexv(ex.get("sha256"))
    ):
        out.append("/lock/explore: 형식이 맞지 않음")
    if not isinstance(lk["explore_drift"], list) or not all(
        isinstance(d, str) for d in lk["explore_drift"]
    ):
        out.append("/lock/explore_drift: 형식이 맞지 않음")
    if lk["reason"] is not None and not isinstance(lk["reason"], str):
        out.append("/lock/reason: 형식이 맞지 않음")
    if lk["previous_lock"] is not None and not isinstance(lk["previous_lock"], str):
        out.append("/lock/previous_lock: 형식이 맞지 않음")
    pr = lk["previous_runs"]
    if not isinstance(pr, dict) or not all(
        isinstance(v, dict) and all(isinstance(s, str) for s in v.values())
        for v in pr.values()
    ):
        out.append("/lock/previous_runs: 형식이 맞지 않음")
    return out


# ── 읽기 장치(디스크 · 한 판) — 흐름 · 검산 · 카드 · 전향 기록이 같은 분류 함수를 쓴다(r4 F14 · F15 · F16) ──


def _classify(p: Path) -> Optional[str]:
    """한 자리의 종류 — 디스크 · 한 판이 같은 규칙(링크 = other · 따라가지 않음 ·
    읽을 수 없는 파일 · 열 수 없는 폴더 = unreadable · 손상으로 다룸 · r5 F19)."""
    if p.is_symlink():
        return "other"
    if p.is_dir():
        return "dir" if os.access(p, os.R_OK | os.X_OK) else "unreadable"
    if p.is_file():
        return "file" if os.access(p, os.R_OK) else "unreadable"
    return "other" if p.exists() else None


class DiskFS:
    """디스크에서 바로 읽기(쓰기 명령 · 파일 잠금 안) — 한 판(Snap)과 같은 분류:
    경로 중간 단계가 링크 · 폴더 아님이면 그 아래는 없음(판은 링크 안으로 들어가지 않음 · 검토 D2)."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def kind(self, rel: str) -> Optional[str]:
        parts = Path(rel).parts
        cur = self.root
        for j, part in enumerate(parts):
            try:  # 글자 그대로 같은 이름만(대소문자를 가리지 않는 파일 시스템에서도 판과 같게 · r5 반박 검토 D2)
                if part not in os.listdir(cur):
                    return None
            except OSError:
                return None
            cur = cur / part
            k = _classify(cur)
            if k is None or j == len(parts) - 1:
                return k
            if k != "dir":
                return None
        return None

    def names(self, rel: str) -> list[str]:
        k = self.kind(rel)
        if k is None:
            return []
        if k != "dir":
            raise CheckRequired(
                f"연구 폴더 안 실제 폴더가 아니거나 읽을 수 없음: {rel}"
            )
        return sorted(x.name for x in (self.root / rel).iterdir())

    def read(self, rel: str) -> bytes:
        if self.kind(rel) != "file":
            raise FileNotFoundError(rel)
        return (self.root / rel).read_bytes()


class Snap:
    """연구 폴더를 한 번 읽은 판 — 내용 · 목록 · 지문이 모두 같은 바이트에서 나온다."""

    def __init__(
        self, entries: dict[str, tuple[str, Optional[bytes]]], exists: dict[str, bool]
    ) -> None:
        self.entries = entries  # rel → (kind, bytes | None)
        self.exists = exists  # 읽은 맨 위 폴더 → 있었나

    def kind(self, rel: str) -> Optional[str]:
        got = self.entries.get(rel)
        return None if got is None else got[0]

    def names(self, rel: str) -> list[str]:
        k = self.kind(rel)
        if k is None:
            return []
        if k != "dir":  # 폴더 자리에 파일 · 링크 = 손상(빈 폴더로 보지 않음 · 검토 D1)
            raise CheckRequired(
                f"연구 폴더 안 실제 폴더가 아니거나 읽을 수 없음: {rel}"
            )
        pre = rel.rstrip("/") + "/"
        return sorted(
            {
                k.removeprefix(pre).split("/")[0]
                for k in self.entries
                if k.startswith(pre)
            }
        )

    def read(self, rel: str) -> bytes:
        got = self.entries.get(rel)
        if got is None or got[0] != "file":
            raise FileNotFoundError(rel)
        return got[1]

    def digest(self, subs: tuple = EVIDENCE_SUBS) -> str:
        """연구 폴더 지문 — 읽은 그 바이트로(검산 · 카드 · 화면 캐시 같은 계산).

        맨 위 자리 = 종류까지(없음 0 · 폴더 1 · 파일 F+해시 · 링크 등 O · 읽을 수 없음 U — 폴더 · 없음은 이전 지문과
        같은 글자 · r5 F18) · 그 아래 = 폴더 D · 파일 F+해시 · 링크 등 O · 읽을 수 없음 U."""
        h = hashlib.sha256()
        for sub in subs:
            if sub not in self.exists:
                raise ValueError(f"이 판에 없는 폴더: {sub}")
            top = self.entries.get(sub)
            if top is None:
                tok = "0"
            elif top[0] == "dir":
                tok = "1"
            elif top[0] == "file":
                tok = "F" + hashlib.sha256(top[1]).hexdigest()
            else:
                tok = "U" if top[0] == "unreadable" else "O"
            h.update(f"<{sub}:{tok}>".encode())
            pre = sub + "/"
            for rel in sorted(
                (k for k in self.entries if k.startswith(pre)),
                key=lambda k: Path(k).parts,
            ):
                kind, raw = self.entries[rel]
                # 이름 = 운영체제 바이트 그대로(UTF-8 이 아닌 이름도 멈추지 않음 · 보통 이름은 이전과 같은 바이트)
                name = os.fsencode(rel)
                if kind == "dir":
                    h.update(b"D|" + name + b"\n")
                elif kind == "file":
                    h.update(b"F|" + name + b"|" + hashlib.sha256(raw).digest() + b"\n")
                elif kind == "unreadable":
                    h.update(b"U|" + name + b"\n")
                else:
                    h.update(b"O|" + name + b"\n")
        return h.hexdigest()


def read_tree(root: Path, subs: tuple = ALL_SUBS, tries: int = 3) -> Snap:
    """연구 폴더 한 판 — 목록을 따라 모든 파일을 한 번 읽음 · 읽는 사이 사라지거나 바뀌면(쓰기와 겹침) 다시 읽음.

    분류는 디스크 읽기와 같은 `_classify`(링크 = other · 그 안으로 들어가지 않음)."""
    root = Path(root)
    for _ in range(tries):
        entries: dict[str, tuple[str, Optional[bytes]]] = {}
        exists: dict[str, bool] = {}
        try:
            for sub in subs:
                base = root / sub
                exists[sub] = base.exists()
                stack = [base]
                while stack:
                    q = stack.pop()
                    k = _classify(q)
                    if k is None:
                        continue
                    rel = str(q.relative_to(root))
                    try:
                        entries[rel] = (k, q.read_bytes() if k == "file" else None)
                        if k == "dir":
                            stack.extend(q.iterdir())
                    except PermissionError:  # 확인 뒤 권한이 바뀜 — 읽을 수 없음 칸으로
                        entries[rel] = ("unreadable", None)
            return Snap(entries, exists)
        except (FileNotFoundError, NotADirectoryError, IsADirectoryError):
            continue  # 쓰기 명령이 임시 이름을 지우는 사이 등 — 다시 읽음
    raise CheckRequired("연구 폴더가 읽는 사이 계속 바뀜 — 다시 열어 주세요")


def tree_digest(root: Path, subs: tuple = EVIDENCE_SUBS) -> str:
    return read_tree(root, subs).digest(subs)


def _id_time(stem: str) -> Optional[datetime]:
    """기록 id(시각 꼴 · 올바른 날짜)의 시각 — 아니면 None."""
    if not RUN_ID.fullmatch(stem):
        return None
    try:
        return datetime.strptime(stem[:16], "%Y%m%dT%H%M%SZ").replace(
            tzinfo=timezone.utc
        )
    except ValueError:
        return None


def record_names(fs, rel: str) -> tuple[list[str], list[str]]:
    """기록 폴더(검산 기록) — (기록 id 목록 · 이름 순서 = 쓴 순서, 기록이 아닌 이름 목록).

    기록 = `<id>.json` 보통 파일 · id = 시각 꼴 · 올바른 날짜 · 숨김 이름(쓰기 임시 파일)은 뺌.
    그 밖의 이름(다른 이름 · 읽을 수 없는 파일 · 폴더 · 링크 · 날짜가 틀린 시각 꼴)은 '기록 아님'으로 돌려줌 —
    카드는 손상으로 · 새 id 는 그 이름들보다도 뒤로(카드 · 쓰기가 같은 규칙 · r6 반박 검토 D2)."""
    good, bad = [], []
    for n in fs.names(rel):
        if n.startswith("."):
            continue
        stem = n.removesuffix(".json")
        if (
            n.endswith(".json")
            and fs.kind(f"{rel}/{n}") == "file"
            and _id_time(stem) is not None
        ):
            good.append(stem)
        else:
            bad.append(n)
    return sorted(good), sorted(bad)


def next_id(fs, rel: str, now: datetime) -> str:
    """새 기록 id — 그 폴더에서 기록이 될 수 있는 모든 이름(종류와 관계없이 `<id>` · `<id>.json` 꼴 · 올바른 날짜)
    보다 뒤(시계가 뒤로 가도 '쓴 순서 = 이름 순서' · r6 F20 · 반박 검토 D1 · D2).

    지금 시각으로 만든 id 가 그 이름들보다 앞이거나 같으면 가장 뒤 이름의 1초 뒤로 만든다. 실제 시각은 기록의
    created_at 에 그대로 남는다. 날짜가 틀린 시각 꼴 이름은 세지 않는다(멈추지 않음 · 카드는 손상으로 봄)."""
    rid = new_id(now)
    have = [
        stem
        for stem in (
            n.removesuffix(".json") for n in fs.names(rel) if not n.startswith(".")
        )
        if _id_time(stem) is not None
    ]
    if have and max(have) >= rid:
        try:
            rid = new_id(_id_time(max(have)) + timedelta(seconds=1))
        except OverflowError as e:
            raise CheckRequired(
                f"기록 이름이 너무 뒤 시각({max(have)}) — 뒤 순서로 쓸 수 없음(확인 필요)"
            ) from e
    return rid


def ids(fs, rel: str) -> list[str]:
    """한 폴더의 기록 id(숨김 이름 빼고 · 파일은 확장자 뺀 이름)."""
    return sorted(
        (Path(n).stem if fs.kind(f"{rel}/{n}") == "file" else n)
        for n in fs.names(rel)
        if not n.startswith(".")
    )


def lock_ids(fs) -> list[str]:
    """잠금 = lock.json 까지 쓴 실제 폴더만(숨김 이름 빼고).

    손상(확인 필요): 잠금 자리가 낱 파일 · 링크 등(쓰기 명령은 locks 아래에 폴더만 만듦 · r5 반박 검토 D6) ·
    lock.json 자리가 파일 아님 · 실행 흔적(runs)이 있는데 lock.json 없음(r3 F13 · 검토 D1 · D2)."""
    out, slot, orphan = [], [], []
    for n in fs.names("locks"):
        if n.startswith("."):
            continue
        k = fs.kind(f"locks/{n}")
        lk = fs.kind(f"locks/{n}/lock.json")
        if k != "dir" or lk not in (None, "file"):
            slot.append(n)
        elif lk == "file":
            out.append(n)
        elif fs.kind(f"locks/{n}/runs") is not None:
            orphan.append(n)
    if orphan:
        raise CheckRequired(
            f"잠금 기록이 없는데 실행 흔적이 있음(손상): {', '.join(orphan)}"
        )
    if slot:
        raise CheckRequired(
            f"잠금 자리가 실제 폴더 · 잠금 기록 파일이 아님(손상): {', '.join(slot)}"
        )
    return sorted(out)


def run_ids(fs, lid: str) -> list[str]:
    """실행 = runs 아래 실제 폴더(숨김 이름 빼고) · 파일 · 링크가 있으면 손상(검토 D1)."""
    d = f"locks/{lid}/runs"
    out = []
    for n in fs.names(d):
        if n.startswith("."):
            continue
        if fs.kind(f"{d}/{n}") != "dir":
            raise CheckRequired(f"실행 자리가 실제 폴더가 아님: {d}/{n}")
        out.append(n)
    return sorted(out)


def run_status(fs, lid: str, rid: str) -> str:
    """실행 상태 — OK · FAILED · STARTED(run.json 없음) · BROKEN(run.json 손상 · 파일 아님) · RESULTS.

    RESULTS = OK 가 아닌데 결과 파일 · 그 임시 파일이 남음 = 결과를 보았을 수 있음(r3 F12 · N10) ·
    FAILED · STARTED 는 결과 흔적이 하나도 없을 때만."""
    d = f"locks/{lid}/runs/{rid}"
    seen = False
    for n in fs.names(d):
        m = TMP.fullmatch(n)
        if n in RESULT_FILES or (m and m.group(1) in RESULT_FILES):
            seen = True
    k = fs.kind(f"{d}/run.json")
    if k is None:
        return "RESULTS" if seen else "STARTED"
    if k != "file":
        return "BROKEN"
    try:
        st = loads(fs.read(f"{d}/run.json")).get("status")
    except (OSError, ValueError, AttributeError):
        return "BROKEN"
    if not isinstance(st, str):
        return "BROKEN"
    return "RESULTS" if st != "OK" and seen else st


def record(fs, rel: str) -> tuple[bytes, dict[str, Any]]:
    """기록 한 개(바이트 · 해석) — 없음 · 손상 · 객체 아님 = 확인 필요."""
    try:
        raw = fs.read(rel)
        rec = loads(raw)
    except (OSError, ValueError) as e:
        raise CheckRequired(f"기록을 읽을 수 없음: {rel}({type(e).__name__})") from e
    if not isinstance(rec, dict):
        raise CheckRequired(f"기록 형식이 맞지 않음: {rel}")
    return raw, rec


def read_lock(fs, lid: str) -> tuple[bytes, dict[str, Any]]:
    """잠금 하나를 엄격히 — 마지막 잠금 · 앞선 잠금 · 전향 기록이 가리키는 잠금 모두 같은 한 함수(r4 F15 · r5 F17):
    형식(칸 목록 · 코드 칸 = 정해진 파일 목록) + 그 잠금의 실행이 실행 때 남긴 잠금 해시와 같음.

    해시는 실행 기록에 있을 때만 대조한다(r2 앞 형식 실행 기록에는 없음 · 결과서 한계 · 검토 D3)."""
    raw, lock = record(fs, f"locks/{lid}/lock.json")
    bad = lock_shape(lock, lid)
    if bad:
        raise CheckRequired(f"잠금 형식이 맞지 않음({lid}): {bad[0]}")
    sha = hashlib.sha256(raw).hexdigest()
    for rid in run_ids(fs, lid):
        rel = f"locks/{lid}/runs/{rid}/run.json"
        k = fs.kind(rel)
        if k is None:
            continue  # 실행 기록 없음(STARTED · RESULTS) — 대조할 해시가 없음(결과서 §12 한계)
        try:
            if k != "file":
                raise ValueError("실행 기록 자리가 파일이 아님")
            run = loads(fs.read(rel))
            if not isinstance(run, dict):
                raise ValueError("실행 기록이 객체가 아님")
        except (
            OSError,
            ValueError,
        ) as e:  # 원자적으로 쓰는 기록 — 손상이면 대조를 건너뛰지 않고 멈춤(D1)
            raise CheckRequired(
                f"실행 기록을 읽을 수 없어 잠금을 대조하지 못함: {lid}/{rid}({e})"
            ) from e
        if "lock_sha256" not in run:
            # 실패 기록(FAILED)은 해시 칸 없는 형식 · 완료 실행은 이름으로 적은 옛 형식만 예외(D1)
            if run.get("status") == "OK" and rid not in LEGACY_UNANCHORED_RUNS:
                raise CheckRequired(f"완료 실행 기록에 잠금 해시가 없음: {lid}/{rid}")
            continue
        if run["lock_sha256"] != sha:
            raise CheckRequired(f"잠금 기록이 그 실행 때와 다름: {lid}/{rid}")
    return raw, lock


def latest_lock(fs) -> tuple[str, dict[str, Any]]:
    got = lock_ids(fs)
    if not got:
        raise CheckRequired("잠금이 없음 — prepare 먼저")
    return got[-1], read_lock(fs, got[-1])[1]


def read_explore(fs) -> tuple[str, dict[str, Any]]:
    """탐색 기록 하나를 엄격히 + 탐색 주 기록 파일 해시(r3 N11)."""
    got = ids(fs, "explore")
    if len(got) != 1:
        raise CheckRequired(f"탐색 기록이 하나가 아님({len(got)}개)")
    raw, rec = record(fs, f"explore/{got[0]}.json")
    bad = explore_shape(rec, got[0])
    if bad:
        raise CheckRequired(f"탐색 기록 형식이 맞지 않음: {bad[0]}")
    try:
        xw = fs.read(f"explore_weeks/{got[0]}.json")
    except OSError:
        xw = None
    if xw is None or hashlib.sha256(xw).hexdigest() != rec["weeks_sha256"]:
        raise CheckRequired("탐색 주 기록 파일이 없거나 탐색 기록의 해시와 다름")
    return hashlib.sha256(raw).hexdigest(), rec


def evidence(fs, lid: str, rid: str) -> dict[str, Optional[str]]:
    """검산이 읽는 근거 파일 9개의 위치(탐색 기록이 하나가 아니거나 탐색 자리 손상이면 탐색 두 칸 None ·
    검산은 그 칸을 어긋남으로 남김 · r5 F19)."""
    try:
        got = ids(fs, "explore")
    except CheckRequired:
        got = []
    xid = got[0] if len(got) == 1 else None
    ld, rd = f"locks/{lid}", f"locks/{lid}/runs/{rid}"
    return {
        "explore.json": f"explore/{xid}.json" if xid else None,
        "explore_weeks.json": f"explore_weeks/{xid}.json" if xid else None,
        "lock.json": f"{ld}/lock.json",
        "weeks.json": f"{ld}/weeks.json",
        **{
            n: f"{rd}/{n}"
            for n in (
                "report.json",
                "report.md",
                "rows.json",
                "run.json",
                "started.json",
            )
        },
    }
