/**
 * 화면 전환(홈·보고서 ↔ 프로세스·목표 상세)을 위한 가벼운 해시 라우터.
 *
 * 주소를 `#/process/<이름>` 꼴로 두면 서버 설정 없이(pywebview가 어떤 주소로 띄워도)
 * 새로고침과 뒤로 가기가 된다. 라이브러리 없이 history API만 쓴다.
 *
 * 앱 안에서 몇 번 이동했는지를 history.state.depth에 적어 둔다 — "돌아가기"가
 * 앱 밖(처음 열린 페이지 이전)으로 나가 버리지 않게, depth가 0이면 홈으로 보낸다.
 * 화면마다의 주소 모양은 화면 표(routes.ts)가 정한다.
 */

import { HOME, parseRoute, type Route, routeHref } from "./routes.ts";
import { isRestoringScroll } from "./scroll.ts";

// 주소 해석·만들기는 화면 표(routes.ts)에 있다. 여기서는 이동·기록만 다룬다.
export { HOME, parseRoute, type Route, routeHref };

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

const replaceListeners = new Set<() => void>();

/**
 * replaceRoute로 주소만 바뀔 때마다 부른다(화면은 그대로다). 앱 틀이 켜진 탭·뒤로 가기를 새 주소에 맞출 때 쓴다 — 홈에서 캐러셀로 목표를
 * 고르면 주소가 목표 화면이 되므로 목표 탭이 켜져야 한다. 돌려받은 함수로 해제한다.
 */
export function onRouteReplace(listener: () => void): () => void {
  replaceListeners.add(listener);
  return () => {
    replaceListeners.delete(listener);
  };
}

/**
 * 지금 기록의 주소만 route로 바꾼다 — 화면을 다시 그리지 않고(onRouteChange로 알리지 않는다) 기록도 늘리지 않는다. 한 화면 안에서
 * 고른 것을 주소에 남길 때 쓴다(목표 화면의 캐러셀: 넘길 때마다 화면을 새로 그리면 캐러셀의 포커스가 지워지고, 기록을 늘리면 "뒤로"가
 * 넘긴 목표들을 하나씩 되짚는다). 새로 고침하거나 다른 화면에서 돌아오면 이 주소로 연다.
 */
export function replaceRoute(route: Route): void {
  if (isSameRoute(route, currentRoute())) {
    return;
  }
  window.history.replaceState(window.history.state, "", routeHref(route));
  for (const listener of [...replaceListeners]) {
    listener();
  }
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
