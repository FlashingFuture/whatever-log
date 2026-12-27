// 앱 전체에 하나씩 있는 것(새 버전 알림)과 상단 막대·카드에서 여는 창(동기화·계정 삭제·하루 보고서 알림)의 모습들.
// 모두 hub를 부르는 대신 받는 함수를 넣어 그린다(api 주입 — docs/ui.md).

import type { SyncPlan, UpdateState } from "../../api";
import { createDeleteAccountDialog } from "../../components/account/DeleteAccountDialog";
import { createButton } from "../../components/common/Button";
import { createGoalManager } from "../../components/goals/GoalManager";
import { createProcessGoalLinker } from "../../components/goals/ProcessGoalLinker";
import { createSyncDialog } from "../../components/sync/SyncDialog";
import {
  createUpdateNotice,
  type UpdateNoticeApi,
} from "../../components/update/UpdateNotice";
import { createGoalsStore } from "../../state/goalsStore";
import { GOALS, noop } from "../fixtures";
import { row } from "../parts";
import type { CatalogEntry } from "../types";

const UPDATE: UpdateState = {
  supported: true,
  enabled: true,
  current: "1.0.0",
  latest: {
    version: "1.0.1",
    url: "https://github.com/FlashingFuture/whatever-log/releases/tag/v1.0.1",
    published_at: "2026-12-07T00:00:00Z",
    download_url: "https://github.com/FlashingFuture/whatever-log/releases",
  },
  available: true,
  checked_at: "2026-12-08T04:00:00Z",
  error: null,
  dismissed: null,
  releases_url: "https://github.com/FlashingFuture/whatever-log/releases",
};

/** 정해 둔 상태로 답하는 새 버전 알림(설정을 바꾸는 단추는 같은 상태를 다시 돌려준다). */
function updateNotice(state: UpdateState): HTMLElement {
  const answer = async () => state;
  const api: UpdateNoticeApi = {
    fetchUpdate: answer,
    checkUpdateNow: answer,
    dismissUpdate: answer,
    setUpdateEnabled: answer,
    openExternalLink: async () => {},
  };
  const notice = createUpdateNotice({ api });
  const element = document.createElement("div");
  element.append(notice.banner, notice.footer);
  return element;
}

const SYNC_PLAN: SyncPlan = {
  email: "user@example.com",
  session: "catalog",
  enabled: false,
  items: [
    {
      key: "local:1",
      kind: "upload",
      name: "공부",
      daily_target_minutes: 120,
      weekdays: [0, 1, 2, 3, 4],
      local_daily_target_minutes: null,
      local_weekdays: null,
      start_date: null,
      end_date: null,
      local_start_date: null,
      local_end_date: null,
      declined: false,
    },
    {
      key: "merge:운동",
      kind: "merge",
      name: "운동",
      daily_target_minutes: 30,
      weekdays: [0, 2, 4],
      local_daily_target_minutes: 40,
      local_weekdays: [0, 2, 4],
      start_date: null,
      end_date: null,
      local_start_date: null,
      local_end_date: null,
      declined: false,
    },
    {
      key: "server:3",
      kind: "download",
      name: "독서",
      daily_target_minutes: 20,
      weekdays: [5, 6],
      local_daily_target_minutes: null,
      local_weekdays: null,
      start_date: null,
      end_date: null,
      local_start_date: null,
      local_end_date: null,
      declined: true,
    },
  ],
};

/** 누르면 창을 여는 단추. 화면 시험이 data-catalog로 찾아 눌러 찍는다. */
function opener(id: string, label: string, open: () => void): HTMLElement {
  const button = createButton({ label, onClick: open });
  button.dataset.catalog = id;
  return button;
}

/** 모음 화면의 목표 목록: 가짜 목표를 주고, 고치거나 지워도 답하지 않는다(저장 중에 머문다 — 모음은 모양만 본다). */
function catalogGoals() {
  return createGoalsStore({
    fetchGoals: async () => GOALS,
    createGoal: () => new Promise(noop),
    reviseGoal: () => new Promise(noop),
    deleteGoal: () => new Promise(noop),
  });
}

export const APP_ENTRIES: CatalogEntry[] = [
  {
    id: "update-notice",
    title: "새 버전 알림 (UpdateNotice)",
    states: [
      { name: "새 버전 있음", render: () => updateNotice(UPDATE) },
      {
        name: "최신",
        render: () =>
          updateNotice({ ...UPDATE, latest: null, available: false }),
      },
      {
        name: "알림 꺼짐",
        render: () =>
          updateNotice({
            ...UPDATE,
            enabled: false,
            latest: null,
            available: false,
          }),
      },
    ],
  },
  {
    id: "dialogs",
    title:
      "창 (SyncDialog, DeleteAccountDialog, GoalManager, ProcessGoalLinker)",
    interactive: true,
    states: [
      {
        name: "눌러서 연다",
        render: () => {
          const sync = createSyncDialog({
            onGoalsChanged: noop,
            onSignedOut: noop,
            api: {
              fetchSyncPlan: async () => SYNC_PLAN,
              applySync: async () => ({
                uploaded: 1,
                merged: 1,
                downloaded: 0,
                kept_local: 0,
                errors: [],
              }),
              openExternalLink: async () => {},
            },
          });
          const deleteAccount = createDeleteAccountDialog({
            onDeleted: noop,
            onSignedOut: noop,
            // 지우기를 눌러도 답하지 않는다(모음 화면에서는 "지우는 중…"에 머문다).
            api: { deleteAccount: () => new Promise(noop) },
          });
          const goals = catalogGoals();
          const goalManager = createGoalManager({
            goals,
            onOpenGoal: noop,
            onCreated: noop,
          });
          const processGoalLinker = createProcessGoalLinker({
            process: "Code.exe",
            goals,
          });
          return row(
            opener(
              "open-sync",
              "목표 동기화",
              () => void sync.open({ afterLogin: false }),
            ),
            opener("open-delete-account", "계정 삭제", () =>
              deleteAccount.open("user@example.com", "catalog"),
            ),
            opener("open-goal-manager", "목표 프로세스 관리", () =>
              goalManager.open(),
            ),
            opener("open-process-goal-linker", "프로세스 연결", () =>
              processGoalLinker.open(),
            ),
          );
        },
      },
    ],
  },
];
