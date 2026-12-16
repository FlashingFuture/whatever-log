// 구간·보고서·동기화 컴포넌트(components/period, report, sync)의 모습들.

import type { SyncStatus } from "../../api";
import { createCalendarPicker } from "../../components/period/CalendarPicker";
import { createPeriodListPicker } from "../../components/period/PeriodListPicker";
import { createPeriodView } from "../../components/period/PeriodView";
import { createReportCard } from "../../components/report/ReportCard";
import { createSyncStatusChip } from "../../components/sync/SyncStatusChip";
import { periodContaining } from "../../lib/period";
import { NOW, noop, REPORT_GOAL, TODAY } from "../fixtures";
import { row, sized, text } from "../parts";
import type { CatalogEntry } from "../types";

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

export const REPORT_ENTRIES: CatalogEntry[] = [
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
