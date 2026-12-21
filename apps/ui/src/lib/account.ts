// 계정 관리 화면의 문장: 목표 동기화 한 줄. DOM·hub를 모른다(lib 층).

import { relativeTime } from "./syncStatus.ts";

/**
 * 계정 관리의 "목표 동기화" 한 줄. 켜지 않았으면 켜는 곳을, 켰으면 마지막으로 동기화된 때를 알린다(상태를 읽지 못했으면 켜짐만).
 * 동기화 오류·에이전트 멈춤 같은 자세한 상태는 상단 막대의 칩이 알린다.
 */
export function syncLine(
  enabled: boolean,
  lastSuccessAt: string | null | undefined,
  now: Date,
): string {
  if (!enabled) {
    return "꺼짐 — 메뉴의 '목표 동기화'에서 켤 수 있어요";
  }
  if (lastSuccessAt === undefined) {
    return "켜짐";
  }
  const when = relativeTime(lastSuccessAt, now);
  return when === null
    ? "켜짐 · 아직 동기화되지 않았어요"
    : `켜짐 · 마지막 동기화 ${when}`;
}
