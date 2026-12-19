import {
  type DailyReportDay,
  fetchDailyReport,
  fetchGoalProgress,
  fetchGoals,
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
import { createGoalCarousel } from "../components/goals/GoalCarousel";
import { createGoalConnections } from "../components/goals/GoalConnections";
import { createGoalManager } from "../components/goals/GoalManager";
import { createGoalSettings } from "../components/goals/GoalSettings";
import { createReportSettingsDialog } from "../components/goals/ReportSettingsDialog";
import { createTodayAlerts } from "../components/goals/TodayAlerts";
import { createPeriodView } from "../components/period/PeriodView";
import {
  createGoalReport,
  type GoalReportState,
} from "../components/report/GoalReport";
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
import { goalScreenReportDay } from "../lib/report";
import { createSerialQueue } from "../lib/serialQueue";
import { settleWithin } from "../lib/settle";
import { maxOf } from "../lib/stats";
import { syncNotice } from "../lib/syncNotice";
import { createRouteLink, HOME, replaceRoute } from "../router/router";
import type { AccountStore } from "../state/accountStore";
import styles from "./GoalsPage.module.css";

/** 목표 하나를 고른 동안의 구역(목표 줄의 탭). 현황만 구간을 따르고 15초마다 다시 그려진다. */
type Part = "overview" | "links" | "alerts";

const PARTS: { value: Part; label: string }[] = [
  { value: "overview", label: "현황" },
  { value: "links", label: "연결" },
  { value: "alerts", label: "알림" },
];

function paragraph(text: string, className: string): HTMLParagraphElement {
  const element = document.createElement("p");
  element.className = className;
  element.textContent = text;
  return element;
}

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

/** 보고서는 덤이다 — 이만큼만 기다리고 늦으면 현황을 먼저 그리고 보고서 자리는 도착하면 채운다(docs/ui.md 지켜야 할 화면 동작 10). */
const REPORT_WAIT_MS = 300;

/** 현황을 그리는 데 쓰는, 한 번의 조회로 받은 것. */
interface Overview {
  /** 오른쪽 아래 보고서 자리(일 구간일 때만). */
  report: HTMLElement | null;
  goals: Goal[];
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
 * 고른 목표는 주소에 남긴다(`replaceRoute` — 기록은 늘리지 않는다). 캐러셀·모달·탭은 15초마다 다시 그려지는 내용 밖에 둔다. 돌려주는 함수로 화면을 정리한다.
 */
export function mountGoalsPage(
  root: HTMLElement,
  initialGoalId: number | null,
  options: { account: AccountStore },
): () => void {
  // 고른 목표(null = 목표 전체)와 그 목표의 구역. 목표를 넘겨도 구역은 그대로다(목표마다 알림을 견주어 보기 쉽게) — 목표 전체를 지나도
  // 기억해 두고(목표 전체에는 구역이 없다), 다음 목표에서 다시 연다.
  let selectedId = initialGoalId;
  let part: Part = "overview";
  // 가장 최근에 받은 목표 목록(종료된 목표 포함). 고치기·지우기 단추가 넘길 목표를 여기서 찾는다.
  let goals: Goal[] = [];
  // 고른 목표가 목록에 없다(주소의 목표가 없거나 그새 지워졌다) — 도구·탭·구역을 감추고 찾을 수 없다고 알린다.
  let missing = false;
  // 가장 최근에 시작한 조회의 번호. 구간을 빠르게 넘기면 조회가 겹치는데, PeriodView는 늦게 온 응답의 **화면**만 버린다 —
  // 캐러셀·제목·도구는 여기서 따로 지켜야 한다. 화면을 떠난 뒤에는 아무것도 바꾸지 않게 해제할 때도 올린다.
  let latestLoad = 0;

  // 목표 관리 창을 닫으면 포커스를 돌려줄 단추(data-focus-key). 그 단추가 그새 사라졌으면 목표 줄의 첫 도구로.
  let returnFocusKey = "goal-manage";
  // 목표를 고치는 저장들(연결 구역·수정 폼)의 줄. 화면에 하나라 목표를 넘겨도 앞 목표의 저장이 끝난 뒤에 다음 저장이 간다.
  const saves = createSerialQueue();
  // 목표 관리 목록에서 목표를 고르면 열 구역. 오늘의 알림의 "알림 추가"로 열었으면 알림이다.
  let openPartFromList: Part = "overview";
  const manager = createGoalManager({
    // 로그인한 상태에서 만드는 목표는 이름·목표 시간·요일이 서버에도 저장되므로, 목표를 만드는 화면에서 알린다.
    notice: () => syncNotice(options.account.getState()),
    saves,
    onChange: () => view.refresh(),
    onOpenGoal: (goal) => select(goal.id, openPartFromList),
    // 만든 다음 할 일은 연결이다. 목록에는 다음 조회 전까지 없으니 받은 목표를 바로 넣는다.
    onCreated: (goal) => {
      goals = [...goals, goal];
      select(goal.id, "links");
    },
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

  // 하루 보고서 알림 설정 창. 카드(15초마다 다시 그려진다) 밖에 두고, 닫히면 지금 있는 카드의 "설정"으로 포커스를 돌려준다.
  // 그새 카드가 빠졌으면(갱신 중 알림 조회 실패) 요약에 늘 있는 관리 링크로.
  const reportSettings = createReportSettingsDialog({
    onSaved: () => view.refresh(),
    onClose: () =>
      (
        root.querySelector<HTMLElement>('[data-focus-key="report-settings"]') ??
        root.querySelector<HTMLElement>('[data-focus-key="goal-manage"]')
      )?.focus(),
  });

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

  // 받은 하루 보고서(날 → 응답). 작성한 보고서는 바뀌지 않아 15초 갱신마다 다시 묻지 않는다 — 아직 볼 수 없는 날(not_ready, 00:05 전)만
  // 담지 않아 다음 갱신에 다시 묻는다. 받지 못한 것도 담지 않는다.
  const reports = new Map<string, DailyReportDay>();

  /** 그날 보고서 자리의 상태. 거부되지 않는다(못 받으면 failed). */
  function loadReport(day: string): Promise<GoalReportState> {
    const cached = reports.get(day);
    if (cached !== undefined) {
      return Promise.resolve({ kind: "loaded", result: cached });
    }
    return fetchDailyReport(day).then(
      (result): GoalReportState => {
        if (result.status !== "not_ready") {
          reports.set(day, result);
        }
        return { kind: "loaded", result };
      },
      (): GoalReportState => ({ kind: "failed" }),
    );
  }

  /** 보고서 자리를 만든다. 늦으면 "불러오는 중"으로 두고, 도착하면(그 자리가 아직 화면에 있으면) 갈아 끼운다. */
  async function reportSlot(
    day: string,
    goalId: number | null,
    request: Promise<GoalReportState>,
  ): Promise<HTMLElement> {
    const settled = await settleWithin(request, REPORT_WAIT_MS);
    const slot = createGoalReport({
      day,
      goalId,
      state: settled ?? { kind: "loading" },
    });
    if (settled === undefined) {
      void request.then((state) => {
        if (slot.isConnected) {
          slot.replaceWith(createGoalReport({ day, goalId, state }));
        }
      });
    }
    return slot;
  }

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
    const goalId = selectedId;
    if (goalId !== null && !missing && part === "links") {
      partView = createGoalConnections({
        goalId,
        saves,
        onChange: () => view.refresh(),
      });
    } else if (goalId !== null && !missing && part === "alerts") {
      partView = createGoalSettings(goalId);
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
    replaceRoute(
      id === null ? { name: "goals" } : { name: "goal", goalId: id },
    );
    renderChrome();
    mountPart();
    // 앞 목표·구역으로 시작한 조회가 늦게 와 새 목표 아래에 그려지지 않게 버리고 다시 부른다.
    view.reload();
  }

  function showPart(next: Part): void {
    part = next;
    renderTabs();
    mountPart();
    view.reload();
  }

  /** 받은 목표 목록으로 고른 목표를 정리하고 화면 위쪽(캐러셀·도구·탭·제목)을 맞춘다. 가장 최근 조회일 때만 부른다. */
  function applyGoals(next: Goal[]): void {
    goals = next;
    const wasMissing = missing;
    missing = selectedId !== null && selectedGoal() === undefined;
    renderChrome();
    if (missing !== wasMissing) {
      // 구역을 떼거나 붙이고, 내용 자리에 "찾을 수 없어요"를 보이거나 거둔다.
      mountPart();
      view.reload();
    }
  }

  function missingView(): HTMLElement {
    const box = document.createElement("div");
    const home = createRouteLink(HOME);
    home.textContent = "홈으로";
    box.append(
      paragraph("목표를 찾을 수 없어요. 지워졌을 수 있어요.", styles.notice),
      home,
    );
    return box;
  }

  /** 현황 왼쪽 아래의 "오늘의 알림"(구간과 무관하게 오늘 기준). 못 받았거나 목표가 하나도 없으면 없다(알림은 목표에 붙는다). */
  function todayAlertsCard(data: Overview, goalId: number | null): Node[] {
    if (data.todayAlerts === null || data.goals.length === 0) {
      return [];
    }
    const todayAlerts = data.todayAlerts;
    return [
      createTodayAlerts({
        data: todayAlerts,
        goalId,
        onOpenGoal: (id) => select(id, "alerts"),
        launchable: data.launchable,
        // 알림 규칙은 그 목표의 알림 구역에서 만든다. 목표 전체를 보는 중이면 목표 관리에서 목표를 고르게 한다.
        onAddAlert: () =>
          goalId === null
            ? openManager("today-alert-add", "alerts")
            : showPart("alerts"),
        onEditReportSettings: () =>
          reportSettings.open(todayAlerts.daily_report),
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
      ...(data.report ? [data.report] : []),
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
        paragraph(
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
      [chart, ...(data.report ? [data.report] : [])],
    );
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
        // 목록을 못 받으면 위쪽을 그대로 둔다(구역이 스스로 실패를 알린다).
        fetchGoals().then(
          (next) => {
            if (loadId === latestLoad) {
              applyGoals(next);
            }
          },
          () => {},
        );
        return document.createElement("div");
      }
      const { from, to } = dayRange(period.start, period.end);
      // 오른쪽 아래 보고서(일 구간만): 현황과 같이 받기 시작하되, 늦으면 기다리지 않는다.
      const reportDay = goalScreenReportDay(period, new Date());
      const reportRequest = reportDay === null ? null : loadReport(reportDay);
      const [goalList, usage, progress, totals, todayAlerts, launchable] =
        await Promise.all([
          fetchGoals(),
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
          reportDay === null || reportRequest === null
            ? null
            : await reportSlot(reportDay, goalId, reportRequest),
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
  return () => {
    latestLoad++;
    partView?.destroy();
    view.destroy();
    carousel.destroy();
    manager.destroy();
    reportSettings.destroy();
  };
}
