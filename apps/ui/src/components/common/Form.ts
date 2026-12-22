import { ApiError, type FieldError } from "../../api";
import { errorText, HUB_UNREACHABLE_TEXT } from "../../lib/errorText";
import { createButton } from "./Button";
import styles from "./Form.module.css";

/**
 * 모든 폼(목표·알림·보고서 일정·보고서 알림)이 쓰는 틀: 맨 위 오류 배너, 칸(라벨 + 입력 + 칸별 오류), 저장·취소 줄, 저장 중 잠금.
 * 규칙은 서버가 검증하므로 서버가 돌려준 칸별 오류를 그 칸 옆에 그대로 보여 준다(여기서 규칙을 다시 구현하지 않는다).
 * 입력 칸도 아래의 `create…` 함수로 만들어, 폼마다 남의 CSS를 빌리지 않고 같은 모양을 쓴다.
 */
export interface FormKit {
  form: HTMLFormElement;
  banner: HTMLElement;
  /**
   * 칸 하나(라벨 + 입력 + 오류 자리)를 만든다. field는 서버가 오류를 알려 주는 칸 이름이다.
   * 서버가 다른 이름으로 알려 주는 오류도 이 칸 아래에 보이려면 `errorsOf`에 그 이름을 적는다(기간 칸의 시작일·종료일).
   */
  field: (
    field: string,
    label: string,
    control: HTMLElement,
    options?: { errorsOf?: readonly string[] },
  ) => HTMLElement;
  /** 저장·취소 버튼 줄. 화면에 그대로 놓인 폼(설정 화면)은 닫을 것이 없어 onCancel 없이 저장 버튼만 둔다. */
  actions: (submitLabel: string, onCancel?: () => void) => HTMLElement;
  /** 저장 요청을 보낸다: 버튼을 잠그고, 실패하면 칸별 오류를 보여 주고 다시 누를 수 있게 되돌린다. */
  submit: (save: () => Promise<void>) => void;
}

let formCount = 0;

/**
 * 폼 하나의 id 접두사(`goal-form-3`). 라벨·오류 문구를 입력 칸과 id로 잇는데, 같은 폼이 한 문서에 둘 이상 있어도(모음 화면, 겹쳐 연 모달)
 * 라벨이 다른 폼의 칸에 이어지지 않게 폼마다 번호를 붙인다.
 */
function formIdPrefix(name: string): string {
  formCount += 1;
  return `${name}-${formCount}`;
}

/** 폼 하나를 만든다. name은 칸 id의 접두사(`goal-form` → `goal-form-3-name`)다. */
export function createForm(name: string): FormKit {
  const idPrefix = formIdPrefix(name);
  const form = document.createElement("form");
  form.className = styles.form;
  form.noValidate = true; // 브라우저의 검증 말풍선 대신 서버 검증 결과를 보여 준다

  const banner = document.createElement("p");
  banner.className = styles.banner;
  banner.setAttribute("role", "alert");
  banner.hidden = true;
  form.append(banner);

  const slots = new Map<string, HTMLElement>();
  // 오류가 걸린 입력 요소. 오류 문구와 이어 주고(aria-describedby) 오류가 있는 동안 aria-invalid를 켠다 — 스크린 리더 사용자가 입력 칸으로 돌아왔을 때도 알 수 있게.
  const controls = new Map<string, HTMLElement>();
  let submitButton: HTMLButtonElement | null = null;
  let submitLabel = "";

  /** 앞서 보인 오류(맨 위 문장·칸별 문장·aria-invalid)를 모두 지운다. */
  function clearErrors(): void {
    for (const slot of new Set(slots.values())) {
      slot.hidden = true;
      slot.textContent = "";
    }
    for (const control of controls.values()) {
      control.removeAttribute("aria-invalid");
    }
    banner.hidden = true;
  }

  function showErrors(errors: readonly FieldError[], fallback: string): void {
    clearErrors();
    const unplaced: string[] = [];
    for (const error of errors) {
      const slot = slots.get(error.field);
      if (slot) {
        controls.get(error.field)?.setAttribute("aria-invalid", "true");
        slot.hidden = false;
        slot.textContent = slot.textContent
          ? `${slot.textContent} ${error.message}`
          : error.message;
      } else {
        unplaced.push(error.message);
      }
    }
    // 이 폼에 없는 칸의 오류(예: 개수 상한)나 칸 목록이 없는 오류는 맨 위에 모아 보여 준다.
    if (errors.length === 0 || unplaced.length > 0) {
      banner.hidden = false;
      banner.textContent = unplaced.length > 0 ? unplaced.join(" ") : fallback;
    }
  }

  return {
    form,
    banner,
    field(field, label, control, options) {
      const wrapper = document.createElement("div");
      wrapper.className = styles.field;
      const labelElement = document.createElement("label");
      labelElement.textContent = label;
      if (
        control instanceof HTMLInputElement ||
        control instanceof HTMLSelectElement
      ) {
        control.id = `${idPrefix}-${field}`;
        labelElement.htmlFor = control.id;
      }
      const error = document.createElement("p");
      error.className = styles.error;
      error.setAttribute("role", "alert");
      error.hidden = true;
      error.id = `${idPrefix}-${field}-error`;
      // 오류를 걸 요소: 입력·선택 칸은 그 자신, 요일 같은 묶음은 그 묶음, 체크박스를 감싼 라벨은 안의 체크박스.
      const target =
        control instanceof HTMLLabelElement
          ? (control.querySelector("input") ?? control)
          : control;
      target.setAttribute("aria-describedby", error.id);
      // 다른 이름으로 오는 오류(errorsOf)도 이 칸의 오류 자리에 쓰고, 이 칸을 aria-invalid로 표시한다.
      for (const name of [field, ...(options?.errorsOf ?? [])]) {
        slots.set(name, error);
        controls.set(name, target);
      }
      wrapper.append(labelElement, control, error);
      return wrapper;
    },
    actions(label, onCancel) {
      submitLabel = label;
      const submit = createButton({
        label,
        type: "submit",
        variant: "primary",
      });
      submitButton = submit;
      const row = document.createElement("div");
      row.className = styles.actions;
      if (onCancel) {
        row.append(createButton({ label: "취소", onClick: onCancel }));
      }
      row.append(submit);
      return row;
    },
    submit(save) {
      // 다시 보내면 지난 실패의 오류부터 지운다 — 화면에 그대로 남는 폼(설정 화면)은 성공해도 사라지지 않아, 지우지 않으면 오류와 성공이 함께 보인다.
      clearErrors();
      const button = submitButton;
      if (button) {
        button.disabled = true;
        button.textContent = "저장 중…";
      }
      save()
        .catch((error: unknown) => {
          // hub가 준 사유는 그대로, 연결 실패 같은 브라우저 예외(영어 문구)는 한국어 기본 문장으로(docs/ui.md).
          showErrors(
            error instanceof ApiError ? error.fields : [],
            errorText(error, HUB_UNREACHABLE_TEXT),
          );
        })
        .finally(() => {
          // 모달의 폼은 성공하면 장면이 바뀌어 사라지고, 화면에 남는 폼은 다시 저장할 수 있게 되돌린다.
          if (button) {
            button.disabled = false;
            button.textContent = submitLabel;
          }
        });
    },
  };
}

/** 값 목록에서 고르는 <select>. 현재 값이 목록에 없어도(옛 값) 사라지지 않게 하나 더 보여 준다. */
/** 글자 입력 칸. 숫자만 받는 칸(분)은 `numeric`으로 숫자 자판을 띄운다 — 값 검증은 서버가 한다. */
export function createTextInput(
  value: string,
  options: { numeric?: boolean } = {},
): HTMLInputElement {
  const input = document.createElement("input");
  input.type = "text";
  if (options.numeric) {
    input.inputMode = "numeric";
  }
  input.className = styles.input;
  input.autocomplete = "off";
  input.value = value;
  return input;
}

/** 시각(HH:MM) 입력 칸. */
export function createTimeInput(value: string): HTMLInputElement {
  const input = document.createElement("input");
  input.type = "time";
  input.className = styles.input;
  input.value = value;
  return input;
}

/** 값 목록에서 고르는 <select>. 현재 값이 목록에 없어도(옛 값) 사라지지 않게 하나 더 보여 준다. */
export function createSelect(
  options: readonly { value: string; label: string }[],
  current: string,
): HTMLSelectElement {
  const select = document.createElement("select");
  select.className = styles.input;
  for (const option of options) {
    const element = document.createElement("option");
    element.value = option.value;
    element.textContent = option.label; // 프로세스 이름 같은 값이라 textContent로만 넣는다
    select.append(element);
  }
  if (!options.some((option) => option.value === current)) {
    const stale = document.createElement("option");
    stale.value = current;
    stale.textContent = current;
    select.append(stale);
  }
  select.value = current;
  return select;
}

/** 글을 붙인 체크박스. 라벨은 칸(`field`)에 넣고, 값은 돌려준 input에서 읽는다. */
export function createCheckbox(
  text: string,
  checked: boolean,
): { input: HTMLInputElement; label: HTMLLabelElement } {
  const input = document.createElement("input");
  input.type = "checkbox";
  input.checked = checked;
  const label = document.createElement("label");
  label.append(input, ` ${text}`);
  return { input, label };
}

/** 요일 토글 버튼 줄(월=0 … 일=6). 고른 요일 집합은 돌려준 selected가 들고 있다. */
export function createWeekdayToggles(
  labels: readonly string[],
  selected: Set<number>,
): HTMLElement {
  const group = document.createElement("div");
  group.className = styles.weekdays;
  group.setAttribute("role", "group");
  group.setAttribute("aria-label", "적용 요일");
  labels.forEach((label, day) => {
    group.append(
      createButton({
        label,
        pressed: selected.has(day),
        onClick: (button) => {
          if (selected.has(day)) {
            selected.delete(day);
          } else {
            selected.add(day);
          }
          button.setAttribute("aria-pressed", String(selected.has(day)));
        },
      }),
    );
  });
  return group;
}

/** 칸 사이에 두는 작은 안내 글(시간대·알림 방식 설명). 안에 체크박스 같은 요소를 더 넣어도 된다. */
export function createFormHint(text = ""): HTMLParagraphElement {
  const hint = document.createElement("p");
  hint.className = styles.hint;
  hint.textContent = text;
  return hint;
}
