// 화면 시험용 가짜 hub: 화면이 http://127.0.0.1:8787로 보내는 요청을 Playwright가 가로채 정해 둔 응답을 준다(docs/ui.md "지켜야 할 화면 동작").
// 시험이 보는 것은 화면의 동작(갱신·포커스·모달·빈 상태)이라, hub 자체는 파이썬 시험이 따로 다룬다. 가짜라서 "hub 꺼짐"·"늦은 응답"을 마음대로 만든다.

import type { Page, Route } from "@playwright/test";

const HUB = "http://127.0.0.1:8787";

export interface ProcessRow {
  process: string;
  active_seconds: number;
  idle_seconds?: number;
  background_seconds?: number;
}

export interface GoalRow {
  id: number;
  name: string;
  processes: string[];
  active_seconds?: number;
  target_minutes?: number;
}

export interface AlertRow {
  id: number;
  goal_id: number;
  goal_name: string;
  target_process: string | null;
  deadline: string;
  min_minutes: number;
  active_minutes: number;
  state: "met" | "pending" | "missed";
  notified: boolean;
}

/** 가짜 hub의 상태. 시험이 필요한 만큼만 바꾼다. */
export interface HubState {
  processes: ProcessRow[];
  goals: GoalRow[];
  alerts: AlertRow[];
  launchable: string[];
  /** true면 모든 요청이 연결 실패로 끝난다(hub가 꺼진 상태). */
  down: boolean;
}

export function defaultState(): HubState {
  return {
    processes: [
      { process: "Code.exe", active_seconds: 3600 },
      { process: "chrome.exe", active_seconds: 1800 },
      { process: "Helper.exe", active_seconds: 60 },
    ],
    goals: [
      {
        id: 1,
        name: "공부",
        processes: ["Code.exe"],
        active_seconds: 3600,
        target_minutes: 120,
      },
    ],
    alerts: [],
    launchable: ["Code.exe", "chrome.exe"],
    down: false,
  };
}

function usage(state: HubState, url: URL) {
  const rows = state.processes.map((row) => {
    const idle = row.idle_seconds ?? 0;
    const background = row.background_seconds ?? 0;
    return {
      process: row.process,
      active_seconds: row.active_seconds,
      idle_seconds: idle,
      background_seconds: background,
      total_seconds: row.active_seconds + idle + background,
    };
  });
  const top = rows[0] ?? null;
  return {
    start: url.searchParams.get("start"),
    end: url.searchParams.get("end"),
    by_process: rows,
    summary: {
      active_seconds: rows.reduce((sum, row) => sum + row.active_seconds, 0),
      idle_seconds: rows.reduce((sum, row) => sum + row.idle_seconds, 0),
      top: top && { process: top.process, active_seconds: top.active_seconds },
    },
  };
}

function goalProgress(state: HubState, url: URL) {
  const goals = state.goals.map((goal) => ({
    id: goal.id,
    name: goal.name,
    active_seconds: goal.active_seconds ?? 0,
    target_minutes: goal.target_minutes ?? 60,
    processes: goal.processes.map((process) => ({
      process,
      active_seconds: goal.active_seconds ?? 0,
    })),
    sites: [],
    start_date: null,
    end_date: null,
  }));
  return {
    start: url.searchParams.get("start"),
    end: url.searchParams.get("end"),
    goals,
    summary: {
      active_seconds: goals.reduce((sum, goal) => sum + goal.active_seconds, 0),
      target_minutes: goals.reduce((sum, goal) => sum + goal.target_minutes, 0),
      top: null,
    },
  };
}

function goalList(state: HubState) {
  return {
    goals: state.goals.map((goal) => ({
      id: goal.id,
      name: goal.name,
      daily_target_minutes: goal.target_minutes ?? 60,
      weekdays: [0, 1, 2, 3, 4, 5, 6],
      processes: goal.processes,
      sites: [],
      start_date: null,
      end_date: null,
      created_at: "2026-12-01T00:00:00+00:00",
      updated_at: "2026-12-01T00:00:00+00:00",
    })),
  };
}

const ACCOUNT = {
  available: true,
  signed_in: false,
  email: null,
  login: { state: "idle", message: null },
  providers: [{ id: "google", label: "Google" }],
  sync_enabled: false,
  session: null,
  deletion_uncertain: false,
};

const UPDATE = {
  supported: false,
  enabled: false,
  current: "1.0.0-beta.4 (개발)",
  latest: null,
  available: false,
  checked_at: null,
  error: null,
  dismissed: null,
  releases_url: "https://example.invalid/releases",
};

/** GET 경로 → 응답 본문. 없는 경로는 404. */
function answer(state: HubState, url: URL): unknown | undefined {
  const path = url.pathname;
  if (path === "/api/usage") return usage(state, url);
  if (path === "/api/goals/progress") return goalProgress(state, url);
  if (path === "/api/goals/all-devices") return { state: "local", goals: [] };
  if (path === "/api/goals") return goalList(state);
  if (path === "/api/alerts/today") {
    return {
      alerts: state.alerts,
      goals_with_rules: [
        ...new Set(state.alerts.map((alert) => alert.goal_id)),
      ],
      notifier_running: true,
    };
  }
  if (path === "/api/processes/launchable")
    return { processes: state.launchable, hidden: [] };
  if (path === "/api/processes")
    return { processes: state.processes.map((row) => row.process) };
  if (path === "/api/tracked-sites") return { sites: [] };
  if (path === "/api/browsers") return { browsers: ["chrome.exe"] };
  if (path === "/api/account") return ACCOUNT;
  if (path === "/api/sync/status")
    return {
      enabled: false,
      state: "off",
      result: null,
      last_attempt_at: null,
      last_success_at: null,
      problems: 0,
      interval_seconds: null,
    };
  if (path === "/api/update") return UPDATE;
  return undefined;
}

/** 화면의 origin에 맞춘 CORS 헤더(진짜 hub처럼 허용된 origin만 그대로 돌려준다). */
function cors(route: Route): Record<string, string> {
  const origin = route.request().headers().origin ?? "";
  return origin
    ? { "access-control-allow-origin": origin, vary: "Origin" }
    : {};
}

/** 가짜 hub를 페이지에 붙인다. 돌려준 상태를 시험 중에 바꾸면 다음 요청부터 그 값으로 답한다. 받은 요청(메서드 + 경로)도 기록한다. */
export async function installFakeHub(
  page: Page,
  state: HubState = defaultState(),
): Promise<{ state: HubState; requests: string[] }> {
  const requests: string[] = [];
  await page.route(`${HUB}/**`, async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    requests.push(`${request.method()} ${url.pathname}`);
    if (state.down) {
      await route.abort("connectionrefused");
      return;
    }
    if (request.method() === "OPTIONS") {
      await route.fulfill({
        status: 204,
        headers: {
          ...cors(route),
          "access-control-allow-methods": "GET, POST, PUT, DELETE",
          "access-control-allow-headers": "Content-Type",
        },
      });
      return;
    }
    if (request.method() !== "GET") {
      await route.fulfill({ status: 204, headers: cors(route) });
      return;
    }
    const body = answer(state, url);
    if (body === undefined) {
      await route.fulfill({
        status: 404,
        headers: { ...cors(route), "content-type": "application/json" },
        body: JSON.stringify({
          error: { code: "not_found", message: "not found" },
        }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      headers: { ...cors(route), "content-type": "application/json" },
      body: JSON.stringify(body),
    });
  });
  return { state, requests };
}
