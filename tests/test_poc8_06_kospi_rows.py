"""POC8-06 코스피 행 조건(판정 Q2 · 검증자 r1 F1 · r2 F4) — 한 행만 바꿈 × 나머지 정상 · 받은 시각 경계 ·
이전 기준일(개수 제한 없음) · 달력이 있는 해 / 없는 해의 빠진 행 · 값 이상 행.

장치(`env` · `de` · 합성 시장 DB · 연구판)는 `test_poc8_06_current.py` 것을 그대로 쓴다(KS-10 근접 · 시험 파일만 나눔).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.drawdown_entry import current as DE
from app.drawdown_entry import current_text as DT
from app.market_benchmark_store import KOSPI_SOURCE
from app.market_evidence_reads import SOURCE_LABEL
from tests.test_poc6_29_morning_basis import _weekdays
from tests.test_poc8_06_current import J, de, env  # noqa: F401 — 같은 장치


# ── 코스피 행 조건(판정 Q2 · 검증자 r1 F1) — 한 행만 바꿈 × 나머지 정상 ─────────────────────────
def set_row(db: Path, day: str, **kw) -> None:
    """합성 시장 DB(임시 파일)의 코스피 한 행 출처 · 받은 시각만 바꾼다."""
    sets = ", ".join(f"{k} = ?" for k in kw)
    with sqlite3.connect(db) as con:
        n = con.execute(
            f"UPDATE market_benchmark_daily_price SET {sets}"
            " WHERE benchmark_id = 'KOSPI' AND date = ?",
            (*kw.values(), day),
        ).rowcount
    assert n == 1


WIN = _weekdays("2026-06-01", J)[-60:]  # J 의 60거래일 창(합성 · 휴장 없음)
MID = WIN[30]
SAME_DAY = "2026-10-29T06:00:00.000000Z"  # 10/29 15:00 KST — 그날이 끝나기 전


AFTER = "2026-10-30T00:30:00.000001Z"  # 조회 시각(NOW) 1마이크로초 뒤


@pytest.mark.parametrize(
    "day,kw,why",
    [
        (
            J,
            {"source": "FinanceDataReader/KS11"},
            "코스피 10/29 종가가 KRX 공식 값이 아님",
        ),
        (J, {"source": "NAVER_FDR"}, "코스피 10/29 종가가 KRX 공식 값이 아님"),
        (J, {"created_at": SAME_DAY}, "코스피 10/29 종가를 그날이 끝나기 전에 받음"),
        (J, {"created_at": ""}, "코스피 10/29 종가를 그날이 끝나기 전에 받음"),
        (
            J,
            {"created_at": "2026-10-30 09:00"},
            "코스피 10/29 종가를 그날이 끝나기 전에 받음",
        ),
        (J, {"created_at": AFTER}, "코스피 10/29 종가를 조회 시각 뒤에 받음"),
        (
            J,
            {"created_at": "2026-10-31T00:00:00Z"},
            "코스피 10/29 종가를 조회 시각 뒤에 받음",
        ),
        (MID, {"source": "KIWOOM/x"}, f"코스피 {DT.md(MID)} 종가 출처 미승인"),
        (MID, {"source": ""}, f"코스피 {DT.md(MID)} 종가 출처 미승인"),
        (
            MID,
            {"created_at": f"{MID}T06:59:59.000000Z"},
            f"코스피 {DT.md(MID)} 종가를 그날이 끝나기 전에 받음",
        ),
        (MID, {"created_at": AFTER}, f"코스피 {DT.md(MID)} 종가를 조회 시각 뒤에 받음"),
        # 값 이상(비었거나 0 이하 · 소수 둘째 자리 아래 · 글자) = 행은 저장된 날로 세고 확인 필요(휴장으로 넘기지 않음)
        (J, {"close": None}, "코스피 10/29 종가 값 이상"),
        (MID, {"close": None}, f"코스피 {DT.md(MID)} 종가 값 이상"),
        (MID, {"close": 0}, f"코스피 {DT.md(MID)} 종가 값 이상"),
        (MID, {"close": -9500.0}, f"코스피 {DT.md(MID)} 종가 값 이상"),
        (MID, {"close": 9500.123}, f"코스피 {DT.md(MID)} 종가 값 이상"),
        (MID, {"close": "x"}, f"코스피 {DT.md(MID)} 종가 값 이상"),
        (MID, {"close": float("inf")}, f"코스피 {DT.md(MID)} 종가 값 이상"),
    ],
)
def test_kospi_row_rules_mark_check_required(env, day, kw, why):  # noqa: F811
    """기준일 = KRX 공식 · 확정(그날이 끝난 뒤 · 조회 시각 전에 받음) / 창 = 기존 승인 출처 · 같은 받은 시각 조건 —
    어긋나면 확인 필요 + 사유 · 이전 기준일 = 그 행을 창에 넣지 않는 가장 최근 J(J 행이면 10/28 · 창 가운데면 그 앞날)."""
    set_row(env["db"], day, **kw)
    got = de(env)
    assert (got["status"], got["reason"], got["previous"]) == (
        "check_required",
        why,
        True,
    )
    assert got["j"] == ("2026-10-28" if day == J else WIN[29])
    assert DE.copy_items(got)[0].endswith(f"{why})")


def _calendar(tmp_path) -> Path:
    """2026 달력 파일(평일 전부) — 달력이 있는 해는 파일이 거래일을 정함."""
    cal = tmp_path / "cal"
    cal.mkdir()
    days = _weekdays("2026-01-01", "2026-12-31")
    (cal / "krx_trading_days_2026.csv").write_text(
        "date\n" + "\n".join(days) + "\n", encoding="utf-8"
    )
    return cal


def _drop_kospi(db: Path, day: str) -> None:
    with sqlite3.connect(db) as con:
        n = con.execute(
            "DELETE FROM market_benchmark_daily_price"
            " WHERE benchmark_id = 'KOSPI' AND date = ?",
            (day,),
        ).rowcount
    assert n == 1


@pytest.mark.parametrize(
    "case,why",
    [
        ("drop", f"코스피 종가 누락 {DT.md(MID)}"),
        ("null", f"코스피 {DT.md(MID)} 종가 값 이상"),
    ],
)
def test_calendar_year_bad_row(env, tmp_path, case, why):  # noqa: F811
    """달력이 있는 해 — 창 안 거래일 행이 없으면 '누락', 값이 이상하면 '값 이상'(이전 기준일 = 그 앞날)."""
    if case == "drop":
        _drop_kospi(env["db"], MID)
    else:
        set_row(env["db"], MID, close=None)
    got = de(env, calendar_dir=_calendar(tmp_path))
    assert (got["status"], got["reason"], got["j"]) == ("check_required", why, WIN[29])


def test_no_calendar_year_bad_value_is_not_a_holiday(env):  # noqa: F811
    """달력이 없는 해(평일 fallback · 저장된 평일만 셈) — 행이 없는 평일은 휴장(기존 거래일 계약)이지만,
    값만 이상한 행은 저장된 날이라 창에 남아 확인 필요(검증자 r2 독립 검토 · 휴장으로 넘겨 ok 가 되지 않음)."""
    _drop_kospi(env["db"], MID)
    got = de(env)
    assert (got["status"], got["j"], got["kospi"]["first"]) == ("ok", J, "2026-08-06")
    set_row(env["db"], WIN[31], close=None)
    got = de(env)
    assert (got["status"], got["reason"], got["j"]) == (
        "check_required",
        f"코스피 {DT.md(WIN[31])} 종가 값 이상",
        WIN[30 - 1],
    )


def test_kospi_row_received_exactly_at_query_time_is_ok(env):  # noqa: F811
    """조회 시각과 같은 시각에 받은 행 = 조회 시각에 이미 받은 값(POC8-01 `got_by` · 경계 포함)."""
    for d in (J, MID):
        set_row(env["db"], d, created_at="2026-10-30T00:30:00Z")
    got = de(env)
    assert (got["status"], got["reason"], got["j"]) == ("ok", None, J)


@pytest.mark.parametrize("n_bad", [11, 40])
def test_previous_basis_searches_past_ten_days(env, n_bad):  # noqa: F811
    """검증자 r2 F4 재현: 최근 n 거래일(J 포함)이 확정 전 수신이어도 그 앞의 유효한 J 를 이전 기준일로(개수 제한 없음)."""
    for d in WIN[-n_bad:]:
        set_row(env["db"], d, created_at=f"{d}T06:00:00.000000Z")
    got = de(env)
    assert (got["status"], got["previous"], got["j"]) == (
        "check_required",
        True,
        WIN[-n_bad - 1],
    )
    # 사유 = 기대 J 창에서 날짜순 첫 어긋난 행
    assert (
        got["reason"] == f"코스피 {DT.md(WIN[-n_bad])} 종가를 그날이 끝나기 전에 받음"
    )


def test_previous_basis_candidate_must_be_krx_official(env, monkeypatch):  # noqa: F811
    """이전 기준일 후보 = KRX 공식 행이 있는 날만 — 그 앞날 행이 승인 출처(네이버)여도 J 가 될 수 없어 한 날 더 앞."""
    for d in WIN[-11:]:
        set_row(env["db"], d, created_at=f"{d}T06:00:00.000000Z")
    for d in WIN[-20:-11]:
        set_row(env["db"], d, source="NAVER_FDR")
    seen = []
    orig = DE._window

    def spy(rows, j, *a):
        seen.append(rows[j][1])
        return orig(rows, j, *a)

    monkeypatch.setattr(DE, "_window", spy)
    got = de(env)
    assert (got["previous"], got["j"]) == (True, WIN[-21])
    # 창을 세는 날 = KRX 공식 행이 있는 날만(시세 DB 앞쪽 네이버 · FDR 3,051행을 요청마다 세지 않음)
    assert set(seen) == {KOSPI_SOURCE} and len(seen) == 12


def test_no_valid_basis_anywhere_shows_no_values(env):  # noqa: F811
    """모든 행을 조회 시각 뒤에 받았으면 이전 기준일도 없음 → 값 없이 확인 필요 + 사유."""
    with sqlite3.connect(env["db"]) as con:
        con.execute(
            "UPDATE market_benchmark_daily_price SET created_at = ? WHERE benchmark_id = 'KOSPI'",
            (AFTER,),
        )
    got = de(env)
    assert (got["status"], got["j"], got["previous"]) == ("check_required", None, False)
    assert got["reason"] == f"코스피 {DT.md(WIN[0])} 종가를 조회 시각 뒤에 받음"
    assert DE.copy_items(got) == [f"확인 필요: {got['reason']}"]


@pytest.mark.parametrize(
    "src",
    ["FinanceDataReader/KS11", "NAVER_FDR", KOSPI_SOURCE],
    ids=["FDR", "네이버", "KRX"],
)
def test_kospi_window_accepts_existing_approved_sources(env, src):  # noqa: F811
    """창 안 J 아닌 날의 기존 승인 출처(연구 사본과 같은 세 출처) · 다음 날 00:00 KST 정각 수신 = 그대로 ok."""
    set_row(
        env["db"], MID, source=src, created_at=f"{MID}T15:00:00.000000Z"
    )  # 그날 24:00 KST 정각
    got = de(env)
    assert (got["status"], got["reason"], got["j"]) == ("ok", None, J)
    assert DE.APPROVED == frozenset(SOURCE_LABEL) and len(DE.APPROVED) == 3
