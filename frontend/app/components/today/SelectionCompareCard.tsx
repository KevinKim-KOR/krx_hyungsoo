"use client";

// POC7-08(설계 V1 §2 · PLAN 판정 2026-12-01 M2 ~ M7 · §2 · PLAN V1 §3-1 · 목업 V1 A · B · D) —
// 「주간 ETF 점검」 '이번 주 선별식 비교' 카드(전향 기록 카드 바로 아래 · 펼친 채).
// - 순서: 제목 → 기준(선별 기준 주 · 시세 기준일 · PC 시세 갱신) → 설명 → 이 주 확정 기록(보관한 값) → 현재 계산.
// - 보관과 현재를 구분한다(판정 §2-1): 확정 후보 · 시각 · 전향/회고를 먼저, 현재 계산은 별도 제목 · 자료 시점.
//   현재 계산을 못 해도(공통 판정 · 갱신 중 · 오류) 보관한 값은 그대로 보인다.
// - 근거는 그 식의 '범위 안' 선정 순위와 실제 값(판정 M6 · §2-2) · 1개월 기간 · 4주 두 마감일을 표시한다.
// - 차례 번호 + 부모의 재조회 번호: 늦게 온 앞 차례 응답(성공 · 실패 · 상태 오류)은 버린다. [최신 자료 갱신]이 시작되면 차례를
//   넘겨 다시 읽는다(갱신 중 상태 · 판정 §2-3). 재조회 중(waiting)에는 값이 있든 없든 앞 요청의 실패 안내도 보이지 않고
//   '다시 읽는 중'을 보인다(검증자 r1 F1 · 경계 재정의).
// - 부모는 전향 기록 카드의 조회 · 확정이 끝날 때마다 gen 을 올린다(start = 첫 조회가 끝남) — 비교 조회가 같은 화면의
//   전향 기록 조회와 겹쳐 그 조회를 늦추지 않게(실화면 측정: 겹치면 전향 기록 7 ~ 9초 · 제한 10초 · 2026-12-01).
//   그래서 [다시 읽기] · 갱신 끝 · 확정 끝 뒤에도 전향 기록을 읽은 다음 비교를 읽는다.
// - 좁은 화면(760px 아래)은 표 대신 후보마다 줄을 나눈 묶음(CSS 로 바꿈 · 목업 D).
import { useCallback, useEffect, useRef, useState } from "react";
import {
  fetchSelectionCompare,
  type CompareOk,
  type CompareRange,
  type CompareRow,
  type SelectionCompareStatus,
} from "@/lib/api/selectionCompare";
import { describeError } from "../useMarketRefresh";
import { mdw } from "./ForwardRecordCard";
import { mdHm } from "./OciScheduleCard";
import {
  RANGE_LABEL,
  WAY_NAME,
  conclusion,
  denominatorLines,
  evidence,
  expShort,
  fourWeek,
  lagPeriod,
  matchLines,
  monthPeriod,
  num2,
  pct,
  rangeOrder,
  rangeTitle,
  recordLine,
  savedHead,
  savedPick,
  wayTag,
} from "./selectionCompareText";

type Load =
  | { phase: "loading"; data: SelectionCompareStatus | null }
  | { phase: "ready"; data: SelectionCompareStatus }
  | { phase: "failed"; data: SelectionCompareStatus | null; error: string };

function refreshText(s: SelectionCompareStatus): string {
  const r = s.gate?.refresh;
  if (!r) return "갱신 기록 없음";
  if (r.status === "running") return `갱신 중 · ${mdHm(r.started_at)} 시작`;
  if (r.status !== "completed") return `${mdHm(r.started_at)} 갱신이 끝나지 못함`;
  return `${mdHm(r.finished_at)} 완료`;
}

function Saved({ s, names }: { s: SelectionCompareStatus; names: Record<string, string> }) {
  const rec = s.record;
  const line = recordLine(rec);
  if (line || !rec) {
    return (
      <p className="tc-small sc-recline" data-testid="sc-saved">
        {line}
      </p>
    );
  }
  const m = matchLines(s.match, names);
  return (
    <div className="sc-saved" data-testid="sc-saved">
      <h4>이 주 확정 기록(보관한 값)</h4>
      <p data-testid="sc-saved-head">{savedHead(rec)}</p>
      {["high", "small"].map((r) => (
        <div key={r} className="sc-saved-range">
          <b>{RANGE_LABEL[r]}</b>
          {(["base", "exp"] as const).map((w) => (
            <p key={w} className="sc-pick" data-testid={`sc-saved-${r}-${w}`}>
              <span className="tc-muted">{WAY_NAME[w]}</span> — {savedPick(rec.ranges?.[r]?.[w] ?? [], s.names)}
            </p>
          ))}
        </div>
      ))}
      {m ? (
        <div data-testid="sc-match">
          <p className={m.same ? "sc-same" : "sc-differ"}>{m.head}</p>
          {m.lines.length ? (
            <ul className="sc-lines">
              {m.lines.map((x) => (
                <li key={x}>{x}</li>
              ))}
            </ul>
          ) : null}
          {s.match.state === "differ" ? (
            <p className="tc-small tc-muted">확정 뒤 시세 자료가 바뀌었을 수 있습니다. 확정 후보는 위 보관한 값을 기준으로 읽으세요.</p>
          ) : null}
        </div>
      ) : null}
      <p className="tc-small tc-muted">이름은 확정한 종목코드로 지금 ETF 목록에서 찾은 것(못 찾으면 종목코드)</p>
    </div>
  );
}

function Tag({ row, cmp }: { row: CompareRow; cmp: CompareOk }) {
  const cls = row.way === "both" ? "sc-tag sc-both" : row.way === "base" ? "sc-tag sc-base" : "sc-tag sc-fixed";
  return <span className={cls}>{wayTag(row, cmp)}</span>;
}

function Rows({ rg, cmp }: { rg: CompareRange; cmp: CompareOk }) {
  const k = cmp.weights.k;
  return (
    <>
      <div className="sc-table-wrap">
        <table className="sc-table">
          <thead>
            <tr>
              <th>ETF</th>
              <th>고른 식</th>
              <th className="sc-num">
                1개월 수익률
                <br />
                {monthPeriod(cmp)}
              </th>
              <th className="sc-num">
                {k}주 변화 {lagPeriod(cmp)}
                <br />
                전체 순위 · 가격
              </th>
              <th>고른 근거(이 범위 안 순위)</th>
            </tr>
          </thead>
          <tbody>
            {rg.rows.map((row) => {
              const ev = evidence(row, cmp);
              const fw = fourWeek(row);
              return (
                <tr key={row.code} data-testid="sc-row">
                  <td>{row.name ?? row.code}</td>
                  <td>
                    <Tag row={row} cmp={cmp} />
                  </td>
                  <td className="sc-num">{pct(row.ret)}</td>
                  <td className="sc-num">
                    {fw.rank}
                    <br />
                    {fw.price}
                  </td>
                  <td>
                    {ev.main}
                    <div className="sc-why2">{ev.sub}</div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="sc-stack">
        {rg.rows.map((row) => {
          const ev = evidence(row, cmp);
          const fw = fourWeek(row);
          return (
            <div key={row.code} className="sc-cand" data-testid="sc-cand">
              <b>{row.name ?? row.code}</b>
              <div>
                <Tag row={row} cmp={cmp} />
              </div>
              <div className="tc-muted">
                1개월 {pct(row.ret)}({monthPeriod(cmp)})
              </div>
              <div className="tc-muted">
                {k}주 {fw.rank} · {fw.price}({lagPeriod(cmp)})
              </div>
              <div>{ev.main}</div>
              <div className="sc-why2">{ev.sub}</div>
            </div>
          );
        })}
      </div>
    </>
  );
}

function RangeBlock({ r, cmp }: { r: string; cmp: CompareOk }) {
  const rg = cmp.ranges[r];
  const head = rangeTitle(r, cmp);
  const e = expShort(cmp);
  const k = cmp.weights.k;
  return (
    <div className="sc-range" data-testid={`sc-range-${r}`}>
      <h4>
        {head.title} <span className="tc-muted tc-small">— {head.sub}</span>
      </h4>
      <p className="sc-concl" data-testid={`sc-concl-${r}`}>
        {conclusion(rg)}
      </p>
      {rg.status === "OK" && rg.n_diff === 0 ? (
        <p className="tc-small" data-testid={`sc-same-${r}`}>
          {rg.base.map((c) => rg.rows.find((x) => x.code === c)?.name ?? c).join(" · ")}
        </p>
      ) : null}
      {rg.status === "OK" && rg.n_diff !== 0 ? <Rows rg={rg} cmp={cmp} /> : null}
      {rg.status === "OK" ? (
        <ul className="sc-notes tc-small tc-muted">
          {denominatorLines(cmp, rg).map((x) => (
            <li key={x}>{x}</li>
          ))}
        </ul>
      ) : null}
      {rg.status === "OK" && rg.table.length ? (
        <details>
          <summary className="tc-small">
            이 범위 점수 보기({e} 순 위 {rg.table.length}개 표시 · 비교 가능 {rg.n_comp}개)
          </summary>
          <div className="sc-scroll">
            <table className="sc-table sc-score">
              <thead>
                <tr>
                  <th className="sc-num">{e} 순</th>
                  <th>ETF</th>
                  <th className="sc-num">1개월</th>
                  <th className="sc-num">
                    전체 순위 {lagPeriod(cmp)}
                  </th>
                  <th className="sc-num">월간</th>
                  <th className="sc-num">{k}주 순위 개선</th>
                  <th className="sc-num">합산</th>
                </tr>
              </thead>
              <tbody>
                {rg.table.map((row) => (
                  <tr key={row.code}>
                    <td className="sc-num">{row.exp_rank}</td>
                    <td className="sc-name">{row.name ?? row.code}</td>
                    <td className="sc-num">{pct(row.ret)}</td>
                    <td className="sc-num">
                      {row.lag_rank ?? "없음"} → {row.rank}
                    </td>
                    <td className="sc-num">{num2(row.month)}</td>
                    <td className="sc-num">{num2(row.rank_up)}</td>
                    <td className="sc-num">
                      <b>{num2(row.total)}</b>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      ) : null}
      {rg.missing.length ? (
        <details>
          <summary className="tc-small">비교에서 빠진 ETF {rg.missing.length}개</summary>
          <ul className="sc-lines tc-small">
            {rg.missing.map((m) => (
              <li key={m.code}>
                {m.name ?? m.code} — {m.why}
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </div>
  );
}

export default function SelectionCompareCard({
  gen,
  refreshBusy,
  start = true,
  epoch,
  waiting = false,
  onLoad,
}: {
  gen: number;
  refreshBusy: boolean;
  // false = 아직 읽지 않음(전향 기록 카드의 첫 조회를 기다림)
  start?: boolean;
  // 부모의 재조회 번호(전향 기록 카드가 조회 · 확정을 시작할 때 동기로 오름) — 요청 뒤 바뀌었으면 그 응답은 버린다(검증자 r1 F1)
  epoch?: { readonly current: number };
  // 전향 기록 카드가 다시 읽거나 확정하는 중(끝나면 부모가 gen 을 올려 비교를 다시 읽음)
  waiting?: boolean;
  // POC8-10 — 지금 차례의 조회가 시작 · 끝남(성공 · 실패)을 부모에게 알림(아래 「사팔 검토 후보 고르기」는 그 뒤에 읽음)
  onLoad?: (busy: boolean) => void;
}) {
  const [load, setLoad] = useState<Load>({ phase: "loading", data: null });
  const alive = useRef(true);
  const seq = useRef(0);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const reload = useCallback(async () => {
    const my = ++seq.current; // 앞 차례 응답은 이 번호와 달라 버려진다
    const ep = epoch?.current; // 요청 뒤 재조회가 시작됐으면(번호가 바뀜) 이 응답도 버린다
    const current = () => alive.current && my === seq.current && epoch?.current === ep;
    setLoad((p) => ({ phase: "loading", data: p.data }));
    onLoad?.(true);
    try {
      const data = await fetchSelectionCompare();
      if (!current()) return;
      if (data.status_error) {
        setLoad((p) => ({ phase: "failed", data: p.data, error: `서버가 비교 상태를 만들지 못했습니다(${data.status_error})` }));
        return;
      }
      setLoad({ phase: "ready", data });
    } catch (e) {
      if (current()) {
        setLoad((p) => ({ phase: "failed", data: p.data, error: describeError(e) }));
      }
    } finally {
      if (current()) onLoad?.(false);
    }
  }, [epoch, onLoad]);

  useEffect(() => {
    if (start) void reload();
  }, [gen, start, reload]);

  // [최신 자료 갱신]이 시작되면 앞 차례(갱신 전 자료) 응답을 버리고 갱신 중 상태를 다시 읽는다(판정 §2-3)
  const wasBusy = useRef(refreshBusy);
  useEffect(() => {
    if (start && refreshBusy && !wasBusy.current) void reload();
    wasBusy.current = refreshBusy;
  }, [refreshBusy, start, reload]);

  const s = load.data;
  const head = (
    <div className="fr-title">
      <span className="wr-sec-title">이번 주 선별식 비교</span>
    </div>
  );
  if (!s) {
    return (
      <section className="tc-card sc-card" aria-label="이번 주 선별식 비교" data-testid="sc-card">
        {head}
        {load.phase === "failed" && !waiting ? (
          <>
            <p className="sc-blocked" data-testid="sc-state">
              선별식 비교를 읽지 못했습니다 — 위 [다시 읽기]를 누르세요
            </p>
            <p className="tc-small tc-muted">{load.error}</p>
            <p className="tc-small tc-muted">확정한 후보는 위 「이번 주 전향 기록」의 「확정한 후보 보기」에서 볼 수 있습니다.</p>
          </>
        ) : (
          <p className="tc-small tc-muted" data-testid="sc-state">
            {!start
              ? "위 전향 기록을 읽은 뒤 이번 주 후보를 계산합니다."
              : waiting
                ? "다시 읽는 중 — 위 전향 기록을 읽은 뒤 이번 주 후보를 다시 계산합니다."
                : "이번 주 후보를 계산하는 중입니다(처음 약 15초 · 같은 자료면 약 3초)."}
          </p>
        )}
      </section>
    );
  }
  const cmp = s.compare;
  const ok = cmp.state === "ok" ? cmp : null;
  const names: Record<string, string> = { ...s.names };
  if (ok) {
    for (const r of rangeOrder(ok)) {
      for (const row of [...ok.ranges[r].rows, ...ok.ranges[r].table]) if (row.name) names[row.code] ??= row.name;
    }
  }
  const e = ok ? expShort(ok) : "고정 50:50";
  return (
    <section className="tc-card sc-card" aria-label="이번 주 선별식 비교" data-testid="sc-card">
      {head}
      <dl className="fr-facts sc-basis" data-testid="sc-basis">
        <dt>선별 기준 주</dt>
        <dd>{mdw(s.week?.expected)} 장 마감</dd>
        <dt>시세 기준일</dt>
        <dd>{mdw(s.price_end)}</dd>
        <dt>PC 시세 갱신</dt>
        <dd>{refreshText(s)}</dd>
      </dl>
      <p className="tc-small">
        {e === "고정 50:50" ? `${e} 은 월간 상승폭과 4주 순위 개선을 절반씩 본 ` : `${e} 은 `}
        <b>비교용</b> 식입니다. 실제 주간 순위는 1개월 수익률 순위 그대로입니다.
      </p>
      {load.phase === "failed" && !waiting ? (
        <p className="tc-warn tc-small" data-testid="sc-stale">
          비교를 다시 읽지 못했습니다 — 아래는 앞서 읽은 값입니다 · {load.error}
        </p>
      ) : null}
      {load.phase === "loading" || waiting ? (
        <p className="tc-small tc-muted" data-testid="sc-rereading">
          다시 읽는 중 — 아래는 앞서 읽은 값입니다
        </p>
      ) : null}
      <Saved s={{ ...s, names }} names={names} />
      {refreshBusy ? (
        <p className="sc-blocked" data-testid="sc-state">
          최신 자료 갱신 중 — 끝나면 새 자료로 다시 계산합니다
        </p>
      ) : ok ? (
        <div className="sc-current" data-testid="sc-current">
          <p className="sc-curhead">
            <b>{s.match.state === "differ" ? "현재 계산(확정 후보와 다름)" : "현재 계산"}</b>
            <br />
            <span className="tc-small tc-muted">
              {mdw(ok.signal)} 마감 자료 · PC 시세 갱신 {refreshText(s)} 기준으로 지금 다시 계산
            </span>
          </p>
          {rangeOrder(ok).map((r) => (
            <RangeBlock key={r} r={r} cmp={ok} />
          ))}
        </div>
      ) : (
        <div data-testid="sc-state">
          <p className="sc-blocked">현재 계산은 하지 않았습니다 — {cmp.state !== "ok" ? cmp.text : ""}</p>
          {cmp.state !== "ok" && cmp.detail ? <p className="tc-small tc-muted">{cmp.detail}</p> : null}
          <p className="tc-small tc-muted">위 전향 기록 · 아래 주간 검토는 그대로 쓸 수 있습니다.</p>
        </div>
      )}
      <details>
        <summary className="tc-small">자세히(개발 정보)</summary>
        <p className="tc-small tc-muted">
          {s.lock ? `식 ${s.lock.chosen} · 잠금 ${s.lock.id}` : "잠금 정보 없음"}
          <br />
          {ok
            ? ok.reused
              ? "이번 조회: 같은 자료(자료 지문 · 날짜별 입력 지문 · 잠금 · 설정 해시)라 앞 계산을 다시 씀"
              : "이번 조회: 새로 계산"
            : `비교 상태 코드 ${cmp.code}`}
        </p>
      </details>
    </section>
  );
}
