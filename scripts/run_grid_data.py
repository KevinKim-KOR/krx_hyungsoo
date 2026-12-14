"""POC8-03 사팔 백테스트용 과거 시세 확보 — 연구 CLI(PLAN V1 · PLAN 판정 · 분배락 범위 보완 판정).

```text
plan     봉인 KRX 확인 · POC8-01 주 목록 · 최근 대조 사본 해시 확인 → 조회 계획 plan.json(한 번만 · 외부 호출 없음)
fetch    (사용자 승인 뒤) 키움 토큰 · ka11081 · ka11080 · 069500 원주가 읽기만 · 실행 시각 검사 · 기록 폴더 잠금 ·
         한 세션(다시 하려면 --again 사유) · fetch_<id>/kiwoom_raw.jsonl · fetch.json(상한 사용량 · 중단 사유)
public   (조건부 · 승인 뒤) 삼성자산운용 분배금 목록 · KIND 공시 한 건 → fetch_<id>/public/
report   원자료 · 봉인 · 계획 → report_<id>/(일봉 대조 · 분배락 · 분봉 상태 · 단계 · 첫 장 · report.md · run.json)
verify   report_<id> 를 독립 다시 셈(verify.py · 표준 라이브러리만)과 대조 → verify_<id>.json(어느 결과든 1개)
```
승인 경계는 `audit` 한 곳이 고정된 기록만으로 다시 증명한다 — 다음 조회 · 공개 자료 받기 · 보고 · 검산이 모두
같은 함수 · 같은 판정을 쓰고, 어긋나면 그 명령은 아무것도 보내거나 쓰지 않는다(검산은 확인 필요 기록 1개).
키움 요청 줄은 기록 응답을 승인 조회 프로그램(`F.run_fetch`)에 다시 넣어 그 프로그램이 쓸 줄과 한 줄씩 대조한다
(묶음 · 쪽 상한 · 순서 · 재시도 · 중단 · 수정주가 조건). 시각 · 간격(세션 사이 포함) · 경과 · 폴더 합계는 따로 잰다.
연구 폴더에 쓰는 모든 파일은 쓰기 직전 `F.room`(폴더 합계 상한)을 거친다.
마지막 줄 = `RESULT {json}` · 종료 코드 0 = 됨 · 2 = 확인 필요. 키 · 토큰 · IP 값은 기록 · 출력하지 않는다.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

import requests

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from app.config import optional_env  # noqa: E402
from app.grid_data import build as B  # noqa: E402
from app.grid_data import fetch as F  # noqa: E402
from app.grid_data import verify as V  # noqa: E402
from app.krx_sealed_reader import DEFAULT_SEALED_DB, verify_sealed_source  # noqa: E402
from app.market_history import normalize as N  # noqa: E402
from app.ml_evidence import store  # noqa: E402

SEALED_FILE_SHA = "fe3022e98d861beb70ead529c7efc678f5197eb20a754af48541f221656dacf2"
SEALED_CONTENT_SHA = "c1a877762b9b1f296365801030641c86bc4508f4c2643f1a6793e39119f9bb4c"
LOCK = ".run.lock"
RESOLVED = {"EX_DATE": "공시 적용일 확인", "NO_EVENT": "공시 확인 · 사건 없음"}
KST = timezone(timedelta(hours=9))
HOSTS = {"samsung": ("www.samsungfund.com", "m.samsungfund.com")}
HOSTS["kind"] = ("kind.krx.co.kr",)


def _dump(obj: Any) -> bytes:
    text = json.dumps(obj, ensure_ascii=False, indent=1, allow_nan=False)
    return (text + "\n").encode("utf-8")


def _write_new(path: Path, data: bytes) -> str:
    with open(path, "xb") as fh:
        fh.write(data)
    return F.sha_bytes(data)


# ── 기록 승인 확인 — 조회 코드의 막기와 따로 쓰고, 상한 · 한도는 승인 계획(고정 해시)에서 읽는다 ──


def _need(ok: Any, why: str) -> None:
    if not ok:
        raise F.CheckRequired(why)


def _at(s: Any) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)


def _open(t: datetime) -> bool:
    """판정 §3 시간대 — 09:30 ~ 10:30 KST 아님 · 평일은 08:00 전이나 15:45 뒤."""
    k = t.astimezone(KST)
    hm = k.hour * 60 + k.minute
    return not (570 <= hm < 630 or k.weekday() < 5 and 480 <= hm < 945)


def _times(who: str, rows: list, gap: float, span=None) -> None:
    """보낸 · 받은 시각이 시간대 안 · 순서대로 · 보낸 시각 사이 gap 초 이상 · (있으면) 세션 시작 ~ 끝 안."""
    last = None
    for x in rows:
        a, b = _at(x["requested_at"]), _at(x["received_at"])
        at = f"{who}: {x.get('seq', '토큰')}번"
        _need(_open(a) and _open(b) and a <= b, f"{at} 시간대 밖 · 순서 이상 요청")
        _need(span is None or span[0] <= a and b <= span[1], f"{at} 세션 시작 ~ 끝 밖")
        ok = last is None or (a - last).total_seconds() >= gap
        _need(ok, f"{at} 요청 간격 {gap}초 미만")
        last = a


class _Replay(F.Wire):
    """기록 줄을 승인 조회 프로그램(`F.run_fetch`)에 다시 넣는 전송 — 그 프로그램이 쓸 줄 = 기록 줄이어야 한다.

    상한(앞 세션 사용량 포함)은 그 프로그램 순서대로 먼저 본다. 보낸 · 받은 시각과 응답은 기록에서 가져오고
    기록이 끝나면 세션이 끝난 것으로 본다(덜 보낸 쪽은 승인 위반이 아님). 프로그램에 주는 값 = 기록 값뿐 —
    발급 꼴 칸이 없는 옛 토큰 줄(r0 ~ r3 코드)만 그 세션 `fetch.json` 토큰 단계 중단 여부(old_stop)를 따른다."""

    def __init__(self, name: str, lines: list, prior: dict, old_stop: bool):
        super().__init__(Path(name), root=Path(name), prior=prior, clock=self._now)
        self.name, self.rec, self.i, self.cur = name, lines, 0, {}
        self.old_stop = old_stop

    def _now(self) -> datetime:
        return _at(self.cur.get("received_at"))

    def _guard(self, bucket: str) -> str:
        if self.counts[bucket] + self.prior.get(bucket, 0) >= F.CAPS[bucket]:
            why = f"{bucket} 상한 {F.CAPS[bucket]}회(앞 세션 포함)"  # 조회 쪽과 같은 글
            raise F.Stop("kiwoom" if bucket == "token" else "bucket", why)
        if self.i == len(self.rec):
            raise F.Stop("session", "기록 끝")
        self.cur, self.i = self.rec[self.i], self.i + 1
        self.counts[bucket] += 1
        return self.cur.get("requested_at")

    def _send(self, url, payload, headers, timeout):
        x = self.cur
        if "error" in x:  # 기록된 통신 오류 종류를 그대로 다시 낸다
            cls = getattr(requests.exceptions, str(x["error"]), None)
            ok = isinstance(cls, type) and issubclass(cls, requests.RequestException)
            _need(ok, f"{self.name} {self.i}번째 줄: 기록된 오류 종류를 다시 못 만듦")
            raise cls("기록 다시 넣기")
        if x.get("kind") != "token":
            heads = {"cont-yn": x.get("cont_yn"), "next-key": x.get("next_key")}
            heads = {k: v for k, v in heads.items() if v is not None}
            return N.ReplayResponse(x.get("http_status"), x.get("body", ""), heads)
        body = {"return_code": x.get("return_code")}  # 토큰 줄 = 상태 · 코드 · 발급 꼴
        if isinstance(x.get("msg_code"), int):
            body["return_msg"] = f"[{x['msg_code']:04d}:기록]"
        # 만료 값은 프로그램이 꼴 확인 뒤 다시 읽지 않는다(세션 토큰 · 만료 시계 안 봄)
        if x.get("issued", not self.old_stop):
            body.update(token="기록", expires_dt="20991231000000")
        return N.ReplayResponse(x.get("http_status"), json.dumps(body))

    def _write(self, line: dict) -> None:
        x, cut = self.cur, ()
        if x.get("kind") == "token" and "issued" not in x:  # 옛 토큰 줄 = 그 칸 없음
            cut = ("issued",)
        # 폴더 상한 표시 줄 = 본문 · 응답 코드 없이 같은 줄 → 세션 중단
        if "dropped" in x:
            cut += F._DROP + ("body_sha256", "dropped")
        mine = {k: v for k, v in line.items() if k not in cut}
        diff = V.diff("", mine, {k: v for k, v in x.items() if k not in cut})
        keys = sorted({d.split(":")[0].lstrip("/").split("/")[0] for d in diff})
        at = f"{self.name} {self.i}번째 줄"
        _need(not diff, f"{at}: 승인 프로그램이 쓸 줄과 다름({', '.join(keys)})")
        if "dropped" in x:
            raise F.Stop("session", "폴더 상한 표시 줄")


# 다시 넣기만 아는 멈춤(기록이 끝남 · 폴더 상한 표시 줄) — 실제로는 세션 중단(보내기 전 경과 · 폴더 · 시각)
_UNSENT = ("기록 끝", "폴더 상한 표시 줄")


def _same_run(meta: dict, out: dict) -> bool:
    """fetch.json 의 단계 · 중단(보고 첫 장 '중단' 칸의 출처) = 승인 프로그램에 다시 넣은 결과.

    다시 넣기만 아는 멈춤은 자리(at) · 종류(scope)를 대조하고 사유 글만 기록 쪽 글로 바꿔 본다."""
    real, mine, swap = meta.get("stops"), [], {}
    for i, m in enumerate(out["stops"]):
        r = real[i] if isinstance(real, list) and i < len(real) else {}
        if m["reason"] in _UNSENT:
            why = r.get("reason") if isinstance(r, dict) else None
            swap[f"중단({m['reason']})"] = f"중단({why})"
            m = {**m, "reason": why}
        mine.append(m)
    steps = [
        {**s, "outcome": swap.get(s["outcome"], s["outcome"])} for s in out["steps"]
    ]
    return V.same(real, mine) and V.same(meta.get("steps"), steps)


def _session(root: Path, plan: dict, name: str, before: list, prior: dict) -> dict:
    """조회 세션 하나 — fetch.json 과 그 해시로 묶인 원자료만으로 승인 경계를 다시 확인."""
    meta_bytes = (root / name / "fetch.json").read_bytes()
    raw = (root / name / "kiwoom_raw.jsonl").read_bytes()
    meta, lines = V.strict(meta_bytes), [V.strict(x) for x in raw.splitlines() if x]
    _need(f"fetch_{meta.get('id')}" == name, f"{name}: 조회 기록 번호")
    ok = meta.get("plan_sha256") == F.APPROVED_PLAN_SHA
    _need(ok, f"{name}: 조회 기록의 계획 해시가 승인 계획과 다름")
    ok = V.sha(raw) == meta.get("raw_sha256") and meta.get("bytes") == len(raw)
    _need(ok, f"{name}: 원자료 해시 · 크기가 조회 기록과 다름")
    _need(meta.get("previous") == before, f"{name}: 앞 세션 목록이 기록 폴더와 다름")
    ok = str(meta.get("approved") or "").strip()
    ok = ok and (str(meta.get("again") or "").strip() or not before)
    _need(ok, f"{name}: 승인 문장 · 다시 사유")
    stops = meta.get("stops") if isinstance(meta.get("stops"), list) else []
    old_stop = any(isinstance(s, dict) and s.get("at") == "token" for s in stops)
    wire = _Replay(name, lines, prior, old_stop)
    try:
        out = F.run_fetch(plan, F.ChartClient("기록", "기록", http_post=wire), wire)
    except F.CheckRequired:
        raise
    except Exception as e:  # noqa: BLE001 — 손상 기록 = 다시 넣기 실패 = 확인 필요
        why = f"{name} {wire.i}번째 줄: 승인 프로그램에 다시 넣지 못함({type(e).__name__})"
        raise F.CheckRequired(why) from e
    left = len(lines) - wire.i
    why = "; ".join(s["reason"] for s in out["stops"] if s["reason"] != "기록 끝")
    why = why or "계획 끝"
    _need(not left, f"{name}: 승인 프로그램이 멈춘 뒤 요청 {left}줄(멈춘 까닭: {why})")
    _need(_same_run(meta, out), f"{name}: 조회 기록 단계 · 중단 사유 ≠ 다시 넣은 결과")
    ok = V.same(meta.get("counts"), wire.counts)
    _need(ok, f"{name}: 조회 기록 사용량 ≠ 원자료 줄 수")
    t0, t1, lim = _at(meta["started_at"]), _at(meta["ended_at"]), plan["limits"]
    ok = (t1 - t0).total_seconds() <= lim["session_s"]
    _need(ok and 0 <= meta["elapsed_s"] <= lim["session_s"], f"{name}: 전체 경과 상한")
    _times(name, lines, lim["gap_s"], (t0, t1))
    return dict(counts=wire.counts, meta=meta, meta_bytes=meta_bytes, lines=lines)


def _code_limits(plan: dict) -> None:
    """보내는 쪽(코드) 상한 · 간격 · 경과 · 폴더 합계가 승인 계획과 같을 때만 보낸다 — 다르면 0회."""
    code = {"gap_s": F.GAP_S, "session_s": F.SESSION_S, "max_bytes": F.MAX_BYTES}
    ok = plan["caps"] == F.CAPS and plan["limits"] == code
    _need(ok, "코드 상한 · 한도가 승인 계획과 다름")


def audit(root: Path, plan_bytes: bytes, upto: Optional[str] = None) -> dict:
    """승인 경계를 고정된 기록만으로 다시 증명 — 승인 계획 · 조회 세션(upto 까지 전부) · 공개 자료 · 폴더 합계.

    세션 누적 사용량(`used`)과 upto(없으면 마지막) 세션의 기록 · 원자료 줄을 돌려준다."""
    _need(V.sha(plan_bytes) == F.APPROVED_PLAN_SHA, "plan.json 이 승인 계획과 다름")
    plan = V.strict(plan_bytes)
    _code_limits(plan)  # 다시 넣기 · 다음 조회가 쓰는 코드 상한 = 승인 계획
    names = sorted(p.name for p in root.glob("fetch_*") if p.is_dir())
    if upto is not None:
        _need(f"fetch_{upto}" in names, f"조회 세션이 없음: {upto}")
        names = names[: names.index(f"fetch_{upto}") + 1]
    used, got, every = {k: 0 for k in plan["caps"]}, {}, []
    for i, name in enumerate(names):
        got = _session(root, plan, name, names[:i], used)
        every += got["lines"]
        for k, n in got["counts"].items():
            used[k] += 0 if k == "token" else n
    # 같은 공급자 = 세션을 넘어서도 요청 사이 1초
    _times("키움 세션 사이", every, plan["limits"]["gap_s"])
    rows = []
    for log in sorted(root.glob("fetch_*/public.jsonl")):
        lines = [V.strict(x) for x in log.read_bytes().splitlines() if x]
        for i, x in enumerate(lines, 1):
            where = f"{log.parent.name} 공개 자료 {i}"
            ok = urlparse(str(x.get("url"))).hostname in HOSTS.get(x.get("purpose"), ())
            _need(ok and x.get("seq") == i, f"{where}: 번호 · 허용 주소")
            _need(str(x.get("approved") or "").strip(), f"{where}: 승인 문장")
            src = log.parent / str(x.get("file") or "-")
            ok = not x.get("file") or V.sha(src.read_bytes()) == x.get("sha256")
            _need(ok, f"{where}: 보관 원본 해시")
            rows.append(x)
    rows.sort(key=lambda x: x["requested_at"])
    for i, x in enumerate(rows):  # 공급자별 — 중단 사유 뒤 요청 없음 · 누적 상한
        k = x["purpose"]
        why = F.public_halt(rows[:i], k)
        _need(not why, f"공개 자료 {k}: 공급자 중단 뒤 요청({why})")
        used[k] += 1
        _need(used[k] <= plan["caps"][k], f"{k} 상한 {plan['caps'][k]}회(누적)")
    _times("공개 자료", rows, plan["limits"]["gap_s"])
    for k, cap in plan["caps"].items():
        _need(used[k] <= cap or k == "token", f"{k} 상한 {cap}회(세션 누적 {used[k]})")
    walk = os.walk(root)
    total = sum(os.lstat(os.path.join(d, f)).st_size for d, _, fs in walk for f in fs)
    cap = plan["limits"]["max_bytes"]
    _need(total <= cap, f"연구 폴더 합계 {total}바이트 > 상한 {cap}")
    last = max((_at(x["requested_at"]) for x in every), default=None)
    return {**got, "used": used, "plan": plan, "last_at": last}


def _sealed(db: Path) -> dict:
    info = verify_sealed_source(Path(db), expected_content_sha256=SEALED_CONTENT_SHA)
    if info["file_sha256"] != SEALED_FILE_SHA:
        raise F.CheckRequired("봉인 KRX 파일 해시가 PLAN 과 다름")
    return info


def _lock_copies(lock_dir: Path) -> tuple[dict, dict]:
    """최근 대조 사본(POC8-01 잠금 · 고정 해시) → 날짜별 네 가격(정수) · 원가격 근거 범위."""
    m = json.loads(F.pinned(lock_dir / F.MARKET_ROWS[0], F.MARKET_ROWS[1]))
    p = json.loads(F.pinned(lock_dir / F.PRICE_BASIS[0], F.PRICE_BASIS[1]))
    rows = {}
    for r in m["etf"]:
        px = r[1:5]
        if all(isinstance(x, (int, float)) and x == int(x) for x in px):
            rows[r[0]] = [int(x) for x in px]
    b = p["batches"][0]
    return rows, {"raw_from": b["raw_from"], "raw_through": b["raw_through"]}


def cmd_plan(root: Path, db: Path, rows_path: Path) -> dict:
    target = root / "plan.json"
    if target.exists():
        raise F.CheckRequired("plan.json 이 이미 있음(계획은 한 번만 쓴다)")
    info = _sealed(db)
    rows_bytes = F.pinned(rows_path, F.ROWS_SHA)
    _lock_copies(F.LOCK_DIR)
    cal, _ = F.load_krx(db)
    plan = F.make_plan(rows_bytes, cal, info)
    data = _dump(plan)
    _need(not F.room(root, len(data)), "연구 폴더 합계 상한(plan.json 안 씀)")
    root.mkdir(parents=True, exist_ok=True)
    sha = _write_new(target, data)
    box = plan["box"]
    regimes: dict[str, int] = {}
    for w in plan["weeks"]:
        regimes[w["regime"]] = regimes.get(w["regime"], 0) + 1
    return {
        "status": "PLANNED",
        "plan_sha256": sha,
        "weeks": len(plan["weeks"]),
        "regimes": regimes,
        "box_days": len(box["days"]),
        "clusters": len(box["clusters"]),
    }


def cmd_fetch(root: Path, approved: str, again: str, *, post=None, **timing) -> dict:
    """한 세션 — 앞 기록 감사(어긋나면 0회) → 폴더 합계 → 조회 → fetch.json. timing = 시험용 시계."""
    clock = timing.get("clock") or (lambda: datetime.now(timezone.utc))
    why = F.allowed_now(clock())
    if why:
        raise F.CheckRequired(f"지금은 실행하지 않는 시각: {why}")
    if not approved.strip():
        raise F.CheckRequired("사용자 승인 문장이 비었음")
    with store.file_lock(root / LOCK) as got:
        if not got:
            raise F.CheckRequired("다른 조회 · 보고가 기록 폴더를 쓰는 중")
        plan_bytes = (root / "plan.json").read_bytes()
        done = sorted(p.name for p in root.glob("fetch_*") if p.is_dir())
        if done and not again.strip():
            raise F.CheckRequired(
                f"이미 조회 세션이 있음({done}) · 다시 하려면 --again 사유"
            )
        seen = audit(root, plan_bytes)  # 코드 상한 = 승인 계획까지
        full = F.room(root, 0)
        if full:
            raise F.CheckRequired(f"조회 시작 안 함: {full}")
        key = optional_env("KIWOOM_APP_KEY", None)
        secret = optional_env("KIWOOM_APP_SECRET", None)
        if not key or not secret:
            raise F.CheckRequired("키움 앱키 환경변수 없음(값은 보지 않음)")
        ident = F.new_id(clock())
        _need(not done or f"fetch_{ident}" > done[-1], "시계가 앞 세션보다 앞섬")
        folder = root / f"fetch_{ident}"
        folder.mkdir()
        raw = folder / "kiwoom_raw.jsonl"
        raw.touch()
        # 앞 세션 누적 사용량 · 마지막 키움 요청 시각(새 세션 첫 요청도 1초 뒤)
        prior, after = seen["used"], seen["last_at"]
        wire = F.Wire(raw, root=root, prior=prior, post=post, after=after, **timing)
        started = F.stamp(wire.clock())
        client = F.ChartClient(key, secret, http_post=wire)
        try:
            out = F.run_fetch(seen["plan"], client, wire)
        except Exception as e:  # noqa: BLE001
            # 끝 기록은 남긴다(종류 이름만 · 메시지에 응답 글이 섞일 수 있음)
            stop = {"at": "run_fetch", "scope": "error", "reason": type(e).__name__}
            out = {"steps": [], "stops": [stop]}
        meta = {
            "schema": "poc8_03_fetch_v1",
            "id": ident,
            "plan_sha256": F.sha_bytes(plan_bytes),
            "approved": approved,
            "again": again or None,
            "previous": done,
            "started_at": started,
            "ended_at": F.stamp(wire.clock()),
            "elapsed_s": round(wire.elapsed(), 3),
            "counts": wire.counts,
            "bytes": wire.bytes,
            "raw_sha256": F.sha_bytes(raw.read_bytes()),
            "stops": out["stops"],
            "steps": out["steps"],
            "code": F.code_hashes(),
            "note": F.RETRO,
        }
        data = _dump(meta)
        full = F.room(root, len(data), 0)
        _need(not full, f"fetch.json 못 씀(원자료는 보존): {full}")
        _write_new(folder / "fetch.json", data)
    return {
        "status": "FETCHED" if not out["stops"] else "FETCHED_WITH_STOPS",
        "fetch": ident,
        "counts": wire.counts,
        "stops": [s["reason"] for s in out["stops"]],
    }


def cmd_public(root: Path, fetch_id: str, purpose: str, url: str, approved: str, **kw):
    """공개 자료 한 건 — 앞 기록 감사(어긋나면 0회) 뒤. 상태 = 받음 · 공급자 중단 · 실패. kw = 시험용."""
    if not approved.strip():
        raise F.CheckRequired("사용자 승인 문장이 비었음")
    folder = root / f"fetch_{fetch_id}"
    if not (folder / "fetch.json").is_file():
        raise F.CheckRequired("조회 세션이 없음")
    with store.file_lock(root / LOCK) as got:
        if not got:
            raise F.CheckRequired("다른 조회 · 보고가 기록 폴더를 쓰는 중")
        audit(root, (root / "plan.json").read_bytes())  # 코드 상한 = 승인 계획까지
        return F.fetch_public(folder, purpose, url, approved=approved, **kw)


def _resolutions(path: str, folder: Path) -> tuple[list, dict]:
    """KIND · 운용사 근거 파일(조건부) — 날짜 · 결과 · 출처 · 보관 원본 해시 · 인용 확인."""
    if not path:
        return [], {}
    items = json.loads(Path(path).read_text("utf-8"))
    out = {}
    for it in items:
        src = folder / it["file"]
        if it["result"] not in RESOLVED or not it.get("quote"):
            raise F.CheckRequired(f"근거 형식 미확인: {it.get('date')}")
        if not src.is_file() or F.sha_bytes(src.read_bytes()) != it["sha256"]:
            raise F.CheckRequired(f"근거 원본 해시 불일치: {it.get('date')}")
        out[it["date"]] = RESOLVED[it["result"]]
    return items, out


def cmd_report(root: Path, db: Path, fetch_id: str, resolutions: str = "") -> dict:
    with store.file_lock(root / LOCK) as got:
        if not got:
            raise F.CheckRequired("다른 조회 · 보고가 기록 폴더를 쓰는 중")
        plan_bytes = (root / "plan.json").read_bytes()
        seen = audit(root, plan_bytes, fetch_id)
        plan, meta, lines = seen["plan"], seen["meta"], seen["lines"]
        info = _sealed(db)
        cal, rows = F.load_krx(db)
        mrows, ex = _lock_copies(F.LOCK_DIR)
        items, resolved = _resolutions(resolutions, root / f"fetch_{fetch_id}")
        res = B.build(plan, lines, cal, rows, mrows, ex, resolved, meta)
        ident = F.new_id()
        out = root / f"report_{ident}"
        data = {}
        for name in ("daily", "distribution", "minute_days", "stages", "result"):
            data[f"{name}.json"] = _dump(res[name])
        mins = "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in res["minute"])
        data["minute.jsonl"] = mins.encode("utf-8")
        text = B.report_md(res, {"report": ident, "fetch": fetch_id})
        data["report.md"] = text.encode("utf-8")
        run = {
            "schema": "poc8_03_report_v1",
            "id": ident,
            "fetch": fetch_id,
            "plan_sha256": F.sha_bytes(plan_bytes),
            "fetch_json_sha256": F.sha_bytes(seen["meta_bytes"]),
            "raw_sha256": meta["raw_sha256"],
            "sealed": {k: info[k] for k in ("file_sha256", "content_sha256")},
            "lock_copies": {
                "market_rows": F.MARKET_ROWS[1],
                "price_basis": F.PRICE_BASIS[1],
            },
            "resolutions": items,
            "files": {n: F.sha_bytes(d) for n, d in data.items()},
            "code": F.code_hashes(),
            "created_at": F.now_utc(),
        }
        data["run.json"] = _dump(run)
        full = F.room(root, sum(len(d) for d in data.values()))
        _need(not full, f"보고 안 씀: {full}")
        out.mkdir()
        for n, d in data.items():
            _write_new(out / n, d)
    page = res["result"]["first_page"]
    return {
        "status": "REPORTED",
        "report": ident,
        "category": page["category_text"],
        "stages_all": page["stages"]["all"],
        "minute": page["minute_harvest"],
    }


def cmd_verify(root: Path, db: Path, report_id: str) -> dict:
    """검산 1회 = 기록 1개(실행 폴더 밖) — 대조 전에 멈춰도 CHECK_REQUIRED 와 사유를 남긴다.

    조회 · 보고와 같은 잠금 안에서 읽고 쓴다(못 잡으면 기록 없이 CHECK_REQUIRED)."""
    vid = F.new_id()
    rec: dict[str, Any] = {"schema": "poc8_03_verify_v2", "id": vid}
    rec.update(report=report_id, code=F.code_hashes())
    with store.file_lock(root / LOCK) as got:
        if not got:
            why = "다른 조회 · 보고가 기록 폴더를 쓰는 중(검산 기록 안 씀)"
            return {**rec, "status": "CHECK_REQUIRED", "error": why}
        return _verify_locked(root, db, report_id, rec)


def _verify_locked(root: Path, db: Path, report_id: str, rec: dict) -> dict:
    vid = rec["id"]
    try:
        folder = root / f"report_{report_id}"
        run_bytes = (folder / "run.json").read_bytes()
        run = V.strict(run_bytes)
        if run.get("id") != report_id or set(run["files"]) != set(V.OUTPUTS):
            raise V.Bad("run.json 의 보고 번호 · 파일 목록이 다름")
        rep = {}
        for name in V.OUTPUTS:
            data = (folder / name).read_bytes()
            if V.sha(data) != run["files"][name]:
                raise V.Bad(f"보고 파일 해시 불일치: {name}")
            rep[name] = V.strict(data) if name.endswith(".json") else data
        plan_bytes = (root / "plan.json").read_bytes()
        if V.sha(plan_bytes) != run["plan_sha256"]:
            raise V.Bad("plan.json 이 보고 기록과 다름")
        seen = audit(root, plan_bytes, run["fetch"])  # 보고와 같은 승인 판정
        fdir, meta = root / f"fetch_{run['fetch']}", seen["meta"]
        if V.sha(seen["meta_bytes"]) != run["fetch_json_sha256"]:
            raise V.Bad("fetch.json 해시 불일치")
        if run["raw_sha256"] != meta["raw_sha256"]:
            raise V.Bad("원자료 해시 불일치")
        if V.sha_file(Path(db)) != SEALED_FILE_SHA:
            raise V.Bad("봉인 KRX 파일 해시 불일치")
        lock = F.LOCK_DIR
        m = (lock / F.MARKET_ROWS[0]).read_bytes()
        p = (lock / F.PRICE_BASIS[0]).read_bytes()
        if V.sha(m) != F.MARKET_ROWS[1] or V.sha(p) != F.PRICE_BASIS[1]:
            raise V.Bad("최근 대조 사본 해시 불일치")
        mrows = {
            r[0]: [int(x) for x in r[1:5]]
            for r in V.strict(m)["etf"]
            if all(isinstance(x, (int, float)) and x == int(x) for x in r[1:5])
        }
        b = V.strict(p)["batches"][0]
        ex = {"raw_from": b["raw_from"], "raw_through": b["raw_through"]}
        resolved = {}
        for it in run["resolutions"]:
            src = fdir / it["file"]
            if V.sha(src.read_bytes()) != it["sha256"] or it["result"] not in RESOLVED:
                raise V.Bad(f"근거 원본 확인 실패: {it['date']}")
            resolved[it["date"]] = RESOLVED[it["result"]]
        plan, lines = seen["plan"], seen["lines"]
        cal, krx_rows = V.sealed(db)
        ident = {"report": report_id, "fetch": run["fetch"]}
        mine = V.rebuild(plan, lines, cal, krx_rows, mrows, ex, resolved, meta, ident)
        probs = V.compare(mine, rep)
        rec.update(status="MISMATCH" if probs else "MATCH", problems=probs[:200])
        rec.update(problem_count=len(probs))
        rec.update(category=mine["stages.json"]["counts"]["category"])
    except Exception as e:  # noqa: BLE001 — 어떤 실패든 기록 1개 + 확인 필요
        rec.update(status="CHECK_REQUIRED", error=f"{type(e).__name__}: {e}")
    rec["verified_at"] = F.now_utc()
    data = (json.dumps(rec, ensure_ascii=True, indent=1, default=str) + "\n").encode()
    full = F.room(root, len(data))
    if full:  # 기록을 못 남기는 유일한 경우 — RESULT 줄에만 사유(앞 사유는 그대로)
        why = "; ".join(x for x in (rec.get("error"), f"검산 기록 안 씀: {full}") if x)
        return {**rec, "status": "CHECK_REQUIRED", "error": why}
    _write_new(root / f"verify_{vid}.json", data)
    return rec


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=("plan", "fetch", "public", "report", "verify"))
    ap.add_argument("--approved", default="")
    ap.add_argument("--again", default="")
    ap.add_argument("--fetch", default="")
    ap.add_argument("--report", default="")
    ap.add_argument("--purpose", default="")
    ap.add_argument("--url", default="")
    ap.add_argument("--resolutions", default="")
    a = ap.parse_args(argv)
    root, db = F.ROOT, DEFAULT_SEALED_DB
    try:
        if a.cmd == "plan":
            out = cmd_plan(root, db, F.ROWS_PATH)
        elif a.cmd == "fetch":
            out = cmd_fetch(root, a.approved, a.again)
        elif a.cmd == "public":
            out = cmd_public(root, a.fetch, a.purpose, a.url, a.approved)
        elif a.cmd == "report":
            out = cmd_report(root, db, a.fetch, a.resolutions)
        else:
            out = cmd_verify(root, db, a.report)
        code = 0 if out.get("status") not in ("MISMATCH", "CHECK_REQUIRED") else 2
    except Exception as e:  # noqa: BLE001 — 어떤 실패든 RESULT 줄 + 종료 코드 2
        traceback.print_exc(limit=3)
        out, code = {"status": "CHECK_REQUIRED", "error": f"{type(e).__name__}: {e}"}, 2
    print("RESULT " + json.dumps(out, ensure_ascii=False, default=str))
    return code


if __name__ == "__main__":
    sys.exit(main())
