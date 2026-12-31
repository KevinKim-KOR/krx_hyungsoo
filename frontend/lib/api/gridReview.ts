// POC8-10(설계 V1 · PLAN 판정 2026-12-29) — 「주간 ETF 점검」의 「사팔 검토 후보 고르기」(PC 전용 · 읽기).
// GET /weekly/grid-review         = 두 범위 후보 · KODEX 200 · 주 마감 흐름 · 가격 근거([후보 고르기 시작]을 눌렀을 때만)
// POST /weekly/grid-review/pack   = 화면이 보고 있는 자료와 고른 것 · 내 조건으로 만든 한 묶음(근거 · 질문 · 확인 표시)
// GET /weekly/grid-review/records = 이 출처로 저장한 최근 기록 한 건의 요약
// 표 글과 질문은 서버가 만든다 — 화면은 받은 그대로 그리고 복사하고 저장한다(저장할 때 서버가 확인 표시로 그대로인지 봄).
// 저장은 기존 POST /decision/sessions(출처 weekly_grid_review · 보내는 곳 = lib/gridReviewSave.ts).
import { request } from "./core";
import type { CmpExBy, CmpSetting } from "./gridCompare";

export const GRID_REVIEW_SOURCE = "weekly_grid_review";
export const GRID_REVIEW_KEY = "grid_review"; // data_quality_snapshot 안의 이름
export const GRID_REVIEW_VERSION = "poc8_10_review_v3"; // 서버가 만들고 확인 표시를 붙임
export const GRID_REVIEW_OLD = ["poc8_10_review_v1", "poc8_10_review_v2"]; // 앞선 판 — 다시 열기만(표 글은 서버가 붙여 줌)
export const HOLD = "hold"; // 모두 보류

export type FlowState = "no_drop" | "last" | "full" | "part" | "flat" | "unknown";
export type RangeKey = "high" | "small";

export interface ReviewFlow {
  state: FlowState;
  from: string | null;
  to: string | null;
  drop: number | null; // % · 반올림 전
  after: number | null; // % · 볼 다음 주가 없으면 null(0 으로 채우지 않음)
  missing: string[];
  why: string;
}

// 한 종목의 표 글(서버 app/weekly_grid_review_text.py)
export interface ReviewText {
  ret: string; // 1개월 수익률
  drop: string | null; // 가장 크게 내린 폭(부호 없이)
  flow: string[]; // 가장 크게 내린 주와 그 뒤
  differ: string | null; // 저장 시세와 거래소 종가가 다른 날이 있을 때만
  day: string[] | null; // 가장 큰 하루 하락 · null = 담지 않던 때의 기록
  day_prices: string | null; // 그 두 날의 저장 종가
  official: string[]; // 비교 기간의 거래소 종가
  week: string[]; // 다섯 주 마감 날의 대조
  weeks: [string, string | null][]; // 주 마감 가격 · 앞 주보다 달라진 폭
}

// 거래소 종가 수집본 — unread_runs = 읽지 못해 빠진 값이 있을 수 있는 묶음 수
export interface OfficialSource {
  error: string | null;
  last_day: string | null;
  received_at: string | null;
  unread_runs: number;
  text: string | null; // 읽지 못한 묶음이 있으면 알리는 줄
}

export interface ReviewRow {
  code: string;
  name: string;
  rank: number;
  ret: number; // 1개월 수익률 %
  flow: ReviewFlow;
  text: ReviewText;
  // 그 밖에 종가 · 하루 하락 · 거래소 종가 대조 값도 함께 온다(화면은 쓰지 않고 그대로 저장)
}

export interface KodexEvidence {
  error: string | null;
  // 아래는 error 가 없을 때만
  need?: number;
  ok?: number;
  ex?: { day: string; by: CmpExBy }[]; // 분배락일과 무엇으로 정했나(guess = 추정)
  stuck?: { day: string; why: string }[];
  text: { ok: boolean; head: string; lines: string[]; span: string | null };
}

export interface KodexStatus extends KodexEvidence {
  plan?: { start_day: string; budget: number; setting: CmpSetting } | null;
}

export interface GridReviewOk {
  now: string;
  read_id: string; // 이 응답 — 묶음을 만들 때 어느 자료를 보고 있는지 알린다
  state: "ok";
  code: string;
  signal: string;
  dates: string[];
  daily_days: string[]; // 하루 하락을 보는 거래일(첫 주 마감일 ~ 기준일)
  month: { start: string; end: string };
  days: string[];
  n_pop: number;
  ranges: Record<RangeKey, string[]>;
  range_text: Record<RangeKey, { title: string; sub: string; full: string }>;
  base: ReviewRow;
  rows: ReviewRow[];
  official: OfficialSource;
  kodex: KodexStatus;
}

export interface GridReviewStop {
  now: string;
  state: "blocked" | "error";
  code: string;
  text: string;
  detail: string | null;
}

export type GridReviewResponse = GridReviewOk | GridReviewStop;

export interface GridReviewLast {
  error: string | null;
  last: { id: string; created_at: string; asof: string; target_label: string | null; summary: string } | null;
}

export type AiUse = "used" | "read_only";

// 서버가 만든 한 묶음 — 근거 · 조건 · 질문. 받은 그대로 둔다(한 칸이라도 바뀌면 저장되지 않음)
export interface MadePack {
  version: string;
  signal: string;
  dates: string[];
  daily_days?: string[]; // 앞선 판 기록에는 없다
  month: { start: string; end: string };
  days: number;
  range: RangeKey;
  range_title: string;
  n_pop: number;
  base: ReviewRow;
  picks: ReviewRow[];
  kodex: KodexEvidence;
  official: OfficialSource;
  budget: number;
  setting: CmpSetting;
  budget_in_question: boolean;
  question: string;
  stamp?: string; // 확인 표시 · 앞선 판 기록에는 없다
}

// 처음 복사한 때의 한 묶음 = 서버가 만든 것 + 내가 고르고 정한 것. 저장 · 다시 열기가 이 값만 쓴다.
export interface GridReviewPack extends MadePack {
  pre: { choice: string; at: string };
  fixed_at: string;
  // 저장할 때 채움 · choice null = 선택 안 함('모두 보류'와 다름) · ai_use null = 적지 않음
  final: { choice: string | null; ai_use: AiUse | null } | null;
}

// 같은 자료면 다시 계산하지 않지만 자료 확인에 몇 초가 걸린다 — 비교 조회와 같은 제한.
export function fetchGridReview(): Promise<GridReviewResponse> {
  return request<GridReviewResponse>("GET", "/weekly/grid-review", undefined, 120000);
}

export interface PackRequest {
  read_id: string;
  range: RangeKey;
  codes: string[];
  budget: number;
  setting: CmpSetting;
  budget_in_question: boolean;
}

export function fetchGridReviewPack(x: PackRequest): Promise<MadePack> {
  return request<MadePack>("POST", "/weekly/grid-review/pack", x);
}

export function fetchGridReviewLast(): Promise<GridReviewLast> {
  return request<GridReviewLast>("GET", "/weekly/grid-review/records");
}
