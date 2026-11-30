"""이번 주 두 범위 · 두 식(PC 시세 DB · 운영 「주간 ETF 점검」과 같은 질의 · 읽기 전용).

```text
선별 기준   최근 완료 주 마감 t(상세 끝일 build 의 주 일정 마지막 날 W0) · k주 전 = 같은 주 일정의 W-k
전체 후보   그날 운영 build 의 순위 목록(같은 네 제외 조건) — 순위 백분위의 분모 = 그날 목록 수
식          잠금이 있으면 잠근 식(공식) · 없으면 연구 계산 가안(w 0.5 · k 2) · research = 지정한 식(설정 바꿈 사례)
자료판      한 번의 읽기 트랜잭션으로 읽은 한 저장판에서 끝일 · 기준일 · k주 전을 잘라 계산(DB 를 다시 읽지 않음 ·
            검증자 r1 F2 · r2 F7) · 기록 지문 = 그 판의 끝일 지문 · 날짜별 입력 지문 = 그 판에서 자른 날짜 지문
정의 차이   k주 전 순위 · 전체 후보 수 = 지금 ETF 목록 · 지금 이름 기준(운영 「주간 ETF 점검」과 같음)
            — 봉인 연구는 그날 목록 · 그날 이름 · 그 사이 상장 폐지된 ETF 는 여기서 빠진다(DEFINITION_NOTE)
전향 기록 = forward.py · 연구판 카드용 계산 = card.py
```
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from app.candidate_compare import current as CU
from app.candidate_scoring import gate as GT
from app.candidate_scoring import records as RS
from app.candidate_scoring import score as SC
from app.candidate_scoring import snapshot as SN
from app.candidate_scoring.protocol import (
    COMBOS,
    DRAFT,
    LAGS,
    RANGES,
    CheckRequired,
    Config,
    combo_id,
    combo_of,
)
from app.entry_timing.protocol import real_root
from app.weekly_decision import history as H

KST = timezone(timedelta(hours=9))
FILTERS = {
    "exclude_inverse": True,
    "exclude_leveraged": True,
    "exclude_synthetic": True,
    "exclude_futures": True,
}
OPEN_AT = 9  # 편입 시가 = 다음 거래일 09:00 KST
DEFINITION_NOTE = (
    "k주 전 순위와 전체 후보 수는 지금 ETF 목록 · 지금 이름 기준(그 사이 상장 폐지된 ETF 는 빠짐) — "
    "봉인 자료 연구는 그날 목록 · 그날 이름 기준"
)


def _pop(build: dict[str, Any]) -> list[dict[str, Any]]:
    """그날 순위 목록(순위순) — {code, ret(비율), rank, name, closes}."""
    items = [
        x
        for x in build.get("items") or []
        if x.get("rank") is not None
        and (x.get("one_month") or {}).get("value") is not None
    ]
    items.sort(key=lambda x: x["rank"])
    return [
        {
            "code": x["ticker"],
            "ret": x["one_month"]["value"] / 100.0,
            "rank": x["rank"],
            "name": x.get("name"),
            "closes": x.get("closes"),
        }
        for x in items
    ]


def this_week(ctx: H.Context, combo: str, kind: str) -> dict[str, Any]:
    """최근 완료 주 마감 기준 두 범위 · 두 식 · 후보마다 이유(순위 변화 · 같은 두 마감일 사이 가격 · 항목 점수)."""
    if ctx.build.get("status") != "ok":
        return {"state": "unavailable", "why": str(ctx.build.get("status"))}
    wk = ctx.build.get("weekly") or {}
    dates = wk.get("dates") or []
    if len(dates) != 5:
        return {
            "state": "unavailable",
            "why": str(
                (wk.get("gap") or {}).get("why") or "주 일정 다섯 마감을 확인하지 못함"
            ),
        }
    t = dates[-1]
    bt = snap(ctx, t)["build"]
    if (
        bt.get("status") != "ok"
        or ((bt.get("weekly") or {}).get("dates") or []) != dates
    ):
        return {
            "state": "unavailable",
            "why": "선별 기준일 다시 계산이 주 일정과 맞지 않음",
        }
    pop = _pop(bt)
    lag_date = {k: dates[4 - k] for k in LAGS}
    lag_pop = {}
    for k, d in lag_date.items():
        b = snap(ctx, d)["build"]
        lag_pop[k] = (
            None
            if b.get("status") != "ok"
            else {x["code"]: x["rank"] for x in _pop(b)} | {"__n__": len(_pop(b))}
        )
    n = len(pop)
    cands, by = {}, {}
    for p in pop:
        now = SC.rank_pct(p["rank"], n)
        imp = {}
        for k in LAGS:
            lp = lag_pop[k]
            then = None if lp is None else SC.rank_pct(lp.get(p["code"]), lp["__n__"])
            imp[k] = None if now is None or then is None else now - then
        cands[p["code"]] = {"ret": p["ret"], "rank": p["rank"], "imp": imp}
        by[p["code"]] = p
    rg = SC.ranges(pop)
    w, k = combo_of(combo)
    out: dict[str, Any] = {
        "state": "ok",
        "signal": t,
        "detail_end": ctx.end,
        "combo": combo,
        "kind": kind,
        "weights": {"month": 1.0 - w, "rank_up": w, "k": k},
        "n_pop": n,
        "lags": {
            str(k2): {
                "date": d,
                "n": None if lag_pop[k2] is None else lag_pop[k2]["__n__"],
            }
            for k2, d in lag_date.items()
        },
        "n_positive": rg["n_positive"],
        "median_positive": rg["median_positive"],
        "overlap": rg["overlap"],
        "high_has_negative": rg["high_has_negative"],
        "fingerprint": ctx.fingerprint,
        "inputs": {
            d: snap(ctx, d)["fingerprint"] for d in sorted({t, *lag_date.values()})
        },
        "definition_note": DEFINITION_NOTE,
        "ranges": {},
    }
    for r in RANGES:
        comp, missing = SC.comparable(rg[r], cands)
        sel = SC.select(comp, (combo,))
        rec: dict[str, Any] = {
            "base": [],
            "exp": [],
            "codes": rg[r],
            "names": {c: by[c]["name"] for c in rg[r]},
            "n_range": len(rg[r]),
            "n_comp": len(comp),
            "missing": missing,
            "status": sel["status"],
        }
        if sel["status"] == "OK":
            sc = SC.scores(comp, SC.terms_of(w, k))
            order = SC.order_exp(comp, sc)
            by_ret = sorted(comp, key=lambda c: (-comp[c]["ret"], c))
            base, exp = sel["base"], sel["exp"][combo]
            rec.update(
                base=base, exp=exp, order_exp=order, scores=SC.view(sc), details={}
            )
            lp = lag_pop[k]
            for c in order:  # 비교 가능한 모든 후보의 근거(화면 ① · 점수 표 · 카드)
                cl = by[c]["closes"] or [None] * 5
                a, b = cl[4 - k], cl[4]
                rec["details"][c] = {
                    "name": by[c]["name"],
                    "rank": cands[c]["rank"],
                    "ret": cands[c]["ret"],
                    "base_rank": by_ret.index(c) + 1,
                    "exp_rank": order.index(c) + 1,
                    "score": rec["scores"][c],
                    "lag": {
                        "k": k,
                        "date": lag_date[k],
                        "rank": None if lp is None else lp.get(c),
                        "n": None if lp is None else lp["__n__"],
                        "imp": SC.num(cands[c]["imp"][k]),
                    },
                    "change": (
                        {"value": b / a - 1.0, "why": None}
                        if a and b
                        else {"value": None, "why": "가격 값 없음"}
                    ),
                }
        out["ranges"][r] = rec
    return out


def chosen_combo(cfg: Config, fs=None) -> tuple[str, str, Optional[str]]:
    """(식, 종류, 잠금 id) — 잠금이 있으면 공식 · 없으면 연구 계산 가안(연구 폴더가 없으면 만들지 않고 가안).

    fs = 카드가 읽은 한 판(records.Snap · r4 F16) · 없으면 디스크에서 바로."""
    if fs is None:
        if not os.path.lexists(
            Path(cfg.root) / "locks"
        ):  # 끊긴 링크 = 있음 → 손상 판정(D4)
            return combo_id(*DRAFT), "draft", None
        fs = RS.DiskFS(real_root(cfg.root))
    if fs.kind("locks") is None or not RS.lock_ids(fs):
        return combo_id(*DRAFT), "draft", None
    # 잠금이 있는데 읽지 못하면 가안으로 바꾸지 않고 멈춘다(손상을 가안 표시로 덮지 않음 · r2)
    lid, lock = RS.latest_lock(fs)
    return lock["chosen"], "official", lid


_SNAPS: dict[int, tuple[H.Context, dict[str, Any], dict[str, Any]]] = {}
SNAP_KEEP = 8


def context(
    db: Path,
    end: Optional[str],
    is_trading=None,
    filters: Optional[dict] = None,
    hold=None,
) -> H.Context:
    """한 저장판 문맥 — 한 번 읽은 자료(snapshot.read_wide)에서 끝일 build · 날짜별 다시 계산(snap)을 만든다.

    문맥의 자료 지문 = 그 판의 끝일 모양 지문 · 이번 주 계산은 DB 를 다시 읽지 않는다(검증자 r2 F7).
    hold = 서버의 묶음 작업 확인(POC7-06 Q7 · 검증 r3 F9) — 판 읽기 바로 앞 · 뒤(트랜잭션 밖)에 재서 그사이 돈 작업이
    있으면 상태 줄에 bundle(판정 BUNDLE_RUNNING). 판을 읽은 뒤 시작한 작업은 보지 않음(설계 §2 · 직전 완료 판)."""
    f = dict(filters or FILTERS)
    trading = is_trading or CU.default_is_trading
    b0 = GT.bundle_mark(hold)
    wide = SN.read_wide(Path(db), end)
    wide["gate"] = {
        **wide["gate"],
        "bundle": GT.bundle_during(b0, GT.bundle_mark(hold)),
    }
    m = SN.cut(wide, wide["end"])
    b = CU.build(m, filters=f, official={}, dictionary=None, is_trading=trading)
    ctx = H.Context(
        db=Path(db),
        end=m["end"],
        filters=f,
        market=m,
        build=b,
        fingerprint=CU.fingerprint(m),
        is_trading=trading,
        official=None,
        rows=[],
        rows_gap=None,
    )
    _SNAPS[id(ctx)] = (ctx, wide, {})
    while len(_SNAPS) > SNAP_KEEP:
        _SNAPS.pop(next(iter(_SNAPS)))
    return ctx


def snap(ctx: H.Context, d: str) -> dict[str, Any]:
    """그 문맥 저장판의 날짜 d 다시 계산(build · 지문) — 한 저장판 문맥만."""
    got = _SNAPS.get(id(ctx))
    if got is None or got[0] is not ctx:
        raise CheckRequired("한 저장판 문맥이 아님 — current.context 로 만든 문맥만")
    cache = got[2]
    if d not in cache:
        m = SN.cut(got[1], d)
        cache[d] = {
            "build": CU.build(
                m,
                filters=ctx.filters,
                official={},
                dictionary=None,
                is_trading=ctx.is_trading,
            ),
            "fingerprint": CU.fingerprint(m),
        }
    return cache[d]


def gate_rows(ctx: H.Context) -> dict[str, Any]:
    """그 문맥 저장판과 같은 읽기 트랜잭션에서 읽은 갱신 상태 줄(POC7-06 공통 판정 · gate.read_rows)."""
    got = _SNAPS.get(id(ctx))
    if got is None or got[0] is not ctx:
        raise CheckRequired("한 저장판 문맥이 아님 — current.context 로 만든 문맥만")
    return got[1]["gate"]


def current(
    db: Path,
    cfg: Config,
    end: Optional[str],
    now: datetime,
    research: Optional[str] = None,
    is_trading=None,
) -> dict[str, Any]:
    """이번 주 — 잠근 식(없으면 가안) · research = 다른 식으로 다시 계산한 '연구 계산'."""
    if research is not None and research not in COMBOS:
        raise CheckRequired(f"알 수 없는 식: {research}")
    combo, kind, lid = chosen_combo(cfg)
    ctx = context(db, end, is_trading)
    got = this_week(ctx, research or combo, "research" if research else kind)
    got["lock"] = lid
    return got


def next_trading(d: str, is_trading) -> str:
    x = datetime.fromisoformat(d).date() + timedelta(days=1)
    for _ in range(15):
        if is_trading(x.isoformat()):
            return x.isoformat()
        x += timedelta(days=1)
    raise CheckRequired(f"{d} 다음 거래일을 찾지 못함")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)
