import type { SyncItem, SyncResult } from "../../api";
import { errorLines, resultSummary } from "../../lib/syncBoard";
import { createButton } from "../common/Button";
import { createParagraph } from "../common/Text";
import styles from "./SyncDialog.module.css";

/**
 * 동기화 창의 결과 장면: 몇 개를 올리고 합치고 가져왔는지, 올리지 못한 목표와 그 사유, 앞으로는 에이전트가 반영한다는 안내와 "닫기".
 * "닫기"는 창이 열릴 때 포커스를 받는다(`data-autofocus`).
 */
export function createSyncResultView(props: {
  items: readonly SyncItem[];
  result: SyncResult;
  onClose: () => void;
}): HTMLElement {
  const root = document.createElement("div");
  root.className = styles.root;
  root.append(createParagraph(resultSummary(props.result), styles.summary));
  const problems = errorLines(props.items, props.result);
  if (problems.length > 0) {
    const list = document.createElement("ul");
    list.className = styles.errors;
    for (const line of problems) {
      list.append(
        Object.assign(document.createElement("li"), { textContent: line }),
      );
    }
    root.append(
      createParagraph("올리지 못한 목표가 있어요.", styles.error),
      list,
    );
  }
  const close = createButton({ label: "닫기", onClick: props.onClose });
  close.dataset.autofocus = "true";
  root.append(
    createParagraph(
      "이 PC에서 바꾸는 목표와 날짜별 달성 시간은 동기화 에이전트가 실행 중일 때 서버에 반영돼요.",
      styles.note,
    ),
    close,
  );
  return root;
}
