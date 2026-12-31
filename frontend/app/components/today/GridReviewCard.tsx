"use client";

// POC8-10(설계 V1 §2 ~ §4 · PLAN V1 §3 · 판정 2026-12-29 §1 ~ §3 · Q4 ~ Q6 판정 · 목업 V1) — 「주간 ETF 점검」 「사팔 검토 후보 고르기」.
// - 처음에는 닫혀 있다: 최근 기록 한 줄과 [후보 고르기 시작]만. 누를 때만 후보 자료를 읽는다.
// - 위 전향 기록 · 「이번 주 선별식 비교」가 읽는 중이면(waiting) 끝난 뒤에 읽는다. 그 두 칸이 다시 읽으면 이 칸도 그 뒤에
//   다시 읽는다(gen). 늦게 온 앞 차례 응답은 버린다(차례 번호 · 부모의 재조회 번호 epoch).
// - 범위 하나 · 종목 두 개까지 → 내 조건 → AI 보기 전 선택 → 질문 복사 → AI 답 붙이기 → [기록 저장](모두 이 카드 안).
// - 고를 것을 다 고르면 서버가 근거 · 조건 · 질문을 한 묶음으로 만들어 준다. 화면은 받은 그대로 보이고 복사하고 저장한다.
// - 처음 복사(성공 · 직접 선택해 복사해도 같음)하면 그때의 후보 · 조건 · 근거 · 선택 · 질문이 한 묶음으로 정해진다
//   (판정 §3). 그 뒤에는 그 묶음만 보이고, 후보나 조건을 바꾸면 묶음과 선택 · 붙인 답을 비우고 새로 만든다(붙인 답이나
//   적은 것이 있으면 먼저 묻는다). 자료가 바뀌어도 정해진 묶음은 그대로 두고 알린다. 답을 받으러 다른 메뉴에 다녀와도
//   질문과 붙인 답이 이 탭에 남는다(기록을 저장하거나 새로 시작하면 지움 · lib/gridReviewSave.ts).
import { type ClipboardEvent, useCallback, useEffect, useRef, useState } from "react";
import type { CmpSettingInput } from "@/lib/api/gridCompare";
import {
  HOLD,
  fetchGridReview,
  fetchGridReviewLast,
  type GridReviewLast,
  type GridReviewOk,
  type GridReviewPack,
  type GridReviewResponse,
  type PackRequest,
  type RangeKey,
} from "@/lib/api/gridReview";
import { presetOpenRecord } from "@/lib/detailNav";
import { ENTRY_TEXT, commaInput, digitsOnly, mdShort } from "@/lib/gridCompareText";
import { md, mdHmKst, won } from "@/lib/gridPaperText";
import {
  PRICE_NOTE,
  arrow,
  choiceText,
  evidenceKey,
  missingFields,
  orBlank,
  packKey,
  readSetting,
  settingLine,
  type SettingErrors,
} from "@/lib/gridReview";
import {
  EMPTY_ENTRY,
  answerCount,
  copyQuestion,
  dropPack,
  hasEntry,
  keepEntry,
  keepPack,
  loadEntry,
  loadPack,
  onCopyEnd,
  pendingSave,
  saveFailure,
  saveReview,
  settlePack,
  touch,
  type CopyEnd,
  type ReviewEntry,
  type SavedReview,
} from "@/lib/gridReviewSave";
import type { MenuKey } from "../LeftSidebar";
import { describeError } from "../useMarketRefresh";
import { EvidenceDetail, EvidenceTable, type EvidenceView } from "./GridReviewEvidence";
import { useGridReviewPack } from "./useGridReviewPack";
import GridReviewSave from "./GridReviewSave";

const MAX_PICKS = 2;
const EMPTY: CmpSettingInput = { gap_pct: "", levels: "", first_weight: "1", entry: "" };
type Load = { phase: "idle" | "loading" | "ready"; data: GridReviewResponse | null; error: string | null };
type Pre = { choice: string; at: string; key: string } | null; // key = 고를 때 보이던 근거
type Note = { text: string; warn: boolean } | null;
const DROPPED = "자료가 바뀌어 범위에서 빠진 후보를 뺐습니다 — 고른 후보를 다시 확인하세요";
const COPIED = "질문을 복사했습니다 — AI에 붙여 답을 받은 뒤 바로 아래 칸에 붙여 넣으세요";
const MOVED = "복사하는 사이 내용이 바뀌었습니다 — 지금 내용으로 다시 복사하세요";
const LATE = "앞서 누른 복사가 뒤늦게 끝났습니다 — AI에 붙이기 전이면 [AI 질문 복사]를 다시 누르세요";
const COPY_FAILED = "복사하지 못했습니다 — 아래 글을 직접 선택해 복사하세요";
const COPY_LOST = "앞서 누른 [AI 질문 복사]로는 질문이 정해지지 않았습니다 — 후보를 다시 골라 복사하세요";
const COPIED_PART = "질문의 일부만 복사했습니다 — 글 전체를 선택해 복사하세요";
const ASK_AGAIN = "이 질문에 붙인 AI 답과 적은 내용이 지워집니다. 바꾸고 새 질문으로 시작할까요?";

// 글 전체를 골라 복사했는가(줄바꿈과 빈칸은 브라우저마다 달라 빼고 견줌)
function copiedWhole(el: HTMLElement, question: string): boolean {
  const own = el instanceof HTMLTextAreaElement ? el.value.slice(el.selectionStart, el.selectionEnd) : (window.getSelection()?.toString() ?? "");
  const plain = (t: string) => t.replace(/\s+/g, "");
  return plain(own).includes(plain(question));
}

function RangeList({ data, range, codes, onRange, onToggle }: {
  data: GridReviewOk;
  range: RangeKey;
  codes: string[];
  onRange: (r: RangeKey) => void;
  onToggle: (code: string) => void;
}) {
  const [find, setFind] = useState("");
  const key = find.trim().toLowerCase();
  const by = new Map(data.rows.map((r) => [r.code, r]));
  const all = data.ranges[range].map((c) => by.get(c)).filter((r) => r !== undefined);
  // 고른 종목은 찾기 글과 상관없이 보인다(고른 줄이 숨어 바꾸지 못하는 일이 없게)
  const rows = key ? all.filter((r) => codes.includes(r.code) || r.name.toLowerCase().includes(key) || r.code.toLowerCase().includes(key)) : all;
  return (
    <>
      <div className="gc-radios" role="radiogroup" aria-label="후보 범위">
        {(["high", "small"] as const).map((r) => {
          const t = data.range_text[r];
          return (
            <label key={r} className="ec-check">
              <input type="radio" name="gr-range" checked={range === r} onChange={() => onRange(r)} data-testid={`gr-range-${r}`} />
              <span>
                {t.title} <span className="tc-muted">{t.sub}</span>
              </span>
            </label>
          );
        })}
        <input
          type="text"
          className="gr-find"
          placeholder="이름이나 종목코드로 찾기"
          aria-label="이름이나 종목코드로 찾기"
          value={find}
          onChange={(e) => setFind(e.target.value)}
        />
      </div>
      <div className="gr-scroll" data-testid="gr-list">
        <table className="gp-table">
          <thead>
            <tr>
              <th>고르기</th>
              <th className="n">전체 순위</th>
              <th>ETF</th>
              <th className="n">1개월</th>
              <th>가장 크게 내린 주와 그 뒤({PRICE_NOTE})</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const on = codes.includes(r.code);
              return (
                <tr key={r.code} className={on ? "on" : undefined}>
                  <td>
                    {r.code === data.base.code ? (
                      <span className="tc-muted tc-small">비교 기준</span>
                    ) : (
                      <input
                        type="checkbox"
                        checked={on}
                        disabled={!on && codes.length >= MAX_PICKS}
                        onChange={() => onToggle(r.code)}
                        aria-label={`${r.name} 고르기`}
                      />
                    )}
                  </td>
                  <td className="n">{r.rank}위</td>
                  <td>
                    {r.name} <span className="tc-muted tc-small">{r.code}</span>
                  </td>
                  <td className="n">{r.text.ret}</td>
                  <td>{r.text.flow.join(" · ")}</td>
                </tr>
              );
            })}
            {rows.length ? null : (
              <tr>
                <td colSpan={5}>{key ? "찾는 이름이나 종목코드가 이 범위에 없습니다" : "이 범위에 ETF가 없습니다"}</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}

function SettingForm({ budget, value, errors, onBudget, onChange }: {
  budget: string;
  value: CmpSettingInput;
  errors: SettingErrors;
  onBudget: (v: string) => void;
  onChange: (v: CmpSettingInput) => void;
}) {
  const fields = [
    ["gap_pct", "매매 간격(%)", "decimal"],
    ["levels", "최대 보유 회차", "numeric"],
    ["first_weight", "첫 매수 크기(배)", "decimal"],
  ] as const;
  const err = (k: keyof SettingErrors) => (errors[k] ? <em className="gc-err">{errors[k]}</em> : null);
  return (
    <>
      <div className="gp-form gr-form">
        <label>
          <span>예산(원)</span>
          <input inputMode="numeric" value={commaInput(budget)} onChange={(e) => onBudget(digitsOnly(e.target.value))} data-testid="gr-budget" />
          {err("budget")}
        </label>
        {fields.map(([k, label, mode]) => (
          <label key={k}>
            <span>{label}</span>
            <input inputMode={mode} value={value[k]} onChange={(e) => onChange({ ...value, [k]: e.target.value })} data-testid={`gr-${k}`} />
            {err(k)}
          </label>
        ))}
      </div>
      <div className="gc-radios" role="radiogroup" aria-label="첫 매수 시점">
        <span className="gp-sub">첫 매수 시점</span>
        {(["open", "dip"] as const).map((e) => (
          <label key={e} className="ec-check">
            <input type="radio" name="gr-entry" checked={value.entry === e} onChange={() => onChange({ ...value, entry: e })} />
            {ENTRY_TEXT[e]}
          </label>
        ))}
        {err("entry")}
      </div>
    </>
  );
}

function LastLine({ last, onOpen }: { last: GridReviewLast | null; onOpen: (id: string) => void }) {
  if (!last) return <p className="tc-small tc-muted">최근 기록을 읽는 중입니다</p>;
  if (last.error) return <p className="tc-warn tc-small">{last.error}</p>;
  const r = last.last;
  if (!r) return <p className="gc-strong">최근 검토 기록 없음</p>;
  return (
    <>
      <p className="gc-strong" data-testid="gr-last">
        최근 기록: {r.target_label ?? "최종 선택 확인 필요"} · 기준일 {md(r.asof)}
      </p>
      <ul className="gc-bullets">
        <li>이유: {orBlank(r.summary)}</li>
        <li>
          {mdHmKst(r.created_at)} 저장{" "}
          <button type="button" className="gc-link" onClick={() => onOpen(r.id)}>
            기록 열기
          </button>
        </li>
      </ul>
    </>
  );
}

function SavedLine({ saved, onOpen }: { saved: SavedReview; onOpen: (id: string) => void }) {
  return (
    <p className="gr-saved" data-testid="gr-saved">
      저장했습니다 — {mdHmKst(saved.created_at)} · 「AI 투자 세션」에서도 다시 열 수 있습니다{" "}
      <button type="button" className="btn-md tc-fold-btn" onClick={() => onOpen(saved.id)}>
        기록 열기
      </button>
    </p>
  );
}

export default function GridReviewCard({
  onNavigate,
  gen,
  waiting,
  epoch,
  viewGen,
  now = () => new Date(),
}: {
  onNavigate: (key: MenuKey) => void;
  // 「이번 주 선별식 비교」가 조회를 끝낸 횟수 · waiting = 위 두 칸이 읽는 중 · epoch = 화면의 재조회 번호
  gen: number;
  waiting: boolean;
  epoch: { readonly current: number };
  viewGen: number; // 화면 머리 [다시 읽기] — 최근 기록 한 줄을 다시 읽는다
  now?: () => Date;
}) {
  const [open, setOpen] = useState(false);
  const [last, setLast] = useState<GridReviewLast | null>(null);
  const [load, setLoad] = useState<Load>({ phase: "idle", data: null, error: null });
  const [range, setRange] = useState<RangeKey>("high");
  const [codes, setCodes] = useState<string[]>([]);
  const [budget, setBudget] = useState("");
  const [setting, setSetting] = useState<CmpSettingInput>(EMPTY);
  const [tell, setTell] = useState(false); // AI 질문에 예산도 넣기
  const [pre, setPre] = useState<Pre>(null);
  const [pack, setPack] = useState<GridReviewPack | null>(null); // 처음 복사로 정해진 묶음
  const [entry, setEntry] = useState<ReviewEntry>(EMPTY_ENTRY); // 그 질문에 붙인 AI 답 · 내 의견
  const [lost, setLost] = useState(false); // 이 브라우저에 보관하지 못함 — 다른 메뉴로 가면 질문 · 답이 사라진다
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saved, setSaved] = useState<SavedReview | null>(null); // 방금 저장한 기록(다음 것을 고르기 시작하면 비움)
  const [note, setNote] = useState<Note>(null);
  const [manual, setManual] = useState(false); // 복사 단추가 안 돼 직접 복사할 글을 보임(늘 지금 질문)
  const bottom = useRef<HTMLHeadingElement>(null); // ⑤ — [이어서 하기]가 바로 보여 줄 자리
  const alive = useRef(true);
  const seq = useRef(0);
  const ok = load.data?.state === "ok" ? load.data : null;
  const fixed = useRef<GridReviewPack | null>(null); // 정해진 묶음 — 먼저 정한 것이 남는다(연달아 눌러도 바뀌지 않음)
  const shown = useRef({ range, codes, pre, entry });
  shown.current = { range, codes, pre, entry };

  useEffect(() => {
    let on = true;
    fetchGridReviewLast()
      .then((x) => on && setLast(x))
      .catch((e) => on && setLast({ error: `최근 기록을 읽지 못했습니다 — ${describeError(e)}`, last: null }));
    return () => {
      on = false;
    };
  }, [viewGen, saved]);

  // 고른 것 · 조건이 바뀜 → 정해진 묶음과 AI 보기 전 선택을 비운다(판정 §3)
  const restart = useCallback((text: string | null = null) => {
    fixed.current = null;
    dropPack();
    setPre(null);
    setPack(null);
    setEntry(EMPTY_ENTRY);
    setSaveError(null);
    setManual(false);
    setNote(text ? { text, warn: true } : null);
  }, []);
  const hold = useCallback((end: CopyEnd) => {
    if (!fixed.current) {
      fixed.current = end.pack;
      setPack(end.pack);
    }
    const e = shown.current.entry; // 다시 복사한 때는 붙인 답도 남아 있어야 '남는다'고 할 수 있다
    setLost(!end.stored || (end.pack !== null && hasEntry(e) && !keepEntry(end.pack, e)));
  }, []);
  // 정해 둔 질문을 이 카드에 펼친다(후보 · 조건 칸도 그 묶음의 값으로)
  const resume = useCallback((p: GridReviewPack) => {
    const s = p.setting;
    fixed.current = p;
    setPack(p);
    setEntry(loadEntry(p));
    setRange(p.range);
    setCodes(p.picks.map((r) => r.code));
    setBudget(String(p.budget));
    setSetting({ gap_pct: s.gap_pct, levels: String(s.levels), first_weight: s.first_weight, entry: s.entry });
    setTell(p.budget_in_question);
  }, []);
  // 저장이 끝나기를 기다린다 — 끝나면 이 질문을 비우고 알림, 실패하면 질문 · 답 · 적은 것을 그대로 둔다
  const follow = useCallback(
    (job: Promise<SavedReview>) => {
      setSaving(true);
      setSaveError(null);
      job.then(
        (r) => {
          if (!alive.current) return;
          setSaving(false);
          restart();
          setSaved(r);
        },
        (e) => {
          if (!alive.current) return;
          setSaving(false);
          setSaveError(saveFailure(e, describeError(e)));
        },
      );
    },
    [restart],
  );

  // 다른 메뉴에 다녀오기 전에 정해 둔 질문을 다시 연다
  const reopen = useCallback(
    (p: GridReviewPack) => {
      resume(p);
      const job = pendingSave(p); // [기록 저장]을 누르고 바로 다른 메뉴에 다녀온 때
      if (job) follow(job);
    },
    [follow, resume],
  );
  useEffect(() => {
    alive.current = true;
    const p = loadPack();
    if (p) reopen(p);
    return () => {
      alive.current = false;
    };
  }, [reopen]);

  // 복사가 끝남 — 다른 메뉴에 다녀오기 전 카드에서 누른 복사의 결과도 여기로 온다
  useEffect(
    () =>
      onCopyEnd((end) => {
        const blank = fixed.current === null && shown.current.codes.length === 0; // 이 카드에서 아직 아무것도 고르지 않음
        if (end.state === "moved") return setNote({ text: fixed.current ? LATE : blank ? COPY_LOST : MOVED, warn: true });
        if (end.state === "failed") {
          setManual(true); // 고른 것이 없으면 보여 줄 질문이 없어 글 상자도 없다
          return setNote({ text: blank ? COPY_LOST : COPY_FAILED, warn: true });
        }
        if (blank && end.pack) reopen(end.pack);
        hold(end);
        setManual(false);
        setNote({ text: COPIED, warn: false });
      }),
    [hold, reopen],
  );

  const arrived = useCallback(
    (data: GridReviewResponse) => {
      const s = shown.current;
      setLoad({ phase: "ready", data, error: null });
      if (data.state !== "ok" || fixed.current) return; // 정해진 묶음은 그대로(화면이 따로 알림)
      const left = s.codes.filter((c) => data.ranges[s.range].includes(c));
      if (left.length < s.codes.length) {
        setCodes(left);
        restart(DROPPED);
      } else if (s.pre && s.pre.key !== evidenceKey(data, s.codes, s.range)) {
        restart("자료가 바뀌었습니다 — AI 보기 전 선택을 다시 해 주세요");
      }
    },
    [restart],
  );

  const read = useCallback(async () => {
    const my = ++seq.current;
    const ep = epoch.current;
    const current = () => alive.current && my === seq.current && epoch.current === ep;
    setLoad((p) => ({ phase: "loading", data: p.data, error: null }));
    try {
      const data = await fetchGridReview();
      if (current()) arrived(data);
    } catch (e) {
      if (current()) setLoad((p) => ({ phase: "ready", data: p.data, error: describeError(e) }));
    }
  }, [arrived, epoch]);

  useEffect(() => {
    if (open && !waiting) void read();
  }, [open, waiting, gen, read]);

  // [이어서 하기] — 답을 붙이고 저장할 자리를 바로 보여 준다(후보 목록이 뒤늦게 위에 생겨도 브라우저가 자리를 지킴)
  useEffect(() => {
    if (open && fixed.current) bottom.current?.scrollIntoView?.({ block: "start" });
  }, [open]);

  const busy = waiting || load.phase === "loading";
  // 묶음을 정해 둔 사이 자료가 바뀌면 고른 후보가 범위에서 빠져 있을 수 있다 — 새로 만들 때는 범위 안의 것만 쓴다
  const live = ok ? codes.filter((c) => ok.ranges[range].includes(c)) : codes;
  const parsed = readSetting(budget, setting);
  const good = "setting" in parsed ? parsed : null;
  const errors = "errors" in parsed ? parsed.errors : {};
  const todo = [
    live.length ? null : "후보",
    ...missingFields(errors),
    pre ? null : "AI 보기 전 내 선택",
  ].filter((x) => x !== null);
  // 다 골랐으면 서버에 묶음을 만들어 달라고 한다
  const ask: PackRequest | null =
    !pack && !todo.length && ok && good && !busy && !load.error
      ? { read_id: ok.read_id, range, codes: live, budget: good.budget, setting: good.setting, budget_in_question: tell }
      : null;
  const made = useGridReviewPack(ask);

  const head = (
    <div className="fr-title">
      <span className="wr-sec-title">사팔 검토 후보 고르기</span>
      <span className="tc-muted tc-small">원가격을 더 확인해 볼 ETF 한 종목을 고르거나 모두 보류합니다</span>
    </div>
  );
  const goRecord = (id: string) => {
    presetOpenRecord(id);
    onNavigate("ai_sessions");
  };
  if (!open) {
    return (
      <section className="tc-card gp-card gr-card" aria-label="사팔 검토 후보 고르기" data-testid="gr-card">
        {head}
        {pack ? (
          <p className="gc-strong" data-testid="gr-kept">
            정해 둔 질문이 있습니다 — 기준일 {md(pack.signal)} · {mdHmKst(pack.fixed_at)}에 정함 · 붙인 AI 답 {answerCount(entry)}건 · 아직 저장 전
          </p>
        ) : null}
        {note?.warn ? (
          <p className="tc-warn tc-small" data-testid="gr-note">
            {note.text}
          </p>
        ) : null}
        {saved ? <SavedLine saved={saved} onOpen={goRecord} /> : null}
        <LastLine last={last} onOpen={goRecord} />
        <div className="wr-actions">
          <button type="button" className="btn-md" onClick={() => setOpen(true)}>
            {pack ? "이어서 하기" : "후보 고르기 시작"}
          </button>
          <span className="tc-muted tc-small">누를 때만 후보 자료를 읽습니다</span>
        </div>
      </section>
    );
  }

  if (!ok && !pack) {
    // 다시 읽기가 실패했으면 앞서 막힌 사유가 아니라 이번 실패를 알린다
    const stop = !load.error && load.data && load.data.state !== "ok" ? load.data : null;
    return (
      <section className="tc-card gp-card gr-card" aria-label="사팔 검토 후보 고르기" data-testid="gr-card">
        {head}
        {busy ? (
          <p className="tc-muted" data-testid="gr-state">
            {waiting ? "위 「이번 주 선별식 비교」를 읽은 뒤 후보 자료를 읽습니다" : "후보 자료를 읽는 중입니다"}
          </p>
        ) : (
          <>
            <p className="sc-blocked" data-testid="gr-state">
              후보를 고를 수 없습니다 — {stop ? stop.text : "후보 자료를 읽지 못했습니다"}
            </p>
            {stop?.detail || load.error ? <p className="tc-small tc-muted">{stop?.detail ?? load.error}</p> : null}
            <div className="wr-actions">
              <button type="button" className="btn-md tc-fold-btn" onClick={() => void read()}>
                후보 자료 다시 읽기
              </button>
            </div>
          </>
        )}
      </section>
    );
  }

  // 빈칸은 '남은 칸'에서 알리고, 칸 옆에는 잘못 넣은 값만 표시한다
  const fieldErrors: SettingErrors = {};
  if (errors.budget && budget) fieldErrors.budget = errors.budget;
  for (const k of ["gap_pct", "levels", "first_weight"] as const) if (errors[k] && setting[k].trim()) fieldErrors[k] = errors[k];
  const ready = pack !== null || !!made?.pack;
  // 복사 버튼이 눌리지 않는 까닭 — 맨 위 결론과 버튼 옆에 같은 글로 보인다(카드가 길어 위 글만으로는 안 보임)
  const stuck = ready
    ? null
    : todo.length
      ? `남은 칸: ${todo.join(" · ")}`
      : busy
        ? "자료를 다시 읽는 중입니다 — 끝나면 복사할 수 있습니다"
        : !ask
          ? "후보 자료를 다시 읽어야 복사할 수 있습니다"
          : made
            ? `질문을 만들지 못했습니다 — ${made.error}`
            : "질문을 만드는 중입니다";
  const draw = (): GridReviewPack | null => {
    if (fixed.current) return fixed.current;
    if (!made?.pack || !pre) return null;
    return { ...made.pack, pre: { choice: pre.choice, at: pre.at }, fixed_at: now().toISOString(), final: null };
  };
  const preview = draw();
  const changed = pack !== null && ok !== null && evidenceKey(ok, pack.picks.map((r) => r.code), pack.range) !== packKey(pack);

  // 바꾸면 붙인 답이 사라지므로 먼저 묻는다 · 저장하는 중에는 바꾸지 않는다
  const mayChange = () => !saving && (!hasEntry(entry) || window.confirm(ASK_AGAIN));
  // 사용자가 무엇이든 바꾸면 여기로 — 범위에서 빠진 후보가 남아 있었으면 함께 빼고 알린다
  const change = (next: string[] = live) => {
    setCodes(next);
    setSaved(null);
    restart(live.length < codes.length ? DROPPED : null);
  };
  const toggle = (code: string) => {
    if (code === ok?.base.code || (!live.includes(code) && live.length >= MAX_PICKS) || !mayChange()) return;
    change(live.includes(code) ? live.filter((c) => c !== code) : [...live, code]);
  };
  const onRange = (r: RangeKey) => {
    if (r === range || !mayChange()) return;
    setRange(r);
    setCodes([]);
    setSaved(null);
    restart();
  };
  const onSetting = (b: string, s: CmpSettingInput) => {
    if (!mayChange()) return;
    setBudget(b);
    setSetting(s);
    change();
  };
  const onTell = (v: boolean) => {
    if (!mayChange()) return;
    setTell(v);
    if (pack) change();
    else touch();
  };
  const onPre = (choice: string) => {
    if (!ok) return;
    touch();
    setPre({ choice, at: now().toISOString(), key: evidenceKey(ok, live, range) });
    setNote(null);
    setSaved(null);
  };
  const onCopy = () => {
    const p = draw();
    if (p) copyQuestion(p); // 끝나면 위 onCopyEnd 로 온다
  };
  // 보이는 질문을 직접 선택해 복사해도 그때 정해진다(글 상자는 복사가 끝날 때까지 그대로 둔다). 일부만 복사하면
  // AI가 받은 글이 기록할 질문과 달라지므로 정하지 않는다
  const onManualCopy = (e: ClipboardEvent<HTMLElement>) => {
    const p = draw();
    if (!p) return;
    if (!copiedWhole(e.currentTarget, p.question)) return setNote({ text: COPIED_PART, warn: true });
    hold(settlePack(p));
    setNote({ text: COPIED, warn: false });
  };
  const onEntry = (e: ReviewEntry) => {
    if (!pack) return;
    setEntry(e);
    setLost(!(keepPack(pack) && keepEntry(pack, e)));
  };
  const onSave = () => {
    if (pack && !saving && answerCount(entry)) follow(saveReview(pack, entry));
  };

  const plan = ok?.kodex.plan ?? null;
  const picksView = pack?.picks ?? live.map((c) => ok?.rows.find((r) => r.code === c)).filter((r) => r !== undefined);
  const src = pack ?? ok;
  const view: EvidenceView | null =
    src && picksView.length
      ? {
          signal: src.signal,
          dates: src.dates,
          daily_days: src.daily_days,
          month: src.month,
          days: pack ? pack.days : (ok?.days.length ?? 0),
          base: src.base,
          picks: picksView,
          kodex: src.kodex,
          official: src.official,
          range_title: pack?.range_title ?? ok?.range_text[range].full ?? "",
          gap: pack ? pack.setting.gap_pct : (good?.setting.gap_pct ?? null),
        }
      : null;
  const signal = src?.signal ?? "";
  const concl = saving
    ? "저장하는 중입니다 — 끝날 때까지 후보와 조건을 바꿀 수 없습니다"
    : saved
    ? "저장했습니다 — 아래 ⑤에서 기록을 열 수 있습니다"
    : pack
      ? "질문이 정해졌습니다 · 아직 저장 전 — 아래 ⑤에 AI 답을 붙이고 [기록 저장]을 누르세요"
      : (stuck ?? "질문을 복사할 수 있습니다");
  return (
    <section className="tc-card gp-card gr-card" aria-label="사팔 검토 후보 고르기" data-testid="gr-card">
      {head}
      <p className="gc-strong" data-testid="gr-concl">
        {concl}
      </p>
      <ul className="gc-bullets">
        <li>
          기준일: {md(signal)} 장 마감 — {pack ? "질문을 정한 때의 최근 완료 주 마지막 거래일" : "위 「이번 주 선별식 비교」처럼 최근 완료 주의 마지막 거래일"}
        </li>
        <li>아래 ② ETF 흐름 목록은 가장 최근 저장일 가격이라 순위와 수익률이 다를 수 있습니다</li>
      </ul>
      {busy ? (
        <p className="tc-small tc-muted" data-testid="gr-busy">
          후보 자료를 읽는 중 — 아래는 {pack ? "정해 둔 질문의" : "앞서 읽은"} 값입니다
        </p>
      ) : load.error || (load.data && load.data.state !== "ok") ? (
        <p className="tc-warn tc-small" data-testid="gr-stale">
          후보 자료를 다시 읽지 못했습니다 — {load.error ?? (load.data?.state !== "ok" ? load.data?.text : "")}{" "}
          <button type="button" className="gc-link" onClick={() => void read()}>
            다시 읽기
          </button>
        </p>
      ) : null}
      {changed ? (
        <p className="tc-warn tc-small" data-testid="gr-changed">
          질문을 정한 뒤 자료가 바뀌었습니다 — 정해진 질문과 근거는 그대로입니다. 새 자료로 하려면 [새 질문으로 다시 하기]를 누르세요
        </p>
      ) : null}

      {ok ? (
        <>
          <h3 className="gr-h3">
            ① 범위와 종목 <span className="gp-sub">두 개까지</span>
          </h3>
          <RangeList data={ok} range={range} codes={live} onRange={onRange} onToggle={toggle} />
        </>
      ) : null}

      <h3 className="gr-h3">
        ② 내 조건 <span className="gp-sub">후보와 KODEX 200에 똑같이 씁니다</span>
      </h3>
      <SettingForm budget={budget} value={setting} errors={fieldErrors} onBudget={(b) => onSetting(b, setting)} onChange={(s) => onSetting(budget, s)} />
      <div className="wr-actions">
        {plan ? (
          <button
            type="button"
            className="btn-md tc-fold-btn"
            onClick={() =>
              onSetting(String(plan.budget), {
                gap_pct: plan.setting.gap_pct,
                levels: String(plan.setting.levels),
                first_weight: plan.setting.first_weight,
                entry: plan.setting.entry,
              })
            }
          >
            {mdShort(plan.start_day)}에 시작한 모의 설정 넣기
          </button>
        ) : null}
        <label className="ec-check gr-tell">
          <input type="checkbox" checked={tell} onChange={(e) => onTell(e.target.checked)} />
          AI 질문에 예산도 넣기
        </label>
      </div>

      {view ? (
        <>
          <h3 className="gr-h3">
            ③ 나란히 보기 <span className="gp-sub">같은 기간 {arrow(view.month.start, view.month.end)}</span>
          </h3>
          <EvidenceTable v={view} />
          <details className="dd-detail">
            <summary>자세히 — 주 마감 가격과 출처</summary>
            <EvidenceDetail v={view} />
          </details>
          <h3 className="gr-h3">
            ④ AI 보기 전 내 선택 <span className="gp-sub">질문에는 들어가지 않습니다</span>
          </h3>
          {pack ? (
            <p data-testid="gr-pre-fixed">
              <b>{choiceText(pack, pack.pre.choice)}</b> · {mdHmKst(pack.pre.at)}에 고름(질문이 정해져 바꿀 수 없음)
            </p>
          ) : (
            <div className="gc-radios" role="radiogroup" aria-label="AI 보기 전 내 선택">
              {[...view.picks.map((r) => [r.code, r.name] as const), [HOLD, "모두 보류"] as const].map(([c, name]) => (
                <label key={c} className="ec-check">
                  <input type="radio" name="gr-pre" checked={pre?.choice === c} onChange={() => onPre(c)} />
                  {name}
                </label>
              ))}
            </div>
          )}
        </>
      ) : null}

      <h3 className="gr-h3" ref={bottom}>
        ⑤ AI에게 묻고 저장하기 <span className="gp-sub">저장까지 이 자리에서 합니다</span>
      </h3>
      {saved ? (
        <>
          <SavedLine saved={saved} onOpen={goRecord} />
          <p className="tc-small tc-muted" data-testid="gr-next">
            아래는 다음 검토를 위한 빈 칸입니다 — 저장한 기록은 바뀌지 않습니다
          </p>
        </>
      ) : null}
      <ol className="gc-bullets" data-testid="gr-steps">
        <li>[AI 질문 복사]를 눌러 AI에 붙이고 답을 받습니다</li>
        <li>{pack ? "받은 답을 아래 칸에 붙여 넣습니다" : "질문을 복사하면 바로 아래에 답을 붙일 칸이 열립니다"}</li>
        <li>[기록 저장]을 누릅니다 — 내 의견은 비워도 됩니다</li>
      </ol>
      <div className="wr-actions">
        <button type="button" className="btn-md" onClick={onCopy} disabled={!ready}>
          AI 질문 복사
        </button>
        {pack ? (
          <button type="button" className="btn-md tc-fold-btn" onClick={() => mayChange() && change()} disabled={saving}>
            새 질문으로 다시 하기
          </button>
        ) : null}
        {stuck ? (
          <span className="tc-warn" data-testid="gr-stuck">
            {stuck}
          </span>
        ) : null}
        {made?.error ? (
          <button type="button" className="gc-link" onClick={() => void read()}>
            다시 읽기
          </button>
        ) : null}
      </div>
      {note ? (
        <p className={note.warn ? "tc-warn tc-small" : "tc-small"} data-testid="gr-note">
          {note.text}
        </p>
      ) : null}
      {manual && preview ? (
        <textarea className="tc-copy-fallback" readOnly value={preview.question} rows={10} onCopy={onManualCopy} aria-label="복사할 AI 질문" />
      ) : null}
      {preview ? (
        <details className="dd-detail">
          <summary>복사되는 질문 보기</summary>
          {pack ? (
            <p className="tc-small tc-muted">
              {mdHmKst(pack.fixed_at)}에 정해짐 · {settingLine(pack.setting)} · 예산 {won(pack.budget)}원
            </p>
          ) : null}
          <pre className="gr-pre" data-testid="gr-question" onCopy={onManualCopy}>
            {preview.question}
          </pre>
        </details>
      ) : null}
      <GridReviewSave pack={pack} todo={pack ? [] : todo} entry={entry} saving={saving} error={saveError} onEntry={onEntry} onSave={onSave} />
      <ul className="gc-bullets">
        <li>처음 복사할 때 이 내용으로 정해집니다. 후보나 조건을 바꾸면 선택과 질문을 다시 만듭니다</li>
        {pack && lost ? (
          <li className="tc-warn" data-testid="gr-lost">
            이 브라우저가 질문과 답을 보관하지 못했습니다 — 저장하기 전에 다른 메뉴로 가면 사라집니다
          </li>
        ) : (
          <li>정해진 질문과 붙인 답은 다른 메뉴에 다녀와도 남습니다. 정하기 전에 고르던 내용은 남지 않습니다</li>
        )}
      </ul>
    </section>
  );
}
