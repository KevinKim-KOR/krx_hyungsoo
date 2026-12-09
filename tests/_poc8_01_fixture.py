"""POC8-01 시험 자료 — 합성 코스피 경로 · 합성 069500 봉인 DB · 합성 맥 시세 DB · 합성 근거 파일(모두 tmp).

라이브 DB · 실제 연구 폴더 · 실제 근거 파일을 쓰지 않는다. 축 = 2020-01-02 부터의 평일.
판단일 범위는 시험이 study · sapal 모듈 이름을 바꿔 넣는다(protocol 의 판정 값은 그대로).
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from app.drawdown_reentry.data import Line
from app.grid_paper import records as RC
from app.regime_compare.protocol import Config
from tests import _krx_fixture as KF
from tests import _poc7_10_fixture as F10

legs = F10.legs
iso = F10.iso
cents = F10.cents

PATH = legs(
    2000.0,
    (70, 2000.0),  # 평평 — 폭 0 · 추세 같음(현금)
    (40, 2300.0),  # 상승
    (10, 2000.0),  # −13% → 급락 사례
    (5, 2110.0),  # +5.5% → 반등
    (5, 2150.0),
    (5, 2210.0),  # +10.5% → 반등 끝
    (5, 2260.0),
    (5, 2190.0),  # 박스
    (5, 2260.0),
    (5, 2190.0),
    (5, 2260.0),
    (5, 2190.0),
    (5, 2260.0),
    (5, 2190.0),
    (30, 2100.0),  # 내림
    (60, 2600.0),  # 상승 — 원가격 근거 구간
)
RAW_TAIL = 16  # 마지막 16일만 시가 · 고가 · 저가가 있고 근거 기록에 있음
FETCHED = "2026-12-05T05:41:58Z"
OLD_FETCH = "2026-07-02T14:28:10Z"
NEW_FETCH = "2026-12-07T07:24:49Z"
RID = "d9ed7459fd02a122cf6efb2da0a1d02f"


def etf_px(k_path: list[float]) -> list[float]:
    return [
        round(x * 5.0 * (1 + 0.002 * ((i % 5) - 2)), 2) for i, x in enumerate(k_path)
    ]


def make_line(k_path: list[float], etf=None, opn=None) -> Line:
    days = [iso(d) for d in KF.trading_dates(len(k_path), start=20200102)]
    px = etf if etf is not None else etf_px(k_path)
    return Line(
        dates=days,
        k=cents(k_path),
        kv=list(k_path),
        I=list(px),
        O=list(opn if opn is not None else px),
        row=[True] * len(px),
        ok=[True] * len(px),
        seg=[0] * len(px),
        check={},
    )


def bar(c: float) -> list[float]:
    return [round(c * 0.99, 2), round(c * 1.01, 2), round(c * 0.98, 2), c]


def market_db(tmp: Path, days: list[str], k_path: list[float], px: list[float]) -> Path:
    p = tmp / "market.sqlite"
    with closing(sqlite3.connect(p)) as con:
        con.execute(
            "CREATE TABLE market_benchmark_daily_price(benchmark_id TEXT, benchmark_name TEXT,"
            " date TEXT, close REAL, source TEXT, created_at TEXT)"
        )
        con.execute(
            "CREATE TABLE etf_daily_price(ticker TEXT, date TEXT, open REAL, high REAL, low REAL,"
            " close REAL, fetched_at TEXT, source TEXT)"
        )
        for d, c in zip(days, k_path):
            con.execute(
                "INSERT INTO market_benchmark_daily_price VALUES('KOSPI','코스피',?,?,'TEST',?)",
                (d, c, OLD_FETCH),
            )
        n = len(days)
        for i, (d, c) in enumerate(zip(days, px)):
            if i >= n - RAW_TAIL:
                o, h, lo, cc = bar(c)
                row = ("069500", d, o, h, lo, cc, NEW_FETCH, "FinanceDataReader")
            else:
                row = ("069500", d, None, None, None, c, OLD_FETCH, "NAVER_FDR")
            con.execute("INSERT INTO etf_daily_price VALUES(?,?,?,?,?,?,?,?)", row)
        con.commit()
    return p


def evidence_root(tmp: Path, days: list[str], px: list[float]) -> Path:
    root = tmp / "evroot"
    tail = list(zip(days, px))[-RAW_TAIL:]
    basis = {
        "schema": "poc7_16_price_basis_v1",
        "ticker": "069500",
        "batches": [
            {
                "fetched_at": FETCHED,
                "raw_from": tail[0][0],
                "raw_through": tail[-1][0],
                "ex_dates": [],
                "ex_checked_from": tail[0][0],
                "ex_checked_through": tail[-1][0],
                "evidence": ["시험 근거"],
                "recorded_at": "2026-12-06T15:34:14+09:00",
            }
        ],
    }
    p = root / "state/ml/research/poc7_16/price_basis.json"
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps(basis, ensure_ascii=False), encoding="utf-8")
    body = RC.evidence_bytes(
        rid=RID,
        source="FinanceDataReader",
        fetched_at=FETCHED,
        rows=[[d, *bar(c)] for d, c in tail],
        ex_check=None,
        evidence=["시험 근거"],
        recorded_at="2026-12-07T09:24:26+09:00",
        recorded_by="시험",
    )
    q = root / f"state/ml/research/poc7_17/evidence/{RID}.json"
    q.parent.mkdir(parents=True)
    q.write_bytes(body)
    return root


def flow_cfg(tmp: Path, expected=None, **kw) -> Config:
    n = len(PATH)
    px = etf_px(PATH)
    db, content, dates = F10.sealed_db(tmp, n, scale=px)
    days = [iso(d) for d in dates]
    kp, ksha = F10.kospi_file(tmp, dates, PATH, extra=2)
    return Config(
        db=db,
        file_sha=None,
        content_sha=content,
        kospi_src=kp,
        kospi_sha=ksha,
        axis_end=days[-1],
        market_db=market_db(tmp, days, PATH, px),
        ev_root=evidence_root(tmp, days, px),
        root=tmp / "root",
        expected=expected,
        use_expected=False,
        **kw,
    )


def ranges(monkeypatch, first: str = "2020-04-01", last_offset: int = 12) -> None:
    """판단일 범위를 합성 축에 맞춤 — 주 비교표 · 사팔표 · 12/4 자리(계산상 박스 사례)."""
    from app.regime_compare import sapal as SP
    from app.regime_compare import study as ST
    from app.regime_compare import verify_calc as VC

    from app.regime_compare import regimes as RG

    days = [iso(d) for d in KF.trading_dates(len(PATH), start=20200102)]
    last = days[-last_offset]
    k = cents(PATH)
    ss = RG.cases(k)
    box = [
        days[j]
        for j in RG.week_ends(days, first, days[-1])
        if RG.classify(k, j, ss)["regime"] == "box"
    ]
    monkeypatch.setattr(ST, "CASE_DAY", box[0])  # 12/4 자리 = 합성 축의 첫 박스 판단일
    monkeypatch.setattr(ST, "J_FIRST", first)
    monkeypatch.setattr(ST, "J_LAST", last)
    monkeypatch.setattr(SP, "SAPAL_FIRST", first)
    monkeypatch.setattr(SP, "SAPAL_LAST", days[-1])
    monkeypatch.setattr(VC, "WEEKS", (first, last))
    monkeypatch.setattr(VC, "SAPAL_WEEKS", (first, days[-1]))
    from app.regime_compare import verify as VF

    monkeypatch.setattr(  # 보관 코드 다시 계산 프로세스에도 같은 범위(검산 기록 notes 에 남음)
        VF,
        "REPLAY_SET",
        {
            "app.regime_compare.study": {
                "CASE_DAY": box[0],
                "J_FIRST": first,
                "J_LAST": last,
            },
            "app.regime_compare.sapal": {"SAPAL_FIRST": first, "SAPAL_LAST": days[-1]},
        },
    )
