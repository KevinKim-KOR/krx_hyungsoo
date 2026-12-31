// POC8-10(Q4 · Q5 판정 2026-12-29) — 정한 질문과 붙인 답을 이 탭에 남겨 두고, 한 묶음을 기록으로 보낸다.
// - 정한 질문 · 붙인 답 · 적은 칸은 다른 메뉴에 다녀와도 남는다. 기록을 저장하거나 새로 시작하면 지운다.
// - 답은 그 질문(정한 시각)에만 붙는다 — 새 질문에 앞 질문의 답이 들어가지 않는다.
// - 복사가 늦게 끝나도 그 사이 무엇이든 새로 고르거나 비웠으면 그 질문으로 정하지 않는다(다른 메뉴에 다녀와 카드가 바뀌었어도 같음).
// - 꼭 있어야 하는 것은 AI 답 한 건뿐이다. 최종 선택 · AI 의견 참고 여부 · 이유 · 다음 확인은 비워도 보낸다.
import { ApiRequestError, createDecisionSession } from "@/lib/api";
import { UNRECORDED_DECISION_VERDICT, type CreateDecisionSessionRequest } from "@/lib/api/decisionSessions";
import { GRID_REVIEW_KEY, GRID_REVIEW_SOURCE, GRID_REVIEW_VERSION, HOLD, type AiUse, type GridReviewPack } from "@/lib/api/gridReview";
import { packOf } from "@/lib/gridReview";

const PACK_KEY = "krx_alertor.grid_review.pack.v1";
const ENTRY_KEY = "krx_alertor.grid_review.entry.v1";
const FILTERS = { exclude_inverse: true, exclude_leveraged: true, exclude_synthetic: true, exclude_futures: true };

export interface ReviewEntry {
  gpt: string;
  gemini: string;
  claude: string;
  choice: string | null; // null = 선택 안 함
  ai_use: AiUse | null; // null = 적지 않음
  reason: string;
  next: string;
}
export const EMPTY_ENTRY: ReviewEntry = { gpt: "", gemini: "", claude: "", choice: null, ai_use: null, reason: "", next: "" };

export const answerCount = (e: ReviewEntry): number => [e.gpt, e.gemini, e.claude].filter((x) => x.trim()).length;
export const hasEntry = (e: ReviewEntry): boolean =>
  answerCount(e) > 0 || e.choice !== null || e.ai_use !== null || !!e.reason.trim() || !!e.next.trim();

function drop(key: string): void {
  try {
    window.sessionStorage.removeItem(key);
  } catch {
    // 저장 공간을 쓸 수 없음 — 남은 것도 없다
  }
}
// 저장 공간을 쓸 수 없으면 이 화면에만 남는다 — 화면이 알린다. 앞서 남긴 옛 값은 지운다(다녀왔을 때 옛 답이 지금 답처럼 보이지 않게)
function put(key: string, value: unknown): boolean {
  const text = JSON.stringify(value);
  try {
    window.sessionStorage.setItem(key, text);
    return true;
  } catch {
    if (JSON.stringify(take(key)) === text) return true; // 이미 같은 값이 남아 있음
    drop(key);
    return false;
  }
}
function take(key: string): unknown {
  try {
    return JSON.parse(window.sessionStorage.getItem(key) ?? "null");
  } catch {
    return null;
  }
}

export const keepPack = (p: GridReviewPack): boolean => put(PACK_KEY, p);
export function loadPack(): GridReviewPack | null {
  const p = packOf({ [GRID_REVIEW_KEY]: take(PACK_KEY) });
  return p?.version === GRID_REVIEW_VERSION ? p : null; // 앞선 판의 묶음은 저장할 수 없으니 이어 가지 않는다
}
export const keepEntry = (p: GridReviewPack, e: ReviewEntry): boolean => put(ENTRY_KEY, { ...e, fixed_at: p.fixed_at });
export function loadEntry(p: GridReviewPack): ReviewEntry {
  const x = take(ENTRY_KEY) as (Partial<ReviewEntry> & { fixed_at?: string }) | null;
  if (!x || x.fixed_at !== p.fixed_at) return EMPTY_ENTRY;
  const word = (v: unknown) => (typeof v === "string" ? v : "");
  const choices = [HOLD, ...p.picks.map((r) => r.code)];
  return {
    gpt: word(x.gpt),
    gemini: word(x.gemini),
    claude: word(x.claude),
    choice: typeof x.choice === "string" && choices.includes(x.choice) ? x.choice : null,
    ai_use: x.ai_use === "used" || x.ai_use === "read_only" ? x.ai_use : null,
    reason: word(x.reason),
    next: word(x.next),
  };
}
// fixedAt 을 주면 그 묶음일 때만 지운다(그 사이 새로 정한 묶음은 남김). 브라우저가 보관하지 못한 묶음도 알아본다
export function dropPack(fixedAt?: string): void {
  const live = first?.turn === turn ? first.pack : loadPack();
  if (fixedAt !== undefined && live?.fixed_at !== fixedAt) return;
  touch();
  drop(PACK_KEY);
  drop(ENTRY_KEY);
}

// ── 복사 → 묶음 정하기 ──────────────────────────────────────────────
// 다른 메뉴에 다녀오면 카드는 새로 생기지만 앞 카드에서 누른 복사는 계속 돈다. 그래서 바뀐 횟수 · 먼저 정한 묶음 · 복사 결과를
// 받을 카드를 카드 밖(이 탭에 하나)에 두고, 정한 묶음을 보관하는 일도 여기서만 한다.
export interface CopyEnd {
  state: "kept" | "moved" | "failed"; // 정해짐 · 복사하는 사이 바뀜 · 복사하지 못함
  pack: GridReviewPack | null; // kept 일 때 정해진 묶음
  stored: boolean; // 이 브라우저에 보관됨
}
let turn = 0; // 고른 것 · 조건 · 선택 · 자료가 바뀌거나 묶음을 비운 횟수
let first: { turn: number; pack: GridReviewPack } | null = null; // 이번 차례에 먼저 정한 묶음(연달아 눌러도 그대로)
let card: ((end: CopyEnd) => void) | null = null; // 지금 화면에 있는 카드
let missed: CopyEnd | null = null; // 카드가 없는 사이 끝났는데 보관함만으로는 알 수 없는 복사 — 돌아온 카드가 받는다
let savedTurn = -1; // 기록으로 저장해 끝난 차례
let presses = 0; // 복사를 누른 횟수
let copied = 0; // 복사가 된 것 가운데 가장 나중에 누른 것

export const touch = (): void => {
  turn += 1;
  missed = null;
};
export function settlePack(p: GridReviewPack): CopyEnd {
  if (first?.turn !== turn) first = { turn, pack: p };
  return { state: "kept", pack: first.pack, stored: keepPack(first.pack) };
}
export function onCopyEnd(f: (end: CopyEnd) => void): () => void {
  card = f;
  if (missed) f(missed);
  missed = null;
  return () => {
    if (card === f) card = null;
  };
}
export function copyQuestion(p: GridReviewPack): void {
  const my = turn;
  const press = ++presses;
  const end = (ok: boolean) => {
    if (ok) copied = Math.max(copied, press);
    else if (press < copied) return; // 나중에 누른 복사가 이미 됐다 — 알릴 실패가 아니다
    // 이미 저장한 질문의 복사 — 그 뒤 새로 정한 질문이 없으면 알릴 것이 없다
    if (turn !== my && my === savedTurn && first?.turn !== turn) return;
    const e: CopyEnd = turn !== my ? { state: "moved", pack: null, stored: true } : ok ? settlePack(p) : { state: "failed", pack: null, stored: true };
    if (card) card(e);
    else if (e.state !== "kept" || !e.stored) missed = e; // 보관한 묶음은 돌아온 카드가 보관함에서 읽는다
  };
  try {
    const w = navigator.clipboard?.writeText(p.question);
    if (!w) return end(false);
    w.then(
      () => end(true),
      () => end(false),
    );
  } catch {
    end(false);
  }
}

export function saveRequest(p: GridReviewPack, e: ReviewEntry): CreateDecisionSessionRequest {
  const next = e.next.trim();
  return {
    asof: p.signal,
    source_screen: GRID_REVIEW_SOURCE,
    filters: { ...FILTERS },
    candidate_snapshot: p.picks.map((r) => ({ rank: r.rank, ticker: r.code, name: r.name, one_month_return_pct: r.ret, tags: [] })),
    question_text: p.question,
    gpt_answer_text: e.gpt,
    gemini_answer_text: e.gemini,
    claude_answer_text: e.claude,
    user_memo: e.reason.trim(),
    user_verdict: UNRECORDED_DECISION_VERDICT,
    next_checks: next ? [next] : [],
    linked_market_refresh_id: null,
    data_quality_snapshot: { [GRID_REVIEW_KEY]: { ...p, final: { choice: e.choice, ai_use: e.ai_use } } },
  };
}

export interface SavedReview {
  id: string;
  created_at: string;
}
// 보내는 중인 저장(정한 시각별) — 다른 메뉴에 다녀와 다시 눌러도 한 묶음이 두 번 저장되지 않는다
const running = new Map<string, Promise<SavedReview>>();
export const pendingSave = (p: GridReviewPack): Promise<SavedReview> | null => running.get(p.fixed_at) ?? null;

export function saveReview(p: GridReviewPack, e: ReviewEntry): Promise<SavedReview> {
  const again = pendingSave(p);
  if (again) return again;
  const job = createDecisionSession(saveRequest(p, e))
    .then((r) => {
      const at = turn;
      dropPack(p.fixed_at); // 기록으로 남았으니 이어서 할 질문으로 두지 않는다
      if (turn !== at) savedTurn = at;
      return { id: r.id, created_at: r.created_at };
    })
    .finally(() => running.delete(p.fixed_at));
  running.set(p.fixed_at, job);
  return job;
}

// 서버가 적은 까닭이 있으면 그 글 · 없으면 화면의 공통 오류 글(text)
export function failReason(e: unknown, text: string): string {
  const why = e instanceof ApiRequestError ? (e.body as { detail?: unknown } | null)?.detail : null;
  return typeof why === "string" && why ? why : text;
}

// 저장이 끝나지 않은 까닭(text = 화면의 공통 오류 글) — 답을 받지 못했으면 '못 했다'고 하지 않는다(서버에는 남았을 수 있음 · 같은 내용은 서버가 한 건으로 둠)
export function saveFailure(e: unknown, text: string): string {
  const KEPT = "붙인 답과 적은 내용은 그대로 있습니다";
  if (e instanceof ApiRequestError && e.httpStatus === 0) {
    return `저장됐는지 확인하지 못했습니다(서버의 답을 받지 못함) — [기록 저장]을 다시 눌러 주세요. 이미 저장됐으면 한 건으로 남습니다. ${KEPT}`;
  }
  return `저장하지 못했습니다 — ${failReason(e, text)}. ${KEPT}`;
}
