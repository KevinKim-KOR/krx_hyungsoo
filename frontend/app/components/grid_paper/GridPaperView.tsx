"use client";

// POC7-17(설계 V2 §4 · PLAN V2 §0 · §5 · 목업 V2) — 「오늘 확인 › 사팔 모의 점검」(KODEX 200 지정가 분할 사팔 · 일봉 모의).
// - 첫 진입 = 최근 확인 가격 · 계획 입력(예산 빈칸) · 실제 검산 사례 세 개 · 저장한 전향 모의 목록 · 근거가 필요한 날짜(판정 Q10).
// - 머리 [최신 자료 갱신] = 「오늘의 투자 점검」과 같은 묶음 작업(같은 hook). 시장 자료 갱신이 끝나면 상태를 다시 읽는다.
// - 묶음 작업 중에는 저장 버튼을 막는다(서버도 거절). 저장 요청 id 는 같은 계획 재시도에 같은 값(응답을 놓친 뒤 다시 눌러도 같은 결과).
// - 저장 요청의 자료판 = 그 값을 그린 응답의 자료판(단계표 = 단계표 응답 · 근거 = 그 행을 준 응답).
// - 보이는 결과(단계표 · 사례 · 전향 · 회고)는 그 결과를 연 요청 값을 함께 갖고, [다시 읽기] · 갱신 끝 · 저장 성공 ·
//   stale 답이면 같은 요청으로 다시 계산한다(화면에 보인 값 = 지금 자료 · 저장하는 값).
import { useCallback, useEffect, useRef, useState } from "react";
import {
  fetchGridPlan,
  fetchGridReplay,
  fetchGridState,
  postGridEvidence,
  postGridPlan,
  type GridPlanInput,
  type GridPlanView,
  type GridReplay,
  type GridState,
} from "@/lib/api/gridPaper";
import { md, mdHmKst, openLabel, won } from "@/lib/gridPaperText";
import { newSaveId } from "../holdings_manage/format";
import { useTodayRefresh } from "../today/useTodayRefresh";
import GridEvidencePanel, { evidenceGroups, groupKey, type EvidenceSave, type NeedRow } from "./GridEvidencePanel";
import GridNewPlan from "./GridNewPlan";
import GridPlanForm, { isRetro, type PlanFormValue } from "./GridPlanForm";
import GridResult from "./GridResult";

type ReplayQuery = Record<string, string | null>;
type RunOpts = { keep?: boolean; again?: boolean; onShow?: (s: Shown) => void };
type Shown = { type: "none" } | { type: "plan"; v: GridPlanView; q: GridPlanInput } | { type: "replay"; r: GridReplay; q: ReplayQuery };

const noop = () => undefined;
const rid = () => newSaveId().replaceAll("-", "");
const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

export default function GridPaperView() {
  const [st, setSt] = useState<GridState | null>(null);
  const [stErr, setStErr] = useState<string | null>(null);
  const [form, setForm] = useState<PlanFormValue>({ base_date: "", base_price: "", step_pct: "2.0", levels: "10", budget: "", end: "" });
  const [shown, setShown] = useState<Shown>({ type: "none" });
  const [msg, setMsg] = useState<{ text: string; warn: boolean } | null>(null);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const saveKey = useRef<{ key: string; id: string } | null>(null);
  const evKey = useRef(new Map<string, string>());
  const seq = useRef(0);
  const shownRef = useRef(shown);
  shownRef.current = shown;

  const loadState = useCallback(async (initForm: boolean) => {
    try {
      const s = await fetchGridState();
      if (s.error || s.input_error) throw new Error(s.error ?? s.input_error);
      setSt(s);
      setStErr(null);
      if (initForm) {
        setForm((f) => ({ ...f, base_date: s.defaults.base_date ?? "", base_price: s.defaults.base_price ? String(s.defaults.base_price) : "" }));
      }
      return s;
    } catch (e) {
      setStErr(errText(e));
      return null;
    }
  }, []);

  useEffect(() => {
    void loadState(true);
  }, [loadState]);

  // keep = 저장 결과 문구를 남긴 채 연다 · again = 보이던 결과를 같은 요청으로 다시 계산 · onShow = 이 결과가 실제로 보일 때만
  const run = useCallback(async (fn: () => Promise<Shown | string>, o: RunOpts = {}) => {
    const my = ++seq.current;
    setLoading(true);
    if (!o.keep) setMsg(null);
    try {
      const out = await fn();
      if (my !== seq.current) return;
      if (typeof out === "string") {
        // 서버가 같은 요청을 지금 자료로는 거절 = 보이던 결과는 더 이상 지금 값이 아님 → 화면에서 뺀다
        if (o.again) setShown({ type: "none" });
        setMsg({ text: o.again ? `${out} — 보이던 결과는 지금 자료로 다시 계산되지 않아 화면에서 뺐습니다` : out, warn: true });
      } else {
        setShown(out);
        o.onShow?.(out);
      }
    } catch (e) {
      if (my === seq.current) setMsg({ text: `불러오지 못했습니다: ${errText(e)}`, warn: true });
    } finally {
      if (my === seq.current) setLoading(false);
    }
  }, []);

  const openReplay = useCallback(
    (q: ReplayQuery, o: RunOpts = {}) =>
      run(async () => {
        const r = await fetchGridReplay(q);
        return r.input_error ?? r.error ?? { type: "replay", r, q };
      }, o),
    [run],
  );

  const openPlan = useCallback(
    (q: GridPlanInput, o: RunOpts = {}) =>
      run(async () => {
        const v = await fetchGridPlan(q);
        return v.input_error ?? v.error ?? { type: "plan", v, q };
      }, o),
    [run],
  );

  // 지금 보이는 결과를 그 결과를 연 요청 그대로 다시 계산(사례 · 전향 · 회고 · 단계표 모두)
  const reopen = useCallback(
    (keep = false) => {
      const s = shownRef.current;
      if (s.type === "replay") void openReplay(s.q, { keep, again: true });
      else if (s.type === "plan") void openPlan(s.q, { keep, again: true });
    },
    [openReplay, openPlan],
  );

  const onMarketCompleted = useCallback(() => {
    void loadState(false).then(() => reopen());
  }, [loadState, reopen]);
  const refresh = useTodayRefresh({ onMarketCompleted, onHoldingsDone: noop, onVixDone: noop });
  const busy = refresh.all.busy || refresh.marketRefresh.busy;
  const wasBusy = useRef(busy);
  useEffect(() => {
    if (wasBusy.current && !busy) void loadState(false).then(() => reopen());
    wasBusy.current = busy;
  }, [busy, loadState, reopen]);

  const locked = busy || st?.bundle_running ? "최신 자료 갱신 중에는 저장하지 않습니다 — 끝난 뒤 다시 확인해 주세요" : null;

  const calc = () => {
    const latest = st?.latest?.day ?? null;
    const input = { base_price: form.base_price, step_pct: form.step_pct, levels: form.levels, budget: form.budget };
    if (isRetro(form, latest)) {
      void openReplay({ base_date: form.base_date, end: form.end || null, ...input });
      return;
    }
    void openPlan(input);
  };

  // 사례 값을 계획 입력에 채우는 것은 그 사례 결과가 실제로 화면에 보일 때만(뒤 요청에 밀리면 입력도 그대로)
  const openCase = (id: string) => {
    void openReplay(
      { case: id },
      {
        onShow: (s) => {
          if (s.type !== "replay") return;
          const r = s.r;
          setForm({ base_date: r.base.date, base_price: String(r.base.price), step_pct: r.plan.step_pct, levels: String(r.plan.levels), budget: String(r.plan.budget), end: r.window.end ?? "" });
        },
      },
    );
  };

  const startPlan = async (v: GridPlanView) => {
    const body = { base_price: String(v.plan.base_price), step_pct: v.plan.step_pct, levels: String(v.plan.levels), budget: String(v.plan.budget) };
    const key = JSON.stringify(body);
    if (saveKey.current?.key !== key) saveKey.current = { key, id: rid() };
    setSaving(true);
    try {
      const res = await postGridPlan({ ...body, request_id: saveKey.current.id, batch: v.batch });
      if (res.state && !res.state.error) setSt(res.state);
      const ok = res.outcome === "recorded" || res.outcome === "already";
      setMsg({ text: res.message, warn: !ok });
      if (ok && res.request_id) {
        saveKey.current = null;
        void openReplay({ plan: res.request_id }, { keep: true });
      } else if (res.outcome === "stale") reopen(true);
    } catch (e) {
      setMsg({ text: `저장 결과를 받지 못했습니다(${errText(e)}) — 같은 버튼을 다시 누르면 같은 요청으로 확인합니다`, warn: true });
    } finally {
      setSaving(false);
    }
  };

  const saveEvidence = async (v: EvidenceSave) => {
    const rows = v.rows.map((r) => [r.day, r.open ?? 0, r.high ?? 0, r.low ?? 0, r.close ?? 0]);
    const key = JSON.stringify([rows, v.batch, v.source, v.ex_dates]);
    const id = evKey.current.get(key) ?? rid();
    evKey.current.set(key, id);
    setSaving(true);
    try {
      const res = await postGridEvidence({
        rows,
        batch: v.batch,
        source: v.source,
        ex_dates: v.ex_dates,
        confirm_price: v.confirm_price,
        confirm_ex: v.confirm_ex,
        request_id: id,
      });
      if (res.state && !res.state.error) setSt(res.state);
      const ok = res.outcome === "recorded" || res.outcome === "already";
      setMsg({ text: res.message, warn: !ok });
      if (ok) evKey.current.delete(key);
      if (ok || res.outcome === "stale") reopen(true);
    } catch (e) {
      setMsg({ text: `저장 결과를 받지 못했습니다(${errText(e)}) — 같은 버튼을 다시 누르면 같은 요청으로 확인합니다`, warn: true });
    } finally {
      setSaving(false);
    }
  };

  // 근거 행 = 지금 자료판 행(상태 · 전향 · 회고 결과). 사례는 고정값 행이라 넣지 않는다. 행마다 그 응답의 자료판을 붙인다.
  const needed = new Map<string, NeedRow>();
  if (st) for (const r of st.evidence.needed) needed.set(r.day, { ...r, batch: st.batch });
  if (shown.type === "replay" && shown.r.kind !== "case") for (const r of shown.r.stop.needed) needed.set(r.day, { ...r, batch: shown.r.batch });
  const groups = evidenceGroups(
    [...needed.values()].sort((a, b) => a.day.localeCompare(b.day)),
    st?.evidence.max_rows ?? 1,
  );

  return (
    <section aria-labelledby="gp-h" className="ec-root gp-root">
      <div className="ec-head">
        <h1 id="gp-h">사팔 모의 점검</h1>
        <span className="gp-tag gp-tag-mock">KODEX 200 · 일봉 모의</span>
        <button type="button" className="wb-btn btn-md" onClick={() => void loadState(false).then(() => reopen())} data-testid="gp-reload">
          다시 읽기
        </button>
        <button type="button" className="btn-md tc-fold-btn" onClick={() => void refresh.startAll()} disabled={busy || refresh.vixRetryRunning} data-testid="gp-refresh">
          {busy ? "자료 갱신 중..." : "최신 자료 갱신"}
        </button>
      </div>
      <p className="gp-line">
        실제 돈은 쓰지 않습니다. 내려가면 정한 가격에서 나눠 사고, 오르면 그 차수를 정한 가격에 판다고 놓고 계좌 손익을 계산합니다.
      </p>
      {busy ? <p className="tc-muted tc-small">최신 자료 갱신 중입니다 — 끝나면 다시 읽습니다</p> : null}
      {refresh.all.phase === "failed" ? <p className="tc-warn tc-small">자료 갱신 상태를 확인하지 못했습니다: {refresh.all.error ?? "원인 미상"}</p> : null}
      {stErr ? (
        <p className="tc-warn" data-testid="gp-state-error">
          화면 상태를 읽지 못했습니다 — [다시 읽기]를 눌러 주세요({stErr})
        </p>
      ) : null}
      {st ? (
        <p className="tc-small" data-testid="gp-latest">
          {st.latest
            ? `최근 확인 가격: ${md(st.latest.day)} 종가 ${won(st.latest.close)}원 · 받은 시각 ${mdHmKst(st.latest.fetched_at)}`
            : "확정 종가가 아직 없습니다"}
          {st.next_open ? ` · 지금 시작하면 ${openLabel(st.next_open)} 시가부터` : ""}
        </p>
      ) : null}
      {st ? (
        <div className="wr-actions" data-testid="gp-cases">
          <span className="gp-sub">실제 검산 사례</span>
          {st.cases.map((c) => (
            <button key={c.id} type="button" className="wb-btn btn-md" onClick={() => openCase(c.id)} disabled={loading} data-testid={`gp-case-${c.id}`}>
              {c.title} · {won(c.budget / 10000)}만 원
            </button>
          ))}
        </div>
      ) : null}
      {st && (st.plans.length || st.bad_plans.length) ? (
        <section className="tc-card gp-card" aria-label="저장한 전향 모의" data-testid="gp-plans">
          <h2 className="gp-h2">저장한 전향 모의 {st.plans.length}개</h2>
          <ul className="gp-list">
            {[...st.plans].reverse().map((p) => (
              <li key={p.request_id} className="gp-plan-row">
                <span>
                  {mdHmKst(p.confirmed_at)} 저장 · 기준가 {won(p.base_price)}원 · {p.step_pct}% · {p.levels}단계 · {won(p.budget)}원 ·{" "}
                  {md(p.start_day)} 시가부터 · <span className={p.stop.kind === "hold" ? "tc-warn" : "tc-muted"}>{p.stop.reason}</span>
                </span>
                <button type="button" className="wb-btn btn-md" onClick={() => void openReplay({ plan: p.request_id })} disabled={loading}>
                  결과 보기
                </button>
              </li>
            ))}
          </ul>
          {st.bad_plans.length ? <p className="tc-warn tc-small">읽지 못한 계획 기록 {st.bad_plans.length}개: {st.bad_plans.map((b) => b.why).join(" · ")}</p> : null}
        </section>
      ) : null}
      {msg ? (
        <p className={msg.warn ? "tc-warn" : "tc-ok"} data-testid="gp-msg">
          {msg.text}
        </p>
      ) : null}
      {loading ? <p className="tc-muted tc-small">계산하는 중...</p> : null}
      {shown.type === "plan" ? <GridNewPlan v={shown.v} saving={saving} locked={locked} onStart={() => void startPlan(shown.v)} /> : null}
      {shown.type === "replay" ? <GridResult r={shown.r} /> : null}
      {groups.map((g, i) => (
        <GridEvidencePanel key={groupKey(g)} rows={g} part={{ i: i + 1, n: groups.length }} busy={saving} locked={locked} onSave={(v) => void saveEvidence(v)} />
      ))}
      <GridPlanForm value={form} latestDay={st?.latest?.day ?? null} busy={loading} onChange={setForm} onCalc={calc} />
      {st && (st.evidence.bad.length || st.evidence.basis_note) ? (
        <p className="tc-warn tc-small">
          {st.evidence.basis_note ?? ""}
          {st.evidence.bad.length ? ` 읽지 못한 가격 근거 기록 ${st.evidence.bad.length}개(그 기록은 쓰지 않음)` : ""}
        </p>
      ) : null}
    </section>
  );
}
