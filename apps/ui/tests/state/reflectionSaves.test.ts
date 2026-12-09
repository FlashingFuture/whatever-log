import assert from "node:assert/strict";
import { test } from "node:test";

import {
  createReflectionSaves,
  type ReflectionSaved,
} from "../../src/state/reflectionSaves.ts";

/** 부른 순서대로 쌓아 두고, 시험이 하나씩 끝내는 가짜 저장. */
function fakeSend() {
  const calls: {
    day: string;
    reflection: string | null;
    resolve: () => void;
    reject: (error: Error) => void;
  }[] = [];
  const send = (day: string, reflection: string | null) =>
    new Promise<ReflectionSaved>((resolve, reject) => {
      calls.push({
        day,
        reflection,
        resolve: () => resolve({ reflection, reflection_updated_at: null }),
        reject,
      });
    });
  return { calls, send };
}

const tick = () => new Promise((resolve) => setTimeout(resolve, 0));

test("같은 날의 저장은 앞의 것이 끝난 뒤 보내고, 다른 날은 기다리지 않는다", async () => {
  const { calls, send } = fakeSend();
  const saves = createReflectionSaves(send);
  void saves.save("2026-12-07", "B");
  void saves.save("2026-12-07", "C");
  void saves.save("2026-12-06", "X");
  await tick();
  assert.deepEqual(
    calls.map((call) => call.reflection),
    ["B", "X"],
  );
  calls[0].resolve();
  await tick();
  assert.deepEqual(
    calls.map((call) => call.reflection),
    ["B", "X", "C"],
  );
});

test("앞의 저장이 실패해도 다음 저장은 보내고, 빈 글은 지움(null)으로 보낸다", async () => {
  const { calls, send } = fakeSend();
  const saves = createReflectionSaves(send);
  saves.save("d", "B").catch(() => undefined);
  void saves.save("d", "  ");
  await tick();
  calls[0].reject(new Error("끊김"));
  await tick();
  assert.equal(calls[1].reflection, null);
});

test("settled는 그날 맡긴 저장이 모두 끝나야 풀린다(기다리는 사이에 더 맡긴 것까지)", async () => {
  const { calls, send } = fakeSend();
  const saves = createReflectionSaves(send);
  void saves.save("d", "B");
  let settled = false;
  void saves.settled("d").then(() => {
    settled = true;
  });
  void saves.save("d", "C");
  await tick();
  calls[0].resolve();
  await tick();
  assert.equal(settled, false);
  calls[1].resolve();
  await tick();
  assert.equal(settled, true);
  await saves.settled("없는 날"); // 맡긴 것이 없으면 바로 풀린다
});

test("실패한 글은 꺼낼 때까지 남고, 뒤따른 저장이 성공하면 지워진다", async () => {
  const { calls, send } = fakeSend();
  const saves = createReflectionSaves(send);
  saves.save("d", "B").catch(() => undefined);
  await tick();
  calls[0].reject(new Error("끊김"));
  await tick();
  assert.equal(saves.takeFailure("d")?.text, "B");
  assert.equal(saves.takeFailure("d"), undefined); // 꺼내면 지운다

  saves.save("d", "B").catch(() => undefined);
  void saves.save("d", "C");
  await tick();
  calls[1].reject(new Error("끊김"));
  await tick();
  calls[2].resolve();
  await tick();
  assert.equal(saves.takeFailure("d"), undefined);
});
