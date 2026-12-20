// 목표·알림 컴포넌트(components/goals)의 모습들.

import { createAlertForm } from "../../components/goals/AlertForm";
import { createGoalCarousel } from "../../components/goals/GoalCarousel";
import { createGoalForm } from "../../components/goals/GoalForm";
import { createGoalList } from "../../components/goals/GoalList";
import { createGoalProcesses } from "../../components/goals/GoalProcesses";
import { createPeriodField } from "../../components/goals/PeriodField";
import { createScheduleForm } from "../../components/goals/ScheduleForm";
import { createTodayAlerts } from "../../components/goals/TodayAlerts";
import { createTodayGoalCard } from "../../components/goals/TodayGoalCard";
import {
  ALERTS,
  GOALS,
  goal,
  NO_ALERTS,
  noop,
  pretendSave,
  SPLIT,
} from "../fixtures";
import { sized } from "../parts";
import type { CatalogEntry } from "../types";

const LAUNCHABLE = new Set(["Code.exe"]);

export const GOAL_ENTRIES: CatalogEntry[] = [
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
              onEditReportSettings: noop,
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
              onEditReportSettings: noop,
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
