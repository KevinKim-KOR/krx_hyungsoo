"use client";

// POC7-17(PLAN V2 §0 C5 · C9 · C10 · 목업 V2 A ~ D) — 일봉 재생 결과.
// 순서 = 결론(전체 · 이유 · 계속 보유 비교 · 기준일 · 원금 · 일봉 모의) → 네 칸 → 다음 가격 → 단계표 → 흐름 · 체결 · 순서 미확인(접힘).
import type { GridReplay } from "@/lib/api/gridPaper";
import {
  KIND_LABEL,
  MARK_TEXT,
  STATUS_LABEL,
  conclusion,
  fillWhen,
  heldLine,
  holdCompare,
  md,
  mdHmKst,
  noteText,
  openLabel,
  reason,
  roomLine,
  sideLabel,
  signClass,
  signedWon,
  stopLine,
  won,
} from "@/lib/gridPaperText";

export default function GridResult({ r }: { r: GridReplay }) {
  const s = r.summary;
  const why = reason(r);
  const unknown = r.notes.filter((n) => n.kind === "unknown_order");
  const others = r.notes.filter((n) => n.kind !== "unknown_order");
  return (
    <div className="gp-result" data-testid="gp-result">
      <section className="tc-card gp-card" aria-label="결론">
        <p className={`gp-conclusion ${s ? signClass(s.total) : r.status === "hold" ? "tc-warn" : ""}`} data-testid="gp-conclusion">
          {conclusion(r)}
        </p>
        {why ? <p className="gp-line">{why}</p> : null}
        {s ? <p className="gp-line" data-testid="gp-hold-compare">{holdCompare(s)}</p> : null}
        <p className="gp-tags">
          <span className="gp-tag gp-tag-mock">{r.basis}</span>
          <span className="gp-tag">{KIND_LABEL[r.kind]}{r.kind === "case" ? ` · ${r.title}` : ""}</span>
          <span className="gp-tag">{STATUS_LABEL[r.status]}</span>
          {r.unknown_count > 0 ? <span className="gp-tag gp-tag-warn">체결 순서 미확인 {r.unknown_count}건</span> : null}
        </p>
        <p className="tc-muted tc-small" data-testid="gp-base">
          기준일 {md(r.base.date)} · 기준가 {won(r.base.price)}원({r.base.kind}) · 원금 {won(r.plan.budget)}원 · 간격 {r.plan.step_pct}% ·{" "}
          {r.plan.levels}단계 · 편도 0.2% · 시세 {r.data.label}
          {r.data.fetched_at ? ` · 받은 시각 ${mdHmKst(r.data.fetched_at)}` : ""}
          {r.kind === "forward" && r.confirmed_at ? ` · 계획 저장 ${mdHmKst(r.confirmed_at)}` : ""}
        </p>
        {s || r.status !== "hold" ? (
          <p className={r.stop.kind === "hold" ? "tc-warn tc-small" : "tc-muted tc-small"} data-testid="gp-stop">
            {stopLine(r)}
          </p>
        ) : null}
      </section>

      {s ? (
        <div className="gp-cells" data-testid="gp-cells">
          <div className="gp-cell">
            <div className="gp-k">팔아서 확정한 이익</div>
            <div className={`gp-v ${signClass(s.realized)}`}>{signedWon(s.realized)}원</div>
            <div className="gp-s">{s.sells}번 매도</div>
          </div>
          <div className="gp-cell">
            <div className="gp-k">남은 보유 평가손익</div>
            <div className={`gp-v ${signClass(s.unrealized)}`}>{signedWon(s.unrealized)}원</div>
            <div className="gp-s">{heldLine(r)}</div>
          </div>
          <div className="gp-cell">
            <div className="gp-k">전체 모의손익</div>
            <div className={`gp-v ${signClass(s.total)}`}>{signedWon(s.total)}원</div>
            <div className="gp-s">현금 + 보유 평가액 − 원금</div>
          </div>
          <div className="gp-cell">
            <div className="gp-k">추가 매수 여력</div>
            <div className="gp-v">{roomLine(s).main}</div>
            <div className="gp-s">{roomLine(s).sub}</div>
          </div>
        </div>
      ) : null}

      <NextPrices r={r} />
      <LevelTable r={r} />

      {r.days.length ? (
        <details className="tc-card gp-card" data-testid="gp-flow">
          <summary>흐름 — {r.days.length}거래일 · 날짜별 손익</summary>
          <MarkLines r={r} />
          <div className="gp-tw">
            <table className="gp-table">
              <thead>
                <tr>
                  <th>날짜</th>
                  <th className="n">시가</th>
                  <th className="n">고가</th>
                  <th className="n">저가</th>
                  <th className="n">종가</th>
                  <th className="n">보유 단계</th>
                  <th className="n">확정 이익</th>
                  <th className="n">남은 보유 평가</th>
                  <th className="n">전체</th>
                  <th className="n">계속 보유</th>
                  <th>표시</th>
                </tr>
              </thead>
              <tbody>
                {r.days.map((d) => (
                  <tr key={d.day}>
                    <td>{md(d.day)}</td>
                    <td className="n">{won(d.open)}</td>
                    <td className="n">{won(d.high)}</td>
                    <td className="n">{won(d.low)}</td>
                    <td className="n">{won(d.close)}</td>
                    <td className="n">{d.held === r.plan.levels ? `${d.held} · 모두 보유` : d.held}</td>
                    <td className={`n ${signClass(d.realized)}`}>{signedWon(d.realized)}</td>
                    <td className={`n ${signClass(d.unrealized)}`}>{signedWon(d.unrealized)}</td>
                    <td className={`n ${signClass(d.total)}`}>{signedWon(d.total)}</td>
                    <td className={`n ${signClass(d.hold_total)}`}>{signedWon(d.hold_total)}</td>
                    <td className="gp-wrap">{d.marks.map((m) => MARK_TEXT[m] ?? m).join(" · ")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      ) : null}

      {r.fills.length ? (
        <details className="tc-card gp-card" data-testid="gp-fills">
          <summary>모의 체결 {r.fills.length}건 — 계획 가격과 모의 체결 가격</summary>
          <div className="gp-tw">
            <table className="gp-table">
              <thead>
                <tr>
                  <th>날짜</th>
                  <th className="n">차수</th>
                  <th>구분</th>
                  <th>주문 · 체결</th>
                  <th className="n">계획 가격</th>
                  <th className="n">모의 체결 가격</th>
                  <th className="n">수량</th>
                  <th className="n">금액(비용 반영)</th>
                  <th className="n">확정 이익</th>
                </tr>
              </thead>
              <tbody>
                {r.fills.map((f, i) => (
                  <tr key={`${f.day}-${f.k}-${i}`}>
                    <td>{md(f.day)}</td>
                    <td className="n">{f.k}</td>
                    <td>{sideLabel(f.side)}</td>
                    <td>{fillWhen(f)}</td>
                    <td className="n">{won(f.plan_px)}</td>
                    <td className="n">{won(f.px)}</td>
                    <td className="n">{f.qty}</td>
                    <td className="n">{won(f.amount)}</td>
                    <td className={`n ${signClass(f.realized)}`}>{f.realized === null ? "" : signedWon(f.realized)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      ) : null}

      {unknown.length || others.length ? (
        <details className="tc-card gp-card" data-testid="gp-notes">
          <summary>
            {unknown.length ? `체결 순서 미확인 ${r.unknown_count}건` : ""}
            {unknown.length && others.length ? " · " : ""}
            {others.length ? `가격 도달 등 ${others.length}건` : ""}
          </summary>
          <p className="tc-muted tc-small">
            일봉에는 하루 안의 순서가 없습니다. 같은 날 반대 가격도 지난 주문은 그날 반영하지 않고 다음 거래일부터 적용합니다(일봉 모의 가정).
          </p>
          <ul className="gp-list">
            {[...unknown, ...others].map((n, i) => (
              <li key={`${n.day}-${n.k}-${n.kind}-${i}`}>{noteText(n)}</li>
            ))}
          </ul>
        </details>
      ) : null}
    </div>
  );
}

function MarkLines({ r }: { r: GridReplay }) {
  const a = r.marks.realized_plus_total_minus;
  const b = r.marks.full_then_down;
  return (
    <ul className="gp-list" data-testid="gp-marks">
      <li>
        팔아서 확정한 이익은 플러스인데 전체는 마이너스인 날: {a.length ? a.map(md).join(" · ") : "없음"}
      </li>
      <li>
        모든 단계를 보유한 채 마지막 매수 가격({won(r.plan.lines[r.plan.lines.length - 1]?.buy)}원) 아래로 내린 날:{" "}
        {b.length ? b.map(md).join(" · ") : "없음"}
      </li>
    </ul>
  );
}

function NextPrices({ r }: { r: GridReplay }) {
  const sell = [...r.next.sell].sort((x, y) => x.price - y.price)[0];
  const buys = [...r.next.buy].sort((x, y) => y.price - x.price);
  const first = buys[0];
  const ended = r.stop.kind === "end";
  const t = (k: number) => r.tranches.find((x) => x.k === k);
  return (
    <section className="tc-card gp-card" aria-label="다음 가격" data-testid="gp-next">
      <h2 className="gp-h2">다음 가격</h2>
      {r.next.observed ? (
        <p className="tc-muted tc-small">
          관찰: {md(r.next.observed.day)} 종가 {won(r.next.observed.close)}원
          {r.next.observed.fetched_at ? ` · 받은 시각 ${mdHmKst(r.next.observed.fetched_at)}` : ""}
          {ended ? " · 이 결과는 끝 날짜에서 멈춤" : ""}
        </p>
      ) : null}
      <ul className="gp-list">
        <li>
          가장 가까운 매도:{" "}
          {sell
            ? `${sell.k}차 ${won(sell.price)}원(${md(t(sell.k)?.bought_day)} ${won(t(sell.k)?.px)}원에 산 ${sell.qty}주)`
            : "보유 없음"}
        </li>
        <li>
          가장 가까운 매수:{" "}
          {first ? `${first.k}차 ${won(first.price)}원${first.above_close ? " — 지금 가격보다 위" : ""}` : "빈 단계 없음(추가 매수 한도 도달)"}
        </li>
        {buys.length > 1 ? (
          <li>그 아래 매수: {buys.slice(1).map((b) => `${b.k}차 ${won(b.price)}원`).join(" · ")}</li>
        ) : null}
        {!ended && r.stop.kind !== "hold" ? (
          <li data-testid="gp-next-open">
            다음 시가 {openLabel(r.next.next_open)} — 가격 조건 충족 시 모의 체결
          </li>
        ) : null}
      </ul>
    </section>
  );
}

function LevelTable({ r }: { r: GridReplay }) {
  const s = r.summary;
  return (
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
              <th>지금</th>
              <th className="n">판 횟수 · 확정 이익</th>
              <th className="n">평가손익</th>
            </tr>
          </thead>
          <tbody>
            {r.tranches.map((t) => (
              <tr key={t.k}>
                <td className="n">{t.k}</td>
                <td className="n">{won(t.buy)}</td>
                <td className="n">{won(t.sell)}</td>
                <td className="n">{t.qty}</td>
                <td className="n">{won(t.need)}</td>
                <td>{t.held ? `보유(${md(t.bought_day)} ${won(t.px)}원)` : "비어 있음"}</td>
                <td className={`n ${signClass(t.realized)}`}>
                  {t.trips} · {signedWon(t.realized)}
                </td>
                <td className={`n ${signClass(t.unrealized)}`}>{t.unrealized === null ? "—" : signedWon(t.unrealized)}</td>
              </tr>
            ))}
            <tr className="gp-total">
              <td>합계</td>
              <td />
              <td />
              <td />
              <td className="n">{won(r.plan.need_total)}</td>
              <td>보유 {s ? s.held : 0}</td>
              <td className={`n ${signClass(s?.realized)}`}>
                {s ? `${s.sells} · ${signedWon(s.realized)}` : "0 · 0"}
              </td>
              <td className={`n ${signClass(s?.unrealized)}`}>{s ? signedWon(s.unrealized) : "—"}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p className="tc-muted tc-small">차수별 금액을 원 단위로 반올림해 더하면 합계와 1원쯤 다를 수 있습니다(합계는 계좌 기준).</p>
    </section>
  );
}
