// POC7-17(PLAN V2 §0 · §5 · §8 · AC1 ~ AC3) — 「사팔 모의 점검」 화면 흐름. API 는 가짜(백엔드 실제 출력 고정본) ·
// 갱신 hook 도 가짜.
import { describe, it, expect, beforeEach, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import fx from "./gridPaperFixtures.json";

const fetchState = vi.fn();
const fetchPlan = vi.fn();
const fetchReplay = vi.fn();
const postPlan = vi.fn();
const postEvidence = vi.fn();
vi.mock("@/lib/api/gridPaper", () => ({
  fetchGridState: (...a: unknown[]) => fetchState(...a),
  fetchGridPlan: (...a: unknown[]) => fetchPlan(...a),
  fetchGridReplay: (...a: unknown[]) => fetchReplay(...a),
  postGridPlan: (...a: unknown[]) => postPlan(...a),
  postGridEvidence: (...a: unknown[]) => postEvidence(...a),
}));
let hookBusy = false;
vi.mock("../today/useTodayRefresh", () => ({
  useTodayRefresh: () => ({
    marketRefresh: { refreshUi: { kind: "idle" }, busy: hookBusy },
    vixRetryRunning: false,
    all: { phase: "idle", status: null, error: null, busy: false },
    startAll: vi.fn(),
  }),
}));

import GridPaperView from "./GridPaperView";
import { evidenceGroups, type NeedRow } from "./GridEvidencePanel";

const text = (id: string) => screen.getByTestId(id).textContent ?? "";

async function open(state: unknown = fx.state) {
  fetchState.mockResolvedValue(state);
  render(<GridPaperView />);
  await waitFor(() => expect(screen.getByTestId("gp-latest")).toBeTruthy());
}

beforeEach(() => {
  cleanup();
  vi.clearAllMocks();
  hookBusy = false;
});

describe("첫 화면", () => {
  it("최근 확인 가격 · 사례 세 개(그 사례의 원금) · 계획 입력(예산 빈칸 · 기준가 = 마지막 확정 종가)", async () => {
    await open();
    expect(text("gp-latest")).toBe("최근 확인 가격: 12/4(금) 종가 82,330원 · 받은 시각 12/5 14:41 · 지금 시작하면 12/8(화) 09:00 시가부터");
    expect(within(screen.getByTestId("gp-cases")).getAllByRole("button").map((b) => b.textContent)).toEqual([
      "설계 사례 1 · 11/20 기준 2단계 · 200만 원",
      "설계 사례 2 · 12/3 기준 2단계 · 200만 원",
      "10/29 기준 10단계 · 1,000만 원",
    ]);
    expect((screen.getByTestId("gp-in-budget") as HTMLInputElement).value).toBe("");
    expect((screen.getByTestId("gp-in-price") as HTMLInputElement).value).toBe("82,330");
    expect((screen.getByTestId("gp-in-date") as HTMLInputElement).value).toBe("2026-12-04");
    expect(screen.getByTestId("gp-calc").textContent).toBe("단계표 계산");
    expect(screen.queryByTestId("gp-result")).toBeNull();
  });

  it("상태를 읽지 못하면 안내", async () => {
    fetchState.mockRejectedValue(new Error("네트워크 호출 실패"));
    render(<GridPaperView />);
    await waitFor(() => expect(text("gp-state-error")).toContain("네트워크 호출 실패"));
  });
});

describe("AC1 — 새 계획 단계표 · 모의 시작", () => {
  it("예산이 비면 서버 안내 · 넣으면 단계별 가격 · 수량 · 필요 자금 · 다음 시가 문구", async () => {
    await open();
    fetchPlan.mockResolvedValueOnce({ input_error: "모의 예산을 넣어 주세요" });
    fireEvent.click(screen.getByTestId("gp-calc"));
    await waitFor(() => expect(text("gp-msg")).toBe("모의 예산을 넣어 주세요"));
    fireEvent.change(screen.getByTestId("gp-in-budget"), { target: { value: "10,000,000" } });
    fetchPlan.mockResolvedValueOnce(fx.plan);
    fireEvent.click(screen.getByTestId("gp-calc"));
    await waitFor(() => expect(screen.getByTestId("gp-newplan")).toBeTruthy());
    expect(fetchPlan).toHaveBeenLastCalledWith({ base_price: "82330", step_pct: "2.0", levels: "10", budget: "10000000" });
    expect(text("gp-conclusion")).toBe("새 계획 10단계 · 필요 자금 9,646,630원(모의 예산 10,000,000원)");
    expect(text("gp-next-open")).toBe("지금 저장하면 12/8(화) 09:00 시가부터 적용 — 가격 조건 충족 시 모의 체결");
    const rows = within(screen.getByTestId("gp-levels")).getAllByRole("row");
    expect(rows[1].textContent).toBe("180,68082,33012970,096");
  });

  it("모의 시작 → 같은 요청 id 로 재시도 · 저장 뒤 시작 대기", async () => {
    await open();
    fireEvent.change(screen.getByTestId("gp-in-budget"), { target: { value: "10000000" } });
    fetchPlan.mockResolvedValue(fx.plan);
    fireEvent.click(screen.getByTestId("gp-calc"));
    await waitFor(() => expect(screen.getByTestId("gp-start")).toBeTruthy());
    postPlan.mockRejectedValueOnce(new Error("요청 시간 초과"));
    fireEvent.click(screen.getByTestId("gp-start"));
    await waitFor(() => expect(text("gp-msg")).toContain("같은 요청으로 확인합니다"));
    postPlan.mockResolvedValueOnce({ outcome: "recorded", code: "RECORDED", message: "모의 계획을 저장했습니다 — 12/8 09:00 시가부터 적용", request_id: "1".repeat(32), state: fx.saved_state });
    fetchReplay.mockResolvedValueOnce(fx.waiting);
    fireEvent.click(screen.getByTestId("gp-start"));
    await waitFor(() => expect(text("gp-conclusion")).toBe("시작 대기 — 12/8(화) 09:00 시가부터 적용"));
    const [a, b] = postPlan.mock.calls.map((c) => c[0]);
    expect(a.request_id).toMatch(/^[0-9a-f]{32}$/);
    expect(b.request_id).toBe(a.request_id);
    expect(a.batch).toBe("2026-12-05T05:41:58Z");
    expect(fetchReplay).toHaveBeenLastCalledWith({ plan: "1".repeat(32) });
    expect(within(screen.getByTestId("gp-plans")).getByText(/저장 · 기준가 82,330원/)).toBeTruthy();
  });

  it("갱신 중에는 모의 시작 · 근거 저장을 막는다", async () => {
    hookBusy = true;
    await open();
    fireEvent.change(screen.getByTestId("gp-in-budget"), { target: { value: "10000000" } });
    fetchPlan.mockResolvedValue(fx.plan);
    fireEvent.click(screen.getByTestId("gp-calc"));
    await waitFor(() => expect(screen.getByTestId("gp-start")).toBeTruthy());
    expect((screen.getByTestId("gp-start") as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(/최신 자료 갱신 중에는 저장하지 않습니다/)).toBeTruthy();
  });
});

describe("AC2 · AC3 — 실제 검산 사례", () => {
  it("10/29 기준 10단계 — 결론 · 기준일 · 원금 · 일봉 모의 · 네 칸 · 표시 날짜 · 계획 입력에 사례 값", async () => {
    await open();
    fetchReplay.mockResolvedValueOnce(fx.c3);
    fireEvent.click(screen.getByTestId("gp-case-c3"));
    await waitFor(() => expect(screen.getByTestId("gp-result")).toBeTruthy());
    expect(fetchReplay).toHaveBeenLastCalledWith({ case: "c3" });
    expect(text("gp-conclusion")).toBe("전체 +301,453원 · 12/4(금) 종가 기준");
    expect(text("gp-base")).toContain("기준일 10/29(목) · 기준가 94,465원(확정 종가) · 원금 10,000,000원");
    expect(screen.getByText("일봉 모의")).toBeTruthy();
    expect(screen.getByText("체결 순서 미확인 17건")).toBeTruthy();
    const cells = text("gp-cells");
    expect(cells).toContain("팔아서 확정한 이익+583,092원17번 매도");
    expect(cells).toContain("남은 보유 평가손익−281,639원5단계(1 · 2 · 3 · 5 · 6차) · 종가 82,330");
    expect(cells).toContain("추가 매수 여력빈 5단계");
    expect(text("gp-marks")).toContain("모든 단계를 보유한 채 마지막 매수 가격(75,570원) 아래로 내린 날: 11/23(월) · 11/25(수) · 11/26(목)");
    expect(text("gp-next")).toContain("가장 가까운 매수: 4차 86,905원 — 지금 가격보다 위");
    expect(screen.queryByTestId("gp-next-open")).toBeNull(); // 끝 날짜에서 멈춘 사례
    expect((screen.getByTestId("gp-in-budget") as HTMLInputElement).value).toBe("10,000,000");
    expect((screen.getByTestId("gp-in-end") as HTMLInputElement).value).toBe("2026-12-04");
    expect(screen.getByTestId("gp-calc").textContent).toBe("회고 검산");
  });

  it("설계 사례 1 — 계획 가격과 모의 체결 가격을 따로", async () => {
    await open();
    fetchReplay.mockResolvedValueOnce(fx.c1);
    fireEvent.click(screen.getByTestId("gp-case-c1"));
    await waitFor(() => expect(text("gp-conclusion")).toBe("전체 +124,153원 · 11/24(화) 종가 기준"));
    const rows = within(screen.getByTestId("gp-fills")).getAllByRole("row").slice(1).map((r) => r.textContent);
    expect(rows[0]).toBe("11/23(월)1매수시가 전 주문 · 시가 체결74,68574,20013966,529");
    expect(rows[1]).toBe("11/23(월)2매수시가 전 주문 · 장중 체결73,16073,16013952,982");
    expect(rows[2]).toBe("11/24(화)1매도시가 전 주문 · 시가 체결76,21078,760131,021,832+55,303");
    expect(rows[3]).toBe("11/24(화)2매도시가 전 주문 · 시가 체결74,68578,760131,021,832+68,850");
  });

  it("설계 사례 2 — 미확인 매도 두 건 · 종료 평가", async () => {
    await open();
    fetchReplay.mockResolvedValueOnce(fx.c2);
    fireEvent.click(screen.getByTestId("gp-case-c2"));
    await waitFor(() => expect(text("gp-conclusion")).toBe("전체 −50,451원 · 12/4(금) 종가 기준"));
    expect(text("gp-notes")).toContain("체결 순서 미확인 2건");
    expect(text("gp-notes")).toContain("12/4(금) 2차 매도 85,160원 — 산 뒤 같은 날 매도 가격도 지남");
  });
});

describe("회고 검산 · 가격 근거", () => {
  it("기준일을 바꾸면 회고 검산(기준가는 비워 그날 종가)", async () => {
    await open();
    fireEvent.change(screen.getByTestId("gp-in-date"), { target: { value: "2026-11-20" } });
    expect((screen.getByTestId("gp-in-price") as HTMLInputElement).value).toBe("");
    fireEvent.change(screen.getByTestId("gp-in-budget"), { target: { value: "2000000" } });
    fireEvent.change(screen.getByTestId("gp-in-levels"), { target: { value: "2" } });
    fetchReplay.mockResolvedValueOnce(fx.c1);
    fireEvent.click(screen.getByTestId("gp-calc"));
    await waitFor(() => expect(fetchReplay).toHaveBeenCalled());
    expect(fetchReplay).toHaveBeenLastCalledWith({ base_date: "2026-11-20", end: null, base_price: "", step_pct: "2.0", levels: "2", budget: "2000000" });
  });

  it("보류된 전향 모의 — 근거가 필요한 날짜 표 · 출처와 두 확인이 있어야 저장 · 저장 뒤 다시 열기", async () => {
    await open(fx.hold_state);
    fetchReplay.mockResolvedValueOnce(fx.hold);
    fireEvent.click(within(screen.getByTestId("gp-plans")).getByRole("button", { name: "결과 보기" }));
    await waitFor(() => expect(text("gp-conclusion")).toBe("보류 — 12/7(월) 분배락 확인 기간 밖"));
    expect(screen.queryByTestId("gp-stop")).toBeNull(); // 평가한 날 없는 보류 — 결론과 같은 문장을 두 번 쓰지 않음
    expect(screen.queryByTestId("gp-next-open")).toBeNull(); // 보류가 풀리기 전엔 체결 계산 안 함
    const ev = screen.getByTestId("gp-evidence");
    expect(within(ev).getAllByRole("row").slice(1).map((r) => r.textContent?.slice(0, 9))).toEqual(["12/7(월)82", "12/8(화)83"]);
    const save = screen.getByTestId("gp-ev-save") as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    fireEvent.change(screen.getByTestId("gp-ev-source"), { target: { value: "증권사 앱 일별 시세" } });
    fireEvent.click(screen.getByTestId("gp-ev-price"));
    expect(save.disabled).toBe(true);
    fireEvent.click(screen.getByTestId("gp-ev-ex"));
    expect(save.disabled).toBe(false);
    postEvidence.mockResolvedValueOnce({ outcome: "recorded", code: "RECORDED", message: "가격 근거 2일을 저장했습니다", request_id: "2".repeat(32), state: fx.saved_state });
    fetchReplay.mockResolvedValueOnce(fx.waiting);
    fireEvent.click(save);
    await waitFor(() => expect(text("gp-msg")).toBe("가격 근거 2일을 저장했습니다"));
    const body = postEvidence.mock.calls[0][0];
    expect(body.rows).toEqual([
      ["2026-12-07", 82100, 83600, 81500, 83000],
      ["2026-12-08", 83200, 84000, 80500, 81000],
    ]);
    expect(body).toMatchObject({ source: "증권사 앱 일별 시세", ex_dates: [], confirm_price: true, confirm_ex: true, batch: fx.hold_state.batch });
    await waitFor(() => expect(fetchReplay).toHaveBeenLastCalledWith({ plan: "1".repeat(32) }));
  });
});

describe("검증자 r1 F1 — 화면에 보인 값 = 저장하는 값", () => {
  const planIn = { base_price: "82330", step_pct: "2.0", levels: "10", budget: "10000000" };

  async function showPlan() {
    await open();
    fireEvent.change(screen.getByTestId("gp-in-budget"), { target: { value: "10000000" } });
    fetchPlan.mockResolvedValueOnce(fx.plan);
    fireEvent.click(screen.getByTestId("gp-calc"));
    await waitFor(() => expect(screen.getByTestId("gp-newplan").textContent).toContain("기준가 82,330원(확정 종가)"));
  }

  it("[다시 읽기] → 단계표도 지금 자료판으로 다시 계산 · 저장은 그 단계표 응답의 자료판", async () => {
    await showPlan();
    fetchState.mockResolvedValue(fx.hold_state);
    fetchPlan.mockResolvedValueOnce(fx.plan_after_refresh);
    fireEvent.click(screen.getByTestId("gp-reload"));
    await waitFor(() => expect(screen.getByTestId("gp-newplan").textContent).toContain("기준가 82,330원(직접 입력)"));
    expect(fetchPlan).toHaveBeenLastCalledWith(planIn);
    expect(text("gp-next")).toContain("관찰: 12/8(화) 종가 81,000원");
    postPlan.mockResolvedValueOnce({ outcome: "recorded", code: "RECORDED", message: "모의 계획을 저장했습니다 — 12/9 09:00 시가부터 적용", request_id: "1".repeat(32), state: fx.hold_state });
    fetchReplay.mockResolvedValueOnce(fx.waiting);
    fireEvent.click(screen.getByTestId("gp-start"));
    await waitFor(() => expect(postPlan).toHaveBeenCalled());
    expect(postPlan.mock.calls[0][0].batch).toBe(fx.plan_after_refresh.batch);
  });

  it("단계표를 다시 계산하지 못한 채 시작하면 그 단계표의 자료판을 보내고 · stale 답이면 단계표를 다시 계산", async () => {
    await showPlan();
    fetchState.mockResolvedValue(fx.hold_state);
    fetchPlan.mockRejectedValueOnce(new Error("요청 시간 초과"));
    fireEvent.click(screen.getByTestId("gp-reload"));
    await waitFor(() => expect(text("gp-msg")).toContain("요청 시간 초과"));
    expect(screen.getByTestId("gp-newplan").textContent).toContain("기준가 82,330원(확정 종가)");
    postPlan.mockResolvedValueOnce({ outcome: "stale", code: "STALE_VIEW", message: "화면을 연 뒤 시세가 새로 들어왔습니다 — 새 값으로 다시 확인해 주세요", request_id: "1".repeat(32), state: fx.hold_state });
    fetchPlan.mockResolvedValueOnce(fx.plan_after_refresh);
    fireEvent.click(screen.getByTestId("gp-start"));
    await waitFor(() => expect(screen.getByTestId("gp-newplan").textContent).toContain("기준가 82,330원(직접 입력)"));
    expect(postPlan.mock.calls[0][0].batch).toBe(fx.plan.batch);
    expect(fx.plan.batch).not.toBe(fx.hold_state.batch);
    expect(text("gp-msg")).toBe("화면을 연 뒤 시세가 새로 들어왔습니다 — 새 값으로 다시 확인해 주세요");
  });

  it("가격 근거 — 같은 날짜의 값이 바뀌면 출처 · 두 확인 칸을 비운다(값이 같으면 그대로)", async () => {
    await open(fx.hold_state);
    const fill = () => {
      fireEvent.change(screen.getByTestId("gp-ev-source"), { target: { value: "증권사 앱 일별 시세" } });
      fireEvent.click(screen.getByTestId("gp-ev-price"));
      fireEvent.click(screen.getByTestId("gp-ev-ex"));
    };
    fill();
    expect((screen.getByTestId("gp-ev-save") as HTMLButtonElement).disabled).toBe(false);
    fetchState.mockResolvedValue(structuredClone(fx.hold_state));
    fireEvent.click(screen.getByTestId("gp-reload"));
    await waitFor(() => expect(fetchState).toHaveBeenCalledTimes(2));
    expect((screen.getByTestId("gp-ev-price") as HTMLInputElement).checked).toBe(true);
    const changed = structuredClone(fx.hold_state);
    changed.evidence.needed[0].close = 83100;
    fetchState.mockResolvedValue(changed);
    fireEvent.click(screen.getByTestId("gp-reload"));
    await waitFor(() => expect(within(screen.getByTestId("gp-evidence")).getByText("83,100")).toBeTruthy());
    expect((screen.getByTestId("gp-ev-price") as HTMLInputElement).checked).toBe(false);
    expect((screen.getByTestId("gp-ev-ex") as HTMLInputElement).checked).toBe(false);
    expect((screen.getByTestId("gp-ev-source") as HTMLInputElement).value).toBe("");
    expect((screen.getByTestId("gp-ev-save") as HTMLButtonElement).disabled).toBe(true);
    fill();
    postEvidence.mockResolvedValueOnce({ outcome: "recorded", code: "RECORDED", message: "가격 근거 2일을 저장했습니다", request_id: "2".repeat(32), state: fx.saved_state });
    fireEvent.click(screen.getByTestId("gp-ev-save"));
    await waitFor(() => expect(postEvidence).toHaveBeenCalled());
    expect(postEvidence.mock.calls[0][0].rows[0]).toEqual(["2026-12-07", 82100, 83600, 81500, 83100]);
  });

  it("결과에서 온 근거 행은 그 결과 응답의 자료판으로 저장(위 상태의 자료판이 아니라)", async () => {
    await open();
    fireEvent.change(screen.getByTestId("gp-in-date"), { target: { value: "2026-12-03" } });
    fireEvent.change(screen.getByTestId("gp-in-budget"), { target: { value: "10000000" } });
    fetchReplay.mockResolvedValueOnce(fx.hold);
    fireEvent.click(screen.getByTestId("gp-calc"));
    await waitFor(() => expect(screen.getByTestId("gp-evidence")).toBeTruthy());
    expect(fx.hold.batch).not.toBe(fx.state.batch);
    fireEvent.change(screen.getByTestId("gp-ev-source"), { target: { value: "증권사 앱 일별 시세" } });
    fireEvent.click(screen.getByTestId("gp-ev-price"));
    fireEvent.click(screen.getByTestId("gp-ev-ex"));
    postEvidence.mockResolvedValueOnce({ outcome: "stale", code: "STALE_VIEW", message: "화면을 연 뒤 시세가 새로 들어왔습니다 — 새 값으로 다시 확인해 주세요", request_id: "2".repeat(32), state: fx.hold_state });
    fetchReplay.mockResolvedValueOnce(fx.hold);
    fireEvent.click(screen.getByTestId("gp-ev-save"));
    await waitFor(() => expect(postEvidence).toHaveBeenCalled());
    expect(postEvidence.mock.calls[0][0].batch).toBe(fx.hold.batch);
    await waitFor(() => expect(fetchReplay).toHaveBeenCalledTimes(2)); // stale 답 → 보고 있던 결과를 지금 자료판으로 다시
  });

  it("사례 결과의 근거 행(고정값)은 가격 근거 칸에 넣지 않는다", async () => {
    await open();
    const c1 = structuredClone(fx.c1);
    (c1.stop as { needed: unknown[] }).needed = [{ ...fx.gap_state.evidence.needed[0] }];
    fetchReplay.mockResolvedValueOnce(c1);
    fireEvent.click(screen.getByTestId("gp-case-c1"));
    await waitFor(() => expect(screen.getByTestId("gp-result")).toBeTruthy());
    expect(screen.queryByTestId("gp-evidence")).toBeNull();
  });
});

describe("검증자 r1 F2 — 가격 근거는 서버가 받는 묶음으로 나눠 저장", () => {
  it("12/8 만 근거가 있고 12/7 · 12/9 가 필요하면 카드 두 개 · 카드마다 그 날짜만 저장", async () => {
    await open(fx.gap_state);
    const cards = screen.getAllByTestId("gp-evidence");
    expect(cards.map((c) => within(c).getByRole("heading").textContent)).toEqual([
      "가격 근거가 필요한 날짜 · 묶음 1/2 · 1일",
      "가격 근거가 필요한 날짜 · 묶음 2/2 · 1일",
    ]);
    expect(cards[0].textContent).toContain("묶음마다 따로 확인해 저장합니다");
    expect(within(cards[1]).getByTestId("gp-ev-ex").parentElement?.textContent).toBe("이 날짜에 분배락이 없었습니다");
    const second = cards[1];
    fireEvent.change(within(second).getByTestId("gp-ev-source"), { target: { value: "증권사 앱 일별 시세" } });
    fireEvent.click(within(second).getByTestId("gp-ev-price"));
    fireEvent.click(within(second).getByTestId("gp-ev-ex"));
    expect((within(cards[0]).getByTestId("gp-ev-save") as HTMLButtonElement).disabled).toBe(true);
    postEvidence.mockResolvedValueOnce({ outcome: "recorded", code: "RECORDED", message: "가격 근거 1일을 저장했습니다", request_id: "5".repeat(32), state: fx.gap_state });
    fireEvent.click(within(second).getByTestId("gp-ev-save"));
    await waitFor(() => expect(postEvidence).toHaveBeenCalled());
    expect(postEvidence.mock.calls[0][0]).toMatchObject({
      rows: [["2026-12-09", 81000, 82000, 80000, 81500]],
      batch: fx.gap_state.batch,
      ex_dates: [],
    });
  });

  it("묶음 = 이어진 거래일(서버의 다음 거래일) · 같은 출처 · 같은 자료판 · 상한 일수 이하", () => {
    const row = (day: string, next_day: string | null, source = "FinanceDataReader", batch: string | null = "B1"): NeedRow => ({
      day, next_day, source, batch, open: 1, high: 1, low: 1, close: 1, fetched_at: null,
    });
    const days = (gs: NeedRow[][]) => gs.map((g) => g.map((r) => r.day.slice(5)));
    const run = [row("2026-12-24", "2026-12-28"), row("2026-12-28", "2026-12-29"), row("2026-12-29", "2026-12-30")];
    expect(days(evidenceGroups(run, 200))).toEqual([["12-24", "12-28", "12-29"]]); // 휴장 · 주말을 건너도 이어짐
    expect(days(evidenceGroups(run, 2))).toEqual([["12-24", "12-28"], ["12-29"]]);
    expect(days(evidenceGroups([run[0], row("2026-12-28", "2026-12-29", "NAVER_FDR"), run[2]], 200))).toEqual([["12-24"], ["12-28"], ["12-29"]]);
    expect(days(evidenceGroups([run[0], row("2026-12-28", "2026-12-29", "FinanceDataReader", "B2")], 200))).toEqual([["12-24"], ["12-28"]]);
    expect(days(evidenceGroups([row("2026-12-24", null), run[1]], 200))).toEqual([["12-24"], ["12-28"]]);
  });
});

describe("검증자 r2 F6 — 보이는 결과는 그 결과를 연 요청으로 다시 계산", () => {
  const retroQ = { base_date: "2026-12-04", end: null, base_price: "82330", step_pct: "2.0", levels: "10", budget: "10000000" };
  const fill = (card: HTMLElement) => {
    fireEvent.change(within(card).getByTestId("gp-ev-source"), { target: { value: "증권사 앱 일별 시세" } });
    fireEvent.click(within(card).getByTestId("gp-ev-price"));
    fireEvent.click(within(card).getByTestId("gp-ev-ex"));
  };

  async function showRetro() {
    await open(fx.gap_state);
    fireEvent.change(screen.getByTestId("gp-in-date"), { target: { value: "2026-12-04" } });
    fireEvent.change(screen.getByTestId("gp-in-price"), { target: { value: "82330" } });
    fireEvent.change(screen.getByTestId("gp-in-budget"), { target: { value: "10000000" } });
    fetchReplay.mockResolvedValueOnce(fx.retro_hold);
    fireEvent.click(screen.getByTestId("gp-calc"));
    await waitFor(() => expect(text("gp-conclusion")).toBe(`보류 — ${fx.retro_hold.stop.reason}`));
    expect(fetchReplay).toHaveBeenLastCalledWith(retroQ);
  }

  it("회고 보류 → 근거 저장마다 같은 회고를 다시 계산 · 남은 날짜만 카드 · 마지막 저장 뒤 평가 결과", async () => {
    await showRetro();
    expect(screen.getAllByTestId("gp-evidence")).toHaveLength(2);
    fill(screen.getAllByTestId("gp-evidence")[0]);
    postEvidence.mockResolvedValueOnce({ outcome: "recorded", code: "RECORDED", message: "가격 근거 1일을 저장했습니다", request_id: "4".repeat(32), state: fx.retro_mid_state });
    fetchReplay.mockResolvedValueOnce(fx.retro_mid);
    fireEvent.click(within(screen.getAllByTestId("gp-evidence")[0]).getByTestId("gp-ev-save"));
    await waitFor(() => expect(text("gp-conclusion")).toBe("전체 −40원 · 12/8(화) 종가 기준")); // 서버 재조회 −40.32원
    expect(fetchReplay).toHaveBeenCalledTimes(2);
    expect(fetchReplay).toHaveBeenLastCalledWith(retroQ);
    expect(postEvidence.mock.calls[0][0].rows).toEqual([["2026-12-07", 82100, 83600, 81500, 83000]]);
    expect(text("gp-msg")).toBe("가격 근거 1일을 저장했습니다");
    const left = screen.getAllByTestId("gp-evidence");
    expect(left).toHaveLength(1);
    expect(within(left[0]).getAllByRole("row").slice(1).map((r) => r.textContent?.slice(0, 9))).toEqual(["12/9(수)81"]);
    fill(left[0]);
    postEvidence.mockResolvedValueOnce({ outcome: "recorded", code: "RECORDED", message: "가격 근거 1일을 저장했습니다", request_id: "5".repeat(32), state: fx.retro_done_state });
    fetchReplay.mockResolvedValueOnce(fx.retro_done);
    fireEvent.click(within(left[0]).getByTestId("gp-ev-save"));
    await waitFor(() => expect(fetchReplay).toHaveBeenCalledTimes(3));
    expect(fetchReplay).toHaveBeenLastCalledWith(retroQ);
    await waitFor(() => expect(text("gp-conclusion")).toContain("12/9(수) 종가 기준"));
    expect(screen.queryByTestId("gp-evidence")).toBeNull();
  });

  it("[다시 읽기] → 같은 회고 요청으로 다시 계산(회고 검산을 다시 누르지 않아도)", async () => {
    await showRetro();
    fetchState.mockResolvedValue(fx.retro_done_state);
    fetchReplay.mockResolvedValueOnce(fx.retro_done);
    fireEvent.click(screen.getByTestId("gp-reload"));
    await waitFor(() => expect(fetchReplay).toHaveBeenCalledTimes(2));
    expect(fetchReplay).toHaveBeenLastCalledWith(retroQ);
    await waitFor(() => expect(text("gp-conclusion")).toContain("12/9(수) 종가 기준"));
    expect(screen.queryByTestId("gp-evidence")).toBeNull();
  });

  it("갱신이 끝나면(묶음 작업 끝) 같은 회고 요청으로 다시 계산", async () => {
    fetchState.mockResolvedValue(fx.gap_state);
    const { rerender } = render(<GridPaperView />);
    await waitFor(() => expect(screen.getByTestId("gp-latest")).toBeTruthy());
    fireEvent.change(screen.getByTestId("gp-in-date"), { target: { value: "2026-12-04" } });
    fireEvent.change(screen.getByTestId("gp-in-price"), { target: { value: "82330" } });
    fireEvent.change(screen.getByTestId("gp-in-budget"), { target: { value: "10000000" } });
    fetchReplay.mockResolvedValueOnce(fx.retro_hold);
    fireEvent.click(screen.getByTestId("gp-calc"));
    await waitFor(() => expect(screen.getByTestId("gp-result")).toBeTruthy());
    hookBusy = true;
    rerender(<GridPaperView />);
    fetchState.mockResolvedValue(fx.retro_done_state);
    fetchReplay.mockResolvedValueOnce(fx.retro_done);
    hookBusy = false;
    rerender(<GridPaperView />);
    await waitFor(() => expect(fetchReplay).toHaveBeenCalledTimes(2));
    expect(fetchReplay).toHaveBeenLastCalledWith(retroQ);
    await waitFor(() => expect(text("gp-conclusion")).toContain("12/9(수) 종가 기준"));
  });

  it("다시 계산을 서버가 거절하면 보이던 결과 · 그 결과의 근거 카드를 뺀다(통신 실패면 남김 = r1)", async () => {
    await showRetro();
    expect(screen.getAllByTestId("gp-evidence")).toHaveLength(2);
    fetchState.mockResolvedValue(fx.retro_done_state);
    fetchReplay.mockResolvedValueOnce({ input_error: "12/4(금) 종가 82,331원은 호가 단위(5원)에 맞지 않음" });
    fireEvent.click(screen.getByTestId("gp-reload"));
    await waitFor(() => expect(screen.queryByTestId("gp-result")).toBeNull());
    expect(fetchReplay).toHaveBeenLastCalledWith(retroQ);
    expect(text("gp-msg")).toBe("12/4(금) 종가 82,331원은 호가 단위(5원)에 맞지 않음 — 보이던 결과는 지금 자료로 다시 계산되지 않아 화면에서 뺐습니다");
    expect(screen.queryByTestId("gp-evidence")).toBeNull(); // retro_done_state 에는 필요한 날짜 없음 · 옛 결과 행도 빠짐
  });

  it("[다시 읽기] 중 누른 사례가 뒤 요청에 밀리면 계획 입력도 바꾸지 않는다", async () => {
    await showRetro();
    let doneState: (v: unknown) => void = () => undefined;
    fetchState.mockReturnValueOnce(new Promise((r) => (doneState = r)));
    fireEvent.click(screen.getByTestId("gp-reload"));
    let doneCase: (v: unknown) => void = () => undefined;
    fetchReplay.mockReturnValueOnce(new Promise((r) => (doneCase = r)));
    fireEvent.click(screen.getByTestId("gp-case-c2"));
    fetchReplay.mockResolvedValueOnce(fx.retro_done);
    doneState(fx.retro_done_state);
    await waitFor(() => expect(text("gp-conclusion")).toContain("12/9(수) 종가 기준"));
    doneCase(fx.c2);
    await new Promise((r) => setTimeout(r, 30));
    expect(text("gp-conclusion")).toContain("12/9(수) 종가 기준");
    expect((screen.getByTestId("gp-in-date") as HTMLInputElement).value).toBe("2026-12-04");
    expect(fetchReplay.mock.calls.map((c) => c[0])).toEqual([retroQ, { case: "c2" }, retroQ]);
  });

  it("사례 결과도 [다시 읽기]에 같은 사례 요청", async () => {
    await open();
    fetchReplay.mockResolvedValue(fx.c1);
    fireEvent.click(screen.getByTestId("gp-case-c1"));
    await waitFor(() => expect(screen.getByTestId("gp-result")).toBeTruthy());
    fireEvent.click(screen.getByTestId("gp-reload"));
    await waitFor(() => expect(fetchReplay).toHaveBeenCalledTimes(2));
    expect(fetchReplay.mock.calls.map((c) => c[0])).toEqual([{ case: "c1" }, { case: "c1" }]);
  });
});
