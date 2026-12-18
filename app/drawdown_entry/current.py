"""POC8-06 화면 공통 근거 한 벌 — 「오늘의 투자 점검」 · 「주간 ETF 점검」이 같은 함수로 같은 칸을 받는다(PLAN §6).

```text
기대 J   오늘 = 아침 기준 expected_date · 주간 = 후보 가격 기준일(장중이면 직전 거래일 · 부르는 쪽이 정함)
J        기대 J 의 60거래일 창이 빠짐 없이 행 조건(판정 Q2 · `_rows_ok`: J = KRX 공식 · 창 = 기존 승인 세 출처 ·
         모든 행 = 정상 값 · 그날이 끝난 뒤 · 조회 시각 전에 받음)에 맞을 때 · 아니면 확인 필요 + 이전 기준일(맞는 최근 J)
상황     연구와 같은 정수 식(10·k ≤ 9·H60 · k < k[J−5]) · 시세 DB 읽기 전용
연구판   protocol.SCREEN_REF(검산 MATCH 뒤 등록) · RUN_ANCHOR(실행 고정값) · 검산 기록이 증명한 run.json · result.json
         해시가 모두 같고 검산 시각 ≤ 조회 시각일 때만 읽음 · 아니면 no_research
보완     HORIZON_REF(5 · 10 · 15거래일 보완 집계 · 독립 대조 MATCH 뒤 등록) · 출처 = 지금 읽은 연구판의 검산 증명 파일
         전부 · 대조 시각 ≤ 조회 시각일 때만 · 아니면 새 칸만 확인 필요
ML       연구 때 정한 조건 1 ~ 5 + 지금 조건 6(같은 확률대) · 7(학습 입력 범위) · 8(J > 학습 끝) — 저장 계수로 계산
```
화면 · 복사는 이 칸의 글자를 그대로 쓴다(다시 계산하지 않음 · 글자 = `current_text.py`). 실패해도 이 칸만
확인 필요다(밖에서 부르는 `build` · `weekly_basis` · `with_basis` · `copy_items` 모두 안에서 예외를 막음).
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import datetime
from fractions import Fraction
from pathlib import Path
from typing import Any, Optional

from app.drawdown_entry import model as M
from app.drawdown_entry import protocol as P
from app.drawdown_entry.horizon import KIND as H_KIND
from app.drawdown_entry.horizon import ROOT as H_ROOT
from app.drawdown_entry.horizon import SCHEMA as H_SCHEMA
from app.drawdown_entry.records import OUT, strict
from app.drawdown_entry.ledger import floor_tick, qty_for
from app.drawdown_entry.current_text import (
    conclusion,
    detail,
    md,
    p1,
    p2,
    R20,
    horizon_detail,
    rate,
    sources,
    view,
)
from app.drawdown_entry.report import CHN, EVN, SIT, WHY, fix
from app.market_benchmark_store import KOSPI_SOURCE
from app.market_evidence_reads import SOURCE_LABEL
from app.regime_compare.forward_records import got_by, settled
from app.trading_day_lag import expected_previous_trading_day, trading_days_ending

SITN = {**SIT, "out": "연구 범위 밖"}
SHORT = {"weak": "약세", "nonweak": "비하락", "out": "범위 밖"}
FLIP = {
    "weak": "최근 5거래일 수익률이 0 이상이 되면 최근 비하락 결과로 읽음",
    "nonweak": "최근 5거래일 수익률이 음수가 되면 최근 약세 결과로 읽음",
    "out": "60일 고점 대비 −10% 이하가 되면 이 연구 범위 안",
}
EVIDENCE_DIR = Path("state/ml/research/poc7_17/evidence")
# 코스피 창의 기존 승인 출처(판정 Q2 '기존 승인 자료 출처') = 연구 사본(POC6-19 · 3,079행)에 든 세 출처 · 시세 DB 와 대조한
# 출처(PLAN §1 · 출처 불일치 0) · 기존 화면 출처 표(`market_evidence_reads.SOURCE_LABEL`)와 같은 목록. 기준일 J 는 KRX 공식만.
APPROVED = frozenset(SOURCE_LABEL)
# 화면 보완 집계 참조: 독립 대조 MATCH 뒤 보완 · 대조 기록 ID · 해시 등록(PLAN §16 · §19 다시 만든 기록 · 값 같음).
HORIZON_REF: dict[str, str] = {
    "id": "20261217T051103Z_9ed98b59",
    "sha256": "dd0eedf26bd5aeb77c5e35781b1f9cf8c635154195b1b0a2acea588024352143",
    "check": "check_20261217T051148Z_df2e2759.json",
    "check_sha256": "46015ccbdd3cbfd5324db5a845e5038446ee15f48d7b34af35148aff6a2e56ed",
}


# ── 연구판 ─────────────────────────────────────────────────────────────────────────
def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def research(
    root: Path, now: datetime, ref: Optional[dict] = None
) -> tuple[Optional[dict], Optional[str]]:
    """등록된 연구판 결과 — 한 번 읽은 바이트로 증명 사슬을 모두 확인한 뒤만(판정 §4): 화면 참조 → 실행 고정값 →
    run.json 꼴(칸 4개 · 산출물 이름 = OUT) → 검산 기록(MATCH · 문제 0 · 오류 없음 · 증명 파일 = run.json 의 산출물
    해시 + 읽은 run.json 해시) → result 해시 = run.json 의 값 → 검산 시각 ≤ 조회 시각(검증자 r2 · 코스피 행과 같은 규칙).
    """
    ref = P.SCREEN_REF if ref is None else ref
    if not ref:
        return None, "연구판 미등록"
    base = Path(root) / P.ROOT
    try:
        run_b = (base / ref["run"] / "run.json").read_bytes()
        raw = (base / ref["run"] / "result.json").read_bytes()
        rec = (base / ref["verify"]).read_bytes()
    except (OSError, KeyError, TypeError):
        return None, "연구 기록 없음"
    if _sha(raw) != ref.get("result_sha256"):
        return None, "연구 결과 해시 다름"
    if _sha(rec) != ref.get("verify_sha256"):
        return None, "검산 기록 해시 다름"
    an = P.RUN_ANCHOR
    if (an.get("run"), an.get("run_json_sha256")) != (ref["run"], _sha(run_b)):
        return None, "공식 실행 고정값 다름"
    try:
        res, vr, run = strict(raw), strict(rec), strict(run_b)
        files = run["files"]
        want = {"schema": P.SCHEMA["run"], "id": ref["run"], "status": "OK"}
        ok = (
            run == {**want, "files": files}
            and set(files) == set(OUT)
            and (vr.get("schema"), vr.get("status"), vr.get("run"))
            == (P.SCHEMA["verify"], "MATCH", ref["run"])
            and vr.get("problems") == []
            and vr.get("error") is None
            and vr.get("files") == {**files, "run.json": _sha(run_b)}
            and files.get("result.json") == _sha(raw)
            and res.get("run") == ref["run"]
        )
    except (P.CheckRequired, KeyError, TypeError, AttributeError):
        return None, "연구 기록 형식 오류"
    if not ok:
        return None, "검산 일치 기록 아님"
    if not got_by(vr.get("at"), now.isoformat()):
        return None, "검산 기록 시각이 없거나 조회 시각 뒤"
    out = {**res, "_ref": dict(ref), "_files": dict(vr["files"])}
    return {**out, "_verified_at": vr.get("at")}, None


def horizon(
    root: Path, res: dict, now: datetime, ref: Optional[dict] = None
) -> tuple[Optional[dict], Optional[str]]:
    """등록된 보완 집계 — 기록 · 대조 기록 해시 · 대조 MATCH(문제 0 · 오류 없음) · 같은 기록 · 출처 = 지금 읽은
    연구판(실행 ID · 검산 기록 · 검산이 증명한 run · config · days · result 해시 전부) · 대조 시각 ≤ 조회 시각일 때만.
    """
    ref = HORIZON_REF if ref is None else ref
    if not ref:
        return None, "보완 집계 미등록"
    base = Path(root) / H_ROOT
    try:
        raw = (base / ref["id"] / "horizon.json").read_bytes()
        rec = (base / ref["check"]).read_bytes()
    except (OSError, KeyError, TypeError):
        return None, "보완 집계 없음"
    if _sha(raw) != ref.get("sha256"):
        return None, "보완 집계 해시 다름"
    if _sha(rec) != ref.get("check_sha256"):
        return None, "대조 기록 해시 다름"
    try:
        doc, cr = strict(raw), strict(rec)
        r, fs = res["_ref"], res["_files"]
        want = {"run": r["run"], "run_json_sha256": fs["run.json"]}
        want.update(config_sha256=fs["config.json"], days_sha256=fs["days.json"])
        want.update(result_sha256=fs["result.json"], verify=r["verify"])
        want["verify_sha256"] = r["verify_sha256"]
        ok = (
            (cr.get("schema"), cr.get("status")) == (H_SCHEMA["check"], "MATCH")
            and cr.get("problems") == []
            and cr.get("error") is None
            and (cr.get("horizon"), cr.get("horizon_sha256"))
            == (ref["id"], ref["sha256"])
            and (doc.get("schema"), doc.get("id"), doc.get("kind"))
            == (H_SCHEMA["horizon"], ref["id"], H_KIND)
            and doc["reconcile"]["status"] == "MATCH"
        )
        same = doc["source"] == want
        if not all(sit in doc["events"] and sit in doc["ledger"] for sit in P.SITS):
            raise KeyError("상황 칸")
    except (P.CheckRequired, KeyError, TypeError, AttributeError):
        return None, "보완 집계 형식 오류"
    if not ok:
        return None, "보완 집계 대조 일치 기록 아님"
    if not same:
        return None, "보완 집계 출처 연구판 다름"
    if not got_by(cr.get("at"), now.isoformat()):
        return None, "보완 대조 기록 시각이 없거나 조회 시각 뒤"
    return doc, None


# ── 시세 DB(읽기 전용) ───────────────────────────────────────────────────────────────
def _ro(db: Path) -> Optional[sqlite3.Connection]:
    p = Path(db)
    if not p.is_file():
        return None
    return sqlite3.connect(p.resolve().as_uri() + "?mode=ro", uri=True)


def kospi_rows(db: Path) -> dict[str, tuple[Optional[int], str, str]]:
    """코스피 행 date → (종가 1/100 정수, 출처, 저장 시각) — 값이 비었거나 0 이하 · 소수 둘째 자리 아래면 None
    (연구 정수 계약 · 행은 남겨 저장된 날로 셈 → 창에 들면 행 조건에서 확인 필요 · 검증자 r2 독립 검토)."""
    con = _ro(db)
    if con is None:
        return {}
    with closing(con):
        rows = con.execute(
            "SELECT date, close, source, created_at FROM market_benchmark_daily_price"
            " WHERE benchmark_id = 'KOSPI' ORDER BY date"
        ).fetchall()
    out: dict[str, tuple[Optional[int], str, str]] = {}
    for d, c, src, at in rows:
        try:
            k: Optional[int] = round(float(c) * 100)
        except (TypeError, ValueError, OverflowError):
            k = None
        ok = k is not None and k > 0 and abs(float(c) * 100 - k) <= 1e-6
        out[d] = (k if ok else None, src, at)
    return out


def etf_row(db: Path, day: str) -> Optional[tuple]:
    con = _ro(db)
    if con is None:
        return None
    with closing(con):
        return con.execute(
            "SELECT date, open, high, low, close, fetched_at, source FROM etf_daily_price"
            " WHERE ticker = ? AND date = ?",
            (P.BENCH, day),
        ).fetchone()


def _window(
    rows: dict, j: str, calendar_dir: Optional[Path], now: datetime
) -> tuple[Optional[list[str]], Optional[str]]:
    if j not in rows:
        return None, "코스피 확정 종가 미수신"
    days = trading_days_ending(
        j, P.PEAK_DAYS, calendar_dir=calendar_dir, stored=set(rows)
    )
    if len(days) != P.PEAK_DAYS or days[-1] != j:
        return None, "코스피 60거래일 창 확인 불가"
    miss = [d for d in days if d not in rows]
    if miss:
        return None, f"코스피 종가 누락 {md(miss[0])}"
    why = _rows_ok(rows, days, now.isoformat())
    return (None, why) if why else (days, None)


def _rows_ok(rows: dict, days: list[str], now: str) -> Optional[str]:
    """판정 Q2 행 조건 — 아니면 첫 사유(J 출처 → 날짜순 값 · 출처 · 그날이 끝난 뒤 받음 · 조회 시각 전에 받음)."""
    j = days[-1]
    if rows[j][1] != KOSPI_SOURCE:
        return f"코스피 {md(j)} 종가가 KRX 공식 값이 아님"
    for d in days:
        k, src, at = rows[d]
        if k is None:
            return f"코스피 {md(d)} 종가 값 이상"
        if src not in APPROVED:
            return f"코스피 {md(d)} 종가 출처 미승인"
        if not settled(d, at):
            return f"코스피 {md(d)} 종가를 그날이 끝나기 전에 받음"
        if not got_by(at, now):
            return f"코스피 {md(d)} 종가를 조회 시각 뒤에 받음"
    return None


def position(rows: dict, days: list[str]) -> dict[str, Any]:
    k = [rows[d][0] for d in days]
    kj, h60, k5 = k[-1], max(k), k[-1 - P.WEAK_LAG]
    # 최근 20거래일 = 표시만(분류 · ML 입력 아님 · 설계 V3 §3)
    k20 = k[-1 - R20] if len(k) > R20 else None
    num, den = P.DROP
    inside = den * kj <= num * h60
    sit = ("weak" if kj < k5 else "nonweak") if inside else "out"
    x1, x2 = Fraction(kj, h60) - 1, Fraction(kj, k5) - 1
    used = [[d, rows[d][0], rows[d][1], rows[d][2]] for d in days]
    sha = hashlib.sha256(
        json.dumps(used, ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    srcs: dict[str, int] = {}
    for _d, _k, s, _a in used:
        srcs[s] = srcs.get(s, 0) + 1
    return {
        "j": days[-1],
        "situation": sit,
        "x1": float(x1),
        "x2": float(x2),
        "h60_text": p2(x1),
        "r5_text": p2(x2, True),
        "r20_text": p2(Fraction(kj, k20) - 1, True) if k20 else "자료 확인 필요",
        "h60_day": days[k.index(h60)],
        "k5_day": days[-1 - P.WEAK_LAG],
        "k20_day": days[-1 - R20] if k20 else None,
        "rows": {
            "first": days[0],
            "last": days[-1],
            "n": len(days),
            "sources": srcs,
            "saved_last": max(r[3] for r in used),
            "sha256": sha,
        },
    }


def locate(
    rows: dict, expected: Optional[str], calendar_dir: Optional[Path], now: datetime
) -> dict[str, Any]:
    """기대 J → (J 위치 · 사유 · 이전 기준일 위치) · 이전 기준일 = 앞 날 중 창 전체가 맞는 가장 최근 J(PLAN §6 ·
    개수 제한 없음 · 검증자 r2 F4) · 후보 = KRX 공식 행이 있는 날(J 조건 · 그 밖은 늘 어긋남)."""
    if not expected:
        return {"pos": None, "reason": "기준일 없음", "prev": None}
    days, why = _window(rows, expected, calendar_dir, now)
    if days is not None:
        return {"pos": position(rows, days), "reason": None, "prev": None}
    for d in sorted((x for x in rows if x < expected), reverse=True):
        if rows[d][1] != KOSPI_SOURCE:
            continue
        w, _ = _window(rows, d, calendar_dir, now)
        if w is not None:
            return {"pos": None, "reason": why, "prev": position(rows, w)}
    return {"pos": None, "reason": why, "prev": None}


# ── 연구 값 읽기 ─────────────────────────────────────────────────────────────────────
def ml_view(
    res: dict, sit: str, ev: str, j: str, x1: float, x2: float
) -> dict[str, Any]:
    m = res["ml"][sit][ev]
    no = {"shown": False, "text": "미확인"}
    if not j > P.TRAIN_END:
        return {**no, "why": "학습 끝 전 기준일"}
    bad = [c for c in m["conditions"] if not c["ok"]]
    if bad:
        return {**no, "why": WHY[bad[0]["why"]]}
    tr = m["train_range"]
    if not (tr["x1"][0] <= x1 <= tr["x1"][1] and tr["x2"][0] <= x2 <= tr["x2"][1]):
        return {**no, "why": "과거 입력 범위 밖"}
    p = M.prob(m["final"], x1, x2)
    b = m["ranges"]["all"]["bins"][M.bin_of(p)]
    if b["n"] == 0 or b["clusters"] < P.MIN_BIN_CL or not M.gap_ok(b["gap"]):
        return {**no, "why": "같은 확률대 과거 근거 부족"}
    same = (
        f"같은 확률대 실제 발생 {p1(Fraction(b['pos'], b['n']))}"
        f" ({b['pos']}/{b['n']}일 · {b['clusters']}묶음)"
    )
    return {"shown": True, "text": p1(p), "p": p, "why": None, "same": same}


def ledger_view(res: dict, sit: str) -> Optional[dict[str, Any]]:
    g = res["ledger"]["summary"][sit]["all"]
    if not g["n"]:
        return None
    rows = [
        {
            "key": c,
            "label": CHN[c],
            "ret": p2(Fraction(g[c]["ret"])),
            "mdd": p2(Fraction(g[c]["mdd"])),
            "cash": fix(Fraction(g[c]["cash"]), 0) + "원",
        }
        for c in P.CHOICES
    ]
    cz = {
        c: [g[c]["all_used"], g[c]["cash_zero"], fix(Fraction(g[c]["buys"]), 1)]
        for c in P.SPLITS
    }
    return {
        "days": g["n"],
        "clusters": g["clusters"],
        "rows": rows,
        **conclusion(res["ledger"]["pairs"][sit]),
        "use": cz,
        "worst": {
            c: [g[c]["worst"][0], fix(Fraction(g[c]["worst"][1]), 0) + "원"]
            for c in P.CHOICES
        },
    }


def shares(db: Path, root: Path, j: str, now: datetime) -> dict[str, Any]:
    """지금 첫 매수 주수(판정 Q5) — J 행이 POC7-17 가격 근거 기록(is_raw)과 같을 때만."""
    from app.grid_paper import prices as PR
    from app.grid_paper import records as RC

    try:
        r = etf_row(db, j)
        ev, _bad = RC.load_evidence(Path(root), now)
        idx = PR.raw_index(ev)
    except Exception:  # noqa: BLE001 — 근거 못 읽음 = 주수만 확인 필요
        return {"status": "check_required", "text": "주수 확인 필요", "through": None}
    days = sorted({d for (d, _s) in idx})
    through = days[-1] if days else None
    row = PR.PRow(*r) if r else None
    if row is None or not PR.closed_row(row, now) or not PR.is_raw(row, idx):
        return {
            "status": "check_required",
            "text": "주수 확인 필요",
            "through": through,
        }
    c = int(row.close)
    tick = floor_tick(Fraction(c))
    out = {"lump": qty_for(P.PRINCIPAL, c)}
    for k, sp in P.SPLITS.items():
        out[k] = qty_for(sp["budget"], tick)
    text = f"일괄 {out['lump']}주 · 5분할 {out['split5']}주 · 10분할 {out['split10']}주({md(j)} 원가격 {c:,}원)"
    return {"status": "ok", "text": text, "through": through, "price": c, **out}


# ── 한 벌 ──────────────────────────────────────────────────────────────────────────
def build(
    db: Path,
    expected: Optional[str],
    now: datetime,
    *,
    root: Path = Path("."),
    calendar_dir: Optional[Path] = None,
    basis_note: Optional[str] = None,
    hold: Optional[str] = None,
    ref: Optional[dict] = None,
    href: Optional[dict] = None,
) -> dict[str, Any]:
    """`hold` = 기준일을 확정하지 못한 사유(주간 · 마감 여부 확인 불가) — 값은 보이되 확인 필요."""
    try:
        out = _build(
            Path(db), expected, now, Path(root), calendar_dir, basis_note, ref, href
        )
        if hold and not out["reason"]:
            out.update(status="check_required", reason=hold)
    except Exception as e:  # noqa: BLE001 — 이 칸만 확인 필요(기존 응답은 그대로)
        out = {
            "status": "check_required",
            "expected_j": expected,
            "j": None,
            "previous": False,
            "reason": f"하락 점검 근거를 읽지 못함({type(e).__name__})",
            "basis_note": basis_note,
            "situation": None,
            "research": None,
        }
    # 근거 지문 = 이 칸 전체(연구판 · 쓴 코스피 행 · 주수 근거 · 상태가 하나라도 다르면 다름 · 복사 대조용)
    body = json.dumps(out, ensure_ascii=False, sort_keys=True, default=str)
    out["fingerprint"] = hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]
    return out


def weekly_basis(
    summary: Any, calendar_dir: Optional[Path] = None
) -> dict[str, Optional[str]]:
    """주간 기대 J(판정 Q2) — 후보 가격 기준일 · 장중 저장값이 있으면 직전 거래일 · 마감 여부를 모르면 확인 필요.

    읽지 못하면(날짜 형식 등) 기대 J 없이 확인 필요 사유만 — 주간 응답의 다른 칸에는 번지지 않는다."""
    try:
        return _weekly_basis(summary, calendar_dir)
    except Exception as e:  # noqa: BLE001
        return {
            "expected": None,
            "note": None,
            "hold": f"후보 가격 기준일 확인 불가({type(e).__name__})",
        }


def _weekly_basis(
    summary: Any, calendar_dir: Optional[Path]
) -> dict[str, Optional[str]]:
    end = (summary or {}).get("end_date")
    st = (summary or {}).get("price_state") or {}
    if not end:
        return {"expected": None, "note": None, "hold": "후보 가격 기준일 없음"}
    if st.get("intraday_count"):
        prev = expected_previous_trading_day(end, calendar_dir=calendar_dir)
        note = f"후보 기준일 {md(end)} 장중 → 전 거래일"
        return {"expected": prev, "note": note, "hold": None}
    if st.get("unknown_count") or not st.get("after_close_count"):
        return {
            "expected": end,
            "note": None,
            "hold": f"후보 가격 {md(end)} 마감 여부 확인 불가",
        }
    return {"expected": end, "note": None, "hold": None}


def with_basis(morning: Any, db: Path, now: datetime, basis: Any) -> Any:
    """주간(PLAN §6-2) — 아침 기준 응답 사본의 이 칸을 주간 기대 J(`weekly_basis`) 칸으로 바꾼다.

    `basis` 가 없으면(오늘) 그대로 · 아침 기준을 못 읽었으면(None) 그대로(시장 칸과 같이 확인 불가)."""
    if basis is None or morning is None:
        return morning
    b = basis if isinstance(basis, dict) else {"hold": "후보 가격 기준일 확인 불가"}
    de = build(db, b.get("expected"), now, basis_note=b.get("note"), hold=b.get("hold"))
    return {**morning, "drawdown_entry": de}


def _build(
    db, expected, now, root, calendar_dir, basis_note, ref, href=None
) -> dict[str, Any]:
    rows = kospi_rows(db)
    loc = locate(rows, expected, calendar_dir, now)
    pos = loc["pos"] or loc["prev"]
    res, rwhy = research(root, now, ref)
    out: dict[str, Any] = {
        "expected_j": expected,
        "j": pos["j"] if pos else None,
        "previous": loc["pos"] is None and pos is not None,
        "reason": loc["reason"],
        "basis_note": basis_note,
        "situation": pos["situation"] if pos else None,
        "situation_text": SITN[pos["situation"]] if pos else None,
        "market": (
            None
            if pos is None
            else {
                k: pos[k]
                for k in (
                    "h60_text",
                    "r5_text",
                    "r20_text",
                    "h60_day",
                    "k5_day",
                    "k20_day",
                )
            }
        ),
        "kospi": pos["rows"] if pos else None,
        "research": None,
        "research_reason": rwhy,
        "flip": FLIP[pos["situation"]] if pos else None,
    }
    if loc["reason"]:
        out["status"] = "check_required"
    elif res is None:
        out["status"] = "no_research"
    elif pos["situation"] == "out":
        out["status"] = "out_of_scope"
    else:
        out["status"] = "ok"
    if res is not None:
        r = res["_ref"]
        out["research"] = {
            "run": r["run"],
            "train_end": P.TRAIN_END,
            "verified_at": res["_verified_at"],
        }
    if pos is not None:  # 첫 화면(설계 V3 §2) — 연구 값이 없으면 현재 시장만
        out["view"] = view(out)
    if pos is None or res is None:
        return out
    if pos["situation"] == "out":  # 범위 밖 — 쓴 자료 · 바뀌는 조건만(연구 값 없음)
        out["detail"] = [
            {"title": "연구 범위", "lines": [f"결과가 바뀌는 조건: {out['flip']}"]},
            sources(pos, res),
        ]
        return out
    sit = pos["situation"]
    f = res["freq"][sit]["ranges"]["all"]
    out["sample"] = {"days": f["n"], "clusters": f["clusters"]}
    out["events"] = []
    for e in ("a", "b", "both"):
        ml = (
            ml_view(res, sit, e, pos["j"], pos["x1"], pos["x2"])
            if e != "both"
            else None
        )
        out["events"].append(
            {"key": e, "label": EVN[e], "rate": rate(f[e], f["n"]), "ml": ml}
        )
    whys = [x["ml"]["why"] for x in out["events"] if x["ml"] and not x["ml"]["shown"]]
    out["ml_note"] = (
        f"ML 추정 미확인 · {whys[0]}"
        if whys and len(set(whys)) == 1 and len(whys) == 2
        else None
    )
    out["ledger"] = ledger_view(res, sit)
    out["shares"] = sh = shares(db, root, pos["j"], now)
    out["detail"] = detail(res, sit, pos)
    if sh["status"] != "ok":  # 판정 Q5 — 미확보 사유 날짜는 상세에
        through = md(sh["through"]) if sh["through"] else "없음"
        out["detail"][-1]["lines"].append(
            f"지금 주수: 원가격 근거 {through}까지 · 기준일 {md(pos['j'])} 원가격 미확인"
        )
    lg = res["ledger"]
    g, pp = lg["summary"][sit]["all"], lg["pairs"][sit]
    hz, hwhy = horizon(root, res, now, href)
    out["horizon"] = {"id": hz["id"] if hz else None, "reason": hwhy}
    out["view"] = view(out, f, g, pp, hz, hwhy)
    out["horizon_detail"] = horizon_detail(
        f, hz["events"][sit] if hz else None, g, hz["ledger"][sit] if hz else None
    )
    return out


COPY_HEAD = "[하락장 신규 진입 점검 · 연구 참고 · 매수 신호 아님]"


def copy_items(de: Optional[dict]) -> list[str]:
    """AI 복사 항목(화면과 같은 글자 · 모의 원금 100만 원 장부 값과 그 주수 예시만 금액 · 판정 Q6).

    칸 모양이 맞지 않으면 이 묶음만 확인 필요 한 줄 — 복사 글의 다른 묶음에는 번지지 않는다."""
    try:
        return _copy_items(de)
    except Exception as e:  # noqa: BLE001
        return [f"확인 필요: 하락 점검 복사 글을 만들지 못함({type(e).__name__})"]


def _copy_items(de: Optional[dict]) -> list[str]:
    if not de or not de.get("j"):
        return [f"확인 필요: {(de or {}).get('reason') or '근거 없음'}"]
    note = f"({de['basis_note']})" if de.get("basis_note") else ""
    head = f"기준일: {md(de['j'])} 코스피 확정 종가{note} · 평가: KODEX 200"
    if de["status"] == "check_required":
        head += f" · 확인 필요(기대 {md(de['expected_j'])} · {de['reason']})"
    m = de["market"]
    out = [
        head,
        f"시장 상태: {de['situation_text']}"
        f"(60일 고점 대비 {m['h60_text']} · 최근 5거래일 {m['r5_text']} · 코스피)",
    ]
    if de.get("research") is None:
        return out + [f"연구 근거 확인 필요: {de.get('research_reason')}"]
    if de["situation"] == "out":
        return out + [
            f"결과가 바뀌는 조건: {de['flip']}",
            f"연구판: {de['research']['run']}",
        ]
    s = de["sample"]
    out.append(
        f"과거 관측: {s['days']}일 / {s['clusters']}묶음"
        " · 연결가격(분배금 따로 안 얹음) · 비용 각 0.2%"
    )
    for e in de["events"]:
        ml, tail = e["ml"], ""
        if ml is not None:
            tail = (
                f" · ML {ml['text']}(전향 미확인 · {ml['same']})"
                if ml["shown"]
                else f" · ML 미확인({ml['why']})"
            )
        out.append(f"{e['label']}: {e['rate']}{tail}")
    lg = de.get("ledger")
    if lg:
        parts = " · ".join(
            f"{r['label']} {r['ret']} / {r['mdd']} / 미투입 {r['cash']}"
            for r in lg["rows"]
        )
        out.append(
            f"모의 원금 100만 원(원가격 · {lg['days']}일 / {lg['clusters']}묶음 · 분배락 든 창 제외"
            f" · 평균 순수익률 / 평균 최대낙폭 / 평균 미투입 현금): {parts}"
        )
        out.append(f"비교 결론: {lg['text']}")
        if lg["split_gap"]:
            out.append(lg["split_gap"])
    sh = de.get("shares") or {}
    if sh.get("status") == "ok":
        out.append(f"모의 100만 원 지금 첫 매수 주수(비용 포함): {sh['text']}")
    out.append(f"결과가 바뀌는 조건: {de['flip']}")
    return out + [f"연구판: {de['research']['run']}"]


def copy_lines(de: Optional[dict]) -> list[str]:
    """일일 복사 블록 — 머리 + 항목(앞에 '- ')."""
    return [COPY_HEAD] + [f"- {x}" for x in copy_items(de)]
