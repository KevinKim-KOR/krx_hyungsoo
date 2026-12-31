// POC8-10(PLAN V1 §3 ~ §5 · 판정 §1 ~ §3 · Q4 ~ Q6 판정) — 「사팔 검토 후보 고르기」 조건 읽기 · 묶음 견주기.
// - 표 글과 AI 질문은 서버가 만든다(app/weekly_grid_review_text.py). 여기서 다시 만들지 않는다.
// - 내 간격과의 크기 비교만 여기서 한다 — 넣는 대로 보이는 '자세히' 한 칸이고 질문 · 순위 · 기록에 쓰지 않는다(판정 §2).
import type { CmpSetting, CmpSettingInput } from "@/lib/api/gridCompare";
import {
  GRID_REVIEW_KEY,
  GRID_REVIEW_OLD,
  GRID_REVIEW_VERSION,
  HOLD,
  type AiUse,
  type GridReviewOk,
  type GridReviewPack,
  type RangeKey,
  type ReviewRow,
} from "@/lib/api/gridReview";
import { ENTRY_TEXT, digitsOnly, mdShort, trimNum } from "@/lib/gridCompareText";

export const PRICE_NOTE = "주 마감 가격 참고";
const BUDGET_MAX = 10_000_000_000; // 서버 grid_paper.plan.BUDGET_MAX 와 같은 값

export const period = (a: string, b: string): string => `${mdShort(a)} ~ ${mdShort(b)}`;
export const arrow = (a: string, b: string): string => `${mdShort(a)} → ${mdShort(b)}`;

// '자세히'의 내 간격과의 크기 비교 — 서버 값끼리 견주고 화면 반올림으로 견주지 않는다.
export function gapLines({ flow, text }: ReviewRow, gap: string): string[] {
  if (flow.drop === null) return flow.state === "no_drop" ? text.flow : ["확인 불가"];
  const wide = -flow.drop - Number(gap);
  const how = Math.abs(wide) < 1e-9 ? "와 같음" : wide > 0 ? "보다 큼" : "보다 작음";
  return [`가장 크게 내린 폭 ${text.drop}`, `내 간격 ${trimNum(gap)}%${how}`];
}

// 저장 시세에도 시가 · 고가 · 저가가 있지만 조정될 수 있는 값이라 원가격 근거가 아니다
export const MISSING_OHLC = "원가격 시가 · 고가 · 저가, 분배락 근거";

// ── 내 조건(입력 → 서버와 같은 표기) ───────────────────────────────

export type SettingErrors = Partial<Record<"budget" | keyof CmpSettingInput, string>>;

function two(raw: string, over: string, max?: number): { v: string | null; err: string | null } {
  const t = raw.trim();
  if (!t) return { v: null, err: "값을 넣어 주세요" };
  if (t.length > 16 || !/^\d+(\.\d+)?$/.test(t)) return { v: null, err: "숫자로 넣어 주세요" };
  if (!/^\d+(\.\d{1,2})?$/.test(t)) return { v: null, err: "소수 둘째 자리까지만" };
  const n = Number(t);
  if (!(n > 0) || (max !== undefined && n >= max)) return { v: null, err: over };
  const v = n.toFixed(2);
  return v.length > 16 ? { v: null, err: "너무 큰 값입니다" } : { v, err: null };
}

// 넣는 대로 잘못된 칸을 알리려고 먼저 읽는다 — 묶음에 들어가는 값은 서버가 정한다(grid_compare.settings)
export function readSetting(budget: string, s: CmpSettingInput): { budget: number; setting: CmpSetting } | { errors: SettingErrors } {
  const errors: SettingErrors = {};
  const money = Number(digitsOnly(budget));
  if (!digitsOnly(budget)) errors.budget = "값을 넣어 주세요";
  else if (!(money > 0)) errors.budget = "0보다 크게 넣어 주세요";
  else if (money > BUDGET_MAX) errors.budget = "100억 원 이하로 넣어 주세요";
  const gap = two(s.gap_pct, "0보다 크고 100보다 작게", 100);
  if (gap.err) errors.gap_pct = gap.err;
  const weight = two(s.first_weight, "0보다 크게 넣어 주세요");
  if (weight.err) errors.first_weight = weight.err;
  const lv = s.levels.trim();
  if (!lv) errors.levels = "값을 넣어 주세요";
  else if (!/^\d{1,2}$/.test(lv) || Number(lv) < 1 || Number(lv) > 10) errors.levels = "1 ~ 10";
  if (!s.entry) errors.entry = "골라 주세요";
  if (Object.keys(errors).length || !s.entry) return { errors };
  return { budget: money, setting: { gap_pct: gap.v as string, levels: Number(lv), first_weight: weight.v as string, entry: s.entry } };
}

const FIELD_TEXT = [
  ["budget", "예산"],
  ["gap_pct", "매매 간격"],
  ["levels", "최대 보유 회차"],
  ["first_weight", "첫 매수 크기"],
  ["entry", "첫 매수 시점"],
] as const;

// 내 조건에서 비었거나 잘못 넣은 칸의 이름(화면 순서)
export function missingFields(errors: SettingErrors): string[] {
  return FIELD_TEXT.filter(([k]) => errors[k]).map(([, name]) => name);
}

export function settingLine(s: CmpSetting): string {
  return `매매 간격 ${trimNum(s.gap_pct)}% · 최대 보유 ${s.levels}회차 · 첫 매수 ${trimNum(s.first_weight)}배 · ${ENTRY_TEXT[s.entry]}`;
}

// ── 한 묶음 ─────────────────────────────────────────────────

// 화면과 질문에 보이는 것이 바뀌었는지(받은 시각과 비교 기간 뒤로 늘어난 구간만 달라진 것은 바뀐 것이 아님)
type Shown = Pick<GridReviewPack, "signal" | "month" | "dates" | "daily_days" | "base" | "kodex" | "official">;
function shownKey(d: Shown, days: number, title: string, picks: (ReviewRow | null)[]): string {
  const k = d.kodex;
  return JSON.stringify([
    d.signal, d.month, d.dates, d.daily_days, days, title, d.base, picks,
    k.error, k.need, k.ok, k.ex, k.stuck, d.official.error, d.official.unread_runs,
  ]);
}
// 범위에서 빠진 후보는 null — 정한 묶음(모두 범위 안)과 늘 다르다
export function evidenceKey(d: GridReviewOk, codes: string[], range: RangeKey): string {
  const picks = codes.map((c) => (d.ranges[range].includes(c) ? (d.rows.find((r) => r.code === c) ?? null) : null));
  return shownKey(d, d.days.length, d.range_text[range].full, picks);
}
export const packKey = (p: GridReviewPack): string => shownKey(p, p.days, p.range_title, p.picks);

// 저장 기록에서 묶음 꺼내기 — 그릴 수 없는 모양이면 null(지금 자료로 채우지 않음)
export function packOf(snapshot: Record<string, unknown> | null | undefined): GridReviewPack | null {
  const p = snapshot?.[GRID_REVIEW_KEY] as GridReviewPack | undefined;
  const ok =
    !!p &&
    [GRID_REVIEW_VERSION, ...GRID_REVIEW_OLD].includes(p.version) &&
    Array.isArray(p.dates) &&
    Array.isArray(p.picks) &&
    p.picks.length > 0 &&
    [p.base, ...p.picks].every((r) => !!r?.text && !!r.flow) &&
    !!p.kodex?.text &&
    !!p.official &&
    !!p.month &&
    !!p.setting &&
    !!p.pre;
  return ok ? p : null;
}

export const NO_CHOICE = "선택 안 함"; // 최종 선택을 남기지 않음('모두 보류'는 직접 고른 결정)
export const NOT_WRITTEN = "적지 않음";
export function choiceText(p: GridReviewPack, choice: string | null): string {
  if (choice === null) return NO_CHOICE;
  if (choice === HOLD) return "모두 보류";
  return p.picks.find((r) => r.code === choice)?.name ?? `${choice}(확인 필요)`;
}

const AI_USE_TEXT: Record<AiUse, string> = { used: "참고해서 정함", read_only: "읽었지만 참고하지 않음" };
export const aiUseText = (u: AiUse | null): string => (u ? AI_USE_TEXT[u] : NOT_WRITTEN);
export const orBlank = (s: string): string => s.trim() || NOT_WRITTEN;
