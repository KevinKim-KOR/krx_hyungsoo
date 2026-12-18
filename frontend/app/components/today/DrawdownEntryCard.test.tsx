// POC8-06 「하락장 신규 진입 점검」 카드 시험(PLAN V1 §9 AC2 · AC4 프런트 · PLAN 판정 §3).
// 고정 자료 = 서버 `current.build` 출력 그대로(합성 자료 · tests/test_poc8_06_current.py 가 같은지 대조 · lib/drawdownEntryTestFixtures.json).
// 고정 자료에 없는 경우(장중 기준일 메모 · 지금 주수 확보 · 다른 기준일)는 사본의 칸만 바꾼다.
import { describe, it, expect, beforeEach, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { __resetQueryCache, invalidateQueries, useSharedQuery } from "@/lib/api/queryCache";
import raw from "@/lib/drawdownEntryTestFixtures.json";
import { drawdownBasis, type DrawdownEntry, type DrawdownViewSection } from "@/lib/api/drawdownEntry";
import { basisDiffs, copyCheck, type MarketCommonEvidence } from "@/lib/api/marketCommonEvidence";
import { WEEKLY_NONE } from "@/lib/weeklyReviewTestFixtures";
import type { WeeklyReviewOk } from "@/lib/api/weeklyReview";
import DrawdownEntryCard, { DrawdownFromQuery } from "./DrawdownEntryCard";
import { refreshState, type CardRefresh } from "./drawdownEntryText";
import SummarySection, { SUMMARY_MEANING } from "./SummarySection";

const fetchWeeklyReview = vi.fn();
vi.mock("@/lib/api/weeklyReview", async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  fetchWeeklyReview: (...a: unknown[]) => fetchWeeklyReview(...a),
}));

import WeeklyReviewCard from "./WeeklyReviewCard";

const FX = raw as unknown as Record<"weak" | "previous" | "no_research" | "nonweak" | "out" | "no_horizon" | "ml_shown", DrawdownEntry>;
const copy = (e: DrawdownEntry) => structuredClone(e) as DrawdownEntry;
const IDLE: CardRefresh = { busy: false, failed: null };
const card = () => screen.getByTestId("dd-card");
const badge = () => screen.getByTestId("dd-badge").textContent;
// 판정 §3-1 — 화면에서 없앤 문구
const REMOVED = [
  "기록과의 관계",
  "지금 연구판으로 읽은 근거입니다",
  "위 이번 주 전향 기록의 당시 판단과 별개입니다",
  "이 카드는 요약이 아닌 새 연구 값입니다",
  "갱신 뒤에도 같은 상황입니다",
  "요약은 각 화면의 값을 그대로 옮긴 것",
];

beforeEach(() => {
  __resetQueryCache();
  vi.clearAllMocks();
});

describe("정상 · 연구 참고", () => {
  // 서버 구역 한 개를 화면 글자로(머리 + 글 → 줄 → 표 → 주의 · 칸 사이 공백 없음)
  const secText = (x: DrawdownViewSection) =>
    `${x.head}${x.text}${x.lines.join("")}` +
    (x.table ? x.table.cols.join("") + x.table.rows.map((r) => r.join("")).join("") : "") +
    (x.note ?? "");

  it("첫 화면 = 기준 줄 → 현재 시장 → 진입 판단(기간 표 · 주의) → 진입 방식(순서 두 줄 · 기간 표 · 주의) → ML · 근거는 상세 안(설계 AC5 V3 §2)", () => {
    const e = FX.weak;
    render(<DrawdownEntryCard entry={e} refresh={IDLE} />);
    expect(badge()).toBe("연구 참고");
    expect(screen.getByTestId("dd-basis").textContent).toBe("10/29 기준 · 코스피 상황 / KODEX 200 평가");
    const view = screen.getByTestId("dd-view");
    expect(view.closest("details")).toBeNull();
    expect(e.view!.map((x) => x.key)).toEqual(["market", "entry", "method", "ml"]);
    expect(Array.from(view.children).map((c) => c.getAttribute("data-testid"))).toEqual(e.view!.map((x) => `dd-v-${x.key}`));
    for (const x of e.view!) expect(screen.getByTestId(`dd-v-${x.key}`).textContent).toBe(secText(x));
    expect(Array.from(view.querySelectorAll(".dd-vhead > b")).map((b) => b.textContent)).toEqual(e.view!.map((x) => x.head));
    expect(screen.getByTestId("dd-v-market").textContent).toMatch(/^현재 시장: 약세장최근 5거래일 .+ \/ 최근 20거래일 .+ \/ 60거래일 고점 대비 /);
    // 표 두 개(진입 판단 4행 × 5거래일 ~ 20거래일 · 방식 4행 × 9칸) · 첫 화면 표는 이 둘뿐
    const first = Array.from(card().querySelectorAll("table")).filter((x) => !x.closest("details"));
    expect(first.map((t) => t.getAttribute("data-testid"))).toEqual(["dd-t-entry", "dd-t-method"]);
    const ent = e.view![1].table!;
    expect(ent.cols).toEqual(["과거 KODEX 200 일괄 진입 기준", "5거래일", "10거래일", "15거래일", "20거래일"]);
    expect(within(first[0]).getAllByRole("row").slice(1).map((r) => r.textContent)).toEqual(ent.rows.map((r) => r.join("")));
    expect(ent.rows.flat()).not.toContain("확인 필요");
    const met = e.view![2].table!;
    expect(met.cols).toEqual(["방식", "5일 수익률", "10일 수익률", "15일 수익률", "20일 수익률", "20일 수익 발생 비율", "20일 최대낙폭", "매수에 사용하지 않은 현금", "20일 후 총액"]);
    expect(met.rows.map((r) => r[0])).toEqual(["일괄", "5거래일 대기", "5분할", "10분할"]);
    expect(met.rows[1][1]).toBe("0.00%");
    // 숫자 칸 오른쪽 정렬 · 이름 칸 줄바꿈 없음
    expect(Array.from(first[1].querySelectorAll("tbody tr:first-child td")).map((td) => td.className)).toEqual(["dd-nw", ...Array(8).fill("dd-num")]);
    const body = card().querySelector(".dd-body")!.cloneNode(true) as HTMLElement;
    body.querySelector("details")!.remove();
    const top = body.textContent ?? "";
    for (const x of ["시장 상태", "비교 결론", "첫 매수", "동시", "ML 추정", "과거 관측:", e.ml_note!, ...e.events!.map((v) => v.rate)])
      expect(top).not.toContain(x);
    expect(screen.queryByTestId("dd-change")).toBeNull();
  });

  it("구역은 서버 글자 그대로(ML 표시 · 비하락 · 이전 기준일 · 보완 집계 없음)", () => {
    const v = render(<DrawdownEntryCard entry={FX.ml_shown} refresh={IDLE} />);
    for (const x of [FX.ml_shown, FX.nonweak, FX.previous, FX.no_horizon]) {
      v.rerender(<DrawdownEntryCard entry={x} refresh={IDLE} />);
      for (const s of x.view!) expect(screen.getByTestId(`dd-v-${s.key}`).textContent).toBe(secText(s));
    }
    // 보완 집계가 없으면 새 칸만 확인 필요 · 20거래일 칸 · 낙폭 · 현금 · 20일 후 총액은 그대로 · 상세 기간 표 없음
    const n = FX.no_horizon.view!;
    expect(n[1].table!.rows.map((r) => r.slice(1, 4))).toEqual(Array(4).fill(Array(3).fill("확인 필요")));
    expect(n[1].table!.rows.map((r) => r[4])).toEqual(FX.weak.view![1].table!.rows.map((r) => r[4]));
    expect(n[2].table!.rows.map((r) => [r[4], r[6], r[7], r[8]])).toEqual(FX.weak.view![2].table!.rows.map((r) => [r[4], r[6], r[7], r[8]]));
    expect(FX.no_horizon.horizon).toEqual({ id: null, reason: "보완 집계 미등록" });
    expect(screen.queryAllByTestId("dd-hdetail")).toHaveLength(0);
  });

  it("[판정 근거 펼치기] = 지금 값(20거래일 · 첫 매수 주수) · 사건 표 → 기간별 표 두 개 → 비교 결론 → 서버 상세 · 10분할과 5분할은 100만 원 비교의 뜻 다음", () => {
    const e = FX.weak;
    render(<DrawdownEntryCard entry={e} refresh={IDLE} />);
    const d = card().querySelector("details")!;
    expect(d.querySelector("summary")!.textContent).toBe("판정 근거 펼치기");
    const titles = Array.from(d.querySelectorAll(".dd-dtitle")).map((x) => x.textContent);
    expect(titles.slice(0, 4)).toEqual([
      "지금 값 · 과거 같은 조건",
      "기간별 과거 관측(일괄 진입 · 연결가격)",
      "기간별 100만 원 비교(원가격)",
      "비교 결론",
    ]);
    const rest = titles.slice(4);
    expect(rest[rest.indexOf("100만 원 비교의 뜻") + 1]).toBe("10분할과 5분할");
    expect(rest.filter((x) => x !== "10분할과 5분할")).toEqual(e.detail!.map((s) => s.title));
    const now = screen.getByTestId("dd-now");
    const t = now.textContent ?? "";
    expect(t).toContain("기준일10/29 · 코스피 / 평가 KODEX 200");
    expect(t).toContain(`시장 상태${e.situation_text}`);
    expect(t).toContain(`60일 고점 대비${e.market!.h60_text}`);
    expect(t).toContain(`최근 5거래일${e.market!.r5_text}`);
    expect(t).toContain(`최근 20거래일${e.market!.r20_text}`);
    expect(t).toContain(`과거 관측${e.sample!.days}일 / ${e.sample!.clusters}묶음(연결가격)`);
    expect(t).toContain("첫 매수 가능 주수실제 가격 확인 필요 · 매수 주수 산정 보류");
    expect(within(now).getAllByRole("row").slice(1).map((r) => r.textContent)).toEqual(
      e.events!.map((x) => `${x.label}${x.rate}${x.ml ? "미확인" : "—"}`),
    );
    expect(t).toContain(e.ml_note!); // 두 목표 사유가 같으면 한 줄
    const hd = screen.getAllByTestId("dd-hdetail");
    expect(hd.map((x) => x.textContent)).toEqual(
      e.horizon_detail!.map((h) => h.title + h.lines.join("") + h.table.cols.join("") + h.table.rows.map((r) => r.join("")).join("")),
    );
    // 칸 안 줄바꿈(수익 · 손실 · 0%)이 있는 열은 줄 유지 칸
    expect(Array.from(hd[1].querySelectorAll("tbody tr:first-child td")).map((td) => td.className)).toEqual(["dd-nw", ...Array(4).fill("dd-pre")]);
    expect(Array.from(hd[0].querySelectorAll("tbody tr:first-child td")).map((td) => td.className)).toEqual(["dd-nw", ...Array(6).fill("dd-num")]);
    expect(d.textContent).toContain(`비교 결론${e.ledger!.text}`);
    expect(d.textContent).toContain("낙폭 차이투입 금액 · 기간 차이 포함");
    expect(t).toContain(`${e.events![2].label}${e.events![2].rate}`); // 두 조건 동시 발생은 상세 사건 표
    expect(d.textContent).toContain(e.ledger!.split_gap!);
  });

  it("지금 주수가 확보되면 그 글 · 오늘 카드에는 '후보' · 없앤 문구가 없다(모든 고정 사례)", () => {
    const e = copy(FX.weak);
    e.shares = { status: "ok", text: "일괄 76주 · 5분할 15주 · 10분할 7주(10/29 원가격)", through: "2026-10-29" };
    const v = render(<DrawdownEntryCard entry={e} refresh={IDLE} />);
    expect(screen.getByTestId("dd-now").textContent).toContain("첫 매수 가능 주수일괄 76주 · 5분할 15주 · 10분할 7주(10/29 원가격)");
    for (const x of Object.values(FX)) {
      v.rerender(<DrawdownEntryCard entry={x} refresh={IDLE} />);
      const t = card().textContent ?? "";
      expect(t).not.toContain("후보");
      for (const r of REMOVED) expect(t).not.toContain(r);
    }
  });
});

describe("ML 참고 추정(AC2) — 표시 불허 확률은 숫자로 안 나온다", () => {
  it("표시 불허 = '미확인' + 사유 · 숫자 없음", () => {
    render(<DrawdownEntryCard entry={FX.weak} refresh={IDLE} />);
    for (const k of ["a", "b"]) expect(screen.getByTestId(`dd-ml-${k}`).textContent).toBe("미확인");
    expect(screen.getByTestId("dd-ml-both").textContent).toBe("—");
    expect(card().textContent).toContain("ML 추정 미확인 · 과거 비율 대비 개선 부족");
  });

  it("사유가 목표마다 다르면 목표마다 한 줄 · 한쪽만 보이면 그쪽만 숫자", () => {
    const e = copy(FX.ml_shown);
    e.events![1].ml = { shown: false, text: "미확인", why: "과거 입력 범위 밖" };
    render(<DrawdownEntryCard entry={e} refresh={IDLE} />);
    expect(screen.getByTestId("dd-ml-a").textContent).toBe(`${e.events![0].ml!.text}전향 미확인`);
    expect(screen.getByTestId("dd-ml-b").textContent).toBe("미확인");
    const t = card().textContent ?? "";
    expect(t).toContain(`${e.events![1].label} · ML 추정 미확인 · 과거 입력 범위 밖`);
    expect(t).toContain(`ML 추정${e.events![0].ml!.text} · 전향 미확인`);
    expect(t).toContain("같은 확률대 실제 발생30.0% (3/10일 · 3묶음)");
  });

  it("두 목표 모두 보이면 목표 이름을 붙여 같은 확률대 근거를 가까이", () => {
    const e = FX.ml_shown;
    render(<DrawdownEntryCard entry={e} refresh={IDLE} />);
    const t = card().textContent ?? "";
    for (const x of e.events!.slice(0, 2)) {
      expect(screen.getByTestId(`dd-ml-${x.key}`).textContent).toBe(`${x.ml!.text}전향 미확인`);
      expect(t).toContain(`ML 추정${x.label} · ${x.ml!.text} · 전향 미확인`);
      expect(t).toContain(`같은 확률대 실제 발생${x.label} · 30.0% (3/10일 · 3묶음)`);
    }
  });
});

describe("정상 이외 상태(판정 §3-3)", () => {
  it("기대일과 근거 날짜가 다름 = '확인 필요' · 기대 · 근거 · 사유 · 이전 기준일 값은 기준일과 함께", () => {
    render(<DrawdownEntryCard entry={FX.previous} refresh={IDLE} />);
    expect(badge()).toBe("확인 필요");
    const t = card().textContent ?? "";
    expect(t).toContain("기대10/30");
    expect(t).toContain("근거10/29");
    expect(t).toContain("사유코스피 확정 종가 미수신");
    expect(t).toContain("기준일10/29 · 코스피");
    expect(screen.getByTestId("dd-basis").textContent).toBe("10/29 기준 · 코스피 상황 / KODEX 200 평가");
  });

  it("갱신 중 = '확인 중' · 기존 자료 기준일 · 아래 값 흐리게", () => {
    render(<DrawdownEntryCard entry={FX.weak} refresh={{ busy: true, failed: null }} />);
    expect(badge()).toBe("확인 중");
    expect(card().textContent).toContain("기존 자료 기준일10/29");
    expect(card().querySelector(".dd-body")!.className).toContain("dd-dim");
  });

  it("갱신 실패 = '갱신 실패' · 남은 기준일 · 사유 / 다시 읽기 실패도 같은 모양", () => {
    const v = render(<DrawdownEntryCard entry={FX.weak} refresh={{ busy: false, failed: "시장 자료 갱신 실패" }} />);
    expect(badge()).toBe("갱신 실패");
    expect(card().textContent).toContain("남은 기준일10/29");
    expect(card().textContent).toContain("사유시장 자료 갱신 실패");
    v.rerender(<DrawdownEntryCard entry={FX.weak} stale refresh={IDLE} />);
    expect(badge()).toBe("갱신 실패");
    expect(card().textContent).toContain("사유다시 읽기 실패");
  });

  it("칸 없음 · 읽는 중 · 연구판 없음 · 범위 밖", () => {
    const v = render(<DrawdownEntryCard entry={null} refresh={IDLE} />);
    expect(badge()).toBe("확인 필요");
    expect(card().textContent).toContain("하락 점검 근거를 읽지 못함");
    expect(card().querySelector(".dd-body")).toBeNull();
    v.rerender(<DrawdownEntryCard entry={undefined} refresh={IDLE} />);
    expect(badge()).toBe("불러오는 중");
    v.rerender(<DrawdownEntryCard entry={FX.no_research} refresh={IDLE} />);
    expect(badge()).toBe("연구 근거 확인 필요");
    expect(card().textContent).toContain("사유연구판 미등록");
    const m = FX.no_research.market!;
    // 연구 값이 없으면 현재 시장만 · 표 · 상세 없음
    expect(screen.getByTestId("dd-view").textContent).toBe(
      `현재 시장: 약세장최근 5거래일 ${m.r5_text} / 최근 20거래일 ${m.r20_text} / 60거래일 고점 대비 ${m.h60_text}`,
    );
    expect(within(card()).queryAllByRole("table")).toHaveLength(0);
    expect(card().querySelector("details")).toBeNull();
    v.rerender(<DrawdownEntryCard entry={FX.out} refresh={IDLE} />);
    expect(badge()).toBe("연구 범위 밖");
    const o = FX.out.market!;
    expect(screen.getByTestId("dd-view").textContent).toBe(
      `현재 시장: 연구 범위 밖최근 5거래일 ${o.r5_text} / 최근 20거래일 ${o.r20_text} / 60거래일 고점 대비 ${o.h60_text}`,
    );
    expect(card().textContent).toContain(`60일 고점 대비${o.h60_text}`);
    expect(card().textContent).not.toContain("시장 상태");
    expect(within(card()).queryAllByRole("table")).toHaveLength(0);
    expect(card().textContent).toContain(`결과가 바뀌는 조건: ${FX.out.flip}`);
  });

  it("상황이 바뀐 때만 변화 줄(같은 상황의 새 응답이면 지움)", () => {
    const v = render(<DrawdownEntryCard entry={FX.weak} refresh={IDLE} />);
    expect(screen.queryByTestId("dd-change")).toBeNull();
    v.rerender(<DrawdownEntryCard entry={FX.nonweak} refresh={IDLE} />);
    expect(screen.getByTestId("dd-change").textContent).toBe("10/29 약세 → 10/29 비하락");
    const later = copy(FX.nonweak);
    later.fingerprint = "0000000000000000";
    v.rerender(<DrawdownEntryCard entry={later} refresh={IDLE} />);
    expect(screen.queryByTestId("dd-change")).toBeNull();
    v.rerender(<DrawdownEntryCard entry={FX.out} refresh={IDLE} />);
    expect(screen.getByTestId("dd-change").textContent).toBe("10/29 비하락 → 10/29 범위 밖");
  });

  it("[최신 자료 갱신] 상태 → 카드 진행 · 실패", () => {
    const r = (allPhase: string, allBusy: boolean, kind: string, mBusy = false) =>
      refreshState({
        all: { phase: allPhase, busy: allBusy },
        marketRefresh: {
          busy: mBusy,
          refreshUi: (kind === "failed" ? { kind, message: "x" } : { kind }) as never,
        },
      });
    expect(r("idle", false, "idle")).toEqual({ busy: false, failed: null });
    expect(r("running", true, "idle")).toEqual({ busy: true, failed: null });
    expect(r("idle", false, "running", true)).toEqual({ busy: true, failed: null });
    expect(r("failed", false, "idle")).toEqual({ busy: false, failed: "자료 갱신 상태 확인 실패" });
    expect(r("idle", false, "failed")).toEqual({ busy: false, failed: "시장 자료 갱신 실패" });
  });
});

describe("늦게 온 응답 · 복사 대조 · 자리", () => {
  // 갱신 끝 무효화(MARKET_INVALIDATION_KEYS) 뒤 다시 읽기 = 앞 요청이 아직 안 끝났어도 새 요청 · 앞 요청이 늦게 와도 덮지 않음
  it("먼저 보낸 요청이 늦게 와도 나중 기준일 화면을 덮지 않는다", async () => {
    const newer = copy(FX.weak);
    newer.j = "2026-10-30";
    newer.fingerprint = "1111111111111111";
    const waits: ((v: { drawdown_entry: DrawdownEntry }) => void)[] = [];
    const fetcher = () => new Promise<{ drawdown_entry: DrawdownEntry }>((res) => waits.push(res));
    function H() {
      const q = useSharedQuery("poc8-06:late", fetcher);
      return (
        <>
          <button onClick={() => (invalidateQueries("poc8-06:late"), q.reload())}>다시</button>
          <DrawdownFromQuery q={q} refresh={{ all: { busy: false, phase: "idle" }, marketRefresh: { busy: false, refreshUi: { kind: "idle" } } }} />
        </>
      );
    }
    render(<H />);
    expect(badge()).toBe("불러오는 중");
    fireEvent.click(screen.getByText("다시"));
    await waitFor(() => expect(waits).toHaveLength(2));
    await act(async () => waits[1]({ drawdown_entry: newer }));
    await waitFor(() => expect(card().textContent).toContain("기준일10/30"));
    await act(async () => waits[0]({ drawdown_entry: FX.weak }));
    expect(card().textContent).toContain("기준일10/30");
    expect(card().textContent).not.toContain("기준일10/29");
  });

  it("오늘 복사 = 화면 카드의 기준일 · 근거 지문이 복사 근거와 같을 때만(판정 Q6)", () => {
    const e = FX.weak;
    const screenB = { regimeLabel: null, regimePriceDate: null, kospiDate: null, flowDate: null, ...drawdownBasis({ drawdown_entry: e }) };
    const srv = { drawdown_j: e.j, drawdown_fingerprint: e.fingerprint };
    expect(basisDiffs(srv, screenB)).toEqual([]);
    expect(basisDiffs({ ...srv, drawdown_fingerprint: "ffffffffffffffff" }, screenB)).toEqual(["하락 점검 근거 지문"]);
    expect(basisDiffs({ ...srv, drawdown_j: "2026-10-30" }, screenB)).toEqual(["하락 점검 기준일"]);
    // 화면에 카드가 아직 없음(null) · 응답엔 있음 = 다름 / 화면이 그 항목을 주지 않음(undefined) = 대조 안 함
    expect(basisDiffs(srv, { ...screenB, ...drawdownBasis(null) })).toEqual(["하락 점검 기준일", "하락 점검 근거 지문"]);
    expect(basisDiffs(srv, { regimeLabel: null, regimePriceDate: null, kospiDate: null, flowDate: null })).toEqual([]);
    const r = { status: "ok", message: null, basis: { ...srv, drawdown_fingerprint: "x" }, daily_text: "글" } as unknown as MarketCommonEvidence;
    const got = copyCheck(r, screenB);
    expect(got.ok).toBe(false);
    expect(got.ok ? "" : got.message).toContain("다른 항목: 하락 점검 근거 지문");
  });

  it("오늘 = 시장 흐름 다음 · 보유 점검 앞 · 보조 문장 없음(판정 Q3)", () => {
    render(
      <SummarySection
        marketBlock={<div data-testid="m">시장 흐름</div>}
        drawdownBlock={<DrawdownEntryCard entry={FX.weak} refresh={IDLE} />}
        holdingsCard={<div data-testid="h">보유 점검</div>}
        detailBlock={null}
        dataRows={[]}
        dataFold={null}
        onAction={() => undefined}
      />,
    );
    const order = Array.from(document.querySelectorAll("[data-testid='m'],[data-testid='dd-card'],[data-testid='h']")).map(
      (x) => x.getAttribute("data-testid"),
    );
    expect(order).toEqual(["m", "dd-card", "h"]);
    expect(document.body.textContent).not.toContain("요약은 각 화면의 값을 그대로 옮긴 것");
    // 지운 문장의 뜻은 「지금 확인할 내용」 도움말 안에만(첫 화면에는 없음)
    expect(document.body.textContent).not.toContain(SUMMARY_MEANING);
    fireEvent.click(screen.getByRole("button", { name: "지금 확인할 내용 도움말" }));
    expect(screen.getByRole("dialog").textContent).toContain("각 화면의 값을 그대로 옮겨 보입니다(새 점수 · 등급 없음)");
  });

  it("주간 = ① 시장 한 줄 다음 · ② ETF 흐름 앞 · 같은 칸 · 장중 기준일 메모 · 갱신 실패", async () => {
    const r = structuredClone(WEEKLY_NONE) as WeeklyReviewOk;
    const e = copy(FX.weak);
    e.basis_note = "후보 기준일 10/30 장중 → 전 거래일";
    r.drawdown_entry = e;
    fetchWeeklyReview.mockResolvedValue(r);
    const v = render(<WeeklyReviewCard onNavigate={vi.fn()} gen={0} />);
    await screen.findByTestId("wr-flows");
    const order = Array.from(document.querySelectorAll("[data-testid='wr-market'],[data-testid='dd-card'],[data-testid='wr-flows']")).map(
      (x) => x.getAttribute("data-testid"),
    );
    expect(order).toEqual(["wr-market", "dd-card", "wr-flows"]);
    expect(badge()).toBe("연구 참고");
    expect(card().textContent).toContain("기준일10/29(후보 기준일 10/30 장중 → 전 거래일) · 코스피 / 평가 KODEX 200");
    expect(screen.getByTestId("dd-basis").textContent).toBe(
      "10/29 기준(후보 기준일 10/30 장중 → 전 거래일) · 코스피 상황 / KODEX 200 평가",
    );
    v.rerender(<WeeklyReviewCard onNavigate={vi.fn()} gen={0} refresh={{ busy: false, failed: "시장 자료 갱신 실패" }} />);
    expect(badge()).toBe("갱신 실패");
    expect(card().textContent).toContain("남은 기준일10/29");
  });
});
