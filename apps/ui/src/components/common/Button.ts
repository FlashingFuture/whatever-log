import styles from "./Button.module.css";

/**
 * 단추의 모양(docs/ui.md "디자인 토큰" — 화면 CSS는 단추 모양을 정하지 않고 이것을 고른다).
 * - default: 테두리 단추(보조 동작)
 * - primary: 파란 바탕 — 폼의 저장처럼 그 자리의 주 동작 하나
 * - danger: 빨간 글자·테두리 — 지우기처럼 되돌릴 수 없는 동작
 * - link: 테두리 없는 파란 글자 — 글 사이에 놓는 가벼운 동작(관리 열기, 다시 확인)
 */
export type ButtonVariant = "default" | "primary" | "danger" | "link";

export interface ButtonProps {
  label: string;
  /** 눌린 버튼 자신을 넘긴다 — 팝업을 그 버튼 아래에 띄울 때 쓴다. 폼의 제출 단추는 폼이 submit으로 받으니 없어도 된다. */
  onClick?: (button: HTMLButtonElement) => void;
  variant?: ButtonVariant;
  /** "submit"이면 폼의 제출 단추(Enter로도 눌린다). */
  type?: "button" | "submit";
  disabled?: boolean;
  /** 화살표처럼 글자만으로 뜻이 안 드러날 때 스크린 리더용 이름. */
  ariaLabel?: string;
  /** 토글/선택형 버튼의 선택 상태. 주면 aria-pressed로 나간다. */
  pressed?: boolean;
}

export function createButton(props: ButtonProps): HTMLButtonElement {
  const button = document.createElement("button");
  button.type = props.type ?? "button";
  const variant = props.variant ?? "default";
  button.className =
    variant === "default"
      ? styles.button
      : `${styles.button} ${styles[variant]}`;
  button.textContent = props.label;
  button.disabled = props.disabled ?? false;
  if (props.ariaLabel) {
    button.setAttribute("aria-label", props.ariaLabel);
  }
  if (props.pressed !== undefined) {
    button.setAttribute("aria-pressed", String(props.pressed));
  }
  const { onClick } = props;
  if (onClick) {
    button.addEventListener("click", () => onClick(button));
  }
  return button;
}

/** 버튼들을 테두리를 공유하는 한 덩어리로 묶는다. */
export function createButtonGroup(
  buttons: HTMLElement[],
  ariaLabel?: string,
): HTMLElement {
  const group = document.createElement("div");
  group.className = styles.group;
  group.setAttribute("role", "group");
  if (ariaLabel) {
    group.setAttribute("aria-label", ariaLabel);
  }
  group.append(...buttons);
  return group;
}
