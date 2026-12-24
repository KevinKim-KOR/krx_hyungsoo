// POC8-08(PLAN V1 §6 · 판정 2026-12-23) — 나의 사팔 전략 비교 화면 글자 · 숫자 표시.
// - 서버는 반올림 전 정확한 글자를 준다 · 원 단위 반올림 · 비율 표시는 여기서만.
// - 결론 먼저 · 한 줄에 한 사실(개조식) · 원인 단정 대신 두 차이와 투입 정도를 보인다(판정 §4).
import type {
  AuxKey,
  Choice,
  CmpCompare,
  CmpDay,
  CmpDiffItem,
  CmpFill,
  CmpFlip,
  CmpResult,
  CmpRow,
  CmpSetting,
  CmpSettingInput,
  Entry,
  Num,
  RowKey,
} from "@/lib/api/gridCompare";
import { signedWon, won } from "@/lib/gridPaperText";

export { md, won, signedWon, signClass, mdHmKst } from "@/lib/gridPaperText";

const MINUS = "−";

export const num = (x: Num | number | null | undefined): number | null => {
  if (x === null || x === undefined || x === "") return null;
  const v = typeof x === "number" ? x : Number(x);
  return Number.isFinite(v) ? v : null;
};

export const wonN = (x: Num | number | null | undefined): string => won(num(x));
// 예산 입력 칸 — 숫자만 받고 세 자리 쉼표로 보임(기존 사팔 예산 칸 GridPlanForm 과 같은 규칙).
export const digitsOnly = (s: string): string => s.replace(/\D/g, "");
export function commaInput(s: string): string {
  const d = digitsOnly(s);
  return d ? Number(d).toLocaleString("ko-KR") : "";
}
export const signedN = (x: Num | number | null | undefined): string => signedWon(num(x));

// 비율(0.0131) → '+1.31%' · 0 은 '0.00%'
export function pctSigned(x: Num | number | null | undefined, digits = 2): string {
  const v = num(x);
  if (v === null) return "—";
  const p = Math.round(v * 100 * 10 ** digits) / 10 ** digits;
  if (p === 0) return `${(0).toFixed(digits)}%`;
  return `${p > 0 ? "+" : MINUS}${Math.abs(p).toFixed(digits)}%`;
}

// 비중(0.28) → '28.0%'
export function share(x: Num | number | null | undefined): string {
  const v = num(x);
  if (v === null) return "—";
  return `${(Math.round(v * 1000) / 10).toFixed(1)}%`;
}

// 금액 차이 → 원금 대비 %p
export function pp(diff: Num | number | null | undefined, budget: number): string {
  const v = num(diff);
  if (v === null || !budget) return "—";
  const p = Math.round((v / budget) * 10000) / 100;
  if (p === 0) return "0.00%p";
  return `${p > 0 ? "+" : MINUS}${Math.abs(p).toFixed(2)}%p`;
}

// 'YYYY-MM-DD' → '12/4' (표 · 짧은 줄)
export function mdShort(day: string | null | undefined): string {
  if (!day || !/^\d{4}-\d{2}-\d{2}$/.test(day)) return "";
  const [, m, d] = day.split("-").map(Number);
  return `${m}/${d}`;
}

export function range(a: string | null | undefined, b: string | null | undefined): string {
  return `${mdShort(a)} ~ ${mdShort(b)}`;
}

// '5.00' → '5' · '2.50' → '2.5'
export function trimNum(s: string | number): string {
  const t = String(s);
  return t.includes(".") ? t.replace(/0+$/, "").replace(/\.$/, "") : t;
}

const HANGUL_FIRST = 0xac00;
const HANGUL_LAST = 0xd7a3;

// 받침에 따라 '이' / '가'
export function iGa(word: string): string {
  const c = word.trim().slice(-1).charCodeAt(0);
  if (c < HANGUL_FIRST || c > HANGUL_LAST) return `${word}가`;
  return (c - HANGUL_FIRST) % 28 ? `${word}이` : `${word}가`;
}

// 판정 Q6(2026-12-23) — 칸 이름 = 매매 간격(%) · 최대 보유 회차 · 첫 매수 크기 · 첫 매수 시점
export const ENTRY_TEXT: Record<Entry, string> = { open: "첫날 시가에 바로", dip: "기준가에서 간격만큼 내리면" };

export function settingText(s: CmpSetting | CmpSettingInput): string {
  const entry = s.entry ? ENTRY_TEXT[s.entry as Entry] : "첫 매수 시점 미선택";
  return `매매 간격 ${trimNum(s.gap_pct)}% · 최대 보유 ${s.levels}회 · 첫 매수 ${trimNum(s.first_weight)}배 · ${entry}`;
}

// 회차 배정 미리 보기 — 서버 settings.allocate 와 같은 정수 계산(1호 ⌊C·w/(w+N−1)⌋ · 나머지 ⌊C/(w+N−1)⌋ · N = 1 이면 전액 1호).
// 첫 매수 크기는 소수 둘째 자리까지(서버 규칙) → 100배 한 정수로 나눗셈. 칸이 다 차지 않았거나 규칙 밖이면 null(서버가 칸 오류를 줌).
export interface AllocPreview {
  first: number;
  rest: number;
  levels: number;
  left: number;
}
export function allocPreview(budget: string, s: CmpSettingInput): AllocPreview | null {
  const b = digitsOnly(budget);
  const lv = s.levels.trim();
  const w = s.first_weight.trim();
  if (!b || !/^\d+$/.test(lv) || !/^\d+(\.\d{1,2})?$/.test(w)) return null;
  const n = Number(lv);
  const c = BigInt(b);
  const [ip, fp = ""] = w.split(".");
  const w100 = BigInt(ip) * 100n + BigInt(`${fp}00`.slice(0, 2));
  if (n < 1 || n > 10 || c <= 0n || w100 <= 0n) return null;
  if (n === 1) return { first: Number(c), rest: 0, levels: 1, left: 0 };
  const den = w100 + BigInt(n - 1) * 100n;
  const first = (c * w100) / den;
  const rest = (c * 100n) / den;
  return { first: Number(first), rest: Number(rest), levels: n, left: Number(c - first - rest * BigInt(n - 1)) };
}

export function allocLine(a: AllocPreview): string {
  if (a.levels === 1) return `1호 ${won(a.first)}원(예산 전부)`;
  const tail = a.levels === 2 ? `2호 ${won(a.rest)}원` : `2 ~ ${a.levels}호 각 ${won(a.rest)}원`;
  return `1호 ${won(a.first)}원 · ${tail} · 남는 돈 ${won(a.left)}원(현금)`;
}

export const ROW_ORDER: RowKey[] = ["cash", "hold", "a_split", "a_grid", "b_split", "b_grid"];

export const ROW_LABEL: Record<RowKey, string> = {
  cash: "현금 보유",
  hold: "바로 보유",
  a_split: "A 분할 후 보유",
  a_grid: "A 사팔",
  b_split: "B 분할 후 보유",
  b_grid: "B 사팔",
};

export const AUX_LABEL: Record<AuxKey, string> = {
  limit: "(가) 시가를 넘어도 정한 가격에 체결",
  buy_first: "(나) 같은 날 둘 다 닿으면 매수 먼저",
  sell_first: "(다) 같은 날 둘 다 닿으면 매도 먼저",
};

export const AUX_SHORT: Record<AuxKey, string> = { limit: "보조 계산 (가)", buy_first: "보조 계산 (나)", sell_first: "보조 계산 (다)" };

export const DIFF_LABEL: Record<string, string> = {
  "a_grid-b_grid": "A 사팔 − B 사팔",
  "a_grid-a_split": "A 사팔 − A 분할",
  "b_grid-b_split": "B 사팔 − B 분할",
  "a_grid-hold": "A 사팔 − 바로 보유",
  "b_grid-hold": "B 사팔 − 바로 보유",
  "a_split-hold": "A 분할 − 바로 보유",
  "b_split-hold": "B 분할 − 바로 보유",
};

export const CHOICE_TEXT: Record<Choice, string> = { A: "A", B: "B", both_hold: "둘 다 보류", undecided: "아직 미정" };

export const reasonText = (r: string | null | undefined): string => (r && r.trim() ? r.trim() : "이유 비움");
// 이름표가 붙는 자리 — 비면 '이유 비움' 하나로('이유 이유 비움' 겹침 방지)
export const reasonLabel = (r: string | null | undefined): string => (r && r.trim() ? `이유: ${r.trim()}` : "이유 비움");

export function moneyLine(r: CmpRow): string {
  return `${signedN(r.pnl)}원(${pctSigned(r.ret)})`;
}

export function ddText(r: CmpRow, key: RowKey): string {
  if (key === "cash") return "해당 없음";
  return pctSigned(r.drawdown.pct);
}

export function recoveryText(r: CmpRow, key: RowKey): string {
  if (key === "cash") return "해당 없음";
  const d = r.drawdown;
  if (num(d.pct) === 0) return "낙폭 없음";
  if (d.recovered_day) {
    const tail = r.end_recovered ? "" : " · 끝은 원금 아래";
    return `${mdShort(d.recovered_day)} 회복 · ${d.recovery_days}거래일${tail}`;
  }
  return `미회복 · ${d.elapsed_days ?? 0}거래일 경과`;
}

export function tradesText(r: CmpRow, key: RowKey): string {
  if (key === "cash") return "—";
  const parts = [`매수 ${r.buys}`];
  if (r.sells) parts.push(`매도 ${r.sells}`);
  if (r.rebuys) parts.push(`재매수 ${r.rebuys}`);
  return parts.join(" · ");
}

const RANKED: RowKey[] = ["a_grid", "b_grid", "a_split", "b_split", "hold"];
const NON_CASH: RowKey[] = ["hold", "a_split", "a_grid", "b_split", "b_grid"];

// 결론 한 줄 + 짧은 개조식 요약(판정 Q6 §1) — 사팔을 더한 몫 · 분할 − 바로 보유 · 평균 투자 비중 · 수익과 낙폭이 엇갈리면 각각 앞선 방식
export function conclusion(res: CmpResult): { head: string; bullets: string[] } {
  const rows = res.rows;
  const best = RANKED.reduce((a, b) => ((num(rows[b].pnl) ?? 0) > (num(rows[a].pnl) ?? 0) ? b : a));
  const br = rows[best];
  const bestPnl = num(br.pnl) ?? 0;
  const head =
    bestPnl > 0
      ? `이 기간에는 ${iGa(ROW_LABEL[best])} 가장 많이 남김 · 비용 뺀 손익 ${moneyLine(br)} · 최대낙폭 ${ddText(br, best)}`
      : `이 기간에는 원금보다 남긴 방식이 없음 · 가장 덜 잃은 것은 ${ROW_LABEL[best]} ${moneyLine(br)} · 현금 보유 손익 0원`;
  const d = res.diffs;
  const bullets = [
    `사팔을 더해 달라진 돈(사팔 − 같은 설정 분할) · A ${signedN(d["a_grid-a_split"])}원 · B ${signedN(d["b_grid-b_split"])}원`,
    `분할매수 후 보유 − 바로 보유 · A ${signedN(d["a_split-hold"])}원 · B ${signedN(d["b_split-hold"])}원`,
    `모의 예산 중 평균 투자 비중 · A 사팔 ${share(rows.a_grid.avg_holding)} · B 사팔 ${share(rows.b_grid.avg_holding)} · 바로 보유 ${share(rows.hold.avg_holding)}`,
  ];
  const top = NON_CASH.reduce((a, b) => ((num(rows[b].pnl) ?? 0) > (num(rows[a].pnl) ?? 0) ? b : a));
  const calm = NON_CASH.reduce((a, b) => ((num(rows[b].drawdown.pct) ?? 0) > (num(rows[a].drawdown.pct) ?? 0) ? b : a));
  if (top !== calm) bullets.push(`수익과 낙폭이 엇갈림 · 손익은 ${iGa(ROW_LABEL[top])} 가장 큼 · 최대낙폭은 ${iGa(ROW_LABEL[calm])} 가장 작음`);
  return { head, bullets };
}

// 첫 화면 한 줄(판정 Q6 §1) — 체결 가정에 따라 손익 부호 · 우열이 바뀐 경우만. 전부는 [자세히 보기]
export function flipShort(res: CmpResult): string {
  const f = res.flips;
  if (!f.length) return "";
  return `체결 가정에 따라 바뀜 · ${flipLine(f[0])}${f.length > 1 ? ` 외 ${f.length - 1}건(자세히 보기)` : ""}`;
}

export function flipLine(f: CmpFlip): string {
  const what = f.kind === "row" ? `${ROW_LABEL[f.key as RowKey]}의 순손익` : DIFF_LABEL[f.key] ?? f.key;
  return `${what} ${signedN(f.main)}원 → ${signedN(f.aux)}원 · ${AUX_SHORT[f.variant]}`;
}

export function unknownDays(res: CmpResult): number {
  return Math.max(...(["a_grid", "b_grid", "a_split", "b_split"] as const).map((k) => res.rows[k].unknown_days));
}

export function limitsLine(res: CmpResult): string {
  return `한계 · ${res.trading_days}거래일 · 일봉이라 하루 1건만 체결 · 회고 결과`;
}

export const HOW_TEXT: Record<string, string> = {
  first_open: "첫 시가",
  open_gap: "시가가 정한 가격을 넘어 시가 체결",
  limit: "장중 정한 가격에 닿음",
  limit_from_gap: "보조 (가) 정한 가격 체결",
  both_first: "두 방향 넘은 날 한 건",
};

export function fillSide(f: CmpFill): string {
  if (f.side === "sell") return "매도";
  return f.rebuy ? "다시 매수" : "매수";
}

export const NOTE_TEXT: Record<string, string> = {
  unknown: "두 방향 모두 넘음 · 순서 모름 · 거래 없음",
  touch: "정한 가격과 같은 값만 닿음 · 대기",
  short: "1주 부족 · 주문 없음",
  no_line: "유효한 가격을 만들 수 없음",
};

export function dayNote(d: CmpDay): string {
  if (d.fill) {
    const f = d.fill;
    return `${f.k}호 ${f.qty}주 ${fillSide(f)} ${wonN(f.px)}(${HOW_TEXT[f.how] ?? f.how})`;
  }
  const n = d.notes.find((x) => x.kind !== "wait");
  return n ? `${n.k}호 ${NOTE_TEXT[n.kind] ?? n.kind}` : "";
}

export function diffItemText(d: CmpDiffItem): string {
  const label = { budget: "예산", gap_pct: "매매 간격", levels: "최대 보유 회차", first_weight: "첫 매수 크기", entry: "첫 매수 시점" }[d.field];
  const v = (x: number | string) => {
    if (d.field === "budget") return `${wonN(x)}원`;
    if (d.field === "gap_pct") return `${trimNum(x)}%`;
    if (d.field === "levels") return `${x}회`;
    if (d.field === "first_weight") return `${trimNum(x)}배`;
    return ENTRY_TEXT[x as Entry] ?? String(x);
  };
  return `${label} · ${v(d.before)} → ${v(d.after)}`;
}

// AI 검토용 복사 글 — 개인 비교 · 회고 표시 · 결과 · 차이 · 부호 바뀜 · 한계 · 선택
export function copyText(c: CmpCompare, choice: Choice | "", reason: string): string {
  const r = c.result;
  if (!r || !c.a || !c.b) return "";
  const lines = [
    `[개인 비교 · 회고] KODEX 200 · ${r.first} ~ ${r.last}(${r.trading_days}거래일) · 원금 ${won(r.budget)}원 · 편도 비용 0.2%`,
    `A: ${settingText(c.a)} / B: ${settingText(c.b)}`,
  ];
  for (const k of ["a_grid", "a_split", "b_grid", "b_split", "hold"] as const) {
    lines.push(`- ${ROW_LABEL[k]} ${wonN(r.rows[k].final_total)}원 · ${signedN(r.rows[k].pnl)} · 최대낙폭 ${ddText(r.rows[k], k)}`);
  }
  lines.push(`- 현금 보유 ${won(r.budget)}원 · 순손익 0`);
  lines.push(
    `분할 − 바로 보유: A ${signedN(r.diffs["a_split-hold"])} · B ${signedN(r.diffs["b_split-hold"])} / 사팔 − 같은 분할: A ${signedN(r.diffs["a_grid-a_split"])} · B ${signedN(r.diffs["b_grid-b_split"])}`,
  );
  lines.push(`평균 투자 비중(사팔) A ${share(r.rows.a_grid.avg_holding)} · B ${share(r.rows.b_grid.avg_holding)} · 순서 미확인 ${unknownDays(r)}일`);
  if (r.flips.length) lines.push(`체결 가정에 따라 결과가 바뀜: ${r.flips.map(flipLine).join(" / ")}`);
  if (c.kiwoom_used && c.kiwoom_range) lines.push(`${range(c.kiwoom_range[0], c.kiwoom_range[1])} 키움 원가격 · 기준가 연속 확인 · 이 구간 거래소 OHLC 교차대조 없음`);
  lines.push(`한계: 일봉 하루 1건 · ${r.trading_days}거래일 · 회고 결과`);
  lines.push(`선택: ${choice ? CHOICE_TEXT[choice] : "아직 고르지 않음"} · ${reasonLabel(reason)}`);
  return lines.join("\n");
}
