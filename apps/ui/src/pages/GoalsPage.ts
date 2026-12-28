import type { Goal } from "../api";
import { createGoalConnections } from "../components/goals/GoalConnections";
import {
  createGoalHead,
  type GoalPagePart,
} from "../components/goals/GoalHead";
import { createGoalManager } from "../components/goals/GoalManager";
import {
  createAllGoalsOverview,
  createGoalOverview,
  createMissingGoal,
  type OverviewData,
} from "../components/goals/GoalOverview";
import { createGoalSettings } from "../components/goals/GoalSettings";
import { createPeriodView } from "../components/period/PeriodView";
import { createPeriodReportSlots } from "../components/report/PeriodReport";
import { createReportSlots } from "../components/report/ReportSlots";
import type { Period } from "../lib/period";
import { goalScreenReportDay, goalScreenReportRange } from "../lib/report";
import { syncNotice } from "../lib/syncNotice";
import { replaceRoute } from "../router/router";
import type { GoalPart } from "../router/routes";
import type { AccountStore } from "../state/accountStore";
import type { GoalsStore } from "../state/goalsStore";
import styles from "./GoalsPage.module.css";
import { loadGoalSites, loadOverviewData } from "./goalsPageData";

type Part = GoalPagePart;

/**
 * 목표 화면(`#/goals`, `#/goal/<id>`): 목표 캐러셀로 목표 전체 ↔ 목표 하나씩을 넘기며 그 목표의 일을 이 화면에서 다 한다
 * (docs/ui.md "화면"). 이 함수는 조립만 한다 — 위쪽(캐러셀·도구·구역 탭·제목)은 `GoalHead`, 현황 그리기는 `GoalOverview`,
 * 현황 자료 받기는 `goalsPageData`, 목표 목록은 저장소(`goalsStore`)가 맡고, 여기는 고른 목표·구역과 주소, 조각 사이의 연결을 든다.
 *
 * - 현황(구간을 따르고 15초마다 다시 그린다): 목표 전체면 모든 프로세스의 요약·차트, 목표 하나면 그 목표의 요약과 연결한 프로세스·**사이트**별 차트.
 * - 연결·알림: 다시 그려지는 내용 밖의 구역(`GoalConnections`, `GoalSettings`)이라 옮기는 중·쓰는 중인 것이 갱신에 지워지지 않는다.
 *
 * 고른 목표와 구역은 주소에 남긴다(`replaceRoute` — 기록은 늘리지 않는다. 구역은 `#/goal/<id>/alerts`처럼 — 목표 설정 화면이 그리로 보낸다). 돌려주는 함수로 화면을 정리한다.
 */
export function mountGoalsPage(
  root: HTMLElement,
  initialGoalId: number | null,
  options: { account: AccountStore; goals: GoalsStore; part?: GoalPart },
): () => void {
  // 고른 목표(null = 목표 전체)와 그 목표의 구역. 목표를 넘겨도 구역은 그대로다(목표마다 알림을 견주어 보기 쉽게) — 목표 전체를 지나도
  // 기억해 두고(목표 전체에는 구역이 없다), 다음 목표에서 다시 연다.
  let selectedId = initialGoalId;
  let part: Part = options.part ?? "overview";
  // 가장 최근에 받은 목표 목록(종료된 목표 포함).
  let goals: readonly Goal[] = [];
  // 고른 목표가 목록에 없다(주소의 목표가 없거나 그새 지워졌다) — 도구·탭·구역을 감추고 찾을 수 없다고 알린다.
  let missing = false;
  // 목표 목록을 한 번이라도 받았는지(또는 받지 못했는지). 그 전에는 고른 목표가 있는지 몰라 구역을 붙이지 않는다 — 지운 목표의 구역 주소
  // (`#/goal/999/alerts`)로 열었을 때 없는 목표의 규칙·일정을 묻지 않게.
  let goalsSettled = false;
  // 가장 최근에 시작한 조회의 번호. 구간을 빠르게 넘기면 조회가 겹치는데, PeriodView는 늦게 온 응답의 **화면**만 버린다 —
  // 캐러셀·제목·도구는 여기서 따로 지켜야 한다. 화면을 떠난 뒤에는 아무것도 바꾸지 않게 해제할 때도 올린다.
  let latestLoad = 0;

  // 목표 관리 창을 닫으면 포커스를 돌려줄 단추(data-focus-key). 그 단추가 그새 사라졌으면 목표 줄의 첫 도구로.
  let returnFocusKey = "goal-manage";
  // 목표 관리 목록에서 목표를 고르면 열 구역. 오늘의 알림의 "알림 추가"로 열었으면 알림이다.
  let openPartFromList: Part = "overview";
  const manager = createGoalManager({
    // 로그인한 상태에서 만드는 목표는 이름·목표 시간·요일이 서버에도 저장되므로, 목표를 만드는 화면에서 알린다.
    notice: () => syncNotice(options.account.getState()),
    // 만들기·고치기·지우기는 저장소를 거친다 — 바뀐 목록과 수행 시간은 아래 구독이 맞춘다.
    goals: options.goals,
    onOpenGoal: (goal) => select(goal.id, openPartFromList),
    // 만든 다음 할 일은 연결이다(새 목표는 저장소가 이미 목록에 넣었다).
    onCreated: (goal) => select(goal.id, "links"),
    onDeleted: (goal) => {
      if (goal.id === selectedId) {
        select(null, "overview");
      }
    },
    onClose: () => {
      const back = root.querySelector<HTMLElement>(
        `[data-focus-key="${returnFocusKey}"]`,
      );
      if (back === null) {
        head.focusFirstTool();
      } else {
        back.focus();
      }
      returnFocusKey = "goal-manage";
      openPartFromList = "overview";
    },
  });
  const openManager = (focusKey: string, nextPart: Part): void => {
    returnFocusKey = focusKey;
    openPartFromList = nextPart;
    manager.open();
  };
  const openCreate = (focusKey: string): void => {
    returnFocusKey = focusKey;
    manager.openCreate();
  };

  const head = createGoalHead({
    onSelect: (id) => select(id, part),
    onCreate: openCreate,
    onEdit: (goal, focusKey) => {
      returnFocusKey = focusKey;
      manager.openEdit(goal);
    },
    onDelete: (goal, focusKey) => {
      returnFocusKey = focusKey;
      manager.openDelete(goal);
    },
    onPart: (next) => showPart(next),
  });

  // 보고서 자리(일 구간): 날마다 한 번만 받아 두고, 늦으면 기다리지 않는다(ReportSlots).
  const reports = createReportSlots();
  // 보고서 자리(주·월 구간): 구간 안 하루 보고서를 합친 것 — 구간마다 한 번만 받아 둔다(PeriodReport).
  const periodReports = createPeriodReportSlots();

  // 연결·알림 구역이 들어가는 자리(현황일 때는 비어 있다).
  const partSlot = document.createElement("div");
  let partView: { element: HTMLElement; destroy: () => void } | null = null;

  function isMissing(): boolean {
    return selectedId !== null && !goals.some((goal) => goal.id === selectedId);
  }

  /** 연결·알림 구역을 지금 고른 목표와 구역에 맞게 갈아 끼운다(현황이면 비운다). */
  function mountPart(): void {
    partView?.destroy();
    partView = null;
    const goalId = goalsSettled ? selectedId : null;
    if (goalId !== null && !missing && part === "links") {
      partView = createGoalConnections({ goalId, goals: options.goals });
    } else if (goalId !== null && !missing && part === "alerts") {
      partView = createGoalSettings({ goalId, goals: options.goals });
    }
    partSlot.replaceChildren(...(partView ? [partView.element] : []));
  }

  function renderHead(): void {
    head.update({ goals, selectedId, missing, part });
  }

  /** 목표를 고른다(캐러셀·목표 관리 목록·오늘의 알림·만들기·지우기). 주소를 바꾸고 화면을 다시 그린다. */
  function select(id: number | null, nextPart: Part): void {
    selectedId = id;
    part = nextPart;
    missing = isMissing();
    keepInAddress();
    renderHead();
    mountPart();
    // 앞 목표·구역으로 시작한 조회가 늦게 와 새 목표 아래에 그려지지 않게 버리고 다시 부른다.
    view.reload();
  }

  /** 고른 목표와 구역을 주소에 남긴다(새로 고침하거나 돌아오면 이 구역으로 연다). 목표 전체에는 구역이 없다. */
  function keepInAddress(): void {
    replaceRoute(
      selectedId === null
        ? { name: "goals" }
        : part === "overview"
          ? { name: "goal", goalId: selectedId }
          : { name: "goal", goalId: selectedId, part },
    );
  }

  function showPart(next: Part): void {
    part = next;
    keepInAddress();
    renderHead();
    mountPart();
    view.reload();
  }

  /** 받은 목표 목록으로 고른 목표를 정리하고 화면 위쪽을 맞춘다. 가장 최근 조회일 때만 부른다. */
  function applyGoals(next: readonly Goal[]): void {
    goals = next;
    const wasMissing = missing;
    const first = !goalsSettled;
    goalsSettled = true;
    missing = isMissing();
    renderHead();
    if (first || missing !== wasMissing) {
      // 처음 받았으면 구역을 붙이고(구역이 붙은 주소로 열었을 때), 목표가 사라지거나 돌아왔으면 구역을 떼거나 붙인다.
      mountPart();
    }
    if (missing !== wasMissing) {
      // 내용 자리에 "찾을 수 없어요"를 보이거나 거둔다.
      view.reload();
    }
  }

  /** 오른쪽 아래 보고서 자리(일: 하루 보고서, 주·월: 구간 보고서). 현황과 같이 받기 시작하고, 늦으면 기다리지 않는다. */
  function requestReport(
    period: Period,
    goalId: number | null,
  ): () => Promise<HTMLElement | null> {
    const now = new Date();
    const day = goalScreenReportDay(period, now);
    if (day !== null) {
      const request = reports.request(day);
      return async () =>
        (await reports.place(request, { day, goalId })).element;
    }
    const range = goalScreenReportRange(period, now);
    if (range !== null) {
      const request = periodReports.request(range);
      return () => periodReports.place(request, { range, goalId });
    }
    return async () => null;
  }

  /** 현황을 그린다: 목표 전체, 목표 하나, 또는 찾을 수 없는 목표. */
  async function loadOverview(
    period: Period,
    loadId: number,
    goalId: number | null,
  ): Promise<HTMLElement> {
    const placeReport = requestReport(period, goalId);
    const loaded = await loadOverviewData(period, options.goals);
    if (loadId === latestLoad) {
      applyGoals(loaded.goals);
    }
    const data: OverviewData = { ...loaded, report: await placeReport() };
    const todayAlertActions = {
      onOpenGoalAlerts: (id: number) => select(id, "alerts"),
      // 알림 규칙은 그 목표의 알림 구역에서 만든다. 목표 전체를 보는 중이면 목표 관리에서 목표를 고르게 한다.
      onAddAlert: () =>
        goalId === null
          ? openManager("today-alert-add", "alerts")
          : showPart("alerts"),
    };
    if (goalId === null) {
      return createAllGoalsOverview(data, {
        ...todayAlertActions,
        onCreateGoal: openCreate,
        onManageGoals: () => openManager("goal-manage", "overview"),
      });
    }
    const goal = data.goals.find((candidate) => candidate.id === goalId);
    if (goal === undefined) {
      return createMissingGoal();
    }
    return createGoalOverview(data, goal, await loadGoalSites(goal, period), {
      ...todayAlertActions,
      onShowLinks: () => showPart("links"),
    });
  }

  const view = createPeriodView({
    // 목표 줄(캐러셀·도구·탭)은 구간 이동과 한 줄에 나란히 놓는다(왼쪽). 다시 그려지는 내용 바깥이라 포커스가 갱신에 지워지지 않는다.
    leading: head.row,
    loadContent: async (period) => {
      const loadId = ++latestLoad;
      // 조회하는 동안 목표를 넘겨도 이 조회는 시작할 때의 선택으로 끝낸다(넘기면 새 조회가 시작되고, 이 화면은 PeriodView가 버린다).
      const goalId = selectedId;
      // 고른 목표를 못 찾았으면 구역 대신 현황 자리에 "찾을 수 없어요"를 보인다(구역은 떼어 냈다).
      if (goalId === null || part === "overview" || missing) {
        return loadOverview(period, loadId, goalId);
      }
      // 연결·알림 구역을 보는 중: 내용 자리는 바로 비우고(현황이 구역 위에 잠깐 남지 않게), 목록은 따로 받아 위쪽만 맞춘다.
      // 목록을 못 받으면 위쪽을 그대로 둔다. 구역이 아직 붙지 않았으면 붙인다 — 구역이 스스로 실패를 알린다.
      options.goals.load().then(
        (next) => {
          if (loadId === latestLoad) {
            applyGoals(next);
          }
        },
        () => {
          if (loadId === latestLoad && !goalsSettled) {
            goalsSettled = true;
            mountPart();
          }
        },
      );
      return document.createElement("div");
    },
  });

  const page = document.createElement("div");
  page.className = styles.page;
  page.append(head.header, view.element, partSlot);
  root.replaceChildren(page);
  renderHead();
  // 목표 목록이 바뀌면(이 화면의 모달·연결 구역, 다른 창, 동기화 창) 목표 줄을 맞추고, 고친 것이면 수행 시간도 다시 받는다(연결이 바뀌었을 수 있다).
  const unsubscribe = options.goals.subscribe((next, cause) => {
    applyGoals(next);
    if (cause === "changed") {
      view.refresh();
    }
  });
  return () => {
    unsubscribe();
    latestLoad++;
    partView?.destroy();
    view.destroy();
    head.destroy();
    manager.destroy();
  };
}
