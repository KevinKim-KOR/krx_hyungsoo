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
});
