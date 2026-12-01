"""독립 검산 — 실행 쪽(행렬 · study · window · weeks)을 부르지 않고 다른 길로 다시 계산해 칸마다 대조(AC3).

```text
주 기록   POC7-05 recompute.weeks(봉인 reader 계열 · 정수 분자) → 잠금 weeks.json 바이트와 같아야 함
묶음      POC7-03 recompute_weeks._basket(reader 계열 · 종목코드 순) · KODEX 200 = 합성 시가 · 같은 구간
창        거래일 위치로(신호 위치 + 6 ≤ 기준 위치 = 예정 · + 6 < 기준 위치 = 사용 가능) · 오래된 주부터 합
요약      POC7-05 recompute_judge.summary(실행 쪽 summarize 와 다른 구현) · 판정은 여기서 따로
대조      실행 결과 파일 다섯을 빠짐없이(r1 F2) — 소수 1e-12 · 칸 목록까지
          deltas.json 전체 · choices.json · rows.json · report.json 전체(형식 · 잠금 · 실행 · 시각 · 가격 안내 ·
          선택 통계 · 요약 · 판정 · 손 검산 사례 worked) · report.md = 검증된 report.json 을 이 모듈의
          보고 글 함수(실행 쪽 report_md 를 부르지 않음)로 쓴 글과 바이트 같음
          + 잠금 설정 = 지금 설정 · 잠금 주 기록 파일 해시 = 잠금 해시
기록      verify/<id>.json — id 는 앞 기록들 뒤 이름(시계가 뒤로 가도 쓴 순서 = 이름 순서 · r1 F3)
```
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Optional

from app.candidate_compare import recompute_weeks as RW
from app.candidate_compare.flow import run_lock
from app.candidate_rolling import records as RR
from app.candidate_rolling.flow import (
    WORKED,
)  # 손 검산 주 이름(상수)만 — 실행 쪽 계산은 부르지 않음
from app.candidate_rolling.protocol import (
    BASE,
    CLOSE_AT,
    COMBOS,
    COMPARISONS,
    DEFAULT,
    KEYS,
    OPEN_AT,
    PAIRSET,
    PRICE_NOTE,
    PUBLISH_AT,
    RANGES,
    ROLL,
    SCHEMA,
    SLOT_STATES,
    TIE_EPS,
    TIE_ORDER,
    VERDICTS,
    Config,
    recipe,
)
from app.candidate_scoring import recompute as RC
from app.candidate_scoring import recompute_judge as RJ
from app.candidate_scoring.protocol import BENCH, DIFF_WEEKS_MIN, HOLD_DAYS
from app.entry_timing.protocol import dumps, inside, write_once
from app.candidate_scoring import records as RS

TOL = 1e-12
METHODS = (BASE,) + COMBOS


def _evaluate(src: RW.Src, ws: list[dict]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for w in ws:
        if w["status"] != "OK":
            continue
        lo = src.axis.index(w["entry"])
        days = src.axis[lo:][:HOLD_DAYS]
        per: dict[str, Any] = {}
        for r in RANGES:
            rg = w["ranges"][r]
            if rg["status"] != "OK":
                per[r] = {"status": rg["status"]}
                continue
            pk = {BASE: rg["base"], **{c: rg["exp"][c] for c in COMBOS}}
            g: dict[str, Any] = {"status": "OK", "picks": pk}
            for key, (cost, alt) in KEYS.items():
                o1 = src.open_star(BENCH, w["entry"])
                o2 = src.open_star(BENCH, w["exit"])
                kx = (
                    o2 * (1.0 - cost) / (o1 * (1.0 + cost)) - 1.0
                    if o1 is not None
                    and o2 is not None
                    and src.seg(BENCH, w["entry"]) == src.seg(BENCH, w["exit"])
                    else None
                )
                bs = {
                    m: RW._basket(
                        src, sorted(pk[m]), w["entry"], w["exit"], days, cost, alt
                    )
                    for m in METHODS
                }
                g[key] = {
                    "ret": {m: bs[m]["ret"] for m in METHODS},
                    "slots": {m: bs[m]["slots"] for m in METHODS},
                    "kodex": kx,
                }
            per[r] = g
        out[w["signal"]] = per
    return out


def _results(ws: list[dict], ev: dict[str, dict]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for w in ws:
        s = w["signal"]
        if w["status"] != "OK":
            out[s] = {"state": "IMMATURE" if w["status"] == "IMMATURE" else "WEEK"}
        elif any(ev[s][r]["status"] != "OK" for r in RANGES):
            out[s] = {"state": "FEW"}
        elif any(v is None for r in RANGES for v in ev[s][r]["base"]["ret"].values()):
            out[s] = {"state": "PRICE"}
        else:
            d: dict[str, dict] = {}
            for r in RANGES:
                g = ev[s][r]
                base = g["base"]["ret"][BASE]
                d[r] = {
                    c: (
                        0.0
                        if sorted(g["picks"][c]) == sorted(g["picks"][BASE])
                        else g["base"]["ret"][c] - base
                    )
                    for c in COMBOS
                }
            out[s] = {"state": "USED", "d": d}
    return out


def _signal_positions(axis: list[str]) -> list[int]:
    """ISO 주마다 마지막 거래일 위치(달력 끝 주는 다음 날을 모르니 뺌)."""
    groups: dict[tuple, int] = {}
    for i, d in enumerate(axis):
        y, wk, _ = datetime.fromisoformat(d).isocalendar()
        groups[(y, wk)] = i
    last = max(groups.values())
    return sorted(i for i in groups.values() if i != last)


def _choose(
    ti: int, axis: list[str], sig: list[int], res: dict, cfg: Config
) -> dict[str, Any]:
    sched = [i for i in sig if i < ti and i + 1 + HOLD_DAYS <= ti]
    while len(sched) > cfg.window:
        sched.pop(0)
    slots = []
    for i in sched:
        x = i + 1 + HOLD_DAYS
        if not x < ti:
            st = "NOT_YET"
        else:
            got = res.get(axis[i])
            st = (
                "AFTER_SEALED"
                if got is None or got["state"] == "IMMATURE"
                else got["state"]
            )
        slots.append(
            {
                "signal": axis[i],
                "exit": axis[x],
                "exit_at": f"{axis[x]}T{OPEN_AT}",
                "avail_at": (
                    f"{axis[x + 1]}T{PUBLISH_AT}" if x + 1 < len(axis) else None
                ),
                "available": x < ti,
                "state": st,
            }
        )
    used = [s["signal"] for s in slots if s["state"] == "USED"]
    means = {
        r: {
            c: (sum(res[u]["d"][r][c] for u in used) / len(used) if used else None)
            for c in COMBOS
        }
        for r in RANGES
    }
    score = {
        c: (
            None
            if any(means[r][c] is None for r in RANGES)
            else sum(means[r][c] for r in RANGES) / len(RANGES)
        )
        for c in COMBOS
    }
    ties: list[str] = []
    if len(used) < cfg.min_valid:
        chosen, short = DEFAULT, True
    else:
        top = max(score[c] for c in COMBOS)
        ties = [c for c in TIE_ORDER if top - score[c] <= TIE_EPS]
        chosen, short = ties[0], False
    return {
        "signal": axis[ti],
        "close_at": f"{axis[ti]}T{CLOSE_AT}",
        "slots": slots,
        "n_scheduled": len(slots),
        "n_used": len(used),
        "means": means,
        "score": score,
        "ties": ties,
        "chosen": chosen,
        "default": short,
    }


def _rows(ws: list[dict], ev: dict[str, dict], ch: dict[str, dict]) -> list[dict]:
    out = []
    for w in ws:
        if w["span"] != "confirm":
            continue
        c = ch[w["signal"]]["chosen"]
        row: dict[str, Any] = {
            "signal": w["signal"],
            "sub": w["sub"],
            "status": w["status"],
            "chosen": c,
            "default": ch[w["signal"]]["default"],
            "ranges": {},
        }
        if w["status"] == "OK":
            for r in RANGES:
                g = ev[w["signal"]][r]
                if g["status"] != "OK":
                    row["ranges"][r] = {"status": g["status"]}
                    continue
                y: dict[str, Any] = {
                    "status": "OK",
                    "picks": {**g["picks"], ROLL: g["picks"][c]},
                }
                for key in KEYS:
                    k = g[key]
                    y[key] = {
                        "ret": {**k["ret"], ROLL: k["ret"][c]},
                        "slots": {**k["slots"], ROLL: k["slots"][c]},
                        "kodex": k["kodex"],
                        "all": all(k["ret"][m] is not None for m in METHODS),
                    }
                row["ranges"][r] = y
        out.append(row)
    return out


def _as_pair(rows: list[dict], a: str, b: str, key: str, pair: bool) -> list[dict]:
    """비교 행(POC7-05 모양) — 따로 쓴 변환(실행 쪽 study.shaped 를 부르지 않음)."""
    out, last = [], {r: None for r in RANGES}
    for x in rows:
        y: dict[str, Any] = {
            "signal": x["signal"],
            "sub": x["sub"],
            "status": x["status"],
            "ranges": {},
        }
        if x["status"] == "OK":
            for r in RANGES:
                g = x["ranges"][r]
                if g["status"] != "OK":
                    y["ranges"][r] = {
                        key: {"status": g["status"], "d": None},
                        "turn_base": None,
                        "turn_exp": None,
                    }
                    last[r] = None
                    continue
                k = g[key]
                ok = (
                    (k["ret"][a] is not None and k["ret"][b] is not None)
                    if pair
                    else k["all"]
                )
                same = sorted(g["picks"][a]) == sorted(g["picks"][b])
                e = {
                    "status": "OK" if ok else "INVALID",
                    "same": same,
                    "slots_base": k["slots"][b],
                    "slots_exp": k["slots"][a],
                    "ret_base": k["ret"][b] if ok else None,
                    "ret_exp": k["ret"][a] if ok else None,
                    "d": (0.0 if same else k["ret"][a] - k["ret"][b]) if ok else None,
                }
                if ok:
                    e["kodex"] = k["kodex"]
                p = last[r]
                y["ranges"][r] = {
                    key: e,
                    "turn_base": (
                        None if p is None else len(set(p[b]) - set(g["picks"][b]))
                    ),
                    "turn_exp": (
                        None if p is None else len(set(p[a]) - set(g["picks"][a]))
                    ),
                }
                last[r] = g["picks"]
        else:
            last = {r: None for r in RANGES}
        out.append(y)
    return out


def _judge(sm: dict) -> dict[str, Any]:
    def cond(s: dict) -> dict[str, bool]:
        c = RJ._cond(s)
        c.pop("diff_weeks")
        return c

    def full(key: str) -> dict[str, Any]:
        rb, rf = sm["roll_base"][key], sm["roll_fixed"][key]
        return {
            "data_ok": RJ._ok(rb) and RJ._ok(rf),
            "roll_base": cond(rb),
            "roll_fixed": cond(rf),
            "diff_weeks_fixed": rf["diff_weeks"] >= DIFF_WEEKS_MIN,
        }

    def ok(c: dict) -> bool:
        return (
            c["data_ok"]
            and all(c["roll_base"].values())
            and all(c["roll_fixed"].values())
            and c["diff_weeks_fixed"]
        )

    b, a = full("base"), full("alt")
    ds = [sm["roll_base"]["base"]["delta"], sm["roll_fixed"]["base"]["delta"]]
    if not b["data_ok"]:
        code = "UNDECIDABLE"
    elif any(d is None or d <= 0 for d in ds):
        code = "NOT_OBSERVED"
    elif ok(b) and ok(a):
        code = "CANDIDATE"
    else:
        code = "RETRO"
    return {"code": code, "label": VERDICTS[code], "base": b, "alt": a}


def _cmp(a: Any, b: Any, path: str, bad: list[str], n: list[int]) -> None:
    """같은 모양 · 같은 형식(참거짓 · 정수 · 소수가 서로 다르면 어긋남 · r1 재검토) · 소수 1e-12 ·
    나머지 정확히(키 순서 무관 · 목록 순서 유지)."""
    n[0] += 1
    if isinstance(a, dict) and isinstance(b, dict):
        if set(a) != set(b):
            bad.append(f"{path}: 칸 다름 {sorted(set(a) ^ set(b))[:5]}")
            return
        for k in a:
            _cmp(a[k], b[k], f"{path}.{k}", bad, n)
        return
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            bad.append(f"{path}: 길이 {len(a)} ≠ {len(b)}")
            return
        for i, (x, y) in enumerate(zip(a, b)):
            _cmp(x, y, f"{path}[{i}]", bad, n)
        return
    if type(a) is not type(b):  # 14 ↔ 14.0 · True ↔ 1 도 어긋남(보고 글에 그대로 보임)
        bad.append(
            f"{path}: 형식 {type(a).__name__} ≠ {type(b).__name__} ({a!r} · {b!r})"
        )
        return
    if isinstance(a, float):
        if not math.isclose(a, b, rel_tol=0.0, abs_tol=TOL):
            bad.append(f"{path}: {a} ≠ {b}")
        return
    if a != b:
        bad.append(f"{path}: {a!r} ≠ {b!r}")


def _worked(ch: dict[str, dict], res: dict[str, dict]) -> dict[str, Any]:
    """AC2 손 검산 사례 — 고정 주(없으면 결과 공개 전 자리가 있는 첫 주 · 그것도 없으면 첫 주)를 검산 값으로(r1 F2)."""
    order = sorted(ch)
    if WORKED in ch:
        t: Optional[str] = WORKED
    else:
        t = next(
            (x for x in order if any(s["state"] == "NOT_YET" for s in ch[x]["slots"])),
            order[0] if order else None,
        )
    if t is None:
        return {}
    out = dict(ch[t])
    out["slots"] = [
        dict(s, d=(res[s["signal"]]["d"] if s["state"] == "USED" else None))
        for s in ch[t]["slots"]
    ]
    return out


def _pct(v: Optional[float]) -> str:
    if v is None:
        return "—"
    return "{:+.3f}%p".format(v * 100)


def _num(v: Optional[float]) -> str:
    if v is None:
        return "—"
    return "{:+.3f}".format(v)


def _report_md(rep: dict[str, Any]) -> str:
    """보고 글을 검산 쪽에서 따로 쓴다(실행 쪽 report_md 를 부르지 않음 · r1 F2) — 검증된 report.json 값으로."""
    s = rep["selection"]
    picks = " · ".join("{} {}".format(c, k) for c, k in s["chosen"].items())
    out = [
        "# POC7-07 가중치 재선택 · 공식 실행 보고",
        "",
        "- 잠금 `{}` · 실행 `{}` · {}".format(rep["lock"], rep["run"], rep["note"]),
        "- 선택: 주 {} · {} · 기본값 {} · 바뀐 횟수 {} · 쓴 주 최소 {}".format(
            s["weeks"], picks, s["default"], s["switches"], s["n_used_min"]
        ),
        "",
    ]
    head = "| 비교 | 평가 주 | 평균 차이 | 95% 구간 | 상위 5주 제외 | 달라진 주 | 교체 증가 |"
    for r in RANGES:
        out.append("## {} — {}".format(r, rep["judge"][r]["label"]))
        out += ["", head, "|---|---|---|---|---|---|---|"]
        for name in [*COMPARISONS, PAIRSET]:
            b = rep["summary"][r][name]["base"]
            cells = [
                name,
                "{}/{}".format(b["valid"], b["scheduled"]),
                _pct(b["delta"]),
                "{} ~ {}".format(
                    _pct(b["bootstrap"]["lo"]), _pct(b["bootstrap"]["hi"])
                ),
                _pct(b["top_excluded"]),
                str(b["diff_weeks"]),
                _num(b["turn_more"]),
            ]
            out.append("| " + " | ".join(cells) + " |")
        out.append("")
    states = " · ".join("{} = {}".format(k, v) for k, v in SLOT_STATES.items())
    out.append("자리 상태: " + states)
    return "\n".join(out) + "\n"


def _report(
    snap: dict[str, Any], rc: dict[str, Any], bad: list[str], n: list[int]
) -> None:
    """report.json 전체(칸 목록 포함) · report.md(검증된 report.json 으로 따로 쓴 글과 바이트 같음) — 한 판에서."""
    report = RR.load(snap, "report.json")
    md = snap["raw"]["report.md"]
    want = {
        "schema": SCHEMA["report"],
        "lock": snap["lid"],
        "run": snap["run"]["id"],
        "created_at": snap["run"]["created_at"],
        "note": PRICE_NOTE,
        "selection": rc["selection"],
        "summary": rc["summary"],
        "judge": rc["judge"],
        "worked": _worked(rc["choices"], rc["results"]),
    }
    k = len(bad)
    _cmp(report, RS.loads(dumps(want)), "report", bad, n)
    if len(bad) > k:  # 보고가 틀리면 보고 글은 그 틀린 값으로 다시 쓰지 않는다
        bad.append("report.md: report.json 이 맞지 않아 보고 글은 대조하지 않음")
        return
    text = _report_md(report)
    mine = text.splitlines()
    got = md.decode("utf-8", "replace").splitlines()
    n[0] += max(len(mine), len(got))
    if md != text.encode("utf-8"):
        at = next(
            (i for i, (a, b) in enumerate(zip(got, mine)) if a != b),
            min(len(got), len(mine)),
        )
        bad.append(f"report.md: {at + 1}번째 줄부터 검산 쪽 보고 글과 다름")


def recompute(cfg: Config) -> dict[str, Any]:
    """처음부터 — 주 기록 · 결과 · 선택 · 행 · 요약 · 판정 · 선택 통계."""
    src = RW.Src(cfg.scoring().compare())
    ws = RC.weeks(src, cfg.scoring(), {s: COMBOS for s in cfg.spans})
    ev = _evaluate(src, ws)
    res = _results(ws, ev)
    axis = list(src.axis)
    sig = _signal_positions(axis)
    pos = {d: i for i, d in enumerate(axis)}
    ch = {
        w["signal"]: _choose(pos[w["signal"]], axis, sig, res, cfg)
        for w in ws
        if w["span"] == "confirm"
    }
    rows = _rows(ws, ev, ch)
    summ: dict[str, dict] = {r: {} for r in RANGES}
    for name, (a, b) in list(COMPARISONS.items()) + [(PAIRSET, (DEFAULT, BASE))]:
        for key in KEYS:
            pr = _as_pair(rows, a, b, key, pair=name == PAIRSET)
            for r in RANGES:
                summ[r].setdefault(name, {})[key] = RJ.summary(pr, r, key)
    seq = [ch[x["signal"]] for x in rows if x["status"] == "OK"]
    stats = {
        "weeks": len(seq),
        "chosen": {c: sum(1 for x in seq if x["chosen"] == c) for c in COMBOS},
        "default": sum(1 for x in seq if x["default"]),
        "tie_decided": sum(1 for x in seq if len(x["ties"]) > 1),
        "switches": sum(1 for p, q in zip(seq, seq[1:]) if p["chosen"] != q["chosen"]),
        "not_yet_weeks": [
            x["signal"] for x in seq if any(s["state"] == "NOT_YET" for s in x["slots"])
        ],
        "n_used_min": min((x["n_used"] for x in seq), default=None),
    }
    return {
        "seal": src.seal,
        "weeks": ws,
        "results": res,
        "calendar": axis,
        "choices": ch,
        "rows": rows,
        "summary": summ,
        "judge": {r: _judge(summ[r]) for r in RANGES},
        "selection": stats,
    }


def verify(cfg: Config, now: datetime, got: Optional[dict] = None) -> dict[str, Any]:
    """마지막 잠금의 OK 실행을 독립 재계산과 대조 → verify/<id>.json(MATCH · MISMATCH)."""
    with run_lock(cfg.root) as root:
        fs = RR.DiskFS(root)
        lid, _ = RR.latest_lock(fs)
        # 근거 파일 8개를 한 번씩만 읽은 한 판 — 대조 · 기록 해시가 같은 바이트(r2 F4) · 해석 실패 = 확인 필요(r2 F5)
        snap = RR.snapshot(fs, lid)
        lk, rrec, weeks_raw = snap["lock"], snap["run"], snap["raw"]["weeks.json"]
        rc = got if got is not None else recompute(cfg)
        bad: list[str] = []
        n = [0]
        if RR.sha(weeks_raw) != lk["weeks_sha256"]:
            bad.append("잠금 주 기록 파일 해시가 잠금과 다름")
        if dumps(rc["weeks"]) != weeks_raw:
            bad.append("주 기록이 잠금과 다름")
        if rc["seal"] != lk["seal"]:
            bad.append("봉인 판이 잠금과 다름")
        if lk["recipe"] != RS.loads(dumps(recipe(cfg))):
            bad.append("검산 설정이 잠금 설정과 다름")
        deltas = {
            "schema": SCHEMA["deltas"],
            "calendar": rc["calendar"],
            "weeks": rc["results"],
        }
        _cmp(RR.load(snap, "deltas.json"), RS.loads(dumps(deltas)), "deltas", bad, n)
        _cmp(
            RR.load(snap, "choices.json"),
            RS.loads(dumps(rc["choices"])),
            "choices",
            bad,
            n,
        )
        _cmp(RR.load(snap, "rows.json"), RS.loads(dumps(rc["rows"])), "rows", bad, n)
        _report(snap, rc, bad, n)
        vid = RS.next_id(fs, "verify", now)  # 쓴 순서 = 이름 순서(r1 F3)
        rec = {
            "schema": SCHEMA["verify"],
            "id": vid,
            "created_at": now.isoformat(),
            "lock": lid,
            "run": rrec["id"],
            "status": "MATCH" if not bad else "MISMATCH",
            "checked": n[0],
            "mismatches": bad[:200],
            # 이 검산이 대조한 바로 그 바이트의 해시 8개 — 화면은 같은 판일 때만 결과를 붙인다(r1 F3 · r2 F4)
            "files": dict(snap["sha"]),
        }
        inside(root, root / "verify", make=True)
        write_once(root, root / "verify" / f"{vid}.json", dumps(rec))
        return rec
