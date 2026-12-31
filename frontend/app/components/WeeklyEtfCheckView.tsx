"use client";

// POC6-32 V2(PLAN 판정 V2 Q1 (a) · PLAN §2 S1 · S3 · §9 I-5) — 「오늘 확인 › 주간 ETF 점검」 화면.
// - 메뉴로 열 때마다 새로 그려진다(MainPanel) → 담은 주간 카드가 그려질 때 전에 받아 둔 응답을 비우고 새로 읽는다
//   (GET /weekly/etf-check · 한 응답 = 한 검토 건).
// - 이 화면에서 상세(「보유와 후보 비교」 · 「ETF 구성종목」)를 열었다가 [← 보낸 화면으로]로 돌아오면 이 화면은 숨겨 둔
//   그대로다 — 고른 ETF · 같은 검토 건(응답)이 그대로 보이고 다시 읽지 않는다(MainPanel 보낸 화면 기록).
// - 머리 [다시 읽기] = 받아 둔 응답을 비우고 지금 고른 ETF 로 다시 읽는다(주간 카드의 다시 읽기 차례 `gen` 을 올림).
// - 이 화면의 글자에는 '후보'를 쓸 수 있다(판정 V2 Q1 · 메뉴 이름 · 힌트는 제외).
// - 본문 = today/WeeklyReviewCard(① 시장 → ② ETF 흐름 → ③ 선택한 후보 검토 → ④ AI 의견 요약 → ⑤ 최근 검토 기록 · 제목은 이 화면 h1 하나).
// POC7-06(PLAN 판정 2026-11-30 Q1 (a) · Q6 (가) · Q7 (a)):
// - 머리 [최신 자료 갱신] = 「오늘의 투자 점검」과 같은 묶음 작업 · 같은 hook(useTodayRefresh · 서버 상태 공유).
//   이 화면은 ② 시장 자료 단계 결과 한 줄만 보이고(⓪ · ① · ③ 세부는 「오늘의 투자 점검」), 시장 자료 갱신이 끝나면
//   본문과 전향 기록 상태를 다시 읽는다.
// - 머리 · 갱신 줄 바로 아래 '이번 주 전향 기록' 카드(today/ForwardRecordCard) · 갱신 동안은 확정 버튼을 막는다.
// POC7-08(PLAN 판정 2026-12-01 M2 · §2-3): 전향 기록 바로 아래 '이번 주 선별식 비교' 카드(today/SelectionCompareCard).
//   전향 기록 카드의 조회 · 확정이 끝날 때마다(성공 · 실패) 다시 읽는다 — [다시 읽기] · 시장 자료 갱신 완료 · 갱신 끝 ·
//   확정 끝(같은 자료에서 확정이 새로 생김) 모두 전향 기록을 먼저 읽고, 그 조회와 겹치지 않게 비교를 읽는다.
// POC8-10(PLAN 판정 2026-12-29 §1): 비교 바로 아래 '사팔 검토 후보 고르기' 카드(today/GridReviewCard). 닫힌 채 시작하고,
//   연 뒤에도 전향 기록 → 비교가 끝난 다음에 읽는다(위 두 칸은 이 칸의 응답을 기다리지 않음).
import { useCallback, useEffect, useRef, useState } from "react";
import { refreshFailureLines } from "@/lib/todayFreshness";
import type { MenuKey } from "./LeftSidebar";
import ForwardRecordCard, { type LoadEvent } from "./today/ForwardRecordCard";
import GridReviewCard from "./today/GridReviewCard";
import SelectionCompareCard from "./today/SelectionCompareCard";
import { mdHm } from "./today/OciScheduleCard";
import { useTodayRefresh } from "./today/useTodayRefresh";
import WeeklyReviewCard from "./today/WeeklyReviewCard";
import { refreshState } from "./today/drawdownEntryText";

interface Props {
  onNavigate: (key: MenuKey) => void;
}

const noop = () => undefined;

export default function WeeklyEtfCheckView({ onNavigate }: Props) {
  const [gen, setGen] = useState(0);
  const [cardGen, setCardGen] = useState(0);
  // 검증 r1 F4 — 시장 자료 갱신이 끝난 뒤 카드 다시 읽기 결과(그 뒤 마지막 결과) · null = 아직 갱신 완료 없음
  const [cardRead, setCardRead] = useState<null | "reading" | "confirming" | "ok" | "failed">(null);
  // 갱신 완료를 본 시각 — 그 뒤에 시작한 카드 다시 읽기 결과만 상단 줄에 반영(앞서 시작한 응답이 늦게 와도 무시)
  const completedAt = useRef<number | null>(null);
  // POC7-08 — 선별식 비교 카드와의 약속(판정 §2-3 · 검증자 r1 F1 · 경계 재정의):
  // - fwDone = 전향 기록 카드의 조회 · 확정이 끝난 횟수(비교는 그 뒤에 읽음 · 겹쳐 늦추지 않게) · fwBusy = 그 카드가 진행 중.
  // - fwEpoch = 재조회 번호. 화면이 '다시 읽기로 결정한 자리'마다 그 자리에서 동기로 올린다 — 이 부모의 [다시 읽기] ·
  //   시장 자료 갱신 완료 · 갱신 끝(전향 기록 카드가 확정 중이라 그 다시 읽기를 미뤄도 번호는 여기서 오름) + 전향 기록 카드의
  //   조회 · 확정 시작 신호. 갱신 시작은 비교 카드가 스스로 다시 읽는다(차례 번호). 비교 카드는 응답(성공 · 실패 · 상태 오류)을
  //   반영하기 직전에 이 번호가 요청 때와 같은지 보고, 다르면 버린다.
  const [fwDone, setFwDone] = useState(0);
  const [fwBusy, setFwBusy] = useState(true);
  const fwEpoch = useRef(0);
  // POC8-10 — 비교 카드가 읽는 중(전향 기록이 끝난 순간부터 · 비교가 곧 읽기 시작함) · 끝낸 횟수
  const [scBusy, setScBusy] = useState(true);
  const [scDone, setScDone] = useState(0);
  const onCompareLoad = useCallback((reading: boolean) => {
    setScBusy(reading);
    if (!reading) setScDone((n) => n + 1);
  }, []);
  const requery = useCallback(() => {
    fwEpoch.current += 1;
    setFwBusy(true);
  }, []);
  const onMarketCompleted = useCallback(() => {
    completedAt.current = performance.now();
    setCardRead("reading");
    requery();
    setGen((g) => g + 1);
  }, [requery]);
  // 검증 r2 F8 — 카드의 지금 차례(조회 · 확정) 시작 · 성공 · 실패를 그대로 따른다(다시 읽는 중이면 '읽는 중')
  const onCardLoad = useCallback((ev: LoadEvent, startedAt: number) => {
    if (ev === "start" || ev === "confirm") {
      requery();
    } else {
      setFwBusy(false);
      setFwDone((n) => n + 1);
      setScBusy(true); // 비교가 읽기 시작하기 전의 틈에 후보 자료를 읽지 않게 같은 순간에 바꾼다
    }
    if (completedAt.current === null || startedAt < completedAt.current) return;
    setCardRead(ev === "start" ? "reading" : ev === "confirm" ? "confirming" : ev === "ok" ? "ok" : "failed");
  }, [requery]);
  const refresh = useTodayRefresh({ onMarketCompleted, onHoldingsDone: noop, onVixDone: noop });
  const mr = refresh.marketRefresh.refreshUi;
  const allBusy = refresh.all.busy;
  const busy = allBusy || refresh.marketRefresh.busy;
  const nextAt = refresh.all.status?.steps.market?.next_available_at ?? null;
  // 완료 뒤 실패 줄 — 「오늘의 투자 점검」과 같은 쉬운 말 · 같은 줄 나눔(ETF 가격 N건 · 그 밖의 확인 필요 · 개발용 사유 글 그대로 안 보임)
  const fails =
    mr.kind === "completed"
      ? refreshFailureLines(refresh.lastStatusRef?.current ?? { error_summary: mr.note })
      : { etf: null, other: null };
  // 리뷰 F6 — 갱신(묶음 작업 · 시장 자료)이 끝나면 성공 · 실패와 상관없이 카드를 다시 읽는다
  const wasBusy = useRef(busy);
  useEffect(() => {
    if (wasBusy.current && !busy) {
      requery();
      setCardGen((g) => g + 1);
    }
    wasBusy.current = busy;
  }, [busy, requery]);
  // 이 화면에는 [요약 다시 읽기]가 없다 — 같은 뜻의 [다시 읽기]로 안내(리뷰 F9)
  const allError = (refresh.all.error ?? "원인 미상").replaceAll("[요약 다시 읽기]", "[다시 읽기]");
  const line =
    refresh.all.phase === "failed"
      ? { text: `자료 갱신 상태를 확인하지 못했습니다: ${allError}`, warn: true }
      : mr.kind === "starting"
        ? { text: "② 시장 자료 갱신을 시작하는 중...", warn: false }
        : mr.kind === "running"
          ? { text: "② 시장 자료 갱신 중입니다(약 수 분 · 다른 메뉴에 다녀와도 이어서 보입니다)", warn: false }
          : mr.kind === "failed"
            ? { text: `② 시장 자료 갱신 실패: ${mr.message}`, warn: true }
            : mr.kind === "blocked"
              ? { text: `② ${mr.message} 끝난 뒤 다시 누르세요`, warn: true }
              : mr.kind === "cooldown"
                ? {
                    text: `② 시장 자료는 대기 중입니다(6시간 간격) — 다음 갱신 가능 ${
                      nextAt ? mdHm(nextAt) : `약 ${Math.ceil(mr.cooldownRemainingSeconds / 60)}분 뒤`
                    }`,
                    warn: false,
                  }
                : mr.kind === "completed"
                  ? {
                      text: `② 시장 자료 갱신 완료 · ${
                        cardRead === "failed"
                          ? "전향 기록 상태는 다시 읽지 못했습니다(위 [다시 읽기])"
                          : cardRead === "ok"
                            ? "전향 기록 상태를 새 자료로 다시 읽었습니다"
                            : cardRead === "confirming"
                              ? "전향 기록을 확정하는 중..."
                              : "전향 기록 상태를 새 자료로 다시 읽는 중..."
                      }`,
                      warn: cardRead === "failed",
                    }
                  : allBusy
                    ? { text: "최신 자료 갱신 중입니다(⓪ 빠른 시세 · ① 보유 현재가 → ② 시장 자료)", warn: false }
                    : null;
  return (
    <section aria-labelledby="wk-h" className="ec-root wk-root">
      <div className="ec-head">
        <h1 id="wk-h">주간 ETF 점검</h1>
        <button type="button" className="wb-btn btn-md" onClick={() => {
            requery();
            setGen((g) => g + 1);
          }}
        >
          다시 읽기
        </button>
        <button
          type="button"
          className="btn-md tc-fold-btn"
          onClick={() => void refresh.startAll()}
          disabled={busy || refresh.vixRetryRunning}
          data-testid="wk-refresh"
        >
          {busy ? "자료 갱신 중..." : "최신 자료 갱신"}
        </button>
      </div>
      {line ? (
        <p
          className={line.warn ? "tc-warn tc-small wk-refresh-line" : "tc-muted tc-small wk-refresh-line"}
          data-testid="wk-refresh-line"
        >
          {line.text}
        </p>
      ) : null}
      {(
        [
          ["etf", fails.etf],
          ["other", fails.other],
        ] as const
      ).map(([key, text]) =>
        text ? (
          <p key={key} className="tc-warn tc-small wk-refresh-line" data-testid={`wk-refresh-${key}`}>
            {text}
          </p>
        ) : null,
      )}
      <ForwardRecordCard gen={gen + cardGen} refreshBusy={busy} onLoad={onCardLoad} />
      <SelectionCompareCard gen={fwDone} start={fwDone > 0} epoch={fwEpoch} waiting={fwBusy} refreshBusy={busy} onLoad={onCompareLoad} />
      <GridReviewCard onNavigate={onNavigate} gen={scDone} waiting={fwBusy || scBusy} epoch={fwEpoch} viewGen={gen} />
      <WeeklyReviewCard onNavigate={onNavigate} gen={gen} refresh={refreshState(refresh)} />
    </section>
  );
}
