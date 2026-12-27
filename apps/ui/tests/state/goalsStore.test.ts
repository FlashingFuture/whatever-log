import assert from "node:assert/strict";
import { test } from "node:test";

import type { Goal, GoalInput } from "../../src/api/types.ts";
import {
  createGoalsStore,
  type GoalsApi,
  type GoalsChange,
} from "../../src/state/goalsStore.ts";

function goal(id: number, name: string, revision = 1): Goal {
  return {
    id,
    name,
    daily_target_minutes: 60,
    weekdays: [0, 1, 2, 3, 4, 5, 6],
    processes: [],
    sites: [],
    start_date: null,
    end_date: null,
    revision,
    created_at: "t",
    updated_at: "t",
  } as Goal;
}

const INPUT: GoalInput = {
  name: "새 목표",
  daily_target_minutes: 30,
  weekdays: [0],
  processes: [],
  sites: [],
  start_date: null,
  end_date: null,
};

/** hub의 목록을 들고 있는 가짜. 조회는 시험이 직접 끝낼 수 있게 미뤄 둘 수도 있다. */
function fakeApi(initial: Goal[]) {
  let server = initial;
  const pending: (() => void)[] = [];
  let holdFetch = false;
  const api: GoalsApi = {
    fetchGoals: () =>
      holdFetch
        ? new Promise((resolve) => {
            const snapshot = server;
            pending.push(() => resolve(snapshot));
          })
        : Promise.resolve(server),
    createGoal: async (input) => {
      const created = { ...goal(server.length + 10, input.name) };
      server = [...server, created];
      return created;
    },
    reviseGoal: async (id, change) => {
      const latest = server.find((item) => item.id === id);
      if (latest === undefined) return null;
      const saved = {
        ...latest,
        ...change(latest),
        revision: latest.revision + 1,
      };
      server = server.map((item) => (item.id === id ? saved : item));
      return saved;
    },
    deleteGoal: async (id) => {
      server = server.filter((item) => item.id !== id);
    },
  };
  return {
    api,
    setServer: (next: Goal[]) => {
      server = next;
    },
    hold: (on: boolean) => {
      holdFetch = on;
    },
    release: () => {
      for (const resolve of pending.splice(0)) resolve();
    },
  };
}

function record(store: ReturnType<typeof createGoalsStore>) {
  const events: { names: string[]; cause: GoalsChange }[] = [];
  store.subscribe((goals, cause) =>
    events.push({ names: goals.map((item) => item.name), cause }),
  );
  return events;
}

test("처음 받은 목록과, 달라진 목록만 'fetched'로 알린다(같으면 조용하다 — 15초 갱신마다 다시 그리지 않게)", async () => {
  const hub = fakeApi([goal(1, "공부")]);
  const store = createGoalsStore(hub.api);
  const events = record(store);

  assert.equal(store.current(), null);
  await store.load();
  await store.load();
  hub.setServer([goal(1, "독서", 2)]);
  await store.load();

  assert.deepEqual(events, [
    { names: ["공부"], cause: "fetched" },
    { names: ["독서"], cause: "fetched" },
  ]);
});

test("만들기·고치기·지우기는 목록을 바로 바꾸고 'changed'로 알린다(보는 쪽이 수행 시간까지 다시 받게)", async () => {
  const hub = fakeApi([goal(1, "공부"), goal(2, "운동")]);
  const store = createGoalsStore(hub.api);
  await store.load();
  const events = record(store);

  await store.create(INPUT);
  await store.revise(1, (latest) => ({ ...INPUT, name: `${latest.name}!` }));
  await store.remove(2);

  assert.deepEqual(events, [
    { names: ["공부", "운동", "새 목표"], cause: "changed" },
    { names: ["공부!", "운동", "새 목표"], cause: "changed" },
    { names: ["공부!", "새 목표"], cause: "changed" },
  ]);
});

test("고치려는 목표가 그새 지워졌으면 null이고 목록에서도 뺀다", async () => {
  const hub = fakeApi([goal(1, "공부")]);
  const store = createGoalsStore(hub.api);
  await store.load();
  hub.setServer([]);

  assert.equal(await store.revise(1, () => INPUT), null);
  assert.deepEqual(store.current(), []);
});

test("고치기 전에 시작한 조회가 늦게 오면 고친 목록을 되돌리지 않는다", async () => {
  const hub = fakeApi([goal(1, "공부")]);
  const store = createGoalsStore(hub.api);
  await store.load();
  hub.hold(true);
  const stale = store.load();
  hub.hold(false);
  await store.revise(1, () => ({ ...INPUT, name: "독서" }));
  hub.release();

  const returned = await stale;
  assert.deepEqual(
    returned.map((item) => item.name),
    ["독서"],
  );
  assert.deepEqual(
    store.current()?.map((item) => item.name),
    ["독서"],
  );
});

test("고치기와 지우기는 한 줄에 서서 차례로 간다 — 진행 중인 수정이 지운 목표를 되살리지 않는다", async () => {
  const order: string[] = [];
  let finishRevise = () => {};
  const hub = fakeApi([goal(1, "공부")]);
  const store = createGoalsStore({
    ...hub.api,
    reviseGoal: (id, change) =>
      new Promise((resolve) => {
        order.push("revise start");
        finishRevise = () => {
          order.push("revise end");
          resolve(hub.api.reviseGoal(id, change));
        };
      }),
    deleteGoal: async (id) => {
      order.push("delete");
      await hub.api.deleteGoal(id);
    },
  });
  await store.load();

  const revising = store.revise(1, () => INPUT);
  const removing = store.remove(1);
  await new Promise((resolve) => setTimeout(resolve, 0));
  finishRevise();
  await Promise.all([revising, removing]);

  assert.deepEqual(order, ["revise start", "revise end", "delete"]);
  assert.deepEqual(store.current(), []);
});

test("다른 곳이 바꿨다고 알리면(동기화 창) 다시 받아 같은 목록이어도 'changed'로 알린다", async () => {
  const hub = fakeApi([goal(1, "공부")]);
  const store = createGoalsStore(hub.api);
  await store.load();
  const events = record(store);

  await store.invalidate();

  assert.deepEqual(events, [{ names: ["공부"], cause: "changed" }]);
});

test("조회가 실패하면 그 오류를 던지고 목록은 그대로다", async () => {
  const hub = fakeApi([goal(1, "공부")]);
  const store = createGoalsStore({
    ...hub.api,
    fetchGoals: () => Promise.reject(new Error("down")),
  });

  await assert.rejects(store.load(), /down/);
  assert.equal(store.current(), null);
});

test("먼저 시작한 조회가 먼저 끝나도 낡은 목록이 아니라 나중 조회의 결과를 받는다", async () => {
  const hub = fakeApi([goal(1, "공부")]);
  const store = createGoalsStore(hub.api);
  await store.load();
  hub.hold(true);
  const first = store.load(); // 공부
  hub.setServer([goal(1, "독서", 2)]);
  const second = store.load(); // 독서
  hub.release();

  assert.deepEqual(
    (await first).map((item) => item.name),
    ["독서"],
  );
  assert.deepEqual(
    (await second).map((item) => item.name),
    ["독서"],
  );
});

test("동기화가 알린 뒤 다른 조회가 먼저 반영해도 'changed'로 알린다", async () => {
  const hub = fakeApi([goal(1, "공부")]);
  const store = createGoalsStore(hub.api);
  await store.load();
  const events = record(store);
  hub.hold(true);
  const invalidating = store.invalidate();
  hub.setServer([goal(1, "독서", 2)]);
  const later = store.load();
  hub.release();
  await Promise.all([invalidating, later]);

  assert.deepEqual(events, [{ names: ["독서"], cause: "changed" }]);
});

test("동기화 뒤 다시 묻는 동안 고친 것은 되돌리지 않는다", async () => {
  const hub = fakeApi([goal(1, "공부")]);
  const store = createGoalsStore(hub.api);
  await store.load();
  hub.hold(true);
  const invalidating = store.invalidate();
  hub.hold(false);
  await store.revise(1, () => ({ ...INPUT, name: "독서" }));
  hub.release();
  await invalidating;

  assert.deepEqual(
    store.current()?.map((item) => item.name),
    ["독서"],
  );
});

test("동기화 뒤 다시 받지 못해도 'changed'로 알린다(보는 쪽이 수행 시간을 다시 받게), 목록을 받은 적이 없으면 다음 조회가 알린다", async () => {
  let down = false;
  const hub = fakeApi([goal(1, "공부")]);
  const store = createGoalsStore({
    ...hub.api,
    fetchGoals: () =>
      down ? Promise.reject(new Error("down")) : hub.api.fetchGoals(),
  });
  await store.load();
  const events = record(store);
  down = true;
  await store.invalidate();
  assert.deepEqual(events, [{ names: ["공부"], cause: "changed" }]);

  const fresh = createGoalsStore({
    ...hub.api,
    fetchGoals: () =>
      down ? Promise.reject(new Error("down")) : hub.api.fetchGoals(),
  });
  const freshEvents = record(fresh);
  await fresh.invalidate();
  assert.deepEqual(freshEvents, []);
  down = false;
  await fresh.load();
  assert.deepEqual(freshEvents, [{ names: ["공부"], cause: "changed" }]);
});

test("목록을 받기 전에 고쳤으면 고친 목표 하나가 아니라 고친 뒤의 전체 목록을 갖는다", async () => {
  const hub = fakeApi([goal(1, "공부"), goal(2, "운동")]);
  const store = createGoalsStore(hub.api);
  hub.hold(true);
  const early = store.load(); // 고치기 전의 목록
  hub.hold(false);
  await store.revise(1, () => ({ ...INPUT, name: "독서" }));
  hub.release();

  assert.deepEqual(
    store.current()?.map((item) => item.name),
    ["독서", "운동"],
  );
  assert.deepEqual(
    (await early).map((item) => item.name),
    ["독서", "운동"],
  );
});
