"use client";

// POC8-08(PLAN V1 §6-2 · 목업 C 펼침) — 비교 결과의 펼침 상세(처음엔 모두 접힘).
// 일별 계좌 총액(기존 그래프 틀 재사용 · 고른 한 줄 + 선택한 날 다섯 값) · 회차별 모의 체결 · 매도 짝 · 낙폭 · 자금 여력 ·
// 체결 가정을 바꾼 보조 계산 · 가격 근거 · 복사 미리 보기.
import { useState } from "react";
import type { AuxKey, CmpCompare, CmpFill, CmpPair, CmpResult, RunKey } from "@/lib/api/gridCompare";
import SeriesChart from "../../charts/SeriesChart";
import {
  AUX_LABEL,
  HOW_TEXT,
  ROW_LABEL,
  ROW_ORDER,
  dayNote,
  fillSide,
  flipLine,
  mdShort,
  num,
  range,
  signedN,
  wonN,
} from "@/lib/gridCompareText";

const RUNS: RunKey[] = ["a_grid", "a_split", "b_grid", "b_split"];
const LINES: (RunKey | "hold")[] = ["a_grid", "a_split", "b_grid", "b_split", "hold"];
const AUXES: AuxKey[] = ["limit", "buy_first", "sell_first"];

function totals(r: CmpResult, k: RunKey | "hold"): (number | null)[] {
  if (k === "hold") return r.detail.hold.totals.map(num);
  return r.detail[k].days.map((d) => num(d.total));
}

function Daily({ r }: { r: CmpResult }) {
  const [line, setLine] = useState<RunKey | "hold">("a_grid");
  const days = r.detail.a_grid.days;
  const [sel, setSel] = useState<number | null>(null);
  const cur = Math.min(Math.max(sel ?? days.length - 1, 0), days.length - 1);
  if (!days.length) return null;
  return (
    <details className="dd-detail" data-testid="gc-daily">
      <summary>일별 계좌 총액</summary>
      <div className="wr-actions">
        {LINES.map((k) => (
          <button key={k} type="button" className={`wb-btn btn-md${line === k ? " gc-on" : ""}`} aria-pressed={line === k} onClick={() => setLine(k)}>
            {ROW_LABEL[k]}
          </button>
        ))}
      </div>
      <p className="tc-small" aria-live="polite">
        {mdShort(days[cur].day)} · {LINES.map((k) => `${ROW_LABEL[k]} ${wonN(totals(r, k)[cur])}`).join(" · ")} · 원금 {wonN(r.budget)}
      </p>
      <SeriesChart
        dates={days.map((d) => d.day)}
        values={totals(r, line)}
        kind="line"
        unit="원"
        selected={cur}
        onSelect={setSel}
        label={`${ROW_LABEL[line]} 일별 계좌 총액`}
        height={180}
        testId="gc-chart"
      />
      <div className="gp-tw">
        <table className="gp-table">
          <thead>
            <tr>
              <th>날짜</th>
              <th className="n">시가</th>
              <th className="n">고가</th>
              <th className="n">저가</th>
              <th className="n">종가</th>
              {LINES.map((k) => (
                <th key={k} className="n">
                  {ROW_LABEL[k]}
                </th>
              ))}
              <th>그날 A 사팔</th>
              <th>그날 B 사팔</th>
            </tr>
          </thead>
          <tbody>
            {days.map((d, i) => (
              <tr key={d.day}>
                <td>{mdShort(d.day)}</td>
                {d.ohlc.map((v, j) => (
                  <td key={j} className="n">
                    {wonN(v)}
                  </td>
                ))}
                {LINES.map((k) => (
                  <td key={k} className="n">
                    {wonN(totals(r, k)[i])}
                  </td>
                ))}
                <td className="gp-wrap gc-note-cell">{dayNote(d)}</td>
                <td className="gp-wrap gc-note-cell">{dayNote(r.detail.b_grid.days[i])}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

// 회차별 모의 체결 표 — 비교 결과(A · B 사팔)와 내 모의 계획이 같이 쓴다
export function Fills({ fills, label, testId }: { fills: CmpFill[]; label: string; testId: string }) {
  return (
    <details className="dd-detail" data-testid={testId}>
      <summary>
        {label} 회차별 모의 체결({fills.length}건)
      </summary>
      <div className="gp-tw">
        <table className="gp-table">
          <thead>
            <tr>
              <th>날짜</th>
              <th>회차</th>
              <th>매수 · 매도</th>
              <th className="n">수량</th>
              <th className="n">체결가</th>
              <th>어떻게</th>
              <th className="n">확정 이익</th>
            </tr>
          </thead>
          <tbody>
            {fills.map((f, i) => (
              <tr key={`${f.day}-${i}`}>
                <td>{mdShort(f.day)}</td>
                <td>{f.k}호</td>
                <td>{fillSide(f)}</td>
                <td className="n">{f.qty}</td>
                <td className="n">{wonN(f.px)}</td>
                <td>{HOW_TEXT[f.how] ?? f.how}</td>
                <td className="n">{f.pnl === null ? "" : signedN(f.pnl)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

function pairMemo(p: CmpPair): string {
  if (!p.rebuy_day) return `다시 안 삼 · 끝 종가 ${wonN(p.end_close)}`;
  if ((num(p.rebuy_px) ?? 0) > (num(p.sell_px) ?? 0)) return "판 값보다 비싸게 다시 삼";
  return "";
}

function Pairs({ r, k }: { r: CmpResult; k: "a_grid" | "b_grid" }) {
  const pairs = r.detail[k].pairs;
  if (!pairs.length) return null;
  return (
    <details className="dd-detail" data-testid={`gc-pairs-${k}`}>
      <summary>{ROW_LABEL[k]} 매도 짝(판 날 ↔ 다시 산 날)</summary>
      <div className="gp-tw">
        <table className="gp-table">
          <thead>
            <tr>
              <th>회차</th>
              <th>판 날</th>
              <th className="n">판 가격</th>
              <th>다시 산 날</th>
              <th className="n">다시 산 가격</th>
              <th className="n">수량</th>
              <th>메모</th>
            </tr>
          </thead>
          <tbody>
            {pairs.map((p, i) => (
              <tr key={`${p.sell_day}-${i}`}>
                <td>{p.k}호</td>
                <td>{mdShort(p.sell_day)}</td>
                <td className="n">{wonN(p.sell_px)}</td>
                <td>{mdShort(p.rebuy_day)}</td>
                <td className="n">{p.rebuy_px === null ? "" : wonN(p.rebuy_px)}</td>
                <td className="n">{p.qty}</td>
                <td>{pairMemo(p)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="tc-small tc-muted">매수 경로가 달라져서 짝별 가격 차이를 더해도 &apos;사팔 − 분할&apos;과 같지 않음</p>
    </details>
  );
}

function Room({ r }: { r: CmpResult }) {
  return (
    <details className="dd-detail" data-testid="gc-room">
      <summary>낙폭 · 자금 여력 자세히</summary>
      <div className="gp-tw">
        <table className="gp-table gc-head-wrap">
          <thead>
            <tr>
              <th>대안</th>
              <th>고점 → 저점(마감 총액)</th>
              <th className="n">원금 대비 가장 낮은 손익</th>
              <th className="n">끝 보유 순평가</th>
              <th className="n">빈 회차 사용 가능 예산</th>
              <th>한 번도 안 산 회차 배정액</th>
              <th className="n">전 회차 보유 마감일</th>
              <th>끝에 원금 회복</th>
            </tr>
          </thead>
          <tbody>
            {ROW_ORDER.filter((k) => k !== "cash").map((k) => {
              const x = r.rows[k];
              const d = x.drawdown;
              const nb = x.never_bought;
              return (
                <tr key={k}>
                  <td>{ROW_LABEL[k]}</td>
                  <td>
                    {d.trough_day ? `${mdShort(d.peak_day) || "시작"} ${wonN(d.peak_total)} → ${mdShort(d.trough_day)} ${wonN(d.trough_total)}` : "낙폭 없음"}
                  </td>
                  <td className="n">{signedN(x.lowest_pnl)}</td>
                  <td className="n">{wonN(x.end_holding)}</td>
                  <td className="n">{x.avail_empty === null ? "—" : wonN(x.avail_empty)}</td>
                  <td>{x.never_bought_alloc === null ? "—" : nb.length ? `${wonN(x.never_bought_alloc)}(${nb[0]} ~ ${nb[nb.length - 1]}호)` : "0"}</td>
                  <td className="n">{x.full_days === null ? "—" : `${x.full_days}일`}</td>
                  <td>{x.end_recovered ? "예" : "아니오"}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="tc-small tc-muted">현금 행은 낙폭 &apos;해당 없음&apos; · 빈 회차 사용 가능 예산 = 지금 비어 있는 회차마다 배정액과 그 회차 현금 중 작은 값의 합</p>
    </details>
  );
}

function Aux({ r }: { r: CmpResult }) {
  const cmpText = (v: AuxKey) => {
    const f = r.flips.filter((x) => x.variant === v);
    if (f.length) return `부호 바뀜 · ${f.map(flipLine).join(" / ")}`;
    const same = RUNS.every((k) => r.aux[v][k].pnl === r.rows[k].pnl);
    if (same) return v === "limit" ? "같음" : `같음(그런 날 ${Math.max(...RUNS.map((k) => r.rows[k].unknown_days))}일)`;
    return "비교 방향 같음";
  };
  return (
    <details className="dd-detail" data-testid="gc-aux">
      <summary>체결 가정을 바꾼 보조 계산</summary>
      <div className="gp-tw">
        <table className="gp-table">
          <thead>
            <tr>
              <th>가정</th>
              {RUNS.map((k) => (
                <th key={k} className="n">
                  {ROW_LABEL[k]}
                </th>
              ))}
              <th>본 계산과 비교</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>본 계산(시가가 넘으면 시가 체결)</td>
              {RUNS.map((k) => (
                <td key={k} className="n">
                  {signedN(r.rows[k].pnl)}
                </td>
              ))}
              <td>—</td>
            </tr>
            {AUXES.map((v) => (
              <tr key={v}>
                <td>{AUX_LABEL[v]}</td>
                {RUNS.map((k) => (
                  <td key={k} className="n">
                    {signedN(r.aux[v][k].pnl)}
                  </td>
                ))}
                <td className="gp-wrap">{cmpText(v)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

export default function CompareDetails({ cmp, copy }: { cmp: CmpCompare; copy?: string }) {
  const r = cmp.result;
  if (!r) return null;
  return (
    <div className="gc-details">
      <Daily r={r} />
      <Fills fills={r.detail.a_grid.fills} label={ROW_LABEL.a_grid} testId="gc-fills-a_grid" />
      <Fills fills={r.detail.b_grid.fills} label={ROW_LABEL.b_grid} testId="gc-fills-b_grid" />
      <Pairs r={r} k="a_grid" />
      <Pairs r={r} k="b_grid" />
      <Room r={r} />
      <Aux r={r} />
      <details className="dd-detail" data-testid="gc-evidence-detail">
        <summary>가격 근거 · 자세히</summary>
        <ul className="gc-bullets tc-small">
          <li>쓴 가격: {(cmp.sources ?? []).join(" · ") || "보관할 때 쓴 가격 행"}</li>
          {cmp.kiwoom_used && cmp.kiwoom_range ? (
            <li>{range(cmp.kiwoom_range[0], cmp.kiwoom_range[1])} 키움 원가격 · 기준가 연속 확인 · 이 구간 거래소 OHLC 교차대조 없음</li>
          ) : null}
          <li>
            기준일 {mdShort(cmp.base_day)} 종가 {wonN(r.base_close)}원 · 기간 안 분배락 없음(분배락일을 가로지르는 기간은 계산하지 않음)
          </li>
          <li>규칙 판 · 체결가 연동 일봉 v1 · {r.cost}</li>
          <li className="tc-muted">
            개발 식별값 · 가격판 {cmp.board_id} · 결과 지문 {r.fingerprint.slice(0, 16)}
          </li>
        </ul>
      </details>
      {copy ? (
        <details className="dd-detail" data-testid="gc-copy-preview">
          <summary>복사(AI 검토용) 미리 보기</summary>
          <pre className="gc-pre">{copy}</pre>
        </details>
      ) : null}
    </div>
  );
}
