/**
 * 화면마다 그리는 함수의 표(화면 표의 짝 — 주소·상단 막대 규칙은 router/routes.ts). 앱 진입점(main.ts)은 이 표로 지금 화면을 그린다.
 * 화면을 더할 때 여기에 한 줄을 더한다(빠뜨리면 타입 오류).
 */

import type { Route, RouteName, RouteOf } from "../router/routes";
import type { AccountStore } from "../state/accountStore";
import type { ReflectionSaves } from "../state/reflectionSaves";
import { mountAccountPage } from "./AccountPage";
import { mountGoalSettingsPage } from "./GoalSettingsPage";
import { mountGoalsPage } from "./GoalsPage";
import { mountHomePage } from "./HomePage";
import { mountProcessPage } from "./ProcessPage";
import { mountReportPage } from "./ReportPage";
import { mountReportSettingsPage } from "./ReportSettingsPage";

/** 앱 전체가 하나씩 들고 있는 것 중 화면이 쓰는 것. */
export interface PageContext {
  account: AccountStore;
  reflectionSaves: ReflectionSaves;
  /** 로그인 팝업을 연다(상단 막대의 메뉴 단추 아래). */
  openLogin: () => void;
  /** 계정 삭제 확인 창을 연다(지울 로그인의 이메일과 세션 키). 창은 앱 전체에 하나다. */
  deleteAccount: (email: string | null, session: string | null) => void;
}

/** 화면을 content에 그리고, 그 화면을 정리하는 함수(타이머·키보드 리스너 해제)를 돌려준다. */
type MountPage<N extends RouteName> = (
  content: HTMLElement,
  route: RouteOf<N>,
  context: PageContext,
) => () => void;

const PAGES: { [N in RouteName]: MountPage<N> } = {
  home: (content, _route, { reflectionSaves }) =>
    mountHomePage(content, { reflectionSaves }),
  process: (content, route) => mountProcessPage(content, route.process),
  goals: (content, _route, { account }) =>
    mountGoalsPage(content, null, { account }),
  goal: (content, route, { account }) =>
    mountGoalsPage(content, route.goalId, { account, part: route.part }),
  report: (content, route, { reflectionSaves }) =>
    mountReportPage(content, route.day, { reflectionSaves }),
  account: (content, _route, { account, openLogin, deleteAccount }) =>
    mountAccountPage(content, { account, openLogin, deleteAccount }),
  goalSettings: (content) => mountGoalSettingsPage(content),
  reportSettings: (content, _route, { account }) =>
    mountReportSettingsPage(content, { account }),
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
