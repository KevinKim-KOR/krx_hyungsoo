"use client";

// POC8-08(설계 V1 §6 · §7 · PLAN V1 §6 · 목업 A ~ F · 판정 2026-12-23) — 나의 사팔 전략 설정 및 비교.
// - 첫 화면은 방식을 먼저 고른다(미리 고르지 않음): [지난 기간 비교] · [앞으로 모의] · 보관한 비교 · 내 모의 계획.
// - 계산 · 보기는 읽기만 · 저장은 [비교와 선택 보관] · [모의 시작] · [결과 보관] 때만(같은 요청 재시도 = 같은 번호).
// - 보이는 결과는 그 결과를 연 요청을 함께 갖고, 위 화면의 [다시 읽기] · 갱신 끝 · 근거 저장 뒤 같은 요청으로 다시 연다.
// - 입력이 결과와 달라지면 '이전 조건으로 계산한 결과'로 표시하고 보관 · 모의 준비를 막는다.
// - 판정 Q6(2026-12-23) — 고른 기간에 문제가 있을 때만 이유와 할 일 · [내 모의 계획] 옆 [새 모의] · 목록은 종목 · 설정 · 적용일로 구별.
import { useCallback, useEffect, useRef, useState } from "react";
import {
  fetchCmpCompare,
  fetchCmpPlan,
  fetchCmpSaved,
  fetchCmpState,
  fetchCmpSteps,
  postCmpComparison,
  postCmpObservation,
  postCmpPlan,
  type Choice,
  type CmpCompare,
  type CmpCompareInput,
  type CmpPlanView,
  type CmpPostResult,
  type CmpSetting,
  type CmpSettingInput,
  type CmpState,
  type CmpSteps,
  type Side,
  type CmpPrice,
} from "@/lib/api/gridCompare";
import { commaInput, copyText, digitsOnly, md, mdHmKst, mdShort, range, reasonLabel, settingText, signedN, trimNum, wonN } from "@/lib/gridCompareText";
import { needWhy } from "@/lib/gridPriceText";
import { newSaveId } from "../../holdings_manage/format";
import { EMPTY_SETTING, PeriodTable, SaveOr, SettingFields, StepsTable, baseOf, segmentOf } from "./CompareInputs";
import CompareResult from "./CompareResult";
import ForwardPanel, { type Draft } from "./ForwardPanel";
import PlanPanel from "./PlanPanel";
import PriceStatusCard from "./PriceStatusCard";
import type { NeedRow } from "../GridEvidencePanel";

type Mode = null | "compare" | "forward" | "plan";
type Shown = { cmp: CmpCompare; q: CmpCompareInput | null; id: string | null };

const rid = () => newSaveId().replaceAll("-", "");
const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));
const plain = (s: string) => s.replace(/[,\s원]/g, "");
const LOCK_TEXT = "최신 자료 갱신 중에는 저장하지 않습니다 — 끝난 뒤 다시 확인해 주세요";
const NO_REPLY = (e: unknown) => `저장 결과를 받지 못했습니다(${errText(e)}) — 같은 버튼을 다시 누르면 같은 요청으로 확인합니다`;

const EMPTY_INPUT: CmpCompareInput = { budget: "", first: "", last: "", a: EMPTY_SETTING, b: EMPTY_SETTING };

export const toInput = (s: CmpSetting): CmpSettingInput => ({
  gap_pct: trimNum(s.gap_pct),
  levels: String(s.levels),
  first_weight: trimNum(s.first_weight),
  entry: s.entry,
});

const cleanQ = (q: CmpCompareInput): CmpCompareInput => ({ ...q, budget: plain(q.budget) });
// 칸 이름(서버 오류 키와 같은 이름) → 값. 바꾼 칸의 오류 글만 지운다(다른 칸의 오류는 그대로).
const flatSetting = (x: CmpSettingInput, pre: string): Record<string, string> =>
  Object.fromEntries((["gap_pct", "levels", "first_weight", "entry"] as const).map((k) => [`${pre}${k}`, x[k]]));
const flatInput = (q: CmpCompareInput) => ({ budget: q.budget, first: q.first, last: q.last, ...flatSetting(q.a, "a_"), ...flatSetting(q.b, "b_") });
const flatDraft = (d: Draft) => ({ budget: d.budget, ...flatSetting(d.setting, "") });
function dropChanged(errs: Record<string, string>, before: Record<string, string>, after: Record<string, string>) {
  const out = Object.fromEntries(Object.entries(errs).filter(([k]) => !(k in after) || before[k] === after[k]));
  return Object.keys(out).length === Object.keys(errs).length ? errs : out;
}
// 단계표가 어떤 칸 값으로 계산됐는지 — 칸을 바꾸면 버튼이 [새로 보기]가 되고 보이던 표는 바꾸기 전 값으로 남는다
const inputKey = (q: CmpCompareInput) => JSON.stringify([plain(q.budget), q.first, q.a, q.b]);
const draftKey = (d: Draft | null) => (d ? JSON.stringify([plain(d.budget), d.setting]) : "");

interface Props {
  reloadKey: number;
  locked: string | null;
  onGotoEvidence: () => void;
  // 판정 Q2 — 이 화면이 필요한 근거 행을 공통 [가격 근거 저장] 칸으로 올린다(저장 묶음 값을 행마다 붙여서)
  onEvidenceRows?: (rows: NeedRow[]) => void;
  // 받은 키움 원가격 · 공식 종가 — 이전 고정 가격 방식의 저장 칸이 다른 값을 미리 알리는 데 쓴다(POC8-09)
  onKnownPrices?: (known: CmpPrice["known"]) => void;
}

export default function GridCompareView({ reloadKey, locked: outerLock, onGotoEvidence, onEvidenceRows, onKnownPrices }: Props) {
  const [st, setSt] = useState<CmpState | null>(null);
  const [stErr, setStErr] = useState<string | null>(null);
  const [mode, setMode] = useState<Mode>(null);
  const [list, setList] = useState<null | "comps" | "plans">(null);
  const [input, setInput] = useState<CmpCompareInput>(EMPTY_INPUT);
  const [shown, setShown] = useState<Shown | null>(null);
  const [blocked, setBlocked] = useState<CmpCompare | null>(null);
  const [fieldErr, setFieldErr] = useState<Record<string, string>>({});
  const [steps, setSteps] = useState<{ a: CmpSteps; b: CmpSteps } | null>(null);
  const [choice, setChoice] = useState<Choice | "">("");
  const [reason, setReason] = useState("");
  const [draft, setDraft] = useState<Draft | null>(null);
  const [draftErr, setDraftErr] = useState<Record<string, string>>({});
  const [fwdSteps, setFwdSteps] = useState<CmpSteps | null>(null);
  const [stepsFor, setStepsFor] = useState("");
  const [fwdStepsFor, setFwdStepsFor] = useState("");
  const [plan, setPlan] = useState<CmpPlanView | null>(null);
  const [msg, setMsg] = useState<{ text: string; warn: boolean } | null>(null);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [copied, setCopied] = useState<string | null>(null);
  const ids = useRef(new Map<string, string>());
  const stored = useRef(new Set<string>());
  const seq = useRef(0);
  const view = useRef<{ shown: Shown | null; plan: CmpPlanView | null; mode: Mode }>({ shown, plan, mode });
  view.current = { shown, plan, mode };

  const idFor = (key: string) => {
    const v = ids.current.get(key) ?? rid();
    ids.current.set(key, v);
    return v;
  };

  const loadState = useCallback(async () => {
    try {
      const s = await fetchCmpState();
      if (s.error || s.input_error) throw new Error(s.error ?? s.input_error);
      setSt(s);
      setStErr(null);
      return s;
    } catch (e) {
      setStErr(errText(e));
      return null;
    }
  }, []);

  // 그 결과를 연 요청 그대로 다시 연다(비교 · 보관한 비교 · 계획). 서버가 지금 자료로 거절하면 보이던 결과를 뺀다.
  const openCompare = useCallback(async (q: CmpCompareInput | null, id: string | null, again = false) => {
    const my = ++seq.current;
    setLoading(true);
    if (!again) setMsg(null);
    try {
      const c = id ? await fetchCmpSaved(id) : await fetchCmpCompare(cleanQ(q as CmpCompareInput));
      if (my !== seq.current) return;
      if (c.input_error || c.error) {
        setFieldErr(c.fields ?? {});
        if (again) setShown(null);
        setMsg({ text: `${c.input_error ?? c.error}${again ? " — 보이던 결과는 지금 자료로 다시 계산되지 않아 화면에서 뺐습니다" : ""}`, warn: true });
        return;
      }
      setFieldErr({});
      if (c.blocked) {
        setBlocked(c);
        if (again) setShown(null);
        return;
      }
      setBlocked(null);
      setShown({ cmp: c, q, id });
      if (!id && !again) {
        setChoice("");
        setReason("");
        setCopied(null);
      }
      if (id && c.saved) {
        setChoice(c.saved.choice);
        setReason(c.saved.reason);
      }
    } catch (e) {
      if (my === seq.current) setMsg({ text: `불러오지 못했습니다: ${errText(e)}`, warn: true });
    } finally {
      if (my === seq.current) setLoading(false);
    }
  }, []);

  const openPlan = useCallback(async (id: string, keepMsg = false) => {
    const my = ++seq.current;
    setLoading(true);
    if (!keepMsg) setMsg(null);
    try {
      const v = await fetchCmpPlan(id);
      if (my !== seq.current) return;
      if (v.input_error || v.error) {
        setMsg({ text: v.input_error ?? v.error ?? "", warn: true });
        return;
      }
      setPlan(v);
      setMode("plan");
    } catch (e) {
      if (my === seq.current) setMsg({ text: `불러오지 못했습니다: ${errText(e)}`, warn: true });
    } finally {
      if (my === seq.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadState().then(() => {
      const v = view.current;
      if (v.mode === "compare" && v.shown) void openCompare(v.shown.q, v.shown.id, true);
      if (v.mode === "plan" && v.plan) void openPlan(v.plan.plan.request_id, true);
    });
  }, [reloadKey, loadState, openCompare, openPlan]);

  useEffect(() => {
    const ev = st?.evidence_rows;
    const why = new Map((st?.price?.rows ?? []).map((r) => [r.day, needWhy(r)])); // 확인할 이유(POC8-09)
    onEvidenceRows?.(ev ? ev.rows.map((r) => ({ ...r, batch: ev.batch, why: why.get(r.day) ?? "" })) : []);
    if (st?.price?.known) onKnownPrices?.(st.price.known);
  }, [st, onEvidenceRows, onKnownPrices]);

  const locked = outerLock ?? (st?.bundle_running ? LOCK_TEXT : null);

  const calc = () => {
    setSteps(null);
    void openCompare({ ...input }, null);
  };

  const editInput = (next: CmpCompareInput) => {
    setFieldErr((e) => dropChanged(e, flatInput(input), flatInput(next)));
    setInput(next);
  };
  const editDraft = (next: Draft) => {
    if (draft) setDraftErr((e) => dropChanged(e, flatDraft(draft), flatDraft(next)));
    setDraft(next);
  };

  const showSteps = async () => {
    const key = inputKey(input);
    if (steps && stepsFor === key) {
      setSteps(null);
      return;
    }
    try {
      const base = { budget: plain(input.budget), first: input.first };
      const [a, b] = await Promise.all([fetchCmpSteps({ ...base, ...input.a }), fetchCmpSteps({ ...base, ...input.b })]);
      setSteps({ a, b });
      setStepsFor(key);
      const pre = (f: Record<string, string> | undefined, side: string) =>
        Object.fromEntries(Object.entries(f ?? {}).map(([k, v]) => [k === "budget" || k === "first" ? k : `${side}${k}`, v]));
      setFieldErr({ ...pre(a.fields, "a_"), ...pre(b.fields, "b_") });
    } catch (e) {
      setMsg({ text: `단계표를 불러오지 못했습니다: ${errText(e)}`, warn: true });
    }
  };

  const saveKey = (s: Shown, c: Choice) => JSON.stringify([s.q && cleanQ(s.q), c, reason.trim(), s.cmp.result?.fingerprint]);

  const afterPost = (res: CmpPostResult) => {
    if (res.state && !res.state.error) setSt(res.state);
    const ok = res.outcome === "recorded" || res.outcome === "already";
    setMsg({ text: res.message, warn: !ok });
    return ok;
  };

  // 비교와 선택 보관(모의는 시작하지 않음) — 성공하면 그 비교 번호
  const saveComparison = async (c: Choice): Promise<string | null> => {
    const s = shown;
    if (!s || !s.q || !s.cmp.result || !s.cmp.board_id) return null;
    const key = saveKey(s, c);
    const id = idFor(key);
    const q = cleanQ(s.q);
    setSaving(true);
    try {
      const res = await postCmpComparison({
        request_id: id,
        budget: q.budget,
        a: q.a,
        b: q.b,
        first: q.first,
        last: q.last,
        choice: c,
        reason: reason.trim(),
        fingerprint: s.cmp.result.fingerprint,
        board_id: s.cmp.board_id,
      });
      if (afterPost(res)) {
        stored.current.add(key);
        setChoice(c);
        return res.request_id ?? id;
      }
      if (res.outcome === "stale") void openCompare(s.q, null, true);
      return null;
    } catch (e) {
      setMsg({ text: NO_REPLY(e), warn: true });
      return null;
    } finally {
      setSaving(false);
    }
  };

  const openDraft = (d: Draft) => {
    setDraft(d);
    setDraftErr({});
    setFwdSteps(null);
    setMode("forward");
  };

  const prepare = async (side: Side) => {
    const s = shown;
    const r = s?.cmp.result;
    if (!s || !r || !s.cmp.a || !s.cmp.b) return;
    const setting = side === "A" ? s.cmp.a : s.cmp.b;
    const id = s.id ?? (await saveComparison(side));
    if (!id) return;
    openDraft({ source: { comparison: id, side, budget: r.budget, setting, first: r.first, last: r.last }, copied_from: null, setting: toInput(setting), budget: "", change_reason: "" });
  };

  const startPlan = async () => {
    if (!draft || !st) return;
    const key = JSON.stringify(["plan", draft, st.board_id, st.forward.base_day]);
    const id = idFor(key);
    setSaving(true);
    try {
      const res = await postCmpPlan({
        request_id: id,
        budget: plain(draft.budget),
        setting: draft.setting,
        source: draft.source ? { comparison: draft.source.comparison, side: draft.source.side } : null,
        change_reason: draft.change_reason.trim(),
        copied_from: draft.copied_from,
        seen_board: st.board_id,
        seen_base_day: st.forward.base_day,
      });
      setDraftErr(res.fields ?? {});
      if (afterPost(res) && res.request_id) {
        ids.current.delete(key);
        void openPlan(res.request_id, true);
      } else if (res.outcome === "stale") void loadState();
    } catch (e) {
      setMsg({ text: NO_REPLY(e), warn: true });
    } finally {
      setSaving(false);
    }
  };

  const observe = async () => {
    if (!plan) return;
    const key = JSON.stringify(["obs", plan.plan.request_id, plan.result.fingerprint, plan.board_id]);
    const id = idFor(key);
    setSaving(true);
    try {
      const res = await postCmpObservation({
        request_id: id,
        plan: plan.plan.request_id,
        end_day: plan.result.last,
        fingerprint: plan.result.fingerprint,
        board_id: plan.board_id,
        seen_at: plan.now,
      });
      if (afterPost(res)) ids.current.delete(key);
      void openPlan(plan.plan.request_id, true);
    } catch (e) {
      setMsg({ text: NO_REPLY(e), warn: true });
    } finally {
      setSaving(false);
    }
  };

  const loadFwdSteps = async () => {
    if (!draft) return;
    const key = draftKey(draft);
    if (fwdSteps && fwdStepsFor === key) {
      setFwdSteps(null);
      return;
    }
    try {
      const s = await fetchCmpSteps({ budget: plain(draft.budget), ...draft.setting });
      setFwdSteps(s);
      setFwdStepsFor(key);
      setDraftErr(s.fields ?? {});
    } catch (e) {
      setMsg({ text: `단계표를 불러오지 못했습니다: ${errText(e)}`, warn: true });
    }
  };

  const copyNow = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied("복사했습니다");
    } catch {
      setCopied("복사하지 못했습니다 — 아래 '복사(AI 검토용) 미리 보기'에서 직접 선택해 주세요");
    }
  };

  if (stErr && !st) {
    return (
      <p className="tc-warn" data-testid="gc-state-error">
        나의 사팔 전략 비교 상태를 읽지 못했습니다 — [다시 읽기]를 눌러 주세요({stErr})
      </p>
    );
  }
  if (!st) return null;

  const seg = segmentOf(st, input.first, input.last);
  const base = seg ? baseOf(seg, input.first) : null;
  const liveStale = shown && shown.q ? (JSON.stringify(cleanQ(shown.q)) !== JSON.stringify(cleanQ(input)) ? "지금 칸이 그 결과의 조건과 다름" : null) : null;
  const copy = shown ? copyText(shown.cmp, choice, reason) : "";
  const storedFlags = {
    save: !!shown && !!choice && stored.current.has(saveKey(shown, choice)),
    A: !!shown && stored.current.has(saveKey(shown, "A")),
    B: !!shown && stored.current.has(saveKey(shown, "B")),
  };
  const toMode = (m: Mode) => {
    setMode(m);
    setMsg(null);
    if (m === "forward" && !draft) openDraft({ source: null, copied_from: null, setting: EMPTY_SETTING, budget: "", change_reason: "" });
  };
  // [새 모의] — 늘 빈 초안(이미 시작한 계획은 그대로 · 저장은 [모의 시작] 때만)
  const newPlan = () => {
    setMsg(null);
    openDraft({ source: null, copied_from: null, setting: EMPTY_SETTING, budget: "", change_reason: "" });
  };
  // 고른 기간에 문제가 있을 때만 첫 화면에 이유와 할 일(판정 Q6 §1)
  const problem =
    !input.first || !input.last
      ? null
      : !seg
        ? "고른 기간이 비교할 수 있는 한 구간 안에 있지 않음 — 아래 [확인 가능한 기간 보기]에서 구간을 고르세요"
        : !base
          ? "첫 평가일이 거래일이 아니어서 기준종가를 정할 수 없음 — 거래일로 바꿔 주세요"
          : null;

  return (
    <div className="gc-root" data-testid="gc-root">
      <PriceStatusCard st={st} onGotoEvidence={onGotoEvidence} />
      <section className="tc-card gp-card" aria-label="무엇을 하시겠어요" data-testid="gc-modes">
        <h2 className="gp-h2">무엇을 하시겠어요?</h2>
        <div className="gc-mode-row">
          <button type="button" className={`gc-mode${mode === "compare" ? " gc-on" : ""}`} aria-pressed={mode === "compare"} onClick={() => toMode("compare")} data-testid="gc-mode-compare">
            <b>지난 기간 비교</b>
            <span>지난 날짜로 A · B 두 설정을 같은 돈으로 비교</span>
          </button>
          <button type="button" className={`gc-mode${mode === "forward" ? " gc-on" : ""}`} aria-pressed={mode === "forward"} onClick={() => toMode("forward")} data-testid="gc-mode-forward">
            <b>앞으로 모의</b>
            <span>고른 설정을 다음 시가부터 가상으로 운용 · 계획을 여러 개 따로 만들 수 있음</span>
          </button>
        </div>
        {mode === null ? <p className="tc-small tc-muted">위에서 하실 일을 고르세요</p> : null}
        <div className="wr-actions">
          <button type="button" className={`wb-btn btn-md${list === "comps" ? " gc-on" : ""}`} onClick={() => setList(list === "comps" ? null : "comps")} data-testid="gc-list-comps">
            보관한 비교 {st.comparisons.length}
          </button>
          <button type="button" className={`wb-btn btn-md${list === "plans" ? " gc-on" : ""}`} onClick={() => setList(list === "plans" ? null : "plans")} data-testid="gc-list-plans">
            내 모의 계획 {st.plans.length}
          </button>
          <button type="button" className="wb-btn btn-md" onClick={newPlan} data-testid="gc-new-plan">
            새 모의
          </button>
          <span className="tc-small tc-muted">[새 모의] = 빈 초안 · 이미 시작한 계획은 그대로</span>
        </div>
        {list === "comps" ? (
          <ul className="gp-list" data-testid="gc-comps">
            {st.comparisons.length ? null : <li className="tc-muted">보관한 비교가 없습니다</li>}
            {st.comparisons.map((c) => (
              <li key={c.request_id} className="gp-plan-row">
                <span>
                  {mdHmKst(c.saved_at)} 보관 · {range(c.first, c.last)} · {wonN(c.budget)}원 · 선택 {c.choice_text} · {reasonLabel(c.reason)} · A 사팔 {signedN(c.pnl.a_grid)} · B 사팔{" "}
                  {signedN(c.pnl.b_grid)}
                </span>
                <button
                  type="button"
                  className="wb-btn btn-md"
                  disabled={loading}
                  onClick={() => {
                    setMode("compare");
                    void openCompare(null, c.request_id);
                  }}
                >
                  열기
                </button>
              </li>
            ))}
          </ul>
        ) : null}
        {list === "plans" ? (
          <ul className="gp-list" data-testid="gc-plans">
            {st.plans.length ? null : <li className="tc-muted">시작한 모의 계획이 없습니다</li>}
            {st.plans.map((p) => (
              <li key={p.request_id} className="gp-plan-row">
                <span>
                  {st.name} · {settingText(p.setting)} · 예산 {wonN(p.budget)}원 · {md(p.start_day)} 시가부터 적용
                  <span className="tc-muted">
                    {" "}
                    · {p.source ? `비교 ${p.source.side}에서` : p.copied_from ? "다른 계획 설정 복사" : "새 설정"} · {mdHmKst(p.confirmed_at)} 확정
                  </span>
                </span>
                <button type="button" className="wb-btn btn-md" disabled={loading} onClick={() => void openPlan(p.request_id)}>
                  열기
                </button>
              </li>
            ))}
          </ul>
        ) : null}
        {st.unread.length ? (
          <details className="dd-detail tc-warn" data-testid="gc-unread">
            <summary>읽지 못한 기록 {st.unread.length}개 · 그 기록은 목록 · 모의 준비에 쓰지 않음</summary>
            <ul className="gc-bullets tc-small">
              {st.unread.map((u) => (
                <li key={u.file}>
                  {u.file}: {u.why}
                </li>
              ))}
            </ul>
          </details>
        ) : null}
        {st.evidence_rows.error ? (
          <p className="tc-warn tc-small" data-testid="gc-ev-rows-error">가격 근거를 저장할 시세 행을 읽지 못함({st.evidence_rows.error}) — [최신 자료 갱신] 뒤 다시 확인해 주세요</p>
        ) : null}
        {st.unread_sources.length ? (
          <p className="tc-warn tc-small">가격 자료 일부를 읽지 못함 · {st.unread_sources.map((u) => `${u.what}: ${u.why}`).join(" · ")}</p>
        ) : null}
      </section>
      {msg ? (
        <p className={msg.warn ? "tc-warn" : "tc-ok"} data-testid="gc-msg">
          {msg.text}
        </p>
      ) : null}
      {loading ? <p className="tc-muted tc-small">계산하는 중...</p> : null}
      {mode === "compare" ? (
        <section className="tc-card gp-card" aria-label="지난 기간 비교" data-testid="gc-compare">
          <div className="gc-setting-head">
            <h2 className="gp-h2">지난 기간 비교</h2>
            <span className="gp-tag gp-tag-mock">개인 비교 · 회고</span>
            <span className="tc-small">A · B · 바로 보유 · 현금을 같은 날 · 같은 돈으로 비교</span>
          </div>
          <div className="gp-form">
            <label>
              <span>종목</span>
              <output className="gc-out">
                {st.name}({st.ticker})
              </output>
            </label>
            <label>
              <span>첫 평가일</span>
              <input type="date" value={input.first} onChange={(e) => editInput({ ...input, first: e.target.value })} data-testid="gc-first" />
              {fieldErr.first ? <em className="gc-err">{fieldErr.first}</em> : null}
            </label>
            <label>
              <span>끝 거래일</span>
              <input type="date" value={input.last} onChange={(e) => editInput({ ...input, last: e.target.value })} data-testid="gc-last" />
              {fieldErr.last ? <em className="gc-err">{fieldErr.last}</em> : null}
            </label>
            <label>
              <span>공통 예산(원)</span>
              <input inputMode="numeric" value={commaInput(input.budget)} onChange={(e) => editInput({ ...input, budget: digitsOnly(e.target.value) })} data-testid="gc-budget" />
              {fieldErr.budget ? <em className="gc-err">{fieldErr.budget}</em> : null}
            </label>
            <label>
              <span>비용</span>
              <output className="gc-out">편도 0.2%(고정)</output>
            </label>
          </div>
          {problem ? (
            <p className="tc-warn tc-small" data-testid="gc-basis-problem">
              {problem}
            </p>
          ) : null}
          <details className="dd-detail" data-testid="gc-periods-detail">
            <summary>확인 가능한 기간 보기</summary>
            {seg ? (
              <ul className="gc-bullets tc-small" data-testid="gc-basis">
                {base ? (
                  <li>
                    지금 고른 기간의 전날 기준종가 · {mdShort(base.day)} 종가 {wonN(base.close)}원 · 원가격(자동)
                  </li>
                ) : null}
                <li>
                  자료 지원 범위 · {range(seg.first, seg.last)} · 연속 {seg.days}거래일 비교 가능
                  {seg.kiwoom ? ` · ${range(st.kiwoom.from, st.kiwoom.through)} ${st.kiwoom.text}` : ""}
                </li>
              </ul>
            ) : null}
            <PeriodTable st={st} current={seg} onPick={(s) => editInput({ ...input, first: s.first, last: s.last })} onEvidence={onGotoEvidence} />
          </details>
          <div className="gc-two">
            <SettingFields title="A" prefix="a_" value={input.a} errors={fieldErr} onChange={(a) => editInput({ ...input, a })} budget={input.budget} />
            <SettingFields
              title="B"
              prefix="b_"
              value={input.b}
              errors={fieldErr}
              onChange={(b) => editInput({ ...input, b })}
              budget={input.budget}
              extra={
                <button type="button" className="wb-btn btn-md" onClick={() => editInput({ ...input, b: { ...input.a } })} data-testid="gc-copy-a">
                  A 설정 복사
                </button>
              }
            />
          </div>
          <div className="wr-actions">
            <button type="button" className="ec-primary" onClick={calc} disabled={loading} data-testid="gc-calc">
              비교 계산
            </button>
            <button type="button" className="wb-btn" onClick={() => void showSteps()} disabled={loading} data-testid="gc-steps-btn">
              {steps ? (stepsFor === inputKey(input) ? "예상 단계표 접기" : "예상 단계표 새로 보기") : "예상 단계표 보기"}
            </button>
          </div>
          {steps ? (
            <>
              {stepsFor !== inputKey(input) ? <p className="tc-small tc-warn" data-testid="gc-steps-stale">칸을 바꿨습니다 — 아래 표는 바꾸기 전 값 · [예상 단계표 새로 보기]로 다시 계산</p> : null}
              <StepsTable label="A" s={steps.a} />
              <StepsTable label="B" s={steps.b} />
            </>
          ) : null}
          {blocked ? (
            <div className="gc-flip" data-testid="gc-blocked">
              <b>이 기간은 비교할 수 없음</b>
              <ul className="gc-bullets">
                <li>{blocked.blocked}</li>
                {(blocked.possible ?? []).map((s) => (
                  <li key={s.first}>
                    가능한 구간 · {range(s.first, s.last)}({s.days}거래일){" "}
                    <button type="button" className="wb-btn btn-md" onClick={() => editInput({ ...input, first: s.first, last: s.last })}>
                      이 구간으로
                    </button>
                  </li>
                ))}
                {blocked.needed_evidence?.length ? (
                  <li>
                    근거 필요 · {range(blocked.needed_evidence[0], blocked.needed_evidence[blocked.needed_evidence.length - 1])}{" "}
                    <SaveOr
                      st={st}
                      from={blocked.needed_evidence[0]}
                      to={blocked.needed_evidence[blocked.needed_evidence.length - 1]}
                      onEvidence={onGotoEvidence}
                      testid="gc-blocked-evidence"
                    />
                  </li>
                ) : null}
              </ul>
            </div>
          ) : null}
        </section>
      ) : null}
      {mode === "compare" && shown ? (
        <CompareResult
          cmp={shown.cmp}
          stale={shown.id ? null : liveStale}
          choice={choice}
          reason={reason}
          stored={storedFlags}
          busy={saving || loading}
          locked={locked}
          onChoice={setChoice}
          onReason={setReason}
          onSave={() => choice && void saveComparison(choice)}
          onPrepare={(s) => void prepare(s)}
          onCopy={() => void copyNow(copy)}
          copied={copied}
          copy={copy}
        />
      ) : null}
      {mode === "forward" && draft ? (
        <ForwardPanel
          st={st}
          draft={draft}
          errors={draftErr}
          steps={fwdSteps}
          stepsStale={!!fwdSteps && fwdStepsFor !== draftKey(draft)}
          busy={saving || loading}
          locked={locked}
          onDraft={editDraft}
          onSteps={() => void loadFwdSteps()}
          onStart={() => void startPlan()}
          onGotoEvidence={onGotoEvidence}
        />
      ) : null}
      {mode === "plan" && plan ? (
        <PlanPanel
          name={st.name}
          v={plan}
          st={st}
          busy={saving || loading}
          locked={locked}
          onReload={() => void loadState().then(() => openPlan(plan.plan.request_id))}
          onObserve={() => void observe()}
          onCopySetting={() => openDraft({ source: null, copied_from: plan.plan.request_id, setting: toInput(plan.plan.setting), budget: "", change_reason: "" })}
          onGotoEvidence={onGotoEvidence}
        />
      ) : null}
    </div>
  );
}
