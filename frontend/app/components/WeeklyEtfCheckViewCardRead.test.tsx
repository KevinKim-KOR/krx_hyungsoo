// POC7-06 r1 정정 검토 — 머리 갱신 줄은 '갱신 완료 뒤에 시작한' 카드 다시 읽기 결과만 받는다(앞서 시작한 응답이 늦게 와도 무시).
// 카드는 가짜(onLoad 를 붙잡음) · 갱신 hook 도 가짜.
import { describe, it, expect, vi } from "vitest";
import { act, render, screen } from "@testing-library/react";

let completed: (() => void) | null = null;
let onLoad: ((ev: "start" | "ok" | "failed", startedAt: number) => void) | null = null;
const hook = {
  marketRefresh: { refreshUi: { kind: "completed", refreshId: "r", note: null }, busy: false },
  vixRetryRunning: false,
  all: { phase: "idle", status: null, error: null, busy: false },
  startAll: vi.fn(),
};
vi.mock("./today/useTodayRefresh", () => ({
  useTodayRefresh: (o: { onMarketCompleted: () => void }) => {
    completed = o.onMarketCompleted;
    return hook;
  },
}));
vi.mock("./today/ForwardRecordCard", () => ({
  default: (p: { onLoad: (ev: "start" | "ok" | "failed", startedAt: number) => void }) => {
    onLoad = p.onLoad;
    return <div data-testid="fake-card" />;
  },
}));
vi.mock("./today/WeeklyReviewCard", () => ({ default: () => <div /> }));

import WeeklyEtfCheckView from "./WeeklyEtfCheckView";

const line = () => screen.getByTestId("wk-refresh-line").textContent;

describe("갱신 완료 뒤 카드 결과만", () => {
  it("완료 전에 시작한 다시 읽기의 늦은 결과는 무시 · 완료 뒤 시작한 결과만 반영", async () => {
    render(<WeeklyEtfCheckView onNavigate={() => undefined} />);
    const before = performance.now();
    await act(async () => completed!());
    expect(line()).toBe("② 시장 자료 갱신 완료 · 전향 기록 상태를 새 자료로 다시 읽는 중...");
    await act(async () => onLoad!("ok", before - 1)); // 갱신 전 판으로 시작한 응답
    expect(line()).toBe("② 시장 자료 갱신 완료 · 전향 기록 상태를 새 자료로 다시 읽는 중...");
    const t1 = performance.now();
    await act(async () => onLoad!("failed", t1));
    expect(line()).toBe("② 시장 자료 갱신 완료 · 전향 기록 상태는 다시 읽지 못했습니다(위 [다시 읽기])");
    const t2 = performance.now();
    await act(async () => onLoad!("start", t2)); // 검증 r2 F8 — 새 차례가 시작되면 '읽는 중'
    expect(line()).toBe("② 시장 자료 갱신 완료 · 전향 기록 상태를 새 자료로 다시 읽는 중...");
    await act(async () => onLoad!("ok", t2));
    expect(line()).toBe("② 시장 자료 갱신 완료 · 전향 기록 상태를 새 자료로 다시 읽었습니다");
  });
});
