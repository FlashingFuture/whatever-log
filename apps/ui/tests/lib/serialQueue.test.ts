import assert from "node:assert/strict";
import { test } from "node:test";

import { createSerialQueue } from "../../src/lib/serialQueue.ts";

test("작업은 맡긴 순서대로 하나씩 실행되고, 앞 작업이 끝나야 다음이 시작한다", async () => {
  const queue = createSerialQueue();
  const log: string[] = [];
  let releaseFirst = (): void => {};
  const first = queue(async () => {
    log.push("1 시작");
    await new Promise<void>((resolve) => {
      releaseFirst = resolve;
    });
    log.push("1 끝");
    return 1;
  });
  const second = queue(async () => {
    log.push("2 시작");
    return 2;
  });
  await Promise.resolve();
  assert.deepEqual(log, ["1 시작"], "앞 작업이 끝나기 전에는 시작하지 않는다");

  releaseFirst();
  assert.deepEqual(await Promise.all([first, second]), [1, 2]);
  assert.deepEqual(log, ["1 시작", "1 끝", "2 시작"]);
});

test("앞 작업이 실패해도 그 실패는 그 작업에만 가고, 뒤 작업은 실행된다", async () => {
  const queue = createSerialQueue();
  const failed = queue(async () => {
    throw new Error("저장 실패");
  });
  const next = queue(async () => "다음");

  await assert.rejects(failed, /저장 실패/);
  assert.equal(await next, "다음");
});
