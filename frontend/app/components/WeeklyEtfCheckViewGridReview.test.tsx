// POC8-10(판정 §1 · §4) — 「주간 ETF 점검」의 읽는 순서: 전향 기록 → 「이번 주 선별식 비교」 → (연 뒤에만) 「사팔 검토 후보 고르기」.
// 앞의 두 칸은 이 칸의 응답을 기다리지 않는다. 세 조회의 응답 시점을 시험이 정한다.
import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { gridReview } from "@/lib/gridReviewTestFixtures";

let refreshing = false;
vi.mock("./today/useTodayRefresh", () => ({
  useTodayRefresh: () => ({
    marketRefresh: { refreshUi: { kind: "idle" }, busy: false },
    vixRetryRunning: false,
    all: { phase: refreshing ? "running" : "idle", status: null, error: null, busy: refreshing },
    startAll: () => undefined,
  }),
}));
const log: string[] = [];
const wait: Record<string, ((ok: boolean) => void)[]> = {};
function held(name: string, value: unknown) {
  log.push(name);
  return new Promise((res, rej) => (wait[name] ??= []).push((ok) => (ok ? res(value) : rej(new Error("down")))));
}
const finish = (name: string, ok = true) => act(async () => wait[name].shift()!(ok));
vi.mock("@/lib/api/forwardRecord", () => ({ fetchForwardRecordStatus: () => held("전향", null), postForwardRecord: vi.fn() }));
vi.mock("@/lib/api/selectionCompare", () => ({ fetchSelectionCompare: () => held("비교", null) }));
vi.mock("@/lib/api/gridReview", async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  fetchGridReview: () => held("후보", gridReview()),
  fetchGridReviewLast: async () => ({ error: null, last: null }),
}));
vi.mock("./today/WeeklyReviewCard", () => ({ default: () => <div data-testid="body" /> }));

import WeeklyEtfCheckView from "./WeeklyEtfCheckView";

beforeEach(() => {
  log.length = 0;
  refreshing = false;
  for (const k of Object.keys(wait)) delete wait[k];
});
const open = () => fireEvent.click(screen.getByRole("button", { name: "후보 고르기 시작" }));
const again = () => fireEvent.click(screen.getByRole("button", { name: "다시 읽기" }));

it("열기 전에는 후보 자료를 한 번도 읽지 않는다 · 자리는 비교 바로 아래, 본문 위", async () => {
  render(<WeeklyEtfCheckView onNavigate={() => undefined} />);
  await finish("전향", false);
  await finish("비교", false);
  again();
  await finish("전향", false);
  await finish("비교", false);
  expect(log).toEqual(["전향", "비교", "전향", "비교"]);
  const card = screen.getByTestId("gr-card");
  expect(card.compareDocumentPosition(screen.getByTestId("body")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(card.previousElementSibling?.getAttribute("aria-label")).toBe("이번 주 선별식 비교");
});

it("먼저 열어도 전향 기록 → 비교가 끝난 뒤에 읽는다(앞 칸이 실패해도)", async () => {
  render(<WeeklyEtfCheckView onNavigate={() => undefined} />);
  open();
  expect(log).toEqual(["전향"]);
  await finish("전향", false);
  expect(log).toEqual(["전향", "비교"]);
  await finish("비교", false);
  expect(log).toEqual(["전향", "비교", "후보"]);
  await finish("후보");
  expect(screen.getByTestId("gr-list")).toBeTruthy();
});

it("후보 응답이 늦어도 다시 읽기의 전향 기록 · 비교는 먼저 나간다 · 늦은 응답은 버리고 끝난 뒤 다시 읽음", async () => {
  render(<WeeklyEtfCheckView onNavigate={() => undefined} />);
  open();
  await finish("전향", false);
  await finish("비교", false);
  again(); // 후보 응답을 기다리는 중
  expect(log).toEqual(["전향", "비교", "후보", "전향"]);
  await finish("후보"); // 늦게 온 앞 응답
  expect(screen.queryByTestId("gr-list")).toBeNull();
  await finish("전향", false);
  await finish("비교", false);
  expect(log).toEqual(["전향", "비교", "후보", "전향", "비교", "후보"]);
  await finish("후보");
  expect(screen.getByTestId("gr-list")).toBeTruthy();
});

it("[최신 자료 갱신]이 시작돼 비교가 다시 읽는 중이면 버려진 앞 응답을 '끝남'으로 세지 않는다", async () => {
  const { rerender } = render(<WeeklyEtfCheckView onNavigate={() => undefined} />);
  open();
  await finish("전향", false);
  refreshing = true;
  rerender(<WeeklyEtfCheckView onNavigate={() => undefined} />);
  expect(log).toEqual(["전향", "비교", "비교"]);
  await finish("비교"); // 갱신 전에 보낸 앞 응답
  expect(log).toEqual(["전향", "비교", "비교"]);
  await finish("비교", false);
  expect(log).toEqual(["전향", "비교", "비교", "후보"]);
});
