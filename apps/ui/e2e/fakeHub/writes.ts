// 가짜 hub의 쓰기(PUT·POST·PATCH·DELETE): 상태를 바꾸고 hub처럼 답한다.

import type { DeviceRow } from "../../src/api/types.ts";
import { account, goalList, reportSettings } from "./answers.ts";
import {
  HubFailure,
  type HubState,
  type MailRow,
  type RuleRow,
  requireSignIn,
  rule,
} from "./state.ts";

/** 보고서 메일의 쓰기(신청·옮기기, 켜고 끄기, 그만 받기, 시험 메일). 아니면 null. */
function writeMail(
  state: HubState,
  method: string,
  path: string,
  body: unknown,
): { result: unknown } | null {
  if (path === "/api/mail/subscription" && method === "PUT") {
    requireSignIn(state);
    const input = body as Omit<MailRow, "goal_name" | "status"> & {
      goal_id: number;
      replace: boolean;
    };
    const current = state.mail.subscription;
    if (
      current !== null &&
      current.status !== "ended" &&
      current.goal_id !== input.goal_id &&
      !input.replace
    ) {
      throw new HubFailure(
        409,
        "subscription_exists",
        "다른 목표의 보고서를 받고 있어요.",
      );
    }
    const subscription: MailRow = {
      goal_id: input.goal_id,
      goal_name:
        state.goals.find((goal) => goal.id === input.goal_id)?.name ?? null,
      frequency: input.frequency,
      weekday: input.weekday,
      day_of_month: input.day_of_month,
      send_time: input.send_time,
      timezone: input.timezone,
      // 서버처럼 신청·수정은 늘 켠다(꺼 둔 구독을 고쳐도 다시 켜진다 — apps/server의 mail/subscriptions.ts).
      status: "active",
      ended_reason: null,
      updated_at: "2026-12-08T03:00:00Z",
    };
    state.mail.subscription = subscription;
    delete state.legacySchedules?.[input.goal_id];
    return {
      result: { subscription, created: current === null, welcome: "sent" },
    };
  }
  if (path === "/api/mail/subscription/status" && method === "POST") {
    requireSignIn(state);
    const current = state.mail.subscription;
    if (current === null) {
      throw new HubFailure(404, "not_found", "신청한 보고서가 없어요.");
    }
    current.status = (body as { status: "active" | "paused" }).status;
    return { result: { subscription: current } };
  }
  if (path === "/api/mail/subscription" && method === "DELETE") {
    requireSignIn(state);
    state.mail.subscription = null;
    return { result: undefined };
  }
  if (path === "/api/mail/test" && method === "POST") {
    requireSignIn(state);
    return { result: { to: "u***@example.com", mode: "live" } };
  }
  return null;
}

/** 기기 이름 바꾸기(`PUT …/name`)·지우기(`DELETE`). 진짜 hub처럼 이 PC의 기기는 지우지 않고, 그새 없어진 기기는 사유와 함께 거절한다. */
function writeDevice(
  state: HubState,
  method: string,
  id: string,
  name: string | undefined,
  body: unknown,
): DeviceRow | undefined {
  requireSignIn(state);
  const devices = state.devices ?? [];
  const row = devices.find((item) => item.device_id === id);
  if (method === "PUT" && name) {
    if (!row) {
      throw new HubFailure(
        503,
        "unavailable",
        "그 기기가 그새 지워졌어요. 기기 관리를 다시 열어 확인해 주세요.",
      );
    }
    row.name = (body as { name: string | null }).name;
    return { ...row };
  }
  if (method === "DELETE" && !name) {
    if (row?.is_this_device) {
      throw new HubFailure(
        503,
        "unavailable",
        "이 기기의 기록은 지울 수 없어요.",
      );
    }
    state.devices = devices.filter((item) => item.device_id !== id);
    return undefined;
  }
  throw new HubFailure(404, "not_found", "not found");
}

/** 본문으로 답하는 쓰기(목표 수정·알림 규칙·보고서 알림 설정·회고)는 상태를 바꾸고 hub처럼 저장한 값을 돌려준다. 나머지(목표 삭제 등)는 본문 없이(204). */
export function write(
  state: HubState,
  method: string,
  path: string,
  body: unknown,
): unknown | undefined {
  const mail = writeMail(state, method, path, body);
  if (mail !== null) return mail.result;
  const goal = /^\/api\/goals\/(\d+)$/.exec(path);
  if (method === "PUT" && goal) {
    const row = state.goals.find((item) => item.id === Number(goal[1]));
    const input = body as {
      name: string;
      daily_target_minutes: number;
      processes: string[];
      sites: { browser: string; domain: string }[];
      base_revision: number;
    };
    if (row && input.base_revision !== (row.revision ?? 1)) {
      throw new HubFailure(
        409,
        "conflict",
        "다른 곳에서 이 목표를 먼저 고쳤어요. 다시 불러와 주세요.",
      );
    }
    if (row) {
      row.revision = (row.revision ?? 1) + 1;
      row.name = input.name;
      row.target_minutes = input.daily_target_minutes;
      row.processes = input.processes;
      row.sites = input.sites;
    }
    return (goalList(state).goals as { id: number }[]).find(
      (item) => item.id === Number(goal[1]),
    );
  }
  const device = /^\/api\/devices\/([^/]+)(\/name)?$/.exec(path);
  if (device) return writeDevice(state, method, device[1], device[2], body);
  if (path === "/api/account/login") {
    // 시작하면 브라우저에서 마치기를 기다리고(pending), 취소하면 처음으로.
    state.account.login = method === "POST" ? "pending" : "idle";
    return account(state);
  }
  if (method === "POST" && path === "/api/account/logout") {
    state.account = { ...state.account, signedIn: false, login: "idle" };
    return { ...account(state), revoked_on_server: true };
  }
  if (method === "POST" && path === "/api/account/delete") {
    state.account = { ...state.account, signedIn: false, login: "idle" };
    return { ...account(state), deleted_on_server: true };
  }
  if (method === "POST" && path === "/api/sync/apply") {
    state.account.syncEnabled = true;
    const accepted = (body as { accepted: string[] }).accepted;
    return {
      uploaded: accepted.length,
      merged: 0,
      downloaded: 0,
      kept_local: 0,
      errors: [],
    };
  }
  if (method === "DELETE" && goal) {
    state.goals = state.goals.filter((item) => item.id !== Number(goal[1]));
    return undefined;
  }
  const newRule = /^\/api\/goals\/(\d+)\/alerts$/.exec(path);
  if (method === "POST" && newRule) {
    const input = body as Omit<RuleRow, "id" | "goal_id">;
    const row: RuleRow = {
      ...input,
      id: Math.max(0, ...state.rules.map((item) => item.id)) + 1,
      goal_id: Number(newRule[1]),
    };
    state.rules.push(row);
    return rule(row);
  }
  const ruleEdit = /^\/api\/goals\/(\d+)\/alerts\/(\d+)$/.exec(path);
  if (method === "PUT" && ruleEdit) {
    const row = state.rules.find((item) => item.id === Number(ruleEdit[2]));
    if (!row) throw new HubFailure(404, "not_found", "알림이 없어요.");
    const { base_revision, ...input } = body as Omit<
      RuleRow,
      "id" | "goal_id" | "revision"
    > & { base_revision: number };
    if (base_revision !== (row.revision ?? 1)) {
      throw new HubFailure(
        409,
        "conflict",
        "다른 창에서 이 알림을 먼저 고쳤어요. 창을 닫고 다시 열어 바뀐 내용을 확인해 주세요.",
      );
    }
    Object.assign(row, input, { revision: (row.revision ?? 1) + 1 });
    return rule(row);
  }
  if (method === "PUT" && path === "/api/daily-report/settings") {
    state.reportSettings = body as HubState["reportSettings"];
    return { ...reportSettings(state), is_default: false };
  }
  const reflection = /^\/api\/daily-reports\/([^/]+)\/reflection$/.exec(path);
  if (method === "PUT" && reflection) {
    const row = state.reports[decodeURIComponent(reflection[1])];
    const text = (body as { reflection: string | null }).reflection;
    if (row) row.reflection = text;
    return {
      reflection: text,
      reflection_updated_at: "2026-12-08T03:00:00+00:00",
    };
  }
  return undefined;
}
