"use client";

// POC8-06 「하락장 신규 진입 점검」(설계 V1 · PLAN V1 §6-3 · PLAN 판정 §3 · 목업 V1) — 두 화면 공통 카드.
// 「오늘의 투자 점검」 = 시장 흐름 다음(아침 기준 응답의 칸) · 「주간 ETF 점검」 = 주간 검토 ① 시장 한 줄 다음(주간 응답의 칸).
// 짧은 항목 · 값 · 표만(서술형 반복 · 기록과의 관계 · 별도 주석 없음 · 정상은 '연구 참고' 한 번). 값은 서버 글자 그대로.
// 첫 화면 = 기준 줄 · 현재 시장 → 진입 판단(기간 표) → 진입 방식(순서 · 기간 표) → ML(설계 AC5 V3 §2 · 서버 `view` 그대로).
// 사건 표 · 항목 줄 · 기간별 건수 · 첫 매수 주수는 [판정 근거 펼치기] 안.

import { useEffect, useRef, useState } from "react";
import type { DrawdownEntry, DrawdownSituation, DrawdownTable, DrawdownViewSection } from "@/lib/api/drawdownEntry";
import type { QueryState } from "@/lib/api/queryCache";
import { cardHead, changeLine, entryOf, md, mlCell, mlView, refreshState, type CardRefresh } from "./drawdownEntryText";

function Items({ rows }: { rows: [string, React.ReactNode][] }) {
  return (
    <ul className="dd-items">
      {rows.map(([k, v], i) => (
        <li key={i}>
          <span className="dd-k">{k}</span>
          {v}
        </li>
      ))}
    </ul>
  );
}

// 서버 표 그대로 — 첫 칸 = 이름 · 칸 안 줄바꿈이 있는 열은 왼쪽 정렬(줄 유지) · 나머지는 숫자 정렬
function Table({ t, testid }: { t: DrawdownTable; testid?: string }) {
  const multi = t.cols.map((_c, i) => t.rows.some((r) => (r[i] ?? "").includes("\n")));
  const cls = (i: number) => (i === 0 ? "dd-nw" : multi[i] ? "dd-pre" : "dd-num");
  return (
    <div className="dd-scroll">
      <table className="dd-table" data-testid={testid}>
        <thead>
          <tr>
            {t.cols.map((c, i) => (
              <th key={c} className={i === 0 ? undefined : cls(i)}>
                {c}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {t.rows.map((r) => (
            <tr key={r[0]}>
              {r.map((v, i) => (
                <td key={i} className={cls(i)}>
                  {v}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// 첫 화면 구역 — 서버 `view` 그대로(굵은 머리 · 이어지는 글 · 줄 · 표 · 주의)
function View({ secs }: { secs: DrawdownViewSection[] }) {
  return (
    <div className="dd-view" data-testid="dd-view">
      {secs.map((s) => (
        <div key={s.key} className="dd-vsec" data-testid={`dd-v-${s.key}`}>
          <div className="dd-vhead">
            <b>{s.head}</b>
            {s.text}
          </div>
          {s.lines.length > 0 ? (
            <ul className="dd-vlines">
              {s.lines.map((l) => (
                <li key={l}>{l}</li>
              ))}
            </ul>
          ) : null}
          {s.table ? <Table t={s.table} testid={`dd-t-${s.key}`} /> : null}
          {s.note ? <div className="dd-note">{s.note}</div> : null}
        </div>
      ))}
    </div>
  );
}

// 사건 표 · ML 사유(상세 안 · 판정 Q9 — 정확한 분모 k/n일 · ML 목표별)
function Events({ e }: { e: DrawdownEntry }) {
  const ml = mlView(e);
  return (
    <>
      <div className="dd-scroll">
        <table className="dd-table">
          <thead>
            <tr>
              <th>사건</th>
              <th className="dd-num">과거 발생 비율</th>
              <th className="dd-num">ML 참고 추정</th>
            </tr>
          </thead>
          <tbody>
            {(e.events ?? []).map((ev) => {
              const c = mlCell(ev);
              return (
                <tr key={ev.key}>
                  <td>{ev.label}</td>
                  <td className="dd-num">{ev.rate}</td>
                  <td className="dd-num" data-testid={`dd-ml-${ev.key}`}>
                    {c.main}
                    {c.sub ? <div className="dd-small">{c.sub}</div> : null}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {ml.why.map((t) => (
        <div key={t} className="dd-why">
          {t}
        </div>
      ))}
      {ml.rows.length > 0 ? <Items rows={ml.rows} /> : null}
    </>
  );
}

function Body({ e }: { e: DrawdownEntry }) {
  const m = e.market!;
  // 상세 첫 항목 = 기존 항목 줄(첫 화면 요약과 같은 값의 원래 꼴)
  const now: [string, React.ReactNode][] = [
    ["기준일", `${md(e.j)}${e.basis_note ? `(${e.basis_note})` : ""} · 코스피 / 평가 KODEX 200`],
  ];
  if (e.situation !== "out") now.push(["시장 상태", e.situation_text ?? "—"]);
  now.push(["60일 고점 대비", m.h60_text]);
  now.push(["최근 5거래일", m.r5_text]);
  now.push(["최근 20거래일", m.r20_text]);
  if (e.sample) now.push(["과거 관측", `${e.sample.days}일 / ${e.sample.clusters}묶음(연결가격)`]);
  if (e.events) now.push(["첫 매수 가능 주수", e.shares?.status === "ok" ? e.shares.text : "실제 가격 확인 필요 · 매수 주수 산정 보류"]);
  const hd = e.horizon_detail ?? [];
  const lg = e.ledger;
  const detail = [...(e.detail ?? [])];
  // 10분할과 5분할 평균 차이 = 「100만 원 비교의 뜻」 바로 다음(없으면 끝 두 항목 앞)
  const at = detail.findIndex((s) => s.title === "100만 원 비교의 뜻");
  if (lg?.split_gap) detail.splice(at >= 0 ? at + 1 : Math.max(detail.length - 2, 0), 0, { title: "10분할과 5분할", lines: [lg.split_gap] });
  return (
    <>
      <div className="dd-basis" data-testid="dd-basis">
        {md(e.j)} 기준{e.basis_note ? `(${e.basis_note})` : ""} · 코스피 상황 / KODEX 200 평가
      </div>
      {e.view && e.view.length > 0 ? <View secs={e.view} /> : null}
      {detail.length > 0 || hd.length > 0 ? (
        <details className="dd-detail">
          <summary>판정 근거 펼치기</summary>
          <div className="dd-dsec" data-testid="dd-now">
            <div className="dd-dtitle">지금 값 · 과거 같은 조건</div>
            <Items rows={now} />
            {e.events ? <Events e={e} /> : null}
          </div>
          {hd.map((h) => (
            <div key={h.title} className="dd-dsec" data-testid="dd-hdetail">
              <div className="dd-dtitle">{h.title}</div>
              {h.lines.map((l) => (
                <div key={l} className="dd-note">
                  {l}
                </div>
              ))}
              <Table t={h.table} />
            </div>
          ))}
          {lg ? (
            <div className="dd-dsec">
              <div className="dd-dtitle">비교 결론</div>
              <Items
                rows={[
                  ["비교 결론", lg.text],
                  ["낙폭 차이", "투입 금액 · 기간 차이 포함"],
                ]}
              />
            </div>
          ) : null}
          {detail.map((s) => (
            <div key={s.title} className="dd-dsec">
              <div className="dd-dtitle">{s.title}</div>
              <ul className="dd-dlist">
                {s.lines.map((l) => (
                  <li key={l}>{l}</li>
                ))}
              </ul>
            </div>
          ))}
        </details>
      ) : null}
    </>
  );
}

export default function DrawdownEntryCard({
  entry,
  stale = false,
  refresh,
  variant = "card",
}: {
  entry: DrawdownEntry | null | undefined;
  stale?: boolean; // 다시 읽기 실패(이전 값을 보이는 중)
  refresh: CardRefresh;
  variant?: "card" | "section"; // 오늘 = 독립 카드 · 주간 = 주간 검토 카드 안 구역
}) {
  const head = cardHead(entry, { busy: refresh.busy, failed: refresh.failed ?? (stale ? "다시 읽기 실패" : null) });
  // 갱신 · 다시 읽기 뒤 상황이 바뀐 때만 한 줄(새 응답마다 다시 판단 · 바뀐 것 없으면 지움)
  const [change, setChange] = useState<string | null>(null);
  const prev = useRef<{ j: string; sit: DrawdownSituation } | null>(null);
  const fp = entry?.fingerprint;
  useEffect(() => {
    if (!entry?.j || !entry.situation) return;
    setChange(changeLine(prev.current, entry));
    prev.current = { j: entry.j, sit: entry.situation };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fp]);
  // 주간 = 주간 검토 카드 안 구역(화면 제목은 h1 하나 · 안쪽 제목은 글자) · 오늘 = 독립 카드(h3)
  const Tag = variant === "card" ? "section" : "div";
  const Title = variant === "card" ? "h3" : "div";
  return (
    <Tag
      className={variant === "card" ? "tc-card dd-card" : "wr-sec dd-card"}
      aria-label="하락장 신규 진입 점검"
      data-testid="dd-card"
    >
      <div className="dd-head">
        <Title className="dd-title">하락장 신규 진입 점검</Title>
        <span className={`dd-tag dd-tag-${head.tone}`} data-testid="dd-badge">
          {head.badge}
        </span>
      </div>
      {head.lines.length > 0 ? (
        <Items rows={head.lines} />
      ) : null}
      {change ? (
        <p className="dd-change" data-testid="dd-change">
          {change}
        </p>
      ) : null}
      {entry?.j && entry.market ? (
        <div className={head.dim ? "dd-body dd-dim" : "dd-body"}>
          <Body e={entry} />
        </div>
      ) : null}
    </Tag>
  );
}

// 조회 상태 + [최신 자료 갱신] 상태(useTodayRefresh 반환)를 받아 카드로(두 화면 연결 줄 수를 줄임)
export function DrawdownFromQuery({
  q,
  refresh,
  variant,
}: {
  q: QueryState<{ drawdown_entry?: DrawdownEntry | null }>;
  refresh: Parameters<typeof refreshState>[0];
  variant?: "card" | "section";
}) {
  const { entry, stale } = entryOf(q);
  return <DrawdownEntryCard entry={entry} stale={stale} refresh={refreshState(refresh)} variant={variant} />;
}
