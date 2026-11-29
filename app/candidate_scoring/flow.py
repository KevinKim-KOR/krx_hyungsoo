"""기록 흐름 — 분모 세기 → 탐색(한 번) → 잠금 → 확인 실행(잠금마다 한 번) · 기록 = 새 파일만 · 원자적.

```text
count     봉인 → 주 기록(선정까지 · 가격 평가 없음) → 분모 → counts/<id>.json
explore   탐색 기록이 없을 때만 · 분모 = 기대값 · 아홉 식 평가 → 고른 식
          → explore_weeks/<id>.json(탐색 주 기록) · explore/<id>.json(마지막에 · 있으면 탐색 끝)
prepare   탐색 기록 하나 · OK 실행 없음 · 탐색 때와 코드 · 봉인 · 환경 · 설정이 같을 것(다르면 사유 필요)
          · 앞 잠금이 있으면 사유 필요(정정 잠금 · 앞 잠금 id 기록) → locks/<id>/weeks.json · lock.json
run       마지막 잠금 · 그 잠금의 실행 폴더 없음 · 코드 · 환경 · 설정 · 봉인 · 주 기록이 잠금과 같을 때만
          → locks/<id>/runs/<rid>/started.json(계산 직전 · 이것이 있으면 그 잠금은 쓰임)
          → rows.json · report.json · report.md → run.json(OK · 파일 해시)
          중단 · 오류(Ctrl-C 포함) = run.json(FAILED) · 못 남기면 run.json 없음 = STARTED
          → 다시 하려면 사유를 적은 새 잠금(정정 잠금)
모든 쓰기  연구 폴더 파일 잠금(.run.lock) 안에서 — 한 번에 한 명령
```
"""

from __future__ import annotations

import contextlib
import importlib.metadata
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from app.candidate_compare import population as PO
from app.candidate_compare.flow import run_lock
from app.candidate_scoring import evaluate as EV
from app.candidate_scoring import records as RS
from app.candidate_scoring import weeks as WS
from app.candidate_scoring.protocol import (
    CODE_FILES,
    COMBOS,
    PRICE_NOTE,
    RANGE_LABEL,
    RANGES,
    SCHEMA,
    CheckRequired,
    Config,
    combo_of,
    recipe,
)
from app.entry_timing import data as DA
from app.entry_timing.protocol import (
    dumps,
    inside,
    new_id,
    write_once,
)
from app.ml_evidence import store

SEAL_KEYS = ("file_sha256", "content_sha256", "member_dates", "first_date", "last_date")


def code_hashes(repo: Path) -> dict[str, str]:
    return {rel: store.sha256_file(Path(repo) / rel) for rel in CODE_FILES}


def env() -> dict[str, Any]:
    out: dict[str, Any] = {"python": sys.version.split()[0]}
    try:
        out["numpy"] = importlib.metadata.version("numpy")
    except importlib.metadata.PackageNotFoundError:
        out["numpy"] = None
    return out


def norm(obj: Any) -> Any:
    """기록에 쓴 모양 그대로(튜플 → 목록 등) — 잠금과 지금 값을 같은 직렬화로 대조."""
    return json.loads(dumps(obj))


def seal(cfg: Config) -> dict[str, Any]:
    got = DA._verify(cfg.compare().entry_timing())
    return {k: got[k] for k in SEAL_KEYS}


def _load(cfg: Config) -> PO.Data:
    return PO.load(cfg.compare())


def _write(root: Path, path: Path, obj: Any) -> str:
    inside(root, path.parent, make=True)
    return write_once(root, path, dumps(obj))


def _ids(root: Path, sub: str) -> list[str]:
    return RS.ids(RS.DiskFS(root), sub)


def lock_ids(root: Path) -> list[str]:
    """잠금 목록(records.lock_ids · 검산 · 카드와 같은 분류)."""
    return RS.lock_ids(RS.DiskFS(root))


def run_ids(root: Path, lid: str) -> list[str]:
    return RS.run_ids(RS.DiskFS(root), lid)


def run_status(root: Path, lid: str, rid: str) -> str:
    """실행 상태(records.run_status · 검산 · 카드와 같은 분류)."""
    return RS.run_status(RS.DiskFS(root), lid, rid)


def count(cfg: Config, now: datetime) -> dict[str, Any]:
    """분모 — 가격 평가 없이 주 기록 · 범위 · 공통 후보군 · 선정까지."""
    with run_lock(cfg.root) as root:
        data = _load(cfg)
        weeks = WS.build_weeks(data, cfg, {})
        cnt = WS.counts(weeks, cfg.spans)
        rid = new_id(now)
        rec = {
            "schema": SCHEMA["count"],
            "id": rid,
            "created_at": now.isoformat(),
            "seal": seal(cfg),
            "counts": cnt,
            "code": code_hashes(cfg.repo),
        }
        _write(root, root / "counts" / f"{rid}.json", rec)
        return rec


def explore(cfg: Config, now: datetime) -> dict[str, Any]:
    """탐색 한 번 — 아홉 식 · 범위별 같은 주 집합 · 고른 식(이미 있으면 거부)."""
    with run_lock(cfg.root) as root:
        if _ids(root, "explore"):
            raise CheckRequired(
                "탐색 기록이 이미 있음 — 같은 자료에서 다시 고르지 않는다"
            )
        if os.path.lexists(root / "locks") and lock_ids(
            root
        ):  # 잠금이 본 탐색이 사라짐(D7)
            raise CheckRequired(
                "잠금이 이미 있음 — 탐색 기록이 없어졌어도 다시 탐색하지 않는다(확인 필요)"
            )
        data = _load(cfg)
        weeks = WS.build_weeks(data, cfg, {"explore": COMBOS})
        cnt = WS.counts(weeks, cfg.spans)
        WS.check_expected(cnt, cfg.expected)
        res = EV.explore(data, weeks)
        if res["chosen"] is None:
            raise CheckRequired("탐색에서 평가 가능한 주가 없어 식을 고르지 못함")
        rid = new_id(now)
        body = dumps([w for w in weeks if w["span"] == "explore"])
        rec = {
            "schema": SCHEMA["explore"],
            "id": rid,
            "created_at": now.isoformat(),
            "recipe": recipe(cfg),
            "seal": seal(cfg),
            "code": code_hashes(cfg.repo),
            "env": env(),
            "counts": cnt,
            "weeks_sha256": store.sha256_bytes(body),
            "result": res,
        }
        inside(root, root / "explore_weeks", make=True)
        write_once(root, root / "explore_weeks" / f"{rid}.json", body)
        _write(root, root / "explore" / f"{rid}.json", rec)
        return rec


def read_explore(root: Path) -> tuple[str, dict[str, Any]]:
    """탐색 기록(records.read_explore · 엄격 형식 · 탐색 주 기록 해시)."""
    return RS.read_explore(RS.DiskFS(root))


def explore_drift(cfg: Config, xrec: dict[str, Any]) -> list[str]:
    """탐색 기록과 지금이 다른 곳 — 코드 파일 · 봉인 · 환경 · 설정(반박 검토 보통 4)."""
    now_code = norm(code_hashes(cfg.repo))
    then = xrec["code"]
    out = [
        f"코드 {rel}"
        for rel in sorted(set(now_code) | set(then))
        if now_code.get(rel) != then.get(rel)
    ]
    if xrec["seal"] != norm(seal(cfg)):
        out.append("봉인")
    if xrec["env"] != norm(env()):
        out.append("환경")
    if xrec["recipe"] != norm(recipe(cfg)):
        out.append("설정")
    return out


def confirm_weeks(cfg: Config, data: PO.Data, chosen: str) -> list[dict[str, Any]]:
    weeks = WS.build_weeks(data, cfg, {"confirm": (chosen,)})
    return [w for w in weeks if w["span"] == "confirm"]


def prepare(cfg: Config, now: datetime, reason: Optional[str] = None) -> dict[str, Any]:
    """잠금 — 탐색이 고른 식 · 확인 주 기록 · 분모 · 코드 · 환경 · 봉인.

    앞 잠금이 있으면(실패 · 중단 실행 뒤 정정 포함) 사유 필요 · 탐색 뒤 바뀐 곳(코드 · 봉인 · 환경 · 설정)이 있으면
    사유 필요(바뀐 곳은 잠금에 남김) · 고른 식은 늘 탐색 기록 그대로(정정 잠금으로 식을 바꿀 수 없음).
    OK 실행(결과를 봄)이 있으면 코드 결함 정정일 때만(반박 검토 3):
      사유 필요 · 탐색 뒤 바뀐 곳이 코드뿐(설정 · 봉인 · 환경은 결과를 본 뒤 못 바꿈 — 하위 기간 날짜 등 Q7 잠금)
      · 코드가 앞선 모든 잠금의 코드와 다름(같은 코드로 다시 · 되돌려 다시 잠그기 막음)
    """
    with run_lock(cfg.root) as root:
        xsha, xrec = read_explore(root)
        have = lock_ids(root)
        fs = RS.DiskFS(root)
        # 앞선 잠금도 모두 엄격히(칸이 빠지거나 실행 뒤 바뀐 잠금을 '다른 코드'로 치지 않음 · r4 F15)
        before = {i: RS.read_lock(fs, i)[1] for i in have}
        # 앞선 잠금이 본 탐색 기록 = 지금 탐색 기록(바뀐 탐색 기록의 식으로 다시 잠그지 않음 · r5 반박 검토)
        moved = [i for i in have if before[i]["explore"]["sha256"] != xsha]
        if moved:
            raise CheckRequired(
                f"탐색 기록이 앞선 잠금 때와 다름({', '.join(moved)}) — 잠그지 않음"
            )
        runs = {
            lid: {r: run_status(root, lid, r) for r in run_ids(root, lid)}
            for lid in have
        }
        # 결과를 보았을 수 있는 실행(OK · 손상 등 FAILED · STARTED 밖) = 코드 결함 정정 규칙
        done = any(
            st not in ("FAILED", "STARTED")
            for rs in runs.values()
            for st in rs.values()
        )
        drift = explore_drift(cfg, xrec)
        if done:
            if not reason:
                raise CheckRequired(
                    "확인 실행이 이미 끝남(OK) — 다시 잠그려면 코드 결함 정정 사유가 필요(--reason)"
                )
            other = [x for x in drift if not x.startswith("코드 ")]
            if other:
                raise CheckRequired(
                    f"확인 실행이 이미 끝남(OK) · 코드 밖이 바뀜({' · '.join(other)}) — 결과를 본 뒤 설정 · 자료는 바꾸지 않는다"
                )
            now_code = norm(code_hashes(cfg.repo))
            if any(before[i]["code"] == now_code for i in have):
                raise CheckRequired(
                    "확인 실행이 이미 끝남(OK) · 코드가 앞선 잠금과 같음 — 다시 잠그지 않는다"
                )
        if have and not reason:
            raise CheckRequired(
                "잠금이 이미 있음 — 다시 잠그려면 사유가 필요(--reason)"
            )
        if drift and not reason:
            raise CheckRequired(
                f"탐색 뒤 바뀜({' · '.join(drift)}) — 사유 없이 잠그지 않는다"
            )
        chosen = xrec["result"]["chosen"]
        data = _load(cfg)
        weeks = confirm_weeks(cfg, data, chosen)
        cnt = WS.counts(weeks, {"confirm": cfg.spans["confirm"]})
        WS.check_expected(
            cnt, {k: v for k, v in (cfg.expected or {}).items() if k == "confirm"}
        )
        rid = new_id(now)
        if any(
            rid <= i for i in _ids(root, "locks")
        ):  # 시계가 뒤로 가면 새 잠금이 마지막이 아님(반박 검토 N12)
            raise CheckRequired(f"새 잠금 id {rid} 가 마지막 순서가 아님(시계 확인)")
        body = dumps(weeks)
        lock = {
            "schema": SCHEMA["lock"],
            "id": rid,
            "created_at": now.isoformat(),
            "reason": reason,
            "previous_lock": have[-1] if have else None,
            "previous_runs": runs,
            "explore": {"id": xrec["id"], "sha256": xsha},
            "explore_drift": drift,
            "chosen": chosen,
            "recipe": recipe(cfg, chosen),
            "seal": seal(cfg),
            "code": code_hashes(cfg.repo),
            "env": env(),
            "counts": cnt,
            "weeks_sha256": store.sha256_bytes(body),
        }
        # 쓸 잠금도 읽기와 같은 엄격 검사(쓴 잠금을 다음 잠금 · 검산이 못 읽는 일 없게 · r4 F15)
        bad = RS.lock_shape(norm(lock), rid)
        if bad:
            raise CheckRequired(f"쓸 잠금 기록이 읽기 검사를 통과하지 못함: {bad[0]}")
        d = root / "locks" / rid
        inside(root, d, make=True)
        write_once(root, d / "weeks.json", body)
        _write(root, d / "lock.json", lock)
        return lock


def latest_lock(root: Path) -> tuple[str, dict[str, Any]]:
    """마지막 잠금(records.latest_lock · 엄격 형식)."""
    return RS.latest_lock(RS.DiskFS(root))


def _failed(
    root: Path, d: Path, rid: str, lid: str, now: datetime, e: BaseException
) -> None:
    with contextlib.suppress(Exception):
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
            },
        )


def run(cfg: Config, now: datetime) -> dict[str, Any]:
    """확인 실행 — 잠금과 같은 입력일 때만 · 잠금마다 한 번 · 범위마다 판정."""
    with run_lock(cfg.root) as root:
        lid, lock = latest_lock(root)
        if run_ids(root, lid):
            raise CheckRequired(
                "이 잠금으로 이미 실행함 — 다시 실행은 사유를 적은 새 잠금으로만"
            )
        if lock["code"] != norm(code_hashes(cfg.repo)):
            raise CheckRequired("코드가 잠금과 다름")
        if lock["env"] != norm(env()):
            raise CheckRequired("환경이 잠금과 다름")
        if lock["recipe"] != norm(recipe(cfg, lock["chosen"])):
            raise CheckRequired("설정이 잠금과 다름")
        data = _load(cfg)
        if lock["seal"] != norm(seal(cfg)):
            raise CheckRequired("봉인 판이 잠금과 다름")
        weeks = confirm_weeks(cfg, data, lock["chosen"])
        body = dumps(weeks)
        if store.sha256_bytes(body) != lock["weeks_sha256"]:
            raise CheckRequired("주 기록이 잠금과 다름")
        try:  # 판과 같은 분류 — 링크 · 파일 아님 · 읽을 수 없음 = 확인 필요(D5)
            locked_weeks = RS.DiskFS(root).read(f"locks/{lid}/weeks.json")
        except OSError as e:
            raise CheckRequired(f"잠금 주 기록 파일을 읽을 수 없음: {lid}") from e
        if locked_weeks != body:
            raise CheckRequired("잠금 주 기록 파일이 다시 만든 주 기록과 다름")
        rid = new_id(now)
        d = root / "locks" / lid / "runs" / rid
        inside(root, d, make=True)
        # 계산 직전 표지 — 이것이 있으면 이 잠금은 쓰인 것(실패 기록을 못 남겨도 다시 실행 거부)
        write_once(
            root,
            d / "started.json",
            dumps({"id": rid, "lock": lid, "at": now.isoformat()}),
        )
        try:
            res = EV.evaluate(data, weeks, lock["chosen"])
            for (
                r
            ) in (
                RANGES
            ):  # 교체 분모 = 잠금 분모(가격 결과가 바꾸지 못함 · 검증자 r1 F3)
                want = lock["counts"]["confirm"][r]["turn_pairs"]
                got = {k: s["turn_weeks"] for k, s in res["summary"][r].items()}
                if any(v != want for v in got.values()):
                    raise CheckRequired(f"{r} 교체 분모 {got} ≠ 잠금 {want}")
            report = make_report(lock, res, weeks)
            files = {
                "rows.json": dumps(res["rows"]),
                "report.json": dumps(report),
                "report.md": report_md(report).encode("utf-8"),
            }
            hashes = {name: write_once(root, d / name, b) for name, b in files.items()}
            run_rec = {
                "schema": SCHEMA["run"],
                "id": rid,
                "lock": lid,
                "status": "OK",
                "created_at": now.isoformat(),
                "files": hashes,
                # 잠금 기록 전체(코드 해시 · 정정 이력 · 설정)를 실행 때 고정 — 검산이 대조(반박 검토 4)
                "lock_sha256": store.sha256_bytes(
                    RS.DiskFS(root).read(f"locks/{lid}/lock.json")
                ),
            }
            _write(root, d / "run.json", run_rec)
        except BaseException as e:  # Ctrl-C · 쓰기 실패 포함(반박 검토 치명 2)
            _failed(root, d, rid, lid, now, e)
            raise
        return {"run": run_rec, "report": report}


def worked_case(
    weeks: list[dict[str, Any]], rows: list[dict[str, Any]], cid: str
) -> dict[str, Any]:
    """손 계산 사례(AC2) — 범위마다 두 식 선정이 다르고 평가된 첫 확인 주의 근거 전부."""
    by = {x["signal"]: x for x in rows}
    out: dict[str, Any] = {}
    for r in RANGES:
        out[r] = None
        for w in weeks:
            rg = w["ranges"].get(r) or {}
            row = (by.get(w["signal"]) or {}).get("ranges", {}).get(r)
            if w["status"] != "OK" or rg.get("status") != "OK" or row is None:
                continue
            if set(rg["base"]) == set(rg["exp"][cid]) or row["base"]["d"] is None:
                continue
            out[r] = {
                "signal": w["signal"],
                "entry": w["entry"],
                "exit": w["exit"],
                "n_pop": w["n_pop"],
                "lags": w["lags"],
                "n_range": rg["n_range"],
                "n_comp": rg["n_comp"],
                "base": rg["base"],
                "exp": rg["exp"][cid],
                "order_base": rg["order_base"],
                "order_exp": rg["order_exp"],
                "scores": rg["scores"],
                "picks": rg["picks"],
                "eval": {
                    k: row["base"][k] for k in ("ret_base", "ret_exp", "d", "kodex")
                },
            }
            break
    return out


def make_report(
    lock: dict[str, Any], res: dict[str, Any], weeks: list[dict[str, Any]]
) -> dict[str, Any]:
    w, k = combo_of(lock["chosen"])
    return {
        "schema": SCHEMA["report"],
        "lock": lock["id"],
        "chosen": lock["chosen"],
        "formula": f"(1 − {w:g}) × 월간 점수 + {w:g} × {k}주 순위 개선 점수",
        "summary": res["summary"],
        "judge": res["judge"],
        "counts": lock["counts"],
        "worked_case": worked_case(weeks, res["rows"], lock["chosen"]),
        "note": PRICE_NOTE,
    }


def _pp(v: Optional[float]) -> str:
    return "—" if v is None else f"{v * 100:+.3f}%p"


def _n(v: Optional[float]) -> str:
    return "—" if v is None else f"{v:.2f}"


def report_md(rep: dict[str, Any]) -> str:
    lines = [
        f"# POC7-05 확인 실행 보고(잠금 {rep['lock']})",
        "",
        f"- 실험식: {rep['formula']}",
        f"- {rep['note']}",
        "",
    ]
    for r in RANGES:
        s, j = rep["summary"][r]["base"], rep["judge"][r]
        b = s["bootstrap"]
        wc = rep["worked_case"][r]
        lines += [
            f"## {RANGE_LABEL[r]}",
            "",
            f"- 판정: **{j['label']}**",
            f"- 예정 주 {s['scheduled']} · 유효 주 {s['valid']}"
            f" · 선정 부족 {s['few']} · 가격 미확인 {s['invalid']}",
            f"- Δ(실험식 − 기존식 · 주당 · 비용 후) {_pp(s['delta'])}"
            f" · 95% 구간 {_pp(b['lo'])} ~ {_pp(b['hi'])}",
            f"- 선택이 바뀐 유효 주 {s['diff_weeks']}"
            f" · 하위 기간 양수 {s['sub_wins']}/{len(s['subs'])}",
            f"- 평균 교체 수 기존식 {_n(s['turn_base_mean'])}"
            f" · 실험식 {_n(s['turn_exp_mean'])}"
            f" · 증가 {_n(s['turn_more'])}({s['turn_weeks']}주)",
            f"- 손 계산 사례: {wc['signal'] if wc else '없음'}",
            "",
        ]
    return "\n".join(lines) + "\n"
