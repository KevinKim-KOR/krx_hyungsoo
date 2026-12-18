// POC8-06 — 「하락장 신규 진입 점검」 응답 칸(서버 `app/drawdown_entry/current.py` · 새 조회 없음).
// 「오늘의 투자 점검」 = 아침 기준 응답(`GET /market/morning-basis`)의 `drawdown_entry` ·
// 「주간 ETF 점검」 = 주간 검토 응답(`GET /weekly/etf-check`)의 `drawdown_entry`. 두 화면은 같은 서버 함수의 같은 칸이다.
// 화면은 글자를 그대로 쓰고 다시 계산하지 않는다(PLAN §6-1).

export type DrawdownStatus = "ok" | "out_of_scope" | "check_required" | "no_research";
export type DrawdownSituation = "weak" | "nonweak" | "out";

export interface DrawdownMl {
  shown: boolean;
  text: string; // 표시 허용이면 'N.N%' · 아니면 '미확인'
  why: string | null; // 미확인 사유
  same?: string; // 같은 확률대 실제 발생(표시 허용일 때만)
}

export interface DrawdownEvent {
  key: "a" | "b" | "both";
  label: string;
  rate: string; // 'N.N% (k/n일)' · 표본 없으면 '—'
  ml: DrawdownMl | null; // 동시 발생 = null(ML 칸 없음)
}

export interface DrawdownLedgerRow {
  key: "lump" | "wait" | "split5" | "split10";
  label: string;
  ret: string;
  mdd: string;
  cash: string;
}

// 서버가 만든 표(칸 글자 그대로 · 칸 안 줄바꿈 = '\n')
export interface DrawdownTable {
  cols: string[];
  rows: string[][];
}

// 카드 첫 화면 구역(설계 AC5 V3 §2) — 굵은 머리 · 이어지는 글 · 줄 · 표 · 주의
export interface DrawdownViewSection {
  key: "market" | "entry" | "method" | "ml";
  head: string;
  text: string;
  lines: string[];
  table: DrawdownTable | null;
  note: string | null;
}

export interface DrawdownEntry {
  status: DrawdownStatus;
  expected_j: string | null;
  j: string | null;
  previous: boolean;
  reason: string | null;
  basis_note: string | null;
  situation: DrawdownSituation | null;
  situation_text?: string | null;
  market?: {
    h60_text: string;
    r5_text: string;
    r20_text: string;
    h60_day: string;
    k5_day: string;
    k20_day: string | null;
  } | null;
  research: { run: string; train_end: string; verified_at: string | null } | null;
  research_reason?: string | null;
  flip?: string | null;
  fingerprint: string;
  sample?: { days: number; clusters: number };
  events?: DrawdownEvent[];
  ml_note?: string | null;
  ledger?: {
    days: number;
    clusters: number;
    rows: DrawdownLedgerRow[];
    text: string;
    split_gap: string | null;
  } | null;
  shares?: { status: "ok" | "check_required"; text: string; through: string | null };
  detail?: { title: string; lines: string[] }[];
  view?: DrawdownViewSection[]; // 시장 값이 있을 때만(연구 값이 없으면 현재 시장만)
  horizon?: { id: string | null; reason: string | null }; // 5 · 10 · 15거래일 보완 집계(없으면 그 칸만 확인 필요)
  horizon_detail?: { title: string; lines: string[]; table: DrawdownTable }[];
}

// 「오늘의 투자 점검」 복사 대조(판정 Q6) — 화면이 보인 하락 점검 기준일 · 근거 지문(`copyCheck` 의 기준 항목 2개).
export function drawdownBasis(m: { drawdown_entry?: DrawdownEntry | null } | null | undefined): {
  drawdownJ: string | null;
  drawdownFingerprint: string | null;
} {
  const e = m?.drawdown_entry;
  return { drawdownJ: e?.j ?? null, drawdownFingerprint: e?.fingerprint ?? null };
}
