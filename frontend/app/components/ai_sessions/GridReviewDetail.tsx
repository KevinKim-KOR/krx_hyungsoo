"use client";

// POC8-10(PLAN V1 §5 · 판정 §3 · 목업 V1 장면 4) — 「AI 투자 세션」 기록 상세의 '당시 검토'(사팔 검토 후보).
// 저장한 값만 그린다(지금 자료를 읽거나 다시 계산하지 않음). 모양이 다르면 저장한 글만 보인다.
import type { DecisionSessionDetail } from "@/lib/api/decisionSessions";
import { mdHmKst, md, won } from "@/lib/gridPaperText";
import { choiceText, orBlank, packOf, settingLine, aiUseText } from "@/lib/gridReview";
import { HOLD, type GridReviewPack } from "@/lib/api/gridReview";
import { EvidenceDetail, EvidenceTable } from "../today/GridReviewEvidence";

function Facts({ rows }: { rows: [string, string][] }) {
  return (
    <dl className="gr-kv">
      {rows.map(([k, v]) => (
        <div key={k}>
          <dt>{k}</dt>
          <dd>{v}</dd>
        </div>
      ))}
    </dl>
  );
}

// '선택 안 함' = 최종 선택을 남기지 않은 기록 · '모두 보류' = 직접 고른 결정
function headline(p: GridReviewPack, choice: string | null): string {
  if (choice === null) return "선택 안 함 — 최종 선택을 아직 남기지 않은 기록";
  return choice === HOLD ? "모두 보류하기로 함" : `더 확인하기로 한 후보: ${choiceText(p, choice)}`;
}

export default function GridReviewDetail({ detail, onClose }: { detail: DecisionSessionDetail; onClose: () => void }) {
  const p = packOf(detail.data_quality_snapshot);
  const final = p?.final ?? null;
  const answers = [
    ["GPT", detail.gpt_answer_text],
    ["Gemini", detail.gemini_answer_text],
    ["Claude", detail.claude_answer_text],
  ].filter(([, t]) => t);
  const said = [
    ["이유", orBlank(detail.user_memo)],
    ["다음 확인", orBlank(detail.next_checks.join(" · "))],
  ] as [string, string][];
  return (
    <div className="card decision-card decision-detail-card gr-page" data-testid="gr-detail">
      <h2>당시 검토 — 사팔 검토 후보</h2>
      {p && final ? (
        <>
          <p className="gc-strong">
            {headline(p, final.choice)} · 기준일 {md(p.signal)}
          </p>
          <p className="tc-muted tc-small">{mdHmKst(detail.created_at)}에 저장한 값만 보입니다 · 자료를 갱신해도 바뀌지 않습니다</p>
          <Facts
            rows={[
              ["AI 보기 전 선택", `${choiceText(p, p.pre.choice)} · ${mdHmKst(p.pre.at)}에 고름`],
              ["최종 선택", choiceText(p, final.choice)],
              ["AI 의견", aiUseText(final.ai_use)],
              ...said,
              ["내 조건", `${settingLine(p.setting)} · 예산 ${won(p.budget)}원`],
            ]}
          />
          <h3 className="gr-h3">당시 근거</h3>
          <EvidenceTable v={{ ...p, gap: p.setting.gap_pct }} />
          <details className="dd-detail">
            <summary>당시 주 마감 가격과 출처</summary>
            <EvidenceDetail v={{ ...p, gap: p.setting.gap_pct }} />
          </details>
        </>
      ) : (
        <>
          <p className="tc-warn">당시 근거의 저장 모양을 읽을 수 없습니다 — 저장한 글만 보입니다</p>
          <Facts rows={[["기준일", detail.asof], ...said]} />
        </>
      )}
      <details className="dd-detail">
        <summary>보낸 질문 원문</summary>
        <pre className="gr-pre">{detail.question_text}</pre>
      </details>
      {answers.map(([name, text]) => (
        <details key={name} className="dd-detail">
          <summary>{name} 답 원문</summary>
          <pre className="gr-pre">{text}</pre>
        </details>
      ))}
      <div className="btn-row gr-save">
        <button type="button" onClick={onClose}>
          상세 닫기
        </button>
      </div>
    </div>
  );
}
