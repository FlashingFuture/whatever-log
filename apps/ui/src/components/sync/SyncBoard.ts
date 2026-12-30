import type { SyncItem } from "../../api";
import { itemMeta, itemTag, mergeNote } from "../../lib/syncBoard";
import { createIcon } from "../common/Icon";
import { createParagraph } from "../common/Text";
import styles from "./SyncDialog.module.css";

const DRAG_TYPE = "application/x-whatever-sync-item";

export interface SyncBoardProps {
  /** 계획의 모든 목표(이 PC·서버). */
  items: readonly SyncItem[];
  /** "서버와 동기화" 칸에 있는 목표의 키. */
  selection: ReadonlySet<string>;
  /** 적용하는 중 — 누르기·끌기를 막는다. */
  busy: boolean;
  /** 항목을 눌렀거나 반대쪽 칸에 끌어 놓았다(selected: 옮겨 갈 칸이 "서버와 동기화"인가). 선택을 바꾸고 다시 그리는 것은 부르는 쪽이다. */
  onMove: (key: string, selected: boolean) => void;
}

/**
 * 동기화 창의 두 칸 목록: 왼쪽 "서버와 동기화"(선택), 오른쪽 "동기화하지 않음". 항목을 누르면 반대쪽으로 옮기고 끌어 놓아도 된다.
 * 항목에는 올라가는 값(이름·목표 시간·요일)과 합침·가져오기 표시만 있다 — 프로세스·사이트는 나오지 않는다.
 * 옮긴 항목의 단추는 `data-key`로 찾을 수 있다(다시 그린 뒤 포커스를 되돌리는 데 쓴다).
 */
export function createSyncBoard(props: SyncBoardProps): HTMLElement {
  const synced = props.items.filter((entry) => props.selection.has(entry.key));
  const local = props.items.filter((entry) => !props.selection.has(entry.key));
  const board = document.createElement("div");
  board.className = styles.board;
  board.append(
    column(props, {
      title: "서버와 동기화",
      hint: "서버에 올리거나 합치거나 가져올 목표",
      items: synced,
      selected: true,
      emptyText: "동기화할 목표가 없어요. 오른쪽에서 눌러 추가하세요.",
    }),
    column(props, {
      title: "동기화하지 않음",
      hint: "서버로 보내거나 이 PC로 가져오지 않는 목표(다시 열면 언제든 바꿀 수 있어요)",
      items: local,
      selected: false,
      emptyText: "모두 동기화해요.",
    }),
  );
  return board;
}

function column(
  props: SyncBoardProps,
  options: {
    title: string;
    hint: string;
    items: SyncItem[];
    selected: boolean;
    emptyText: string;
  },
): HTMLElement {
  const section = document.createElement("section");
  section.className = styles.panel;
  section.setAttribute("aria-label", options.title);
  const heading = document.createElement("h3");
  heading.className = styles.heading;
  heading.textContent = `${options.title} (${options.items.length})`;
  const list = document.createElement("ul");
  list.className = styles.list;
  if (options.items.length === 0) {
    list.append(
      Object.assign(document.createElement("li"), {
        className: styles.empty,
        textContent: options.emptyText,
      }),
    );
  } else {
    list.append(
      ...options.items.map((entry) => item(props, entry, options.selected)),
    );
  }
  list.addEventListener("dragover", (event) => {
    if (event.dataTransfer?.types.includes(DRAG_TYPE) && !props.busy) {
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
    props.onMove(
      event.dataTransfer?.getData(DRAG_TYPE) ?? "",
      options.selected,
    );
  });
  section.append(heading, createParagraph(options.hint, styles.hint), list);
  return section;
}

function item(
  props: SyncBoardProps,
  itemData: SyncItem,
  selected: boolean,
): HTMLLIElement {
  const li = document.createElement("li");
  li.className = styles.item;
  li.draggable = !props.busy;
  li.addEventListener("dragstart", (event) => {
    event.dataTransfer?.setData(DRAG_TYPE, itemData.key);
    if (event.dataTransfer) {
      event.dataTransfer.effectAllowed = "move";
    }
  });

  const button = document.createElement("button");
  button.type = "button";
  button.className = styles.itemButton;
  button.disabled = props.busy;
  button.dataset.key = itemData.key;
  const text = document.createElement("span");
  text.className = styles.itemText;
  const name = document.createElement("span");
  name.className = styles.itemName;
  name.title = itemData.name;
  name.textContent = itemData.name; // 사용자가 쓴 글이라 textContent로만 넣는다
  const meta = document.createElement("span");
  meta.className = styles.itemMeta;
  meta.textContent = itemMeta(itemData);
  const tag = document.createElement("span");
  tag.className = styles.tag;
  tag.textContent = itemTag(itemData, selected);
  // 칸 사이의 공백 글자: 보이는 글이 이름에 그대로 들어 있는지 재는 검사(axe)가 붙은 칸을 한 단어로 읽지 않게 한다(배치는 CSS가 한다).
  text.append(name, " ", meta, " ", tag);
  const note = selected ? mergeNote(itemData) : null;
  if (note !== null) {
    const noteElement = document.createElement("span");
    noteElement.className = styles.note;
    noteElement.textContent = note;
    text.append(" ", noteElement);
  }
  // 이름은 보이는 글로 시작하고 누르면 할 일을 뒤에 붙인다(음성으로 보이는 글을 말해 누를 수 있게).
  const visible = [name.textContent, meta.textContent, tag.textContent, note]
    .filter((part) => part)
    .join(" ");
  button.setAttribute(
    "aria-label",
    `${visible} — ${selected ? "동기화하지 않기" : "서버와 동기화"}`,
  );
  button.append(text, createIcon(selected ? "close" : "plus", 14));
  button.addEventListener("click", () => props.onMove(itemData.key, !selected));
  li.append(button);
  return li;
}
