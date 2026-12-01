"""POC7-08 — 8770 에서 저장한 판단을 서버 없이 다시 여는 정적 파일로 내보낸다(PLAN V1 §3-4 · 판정 M13 · §3).

```text
원본     reviews/*.json — store 엄격 읽기(list_reviews · load) · 원본은 바꾸지 않음
내보냄   exports/<시각_id>/index.html(목록) + <판단ID>.html(판단마다) — 새 폴더만 · 덮어쓰기 없음(write_once)
링크     목록 ↔ 상세 = 상대 경로 · '지금 검토 화면' · '검토 화면으로' 링크 없음(page_saved 선택 인자)
내용     저장 때 고정한 화면 조각 · 판단 · 이유 · AI 답 글 그대로(다시 그리지 않음)
검사     쓰기 전 — 서버 주소 링크 · 외부 자원(실제 태그의 href · src · action · srcset · formaction 값이 / · http · //
         로 시작) 이 없어야 함 · 태그 속성만 본다(HTML 해석 · 이유 · AI 답 글 속 같은 글자는 글이라 걸리지 않음)
         · 있으면 그 판단은 쓰지 않고 '확인 필요' 목록에 이름만
--id     고른 판단만 · 그 원본이 손상(엄격 읽기 실패)이면 '읽지 못한 기록' 으로 목록에 이름 · 없으면 NOT_FOUND
```
"""

from __future__ import annotations

from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Optional

from app.entry_timing.protocol import new_id, write_once
from app.weekly_decision import page_saved as PS
from app.weekly_decision import store as ST

INDEX = "index.html"
LINK_ATTRS = ("href", "src", "action", "srcset", "formaction")
NEEDS_NET = ("/", "http:", "https:")  # '//' 도 '/' 로 시작


class _Links(HTMLParser):
    """실제 태그의 링크 · 자원 속성만 모은다(글 내용 · 주석 · 이스케이프된 글자는 속성이 아님)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.found: list[str] = []

    def handle_starttag(self, tag: str, attrs: list) -> None:
        for name, value in attrs:
            if name in LINK_ATTRS and value is not None:
                v = value.strip().lower()
                if v.startswith(NEEDS_NET):
                    self.found.append(f"{tag} {name}")


def page_name(rid: str) -> str:
    return f"{rid}.html"


def needs_server(html: str) -> bool:
    """서버 · 네트워크가 있어야 열리는 링크 · 자원이 실제 태그에 있는가."""
    p = _Links()
    p.feed(html)
    p.close()
    return bool(p.found)


def export(root: Path, now: datetime, only: Optional[str] = None) -> dict[str, Any]:
    """저장한 판단을 새 폴더에 내보낸다 — only = 그 판단 하나(없으면 전체).

    돌려줌: status(OK · CHECK = 읽지 못한 원본이나 서버가 필요한 판단이 있음 · NOT_FOUND) · count · broken ·
    blocked · dir · index(상대 경로 없이 실제 경로)."""
    root = Path(root)
    listing = ST.list_reviews(root)
    items = listing["items"]
    broken = list(listing["broken"])
    if only is not None:
        # 하나만 고른 내보내기 — 다른 원본의 손상은 싣지 않음 · 고른 원본이 손상이면 '읽지 못한 기록'
        name = ST.shown_name(f"{only}.json")
        items = [r for r in items if r["review_id"] == only]
        broken = [b for b in broken if b == name]
        if not items and not broken:
            return {
                "status": "NOT_FOUND",
                "count": 0,
                "broken": 0,
                "blocked": 0,
                "dir": None,
                "index": None,
            }
    pages: dict[str, str] = {}
    kept, blocked = [], []
    for r in items:
        rid = r["review_id"]
        try:
            html = PS.render_saved(ST.load(root, rid), list_href=INDEX)
        # 목록 뒤에 바뀌었거나 다시 열 수 없음 = 읽지 못한 기록
        except (KeyError, ValueError):
            broken.append(f"{rid}.json")
            continue
        if needs_server(html):
            blocked.append(rid)
            continue
        pages[page_name(rid)] = html
        kept.append(r)
    index = PS.render_list(
        {"items": kept, "broken": broken + [f"{b}(서버 필요)" for b in blocked]},
        item_href=page_name,
    )
    if needs_server(index):
        raise ValueError("목록 파일에 서버 주소 링크가 남음 — 내보내지 않음")
    out = root / "exports" / new_id(now)
    for name, html in pages.items():
        write_once(root, out / name, html.encode("utf-8"))
    write_once(root, out / INDEX, index.encode("utf-8"))
    return {
        "status": "OK" if not broken and not blocked else "CHECK",
        "count": len(pages),
        "broken": len(broken),
        "blocked": len(blocked),
        "dir": str(out),
        "index": str(out / INDEX),
    }
