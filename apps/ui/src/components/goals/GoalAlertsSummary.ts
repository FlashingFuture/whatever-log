import { type AlertLike, describeAlert } from "../../lib/goalSettings";
import { createRouteLink } from "../../router/router";
import styles from "./GoalAlertsSummary.module.css";

export interface GoalAlertsSummaryProps {
  goal: { id: number; name: string };
  /** 그 목표의 규칙들(만든 순서, 꺼진 것 포함). */
  alerts: (AlertLike & { id: number; enabled: boolean })[];
  /** 규칙이 있어도 알림이 가지 않는 까닭(기간 밖 — lib/goalAlerts). 없으면 null. */
  note: string | null;
  /** 기간이 끝난 목표. 만들어도 울리지 않으니 "알림 만들기"를 두지 않고, 규칙이 있으면 "알림 보기"로 보낸다. */
  ended: boolean;
}

/** 알림 구역으로 가는 링크의 글자. 끝난 목표에 규칙이 없으면 링크가 없다(만들어도 울리지 않는다). */
function linkLabel(hasRules: boolean, ended: boolean): string | null {
  if (ended) {
    return hasRules ? "알림 보기" : null;
  }
  return hasRules ? "알림 고치기" : "알림 만들기";
}

/**
 * 목표 설정 화면의 목표 하나: 이름, 그 목표의 알림 규칙들(꺼진 것은 흐리게 "꺼짐"), "알림 고치기·만들기"(그 목표의 목표 화면 알림 구역 — 규칙을 고치는
 * 곳은 거기 한 곳이다). 기간이 끝난 목표는 "알림 보기"(규칙이 있을 때만). 보기만 하는 카드다(docs/ui.md "목표 설정").
 */
export function createGoalAlertsSummary(
  props: GoalAlertsSummaryProps,
): HTMLElement {
  const { goal } = props;
  const card = document.createElement("article");
  card.className = styles.card;
  card.setAttribute("aria-label", `${goal.name} 알림`);

  const head = document.createElement("div");
  head.className = styles.head;
  const title = document.createElement("h3");
  title.className = styles.name;
  title.textContent = goal.name; // 사용자가 지은 이름이라 textContent로 넣는다
  head.append(title);
  const label = linkLabel(props.alerts.length > 0, props.ended);
  if (label !== null) {
    const edit = createRouteLink({
      name: "goal",
      goalId: goal.id,
      part: "alerts",
    });
    edit.className = styles.edit;
    edit.textContent = label;
    edit.setAttribute("aria-label", `${goal.name} ${label}`);
    // 15초 갱신으로 다시 그려져도 포커스가 이 링크에 남게(LiveContent).
    edit.dataset.focusKey = `goal-alerts-${goal.id}`;
    head.append(edit);
  }
  card.append(head);

  if (props.note !== null) {
    const note = document.createElement("p");
    note.className = styles.note;
    note.textContent = props.note;
    card.append(note);
  }

  if (props.alerts.length === 0) {
    const empty = document.createElement("p");
    empty.className = styles.muted;
    empty.textContent = "알림이 없어요.";
    card.append(empty);
    return card;
  }
  const list = document.createElement("ul");
  list.className = styles.list;
  for (const alert of props.alerts) {
    const item = document.createElement("li");
    item.className = alert.enabled
      ? styles.rule
      : `${styles.rule} ${styles.off}`;
    // 프로세스 이름이 들어 있어 textContent로만 넣는다
    item.textContent = `${describeAlert(alert)}${alert.enabled ? "" : " · 꺼짐"}`;
    list.append(item);
  }
  card.append(list);
  return card;
}
