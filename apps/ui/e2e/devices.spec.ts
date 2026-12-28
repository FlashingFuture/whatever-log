// 햄버거 메뉴의 "기기 관리" 창을 실제 브라우저로 확인한다 — 기기를 알아보기(이 기기·종류·이름·마지막 동기화·다시 나타남), 이름 붙이기,
// 지우기(확인 장면), 실패와 다시 시도. 모양이 아니라 사용자가 하는 일과 hub에 보내는 요청을 본다(모양은 모음 화면의 dialog-devices).

import { expect, type Page, test } from "@playwright/test";

import type { DeviceRow } from "../src/api/types.ts";
import { defaultState, type HubState, installFakeHub } from "./fakeHub.ts";

const NOW = new Date("2026-12-08T12:00:00+09:00");
const EMAIL = "me@example.com";
const MINE = "3f2a9c10-0000-4000-8000-000000000001";
const LAPTOP = "8b51e07d-0000-4000-8000-000000000002";
const BACK = "c4d9e2aa-0000-4000-8000-000000000003";
const PHONE = "e7f01b33-0000-4000-8000-000000000004";

function device(id: string, over: Partial<DeviceRow> = {}): DeviceRow {
  return {
    device_id: id,
    kind: "windows",
    name: null,
    first_seen_at: "2026-11-01T00:00:00.000Z",
    last_seen_at: "2026-12-08T02:55:00.000Z",
    reappeared_at: null,
    last_sent_at: "2026-12-08T02:55:00.000Z",
    rows: 4,
    is_this_device: false,
    ...over,
  };
}

function signedIn(): HubState {
  const state = defaultState();
  state.account = {
    signedIn: true,
    email: EMAIL,
    login: "idle",
    syncEnabled: true,
  };
  state.devices = [
    device(LAPTOP, {
      name: "회사 노트북",
      last_seen_at: "2026-12-08T01:00:00.000Z",
    }),
    device(BACK, {
      last_seen_at: "2026-12-08T00:00:00.000Z",
      reappeared_at: "2026-12-08T00:00:00.000Z",
      rows: 0,
    }),
    device(MINE, {
      is_this_device: true,
      last_seen_at: "2026-12-07T00:00:00.000Z",
    }),
    device(PHONE, {
      kind: "android",
      last_seen_at: "2026-12-01T00:00:00.000Z",
    }),
  ];
  return state;
}

async function open(page: Page, state: HubState) {
  await page.clock.install({ time: NOW });
  const hub = await installFakeHub(page, state);
  await page.goto("/");
  await expect(page.getByRole("link", { name: /^Code\.exe / })).toBeVisible();
  return hub;
}

/** 메뉴의 "기기 관리"로 창을 연다. */
async function openDevices(page: Page) {
  await page.getByRole("button", { name: "메뉴" }).click();
  await page
    .getByRole("dialog", { name: "메뉴" })
    .getByRole("button", { name: "기기 관리", exact: true })
    .click();
  const dialog = page.getByRole("dialog", { name: "기기 관리" });
  await expect(dialog.getByRole("list")).toBeVisible();
  return dialog;
}

test("기기 관리는 로그인했을 때만 메뉴에 있다", async ({ page }) => {
  await open(page, defaultState());

  await page.getByRole("button", { name: "메뉴" }).click();

  const menu = page.getByRole("dialog", { name: "메뉴" });
  await expect(menu.getByRole("button", { name: "로그인" })).toBeVisible();
  await expect(menu.getByRole("button", { name: "기기 관리" })).toHaveCount(0);
});

test("이 기기가 맨 위이고, 기기마다 이름·종류·마지막 동기화·기록 수를 보이며, 다시 나타난 기기는 그렇다고 알린다", async ({
  page,
}) => {
  await open(page, signedIn());

  const dialog = await openDevices(page);

  const rows = dialog.getByRole("listitem");
  await expect(rows).toHaveCount(4);
  await expect(rows.nth(0)).toContainText("Windows PC 3f2a9c");
  await expect(rows.nth(0)).toContainText("이 기기");
  await expect(rows.nth(0)).toContainText(
    "Windows PC · 1일 전 동기화 · 기록 4줄",
  );
  // 이 기기는 지울 수 없다(에이전트가 곧 다시 알린다)
  await expect(rows.nth(0).getByRole("button", { name: /지우기/ })).toHaveCount(
    0,
  );
  await expect(rows.nth(0)).toContainText("지울 수 없어요");
  await expect(rows.nth(1)).toContainText("회사 노트북");
  await expect(rows.nth(2)).toContainText("Windows PC c4d9e2");
  await expect(rows.nth(2)).toContainText("지운 뒤 다시 나타났어요(3시간 전)");
  // 이 화면이 모르는 종류(새 앱이 먼저 보낸 값)는 기본 표시로 보인다
  await expect(rows.nth(3)).toContainText("기기 e7f01b");
  await expect(rows.nth(3)).toContainText("기기 · 7일 전 동기화");
});

test("이름을 붙이면 목록에 그 이름으로 보이고, 비워서 저장하면 이름을 지운다", async ({
  page,
}) => {
  const hub = await open(page, signedIn());
  const dialog = await openDevices(page);

  await dialog
    .getByRole("button", { name: "Windows PC 3f2a9c 이름 바꾸기" })
    .click();
  const input = dialog.getByLabel("기기 이름");
  await expect(input).toBeFocused();
  await input.fill("  집 데스크톱  ");
  await dialog.getByRole("button", { name: "저장" }).click();

  await expect(dialog.getByRole("listitem").nth(0)).toContainText(
    "집 데스크톱",
  );
  // 목록으로 돌아오면 누른 자리(그 기기의 이름 바꾸기)에 포커스가 있다
  await expect(
    dialog.getByRole("button", { name: "집 데스크톱 이름 바꾸기" }),
  ).toBeFocused();
  expect(hub.requests).toContain(`PUT /api/devices/${MINE}/name`);
  // 앞뒤 공백은 다듬어 보내고, 목록을 받았을 때의 로그인을 함께 보낸다
  expect(hub.bodies.at(-1)).toEqual({
    name: "집 데스크톱",
    email: EMAIL,
    session: "session-1",
  });

  await dialog.getByRole("button", { name: "집 데스크톱 이름 바꾸기" }).click();
  await dialog.getByLabel("기기 이름").fill("");
  await dialog.getByRole("button", { name: "저장" }).click();

  await expect(dialog.getByRole("listitem").nth(0)).toContainText(
    "Windows PC 3f2a9c",
  );
  expect(hub.bodies.at(-1)).toMatchObject({ name: null });
});

test("이름 바꾸기에서 취소하면 저장하지 않고 목록으로 돌아온다", async ({
  page,
}) => {
  const hub = await open(page, signedIn());
  const dialog = await openDevices(page);

  await dialog.getByRole("button", { name: "회사 노트북 이름 바꾸기" }).click();
  await dialog.getByLabel("기기 이름").fill("다른 이름");
  await dialog.getByRole("button", { name: "취소" }).click();

  await expect(dialog.getByRole("listitem").nth(1)).toContainText(
    "회사 노트북",
  );
  await expect(
    dialog.getByRole("button", { name: "회사 노트북 이름 바꾸기" }),
  ).toBeFocused();
  expect(hub.requests.filter((r) => r.startsWith("PUT /api/devices"))).toEqual(
    [],
  );
});

test("그새 지워진 기기의 이름을 바꾸면 사유를 폼에 보이고 입력은 그대로 둔다", async ({
  page,
}) => {
  const hub = await open(page, signedIn());
  const dialog = await openDevices(page);
  await dialog.getByRole("button", { name: "회사 노트북 이름 바꾸기" }).click();
  hub.state.devices = hub.state.devices?.filter((d) => d.device_id !== LAPTOP);

  await dialog.getByLabel("기기 이름").fill("새 이름");
  await dialog.getByRole("button", { name: "저장" }).click();

  await expect(dialog.getByRole("alert")).toContainText("그새 지워졌어요");
  await expect(dialog.getByLabel("기기 이름")).toHaveValue("새 이름");
  await expect(dialog.getByRole("button", { name: "저장" })).toBeEnabled();
});

test("지우기는 확인 장면을 거치고, 취소하면 그 단추로, 지우면 목록에서 빠진다", async ({
  page,
}) => {
  const hub = await open(page, signedIn());
  const dialog = await openDevices(page);

  await dialog.getByRole("button", { name: "회사 노트북 지우기" }).click();
  await expect(
    dialog.getByText('"회사 노트북" 기기를 지울까요?'),
  ).toBeVisible();
  await expect(dialog.getByText(/기록 4줄과 이름이 지워져요/)).toBeVisible();
  await dialog.getByRole("button", { name: "취소" }).click();
  await expect(
    dialog.getByRole("button", { name: "회사 노트북 지우기" }),
  ).toBeFocused();
  expect(hub.requests.filter((r) => r.startsWith("DELETE"))).toEqual([]);

  await dialog.getByRole("button", { name: "회사 노트북 지우기" }).click();
  await dialog.getByRole("button", { name: "지우기", exact: true }).click();

  await expect(dialog.getByRole("listitem")).toHaveCount(3);
  await expect(dialog).not.toContainText("회사 노트북");
  expect(hub.requests).toContain(`DELETE /api/devices/${LAPTOP}`);
});

/** 요청 하나를 붙잡아 두었다가 풀어 주는 짝. */
function holdable(): { held: Promise<void>; release: () => void } {
  let release: () => void = () => {};
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  return { held, release };
}

/** 응답이 도착한 뒤 화면의 코드가 그 응답을 처리할 틈을 준다(시계를 고정해 두어 타이머 대신 메시지로 몇 번 양보한다). */
async function settle(page: Page) {
  for (let i = 0; i < 5; i++) {
    await page.evaluate(
      () =>
        new Promise<void>((resolve) => {
          const channel = new MessageChannel();
          channel.port1.onmessage = () => resolve();
          channel.port2.postMessage(0);
        }),
    );
  }
}

test("지우는 중에 목록으로 돌아가 다른 기기의 이름을 고치면, 지우기가 끝나도 그 입력을 덮지 않는다", async ({
  page,
}) => {
  const hub = await open(page, signedIn());
  const dialog = await openDevices(page);
  // 지우기는 주소에 로그인(email·session)을 쿼리로 붙인다 — 경로로 고른다.
  const deleting = holdable();
  await page.route(
    (url) => url.pathname === `/api/devices/${LAPTOP}`,
    async (route) => {
      if (route.request().method() === "DELETE") {
        await deleting.held;
      }
      await route.fallback();
    },
  );

  await dialog.getByRole("button", { name: "회사 노트북 지우기" }).click();
  await dialog.getByRole("button", { name: "지우기", exact: true }).click();
  await dialog.getByRole("button", { name: "취소" }).click();
  await dialog
    .getByRole("button", { name: "Windows PC c4d9e2 이름 바꾸기" })
    .click();
  await dialog.getByLabel("기기 이름").fill("아직 저장 안 함");

  const finished = page.waitForEvent(
    "requestfinished",
    (request) => request.method() === "DELETE",
  );
  deleting.release();
  await finished;
  await settle(page);

  await expect(
    dialog.getByRole("heading", { name: "기기 이름" }),
  ).toBeVisible();
  await expect(dialog.getByLabel("기기 이름")).toHaveValue("아직 저장 안 함");
  // 지우기는 끝났다 — 목록으로 돌아가면 빠져 있다.
  expect(hub.state.devices?.map((d) => d.device_id)).not.toContain(LAPTOP);
  await dialog.getByRole("button", { name: "취소" }).click();
  await expect(dialog.getByRole("listitem")).toHaveCount(3);
  await expect(dialog).not.toContainText("회사 노트북");
});

test("이름을 저장하는 중에 취소하고 다른 기기의 이름을 고치면, 저장이 끝나도 그 입력을 덮지 않는다", async ({
  page,
}) => {
  const hub = await open(page, signedIn());
  const dialog = await openDevices(page);
  const saving = holdable();
  await page.route(
    (url) => url.pathname === `/api/devices/${LAPTOP}/name`,
    async (route) => {
      await saving.held;
      await route.fallback();
    },
  );

  await dialog.getByRole("button", { name: "회사 노트북 이름 바꾸기" }).click();
  await dialog.getByLabel("기기 이름").fill("집 노트북");
  await dialog.getByRole("button", { name: "저장" }).click();
  await dialog.getByRole("button", { name: "취소" }).click();
  await dialog
    .getByRole("button", { name: "Windows PC c4d9e2 이름 바꾸기" })
    .click();
  await dialog.getByLabel("기기 이름").fill("아직 저장 안 함");

  const finished = page.waitForEvent(
    "requestfinished",
    (request) => request.method() === "PUT",
  );
  saving.release();
  await finished;
  await settle(page);

  await expect(dialog.getByLabel("기기 이름")).toHaveValue("아직 저장 안 함");
  // 저장은 끝났다 — 목록으로 돌아가면 새 이름으로 보인다.
  expect(hub.state.devices?.find((d) => d.device_id === LAPTOP)?.name).toBe(
    "집 노트북",
  );
  await dialog.getByRole("button", { name: "취소" }).click();
  await expect(dialog).toContainText("집 노트북");
});

test("닫았다 다시 연 뒤 앞서 연 목록 요청이 늦게 와도, 그사이 연 이름 바꾸기를 덮지 않는다", async ({
  page,
}) => {
  await open(page, signedIn());
  // 처음 연 창의 목록 요청만 붙잡는다.
  const first = holdable();
  let listRequests = 0;
  await page.route(
    (url) => url.pathname === "/api/devices",
    async (route) => {
      if (route.request().method() === "GET" && ++listRequests === 1) {
        await first.held;
      }
      await route.fallback();
    },
  );

  await page.getByRole("button", { name: "메뉴" }).click();
  await page
    .getByRole("dialog", { name: "메뉴" })
    .getByRole("button", { name: "기기 관리", exact: true })
    .click();
  const dialog = page.getByRole("dialog", { name: "기기 관리" });
  await expect(dialog.getByText(/불러오는 중/)).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();

  const reopened = await openDevices(page);
  await reopened
    .getByRole("button", { name: "회사 노트북 이름 바꾸기" })
    .click();
  await reopened.getByLabel("기기 이름").fill("아직 저장 안 함");

  const late = page.waitForEvent(
    "requestfinished",
    (request) =>
      request.method() === "GET" && request.url().endsWith("/api/devices"),
  );
  first.release();
  await late;
  await settle(page);

  await expect(
    reopened.getByRole("heading", { name: "기기 이름" }),
  ).toBeVisible();
  await expect(reopened.getByLabel("기기 이름")).toHaveValue("아직 저장 안 함");
});

test("목록을 받지 못하면 사유와 다시 시도를 보이고, 다시 시도하면 불러오는 중을 거쳐 목록을 보인다", async ({
  page,
}) => {
  const state = signedIn();
  state.devicesUnreachable = true;
  const hub = await open(page, state);

  await page.getByRole("button", { name: "메뉴" }).click();
  await page
    .getByRole("dialog", { name: "메뉴" })
    .getByRole("button", { name: "기기 관리", exact: true })
    .click();
  const dialog = page.getByRole("dialog", { name: "기기 관리" });
  await expect(dialog.getByText(/서버에 연결하지 못했습니다/)).toBeVisible();

  hub.state.devicesUnreachable = false;
  // 응답을 붙잡아 두고 누르면 바로 "불러오는 중"으로 바뀌는지 본다(전에는 응답이 올 때까지 화면이 그대로였다)
  let release: () => void = () => {};
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route("http://127.0.0.1:8787/api/devices", async (route) => {
    await held;
    await route.fallback();
  });
  await dialog.getByRole("button", { name: "다시 시도" }).click();
  await expect(dialog.getByText(/불러오는 중/)).toBeVisible();
  release();

  await expect(dialog.getByRole("listitem")).toHaveCount(4);
});
