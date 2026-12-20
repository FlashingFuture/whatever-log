import assert from "node:assert/strict";
import { test } from "node:test";

import {
  homeNotices,
  nextAlert,
  nextAlertText,
  streakText,
  todayGoals,
} from "../../src/lib/home.ts";
import type { StatusLike } from "../../src/lib/syncStatus.ts";
import type { TodayAlertLike } from "../../src/lib/todayAlerts.ts";

const NOW = new Date(2026, 11, 8, 12, 0);

function goal(id: number, start: string | null, end: string | null) {
  return { id, start_date: start, end_date: end };
}

test("오늘 카드는 기간이 없거나 오늘이 기간 안인 목표만, 받은 순서대로", () => {
  const goals = [
    goal(1, null, null),
    goal(2, "2026-12-09", "2026-12-31"), // 시작 전
    goal(3, "2026-11-01", "2026-12-07"), // 어제 끝남
    goal(4, "2026-12-08", "2026-12-08"), // 오늘 하루
  ];
  assert.deepEqual(
    todayGoals(goals, "2026-12-08").map((item) => item.id),
    [1, 4],
  );
});

function alert(
  goalId: number,
  state: TodayAlertLike["state"],
  deadline: string,
  target: string | null = null,
): TodayAlertLike {
  return {
    goal_id: goalId,
    goal_name: "공부",
    target_process: target,
    deadline,
    min_minutes: 90,
    active_minutes: 60,
    state,
    notified: false,
  };
}

test("다음 알림은 그 목표의 진행 중인 것 중 가장 이른 것(채움·놓침·다른 목표는 건너뛴다)", () => {
  const alerts = [
    alert(1, "met", "09:00"),
    alert(2, "pending", "10:00"),
    alert(1, "missed", "11:00"),
    alert(1, "pending", "18:00", "Code.exe"),
    alert(1, "pending", "23:00"),
  ];
  assert.equal(nextAlert(alerts, 1)?.deadline, "18:00");
  assert.equal(nextAlert(alerts, 3), null);
  assert.equal(
    nextAlertText(alerts[3]),
    "다음 알림 · Code.exe 18:00까지 60/90분",
  );
  assert.equal(
    nextAlertText(alerts[4]),
    "다음 알림 · 목표 전체 23:00까지 60/90분",
  );
});

test("연속 달성은 1일 이상일 때만 글자로", () => {
  assert.equal(streakText(3), "어제까지 3일 연속 달성");
  assert.equal(streakText(0), null);
  assert.equal(streakText(null), null);
});

function sync(state: StatusLike["state"], problems = 0): StatusLike {
  return {
    enabled: true,
    state,
    result: state === "error" ? "unreachable" : "ok",
    last_attempt_at: null,
    last_success_at: null,
    problems,
    interval_seconds: 300,
  };
}

test("손볼 것: 알림 에이전트 멈춤과 주의·오류인 동기화만, 모르는 것은 넣지 않는다", () => {
  assert.deepEqual(homeNotices(true, sync("ok"), NOW), []);
  assert.deepEqual(homeNotices(null, null, NOW), []);
  assert.deepEqual(homeNotices(true, sync("pending"), NOW), []);
  assert.deepEqual(
    homeNotices(true, { ...sync("off"), enabled: false }, NOW),
    [],
  );

  const stopped = homeNotices(false, sync("error"), NOW);
  assert.deepEqual(
    stopped.map((notice) => notice.title),
    ["알림 에이전트가 멈췄어요", "동기화 오류"],
  );
  assert.match(stopped[0].detail, /시작 메뉴의 whatever\.log/);
  assert.deepEqual(
    homeNotices(true, sync("ok", 2), NOW).map((notice) => notice.title),
    ["일부만 동기화됨 · 2건"],
  );
});
