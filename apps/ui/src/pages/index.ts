/**
 * 화면마다 그리는 함수의 표(화면 표의 짝 — 주소·상단 막대 규칙은 router/routes.ts). 앱 진입점(main.ts)은 이 표로 지금 화면을 그린다.
 * 화면을 더할 때 여기에 한 줄을 더한다(빠뜨리면 타입 오류).
 */

import type { Route, RouteName, RouteOf } from "../router/routes";
import type { AccountStore } from "../state/accountStore";
import type { ReflectionSaves } from "../state/reflectionSaves";
import { mountGoalsPage } from "./GoalsPage";
import { mountProcessPage } from "./ProcessPage";
import { mountReportPage } from "./ReportPage";

/** 앱 전체가 하나씩 들고 있는 것 중 화면이 쓰는 것. */
export interface PageContext {
  account: AccountStore;
  reflectionSaves: ReflectionSaves;
}

/** 화면을 content에 그리고, 그 화면을 정리하는 함수(타이머·키보드 리스너 해제)를 돌려준다. */
type MountPage<N extends RouteName> = (
  content: HTMLElement,
  route: RouteOf<N>,
  context: PageContext,
) => () => void;

const PAGES: { [N in RouteName]: MountPage<N> } = {
  // 홈 탭(오늘 현황)을 만들기 전까지(#3 4단계) 홈 주소는 목표 화면의 목표 전체다.
  home: (content, _route, { account }) =>
    mountGoalsPage(content, null, { account }),
  process: (content, route) => mountProcessPage(content, route.process),
  goals: (content, _route, { account }) =>
    mountGoalsPage(content, null, { account }),
  goal: (content, route, { account }) =>
    mountGoalsPage(content, route.goalId, { account }),
  report: (content, route, { reflectionSaves }) =>
    mountReportPage(content, route.day, { reflectionSaves }),
};

/** route의 화면을 그린다. 돌려받은 함수로 정리한다. */
export function mountPage(
  content: HTMLElement,
  route: Route,
  context: PageContext,
): () => void {
  // 표가 종류마다 타입을 나눠 두어서, 꺼낼 때 한 번만 넓혀 준다.
  const mount = PAGES[route.name] as MountPage<RouteName>;
  return mount(content, route, context);
}
