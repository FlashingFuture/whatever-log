// 목표 설정 화면의 순수 로직: 알림 규칙을 목표별로 묶고, 알림이 가지 않는 목표(기간 밖)를 알린다. DOM·hub를 모른다(lib 층).

import { type PeriodLike, periodStatus } from "./goalPeriod.ts";

export interface GoalAlertGroup<G, A> {
  goal: G;
  alerts: A[];
  /** 규칙이 있어도 알림이 가지 않는 까닭(기간이 아직 시작하지 않았거나 끝났다). 없으면 null. */
  note: string | null;
}

/**
 * 목표마다 그 목표의 규칙(받은 순서 — 만든 순서). 목표는 받은 순서이되 기간이 끝난 목표는 뒤로 보낸다(지금 알림이 가는 목표를 먼저 본다).
 * 목록에 없는 목표의 규칙은 버린다(그새 지워진 목표).
 */
export function alertGroups<
  G extends PeriodLike & { id: number },
  A extends { goal_id: number },
>(
  goals: readonly G[],
  alerts: readonly A[],
  today: string,
): GoalAlertGroup<G, A>[] {
  const groups = goals.map((goal) => {
    const status = periodStatus(goal, today);
    return {
      goal,
      alerts: alerts.filter((alert) => alert.goal_id === goal.id),
      ended: status === "ended",
      note:
        status === "ended"
          ? "기간이 끝난 목표라 알림이 가지 않아요."
          : status === "upcoming"
            ? "기간이 시작되면 알려요."
            : null,
    };
  });
  return [
    ...groups.filter((group) => !group.ended),
    ...groups.filter((group) => group.ended),
  ].map(({ goal, alerts: rules, note }) => ({ goal, alerts: rules, note }));
}
