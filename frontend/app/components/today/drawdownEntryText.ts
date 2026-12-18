// POC8-06 「하락장 신규 진입 점검」 카드의 머리 상태 · 바뀐 상황 줄 · ML 칸(순수 함수 · 시험 대상).
// 값은 서버 글자 그대로 쓴다(다시 계산 없음). 상태 문구 = 판정 §3-3 표(확인 필요 · 확인 중 · 갱신 실패 · 연구 범위 밖 ·
// 연구 근거 확인 필요). 자료 없음 · 유보를 0% 로 채우지 않는다.

import type { QueryState } from "@/lib/api/queryCache";
import type { DrawdownEntry, DrawdownEvent, DrawdownSituation } from "@/lib/api/drawdownEntry";
import type { RefreshUiState } from "../useMarketRefresh";

export const md = (d: string | null | undefined): string =>
  d && /^\d{4}-\d{2}-\d{2}/.test(d) ? `${Number(d.slice(5, 7))}/${Number(d.slice(8, 10))}` : "—";

const SHORT: Record<DrawdownSituation, string> = { weak: "약세", nonweak: "비하락", out: "범위 밖" };

export interface CardRefresh {
  busy: boolean; // [최신 자료 갱신] 진행 중
  failed: string | null; // 갱신 실패 사유(짧게) · 없으면 null
}

export type HeadTone = "ok" | "warn" | "bad" | "busy" | "muted";
export interface CardHead {
  badge: string;
  tone: HeadTone;
  lines: [string, string][]; // [항목, 값]
  dim: boolean; // 갱신 중 — 아래 값은 이전 기준(흐리게)
}

// 응답 조회 상태 → 카드 입력(undefined = 아직 읽는 중 · null = 칸 없음 · 읽기 실패) · stale = 다시 읽기 실패로 이전 값
export function entryOf(q: QueryState<{ drawdown_entry?: DrawdownEntry | null }>): {
  entry: DrawdownEntry | null | undefined;
  stale: boolean;
} {
  if (q.phase === "success") return { entry: q.data.drawdown_entry ?? null, stale: q.stale };
  if (q.phase === "error") return { entry: q.lastData?.drawdown_entry ?? null, stale: Boolean(q.lastData) };
  return { entry: undefined, stale: false };
}

// 두 화면의 [최신 자료 갱신] 상태(useTodayRefresh 반환) → 카드 진행 · 실패(긴 사유는 기존 갱신 줄이 보임)
export function refreshState(r: {
  all: { busy: boolean; phase: string };
  marketRefresh: { busy: boolean; refreshUi: RefreshUiState };
}): CardRefresh {
  const failed =
    r.all.phase === "failed"
      ? "자료 갱신 상태 확인 실패"
      : r.marketRefresh.refreshUi.kind === "failed"
        ? "시장 자료 갱신 실패"
        : null;
  return { busy: r.all.busy || r.marketRefresh.busy, failed };
}

export function cardHead(e: DrawdownEntry | null | undefined, r: CardRefresh): CardHead {
  if (e === undefined) return { badge: "불러오는 중", tone: "busy", lines: [], dim: false };
  const j = e?.j ?? null;
  if (r.busy) return { badge: "확인 중", tone: "busy", lines: j ? [["기존 자료 기준일", md(j)]] : [], dim: true };
  if (r.failed) {
    const lines: [string, string][] = j ? [["남은 기준일", md(j)]] : [];
    return { badge: "갱신 실패", tone: "bad", lines: [...lines, ["사유", r.failed]], dim: false };
  }
  if (e === null) return { badge: "확인 필요", tone: "warn", lines: [["사유", "하락 점검 근거를 읽지 못함"]], dim: false };
  const why = e.reason ?? "사유 확인 불가";
  if (e.status === "check_required") {
    const lines: [string, string][] = e.previous
      ? [
          ["기대", md(e.expected_j)],
          ["근거", md(j)],
          ["사유", why],
        ]
      : [["사유", why]];
    return { badge: "확인 필요", tone: "warn", lines, dim: false };
  }
  if (e.status === "no_research")
    return {
      badge: "연구 근거 확인 필요",
      tone: "warn",
      lines: [["사유", e.research_reason ?? "사유 확인 불가"]],
      dim: false,
    };
  if (e.status === "out_of_scope") return { badge: "연구 범위 밖", tone: "muted", lines: [], dim: false };
  return { badge: "연구 참고", tone: "ok", lines: [], dim: false };
}

// 갱신 · 다시 읽기 뒤 상황이 바뀐 때만 한 줄(판정 §3-1 · 바뀐 것이 없으면 null)
export function changeLine(
  prev: { j: string; sit: DrawdownSituation } | null,
  e: DrawdownEntry | null | undefined,
): string | null {
  if (!prev || !e?.j || !e.situation || prev.sit === e.situation) return null;
  return `${md(prev.j)} ${SHORT[prev.sit]} → ${md(e.j)} ${SHORT[e.situation]}`;
}

// 사건 표의 ML 칸 — 표시 허용이면 숫자 + '전향 미확인' · 아니면 '미확인'(숫자 없음) · 동시 발생은 '—'
export function mlCell(ev: DrawdownEvent): { main: string; sub: string | null } {
  if (!ev.ml) return { main: "—", sub: null };
  return ev.ml.shown ? { main: ev.ml.text, sub: "전향 미확인" } : { main: "미확인", sub: null };
}

// 표 아래 — 숨긴 ML 은 사유 줄(두 목표 사유가 같으면 한 줄 = ml_note) · 보인 ML 은 항목(추정 · 같은 확률대 실제 발생)
export function mlView(e: DrawdownEntry): { why: string[]; rows: [string, string][] } {
  const evs = (e.events ?? []).filter((x) => x.ml);
  const shown = evs.filter((x) => x.ml!.shown);
  const pre = (x: DrawdownEvent) => (shown.length > 1 ? `${x.label} · ` : "");
  const rows = shown.flatMap((x): [string, string][] => [
    ["ML 추정", `${pre(x)}${x.ml!.text} · 전향 미확인`],
    ["같은 확률대 실제 발생", `${pre(x)}${(x.ml!.same ?? "확인 불가").replace(/^같은 확률대 실제 발생 /, "")}`],
  ]);
  if (e.ml_note) return { why: [e.ml_note], rows };
  const why = evs
    .filter((x) => !x.ml!.shown)
    .map((x) => `${x.label} · ML 추정 미확인 · ${x.ml!.why ?? "사유 확인 불가"}`);
  return { why, rows };
}
