// 두 칸 목록(연결 관리)을 다시 그릴 때 보던 자리를 잇는다 — 바깥 영역과 칸마다의 스크롤 위치.
// 칸은 `section[aria-label]` 안의 `ul`이고, 다시 그린 뒤 같은 이름의 칸에 위치를 돌려준다.

/** 다시 그리기 전후로 이어 줄 스크롤 위치: 모달 본문과 각 칸(목록)의 것. */
export interface ScrollState {
  outer: number;
  lists: Record<string, number>;
}

/** outer(스크롤되는 바깥 영역)와 그 안의 칸들의 스크롤 위치를 읽는다. */
export function readScroll(outer: HTMLElement): ScrollState {
  const lists: Record<string, number> = {};
  for (const section of outer.querySelectorAll<HTMLElement>(
    "section[aria-label]",
  )) {
    const list = section.querySelector<HTMLElement>("ul");
    if (list) {
      lists[section.getAttribute("aria-label") ?? ""] = list.scrollTop;
    }
  }
  return { outer: outer.scrollTop, lists };
}

/** readScroll로 읽어 둔 위치를 새로 그린 outer에 되돌린다(칸은 이름으로 짝을 맞춘다). */
export function restoreScroll(outer: HTMLElement, state: ScrollState): void {
  outer.scrollTop = state.outer;
  for (const section of outer.querySelectorAll<HTMLElement>(
    "section[aria-label]",
  )) {
    const top = state.lists[section.getAttribute("aria-label") ?? ""];
    const list = section.querySelector<HTMLElement>("ul");
    if (list && top !== undefined) {
      list.scrollTop = top;
    }
  }
}

/** 이 요소를 스크롤시키는 가장 가까운 조상(없으면 문서) — 조각 하나만 다시 그릴 때 위치를 읽고 돌려줄 곳. */
export function scrollParent(element: HTMLElement): HTMLElement {
  for (
    let parent = element.parentElement;
    parent;
    parent = parent.parentElement
  ) {
    const overflowY = getComputedStyle(parent).overflowY;
    if (overflowY === "auto" || overflowY === "scroll") {
      return parent;
    }
  }
  return document.documentElement;
}
