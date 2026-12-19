// 계정 메뉴(상단 막대 오른쪽)의 동작을 실제 브라우저로 확인한다 — 로그인·취소·로그인 직후의 동기화 선택·목표 동기화·계정 삭제·로그아웃.
// 메뉴를 햄버거 메뉴로 옮기기(화면 개편 #3 3단계) 전에 붙이는 안전망이라, 모양이 아니라 사용자가 하는 일과 hub에 보내는 요청을 본다.

import { expect, type Page, test } from "@playwright/test";

import { defaultState, type HubState, installFakeHub } from "./fakeHub.ts";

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

    await page.getByRole("button", { name: "로그인", exact: true }).click();
    const popup = page.getByRole("dialog", { name: "로그인" });
    // 로그인 전에 무엇이 서버로 가는지 먼저 알린다.
    await expect(popup.getByText(/목표 달성률/)).toBeVisible();
    await popup
      .getByRole("button", { name: "Google 계정으로 계속하기" })
      .click();

    await expect(
      popup.getByText("브라우저에서 로그인을 마쳐 주세요."),
    ).toBeVisible();
    await expect(
      page.getByRole("button", { name: "로그인 중…" }),
    ).toBeVisible();
    expect(hub.requests).toContain("POST /api/account/login");
    expect(hub.bodies.at(-1)).toEqual({ provider: "google" });

    await popup.getByRole("button", { name: "취소" }).click();

    await expect(
      page.getByRole("button", { name: "로그인", exact: true }),
    ).toBeVisible();
    expect(hub.requests).toContain("DELETE /api/account/login");
  });

  test("브라우저에서 로그인을 마치면 이메일이 보이고, 어떤 목표를 서버에 넘길지 묻는 창이 열린다", async ({
    page,
  }) => {
    const hub = await open(page);
    await page.getByRole("button", { name: "로그인", exact: true }).click();
    await page
      .getByRole("dialog", { name: "로그인" })
      .getByRole("button", { name: "Google 계정으로 계속하기" })
      .click();
    await expect(
      page.getByRole("button", { name: "로그인 중…" }),
    ).toBeVisible();

    hub.state.account = {
      signedIn: true,
      email: EMAIL,
      login: "idle",
      syncEnabled: false,
    };
    await page.clock.runFor(LOGIN_POLL_MS);

    await expect(page.getByText(EMAIL)).toBeVisible();
    const dialog = page.getByRole("dialog", { name: "목표 동기화" });
    await expect(dialog.getByText("공부")).toBeVisible();
    await dialog.getByRole("button", { name: "동기화 시작" }).click();

    expect(hub.requests).toContain("POST /api/sync/apply");
    await expect
      .poll(() => hub.bodies.at(-1))
      .toMatchObject({ accepted: ["upload:1"], email: EMAIL });
  });

  test("이미 로그인한 채로 앱을 열면 동기화 선택 창을 다시 묻지 않는다", async ({
    page,
  }) => {
    await open(page, signedIn());

    await expect(page.getByText(EMAIL)).toBeVisible();
    await expect(page.getByRole("dialog")).toHaveCount(0);
  });
});

test.describe("계정 메뉴", () => {
  /** 계정 메뉴를 열어 항목을 누른다. */
  async function choose(page: Page, item: string) {
    await page.getByRole("button", { name: "계정 메뉴" }).click();
    await page
      .getByRole("dialog", { name: "계정 메뉴" })
      .getByRole("button", { name: item })
      .click();
  }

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

  test("계정 삭제는 이해했다는 확인과 이메일을 받은 뒤에야 지우고, 지우면 로그인 전으로 돌아간다", async ({
    page,
  }) => {
    const hub = await open(page, signedIn());

    await choose(page, "계정 삭제");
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
    await expect(
      page.getByRole("button", { name: "로그인", exact: true }),
    ).toBeVisible();
  });

  test("로그아웃하면 로그인 전으로 돌아간다", async ({ page }) => {
    const hub = await open(page, signedIn());

    await page.getByRole("button", { name: "로그아웃" }).click();

    await expect(
      page.getByRole("button", { name: "로그인", exact: true }),
    ).toBeVisible();
    await expect(page.getByText(EMAIL)).toHaveCount(0);
    expect(hub.requests).toContain("POST /api/account/logout");
  });
});
