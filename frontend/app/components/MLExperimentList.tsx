// POC7-08(설계 V1 §3 · PLAN 판정 2026-12-01 M8 ~ M11 · PLAN V1 §3-3 · 목업 V1 C · D) —
// 「ML 연구 → 이전 자료·실험」 맨 위 '마감한 실험' 목록(실험당 한 줄 · 최근 마감이 위).
// - 한 줄 = 제목 · 실험한 주제 · 운영 반영(배지 + 이유 · 두 범위 수치). [자세히] = 판정 · 평가 기간 · 비교 기준 · 결과 수치 ·
//   결과서 · 판정서 경로 · 실행 기록 위치 · 실행 식별값(M10).
// - 자료 = 판정된 결과의 요약(판정서 문구 그대로 · 화면 코드 고정 목록 · 백엔드 · 기록 폴더 조회 없음 · PLAN D4).
//   승인된 결과가 더 생기면 EXPERIMENTS 맨 앞에 한 항목을 더한다(M8).
// - POC7-09(RESULT 판정 2026-12-02 §3 · M13) — 승인 문구 한 행을 맨 앞에 더함. 제목은 판정서 문구 그대로라 실험 번호가 뒤에
//   있어서, [자세히] 이름의 실험 번호는 id 에서 만든다.
// - POC7-10(RESULT 판정 2026-12-04 §3 · M14) — 승인 문구(제목 · 주제 · 결론 및 반영 · 상세 근거) 한 행을 맨 앞에 더함.
//   [자세히]의 규칙 · 수치 표는 같은 판정서 §1 · §2 문구와 수치.
// - POC7-11(RESULT 판정 2026-12-05 §3) — 승인 문구(제목 · 주제 · 결론 및 반영 · 상세 근거) 한 행을 맨 앞에 더함.
//   [자세히]의 규칙 · 수치 표는 같은 판정서 §2 문구와 수치(기준 이름은 쉬운 말 · T 번호 안 씀).
import { Fragment } from "react";

interface Experiment {
  id: string;
  title: string;
  closed: string;
  topic: string;
  adopt: { badge: string; reason: string; figures: string[] };
  verdict: string[];
  period: string;
  basis: string[];
  table: { head: string[]; rows: string[][] };
  docs: { label: string; path: string }[];
  records: { where: string; ids: string[] };
}

export const EXPERIMENTS: Experiment[] = [
  {
    id: "poc7_11",
    title: "급락 신호 비중 조절과 고정 비중 비교(POC7-11)",
    closed: "2026-12-05",
    topic:
      "KODEX 200의 비중을 급락과 회복에 맞춰 바꾸면, 월초에 같은 목표 비중으로 되돌리는 방식보다 수익을 크게 내주지 않으면서 낙폭을 줄일 수 있는가",
    adopt: {
      badge: "미채택",
      reason: "회고 설명 · 운영 미채택.",
      figures: [
        "20bp에서 고정 비중 대비 최대낙폭 개선 +7.16%p, 연복리 차이 +0.60%p였다.",
        "실제 평균 ETF 비중 차이 5.17%p가 한도를 넘었고, 40bp에서는 계속 보유 대비 연복리 차이 −1.63%p가 하한에 미달했다.",
      ],
    },
    verdict: ["2026-12-05 RESULT PASS", "회고 설명", "운영에 쓰지 않음"],
    period: "2021-01-04 ~ 2026-09-21(이미 본 기간을 다시 비교)",
    basis: [
      "2021-01-04~2026-09-21 회고 비교. 결과서 §8 공식 결과·§9 자료·§15 검증자 판정.",
      "세 계좌 = 계속 보유 · 고정 비중(첫날과 매월 첫 거래일 시가에 91.2156%로 되돌림) · 신호 대응",
      "신호 대응 = 코스피 종가가 60거래일 고점 대비 10% 이상 떨어지면 50%, 저점 대비 5% 반등에 75%, 10% 회복에 100%",
      "같은 원금 · 체결 = 신호 다음 거래일 시가 · 편도 20bp(0bp · 40bp도 비교)",
      "세 계좌의 최대낙폭은 모두 같은 2026-06-22~07-30 하락에서 났다.",
      "가격 = 봉인 KRX 기준가 연결 가격 모의 · 분배금 현금흐름 별도 계상 없음",
    ],
    table: {
      head: ["사전 기준", "공식 결과", "판정"],
      rows: [
        ["20bp 고정 비중 대비 최대낙폭 개선 +3.00%p 이상", "+7.16%p", "충족"],
        ["20bp 고정 비중 대비 연복리 차이 −0.50%p 이상", "+0.60%p", "충족"],
        ["20bp 계속 보유 대비 연복리 차이 −1.50%p 이상", "−1.10%p", "충족"],
        ["20bp 계속 보유 대비 최대낙폭 개선 0%p 초과", "+10.54%p", "충족"],
        ["20bp 고정 비중과의 실제 평균 ETF 비중 차이 5.00%p 이하", "5.17%p", "미달"],
        ["40bp 계속 보유 대비 연복리 차이 −1.50%p 이상", "−1.63%p", "미달"],
      ],
    },
    docs: [
      { label: "결과서", path: "docs/ai_result/POC7/POC7_11_DRAWDOWN_TIMING_VS_FIXED_ALLOCATION_RESULT.md" },
      {
        label: "판정서",
        path: "docs/ai_design/POC7/POC7_11_DRAWDOWN_TIMING_VS_FIXED_ALLOCATION_RESULT_DECISION_2026-12-05.md",
      },
    ],
    records: {
      where: "state/ml/research/poc7_11/(맥북에만 있음)",
      ids: [
        "공식 실행 20261205T023608Z_7c7ec7c2",
        "잠금 20261205T023527Z_824b0a4a",
        "최종 검산 20261205T023656Z_6556f2f5",
      ],
    },
  },
  {
    id: "poc7_10",
    title: "급락 후 단계적 재진입 검증(POC7-10)",
    closed: "2026-12-04",
    topic:
      "급락 뒤 KODEX 200 비중을 50%로 줄였을 때, 반등 초기에 75%로 복귀하면 확인까지 기다리는 것보다 비용 후 성과가 개선되는가",
    adopt: {
      badge: "미채택",
      reason: "추가 효용 미관측 · 운영 미채택.",
      figures: [
        "급락 11건에서 조기 복귀의 수익은 대기보다 평균 +0.874%p 높았다.",
        "계속 보유 대비 수익 차이 −1.761%p와 최대낙폭 개선 +0.682%p는 사전 기준에 미달했다.",
      ],
    },
    verdict: ["2026-12-04 RESULT PASS", "추가 효용 미관측(회고)", "운영에 쓰지 않음"],
    period: "2021-10-06 ~ 2026-06-08에 시작한 급락 11건 · 6묶음(이미 본 기간을 다시 비교)",
    basis: [
      "회고 11건·6묶음, 편도 20bp. 결과서 §8 공식 실행·§9 자료와 분모·§21 검증자 판정.",
      "급락 시작 = 코스피 종가가 60거래일 고점 대비 10% 이상 떨어진 날",
      "체결 = 다음 거래일 시가 · 관찰 끝 = 급락 신호일에서 60거래일 뒤의 종가",
      "A는 50%로 줄인 뒤 저점 대비 10% 회복에 복귀하고, B는 같은 방어 뒤 5% 회복에서 75%로 먼저 복귀한다.",
      "가격 = 봉인 KRX 기준가 연결 가격 모의 · 분배금 현금흐름 별도 계상 없음",
    ],
    table: {
      head: ["사전 기준(사례당 평균 · 편도 20bp)", "공식 결과", "판정"],
      rows: [
        ["B−A 수익 차이 +0.250%p 이상", "+0.874%p", "충족"],
        ["B의 계속 보유 대비 최대낙폭 개선 +2.000%p 이상", "+0.682%p", "미달"],
        ["B−계속 보유 수익 차이 −1.000%p 이상", "−1.761%p", "미달"],
      ],
    },
    docs: [
      { label: "결과서", path: "docs/ai_result/POC7/POC7_10_POST_DRAWDOWN_REENTRY_RESULT.md" },
      {
        label: "판정서",
        path: "docs/ai_design/POC7/POC7_10_POST_DRAWDOWN_REENTRY_RESULT_DECISION_2026-12-04.md",
      },
    ],
    records: {
      where: "state/ml/research/poc7_10/(맥북에만 있음)",
      ids: [
        "공식 실행 20261203T083028Z_aafa1301",
        "잠금 20261203T082950Z_c16dd4a1",
        "최종 검산 20261204T012516Z_11db336d",
      ],
    },
  },
  {
    id: "poc7_09",
    title: "주간 ETF 후보의 변동성 반영(POC7-09)",
    closed: "2026-12-02",
    topic:
      "1개월 수익률 차이가 1.00%p 이내인 후보 중 일간 변동성이 더 낮은 ETF를 고르면, 수익을 지키면서 하락 부담을 줄일 수 있는가",
    adopt: {
      badge: "미채택",
      reason: "",
      figures: [
        "많이 오른 범위는 수익과 하락폭 개선의 95% 하한이 기준 미달이었다.",
        "소폭 오른 범위는 비용 후 수익이 주당 평균 0.135%p 낮아 허용 범위를 벗어났다.",
      ],
    },
    verdict: [
      "2026-12-02 RESULT PASS",
      "많이 오른 범위 = 회고 설명",
      "소폭 오른 범위 = 추가 효용 미관측",
      "운영에 쓰지 않음",
    ],
    period: "2021-01-08 ~ 2026-08-21(이미 본 기간을 다시 비교)",
    basis: [
      "기존 방식 = 1개월 수익률 순위 상위 3개",
      "사전 기준(95% 하한) = 수익 차이 −0.05 이상 · 하락폭 개선 +0.05 이상",
      "하락폭 개선이 + 면 원금 대비 하락 부담이 줄었다는 뜻",
      "편입 · 청산 각 0.2% 비용 · 단위 = 주당 %p",
      "가격 = 봉인 KRX 기준가 연결 가격 모의 · 분배금 현금흐름 별도 계상 없음",
    ],
    table: {
      head: ["변동성 반영 방식의 차이(기존 방식 대비)", "많이 오른 · 294주", "소폭 오른 · 286주"],
      rows: [
        ["수익 차이 평균", "+0.027", "−0.135"],
        ["수익 차이 95% 구간", "−0.080 ~ +0.127", "−0.302 ~ +0.024"],
        ["하락폭 개선 평균", "+0.096", "+0.229"],
        ["하락폭 개선 95% 구간", "+0.022 ~ +0.175", "+0.148 ~ +0.318"],
      ],
    },
    docs: [
      { label: "결과서", path: "docs/ai_result/POC7/POC7_09_WEEKLY_ETF_VOLATILITY_SELECTION_RESULT.md" },
      {
        label: "판정서",
        path: "docs/ai_design/POC7/POC7_09_WEEKLY_ETF_VOLATILITY_SELECTION_RESULT_DECISION_2026-12-02.md",
      },
    ],
    records: {
      where: "state/ml/research/poc7_09/(맥북에만 있음)",
      ids: ["공식 실행 20261202T023227Z_0f475359", "잠금 20261202T023125Z_84cd8dbe"],
    },
  },
  {
    id: "poc7_07",
    title: "POC7-07 주간 ETF 선별 가중치 재선택",
    closed: "2026-12-01",
    topic: "최근 성과로 순위 개선 비중을 매주 바꾸면 다음 주 후보 성과가 좋아지는지 비교",
    adopt: {
      badge: "미채택",
      reason: "비용을 반영한 주당 평균 성과가 고정 50:50 보다 낮았음.",
      figures: ["많이 오른 범위 −0.089%p", "소폭 오른 범위 −0.028%p"],
    },
    verdict: ["2026-12-01 RESULT PASS", "두 범위 모두 추가 효용 미관측 · 운영에 쓰지 않음"],
    period: "2021-01-08 ~ 2026-08-21(이미 본 기간을 다시 비교)",
    basis: ["1개월 수익률 순위 · 고정 50:50", "편입 · 청산 각 0.2% 비용 · 분배금 미반영 · 단위 = 주당 %p"],
    table: {
      head: ["매주 다시 고른 방식의 차이", "많이 오른 · 293주", "소폭 오른 · 281주"],
      rows: [
        ["1개월 순위 대비 평균", "+0.031", "+0.051"],
        ["고정 50:50 대비 평균", "−0.089", "−0.028"],
        ["고정 50:50 대비 95% 구간", "−0.260 ~ +0.081", "−0.151 ~ +0.072"],
      ],
    },
    docs: [
      { label: "결과서", path: "docs/ai_result/POC7/POC7_07_WEEKLY_ETF_ROLLING_WEIGHT_RESULT.md" },
      {
        label: "판정서",
        path: "docs/ai_design/POC7/POC7_07_WEEKLY_ETF_ROLLING_WEIGHT_RESULT_DECISION_2026-12-01.md",
      },
    ],
    records: {
      where: "state/ml/research/poc7_07/(맥북에만 있음)",
      ids: ["공식 실행 20261130T160023Z_2256d90a", "잠금 20261130T155913Z_411e5477"],
    },
  },
];

export default function MLExperimentList() {
  return (
    <section className="card mx-card" aria-labelledby="mx-h" data-testid="ml-experiments">
      <h2 id="mx-h">마감한 실험</h2>
      <p className="tc-small tc-muted mx-sub">실험마다 한 줄 · 최근 마감부터 · 운영에 쓰는지와 그 이유</p>
      <div className="mx-row mx-head" aria-hidden="true">
        <div>제목</div>
        <div>실험한 주제</div>
        <div>운영 반영</div>
      </div>
      {EXPERIMENTS.map((x) => (
        <article key={x.id} className="mx-item" data-testid="mx-item">
          <div className="mx-row">
            <div>
              <b>{x.title}</b>
              <div className="tc-small tc-muted">{x.closed} 마감</div>
            </div>
            <div>{x.topic}</div>
            <div data-testid="mx-adopt">
              <span className="ml-readiness-badge ml-readiness-bad">{x.adopt.badge}</span> {x.adopt.reason}
              {x.adopt.figures.map((f) => (
                <div key={f}>{f}</div>
              ))}
            </div>
          </div>
          <details className="mx-detail">
            <summary className="tc-small">자세히 · {x.id.toUpperCase().replace("_", "-")} 결과 근거</summary>
            <dl className="ec-lines mx-lines">
              <dt>판정</dt>
              <dd>
                {x.verdict.map((v) => (
                  <div key={v}>{v}</div>
                ))}
              </dd>
              <dt>평가 기간</dt>
              <dd>{x.period}</dd>
              <dt>비교 기준</dt>
              <dd>
                {x.basis.map((v) => (
                  <div key={v}>{v}</div>
                ))}
              </dd>
            </dl>
            <div className="mx-scroll">
              <table className="mx-table">
                <thead>
                  <tr>
                    {x.table.head.map((h, i) => (
                      <th key={h} className={i ? "sc-num" : undefined}>
                        {h}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {x.table.rows.map((r) => (
                    <tr key={r[0]}>
                      {r.map((c, i) => (
                        <td key={i} className={i ? "sc-num" : undefined}>
                          {c}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <dl className="ec-lines mx-lines">
              {x.docs.map((d) => (
                <Fragment key={d.label}>
                  <dt>{d.label}</dt>
                  <dd>
                    <code>{d.path}</code>
                  </dd>
                </Fragment>
              ))}
              <dt>실행 기록</dt>
              <dd>
                <code>{x.records.where}</code>
                {x.records.ids.map((v) => (
                  <div key={v}>
                    <code>{v}</code>
                  </div>
                ))}
              </dd>
            </dl>
          </details>
        </article>
      ))}
    </section>
  );
}
