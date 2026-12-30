// 앱 전체에 하나씩 있는 것(새 버전 알림)과 상단 막대·카드에서 여는 창(동기화·계정 삭제·하루 보고서 알림)의 모습들.
// 모두 hub를 부르는 대신 받는 함수를 넣어 그린다(api 주입 — docs/ui.md).

import type { DeviceRow, SyncPlan, UpdateState } from "../../api";
import { createDeleteAccountDialog } from "../../components/account/DeleteAccountDialog";
import { createDevicesDialog } from "../../components/account/DevicesDialog";
import { createButton } from "../../components/common/Button";
import { createGoalManager } from "../../components/goals/GoalManager";
import { createProcessGoalLinker } from "../../components/goals/ProcessGoalLinker";
import { createSyncDialog } from "../../components/sync/SyncDialog";
import {
  createUpdateNotice,
  type UpdateNoticeApi,
} from "../../components/update/UpdateNotice";
import { catalogGoals, noop } from "../fixtures";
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
    setup: false,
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

/**
 * 열린 창 안에서 글자가 label인 단추를 누른다 — 첫 장면 다음 장면(결과·"지우는 중…")을 모음에 보이려고 사용자가 할 일을 대신한다.
 * 모음 화면만 쓴다(화면 시험은 실제 사용자처럼 누른다).
 */
function press(label: string): void {
  const button = [
    ...document.querySelectorAll<HTMLButtonElement>("dialog[open] button"),
  ].find((candidate) => candidate.textContent?.trim() === label);
  button?.click();
}

/** 계정 삭제 창에서 확인 칸을 채운다(이해했다는 체크와 이메일) — 그다음 삭제 단추를 누를 수 있다. */
function confirmDeleteAccount(email: string): void {
  const dialog = document.querySelector("dialog[open]");
  const box = dialog?.querySelector<HTMLInputElement>("input[type=checkbox]");
  const input = dialog?.querySelector<HTMLInputElement>("input[type=text]");
  if (box && input) {
    box.checked = true;
    box.dispatchEvent(new Event("change"));
    input.value = email;
    input.dispatchEvent(new Event("input"));
  }
}

/** 누르면 창을 여는 단추. 화면 시험이 data-catalog로 찾아 눌러 찍는다. */
function opener(id: string, label: string, open: () => void): HTMLElement {
  const button = createButton({ label, onClick: open });
  button.dataset.catalog = id;
  return button;
}

/** 기기 관리 창의 가짜 목록: 이 기기(이름 없음), 이름을 붙인 기기, 지운 뒤 다시 나타난 기기, 이 화면이 모르는 종류(기본 표시). 시각은 모음 화면의 NOW 기준. */
const CATALOG_DEVICES: DeviceRow[] = [
  {
    device_id: "3f2a9c10-0000-4000-8000-000000000001",
    kind: "windows",
    name: null,
    first_seen_at: "2026-11-01T00:00:00.000Z",
    last_seen_at: "2026-12-08T04:58:00.000Z",
    reappeared_at: null,
    last_sent_at: "2026-12-08T04:58:00.000Z",
    rows: 42,
    is_this_device: true,
  },
  {
    device_id: "8b51e07d-0000-4000-8000-000000000002",
    kind: "windows",
    name: "회사 노트북",
    first_seen_at: "2026-11-03T00:00:00.000Z",
    last_seen_at: "2026-12-08T02:00:00.000Z",
    reappeared_at: null,
    last_sent_at: "2026-12-08T02:00:00.000Z",
    rows: 18,
    is_this_device: false,
  },
  {
    device_id: "c4d9e2aa-0000-4000-8000-000000000003",
    kind: "windows",
    name: null,
    first_seen_at: "2026-11-10T00:00:00.000Z",
    last_seen_at: "2026-12-07T05:00:00.000Z",
    reappeared_at: "2026-12-07T05:00:00.000Z",
    last_sent_at: "2026-12-07T05:00:00.000Z",
    rows: 0,
    is_this_device: false,
  },
  {
    device_id: "e7f01b33-0000-4000-8000-000000000004",
    kind: "android",
    name: null,
    first_seen_at: "2026-12-01T00:00:00.000Z",
    last_seen_at: "2026-12-01T00:00:00.000Z",
    reappeared_at: null,
    last_sent_at: "2026-12-01T00:00:00.000Z",
    rows: 3,
    is_this_device: false,
  },
];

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
      "창 (SyncDialog, DeleteAccountDialog, GoalManager, ProcessGoalLinker, DevicesDialog)",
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
          const syncFailed = createSyncDialog({
            onGoalsChanged: noop,
            onSignedOut: noop,
            api: {
              fetchSyncPlan: () => Promise.reject(new Error("hub 꺼짐")),
              applySync: () => new Promise(noop),
              openExternalLink: async () => {},
            },
          });
          const syncDone = createSyncDialog({
            onGoalsChanged: noop,
            onSignedOut: noop,
            api: {
              fetchSyncPlan: async () => SYNC_PLAN,
              // 하나는 올리지 못했다(서버에 같은 이름) — 결과 장면의 실패 목록까지 보인다.
              applySync: async () => ({
                uploaded: 0,
                merged: 1,
                downloaded: 0,
                kept_local: 0,
                errors: [
                  {
                    key: "local:1",
                    message: "서버에 같은 이름의 목표가 이미 있어요.",
                  },
                ],
              }),
              openExternalLink: async () => {},
            },
          });
          const deleteAccountDone = createDeleteAccountDialog({
            onDeleted: noop,
            onSignedOut: noop,
            api: {
              deleteAccount: async () => ({
                deleted_on_server: true,
                signed_out: true,
                connections_cleared: false,
                state_known: true,
                sync_enabled: false,
                deletion_uncertain: false,
              }),
            },
          });
          const devicesFailed = createDevicesDialog({
            onSignedOut: noop,
            api: {
              fetchDevices: () => Promise.reject(new Error("서버에 닿지 못함")),
              renameDevice: () => new Promise(noop),
              deleteDevice: () => new Promise(noop),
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
          const devices = createDevicesDialog({
            onSignedOut: noop,
            api: {
              fetchDevices: async () => ({
                email: "user@example.com",
                session: "catalog",
                devices: CATALOG_DEVICES,
              }),
              renameDevice: async (deviceId, name) => ({
                ...(CATALOG_DEVICES.find(
                  (device) => device.device_id === deviceId,
                ) ?? CATALOG_DEVICES[0]),
                name,
              }),
              deleteDevice: async () => {},
            },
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
            opener("open-devices", "기기 관리", () => void devices.open()),
            // 첫 장면 다음 장면들 — 열고 사용자가 할 일을 대신해 그 장면까지 간다.
            opener(
              "open-sync-failed",
              "목표 동기화 — 불러오지 못함",
              () => void syncFailed.open({ afterLogin: false }),
            ),
            opener("open-sync-result", "목표 동기화 — 결과", async () => {
              await syncDone.open({ afterLogin: false });
              press("동기화 시작");
            }),
            opener(
              "open-delete-account-deleting",
              "계정 삭제 — 지우는 중",
              () => {
                deleteAccount.open("user@example.com", "catalog");
                confirmDeleteAccount("user@example.com");
                press("계정과 서버 데이터 삭제");
              },
            ),
            opener("open-delete-account-done", "계정 삭제 — 결과", () => {
              deleteAccountDone.open("user@example.com", "catalog");
              confirmDeleteAccount("user@example.com");
              press("계정과 서버 데이터 삭제");
            }),
            opener(
              "open-devices-rename",
              "기기 관리 — 이름 바꾸기",
              async () => {
                await devices.open();
                press("이름 바꾸기");
              },
            ),
            opener(
              "open-devices-failed",
              "기기 관리 — 불러오지 못함",
              () => void devicesFailed.open(),
            ),
          );
        },
      },
    ],
  },
];
