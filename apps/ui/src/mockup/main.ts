// 화면 시안(개발용, docs/ui.md "화면 시안"): 정보 구조(docs/versions/1.0.0.md)의 화면을 실제 컴포넌트·토큰과 모음 화면의 가짜 자료로 그린다.
// `?screen=`으로 고른다. 고른 시안은 컴포넌트·페이지로 옮기고, 이 페이지는 다음 시안을 그릴 때까지 둔다.

import "../styles/global.css";
import { frame } from "./frame";
import { goalScreen, type Layout } from "./goal";
import { homeScreen } from "./home";
import styles from "./Mockup.module.css";

const SCREENS: { id: string; title: string }[] = [
  { id: "home", title: "홈 (오늘 현황)" },
  { id: "menu", title: "햄버거 메뉴 열림" },
  { id: "goal-a", title: "목표 — A안 아래로 이어 붙이기" },
  { id: "goal-b", title: "목표 — B안 구역 탭" },
  { id: "goal-c", title: "목표 — C안 오른쪽 칸" },
];

function index(): HTMLElement {
  const nav = document.createElement("nav");
  nav.className = styles.index;
  nav.setAttribute("aria-label", "시안 목록");
  const heading = document.createElement("h1");
  heading.textContent = "화면 시안";
  nav.append(heading);
  for (const screen of SCREENS) {
    const link = document.createElement("a");
    link.href = `?screen=${screen.id}`;
    link.textContent = screen.title;
    nav.append(link);
  }
  return nav;
}

function render(root: Element, screen: string | null): void {
  if (screen === "home" || screen === "menu") {
    root.replaceChildren(
      frame("home", homeScreen(), { menuOpen: screen === "menu" }),
    );
    return;
  }
  const layout = screen?.match(/^goal-([abc])$/)?.[1] as Layout | undefined;
  if (layout) {
    let destroyPrevious = (): void => {};
    const draw = (selectedId: number | null): void => {
      // 앞 화면의 구간 보기(15초 갱신·키보드 리스너)를 먼저 멈춘다 — 목표를 넘길 때마다 쌓이지 않게.
      destroyPrevious();
      const screen = goalScreen(layout, selectedId, draw);
      destroyPrevious = screen.destroy;
      const main = document.createElement("main");
      main.append(...screen.nodes);
      root.replaceChildren(frame("goals", [main]));
    };
    draw(1);
    return;
  }
  root.replaceChildren(index());
}

const root = document.querySelector("#app");
if (root) {
  render(root, new URLSearchParams(window.location.search).get("screen"));
}
