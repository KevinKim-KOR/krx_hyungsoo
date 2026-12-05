"""POC7-11 시험 자료 — 합성 코스피 경로 · 합성 069500 봉인 DB · 합성 공통 구간(라이브 DB · 실제 연구 폴더 안 씀).

합성 축은 2020-01-02 부터의 평일이다(확인 구간 = 2021-01-01 이후 · protocol.SPLIT 그대로).
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from app.drawdown_allocation.protocol import Config
from app.drawdown_reentry.data import Line
from tests import _krx_fixture as KF
from tests import _poc7_10_fixture as F10

legs = F10.legs
cents = F10.cents
iso = F10.iso
pins = F10.pins  # 기록 밖 고정값 꼴(locks/<id>/lock.json · run/run.json 해시)

# 준비 구간 261일(2020 평일) · 확인 구간 276일
PREP = legs(
    2000.0,
    (69, 2000.0),
    (10, 1760.0),  # 준비 사례 — −12%
    (5, 1850.0),  # +5.1% → 조기
    (5, 1940.0),  # +10.2% → 확인
    (171, 1940.0),
)
CONFIRM = legs(
    PREP[-1],
    (10, 1700.0),  # 사례 A — −12.4%
    (5, 1790.0),  # 조기
    (5, 1650.0),  # 저점 이탈 → 무효화
    (70, 1650.0),  # 60거래일을 넘겨 잇는다
    (5, 1830.0),  # +10.9% → 확인(S 뒤 86거래일)
    (60, 1830.0),
    (10, 1610.0),  # 사례 B
    (1, 1780.0),  # 하루 +10.6% → 조기 · 확인 같은 날 → 100%
    (60, 1780.0),
    (10, 1560.0),  # 사례 C — 복귀 없이 끝
    (40, 1560.0),
)[1:]
PATH = PREP + CONFIRM
START = 20200102


def wiggle(k_path: list[float]) -> list[float]:
    """069500 = 코스피 × 5 에 날마다 작은 변동(±0.4%) — 한 달 내내 같은 가격(비중 = 목표 정확히)인 퇴화 경우를 피함."""
    return [x * 5.0 * (1 + 0.002 * ((i % 5) - 2)) for i, x in enumerate(k_path)]


def make_line(
    k_path: list[float],
    etf: Optional[list[float]] = None,
    opn: Optional[list[float]] = None,
    start: int = START,
) -> Line:
    """합성 공통 구간 — 069500 = wiggle(코스피)(또는 지정) · 시가 = 지정(없으면 종가) · 모두 체결 가능."""
    days = [iso(d) for d in KF.trading_dates(len(k_path), start=start)]
    px = etf if etf is not None else wiggle(k_path)
    op = opn if opn is not None else list(px)
    return Line(
        dates=days,
        k=cents(k_path),
        kv=list(k_path),
        I=list(px),
        O=list(op),
        row=[True] * len(px),
        ok=[True] * len(px),
        seg=[0] * len(px),
        check={},
    )


def flow_cfg(
    tmp: Path, skip: int = 0, zero_vol: tuple = (), expected=None, **kw
) -> Config:
    """흐름 시험 설정 — 069500 축 앞 skip 일은 코스피 없음 · 시가는 종가와 다름(F10.sealed_db)."""
    n = len(PATH) + skip
    etf = [10000.0 + i for i in range(skip)] + wiggle(PATH)
    db, content, dates = F10.sealed_db(
        tmp, n, zero_vol=zero_vol, scale=etf, start=START
    )
    kp, ksha = F10.kospi_file(tmp, dates[skip:], PATH, extra=kw.pop("extra", 2))
    return Config(
        db=db,
        file_sha=None,
        content_sha=content,
        kospi_src=kp,
        kospi_sha=ksha,
        axis_end=iso(dates[-1]),
        root=tmp / "root",
        expected=expected,
        use_expected=False,
        **kw,
    )
