"""기록 흐름 — 분모 → 잠금 → 실행(잠금마다 한 번) · 모든 쓰기는 연구 폴더 파일 잠금 안 · 새 파일만 · 원자적.

```text
count   봉인 확인 → 주 목록 · 세 경로 판단 · 매일 보유(계좌 값 없음) → counts/<id>.json
lock    판정서 §3 일곱 값 = 코드 기대값에서 뽑은 값 · 다시 센 분모 = 코드 기대값 · 앞 잠금이 있으면 사유
        (빈칸 · 공백만은 사유 아님 · 첫 잠금은 사유 없음) · 시각은 시간대 있음
        · 결과를 보았을 수 있는 실행 뒤면 계산 코드 결함 정정만(검산 · 명령 파일만 바뀐 것은 아님)
        · 앞 잠금은 기록 사슬이 맞을 때만 믿음(기록 밖 고정값 → 실행 기록의 잠금 · 보관 해시 → 보관 manifest
          → 보관 파일 바이트 · 어긋나면 멈춤 · 검증자 r3 F4) · 기록 밖 고정값의 잠금 · 당시 코드 보관 폴더가
          모두 잠금 목록에 있어야(숨긴 앞 잠금)
        → locks/<id>/lock.json
run     마지막 잠금 · 실행 폴더 없음 · 실행 시각 ≥ 잠금 시각 · 코드 · 보관 파일 · 환경 · 설정 · 봉인 · 분모가
        잠금과 같을 때만
        → started.json → 당시 코드 보관 → 두 결과를 임시 이름에 다 씀 → weeks.json · report.json 이름 붙임
        → run.json(OK · 해시) · 실패 = run.json(FAILED · 결과 쓰기를 시작했는지)
```
POC7-15 흐름(`replace_confirm.flow`)의 일반 도구(norm · lock_ids · run_state)를 불러 쓴다. '결과를 봄' 판정은 검산과
같은 계약으로 이 파일에 둔다(`_seen` · 반박 검토 r3 F3 · F5).
"""

from __future__ import annotations

import contextlib
import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from app.candidate_compare import population as PO
from app.candidate_compare.flow import run_lock
from app.continuous_replace import study as ST
from app.continuous_replace import summary as SM
from app.continuous_replace.protocol import (
    ARCHIVE_EXTRA,
    AVAILABILITY,
    CODE_FILES,
    PATH_NAMES,
    PRICE_NOTE,
    R2_NOTE,
    REASONS,
    SCHEMA,
    SCOPE,
    ZERO_NAME,
    CheckRequired,
    Config,
    decided_view,
    recipe,
)
from app.entry_timing import protocol as EP
from app.entry_timing.protocol import dumps, inside, new_id, write_once
from app.ml_evidence import store
from app.replace_confirm.flow import lock_ids, norm, run_state

__all__ = ["run_lock", "lock_ids", "run_state", "norm", "count", "lock", "run"]

FIXED = (
    "recipe",
    "seal",
    "env",
    "counts",
)  # 결과를 본 뒤 정정 잠금에서 바꿀 수 없는 칸


def code_hashes(repo: Path) -> dict[str, str]:
    return {rel: store.sha256_file(Path(repo) / rel) for rel in CODE_FILES}


def aux_hashes(repo: Path) -> dict[str, str]:
    return {rel: store.sha256_file(Path(repo) / rel) for rel in ARCHIVE_EXTRA}


def _write(root: Path, path: Path, obj: Any) -> str:
    inside(root, path.parent, make=True)
    return write_once(root, path, dumps(obj))


# 쓰는 쪽 = 검산(verify._times)과 같은 기준 — 검산을 통과할 수 없는 기록은 쓰기 전에 거부(검증자 r2 F3)
def _aware(now: datetime) -> None:
    """시간대 없는 시각이면 기록 id(UTC) 와 작성 시각 글자가 어긋남."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise CheckRequired("시각에 시간대가 없음 — 기록 id 와 작성 시각이 어긋남")


def _reason_ok(reason: Any) -> bool:
    """다시 잠금 사유 = 빈칸 · 공백만이 아닌 글자."""
    return isinstance(reason, str) and bool(reason.strip())


# 실제로 불러온 코드의 저장소(entry_timing.protocol 파일 위치) — 해시 · 보관은 이 위치의 파일만(반박 검토 C1)
CODE_REPO = EP.REPO


def _bound(cfg: Config) -> None:
    """설정의 저장소 = 실행되는 코드의 저장소 · 다르면 다른 파일의 해시로 잠금 · 실행하게 됨."""
    if Path(cfg.repo).resolve() != Path(CODE_REPO).resolve():
        raise CheckRequired(
            f"설정 저장소({cfg.repo})가 실행 코드 저장소({CODE_REPO})와 다름 — 해시 · 보관이 실행 코드와 어긋남"
        )


def _after_lock(now: datetime, lk: dict[str, Any]) -> None:
    """실행 시각 ≥ 잠금 작성 시각."""
    if now < datetime.fromisoformat(lk["created_at"]):
        raise CheckRequired("실행 시각이 잠금 작성 시각보다 앞 — 시계 확인")


def load(cfg: Config) -> tuple[PO.Data, list, dict, dict, dict]:
    """봉인 확인(전후 같음) → 주 목록 → 세 경로 판단 · 매일 보유 → 분모 · 봉인 요약."""
    data = PO.load(cfg.compare())
    weeks = ST.week_list(data, cfg)
    wk = ST.walk(data, weeks)
    return data, weeks, wk, norm(ST.counts(weeks, wk, cfg)), norm(data.panel.seal)


def read_lock(root: Path, lid: str) -> tuple[bytes, dict[str, Any]]:
    raw = EP.read_inside(root, root / "locks" / lid / "lock.json")
    rec = json.loads(raw.decode("utf-8"))
    if rec.get("schema") != SCHEMA["lock"] or rec.get("id") != lid:
        raise CheckRequired(f"잠금 형식이 다름: {lid}")
    return raw, rec


def count(cfg: Config, now: datetime) -> dict[str, Any]:
    _aware(now)
    with run_lock(cfg.root) as root:
        _, _, _, cnt, seal = load(cfg)
        rid = new_id(now)
        rec = {
            "schema": SCHEMA["count"],
            "id": rid,
            "created_at": now.isoformat(),
            "seal": seal,
            "counts": cnt,
            "decided_view": decided_view(cnt),
            "code": code_hashes(cfg.repo),
        }
        _write(root, root / "counts" / f"{rid}.json", rec)
        return rec


def _anchors() -> dict[str, dict[str, str]]:
    """기록 밖 고정값(검산 · 대조와 같은 `verify.ANCHORS`) — 불러오기 순환을 피해 쓸 때 읽는다."""
    from app.continuous_replace import verify as VF

    return VF.ANCHORS


QUIET = {"started.json", "run.json"}  # 결과 없는 실행 폴더에 남을 수 있는 이름
QUIET_TMP = re.compile(r"\.(started|run)\.json\.[0-9a-f]{32}\.tmp")


def _finder(name: str) -> bool:
    """맥 Finder 가 만드는 파일(.DS_Store · ._*) — 기록이 아님(replace_confirm.verify._listing 과 같음)."""
    return name == ".DS_Store" or name.startswith("._")


def _seen(root: Path, p: str) -> bool:
    """결과를 보았을 수 있는 실행(검산 verify._seen 과 같은 계약 · 반박 검토 r3 F3 · F5).

    실행 폴더 없음 = 아님 · 시작 표지 · 실행 기록 · 그 임시 이름 · Finder 파일 밖 항목이 하나라도 = 봄
    · 실행 기록 없음 = 아님 · 실행 기록(보통 파일만)이 'FAILED · 결과 쓰기 전(results_written = false)'이
    아니면 = 봄(상태 글자가 무엇이든).
    """
    d = root / "locks" / p / "run"
    if not os.path.lexists(d):
        return False
    names = {q.name for q in inside(root, d).iterdir() if not _finder(q.name)}
    if any(nm not in QUIET and not QUIET_TMP.fullmatch(nm) for nm in names):
        return True
    if "run.json" not in names:
        return False
    rec = EP.read_json_inside(root, d / "run.json")
    return not (
        isinstance(rec, dict)
        and rec.get("status") == "FAILED"
        and rec.get("results_written") is False
    )


def _present(root: Path, prev: list[str], anchors: dict) -> None:
    """기록 밖 고정값의 잠금 · 당시 코드 보관 폴더가 모두 잠금 목록에 있어야(숨긴 앞 잠금 · 반박 검토 r3 F1)."""
    gone = set(anchors) - set(prev)
    arch = root / "code_archive"
    if os.path.lexists(arch):
        kept = {q.name for q in inside(root, arch).iterdir() if not _finder(q.name)}
        gone |= kept - set(prev)
    if gone:
        raise CheckRequired(
            f"잠금 목록에 없는 앞 잠금 기록이 있음({sorted(gone)[:5]}) — 기록 밖 고정값 · 당시 코드 보관과 "
            "잠금 폴더 확인"
        )


def _chain(root: Path, p: str, raw: bytes, pl: dict[str, Any]) -> Optional[str]:
    """결과를 본 앞 잠금 p 의 기록 사슬 — 어긋난 고리 이름 · 맞으면 None(검산 verify._chain 과 같은 계약).

    시작 표지 → (실행 기록이 OK 면 그 잠금 · 보관 해시) → 보관 manifest(잠금 · 실행 id · 파일 해시 = 잠금 코드)
    → 보관 파일 바이트. 결과는 보관 뒤에만 쓰이므로 결과를 본 잠금에는 보관이 있어야 한다.
    """
    d = root / "locks" / p / "run"
    base = root / "code_archive" / p
    st = EP.read_json_inside(root, d / "started.json")
    if not isinstance(st, dict) or st.get("lock") != p:
        return "started.lock"
    if not os.path.lexists(base / "manifest.json"):
        return "보관 manifest 없음"
    man_raw = EP.read_inside(root, base / "manifest.json")
    man = json.loads(man_raw.decode("utf-8"))
    if not isinstance(man, dict) or man.get("lock") != p:
        return "manifest.lock"
    if man.get("run") != st.get("id"):
        return "manifest.run ≠ started.id"
    if os.path.lexists(d / "run.json"):
        rec = EP.read_json_inside(root, d / "run.json")
        if not isinstance(rec, dict) or rec.get("lock") != p:
            return "run.lock"
        if rec.get("id") != st.get("id"):
            return "run.id ≠ started.id"
        if rec.get("status") == "OK":
            if rec.get("lock_sha256") != store.sha256_bytes(raw):
                return "run.lock_sha256 ≠ lock.json"
            if rec.get("archive_sha256") != store.sha256_bytes(man_raw):
                return "run.archive_sha256 ≠ manifest"
    files, code, aux = man.get("files"), pl.get("code"), pl.get("aux_code")
    if not (isinstance(code, dict) and isinstance(aux, dict)):
        return "lock.json 코드 칸 형식"
    # 파일 목록은 그 잠금 자신의 목록(정정이 목록을 바꿀 수 있음 · 반박 검토 r3 F2)
    if not isinstance(files, dict) or set(files) != set(code) | set(aux):
        return "manifest.files 목록"
    if {k: files[k] for k in code} != code:
        return "manifest ↔ lock.code"
    if {k: files[k] for k in aux} != aux:
        return "manifest ↔ lock.aux_code"
    for rel in sorted(files):
        got = store.sha256_bytes(EP.read_inside(root, base / "files" / rel))
        if got != files[rel]:
            return f"보관 {rel}"
    return None


def _prior(root: Path, p: str, anchors: dict) -> Optional[dict[str, Any]]:
    """앞 잠금 p — 결과를 보았으면 믿을 수 있는 그 잠금 기록 · 보지 않았으면 None · 못 믿으면 멈춤.

    기록 밖 고정값에 있으면 lock.json · run.json 바이트가 그 해시와 같아야 한다('결과를 봄' 판정도 그 뒤에).
    결과를 보았으면 기록 사슬(`_chain`)이 맞아야 그 잠금의 설정 · 코드로 판단한다(검증자 r3 F4).
    """
    try:
        raw, pl = read_lock(root, p)
        pin = anchors.get(p)
        if pin is not None:
            run_f = root / "locks" / p / "run" / "run.json"
            if store.sha256_bytes(raw) != pin.get("lock_sha256") or not (
                os.path.lexists(run_f)
                and store.sha256_bytes(EP.read_inside(root, run_f))
                == pin.get("run_sha256")
            ):
                raise CheckRequired(
                    f"앞 잠금({p}) 기록이 기록 밖 고정값과 다름 — 다시 잠금 판단 불가 · 기록 확인"
                )
        if not _seen(root, p):
            return None
        bad = _chain(root, p, raw, pl)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise CheckRequired(
            f"앞 잠금({p}) 기록을 읽을 수 없음({type(e).__name__}) — 다시 잠금 판단 불가 · 기록 확인"
        ) from None
    if bad is not None:
        raise CheckRequired(
            f"결과를 본 앞 잠금({p}) 기록 사슬이 어긋남({bad}) — 다시 잠금 판단 불가 · 기록 확인"
        )
    return pl


def _relock_guard(
    root: Path, prev: list[str], rec: dict[str, Any], anchors: dict
) -> None:
    """앞 잠금 중 결과를 보았을 수 있는 실행이 있으면 = 계산 코드 결함 정정만(설정 · 봉인 · 환경 · 분모 같음).

    정정 = 잠금 대상 계산 코드(`code` · CODE_FILES)가 그 잠금과 다름. 검산 · 대조 · 명령 파일(`aux_code`)만
    바뀐 것은 정정이 아니다 — 실행 직후 `verify.ANCHORS` 등록도 보관 파일을 바꾸므로(검증자 r1 F1).
    앞 잠금의 설정 · 코드는 그 기록 사슬이 맞을 때만 쓴다(`_prior` · 검증자 r3 F4).
    """
    for p in prev:
        pl = _prior(root, p, anchors)
        if pl is None:
            continue
        if any(pl[k] != rec[k] for k in FIXED):
            raise CheckRequired(
                f"결과를 본 잠금({p}) 뒤에는 설정 · 봉인 · 환경 · 분모를 바꿀 수 없음 — 코드 결함 정정만"
            )
        if pl["code"] == rec["code"]:
            raise CheckRequired(
                f"계산 코드가 앞 잠금({p})과 같음 — 정정 잠금은 계산 코드 결함 정정만"
                "(검산 · 대조 · 명령 파일만 바뀐 것은 정정 아님)"
            )


def lock(
    cfg: Config,
    now: datetime,
    reason: Optional[str] = None,
    anchors: Optional[dict] = None,
) -> dict[str, Any]:
    _aware(now)
    _bound(cfg)
    anchors = _anchors() if anchors is None else anchors
    with run_lock(cfg.root) as root:
        prev = lock_ids(root)
        _present(root, prev, anchors)
        if prev and not _reason_ok(reason):
            raise CheckRequired(
                "앞 잠금이 있음 — 다시 잠그려면 사유(--reason · 빈칸 · 공백만은 사유 아님)"
            )
        if reason is not None and not prev:
            raise CheckRequired("앞 잠금이 없는데 사유를 적음")
        if cfg.expected is None:
            raise CheckRequired(
                "분모 기대값이 비어 있음 — count 실측을 protocol.EXPECTED 에 적은 뒤"
            )
        if cfg.decided is not None and norm(decided_view(cfg.expected)) != norm(
            cfg.decided
        ):
            raise CheckRequired(
                f"분모 기대값이 판정서 §3 값과 다름({decided_view(cfg.expected)} ≠ {cfg.decided})"
            )
        _, _, _, cnt, seal = load(cfg)
        if cnt != norm(cfg.expected):
            raise CheckRequired(
                "분모가 기대값과 다름 — 결과를 보기 전 고정한 값과 맞춰야 잠금"
            )
        lid = new_id(now)
        if prev and lid <= prev[-1]:
            raise CheckRequired("새 잠금 id 가 마지막 순서가 아님(시계 확인)")
        rec = norm(
            {
                "schema": SCHEMA["lock"],
                "id": lid,
                "created_at": now.isoformat(),
                "reason": reason,
                "previous_lock": prev[-1] if prev else None,
                "recipe": recipe(cfg),
                "seal": seal,
                "code": code_hashes(cfg.repo),
                "aux_code": aux_hashes(cfg.repo),
                "env": EP.env(),
                "counts": cnt,
            }
        )
        _relock_guard(root, prev, rec, anchors)
        tmp = (
            root / "locks" / f".{lid}.tmp"
        )  # 점 이름 = 잠금 목록에 안 잡힘 · 다 쓴 뒤 한 번에 이름 바꿈
        _write(root, tmp / "lock.json", rec)
        d = root / "locks" / lid
        if os.path.lexists(d):
            raise CheckRequired(f"같은 이름의 잠금 폴더가 이미 있음: {lid}")
        os.rename(tmp, d)
        inside(root, d)
        return rec


def archive(
    root: Path, repo: Path, lid: str, rid: str, now: datetime
) -> tuple[str, dict[str, str]]:
    """실행 당시 코드 보관(잠금 대상 + 보관 파일) · 반환 = manifest 해시 · 보관한 파일별 해시."""
    base = root / "code_archive" / lid
    files: dict[str, str] = {}
    for rel in sorted(set(CODE_FILES) | set(ARCHIVE_EXTRA)):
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
    return write_once(root, base / "manifest.json", dumps(manifest)), files


def _failed(
    root: Path,
    d: Path,
    rid: str,
    lid: str,
    now: datetime,
    e: BaseException,
    written: bool,
) -> None:
    """실패 기록 · written = 결과 쓰기를 시작한 뒤 실패(= 결과를 보았을 수 있음)."""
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
                "results_written": written,
            },
        )


def _check_lock(cfg: Config, lk: dict[str, Any]) -> None:
    if lk["code"] != norm(code_hashes(cfg.repo)):
        raise CheckRequired("코드가 잠금과 다름")
    if lk["aux_code"] != norm(aux_hashes(cfg.repo)):
        raise CheckRequired("보관 파일(검산 · 명령)이 잠금과 다름")
    if lk["env"] != norm(EP.env()):
        raise CheckRequired("환경이 잠금과 다름")
    if lk["recipe"] != norm(recipe(cfg)):
        raise CheckRequired("설정이 잠금과 다름")
    if cfg.expected is not None and norm(cfg.expected) != lk["counts"]:
        raise CheckRequired("코드에 고정한 분모 기대값이 잠금 분모와 다름")


def monthly_label(cnt: dict[str, Any]) -> str:
    why = cnt["paths"]["monthly"]["why"]
    n = cnt["paths"]["monthly"]["switches"]
    if set(why) <= {"SWITCH", "SAME_HELD"}:
        return f"월간 우위 교체 · 이 표본에서 후보가 현재 보유와 다른 {n}주 모두 교체"
    other = sum(v for k, v in why.items() if k not in ("SWITCH", "SAME_HELD"))
    return f"월간 우위 교체 · 후보가 현재 보유와 다른 {n + other}주 중 {n}주 교체"


def report_doc(
    lk: dict, lid: str, rid: str, now: datetime, got: dict
) -> dict[str, Any]:
    return {
        "schema": SCHEMA["report"],
        "lock": lid,
        "run": rid,
        "created_at": now.isoformat(),
        "note": PRICE_NOTE,
        "zero_name": ZERO_NAME,
        "availability": AVAILABILITY,
        "scope": SCOPE,
        "r2_note": R2_NOTE,
        "path_names": PATH_NAMES,
        "reasons": REASONS,
        "monthly_label": monthly_label(lk["counts"]),
        "counts": lk["counts"],
        "summary": got["summary"],
        "judgment": got["judgment"],
        "cases": got["cases"],
    }


def run(cfg: Config, now: datetime) -> dict[str, Any]:
    _aware(now)
    _bound(cfg)
    with run_lock(cfg.root) as root:
        prev = lock_ids(root)
        if not prev:
            raise CheckRequired("잠금이 없음")
        lid = prev[-1]
        lock_raw, lk = read_lock(root, lid)
        if run_state(root, lid) != "NONE":
            raise CheckRequired(
                "이 잠금으로 이미 실행함 — 다시 실행은 사유를 적은 새 잠금으로만"
            )
        _after_lock(now, lk)
        _check_lock(cfg, lk)
        data, weeks, wk, cnt, seal = load(cfg)
        if seal != lk["seal"]:
            raise CheckRequired("봉인 판이 잠금과 다름")
        if cnt != lk["counts"]:
            raise CheckRequired("분모가 잠금과 다름")
        rid = new_id(now)
        d = root / "locks" / lid / "run"
        inside(root, d, make=True)
        write_once(
            root,
            d / "started.json",
            dumps({"id": rid, "lock": lid, "at": now.isoformat()}),
        )
        written = False
        try:
            arch, kept = archive(root, cfg.repo, lid, rid, now)
            if {k: kept[k] for k in CODE_FILES} != lk["code"] or {
                k: kept[k] for k in ARCHIVE_EXTRA
            } != lk["aux_code"]:
                raise CheckRequired(
                    "보관한 코드가 잠금 해시와 다름 — 실행 중 파일이 바뀜(결과 쓰기 전 멈춤)"
                )  # 반박 검토 A2 · 검산의 lock.code ↔ 보관 대조와 같은 기준
            got = SM.compute(data, weeks, wk, lk["counts"], cfg)
            report = report_doc(lk, lid, rid, now, got)
            files = {
                "weeks.json": dumps(
                    {
                        "schema": SCHEMA["weeks"],
                        "lock": lid,
                        "run": rid,
                        "weeks": weeks,
                        "walk": wk,
                        "accounts": got["accounts"],
                    }
                ),
                "report.json": dumps(report),
            }
            if EP.read_inside(root, root / "locks" / lid / "lock.json") != lock_raw:
                raise CheckRequired("잠금 파일이 실행 중 바뀜")
            written = True  # 여기부터 실패 = 결과를 보았을 수 있는 실행
            staged = {n: EP.stage_once(root, d / n, b) for n, b in files.items()}
            for n, tmp in staged.items():
                EP.link_name(root, tmp, d / n)
            for tmp in staged.values():
                EP.discard(root, tmp)
            run_rec = {
                "schema": SCHEMA["run"],
                "id": rid,
                "lock": lid,
                "status": "OK",
                "created_at": now.isoformat(),
                "files": {n: store.sha256_bytes(b) for n, b in files.items()},
                "lock_sha256": store.sha256_bytes(lock_raw),
                "archive_sha256": arch,
            }
            _write(root, d / "run.json", run_rec)
        except BaseException as e:  # Ctrl-C · 쓰기 실패 포함
            _failed(root, d, rid, lid, now, e, written)
            raise
        return {"run": run_rec, "report": norm(report)}
