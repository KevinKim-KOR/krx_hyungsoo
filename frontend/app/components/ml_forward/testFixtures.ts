// POC6-14 — 시험용 가짜 응답(실제 연구 자료 아님 · 앱 코드에서 쓰지 않음).
import type { ForwardActual, ForwardComparisonResponse, ForwardRow } from "@/lib/api";

export const ROW: ForwardRow = {
  ticker: "0015K0",
  name: "TIGER 미국소비트렌드액티브",
  primary: true,
  methods: {
    MEDIAN: { status: "OK", pred_pct: -3.06 },
    RIDGE: { status: "OK", pred_pct: -0.0001 },
    HGB: { status: "ENV_MISMATCH", reason: "scikit-learn 1.9.0 → 1.9.1" },
    MLP_CPU: { status: "OK", pred_pct: -2.27, retried_at: "2026-10-30T03:05:00.000000Z" },
  },
  actual: { state: "NOT_EVALUATED" },
  detail: {
    run_id: "20261030T010545Z_632f4d6c",
    visible_by: "2026-10-30T01:05:48.513143Z",
    write_started_at: "2026-10-30T01:05:48.508783Z",
    model_version: "mv_e926e0661c261324",
    input_cutoff: "2026-10-30T01:05:45.098128Z",
    close_cutoff_at: "2026-10-30T06:30:00.000000Z",
    input: { object: "10b74d9067d3abc", observed_at: "2026-10-30T00:40:12Z", available_at: "2026-10-30T00:47:16Z" },
  },
};

export const DATA: ForwardComparisonResponse = {
  status: "OK",
  label: "연구용 · 운영 미채택",
  cohort: { id: "cohort_v1", size: 24 },
  dates: [
    { D: "2026-10-29", primary_rows: 24 },
    { D: "2026-10-27", primary_rows: 24 },
  ],
  selected_D: "2026-10-29",
  basis: {
    visible_by: { min: "2026-10-30T01:05:48.513143Z", max: "2026-10-30T01:05:48.513143Z" },
    input_cutoff: { min: "2026-10-30T01:05:45.098128Z", max: "2026-10-30T01:05:45.098128Z" },
    close_cutoff_at: { min: "2026-10-30T06:30:00.000000Z", max: "2026-10-30T06:30:00.000000Z" },
    record_runs: ["20261030T010545Z_632f4d6c"],
    model_versions: ["mv_e926e0661c261324"],
    maturity: null,
    unreadable_runs: [],
  },
  rows: [ROW, { ticker: "108450", name: "ACE 삼성그룹섹터가중", primary: false, why: "NO_EVIDENCE" }],
  report: {
    state: "OK",
    selected_D: "INCLUDED",
    id: "20261030T010545Z_632f4d6c",
    generated_at: "2026-10-30T01:05:48.515504Z",
    counts: { primary_records: 72, matured: 0, pending_or_missing: 72, predicted_by_method: { MEDIAN: 72 } },
    predicted_dates: { count: 3, first: "2026-10-22", last: "2026-10-29" },
    matured_dates: { count: 0, first: null, last: null },
    // 06 보고는 비교 세 가지를 늘 함께 쓴다(`report.COMPARISONS` · 조회 모듈 `report_ok` 가 셋 다 요구 · POC6-15 r1)
    comparisons: {
      HGB_vs_MEDIAN_RIDGE: {
        rows: 0,
        dates: 0,
        tickers: 0,
        excluded_rows: 0,
        mae_pp: { MEDIAN: null, RIDGE: null, HGB: null },
        deep: { rows: 0, under_estimate_pp: {} },
      },
      MLP_CPU_vs_MEDIAN_RIDGE: {
        rows: 0,
        dates: 0,
        tickers: 0,
        excluded_rows: 0,
        mae_pp: { MEDIAN: null, RIDGE: null, MLP_CPU: null },
        deep: { rows: 0, under_estimate_pp: {} },
      },
      ALL_FOUR: {
        rows: 0,
        dates: 0,
        tickers: 0,
        excluded_rows: 0,
        mae_pp: { MEDIAN: null },
        deep: { rows: 0, under_estimate_pp: {} },
      },
    },
    newer_unreadable: [],
  },
  other: { unconfirmed_forward_records: 0, diagnostic_entries: 0, supplementary_entries: 0 },
};

// POC7-13 — 기준일 하나의 표(행마다 실제 결과 상태만 다름 · 예측 기록 행). 머리말 · 표 집계 시험용.
export const MATURED = (pct = -2.5): ForwardActual => ({ state: "MATURED", actual_pct: pct, target_end: "2026-11-19" });
export const PENDING: ForwardActual = {
  state: "PENDING_NOT_DUE",
  basis_run: "20261205T010823Z_b7c1daee",
  basis_at: "2026-12-05T01:08:30.364241Z",
};
export const BEFORE: ForwardActual = { state: "NOT_EVALUATED" };
export const UNLINKED: ForwardActual = { state: "CHECK_REQUIRED", reason: "실제 결과의 예측 실행 연결 확인 필요" };

export function dayData(D: string, actuals: ForwardActual[], extra: ForwardRow[] = []): ForwardComparisonResponse {
  const rows: ForwardRow[] = actuals.map((actual, i) => ({
    ...ROW,
    ticker: `T${String(i).padStart(2, "0")}`,
    name: `종목${i}`,
    actual,
  }));
  return { ...DATA, selected_D: D, rows: [...rows, ...extra] };
}
