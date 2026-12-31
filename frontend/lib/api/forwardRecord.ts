// POC7-06(설계 V1 · PLAN 판정 2026-11-30 · PLAN §0) — PC 「주간 ETF 점검」 전향 기록 확정.
// GET  /weekly/forward-record = 상태(공통 판정 · 이 주 · 마감 · 기록 · 묶음 작업)
// POST /weekly/forward-record = 확정(화면이 본 기준 주 · 완료 갱신 id) — 결과는 outcome 칸(HTTP 200)
import { request } from "./core";

export type GateCode =
  | "OK"
  | "BUNDLE_RUNNING"
  | "MARKET_NONE"
  | "MARKET_RUNNING"
  | "MARKET_NOT_DONE"
  | "MANUAL_RUNNING"
  | "MANUAL_INTERRUPTED"
  | "MANUAL_AFTER"
  | "UNKNOWN"
  | "WEEK_NOT_READY"
  | "WEEK_UNKNOWN";

export interface ForwardRefresh {
  refresh_id: string | null;
  status: string | null;
  started_at: string | null;
  finished_at: string | null;
  attempted: number | null;
  success: number | null;
  fail: number | null;
}

export interface ForwardGate {
  ok: boolean;
  code: GateCode;
  text: string;
  next: string;
  detail: string | null;
  refresh: ForwardRefresh | null;
}

export interface ForwardWeek {
  expected: string | null;
  w0: string | null;
  price_end: string | null;
  state: "ready" | "not_ready" | "unknown";
  why: string | null;
}

export interface ForwardRecordRanges {
  [range: string]: { base: string[]; exp: string[] };
}

export interface ForwardRecordView {
  state: "none" | "unsealed" | "ok" | "broken";
  why?: string;
  kind?: "prospective" | "retrospective";
  confirmed_at?: string;
  entry_open_at?: string;
  created_at?: string;
  schema?: string;
  refresh?: { id: string; finished_at: string; price_fail_count: number } | null;
  ranges?: ForwardRecordRanges;
  // 후보 파일만 있음(v2) · 그 갱신 id 가 지금 완료 갱신과 같은가(다르면 확정되지 않음)
  matches_now?: boolean;
}

export interface ForwardStatus {
  // 서버가 상태를 만들지 못한 최소 응답이면 그 사유(이 응답은 저장 상태를 읽은 결과가 아님 · 화면은 조회 실패와 같게)
  status_error?: string | null;
  now: string;
  week: ForwardWeek;
  gate: ForwardGate;
  deadline: { signal: string; entry_date: string; open_at: string; passed: boolean } | null;
  record: ForwardRecordView | null;
  names: Record<string, string>;
  bundle_running: boolean;
}

export type ForwardOutcome = "recorded" | "already" | "refused" | "stale" | "deadline" | "busy" | "error";

export interface ForwardPostResult {
  outcome: ForwardOutcome;
  code: string | null;
  message: string;
  status: ForwardStatus;
}

// 혼자면 약 4초(실측) — 앞 화면의 계산이 서버에 남아 있으면 10초를 넘어 '읽지 못함'이 됐다. 아래 칸들처럼 넉넉히 기다린다.
export function fetchForwardRecordStatus(): Promise<ForwardStatus> {
  return request<ForwardStatus>("GET", "/weekly/forward-record", undefined, 120000);
}

// 계산 약 10초(실측) — 넉넉히 기다리고, 응답을 놓치면 화면이 상태를 다시 읽는다(결과 모름 · S11).
export function postForwardRecord(body: { signal: string; refresh_id: string | null }): Promise<ForwardPostResult> {
  return request<ForwardPostResult>("POST", "/weekly/forward-record", body, 120000);
}
