// 「주간 ETF 점검」 네 조회의 기다리는 시간 — 앞 화면의 계산이 서버에 남아 있으면 응답이 10초를 넘는다(형수님 실화면 2026-12-29).
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fetchForwardRecordStatus } from "./forwardRecord";
import { fetchGridReview } from "./gridReview";
import { fetchSelectionCompare } from "./selectionCompare";
import { fetchWeeklyReview } from "./weeklyReview";

// 60초 뒤에 답하는 서버 — 화면이 먼저 끊으면 AbortError
const slow = vi.fn(
  (_url: string, init: RequestInit) =>
    new Promise((ok, no) => {
      const t = setTimeout(() => ok(new Response(JSON.stringify({ late: true }), { status: 200 })), 60_000);
      init.signal?.addEventListener("abort", () => {
        clearTimeout(t);
        no(Object.assign(new Error("끊음"), { name: "AbortError" }));
      });
    }),
);

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubEnv("NEXT_PUBLIC_API_BASE", "http://127.0.0.1:8000");
  vi.stubGlobal("fetch", slow);
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("늦은 응답을 기다린다", () => {
  it.each([
    ["전향 기록", () => fetchForwardRecordStatus()],
    ["선별식 비교", () => fetchSelectionCompare()],
    ["사팔 검토 후보", () => fetchGridReview()],
    ["ETF 흐름", () => fetchWeeklyReview(null)],
  ])("%s", async (_name, read) => {
    const got = (read() as Promise<unknown>).catch((e: Error) => e.message);
    await vi.advanceTimersByTimeAsync(61_000);
    expect(await got).toEqual({ late: true });
  });
});
