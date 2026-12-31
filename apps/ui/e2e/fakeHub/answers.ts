// 가짜 hub의 읽기(GET) 응답.

import {
  HubFailure,
  type HubState,
  type ReportRow,
  requireSignIn,
  rule,
} from "./state.ts";

function mailState(state: HubState) {
  requireSignIn(state);
  return {
    subscription: state.mail.subscription,
    daily_available: state.mail.dailyAvailable,
    email: state.account.email,
    session: state.account.session ?? "session-1",
  };
}

export function reportSettings(state: HubState) {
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

export function goalList(state: HubState) {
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
      link_minutes: [],
      created_at: "2026-12-01T00:00:00+00:00",
      updated_at: "2026-12-01T00:00:00+00:00",
      revision: goal.revision ?? 1,
    })),
  };
}

export function account(state: HubState) {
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
export function answer(state: HubState, url: URL): unknown | undefined {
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
