// POC7-06(PLAN 판정 Q1 (a) · Q6 (가) · Q7 (a)) — 「주간 ETF 점검」 머리 [최신 자료 갱신] · ② 갱신 줄 · 카드 자리.
// 갱신 hook(useTodayRefresh)은 가짜 — 상태별 문구 · 버튼 막힘 · 시장 자료 갱신 완료 뒤 본문 · 카드 다시 읽기만 본다.
import { describe, it, expect, beforeEach, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";

type Hook = {
  marketRefresh: { refreshUi: Record<string, unknown>; busy: boolean };
  lastStatusRef?: { current: Record<string, unknown> | null };
  vixRetryRunning: boolean;
  all: { phase: string; status: unknown; error: string | null; busy: boolean };
  startAll: () => void;
};
let hook: Hook;
let completed: (() => void) | null = null;
vi.mock("./today/useTodayRefresh", () => ({
  useTodayRefresh: (o: { onMarketCompleted: () => void }) => {
    completed = o.onMarketCompleted;
    return hook;
  },
}));
const fetchStatus = vi.fn();
const postRecord = vi.fn();
vi.mock("@/lib/api/forwardRecord", () => ({
  fetchForwardRecordStatus: (...a: unknown[]) => fetchStatus(...a),
  postForwardRecord: (...a: unknown[]) => postRecord(...a),
}));
// POC7-08 — 선별식 비교 카드는 다시 읽는 차례만 본다(내용은 SelectionCompareCard.test)
const fetchCompare = vi.fn();
vi.mock("@/lib/api/selectionCompare", () => ({
  fetchSelectionCompare: (...a: unknown[]) => fetchCompare(...a),
}));
vi.mock("./today/WeeklyReviewCard", () => ({
  default: ({ gen }: { gen: number }) => <div data-testid="body-gen">{gen}</div>,
}));

import WeeklyEtfCheckView from "./WeeklyEtfCheckView";

const startAll = vi.fn();
const OK_STATUS = {
  now: "2026-11-29T21:50:00+09:00",
  week: { expected: "2026-11-27", w0: "2026-11-27", price_end: "2026-11-27", state: "ready", why: null },
  gate: { ok: true, code: "OK", text: "확정할 수 있습니다", next: "", detail: null, refresh: null },
  deadline: { signal: "2026-11-27", entry_date: "2026-11-30", open_at: "2026-11-30T09:00:00+09:00", passed: false },
  record: { state: "none" },
  names: {},
  bundle_running: false,
};
function setHook(ui: Record<string, unknown>, over: Partial<Hook["all"]> = {}, marketBusy = false) {
  hook = {
    marketRefresh: { refreshUi: ui, busy: marketBusy },
    vixRetryRunning: false,
    all: { phase: "idle", status: null, error: null, busy: false, ...over },
    startAll,
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  completed = null;
  setHook({ kind: "idle" });
  fetchStatus.mockRejectedValue(new Error("down")); // 카드는 이 시험 대상 아님(첫 조회 실패 모양)
  fetchCompare.mockReturnValue(new Promise(() => undefined)); // 비교 카드는 다시 읽는 차례만 셈(응답 없음)
});

const line = () => screen.queryByTestId("wk-refresh-line")?.textContent ?? null;

describe("WeeklyEtfCheckView 머리 갱신", () => {
  it("머리 버튼 = [다시 읽기] [최신 자료 갱신] · 누르면 묶음 작업 시작 · 카드가 본문 위", () => {
    render(<WeeklyEtfCheckView onNavigate={() => undefined} />);
    const buttons = Array.from(document.querySelectorAll(".ec-head button")).map((b) => b.textContent);
    expect(buttons).toEqual(["다시 읽기", "최신 자료 갱신"]);
    fireEvent.click(screen.getByTestId("wk-refresh"));
    expect(startAll).toHaveBeenCalledTimes(1);
    const card = screen.getByTestId("fr-card");
    const body = screen.getByTestId("body-gen");
    expect(card.compareDocumentPosition(body) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(line()).toBeNull();
  });

  it.each([
    [{ kind: "starting" }, {}, "② 시장 자료 갱신을 시작하는 중...", false],
    [{ kind: "running", refreshId: "r" }, {}, "② 시장 자료 갱신 중입니다(약 수 분 · 다른 메뉴에 다녀와도 이어서 보입니다)", false],
    [{ kind: "failed", message: "가격 수집 실패" }, {}, "② 시장 자료 갱신 실패: 가격 수집 실패", true],
    [{ kind: "blocked", message: "전일 자료 보충이 도는 중입니다." }, {}, "② 전일 자료 보충이 도는 중입니다. 끝난 뒤 다시 누르세요", true],
    [{ kind: "cooldown", cooldownRemainingSeconds: 600 }, {}, "② 시장 자료는 대기 중입니다(6시간 간격) — 다음 갱신 가능 약 10분 뒤", false],
    [{ kind: "idle" }, { busy: true, phase: "running" }, "최신 자료 갱신 중입니다(⓪ 빠른 시세 · ① 보유 현재가 → ② 시장 자료)", false],
    [{ kind: "idle" }, { phase: "failed", error: "끊김" }, "자료 갱신 상태를 확인하지 못했습니다: 끊김", true],
    [
      { kind: "idle" },
      { phase: "failed", error: "상태 확인 시간이 너무 길어졌습니다. 잠시 후 [요약 다시 읽기]로 확인하세요." },
      "자료 갱신 상태를 확인하지 못했습니다: 상태 확인 시간이 너무 길어졌습니다. 잠시 후 [다시 읽기]로 확인하세요.",
      true,
    ],
  ])("② 줄 %o", (ui, all, text, warn) => {
    setHook(ui, all);
    render(<WeeklyEtfCheckView onNavigate={() => undefined} />);
    expect(line()).toBe(text);
    expect(screen.getByTestId("wk-refresh-line").className.includes("tc-warn")).toBe(warn);
  });

  it("대기 중 · 서버가 준 다음 가능 시각", () => {
    setHook(
      { kind: "cooldown", cooldownRemainingSeconds: 600 },
      { status: { steps: { market: { next_available_at: "2026-11-29T13:31:12Z" } } } },
    );
    render(<WeeklyEtfCheckView onNavigate={() => undefined} />);
    expect(line()).toBe("② 시장 자료는 대기 중입니다(6시간 간격) — 다음 갱신 가능 11/29 22:31");
  });

  it("갱신 중이면 머리 버튼 · 카드 확정 모두 막음 · 끝나면 카드를 다시 읽음(실패여도)", async () => {
    fetchStatus.mockResolvedValue(OK_STATUS);
    setHook({ kind: "running", refreshId: "r" }, {}, true);
    const { rerender } = render(<WeeklyEtfCheckView onNavigate={() => undefined} />);
    const b = screen.getByTestId("wk-refresh") as HTMLButtonElement;
    expect(b.disabled).toBe(true);
    expect(b.textContent).toBe("자료 갱신 중...");
    await waitFor(() => expect(screen.getByTestId("fr-conclusion").textContent).toBe("지금은 확정할 수 없습니다 — 최신 자료 갱신이 진행 중입니다"));
    expect((screen.getByTestId("fr-confirm") as HTMLButtonElement).disabled).toBe(true);
    expect(fetchStatus).toHaveBeenCalledTimes(1);
    setHook({ kind: "failed", message: "가격 수집 실패" });
    rerender(<WeeklyEtfCheckView onNavigate={() => undefined} />);
    await waitFor(() => expect(fetchStatus).toHaveBeenCalledTimes(2));
    expect(screen.getByTestId("body-gen").textContent).toBe("0"); // 본문은 성공 완료 때만
  });

  it("시장 자료 갱신 완료 → 본문 · 카드 다시 읽기 · 상단 줄은 카드의 실제 결과(읽는 중 → 성공)", async () => {
    fetchStatus.mockResolvedValueOnce(OK_STATUS);
    render(<WeeklyEtfCheckView onNavigate={() => undefined} />);
    await waitFor(() => expect(fetchStatus).toHaveBeenCalledTimes(1));
    expect(screen.getByTestId("body-gen").textContent).toBe("0");
    let finish!: (v: unknown) => void;
    fetchStatus.mockReturnValueOnce(new Promise((r) => (finish = r)));
    setHook({ kind: "completed", refreshId: "r", note: "보유 개별주 1개 실패" });
    await act(async () => completed!());
    expect(screen.getByTestId("body-gen").textContent).toBe("1");
    await waitFor(() => expect(fetchStatus).toHaveBeenCalledTimes(2));
    expect(line()).toBe("② 시장 자료 갱신 완료 · 전향 기록 상태를 새 자료로 다시 읽는 중...");
    await act(async () => finish(OK_STATUS));
    expect(line()).toBe("② 시장 자료 갱신 완료 · 전향 기록 상태를 새 자료로 다시 읽었습니다");
    // 실패 사유는 다음 줄 — 「오늘의 투자 점검」과 같은 말(refreshFailureLines)
    expect(screen.getByTestId("wk-refresh-other").textContent).toBe("확인 필요: 보유 개별주 1개 실패");
  });

  it("검증 r1 F4 — 갱신 뒤 카드 다시 읽기 실패면 상단도 실패 · [다시 읽기]로 성공하면 바뀜", async () => {
    fetchStatus.mockResolvedValueOnce(OK_STATUS);
    render(<WeeklyEtfCheckView onNavigate={() => undefined} />);
    await waitFor(() => expect(fetchStatus).toHaveBeenCalledTimes(1));
    fetchStatus.mockRejectedValueOnce(new Error("down"));
    setHook({ kind: "completed", refreshId: "r", note: null });
    await act(async () => completed!());
    await waitFor(() => expect(screen.getByTestId("fr-stale")).toBeTruthy());
    expect(line()).toBe("② 시장 자료 갱신 완료 · 전향 기록 상태는 다시 읽지 못했습니다(위 [다시 읽기])");
    expect(screen.getByTestId("wk-refresh-line").className).toContain("tc-warn");
    expect((screen.getByTestId("fr-confirm") as HTMLButtonElement).disabled).toBe(true);
    fetchStatus.mockResolvedValueOnce(OK_STATUS);
    fireEvent.click(screen.getByText("다시 읽기"));
    await waitFor(() => expect(line()).toBe("② 시장 자료 갱신 완료 · 전향 기록 상태를 새 자료로 다시 읽었습니다"));
    expect(screen.getByTestId("wk-refresh-line").className).not.toContain("tc-warn");
  });

  it("검증 r2 F8 — 갱신 뒤 [다시 읽기]를 누르면 카드가 조회 중인 동안 상단도 '읽는 중'", async () => {
    fetchStatus.mockResolvedValueOnce(OK_STATUS);
    render(<WeeklyEtfCheckView onNavigate={() => undefined} />);
    await waitFor(() => expect(fetchStatus).toHaveBeenCalledTimes(1));
    fetchStatus.mockResolvedValueOnce(OK_STATUS);
    setHook({ kind: "completed", refreshId: "r", note: null });
    await act(async () => completed!());
    await waitFor(() => expect(line()).toBe("② 시장 자료 갱신 완료 · 전향 기록 상태를 새 자료로 다시 읽었습니다"));
    let finish!: (v: unknown) => void;
    fetchStatus.mockReturnValueOnce(new Promise((r) => (finish = r)));
    fireEvent.click(screen.getByText("다시 읽기"));
    await waitFor(() => expect(line()).toBe("② 시장 자료 갱신 완료 · 전향 기록 상태를 새 자료로 다시 읽는 중..."));
    expect((screen.getByTestId("fr-confirm") as HTMLButtonElement).disabled).toBe(true);
    await act(async () => finish(OK_STATUS));
    expect(line()).toBe("② 시장 자료 갱신 완료 · 전향 기록 상태를 새 자료로 다시 읽었습니다");
  });

  it("반박 검토 r2 D2 — 확정 중 상단 '확정하는 중' · [다시 읽기]는 확정 뒤 · 그 다시 읽기 실패면 상단 · 카드 · 안내가 같은 말", async () => {
    fetchStatus.mockResolvedValueOnce(OK_STATUS);
    render(<WeeklyEtfCheckView onNavigate={() => undefined} />);
    await waitFor(() => expect(fetchStatus).toHaveBeenCalledTimes(1));
    fetchStatus.mockResolvedValueOnce(OK_STATUS);
    setHook({ kind: "completed", refreshId: "r", note: null });
    await act(async () => completed!());
    await waitFor(() => expect(line()).toBe("② 시장 자료 갱신 완료 · 전향 기록 상태를 새 자료로 다시 읽었습니다"));
    let done!: (v: unknown) => void;
    postRecord.mockReturnValue(new Promise((r) => (done = r)));
    fireEvent.click(screen.getByTestId("fr-confirm"));
    await waitFor(() => expect(line()).toBe("② 시장 자료 갱신 완료 · 전향 기록을 확정하는 중..."));
    fireEvent.click(screen.getByText("다시 읽기")); // 확정 뒤로 미뤄짐
    expect(fetchStatus).toHaveBeenCalledTimes(2);
    fetchStatus.mockRejectedValueOnce(new Error("down"));
    const recorded = {
      ...OK_STATUS,
      record: {
        state: "ok",
        kind: "prospective",
        confirmed_at: "2026-11-29T21:56:42+09:00",
        entry_open_at: "2026-11-30T09:00:00+09:00",
        refresh: null,
        ranges: {},
      },
    };
    await act(async () => done({ outcome: "recorded", code: "RECORDED", message: "전향 기록을 확정했습니다", status: recorded }));
    await waitFor(() => expect(line()).toBe("② 시장 자료 갱신 완료 · 전향 기록 상태는 다시 읽지 못했습니다(위 [다시 읽기])"));
    expect(fetchStatus).toHaveBeenCalledTimes(3);
    expect(screen.getByTestId("fr-conclusion").textContent).toBe("11/27(금) 주 전향 기록 확정됨 · 11/29 21:56(마감 전)");
    expect(screen.getByTestId("fr-note").textContent).toBe("전향 기록을 확정했습니다.");
    expect(screen.getByTestId("fr-stale")).toBeTruthy();
  });

  it("반박 검토 r2 — 확정 중에 갱신이 끝나면: 상단은 '읽는 중'(확정 응답은 갱신 전 시작이라 상단에 안 씀) → 확정 뒤 조회 결과", async () => {
    fetchStatus.mockResolvedValueOnce(OK_STATUS);
    render(<WeeklyEtfCheckView onNavigate={() => undefined} />);
    await waitFor(() => expect((screen.getByTestId("fr-confirm") as HTMLButtonElement).disabled).toBe(false));
    let done!: (v: unknown) => void;
    postRecord.mockReturnValue(new Promise((r) => (done = r)));
    fireEvent.click(screen.getByTestId("fr-confirm"));
    setHook({ kind: "completed", refreshId: "r2", note: null });
    await act(async () => completed!());
    expect(fetchStatus).toHaveBeenCalledTimes(1); // 카드 다시 읽기는 확정 뒤로
    expect(line()).toBe("② 시장 자료 갱신 완료 · 전향 기록 상태를 새 자료로 다시 읽는 중...");
    let later!: (v: unknown) => void;
    fetchStatus.mockReturnValueOnce(new Promise((r) => (later = r)));
    await act(async () => done({ outcome: "stale", code: "STALE_VIEW", message: "", status: OK_STATUS }));
    expect(fetchStatus).toHaveBeenCalledTimes(2);
    expect(line()).toBe("② 시장 자료 갱신 완료 · 전향 기록 상태를 새 자료로 다시 읽는 중...");
    await act(async () => later(OK_STATUS));
    expect(line()).toBe("② 시장 자료 갱신 완료 · 전향 기록 상태를 새 자료로 다시 읽었습니다");
    expect(screen.getByTestId("fr-note").textContent).toBe("화면을 연 뒤 자료가 바뀌었습니다 — 새 상태를 확인하고 다시 누르세요.");
  });

  it("검증 r3 F11 — 갱신 뒤 조회가 서버 최소 응답이면 상단도 '다시 읽지 못했습니다'", async () => {
    fetchStatus.mockResolvedValueOnce(OK_STATUS);
    render(<WeeklyEtfCheckView onNavigate={() => undefined} />);
    await waitFor(() => expect(fetchStatus).toHaveBeenCalledTimes(1));
    fetchStatus.mockResolvedValueOnce({
      ...OK_STATUS,
      status_error: "상태를 만들지 못함(RuntimeError)",
      gate: { ok: false, code: "UNKNOWN", text: "자료 준비 여부를 확인할 수 없습니다", next: "", detail: null, refresh: null },
      deadline: null,
      record: null,
    });
    setHook({ kind: "completed", refreshId: "r", note: null });
    await act(async () => completed!());
    await waitFor(() => expect(line()).toBe("② 시장 자료 갱신 완료 · 전향 기록 상태는 다시 읽지 못했습니다(위 [다시 읽기])"));
    expect(screen.getByTestId("fr-stale")).toBeTruthy();
    expect((screen.getByTestId("fr-confirm") as HTMLButtonElement).disabled).toBe(true);
  });

  it("갱신 완료의 일부 실패 = 「오늘의 투자 점검」과 같은 쉬운 말 두 줄 · 개발용 사유 글(price_partial_failure)은 안 보임", async () => {
    fetchStatus.mockResolvedValue(OK_STATUS);
    render(<WeeklyEtfCheckView onNavigate={() => undefined} />);
    await waitFor(() => expect(fetchStatus).toHaveBeenCalledTimes(1));
    const summary = "price_partial_failure: fail=8 · 시장 흐름 자료 일부를 갱신하지 못했습니다(투자자 수급(가져오기 실행 실패))";
    setHook({ kind: "completed", refreshId: "r", note: summary });
    hook.lastStatusRef = { current: { status: "completed", price_fail_count: 8, error_summary: summary } };
    await act(async () => completed!());
    await waitFor(() => expect(line()).toBe("② 시장 자료 갱신 완료 · 전향 기록 상태를 새 자료로 다시 읽었습니다"));
    expect(screen.getByTestId("wk-refresh-line").className).not.toContain("tc-warn");
    expect(screen.getByTestId("wk-refresh-etf").textContent).toBe("ETF 가격 8건은 이번에 갱신하지 못했습니다.");
    expect(screen.getByTestId("wk-refresh-other").textContent).toBe(
      "그 밖의 확인 필요: 시장 흐름 자료 일부를 갱신하지 못했습니다(투자자 수급(가져오기 실행 실패))",
    );
    expect(screen.getByTestId("wk-refresh-etf").className).toContain("tc-warn");
    expect(document.body.textContent).not.toContain("price_partial_failure");
  });

  it("갱신 완료 전에는 카드 조회 결과가 상단 줄을 만들지 않음(첫 조회 실패 포함)", async () => {
    render(<WeeklyEtfCheckView onNavigate={() => undefined} />);
    await waitFor(() => expect(screen.getByTestId("fr-conclusion").textContent).toBe("전향 기록 상태를 읽지 못했습니다"));
    expect(line()).toBeNull();
  });

  it("POC7-08 — 선별식 비교 카드 = 전향 기록 바로 아래 · 본문 위 · [다시 읽기] · 갱신 시작 · 갱신 끝 · 확정 끝마다 다시 읽음", async () => {
    fetchStatus.mockResolvedValue(OK_STATUS);
    const { rerender } = render(<WeeklyEtfCheckView onNavigate={() => undefined} />);
    await waitFor(() => expect(fetchCompare).toHaveBeenCalledTimes(1));
    const fr = screen.getByTestId("fr-card");
    const sc = screen.getByTestId("sc-card");
    const body = screen.getByTestId("body-gen");
    expect(fr.compareDocumentPosition(sc) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(sc.compareDocumentPosition(body) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    fireEvent.click(screen.getByText("다시 읽기"));
    await waitFor(() => expect(fetchCompare).toHaveBeenCalledTimes(2));
    // 갱신 시작 = 앞 응답을 버리고 갱신 중 상태를 다시 읽음 · 끝 = 새 자료로 다시 읽음
    setHook({ kind: "running", refreshId: "r" }, {}, true);
    rerender(<WeeklyEtfCheckView onNavigate={() => undefined} />);
    await waitFor(() => expect(fetchCompare).toHaveBeenCalledTimes(3));
    setHook({ kind: "idle" });
    rerender(<WeeklyEtfCheckView onNavigate={() => undefined} />);
    await waitFor(() => expect(fetchCompare).toHaveBeenCalledTimes(4));
    // 같은 자료에서 확정이 새로 생김 = 확정 끝난 뒤 다시 읽음(판정 §2-3)
    await waitFor(() => expect((screen.getByTestId("fr-confirm") as HTMLButtonElement).disabled).toBe(false));
    let done!: (v: unknown) => void;
    postRecord.mockReturnValue(new Promise((r) => (done = r)));
    fireEvent.click(screen.getByTestId("fr-confirm"));
    expect(fetchCompare).toHaveBeenCalledTimes(4);
    const recorded = {
      ...OK_STATUS,
      record: {
        state: "ok",
        kind: "prospective",
        confirmed_at: "2026-11-29T21:56:42+09:00",
        entry_open_at: "2026-11-30T09:00:00+09:00",
        refresh: null,
        ranges: {},
      },
    };
    await act(async () => done({ outcome: "recorded", code: "RECORDED", message: "전향 기록을 확정했습니다", status: recorded }));
    await waitFor(() => expect(fetchCompare).toHaveBeenCalledTimes(5));
  });

  it("POC7-08 — 확정 응답을 놓쳐 카드가 다시 읽은 뒤에도 선별식 비교를 다시 읽음", async () => {
    fetchStatus.mockResolvedValue(OK_STATUS);
    render(<WeeklyEtfCheckView onNavigate={() => undefined} />);
    await waitFor(() => expect((screen.getByTestId("fr-confirm") as HTMLButtonElement).disabled).toBe(false));
    const n = fetchCompare.mock.calls.length;
    postRecord.mockRejectedValue(new Error("network"));
    fireEvent.click(screen.getByTestId("fr-confirm"));
    await waitFor(() => expect(fetchCompare.mock.calls.length).toBe(n + 1));
  });

  it("POC7-08 — 비교 조회는 전향 기록 조회가 끝난 뒤에만(겹쳐 그 조회를 늦추지 않게) · 실패로 끝나도 읽음", async () => {
    let finish!: (v: unknown) => void;
    fetchStatus.mockReturnValueOnce(new Promise((r) => (finish = r)));
    render(<WeeklyEtfCheckView onNavigate={() => undefined} />);
    await waitFor(() => expect(fetchStatus).toHaveBeenCalledTimes(1));
    expect(fetchCompare).not.toHaveBeenCalled();
    expect(screen.getByTestId("sc-state").textContent).toBe("위 전향 기록을 읽은 뒤 이번 주 후보를 계산합니다.");
    await act(async () => finish(OK_STATUS));
    await waitFor(() => expect(fetchCompare).toHaveBeenCalledTimes(1));
    // [다시 읽기] — 전향 기록을 다시 읽는 동안은 비교를 읽지 않고, 끝나면(실패여도) 읽음
    let again!: (v: unknown) => void;
    fetchStatus.mockReturnValueOnce(new Promise((_, rej) => (again = () => rej(new Error("down")))));
    fireEvent.click(screen.getByText("다시 읽기"));
    await waitFor(() => expect(fetchStatus).toHaveBeenCalledTimes(2));
    expect(fetchCompare).toHaveBeenCalledTimes(1);
    await act(async () => again(undefined));
    await waitFor(() => expect(fetchCompare).toHaveBeenCalledTimes(2));
  });

  // 검증자 r1 F1 · 판정 §2-3 — 재조회가 시작된 시점부터 앞 비교 요청의 늦은 응답은 화면에 쓰지 않는다(계기 전부)
  // 앞 응답 = 확정 기록 '후보 파일만 있음'(갱신 중에도 보이는 줄) · 새 응답 = '아직 없음'
  function cmpStatus(text: string) {
    const old = text === "앞 응답";
    return {
      status_error: null,
      now: "2026-12-01T21:00:00+09:00",
      week: OK_STATUS.week,
      gate: OK_STATUS.gate,
      price_end: "2026-11-27",
      bundle_running: false,
      record: { state: old ? "unsealed" : "none" },
      names: {},
      lock: null,
      compare: { state: "blocked", code: "X", text, detail: null },
      match: { state: "na", why: null, cells: [] },
    };
  }
  type Trigger = "다시 읽기" | "시장 자료 갱신 완료" | "갱신 시작" | "갱신 끝" | "확정 시작";
  it.each<Trigger>(["다시 읽기", "시장 자료 갱신 완료", "갱신 시작", "갱신 끝", "확정 시작"])(
    "F1 — %s: 그 앞에 보낸 비교 응답이 늦게 와도 쓰지 않고, 새 응답만 보임",
    async (trigger) => {
      const pend: ((v: unknown) => void)[] = [];
      fetchCompare.mockImplementation(() => new Promise((r) => pend.push(r)));
      fetchStatus.mockResolvedValue(OK_STATUS);
      const view = () => <WeeklyEtfCheckView onNavigate={() => undefined} />;
      const { rerender } = render(view());
      await waitFor(() => expect(pend).toHaveLength(1)); // 첫 비교 요청이 날아가는 중
      const sc = () => screen.getByTestId("sc-card").textContent ?? "";
      let forwardDone: ((v: unknown) => void) | null = null;
      if (trigger !== "갱신 시작" && trigger !== "확정 시작") {
        // 이 계기들만 전향 기록을 다시 읽는다(확정 시작은 확정 응답 · 갱신 시작은 비교 카드 자신) — 쓰이지 않을 대기를 남기지 않음
        fetchStatus.mockReturnValueOnce(new Promise((r) => (forwardDone = r)));
      }
      let posted: ((v: unknown) => void) | null = null;
      if (trigger === "다시 읽기") fireEvent.click(screen.getByText("다시 읽기"));
      if (trigger === "시장 자료 갱신 완료") {
        setHook({ kind: "completed", refreshId: "r", note: null });
        await act(async () => completed!());
      }
      if (trigger === "갱신 시작" || trigger === "갱신 끝") {
        setHook({ kind: "running", refreshId: "r" }, {}, true);
        rerender(view());
        await waitFor(() => expect(pend).toHaveLength(2)); // 갱신 시작 = 비교 카드가 스스로 다시 읽음
      }
      if (trigger === "갱신 끝") {
        setHook({ kind: "idle" });
        rerender(view());
      }
      if (trigger === "확정 시작") {
        postRecord.mockReturnValue(new Promise((r) => (posted = r)));
        fireEvent.click(screen.getByTestId("fr-confirm"));
      }
      // 재조회 시작 뒤 그 앞에 보낸 요청(들)의 응답이 도착(갱신 시작 = 첫 요청만 앞 요청 · 둘째는 갱신 중 다시 읽기)
      const before = trigger === "갱신 시작" ? pend.slice(0, 1) : pend.slice();
      await act(async () => before.forEach((r) => r(cmpStatus("앞 응답"))));
      expect(sc()).not.toContain("앞 응답");
      expect(sc()).not.toContain("후보 파일만 있음");
      // 전향 기록 쪽이 끝나면 새 비교 요청 → 그 응답만 보임
      const n = trigger === "갱신 시작" ? 1 : pend.length;
      if (trigger === "확정 시작") {
        await act(async () =>
          posted!({ outcome: "recorded", code: "RECORDED", message: "전향 기록을 확정했습니다", status: OK_STATUS }),
        );
      } else if (forwardDone) {
        await act(async () => forwardDone!(OK_STATUS));
      }
      await waitFor(() => expect(pend.length).toBeGreaterThan(n));
      await act(async () => pend[pend.length - 1](cmpStatus("새 응답")));
      await waitFor(() => expect(sc()).toContain("이 주 확정 기록: 아직 없음"));
      if (trigger === "갱신 시작") {
        expect(sc()).toContain("최신 자료 갱신 중 — 끝나면 새 자료로 다시 계산합니다");
      } else {
        expect(sc()).toContain("새 응답");
      }
      expect(sc()).not.toContain("앞 응답");
      expect(sc()).not.toContain("후보 파일만 있음");
    },
  );

  // 반박 검토(r1 정정) — 확정 처리 중이라 전향 기록 카드가 다시 읽기를 미뤄도, 화면이 다시 읽기로 결정한 자리에서 번호가 오른다
  type Deferred = "다시 읽기" | "갱신 끝" | "시장 자료 갱신 완료";
  it.each<Deferred>(["다시 읽기", "갱신 끝", "시장 자료 갱신 완료"])(
    "F1 — 확정 중에 온 %s: 미뤄진 재조회여도 그 앞 비교 응답을 쓰지 않음 · 확정 뒤 새 응답",
    async (trigger) => {
      const pend: ((v: unknown) => void)[] = [];
      fetchCompare.mockImplementation(() => new Promise((r) => pend.push(r)));
      fetchStatus.mockResolvedValue(OK_STATUS);
      const view = () => <WeeklyEtfCheckView onNavigate={() => undefined} />;
      const { rerender } = render(view());
      await waitFor(() => expect(pend).toHaveLength(1));
      await act(async () => pend[0](cmpStatus("첫 응답")));
      const sc = () => screen.getByTestId("sc-card").textContent ?? "";
      await waitFor(() => expect(sc()).toContain("첫 응답"));
      let posted!: (v: unknown) => void;
      postRecord.mockReturnValue(new Promise((r) => (posted = r)));
      fireEvent.click(screen.getByTestId("fr-confirm"));
      setHook({ kind: "running", refreshId: "r" }, {}, true); // 확정 중 갱신 시작 → 비교 카드가 스스로 요청
      rerender(view());
      await waitFor(() => expect(pend).toHaveLength(2));
      if (trigger === "다시 읽기") fireEvent.click(screen.getByText("다시 읽기"));
      if (trigger === "갱신 끝") {
        setHook({ kind: "idle" });
        rerender(view());
      }
      if (trigger === "시장 자료 갱신 완료") {
        // 묶음 작업은 아직 도는 중(바쁨 유지) · 시장 자료 단계만 끝남 — 갱신 끝 신호 없이 이 계기만으로 번호가 올라야 함
        setHook({ kind: "completed", refreshId: "r", note: null }, { busy: true, phase: "running" });
        rerender(view());
        await act(async () => completed!());
      }
      expect(fetchStatus).toHaveBeenCalledTimes(1); // 전향 기록 카드는 확정 중이라 다시 읽기를 미룸
      await act(async () => pend[1](cmpStatus("앞 응답")));
      expect(sc()).not.toContain("앞 응답");
      expect(sc()).not.toContain("후보 파일만 있음");
      expect(screen.getByTestId("sc-rereading")).toBeInTheDocument();
      if (trigger === "갱신 끝") {
        // 갱신이 끝난 화면 — 갱신 중 요청의 사유가 남지 않음
        expect(sc()).not.toContain("최신 자료 갱신 중");
      }
      await act(async () =>
        posted({ outcome: "recorded", code: "RECORDED", message: "전향 기록을 확정했습니다", status: OK_STATUS }),
      );
      // 확정 뒤 미뤄 둔 다시 읽기까지 끝나면 마지막 비교 요청의 응답만 보임(새 응답 표식 = 갱신 중에도 보이는 기록 줄)
      const fresh = { ...cmpStatus("새 응답"), record: { state: "broken", why: "x" } };
      const mark = "이 주 확정 기록을 읽지 못했습니다";
      for (let i = 0; i < 6 && !sc().includes(mark); i += 1) {
        const k = pend.length;
        await waitFor(() => expect(pend.length).toBeGreaterThanOrEqual(k));
        await act(async () => pend[pend.length - 1](fresh));
      }
      await waitFor(() => expect(sc()).toContain(mark));
      if (trigger === "갱신 끝") expect(sc()).toContain("새 응답"); // 갱신이 끝난 화면만 비교 사유가 보임
      expect(sc()).not.toContain("앞 응답");
      expect(sc()).not.toContain("후보 파일만 있음");
    },
  );
});
