"use client";

// POC7-06(설계 V1 · PLAN 판정 2026-11-30 · PLAN §0 · 목업 V1 S1 ~ S17) — 「주간 ETF 점검」 '이번 주 전향 기록' 카드.
// - 결론(지금 상태 · 다음 행동) 먼저 → [전향 기록 확정] → 다음 행동 → 네 칸(선별 기준 주 · 시세 기준일 · 전향 마감 · 확정 상태).
// - 상태는 서버 공통 판정(GET /weekly/forward-record) 그대로 — 화면은 판정을 새로 만들지 않는다.
// - 확정 요청은 화면이 본 기준 주 · 완료 갱신 id 를 함께 보낸다(판정 §2) · 결과는 outcome 칸.
// - 응답을 놓치면(시간 초과 · 연결 끊김) '결과 모름' → 상태를 다시 읽는다(S11) · 다시 눌러도 기록은 하나(서버 '이미 있음').
// - 다시 읽기가 실패하면 앞 상태를 보이되 확정은 막는다(오래된 판으로 누르지 않게) · 첫 조회 실패면 버튼 없음(S13).
import { useCallback, useEffect, useRef, useState } from "react";
import {
  fetchForwardRecordStatus,
  postForwardRecord,
  type ForwardPostResult,
  type ForwardStatus,
} from "@/lib/api/forwardRecord";
import { ApiRequestError } from "@/lib/api/core";
import { describeError } from "../useMarketRefresh";
import { mdHm } from "./OciScheduleCard";

const WD = "일월화수목금토";
const RANGE_LABEL: Record<string, string> = { high: "많이 오른 범위", small: "소폭 오른 범위" };
// POC7-08 판정 M5 — 선별식 비교 카드와 같은 이름(화면 표기만 · 기록 칸 이름 base · exp 는 그대로)
const WAY_LABEL: Record<string, string> = { base: "1개월 수익률 순위", exp: "고정 50:50(비교용)" };
// 판정 사유 중 '확인 필요'는 버튼을 보이지 않는다(목업 S17).
const NO_BUTTON = new Set(["UNKNOWN", "WEEK_UNKNOWN"]);

export function mdw(d: string | null | undefined): string {
  if (!d) return "확인 불가";
  const [y, m, day] = d.split("-").map(Number);
  if (!y || !m || !day) return d;
  return `${m}/${day}(${WD[new Date(Date.UTC(y, m - 1, day)).getUTCDay()]})`;
}

type Load =
  | { phase: "loading"; data: ForwardStatus | null }
  | { phase: "ready"; data: ForwardStatus }
  | { phase: "failed"; data: ForwardStatus | null; error: string };

// unread = 확정 결과는 받았지만 그 응답의 상태를 읽지 못함 — 카드가 새 상태를 읽을 때까지 둘째 줄로 알림(반박 검토 r3)
type Note = { text: string; warn: boolean; unread?: boolean } | null;
const UNREAD = "저장 상태는 읽지 못했습니다 — 위 [다시 읽기]를 누르세요.";
// start = 조회 시작 · confirm = 확정 요청 시작 · ok / failed = 그 차례가 카드에 반영됨 / 실패
export type LoadEvent = "start" | "confirm" | "ok" | "failed";

// shown = 응답의 상태를 카드에 보이는가(못 보이면 '보관된 내용을 보여 줍니다'라고 하지 않음)
function outcomeNote(r: ForwardPostResult, shown = true): Note {
  switch (r.outcome) {
    case "recorded": {
      // 처리 도중 마감이 지나 회고로 확정되면 서버가 그 문구를 준다(리뷰 F7)
      const retro = r.status.record?.kind === "retrospective";
      return { text: `${r.message || "전향 기록을 확정했습니다"}.`, warn: retro };
    }
    case "already":
      return { text: shown ? "이미 확정된 기록입니다 — 보관된 내용을 보여 줍니다." : "이미 확정된 기록입니다.", warn: false };
    case "stale":
      return { text: "화면을 연 뒤 자료가 바뀌었습니다 — 새 상태를 확인하고 다시 누르세요.", warn: true };
    case "busy":
      return { text: "다른 곳(명령어 등)에서 같은 기록을 확정하는 중입니다 — 잠시 뒤 위 [다시 읽기]를 누르세요.", warn: true };
    case "deadline":
      return { text: "마감이 지나 화면에서 전향 기록으로 확정할 수 없습니다.", warn: true };
    case "refused":
      return { text: `확정하지 않았습니다 — ${r.message}`, warn: true };
    default:
      return { text: `확인이 필요합니다 — ${r.message}`, warn: true };
  }
}

// 검증 r3 F11 — 서버가 상태를 만들지 못한 최소 응답(status_error)은 HTTP 200 이어도 조회 실패와 같게 다룬다
function unreadable(s: ForwardStatus): string | null {
  return s.status_error ? `서버가 전향 기록 상태를 만들지 못했습니다(${s.status_error})` : null;
}

function priceLine(s: ForwardStatus): string {
  const r = s.gate.refresh;
  const end = s.week.price_end ? mdw(s.week.price_end) : "가격 없음";
  if (!r) return `가격 끝일 ${end} · 시장 자료 갱신 기록 없음`;
  if (r.status === "running") return `갱신 중 · ${mdHm(r.started_at)} 시작`;
  if (r.status !== "completed") return `${mdHm(r.started_at)} 갱신이 끝나지 못함 · 일부 ETF 만 새 가격일 수 있음`;
  const fail = typeof r.fail === "number" && typeof r.attempted === "number" ? ` · ${r.attempted.toLocaleString("ko-KR")}개 중 ${r.fail.toLocaleString("ko-KR")}개는 가격을 받지 못함` : "";
  return `${end} · 마지막 시장 자료 갱신 ${mdHm(r.finished_at)} 완료${fail}`;
}

function recordedPriceLine(s: ForwardStatus): string {
  const ref = s.record?.refresh;
  const end = mdw(s.week.expected);
  if (!ref) return `${end} · 확정에 쓴 시장 자료 갱신: 미기록(이전 형식 기록)`;
  return `${end} · 확정에 쓴 시장 자료 갱신 ${mdHm(ref.finished_at)} 완료 · 가격 못 받음 ${ref.price_fail_count}개`;
}

export default function ForwardRecordCard({
  gen,
  refreshBusy,
  onLoad,
}: {
  gen: number;
  refreshBusy: boolean;
  // 검증 r1 F4 · r2 F8 — 카드 상태를 바꾸는 차례(조회 · 확정)의 시작 · 성공 · 실패와 그 시작 시각(performance.now)을
  // 머리 갱신 줄에 알린다(지금 차례만 · 머리는 갱신 완료 뒤에 시작한 차례만 받는다)
  onLoad?: (ev: LoadEvent, startedAt: number) => void;
}) {
  const [load, setLoad] = useState<Load>({ phase: "loading", data: null });
  const [posting, setPosting] = useState(false);
  const [note, setNote] = useState<Note>(null);
  const alive = useRef(true);
  const seq = useRef(0);
  // 반박 검토 r2 D2 — 확정을 기다리는 동안 온 다시 읽기(머리 [다시 읽기] · 갱신 끝)는 확정이 끝난 뒤로 미룬다
  // (조회와 확정이 겹치지 않음 → 확정 응답의 상태 · 안내 뒤에 다시 읽기 결과가 차례대로 온다)
  const postingRef = useRef(false);
  const pendingReload = useRef(false);
  const onLoadRef = useRef(onLoad);
  onLoadRef.current = onLoad;
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  // 돌려주는 값 = 이 다시 읽기가 성공해 화면에 반영됐는가(뒤 차례에 밀렸으면 false)
  const reload = useCallback(async (): Promise<boolean> => {
    const my = ++seq.current;
    const startedAt = performance.now();
    setLoad((p) => ({ phase: "loading", data: p.data }));
    onLoadRef.current?.("start", startedAt);
    try {
      const data = await fetchForwardRecordStatus();
      if (alive.current && my === seq.current) {
        const bad = unreadable(data);
        if (bad) {
          setLoad((p) => ({ phase: "failed", data: p.data, error: bad }));
          onLoadRef.current?.("failed", startedAt);
          return false;
        }
        setLoad({ phase: "ready", data });
        onLoadRef.current?.("ok", startedAt);
        return true;
      }
    } catch (e) {
      if (alive.current && my === seq.current) {
        setLoad((p) => ({ phase: "failed", data: p.data, error: describeError(e) }));
        onLoadRef.current?.("failed", startedAt);
      }
    }
    return false;
  }, []);

  useEffect(() => {
    if (postingRef.current) {
      pendingReload.current = true;
      return;
    }
    setNote(null);
    void reload();
  }, [gen, reload]);

  const s = load.data;
  const confirm = useCallback(async () => {
    if (!s || posting || postingRef.current) return;
    postingRef.current = true;
    setPosting(true);
    setNote(null);
    // 확정도 카드 상태를 바꾸는 한 차례 — 진행 중이던 조회 응답은 버린다(차례 번호 · 검증 r2 F8). 확정 중에 온 다시
    // 읽기는 미뤄 두므로(반박 검토 r2 D2) 확정 응답이 늘 지금 차례이고, 미뤄 둔 다시 읽기는 그 뒤에 온다.
    seq.current += 1;
    const startedAt = performance.now();
    onLoadRef.current?.("confirm", startedAt);
    const apply = (r: ForwardPostResult) => {
      const bad = unreadable(r.status);
      const n = outcomeNote(r, !bad);
      if (bad) {
        // 확정 결과(서버가 한 일)는 알리고, 상태는 읽지 못함 — 앞 판의 결론 · 확정 상태는 확정 전 값이라 보이지 않음
        // (반박 검토 r3 · '상태를 읽지 못했습니다' 화면 · 버튼 없음)
        setLoad({ phase: "failed", data: null, error: bad });
        setNote(n && { ...n, unread: true });
        onLoadRef.current?.("failed", startedAt);
        return;
      }
      setLoad({ phase: "ready", data: r.status });
      setNote(n);
      onLoadRef.current?.("ok", startedAt);
    };
    try {
      const r = await postForwardRecord({ signal: s.week.expected ?? "", refresh_id: s.gate.refresh?.refresh_id ?? null });
      if (!alive.current) return;
      apply(r);
    } catch (e) {
      if (!alive.current) return;
      const body = e instanceof ApiRequestError ? (e.body as ForwardPostResult | null) : null;
      if (e instanceof ApiRequestError && e.httpStatus === 409 && body?.status) {
        // PLAN §4-2 · S12 — 다른 곳에서 확정 중(409 · 본문은 같은 결과 칸)
        apply(body);
        return;
      }
      // 정정 검토 — 다시 읽기 결과에 맞춰 안내(실패면 '다시 읽었습니다'라고 하지 않음) · 미뤄 둔 다시 읽기도 이것으로
      pendingReload.current = false;
      const ok = await reload();
      if (!alive.current) return;
      setNote({
        text: ok
          ? "확정 결과를 받지 못했습니다 — 저장 상태를 다시 읽었습니다."
          : "확정 결과를 받지 못했고, 저장 상태도 다시 읽지 못했습니다 — 위 [다시 읽기]를 누르세요.",
        warn: true,
      });
    } finally {
      postingRef.current = false;
      if (alive.current) {
        setPosting(false);
        if (pendingReload.current) {
          pendingReload.current = false;
          void reload(); // 확정 안내는 그대로 두고 상태만 다시 읽음(실패면 앞 값 + 경고 · 확정 막힘)
        }
      }
    }
  }, [s, posting, reload]);

  // 상태를 읽지 못한 확정 결과 안내 — 카드가 새 상태를 읽으면(ready) 둘째 줄 · 경고가 사라짐(반박 검토 r3)
  const unreadNow = !!note?.unread && load.phase !== "ready";
  const noteView = note ? (
    <p className={note.warn || unreadNow ? "tc-warn tc-small" : "tc-ok tc-small"} data-testid="fr-note">
      {note.text}
      {unreadNow ? (
        <>
          <br />
          {UNREAD}
        </>
      ) : null}
    </p>
  ) : null;

  const head = (
    <div className="fr-title">
      <span className="wr-sec-title">이번 주 전향 기록</span>
      <span className="tc-muted tc-small">결과를 보기 전에 이번 주 후보를 고정해 두는 연구 기록 · 실제 주간 순위는 지금 기준 그대로</span>
    </div>
  );

  if (!s) {
    return (
      <section className="tc-card fr-card" aria-label="이번 주 전향 기록" data-testid="fr-card">
        {head}
        {load.phase === "failed" ? (
          <>
            <p className="fr-conclusion fr-no" data-testid="fr-conclusion">전향 기록 상태를 읽지 못했습니다</p>
            <p className="fr-next">위 [다시 읽기]를 누르세요 · 그동안 확정 버튼은 보이지 않습니다.</p>
            <p className="tc-muted tc-small">{load.error}</p>
          </>
        ) : (
          <p className="tc-muted tc-small" data-testid="fr-conclusion">전향 기록 상태를 읽는 중...</p>
        )}
        {noteView}
      </section>
    );
  }

  const rec = s.record;
  const target = s.week.expected;
  const passed = !!s.deadline?.passed;
  const openText = s.deadline ? `${mdw(s.deadline.open_at.slice(0, 10))} ${s.deadline.open_at.slice(11, 16)}` : "확인 불가";
  const staleView = load.phase === "failed";
  let conclusion: string;
  let tone = "";
  let showButton = false;
  let next = "";
  if (rec?.state === "ok") {
    const when = mdHm(rec.confirmed_at);
    if (rec.kind === "prospective") {
      conclusion = `${mdw(target)} 주 전향 기록 확정됨 · ${when}(마감 전)`;
      tone = "fr-done";
    } else {
      conclusion = `${mdw(target)} 주 기록은 마감 뒤 확정돼 '회고'입니다(전향 아님)`;
    }
  } else if (rec?.state === "broken") {
    conclusion = "기록 파일을 읽지 못했습니다 — 확인이 필요합니다";
    tone = "fr-no";
    next = "파일을 고치거나 지우지 마시고 개발자에게 알려 주세요.";
  } else if (passed) {
    conclusion = `${mdw(target)} 주는 마감(${openText})이 지나 전향 기록으로 확정할 수 없습니다`;
    tone = "fr-no";
    next = "다음 주 기록은 그 주 금요일 장 마감 뒤부터 다음 거래일 09:00 전까지 확정할 수 있습니다.";
  } else if (refreshBusy || s.bundle_running) {
    // 리뷰 F6 — 갱신이 도는 동안은 앞서 읽은 결론 대신 갱신 중(끝나면 카드를 다시 읽음)
    conclusion = "지금은 확정할 수 없습니다 — 최신 자료 갱신이 진행 중입니다";
    tone = "fr-no";
    showButton = true;
    next = "갱신이 모두 끝나면 누를 수 있습니다.";
  } else if (!s.gate.ok) {
    conclusion = `지금은 확정할 수 없습니다 — ${s.gate.text}`;
    tone = "fr-no";
    showButton = !NO_BUTTON.has(s.gate.code);
    next = s.gate.next;
  } else if (rec?.state === "unsealed" && rec.matches_now === false) {
    // 리뷰 F10 — 후보 파일만 남은 뒤 새 완료 갱신이 있어 같은 판이 아님(누르면 늘 거부)
    conclusion = "확정 파일 없이 남은 후보 파일이 지금 자료와 다릅니다 — 확인이 필요합니다";
    tone = "fr-no";
    next = "개발자에게 알려 주세요(그 후보 파일을 옆으로 옮겨 두면 새로 기록할 수 있습니다).";
  } else if (rec?.state === "unsealed") {
    conclusion = "확정되지 않은 후보 파일이 있습니다 — 지금 계산과 같으면 확정합니다";
    showButton = true;
  } else {
    conclusion = `${mdw(target)} 주 기록을 확정할 수 있습니다 · 마감 ${openText}`;
    showButton = true;
  }
  // 리뷰 F5 — 다시 읽는 동안(앞 값 표시 중)에도 누르지 않는다(갱신 전 판으로 보내지 않게)
  const canPress =
    showButton && load.phase === "ready" && s.gate.ok && !s.bundle_running && !refreshBusy && !posting;
  const stateText =
    rec?.state === "ok"
      ? `${rec.kind === "prospective" ? "전향" : "회고"} · ${mdHm(rec.confirmed_at)} 확정 · 후보 파일과 확정 파일 모두 확인`
      : rec?.state === "unsealed"
        ? "후보 파일만 있음(확정 파일 없음)"
        : rec?.state === "broken"
          ? `읽지 못함 · ${rec.why ?? "손상"}`
          : !rec
            ? "확인 불가"
            : posting
            ? "확정하는 중"
            : "아직 확정하지 않음";

  return (
    <section className="tc-card fr-card" aria-label="이번 주 전향 기록" data-testid="fr-card">
      {head}
      <p className={`fr-conclusion ${tone}`} data-testid="fr-conclusion">
        {posting ? `${mdw(target)} 주 기록을 확정하는 중입니다` : conclusion}
      </p>
      {showButton ? (
        <div className="wr-actions">
          <button type="button" onClick={() => void confirm()} disabled={!canPress} data-testid="fr-confirm">
            {posting ? "확정하는 중..." : "전향 기록 확정"}
          </button>
          <span className="tc-muted tc-small">
            {posting ? "약 10초 · 이 화면을 떠나도 서버에서 이어서 끝납니다" : refreshBusy || s.bundle_running ? "갱신이 끝나면 누를 수 있습니다" : "약 10초 · 주마다 한 번"}
          </span>
        </div>
      ) : null}
      {next ? <p className="fr-next">{next}</p> : null}
      {!s.gate.ok && s.gate.detail && rec?.state !== "ok" ? <p className="tc-muted tc-small" data-testid="fr-detail">{s.gate.detail}</p> : null}
      {noteView}
      {staleView ? (
        <p className="tc-warn tc-small" data-testid="fr-stale">
          상태를 다시 읽지 못했습니다 — 아래는 앞서 읽은 값입니다(확정은 다시 읽은 뒤에) · {load.error}
        </p>
      ) : null}
      <dl className="fr-facts">
        <dt>선별 기준 주</dt>
        <dd>{mdw(target)} 장 마감</dd>
        <dt>시세 기준일</dt>
        <dd>{rec?.state === "ok" ? recordedPriceLine(s) : priceLine(s)}</dd>
        <dt>전향 마감</dt>
        <dd>{passed ? `${openText} — 지남` : `${openText} — 이 시각 전에 확정해야 '전향' 기록`}</dd>
        <dt>확정 상태</dt>
        <dd data-testid="fr-state">{stateText}</dd>
      </dl>
      {rec?.state === "ok" && rec.ranges ? (
        <details>
          <summary className="tc-small">확정한 후보 보기(두 범위 × 두 방식 × 3개)</summary>
          <div className="fr-picks">
            {Object.entries(rec.ranges).flatMap(([r, ways]) =>
              (["base", "exp"] as const).map((w) => (
                <div key={`${r}-${w}`}>
                  <h4>
                    {RANGE_LABEL[r] ?? r} · {WAY_LABEL[w]}
                  </h4>
                  <ul>
                    {(ways[w] ?? []).map((c) => (
                      <li key={c}>{s.names[c] ? `${s.names[c]}(${c})` : c}</li>
                    ))}
                  </ul>
                </div>
              )),
            )}
          </div>
        </details>
      ) : null}
    </section>
  );
}
