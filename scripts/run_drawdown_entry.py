"""POC8-06 하락장 신규 진입 점검 · 분할 매수 비교 — 연구 CLI(PLAN V1 §7 · PLAN 판정 2026-12-16).

```text
count   손익 전 사전 집계(날짜만) — PLAN §2 고정 수(P.PRECOUNT_JSON) · 검산 쪽 독립 다시 셈과 같아야 함
lock    결과를 열기 전 고정 — 규칙 · 입력 해시 · 봉인 확인값 · 실행 코드(불러온 모듈 전부) 해시 · 사전 집계 ·
        L2 설치본 확인 · 설치 판(기록 폴더의 lock_<ID>.json · 실행 흔적이 있으면 거절)
run     공식 1회 — 실행 고정값(P.RUN_ANCHOR) · 실행 흔적이 있으면 입력 전에 멈춤 → 잠금 안에서 다시 확인 →
        가장 최신 잠금과 지금(코드 · 규칙 · 입력 · 사전 집계 · L2 · 설치 판)이 같아야 함 → 설정 먼저 →
        판단일별 근거표 · 결과 · 첫 장 · 보고서 · 코드 보관 · run.json(계산 시작 뒤 실패 = 폴더 밖 시도 기록)
verify  독립 검산 — 고정값 · 산출물 바이트 → 검산 쪽 다시 계산 · 첫 장 · 보고서 글 · 설정 · 잠금 칸마다
        검산 쪽 기대값 대조 · 기록 1개(실행 폴더 밖 · 기록 폴더가 없거나 연결이면 0개)
```
자료 위치 = 실행한 폴더(main 작업본) · 코드 위치 = 이 파일의 저장소(격리 작업본) · PLAN §9.
마지막 줄 = `RESULT {json}` · 종료 코드 0 = 됨 · 2 = 확인 필요
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from app.drawdown_entry import model as M  # noqa: E402
from app.drawdown_entry import protocol as P  # noqa: E402
from app.drawdown_entry import records as RC  # noqa: E402
from app.drawdown_entry import report as R  # noqa: E402
from app.drawdown_entry import sample as S  # noqa: E402
from app.drawdown_entry import study as ST  # noqa: E402
from app.drawdown_entry import verify as V  # noqa: E402
from app.drawdown_entry import verify_calc as VC  # noqa: E402
from app.ml_evidence import store  # noqa: E402

CheckRequired = P.CheckRequired
CFG_KEYS = {"schema", "run", "created_at", "lock", "rules", "inputs", "sealed", "code"}
CFG_KEYS |= {"counts", "l2", "env"}
LOCK_KEYS = {
    "schema",
    "id",
    "created_at",
    "protocol",
    "rules",
    "inputs",
    "sealed",
    "code",
}
LOCK_KEYS |= {"counts", "l2", "env"}


def inputs() -> dict:
    out = {"kospi": [str(P.KOSPI_SRC), P.KOSPI_SHA], "dist": [str(P.DIST), P.DIST_SHA]}
    out["sealed"] = [str(P.SEALED_DB), P.SEALED_FILE_SHA, P.SEALED_CONTENT_SHA]
    return out


# ── 손익 전 대조(count · lock · run 공통 · 사건 · 예측 · 장부는 계산하지 않음) ─────────────────
def prepare(base: Path) -> dict:
    P.check_decided()
    src = S.read_inputs(base)
    _s, _raw, c = ST.pre(src)
    mine = RC.norm(R.plain(c))
    bad = V.diff(mine, json.loads(P.PRECOUNT_JSON), "PLAN §2 사전 집계")
    try:
        vc = V.pre_counts(VC.load(base))
    except VC.VerifyStop as e:
        raise CheckRequired(f"독립 사전 집계 입력 확인 필요: {e}") from e
    bad += V.diff(mine, vc, "독립 사전 집계")
    if bad:
        raise CheckRequired(f"입력 확인 필요(손익 계산 전) {len(bad)}곳: {bad[:8]}")
    return {"src": src, "counts": mine, "sealed": RC.norm(src["seal"])}


def count(base: Path) -> dict:
    p = prepare(base)
    out = {"status": "OK", "counts": p["counts"], "sealed": p["sealed"]}
    return {**out, "independent": "MATCH", "inputs": inputs()}


def _now_state(base: Path) -> dict:
    """잠금 · 실행이 같아야 하는 지금 상태(코드 목록은 불러온 뒤에 잰다)."""
    p = prepare(base)
    l2 = RC.norm(M.l2_check())
    if l2.get("ok") is not True:
        raise CheckRequired(f"L2 설치본 확인 실패: {l2}")
    st = {"protocol": P.PROTOCOL_ID, "rules": RC.norm(P.rules()), "inputs": inputs()}
    st.update(sealed=p["sealed"], counts=p["counts"], l2=l2, env=RC.norm(M.env()))
    return {"src": p["src"], "state": st}


def lock(root: Path, base: Path, now=store.utc_now) -> dict:
    if P.RUN_ANCHOR:
        raise CheckRequired(
            f"공식 실행 고정값이 이미 등록됨 — 잠금 거절: {P.RUN_ANCHOR}"
        )
    RC.no_run_traces(root)
    st = _now_state(base)["state"]
    code = RC.code_hashes(REPO, RC.inventory(REPO))
    root.mkdir(parents=True, exist_ok=True)
    with store.file_lock(root / RC.LOCK) as got:
        if not got:
            raise CheckRequired("다른 실행이 진행 중 — 잠금을 쓰지 않고 멈춤")
        RC.no_run_traces(root)
        old = [f.name for f in RC.lock_files(root)]
        for _ in range(3):  # 이름 순서 = 잠금 순서(같은 초면 다음 초로)
            lid = store.new_run_id(now())
            if not old or old[-1] < f"lock_{lid}.json":
                break
            time.sleep(1.05)
        else:
            raise CheckRequired("앞선 잠금보다 뒤 이름을 만들지 못함 — 다시 실행")
        body = {
            "schema": P.SCHEMA["lock"],
            "id": lid,
            "created_at": store.iso(now()),
            **st,
        }
        sha = RC.put(root / f"lock_{lid}.json", RC.dump({**body, "code": code}))
    return {"status": "OK", "lock": lid, "sha256": sha, "code_files": len(code)}


# ── 공식 1회 ──────────────────────────────────────────────────────────────────────────
def run(root: Path, base: Path, now=store.utc_now) -> dict:
    if P.RUN_ANCHOR:  # 고정된 기록이 먼저 — 입력 · 폴더 · 잠금 파일 전에 거절
        raise CheckRequired(f"공식 실행 고정값이 이미 등록됨(1회 한정): {P.RUN_ANCHOR}")
    RC.no_run_traces(root)
    RC.read_lock(root)  # 잠금 없으면 입력을 읽지 않고 멈춤
    with store.file_lock(root / RC.LOCK) as got:
        if not got:
            raise CheckRequired("다른 실행이 진행 중 — 입력을 읽지 않고 멈춤")
        RC.no_run_traces(root)  # 잠금 안에서 다시
        return _run_locked(root, base, now)


def _run_locked(root: Path, base: Path, now) -> dict:
    lsha, lk = RC.read_lock(root)
    if not isinstance(lk.get("code"), dict) or not lk["code"]:
        raise CheckRequired("잠금의 코드 목록 이상")
    if RC.code_hashes(REPO, lk["code"]) != lk["code"]:  # 입력보다 먼저
        raise CheckRequired("실행 코드가 잠금 때와 다름 — 다시 잠금 필요")
    now_st = _now_state(base)
    bad = V.diff({k: lk.get(k) for k in now_st["state"]}, now_st["state"], "잠금")
    extra = sorted(set(RC.inventory(REPO)) - set(lk["code"]))
    if bad or extra:
        raise CheckRequired(f"잠금과 지금이 다름(계산 전): {(bad + extra)[:8]}")
    rid = store.new_run_id(now())
    d = root / rid
    d.mkdir()
    cfg = {"schema": P.SCHEMA["config"], "run": rid, "created_at": store.iso(now())}
    cfg.update(
        lock={"id": lk["id"], "sha256": lsha}, **now_st["state"], code=lk["code"]
    )
    cfg.pop("protocol")
    files = {"config.json": RC.put(d / "config.json", RC.dump(cfg))}
    stage = "compute"
    try:
        days, res = ST.compute(now_st["src"])
        extra = sorted(set(RC.inventory(REPO)) - set(lk["code"]))
        if extra:
            raise CheckRequired(f"계산 중 잠금 밖 코드를 불러옴: {extra[:5]}")
        fp = R.first_page(res)
        stage = "write"
        doc = {"schema": P.SCHEMA["days"], "run": rid, "rows": R.plain(days)}
        files["days.json"] = RC.put(d / "days.json", RC.dump(doc))
        body = {
            "schema": P.SCHEMA["result"],
            "run": rid,
            **R.plain(res),
            "first_page": fp,
        }
        files["result.json"] = RC.put(d / "result.json", RC.dump(body))
        files["report.md"] = RC.put(
            d / "report.md", R.report_md(res, fp).encode("utf-8")
        )
        stage = "archive"
        RC.archive(root.parent, rid, REPO, lk["code"])
        meta = {"schema": P.SCHEMA["run"], "id": rid, "status": "OK", "files": files}
        sha = RC.put(d / "run.json", RC.dump(meta))
    except BaseException as e:
        RC.attempt(root, rid, stage, e)
        raise
    return {"status": "OK", "run": rid, "run_json_sha256": sha, "lead": fp["lead"]}


# ── 독립 검산 ─────────────────────────────────────────────────────────────────────────
def _at(text: Any) -> datetime:
    at = store.parse_iso(text)
    if store.iso(at) != text:
        raise ValueError("표준 꼴 아님")
    return at


def _id_time(xid: str) -> datetime:
    return datetime.strptime(xid[:16], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)


def _lock_problems(
    lk: dict, run_at: Optional[datetime], mine: dict, seal: dict, code: dict
) -> list[str]:
    """잠금 칸마다 검산 쪽 기대값(규칙 = 판정 확정값 · 입력 = 고정 경로 · 해시 · 봉인 = 검산이 직접 확인 ·
    사전 집계 = 검산 쪽 다시 셈 · 코드 = 보관본). L2 · 설치 판은 기록 값이 ok · 설정과 같은지 본다.
    시각: 잠금 ID 시각(초) ≤ 잠금 created_at ≤ 실행 설정 created_at(둘 다 마이크로초 · ID 는 초에서 잘림)."""
    if set(lk) != LOCK_KEYS:
        return ["lock 칸 다름"]
    bad = []
    try:
        at = _at(lk["created_at"])
        if not _id_time(lk["id"]) <= at or (run_at is not None and not at <= run_at):
            bad.append(
                "lock.created_at 이 잠금 ID 시각보다 앞이거나 실행 설정 시각보다 뒤"
            )
    except ValueError:
        bad.append("lock.created_at 형식")
    want = {"schema": P.SCHEMA["lock"], "id": lk["id"], "created_at": lk["created_at"]}
    want.update(protocol=P.PROTOCOL_ID, rules=RC.norm(P.DECIDED), inputs=inputs())
    want.update(sealed=seal, counts=mine, l2=lk["l2"], env=lk["env"], code=code)
    bad += V.diff(lk, want, "lock")
    if not isinstance(lk["l2"], dict) or lk["l2"].get("ok") is not True:
        bad.append("lock.l2.ok 가 참이 아님")
    return bad


def _config_problems(
    cfg: Any, rid: str, root: Path, mine: dict, seal: dict
) -> list[str]:
    if not isinstance(cfg, dict) or set(cfg) != CFG_KEYS:
        return ["config 칸 다름"]
    bad: list[str] = []
    run_at: Optional[datetime] = None
    try:
        run_at = _at(cfg["created_at"])
        if not _id_time(rid) <= run_at <= store.utc_now():
            bad.append(
                "config.created_at 이 실행 ID 시각보다 앞이거나 검산 시각보다 뒤"
            )
    except ValueError:
        bad.append("config.created_at 형식")
    ref = cfg["lock"] if isinstance(cfg["lock"], dict) else {}
    lid, lsha = ref.get("id"), ref.get("sha256")
    if not isinstance(lid, str) or not isinstance(lsha, str):
        return bad + ["config.lock 꼴"]
    _sha, lk = RC.read_lock(root, lid, lsha)
    code = RC.archived(root.parent, rid)
    bad += _lock_problems(lk, run_at, mine, seal, code)
    want = {"schema": P.SCHEMA["config"], "run": rid, "created_at": cfg["created_at"]}
    want.update(
        lock={"id": lid, "sha256": lsha}, rules=RC.norm(P.DECIDED), inputs=inputs()
    )
    want.update(sealed=seal, counts=mine, l2=lk["l2"], env=lk["env"], code=code)
    return bad + V.diff(cfg, want, "config")


def _compare(root: Path, base: Path, rec: dict) -> None:
    """대조 본체 — 끝까지 가야만 MATCH · MISMATCH 를 정한다(중간 실패 = 예외)."""
    d, got = RC.the_run(root)
    rec["run"] = d.name
    rec["files"] = {n: store.sha256_bytes(b) for n, b in got.items()}
    pin = {"run": d.name, "run_json_sha256": rec["files"]["run.json"]}
    if P.RUN_ANCHOR != pin:
        raise CheckRequired(f"공식 실행 고정값 미등록 또는 다름: {P.RUN_ANCHOR}")
    docs = {n: RC.strict(got[n]) for n in RC.OUT if n.endswith(".json")}
    src = VC.load(base)
    days, res, pre = V.from_src(src)
    rec["days"] = len(days)
    fp = V.first_page(res)  # 검산 쪽 서식(실행 쪽 report 를 부르지 않음)
    want = {"schema": P.SCHEMA["days"], "run": d.name, "rows": days}
    bad = V.diff(docs["days.json"], want, "days")
    want = {"schema": P.SCHEMA["result"], "run": d.name, **res, "first_page": fp}
    bad += V.diff(docs["result.json"], want, "result")
    if got["report.md"] != V.report_md(res, fp).encode("utf-8"):
        bad.append("report.md 가 검산 쪽에서 다시 그린 글과 다름")
    bad += _config_problems(docs["config.json"], d.name, root, pre, V.norm(src["seal"]))
    rec["problems"] = bad
    rec["status"] = "MISMATCH" if bad else "MATCH"


def verify(root: Path, base: Path) -> dict:
    """검산 1회 = 기록 1개(실행 폴더 밖 · 새 이름) — 결과가 어느 쪽이든 남긴다."""
    root = Path(os.path.abspath(root))
    vid = store.new_run_id(store.utc_now())
    rec: dict[str, Any] = {
        "schema": P.SCHEMA["verify"],
        "id": vid,
        "status": "CHECK_REQUIRED",
    }
    rec.update(run=None, days=None, files={}, problems=[], error=None)
    try:
        _compare(root, Path(base), rec)
    except Exception as e:  # noqa: BLE001
        err = RC.short(f"{type(e).__name__}: {e}", 300)
        rec.update(status="CHECK_REQUIRED", problems=[], error=err)
    rec["at"] = store.iso(store.utc_now())
    where = "기록 없음(기록 폴더 없음 또는 연결)"
    if root.is_dir() and not root.is_symlink():
        RC.put(root / f"verify_{vid}.json", RC.dump(rec))
        where = f"기록 verify_{vid}.json"
    if rec["status"] == "MISMATCH":
        bad = rec["problems"]
        raise CheckRequired(f"독립 검산 불일치 {len(bad)}곳: {bad[:5]} · {where}")
    if rec["status"] != "MATCH":
        raise CheckRequired(f"독립 검산 확인 필요: {rec['error']} · {where}")
    return rec


def main(argv: Optional[list] = None, base: Optional[Path] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=("count", "lock", "run", "verify"))
    a = ap.parse_args(argv)
    b = Path.cwd() if base is None else Path(base)
    root = b / P.ROOT
    try:
        if a.cmd == "count":
            out = count(b)
            c = out["counts"]
            text = f"사전 집계 MATCH · 판단 가능 약세 {c['valid']['weak']} · 비하락 {c['valid']['nonweak']}"
        elif a.cmd == "lock":
            out = lock(root, b)
            text = f"잠금 {out['lock']} · 코드 {out['code_files']}개 · {out['sha256']}"
        elif a.cmd == "run":
            out = run(root, b)
            text = f"공식 실행 {out['run']} · run.json {out['run_json_sha256']}"
        else:
            out = verify(root, b)
            text = f"독립 검산 {out['status']} · {out['run']} · 판단일 {out['days']}"
        print(text)
        print("RESULT " + json.dumps(out, ensure_ascii=False, default=str))
        return 0
    except (CheckRequired, VC.VerifyStop) as e:
        why = str(e)
    except Exception as e:  # noqa: BLE001 — 어떤 실패든 RESULT 줄 + 종료 코드 2
        traceback.print_exc()
        why = f"{type(e).__name__}: {e}"
    out = {"status": "CHECK_REQUIRED", "error": RC.short(why, 600)}
    print("RESULT " + json.dumps(out, ensure_ascii=False))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
