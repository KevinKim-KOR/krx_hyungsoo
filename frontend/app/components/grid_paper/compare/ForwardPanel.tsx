"use client";

// POC8-08(PLAN V1 §6-3 · 목업 D · F · 판정 Q3 · Q5 · 달력 계약) — 앞으로 모의 시작 전.
// - 기준 = 마지막 마감일의 원가격 근거 종가. 근거가 없으면 시작 버튼을 막고 '조회 종가 · 원가격 확인 전'을 따로 보인다.
// - 설정은 보관한 비교의 A · B 에서 복사(또는 비교 없이 새로) · 예산은 처음엔 빈칸 · 비교 때 예산을 옆에 보인다.
// - 비교와 다른 칸은 '비교 값 → 새 값'으로 보이고 변경 이유 칸을 연다(서버가 저장할 때 다시 계산해 남김).
// - 적용 시가 = [모의 시작] 때 서버가 잰 시각 뒤 첫 확인된 정규장 시가(화면 값은 안내).
// - 판정 Q6 §2 — [모의 시작] 옆에 '새 계획 1건 확정 · 다른 계획은 그대로' · 첫 매수 크기는 배정액과 함께.
import type { CmpDiffItem, CmpSetting, CmpSettingInput, CmpState, CmpSteps, Side } from "@/lib/api/gridCompare";
import { commaInput, diffItemText, digitsOnly, md, mdHmKst, mdShort, range, reasonText, settingText, wonN } from "@/lib/gridCompareText";
import { SettingFields, StepsTable } from "./CompareInputs";

export interface Draft {
  source: { comparison: string; side: Side; budget: number; setting: CmpSetting; first: string; last: string } | null;
  copied_from: string | null;
  setting: CmpSettingInput;
  budget: string;
  change_reason: string;
}

const plainBudget = (s: string) => s.replace(/[,\s원]/g, "");

// 화면 안내용 '비교와 다른 칸'(저장되는 값은 서버가 다시 계산)
export function draftDiff(d: Draft): CmpDiffItem[] {
  const src = d.source;
  if (!src) return [];
  const out: CmpDiffItem[] = [];
  const b = plainBudget(d.budget);
  if (b && Number(b) !== src.budget) out.push({ field: "budget", before: src.budget, after: Number(b) });
  if (d.setting.gap_pct && Number(d.setting.gap_pct) !== Number(src.setting.gap_pct)) out.push({ field: "gap_pct", before: src.setting.gap_pct, after: d.setting.gap_pct });
  if (d.setting.levels && Number(d.setting.levels) !== src.setting.levels) out.push({ field: "levels", before: src.setting.levels, after: Number(d.setting.levels) });
  if (d.setting.first_weight && Number(d.setting.first_weight) !== Number(src.setting.first_weight))
    out.push({ field: "first_weight", before: src.setting.first_weight, after: d.setting.first_weight });
  if (d.setting.entry && d.setting.entry !== src.setting.entry) out.push({ field: "entry", before: src.setting.entry, after: d.setting.entry });
  return out;
}

interface Props {
  st: CmpState;
  draft: Draft;
  errors: Record<string, string>;
  steps: CmpSteps | null;
  stepsStale: boolean;
  busy: boolean;
  locked: string | null;
  missingEvidence: string[];
  onDraft: (d: Draft) => void;
  onSteps: () => void;
  onStart: () => void;
  onGotoEvidence: () => void;
}

export default function ForwardPanel(p: Props) {
  const f = p.st.forward;
  const d = p.draft;
  const diff = draftDiff(d);
  const blocked = f.blocked;
  const evBtn = (
    <button type="button" className="wb-btn" onClick={p.onGotoEvidence} data-testid="gc-goto-evidence">
      가격 근거 저장
    </button>
  );
  return (
    <section className="tc-card gp-card" aria-label="앞으로 모의" data-testid="gc-forward">
      <div className="gc-setting-head">
        <h2 className="gp-h2">앞으로 모의 · 새 계획 초안</h2>
        <span className="gp-tag gp-tag-mock">개인 모의</span>
        {d.source ? (
          <span className="tc-small" data-testid="gc-fwd-source">
            가져온 곳 · 보관한 비교({range(d.source.first, d.source.last)}) 의 {d.source.side}
          </span>
        ) : d.copied_from ? (
          <span className="tc-small">가져온 곳 · 내 모의 계획 설정 복사</span>
        ) : (
          <span className="tc-small">연결된 비교 · 없음</span>
        )}
      </div>
      {blocked ? (
        <div className="gc-flip" data-testid="gc-fwd-blocked">
          <b>지금은 시작할 수 없음</b>
          <ul className="gc-bullets">
            <li>{blocked}</li>
            {f.base_day ? (
              <li>
                마지막 마감일 {md(f.base_day)} · 조회 종가 {f.lookup_close === null ? "없음" : `${wonN(f.lookup_close)}원`} · 원가격 확인 전
              </li>
            ) : null}
            {p.missingEvidence.length ? (
              <li className="tc-warn">장 마감 뒤 받은 시세가 아직 없어 지금 근거를 저장할 수 없는 날: {p.missingEvidence.map(mdShort).join(" · ")} — [최신 자료 갱신] 뒤 다시</li>
            ) : (
              <li>근거를 저장하면 바로 시작할 수 있음</li>
            )}
          </ul>
          <div className="wr-actions">
            {evBtn}
            <button type="button" className="ec-primary" disabled data-testid="gc-start">
              모의 시작
            </button>
          </div>
          <p className="tc-small tc-muted">설정 칸은 미리 채워 볼 수 있음(저장 안 됨)</p>
        </div>
      ) : (
        <ul className="gc-bullets" data-testid="gc-fwd-basis">
          <li className="gc-strong">{f.next_open_at ? `${md(f.next_day)} ${mdHmKst(f.next_open_at).split(" ")[1]} 시가부터 시작` : "다음 정규장 일정 확인 필요"}</li>
          <li>
            기준 · {md(f.base_day)} 종가 {wonN(f.base_close)}원(원가격 확인 · 근거 받은 시각 {mdHmKst(f.base_evidence?.fetched_at)})
          </li>
          {d.source ? <li>설정 · {settingText(d.source.setting)}(비교 {d.source.side} 에서 복사)</li> : null}
        </ul>
      )}
      <div className="gp-form">
        <label>
          <span>가상 예산(원)</span>
          <input inputMode="numeric" value={commaInput(d.budget)} onChange={(e) => p.onDraft({ ...d, budget: digitsOnly(e.target.value) })} data-testid="gc-fwd-budget" />
          {p.errors.budget ? <em className="gc-err">{p.errors.budget}</em> : null}
        </label>
        {d.source ? (
          <label>
            <span>비교 때 예산</span>
            <output className="gc-out">{wonN(d.source.budget)}원</output>
          </label>
        ) : null}
      </div>
      <SettingFields title="설정" prefix="" value={d.setting} errors={p.errors} onChange={(s) => p.onDraft({ ...d, setting: s })} budget={d.budget} />
      {d.source ? (
        <div data-testid="gc-fwd-diff">
          {diff.length ? (
            <>
              <p className="tc-small">
                <b>비교와 다른 칸 {diff.length}개</b> · 별도 계획으로 저장 · &apos;비교와 같은 조건&apos;으로 표시하지 않음
              </p>
              <ul className="gc-bullets tc-small">
                {diff.map((x) => (
                  <li key={x.field}>{diffItemText(x)}</li>
                ))}
              </ul>
            </>
          ) : !plainBudget(d.budget) ? (
            <p className="tc-small">비교와 다른 칸 · 가상 예산을 넣으면 비교 예산과 대조합니다</p>
          ) : (
            <p className="tc-small">비교와 다른 칸 · 없음(예산 · 설정을 고치면 &apos;비교 값 → 새 값&apos;과 변경 이유 칸이 나옴)</p>
          )}
        </div>
      ) : null}
      {!d.source || diff.length ? (
        <label className="gc-reason">
          <span className="tc-small">{d.source ? "변경 이유" : "설정 이유"}(선택 입력 · 비우면 &apos;이유 비움&apos;)</span>
          <textarea value={d.change_reason} maxLength={500} rows={2} onChange={(e) => p.onDraft({ ...d, change_reason: e.target.value })} data-testid="gc-fwd-reason" />
          {d.change_reason ? null : <span className="tc-small tc-muted">지금은 {reasonText("")}</span>}
        </label>
      ) : null}
      {blocked ? null : (
        <div className="wr-actions gc-acts">
          <span className="gc-btn-wrap">
            <button type="button" className="ec-primary" disabled={p.busy || !!p.locked} onClick={p.onStart} data-testid="gc-start">
              모의 시작
            </button>
            <span className="tc-small tc-muted" data-testid="gc-start-note">
              누르면 새 계획 1건 확정 · 다른 계획은 그대로
            </span>
          </span>
          <button type="button" className="wb-btn" onClick={p.onSteps} disabled={p.busy} data-testid="gc-fwd-steps-btn">
            {p.steps ? (p.stepsStale ? "예상 단계표 새로 보기" : "예상 단계표 접기") : "예상 단계표"}
          </button>
          {p.locked ? <span className="tc-warn tc-small">{p.locked}</span> : null}
        </div>
      )}
      {p.steps && p.stepsStale ? <p className="tc-small tc-warn" data-testid="gc-fwd-steps-stale">칸을 바꿨습니다 — 아래 표는 바꾸기 전 값 · [예상 단계표 새로 보기]로 다시 계산</p> : null}
      {p.steps ? <StepsTable label="이 설정" s={p.steps} /> : null}
      <p className="tc-small tc-muted">
        끝나는 날 없이 이어서 평가 · 적용 시가 = [모의 시작]을 누른 뒤 첫 정규장 시가(보통 날 09:00 정각이면 다음 정규장 · 2027-01-04 는 10:00 개장 · 거래소 공지)
      </p>
    </section>
  );
}
