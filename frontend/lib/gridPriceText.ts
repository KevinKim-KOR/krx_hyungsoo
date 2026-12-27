// POC8-09(PLAN V1 §7 · 판정 §4 · 목업 V1) — 「사팔 모의 점검」 가격 근거 상태 글자.
// - 결론 한 줄 → 멈춘 이유(서로 다른 값을 크게) → 할 일 → 세부(형수님 실화면 의견 2026-12-26). 시작할 수 있는지는 서버가 정한 값(forward.blocked)만 따른다.
// - 받는 시각은 늘 '예상'으로 적는다(시각이 지났다고 시작할 수 있다고 적지 않음).
// - 대조할 시세 행이 있을 때만 [가격 근거 저장]을 안내한다. 보류(값이 서로 다름)는 저장으로 풀리지 않는다.
import type { CmpExBy, CmpForward, CmpPrice, CmpPriceGap, CmpPriceRow, CmpPriceValue, CmpRights, CmpState } from "@/lib/api/gridCompare";
import { md, mdHmKst, wonN } from "@/lib/gridCompareText";

export const PRICE_SOURCE = {
  oci: "키움 원가격(OCI)",
  manual: "직접 확인",
  both: "직접 확인 + 키움 원가격(OCI)",
  official: "거래소 공식 종가",
  notice: "분배락 공시",
  fixed: "앞서 보관한 원가격",
  none: "—",
} as const;
// 분배락일을 무엇으로 정했나(Q7 판정 §3) — 확인한 날과 숫자만으로 추정한 날을 구분
export const EX_TEXT: Record<CmpExBy, string> = {
  code: "분배락 확인 · 키움 근거",
  notice: "분배락 확인 · 공시 근거",
  manual: "분배락 확인 · 직접 확인",
  guess: "권리 변동 추정 · 키움 기준가와 수정비율 일치",
  "": "분배락일",
};
const FIELD = ["시가", "고가", "저가", "종가"];

// ISO 시각 → KST '12/23(수) 08:45'
export function dayHm(iso: string | null | undefined): string {
  if (!iso) return "";
  const t = new Date(iso);
  if (Number.isNaN(t.getTime())) return "";
  const day = new Date(t.getTime() + 9 * 3600 * 1000).toISOString().slice(0, 10);
  return `${md(day)} ${mdHmKst(iso).split(" ")[1]}`;
}

// 글 안의 'YYYY-MM-DD' → '12/23(수)'
export const plainDays = (s: string): string => s.replace(/\d{4}-\d{2}-\d{2}/g, (d) => md(d) || d);

// 받지 못한 이유 — 첫 화면은 앞부분만(코드 · 응답 글은 상세 안)
export function briefReason(s: string): string {
  const head = s.split(" · ")[0].replace(/\(.*$/, "").trim();
  return head ? plainDays(head) : "원인 확인 필요";
}

export const canSave = (p: CmpPrice): boolean => p.save === "ready" && (p.state === "waiting" || p.state === "review" || p.state === "failed");

// 출처끼리 실제로 다른 가격 칸(없으면 빈 목록 — 같은 값을 '다름'으로 보이지 않게)
function diffFields(vs: CmpPriceValue[]): number[] {
  const seen = FIELD.map(() => new Set<number>());
  for (const v of vs) {
    v.ohlc?.forEach((x, i) => (x === null ? null : seen[i].add(x)));
    if (v.close !== undefined) seen[3].add(v.close);
  }
  return seen.flatMap((s, i) => (s.size > 1 ? [i] : []));
}

const exWord = (ex: boolean) => (ex ? "분배락일" : "분배락일 아님");

export interface CauseCell {
  label: string;
  values: string[];
  hint: string;
}

// 분배락일이라는 쪽과 아니라는 쪽 — 같은 말을 하는 출처는 한 칸에 이름을 함께
function rightsCells(vs: CmpPriceValue[]): CauseCell[] {
  const cells: CauseCell[] = [];
  for (const v of vs) {
    if (v.ex === undefined) continue;
    const word = exWord(v.ex);
    const same = cells.find((c) => c.values[0] === word);
    if (same) same.label += ` · ${PRICE_SOURCE[v.source]}`;
    else cells.push({ label: PRICE_SOURCE[v.source], values: [word], hint: "" });
  }
  return cells;
}

// 보류한 날의 서로 다른 값 — 값마다 한 칸(다른 가격만 · 같은 값을 말하는 출처는 한 칸에 이름을 함께).
// 가격이 모두 같으면 서로 반대인 분배락 여부를 같은 방식으로.
export function valueCells(vs: CmpPriceValue[]): CauseCell[] {
  const at = diffFields(vs);
  if (!at.length) return rightsCells(vs);
  const cells: CauseCell[] = [];
  for (const v of vs) {
    const label = PRICE_SOURCE[v.source];
    const values = at.flatMap((i) => {
      const x = v.ohlc ? v.ohlc[i] : i === 3 ? v.close : null;
      return x === null || x === undefined ? [] : [`${FIELD[i]} ${wonN(x)}원`];
    });
    if (!values.length) continue; // 다툰 가격을 말하지 않는 출처(고가만 다른 날의 공식 종가 등)
    const same = cells.find((c) => values.every((x) => c.values.includes(x)));
    if (!same) cells.push({ label, values, hint: v.at ? `${dayHm(v.at)} 받음` : "" });
    else if (!same.label.split(" · ").includes(label)) same.label += ` · ${label}`;
  }
  return cells;
}

// 다른 가격이 한 가지이고 값이 둘일 때만 차이를 적는다
function valueGap(vs: CmpPriceValue[]): string {
  const at = diffFields(vs);
  if (at.length !== 1) return "";
  const got = new Set(vs.flatMap((v) => (v.ohlc ? v.ohlc[at[0]] : at[0] === 3 ? v.close : null) ?? []));
  const [a, b] = [...got];
  return got.size === 2 ? `${wonN(Math.abs(a - b))}원` : "";
}

// 직전 종가 → 기준가 한 줄(정상 · 분배락일에)
function gapLine(p: CmpPrice, g: CmpPriceGap): string {
  const name = p.by && p.by !== "guess" ? "분배락 적용 기준가" : "키움 기준가";
  const d = g.prev_close - g.base;
  return `${md(g.prev_day)} 실제 종가 ${wonN(g.prev_close)}원 → ${md(p.day)} ${name} ${wonN(g.base)}원(${wonN(Math.abs(d))}원 ${d > 0 ? "낮음" : "높음"})`;
}

// 그 날짜들을 직접 저장으로 풀 수 있나 — 저장 칸에 넣을 시세 행이 있을 때만(값이 다르면 넣지 않음 · 행이 없으면 먼저 받기)
export type SaveWay = "save" | "differs" | "late" | "locked" | "unread" | "refresh";

export function saveWay(st: Pick<CmpState, "price" | "evidence_rows">, days: (day: string) => boolean): SaveWay {
  if (!st.price) return "save"; // 가격 근거 상태가 없는 앞 판 서버 — 기존 안내 그대로
  if (st.evidence_rows.rows.some((r) => days(r.day))) return "save";
  if (st.price.differs.some(days)) return "differs";
  if (st.price.late?.some(days)) return "late";
  if (st.price.locked?.some(days)) return "locked";
  return st.price.rows_error ? "unread" : "refresh";
}

export const SAVE_HINT: Record<Exclude<SaveWay, "save">, string> = {
  differs: "이 기기의 시세가 이미 있는 가격 근거와 다르거나 네 가격이 비었거나 서로 맞지 않아 저장 칸에 넣지 않음 · [최신 자료 갱신] 뒤에도 같으면 개발자 확인 필요",
  late: "이 기기의 시세가 분배락 뒤에 받은 앞 날짜 값(조정값일 수 있음)이라 저장 칸에 넣지 않음 · 키움 원가격(OCI)을 받아야 풀림",
  locked: "분배락 여부를 어느 쪽으로 저장해도 이미 받은 근거와 반대라 저장 칸에 넣지 않음 · 개발자 확인 필요",
  unread: "이 기기의 시세를 읽지 못함 · [최신 자료 갱신] 뒤에도 같으면 개발자 확인 필요",
  refresh: "대조할 시세 행이 아직 없음 · 먼저 [최신 자료 갱신]",
};

// 이전 고정 가격 방식의 저장 칸 — 받은 키움 원가격 · 공식 종가와 다른 행은 저장 전에 알린다(그 방식의 저장은 막지 않음 · Q4 (b))
export function knownWarn(r: { day: string; open: number | null; high: number | null; low: number | null; close: number | null }, known: CmpPrice["known"] | undefined): string {
  const k = known?.[r.day];
  if (!k) return "";
  const mine = [r.open, r.high, r.low, r.close];
  if (k.ohlc.some((v) => v.some((x, i) => x !== null && x !== mine[i]))) return "키움 원가격(OCI)과 다름 · 저장하면 개인 모의에서 이 날짜가 보류됨";
  if (k.closes.some((c) => c !== r.close)) return "거래소 공식 종가와 다름 · 저장하면 개인 모의에서 이 날짜가 보류됨";
  return "";
}

function expectLines(p: CmpPrice): string[] {
  const at = `${dayHm(p.expected_at)}쯤`;
  // 가져오기는 됐는데 새 수집본이 아직 없음 — 다시 누르라고 하지 않고 다음 시각을 적는다
  if (p.reason_from === "bundle") return [`가져왔지만 아직 없음 · ${briefReason(p.reason)}`, `다음에 받을 수 있는 시각 · ${at}(예상)`];
  return p.due ? ["받을 수 있는 시각(예상)이 지남 · [최신 자료 갱신]으로 받기", `다음에 받을 수 있는 시각 · ${at}(예상)`] : [`보통 ${at} 받을 수 있음(예상) · 받은 뒤 이 화면에 표시`];
}

// 대조할 시세 행이 있는지 — 있을 때만 직접 확인을 안내
function rowLine(p: CmpPrice, close: number | null): string {
  const d = md(p.day);
  if (p.save === "ready") return `대조할 ${d} 시세 행 · 있음${close === null ? "" : `(조회 종가 ${wonN(close)}원 · 원가격 확인 전)`} → 급하면 [가격 근거 저장]으로 직접 확인`;
  if (p.save === "differs") return `이 기기의 ${d} 시세가 이미 있는 가격 근거와 다르거나 네 가격이 비었거나 서로 맞지 않아 저장 칸에 넣지 않음`;
  if (p.save === "locked") return `${d}은 분배락 여부를 어느 쪽으로 저장해도 이미 받은 근거와 반대라 저장 칸에 넣지 않음 · 개발자 확인 필요`;
  if (p.save === "unread") return `이 기기의 ${d} 시세를 읽지 못함 → 먼저 [최신 자료 갱신]`;
  if (p.save === "late") return `이 기기의 ${d} 시세가 분배락 뒤에 받은 값(조정값일 수 있음)이라 저장 칸에 넣지 않음`;
  return `대조할 ${d} 시세 행 · 아직 없음 → 먼저 [최신 자료 갱신]`;
}

const REVIEW_TODO: Record<CmpPrice["save"], string> = {
  ready: "증권사 앱의 일별 시세와 대조한 뒤 [가격 근거 저장]",
  differs: SAVE_HINT.differs,
  late: SAVE_HINT.late,
  locked: SAVE_HINT.locked,
  unread: SAVE_HINT.unread,
  none: "대조할 시세 행이 아직 없음 → 먼저 [최신 자료 갱신]",
};

// 이미 분배락 여부를 말하는 근거가 있는 날 — 반대로 저장하면 보류로 굳으므로 저장 전에 알린다
function rightsSay(r: CmpRights): string {
  if (r.source === "notice") return "분배락 공시가 있는 날";
  if (r.source === "manual") return r.ex ? "앞서 저장한 기록은 분배락일" : "앞서 저장한 기록은 분배락 없음";
  const who = r.source === "fixed" ? "앞서 보관한 키움 자료" : "키움 자료";
  return r.ex ? `${who}는 분배락일로 보임` : `${who}는 분배락이 없는 날로 보임`;
}

const rightsWay = (r: CmpRights): string =>
  r.ex ? "분배락일로 표시해 저장해야 풀림 · 분배락 없음으로 저장하면 보류" : "분배락 없음으로 저장해야 풀림 · 분배락일로 표시해 저장하면 보류";

function rightsLines(p: CmpPrice): string[] {
  if (!p.rights || p.save !== "ready") return [];
  return [rightsSay(p.rights), rightsWay(p.rights)];
}

// 저장 칸의 '확인할 이유'(한 줄에 하나) — 자동으로 정하지 못한 이유 · 이미 나온 분배락 여부와 어느 쪽으로 저장해야 풀리는지
export function needWhy(r: CmpPriceRow): string {
  return [r.source === "none" ? "" : r.why, ...(r.rights ? [rightsSay(r.rights), rightsWay(r.rights)] : [])].filter(Boolean).join("\n");
}

function fixLine(p: CmpPrice): string {
  if (p.fix === "next") return `다음 OCI 수집본을 받으면 풀림 · ${dayHm(p.expected_at)}쯤(예상) 뒤 [최신 자료 갱신]`;
  if (p.fix === "clock") return "이 기기의 날짜와 시각이 맞는지 확인 · 맞으면 개발자 확인 필요(OCI 시각)";
  if (p.fix === "check") return "개발자 확인 필요";
  return "[최신 자료 갱신]으로 다시 받기";
}

// 멈춘 이유 — 큰 글자 한 줄 · 서로 다른 값 · 왜 문제인지
export interface PriceCause {
  head: string;
  cells: CauseCell[];
  mean: string[]; // 한 줄에 한 가지씩
}

// 기준가는 증권사 화면에 그 이름으로 없을 수 있다 — 어느 두 숫자에서 나왔는지 적어 직접 대조할 수 있게
function baseHint(g: CmpPriceGap): string {
  const diff = g.close - g.base;
  return `그날 종가 ${wonN(g.close)}원에서 전일 대비 ${diff > 0 ? "+" : diff < 0 ? "−" : ""}${wonN(Math.abs(diff))}원을 뺀 값`;
}

export function priceCause(p: CmpPrice): PriceCause | null {
  const g = p.gap;
  const base: CauseCell[] = g
    ? [
        { label: `${md(g.prev_day)} 실제 종가`, values: [`${wonN(g.prev_close)}원`], hint: "바로 앞 거래일의 마지막 가격" },
        { label: `${md(p.day)} 키움 기준가`, values: [`${wonN(g.base)}원`], hint: baseHint(g) },
      ]
    : [];
  if (p.state === "review") {
    if (g && p.why === "직전 종가와 차이")
      return { head: `직전 종가와 키움 기준가가 ${wonN(Math.abs(g.prev_close - g.base))}원 다름`, cells: base, mean: ["보통은 두 값이 같음", ...(p.unsure?.length ? p.unsure : ["자동으로 정하지 못함"])] };
    return { head: p.why, cells: base, mean: ["자동으로 정하지 못함"] };
  }
  if (p.state === "hold") {
    const priced = diffFields(p.values).length > 0;
    // 이유가 가격이 아니면(분배락 여부 · 기준가) 그 이유의 두 쪽만 보이고, 함께 다른 가격은 따로 알린다
    if (priced && !p.by_price) return { head: p.why, cells: rightsCells(p.values), mean: ["이 날짜를 쓰는 계산만 보류", "네 가격 가운데 서로 다른 값도 있음 · 아래 날짜별 표에서 확인"] };
    const cells = valueCells(p.values);
    if (cells.length < 2) return { head: p.why, cells: base, mean: ["이 날짜를 쓰는 계산만 보류"] };
    if (!priced) return { head: p.why, cells, mean: ["이 날짜를 쓰는 계산만 보류", "가격은 같고 분배락 여부만 서로 반대"] };
    const gap = valueGap(p.values);
    // 기준은 거래소 정규장 가격(Q6 판정 §2) — 지금은 종가만 받아 두어 네 가격을 바꿔 쓰지 못한다
    const krx = cells.some((c) => c.label.includes(PRICE_SOURCE.official));
    return {
      head: `${p.why}${gap ? ` · ${gap} 차이` : ""}`,
      cells,
      mean: krx ? ["이 날짜를 쓰는 계산만 보류", "기준은 거래소 정규장 가격", "거래소 값은 종가만 있어 네 가격을 바꿔 쓰지 못함"] : ["이 날짜를 쓰는 계산만 보류", "같아야 하는 값이 다름"],
    };
  }
  if (p.state === "failed")
    return { head: briefReason(p.reason), cells: [], mean: p.reason_from === "broken" ? ["10/28 이후 가격을 쓰지 않음", "저장한 비교와 모의 기록은 그대로"] : ["가격이 틀린 것이 아니라 아직 받지 못함"] };
  return null;
}

export interface PriceText {
  title: string;
  warn: boolean;
  cause: PriceCause | null;
  todo: string;
  lines: string[];
}

export function priceText(p: CmpPrice, f: CmpForward): PriceText {
  const d = md(p.day);
  const cause = priceCause(p);
  const last = p.last_ok ? ` · 마지막 확인 ${md(p.last_ok)}` : "";
  // 직전 종가 · 기준가를 원인 칸에 이미 보인 날은 되풀이하지 않는다
  const inCells = !!cause?.cells.length && !valueCells(p.values).length;
  const note = p.gap ? (inCells ? [] : [gapLine(p, p.gap)]) : p.note ? [p.note] : [];
  switch (p.state) {
    case "ok": {
      const start = f.blocked ? plainDays(f.blocked) : f.next_open_at ? `지금 시작하면 ${dayHm(f.next_open_at)} 시가부터` : "다음 정규장 일정 확인 필요";
      const ex = p.why ? [EX_TEXT[p.by], ...note, "이날 종가는 다음 구간의 기준 가격으로만 쓰고 평가하지 않음"] : [];
      return { title: `${d} 마감 가격 확인 · ${PRICE_SOURCE[p.source ?? "manual"]}`, warn: false, cause, todo: "", lines: [start, ...ex] };
    }
    case "waiting":
      return { title: `${d} 마감 가격 기다리는 중`, warn: false, cause, todo: "", lines: [...expectLines(p), rowLine(p, f.lookup_close), ...rightsLines(p), ...(p.last_ok ? [`마지막 확인 · ${md(p.last_ok)}`] : [])] };
    case "review":
      return { title: `${d} 가격 확인 필요${last}`, warn: true, cause, todo: REVIEW_TODO[p.save], lines: [...note, ...(p.change ? [`바뀐 값 · ${p.change}`] : []), ...rightsLines(p)] };
    case "hold":
      return { title: `${d} 가격 확인 필요${last}`, warn: true, cause, todo: "없음 · 개발자가 원인을 대조해 정정 근거를 남김(직접 저장으로는 풀리지 않음)", lines: note };
    case "failed":
      if (p.reason_from === "broken") return { title: "받아 둔 가격 근거를 읽지 못했습니다", warn: true, cause, todo: fixLine(p), lines: [] };
      return { title: `가격 근거를 받지 못했습니다${last}`, warn: true, cause, todo: `[최신 자료 갱신] 다시(다음에 받을 수 있는 시각 · ${dayHm(p.expected_at)}쯤 · 예상)`, lines: [rowLine(p, f.lookup_close), ...rightsLines(p)] };
    default:
      return { title: "마지막 마감일을 정하지 못함", warn: true, cause: { head: plainDays(f.blocked) || "거래일 · 개장 시각 확인 필요", cells: [], mean: [] }, todo: "", lines: [] };
  }
}

// 앞으로 모의 — 시작할 수 없는 이유(카드와 같은 상태 · 짧게)
export function forwardWhy(p: CmpPrice, f: CmpForward): string[] {
  const d = md(p.day);
  switch (p.state) {
    case "waiting":
      return [
        `${d} 마감 가격을 아직 받지 않음`,
        ...(p.due || p.reason_from === "bundle" ? expectLines(p) : [`${dayHm(p.expected_at)}쯤 받을 수 있음(예상)`]),
        "받은 자료를 확인해야 시작 가능",
        rowLine(p, f.lookup_close),
        ...rightsLines(p),
      ];
    case "review":
      return [
        `${d} · ${priceCause(p)?.head}`,
        ...(p.save !== "ready" ? [p.save === "none" ? `할 일 · ${REVIEW_TODO.none}` : REVIEW_TODO[p.save]] : p.rights ? rightsLines(p) : ["아래에서 대조해 저장하면 이 날짜를 쓸 수 있음"]),
      ];
    case "hold":
      return [`${d} · ${priceCause(p)?.head}`, "원인을 확인할 때까지 보류 · 직접 저장으로는 풀리지 않음"];
    case "failed":
      if (p.reason_from === "broken") return [`받아 둔 가격 근거를 읽지 못함 · ${briefReason(p.reason)}`, `할 일 · ${fixLine(p)}`];
      return [`${d} 마감 가격을 받지 못함 · ${briefReason(p.reason)}`, p.save === "ready" ? "[최신 자료 갱신]을 다시 누르거나 [가격 근거 저장]으로 직접 확인" : "[최신 자료 갱신]을 다시 눌러 받기", ...rightsLines(p)];
    default:
      return [plainDays(f.blocked)];
  }
}

// 지난 날짜 가운데 확인이 남은 날(그날을 지나는 비교 · 모의만 멈춤)
export function pastText(p: CmpPrice): { head: string; items: string[] } | null {
  const n = p.past.length;
  if (!n) return null;
  const some = p.past.slice(-3).map((x) => `${md(x.day)} · ${x.why}`);
  return { head: `확인이 남은 지난 날 ${n}일 · 이 날짜를 지나는 비교와 모의만 멈춤`, items: n > some.length ? [...some, `그 밖 ${n - some.length}일은 아래 표에`] : some };
}

// 상세 표의 '직전 종가 확인' 칸 — 걸린 날은 이유 아래에 다툰 숫자 · 분배락 여부(지난 날도 표에서 두 쪽을 볼 수 있게)
export function rowCheck(r: CmpPriceRow): { text: string; note: string; warn: boolean } {
  if (r.status === "hold") {
    const told = rightsCells(r.values).map((c) => `${c.label} ${c.values[0]}`);
    return { text: `보류 · ${r.why}`, note: told.join(" ↔ ") || r.note, warn: true };
  }
  if (r.status === "need") return r.source === "none" ? { text: "가격 근거 아직 없음", note: "", warn: false } : { text: r.why, note: r.note, warn: true };
  if (r.status === "ex") return { text: EX_TEXT[r.by], note: "", warn: false };
  return { text: r.source === "manual" ? "직접 확인" : "이어짐", note: "", warn: false };
}

// 상세 표의 출처 칸 — 가격이 서로 달라 보류한 날은 어느 출처끼리인지(멈춘 이유 칸과 같은 묶음)
export function rowSource(r: CmpPriceRow): string {
  const names = [...new Set(valueCells(r.values).map((c) => c.label))];
  return names.length > 1 && diffFields(r.values).length ? names.join(" ↔ ") : PRICE_SOURCE[r.source];
}

// 상세 표의 가격 칸 — 보류한 날은 서로 다른 값을 함께
export function rowPrice(r: CmpPriceRow, i: number): string {
  const uniq = [...new Set(r.values.flatMap((v) => v.ohlc?.[i] ?? []))];
  if (uniq.length > 1) return uniq.map((x) => wonN(x)).join(" ↔ ");
  const one = uniq[0] ?? r.ohlc?.[i];
  return one ? wonN(one) : "—";
}

// 상세 표의 거래소 공식 종가 칸 — 서로 다른 값이 왔으면 모두 보인다(마지막 값만 보이면 충돌이 가려짐)
export function rowOfficial(r: CmpPriceRow): string {
  if (!r.official) return "—"; // 이력을 읽지 못한 날은 받았는지 모른다 — '아직 없음'이라고 적지 않는다
  if (!r.official.length) return r.official_lost ? "읽지 못함" : "아직 없음";
  const text = r.official.map((x) => wonN(x)).join(" ↔ ");
  if (r.official.length > 1) return `${text} · 서로 다름`;
  if (r.official_same === null) return text;
  if (r.official_same) return `${text} · 같음`;
  return `${text} · ${rowPrice(r, 3).includes("↔") ? "다른 값 있음" : "다름"}`;
}
