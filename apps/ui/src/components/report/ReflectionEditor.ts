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
  /** 저장하지 않은 글이 있으면 지금 저장 줄에 맡긴다(화면을 떠날 때). 결과는 기다리지 않는다. */
  flush: () => void;
}

// 날짜마다 마지막으로 맡긴 저장(끝나면 다음을 보낸다). 화면을 떠났다 돌아오면 편집기가 새로 만들어지므로, 같은 날의 저장 순서는 편집기 밖에서 지킨다 —
// 이전 편집기가 떠나며 맡긴 글이 새 편집기의 글보다 나중에 저장되지 않게.
const lastSaveByDay = new Map<string, Promise<unknown>>();

function saveInOrder(
  day: string,
  text: string,
): ReturnType<typeof saveReflection> {
  const previous = lastSaveByDay.get(day) ?? Promise.resolve();
  const request = previous
    .catch(() => undefined)
    .then(() => saveReflection(day, text.trim() === "" ? null : text));
  lastSaveByDay.set(day, request);
  void request
    .catch(() => undefined)
    .then(() => {
      if (lastSaveByDay.get(day) === request) {
        lastSaveByDay.delete(day);
      }
    });
  return request;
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

  // 저장은 한 번에 하나씩 보낸다 — hub는 요청을 나란히 처리하고 회고는 조건 없이 덮어쓰므로, 겹쳐 보내면 먼저 보낸 글이 나중에 저장될 수 있다.
  // 마지막으로 저장된 글(hub에 있는 것).
  let saved = props.initial ?? "";
  // 보내는 중인 글. "회고 저장"을 누르면 입력 칸이 먼저 포커스를 잃어(blur) 저장이 나간다 — 그 응답 전에 오는 클릭이 같은 글을 또 보내지 않게.
  let sending: string | null = null;
  // 보내는 중에 새로 들어온 마지막 글. 지금 요청이 끝나면 이어서 보낸다(중간 글은 건너뛴다).
  let pending: string | null = null;

  // 지금 요청과 대기 중인 글까지 끝나면 저장돼 있을 글 — 입력이 이것과 같으면 보낼 것이 없다.
  function expected(): string {
    return pending ?? sending ?? saved;
  }

  function updateCount(): void {
    count.textContent = `${input.value.length} / ${MAX_REFLECTION_LENGTH}`;
    save.disabled = input.value === expected();
  }

  function submit(): void {
    const text = input.value;
    if (text === expected()) {
      return;
    }
    if (sending !== null) {
      // 보내는 중인 글과 같으면 대기를 비우고, 다르면(이전에 저장된 글로 되돌린 경우도) 끝난 뒤 보낸다.
      pending = text === sending ? null : text;
      updateCount();
      return;
    }
    send(text);
  }

  function send(text: string): void {
    sending = text;
    status.textContent = "저장 중…";
    status.classList.remove(styles.error);
    input.removeAttribute("aria-invalid");
    updateCount();
    saveInOrder(props.day, text)
      .then((result) => {
        saved = text;
        sending = null;
        if (!sendPending()) {
          status.textContent =
            result.reflection === null ? "회고를 지웠어요." : "저장했어요.";
          updateCount();
        }
      })
      .catch((error: unknown) => {
        sending = null; // 실패한 글은 다시 보낼 수 있게
        if (!sendPending()) {
          status.textContent = `저장하지 못했어요: ${errorText(error, HUB_UNREACHABLE_TEXT)}`;
          status.classList.add(styles.error);
          input.setAttribute("aria-invalid", "true");
          updateCount();
        }
      });
  }

  // 대기 중인 글이 있으면 이어서 보낸다. 보냈으면 true(결과 문구는 그 요청이 정한다).
  function sendPending(): boolean {
    const next = pending;
    pending = null;
    if (next === null || next === saved) {
      return false;
    }
    send(next);
    return true;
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

  return {
    element: root,
    flush() {
      submit();
      // 보내는 중이라 기다리던 글은 지금 날짜의 줄에 맡긴다 — 화면을 떠난 뒤 다시 와서 쓴 글이 이 글보다 먼저 줄을 서지 않게.
      const waiting = pending;
      pending = null;
      if (waiting !== null) {
        void saveInOrder(props.day, waiting).catch(() => undefined);
      }
    },
  };
}
