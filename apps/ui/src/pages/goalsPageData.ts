// 목표 화면의 현황이 쓰는 자료를 hub에서 받는다(그리지 않는다 — 그리기는 components/goals/GoalOverview).
// 목표 화면만 보는 자료라 저장소를 두지 않는다(docs/ui.md "상태 전략" — 목표 목록만 저장소에서 받는다).

import {
  fetchGoalProgress,
  fetchGoalTotals,
  fetchSiteUsage,
  fetchTodayAlerts,
  fetchUsage,
  type Goal,
} from "../api";
import type { GoalSites, OverviewData } from "../components/goals/GoalOverview";
import { loadLaunchable } from "../components/usage/LaunchButton";
import {
  domainsByBrowser,
  goalSiteRows,
  inBrowserOrder,
} from "../lib/goalOverview";
import { dayRange } from "../lib/goalSelection";
import type { Period } from "../lib/period";
import type { GoalsStore } from "../state/goalsStore";

/**
 * 구간의 현황 자료를 한 번에 받는다. 사용량과 목표 목록은 꼭 있어야 해서 못 받으면 던지고(현황 자리가 오류를 보인다),
 * 나머지는 못 받아도 현황을 보이게 null·빈 값으로 둔다. 보고서 자리는 받는 방식이 달라(늦으면 기다리지 않는다) 화면이 따로 채운다.
 */
export async function loadOverviewData(
  period: Period,
  goals: GoalsStore,
): Promise<Omit<OverviewData, "report">> {
  const { from, to } = dayRange(period.start, period.end);
  const [goalList, usage, progress, totals, todayAlerts, launchable] =
    await Promise.all([
      goals.load(),
      fetchUsage(period.start, period.end),
      // 목표 진행을 못 불러와도 사용 현황은 보여 준다.
      fetchGoalProgress(period.start, period.end).catch(() => null),
      // 다른 기기의 합계를 못 받아도(서버·네트워크) 이 PC의 값은 그대로 보여 준다 — "전체"만 "-"가 된다.
      fetchGoalTotals(from, to).catch(() => null),
      // "오늘의 알림"은 보고 있는 구간과 무관하게 오늘 기준이다. 못 받으면 카드만 빠진다.
      fetchTodayAlerts().catch(() => null),
      // 실행 ▶를 붙일 프로세스들. 못 받으면 단추만 빠진다.
      loadLaunchable(),
    ]);
  return { goals: goalList, usage, progress, totals, todayAlerts, launchable };
}

/** 목표 하나에 연결한 브라우저마다 그 구간의 사이트별 사용량을 받아 연결한 도메인만 고른다. 한 브라우저가 실패해도 나머지는 그대로 보인다. */
export async function loadGoalSites(
  goal: Goal,
  period: Period,
): Promise<GoalSites> {
  if (goal.sites.length === 0) {
    return { rows: [], failed: [] };
  }
  const grouped = [...domainsByBrowser(goal.sites)];
  const rows: GoalSites["rows"] = [];
  const failed: string[] = [];
  await Promise.all(
    grouped.map(async ([browser, domains]) => {
      try {
        const usage = await fetchSiteUsage(browser, period.start, period.end);
        rows.push(
          ...goalSiteRows(domains, usage.by_site).map((row) => ({
            ...row,
            browser,
          })),
        );
      } catch {
        failed.push(browser);
      }
    }),
  );
  return {
    rows: inBrowserOrder(
      rows,
      grouped.map(([browser]) => browser),
    ),
    failed,
  };
}
