// 화면 시안(개발용, docs/ui.md "화면 시안"): 정보 구조(docs/versions/1.0.0.md)의 화면을 실제 컴포넌트·토큰과 모음 화면의 가짜 자료로 그린다.
// `?screen=`으로 고른다. 고른 시안은 컴포넌트·페이지로 옮기고 여기서 지운다 — 홈·메뉴 시안은 앱으로 옮겼다(1.0.0 #3 3·4단계).
// 다음 시안을 그릴 때 SCREENS에 줄을 더하고 render에서 그린다.

import "../styles/global.css";
import styles from "./Mockup.module.css";

const SCREENS: { id: string; title: string }[] = [];

function index(): HTMLElement {
  const nav = document.createElement("nav");
  nav.className = styles.index;
  nav.setAttribute("aria-label", "시안 목록");
  const heading = document.createElement("h1");
  heading.textContent = "화면 시안";
  nav.append(heading);
  if (SCREENS.length === 0) {
    const empty = document.createElement("p");
    empty.className = styles.muted;
    empty.textContent = "지금 견줄 시안이 없어요.";
    nav.append(empty);
  }
  for (const screen of SCREENS) {
    const link = document.createElement("a");
    link.href = `?screen=${screen.id}`;
    link.textContent = screen.title;
    nav.append(link);
  }
  return nav;
}

const root = document.querySelector("#app");
if (root) {
  root.replaceChildren(index());
}
