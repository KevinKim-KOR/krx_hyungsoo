"""POC8-09 확인된 분배락 공시 — OCI 가 근거 이력에 담아 두 기기에 함께 보낸다(Q6 ~ Q8 판정 §3).

키움 응답에서 수정구분이 빈칸으로 온 분배락일을 형수님 직접 확인 없이 '분배락 확인 · 공시 근거'로 정하는 데 쓴다.
여기에는 공시의 적용일 · 기준가격을 눈으로 대조한 날만 적는다. 기기는 이 표가 아니라 받은 이력의 값을 읽는다.
"""

from __future__ import annotations

from typing import Any, Mapping

NOTICES: Mapping[str, Mapping[str, Any]] = {
    # 근거 기록: docs/ai_design/POC7/POC7_12_RANGE_TRADING_PILOT_PRICE_BASIS_DECISION_2026-12-05.md §1
    "2026-10-29": {
        "base": 95515,
        "title": "ETF 분배락 기준가격 안내 · KODEX 200 · 적용일 2026-10-29",
        "url": "https://stock.mk.co.kr/news/disclosure/template/1175788",
    },
}
