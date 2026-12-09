import { saveReflection } from "../../api";
import { errorText, HUB_UNREACHABLE_TEXT } from "../../lib/errorText";
import { MAX_REFLECTION_LENGTH } from "../../lib/report";
import styles from "./ReflectionEditor.module.css";

export interface ReflectionEditorProps {
  day: string;
  /** 지금 저장된 회고(없으면 null). */
  initial: string | null;
}

export interface ReflectionEditor {
  element: HTMLElement;
  /** 저장하지 않은 글이 있으면 지금 저장한다(화면을 떠날 때). 결과는 기다리지 않는다. */
  flush: () => void;
}

/**
 * 보고서의 회고: 보고서에서 사용자가 고칠 수 있는 유일한 칸이다. "저장"을 누르거나 입력 칸을 벗어나면 저장하고(같은 글이면 보내지 않는다),
 * 화면을 떠날 때 저장하지 않은 글이 있으면 마저 보낸다. 비우고 저장하면 회고가 지워진다. 이 PC에만 저장되고 서버로 가지 않는다.
 */
export function createReflectionEditor(
  props: ReflectionEditorProps,
): ReflectionEditor {
  const root = document.createElement("section");
  root.className = styles.section;
  root.setAttribute("aria-label", "회고");

  const label = document.createElement("label");
  label.className = styles.label;
  label.htmlFor = `reflection-${props.day}`;
  label.textContent = "회고";
  const hint = document.createElement("p");
  hint.className = styles.hint;
  hint.textContent =
    "보고서는 작성한 뒤 바뀌지 않아요. 여기 적는 회고만 언제든 고칠 수 있어요. 이 PC에만 저장돼요.";

  const input = document.createElement("textarea");
  input.id = `reflection-${props.day}`;
  input.className = styles.input;
  input.rows = 5;
  input.maxLength = MAX_REFLECTION_LENGTH;
  input.placeholder = "어제를 돌아보며 남기고 싶은 말을 적어 보세요.";
  input.value = props.initial ?? "";

  const footer = document.createElement("div");
  footer.className = styles.footer;
  const count = document.createElement("span");
  count.className = styles.count;
  const status = document.createElement("span");
  status.className = styles.status;
  status.setAttribute("role", "status");
  const save = document.createElement("button");
  save.type = "button";
  save.className = styles.save;
  save.textContent = "회고 저장";
  footer.append(count, status, save);

  root.append(label, hint, input, footer);

  // 마지막으로 저장된 글(서버에 있는 것). 같은 글이면 다시 보내지 않는다.
  let saved = props.initial ?? "";
  // 보내는 중인 글. "회고 저장"을 누르면 입력 칸이 먼저 포커스를 잃어(blur) 저장이 나간다 — 그 응답 전에 오는 클릭이 같은 글을 또 보내지 않게.
  let sending: string | null = null;
  // 가장 최근에 보낸 저장의 번호 — 늦게 온 예전 저장의 결과가 최근 결과를 덮지 않게.
  let latest = 0;

  function updateCount(): void {
    count.textContent = `${input.value.length} / ${MAX_REFLECTION_LENGTH}`;
    save.disabled = input.value === saved || input.value === sending;
  }

  function submit(): void {
    const text = input.value;
    if (text === saved || text === sending) {
      return;
    }
    sending = text;
    const id = ++latest;
    status.textContent = "저장 중…";
    status.classList.remove(styles.error);
    input.removeAttribute("aria-invalid");
    saveReflection(props.day, text.trim() === "" ? null : text)
      .then((result) => {
        saved = text;
        if (sending === text) {
          sending = null;
        }
        if (id === latest) {
          status.textContent =
            result.reflection === null ? "회고를 지웠어요." : "저장했어요.";
          updateCount();
        }
      })
      .catch((error: unknown) => {
        if (sending === text) {
          sending = null; // 실패한 글은 다시 보낼 수 있게
        }
        if (id === latest) {
          status.textContent = `저장하지 못했어요: ${errorText(error, HUB_UNREACHABLE_TEXT)}`;
          status.classList.add(styles.error);
          input.setAttribute("aria-invalid", "true");
        }
      });
  }

  input.addEventListener("input", () => {
    status.textContent = "";
    updateCount();
  });
  input.addEventListener("blur", submit);
  // 입력 칸 안의 방향키가 바깥(화면의 단축키)으로 새지 않게(docs/ui.md 6)
  input.addEventListener("keydown", (event) => event.stopPropagation());
  save.addEventListener("click", submit);
  updateCount();

  return { element: root, flush: submit };
}
