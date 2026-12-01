"""결과 한 장(POC7-08 8770 종료 뒤 = `page --out` · 읽기 전용) — PLAN V1 §0-2 · §5 · 판정 §3.

```text
공식 결과   연구 폴더 마지막 잠금의 OK 실행(파일 해시 · 잠금 해시 대조) · 그 실행의 마지막 검산(쓴 순서)
            — 검산이 대조한 해시가 지금 판과 다르면 CHANGED(다시 검산 필요 · r1 F3)
최신 주     PC 시세 DB 한 저장판(current.context) — 공통 판정(POC7-06 · 같은 판의 상태 줄 · 기준 주)이 OK 일 때만 후보
            1개월 순위와 25 · 50 · 75% 를 같은 판에서 · 기준 주 = 지금 시각의 최근 완료 주
가중치     봉인 결과(deltas.json)로만 · 봉인 뒤 주 = 빈 자리(자료 시각 확인 불가) · 달력 = 봉인 축 + 거래일 계약
전향 기록   POC7-05 연구 폴더 읽기만(확정 마감 · 확정 여부 · 지금 계산과 같은지)
```
"""

from __future__ import annotations

import datetime as dt
import math
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

from app.candidate_rolling import records as RR
from app.candidate_rolling import window as WN
from app.candidate_rolling.page_text import COND_NAME
from app.candidate_rolling.protocol import (
    COMBOS,
    COMPARISONS,
    DEFAULT,
    KEYS,
    PAIRSET,
    RANGES,
    VERDICTS,
    CheckRequired,
    Config,
    recipe,
)
from app.candidate_scoring import current as CUR
from app.candidate_scoring import forward as FW
from app.candidate_scoring import gate as GT
from app.candidate_scoring import records as RS
from app.candidate_scoring.protocol import Config as Config5
from app.entry_timing.protocol import dumps

# ---------------- 계산 ----------------


WEEK_STATES = ("USED", "PRICE", "WEEK", "FEW", "IMMATURE")  # study.results 의 주별 상태


def _num(v: Any) -> bool:
    return v is None or (isinstance(v, (int, float)) and not isinstance(v, bool))


def _int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _dict(v: Any, keys: tuple = ()) -> bool:
    return isinstance(v, dict) and all(k in v for k in keys)


SUMMARY_NUM = (
    "delta",
    "turn_more",
    "top_excluded",
)  # 값이 없으면 null(칸은 있어야 함 · r4 F9)
SUMMARY_INT = ("diff_weeks", "valid", "scheduled", "invalid", "few")


def _summary_ok(s: Any) -> bool:
    """요약 한 칸 — 화면이 읽는 값(평균 · 95% 구간 · 기간별 · 달라진 주 · 교체 · 상위 제외 · 주 수 · KODEX).

    칸이 있어야 하고(없는 칸을 null 로 보지 않음 · r4 F9) · 형식이 맞아야 한다."""
    return (
        _dict(s, ("bootstrap", "subs", "kodex", *SUMMARY_NUM, *SUMMARY_INT))
        and all(_num(s[k]) for k in SUMMARY_NUM)
        and all(_int(s[k]) for k in SUMMARY_INT)
        and _dict(s["bootstrap"], ("lo", "hi"))
        and all(_num(s["bootstrap"][k]) for k in ("lo", "hi"))
        and _dict(s["kodex"], ("base_excess", "exp_excess"))
        and all(_num(s["kodex"][k]) for k in ("base_excess", "exp_excess"))
        and isinstance(s["subs"], dict)
        and all(_dict(v, ("delta",)) and _num(v["delta"]) for v in s["subs"].values())
    )


def _judge_ok(j: Any) -> bool:
    def side(c: Any) -> bool:
        return (
            _dict(c, ("data_ok", "diff_weeks_fixed", "roll_base", "roll_fixed"))
            and isinstance(c["data_ok"], bool)
            and isinstance(c["diff_weeks_fixed"], bool)
            and all(
                isinstance(c[k], dict)
                and set(c[k]) <= set(COND_NAME)
                and all(isinstance(v, bool) for v in c[k].values())
                for k in ("roll_base", "roll_fixed")
            )
        )

    return (
        _dict(j, ("code", "label", "base", "alt"))
        and j["code"] in VERDICTS
        and isinstance(j["label"], str)
        and side(j["base"])
        and side(j["alt"])
    )


def report_shape(rep: Any) -> list[str]:
    """결과 한 장이 읽는 보고 칸 — 빠지거나 형식이 다른 칸 이름(JSON 해석은 됐지만 칸이 빠진 판 · r3 F7)."""
    if not (
        _dict(rep, ("judge", "summary", "selection"))
        and isinstance(rep["judge"], dict)
        and isinstance(rep["summary"], dict)
    ):
        return ["report: judge · summary · selection"]
    bad = [f"judge.{r}" for r in RANGES if not _judge_ok(rep["judge"].get(r))]
    for r in RANGES:
        per = rep["summary"].get(r)
        for name in [*COMPARISONS, PAIRSET]:
            for key in KEYS:
                got = (
                    per[name].get(key)
                    if _dict(per, (name,)) and isinstance(per[name], dict)
                    else None
                )
                if not _summary_ok(got):
                    bad.append(f"summary.{r}.{name}.{key}")
    sel = rep["selection"]
    if not (
        _dict(sel, ("chosen", "default", "switches"))
        and isinstance(sel["chosen"], dict)
        and set(sel["chosen"]) == set(COMBOS)
        and all(_int(v) for v in sel["chosen"].values())
        and _int(sel["default"])
        and _int(sel["switches"])
    ):
        bad.append("selection")
    return bad


def deltas_shape(d: Any) -> list[str]:
    """가중치 계산이 읽는 봉인 결과 칸 — 달력(날짜 글자) · 주별 상태 · USED 의 범위 × 비중 Δ(r3 F7)."""
    if not (
        _dict(d, ("calendar", "weeks"))
        and isinstance(d["calendar"], list)
        and d["calendar"]
        and all(_iso(x) for x in d["calendar"])
        # 오름차순(겹침 · 뒤섞임 없음)
        and all(a < b for a, b in zip(d["calendar"], d["calendar"][1:]))
        and isinstance(d["weeks"], dict)
    ):
        return ["deltas: calendar(날짜 · 오름차순) · weeks"]
    bad = []
    for s, v in d["weeks"].items():
        ok = _iso(s) and _dict(v, ("state",)) and v["state"] in WEEK_STATES
        if ok and v["state"] == "USED":
            ok = (
                _dict(v, ("d",))
                and isinstance(v["d"], dict)
                and all(
                    _dict(v["d"].get(r), COMBOS)
                    and all(
                        isinstance(v["d"][r][c], float) and math.isfinite(v["d"][r][c])
                        for c in COMBOS
                    )
                    for r in RANGES
                )
            )
        if not ok:
            bad.append(f"deltas.weeks.{s}")
    return bad


def _iso(v: Any) -> bool:
    try:
        return isinstance(v, str) and dt.date.fromisoformat(v).isoformat() == v
    except ValueError:
        return False


def _shape(snap: dict[str, Any], name: str, check: Callable[[Any], list[str]]) -> Any:
    got = RR.load(snap, name)
    try:  # 검사 자체가 예외로 끝나지 않게(빠진 칸 · 다른 형식 = 그 칸 이름 · r4 F9)
        bad = check(got)
    except Exception as e:  # noqa: BLE001
        bad = [f"모양 검사 중 {type(e).__name__}"]
    if bad:
        more = f" 외 {len(bad) - 1}곳" if len(bad) > 1 else ""
        raise CheckRequired(f"{name} 칸이 빠졌거나 형식이 다름: {bad[0]}{more}")
    return got


def _same_recipe(lk: Mapping[str, Any], cfg: Config) -> None:
    """최신 주 선택(창 · 최소 주 · 동률)을 이 화면이 지금 설정으로 계산 — 잠금 설정과 다르면 보이지 않음(r1 재검토)."""
    if lk["recipe"] != RS.loads(dumps(recipe(cfg))):
        raise CheckRequired("지금 설정이 공식 잠금 설정과 다름")


def official(cfg: Config) -> dict[str, Any]:
    """공식 실행(없으면 none · 손상이면 error 와 사유)."""
    fs = RR.DiskFS(Path(cfg.root))
    try:
        if fs.kind("locks") is None:
            return {"state": "none"}
        lid, lk = RR.latest_lock(fs)
        if RR.run_state(fs, lid) == "NONE":
            _same_recipe(lk, cfg)
            return {"state": "none", "lock": lid}
        # 근거 파일 8개를 한 번씩만 읽은 한 판 — 보이는 값 · 설정 대조 · 검산 상태가 같은 바이트(r2 F4)
        snap = RR.snapshot(fs, lid)
        _same_recipe(snap["lock"], cfg)
        return {
            "state": "ok",
            "lock": lid,
            "run": snap["run"]["id"],
            # 화면이 읽는 칸을 읽는 곳에서 엄격히(빠지면 이 화면 안에서 '읽지 못함' 안내 · r3 F7)
            "report": _shape(snap, "report.json", report_shape),
            "deltas": _shape(snap, "deltas.json", deltas_shape),
            # 이 판을 대조한 검산만 그 결과로 · 검산 도중 · 뒤에 바뀌면 CHANGED(r1 F3 · r2 F4)
            "verify": RR.verify_view(fs, lid, snap),
        }
    # 어떤 실패든 화면 안 '읽지 못함'(후보는 그대로 · r6)
    except Exception as e:  # noqa: BLE001
        return {"state": "error", "why": f"{type(e).__name__}: {e}"[:200]}


def calendar(sealed: list[str], t: str, is_trading: Callable[[str], bool]) -> list[str]:
    """봉인 축 + 그 뒤 거래일 계약(평일 · 휴장 계약) — t 다음 거래일까지 넉넉히(자료 값은 읽지 않음)."""
    cal = list(sealed)
    d = dt.date.fromisoformat(cal[-1])
    end = dt.date.fromisoformat(t) + dt.timedelta(days=20)
    while d < end:
        d += dt.timedelta(days=1)
        if is_trading(d.isoformat()):
            cal.append(d.isoformat())
    return cal


def _names(views: Mapping[str, Any], r: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for v in views.values():
        out.update(v["ranges"][r].get("names") or {})
    return out


def _against(by: Mapping[str, list], chosen: str) -> dict[str, Any]:
    """고른 비중의 후보 · 비중마다 그 후보 대비 들어오고 빠짐(후보 계산 · 그리기 안전망이 같은 함수)."""
    ref = set(by[chosen])
    return {
        "chosen": list(by[chosen]),
        "moves": {
            c: {
                "in": [x for x in by[c] if x not in ref],
                "out": [x for x in by[chosen] if x not in set(by[c])],
            }
            for c in COMBOS
        },
    }


def candidates(views: Mapping[str, Any], chosen: str) -> dict[str, Any]:
    """두 범위 — 세 방식 · 비중별 후보 · 고른 비중 대비 들어오고 빠짐 · ETF 마다 근거."""
    v50 = views[DEFAULT]
    out: dict[str, Any] = {
        "signal": v50["signal"],
        "n_pop": v50["n_pop"],
        "n_positive": v50["n_positive"],
        "median_positive": v50["median_positive"],
        "lag": v50["lags"]["4"],
        "ranges": {},
    }
    for r in RANGES:
        g50 = v50["ranges"][r]
        rec: dict[str, Any] = {
            "n_range": g50["n_range"],
            "n_comp": g50["n_comp"],
            "status": g50["status"],
        }
        if g50["status"] == "OK":
            by = {c: views[c]["ranges"][r]["exp"] for c in COMBOS}
            rec.update(
                base=g50["base"], fixed=by[DEFAULT], by=by, **_against(by, chosen)
            )
            codes = sorted(
                set(g50["base"]).union(*by.values()),
                key=lambda x: g50["details"][x]["base_rank"],
            )
            rec["rows"] = [
                {
                    "code": x,
                    "name": g50["details"][x]["name"],
                    "ret": g50["details"][x]["ret"],
                    "rank": g50["details"][x]["rank"],
                    "lag_rank": g50["details"][x]["lag"]["rank"],
                    "lag_n": g50["details"][x]["lag"]["n"],
                    "month": g50["details"][x]["score"]["items"]["month"],
                    "rank_up": g50["details"][x]["score"]["items"]["rank_up_4"],
                    "total": {
                        c: views[c]["ranges"][r]["details"][x]["score"]["total"]
                        for c in COMBOS
                    },
                }
                for x in codes
            ]
        out["ranges"][r] = rec
    return out


def forward_line(
    t: str, cand: Optional[Mapping[str, Any]], is_trading
) -> dict[str, Any]:
    """그 주 고정 50:50 전향 기록(읽기만) — 확정 마감 · 확정 여부 · 지금 계산과 같은지."""
    entry, open_at = FW._open_of(t, is_trading)
    got = FW.forward_view(Config5(), t)
    same = None
    if got.get("state") == "ok" and cand is not None:
        same = all(
            (cand["ranges"][r].get("base") or []) == (got["ranges"][r]["base"] or [])
            and (cand["ranges"][r].get("fixed") or [])
            == (got["ranges"][r]["exp"] or [])
            for r in RANGES
        )
    return {
        "deadline": open_at.isoformat(),
        "entry": entry,
        "record": got,
        "same": same,
    }


RUNNING = ("BUNDLE_RUNNING", "MARKET_RUNNING", "MANUAL_RUNNING")


def gate_view(gate: Mapping[str, Any]) -> dict[str, Any]:
    """공통 판정을 이 읽기 전용 화면의 말로 — 판정 글(text)은 그대로 · 다음 행동은 이 화면에 없는 버튼 대신
    「주간 ETF 점검」에서 하고 다시 열기(개발자 확인이 필요한 경우는 판정 글 그대로 · 반박 검토 2)."""
    code, nxt = gate.get("code"), str(gate.get("next") or "")
    if "개발자" in nxt:
        hint = nxt
    elif code in RUNNING:
        hint = "그 작업이 끝난 뒤 이 화면을 다시 여세요."
    else:
        hint = (
            "PC 「주간 ETF 점검」에서 [최신 자료 갱신]이 끝난 뒤 이 화면을 다시 여세요."
        )
    return {
        "code": code,
        "ok": bool(gate.get("ok")),
        "text": str(gate.get("text") or ""),
        "next": hint,
        "detail": gate.get("detail"),
    }


def sealed_week(
    off: Mapping[str, Any], t: str, is_trading, cfg: Config
) -> tuple[Mapping[str, Any], dict[str, Any]]:
    """봉인 결과로 이번 주 선택 · 봉인 끝 · 마지막 계산 주 — 계산이 어떤 이유로든 실패하면 공식 결과를 '읽지 못함'
    으로 낮추고 세 값은 비운다(검사를 지난 극단 값 · 겹친 날짜 등 · 이번 주 후보는 그대로 · r6)."""
    try:
        cal = calendar(off["deltas"]["calendar"], t, is_trading)
        ms = WN.metas(cal)
        res = off["deltas"]["weeks"]
        sel = WN.choose(t, ms, res, cfg.window, cfg.min_valid)
        last = (
            WN.last_computable(t, ms, res, cfg.window, cfg.min_valid)
            if sel["default"]
            else None
        )
        return off, {
            "selection": sel,
            "sealed_end": off["deltas"]["calendar"][-1],
            "last": last,
        }
    except Exception as e:  # noqa: BLE001
        why = f"봉인 결과로 이번 주 숫자를 계산하지 못함 — {type(e).__name__}: {e}"
        empty = {"selection": None, "sealed_end": None, "last": None}
        return {"state": "error", "why": why[:200]}, empty


def latest(
    cfg: Config,
    db: Path,
    now: dt.datetime,
    is_trading=None,
    cache: Optional[dict] = None,
) -> dict[str, Any]:
    """한 장에 쓸 값 — 공식 결과 · 최신 주 선택 · 후보 · 전향 기록 줄.

    cache = 제공자의 후보 저장소(같은 저장판 지문 · 같은 기준 주면 세 비중 계산을 다시 하지 않음)."""
    off = official(cfg)
    ctx = CUR.context(Path(db), None, is_trading)
    week = GT.week_of_market(ctx.market, now, ctx.is_trading)
    gate = GT.judge(CUR.gate_rows(ctx), week, now)
    t = week.get("expected")
    out: dict[str, Any] = {
        "now": now.isoformat(),
        "official": {k: v for k, v in off.items() if k != "deltas"},
        "week": {
            k: week.get(k) for k in ("expected", "w0", "price_end", "state", "why")
        },
        "gate": gate_view(gate),
        "refresh": gate.get("refresh"),
        "selection": None,
        "last": None,
        "candidates": None,
        "forward": None,
    }
    if t and off["state"] == "ok":
        low, got = sealed_week(off, t, ctx.is_trading, cfg)
        out.update(got)
        if (
            low is not off
        ):  # 봉인 결과로 이번 주 숫자를 못 셈 = 공식 결과만 '읽지 못함'(후보는 그대로)
            out["official"] = low
    chosen = (out["selection"] or {}).get("chosen", DEFAULT)
    if gate.get("ok") and t:
        key = (ctx.fingerprint, t)
        views = None if cache is None else cache.get(key)
        if views is None:
            views = {c: CUR.this_week(ctx, c, "research") for c in COMBOS}
            if cache is not None:
                cache.clear()
                cache[key] = views
        if all(v["state"] == "ok" and v["signal"] == t for v in views.values()):
            out["candidates"] = candidates(views, chosen)
            out["names"] = {r: _names(views, r) for r in RANGES}
        else:
            bad = next(
                v for v in views.values() if v["state"] != "ok" or v["signal"] != t
            )
            out["candidates_why"] = bad.get("why") or "기준 주가 서로 다름"
    if t:
        out["forward"] = forward_line(t, out["candidates"], ctx.is_trading)
    return out


def brief(data: Mapping[str, Any]) -> dict[str, Any]:
    sel = data.get("selection") or {}
    off = data.get("official") or {}
    return {
        "week": data["week"],
        "gate": data["gate"]["code"],
        "official": off.get("state"),
        "verify": (off.get("verify") or {}).get("status"),
        "chosen": sel.get("chosen"),
        "default": sel.get("default"),
        "n_used": sel.get("n_used"),
        "last": (
            None
            if not data.get("last")
            else {k: data["last"][k] for k in ("signal", "chosen", "n_used")}
        ),
        "judge": {
            r: j["label"]
            for r, j in ((off.get("report") or {}).get("judge") or {}).items()
        },
        "candidates": (
            None
            if not data.get("candidates")
            else {r: g.get("chosen") for r, g in data["candidates"]["ranges"].items()}
        ),
    }


def degrade(data: Mapping[str, Any], why: str) -> dict[str, Any]:
    """공식 결과를 '읽지 못함' 으로 낮춘 값 — 봉인 결과에서 나온 선택 · 마지막 계산 주도 함께 뺀다(latest 와 같은 규칙)."""
    out = dict(data)
    out.update(
        official={"state": "error", "why": why[:200]},
        selection=None,
        last=None,
        sealed_end=None,
    )
    cand = data.get("candidates")
    # 공식 결과가 없으면 고정 50:50 기준(latest 와 같은 값) — 이미 받은 비중별 후보로 다시 맞춤
    if cand:
        out["candidates"] = {
            **cand,
            "ranges": {
                r: (
                    {**g, **_against(g["by"], DEFAULT)}
                    if g.get("status") == "OK"
                    else g
                )
                for r, g in cand["ranges"].items()
            },
        }
    return out


def render_page(data: Mapping[str, Any]) -> tuple[str, Mapping[str, Any]]:
    """결과 한 장 그리기 — 공식 결과 쪽에서 그리기가 실패하면 그 부분만 '공식 실행 기록을 읽지 못했습니다' 로
    낮춰 다시 그린다(이번 주 후보 · 순위는 그대로 · r4 F9). 그래도 실패하면 예외 — 제공자 · 명령이 사유 화면 · 종료 2.

    반환 = (HTML, 실제로 그린 값) — 명령은 낮춘 값으로 요약 · 종료 코드를 정한다."""
    from app.candidate_rolling import page_html as PH

    try:
        return PH.render(data), data
    except Exception as e:  # noqa: BLE001
        if (data.get("official") or {}).get("state") != "ok":
            raise
        low = degrade(data, f"결과 한 장을 그리다 멈춤 — {type(e).__name__}: {e}")
        return PH.render(low), low


class Provider:
    """8770 연구 서버의 /rolling 제공자 — 요청마다 다시 읽음(읽기 전용) · 실패는 사유를 적은 화면."""

    def __init__(self, cfg: Config, db: Path, is_trading=None) -> None:
        self.cfg, self.db, self.is_trading = cfg, Path(db), is_trading
        self.cache: dict = {}

    def __call__(self, now: dt.datetime) -> str:
        from app.candidate_rolling import page_html as PH

        # 값 읽기 · 그리기 어디서 실패해도 500 대신 사유 화면(서버는 계속 · r3 F7 안전망)
        # 공식 결과 쪽 그리기 실패는 그 부분만 낮춰 이번 주 후보를 지킨다(r4 F9)
        try:
            data = latest(self.cfg, self.db, now, self.is_trading, self.cache)
            return render_page(data)[0]
        except Exception as e:  # noqa: BLE001
            return PH.render_error(f"{type(e).__name__}: {e}"[:300])
