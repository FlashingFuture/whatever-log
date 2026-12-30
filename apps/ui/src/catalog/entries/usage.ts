// 사용 시간을 보이는 컴포넌트(components/usage)의 모습들.

import { createBucketChart } from "../../components/usage/BucketChart";
import { createGoalTargetColumn } from "../../components/usage/GoalTargetColumn";
import { createLaunchButton } from "../../components/usage/LaunchButton";
import { createProcessColumn } from "../../components/usage/ProcessColumn";
import {
  createProcessIcon,
  createSiteIcon,
} from "../../components/usage/ProcessIcon";
import { createProcessSummary } from "../../components/usage/ProcessSummary";
import {
  createSiteUsageList,
  createSiteUsageLoading,
  createSiteUsageUnavailable,
} from "../../components/usage/SiteUsageList";
import { createUsageBar } from "../../components/usage/UsageBar";
import {
  createColumnChart,
  createUsageChart,
} from "../../components/usage/UsageChart";
import { createUsageLegend } from "../../components/usage/UsageLegend";
import { createUsageRow } from "../../components/usage/UsageRow";
import { createUsageSummary } from "../../components/usage/UsageSummary";
import { goalProcessRows, goalTargets } from "../../lib/goalOverview";
import {
  DAY_BUCKETS,
  EMPTY_USAGE,
  LONG_NAME_USAGE,
  noop,
  PROGRESS,
  SERIES,
  SITES,
  USAGE,
} from "../fixtures";
import { row, sized, text } from "../parts";
import type { CatalogEntry } from "../types";

const CODE = USAGE.by_process[0];
const LAUNCHABLE = new Set(["Code.exe", "chrome.exe"]);

export const USAGE_ENTRIES: CatalogEntry[] = [
  {
    id: "usage-bar",
    title: "사용 막대 (UsageBar, UsageLegend)",
    states: [
      { name: "범례", render: () => createUsageLegend() },
      {
        name: "막대(가장 긴 것 기준)",
        render: () => sized("20rem", createUsageBar(CODE, CODE.total_seconds)),
      },
    ],
  },
  {
    id: "usage-row",
    title: "사용 줄 (UsageRow)",
    states: [
      {
        name: "기본",
        render: () =>
          sized(
            "28rem",
            createUsageRow({
              label: text("Code.exe"),
              usage: CODE,
              maxTotal: CODE.total_seconds,
              description: "1시간 0분",
            }),
          ),
      },
    ],
  },
  {
    id: "process-icon",
    title: "프로세스·사이트 아이콘 (ProcessIcon)",
    states: [
      {
        name: "작게·크게(hub가 없으면 첫 글자)",
        render: () =>
          row(
            createProcessIcon("Code.exe"),
            createProcessIcon("Code.exe", { large: true }),
            createSiteIcon("github.com"),
            createSiteIcon("github.com", { large: true }),
          ),
      },
    ],
  },
  {
    id: "launch-button",
    title: "실행 단추 (LaunchButton)",
    states: [
      {
        name: "글자·작게",
        render: () =>
          row(
            createLaunchButton("Code.exe"),
            createLaunchButton("Code.exe", { compact: true }),
          ),
      },
    ],
  },
  {
    id: "usage-chart",
    title: "사용 차트 (UsageChart, ProcessColumn)",
    states: [
      {
        name: "기본",
        wide: true,
        render: () => createUsageChart(USAGE, LAUNCHABLE),
      },
      {
        name: "긴 이름",
        wide: true,
        render: () => createUsageChart(LONG_NAME_USAGE),
      },
      { name: "비어 있음", render: () => createUsageChart(EMPTY_USAGE) },
      {
        name: "칸 하나",
        render: () =>
          sized(
            "8rem",
            createProcessColumn(CODE, CODE.total_seconds, LAUNCHABLE),
          ),
      },
    ],
  },
  {
    id: "goal-target-chart",
    title: "목표 차트 (GoalTargetColumn)",
    states: [
      {
        // 목표 화면의 현황: 연결한 프로세스와 사이트마다 한 칸.
        name: "고른 목표",
        wide: true,
        render: () => {
          const goal = PROGRESS.goals[0];
          const targets = goalTargets(
            goalProcessRows(
              goal.processes.map((item) => item.process),
              USAGE.by_process,
            ),
            goal.sites.map((site) => ({
              ...site,
              idle_seconds: 0,
              total_seconds: site.active_seconds,
            })),
          );
          const max = Math.max(
            ...targets.map((target) => target.usage.total_seconds),
          );
          return createColumnChart(
            targets.map((target) =>
              createGoalTargetColumn(target, max, LAUNCHABLE),
            ),
            "",
          );
        },
      },
      {
        name: "사이트 칸",
        render: () =>
          sized(
            "8rem",
            createGoalTargetColumn(
              {
                kind: "site",
                browser: "chrome.exe",
                domain: "docs.python.org",
                usage: {
                  active_seconds: 600,
                  idle_seconds: 120,
                  background_seconds: 0,
                  total_seconds: 720,
                },
              },
              3600,
            ),
          ),
      },
    ],
  },
  {
    id: "bucket-chart",
    title: "시간대 차트 (BucketChart)",
    states: [
      {
        name: "하루",
        wide: true,
        render: () => createBucketChart("day", SERIES, DAY_BUCKETS),
      },
      {
        name: "비어 있음",
        render: () =>
          createBucketChart(
            "day",
            {
              process: "Code.exe",
              buckets: SERIES.buckets.map((bucket) => ({
                ...bucket,
                active_seconds: 0,
                idle_seconds: 0,
                total_seconds: 0,
              })),
            },
            DAY_BUCKETS,
          ),
      },
    ],
  },
  {
    id: "usage-summary",
    title: "요약 (UsageSummary · ProcessSummary)",
    states: [
      {
        name: "목표 전체",
        render: () =>
          sized(
            "16rem",
            createUsageSummary({
              usage: USAGE,
              progress: PROGRESS,
              totals: { state: "synced", goals: [{ id: 1, minutes: 95 }] },
              selectedGoalId: null,
              onManageGoals: noop,
            }),
          ),
      },
      {
        name: "고른 목표",
        render: () =>
          sized(
            "16rem",
            createUsageSummary({
              usage: USAGE,
              progress: PROGRESS,
              totals: { state: "local", goals: [] },
              selectedGoalId: 1,
              onManageGoals: noop,
            }),
          ),
      },
      {
        name: "프로세스 상세",
        render: () =>
          sized(
            "16rem",
            createProcessSummary({ usage: CODE, onLinkGoal: noop }),
          ),
      },
    ],
  },
  {
    id: "site-usage-list",
    title: "사이트 목록 (SiteUsageList)",
    states: [
      {
        name: "기본",
        render: () => sized("24rem", createSiteUsageList(SITES)),
      },
      {
        name: "불러오는 중",
        render: () => sized("24rem", createSiteUsageLoading()),
      },
      {
        name: "못 받음",
        render: () => sized("24rem", createSiteUsageUnavailable()),
      },
    ],
  },
];
