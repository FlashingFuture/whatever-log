import assert from "node:assert/strict";
import { afterEach, test } from "node:test";

import { ApiError, getJson, requestTimeoutMs } from "../../src/api/client.ts";

const DAY_MS = 24 * 60 * 60 * 1000;
const realFetch = globalThis.fetch;

afterEach(() => {
  globalThis.fetch = realFetch;
});

/** 다음 요청에 이 상태·본문으로 답하는 가짜 fetch. */
function answer(status: number, body: string): void {
  globalThis.fetch = (async () =>
    new Response(body, {
      status,
      headers: { "Content-Type": "application/json" },
    })) as typeof fetch;
}

async function failure(): Promise<ApiError> {
  try {
    await getJson("/api/anything", 1000);
  } catch (error) {
    assert.ok(error instanceof ApiError);
    return error;
  }
  throw new Error("실패해야 하는 요청이 성공했다");
}

test("일/주 조회는 짧은 제한 시간, 월 조회는 긴 제한 시간", () => {
  assert.equal(requestTimeoutMs(DAY_MS), 10_000);
  assert.equal(requestTimeoutMs(7 * DAY_MS), 10_000);
  assert.equal(requestTimeoutMs(28 * DAY_MS), 60_000);
  assert.equal(requestTimeoutMs(31 * DAY_MS), 60_000);
});

test("hub가 준 한국어 사유는 그대로 보인다", async () => {
  answer(
    404,
    JSON.stringify({
      error: { code: "not_found", message: "목표가 없어요." },
    }),
  );
  const error = await failure();
  assert.equal(error.message, "목표가 없어요.");
  assert.equal(error.code, "not_found");
});

test("옛 hub의 영어 사유는 보이지 않고, 404면 다시 실행을 안내한다", async () => {
  answer(
    404,
    JSON.stringify({ error: { code: "not_found", message: "not found" } }),
  );
  const error = await failure();
  assert.match(error.message, /화면 서버가 모르는 요청이에요.*다시 실행/);
  assert.equal(error.status, 404);
  assert.equal(error.code, "not_found"); // 상태·코드로 판단하는 화면은 그대로 동작한다
});

test("옛 hub의 영어 사유가 404가 아니면 상태 번호 문장을 보인다", async () => {
  answer(
    503,
    JSON.stringify({
      error: { code: "unavailable", message: "database unavailable" },
    }),
  );
  const error = await failure();
  assert.match(error.message, /HTTP 503.*다시 시도해 주세요/);
});

test("JSON이 아닌 실패도 상태 번호 문장을 보인다", async () => {
  answer(502, "<html>Bad Gateway</html>");
  assert.match((await failure()).message, /HTTP 502/);
});
