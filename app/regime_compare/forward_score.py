"""POC8-01 전향 모의 — 첫 전향 사례 10일째 채점(score) · 'PC 시세 동일 수집판 가격 손익 모의'.

```text
축       판단일 J 뒤 코스피 행(시장 거래일) 1 ~ 10번째 날 · 빠진 날은 forward.resolve 로 확인(빠지면 보류)
일정     확정 때 예정 10거래일 ↔ 실제 축 · 빠진 날 · 더해진 날과 사유 · 채점 때 거래일 자료(calendar)와 바뀜 여부
사례     첫 전향 사례 = 지금 증거(채점 때 거래일 · 시세)로 실제 개장(FR.opened) 앞에 보고한 첫 주 · 잠금 안에서만
가격     그날 069500 행(시가 · 종가) · 행이 없으면 결측 = 보류(진입일을 뒤로 밀지 않음)
한 수신판 1 ~ 10일째 행의 (출처 · 받은 시각)이 모두 같을 때만 채점 · 아니면 보류
확정 종가 그 수신판을 10일째가 끝난 뒤(다음 날 00:00 KST 이후) 받았을 때만(settled) · 아니면 보류
자료 시각 시세 DB 모든 행 = 채점 요청 시각 이하에 받은 행(FW.read_market) · 완료 기록은 읽을 때 다시 확인
계산     weekly.path(바로 진입 = 1일째 시가 · 한 주 대기 = 6일째 시가 · 10일째 종가 순청산 · 편도 0.2%)
         + 이 모듈 분수 계산 대조(|차| ≤ 1e-12)
기록     score/<월요일>/<n>.json · 새 이름으로만 · 보류 = 다시 채점(새 번호 · 앞 기록 보존) · 완료 = 다시 쓰지 않음
대조     채점 전 · 읽을 때마다 전향 기록(본문 · 확정 파일 · 보고 연결) 해시와 보고 시각을 다시 확인
```
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Optional

from app.regime_compare import forward as FW
from app.regime_compare import forward_records as FR
from app.regime_compare import weekly as WK
from app.regime_compare.protocol import COST, HOLD, PRINCIPAL, WAIT, CheckRequired

LABEL = "PC 시세 동일 수집판 가격 손익 모의"
TOL = 1e-12
WHY = "보류 뒤 재채점"
KEYS = set(
    "schema label n requested_at status problems link j axis schedule calendar"
    " holidays rows board result calc prev".split()
)
SCHED_KEYS = {"planned", "basis", "changes", "calendar_changed"}
STATUS_KO = {"done": "완료", "held": "보류"}
DROP = {
    "late": "실제 10일째 뒤(앞에 예정에 없던 거래일)",
    "hol": "두 시세 모두 행 없음 · 뒤 날짜 행 있음(휴장으로 봄)",
    "list": "채점 때 거래일 목록에 없음",
    "row": "코스피 행 없음(보류 사유 참조)",
}
ADD = {
    "late": "예정 10일째 뒤 · 앞에서 빠진 날만큼 이어짐",
    "new": "예정에 없던 거래일 · 코스피 행 있음",
}
LINK_KEYS = {"monday", "n", "body_sha256", "seal_sha256", "report_sha256", "report_at"}
_need = FR._need


def link(v: dict[str, Any]) -> dict[str, Any]:
    last = v["last"]
    return {
        "monday": v["monday"],
        "n": last["n"],
        "body_sha256": last["body_sha"],
        "seal_sha256": last["seal_sha"],
        "report_sha256": v["report_sha"],
        "report_at": v["report"]["at"],
    }


def _price(x: Any) -> bool:
    return type(x) in (int, float) and math.isfinite(x) and x > 0


def build(
    v: dict[str, Any], mk: FW.Market, days: FW.Days, at: datetime, n: int, prev: Any
) -> Optional[dict[str, Any]]:
    """채점 기록 · 10번째 코스피 행이 아직 없으면 None(쓰지 않음)."""
    body = v["last"]["body"]
    j = body["j"]
    ax = [r[0] for r in mk.kospi if r[0] > j][:HOLD]
    if len(ax) < HOLD:
        return None
    rec: dict[str, Any] = dict.fromkeys(KEYS)
    rec.update(schema=FR.SCHEMA["score"], label=LABEL, n=n, requested_at=FR.iso(at))
    rec.update(link=link(v), j=j, axis=ax, prev=prev, calendar=days.meta())
    first = FR.day(j) + timedelta(days=1)  # type: ignore[operator]
    rs = FW.resolve(days, mk, first, FR.day(ax[-1]))  # type: ignore[arg-type]
    etf = {r[0]: r for r in mk.etf}
    rows = [etf.get(d) for d in ax]
    rec["holidays"] = rs["holidays"]
    rec["schedule"] = schedule(body, ax, rs["holidays"], days, rec["calendar"])
    rec["rows"] = [None if r is None else [r[0], r[1], r[2], r[3], r[4]] for r in rows]
    bad = list(rs["problems"])
    if rs["trade"] != ax:
        bad.append("코스피 거래일 축이 거래일 확인과 다름")
    bad += [f"{d} 069500 행 없음(결측)" for d, r in zip(ax, rows) if r is None]
    got = [r for r in rows if r is not None]
    bad += [
        f"{r[0]} 069500 시가 · 종가 이상"
        for r in got
        if not (_price(r[1]) and _price(r[2]))
    ]
    bad += [f"{r[0]} 069500 출처를 읽을 수 없음({r[3]!r})" for r in got if not _src(r)]
    boards = sorted({(str(r[3]), str(r[4])) for r in got})  # 출처 = 글자일 때만 같은 판
    if len(boards) > 1:
        bad.append(
            f"1 ~ 10일째 행의 (출처 · 받은 시각)이 {len(boards)}가지 · 한 수신판 아님"
        )
    for (
        _,
        t,
    ) in boards:  # 받은 시각은 read_market 이 읽을 수 있고 요청 시각 이하임을 확인함
        if not FR.settled(ax[-1], t):
            bad.append(
                f"10일째({ax[-1]})가 끝나기 전에 받은 수신판({t} · 확정 종가 아님)"
            )
    rec["board"] = [list(b) for b in boards]
    rec["problems"] = bad
    rec["status"] = "held" if bad else "done"
    if not bad:
        rec["result"], rec["calc"] = paths(rec["rows"])
    return rec


def _src(r: Any) -> bool:
    """출처 = 비어 있지 않은 글자(없음 · 다른 형이면 같은 수신판인지 알 수 없음)."""
    return type(r[3]) is str and r[3] != ""


def _why(c: str, d: str, ax: list, pl: list, hd: set) -> tuple[str, ...]:
    """바뀐 날의 사유 후보 — 기록으로 정해지면 하나 · 목록 여부는 채점 때 거래일 자료로 고른다."""
    if c == "added":
        return (ADD["late"] if d > pl[-1] else ADD["new"],)
    if d > ax[-1]:
        return (DROP["late"],)
    return (DROP["hol"],) if d in hd else (DROP["list"], DROP["row"])


def schedule(body: dict, ax: list, hol: list, days: FW.Days, cal: dict) -> dict:
    """확정 때 예정 10거래일 ↔ 실제 축(채점 때 거래일 자료 · 실제 행)."""
    pl, hd, out = body["planned"]["days"], {h[0] for h in hol}, []
    for c, d in [("dropped", d) for d in pl if d not in ax] + [
        ("added", d) for d in ax if d not in pl
    ]:
        why = _why(c, d, ax, pl, hd)
        x = FR.day(d)
        off = days.listed(x) and not days.trading(x)  # type: ignore[arg-type]
        out.append(
            {"day": d, "change": c, "why": why[0] if off or len(why) == 1 else why[1]}
        )
    out.sort(key=lambda c: (c["day"], c["change"]))
    pb = body["planned"]["basis"]
    return {
        "planned": pl,
        "basis": pb,
        "changes": out,
        "calendar_changed": cal != body["calendar"],
    }


def paths(rows: list) -> tuple[dict[str, Any], dict[str, Any]]:
    """weekly.path 두 경로 · 분수 대조."""
    line = SimpleNamespace(
        dates=[None] + [r[0] for r in rows],
        O=[None] + [r[1] for r in rows],
        I=[None] + [r[2] for r in rows],
    )
    now = WK.path(line, 0, {1: True})  # type: ignore[arg-type]
    wait = WK.path(line, 0, {WAIT + 1: True})  # type: ignore[arg-type]
    res = {
        "now": {"ret": now["ret"], "mdd": now["mdd"], "values": now["values"]},
        "wait": {"ret": wait["ret"], "mdd": wait["mdd"], "values": wait["values"]},
        "diff_ret": now["ret"] - wait["ret"],
        "diff_mdd": now["mdd"] - wait["mdd"],
        "entry_open": {"now": rows[0][1], "wait": rows[WAIT][1]},
        "exit_close": rows[HOLD - 1][2],
    }
    calc = {c: hand(rows, d) for c, d in (("now", 1), ("wait", WAIT + 1))}
    for c in ("now", "wait"):
        for k in ("ret", "mdd"):
            gap = abs(res[c][k] - calc[c][k])
            _need(gap <= TOL, f"채점 {c} {k} 가 분수 계산과 {gap:.3g} 다름")
    return res, calc


def hand(rows: list, d0: int) -> dict[str, float]:
    """따로 짠 분수 계산 — d0일째 시가 매수 · 10일째 종가 매도 · 편도 비용 · 낙폭 = 최고 대비."""
    c, p = Fraction(COST), Fraction(PRINCIPAL)
    units = p / (1 + c) / Fraction(rows[d0 - 1][1])
    vals = [p] + [
        p if d < d0 else units * Fraction(rows[d - 1][2]) for d in range(1, HOLD)
    ]
    vals.append(units * Fraction(rows[HOLD - 1][2]) * (1 - c))
    peak, worst = vals[0], Fraction(0)
    for x in vals:
        peak = max(peak, x)
        worst = min(worst, x / peak - 1)
    return {"ret": float(vals[-1] / p - 1), "mdd": float(worst)}


# ── 엄격 읽기 ───────────────────────────────────────────────────────────────


def parse(raw: bytes, n: int, v: dict[str, Any]) -> dict[str, Any]:
    return FR.within(f"{v['monday']} 주 채점 {n}번", _parse, raw, n, v)


def _parse(raw: bytes, n: int, v: dict[str, Any]) -> dict[str, Any]:
    w = f"{v['monday']} 주 채점 {n}번"
    r = FR._obj(raw, KEYS, FR.SCHEMA["score"], w)
    _need(
        r["label"] == LABEL and FR.is_n(r["n"], n) and FR.when(r["requested_at"]),
        w + " 머리",
    )
    _need(
        r["link"] == link(v), w + " 전향 기록 연결(해시 · 보고 시각)이 지금 기록과 다름"
    )
    body = v["last"]["body"]
    _need(r["j"] == body["j"], w + " 판단일")
    ax = r["axis"]
    ok = type(ax) is list and len(ax) == HOLD and all(FR.day(d) for d in ax)
    _need(ok and ax == sorted(set(ax)) and ax[0] > r["j"], w + " 축")
    rows = r["rows"]
    _need(type(rows) is list and len(rows) == HOLD, w + " 행")
    for d, x in zip(ax, rows):
        _need(
            x is None or (type(x) is list and len(x) == 5 and x[0] == d), w + " 행 날짜"
        )
    _need(r["prev"] is None or _prev_ok(r["prev"], n), w + " 앞 시도")
    hs = r["holidays"]  # [날짜, 사유] 쌍 · 날짜 순 · 겹침 없음
    ok = type(r["problems"]) is list and all(type(x) is str for x in r["problems"])
    ok = ok and type(hs) is list
    ok = ok and all(type(h) is list and len(h) == 2 and type(h[1]) is str for h in hs)
    ok = ok and all(FR.day(h[0]) for h in hs)
    _need(ok and [h[0] for h in hs] == sorted({h[0] for h in hs}), w + " 칸")
    _need(type(r["board"]) is list, w + " 수신판 칸")
    _sched_ok(r, body, w)
    if r["status"] == "held":
        _need(r["problems"] and r["result"] is None and r["calc"] is None, w + " 보류")
        return r
    _need(r["status"] == "done" and not r["problems"], w + " 상태")
    _need(
        all(c["why"] != DROP["row"] for c in r["schedule"]["changes"]),
        w + " 완료 기록에 '코스피 행 없음' 사유",
    )
    _need(
        all(x is not None and _price(x[1]) and _price(x[2]) for x in rows), w + " 가격"
    )
    _need(all(_src(x) for x in rows), w + " 출처")
    _need(len({(str(x[3]), str(x[4])) for x in rows}) == 1, w + " 한 수신판")
    _need(r["board"] == [[str(rows[0][3]), str(rows[0][4])]], w + " 수신판")
    _need(
        FR.settled(ax[-1], rows[0][4]), w + " 확정 종가(10일째가 끝난 뒤 받은 수신판)"
    )
    _need(FR.got_by(rows[0][4], r["requested_at"]), w + " 확인 시각에 받은 수신판")
    res, calc = paths(rows)
    _need(
        r["result"] == res and r["calc"] == calc,
        w + " 결과가 기록한 행으로 다시 낸 값과 다름",
    )
    return r


def _sched_ok(r: dict, body: dict, w: str) -> None:
    """일정 칸 — 예정 = 확정 본문 · 바뀐 날 = 예정 ↔ 축 차이 그대로 · 사유 · 거래일 자료 바뀜 여부."""
    s, cal, ax, pl = r["schedule"], r["calendar"], r["axis"], body["planned"]["days"]
    _need(FR.cal_ok(cal), w + " 거래일 자료")
    _need(type(s) is dict and set(s) == SCHED_KEYS, w + " 일정 칸")
    _need(s["planned"] == pl and s["basis"] == body["planned"]["basis"], w + " 예정")
    _need(s["calendar_changed"] is (cal != body["calendar"]), w + " 거래일 자료 바뀜")
    want = sorted(
        [(d, "dropped") for d in pl if d not in ax]
        + [(d, "added") for d in ax if d not in pl]
    )
    ch = s["changes"]
    _need(
        type(ch) is list
        and all(type(c) is dict and set(c) == {"day", "change", "why"} for c in ch),
        w + " 바뀐 날",
    )
    _need(
        [(c["day"], c["change"]) for c in ch] == want,
        w + " 바뀐 날이 예정 ↔ 축 차이와 다름",
    )
    hd = {h[0] for h in r["holidays"] if type(h) is list and h}
    _need(
        all(c["why"] in _why(c["change"], c["day"], ax, pl, hd) for c in ch),
        w + " 바뀐 날 사유",
    )


def _prev_ok(p: Any, n: int) -> bool:
    ok = type(p) is dict and set(p) == {"n", "sha256", "why"} and FR.is_n(p["n"], n - 1)
    return ok and FR._hex(p["sha256"]) and p["why"] == WHY


def void(root: Path, views: Any, v: Optional[dict[str, Any]], why: str = "") -> None:
    """채점 자리 = 지금 첫 전향 사례 주만 · 다른 자리(첫 사례를 정할 수 없으면 모든 자리) = 확인 필요.

    자리마다 채점 기록 건수 · 마지막 상태 · 그 주 지금 상태를 알린다(기록은 그대로 · F8).
    """
    top, fail = Path(root) / "score", []
    try:
        names = FR.entries(top, "score 가 보통 폴더 아님") if FR.present(top) else []
    except CheckRequired as e:  # 원래 이유 · 첫 사례를 지우지 않음
        names, fail = [], [f"score 폴더 읽기 실패({e})"]
    keep = {v["monday"]} if v else set()
    notes = fail + [_slot(root, x, views) for x in names if x not in keep]
    if not notes:
        return
    if why:
        head, tail = (
            f"첫 전향 사례를 정할 수 없음({why})",
            "채점 유효 여부를 정할 수 없음",
        )
    elif fail:
        first = "없음" if v is None else f"{v['monday']}(지금 {v['state']})"
        head, tail = f"첫 전향 사례 = {first}", "채점 유효 여부를 정할 수 없음"
    else:
        head, tail = "score 에 첫 전향 사례 주 밖 자리", "채점 무효"
    raise CheckRequired(
        f"{head} — {' / '.join(notes)} → {tail} · 기록은 그대로 둠 · 설계자 판정 필요"
    )


def _slot(root: Path, name: str, views: Any) -> str:
    """채점 자리 하나 — 그 주 판단 기록으로 엄격 읽기 · 판단 기록이 없거나 손상 · 보고 연결이 없으면 채점 파일 모양만."""
    w = next((x for x in views or [] if x["monday"] == name), None)
    linked = w is not None and w["state"] != "damaged" and w["report"] is not None
    try:
        if linked:
            have = [x["rec"]["status"] for x in _records(root, w)]
        else:
            have = _shape_only(Path(root) / "score" / name)
        how = "" if linked else "(연결 확인 못 함)"
        last = STATUS_KO.get(have[-1], "없음") if have else "없음"
        what = f"{name} 채점 기록 {len(have)}건(마지막 = {last}{how})"
    except Exception as e:  # noqa: BLE001
        # 안내는 어떤 실패에도 자리 · 사유를 남김(F10)
        what = f"{name} 채점 기록 읽기 실패({_reason(e)})"
    if views is None:
        return what + " · 판단 기록 전체를 읽을 수 없음"
    if w is None or w["state"] == "damaged":
        return (
            what
            + " · 그 주 판단 기록 "
            + ("없음" if w is None else f"손상({w['error']})")
        )
    return what + f" · 그 주는 지금 {w['state']}(실제 개장 {w.get('opened')})"


def _reason(e: Exception) -> str:
    """안내에 넣을 사유 — 확인 필요는 그 문구 · 그 밖의 실패는 종류와 문구."""
    return str(e) if isinstance(e, CheckRequired) else f"{type(e).__name__}: {e}"


def _status(raw: bytes, i: int, w: str) -> str:
    r = FR._obj(raw, KEYS, FR.SCHEMA["score"], w)
    ok = type(r["status"]) is str and r["status"] in STATUS_KO
    _need(ok and FR.is_n(r["n"], i), w + " 상태")
    return r["status"]


def _nums(d: Path) -> list[int]:
    """채점 주 폴더의 파일 번호 — 이름이 정확히 1.json ~ n.json(빈틈 · 다른 파일 없음)."""
    if not FR.present(d):
        return []
    names = FR.entries(d, f"{FR._rel(d)} 보통 폴더 아님")
    odd = sorted(set(names) - {f"{i}.json" for i in range(1, len(names) + 1)})
    _need(not odd, f"{FR._rel(d)} 모르는 파일 · 끊긴 번호({odd[:3]})")
    return list(range(1, len(names) + 1))


def _shape_only(d: Path) -> list[str]:
    """판단 기록 없이 읽을 수 있는 만큼 — 파일 이름 · 정규 형식 · 칸 · 상태 값(연결 · 결과는 확인 못 함)."""
    out = []
    for i in _nums(d):
        w = f"{d.name} 주 채점 {i}번"
        out.append(FR.within(w, _status, FR.read_raw(d / f"{i}.json"), i, w))
    return out


def load(root: Path, v: dict[str, Any]) -> list[dict[str, Any]]:
    """채점 기록 전부(전향 사례 한 주만 · 번호 1부터 · 보류만 뒤에 새 시도)."""
    top = Path(root) / "score"
    if not FR.present(top):
        return []
    _need(
        set(FR.entries(top, "score 가 보통 폴더 아님")) <= {v["monday"]},
        f"score 에 사례 주({v['monday']}) 밖 자리",
    )
    return _records(root, v)


def _records(root: Path, v: dict[str, Any]) -> list[dict[str, Any]]:
    """한 주 채점 기록 엄격 읽기(그 주 판단 기록과 연결 · 해시 · 결과 다시 계산)."""
    d, w = Path(root) / "score" / v["monday"], f"{v['monday']} 주 채점"
    out: list[dict[str, Any]] = []
    for i in _nums(d):
        raw = FR.read_raw(d / f"{i}.json")
        r = parse(raw, i, v)  # 어떤 실패도 그 주 · 번호를 단 확인 필요(FR.within)
        want = None if i == 1 else {"n": i - 1, "sha256": out[-1]["sha"], "why": WHY}
        _need(r["prev"] == want, f"{w} {i}번 앞 시도 사슬")
        _need(
            i == 1 or out[-1]["rec"]["status"] == "held",
            f"{w} {i - 1}번 뒤 새 시도 불가",
        )
        out.append({"n": i, "rec": r, "sha": FR.sha(raw)})
    return out


# ── 명령 ────────────────────────────────────────────────────────────────────


def score(cfg: FW.FConfig, now: Callable[[], datetime] = FW.clock) -> dict[str, Any]:
    """첫 전향 사례 채점 — 거절 · 확인은 모두 쓰기 앞 · 완료 뒤 = 조회 · 잠금 안."""
    at = now()
    FR.iso(at)
    days, mk = FW.evidence(cfg, at)
    with FR.locked(cfg.root, False):
        return _score(cfg, at, days, mk)


def _score(cfg: FW.FConfig, at: datetime, days: FW.Days, mk: FW.Market) -> dict:
    views = None
    try:
        views = FR.all_views(cfg.root, (days, mk))
        v = FR.first_case(views)
    except Exception as e:  # noqa: BLE001
        # 첫 사례를 정할 수 없게 한 어떤 실패에도 채점 자리 안내(F10)
        void(cfg.root, views, None, _reason(e))
        raise
    void(cfg.root, views, v)  # 사례가 없어도 · 다른 주여도 먼저(F8)
    if v is None:
        return {"result": "no_case", "state": None}
    have = load(cfg.root, v)
    if have and have[-1]["rec"]["status"] == "done":
        return summary(v, have[-1], "already")
    n = len(have) + 1
    prev = None if not have else {"n": n - 1, "sha256": have[-1]["sha"], "why": WHY}
    rec = build(v, mk, days, at, n, prev)
    if rec is None:
        j = v["last"]["body"]["j"]
        return {"result": "not_yet", "state": "not_yet", "monday": v["monday"], "j": j}
    p = Path(cfg.root) / "score" / v["monday"] / f"{n}.json"
    FR.write_new(p, rec, lambda raw: parse(raw, n, v))
    got = load(cfg.root, v)
    return summary(v, got[-1], "written")


def summary(v: dict[str, Any], s: dict[str, Any], result: str) -> dict[str, Any]:
    r = s["rec"]
    out = {"result": result, "state": r["status"], "monday": v["monday"], "j": r["j"]}
    out.update(n=s["n"], sha256=s["sha"], axis=r["axis"], schedule=r["schedule"])
    out.update(problems=r["problems"], result_table=r["result"], board=r["board"])
    out.update(rows=r["rows"], link=r["link"], label=LABEL)
    return out
