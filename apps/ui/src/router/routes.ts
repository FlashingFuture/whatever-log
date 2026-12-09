/**
 * 화면마다 상단 막대의 뒤로 가기 버튼을 보일지. 순수 데이터라 DOM 없이 테스트한다.
 *
 * 홈·보고서(상단 막대의 탭)는 돌아갈 곳이 없어 감추고, 그 아래로 들어간 하위 화면은 보인다. 하위 화면을 바로 열었거나 새로 고침해서 앱 안의
 * 기록이 없어도 보인다 — 그때 누르면 홈으로 간다(router의 goBack).
 *
 * 화면을 늘릴 때는 Route 종류를 더하고 여기에 정한다(빠뜨리면 타입 오류가 난다).
 */
import type { Route } from "./router";

const HAS_BACK: Record<Route["name"], boolean> = {
  home: false,
  process: true,
  goal: true,
  // 보고서는 상단 막대의 탭으로 오가는 최상위 화면이다(홈과 같다).
  report: false,
};

export function hasBack(route: Route): boolean {
  return HAS_BACK[route.name];
}

/** 상단 막대의 탭 중 어느 것이 켜져 있는가: 보고서 화면이면 "report", 나머지(홈과 그 아래 상세)는 "usage". */
export type NavSection = "usage" | "report";

export function navSection(route: Route): NavSection {
  return route.name === "report" ? "report" : "usage";
}
