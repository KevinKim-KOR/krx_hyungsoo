"""POC7-04 관심 ETF 한 건의 주간 판단 근거와 AI 검토 — 맥북 로컬 연구 CLI(PLAN V1 · 판정 2026-11-24).

POC7-08(PLAN 판정 2026-12-01 M1 · M12 · M13) — 8770 연구 화면은 끝났다. 주간 비교 · 전향 기록은 3000 「주간 ETF 점검」.

```text
serve [--port P] [--end D] [--no-open]   끝남 — 안내 · RESULT RETIRED · 종료 코드 2(포트를 열기 전)
reopen [--id 판단ID]                      저장한 판단을 서버 없이 여는 정적 파일로 내보냄(목록 index.html + 판단마다)
page --ticker T [--end D]                 한 장만 만들기(저장 안 되는 파일 · 복사는 됨)
```
읽기 = PC 시세 DB · 공식 기준정보 · 판단 근거 DB(읽기 전용) · 쓰기 = state/ml/research/poc7_04/ 만 · 외부 조회 0.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from app.candidate_compare import current as CU  # noqa: E402
from app.entry_timing.protocol import new_id, real_root, write_once  # noqa: E402
from app.weekly_decision import evidence as E  # noqa: E402
from app.weekly_decision import history as H  # noqa: E402
from app.weekly_decision import export_saved as EX  # noqa: E402
from app.weekly_decision import page_live as PL  # noqa: E402
from app.weekly_decision import store as ST  # noqa: E402

MARKET_DB = REPO / "state" / "market" / "market_data.sqlite"
DECISION_DB = REPO / "state" / "decision" / "decision_evidence.sqlite"
ROOT = REPO / "state" / "ml" / "research" / "poc7_04"
WEEKLY_FILTERS = {
    "exclude_inverse": True,
    "exclude_leveraged": True,
    "exclude_synthetic": True,
    "exclude_futures": True,
}
DEFAULT_PORT = 8770


def _sources() -> tuple:
    from app import api_etf_compare as AE

    official, state = AE._official()
    dictionary, _ = AE._dictionary()
    # 공식 기준정보를 못 읽으면 None — 빈 목록을 넘기면 '이 ETF 가 공식 기준정보에 없다'로 판정돼 버림
    return (official if state.get("status") == "ok" else None), dictionary


RETIRED = (
    "8770 연구 화면은 끝났습니다(POC7-08) — 주간 비교 · 전향 기록은 3000 「주간 ETF 점검」에서 봅니다.",
    "저장한 판단은: .venv/bin/python scripts/run_weekly_decision.py reopen",
)


def _result(obj: dict) -> None:
    print("RESULT " + json.dumps(obj, ensure_ascii=False), flush=True)


def cmd_serve_retired() -> int:
    """8770 종료(판정 M12) — 앱 · 문맥 · 포트를 만들기 전에 안내만 내고 끝난다."""
    for line in RETIRED:
        print(line, flush=True)
    _result({"status": "RETIRED"})
    return 2


def cmd_reopen(only: str | None) -> int:
    """저장한 판단을 서버 없이 여는 정적 파일로(판정 M13) — 원본은 읽기만 · 새 폴더에만 씀."""
    if not ROOT.is_dir():  # 저장 폴더가 없으면 만들지 않음
        print("저장한 판단 폴더가 없습니다.", flush=True)
        _result({"status": "NOT_FOUND", "count": 0})
        return 2
    try:
        got = EX.export(real_root(ROOT), datetime.now(timezone.utc), only)
    except Exception as e:  # noqa: BLE001 — 확인 필요(종료 코드 2)
        print(f"내보내지 못했습니다 — {type(e).__name__}: {e}", flush=True)
        _result({"status": "ERROR", "why": type(e).__name__})
        return 2
    if got["status"] == "NOT_FOUND":
        print(f"그 판단 기록이 없습니다: {only}", flush=True)
    else:
        print(
            f"저장한 판단 {got['count']}건을 파일로 내보냈습니다 — 목록 파일을 브라우저로 여세요.",
            flush=True,
        )
        if got["status"] == "CHECK":
            print(
                f"확인 필요 — 읽지 못한 기록 {got['broken']}건 · 서버가 필요한 기록 {got['blocked']}건"
                "(목록 파일 아래에 이름)",
                flush=True,
            )
    _result({k: got[k] for k in ("status", "count", "broken", "blocked", "index")})
    return 0 if got["status"] == "OK" else 2


def cmd_page(ticker: str, end: str | None) -> int:
    official, dictionary = _sources()
    ctx = H.load_context(
        MARKET_DB, end, filters=WEEKLY_FILTERS, official=official, dictionary=dictionary
    )
    root = real_root(ROOT)
    listing = ST.list_reviews(root)
    rv = E.compose(
        ctx,
        ticker,
        sessions=H.read_sessions(DECISION_DB),
        reviews=listing["items"],
        reader=CU.default_reader(MARKET_DB),
        cutoff=H.cutoff_of(end, ctx.end, CU.now_kst()),
        reviews_broken=len(listing["broken"]),
    )
    html = PL.render_live(rv, build_id=None, candidates=[], reviews=[])
    path = root / "pages" / f"{ctx.end}_{ticker}_{new_id(CU.now_kst())}.html"
    write_once(root, path, html.encode("utf-8"))
    print(f"한 장: {path}", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--port", type=int, default=DEFAULT_PORT)
    s.add_argument("--end", default=None)
    s.add_argument("--no-open", action="store_true")
    r = sub.add_parser("reopen")
    r.add_argument("--id", default=None)
    p = sub.add_parser("page")
    p.add_argument("--ticker", required=True)
    p.add_argument("--end", default=None)
    a = ap.parse_args(argv)
    if a.cmd == "serve":
        return cmd_serve_retired()
    if a.cmd == "reopen":
        return cmd_reopen(a.id)
    return cmd_page(a.ticker, a.end)


if __name__ == "__main__":
    raise SystemExit(main())
