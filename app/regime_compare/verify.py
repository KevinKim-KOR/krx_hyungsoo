"""독립 검산 대조 — 잠긴 사본으로 다른 길(verify_calc)이 다시 계산해 실행 결과를 빠짐없이 대조(판정 §3 · AC1 ~ AC3).

```text
한 판      records.snapshot(잠금 · 입력 사본 셋 · 근거 사본 · 실행 · 결과 셋을 한 번씩 읽은 바이트 · 해시 연결)
대조       기록 밖 고정값(ANCHORS · 등록된 잠금 전부) · 판정 값 = LIT · 잠금 설정 = 지금 설정 · 폴더 목록 · 당시 코드 보관
           · 다시 잠금 검사를 기록에서 다시(결과를 본 앞 잠금마다 사슬 · 고정 칸 같음 · 계산 코드 구문 다름)
           · 기록 시각 순서(잠금 ≤ 실행 시작 ≤ 다음 잠금 · id 앞자리 = 작성 시각 · 실행 · 보관 · 결과 시각 = 시작)
           · 분모(독립 셈) · rows.json 전체(주마다 세 선택의 가치 · 낙폭 · 매매) · report.json 의 요약 · 제외 · 사팔 깔때기 수
           · 결과 첫 장 = 독립 요약으로 다시 쓴 글 · report.md = 글 함수로 다시 쓴 글과 바이트 같음
비교 규칙  같은 모양 · 같은 형식 · 소수 = 상대 · 절대 1e-12 · 목록 순서 그대로
글 칸      사팔 사유 글 · 첫 장 글은 실행 쪽 글 함수로 다시 써서 대조(수는 독립 계산 · 글 꼴은 같은 함수)
보관 코드   결과 파일이 있는 잠금마다 보관 코드만 불러온 새 프로세스(-I -B · 쓰기 없음)가 잠긴 사본으로 다시 계산
           → 결과 파일 sha256 = 기록(계산에 실제로 쓴 코드 = 보관 코드의 증명 · 검증자 r2 F3)
기록       verify/<id>.json(MATCH · MISMATCH · 근거 파일 해시) · 한 판 읽기 · 재계산 실패 = 확인 필요(기록 없음)
```
"""

from __future__ import annotations

import dataclasses
import json
import math
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from app.candidate_compare.flow import run_lock
from app.entry_timing.protocol import REPO, dumps, new_id
from app.ml_evidence import store
from app.regime_compare import flow as FL
from app.regime_compare import records as RR
from app.regime_compare import report as RP
from app.regime_compare import study as ST
from app.regime_compare import verify_calc as VC
from app.regime_compare.protocol import (
    ADOPTION,
    CODE_FILES,
    EV_DIR,
    INPUT_FILE,
    MARKET_FILE,
    PRICE_NOTE,
    READ_NOTE,
    SCHEMA,
    VERIFY_CODE,
    CheckRequired,
    Config,
    recipe,
)

TOL = 1e-12
# 기록 밖 고정값(git 추적) — 공식 잠금마다 lock.json · run.json 의 sha256. 결과를 본 실행은 실행 직후 여기에 한 줄 더한다.
# run.json 없이 결과를 본 실행(RESULTS)은 run_sha256 = None 으로 적는다(그때는 run.json 이 없어야 같음).
# lock.json → 설정 · 봉인 · 코드 · 환경 · 분모 · 입력 사본 셋 · 근거 사본 해시 / run.json → 결과 파일 셋 · 잠금 · 보관 목록 해시
ANCHORS: dict[str, dict[str, str]] = {
    "20261209T062523Z_acc1fca0": {  # 공식 잠금 · 실행 20261209T062600Z_3aa42e26(2026-12-09 KST)
        "lock_sha256": "30369f9a8f54994dd5baf3467721645084e46e15a99f3e1673e820ec86234bb9",
        "run_sha256": "39c5aae75c81f82cf451ca53fde5dd9368e6420a4f3b351c448530e7689b2561",
    },
    "20261209T071329Z_785e87a0": {  # 정정 잠금(코드 결함 정정) · 실행 20261209T071407Z_51a3474a(2026-12-09 KST)
        "lock_sha256": "338405ed3637fc0f4bee4b10c63c5dcb51cc8e67906a10327e2f9b9bb9563ad3",
        "run_sha256": "6647af2ffcff6bd4e70f42a6f33a5b5fe59e46079c1f7ddb3ecc84d468e05fee",
    },
}
CODE_REPO = (
    REPO  # 실제로 불러온 코드의 저장소(설정 저장소가 이와 같아야 · 검증자 r2 F3)
)
# 시험 전용 — 보관 코드 다시 계산 프로세스에 덮어쓸 모듈 값(합성 축의 판단일 범위). 비어 있지 않으면 검산 기록 notes 에 남김.
REPLAY_SET: dict[str, dict[str, Any]] = {}
# 보관 코드 다시 계산(새 프로세스) — 보관 폴더를 맨 앞 경로로 · 잠긴 사본 → flow.locked_inputs → flow.build → 결과 해시
REPLAY = """
import dataclasses, hashlib, importlib, json, sys
from datetime import datetime
from pathlib import Path
base, a = Path(sys.argv[1]).resolve(), json.loads(sys.argv[2])
sys.path.insert(0, str(base))
for mod, kv in a["set"].items():
    m = importlib.import_module(mod)
    for k, v in kv.items():
        setattr(m, k, v)
from app.regime_compare import flow as FL
from app.regime_compare import protocol as PT
from app.regime_compare import records as RR
names = {f.name for f in dataclasses.fields(PT.Config)}
cfg = PT.Config(**{k: Path(v) if k in a["paths"] else v for k, v in a["cfg"].items() if k in names})
root = Path(a["root"])
fs = RR.DiskFS(root)
raw, lk = RR.read_lock(fs, a["lid"])
if hashlib.sha256(raw).hexdigest() != a["lock_sha256"]:
    sys.exit("lock.json 이 확인한 바이트와 다름")
got = FL.locked_inputs(root, fs, a["lid"], lk, cfg)
out = FL.build(got["line"], got["funnel"], lk, a["lid"], a["rid"], datetime.fromisoformat(a["at"]))
mods = [(n, Path(m.__file__).resolve()) for n, m in list(sys.modules.items())
        if getattr(m, "__file__", None)]
kind = [(n == "app" or n.startswith("app."), f.is_relative_to(base), n) for n, f in mods]
far = sorted(n for is_app, inside, n in kind if is_app != inside)  # 보관 밖 app · 보관 안 app 밖
got = {k: hashlib.sha256(v).hexdigest() for k, v in out.items()}
print(json.dumps({"files": got, "outside": far}))
"""
REPORT_KEYS = {
    "schema", "lock", "run", "created_at", "note", "read_note", "adoption", "counts", "summary",
    "excluded",
    "first_page", "sapal",
}  # fmt: skip


def _cmp(a: Any, b: Any, path: str, bad: list[str], n: list[int]) -> None:
    n[0] += 1
    if isinstance(a, dict) and isinstance(b, dict):
        if set(a) != set(b):
            bad.append(f"{path}: 칸 다름 {sorted(set(a) ^ set(b))[:5]}")
            return
        for k in sorted(a):
            _cmp(a[k], b[k], f"{path}.{k}", bad, n)
        return
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            bad.append(f"{path}: 길이 {len(a)} ≠ {len(b)}")
            return
        for i, (x, y) in enumerate(zip(a, b)):
            _cmp(x, y, f"{path}[{i}]", bad, n)
        return
    if type(a) is not type(b):
        bad.append(f"{path}: 형식 {type(a).__name__} ≠ {type(b).__name__}")
        return
    if isinstance(a, float):
        if not math.isclose(a, b, rel_tol=TOL, abs_tol=TOL):
            bad.append(f"{path}: {a} ≠ {b}")
        return
    if a != b:
        bad.append(f"{path}: {a!r} ≠ {b!r}")


def norm(x: Any) -> Any:
    return json.loads(dumps(x))


def _ls(fs: Any, rel: str) -> set[str]:
    return {x for x in fs.names(rel) if x not in RR.OS_META and not x.startswith("._")}


def _anchor(snap: dict[str, Any], bad: list[str], n: list[int]) -> None:
    lid = snap["lid"]
    a = ANCHORS.get(lid)
    n[0] += 1
    if a is None:
        bad.append(f"고정값(ANCHORS)에 이 잠금이 없음: {lid}")
    else:
        _cmp(
            a,
            {
                "lock_sha256": snap["sha"]["lock.json"],
                "run_sha256": snap["sha"]["run/run.json"],
            },
            "anchor",
            bad,
            n,
        )
    if ANCHORS and sorted(ANCHORS)[-1] != lid:
        bad.append("고정값의 마지막 잠금이 검산한 잠금과 다름")


def _bound(cfg: Config) -> None:
    if Path(cfg.repo).resolve() != Path(CODE_REPO).resolve():
        raise CheckRequired(
            f"설정 저장소({cfg.repo})가 실행 코드 저장소({CODE_REPO})와 다름 — 해시 · 보관이 실행 코드와 어긋남"
        )


_env = (
    FL.env
)  # 지금 환경(잠금 env 와 같은 함수) — 다르면 보관 코드로 다시 계산해도 같은 바이트를 기대할 수 없음


def _spawn(cmd: list[str]) -> subprocess.CompletedProcess:
    """보관 코드 실행 요청 — 검산에서 이 한 곳뿐 · 신뢰 확인을 모두 마친 뒤에만 부른다(검증자 r3 F4)."""
    return subprocess.run(cmd, capture_output=True, text=True, timeout=1800)


def _trust(
    fs: Any, lid: str, checked: set[str], bad: list[str], n: list[int]
) -> Optional[dict]:
    """보관 코드 실행 전 신뢰 확인(실행 없음) — 증명할 결과가 없으면 {} · 못 믿으면 사유를 남기고 None."""
    try:
        return _trusted(fs, lid, checked, n)
    except CheckRequired as e:
        why = str(e)
    except (OSError, ValueError, KeyError, TypeError) as e:
        why = f"기록을 읽을 수 없음({type(e).__name__})"
    bad.append(f"보관 코드 실행 안 함({lid}): {why}"[:300])
    return None


def _need(ok: Any, why: str) -> None:
    if not ok:
        raise CheckRequired(why)


def _trusted(fs: Any, lid: str, checked: set[str], n: list[int]) -> dict:
    """증명 의무 = 고정값에 묶인 실행 기록(파일이 남았는지가 아님 · 반박 검토 r3): 결과를 봤을 수 있으면 고정값 ·
    run.json 고정 필수(`records.pin_gap`) · 그 실행 기록이 결과를 만들었으면(OK · 결과 해시 있는 실패) 다시 계산.
    실행할 바이트 = 고정값 → lock · run.json → archive_sha256 → manifest → 보관 파일 바이트(여기서 읽은 그 바이트만 ·
    검증자 r3 F4) · 기록 사슬 · 환경 같음. 증명할 것이 없으면 {}."""
    d = f"locks/{lid}/run"
    pin = ANCHORS.get(lid)
    lock_raw = fs.read(f"locks/{lid}/lock.json")
    why = RR.pin_gap(fs, lid, lock_raw, pin, checked)
    _need(not why, str(why))
    if pin is None or pin["run_sha256"] is None:
        return {}  # 결과를 보지 않은 잠금(위 검사)
    run_raw = fs.read(f"{d}/run.json")
    _need(
        RR.sha(lock_raw) == pin["lock_sha256"] and RR.sha(run_raw) == pin["run_sha256"],
        "lock.json · run.json ≠ 고정값",
    )
    rec, lk = RR.strict_loads(run_raw, "run.json"), RR.strict_loads(
        lock_raw, "lock.json"
    )
    _need(not RR.run_shape(rec, lid) and not RR.lock_shape(lk, lid), "실행 · 잠금 형식")
    if rec["status"] == "FAILED" and not rec["files"]:
        return {}  # 고정된 실패 기록 = 결과 파일 없음
    n[0] += 1
    _need(rec["archive_sha256"], "실행 기록에 보관 해시 없음")
    miss = sorted(nm for nm in rec["files"] if fs.kind(f"{d}/{nm}") != "file")
    _need(not miss, f"결과 파일 없음 {miss}")
    man_raw = fs.read(f"code_archive/{lid}/manifest.json")
    _need(RR.sha(man_raw) == rec["archive_sha256"], "manifest ≠ run.archive_sha256")
    man = RR.strict_loads(man_raw, "manifest.json")
    _need(RR.manifest_ok(man, lid), "보관 목록 형식")
    blobs = {}
    for rel, h in man["files"].items():
        blobs[rel] = fs.read(f"code_archive/{lid}/files/{rel}")
        _need(RR.sha(blobs[rel]) == h, f"보관 {rel} ≠ 목록")
    broken = RR.chain(fs, lid, lock_raw, lk)
    _need(not broken, f"기록 사슬 {broken[:3]}")
    _need(lk["env"] == norm(_env()), "환경이 잠금과 다름")
    st = RR.started(fs, lid)
    return {
        "blobs": blobs,
        "want": dict(sorted(rec["files"].items())),
        "rid": st["id"],
        "at": st["at"],
        "lock_sha256": pin["lock_sha256"],
    }


def _replays(
    fs: Any, cfg: Config, snap: dict[str, Any], bad: list[str], n: list[int]
) -> None:
    """보관 코드 다시 계산(검증자 r2 F3) — 검산의 다른 대조와 대상 잠금 전부의 신뢰 확인이 끝난 뒤 맨 마지막.

    어긋남이 하나라도 있으면(앞 대조 · 어느 잠금의 신뢰 확인이든) 어떤 보관 코드도 실행하지 않는다(검증자 r3 F4).
    """
    locks, checked = RR.ids(fs, "locks", dirs=True), RR.verified_locks(fs)
    upto = locks[: locks.index(snap["lid"]) + 1]
    got = [(p, _trust(fs, p, checked, bad, n)) for p in upto]
    if bad:
        bad.append("어긋남이 있어 보관 코드를 실행하지 않음(실행 0회)")
        return
    for p, t in got:
        if t:
            _replay(fs, cfg, p, t, bad, n)


def _replay(
    fs: Any, cfg: Config, lid: str, t: dict, bad: list[str], n: list[int]
) -> None:
    """신뢰 확인한 바이트만 새 임시 폴더에 써서 새 프로세스(-I -B)로 잠긴 사본 → `flow.build` → 결과 sha256 = 기록.
    lock.json = 확인한 바이트 · 보관 밖 app 모듈 · 보관 안 app 밖 이름 모듈 = 어긋남(반박 검토 r2-1)."""
    c = dataclasses.asdict(cfg)
    a = {
        "cfg": {k: str(v) if isinstance(v, Path) else v for k, v in c.items()},
        "paths": sorted(k for k, v in c.items() if isinstance(v, Path)),
        "root": str(fs.root),
        "lid": lid,
        "rid": t["rid"],
        "at": t["at"],
        "lock_sha256": t["lock_sha256"],
        "set": REPLAY_SET,
    }
    with tempfile.TemporaryDirectory(prefix="poc8_replay_") as tmp:
        base = Path(tmp) / "files"
        for rel, b in t["blobs"].items():
            (base / rel).parent.mkdir(parents=True, exist_ok=True)
            (base / rel).write_bytes(b)
        r = _spawn([sys.executable, "-I", "-B", "-c", REPLAY, str(base), json.dumps(a)])
    if r.returncode != 0:
        tail = (r.stderr.strip().splitlines() or ["?"])[-1]
        bad.append(f"보관 코드 다시 계산 실패({lid}): {tail}"[:300])
        return
    out = json.loads(r.stdout.strip().splitlines()[-1])
    if out["outside"]:
        bad.append(
            f"보관 코드 다시 계산이 보관 밖 app · 보관 안 app 밖 모듈을 불러옴({lid}): {out['outside'][:3]}"
        )
    for nm, h in t["want"].items():
        n[0] += 1
        if out["files"].get(nm) != h:
            bad.append(
                f"보관 코드로 다시 계산한 {nm} 이 기록과 다름({lid}) — 계산에 쓴 코드가 보관 코드와 다름"
            )


def _guard(fs: Any, snap: dict[str, Any], bad: list[str], n: list[int]) -> None:
    """다시 잠금 검사를 기록에서 다시(검증자 r1 F1) — 쓰는 쪽 flow._relock_guard 와 같은 계약.

    기록 밖 고정값 · 당시 코드 보관 · 검산 기록의 잠금은 잠금 목록에 · 검산한 잠금 자신의 기록 사슬(보관 명령 파일 포함)
    · 등록된 앞 잠금은 lock.json · run.json 바이트가 고정값과 같음 · 결과를 본 앞 잠금은 기록 사슬이 맞고 고정 칸이
    이 잠금과 같고 계산 코드 구문 지문(당시 보관 코드끼리)이 다름.
    """
    lid, lk = snap["lid"], snap["lock"]
    locks = RR.ids(fs, "locks", dirs=True)
    arch = RR.ids(fs, "code_archive", dirs=True) if fs.kind("code_archive") else []
    try:
        verified = RR.verified_locks(fs)
    except CheckRequired as e:
        bad.append(f"검산 기록 읽기: {e}"[:300])
        verified = set()
    n[0] += 2
    gone = sorted((set(arch) | set(ANCHORS) | verified) - set(locks))
    if gone:
        bad.append(
            f"잠금 목록에 없는 기록 밖 고정값 · 당시 코드 보관 · 검산 기록: {gone[:5]}"
        )
    broken = RR.chain(fs, lid, snap["raw"]["lock.json"], lk)
    if broken:
        bad.append(f"검산한 잠금 기록 사슬이 어긋남: {broken[:5]}")
    mine = None
    for p in locks[: locks.index(lid)]:
        n[0] += 1
        try:
            raw, pl = RR.read_lock(fs, p)
        except CheckRequired as e:
            bad.append(f"앞 잠금({p}) 읽기: {e}"[:300])
            continue
        why = RR.pin_gap(fs, p, raw, ANCHORS.get(p), verified)
        if why:
            bad.append(f"앞 잠금({p}) {why}")
        if not RR.seen(fs, p, verified):
            continue
        broken = RR.chain(fs, p, raw, pl)
        if broken:
            bad.append(f"결과를 본 앞 잠금({p}) 기록 사슬이 어긋남: {broken[:5]}")
            continue
        for k in RR.FIXED:
            _cmp(pl[k], lk[k], f"다시 잠금 {k} ≠ 결과를 본 잠금 {p}", bad, n)
        if mine is None:
            mine = FL.code_shapes(
                lambda r: fs.read(f"code_archive/{lid}/files/{r}"), lk["code"]
            )
        old = FL.code_shapes(
            lambda r, p=p: fs.read(f"code_archive/{p}/files/{r}"), pl["code"]
        )
        n[0] += 1
        if old == mine:
            bad.append(
                f"다시 잠금 계산 코드가 결과를 본 잠금({p})과 구문상 같음 — 계산 코드 정정 아님"
            )


def _times(fs: Any, snap: dict[str, Any], bad: list[str], n: list[int]) -> None:
    """기록 시각 순서(검증자 r1 F2) — 잠금마다 id 앞자리 = 작성 시각 · 앞 잠금 칸 = 목록 바로 앞
    · 잠금 ≤ 그 실행 시작 ≤ 다음 잠금 · 검산한 실행의 실행 · 보관 · 결과 시각과 id = 시작 표지."""
    lid, run = snap["lid"], snap["run"]
    locks = RR.ids(fs, "locks", dirs=True)
    floor, floor_name = None, ""
    for i, p in enumerate(locks[: locks.index(lid) + 1]):
        n[0] += 3
        try:
            _, pl = RR.read_lock(fs, p)
            st = RR.started(fs, p)
        except CheckRequired as e:
            bad.append(f"잠금({p}) 시각 읽기: {e}"[:300])
            return
        t = RR.when(pl["created_at"])
        if t is None or RR.stamp(t) != p[:16]:
            bad.append(f"잠금({p}) 작성 시각이 id 와 다름: {pl['created_at']!r}")
            return
        if pl["previous_lock"] != (locks[i - 1] if i else None):
            bad.append(f"잠금({p}) previous_lock 이 목록 바로 앞 잠금과 다름")
        if floor is not None and t < floor:
            bad.append(f"잠금({p}) 작성 시각이 {floor_name}보다 앞")
        floor, floor_name = t, "앞 잠금 작성 시각"
        if st is not None:
            ts = RR.when(st["at"])
            if ts < t:
                bad.append(
                    f"시작 시각이 잠금 시각보다 앞: {st['at']!r} < {pl['created_at']!r}"
                )
            floor, floor_name = max(t, ts), "앞 실행 시작 시각"
    st = RR.started(fs, lid)
    if st is None:
        bad.append("검산한 실행의 시작 표지 없음")
        return
    man = RR.archived(fs, lid)
    rep = RR.strict_loads(snap["raw"]["run/report.json"], "report.json")
    n[0] += 1
    _cmp(
        [
            run["id"],
            run["created_at"],
            man["run"],
            man["created_at"],
            rep.get("created_at"),
        ],
        [st["id"], st["at"], st["id"], st["at"], st["at"]],
        "시작 표지 = 실행 · 보관 · 결과의 id · 시각",
        bad,
        n,
    )
    try:  # 앞 검산 기록 = 그 잠금의 실행 id · 실행 시작 뒤 시각(반박 검토 r1-5)
        recs = RR.verified(fs)
    except CheckRequired as e:
        bad.append(f"검산 기록 읽기: {e}"[:300])
        return
    for vid, rec in recs.items():
        n[0] += 1
        vs = RR.started(fs, rec["lock"]) if rec["lock"] in locks else None
        if (
            vs is None
            or rec["run"] != vs["id"]
            or RR.when(rec["created_at"]) < RR.when(vs["at"])
        ):
            bad.append(
                f"검산 기록({vid})의 실행 id · 시각이 그 잠금의 실행 시작과 맞지 않음"
            )


def _folders(
    fs: Any,
    snap: dict[str, Any],
    bad: list[str],
    n: list[int],
    notes: list[str],
    cfg: Config,
) -> None:
    lid, lk, run = snap["lid"], snap["lock"], snap["run"]
    n[0] += 3
    if _ls(fs, f"locks/{lid}") != {"lock.json", INPUT_FILE, MARKET_FILE, EV_DIR, "run"}:
        bad.append(f"잠금 폴더 목록이 다름: {sorted(_ls(fs, f'locks/{lid}'))}")
    if _ls(fs, f"locks/{lid}/run") != {"started.json", "run.json", *RR.RUN_FILES}:
        bad.append(f"실행 폴더 목록이 다름: {sorted(_ls(fs, f'locks/{lid}/run'))}")
    raw = fs.read(f"code_archive/{lid}/manifest.json")
    if RR.sha(raw) != run["archive_sha256"]:
        bad.append("보관 목록 해시가 실행 기록과 다름")
    man = RR.archived(fs, lid)
    for rel, h in man["files"].items():
        n[0] += 1
        if RR.sha(fs.read(f"code_archive/{lid}/files/{rel}")) != h:
            bad.append(f"보관 코드 파일 해시가 목록과 다름: {rel}")
    _cmp(
        {k: v for k, v in man["files"].items() if k in CODE_FILES},
        lk["code"],
        "archive.code",
        bad,
        n,
    )
    now_code = {rel: store.sha256_file(Path(cfg.repo) / rel) for rel in CODE_FILES}
    if now_code != lk["code"]:
        notes.append(
            "지금 저장소의 계산 코드가 잠금 때와 다름(보관 코드 = 잠금 코드는 위에서 대조)"
        )


def _funnel(
    got: dict[str, Any],
    vc: dict[str, Any],
    path: str,
    bad: list[str],
    n: list[int],
    full: bool,
) -> None:
    """사팔 깔때기의 수 · 단계 · 멈춘 사유 묶음 · 사유 글 · 겹친 폭 — 독립 계산과 대조."""
    keys = ("range", "weeks", "regimes", "box", "window", "raw", "stops")
    for k in keys + (("kospi", "etf") if full else ()):
        _cmp(norm(got[k]), norm(vc[k]), f"{path}.{k}", bad, n)
    _cmp(got["order"], 0, f"{path}.order", bad, n)
    cols = ("j", "regime", "stage", "raw_run", "stop", "detail", "overlap", "total")
    e, ve = got["evidence"], vc["evidence"]
    if full:
        _cmp(norm(e), norm(ve), f"{path}.evidence", bad, n)
        _cmp(
            [[r[c] for c in cols] for r in got["box_weeks"]],
            norm(vc["box_weeks"]),
            f"{path}.box_weeks",
            bad,
            n,
        )
        _cmp(
            [[r["j"], r["regime"]] for r in got["full_raw"]],
            vc["full_raw"],
            f"{path}.full_raw",
            bad,
            n,
        )
        _cmp(
            [[r[c] for c in cols] for r in got["recent"]],
            norm(vc["recent"]),
            f"{path}.recent",
            bad,
            n,
        )
    else:
        rd = ve["raw_days"]
        want = {
            "records": ve["records"],
            "batches": ve["batches"],
            "raw_first": rd[0] if rd else None,
            "raw_last": rd[-1] if rd else None,
            "raw_days": len(rd),
            "spans": ve["spans"],
            "ex_dates": ve["ex_dates"],
        }
        _cmp(norm(e), norm(want), f"{path}.evidence", bad, n)
        _cmp(got["full_raw"], vc["full_raw"], f"{path}.full_raw", bad, n)
        _cmp(
            got["recent"],
            [r[:4] + [r[5]] for r in vc["recent"]],
            f"{path}.recent",
            bad,
            n,
        )


def _compare(
    fs: Any, snap: dict[str, Any], vc: dict[str, Any], cfg: Config
) -> tuple[list[str], int, list[str]]:
    bad: list[str] = []
    n = [0]
    notes: list[str] = []
    _checks(fs, snap, vc, cfg, bad, n, notes)
    if REPLAY_SET:
        notes.append(f"보관 코드 다시 계산에 시험용 값 덮어쓰기: {sorted(REPLAY_SET)}")
    # 맨 마지막 · 어긋남이 하나라도 있으면 실행 0회(검증자 r3 F4)
    _replays(fs, cfg, snap, bad, n)
    return bad, n[0], notes


def _checks(fs, snap, vc, cfg, bad, n, notes) -> None:
    """기록 대조(고정값 · 다시 잠금 · 시각) · 잠금 · 결과 내용 대조(독립 다시 계산과 칸마다 · 첫 장 글 · 근거 글)."""
    lk, raw = snap["lock"], snap["raw"]
    _anchor(snap, bad, n)
    _guard(fs, snap, bad, n)
    _times(fs, snap, bad, n)
    _cmp(lk["recipe"]["decided"], VC.LIT, "lock.recipe.decided", bad, n)
    _cmp(lk["recipe"], norm(recipe(cfg)), "lock.recipe", bad, n)
    _folders(fs, snap, bad, n, notes, cfg)
    cnt = dict(lk["counts"])
    sp = cnt.pop("sapal")
    _cmp(cnt, norm(vc["counts"]), "counts", bad, n)
    _funnel(sp, vc["funnel"], "counts.sapal", bad, n, full=False)
    rows = RR.strict_loads(raw["run/rows.json"], "rows.json")
    rep = RR.strict_loads(raw["run/report.json"], "report.json")
    run = snap["run"]
    _cmp(
        [rows.get("schema"), rows.get("lock"), rows.get("run"), sorted(rows)],
        [SCHEMA["rows"], snap["lid"], run["id"], ["lock", "rows", "run", "schema"]],
        "rows.head",
        bad,
        n,
    )
    _cmp(rows["rows"], norm(vc["rows"]), "rows", bad, n)
    if set(rep) != REPORT_KEYS:
        bad.append(f"report: 칸 목록 다름 {sorted(set(rep) ^ REPORT_KEYS)}")
        return
    head = [
        rep["schema"],
        rep["lock"],
        rep["run"],
        rep["note"],
        rep["read_note"],
        rep["adoption"],
    ]
    _cmp(
        head,
        [SCHEMA["report"], snap["lid"], run["id"], PRICE_NOTE, READ_NOTE, ADOPTION],
        "report.head",
        bad,
        n,
    )
    _cmp(rep["counts"], lk["counts"], "report.counts", bad, n)
    _cmp(rep["summary"], norm(vc["summary"]), "report.summary", bad, n)
    _cmp(rep["excluded"], norm(vc["excluded"]), "report.excluded", bad, n)
    _funnel(rep["sapal"], vc["funnel"], "report.sapal", bad, n, full=True)
    fp = norm(ST.first_page(vc["summary"], rep["sapal"], vc["n_weeks"]))
    _cmp(rep["first_page"], fp, "report.first_page", bad, n)
    n[0] += 1
    if RP.report_md(rep, rows).encode("utf-8") != raw["run/report.md"]:
        bad.append("report.md 가 글 함수로 다시 쓴 글과 다름")


def verify(cfg: Config, now: datetime) -> dict[str, Any]:
    if now.tzinfo is None or now.utcoffset() is None:
        raise CheckRequired("시각에 시간대가 없음 — 기록 id 와 작성 시각이 어긋남")
    _bound(cfg)
    with run_lock(cfg.root) as root:
        fs = RR.DiskFS(root)
        locks = RR.ids(fs, "locks", dirs=True) if fs.kind("locks") else []
        if not locks:
            raise CheckRequired("잠금이 없음")
        snap = RR.snapshot(fs, locks[-1])
        t_run = RR.when(snap["run"]["created_at"])
        if t_run is not None and now < t_run:
            raise CheckRequired("검산 시각이 실행 시각보다 앞 — 시계 확인")
        lk, raw = snap["lock"], snap["raw"]
        ev = {r: raw[f"{EV_DIR}/{r}"] for r in lk["input"]["evidence"]}
        try:
            vc = VC.calc(raw[INPUT_FILE], raw[MARKET_FILE], ev, cfg.dd())
        except CheckRequired:
            raise
        except Exception as e:  # noqa: BLE001 — 재계산 실패 = 확인 필요
            raise CheckRequired(
                f"독립 재계산 실패: {type(e).__name__}: {e}"[:300]
            ) from e
        try:
            bad, checked, notes = _compare(fs, snap, vc, cfg)
        except Exception as e:  # noqa: BLE001 — 대조 중 예외 = 어긋남으로 남김
            bad, checked, notes = (
                [f"대조 중 예외: {type(e).__name__}: {e}"[:300]],
                0,
                [],
            )
        vid = new_id(now)
        rec = {
            "schema": SCHEMA["verify"],
            "id": vid,
            "created_at": now.isoformat(),
            "lock": snap["lid"],
            "run": snap["run"]["id"],
            "status": "MISMATCH" if bad else "MATCH",
            "checked": checked,
            "mismatches": bad[:200],
            "files": dict(snap["sha"]),
            "code": {
                rel: store.sha256_file(Path(cfg.repo) / rel) for rel in VERIFY_CODE
            },
            "notes": notes,
        }
        RR.write_record(root, "verify", rec, RR.verify_shape(norm(rec), vid))
        return rec
