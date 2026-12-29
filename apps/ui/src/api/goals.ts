import {
  ApiError,
  getJson,
  requestTimeoutMs,
  SHORT_REQUEST_TIMEOUT_MS,
  sendJson,
} from "./client.ts";
import type {
  Goal,
  GoalInput,
  GoalList,
  GoalProgressResponse,
  GoalTotals,
  SiteLink,
  TrackedProcesses,
  TrackedSites,
} from "./types";

/** 저장된 목표 목록(만든 순서). */
export async function fetchGoals(): Promise<Goal[]> {
  const response = await getJson<GoalList>(
    "/api/goals",
    SHORT_REQUEST_TIMEOUT_MS,
  );
  return response.goals;
}

/** 목표를 만든다. 입력 오류는 칸별 오류를 담은 ApiError(fields)로 온다. */
export function createGoal(input: GoalInput): Promise<Goal> {
  return sendJson("POST", "/api/goals", input, SHORT_REQUEST_TIMEOUT_MS);
}

/**
 * 목표를 통째로 바꾼다(모든 칸을 보낸다 — 연결 프로세스를 바꿀 때도 나머지 칸은 그대로 다시 보낸다). baseRevision은 고치기 전에 읽은 판이다 —
 * 그사이 다른 창·탭(또는 동기화)이 먼저 바꿨으면 hub가 409(`conflict`)로 거절한다. 화면은 보통 `reviseGoal`을 쓴다.
 */
export function updateGoal(
  id: number,
  input: GoalInput,
  baseRevision: number,
): Promise<Goal> {
  return sendJson(
    "PUT",
    `/api/goals/${id}`,
    { ...input, base_revision: baseRevision },
    SHORT_REQUEST_TIMEOUT_MS,
  );
}

/** 판이 엇갈려 거절당했을 때 다시 읽어 다시 해 보는 횟수(첫 시도 포함). */
export const REVISE_ATTEMPTS = 3;

/**
 * 목표를 고친다: 지금 목표를 읽어 change로 보낼 값을 만들고, 읽은 판과 함께 저장한다. 그사이 다른 창·탭이 먼저 고쳐 409가 오면 다시 읽어
 * change를 새 값 위에 다시 얹는다 — 바꾸려던 것(연결 하나 더하기, 폼의 칸들)만 얹으므로 다른 창의 변경이 지워지지 않는다(docs/goals.md "동시에 고치기").
 * 목표가 그새 지워졌으면 null. 몇 번 해도 엇갈리면 마지막 409를 그대로 올린다.
 */
export async function reviseGoal(
  id: number,
  change: (latest: Goal) => GoalInput,
): Promise<Goal | null> {
  for (let attempt = 1; ; attempt++) {
    const latest = (await fetchGoals()).find((goal) => goal.id === id);
    if (latest === undefined) {
      return null;
    }
    try {
      return await updateGoal(id, change(latest), latest.revision);
    } catch (error) {
      const conflict = error instanceof ApiError && error.code === "conflict";
      if (!conflict || attempt >= REVISE_ATTEMPTS) {
        throw error;
      }
    }
  }
}

/** 목표를 지운다(연결 정보도 같이). */
export async function deleteGoal(id: number): Promise<void> {
  await sendJson(
    "DELETE",
    `/api/goals/${id}`,
    undefined,
    SHORT_REQUEST_TIMEOUT_MS,
  );
}

/**
 * 구간의 목표별 수행 시간과 요약. 수행 시간의 정의(연결 프로세스의 활성 시간 합)는 서버가 갖고 있어
 * 화면은 다시 계산하지 않는다.
 */
export function fetchGoalProgress(
  start: Date,
  end: Date,
): Promise<GoalProgressResponse> {
  const query = new URLSearchParams({
    start: start.toISOString(),
    end: end.toISOString(),
  });
  return getJson(
    `/api/goals/progress?${query}`,
    requestTimeoutMs(end.getTime() - start.getTime()),
  );
}

/**
 * 목표별 모든 기기의 합계(분). from·to는 `YYYY-MM-DD`(끝날 포함)다. 다른 기기의 기록을 받을 수 없어도 오류가 아니라 state로 알려 준다
 * (그래서 이 요청이 실패한다면 hub에 닿지 못한 것이다) — 호출부는 실패하면 "전체"만 모르는 것으로 두고 나머지를 그대로 보여 준다.
 */
export function fetchGoalTotals(from: string, to: string): Promise<GoalTotals> {
  return getJson(
    `/api/goals/all-devices?${new URLSearchParams({ from, to })}`,
    SHORT_REQUEST_TIMEOUT_MS,
  );
}

/** 추적된(기록된) 프로세스 중 목표에 연결할 수 있는 이름들(이름 순). */
export async function fetchTrackedProcesses(): Promise<string[]> {
  const response = await getJson<TrackedProcesses>(
    "/api/processes",
    SHORT_REQUEST_TIMEOUT_MS,
  );
  return response.processes;
}

/** 추적된 브라우저 사이트 중 목표에 연결할 수 있는 (브라우저, 도메인)들. */
export async function fetchTrackedSites(): Promise<SiteLink[]> {
  const response = await getJson<TrackedSites>(
    "/api/tracked-sites",
    SHORT_REQUEST_TIMEOUT_MS,
  );
  return response.sites;
}
