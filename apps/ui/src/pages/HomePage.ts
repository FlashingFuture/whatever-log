import {
  fetchGoalProgress,
  fetchGoalTotals,
  fetchSyncStatus,
  fetchTodayAlerts,
  fetchUsage,
  type GoalProgressResponse,
  type GoalTotals,
  type RangeUsage,
  type TodayAlerts,
} from "../api";
import { createLiveContent } from "../components/common/LiveContent";
import { createNoticeList } from "../components/common/NoticeList";
import { refreshWhileVisible } from "../components/common/Refresh";
import { createStatusView } from "../components/common/StatusView";
import { createParagraph } from "../components/common/Text";
import { createTodayGoalCard } from "../components/goals/TodayGoalCard";
import { createReportSlots } from "../components/report/ReportSlots";
import { loadLaunchable } from "../components/usage/LaunchButton";
import { createUsageChart } from "../components/usage/UsageChart";
import { achievement, dayRange, localDay } from "../lib/goalSelection";
import {
  HOME_TOP_PROCESSES,
  homeNotices,
  nextAlert,
  nextAlertText,
  streakText,
  todayGoals,
} from "../lib/home";
import { formatPeriod, periodContaining } from "../lib/period";
import { yesterdayOf } from "../lib/report";
import { navigate } from "../router/router";
import type { GoalsStore } from "../state/goalsStore";
import type { ReflectionSaves } from "../state/reflectionSaves";
import styles from "./HomePage.module.css";

const muted = (text: string) => createParagraph(text, styles.muted);

// 목표 화면과 같은 주기(recorder의 기록 간격 15초)로 오늘을 다시 불러온다.
const REFRESH_INTERVAL_MS = 15_000;

function section(title: string, ...children: Node[]): HTMLElement {
  const box = document.createElement("section");
  box.className = styles.section;
  box.setAttribute("aria-label", title);
  const heading = document.createElement("h2");
  heading.className = styles.sectionTitle;
  heading.textContent = title;
  box.append(heading, ...children);
  return box;
}

/** "오늘 목표": 목표마다 오늘 카드. 목표가 없으면 목표 화면으로 가는 길. */
function goalsSection(
  progress: GoalProgressResponse | null,
  totals: GoalTotals | null,
  alerts: TodayAlerts | null,
  streaks: ReadonlyMap<number, number>,
  today: string,
): HTMLElement {
  if (progress === null) {
    return section(
      "오늘 목표",
      muted("목표 진행을 불러오지 못했어요. 잠시 뒤 다시 불러올게요."),
    );
  }
  const goals = todayGoals(progress.goals, today);
  if (goals.length === 0) {
    return section(
      "오늘 목표",
      createStatusView({
        state: "empty",
        text: "오늘 할 목표가 없어요. 목표를 만들고 프로그램·사이트를 연결해 보세요.",
        action: {
          label: "목표 화면으로",
          onClick: () => navigate({ name: "goals" }),
          focusKey: "home-goals",
        },
      }),
    );
  }
  const cards = document.createElement("div");
  cards.className = styles.cards;
  cards.append(
    ...goals.map((goal) => {
      const next = alerts === null ? null : nextAlert(alerts.alerts, goal.id);
      return createTodayGoalCard({
        goal,
        rate: achievement(progress.goals, goal.id, totals),
        streak: streakText(streaks.get(goal.id) ?? null),
        nextAlert: next === null ? null : nextAlertText(next),
      });
    }),
  );
  return section("오늘 목표", cards);
}

/** "오늘 많이 쓴 프로세스": 오늘 집중 시간이 긴 몇 개(▶ 실행, 누르면 프로세스 상세). */
function topProcessesSection(
  usage: RangeUsage,
  launchable: ReadonlySet<string>,
): HTMLElement {
  const top: RangeUsage = {
    ...usage,
    by_process: usage.by_process.slice(0, HOME_TOP_PROCESSES),
  };
  return section("오늘 많이 쓴 프로세스", createUsageChart(top, launchable));
}

/**
 * 홈(첫 화면, 오늘 현황): 목표별 오늘(달성률·연속 달성·다음 알림), 손볼 것(알림 에이전트 멈춤·동기화 주의), 어제 보고서(회고를 안 썼으면 알림),
 * 오늘 많이 쓴 프로세스. 보기만 하는 화면이다 — 고치는 일은 목표 화면과 메뉴에서 한다(docs/ui.md "홈"). 15초마다 오늘을 다시 불러온다.
 */
export function mountHomePage(
  root: HTMLElement,
  options: { goals: GoalsStore; reflectionSaves: ReflectionSaves },
): () => void {
  const reports = createReportSlots();

  async function loadContent(): Promise<HTMLElement> {
    const now = new Date();
    const today = periodContaining("day", now);
    const { from, to } = dayRange(today.start, today.end);
    const yesterday = yesterdayOf(now);
    // 보고서는 같이 받기 시작하되 늦으면 기다리지 않는다(ReportSlots). 보고서 화면을 떠나며 맡긴 어제 회고의 저장이 끝난 뒤에 묻는다 —
    // 아니면 저장 전의 보고서(회고 없음)를 받아 두고 "아직 회고를 쓰지 않았어요"를 계속 보인다(보고서 화면과 같은 규칙).
    const reportRequest = options.reflectionSaves
      .settled(yesterday)
      .then(() => reports.request(yesterday));
    const [usage, progress, totals, alerts, sync, launchable] =
      await Promise.all([
        // 오늘 사용 현황을 못 받으면(hub 꺼짐) 화면 전체가 오류다 — 나머지도 못 받았을 것이다.
        fetchUsage(today.start, today.end),
        fetchGoalProgress(today.start, today.end).catch(() => null),
        // 다른 기기의 합계를 못 받으면 이 PC의 값으로 계산한다(카드에 "현 기기 기준").
        fetchGoalTotals(from, to).catch(() => null),
        // 못 받으면 다음 알림과 에이전트 멈춤 안내만 빠진다.
        fetchTodayAlerts().catch(() => null),
        fetchSyncStatus().catch(() => null),
        loadLaunchable(),
      ]);
    const report = await reports.place(reportRequest, {
      day: yesterday,
      goalId: null,
      now,
      reflectionReminder: true,
    });
    // 연속 달성은 어제 보고서의 값(어제까지)이다. 보고서가 늦으면 이번에는 빠지고 다음 갱신에 채워진다.
    const streaks = new Map<number, number>();
    const settled = report.settled;
    if (settled?.kind === "loaded" && settled.result.report !== null) {
      for (const goal of settled.result.report.goals) {
        streaks.set(goal.goal_id, goal.streak);
      }
    }

    const main = document.createElement("div");
    main.className = styles.column;
    main.append(
      goalsSection(progress, totals, alerts, streaks, localDay(now)),
      topProcessesSection(usage, launchable),
    );
    const side = document.createElement("div");
    side.className = styles.column;
    const notices = homeNotices(alerts?.notifier_running ?? null, sync, now);
    if (notices.length > 0) {
      side.append(section("손볼 것", createNoticeList(notices)));
    }
    side.append(report.element);

    const head = document.createElement("header");
    head.className = styles.head;
    const title = document.createElement("h1");
    title.className = styles.title;
    title.textContent = "오늘";
    head.append(title, muted(formatPeriod(today)));

    const page = document.createElement("div");
    const columns = document.createElement("div");
    columns.className = styles.columns;
    columns.append(main, side);
    page.append(head, columns);
    return page;
  }

  const content = createLiveContent(loadContent);
  root.replaceChildren(content.element);
  content.load();
  const stopRefresh = refreshWhileVisible(
    () => content.load("background"),
    REFRESH_INTERVAL_MS,
  );
  // 목표를 고쳤으면(동기화 창의 합치기·가져오기 등) 목표별 오늘 카드가 바뀐다 — 15초를 기다리지 않고 다시 불러온다.
  const unsubscribe = options.goals.subscribe((_goals, cause) => {
    if (cause === "changed") {
      content.load("background");
    }
  });
  return () => {
    unsubscribe();
    stopRefresh();
    content.destroy();
  };
}
