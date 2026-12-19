import { createButton } from "./Button";
import styles from "./StatusView.module.css";

/** 상태 조각이 보여 줄 세 모습. 문장은 부르는 쪽이 고르고(비어 있음은 그 화면의 사정이라 기본 문장이 없다), 모양은 이 부품이 정한다. */
export type StatusViewProps =
  | {
      state: "loading";
      /** 무엇을 불러오는지 밝히고 싶을 때(예: "보고서를 불러오는 중…"). 없으면 "불러오는 중…". */
      text?: string;
    }
  | {
      state: "empty";
      /** 비어 있는 이유와 다음에 할 일을 알리는 글. */
      text: string;
      /** 다음 단계로 이어 주는 버튼. 주기 갱신으로 다시 그려지는 자리면 focusKey를 줘 포커스가 이어지게 한다(PeriodView의 data-focus-key). */
      action: { label: string; onClick: () => void; focusKey?: string };
    }
  | {
      state: "error";
      /** 실패한 까닭(사용자에게 보일 문장). 앞에 "불러오지 못했습니다:"가 붙는다. */
      message: string;
      onRetry: () => void;
    };

/**
 * 내용 대신 들어가는 자리 — 불러오는 중·비어 있음·오류. 화면과 모달이 이 셋을 각자 만들지 않고 이 부품을 써서,
 * 새 화면도 같은 모양을 얻는다.
 *
 * 불러오는 중에는 `role="status"`를 붙이지 않는다 — 주기 갱신마다 다시 만들어지는 자리(느린 hub에서 상세 화면의 사이트 목록)가
 * 사용자가 아무것도 하지 않아도 되풀이해 읽히게 된다. 기다리는 중임은 그 자리를 감싼 쪽이 `aria-busy`로 알린다(보고서 화면).
 */
export function createStatusView(props: StatusViewProps): HTMLElement {
  switch (props.state) {
    case "loading":
      return loadingView(props.text ?? "불러오는 중…");
    case "empty":
      return emptyView(props.text, props.action);
    case "error":
      return errorView(props.message, props.onRetry);
  }
}

function loadingView(text: string): HTMLElement {
  const root = document.createElement("p");
  root.className = styles.loading;
  root.textContent = text;
  return root;
}

function emptyView(
  text: string,
  action: { label: string; onClick: () => void; focusKey?: string },
): HTMLElement {
  const root = document.createElement("div");
  root.className = styles.empty;
  const button = createButton({
    label: action.label,
    onClick: () => action.onClick(),
  });
  if (action.focusKey !== undefined) {
    button.dataset.focusKey = action.focusKey;
  }
  root.append(statusText(text), button);
  return root;
}

function errorView(message: string, onRetry: () => void): HTMLElement {
  const root = document.createElement("div");
  root.className = styles.error;
  // hub가 콜드 스타트로 늦게 뜨면 desktop은 이 화면을 보여준 채로 창을 연다
  // (apps/desktop/__main__.py의 _wait_for_hub_port 타임아웃 처리). hub는
  // 백그라운드에서 계속 재시도되니, 다시 열지 않고도 재시도할 방법이 있어야
  // 한다.
  const text = statusText(`불러오지 못했습니다: ${message}`);
  // 실패는 기다리던 사람이 알아야 하는 일이라 바로 읽힌다(다른 화면의 오류 문장과 같다).
  text.setAttribute("role", "alert");
  root.append(
    text,
    createButton({ label: "다시 시도", onClick: () => onRetry() }),
  );
  return root;
}

function statusText(text: string): HTMLParagraphElement {
  const paragraph = document.createElement("p");
  paragraph.className = styles.text;
  paragraph.textContent = text;
  return paragraph;
}
