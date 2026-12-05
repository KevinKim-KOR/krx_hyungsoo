"""독립 검산 대조 — 잠긴 입력 사본으로 다른 길(verify_calc · verify_sum)이 다시 계산해 실행 결과를 빠짐없이 대조(PLAN §4 · AC1 ~ AC4).

```text
한 판      records.snapshot(잠금 · 입력 사본 · 실행 · 결과 셋을 한 번씩 읽은 바이트 · 해시 연결)
형식표     rows.json · report.json 을 이 모듈의 형식표로 먼저 읽음(칸 목록 · 형식 · 판정 이름)
대조       기록 밖 고정값(ANCHORS) · 현재 잠금 · 잠금 설정 = 지금 설정 · 봉인 · 분모(독립 셈) · 입력 사본 칸 · 시작 표지
           · 실행 폴더 파일 목록 · 보관 코드 · rows.json 전체(날마다 세 경로 × 비용) · report.json 전체
           · report.md = 이 모듈의 글 함수로 쓴 글과 바이트 같음
비교 규칙  같은 모양 · 같은 형식(참거짓 · 정수 · 소수가 다르면 어긋남) · 소수 = 상대 · 절대 1e-12 · 목록 순서 그대로
           기준 충족 여부(참거짓)가 갈리면 값이 허용차 안이어도 '경계 차이'로 밝힘(판정 §3)
기록       verify/<id>.json(MATCH · MISMATCH · 근거 파일 해시) — 대조 중 예외 = 어긋남으로 남김
           한 판 읽기 실패 · 재계산 실패(자료 무결성 실패 포함) = 확인 필요(기록 없음 · 명령 종료 코드 2)
```
"""

from __future__ import annotations

import math
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from app.candidate_compare.flow import run_lock
from app.drawdown_allocation import records as RR
from app.drawdown_allocation import verify_sum as VS
from app.drawdown_allocation.protocol import (
    ADOPTION,
    ARCHIVE_EXTRA,
    AVAILABILITY,
    CODE_FILES,
    COSTS,
    INPUT_FILE,
    PATHS,
    PRICE_NOTE,
    SCHEMA,
    VERDICTS,
    VERIFY_CODE,
    CheckRequired,
    Config,
    recipe,
)
from app.drawdown_allocation.verify_md import report_text
from app.entry_timing.protocol import dumps, inside

TOL = 1e-12
# 기록 밖 고정값(git 추적 · 검증자 r2 F2) — 공식 잠금마다 lock.json · run.json 의 sha256.
# 공식 증명 대상 = locks/<잠금>/ · code_archive/<잠금>/ — 이 두 폴더는 두 파일에서 해시로 이어진다:
#   lock.json → 설정 · 봉인 · 계산 코드 · 보관 파일 · 환경 · 분모 · 입력 사본 해시 → kospi_used.json
#   run.json  → 결과 파일 3개 해시 · 잠금 해시 · 보관 목록 해시 → manifest.json → 보관 코드 파일
# 그래서 두 값이 맞으면 코스피 원본 파일이 있든 없든 그 두 폴더가 잠금 · 실행 당시 그대로임이 증명된다.
# counts/ · reference/ · verify/ 이력은 이 사슬 밖이다(분모 값은 protocol.EXPECTED 로 따로 고정 · 참고 · 검산
# 이력은 공식 증명 대상 아님). 고정값이 없는 잠금은 일치를 낼 수 없고, 고정값의 마지막 잠금이 검산한 마지막
# 잠금이어야 한다(새 공식 잠금 · 정정 잠금 = 실행 직후 여기에 한 줄 더함).
ANCHORS: dict[str, dict[str, str]] = {
    "20261205T023527Z_824b0a4a": {
        "lock_sha256": "5d18a3629b9ad2408e2d3ce59e4176a9c7a52c56e88d3d6eec1a1497e462855e",
        "run_sha256": "a0d8267cf231a4654f22f01eedfd14a6033796c824d1db4a4fdd9c2dd46296e5",
    },
}
ANCHOR_KEYS = {"lock_sha256", "run_sha256"}
OS_META = (
    ".DS_Store",
)  # 운영체제가 만드는 파일(목록 대조에서 뺌) · '._' 로 시작하는 이름도 같음


def _ls(fs: Any, rel: str) -> list[str]:
    """폴더 목록 — 운영체제 메타 파일만 뺀다(다른 점 파일 · 일반 파일은 그대로 대조 대상)."""
    return [x for x in fs.names(rel) if x not in OS_META and not x.startswith("._")]


RUN_DIR_FILES = {"started.json", "run.json", *RR.RUN_FILES}
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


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


# ── 형식표(재계산과 따로 · 우리 기록을 먼저 엄격하게) ───────────────────────────

REPORT_KEYS = {
    "schema", "lock", "run", "created_at", "note", "availability", "adoption", "counts", "w_fix",
    "inherit", "missing", "summary", "diffs", "conds", "years", "windows", "cases", "complete",
    "judge",
}  # fmt: skip
METRIC_KEYS = {
    "end",
    "cagr",
    "mdd",
    "peak",
    "trough",
    "recovery",
    "weight",
    "trades",
    "fees",
}
CASE_KEYS = {
    "s", "peak_day", "peak", "low_day", "low", "early", "invalid", "confirm", "days_to_confirm",
    "events", "held", "carried", "fills", "over60", "on_at_full", "complete", "status", "change",
}  # fmt: skip
CURVE_KEYS = {"values", "weights", "fills"}


def _num(v: Any) -> bool:
    return isinstance(v, float) and math.isfinite(v)


def _day(v: Any) -> bool:
    return isinstance(v, str) and DAY.fullmatch(v) is not None


def _curve_shape(cv: Any, n: int) -> list[str]:
    if cv is None:
        return []
    if not isinstance(cv, dict) or set(cv) != set(COSTS):
        return ["형식표 rows.curve: 비용 목록 다름"]
    bad = []
    for cost, ps in cv.items():
        if not isinstance(ps, dict) or set(ps) != set(PATHS):
            bad.append(f"형식표 rows.curve.{cost}: 경로 목록 다름")
            continue
        for p, x in ps.items():
            if not isinstance(x, dict) or set(x) != CURVE_KEYS:
                bad.append(f"형식표 rows.curve.{cost}.{p}: 칸 목록 다름")
                continue
            if not (
                len(x["values"]) == n == len(x["weights"])
                and all(_num(v) for v in x["values"] + x["weights"])
            ):
                bad.append(f"형식표 rows.curve.{cost}.{p}: 날마다 값")
            if not all(
                isinstance(f, list) and len(f) == 5 and _day(f[0]) and all(_num(v) for v in f[1:4])
                and isinstance(f[4], bool)
                for f in x["fills"]
            ):  # fmt: skip
                bad.append(f"형식표 rows.curve.{cost}.{p}: 체결 꼴")
    return bad


def shapes(rows: Any, report: Any) -> list[str]:
    """우리 기록 형식표 — 곡선 · 보고의 칸 목록 · 형식 · 판정 이름 · 사례 칸."""
    bad: list[str] = []
    if not (isinstance(rows, dict) and set(rows) == {"dates", "curve"}):
        return ["형식표 rows: 칸 목록 다름"]
    ds = rows["dates"]
    if not (isinstance(ds, list) and ds and all(_day(x) for x in ds)):
        bad.append("형식표 rows.dates")
        ds = []
    bad += _curve_shape(rows["curve"], len(ds))
    if not isinstance(report, dict) or set(report) != REPORT_KEYS:
        return bad + ["형식표 report: 칸 목록 다름"]
    j = report["judge"]
    if not (
        isinstance(j, dict) and set(j) == {"code", "label", "why", "boundary"}
        and j["code"] in VERDICTS and j["label"] == VERDICTS[j["code"]]
    ):  # fmt: skip
        bad.append("형식표 report.judge")
    sm = report["summary"]
    if (sm is None) != bool(report["missing"]):
        bad.append("형식표 report: 결측 · 요약이 맞지 않음")
    if sm is not None and not (
        isinstance(sm, dict) and set(sm) == set(COSTS)
        and all(isinstance(ps, dict) and set(ps) == set(PATHS)
                and all(isinstance(m, dict) and set(m) == METRIC_KEYS for m in ps.values())
                for ps in sm.values())
    ):  # fmt: skip
        bad.append("형식표 report.summary")
    cs = report["cases"]
    if not (
        isinstance(cs, list)
        and all(isinstance(c, dict) and set(c) == CASE_KEYS for c in cs)
    ):
        bad.append("형식표 report.cases")
    elif report["complete"] != sum(1 for c in cs if c["complete"] is True):
        bad.append("형식표 report: 완결 사례 수")
    return bad


# ── 대조 ───────────────────────────────────────────────────────────────────


def _walk(fs: Any, rel: str, top: bool = True) -> list[str]:
    """보관 폴더 아래 실제 파일 경로 전부 · 빈 하위 폴더는 'rel/' 로(목록에 없는 것으로 잡힘)."""
    names = _ls(fs, rel)
    if not names and not top:
        return [f"{rel}/"]
    out = []
    for name in names:
        sub = f"{rel}/{name}"
        out += _walk(fs, sub, False) if fs.kind(sub) == "dir" else [sub]
    return out


def _archive(fs: Any, snap: dict, bad: list[str], n: list[int]) -> None:
    """실행 당시 코드 보관 — 목록 칸 · 잠금 · 실행 · 시각 · 필수 파일(잠금 대상 + 기록 · 글 · 명령) · 폴더 실제 파일 · 해시."""
    lid, run = snap["lid"], snap["run"]
    base = f"code_archive/{lid}/files"
    n[0] += 5
    try:
        raw, man = RR.record(fs, f"code_archive/{lid}/manifest.json")
    except Exception as e:  # noqa: BLE001 — 어떤 실패든 어긋남으로
        bad.append(f"보관 코드 목록을 읽을 수 없음({type(e).__name__})")
        return
    if RR.sha(raw) != run["archive_sha256"]:
        bad.append("보관 코드 목록 해시가 실행 기록과 다름")
    want = {
        "schema": SCHEMA["archive"],
        "lock": lid,
        "run": run["id"],
        "created_at": run["created_at"],
    }
    if set(man) != RR.ARCHIVE_KEYS or any(man.get(k) != v for k, v in want.items()):
        bad.append("보관 코드 목록의 칸 · 잠금 · 실행 · 시각이 맞지 않음")
    files = man.get("files") if isinstance(man.get("files"), dict) else {}
    need = set(CODE_FILES) | set(ARCHIVE_EXTRA)
    if not need <= set(files):
        bad.append(f"보관 코드에 필수 파일이 빠짐 {sorted(need - set(files))[:5]}")
    if any(
        not (
            isinstance(p, str)
            and p.endswith(".py")
            and p.split("/")[0] in ("app", "scripts")
        )
        for p in files
    ):
        bad.append("보관 코드 목록에 app · scripts 의 .py 가 아닌 이름")
    if {k: files.get(k) for k in ARCHIVE_EXTRA} != snap["lock"]["aux_code"]:
        bad.append("보관한 기록 · 글 · 명령 파일이 잠금 해시와 다름")
    if {k: files.get(k) for k in CODE_FILES} != snap["lock"]["code"]:
        bad.append("보관 코드가 잠금 코드 해시와 다름")
    cut = len(base) + 1
    disk = {p[cut:] for p in _walk(fs, base)}
    if disk != set(files):
        bad.append(f"보관 폴더 파일이 목록과 다름 {sorted(disk ^ set(files))[:5]}")
    for rel, h in sorted(files.items()):
        n[0] += 1
        try:
            if RR.sha(fs.read(f"{base}/{rel}")) != h:
                bad.append(f"보관 코드 파일 해시 다름: {rel}")
        except Exception:  # noqa: BLE001
            bad.append(f"보관 코드 파일 없음: {rel}")


def _started(fs: Any, lid: str) -> Optional[bytes]:
    try:
        return fs.read(f"locks/{lid}/run/started.json")
    except OSError:
        return None


def _source(cfg: Config, doc: dict) -> tuple[str, Optional[list]]:
    """검산 시점 코스피 원본 상태 · 축 끝까지의 행(PLAN D2 · 검증자 r1 F1).

    checked = 원본 파일이 있고 해시가 잠긴 사본의 원본 해시와 같음 → 다시 뽑은 행을 돌려줌(대조 대상).
    absent = 원본 파일 없음 · changed = 같은 자리에 다른 내용 → 행 없음(잠긴 사본만으로 재현).
    검산 기록에는 source_checked(= checked 여부)만 남긴다(기록 형식 · 잠근 보관 파일 records.py 그대로).
    원본 해시 자체는 파일과 무관하게 잠금 · 코드 고정값과 따로 대조한다(_links).
    """
    p = Path(cfg.kospi_src)
    try:
        if not p.is_file():
            return "absent", None
        raw = p.read_bytes()
    except (
        OSError
    ):  # 권한 · 꺼진 저장소 등 = 대조 안 함(잠긴 사본으로 재현 · 반박 검토 r2-4)
        return "unreadable", None
    if RR.sha(raw) != doc["source_sha256"]:
        return "changed", None
    got = RR.RS.loads(raw)
    return "checked", [r for r in got["rows"] if r[0] <= cfg.axis_end]


def _links(
    fs: Any, snap: dict, cfg: Config, doc: dict, bad: list[str], n: list[int]
) -> str:
    """잠금 폴더 · 보관 폴더 파일 목록 · 앞 잠금 연결 · 입력 사본 = 원본 · 코드 고정값(해시 · 분모)."""
    lid, lk = snap["lid"], snap["lock"]
    n[0] += 6
    if set(_ls(fs, f"locks/{lid}")) != {"lock.json", INPUT_FILE, "run"}:
        bad.append("잠금 폴더 파일 목록이 다름")
    if set(_ls(fs, f"code_archive/{lid}")) != {"files", "manifest.json"}:
        bad.append("보관 코드 폴더 파일 목록이 다름")
    order = RR.ids(fs, "locks", dirs=True)
    before = order[order.index(lid) - 1] if order.index(lid) else None
    if lk["previous_lock"] != before:
        bad.append("잠금의 앞 잠금이 잠금 목록 순서와 다름")
    src = doc["source_sha256"]
    if src != lk["input"]["source_sha256"] or (
        cfg.kospi_sha is not None and src != cfg.kospi_sha
    ):
        bad.append("입력 사본의 원본 해시가 잠금 · 코드 고정값과 다름")
    want = cfg.want()
    if want is not None and dumps(want) != dumps(lk["counts"]):
        bad.append("코드에 고정한 분모 기대값이 잠금 분모와 다름")
    state, rows = _source(cfg, doc)
    if state == "checked" and rows != doc["rows"]:
        bad.append("입력 사본 행이 코스피 원본에서 다시 뽑은 행과 다름")
    return state


def _current(fs: Any, snap: dict, anchors: dict, bad: list[str], n: list[int]) -> None:
    """검산한 잠금 = 현재 잠금 — 고정값의 마지막 잠금 · 고정값 잠금 폴더 있음 · 잠금 없는 보관 · 검산 이력 없음."""
    n[0] += 3
    lid = snap["lid"]
    on_disk = set(RR.ids(fs, "locks", dirs=True))
    if anchors and max(anchors) != lid:
        bad.append(
            f"고정값의 마지막 잠금({max(anchors)})이 검산한 마지막 잠금({lid})과 다름"
        )
    gone = sorted(set(anchors) - on_disk)
    if gone:
        bad.append(f"고정값에 있는 잠금 폴더가 없음 {gone[:3]}")
    arch = RR.ids(fs, "code_archive", dirs=True) if fs.kind("code_archive") else []
    orphan = sorted(set(arch) - on_disk)
    if orphan:
        bad.append(f"잠금 폴더가 없는 당시 코드 보관이 있음 {orphan[:3]}")
    for vid in RR.ids(fs, "verify", dirs=False) if fs.kind("verify") else []:
        try:
            _, vr = RR.record(fs, f"verify/{vid}.json")
        except CheckRequired:
            bad.append(f"검산 이력을 읽을 수 없음: {vid}")
            continue
        if vr.get("lock") not in on_disk:
            bad.append(f"없는 잠금을 가리키는 검산 이력: {vid}")


def _recipe(lk: dict, cfg: Config, doc: dict) -> list[str]:
    """설정 대조 — 코스피 원본 경로 표기는 정체가 아니라(정체 = 해시) 지금 파일 시스템에서 다시 만들지 않고
    잠긴 사본에 적힌 표기와 대조한다(링크로 옮긴 폴더의 거짓 불일치 방지 · 반박 검토 r2-5)."""
    a, b = RR.RS.loads(dumps(lk["recipe"])), RR.RS.loads(dumps(recipe(cfg)))
    src_a = a.get("kospi", {}).pop("source", None)
    b.get("kospi", {}).pop("source", None)
    out = []
    if dumps(a) != dumps(b):
        out.append("검산 설정이 잠금 설정과 다름")
    if src_a != doc["source"]:
        out.append("잠금 설정의 코스피 원본 표기가 잠긴 사본의 표기와 다름")
    return out


def _anchor(snap: dict, anchors: dict, bad: list[str], n: list[int]) -> None:
    """기록 밖 고정값 — 잠금 · 실행 기록 바이트가 git 추적 고정값과 같아야 한다(검증자 r2 F2)."""
    n[0] += 2
    pin = anchors.get(snap["lid"])
    if not (isinstance(pin, dict) and set(pin) == ANCHOR_KEYS):
        bad.append(
            "기록 밖 고정값(verify.ANCHORS)에 이 잠금이 없음 — 잠금 · 입력 · 실행 기록을 증명할 근거 없음"
        )
        return
    if snap["sha"]["lock.json"] != pin["lock_sha256"]:
        bad.append(
            "lock.json 이 기록 밖 고정값과 다름(잠금 · 입력 사본 · 코드 해시 연결이 잠금 당시와 다름)"
        )
    if snap["sha"]["run.json"] != pin["run_sha256"]:
        bad.append(
            "run.json 이 기록 밖 고정값과 다름(결과 파일 · 보관 코드 연결이 실행 당시와 다름)"
        )


def _fixed_target(rows: Any, lk: dict, bad: list[str], n: list[int]) -> None:
    """M6 — 고정 비중 경로의 모든 월초 체결 목표 = 잠근 전체 정밀도 값(비트 같음 · 허용차 없음)."""
    cv = rows.get("curve") if isinstance(rows, dict) else None
    if not isinstance(cv, dict):
        return
    w0 = lk["counts"]["prep"]["w_fix"]
    for cost, ps in sorted(cv.items()):
        n[0] += 1
        fx = ps.get("fixed", {}).get("fills", []) if isinstance(ps, dict) else []
        if any(not (isinstance(f, list) and len(f) == 5 and f[1] == w0) for f in fx):
            bad.append(f"고정 비중 체결 목표가 잠근 값(전체 정밀도)과 다름: {cost}")


def _compare(
    fs: Any, snap: dict, cfg: Config, rc: dict, anchors: dict
) -> tuple[int, list[str], str]:
    """실행 기록의 source_checked 는 실행 시점 사실이라 검산 시점 상태와 비교하지 않는다(검증자 r1 F1)."""
    bad: list[str] = []
    n = [0]
    lk, run = snap["lock"], snap["run"]
    doc = rc["doc"]
    _anchor(snap, anchors, bad, n)
    _current(fs, snap, anchors, bad, n)
    checked = _links(fs, snap, cfg, doc, bad, n)
    n[0] += 1
    bad += _recipe(lk, cfg, doc)
    rows_in = doc["rows"]
    inp = {
        "file": INPUT_FILE,
        "sha256": snap["sha"][INPUT_FILE],
        "rows": len(rows_in),
        "first": rows_in[0][0],
        "last": rows_in[-1][0],
        "source_sha256": doc["source_sha256"],
    }
    started = {"id": run["id"], "lock": snap["lid"], "at": run["created_at"]}
    for ok, what in (  # 쓰기 형식 바이트로(형식까지)
        (dumps(lk["seal"]) == dumps(rc["seal"]), "봉인 판이 잠금과 다름"),
        (
            dumps(lk["input"]) == dumps(inp),
            "잠금의 입력 사본 칸(행 수 · 첫날 · 끝날 · 원본 해시)이 사본과 다름",
        ),
        (
            _started(fs, snap["lid"]) == dumps(started),
            "실행 시작 표지가 실행 기록과 다름",
        ),
    ):
        n[0] += 1
        if not ok:
            bad.append(what)
    names = set(_ls(fs, f"locks/{snap['lid']}/run"))
    n[0] += 1
    if names != RUN_DIR_FILES:
        bad.append(f"실행 폴더 파일 목록 다름 {sorted(names ^ RUN_DIR_FILES)}")
    _archive(fs, snap, bad, n)
    _cmp(
        lk["counts"],
        RR.RS.loads(dumps(rc["counts"])),
        "분모(lock.counts · 독립 셈)",
        bad,
        n,
    )
    rows = RR.load(snap, "rows.json")
    report = RR.load(snap, "report.json")
    sh = shapes(rows, report)
    n[0] += 1
    bad += sh
    rc["notes"] = VS.reconcile(rows, rc)
    _cmp(rows, RR.RS.loads(dumps(rc["rows"])), "rows", bad, n)
    _fixed_target(rows, lk, bad, n)
    if (
        dumps(report.get("counts")) != dumps(lk["counts"])
        or report.get("w_fix") != lk["counts"]["prep"]["w_fix"]
    ):
        bad.append("보고의 분모 · 고정 비중이 잠금과 다름")
    want = {
        "schema": SCHEMA["report"],
        "lock": snap["lid"],
        "run": run["id"],
        "created_at": run["created_at"],
        "note": PRICE_NOTE,
        "availability": AVAILABILITY,
        "adoption": ADOPTION,
        "counts": rc["counts"],
        "w_fix": rc["counts"]["prep"]["w_fix"],
        **rc["report"],
    }
    k = len(bad)
    _cmp(report, RR.RS.loads(dumps(want)), "report", bad, n)
    if any(".conds." in b or b.startswith("report.judge") for b in bad[k:]):
        bad.append(
            "경계 차이: 기준 충족 여부 · 판정이 실행과 검산에서 갈림(값은 허용차 안일 수 있음) — 확인 필요"
        )
    if len(bad) > k or sh:
        bad.append("report.md: report.json 이 맞지 않아 보고 글은 대조하지 않음")
        return n[0], bad, checked
    md = snap["raw"]["report.md"]
    text = report_text(report)
    n[0] += 1
    if md != text.encode("utf-8"):
        got, mine = md.decode("utf-8", "replace").splitlines(), text.splitlines()
        at = next(
            (i for i, (a, b) in enumerate(zip(got, mine)) if a != b),
            min(len(got), len(mine)),
        )
        bad.append(f"report.md: {at + 1}번째 줄부터 검산 쪽 보고 글과 다름")
    return n[0], bad, checked


def verify(
    cfg: Config,
    now: datetime,
    got: Optional[dict] = None,
    anchors: Optional[dict] = None,
) -> dict[str, Any]:
    """마지막 잠금의 OK 실행을 잠긴 입력 사본 기반 독립 재계산과 대조 → verify/<id>.json(MATCH · MISMATCH).

    파일 시스템 오류(잠금 파일 · 검산 기록 폴더 등)는 확인 필요로 바꾼다(반박 검토 r2-7)."""
    try:
        return _verify(cfg, now, got, ANCHORS if anchors is None else anchors)
    except CheckRequired:
        raise
    except OSError as e:
        raise CheckRequired(
            f"검산 파일 시스템 오류({type(e).__name__}: {e})"[:300]
        ) from e


def _verify(
    cfg: Config, now: datetime, got: Optional[dict], anchors: dict
) -> dict[str, Any]:
    with run_lock(cfg.root) as root:
        fs = RR.DiskFS(root)
        lid, _, _ = RR.latest_lock_raw(fs)
        snap = RR.snapshot(fs, lid)
        inside(root, root / "verify", make=True)
        if not os.access(root / "verify", os.W_OK):  # 재계산 전에 기록할 수 있는지
            raise CheckRequired("검산 기록 폴더에 쓸 수 없음")
        rc = got if got is not None else VS.recompute(cfg, snap["raw"][INPUT_FILE])
        try:
            n, bad, state = _compare(fs, snap, cfg, rc, anchors)
        except Exception as e:  # noqa: BLE001 — 대조 중 어떤 예외든 어긋남으로 남김
            n, bad, state = (
                0,
                [f"대조 중 모양 오류({type(e).__name__}: {e})"[:200]],
                "unknown",
            )
        vid = RR.next_id(fs, "verify", now)
        rec = {
            "schema": SCHEMA["verify"],
            "id": vid,
            "created_at": now.isoformat(),
            "lock": lid,
            "run": snap["run"]["id"],
            "status": "MATCH" if not bad else "MISMATCH",
            "checked": n,
            "mismatches": bad[:200],
            "files": dict(snap["sha"]),
            "code": {
                rel: RR.sha((Path(cfg.repo) / rel).read_bytes()) for rel in VERIFY_CODE
            },
            "source_checked": state == "checked",
            "notes": list(rc.get("notes", []))[:200],
        }
        RR.write_record(root, "verify", rec, RR.verify_shape(rec, vid))
        return rec
