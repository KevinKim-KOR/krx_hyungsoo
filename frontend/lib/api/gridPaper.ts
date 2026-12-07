// POC7-17(PLAN V2 §0 · §7) — PC 「사팔 모의 점검」(KODEX 200 지정가 분할 사팔 · 일봉 모의).
// GET  /grid-paper/state    = 첫 화면(최근 확인 가격 · 기본 입력 · 사례 · 저장한 계획 · 근거가 필요한 날짜)
// GET  /grid-paper/plan     = 단계표
// GET  /grid-paper/replay   = 일봉 재생(case · plan · 회고 검산)
// POST /grid-paper/plans    = 전향 모의 계획 저장(결과는 outcome 칸 · HTTP 200)
// POST /grid-paper/evidence = 가격 근거 추가(결과는 outcome 칸 · HTTP 200)
import { request } from "./core";

export interface GridRow {
  day: string;
  open: number | null;
  high: number | null;
  low: number | null;
  close: number | null;
  fetched_at: string | null;
}

// 근거가 필요한 날짜 행 — 출처 · 서버 거래일 기준 다음 거래일(저장 묶음 = 이어진 거래일 · 같은 출처)
export interface GridNeededRow extends GridRow {
  source: string;
  next_day: string | null;
}

export interface GridLine {
  k: number;
  buy: number;
  sell: number;
  qty: number;
  need: number;
}

export interface GridPlan {
  base_price: number;
  step_pct: string;
  levels: number;
  budget: number;
  per_level: number;
  need_total: number;
  lines: GridLine[];
}

export interface GridOpen {
  day: string;
  at: string | null;
}

export interface GridCase {
  id: string;
  title: string;
  base_date: string;
  levels: number;
  budget: number;
  end: string;
}

export interface GridStop {
  kind: "progress" | "hold" | "end";
  day: string | null;
  reason: string;
}

export interface GridSavedPlan {
  request_id: string;
  confirmed_at: string | null;
  base_date: string;
  base_price: number;
  base_kind: string;
  step_pct: string;
  levels: number;
  budget: number;
  start_day: string;
  start_open_at: string;
  stop: GridStop;
}

export interface GridEvidenceState {
  records: number;
  bad: { file: string; why: string }[];
  basis_note: string | null;
  ex_through: string | null;
  needed: GridNeededRow[];
  max_rows: number;
}

export interface GridState {
  error?: string;
  input_error?: string;
  now: string;
  bundle_running: boolean;
  batch: string | null;
  batch_kst: string | null;
  latest: (GridRow & { raw: boolean }) | null;
  next_open: GridOpen | null;
  defaults: { base_price: number | null; base_date: string | null; step_pct: string; levels: number; budget: null };
  cases: GridCase[];
  plans: GridSavedPlan[];
  bad_plans: { file: string; why: string }[];
  /** 읽히지만 쓰지 않는 계획(저장 확인이 끝나지 않음 · 적용 시가 전에 저장이 끝나지 않음). */
  evidence: GridEvidenceState;
}

export interface GridPlanView {
  error?: string;
  input_error?: string;
  plan: GridPlan;
  latest: (GridRow & { raw: boolean }) | null;
  batch: string | null;
  next_open: GridOpen | null;
  base_kind: string;
}

export interface GridTranche extends GridLine {
  held: boolean;
  bought_day: string | null;
  px: number | null;
  cost: number | null;
  realized: number;
  trips: number;
  unrealized: number | null;
}

export interface GridFill {
  day: string;
  k: number;
  side: "buy" | "sell";
  order: "pre_open" | "after_open_fill";
  at: "open" | "intraday";
  plan_px: number;
  px: number;
  qty: number;
  amount: number;
  realized: number | null;
}

export interface GridNote {
  day: string;
  k: number;
  kind: "unknown_order" | "price_touch" | "cash_short";
  side: "buy" | "sell";
  price: number;
  at: "open" | "intraday";
}

export interface GridDay {
  day: string;
  open: number;
  high: number;
  low: number;
  close: number;
  held: number;
  realized: number;
  unrealized: number;
  total: number;
  hold_total: number;
  marks: string[];
}

export interface GridSummary {
  realized: number;
  unrealized: number;
  total: number;
  cash: number;
  held: number;
  empty: number;
  sells: number;
  need_empty: number;
  limit: boolean;
  close: number;
  hold: { day: string; px: number; qty: number; total: number };
}

export type GridStatus = "waiting" | "no_days" | "running" | "limit" | "all_sold" | "hold";

export interface GridReplay {
  error?: string;
  input_error?: string;
  kind: "case" | "retro" | "forward";
  title: string;
  case?: string;
  plan_id?: string;
  confirmed_at?: string | null;
  batch: string | null;
  basis: string;
  data: { label: string; fetched_at: string | null };
  base: { date: string; price: number; kind: string; fetched_at: string | null };
  window: { start_day: string; start_open_at: string | null; end: string | null; last_day: string | null };
  plan: GridPlan;
  stop: GridStop & { needed: GridNeededRow[] };
  status: GridStatus;
  summary: GridSummary | null;
  tranches: GridTranche[];
  fills: GridFill[];
  notes: GridNote[];
  unknown_count: number;
  touch_count: number;
  unknown_days: string[];
  days: GridDay[];
  marks: { realized_plus_total_minus: string[]; full_then_down: string[] };
  next: {
    observed: { day: string; close: number; fetched_at: string | null } | null;
    sell: { k: number; price: number; qty: number }[];
    buy: { k: number; price: number; above_close: boolean }[];
    next_open: GridOpen;
  };
}

export type GridOutcome = "recorded" | "already" | "stale" | "invalid" | "refused" | "error";

export interface GridPostResult {
  outcome: GridOutcome;
  code: string;
  message: string;
  request_id: string | null;
  state: GridState;
}

export interface GridPlanInput {
  base_price: string;
  step_pct: string;
  levels: string;
  budget: string;
}

function qs(params: Record<string, string | null | undefined>): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== null && v !== undefined && v !== "") sp.set(k, v);
  }
  const s = sp.toString();
  return s ? `?${s}` : "";
}

export function fetchGridState(): Promise<GridState> {
  return request<GridState>("GET", "/grid-paper/state");
}

export function fetchGridPlan(p: GridPlanInput): Promise<GridPlanView> {
  return request<GridPlanView>("GET", `/grid-paper/plan${qs({ ...p })}`);
}

export function fetchGridReplay(params: Record<string, string | null | undefined>): Promise<GridReplay> {
  return request<GridReplay>("GET", `/grid-paper/replay${qs(params)}`, undefined, 30000);
}

export function postGridPlan(body: GridPlanInput & { request_id: string; batch: string | null }): Promise<GridPostResult> {
  return request<GridPostResult>("POST", "/grid-paper/plans", body, 30000);
}

export function postGridEvidence(body: {
  request_id: string;
  batch: string | null;
  rows: (string | number)[][];
  source: string;
  ex_dates: string[];
  confirm_price: boolean;
  confirm_ex: boolean;
}): Promise<GridPostResult> {
  return request<GridPostResult>("POST", "/grid-paper/evidence", body, 30000);
}
