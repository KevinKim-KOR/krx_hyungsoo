"""POC7-08 — PC 「주간 ETF 점검」 「이번 주 선별식 비교」 조회(설계 V1 §2 · PLAN 판정 2026-12-01 §2 · PLAN §3-2).

- `GET /weekly/selection-compare` : 읽기만 · 쓰기 0(PLAN §3-2 · 검증자 r1 F2) — 연구 폴더 · 시세 DB · 상태 줄 어디에도
  쓰지 않는다. 시장 갱신 상태 정리(`api_forward_record._normalize` · 첫 읽기에서 남은 '진행 중'을 '실패'로 씀)도 부르지
  않는다 — 그 정리는 같은 화면에서 먼저 끝나는 전향 기록 조회의 기존 동작이다(비교는 그 뒤에 읽음). 별도 계산 프로세스도
  바이트코드 캐시를 쓰지 않게 띄운다(PYTHONDONTWRITEBYTECODE).
- 조회마다 새로: 묶음 작업 확인(앞) → 시세 한 판(한 읽기 트랜잭션 · 같은 트랜잭션의 갱신 상태 줄 · snapshot.read_wide)
  → 묶음 작업(뒤) → 그 판의 기준 주(gate.week_of_market) · 공통 판정(gate.judge · POC7-06 과 같은 함수)
  → 이 주 전향 기록(forward.forward_view · 보관한 값) → 마지막 잠금(엄격 읽기 · 식 · 설정 해시).
- 현재 계산 = 판정 OK 일 때만 · POC7-05 `current.context` + `this_week`(잠근 식 · 새 산식 없음).
  캐시는 후보 계산 결과 하나(판정 §2-3) — 결과 자신의 자료 지문(끝일) · 날짜별 입력 지문이 이번 조회가 읽은 판에서 자른
  지문과 모두 같고 잠금 id · 식 · 설정 해시가 같을 때만 다시 쓴다(POC7-05 전향 기록과 같은 동일성 기준 · PLAN D6).
  다시 계산한 결과도 그 지문이 이번 판과 같을 때만 쓴다(다르면 '읽는 사이 바뀜'). 계산은 8000 서버 밖 별도 프로세스
  (app.selection_compare_job · 제한 시간 JOB_TIMEOUT)에서 한 번에 하나 — 같은 화면의 다른 조회를 늦추지 않고, 한 판
  문맥(약 55MB)도 서버에 남지 않는다.
- 대조: 전향 기록(ok)과 현재 계산을 범위 × 식마다 후보 집합으로(같음 · 순서만 다름 · 집합 다름) · 식 · 설정 해시가
  다르면 대조하지 않음(판정 §2-1).
- PC 실행 환경 = api_forward_record 의 같은 가드(요청 주소 · Host · Origin · 진짜 시세 DB · 잠금 폴더).
- 응답 경계: 응답으로 보낼 수 없는 값이 들거나 예상 밖 오류면 최소 응답(status_error · 500 아님).
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Request

from app import api_forward_record as FR

router = APIRouter()
logger = logging.getLogger(__name__)

TABLE_ROWS = 12  # 「이 범위 점수 보기」 표시 수(8770 카드와 같음 · 판정 M7)
JOB_TIMEOUT = 100  # 초 — 화면 제한 120초 안(실측 계산 약 10초 + 프로세스 시작)
REPO_ROOT = Path(__file__).resolve().parents[1]
_CACHE: Optional[dict[str, Any]] = None  # 후보 계산 결과 하나(한 판)
_COMPUTE = threading.Lock()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _reset_cache() -> None:
    """시험 · 진단용 — 캐시를 비운다."""
    global _CACHE
    _CACHE = None


def _cut_fp(wide: dict[str, Any], d: str) -> Optional[str]:
    """그 판에서 날짜 d 를 자른 자료 지문(current.snap 과 같은 함수) · 판 범위 밖이면 None."""
    from app.candidate_compare import current as CU
    from app.candidate_scoring import snapshot as SN
    from app.candidate_scoring.protocol import CheckRequired

    try:
        return CU.fingerprint(SN.cut(wide, d))
    except CheckRequired:
        return None


def _same_data(cur: dict[str, Any], wide: dict[str, Any]) -> bool:
    """계산 결과가 이 판에서 나온 것과 같은가 — 끝일 · 자료 지문(끝일) · 날짜별 입력 지문 모두."""
    inputs = cur.get("inputs")
    if (
        cur.get("detail_end") != wide["end"]
        or not isinstance(inputs, dict)
        or not inputs
    ):
        return False
    if _cut_fp(wide, wide["end"]) != cur.get("fingerprint"):
        return False
    return all(_cut_fp(wide, d) == h for d, h in inputs.items())


def _lock_of(cfg: Any) -> tuple[str, str, str]:
    """(잠금 id · 식 · 설정 해시) — 마지막 잠금 엄격 읽기(current.chosen_combo · forward._body_of 와 같은 기준)."""
    from app.candidate_scoring import flow as FL
    from app.candidate_scoring import records as RS
    from app.candidate_scoring.protocol import CheckRequired
    from app.ml_evidence import store

    # 연구 폴더 = 링크 · '..' 없는 실제 경로(entry_timing.real_root 와 같은 확인 · 그 함수는 폴더를 만들므로 쓰지 않음 ·
    # 쓰기 0 · 검증자 r1 F2 정정 때 실제 함수 감시로 찾음)
    root = Path(cfg.root).absolute()
    try:
        real = root.resolve()
    except (OSError, RuntimeError) as e:  # 링크 고리 등
        raise CheckRequired("연구 폴더 경로를 풀 수 없음") from e
    if real != root:
        raise CheckRequired("연구 폴더 경로에 링크 · '..' 가 있음")
    if not os.path.lexists(root / "locks"):
        raise CheckRequired("잠금 폴더가 없음")
    fs = RS.DiskFS(root)
    if fs.kind("locks") is None or not RS.lock_ids(fs):
        raise CheckRequired("잠근 식이 없음(연구 계산 가안은 비교하지 않음)")
    lid, lock = RS.latest_lock(fs)
    return lid, lock["chosen"], store.sha256_bytes(FL.dumps(lock["recipe"]))


def _run_job(db: Path, chosen: str) -> dict[str, Any]:
    """별도 프로세스에서 계산(app.selection_compare_job · 8000 서버의 다른 조회를 늦추지 않게) · 제한 시간 뒤 강제 종료."""
    proc = subprocess.run(
        [sys.executable, "-m", "app.selection_compare_job", str(db), chosen],
        cwd=str(REPO_ROOT),
        env={
            **os.environ,
            "PYTHONDONTWRITEBYTECODE": "1",
        },  # 읽기만 — 캐시 파일도 쓰지 않음
        capture_output=True,
        text=True,
        timeout=JOB_TIMEOUT,
        check=False,
    )
    if proc.returncode != 0:
        logger.error("selection compare job failed: %s", proc.stderr[-2000:])
        raise RuntimeError(f"계산 프로세스 실패(종료 코드 {proc.returncode})")
    lines = proc.stdout.strip().splitlines()
    if not lines:
        raise RuntimeError("계산 프로세스 출력 없음")
    return json.loads(lines[-1])


def _compute(db: Path, chosen: str) -> dict[str, Any]:
    """잠근 식으로 이번 주 두 범위 · 두 식(POC7-05 그대로) + 1개월 기간 — 별도 프로세스."""
    return _run_job(db, chosen)


def _week_rows(
    wide: Optional[dict[str, Any]], rows: dict[str, Any], now: datetime
) -> tuple[dict, dict]:
    """그 판의 기준 주 · 공통 판정(POC7-06 forward.status 와 같은 순서 · 가격으로 주를 못 정하면 주 확인 불가)."""
    from app import trading_day_once as TD
    from app.candidate_scoring import gate as GT

    trading = TD.once()
    week = None
    if wide is not None:
        try:
            week = GT.week_of_market(wide, now, trading)
        except (
            Exception
        ) as e:  # noqa: BLE001 — 손상 가격 자료 = 주 확인 불가(전향 기록 조회와 같음)
            week = GT.unknown_week(
                now, trading, f"가격 자료로 기준 주를 계산하지 못함({type(e).__name__})"
            )
    if week is None:
        week = GT.unknown_week(
            now, trading, rows.get("error") or "시세 자료를 읽지 못함"
        )
    week = {k: GT._safe(v) for k, v in week.items()}
    return week, GT.judge(rows, week, now)


def _names(wide: Optional[dict[str, Any]], codes: list[str]) -> dict[str, str]:
    """확정 코드 → 그 판의 ETF 목록 이름(글자만 · 못 찾으면 싣지 않음 = 화면은 코드)."""
    if wide is None:
        return {}
    got = wide.get("names") or {}
    return {c: got[c] for c in codes if isinstance(got.get(c), str)}


def _row(rg: dict[str, Any], c: str, k: int) -> dict[str, Any]:
    d = rg["details"][c]
    items = d["score"]["items"]
    base, exp = c in rg["base"], c in rg["exp"]
    return {
        "code": c,
        "name": d["name"],
        "way": "both" if base and exp else "base" if base else "exp" if exp else None,
        "ret": d["ret"],
        "rank": d["rank"],
        "base_rank": d["base_rank"],
        "exp_rank": d["exp_rank"],
        "month": items["month"],
        "rank_up": items[f"rank_up_{k}"],
        "total": d["score"]["total"],
        "lag_rank": d["lag"]["rank"],
        "change": d["change"]["value"],
        "change_why": d["change"]["why"],
    }


def _range(rg: dict[str, Any], k: int) -> dict[str, Any]:
    names = rg.get("names") or {}
    out = {
        "status": rg["status"],
        "n_range": rg["n_range"],
        "n_comp": rg["n_comp"],
        "base": list(rg["base"]),
        "exp": list(rg["exp"]),
        "missing": [
            {"code": c, "name": names.get(c), "why": why} for c, why in rg["missing"]
        ],
        "n_diff": None,
        "rows": [],
        "table": [],
    }
    if rg["status"] != "OK":
        return out
    base, exp = rg["base"], rg["exp"]
    order = (
        [c for c in base if c not in exp]
        + [c for c in exp if c not in base]
        + [c for c in base if c in exp]
    )
    out["n_diff"] = len(set(exp) - set(base))
    out["rows"] = [_row(rg, c, k) for c in order]
    out["table"] = [_row(rg, c, k) for c in rg["order_exp"][:TABLE_ROWS]]
    return out


def _view(cur: dict[str, Any]) -> dict[str, Any]:
    """현재 계산 응답 칸(화면은 이 값만 그림 · PLAN D3)."""
    from app.candidate_scoring.protocol import RANGES

    k = cur["weights"]["k"]
    lag = cur["lags"][str(k)]
    return {
        "signal": cur["signal"],
        "combo": cur["combo"],
        "weights": cur["weights"],
        "month": cur.get("month"),
        "lag": {"k": k, "date": lag["date"], "n": lag["n"]},
        "n_pop": cur["n_pop"],
        "n_positive": cur["n_positive"],
        "median_positive": cur["median_positive"],
        "high_has_negative": cur["high_has_negative"],
        "ranges": {r: _range(cur["ranges"][r], k) for r in RANGES},
    }


def _match(rec: Optional[dict], view: dict[str, Any], lock: tuple) -> dict[str, Any]:
    """전향 기록(보관) ↔ 현재 계산 — 범위 × 식마다 후보 집합(판정 §2-1 · 순서만 다르면 구분)."""
    from app.candidate_scoring.protocol import RANGES

    if not rec or rec.get("state") != "ok":
        return {"state": "na", "why": None, "cells": []}
    _lid, chosen, recipe = lock
    if rec.get("chosen") != chosen or rec.get("recipe_sha256") != recipe:
        return {
            "state": "skip",
            "why": "확정 때 식과 지금 잠근 식이 달라 대조하지 않습니다",
            "cells": [],
        }
    cells = []
    for r in RANGES:
        for way in ("base", "exp"):
            s = list(rec["ranges"][r][way])
            c = list(view["ranges"][r][way])
            state = "same" if s == c else "order" if set(s) == set(c) else "diff"
            cells.append(
                {
                    "range": r,
                    "way": way,
                    "state": state,
                    "out": [x for x in s if x not in c],
                    "in": [x for x in c if x not in s],
                    "n_saved": len(s),  # 0 = 선정 부족(저장 · 현재 각각 · 판정 §2-2)
                    "n_now": len(c),
                }
            )
    states = {x["state"] for x in cells}
    # 판정 §2-1 — 수록 후보가 같은지는 후보 집합으로 · 순서만 다르면 '같은 후보 · 순서만 다름'(order)으로 구분
    overall = (
        "same" if states == {"same"} else "differ" if "diff" in states else "order"
    )
    return {"state": overall, "why": None, "cells": cells}


def _blocked(code: str, text: str, detail: Optional[str] = None) -> dict[str, Any]:
    return {"state": "blocked", "code": code, "text": text, "detail": detail}


def _current(
    db: Path,
    wide: dict[str, Any],
    lock: tuple,
    week: dict[str, Any],
    keep: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """현재 계산(판정 OK 뒤) — 캐시(같은 판 · 같은 잠금)면 다시 쓰고, 아니면 한 번에 하나만 계산.

    `keep` = 응답을 만든 계산 결과를 돌려줄 곳(`review_source`)."""
    global _CACHE
    lid, chosen, recipe = lock
    key = (lid, chosen, recipe)

    def hit() -> Optional[dict[str, Any]]:
        c = _CACHE
        if c is not None and c["key"] == key and _same_data(c["cur"], wide):
            return c["cur"]
        return None

    cur, reused = hit(), True
    if cur is None:
        with _COMPUTE:
            cur = hit()
            if cur is None:
                reused = False
                cur = _compute(db, chosen)
                if cur.get("state") != "ok":
                    return _blocked(
                        "CALC_UNAVAILABLE",
                        "이번 주 후보를 계산할 수 없습니다",
                        str(cur.get("why")),
                    )
                if not _same_data(cur, wide):
                    return _blocked(
                        "CHANGED",
                        "자료를 읽는 사이 시세 자료가 바뀌었습니다 — 위 [다시 읽기]를 누르세요",
                    )
                _CACHE = {"key": key, "cur": cur}
    if not (cur["signal"] == week.get("w0") == week.get("expected")):
        return _blocked(
            "WEEK_MISMATCH",
            "시세 자료의 기준 주가 전향 기록의 기준 주와 다릅니다",
            f"자료 {cur['signal']} · 최근 완료 주 {week.get('expected')}",
        )
    if keep is not None:
        keep["cur"] = cur
    return {"state": "ok", "code": "OK", "reused": reused, **_view(cur)}


def _status(
    db: Path, cfg: Any, keep: Optional[dict[str, Any]] = None
) -> dict[str, Any]:
    from app.candidate_scoring import forward as FW
    from app.candidate_scoring import gate as GT
    from app.candidate_scoring import snapshot as SN

    now = _now()
    m0 = FR._bundle_mark()
    try:
        wide = SN.read_wide(db, None)
        rows = dict(wide["gate"])
    except (
        Exception
    ) as e:  # noqa: BLE001 — 시세 판을 못 읽음 = 판정 UNKNOWN · 보관 기록은 그대로 보임
        logger.exception("selection compare: market read failed")
        wide = None
        rows = {
            "market": None,
            "manual": {},
            "alive": None,
            "error": f"시세 자료를 읽지 못함({type(e).__name__})",
        }
    rows["bundle"] = GT.bundle_during(m0, FR._bundle_mark())
    week, gate = _week_rows(wide, rows, now)
    busy = FR._bundle_running()
    if busy:  # 판정 Q7 — 묶음 작업 동안은 계산하지 않음(전향 기록 조회와 같음)
        gate = {**GT.bundle(), "refresh": gate.get("refresh")}
    target = week.get("expected")
    rec = FW.forward_view(cfg, target) if target else None
    codes = sorted(
        {
            c
            for r in ((rec or {}).get("ranges") or {}).values()
            for x in r.values()
            for c in x
        }
    )
    lock, lock_why = None, None
    try:
        lock = _lock_of(cfg)
    except (
        Exception
    ) as e:  # noqa: BLE001 — 잠금을 못 읽으면 현재 계산만 막음(보관 기록은 그대로)
        lock_why = f"{type(e).__name__}: {e}"[:200]
    if not gate["ok"]:
        compare = _blocked(gate["code"], gate["text"], gate.get("detail"))
    elif lock is None:
        compare = _blocked("LOCK", "잠근 식을 읽지 못했습니다", lock_why)
    else:
        try:
            compare = _current(db, wide, lock, week, keep)
        # 계산 실패 = 비교 칸에만 사유(다른 카드 · 보관 기록 그대로)
        except Exception as e:  # noqa: BLE001
            logger.exception("selection compare: compute failed")
            compare = {
                "state": "error",
                "code": "ERROR",
                "text": (
                    f"계산이 제한 시간({JOB_TIMEOUT}초) 안에 끝나지 않았습니다"
                    if isinstance(e, subprocess.TimeoutExpired)
                    else f"계산하지 못했습니다({type(e).__name__})"
                ),
                "detail": None,
            }
    return {
        "status_error": None,
        "now": now.astimezone(GT.KST).isoformat(),
        "week": week,
        "gate": gate,
        "price_end": None if wide is None else wide["end"],
        "bundle_running": busy,
        "record": rec,
        "names": _names(wide, codes),
        "lock": None if lock is None else {"id": lock[0], "chosen": lock[1]},
        "compare": compare,
        "match": (
            _match(rec, compare, lock)
            if compare["state"] == "ok"
            else {"state": "na", "why": None, "cells": []}
        ),
    }


def review_source(db: Path, cfg: Any) -> tuple[dict[str, Any], Optional[dict]]:
    """(비교 응답, 그 응답을 만든 계산 결과) — POC8-10 「사팔 검토 후보 고르기」가 같은 판정 · 같은 순위를 쓴다."""
    keep: dict[str, Any] = {}
    status = _status(db, cfg, keep)
    return status, keep.get("cur")


def _minimal(why: str) -> dict[str, Any]:
    """상태를 만들지 못함(응답 경계) — 화면은 조회 실패와 같게(전향 기록 조회의 status_error 와 같은 뜻)."""
    return {
        "status_error": why,
        "now": _now().isoformat(),
        "week": None,
        "gate": None,
        "price_end": None,
        "bundle_running": False,
        "record": None,
        "names": {},
        "lock": None,
        "compare": {"state": "error", "code": "ERROR", "text": why, "detail": None},
        "match": {"state": "na", "why": None, "cells": []},
    }


@router.get("/weekly/selection-compare")
def get_selection_compare(request: Request) -> dict[str, Any]:
    FR._pc_request(request, write=False)
    db, cfg = FR.paths()
    try:
        out = _status(db, cfg)
        if not FR._jsonable(out):
            raise ValueError("응답으로 보낼 수 없는 값이 듦")
    except Exception as e:  # noqa: BLE001 — 상태를 만들지 못함 = 확인 필요(500 아님)
        logger.exception("selection compare: status failed")
        out = _minimal(f"비교 상태를 만들지 못함({type(e).__name__})")
    return out
