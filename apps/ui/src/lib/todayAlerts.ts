// 홈 "오늘의 알림"을 화면에 보이는 글자로 바꾸는 순수 로직(lib 층). 상태(채움·진행 중·놓침)는 hub가 알림 에이전트와 같은 규칙으로 정해 주고,
// 여기는 고르고 보여 주기만 한다(docs/goals.md).

export type TodayAlertStateLike = "met" | "pending" | "missed";

export interface TodayAlertLike {
  goal_id: number;
  goal_name: string;
  target_process: string | null;
  deadline: string;
  min_minutes: number;
  active_minutes: number;
  state: TodayAlertStateLike;
  notified: boolean;
}

/** 알림 에이전트가 멈췄을 때의 안내(목표 화면의 "오늘의 알림" 카드와 홈의 "손볼 것"이 같이 쓴다). */
export const NOTIFIER_STOPPED_TEXT =
  "알림 에이전트가 멈춰 있어 지금은 알림이 가지 않아요. 시작 메뉴의 whatever.log로 다시 시작할 수 있어요.";

/** 줄에 붙는 상태 이름. 색에만 기대지 않도록 늘 글자로 보인다. */
export const STATE_LABELS: Record<TodayAlertStateLike, string> = {
  met: "채움",
  pending: "진행 중",
  missed: "놓침",
};

/** 홈에서 고른 목표의 규칙만(목표 전체를 보는 중이면 모두). 순서는 hub가 준 마감 시각 순 그대로다. */
export function alertsForGoal<T extends TodayAlertLike>(
  alerts: readonly T[],
  goalId: number | null,
): T[] {
  return goalId === null
    ? [...alerts]
    : alerts.filter((alert) => alert.goal_id === goalId);
}

/**
 * 카드에 무엇을 보일지: 오늘 적용되는 규칙이 있으면 목록(`list`), 보는 범위(목표 전체 / 고른 목표)에 규칙이 하나도 없으면 알림을 만들러 가는 안내
 * (`noRules` — 알림 기능이 있다는 것부터 보이게), 규칙은 있지만 오늘 적용되는 것이 없으면(꺼짐·다른 요일) 한 줄(`noneToday`).
 */
export function cardKind(
  todayCount: number,
  goalsWithRules: readonly number[],
  goalId: number | null,
): "list" | "noRules" | "noneToday" {
  if (todayCount > 0) {
    return "list";
  }
  const hasRules =
    goalId === null
      ? goalsWithRules.length > 0
      : goalsWithRules.includes(goalId);
  return hasRules ? "noneToday" : "noRules";
}

/** 무엇에 대한 규칙인지: 대상이 프로세스면 그 이름, 아니면 "목표 전체". */
export function targetText(alert: TodayAlertLike): string {
  return alert.target_process ?? "목표 전체";
}

/**
 * 상태를 풀어 쓴 한 줄. 채움은 "5/5분", 진행 중은 "23:00까지 2/5분", 놓침은 "23:00까지 2/5분 · 알림 보냄"(알렸을 때만 덧붙인다).
 * 분은 내림한 값이라, 채움이어도 활성 분이 최소 분과 같게 보일 수 있다.
 */
export function detailText(alert: TodayAlertLike): string {
  const amount = `${alert.active_minutes}/${alert.min_minutes}분`;
  if (alert.state === "met") {
    return amount;
  }
  const until = `${alert.deadline}까지 ${amount}`;
  return alert.state === "missed" && alert.notified
    ? `${until} · 알림 보냄`
    : until;
}
