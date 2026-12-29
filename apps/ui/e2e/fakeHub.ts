// 화면 시험용 가짜 hub: 화면이 http://127.0.0.1:8787로 보내는 요청을 Playwright가 가로채 정해 둔 응답을 준다(docs/ui.md "지켜야 할 화면 동작").
// 시험이 보는 것은 화면의 동작(갱신·포커스·모달·빈 상태)이라, hub 자체는 파이썬 시험이 따로 다룬다. 가짜라서 "hub 꺼짐"·"늦은 응답"을 마음대로 만든다.

import { expect, type Locator, type Page, type Route } from "@playwright/test";

import type { DeviceRow } from "../src/api/types.ts";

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
  /** 연결한 사이트(브라우저 + 도메인). 없으면 빈 목록. */
  sites?: { browser: string; domain: string }[];
  /** 목표 기간(`YYYY-MM-DD`). 없으면 기간 없음. */
  start_date?: string;
  end_date?: string;
  active_seconds?: number;
  target_minutes?: number;
  /** 이 PC 안의 판 번호(없으면 1). 고칠 때 읽은 판(`base_revision`)이 다르면 진짜 hub처럼 409로 거절하고, 고치면 1 올린다. */
  revision?: number;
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

/** 하루 보고서의 목표 한 칸(hub가 주는 모양 그대로). */
export interface ReportGoalRow {
  goal_id: number;
  goal_name: string;
  minutes: number;
  target_minutes: number;
  rate: number | null;
  streak: number;
  links: { name: string; minutes: number }[];
}

/** 날짜 → 그날의 보고서 칸들과 회고. 없는 날은 "none"(그날 들어갈 목표가 없었다)으로 답한다. */
export interface ReportRow {
  goals: ReportGoalRow[];
  reflection: string | null;
}

/** 목표의 알림 규칙 하나(목표 개요의 알림 구역이 보는 것). */
export interface RuleRow {
  id: number;
  goal_id: number;
  target_process: string | null;
  deadline: string;
  min_minutes: number;
  weekdays: number[];
  enabled: boolean;
  /** 이 PC 안의 판 번호(없으면 1). 목표처럼, 고칠 때 읽은 판이 다르면 409로 거절하고 고치면 1 올린다. */
  revision?: number;
}

/** 로그인 상태(`GET /api/account`의 바뀌는 칸). 로그인 시작은 pending으로 두고, 시험이 signedIn을 켜서 "브라우저에서 마쳤다"를 흉내 낸다. */
export interface AccountRow {
  signedIn: boolean;
  email: string | null;
  login: "idle" | "pending" | "failed";
  syncEnabled: boolean;
  /** 로그인 세션 키(없으면 session-1). 다른 창에서 다시 로그인한 것을 흉내 낼 때 바꾼다. */
  session?: string;
}

/** 보고서 메일 구독 한 줄(hub의 MailSubscriptionView). */
export interface MailRow {
  goal_id: number | null;
  goal_name: string | null;
  frequency: "daily" | "weekly" | "monthly";
  weekday: number | null;
  day_of_month: number | null;
  send_time: string;
  timezone: string;
  status: "active" | "paused" | "ended";
  ended_reason: string | null;
  updated_at: string;
}

/** 오류 응답(hub의 `{error: {code, message}}`). answer·write가 던지면 그 상태 코드로 답한다. */
class HubFailure {
  constructor(
    readonly status: number,
    readonly code: string,
    readonly message: string,
  ) {}
}

/** 가짜 hub의 상태. 시험이 필요한 만큼만 바꾼다. */
export interface HubState {
  account: AccountRow;
  processes: ProcessRow[];
  goals: GoalRow[];
  /** 오늘의 알림(홈 카드). */
  alerts: AlertRow[];
  /** 목표별 알림 규칙. */
  rules: RuleRow[];
  /** 브라우저 → 그 브라우저의 사이트별 사용 시간(초). */
  sites: Record<string, { domain: string; active_seconds: number }[]>;
  launchable: string[];
  /** 하루 보고서 알림 설정(앱 전체). */
  reportSettings: { enabled: boolean; send_time: string };
  /** 서버의 보고서 메일 구독(`/api/mail/subscription`). 로그인하지 않았으면 hub처럼 409로 답한다. */
  mail: { subscription: MailRow | null; dailyAvailable: boolean };
  /** 서버 구독 전에 이 PC에 저장해 둔 옛 보고서 일정(목표 id → 일정, `/api/goals/<id>/report-schedule`). 신청하면 hub처럼 그 목표의 것을 지운다. */
  /** 옛 일정을 물으면 실패(503)하는 목표 id들(일시적인 실패를 흉내 낸다). */
  legacyFailing?: number[];
  legacySchedules?: Record<
    number,
    Pick<MailRow, "frequency" | "weekday" | "day_of_month" | "send_time">
  >;
  reports: Record<string, ReportRow>;
  /** 보고서를 새로 볼 수 있는 날의 범위(지난 60일 ~ 어제). */
  reportWindow: { first_day: string; last_day: string };
  /** 알림 에이전트가 돌고 있는지(`/api/alerts`·`/api/alerts/today`의 notifier_running). */
  notifierRunning: boolean;
  /** 동기화 상태(`/api/sync/status`): off(켜지 않음) / error(마지막 시도가 서버에 닿지 못함). */
  syncState: "off" | "error";
  /** 동기화가 마지막으로 성공한 때(`/api/sync/status`의 last_success_at). 없으면 null. */
  syncLastSuccessAt?: string | null;
  /** 서버의 기기 목록(`/api/devices` — 로그인하지 않았으면 hub처럼 409). 없으면 빈 목록. */
  devices?: DeviceRow[];
  /** true면 기기 목록을 물을 때 서버에 닿지 못한다(503). */
  devicesUnreachable?: boolean;
  /** true면 모든 요청이 연결 실패로 끝난다(hub가 꺼진 상태). */
  down: boolean;
}

export function defaultState(): HubState {
  return {
    account: {
      signedIn: false,
      email: null,
      login: "idle",
      syncEnabled: false,
    },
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
    rules: [],
    sites: {
      "chrome.exe": [
        { domain: "docs.python.org", active_seconds: 900 },
        { domain: "github.com", active_seconds: 300 },
      ],
    },
    launchable: ["Code.exe", "chrome.exe"],
    reportSettings: { enabled: true, send_time: "09:00" },
    mail: { subscription: null, dailyAvailable: true },
    reports: {
      "2026-12-07": {
        goals: [
          {
            goal_id: 1,
            goal_name: "공부",
            minutes: 102,
            target_minutes: 120,
            rate: 85,
            streak: 0,
            links: [{ name: "Code.exe", minutes: 102 }],
          },
        ],
        reflection: null,
      },
    },
    reportWindow: { first_day: "2026-10-09", last_day: "2026-12-07" },
    notifierRunning: true,
    syncState: "off",
    down: false,
  };
}

/** 로그인하지 않았으면 hub처럼 409(invalid_request)로 거절한다 — 보고서 메일은 로그인한 계정의 것이다. */
function requireSignIn(state: HubState): void {
  if (!state.account.signedIn) {
    throw new HubFailure(409, "invalid_request", "로그인하지 않았어요.");
  }
}

function mailState(state: HubState) {
  requireSignIn(state);
  return {
    subscription: state.mail.subscription,
    daily_available: state.mail.dailyAvailable,
    email: state.account.email,
    session: state.account.session ?? "session-1",
  };
}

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

function reportSettings(state: HubState) {
  return { ...state.reportSettings, updated_at: null, is_default: true };
}

function dailyReport(state: HubState, day: string) {
  const row = state.reports[day];
  const inWindow =
    day >= state.reportWindow.first_day && day <= state.reportWindow.last_day;
  return {
    day,
    status: row ? "ready" : inWindow ? "none" : "out_of_range",
    ...state.reportWindow,
    report: row
      ? {
          written_at: `${day}T15:00:00+00:00`,
          notified_at: null,
          reflection: row.reflection,
          reflection_updated_at: null,
          goals: row.goals,
        }
      : null,
  };
}

/** `YYYY-MM-DD`의 다음 날. */
function nextDay(day: string): string {
  const [year, month, date] = day.split("-").map(Number);
  const next = new Date(Date.UTC(year, month - 1, date + 1));
  return next.toISOString().slice(0, 10);
}

/**
 * 구간 보고서(`/api/period-reports`): 진짜 hub처럼 구간 안 어제(reportWindow.last_day)까지의 하루 보고서를 목표별로 합친다. 보고서가 없는 날도
 * 볼 수 있는 범위(reportWindow) 안이면 센 날이다(들어갈 목표가 없던 날).
 */
function periodReport(state: HubState, url: URL) {
  const start = url.searchParams.get("start") ?? "";
  const end = url.searchParams.get("end") ?? "";
  const { first_day, last_day } = state.reportWindow;
  let days = 0;
  let counted = 0;
  const sums = new Map<
    number,
    {
      goal_id: number;
      goal_name: string;
      minutes: number;
      target_minutes: number;
      target_day_minutes: number;
      met_days: number;
      target_days: number;
      streak: number;
      links: Map<string, number>;
    }
  >();
  const reports: ReportRow[] = [];
  for (let day = start; day <= end && day <= last_day; day = nextDay(day)) {
    days += 1;
    if (day >= first_day || state.reports[day]) counted += 1;
    if (state.reports[day]) reports.push(state.reports[day]);
  }
  for (const report of reports.reverse()) {
    for (const goal of report.goals) {
      let sum = sums.get(goal.goal_id);
      if (!sum) {
        sum = {
          goal_id: goal.goal_id,
          goal_name: goal.goal_name,
          minutes: 0,
          target_minutes: 0,
          target_day_minutes: 0,
          met_days: 0,
          target_days: 0,
          streak: goal.streak,
          links: new Map(),
        };
        sums.set(goal.goal_id, sum);
      }
      sum.minutes += goal.minutes;
      sum.target_minutes += goal.target_minutes;
      sum.met_days += Number(
        goal.target_minutes > 0 && goal.minutes >= goal.target_minutes,
      );
      if (goal.target_minutes > 0) {
        // %는 hub처럼 목표가 있던 날의 시간만 목표량에 견준다(목표 없는 요일의 시간은 "이 PC"에만).
        sum.target_days += 1;
        sum.target_day_minutes += goal.minutes;
      }
      for (const link of goal.links) {
        sum.links.set(
          link.name,
          (sum.links.get(link.name) ?? 0) + link.minutes,
        );
      }
    }
  }
  return {
    start,
    end,
    days,
    counted_days: counted,
    waiting: false,
    goals: [...sums.values()].map(({ target_day_minutes, ...sum }) => ({
      ...sum,
      rate:
        sum.target_minutes > 0
          ? Math.floor((target_day_minutes * 100) / sum.target_minutes)
          : null,
      links: [...sum.links].map(([name, minutes]) => ({ name, minutes })),
    })),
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
    start_date: goal.start_date ?? null,
    end_date: goal.end_date ?? null,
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
      sites: goal.sites ?? [],
      start_date: goal.start_date ?? null,
      end_date: goal.end_date ?? null,
      created_at: "2026-12-01T00:00:00+00:00",
      updated_at: "2026-12-01T00:00:00+00:00",
      revision: goal.revision ?? 1,
    })),
  };
}

function account(state: HubState) {
  const row = state.account;
  return {
    available: true,
    signed_in: row.signedIn,
    email: row.signedIn ? row.email : null,
    login: {
      state: row.signedIn ? "idle" : row.login,
      message: row.login === "failed" ? "로그인하지 못했어요." : null,
    },
    providers: [{ id: "google", label: "Google" }],
    provider: row.signedIn ? "google" : null,
    sync_enabled: row.signedIn && row.syncEnabled,
    session: row.signedIn ? (row.session ?? "session-1") : null,
    deletion_uncertain: false,
  };
}

/** 로그인 직후 확인 창의 계획: 이 PC의 목표마다 "올리기" 한 줄. */
function syncPlan(state: HubState) {
  return {
    email: state.account.email,
    session: "session-1",
    enabled: state.account.syncEnabled,
    items: state.goals.map((goal) => ({
      key: `upload:${goal.id}`,
      kind: "upload",
      name: goal.name,
      daily_target_minutes: goal.target_minutes,
      weekdays: [0, 1, 2, 3, 4, 5, 6],
      local_daily_target_minutes: null,
      local_weekdays: null,
      start_date: null,
      end_date: null,
      local_start_date: null,
      local_end_date: null,
      declined: false,
    })),
  };
}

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

function rule(row: RuleRow) {
  return {
    ...row,
    created_at: "2026-12-01T00:00:00+00:00",
    updated_at: "2026-12-01T00:00:00+00:00",
    revision: row.revision ?? 1,
  };
}

/** 프로세스의 칸별 사용 시간: 하루의 사용 시간을 첫 칸에 몰아 둔다(칸 경계는 화면이 보낸 그대로). */
function processSeries(state: HubState, process: string, url: URL) {
  const edges = (url.searchParams.get("edges") ?? "").split(",");
  const active =
    state.processes.find((row) => row.process === process)?.active_seconds ?? 0;
  return {
    process,
    buckets: edges.slice(0, -1).map((start, index) => {
      const seconds = index === 0 ? active : 0;
      return {
        start,
        end: edges[index + 1],
        active_seconds: seconds,
        idle_seconds: 0,
        background_seconds: 0,
        total_seconds: seconds,
      };
    }),
  };
}

/** GET 경로 → 응답 본문. 없는 경로는 404. */
function answer(state: HubState, url: URL): unknown | undefined {
  const path = url.pathname;
  // 목표에 딸린 조회는 진짜 hub처럼 그 목표가 없으면 404다.
  const owner = /^\/api\/goals\/(\d+)\/(alerts|report-schedule)$/.exec(path);
  if (owner && !state.goals.some((goal) => goal.id === Number(owner[1]))) {
    return undefined;
  }
  const rules = /^\/api\/goals\/(\d+)\/alerts$/.exec(path);
  if (rules) {
    const goalId = Number(rules[1]);
    return {
      alerts: state.rules.filter((row) => row.goal_id === goalId).map(rule),
    };
  }
  const series = /^\/api\/processes\/([^/]+)\/usage$/.exec(path);
  if (series) {
    return processSeries(state, decodeURIComponent(series[1]), url);
  }
  if (path === "/api/sites") {
    const rows = state.sites[url.searchParams.get("process") ?? ""] ?? [];
    return {
      start: url.searchParams.get("start"),
      end: url.searchParams.get("end"),
      by_site: rows.map((row) => ({
        ...row,
        idle_seconds: 0,
        total_seconds: row.active_seconds,
      })),
    };
  }
  if (path === "/api/usage") return usage(state, url);
  if (path === "/api/goals/progress") return goalProgress(state, url);
  if (path === "/api/goals/all-devices") return { state: "local", goals: [] };
  if (path === "/api/goals") return goalList(state);
  if (path === "/api/alerts") {
    return {
      alerts: state.rules.map(rule),
      notifier_running: state.notifierRunning,
    };
  }
  if (path === "/api/alerts/today") {
    return {
      alerts: state.alerts,
      goals_with_rules: [
        ...new Set(state.alerts.map((alert) => alert.goal_id)),
      ],
      notifier_running: state.notifierRunning,
    };
  }
  if (path === "/api/daily-report/settings") return reportSettings(state);
  if (path === "/api/mail/subscription") return mailState(state);
  const legacy = /^\/api\/goals\/(\d+)\/report-schedule$/.exec(path);
  if (legacy) {
    const goalId = Number(legacy[1]);
    if (state.legacyFailing?.includes(goalId)) {
      throw new HubFailure(503, "unavailable", "목표 DB를 읽지 못했어요.");
    }
    const schedule = state.legacySchedules?.[goalId];
    return {
      schedule: schedule
        ? {
            ...schedule,
            goal_id: goalId,
            enabled: true,
            created_at: "2026-11-01T00:00:00Z",
            updated_at: "2026-11-01T00:00:00Z",
          }
        : null,
    };
  }
  if (path === "/api/period-reports") return periodReport(state, url);
  const report = /^\/api\/daily-reports\/([^/]+)$/.exec(path);
  if (report) return dailyReport(state, decodeURIComponent(report[1]));
  if (path === "/api/processes/launchable")
    return { processes: state.launchable, hidden: [] };
  if (path === "/api/processes")
    return { processes: state.processes.map((row) => row.process) };
  if (path === "/api/tracked-sites") return { sites: [] };
  if (path === "/api/browsers") return { browsers: ["chrome.exe"] };
  if (path === "/api/account") return account(state);
  if (path === "/api/devices") {
    requireSignIn(state);
    if (state.devicesUnreachable) {
      throw new HubFailure(
        503,
        "unavailable",
        "서버에 연결하지 못했어요. 인터넷 연결을 확인해 주세요.",
      );
    }
    return {
      email: state.account.email,
      session: state.account.session ?? "session-1",
      devices: state.devices ?? [],
    };
  }
  if (path === "/api/sync/plan") return syncPlan(state);
  if (path === "/api/sync/status")
    return {
      enabled: state.syncState !== "off",
      state: state.syncState,
      result: state.syncState === "error" ? "unreachable" : null,
      last_attempt_at: null,
      last_success_at: state.syncLastSuccessAt ?? null,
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

/** answer·write가 던진 HubFailure를 hub의 오류 응답으로 답한다(다른 예외는 시험의 실수라 그대로 던진다). */
async function fail(route: Route, error: unknown): Promise<void> {
  if (!(error instanceof HubFailure)) {
    throw error;
  }
  await route.fulfill({
    status: error.status,
    headers: { ...cors(route), "content-type": "application/json" },
    body: JSON.stringify({
      error: { code: error.code, message: error.message },
    }),
  });
}

/** 가짜 hub를 페이지에 붙인다. 돌려준 상태를 시험 중에 바꾸면 다음 요청부터 그 값으로 답한다. 받은 요청(메서드 + 경로)도 기록한다. */
/**
 * 고른 주소의 요청을 `recover()` 전까지는 hub에 닿지 못한 것처럼 끊고, 그 뒤의 요청(다시 시도)은 `release()`까지 붙잡는다.
 * 다시 시도를 누르면 응답을 기다리는 동안 "불러오는 중"이 보이는지 볼 때 쓴다(붙잡은 요청은 풀면 가짜 hub가 답한다).
 */
export async function failUntilRecovered(
  page: Page,
  matches: (url: URL) => boolean,
): Promise<{ recover: () => void; release: () => void }> {
  let failing = true;
  let release: () => void = () => {};
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route(matches, async (route) => {
    if (failing) {
      await route.abort();
      return;
    }
    await held;
    await route.fallback();
  });
  return {
    recover: () => {
      failing = false;
    },
    release,
  };
}

export async function installFakeHub(
  page: Page,
  state: HubState = defaultState(),
): Promise<{ state: HubState; requests: string[]; bodies: unknown[] }> {
  const requests: string[] = [];
  // 쓰기 요청의 본문(받은 순서). 시험이 "무엇을 저장하려 했는지"를 확인한다.
  const bodies: unknown[] = [];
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
      bodies.push(request.postDataJSON());
      let written: unknown;
      try {
        written = write(
          state,
          request.method(),
          url.pathname,
          request.postDataJSON(),
        );
      } catch (error) {
        await fail(route, error);
        return;
      }
      if (written === undefined) {
        await route.fulfill({ status: 204, headers: cors(route) });
      } else {
        await route.fulfill({
          status: 200,
          headers: { ...cors(route), "content-type": "application/json" },
          body: JSON.stringify(written),
        });
      }
      return;
    }
    let body: unknown;
    try {
      body = answer(state, url);
    } catch (error) {
      await fail(route, error);
      return;
    }
    if (body === undefined) {
      await route.fulfill({
        status: 404,
        headers: { ...cors(route), "content-type": "application/json" },
        body: JSON.stringify({
          error: {
            code: "not_found",
            message:
              "화면 서버가 모르는 요청이에요. whatever.log를 완전히 종료했다가 다시 실행해 주세요.",
          },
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
  return { state, requests, bodies };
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
function write(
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

/**
 * 실행 단추(▶)가 하나 그려질 때까지 기다린다. 화면은 실행 가능 목록을 잠깐(300ms, LaunchButton)만 기다리고 늦으면 단추 없이 그린 뒤 다음 갱신에
 * 채운다 — 시험을 여럿 함께 돌리면 그보다 늦을 수 있어, 아직 없으면 15초 갱신을 앞당겨 다시 그리게 한다(앱이 정한 동작 그대로).
 */
export async function expectLaunchButton(page: Page, button: Locator) {
  await expect(async () => {
    if ((await button.count()) === 0) {
      await page.clock.runFor(15_000);
    }
    await expect(button).toHaveCount(1, { timeout: 1_000 });
  }).toPass({ timeout: 20_000 });
}

/** 창을 내리거나 다른 탭을 본 것처럼 화면의 보임을 바꾼다(document.visibilityState를 덮고 visibilitychange를 낸다). */
export async function setVisibility(
  page: Page,
  state: "hidden" | "visible",
): Promise<void> {
  await page.evaluate((value) => {
    Object.defineProperty(document, "visibilityState", {
      configurable: true,
      get: () => value,
    });
    document.dispatchEvent(new Event("visibilitychange"));
  }, state);
}
