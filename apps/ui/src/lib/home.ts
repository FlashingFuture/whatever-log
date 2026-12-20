// 홈(오늘 현황)에 무엇을 어떤 글자로 보일지 고르는 순수 로직(lib 층). 숫자와 상태는 hub가 주고, 여기는 고르고 글자로 옮기기만 한다(docs/ui.md "홈").

import { type PeriodLike, periodStatus } from "./goalPeriod.ts";
import { chipFor, type StatusLike } from "./syncStatus.ts";
import {
  detailText,
  NOTIFIER_STOPPED_TEXT,
  type TodayAlertLike,
  targetText,
} from "./todayAlerts.ts";

/** "오늘 많이 쓴 프로세스"에 보일 개수. */
export const HOME_TOP_PROCESSES = 5;

/**
 * 오늘 카드를 둘 목표(hub가 준 순서 그대로): 기간이 없거나 오늘이 기간 안인 목표. 시작 전·끝난 목표는 오늘 할 것이 없어 뺀다
 * (목표 화면의 캐러셀은 시작 전 목표도 보인다 — 만들어 두고 연결하는 곳이라서).
 */
export function todayGoals<T extends PeriodLike>(
  goals: readonly T[],
  today: string,
): T[] {
  return goals.filter((goal) => {
    const status = periodStatus(goal, today);
    return status === "none" || status === "active";
  });
}

/** 이 목표의 오늘 알림 중 아직 진행 중인 가장 이른 것(hub가 마감 시각 순으로 준다). 없으면 null. */
export function nextAlert<T extends TodayAlertLike>(
  alerts: readonly T[],
  goalId: number,
): T | null {
  return (
    alerts.find(
      (alert) => alert.goal_id === goalId && alert.state === "pending",
    ) ?? null
  );
}

/** 카드 아래의 다음 알림 한 줄(예: "다음 알림 · Code.exe 23:00까지 60/90분"). */
export function nextAlertText(alert: TodayAlertLike): string {
  return `다음 알림 · ${targetText(alert)} ${detailText(alert)}`;
}

/** 어제 보고서에 적힌 연속 달성(어제까지). 보고서가 없거나 그 목표가 없거나 0이면 null — 글자를 보이지 않는다. */
export function streakText(streak: number | null): string | null {
  return streak !== null && streak > 0
    ? `어제까지 ${streak}일 연속 달성`
    : null;
}

/** 홈 "손볼 것"의 한 줄. */
export interface HomeNotice {
  title: string;
  detail: string;
}

/**
 * 오늘 손볼 것: 알림 에이전트가 멈췄으면 하나, 동기화가 주의·오류면(상단 칩이 노랑·빨강일 때) 하나. 모르는 것(받지 못함)은 넣지 않는다 — 없는 문제를 만들지 않게.
 */
export function homeNotices(
  notifierRunning: boolean | null,
  sync: StatusLike | null,
  now: Date,
): HomeNotice[] {
  const notices: HomeNotice[] = [];
  if (notifierRunning === false) {
    notices.push({
      title: "알림 에이전트가 멈췄어요",
      detail: NOTIFIER_STOPPED_TEXT,
    });
  }
  const chip = sync === null ? null : chipFor(sync, now);
  if (chip !== null && (chip.tone === "warn" || chip.tone === "bad")) {
    notices.push({ title: chip.label, detail: chip.detail });
  }
  return notices;
}
