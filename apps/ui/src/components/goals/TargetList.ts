// 목표 연결 관리(GoalProcesses)의 조각: 대상 한 줄, 끌어 놓을 수 있는 칸, "다른 목표에 연결됨" 목록.
// 어느 칸에 무엇을 놓을지·누르면 무엇을 할지는 부르는 쪽이 정한다 — 여기는 그리기와 끌어 놓기만 한다.

import {
  decodeTarget,
  encodeTarget,
  type LinkTarget,
  type ProcessSplit,
  targetKey,
} from "../../lib/processPick";
import { createIcon } from "../common/Icon";
import styles from "./GoalProcesses.module.css";

const DRAG_TYPE = "application/x-whatever-target";

/**
 * 대상(프로세스 또는 브라우저의 사이트) 한 줄: 누르면 onMove(target, link), 끌면 반대쪽 칸에 놓을 수 있다.
 * 단추는 `data-key`(targetKey)로 찾을 수 있다 — 다시 그린 뒤 포커스를 돌려주는 데 쓴다. 단추를 함께 돌려줘 부르는 쪽이 막거나 꾸밀 수 있다.
 */
export function createTargetItem(
  target: LinkTarget,
  link: boolean,
  options: {
    busy: boolean;
    onMove: (target: LinkTarget, link: boolean) => void;
  },
): { li: HTMLLIElement; button: HTMLButtonElement } {
  const li = document.createElement("li");
  li.className = styles.item;
  li.draggable = !options.busy;
  li.addEventListener("dragstart", (event) => {
    event.dataTransfer?.setData(DRAG_TYPE, encodeTarget(target));
    if (event.dataTransfer) {
      event.dataTransfer.effectAllowed = "move";
    }
  });

  const button = document.createElement("button");
  button.type = "button";
  button.className = styles.itemButton;
  button.disabled = options.busy;
  button.dataset.key = targetKey(target);
  const action = link ? "연결" : "연결 해제";
  const name = document.createElement("span");
  name.className = styles.itemName;
  if (target.kind === "process") {
    button.setAttribute("aria-label", `${target.process} ${action}`);
    name.title = target.process;
    name.textContent = target.process; // OS에서 온 값이라 textContent로만 넣는다
    button.append(name);
  } else {
    // 이름은 보이는 글(도메인·브라우저)을 그대로 품는다 — 음성 입력은 보이는 글을 말해 누른다.
    button.setAttribute(
      "aria-label",
      `${target.site.domain} ${target.site.browser} ${action}`,
    );
    name.title = `${target.site.domain} · ${target.site.browser}`;
    name.textContent = target.site.domain;
    const tag = document.createElement("span");
    tag.className = styles.browserTag;
    tag.textContent = target.site.browser;
    button.append(name, " ", tag); // 공백은 flex라 그려지지 않고, 글로 읽을 때 두 이름이 붙지 않게 한다
  }
  button.append(createIcon(link ? "plus" : "close", 14));
  button.addEventListener("click", () => options.onMove(target, link));
  li.append(button);
  return { li, button };
}

/**
 * 끌어 놓을 수 있는 칸 하나: 제목(개수 — `data-counted="no"`인 줄은 세지 않는다), 안내, 목록(비면 emptyText).
 * 끌어 온 대상은 accepts가 받는다고 할 때만 onDrop으로 넘긴다(같은 칸의 것·다른 목표의 것은 거른다).
 */
export function createTargetPanel(options: {
  title: string;
  hint: string;
  items: HTMLLIElement[];
  emptyText: string;
  busy: boolean;
  accepts: (target: LinkTarget) => boolean;
  onDrop: (target: LinkTarget) => void;
}): HTMLElement {
  const section = document.createElement("section");
  section.className = styles.panel;
  section.setAttribute("aria-label", options.title);

  const heading = document.createElement("h3");
  heading.className = styles.heading;
  const count = options.items.filter(
    (item) => item.dataset.counted !== "no",
  ).length;
  heading.textContent = `${options.title} (${count})`;
  const hintElement = document.createElement("p");
  hintElement.className = styles.hint;
  hintElement.textContent = options.hint;

  const list = document.createElement("ul");
  list.className = styles.list;
  if (options.items.length === 0) {
    const empty = document.createElement("li");
    empty.className = styles.empty;
    empty.textContent = options.emptyText;
    list.append(empty);
  } else {
    list.append(...options.items);
  }

  list.addEventListener("dragover", (event) => {
    if (event.dataTransfer?.types.includes(DRAG_TYPE) && !options.busy) {
      event.preventDefault();
      section.setAttribute("data-over", "true");
    }
  });
  list.addEventListener("dragleave", (event) => {
    if (!list.contains(event.relatedTarget as Node | null)) {
      section.removeAttribute("data-over");
    }
  });
  list.addEventListener("drop", (event) => {
    event.preventDefault();
    section.removeAttribute("data-over");
    const target = decodeTarget(event.dataTransfer?.getData(DRAG_TYPE) ?? "");
    if (target && !options.busy && options.accepts(target)) {
      options.onDrop(target);
    }
  });

  section.append(heading, hintElement, list);
  return section;
}

/** 다른 목표에 연결된 프로세스·사이트를 어느 목표 것인지와 함께 흐리게 늘어놓는다(옮길 수 없다). 없으면 null. */
export function createTakenList(split: ProcessSplit): HTMLElement | null {
  const others = [
    ...split.takenByOthers.map(({ process, goalName }) => ({
      label: process,
      title: process,
      goalName,
    })),
    ...split.takenSitesByOthers.map(({ site, goalName }) => ({
      label: site.domain,
      title: `${site.domain} · ${site.browser}`,
      goalName,
    })),
  ];
  if (others.length === 0) {
    return null;
  }
  const section = document.createElement("section");
  section.className = styles.others;
  section.setAttribute("aria-label", "다른 목표에 연결된 프로세스");
  const heading = document.createElement("h3");
  heading.className = styles.heading;
  heading.textContent = "다른 목표에 연결됨";
  const list = document.createElement("ul");
  list.className = styles.othersList;
  for (const { label, title, goalName } of others) {
    const li = document.createElement("li");
    li.className = styles.otherItem;
    const name = document.createElement("span");
    name.className = styles.itemName;
    name.textContent = label;
    name.title = title;
    const owner = document.createElement("span");
    owner.className = styles.owner;
    owner.textContent = `→ ${goalName}`;
    li.append(name, owner);
    list.append(li);
  }
  section.append(heading, list);
  return section;
}
