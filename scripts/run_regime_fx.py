"""POC8-02 원/달러 흐름에 따른 진입 비교 — 연구 CLI(PLAN V1 · 설계자 PLAN 판정 2026-12-11).

```text
count    입력 해시 · 형식 · 부호 · 확정 분모 · POC8-01 공표 요약 대조(환율 조건별 성과는 열지 않음)
run      공식 1회 — 기록 폴더 잠금(기다리지 않음) 안에서만: 실행 폴더가 하나라도 있으면 멈춤 →
         입력을 한 번씩 읽어 확인한 바이트의 비공개 사본으로 계산 → 설정 먼저 → 주별 행 · 집계 ·
         결과 첫 장 · 보고서 · 파일 해시(설정을 쓴 뒤 실패 = 실행 폴더 밖 attempts.jsonl)
verify   공식 산출물 4개 · run.json 을 한 번씩 읽은 바이트로 확인 · 해석 → 독립 다시 계산(fx_verify)과
         모든 칸 대조(JSON 종류까지) · 결과 첫 장 · 보고서 = 독립 수치로 다시 그린 글과 같아야 함 · 설정 대조
         검산 1회 = 기록 1개(실행 폴더 밖 verify_<id>.json · MATCH · MISMATCH · CHECK_REQUIRED 어느 쪽이든 ·
         MATCH 아니면 종료 코드 2 · 기록 폴더 자체가 없을 때만 기록 없음)
```
마지막 줄 = `RESULT {json}` · 종료 코드 0 = 됨 · 2 = 확인 필요(입력 확인 실패 · 불일치 · 그 밖의 예외)
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
import traceback
from collections import Counter
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from app.market_context_value import market_inputs as MI  # noqa: E402
from app.ml_evidence import store  # noqa: E402
from app.regime_compare import fx_entry as FX  # noqa: E402
from app.regime_compare import fx_verify as FV  # noqa: E402
from app.regime_compare.protocol import CheckRequired as RCCheck  # noqa: E402
from app.weekly_selection.data import CheckRequired  # noqa: E402

ROOT = Path("state/ml/research/poc8_02")
LOCK = ".run.lock"  # 기록 폴더 잠금 파일(폴더 아님 · 실행 폴더 세기에 안 들어감)
CODE = (
    "app/regime_compare/fx_entry.py",
    "app/regime_compare/fx_verify.py",
    "scripts/run_regime_fx.py",
    "app/market_context_value/market_inputs.py",
)
SAMPLES = ("2021-01-08", "2023-10-27", "2026-08-21")  # PLAN §2 손계산 대조 판단일
OUT = ("config.json", "rows_fx.json", "result.json", "report.md")
POC8_01_FILES = ("run.json", "rows.json", "report.json")
MI_FILES = (
    (MI.FLOW_RUN, MI.FLOW_DATES_FILE),
    (MI.FLOW_RUN, MI.FLOW_FILE),
    (MI.MACRO_RUN, MI.MACRO_FILE),
)
HEX64 = re.compile(r"^[0-9a-f]{64}$")


def _dump(obj: Any) -> bytes:
    text = json.dumps(obj, ensure_ascii=False, indent=1, allow_nan=False)
    return (text + "\n").encode("utf-8")


def _put(path: Path, data: bytes) -> str:
    with open(path, "xb") as fh:  # 덮어쓰기 없음
        fh.write(data)
    return store.sha256_bytes(data)


def snapshot(rows_base: Path, macro_base: Path, tmp: Path) -> tuple[Path, Path]:
    """원본마다 한 번 읽어 고정 해시 확인 → 그 바이트를 비공개 사본으로(로더는 사본만 읽음 · r1 F3)."""
    b8, b6 = tmp / "poc8_01", tmp / "poc6_19"
    b8.mkdir()
    for n in POC8_01_FILES:
        _put(b8 / n, FV.pinned_bytes(Path(rows_base) / n, FX.SHA[n]))
    for run, rel in MI_FILES:
        dst = b6 / run / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        _put(dst, FV.pinned_bytes(Path(macro_base) / run / rel, MI.SHA[rel]))
    return b8, b6


def prepare(rows_base: Path, macro_base: Path) -> tuple[list[dict], dict, MI.Sources]:
    """입력 해시 · 형식 · 부호 · 확정 분모 · 공표 요약 대조 — 실패 = 입력 확인 필요."""
    with tempfile.TemporaryDirectory(prefix="poc8_02_inputs_") as tmp:
        b8, b6 = snapshot(rows_base, macro_base, Path(tmp))
        rows = FX.load_rows(b8)
        report = FX.load_report(b8)
        src = MI.load_sources(b6)
    w = FX.join(rows, FX.fx_values(rows, src))
    c = FX.counts(w)
    FX.check_counts(c)
    bad = FX.reconcile(rows, report)
    if bad:
        raise CheckRequired(f"입력 확인 필요: POC8-01 공표 요약과 다름 {bad}")
    return w, c, src


def count(rows_base: Path, macro_base: Path) -> dict[str, Any]:
    w, c, src = prepare(rows_base, macro_base)
    by = {r["j"]: r for r in w}
    samples = []
    for j in SAMPLES:
        f = by[j]["fx"]
        ev = f["evidence"]
        samples.append(
            {
                "j": j,
                "value": f["value"],
                "sign": by[j]["sign"],
                "latest": ev["latest"][:2],
                "base": ev["base"][:2],
            }
        )
    return {
        "status": "OK",
        "weeks": len(w),
        "counts": c,
        "expected": "MATCH",
        "poc8_01_summary": "MATCH",
        "lag_days": dict(sorted(Counter(r["fx"]["lag_days"] for r in w).items())),
        "samples": samples,
        "inputs": dict(sorted(src.files.items())),
    }


def _rows_out(w: list[dict]) -> list[dict]:
    keep = (
        "j",
        "regime",
        "case",
        "period",
        "sign",
        "fx",
        "now",
        "wait",
        "trend",
        "diff",
    )
    return [{k: r[k] for k in keep} for r in w]


def _inputs(rows_base: Path) -> dict[str, Any]:
    mi = {f"{run}/{rel}": MI.SHA[rel] for run, rel in MI_FILES}
    return {"poc8_01_run": str(rows_base), **FX.SHA, "market_inputs": mi}


def _attempt(root: Path, rid: str, stage: str, err: BaseException) -> None:
    line = {
        "at": store.iso(store.utc_now()),
        "run": rid,
        "stage": stage,
        "error": f"{type(err).__name__}: {err}",
        "present": sorted(p.name for p in (root / rid).iterdir()),
    }
    with open(root / "attempts.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps(line, ensure_ascii=False) + "\n")


def _dirs(root: Path) -> list[Path]:
    return sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []


def run(
    root: Path, rows_base: Path, macro_base: Path, now=store.utc_now
) -> dict[str, Any]:
    root.mkdir(parents=True, exist_ok=True)
    # 검사 · 폴더 만들기 · 쓰기를 한 잠금 안에(r1 F1)
    with store.file_lock(root / LOCK) as got:
        if not got:
            raise CheckRequired("다른 실행이 진행 중 — 입력을 읽지 않고 멈춤")
        old = [p.name for p in _dirs(root)]
        if old:
            raise CheckRequired(f"공식 실행이 이미 있음(1회 한정): {old}")
        return _run_locked(root, rows_base, macro_base, now)


def _run_locked(root: Path, rows_base: Path, macro_base: Path, now) -> dict[str, Any]:
    w, c, src = prepare(rows_base, macro_base)
    rid = store.new_run_id(now())
    d = root / rid
    d.mkdir()
    cfg = {
        "schema": "poc8_02_config_v1",
        "run": rid,
        "created_at": store.iso(now()),
        "rules": FX.rules(),
        "inputs": {**_inputs(rows_base), "market_inputs": src.files},
        "code": {p: store.sha256_file(REPO / p) for p in CODE},
        "counts": c,
    }
    files = {"config.json": _put(d / "config.json", _dump(cfg))}
    stage = "compute"
    try:
        res = FX.compute(w)
        fp = FX.first_page(res)
        stage = "write"
        rows_doc = {"schema": "poc8_02_rows_v1", "run": rid, "rows": _rows_out(w)}
        files["rows_fx.json"] = _put(d / "rows_fx.json", _dump(rows_doc))
        body = {"schema": "poc8_02_result_v1", "run": rid, **res, "first_page": fp}
        files["result.json"] = _put(d / "result.json", _dump(body))
        files["report.md"] = _put(
            d / "report.md", FX.report_md(res, fp).encode("utf-8")
        )
        meta = {"schema": "poc8_02_run_v1", "id": rid, "status": "OK", "files": files}
        _put(d / "run.json", _dump(meta))
    except BaseException as e:
        _attempt(root, rid, stage, e)
        raise
    return {"status": "OK", "run": rid, "judgment": res["judgment"], "first_page": fp}


def _the_run(root: Path) -> tuple[Path, dict[str, bytes]]:
    """실행 폴더 하나 · run.json · 산출물 4개를 각각 한 번 읽은 바이트로 확인해 돌려준다(r1 F3)."""
    dirs = _dirs(root)
    if len(dirs) != 1:
        raise CheckRequired(f"공식 실행 폴더가 하나가 아님: {[p.name for p in dirs]}")
    d = dirs[0]
    if not (d / "run.json").is_file():
        raise CheckRequired(f"공식 실행 기록 없음(run.json): {d.name}")
    raw = (d / "run.json").read_bytes()
    want = {"schema": "poc8_02_run_v1", "id": d.name, "status": "OK"}
    try:
        meta = FV.strict_json(raw)
        files = meta["files"]
        bad = FV.diff_tree(meta, {**want, "files": files}, "run")
        if bad or not isinstance(files, dict) or set(files) != set(OUT):
            raise CheckRequired(f"공식 실행 기록 이상(run.json): {bad}")
        got = {"run.json": raw}
        for n in OUT:
            got[n] = FV.pinned_bytes(d / n, files[n])
    except (FV.VerifyStop, KeyError, TypeError) as e:
        raise CheckRequired(f"공식 실행 기록 확인 필요: {type(e).__name__}: {e}") from e
    return d, got


def _counts(mine: dict) -> dict:
    """독립 다시 계산의 표에서 낸 분모(상승 · 하락 · 변화 없음 · 미확보)."""
    t = mine["table"]
    return {
        g: {
            p: {
                "up": t[g][p]["up"]["weeks"],
                "down": t[g][p]["down"]["weeks"],
                "zero": t[g][p]["zero"],
                "missing": t[g][p]["missing"],
            }
            for p in FX.PERIODS
        }
        for g in FX.REGIMES
    }


def _config_problems(cfg: Any, rid: str, mine: dict, rows_base: Path) -> list[str]:
    """설정 전체 — 형식 · 실행 · 시각 형식 · 고정 규칙 · 고정 입력 해시 · 독립 분모 · 코드 해시 칸."""
    keys = {"schema", "run", "created_at", "rules", "inputs", "code", "counts"}
    if not isinstance(cfg, dict) or set(cfg) != keys:
        return ["config 칸 다름"]
    bad: list[str] = []
    try:
        store.parse_iso(cfg["created_at"])
    except ValueError:
        bad.append("config.created_at 형식")
    want = {
        "schema": "poc8_02_config_v1",
        "run": rid,
        "created_at": cfg["created_at"],
        "rules": json.loads(_dump(FX.rules())),
        "inputs": _inputs(rows_base),
        "code": cfg["code"],
        "counts": _counts(mine),
    }
    bad += FV.diff_tree(cfg, want, "config")
    if (FX.SHA["rows.json"], FX.SHA["macro.csv"]) != (FV.ROWS_SHA, FV.MACRO_SHA):
        bad.append("고정 입력 해시가 계산 · 검산 쪽에서 다름")
    if (FX.TIE, FX.SPLIT, FX.THIN) != (FV.TIE, FV.SPLIT, FV.THIN):
        bad.append("고정 규칙(동률 폭 · 기간 경계 · 얇은 칸)이 계산 · 검산 쪽에서 다름")
    code = cfg["code"]
    if not isinstance(code, dict) or set(code) != set(CODE):
        bad.append("config.code 칸 다름")
    elif not all(isinstance(h, str) and HEX64.match(h) for h in code.values()):
        bad.append("config.code 해시 형식")
    return bad


def _compare(root: Path, rows_base: Path, macro_base: Path, rec: dict) -> None:
    """대조 본체 — 끝까지 가야만 rec 의 상태를 MATCH · MISMATCH 로 정한다(중간 실패 = 예외)."""
    d, got = _the_run(root)
    rec["run"] = d.name
    rec["files"] = {n: store.sha256_bytes(b) for n, b in got.items()}
    docs = {n: FV.strict_json(got[n]) for n in OUT if n.endswith(".json")}
    macro = Path(macro_base) / MI.MACRO_RUN / MI.MACRO_FILE
    mine = FV.recompute(Path(rows_base) / "rows.json", macro)
    rec["weeks"], rec["judgment"] = len(mine["rows"]), mine["judgment"]
    fp = FX.first_page(mine)  # 공식 서식 함수 · 독립 수치(r1 F2)
    bad = FV.compare_rows(docs["rows_fx.json"], mine, d.name)
    bad += FV.compare_result(docs["result.json"], mine, d.name, json.loads(_dump(fp)))
    if got["report.md"] != FX.report_md(mine, fp).encode("utf-8"):
        bad.append("report.md 가 독립 수치로 다시 그린 글과 다름")
    bad += _config_problems(docs["config.json"], d.name, mine, rows_base)
    rec["problems"] = bad
    rec["status"] = "MISMATCH" if bad else "MATCH"


def verify(root: Path, rows_base: Path, macro_base: Path) -> dict[str, Any]:
    """검산 1회 = 기록 1개(실행 폴더 밖 · 새 이름) — 결과가 어느 쪽이든 남긴다(r2 F4)."""
    vid = store.new_run_id(store.utc_now())
    rec: dict[str, Any] = {
        "schema": "poc8_02_verify_v2",
        "id": vid,
        "status": "CHECK_REQUIRED",
        "run": None,
        "weeks": None,
        "files": {},
        "problems": [],
        "error": None,
        "judgment": None,
    }
    try:  # 대조 전 · 중 어떤 실패든 기록을 남기고 확인 필요
        _compare(Path(root), rows_base, macro_base, rec)
    except Exception as e:  # noqa: BLE001
        err = FV._short(f"{type(e).__name__}: {e}", 300)
        rec.update(status="CHECK_REQUIRED", problems=[], error=err)
    rec["at"] = store.iso(store.utc_now())
    where = "기록 없음(기록 폴더 없음)"
    if Path(root).is_dir():
        _put(Path(root) / f"verify_{vid}.json", _dump(rec))
        where = f"기록 verify_{vid}.json"
    if rec["status"] == "MISMATCH":
        bad = rec["problems"]
        raise CheckRequired(f"독립 검산 불일치 {len(bad)}곳: {bad[:5]} · {where}")
    if rec["status"] != "MATCH":
        raise CheckRequired(f"독립 검산 확인 필요: {rec['error']} · {where}")
    return rec


def _check_required(why: str) -> int:
    print(
        "RESULT "
        + json.dumps({"status": "CHECK_REQUIRED", "error": why}, ensure_ascii=False)
    )
    return 2


def main(
    argv: list[str] | None = None,
    root: Path = ROOT,
    rows_base: Path = FX.POC8_01_RUN,
    macro_base: Path = MI.RESEARCH,
) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=("count", "run", "verify"))
    a = ap.parse_args(argv)
    try:
        if a.cmd == "count":
            out = count(rows_base, macro_base)
            text = f"분모 · 공표 요약 대조 MATCH · {out['weeks']}주 · 경과일 {out['lag_days']}"
        elif a.cmd == "run":
            out = run(root, rows_base, macro_base)
            text = f"공식 실행 {out['run']} · {out['first_page']['headline']}"
        else:
            out = verify(root, rows_base, macro_base)
            text = f"독립 검산 {out['status']} · {out['run']} · {out['weeks']}주 · 기록 {out['id']}"
    except (CheckRequired, RCCheck, FV.VerifyStop) as e:
        return _check_required(str(e))
    except Exception as e:  # noqa: BLE001 — 어떤 실패든 RESULT 줄 + 종료 코드 2
        traceback.print_exc()
        return _check_required(f"{type(e).__name__}: {e}")
    print(text)
    print("RESULT " + json.dumps(out, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
