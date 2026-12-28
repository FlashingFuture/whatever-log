// 목표 화면의 현황(구간을 따르고 15초마다 다시 그려진다)을 그리는 조각들. 받는 일은 화면(GoalsPage)이 하고, 여기는 받은 것을 그리고
// 누른 것을 화면에 알리기만 한다 — 목표 전체의 현황, 목표 하나의 현황, 고른 목표를 찾을 수 없을 때.

import type {
  Goal,
  GoalProgressResponse,
  GoalTotals,
  RangeUsage,
  SiteUsage,
  TodayAlerts,
} from "../../api";
import { goalProcessRows, goalTargets } from "../../lib/goalOverview";
import { maxOf } from "../../lib/stats";
import { createRouteLink, HOME } from "../../router/router";
import { createDashboard } from "../common/Dashboard";
import { createStatusView } from "../common/StatusView";
import { createParagraph } from "../common/Text";
import { createGoalTargetColumn } from "../usage/GoalTargetColumn";
import { createColumnChart, createUsageChart } from "../usage/UsageChart";
import { createUsageSummary } from "../usage/UsageSummary";
import styles from "./GoalOverview.module.css";
import { createTodayAlerts } from "./TodayAlerts";

/** 현황을 그리는 데 쓰는, 한 번의 조회로 받은 것. */
export interface OverviewData {
  /** 가장 최근 목표 목록(종료된 목표 포함). */
  goals: readonly Goal[];
  usage: RangeUsage;
  /** 못 받았으면 null — 사용 현황은 그대로 보인다. */
  progress: GoalProgressResponse | null;
  /** 다른 기기 합계를 못 받았으면 null — "전체"만 "-"가 된다. */
  totals: GoalTotals | null;
  /** "오늘의 알림"(구간과 무관하게 오늘 기준). 못 받았으면 카드만 빠진다. */
  todayAlerts: TodayAlerts | null;
  /** 실행 ▶를 붙일 프로세스들. */
  launchable: ReadonlySet<string>;
  /** 차트 아래 보고서 자리(일: 하루 보고서, 주·월: 구간 보고서). 없으면 null. */
  report: HTMLElement | null;
}

/** 목표 하나에 연결한 사이트의 사용량(연결한 브라우저 순서). */
export interface GoalSites {
  rows: (SiteUsage & { browser: string })[];
  /** 사이트 정보를 받지 못한 브라우저들(그 브라우저의 사이트 칸은 그리지 않는다 — 0으로 그리면 "안 썼다"로 읽힌다). */
  failed: string[];
}

/** 두 현황에 같이 있는 "오늘의 알림" 카드에서 누른 것. */
interface TodayAlertActions {
  /** 카드의 목표를 눌렀다 — 그 목표의 알림 구역으로. */
  onOpenGoalAlerts: (goalId: number) => void;
  /** "알림 추가"를 눌렀다(알림 규칙은 목표의 알림 구역에서 만든다). */
  onAddAlert: () => void;
}

export interface AllGoalsOverviewActions extends TodayAlertActions {
  /** 목표가 하나도 없을 때의 "목표 만들기". focusKey는 누른 단추(창을 닫으면 돌아올 곳). */
  onCreateGoal: (focusKey: string) => void;
  /** 요약의 "목표 관리". */
  onManageGoals: () => void;
}

export interface GoalOverviewActions extends TodayAlertActions {
  /** 연결 구역으로(요약의 "연결 관리", 연결한 것이 없을 때의 "연결하기"). */
  onShowLinks: () => void;
}

/** 목표 전체의 현황: 모든 프로세스의 요약·차트. 목표가 하나도 없으면 목표를 만드는 길을 먼저 보인다(비어 있는 요약만으로는 무엇을 할지 모른다). */
export function createAllGoalsOverview(
  data: OverviewData,
  actions: AllGoalsOverviewActions,
): HTMLElement {
  const side: Node[] = [];
  if (data.goals.length === 0) {
    side.push(
      createStatusView({
        state: "empty",
        text: "아직 목표가 없어요. 목표를 만들고 프로세스를 연결해 보세요.",
        action: {
          label: "목표 만들기",
          focusKey: "goal-create-empty",
          onClick: () => actions.onCreateGoal("goal-create-empty"),
        },
      }),
    );
  }
  side.push(
    createUsageSummary({
      usage: data.usage,
      progress: data.progress,
      totals: data.totals,
      selectedGoalId: null,
      onManageGoals: actions.onManageGoals,
    }),
    ...todayAlertsCard(data, null, actions),
  );
  return createDashboard(side, [
    createUsageChart(data.usage, data.launchable),
    ...reportBelow(data.report),
  ]);
}

/** 목표 하나의 현황: 그 목표의 요약과 연결한 프로세스·사이트별 차트. 새 집계는 없다 — 받은 응답에서 연결한 것만 고른다(docs/goals.md). */
export function createGoalOverview(
  data: OverviewData,
  goal: Goal,
  sites: GoalSites,
  actions: GoalOverviewActions,
): HTMLElement {
  const targets = goalTargets(
    goalProcessRows(goal.processes, data.usage.by_process),
    sites.rows,
  );
  const maxTotal = maxOf(targets, (target) => target.usage.total_seconds);

  const chart = document.createElement("div");
  chart.append(
    targets.length === 0
      ? // 연결한 것이 없으면 빈 차트 대신 연결하러 가는 길(지켜야 할 화면 동작 12).
        createStatusView({
          state: "empty",
          text: "연결한 프로세스나 사이트가 없어요. 연결해 보세요.",
          action: {
            label: "연결하기",
            focusKey: "goal-link",
            onClick: actions.onShowLinks,
          },
        })
      : createColumnChart(
          targets.map((target) =>
            createGoalTargetColumn(target, maxTotal, data.launchable),
          ),
          "",
        ),
  );
  if (sites.failed.length > 0) {
    chart.append(
      createParagraph(
        `${sites.failed.join(", ")}의 사이트 정보를 불러오지 못해 그 사이트는 표시하지 못했어요.`,
        styles.warning,
      ),
    );
  }
  return createDashboard(
    [
      createUsageSummary({
        usage: data.usage,
        progress: data.progress,
        totals: data.totals,
        selectedGoalId: goal.id,
        onManageGoals: actions.onShowLinks,
        manageLabel: "연결 관리",
      }),
      ...todayAlertsCard(data, goal.id, actions),
    ],
    [chart, ...reportBelow(data.report)],
  );
}

/** 고른 목표가 목록에 없을 때(주소의 목표가 없거나 그새 지워졌다) 현황 자리에 보이는 안내와 홈으로 가는 링크. */
export function createMissingGoal(): HTMLElement {
  const box = document.createElement("div");
  const home = createRouteLink(HOME);
  home.textContent = "홈으로";
  box.append(
    createParagraph(
      "목표를 찾을 수 없어요. 지워졌을 수 있어요.",
      styles.notice,
    ),
    home,
  );
  return box;
}

/** 현황 왼쪽 아래의 "오늘의 알림". 못 받았거나 목표가 하나도 없으면 없다(알림은 목표에 붙는다). */
function todayAlertsCard(
  data: OverviewData,
  goalId: number | null,
  actions: TodayAlertActions,
): Node[] {
  if (data.todayAlerts === null || data.goals.length === 0) {
    return [];
  }
  return [
    createTodayAlerts({
      data: data.todayAlerts,
      goalId,
      onOpenGoal: actions.onOpenGoalAlerts,
      launchable: data.launchable,
      onAddAlert: actions.onAddAlert,
    }),
  ];
}

/** 차트 아래 보고서 자리. 자리 안의 보고서는 늦게 오면 갈아 끼워지므로, 띄우는 간격은 감싸는 틀에 둔다. */
function reportBelow(report: HTMLElement | null): HTMLElement[] {
  if (report === null) {
    return [];
  }
  const box = document.createElement("div");
  box.className = styles.report;
  box.append(report);
  return [box];
}
