// POC8-08(PLAN V1 §8 · 판정 2026-12-23) — 「사팔 모의 점검」의 나의 사팔 전략 설정 및 비교(PC 전용).
// GET  /grid-compare/state         = 가격판 · 가능한 구간 · 앞으로 모의 기준 · 보관한 비교 · 계획 목록
// GET  /grid-compare/steps         = 한 설정의 배정표 · 예상 단계표(first 가 있으면 그 전날 종가 · 없으면 앞으로 모의 기준)
// GET  /grid-compare/compare       = 지난 기간 비교(6행 · 차이 · 보조 계산 · 부호 바뀜 · 상세) · ?id= 이면 보관한 비교
// POST /grid-compare/comparisons   = 비교와 선택 보관(모의는 시작하지 않음)
// POST /grid-compare/plans         = 앞으로 모의 시작
// GET  /grid-compare/plan?id=      = 계획 평가 + 보관한 관찰
// POST /grid-compare/observations  = 결과 보관
// 금액 · 비율은 서버가 반올림 전 정확한 글자(문자열)로 준다 — 반올림은 화면 글자 함수(gridCompareText)에서만.
import { request } from "./core";
import type { GridNeededRow } from "./gridPaper";

export type Num = string;
export type Px = number | null; // 원가격 한 칸 — 키움 응답에서 읽지 못한 칸 = null
export type Entry = "open" | "dip";
export type Choice = "A" | "B" | "both_hold" | "undecided";
export type Side = "A" | "B";
export type RowKey = "cash" | "hold" | "a_split" | "a_grid" | "b_split" | "b_grid";
export type RunKey = "a_split" | "a_grid" | "b_split" | "b_grid";
export type AuxKey = "limit" | "buy_first" | "sell_first";

export interface CmpSetting {
  gap_pct: string;
  levels: number;
  first_weight: string;
  entry: Entry;
}

export interface CmpSegment {
  first: string;
  last: string;
  days: number;
  base_day: string;
  base_close: number;
  sources: string[];
  kiwoom: boolean;
  closes: [string, number][]; // 구간 안 날짜별 원종가 — 중간 날부터 비교할 때 그 앞날 종가를 기준으로 보인다
}

export interface CmpBlockedRun {
  from: string;
  to: string;
  days: number;
  status: string;
  why: string;
}

export interface CmpCompItem {
  request_id: string;
  first: string;
  last: string;
  budget: number;
  a: CmpSetting;
  b: CmpSetting;
  choice: Choice;
  choice_text: string;
  reason: string;
  saved_at: string;
  pnl: Record<RowKey, Num>;
  board_id: string;
}

export interface CmpDiffItem {
  field: "budget" | "gap_pct" | "levels" | "first_weight" | "entry";
  before: number | string;
  after: number | string;
}

export interface CmpPlanItem {
  request_id: string;
  budget: number;
  setting: CmpSetting;
  start_day: string;
  start_open_at: string;
  base_day: string;
  base_close: number;
  source: { comparison: string; side: Side; budget: number; setting: CmpSetting } | null;
  diff: CmpDiffItem[];
  choice: string;
  reason: string;
  change_reason: string;
  copied_from: string | null;
  confirmed_at: string;
  saved_at: string;
}

export interface CmpForward {
  base_day: string | null;
  base_close: number | null;
  base_ok: boolean;
  // 직접 확인 = 가격 근거 기록 번호 · 키움 원가격(OCI) = 이력 식별값과 수집 묶음 번호(POC8-09)
  base_evidence: ({ request_id: string } | { source: string; ledger: string; run_id: string }) & { fetched_at: string; ohlc: number[] } | null;
  lookup_close: number | null;
  next_day: string | null;
  next_open_at: string | null;
  blocked: string;
}

// POC8-09(PLAN V1 §7) — 마지막 마감일의 가격 근거 상태와 날짜별 근거(판정은 서버)
export interface CmpPriceValue {
  source: "oci" | "manual" | "official" | "notice" | "fixed"; // notice = 분배락 공시 · fixed = 앞서 보관한 고정 원천
  at: string | null;
  ohlc?: [Px, Px, Px, Px]
  close?: number;
  /** 분배락 여부가 출처끼리 반대일 때만 — 그 출처가 말하는 것(참 = 분배락일) */
  ex?: boolean;
}

/** 분배락일을 무엇으로 정했나 — code 키움 수정구분 · notice 공시 · manual 직접 확인 · guess 추정(확인된 근거 없음) */
export type CmpExBy = "" | "code" | "notice" | "manual" | "guess";

/** 직전 종가와 키움 기준가가 다른 날의 두 숫자(이어지는 날 = null) */
export interface CmpPriceGap {
  prev_day: string;
  prev_close: number;
  base: number;
  close: number;
}

export interface CmpPriceRow {
  day: string;
  status: "ok" | "ex" | "hold" | "need";
  ohlc: [Px, Px, Px, Px] | null;
  source: "oci" | "manual" | "both" | "none";
  why: string;
  by: CmpExBy;
  note: string;
  rights: CmpRights | null;
  /** 받은 거래소 공식 종가 — 서로 다른 값을 모두(받은 순서) · null = 이력을 읽지 못해 받았는지 모름 */
  official: number[] | null;
  /** 공식 종가가 빈 까닭이 '아직 없음'이 아니라 OCI 가 읽지 못했거나 약속과 달라 뺀 것 */
  official_lost?: boolean;
  /** 보이는 종가와 공식 종가가 모두 같은가(견줄 값이 없으면 null) */
  official_same: boolean | null;
  values: CmpPriceValue[];
}

export interface CmpRights {
  ex: boolean;
  source: "notice" | "oci" | "fixed" | "manual";
}

export interface CmpPrice {
  state: "ok" | "waiting" | "review" | "hold" | "failed" | null;
  day: string | null;
  source: "oci" | "manual" | "both" | null;
  why: string;
  by: CmpExBy;
  note: string;
  gap: CmpPriceGap | null;
  /** 응답 사이에 바뀐 것(기준가 · 권리 표시)을 나란히 */
  change: string;
  /** 차이가 있는데 자동으로 정하지 못한 까닭 · 받은 권리 표시(한 줄에 하나) */
  unsure?: string[];
  /** 저장 칸에 넣은 날에 이미 정해진 분배락 여부(반대로 저장하면 보류) */
  rights: CmpRights | null;
  /** 멈춘 이유가 네 가격 · 종가의 차이인가(아니면 분배락 여부 · 기준가) */
  by_price: boolean;
  values: CmpPriceValue[];
  expected_at: string | null;
  due: boolean;
  reason: string;
  reason_from: "oci" | "pull" | "bundle" | "broken" | null;
  /** 받아 둔 근거를 읽지 못할 때 푸는 길 — pull 다시 받기 · next 다음 수집본 · clock 기기 시계 · check 개발자 확인 */
  fix: "" | "pull" | "next" | "clock" | "check";
  last_ok: string | null;
  /** 저장 칸에 넣을 시세 행 — ready 있음 · none 없음 · unread 읽지 못함 · 저장해도 풀리지 않아 뺌(differs 값이 다름 · late 분배락 뒤에 받은 앞 날짜 값 · locked 분배락 여부를 어느 쪽으로 저장해도 반대) */
  save: "none" | "ready" | "unread" | "differs" | "late" | "locked";
  /** 이 기기의 시세를 읽지 못함(행이 없는 것과 다름) */
  rows_error?: boolean;
  differs: string[];
  late: string[];
  locked?: string[];
  past: { day: string; status: string; why: string }[];
  evidence: { id: string | null; made_at: string | null; received_at: string | null };
  rows: CmpPriceRow[];
  /** 받은 키움 원가격 · 공식 종가(날짜별) — 이전 고정 가격 방식의 저장 칸에서 다른 값을 미리 알리는 데만 */
  known: Record<string, { ohlc: [Px, Px, Px, Px][]; closes: number[] }>;
}

export interface CmpUnread {
  file: string;
  why: string;
}

export interface CmpState {
  error?: string;
  input_error?: string;
  now: string;
  ticker: string;
  name: string;
  rule: string;
  board_id: string;
  bundle_running: boolean;
  segments: CmpSegment[];
  blocked: CmpBlockedRun[];
  needed_evidence: string[];
  // [가격 근거 저장] 공통 칸에 넣을 행(기존 사팔 화면과 같은 행 모양 · 장 마감 뒤 받은 행만) — 저장은 기존 경로 그대로
  evidence_rows: { batch: string | null; rows: GridNeededRow[]; error: string | null };
  price?: CmpPrice; // 앞 판 서버에는 없음
  kiwoom: { passed: number; from: string | null; through: string | null; held: Record<string, string>; text: string };
  sources: { name: string; path: string; sha256: string; rows: number }[];
  unread_sources: { what: string; why: string }[];
  forward: CmpForward;
  comparisons: CmpCompItem[];
  plans: CmpPlanItem[];
  observations: number;
  unread: CmpUnread[];
  entries: Record<Entry, string>;
}

export interface CmpStepRow {
  k: number;
  alloc: number;
  buy: Num | null;
  sell: number | null;
  qty: number;
  need: Num | null;
  state: string;
}

export interface CmpSteps {
  error?: string;
  input_error?: string;
  fields?: Record<string, string>;
  blocked?: string;
  base_day?: string | null;
  allocations?: number[];
  unallocated?: number;
  rows?: CmpStepRow[];
  need_total?: Num;
  base_close?: Num;
}

export interface CmpDrawdown {
  pct: Num;
  peak_day: string | null;
  peak_total: Num;
  trough_day: string | null;
  trough_total: Num | null;
  recovered_day: string | null;
  recovery_days: number | null;
  elapsed_days: number | null;
}

export interface CmpRow {
  final_total: Num;
  pnl: Num;
  ret: Num;
  drawdown: CmpDrawdown;
  lowest_pnl: Num;
  underwater_max: number;
  end_recovered: boolean;
  realized: Num;
  unrealized: Num;
  end_cash: Num;
  end_holding: Num;
  avail_empty: Num | null;
  never_bought: number[];
  never_bought_alloc: number | null;
  full_days: number | null;
  full_streak: number | null;
  avg_holding: Num;
  buys: number;
  sells: number;
  rebuys: number;
  unknown_days: number;
  held_end: number | null;
}

export interface CmpFill {
  day: string;
  k: number;
  side: "buy" | "sell";
  qty: number;
  px: Num;
  how: string;
  amount: Num;
  pnl: Num | null;
  rebuy: boolean;
}

export interface CmpNote {
  k: number;
  side: "buy" | "sell";
  kind: string;
  line: number | null;
  need: Num | null;
}

export interface CmpDay {
  day: string;
  ohlc: [Num, Num, Num, Num];
  fill: CmpFill | null;
  notes: CmpNote[];
  cash: Num;
  held: number;
  holding_net: Num;
  total: Num;
  realized: Num;
  unrealized: Num;
  avail_empty: Num;
  buy_line: number | null;
  sell_line: number | null;
}

export interface CmpPair {
  k: number;
  sell_day: string;
  sell_px: Num;
  qty: number;
  rebuy_day: string | null;
  rebuy_px: Num | null;
  rebuy_qty: number | null;
  end_close: Num | null;
}

export interface CmpRunDetail {
  allocations: number[];
  unallocated: number;
  days: CmpDay[];
  fills: CmpFill[];
  pairs: CmpPair[];
  unknown?: string[];
}

export interface CmpFlip {
  kind: "row" | "diff";
  key: string;
  variant: AuxKey;
  main: Num;
  aux: Num;
}

export interface CmpResult {
  rule: string;
  cost: string;
  budget: number;
  first: string;
  last: string;
  trading_days: number;
  base_close: number;
  rows: Record<RowKey, CmpRow>;
  diffs: Record<string, Num>;
  aux: Record<AuxKey, Record<RunKey, { final_total: Num; pnl: Num; unknown_days: number }>>;
  aux_diffs: Record<AuxKey, Record<string, Num>>;
  flips: CmpFlip[];
  detail: Record<RunKey, CmpRunDetail> & { hold: { qty: number; px: Num; cost: Num; cash: Num; totals: Num[] } };
  fingerprint: string;
}

export interface CmpCompare {
  error?: string;
  input_error?: string;
  fields?: Record<string, string>;
  blocked?: string;
  possible?: CmpSegment[];
  needed_evidence?: string[];
  board_id?: string;
  board_now?: string;
  base_day?: string;
  segment?: CmpSegment;
  sources?: string[];
  kiwoom_used?: boolean;
  kiwoom_range?: [string, string] | null;
  a?: CmpSetting;
  b?: CmpSetting;
  result?: CmpResult;
  saved?: CmpCompItem;
}

export interface CmpForwardRow {
  final_total: Num;
  pnl: Num;
  ret: Num;
  drawdown: CmpDrawdown;
  realized: Num;
  unrealized: Num;
  end_cash: Num;
  held_end: number | null;
  avg_holding: Num;
  buys: number;
  sells: number;
  rebuys: number;
}

export interface CmpForwardResult {
  budget: number;
  first: string | null;
  last: string | null;
  trading_days: number;
  base_close: number;
  rows: Record<"cash" | "hold" | "split" | "grid", CmpForwardRow> | null;
  diffs: Record<"grid-split" | "split-hold" | "grid-hold", Num> | null;
  detail: Record<"grid" | "split", CmpRunDetail> | null;
  fingerprint: string;
}

export interface CmpObservation {
  request_id: string;
  end_day: string | null;
  saved_at: string;
  seen_at: string;
  board_id: string;
  stored: CmpForwardResult;
  again: CmpForwardResult | null;
  again_at: string;
  again_why: string;
}

export interface CmpPlanView {
  error?: string;
  input_error?: string;
  plan: CmpPlanItem;
  board_id: string;
  now: string;
  stop: string;
  /** need = 가격 근거 저장으로 풀림 · blocked = 이 계획은 더 평가하지 않음 · schedule = 거래일 확인 필요 */
  stop_kind: "" | "need" | "blocked" | "schedule";
  waiting: boolean;
  waiting_text: string;
  result: CmpForwardResult;
  observations: CmpObservation[];
  unread: CmpUnread[];
}

export type CmpOutcome = "recorded" | "already" | "stale" | "invalid" | "refused" | "error";

export interface CmpPostResult {
  outcome: CmpOutcome;
  code: string;
  message: string;
  request_id: string | null;
  fields?: Record<string, string>;
  state?: CmpState;
}

export interface CmpSettingInput {
  gap_pct: string;
  levels: string;
  first_weight: string;
  entry: Entry | "";
}

export interface CmpCompareInput {
  budget: string;
  first: string;
  last: string;
  a: CmpSettingInput;
  b: CmpSettingInput;
}

function qs(params: Record<string, string | null | undefined>): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== null && v !== undefined && v !== "") sp.set(k, v);
  }
  const s = sp.toString();
  return s ? `?${s}` : "";
}

export function compareQuery(q: CmpCompareInput): Record<string, string> {
  const out: Record<string, string> = { budget: q.budget, first: q.first, last: q.last };
  for (const [side, s] of [["a", q.a], ["b", q.b]] as const) {
    out[`${side}_gap_pct`] = s.gap_pct;
    out[`${side}_levels`] = s.levels;
    out[`${side}_first_weight`] = s.first_weight;
    out[`${side}_entry`] = s.entry;
  }
  return out;
}

export function fetchCmpState(): Promise<CmpState> {
  return request<CmpState>("GET", "/grid-compare/state", undefined, 30000);
}

export function fetchCmpSteps(p: { budget: string; first?: string } & CmpSettingInput): Promise<CmpSteps> {
  return request<CmpSteps>("GET", `/grid-compare/steps${qs({ ...p })}`, undefined, 30000);
}

export function fetchCmpCompare(q: CmpCompareInput): Promise<CmpCompare> {
  return request<CmpCompare>("GET", `/grid-compare/compare${qs(compareQuery(q))}`, undefined, 30000);
}

export function fetchCmpSaved(id: string): Promise<CmpCompare> {
  return request<CmpCompare>("GET", `/grid-compare/compare${qs({ id })}`, undefined, 30000);
}

export function fetchCmpPlan(id: string): Promise<CmpPlanView> {
  return request<CmpPlanView>("GET", `/grid-compare/plan${qs({ id })}`, undefined, 30000);
}

export function postCmpComparison(body: {
  request_id: string;
  budget: string;
  a: CmpSettingInput;
  b: CmpSettingInput;
  first: string;
  last: string;
  choice: Choice;
  reason: string;
  fingerprint: string;
  board_id: string;
}): Promise<CmpPostResult> {
  return request<CmpPostResult>("POST", "/grid-compare/comparisons", body, 30000);
}

export function postCmpPlan(body: {
  request_id: string;
  budget: string;
  setting: CmpSettingInput;
  source: { comparison: string; side: Side } | null;
  change_reason: string;
  copied_from: string | null;
  seen_board: string;
  seen_base_day: string | null;
}): Promise<CmpPostResult> {
  return request<CmpPostResult>("POST", "/grid-compare/plans", body, 30000);
}

export function postCmpObservation(body: {
  request_id: string;
  plan: string;
  end_day: string | null;
  fingerprint: string;
  board_id: string;
  seen_at: string;
}): Promise<CmpPostResult> {
  return request<CmpPostResult>("POST", "/grid-compare/observations", body, 30000);
}
