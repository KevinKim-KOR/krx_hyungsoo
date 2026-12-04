"""POC7-10 시험 자료 — 합성 코스피 경로 · 합성 069500 봉인 DB · 합성 공통 구간(라이브 DB · 실제 연구 폴더 안 씀)."""

from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Optional

from app.drawdown_reentry.data import Line
from app.drawdown_reentry.protocol import Config
from tests import _krx_fixture as KF


def legs(start: float, *parts: tuple[int, float]) -> list[float]:
    """(날 수, 끝 값) 조각을 직선으로 이은 종가(소수 둘째 자리)."""
    out = [start]
    for n, end in parts:
        a = out[-1]
        out += [round(a + (end - a) * (i + 1) / n, 2) for i in range(n)]
    return out


# 사례 다섯 — 조기 → 확인 · 조기 → 무효화 → 확인 · 조기 → 미결 · 같은 날 · 신호 미발생(사이 = 평평한 70일)
CASE_PATH = legs(
    2000.0,
    (69, 2000.0),
    (10, 1780.0),  # 사례 1 — −11%
    (5, 1870.0),  # +5.06% → 조기
    (5, 1960.0),  # +10.1% → 확인
    (120, 1960.0),
    (10, 1740.0),  # 사례 2
    (5, 1830.0),  # 조기
    (5, 1700.0),  # 저점 이탈 → 무효화
    (5, 1880.0),  # +10.6% → 확인
    (120, 1880.0),
    (10, 1670.0),  # 사례 3
    (5, 1760.0),  # 조기(+5.4%) · 그 뒤 평평 → 미결
    (120, 1760.0),
    (10, 1560.0),  # 사례 4
    (1, 1730.0),  # 하루 +10.9% → 같은 날
    (120, 1730.0),
    (10, 1540.0),  # 사례 5 · 그 뒤 평평 → 신호 미발생
    (90, 1540.0),
)


def cents(xs: list[float]) -> list[int]:
    return [round(x * 100) for x in xs]


def iso(d: str) -> str:
    return f"{d[:4]}-{d[4:6]}-{d[6:]}"


def make_line(
    k_path: list[float], etf: Optional[list[float]] = None, start: int = 20200102
) -> Line:
    """합성 공통 구간 — 069500 = 코스피 비례(또는 지정) · 시가 = 종가 · 모두 체결 가능."""
    days = [iso(d) for d in KF.trading_dates(len(k_path), start=start)]
    px = etf if etf is not None else [x * 5.0 for x in k_path]
    return Line(
        dates=days,
        k=cents(k_path),
        kv=list(k_path),
        I=list(px),
        O=list(px),
        row=[True] * len(px),
        ok=[True] * len(px),
        seg=[0] * len(px),
        check={},
    )


def sealed_db(
    tmp: Path, n_days: int, start: int = 20200102, zero_vol: tuple = (), scale=None
):
    """069500 만 있는 합성 봉인 DB — 반환 (경로 · content_sha · 날짜 YYYYMMDD 목록)."""
    dates = KF.trading_dates(n_days, start=start)
    closes = scale if scale is not None else [10000.0] * n_days
    vols = [0 if i in zero_vol else 1000 for i in range(n_days)]
    rows = KF.series_rows("069500", dates, closes, volumes=vols, name="KODEX 200")
    for i, d in enumerate(
        dates
    ):  # 시가 ≠ 종가(고르지 않은 틈) · 고가 · 저가는 둘을 감쌈
        row = rows[d]
        c = float(row["TDD_CLSPRC"])
        o = round(c * (1 + 0.004 * ((i % 7) - 3)), 4)
        row["TDD_OPNPRC"] = f"{o:.4f}"
        row["TDD_HGPRC"] = f"{max(o, c):.4f}"
        row["TDD_LWPRC"] = f"{min(o, c):.4f}"
    db = tmp / "sealed.sqlite"
    return db, KF.build_sealed_db(db, KF.rows_by_date(rows)), dates


def kospi_file(
    tmp: Path, dates: list[str], closes: list[float], extra: int = 0
) -> tuple[Path, str]:
    """POC6-19 사본 꼴 코스피 파일(축 끝 뒤 행 extra 개 더함) — 반환 (경로 · sha256)."""
    rows = [[iso(d), c, "TEST"] for d, c in zip(dates, closes)]
    last = date.fromisoformat(rows[-1][0])
    for i in range(extra):
        rows.append(
            [date.fromordinal(last.toordinal() + 1 + i).isoformat(), closes[-1], "TEST"]
        )
    body = json.dumps(
        {"rows": rows, "source_table": "test"}, ensure_ascii=False
    ).encode("utf-8")
    p = tmp / "kospi.json"
    p.write_bytes(body)
    return p, hashlib.sha256(body).hexdigest()


def flow_cfg(
    tmp: Path, skip: int = 3, zero_vol: tuple = (), expected=None, **kw
) -> Config:
    """흐름 시험 설정 — 069500 축 앞 skip 일은 코스피 없음(공통 구간 시작 어긋남 시험)."""
    n = len(CASE_PATH) + skip
    etf = [10000.0] * skip + [x * 5.0 for x in CASE_PATH]
    db, content, dates = sealed_db(tmp, n, zero_vol=zero_vol, scale=etf)
    kp, ksha = kospi_file(tmp, dates[skip:], CASE_PATH, extra=kw.pop("extra", 2))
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


def pins(cfg: Config, lid: Optional[str] = None) -> dict:
    """검산의 기록 밖 고정값(verify.ANCHORS 꼴) — 지금 디스크의 lock.json · run.json 해시(실행 직후에 잰다)."""
    locks = Path(cfg.root) / "locks"
    lid = (
        lid or sorted(p.name for p in locks.iterdir() if not p.name.startswith("."))[-1]
    )
    d = locks / lid
    return {
        lid: {
            "lock_sha256": hashlib.sha256((d / "lock.json").read_bytes()).hexdigest(),
            "run_sha256": hashlib.sha256(
                (d / "run" / "run.json").read_bytes()
            ).hexdigest(),
        }
    }
