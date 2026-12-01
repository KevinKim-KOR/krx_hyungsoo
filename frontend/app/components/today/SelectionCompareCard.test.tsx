// POC7-08(PLAN V1 §3-1 · 판정 M2 ~ M7 · §2 · 목업 V1 A · B · D) — '이번 주 선별식 비교' 카드.
// 확정 기록(보관한 값) 먼저 · 현재 계산은 별도 제목 · 근거 = 범위 안 순위와 실제 값 · '3개 중' 조건 · 선정 부족 ·
// 계산 안 함 · 조회 실패 · 늦은 응답 버림 · 갱신 중 · 좁은 화면 묶음. API 는 가짜(고정 응답 · 11/27 실제 값 일부).
import { describe, it, expect, beforeEach, vi } from "vitest";
import { readFileSync } from "node:fs";
import path from "node:path";
import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import type { CompareOk, CompareRow, SelectionCompareStatus } from "@/lib/api/selectionCompare";

const fetchCompare = vi.fn();
vi.mock("@/lib/api/selectionCompare", () => ({
  fetchSelectionCompare: (...a: unknown[]) => fetchCompare(...a),
}));

import SelectionCompareCard from "./SelectionCompareCard";
import { pct } from "./selectionCompareText";

function row(over: Partial<CompareRow>): CompareRow {
  return {
    code: "000000",
    name: "예시",
    way: "base",
    ret: 0.1,
    rank: 1,
    base_rank: 1,
    exp_rank: 1,
    month: 0.5,
    rank_up: 0.5,
    total: 0.5,
    lag_rank: 10,
    change: 0.1,
    change_why: null,
    ...over,
  };
}

// 11/27 많이 오른 범위 실제 값(공개 ETF · 비교 결과) 일부
const HIGH_ROWS = [
  row({ code: "395290", name: "HANARO Fn K-POP&미디어", way: "base", ret: 0.22512, rank: 1, base_rank: 1, exp_rank: 8, month: 1, rank_up: 0.241, total: 0.6207, lag_rank: 241, change: 0.27510 }),
  row({ code: "475050", name: "ACE KPOP포커스", way: "base", ret: 0.21822, rank: 2, base_rank: 2, exp_rank: 4, total: 0.69, lag_rank: 315, change: 0.2728 }),
  row({ code: "228810", name: "TIGER 미디어컨텐츠", way: "base", ret: 0.18552, rank: 3, base_rank: 3, exp_rank: 9, total: 0.621, lag_rank: 274, change: 0.2332 }),
  row({ code: "266390", name: "KODEX 경기소비재", way: "exp", ret: 0.16993, rank: 4, base_rank: 4, exp_rank: 1, month: 0.897, rank_up: 0.862, total: 0.8793, lag_rank: 612, change: 0.20668 }),
  row({ code: "462900", name: "KoAct 바이오헬스케어액티브", way: "exp", ret: 0.1377, rank: 11, base_rank: 11, exp_rank: 2, month: 0.655, rank_up: 0.897, total: 0.776, lag_rank: 628, change: 0.17847 }),
  row({ code: "0184V0", name: "UNICORN K바이오액티브", way: "exp", ret: 0.1337, rank: 12, base_rank: 12, exp_rank: 3, month: 0.621, rank_up: 0.828, total: 0.724, lag_rank: 617, change: 0.198 }),
];

function okCompare(over: Partial<CompareOk> = {}): CompareOk {
  return {
    state: "ok",
    code: "OK",
    reused: false,
    signal: "2026-11-27",
    combo: "w0.5_k4",
    weights: { month: 0.5, rank_up: 0.5, k: 4 },
    month: { start: "2026-10-28", end: "2026-11-27" },
    lag: { k: 4, date: "2026-10-30", n: 961 },
    n_pop: 972,
    n_positive: 264,
    median_positive: 0.011869,
    high_has_negative: false,
    ranges: {
      high: {
        status: "OK",
        n_range: 30,
        n_comp: 30,
        base: ["395290", "475050", "228810"],
        exp: ["266390", "462900", "0184V0"],
        missing: [],
        n_diff: 3,
        rows: HIGH_ROWS,
        table: [HIGH_ROWS[3], HIGH_ROWS[4], HIGH_ROWS[5], HIGH_ROWS[1]],
      },
      small: {
        status: "OK",
        n_range: 132,
        n_comp: 129,
        base: ["458760", "446720", "0008S0"],
        exp: ["458760", "446720", "091220"],
        missing: [
          { code: "0254W0", name: "ACE 29-11 회사채(AA-이상)액티브", why: "4주 전 순위 미확인" },
          { code: "0254C0", name: null, why: "2·4주 전 순위 미확인" },
        ],
        n_diff: 1,
        rows: [
          row({ code: "0008S0", name: "TIGER 미국배당다우존스타겟데일리커버드콜", way: "base", base_rank: 3, exp_rank: 61, total: 0.527, change: null, change_why: "가격 값 없음" }),
          row({ code: "091220", name: "TIGER 은행", way: "exp", base_rank: 16, exp_rank: 3, total: 0.93 }),
          row({ code: "458760", name: "TIGER 미국배당다우존스타겟커버드콜2호", way: "both", base_rank: 1, exp_rank: 2, total: 0.94 }),
          row({ code: "446720", name: "SOL 미국배당다우존스", way: "both", base_rank: 2, exp_rank: 1, total: 0.95 }),
        ],
        table: [],
      },
    },
    ...over,
  };
}

const SAVED = {
  state: "ok" as const,
  kind: "prospective" as const,
  confirmed_at: "2026-11-29T21:56:42.627562+09:00",
  entry_open_at: "2026-11-30T09:00:00+09:00",
  refresh: null,
  lock: "20261128T004257Z_9b2b78d5",
  chosen: "w0.5_k4",
  recipe_sha256: "a".repeat(64),
  ranges: {
    high: { base: ["395290", "475050", "228810"], exp: ["266390", "462900", "0184V0"] },
    small: { base: ["458760", "446720", "0008S0"], exp: ["458760", "446720", "091220"] },
  },
};

function st(over: Partial<SelectionCompareStatus> = {}): SelectionCompareStatus {
  return {
    status_error: null,
    now: "2026-12-01T21:00:00+09:00",
    week: { expected: "2026-11-27", w0: "2026-11-27", price_end: "2026-11-27", state: "ready", why: null },
    gate: {
      ok: true,
      code: "OK",
      text: "확정할 수 있습니다",
      next: "",
      detail: null,
      refresh: { refresh_id: "r1", status: "completed", started_at: "2026-11-29T07:29:07Z", finished_at: "2026-11-29T07:31:12Z", attempted: 1, success: 1, fail: 0 },
    },
    price_end: "2026-11-27",
    bundle_running: false,
    record: SAVED,
    names: { "395290": "HANARO Fn K-POP&미디어", "266390": "KODEX 경기소비재", "458760": "TIGER 미국배당다우존스타겟커버드콜2호" },
    lock: { id: "20261128T004257Z_9b2b78d5", chosen: "w0.5_k4" },
    compare: okCompare(),
    match: { state: "same", why: null, cells: [] },
    ...over,
  };
}

const card = () => screen.getByTestId("sc-card");
const text = () => card().textContent ?? "";

async function show(s: SelectionCompareStatus, refreshBusy = false) {
  fetchCompare.mockResolvedValue(s);
  const r = render(<SelectionCompareCard gen={0} refreshBusy={refreshBusy} />);
  await waitFor(() => expect(screen.queryByText(/계산하는 중입니다/)).toBeNull());
  return r;
}

beforeEach(() => {
  vi.clearAllMocks();
  cleanup();
});

describe("SelectionCompareCard", () => {
  it("pct — 부호 · 둘째 자리 · 유니코드 빼기", () => {
    expect(pct(0.22512)).toBe("+22.51%");
    expect(pct(-0.0123)).toBe("−1.23%");
    expect(pct(0)).toBe("0.00%");
    expect(pct(null)).toBe("확인 불가");
  });

  it("S1 — 기준 · 확정 기록(보관한 값) 먼저 · 현재 계산 별도 제목 · 같음", async () => {
    await show(st());
    const basis = screen.getByTestId("sc-basis").textContent!;
    expect(basis).toContain("11/27(금) 장 마감");
    expect(basis).toContain("11/29 16:31 완료");
    const saved = screen.getByTestId("sc-saved");
    const cur = screen.getByTestId("sc-current");
    expect(saved.compareDocumentPosition(cur) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByTestId("sc-saved-head").textContent).toBe("11/29(일) 21:56 확정 · 전향(마감 11/30(월) 09:00 전)");
    // 이름 = 확정 코드로 찾은 이름 · 못 찾으면 코드(응답 names 에 없는 코드는 현재 계산 이름으로 보충)
    expect(screen.getByTestId("sc-saved-high-base").textContent).toBe(
      "1개월 수익률 순위 — HANARO Fn K-POP&미디어 · ACE KPOP포커스 · TIGER 미디어컨텐츠",
    );
    expect(screen.getByTestId("sc-saved-high-exp").textContent).toContain("고정 50:50(비교용) — KODEX 경기소비재");
    expect(within(saved).getByTestId("sc-match").textContent).toContain(
      "현재 계산과 같습니다 — 확정한 후보와 같은 후보 · 같은 순서",
    );
    expect(cur.textContent).toContain("현재 계산");
    expect(cur.textContent).toContain("11/27(금) 마감 자료 · PC 시세 갱신 11/29 16:31 완료 기준으로 지금 다시 계산");
    expect(cur.textContent).not.toContain("확정 후보와 다름");
  });

  it("범위 — 결론 · 다르게 고른 후보 먼저 · 근거 = 범위 안 순위와 실제 값 · 기간", async () => {
    await show(st());
    const high = screen.getByTestId("sc-range-high");
    expect(screen.getByTestId("sc-concl-high").textContent).toBe("두 식이 3개 모두 다르게 골랐습니다");
    expect(high.textContent).toContain("많이 오른 범위 — 1개월 수익률 상위 30 · 비교 가능 30개");
    const th = high.querySelector("table thead")!.textContent!;
    expect(th).toContain("10/28 ~ 11/27");
    expect(th).toContain("4주 변화 10/30 → 11/27");
    const rows = within(high).getAllByTestId("sc-row");
    expect(rows.map((r) => r.querySelector("td")!.textContent)).toEqual(HIGH_ROWS.map((r) => r.name));
    expect(rows[0].textContent).toContain("1개월 수익률 순위만");
    expect(rows[0].textContent).toContain("+22.51%");
    expect(rows[0].textContent).toContain("241위 → 1위");
    expect(rows[0].textContent).toContain("가격 +27.51%");
    expect(rows[0].textContent).toContain("1개월 수익률 1위");
    expect(rows[0].textContent).toContain("고정 50:50 은 8위(합산 0.62)");
    expect(rows[3].textContent).toContain("고정 50:50 만");
    expect(rows[3].textContent).toContain("고정 50:50 합산 1위(0.88)");
    expect(rows[3].textContent).toContain("월간 0.90 · 4주 순위 개선 0.86 · 1개월 수익률은 4위");
    expect(text()).not.toMatch(/비슷/); // 판정 M6 — 0.05 '비슷' 문장 없음
    const notes = high.querySelector(".sc-notes")!.textContent!;
    expect(notes).toContain("10/30 961개 · 11/27 972개 중");
    expect(notes).toContain("비교 가능 30개 안 순위");
    expect(high.textContent).toContain("이 범위 점수 보기(고정 50:50 순 위 4개 표시 · 비교 가능 30개)");
  });

  it("'3개 중 n개' · 둘 다 고른 후보는 뒤 · 가격 미확인 사유 · 빠진 ETF 실제 사유(이름 없으면 코드)", async () => {
    await show(st());
    const small = screen.getByTestId("sc-range-small");
    expect(screen.getByTestId("sc-concl-small").textContent).toBe("3개 중 1개를 다르게 골랐습니다");
    expect(small.textContent).toContain("소폭 오른 범위 — 1개월 0% 초과 · 1.19% 이하 132개 · 비교 가능 129개");
    const rows = within(small).getAllByTestId("sc-row");
    expect(rows.map((r) => r.querySelector(".sc-tag")!.textContent)).toEqual([
      "1개월 수익률 순위만",
      "고정 50:50 만",
      "두 식 모두",
      "두 식 모두",
    ]);
    expect(rows[0].textContent).toContain("가격 가격 값 없음");
    expect(rows[2].textContent).toContain("두 식 모두 골랐음");
    expect(rows[2].textContent).toContain("1개월 수익률 1위 · 고정 50:50 합산 2위(0.94)");
    expect(small.textContent).toContain("비교에서 빠진 ETF 2개");
    expect(small.textContent).toContain("ACE 29-11 회사채(AA-이상)액티브 — 4주 전 순위 미확인");
    expect(small.textContent).toContain("0254C0 — 2·4주 전 순위 미확인");
  });

  it("S2 같은 3개 = 한 줄과 이름만(표 없음) · S6 선정 부족(표 · '3개 중' 없음)", async () => {
    const c = okCompare();
    c.ranges.high = { ...c.ranges.high, exp: c.ranges.high.base, n_diff: 0, rows: HIGH_ROWS.slice(0, 3).map((r) => ({ ...r, way: "both" })) };
    c.ranges.small = { status: "FEW", n_range: 4, n_comp: 2, base: [], exp: [], missing: [], n_diff: null, rows: [], table: [] };
    await show(st({ compare: c, match: { state: "na", why: null, cells: [] } }));
    expect(screen.getByTestId("sc-concl-high").textContent).toBe("두 식이 같은 3개를 골랐습니다");
    expect(screen.getByTestId("sc-same-high").textContent).toBe("HANARO Fn K-POP&미디어 · ACE KPOP포커스 · TIGER 미디어컨텐츠");
    expect(within(screen.getByTestId("sc-range-high")).queryAllByTestId("sc-row")).toHaveLength(0);
    expect(screen.getByTestId("sc-concl-small").textContent).toBe(
      "선정 부족 — 비교 가능한 ETF 가 3개보다 적어 이번 주는 두 식 모두 고르지 않았습니다",
    );
    expect(screen.getByTestId("sc-range-small").textContent).not.toContain("3개 중");
  });

  it("S4 확정 기록과 다름 — 다른 칸 목록(순서만 · 빠짐 · 들어옴) · 현재 계산 별도 제목", async () => {
    await show(
      st({
        match: {
          state: "differ",
          why: null,
          cells: [
            { range: "high", way: "base", state: "order", out: [], in: [], n_saved: 3, n_now: 3 },
            { range: "high", way: "exp", state: "same", out: [], in: [], n_saved: 3, n_now: 3 },
            { range: "small", way: "base", state: "same", out: [], in: [], n_saved: 3, n_now: 3 },
            { range: "small", way: "exp", state: "diff", out: ["999999"], in: ["091220"], n_saved: 3, n_now: 3 },
          ],
        },
      }),
    );
    const m = screen.getByTestId("sc-match").textContent!;
    expect(m).toContain("현재 계산과 다릅니다");
    expect(m).toContain("많이 오른 범위 · 1개월 수익률 순위 — 같은 3개 · 순서만 다름");
    expect(m).toContain("소폭 오른 범위 · 고정 50:50(비교용) — 후보가 다름(빠짐: 999999 · 들어옴: TIGER 은행)");
    expect(m).toContain("확정 후보는 위 보관한 값을 기준으로 읽으세요");
    expect(screen.getByTestId("sc-current").textContent).toContain("현재 계산(확정 후보와 다름)");
  });

  it("식이 달라 대조 안 함 · 회고 기록 표기 · 선정 부족으로 저장된 범위", async () => {
    const rec = { ...SAVED, kind: "retrospective" as const, ranges: { ...SAVED.ranges, small: { base: [], exp: [] } } };
    await show(st({ record: rec, match: { state: "skip", why: "확정 때 식과 지금 잠근 식이 달라 대조하지 않습니다", cells: [] } }));
    expect(screen.getByTestId("sc-saved-head").textContent).toBe("11/29(일) 21:56 확정 · 회고(마감 11/30(월) 09:00 뒤 확정 · 전향 아님)");
    expect(screen.getByTestId("sc-saved-small-base").textContent).toContain("선정 부족(저장 때 비교 가능 3개 미만)");
    expect(screen.getByTestId("sc-match").textContent).toContain("확정 때 식과 지금 잠근 식이 달라 대조하지 않습니다");
  });

  it.each([
    [{ state: "none" as const }, "이 주 확정 기록: 아직 없음 — 위 「이번 주 전향 기록」에서 확정합니다"],
    [{ state: "unsealed" as const }, "이 주 확정 기록: 후보 파일만 있음(확정되지 않아 전향 기록 아님)"],
    [{ state: "broken" as const, why: "x" }, "이 주 확정 기록을 읽지 못했습니다 — 위 「이번 주 전향 기록」 카드를 보세요"],
  ])("기록 상태 %o", async (record, line) => {
    await show(st({ record, match: { state: "na", why: null, cells: [] } }));
    expect(screen.getByTestId("sc-saved").textContent).toBe(line);
  });

  it("S3 현재 계산 안 함 — 사유 · 보관한 값은 그대로 · 다른 카드 안내", async () => {
    await show(
      st({
        compare: { state: "blocked", code: "MARKET_RUNNING", text: "시장 자료를 갱신하는 중입니다", detail: null },
        match: { state: "na", why: null, cells: [] },
      }),
    );
    const state = screen.getByTestId("sc-state").textContent!;
    expect(state).toContain("현재 계산은 하지 않았습니다 — 시장 자료를 갱신하는 중입니다");
    expect(state).toContain("위 전향 기록 · 아래 주간 검토는 그대로 쓸 수 있습니다.");
    expect(screen.getByTestId("sc-saved-high-base")).toBeInTheDocument();
    expect(screen.queryByTestId("sc-current")).toBeNull();
    expect(screen.queryByTestId("sc-match")).toBeNull();
  });

  it("조회 실패 · 상태 오류 = 읽지 못함 안내(전향 기록 카드에서 확정 후보)", async () => {
    fetchCompare.mockRejectedValue(new Error("down"));
    render(<SelectionCompareCard gen={0} refreshBusy={false} />);
    await waitFor(() => expect(screen.getByTestId("sc-state").textContent).toContain("선별식 비교를 읽지 못했습니다"));
    expect(text()).toContain("「확정한 후보 보기」");
    cleanup();
    fetchCompare.mockResolvedValue({ ...st(), status_error: "비교 상태를 만들지 못함(ValueError)" });
    render(<SelectionCompareCard gen={0} refreshBusy={false} />);
    await waitFor(() => expect(text()).toContain("서버가 비교 상태를 만들지 못했습니다(비교 상태를 만들지 못함(ValueError))"));
  });

  it("다시 읽기 실패 = 앞 값 + 경고", async () => {
    const { rerender } = await show(st());
    fetchCompare.mockRejectedValue(new Error("down"));
    rerender(<SelectionCompareCard gen={1} refreshBusy={false} />);
    await waitFor(() => expect(screen.getByTestId("sc-stale").textContent).toContain("아래는 앞서 읽은 값입니다"));
    expect(screen.getByTestId("sc-current")).toBeInTheDocument();
  });

  it("늦게 온 앞 차례 응답은 버린다(판정 §2-3)", async () => {
    let first: (v: SelectionCompareStatus) => void = () => undefined;
    fetchCompare.mockImplementationOnce(() => new Promise((r) => (first = r)));
    const { rerender } = render(<SelectionCompareCard gen={0} refreshBusy={false} />);
    const newer = st({ compare: okCompare({ signal: "2026-12-04" }) });
    fetchCompare.mockResolvedValueOnce(newer);
    rerender(<SelectionCompareCard gen={1} refreshBusy={false} />);
    await waitFor(() => expect(screen.getByTestId("sc-current").textContent).toContain("12/4(금) 마감 자료"));
    await act(async () => first(st()));
    expect(screen.getByTestId("sc-current").textContent).toContain("12/4(금) 마감 자료");
    expect(screen.getByTestId("sc-current").textContent).not.toContain("11/27(금) 마감 자료");
  });

  it("갱신 시작 = 앞 응답 버리고 다시 읽음 · 갱신 중엔 현재 계산 숨김 · 보관한 값은 보임", async () => {
    let first: (v: SelectionCompareStatus) => void = () => undefined;
    fetchCompare.mockImplementationOnce(() => new Promise((r) => (first = r)));
    const { rerender } = render(<SelectionCompareCard gen={0} refreshBusy={false} />);
    const during = st({ compare: { state: "blocked", code: "BUNDLE_RUNNING", text: "최신 자료 갱신이 진행 중입니다", detail: null }, match: { state: "na", why: null, cells: [] } });
    fetchCompare.mockResolvedValueOnce(during);
    rerender(<SelectionCompareCard gen={0} refreshBusy={true} />);
    expect(fetchCompare).toHaveBeenCalledTimes(2);
    await waitFor(() => expect(screen.getByTestId("sc-state").textContent).toBe("최신 자료 갱신 중 — 끝나면 새 자료로 다시 계산합니다"));
    await act(async () => first(st())); // 갱신 전 응답이 늦게 와도 덮지 않음
    expect(screen.queryByTestId("sc-current")).toBeNull();
    expect(screen.getByTestId("sc-saved-high-base")).toBeInTheDocument();
  });

  it("좁은 화면 묶음 — 표와 같은 후보 · 같은 근거(CSS 로 바꿔 보임)", async () => {
    await show(st());
    const high = screen.getByTestId("sc-range-high");
    const cands = within(high).getAllByTestId("sc-cand");
    expect(cands).toHaveLength(HIGH_ROWS.length);
    expect(cands[0].textContent).toContain("HANARO Fn K-POP&미디어");
    expect(cands[0].textContent).toContain("1개월 +22.51%(10/28 ~ 11/27)");
    expect(cands[0].textContent).toContain("4주 241위 → 1위 · 가격 +27.51%(10/30 → 11/27)");
    expect(cands[0].textContent).toContain("고정 50:50 은 8위(합산 0.62)");
  });

  it("개발 정보(식 · 잠금 id)는 접힘 안에만", async () => {
    await show(st());
    const details = Array.from(card().querySelectorAll("details"));
    const dev = details.find((d) => d.querySelector("summary")!.textContent === "자세히(개발 정보)")!;
    expect(dev.textContent).toContain("w0.5_k4");
    const outside = text().replace(dev.textContent!, "");
    expect(outside).not.toContain("w0.5_k4");
    expect(outside).not.toContain("20261128T004257Z");
  });

  it("start=false — 읽지 않고 기다림 문구 · 갱신 시작에도 읽지 않음", async () => {
    fetchCompare.mockResolvedValue(st());
    const { rerender } = render(<SelectionCompareCard gen={0} refreshBusy={false} start={false} />);
    expect(screen.getByTestId("sc-state").textContent).toBe("위 전향 기록을 읽은 뒤 이번 주 후보를 계산합니다.");
    rerender(<SelectionCompareCard gen={0} refreshBusy={true} start={false} />);
    expect(fetchCompare).not.toHaveBeenCalled();
    rerender(<SelectionCompareCard gen={1} refreshBusy={false} start={true} />);
    await waitFor(() => expect(screen.getByTestId("sc-current")).toBeInTheDocument());
    expect(fetchCompare).toHaveBeenCalledTimes(1);
  });

  it("좁은 화면 CSS — 카드는 넘치지 않게 꺾고(anywhere) · 760px 아래 표 숨김 · 묶음 보임 · 이름표 줄바꿈(실화면 420 캡처로 확인한 규칙)", () => {
    const css = readFileSync(path.join(__dirname, "..", "..", "globals.css"), "utf8");
    expect(css).toMatch(/\.sc-card \{[^}]*word-break: keep-all; overflow-wrap: anywhere;/);
    const media = css.slice(css.indexOf(".sc-stack { display: none;"));
    const block = media.slice(media.indexOf("@media (max-width: 760px)"), media.indexOf("}\n}") + 3);
    expect(block).toContain(".sc-table-wrap { display: none; }");
    expect(block).toContain(".sc-stack { display: flex; }");
    expect(block).toContain(".sc-tag { white-space: normal; }");
    expect(block).toContain(".sc-card { padding: 14px 10px; }");
  });

  it("판정 §2-1 — 순서만 다르면 '같은 후보 · 순서만 다름'(다르다고 하지 않음 · 현재 계산 제목 그대로)", async () => {
    await show(
      st({
        match: {
          state: "order",
          why: null,
          cells: [
            { range: "high", way: "base", state: "order", out: [], in: [], n_saved: 3, n_now: 3 },
            { range: "high", way: "exp", state: "same", out: [], in: [], n_saved: 3, n_now: 3 },
            { range: "small", way: "base", state: "same", out: [], in: [], n_saved: 3, n_now: 3 },
            { range: "small", way: "exp", state: "same", out: [], in: [], n_saved: 3, n_now: 3 },
          ],
        },
      }),
    );
    const m = screen.getByTestId("sc-match");
    expect(m.textContent).toContain("현재 계산과 같은 후보입니다 — 순서만 다른 칸이 있습니다");
    expect(m.textContent).toContain("많이 오른 범위 · 1개월 수익률 순위 — 같은 3개 · 순서만 다름");
    expect(m.textContent).not.toContain("다릅니다");
    expect(m.querySelector(".sc-same")).not.toBeNull();
    expect(screen.getByTestId("sc-current").textContent).not.toContain("확정 후보와 다름");
  });

  it("판정 §2-2 — 확정 · 현재 모두 선정 부족인 범위는 '3개'라고 하지 않음 · 한쪽만 선정 부족이면 그 사실", async () => {
    const few = { n_saved: 0, n_now: 0, out: [], in: [] };
    await show(
      st({
        match: {
          state: "same",
          why: null,
          cells: [
            { range: "high", way: "base", state: "same", out: [], in: [], n_saved: 3, n_now: 3 },
            { range: "high", way: "exp", state: "same", out: [], in: [], n_saved: 3, n_now: 3 },
            { range: "small", way: "base", state: "same", ...few },
            { range: "small", way: "exp", state: "same", ...few },
          ],
        },
      }),
    );
    const m = screen.getByTestId("sc-match").textContent!;
    expect(m).toContain("현재 계산과 같습니다 — 확정한 후보와 같은 후보 · 같은 순서");
    expect(m).toContain("소폭 오른 범위 — 확정 때와 현재 모두 선정 부족(비교 가능 3개 미만)");
    expect(m).not.toContain("3개 ·");
    cleanup();
    await show(
      st({
        match: {
          state: "differ",
          why: null,
          cells: [
            { range: "high", way: "base", state: "same", out: [], in: [], n_saved: 3, n_now: 3 },
            { range: "high", way: "exp", state: "same", out: [], in: [], n_saved: 3, n_now: 3 },
            { range: "small", way: "base", state: "diff", out: [], in: ["458760", "446720", "0008S0"], n_saved: 0, n_now: 3 },
            { range: "small", way: "exp", state: "diff", out: ["091220"], in: [], n_saved: 3, n_now: 0 },
          ],
        },
      }),
    );
    const d = screen.getByTestId("sc-match").textContent!;
    expect(d).toContain("소폭 오른 범위 · 1개월 수익률 순위 — 확정 때 선정 부족 · 현재 계산은 3개(TIGER 미국배당다우존스타겟커버드콜2호");
    expect(d).toContain("소폭 오른 범위 · 고정 50:50(비교용) — 현재 계산은 선정 부족 · 확정 때 3개(TIGER 은행)");
  });

  it("F1 — 요청 뒤 재조회 번호가 바뀌면(부모 · 동기) 그 응답은 버림 · 전향 기록을 다시 읽는 동안 '앞서 읽은 값' 표시", async () => {
    const epoch = { current: 1 };
    let first: (v: SelectionCompareStatus) => void = () => undefined;
    fetchCompare.mockImplementationOnce(() => new Promise((r) => (first = r)));
    const { rerender } = render(<SelectionCompareCard gen={1} refreshBusy={false} epoch={epoch} />);
    epoch.current = 2; // 재조회 시작(화면을 다시 그리기 전)
    await act(async () => first(st()));
    expect(screen.queryByTestId("sc-current")).toBeNull();
    fetchCompare.mockResolvedValueOnce(st());
    rerender(<SelectionCompareCard gen={2} refreshBusy={false} epoch={epoch} />);
    await waitFor(() => expect(screen.getByTestId("sc-current")).toBeInTheDocument());
    rerender(<SelectionCompareCard gen={2} refreshBusy={false} epoch={epoch} waiting />);
    expect(screen.getByTestId("sc-rereading").textContent).toBe("다시 읽는 중 — 아래는 앞서 읽은 값입니다");
  });

  it("F1 경계 — 재조회 중이면 값이 없을 때의 앞 실패 안내 · 값이 있을 때의 다시 읽기 실패 경고를 쓰지 않음", async () => {
    fetchCompare.mockRejectedValueOnce(new Error("compare down"));
    const { rerender } = render(<SelectionCompareCard gen={1} refreshBusy={false} />);
    await waitFor(() => expect(screen.getByTestId("sc-state").textContent).toContain("선별식 비교를 읽지 못했습니다"));
    rerender(<SelectionCompareCard gen={1} refreshBusy={false} waiting />);
    expect(screen.getByTestId("sc-state").textContent).toBe(
      "다시 읽는 중 — 위 전향 기록을 읽은 뒤 이번 주 후보를 다시 계산합니다.",
    );
    expect(text()).not.toContain("읽지 못했습니다");
    cleanup();
    fetchCompare.mockResolvedValueOnce(st());
    const r2 = render(<SelectionCompareCard gen={1} refreshBusy={false} />);
    await waitFor(() => expect(screen.getByTestId("sc-current")).toBeInTheDocument());
    fetchCompare.mockRejectedValueOnce(new Error("down"));
    r2.rerender(<SelectionCompareCard gen={2} refreshBusy={false} />);
    await waitFor(() => expect(screen.getByTestId("sc-stale")).toBeInTheDocument());
    r2.rerender(<SelectionCompareCard gen={2} refreshBusy={false} waiting />);
    expect(screen.queryByTestId("sc-stale")).toBeNull();
    expect(screen.getByTestId("sc-rereading")).toBeInTheDocument();
  });

  it.each(["실패", "상태 오류"])("F1 경계 — 재조회 번호가 바뀐 뒤 도착한 앞 요청의 %s 도 쓰지 않음", async (kind) => {
    const epoch = { current: 1 };
    let settle: () => void = () => undefined;
    fetchCompare.mockImplementationOnce(
      () =>
        new Promise((resolve, reject) => {
          settle = () =>
            kind === "실패" ? reject(new Error("앞 요청 실패")) : resolve({ ...st(), status_error: "앞 요청 상태 오류" });
        }),
    );
    render(<SelectionCompareCard gen={1} refreshBusy={false} epoch={epoch} />);
    epoch.current = 2;
    await act(async () => settle());
    expect(text()).not.toContain("앞 요청");
    expect(text()).not.toContain("읽지 못했습니다");
  });
});
