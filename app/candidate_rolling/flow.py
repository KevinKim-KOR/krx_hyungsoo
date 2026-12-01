"""기록 흐름 — 분모 세기 → 잠금 → 실행(잠금마다 한 번) · 기록 = 새 파일만 · 원자적(PLAN V1 §4).

```text
count   봉인 → 주 기록(선정까지 · 가격 평가 없음) → 분모 + 달력 창 셈 → counts/<id>.json
lock    분모 = protocol.EXPECTED(결과를 보기 전 고정) · 앞 잠금이 있으면 사유 필요
        → locks/<id>/weeks.json · lock.json(설정 · 판정 수치 · 동률 기준 · 코드 · 환경 · 봉인 · 분모 · 주 기록 해시)
run     마지막 잠금 · 실행 폴더 없음 · 코드 · 환경 · 설정 · 봉인 · 주 기록이 잠금과 같을 때만
        → run/started.json → deltas · choices · rows · report.json · report.md → run.json(OK · 해시)
        중단 · 오류 = run.json(FAILED) · 못 남기면 run.json 없음(STARTED) → 다시 하려면 사유를 적은 새 잠금
check   AC1 대조는 crosscheck.py(r4 · PLAN 600줄 목표 · KS-10)
모든 쓰기  연구 폴더 파일 잠금(.run.lock) 안에서
```
"""

from __future__ import annotations

import contextlib
import importlib.metadata
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from app.candidate_compare import population as PO
from app.candidate_compare.flow import run_lock
from app.candidate_rolling import records as RR
from app.candidate_rolling import study as ST
from app.candidate_rolling import window as WN
from app.candidate_rolling.protocol import (
    CODE_FILES,
    COMPARISONS,
    PAIRSET,
    PRICE_NOTE,
    RANGES,
    SCHEMA,
    SLOT_STATES,
    CheckRequired,
    Config,
    recipe,
)
from app.candidate_scoring import flow as F5
from app.candidate_scoring import weeks as WS
from app.entry_timing.protocol import dumps, inside, new_id, write_once
from app.ml_evidence import store

WORKED = "2023-10-06"  # AC2 손 검산 주(창에 결과 공개 전 자리가 있는 실제 경계 사례)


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
    return json.loads(dumps(obj))


def seal(cfg: Config) -> dict[str, Any]:
    return F5.seal(cfg.scoring())


def load(cfg: Config) -> PO.Data:
    return PO.load(cfg.scoring().compare())


def _write(root: Path, path: Path, obj: Any) -> str:
    inside(root, path.parent, make=True)
    return write_once(root, path, dumps(obj))


def window_counts(axis: list[str], cfg: Config, span: str) -> dict[str, Any]:
    """달력만 — 기간 span 의 기준 주마다 예정 자리 수 · 결과 공개 전 자리."""
    ms = WN.metas(axis)
    lo, hi = cfg.spans[span]
    ts = [m["signal"] for m in ms if lo <= m["signal"] <= hi]
    short, not_yet = 0, []
    for t in ts:
        sl = WN.slots(ms, t, cfg.window)
        short += int(len(sl) < cfg.window)
        not_yet += [[t, s["signal"]] for s in sl if not s["available"]]
    return {"weeks": len(ts), "short": short, "not_yet": not_yet}


def counts(data: PO.Data, weeks: list[dict[str, Any]], cfg: Config) -> dict[str, Any]:
    return {
        "weeks": WS.counts(weeks, cfg.spans),
        "window": window_counts(list(data.axis), cfg, "confirm"),
    }


def count(cfg: Config, now: datetime) -> dict[str, Any]:
    """분모 — 가격 평가 없이 주 기록 · 범위 · 공통 후보군 · 선정 · 달력 창까지."""
    with run_lock(cfg.root) as root:
        data = load(cfg)
        weeks = ST.build_weeks(data, cfg)
        rid = new_id(now)
        rec = {
            "schema": SCHEMA["count"],
            "id": rid,
            "created_at": now.isoformat(),
            "seal": seal(cfg),
            "counts": counts(data, weeks, cfg),
            "code": code_hashes(cfg.repo),
        }
        _write(root, root / "counts" / f"{rid}.json", rec)
        return rec


SEEN = ("OK", "RESULTS", "BROKEN")  # 결과를 보았을 수 있는 실행 상태


def _relock_guard(fs: Any, prev: list[str], rec: dict[str, Any]) -> None:
    """결과를 본 뒤의 정정 잠금 = 코드 결함 정정만(POC7-05 prepare 와 같은 규칙 · 반박 검토 1).

    앞 잠금 가운데 실행이 결과를 보았을 수 있으면(OK · RESULTS · BROKEN): 그 잠금들과 설정 · 봉인 · 환경 · 분모가
    같아야 하고, 코드는 앞선 모든 잠금과 달라야 한다 — 결과를 보고 기준(52 · 42 · 비중 · 판정 수치)을 바꿔
    두 번째 '공식' 실행을 만드는 길을 막는다. 결과를 보지 않은 실패 · 중단 뒤에는 사유만 있으면 된다."""
    seen = [p for p in prev if RR.run_state(fs, p) in SEEN]
    if not seen:
        return
    for p in prev:
        _, pl = RR.read_lock(fs, p)
        if p in seen and any(
            pl[k] != rec[k] for k in ("recipe", "seal", "env", "counts")
        ):
            raise CheckRequired(
                f"결과를 본 잠금({p}) 뒤에는 설정 · 봉인 · 환경 · 분모를 바꿀 수 없음 — 코드 결함 정정만"
            )
        if pl["code"] == rec["code"]:
            raise CheckRequired(
                f"코드가 앞 잠금({p})과 같음 — 결과를 본 뒤의 정정 잠금은 코드 결함 정정만"
            )


def lock(cfg: Config, now: datetime, reason: Optional[str] = None) -> dict[str, Any]:
    """잠금 — 분모가 기대값과 같을 때만 · 앞 잠금이 있으면 사유(정정 잠금) · 결과를 본 뒤면 코드 결함 정정만."""
    with run_lock(cfg.root) as root:
        fs = RR.DiskFS(root)
        prev = RR.ids(fs, "locks", dirs=True) if fs.kind("locks") else []
        if prev and not reason:
            raise CheckRequired("앞 잠금이 있음 — 다시 잠그려면 사유(--reason)")
        if reason and not prev:
            raise CheckRequired("앞 잠금이 없는데 사유를 적음")
        if cfg.expected is None:
            raise CheckRequired(
                "분모 기대값이 비어 있음 — count 실측을 protocol.EXPECTED 에 적은 뒤"
            )
        data = load(cfg)
        weeks = ST.build_weeks(data, cfg)
        cnt = norm(counts(data, weeks, cfg))
        if cnt != norm(cfg.expected):
            raise CheckRequired(
                "분모가 기대값과 다름 — 결과를 보기 전 고정한 값과 맞춰야 잠금"
            )
        lid = new_id(now)
        if prev and lid <= prev[-1]:
            raise CheckRequired("새 잠금 id 가 마지막 순서가 아님(시계 확인)")
        body = dumps(weeks)
        rec = {
            "schema": SCHEMA["lock"],
            "id": lid,
            "created_at": now.isoformat(),
            "reason": reason,
            "previous_lock": prev[-1] if prev else None,
            "previous_run": RR.run_state(fs, prev[-1]) if prev else None,
            "recipe": recipe(cfg),
            "seal": seal(cfg),
            "code": code_hashes(cfg.repo),
            "env": env(),
            "counts": cnt,
            "weeks_sha256": store.sha256_bytes(body),
        }
        _relock_guard(fs, prev, norm(rec))
        bad = RR.lock_shape(norm(rec), lid)
        if bad:
            raise CheckRequired(f"잠금 형식: {bad[0]}")
        d = root / "locks" / lid
        inside(root, d, make=True)
        write_once(root, d / "weeks.json", body)
        _write(root, d / "lock.json", rec)
        return rec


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


def _check_turns(sm: dict, lk: dict) -> None:
    """교체 분모 = 잠금 분모(가격 결과가 바꾸지 못함 · 연속 예정 신호 주가 모두 선정 OK)."""
    for r in RANGES:
        want = lk["counts"]["weeks"]["confirm"][r]["turn_pairs"]
        for name, per in sm[r].items():
            got = {k: s["turn_weeks"] for k, s in per.items()}
            if any(v != want for v in got.values()):
                raise CheckRequired(f"{r} {name} 교체 분모 {got} ≠ 잠금 {want}")


def worked_case(ch: dict, res: dict) -> dict[str, Any]:
    """AC2 손 검산 사례 — 실제 경계 주(없으면 결과 공개 전 자리가 있는 첫 주 · 그것도 없으면 첫 주)."""
    ts = list(ch)
    pick = (
        WORKED
        if WORKED in ch
        else next(
            (t for t in ts if any(s["state"] == "NOT_YET" for s in ch[t]["slots"])),
            ts[0] if ts else None,
        )
    )
    if pick is None:
        return {}
    c = ch[pick]
    return {
        **c,
        "slots": [
            {**s, "d": res[s["signal"]]["d"] if s["state"] == "USED" else None}
            for s in c["slots"]
        ],
    }


def run(cfg: Config, now: datetime) -> dict[str, Any]:
    """실행 — 잠금과 같은 입력일 때만 · 잠금마다 한 번 · 범위마다 판정."""
    with run_lock(cfg.root) as root:
        fs = RR.DiskFS(root)
        lid, lk = RR.latest_lock(fs)
        if RR.run_state(fs, lid) != "NONE":
            raise CheckRequired(
                "이 잠금으로 이미 실행함 — 다시 실행은 사유를 적은 새 잠금으로만"
            )
        if lk["code"] != norm(code_hashes(cfg.repo)):
            raise CheckRequired("코드가 잠금과 다름")
        if lk["env"] != norm(env()):
            raise CheckRequired("환경이 잠금과 다름")
        if lk["recipe"] != norm(recipe(cfg)):
            raise CheckRequired("설정이 잠금과 다름")
        data = load(cfg)
        if lk["seal"] != norm(seal(cfg)):
            raise CheckRequired("봉인 판이 잠금과 다름")
        weeks = ST.build_weeks(data, cfg)
        body = dumps(weeks)
        if store.sha256_bytes(body) != lk["weeks_sha256"]:
            raise CheckRequired("주 기록이 잠금과 다름")
        try:
            locked = fs.read(f"locks/{lid}/weeks.json")
        except OSError as e:
            raise CheckRequired(f"잠금 주 기록 파일을 읽을 수 없음: {lid}") from e
        if locked != body:
            raise CheckRequired("잠금 주 기록 파일이 다시 만든 주 기록과 다름")
        rid = new_id(now)
        d = root / "locks" / lid / "run"
        inside(root, d, make=True)
        write_once(
            root,
            d / "started.json",
            dumps({"id": rid, "lock": lid, "at": now.isoformat()}),
        )
        try:
            evals = ST.evaluate(data, weeks)
            res = ST.results(weeks, evals)
            ch = ST.choices(list(data.axis), weeks, res, cfg, "confirm")
            rs = ST.rows(weeks, evals, ch)
            sm = ST.summaries(rs)
            _check_turns(sm, lk)
            report = {
                "schema": SCHEMA["report"],
                "lock": lid,
                "run": rid,
                "created_at": now.isoformat(),
                "note": PRICE_NOTE,
                "selection": ST.selection_stats(
                    ch, [x["signal"] for x in rs if x["status"] == "OK"]
                ),
                "summary": sm,
                "judge": {r: ST.judge(sm[r]) for r in RANGES},
                "worked": worked_case(ch, res),
            }
            files = {
                "deltas.json": dumps(
                    {
                        "schema": SCHEMA["deltas"],
                        "calendar": list(data.axis),
                        "weeks": res,
                    }
                ),
                "choices.json": dumps(ch),
                "rows.json": dumps(rs),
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
                "lock_sha256": RR.sha(fs.read(f"locks/{lid}/lock.json")),
            }
            bad = RR.run_shape(norm(run_rec), lid)
            if bad:
                raise CheckRequired(f"실행 기록 형식: {bad[0]}")
            _write(root, d / "run.json", run_rec)
        except BaseException as e:  # Ctrl-C · 쓰기 실패 포함
            _failed(root, d, rid, lid, now, e)
            raise
        return {"run": run_rec, "report": report}


def _pp(v: Optional[float]) -> str:
    return "—" if v is None else f"{v * 100:+.3f}%p"


def _turn(v: Optional[float]) -> str:
    return "—" if v is None else f"{v:+.3f}"


def report_md(rep: dict[str, Any]) -> str:
    sel = rep["selection"]
    lines = [
        "# POC7-07 가중치 재선택 · 공식 실행 보고",
        "",
        f"- 잠금 `{rep['lock']}` · 실행 `{rep['run']}` · {rep['note']}",
        f"- 선택: 주 {sel['weeks']} · "
        + " · ".join(f"{c} {n}" for c, n in sel["chosen"].items())
        + f" · 기본값 {sel['default']} · 바뀐 횟수 {sel['switches']} · 쓴 주 최소 {sel['n_used_min']}",
        "",
    ]
    for r in RANGES:
        j = rep["judge"][r]
        lines += [
            f"## {r} — {j['label']}",
            "",
            "| 비교 | 평가 주 | 평균 차이 | 95% 구간 | 상위 5주 제외 | 달라진 주 | 교체 증가 |",
            "|---|---|---|---|---|---|---|",
        ]
        for name in list(COMPARISONS) + [PAIRSET]:
            s = rep["summary"][r][name]["base"]
            b = s["bootstrap"]
            lines.append(
                f"| {name} | {s['valid']}/{s['scheduled']} | {_pp(s['delta'])} | "
                f"{_pp(b['lo'])} ~ {_pp(b['hi'])} | {_pp(s['top_excluded'])} | "
                f"{s['diff_weeks']} | {_turn(s['turn_more'])} |"
            )
        lines.append("")
    lines.append(
        "자리 상태: " + " · ".join(f"{k} = {v}" for k, v in SLOT_STATES.items())
    )
    return "\n".join(lines) + "\n"
