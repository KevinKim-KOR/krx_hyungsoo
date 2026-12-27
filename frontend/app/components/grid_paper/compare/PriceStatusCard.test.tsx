// POC8-09(PLAN V1 §7 · AC2 · AC4) — 가격 근거 상태 칸 · 앞으로 모의 막힘 이유 · 멈춘 모의 · 기간 표 · 저장 칸 숨김.
// 고정본 = 실제 백엔드 /grid-compare/state 출력(임시 저장소 · 합성 가격 · gridPriceFixtures.json).
import { readFileSync } from "node:fs";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import fx from "./gridCompareFixtures.json";
import px from "./gridPriceFixtures.json";
import type { CmpPrice, CmpPriceRow, CmpPriceValue, CmpState } from "@/lib/api/gridCompare";
import { briefReason, canSave, dayHm, forwardWhy, knownWarn, needWhy, pastText, plainDays, rowCheck, rowOfficial, rowPrice, rowSource, SAVE_HINT, saveWay, valueCells } from "@/lib/gridPriceText";

const fetchState = vi.fn();
const fetchPlan = vi.fn();
vi.mock("@/lib/api/gridCompare", async (orig) => ({
  ...(await orig<typeof import("@/lib/api/gridCompare")>()),
  fetchCmpState: (...a: unknown[]) => fetchState(...a),
  fetchCmpPlan: (...a: unknown[]) => fetchPlan(...a),
}));
import GridCompareView from "./GridCompareView";

type Name = keyof typeof px;
const goto = vi.fn();
const onRows = vi.fn();
const text = (id: string) => screen.getByTestId(id).textContent ?? "";
const items = (id: string) => [...screen.getByTestId(id).children].map((x) => x.textContent);

async function open(name: Name, over: object = {}) {
  fetchState.mockResolvedValue({ ...fx.state1, ...px[name], ...over });
  render(<GridCompareView reloadKey={0} locked={null} onGotoEvidence={goto} onEvidenceRows={onRows} />);
  await waitFor(() => expect(screen.getByTestId("gc-price")).toBeTruthy());
}
const openForward = () => fireEvent.click(screen.getByTestId("gc-mode-forward"));

beforeEach(() => {
  cleanup();
  vi.resetAllMocks();
});

// 멈춘 이유 칸 — [큰 글자 이유, 값 칸들(이름 · 값 · 설명), 뜻, 할 일]
type Cause = [string, string[][], string[], string];
const shown = (): Cause | null =>
  screen.queryByTestId("gc-price-cause")
    ? [text("gc-price-cause-head"), screen.queryAllByTestId("gc-price-cell").map((c) => [...c.children].map((x) => x.textContent ?? "")), [...(screen.queryByTestId("gc-price-mean")?.children ?? [])].map((x) => x.textContent ?? ""), screen.queryByTestId("gc-price-todo")?.textContent ?? ""]
    : null;
const BASE = [["12/21(월) 실제 종가", "83,100원", "바로 앞 거래일의 마지막 가격"], ["12/22(화) 키움 기준가", "83,020원", "그날 종가 83,200원에서 전일 대비 +180원을 뺀 값"]];
const BASE_MEAN = ["보통은 두 값이 같음", "권리 정보가 함께 오지 않음", "받은 표시 · 수정구분 빈칸 · 수정비율 빈칸"];
const HOLD_MEAN = ["이 날짜를 쓰는 계산만 보류", "같아야 하는 값이 다름"];
const KRX_MEAN = ["이 날짜를 쓰는 계산만 보류", "기준은 거래소 정규장 가격", "거래소 값은 종가만 있어 네 가격을 바꿔 쓰지 못함"];
const GAP = "12/21(월) 실제 종가 83,100원 → 12/22(화) 분배락 적용 기준가 83,020원(80원 낮음)";
const ONLY_BASE = "이날 종가는 다음 구간의 기준 가격으로만 쓰고 평가하지 않음";
const HOLD_TODO = "없음 · 개발자가 원인을 대조해 정정 근거를 남김(직접 저장으로는 풀리지 않음)";
const LATE = ["가격이 틀린 것이 아니라 아직 받지 못함"];
const AGAIN = "[최신 자료 갱신] 다시(다음에 받을 수 있는 시각 · 12/23(수) 09:45쯤 · 예상)";
const UNREAD = ["10/28 이후 가격을 쓰지 않음", "저장한 비교와 모의 기록은 그대로"];

describe("상태 칸 — 결론 한 줄 · 한 줄에 한 사실", () => {
  it.each<[Name, string, string[], boolean, Cause?]>([
    ["ok", "12/22(화) 마감 가격 확인 · 키움 원가격(OCI)", ["지금 시작하면 12/23(수) 09:00 시가부터"], false],
    ["both", "12/22(화) 마감 가격 확인 · 직접 확인 + 키움 원가격(OCI)", ["지금 시작하면 12/23(수) 09:00 시가부터"], false],
    [
      "ex",
      "12/22(화) 마감 가격 확인 · 키움 원가격(OCI)",
      ["지금 시작하면 12/23(수) 09:00 시가부터", "분배락 확인 · 키움 근거", GAP, ONLY_BASE],
      false,
    ],
    [
      "guess",
      "12/22(화) 마감 가격 확인 · 키움 원가격(OCI)",
      ["지금 시작하면 12/23(수) 09:00 시가부터", "권리 변동 추정 · 키움 기준가와 수정비율 일치", GAP.replace("분배락 적용 기준가", "키움 기준가"), ONLY_BASE],
      false,
    ],
    ["waiting", "12/22(화) 마감 가격 기다리는 중", ["보통 12/23(수) 08:45쯤 받을 수 있음(예상) · 받은 뒤 이 화면에 표시", "대조할 12/22(화) 시세 행 · 아직 없음 → 먼저 [최신 자료 갱신]", "마지막 확인 · 12/21(월)"], false],
    [
      "waiting_due",
      "12/22(화) 마감 가격 기다리는 중",
      [
        "받을 수 있는 시각(예상)이 지남 · [최신 자료 갱신]으로 받기",
        "다음에 받을 수 있는 시각 · 12/23(수) 09:45쯤(예상)",
        "대조할 12/22(화) 시세 행 · 있음(조회 종가 83,200원 · 원가격 확인 전) → 급하면 [가격 근거 저장]으로 직접 확인",
        "마지막 확인 · 12/21(월)",
      ],
      false,
    ],
    ["review", "12/22(화) 가격 확인 필요 · 마지막 확인 12/21(월)", [], true, ["직전 종가와 키움 기준가가 80원 다름", BASE, BASE_MEAN, "증권사 앱의 일별 시세와 대조한 뒤 [가격 근거 저장]"]],
    ["review_norow", "12/22(화) 가격 확인 필요 · 마지막 확인 12/21(월)", [], true, ["직전 종가와 키움 기준가가 80원 다름", BASE, BASE_MEAN, "대조할 시세 행이 아직 없음 → 먼저 [최신 자료 갱신]"]],
    [
      "differs",
      "12/22(화) 가격 확인 필요 · 마지막 확인 12/21(월)",
      [],
      true,
      ["직전 종가와 키움 기준가가 80원 다름", BASE, BASE_MEAN, "이 기기의 시세가 이미 있는 가격 근거와 다르거나 네 가격이 비었거나 서로 맞지 않아 저장 칸에 넣지 않음 · [최신 자료 갱신] 뒤에도 같으면 개발자 확인 필요"],
    ],
    [
      "hold_official",
      "12/24(목) 가격 확인 필요 · 마지막 확인 12/23(수)",
      [],
      true,
      ["키움 종가와 거래소 공식 종가가 다름 · 105원 차이", [["키움 원가격(OCI)", "종가 83,400원", "12/26(토) 08:42 받음"], ["거래소 공식 종가", "종가 83,505원", "12/27(일) 08:42 받음"]], KRX_MEAN, HOLD_TODO],
    ],
    // 다른 가격이 둘(고가 · 종가)이면 차이를 한 숫자로 적지 않고 칸마다 둘 다
    [
      "hold_manual",
      "12/22(화) 가격 확인 필요 · 마지막 확인 12/21(월)",
      [],
      true,
      ["직접 확인과 키움 원가격이 다름", [["키움 원가격(OCI)", "고가 83,500원", "종가 83,200원", "12/23(수) 08:42 받음"], ["직접 확인", "고가 83,505원", "종가 83,205원"]], HOLD_MEAN, HOLD_TODO],
    ],
    [
      "failed_oci",
      "가격 근거를 받지 못했습니다 · 마지막 확인 12/21(월)",
      ["대조할 12/22(화) 시세 행 · 있음(조회 종가 83,200원 · 원가격 확인 전) → 급하면 [가격 근거 저장]으로 직접 확인"],
      true,
      ["키움 접속 확인 실패", [], LATE, AGAIN],
    ],
    [
      "failed_pull",
      "가격 근거를 받지 못했습니다 · 마지막 확인 12/21(월)",
      ["대조할 12/22(화) 시세 행 · 아직 없음 → 먼저 [최신 자료 갱신]"],
      true,
      ["OCI 보관본을 가져오지 못했습니다", [], LATE, AGAIN],
    ],
    // 가격은 모두 같고 분배락 여부만 반대 — 같은 숫자를 '다름'으로 보이지 않고 두 쪽이 말하는 것을(검증자 r1 F3 옆자리)
    [
      "hold_rights",
      "12/22(화) 가격 확인 필요 · 마지막 확인 12/21(월)",
      [],
      true,
      ["분배락 여부가 직접 확인과 다름", [["키움 원가격(OCI)", "분배락일 아님"], ["직접 확인", "분배락일"]], ["이 날짜를 쓰는 계산만 보류", "가격은 같고 분배락 여부만 서로 반대"], HOLD_TODO],
    ],
    // 같은 값을 말하는 출처는 한 칸에 — 같은 숫자 사이에 ≠ 를 두지 않는다
    [
      "hold_three",
      "12/22(화) 가격 확인 필요 · 마지막 확인 12/21(월)",
      [],
      true,
      ["키움 종가와 거래소 공식 종가가 다름 · 5원 차이", [["키움 원가격(OCI) · 직접 확인", "종가 83,200원", "12/23(수) 08:42 받음"], ["거래소 공식 종가", "종가 83,205원", "12/23(수) 08:42 받음"]], KRX_MEAN, HOLD_TODO],
    ],
    // 고가만 다툰 날 — 종가만 있는 거래소는 빈칸으로 끼지 않는다
    [
      "hold_high",
      "12/22(화) 가격 확인 필요 · 마지막 확인 12/21(월)",
      [],
      true,
      ["직접 확인과 키움 원가격이 다름 · 100원 차이", [["키움 원가격(OCI)", "고가 83,500원", "12/23(수) 08:42 받음"], ["직접 확인", "고가 83,600원"]], HOLD_MEAN, HOLD_TODO],
    ],
    [
      "hold_partial",
      "12/22(화) 가격 확인 필요 · 마지막 확인 12/21(월)",
      [],
      true,
      ["직접 확인과 키움 원가격이 다름 · 5원 차이", [["키움 원가격(OCI)", "종가 83,205원", "12/23(수) 08:42 받음"], ["직접 확인", "종가 83,200원"]], HOLD_MEAN, HOLD_TODO],
    ],
    // 키움이 두 번 다르게 준 기준가 — 공식 종가가 키움과 같아도 같은 두 값을 견주지 않는다
    [
      "hold_change",
      "12/21(월) 가격 확인 필요 · 마지막 확인 12/18(금)",
      ["키움 기준가 82,920원 ↔ 83,000원"],
      true,
      ["분배락 판정이 서로 다름", [], ["이 날짜를 쓰는 계산만 보류"], HOLD_TODO],
    ],
    ["broken_lost", "받아 둔 가격 근거를 읽지 못했습니다", [], true, ["OCI 수집본에 가격 근거 이력이 없음", [], UNREAD, "개발자 확인 필요"]],
    ["broken", "받아 둔 가격 근거를 읽지 못했습니다", [], true, ["가격 근거 이력 파일이 없거나 손상됨", [], UNREAD, "[최신 자료 갱신]으로 다시 받기"]],
    [
      "broken_next",
      "받아 둔 가격 근거를 읽지 못했습니다",
      [],
      true,
      ["가져온 묶음 기록을 읽지 못함", [], UNREAD, "다음 OCI 수집본을 받으면 풀림 · 12/23(수) 09:45쯤(예상) 뒤 [최신 자료 갱신]"],
    ],
    [
      "waiting_bundle",
      "12/22(화) 마감 가격 기다리는 중",
      ["가져왔지만 아직 없음 · 받은 마지막 OCI 수집본이 12/22 08:42 것", "다음에 받을 수 있는 시각 · 12/23(수) 09:45쯤(예상)", "대조할 12/22(화) 시세 행 · 아직 없음 → 먼저 [최신 자료 갱신]", "마지막 확인 · 12/21(월)"],
      false,
    ],
    [
      "failed_bundle",
      "가격 근거를 받지 못했습니다 · 마지막 확인 12/21(월)",
      ["대조할 12/22(화) 시세 행 · 아직 없음 → 먼저 [최신 자료 갱신]"],
      true,
      ["받은 마지막 OCI 수집본이 12/22 08:42 것", [], LATE, "[최신 자료 갱신] 다시(다음에 받을 수 있는 시각 · 12/24(목) 08:45쯤 · 예상)"],
    ],
  ])("%s", async (name, title, lines, warn, cause) => {
    await open(name);
    expect(text("gc-price-title")).toBe(title);
    expect(shown()).toEqual(cause ?? null);
    expect(screen.queryByTestId("gc-price-lines") ? items("gc-price-lines") : []).toEqual(lines);
    expect(screen.getByTestId("gc-price-title").parentElement?.className.includes("tc-warn")).toBe(warn);
    // 맨 위 — 방식 고르기보다 앞
    expect(screen.getByTestId("gc-price").compareDocumentPosition(screen.getByTestId("gc-modes")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("[가격 근거 저장]은 시세 행이 있고 저장으로 풀리는 상태에만 — 상태 칸 · 앞으로 모의 같은 기준", async () => {
    const want: Record<Name, boolean> = {
      ok: false, both: false, ex: false, guess: false, waiting: false, waiting_row: true, waiting_due: true, review: true, review_norow: false,
      differs: false, hold_official: false, hold_manual: false, failed_oci: true, failed_official: true, failed_pull: false, broken: false, past: false,
      waiting_bundle: false, failed_bundle: false, broken_next: false, past_fixed: false,
      past_official: false, hold_three: false, hold_high: false, hold_partial: false, hold_rights: false, past_rights: false, hold_change: false, broken_lost: false,
      past_kept: false, past_notice: false, past_ref: false, review_rights: true, failed_notice: true, review_change: true, review_prev: true, hold_notice: false,
      review_mark: true, hold_mark: false,
      review_blank: true, past_gone: false, past_told: false, waiting_told: true, past_locked: false, failed_unread: false, hold_two: false, ok_lost: false, review_kept: true, hold_kept: false,
    };
    for (const n of Object.keys(px) as Name[]) {
      cleanup();
      await open(n);
      openForward();
      expect([n, !!screen.queryByTestId("gc-price-save")]).toEqual([n, want[n]]);
      expect([n, !!screen.queryByTestId("gc-goto-evidence")]).toEqual([n, want[n]]);
    }
    cleanup();
    await open("review");
    fireEvent.click(screen.getByTestId("gc-price-save"));
    expect(goto).toHaveBeenCalledTimes(1);
  });

  it.each([
    ["clock", "이 기기의 날짜와 시각이 맞는지 확인 · 맞으면 개발자 확인 필요(OCI 시각)"],
    ["check", "개발자 확인 필요"],
  ] as const)("읽지 못한 근거를 푸는 길 — %s", async (fix, line) => {
    await open("broken", { price: { ...px.broken.price, fix } });
    expect(text("gc-price-todo")).toBe(line);
  });

  it.each([
    ["code", "분배락 확인 · 키움 근거", "분배락 적용 기준가"],
    ["notice", "분배락 확인 · 공시 근거", "분배락 적용 기준가"],
    ["manual", "분배락 확인 · 직접 확인", "분배락 적용 기준가"],
    ["guess", "권리 변동 추정 · 키움 기준가와 수정비율 일치", "키움 기준가"],
  ] as const)("분배락일을 무엇으로 정했는지 — %s", async (by, line, name) => {
    const rows = px.guess.price.rows.map((r) => ({ ...r, by: r.by && by }));
    await open("guess", { price: { ...px.guess.price, by, rows } });
    expect(items("gc-price-lines")[1]).toBe(line);
    expect(items("gc-price-lines")[2]).toContain(`12/22(화) ${name} 83,020원`);
    expect(shown()).toBeNull();
    const row = within(screen.getByTestId("gc-price-detail")).getAllByRole("row", { hidden: true })[1];
    expect(row.children[6].textContent).toBe(line);
  });

  it("직접 확인만 있는 분배락일(키움 두 숫자 없음) — 숫자 줄 없이", async () => {
    await open("ex", { price: { ...px.ex.price, source: "manual", by: "manual", note: "", gap: null } });
    expect(items("gc-price-lines")).toEqual(["지금 시작하면 12/23(수) 09:00 시가부터", "분배락 확인 · 직접 확인", ONLY_BASE]);
  });

  it("저장 가능 값이 와도 보류 · 정상이면 저장 안내 없음", () => {
    const p = (state: CmpPrice["state"]) => ({ ...(px.review.price as unknown as CmpPrice), state, save: "ready" as const });
    expect((["waiting", "review", "failed", "hold", "ok", null] as const).map((s) => canSave(p(s)))).toEqual([true, true, true, false, false, false]);
  });

  it("지난 날짜 확인 남음 — 개수와 날짜(세 날까지) · 최신 모의는 그대로 시작 가능", async () => {
    await open("past");
    expect(text("gc-price-title")).toContain("12/22(화) 마감 가격 확인");
    expect(text("gc-price-past")).toBe("확인이 남은 지난 날 1일 · 이 날짜를 지나는 비교와 모의만 멈춤10/29(목) · 직전 종가와 차이");
    openForward();
    expect(screen.queryByTestId("gc-fwd-blocked")).toBeNull();
    const many = [1, 2, 3, 4, 5].map((i) => ({ day: `2026-12-0${i}`, status: "hold", why: "x" }));
    expect(pastText({ ...(px.past.price as unknown as CmpPrice), past: many })?.items).toEqual(["12/3(목) · x", "12/4(금) · x", "12/5(토) · x", "그 밖 2일은 아래 표에"]);
  });

  it("앞 판 서버(가격 근거 칸 없음)여도 화면이 열리고 막힌 이유를 그대로 보임", async () => {
    fetchState.mockResolvedValue({ ...fx.state0, price: undefined });
    render(<GridCompareView reloadKey={0} locked={null} onGotoEvidence={goto} onEvidenceRows={onRows} />);
    await waitFor(() => expect(screen.getByTestId("gc-modes")).toBeTruthy());
    expect(screen.queryByTestId("gc-price")).toBeNull();
    openForward();
    expect(text("gc-fwd-blocked")).toContain("12/22(화) 마감 원종가를 확인할 수 없음");
  });

  it("기다리는 날의 시세가 공식 종가와 다르면 저장 칸에 넣지 않은 이유를 보임", async () => {
    await open("waiting_row", { price: { ...px.waiting_row.price, save: "differs" } });
    expect(items("gc-price-lines")).toContain("이 기기의 12/22(화) 시세가 이미 있는 가격 근거와 다르거나 네 가격이 비었거나 서로 맞지 않아 저장 칸에 넣지 않음");
    expect(screen.queryByTestId("gc-price-save")).toBeNull();
  });

  it("가격은 확인됐어도 다른 이유로 시작할 수 없으면 그 이유(시작 시각을 적지 않음)", async () => {
    await open("ok", { forward: { ...px.ok.forward, blocked: "2027-01-05 거래일 · 개장 시각 확인 필요" } });
    expect(items("gc-price-lines")).toEqual(["1/5(화) 거래일 · 개장 시각 확인 필요"]);
  });

  it("마감일을 정하지 못하면 그 이유", async () => {
    const forward = { ...px.ok.forward, base_day: null, base_ok: false, blocked: "2027-01-05 거래일 · 개장 시각 확인 필요" };
    await open("ok", { forward, price: { ...px.ok.price, state: null, day: null } });
    expect(text("gc-price-title")).toBe("마지막 마감일을 정하지 못함");
    expect(shown()).toEqual(["1/5(화) 거래일 · 개장 시각 확인 필요", [], [], ""]);
  });

  it("다른 까닭의 확인 필요 · 보류 — 큰 글자는 그 까닭 · 숫자 줄은 칸으로 한 번만 · 모양이 다른 줄은 그대로", async () => {
    const gap = px.review.price.gap;
    await open("review", { price: { ...px.review.price, why: "전일 대비가 뒤에 바뀜" } });
    expect(shown()?.slice(0, 3)).toEqual(["전일 대비가 뒤에 바뀜", BASE, ["자동으로 정하지 못함"]]);
    expect(screen.queryByTestId("gc-price-lines")).toBeNull();
    cleanup();
    await open("review", { price: { ...px.review.price, why: "권리 정보가 있는데 직전 종가와 이어짐", gap: null, note: "수정구분 '4' · 수정비율 '-0.10'" } });
    expect(shown()?.slice(0, 2)).toEqual(["권리 정보가 있는데 직전 종가와 이어짐", []]);
    expect(items("gc-price-lines")).toEqual(["수정구분 '4' · 수정비율 '-0.10'"]);
    cleanup();
    await open("review", { price: { ...px.review.price, state: "hold", why: "분배락 여부가 직접 확인과 다름", values: [] } });
    expect(shown()).toEqual(["분배락 여부가 직접 확인과 다름", BASE, ["이 날짜를 쓰는 계산만 보류"], HOLD_TODO]);
    cleanup();
    // 출처끼리 값이 다르면 칸은 출처별 값 · 기준가 줄은 세부에 남긴다
    await open("hold_official", { price: { ...px.hold_official.price, gap } });
    expect(shown()?.[1].map((c) => c[0])).toEqual(["키움 원가격(OCI)", "거래소 공식 종가"]);
    expect(items("gc-price-lines")).toEqual(["12/21(월) 실제 종가 83,100원 → 12/24(목) 키움 기준가 83,020원(80원 낮음)"]);
    cleanup();
    // 세부 줄이 없어도 확인이 남은 지난 날은 보인다 · 다른 두 값 사이에 '서로 다름' 표시 하나
    await open("review", { price: { ...px.review.price, past: px.past.price.past } });
    expect(text("gc-price-past")).toContain("확인이 남은 지난 날 1일");
    expect(within(screen.getByTestId("gc-price-cause")).getAllByLabelText("서로 다름")).toHaveLength(1);
  });

  it("기준가 설명 — 전일 대비가 내림이면 − 부호(10/29 실제 값 · 95,650 → 95,515)", async () => {
    const gap = { prev_day: "2026-10-28", prev_close: 95650, base: 95515, close: 94465 };
    await open("review", { price: { ...px.review.price, day: "2026-10-29", gap } });
    expect(shown()?.slice(0, 2)).toEqual([
      "직전 종가와 키움 기준가가 135원 다름",
      [["10/28(수) 실제 종가", "95,650원", "바로 앞 거래일의 마지막 가격"], ["10/29(목) 키움 기준가", "95,515원", "그날 종가 94,465원에서 전일 대비 −1,050원을 뺀 값"]],
    ]);
    cleanup();
    // 공시 근거로 자동 처리한 10/29 — 두 숫자의 이름은 '10/28 실제 종가' · '10/29 분배락 적용 기준가'(판정 §1)
    await open("ex", { price: { ...px.ex.price, day: "2026-10-29", by: "notice", gap } });
    expect(items("gc-price-lines").slice(1, 3)).toEqual(["분배락 확인 · 공시 근거", "10/28(수) 실제 종가 95,650원 → 10/29(목) 분배락 적용 기준가 95,515원(135원 낮음)"]);
    cleanup();
    await open("ex", { price: { ...px.ex.price, gap: { ...px.ex.price.gap, base: 83180 } } });
    expect(items("gc-price-lines")[2]).toContain("83,180원(80원 높음)");
  });
});

const cells = (day: string) => {
  const rows = within(screen.getByTestId("gc-price-detail")).getAllByRole("row", { hidden: true });
  return [...(rows.find((x) => x.children[0].textContent === day)?.children ?? [])].map((c) => c.textContent);
};

describe("상세 표", () => {
  it("날짜마다 네 가격 · 출처 · 직전 종가 확인 · 공식 종가 · 처음엔 접힘", async () => {
    await open("ok");
    const d = screen.getByTestId("gc-price-detail") as HTMLDetailsElement;
    expect(d.open).toBe(false);
    const rows = within(d).getAllByRole("row", { hidden: true }).map((r) => [...r.children].map((c) => c.textContent));
    expect(rows[0]).toEqual(["날짜", "시가", "고가", "저가", "종가", "출처", "직전 종가 확인", "거래소 공식 종가"]);
    expect(rows[1]).toEqual(["12/22(화)", "83,100", "83,500", "82,700", "83,200", "키움 원가격(OCI)", "이어짐", "83,200 · 같음"]);
    expect(rows[2][7]).toBe("아직 없음");
    const both = rows.find((r) => r[0] === "12/4(금)");
    expect(both?.[5]).toBe("직접 확인 + 키움 원가격(OCI)");
    expect(d.textContent).toContain(`근거 번호 ${px.ok.price.evidence.id.slice(0, 12)} · OCI 보관 12/23 08:42 · 이 기기가 받은 시각 12/23 08:47`);
  });

  it("지난 날의 충돌도 표에서 두 쪽을 모두 — 두 번 다르게 온 공식 종가 · 권리 판정 · 공시(검증자 r1 F3)", async () => {
    await open("past_official");
    // 마지막에 온 83,100 이 키움과 같아도 앞에 온 83,000 이 보인다
    expect(cells("12/21(월)").slice(4)).toEqual(["83,100", "키움 원가격(OCI) · 거래소 공식 종가 ↔ 거래소 공식 종가", "보류 · 거래소 공식 종가가 서로 다름", "83,000 ↔ 83,100 · 서로 다름"]);
    expect(cells("12/22(화)")[7]).toBe("83,200 · 같음");
    cleanup();
    await open("past_rights");
    expect(cells("12/21(월)").slice(4)).toEqual(["83,100", "키움 원가격(OCI)", "보류 · 분배락 판정이 서로 다름키움 기준가 82,920원 ↔ 83,000원", "83,100 · 같음"]);
    expect(cells("10/29(목)").slice(4)).toEqual(["94,465", "키움 원가격(OCI)", "보류 · 분배락 여부가 직접 확인과 다름직접 확인 분배락일 아님 ↔ 분배락 공시 분배락일", "아직 없음"]);
    cleanup();
    await open("hold_rights");
    expect(cells("12/22(화)").slice(5)).toEqual(["키움 원가격(OCI)", "보류 · 분배락 여부가 직접 확인과 다름키움 원가격(OCI) 분배락일 아님 ↔ 직접 확인 분배락일", "83,200 · 같음"]);
    cleanup();
    // 직접 확인으로 풀 수 있는 지난 날도 어느 숫자가 다른지
    await open("past");
    expect(cells("10/29(목)")[6]).toBe(`직전 종가와 차이${px.past.price.rows.find((r) => r.day === "2026-10-29")?.note}`);
    expect(px.past.price.rows.find((r) => r.day === "2026-10-29")?.note).toContain("95,650원");
  });

  it("키움 값이 아직 없는 날 — 먼저 온 공식 종가를 그대로 보임(견줄 값이 없으니 같음 · 다름을 적지 않음)", async () => {
    await open("failed_official");
    expect(cells("12/22(화)").slice(4)).toEqual(["—", "—", "가격 근거 아직 없음", "83,200"]);
  });

  it("한 칸을 읽지 못한 날 · 세 출처가 온 날 — 읽은 칸만 견주고 같은 값끼리 묶음", async () => {
    await open("hold_partial");
    expect(cells("12/22(화)").slice(1)).toEqual(["83,100", "83,500", "82,700", "83,205 ↔ 83,200", "키움 원가격(OCI) ↔ 직접 확인", "보류 · 직접 확인과 키움 원가격이 다름", "읽지 못함"]);
    cleanup();
    await open("hold_three");
    expect(cells("12/22(화)").slice(4)).toEqual(["83,200", "키움 원가격(OCI) · 직접 확인 ↔ 거래소 공식 종가", "보류 · 키움 종가와 거래소 공식 종가가 다름", "83,205 · 다름"]);
    cleanup();
    await open("hold_high");
    expect(cells("12/22(화)").slice(2, 6)).toEqual(["83,500 ↔ 83,600", "82,700", "83,200", "키움 원가격(OCI) ↔ 직접 확인"]);
  });

  it("이력을 읽지 못한 날 — 공식 종가를 '아직 없음'이라고 적지 않음", async () => {
    await open("broken_lost");
    expect(cells("12/22(화)").slice(1)).toEqual(["—", "—", "—", "—", "—", "보류 · 키움 원가격 이력을 읽지 못함 — 개발자 확인 필요", "—"]);
    cleanup();
    // 이력은 읽었고 그날 자료만 아직 안 온 날은 그대로 '아직 없음'
    await open("waiting");
    expect(cells("12/22(화)").slice(5)).toEqual(["—", "가격 근거 아직 없음", "아직 없음"]);
  });

  it("보관한 원가격과의 대조 — 10/28 공식 종가 · 기준가 · 12/4 분배락 여부 · 10/29 공시(검증자 r2 F4 · F5)", async () => {
    const row = (name: Name, day: string) => {
      const r = (px[name].price as unknown as CmpPrice).rows.find((x) => x.day === day) as CmpPriceRow;
      const c = rowCheck(r);
      return [c.text, c.note, rowSource(r), rowPrice(r, 3), rowOfficial(r)];
    };
    expect(row("past_kept", "2026-10-28")).toEqual(["보류 · 보관 종가와 거래소 공식 종가가 다름", "", "앞서 보관한 원가격 ↔ 거래소 공식 종가", "95,650", "95,655 · 다름"]);
    expect(row("past_kept", "2026-12-04")).toEqual(["보류 · 분배락 여부가 앞서 보관한 원가격과 다름", "키움 원가격(OCI) 분배락일 ↔ 앞서 보관한 원가격 분배락일 아님", "키움 원가격(OCI)", "82,330", "82,330 · 같음"]);
    expect(row("past_notice", "2026-10-29")).toEqual(["보류 · 키움 기준가가 분배락 공시의 기준가격과 다름", "공시 기준가격 95,515원 · 키움 기준가 95,510원 ↔ 95,515원", "키움 원가격(OCI)", "94,465", "읽지 못함"]);
    expect(row("past_ref", "2026-10-28")).toEqual(["보류 · 키움 기준가가 앞서 보관한 직전 종가와 다름", "앞서 보관한 직전 종가 88,905원 · 키움 기준가 88,910원", "키움 원가격(OCI)", "95,650", "읽지 못함"]);
  });

  it("같은 출처가 같은 값을 두 번 말하면 이름은 한 번 · 다른 값이 셋이면 차이를 적지 않음", async () => {
    const at = "2026-12-23T08:42:00+09:00";
    const oci = { source: "oci", at, ohlc: [83100, 83500, 82700, 83200] };
    const manual = { source: "manual", at: null, ohlc: [83100, 83600, 82700, 83200] };
    const twice = [oci, { source: "oci", at, ohlc: [null, 83500, null, null] }, manual] as unknown as CmpPriceValue[];
    expect(valueCells(twice).map((c) => c.label)).toEqual(["키움 원가격(OCI)", "직접 확인"]);
    const three = [oci, { source: "official", at, close: 83205 }, { source: "official", at, close: 83210 }];
    await open("hold_official", { price: { ...px.hold_official.price, why: "거래소 공식 종가가 서로 다름", values: three } });
    expect(shown()?.[0]).toBe("거래소 공식 종가가 서로 다름");
    expect(shown()?.[1]).toHaveLength(3);
  });

  it("칸 하나도 읽지 못한 가격 — 빈칸은 — 로", () => {
    const row = { ...px.ok.price.rows[0], ohlc: [null, 83500, 82700, 83200], values: [] } as unknown as CmpPriceRow;
    expect([0, 1].map((i) => rowPrice(row, i))).toEqual(["—", "83,500"]);
  });

  it("보류한 날은 서로 다른 값을 함께 · 받지 못한 자세한 이유는 상세 안", async () => {
    await open("hold_manual");
    const row = within(screen.getByTestId("gc-price-detail")).getAllByRole("row", { hidden: true })[1];
    expect([...row.children].map((c) => c.textContent)).toEqual(["12/22(화)", "83,100", "83,500 ↔ 83,505", "82,700", "83,200 ↔ 83,205", "키움 원가격(OCI) ↔ 직접 확인", "보류 · 직접 확인과 키움 원가격이 다름", "읽지 못함"]);
    cleanup();
    await open("hold_official");
    const off = within(screen.getByTestId("gc-price-detail")).getAllByRole("row", { hidden: true })[1];
    expect(off.children[7].textContent).toBe("83,505 · 다름");
    // 직접 확인과 키움이 다르고 공식 종가는 그 한쪽과 같음 — '같음'도 '다름'도 아님
    cleanup();
    await open("hold_manual", { price: { ...px.hold_manual.price, rows: [{ ...px.hold_manual.price.rows[0], official: [83200], official_same: false }] } });
    expect(cells("12/22(화)").slice(4)).toEqual(["83,200 ↔ 83,205", "키움 원가격(OCI) ↔ 직접 확인", "보류 · 직접 확인과 키움 원가격이 다름", "83,200 · 다른 값 있음"]);
    cleanup();
    // 앞서 보관한 고정 원천과 다른 지난 날 — 다른 값과 두 출처를 함께(판정 Q5)
    await open("past_fixed");
    expect(text("gc-price-past")).toContain("12/3(목) · 출처끼리 값이 다름");
    const old = within(screen.getByTestId("gc-price-detail")).getAllByRole("row", { hidden: true }).find((r) => r.children[0].textContent === "12/3(목)");
    expect([...(old?.children ?? [])].map((c) => c.textContent).slice(2, 7)).toEqual(["87,495 ↔ 87,490", "84,135", "86,900", "키움 원가격(OCI) ↔ 앞서 보관한 원가격", "보류 · 출처끼리 값이 다름"]);
    cleanup();
    await open("failed_oci");
    expect(text("gc-price-cause") + text("gc-price-lines")).not.toContain("8050");
    expect(text("gc-price-detail")).toContain("받기 기록 · 키움 접속 확인 실패 · 토큰 발급 실패(HTTP 200 · 코드 8050");
  });
});

describe("앞으로 모의 · 멈춘 모의 · 기간 표", () => {
  it.each<[Name, string[]]>([
    ["waiting", ["12/22(화) 마감 가격을 아직 받지 않음", "12/23(수) 08:45쯤 받을 수 있음(예상)", "받은 자료를 확인해야 시작 가능", "대조할 12/22(화) 시세 행 · 아직 없음 → 먼저 [최신 자료 갱신]"]],
    ["waiting_bundle", ["12/22(화) 마감 가격을 아직 받지 않음", "가져왔지만 아직 없음 · 받은 마지막 OCI 수집본이 12/22 08:42 것", "다음에 받을 수 있는 시각 · 12/23(수) 09:45쯤(예상)", "받은 자료를 확인해야 시작 가능", "대조할 12/22(화) 시세 행 · 아직 없음 → 먼저 [최신 자료 갱신]"]],
    // 예상 시각이 지났으면 다음 시각까지 기다리라고 하지 않고 지금 받으라고 한다
    ["waiting_due", ["12/22(화) 마감 가격을 아직 받지 않음", "받을 수 있는 시각(예상)이 지남 · [최신 자료 갱신]으로 받기", "다음에 받을 수 있는 시각 · 12/23(수) 09:45쯤(예상)", "받은 자료를 확인해야 시작 가능", "대조할 12/22(화) 시세 행 · 있음(조회 종가 83,200원 · 원가격 확인 전) → 급하면 [가격 근거 저장]으로 직접 확인"]],
    ["review", ["12/22(화) · 직전 종가와 키움 기준가가 80원 다름", "아래에서 대조해 저장하면 이 날짜를 쓸 수 있음"]],
    ["review_norow", ["12/22(화) · 직전 종가와 키움 기준가가 80원 다름", "할 일 · 대조할 시세 행이 아직 없음 → 먼저 [최신 자료 갱신]"]],
    ["differs", ["12/22(화) · 직전 종가와 키움 기준가가 80원 다름", "이 기기의 시세가 이미 있는 가격 근거와 다르거나 네 가격이 비었거나 서로 맞지 않아 저장 칸에 넣지 않음 · [최신 자료 갱신] 뒤에도 같으면 개발자 확인 필요"]],
    ["hold_official", ["12/24(목) · 키움 종가와 거래소 공식 종가가 다름 · 105원 차이", "원인을 확인할 때까지 보류 · 직접 저장으로는 풀리지 않음"]],
    ["hold_manual", ["12/22(화) · 직접 확인과 키움 원가격이 다름", "원인을 확인할 때까지 보류 · 직접 저장으로는 풀리지 않음"]],
    ["failed_oci", ["12/22(화) 마감 가격을 받지 못함 · 키움 접속 확인 실패", "[최신 자료 갱신]을 다시 누르거나 [가격 근거 저장]으로 직접 확인"]],
    ["failed_pull", ["12/22(화) 마감 가격을 받지 못함 · OCI 보관본을 가져오지 못했습니다", "[최신 자료 갱신]을 다시 눌러 받기"]],
    ["broken", ["받아 둔 가격 근거를 읽지 못함 · 가격 근거 이력 파일이 없거나 손상됨", "할 일 · [최신 자료 갱신]으로 다시 받기"]],
    ["broken_next", ["받아 둔 가격 근거를 읽지 못함 · 가져온 묶음 기록을 읽지 못함", "할 일 · 다음 OCI 수집본을 받으면 풀림 · 12/23(수) 09:45쯤(예상) 뒤 [최신 자료 갱신]"]],
  ])("%s — 시작 막음과 이유", async (name, lines) => {
    await open(name);
    openForward();
    const box = screen.getByTestId("gc-fwd-blocked");
    expect(within(box).getAllByRole("listitem").map((x) => x.textContent)).toEqual(lines);
    expect((screen.getByTestId("gc-start") as HTMLButtonElement).disabled).toBe(true);
  });

  it("정상 — 기준 종가 옆에 출처와 받은 시각", async () => {
    await open("ok");
    openForward();
    expect(text("gc-fwd-basis")).toContain("기준 · 12/22(화) 종가 83,200원(원가격 확인 · 키움 원가격(OCI) · 받은 시각 12/23 08:42)");
  });

  it.each<[Name, string, string[]]>([
    ["waiting", "2026-12-22 가격 근거 필요", ["평가한 마지막 날 · 12/24(목)", "12/22(화)은 가격을 받으면 이어서 평가", "[최신 자료 갱신]으로 가격을 받으면 같은 시작점에서 이어서 평가"]],
    ["failed_pull", "2026-12-22 가격 근거 필요", ["평가 멈춤 · 마지막 평가일 12/24", "12/22(화) 가격 근거를 받지 못함", "[최신 자료 갱신]으로 가격을 받으면 같은 시작점에서 이어서 평가"]],
    ["review", "2026-12-22 직전 종가와 차이", ["평가 멈춤 · 마지막 평가일 12/24", "12/22(화) 직전 종가와 차이", "가격 근거 저장 뒤 같은 시작점에서 다시 계산"]],
    // 기준일이 뒤에 확인 필요로 바뀐 모의 — '평가하지 않음'이 아니라 저장하면 이어짐
    ["review", "기준일 2026-12-22 전일 대비가 뒤에 바뀜 — 근거를 저장하면 평가", ["평가 멈춤 · 마지막 평가일 12/24", "기준일 12/22(화) 전일 대비가 뒤에 바뀜 — 근거를 저장하면 평가", "가격 근거 저장 뒤 같은 시작점에서 다시 계산"]],
    // 마지막 마감일이 아닌 날 — 저장 칸에 그날 행이 있을 때만 저장 안내(없는데 누르게 하지 않음)
    ["review", "2026-12-15 직전 종가와 차이", ["평가 멈춤 · 마지막 평가일 12/24", "12/15(화) 직전 종가와 차이", "대조할 시세 행이 아직 없음 · 먼저 [최신 자료 갱신]"]],
    ["waiting", "2026-12-14 가격 근거 필요", ["평가 멈춤 · 마지막 평가일 12/24", "12/14(월) 가격 근거 필요", "[최신 자료 갱신]으로 가격을 받으면 같은 시작점에서 이어서 평가"]],
  ])("진행 중 모의가 멈춘 이유 — %s · %s", async (name, stop, lines) => {
    fetchPlan.mockResolvedValue({ ...fx.plan_running, stop, stop_kind: "need" });
    const late = { ...px[name].price.rows[1], day: "2026-12-15", status: "need", source: "oci", why: "직전 종가와 차이" };
    await open(name, { plans: fx.state2.plans, price: { ...px[name].price, rows: [...px[name].price.rows, late] } } as unknown as Partial<CmpState>);
    fireEvent.click(screen.getByTestId("gc-list-plans"));
    fireEvent.click(within(screen.getByTestId("gc-plans")).getByRole("button", { name: "열기" }));
    await waitFor(() => expect(screen.getByTestId("gc-plan-stop")).toBeTruthy());
    expect(within(screen.getByTestId("gc-plan-stop")).getAllByRole("listitem").map((l) => l.textContent)).toEqual(lines);
  });

  it.each<[string, object, string]>([
    ["저장 칸에 그날 행이 있음", { evidence_rows: { batch: "b", rows: [{ ...px.review.evidence_rows.rows[0], day: "2026-12-15" }], error: null } }, "가격 근거 저장 뒤 같은 시작점에서 다시 계산"],
    ["이 기기의 그날 시세가 다름", { price: { ...px.past.price, differs: ["2026-12-15"] } }, "이 기기의 시세가 이미 있는 가격 근거와 다르거나 네 가격이 비었거나 서로 맞지 않아 저장 칸에 넣지 않음 · [최신 자료 갱신] 뒤에도 같으면 개발자 확인 필요"],
    ["앞 판 서버", { price: undefined }, "가격 근거 저장 뒤 같은 시작점에서 다시 계산"],
  ])("지난 날에서 멈춘 모의의 할 일 — %s", async (_, over, line) => {
    fetchPlan.mockResolvedValue({ ...fx.plan_running, stop: "2026-12-15 직전 종가와 차이", stop_kind: "need" });
    fetchState.mockResolvedValue({ ...fx.state1, ...px.past, plans: fx.state2.plans, ...over });
    render(<GridCompareView reloadKey={0} locked={null} onGotoEvidence={goto} onEvidenceRows={onRows} />);
    fireEvent.click(await screen.findByTestId("gc-list-plans"));
    fireEvent.click(within(screen.getByTestId("gc-plans")).getByRole("button", { name: "열기" }));
    await waitFor(() => expect(screen.getByTestId("gc-plan-stop")).toBeTruthy());
    expect(within(screen.getByTestId("gc-plan-stop")).getAllByRole("listitem")[2].textContent).toBe(line);
  });

  it("기간 표 — 확인 필요 · 보류한 날을 한 범위로 묶지 않고 덩어리마다 · 보류에는 저장 버튼 없음", async () => {
    const run = (from: string, to: string, days: number, status: string, why: string) => ({ from, to, days, status, why });
    await open("past", {
      blocked: [run("2026-07-30", "2026-07-30", 1, "ex", "분배락일"), run("2026-10-01", "2026-10-01", 1, "hold", "앞 구간 보류"), run("2026-10-29", "2026-10-29", 1, "need", "직전 종가와 차이"), run("2026-12-10", "2026-12-11", 2, "hold", "값이 다름"), run("2026-12-15", "2026-12-16", 2, "need", "직전 종가와 차이")],
      evidence_rows: { batch: "b", rows: [{ ...px.review.evidence_rows.rows[0], day: "2026-10-29" }], error: null },
    });
    fireEvent.click(screen.getByTestId("gc-mode-compare"));
    const rows = within(screen.getByTestId("gc-periods")).getAllByRole("row", { hidden: true }).map((r) => r.textContent);
    expect(rows).toContain("10/291근거 필요 · 직전 종가와 차이가격 근거 저장");
    expect(rows).toContain("12/10 ~ 12/112보류 · 값이 다름");
    // 저장 칸에 넣을 행이 없는 기간에는 버튼 대신 할 일
    expect(rows).toContain("12/15 ~ 12/162근거 필요 · 직전 종가와 차이대조할 시세 행이 아직 없음 · 먼저 [최신 자료 갱신]");
    expect(rows.join()).not.toContain("앞 구간 보류"); // 10/29 앞은 고정 원천 — 이 줄에 넣지 않음
    expect(screen.getAllByTestId("gc-periods-evidence")).toHaveLength(1);
  });

  it("공통 저장 칸으로 올리는 행에 확인할 이유를 붙임", async () => {
    await open("review");
    await waitFor(() => expect(onRows).toHaveBeenCalled());
    expect(onRows.mock.lastCall?.[0].map((r: { day: string; why: string }) => [r.day, r.why])).toEqual([["2026-12-22", "직전 종가와 차이"]]);
  });
});

describe("저장하기 전에 알린다 — 반대로 저장하면 보류로 굳는 날", () => {
  const EX_ONLY = "분배락일로 표시해 저장해야 풀림 · 분배락 없음으로 저장하면 보류";

  it("키움 자료가 분배락일로 보이는 날 — 두 숫자와 함께 · '저장하면 쓸 수 있음'이라고만 적지 않음", async () => {
    await open("review_rights");
    expect(shown()).toEqual(["전일 대비 칸이 없음", BASE, ["자동으로 정하지 못함"], "증권사 앱의 일별 시세와 대조한 뒤 [가격 근거 저장]"]);
    expect(items("gc-price-lines")).toEqual(["키움 자료는 분배락일로 보임", EX_ONLY]);
    openForward();
    expect(within(screen.getByTestId("gc-fwd-blocked")).getAllByRole("listitem").map((x) => x.textContent)).toEqual(["12/22(화) · 전일 대비 칸이 없음", "키움 자료는 분배락일로 보임", EX_ONLY]);
    expect(onRows.mock.lastCall?.[0].map((r: { why: string }) => r.why)).toEqual([`전일 대비 칸이 없음\n키움 자료는 분배락일로 보임\n${EX_ONLY}`]);
  });

  it("수정비율이 빈칸이어도 수정구분 4 가 있는 날 — 저장 전에 알리고, 분배락 없음으로 저장하면 두 쪽과 키움 표시를 보임(검증자 r3 F6)", async () => {
    await open("review_mark");
    expect(shown()?.slice(0, 2)).toEqual(["직전 거래일 키움 값이 확정되지 않아 이어지는지 확인하지 못함", []]);
    expect(items("gc-price-lines")).toEqual(["키움 자료는 분배락일로 보임", EX_ONLY]);
    expect(onRows.mock.lastCall?.[0].map((r: { why: string }) => r.why)).toEqual([`직전 거래일 키움 값이 확정되지 않아 이어지는지 확인하지 못함\n키움 자료는 분배락일로 보임\n${EX_ONLY}`]);
    cleanup();
    await open("hold_mark");
    expect(shown()).toEqual([
      "분배락 여부가 이미 받은 근거와 다름",
      [["키움 원가격(OCI)", "분배락일"], ["직접 확인", "분배락일 아님"]],
      ["이 날짜를 쓰는 계산만 보류", "가격은 같고 분배락 여부만 서로 반대"],
      HOLD_TODO,
    ]);
    expect(items("gc-price-lines")).toEqual(["키움 분배락 표시 · 수정구분 4 · 수정비율 빈칸"]);
    openForward();
    expect(within(screen.getByTestId("gc-fwd-blocked")).getAllByRole("listitem").map((x) => x.textContent)).toEqual(["12/22(화) · 분배락 여부가 이미 받은 근거와 다름", "원인을 확인할 때까지 보류 · 직접 저장으로는 풀리지 않음"]);
  });

  it("직전 거래일이 확인 필요로 끝난 날의 분배락 표시 — 이어져 보여도 저장 전에 알리고, 분배락 없음으로 저장하면 보류(검증자 r4 F7)", async () => {
    const WHY = "분배락 표시가 있는데 직전 거래일 키움 값이 확정되지 않음";
    await open("review_kept");
    expect(shown()).toEqual([WHY, [], ["자동으로 정하지 못함"], "증권사 앱의 일별 시세와 대조한 뒤 [가격 근거 저장]"]);
    expect(items("gc-price-lines").slice(0, 3)).toEqual(["수정구분 4 · 수정비율 빈칸", "키움 자료는 분배락일로 보임", EX_ONLY]);
    expect(items("gc-price-lines")[3]).toContain("12/21(월) · 전일 대비 칸이 없음");
    expect(onRows.mock.lastCall?.[0].map((r: { why: string }) => r.why)).toEqual([`${WHY}\n키움 자료는 분배락일로 보임\n${EX_ONLY}`]);
    cleanup();
    await open("hold_kept");
    expect(shown()).toEqual([
      "분배락 여부가 이미 받은 근거와 다름",
      [["키움 원가격(OCI)", "분배락일"], ["직접 확인", "분배락일 아님"]],
      ["이 날짜를 쓰는 계산만 보류", "가격은 같고 분배락 여부만 서로 반대"],
      HOLD_TODO,
    ]);
    expect(items("gc-price-lines")[0]).toBe("키움 분배락 표시 · 수정구분 4 · 수정비율 빈칸");
  });

  it("가격을 받지 못한 날의 분배락 공시 — 상태 칸 · 앞으로 모의 · 저장 칸 세 곳", async () => {
    await open("failed_notice");
    expect(items("gc-price-lines").slice(-2)).toEqual(["분배락 공시가 있는 날", EX_ONLY]);
    const p = px.failed_notice.price as unknown as CmpPrice;
    expect(forwardWhy(p, px.failed_notice.forward as CmpState["forward"]).slice(-2)).toEqual(["분배락 공시가 있는 날", EX_ONLY]);
    expect(needWhy(p.rows[0])).toBe(`분배락 공시가 있는 날\n${EX_ONLY}`);
    // 기다리는 날도 같다 · 저장할 행이 없으면 저장 이야기를 하지 않는다
    expect(forwardWhy({ ...p, state: "waiting" }, px.failed_notice.forward as CmpState["forward"])).toContain(EX_ONLY);
    expect(forwardWhy({ ...p, save: "none" }, px.failed_notice.forward as CmpState["forward"]).join()).not.toContain("분배락");
    expect(forwardWhy({ ...p, state: "review", rights: { ex: false, source: "oci" } }, px.failed_notice.forward as CmpState["forward"]).slice(1)).toEqual(["키움 자료는 분배락이 없는 날로 보임", "분배락 없음으로 저장해야 풀림 · 분배락일로 표시해 저장하면 보류"]);
  });

  it("분배락 뒤에 받은 앞 날짜 값 — 저장을 권하지 않고 그 까닭", async () => {
    const f = px.failed_notice.forward as CmpState["forward"];
    const late = { ...px.failed_notice.price, save: "late", late: ["2026-12-22"] } as unknown as CmpPrice;
    expect(forwardWhy({ ...late, state: "review" }, f)[1]).toBe("이 기기의 시세가 분배락 뒤에 받은 앞 날짜 값(조정값일 수 있음)이라 저장 칸에 넣지 않음 · 키움 원가격(OCI)을 받아야 풀림");
    expect(canSave(late)).toBe(false);
    expect(saveWay({ price: late, evidence_rows: { batch: null, rows: [], error: null } }, (d) => d === "2026-12-22")).toBe("late");
    expect(saveWay({ price: late, evidence_rows: { batch: null, rows: [], error: null } }, (d) => d === "2026-12-21")).toBe("refresh");
    await open("failed_notice", { price: late, evidence_rows: { batch: null, rows: [], error: null } });
    expect(items("gc-price-lines")).toEqual(["이 기기의 12/22(화) 시세가 분배락 뒤에 받은 값(조정값일 수 있음)이라 저장 칸에 넣지 않음"]);
    expect(screen.queryByTestId("gc-price-save")).toBeNull();
  });

  it("80원 차이에 분배락 표시가 있고 수정비율만 빈칸 — 받은 표시 · 맞지 않는 까닭 · 저장 방향", async () => {
    await open("review_blank");
    expect(shown()?.slice(0, 3)).toEqual(["직전 종가와 키움 기준가가 80원 다름", BASE, ["보통은 두 값이 같음", "수정비율이 비어 있음", "받은 표시 · 수정구분 4 · 수정비율 빈칸"]]);
    expect(items("gc-price-lines")).toEqual(["키움 자료는 분배락일로 보임", EX_ONLY]);
    cleanup();
    // 까닭 칸이 없는 앞 판 서버
    await open("review", { price: { ...px.review.price, unsure: undefined } });
    expect(shown()?.[2]).toEqual(["보통은 두 값이 같음", "자동으로 정하지 못함"]);
  });

  it("분배락 여부를 말하는 근거가 누구인지 — 앞서 보관한 자료 · 앞서 저장한 기록 · 공시", async () => {
    const told = (name: Name, day: string) => needWhy((px[name].price as unknown as CmpPrice).rows.find((r) => r.day === day) as CmpPriceRow);
    const NO_EX = "분배락 없음으로 저장해야 풀림 · 분배락일로 표시해 저장하면 보류";
    expect(told("past_told", "2026-10-29")).toBe(`앞서 보관한 키움 자료는 분배락일로 보임\n${EX_ONLY}`);
    expect(told("past_told", "2026-11-10")).toBe(`앞서 보관한 키움 자료는 분배락이 없는 날로 보임\n${NO_EX}`);
    expect(told("waiting_told", "2026-12-22")).toBe(`앞서 저장한 기록은 분배락 없음\n${NO_EX}`);
    const r = px.waiting_told.price.rows[0] as unknown as CmpPriceRow;
    expect(needWhy({ ...r, rights: { ex: true, source: "manual" } })).toBe(`앞서 저장한 기록은 분배락일\n${EX_ONLY}`);
    expect(needWhy({ ...r, rights: null })).toBe("");
    await open("waiting_told");
    expect(items("gc-price-lines")).toEqual(expect.arrayContaining(["앞서 저장한 기록은 분배락 없음", NO_EX]));
    // 저장 칸에는 지난 날의 방향까지 함께 올라간다
    cleanup();
    await open("past_told");
    expect(onRows.mock.lastCall?.[0].map((x: { day: string; why: string }) => [x.day, x.why.split("\n").length])).toEqual([["2026-10-29", 2], ["2026-11-10", 2]]);
  });

  it("어느 쪽으로 저장해도 안 풀리는 날 · 시세를 읽지 못한 날 — '아직 없음'이라고 하지 않고 그 까닭", async () => {
    const st = px.past_locked as unknown as CmpState;
    expect(saveWay(st, (d) => d === "2026-10-29")).toBe("locked");
    expect(SAVE_HINT.locked).toBe("분배락 여부를 어느 쪽으로 저장해도 이미 받은 근거와 반대라 저장 칸에 넣지 않음 · 개발자 확인 필요");
    const shut = { ...px.review.price, save: "locked", locked: ["2026-12-22"] } as unknown as CmpPrice;
    const none = { batch: null, rows: [], error: null };
    await open("review", { price: shut, evidence_rows: none });
    expect(shown()?.[3]).toBe(SAVE_HINT.locked);
    expect(screen.queryByTestId("gc-price-lines")).toBeNull();
    expect(forwardWhy(shut, px.review.forward as CmpState["forward"]).slice(1)).toEqual([SAVE_HINT.locked]);
    cleanup();
    await open("failed_notice", { price: { ...px.failed_notice.price, save: "locked" }, evidence_rows: none });
    expect(items("gc-price-lines")).toEqual(["12/22(화)은 분배락 여부를 어느 쪽으로 저장해도 이미 받은 근거와 반대라 저장 칸에 넣지 않음 · 개발자 확인 필요"]);
    cleanup();
    const lost = px.failed_unread as unknown as CmpState;
    expect(saveWay(lost, () => true)).toBe("unread");
    expect(saveWay({ ...lost, price: { ...(lost.price as CmpPrice), rows_error: false } }, () => true)).toBe("refresh");
    expect(SAVE_HINT.unread).toBe("이 기기의 시세를 읽지 못함 · [최신 자료 갱신] 뒤에도 같으면 개발자 확인 필요");
    await open("failed_unread");
    expect(items("gc-price-lines")).toEqual(["이 기기의 12/22(화) 시세를 읽지 못함 → 먼저 [최신 자료 갱신]"]);
    expect(screen.queryByTestId("gc-price-save")).toBeNull();
    cleanup();
    await open("review", { price: { ...px.review.price, save: "unread" }, evidence_rows: none });
    expect(shown()?.[3]).toBe(SAVE_HINT.unread);
  });

  it("직접 확인 기록끼리 반대인 날 — 세 근거를 모두 · 같은 말은 한 칸에(같은 값 사이에 '다름' 표시가 서지 않게)", async () => {
    await open("hold_two");
    expect(shown()).toEqual([
      "직접 확인 기록끼리 분배락 여부가 다름",
      [["키움 원가격(OCI) · 직접 확인", "분배락일"], ["직접 확인", "분배락일 아님"]],
      ["이 날짜를 쓰는 계산만 보류", "가격은 같고 분배락 여부만 서로 반대"],
      HOLD_TODO,
    ]);
    expect(cells("12/22(화)")[6]).toBe("보류 · 직접 확인 기록끼리 분배락 여부가 다름키움 원가격(OCI) · 직접 확인 분배락일 ↔ 직접 확인 분배락일 아님");
  });

  it("사라진 분배락 표시는 앞뒤를 나란히 · 읽지 못한 공식 종가는 '아직 없음'이 아님", async () => {
    await open("past_gone");
    expect(text("gc-price-past")).toContain("12/22(화) · 앞서 온 분배락 표시가 빠짐");
    expect(cells("12/22(화)")[6]).toContain("수정구분 빈칸 · 수정비율 빈칸 ↔ 수정구분 4 · 수정비율 -0.10");
    cleanup();
    await open("ok_lost");
    expect([cells("12/22(화)")[7], cells("12/21(월)")[7]]).toEqual(["읽지 못함", "83,100 · 같음"]);
  });

  it("뒤에 바뀐 값 — 앞뒤를 나란히", async () => {
    await open("review_change");
    expect(shown()?.slice(0, 2)).toEqual(["앞서 있던 권리 정보와 다름", BASE]);
    expect(items("gc-price-lines")).toEqual(["바뀐 값 · 수정구분 4 · 수정비율 -0.10 ↔ 수정구분 4 · 수정비율 -0.50", "키움 자료는 분배락일로 보임", EX_ONLY]);
  });

  it("직전일이 직접 확인뿐인 날 — 다른 두 숫자를 보임", async () => {
    await open("review_prev");
    expect(shown()?.slice(0, 3)).toEqual([
      "직전 종가와 차이 · 직전 거래일이 키움 원가격으로 확정되지 않음",
      [["12/21(월) 실제 종가", "83,020원", "바로 앞 거래일의 마지막 가격"], ["12/22(화) 키움 기준가", "83,100원", "그날 종가 83,200원에서 전일 대비 +100원을 뺀 값"]],
      ["자동으로 정하지 못함"],
    ]);
    expect(screen.queryByTestId("gc-price-lines")).toBeNull();
  });

  it("공시와 다른 기준가 — 함께 다른 가격의 차이(500원)를 그 이유 옆에 붙이지 않음", async () => {
    await open("hold_notice");
    expect(shown()).toEqual(["키움 기준가가 분배락 공시의 기준가격과 다름", [], ["이 날짜를 쓰는 계산만 보류", "네 가격 가운데 서로 다른 값도 있음 · 아래 날짜별 표에서 확인"], HOLD_TODO]);
    expect(items("gc-price-lines")).toEqual(["공시 기준가격 83,025원 · 키움 기준가 83,020원"]);
    // 분배락 여부가 이유이고 가격도 다르면 두 쪽이 말하는 분배락 여부를 보인다
    const vs = [{ source: "oci", at: null, ohlc: [1, 2, 1, 2], ex: true }, { source: "manual", at: null, ohlc: [1, 3, 1, 2], ex: false }] as unknown as CmpPriceValue[];
    cleanup();
    await open("hold_notice", { price: { ...px.hold_notice.price, why: "분배락 여부가 직접 확인과 다름", note: "", values: vs } });
    expect(shown()?.slice(0, 2)).toEqual(["분배락 여부가 직접 확인과 다름", [["키움 원가격(OCI)", "분배락일"], ["직접 확인", "분배락일 아님"]]]);
  });
});

describe("글자 함수 · 숨김", () => {
  it("이전 방식의 저장 칸 — 받은 키움 원가격 · 공식 종가와 다른 행만 저장 전에 알림(막지 않음)", () => {
    const r = { day: "2026-12-22", open: 83100, high: 83500, low: 82700, close: 83200 };
    const k = (ohlc: [number, number, number, number][], ...closes: number[]) => ({ "2026-12-22": { ohlc, closes } });
    expect(knownWarn(r, undefined)).toBe("");
    expect(knownWarn(r, {})).toBe("");
    expect(knownWarn(r, k([[83100, 83500, 82700, 83200]], 83200))).toBe("");
    expect(knownWarn({ ...r, low: 82695 }, k([[83100, 83500, 82700, 83200]]))).toBe("키움 원가격(OCI)과 다름 · 저장하면 개인 모의에서 이 날짜가 보류됨");
    expect(knownWarn(r, k([], 83205))).toBe("거래소 공식 종가와 다름 · 저장하면 개인 모의에서 이 날짜가 보류됨");
    expect(knownWarn(r, { "2026-12-22": { ohlc: [[null, 83500, 82700, 83200]], closes: [] } })).toBe(""); // 읽지 못한 칸은 견주지 않음
    // 공식 종가가 두 번 다르게 왔으면 마지막 값과 같아도 알린다
    expect(knownWarn(r, k([], 83205, 83200))).toBe("거래소 공식 종가와 다름 · 저장하면 개인 모의에서 이 날짜가 보류됨");
  });

  it("날짜 · 이유", () => {
    expect(dayHm("2026-12-22T23:45:00Z")).toBe("12/23(수) 08:45");
    expect(dayHm(null)).toBe("");
    expect(plainDays("키움 응답에 2026-12-22 가격이 아직 없음")).toBe("키움 응답에 12/22(화) 가격이 아직 없음");
    expect(briefReason("키움 응답에 2026-12-22 가격이 아직 없음")).toBe("키움 응답에 12/22(화) 가격이 아직 없음");
    expect(briefReason("키움 응답을 쓰지 않음(응답 종목이 다름)")).toBe("키움 응답을 쓰지 않음");
    expect(briefReason("")).toBe("원인 확인 필요");
  });

  it("숨긴 근거 칸은 실제로 그려지지 않음(display: grid 가 숨김을 덮지 않음 — 실제 CSS 파일로)", () => {
    const css = readFileSync("app/globals.css", "utf8")
      .split("\n")
      .filter((l) => l.startsWith(".gp-ev-zone"))
      .join("\n");
    expect(css).toContain("display: grid");
    const st = document.createElement("style");
    st.textContent = css;
    document.head.append(st);
    const el = document.createElement("div");
    el.className = "gp-ev-zone";
    document.body.append(el);
    expect(getComputedStyle(el).display).toBe("grid");
    el.hidden = true;
    expect(getComputedStyle(el).display).toBe("none");
    el.remove();
    st.remove();
  });
});
