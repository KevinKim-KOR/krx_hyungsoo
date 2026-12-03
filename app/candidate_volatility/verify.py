"""독립 검산 대조 — 다른 길(verify_calc)로 다시 계산해 실행 결과를 빠짐없이 대조(PLAN §4 · §2-6 · AC4).

```text
한 판      records.snapshot(잠금 · 실행 · 주 기록 · 결과 셋을 한 번씩 읽은 바이트)
대조       잠금 설정 = 지금 설정 · 봉인 · 분모(독립 셈 · 쓰기 형식 바이트로 형식까지) · 주 기록 바이트 · 시작 표지
           · 보관 코드(목록 칸 · 잠금 · 실행 · 시각 · 파일 집합 · 폴더 실제 파일 · 파일 해시 · 잠금 코드 해시)
           · 실행 폴더 파일 목록(빠짐 · 더함) · rows.json 전체 · report.json 전체(손 계산 사례 worked 포함)
           · report.md = 검증된 report.json 을 이 모듈의 글 함수(실행 쪽 report.py 를 부르지 않음)로 쓴 글과 바이트 같음
비교 규칙  같은 모양 · 같은 형식(참거짓 · 정수 · 소수가 다르면 어긋남) · 소수 1e-12 · 목록 순서 그대로
기록       verify/<id>.json(MATCH · MISMATCH · 근거 파일 해시) — 대조 중 예외 = 어긋남으로 남김
           한 판 읽기(형식 · 해시 연결) 실패 · 재계산 실패 = 확인 필요(기록 없음 · 명령 종료 코드 2 · POC7-07 F5 와 같음)
```
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Optional

from app.candidate_compare.flow import run_lock
from app.candidate_scoring import records as RS
from app.candidate_volatility import records as RR
from app.candidate_volatility import verify_calc as VC
from app.candidate_volatility.protocol import (
    ARCHIVE_EXTRA,
    CODE_FILES,
    OFFICIAL,
    PRICE_NOTE,
    SCHEMA,
    Config,
    recipe,
)
from app.entry_timing.protocol import dumps

TOL = 1e-12
SHAPE_ERRORS = (Exception,)
RUN_DIR_FILES = {"started.json", "run.json", *RR.RUN_FILES}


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
        if not math.isclose(a, b, rel_tol=0.0, abs_tol=TOL):
            bad.append(f"{path}: {a} ≠ {b}")
        return
    if a != b:
        bad.append(f"{path}: {a!r} ≠ {b!r}")


# ── 보고 글(검산 쪽에서 따로 씀) ────────────────────────────────────────────

_RANGES = (("high", "많이 오른 범위"), ("small", "소폭 오른 범위"))
_SPANS = {"explore": "탐색 구간(2014 ~ 2020)", "confirm": "확인 구간"}
_KEYS = (
    ("base", "기본 결측 · 20bp"),
    ("alt", "대안 결측 · 20bp"),
    ("cost0", "기본 결측 · 0bp"),
    ("cost40", "기본 결측 · 40bp"),
)


def _p(v: Optional[float]) -> str:
    if v is None:
        return "—"
    return "{:+.3f}%p".format(v * 100)


def _rows(g: dict, judged: bool) -> list[str]:
    cols = ["결측 · 비용", "공통 유효 주", "변경 주", "수익 차이 d", "95% 구간"]
    cols += ["하락폭 개선 g", "95% 구간"] + (["판정"] if judged else [])
    out = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for key, label in _KEYS:
        s = g["summary"][key]
        cell = [
            label,
            "{}/{}".format(s["common"], s["scheduled"]),
            str(s["changed"]),
            _p(s["d"]),
            _p(s["d_ci"]["lo"]) + " ~ " + _p(s["d_ci"]["hi"]),
            _p(s["g"]),
            _p(s["g_ci"]["lo"]) + " ~ " + _p(s["g_ci"]["hi"]),
        ]
        if judged:
            cell.append(g["judge"][key]["label"] if key in ("base", "alt") else "—")
        out.append("| " + " | ".join(cell) + " |")
    return out


def _md(rep: dict[str, Any]) -> str:
    out = [
        "# POC7-09 변동성 반영 · 공식 실행 보고",
        "",
        "- 잠금 `{}` · 실행 `{}`".format(rep["lock"], rep["run"]),
        "- 가격 기준: " + rep["note"],
        "- 손 계산 사례 규칙: " + rep["worked"]["rule"],
        "",
    ]
    for r, label in _RANGES:
        g = rep["spans"][rep["official"]][r]
        j, p, t = g["judge"], g["pairs"], g["turnover"]
        tb = "—" if t["base"] is None else "{:.3f}".format(t["base"])
        tv = "—" if t["vol"] is None else "{:.3f}".format(t["vol"])
        out.append("## {} — {}".format(label, j["label"]))
        out.append("")
        out.append("- 판정 사유: " + (" · ".join(j["why"]) or "—"))
        out.append(
            "- 짝(선정 시점): 짝 가능 {}/{}자리 · 자료 충족 {} · 교체 {}자리 · 교체 주 {}/{}".format(
                p["paired"],
                p["slots"],
                p["enough"],
                p["swaps"],
                p["swap_weeks"],
                p["weeks"],
            )
        )
        out.append(
            "- 무거래로 날짜가 줄어든 짝 {} · 그중 자료 미달 {} · 교체 {}".format(
                p["no_trade_cut"], p["no_trade_cut_short"], p["no_trade_cut_swaps"]
            )
        )
        out.append("")
        out += _rows(g, True)
        out.append("")
        out.append(
            "- 교체(주당 빠진 종목 수): 기존 {} · 변동성 반영 {} · 교체 비용 근사 {}/주(참고)".format(
                tb, tv, _p(t["cost_approx"])
            )
        )
        out.append("")
    for span in rep["spans"]:
        if span == rep["official"]:
            continue
        name = _SPANS[span] if span in _SPANS else span
        out += ["## 참고 — {}(같은 규칙 · 판정 없음)".format(name), ""]
        for r, label in _RANGES:
            out += ["### " + label, ""] + _rows(rep["spans"][span][r], False) + [""]
    return "\n".join(out) + "\n"


# ── 대조 ───────────────────────────────────────────────────────────────────


ARCHIVE_KEYS = {"schema", "lock", "run", "created_at", "files"}


def _walk(fs: Any, rel: str) -> list[str]:
    """보관 폴더 아래 실제 파일 경로 전부(폴더 아래로 · 링크 · 그 밖 종류 = 그대로 이름만)."""
    out = []
    for name in fs.names(rel):
        sub = f"{rel}/{name}"
        out += _walk(fs, sub) if fs.kind(sub) == "dir" else [sub]
    return out


def _archive(fs: Any, snap: dict, bad: list[str], n: list[int]) -> None:
    """실행 당시 코드 보관 — 목록 칸 · 잠금 · 실행 · 시각 · 파일 집합(잠금 대상 + 기록 · 글 · 명령) · 폴더 실제 파일 ·
    파일 해시 · 잠금 코드 해시(검토 REC-2 · VP-1)."""
    lid, run = snap["lid"], snap["run"]
    base = f"code_archive/{lid}/files"
    n[0] += 5
    try:
        raw, man = RR.record(fs, f"code_archive/{lid}/manifest.json")
    except SHAPE_ERRORS as e:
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
    if set(man) != ARCHIVE_KEYS or any(man.get(k) != v for k, v in want.items()):
        bad.append("보관 코드 목록의 칸 · 잠금 · 실행 · 시각이 맞지 않음")
    files = man.get("files") if isinstance(man.get("files"), dict) else {}
    need = set(CODE_FILES) | set(ARCHIVE_EXTRA)
    if set(files) != need:
        bad.append(f"보관 코드 파일 목록 다름 {sorted(set(files) ^ need)[:5]}")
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
        except SHAPE_ERRORS:
            bad.append(f"보관 코드 파일 없음: {rel}")


def _started(fs: Any, lid: str) -> Optional[bytes]:
    try:
        return fs.read(f"locks/{lid}/run/started.json")
    except OSError:
        return None


def _compare(fs: Any, snap: dict, cfg: Config, rc: dict) -> tuple[int, list[str]]:
    bad: list[str] = []
    n = [0]
    lk, run = snap["lock"], snap["run"]
    started = {"id": run["id"], "lock": snap["lid"], "at": run["created_at"]}
    for ok, what in (  # 쓰기 형식 바이트로(형식까지 · 참거짓 ↔ 정수 ↔ 소수 · 검토 B1)
        (dumps(lk["recipe"]) == dumps(recipe(cfg)), "검산 설정이 잠금 설정과 다름"),
        (dumps(lk["seal"]) == dumps(rc["seal"]), "봉인 판이 잠금과 다름"),
        (dumps(lk["counts"]) == dumps(rc["counts"]), "분모(독립 셈)가 잠금과 다름"),
        (dumps(rc["weeks"]) == snap["raw"]["weeks.json"], "주 기록이 잠금과 다름"),
        (
            _started(fs, snap["lid"]) == dumps(started),
            "실행 시작 표지가 실행 기록과 다름",
        ),
    ):
        n[0] += 1
        if not ok:
            bad.append(what)
    names = set(fs.names(f"locks/{snap['lid']}/run"))
    n[0] += 1
    if names != RUN_DIR_FILES:
        bad.append(f"실행 폴더 파일 목록 다름 {sorted(names ^ RUN_DIR_FILES)}")
    _archive(fs, snap, bad, n)
    _cmp(RR.load(snap, "rows.json"), RS.loads(dumps(rc["rows"])), "rows", bad, n)
    want = {
        "schema": SCHEMA["report"],
        "lock": snap["lid"],
        "run": run["id"],
        "created_at": run["created_at"],
        "note": PRICE_NOTE,
        "official": OFFICIAL,
        "spans": rc["spans"],
        "worked": rc["worked"],
    }
    k = len(bad)
    report = RR.load(snap, "report.json")
    _cmp(report, RS.loads(dumps(want)), "report", bad, n)
    if len(bad) > k:
        bad.append("report.md: report.json 이 맞지 않아 보고 글은 대조하지 않음")
        return n[0], bad
    md = snap["raw"]["report.md"]
    text = _md(report)
    n[0] += 1
    if md != text.encode("utf-8"):
        got, mine = md.decode("utf-8", "replace").splitlines(), text.splitlines()
        at = next(
            (i for i, (a, b) in enumerate(zip(got, mine)) if a != b),
            min(len(got), len(mine)),
        )
        bad.append(f"report.md: {at + 1}번째 줄부터 검산 쪽 보고 글과 다름")
    return n[0], bad


def verify(cfg: Config, now: datetime, got: Optional[dict] = None) -> dict[str, Any]:
    """마지막 잠금의 OK 실행을 독립 재계산과 대조 → verify/<id>.json(MATCH · MISMATCH)."""
    with run_lock(cfg.root) as root:
        fs = RR.DiskFS(root)
        lid, _ = RR.latest_lock(fs)
        snap = RR.snapshot(fs, lid)
        rc = got if got is not None else VC.recompute(cfg)
        try:
            n, bad = _compare(fs, snap, cfg, rc)
        except SHAPE_ERRORS as e:
            n, bad = 0, [f"대조 중 모양 오류({type(e).__name__}: {e})"[:200]]
        vid = RS.next_id(fs, "verify", now)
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
        }
        RR.write_record(root, "verify", rec, RR.verify_shape(rec, vid))
        return rec
