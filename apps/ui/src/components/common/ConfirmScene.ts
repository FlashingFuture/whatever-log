import { errorText, HUB_UNREACHABLE_TEXT } from "../../lib/errorText";
import { createButton } from "./Button";
import styles from "./ConfirmScene.module.css";

export interface ConfirmSceneProps {
  /** 묻는 말("이 알림을 삭제하시겠습니까?"). */
  question: string;
  /** 하면 무엇이 일어나는지(무엇이 사라지고 무엇이 남는지). */
  detail: string;
  /** 확인 단추의 글자. 기본 "삭제". */
  confirmLabel?: string;
  /** 되돌리기 어려운 일로 칠할지. 기본 true(옮기기처럼 되돌릴 수 있는 일이면 false). */
  danger?: boolean;
  /** 확인하면 하는 일. 실패하면(거부) 장면 안에 오류를 보이고 다시 누를 수 있게 한다. */
  onConfirm: () => Promise<void>;
  /** onConfirm이 끝난 뒤(장면을 닫거나 앞 장면으로 돌아간다). */
  onDone: () => void;
  /** 취소(장면을 닫거나 앞 장면으로 돌아간다). */
  onCancel: () => void;
}

function paragraph(text: string, className: string): HTMLParagraphElement {
  const element = document.createElement("p");
  element.className = className;
  element.textContent = text;
  return element;
}

/**
 * 모달의 "정말 할까요" 장면(묻는 말 · 무엇이 일어나는지 · 취소/확인): 목표·알림 삭제, 보고서 메일 옮기기·그만 받기가 함께 쓴다.
 * 누르는 동안 확인 단추를 잠그고, 실패하면 hub의 사유를 장면 안에 보여 다시 누를 수 있게 한다. 장면을 띄우는 것(`Modal.show`)은 부르는 쪽이 한다.
 */
export function createConfirmScene(props: ConfirmSceneProps): HTMLElement {
  const scene = document.createElement("div");
  scene.className = styles.scene;
  const error = paragraph("", styles.error);
  error.hidden = true;
  error.setAttribute("role", "alert");

  const confirm = createButton({
    variant: props.danger === false ? "default" : "danger",
    label: props.confirmLabel ?? "삭제",
    onClick: (button) => {
      button.disabled = true;
      // 다시 누른 요청이 진행 중인데 앞 실패의 사유가 남아 있으면 이번 요청도 실패한 것처럼 보인다.
      error.hidden = true;
      error.textContent = "";
      props
        .onConfirm()
        .then(props.onDone)
        .catch((failure: unknown) => {
          error.hidden = false;
          error.textContent = errorText(failure, HUB_UNREACHABLE_TEXT);
          button.disabled = false;
          // 잠그는 동안 포커스가 body로 빠졌다 — 키보드로 바로 다시 누를 수 있게 단추로 돌려준다.
          button.focus();
        });
    },
  });
  const actions = document.createElement("div");
  actions.className = styles.actions;
  actions.append(
    createButton({ label: "취소", onClick: props.onCancel }),
    confirm,
  );
  scene.append(
    paragraph(props.question, styles.question),
    paragraph(props.detail, styles.detail),
    error,
    actions,
  );
  return scene;
}
