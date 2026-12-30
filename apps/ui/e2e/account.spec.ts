// 햄버거 메뉴(☰)와 계정 관리 화면의 계정 일을 실제 브라우저로 확인한다 — 로그인·취소·로그인 직후의 동기화 선택·목표 동기화·계정 관리·계정 삭제·로그아웃.
// 모양이 아니라 사용자가 하는 일과 hub에 보내는 요청을 본다.

import { expect, type Page, test } from "@playwright/test";

import {
  defaultState,
  failUntilRecovered,
  type HubState,
  installFakeHub,
  setVisibility,
} from "./fakeHub.ts";

const NOW = new Date("2026-12-08T12:00:00+09:00");
const EMAIL = "me@example.com";
// 로그인하는 동안 hub에 결과를 묻는 간격(accountStore의 기본값).
const LOGIN_POLL_MS = 1_000;

async function open(page: Page, state: HubState = defaultState()) {
  await page.clock.install({ time: NOW });
  const hub = await installFakeHub(page, state);
  await page.goto("/");
  await expect(page.getByRole("link", { name: /^Code\.exe / })).toBeVisible();
  return hub;
}

/** 햄버거 메뉴를 연다. */
async function openMenu(page: Page) {
  await page.getByRole("button", { name: "메뉴" }).click();
  return page.getByRole("dialog", { name: "메뉴" });
}

/** 메뉴를 열어 항목을 누른다. */
async function choose(page: Page, item: string) {
  const menu = await openMenu(page);
  await menu.getByRole("button", { name: item, exact: true }).click();
}

/** 메뉴의 "계정 관리"로 계정 관리 화면을 연다. */
async function openAccountPage(page: Page) {
  const menu = await openMenu(page);
  await menu.getByRole("link", { name: "계정 관리" }).click();
  await expect(
    page.getByRole("heading", { name: "계정", level: 1 }),
  ).toBeVisible();
}

function signedIn(): HubState {
  const state = defaultState();
  state.account = {
    signedIn: true,
    email: EMAIL,
    login: "idle",
    syncEnabled: true,
  };
  return state;
}

test.describe("로그인", () => {
  test("로그인을 시작하면 브라우저에서 마쳐 달라고 알리고, 취소하면 처음으로 돌아간다", async ({
    page,
  }) => {
    const hub = await open(page);

    await choose(page, "로그인");
    const popup = page.getByRole("dialog", { name: "로그인" });
    // 로그인 전에 무엇이 서버로 가는지 먼저 알린다.
    await expect(popup.getByText(/목표 달성률/)).toBeVisible();
    await popup
      .getByRole("button", { name: "Google 계정으로 계속하기" })
      .click();

    await expect(
      popup.getByText("브라우저에서 로그인을 마쳐 주세요."),
    ).toBeVisible();
    expect(hub.requests).toContain("POST /api/account/login");
    expect(hub.bodies.at(-1)).toEqual({ provider: "google" });

    // 팝업을 닫아도 메뉴가 로그인 중이라고 알리고, 누르면 같은 안내(취소)로 돌아간다.
    await page.keyboard.press("Escape");
    await choose(page, "로그인 중…");
    await popup.getByRole("button", { name: "취소" }).click();

    await expect(
      popup.getByRole("button", { name: "Google 계정으로 계속하기" }),
    ).toBeVisible();
    expect(hub.requests).toContain("DELETE /api/account/login");
  });

  test("브라우저에서 로그인을 마치면 어떤 목표를 서버에 넘길지 묻는 창이 열리고, 메뉴에 계정 관리가 보인다", async ({
    page,
  }) => {
    const hub = await open(page);
    await choose(page, "로그인");
    const popup = page.getByRole("dialog", { name: "로그인" });
    await popup
      .getByRole("button", { name: "Google 계정으로 계속하기" })
      .click();
    await expect(
      popup.getByText("브라우저에서 로그인을 마쳐 주세요."),
    ).toBeVisible();

    hub.state.account = {
      signedIn: true,
      email: EMAIL,
      login: "idle",
      syncEnabled: false,
    };
    await page.clock.runFor(LOGIN_POLL_MS);

    // 로그인 팝업은 닫히고 동기화 선택 창이 열린다.
    await expect(popup).toHaveCount(0);
    const dialog = page.getByRole("dialog", { name: "목표 동기화" });
    await expect(dialog.getByText("공부")).toBeVisible();
    await dialog.getByRole("button", { name: "동기화 시작" }).click();

    expect(hub.requests).toContain("POST /api/sync/apply");
    await expect
      .poll(() => hub.bodies.at(-1))
      .toMatchObject({ accepted: ["upload:1"], email: EMAIL });
    await page.keyboard.press("Escape"); // 결과를 알린 창을 닫는다
    await expect(dialog).toHaveCount(0);
    await expect(
      (await openMenu(page)).getByRole("link", { name: "계정 관리" }),
    ).toBeVisible();
  });

  test("로그인 중에 메뉴가 다시 그려져도 포커스는 보던 줄에 남는다", async ({
    page,
  }) => {
    const hub = await open(page);
    await choose(page, "로그인");
    const popup = page.getByRole("dialog", { name: "로그인" });
    await popup
      .getByRole("button", { name: "Google 계정으로 계속하기" })
      .click();
    await expect(
      popup.getByText("브라우저에서 로그인을 마쳐 주세요."),
    ).toBeVisible();
    await page.keyboard.press("Escape");

    const menu = await openMenu(page);
    const report = menu.getByRole("link", { name: "보고서", exact: true });
    await report.focus();
    const polls = hub.requests.filter((r) => r === "GET /api/account").length;
    await page.clock.runFor(LOGIN_POLL_MS * 2);

    // 로그인 중에는 상태를 다시 읽어 메뉴를 다시 그린다 — 그래도 포커스는 첫 줄(로그인 중…)로 가지 않는다.
    await expect
      .poll(() => hub.requests.filter((r) => r === "GET /api/account").length)
      .toBeGreaterThan(polls);
    await expect(report).toBeFocused();
  });

  test("메뉴를 연 채로 로그인이 끝나면 메뉴가 그 자리에서 로그인 후로 바뀐다", async ({
    page,
  }) => {
    const hub = await open(page);
    const menu = await openMenu(page);
    await expect(menu.getByRole("button", { name: "로그인" })).toBeVisible();

    hub.state.account = {
      signedIn: true,
      email: EMAIL,
      login: "idle",
      syncEnabled: true,
    };
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));

    await expect(menu.getByRole("link", { name: "계정 관리" })).toBeVisible();
    await expect(menu.getByRole("button", { name: "로그아웃" })).toBeVisible();
    await expect(menu.getByRole("button", { name: "로그인" })).toHaveCount(0);
  });

  test("이미 로그인한 채로 앱을 열면 동기화 선택 창을 다시 묻지 않는다", async ({
    page,
  }) => {
    await open(page, signedIn());

    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expect(
      (await openMenu(page)).getByRole("link", { name: "계정 관리" }),
    ).toBeVisible();
  });
});

test.describe("로그인 뒤 메뉴", () => {
  test("로그인 전에는 목표 동기화가 메뉴에 없다", async ({ page }) => {
    await open(page);
    const menu = await openMenu(page);

    await expect(menu.getByRole("heading", { name: "계정" })).toBeVisible();
    // 목표 묶음에는 목표 설정만 있다(로그인 없이 쓰는 화면).
    await expect(menu.getByRole("link", { name: "목표 설정" })).toBeVisible();
    await expect(menu.getByRole("button", { name: "목표 동기화" })).toHaveCount(
      0,
    );
  });

  test("목표 동기화는 서버에 넘길 목표를 고르는 창을 연다", async ({
    page,
  }) => {
    const hub = await open(page, signedIn());

    await choose(page, "목표 동기화");

    await expect(
      page.getByRole("dialog", { name: "목표 동기화" }).getByText("공부"),
    ).toBeVisible();
    expect(hub.requests).toContain("GET /api/sync/plan");
  });

  test("목표 동기화의 계획을 받지 못하면 다시 시도를 보이고, 누르면 불러오는 중을 거쳐 계획을 보인다", async ({
    page,
  }) => {
    const hub = await open(page, signedIn());
    const hold = await failUntilRecovered(
      page,
      (url) => url.pathname === "/api/sync/plan",
    );

    await choose(page, "목표 동기화");
    const dialog = page.getByRole("dialog", { name: "목표 동기화" });
    await expect(dialog.getByText(/불러오지 못했어요/)).toBeVisible();

    hold.recover();
    await dialog.getByRole("button", { name: "다시 시도" }).click();
    await expect(dialog.getByText(/불러오는 중/)).toBeVisible();
    await expect(dialog.getByRole("button", { name: "다시 시도" })).toHaveCount(
      0,
    );
    hold.release();

    await expect(dialog.getByText("공부")).toBeVisible();
    expect(hub.requests).toContain("GET /api/sync/plan");
  });

  test("계정 관리의 계정 삭제는 이해했다는 확인과 이메일을 받은 뒤에야 지우고, 지우면 그 화면이 로그인 전으로 바뀐다", async ({
    page,
  }) => {
    const hub = await open(page, signedIn());

    await openAccountPage(page);
    await page.getByRole("button", { name: "계정 삭제" }).click();
    const dialog = page.getByRole("dialog", { name: "계정 삭제" });
    const remove = dialog.getByRole("button", {
      name: "계정과 서버 데이터 삭제",
    });
    await expect(remove).toBeDisabled();
    await dialog.getByLabel("되돌릴 수 없다는 것을 이해했어요").check();
    await expect(remove).toBeDisabled();
    await dialog.getByLabel(/확인하려면 이메일/).fill(EMAIL);
    await remove.click();

    expect(hub.requests).toContain("POST /api/account/delete");
    await expect
      .poll(() => hub.bodies.at(-1))
      .toEqual({ email: EMAIL, session: "session-1" });
    await page.keyboard.press("Escape"); // 결과를 알린 창을 닫는다
    await expect(dialog).toHaveCount(0);
    await expect(page.getByRole("button", { name: "로그인" })).toBeVisible();
    await expect(page.getByText(EMAIL)).toHaveCount(0);
  });

  test("로그아웃하면 로그인 전으로 돌아간다", async ({ page }) => {
    const hub = await open(page, signedIn());

    await choose(page, "로그아웃");

    await expect.poll(() => hub.requests).toContain("POST /api/account/logout");
    const menu = await openMenu(page);
    await expect(menu.getByRole("button", { name: "로그인" })).toBeVisible();
    await expect(menu.getByRole("link", { name: "계정 관리" })).toHaveCount(0);
  });
});

test.describe("계정 관리", () => {
  test("로그인한 계정의 이메일·로그인 방식·목표 동기화와, 서버에 올리는 것을 보인다", async ({
    page,
  }) => {
    await open(page, signedIn());
    await openAccountPage(page);

    const info = page.getByRole("region", { name: "계정 정보" });
    await expect(info).toContainText(EMAIL);
    await expect(info).toContainText("로그인 방식Google");
    await expect(info).toContainText(
      "목표 동기화켜짐 · 아직 동기화되지 않았어요",
    );
    await expect(
      page.getByRole("region", { name: "서버에 올리는 것" }),
    ).toContainText("실제 사용 기록은 이 PC 밖으로 나가지 않아요");
    await expect(
      (await openMenu(page)).getByRole("link", { name: "계정 관리" }),
    ).toHaveAttribute("aria-current", "page");
  });

  test("화면을 연 채로 두면 마지막 동기화의 흘러간 시간이 늘고, 그사이 동기화가 성공하면 창으로 돌아올 때 바뀐다", async ({
    page,
  }) => {
    const state = signedIn();
    state.syncLastSuccessAt = "2026-12-08T02:55:00Z"; // NOW의 5분 전
    const hub = await open(page, state);
    await openAccountPage(page);
    const info = page.getByRole("region", { name: "계정 정보" });
    const remove = page.getByRole("button", { name: "계정 삭제" });
    await expect(info).toContainText("마지막 동기화 5분 전");
    await remove.focus();

    // 상태가 같아도 시간은 흐른다(30초마다 다시 묻는다).
    await page.clock.runFor(10 * 60_000);
    await expect(info).toContainText("마지막 동기화 15분 전");

    // 그사이 동기화가 성공했다 — 창으로 돌아오면(계정 상태를 다시 읽으면) 바로 보인다.
    hub.state.syncLastSuccessAt = new Date(
      await page.evaluate(() => Date.now()),
    ).toISOString();
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));
    await expect(info).toContainText("마지막 동기화 방금");
    // 줄만 고쳐 쓰고 화면은 다시 그리지 않는다 — 포커스가 남는다.
    await expect(remove).toBeFocused();
  });

  test("로그인 전이면 로그인 단추가 메뉴의 로그인 팝업을 연다", async ({
    page,
  }) => {
    await open(page);
    await page.goto("/#/account");

    await expect(page.getByRole("region", { name: "계정 정보" })).toHaveCount(
      0,
    );
    await page.getByRole("button", { name: "로그인" }).click();
    await expect(
      page
        .getByRole("dialog", { name: "로그인" })
        .getByRole("button", { name: "Google 계정으로 계속하기" }),
    ).toBeVisible();
  });

  test("화면을 연 채로 로그아웃하면 그 자리에서 로그인 전으로 바뀐다", async ({
    page,
  }) => {
    await open(page, signedIn());
    await openAccountPage(page);
    await expect(page.getByRole("button", { name: "계정 삭제" })).toBeVisible();

    await choose(page, "로그아웃");

    await expect(page.getByRole("button", { name: "로그인" })).toBeVisible();
    await expect(page.getByRole("button", { name: "계정 삭제" })).toHaveCount(
      0,
    );
  });
});

test("동기화 칩은 화면이 숨은 동안 묻지 않고, 돌아오면 남은 간격을 기다리지 않고 바로 묻는다", async ({
  page,
}) => {
  const state = signedIn();
  state.syncState = "error"; // 문제가 있으면 15초마다 묻는다
  const hub = await open(page, state);
  await expect(
    page.getByRole("button", { name: /^동기화 오류/ }),
  ).toBeVisible();
  const statusCalls = () =>
    hub.requests.filter((r) => r === "GET /api/sync/status").length;

  await page.clock.runFor(10_000); // 다음 물음까지 5초 남았다
  await setVisibility(page, "hidden");
  const hidden = statusCalls();
  await page.clock.runFor(60_000);
  expect(statusCalls()).toBe(hidden);

  await setVisibility(page, "visible");
  await expect.poll(statusCalls).toBeGreaterThan(hidden);
});
