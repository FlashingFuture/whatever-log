// 동기화 컴포넌트(components/sync)의 모습들.

import type { SyncStatus } from "../../api";
import { createSyncStatusChip } from "../../components/sync/SyncStatusChip";
import { NOW, noop } from "../fixtures";
import { row } from "../parts";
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
