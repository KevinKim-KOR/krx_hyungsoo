"use client";

// POC8-08(PLAN V1 §6-2 · 판정 Q4 · Q5 · §4 · 화면 간소화 Q6) — 비교 결과:
//   결론 한 줄 → 짧은 개조식 요약 → 비용 뺀 손익 · 최대낙폭 표 하나 → (체결 가정에 따라 바뀌면 한 줄) → 선택 · 버튼 → [자세히 보기] 하나.
// - 요약 = 사팔을 더한 몫 · 분할 − 바로 보유 · 평균 투자 비중 · 수익과 낙폭이 엇갈리면 각각 앞선 방식(원인 단정 없음 · 판정 §4).
// - 계좌 총액 · 남은 현금 · 회복 · 일별 거래 · 가격 근거 · 다른 체결 가정은 [자세히 보기] 안.
// - [선택 보관] = 저장만 · 모의는 시작하지 않음. [A로 모의 준비] = (아직이면 비교 · 선택도 보관) 초안 열기 · 둘 다 보류면 버튼 없음.
import type { Choice, CmpCompItem, CmpCompare, RowKey, Side } from "@/lib/api/gridCompare";
import {
  CHOICE_TEXT,
  ROW_LABEL,
  ROW_ORDER,
  conclusion,
  ddText,
  flipLine,
  flipShort,
  limitsLine,
  mdHmKst,
  mdShort,
  pctSigned,
  pp,
  range,
  reasonLabel,
  recoveryText,
  settingText,
  share,
  signClass,
  num,
  signedN,
  tradesText,
  unknownDays,
  wonN,
} from "@/lib/gridCompareText";
import CompareDetails from "./CompareDetails";

interface Props {
  cmp: CmpCompare;
  stale: string | null;
  choice: Choice | "";
  reason: string;
  stored: { save: boolean; A: boolean; B: boolean };
  busy: boolean;
  locked: string | null;
  onChoice: (c: Choice) => void;
  onReason: (r: string) => void;
  onSave: () => void;
  onPrepare: (side: Side) => void;
  onCopy: () => void;
  copied: string | null;
  copy: string;
}

function SavedBanner({ s, boardNow }: { s: CmpCompItem; boardNow?: string }) {
  return (
    <ul className="gc-bullets" data-testid="gc-saved-banner">
      <li>
        보관한 비교 · {mdHmKst(s.saved_at)} 보관 · 선택 {s.choice_text} · {reasonLabel(s.reason)}
      </li>
      <li>그때 저장한 가격 행 · 설정으로 다시 계산한 결과입니다</li>
      {boardNow && boardNow !== s.board_id ? <li className="tc-muted">그 뒤 가격판이 바뀌었습니다 · 이 결과는 바뀌지 않습니다</li> : null}
    </ul>
  );
}

export default function CompareResult(p: Props) {
  const { cmp } = p;
  const r = cmp.result;
  if (!r || !cmp.a || !cmp.b) return null;
  const c = conclusion(r);
  const saved = cmp.saved ?? null;
  const unk = unknownDays(r);
  const can = !p.stale && !p.busy && !p.locked;
  const sides: Side[] = saved ? (saved.choice === "A" || saved.choice === "B" ? [saved.choice] : []) : p.choice === "both_hold" ? [] : ["A", "B"];
  const row = (k: RowKey) => r.rows[k];
  // 화면에 보인 두 값(원 단위 반올림)끼리 더함 — 반올림 전 값을 더하면 보이는 두 값의 합과 1원 어긋날 수 있음(AC5 2차 의견)
  const won0 = (x: Parameters<typeof num>[0]) => Math.round(num(x) ?? 0);
  const sumA = won0(r.diffs["a_split-hold"]) + won0(r.diffs["a_grid-a_split"]);
  const sumB = won0(r.diffs["b_split-hold"]) + won0(r.diffs["b_grid-b_split"]);
  const flip = flipShort(r);
  return (
    <section className="tc-card gp-card gc-result" aria-label="비교 결과" data-testid="gc-result">
      <div className="gc-setting-head">
        <h2 className="gp-h2">비교 결과</h2>
        <span className="gp-tag gp-tag-mock">개인 비교 · 회고</span>
        <span className="tc-small">
          {range(r.first, r.last)} · {r.trading_days}거래일 · 원금 {wonN(r.budget)}원
        </span>
      </div>
      {saved ? <SavedBanner s={saved} boardNow={cmp.board_now} /> : null}
      {p.stale ? (
        <p className="tc-warn" data-testid="gc-stale">
          이전 조건으로 계산한 결과입니다 · {p.stale} · 다시 계산해야 보관 · 모의 준비 가능
        </p>
      ) : null}
      <p className="gp-conclusion" data-testid="gc-conclusion">
        결론 · {c.head}
      </p>
      <ul className="gc-bullets" data-testid="gc-bullets">
        {c.bullets.map((b) => (
          <li key={b}>{b}</li>
        ))}
      </ul>
      <div className="gp-tw">
        <table className="gp-table gc-main" data-testid="gc-rows">
          <thead>
            <tr>
              <th>방식</th>
              <th className="n">비용 뺀 손익</th>
              <th className="n">고점에서 가장 많이 빠진 폭</th>
            </tr>
          </thead>
          <tbody>
            {ROW_ORDER.map((k) => (
              <tr key={k} data-testid={`gc-row-${k}`}>
                <td>{ROW_LABEL[k]}</td>
                <td className={`n ${signClass(num(row(k).pnl))}`}>
                  {signedN(row(k).pnl)}원({pctSigned(row(k).ret)})
                </td>
                <td className="n">{ddText(row(k), k)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {flip ? (
        <p className="tc-warn tc-small" data-testid="gc-flips">
          {flip}
        </p>
      ) : null}
      <p className="tc-small tc-muted">{limitsLine(r)}</p>
      <div className="gc-choice" data-testid="gc-choice">
        {saved ? null : (
          <>
            <div className="gc-radios" role="radiogroup" aria-label="선택">
              <span className="gp-sub">선택</span>
              {(["A", "B", "both_hold", "undecided"] as const).map((k) => (
                <label key={k} className="ec-check">
                  <input type="radio" name="gc-choice" checked={p.choice === k} onChange={() => p.onChoice(k)} data-testid={`gc-choice-${k}`} />
                  {CHOICE_TEXT[k]}
                </label>
              ))}
            </div>
            <label className="gc-reason">
              <span className="tc-small">선택 이유(선택 입력 · 비우면 &apos;이유 비움&apos;)</span>
              <textarea value={p.reason} maxLength={500} rows={2} onChange={(e) => p.onReason(e.target.value)} data-testid="gc-reason" />
            </label>
          </>
        )}
        <div className="wr-actions">
          {saved ? null : (
            <button type="button" className="ec-primary" disabled={!can || !p.choice} onClick={p.onSave} data-testid="gc-save">
              선택 보관
            </button>
          )}
          {sides.map((s) => (
            <button key={s} type="button" className="wb-btn" disabled={!can} onClick={() => p.onPrepare(s)} data-testid={`gc-prepare-${s}`}>
              {s}로 모의 준비
            </button>
          ))}
          <button type="button" className="wb-btn" onClick={p.onCopy} data-testid="gc-copy">
            복사(AI 검토용)
          </button>
          {p.copied ? <span className="tc-small tc-ok">{p.copied}</span> : null}
        </div>
        <ul className="gc-bullets tc-small tc-muted" data-testid="gc-act-notes">
          {saved ? null : <li>[선택 보관] = 비교와 선택만 저장 · 모의는 시작하지 않음</li>}
          {sides.map((s) => (
            <li key={s} data-testid={`gc-prepare-note-${s}`}>
              [{s}로 모의 준비] = {saved || p.stored[s] ? `${s} 설정의 초안만 엶` : `비교와 선택(${s})도 함께 보관하고 ${s} 설정의 초안을 엶`} · 계획은 [모의 시작]에서 확정
            </li>
          ))}
        </ul>
        {!saved && !p.choice ? <p className="tc-small tc-muted">선택을 고르면 보관할 수 있습니다</p> : null}
        {p.locked ? <p className="tc-warn tc-small">{p.locked}</p> : null}
      </div>
      <details className="dd-detail gc-more" data-testid="gc-more">
        <summary>자세히 보기 · 계좌 총액 · 남은 현금 · 회복 · 일별 거래 · 가격 근거 · 다른 체결 가정</summary>
        {/* 판정 Q7 — 펼친 맨 위에 기존 여섯 손익을 네 묶음 한 줄로 */}
        <p className="gc-pnl-line" data-testid="gc-pnl-line">
          <span className="gc-strong">비용 뺀 손익</span>
          <span>현금 보유 {signedN(row("cash").pnl)}원</span>
          <span>바로 보유 {signedN(row("hold").pnl)}원</span>
          <span>
            분할 후 보유 A {signedN(row("a_split").pnl)}원 / B {signedN(row("b_split").pnl)}원
          </span>
          <span>
            사팔 A {signedN(row("a_grid").pnl)}원 / B {signedN(row("b_grid").pnl)}원
          </span>
        </p>
        <div className="gp-tw">
          <table className="gp-table" data-testid="gc-rows-full">
            <thead>
              <tr>
                <th>방식</th>
                <th className="n">끝 계좌 총액</th>
                <th className="n">비용 뺀 손익</th>
                <th className="n">최대낙폭</th>
                <th>회복</th>
                <th className="n">남은 현금</th>
                <th className="n">평균 투자 비중</th>
                <th className="n">원금 아래 최장</th>
                <th>매매</th>
              </tr>
            </thead>
            <tbody>
              {ROW_ORDER.map((k) => (
                <tr key={k} data-testid={`gc-full-${k}`}>
                  <td>{ROW_LABEL[k]}</td>
                  <td className="n">{wonN(row(k).final_total)}</td>
                  <td className={`n ${signClass(num(row(k).pnl))}`}>
                    {signedN(row(k).pnl)}({pctSigned(row(k).ret)})
                  </td>
                  <td className="n">{ddText(row(k), k)}</td>
                  <td className="gp-wrap">{recoveryText(row(k), k)}</td>
                  <td className="n">{wonN(row(k).end_cash)}</td>
                  <td className="n">{share(row(k).avg_holding)}</td>
                  <td className="n">{row(k).underwater_max}일</td>
                  <td className="gp-wrap">{tradesText(row(k), k)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="gp-tw">
          <table className="gp-table" data-testid="gc-split-diff">
            <thead>
              <tr>
                <th>바로 보유와의 차이를 나눠 보기</th>
                <th className="n">A</th>
                <th className="n">B</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>
                  바로 샀을 때와 나눠 샀을 때의 차이
                  <div className="tc-small gc-note">분할 후 보유가 바로 보유보다 얼마 더 남았는지</div>
                </td>
                <td className={`n ${signClass(num(r.diffs["a_split-hold"]))}`}>{signedN(r.diffs["a_split-hold"])}원</td>
                <td className={`n ${signClass(num(r.diffs["b_split-hold"]))}`}>{signedN(r.diffs["b_split-hold"])}원</td>
              </tr>
              <tr>
                <td>
                  나눠 산 뒤 계속 보유했을 때와 사팔했을 때의 차이
                  <div className="tc-small gc-note">사팔이 같은 설정의 분할 후 보유보다 얼마 더 남았는지</div>
                </td>
                <td className={`n ${signClass(num(r.diffs["a_grid-a_split"]))}`}>{signedN(r.diffs["a_grid-a_split"])}원</td>
                <td className={`n ${signClass(num(r.diffs["b_grid-b_split"]))}`}>{signedN(r.diffs["b_grid-b_split"])}원</td>
              </tr>
              <tr>
                <td>사팔 평균 투자 비중(바로 보유 {share(row("hold").avg_holding)})</td>
                <td className="n">{share(row("a_grid").avg_holding)}</td>
                <td className="n">{share(row("b_grid").avg_holding)}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <ul className="gc-bullets tc-small">
          <li>
            두 차이를 더하면 바로 보유 대비 차이 · A {signedN(sumA)}원 · B {signedN(sumB)}원
          </li>
          <li>{"'바로 샀을 때와 나눠 샀을 때의 차이'에는 매수 시점과 투자한 금액의 차이가 함께 들어 있음"}</li>
          <li>
            사팔 − 같은 분할(원금 대비) · A {pp(r.diffs["a_grid-a_split"], r.budget)} · B {pp(r.diffs["b_grid-b_split"], r.budget)}
          </li>
          <li>A 사팔 − B 사팔 · {signedN(r.diffs["a_grid-b_grid"])}원</li>
          <li>
            확정 이익 / 남은 보유 손익 · A 사팔 {signedN(row("a_grid").realized)} / {signedN(row("a_grid").unrealized)}원 · B 사팔 {signedN(row("b_grid").realized)} /{" "}
            {signedN(row("b_grid").unrealized)}원
          </li>
          <li>
            모든 회차가 찬 날 · A 분할 {row("a_split").full_days ?? 0}일 · A 사팔 {row("a_grid").full_days ?? 0}일 · B 분할 {row("b_split").full_days ?? 0}일 · B 사팔{" "}
            {row("b_grid").full_days ?? 0}일
          </li>
          <li>A: {settingText(cmp.a)}</li>
          <li>B: {settingText(cmp.b)}</li>
          <li>
            기준 {mdShort(cmp.base_day)} 종가 {wonN(r.base_close)}원
          </li>
        </ul>
        {r.flips.length ? (
          <div className="gc-flip" data-testid="gc-flips-all">
            <b>체결 가정에 따라 결과가 바뀜</b>
            <ul className="gc-bullets">
              {r.flips.map((f) => (
                <li key={`${f.kind}-${f.key}-${f.variant}`}>{flipLine(f)}</li>
              ))}
              <li className="tc-muted">그 밖의 비교 방향은 같음 · 순서를 모르는 날 {unk}일</li>
            </ul>
          </div>
        ) : (
          <p className="tc-small" data-testid="gc-noflip">
            체결 가정을 바꿔도 네 방식의 손익 부호 · 비교 방향이 같음 · 순서를 모르는 날 {unk}일
          </p>
        )}
        <CompareDetails cmp={cmp} copy={p.copy} />
      </details>
    </section>
  );
}
