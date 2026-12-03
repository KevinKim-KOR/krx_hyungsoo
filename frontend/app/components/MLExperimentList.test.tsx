// POC7-08(PLAN V1 §3-3 · 판정 M8 ~ M11 · 목업 V1 C) — 「이전 자료·실험」 '마감한 실험' 목록.
// POC7-09(RESULT 판정 2026-12-02 §3 · M13) — 첫 행 = POC7-09 승인 문구 · 둘째 행 = POC7-07(그대로).
// 행마다 제목 · 주제 · 미채택 이유가 바로 보임 · [자세히]에 평가 기간 · 수치 · 결과 위치 · 실행 식별값.
// 경로 · 실행 식별값은 접힘 안에만(쉬운 화면 글).
import { describe, it, expect } from "vitest";
import { render, screen, within } from "@testing-library/react";
import MLExperimentList, { EXPERIMENTS } from "./MLExperimentList";

describe("MLExperimentList", () => {
  it("행 순서 = 최근 마감부터(POC7-09 → POC7-07)", () => {
    render(<MLExperimentList />);
    expect(screen.getByRole("heading", { level: 2, name: "마감한 실험" })).toBeInTheDocument();
    const items = screen.getAllByTestId("mx-item");
    expect(items).toHaveLength(2);
    expect(items).toHaveLength(EXPERIMENTS.length);
    expect(items[0].textContent).toContain("주간 ETF 후보의 변동성 반영(POC7-09)");
    expect(items[1].textContent).toContain("POC7-07 주간 ETF 선별 가중치 재선택");
  });

  it("첫 행 POC7-09 — 판정서 §3 승인 문구(제목 · 주제 · 미채택 · 범위별 이유)", () => {
    render(<MLExperimentList />);
    const first = screen.getAllByTestId("mx-item")[0];
    expect(first.textContent).toContain("주간 ETF 후보의 변동성 반영(POC7-09)");
    expect(first.textContent).toContain("2026-12-02 마감");
    expect(first.textContent).toContain(
      "1개월 수익률 차이가 1.00%p 이내인 후보 중 일간 변동성이 더 낮은 ETF를 고르면, 수익을 지키면서 하락 부담을 줄일 수 있는가",
    );
    const adopt = within(first).getByTestId("mx-adopt");
    expect(adopt.querySelector(".ml-readiness-badge")!.textContent).toBe("미채택");
    // 범위마다 한 줄(줄바꿈 단위)
    const lines = Array.from(adopt.querySelectorAll(":scope > div")).map((d) => d.textContent);
    expect(lines).toEqual([
      "많이 오른 범위는 수익과 하락폭 개선의 95% 하한이 기준 미달이었다.",
      "소폭 오른 범위는 비용 후 수익이 주당 평균 0.135%p 낮아 허용 범위를 벗어났다.",
    ]);
  });

  it("첫 행 자세히 — 판정 · 평가 기간 · 비교 기준(가격 표기) · 두 범위 수치(95% 구간) · 결과서 · 판정서 · 실행 기록", () => {
    render(<MLExperimentList />);
    const d = screen.getAllByTestId("mx-item")[0].querySelector("details")!;
    expect(d.querySelector("summary")!.textContent).toBe("자세히 · POC7-09 결과 근거");
    const t = d.textContent!;
    for (const want of [
      "2026-12-02 RESULT PASS",
      "많이 오른 범위 = 회고 설명",
      "소폭 오른 범위 = 추가 효용 미관측",
      "운영에 쓰지 않음",
      "2021-01-08 ~ 2026-08-21",
      "사전 기준(95% 하한) = 수익 차이 −0.05 이상 · 하락폭 개선 +0.05 이상",
      "편입 · 청산 각 0.2% 비용",
      "봉인 KRX 기준가 연결 가격 모의 · 분배금 현금흐름 별도 계상 없음",
      "docs/ai_result/POC7/POC7_09_WEEKLY_ETF_VOLATILITY_SELECTION_RESULT.md",
      "docs/ai_design/POC7/POC7_09_WEEKLY_ETF_VOLATILITY_SELECTION_RESULT_DECISION_2026-12-02.md",
      "state/ml/research/poc7_09/(맥북에만 있음)",
      "공식 실행 20261202T023227Z_0f475359",
      "잠금 20261202T023125Z_84cd8dbe",
    ]) {
      expect(t).toContain(want);
    }
    // 수치 표 = 판정서 §2 값(행 이름 · 많이 오른 · 소폭 오른)
    const head = Array.from(d.querySelectorAll("thead th")).map((c) => c.textContent);
    expect(head).toEqual(["변동성 반영 방식의 차이(기존 방식 대비)", "많이 오른 · 294주", "소폭 오른 · 286주"]);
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

  it("둘째 행 POC7-07 — 제목 · 주제 · 운영 반영(미채택 · 이유 · 두 범위 수치) 그대로", () => {
    render(<MLExperimentList />);
    const second = screen.getAllByTestId("mx-item")[1];
    expect(second.textContent).toContain("POC7-07 주간 ETF 선별 가중치 재선택");
    expect(second.textContent).toContain("2026-12-01 마감");
    expect(second.textContent).toContain(
      "최근 성과로 순위 개선 비중을 매주 바꾸면 다음 주 후보 성과가 좋아지는지 비교",
    );
    const adopt = within(second).getByTestId("mx-adopt").textContent!;
    expect(adopt).toContain("미채택");
    expect(adopt).toContain("비용을 반영한 주당 평균 성과가 고정 50:50 보다 낮았음.");
    expect(adopt).toContain("많이 오른 범위 −0.089%p");
    expect(adopt).toContain("소폭 오른 범위 −0.028%p");
  });

  it("둘째 행 자세히 — 판정 · 평가 기간 · 비교 기준 · 수치(95% 구간) · 결과서 · 판정서 · 실행 기록 그대로", () => {
    render(<MLExperimentList />);
    const d = screen.getAllByTestId("mx-item")[1].querySelector("details")!;
    expect(d.querySelector("summary")!.textContent).toBe("자세히 · POC7-07 결과 근거");
    const t = d.textContent!;
    for (const want of [
      "2026-12-01 RESULT PASS",
      "두 범위 모두 추가 효용 미관측",
      "2021-01-08 ~ 2026-08-21",
      "편입 · 청산 각 0.2% 비용 · 분배금 미반영",
      "많이 오른 · 293주",
      "소폭 오른 · 281주",
      "+0.031",
      "+0.051",
      "−0.260 ~ +0.081",
      "−0.151 ~ +0.072",
      "docs/ai_result/POC7/POC7_07_WEEKLY_ETF_ROLLING_WEIGHT_RESULT.md",
      "docs/ai_design/POC7/POC7_07_WEEKLY_ETF_ROLLING_WEIGHT_RESULT_DECISION_2026-12-01.md",
      "state/ml/research/poc7_07/(맥북에만 있음)",
      "공식 실행 20261130T160023Z_2256d90a",
      "잠금 20261130T155913Z_411e5477",
    ]) {
      expect(t).toContain(want);
    }
  });

  it("경로 · 실행 식별값은 접힘 안에만(행마다)", () => {
    const { container } = render(<MLExperimentList />);
    const outside = container.cloneNode(true) as HTMLElement;
    outside.querySelectorAll("details").forEach((d) => d.remove());
    const text = outside.textContent!;
    expect(text).toContain("주간 ETF 후보의 변동성 반영(POC7-09)");
    expect(text).toContain("POC7-07 주간 ETF 선별 가중치 재선택");
    for (const no of ["docs/", "state/", "20261130T", "20261202T", "RESULT PASS", "봉인"]) {
      expect(text).not.toContain(no);
    }
  });
});
