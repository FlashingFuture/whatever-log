import { getJson, SHORT_REQUEST_TIMEOUT_MS, sendJson } from "./client.ts";
import type {
  AllAlerts,
  GoalAlert,
  GoalAlertInput,
  GoalAlertList,
  ReportSchedule,
  ReportScheduleAnswer,
  ReportScheduleInput,
  TodayAlerts,
} from "./types";

/** 홈 "오늘의 알림": 오늘 적용되는 규칙들의 상태(마감 시각 순)와 알림 에이전트가 돌고 있는지. 이 PC의 기록만 읽는다. */
export function fetchTodayAlerts(): Promise<TodayAlerts> {
  return getJson("/api/alerts/today", SHORT_REQUEST_TIMEOUT_MS);
}

/** 목표 설정 화면: 모든 목표의 알림 규칙(만든 순서, 꺼진 것 포함)과 알림 에이전트가 돌고 있는지. */
export function fetchAllAlerts(): Promise<AllAlerts> {
  return getJson("/api/alerts", SHORT_REQUEST_TIMEOUT_MS);
}

/** 목표의 알림 규칙들(만든 순서). */
export async function fetchAlerts(goalId: number): Promise<GoalAlert[]> {
  const response = await getJson<GoalAlertList>(
    `/api/goals/${goalId}/alerts`,
    SHORT_REQUEST_TIMEOUT_MS,
  );
  return response.alerts;
}

/** 알림 규칙을 만든다. 입력 오류는 칸별 오류를 담은 ApiError(fields)로 온다. */
export function createAlert(
  goalId: number,
  input: GoalAlertInput,
): Promise<GoalAlert> {
  return sendJson(
    "POST",
    `/api/goals/${goalId}/alerts`,
    input,
    SHORT_REQUEST_TIMEOUT_MS,
  );
}

/**
 * 알림 규칙을 통째로 바꾼다(모든 칸을 다시 보낸다). baseRevision은 수정 폼을 열 때 읽은 판이다 — 그사이 다른 창·탭이 먼저 고쳤으면 hub가
 * 409로 거절하고, 화면은 그 사유를 폼에 보인다(폼의 칸이 규칙 전부라 다시 얹을 것이 없다 — 바뀐 내용을 보고 다시 고치게 한다).
 */
export function updateAlert(
  goalId: number,
  alertId: number,
  input: GoalAlertInput,
  baseRevision: number,
): Promise<GoalAlert> {
  return sendJson(
    "PUT",
    `/api/goals/${goalId}/alerts/${alertId}`,
    { ...input, base_revision: baseRevision },
    SHORT_REQUEST_TIMEOUT_MS,
  );
}

export async function deleteAlert(
  goalId: number,
  alertId: number,
): Promise<void> {
  await sendJson(
    "DELETE",
    `/api/goals/${goalId}/alerts/${alertId}`,
    undefined,
    SHORT_REQUEST_TIMEOUT_MS,
  );
}

/** 목표의 보고서 메일 일정(설정이 없으면 null). */
export async function fetchReportSchedule(
  goalId: number,
): Promise<ReportSchedule | null> {
  const response = await getJson<ReportScheduleAnswer>(
    `/api/goals/${goalId}/report-schedule`,
    SHORT_REQUEST_TIMEOUT_MS,
  );
  return response.schedule;
}

/** 보고서 일정을 만들거나 통째로 바꾼다. */
export function saveReportSchedule(
  goalId: number,
  input: ReportScheduleInput,
): Promise<ReportSchedule> {
  return sendJson(
    "PUT",
    `/api/goals/${goalId}/report-schedule`,
    input,
    SHORT_REQUEST_TIMEOUT_MS,
  );
}

export async function deleteReportSchedule(goalId: number): Promise<void> {
  await sendJson(
    "DELETE",
    `/api/goals/${goalId}/report-schedule`,
    undefined,
    SHORT_REQUEST_TIMEOUT_MS,
  );
}
