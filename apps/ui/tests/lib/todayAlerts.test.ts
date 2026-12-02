import assert from "node:assert/strict";
import { test } from "node:test";

import {
  alertsForGoal,
  cardKind,
  detailText,
  STATE_LABELS,
  type TodayAlertLike,
  targetText,
} from "../../src/lib/todayAlerts.ts";

function alert(overrides: Partial<TodayAlertLike> = {}): TodayAlertLike {
  return {
    goal_id: 1,
    goal_name: "공부",
    target_process: null,
    deadline: "23:00",
    min_minutes: 5,
    active_minutes: 2,
    state: "pending",
    notified: false,
    ...overrides,
  };
}

test("목표 전체를 보면 모든 규칙, 목표 하나를 고르면 그 목표의 규칙만(순서 그대로)", () => {
  const list = [
    alert({ goal_id: 1 }),
    alert({ goal_id: 2 }),
    alert({ goal_id: 1, deadline: "23:30" }),
  ];

  assert.deepEqual(alertsForGoal(list, null), list);
  assert.deepEqual(
    alertsForGoal(list, 1).map((item) => item.deadline),
    ["23:00", "23:30"],
  );
  assert.deepEqual(alertsForGoal(list, 3), []);
});

test("대상은 프로세스 이름, 없으면 목표 전체", () => {
  assert.equal(targetText(alert()), "목표 전체");
  assert.equal(targetText(alert({ target_process: "Game.exe" })), "Game.exe");
});

test("상태마다 풀어 쓴 글: 채움은 양만, 진행 중·놓침은 마감까지, 놓침은 알렸으면 덧붙인다", () => {
  assert.equal(detailText(alert({ state: "met", active_minutes: 7 })), "7/5분");
  assert.equal(detailText(alert()), "23:00까지 2/5분");
  assert.equal(detailText(alert({ state: "missed" })), "23:00까지 2/5분");
  assert.equal(
    detailText(alert({ state: "missed", notified: true })),
    "23:00까지 2/5분 · 알림 보냄",
  );
  assert.deepEqual(Object.values(STATE_LABELS), ["채움", "진행 중", "놓침"]);
});

test("카드의 종류: 오늘 규칙이 있으면 목록, 보는 범위에 규칙이 없으면 안내, 규칙은 있지만 오늘 것이 없으면 한 줄", () => {
  assert.equal(cardKind(2, [1], null), "list");
  assert.equal(cardKind(0, [], null), "noRules");
  assert.equal(cardKind(0, [1], null), "noneToday");
  assert.equal(cardKind(0, [1], 1), "noneToday");
  assert.equal(cardKind(0, [1], 2), "noRules"); // 다른 목표에만 규칙이 있다
});
