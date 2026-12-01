// POC7-08(PLAN V1 §3-3 · 판정 M8 ~ M11 · 목업 V1 C) — 「이전 자료·실험」 '마감한 실험' 목록.
// 첫 행 = POC7-07 · 제목 · 주제 · 미채택 이유가 바로 보임 · [자세히]에 평가 기간 · 수치 · 결과 위치 · 실행 식별값.
// 경로 · 실행 식별값은 접힘 안에만(쉬운 화면 글).
import { describe, it, expect } from "vitest";
import { render, screen, within } from "@testing-library/react";
import MLExperimentList, { EXPERIMENTS } from "./MLExperimentList";

describe("MLExperimentList", () => {
  it("첫 행 POC7-07 — 제목 · 주제 · 운영 반영(미채택 · 이유 · 두 범위 수치)", () => {
    render(<MLExperimentList />);
    expect(screen.getByRole("heading", { level: 2, name: "마감한 실험" })).toBeInTheDocument();
    const items = screen.getAllByTestId("mx-item");
    expect(items).toHaveLength(EXPERIMENTS.length);
    const first = items[0];
    expect(first.textContent).toContain("POC7-07 주간 ETF 선별 가중치 재선택");
    expect(first.textContent).toContain("2026-12-01 마감");
    expect(first.textContent).toContain(
      "최근 성과로 순위 개선 비중을 매주 바꾸면 다음 주 후보 성과가 좋아지는지 비교",
    );
    const adopt = within(first).getByTestId("mx-adopt").textContent!;
    expect(adopt).toContain("미채택");
    expect(adopt).toContain("비용을 반영한 주당 평균 성과가 고정 50:50 보다 낮았음.");
    expect(adopt).toContain("많이 오른 범위 −0.089%p");
    expect(adopt).toContain("소폭 오른 범위 −0.028%p");
  });

  it("자세히 — 판정 · 평가 기간 · 비교 기준 · 수치(95% 구간) · 결과서 · 판정서 · 실행 기록", () => {
    render(<MLExperimentList />);
    const d = screen.getAllByTestId("mx-item")[0].querySelector("details")!;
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

  it("경로 · 실행 식별값은 접힘 안에만", () => {
    const { container } = render(<MLExperimentList />);
    const all = container.textContent!;
    const inside = Array.from(container.querySelectorAll("details"))
      .map((d) => d.textContent!)
      .join("");
    const outside = all.replace(inside, "");
    for (const no of ["docs/", "state/", "20261130T", "RESULT PASS"]) {
      expect(outside).not.toContain(no);
    }
  });
});
