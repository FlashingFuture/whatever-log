/**
 * 화면 표: 앱의 화면마다 주소 모양·상단 막대(뒤로 가기, 켜지는 탭)를 한 줄에 정한다(docs/ui.md "화면 표").
 * 라우터(주소 해석·만들기)와 앱 틀(뒤로 가기·탭)이 모두 이 표를 읽는다 — 화면을 더할 때 `switch`를 고치지 않고 줄을 더한다.
 * 그리는 함수는 화면 층(`pages/index.ts`의 표)에 있다. 순수 함수·데이터라 DOM 없이 시험한다.
 *
 * 화면을 더하려면: 아래 Route에 종류를 더하고, ROUTES에 줄을 더하고(빠뜨리면 타입 오류), pages/index.ts의 PAGES에 그리는 함수를 더한다.
 * 탭을 더하려면 NavSection에 이름을 더하고 TAB_OF에 줄을 더한다(빠뜨리면 타입 오류).
 */

export type Route =
  | { name: "home" }
  | { name: "process"; process: string }
  // 목표 화면: 목표 전체(goals)와 목표 하나(goal)가 같은 화면이고 캐러셀로 오간다(docs/ui.md "화면").
  // part는 목표 하나의 구역(연결·알림 — 없으면 현황). 목표 설정 화면이 그 목표의 알림 구역으로 바로 보낸다.
  | { name: "goals" }
  | { name: "goal"; goalId: number; part?: GoalPart }
  // 하루 보고서. day가 null이면 가장 최근에 볼 수 있는 날(어제).
  | { name: "report"; day: string | null }
  // 계정 관리(메뉴에서 연다).
  | { name: "account" }
  // 목표 설정: 모든 목표의 알림 규칙과 알림 에이전트(메뉴에서 연다).
  | { name: "goalSettings" }
  // 보고서 설정: 하루 보고서 알림과 보고서 메일(메뉴에서 연다).
  | { name: "reportSettings" };

/** 목표 화면에서 주소에 남는 구역(현황은 주소에 적지 않는다). */
export type GoalPart = "links" | "alerts";

export type RouteName = Route["name"];
export type RouteOf<N extends RouteName> = Extract<Route, { name: N }>;

/** 상단 막대의 탭 중 어느 것이 켜지는가. */
export type NavSection = "home" | "goals";

/** 화면 하나의 규칙. */
export interface RouteSpec<N extends RouteName> {
  /** 주소(`location.hash`)가 이 화면이면 그 Route, 아니면 null. */
  parse: (hash: string) => RouteOf<N> | null;
  href: (route: RouteOf<N>) => string;
  /**
   * 상단 막대에 뒤로 가기를 보일지. 탭으로 오가는 최상위 화면은 돌아갈 곳이 없어 감춘다. 하위 화면을 바로 열었거나 새로 고침해서
   * 앱 안의 기록이 없어도 보인다 — 그때 누르면 홈으로 간다(router의 goBack).
   */
  back: boolean;
  /** 이 화면에서 켜지는 탭(하위 화면은 들어온 탭). 메뉴에서 여는 화면(보고서·계정 관리·목표 설정·보고서 설정)은 null — 켜지는 탭이 없다. */
  section: NavSection | null;
}

export const HOME: Route = { name: "home" };

const PROCESS_PREFIX = "#/process/";
const GOALS_ROOT = "#/goals";
const GOAL_PREFIX = "#/goal/";
// 목표 id는 양의 정수(서버가 SQLite 정수로 준다). 문자열이 `12abc`나 `0012` 같은 모양이면 같은 목표의 다른 주소가 생기므로 정규형만 받는다.
// 뒤에 구역(`/links`, `/alerts`)이 붙을 수 있다. 알림 토스트가 여는 `#/goal/<id>`(common.app_links)는 그대로 현황이다.
const GOAL_PATH = /^([1-9]\d{0,8})(?:\/(links|alerts))?$/;
const REPORT_ROOT = "#/report";
const REPORT_PREFIX = "#/report/";
const ACCOUNT_ROOT = "#/account";
// 설정 화면은 보고서 날짜 주소(`#/report/<날짜>`)와 겹치지 않게 `settings/` 아래에 둔다.
const GOAL_SETTINGS_ROOT = "#/settings/goals";
const REPORT_SETTINGS_ROOT = "#/settings/report";
const REPORT_DAY = /^(\d{4})-(\d{2})-(\d{2})$/;

/** `YYYY-MM-DD`이고 달력에 있는 날인지(2월 30일 같은 날은 아니다). */
function isCalendarDay(text: string): boolean {
  const match = REPORT_DAY.exec(text);
  if (match === null) {
    return false;
  }
  const [year, month, day] = match.slice(1).map(Number);
  const date = new Date(Date.UTC(year, month - 1, day));
  return date.getUTCMonth() === month - 1 && date.getUTCDate() === day;
}

const ROUTES: { [N in RouteName]: RouteSpec<N> } = {
  // 모르는 주소도 홈으로 간다(parseRoute의 마지막).
  home: {
    parse: (hash) => (hash === "" || hash === "#/" ? { name: "home" } : null),
    href: () => "#/",
    back: false,
    section: "home",
  },
  process: {
    parse: (hash) => {
      if (!hash.startsWith(PROCESS_PREFIX)) {
        return null;
      }
      const raw = hash.slice(PROCESS_PREFIX.length);
      if (!raw) {
        return null;
      }
      try {
        return { name: "process", process: decodeURIComponent(raw) };
      } catch {
        return null; // 깨진 퍼센트 인코딩이면 홈으로 보낸다.
      }
    },
    href: (route) => `${PROCESS_PREFIX}${encodeURIComponent(route.process)}`,
    back: true,
    // 프로세스 상세는 목표 화면의 차트에서 들어간다.
    section: "goals",
  },
  // 목표 화면은 탭으로 오가는 최상위 화면이다.
  goals: {
    parse: (hash) => (hash === GOALS_ROOT ? { name: "goals" } : null),
    href: () => GOALS_ROOT,
    back: false,
    section: "goals",
  },
  goal: {
    parse: (hash) => {
      if (!hash.startsWith(GOAL_PREFIX)) {
        return null;
      }
      const match = GOAL_PATH.exec(hash.slice(GOAL_PREFIX.length));
      if (match === null) {
        return null;
      }
      const part = match[2] as GoalPart | undefined;
      return part === undefined
        ? { name: "goal", goalId: Number(match[1]) }
        : { name: "goal", goalId: Number(match[1]), part };
    },
    href: (route) =>
      `${GOAL_PREFIX}${route.goalId}${route.part ? `/${route.part}` : ""}`,
    back: false,
    section: "goals",
  },
  // 보고서는 햄버거 메뉴에서 여는 최상위 화면이다(뒤로 가기도, 켜지는 탭도 없다).
  report: {
    parse: (hash) => {
      if (hash === REPORT_ROOT || hash === REPORT_PREFIX) {
        return { name: "report", day: null };
      }
      if (!hash.startsWith(REPORT_PREFIX)) {
        return null;
      }
      const raw = hash.slice(REPORT_PREFIX.length);
      // 날짜가 틀린 보고서 주소는 홈이 아니라 보고서(가장 최근 날)로 — 보고서를 보러 온 것은 분명하다.
      return { name: "report", day: isCalendarDay(raw) ? raw : null };
    },
    href: (route) =>
      route.day === null ? REPORT_ROOT : `${REPORT_PREFIX}${route.day}`,
    back: false,
    section: null,
  },
  // 계정 관리도 메뉴에서 여는 최상위 화면이다.
  account: {
    parse: (hash) => (hash === ACCOUNT_ROOT ? { name: "account" } : null),
    href: () => ACCOUNT_ROOT,
    back: false,
    section: null,
  },
  goalSettings: {
    parse: (hash) =>
      hash === GOAL_SETTINGS_ROOT ? { name: "goalSettings" } : null,
    href: () => GOAL_SETTINGS_ROOT,
    back: false,
    section: null,
  },
  reportSettings: {
    parse: (hash) =>
      hash === REPORT_SETTINGS_ROOT ? { name: "reportSettings" } : null,
    href: () => REPORT_SETTINGS_ROOT,
    back: false,
    section: null,
  },
};

/** 표에 있는 화면 이름들(적은 순서). 시험이 화면마다의 예시를 빠뜨리지 않았는지 이것과 견준다. */
export const ROUTE_NAMES = Object.keys(ROUTES) as RouteName[];

/** route의 종류에 맞는 규칙. 표가 종류마다 타입을 나눠 두어서, 꺼낼 때 한 번만 넓혀 준다. */
function specOf(route: Route): RouteSpec<RouteName> {
  return ROUTES[route.name] as RouteSpec<RouteName>;
}

/** 표의 순서대로 주소를 맞춰 본다. 어느 화면도 아니면 홈. */
export function parseRoute(hash: string): Route {
  for (const spec of Object.values(ROUTES) as RouteSpec<RouteName>[]) {
    const route = spec.parse(hash);
    if (route !== null) {
      return route;
    }
  }
  return HOME;
}

export function routeHref(route: Route): string {
  return specOf(route).href(route);
}

export function hasBack(route: Route): boolean {
  return specOf(route).back;
}

export function navSection(route: Route): NavSection | null {
  return specOf(route).section;
}

/** 탭마다의 이름과 누르면 가는 첫 화면. 섹션을 키로 해서, NavSection을 늘리고 줄을 빠뜨리면 타입 오류가 난다. 적은 순서가 왼쪽부터의 순서다. */
const TAB_OF: Record<NavSection, { label: string; route: Route }> = {
  home: { label: "홈", route: HOME },
  goals: { label: "목표", route: { name: "goals" } },
};

/** 상단 막대의 탭(왼쪽부터). */
export const TABS: readonly {
  section: NavSection;
  label: string;
  route: Route;
}[] = (Object.keys(TAB_OF) as NavSection[]).map((section) => ({
  section,
  ...TAB_OF[section],
}));
