// 모음 화면의 가짜 자료. hub 없이 컴포넌트를 그리려고 화면 시험의 가짜 hub(e2e/fakeHub.ts)와 비슷한 값을 쓴다.
// 날짜는 고정이다(화면 시험이 시계도 이 날로 고정한다) — 스크린샷이 날마다 달라지지 않게.

import type {
  DailyReportGoal,
  Goal,
  GoalProgressResponse,
  ProcessSeries,
  RangeUsage,
  SiteRangeUsage,
  TodayAlerts,
} from "../api";
import { bucketsOf, type Period, periodContaining } from "../lib/period";
import type { ProcessSplit } from "../lib/processPick";
import { createGoalsStore, type GoalsStore } from "../state/goalsStore";

/** 모음 화면의 "지금": 2026-12-08(화) 14:00. */
export const NOW = new Date(2026, 11, 8, 14, 0);
export const TODAY: Period = periodContaining("day", NOW);

const DAY = {
  start: "2026-12-08T00:00:00+09:00",
  end: "2026-12-09T00:00:00+09:00",
};

function usageRow(process: string, active: number, idle = 0, background = 0) {
  return {
    process,
    active_seconds: active,
    idle_seconds: idle,
    background_seconds: background,
    total_seconds: active + idle + background,
  };
}

export const USAGE: RangeUsage = {
  ...DAY,
  by_process: [
    usageRow("Code.exe", 3600, 900, 600),
    usageRow("chrome.exe", 1800, 600, 1200),
    usageRow("Helper.exe", 60, 0, 1800),
  ],
  summary: {
    active_seconds: 5460,
    idle_seconds: 1500,
    top: { process: "Code.exe", active_seconds: 3600 },
  },
};

export const EMPTY_USAGE: RangeUsage = {
  ...DAY,
  by_process: [],
  summary: { active_seconds: 0, idle_seconds: 0, top: null },
};

/** 이름이 아주 긴 프로세스(줄임·줄바꿈을 보려고). */
export const LONG_NAME_USAGE: RangeUsage = {
  ...USAGE,
  by_process: [
    usageRow("VeryLongProcessNameForCheckingEllipsis.exe", 2400, 300, 0),
    usageRow("Code.exe", 1200),
  ],
};

export function goal(overrides: Partial<Goal> = {}): Goal {
  return {
    id: 1,
    name: "공부",
    daily_target_minutes: 120,
    weekdays: [0, 1, 2, 3, 4],
    processes: ["Code.exe"],
    sites: [{ browser: "chrome.exe", domain: "docs.python.org" }],
    start_date: null,
    end_date: null,
    link_minutes: [],
    created_at: "2026-11-01T00:00:00+09:00",
    updated_at: "2026-11-01T00:00:00+09:00",
    revision: 1,
    ...overrides,
  };
}

export const GOALS: Goal[] = [
  goal(),
  goal({
    id: 2,
    name: "운동 기록 정리",
    daily_target_minutes: 30,
    weekdays: [5, 6],
    processes: [],
    sites: [],
    start_date: "2026-12-01",
    end_date: "2026-12-31",
  }),
];

export const PROGRESS: GoalProgressResponse = {
  ...DAY,
  goals: [
    {
      id: 1,
      name: "공부",
      active_seconds: 4200,
      target_minutes: 120,
      processes: [{ process: "Code.exe", active_seconds: 3600 }],
      sites: [
        {
          browser: "chrome.exe",
          domain: "docs.python.org",
          active_seconds: 600,
        },
      ],
      start_date: null,
      end_date: null,
    },
  ],
  summary: {
    active_seconds: 4200,
    target_minutes: 120,
    top: { process: "Code.exe", active_seconds: 3600, site: null },
  },
};

export const SITES: SiteRangeUsage = {
  ...DAY,
  by_site: [
    {
      domain: "docs.python.org",
      active_seconds: 600,
      idle_seconds: 120,
      total_seconds: 720,
    },
    {
      domain: "github.com",
      active_seconds: 300,
      idle_seconds: 0,
      total_seconds: 300,
    },
  ],
};

/** 하루를 시간 칸으로 나눈 사용량(오전 9시~오후 1시에만 기록). */
export const DAY_BUCKETS = bucketsOf(TODAY);
export const SERIES: ProcessSeries = {
  process: "Code.exe",
  buckets: DAY_BUCKETS.map((bucket) => {
    const hour = bucket.start.getHours();
    const active = hour >= 9 && hour <= 13 ? 600 + (hour - 9) * 300 : 0;
    const idle = active > 0 ? 300 : 0;
    return {
      start: bucket.start.toISOString(),
      end: bucket.end.toISOString(),
      active_seconds: active,
      idle_seconds: idle,
      background_seconds: 0,
      total_seconds: active + idle,
    };
  }),
};

export const REPORT_SETTINGS = {
  enabled: true,
  send_time: "09:00",
  updated_at: null,
  is_default: true,
};

export const ALERTS: TodayAlerts = {
  alerts: [
    {
      id: 1,
      goal_id: 1,
      goal_name: "공부",
      target_process: "Code.exe",
      deadline: "12:00",
      min_minutes: 30,
      active_minutes: 60,
      state: "met",
      notified: false,
    },
    {
      id: 2,
      goal_id: 1,
      goal_name: "공부",
      target_process: null,
      deadline: "18:00",
      min_minutes: 120,
      active_minutes: 70,
      state: "pending",
      notified: false,
    },
    {
      id: 3,
      goal_id: 2,
      goal_name: "운동 기록 정리",
      target_process: null,
      deadline: "10:00",
      min_minutes: 10,
      active_minutes: 0,
      state: "missed",
      notified: true,
    },
  ],
  goals_with_rules: [1, 2],
  notifier_running: true,
};

export const NO_ALERTS: TodayAlerts = {
  alerts: [],
  goals_with_rules: [],
  notifier_running: true,
};

export const REPORT_GOAL: DailyReportGoal = {
  goal_id: 1,
  goal_name: "공부",
  minutes: 102,
  target_minutes: 120,
  rate: 85,
  streak: 3,
  links: [
    { name: "Code.exe", minutes: 90 },
    { name: "docs.python.org", minutes: 12 },
  ],
};

export const SPLIT: ProcessSplit = {
  linked: ["Code.exe"],
  available: ["chrome.exe", "Helper.exe"],
  takenByOthers: [{ process: "Notion.exe", goalName: "운동 기록 정리" }],
  blocked: [],
  linkedSites: [{ browser: "chrome.exe", domain: "docs.python.org" }],
  availableSites: [{ browser: "chrome.exe", domain: "github.com" }],
  takenSitesByOthers: [],
};

/** 버튼 등에 넘기는 "아무것도 하지 않음". */
export function noop(): void {}

/** 저장하는 척만 하는 onSubmit(폼이 바쁨 상태를 잠깐 보인다). */
export async function pretendSave(): Promise<void> {}

/** 모음 화면의 목표 목록: 가짜 목표를 주고, 고치거나 지워도 답하지 않는다(저장 중에 머문다 — 모음은 모양만 본다). */
export function catalogGoals(): GoalsStore {
  return createGoalsStore({
    fetchGoals: async () => GOALS,
    createGoal: () => new Promise(noop),
    reviseGoal: () => new Promise(noop),
    deleteGoal: () => new Promise(noop),
  });
}
