"use client";

// POC8-08(PLAN V1 §6-4 · 목업 E · F · 화면 간소화 Q6 §2) — 내 모의 계획 평가 + 보관한 관찰.
// - 평가 = 저장된 시작점부터 같은 규칙으로 처음부터 다시 계산(원가격 근거가 있는 날까지).
// - 판정 Q6 — 먼저 읽는 값 = 마지막 평가일 · 손익 · 남은 현금 · 보유 회차 · 다음 모의 매수 · 매도 기준가(받은 값 그대로).
//   계좌 총액 · 같은 설정 분할 · 바로 보유 · 최대낙폭 · 확정 이익 · 계획 사실 · 회차별 모의 체결은 [자세히 보기] 안.
// - [결과 보관] = 지금 보이는 평가를 관찰 1건으로 · '시작 대기'도 그대로 보관 가능.
// - 보관값(그때 본 값)과 지금 자료로 다시 계산한 값은 섞지 않고 시각과 함께 따로 보인다.
// - [설정 복사] = 이 설정으로 새 초안(새 계획 번호 · 이유 칸 · 이 계획은 그대로).
import type { CmpForwardResult, CmpPlanView } from "@/lib/api/gridCompare";
import {
  diffItemText,
  md,
  mdHmKst,
  mdShort,
  num,
  pctSigned,
  reasonText,
  settingText,
  signClass,
  signedN,
  wonN,
} from "@/lib/gridCompareText";
import { Fills } from "./CompareDetails";

interface Props {
  name: string;
  v: CmpPlanView;
  busy: boolean;
  locked: string | null;
  onReload: () => void;
  onObserve: () => void;
  onCopySetting: () => void;
  onGotoEvidence: () => void;
}

function Running({ r }: { r: CmpForwardResult }) {
  const rows = r.rows;
  const det = r.detail;
  if (!rows || !det || !r.last) return null;
  const g = rows.grid;
  const last = det.grid.days[det.grid.days.length - 1];
  const held = last?.held ?? 0;
  return (
    <ul className="gc-bullets" data-testid="gc-plan-running">
      <li className="gc-strong">
        마지막 평가일 {md(r.last)} · 손익 <span className={signClass(num(g.pnl))}>{signedN(g.pnl)}원</span>({pctSigned(g.ret)})
      </li>
      <li>
        남은 현금 {wonN(g.end_cash)}원 · 보유 {held}회차
      </li>
      {last ? (
        <li>
          {last.buy_line ? `다음 모의 매수 ${held + 1}호 ${wonN(last.buy_line)}원` : "다음 모의 매수 없음(모든 회차 보유 또는 가격 없음)"}
          {last.sell_line && held ? ` · 다음 모의 매도 ${held}호 ${wonN(last.sell_line)}원` : ""}
        </li>
      ) : null}
    </ul>
  );
}

function More({ v }: { v: CmpPlanView }) {
  const p = v.plan;
  const r = v.result;
  const g = r.rows?.grid;
  const dd = g?.drawdown;
  return (
    <details className="dd-detail" data-testid="gc-plan-more">
      <summary>자세히 보기 · 계좌 총액 · 비교 · 최대낙폭 · 계획 내용 · 회차별 모의 체결</summary>
      <ul className="gc-bullets tc-small">
        {g && r.rows && dd ? (
          <>
            <li>계좌 총액 {wonN(g.final_total)}원</li>
            <li>
              같은 설정 분할 {signedN(r.rows.split.pnl)}원 · 바로 보유 {signedN(r.rows.hold.pnl)}원 · 현금 보유 손익 0원
            </li>
            <li>
              최대낙폭 {pctSigned(dd.pct)}
              {dd.trough_day ? `(${mdShort(dd.peak_day) || "시작"} → ${mdShort(dd.trough_day)})` : ""}
              {dd.recovered_day ? ` · ${mdShort(dd.recovered_day)} 회복` : dd.trough_day ? " · 미회복" : ""}
            </li>
            <li>
              확정 이익 / 남은 손익 {signedN(g.realized)} / {signedN(g.unrealized)}원
            </li>
          </>
        ) : null}
        <li>
          첫 적용 {md(p.start_day)} 시가 · 기준 {md(p.base_day)} 종가 {wonN(p.base_close)}원 · 예산 {wonN(p.budget)}원
        </li>
        <li>
          {p.source ? `가져온 곳 · 보관한 비교의 ${p.source.side} · 비교 때 예산 ${wonN(p.source.budget)}원` : p.copied_from ? "가져온 곳 · 다른 모의 계획의 설정 복사" : "연결된 비교 · 없음"}
        </li>
        {p.source ? <li>{p.diff.length ? `비교와 다른 칸 · ${p.diff.map(diffItemText).join(" / ")}` : "비교와 다른 칸 · 없음"}</li> : null}
        {p.source ? <li>선택 이유 · {reasonText(p.reason)}</li> : null}
        {!p.source || p.diff.length ? <li>{p.source ? "변경 이유" : "설정 이유"} · {reasonText(p.change_reason)}</li> : null}
        <li className="tc-muted">{mdHmKst(p.confirmed_at)} 시작 확정 · 계획 번호 {p.request_id.slice(0, 8)}</li>
      </ul>
      {r.detail ? <Fills fills={r.detail.grid.fills} label="이 계획" testId="gc-plan-fills" /> : null}
    </details>
  );
}

function obsCells(r: CmpForwardResult | null) {
  const g = r?.rows?.grid;
  return {
    end: r?.last ? mdShort(r.last) : "평가한 날 없음",
    pnl: g ? signedN(g.pnl) : "—",
    total: g ? wonN(g.final_total) : "—",
  };
}

export default function PlanPanel({ name, v, busy, locked, onReload, onObserve, onCopySetting, onGotoEvidence }: Props) {
  const p = v.plan;
  const r = v.result;
  const side = p.source?.side ?? "";
  return (
    <section className="tc-card gp-card" aria-label="내 모의 계획" data-testid="gc-plan">
      <div className="gc-setting-head">
        <h2 className="gp-h2">내 모의 계획 · {name}</h2>
        <span className="gp-tag gp-tag-mock">개인 모의</span>
        <span className="tc-small" data-testid="gc-plan-setting">
          {settingText(p.setting)}
          {side ? ` · 비교 ${side}에서` : ""}
        </span>
      </div>
      {v.waiting ? (
        <ul className="gc-bullets" data-testid="gc-plan-waiting">
          <li className="gc-strong">{v.waiting_text}</li>
          <li>
            아직 평가한 날 없음 · {md(p.start_day)} {mdHmKst(p.start_open_at).split(" ")[1]} 시가부터
          </li>
          <li>
            가상 예산 {wonN(p.budget)}원 · 아직 모의 매수 없음
          </li>
          <li className="tc-muted">[결과 보관]은 &apos;시작 대기&apos; 그대로 보관 가능</li>
        </ul>
      ) : (
        <Running r={r} />
      )}
      {v.stop ? (
        <ul className="gc-bullets tc-small" data-testid="gc-plan-stop">
          <li className="gc-strong">{r.last ? `평가 멈춤 · 마지막 평가일 ${mdShort(r.last)}` : "아직 평가한 날 없음"}</li>
          <li>{v.stop}</li>
          {v.stop_kind === "need" ? (
            <li>
              <button type="button" className="gc-link" onClick={onGotoEvidence}>
                가격 근거 저장
              </button>{" "}
              뒤 같은 시작점에서 다시 계산
            </li>
          ) : null}
        </ul>
      ) : null}
      <div className="wr-actions gc-acts">
        <button type="button" className="wb-btn" onClick={onReload} disabled={busy} data-testid="gc-plan-reload">
          다시 읽기
        </button>
        <span className="gc-btn-wrap">
          <button type="button" className="ec-primary" onClick={onObserve} disabled={busy || !!locked} data-testid="gc-observe">
            결과 보관
          </button>
          <span className="tc-small tc-muted">지금 보이는 평가를 관찰 기록으로 저장</span>
        </span>
        <span className="gc-btn-wrap">
          <button type="button" className="wb-btn" onClick={onCopySetting} disabled={busy} data-testid="gc-copy-setting">
            설정 복사
          </button>
          <span className="tc-small tc-muted">이 설정으로 새 모의 초안 · 이 계획은 그대로</span>
        </span>
        {locked ? <span className="tc-warn tc-small">{locked}</span> : null}
      </div>
      <More v={v} />
      <details className="dd-detail" data-testid="gc-observations">
        <summary>보관한 관찰 {v.observations.length}개</summary>
        {v.observations.length ? (
          <div className="gp-tw">
            <table className="gp-table">
              <thead>
                <tr>
                  <th>구분</th>
                  <th>시각</th>
                  <th>평가 끝 날</th>
                  <th className="n">손익</th>
                  <th className="n">계좌 총액</th>
                </tr>
              </thead>
              <tbody>
                {v.observations.flatMap((o) => {
                  const a = obsCells(o.stored);
                  const b = obsCells(o.again);
                  return [
                    <tr key={`${o.request_id}-s`}>
                      <td>보관값(그때 본 값)</td>
                      <td>{mdHmKst(o.saved_at)} 보관</td>
                      <td>{a.end}</td>
                      <td className="n">{a.pnl}</td>
                      <td className="n">{a.total}</td>
                    </tr>,
                    <tr key={`${o.request_id}-a`}>
                      <td>지금 자료로 다시 계산(같은 평가 끝 날까지)</td>
                      <td>{mdHmKst(o.again_at)} 별도 계산</td>
                      {o.again || !o.end_day ? (
                        <>
                          <td>{o.end_day ? b.end : "평가한 날 없음"}</td>
                          <td className="n">{o.end_day ? b.pnl : "—"}</td>
                          <td className="n">{o.end_day ? b.total : "—"}</td>
                        </>
                      ) : (
                        <td colSpan={3} className="tc-warn gp-wrap">
                          지금 다시 계산 보류 · {o.again_why}
                        </td>
                      )}
                    </tr>,
                  ];
                })}
              </tbody>
            </table>
            <p className="tc-small tc-muted">두 값은 섞지 않고 시각과 함께 따로 보임 · 시세가 바뀌어도 보관값은 그대로</p>
          </div>
        ) : (
          <p className="tc-small tc-muted">아직 보관한 관찰이 없습니다</p>
        )}
        {v.unread.length ? <p className="tc-warn tc-small">읽지 못한 관찰 기록 {v.unread.length}개 · 그 기록은 쓰지 않음</p> : null}
      </details>
    </section>
  );
}
