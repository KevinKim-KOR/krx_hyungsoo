"use client";

// POC7-17(PLAN V2 §0 C7 · 판정 Q8) — 가격 근거가 필요한 날짜를 같은 화면에서 확인해 로컬 연구 기록으로 남긴다.
// - 표 = 지금 자료판의 시가 · 고가 · 저가 · 종가 · 받은 시각. 출처를 적고 두 칸(가격 대조 · 분배락 확인)을 확인해야 저장.
// - 분배락이 있던 날은 표에서 표시(그날부터 그 계획의 평가는 보류).
// - 저장 묶음 = 서버가 한 번에 받는 단위(이어진 거래일 · 같은 출처 · 같은 자료판 · 상한 일수 이하). 묶음마다 카드 하나.
// - 부르는 쪽은 카드 key 를 groupKey(행 값 · 받은 시각 · 자료판)로 준다 — 값이 바뀌면 출처 · 두 확인 칸이 비워진다.
import { useState } from "react";
import type { GridNeededRow } from "@/lib/api/gridPaper";
import { md, mdHmKst, won } from "@/lib/gridPaperText";

// why = 확인할 이유(POC8-09 · 키움 원가격이 있는데 자동으로 정하지 못한 날 · 분배락 여부를 말하는 근거가 있는 날만) — 한 줄에 하나
export type NeedRow = GridNeededRow & { batch: string | null; why?: string };

export type EvidenceSave = { rows: NeedRow[]; batch: string | null; source: string; ex_dates: string[]; confirm_price: boolean; confirm_ex: boolean };

export function evidenceGroups(rows: NeedRow[], max: number): NeedRow[][] {
  const out: NeedRow[][] = [];
  for (const r of rows) {
    const g = out[out.length - 1];
    const prev = g?.[g.length - 1];
    if (g && prev && prev.next_day === r.day && prev.source === r.source && prev.batch === r.batch && g.length < max) g.push(r);
    else out.push([r]);
  }
  return out;
}

export const groupKey = (g: NeedRow[]): string =>
  g.map((r) => [r.day, r.open, r.high, r.low, r.close, r.fetched_at, r.source, r.batch].join("|")).join(",");

interface Props {
  rows: NeedRow[];
  part: { i: number; n: number };
  busy: boolean;
  locked: string | null;
  onSave: (v: EvidenceSave) => void;
}

export default function GridEvidencePanel({ rows, part, busy, locked, onSave }: Props) {
  const [source, setSource] = useState("");
  const [ex, setEx] = useState<string[]>([]);
  const [okPrice, setOkPrice] = useState(false);
  const [okEx, setOkEx] = useState(false);
  if (!rows.length) return null;
  const whys = rows.some((r) => r.why);
  const toggle = (d: string) => setEx((xs) => (xs.includes(d) ? xs.filter((x) => x !== d) : [...xs, d]));
  // 버튼이 꺼진 이유(AC5 2차) — 갱신 중 · 저장 중이 아닐 때 아직 비어 있는 것만 버튼 옆에
  const missing = [!source.trim() ? "대조한 출처 적기" : null, !okPrice ? "'네 값이 같습니다' 확인" : null, !okEx ? "분배락 확인" : null].filter(
    (x): x is string => x !== null,
  );
  return (
    <section className="tc-card gp-card gp-evidence" aria-label="가격 근거" data-testid="gp-evidence">
      <h2 className="gp-h2">
        가격 근거가 필요한 날짜{part.n > 1 ? ` · 묶음 ${part.i}/${part.n} ·` : ""} {rows.length}일
      </h2>
      {part.i === 1 ? (
        <p className="gp-line">
          이 날짜의 값이 실제 가격(분배락으로 고쳐 쓰이지 않은 값)인지 확인해야 손익을 이어서 계산합니다. 증권사 앱 등의 일별 시세와 대조해 주세요.
          {part.n > 1 ? " 날짜가 이어지지 않거나 자료 출처가 달라 묶음마다 따로 확인해 저장합니다." : ""}
        </p>
      ) : null}
      <div className="gp-tw">
        <table className="gp-table">
          <thead>
            <tr>
              <th>날짜</th>
              <th className="n">시가</th>
              <th className="n">고가</th>
              <th className="n">저가</th>
              <th className="n">종가</th>
              <th>받은 시각</th>
              {whys ? <th>확인할 이유</th> : null}
              <th>분배락 있던 날</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.day}>
                <td>{md(r.day)}</td>
                <td className="n">{won(r.open)}</td>
                <td className="n">{won(r.high)}</td>
                <td className="n">{won(r.low)}</td>
                <td className="n">{won(r.close)}</td>
                <td>{mdHmKst(r.fetched_at)}</td>
                {whys ? <td className={r.why ? "tc-warn" : undefined}>{r.why ? r.why.split("\n").map((x) => <div key={x}>{x}</div>) : "—"}</td> : null}
                <td>
                  <label className="ec-check">
                    <input type="checkbox" checked={ex.includes(r.day)} onChange={() => toggle(r.day)} />
                    분배락
                  </label>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="gp-form">
        <label>
          <span>대조한 출처</span>
          <input value={source} onChange={(e) => setSource(e.target.value)} placeholder="예: 증권사 앱 일별 시세" data-testid="gp-ev-source" />
        </label>
      </div>
      <label className="ec-check">
        <input type="checkbox" checked={okPrice} onChange={(e) => setOkPrice(e.target.checked)} data-testid="gp-ev-price" />위 네 값이 출처의 일별
        시세와 같습니다
      </label>
      <label className="ec-check">
        <input type="checkbox" checked={okEx} onChange={(e) => setOkEx(e.target.checked)} data-testid="gp-ev-ex" />
        {ex.length ? `분배락은 표시한 날(${ex.map(md).join(" · ")})에만 있었습니다` : `이 날짜${rows.length > 1 ? "들" : ""}에 분배락이 없었습니다`}
      </label>
      <div className="wr-actions">
        <button
          type="button"
          className="ec-primary"
          disabled={busy || !!locked || !source.trim() || !okPrice || !okEx}
          onClick={() => onSave({ rows, batch: rows[0].batch, source: source.trim(), ex_dates: [...ex].sort(), confirm_price: okPrice, confirm_ex: okEx })}
          data-testid="gp-ev-save"
        >
          가격 근거 저장
        </button>
        {locked ? (
          <span className="tc-warn tc-small">{locked}</span>
        ) : !busy && missing.length ? (
          <span className="tc-muted tc-small" data-testid="gp-ev-missing">
            저장하려면: {missing.join(" · ")}
          </span>
        ) : null}
      </div>
    </section>
  );
}
