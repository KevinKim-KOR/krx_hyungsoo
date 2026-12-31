"use client";

// POC8-10(Q4 · Q5 판정 2026-12-29) — 「사팔 검토 후보 고르기」 카드 안에서 AI 답을 붙이고 바로 저장하는 자리.
// - 질문을 정하기 전에는 [기록 저장]과 남은 필수 항목만 보인다(저장이 이 카드에 있음을 알림).
// - 꼭 넣을 것은 AI 답 한 건 이상 · 내 의견 네 칸은 비워도 된다. '선택 안 함'과 '모두 보류'는 다른 뜻이다.
// - AI 를 직접 호출하지 않는다.
import { HOLD, type GridReviewPack } from "@/lib/api/gridReview";
import { NOT_WRITTEN, choiceText, aiUseText } from "@/lib/gridReview";
import { answerCount, type ReviewEntry } from "@/lib/gridReviewSave";

const ANSWERS = [
  ["gpt", "GPT 답"],
  ["gemini", "Gemini 답"],
  ["claude", "Claude 답"],
] as const;

export default function GridReviewSave({ pack, todo, entry, saving, error, onEntry, onSave }: {
  pack: GridReviewPack | null;
  todo: string[]; // 질문을 복사하기까지 남은 칸
  entry: ReviewEntry;
  saving: boolean;
  error: string | null;
  onEntry: (e: ReviewEntry) => void;
  onSave: () => void;
}) {
  const left = [...todo, ...(pack ? [] : ["AI 질문 복사"]), ...(answerCount(entry) ? [] : ["AI 답 한 건 이상"])];
  const set = (x: Partial<ReviewEntry>) => onEntry({ ...entry, ...x });
  return (
    <>
      {pack ? (
        <fieldset className="gr-entry" disabled={saving} data-testid="gr-entry">
          <h4 className="gr-h4">
            AI 답 붙여 넣기 <span className="gp-sub">한 건 이상 꼭 넣습니다</span>
          </h4>
          <div className="gr-answers">
            {ANSWERS.map(([key, name]) => (
              <label key={key}>
                <span>{name}</span>
                <textarea rows={8} value={entry[key]} onChange={(e) => set({ [key]: e.target.value })} placeholder="받은 답을 그대로 붙여 넣으세요" />
              </label>
            ))}
          </div>
          <h4 className="gr-h4">
            내 의견 <span className="gp-sub">비워도 저장됩니다 · 고르는 뜻은 &quot;원가격을 더 확인해 본다&quot;이고 산다는 뜻이 아닙니다</span>
          </h4>
          <div className="gc-radios" role="radiogroup" aria-label="최종 선택">
            <span className="gp-sub gr-lead">최종 선택</span>
            {[null, ...pack.picks.map((r) => r.code), HOLD].map((c) => (
              <label key={c ?? ""} className="ec-check">
                <input type="radio" name="gr-final" checked={entry.choice === c} onChange={() => set({ choice: c })} />
                {choiceText(pack, c)}
              </label>
            ))}
          </div>
          <div className="gc-radios" role="radiogroup" aria-label="AI 의견 참고 여부">
            <span className="gp-sub gr-lead">AI 의견</span>
            {([null, "used", "read_only"] as const).map((u) => (
              <label key={u ?? ""} className="ec-check">
                <input type="radio" name="gr-use" checked={entry.ai_use === u} onChange={() => set({ ai_use: u })} />
                {aiUseText(u)}
              </label>
            ))}
          </div>
          <div className="gp-form gr-notes">
            <label>
              <span>이유 한 줄</span>
              <input type="text" value={entry.reason} onChange={(e) => set({ reason: e.target.value })} placeholder={NOT_WRITTEN} />
            </label>
            <label>
              <span>다음에 확인할 자료 한 가지</span>
              <input type="text" value={entry.next} onChange={(e) => set({ next: e.target.value })} placeholder={NOT_WRITTEN} />
            </label>
          </div>
        </fieldset>
      ) : null}
      <div className="wr-actions">
        <button type="button" className="btn-md" onClick={onSave} disabled={saving || left.length > 0}>
          {saving ? "저장하는 중" : "기록 저장"}
        </button>
        {left.length ? (
          <span className="tc-warn" data-testid="gr-left">
            남은 필수 항목: {left.join(" · ")}
          </span>
        ) : null}
      </div>
      {error ? (
        <p className="tc-warn" data-testid="gr-save-error">
          {error}
        </p>
      ) : null}
    </>
  );
}
