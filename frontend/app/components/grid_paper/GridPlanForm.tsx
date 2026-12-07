"use client";

// POC7-17(PLAN V2 §0 C4 · C8 · 목업 V2 A · E) — 계획 입력.
// - 새 계획 = 기준일은 마지막 확정 종가 날 · 기준가 기본 = 그 종가 · 간격 2% · 10단계 · 예산은 빈칸(판정 Q9 (b)).
// - 기준일을 앞 날짜로 바꾸면 '회고 검산'(끝 날짜 선택 · 쓰기 0). 기준가를 비우면 그날 종가.
export interface PlanFormValue {
  base_date: string;
  base_price: string;
  step_pct: string;
  levels: string;
  budget: string;
  end: string;
}

interface Props {
  value: PlanFormValue;
  latestDay: string | null;
  busy: boolean;
  onChange: (v: PlanFormValue) => void;
  onCalc: () => void;
}

export function isRetro(v: PlanFormValue, latestDay: string | null): boolean {
  return !!latestDay && (v.base_date !== latestDay || v.end !== "");
}

const digits = (s: string) => s.replace(/[^\d]/g, "");
const comma = (s: string) => (s ? Number(digits(s)).toLocaleString("ko-KR") : "");

export default function GridPlanForm({ value, latestDay, busy, onChange, onCalc }: Props) {
  const set = (k: keyof PlanFormValue, v: string) => onChange({ ...value, [k]: v });
  const retro = isRetro(value, latestDay);
  return (
    <section className="tc-card gp-card" aria-label="계획" data-testid="gp-form">
      <h2 className="gp-h2">계획</h2>
      <div className="gp-form">
        <label>
          <span>기준일</span>
          <input
            type="date"
            value={value.base_date}
            max={latestDay ?? undefined}
            onChange={(e) => onChange({ ...value, base_date: e.target.value, base_price: "" })}
            data-testid="gp-in-date"
          />
        </label>
        <label>
          <span>기준가(원 · 비우면 그날 종가)</span>
          <input
            inputMode="numeric"
            value={comma(value.base_price)}
            onChange={(e) => set("base_price", digits(e.target.value))}
            placeholder="그날 종가"
            data-testid="gp-in-price"
          />
        </label>
        <label>
          <span>간격(기준가의 %)</span>
          <input
            inputMode="decimal"
            value={value.step_pct}
            onChange={(e) => set("step_pct", e.target.value.replace(/[^\d.]/g, ""))}
            data-testid="gp-in-step"
          />
        </label>
        <label>
          <span>단계 수(최대 10)</span>
          <input
            inputMode="numeric"
            value={value.levels}
            onChange={(e) => set("levels", digits(e.target.value))}
            data-testid="gp-in-levels"
          />
        </label>
        <label>
          <span>모의 예산(원)</span>
          <input
            inputMode="numeric"
            value={comma(value.budget)}
            onChange={(e) => set("budget", digits(e.target.value))}
            placeholder="예산을 넣어 주세요"
            data-testid="gp-in-budget"
          />
        </label>
        <label>
          <span>끝 날짜(회고 검산 · 선택)</span>
          <input
            type="date"
            value={value.end}
            min={value.base_date || undefined}
            max={latestDay ?? undefined}
            onChange={(e) => set("end", e.target.value)}
            data-testid="gp-in-end"
          />
        </label>
      </div>
      <div className="wr-actions">
        <button type="button" className="ec-primary" onClick={onCalc} disabled={busy} data-testid="gp-calc">
          {retro ? "회고 검산" : "단계표 계산"}
        </button>
        <span className="tc-muted tc-small">
          {retro
            ? "기준일이 지난 날이라 그 다음 거래일 시가부터 지금 자료로 다시 계산합니다(저장 없음)"
            : "마지막 확정 종가 날 기준 새 계획 — 단계표를 확인한 뒤 모의를 시작합니다"}
        </span>
      </div>
    </section>
  );
}
