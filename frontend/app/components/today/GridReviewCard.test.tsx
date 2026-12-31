// POC8-10(설계 V1 AC1 ~ AC4 · 판정 §1 ~ §3) — 「주간 ETF 점검」 「사팔 검토 후보 고르기」 카드.
// 서버 응답만 가짜 · 값 = 실제 12/24 자료(gridReviewTestFixtures).
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { GridReviewOk, GridReviewResponse, PackRequest } from "@/lib/api/gridReview";
import type { CreateDecisionSessionRequest } from "@/lib/api/decisionSessions";
import { loadAISessionsDraft, saveAISessionsDraft } from "@/lib/aiSessionsDraft";
import { takeOpenRecord } from "@/lib/detailNav";
import { ApiRequestError } from "@/lib/api/core";
import { packOf } from "@/lib/gridReview";
import { EMPTY_ENTRY, keepPack, loadPack, saveReview } from "@/lib/gridReviewSave";
import { CULTURE, CYBER, IPO, KODEX, POWER, SOL, gridReview, madePack, withText } from "@/lib/gridReviewTestFixtures";

const fetchReview = vi.fn();
const fetchLast = vi.fn();
const fetchPack = vi.fn();
const reads: GridReviewOk[] = []; // 서버처럼 응답마다 번호를 붙이고, 묶음은 그 번호의 자료로 만든다
async function served(): Promise<GridReviewResponse> {
  const d: GridReviewResponse = await fetchReview();
  return d.state === "ok" ? reads[reads.push({ ...d, read_id: `r${reads.length}` }) - 1] : d;
}
const makes = (x: PackRequest) => Promise.resolve(madePack(reads.find((d) => d.read_id === x.read_id)!, x));
vi.mock("@/lib/api/gridReview", async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  fetchGridReview: () => served(),
  fetchGridReviewPack: (x: PackRequest) => fetchPack(x),
  fetchGridReviewLast: () => fetchLast(),
}));

const create = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  createDecisionSession: (p: CreateDecisionSessionRequest) => create(p),
}));

import GridReviewCard from "./GridReviewCard";

const nav = vi.fn();
const copy = vi.fn();
const epoch = { current: 0 };
let clock = 0; // 지난 분
const now = () => new Date(Date.parse("2026-12-29T09:00:00.000Z") + clock * 60000);
type P = { gen?: number; waiting?: boolean; viewGen?: number };
const ui = (p: P = {}) => <GridReviewCard onNavigate={nav} gen={p.gen ?? 1} waiting={p.waiting ?? false} epoch={epoch} viewGen={p.viewGen ?? 0} now={now} />;
const btn = (name: string | RegExp) => screen.getByRole("button", { name }) as HTMLButtonElement;
const text = (id: string) => screen.queryByTestId(id)?.textContent ?? null;
const pick = (name: string) => fireEvent.click(screen.getByRole("checkbox", { name: `${name} 고르기` }));
const preChoice = (name: string) => fireEvent.click(within(screen.getByRole("radiogroup", { name: "AI 보기 전 내 선택" })).getByRole("radio", { name }));

// 고르고 서버가 만든 묶음이 올 때까지
const chose = async (name: string) => act(async () => preChoice(name));

async function start(p: P = {}) {
  const r = render(ui(p));
  fireEvent.click(btn("후보 고르기 시작"));
  await screen.findByTestId("gr-list");
  return r;
}
// 두 종목 · 지난 모의 설정 · 선택까지
async function filled() {
  const r = await start();
  pick(CYBER.name);
  pick(POWER.name);
  fireEvent.click(btn("12/29에 시작한 모의 설정 넣기"));
  await chose(CYBER.name);
  return r;
}
async function copied() {
  const r = await filled();
  await act(async () => void fireEvent.click(btn("AI 질문 복사")));
  return r;
}
const box = (label: string) => screen.getByLabelText(label) as HTMLInputElement | HTMLTextAreaElement;
const type = (label: string, value: string) => fireEvent.change(box(label), { target: { value } });
const radio = (group: string, name: string) => fireEvent.click(within(screen.getByRole("radiogroup", { name: group })).getByRole("radio", { name }));
const save = async () => act(async () => void fireEvent.click(btn("기록 저장")));
const sent = (n = 0) => create.mock.calls[n][0] as CreateDecisionSessionRequest;
const SAVED = { status: "ok", id: "decision_9", created_at: "2026-12-29T23:40:00+09:00" };
const confirm = vi.fn();
const LOST = "앞서 누른 [AI 질문 복사]로는 질문이 정해지지 않았습니다 — 후보를 다시 골라 복사하세요";
const MOVED = "복사하는 사이 내용이 바뀌었습니다";
// 이 브라우저가 보관하지 못하는 때(only = 그 이름이 든 칸만)
const noRoom = (only = "") =>
  vi.spyOn(Storage.prototype, "setItem").mockImplementation((k) => {
    if (k.includes(only)) throw new Error("quota");
  });
// 글을 앞에서부터 골라 직접 복사한다(size = 글자 수 · 없으면 전체)
const copyBy = (el: HTMLElement, size?: number) => {
  if (el instanceof HTMLTextAreaElement) el.setSelectionRange(0, size ?? el.value.length);
  else {
    const all = window.getSelection()!;
    all.selectAllChildren(el);
    if (size !== undefined) all.setBaseAndExtent(el.firstChild!, 0, el.firstChild!, size);
  }
  fireEvent.copy(el);
};

beforeEach(() => {
  vi.clearAllMocks();
  window.sessionStorage.clear();
  takeOpenRecord();
  epoch.current = 0;
  clock = 0;
  reads.length = 0;
  fetchReview.mockResolvedValue(gridReview());
  fetchPack.mockImplementation(makes);
  fetchLast.mockResolvedValue({ error: null, last: null });
  copy.mockResolvedValue(undefined);
  create.mockResolvedValue(SAVED);
  confirm.mockReturnValue(true);
  window.confirm = confirm;
  Object.defineProperty(navigator, "clipboard", { value: { writeText: copy }, configurable: true });
});

describe("닫힌 칸(판정 §1)", () => {
  it("후보 자료는 누를 때만 읽는다 · 최근 기록 없음", async () => {
    render(ui());
    expect(await screen.findByText("최근 검토 기록 없음")).toBeTruthy();
    expect(fetchReview).not.toHaveBeenCalled();
    expect(screen.queryByTestId("gr-list")).toBeNull();
  });
  it("최근 기록 한 줄 · [기록 열기] → 그 기록 · 머리 [다시 읽기]면 그 줄을 다시 읽음", async () => {
    fetchLast.mockResolvedValue({
      error: null,
      last: { id: "decision_1", created_at: "2026-12-29T18:05:00+09:00", asof: "2026-12-24", target_label: "모두 보류", summary: "원가격이 아직 없음" },
    });
    const { rerender } = render(ui());
    await waitFor(() => expect(text("gr-last")).toBe("최근 기록: 모두 보류 · 기준일 12/24(목)"));
    expect(screen.getByText("이유: 원가격이 아직 없음")).toBeTruthy();
    expect(screen.queryByTestId("gr-saved")).toBeNull();
    fireEvent.click(btn("기록 열기"));
    expect(nav).toHaveBeenCalledWith("ai_sessions");
    expect(takeOpenRecord()).toBe("decision_1");
    rerender(ui({ viewGen: 1 }));
    await waitFor(() => expect(fetchLast).toHaveBeenCalledTimes(2));
    expect(fetchReview).not.toHaveBeenCalled();
  });
  it("최종 선택과 이유를 비운 기록 — '선택 안 함' · '적지 않음'", async () => {
    fetchLast.mockResolvedValue({
      error: null,
      last: { id: "decision_1", created_at: "2026-12-29T18:05:00+09:00", asof: "2026-12-24", target_label: "선택 안 함", summary: "" },
    });
    render(ui());
    await waitFor(() => expect(text("gr-last")).toBe("최근 기록: 선택 안 함 · 기준일 12/24(목)"));
    expect(screen.getByText("이유: 적지 않음")).toBeTruthy();
  });
  it("최근 기록을 읽지 못하면 '없음'이라고 하지 않는다", async () => {
    fetchLast.mockRejectedValue(new Error("down"));
    render(ui());
    expect(await screen.findByText(/최근 기록을 읽지 못했습니다/)).toBeTruthy();
    expect(screen.queryByText("최근 검토 기록 없음")).toBeNull();
  });
});

describe("읽는 순서 · 실패", () => {
  it("위 칸이 읽는 중이면 끝난 뒤 한 번 읽는다 · 위 칸이 다시 읽으면 그 뒤에 다시", async () => {
    const { rerender } = render(ui({ waiting: true, gen: 0 }));
    fireEvent.click(btn("후보 고르기 시작"));
    expect(text("gr-state")).toBe("위 「이번 주 선별식 비교」를 읽은 뒤 후보 자료를 읽습니다");
    expect(fetchReview).not.toHaveBeenCalled();
    rerender(ui({ waiting: false, gen: 1 }));
    await screen.findByTestId("gr-list");
    expect(fetchReview).toHaveBeenCalledTimes(1);
    rerender(ui({ waiting: true, gen: 1 }));
    expect(fetchReview).toHaveBeenCalledTimes(1);
    rerender(ui({ waiting: false, gen: 2 }));
    await waitFor(() => expect(fetchReview).toHaveBeenCalledTimes(2));
  });
  it("막힘 · 실패는 사유와 다시 읽을 길 — ② 목록으로 대신 채우지 않는다", async () => {
    const stop: GridReviewResponse = { now: "x", state: "blocked", code: "PRICE", text: "이번 주 자료가 아직 없습니다", detail: "시세 마지막 날 12/22" };
    fetchReview.mockResolvedValueOnce(stop);
    render(ui());
    fireEvent.click(btn("후보 고르기 시작"));
    await waitFor(() => expect(text("gr-state")).toBe("후보를 고를 수 없습니다 — 이번 주 자료가 아직 없습니다"));
    expect(screen.getByText("시세 마지막 날 12/22")).toBeTruthy();
    expect(screen.queryByTestId("gr-list")).toBeNull();
    fetchReview.mockRejectedValueOnce(new Error("서버 꺼짐"));
    fireEvent.click(btn("후보 자료 다시 읽기"));
    await waitFor(() => expect(text("gr-state")).toBe("후보를 고를 수 없습니다 — 후보 자료를 읽지 못했습니다"));
    fireEvent.click(btn("후보 자료 다시 읽기"));
    await screen.findByTestId("gr-list");
  });
  it("늦게 온 앞 응답 · 화면이 다시 읽기 시작한 뒤 온 응답은 버린다", async () => {
    let first!: (v: unknown) => void;
    fetchReview.mockReturnValueOnce(new Promise((r) => (first = r)));
    const { rerender } = render(ui());
    fireEvent.click(btn("후보 고르기 시작"));
    epoch.current = 1; // 화면 재조회 시작
    rerender(ui({ waiting: true }));
    await act(async () => first(gridReview({ signal: "2026-12-18" })));
    expect(screen.queryByTestId("gr-list")).toBeNull();
    rerender(ui({ waiting: false, gen: 2 }));
    await screen.findByTestId("gr-list");
    expect(screen.getByText(/^기준일: 12\/24\(목\)/)).toBeTruthy();
  });
  it("보던 중 다시 읽기가 실패하면 앞 값에 표시 · 새로 복사할 수 없다", async () => {
    const { rerender } = await filled();
    fetchReview.mockRejectedValueOnce(new Error("down"));
    rerender(ui({ gen: 2 }));
    await waitFor(() => expect(text("gr-stale")).toContain("후보 자료를 다시 읽지 못했습니다"));
    expect(btn("AI 질문 복사").disabled).toBe(true);
    // 다시 읽는 동안에는 실패 글 대신 '읽는 중' · 겹쳐 누를 단추가 없다
    let done!: (v: unknown) => void;
    fetchReview.mockReturnValueOnce(new Promise((r) => (done = r)));
    fireEvent.click(btn("다시 읽기"));
    expect(text("gr-stale")).toBeNull();
    expect(text("gr-busy")).toBe("후보 자료를 읽는 중 — 아래는 앞서 읽은 값입니다");
    expect(screen.queryByRole("button", { name: "다시 읽기" })).toBeNull();
    await act(async () => done(gridReview()));
    expect(text("gr-busy")).toBeNull();
    expect(btn("AI 질문 복사").disabled).toBe(false);
  });
  it("막힌 응답을 받은 채 위 칸이 다시 읽는 중이면 다시 읽기를 그리지 않는다", async () => {
    const { rerender } = await filled();
    fetchReview.mockResolvedValueOnce({ now: "x", state: "blocked", code: "PRICE", text: "이번 주 자료가 아직 없습니다", detail: null });
    rerender(ui({ gen: 2 }));
    await waitFor(() => expect(text("gr-state")).toContain("이번 주 자료가 아직 없습니다"));
    rerender(ui({ gen: 2, waiting: true }));
    expect(screen.queryByRole("button", { name: "후보 자료 다시 읽기" })).toBeNull();
  });
});

describe("고르기(AC1)", () => {
  it("범위 안의 기존 순위 순서 · 두 개까지 · 범위를 바꾸면 비움", async () => {
    await start();
    const codes = () => Array.from(screen.getByTestId("gr-list").querySelectorAll("tbody tr td:nth-child(3) span")).map((x) => x.textContent);
    expect(codes()).toEqual(["0207G0", "418670", "487240", "476000"]);
    pick(CYBER.name);
    pick(POWER.name);
    expect((screen.getByRole("checkbox", { name: `${IPO.name} 고르기` }) as HTMLInputElement).disabled).toBe(true);
    fireEvent.click(screen.getByTestId("gr-range-small"));
    expect(codes()).toEqual(["315930", "0132D0", "069500"]);
    expect(screen.getAllByRole("checkbox").filter((c) => (c as HTMLInputElement).checked)).toHaveLength(0);
    expect(screen.queryByTestId("gr-compare")).toBeNull();
  });
  it("범위 안에 있는 KODEX 200 은 '비교 기준'이라고만 적고 고르지 못한다", async () => {
    await start();
    fireEvent.click(screen.getByTestId("gr-range-small"));
    const line = Array.from(screen.getByTestId("gr-list").querySelectorAll("tbody tr")).find((r) => r.textContent?.includes(KODEX.code));
    expect(line?.textContent).toContain("비교 기준469위");
    expect(line?.querySelector("input")).toBeNull();
    pick(CULTURE.name);
    expect(screen.queryByTestId("gr-evidence-0132D0")).not.toBeNull();
  });
  it("찾기 — 고른 줄은 남고 · 없으면 알림", async () => {
    await start();
    pick(CYBER.name);
    const find = screen.getByLabelText("이름이나 종목코드로 찾기");
    fireEvent.change(find, { target: { value: "ipo" } });
    expect(within(screen.getByTestId("gr-list")).getAllByRole("checkbox")).toHaveLength(2);
    pick(CYBER.name);
    fireEvent.change(find, { target: { value: "없는이름" } });
    expect(screen.getByText("찾는 이름이나 종목코드가 이 범위에 없습니다")).toBeTruthy();
  });
});

describe("나란히 보기(AC2)", () => {
  it("KODEX 200 만 확인됨 · 다른 ETF 는 확인 필요와 빠진 자료 · 손익 · 거래 횟수 · 모의 시작 없음", async () => {
    await start();
    pick(CYBER.name);
    const t = screen.getByTestId("gr-compare");
    expect(text("gr-kodex")).toContain("원가격 확인됨비교 기간 11/24 ~ 12/24 · 23거래일 모두");
    expect(text("gr-evidence-418670")).toBe("가격 근거 확인 필요필요한 날짜 11/24 ~ 12/24 · 23거래일있음: 거래소 공식 종가 23일없음: 원가격 시가 · 고가 · 저가, 분배락 근거");
    expect(t.textContent).toContain("사팔 성과 미확인");
    expect(t.textContent).toContain("주 마감 가격 참고");
    expect(t.textContent).not.toContain("저장 시세와 거래소 종가가 다름");
    expect(t.textContent).not.toMatch(/손익|거래 횟수|체결|모의 시작/);
    // 내 간격 비교는 첫 표가 아니라 '자세히' 안에만
    expect(t.textContent).not.toContain("내 간격");
    expect(screen.getByTestId("gr-weeks").textContent).toContain("내 매매 간격을넣으면 보입니다");
    fireEvent.change(screen.getByTestId("gr-gap_pct"), { target: { value: "3" } });
    fireEvent.change(screen.getByTestId("gr-budget"), { target: { value: "1,000,000" } });
    fireEvent.change(screen.getByTestId("gr-levels"), { target: { value: "5" } });
    fireEvent.click(screen.getByRole("radio", { name: /내리면/ }));
    expect(screen.getByTestId("gr-weeks").textContent).toContain("가장 크게 내린 폭 4.14%내 간격 3%보다 큼");
    expect((screen.getByTestId("gr-budget") as HTMLInputElement).value).toBe("1,000,000");
  });
  it("가장 큰 하루 하락 — 셋을 같은 기준으로 · 주 마감에 안 보이던 하락도 보인다(Q6)", async () => {
    await start();
    pick(SOL.name);
    pick(CYBER.name);
    const cells = Array.from(screen.getByTestId("gr-day").children).map((x) => x.textContent);
    expect(cells).toEqual([
      "가장 큰 하루 하락11/27 ~ 12/24",
      "12/10 → 12/11 −5.75% · 저장 종가 기준",
      "12/3 → 12/4 −10.29% · 저장 종가 기준",
      "12/7 → 12/8 −3.42% · 저장 종가 기준",
    ]);
    const t = text("gr-compare");
    expect(t).toContain("주 마감 기준 내린 주 없음");
    expect(screen.getByText("가장 크게 내린 하루의 저장 종가 — SOL 우주항공밸류체인: 12/3 7,970 → 12/4 7,150")).toBeTruthy();
    // 목록(고르기 전)에는 넣지 않는다 — 순위 · 통과 신호로 쓰지 않음
    expect(text("gr-list")).not.toContain("하루");
  });
  it("종가가 빈 날이 있으면 그 종목만 '확인 불가'와 날짜 · 내린 날이 없으면 그렇게", async () => {
    const d = withText(SOL.code, { day: ["하루 하락 확인 불가", "12/9 · 12/10 저장 종가 없음"], day_prices: null });
    const none = withText(CYBER.code, { day: ["저장 종가 기준 내린 날 없음"], day_prices: null }).rows.find((r) => r.code === CYBER.code)!;
    fetchReview.mockResolvedValue({ ...d, rows: d.rows.map((r) => (r.code === CYBER.code ? none : r)) });
    await start();
    pick(SOL.name);
    pick(CYBER.name);
    const cells = Array.from(screen.getByTestId("gr-day").children).map((x) => x.textContent);
    expect(cells.slice(2)).toEqual(["하루 하락 확인 불가12/9 · 12/10 저장 종가 없음", "저장 종가 기준 내린 날 없음"]);
    expect(screen.queryByText(/가장 크게 내린 하루의 저장 종가 — SOL/)).toBeNull();
  });
  it("종가가 빈 날이 여섯이어도 표 · 질문 · 저장할 묶음에 모두 있다(검증자 r1 F2)", async () => {
    const all = "12/1 · 12/2 · 12/3 · 12/7 · 12/8 · 12/9 저장 종가 없음";
    fetchReview.mockResolvedValue(withText(CYBER.code, { day: ["하루 하락 확인 불가", all], day_prices: null }));
    await copied();
    expect(text("gr-day")).toContain(all);
    expect(screen.getByTestId("gr-question").textContent).toContain(`하루 하락 확인 불가 — ${all}`);
    expect(copy.mock.calls[0][0]).toContain(all);
    expect(document.body.textContent).not.toMatch(/외 \d+일/);
  });
  it("흐름을 계산한 저장 시세가 거래소 종가와 다른 날이 있으면 첫 표에서 알린다", async () => {
    const says = "주 마감 다섯 날 중 3일은 저장 시세와 거래소 종가가 다름";
    fetchReview.mockResolvedValue(withText("418670", { differ: says }));
    await start();
    pick(CYBER.name);
    expect(text("gr-compare")).toContain(says);
  });
  it("읽지 못한 수집 묶음 · 추정한 분배락일을 표에서 알린다", async () => {
    const d = gridReview();
    const line = "받은 수집 묶음 1개를 읽지 못해 빠지거나 바뀐 종가가 있을 수 있음";
    const ex = "12/1 — 권리 변동 추정 · 키움 기준가와 수정비율 일치";
    fetchReview.mockResolvedValue({
      ...d,
      official: { ...d.official, text: line },
      kodex: { ...d.kodex, text: { ...d.kodex.text, lines: [...d.kodex.text.lines, ex] } },
    });
    await start();
    pick(CYBER.name);
    expect(text("gr-evidence-418670")).toContain(line);
    expect(screen.getAllByText(line)).toHaveLength(2); // 표와 '자세히'
    expect(text("gr-kodex")).toContain("12/1 — 권리 변동 추정 · 키움 기준가와 수정비율 일치");
  });
  it("잘못 넣은 칸만 이유 · 빈칸은 '남은 칸'", async () => {
    await start();
    expect(text("gr-concl")).toBe("남은 칸: 후보 · 예산 · 매매 간격 · 최대 보유 회차 · 첫 매수 시점 · AI 보기 전 내 선택");
    expect(document.querySelectorAll(".gc-err")).toHaveLength(0);
    fireEvent.change(screen.getByTestId("gr-gap_pct"), { target: { value: "3.123" } });
    expect(Array.from(document.querySelectorAll(".gc-err")).map((x) => x.textContent)).toEqual(["소수 둘째 자리까지만"]);
  });
  it("지난 모의가 없으면 [모의 설정 넣기]를 그리지 않는다", async () => {
    const d = gridReview();
    fetchReview.mockResolvedValue({ ...d, kodex: { ...d.kodex, plan: null } });
    await start();
    expect(screen.queryByRole("button", { name: /모의 설정 넣기/ })).toBeNull();
  });
});

// 질문과 근거는 서버 한 곳에서 만든다 — 화면은 고른 것만 보내고, 받은 묶음을 고치지 않는다(형수님 기준 2026-12-30)
describe("서버가 만드는 묶음", () => {
  const stuck = () => text("gr-stuck");
  it("고른 것만 보낸다 · 저장하는 묶음은 받은 그대로(확인 표시 포함)", async () => {
    const { rerender } = await copied();
    rerender(ui({ gen: 2 })); // 정한 뒤 자료를 다시 읽어도 새로 만들지 않는다
    await waitFor(() => expect(reads).toHaveLength(2));
    expect(fetchPack.mock.calls.map((c) => c[0])).toEqual([
      { read_id: "r0", range: "high", codes: ["418670", "487240"], budget: 1000000, setting: { gap_pct: "3.00", levels: 5, first_weight: "1.00", entry: "dip" }, budget_in_question: false },
    ]);
    const made = madePack(reads[0], fetchPack.mock.calls[0][0]);
    type("Claude 답", "답");
    await save();
    const { pre, fixed_at, final, ...rest } = sent().data_quality_snapshot!.grid_review as Record<string, unknown>;
    expect(rest).toEqual(made);
    expect([pre, fixed_at, final].every(Boolean)).toBe(true);
    expect(sent().question_text).toBe(made.question);
  });
  it("다 고르기 전에는 부르지 않는다", async () => {
    await start();
    pick(CYBER.name);
    fireEvent.click(btn("12/29에 시작한 모의 설정 넣기"));
    expect(fetchPack).not.toHaveBeenCalled();
    await chose("모두 보류");
    expect(fetchPack).toHaveBeenCalledTimes(1);
    await chose(CYBER.name); // 내 선택은 질문에 넣지 않는다 — 다시 만들 것이 없다
    expect(fetchPack).toHaveBeenCalledTimes(1);
  });
  it("만드는 사이 바꾸면 앞의 답은 버린다(늦게 와도)", async () => {
    const ends: (() => void)[] = [];
    fetchPack.mockImplementation((x: PackRequest) => new Promise((r) => ends.push(() => r(madePack(reads[0], x)))));
    await filled();
    expect(btn("AI 질문 복사").disabled).toBe(true);
    fireEvent.click(screen.getByLabelText("AI 질문에 예산도 넣기"));
    await act(async () => ends[1]());
    const asked = screen.getByTestId("gr-question").textContent;
    expect(asked).toContain("예산 1000000원");
    await act(async () => ends[0]());
    expect(screen.getByTestId("gr-question").textContent).toBe(asked);
  });
  it("만들지 못하면 사유와 [다시 읽기] — 다시 읽으면 복사할 수 있다", async () => {
    fetchPack.mockRejectedValueOnce(new Error("후보 자료를 다시 읽어야 질문을 만들 수 있습니다"));
    await filled();
    expect(stuck()).toContain("질문을 만들지 못했습니다 — ");
    expect(stuck()).toContain("후보 자료를 다시 읽어야 질문을 만들 수 있습니다");
    expect(btn("AI 질문 복사").disabled).toBe(true);
    const beside = btn("AI 질문 복사").parentElement!;
    await act(async () => void fireEvent.click(within(beside).getByRole("button", { name: "다시 읽기" })));
    await waitFor(() => expect(btn("AI 질문 복사").disabled).toBe(false));
    expect(stuck()).toBeNull();
    expect(fetchPack.mock.calls.map((c) => c[0].read_id)).toEqual(["r0", "r1"]);
    // 같은 자료를 다시 읽은 것이라 AI 보기 전 선택은 그대로
    await act(async () => void fireEvent.click(btn("AI 질문 복사")));
    expect(loadPack()?.pre?.choice).toBe("418670");
  });
});

describe("한 묶음으로 정하기(판정 §3)", () => {
  it("선택 전에는 복사 못 함 · 복사하면 선택이 정해지고 같은 묶음을 저장한다", async () => {
    await start();
    pick(CYBER.name);
    fireEvent.click(btn("12/29에 시작한 모의 설정 넣기"));
    expect(btn("AI 질문 복사").disabled).toBe(true);
    await chose("모두 보류");
    clock = 1;
    await act(async () => void fireEvent.click(btn("AI 질문 복사")));
    clock = 5;
    expect(text("gr-pre-fixed")).toContain("모두 보류 · 12/29 18:00에 고름");
    const asked = copy.mock.calls[0][0];
    expect(screen.getByTestId("gr-question").textContent).toBe(asked);
    type("Claude 답", "제안: 모두 보류");
    await save();
    const p = packOf(sent().data_quality_snapshot);
    expect(sent().question_text).toBe(asked);
    expect(p?.pre).toEqual({ choice: "hold", at: "2026-12-29T09:00:00.000Z" });
    expect(p?.fixed_at).toBe("2026-12-29T09:01:00.000Z"); // 저장한 때가 아니라 처음 복사한 때
  });
  it.each([
    ["후보를 뺌", () => pick(POWER.name)],
    ["조건을 바꿈", () => fireEvent.change(screen.getByTestId("gr-gap_pct"), { target: { value: "4" } })],
    ["예산 표시를 바꿈", () => fireEvent.click(screen.getByLabelText("AI 질문에 예산도 넣기"))],
    ["새 질문으로", () => fireEvent.click(btn("새 질문으로 다시 하기"))],
  ])("정한 뒤 %s → 선택과 질문을 비운다", async (_n, change) => {
    await copied();
    expect(text("gr-pre-fixed")).not.toBeNull();
    change();
    expect(text("gr-pre-fixed")).toBeNull();
    expect(btn("AI 질문 복사").disabled).toBe(true);
    expect(within(screen.getByRole("radiogroup", { name: "AI 보기 전 내 선택" })).getAllByRole("radio").some((r) => (r as HTMLInputElement).checked)).toBe(false);
  });
  it("정한 뒤 자료가 바뀌면 묶음은 그대로 두고 알린다", async () => {
    const { rerender } = await copied();
    const before = screen.getByTestId("gr-question").textContent;
    const table = text("gr-compare");
    const d = gridReview();
    fetchReview.mockResolvedValue({ ...d, rows: d.rows.map((r) => (r.code === "418670" ? { ...r, ret: 1.5 } : r)) });
    rerender(ui({ gen: 2 }));
    await waitFor(() => expect(text("gr-changed")).toContain("질문을 정한 뒤 자료가 바뀌었습니다"));
    expect(screen.getByTestId("gr-question").textContent).toBe(before);
    expect(text("gr-compare")).toBe(table);
    type("GPT 답", "답");
    await save();
    expect(packOf(sent().data_quality_snapshot)?.picks[0].ret).toBe(CYBER.ret);
  });
  it("정하기 전 자료가 바뀌면 선택을 다시 · 범위에서 빠진 후보는 뺀다 · 같은 자료면 그대로", async () => {
    const { rerender } = await filled();
    const d = gridReview();
    rerender(ui({ gen: 2 }));
    await waitFor(() => expect(fetchReview).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(btn("AI 질문 복사").disabled).toBe(false));
    fetchReview.mockResolvedValue({ ...d, rows: d.rows.map((r) => (r.code === "487240" ? { ...r, rank: 13 } : r)) });
    rerender(ui({ gen: 3 }));
    await waitFor(() => expect(text("gr-note")).toBe("자료가 바뀌었습니다 — AI 보기 전 선택을 다시 해 주세요"));
    preChoice(CYBER.name);
    fetchReview.mockResolvedValue({ ...d, ranges: { ...d.ranges, high: ["0207G0", "487240"] } });
    rerender(ui({ gen: 4 }));
    await waitFor(() => expect(text("gr-note")).toContain("범위에서 빠진 후보를 뺐습니다"));
    expect(screen.queryByTestId("gr-evidence-418670")).toBeNull();
    expect(screen.queryByTestId("gr-evidence-487240")).not.toBeNull();
    expect(btn("AI 질문 복사").disabled).toBe(true);
  });
  it.each([
    ["AI 보기 전 선택", () => preChoice(POWER.name), MOVED],
    ["예산 넣기", () => void fireEvent.click(screen.getByLabelText("AI 질문에 예산도 넣기")), MOVED],
    ["후보", () => pick(CYBER.name), MOVED],
    ["범위", () => void fireEvent.click(screen.getByTestId("gr-range-small")), LOST], // 고른 후보도 비워짐
    ["간격", () => void fireEvent.change(screen.getByTestId("gr-gap_pct"), { target: { value: "4" } }), MOVED],
  ])("복사하는 사이 바꾸면 그 복사로 정하지 않는다 — %s", async (_n, change, says) => {
    let done!: () => void;
    copy.mockReturnValueOnce(new Promise<void>((r) => (done = r)));
    await filled();
    fireEvent.click(btn("AI 질문 복사"));
    change();
    await act(async () => done());
    expect(text("gr-pre-fixed")).toBeNull();
    expect(loadPack()).toBeNull();
    expect(text("gr-note")).toContain(says);
  });
  it("복사 실패 → 정하지 않고 글을 보여 준다", async () => {
    copy.mockRejectedValueOnce(new Error("x"));
    await copied();
    expect(text("gr-pre-fixed")).toBeNull();
    const box = () => screen.queryByLabelText("복사할 AI 질문") as HTMLTextAreaElement | null;
    expect(box()?.value).toContain("서버가 만든 질문 · 기준 2026-12-24");
    // 상자에는 늘 지금 질문만 — 예산을 넣으면 그 글로, 조건을 바꾸면 사라진다
    await act(async () => void fireEvent.click(screen.getByLabelText("AI 질문에 예산도 넣기")));
    expect(box()?.value).toContain("예산 1000000원");
    expect(box()?.value).toBe(screen.getByTestId("gr-question").textContent);
    fireEvent.change(screen.getByTestId("gr-gap_pct"), { target: { value: "4" } });
    expect(box()).toBeNull();
  });
  it.each([
    ["글 상자에서", () => screen.getByLabelText("복사할 AI 질문")],
    ["'복사되는 질문 보기'에서", () => screen.getByTestId("gr-question")],
  ])("%s 직접 복사해도 그때 정해진다 · 글은 그대로 보인다", async (_n, where) => {
    copy.mockRejectedValueOnce(new Error("x"));
    await copied();
    const sent = where().textContent;
    clock = 3;
    copyBy(where());
    clock = 9;
    expect(text("gr-pre-fixed")).toContain(CYBER.name);
    expect(where().textContent).toBe(sent);
    expect(loadPack()?.fixed_at).toBe("2026-12-29T09:03:00.000Z");
    expect(loadPack()?.question).toBe(sent);
  });
  it.each([
    ["글 상자에서", () => screen.getByLabelText("복사할 AI 질문")],
    ["'복사되는 질문 보기'에서", () => screen.getByTestId("gr-question")],
  ])("%s 일부만 복사하면 정하지 않고 알린다 · 전체를 복사하면 정해진다", async (_n, where) => {
    copy.mockRejectedValueOnce(new Error("x"));
    await copied();
    copyBy(where(), where().textContent!.length - 5);
    expect(text("gr-pre-fixed")).toBeNull();
    expect(loadPack()).toBeNull();
    expect(text("gr-note")).toBe("질문의 일부만 복사했습니다 — 글 전체를 선택해 복사하세요");
    copyBy(where());
    expect(loadPack()?.question).toBe(where().textContent);
    expect(text("gr-note")).toContain("복사했습니다");
  });
  it("브라우저가 줄바꿈과 빈칸을 다르게 넘겨도 전체를 골랐으면 전체로 본다", async () => {
    copy.mockRejectedValueOnce(new Error("x"));
    await copied();
    const el = screen.getByTestId("gr-question");
    const asked = el.textContent!;
    const got = vi.spyOn(window, "getSelection").mockReturnValue({ toString: () => `${asked.replace(/\n+/g, "\r\n")}\r\n` } as Selection);
    fireEvent.copy(el);
    got.mockRestore();
    expect(loadPack()?.question).toBe(asked);
  });
  it("직접 복사할 글 상자는 복사 단추가 다시 되면 없어진다", async () => {
    copy.mockRejectedValueOnce(new Error("x"));
    await copied();
    expect(screen.queryByLabelText("복사할 AI 질문")).not.toBeNull();
    await act(async () => void fireEvent.click(btn("AI 질문 복사")));
    expect(screen.queryByLabelText("복사할 AI 질문")).toBeNull();
    expect(text("gr-pre-fixed")).toContain(CYBER.name);
  });
  it("두 번 눌러 뒤의 것이 되고 앞의 것이 나중에 실패해도 '복사하지 못했다'고 하지 않는다", async () => {
    const ends: { ok: () => void; no: () => void }[] = [];
    copy.mockImplementation(() => new Promise<void>((r, j) => ends.push({ ok: r, no: () => j(new Error("x")) })));
    await filled();
    fireEvent.click(btn("AI 질문 복사"));
    fireEvent.click(btn("AI 질문 복사"));
    await act(async () => ends[1].ok());
    const said = text("gr-note");
    await act(async () => ends[0].no());
    expect(text("gr-note")).toBe(said);
    expect(screen.queryByLabelText("복사할 AI 질문")).toBeNull();
    // 셋을 눌러 셋째 · 첫째가 되고 둘째가 실패해도 같다
    for (let k = 0; k < 3; k++) fireEvent.click(btn("AI 질문 복사"));
    await act(async () => ends[4].ok());
    await act(async () => ends[2].ok());
    await act(async () => ends[3].no());
    expect(text("gr-note")).toBe(said);
    // 뒤에 누른 것이 실패하면 알린다 — 정한 질문은 그대로
    fireEvent.click(btn("AI 질문 복사"));
    await act(async () => ends[5].no());
    expect(text("gr-note")).not.toBe(said);
    expect(screen.queryByLabelText("복사할 AI 질문")).not.toBeNull();
    expect(text("gr-pre-fixed")).toContain(CYBER.name);
  });
  it("복사가 실패하는 사이 바꾸면 앞 질문을 보여 주지 않는다", async () => {
    let no!: (e: Error) => void;
    copy.mockReturnValueOnce(new Promise<void>((_r, j) => (no = j)));
    await filled();
    fireEvent.click(btn("AI 질문 복사"));
    fireEvent.change(screen.getByTestId("gr-gap_pct"), { target: { value: "4" } });
    await act(async () => no(new Error("x")));
    expect(screen.queryByLabelText("복사할 AI 질문")).toBeNull();
    expect(text("gr-note")).toContain("복사하는 사이 내용이 바뀌었습니다");
  });
  it("연달아 복사해도 처음 것으로 정해진다", async () => {
    const done: (() => void)[] = [];
    copy.mockImplementation(() => new Promise<void>((r) => done.push(r)));
    await filled();
    fireEvent.click(btn("AI 질문 복사"));
    clock = 2;
    fireEvent.click(btn("AI 질문 복사"));
    await act(async () => done[0]());
    await act(async () => done[1]());
    expect(loadPack()?.fixed_at).toBe("2026-12-29T09:00:00.000Z");
    clock = 7;
    await act(async () => void fireEvent.click(btn("AI 질문 복사")));
    await act(async () => done[2]());
    expect(copy.mock.calls[2][0]).toBe(copy.mock.calls[0][0]);
    expect(loadPack()?.fixed_at).toBe("2026-12-29T09:00:00.000Z");
  });
  it("정한 사이 후보가 범위에서 빠졌으면 바꿀 때 함께 빼고 알린다 — 빠진 후보로 새 질문을 만들지 않음", async () => {
    const { rerender } = await copied();
    const d = gridReview();
    fetchReview.mockResolvedValue({ ...d, ranges: { ...d.ranges, high: ["0207G0", "487240", "476000"] } });
    rerender(ui({ gen: 2 }));
    await waitFor(() => expect(text("gr-changed")).not.toBeNull());
    expect(screen.queryByTestId("gr-evidence-418670")).not.toBeNull(); // 정한 묶음은 그대로
    pick(IPO.name); // 보이는 것은 한 종목이라 더 고를 수 있다
    expect(text("gr-note")).toContain("범위에서 빠진 후보를 뺐습니다");
    expect(screen.queryByTestId("gr-evidence-418670")).toBeNull();
    expect([POWER, IPO].every((r) => screen.queryByTestId(`gr-evidence-${r.code}`))).toBe(true);
    await chose(POWER.name);
    await act(async () => void fireEvent.click(btn("AI 질문 복사")));
    expect(loadPack()?.picks.map((r) => r.code)).toEqual(["487240", "476000"]);
  });
  it("정한 질문은 다른 메뉴에 다녀와도 이어진다", async () => {
    const first = await copied();
    const sent = screen.getByTestId("gr-question").textContent;
    first.unmount();
    clock = 30;
    render(ui());
    expect(text("gr-kept")).toBe("정해 둔 질문이 있습니다 — 기준일 12/24(목) · 12/29 18:00에 정함 · 붙인 AI 답 0건 · 아직 저장 전");
    fetchReview.mockRejectedValueOnce(new Error("down")); // 자료를 못 읽어도 정한 것은 보인다
    fireEvent.click(btn("이어서 하기"));
    await waitFor(() => expect(text("gr-stale")).toContain("후보 자료를 다시 읽지 못했습니다"));
    expect(screen.getByTestId("gr-question").textContent).toBe(sent);
    expect(text("gr-pre-fixed")).toContain(CYBER.name);
    expect((screen.getByTestId("gr-budget") as HTMLInputElement).value).toBe("1,000,000");
    expect(btn("기록 저장").disabled).toBe(true); // 자료를 못 읽었어도 답만 붙이면 저장할 수 있다
    type("GPT 답", "답");
    expect(btn("기록 저장").disabled).toBe(false);
    fireEvent.click(btn("새 질문으로 다시 하기"));
    expect(loadPack()).toBeNull();
    expect(text("gr-pre-fixed")).toBeNull();
  });
  it("소폭 범위로 정한 질문도 그 범위로 이어진다", async () => {
    await start();
    fireEvent.click(screen.getByTestId("gr-range-small"));
    pick(CULTURE.name);
    fireEvent.click(btn("12/29에 시작한 모의 설정 넣기"));
    fireEvent.click(screen.getByLabelText("AI 질문에 예산도 넣기"));
    await chose("모두 보류");
    await act(async () => void fireEvent.click(btn("AI 질문 복사")));
    cleanup();
    render(ui());
    fireEvent.click(btn("이어서 하기"));
    await screen.findByTestId("gr-list");
    expect((screen.getByTestId("gr-range-small") as HTMLInputElement).checked).toBe(true);
    expect((screen.getByRole("checkbox", { name: `${CULTURE.name} 고르기` }) as HTMLInputElement).checked).toBe(true);
    expect((screen.getByLabelText("AI 질문에 예산도 넣기") as HTMLInputElement).checked).toBe(true);
    expect(text("gr-changed")).toBeNull();
  });
  it("복사가 끝나기 전에 다른 메뉴로 가도 정한 질문은 남는다", async () => {
    let done!: () => void;
    copy.mockReturnValueOnce(new Promise<void>((r) => (done = r)));
    const { unmount } = await filled();
    fireEvent.click(btn("AI 질문 복사"));
    unmount();
    await act(async () => done());
    expect(loadPack()?.picks.map((r) => r.code)).toEqual(["418670", "487240"]);
  });
  it("보관한 값이 깨졌으면 처음부터 시작한다", async () => {
    keepPack({ version: "x" } as never);
    await start();
    expect(screen.queryByTestId("gr-pre-fixed")).toBeNull();
  });
  it("앞선 판(하루 하락 칸이 없던 때)의 묶음은 이어 가지 않는다 — 저장할 수 없으므로", async () => {
    await copied();
    const kept = loadPack()!;
    cleanup();
    const old = JSON.parse(JSON.stringify(kept, (k, v) => (["daily_days", "day_closes", "day_drop"].includes(k) ? undefined : v)));
    keepPack({ ...old, version: "poc8_10_review_v1" });
    expect(packOf({ grid_review: JSON.parse(window.sessionStorage.getItem("krx_alertor.grid_review.pack.v1")!) })).not.toBeNull(); // 다시 열기로는 읽히는 모양
    await start();
    expect(screen.queryByTestId("gr-pre-fixed")).toBeNull();
  });
  it("버튼 옆에 남은 칸을 이름으로 알리고 · 채우면 없어진다(형수님 실화면 2026-12-29)", async () => {
    await start();
    pick(CYBER.name);
    pick(POWER.name);
    for (const [k, v] of [["budget", "1,000,000"], ["gap_pct", "3"], ["levels", "10"], ["first_weight", "1"]])
      fireEvent.change(screen.getByTestId(`gr-${k}`), { target: { value: v } });
    const beside = () => btn("AI 질문 복사").parentElement?.querySelector('[data-testid="gr-stuck"]')?.textContent ?? null;
    expect(beside()).toBe("남은 칸: 첫 매수 시점 · AI 보기 전 내 선택");
    expect(text("gr-concl")).toBe(beside());
    fireEvent.click(screen.getByRole("radio", { name: "기준가에서 간격만큼 내리면" }));
    expect(beside()).toBe("남은 칸: AI 보기 전 내 선택");
    preChoice("모두 보류");
    expect(beside()).toBe("질문을 만드는 중입니다");
    await act(async () => {});
    expect(beside()).toBeNull();
    expect(text("gr-concl")).toBe("질문을 복사할 수 있습니다");
    expect(btn("AI 질문 복사").disabled).toBe(false);
    fireEvent.change(screen.getByTestId("gr-first_weight"), { target: { value: "0" } });
    expect(beside()).toBe("남은 칸: 첫 매수 크기 · AI 보기 전 내 선택");
  });
  it("칸을 다 채웠어도 자료를 다시 읽지 못했으면 복사할 수 있다고 하지 않는다", async () => {
    const r = await filled();
    fetchReview.mockRejectedValue(new Error("끊김"));
    r.rerender(ui({ gen: 2 }));
    await screen.findByTestId("gr-stale");
    expect(btn("AI 질문 복사").disabled).toBe(true);
    expect(text("gr-stuck")).toBe("후보 자료를 다시 읽어야 복사할 수 있습니다");
    expect(text("gr-concl")).toBe(text("gr-stuck"));
  });
});

// 복사가 끝나기 전에 다른 메뉴에 다녀오면 카드는 새로 생기고, 앞 카드에서 누른 복사는 그 뒤에 끝난다
describe("다른 메뉴에 다녀온 뒤 끝난 복사(검증자 r1 F1)", () => {
  let ends: { ok: () => void; no: () => void }[];
  beforeEach(() => {
    ends = [];
    copy.mockImplementation(() => new Promise<void>((r, j) => ends.push({ ok: r, no: () => j(new Error("x")) })));
  });
  // A(두 종목)의 복사를 누르고 떠났다가 돌아온다
  async function away() {
    const a = await filled();
    fireEvent.click(btn("AI 질문 복사"));
    a.unmount();
  }
  // 돌아온 카드에서 B(한 종목)를 고르고 복사까지 끝낸 뒤 답을 붙인다
  async function other() {
    clock = 5;
    fireEvent.click(btn("후보 고르기 시작"));
    await screen.findByTestId("gr-list");
    pick(IPO.name);
    fireEvent.click(btn("12/29에 시작한 모의 설정 넣기"));
    await chose("모두 보류");
    fireEvent.click(btn("AI 질문 복사"));
    await act(async () => ends[1].ok());
    type("Claude 답", "B 질문의 답");
  }
  const codes = () => loadPack()?.picks.map((r) => r.code);

  it.each(["ok", "no"] as const)("새 질문을 정하고 답을 붙인 뒤 앞 복사가 끝남(%s) — 새 질문과 답이 남고 이어서 할 때도 그것", async (end) => {
    await away();
    const back = render(ui());
    await other();
    await act(async () => ends[0][end]());
    expect(codes()).toEqual([IPO.code]);
    // 늦게 '된' 복사만 알린다(지금 복사돼 있는 글이 앞 질문일 수 있음) — 늦게 실패한 것은 새 질문의 복사를 건드리지 않았다
    const late = "앞서 누른 복사가 뒤늦게 끝났습니다 — AI에 붙이기 전이면 [AI 질문 복사]를 다시 누르세요";
    if (end === "ok") expect(text("gr-note")).toBe(late);
    else expect(text("gr-note")).toMatch(/^질문을 복사했습니다/);
    expect(box("Claude 답").value).toBe("B 질문의 답");
    back.unmount();
    render(ui());
    expect(text("gr-kept")).toContain("붙인 AI 답 1건");
    fireEvent.click(btn("이어서 하기"));
    await screen.findByTestId("gr-list");
    expect(box("Claude 답").value).toBe("B 질문의 답");
    expect(screen.getByTestId("gr-question").textContent).toContain(IPO.name);
    copy.mockResolvedValue(undefined);
    await save();
    expect(sent().candidate_snapshot.map((c) => c.ticker)).toEqual([IPO.code]);
    expect(sent().claude_answer_text).toBe("B 질문의 답");
  });
  it("다시 떠난 뒤 앞 복사가 끝나도 새 질문이 남는다", async () => {
    await away();
    const back = render(ui());
    await other();
    back.unmount();
    await act(async () => ends[0].ok());
    expect(codes()).toEqual([IPO.code]);
    render(ui());
    expect(text("gr-kept")).toContain("붙인 AI 답 1건");
  });
  it("새 질문을 고르는 중에 앞 복사가 끝나면 앞 질문으로 바꾸지 않고 다시 복사하라고 알린다", async () => {
    await away();
    await start();
    pick(IPO.name);
    await act(async () => ends[0].ok());
    expect(loadPack()).toBeNull();
    expect(text("gr-pre-fixed")).toBeNull();
    expect(text("gr-note")).toContain("복사하는 사이 내용이 바뀌었습니다");
    expect(screen.queryByTestId(`gr-evidence-${IPO.code}`)).not.toBeNull();
    expect(screen.queryByTestId(`gr-evidence-${CYBER.code}`)).toBeNull();
  });
  it("돌아와 아무것도 바꾸지 않았으면 끝난 복사의 질문이 이어진다", async () => {
    await away();
    render(ui());
    expect(screen.queryByTestId("gr-kept")).toBeNull();
    await act(async () => ends[0].ok());
    expect(text("gr-kept")).toContain("정해 둔 질문이 있습니다");
    fireEvent.click(btn("이어서 하기"));
    await screen.findByTestId("gr-list");
    expect(screen.getByTestId("gr-question").textContent).toBe(copy.mock.calls[0][0]);
    expect(codes()).toEqual([CYBER.code, POWER.code]);
    // 후보 · 조건 칸도 그 질문의 값으로
    for (const r of [CYBER, POWER]) expect((screen.getByRole("checkbox", { name: `${r.name} 고르기` }) as HTMLInputElement).checked).toBe(true);
    expect(["gr-budget", "gr-gap_pct"].map((k) => (screen.getByTestId(k) as HTMLInputElement).value)).toEqual(["1,000,000", "3.00"]);
  });
  it.each([
    ["돌아온 뒤", false],
    ["돌아오기 전", true],
  ])("%s 앞 복사가 실패하면 정해지지 않았다고 알린다 · 알림은 한 번", async (_n, early) => {
    await away();
    if (early) await act(async () => ends[0].no());
    const back = await start();
    if (!early) await act(async () => ends[0].no());
    expect(text("gr-note")).toBe(LOST);
    expect(screen.queryByLabelText("복사할 AI 질문")).toBeNull();
    expect(loadPack()).toBeNull();
    back.unmount();
    await start();
    expect(text("gr-note")).toBeNull();
  });
  it("닫힌 칸에서도 앞 복사가 실패한 것을 알린다", async () => {
    await away();
    render(ui());
    await act(async () => ends[0].no());
    expect(text("gr-note")).toBe(LOST);
    expect(screen.queryByTestId("gr-kept")).toBeNull();
  });
  it.each(["ok", "no"] as const)("저장한 뒤 앞서 누른 다시 복사가 끝나도(%s) 알릴 것이 없다 · 새 질문이 있으면 늦게 된 것만 알린다", async (end) => {
    await filled();
    fireEvent.click(btn("AI 질문 복사"));
    await act(async () => ends[0].ok());
    fireEvent.click(btn("AI 질문 복사"));
    fireEvent.click(btn("AI 질문 복사"));
    type("GPT 답", "답");
    await save();
    await act(async () => ends[1][end]());
    expect(text("gr-saved")).toContain("저장했습니다");
    expect(text("gr-note")).toBeNull();
    preChoice("모두 보류");
    fireEvent.click(btn("AI 질문 복사"));
    await act(async () => ends[3].ok());
    await act(async () => ends[2][end]());
    expect(text("gr-note")).toMatch(end === "ok" ? /^앞서 누른 복사가 뒤늦게/ : /^질문을 복사했습니다/);
    expect(loadPack()?.pre.choice).toBe("hold");
  });
  it("브라우저가 보관하지 못해도 떠난 사이 끝난 복사의 질문이 돌아온 카드에 이어진다", async () => {
    const put = noRoom();
    await away();
    await act(async () => ends[0].ok());
    const back = render(ui());
    expect(text("gr-kept")).toContain("정해 둔 질문이 있습니다");
    fireEvent.click(btn("이어서 하기"));
    await screen.findByTestId("gr-list");
    expect(screen.getByTestId("gr-question").textContent).toBe(copy.mock.calls[0][0]);
    expect(screen.queryByTestId("gr-lost")).not.toBeNull();
    // 보관하지 못한 질문이라 그대로 떠나면 사라진다 — 알린 대로
    back.unmount();
    render(ui());
    expect(screen.queryByTestId("gr-kept")).toBeNull();
    put.mockRestore();
  });
  it.each([
    ["돌아온 뒤", false],
    ["돌아오기 전", true],
  ])("브라우저가 보관하지 못할 때 저장과 다시 복사를 함께 두고 다녀옴 — 저장이 %s 끝나도 한 번만 저장되고 다시 묻지 않는다", async (_n, early) => {
    const put = noRoom();
    let done!: (v: unknown) => void;
    create.mockReturnValueOnce(new Promise((r) => (done = r)));
    const a = await filled();
    fireEvent.click(btn("AI 질문 복사"));
    await act(async () => ends[0].ok());
    fireEvent.click(btn("AI 질문 복사"));
    type("GPT 답", "답");
    await save();
    a.unmount();
    await act(async () => ends[1].ok());
    if (early) await act(async () => done(SAVED));
    render(ui());
    if (!early) {
      expect(text("gr-kept")).toContain("정해 둔 질문이 있습니다");
      await act(async () => done(SAVED));
      expect(text("gr-saved")).toContain("저장했습니다");
    }
    expect(screen.queryByTestId("gr-kept")).toBeNull();
    expect(create).toHaveBeenCalledTimes(1);
    put.mockRestore();
  });
  it("정한 질문을 다시 복사하는 중에 저장하고 다녀와도 저장한 질문이 되살아나지 않는다", async () => {
    const a = await filled();
    fireEvent.click(btn("AI 질문 복사"));
    await act(async () => ends[0].ok());
    fireEvent.click(btn("AI 질문 복사"));
    type("GPT 답", "답");
    await save();
    a.unmount();
    render(ui());
    await act(async () => ends[1].ok());
    expect(loadPack()).toBeNull();
    expect(screen.queryByTestId("gr-kept")).toBeNull();
  });
  it("브라우저가 보관하지 못해도 저장한 질문은 늦은 복사로 되살아나지 않는다", async () => {
    const put = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("quota");
    });
    let done!: (v: unknown) => void;
    create.mockReturnValueOnce(new Promise((r) => (done = r)));
    const a = await filled();
    fireEvent.click(btn("AI 질문 복사"));
    await act(async () => ends[0].ok());
    fireEvent.click(btn("AI 질문 복사"));
    type("GPT 답", "답");
    await save();
    a.unmount();
    render(ui());
    await act(async () => done(SAVED));
    await act(async () => ends[1].ok());
    expect(screen.queryByTestId("gr-kept")).toBeNull();
    put.mockRestore();
  });
  it("브라우저가 보관하지 못할 때 앞 질문의 저장이 늦게 끝나도 새 질문은 정해진다", async () => {
    const put = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("quota");
    });
    let done!: (v: unknown) => void;
    create.mockReturnValueOnce(new Promise((r) => (done = r)));
    const a = await filled();
    fireEvent.click(btn("AI 질문 복사"));
    await act(async () => ends[0].ok());
    type("GPT 답", "답");
    await save();
    a.unmount();
    clock = 5;
    await filled();
    fireEvent.click(btn("AI 질문 복사"));
    await act(async () => done(SAVED));
    await act(async () => ends[1].ok());
    expect(text("gr-pre-fixed")).toContain(CYBER.name);
    put.mockRestore();
  });
  it("다시 복사하는 중에 다녀오면 같은 질문 · 같은 답 그대로", async () => {
    const a = await filled();
    fireEvent.click(btn("AI 질문 복사"));
    await act(async () => ends[0].ok());
    type("GPT 답", "답");
    clock = 9;
    fireEvent.click(btn("AI 질문 복사"));
    a.unmount();
    render(ui());
    fireEvent.click(btn("이어서 하기"));
    await act(async () => ends[1].ok());
    expect(loadPack()?.fixed_at).toBe("2026-12-29T09:00:00.000Z");
    expect(box("GPT 답").value).toBe("답");
  });
});

describe("이 카드에서 저장까지(Q4 · Q5 판정 2026-12-29)", () => {
  const steps = () => Array.from(screen.getByTestId("gr-steps").querySelectorAll("li")).map((x) => x.textContent);
  const NONE = "선택 안 함";

  it("복사 전 — 저장 자리가 이 카드라고 알리고 [기록 저장] 옆에 남은 필수 항목을 모두 적는다", async () => {
    await start();
    expect(screen.getByText("저장까지 이 자리에서 합니다")).toBeTruthy();
    expect(steps()).toEqual([
      "[AI 질문 복사]를 눌러 AI에 붙이고 답을 받습니다",
      "질문을 복사하면 바로 아래에 답을 붙일 칸이 열립니다",
      "[기록 저장]을 누릅니다 — 내 의견은 비워도 됩니다",
    ]);
    expect(screen.queryByTestId("gr-entry")).toBeNull();
    expect(btn("기록 저장").disabled).toBe(true);
    expect(btn("기록 저장").parentElement?.textContent).toBe(
      "기록 저장남은 필수 항목: 후보 · 예산 · 매매 간격 · 최대 보유 회차 · 첫 매수 시점 · AI 보기 전 내 선택 · AI 질문 복사 · AI 답 한 건 이상",
    );
    expect(screen.queryByRole("button", { name: /넘기기/ })).toBeNull();
  });

  it("복사 뒤 — 같은 자리에 답 칸 · 내 의견은 '선택 안 함 · 적지 않음'에서 시작 · 필수는 AI 답뿐", async () => {
    await copied();
    expect(text("gr-concl")).toBe("질문이 정해졌습니다 · 아직 저장 전 — 아래 ⑤에 AI 답을 붙이고 [기록 저장]을 누르세요");
    expect(steps()[1]).toBe("받은 답을 아래 칸에 붙여 넣습니다");
    const on = within(screen.getByTestId("gr-entry")).getAllByRole("radio").filter((r) => (r as HTMLInputElement).checked);
    expect(on.map((r) => r.parentElement?.textContent)).toEqual([NONE, "적지 않음"]);
    expect(text("gr-left")).toBe("남은 필수 항목: AI 답 한 건 이상");
    type("Gemini 답", "  ");
    expect(btn("기록 저장").disabled).toBe(true);
    type("Gemini 답", "제안: 418670");
    expect(text("gr-left")).toBeNull();
    expect(btn("기록 저장").disabled).toBe(false);
    expect(create).not.toHaveBeenCalled();
  });

  it("네 칸을 비운 채 저장 → 알림과 [기록 열기] · 다음 질문을 위해 비움 · 다른 화면의 초안은 건드리지 않음", async () => {
    const draft = { asof: "2026-12-18", filters: {} as never, candidate_snapshot: [], question_text: "앞 질문", linked_market_refresh_id: null, draft_created_at: "x" };
    saveAISessionsDraft(draft);
    await copied();
    const p = loadPack();
    type("GPT 답", "제안: 418670");
    await save();
    expect(sent()).toMatchObject({
      asof: "2026-12-24",
      source_screen: "weekly_grid_review",
      question_text: p?.question,
      gpt_answer_text: "제안: 418670",
      gemini_answer_text: "",
      claude_answer_text: "",
      user_memo: "",
      next_checks: [],
      user_verdict: "unrecorded",
    });
    expect(sent().candidate_snapshot.map((c) => c.ticker)).toEqual(["418670", "487240"]);
    expect(sent().data_quality_snapshot).toEqual({ grid_review: { ...p, final: { choice: null, ai_use: null } } });
    expect(text("gr-saved")).toContain("저장했습니다 — 12/29 23:40");
    expect(text("gr-concl")).toBe("저장했습니다 — 아래 ⑤에서 기록을 열 수 있습니다");
    expect(text("gr-next")).toBe("아래는 다음 검토를 위한 빈 칸입니다 — 저장한 기록은 바뀌지 않습니다");
    expect(loadPack()).toBeNull();
    expect(screen.queryByTestId("gr-entry")).toBeNull();
    expect(nav).not.toHaveBeenCalled();
    fireEvent.click(btn("기록 열기"));
    expect(nav).toHaveBeenCalledWith("ai_sessions");
    expect(takeOpenRecord()).toBe("decision_9");
    expect(loadAISessionsDraft()?.question_text).toBe("앞 질문");
    // 다음 것을 고르기 시작하면 알림을 지운다 · 앞 답이 따라오지 않는다
    preChoice(CYBER.name);
    expect(screen.queryByTestId("gr-saved")).toBeNull();
    expect(screen.queryByTestId("gr-next")).toBeNull();
    clock = 60;
    await act(async () => void fireEvent.click(btn("AI 질문 복사")));
    expect(box("GPT 답").value).toBe("");
  });

  it("적은 것은 그대로 · 고른 뒤 다시 비울 수도 있다 · '모두 보류'와 '선택 안 함'은 다르게 보낸다", async () => {
    await copied();
    type("GPT 답", "답");
    radio("최종 선택", "모두 보류");
    radio("AI 의견 참고 여부", "읽었지만 참고하지 않음");
    type("이유 한 줄", " 원가격이 아직 없음 ");
    type("다음에 확인할 자료 한 가지", "12/30 주 마감값");
    await save();
    expect(sent()).toMatchObject({ user_memo: "원가격이 아직 없음", next_checks: ["12/30 주 마감값"] });
    expect(packOf(sent().data_quality_snapshot)?.final).toEqual({ choice: "hold", ai_use: "read_only" });
    preChoice(CYBER.name);
    clock = 9;
    await act(async () => void fireEvent.click(btn("AI 질문 복사")));
    type("GPT 답", "답");
    radio("최종 선택", POWER.name);
    radio("최종 선택", NONE);
    radio("AI 의견 참고 여부", "참고해서 정함");
    radio("AI 의견 참고 여부", "적지 않음");
    await save();
    expect(packOf(sent(1).data_quality_snapshot)?.final).toEqual({ choice: null, ai_use: null });
  });

  it("저장 실패 → 질문 · 답 · 적은 것을 그대로 두고 다시 저장할 수 있다 · 다른 메뉴에 다녀와도 같음", async () => {
    create.mockRejectedValueOnce(new Error("서버 꺼짐"));
    const r = await copied();
    const asked = text("gr-question");
    type("GPT 답", "첫째 줄\n둘째 줄");
    type("Claude 답", "모두 보류");
    radio("최종 선택", CYBER.name);
    type("이유 한 줄", "이유");
    await save();
    expect(text("gr-save-error")).toMatch(/저장하지 못했습니다 — .*서버 꺼짐.*그대로 있습니다/);
    expect(screen.queryByTestId("gr-saved")).toBeNull();
    const same = () => {
      expect(text("gr-question")).toBe(asked);
      expect([box("GPT 답").value, box("Gemini 답").value, box("Claude 답").value, box("이유 한 줄").value]).toEqual(["첫째 줄\n둘째 줄", "", "모두 보류", "이유"]);
      expect((within(screen.getByRole("radiogroup", { name: "최종 선택" })).getByRole("radio", { name: CYBER.name }) as HTMLInputElement).checked).toBe(true);
    };
    same();
    expect(btn("기록 저장").disabled).toBe(false); // 그 자리에서 바로 다시 누를 수 있다
    expect((screen.getByTestId("gr-entry") as HTMLFieldSetElement).disabled).toBe(false);
    r.unmount();
    render(ui());
    expect(text("gr-kept")).toContain("붙인 AI 답 2건 · 아직 저장 전");
    fireEvent.click(btn("이어서 하기"));
    await screen.findByTestId("gr-list");
    same();
    await save();
    expect(create).toHaveBeenCalledTimes(2);
    expect(sent(1)).toEqual(sent(0));
    expect(text("gr-saved")).toContain("저장했습니다");
  });

  it("답을 받지 못한 저장 — '못 했다'고 하지 않고 다시 누르게 한다 · 거절은 서버가 적은 까닭을 보인다", async () => {
    await copied();
    type("GPT 답", "답");
    create.mockRejectedValueOnce(new ApiRequestError("요청 시간 초과", 0, null));
    await save();
    expect(text("gr-save-error")).toMatch(/^저장됐는지 확인하지 못했습니다.*다시 눌러 주세요.*한 건으로 남습니다.*그대로 있습니다$/);
    expect(text("gr-save-error")).not.toContain("저장하지 못했습니다");
    create.mockRejectedValueOnce(new ApiRequestError("요청 실패", 422, { detail: "하루 하락을 본 날이 거래일과 다름" }));
    await save();
    expect(text("gr-save-error")).toBe("저장하지 못했습니다 — 하루 하락을 본 날이 거래일과 다름. 붙인 답과 적은 내용은 그대로 있습니다");
    create.mockRejectedValueOnce(new ApiRequestError("요청 실패: x", 500, null));
    await save();
    expect(text("gr-save-error")).toContain("저장하지 못했습니다 — 요청 실패(HTTP 500)");
    await save();
    expect(sent(3)).toEqual(sent(0)); // 같은 내용을 그대로 다시 보내야 서버가 한 건으로 알아본다
    expect(text("gr-save-error")).toBeNull();
    expect(text("gr-saved")).toContain("저장했습니다");
  });

  it("브라우저가 보관하지 못하면 '남습니다' 대신 떠나면 사라진다고 알린다 · 다시 되면 알림이 없어진다", async () => {
    await copied();
    const STAYS = /다른 메뉴에 다녀와도 남습니다/;
    expect(screen.queryByTestId("gr-lost")).toBeNull();
    expect(screen.getByText(STAYS)).toBeTruthy();
    const full = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("QuotaExceededError");
    });
    type("GPT 답", "긴 답");
    expect(text("gr-lost")).toContain("저장하기 전에 다른 메뉴로 가면 사라집니다");
    expect(screen.queryByText(STAYS)).toBeNull();
    expect(box("GPT 답").value).toBe("긴 답");
    full.mockRestore();
    type("GPT 답", "짧은 답");
    expect(screen.queryByTestId("gr-lost")).toBeNull();
    cleanup();
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("막힘");
    });
    window.sessionStorage.clear();
    await copied(); // 처음부터 보관이 안 되면 정한 때부터 알린다
    expect(text("gr-lost")).toContain("사라집니다");
    type("GPT 답", "답");
    await save();
    expect(text("gr-saved")).toContain("저장했습니다"); // 기록은 서버에 남았으니 더 알리지 않는다
    expect(screen.queryByTestId("gr-lost")).toBeNull();
    vi.restoreAllMocks();
  });

  it("고쳐 붙인 답을 보관하지 못했으면 다녀왔을 때 앞서 붙인 옛 답이 되살아나지 않는다", async () => {
    const a = await copied();
    type("GPT 답", "처음 답");
    const put = noRoom(".entry.");
    type("GPT 답", "고쳐 붙인 답");
    expect(screen.queryByTestId("gr-lost")).not.toBeNull();
    a.unmount();
    put.mockRestore();
    render(ui());
    expect(text("gr-kept")).toContain("붙인 AI 답 0건");
    fireEvent.click(btn("이어서 하기"));
    await screen.findByTestId("gr-list");
    expect(box("GPT 답").value).toBe("");
  });
  it("보관할 자리가 없어도 이미 남아 있는 같은 질문은 남은 것이다 · 다시 복사해도 붙인 답은 그대로", async () => {
    await copied();
    const put = noRoom();
    await act(async () => void fireEvent.click(btn("AI 질문 복사")));
    expect(screen.queryByTestId("gr-lost")).toBeNull();
    type("GPT 답", "답");
    expect(screen.queryByTestId("gr-lost")).not.toBeNull();
    await act(async () => void fireEvent.click(btn("AI 질문 복사")));
    expect(box("GPT 답").value).toBe("답");
    // 질문은 남아 있어도 답은 남지 않았으니 알림이 그대로 · 다시 보관되면 없어지고 답도 남는다
    expect(screen.queryByTestId("gr-lost")).not.toBeNull();
    put.mockRestore();
    await act(async () => void fireEvent.click(btn("AI 질문 복사")));
    expect(screen.queryByTestId("gr-lost")).toBeNull();
    cleanup();
    render(ui());
    expect(text("gr-kept")).toContain("붙인 AI 답 1건");
  });
  it("아직 붙인 답이 없으면 답 자리를 보관하지 못해도 사라질 것이 없다", async () => {
    const put = noRoom(".entry.");
    await copied();
    expect(screen.queryByTestId("gr-lost")).toBeNull();
    put.mockRestore();
  });
  it("직접 복사해 정한 질문도 보관하지 못하면 알린다", async () => {
    const put = noRoom();
    copy.mockRejectedValueOnce(new Error("x"));
    await copied();
    copyBy(screen.getByLabelText("복사할 AI 질문"));
    expect(text("gr-pre-fixed")).toContain(CYBER.name);
    expect(screen.queryByTestId("gr-lost")).not.toBeNull();
    put.mockRestore();
  });
  it("저장한 뒤 자료가 갱신돼 후보가 빠져도 저장 알림과 [기록 열기]는 남는다 · 새로 고르면 없어진다", async () => {
    const { rerender } = await copied();
    type("GPT 답", "답");
    await save();
    const d = gridReview();
    fetchReview.mockResolvedValue({ ...d, ranges: { ...d.ranges, high: ["0207G0", "487240", "476000"] } });
    rerender(ui({ gen: 2 }));
    await waitFor(() => expect(text("gr-note")).toContain("범위에서 빠진 후보를 뺐습니다"));
    expect(text("gr-saved")).toContain("저장했습니다");
    expect(btn("기록 열기")).toBeTruthy();
    pick(IPO.name);
    expect(text("gr-saved")).toBeNull();
  });
  it("저장한 뒤 범위를 바꿔 새로 시작해도 앞 저장 알림이 남지 않는다", async () => {
    await copied();
    type("GPT 답", "답");
    await save();
    expect(text("gr-saved")).toContain("저장했습니다");
    fireEvent.click(screen.getByTestId("gr-range-small"));
    expect(text("gr-saved")).toBeNull();
  });

  const CHANGES: [string, () => void][] = [
    ["후보를 뺌", () => pick(POWER.name)],
    ["범위를 바꿈", () => fireEvent.click(screen.getByTestId("gr-range-small"))],
    ["조건을 바꿈", () => fireEvent.change(screen.getByTestId("gr-gap_pct"), { target: { value: "4" } })],
    ["예산을 바꿈", () => fireEvent.change(screen.getByTestId("gr-budget"), { target: { value: "5" } })],
    ["모의 설정을 넣음", () => fireEvent.click(btn("12/29에 시작한 모의 설정 넣기"))],
    ["예산 표시를 바꿈", () => fireEvent.click(screen.getByLabelText("AI 질문에 예산도 넣기"))],
    ["새 질문으로", () => fireEvent.click(btn("새 질문으로 다시 하기"))],
  ];
  it.each(CHANGES)("답을 붙인 뒤 %s → 먼저 묻고 · 아니라면 모두 그대로 · 바꾸면 앞 답이 남지 않는다", async (_n, change) => {
    await copied();
    const kept = loadPack();
    change();
    expect(confirm).not.toHaveBeenCalled(); // 붙인 것이 없으면 묻지 않는다
    cleanup();
    keepPack(kept!);
    render(ui());
    fireEvent.click(btn("이어서 하기"));
    await screen.findByTestId("gr-list");
    type("GPT 답", "앞 답");
    confirm.mockReturnValueOnce(false);
    change();
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(box("GPT 답").value).toBe("앞 답");
    expect(loadPack()?.fixed_at).toBe(kept?.fixed_at);
    expect((screen.getByTestId("gr-gap_pct") as HTMLInputElement).value).toBe("3.00");
    expect((screen.getByRole("checkbox", { name: `${POWER.name} 고르기` }) as HTMLInputElement).checked).toBe(true);
    change();
    expect(confirm).toHaveBeenCalledTimes(2);
    expect(loadPack()).toBeNull();
    expect(screen.queryByTestId("gr-entry")).toBeNull();
    expect(Object.keys(window.sessionStorage).filter((k) => k.includes("grid_review"))).toEqual([]);
  });

  it("저장하는 중 — 두 번 눌러도 한 번 · 바꾸지 못함 · 다른 메뉴에 다녀와도 한 번만 저장되고 알린다", async () => {
    let done!: (v: unknown) => void;
    create.mockReturnValueOnce(new Promise((r) => (done = r)));
    const r = await copied();
    type("GPT 답", "답");
    fireEvent.click(btn("기록 저장"));
    fireEvent.click(btn("저장하는 중"));
    expect(text("gr-concl")).toContain("저장하는 중입니다");
    pick(POWER.name);
    expect(btn("새 질문으로 다시 하기").disabled).toBe(true);
    expect(screen.getByTestId("gr-evidence-487240")).toBeTruthy();
    expect((screen.getByTestId("gr-entry") as HTMLFieldSetElement).disabled).toBe(true);
    r.unmount();
    render(ui());
    fireEvent.click(btn("이어서 하기"));
    await screen.findByTestId("gr-list");
    expect(btn("저장하는 중").disabled).toBe(true);
    await act(async () => done(SAVED));
    expect(create).toHaveBeenCalledTimes(1);
    expect(text("gr-saved")).toContain("저장했습니다");
    expect(loadPack()).toBeNull();
  });
  it("저장하는 중에 다녀와 아직 열지 않았으면 닫힌 칸에서 알리고 최근 기록을 다시 읽는다", async () => {
    let done!: (v: unknown) => void;
    create.mockReturnValueOnce(new Promise((r) => (done = r)));
    const r = await copied();
    type("GPT 답", "답");
    fireEvent.click(btn("기록 저장"));
    r.unmount();
    render(ui());
    const before = fetchLast.mock.calls.length;
    await act(async () => done(SAVED));
    expect(text("gr-saved")).toContain("저장했습니다");
    expect(screen.queryByTestId("gr-kept")).toBeNull();
    expect(btn("후보 고르기 시작")).toBeTruthy();
    expect(fetchLast.mock.calls.length).toBe(before + 1);
  });

  it("다른 메뉴에 있는 사이 저장이 끝났으면 돌아왔을 때 이어서 할 질문으로 남아 있지 않다", async () => {
    let done!: (v: unknown) => void;
    create.mockReturnValueOnce(new Promise((r) => (done = r)));
    const r = await copied();
    type("GPT 답", "답");
    fireEvent.click(btn("기록 저장"));
    r.unmount();
    await act(async () => done(SAVED));
    render(ui());
    expect(await screen.findByText("최근 검토 기록 없음")).toBeTruthy();
    expect(screen.queryByTestId("gr-kept")).toBeNull();
    expect(btn("후보 고르기 시작")).toBeTruthy();
    expect(Object.keys(window.sessionStorage).filter((k) => k.includes("grid_review"))).toEqual([]);
  });
  it("같은 묶음을 보내는 중이면 다시 불러도 한 번만 보낸다 · 끝나면 다시 보낼 수 있다", async () => {
    await copied();
    const p = loadPack()!;
    const e = { ...EMPTY_ENTRY, gpt: "답" };
    const [a, b] = [saveReview(p, e), saveReview(p, e)];
    expect(b).toBe(a);
    await a;
    expect(create).toHaveBeenCalledTimes(1);
    await saveReview(p, e);
    expect(create).toHaveBeenCalledTimes(2);
  });

  it("정한 뒤 자료가 갱신돼도 붙인 답과 질문은 그대로이고 그 묶음으로 저장된다", async () => {
    const { rerender } = await copied();
    const kept = loadPack();
    type("GPT 답", "답");
    const d = gridReview();
    fetchReview.mockResolvedValue({ ...d, signal: "2026-12-30", ranges: { ...d.ranges, high: ["0207G0"] } });
    rerender(ui({ gen: 2 }));
    await waitFor(() => expect(text("gr-changed")).not.toBeNull());
    expect(box("GPT 답").value).toBe("답");
    await save();
    expect(sent().asof).toBe("2026-12-24");
    expect(packOf(sent().data_quality_snapshot)).toMatchObject({ ...kept, final: { choice: null } });
  });
});
