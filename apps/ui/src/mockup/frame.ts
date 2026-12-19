// 시안의 앱 틀: 상단 막대(☰ · whatever.log · 홈 · 목표 · 상태 칩)와 햄버거 메뉴(계정 · 목표 · 보고서). docs/versions/1.0.0.md "정보 구조 — 앱 틀".

import styles from "./Mockup.module.css";

export type Tab = "home" | "goals";

const MENU: { title: string; items: string[] }[] = [
  { title: "계정", items: ["계정 관리", "기기 관리", "로그아웃"] },
  { title: "목표", items: ["목표 동기화", "목표 설정"] },
  { title: "보고서", items: ["보고서", "보고서 설정"] },
];

function link(
  text: string,
  href: string,
  className: string,
): HTMLAnchorElement {
  const anchor = document.createElement("a");
  anchor.className = className;
  anchor.href = href;
  anchor.textContent = text;
  return anchor;
}

/** 햄버거 메뉴(왼쪽에서 덮어 열린다). 시안이라 항목은 어디로도 가지 않는다. */
function menu(onClose: () => void): HTMLElement[] {
  const scrim = document.createElement("div");
  scrim.className = styles.scrim;
  scrim.addEventListener("click", onClose);
  const drawer = document.createElement("nav");
  drawer.className = styles.drawer;
  drawer.setAttribute("aria-label", "메뉴");
  for (const group of MENU) {
    const box = document.createElement("div");
    box.className = styles.menuGroup;
    const title = document.createElement("p");
    title.className = styles.menuTitle;
    title.textContent = group.title;
    box.append(
      title,
      ...group.items.map((item) => link(item, "#", styles.menuItem)),
    );
    drawer.append(box);
  }
  const foot = document.createElement("p");
  foot.className = styles.menuFoot;
  foot.textContent = "user@example.com · 브라우저에서 열기";
  drawer.append(foot);
  return [scrim, drawer];
}

/** 상단 막대와 그 아래 내용을 묶는다. `menuOpen`이면 메뉴가 열린 모습으로 그린다. */
export function frame(
  tab: Tab,
  content: Node[],
  options: { menuOpen?: boolean } = {},
): HTMLElement {
  const root = document.createElement("div");
  const bar = document.createElement("header");
  bar.className = styles.topbar;
  const hamburger = document.createElement("button");
  hamburger.type = "button";
  hamburger.className = styles.hamburger;
  hamburger.setAttribute("aria-label", "메뉴");
  hamburger.textContent = "☰";
  const brand = document.createElement("span");
  brand.className = styles.brand;
  brand.textContent = "whatever.log";
  const tabs = document.createElement("nav");
  tabs.className = styles.tabs;
  tabs.setAttribute("aria-label", "화면");
  const home = link("홈", "?screen=home", styles.tab);
  // 목표 화면은 앱으로 옮겼다(시안에서 지웠다) — 개발 서버의 앱 화면으로 간다(hub가 떠 있어야 내용이 보인다).
  const goals = link("목표", "./#/goals", styles.tab);
  (tab === "home" ? home : goals).setAttribute("aria-current", "page");
  tabs.append(home, goals);
  const chip = document.createElement("span");
  chip.className = styles.chip;
  chip.textContent = "동기화 오류";
  bar.append(hamburger, brand, tabs, chip);

  const overlay: HTMLElement[] = [];
  function toggle(open: boolean): void {
    for (const element of overlay.splice(0)) element.remove();
    if (open) {
      overlay.push(...menu(() => toggle(false)));
      root.append(...overlay);
    }
  }
  hamburger.addEventListener("click", () => toggle(overlay.length === 0));
  root.append(bar, ...content);
  if (options.menuOpen) toggle(true);
  return root;
}
