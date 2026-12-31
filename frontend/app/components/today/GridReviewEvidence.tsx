"use client";

// POC8-10(PLAN V1 §3 ③ · §4 · 목업 V1) — KODEX 200 과 고른 후보를 나란히 보는 표와 '자세히'(주 마감 가격 · 출처).
// 「주간 ETF 점검」의 칸(지금 자료)과 「AI 투자 세션」의 당시 검토(저장한 묶음)가 같은 그림을 쓴다 — 받은 값만 그린다.
// 다른 ETF 에는 손익 · 거래 횟수 · 모의 시작이 없다(AC2).
import type { GridReviewPack, ReviewRow } from "@/lib/api/gridReview";
import { MISSING_OHLC, PRICE_NOTE, arrow, gapLines, period } from "@/lib/gridReview";
import { mdHmKst } from "@/lib/gridPaperText";
import { mdShort } from "@/lib/gridCompareText";

export type EvidenceView = Pick<GridReviewPack, "signal" | "dates" | "daily_days" | "month" | "days" | "base" | "picks" | "kodex" | "official"> & {
  range_title: string;
  gap: string | null; // 내 매매 간격(아직 넣지 않았으면 null)
};

function Lines({ items }: { items: string[] }) {
  return (
    <>
      {items.map((x) => (
        <div key={x}>{x}</div>
      ))}
    </>
  );
}

function Head({ r }: { r: ReviewRow }) {
  return (
    <th scope="col">
      {r.name}
      <br />
      <span className="tc-muted">{r.code}</span>
    </th>
  );
}

export function EvidenceTable({ v }: { v: EvidenceView }) {
  const rows = [v.base, ...v.picks];
  const weeks = period(v.dates[0], v.signal);
  const k = v.kodex.text;
  return (
    <div className="gp-tw">
      <table className="gp-table gr-cmp" data-testid="gr-compare">
        <thead>
          <tr>
            <td />
            <Head r={v.base} />
            {v.picks.map((r) => (
              <Head key={r.code} r={r} />
            ))}
          </tr>
        </thead>
        <tbody>
          <tr>
            <th scope="row">후보 범위 · 순위</th>
            <td>
              비교 기준
              <br />
              <span className="tc-muted">전체 {v.base.rank}위</span>
            </td>
            {v.picks.map((r) => (
              <td key={r.code}>
                {v.range_title}
                <br />
                전체 {r.rank}위
              </td>
            ))}
          </tr>
          <tr>
            <th scope="row">
              1개월 수익률
              <br />
              <span className="tc-muted">{arrow(v.month.start, v.month.end)}</span>
            </th>
            {rows.map((r) => (
              <td key={r.code}>{r.text.ret}</td>
            ))}
          </tr>
          <tr>
            <th scope="row">가장 크게 내린 주와 그 뒤</th>
            {rows.map((r) => (
              <td key={r.code}>
                <Lines items={r.text.flow} />
                <span className="tc-muted">{PRICE_NOTE}</span>
                {r.text.differ ? <div className="tc-warn">{r.text.differ}</div> : null}
              </td>
            ))}
          </tr>
          <tr data-testid="gr-day">
            <th scope="row">
              가장 큰 하루 하락
              <br />
              <span className="tc-muted">{weeks}</span>
            </th>
            {v.base.text.day === null ? (
              <td colSpan={rows.length} className="tc-muted">
                기록하지 않음 — 저장할 때 주 마감 다섯 값({weeks})만 담았습니다
              </td>
            ) : (
              rows.map((r) => <td key={r.code}><Lines items={r.text.day ?? []} /></td>)
            )}
          </tr>
          <tr>
            <th scope="row">사팔 가격 근거</th>
            <td data-testid="gr-kodex">
              <b className={k.ok ? "gr-ok" : "tc-warn"}>{k.head}</b>
              <Lines items={k.lines} />
              {k.span ? <span className="tc-muted">{k.span}</span> : null}
            </td>
            {v.picks.map((r) => (
              <td key={r.code} data-testid={`gr-evidence-${r.code}`}>
                <b className="tc-warn">가격 근거 확인 필요</b>
                <div>필요한 날짜 {period(v.month.start, v.month.end)} · {v.days}거래일</div>
                <Lines items={r.text.official} />
                {v.official.text ? <div className="tc-warn">{v.official.text}</div> : null}
                <div>없음: {MISSING_OHLC}</div>
              </td>
            ))}
          </tr>
          <tr>
            <th scope="row">사팔 성과</th>
            <td>「사팔 모의 점검」에서 봄</td>
            {v.picks.map((r) => (
              <td key={r.code}>
                <b>사팔 성과 미확인</b>
                <br />
                지금 모의할 수 있는 종목은 KODEX 200뿐
              </td>
            ))}
          </tr>
        </tbody>
      </table>
    </div>
  );
}

export function EvidenceDetail({ v }: { v: EvidenceView }) {
  const first = v.dates[0];
  const days = [v.base, ...v.picks].map((r) => r.text.day_prices).filter((x) => x !== null);
  const at = v.official.received_at ? ` · ${mdHmKst(v.official.received_at)} 받음` : "";
  return (
    <>
      <div className="gp-tw">
        <table className="gp-table" data-testid="gr-weeks">
          <thead>
            <tr>
              <th scope="col">주 마감 가격(원)</th>
              {v.dates.map((d) => (
                <th key={d} scope="col" className="n">
                  {mdShort(d)}
                </th>
              ))}
              <th scope="col">거래소 공식 종가와 대조</th>
              <th scope="col">내 간격과 비교</th>
            </tr>
          </thead>
          <tbody>
            {[v.base, ...v.picks].map((r) => (
              <tr key={r.code}>
                <td>{r.name}</td>
                {r.text.weeks.map(([close, change], i) => (
                  <td key={v.dates[i]} className="n">
                    {close}
                    {change ? (
                      <>
                        <br />
                        <span className="tc-muted">{change}</span>
                      </>
                    ) : null}
                  </td>
                ))}
                <td>
                  <Lines items={r.text.week} />
                </td>
                <td>
                  <Lines items={v.gap === null ? ["내 매매 간격을", "넣으면 보입니다"] : gapLines(r, v.gap)} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <ul className="gc-bullets">
        <li>주 마감 가격 = 이 PC에 저장된 ETF 시세(분배락이 조정될 수 있음)</li>
        <li>거래소 공식 종가 = OCI 아침 수집본{v.official.error ? ` — ${v.official.error}` : at}</li>
        {v.official.text ? <li className="tc-warn">{v.official.text}</li> : null}
        {v.base.text.day === null ? null : <li>하루 하락 = 같은 저장 시세의 종가로 이웃한 두 거래일을 견준 값 — 장중 움직임과 사팔 손익은 알 수 없습니다</li>}
        {days.map((x) => (
          <li key={x}>가장 크게 내린 하루의 저장 종가 — {x}</li>
        ))}
        <li>주중에 내 간격만큼 움직였는지, 첫 매수 · 매도가 있었을지는 확인 불가입니다</li>
        <li>거래소 종가와 같다는 것은 표에 적힌 날의 종가만 확인해 줍니다</li>
        {first && first !== v.month.start ? (
          <li>
            첫 주 마감이 {mdShort(first)}이라 {period(v.month.start, first)} 움직임은 1개월 수익률에만 들어 있습니다
          </li>
        ) : null}
      </ul>
    </>
  );
}
