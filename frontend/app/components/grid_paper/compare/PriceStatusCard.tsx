"use client";

// POC8-09(PLAN V1 §7 · 목업 V1) — 가격 근거 상태 칸(맨 위): 정상 · 기다림 · 확인 필요 · 보류 · 받기 실패.
// 순서 = 결론 → 멈춘 이유(다른 값 두 개를 크게) → 할 일 → 세부 → 버튼(형수님 실화면 의견 2026-12-26).
// 상세(접힘) = 날짜별 네 가격 · 출처 · 직전 종가 확인 · 거래소 공식 종가 · 근거 번호. 값 판정은 서버가 끝낸 것을 그대로 보인다.
import { Fragment } from "react";
import type { CmpState } from "@/lib/api/gridCompare";
import { md, mdHmKst } from "@/lib/gridCompareText";
import { canSave, pastText, plainDays, priceText, rowCheck, rowOfficial, rowPrice, rowSource } from "@/lib/gridPriceText";

export default function PriceStatusCard({ st, onGotoEvidence }: { st: CmpState; onGotoEvidence: () => void }) {
  const p = st.price;
  if (!p) return null; // 이 칸이 없는 앞 판 서버
  const t = priceText(p, st.forward);
  const past = pastText(p);
  const ev = p.evidence;
  return (
    <section className="tc-card gp-card" aria-label="가격 근거 상태" data-testid="gc-price">
      <p className={`gp-conclusion${t.warn ? " tc-warn" : ""}`}>
        <b data-testid="gc-price-title">{t.title}</b>
      </p>
      {t.cause ? (
        <div className="gc-cause" data-testid="gc-price-cause">
          <p className="gc-cause-head">
            <span>멈춘 이유</span>
            <b data-testid="gc-price-cause-head">{t.cause.head}</b>
          </p>
          {t.cause.cells.length ? (
            <div className="gc-cause-vs">
              {t.cause.cells.map((c, i) => (
                <Fragment key={i}>
                  {i ? <i aria-label="서로 다름">≠</i> : null}
                  <div className="gc-cause-cell" data-testid="gc-price-cell">
                    <span>{c.label}</span>
                    {c.values.map((v) => (
                      <b key={v}>{v}</b>
                    ))}
                    {c.hint ? <small>{c.hint}</small> : null}
                  </div>
                </Fragment>
              ))}
            </div>
          ) : null}
          {t.cause.mean.length ? (
            <ul className="gc-bullets" data-testid="gc-price-mean">
              {t.cause.mean.map((x) => (
                <li key={x}>{x}</li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}
      {t.todo ? (
        <p className="gc-todo">
          <span>할 일</span>
          <b data-testid="gc-price-todo">{t.todo}</b>
        </p>
      ) : null}
      {t.lines.length || past ? (
        <ul className="gc-bullets" data-testid="gc-price-lines">
          {t.lines.map((x) => (
            <li key={x}>{x}</li>
          ))}
          {past ? (
            <li data-testid="gc-price-past">
              {past.head}
              <ul className="gc-bullets">
                {past.items.map((x) => (
                  <li key={x}>{x}</li>
                ))}
              </ul>
            </li>
          ) : null}
        </ul>
      ) : null}
      {canSave(p) ? (
        <div className="wr-actions">
          <button type="button" className="wb-btn btn-md" onClick={onGotoEvidence} data-testid="gc-price-save">
            가격 근거 저장
          </button>
        </div>
      ) : null}
      {p.rows.length ? (
        <details className="dd-detail" data-testid="gc-price-detail">
          <summary>날짜별 네 가격 · 출처 보기</summary>
          <div className="gp-tw">
            <table className="gp-table">
              <thead>
                <tr>
                  <th>날짜</th>
                  <th className="n">시가</th>
                  <th className="n">고가</th>
                  <th className="n">저가</th>
                  <th className="n">종가</th>
                  <th>출처</th>
                  <th>직전 종가 확인</th>
                  <th className="n">거래소 공식 종가</th>
                </tr>
              </thead>
              <tbody>
                {p.rows.map((r) => {
                  const c = rowCheck(r);
                  return (
                    <tr key={r.day}>
                      <td>{md(r.day)}</td>
                      {[0, 1, 2, 3].map((i) => (
                        <td key={i} className="n">
                          {rowPrice(r, i)}
                        </td>
                      ))}
                      <td className="gp-wrap">{rowSource(r)}</td>
                      <td className={`gp-wrap${c.warn ? " tc-warn" : ""}`}>
                        {c.text}
                        {c.note ? <small className="gc-row-note">{c.note}</small> : null}
                      </td>
                      <td className="n">{rowOfficial(r)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <ul className="gc-bullets tc-small tc-muted">
            <li>키움 원가격(OCI) · 분배락으로 고쳐 쓰지 않은 값 · 마감 다음 날 아침 받음</li>
            <li>직접 확인 · 증권사 시세와 대조해 이 기기에 저장한 날</li>
            {p.reason ? <li>받기 기록 · {plainDays(p.reason)}</li> : null}
            {ev.id ? (
              <li>
                근거 번호 {ev.id.slice(0, 12)} · OCI 보관 {mdHmKst(ev.made_at)}
                {ev.received_at ? ` · 이 기기가 받은 시각 ${mdHmKst(ev.received_at)}` : ""}
              </li>
            ) : null}
          </ul>
        </details>
      ) : null}
    </section>
  );
}
