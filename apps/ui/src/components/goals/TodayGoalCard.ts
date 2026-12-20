import { formatDuration } from "../../lib/format";
import type { Achievement } from "../../lib/goalSelection";
import { createRouteLink } from "../../router/router";
import { createProgressBar } from "../common/ProgressBar";
import styles from "./TodayGoalCard.module.css";

export interface TodayGoalCardProps {
  goal: { id: number; name: string; active_seconds: number };
  /** 오늘의 달성률. 오늘이 목표를 적용하지 않는 요일이면 null. */
  rate: Achievement | null;
  /** "어제까지 3일 연속 달성"(없으면 null — 그 줄을 뺀다). */
  streak: string | null;
  /** "다음 알림 · …"(오늘 남은 알림이 없으면 null). */
  nextAlert: string | null;
}

/**
 * 홈의 목표 하나의 오늘: 이름(누르면 그 목표의 목표 화면), 달성률과 막대, 목표량 대비 시간, 연속 달성, 다음 알림 마감. 읽기만 하는 카드다 —
 * 고치는 일은 목표 화면에서 한다(docs/ui.md "홈").
 */
export function createTodayGoalCard(props: TodayGoalCardProps): HTMLElement {
  const { goal, rate } = props;
  const card = document.createElement("article");
  card.className = styles.card;
  card.setAttribute("aria-label", `${goal.name} 오늘`);

  const title = document.createElement("h3");
  title.className = styles.name;
  const link = createRouteLink({ name: "goal", goalId: goal.id });
  link.className = styles.link;
  link.textContent = goal.name; // 사용자가 지은 이름이라 textContent로 넣는다
  // 15초 갱신으로 카드가 다시 그려져도 포커스가 이 링크에 남게(LiveContent).
  link.dataset.focusKey = `home-goal-${goal.id}`;
  title.append(link);

  const value = document.createElement("p");
  value.className = styles.value;
  value.textContent = rate === null ? "-" : `${rate.percent}%`;

  const detail = document.createElement("p");
  detail.className = styles.muted;
  detail.textContent =
    rate === null
      ? `오늘은 목표를 적용하지 않는 날이에요 · ${formatDuration(goal.active_seconds)}`
      : `목표 ${formatDuration(rate.targetSeconds)} 중 ${formatDuration(rate.achievedSeconds)}${rate.basis === "device" ? " · 현 기기 기준" : ""}`;

  card.append(title, value);
  if (rate !== null) {
    card.append(createProgressBar(`${goal.name} 달성률`, rate.percent));
  }
  card.append(detail);
  for (const line of [props.streak, props.nextAlert]) {
    if (line !== null) {
      const element = document.createElement("p");
      element.className = styles.muted;
      element.textContent = line;
      card.append(element);
    }
  }
  return card;
}
