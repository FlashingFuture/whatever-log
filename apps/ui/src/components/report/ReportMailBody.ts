import type { MailSubscriptionState } from "../../api";
import {
  describeSubscription,
  endedReasonText,
  liveSubscription,
} from "../../lib/mailSubscription";
import { createButton } from "../common/Button";
import { createIconButton } from "../common/IconButton";
import { createStatusView } from "../common/StatusView";
import { createParagraph } from "../common/Text";
import styles from "./ReportMailBody.module.css";
import { localZone, type ReportMailData } from "./reportMailData";

/** 구역의 단추가 부르는 동작. 무엇을 할지는 부르는 쪽(ReportMailSettings)이 정한다 — 여기는 그리기만 한다. */
export interface ReportMailActions {
  /** hub·서버에 닿지 못했을 때의 다시 시도. */
  onRetry: () => void;
  /** 신청·수정 폼을 연다(구독이 없으면 신청, 있으면 수정). */
  onOpenForm: () => void;
  /** 켜고 끄기. 누른 단추를 받아 요청 동안 잠근다. */
  onToggle: (button: HTMLButtonElement) => void;
  /** "그만 받기" 확인을 연다. */
  onStop: () => void;
  /** 시험 메일 보내기. 누른 단추를 받아 요청 동안 잠근다. */
  onTest: (button: HTMLButtonElement) => void;
}

/** 구역의 틀(내용을 세로로 늘어놓는다). 구역과 모음 화면이 같은 틀에 내용을 넣는다. */
export function createReportMailFrame(): HTMLDivElement {
  const frame = document.createElement("div");
  frame.className = styles.mail;
  return frame;
}

/**
 * 보고서 메일 구역의 내용을 그린다: 안내, 그 아래 구독 한 줄과 단추(살아 있을 때) 또는 까닭과 "보고서 받기"(없거나 끝났을 때), 그리고 마지막 결과 문장(notice).
 * 로그인하지 않았거나 서버에 닿지 못했으면 그 까닭만 보인다.
 */
export function createReportMailBody(
  data: ReportMailData,
  notice: string,
  actions: ReportMailActions,
): HTMLElement[] {
  const body: HTMLElement[] = [
    createParagraph(
      "정한 일정에 목표 하나의 달성도(모든 기기 합계)를 메일로 받아요. 보고서는 한 목표만 받을 수 있어요.",
      styles.hint,
    ),
  ];
  const { mail } = data;
  if (!mail.ok) {
    body.push(
      mail.signedOut
        ? createParagraph(
            "보고서 메일은 로그인한 뒤, 목표를 서버와 동기화하면 받을 수 있어요.",
            styles.empty,
          )
        : // 서버·hub에 닿지 못했다 — 다른 실패처럼 사유와 다시 시도(문장 앞에 "불러오지 못했어요:"가 붙는다).
          createStatusView({
            state: "error",
            message: mail.message,
            onRetry: actions.onRetry,
          }),
    );
    return body;
  }
  if (liveSubscription(mail.state.subscription) !== null) {
    body.push(...liveView(data, mail.state, actions));
  } else {
    body.push(...noSubscriptionView(data, mail.state, actions));
  }
  if (notice) {
    const status = createParagraph(notice, styles.hint);
    status.setAttribute("role", "status");
    body.push(status);
  }
  return body;
}

/** 구독이 없거나 끝났을 때: 까닭, 옛 일정 안내, "보고서 받기"(고를 목표가 있을 때), 매일 자리가 찼다는 안내. */
function noSubscriptionView(
  data: ReportMailData,
  state: MailSubscriptionState,
  actions: ReportMailActions,
): HTMLElement[] {
  const { subscription } = state;
  const body: HTMLElement[] = [
    createParagraph(
      // 끝난 구독이면 왜 끝났는지 알리고 새로 신청하게 한다.
      subscription !== null
        ? endedReasonText(subscription.ended_reason)
        : "신청한 보고서 메일이 없어요.",
      styles.empty,
    ),
  ];
  if (data.legacy.size > 0) {
    body.push(
      createParagraph(
        "이 PC에 저장해 둔 일정이 있어요. 신청하면 그 일정으로 서버에 옮겨지고, 이 PC의 일정은 지워져요.",
        styles.hint,
      ),
    );
  }
  if (data.legacyFailed.size > 0) {
    body.push(
      createParagraph(
        "이 PC에 저장해 둔 일정 일부를 불러오지 못했어요. 그 목표로 신청하면 먼저 다시 확인해요.",
        styles.hint,
      ),
    );
  }
  if (data.goals.length === 0) {
    body.push(
      createParagraph(
        "받을 목표가 없어요. 목표를 먼저 만들어 주세요.",
        styles.hint,
      ),
    );
  } else {
    body.push(
      createButton({
        label: subscription === null ? "보고서 받기" : "다시 신청",
        onClick: actions.onOpenForm,
      }),
    );
  }
  if (!state.daily_available) {
    body.push(
      createParagraph(
        "지금은 매일 보고서의 자리가 다 찼어요. 매주나 매달로 신청할 수 있어요.",
        styles.hint,
      ),
    );
  }
  return body;
}

/** 살아 있는 구독: 한 줄(목표·일정·상태)과 수정·켜고 끄기·그만 받기, 그 아래 시험 메일. */
function liveView(
  data: ReportMailData,
  state: MailSubscriptionState,
  actions: ReportMailActions,
): HTMLElement[] {
  const live = liveSubscription(state.subscription);
  if (live === null) {
    return [];
  }
  const list = document.createElement("ul");
  list.className = styles.list;
  const item = document.createElement("li");
  item.className = styles.row;
  const label = document.createElement("span");
  label.className =
    live.status === "active" ? styles.label : `${styles.label} ${styles.off}`;
  // 목표 이름은 사용자가 지은 것이라 textContent로만 넣는다. 이 PC에 없는 목표면(다른 PC에서 신청) 그렇게 적는다.
  label.textContent = `${live.goal_name ?? "다른 PC의 목표"} · ${describeSubscription(live, localZone())}`;
  const buttons = document.createElement("span");
  buttons.className = styles.actions;
  // 수정 폼은 받을 목표를 골라야 한다 — 이 PC에 고를 목표가 없으면(다른 PC에서 신청했고 여기엔 목표가 없다) 단추 대신 까닭을 적는다.
  // 켜고 끄기·그만 받기는 목표를 고르지 않으니 그대로 둔다.
  const editable = data.goals.length > 0;
  if (editable) {
    buttons.append(
      createIconButton({
        icon: "pencil",
        label: "보고서 메일 수정",
        onClick: actions.onOpenForm,
      }),
    );
  }
  buttons.append(
    createButton({
      label: live.status === "active" ? "끄기" : "켜기",
      onClick: actions.onToggle,
    }),
    createIconButton({
      icon: "trash",
      label: "보고서 그만 받기",
      tone: "danger",
      onClick: actions.onStop,
    }),
  );
  item.append(label, buttons);
  list.append(item);
  const test = createButton({
    label: "시험 메일 보내기",
    onClick: actions.onTest,
  });
  if (!editable) {
    return [
      list,
      createParagraph(
        "이 PC에는 받을 수 있는 목표가 없어 일정을 고칠 수 없어요. 목표를 만들고 서버와 동기화하면 고칠 수 있어요. 끄기·그만 받기는 여기서 할 수 있어요.",
        styles.hint,
      ),
      test,
    ];
  }
  return [list, test];
}
