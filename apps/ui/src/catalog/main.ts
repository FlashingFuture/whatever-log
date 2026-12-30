// 컴포넌트 모음 화면(개발용, docs/ui.md "컴포넌트 모음 화면"): 컴포넌트마다 여러 모습을 가짜 자료로 한 화면에 늘어놓는다.
// 디자인을 바꿀 때 한눈에 견주고, 화면 시험(e2e/catalog.spec.ts)이 항목마다 스크린샷을 기준 그림과 견준다.

import "../styles/global.css";
import styles from "./Catalog.module.css";
import { APP_ENTRIES } from "./entries/app";
import { COMMON } from "./entries/common";
import { GOAL_ENTRIES } from "./entries/goals";
import { PERIOD_ENTRIES } from "./entries/period";
import { REPORT_ENTRIES } from "./entries/report";
import { SYNC_ENTRIES } from "./entries/sync";
import { USAGE_ENTRIES } from "./entries/usage";
import type { CatalogEntry } from "./types";

const GROUPS: { title: string; entries: CatalogEntry[] }[] = [
  { title: "공용", entries: COMMON },
  { title: "사용 시간", entries: USAGE_ENTRIES },
  { title: "목표·알림", entries: GOAL_ENTRIES },
  { title: "구간", entries: PERIOD_ENTRIES },
  { title: "보고서", entries: REPORT_ENTRIES },
  { title: "동기화", entries: SYNC_ENTRIES },
  { title: "앱 알림·창", entries: APP_ENTRIES },
];

function renderEntry(entry: CatalogEntry): HTMLElement {
  const section = document.createElement("section");
  section.id = entry.id;
  section.className = styles.entry;
  section.dataset.catalogEntry = entry.id;
  if (entry.interactive) {
    section.dataset.interactive = "true";
  }
  const title = document.createElement("h2");
  title.className = styles.entryTitle;
  title.textContent = entry.title;
  const states = document.createElement("div");
  states.className = styles.states;
  for (const state of entry.states) {
    const figure = document.createElement("figure");
    figure.className = state.wide
      ? `${styles.state} ${styles.wide}`
      : styles.state;
    const caption = document.createElement("figcaption");
    caption.className = styles.stateName;
    caption.textContent = state.name;
    figure.append(caption, state.render());
    states.append(figure);
  }
  section.append(title, states);
  return section;
}

/**
 * 항목 하나만 그린다(`?only=<id>`). 화면 시험이 항목마다 이렇게 따로 띄워 찍는다 — 한 화면에 모두 늘어놓으면 위 항목의 높이가 조금만 바뀌어도
 * 아래 항목들이 소수점 픽셀만큼 밀려 글자 가장자리가 달라지고, 바꾸지 않은 항목의 스크린샷까지 어긋난다.
 */
function renderOnly(root: Element, id: string): void {
  const entry = GROUPS.flatMap((group) => group.entries).find(
    (candidate) => candidate.id === id,
  );
  root.replaceChildren(entry ? renderEntry(entry) : `없는 항목: ${id}`);
}

function renderCatalog(root: Element): void {
  const page = document.createElement("div");
  page.className = styles.page;
  const toc = document.createElement("nav");
  toc.className = styles.toc;
  toc.setAttribute("aria-label", "컴포넌트 목록");
  const main = document.createElement("main");
  const heading = document.createElement("h1");
  heading.textContent = "컴포넌트 모음";
  main.append(heading);
  for (const group of GROUPS) {
    const groupTitle = document.createElement("p");
    groupTitle.className = styles.groupTitle;
    groupTitle.textContent = group.title;
    toc.append(groupTitle);
    for (const entry of group.entries) {
      const link = document.createElement("a");
      link.href = `#${entry.id}`;
      link.textContent = entry.title;
      toc.append(link);
      main.append(renderEntry(entry));
    }
  }
  page.append(toc, main);
  root.replaceChildren(page);
}

const root = document.querySelector("#catalog");
if (root) {
  const only = new URLSearchParams(window.location.search).get("only");
  if (only === null) {
    renderCatalog(root);
  } else {
    renderOnly(root, only);
  }
}
