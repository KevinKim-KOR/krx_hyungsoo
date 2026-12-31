// POC8-10 시험 값 — 서버가 만든 2026-12-24 기준 응답(tests/fixtures/poc8_10_view.json · 서버 시험이 지금 응답과 같은지 봄).
// 시험 전용(화면에서 쓰지 않음).
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { GRID_REVIEW_VERSION, type GridReviewOk, type GridReviewPack, type MadePack, type PackRequest, type ReviewText } from "@/lib/api/gridReview";

const VIEW = readFileSync(resolve(__dirname, "../../tests/fixtures/poc8_10_view.json"), "utf-8");

export const gridReview = (over: Partial<GridReviewOk> = {}): GridReviewOk => ({ ...(JSON.parse(VIEW) as GridReviewOk), ...over });
const by = (code: string) => gridReview().rows.find((r) => r.code === code)!;
export const KODEX = by("069500");
export const SOL = by("0207G0");
export const CYBER = by("418670");
export const POWER = by("487240");
export const IPO = by("476000");
export const CULTURE = by("0132D0");

// 한 종목의 표 글만 바꾼 응답
export function withText(code: string, text: Partial<ReviewText>): GridReviewOk {
  const d = gridReview();
  return { ...d, rows: d.rows.map((r) => (r.code === code ? { ...r, text: { ...r.text, ...text } } : r)) };
}

// 서버가 만들어 줄 묶음 흉내 — 질문은 무엇으로 만들었는지만 알 수 있는 짧은 글(진짜 글은 tests/test_poc8_10_pack.py 가 봄)
export function madePack(d: GridReviewOk, x: PackRequest): MadePack {
  const { plan, ...kodex } = d.kodex; // 지난 모의 설정은 근거가 아니라 묶음에 넣지 않음
  void plan;
  const picks = x.codes.map((c) => d.rows.find((r) => r.code === c)!);
  const { signal, dates, daily_days, month, n_pop, base, official } = d;
  const range_title = d.range_text[x.range].full;
  const question = [
    `서버가 만든 질문 · 기준 ${signal} · ${range_title}`,
    ...picks.map((r) => `${r.name} ${r.text.ret} ${(r.text.day ?? []).join(" — ")}`),
    `간격 ${x.setting.gap_pct}% · ${x.setting.levels}회차${x.budget_in_question ? ` · 예산 ${x.budget}원` : ""}`,
  ].join("\n");
  return {
    version: GRID_REVIEW_VERSION, signal, dates, daily_days, month, days: d.days.length, range: x.range, range_title, n_pop, base, picks,
    kodex, official, budget: x.budget, setting: x.setting, budget_in_question: x.budget_in_question, question, stamp: `확인 ${question.length}`,
  };
}

// 두 종목을 골라 처음 복사한 묶음
export function fixedPack(codes = ["418670", "487240"], over: Partial<GridReviewPack> = {}, d = gridReview()): GridReviewPack {
  const setting = { gap_pct: "3.00", levels: 5, first_weight: "1.00", entry: "dip" } as const;
  return {
    ...madePack(d, { read_id: d.read_id, range: "high", codes, budget: 1000000, setting, budget_in_question: false }),
    pre: { choice: codes[0], at: "2026-12-29T09:00:00.000Z" },
    fixed_at: "2026-12-29T09:01:00.000Z",
    final: null,
    ...over,
  };
}
