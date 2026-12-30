// 가짜 hub가 들고 있는 상태(시험마다 새로)와 hub의 오류·모양 도우미.

import type { DeviceRow } from "../../src/api/types.ts";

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
export class HubFailure {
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
export function requireSignIn(state: HubState): void {
  if (!state.account.signedIn) {
    throw new HubFailure(409, "invalid_request", "로그인하지 않았어요.");
  }
}

export function rule(row: RuleRow) {
  return {
    ...row,
    created_at: "2026-12-01T00:00:00+00:00",
    updated_at: "2026-12-01T00:00:00+00:00",
    revision: row.revision ?? 1,
  };
}
