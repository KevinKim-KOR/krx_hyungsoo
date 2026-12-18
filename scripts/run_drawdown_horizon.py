"""POC8-06 보완 집계(5 · 10 · 15 · 20거래일) — 기록 · 독립 대조 CLI(설계 AC5 V3 §4 · PLAN §16).

```text
build   출처 공식 실행 확인(check 의 출처 칸과 같은 조건 · `horizon.source` · 어긋나면 계산 · 기록 0) → 같은 봉인 입력 ·
        판단일 · 거래 규칙으로 기간별 경로 →
        20일 판단일마다 · 집계마다 공식 기록과 대조 → 보완 기록 1개(공식 실행 폴더 밖 · MATCH 일 때만 값)
check   독립 대조 — 기록 칸 전부(`_fields` 칸별 근거) · 출처 = 고정 공식 기록 사슬(실행 고정값 → run.json →
        산출물 해시 · 화면 연구판 참조 · 검산 기록 증명 파일) · 검산 쪽 다시 계산(verify_calc · verify_outcome 위) ·
        기록 값 전부 · 20일 = 공식 결과 · 대기 5일 0% → 대조 기록 1개(보완 기록 폴더 밖)
```
자료 위치 = 실행한 폴더(main 작업본) · 코드 위치 = 이 파일의 저장소(격리 작업본).
마지막 줄 = `RESULT {json}` · 종료 코드 0 = 됨 · 2 = 확인 필요
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from app.drawdown_entry import horizon as H  # noqa: E402
from app.drawdown_entry import horizon_check as HC  # noqa: E402
from app.drawdown_entry import protocol as P  # noqa: E402
from app.drawdown_entry import records as RC  # noqa: E402
from app.drawdown_entry import verify_calc as VC  # noqa: E402
from app.ml_evidence import store  # noqa: E402

CheckRequired = P.CheckRequired


def _out_root(base: Path) -> Path:
    top = Path(os.path.abspath(Path(base) / H.ROOT))
    if top.is_symlink() or (top.exists() and not top.is_dir()):
        raise CheckRequired("보완 기록 폴더가 연결이거나 폴더가 아님")
    top.mkdir(exist_ok=True)
    return top


def build(base: Path) -> dict[str, Any]:
    now = store.utc_now()
    hid = store.new_run_id(now)
    body = H.build(base, Path(base) / P.ROOT, REPO, now)
    rec = {
        "schema": body.pop("schema"),
        "id": hid,
        "created_at": store.iso(now),
        **body,
    }
    d = _out_root(base) / hid
    d.mkdir()
    sha = RC.put(d / "horizon.json", RC.dump(rec))
    st = rec["reconcile"]
    if st["status"] != "MATCH":
        raise CheckRequired(
            f"20일 대조 불일치 {len(st['problems'])}곳: {st['problems'][:5]} · 값 없이 기록 {hid}"
        )
    n = {s: [rec["events"][s]["n"], rec["ledger"][s]["n"]] for s in P.SITS}
    return {
        "status": "OK",
        "id": hid,
        "sha256": sha,
        "samples": n,
        **{k: st[k] for k in ("days", "ledger_days")},
    }


# 보완 기록 칸 전부 — 칸마다 '무엇으로 믿나'(_fields): 머리 = 상수 · ID · 시각 = 기록 ID · 출처 검산 시각 · 대조 시작 /
# 출처 = 고정 공식 기록 사슬 · 입력 = 공식 설정 + 연구 고정값 + 독립 봉인 / 코드 = 지금 저장소 파일 해시 + 공식 설정 /
# 기간 = 상수 · 대조 = 공식 days.json · 검산 기록 건수 · 값 = 독립 다시 계산(HC)
KEYS = {"schema", "id", "created_at", "kind", "source", "inputs", "code", "horizons"}
KEYS |= {"reconcile", "events", "ledger"}


def _official(base: Path) -> dict[str, Any]:
    """출처 공식 기록 — 읽는 곳 한 곳(RC.the_run: run.json 꼴 · 산출물 4개 = run.json 해시 · 보통 파일) 뒤
    실행 고정값 · 화면 연구판 참조 · 검산 기록(MATCH · 문제 0 · 오류 없음 · 증명 파일 = 지금 run.json 사슬)."""
    root = Path(base) / P.ROOT
    d, got = RC.the_run(root)
    run_sha = store.sha256_bytes(got["run.json"])
    files = RC.strict(got["run.json"])["files"]
    ref, bad = P.SCREEN_REF, []
    if (d.name, run_sha) != (P.RUN_ANCHOR["run"], P.RUN_ANCHOR["run_json_sha256"]):
        bad.append("출처 run.json ≠ 실행 고정값")
    if (ref["run"], ref["result_sha256"]) != (d.name, files["result.json"]):
        bad.append("출처 result.json ≠ 화면 연구판 참조")
    vp = root / ref["verify"]
    vb = vp.read_bytes() if RC.plain(vp, root) else b""
    vr = RC.strict(vb) if store.sha256_bytes(vb) == ref["verify_sha256"] else None
    if vr is None:
        bad.append("출처 검산 기록 해시")
    # 칸 묶음이 아니면 아래 칸 대조에서 'MATCH 아님'
    vr = vr if isinstance(vr, dict) else {}
    want = {"schema": P.SCHEMA["verify"], "status": "MATCH", "run": d.name}
    want.update(problems=[], error=None, files={"run.json": run_sha, **files})
    if any(not _same(vr.get(k), v) for k, v in want.items()):
        bad.append("출처 검산 MATCH 아님")
    link = {"run": d.name, "run_json_sha256": run_sha}
    link.update(config_sha256=files["config.json"], days_sha256=files["days.json"])
    link.update(result_sha256=files["result.json"], verify=ref["verify"])
    link["verify_sha256"] = ref["verify_sha256"]
    out = {n: RC.strict(got[n]) for n in ("config.json", "days.json", "result.json")}
    return {**out, "link": link, "vr": vr, "bad": bad}


def _when(text: Any) -> Optional[datetime]:
    try:
        return store.parse_iso(text)
    except (ValueError, TypeError):
        return None


def _same(a: Any, b: Any) -> bool:
    """자료형까지 같은지(303 ≠ 303.0 · true ≠ 1) — 칸 순서는 보지 않음."""
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def _fields(doc: dict, hid: str, off: dict, seal: Any, started: datetime) -> list:
    """머리 · 시각 · 출처 · 입력 · 코드 · 기간 · 대조 칸(값 칸은 HC.diff)."""
    bad = [] if set(doc) == KEYS else ["기록 칸 목록"]
    if (doc.get("schema"), doc.get("id"), doc.get("kind")) != (
        H.SCHEMA["horizon"],
        hid,
        H.KIND,
    ):
        bad.append("기록 머리")
    t, va = _when(doc.get("created_at")), _when(off["vr"].get("at"))
    if t is None or f"{t:%Y%m%dT%H%M%SZ}" != hid[:16]:
        bad.append("기록 시각 ≠ 기록 ID")
    if t is None or va is None or not va <= t <= started:
        bad.append("기록 시각이 출처 검산 뒤 · 대조 시작 전이 아님")
    if not _same(doc.get("source"), off["link"]):
        bad.append("출처 연결")
    cfg = off["config.json"]
    fixed = {
        "kospi": [str(P.KOSPI_SRC), P.KOSPI_SHA],
        "dist": [str(P.DIST), P.DIST_SHA],
    }
    fixed["sealed"] = [str(P.SEALED_DB), P.SEALED_FILE_SHA, P.SEALED_CONTENT_SHA]
    if not _same(cfg.get("inputs"), fixed):
        bad.append("출처 설정 입력 ≠ 연구 고정값")
    if not _same(
        doc.get("inputs"), {"files": cfg.get("inputs"), "sealed": cfg.get("sealed")}
    ):
        bad.append("입력 지문")
    if not _same(RC.norm(seal), cfg.get("sealed")):
        bad.append("봉인 확인값")
    code = {}
    for m in H.CODE:
        p = f"app/drawdown_entry/{m}.py"
        sha = store.sha256_bytes((REPO / p).read_bytes())
        code[p] = [sha, (cfg.get("code") or {}).get(p) == sha]
    if not _same(doc.get("code"), code):
        bad.append("계산 코드 해시")
    if not _same(doc.get("horizons"), list(HC.HS)):
        bad.append("기간 목록")
    rows = off["days.json"]["rows"]
    rc = {"status": "MATCH", "days": len(rows), "problems": []}
    rc["ledger_days"] = sum(1 for r in rows if r["ledger"] is not None)
    if (doc.get("reconcile") or {}).get("status") != "MATCH":
        bad.append("기록의 20일 대조 MATCH 아님")
    if not _same(doc.get("reconcile"), rc) or not _same(
        rc["days"], off["vr"].get("days")
    ):
        bad.append("대조 건수 · 문제 목록")
    return bad


def _compare(base: Path, hid: str, rec: dict, started: datetime) -> None:
    top = _out_root(base)
    p = top / hid / "horizon.json"
    if not (store.run_id_ok(hid) and store.RUN_ID.fullmatch(hid)) or not RC.plain(
        p, top
    ):
        raise CheckRequired("보완 기록 ID 꼴이 아니거나 보통 파일 아님(연결 포함)")
    raw = p.read_bytes()
    rec["horizon_sha256"] = store.sha256_bytes(raw)
    doc = RC.strict(raw)
    if not isinstance(doc, dict):
        raise CheckRequired("보완 기록이 칸 묶음이 아님")
    off = _official(base)
    ind = HC.compute(base)
    bad = off["bad"] + _fields(doc, hid, off, ind["seal"], started)
    bad += HC.diff(doc.get("events"), ind["events"], "events")
    bad += HC.diff(doc.get("ledger"), ind["ledger"], "ledger")
    bad += HC.d20(ind, off["result.json"])
    rec["problems"] = bad
    rec["status"] = "MISMATCH" if bad else "MATCH"


def check(base: Path, hid: str) -> dict[str, Any]:
    """대조 1회 = 기록 1개(보완 기록 폴더 밖 · 새 이름) — 결과가 어느 쪽이든 남긴다."""
    started = store.utc_now()
    cid = store.new_run_id(started)
    rec: dict[str, Any] = {"schema": H.SCHEMA["check"], "id": cid, "horizon": hid}
    rec.update(horizon_sha256=None, status="CHECK_REQUIRED", problems=[], error=None)
    try:
        _compare(Path(base), hid, rec, started)
    except Exception as e:  # noqa: BLE001
        rec.update(
            status="CHECK_REQUIRED",
            problems=[],
            error=RC.short(f"{type(e).__name__}: {e}", 300),
        )
    rec["at"] = store.iso(store.utc_now())
    top = Path(os.path.abspath(Path(base) / H.ROOT))
    where = "기록 없음(기록 폴더 없음 또는 연결)"
    if top.is_dir() and not top.is_symlink():
        RC.put(top / f"check_{cid}.json", RC.dump(rec))
        where = f"기록 check_{cid}.json"
    if rec["status"] != "MATCH":
        raise CheckRequired(
            f"독립 대조 {rec['status']} · {rec['problems'][:5] or rec['error']} · {where}"
        )
    return {**rec, "record": f"check_{cid}.json"}


def main(argv: Optional[list] = None, base: Optional[Path] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=("build", "check"))
    ap.add_argument("id", nargs="?")
    a = ap.parse_args(argv)
    b = Path.cwd() if base is None else Path(base)
    try:
        if a.cmd == "build":
            out = build(b)
            text = f"보완 기록 {out['id']} · {out['sha256']} · 표본 {out['samples']}"
        else:
            if not a.id:
                raise CheckRequired("check 에는 보완 기록 ID 가 필요")
            out = check(b, a.id)
            text = f"독립 대조 {out['status']} · {out['record']}"
        print(text)
        print("RESULT " + json.dumps(out, ensure_ascii=False, default=str))
        return 0
    except (CheckRequired, VC.VerifyStop) as e:
        why = str(e)
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        why = f"{type(e).__name__}: {e}"
    out = {"status": "CHECK_REQUIRED", "error": RC.short(why, 600)}
    print(f"확인 필요: {out['error']}")
    print("RESULT " + json.dumps(out, ensure_ascii=False))
    return 2


if __name__ == "__main__":
    sys.exit(main())
