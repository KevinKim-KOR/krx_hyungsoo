"""검산 — 독립 재계산(recompute)과 실행 기록을 칸마다 전부 대조(판정 §3 AC3 · 반박 검토 보통 3).

```text
파일      탐색 주 기록 · 잠금 주 기록 파일의 해시 = 탐색 · 잠금 기록에 적은 해시 · 실행 파일 해시 = run.json
기록      탐색 · 잠금의 설정(recipe) · 분모(재계산 쪽이 따로 셈) · 봉인 · 잠금 ↔ 탐색 연결 · 실행 · 시작 표지 id
탐색      주 기록 전체(선정 · 후보 상세 · 순서 · 시차 · 분모 · 중앙값) · 고른 식 · 아홉 식 점수
          · 범위별 Δ 평균 · 주 수 · 뺀 주 · 주별 Δ
잠금      확인 주 기록 전체(위와 같은 칸 + 고른 식의 점수 · 실험식 순서)
실행      실행 폴더 파일 목록 · 실행 기록의 잠금 파일 해시(잠금 기록 전체 고정) · 주별 평가 전체
          (기본 / 대안 / 40bp 마다 상태 · 두 묶음 수익률 · Δ · KODEX 200 · 같은 집합 · 자리 · 교체)
보고      report.json 전체(요약 · 판정 · 분모 · 손 계산 사례 · 식 · 안내) · report.md = report.json 에서 만든 글
형식      탐색 · 잠금 · 실행 · 시작 표지 기록의 칸 목록 · 형식(시각 · 해시 · id) 전부 · 정정 잠금 규칙(앞 잠금 · 앞 실행 ·
          사유 · 결과 뒤 코드만 · 되돌림 금지)을 기록으로 다시 확인(검증자 r2 F9)
결과      verify/<id>.json — MATCH(어긋남 0) · MISMATCH(어긋난 칸 목록) · 읽은 파일 해시(files · 카드가 대조 · r2 F10)
          · 어긋나면 rc 2 · 기록 파일은 바이트로 한 번 읽어 해석 · 대조 · 해시를 같이(손상 = 그 단계 어긋남 · 멈추지 않음)
```
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from app.candidate_compare.flow import run_lock
from app.candidate_scoring import flow as FL
from app.candidate_scoring import recompute as RC
from app.candidate_scoring import records as RS
from app.candidate_scoring.protocol import RANGES, SCHEMA, CheckRequired, Config, recipe
from app.ml_evidence import store

VERIFY_FILES = (
    "app/candidate_scoring/recompute.py",
    "app/candidate_scoring/recompute_judge.py",
    "app/candidate_scoring/verify.py",
    "app/candidate_compare/recompute_weeks.py",
)


def diff(theirs: Any, mine: Any, path: str = "") -> list[str]:
    """같은 모양 · 같은 값인지(숫자는 정확히) — 어긋난 칸의 경로 목록."""
    if isinstance(theirs, dict) and isinstance(mine, dict):
        out = []
        for k in sorted(set(theirs) | set(mine), key=str):
            if k not in theirs or k not in mine:
                out.append(f"{path}/{k}: 한쪽에만 있음")
            else:
                out += diff(theirs[k], mine[k], f"{path}/{k}")
        return out
    if isinstance(theirs, list) and isinstance(mine, list):
        if len(theirs) != len(mine):
            return [f"{path}: 길이 {len(theirs)} ≠ {len(mine)}"]
        out = []
        for n, (a, b) in enumerate(zip(theirs, mine)):
            out += diff(a, b, f"{path}[{n}]")
        return out
    num = (int, float)
    if type(theirs) is not type(mine) and not (
        isinstance(theirs, num)
        and isinstance(mine, num)
        and not isinstance(theirs, bool)
        and not isinstance(mine, bool)
    ):
        return [f"{path}: 형 {type(theirs).__name__} ≠ {type(mine).__name__}"]
    return [] if theirs == mine else [f"{path}: {theirs!r} ≠ {mine!r}"]


BROKEN = (
    OSError,
    ValueError,
    KeyError,
    TypeError,
    AttributeError,
    IndexError,
    RecursionError,  # 깊은 중첩을 대조하다 생김(해석은 RS.loads 가 ValueError 로 · r5 반박 검토 D3)
    CheckRequired,  # 앞선 잠금 엄격 읽기 실패도 그 단계 어긋남(멈추지 않음 · r4 F15)
)
RUN_FILES = ["report.json", "report.md", "rows.json", "run.json", "started.json"]
RUN_KEYS = {"schema", "id", "lock", "status", "created_at", "files", "lock_sha256"}
STARTED_KEYS = {"id", "lock", "at"}


def _guard(diffs: list[str], name: str, fn) -> None:
    """한 단계 대조 — 기록이 손상돼 읽을 수 없으면 멈추지 않고 그 단계를 어긋남으로 남김."""
    try:
        diffs += fn()
    except BROKEN as e:
        diffs.append(f"/{name}: 기록을 읽을 수 없음({type(e).__name__}: {e})"[:300])


def _lock_rules(
    lk: dict, lid: str, lids: list[str], runs_of: dict, codes: dict
) -> list[str]:
    """잠금 기록 형식(records.lock_shape · 흐름과 같은 검사) + 정정 잠금 규칙을 기록으로 다시 확인
    (앞 잠금 · 앞 실행 상태 · 사유 · 결과 뒤 코드만 · 되돌림 금지)."""
    out = RS.lock_shape(lk, lid)
    if out:
        return out
    drift = lk["explore_drift"]
    before = lids[: lids.index(lid)]
    out += diff(
        lk["previous_lock"], before[-1] if before else None, "/lock/previous_lock"
    )
    out += diff(
        lk["previous_runs"], {i: runs_of[i] for i in before}, "/lock/previous_runs"
    )
    if (before or drift) and not (
        isinstance(lk["reason"], str) and lk["reason"].strip()
    ):
        out.append("/lock/reason: 앞 잠금 · 탐색 뒤 변경이 있는데 사유 없음")
    # 앞선 잠금의 실행이 결과를 냈으면(FAILED · STARTED 밖 = 보았을 수 있음) 코드 결함 정정 규칙
    if any(
        st not in ("FAILED", "STARTED") for i in before for st in runs_of[i].values()
    ):
        if [d for d in drift if not d.startswith("코드 ")]:
            out.append("/lock/explore_drift: 결과를 본 뒤 코드 밖이 바뀜")
        if any(codes.get(i) == lk["code"] for i in before):
            out.append("/lock/code: 결과를 본 뒤 앞선 잠금과 같은 코드로 다시 잠금")
    return out


def _run_shape(run: Any, st: Any, rid: str, lid: str, lock_raw: Any) -> list[str]:
    out = RS.keys(run, RUN_KEYS, "/run/record") + RS.keys(st, STARTED_KEYS, "/started")
    if out:
        return out
    out += diff(
        [run["schema"], run["id"], run["lock"], run["status"]],
        [SCHEMA["run"], rid, lid, "OK"],
        "/run",
    )
    out += diff([st["id"], st["lock"]], [rid, lid], "/started")
    if not RS.tz(run["created_at"]) or not RS.tz(st["at"]):
        out.append("/run: 시각 형식이 맞지 않음")
    if lock_raw is None or run["lock_sha256"] != store.sha256_bytes(lock_raw):
        out.append("/run/lock_sha256: 잠금 기록이 실행 때와 다름")
    return out


def _run_files(snap, rd: str, run: dict, raw: dict) -> list[str]:
    """실행 폴더 파일 목록(그 한 판) · 실행 기록의 파일 해시 = 읽은 바이트."""
    out = diff(snap.names(rd), RUN_FILES, "/run/dir")
    files = run.get("files")
    if not isinstance(files, dict):
        return out + ["/run/files: 형식이 맞지 않음"]
    out += diff(sorted(files), ["report.json", "report.md", "rows.json"], "/run/files")
    for name, sha in sorted(files.items()):
        if raw.get(name) is None or store.sha256_bytes(raw[name]) != sha:
            out.append(f"/run/files/{name}: 파일 해시가 실행 기록과 다름")
    return out


def _has_turn(counts: dict) -> bool:
    return any(
        isinstance(v, dict) and "turn_pairs" in v
        for sp in counts.values()
        for v in sp.values()
    )


def _strip_turn(counts: dict) -> dict:
    return {
        sp: {
            k: (
                {a: b for a, b in v.items() if a != "turn_pairs"}
                if isinstance(v, dict)
                else v
            )
            for k, v in row.items()
        }
        for sp, row in counts.items()
    }


def _explore(
    xrec: dict, xw_raw: bytes, mine: dict, cfg: Config, notes: list[str]
) -> list[str]:
    out = (
        []
        if store.sha256_bytes(xw_raw) == xrec["weeks_sha256"]
        else ["/explore_weeks: 파일 해시가 기록과 다름"]
    )
    out += diff(RS.loads(xw_raw), mine["explore_weeks"], "/explore_weeks")
    res, ex = xrec["result"], mine["explore"]
    out += diff(res["chosen"], ex["chosen"], "/explore/chosen")
    out += diff(res["score"], ex["score"], "/explore/score")
    for r in RANGES:
        for k in ("mean", "weeks", "dropped"):
            out += diff(res["per_range"][r][k], ex[k][r], f"/explore/{r}/{k}")
        out += diff(res["weekly"][r], ex["weekly"][r], f"/explore/{r}/weekly")
    out += diff(xrec["recipe"], FL.norm(recipe(cfg)), "/explore/recipe")
    xc, mc = xrec["counts"], mine["explore_counts"]
    if not _has_turn(
        xc
    ):  # r1 앞 탐색 기록(교체 분모 칸 생기기 전) — 그 칸만 빼고 나머지 전부 정확히 대조
        mc = _strip_turn(mc)
        notes.append(
            "탐색 기록 분모에 교체 분모(turn_pairs) 칸 없음 — 그 칸을 뺀 나머지 칸 대조"
        )
    out += diff(xc, mc, "/explore/counts")
    out += diff(xrec["seal"], mine["seal"], "/explore/seal")
    return out


def _lock(
    lock: dict,
    lid: str,
    xrec: dict,
    xsha: str,
    weeks_raw: bytes,
    mine: dict,
    cfg: Config,
) -> list[str]:
    ex = mine["explore"]
    out = diff(lock["seal"], mine["seal"], "/seal")
    out += diff(lock["chosen"], ex["chosen"], "/lock/chosen")
    out += diff(lock["explore"], {"id": xrec["id"], "sha256": xsha}, "/lock/explore")
    out += diff(lock["recipe"], FL.norm(recipe(cfg, lock["chosen"])), "/lock/recipe")
    if "weeks" not in mine:
        return out + ["/weeks: 다시 계산에서 식을 고르지 못함"]
    out += diff(lock["counts"], mine["lock_counts"], "/lock/counts")
    if store.sha256_bytes(weeks_raw) != lock["weeks_sha256"]:
        out.append("/weeks: 파일 해시가 기록과 다름")
    return out + diff(RS.loads(weeks_raw), mine["weeks"], "/weeks")


def _report(raw: dict, lid: str, mine: dict) -> list[str]:
    rep = RS.loads(raw["report.json"])
    want = FL.norm(
        FL.make_report(
            {
                "id": lid,
                "chosen": mine["explore"]["chosen"],
                "counts": mine["lock_counts"],
            },
            {"summary": mine["summary"], "judge": mine["judge"], "rows": mine["rows"]},
            mine["weeks"],
        )
    )
    out = diff(rep, want, "/report")
    if out:  # 보고가 다르면 보고 글은 다시 만들지 않는다(손상된 보고로 멈추지 않게)
        return out
    if raw["report.md"] != FL.report_md(rep).encode("utf-8"):
        out.append("/report.md: 보고 글이 report.json 에서 만든 글과 다름")
    return out


def _read_all(snap, lid: str, rid: str, diffs: list[str]) -> tuple[dict, dict, Any]:
    """검산에 쓰는 근거 파일 9개(records.evidence)를 그 한 판에서 — 없는 파일은 None."""
    paths = RS.evidence(snap, lid, rid)
    if paths["explore.json"] is None:
        try:
            why = f"탐색 기록이 하나가 아님({len(RS.ids(snap, 'explore'))}개)"
        except (
            CheckRequired
        ) as e:  # 탐색 자리 손상(파일 · 링크 · 읽을 수 없음 · r5 F19)
            why = str(e)
        diffs.append(f"/explore: {why}")
    xid = None if paths["explore.json"] is None else Path(paths["explore.json"]).stem
    raw = {}
    for name, rel in paths.items():
        try:
            raw[name] = None if rel is None else snap.read(rel)
        except OSError:
            raw[name] = None
            diffs.append(f"/{name}: 파일을 읽을 수 없음")
    return (
        raw,
        {k: (None if v is None else store.sha256_bytes(v)) for k, v in raw.items()},
        xid,
    )


def _text(s: str) -> str:
    """기록에 쓸 글 — 운영체제 이름 바이트에서 온 글자(UTF-8 아님)도 쓰기 실패 없이(r5 반박 검토 D8)."""
    return s.encode("utf-8", "backslashreplace").decode("utf-8")


def _parse(raw: dict, name: str):
    if raw.get(name) is None:
        raise ValueError(f"{name} 없음")
    return RS.loads(raw[name])


def _broken_record(
    root,
    cfg: Config,
    now: datetime,
    diff: str,
    lock: Optional[str] = None,
    tree: Optional[str] = None,
) -> None:
    """검산을 끝까지 못 하는 손상(연구 폴더를 못 읽음 · 잠금 · 실행 자리 손상 · 실행이 하나가 아님)도 어긋남 기록을
    남기고 멈춘다(멈추지 않고 기록 · r3 F13 · r5 F19) — 읽은 판이 있으면 그 지문도."""
    vid = RS.next_id(RS.DiskFS(root), "verify", now)  # 쓴 순서 = 이름 순서(r6 F20)
    rec = {
        "schema": SCHEMA["verify"],
        "id": vid,
        "created_at": now.isoformat(),
        "lock": lock,
        "run": None,
        "status": "MISMATCH",
        "n_diffs": 1,
        "diffs": [_text(diff[:300])],
        "notes": [],
        "files": {},
        "code": {rel: store.sha256_file(cfg.repo / rel) for rel in VERIFY_FILES},
    }
    if tree is not None:
        rec["tree"] = tree
    FL._write(root, root / "verify" / f"{vid}.json", rec)
    raise CheckRequired(f"검산 어긋남 1칸 — verify/{vid}.json")


def verify(cfg: Config, now: datetime) -> dict[str, Any]:
    """연구 폴더를 한 번 읽은 판(records.read_tree) 하나로 — 근거 바이트 · 잠금 목록 · 실행 상태 · 앞선 잠금 ·
    폴더 지문이 모두 같은 읽기에서 나온다(검산한 바이트 = 지문의 바이트 · r4 F14)."""
    with run_lock(cfg.root) as root:
        try:  # 연구 폴더를 못 읽어도(계속 바뀜 · 운영체제 오류) 어긋남 기록(r5 F19)
            snap = RS.read_tree(root, RS.EVIDENCE_SUBS)
            tree = snap.digest(RS.EVIDENCE_SUBS)
        except (OSError, ValueError, CheckRequired) as e:
            _broken_record(
                root,
                cfg,
                now,
                f"/tree: 연구 폴더를 읽을 수 없음({type(e).__name__}: {e})",
            )
        try:  # 잠금 · 실행 자리 손상도 어긋남 기록을 남김(멈추지 않음 · r3 F13 · 검토 D1)
            lids = RS.lock_ids(snap)
            runs = RS.run_ids(snap, lids[-1]) if lids else []
        except CheckRequired as e:
            _broken_record(root, cfg, now, f"/locks: {e}", tree=tree)
        if not lids:
            raise CheckRequired(
                "잠금이 없음 — prepare 먼저"
            )  # 검산할 대상 없음(기록 없음)
        lid = lids[-1]
        if not runs:
            raise CheckRequired(
                "마지막 잠금의 실행이 없음 — run 먼저"
            )  # 검산할 대상 없음
        if len(runs) != 1:
            _broken_record(
                root,
                cfg,
                now,
                f"/locks/{lid}/runs: 실행이 하나가 아님({len(runs)}개)",
                lock=lid,
                tree=tree,
            )
        rid = runs[0]
        rd = f"locks/{lid}/runs/{rid}"
        diffs: list[str] = []
        notes: list[str] = []
        try:  # 독립 재계산이 실패해도 어긋남 기록(대조 단계는 건너뜀 · r5 F19)
            mine: Optional[dict] = FL.norm(RC.rebuild(cfg))
        except Exception as e:  # noqa: BLE001 — 실패 사실을 기록에 남김
            mine = None
            diffs.append(f"/recompute: 독립 재계산 실패({type(e).__name__}: {e})"[:300])
        raw, sha, xid = _read_all(snap, lid, rid, diffs)
        got: dict[str, Any] = {}

        def load() -> list[str]:
            out = []
            for name in ("explore.json", "lock.json", "run.json", "started.json"):
                try:
                    got[name] = _parse(raw, name)
                except BROKEN as e:
                    out.append(f"/{name}: 기록을 읽을 수 없음({type(e).__name__})")
            return out

        def lock_rules() -> list[str]:
            runs_of = {
                i: {r: RS.run_status(snap, i, r) for r in RS.run_ids(snap, i)}
                for i in lids
            }
            # 앞선 잠금도 엄격히 + 실행 때 잠금 해시(칸이 빠지거나 바뀌면 그 단계 어긋남 · r4 F15)
            earlier = {i: RS.read_lock(snap, i)[1] for i in lids[:-1]}
            codes = {i: e["code"] for i, e in earlier.items()}
            out = _lock_rules(got["lock.json"], lid, lids, runs_of, codes)
            # 앞선 잠금이 본 탐색 기록 = 지금 탐색 기록(마지막 잠금은 _lock 이 대조)
            return out + [
                f"/lock/previous_explore: 앞선 잠금 {i} 때 탐색 기록과 다름"
                for i, e in earlier.items()
                if e["explore"]["sha256"] != sha["explore.json"]
            ]

        _guard(diffs, "records", load)
        if "explore.json" in got:
            _guard(
                diffs,
                "explore/record",
                lambda: RS.explore_shape(got["explore.json"], xid),
            )
        if "lock.json" in got:
            _guard(diffs, "lock/record", lock_rules)
        if "run.json" in got and "started.json" in got:
            _guard(
                diffs,
                "run/record",
                lambda: _run_shape(
                    got["run.json"], got["started.json"], rid, lid, raw["lock.json"]
                ),
            )
            _guard(
                diffs, "run/files", lambda: _run_files(snap, rd, got["run.json"], raw)
            )
        xsha = sha["explore.json"]
        if mine is not None and "explore.json" in got:
            _guard(
                diffs,
                "explore",
                lambda: _explore(
                    got["explore.json"], raw["explore_weeks.json"], mine, cfg, notes
                ),
            )
        if mine is not None and "explore.json" in got and "lock.json" in got:
            _guard(
                diffs,
                "lock",
                lambda: _lock(
                    got["lock.json"],
                    lid,
                    got["explore.json"],
                    xsha,
                    raw["weeks.json"],
                    mine,
                    cfg,
                ),
            )
        if mine is not None and "weeks" in mine:
            _guard(
                diffs,
                "rows",
                lambda: diff(_parse(raw, "rows.json"), mine["rows"], "/rows"),
            )
            _guard(diffs, "report", lambda: _report(raw, lid, mine))
        vid = RS.next_id(RS.DiskFS(root), "verify", now)  # 쓴 순서 = 이름 순서(r6 F20)
        rec = {
            "schema": SCHEMA["verify"],
            "id": vid,
            "created_at": now.isoformat(),
            "lock": lid,
            "run": rid,
            "status": "MATCH" if not diffs else "MISMATCH",
            "n_diffs": len(diffs),
            "diffs": [_text(d) for d in diffs[:200]],
            "notes": notes,
            "files": sha,
            "tree": tree,
            "code": {rel: store.sha256_file(cfg.repo / rel) for rel in VERIFY_FILES},
        }
        FL._write(root, root / "verify" / f"{vid}.json", rec)
    if diffs:
        raise CheckRequired(f"검산 어긋남 {len(diffs)}칸 — verify/{vid}.json")
    return rec
