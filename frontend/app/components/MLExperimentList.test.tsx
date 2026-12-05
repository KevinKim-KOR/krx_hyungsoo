// POC7-08(PLAN V1 §3-3 · 판정 M8 ~ M11 · 목업 V1 C) — 「이전 자료·실험」 '마감한 실험' 목록.
// POC7-09(RESULT 판정 2026-12-02 §3 · M13) — POC7-09 승인 문구 행.
// POC7-10(RESULT 판정 2026-12-04 §3 · M14) — POC7-10 승인 문구 행.
// POC7-11(RESULT 판정 2026-12-05 §3) — 첫 행 = POC7-11 승인 문구 · 둘째 POC7-10 · 셋째 POC7-09 · 넷째 POC7-07(그대로).
// 행마다 제목 · 주제 · 미채택 이유가 바로 보임 · [자세히]에 평가 기간 · 수치 · 결과 위치 · 실행 식별값.
// 경로 · 실행 식별값은 접힘 안에만(쉬운 화면 글).
import { describe, it, expect } from "vitest";
import { render, screen, within } from "@testing-library/react";
import MLExperimentList, { EXPERIMENTS } from "./MLExperimentList";

describe("MLExperimentList", () => {
  it("행 순서 = 최근 마감부터(POC7-11 → POC7-10 → POC7-09 → POC7-07)", () => {
    render(<MLExperimentList />);
    expect(screen.getByRole("heading", { level: 2, name: "마감한 실험" })).toBeInTheDocument();
    const items = screen.getAllByTestId("mx-item");
    expect(items).toHaveLength(4);
    expect(items).toHaveLength(EXPERIMENTS.length);
    expect(items[0].textContent).toContain("급락 신호 비중 조절과 고정 비중 비교(POC7-11)");
    expect(items[1].textContent).toContain("급락 후 단계적 재진입 검증(POC7-10)");
    expect(items[2].textContent).toContain("주간 ETF 후보의 변동성 반영(POC7-09)");
    expect(items[3].textContent).toContain("POC7-07 주간 ETF 선별 가중치 재선택");
  });

  it("첫 행 POC7-11 — 판정서 §3 승인 문구(제목 · 주제 · 결론 및 반영)", () => {
    render(<MLExperimentList />);
    const first = screen.getAllByTestId("mx-item")[0];
    expect(first.textContent).toContain("급락 신호 비중 조절과 고정 비중 비교(POC7-11)");
    expect(first.textContent).toContain("2026-12-05 마감");
    expect(first.textContent).toContain(
      "KODEX 200의 비중을 급락과 회복에 맞춰 바꾸면, 월초에 같은 목표 비중으로 되돌리는 방식보다 수익을 크게 내주지 않으면서 낙폭을 줄일 수 있는가",
    );
    const adopt = within(first).getByTestId("mx-adopt");
    expect(adopt.querySelector(".ml-readiness-badge")!.textContent).toBe("미채택");
    expect(adopt.textContent).toContain("회고 설명 · 운영 미채택.");
    const lines = Array.from(adopt.querySelectorAll(":scope > div")).map((d) => d.textContent);
    expect(lines).toEqual([
      "20bp에서 고정 비중 대비 최대낙폭 개선 +7.16%p, 연복리 차이 +0.60%p였다.",
      "실제 평균 ETF 비중 차이 5.17%p가 한도를 넘었고, 40bp에서는 계속 보유 대비 연복리 차이 −1.63%p가 하한에 미달했다.",
    ]);
  });

  it("첫 행 자세히 — 판정 · 평가 기간 · 상세 근거 · 규칙 · 가격 · 수치 표(판정서 §2) · 결과서 · 판정서 · 실행 기록", () => {
    render(<MLExperimentList />);
    const d = screen.getAllByTestId("mx-item")[0].querySelector("details")!;
    expect(d.querySelector("summary")!.textContent).toBe("자세히 · POC7-11 결과 근거");
    const t = d.textContent!;
    for (const want of [
      "2026-12-05 RESULT PASS",
      "회고 설명",
      "운영에 쓰지 않음",
      "2021-01-04 ~ 2026-09-21(이미 본 기간을 다시 비교)",
      "2021-01-04~2026-09-21 회고 비교. 결과서 §8 공식 결과·§9 자료·§15 검증자 판정.",
      "세 계좌의 최대낙폭은 모두 같은 2026-06-22~07-30 하락에서 났다.",
      "봉인 KRX 기준가 연결 가격 모의 · 분배금 현금흐름 별도 계상 없음",
      "docs/ai_result/POC7/POC7_11_DRAWDOWN_TIMING_VS_FIXED_ALLOCATION_RESULT.md",
      "docs/ai_design/POC7/POC7_11_DRAWDOWN_TIMING_VS_FIXED_ALLOCATION_RESULT_DECISION_2026-12-05.md",
      "state/ml/research/poc7_11/(맥북에만 있음)",
      "공식 실행 20261205T023608Z_7c7ec7c2",
      "잠금 20261205T023527Z_824b0a4a",
      "최종 검산 20261205T023656Z_6556f2f5",
    ]) {
      expect(t).toContain(want);
    }
    const head = Array.from(d.querySelectorAll("thead th")).map((c) => c.textContent);
    expect(head).toEqual(["사전 기준", "공식 결과", "판정"]);
    const rows = Array.from(d.querySelectorAll("tbody tr")).map((r) =>
      Array.from(r.querySelectorAll("td")).map((c) => c.textContent),
    );
    expect(rows).toEqual([
      ["20bp 고정 비중 대비 최대낙폭 개선 +3.00%p 이상", "+7.16%p", "충족"],
      ["20bp 고정 비중 대비 연복리 차이 −0.50%p 이상", "+0.60%p", "충족"],
      ["20bp 계속 보유 대비 연복리 차이 −1.50%p 이상", "−1.10%p", "충족"],
      ["20bp 계속 보유 대비 최대낙폭 개선 0%p 초과", "+10.54%p", "충족"],
      ["20bp 고정 비중과의 실제 평균 ETF 비중 차이 5.00%p 이하", "5.17%p", "미달"],
      ["40bp 계속 보유 대비 연복리 차이 −1.50%p 이상", "−1.63%p", "미달"],
    ]);
  });

  it("둘째 행 POC7-10 — 판정서 §3 승인 문구(제목 · 주제 · 결론 및 반영) 그대로", () => {
    render(<MLExperimentList />);
    const first = screen.getAllByTestId("mx-item")[1];
    expect(first.textContent).toContain("급락 후 단계적 재진입 검증(POC7-10)");
    expect(first.textContent).toContain("2026-12-04 마감");
    expect(first.textContent).toContain(
      "급락 뒤 KODEX 200 비중을 50%로 줄였을 때, 반등 초기에 75%로 복귀하면 확인까지 기다리는 것보다 비용 후 성과가 개선되는가",
    );
    const adopt = within(first).getByTestId("mx-adopt");
    expect(adopt.querySelector(".ml-readiness-badge")!.textContent).toBe("미채택");
    expect(adopt.textContent).toContain("추가 효용 미관측 · 운영 미채택.");
    const lines = Array.from(adopt.querySelectorAll(":scope > div")).map((d) => d.textContent);
    expect(lines).toEqual([
      "급락 11건에서 조기 복귀의 수익은 대기보다 평균 +0.874%p 높았다.",
      "계속 보유 대비 수익 차이 −1.761%p와 최대낙폭 개선 +0.682%p는 사전 기준에 미달했다.",
    ]);
  });

  it("둘째 행 자세히 — POC7-10 판정 · 평가 기간 · 상세 근거 · 규칙 · 수치 표 · 실행 기록 그대로", () => {
    render(<MLExperimentList />);
    const d = screen.getAllByTestId("mx-item")[1].querySelector("details")!;
    expect(d.querySelector("summary")!.textContent).toBe("자세히 · POC7-10 결과 근거");
    const t = d.textContent!;
    for (const want of [
      "2026-12-04 RESULT PASS",
      "추가 효용 미관측(회고)",
      "운영에 쓰지 않음",
      "2021-10-06 ~ 2026-06-08에 시작한 급락 11건 · 6묶음",
      "회고 11건·6묶음, 편도 20bp. 결과서 §8 공식 실행·§9 자료와 분모·§21 검증자 판정.",
      "A는 50%로 줄인 뒤 저점 대비 10% 회복에 복귀하고, B는 같은 방어 뒤 5% 회복에서 75%로 먼저 복귀한다.",
      "봉인 KRX 기준가 연결 가격 모의 · 분배금 현금흐름 별도 계상 없음",
      "docs/ai_result/POC7/POC7_10_POST_DRAWDOWN_REENTRY_RESULT.md",
      "docs/ai_design/POC7/POC7_10_POST_DRAWDOWN_REENTRY_RESULT_DECISION_2026-12-04.md",
      "state/ml/research/poc7_10/(맥북에만 있음)",
      "공식 실행 20261203T083028Z_aafa1301",
      "잠금 20261203T082950Z_c16dd4a1",
      "최종 검산 20261204T012516Z_11db336d",
    ]) {
      expect(t).toContain(want);
    }
    const head = Array.from(d.querySelectorAll("thead th")).map((c) => c.textContent);
    expect(head).toEqual(["사전 기준(사례당 평균 · 편도 20bp)", "공식 결과", "판정"]);
    const rows = Array.from(d.querySelectorAll("tbody tr")).map((r) =>
      Array.from(r.querySelectorAll("td")).map((c) => c.textContent),
    );
    expect(rows).toEqual([
      ["B−A 수익 차이 +0.250%p 이상", "+0.874%p", "충족"],
      ["B의 계속 보유 대비 최대낙폭 개선 +2.000%p 이상", "+0.682%p", "미달"],
      ["B−계속 보유 수익 차이 −1.000%p 이상", "−1.761%p", "미달"],
    ]);
  });

  it("셋째 행 POC7-09 — 판정서 §3 승인 문구 그대로", () => {
    render(<MLExperimentList />);
    const second = screen.getAllByTestId("mx-item")[2];
    expect(second.textContent).toContain("주간 ETF 후보의 변동성 반영(POC7-09)");
    expect(second.textContent).toContain("2026-12-02 마감");
    expect(second.textContent).toContain(
      "1개월 수익률 차이가 1.00%p 이내인 후보 중 일간 변동성이 더 낮은 ETF를 고르면, 수익을 지키면서 하락 부담을 줄일 수 있는가",
    );
    const adopt = within(second).getByTestId("mx-adopt");
    expect(adopt.querySelector(".ml-readiness-badge")!.textContent).toBe("미채택");
    const lines = Array.from(adopt.querySelectorAll(":scope > div")).map((d) => d.textContent);
    expect(lines).toEqual([
      "많이 오른 범위는 수익과 하락폭 개선의 95% 하한이 기준 미달이었다.",
      "소폭 오른 범위는 비용 후 수익이 주당 평균 0.135%p 낮아 허용 범위를 벗어났다.",
    ]);
  });

  it("셋째 행 자세히 — POC7-09 판정 · 기준 · 수치 표 · 결과서 · 판정서 · 실행 기록 그대로", () => {
    render(<MLExperimentList />);
    const d = screen.getAllByTestId("mx-item")[2].querySelector("details")!;
    expect(d.querySelector("summary")!.textContent).toBe("자세히 · POC7-09 결과 근거");
    const t = d.textContent!;
    for (const want of [
      "2026-12-02 RESULT PASS",
      "많이 오른 범위 = 회고 설명",
      "소폭 오른 범위 = 추가 효용 미관측",
      "사전 기준(95% 하한) = 수익 차이 −0.05 이상 · 하락폭 개선 +0.05 이상",
      "docs/ai_result/POC7/POC7_09_WEEKLY_ETF_VOLATILITY_SELECTION_RESULT.md",
      "docs/ai_design/POC7/POC7_09_WEEKLY_ETF_VOLATILITY_SELECTION_RESULT_DECISION_2026-12-02.md",
      "공식 실행 20261202T023227Z_0f475359",
      "잠금 20261202T023125Z_84cd8dbe",
    ]) {
      expect(t).toContain(want);
    }
    const rows = Array.from(d.querySelectorAll("tbody tr")).map((r) =>
      Array.from(r.querySelectorAll("td")).map((c) => c.textContent),
    );
    expect(rows).toEqual([
      ["수익 차이 평균", "+0.027", "−0.135"],
      ["수익 차이 95% 구간", "−0.080 ~ +0.127", "−0.302 ~ +0.024"],
      ["하락폭 개선 평균", "+0.096", "+0.229"],
      ["하락폭 개선 95% 구간", "+0.022 ~ +0.175", "+0.148 ~ +0.318"],
    ]);
  });

  it("넷째 행 POC7-07 — 제목 · 주제 · 운영 반영 · 자세히 그대로", () => {
    render(<MLExperimentList />);
    const third = screen.getAllByTestId("mx-item")[3];
    expect(third.textContent).toContain("POC7-07 주간 ETF 선별 가중치 재선택");
    expect(third.textContent).toContain("2026-12-01 마감");
    expect(third.textContent).toContain(
      "최근 성과로 순위 개선 비중을 매주 바꾸면 다음 주 후보 성과가 좋아지는지 비교",
    );
    const adopt = within(third).getByTestId("mx-adopt").textContent!;
    expect(adopt).toContain("미채택");
    expect(adopt).toContain("비용을 반영한 주당 평균 성과가 고정 50:50 보다 낮았음.");
    expect(adopt).toContain("많이 오른 범위 −0.089%p");
    expect(adopt).toContain("소폭 오른 범위 −0.028%p");
    const d = third.querySelector("details")!;
    expect(d.querySelector("summary")!.textContent).toBe("자세히 · POC7-07 결과 근거");
    for (const want of [
      "2026-12-01 RESULT PASS",
      "두 범위 모두 추가 효용 미관측",
      "편입 · 청산 각 0.2% 비용 · 분배금 미반영",
      "−0.260 ~ +0.081",
      "docs/ai_result/POC7/POC7_07_WEEKLY_ETF_ROLLING_WEIGHT_RESULT.md",
      "공식 실행 20261130T160023Z_2256d90a",
      "잠금 20261130T155913Z_411e5477",
    ]) {
      expect(d.textContent).toContain(want);
    }
  });

  it("경로 · 실행 식별값은 접힘 안에만(행마다)", () => {
    const { container } = render(<MLExperimentList />);
    const outside = container.cloneNode(true) as HTMLElement;
    outside.querySelectorAll("details").forEach((d) => d.remove());
    const text = outside.textContent!;
    expect(text).toContain("급락 신호 비중 조절과 고정 비중 비교(POC7-11)");
    expect(text).toContain("급락 후 단계적 재진입 검증(POC7-10)");
    expect(text).toContain("주간 ETF 후보의 변동성 반영(POC7-09)");
    expect(text).toContain("POC7-07 주간 ETF 선별 가중치 재선택");
    for (const no of [
      "docs/",
      "state/",
      "20261130T",
      "20261202T",
      "20261203T",
      "20261204T",
      "20261205T",
      "RESULT PASS",
      "봉인",
    ]) {
      expect(text).not.toContain(no);
    }
  });
});
