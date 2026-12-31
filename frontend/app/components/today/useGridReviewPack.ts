// POC8-10 — 지금 고른 것으로 서버가 만든 한 묶음(근거 · 조건 · 질문 · 확인 표시).
// 다 고른 때(ask 가 있을 때)만 부르고, 그 사이 바꾸면 앞의 답은 버린다. 화면은 받은 묶음을 고치지 않는다.
import { useEffect, useState } from "react";
import { fetchGridReviewPack, type MadePack, type PackRequest } from "@/lib/api/gridReview";
import { failReason } from "@/lib/gridReviewSave";
import { describeError } from "../useMarketRefresh";

export interface Made {
  pack: MadePack | null;
  error: string | null;
}

// null = 아직 다 고르지 않았거나 만드는 중
export function useGridReviewPack(ask: PackRequest | null): Made | null {
  const [made, setMade] = useState<(Made & { key: string }) | null>(null);
  const key = ask && JSON.stringify(ask);
  useEffect(() => {
    if (!key) return;
    let on = true;
    fetchGridReviewPack(JSON.parse(key) as PackRequest).then(
      (pack) => on && setMade({ key, pack, error: null }),
      (e) => on && setMade({ key, pack: null, error: failReason(e, describeError(e)) }),
    );
    return () => {
      on = false;
    };
  }, [key]);
  return key !== null && made?.key === key ? made : null;
}
