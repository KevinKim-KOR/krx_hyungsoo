"""POC8-09 시험 도구 — 가짜 키움 응답 · 임시 보관소 두 곳(OCI · 이 기기) · 임시 저장소."""

from __future__ import annotations

import json
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional, Sequence

from app.grid_price import ledger as LG
from app.kiwoom_investor_flow import KiwoomAuthError, KiwoomFlowError
from app.ml_evidence import daily_price as DP
from app.ml_evidence import store
from tests._live_guard import PROJECT_ROOT
from tests._poc8_08_fixture import CAL, KW, kst

EV = store.EVIDENCE_ROOT
# (날짜, 시가, 고가, 저가, 종가) — 이어지는 거래일(실제 거래일 파일의 날) · 숫자는 시험용
BARS = [
    ("2026-10-28", 100, 110, 90, 100),
    ("2026-10-29", 101, 111, 95, 105),
    ("2026-10-30", 104, 109, 99, 102),
    ("2026-11-02", 102, 108, 98, 104),
    ("2026-11-03", 104, 112, 101, 110),
]


def raw_row(
    day: str,
    bar: Sequence[int],
    pred: Optional[int],
    code: str = "",
    ratio: str = "",
    **over: Any,
) -> dict[str, Any]:
    """키움 ka11081 한 행 — `pred` = 전일 대비(기준가 = 종가 − pred)."""
    o, h, lo, c = bar
    sign = "3" if not pred else ("2" if pred > 0 else "5")
    r = {
        "dt": day.replace("-", ""),
        "open_pric": f"+{o}",
        "high_pric": f"+{h}",
        "low_pric": f"-{lo}",
        "cur_prc": f"+{c}",
        "pred_pre": "0" if not pred else f"{pred:+d}",
        "pred_pre_sig": sign,
        "trde_qty": "1",
        "upd_stkpc_tp": code,
        "upd_rt": ratio,
    }
    r.update(over)
    return {k: v for k, v in r.items() if v is not ...}


def rows_of(bars=BARS, **special: dict[str, Any]) -> list[dict[str, Any]]:
    """이어지는 원가격 행(최근 날부터). `special["d20261029"]` = 그날 `raw_row` 에 넘길 값(pred · code · ratio · 칸)."""
    out, prev = [], None
    for day, *bar in bars:
        kw = dict(special.get("d" + day.replace("-", ""), {}))
        pred = kw.pop("pred", 0 if prev is None else bar[3] - prev)
        out.append(raw_row(day, kw.pop("bar", bar), pred, **kw))
        prev = bar[3]
    return out[::-1]


def body(rows: list[dict[str, Any]], **over: Any) -> dict[str, Any]:
    return {
        "stk_cd": "069500",
        "result_list": rows,
        "return_code": 0,
        "return_msg": "정상적으로 처리되었습니다",
        **over,
    }


def real_body(until: str = "2026-12-04") -> dict[str, Any]:
    """POC8-03 때 받은 실제 응답 하나(최근 응답 · git 밖) — 그 날까지만 잘라 쓴다."""
    for line in (PROJECT_ROOT / KW).read_text(encoding="utf-8").splitlines():
        d = json.loads(line)
        if d.get("api_id") != "ka11081" or d["params"].get("base_dt") != "20261204":
            continue
        b = json.loads(d["body"])
        cut = until.replace("-", "")
        b["result_list"] = [r for r in b["result_list"] if r["dt"] <= cut]
        return b
    raise AssertionError("보관 응답이 없음")


class Kiwoom:
    """토큰 · 일봉 두 동작만. `answers` = 차례로 돌려줄 응답(dict) 또는 던질 예외."""

    def __init__(self, *answers: Any, token: Optional[Exception] = None) -> None:
        self.answers, self.token = list(answers), token
        self.calls: list[tuple[str, ...]] = []

    def issue_token(self) -> None:
        self.calls.append(("token",))
        if self.token is not None:
            raise self.token

    def etf_daily_raw(self, ticker: str, base_date: str) -> tuple[str, dict]:
        self.calls.append(("chart", ticker, base_date))
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(a, Exception):
            raise a
        return json.dumps(a, ensure_ascii=False), a


AUTH = KiwoomAuthError("토큰 발급 실패(HTTP 200 · 코드 8050 · IP 203.0.113.7 미등록)")
REFUSED = KiwoomFlowError("일봉 조회 실패(HTTP 200 · 코드 1700 · 한도 초과)")


def make_db(path: Path, closes: dict[str, float], **over: Any) -> Path:
    """OCI 시장 DB — 거래소 공식 종가 표만."""
    path.parent.mkdir(parents=True, exist_ok=True)
    from app.market_briefing.krx_store import _SCHEMA, PRICE_BASIS, SOURCE, TABLE

    with sqlite3.connect(path) as con:
        con.executescript(_SCHEMA)
        for d, c in closes.items():
            con.execute(
                f"INSERT OR REPLACE INTO {TABLE} VALUES (?,?,?,?,?,?)",
                (
                    d,
                    "069500",
                    c,
                    over.get("source", SOURCE),
                    over.get("basis", PRICE_BASIS),
                    d + "T23:10:00+00:00",
                ),
            )
    return path


def calendar(root: Path) -> Path:
    dst = root / CAL
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(PROJECT_ROOT / CAL, dst)
    return dst.parent


def collect(
    root: Path,
    at: str,
    client: Any,
    *,
    closes: Optional[dict[str, float]] = None,
    db: Optional[Path] = None,
    site: str = "OCI",
) -> tuple[str, dict[str, Any]]:
    """OCI 한 회차(가격 근거 단계만) → 묶음 공개. (묶음 번호, grid_price 칸)."""
    when = kst(at)
    ev = root / EV
    db = db or root / "oci.sqlite"
    if closes is not None:
        make_db(db, closes)
    deps = SimpleNamespace(price_client=client, now=lambda: when, sleep=lambda _s: None)
    runs, _ = store.list_runs(ev)
    objects: dict[str, dict] = {}

    def add(info, role, fmt):
        entry = {"sha256": info["sha256"], "bytes": info["bytes"]}
        objects[info["sha256"]] = entry | {"role": role, "format": fmt}
        return info["sha256"]

    rid = store.new_run_id(when)
    sec = DP.run_price_step(
        root=ev,
        db_path=db,
        calendar_dir=calendar(root),
        deps=deps,
        runs=[r for r in runs if r.manifest["kind"] == LG.KIND],
        today=when.date(),
        run_id=rid,
        site=site,
        add=add,
    )
    publish(ev, rid, when, sec, list(objects.values()), site=site)
    return rid, sec


def publish(ev, rid, when, sec, objects, *, site="OCI", kind=LG.KIND) -> None:
    m = {
        "schema": store.SCHEMA,
        "run_id": rid,
        "kind": kind,
        "site": site,
        "status": "OK",
        "today_kst": when.date().isoformat(),
        "sources": {} if sec is None else {LG.SECTION: sec},
        "objects": objects,
    }
    store.publish_run(ev, m, clock=lambda: when)


def carry(src: Path, dst: Path, rid: str, at: str) -> None:
    """OCI 묶음 하나를 이 기기로(가져오기가 끝난 모양 — object 를 다 받은 뒤 manifest 공개)."""
    a, b = src / EV, dst / EV
    data = (a / "runs" / rid / "manifest.json").read_bytes()
    for o in json.loads(data)["objects"]:
        store.put_file(b, store.object_path(a, o["sha256"]), o["sha256"])
    stamp = store.iso(kst(at))
    store.publish_copied(b, data, lambda: {"copied_at_pc": stamp})


def utc(text: str) -> datetime:
    return kst(text).astimezone(timezone.utc)
