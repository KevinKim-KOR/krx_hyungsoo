// POC7-08(PLAN V1 §3-1 · PLAN 판정 2026-12-01 M5 · M6 · §2-1 · §2-2) — 「이번 주 선별식 비교」 문구 규칙(순수 함수).
// 화면은 서버가 준 값만 쓴다(PLAN D3) — 여기서는 숫자를 고르지 않고 글로만 옮긴다.
import type { CompareOk, CompareRange, CompareRow, MatchView, SavedRecordView } from "@/lib/api/selectionCompare";
import { mdw } from "./ForwardRecordCard";

export const RANGE_LABEL: Record<string, string> = { high: "많이 오른 범위", small: "소폭 오른 범위" };
// M5 — 두 카드의 이름 통일(화면 표기)
export const WAY_NAME: Record<"base" | "exp", string> = { base: "1개월 수익률 순위", exp: "고정 50:50(비교용)" };

const MINUS = "−";

export function pct(x: number | null | undefined, digits = 2): string {
  if (x === null || x === undefined || !Number.isFinite(x)) return "확인 불가";
  const v = x * 100;
  const s = Math.abs(v).toFixed(digits);
  if (Number(s) === 0) return `${s}%`;
  return `${v > 0 ? "+" : MINUS}${s}%`;
}

export function md(d: string | null | undefined): string {
  if (!d) return "확인 불가";
  const [, m, day] = d.split("-").map(Number);
  return m && day ? `${m}/${day}` : d;
}

export function num2(x: number): string {
  return x.toFixed(2);
}

// 잠근 식이 50:50 이면 '고정 50:50', 아니면 그 가중치를 그대로 적는다(이름이 식과 어긋나지 않게)
export function expShort(cmp: CompareOk): string {
  const w = cmp.weights;
  return w.month === 0.5 && w.rank_up === 0.5
    ? "고정 50:50"
    : `잠근 식(월간 × ${w.month} · ${w.k}주 순위 개선 × ${w.rank_up})`;
}

export function rangeTitle(r: string, cmp: CompareOk): { title: string; sub: string } {
  const rg = cmp.ranges[r];
  if (r === "high") {
    // 상위 30에 1개월 0% 이하가 있으면 '많이 오른' 대신 그 정의 그대로(8770 카드와 같은 규칙)
    const title = cmp.high_has_negative ? "1개월 수익률 상위 30" : RANGE_LABEL.high;
    const sub = cmp.high_has_negative
      ? `비교 가능 ${rg.n_comp}개`
      : `1개월 수익률 상위 30 · 비교 가능 ${rg.n_comp}개`;
    return { title, sub };
  }
  const med = cmp.median_positive === null ? "중앙값" : pct(cmp.median_positive).replace("+", "");
  return {
    title: RANGE_LABEL.small,
    sub: `1개월 0% 초과 · ${med} 이하 ${rg.n_range}개 · 비교 가능 ${rg.n_comp}개`,
  };
}

// 판정 §2-2 — '3개 중' 은 두 식이 각 3개를 고른 범위(OK)에서만 · 선정 부족은 기존 계약대로
export function conclusion(rg: CompareRange): string {
  if (rg.status !== "OK") {
    return "선정 부족 — 비교 가능한 ETF 가 3개보다 적어 이번 주는 두 식 모두 고르지 않았습니다";
  }
  const n = rg.n_diff ?? 0;
  if (n === 0) return "두 식이 같은 3개를 골랐습니다";
  if (n === 3) return "두 식이 3개 모두 다르게 골랐습니다";
  return `3개 중 ${n}개를 다르게 골랐습니다`;
}

export function wayTag(row: CompareRow, cmp: CompareOk): string {
  if (row.way === "both") return "두 식 모두";
  return row.way === "base" ? "1개월 수익률 순위만" : `${expShort(cmp)} 만`;
}

// M6 수정 — 근거 = 그 식의 '범위 안' 선정 순위 + 실제 값(0.05 '비슷' 문장 없음)
export function evidence(row: CompareRow, cmp: CompareOk): { main: string; sub: string } {
  const e = expShort(cmp);
  const k = cmp.weights.k;
  if (row.way === "base") {
    return {
      main: `1개월 수익률 ${row.base_rank}위`,
      sub: `${e} 은 ${row.exp_rank}위(합산 ${num2(row.total)})`,
    };
  }
  if (row.way === "exp") {
    return {
      main: `${e} 합산 ${row.exp_rank}위(${num2(row.total)})`,
      sub: `월간 ${num2(row.month)} · ${k}주 순위 개선 ${num2(row.rank_up)} · 1개월 수익률은 ${row.base_rank}위`,
    };
  }
  return {
    main: "두 식 모두 골랐음",
    sub: `1개월 수익률 ${row.base_rank}위 · ${e} 합산 ${row.exp_rank}위(${num2(row.total)})`,
  };
}

// 판정 §2-2 · POC7-05 판정 Q3 — 같은 두 마감일의 전체 순위 · 가격 변화 또는 미확인 사유
export function fourWeek(row: CompareRow): { rank: string; price: string } {
  const then = row.lag_rank === null ? "순위 없음" : `${row.lag_rank}위`;
  return {
    rank: `${then} → ${row.rank}위`,
    price: row.change === null ? `가격 ${row.change_why ?? "확인 불가"}` : `가격 ${pct(row.change)}`,
  };
}

export function monthPeriod(cmp: CompareOk): string {
  return cmp.month?.start && cmp.month?.end ? `${md(cmp.month.start)} ~ ${md(cmp.month.end)}` : "기간 확인 불가";
}

export function lagPeriod(cmp: CompareOk): string {
  return `${md(cmp.lag.date)} → ${md(cmp.signal)}`;
}

export function denominatorLines(cmp: CompareOk, rg: CompareRange): string[] {
  const w = cmp.weights;
  const sum = w.month === 0.5 && w.rank_up === 0.5 ? "둘을 절반씩" : `월간 × ${w.month} + 순위 개선 × ${w.rank_up}`;
  const lagN = cmp.lag.n === null ? "확인 불가" : `${cmp.lag.n}개`;
  return [
    `전체 순위 = 그날 전체 후보 중 1개월 수익률 순위(${md(cmp.lag.date)} ${lagN} · ${md(cmp.signal)} ${cmp.n_pop}개 중).`,
    `이 범위 안 순위 = 비교 가능 ${rg.n_comp}개 안 순위.`,
    `월간 · ${w.k}주 순위 개선 점수 = 이 범위 안에서 0 ~ 1 로 바꾼 값 · 합산 = ${sum}.`,
  ];
}

export function nameOf(code: string, names: Record<string, string>): string {
  return names[code] ?? code;
}

// 판정 §2-1 · M4 — 보관한 값(확정 시각 · 전향/회고 · 범위 × 식 × 3개)
export function savedHead(rec: SavedRecordView): string {
  const open = rec.entry_open_at ? `${mdw(rec.entry_open_at.slice(0, 10))} ${rec.entry_open_at.slice(11, 16)}` : "확인 불가";
  // 서버가 준 확정 시각은 한국 시각(+09:00) ISO — 날짜 · 시각을 그대로 자른다(전향 기록 카드의 마감 표기와 같음)
  const when = rec.confirmed_at ? `${mdw(rec.confirmed_at.slice(0, 10))} ${rec.confirmed_at.slice(11, 16)}` : "확인 불가";
  return rec.kind === "prospective"
    ? `${when} 확정 · 전향(마감 ${open} 전)`
    : `${when} 확정 · 회고(마감 ${open} 뒤 확정 · 전향 아님)`;
}

export function savedPick(codes: string[], names: Record<string, string>): string {
  return codes.length ? codes.map((c) => nameOf(c, names)).join(" · ") : "선정 부족(저장 때 비교 가능 3개 미만)";
}

export function recordLine(rec: SavedRecordView | null): string | null {
  if (!rec) return "이 주 확정 기록: 기준 주를 정하지 못해 확인하지 못했습니다";
  if (rec.state === "none") return "이 주 확정 기록: 아직 없음 — 위 「이번 주 전향 기록」에서 확정합니다";
  if (rec.state === "unsealed") return "이 주 확정 기록: 후보 파일만 있음(확정되지 않아 전향 기록 아님)";
  if (rec.state === "broken") return "이 주 확정 기록을 읽지 못했습니다 — 위 「이번 주 전향 기록」 카드를 보세요";
  return null;
}

// 판정 §2-1 — 수록 후보가 같은지는 후보 집합으로 · 순서만 다르면 구분 · §2-2 — '3개' 는 3개를 고른 칸에서만(선정 부족 따로)
export function matchLines(
  m: MatchView,
  names: Record<string, string>,
): { head: string; lines: string[]; same: boolean } | null {
  if (m.state === "na") return null;
  if (m.state === "skip") return { head: m.why ?? "대조하지 않습니다", lines: [], same: false };
  const few = new Set(m.cells.filter((c) => c.n_saved === 0 && c.n_now === 0).map((c) => c.range));
  const fewLines = [...few].map((r) => `${RANGE_LABEL[r] ?? r} — 확정 때와 현재 모두 선정 부족(비교 가능 3개 미만)`);
  if (m.state === "same") {
    return { head: "현재 계산과 같습니다 — 확정한 후보와 같은 후보 · 같은 순서", lines: fewLines, same: true };
  }
  const named = (xs: string[]) => xs.map((x) => nameOf(x, names)).join(" · ");
  const lines = m.cells
    .filter((c) => c.state !== "same")
    .map((c) => {
      const where = `${RANGE_LABEL[c.range] ?? c.range} · ${WAY_NAME[c.way]}`;
      if (c.state === "order") return `${where} — 같은 ${c.n_saved}개 · 순서만 다름`;
      if (c.n_saved === 0) return `${where} — 확정 때 선정 부족 · 현재 계산은 ${c.n_now}개(${named(c.in)})`;
      if (c.n_now === 0) return `${where} — 현재 계산은 선정 부족 · 확정 때 ${c.n_saved}개(${named(c.out)})`;
      const out = c.out.length ? `빠짐: ${named(c.out)}` : "";
      const inn = c.in.length ? `들어옴: ${named(c.in)}` : "";
      return `${where} — 후보가 다름(${[out, inn].filter(Boolean).join(" · ")})`;
    });
  if (m.state === "order") {
    return { head: "현재 계산과 같은 후보입니다 — 순서만 다른 칸이 있습니다", lines: [...lines, ...fewLines], same: true };
  }
  return { head: "현재 계산과 다릅니다", lines: [...lines, ...fewLines], same: false };
}

export function rangeOrder(cmp: CompareOk): string[] {
  return ["high", "small"].filter((r) => r in cmp.ranges);
}
