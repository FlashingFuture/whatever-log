import {
  fetchGoalProgress,
  fetchGoalTotals,
  fetchSiteUsage,
  fetchTodayAlerts,
  fetchUsage,
  type Goal,
  type GoalProgressResponse,
  type GoalTotals,
  type RangeUsage,
  type SiteUsage,
  type TodayAlerts,
} from "../api";
import { createDashboard } from "../components/common/Dashboard";
import { createIconButton } from "../components/common/IconButton";
import { createSegmentedControl } from "../components/common/SegmentedControl";
import { createStatusView } from "../components/common/StatusView";
import { createParagraph } from "../components/common/Text";
import { createGoalCarousel } from "../components/goals/GoalCarousel";
import { createGoalConnections } from "../components/goals/GoalConnections";
import { createGoalManager } from "../components/goals/GoalManager";
import { createGoalSettings } from "../components/goals/GoalSettings";
import { createTodayAlerts } from "../components/goals/TodayAlerts";
import { createPeriodView } from "../components/period/PeriodView";
import { createPeriodReportSlots } from "../components/report/PeriodReport";
import { createReportSlots } from "../components/report/ReportSlots";
import { createGoalTargetColumn } from "../components/usage/GoalTargetColumn";
import { loadLaunchable } from "../components/usage/LaunchButton";
import {
  createColumnChart,
  createUsageChart,
} from "../components/usage/UsageChart";
import { createUsageSummary } from "../components/usage/UsageSummary";
import { ALL_GOALS_LABEL } from "../lib/goalCarousel";
import {
  domainsByBrowser,
  goalProcessRows,
  goalSiteRows,
  goalTargets,
} from "../lib/goalOverview";
import {
  carouselGoals,
  describePeriod,
  periodStatus,
  todayText,
} from "../lib/goalPeriod";
import { dayRange } from "../lib/goalSelection";
import { formatTarget, formatWeekdays } from "../lib/goalText";
import type { Period } from "../lib/period";
import { goalScreenReportDay, goalScreenReportRange } from "../lib/report";
import { maxOf } from "../lib/stats";
import { syncNotice } from "../lib/syncNotice";
import { createRouteLink, HOME, replaceRoute } from "../router/router";
import type { GoalPart } from "../router/routes";
import type { AccountStore } from "../state/accountStore";
import type { GoalsStore } from "../state/goalsStore";
import styles from "./GoalsPage.module.css";

/** 목표 하나를 고른 동안의 구역(목표 줄의 탭). 현황만 구간을 따르고 15초마다 다시 그려진다. */
type Part = "overview" | "links" | "alerts";

const PARTS: { value: Part; label: string }[] = [
  { value: "overview", label: "현황" },
  { value: "links", label: "연결" },
  { value: "alerts", label: "알림" },
];

/** "하루 2시간 · 평일 · 프로세스 3개 · 사이트 1개" */
function describe(goal: Goal): string {
  const links = [
    goal.processes.length > 0 ? `프로세스 ${goal.processes.length}개` : "",
    goal.sites.length > 0 ? `사이트 ${goal.sites.length}개` : "",
  ].filter(Boolean);
  return [
    `하루 ${formatTarget(goal.daily_target_minutes)}`,
    formatWeekdays(goal.weekdays),
    periodStatus(goal, todayText()) === "none"
      ? ""
      : describePeriod(goal, todayText()),
    links.length === 0 ? "연결된 프로세스 없음" : links.join(" · "),
  ]
    .filter(Boolean)
    .join(" · ");
}

interface SiteResult {
  rows: (SiteUsage & { browser: string })[];
  /** 사이트 정보를 받지 못한 브라우저들(그 브라우저의 사이트 칸은 그리지 않는다 — 0으로 그리면 "안 썼다"로 읽힌다). */
  failed: string[];
}

/** 연결한 브라우저마다 그 구간의 사이트별 사용량을 받아 연결한 도메인만 고른다. 한 브라우저가 실패해도 나머지는 그대로 보인다. */
async function loadSites(goal: Goal, period: Period): Promise<SiteResult> {
  const result: SiteResult = { rows: [], failed: [] };
  const grouped = [...domainsByBrowser(goal.sites)];
  await Promise.all(
    grouped.map(async ([browser, domains]) => {
      try {
        const usage = await fetchSiteUsage(browser, period.start, period.end);
        result.rows.push(
          ...goalSiteRows(domains, usage.by_site).map((row) => ({
            ...row,
            browser,
          })),
        );
      } catch {
        result.failed.push(browser);
      }
    }),
  );
  // 요청이 끝나는 순서와 상관없이 연결한 순서(브라우저, 도메인)로 고정해 같은 결과가 나오게 한다.
  const order = new Map(grouped.map(([browser], index) => [browser, index]));
  result.rows.sort(
    (a, b) => (order.get(a.browser) ?? 0) - (order.get(b.browser) ?? 0),
  );
  return result;
}

/** 현황을 그리는 데 쓰는, 한 번의 조회로 받은 것. */
interface Overview {
  /** 오른쪽 아래 보고서 자리(일: 하루 보고서, 주·월: 구간 보고서). */
  report: HTMLElement | null;
  goals: readonly Goal[];
  usage: RangeUsage;
  progress: GoalProgressResponse | null;
  totals: GoalTotals | null;
  todayAlerts: TodayAlerts | null;
  launchable: ReadonlySet<string>;
}

/**
 * 목표 화면(`#/goals`, `#/goal/<id>`, 홈 탭을 만들기 전까지는 `#/`도): 목표 캐러셀로 목표 전체 ↔ 목표 하나씩을 넘기며 그 목표의 일을 이 화면에서 다 한다
 * (docs/ui.md "화면"). 맨 위 줄에 캐러셀·목표 도구(목표 전체면 만들기, 목표 하나면 고치기·지우기)·구역 탭(현황 | 연결 | 알림)과 구간 이동이 나란하다.
 *
 * - 현황(구간을 따르고 15초마다 다시 그린다): 목표 전체면 모든 프로세스의 요약·차트, 목표 하나면 그 목표의 요약과 연결한 프로세스·**사이트**별 차트
 *   (브라우저는 연결한 사이트마다 한 칸). 왼쪽 요약 아래에 "오늘의 알림"(오늘 기준)이 있다.
 * - 연결·알림: 다시 그려지는 내용 밖의 구역(`GoalConnections`, `GoalSettings`)이라 옮기는 중·쓰는 중인 것이 갱신에 지워지지 않는다.
 *
 * 고른 목표와 구역은 주소에 남긴다(`replaceRoute` — 기록은 늘리지 않는다. 구역은 `#/goal/<id>/alerts`처럼 — 목표 설정 화면이 그리로 보낸다). 캐러셀·모달·탭은 15초마다 다시 그려지는 내용 밖에 둔다. 돌려주는 함수로 화면을 정리한다.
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
  // 가장 최근에 받은 목표 목록(종료된 목표 포함). 고치기·지우기 단추가 넘길 목표를 여기서 찾는다.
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
      (
        root.querySelector<HTMLElement>(
          `[data-focus-key="${returnFocusKey}"]`,
        ) ?? tools.querySelector<HTMLElement>("button")
      )?.focus();
      returnFocusKey = "goal-manage";
      openPartFromList = "overview";
    },
  });
  const openManager = (focusKey: string, nextPart: Part): void => {
    returnFocusKey = focusKey;
    openPartFromList = nextPart;
    manager.open();
  };

  const carousel = createGoalCarousel({
    onSelect: (id) => select(id, part),
  });
  const tools = document.createElement("div");
  tools.className = styles.tools;
  const tabs = document.createElement("div");
  const head = document.createElement("div");
  head.className = styles.head;
  head.append(carousel.element, tools, tabs);

  // 맨 위의 제목: 목표 하나면 그 목표의 이름(전체 — 캐러셀은 줄여 보인다)과 설명, 목표 전체면 "목표 전체". 목표를 못 찾았으면 감춘다.
  const header = document.createElement("div");
  const title = document.createElement("h1");
  title.className = styles.title;
  const meta = document.createElement("p");
  meta.className = styles.meta;
  header.hidden = true;
  header.append(title, meta);

  // 보고서 자리(일 구간): 날마다 한 번만 받아 두고, 늦으면 기다리지 않는다(ReportSlots).
  const reports = createReportSlots();
  // 보고서 자리(주·월 구간): 구간 안 하루 보고서를 합친 것 — 구간마다 한 번만 받아 둔다(PeriodReport).
  const periodReports = createPeriodReportSlots();

  // 연결·알림 구역이 들어가는 자리(현황일 때는 비어 있다).
  const partSlot = document.createElement("div");
  let partView: { element: HTMLElement; destroy: () => void } | null = null;

  function selectedGoal(): Goal | undefined {
    return goals.find((goal) => goal.id === selectedId);
  }

  // 지금 그려 둔 도구·탭의 내용 키. 15초마다 목록을 다시 받아도 같으면 단추를 다시 만들지 않는다(포커스·툴팁이 갱신에 지워지지 않게).
  let toolsKey: string | null = null;
  let tabsKey: string | null = null;

  /** 목표 줄의 도구: 목표 전체면 만들기, 목표 하나면 고치기·지우기. 목록을 받기 전이거나 목표를 못 찾았으면 비운다. */
  function renderTools(): void {
    const goal = selectedGoal();
    const key =
      selectedId === null ? "all" : goal === undefined ? "none" : goal.name;
    if (key === toolsKey) {
      return;
    }
    toolsKey = key;
    // 목표 이름이 바뀌어 단추를 새로 만들어도 포커스는 같은 단추(키)에 남긴다.
    const focusedKey =
      document.activeElement instanceof HTMLElement &&
      tools.contains(document.activeElement)
        ? document.activeElement.dataset.focusKey
        : undefined;
    if (selectedId === null) {
      const create = createIconButton({
        icon: "plus",
        label: "목표 만들기",
        onClick: () => {
          returnFocusKey = "goal-create";
          manager.openCreate();
        },
      });
      create.dataset.focusKey = "goal-create";
      tools.replaceChildren(create);
    } else if (goal === undefined) {
      tools.replaceChildren();
    } else {
      const edit = createIconButton({
        icon: "pencil",
        label: `${goal.name} 고치기`,
        // 단추는 이름이 바뀔 때만 다시 만든다 — 누를 때의 최신 목표(목표량·요일까지)를 넘긴다.
        onClick: () => {
          returnFocusKey = "goal-edit";
          manager.openEdit(selectedGoal() ?? goal);
        },
      });
      edit.dataset.focusKey = "goal-edit";
      const remove = createIconButton({
        icon: "trash",
        label: `${goal.name} 지우기`,
        tone: "danger",
        onClick: () => {
          returnFocusKey = "goal-delete";
          manager.openDelete(selectedGoal() ?? goal);
        },
      });
      remove.dataset.focusKey = "goal-delete";
      tools.replaceChildren(edit, remove);
    }
    if (focusedKey !== undefined) {
      (
        tools.querySelector<HTMLElement>(`[data-focus-key="${focusedKey}"]`) ??
        tools.querySelector<HTMLElement>("button")
      )?.focus();
    }
  }

  /** 구역 탭: 목표 하나를 고른 동안만. 누르면 다시 그리고, 포커스는 새로 눌린 탭에 둔다. */
  function renderTabs(): void {
    const key = selectedId === null || missing ? "none" : part;
    if (key === tabsKey) {
      return;
    }
    tabsKey = key;
    if (key === "none") {
      tabs.replaceChildren();
      return;
    }
    const hadFocus = tabs.contains(document.activeElement);
    tabs.replaceChildren(
      createSegmentedControl<Part>({
        options: PARTS,
        selected: part,
        onChange: (next) => showPart(next),
        ariaLabel: "목표 구역",
      }),
    );
    if (hadFocus) {
      tabs.querySelector<HTMLElement>('[aria-pressed="true"]')?.focus();
    }
  }

  function renderHeader(): void {
    const goal = selectedGoal();
    header.hidden = selectedId !== null && goal === undefined;
    title.textContent = goal?.name ?? ALL_GOALS_LABEL; // 목표 이름은 사용자가 쓴 글이라 textContent로만 넣는다
    meta.textContent = goal === undefined ? "" : describe(goal);
    meta.hidden = goal === undefined;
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

  function renderChrome(): void {
    carousel.update({
      goals: carouselGoals(goals, selectedId, todayText()),
      selectedId: missing ? null : selectedId,
    });
    renderTools();
    renderTabs();
    renderHeader();
  }

  /** 목표를 고른다(캐러셀·목표 관리 목록·오늘의 알림·만들기·지우기). 주소를 바꾸고 화면을 다시 그린다. */
  function select(id: number | null, nextPart: Part): void {
    selectedId = id;
    part = nextPart;
    missing = id !== null && selectedGoal() === undefined;
    keepInAddress();
    renderChrome();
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
    renderTabs();
    mountPart();
    view.reload();
  }

  /** 받은 목표 목록으로 고른 목표를 정리하고 화면 위쪽(캐러셀·도구·탭·제목)을 맞춘다. 가장 최근 조회일 때만 부른다. */
  function applyGoals(next: readonly Goal[]): void {
    goals = next;
    const wasMissing = missing;
    const first = !goalsSettled;
    goalsSettled = true;
    missing = selectedId !== null && selectedGoal() === undefined;
    renderChrome();
    if (first || missing !== wasMissing) {
      // 처음 받았으면 구역을 붙이고(구역이 붙은 주소로 열었을 때), 목표가 사라지거나 돌아왔으면 구역을 떼거나 붙인다.
      mountPart();
    }
    if (missing !== wasMissing) {
      // 내용 자리에 "찾을 수 없어요"를 보이거나 거둔다.
      view.reload();
    }
  }

  function missingView(): HTMLElement {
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

  /** 현황 왼쪽 아래의 "오늘의 알림"(구간과 무관하게 오늘 기준). 못 받았거나 목표가 하나도 없으면 없다(알림은 목표에 붙는다). */
  function todayAlertsCard(data: Overview, goalId: number | null): Node[] {
    if (data.todayAlerts === null || data.goals.length === 0) {
      return [];
    }
    return [
      createTodayAlerts({
        data: data.todayAlerts,
        goalId,
        onOpenGoal: (id) => select(id, "alerts"),
        launchable: data.launchable,
        // 알림 규칙은 그 목표의 알림 구역에서 만든다. 목표 전체를 보는 중이면 목표 관리에서 목표를 고르게 한다.
        onAddAlert: () =>
          goalId === null
            ? openManager("today-alert-add", "alerts")
            : showPart("alerts"),
      }),
    ];
  }

  /** 목표 전체의 현황: 모든 프로세스의 요약·차트(지금까지의 홈). */
  function allOverview(data: Overview): HTMLElement {
    const side: Node[] = [];
    // 목표가 하나도 없으면 목표를 만들러 가는 길을 먼저 보인다(비어 있는 요약만 보여서는 무엇을 해야 하는지 모른다).
    if (data.goals.length === 0) {
      side.push(
        createStatusView({
          state: "empty",
          text: "아직 목표가 없어요. 목표를 만들고 프로세스를 연결해 보세요.",
          action: {
            label: "목표 만들기",
            focusKey: "goal-create-empty",
            onClick: () => {
              returnFocusKey = "goal-create-empty";
              manager.openCreate();
            },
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
        onManageGoals: () => openManager("goal-manage", "overview"),
      }),
      ...todayAlertsCard(data, null),
    );
    return createDashboard(side, [
      createUsageChart(data.usage, data.launchable),
      ...reportBelow(data.report),
    ]);
  }

  /** 목표 하나의 현황: 그 목표의 요약과 연결한 프로세스·사이트별 차트. 새 집계는 없다 — 받은 응답에서 연결한 것만 고른다(docs/goals.md). */
  async function goalOverview(
    data: Overview,
    goal: Goal,
    period: Period,
  ): Promise<HTMLElement> {
    const sites =
      goal.sites.length > 0
        ? await loadSites(goal, period)
        : { rows: [], failed: [] };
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
              onClick: () => showPart("links"),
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
          onManageGoals: () => showPart("links"),
          manageLabel: "연결 관리",
        }),
        ...todayAlertsCard(data, goal.id),
      ],
      [chart, ...reportBelow(data.report)],
    );
  }

  /** 차트 아래 보고서 자리(하루·구간 보고서). 자리 안의 보고서는 늦게 오면 갈아 끼워지므로, 띄우는 간격은 감싸는 틀에 둔다. */
  function reportBelow(report: HTMLElement | null): HTMLElement[] {
    if (report === null) {
      return [];
    }
    const box = document.createElement("div");
    box.className = styles.report;
    box.append(report);
    return [box];
  }

  const view = createPeriodView({
    // 목표 줄(캐러셀·도구·탭)은 구간 이동과 한 줄에 나란히 놓는다(왼쪽). 다시 그려지는 내용 바깥이라 포커스가 갱신에 지워지지 않는다.
    leading: head,
    loadContent: async (period) => {
      const loadId = ++latestLoad;
      // 조회하는 동안 목표를 넘겨도 이 조회는 시작할 때의 선택으로 끝낸다(넘기면 새 조회가 시작되고, 이 화면은 PeriodView가 버린다).
      const goalId = selectedId;
      // 고른 목표를 못 찾았으면 구역 대신 현황 자리에 "찾을 수 없어요"를 보인다(구역은 떼어 냈다).
      const showsOverview = goalId === null || part === "overview" || missing;
      if (!showsOverview) {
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
      }
      const { from, to } = dayRange(period.start, period.end);
      // 오른쪽 아래 보고서(일: 하루 보고서, 주·월: 구간 보고서): 현황과 같이 받기 시작하되, 늦으면 기다리지 않는다.
      const now = new Date();
      const reportDay = goalScreenReportDay(period, now);
      const reportRequest =
        reportDay === null ? null : reports.request(reportDay);
      const reportRange = goalScreenReportRange(period, now);
      const rangeRequest =
        reportRange === null ? null : periodReports.request(reportRange);
      const [goalList, usage, progress, totals, todayAlerts, launchable] =
        await Promise.all([
          options.goals.load(),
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
      if (loadId === latestLoad) {
        applyGoals(goalList);
      }
      const data: Overview = {
        report:
          reportDay !== null && reportRequest !== null
            ? (
                await reports.place(reportRequest, {
                  day: reportDay,
                  goalId,
                })
              ).element
            : reportRange !== null && rangeRequest !== null
              ? await periodReports.place(rangeRequest, {
                  range: reportRange,
                  goalId,
                })
              : null,
        goals: goalList,
        usage,
        progress,
        totals,
        todayAlerts,
        launchable,
      };
      if (goalId === null) {
        return allOverview(data);
      }
      const goal = goalList.find((candidate) => candidate.id === goalId);
      return goal === undefined
        ? missingView()
        : goalOverview(data, goal, period);
    },
  });

  const page = document.createElement("div");
  page.className = styles.page;
  page.append(header, view.element, partSlot);
  root.replaceChildren(page);
  renderChrome();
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
    carousel.destroy();
    manager.destroy();
  };
}
