"""POC8-07 입력 — 두 공식 기록(해시 고정 · 검산 MATCH 연결) · 코스피 줄 · 봉인 가격판(PLAN §1 · §2-1).

```text
POC7-05  정정 잠금 lock.json · weeks.json(잠금 weeks_sha256) · 공식 실행 run.json(lock_sha256 = 잠금) ·
         rows.json · report.json(run.json 해시) · 마지막 검산 MATCH(같은 잠금 · 실행 · 파일 해시)
POC8-06  공식 실행 run.json · config.json(코스피 입력 = 고정 사본 · 봉인 판) · 검산 MATCH(run.json 해시)
코스피    POC8-06 읽기 그대로(drawdown_allocation.from_source · 069500 공통 축)
가격판    POC7-03 population.load 그대로(봉인 확인 전후 · 연결 종가 · 합성 시가 · 체결 가능 · 원시 거래량)
```
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app import krx_sealed_reader as K
from app.candidate_compare import population as PO
from app.candidate_scoring.protocol import Config as SConfig
from app.drawdown_allocation import data as DAD
from app.drawdown_entry import sample as SA
from app.drawdown_selection import protocol as P
from app.drawdown_selection import records as RC
from app.entry_timing import protocol as EP

CheckRequired = P.CheckRequired
P5_RUN_FILES = {"rows.json", "report.json", "report.md"}
SHA2 = ("file_sha256", "content_sha256")
SEAL = (
    *SHA2,
    "member_dates",
    "first_date",
    "last_date",
)  # 검산 쪽 봉인 확인값과 같은 칸


def _doc(base: Path, rel: Path, sha: str) -> Any:
    f = Path(base) / rel
    if not RC.plain(f, Path(base) / P.RESEARCH):
        raise CheckRequired(f"입력 파일 없음 또는 경로에 연결: {rel}")
    return RC.strict(RC.pinned(f, sha))


def _seal_ok(seal: Any) -> bool:
    want = {"file_sha256": P.SEALED_FILE_SHA, "content_sha256": P.SEALED_CONTENT_SHA}
    return isinstance(seal, dict) and {k: seal.get(k) for k in SHA2} == want


def poc705(base: Path) -> dict[str, Any]:
    """POC7-05 정정 잠금 · 공식 실행 · 마지막 검산 — 해시 사슬이 이어져야 읽는다."""
    lock = _doc(base, P.P5_DIR / "lock.json", P.P5_LOCK_SHA)
    if not isinstance(lock, dict) or (
        lock.get("id"),
        lock.get("weeks_sha256"),
        lock.get("chosen"),
    ) != (P.P5_LOCK_ID, P.P5_WEEKS_SHA, P.CID):
        raise CheckRequired("POC7-05 잠금 칸(ID · weeks 해시 · 확정 식) 이상")
    if not _seal_ok(lock.get("seal")):
        raise CheckRequired("POC7-05 잠금의 봉인 판이 고정값과 다름")
    weeks = _doc(base, P.P5_DIR / "weeks.json", P.P5_WEEKS_SHA)
    run = _doc(base, P.P5_RUN_DIR / "run.json", P.P5_RUN_SHA)
    files = run.get("files") if isinstance(run, dict) else None
    if (
        not isinstance(files, dict)
        or set(files) != P5_RUN_FILES
        or (run.get("id"), run.get("status"), run.get("lock_sha256"))
        != (P.P5_RUN_ID, "OK", P.P5_LOCK_SHA)
    ):
        raise CheckRequired("POC7-05 공식 실행 run.json 칸 이상")
    rows = _doc(base, P.P5_RUN_DIR / "rows.json", files["rows.json"])
    report = _doc(base, P.P5_RUN_DIR / "report.json", files["report.json"])
    ver = _doc(base, P.P5_VERIFY, P.P5_VERIFY_SHA)
    pins = {
        "lock.json": P.P5_LOCK_SHA,
        "weeks.json": P.P5_WEEKS_SHA,
        "run.json": P.P5_RUN_SHA,
        "rows.json": files["rows.json"],
        "report.json": files["report.json"],
    }
    vf = ver.get("files") if isinstance(ver, dict) else None
    if (
        not isinstance(vf, dict)
        or (ver.get("status"), ver.get("n_diffs"), ver.get("lock"), ver.get("run"))
        != ("MATCH", 0, P.P5_LOCK_ID, P.P5_RUN_ID)
        or any(vf.get(k) != v for k, v in pins.items())
    ):
        raise CheckRequired("POC7-05 마지막 검산이 MATCH 가 아니거나 파일 해시가 다름")
    if not isinstance(weeks, list) or not isinstance(rows, list):
        raise CheckRequired("POC7-05 weeks · rows 꼴 이상")
    if len(weeks) != P.WEEKS or [w.get("signal") for w in weeks] != [
        r.get("signal") for r in rows
    ]:
        raise CheckRequired("POC7-05 예정 주 수 · 순서가 294주 기록과 다름")
    if any(
        w.get("status") != "OK" or w.get("span") != "confirm" or r.get("status") != "OK"
        for w, r in zip(weeks, rows)
    ):
        raise CheckRequired("POC7-05 예정 주 상태가 OK · 확인 구간이 아님")
    if not isinstance(report, dict) or not isinstance(report.get("summary"), dict):
        raise CheckRequired("POC7-05 report.json summary 없음")
    return {"weeks": weeks, "rows": rows, "summary": report["summary"], "pins": pins}


def poc806(base: Path) -> dict[str, Any]:
    """POC8-06 공식 실행 · 검산 — 코스피 입력 · 봉인 판 · 분류 수를 이 연구가 그대로 쓰는지 확인."""
    run = _doc(base, P.P6_RUN_DIR / "run.json", P.P6_RUN_SHA)
    files = run.get("files") if isinstance(run, dict) else None
    if not isinstance(files, dict) or (run.get("id"), run.get("status")) != (
        P.P6_RUN_ID,
        "OK",
    ):
        raise CheckRequired("POC8-06 공식 실행 run.json 칸 이상")
    cfg = _doc(base, P.P6_RUN_DIR / "config.json", files.get("config.json", ""))
    ver = _doc(base, P.P6_VERIFY, P.P6_VERIFY_SHA)
    if not isinstance(cfg, dict) or not isinstance(ver, dict):
        raise CheckRequired("POC8-06 config · 검산 기록 꼴 이상")
    if (cfg.get("inputs") or {}).get("kospi") != [str(P.KOSPI_SRC), P.KOSPI_SHA]:
        raise CheckRequired("POC8-06 코스피 입력이 이 연구의 고정 사본과 다름")
    if not _seal_ok(cfg.get("sealed")):
        raise CheckRequired("POC8-06 봉인 판이 고정값과 다름")
    vf = ver.get("files") or {}
    if (ver.get("status"), ver.get("run"), vf.get("run.json")) != (
        "MATCH",
        P.P6_RUN_ID,
        P.P6_RUN_SHA,
    ):
        raise CheckRequired("POC8-06 검산이 MATCH 가 아니거나 실행 해시가 다름")
    counts = cfg.get("counts") or {}
    return {"situ": counts.get("situ"), "axis": counts.get("axis")}


def read(base: Path) -> dict[str, Any]:
    """두 공식 기록 → 코스피 줄(POC8-06) → 봉인 가격판(POC7-03) — 하나라도 어긋나면 확인 필요."""
    b = Path(base)
    p5, p6 = poc705(b), poc806(b)
    try:
        _doc6, _etf, line = DAD.from_source(SA.config(b))
        cfg = SConfig(db=b / P.SEALED_DB, root=b / P.RESEARCH / "poc7_05", repo=b)
        data = PO.load(cfg.compare())
    except (EP.CheckRequired, K.SealedSourceError, KeyError) as e:
        raise CheckRequired(f"입력 확인 필요: {type(e).__name__}: {e}"[:300]) from e
    seal = {k: data.panel.seal.get(k) for k in SEAL}
    if not _seal_ok(seal):
        raise CheckRequired("가격판 봉인 판이 고정값과 다름")
    return {"p5": p5, "p6": p6, "line": line, "data": data, "seal": RC.norm(seal)}
