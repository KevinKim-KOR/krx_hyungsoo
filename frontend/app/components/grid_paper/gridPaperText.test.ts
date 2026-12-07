// POC7-17 — 「사팔 모의 점검」 문장 · 숫자 표시. 응답은 백엔드 실제 출력 고정본(gridPaperFixtures.json).
import { describe, it, expect } from "vitest";
import type { GridReplay } from "@/lib/api/gridPaper";
import fx from "./gridPaperFixtures.json";
import { conclusion, holdCompare, md, mdHmKst, noteText, reason, roomLine, signedWon, stopLine, won } from "@/lib/gridPaperText";

const c1 = fx.c1 as unknown as GridReplay;
const c2 = fx.c2 as unknown as GridReplay;
const c3 = fx.c3 as unknown as GridReplay;

describe("숫자 · 날짜", () => {
  it("원 단위 반올림은 표시할 때만 · 부호는 + / −", () => {
    expect(won(9646855.2)).toBe("9,646,855");
    expect(signedWon(55303.04)).toBe("+55,303");
    expect(signedWon(-50451.28)).toBe("−50,451");
    expect(signedWon(0.4)).toBe("0");
    expect(won(null)).toBe("—");
  });
  it("날짜 · 받은 시각(KST)", () => {
    expect(md("2026-12-04")).toBe("12/4(금)");
    expect(md("2026-11-19")).toBe("11/19(목)");
    expect(mdHmKst("2026-12-05T05:41:58Z")).toBe("12/5 14:41");
    expect(mdHmKst("2026-12-05T14:41:58+09:00")).toBe("12/5 14:41");
  });
});

describe("결론 · 이유 · 계속 보유 비교", () => {
  it("설계 사례 1 — 모두 매도 · 확정 이익만", () => {
    expect(conclusion(c1)).toBe("전체 +124,153원 · 11/24(화) 종가 기준");
    expect(reason(c1)).toBe("팔아서 확정한 이익 +124,153원 · 남은 보유 없음");
    expect(stopLine(c1)).toBe("끝 날짜 11/24(화)까지 평가");
  });
  it("설계 사례 2 — 남은 보유 평가손실 · 순서 미확인 두 건", () => {
    expect(conclusion(c2)).toBe("전체 −50,451원 · 12/4(금) 종가 기준");
    expect(reason(c2)).toBe("팔아서 확정한 이익 0원 · 남은 2단계 평가손익 −50,451원");
    expect(c2.notes.map(noteText)).toEqual([
      "12/4(금) 1차 매도 86,900원 — 산 뒤 같은 날 매도 가격도 지남 · 다음 거래일부터 적용",
      "12/4(금) 2차 매도 85,160원 — 산 뒤 같은 날 매도 가격도 지남 · 다음 거래일부터 적용",
    ]);
  });
  it("10/29 기준 10단계 — 계속 보유와 비교(부호와 무관하게 많음 · 적음)", () => {
    expect(conclusion(c3)).toBe("전체 +301,453원 · 12/4(금) 종가 기준");
    expect(holdCompare(c3.summary!)).toBe(
      "같은 원금으로 10/30(금) 시가부터 계속 보유했다면 −1,036,879원 — 사팔 쪽이 1,338,332원 많습니다",
    );
    expect(roomLine(c3.summary!)).toEqual({ main: "빈 5단계", sub: "예정 자금 4,804,495원 · 현금 5,782,359원" });
  });
  it("확정 이익은 플러스 · 남은 손실이 더 커 전체 마이너스면 그 관계를 말한다", () => {
    const day = c3.days.find((d) => d.day === "2026-11-23")!;
    const r = { ...c3, summary: { ...c3.summary!, realized: day.realized, unrealized: day.unrealized, total: day.total, held: 10 } };
    expect(reason(r as GridReplay)).toBe("팔아서 확정한 이익 +326,164원보다 남은 10단계 평가손실 −1,109,616원이 큽니다");
  });
  it("시작 대기 · 보류", () => {
    expect(conclusion(fx.waiting as unknown as GridReplay)).toBe("시작 대기 — 12/8(화) 09:00 시가부터 적용");
    expect(conclusion(fx.hold as unknown as GridReplay)).toBe("보류 — 12/7(월) 분배락 확인 기간 밖");
  });
});
