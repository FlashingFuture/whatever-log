/**
 * 화면 전환(홈·보고서 ↔ 프로세스·목표 상세)을 위한 가벼운 해시 라우터.
 *
 * 주소를 `#/process/<이름>` 꼴로 두면 서버 설정 없이(pywebview가 어떤 주소로 띄워도)
 * 새로고침과 뒤로 가기가 된다. 라이브러리 없이 history API만 쓴다.
 *
 * 앱 안에서 몇 번 이동했는지를 history.state.depth에 적어 둔다 — "돌아가기"가
 * 앱 밖(처음 열린 페이지 이전)으로 나가 버리지 않게, depth가 0이면 홈으로 보낸다.
 * 파싱·주소 만들기는 순수 함수라 DOM 없이 테스트한다.
 */

import { isRestoringScroll } from "./scroll.ts";

export type Route =
  | { name: "home" }
  | { name: "process"; process: string }
  | { name: "goal"; goalId: number }
  // 하루 보고서. day가 null이면 가장 최근에 볼 수 있는 날(어제).
  | { name: "report"; day: string | null };

export const HOME: Route = { name: "home" };

const PROCESS_PREFIX = "#/process/";
const GOAL_PREFIX = "#/goal/";
// 목표 id는 양의 정수(서버가 SQLite 정수로 준다). 문자열이 `12abc`나 `0012` 같은 모양이면 같은 목표의 다른 주소가 생기므로 정규형만 받는다.
const GOAL_ID = /^[1-9]\d{0,8}$/;
const REPORT_ROOT = "#/report";
const REPORT_PREFIX = "#/report/";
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

export function parseRoute(hash: string): Route {
  if (hash.startsWith(PROCESS_PREFIX)) {
    const raw = hash.slice(PROCESS_PREFIX.length);
    if (raw) {
      try {
        return { name: "process", process: decodeURIComponent(raw) };
      } catch {
        // 깨진 퍼센트 인코딩이면 홈으로 보낸다.
      }
    }
  }
  if (hash === REPORT_ROOT || hash === REPORT_PREFIX) {
    return { name: "report", day: null };
  }
  if (hash.startsWith(REPORT_PREFIX)) {
    const raw = hash.slice(REPORT_PREFIX.length);
    // 날짜가 틀린 보고서 주소는 홈이 아니라 보고서(가장 최근 날)로 — 보고서를 보러 온 것은 분명하다.
    return { name: "report", day: isCalendarDay(raw) ? raw : null };
  }
  if (hash.startsWith(GOAL_PREFIX)) {
    const raw = hash.slice(GOAL_PREFIX.length);
    if (GOAL_ID.test(raw)) {
      return { name: "goal", goalId: Number(raw) };
    }
  }
  return HOME;
}

export function routeHref(route: Route): string {
  switch (route.name) {
    case "process":
      return `${PROCESS_PREFIX}${encodeURIComponent(route.process)}`;
    case "goal":
      return `${GOAL_PREFIX}${route.goalId}`;
    case "report":
      return route.day === null ? REPORT_ROOT : `${REPORT_PREFIX}${route.day}`;
    default:
      return "#/";
  }
}

export function isSameRoute(a: Route, b: Route): boolean {
  return routeHref(a) === routeHref(b);
}

export function currentRoute(): Route {
  return parseRoute(window.location.hash);
}

function currentDepth(): number {
  const state = window.history.state as { depth?: number } | null;
  return state?.depth ?? 0;
}

/** push: 새 화면으로 이동. pop: 뒤로/앞으로 가기(이전에 있던 기록으로 돌아감). */
export type NavigationKind = "push" | "pop";

type Listener = (kind: NavigationKind) => void;
const listeners = new Set<Listener>();
let listening = false;

function notify(kind: NavigationKind): void {
  for (const listener of [...listeners]) {
    listener(kind);
  }
}

/** 경로가 바뀔 때마다 부른다(이동·뒤로 가기 모두). 돌려받은 함수로 해제한다. */
export function onRouteChange(listener: Listener): () => void {
  if (!listening) {
    listening = true;
    // 해시만 바뀌는 이동도, history.back()도 popstate로 온다.
    window.addEventListener("popstate", () => notify("pop"));
  }
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function navigate(route: Route): void {
  if (isSameRoute(route, currentRoute())) {
    return;
  }
  // 떠나는 기록에 스크롤 위치를 적어 둔다 — 뒤로 돌아왔을 때 복원한다. 복원 중이면 지금
  // 위치는 중간값(짧은 문서에서 밀린 값)이라, 기록에 이미 있는 목표를 덮어쓰지 않는다.
  if (!isRestoringScroll()) {
    saveScroll(window.scrollY);
  }
  window.history.pushState({ depth: currentDepth() + 1 }, "", routeHref(route));
  notify("push");
}

/**
 * 지금 기록에 스크롤 위치를 적는다. 이동(navigate)뿐 아니라 스크롤할 때마다(scroll.ts)
 * 불러서, 뒤로 가기·앞으로 가기로 기록을 옮길 때도 떠나는 기록에 위치가 남아 있게 한다
 * — popstate는 이미 기록이 바뀐 뒤에 오므로 그때는 떠난 기록에 쓸 수 없다.
 */
export function saveScroll(y: number): void {
  window.history.replaceState(
    { ...(window.history.state as object | null), scrollY: y },
    "",
  );
}

/** 지금 기록에 저장돼 있는 스크롤 위치(없으면 맨 위). */
export function savedScroll(): number {
  const state = window.history.state as { scrollY?: number } | null;
  return state?.scrollY ?? 0;
}

/**
 * 앱 안에서 온 길이 있으면 한 단계 뒤로, 없으면(상세 주소를 바로 열었거나 새로
 * 고침한 경우) 홈으로 간다 — 앱 밖으로 나가 버리지 않게.
 */
export function goBack(): void {
  if (currentDepth() > 0) {
    window.history.back();
  } else {
    navigate(HOME);
  }
}

/**
 * route로 가는 링크. 주소(href)를 갖고 있어서 키보드 포커스·스크린 리더에서 링크로
 * 읽히고, 보통의 왼쪽 클릭만 가로채 앱 안에서 이동시킨다.
 */
export function createRouteLink(route: Route): HTMLAnchorElement {
  const link = document.createElement("a");
  link.href = routeHref(route);
  link.addEventListener("click", (event) => {
    if (
      event.defaultPrevented ||
      event.button !== 0 ||
      event.metaKey ||
      event.ctrlKey ||
      event.shiftKey ||
      event.altKey
    ) {
      return;
    }
    event.preventDefault();
    navigate(route);
  });
  return link;
}
