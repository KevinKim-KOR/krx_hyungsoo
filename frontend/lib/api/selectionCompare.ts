// POC7-08(설계 V1 §2 · PLAN 판정 2026-12-01 §2 · PLAN §3-2) — PC 「주간 ETF 점검」 「이번 주 선별식 비교」.
// GET /weekly/selection-compare = 읽기만 — 조회마다 공통 판정 · 이 주 전향 기록(보관한 값)을 새로 읽고,
// 판정이 OK 일 때만 현재 계산(같은 판이면 서버가 앞 계산을 다시 씀 · 처음 약 10초).
import { request } from "./core";
import type { ForwardGate, ForwardRecordView, ForwardWeek } from "./forwardRecord";

export type CompareWay = "base" | "exp" | "both";

export interface CompareRow {
  code: string;
  name: string | null;
  way: CompareWay | null;
  ret: number; // 1개월 수익률(비율)
  rank: number; // 그날 전체 후보 중 1개월 수익률 순위
  base_rank: number; // 이 범위 비교 가능 안 1개월 수익률 순위
  exp_rank: number; // 이 범위 비교 가능 안 고정 50:50 합산 순위
  month: number; // 월간 점수(이 범위 안 0 ~ 1)
  rank_up: number; // 4주 순위 개선 점수(이 범위 안 0 ~ 1)
  total: number; // 합산
  lag_rank: number | null; // 4주 전 전체 순위
  change: number | null; // 같은 두 마감일 사이 가격 변화(비율)
  change_why: string | null; // 가격 변화 미확인 사유
}

export interface CompareRange {
  status: "OK" | "FEW";
  n_range: number;
  n_comp: number;
  base: string[];
  exp: string[];
  missing: { code: string; name: string | null; why: string }[];
  n_diff: number | null;
  rows: CompareRow[];
  table: CompareRow[];
}

export interface CompareOk {
  state: "ok";
  code: "OK";
  reused: boolean;
  signal: string;
  combo: string;
  weights: { month: number; rank_up: number; k: number };
  month: { start: string | null; end: string | null } | null;
  lag: { k: number; date: string; n: number | null };
  n_pop: number;
  n_positive: number;
  median_positive: number | null;
  high_has_negative: boolean;
  ranges: Record<string, CompareRange>;
}

export interface CompareNotOk {
  state: "blocked" | "error";
  code: string;
  text: string;
  detail: string | null;
}

export type CompareView = CompareOk | CompareNotOk;

export interface MatchCell {
  range: string;
  way: "base" | "exp";
  state: "same" | "order" | "diff";
  out: string[];
  in: string[];
  n_saved: number; // 확정 때 후보 수(0 = 선정 부족)
  n_now: number; // 현재 계산 후보 수(0 = 선정 부족)
}

export interface MatchView {
  // same = 모두 같은 후보 · 같은 순서 · order = 같은 후보(집합) · 순서만 다른 칸 · differ = 후보가 다른 칸이 있음
  state: "same" | "order" | "differ" | "skip" | "na";
  why: string | null;
  cells: MatchCell[];
}

export interface SavedRecordView extends ForwardRecordView {
  lock?: string;
  chosen?: string;
  recipe_sha256?: string;
}

export interface SelectionCompareStatus {
  // 서버가 상태를 만들지 못한 최소 응답이면 그 사유(화면은 조회 실패와 같게)
  status_error: string | null;
  now: string;
  week: ForwardWeek | null;
  gate: ForwardGate | null;
  price_end: string | null;
  bundle_running: boolean;
  record: SavedRecordView | null;
  names: Record<string, string>;
  lock: { id: string; chosen: string } | null;
  compare: CompareView;
  match: MatchView;
}

// 첫 계산 약 10초(실측) — 넉넉히 기다린다. 늦게 온 앞 차례 응답은 화면이 버린다(판정 §2-3).
export function fetchSelectionCompare(): Promise<SelectionCompareStatus> {
  return request<SelectionCompareStatus>("GET", "/weekly/selection-compare", undefined, 120000);
}
