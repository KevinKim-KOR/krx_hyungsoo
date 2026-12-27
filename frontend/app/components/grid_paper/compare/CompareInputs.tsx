"use client";

// POC8-08(PLAN V1 §6-1 · 목업 B · 판정 Q1 · Q3) — 지난 기간 비교 입력.
// - 공통 조건(종목 · 첫 평가일 · 끝 거래일 · 공통 예산 · 비용) + A · B 두 설정.
// - 처음엔 예산 · 매매 간격 · 최대 보유 회차 빈칸 · 첫 매수 크기 1배 · 첫 매수 시점은 꼭 고름(미리 고르지 않음).
// - 판정 Q6 — 칸 이름은 쉬운 말 · 매매 간격은 추가 매수와 반등 매도에 모두 쓴다고 칸 가까이 한 줄 · 첫 매수 크기는 배정액과 함께.
// - 확인 가능한 기간 = 서버 가격판의 연속 구간(7월 이후 표 · 그 앞은 펼쳐 보기) · 근거 필요 날짜.
// - 칸 오류는 서버가 칸마다 준 이유를 칸 옆에 보인다(계산하지 않음).
import type { CmpSegment, CmpSettingInput, CmpState, CmpSteps } from "@/lib/api/gridCompare";
import { ENTRY_TEXT, allocLine, allocPreview, mdShort, range, wonN } from "@/lib/gridCompareText";
import { SAVE_HINT, saveWay } from "@/lib/gridPriceText";

export const EMPTY_SETTING: CmpSettingInput = { gap_pct: "", levels: "", first_weight: "1", entry: "" };

const RECENT_FROM = "2026-07-01";
const EVIDENCE_FROM = "2026-10-29"; // 가격 근거로 확인하는 첫 날(그 앞은 고정 원천)

interface FieldsProps {
  title: string;
  sub?: string;
  prefix: string;
  value: CmpSettingInput;
  errors: Record<string, string>;
  onChange: (v: CmpSettingInput) => void;
  budget: string;
  extra?: React.ReactNode;
}

export function SettingFields({ title, sub, prefix, value, errors, onChange, budget, extra }: FieldsProps) {
  const set = (k: keyof CmpSettingInput, v: string) => onChange({ ...value, [k]: v });
  const err = (k: string) => errors[`${prefix}${k}`];
  return (
    <div className="gc-setting" data-testid={`gc-setting-${prefix || "fwd"}`}>
      <div className="gc-setting-head">
        <h3 className="gp-h2">{title}</h3>
        {sub ? <span className="tc-muted tc-small">{sub}</span> : null}
        {extra}
      </div>
      <div className="gp-form">
        <label>
          <span>매매 간격(%)</span>
          <input inputMode="decimal" value={value.gap_pct} onChange={(e) => set("gap_pct", e.target.value)} data-testid={`gc-${prefix}gap`} />
          {err("gap_pct") ? <em className="gc-err">{err("gap_pct")}</em> : null}
        </label>
        <label>
          <span>최대 보유 회차</span>
          <input inputMode="numeric" value={value.levels} onChange={(e) => set("levels", e.target.value)} data-testid={`gc-${prefix}levels`} />
          {err("levels") ? <em className="gc-err">{err("levels")}</em> : null}
        </label>
        <label>
          <span>첫 매수 크기(배)</span>
          <input inputMode="decimal" value={value.first_weight} onChange={(e) => set("first_weight", e.target.value)} data-testid={`gc-${prefix}weight`} />
          {err("first_weight") ? <em className="gc-err">{err("first_weight")}</em> : null}
        </label>
      </div>
      <p className="tc-small tc-muted" data-testid={`gc-${prefix}gap-note`}>
        매매 간격은 더 살 때(값이 내림)와 팔 때(값이 오름) 모두 씁니다
      </p>
      <div className="gc-radios" role="radiogroup" aria-label={`${title} 첫 매수 시점`}>
        <span className="gp-sub">첫 매수 시점</span>
        {(["open", "dip"] as const).map((e) => (
          <label key={e} className="ec-check">
            <input type="radio" name={`gc-${prefix}entry`} checked={value.entry === e} onChange={() => set("entry", e)} data-testid={`gc-${prefix}entry-${e}`} />
            {ENTRY_TEXT[e]}
          </label>
        ))}
        {err("entry") ? <em className="gc-err">{err("entry")}</em> : null}
      </div>
      <AllocNote budget={budget} value={value} testId={`gc-${prefix}alloc`} />
    </div>
  );
}

function AllocNote({ budget, value, testId }: { budget: string; value: CmpSettingInput; testId: string }) {
  const a = allocPreview(budget, value);
  return (
    <p className={`tc-small gc-alloc${a ? "" : " tc-muted"}`} data-testid={testId}>
      {a ? `회차별 배정 · 첫 매수 ${value.first_weight.trim()}배 → ${allocLine(a)}` : "예산 · 최대 보유 회차 · 첫 매수 크기를 넣으면 회차별 배정액이 보입니다"}
    </p>
  );
}

export function StepsTable({ label, s }: { label: string; s: CmpSteps }) {
  if (s.input_error) return <p className="tc-warn tc-small">{label} 단계표 — {s.input_error}</p>;
  if (s.blocked) return <p className="tc-warn tc-small">{label} 단계표를 만들 수 없음 — {s.blocked}</p>;
  if (!s.rows) return null;
  return (
    <div className="gp-tw" data-testid={`gc-steps-${label}`}>
      <p className="tc-small">
        {label} 예상 단계표 — 1호는 기준가 {wonN(s.base_close)}원({mdShort(s.base_day)} 종가)으로 계산 · 2호부터는 바로 위 회차 체결가 기준 · 실제 가격은 체결가를 따라 달라짐
      </p>
      <table className="gp-table">
        <thead>
          <tr>
            <th>회차</th>
            <th className="n">배정액</th>
            <th className="n">예상 매수가</th>
            <th className="n">그 회차 매도가</th>
            <th className="n">수량</th>
            <th className="n">필요 금액(비용 포함)</th>
            <th>메모</th>
          </tr>
        </thead>
        <tbody>
          {s.rows.map((r) => (
            <tr key={r.k}>
              <td>{r.k}호</td>
              <td className="n">{wonN(r.alloc)}</td>
              <td className="n">{wonN(r.buy)}</td>
              <td className="n">{wonN(r.sell)}</td>
              <td className="n">{r.qty}</td>
              <td className="n">{wonN(r.need)}</td>
              <td>{r.state}</td>
            </tr>
          ))}
          <tr className="gp-total">
            <td>합</td>
            <td className="n">{wonN((s.allocations ?? []).reduce((x, y) => x + y, 0))}</td>
            <td />
            <td />
            <td />
            <td className="n">{wonN(s.need_total)}</td>
            <td />
          </tr>
        </tbody>
      </table>
    </div>
  );
}

function segmentNote(seg: CmpSegment, st: CmpState): string {
  if (!seg.kiwoom) return "";
  return `${range(st.kiwoom.from, st.kiwoom.through)} ${st.kiwoom.text}`;
}

export function segmentOf(st: CmpState | null, first: string, last: string): CmpSegment | null {
  if (!st || !first || !last) return null;
  return st.segments.find((s) => s.first <= first && last <= s.last) ?? null;
}

// 첫 평가일의 기준일 · 기준종가 — 구간 첫날이면 구간 기준, 중간 날이면 구간 안 바로 앞날 종가(검증자 r1 F1)
export function baseOf(seg: CmpSegment, first: string): { day: string; close: number } | null {
  if (first === seg.first) return { day: seg.base_day, close: seg.base_close };
  const i = seg.closes.findIndex(([d]) => d === first);
  return i > 0 ? { day: seg.closes[i - 1][0], close: seg.closes[i - 1][1] } : null;
}

// 근거가 필요한 기간 — 저장 칸에 넣을 시세 행이 있을 때만 버튼, 없으면 할 일을 글로(누르면 아무것도 없는 버튼을 두지 않음 · POC8-09)
export function SaveOr({ st, from, to, onEvidence, testid }: { st: CmpState; from: string; to: string; onEvidence: () => void; testid?: string }) {
  const way = saveWay(st, (d) => from <= d && d <= to);
  if (way !== "save") return <span className="tc-small tc-muted">{SAVE_HINT[way]}</span>;
  return (
    <button type="button" className="wb-btn btn-md" onClick={onEvidence} data-testid={testid}>
      가격 근거 저장
    </button>
  );
}

interface PeriodsProps {
  st: CmpState;
  current: CmpSegment | null;
  onPick: (s: CmpSegment) => void;
  onEvidence: () => void;
}

export function PeriodTable({ st, current, onPick, onEvidence }: PeriodsProps) {
  const recent = st.segments.filter((s) => s.last >= RECENT_FROM);
  const older = st.segments.filter((s) => s.last < RECENT_FROM);
  // 10/29 이후 근거가 필요한 날 · 보류한 날 — 이어진 덩어리마다 한 줄(사이의 확인된 날을 한 범위로 묶지 않음 · POC8-09)
  const stuck = st.blocked.filter((b) => b.from >= EVIDENCE_FROM && (b.status === "need" || b.status === "hold"));
  const row = (s: CmpSegment) => (
    <tr key={s.first}>
      <td>{range(s.first, s.last)}</td>
      <td className="n">{s.days}</td>
      <td className="n">
        {mdShort(s.base_day)} · {wonN(s.base_close)}원
      </td>
      <td className="gp-wrap">
        가능{current?.first === s.first ? " · 지금 입력" : ""}
        {segmentNote(s, st) ? <span className="gc-note"> · {segmentNote(s, st)}</span> : null}
      </td>
      <td>
        <button type="button" className="wb-btn btn-md" onClick={() => onPick(s)} data-testid={`gc-pick-${s.first}`}>
          이 구간으로
        </button>
      </td>
    </tr>
  );
  return (
    <div className="gp-tw" data-testid="gc-periods">
      <table className="gp-table">
        <thead>
          <tr>
            <th>구간</th>
            <th className="n">거래일</th>
            <th className="n">기준 종가</th>
            <th>상태</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {[...recent].reverse().map(row)}
          {stuck.map((b) => (
            <tr key={b.from}>
              <td>{b.days > 1 ? range(b.from, b.to) : mdShort(b.from)}</td>
              <td className="n">{b.days}</td>
              <td />
              <td className="gp-wrap tc-warn">
                {b.status === "hold" ? "보류" : "근거 필요"} · {b.why}
              </td>
              <td className="gp-wrap">
                {b.status === "need" ? <SaveOr st={st} from={b.from} to={b.to} onEvidence={onEvidence} testid="gc-periods-evidence" /> : null}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {older.length ? (
        <details className="gc-older">
          <summary>
            7월 전: {older[older.length - 1].first} ~ {older[0].last} 연속 구간 {older.length}개 더 · 분배락일을 가로지르는 기간은 한 번에 고를 수 없음
          </summary>
          <table className="gp-table">
            <tbody>{older.map(row)}</tbody>
          </table>
        </details>
      ) : null}
    </div>
  );
}
