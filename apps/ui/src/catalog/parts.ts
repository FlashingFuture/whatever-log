// 모음 화면의 항목들이 같이 쓰는 작은 틀.

import styles from "./Catalog.module.css";

/** 글 한 줄(가운데 칸·본문 자리를 채우는 데 쓴다). */
export function text(content: string): HTMLElement {
  const element = document.createElement("p");
  element.textContent = content;
  return element;
}

/** 여러 요소를 한 줄에 늘어놓는다(단추 모음 등). */
export function row(...children: Node[]): HTMLElement {
  const element = document.createElement("div");
  element.className = styles.row;
  element.append(...children);
  return element;
}

/** 정해 둔 너비의 자리에 넣는다(실제 화면의 옆 칸·카드처럼 폭이 좁은 곳을 흉내 낸다). */
export function sized(width: string, child: Node): HTMLElement {
  const element = document.createElement("div");
  element.style.width = width;
  element.append(child);
  return element;
}
