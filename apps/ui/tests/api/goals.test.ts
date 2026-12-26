import assert from "node:assert/strict";
import { afterEach, test } from "node:test";

import { ApiError } from "../../src/api/client.ts";
import {
  createGoal,
  deleteGoal,
  fetchGoalProgress,
  fetchGoals,
  fetchTrackedProcesses,
  fetchTrackedSites,
  REVISE_ATTEMPTS,
  reviseGoal,
  updateGoal,
} from "../../src/api/goals.ts";

const realFetch = globalThis.fetch;

afterEach(() => {
  globalThis.fetch = realFetch;
});

interface Call {
  url: string;
  method: string;
  headers: Record<string, string>;
  body: string | undefined;
}

/** fetch를 가짜로 바꾸고, 화면이 실제로 보낸 요청들을 기록한다. */
function stubFetch(respond: (call: Call) => Response): Call[] {
  const calls: Call[] = [];
  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const call: Call = {
      url: String(input),
      method: init?.method ?? "GET",
      headers: (init?.headers ?? {}) as Record<string, string>,
      body: init?.body as string | undefined,
    };
    calls.push(call);
    return respond(call);
  }) as typeof fetch;
  return calls;
}

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status });

const INPUT = {
  name: "공부",
  daily_target_minutes: 120,
  weekdays: [0, 1],
  processes: ["Code.exe"],
  sites: [{ browser: "chrome.exe", domain: "youtube.com" }],
};

test("목록과 추적된 프로세스는 GET으로 받는다", async () => {
  const goal = { id: 1, ...INPUT, created_at: "t", updated_at: "t" };
  let calls = stubFetch(() => json({ goals: [goal] }));
  assert.deepEqual(await fetchGoals(), [goal]);
  assert.equal(calls[0].method, "GET");
  assert.ok(calls[0].url.endsWith("/api/goals"));

  calls = stubFetch(() => json({ processes: ["a.exe", "b.exe"] }));
  assert.deepEqual(await fetchTrackedProcesses(), ["a.exe", "b.exe"]);
  assert.ok(calls[0].url.endsWith("/api/processes"));
});

test("만들기는 POST, 본문은 JSON이고 Content-Type을 단다(hub는 JSON 요청만 받는다)", async () => {
  const calls = stubFetch(() => json({ id: 1, ...INPUT }, 201));

  await createGoal(INPUT);

  assert.equal(calls[0].method, "POST");
  assert.ok(calls[0].url.endsWith("/api/goals"));
  assert.equal(calls[0].headers["Content-Type"], "application/json");
  assert.deepEqual(JSON.parse(calls[0].body ?? ""), INPUT);
});

test("수정은 PUT /api/goals/<id>, 모든 칸을 그대로 보낸다(사용자가 넣은 값을 고치지 않는다)", async () => {
  const calls = stubFetch(() => json({ id: 7, ...INPUT }));
  const typedAsString = { ...INPUT, daily_target_minutes: "120" };

  await updateGoal(7, typedAsString, 4);

  assert.equal(calls[0].method, "PUT");
  assert.ok(calls[0].url.endsWith("/api/goals/7"));
  const sent = JSON.parse(calls[0].body ?? "");
  assert.equal(sent.daily_target_minutes, "120");
  assert.equal(
    sent.base_revision,
    4,
    "읽은 판을 함께 보내야 hub가 사이의 다른 저장을 알아챈다",
  );
});

const conflict = () =>
  json({ error: { code: "conflict", message: "먼저 고쳤어요" } }, 409);

/** 목록 GET에는 지금 판의 목표를, PUT에는 차례대로 정한 응답을 주는 가짜 hub. 목록을 읽을 때마다 판이 1씩 오른다(그사이 다른 곳이 고친 것처럼). */
function stubRevisingHub(putReplies: (() => Response)[]): Call[] {
  let revision = 1;
  let puts = 0;
  return stubFetch((call) => {
    if (call.method === "GET") {
      const goal = {
        id: 7,
        ...INPUT,
        revision,
        created_at: "t",
        updated_at: "t",
      };
      revision += 1;
      return json({ goals: [goal] });
    }
    const reply = putReplies[puts] ?? conflict;
    puts += 1;
    return reply();
  });
}

test("reviseGoal은 409면 다시 읽어 바뀐 내용 위에 고칠 것을 다시 얹어 보낸다", async () => {
  const calls = stubRevisingHub([conflict, () => json({ id: 7, ...INPUT })]);
  const seen: number[] = [];

  await reviseGoal(7, (latest) => {
    seen.push(latest.revision);
    return { ...INPUT, name: "새 이름" };
  });

  const puts = calls.filter((call) => call.method === "PUT");
  assert.deepEqual(seen, [1, 2], "두 번째는 다시 읽은 목표로 고칠 것을 만든다");
  assert.deepEqual(
    puts.map((call) => JSON.parse(call.body ?? "").base_revision),
    [1, 2],
  );
});

test("reviseGoal은 정한 횟수만큼 부딪치면 그 오류를 그대로 던진다", async () => {
  const calls = stubRevisingHub([]);

  await assert.rejects(
    reviseGoal(7, () => INPUT),
    (error: unknown) => error instanceof ApiError && error.code === "conflict",
  );
  assert.equal(
    calls.filter((call) => call.method === "PUT").length,
    REVISE_ATTEMPTS,
  );
});

test("reviseGoal은 부딪친 것이 아닌 오류면 다시 하지 않는다", async () => {
  const calls = stubRevisingHub([
    () => json({ error: { code: "invalid_input", message: "x" } }, 400),
  ]);

  await assert.rejects(
    reviseGoal(7, () => INPUT),
    ApiError,
  );
  assert.equal(calls.filter((call) => call.method === "PUT").length, 1);
});

test("reviseGoal은 목표가 그새 지워졌으면 보내지 않고 null을 준다", async () => {
  const calls = stubFetch(() => json({ goals: [] }));

  assert.equal(await reviseGoal(7, () => INPUT), null);
  assert.equal(calls.length, 1);
});

test("삭제는 DELETE이고 본문이 없다(204 응답을 받아도 오류가 아니다)", async () => {
  const calls = stubFetch(() => new Response(null, { status: 204 }));

  await deleteGoal(3);

  assert.equal(calls[0].method, "DELETE");
  assert.ok(calls[0].url.endsWith("/api/goals/3"));
  assert.equal(calls[0].body, undefined);
  assert.equal(calls[0].headers["Content-Type"], undefined);
});

test("수행 시간은 구간을 쿼리로 보낸다", async () => {
  const start = new Date("2026-11-03T00:00:00Z");
  const end = new Date("2026-11-04T00:00:00Z");
  const calls = stubFetch(() =>
    json({
      start: "s",
      end: "e",
      goals: [],
      summary: { active_seconds: 0, top: null },
    }),
  );

  await fetchGoalProgress(start, end);

  const url = new URL(calls[0].url);
  assert.equal(url.pathname, "/api/goals/progress");
  assert.equal(url.searchParams.get("start"), start.toISOString());
  assert.equal(url.searchParams.get("end"), end.toISOString());
});

test("입력 오류의 칸별 목록이 ApiError.fields에 담긴다", async () => {
  stubFetch(() =>
    json(
      {
        error: {
          code: "invalid_request",
          message: "입력을 확인해 주세요.",
          fields: [
            {
              field: "name",
              code: "length",
              message: "이름은 1~50자여야 합니다.",
            },
            { nope: 1 }, // 모양이 틀린 항목은 버린다
          ],
        },
      },
      400,
    ),
  );

  await assert.rejects(createGoal(INPUT), (error: unknown) => {
    assert.ok(error instanceof ApiError);
    assert.equal(error.status, 400);
    assert.deepEqual(error.fields, [
      { field: "name", code: "length", message: "이름은 1~50자여야 합니다." },
    ]);
    return true;
  });
});

test("칸 목록이 없는 오류는 fields가 빈 목록이다", async () => {
  stubFetch(() =>
    json(
      { error: { code: "forbidden", message: "허용되지 않은 출처입니다." } },
      403,
    ),
  );

  await assert.rejects(deleteGoal(1), (error: unknown) => {
    assert.ok(error instanceof ApiError);
    assert.deepEqual(error.fields, []);
    assert.equal(error.code, "forbidden");
    return true;
  });
});

test("추적된 사이트는 GET /api/tracked-sites로 받는다", async () => {
  const sites = [{ browser: "chrome.exe", domain: "youtube.com" }];
  const calls = stubFetch(() => json({ sites }));

  assert.deepEqual(await fetchTrackedSites(), sites);
  assert.equal(calls[0].method, "GET");
  assert.ok(calls[0].url.endsWith("/api/tracked-sites"));
});
