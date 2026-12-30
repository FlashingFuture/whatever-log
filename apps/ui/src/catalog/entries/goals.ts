// 목표·알림 컴포넌트(components/goals)의 모습들.

import type { GoalProgressResponse } from "../../api";

import { createAlertForm } from "../../components/goals/AlertForm";
import { createGoalAlertsSummary } from "../../components/goals/GoalAlertsSummary";
import { createGoalCarousel } from "../../components/goals/GoalCarousel";
import { createGoalConnections } from "../../components/goals/GoalConnections";
import { createGoalForm } from "../../components/goals/GoalForm";
import { createGoalHead } from "../../components/goals/GoalHead";
import { createGoalList } from "../../components/goals/GoalList";
import {
  createGoalOverview,
  type OverviewData,
} from "../../components/goals/GoalOverview";
import { createGoalProcesses } from "../../components/goals/GoalProcesses";
import { createGoalSettings } from "../../components/goals/GoalSettings";
import { createPeriodField } from "../../components/goals/PeriodField";
import { createScheduleForm } from "../../components/goals/ScheduleForm";
import { createTodayAlerts } from "../../components/goals/TodayAlerts";
import { createTodayGoalCard } from "../../components/goals/TodayGoalCard";
import {
  ALERTS,
  catalogGoals,
  GOALS,
  goal,
  NO_ALERTS,
  noop,
  PROGRESS,
  pretendSave,
  SITES,
  SPLIT,
  USAGE,
} from "../fixtures";
import { sized } from "../parts";
import type { CatalogEntry } from "../types";

const LAUNCHABLE = new Set(["Code.exe"]);

/** 목표 설정 화면의 알림 규칙 한 줄(만든 순서). */
function rule(
  id: number,
  fields: { target_process?: string | null; enabled?: boolean } = {},
) {
  return {
    id,
    goal_id: 1,
    target_process: fields.target_process ?? null,
    deadline: "21:00",
    min_minutes: 30,
    weekdays: [0, 1, 2, 3, 4],
    enabled: fields.enabled ?? true,
  };
}

/** 알림 구역이 받는 규칙(hub의 응답 모양 — 판 번호·시각까지). */
function alertRow(
  id: number,
  fields: { target_process?: string | null; enabled?: boolean } = {},
) {
  return {
    ...rule(id, fields),
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-01T00:00:00Z",
    revision: 1,
  };
}

/** 알림 구역(목표 화면의 "알림"): 규칙을 주고, 만들기·고치기·지우기는 답하지 않는다(저장 중에 머문다 — 모음은 모양만 본다). */
function goalSettings(
  fetchAlerts: () => Promise<ReturnType<typeof alertRow>[]>,
) {
  return createGoalSettings({
    goalId: 1,
    goals: catalogGoals(),
    api: {
      fetchAlerts,
      createAlert: () => new Promise(noop),
      updateAlert: () => new Promise(noop),
      deleteAlert: () => new Promise(noop),
    },
  }).element;
}

/** 연결 구역(목표 화면의 "연결"): 기록된 프로세스·사이트를 준다. 옮기면 목표 저장소가 답하지 않는다(저장 중에 머문다). */
function goalConnections(
  sites: () => Promise<{ browser: string; domain: string }[]>,
) {
  return createGoalConnections({
    goalId: 1,
    goals: catalogGoals(),
    api: {
      fetchTrackedProcesses: async () => [
        "Code.exe",
        "chrome.exe",
        "notepad.exe",
        "Slack.exe",
      ],
      fetchTrackedSites: sites,
    },
  }).element;
}

/** 목표 화면의 목표 줄과 제목을 한 덩어리로(화면에서는 제목이 위, 목표 줄이 구간 이동 줄 왼쪽에 있다). */
function goalHead(selectedId: number | null) {
  const head = createGoalHead({
    onSelect: noop,
    onCreate: noop,
    onEdit: noop,
    onDelete: noop,
    onPart: noop,
  });
  head.update({ goals: GOALS, selectedId, missing: false, part: "overview" });
  const box = document.createElement("div");
  box.append(head.header, head.row);
  return box;
}

/** 목표 화면의 현황이 받는 자료(오늘, 보고서 자리 없음). */
const OVERVIEW: OverviewData = {
  goals: GOALS,
  usage: USAGE,
  progress: PROGRESS,
  totals: null,
  todayAlerts: NO_ALERTS,
  launchable: LAUNCHABLE,
  report: null,
};

/**
 * 연결한 것이 없는 둘째 목표도 넣은 진행 자료. hub는 연결이 없는 목표도 0초로 싣는다 — 빼고 그리면 화면이 "목표를 못 찾음"으로 보고
 * 전체 요약(실제 가장 길게 수행한 프로세스)을 보여, 앱에서는 진행 자료를 못 받았을 때만 나오는 모습이 된다. 모음의 날(화요일)은 이 목표의
 * 요일(토·일)이 아니라 목표량이 0분이다(hub의 period_target_minutes와 같다).
 */
const PROGRESS_WITH_UNLINKED: GoalProgressResponse = {
  ...PROGRESS,
  goals: [
    ...PROGRESS.goals,
    {
      id: GOALS[1].id,
      name: GOALS[1].name,
      active_seconds: 0,
      target_minutes: 0,
      processes: [],
      sites: [],
      start_date: GOALS[1].start_date,
      end_date: GOALS[1].end_date,
    },
  ],
};

const OVERVIEW_ACTIONS = {
  onOpenGoalAlerts: noop,
  onAddAlert: noop,
  onShowLinks: noop,
};

export const GOAL_ENTRIES: CatalogEntry[] = [
  {
    id: "goal-alerts-summary",
    title: "목표 설정의 목표 하나의 알림 (GoalAlertsSummary)",
    states: [
      {
        name: "규칙 여럿(꺼진 것 포함)",
        render: () =>
          sized(
            "20rem",
            createGoalAlertsSummary({
              goal: { id: 1, name: "공부" },
              alerts: [
                rule(1),
                rule(2, { target_process: "Code.exe" }),
                rule(3, { enabled: false }),
              ],
              note: null,
              ended: false,
            }),
          ),
      },
      {
        name: "규칙 없음",
        render: () =>
          sized(
            "20rem",
            createGoalAlertsSummary({
              goal: { id: 2, name: "운동" },
              alerts: [],
              note: null,
              ended: false,
            }),
          ),
      },
      {
        name: "기간이 끝난 목표 · 긴 이름",
        render: () =>
          sized(
            "20rem",
            createGoalAlertsSummary({
              goal: {
                id: 3,
                name: "아주 긴 이름의 목표 — 겨울 방학 동안 매일 알고리즘 문제 풀기",
              },
              alerts: [rule(4)],
              note: "기간이 끝난 목표라 알림이 가지 않아요.",
              ended: true,
            }),
          ),
      },
      {
        name: "기간이 끝난 목표 · 규칙 없음(링크 없음)",
        render: () =>
          sized(
            "20rem",
            createGoalAlertsSummary({
              goal: { id: 4, name: "가을 독서" },
              alerts: [],
              note: "기간이 끝난 목표라 알림이 가지 않아요.",
              ended: true,
            }),
          ),
      },
    ],
  },
  {
    id: "today-goal-card",
    title: "홈의 목표 하나의 오늘 (TodayGoalCard)",
    states: [
      {
        name: "진행 중(연속 달성·다음 알림)",
        render: () =>
          sized(
            "16rem",
            createTodayGoalCard({
              goal: { id: 1, name: "공부", active_seconds: 3600 },
              rate: {
                percent: 50,
                achievedSeconds: 3600,
                targetSeconds: 7200,
                basis: "total",
              },
              streak: "어제까지 3일 연속 달성",
              nextAlert: "다음 알림 · Code.exe 23:00까지 60/90분",
            }),
          ),
      },
      {
        name: "넘침 · 현 기기 기준",
        render: () =>
          sized(
            "16rem",
            createTodayGoalCard({
              goal: { id: 2, name: "운동 기록", active_seconds: 2700 },
              rate: {
                percent: 150,
                achievedSeconds: 2700,
                targetSeconds: 1800,
                basis: "device",
              },
              streak: null,
              nextAlert: null,
            }),
          ),
      },
      {
        name: "목표 없는 요일 · 긴 이름",
        render: () =>
          sized(
            "16rem",
            createTodayGoalCard({
              goal: {
                id: 3,
                name: "아주 긴 이름의 목표 — 주말마다 사이드 프로젝트 정리하기",
                active_seconds: 600,
              },
              rate: null,
              streak: null,
              nextAlert: null,
            }),
          ),
      },
    ],
  },
  {
    id: "goal-carousel",
    title: "목표 고르기 (GoalCarousel)",
    states: [
      {
        name: "목표 하나 고름",
        render: () => {
          const carousel = createGoalCarousel({ onSelect: noop });
          carousel.update({ goals: GOALS, selectedId: 1 });
          return sized("16rem", carousel.element);
        },
      },
    ],
  },
  {
    id: "goal-head",
    title: "목표 화면의 제목과 목표 줄 (GoalHead)",
    states: [
      { name: "목표 전체", render: () => sized("40rem", goalHead(null)) },
      { name: "목표 하나(현황)", render: () => sized("40rem", goalHead(1)) },
    ],
  },
  {
    id: "goal-overview",
    title: "목표 하나의 현황 (GoalOverview)",
    states: [
      {
        name: "프로세스·사이트, 한 브라우저는 못 받음",
        wide: true,
        render: () =>
          createGoalOverview(
            OVERVIEW,
            GOALS[0],
            {
              rows: SITES.by_site
                .slice(0, 1)
                .map((row) => ({ ...row, browser: "chrome.exe" })),
              failed: ["msedge.exe"],
            },
            OVERVIEW_ACTIONS,
          ),
      },
      {
        name: "연결한 것 없음",
        wide: true,
        render: () =>
          createGoalOverview(
            { ...OVERVIEW, progress: PROGRESS_WITH_UNLINKED },
            GOALS[1],
            { rows: [], failed: [] },
            OVERVIEW_ACTIONS,
          ),
      },
    ],
  },
  {
    id: "goal-list",
    title: "목표 목록 (GoalList)",
    states: [
      {
        name: "고치기·지우기",
        render: () =>
          sized(
            "28rem",
            createGoalList({
              goals: GOALS,
              onOpen: noop,
              onEdit: noop,
              onDelete: noop,
            }),
          ),
      },
      {
        name: "고를 수 없는 줄",
        render: () =>
          sized(
            "28rem",
            createGoalList({
              goals: GOALS,
              onOpen: noop,
              status: (item) =>
                item.id === 2 ? { note: "이미 연결됨", disabled: true } : null,
            }),
          ),
      },
    ],
  },
  {
    id: "goal-form",
    title: "목표 폼 (GoalForm, PeriodField)",
    states: [
      {
        name: "새 목표",
        render: () =>
          sized(
            "28rem",
            createGoalForm({
              goal: null,
              onSubmit: pretendSave,
              onCancel: noop,
            }),
          ),
      },
      {
        name: "고치기·안내",
        render: () =>
          sized(
            "28rem",
            createGoalForm({
              goal: GOALS[1],
              notice: "다른 PC에서 고친 목표예요.",
              onSubmit: pretendSave,
              onCancel: noop,
            }),
          ),
      },
      {
        name: "기간만",
        render: () =>
          sized(
            "28rem",
            createPeriodField({ start: "2026-12-01", end: "2026-12-31" })
              .element,
          ),
      },
    ],
  },
  {
    id: "goal-settings",
    title: "목표 화면의 알림 구역 (GoalSettings)",
    states: [
      {
        name: "규칙 여럿(꺼진 것 포함)",
        render: () =>
          sized(
            "28rem",
            goalSettings(async () => [
              alertRow(1),
              alertRow(2, { target_process: "Code.exe" }),
              alertRow(3, { enabled: false }),
            ]),
          ),
      },
      {
        name: "규칙 없음",
        render: () =>
          sized(
            "28rem",
            goalSettings(async () => []),
          ),
      },
      {
        name: "불러오지 못함",
        render: () =>
          sized(
            "28rem",
            goalSettings(() => Promise.reject(new Error("hub 꺼짐"))),
          ),
      },
    ],
  },
  {
    id: "goal-connections",
    title: "목표 화면의 연결 구역 (GoalConnections)",
    states: [
      {
        name: "프로세스·사이트",
        wide: true,
        render: () =>
          goalConnections(async () => [
            { browser: "chrome.exe", domain: "docs.python.org" },
            { browser: "chrome.exe", domain: "github.com" },
          ]),
      },
      {
        name: "사이트 목록을 못 받음(프로세스만)",
        wide: true,
        render: () =>
          goalConnections(() => Promise.reject(new Error("옛 hub"))),
      },
    ],
  },
  {
    id: "goal-processes",
    title: "연결 옮기기 (GoalProcesses)",
    states: [
      {
        name: "기본",
        render: () =>
          createGoalProcesses({
            goal: goal(),
            split: SPLIT,
            busy: false,
            onMove: noop,
          }),
      },
    ],
  },
  {
    id: "today-alerts",
    title: "오늘의 알림 (TodayAlerts)",
    states: [
      {
        name: "채움·진행 중·놓침",
        render: () =>
          sized(
            "24rem",
            createTodayAlerts({
              data: ALERTS,
              goalId: null,
              onOpenGoal: noop,
              onAddAlert: noop,
              launchable: LAUNCHABLE,
            }),
          ),
      },
      {
        name: "규칙 없음",
        render: () =>
          sized(
            "24rem",
            createTodayAlerts({
              data: NO_ALERTS,
              goalId: null,
              onOpenGoal: noop,
              onAddAlert: noop,
            }),
          ),
      },
    ],
  },
  {
    id: "alert-form",
    title: "알림 폼 (AlertForm)",
    states: [
      {
        name: "새 규칙",
        render: () =>
          sized(
            "28rem",
            createAlertForm({
              alert: null,
              processes: ["Code.exe", "chrome.exe"],
              onSubmit: pretendSave,
              onCancel: noop,
            }),
          ),
      },
    ],
  },
  {
    id: "schedule-form",
    title: "보고서 메일 일정 폼 (ScheduleForm)",
    states: [
      {
        name: "매주·다른 시간대",
        render: () =>
          sized(
            "28rem",
            createScheduleForm({
              goals: GOALS,
              goalId: 1,
              initial: {
                frequency: "weekly",
                weekday: 0,
                day_of_month: null,
                send_time: "09:00",
              },
              allowDaily: true,
              timezone: "America/New_York",
              localTimezone: "Asia/Seoul",
              submitLabel: "신청",
              onSubmit: pretendSave,
              onCancel: noop,
            }),
          ),
      },
    ],
  },
];
