// 구간·보고서·동기화 컴포넌트(components/period, report, sync)의 모습들.

import type {
  DailyReportSettingsInput,
  MailSubscriptionView,
  PeriodReport,
  SyncStatus,
} from "../../api";
import { createCalendarPicker } from "../../components/period/CalendarPicker";
import { createPeriodListPicker } from "../../components/period/PeriodListPicker";
import { createPeriodView } from "../../components/period/PeriodView";
import { createGoalReport } from "../../components/report/GoalReport";
import { createPeriodReport } from "../../components/report/PeriodReport";
import {
  createReflectionEditor,
  type ReflectionEditorProps,
} from "../../components/report/ReflectionEditor";
import { createReportCard } from "../../components/report/ReportCard";
import {
  createReportMailBody,
  createReportMailFrame,
} from "../../components/report/ReportMailBody";
import { createReportSettingsForm } from "../../components/report/ReportSettingsForm";
import {
  localZone,
  type ReportMailData,
} from "../../components/report/reportMailData";
import { createSyncStatusChip } from "../../components/sync/SyncStatusChip";
import { periodContaining } from "../../lib/period";
import type { ReportRange } from "../../lib/report";
import { NOW, noop, REPORT_GOAL, REPORT_SETTINGS, TODAY } from "../fixtures";
import { row, sized, text } from "../parts";
import type { CatalogEntry } from "../types";

/** 받아 둔 서버의 보고서 메일 구독 한 줄(이 PC의 시간대 — 다른 시간대면 문장에 시간대가 붙는다). */
function mailRow(fields: Partial<MailSubscriptionView>): MailSubscriptionView {
  return {
    frequency: "weekly",
    weekday: 0,
    day_of_month: null,
    send_time: "08:00",
    goal_id: 1,
    goal_name: "공부",
    timezone: localZone(),
    status: "active",
    ended_reason: null,
    updated_at: "2026-12-01T00:00:00Z",
    ...fields,
  };
}

/** 보고서 메일 구역의 내용. 고를 목표는 하나(공부), 단추는 아무것도 하지 않는다. */
function reportMailBody(
  mail: ReportMailData["mail"],
  options: Partial<Omit<ReportMailData, "mail">> & { notice?: string } = {},
): HTMLElement {
  const box = createReportMailFrame();
  box.append(
    ...createReportMailBody(
      {
        mail,
        goals: options.goals ?? [{ id: 1, name: "공부" }],
        legacy: options.legacy ?? new Map(),
        legacyFailed: options.legacyFailed ?? new Set(),
      },
      options.notice ?? "",
      {
        onRetry: noop,
        onOpenForm: noop,
        onToggle: noop,
        onStop: noop,
        onTest: noop,
      },
    ),
  );
  return sized("32rem", box);
}

/** 로그인한 계정의 구독 상태. */
function signedIn(
  subscription: MailSubscriptionView | null,
  dailyAvailable = true,
): ReportMailData["mail"] {
  return {
    ok: true,
    state: {
      subscription,
      daily_available: dailyAvailable,
      email: "user@example.com",
      session: "s",
    },
  };
}

/** 이번 주(어제까지) 구간 — 12월 7일(월)~8일(화). */
const THIS_WEEK: ReportRange = {
  unit: "week",
  start: "2026-12-07",
  end: "2026-12-08",
  current: true,
  previous: false,
};

const PERIOD_REPORT: PeriodReport = {
  start: "2026-12-07",
  end: "2026-12-08",
  days: 2,
  counted_days: 2,
  waiting: false,
  goals: [
    {
      goal_id: 1,
      goal_name: "공부",
      minutes: 222,
      target_minutes: 240,
      rate: 92,
      met_days: 1,
      target_days: 2,
      streak: 1,
      links: [
        { name: "Code.exe", minutes: 180 },
        { name: "docs.python.org", minutes: 42 },
      ],
    },
    {
      goal_id: 2,
      goal_name: "운동",
      minutes: 0,
      target_minutes: 0,
      rate: null,
      met_days: 0,
      target_days: 0,
      streak: 0,
      links: [],
    },
  ],
};

/** 모음 화면의 가짜 저장: 보낸 값을 저장된 설정으로 돌려준다. */
async function savedSettings(input: DailyReportSettingsInput) {
  return { ...input, updated_at: null, is_default: false };
}

function syncChip(status: Partial<SyncStatus>): HTMLElement {
  const full: SyncStatus = {
    enabled: true,
    state: "ok",
    result: null,
    last_attempt_at: "2026-12-08T04:55:00Z",
    last_success_at: "2026-12-08T04:55:00Z",
    problems: 0,
    interval_seconds: 300,
    ...status,
  };
  const chip = createSyncStatusChip({
    fetchStatus: async () => full,
    now: () => NOW,
    setTimer: () => noop,
  });
  chip.setActive(true);
  void chip.refresh();
  return chip.element;
}

export const PERIOD_ENTRIES: CatalogEntry[] = [
  {
    id: "calendar-picker",
    title: "날짜 고르기 (CalendarPicker)",
    states: [
      {
        name: "오늘 고름",
        render: () =>
          createCalendarPicker({ selected: TODAY, now: NOW, onSelect: noop }),
      },
    ],
  },
  {
    id: "period-list-picker",
    title: "주·월 고르기 (PeriodListPicker)",
    states: [
      {
        name: "주",
        render: () =>
          createPeriodListPicker({
            unit: "week",
            selected: periodContaining("week", NOW),
            now: NOW,
            onSelect: noop,
          }),
      },
      {
        name: "월",
        render: () =>
          createPeriodListPicker({
            unit: "month",
            selected: periodContaining("month", NOW),
            now: NOW,
            onSelect: noop,
          }),
      },
    ],
  },
  {
    id: "period-view",
    title: "구간 보기 (PeriodView)",
    states: [
      {
        name: "구간 이동 줄과 내용",
        render: () =>
          createPeriodView({
            loadContent: async () =>
              text("이 자리에 구간의 내용(차트 등)이 들어가요."),
          }).element,
      },
    ],
  },
];

/** 목표 화면 보고서 자리의 그날 응답(2026-12-07, 목표 "공부" 한 칸). */
const REPORT_DAY = {
  day: "2026-12-07",
  status: "ready" as const,
  first_day: "2026-10-09",
  last_day: "2026-12-07",
  report: {
    written_at: "2026-12-07T15:05:00+00:00",
    notified_at: null,
    reflection: null,
    reflection_updated_at: null,
    goals: [REPORT_GOAL],
  },
};

/** 회고 편집기: 저장 줄 대신 가짜를 넣는다. 저장은 답하지 않는다(저장 중에 머문다). failure가 있으면 "화면을 떠난 뒤 실패한 글"로 되살린다. */
function reflectionEditor(
  day: string,
  initial: string | null,
  failure?: { text: string; error: unknown },
) {
  const saves: ReflectionEditorProps["saves"] = {
    save: () => new Promise(noop),
    settled: async () => {},
    takeFailure: () => failure,
  };
  // 날짜가 입력 칸의 id가 된다 — 모음 화면에 여럿 놓이니 모습마다 다른 날을 준다.
  return createReflectionEditor({ day, initial, saves }).element;
}

export const REPORT_ENTRIES: CatalogEntry[] = [
  {
    id: "report-mail-body",
    title: "보고서 설정의 보고서 메일 (ReportMailBody)",
    states: [
      {
        name: "받는 중 · 시험 메일 결과",
        render: () =>
          reportMailBody(signedIn(mailRow({})), {
            notice: "user@example.com로 시험 메일을 보냈어요.",
          }),
      },
      {
        name: "꺼 둠",
        render: () => reportMailBody(signedIn(mailRow({ status: "paused" }))),
      },
      {
        name: "다른 PC의 목표 — 이 PC에 고를 목표가 없음",
        render: () =>
          reportMailBody(
            signedIn(
              mailRow({
                goal_id: 9,
                goal_name: null,
                frequency: "daily",
                weekday: null,
              }),
            ),
            { goals: [] },
          ),
      },
      {
        name: "신청 없음 · 옛 일정 · 매일 자리 참",
        render: () =>
          reportMailBody(signedIn(null, false), {
            legacy: new Map([
              [
                1,
                {
                  goal_id: 1,
                  enabled: true,
                  frequency: "weekly",
                  weekday: 0,
                  day_of_month: null,
                  send_time: "08:00",
                  created_at: "2026-11-01T00:00:00Z",
                  updated_at: "2026-11-01T00:00:00Z",
                },
              ],
            ]),
            legacyFailed: new Set([2]),
          }),
      },
      {
        name: "끝난 구독(목표를 지움)",
        render: () =>
          reportMailBody(
            signedIn(
              mailRow({ status: "ended", ended_reason: "goal_deleted" }),
            ),
          ),
      },
      {
        name: "로그인하지 않음",
        render: () =>
          reportMailBody({ ok: false, signedOut: true, message: "" }),
      },
      {
        name: "서버에 닿지 못함",
        render: () =>
          reportMailBody({
            ok: false,
            signedOut: false,
            message: "서버에 닿지 못했어요. 잠시 뒤 다시 시도해 주세요.",
          }),
      },
    ],
  },
  {
    id: "reflection-editor",
    title: "보고서의 회고 (ReflectionEditor)",
    states: [
      {
        name: "적어 둔 회고",
        render: () =>
          sized(
            "32rem",
            reflectionEditor(
              "2026-12-07",
              "오전에 집중이 잘 됐다. 오후에는 회의가 길어 목표를 못 채웠다.",
            ),
          ),
      },
      {
        name: "비어 있음",
        render: () => sized("32rem", reflectionEditor("2026-12-06", null)),
      },
      {
        name: "떠난 뒤 저장에 실패한 글",
        render: () =>
          sized(
            "32rem",
            reflectionEditor("2026-12-05", null, {
              text: "화면을 떠나며 맡긴 글",
              error: new Error("hub 꺼짐"),
            }),
          ),
      },
    ],
  },
  {
    id: "report-card",
    title: "보고서 카드 (ReportCard)",
    states: [
      {
        name: "기본",
        render: () => sized("28rem", createReportCard({ goal: REPORT_GOAL })),
      },
      {
        name: "목표 없는 날·연결 없음",
        render: () =>
          sized(
            "28rem",
            createReportCard({
              goal: {
                ...REPORT_GOAL,
                rate: null,
                target_minutes: 0,
                streak: 0,
                links: [],
              },
            }),
          ),
      },
    ],
  },
  {
    id: "goal-report",
    title: "보고서 자리 — 목표 화면·홈 (GoalReport)",
    states: [
      {
        name: "어제 · 목표 하나",
        wide: true,
        render: () =>
          createGoalReport({
            day: "2026-12-07",
            goalId: 1,
            now: NOW,
            state: { kind: "loaded", result: REPORT_DAY },
          }),
      },
      {
        name: "홈: 목표 전체 · 회고 안 씀",
        wide: true,
        render: () =>
          createGoalReport({
            day: "2026-12-07",
            goalId: null,
            now: NOW,
            state: { kind: "loaded", result: REPORT_DAY },
            reflectionReminder: true,
          }),
      },
      {
        name: "보고서에 없는 목표",
        wide: true,
        render: () =>
          createGoalReport({
            day: "2026-12-07",
            goalId: 2,
            now: NOW,
            state: { kind: "loaded", result: REPORT_DAY },
          }),
      },
      {
        name: "아직 볼 수 없음",
        wide: true,
        render: () =>
          createGoalReport({
            day: "2026-12-07",
            goalId: null,
            now: NOW,
            state: {
              kind: "loaded",
              result: { ...REPORT_DAY, status: "not_ready", report: null },
            },
          }),
      },
      {
        name: "받지 못함",
        wide: true,
        render: () =>
          createGoalReport({
            day: "2026-12-05",
            goalId: null,
            now: NOW,
            state: { kind: "failed" },
          }),
      },
    ],
  },
  {
    id: "period-report",
    title: "구간 보고서 자리 — 목표 화면 주·월 (PeriodReport)",
    states: [
      {
        name: "이번 주(어제까지) · 목표 전체",
        wide: true,
        render: () =>
          createPeriodReport({
            range: THIS_WEEK,
            goalId: null,
            now: NOW,
            state: { kind: "loaded", report: PERIOD_REPORT },
          }),
      },
      {
        name: "지난달 대신 · 빠진 날 있음",
        wide: true,
        render: () =>
          createPeriodReport({
            range: {
              unit: "month",
              start: "2026-11-01",
              end: "2026-11-30",
              current: false,
              previous: true,
            },
            goalId: 1,
            now: NOW,
            state: {
              kind: "loaded",
              report: {
                ...PERIOD_REPORT,
                start: "2026-11-01",
                end: "2026-11-30",
                days: 30,
                counted_days: 21,
              },
            },
          }),
      },
      {
        name: "어제를 기다리는 중",
        wide: true,
        render: () =>
          createPeriodReport({
            range: THIS_WEEK,
            goalId: null,
            now: NOW,
            state: {
              kind: "loaded",
              report: {
                ...PERIOD_REPORT,
                days: 1,
                counted_days: 0,
                waiting: true,
                goals: [],
              },
            },
          }),
      },
      {
        name: "받지 못함",
        wide: true,
        render: () =>
          createPeriodReport({
            range: THIS_WEEK,
            goalId: null,
            now: NOW,
            state: { kind: "failed" },
          }),
      },
    ],
  },
  {
    id: "report-settings-form",
    title: "하루 보고서 알림 폼 (ReportSettingsForm)",
    states: [
      {
        name: "켜짐",
        render: () =>
          sized(
            "28rem",
            createReportSettingsForm({
              current: REPORT_SETTINGS,
              api: { saveDailyReportSettings: savedSettings },
            }),
          ),
      },
      {
        name: "꺼짐(시각 칸이 잠긴다)",
        render: () =>
          sized(
            "28rem",
            createReportSettingsForm({
              current: { ...REPORT_SETTINGS, enabled: false },
              api: { saveDailyReportSettings: savedSettings },
            }),
          ),
      },
    ],
  },
];

export const SYNC_ENTRIES: CatalogEntry[] = [
  {
    id: "sync-status-chip",
    title: "동기화 칩 (SyncStatusChip)",
    states: [
      {
        name: "확인 필요·늦음·오류",
        render: () =>
          row(
            syncChip({ state: "pending", problems: 2 }),
            syncChip({
              state: "stale",
              last_success_at: "2026-12-07T04:55:00Z",
            }),
            syncChip({ state: "error", result: "network" }),
          ),
      },
    ],
  },
];
