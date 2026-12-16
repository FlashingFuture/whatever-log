import {
  fetchGoalProgress,
  fetchGoalTotals,
  fetchTodayAlerts,
  fetchUsage,
} from "../api";
import { createDashboard } from "../components/common/Dashboard";
import { createStatusView } from "../components/common/StatusView";
import { createGoalCarousel } from "../components/goals/GoalCarousel";
import { createGoalManager } from "../components/goals/GoalManager";
import { createReportSettingsDialog } from "../components/goals/ReportSettingsDialog";
import { createTodayAlerts } from "../components/goals/TodayAlerts";
import { createPeriodView } from "../components/period/PeriodView";
import { loadLaunchable } from "../components/usage/LaunchButton";
import { createScopedUsageChart } from "../components/usage/ScopedUsageChart";
import { createUsageSummary } from "../components/usage/UsageSummary";
import { isOnCarousel, todayText } from "../lib/goalPeriod";
import { dayRange, settleSelection } from "../lib/goalSelection";
import { syncNotice } from "../lib/syncNotice";
import { navigate } from "../router/router";
import type { AccountStore } from "../state/accountStore";

/**
 * 홈 화면: 맨 위 한 줄에 목표 캐러셀(목표 전체 → 목표 하나씩, 화살표·점 단추로 넘김, 자동 전환 없음)과 일/주/월 선택·구간 이동이 나란히, 그 아래에 왼쪽 요약(목표 수행 시간 `전체 | 현 기기`·
 * 달성률·가장 길게 수행한 프로세스·목표 관리, 그 아래 "오늘의 알림")과 오른쪽 프로세스별 차트(집중 시간순). 구간 이동은 PeriodView가 맡고, 여기는 "구간 → 요약 + 차트"만
 * 정한다. 목표 관리 모달과 목표 캐러셀은 15초마다 다시 그려지는 내용 밖(페이지)에 두어, 열려 있는 동안 갱신에
 * 지워지지 않게 한다. 고른 목표는 이 페이지가 들고 있다(화면을 떠나면 목표 전체로 돌아간다). 돌려주는 함수로 화면을 정리한다.
 */
export function mountUsagePage(
  root: HTMLElement,
  options: { account: AccountStore },
): () => void {
  // 목표 관리 창을 닫으면 포커스를 돌려줄 단추(data-focus-key). 요약의 "목표 프로세스 관리"가 기본이고, 카드의 "알림 추가"로 열었으면 그 단추다.
  let returnFocusKey = "goal-manage";
  const openGoalsFrom = (focusKey: string): void => {
    returnFocusKey = focusKey;
    goals.open();
  };
  const goals = createGoalManager({
    // 로그인한 상태에서 만드는 목표는 이름·목표 시간·요일이 서버에도 저장되므로, 목표를 만드는 화면에서 알린다.
    notice: () => syncNotice(options.account.getState()),
    onChange: () => view.refresh(),
    // 목록에서 목표를 누르면 그 목표의 개요 화면으로 간다(연결 프로세스 관리는 그 화면의 단추로).
    onOpenGoal: (goal) => navigate({ name: "goal", goalId: goal.id }),
    // 15초마다 요약이 다시 그려져 열었던 버튼이 사라졌을 수 있다 — 지금 있는, 창을 연 쪽의 버튼으로 포커스를 돌려준다.
    // 연 단추가 그새 사라졌으면(마지막 목표를 지워 알림 카드가 없어짐) 요약의 "목표 프로세스 관리"로 — 요약에는 늘 있다.
    onClose: () => {
      const opener =
        root.querySelector<HTMLElement>(
          `[data-focus-key="${returnFocusKey}"]`,
        ) ?? root.querySelector<HTMLElement>('[data-focus-key="goal-manage"]');
      opener?.focus();
      returnFocusKey = "goal-manage";
    },
  });

  // 하루 보고서 알림 설정 창. 카드(15초마다 다시 그려진다) 밖에 두고, 닫히면 지금 있는 카드의 "설정"으로 포커스를 돌려준다.
  // 그새 카드가 빠졌으면(갱신 중 알림 조회 실패) 요약에 늘 있는 "목표 프로세스 관리"로.
  const reportSettings = createReportSettingsDialog({
    onSaved: () => view.refresh(),
    onClose: () =>
      (
        root.querySelector<HTMLElement>('[data-focus-key="report-settings"]') ??
        root.querySelector<HTMLElement>('[data-focus-key="goal-manage"]')
      )?.focus(),
  });

  // 고른 목표(null = 목표 전체). 목표가 지워지면 다음에 그릴 때 목표 전체로 돌아간다(settleSelection). 조회가 실패한 갱신은 선택을 바꾸지 않는다.
  let selectedGoalId: number | null = null;
  // 가장 최근에 시작한 조회의 번호. 구간을 빠르게 넘기면 조회가 겹치는데, PeriodView는 늦게 온 낡은 응답의 **화면**만 버린다 — 선택과 선택기의 목록은
  // 여기서 따로 지켜야 한다(안 그러면 낡은 조회의 목록이 현재 선택을 지우고, 선택기와 화면이 서로 다른 목록을 보여 준다).
  let latestLoad = 0;
  const carousel = createGoalCarousel({
    onSelect: (id) => {
      selectedGoalId = id;
      view.refresh();
    },
  });

  const view = createPeriodView({
    // 목표 캐러셀은 조회 단위·구간 이동과 한 줄에 나란히 놓는다(왼쪽). 15초마다 다시 그려지는 내용 바깥이라 포커스가 갱신에 지워지지 않는다.
    leading: carousel.element,
    loadContent: async (period) => {
      const loadId = ++latestLoad;
      const { from, to } = dayRange(period.start, period.end);
      const [usage, progress, totals, todayAlerts, launchable] =
        await Promise.all([
          fetchUsage(period.start, period.end),
          // 목표를 못 불러와도 사용 현황은 보여 준다.
          fetchGoalProgress(period.start, period.end).catch(() => null),
          // 다른 기기의 합계를 못 받아도(서버·네트워크) 이 PC의 값은 그대로 보여 준다 — "전체"만 "-"가 된다.
          fetchGoalTotals(from, to).catch(() => null),
          // "오늘의 알림"은 보고 있는 구간과 무관하게 오늘 기준이다. 못 받으면 카드만 빠진다.
          fetchTodayAlerts().catch(() => null),
          // 실행 ▶를 붙일 프로세스들. 못 받으면 단추만 빠진다.
          loadLaunchable(),
        ]);
      // 캐러셀에는 종료된 목표를 두지 않는다(기간이 끝난 목표는 관리 모달과 개요 화면에서 본다). 고른 목표가 그새 종료됐으면 목표 전체로 돌아간다.
      const today = todayText();
      const carouselGoals =
        progress?.goals.filter((goal) => isOnCarousel(goal, today)) ?? null;
      // 목표 진행을 받았을 때만 선택을 정리한다. 조회가 실패했으면 이전 선택을 그대로 둔다(settleSelection).
      const settled = settleSelection(selectedGoalId, carouselGoals);
      // 선택과 선택기의 목록은 **가장 최근에 시작한 조회**만 바꾼다. 낡은 조회는 이 화면을 만들지만 어차피 PeriodView가 버린다.
      if (loadId === latestLoad) {
        selectedGoalId = settled;
        if (progress !== null) {
          carousel.update({ goals: carouselGoals ?? [], selectedId: settled });
        }
      }
      const side: Node[] = [];
      // 목표가 하나도 없으면 목표를 만들러 가는 길을 먼저 보인다(비어 있는 요약만 보여서는 무엇을 해야 하는지 모른다).
      if (progress !== null && progress.goals.length === 0) {
        side.push(
          createStatusView({
            state: "empty",
            text: "아직 목표가 없어요. 목표를 만들고 프로세스를 연결해 보세요.",
            action: { label: "목표 만들기", onClick: goals.openCreate },
          }),
        );
      }
      side.push(
        createUsageSummary({
          usage,
          progress,
          totals,
          selectedGoalId: settled,
          onManageGoals: () => openGoalsFrom("goal-manage"),
        }),
      );
      // 목표가 하나도 없으면 위의 "목표 만들기" 안내가 먼저다(알림은 목표에 붙는다).
      if (todayAlerts !== null && progress?.goals.length !== 0) {
        side.push(
          createTodayAlerts({
            data: todayAlerts,
            goalId: settled,
            onOpenGoal: (goalId) => navigate({ name: "goal", goalId }),
            launchable,
            // 알림 규칙은 목표 개요 화면의 "알림·보고서 설정"에서 만든다. 목표 전체를 보는 중이면 목표 관리에서 목표를 고르게 한다.
            onAddAlert: () =>
              settled === null
                ? openGoalsFrom("today-alert-add")
                : navigate({ name: "goal", goalId: settled }),
            onEditReportSettings: () =>
              reportSettings.open(todayAlerts.daily_report),
          }),
        );
      }
      return createDashboard(side, [
        createScopedUsageChart({
          usage,
          progress,
          selectedGoalId: settled,
          onAddProcesses: goals.openDetail,
          launchable,
        }),
      ]);
    },
  });

  root.replaceChildren(view.element);
  return () => {
    view.destroy();
    carousel.destroy();
    goals.destroy();
    reportSettings.destroy();
  };
}
