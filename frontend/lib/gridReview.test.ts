// POC8-10 — 「사팔 검토 후보 고르기」 조건 읽기 · 묶음 견주기 · 보관 · 저장할 글(판정 2026-12-29 §1 ~ §3).
// 표 글과 질문은 서버가 만든다 — 그 글의 시험은 tests/test_poc8_10_pack.py.
import { describe, expect, it } from "vitest";
import type { GridReviewOk } from "@/lib/api/gridReview";
import { choiceText, evidenceKey, gapLines, packKey, packOf, readSetting } from "./gridReview";
import { EMPTY_ENTRY, answerCount, dropPack, hasEntry, keepEntry, keepPack, loadEntry, loadPack, saveRequest } from "./gridReviewSave";
import { KODEX, SOL, fixedPack, gridReview, withText } from "./gridReviewTestFixtures";

describe("내 간격과의 크기 비교('자세히'에만)", () => {
  it.each([
    ["3.00", "가장 크게 내린 폭 4.18% · 내 간격 3%보다 큼"],
    ["5.00", "가장 크게 내린 폭 4.18% · 내 간격 5%보다 작음"],
    // 화면 반올림(4.18)으로 견주지 않는다 — 실제 하락 4.18437…%
    ["4.18", "가장 크게 내린 폭 4.18% · 내 간격 4.18%보다 큼"],
  ])("내 간격 %s", (g, t) => expect(gapLines(KODEX, g).join(" · ")).toBe(t));
  it("간격과 같음 · 내린 주 없음 · 모름", () => {
    expect(gapLines({ ...KODEX, flow: { ...KODEX.flow, drop: -3 }, text: { ...KODEX.text, drop: "3.00%" } }, "3.00")).toEqual(["가장 크게 내린 폭 3.00%", "내 간격 3%와 같음"]);
    expect(gapLines(SOL, "3.00")).toEqual(["주 마감 기준 내린 주 없음"]); // 그 줄의 글 그대로
    expect(gapLines({ ...SOL, flow: { ...SOL.flow, state: "unknown" } }, "3.00")).toEqual(["확인 불가"]);
  });
});

describe("내 조건 읽기(서버 표기와 같음)", () => {
  const S = { gap_pct: "3", levels: "5", first_weight: "1", entry: "dip" as const };
  it("맞는 값은 서버 표기로", () => {
    expect(readSetting("1,000,000", S)).toEqual({ budget: 1000000, setting: { gap_pct: "3.00", levels: 5, first_weight: "1.00", entry: "dip" } });
  });
  it.each([
    ["", S, "budget"],
    ["0", S, "budget"],
    ["10000000001", S, "budget"],
    ["1000000", { ...S, gap_pct: "100" }, "gap_pct"],
    ["1000000", { ...S, gap_pct: "0" }, "gap_pct"],
    ["1000000", { ...S, gap_pct: "3.001" }, "gap_pct"],
    ["1000000", { ...S, gap_pct: "-3" }, "gap_pct"],
    ["1000000", { ...S, levels: "0" }, "levels"],
    ["1000000", { ...S, levels: "11" }, "levels"],
    ["1000000", { ...S, levels: "2.5" }, "levels"],
    ["1000000", { ...S, first_weight: "" }, "first_weight"],
    ["1000000", { ...S, entry: "" as const }, "entry"],
    ["1000000", { ...S, first_weight: "99999999999999" }, "first_weight"], // 서버 표기로 바꾸면 16자를 넘음
  ])("막음 %#", (b, s, k) => {
    const r = readSetting(b, s);
    expect("errors" in r ? Object.keys(r.errors) : []).toEqual([k]);
  });
});

describe("묶음 · 저장", () => {
  const p = fixedPack();
  it("저장할 글 → 다시 꺼내기 · 후보 칸 순서 = 고른 순서 · 비운 칸은 비운 대로", () => {
    const d = saveRequest(p, { ...EMPTY_ENTRY, gpt: "답" });
    expect([d.user_memo, d.next_checks, d.user_verdict]).toEqual(["", [], "unrecorded"]);
    expect(saveRequest(p, { ...EMPTY_ENTRY, reason: "  ", next: "  " })).toMatchObject({ user_memo: "", next_checks: [] });
    expect(d.source_screen).toBe("weekly_grid_review");
    expect(d.asof).toBe("2026-12-24");
    expect(d.candidate_snapshot.map((c) => c.ticker)).toEqual(["418670", "487240"]);
    expect(d.question_text).toBe(p.question);
    expect(packOf(JSON.parse(JSON.stringify(d.data_quality_snapshot)))).toEqual({ ...p, final: { choice: null, ai_use: null } });
  });
  it("모양이 다르면 null(지금 자료로 채우지 않음)", () => {
    const bad = (over: Record<string, unknown>) => packOf({ grid_review: { ...p, ...over } });
    for (const x of [undefined, null, {}, { grid_review: null }]) expect(packOf(x as never)).toBeNull();
    expect(bad({ version: "x" })).toBeNull();
    expect(bad({ picks: [] })).toBeNull();
    expect(bad({ official: undefined })).toBeNull();
    expect(bad({ kodex: null })).toBeNull();
    expect(bad({ kodex: { error: "x" } })).toBeNull();
    expect(bad({ base: { ...p.base, flow: null } })).toBeNull();
    expect(bad({ base: { ...p.base, text: undefined } })).toBeNull(); // 서버가 글을 붙이지 못한 앞선 판
    expect(bad({ version: "poc8_10_review_v1", daily_days: undefined })).not.toBeNull();
    expect(bad({ version: "poc8_10_review_v2" })).not.toBeNull();
  });
  it("선택 이름", () => {
    expect(["487240", "hold", null, "999999"].map((c) => choiceText(p, c))).toEqual(["KODEX AI전력핵심설비", "모두 보류", "선택 안 함", "999999(확인 필요)"]);
  });
  it("근거가 바뀌었는지 — 받은 시각과 비교 기간 밖 구간은 바뀐 것이 아니다", () => {
    const d = gridReview();
    const key = (x: Partial<GridReviewOk>) => evidenceKey({ ...d, ...x }, ["418670", "487240"], "high");
    expect(key({})).toBe(packKey(p));
    expect(key({ read_id: "r9", kodex: { ...d.kodex, text: { ...d.kodex.text, span: "더 늘어난 구간" } } })).toBe(packKey(p));
    // 고르지 않은 종목이 바뀐 것은 상관없다
    expect(key({ rows: withText("0207G0", { ret: "+1.00%" }).rows })).toBe(packKey(p));
    for (const x of [
      { kodex: { ...d.kodex, ok: 22 } },
      { rows: withText("418670", { ret: "+1.00%" }).rows },
      { days: d.days.slice(1) },
      { dates: d.dates.slice(1) },
      { official: { ...d.official, unread_runs: 1 } },
      { ranges: { ...d.ranges, high: ["0207G0", "487240", "476000", "315930"] } }, // 개수는 같고 고른 종목만 범위에서 빠짐
      { range_text: { ...d.range_text, high: { ...d.range_text.high, full: "1개월 수익률 상위 범위(4개)" } } },
    ]) expect(key(x)).not.toBe(packKey(p));
  });
  it("정한 묶음 보관 — 다시 꺼내기 · 다른 묶음은 지우지 않음 · 깨진 값은 없는 것으로", () => {
    expect(loadPack()).toBeNull();
    keepPack(p);
    expect(loadPack()).toEqual(p);
    dropPack("2026-01-01T00:00:00.000Z");
    expect(loadPack()).toEqual(p);
    dropPack(p.fixed_at);
    expect(loadPack()).toBeNull();
    for (const version of ["x", "poc8_10_review_v2"]) {
      keepPack({ ...p, version }); // 앞선 판의 묶음은 저장할 수 없으니 이어 가지 않는다
      expect(loadPack()).toBeNull();
    }
    window.sessionStorage.setItem(Object.keys(window.sessionStorage)[0], "{");
    expect(loadPack()).toBeNull();
    dropPack();
    expect(window.sessionStorage).toHaveLength(0);
  });
  it("붙인 답 보관 — 그 질문에만 붙는다 · 다른 질문이면 빈 칸 · 깨진 값은 비움", () => {
    const e = { ...EMPTY_ENTRY, claude: "답\n둘째 줄", choice: "487240", ai_use: "used" as const, next: "다음" };
    expect(loadEntry(p)).toEqual(EMPTY_ENTRY);
    keepEntry(p, e);
    expect(loadEntry(p)).toEqual(e);
    expect(loadEntry({ ...p, fixed_at: "2026-12-30T00:00:00.000Z" })).toEqual(EMPTY_ENTRY);
    keepEntry(p, { ...e, choice: "0207G0", ai_use: "x", gpt: 3 } as never); // 이 묶음에 없는 후보
    expect(loadEntry(p)).toEqual({ ...e, choice: null, ai_use: null });
    keepPack(p);
    dropPack(p.fixed_at);
    expect(window.sessionStorage).toHaveLength(0);
  });
  it("넣은 것이 있는지 · 답의 수", () => {
    expect([hasEntry(EMPTY_ENTRY), hasEntry({ ...EMPTY_ENTRY, gpt: "  " })]).toEqual([false, false]);
    for (const x of [{ gpt: "a" }, { choice: "hold" }, { ai_use: "used" as const }, { reason: "a" }, { next: "a" }]) expect(hasEntry({ ...EMPTY_ENTRY, ...x })).toBe(true);
    expect(answerCount({ ...EMPTY_ENTRY, gpt: "a", gemini: " ", claude: "b" })).toBe(2);
  });
});
