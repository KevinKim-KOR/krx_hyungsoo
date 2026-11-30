"""전향 기록(판정 Q8) — 잠근 식으로 고른 두 묶음을 편입 시가 관측 전에 고정 · 고정 뒤 잰 시각으로 전향 / 회고 확정.

```text
후보 파일   forward/<신호일>.json — 기준 주 · 생성 시각 · 편입일 · 편입 시가 시각 · 잠금 · 식 · 설정 해시 · 자료 지문 ·
            날짜별 입력 지문 · 두 범위 후보(계산 뒤 자료판이 같을 때만 · 검증자 r1 F2)
확정 파일   forward/<신호일>.seal.json — 후보 파일이 이름을 얻은 뒤 잰 시각 < 편입 시가면 전향(F1) · 없으면 전향 아님
읽기       forward_view — 해시 · 기준 주 · 편입 시각 대조 · 구분을 시각으로 다시 판정(엄격 · 화면용)
쓰기       연구 폴더 파일 잠금 안에서 · 주마다 한 번 · 남은 후보 파일은 지금 계산과 같을 때만 확정
POC7-06    확정 전 공통 판정(gate · 같은 읽기 트랜잭션의 갱신 상태 줄) · 새 후보 파일 = v2(확정에 쓴 완료 갱신 refresh 칸)
           · 이전 형식 v1 은 v1 규칙으로 읽음 · 화면 상태 조회 status(가벼움 · 후보 계산 없음)
```
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

from app import pc_etf_compare_summary as PS
from app.candidate_compare import current as CU
from app.candidate_compare.flow import run_lock
from app.candidate_compare.protocol import BENCH
from app.candidate_scoring import current as CUR
from app.candidate_scoring import gate as GT
from app.candidate_scoring import flow as FL
from app.candidate_scoring import records as RS
from app.candidate_scoring.protocol import (
    COMBOS,
    N_PICK,
    RANGES,
    SCHEMA,
    CheckRequired,
    Config,
)
from app.ml_evidence import store

KST = CUR.KST
OPEN_AT = CUR.OPEN_AT
KINDS = ("prospective", "retrospective")
HEX = re.compile(r"[0-9a-f]{64}")
RULE = "후보 파일이 이름을 얻은 뒤 잰 시각 < 편입 시가 = 전향"
BODY_KEYS = {
    "schema",
    "signal",
    "created_at",
    "entry_date",
    "entry_open_at",
    "lock",
    "chosen",
    "recipe_sha256",
    "fingerprint",
    "ranges",
}
BODY_OPTIONAL = {
    "inputs",
    "kind",
    "refresh",
}  # kind = r1 앞 옛 형식(본문에 구분) · refresh = v2 만
SCHEMA_V2 = "poc7_05_forward_v2"  # POC7-06 판정 Q5 — 확정에 쓴 완료 갱신(refresh) 칸 · v1 = SCHEMA["forward"]
REFRESH_KEYS = {"id", "finished_at", "price_fail_count"}
RANGE_KEYS = {"status", "n_range", "n_comp", "base", "exp"}
SEAL_KEYS = {
    "schema",
    "signal",
    "record_sha256",
    "confirmed_at",
    "entry_open_at",
    "kind",
    "rule",
}


def _forward_paths(root: Path, signal: str) -> tuple[Path, Path]:
    d = Path(root) / "forward"
    return d / f"{signal}.json", d / f"{signal}.seal.json"


class Already(CheckRequired):
    """같은 주 확정 기록이 이미 있음(설계 §3 '중복 요청은 기존 확정 내용') — view = forward_view 칸."""

    def __init__(self, signal: str, view: Mapping[str, Any]) -> None:
        kind = "전향" if view.get("kind") == "prospective" else "회고"
        when = str(view.get("confirmed_at", ""))[:16].replace("T", " ")
        super().__init__(
            f"{signal} 주 전향 기록이 이미 있음 — 주마다 한 번 · {when} 확정 · {kind}"
        )
        self.signal = signal
        self.view = dict(view)


class StaleView(CheckRequired):
    """화면이 본 기준 주 · 완료 갱신 id 와 서버가 읽은 판이 다름(판정 §2) — 쓰지 않음."""


class DeadlinePassed(CheckRequired):
    """화면 확정 요청이 마감(편입 시가) 뒤(판정 Q4 · 서버 시각) — 쓰지 않음."""


def _open_of(signal: str, is_trading) -> tuple[str, datetime]:
    """편입일 · 편입 시가(= 전향 마감 · 다음 거래일 09:00 KST · POC7-05 계약)."""
    entry = CUR.next_trading(signal, is_trading)
    return entry, datetime.fromisoformat(entry).replace(hour=OPEN_AT, tzinfo=KST)


def _refresh_of(gate: Mapping[str, Any]) -> dict[str, Any]:
    r = gate["refresh"]
    return {
        "id": r["refresh_id"],
        "finished_at": r["finished_at"],
        "price_fail_count": r["fail"],
    }


def _body_of(
    cur: dict[str, Any],
    lid: str,
    lock: dict[str, Any],
    entry: str,
    open_at: datetime,
    refresh: dict[str, Any],
) -> dict[str, Any]:
    """후보 파일에서 '지금 계산과 같아야 하는' 칸(생성 시각 · 입력 지문 빼고) · v2 = 확정에 쓴 완료 갱신 포함."""
    return {
        "schema": SCHEMA_V2,
        "refresh": refresh,
        "signal": cur["signal"],
        "entry_date": entry,
        "entry_open_at": open_at.isoformat(),
        "lock": lid,
        "chosen": lock["chosen"],
        "recipe_sha256": store.sha256_bytes(FL.dumps(lock["recipe"])),
        "fingerprint": cur["fingerprint"],
        "ranges": {
            r: {
                k: cur["ranges"][r].get(k)
                for k in ("status", "n_range", "n_comp", "base", "exp")
            }
            for r in RANGES
        },
    }


def record(
    db: Path,
    cfg: Config,
    clock: Callable[[], datetime] = CUR._utcnow,
    is_trading=None,
    *,
    expect: Optional[Mapping[str, Any]] = None,
    before_deadline: bool = False,
    received: Optional[datetime] = None,
    hold=None,
) -> dict[str, Any]:
    """전향 기록 — 잠근 식으로 고른 두 묶음을 고정하고, 고정한 뒤 잰 시각으로 전향 / 회고를 확정 · 주마다 한 번.

    1) 후보 파일 forward/<신호일>.json(기준 주 · 생성 시각 · 자료 지문 · 날짜별 입력 지문 · 잠금 · 설정 해시 · 후보)
       — 한 저장판에서 계산(검증자 r1 F2 · r2 F7) · 쓸 글을 읽기와 같은 엄격 검사(parse_body)에 통과시킨 뒤에만 씀(r2 F8)
    2) 확정 파일 forward/<신호일>.seal.json — 후보 파일이 이름을 얻은 '뒤'에 잰 시각(그 시각 전에 후보가 있었다는
       상한)이 편입 시가(다음 거래일 09:00 KST) 전이면 전향 · 아니면 회고(F1) · 확정 파일이 없으면 전향으로 치지 않는다
       · 확정 파일도 읽기와 같은 검사(parse_seal)를 통과한 뒤에만 씀
    후보 파일만 있고 확정 파일이 없으면(중단 · 옛 형식) 엄격히 읽고, 지금 계산(같은 자료 지문 · 식 · 설정 해시 · 편입
    시각 · 후보 · 있는 잠금)과 같을 때만 확정한다(그때 시각으로). 쓰기는 연구 폴더 파일 잠금 안에서.

    POC7-06 순서(거부는 모두 쓰기 앞): 요청 받은 시각(received · 서버 = 처리 함수 첫 줄 · 명령어 = 이 함수 첫 줄 ·
    그 뒤 마감이 지나도 확정 시각 규칙대로 회고) → 화면이 본 기준 주 ≠ 최근 완료 주면 StaleView → 그 주 확정 기록이
    있으면 Already → 화면 요청이 마감 뒤면 DeadlinePassed(명령어는 회고 · Q4) → 공통 판정(같은 판의 갱신 상태 줄 ·
    서버는 판을 읽는 동안 돈 묶음 작업 hold · GateRefused) → 후보 계산 → 기준 주 대조 → 완료 갱신 id 가 다르면
    StaleView → 쓰기 · 확정(확정 시각 규칙 = POC7-05).
    """
    received = clock() if received is None else received
    if not os.path.lexists(
        Path(cfg.root) / "locks"
    ):  # 끊긴 링크도 '있음'(손상 판정은 잠금 읽기가 · D4)
        raise CheckRequired("잠금이 없음 — prepare 먼저")
    with run_lock(cfg.root) as root:
        lid, lock = FL.latest_lock(root)
        # hold = 서버의 묶음 작업(판 읽기 바로 앞 · 뒤에 잼 · 판정 Q7 · 검증 r3 F9)
        ctx = CUR.context(db, None, is_trading, hold=hold)
        week = GT.week_of_market(ctx.market, received, ctx.is_trading)
        target = week["expected"]
        if target:
            # 검증 r3 F10 — 화면이 본 기준 주가 지금 최근 완료 주와 다르면 그 주의 답(이미 있음 · 마감)을 주지 않음
            if expect is not None and expect.get("signal") != target:
                raise StaleView(
                    "화면이 본 기준 주와 지금 최근 완료 주가 다름 — 새 상태를 확인하고 다시"
                )
            first = forward_state(RS.DiskFS(root), target)
            if first["state"] == "ok":
                raise Already(target, _view(first))
            _, t_open = _open_of(target, ctx.is_trading)
            if before_deadline and received.astimezone(KST) >= t_open:
                raise DeadlinePassed(
                    f"{target} 주는 마감({t_open.strftime('%m/%d %H:%M')})이 지나 화면에서 전향 기록으로 확정할 수 없음"
                )
        gate = GT.judge(CUR.gate_rows(ctx), week, received)
        if not gate["ok"]:
            raise GT.GateRefused(gate)
        cur = CUR.this_week(ctx, lock["chosen"], "official")
        if cur["state"] != "ok":
            raise CheckRequired(f"이번 주 계산 불가: {cur.get('why')}")
        sig = cur["signal"]
        if sig != week["w0"]:
            raise CheckRequired(
                f"기준 주 계산이 서로 다름({sig} ↔ {week['w0']}) — 확정하지 않음"
            )
        refresh = _refresh_of(gate)
        if expect is not None and (
            expect.get("signal") != sig or expect.get("refresh_id") != refresh["id"]
        ):
            raise StaleView(
                "화면이 본 기준 주 · 시장 자료 갱신과 지금 자료가 다름 — 새 상태를 확인하고 다시"
            )
        body_p, seal_p = _forward_paths(root, sig)
        fs = forward_state(RS.DiskFS(root), sig)  # 화면과 같은 판정(반박 검토 N4)
        if fs["state"] == "ok":
            raise Already(sig, _view(fs))
        if fs["state"] == "broken":
            raise CheckRequired(
                f"{sig} 주 전향 기록 손상 — {fs['why']} · 확정하지 않음"
            )
        entry, open_at = _open_of(sig, ctx.is_trading)
        want = _body_of(cur, lid, lock, entry, open_at, refresh)
        if fs["state"] == "unsealed":
            body = fs["body"]
            # 잠금 id 는 있는 잠금이면 됨(OK 실행 뒤 정정 잠금은 코드만 바뀌고 식 · 설정은 같다 · 설정 해시로 대조)
            # 이전 형식(v1) 후보 파일은 형식 · 갱신 칸 없이 대조(v1 규칙) · v2 는 갱신 칸까지 같아야 함
            skip = {"lock"} | (
                {"schema", "refresh"} if body["schema"] != SCHEMA_V2 else set()
            )
            keys = [k for k in want if k not in skip]
            try:  # 후보가 가리키는 잠금도 엄격히(카드와 같은 조건 · 검토 D4)
                known = body["lock"] in FL.lock_ids(root)
                if known:
                    RS.read_lock(RS.DiskFS(root), body["lock"])
            except CheckRequired as e:
                raise CheckRequired(
                    f"{sig} 후보 파일이 가리키는 잠금을 엄격히 읽지 못함({e}) — 확정하지 않음"
                ) from e
            if (
                FL.norm({k: body[k] for k in keys})
                != FL.norm({k: want[k] for k in keys})
                or not known
                or body["lock"] > lid  # 지금 잠금이거나 그 앞(카드와 같은 조건)
                or body.get("inputs", cur["inputs"]) != cur["inputs"]
            ):
                raise CheckRequired(
                    f"{sig} 후보 파일이 지금 계산(자료 지문 · 식 · 설정 · 후보)과 다름 — 확정하지 않음"
                )
        else:
            body = {
                **want,
                "created_at": clock().astimezone(KST).isoformat(),
                "inputs": cur["inputs"],
            }
            try:
                parse_body(FL.dumps(body), sig)
            except (ValueError, KeyError, TypeError, OverflowError) as e:
                raise CheckRequired(
                    f"{sig} 후보 파일 형식이 맞지 않음({e}) — 쓰지 않음"
                ) from e
            FL._write(root, body_p, body)
        try:  # 판과 같은 분류(링크 따라가지 않음)
            raw = RS.DiskFS(root).read(f"forward/{sig}.json")
        except OSError as e:
            raise CheckRequired(
                f"{sig} 후보 파일을 다시 읽을 수 없음 — 확정하지 않음"
            ) from e
        now = clock()  # 후보 파일이 이름을 얻은 뒤 — 고정 시각의 상한
        seal = {
            "schema": SCHEMA["forward_seal"],
            "signal": sig,
            "record_sha256": store.sha256_bytes(raw),
            "confirmed_at": now.astimezone(KST).isoformat(),
            "entry_open_at": open_at.isoformat(),
            "kind": "prospective" if now.astimezone(KST) < open_at else "retrospective",
            "rule": RULE,
        }
        try:
            parse_seal(FL.dumps(seal), raw, parse_body(raw, sig))
        except (ValueError, KeyError, TypeError) as e:
            raise CheckRequired(
                f"{sig} 확정 파일 형식이 맞지 않음({e}) — 쓰지 않음"
            ) from e
        FL._write(root, seal_p, seal)
        body = RS.loads(raw)
    return {**{k: v for k, v in body.items() if k != "kind"}, "seal": seal}


def _kst(ts: Any) -> datetime:
    if not isinstance(ts, str):
        raise TypeError("시각이 글자가 아님")
    t = datetime.fromisoformat(ts)
    if t.tzinfo is None:
        raise ValueError("시각에 시간대가 없음")
    return t.astimezone(KST)


def _date(v: Any) -> str:
    if not isinstance(v, str) or len(v) != 10 or date.fromisoformat(v).isoformat() != v:
        raise ValueError(f"날짜 형식이 아님: {v!r}")
    return v


def _hex(v: Any) -> str:
    if not isinstance(v, str) or not HEX.fullmatch(v):
        raise ValueError("해시 형식이 아님")
    return v


def _int(v: Any) -> int:
    if not isinstance(v, int) or isinstance(v, bool) or v < 0:
        raise ValueError(f"개수 형식이 아님: {v!r}")
    return v


def _utf8(v: Any) -> None:
    """모든 글자가 UTF-8 로 쓸 수 있는가(짝 없는 서로게이트 등 = 손상 · 응답으로 보낼 수 없음 · 반박 검토 r2)."""
    json.dumps(v, ensure_ascii=False).encode("utf-8")  # UnicodeEncodeError ⊂ ValueError


def _refresh(v: Any) -> None:
    if not isinstance(v, dict) or set(v) != REFRESH_KEYS:
        raise ValueError("갱신 근거 칸 목록이 맞지 않음")
    if (
        not isinstance(v["id"], str)
        or not v["id"]
        or GT._parse(v["finished_at"]) is None
    ):
        raise ValueError("갱신 근거의 식별값 · 끝 시각이 맞지 않음")
    _int(v["price_fail_count"])


def parse_body(raw: bytes, signal: str) -> dict[str, Any]:
    """후보 파일 엄격 읽기 — 쓰기 직전 · 확정 · 화면 조회가 모두 이 함수(쓰기 ↔ 읽기 같은 기준 · 검증자 r2 F8).

    칸 목록 고정(입력 지문 · 옛 형식 구분 칸만 선택) · 날짜 · 시각(시간대) · 해시 · 식 · 범위마다 상태
    OK(3 · 3 · 중복 없음) 또는 FEW(빈 목록 · 비교 가능 < 3)."""
    body = RS.loads(raw)
    if not isinstance(body, dict):
        raise ValueError("후보 파일이 객체가 아님")
    _utf8(body)
    keys = set(body)
    if not BODY_KEYS <= keys or keys - BODY_KEYS - BODY_OPTIONAL:
        raise ValueError(f"칸 목록이 맞지 않음: {sorted(keys ^ BODY_KEYS)}")
    if (
        body["schema"] not in (SCHEMA["forward"], SCHEMA_V2)
        or _date(body["signal"]) != signal
    ):
        raise ValueError("형식 · 기준 주가 맞지 않음")
    if body["schema"] == SCHEMA_V2:
        if "refresh" not in body or "kind" in body:
            raise ValueError("새 형식인데 갱신 근거가 없거나 옛 형식 칸이 있음")
        _refresh(body["refresh"])
    elif "refresh" in body:
        raise ValueError("이전 형식인데 갱신 근거 칸이 있음")
    _kst(body["created_at"])
    opn = _kst(body["entry_open_at"])
    if opn.date().isoformat() != _date(body["entry_date"]) or (
        opn.hour,
        opn.minute,
    ) != (OPEN_AT, 0):
        raise ValueError("편입일 · 편입 시가 시각이 맞지 않음")
    if not isinstance(body["lock"], str) or body["chosen"] not in COMBOS:
        raise ValueError("잠금 · 식이 맞지 않음")
    _hex(body["recipe_sha256"])
    _hex(body["fingerprint"])
    if "inputs" in body:
        if not isinstance(body["inputs"], dict) or not body["inputs"]:
            raise ValueError("입력 지문이 맞지 않음")
        for d, h in body["inputs"].items():
            _date(d)
            _hex(h)
    if "kind" in body and body["kind"] not in KINDS:
        raise ValueError("옛 형식 구분이 맞지 않음")
    if not isinstance(body["ranges"], dict) or set(body["ranges"]) != set(RANGES):
        raise ValueError("범위 목록이 맞지 않음")
    for r in RANGES:
        rg = body["ranges"][r]
        if not isinstance(rg, dict) or set(rg) != RANGE_KEYS:
            raise ValueError(f"{r} 칸 목록이 맞지 않음")
        n_range, n_comp = _int(rg["n_range"]), _int(rg["n_comp"])
        lists = [rg["base"], rg["exp"]]
        if n_comp > n_range or not all(
            isinstance(x, list) and all(isinstance(c, str) for c in x) for x in lists
        ):
            raise ValueError(f"{r} 수 · 후보 형식이 맞지 않음")
        if rg["status"] == "OK":
            if n_comp < N_PICK or any(
                len(x) != N_PICK or len(set(x)) != N_PICK for x in lists
            ):
                raise ValueError(f"{r} 선정 OK 인데 3개가 아님")
        elif rg["status"] == "FEW":
            if n_comp >= N_PICK or any(x for x in lists):
                raise ValueError(f"{r} 선정 부족인데 후보가 있음")
        else:
            raise ValueError(f"{r} 상태가 맞지 않음")
    return body


def parse_seal(raw: bytes, body_raw: bytes, body: dict[str, Any]) -> dict[str, Any]:
    """확정 파일 엄격 읽기 — 본문 해시 · 기준 주 · 편입 시각이 본문과 같고, 구분 = 확정 시각 < 편입 시각으로 다시 판정."""
    seal = RS.loads(raw)
    if not isinstance(seal, dict) or set(seal) != SEAL_KEYS:
        raise ValueError("확정 파일 칸 목록이 맞지 않음")
    _utf8(seal)
    conf, opn = _kst(seal["confirmed_at"]), _kst(body["entry_open_at"])
    kind = "prospective" if conf < opn else "retrospective"
    if conf < _kst(body["created_at"]):  # 확정은 후보 파일을 만든 뒤(반박 검토 N6)
        raise ValueError("확정 시각이 후보 파일 생성 시각보다 앞섬")
    if (
        seal["schema"] != SCHEMA["forward_seal"]
        or seal["record_sha256"] != store.sha256_bytes(body_raw)
        or seal["signal"] != body["signal"]
        or seal["entry_open_at"] != body["entry_open_at"]
        or seal["kind"] != kind
        or seal["rule"] != RULE
    ):
        raise ValueError("확정 파일이 본문 · 시각과 맞지 않음")
    return {**seal, "confirmed": conf, "open": opn}


def forward_state(fs, signal: str) -> dict[str, Any]:
    """그 주 전향 기록 상태 — 기록 명령(디스크) · 화면(한 판)이 같은 판정 함수(반박 검토 N4 · r4 F16).

    fs = records.DiskFS(쓰기 잠금 안) 또는 records.Snap(카드가 읽은 한 판) ·
    none(두 파일 다 없음) · unsealed(후보 파일만 · 엄격 읽기 통과) · ok(두 파일 엄격 읽기 통과) ·
    broken(확정 파일만 있음 · 파일 자리가 파일 아님 · 엄격 읽기 실패 — why)."""
    if fs.kind("forward") not in (None, "dir"):
        return {"state": "broken", "why": "전향 기록 폴더 자리가 실제 폴더가 아님"}
    body_rel, seal_rel = f"forward/{signal}.json", f"forward/{signal}.seal.json"
    bk, sk = fs.kind(body_rel), fs.kind(seal_rel)
    if bk is None and sk is None:
        return {"state": "none"}
    if bk != "file":
        return {
            "state": "broken",
            "why": "후보 파일이 없거나 파일이 아님(확정 파일만 남음)",
        }
    if sk is not None and sk != "file":
        return {"state": "broken", "why": "확정 파일 자리가 파일이 아님"}
    try:
        raw = fs.read(body_rel)
        body = parse_body(raw, signal)
        if sk is None:
            return {
                "state": "unsealed",
                "created_at": body["created_at"],
                "schema": body["schema"],
                "refresh": body.get("refresh"),
                "raw": raw,
                "body": body,
            }
        seal = parse_seal(fs.read(seal_rel), raw, body)
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        OverflowError,
    ) as e:
        return {
            "state": "broken",
            "why": f"엄격 읽기 실패({type(e).__name__}: {e})"[:200],
        }
    return {
        "state": "ok",
        "schema": body["schema"],
        "refresh": body.get("refresh"),  # v1 = None(미기록)
        "kind": seal["kind"],
        "confirmed_at": seal["confirmed"].isoformat(),
        "entry_open_at": seal["open"].isoformat(),
        "lock": body["lock"],
        "chosen": body["chosen"],
        "recipe_sha256": body["recipe_sha256"],
        "ranges": {
            r: {k: body["ranges"][r][k] for k in ("base", "exp")} for r in RANGES
        },
    }


def _view(got: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in got.items() if k not in ("raw", "body")}


def forward_view(cfg: Config, signal: str, fs=None) -> dict[str, Any]:
    """화면용 전향 기록 조회(읽기만 · 판정 Q8) — forward_state 에서 화면에 쓰는 칸만 · fs = 카드가 읽은 한 판."""
    return _view(forward_state(RS.DiskFS(Path(cfg.root)) if fs is None else fs, signal))


def status(
    db: Path, cfg: Config, now: datetime, is_trading=None, hold=None
) -> dict[str, Any]:
    """PC 화면 상태 조회(POC7-06 · 읽기만 · 후보 계산 없음) — 같은 판정(GT.judge)을 한 읽기 트랜잭션의 상태 줄 ·
    가격 끝일 · KODEX 200 행으로 · 이 주 = 지금 시각의 최근 완료 주 · 마감 · 기록 상태(forward_state) · 후보 이름."""
    trading = is_trading or CU.default_is_trading
    end, kodex, price_error = None, [], None
    # 서버의 묶음 작업 — 판 읽기 바로 앞 · 뒤(트랜잭션 밖 · 판정 Q7 · 검증 r3 F9)
    b0 = GT.bundle_mark(hold)
    with closing(sqlite3.connect(f"file:{db}?mode=ro", uri=True)) as con:
        con.execute("BEGIN")
        try:
            rows = GT.read_rows(con, Path(db))
            # 반박 검토 r2 — 가격 읽기 실패(풀 수 없는 글자 등)도 상태 줄 읽기 실패와 같은 판정(UNKNOWN)
            try:
                end = con.execute(
                    "SELECT MAX(p.date) FROM etf_daily_price p"
                    " JOIN etf_master m ON m.ticker = p.ticker"
                ).fetchone()[0]
                kodex = (
                    [
                        PS.PriceRow(d, c, s, fa, ch)
                        for d, c, s, fa, ch in con.execute(
                            "SELECT date, close, source, fetched_at, change FROM etf_daily_price "
                            "WHERE ticker = ? AND date <= ? ORDER BY date",
                            (BENCH, end),
                        )
                    ]
                    if end
                    else []
                )
            except sqlite3.Error as e:
                price_error = "가격 자료를 읽지 못함"
                err = f"가격 자료 · {type(e).__name__}: {e}"[:200]
                rows = {**rows, "error": rows.get("error") or err}
        finally:
            con.execute("ROLLBACK")
    rows = {**rows, "bundle": GT.bundle_during(b0, GT.bundle_mark(hold))}
    if price_error is None:
        try:
            week = GT.week_of_market({"end": end, "kodex_full": kodex}, now, trading)
        # 검증 r2 F7 · 반박 검토 r2 — 손상 가격 자료로 계산하지 못함 = 주 확인 불가(거부)
        except Exception as e:  # noqa: BLE001
            price_error = f"가격 자료로 기준 주를 계산하지 못함({type(e).__name__})"
    if price_error is not None:
        week = GT.unknown_week(now, trading, price_error)
    week = {k: GT._safe(v) for k, v in week.items()}
    gate = GT.judge(rows, week, now)
    target, deadline, rec, names = week["expected"], None, None, {}
    if target:
        entry, open_at = _open_of(target, trading)
        deadline = {
            "signal": target,
            "entry_date": entry,
            "open_at": open_at.isoformat(),
            "passed": now.astimezone(KST) >= open_at,
        }
        rec = forward_view(cfg, target)
        if rec.get("state") == "unsealed" and rec.get("schema") == SCHEMA_V2:
            # 리뷰 F10 — 후보 파일만 남았는데 그 뒤 새 완료 갱신이 있으면 같은 판이 아니라 확정되지 않는다
            now_id = (gate.get("refresh") or {}).get("refresh_id")
            rec["matches_now"] = (rec.get("refresh") or {}).get("id") == now_id
        codes = sorted(
            {
                c
                for r in (rec.get("ranges") or {}).values()
                for x in r.values()
                for c in x
            }
        )
        if codes:
            try:  # 반박 검토 r2 — 이름 읽기 실패(풀 수 없는 글자 등) = 이름 없이 코드만
                with closing(sqlite3.connect(f"file:{db}?mode=ro", uri=True)) as con:
                    q = ",".join("?" for _ in codes)
                    names = {
                        t: n
                        for t, n in con.execute(
                            f"SELECT ticker, name FROM etf_master WHERE ticker IN ({q})",
                            codes,
                        )
                        if isinstance(t, str)
                        and isinstance(n, str)  # 손상 이름은 싣지 않음(코드만 보임)
                    }
            except sqlite3.Error:
                names = {}
    return {
        "status_error": None,
        "now": now.astimezone(KST).isoformat(),
        "week": week,
        "gate": gate,
        "deadline": deadline,
        "record": rec,
        "names": names,
    }
