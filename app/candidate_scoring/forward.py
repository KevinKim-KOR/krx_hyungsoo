"""전향 기록(판정 Q8) — 잠근 식으로 고른 두 묶음을 편입 시가 관측 전에 고정 · 고정 뒤 잰 시각으로 전향 / 회고 확정.

```text
후보 파일   forward/<신호일>.json — 기준 주 · 생성 시각 · 편입일 · 편입 시가 시각 · 잠금 · 식 · 설정 해시 · 자료 지문 ·
            날짜별 입력 지문 · 두 범위 후보(계산 뒤 자료판이 같을 때만 · 검증자 r1 F2)
확정 파일   forward/<신호일>.seal.json — 후보 파일이 이름을 얻은 뒤 잰 시각 < 편입 시가면 전향(F1) · 없으면 전향 아님
읽기       forward_view — 해시 · 기준 주 · 편입 시각 대조 · 구분을 시각으로 다시 판정(엄격 · 화면용)
쓰기       연구 폴더 파일 잠금 안에서 · 주마다 한 번 · 남은 후보 파일은 지금 계산과 같을 때만 확정
```
"""

from __future__ import annotations

import os
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable

from app.candidate_compare.flow import run_lock
from app.candidate_scoring import current as CUR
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
BODY_OPTIONAL = {"inputs", "kind"}  # kind = r1 앞 옛 형식(본문에 구분)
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


def _body_of(
    cur: dict[str, Any], lid: str, lock: dict[str, Any], entry: str, open_at: datetime
) -> dict[str, Any]:
    """후보 파일에서 '지금 계산과 같아야 하는' 칸(생성 시각 · 입력 지문 빼고)."""
    return {
        "schema": SCHEMA["forward"],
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
) -> dict[str, Any]:
    """전향 기록 — 잠근 식으로 고른 두 묶음을 고정하고, 고정한 뒤 잰 시각으로 전향 / 회고를 확정 · 주마다 한 번.

    1) 후보 파일 forward/<신호일>.json(기준 주 · 생성 시각 · 자료 지문 · 날짜별 입력 지문 · 잠금 · 설정 해시 · 후보)
       — 한 저장판에서 계산(검증자 r1 F2 · r2 F7) · 쓸 글을 읽기와 같은 엄격 검사(parse_body)에 통과시킨 뒤에만 씀(r2 F8)
    2) 확정 파일 forward/<신호일>.seal.json — 후보 파일이 이름을 얻은 '뒤'에 잰 시각(그 시각 전에 후보가 있었다는
       상한)이 편입 시가(다음 거래일 09:00 KST) 전이면 전향 · 아니면 회고(F1) · 확정 파일이 없으면 전향으로 치지 않는다
       · 확정 파일도 읽기와 같은 검사(parse_seal)를 통과한 뒤에만 씀
    후보 파일만 있고 확정 파일이 없으면(중단 · 옛 형식) 엄격히 읽고, 지금 계산(같은 자료 지문 · 식 · 설정 해시 · 편입
    시각 · 후보 · 있는 잠금)과 같을 때만 확정한다(그때 시각으로). 쓰기는 연구 폴더 파일 잠금 안에서."""
    if not os.path.lexists(
        Path(cfg.root) / "locks"
    ):  # 끊긴 링크도 '있음'(손상 판정은 잠금 읽기가 · D4)
        raise CheckRequired("잠금이 없음 — prepare 먼저")
    with run_lock(cfg.root) as root:
        lid, lock = FL.latest_lock(root)
        ctx = CUR.context(db, None, is_trading)
        cur = CUR.this_week(ctx, lock["chosen"], "official")
        if cur["state"] != "ok":
            raise CheckRequired(f"이번 주 계산 불가: {cur.get('why')}")
        sig = cur["signal"]
        body_p, seal_p = _forward_paths(root, sig)
        fs = forward_state(RS.DiskFS(root), sig)  # 화면과 같은 판정(반박 검토 N4)
        if fs["state"] == "ok":
            raise CheckRequired(f"{sig} 주 전향 기록이 이미 있음 — 주마다 한 번")
        if fs["state"] == "broken":
            raise CheckRequired(
                f"{sig} 주 전향 기록 손상 — {fs['why']} · 확정하지 않음"
            )
        entry = CUR.next_trading(sig, ctx.is_trading)
        open_at = datetime.fromisoformat(entry).replace(hour=OPEN_AT, tzinfo=KST)
        want = _body_of(cur, lid, lock, entry, open_at)
        if fs["state"] == "unsealed":
            body = fs["body"]
            # 잠금 id 는 있는 잠금이면 됨(OK 실행 뒤 정정 잠금은 코드만 바뀌고 식 · 설정은 같다 · 설정 해시로 대조)
            keys = [k for k in want if k != "lock"]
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
            except (ValueError, KeyError, TypeError) as e:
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


def parse_body(raw: bytes, signal: str) -> dict[str, Any]:
    """후보 파일 엄격 읽기 — 쓰기 직전 · 확정 · 화면 조회가 모두 이 함수(쓰기 ↔ 읽기 같은 기준 · 검증자 r2 F8).

    칸 목록 고정(입력 지문 · 옛 형식 구분 칸만 선택) · 날짜 · 시각(시간대) · 해시 · 식 · 범위마다 상태
    OK(3 · 3 · 중복 없음) 또는 FEW(빈 목록 · 비교 가능 < 3)."""
    body = RS.loads(raw)
    if not isinstance(body, dict):
        raise ValueError("후보 파일이 객체가 아님")
    keys = set(body)
    if not BODY_KEYS <= keys or keys - BODY_KEYS - BODY_OPTIONAL:
        raise ValueError(f"칸 목록이 맞지 않음: {sorted(keys ^ BODY_KEYS)}")
    if body["schema"] != SCHEMA["forward"] or _date(body["signal"]) != signal:
        raise ValueError("형식 · 기준 주가 맞지 않음")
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
                "raw": raw,
                "body": body,
            }
        seal = parse_seal(fs.read(seal_rel), raw, body)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        return {
            "state": "broken",
            "why": f"엄격 읽기 실패({type(e).__name__}: {e})"[:200],
        }
    return {
        "state": "ok",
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


def forward_view(cfg: Config, signal: str, fs=None) -> dict[str, Any]:
    """화면용 전향 기록 조회(읽기만 · 판정 Q8) — forward_state 에서 화면에 쓰는 칸만 · fs = 카드가 읽은 한 판."""
    got = forward_state(RS.DiskFS(Path(cfg.root)) if fs is None else fs, signal)
    return {k: v for k, v in got.items() if k not in ("raw", "body")}
