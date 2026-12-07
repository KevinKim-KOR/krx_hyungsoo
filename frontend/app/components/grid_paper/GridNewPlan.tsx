"use client";

// POC7-17(PLAN V2 §0 C6 · C10 AC1 · 목업 V2 E) — 저장 전 새 계획: 단계별 가격 · 수량 · 필요 자금 · 다음 가격.
// [이 계획으로 모의 시작] = 계획만 저장(새 파일 · 서버 시각) → 그 시각 뒤 첫 정규장 시가부터 적용.
import type { GridPlanView } from "@/lib/api/gridPaper";
import { md, mdHmKst, openLabel, won } from "@/lib/gridPaperText";

interface Props {
  v: GridPlanView;
  saving: boolean;
  locked: string | null;
  onStart: () => void;
}

export default function GridNewPlan({ v, saving, locked, onStart }: Props) {
  const p = v.plan;
  const first = p.lines[0];
  return (
    <div className="gp-result" data-testid="gp-newplan">
      <section className="tc-card gp-card" aria-label="새 계획">
        <p className="gp-conclusion" data-testid="gp-conclusion">
          새 계획 {p.levels}단계 · 필요 자금 {won(p.need_total)}원(모의 예산 {won(p.budget)}원)
        </p>
        <p className="gp-line">
          기준가 {won(p.base_price)}원({v.base_kind})에서 {p.step_pct}% 간격으로 1차 {won(first?.buy)}원부터 {won(p.lines[p.lines.length - 1]?.buy)}원까지 나눠
          사고, 각 차수는 한 칸 위 가격에 팝니다.
        </p>
        <p className="gp-tags">
          <span className="gp-tag gp-tag-mock">일봉 모의</span>
          <span className="gp-tag">계획만 · 저장 전</span>
        </p>
        <ul className="gp-list" data-testid="gp-next">
          {v.latest ? (
            <li>
              관찰: {md(v.latest.day)} 종가 {won(v.latest.close)}원 · 받은 시각 {mdHmKst(v.latest.fetched_at)}
            </li>
          ) : null}
          <li>
            다음 매수 가격: 1차 {won(first?.buy)}원 · 다음 매도 가격: 보유 없음
          </li>
          {v.next_open ? (
            <li data-testid="gp-next-open">
              지금 저장하면 {openLabel(v.next_open)} 시가부터 적용 — 가격 조건 충족 시 모의 체결
            </li>
          ) : null}
        </ul>
        <div className="wr-actions">
          <button type="button" className="ec-primary" onClick={onStart} disabled={saving || !!locked} data-testid="gp-start">
            {saving ? "저장하는 중..." : "이 계획으로 모의 시작"}
          </button>
          <span className={locked ? "tc-warn tc-small" : "tc-muted tc-small"}>
            {locked ?? "계획만 저장합니다(바꾸지 않음) · 실제 주문은 하지 않습니다"}
          </span>
        </div>
      </section>
      <section className="tc-card gp-card" aria-label="단계표" data-testid="gp-levels">
        <h2 className="gp-h2">단계표</h2>
        <div className="gp-tw">
          <table className="gp-table">
            <thead>
              <tr>
                <th className="n">차수</th>
                <th className="n">매수 가격</th>
                <th className="n">매도 가격</th>
                <th className="n">예정 수량</th>
                <th className="n">필요 자금</th>
              </tr>
            </thead>
            <tbody>
              {p.lines.map((ln) => (
                <tr key={ln.k}>
                  <td className="n">{ln.k}</td>
                  <td className="n">{won(ln.buy)}</td>
                  <td className="n">{won(ln.sell)}</td>
                  <td className="n">{ln.qty}</td>
                  <td className="n">{won(ln.need)}</td>
                </tr>
              ))}
              <tr className="gp-total">
                <td>합계</td>
                <td />
                <td />
                <td className="n">{p.lines.reduce((a, ln) => a + ln.qty, 0)}</td>
                <td className="n">{won(p.need_total)}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p className="tc-muted tc-small">
          차수마다 모의 예산 ÷ 단계 수({won(p.per_level)}원) 안에서 매수 비용 0.2% 를 넣어 살 수 있는 정수 주 · 매수 가격은 호가 단위 아래로 맞춤
        </p>
      </section>
    </div>
  );
}
