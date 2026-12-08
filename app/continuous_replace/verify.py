"""독립 검산 — 다시 셈(verify_calc) 결과로 공식 기록의 모든 칸을 대조.

```text
대조     기록 밖 고정값(ANCHORS · 공식 lock.json · run.json sha256) · lock.json 칸 전부(설정 · 봉인 · 분모 · 환경 ·
         코드 · 보관 파일 · 판정서 §3 일곱 값) · run.json · started.json · 실행 폴더 파일 목록 · 당시 코드 보관
         · weeks.json(주 목록 · 매일 보유 · 계좌) · report.json(분모 · 지표 · 판정 · 사례 · 표시 문구)의 최상위 칸
         목록과 모든 값(참거짓 · 정수 · 소수 구별 · 목록 순서 그대로 · replace_confirm.verify.compare)
시각     잠금 작성 시각 = 잠금 id 앞자리 · 앞 잠금 = 잠금 목록의 바로 앞 · 사유 = 앞 잠금이 있을 때만 글자
         · 시작 시각 = 실행 id 앞자리 = run.json · 보관 manifest · report.json 작성 시각 · 잠금 시각 ≤ 시작 시각
         (칸이 있는지만 보던 곳 전부 · 검증자 r1 F2) · 시각 글자 = 쓰는 쪽 isoformat 꼴 그대로만(반박 검토 B2)
재잠금   마지막 잠금 앞의 잠금마다 결과를 보았는지 따로 판정 → 보았으면 설정 · 봉인 · 환경 · 분모가 같고
         계산 코드가 달라야 함(쓰는 쪽 재잠금 검사를 기록에서 다시 확인 · 반박 검토 B1)
         · 앞 잠금은 기록 밖 고정값(있으면) → 기록 사슬(시작 표지 · OK 실행 기록의 잠금 · 보관 해시 · 보관
           manifest · 보관 파일 바이트)이 맞을 때만 그 설정 · 코드로 판단(쓰는 쪽 flow._prior 와 같은 계약 · r3 F4)
         · 기록 밖 고정값의 잠금 · 당시 코드 보관 폴더가 모두 잠금 목록에 있음 · 앞 잠금 lock.json 형식 · id
목록      실행 폴더 · 보관 폴더에는 정해진 파일 + 그 파일과 같은 파일(하드 링크)인 프로그램 임시 이름만
         (정리 실패로 남는 짝 · entry_timing.protocol.discard · 반박 검토 A1)
기록      verify/<id>.json(MATCH · MISMATCH)
```
"""

from __future__ import annotations

import json
import os
import re
import stat
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from app.continuous_replace import flow as FL
from app.continuous_replace import protocol as P
from app.continuous_replace import verify_calc as VC
from app.entry_timing import protocol as EP
from app.ml_evidence import store
from app.replace_confirm.verify import _keys, _listing, compare

LOCK_KEYS = {
    "schema", "id", "created_at", "reason", "previous_lock", "recipe", "seal",
    "code", "aux_code", "env", "counts",
}  # fmt: skip
RUN_KEYS = {
    "schema", "id", "lock", "status", "created_at", "files", "lock_sha256", "archive_sha256",
}  # fmt: skip
REPORT_KEYS = {
    "schema", "lock", "run", "created_at", "note", "zero_name", "availability", "scope",
    "r2_note", "path_names", "reasons", "monthly_label", "counts", "summary", "judgment", "cases",
}  # fmt: skip
WEEKS_KEYS = {"schema", "lock", "run", "weeks", "walk", "accounts"}
RUN_FILES = {"started.json", "weeks.json", "report.json", "run.json"}
FIXED = (
    "recipe",
    "seal",
    "env",
    "counts",
)  # 결과를 본 뒤 다시 잠금에서 바꿀 수 없는 칸(이 파일 고정값)
TWIN = re.compile(r"\.(?P<base>.+)\.[0-9a-f]{32}\.tmp")  # 프로그램 임시 이름 꼴
QUIET = {"started.json", "run.json"}  # 결과 없는 실행 폴더에 남을 수 있는 이름
QUIET_TMP = re.compile(r"\.(started|run)\.json\.[0-9a-f]{32}\.tmp")
# 판정서 §3 일곱 값(이 파일의 고정값 · protocol.DECIDED 와 따로)
DECIDED7 = {
    "weeks": 294,
    "eval_days": 1381,
    "monthly_switches": 193,
    "recent_switches": 179,
    "recent_not_adv": 19,
    "blocked": 0,
    "gaps": 0,
}
# 기록 밖 고정값 — 공식 잠금마다 실행 직후 한 줄(잠금 id → lock.json · run.json sha256). 없으면 일치를 낼 수 없다.
ANCHORS: dict[str, dict[str, str]] = {
    "20261208T021518Z_837f99e9": {
        "lock_sha256": "05052bb681dfc229a0d3794137a9a74608e77723267a5a437aebcc6ae27a772f",
        "run_sha256": "66f097d26f5491c74674b8b5f28b5e1aba254b863e4ad4ea5c4899b7c87269cd",
    },
}


def _seven(cnt: Any) -> dict[str, Any]:
    ps = cnt["paths"]
    return {
        "weeks": cnt["weeks"],
        "eval_days": cnt["eval_days"],
        "monthly_switches": ps["monthly"]["switches"],
        "recent_switches": ps["recent"]["switches"],
        "recent_not_adv": ps["recent"]["why"].get("R_NOT_ADV", 0),
        "blocked": sum(ps[k]["blocked"] for k in VC.PATHS),
        "gaps": sum(ps[k]["gaps"] for k in VC.PATHS),
    }


def _when(x: Any) -> Optional[datetime]:
    """ISO 시각 글자(시간대 있음)만 시각으로 · 그 밖 = None."""
    if not isinstance(x, str):
        return None
    try:
        t = datetime.fromisoformat(x)
    except ValueError:
        return None
    return t if t.tzinfo is not None and t.isoformat() == x else None


def _stamp(t: datetime) -> str:
    """기록 id 앞자리(entry_timing.protocol.new_id 꼴 · UTC 초)."""
    return f"{t.astimezone(timezone.utc):%Y%m%dT%H%M%SZ}"


def _times(
    ids: list[str], lid: str, rid: Any, docs: dict[str, Any], bad: list[str]
) -> int:
    """칸이 있는지만 보던 시각 · 순서 칸 대조(검증자 r1 F2) · docs = lock · run · started · manifest · report."""
    lk, st = docs["lock"], docs["started"]
    n = 0
    t_lock = _when(lk.get("created_at"))
    n += 1
    if t_lock is None or _stamp(t_lock) != lid[:16]:
        bad.append(
            f"lock.created_at 이 잠금 id 시각과 다름: {lk.get('created_at')!r} · {lid}"
        )
    pos = ids.index(lid)
    want_prev = ids[pos - 1] if pos else None
    n += compare(want_prev, lk.get("previous_lock"), "lock.previous_lock", bad)
    n += 1
    reason = lk.get("reason")
    if want_prev is None and reason is not None:
        bad.append(f"lock.reason: 첫 잠금인데 사유가 있음 {reason!r}")
    if want_prev is not None and not (isinstance(reason, str) and reason.strip()):
        bad.append(f"lock.reason: 다시 잠금인데 사유가 없음 {reason!r}")
    at = st.get("at")
    t_run = _when(at)
    n += 1
    if t_run is None or not (
        isinstance(rid, str) and EP.RUN_ID.fullmatch(rid) and _stamp(t_run) == rid[:16]
    ):
        bad.append(f"started.at 이 실행 id 시각과 다름: {at!r} · {rid!r}")
    for name in ("run", "manifest", "report"):
        n += compare(
            at, docs[name].get("created_at"), f"{name}.created_at = 시작 시각", bad
        )
    n += 1
    if t_lock is not None and t_run is not None and not t_lock <= t_run:
        bad.append(f"시작 시각이 잠금 시각보다 앞: {at!r} < {lk.get('created_at')!r}")
    return n


def _strays(d: Path, names: set[str], want: set[str]) -> set[str]:
    """정해진 이름 밖 항목 중 '정해진 파일과 같은 파일(하드 링크)인 프로그램 임시 이름'을 뺀 나머지."""
    out = set()
    for nm in sorted(names - want):
        rel = Path(nm)
        m = TWIN.fullmatch(rel.name)
        base = (rel.parent / m["base"]).as_posix() if m else None
        if base in want and base in names:
            a, b = os.lstat(d / nm), os.lstat(d / base)
            if (
                stat.S_ISREG(a.st_mode)
                and stat.S_ISREG(b.st_mode)
                and (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino)
            ):
                continue
        out.add(nm)
    return out


def _seen(root: Path, lid: str) -> bool:
    """결과를 보았을 수 있는 실행(쓰는 쪽 flow._seen 과 같은 계약 · 따로 판정 · Finder 파일 뺌).

    실행 폴더 없음 = 아님 · 시작 표지 · 실행 기록 · 그 임시 이름 밖 항목이 하나라도 = 봄 · 실행 기록 없음 = 아님
    · 실행 기록이 'FAILED · 결과 쓰기 전(results_written = false)'이 아니면 = 봄.
    """
    d = root / "locks" / lid / "run"
    if not os.path.lexists(d):
        return False
    names = {
        q.name
        for q in EP.inside(root, d).iterdir()
        if q.name != ".DS_Store" and not q.name.startswith("._")
    }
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


def _chain(root: Path, p: str, raw: bytes, pl: Any) -> list[str]:
    """결과를 본 앞 잠금 p 의 기록 사슬에서 어긋난 고리(쓰는 쪽 flow._chain 과 같은 계약 · 따로 구현)."""
    d = root / "locks" / p / "run"
    base = root / "code_archive" / p
    st = json.loads(EP.read_inside(root, d / "started.json").decode("utf-8"))
    if not os.path.lexists(base / "manifest.json"):
        return ["보관 manifest 없음"]
    man_raw = EP.read_inside(root, base / "manifest.json")
    man = json.loads(man_raw.decode("utf-8"))
    if not (isinstance(st, dict) and isinstance(man, dict) and isinstance(pl, dict)):
        return ["시작 표지 · manifest · lock.json 형식"]
    out = []
    if st.get("lock") != p:
        out.append("started.lock")
    if man.get("lock") != p:
        out.append("manifest.lock")
    if man.get("run") != st.get("id"):
        out.append("manifest.run ≠ started.id")
    if os.path.lexists(d / "run.json"):
        rec = json.loads(EP.read_inside(root, d / "run.json").decode("utf-8"))
        if not isinstance(rec, dict):
            return out + ["run.json 형식"]
        if rec.get("lock") != p:
            out.append("run.lock")
        if rec.get("id") != st.get("id"):
            out.append("run.id ≠ started.id")
        if rec.get("status") == "OK":
            if rec.get("lock_sha256") != store.sha256_bytes(raw):
                out.append("run.lock_sha256 ≠ lock.json")
            if rec.get("archive_sha256") != store.sha256_bytes(man_raw):
                out.append("run.archive_sha256 ≠ manifest")
    files, code, aux = man.get("files"), pl.get("code"), pl.get("aux_code")
    if not (isinstance(code, dict) and isinstance(aux, dict)):
        return out + ["lock.json 코드 칸 형식"]
    # 파일 목록은 그 잠금 자신의 목록(정정이 목록을 바꿀 수 있음 · 반박 검토 r3 F2)
    want = set(code) | set(aux)
    if not isinstance(files, dict) or set(files) != want:
        return out + ["manifest.files 목록"]
    if {k: files[k] for k in code} != code:
        out.append("manifest ↔ lock.code")
    if {k: files[k] for k in aux} != aux:
        out.append("manifest ↔ lock.aux_code")
    for rel in sorted(want):
        if store.sha256_bytes(EP.read_inside(root, base / "files" / rel)) != files[rel]:
            out.append(f"보관 {rel}")
    return out


def _guard(
    root: Path, ids: list[str], lid: str, lk: Any, bad: list[str], anchors: dict
) -> int:
    """재잠금 검사를 기록에서 다시 — 결과를 본 앞 잠금마다 고정 칸이 같고 계산 코드가 다른지(반박 검토 B1).

    앞 잠금은 기록 밖 고정값(있으면 lock.json · run.json 바이트) · 기록 사슬이 맞을 때만 믿는다(r3 F4).
    """
    n = 2
    gone = set(anchors) - set(ids)  # 숨긴 앞 잠금(반박 검토 r3 F1)
    if gone:
        bad.append(f"기록 밖 고정값의 잠금이 잠금 목록에 없음: {sorted(gone)[:5]}")
    arch = root / "code_archive"
    kept = {
        q.name
        for q in EP.inside(root, arch).iterdir()
        if q.name != ".DS_Store" and not q.name.startswith("._")
    }
    if kept - set(ids):
        bad.append(
            f"당시 코드 보관 폴더가 잠금 목록에 없음: {sorted(kept - set(ids))[:5]}"
        )
    for p in ids[: ids.index(lid)]:
        raw = EP.read_inside(root, root / "locks" / p / "lock.json")
        n += 1
        pl = json.loads(raw.decode("utf-8"))
        if not (
            isinstance(pl, dict)
            and pl.get("schema") == P.SCHEMA["lock"]
            and pl.get("id") == p
        ):
            bad.append(f"앞 잠금({p}) lock.json 형식 · id 가 다름")
            continue
        pin = anchors.get(p)
        if pin is not None:
            run_f = root / "locks" / p / "run" / "run.json"
            n += 2
            if store.sha256_bytes(raw) != pin.get("lock_sha256"):
                bad.append(f"앞 잠금({p}) lock.json 이 기록 밖 고정값과 다름")
            if not os.path.lexists(run_f) or store.sha256_bytes(
                EP.read_inside(root, run_f)
            ) != pin.get("run_sha256"):
                bad.append(f"앞 잠금({p}) run.json 이 기록 밖 고정값과 다름")
        n += 1
        if not _seen(root, p):
            continue
        n += 1
        broken = _chain(root, p, raw, pl)
        if broken:
            bad.append(f"결과를 본 앞 잠금({p}) 기록 사슬이 어긋남: {broken[:5]}")
            continue
        for k in FIXED:
            n += compare(
                pl.get(k), lk.get(k), f"다시 잠금 {k} ≠ 결과를 본 잠금 {p}", bad
            )
        n += 1
        if pl.get("code") == lk.get("code"):
            bad.append(
                f"다시 잠금 계산 코드가 결과를 본 잠금({p})과 같음 — 계산 코드 정정 아님"
            )
    return n


def _records(
    root: Any,
    lid: str,
    cfg: P.Config,
    rc: dict,
    anchors: dict,
    bad: list[str],
    ids: list[str],
) -> int:
    d = root / "locks" / lid / "run"
    raw = {n: EP.read_inside(root, d / n) for n in sorted(RUN_FILES)}
    lock_raw = EP.read_inside(root, root / "locks" / lid / "lock.json")
    man_raw = EP.read_inside(root, root / "code_archive" / lid / "manifest.json")
    sha = {n: store.sha256_bytes(b) for n, b in raw.items()}
    pin = anchors.get(lid)
    if not (isinstance(pin, dict) and set(pin) == {"lock_sha256", "run_sha256"}):
        bad.append(
            "기록 밖 고정값(verify.ANCHORS)에 이 잠금이 없음 — 잠금 · 실행 기록을 증명할 근거 없음"
        )
    else:
        if store.sha256_bytes(lock_raw) != pin["lock_sha256"]:
            bad.append("lock.json 이 기록 밖 고정값과 다름")
        if sha["run.json"] != pin["run_sha256"]:
            bad.append("run.json 이 기록 밖 고정값과 다름")
    doc = {n: json.loads(b.decode("utf-8")) for n, b in raw.items()}
    lk, run = json.loads(lock_raw.decode("utf-8")), doc["run.json"]
    man = json.loads(man_raw.decode("utf-8"))
    n = 0
    names = _listing(d)
    if not RUN_FILES <= names or _strays(d, names, RUN_FILES):
        bad.append(f"실행 폴더 파일 목록이 다름: {sorted(names)}")
    if _keys(lk, LOCK_KEYS, "lock.json", bad):
        fixed = {
            "schema": P.SCHEMA["lock"],
            "id": lid,
            "recipe": FL.norm(P.recipe(cfg)),
        }
        fixed.update(seal=rc["seal"], counts=rc["counts"], env=FL.norm(EP.env()))
        for key, want in fixed.items():
            n += compare(want, lk[key], f"lock.{key}", bad)
        if (
            cfg.decided is not None
        ):  # 공식 설정 = 판정서 §3 값(이 파일 고정값)과 설정 · 잠금 분모 모두 대조
            n += compare(DECIDED7, FL.norm(cfg.decided), "설정 판정서 §3", bad)
            n += compare(DECIDED7, _seven(lk["counts"]), "lock.counts 판정서 §3", bad)
        if cfg.expected is not None:
            n += compare(FL.norm(cfg.expected), lk["counts"], "expected", bad)
    if _keys(run, RUN_KEYS, "run.json", bad):
        files = {"weeks.json": sha["weeks.json"], "report.json": sha["report.json"]}
        fixed = {"schema": P.SCHEMA["run"], "lock": lid, "status": "OK", "files": files}
        fixed.update(
            lock_sha256=store.sha256_bytes(lock_raw),
            archive_sha256=store.sha256_bytes(man_raw),
        )
        for key, want in fixed.items():
            n += compare(want, run[key], f"run.{key}", bad)
    rid = run.get("id") if isinstance(run, dict) else None
    st = doc["started.json"]
    if _keys(st, {"id", "lock", "at"}, "started.json", bad):
        n += compare(rid, st["id"], "started.id", bad)
        n += compare(lid, st["lock"], "started.lock", bad)
    n += _archive(root, lid, rid, lk, man, bad)
    if _keys(doc["weeks.json"], WEEKS_KEYS, "weeks.json", bad):
        wk = doc["weeks.json"]
        fixed = {"schema": P.SCHEMA["weeks"], "lock": lid, "run": rid}
        fixed.update(weeks=rc["weeks"], walk=rc["walk"], accounts=rc["accounts"])
        for key, want in fixed.items():
            n += compare(want, wk[key], f"weeks.{key}", bad)
    if _keys(doc["report.json"], REPORT_KEYS, "report.json", bad):
        rp = doc["report.json"]
        fixed = {
            "schema": P.SCHEMA["report"],
            "lock": lid,
            "run": rid,
            "note": P.PRICE_NOTE,
        }
        fixed.update(zero_name=P.ZERO_NAME, availability=P.AVAILABILITY, scope=P.SCOPE)
        fixed.update(r2_note=P.R2_NOTE, path_names=P.PATH_NAMES, reasons=P.REASONS)
        for key in ("monthly_label", "counts", "summary", "judgment", "cases"):
            fixed[key] = rc[key]
        for key, want in fixed.items():
            n += compare(FL.norm(want), rp[key], f"report.{key}", bad)
    docs = {"lock": lk, "run": run, "started": st, "manifest": man}
    docs["report"] = doc["report.json"]
    n += _times(ids, lid, rid, docs, bad)
    n += _guard(root, ids, lid, lk, bad, anchors)
    return n


def _archive(root: Any, lid: str, rid: Any, lk: Any, man: Any, bad: list[str]) -> int:
    """당시 코드 보관 — manifest 칸 · 파일 목록 · 파일 바이트 해시 · 잠금 코드 · 보관 파일 해시."""
    want_files = set(P.CODE_FILES) | set(P.ARCHIVE_EXTRA)
    if not _keys(
        man, {"schema", "lock", "run", "created_at", "files"}, "manifest.json", bad
    ):
        return 1
    n = compare(P.SCHEMA["archive"], man["schema"], "manifest.schema", bad)
    n += compare(lid, man["lock"], "manifest.lock", bad)
    n += compare(rid, man["run"], "manifest.run", bad)
    files = man["files"] if isinstance(man["files"], dict) else {}
    if set(files) != want_files:
        bad.append("당시 코드 보관 목록이 잠금 대상 + 보관 파일과 다름")
        return n + 1
    base = root / "code_archive" / lid / "files"
    stored = {
        p.relative_to(base).as_posix()
        for p in base.rglob("*")
        if p.is_file() and p.name != ".DS_Store" and not p.name.startswith("._")
    }
    odd = (want_files - stored) | _strays(base, stored, want_files)
    if odd:
        bad.append(f"보관 폴더 파일이 manifest 와 다름: {sorted(odd)[:5]}")
    for rel in sorted(want_files & stored):
        got = store.sha256_bytes(EP.read_inside(root, base / rel))
        n += compare(files[rel], got, f"보관 {rel}", bad)
    if isinstance(lk, dict):
        n += compare(
            {k: files[k] for k in P.CODE_FILES}, lk.get("code"), "lock.code ↔ 보관", bad
        )
        n += compare(
            {k: files[k] for k in P.ARCHIVE_EXTRA},
            lk.get("aux_code"),
            "lock.aux_code ↔ 보관",
            bad,
        )
    return n


def verify(
    cfg: P.Config, now: datetime, anchors: Optional[dict] = None
) -> dict[str, Any]:
    with FL.run_lock(cfg.root) as root:
        ids = FL.lock_ids(root)
        if not ids:
            raise P.CheckRequired("잠금이 없음")
        lid = ids[-1]
        if FL.run_state(root, lid) != "OK":
            raise P.CheckRequired(
                f"마지막 잠금의 실행 상태가 OK 아님: {FL.run_state(root, lid)}"
            )
        rc = FL.norm(VC.recompute(cfg))
        bad: list[str] = []
        try:
            n = _records(
                root, lid, cfg, rc, ANCHORS if anchors is None else anchors, bad, ids
            )
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            bad.append(f"기록 읽기 · 대조 중 오류: {type(e).__name__}: {e}"[:300])
            n = 0
        run = EP.read_json_inside(root, root / "locks" / lid / "run" / "run.json")
        vid = EP.new_id(now)
        rec = {
            "schema": P.SCHEMA["verify"],
            "id": vid,
            "created_at": now.isoformat(),
            "lock": lid,
            "run": run.get("id") if isinstance(run, dict) else None,
            "status": "MATCH" if not bad else "MISMATCH",
            "checked": n,
            "mismatches": bad[:200],
            "judgment": rc["judgment"],
        }
        FL._write(root, root / "verify" / f"{vid}.json", rec)
        return rec
