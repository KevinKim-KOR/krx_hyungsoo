// POC8-10(PLAN V1 §5 · 판정 §3 · Q4 ~ Q6 판정) — 「AI 투자 세션」 목록과 '당시 검토' 다시 열기.
// 저장은 「주간 ETF 점검」 카드에서 한다(today/GridReviewCard.test.tsx) — 여기서는 저장한 값만으로 그리는지 본다.
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { CreateDecisionSessionRequest } from "@/lib/api/decisionSessions";
import type { ReviewRow } from "@/lib/api/gridReview";
import { presetOpenRecord, takeOpenRecord } from "@/lib/detailNav";
import { EMPTY_ENTRY, saveRequest, type ReviewEntry } from "@/lib/gridReviewSave";
import { fixedPack } from "@/lib/gridReviewTestFixtures";

const list = vi.fn();
const detail = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  fetchDecisionSessions: (...a: unknown[]) => list(...a),
  fetchDecisionSession: (...a: unknown[]) => detail(...a),
}));

import AISessionsView from "../AISessionsView";

const pack = fixedPack(["0207G0", "487240"]);
const ID = "decision_1";
const AT = "2026-12-29T18:05:00+09:00";
const FULL: ReviewEntry = { ...EMPTY_ENTRY, gpt: "제안: 0207G0", choice: "hold", ai_use: "read_only", reason: "원가격이 아직 없음", next: "12/30 주 마감값" };
// 하루 하락 칸이 없던 때 저장한 기록 — 서버가 저장한 값으로 표 글을 붙여 준 모양
const flow = (r: ReviewRow) => r.text.flow.map((t) => (t === "주 마감 기준 내린 주 없음" ? "내린 주 없음" : t));
const bare = (r: ReviewRow) => ({ ...r, text: { ...r.text, flow: flow(r), day: null, day_prices: null } });
const OLD = { ...pack, daily_days: undefined, version: "poc8_10_review_v1", base: bare(pack.base), picks: pack.picks.map(bare), question: "당시 질문 — 내린 주 없음" };

function stored(req: CreateDecisionSessionRequest, label = "모두 보류", summary = "원가격이 아직 없음") {
  const has = { has_gpt_answer: true, has_gemini_answer: false, has_claude_answer: false };
  const { asof, source_screen, user_verdict } = req;
  list.mockResolvedValue({ records: [{ id: ID, created_at: AT, asof, source_screen, user_verdict, summary, candidate_count: 2, target_label: label, ...has }] });
  detail.mockResolvedValue({ status: "ok", record: { ...JSON.parse(JSON.stringify(req)), id: ID, created_at: AT } });
}
async function open() {
  presetOpenRecord(ID);
  render(<AISessionsView />);
  return screen.findByTestId("gr-detail");
}
const facts = (d: HTMLElement) => Object.fromEntries(Array.from(d.querySelectorAll(".gr-kv > div")).map((x) => [x.children[0].textContent, x.children[1].textContent]));

beforeEach(() => {
  vi.clearAllMocks();
  window.sessionStorage.clear();
  takeOpenRecord();
  (Element.prototype as unknown as { scrollIntoView: unknown }).scrollIntoView = vi.fn();
});

describe("당시 검토", () => {
  it("적은 기록 — 저장한 값 그대로 · 하루 하락도 당시 값", async () => {
    stored(saveRequest(pack, FULL));
    const d = await open();
    for (const t of ["모두 보류하기로 함 · 기준일 12/24(목)", "12/4 → 12/11 −4.18%", "82,330", "사팔 성과 미확인", "제안: 0207G0"]) expect(d.textContent).toContain(t);
    expect(facts(d)).toMatchObject({
      "AI 보기 전 선택": "SOL 우주항공밸류체인 · 12/29 18:00에 고름",
      "최종 선택": "모두 보류",
      "AI 의견": "읽었지만 참고하지 않음",
      이유: "원가격이 아직 없음",
      "다음 확인": "12/30 주 마감값",
    });
    expect(screen.getByTestId("gr-day").textContent).toContain("12/3 → 12/4 −10.29% · 저장 종가 기준");
    expect(d.textContent).toContain("주 마감 기준 내린 주 없음");
    expect(d.querySelector(".gr-pre")?.textContent).toBe(pack.question);
    expect(screen.getByText("요약 칸에 표시")).toBeTruthy(); // 목록의 판정 칸
    expect(screen.getByText("[모두 보류]")).toBeTruthy();
  });

  it("네 칸을 비운 기록 — '선택 안 함'은 '모두 보류'와 다르게 · 나머지는 '적지 않음' · AI 답은 답 칸에", async () => {
    stored(saveRequest(pack, { ...EMPTY_ENTRY, claude: "제안: 모두 보류" }), "선택 안 함", "이유 적지 않음");
    const d = await open();
    expect(d.querySelector(".gc-strong")?.textContent).toBe("선택 안 함 — 최종 선택을 아직 남기지 않은 기록 · 기준일 12/24(목)");
    expect(d.textContent).not.toContain("모두 보류하기로 함");
    expect(facts(d)).toMatchObject({ "최종 선택": "선택 안 함", "AI 의견": "적지 않음", 이유: "적지 않음", "다음 확인": "적지 않음" });
    expect(screen.getByText("Claude 답 원문")).toBeTruthy();
    expect(screen.getByText("[선택 안 함]").parentElement?.textContent).toBe("[선택 안 함] 이유 적지 않음");
  });

  it("한 후보를 고른 기록", async () => {
    stored(saveRequest(pack, { ...FULL, choice: "487240", next: "" }));
    const d = await open();
    expect(d.querySelector(".gc-strong")?.textContent).toContain("더 확인하기로 한 후보: KODEX AI전력핵심설비");
    expect(facts(d)["다음 확인"]).toBe("적지 않음");
  });

  it("하루 하락 칸이 없던 때의 기록 — 당시 표와 글 그대로 · 당시 기록 범위를 알린다(지금 값으로 채우지 않음)", async () => {
    stored(saveRequest(OLD as never, FULL));
    const d = await open();
    expect(screen.getByTestId("gr-day").textContent).toBe("가장 큰 하루 하락11/27 ~ 12/24기록하지 않음 — 저장할 때 주 마감 다섯 값(11/27 ~ 12/24)만 담았습니다");
    expect(d.textContent).not.toMatch(/−10\.29%|주 마감 기준 내린 주 없음|하루 하락 = /);
    expect(screen.getByTestId("gr-compare").textContent).toContain("내린 주 없음");
    expect(d.querySelector(".gr-pre")?.textContent).toBe("당시 질문 — 내린 주 없음");
    expect(facts(d)["최종 선택"]).toBe("모두 보류");
  });

  it.each([
    ["모르는 판의 묶음", { ...pack, version: "old", final: { choice: null, ai_use: null } }],
    ["저장할 때의 칸이 없는 묶음", { ...pack, final: null }],
    ["표 글이 없는 묶음", { ...pack, base: { ...pack.base, text: undefined }, final: { choice: null, ai_use: null } }],
  ])("%s은 지어내지 않고 저장한 글만", async (_n, grid_review) => {
    stored({ ...saveRequest(pack, FULL), data_quality_snapshot: { grid_review } });
    render(<AISessionsView />);
    fireEvent.click(await screen.findByRole("button", { name: /기록 조회/ }));
    fireEvent.click(await screen.findByRole("button", { name: "보기" }));
    await waitFor(() => expect(screen.getByTestId("gr-detail").textContent).toContain("당시 근거의 저장 모양을 읽을 수 없습니다"));
    expect(screen.queryByTestId("gr-compare")).toBeNull();
  });
});
