import assert from "node:assert/strict";
import { test } from "node:test";

import { alertGroups } from "../../src/lib/goalAlerts.ts";

const TODAY = "2026-12-08";

function goal(
  id: number,
  start: string | null = null,
  end: string | null = null,
) {
  return { id, name: `목표 ${id}`, start_date: start, end_date: end };
}

test("규칙을 목표마다 묶고(만든 순서), 규칙이 없는 목표도 남긴다", () => {
  const groups = alertGroups(
    [goal(1), goal(2)],
    [
      { id: 10, goal_id: 2 },
      { id: 11, goal_id: 1 },
      { id: 12, goal_id: 2 },
      { id: 13, goal_id: 9 }, // 목록에 없는 목표(그새 지워졌다)
    ],
    TODAY,
  );

  assert.deepEqual(
    groups.map((group) => [
      group.goal.id,
      group.alerts.map((a) => a.id),
      group.note,
    ]),
    [
      [1, [11], null],
      [2, [10, 12], null],
    ],
  );
});

test("기간 밖의 목표는 알림이 가지 않는다고 알리고, 끝난 목표는 뒤로 보낸다", () => {
  const groups = alertGroups(
    [
      goal(1, "2026-11-01", "2026-11-30"),
      goal(2, "2026-12-20", "2026-12-31"),
      goal(3),
    ],
    [],
    TODAY,
  );

  assert.deepEqual(
    groups.map((group) => [group.goal.id, group.note, group.ended]),
    [
      [2, "기간이 시작되면 알려요.", false],
      [3, null, false],
      [1, "기간이 끝난 목표라 알림이 가지 않아요.", true],
    ],
  );
});
