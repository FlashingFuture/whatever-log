import { createRouteLink } from "../../router/router";
import type { Route } from "../../router/routes";
import styles from "./MenuPanel.module.css";
import { closePopover } from "./Popover";

/** 메뉴 한 줄: 누르면 하는 일, 화면으로 가는 링크, 또는 읽기만 하는 글(로그인한 이메일, 쓸 수 없는 이유). */
export type MenuItem =
  | {
      kind: "action";
      label: string;
      onSelect: () => void;
      tone?: "danger";
      disabled?: boolean;
    }
  | {
      kind: "link";
      label: string;
      route: Route;
      /** 지금 그 화면이면 켜진 것으로 알린다(탭이 없는 화면 — 보고서). */
      current?: boolean;
    }
  | { kind: "note"; text: string };

/** 제목 아래 묶인 줄들(계정 · 목표 · 보고서). 줄이 없는 묶음은 그리지 않는다. */
export interface MenuGroup {
  title: string;
  items: MenuItem[];
}

function renderItem(item: MenuItem): HTMLElement {
  switch (item.kind) {
    case "action": {
      // 메뉴의 줄은 링크든 단추든 같은 모양이다(단추 모양을 고르는 Button이 아니라 메뉴 줄).
      const button = document.createElement("button");
      button.type = "button";
      button.className =
        item.tone === "danger"
          ? `${styles.item} ${styles.danger}`
          : styles.item;
      button.textContent = item.label;
      button.disabled = item.disabled ?? false;
      button.addEventListener("click", () => {
        // 메뉴를 닫고(포커스는 메뉴 단추로) 일을 한다 — 창을 여는 일이면 창이 포커스를 가져간다.
        closePopover({ restoreFocus: true });
        item.onSelect();
      });
      return button;
    }
    case "link": {
      const link = createRouteLink(item.route);
      link.className = styles.item;
      link.textContent = item.label;
      if (item.current) {
        link.setAttribute("aria-current", "page");
      }
      // 화면을 옮기므로 포커스는 돌려놓지 않는다.
      link.addEventListener("click", () => closePopover());
      return link;
    }
    case "note": {
      const note = document.createElement("p");
      note.className = styles.note;
      note.textContent = item.text;
      return note;
    }
  }
}

/**
 * 햄버거 메뉴의 내용: 묶음마다 제목과 줄들. 무엇을 넣을지는 부르는 쪽(앱 틀)이 정한다 — 항목을 더할 때 이 파일을 고치지 않는다.
 * 팝업(`togglePopover`) 안에 넣어 쓰고, 처음 포커스는 첫 번째로 누를 수 있는 줄로 간다.
 */
export function createMenuPanel(groups: MenuGroup[]): HTMLElement {
  const panel = document.createElement("div");
  panel.className = styles.panel;
  for (const group of groups) {
    if (group.items.length === 0) {
      continue;
    }
    const section = document.createElement("section");
    section.className = styles.group;
    const title = document.createElement("h2");
    title.className = styles.title;
    title.textContent = group.title;
    section.append(title, ...group.items.map(renderItem));
    panel.append(section);
  }
  panel
    .querySelector<HTMLElement>("a, button:not(:disabled)")
    ?.setAttribute("data-autofocus", "true");
  return panel;
}
