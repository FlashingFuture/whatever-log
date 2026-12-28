import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { test } from "node:test";

import { GOAL, setup, uuid } from "./helpers/syncFixtures.ts";

async function signedIn() {
  const world = setup();
  const token = await world.signIn();
  const goalId = uuid();
  await world.call("PUT", `/goals/${goalId}`, { token, body: GOAL });
  return { ...world, token, goalId };
}

const entry = (goalId: string, day = "2026-11-05") => ({
  goal_id: goalId,
  day,
  minutes: 95,
  target_minutes: 120,
});

test("기기가 종류를 알리면 목록에 나오고, 다시 알리면 마지막 동기화 시각만 바뀐다", async () => {
  const { call, token, clock } = await signedIn();
  const pc = uuid();

  const first = await call("PUT", `/devices/${pc}`, {
    token,
    body: { kind: "windows" },
  });
  assert.equal(first.status, 204);
  clock.now = new Date(clock.now.getTime() + 300_000);
  await call("PUT", `/devices/${pc}`, { token, body: { kind: "windows" } });

  const listed = await call("GET", "/devices", { token });
  assert.equal(listed.status, 200);
  assert.deepEqual(listed.json.devices, [
    {
      device_id: pc,
      kind: "windows",
      name: null,
      first_seen_at: "2026-11-06T03:00:00.000Z",
      last_seen_at: "2026-11-06T03:05:00.000Z",
      reappeared_at: null,
      // 달성 줄을 보낸 적이 없으면 마지막 동기화 시각(옛 앱이 이 칸을 늘 문자열로 읽는다)
      last_sent_at: "2026-11-06T03:05:00.000Z",
      rows: 0,
    },
  ]);
  assert.equal(listed.response.headers.get("Cache-Control"), "no-store");
});

test("달성 줄을 보낸 기기도 목록에 나오고(종류를 모르는 옛 앱), 최근에 동기화한 기기가 먼저다", async () => {
  const { call, token, goalId, clock } = await signedIn();
  const old = uuid();
  const recent = uuid();
  await call("PUT", "/progress", {
    token,
    body: {
      device_id: old,
      entries: [entry(goalId), entry(goalId, "2026-11-04")],
    },
  });
  clock.now = new Date(clock.now.getTime() + 60_000);
  await call("PUT", `/devices/${recent}`, { token, body: { kind: "windows" } });

  const devices = (await call("GET", "/devices", { token })).json.devices;

  assert.deepEqual(
    devices.map((d: Record<string, unknown>) => [
      d.device_id,
      d.kind,
      d.rows,
      d.last_sent_at,
    ]),
    [
      [recent, "windows", 0, "2026-11-06T03:01:00.000Z"],
      [old, null, 2, "2026-11-06T03:00:00.000Z"],
    ],
  );
  // 나중에 종류를 알리면 채워지고, 종류 없이 달성 줄만 보내도 알린 종류는 그대로다
  await call("PUT", `/devices/${old}`, { token, body: { kind: "windows" } });
  await call("PUT", "/progress", {
    token,
    body: { device_id: old, entries: [entry(goalId)] },
  });
  const after = (await call("GET", "/devices", { token })).json.devices;
  assert.deepEqual(
    after.map((d: Record<string, unknown>) => d.kind),
    ["windows", "windows"],
  );
});

test("지운 기기가 다시 동기화하면 이름 없이 '다시 나타남'으로 돌아오고, 다시 지우면 그 표시도 지운다", async () => {
  const { call, token, goalId, clock } = await signedIn();
  const pc = uuid();
  await call("PUT", `/devices/${pc}`, { token, body: { kind: "windows" } });
  await call("PATCH", `/devices/${pc}`, { token, body: { name: "회사 PC" } });
  await call("PUT", "/progress", {
    token,
    body: { device_id: pc, entries: [entry(goalId)] },
  });

  assert.equal((await call("DELETE", `/devices/${pc}`, { token })).status, 204);
  assert.deepEqual((await call("GET", "/devices", { token })).json.devices, []);

  clock.now = new Date(clock.now.getTime() + 600_000);
  await call("PUT", `/devices/${pc}`, { token, body: { kind: "windows" } });
  const [back] = (await call("GET", "/devices", { token })).json.devices;
  assert.equal(back.reappeared_at, "2026-11-06T03:10:00.000Z");
  assert.equal(back.name, null); // 지울 때 이름도 지웠다
  assert.equal(back.rows, 0); // 지운 달성 줄은 돌아오지 않는다(그 기기가 다시 보낸다)
  assert.equal(back.first_seen_at, "2026-11-06T03:00:00.000Z");

  // 한 번 더 알려도 다시 나타난 시각은 그대로다
  clock.now = new Date(clock.now.getTime() + 300_000);
  await call("PUT", `/devices/${pc}`, { token, body: { kind: "windows" } });
  assert.equal(
    (await call("GET", "/devices", { token })).json.devices[0].reappeared_at,
    "2026-11-06T03:10:00.000Z",
  );

  await call("DELETE", `/devices/${pc}`, { token });
  await call("PUT", "/progress", {
    token,
    body: { device_id: pc, entries: [entry(goalId)] },
  });
  const [again] = (await call("GET", "/devices", { token })).json.devices;
  assert.equal(again.reappeared_at, "2026-11-06T03:15:00.000Z"); // 달성 줄을 보내도 다시 나타난다
});

test("기기 이름을 붙이고 바꾸고 지운다 — 목표 이름과 같은 규칙(30자까지)으로 받는다", async () => {
  const { call, token } = await signedIn();
  const pc = uuid();
  await call("PUT", `/devices/${pc}`, { token, body: { kind: "windows" } });

  const named = await call("PATCH", `/devices/${pc}`, {
    token,
    body: { name: "집 데스크톱" },
  });
  assert.equal(named.status, 200);
  assert.equal(named.json.device.name, "집 데스크톱");
  assert.equal(named.json.device.device_id, pc);

  for (const bad of [
    "",
    " 앞 공백",
    "줄\n바꿈",
    "가".repeat(31),
    "e\u0301", // NFC가 아니다
    42,
  ]) {
    const refused = await call("PATCH", `/devices/${pc}`, {
      token,
      body: { name: bad },
    });
    assert.equal(refused.status, 400, String(bad));
  }
  assert.equal(
    (
      await call("PATCH", `/devices/${pc}`, {
        token,
        body: { name: "가".repeat(30) },
      })
    ).status,
    200,
  );
  const cleared = await call("PATCH", `/devices/${pc}`, {
    token,
    body: { name: null },
  });
  assert.equal(cleared.json.device.name, null);
  assert.equal(
    (await call("PATCH", `/devices/${pc}`, { token, body: {} })).status,
    400,
  );
  assert.equal(
    (
      await call("PATCH", `/devices/${pc}`, {
        token,
        body: { name: "a", kind: "windows" },
      })
    ).status,
    400,
  );
});

test("없거나 지운 기기, 다른 사용자의 기기는 이름을 바꿀 수 없다", async () => {
  const { call, token, signIn } = await signedIn();
  const pc = uuid();
  await call("PUT", `/devices/${pc}`, { token, body: { kind: "windows" } });
  const other = await signIn("sub-o", "o@example.com");

  const theirs = await call("PATCH", `/devices/${pc}`, {
    token: other,
    body: { name: "남의 PC" },
  });
  assert.equal(theirs.status, 404);
  assert.equal(
    (
      await call("PATCH", `/devices/${uuid()}`, {
        token,
        body: { name: "없는 PC" },
      })
    ).status,
    404,
  );
  await call("DELETE", `/devices/${pc}`, { token });
  assert.equal(
    (
      await call("PATCH", `/devices/${pc}`, {
        token,
        body: { name: "지운 PC" },
      })
    ).status,
    404,
  );
  assert.deepEqual(
    (await call("GET", "/devices", { token: other })).json.devices,
    [],
  );
});

test("기기 종류는 소문자·숫자·-의 1~20자만 받는다(모르는 종류도 받는다)", async () => {
  const { call, token } = await signedIn();
  for (const kind of ["windows", "android", "new-kind-2"]) {
    assert.equal(
      (await call("PUT", `/devices/${uuid()}`, { token, body: { kind } }))
        .status,
      204,
      kind,
    );
  }
  for (const body of [
    { kind: "Windows" },
    { kind: "" },
    { kind: "a".repeat(21) },
    { kind: "win dows" },
    { kind: null },
    {},
    { kind: "windows", name: "PC" },
  ]) {
    assert.equal(
      (await call("PUT", `/devices/${uuid()}`, { token, body })).status,
      400,
      JSON.stringify(body),
    );
  }
  assert.equal(
    (await call("PUT", "/devices/not-a-uuid", { token, body: { kind: "a" } }))
      .status,
    404,
  );
});

test("기기는 10대까지 — 알리기와 달성 줄 모두 같은 자리를 세고, 지우면 자리가 난다", async () => {
  const { call, token, goalId } = await signedIn();
  const devices = Array.from({ length: 10 }, () => uuid());
  for (const [index, device] of devices.entries()) {
    const sent =
      index % 2 === 0
        ? await call("PUT", `/devices/${device}`, {
            token,
            body: { kind: "windows" },
          })
        : await call("PUT", "/progress", {
            token,
            body: { device_id: device, entries: [entry(goalId)] },
          });
    assert.ok(sent.status === 200 || sent.status === 204);
  }

  const eleventh = await call("PUT", `/devices/${uuid()}`, {
    token,
    body: { kind: "windows" },
  });
  assert.equal(eleventh.status, 409);
  assert.equal(eleventh.json.error.code, "too_many_devices");
  const viaProgress = await call("PUT", "/progress", {
    token,
    body: { device_id: uuid(), entries: [entry(goalId)] },
  });
  assert.equal(viaProgress.json.error.code, "too_many_devices");
  // 이미 있는 기기는 계속 알린다
  assert.equal(
    (
      await call("PUT", `/devices/${devices[0]}`, {
        token,
        body: { kind: "windows" },
      })
    ).status,
    204,
  );

  await call("DELETE", `/devices/${devices[1]}`, { token });
  assert.equal(
    (
      await call("PUT", `/devices/${uuid()}`, {
        token,
        body: { kind: "windows" },
      })
    ).status,
    204,
  );
  // 자리가 다시 찼으니 지운 기기도 돌아오지 못한다
  const deleted = await call("PUT", `/devices/${devices[1]}`, {
    token,
    body: { kind: "windows" },
  });
  assert.equal(deleted.status, 409);
});

test("자리 확인과 쓰기가 한 문장이라, 확인한 뒤 다른 기기가 마지막 자리를 차지해도 넘지 않는다", async () => {
  const { call, token, deps, sqlite } = await signedIn();
  for (let n = 0; n < 9; n += 1) {
    await call("PUT", `/devices/${uuid()}`, {
      token,
      body: { kind: "windows" },
    });
  }
  const real = deps.db;
  let inserts = 0;
  deps.db = {
    prepare(sql: string) {
      if (sql.startsWith("INSERT INTO devices") && inserts++ === 0) {
        // 이 요청이 "있는 기기인가"를 본 뒤, 다른 새 기기가 마지막 자리를 먼저 차지한 상황
        sqlite.exec(
          `INSERT INTO devices (user_id, id, first_seen_at, last_seen_at) SELECT user_id, '${uuid()}', 't', 't' FROM devices LIMIT 1`,
        );
      }
      return real.prepare(sql);
    },
    batch: (statements) => real.batch(statements),
  };

  const late = await call("PUT", `/devices/${uuid()}`, {
    token,
    body: { kind: "windows" },
  });

  // 다시 시도해도 자리는 그대로 차 있으니 정해진 횟수만 해 보고 거절한다
  assert.equal(late.status, 409);
  assert.equal(inserts, 3);
  const { n } = sqlite
    .prepare("SELECT COUNT(*) AS n FROM devices WHERE deleted_at IS NULL")
    .get() as { n: number };
  assert.equal(n, 10);
});

test("같은 새 기기의 두 요청이 겹쳐 다른 쪽이 마지막 자리에 이 기기를 먼저 넣었으면, 자리가 없다고 거절하지 않는다", async () => {
  const { call, token, deps, sqlite } = await signedIn();
  for (let n = 0; n < 9; n += 1) {
    await call("PUT", `/devices/${uuid()}`, {
      token,
      body: { kind: "windows" },
    });
  }
  const pc = uuid();
  const real = deps.db;
  deps.db = {
    prepare(sql: string) {
      if (sql.startsWith("INSERT INTO devices")) {
        // 이 요청이 "있는 기기인가"를 본 뒤, 같은 기기의 다른 요청(달성 줄 쓰기 등)이 마지막 자리에 이 기기를 먼저 넣은 상황
        sqlite.exec(
          `INSERT INTO devices (user_id, id, first_seen_at, last_seen_at) SELECT user_id, '${pc}', 't', 't' FROM devices LIMIT 1`,
        );
      }
      return real.prepare(sql);
    },
    batch: (statements) => real.batch(statements),
  };

  const same = await call("PUT", `/devices/${pc}`, {
    token,
    body: { kind: "windows" },
  });

  assert.equal(same.status, 204);
  const { n } = sqlite
    .prepare("SELECT COUNT(*) AS n FROM devices WHERE deleted_at IS NULL")
    .get() as { n: number };
  assert.equal(n, 10);
});

test("넣지 못한 뒤 그사이 자리가 나면 다시 시도해 넣는다(겹친 요청 때문에 곧바로 자리가 없다고 하지 않는다)", async () => {
  const { call, token, deps, sqlite } = await signedIn();
  for (let n = 0; n < 9; n += 1) {
    await call("PUT", `/devices/${uuid()}`, {
      token,
      body: { kind: "windows" },
    });
  }
  const other = uuid();
  let inserts = 0;
  let refreshes = 0;
  const real = deps.db;
  deps.db = {
    prepare(sql: string) {
      if (sql.startsWith("INSERT INTO devices") && inserts++ === 0) {
        // 이 요청이 "있는 기기인가"를 본 뒤 다른 새 기기가 마지막 자리를 차지했다
        sqlite.exec(
          `INSERT INTO devices (user_id, id, first_seen_at, last_seen_at) SELECT user_id, '${other}', 't', 't' FROM devices LIMIT 1`,
        );
      }
      if (
        sql.startsWith("UPDATE devices SET last_seen_at") &&
        refreshes++ === 1
      ) {
        // 그리고 다시 보기 전에 그 기기를 지워 자리가 났다
        sqlite.exec(
          `UPDATE devices SET deleted_at = 't' WHERE id = '${other}'`,
        );
      }
      return real.prepare(sql);
    },
    batch: (statements) => real.batch(statements),
  };

  const late = await call("PUT", `/devices/${uuid()}`, {
    token,
    body: { kind: "windows" },
  });

  assert.equal(late.status, 204);
  assert.equal(inserts, 2);
});

test("지운 기기 줄은 사용자마다 최근 20개만 남긴다(지우기를 되풀이해도 끝없이 쌓이지 않는다)", async () => {
  const { call, token, sqlite, clock } = await signedIn();
  const ids: string[] = [];
  for (let n = 0; n < 25; n += 1) {
    clock.now = new Date(clock.now.getTime() + 60_000);
    const id = uuid();
    ids.push(id);
    await call("PUT", `/devices/${id}`, { token, body: { kind: "windows" } });
    await call("DELETE", `/devices/${id}`, { token });
  }

  const { n } = sqlite
    .prepare("SELECT COUNT(*) AS n FROM devices WHERE deleted_at IS NOT NULL")
    .get() as { n: number };
  assert.equal(n, 20);
  // 오래 전에 지운 기기부터 지운다
  const gone = sqlite
    .prepare("SELECT COUNT(*) AS n FROM devices WHERE id IN (?, ?, ?, ?, ?)")
    .get(...ids.slice(0, 5)) as { n: number };
  assert.equal(gone.n, 0);
  // 남은 기기는 다시 동기화하면 여전히 "다시 나타남"으로 돌아온다
  await call("PUT", `/devices/${ids[24]}`, {
    token,
    body: { kind: "windows" },
  });
  const list = await call("GET", "/devices", { token });
  assert.notEqual(list.json.devices[0].reappeared_at, null);
});

test("그사이 지운 기기의 달성 줄은 받지 않는다", async () => {
  const { call, token, goalId, deps, sqlite } = await signedIn();
  const pc = uuid();
  await call("PUT", `/devices/${pc}`, { token, body: { kind: "windows" } });
  const real = deps.db;
  deps.db = {
    prepare: (sql: string) => real.prepare(sql),
    async batch(statements) {
      // 기기를 알린 뒤 줄을 쓰기 전에 다른 PC에서 이 기기를 지웠다
      sqlite.exec("UPDATE devices SET deleted_at = 't'");
      return real.batch(statements);
    },
  };

  const put = await call("PUT", "/progress", {
    token,
    body: { device_id: pc, entries: [entry(goalId)] },
  });

  // 있는 목표를 "없는 목표"(ignored_goal_ids)로 알리지 않고, 기기가 지워졌다고 거절한다(다시 보내면 다시 나타나며 받는다).
  assert.equal(put.status, 409);
  assert.equal(put.json.error.code, "device_deleted");
  const { n } = sqlite.prepare("SELECT COUNT(*) AS n FROM progress").get() as {
    n: number;
  };
  assert.equal(n, 0);
});

test("기기 주소는 토큰이 있어야 하고, 목록은 GET만·기기 하나는 PUT·PATCH·DELETE만 받는다", async () => {
  const { call } = setup();

  assert.equal((await call("GET", "/devices")).status, 401);
  const wrongList = await call("POST", "/devices");
  assert.equal(wrongList.status, 405);
  assert.equal(wrongList.response.headers.get("Allow"), "GET");
  const wrongOne = await call("GET", `/devices/${uuid()}`);
  assert.equal(wrongOne.status, 405);
  assert.equal(wrongOne.response.headers.get("Allow"), "PUT, PATCH, DELETE");
});

test("계정을 지우면 기기도 지운다", async () => {
  const { call, token, sqlite } = await signedIn();
  await call("PUT", `/devices/${uuid()}`, { token, body: { kind: "windows" } });

  assert.equal((await call("DELETE", "/account", { token })).status, 204);

  const { n } = sqlite.prepare("SELECT COUNT(*) AS n FROM devices").get() as {
    n: number;
  };
  assert.equal(n, 0);
});

test("마이그레이션은 지금까지 달성 줄을 보낸 기기를 옮긴다(종류·이름 없이)", () => {
  const folder = new URL("../migrations/", import.meta.url);
  const files = readdirSync(folder)
    .filter((file) => file.endsWith(".sql"))
    .sort();
  const sqlite = new DatabaseSync(":memory:");
  const apply = (file: string) =>
    sqlite.exec(readFileSync(new URL(file, folder), "utf-8"));
  for (const file of files.filter((file) => file < "0008")) apply(file);
  sqlite.exec(`
    INSERT INTO users (id, google_sub, email, created_at, updated_at) VALUES (1, 's', 'a@example.com', 't', 't');
    INSERT INTO goals (user_id, id, name, name_key, daily_target_minutes, weekdays, revision, created_at, updated_at)
      VALUES (1, 'g', '공부', '공부', 60, 1, 1, 't', 't');
    INSERT INTO progress (user_id, goal_id, device_id, day, minutes, target_minutes, updated_at) VALUES
      (1, 'g', 'd1', '2026-11-01', 1, 60, '2026-11-01T00:00:00Z'),
      (1, 'g', 'd1', '2026-11-02', 1, 60, '2026-11-02T00:00:00Z'),
      (1, 'g', 'd2', '2026-11-02', 1, 60, '2026-11-03T00:00:00Z');
  `);

  for (const file of files.filter((file) => file >= "0008")) apply(file);

  assert.deepEqual(
    sqlite
      .prepare(
        "SELECT id, kind, name, first_seen_at, last_seen_at, deleted_at FROM devices ORDER BY id",
      )
      .all()
      .map((row) => ({ ...row })),
    [
      {
        id: "d1",
        kind: null,
        name: null,
        first_seen_at: "2026-11-01T00:00:00Z",
        last_seen_at: "2026-11-02T00:00:00Z",
        deleted_at: null,
      },
      {
        id: "d2",
        kind: null,
        name: null,
        first_seen_at: "2026-11-03T00:00:00Z",
        last_seen_at: "2026-11-03T00:00:00Z",
        deleted_at: null,
      },
    ],
  );
});
