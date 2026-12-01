// POC7-06(PLAN §0 · 목업 V1 S1 ~ S17) — '이번 주 전향 기록' 카드: 상태별 결론 · 버튼 · 네 칸 · 확정 결과 · 결과 모름 ·
// 첫 조회 실패 · 다시 읽기 실패(앞 값 + 확정 막음). API 는 가짜(고정 응답).
import { describe, it, expect, beforeEach, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ForwardPostResult, ForwardStatus } from "@/lib/api/forwardRecord";
import { ApiRequestError } from "@/lib/api/core";

const fetchStatus = vi.fn();
const post = vi.fn();
vi.mock("@/lib/api/forwardRecord", () => ({
  fetchForwardRecordStatus: (...a: unknown[]) => fetchStatus(...a),
  postForwardRecord: (...a: unknown[]) => post(...a),
}));

import ForwardRecordCard, { mdw } from "./ForwardRecordCard";

const REFRESH = {
  refresh_id: "r1",
  status: "completed",
  started_at: "2026-11-29T07:29:07Z",
  finished_at: "2026-11-29T07:31:12Z",
  attempted: 1214,
  success: 1206,
  fail: 8,
};

function st(over: Partial<ForwardStatus> = {}): ForwardStatus {
  return {
    now: "2026-11-29T21:50:00+09:00",
    week: { expected: "2026-11-27", w0: "2026-11-27", price_end: "2026-11-27", state: "ready", why: null },
    gate: { ok: true, code: "OK", text: "확정할 수 있습니다", next: "", detail: null, refresh: REFRESH },
    deadline: { signal: "2026-11-27", entry_date: "2026-11-30", open_at: "2026-11-30T09:00:00+09:00", passed: false },
    record: { state: "none" },
    names: {},
    bundle_running: false,
    ...over,
  };
}

const OK_RECORD = {
  state: "ok" as const,
  kind: "prospective" as const,
  confirmed_at: "2026-11-29T21:56:42+09:00",
  entry_open_at: "2026-11-30T09:00:00+09:00",
  refresh: { id: "r1", finished_at: "2026-11-29T07:31:12Z", price_fail_count: 8 },
  ranges: { high: { base: ["395290"], exp: ["266390"] }, small: { base: ["458760"], exp: ["326230"] } },
};

function gate(code: ForwardStatus["gate"]["code"], text: string, next = "다음 할 일", detail: string | null = null) {
  return { ok: false, code, text, next, detail, refresh: REFRESH };
}

const conclusion = () => screen.getByTestId("fr-conclusion").textContent;
const button = () => screen.queryByTestId("fr-confirm") as HTMLButtonElement | null;

async function show(s: ForwardStatus, props: { gen?: number; refreshBusy?: boolean } = {}) {
  fetchStatus.mockResolvedValue(s);
  render(<ForwardRecordCard gen={props.gen ?? 0} refreshBusy={props.refreshBusy ?? false} />);
  await waitFor(() => expect(conclusion()).not.toContain("읽는 중"));
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("ForwardRecordCard", () => {
  it("mdw — 날짜와 요일", () => {
    expect(mdw("2026-11-27")).toBe("11/27(금)");
    expect(mdw("2026-11-30")).toBe("11/30(월)");
    expect(mdw(null)).toBe("확인 불가");
  });

  it("S1 확정 가능 — 결론 · 버튼 · 네 칸", async () => {
    await show(st());
    expect(conclusion()).toBe("11/27(금) 주 기록을 확정할 수 있습니다 · 마감 11/30(월) 09:00");
    expect(button()?.disabled).toBe(false);
    const dl = screen.getByTestId("fr-card").querySelector("dl")!.textContent!;
    expect(dl).toContain("11/27(금) 장 마감");
    expect(dl).toContain("11/27(금) · 마지막 시장 자료 갱신 11/29 16:31 완료 · 1,214개 중 8개는 가격을 받지 못함");
    expect(dl).toContain("11/30(월) 09:00 — 이 시각 전에 확정해야 '전향' 기록");
    expect(screen.getByTestId("fr-state").textContent).toBe("아직 확정하지 않음");
  });

  it("확정 — 화면이 본 기준 주 · 갱신 id 를 보내고 결과 상태로 바뀜(S6 · 후보 이름)", async () => {
    await show(st());
    const result: ForwardPostResult = {
      outcome: "recorded",
      code: "RECORDED",
      message: "",
      status: st({ record: OK_RECORD, names: { "395290": "HANARO Fn K-POP&미디어" } }),
    };
    post.mockResolvedValue(result);
    fireEvent.click(button()!);
    await waitFor(() => expect(screen.getByTestId("fr-note").textContent).toBe("전향 기록을 확정했습니다."));
    expect(post).toHaveBeenCalledWith({ signal: "2026-11-27", refresh_id: "r1" });
    expect(conclusion()).toBe("11/27(금) 주 전향 기록 확정됨 · 11/29 21:56(마감 전)");
    expect(button()).toBeNull();
    expect(screen.getByTestId("fr-card").textContent).toContain("확정에 쓴 시장 자료 갱신 11/29 16:31 완료 · 가격 못 받음 8개");
    expect(screen.getByText("HANARO Fn K-POP&미디어(395290)")).toBeTruthy();
    expect(screen.getByText("266390")).toBeTruthy(); // 이름 없는 코드는 코드만
  });

  it("확정하는 중 — 버튼이 막히고 문구가 바뀜(S10)", async () => {
    await show(st());
    let done!: (v: ForwardPostResult) => void;
    post.mockReturnValue(new Promise<ForwardPostResult>((r) => (done = r)));
    fireEvent.click(button()!);
    await waitFor(() => expect(button()?.textContent).toBe("확정하는 중..."));
    expect(button()?.disabled).toBe(true);
    expect(conclusion()).toBe("11/27(금) 주 기록을 확정하는 중입니다");
    await act(async () => done({ outcome: "already", code: "ALREADY", message: "", status: st({ record: OK_RECORD }) }));
    expect(screen.getByTestId("fr-note").textContent).toContain("이미 확정된 기록");
  });

  it.each([
    ["stale", "화면을 연 뒤 자료가 바뀌었습니다"],
    ["busy", "다른 곳(명령어 등)에서 같은 기록을 확정하는 중"],
    ["deadline", "마감이 지나 화면에서 전향 기록으로 확정할 수 없습니다"],
    ["refused", "확정하지 않았습니다 — 사유 글"],
    ["error", "확인이 필요합니다 — 사유 글"],
  ] as const)("확정 결과 %s 는 경고 문구", async (outcome, text) => {
    await show(st());
    post.mockResolvedValue({ outcome, code: "X", message: "사유 글", status: st() });
    fireEvent.click(button()!);
    await waitFor(() => expect(screen.getByTestId("fr-note").textContent).toContain(text));
    expect(screen.getByTestId("fr-note").className).toContain("tc-warn");
  });

  it("POC7-08 M5 — 확정한 후보 접힘의 식 이름 = 「1개월 수익률 순위」 · 「고정 50:50(비교용)」", async () => {
    await show(st({ record: OK_RECORD, names: { "395290": "HANARO Fn K-POP&미디어" } }));
    const heads = Array.from(screen.getByTestId("fr-card").querySelectorAll(".fr-picks h4")).map((h) => h.textContent);
    expect(heads).toEqual([
      "많이 오른 범위 · 1개월 수익률 순위",
      "많이 오른 범위 · 고정 50:50(비교용)",
      "소폭 오른 범위 · 1개월 수익률 순위",
      "소폭 오른 범위 · 고정 50:50(비교용)",
    ]);
    expect(screen.getByTestId("fr-card").textContent).not.toMatch(/지금 방식|실험 방식/);
  });

  it("응답을 놓치면 결과 모름 → 상태를 다시 읽어 보임(S11)", async () => {
    await show(st());
    post.mockRejectedValue(new Error("network"));
    fetchStatus.mockResolvedValue(st({ record: OK_RECORD }));
    fireEvent.click(button()!);
    await waitFor(() => expect(conclusion()).toBe("11/27(금) 주 전향 기록 확정됨 · 11/29 21:56(마감 전)"));
    expect(fetchStatus).toHaveBeenCalledTimes(2);
    expect(screen.getByTestId("fr-note").textContent).toBe("확정 결과를 받지 못했습니다 — 저장 상태를 다시 읽었습니다.");
  });

  it("검증 r2 F8 · 반박 검토 r2 D2 — 확정 중에 온 다시 읽기는 확정 뒤로 미룸 · 확정 응답 다음에 새 조회 결과", async () => {
    const onLoad = vi.fn();
    fetchStatus.mockResolvedValueOnce(st());
    const { rerender } = render(<ForwardRecordCard gen={0} refreshBusy={false} onLoad={onLoad} />);
    await waitFor(() => expect(button()?.disabled).toBe(false));
    let done!: (v: ForwardPostResult) => void;
    post.mockReturnValue(new Promise<ForwardPostResult>((r) => (done = r)));
    fireEvent.click(button()!);
    rerender(<ForwardRecordCard gen={1} refreshBusy={false} onLoad={onLoad} />); // 갱신 완료 · 머리 [다시 읽기] 등
    await act(async () => undefined);
    expect(fetchStatus).toHaveBeenCalledTimes(1); // 확정 중에는 조회하지 않음(겹치지 않음)
    const unknown = st({ gate: gate("UNKNOWN", "자료 준비 여부를 확인할 수 없습니다", "다음", "확정 뒤 조회의 사유") });
    let later!: (v: ForwardStatus) => void;
    fetchStatus.mockReturnValueOnce(new Promise<ForwardStatus>((r) => (later = r)));
    await act(async () => done({ outcome: "refused", code: "MANUAL_AFTER", message: "사유 글", status: st() }));
    expect(fetchStatus).toHaveBeenCalledTimes(2); // 미뤄 둔 다시 읽기
    expect(screen.getByTestId("fr-note").textContent).toBe("확정하지 않았습니다 — 사유 글");
    expect(button()?.disabled).toBe(true); // 다시 읽는 동안 막힘
    await act(async () => later(unknown));
    // 마지막 카드 자료 = 확정 뒤에 시작한 조회(확인 필요 · 버튼 없음) — 확정 응답의 앞 상태로 돌아가지 않음
    expect(screen.getByTestId("fr-detail").textContent).toBe("확정 뒤 조회의 사유");
    expect(button()).toBeNull();
    expect(onLoad.mock.calls.map((c) => c[0])).toEqual(["start", "ok", "confirm", "ok", "start", "ok"]);
  });

  it("반박 검토 r2 D2 — 확정 뒤 미뤄 둔 다시 읽기가 실패해도 안내 · 상태 · 확정 상태가 같은 말(확정 응답의 자료 + 경고)", async () => {
    fetchStatus.mockResolvedValueOnce(st());
    const { rerender } = render(<ForwardRecordCard gen={0} refreshBusy={false} />);
    await waitFor(() => expect(button()?.disabled).toBe(false));
    let done!: (v: ForwardPostResult) => void;
    post.mockReturnValue(new Promise<ForwardPostResult>((r) => (done = r)));
    fireEvent.click(button()!);
    rerender(<ForwardRecordCard gen={1} refreshBusy={false} />);
    fetchStatus.mockRejectedValueOnce(new Error("down"));
    await act(async () => done({ outcome: "recorded", code: "RECORDED", message: "전향 기록을 확정했습니다", status: st({ record: OK_RECORD }) }));
    await waitFor(() => expect(screen.getByTestId("fr-stale")).toBeTruthy());
    expect(conclusion()).toBe("11/27(금) 주 전향 기록 확정됨 · 11/29 21:56(마감 전)");
    expect(screen.getByTestId("fr-state").textContent).toContain("전향 · 11/29 21:56 확정");
    expect(screen.getByTestId("fr-note").textContent).toBe("전향 기록을 확정했습니다.");
    expect(fetchStatus).toHaveBeenCalledTimes(2);
  });

  it("확정 응답이 오면 미뤄 둔 다시 읽기는 한 번만 · 응답 유실이면 그 다시 읽기가 대신함", async () => {
    fetchStatus.mockResolvedValueOnce(st());
    const { rerender } = render(<ForwardRecordCard gen={0} refreshBusy={false} />);
    await waitFor(() => expect(button()?.disabled).toBe(false));
    let fail!: (e: Error) => void;
    post.mockReturnValue(new Promise<ForwardPostResult>((_, j) => (fail = j)));
    fireEvent.click(button()!);
    rerender(<ForwardRecordCard gen={1} refreshBusy={false} />);
    rerender(<ForwardRecordCard gen={2} refreshBusy={false} />);
    fetchStatus.mockResolvedValue(st({ record: OK_RECORD }));
    await act(async () => fail(new Error("network")));
    await waitFor(() => expect(conclusion()).toBe("11/27(금) 주 전향 기록 확정됨 · 11/29 21:56(마감 전)"));
    expect(fetchStatus).toHaveBeenCalledTimes(2);
    expect(screen.getByTestId("fr-note").textContent).toBe("확정 결과를 받지 못했습니다 — 저장 상태를 다시 읽었습니다.");
  });

  it("기록 상태가 없는 정상 응답(기준 주를 정하지 못함) — 확인 필요 · 버튼 없음 · 확정 상태 '확인 불가'", async () => {
    await show(
      st({
        gate: gate("UNKNOWN", "자료 준비 여부를 확인할 수 없습니다", "개발자에게 알려 주세요", "상태를 만들지 못함(OperationalError)"),
        deadline: null,
        record: null,
      }),
    );
    expect(conclusion()).toBe("지금은 확정할 수 없습니다 — 자료 준비 여부를 확인할 수 없습니다");
    expect(button()).toBeNull();
    expect(screen.getByTestId("fr-state").textContent).toBe("확인 불가");
  });

  // 검증 r3 F11 — 서버가 상태를 만들지 못한 최소 응답(HTTP 200 · status_error)은 조회 실패와 같게
  const MINIMAL = (): ForwardStatus =>
    st({
      status_error: "상태를 만들지 못함(RuntimeError)",
      week: { expected: "2026-11-27", w0: null, price_end: null, state: "unknown", why: "상태를 만들지 못함(RuntimeError)" },
      gate: gate("UNKNOWN", "자료 준비 여부를 확인할 수 없습니다", "개발자에게 알려 주세요", "상태를 만들지 못함(RuntimeError)"),
      deadline: null,
      record: null,
    });

  it("검증 r3 F11 — 첫 조회가 최소 응답이면 '읽지 못했습니다' · 버튼 없음", async () => {
    const onLoad = vi.fn();
    fetchStatus.mockResolvedValueOnce(MINIMAL());
    render(<ForwardRecordCard gen={0} refreshBusy={false} onLoad={onLoad} />);
    await waitFor(() => expect(conclusion()).toBe("전향 기록 상태를 읽지 못했습니다"));
    expect(button()).toBeNull();
    expect(screen.getByText("서버가 전향 기록 상태를 만들지 못했습니다(상태를 만들지 못함(RuntimeError))")).toBeTruthy();
    expect(onLoad.mock.calls.map((c) => c[0])).toEqual(["start", "failed"]);
  });

  it("검증 r3 F11 — 다시 읽기가 최소 응답이면 앞 값 + 경고 · 확정 막힘(성공으로 알리지 않음)", async () => {
    const onLoad = vi.fn();
    fetchStatus.mockResolvedValueOnce(st());
    const { rerender } = render(<ForwardRecordCard gen={0} refreshBusy={false} onLoad={onLoad} />);
    await waitFor(() => expect(button()?.disabled).toBe(false));
    fetchStatus.mockResolvedValueOnce(MINIMAL());
    rerender(<ForwardRecordCard gen={1} refreshBusy={false} onLoad={onLoad} />);
    await waitFor(() => expect(screen.getByTestId("fr-stale")).toBeTruthy());
    expect(screen.getByTestId("fr-stale").textContent).toContain("서버가 전향 기록 상태를 만들지 못했습니다");
    expect(conclusion()).toBe("11/27(금) 주 기록을 확정할 수 있습니다 · 마감 11/30(월) 09:00");
    expect(button()?.disabled).toBe(true);
    expect(onLoad.mock.calls.map((c) => c[0])).toEqual(["start", "ok", "start", "failed"]);
  });

  it("검증 r3 F11 — 응답 유실 뒤 다시 읽기가 최소 응답이면 '저장 상태도 다시 읽지 못했습니다'", async () => {
    await show(st());
    post.mockRejectedValue(new Error("network"));
    fetchStatus.mockResolvedValue(MINIMAL());
    fireEvent.click(button()!);
    await waitFor(() =>
      expect(screen.getByTestId("fr-note").textContent).toBe(
        "확정 결과를 받지 못했고, 저장 상태도 다시 읽지 못했습니다 — 위 [다시 읽기]를 누르세요.",
      ),
    );
    expect(screen.getByTestId("fr-stale")).toBeTruthy();
    expect(button()?.disabled).toBe(true);
  });

  it.each([
    ["recorded", "전향 기록을 확정했습니다", "전향 기록을 확정했습니다."],
    ["already", "", "이미 확정된 기록입니다."], // 보관된 내용을 보이지 못하므로 '보여 줍니다' 없음
    ["refused", "최신 자료 갱신이 진행 중입니다", "확정하지 않았습니다 — 최신 자료 갱신이 진행 중입니다"],
  ] as const)(
    "검증 r3 F11 · 반박 검토 r3 — 확정 응답(%s)의 상태가 최소 응답이면 결과 + '저장 상태는 읽지 못함' · 앞 판 결론은 숨김",
    async (outcome, message, text) => {
      const onLoad = vi.fn();
      fetchStatus.mockResolvedValueOnce(st());
      render(<ForwardRecordCard gen={0} refreshBusy={false} onLoad={onLoad} />);
      await waitFor(() => expect(button()?.disabled).toBe(false));
      post.mockResolvedValue({ outcome, code: "X", message, status: MINIMAL() });
      fireEvent.click(button()!);
      await waitFor(() => expect(conclusion()).toBe("전향 기록 상태를 읽지 못했습니다"));
      const note = screen.getByTestId("fr-note");
      expect(note.textContent).toBe(`${text}저장 상태는 읽지 못했습니다 — 위 [다시 읽기]를 누르세요.`);
      expect(note.querySelector("br")).toBeTruthy(); // 두 줄
      expect(note.className).toContain("tc-warn");
      expect(button()).toBeNull();
      expect(screen.queryByTestId("fr-state")).toBeNull(); // '아직 확정하지 않음' 같은 앞 판 값 없음
      expect(onLoad.mock.calls.map((c) => c[0])).toEqual(["start", "ok", "confirm", "failed"]);
    },
  );

  it("반박 검토 r3 — 확정 응답 상태를 못 읽은 뒤 미뤄 둔 다시 읽기가 성공하면 둘째 줄 · 경고가 사라짐", async () => {
    fetchStatus.mockResolvedValueOnce(st());
    const { rerender } = render(<ForwardRecordCard gen={0} refreshBusy={false} />);
    await waitFor(() => expect(button()?.disabled).toBe(false));
    let done!: (v: ForwardPostResult) => void;
    post.mockReturnValue(new Promise<ForwardPostResult>((r) => (done = r)));
    fireEvent.click(button()!);
    rerender(<ForwardRecordCard gen={1} refreshBusy={false} />); // 확정 뒤로 미뤄짐
    let later!: (v: ForwardStatus) => void;
    fetchStatus.mockReturnValueOnce(new Promise<ForwardStatus>((r) => (later = r)));
    await act(async () => done({ outcome: "recorded", code: "RECORDED", message: "전향 기록을 확정했습니다", status: MINIMAL() }));
    expect(screen.getByTestId("fr-note").textContent).toContain("저장 상태는 읽지 못했습니다");
    await act(async () => later(st({ record: OK_RECORD })));
    expect(conclusion()).toBe("11/27(금) 주 전향 기록 확정됨 · 11/29 21:56(마감 전)");
    expect(screen.getByTestId("fr-note").textContent).toBe("전향 기록을 확정했습니다.");
    expect(screen.getByTestId("fr-note").className).toContain("tc-ok");
    expect(screen.queryByTestId("fr-stale")).toBeNull();
  });

  it("응답 유실 뒤 다시 읽기도 실패 — '다시 읽었습니다'라고 하지 않음", async () => {
    await show(st());
    post.mockRejectedValue(new Error("network"));
    fetchStatus.mockRejectedValue(new Error("down"));
    fireEvent.click(button()!);
    await waitFor(() =>
      expect(screen.getByTestId("fr-note").textContent).toBe(
        "확정 결과를 받지 못했고, 저장 상태도 다시 읽지 못했습니다 — 위 [다시 읽기]를 누르세요.",
      ),
    );
    expect(screen.getByTestId("fr-stale")).toBeTruthy();
    expect(button()?.disabled).toBe(true);
  });

  it.each([
    ["MARKET_RUNNING", "시장 자료를 갱신하는 중입니다", true],
    ["BUNDLE_RUNNING", "최신 자료 갱신이 진행 중입니다", true],
    ["MARKET_NONE", "시장 자료 갱신 기록이 없습니다", true],
    ["MARKET_NOT_DONE", "마지막 시장 자료 갱신이 끝나지 못했습니다", true],
    ["MANUAL_AFTER", "마지막 시장 자료 갱신 뒤에 수동 수집이 있었습니다", true],
    ["MANUAL_INTERRUPTED", "수동 수집 명령이 중단된 채 남아 있습니다", true],
    ["WEEK_NOT_READY", "11/27(금) 장 마감 뒤 가격이 아직 없습니다", true],
    ["UNKNOWN", "자료 준비 여부를 확인할 수 없습니다", false],
    ["WEEK_UNKNOWN", "자료의 기준 주를 지금 시각과 맞출 수 없습니다", false],
  ] as const)("판정 %s — 결론 · 다음 할 일 · 버튼(꺼짐 또는 없음)", async (code, text, hasButton) => {
    await show(st({ gate: gate(code, text, "다음 할 일", "세부 사유") }));
    expect(conclusion()).toBe(`지금은 확정할 수 없습니다 — ${text}`);
    expect(screen.getByText("다음 할 일")).toBeTruthy();
    expect(screen.getByTestId("fr-detail").textContent).toBe("세부 사유");
    if (hasButton) expect(button()?.disabled).toBe(true);
    else expect(button()).toBeNull();
  });

  it("갱신 중(머리 버튼)이면 결론도 갱신 중 · 막음(앞서 읽은 판정과 상관없이)", async () => {
    await show(st(), { refreshBusy: true });
    expect(conclusion()).toBe("지금은 확정할 수 없습니다 — 최신 자료 갱신이 진행 중입니다");
    expect(button()?.disabled).toBe(true);
    expect(screen.getByText("갱신이 모두 끝나면 누를 수 있습니다.")).toBeTruthy();
    cleanup();
    await show(st({ gate: gate("WEEK_NOT_READY", "11/27(금) 장 마감 뒤 가격이 아직 없습니다") }), { refreshBusy: true });
    expect(conclusion()).toBe("지금은 확정할 수 없습니다 — 최신 자료 갱신이 진행 중입니다");
  });

  it("다시 읽는 중(앞 값 표시)에는 누를 수 없음", async () => {
    fetchStatus.mockResolvedValueOnce(st());
    const { rerender } = render(<ForwardRecordCard gen={0} refreshBusy={false} />);
    await waitFor(() => expect(button()?.disabled).toBe(false));
    fetchStatus.mockReturnValueOnce(new Promise(() => undefined));
    rerender(<ForwardRecordCard gen={1} refreshBusy={false} />);
    await waitFor(() => expect(button()?.disabled).toBe(true));
    expect(conclusion()).toBe("11/27(금) 주 기록을 확정할 수 있습니다 · 마감 11/30(월) 09:00");
  });

  it("처리 도중 마감이 지나 회고로 확정 — 서버 문구 · 경고", async () => {
    await show(st());
    post.mockResolvedValue({
      outcome: "recorded",
      code: "RECORDED",
      message: "기록했지만 처리 도중 마감이 지나 '회고'로 확정됐습니다(전향 아님)",
      status: st({ record: { ...OK_RECORD, kind: "retrospective" } }),
    });
    fireEvent.click(button()!);
    await waitFor(() => expect(screen.getByTestId("fr-note").textContent).toContain("'회고'로 확정됐습니다"));
    expect(screen.getByTestId("fr-note").className).toContain("tc-warn");
  });

  it("409 다른 곳에서 확정 중 — 본문의 상태 · 안내(결과 모름 아님)", async () => {
    await show(st());
    const body = { outcome: "busy", code: "BUSY", message: "x", status: st() };
    post.mockRejectedValue(new ApiRequestError("conflict", 409, body));
    fireEvent.click(button()!);
    await waitFor(() => expect(screen.getByTestId("fr-note").textContent).toContain("다른 곳(명령어 등)에서"));
    expect(fetchStatus).toHaveBeenCalledTimes(1);
  });

  it("후보 파일만 남았는데 지금 완료 갱신과 다름 — 버튼 없음 · 안내", async () => {
    await show(st({ record: { state: "unsealed", schema: "poc7_05_forward_v2", matches_now: false } }));
    expect(conclusion()).toBe("확정 파일 없이 남은 후보 파일이 지금 자료와 다릅니다 — 확인이 필요합니다");
    expect(button()).toBeNull();
  });

  it("S5 마감 지남(기록 없음) — 버튼 없음", async () => {
    await show(st({ deadline: { signal: "2026-11-27", entry_date: "2026-11-30", open_at: "2026-11-30T09:00:00+09:00", passed: true } }));
    expect(conclusion()).toBe("11/27(금) 주는 마감(11/30(월) 09:00)이 지나 전향 기록으로 확정할 수 없습니다");
    expect(button()).toBeNull();
    expect(screen.getByTestId("fr-card").textContent).toContain("11/30(월) 09:00 — 지남");
  });

  it("S7 회고 · S6b 이전 형식(갱신 정보 미기록)", async () => {
    await show(st({ record: { ...OK_RECORD, kind: "retrospective", refresh: null } }));
    expect(conclusion()).toBe("11/27(금) 주 기록은 마감 뒤 확정돼 '회고'입니다(전향 아님)");
    expect(screen.getByTestId("fr-card").textContent).toContain("확정에 쓴 시장 자료 갱신: 미기록(이전 형식 기록)");
    expect(screen.getByTestId("fr-state").textContent).toContain("회고 · 11/29 21:56 확정");
  });

  it("S8 후보 파일만 — 확정 가능 · S9 손상 — 버튼 없음", async () => {
    await show(st({ record: { state: "unsealed", created_at: "2026-11-29T21:50:00+09:00" } }));
    expect(conclusion()).toBe("확정되지 않은 후보 파일이 있습니다 — 지금 계산과 같으면 확정합니다");
    expect(button()?.disabled).toBe(false);
  });

  it("S9 손상 — 버튼 없음 · 사유", async () => {
    await show(st({ record: { state: "broken", why: "확정 파일의 본문 해시가 다름" } }));
    expect(conclusion()).toBe("기록 파일을 읽지 못했습니다 — 확인이 필요합니다");
    expect(button()).toBeNull();
    expect(screen.getByTestId("fr-state").textContent).toBe("읽지 못함 · 확정 파일의 본문 해시가 다름");
  });

  it("S13 첫 조회 실패 — 버튼 없음", async () => {
    fetchStatus.mockRejectedValue(new Error("down"));
    render(<ForwardRecordCard gen={0} refreshBusy={false} />);
    await waitFor(() => expect(conclusion()).toBe("전향 기록 상태를 읽지 못했습니다"));
    expect(button()).toBeNull();
  });

  it("onLoad — 지금 차례의 다시 읽기 결과만 알림(앞 차례 응답은 버림)", async () => {
    const onLoad = vi.fn();
    let first!: (v: ForwardStatus) => void;
    fetchStatus.mockReturnValueOnce(new Promise<ForwardStatus>((r) => (first = r)));
    const { rerender } = render(<ForwardRecordCard gen={0} refreshBusy={false} onLoad={onLoad} />);
    fetchStatus.mockRejectedValueOnce(new Error("down"));
    rerender(<ForwardRecordCard gen={1} refreshBusy={false} onLoad={onLoad} />);
    await waitFor(() => expect(onLoad).toHaveBeenCalledWith("failed", expect.any(Number)));
    await act(async () => first(st()));
    // 두 차례의 시작 + 지금 차례의 실패만(늦게 온 앞 차례 성공은 알리지 않음)
    expect(onLoad.mock.calls.map((c) => c[0])).toEqual(["start", "start", "failed"]);
  });

  it("다시 읽기 실패 — 앞 값을 보이되 확정은 막음 · gen 이 오르면 다시 읽음", async () => {
    fetchStatus.mockResolvedValueOnce(st());
    const { rerender } = render(<ForwardRecordCard gen={0} refreshBusy={false} />);
    await waitFor(() => expect(button()?.disabled).toBe(false));
    fetchStatus.mockRejectedValueOnce(new Error("down"));
    rerender(<ForwardRecordCard gen={1} refreshBusy={false} />);
    await waitFor(() => expect(screen.getByTestId("fr-stale")).toBeTruthy());
    expect(fetchStatus).toHaveBeenCalledTimes(2);
    expect(conclusion()).toBe("11/27(금) 주 기록을 확정할 수 있습니다 · 마감 11/30(월) 09:00");
    expect(button()?.disabled).toBe(true);
    fetchStatus.mockResolvedValueOnce(st());
    rerender(<ForwardRecordCard gen={2} refreshBusy={false} />);
    await waitFor(() => expect(button()?.disabled).toBe(false));
    expect(screen.queryByTestId("fr-stale")).toBeNull();
  });
});
