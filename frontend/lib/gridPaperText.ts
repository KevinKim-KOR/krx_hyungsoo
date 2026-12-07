// POC7-17(PLAN V2 §0 C5 · C9 · C10) — 「사팔 모의 점검」 화면 문장 · 숫자 표시.
// - 금액은 서버의 정확한 값을 받아 원 단위 반올림은 표시할 때만(판정 Q6).
// - 결론 먼저: 전체 → 그 이유(확정 이익 · 남은 보유) → 같은 원금 계속 보유와 비교.
import type { GridFill, GridNote, GridReplay, GridStatus, GridSummary } from "@/lib/api/gridPaper";

const WEEK = "일월화수목금토";

export function won(n: number | null | undefined): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return "—";
  return Math.round(n).toLocaleString("ko-KR");
}

export function signedWon(n: number | null | undefined): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return "—";
  const r = Math.round(n);
  if (r === 0) return "0";
  return `${r > 0 ? "+" : "−"}${Math.abs(r).toLocaleString("ko-KR")}`;
}

export function signClass(n: number | null | undefined): string {
  if (n === null || n === undefined) return "";
  const r = Math.round(n);
  return r > 0 ? "tc-up" : r < 0 ? "tc-down" : "";
}

// 'YYYY-MM-DD' → '12/4(금)'
export function md(day: string | null | undefined): string {
  if (!day || !/^\d{4}-\d{2}-\d{2}$/.test(day)) return "";
  const [y, m, d] = day.split("-").map(Number);
  const wd = new Date(Date.UTC(y, m - 1, d)).getUTCDay();
  return `${m}/${d}(${WEEK[wd]})`;
}

// ISO 시각 → KST '12/5 14:41'
export function mdHmKst(iso: string | null | undefined): string {
  if (!iso) return "";
  const t = new Date(iso);
  if (Number.isNaN(t.getTime())) return "";
  const k = new Date(t.getTime() + 9 * 3600 * 1000);
  const hh = String(k.getUTCHours()).padStart(2, "0");
  const mm = String(k.getUTCMinutes()).padStart(2, "0");
  return `${k.getUTCMonth() + 1}/${k.getUTCDate()} ${hh}:${mm}`;
}

export function openLabel(o: { day: string; at: string | null } | null | undefined): string {
  if (!o) return "";
  const hm = o.at ? mdHmKst(o.at).split(" ")[1] : "";
  return `${md(o.day)}${hm ? ` ${hm}` : ""}`;
}

export const KIND_LABEL: Record<GridReplay["kind"], string> = {
  case: "실제 검산 사례",
  retro: "회고 검산",
  forward: "전향 모의",
};

export const STATUS_LABEL: Record<GridStatus, string> = {
  waiting: "시작 대기",
  no_days: "평가한 날 없음",
  running: "진행 중",
  limit: "추가 매수 한도 도달",
  all_sold: "모두 매도",
  hold: "보류",
};

// 결론 한 줄 — '전체 −9,986원 · 12/4(금) 종가 기준'
export function conclusion(r: GridReplay): string {
  const s = r.summary;
  if (!s) {
    if (r.status === "waiting") return `시작 대기 — ${openLabel({ day: r.window.start_day, at: r.window.start_open_at })} 시가부터 적용`;
    if (r.status === "hold") return `보류 — ${r.stop.reason}`;
    return "아직 평가한 날이 없습니다";
  }
  return `전체 ${signedWon(s.total)}원 · ${md(r.window.last_day)} 종가 기준`;
}

function heldKs(r: GridReplay): string {
  return r.tranches
    .filter((t) => t.held)
    .map((t) => t.k)
    .join(" · ");
}

// 그 이유 — 확정 이익과 남은 보유 평가를 같이 읽게
export function reason(r: GridReplay): string | null {
  const s = r.summary;
  if (!s) return null;
  const rz = `팔아서 확정한 이익 ${signedWon(s.realized)}원`;
  if (s.held === 0) return `${rz} · 남은 보유 없음`;
  const ur = `남은 ${s.held}단계 평가손익 ${signedWon(s.unrealized)}원`;
  if (s.realized > 0 && s.unrealized < 0 && s.total < 0) {
    return `${rz}보다 남은 ${s.held}단계 평가손실 ${signedWon(s.unrealized)}원이 큽니다`;
  }
  return `${rz} · ${ur}`;
}

// 같은 원금 계속 보유와 비교 — 부호와 상관없이 '사팔 쪽이 n원 많음 · 적음'
export function holdCompare(s: GridSummary): string {
  const h = s.hold.total;
  const diff = Math.round(s.total) - Math.round(h);
  const head = `같은 원금으로 ${md(s.hold.day)} 시가부터 계속 보유했다면 ${signedWon(h)}원`;
  if (diff === 0) return `${head} — 사팔과 같습니다`;
  return `${head} — 사팔 쪽이 ${won(Math.abs(diff))}원 ${diff > 0 ? "많습니다" : "적습니다"}`;
}

export function stopLine(r: GridReplay): string {
  const last = r.window.last_day ? ` · 마지막 평가 ${md(r.window.last_day)}` : "";
  if (r.stop.kind === "end") return `끝 날짜 ${md(r.stop.day)}까지 평가`;
  if (r.stop.kind === "hold") return `보류: ${r.stop.reason}${last}`;
  return `다음: ${r.stop.reason}${last}`;
}

export function heldLine(r: GridReplay): string {
  const s = r.summary;
  if (!s || s.held === 0) return "보유 없음";
  return `${s.held}단계(${heldKs(r)}차) · 종가 ${won(s.close)}`;
}

export function roomLine(s: GridSummary): { main: string; sub: string } {
  if (s.limit) return { main: "추가 매수 한도 도달", sub: `모든 단계 보유 · 현금 ${won(s.cash)}원` };
  return { main: `빈 ${s.empty}단계`, sub: `예정 자금 ${won(s.need_empty)}원 · 현금 ${won(s.cash)}원` };
}

export function sideLabel(side: "buy" | "sell"): string {
  return side === "buy" ? "매수" : "매도";
}

export function fillWhen(f: GridFill): string {
  const order = f.order === "pre_open" ? "시가 전 주문" : "시가 체결 뒤 주문";
  return `${order} · ${f.at === "open" ? "시가 체결" : "장중 체결"}`;
}

export function noteText(n: GridNote): string {
  const head = `${md(n.day)} ${n.k}차 ${sideLabel(n.side)} ${won(n.price)}원`;
  if (n.kind === "unknown_order") {
    const why = n.side === "sell" ? "산 뒤 같은 날 매도 가격도 지남" : "판 뒤 같은 날 매수 가격도 지남";
    return `${head} — ${why} · 다음 거래일부터 적용`;
  }
  if (n.kind === "price_touch") return `${head} — 가격 도달(같은 값만 확인) · 주문 대기`;
  return `${head} — 현금 부족 · 주문 대기`;
}

export const MARK_TEXT: Record<string, string> = {
  realized_plus_total_minus: "확정 이익 + · 전체 −",
  full_then_down: "모든 단계 보유 · 마지막 매수 가격 아래",
};
