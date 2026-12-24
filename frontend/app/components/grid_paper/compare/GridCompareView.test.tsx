// POC8-08(PLAN V1 §6 · §10 AC1 ~ AC4 · 판정 2026-12-23) — 「나의 사팔 전략 설정 및 비교」 화면 흐름.
// API 는 가짜(백엔드 실제 출력 고정본 = gridCompareFixtures.json) · 기대 수치는 설계 · 목업 값(+130,935 · −4.30% 등).
import { describe, it, expect, beforeEach, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import fx from "./gridCompareFixtures.json";
import { allocPreview } from "@/lib/gridCompareText";

const fetchState = vi.fn();
const fetchSteps = vi.fn();
const fetchCompare = vi.fn();
const fetchSaved = vi.fn();
const fetchPlan = vi.fn();
const postComparison = vi.fn();
const postPlan = vi.fn();
const postObservation = vi.fn();
vi.mock("@/lib/api/gridCompare", async (orig) => ({
  ...(await orig<typeof import("@/lib/api/gridCompare")>()),
  fetchCmpState: (...a: unknown[]) => fetchState(...a),
  fetchCmpSteps: (...a: unknown[]) => fetchSteps(...a),
  fetchCmpCompare: (...a: unknown[]) => fetchCompare(...a),
  fetchCmpSaved: (...a: unknown[]) => fetchSaved(...a),
  fetchCmpPlan: (...a: unknown[]) => fetchPlan(...a),
  postCmpComparison: (...a: unknown[]) => postComparison(...a),
  postCmpPlan: (...a: unknown[]) => postPlan(...a),
  postCmpObservation: (...a: unknown[]) => postObservation(...a),
}));

import GridCompareView from "./GridCompareView";

const text = (id: string) => screen.getByTestId(id).textContent ?? "";
const val = (id: string) => (screen.getByTestId(id) as HTMLInputElement).value;
const type = (id: string, v: string) => fireEvent.change(screen.getByTestId(id), { target: { value: v } });
const gotoEvidence = vi.fn();
const onRows = vi.fn();

function view(props: Partial<{ reloadKey: number; locked: string | null; evidenceDays: string[] }> = {}) {
  return <GridCompareView reloadKey={props.reloadKey ?? 0} locked={props.locked ?? null} evidenceDays={props.evidenceDays ?? []} onGotoEvidence={gotoEvidence} onEvidenceRows={onRows} />;
}

async function open(state: unknown = fx.state0, props = {}) {
  fetchState.mockResolvedValue(state);
  const r = render(view(props));
  await waitFor(() => expect(screen.getByTestId("gc-modes")).toBeTruthy());
  return r;
}

function fillCompare(budget = "10,000,000") {
  fireEvent.click(screen.getByTestId("gc-mode-compare"));
  type("gc-first", "2026-10-30");
  type("gc-last", "2026-12-04");
  type("gc-budget", budget);
  for (const [p, w] of [
    ["a_", "1"],
    ["b_", "2"],
  ]) {
    type(`gc-${p}gap`, "5");
    type(`gc-${p}levels`, "10");
    type(`gc-${p}weight`, w);
    fireEvent.click(screen.getByTestId(`gc-${p}entry-open`));
  }
}

async function compared() {
  await open(fx.state1);
  fillCompare();
  fetchCompare.mockResolvedValue(fx.compare);
  fireEvent.click(screen.getByTestId("gc-calc"));
  await waitFor(() => expect(screen.getByTestId("gc-result")).toBeTruthy());
}

beforeEach(() => {
  cleanup();
  vi.resetAllMocks();
});

describe("첫 화면 — 방식을 먼저 고름", () => {
  it("미리 고른 방식 없음 · 보관한 비교 · 내 모의 계획 개수", async () => {
    await open(fx.state1);
    expect(screen.getByText("위에서 하실 일을 고르세요")).toBeTruthy();
    expect(screen.getByTestId("gc-mode-compare").getAttribute("aria-pressed")).toBe("false");
    expect(screen.getByTestId("gc-mode-forward").getAttribute("aria-pressed")).toBe("false");
    expect(screen.queryByTestId("gc-compare")).toBeNull();
    expect(screen.queryByTestId("gc-forward")).toBeNull();
    expect(text("gc-list-comps")).toBe("보관한 비교 1");
    expect(text("gc-list-plans")).toBe("내 모의 계획 0");
    // 판정 Q6 §2 — [내 모의 계획] 옆 [새 모의] · 누르면 무엇이 되는지 바로 옆에
    expect(text("gc-new-plan")).toBe("새 모의");
    expect(screen.getByText("[새 모의] = 빈 초안 · 이미 시작한 계획은 그대로")).toBeTruthy();
  });

  it("지난 기간 비교 입력 — 예산 · 간격 · 최대 회차 빈칸 · 1호 배수 1 · 첫 진입 미선택(판정 Q3)", async () => {
    await open();
    fireEvent.click(screen.getByTestId("gc-mode-compare"));
    expect(val("gc-budget")).toBe("");
    for (const p of ["a_", "b_"]) {
      expect(val(`gc-${p}gap`)).toBe("");
      expect(val(`gc-${p}levels`)).toBe("");
      expect(val(`gc-${p}weight`)).toBe("1");
      expect((screen.getByTestId(`gc-${p}entry-open`) as HTMLInputElement).checked).toBe(false);
      expect((screen.getByTestId(`gc-${p}entry-dip`) as HTMLInputElement).checked).toBe(false);
      expect(text(`gc-${p}gap-note`)).toBe("매매 간격은 더 살 때(값이 내림)와 팔 때(값이 오름) 모두 씁니다");
      expect(text(`gc-${p}alloc`)).toBe("예산 · 최대 보유 회차 · 첫 매수 크기를 넣으면 회차별 배정액이 보입니다");
    }
    // 판정 Q6 §1 — 칸 이름은 쉬운 말
    const setting = screen.getByTestId("gc-setting-a_");
    for (const label of ["매매 간격(%)", "최대 보유 회차", "첫 매수 크기(배)", "첫 매수 시점", "첫날 시가에 바로", "기준가에서 간격만큼 내리면"]) {
      expect(within(setting).getByText(label)).toBeTruthy();
    }
    // 기간이 비었거나 문제가 없으면 첫 화면 안내 없음
    expect(screen.queryByTestId("gc-basis-problem")).toBeNull();
  });

  it("첫 매수 크기 옆 배정액 = 서버 배정 계산과 같은 값(칸을 바꾸면 바로)", async () => {
    await open(fx.state1);
    fillCompare();
    // 서버 settings.allocate 실제 출력: (10,000,000 · 10회 · 1배) → 1,000,000 × 10 · (· 2배) → 1,818,181 · 909,090 × 9 · 남는 돈 9
    expect(text("gc-a_alloc")).toBe("회차별 배정 · 첫 매수 1배 → 1호 1,000,000원 · 2 ~ 10호 각 1,000,000원 · 남는 돈 0원(현금)");
    expect(text("gc-b_alloc")).toBe("회차별 배정 · 첫 매수 2배 → 1호 1,818,181원 · 2 ~ 10호 각 909,090원 · 남는 돈 9원(현금)");
    expect(fx.steps_cmp.allocations).toEqual(Array(10).fill(1000000));
    type("gc-a_levels", "1");
    expect(text("gc-a_alloc")).toBe("회차별 배정 · 첫 매수 1배 → 1호 10,000,000원(예산 전부)");
    type("gc-a_weight", "1.234");
    expect(text("gc-a_alloc")).toBe("예산 · 최대 보유 회차 · 첫 매수 크기를 넣으면 회차별 배정액이 보입니다");
  });

  it("배정 미리 보기 계산 = 서버 settings.allocate 실제 출력(소수 배수 · 1회 · 2회 · 100억)", () => {
    const s = (levels: string, w: string) => ({ gap_pct: "5", levels, first_weight: w, entry: "open" as const });
    expect(allocPreview("1234567", s("7", "1.25"))).toEqual({ first: 212856, rest: 170285, levels: 7, left: 1 });
    expect(allocPreview("5000000", s("1", "3"))).toEqual({ first: 5000000, rest: 0, levels: 1, left: 0 });
    expect(allocPreview("999999", s("2", "0.5"))).toEqual({ first: 333333, rest: 666666, levels: 2, left: 0 });
    expect(allocPreview("10000000000", s("10", "99.99"))).toEqual({ first: 9174236168, rest: 91751536, levels: 10, left: 8 });
    expect(allocPreview("", s("10", "1"))).toBeNull();
    expect(allocPreview("1000", s("11", "1"))).toBeNull();
    expect(allocPreview("1000", s("10", "0"))).toBeNull();
  });

  it("확인 가능한 기간 — 7월 이후 구간 · 9/22 ~ 10/28 키움 문구 · 근거 필요 날짜 · [이 구간으로]", async () => {
    await open();
    fireEvent.click(screen.getByTestId("gc-mode-compare"));
    const rows = within(screen.getByTestId("gc-periods")).getAllByRole("row");
    const t = rows.map((r) => r.textContent ?? "");
    // 7월 이후에 끝나는 구간부터(실제 가격판 — 7/29 까지의 구간은 4/30 부터 이어짐)
    expect(t[1]).toContain("4/30 ~ 7/29");
    expect(t[1]).toContain("4/29 · 101,045원");
    expect(t[2]).toContain("7/31 ~ 10/28");
    expect(t[2]).toContain("59");
    expect(t[2]).toContain("7/30 · 87,635원");
    expect(t[2]).toContain("9/22 ~ 10/28 키움 원가격 · 기준가 연속 확인 · 이 구간 거래소 OHLC 교차대조 없음");
    expect(t[3]).toContain("10/30 ~ 12/4");
    expect(t[3]).toContain("10/29 · 94,465원");
    expect(t[4]).toContain("12/7 ~ 12/22");
    expect(t[4]).toContain("근거 필요");
    fireEvent.click(screen.getByTestId("gc-pick-2026-07-31"));
    expect(val("gc-first")).toBe("2026-07-31");
    expect(val("gc-last")).toBe("2026-10-28");
    expect(text("gc-basis")).toContain("7/30 종가 87,635원");
    expect(text("gc-basis")).toContain("연속 59거래일 비교 가능");
    // 문제가 없는 기간의 기준 · 범위는 [확인 가능한 기간 보기] 안(판정 Q6 §1)
    expect(screen.getByTestId("gc-periods-detail").contains(screen.getByTestId("gc-basis"))).toBe(true);
    expect(screen.queryByTestId("gc-basis-problem")).toBeNull();
    // 근거 필요 줄의 [가격 근거 저장] = 공통 근거 칸으로
    fireEvent.click(screen.getByTestId("gc-periods-evidence"));
    expect(gotoEvidence).toHaveBeenCalledTimes(1);
  });

  it("구간 중간 날부터 — 기준종가는 고른 첫 평가일의 앞날 종가 · 거래일이 아니면 정할 수 없음(검증자 r1 F1)", async () => {
    await open();
    fireEvent.click(screen.getByTestId("gc-mode-compare"));
    type("gc-first", "2026-11-03");
    type("gc-last", "2026-12-04");
    // 구간 10/30 ~ 12/4 의 기준(10/29 · 94,465원)이 아니라 11/2 종가(백엔드 고정본 · 단계표 기준과 같은 값)
    expect(text("gc-basis")).toContain("전날 기준종가 · 11/2 종가 92,945원");
    expect(text("gc-basis")).not.toContain("10/29");
    // 구간 첫날이면 구간 기준 그대로
    type("gc-first", "2026-10-30");
    expect(text("gc-basis")).toContain("전날 기준종가 · 10/29 종가 94,465원");
    // 구간 안이지만 거래일이 아닌 날(일요일)
    type("gc-first", "2026-11-01");
    expect(text("gc-basis-problem")).toBe("첫 평가일이 거래일이 아니어서 기준종가를 정할 수 없음 — 거래일로 바꿔 주세요");
    expect(text("gc-basis")).not.toContain("전날 기준종가");
    // 한 구간 안이 아닌 기간(분배락일 10/29 를 가로지름) — 첫 화면에 이유와 할 일
    type("gc-first", "2026-10-20");
    expect(text("gc-basis-problem")).toBe("고른 기간이 비교할 수 있는 한 구간 안에 있지 않음 — 아래 [확인 가능한 기간 보기]에서 구간을 고르세요");
    expect(screen.queryByTestId("gc-basis")).toBeNull();
  });
});

describe("AC1 · AC2 — 비교 결과", () => {
  it("칸 오류는 칸 옆에 · 계산하지 않음", async () => {
    await open();
    fillCompare("");
    type("gc-a_gap", "0");
    fetchCompare.mockResolvedValue(fx.compare_err);
    fireEvent.click(screen.getByTestId("gc-calc"));
    await waitFor(() => expect(screen.getByText("값이 비어 있음")).toBeTruthy());
    expect(screen.getByText("0 보다 크고 100 보다 작게")).toBeTruthy();
    expect(screen.queryByTestId("gc-result")).toBeNull();
  });

  it("칸을 고치면 그 칸의 오류 글만 지움(다른 칸 오류는 남김)", async () => {
    await open();
    fillCompare("");
    type("gc-a_gap", "0");
    fetchCompare.mockResolvedValue(fx.compare_err);
    fireEvent.click(screen.getByTestId("gc-calc"));
    await waitFor(() => expect(screen.getByText("0 보다 크고 100 보다 작게")).toBeTruthy());
    type("gc-a_gap", "5");
    expect(screen.queryByText("0 보다 크고 100 보다 작게")).toBeNull();
    expect(screen.getByText("값이 비어 있음")).toBeTruthy();
    type("gc-budget", "10000000");
    expect(screen.queryByText("값이 비어 있음")).toBeNull();
    // 예산 칸은 세 자리 쉼표로 보이고(기존 사팔 예산 칸과 같은 규칙) · 숫자 아닌 글자는 받지 않음
    expect(val("gc-budget")).toBe("10,000,000");
    type("gc-budget", "12a34만");
    expect(val("gc-budget")).toBe("1,234");
  });

  it("실행 · 저장 줄 버튼 = 큰 버튼(btn-md 아님) · 칸 옆 보조 버튼 = 중간(btn-md)", async () => {
    await compared();
    for (const id of ["gc-calc", "gc-steps-btn", "gc-save", "gc-prepare-A", "gc-prepare-B", "gc-copy"]) {
      expect(screen.getByTestId(id).className).not.toContain("btn-md");
    }
    expect(screen.getByTestId("gc-copy-a").className).toContain("btn-md");
    expect(screen.getByTestId("gc-new-plan").className).toContain("btn-md"); // 목록 열기 줄 = 중간 · 같은 줄 같은 크기
    expect(screen.getByTestId("gc-list-plans").className).toContain("btn-md");
  });

  it("단계표를 연 뒤 칸을 바꾸면 [새로 보기] · 바꾸기 전 표는 남김 · 누르면 새 값으로 다시", async () => {
    await open(fx.state1);
    fillCompare();
    fetchSteps.mockResolvedValue(fx.steps_cmp);
    fireEvent.click(screen.getByTestId("gc-steps-btn"));
    await waitFor(() => expect(screen.getByTestId("gc-steps-A")).toBeTruthy());
    expect(text("gc-steps-btn")).toBe("예상 단계표 접기");
    expect(screen.queryByTestId("gc-steps-stale")).toBeNull();
    type("gc-b_weight", "3");
    expect(text("gc-steps-btn")).toBe("예상 단계표 새로 보기");
    expect(text("gc-steps-stale")).toContain("아래 표는 바꾸기 전 값");
    expect(screen.getByTestId("gc-steps-A")).toBeTruthy();
    fireEvent.click(screen.getByTestId("gc-steps-btn"));
    await waitFor(() => expect(fetchSteps).toHaveBeenCalledTimes(4));
    expect(fetchSteps.mock.calls[3][0]).toMatchObject({ first_weight: "3" });
    await waitFor(() => expect(text("gc-steps-btn")).toBe("예상 단계표 접기"));
    expect(screen.queryByTestId("gc-steps-stale")).toBeNull();
    fireEvent.click(screen.getByTestId("gc-steps-btn"));
    expect(screen.queryByTestId("gc-steps-A")).toBeNull();
    expect(fetchSteps).toHaveBeenCalledTimes(4);
  });

  it("판정 Q6 — 결론 한 줄 → 개조식 요약 → 손익 · 최대낙폭 표 하나 → 바뀜 한 줄 · 나머지는 [자세히 보기] 안(목업 C 값)", async () => {
    await compared();
    expect(fetchCompare).toHaveBeenCalledWith({
      budget: "10000000",
      first: "2026-10-30",
      last: "2026-12-04",
      a: { gap_pct: "5", levels: "10", first_weight: "1", entry: "open" },
      b: { gap_pct: "5", levels: "10", first_weight: "2", entry: "open" },
    });
    expect(text("gc-conclusion")).toBe("결론 · 이 기간에는 A 사팔이 가장 많이 남김 · 비용 뺀 손익 +130,935원(+1.31%) · 최대낙폭 −4.30%");
    expect(within(screen.getByTestId("gc-bullets")).getAllByRole("listitem").map((l) => l.textContent)).toEqual([
      "사팔을 더해 달라진 돈(사팔 − 같은 설정 분할) · A +106,405원 · B +91,856원",
      "분할매수 후 보유 − 바로 보유 · A +1,061,409원 · B +962,023원",
      "모의 예산 중 평균 투자 비중 · A 사팔 28.0% · B 사팔 33.5% · 바로 보유 99.9%",
      "수익과 낙폭이 엇갈림 · 손익은 A 사팔이 가장 큼 · 최대낙폭은 A 분할 후 보유가 가장 작음",
    ]);
    // 첫 화면 표 = 비용 뺀 손익 · 고점에서 가장 많이 빠진 폭 두 값만(6행)
    const main = screen.getByTestId("gc-rows");
    expect(within(main).getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["방식", "비용 뺀 손익", "고점에서 가장 많이 빠진 폭"]);
    expect(within(main).getAllByRole("row")).toHaveLength(7);
    expect(text("gc-row-cash")).toBe("현금 보유0원(0.00%)해당 없음");
    expect(text("gc-row-a_grid")).toBe("A 사팔+130,935원(+1.31%)−4.30%");
    expect(text("gc-row-hold")).toBe("바로 보유−1,036,879원(−10.37%)−21.29%");
    expect(text("gc-flips")).toBe("체결 가정에 따라 바뀜 · A 분할 후 보유의 순손익 +24,530원 → −15,839원 · 보조 계산 (가)");
    // 계좌 총액 · 남은 현금 · 회복 · 일별 거래 · 가격 근거 · 다른 체결 가정 = [자세히 보기] 하나 안(처음 접힘)
    const more = screen.getByTestId("gc-more");
    expect(more.tagName).toBe("DETAILS");
    expect(more.hasAttribute("open")).toBe(false);
    for (const id of ["gc-rows-full", "gc-split-diff", "gc-flips-all", "gc-daily", "gc-fills-a_grid", "gc-aux", "gc-evidence-detail", "gc-copy-preview"]) {
      expect(more.contains(screen.getByTestId(id))).toBe(true);
    }
    for (const id of ["gc-conclusion", "gc-bullets", "gc-rows", "gc-flips", "gc-save", "gc-prepare-A"]) expect(more.contains(screen.getByTestId(id))).toBe(false);
    expect(main.textContent).not.toContain("10,130,935");
    const d = within(screen.getByTestId("gc-split-diff")).getAllByRole("row").map((r) => r.textContent);
    expect(d[1]).toBe("바로 샀을 때와 나눠 샀을 때의 차이분할 후 보유가 바로 보유보다 얼마 더 남았는지+1,061,409원+962,023원");
    expect(d[2]).toBe("나눠 산 뒤 계속 보유했을 때와 사팔했을 때의 차이사팔이 같은 설정의 분할 후 보유보다 얼마 더 남았는지+106,405원+91,856원");
    // 판정 Q7 — 펼친 맨 위(요약 바로 밑)에 비용 뺀 손익 한 줄 · 여섯 값을 네 묶음으로
    expect(more.children[1]).toBe(screen.getByTestId("gc-pnl-line"));
    expect((screen.getByTestId("gc-pnl-line") as HTMLElement).hidden).toBe(false);
    expect(text("gc-pnl-line")).toBe("비용 뺀 손익현금 보유 0원바로 보유 −1,036,879원분할 후 보유 A +24,530원 / B −74,856원사팔 A +130,935원 / B +17,000원");
    expect(more.textContent).toContain("'바로 샀을 때와 나눠 샀을 때의 차이'에는 매수 시점과 투자한 금액의 차이가 함께 들어 있음");
    expect(d[3]).toBe("사팔 평균 투자 비중(바로 보유 99.9%)28.0%33.5%");
    expect(text("gc-full-cash")).toBe("현금 보유10,000,0000(0.00%)해당 없음해당 없음10,000,0000.0%0일—");
    expect(text("gc-full-hold")).toContain("미회복 · 24거래일 경과");
    expect(text("gc-full-a_grid")).toContain("10,130,935");
    expect(text("gc-full-a_grid")).toContain("11/30 회복 · 20거래일");
    expect(text("gc-full-a_grid")).toContain("매수 9 · 매도 6 · 재매수 4");
    expect(text("gc-full-b_split")).toContain("끝은 원금 아래");
  });

  it("'두 차이를 더하면'은 화면에 보인 두 값의 합(AC5 2차 · 12/24 실제 비교 값)", async () => {
    await open(fx.state1);
    fillCompare();
    const diffs = { ...fx.compare.result.diffs, "a_split-hold": "-93803.28", "a_grid-a_split": "-3059.35", "b_split-hold": "-101620.22", "b_grid-b_split": "0" };
    fetchCompare.mockResolvedValue({ ...fx.compare, result: { ...fx.compare.result, diffs } });
    fireEvent.click(screen.getByTestId("gc-calc"));
    await waitFor(() => expect(screen.getByTestId("gc-result")).toBeTruthy());
    const d = within(screen.getByTestId("gc-split-diff")).getAllByRole("row").map((r) => r.textContent);
    expect(d[1]).toBe("바로 샀을 때와 나눠 샀을 때의 차이분할 후 보유가 바로 보유보다 얼마 더 남았는지−93,803원−101,620원");
    expect(d[2]).toBe("나눠 산 뒤 계속 보유했을 때와 사팔했을 때의 차이사팔이 같은 설정의 분할 후 보유보다 얼마 더 남았는지−3,059원0원");
    // 반올림 전 합(−96,862.63)이면 −96,863 — 보이는 두 값의 합 −96,862 와 1원 어긋남
    expect(screen.getByText(/두 차이를 더하면/).textContent).toBe("두 차이를 더하면 바로 보유 대비 차이 · A −96,862원 · B −101,620원");
  });

  it("입력이 바뀌면 이전 조건 결과 · 보관 · 모의 준비 막음(목업 F)", async () => {
    await compared();
    fireEvent.click(screen.getByTestId("gc-choice-A"));
    expect((screen.getByTestId("gc-save") as HTMLButtonElement).disabled).toBe(false);
    type("gc-b_weight", "3");
    expect(text("gc-stale")).toContain("이전 조건으로 계산한 결과입니다");
    expect((screen.getByTestId("gc-save") as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByTestId("gc-prepare-A") as HTMLButtonElement).disabled).toBe(true);
  });

  it("선택을 고르기 전엔 보관 불가 · 둘 다 보류면 모의 준비 버튼 없음", async () => {
    await compared();
    expect((screen.getByTestId("gc-save") as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByTestId("gc-prepare-A").textContent).toBe("A로 모의 준비");
    // 판정 Q6 §2 — 누르면 비교 선택도 함께 보관되는 것을 버튼 바로 아래에
    expect(text("gc-prepare-note-A")).toBe("[A로 모의 준비] = 비교와 선택(A)도 함께 보관하고 A 설정의 초안을 엶 · 계획은 [모의 시작]에서 확정");
    expect(text("gc-save")).toBe("선택 보관");
    fireEvent.click(screen.getByTestId("gc-choice-both_hold"));
    expect(screen.queryByTestId("gc-prepare-A")).toBeNull();
    expect(screen.queryByTestId("gc-prepare-B")).toBeNull();
    expect(within(screen.getByTestId("gc-act-notes")).getAllByRole("listitem").map((l) => l.textContent)).toEqual(["[선택 보관] = 비교와 선택만 저장 · 모의는 시작하지 않음"]);
  });
});

describe("AC3 — 비교와 선택 보관 · 같은 요청 재시도", () => {
  it("이유 비움 그대로 보냄 · 응답을 놓치면 같은 번호로 다시 · 저장 뒤 '초안 열기'", async () => {
    await compared();
    fireEvent.click(screen.getByTestId("gc-choice-A"));
    postComparison.mockRejectedValueOnce(new Error("요청 시간 초과"));
    fireEvent.click(screen.getByTestId("gc-save"));
    await waitFor(() => expect(text("gc-msg")).toContain("같은 요청으로 확인합니다"));
    postComparison.mockResolvedValueOnce({ ...fx.post_comp, outcome: "already", code: "ALREADY", message: "이미 보관한 비교입니다(같은 요청)" });
    fireEvent.click(screen.getByTestId("gc-save"));
    await waitFor(() => expect(text("gc-msg")).toBe("이미 보관한 비교입니다(같은 요청)"));
    const [a, b] = postComparison.mock.calls.map((c) => c[0]);
    expect(a.request_id).toMatch(/^[0-9a-f]{32}$/);
    expect(b.request_id).toBe(a.request_id);
    expect(a).toMatchObject({ choice: "A", reason: "", budget: "10000000", fingerprint: fx.compare.result.fingerprint, board_id: fx.compare.board_id });
    expect(text("gc-prepare-note-A")).toBe("[A로 모의 준비] = A 설정의 초안만 엶 · 계획은 [모의 시작]에서 확정");
    expect(text("gc-prepare-note-B")).toBe("[B로 모의 준비] = 비교와 선택(B)도 함께 보관하고 B 설정의 초안을 엶 · 계획은 [모의 시작]에서 확정");
  });

  it("다른 이유면 다른 번호 · 서버가 결과가 달라졌다고 하면 같은 조건으로 다시 계산", async () => {
    await compared();
    fireEvent.click(screen.getByTestId("gc-choice-B"));
    type("gc-reason", "1호를 크게");
    postComparison.mockResolvedValueOnce({ outcome: "stale", code: "STALE_RESULT", message: "저장하지 않음 · 보이던 결과와 지금 계산이 다름", request_id: null });
    fireEvent.click(screen.getByTestId("gc-save"));
    await waitFor(() => expect(fetchCompare).toHaveBeenCalledTimes(2));
    expect(postComparison.mock.calls[0][0]).toMatchObject({ choice: "B", reason: "1호를 크게" });
    expect(fetchCompare.mock.calls[1][0]).toEqual(fetchCompare.mock.calls[0][0]);
  });

  it("복사 글 — 개인 비교 · 회고 · 부호 바뀜 · 선택 · 이유 비움", async () => {
    await compared();
    fireEvent.click(screen.getByTestId("gc-choice-undecided"));
    const pre = within(screen.getByTestId("gc-copy-preview")).getByText(/개인 비교 · 회고/).textContent ?? "";
    expect(pre).toContain("[개인 비교 · 회고] KODEX 200 · 2026-10-30 ~ 2026-12-04(26거래일) · 원금 10,000,000원");
    expect(pre).toContain("분할 − 바로 보유: A +1,061,409 · B +962,023 / 사팔 − 같은 분할: A +106,405 · B +91,856");
    expect(pre).toContain("평균 투자 비중(사팔) A 28.0% · B 33.5% · 순서 미확인 0일");
    expect(pre).toContain("A: 매매 간격 5% · 최대 보유 10회 · 첫 매수 1배 · 첫날 시가에 바로 / B: 매매 간격 5% · 최대 보유 10회 · 첫 매수 2배 · 첫날 시가에 바로");
    expect(pre).toContain("체결 가정에 따라 결과가 바뀜: A 분할 후 보유의 순손익 +24,530원 → −15,839원 · 보조 계산 (가)");
    expect(pre).toContain("선택: 아직 미정 · 이유 비움");
  });

  it("분배락을 가로지르는 기간 — 비교할 수 없음 · 가능한 구간 버튼", async () => {
    await open();
    fillCompare();
    type("gc-first", "2026-09-30");
    type("gc-last", "2026-11-20");
    fetchCompare.mockResolvedValue(fx.compare_blocked);
    fireEvent.click(screen.getByTestId("gc-calc"));
    await waitFor(() => expect(text("gc-blocked")).toContain("이 기간은 비교할 수 없음"));
    expect(text("gc-blocked")).toContain("2026-10-29 분배락일");
    fireEvent.click(within(screen.getByTestId("gc-blocked")).getAllByRole("button", { name: "이 구간으로" })[0]);
    expect(val("gc-first")).toBe("2026-10-30");
    expect(val("gc-last")).toBe("2026-12-04");
  });

  it("갱신 중이면 저장 막음 · 다시 읽기(reloadKey)면 같은 조건으로 다시 계산", async () => {
    fetchState.mockResolvedValue(fx.state1);
    const r = render(view({ locked: "최신 자료 갱신 중에는 저장하지 않습니다 — 끝난 뒤 다시 확인해 주세요" }));
    await waitFor(() => expect(screen.getByTestId("gc-modes")).toBeTruthy());
    fillCompare();
    fetchCompare.mockResolvedValue(fx.compare);
    fireEvent.click(screen.getByTestId("gc-calc"));
    await waitFor(() => expect(screen.getByTestId("gc-result")).toBeTruthy());
    fireEvent.click(screen.getByTestId("gc-choice-A"));
    expect((screen.getByTestId("gc-save") as HTMLButtonElement).disabled).toBe(true);
    r.rerender(view({ reloadKey: 1 }));
    await waitFor(() => expect(fetchCompare).toHaveBeenCalledTimes(2));
    expect(fetchCompare.mock.calls[1][0]).toEqual(fetchCompare.mock.calls[0][0]);
  });
});

describe("AC3 · AC4 — 모의 준비 · 앞으로 모의", () => {
  it("[A로 모의 준비] = 선택 A 로 보관한 뒤 초안 · 예산 빈칸 · 비교 때 예산 옆에", async () => {
    await compared();
    postComparison.mockResolvedValueOnce({ ...fx.post_comp, state: fx.state1 });
    fireEvent.click(screen.getByTestId("gc-prepare-A"));
    await waitFor(() => expect(screen.getByTestId("gc-forward")).toBeTruthy());
    expect(postComparison.mock.calls[0][0]).toMatchObject({ choice: "A", reason: "" });
    expect(text("gc-fwd-source")).toBe("가져온 곳 · 보관한 비교(10/30 ~ 12/4) 의 A");
    expect(val("gc-fwd-budget")).toBe("");
    expect(screen.getByText("10,000,000원")).toBeTruthy();
    expect(val("gc-gap")).toBe("5");
    expect(val("gc-levels")).toBe("10");
    expect(val("gc-weight")).toBe("1");
    expect(text("gc-fwd-basis")).toContain("12/24(목) 09:00 시가부터 시작");
    expect(text("gc-fwd-basis")).toContain("기준 · 12/22(화) 종가 83,200원(원가격 확인");
  });

  it("비교와 다른 칸 = '비교 값 → 새 값' · 변경 이유 칸 · 같은 조건으로 표시하지 않음", async () => {
    await compared();
    postComparison.mockResolvedValueOnce({ ...fx.post_comp, state: fx.state1 });
    fireEvent.click(screen.getByTestId("gc-prepare-A"));
    await waitFor(() => expect(screen.getByTestId("gc-forward")).toBeTruthy());
    expect(val("gc-fwd-budget")).toBe("");
    expect(text("gc-fwd-diff")).toBe("비교와 다른 칸 · 가상 예산을 넣으면 비교 예산과 대조합니다");
    type("gc-fwd-budget", "10000000");
    expect(text("gc-fwd-diff")).toContain("비교와 다른 칸 · 없음");
    expect(screen.queryByTestId("gc-fwd-reason")).toBeNull();
    type("gc-fwd-budget", "5,000,000");
    expect(val("gc-fwd-budget")).toBe("5,000,000");
    type("gc-weight", "2");
    expect(text("gc-fwd-diff")).toContain("비교와 다른 칸 2개");
    expect(text("gc-fwd-diff")).toContain("예산 · 10,000,000원 → 5,000,000원");
    expect(text("gc-fwd-diff")).toContain("첫 매수 크기 · 1배 → 2배");
    expect(text("gc-alloc")).toBe("회차별 배정 · 첫 매수 2배 → 1호 909,090원 · 2 ~ 10호 각 454,545원 · 남는 돈 5원(현금)");
    expect(text("gc-fwd-diff")).not.toContain("없음");
    expect(screen.getByTestId("gc-fwd-reason")).toBeTruthy();
  });

  it("[모의 시작] → 가져온 비교 · 본 기준일 · 자료판을 보냄 · 시작 대기 화면", async () => {
    await compared();
    postComparison.mockResolvedValueOnce({ ...fx.post_comp, state: fx.state1 });
    fireEvent.click(screen.getByTestId("gc-prepare-A"));
    await waitFor(() => expect(screen.getByTestId("gc-forward")).toBeTruthy());
    type("gc-fwd-budget", "5,000,000");
    postPlan.mockResolvedValueOnce({ ...fx.post_plan, state: fx.state1 });
    fetchPlan.mockResolvedValueOnce(fx.plan_view);
    fireEvent.click(screen.getByTestId("gc-start"));
    await waitFor(() => expect(screen.getByTestId("gc-plan")).toBeTruthy());
    expect(postPlan.mock.calls[0][0]).toMatchObject({
      budget: "5000000",
      setting: { gap_pct: "5", levels: "10", first_weight: "1", entry: "open" },
      source: { comparison: fx.post_comp.request_id, side: "A" },
      change_reason: "",
      copied_from: null,
      seen_board: fx.state1.board_id,
      seen_base_day: "2026-12-22",
    });
    expect(fetchPlan).toHaveBeenCalledWith(fx.post_plan.request_id);
    expect(text("gc-plan-waiting")).toContain("시작 대기 — 2026-12-24 마감 뒤 첫 평가");
    expect(text("gc-plan-waiting")).toContain("가상 예산 5,000,000원 · 아직 모의 매수 없음");
    expect(text("gc-plan")).toContain("비교와 다른 칸 · 예산 · 10,000,000원 → 5,000,000원");
    expect(text("gc-plan")).toContain("변경 이유 · 이유 비움");
  });

  it("근거가 없으면 시작 막음 · 조회 종가와 원가격 확인 전을 따로 · [가격 근거 저장]은 공통 패널로", async () => {
    await open(fx.state0, { evidenceDays: ["2026-12-07", "2026-12-08"] });
    fireEvent.click(screen.getByTestId("gc-mode-forward"));
    expect(text("gc-fwd-blocked")).toContain("지금은 시작할 수 없음");
    expect(text("gc-fwd-blocked")).toContain("2026-12-22 마감 원종가를 확인할 수 없음(가격 근거 필요)");
    expect(text("gc-fwd-blocked")).toContain("마지막 마감일 12/22(화) · 조회 종가 83,200원 · 원가격 확인 전");
    expect(text("gc-fwd-blocked")).toContain("장 마감 뒤 받은 시세가 아직 없어 지금 근거를 저장할 수 없는 날: 12/9 · 12/10");
    expect((screen.getByTestId("gc-start") as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByTestId("gc-goto-evidence"));
    expect(gotoEvidence).toHaveBeenCalledTimes(1);
    expect(text("gc-forward")).toContain("연결된 비교 · 없음");
  });

  it("판정 Q2 — 이 화면이 필요한 근거 행을 공통 칸으로 올림(행마다 그 상태의 자료판) · 행을 못 읽으면 안내", async () => {
    await open(fx.state0);
    const ev = fx.state0.evidence_rows;
    await waitFor(() => expect(onRows).toHaveBeenLastCalledWith(ev.rows.map((r) => ({ ...r, batch: ev.batch }))));
    expect(onRows.mock.lastCall?.[0].map((r: { day: string }) => r.day)).toEqual(fx.state0.needed_evidence);
    expect(screen.queryByTestId("gc-ev-rows-error")).toBeNull();
    cleanup();
    await open({ ...fx.state1, evidence_rows: { batch: null, rows: [], error: "InputError" } });
    await waitFor(() => expect(onRows).toHaveBeenLastCalledWith([]));
    expect(text("gc-ev-rows-error")).toBe("가격 근거를 저장할 시세 행을 읽지 못함(InputError) — [최신 자료 갱신] 뒤 다시 확인해 주세요");
  });

  it("앞으로 모의 — 시작 거절 뒤 고친 칸의 오류만 지움 · 단계표는 칸을 바꾸면 [새로 보기]", async () => {
    await open(fx.state1);
    fireEvent.click(screen.getByTestId("gc-mode-forward"));
    fetchSteps.mockResolvedValue(fx.steps_err);
    fireEvent.click(screen.getByTestId("gc-fwd-steps-btn"));
    await waitFor(() => expect(screen.getAllByText("값이 비어 있음").length).toBe(1));
    expect(screen.getByText("1 ~ 10")).toBeTruthy();
    type("gc-gap", "5");
    expect(screen.queryByText("0 보다 크고 100 보다 작게")).toBeNull();
    expect(screen.getByText("1 ~ 10")).toBeTruthy();
    expect(text("gc-fwd-steps-btn")).toBe("예상 단계표 새로 보기");
    expect(text("gc-fwd-steps-stale")).toContain("아래 표는 바꾸기 전 값");
    type("gc-fwd-budget", "5000000");
    type("gc-levels", "10");
    fireEvent.click(screen.getByTestId("gc-entry-open"));
    fetchSteps.mockResolvedValue(fx.steps_fwd);
    fireEvent.click(screen.getByTestId("gc-fwd-steps-btn"));
    await waitFor(() => expect(text("gc-fwd-steps-btn")).toBe("예상 단계표 접기"));
    expect(fetchSteps.mock.calls[1][0]).toEqual({ budget: "5000000", gap_pct: "5", levels: "10", first_weight: "1", entry: "open" });
    expect(text("gc-start-note")).toBe("누르면 새 계획 1건 확정 · 다른 계획은 그대로");
    expect(screen.queryByText("1 ~ 10")).toBeNull();
    expect(screen.queryByTestId("gc-fwd-steps-stale")).toBeNull();
  });

  it("비교 없이 새 설정 — 설정 이유 칸 · 가져온 곳 없음으로 보냄", async () => {
    await open(fx.state1);
    fireEvent.click(screen.getByTestId("gc-mode-forward"));
    type("gc-fwd-budget", "3000000");
    type("gc-gap", "3");
    type("gc-levels", "5");
    fireEvent.click(screen.getByTestId("gc-entry-dip"));
    type("gc-fwd-reason", "작게 시험");
    postPlan.mockResolvedValueOnce({ outcome: "invalid", code: "NO_SESSION", message: "다음 정규장 일정 확인 필요", request_id: null });
    fireEvent.click(screen.getByTestId("gc-start"));
    await waitFor(() => expect(text("gc-msg")).toBe("다음 정규장 일정 확인 필요"));
    expect(postPlan.mock.calls[0][0]).toMatchObject({ source: null, change_reason: "작게 시험", budget: "3000000", setting: { gap_pct: "3", levels: "5", first_weight: "1", entry: "dip" } });
  });
});

describe("AC4 — 내 모의 계획 · 결과 보관 · 보관한 비교 열기", () => {
  it("진행 중 평가 — 먼저 마지막 평가일 · 손익 · 남은 현금 · 보유 회차 · 다음 매수 · 매도 기준가 · 나머지는 [자세히 보기]", async () => {
    await open(fx.state2);
    fireEvent.click(screen.getByTestId("gc-list-plans"));
    fetchPlan.mockResolvedValueOnce(fx.plan_running);
    fireEvent.click(within(screen.getByTestId("gc-plans")).getByRole("button", { name: "열기" }));
    await waitFor(() => expect(screen.getByTestId("gc-plan-running")).toBeTruthy());
    const li = within(screen.getByTestId("gc-plan-running")).getAllByRole("listitem").map((l) => l.textContent);
    expect(li).toEqual(["마지막 평가일 12/24(목) · 손익 −21,628원(−0.43%)", "남은 현금 4,582,166원 · 보유 1회차", "다음 모의 매수 2호 79,230원 · 다음 모의 매도 1호 87,570원"]);
    const more = screen.getByTestId("gc-plan-more");
    expect(more.tagName).toBe("DETAILS");
    expect(more.textContent).toContain("계좌 총액 4,978,372원");
    expect(more.textContent).toContain("현금 보유 손익 0원");
    expect(more.contains(screen.getByTestId("gc-plan-fills"))).toBe(true);
    expect(text("gc-plan-fills")).toContain("이 계획 회차별 모의 체결(1건)");
    expect(text("gc-plan-setting")).toBe("매매 간격 5% · 최대 보유 10회 · 첫 매수 1배 · 첫날 시가에 바로 · 비교 A에서");
    expect(screen.getByText("이 설정으로 새 모의 초안 · 이 계획은 그대로")).toBeTruthy();
  });

  it("시작 전 거래일 근거 필요 — 아직 평가한 날 없음 · 근거 저장 안내", async () => {
    await open(fx.state2);
    fireEvent.click(screen.getByTestId("gc-list-plans"));
    fetchPlan.mockResolvedValueOnce(fx.plan_need);
    fireEvent.click(within(screen.getByTestId("gc-plans")).getByRole("button", { name: "열기" }));
    await waitFor(() => expect(screen.getByTestId("gc-plan-stop")).toBeTruthy());
    expect(within(screen.getByTestId("gc-plan-stop")).getAllByRole("listitem").map((l) => l.textContent)).toEqual([
      "아직 평가한 날 없음",
      "시작 전 거래일 2026-12-23 가격 근거 필요 — 근거를 저장하면 평가",
      "가격 근거 저장 뒤 같은 시작점에서 다시 계산",
    ]);
    expect(screen.queryByTestId("gc-plan-running")).toBeNull();
    expect(within(screen.getByTestId("gc-plan-stop")).getByRole("button", { name: "가격 근거 저장" })).toBeTruthy();
  });

  it("시작 전 거래일이 이어지지 않음 — 멈춘 이유만 · 근거 저장 안내 없음", async () => {
    await open(fx.state2);
    fireEvent.click(screen.getByTestId("gc-list-plans"));
    fetchPlan.mockResolvedValueOnce({
      ...fx.plan_need,
      stop: "시작 전 거래일 2026-12-23 분배락 — 기준 종가 뒤 값이 이어지지 않아 평가하지 않음",
      stop_kind: "blocked",
    });
    fireEvent.click(within(screen.getByTestId("gc-plans")).getByRole("button", { name: "열기" }));
    await waitFor(() => expect(text("gc-plan-stop")).toContain("이어지지 않아 평가하지 않음"));
    expect(within(screen.getByTestId("gc-plan-stop")).queryByRole("button")).toBeNull();
    expect(within(screen.getByTestId("gc-plan-stop")).getAllByRole("listitem")).toHaveLength(2);
  });

  it("[결과 보관] → 보던 평가의 지문 · 끝 날 · 본 시각 · 보관값과 다시 계산을 따로", async () => {
    await open(fx.state2);
    fireEvent.click(screen.getByTestId("gc-list-plans"));
    fetchPlan.mockResolvedValueOnce(fx.plan_running);
    fireEvent.click(within(screen.getByTestId("gc-plans")).getByRole("button", { name: "열기" }));
    await waitFor(() => expect(screen.getByTestId("gc-observe")).toBeTruthy());
    postObservation.mockResolvedValueOnce(fx.post_obs);
    fetchPlan.mockResolvedValueOnce(fx.plan_observed);
    fireEvent.click(screen.getByTestId("gc-observe"));
    await waitFor(() => expect(text("gc-observations")).toContain("보관한 관찰 1개"));
    expect(postObservation.mock.calls[0][0]).toMatchObject({
      plan: fx.plan_running.plan.request_id,
      end_day: "2026-12-24",
      fingerprint: fx.plan_running.result.fingerprint,
      board_id: fx.plan_running.board_id,
      seen_at: fx.plan_running.now,
    });
    const rows = within(screen.getByTestId("gc-observations")).getAllByRole("row").map((r) => r.textContent ?? "");
    expect(rows[1]).toContain("보관값(그때 본 값)");
    expect(rows[1]).toContain("−21,628");
    expect(rows[2]).toContain("지금 자료로 다시 계산");
    expect(rows[2]).toContain("별도 계산");
  });

  it("보관한 비교 열기 — 그때 행으로 다시 계산 · 고른 쪽만 '초안 열기' · 다시 보관하지 않음", async () => {
    await open(fx.state1);
    fireEvent.click(screen.getByTestId("gc-list-comps"));
    fetchSaved.mockResolvedValueOnce(fx.saved);
    fireEvent.click(within(screen.getByTestId("gc-comps")).getByRole("button", { name: "열기" }));
    await waitFor(() => expect(screen.getByTestId("gc-saved-banner")).toBeTruthy());
    expect(fetchSaved).toHaveBeenCalledWith(fx.saved.saved.request_id);
    expect(text("gc-saved-banner")).toContain("선택 A · 이유 비움");
    expect(text("gc-saved-banner")).not.toContain("이유 이유");
    expect(screen.queryByTestId("gc-save")).toBeNull();
    expect(screen.queryByTestId("gc-prepare-B")).toBeNull();
    expect(screen.getByTestId("gc-prepare-A").textContent).toBe("A로 모의 준비");
    expect(text("gc-prepare-note-A")).toBe("[A로 모의 준비] = A 설정의 초안만 엶 · 계획은 [모의 시작]에서 확정");
    fireEvent.click(screen.getByTestId("gc-prepare-A"));
    await waitFor(() => expect(screen.getByTestId("gc-forward")).toBeTruthy());
    expect(postComparison).not.toHaveBeenCalled();
    expect(text("gc-fwd-source")).toBe("가져온 곳 · 보관한 비교(10/30 ~ 12/4) 의 A");
  });

  it("[설정 복사] — 그 계획 설정으로 새 초안 · 예산 빈칸 · 가져온 비교 없음", async () => {
    await open(fx.state2);
    fireEvent.click(screen.getByTestId("gc-list-plans"));
    fetchPlan.mockResolvedValueOnce(fx.plan_running);
    fireEvent.click(within(screen.getByTestId("gc-plans")).getByRole("button", { name: "열기" }));
    await waitFor(() => expect(screen.getByTestId("gc-copy-setting")).toBeTruthy());
    fireEvent.click(screen.getByTestId("gc-copy-setting"));
    expect(text("gc-forward")).toContain("가져온 곳 · 내 모의 계획 설정 복사");
    expect(val("gc-fwd-budget")).toBe("");
    expect(val("gc-gap")).toBe("5");
    // [새 모의] = 늘 빈 초안(복사해 둔 초안이 있어도)
    fireEvent.click(screen.getByTestId("gc-new-plan"));
    expect(text("gc-forward")).toContain("연결된 비교 · 없음");
    expect(val("gc-gap")).toBe("");
  });

  it("계획 두 건 — 목록은 종목 · 설정 · 적용일로 구별 · 각각 자기 번호로 다시 엶", async () => {
    const second = {
      ...fx.state2.plans[0],
      request_id: "e4d3cbd1263f6447c07d363dc6f8553c",
      budget: 1000000,
      setting: { ...fx.state2.plans[0].setting, gap_pct: "3.00" },
      start_day: "2026-12-28",
      start_open_at: "2026-12-28T09:00:00+09:00",
      source: null,
      diff: [],
      copied_from: fx.state2.plans[0].request_id,
      confirmed_at: "2026-12-24T05:00:00Z",
    };
    await open({ ...fx.state2, plans: [...fx.state2.plans, second] });
    expect(text("gc-list-plans")).toBe("내 모의 계획 2");
    fireEvent.click(screen.getByTestId("gc-list-plans"));
    const rows = within(screen.getByTestId("gc-plans")).getAllByRole("listitem").map((l) => l.textContent);
    expect(rows).toEqual([
      "KODEX 200 · 매매 간격 5% · 최대 보유 10회 · 첫 매수 1배 · 첫날 시가에 바로 · 예산 5,000,000원 · 12/24(목) 시가부터 적용 · 비교 A에서 · 12/23 10:00 확정열기",
      "KODEX 200 · 매매 간격 3% · 최대 보유 10회 · 첫 매수 1배 · 첫날 시가에 바로 · 예산 1,000,000원 · 12/28(월) 시가부터 적용 · 다른 계획 설정 복사 · 12/24 14:00 확정열기",
    ]);
    fetchPlan.mockResolvedValueOnce(fx.plan_running);
    fireEvent.click(within(screen.getByTestId("gc-plans")).getAllByRole("button", { name: "열기" })[1]);
    await waitFor(() => expect(fetchPlan).toHaveBeenCalledWith(second.request_id));
    fetchPlan.mockResolvedValueOnce(fx.plan_running);
    fireEvent.click(within(screen.getByTestId("gc-plans")).getAllByRole("button", { name: "열기" })[0]);
    await waitFor(() => expect(fetchPlan).toHaveBeenLastCalledWith(fx.state2.plans[0].request_id));
  });
});
