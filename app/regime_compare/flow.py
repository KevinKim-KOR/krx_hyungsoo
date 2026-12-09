"""기록 흐름 — 분모 → 잠금(입력 사본) → 실행(잠금마다 한 번)(PLAN V1 §8 · 판정 §3 · POC7-11 flow 의 꼴).

```text
공통    설정 저장소 = 실행 코드 저장소(`_bound`) · 시간대 있는 시각
count   코스피 원본 · 봉인 · 맥 시세 DB 행 · 근거 파일 → 분모(성과 미계산) → counts/<id>.json
lock    판정 값 = PLAN 판정 값 · 분모 = 기대값(결과 전 고정) · 앞 잠금이 있으면 사유 · 결과를 본 뒤면 계산 코드 결함 정정만
        · 시각 ≥ 앞 잠금 · 앞 실행 시작 · 앞 잠금은 기록 밖 고정값 · 기록 사슬이 맞을 때만 믿음
        → locks/<id>/ kospi_used.json · market_rows.json · evidence_root/ · lock.json
          (임시 폴더에 다 쓴 뒤 이름 바꿈)
run     마지막 잠금 · 실행 폴더 없음 · 실행 시각 ≥ 잠금 시각
        · 판정 값 · 코드 · 환경 · 설정 · 봉인 · 잠긴 입력 사본 해시 · 분모가 잠금과 같을 때만
        → started.json(잠금 해시) → 당시 코드 보관 → rows.json · report.json · report.md → run.json(OK)
          · 오류 = run.json(FAILED · 보관 해시 · 결과 쓰기를 시작했는지)
모든 쓰기  연구 폴더 파일 잠금(.run.lock) 안 · 새 파일만 · 원자적
```
"""

from __future__ import annotations

import ast
import contextlib
import importlib.metadata
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

from app.candidate_compare.flow import run_lock
from app.drawdown_reentry import data as DD
from app.drawdown_reentry.data import Line
from app.entry_timing.protocol import REPO, dumps, inside, new_id, write_once
from app.ml_evidence import store
from app.regime_compare import inputs as IN
from app.regime_compare import records as RR
from app.regime_compare import report as RP
from app.regime_compare import sapal as SP
from app.regime_compare import study as ST
from app.regime_compare.protocol import (
    ADOPTION,
    ARCHIVE_EXTRA,
    CODE_FILES,
    EV_DIR,
    INPUT_FILE,
    MARKET_FILE,
    PRICE_NOTE,
    READ_NOTE,
    SCHEMA,
    CheckRequired,
    Config,
    check_decided,
    recipe,
)


def code_hashes(repo: Path) -> dict[str, str]:
    return {rel: store.sha256_file(Path(repo) / rel) for rel in CODE_FILES}


def aux_hashes(repo: Path) -> dict[str, str]:
    return {rel: store.sha256_file(Path(repo) / rel) for rel in ARCHIVE_EXTRA}


def env() -> dict[str, Any]:
    out: dict[str, Any] = {"python": sys.version.split()[0]}
    try:
        out["numpy"] = importlib.metadata.version("numpy")
    except importlib.metadata.PackageNotFoundError:
        out["numpy"] = None
    return out


def norm(obj: Any) -> Any:
    return json.loads(dumps(obj))


def _write(root: Path, path: Path, obj: Any) -> str:
    inside(root, path.parent, make=True)
    return write_once(root, path, dumps(obj))


def _aware(now: datetime) -> None:
    """시간대 없는 시각이면 기록 id(UTC) 와 작성 시각 글자가 어긋남."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise CheckRequired("시각에 시간대가 없음 — 기록 id 와 작성 시각이 어긋남")


CODE_REPO = REPO  # 실제로 불러온 코드의 저장소 — 해시 · 보관은 이 위치의 파일만(POC7-18 · 19 와 같은 계약)


def _bound(cfg: Config) -> None:
    """설정 저장소 = 실행 코드 저장소 · 다르면 실행하지 않은 파일의 해시로 잠그고 보관하게 됨(검증자 r2 F3)."""
    if Path(cfg.repo).resolve() != Path(CODE_REPO).resolve():
        raise CheckRequired(
            f"설정 저장소({cfg.repo})가 실행 코드 저장소({CODE_REPO})와 다름 — 해시 · 보관이 실행 코드와 어긋남"
        )


def _not_before(now: datetime, at: Optional[str], what: str) -> None:
    """기록 순서 = 시각 순서(검증자 r1 F2) — 지금 시각이 앞 기록 시각보다 앞이면 멈춤."""
    if at is not None and now < datetime.fromisoformat(at):
        raise CheckRequired(f"{what} — 시계 확인")


def from_source(cfg: Config) -> dict[str, Any]:
    """원본 → 코스피 사본 내용 · 봉인 069500 · 공통 구간 · 맥 시세 DB 행 · 근거(count · lock)."""
    d = cfg.dd()
    doc = DD.input_doc(d, DD.read_source(d))
    etf = DD.load_etf(d)
    line = DD.make_line(etf, doc, d)
    market = IN.read_market(cfg)
    ev = {
        rel: (Path(cfg.ev_root) / rel).read_bytes() for rel in IN.ev_files(cfg.ev_root)
    }
    idx, cov, info = IN.load_evidence(cfg.ev_root)
    funnel = SP.funnel(market, idx, cov, info)
    return {
        "doc": doc,
        "etf": etf,
        "line": line,
        "market": market,
        "ev": ev,
        "funnel": funnel,
    }


def count(cfg: Config, now: datetime) -> dict[str, Any]:
    """분모 — 수익 · 낙폭 없이 판단일 · 상황 · 사유 · 제외 · 추세 행동 · 가린 재분류 · 사팔 깔때기."""
    check_decided()
    _aware(now)
    _bound(cfg)
    with run_lock(cfg.root) as root:
        src = from_source(cfg)
        rid = new_id(now)
        rec = {
            "schema": SCHEMA["count"],
            "id": rid,
            "created_at": now.isoformat(),
            "seal": src["etf"]["seal"],
            "counts": ST.counts(src["line"], src["market"], src["funnel"]),
            "code": code_hashes(cfg.repo),
        }
        _write(root, root / "counts" / f"{rid}.json", rec)
        return rec


def _anchors() -> dict[str, dict[str, str]]:
    """기록 밖 고정값(검산과 같은 `verify.ANCHORS`) — 불러오기 순환을 피해 쓸 때 읽는다."""
    from app.regime_compare import verify as VF

    return VF.ANCHORS


NOOP_FIELDS = ("body", "orelse", "finalbody")


def code_shape(raw: bytes, rel: str) -> str:
    """계산 코드 구문 지문 — 주석 · 빈 줄 · 줄 나눔 · 설명 글(홀로 선 글자열 문장)을 뺀 구문 나무의 sha256.

    정정 잠금 판단용(주석 · 설명 글만 바꾼 것은 계산 코드 정정 아님 · 검증자 r1 F1). .py 밖 파일 = 바이트 sha256.
    """
    if not rel.endswith(".py"):
        return RR.sha(raw)
    try:  # 바이트 그대로 = 인코딩 선언(PEP 263)까지 해석에 반영(반박 검토 r1-6)
        tree = ast.parse(raw, filename=rel)
    except (SyntaxError, UnicodeDecodeError, ValueError) as e:
        raise CheckRequired(f"코드를 해석할 수 없음: {rel}") from e
    for node in ast.walk(tree):
        for f in NOOP_FIELDS:
            body = getattr(node, f, None)
            if isinstance(body, list):
                setattr(node, f, [s for s in body if not _noop(s)])
    return RR.sha(ast.dump(tree, include_attributes=False).encode("utf-8"))


def _noop(s: Any) -> bool:
    return (
        isinstance(s, ast.Expr)
        and isinstance(s.value, ast.Constant)
        and isinstance(s.value.value, str)
    )


def code_shapes(read: Callable[[str], bytes], rels: Iterable[str]) -> dict[str, str]:
    """파일별 구문 지문 — 목록이 다르면(파일 더함 · 뺌) 지문 묶음도 다르다."""
    return {rel: code_shape(read(rel), rel) for rel in rels}


def _prior(fs: Any, p: str, anchors: dict, verified: set[str]) -> Optional[dict]:
    """앞 잠금 p — 결과를 보았으면 믿을 수 있는 그 잠금 기록 · 보지 않았으면 None · 못 믿으면 멈춤.

    기록 밖 고정값(`records.pin_gap`): 등록된 잠금은 바이트가 같아야 · 결과를 봤을 수 있으면 등록 · run.json 고정 필수
    (검산이 다시 계산으로 증명할 수 있어야 · 검증자 r3 F4). 그다음 기록 사슬(`records.chain`)이 맞아야 판단한다.
    """
    raw, pl = RR.read_lock(fs, p)
    why = RR.pin_gap(fs, p, raw, anchors.get(p), verified)
    if why:
        raise CheckRequired(
            f"앞 잠금({p}) {why} — 다시 잠금 판단 불가 · 고정값 등록 · 기록 확인"
        )
    if not RR.seen(fs, p, verified):
        return None
    bad = RR.chain(fs, p, raw, pl)
    if bad:
        raise CheckRequired(
            f"결과를 본 앞 잠금({p}) 기록 사슬이 어긋남({bad[0]}) — 다시 잠금 판단 불가 · 기록 확인"
        )
    return pl


def _relock_guard(
    fs: Any,
    prev: list[str],
    rec: dict[str, Any],
    shapes: dict[str, str],
    anchors: dict,
) -> None:
    """결과를 본 앞 잠금마다 = 계산 코드 결함 정정만(설정 · 봉인 · 환경 · 분모 · 입력 같음 · 계산 코드 구문 다름).

    정정 = 잠금 대상 계산 코드(CODE_FILES)의 구문 지문(주석 · 빈 줄 · 설명 글 제외)이 그 잠금의 당시 보관 코드와
    다름. 기록 · 글 · 명령 파일(aux_code)이나 주석 · 설명 글만 바뀐 것은 정정이 아니다(검증자 r1 F1).
    기록 밖 고정값 · 당시 코드 보관 · 검산 기록이 가리키는 잠금은 모두 잠금 목록에 있어야 한다(숨긴 앞 잠금).
    """
    arch = RR.ids(fs, "code_archive", dirs=True) if fs.kind("code_archive") else []
    verified = RR.verified_locks(fs)
    gone = sorted((set(arch) | set(anchors) | verified) - set(prev))
    if gone:
        raise CheckRequired(
            f"잠금 목록에 없는 앞 잠금 기록이 있음({gone[0]}) — 기록 밖 고정값 · 당시 코드 보관 · 검산 기록과 잠금 폴더 확인"
        )
    for p in prev:
        pl = _prior(fs, p, anchors, verified)
        if pl is None:
            continue
        if any(pl[k] != rec[k] for k in RR.FIXED):
            raise CheckRequired(
                f"결과를 본 잠금({p}) 뒤에는 설정 · 봉인 · 환경 · 분모 · 입력을 바꿀 수 없음 — 코드 결함 정정만"
            )
        old = code_shapes(
            lambda r, p=p: fs.read(f"code_archive/{p}/files/{r}"), pl["code"]
        )
        if old == shapes:
            raise CheckRequired(
                f"계산 코드가 결과를 본 잠금({p})과 구문상 같음 — 정정 잠금은 계산 코드 결함 정정만"
                "(주석 · 빈 줄 · 설명 글 · 기록 · 글 · 명령 파일만 바뀐 것은 정정 아님)"
            )


def _after_prev(fs: Any, prev: list[str], now: datetime) -> None:
    """새 잠금 시각 ≥ 앞 잠금 시각 · 앞 잠금의 실행 시작 시각(실행은 늘 마지막 잠금으로만)."""
    if not prev:
        return
    _, pl = RR.read_lock(fs, prev[-1])
    st = RR.started(fs, prev[-1])
    _not_before(now, pl["created_at"], "새 잠금 시각이 앞 잠금 작성 시각보다 앞")
    _not_before(now, st and st["at"], "새 잠금 시각이 앞 실행 시작 시각보다 앞")


def lock(cfg: Config, now: datetime, reason: Optional[str] = None) -> dict[str, Any]:
    """잠금 — 판정 값 = PLAN 판정 · 분모 = 기대값 · 입력 사본 복사 · 앞 잠금이 있으면 사유."""
    check_decided()
    _aware(now)
    _bound(cfg)
    with run_lock(cfg.root) as root:
        fs = RR.DiskFS(root)
        prev = RR.ids(fs, "locks", dirs=True) if fs.kind("locks") else []
        _after_prev(fs, prev, now)
        if prev and not reason:
            raise CheckRequired("앞 잠금이 있음 — 다시 잠그려면 사유(--reason)")
        if reason and not prev:
            raise CheckRequired("앞 잠금이 없는데 사유를 적음")
        want = cfg.want()
        if want is None:
            raise CheckRequired(
                "분모 기대값이 비어 있음 — count 실측을 protocol.EXPECTED 에 적은 뒤"
            )
        src = from_source(cfg)
        cnt = norm(ST.counts(src["line"], src["market"], src["funnel"]))
        if cnt != norm(want):
            raise CheckRequired(
                "분모가 기대값과 다름 — 결과를 보기 전 고정한 값과 맞춰야 잠금"
            )
        lid = new_id(now)
        if prev and lid <= prev[-1]:
            raise CheckRequired("새 잠금 id 가 마지막 순서가 아님(시계 확인)")
        kbody, mbody = dumps(src["doc"]), dumps(src["market"])
        rows = src["doc"]["rows"]
        cur = {rel: (Path(cfg.repo) / rel).read_bytes() for rel in CODE_FILES}
        rec = {
            "schema": SCHEMA["lock"],
            "id": lid,
            "created_at": now.isoformat(),
            "reason": reason,
            "previous_lock": prev[-1] if prev else None,
            "previous_run": RR.run_state(fs, prev[-1]) if prev else None,
            "recipe": recipe(cfg),
            "seal": src["etf"]["seal"],
            "code": {rel: RR.sha(b) for rel, b in cur.items()},
            "aux_code": aux_hashes(cfg.repo),
            "env": env(),
            "counts": cnt,
            "input": {
                "kospi": {
                    "file": INPUT_FILE,
                    "sha256": store.sha256_bytes(kbody),
                    "rows": len(rows),
                    "first": rows[0][0],
                    "last": rows[-1][0],
                    "source_sha256": src["doc"]["source_sha256"],
                },
                "market": {
                    "file": MARKET_FILE,
                    "sha256": store.sha256_bytes(mbody),
                    "kospi_rows": len(src["market"]["kospi"]),
                    "etf_rows": len(src["market"]["etf"]),
                },
                "evidence": {
                    rel: store.sha256_bytes(b) for rel, b in src["ev"].items()
                },
            },
        }
        shapes = {rel: code_shape(b, rel) for rel, b in cur.items()}
        _relock_guard(fs, prev, norm(rec), shapes, _anchors())
        bad = RR.lock_shape(norm(rec), lid)
        if bad:
            raise CheckRequired(f"잠금 형식: {bad[0]}")
        # 임시 이름(점으로 시작 · 잠금 목록에 안 잡힘)에 모두 쓴 뒤 한 번에 이름을 바꾼다(반쯤 쓴 잠금 없음)
        tmp = root / "locks" / f".{lid}.tmp"
        inside(root, tmp, make=True)
        write_once(root, tmp / INPUT_FILE, kbody)
        write_once(root, tmp / MARKET_FILE, mbody)
        for rel, b in src["ev"].items():
            dst = tmp / EV_DIR / rel
            inside(root, dst.parent, make=True)
            write_once(root, dst, b)
        _write(root, tmp / "lock.json", rec)
        d = root / "locks" / lid
        if os.path.lexists(d):
            raise CheckRequired(f"같은 이름의 잠금 폴더가 이미 있음: {lid}")
        os.rename(tmp, d)
        inside(root, d)
        return rec


def _ev_listing(base: Path) -> list[str]:
    out = []
    for dirpath, dirs, files in os.walk(base):
        for f in files:
            out.append((Path(dirpath) / f).relative_to(base).as_posix())
    return sorted(out)


def locked_inputs(
    root: Path, fs: Any, lid: str, lk: dict[str, Any], cfg: Config
) -> dict[str, Any]:
    """잠긴 사본 셋(해시 = 잠금) · 봉인(= 잠금) · 원본 다시 대조 → 공통 구간 · 시세 행 · 근거."""
    inp = lk["input"]
    try:
        kraw = fs.read(f"locks/{lid}/{INPUT_FILE}")
        mraw = fs.read(f"locks/{lid}/{MARKET_FILE}")
    except OSError as e:
        raise CheckRequired(f"잠긴 입력 사본을 읽을 수 없음: {lid}") from e
    if (
        store.sha256_bytes(kraw) != inp["kospi"]["sha256"]
        or store.sha256_bytes(mraw) != inp["market"]["sha256"]
    ):
        raise CheckRequired("잠긴 입력 사본 해시가 잠금과 다름")
    d = cfg.dd()
    doc = DD.parse_input(kraw, d)
    if doc["source_sha256"] != inp["kospi"]["source_sha256"] or (
        cfg.kospi_sha is not None and doc["source_sha256"] != cfg.kospi_sha
    ):
        raise CheckRequired("잠긴 코스피 사본의 원본 해시가 잠금 · 코드 고정값과 다름")
    if dumps(DD.input_doc(d, DD.read_source(d))) != kraw:
        raise CheckRequired("잠긴 코스피 사본이 원본에서 다시 만든 사본과 다름")
    etf = DD.load_etf(d)
    if lk["seal"] != norm(etf["seal"]):
        raise CheckRequired("봉인 판이 잠금과 다름")
    market = IN.parse_market(mraw)
    base = root / "locks" / lid / EV_DIR
    if _ev_listing(base) != sorted(inp["evidence"]):
        raise CheckRequired("잠긴 근거 사본 목록이 잠금과 다름")
    for rel, h in inp["evidence"].items():
        if store.sha256_bytes(fs.read(f"locks/{lid}/{EV_DIR}/{rel}")) != h:
            raise CheckRequired(f"잠긴 근거 사본 해시가 잠금과 다름: {rel}")
    idx, cov, info = IN.load_evidence(base)
    return {
        "line": DD.make_line(etf, doc, d),
        "market": market,
        "funnel": SP.funnel(market, idx, cov, info),
    }


def _failed(
    root: Path,
    d: Path,
    rid: str,
    lid: str,
    now: datetime,
    e: BaseException,
    arch: Optional[str],
    written: bool,
) -> None:
    """실패 기록 — 보관 해시(보관을 마쳤으면) · 결과 쓰기를 시작했는지(= 결과를 보았을 수 있음)
    · 그때 있던 결과 파일 해시(지워도 그 실행은 보관 코드 다시 계산 대상 · 반박 검토 r2-2)."""
    with contextlib.suppress(Exception):
        files = {
            n: RR.sha((d / n).read_bytes()) for n in RR.RUN_FILES if (d / n).is_file()
        }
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
                "archive_sha256": arch,
                "results_written": written,
                "files": files,
            },
        )


def build(
    line: Line,
    funnel: dict[str, Any],
    lk: dict[str, Any],
    lid: str,
    rid: str,
    now: datetime,
) -> dict[str, bytes]:
    """공식 비교 → 결과 파일 셋의 바이트."""
    got = ST.compute(line, funnel)
    report = {
        "schema": SCHEMA["report"],
        "lock": lid,
        "run": rid,
        "created_at": now.isoformat(),
        "note": PRICE_NOTE,
        "read_note": READ_NOTE,
        "adoption": ADOPTION,
        "counts": lk["counts"],
        "summary": got["summary"],
        "excluded": got["excluded"],
        "first_page": got["first_page"],
        "sapal": funnel,
    }
    rows = {"schema": SCHEMA["rows"], "lock": lid, "run": rid, "rows": got["rows"]}
    return {
        "rows.json": dumps(rows),
        "report.json": dumps(report),
        "report.md": RP.report_md(norm(report), norm(rows)).encode("utf-8"),
    }


def run(cfg: Config, now: datetime) -> dict[str, Any]:
    """실행 — 잠금과 같은 입력일 때만 · 잠금마다 한 번 · 실행 시각 ≥ 잠금 시각."""
    check_decided()
    _aware(now)
    _bound(cfg)
    with run_lock(cfg.root) as root:
        fs = RR.DiskFS(root)
        lid, lock_raw, lk = RR.latest_lock_raw(fs)
        _not_before(now, lk["created_at"], "실행 시각이 잠금 작성 시각보다 앞")
        if RR.run_state(fs, lid) != "NONE":
            raise CheckRequired(
                "이 잠금으로 이미 실행함 — 다시 실행은 사유를 적은 새 잠금으로만"
            )
        if lk["code"] != norm(code_hashes(cfg.repo)):
            raise CheckRequired("코드가 잠금과 다름")
        if lk["env"] != norm(env()):
            raise CheckRequired("환경이 잠금과 다름")
        if lk["aux_code"] != norm(aux_hashes(cfg.repo)):
            raise CheckRequired("기록 · 글 · 명령 파일이 잠금과 다름")
        if lk["recipe"] != norm(recipe(cfg)):
            raise CheckRequired("설정이 잠금과 다름")
        want = cfg.want()
        if want is not None and norm(want) != lk["counts"]:
            raise CheckRequired("코드에 고정한 분모 기대값이 잠금 분모와 다름")
        got = locked_inputs(root, fs, lid, lk, cfg)
        if norm(ST.counts(got["line"], got["market"], got["funnel"])) != lk["counts"]:
            raise CheckRequired("분모가 잠금과 다름")
        rid = new_id(now)
        d = root / "locks" / lid / "run"
        inside(root, d, make=True)
        start = {
            "id": rid,
            "lock": lid,
            "at": now.isoformat(),
            "lock_sha256": RR.sha(lock_raw),
        }
        write_once(root, d / "started.json", dumps(start))
        arch, written = None, False
        try:
            arch = RR.archive(root, cfg.repo, lid, rid, now)
            man = RR.archived(fs, lid)
            if {k: v for k, v in man["files"].items() if k in CODE_FILES} != lk["code"]:
                raise CheckRequired("보관한 코드가 잠금 코드와 다름")
            files = build(got["line"], got["funnel"], lk, lid, rid, now)
            if fs.read(f"locks/{lid}/lock.json") != lock_raw:
                raise CheckRequired("잠금 파일이 실행 중 바뀜")
            written = True
            hashes = {name: write_once(root, d / name, b) for name, b in files.items()}
            run_rec = {
                "schema": SCHEMA["run"],
                "id": rid,
                "lock": lid,
                "status": "OK",
                "created_at": now.isoformat(),
                "files": hashes,
                "lock_sha256": RR.sha(lock_raw),
                "archive_sha256": arch,
            }
            bad = RR.run_shape(norm(run_rec), lid)
            if bad:
                raise CheckRequired(f"실행 기록 형식: {bad[0]}")
            _write(root, d / "run.json", run_rec)
        except BaseException as e:  # Ctrl-C · 쓰기 실패 포함
            _failed(root, d, rid, lid, now, e, arch, written)
            raise
        return {"run": run_rec, "report": json.loads(files["report.json"])}
