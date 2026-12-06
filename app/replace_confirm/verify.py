"""독립 검산 — 실행 쪽 계산 함수 · 상수를 쓰지 않고 봉인 판을 다른 읽기 경로로 다시 계산해 기록의 모든 칸을 대조.

```text
읽기     recompute_weeks.Src(reader 계열 + 원시 OHLCV · 봉인 확인 전후)
         · 실행 쪽 Panel · population · study · 비용 · 순위 상수를 부르지 않음(이 파일의 고정값)
다시 셈  ISO 주 신호 · 1개월 창 · 전체 후보(제외 낱말 · 같은 구간) · A · B · 1개월 · 5거래일 · 두 규칙 · 시작 · 평가 근거
         · 공통 주 값 · 비용별 세 경로 · 요약 · 하위 기간 · 피한 · 놓친 교체 · 분해 · 판정 · 사례 · 분모 · 표시 문구
대조     기록 밖 고정값(ANCHORS · 공식 lock.json · run.json sha256) · lock.json 칸 전부(설정 · 봉인 · 분모 · 환경 ·
         코드 · 보관 파일) · run.json · started.json · 실행 폴더 파일 목록 · 당시 코드 보관(파일 바이트 · 목록 · manifest)
         · weeks.json · report.json 의 최상위 칸 목록과 모든 값(참거짓 · 정수 · 소수 구별 · 목록 순서 그대로)
부트스트랩 = entry_timing.study.bootstrap(잠금 설정이 방법을 이 함수로 고정) · 넣는 주별 값은 여기서 다시 셈
```
"""

from __future__ import annotations

import datetime as dt
import json
from datetime import datetime
from typing import Any, Optional

from app.candidate_compare.recompute_weeks import Src
from app.entry_timing import protocol as EP
from app.entry_timing.study import bootstrap
from app.ml_evidence import store
from app.replace_confirm import flow as FL
from app.replace_confirm import protocol as P

# 이 파일의 고정값(실행 쪽 protocol 과 따로 · 판정서 §2 · PLAN §2 ~ §4)
A_CODE, TOP, RECENT, LOOKBACK = "069500", 30, 5, 30
COSTS = (("c0", 0.0), ("c20", 0.002), ("c40", 0.004))
WORDS = ("인버스", "레버리지", "2배", "합성", "선물")
SCHED = ("SELECTED", "NO_B", "A_MISSING", "RECENT_MISSING")
OFF, REF = "official", "reference"
LOCK_KEYS = {
    "schema", "id", "created_at", "reason", "previous_lock", "recipe", "seal",
    "code", "aux_code", "env", "counts",
}  # fmt: skip
RUN_KEYS = {
    "schema", "id", "lock", "status", "created_at", "files", "lock_sha256", "archive_sha256",
}  # fmt: skip
REPORT_KEYS = {
    "schema", "lock", "run", "created_at", "note", "zero_name", "availability", "scope",
    "monthly_label", "d1m_min", "counts", "summary", "judgment", "cases",
}  # fmt: skip
WEEKS_KEYS = {"schema", "lock", "run", "weeks", "rows"}
RUN_FILES = {"started.json", "weeks.json", "report.json", "run.json"}
# 기록 밖 고정값 — 공식 잠금마다 실행 직후 한 줄(잠금 id → lock.json · run.json sha256). 없으면 일치를 낼 수 없다.
ANCHORS: dict[str, dict[str, str]] = {
    "20261205T181948Z_66757d59": {
        "lock_sha256": "cb6c7391b2b736908087fff868bda6144859986a59aea22d1a35ba42d1808999",
        "run_sha256": "d12140bd95624dd3e32c935cfabbd900eb1e1e00e15cd7f36d0c3424930c8169",
    },
}


def _excluded(name: Optional[str]) -> bool:
    return bool(name) and (any(w in name for w in WORDS) or "2X" in name.upper())


def _wk(d: str) -> tuple[int, int]:
    y, w, _ = dt.date.fromisoformat(d).isocalendar()
    return (y, w)


class Calc:
    """다시 셈 — 날짜 문자열과 종목코드만으로."""

    def __init__(self, src: Src, cfg: P.Config) -> None:
        self.src, self.cfg = src, cfg
        self.axis = src.axis
        self.codes = sorted(src.series)

    def pop(self, d: str, s: str) -> list[tuple[str, float]]:
        out = []
        for code in self.codes:
            a, b = self.src.chain(code, d), self.src.chain(code, s)
            if a is None or b is None or a[1] != b[1]:
                continue
            ser = self.src.series[code]
            if _excluded(ser.name[ser.index[d]]):
                continue
            out.append((code, a[0] / b[0] - 1.0))
        return sorted(out, key=lambda x: (-x[1], x[0]))

    def r5(self, code: str, d0: str, d1: str) -> tuple[Optional[float], Optional[str]]:
        if not (self.src.has(code, d0) and self.src.has(code, d1)):
            return None, "가격 행 없음"
        if self.src.seg(code, d0) != self.src.seg(code, d1):
            return None, "가격 구간 바뀜"
        a, b = self.src.chain(code, d0), self.src.chain(code, d1)
        if a is None or b is None:
            return None, "가격 값 없음"
        return b[0] / a[0] - 1.0, None

    def slot(self, code: str, d1: str, d2: str) -> str:
        if not self.src.has(code, d1):
            return "NO_ROW_START"
        if self.src.open_star(code, d1) is None:
            return "NO_TRADE_START" if self.src.no_trade(code, d1) else "NOT_EXEC_START"
        if not self.src.has(code, d2):
            return "NO_ROW_END"
        if self.src.seg(code, d2) != self.src.seg(code, d1):
            return "SEG_BREAK"
        return "OK" if self.src.chain(code, d2) is not None else "NO_VALUE_END"

    def week(self, n: int, sig: list[int], span: str, sub: Optional[int]) -> dict:
        ax, i = self.axis, sig[n]
        d = ax[i]
        w: dict[str, Any] = {"signal": d, "span": span, "sub": sub, "common": False}
        target = (dt.date.fromisoformat(d) - dt.timedelta(days=LOOKBACK)).isoformat()
        if target < ax[0] or i < RECENT:
            return {**w, "status": "NO_WINDOW"}
        if n + 1 >= len(sig):
            return {**w, "status": "IMMATURE"}
        s = next(x for x in ax[: i + 1] if x >= target)
        d1, d2 = ax[i + 1], ax[sig[n + 1]]
        w.update(
            window=[s, d],
            recent_from=ax[i - RECENT],
            start=d1,
            end=d2,
            hold_days=sig[n + 1] - i,
        )
        if span == REF and d2 > self.cfg.spans[REF][1]:
            return {**w, "status": "BOUNDARY"}
        pop = self.pop(d, s)
        rank = {c: r for r, (c, _) in enumerate(pop, 1)}
        ret = dict(pop)
        b = next((c for c, _ in pop[:TOP] if c != A_CODE), None)
        w.update(
            n_pop=len(pop), head=[[c, r] for c, r in pop[:3]], a_rank=rank.get(A_CODE)
        )
        w.update(b=None, m_swap=False, r_swap=False)
        if A_CODE not in ret:
            return {**w, "status": "A_MISSING"}
        w["a_ret_1m"] = ret[A_CODE]
        if b is None:
            w["status"] = "NO_B"
        else:
            ra, wa = self.r5(A_CODE, w["recent_from"], d)
            rb, wb = self.r5(b, w["recent_from"], d)
            dm = ret[b] - ret[A_CODE]
            w.update(
                b=b, b_rank=rank[b], b_ret_1m=ret[b], d_1m=dm, a_ret_5d=ra, b_ret_5d=rb
            )
            w["m_swap"] = dm > 0
            if ra is None or rb is None:
                why = f"A {wa}" if ra is None else f"B {wb}"
                w.update(m_swap=False, status="RECENT_MISSING", why=why)
                return w
            w.update(d_5d=rb - ra, r_swap=dm > 0 and rb - ra > 0, status="SELECTED")
        need = [A_CODE] + ([b] if w["m_swap"] else [])
        w["avail"] = {c: self.slot(c, d1, d2) for c in need}
        w["common"] = all(v == "OK" for v in w["avail"].values())
        return w

    def weeks(self) -> list[dict[str, Any]]:
        ax = self.axis
        sig = [i for i in range(len(ax) - 1) if _wk(ax[i]) != _wk(ax[i + 1])]
        out = []
        for n, i in enumerate(sig):
            span = next(
                (k for k, (lo, hi) in self.cfg.spans.items() if lo <= ax[i] <= hi), None
            )
            if span is None:
                continue
            sub = None
            if span == OFF:
                subs = enumerate(self.cfg.subs)
                sub = next((q for q, (lo, hi) in subs if lo <= ax[i] <= hi), None)
            out.append(self.week(n, sig, span, sub))
        return out

    def value(self, code: str, d1: str, d2: str) -> dict[str, float]:
        o, c = self.src.open_star(code, d1), self.src.chain(code, d2)[0]
        return {"open": o, "close": c, "v": c / o}


def _paths(va: float, vb: Optional[float], m: bool, r: bool, change: bool) -> dict:
    out = {}
    for name, c in COSTS:
        k = (1.0 - c) / (1.0 + c)
        keep = va - 1.0
        swap = None if vb is None else k * vb - 1.0
        mo = swap if m else keep
        re_ = swap if r else keep
        row = {
            "keep": keep,
            "monthly": mo,
            "recent": re_,
            "D": re_ - mo,
            "G": re_ - keep,
        }
        row["Gm"] = mo - keep
        if change:
            row.update(price=va - vb, cost=(1.0 - k) * vb)
        out[name] = row
    return out


def _avg(xs: list[float]) -> Optional[float]:
    return sum(xs) / len(xs) if xs else None


def _ci(slots: list[Optional[float]]) -> dict[str, Any]:
    b = bootstrap(slots)
    return {k: b[k] for k in ("mean", "lo", "hi", "n_slots", "n_valid", "draws_used")}


def summary(sched: list[dict], by: dict, cost: str, official: bool, nsub: int) -> dict:
    vals = [by[w["signal"]]["paths"][cost] for w in sched if w["signal"] in by]
    out: dict[str, Any] = {"scheduled": len(sched), "common": len(vals)}
    for key in ("D", "G"):
        slots = [
            by[w["signal"]]["paths"][cost][key] if w["signal"] in by else None
            for w in sched
        ]
        out[f"{key}_ci"] = _ci(slots)
    for key in ("keep", "monthly", "recent", "D", "G", "Gm"):
        out[key] = _avg([v[key] for v in vals])
    ch = [
        by[w["signal"]]
        for w in sched
        if w["signal"] in by and by[w["signal"]]["change"]
    ]
    ds = [r["paths"][cost]["D"] for r in ch]
    pos, neg = [x for x in ds if x > 0], [x for x in ds if x < 0]
    pr = sum(r["paths"][cost]["price"] for r in ch)
    co = sum(r["paths"][cost]["cost"] for r in ch)
    n = len(vals)
    out["change"] = {
        "n": len(ch),
        "avoided": {"n": len(pos), "sum": sum(pos), "mean": _avg(pos)},
        "missed": {"n": len(neg), "sum": sum(neg), "mean": _avg(neg)},
        "zero": len(ds) - len(pos) - len(neg),
        "price_sum": pr,
        "cost_sum": co,
        "price_per_week": pr / n if n else None,
        "cost_per_week": co / n if n else None,
    }
    if official:
        out["subs"] = []
        for q in range(nsub):
            sv = [
                by[w["signal"]]["paths"][cost]
                for w in sched
                if w["sub"] == q and w["signal"] in by
            ]
            out["subs"].append(
                {
                    "n": len(sv),
                    "change": sum(1 for r in ch if r["sub"] == q),
                    "D": _avg([v["D"] for v in sv]),
                    "G": _avg([v["G"] for v in sv]),
                }
            )
    return out


def judgment(s: dict[str, dict], cnt: dict[str, Any]) -> dict[str, Any]:
    if cnt["common"] * 5 < cnt["scheduled"] * 4 or cnt["change"] < 26:
        return {
            "verdict": "UNDECIDABLE",
            "label": "판정 불가",
            "conditions": None,
            "failed": [],
        }
    if s["c20"]["D"] <= 0:
        return {
            "verdict": "NOT_OBSERVED",
            "label": "추가 효용 미관측",
            "conditions": None,
            "failed": [],
        }
    cond = {
        "d20_gain": s["c20"]["D"] >= 0.0005,
        "d20_lo": s["c20"]["D_ci"]["lo"] > 0,
        "g20": s["c20"]["G"] >= 0,
        "subs": sum(1 for x in s["c20"]["subs"] if x["D"] is not None and x["D"] > 0)
        >= 2,
        "d40": s["c40"]["D"] > 0,
        "g40": s["c40"]["G"] >= 0,
        "d0": s["c0"]["D"] > 0,
    }
    failed = [label for key, label in P.CRITERIA if not cond[key]]
    v = "RETRO" if failed else "CANDIDATE"
    label = "회고 설명" if failed else "연구 후보"
    return {"verdict": v, "label": label, "conditions": cond, "failed": failed}


def _bump(d: dict[str, int], key: str) -> None:
    d[key] = d.get(key, 0) + 1


def counts(weeks: list[dict], cfg: P.Config) -> dict[str, Any]:
    out = {}
    for span in cfg.spans:
        ws = [w for w in weeks if w["span"] == span]
        sc = [w for w in ws if w["status"] in SCHED]
        com = [w for w in sc if w["common"]]
        chg = [w for w in com if w["m_swap"] and not w["r_swap"]]
        st: dict[str, int] = {}
        holds: dict[str, int] = {}
        days: dict[str, int] = {}
        for w in ws:
            _bump(st, w["status"])
        for w in sc:
            for c, v in (w.get("avail") or {}).items():
                if not w["common"] and v != "OK":
                    _bump(holds, f"{c}:{v}")
        for w in com:
            _bump(days, str(w["hold_days"]))
        out[span] = {
            "weeks": len(ws),
            "scheduled": len(sc),
            "common": len(com),
            "change": len(chg),
            "status": st,
            "holds": holds,
            "monthly_swaps": sum(1 for w in com if w["m_swap"]),
            "recent_swaps": sum(1 for w in com if w["r_swap"]),
            "a_in_top": sum(
                1 for w in sc if w.get("a_rank") is not None and w["a_rank"] <= TOP
            ),
            "same_b_as_prev": sum(
                1 for a, b in zip(sc, sc[1:]) if b["b"] is not None and b["b"] == a["b"]
            ),
            "hold_days": days,
            "change_by_sub": (
                [sum(1 for w in chg if w["sub"] == q) for q in range(len(cfg.subs))]
                if span == OFF
                else None
            ),
            "first": sc[0]["signal"] if sc else None,
            "last": sc[-1]["signal"] if sc else None,
        }
    return out


def recompute(cfg: P.Config) -> dict[str, Any]:
    src = Src(cfg.compare())
    calc = Calc(src, cfg)
    weeks = calc.weeks()
    rows = []
    for w in weeks:
        if not w["common"]:
            continue
        va = calc.value(A_CODE, w["start"], w["end"])
        vb = calc.value(w["b"], w["start"], w["end"]) if w["m_swap"] else None
        chg = w["m_swap"] and not w["r_swap"]
        rows.append(
            {
                "signal": w["signal"],
                "span": w["span"],
                "sub": w["sub"],
                "change": chg,
                "A": va,
                "B": vb,
                "paths": _paths(
                    va["v"], vb["v"] if vb else None, w["m_swap"], w["r_swap"], chg
                ),
            }
        )
    cnt = counts(weeks, cfg)
    summ = {}
    for span in cfg.spans:
        sc = [w for w in weeks if w["span"] == span and w["status"] in SCHED]
        by = {r["signal"]: r for r in rows if r["span"] == span}
        summ[span] = {
            n: summary(sc, by, n, span == OFF, len(cfg.subs)) for n, _ in COSTS
        }
    by_all = {r["signal"]: r for r in rows}
    cases: dict[str, Any] = {"same": None, "change": None}
    for w in weeks:
        if w["span"] == OFF and w["signal"] in by_all:
            key = "change" if by_all[w["signal"]]["change"] else "same"
            cases[key] = cases[key] or {"week": w, "row": by_all[w["signal"]]}
    o = cnt[OFF]
    label = (
        f"월간 우위 교체 · 이 표본에서 {o['common']}주 모두 교체"
        if o["monthly_swaps"] == o["common"]
        else f"월간 우위 교체 · {o['common']}주 중 {o['monthly_swaps']}주 교체"
    )
    d1m = [w["d_1m"] for w in weeks if w["span"] == OFF and w["common"] and "d_1m" in w]
    return {
        "seal": src.seal,
        "weeks": weeks,
        "rows": rows,
        "counts": cnt,
        "summary": summ,
        "judgment": judgment(summ[OFF], cnt[OFF]),
        "cases": cases,
        "monthly_label": label,
        "d1m_min": min(d1m) if d1m else None,
    }


def compare(want: Any, got: Any, path: str, bad: list[str]) -> int:
    """칸 수 — 같은 모양 · 같은 형식(참거짓 · 정수 · 소수 · 문자 · 없음이 다르면 어긋남) · 같은 값."""
    if isinstance(want, dict) and isinstance(got, dict):
        if set(want) != set(got):
            bad.append(f"{path}: 칸 목록 다름 {sorted(set(want) ^ set(got))[:5]}")
            return 1
        return sum(compare(want[k], got[k], f"{path}.{k}", bad) for k in sorted(want))
    if isinstance(want, list) and isinstance(got, list):
        if len(want) != len(got):
            bad.append(f"{path}: 길이 {len(want)} ≠ {len(got)}")
            return 1
        return sum(
            compare(a, b, f"{path}[{n}]", bad)
            for n, (a, b) in enumerate(zip(want, got))
        )
    if type(want) is not type(got) or want != got:
        bad.append(f"{path}: 다시 셈 {want!r} ≠ 기록 {got!r}")
    return 1


def _keys(doc: Any, want: set, name: str, bad: list[str]) -> bool:
    if not isinstance(doc, dict) or set(doc) != want:
        got = sorted(doc) if isinstance(doc, dict) else type(doc).__name__
        bad.append(f"{name}: 최상위 칸 목록이 고정 목록과 다름({got})")
        return False
    return True


def _listing(path: Any) -> set[str]:
    return {
        p.name
        for p in path.iterdir()
        if p.name != ".DS_Store" and not p.name.startswith("._")
    }


def _records(
    root: Any, lid: str, cfg: P.Config, rc: dict, anchors: dict, bad: list[str]
) -> int:
    """기록 밖 고정값 · 잠금 · 실행 · 시작 표지 · 실행 폴더 · 당시 코드 보관 · 두 결과 파일 칸 대조."""
    d = root / "locks" / lid / "run"
    raw = {n: EP.read_inside(root, d / n) for n in sorted(RUN_FILES)}
    lock_raw = EP.read_inside(root, root / "locks" / lid / "lock.json")
    man_raw = EP.read_inside(root, root / "code_archive" / lid / "manifest.json")
    sha = {n: store.sha256_bytes(b) for n, b in raw.items()}
    pin = anchors.get(lid)
    if not (isinstance(pin, dict) and set(pin) == {"lock_sha256", "run_sha256"}):
        bad.append(
            "기록 밖 고정값(verify.ANCHORS)에 이 잠금이 없음 — 잠금 · 실행 기록을 증명할 근거 없음"
        )
    else:
        if store.sha256_bytes(lock_raw) != pin["lock_sha256"]:
            bad.append("lock.json 이 기록 밖 고정값과 다름")
        if sha["run.json"] != pin["run_sha256"]:
            bad.append("run.json 이 기록 밖 고정값과 다름")
    doc = {n: json.loads(b.decode("utf-8")) for n, b in raw.items()}
    lk, run = json.loads(lock_raw.decode("utf-8")), doc["run.json"]
    man = json.loads(man_raw.decode("utf-8"))
    n = 0
    if _listing(d) != RUN_FILES:
        bad.append(f"실행 폴더 파일 목록이 다름: {sorted(_listing(d))}")
    if _keys(lk, LOCK_KEYS, "lock.json", bad):
        fixed = {
            "schema": P.SCHEMA["lock"],
            "id": lid,
            "recipe": FL.norm(P.recipe(cfg)),
        }
        fixed.update(seal=rc["seal"], counts=rc["counts"], env=FL.norm(EP.env()))
        for key, want in fixed.items():
            n += compare(want, lk[key], f"lock.{key}", bad)
        for key, want in (cfg.decided or {}).get(OFF, {}).items():
            n += compare(
                want,
                lk["counts"].get(OFF, {}).get(key),
                f"lock.counts 판정서 {key}",
                bad,
            )
        if cfg.expected is not None:
            n += compare(FL.norm(cfg.expected), lk["counts"], "expected", bad)
    if _keys(run, RUN_KEYS, "run.json", bad):
        files = {"weeks.json": sha["weeks.json"], "report.json": sha["report.json"]}
        fixed = {"schema": P.SCHEMA["run"], "lock": lid, "status": "OK", "files": files}
        fixed.update(
            lock_sha256=store.sha256_bytes(lock_raw),
            archive_sha256=store.sha256_bytes(man_raw),
        )
        for key, want in fixed.items():
            n += compare(want, run[key], f"run.{key}", bad)
    rid = run.get("id") if isinstance(run, dict) else None
    st = doc["started.json"]
    if _keys(st, {"id", "lock", "at"}, "started.json", bad):
        n += compare(rid, st["id"], "started.id", bad) + compare(
            lid, st["lock"], "started.lock", bad
        )
    n += _archive(root, lid, rid, lk, man, bad)
    if _keys(doc["weeks.json"], WEEKS_KEYS, "weeks.json", bad):
        wk = doc["weeks.json"]
        fixed = {"schema": P.SCHEMA["weeks"], "lock": lid, "run": rid}
        fixed.update(weeks=rc["weeks"], rows=rc["rows"])
        for key, want in fixed.items():
            n += compare(want, wk[key], f"weeks.{key}", bad)
    if _keys(doc["report.json"], REPORT_KEYS, "report.json", bad):
        rp = doc["report.json"]
        fixed = {
            "schema": P.SCHEMA["report"],
            "lock": lid,
            "run": rid,
            "note": P.PRICE_NOTE,
        }
        fixed.update(zero_name=P.ZERO_NAME, availability=P.AVAILABILITY, scope=P.SCOPE)
        for key in (
            "monthly_label",
            "d1m_min",
            "counts",
            "summary",
            "judgment",
            "cases",
        ):
            fixed[key] = rc[key]
        for key, want in fixed.items():
            n += compare(want, rp[key], f"report.{key}", bad)
    return n


def _archive(root: Any, lid: str, rid: Any, lk: Any, man: Any, bad: list[str]) -> int:
    """당시 코드 보관 — manifest 칸 · 파일 목록 · 파일 바이트 해시 · 잠금 코드 · 보관 파일 해시."""
    want_files = set(P.CODE_FILES) | set(P.ARCHIVE_EXTRA)
    if not _keys(
        man, {"schema", "lock", "run", "created_at", "files"}, "manifest.json", bad
    ):
        return 1
    n = compare(P.SCHEMA["archive"], man["schema"], "manifest.schema", bad)
    n += compare(lid, man["lock"], "manifest.lock", bad) + compare(
        rid, man["run"], "manifest.run", bad
    )
    files = man["files"] if isinstance(man["files"], dict) else {}
    if set(files) != want_files:
        bad.append("당시 코드 보관 목록이 잠금 대상 + 보관 파일과 다름")
        return n + 1
    base = root / "code_archive" / lid / "files"
    stored = {
        p.relative_to(base).as_posix()
        for p in base.rglob("*")
        if p.is_file() and p.name != ".DS_Store" and not p.name.startswith("._")
    }
    if stored != want_files:
        bad.append(
            f"보관 폴더 파일이 manifest 와 다름: {sorted(stored ^ want_files)[:5]}"
        )
    for rel in sorted(want_files & stored):
        n += compare(
            files[rel],
            store.sha256_bytes(EP.read_inside(root, base / rel)),
            f"보관 {rel}",
            bad,
        )
    if isinstance(lk, dict):
        code = {k: files[k] for k in P.CODE_FILES}
        aux = {k: files[k] for k in P.ARCHIVE_EXTRA}
        n += compare(code, lk.get("code"), "lock.code ↔ 보관", bad)
        n += compare(aux, lk.get("aux_code"), "lock.aux_code ↔ 보관", bad)
    return n


def verify(
    cfg: P.Config, now: datetime, anchors: Optional[dict] = None
) -> dict[str, Any]:
    with FL.run_lock(cfg.root) as root:
        ids = FL.lock_ids(root)
        if not ids:
            raise P.CheckRequired("잠금이 없음")
        lid = ids[-1]
        if FL.run_state(root, lid) != "OK":
            raise P.CheckRequired(
                f"마지막 잠금의 실행 상태가 OK 아님: {FL.run_state(root, lid)}"
            )
        rc = FL.norm(recompute(cfg))
        bad: list[str] = []
        try:
            n = _records(
                root, lid, cfg, rc, ANCHORS if anchors is None else anchors, bad
            )
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            bad.append(f"기록 읽기 · 대조 중 오류: {type(e).__name__}: {e}"[:300])
            n = 0
        run = EP.read_json_inside(root, root / "locks" / lid / "run" / "run.json")
        vid = EP.new_id(now)
        rec = {
            "schema": P.SCHEMA["verify"],
            "id": vid,
            "created_at": now.isoformat(),
            "lock": lid,
            "run": run.get("id") if isinstance(run, dict) else None,
            "status": "MATCH" if not bad else "MISMATCH",
            "checked": n,
            "mismatches": bad[:200],
            "judgment": rc["judgment"],
        }
        FL._write(root, root / "verify" / f"{vid}.json", rec)
        return rec
