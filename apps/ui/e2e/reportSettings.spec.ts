// 보고서 설정 화면(#/settings/report)을 실제 브라우저로 확인한다 — 메뉴로 열기, 하루 보고서 알림 저장, 보고서 메일(로그인 전 안내, 신청·옮기기,
// 끄기·그만 받기). hub는 가짜(fakeHub.ts)다.

import { expect, type Page, test } from "@playwright/test";

import {
  defaultState,
  type HubState,
  installFakeHub,
  type MailRow,
} from "./fakeHub.ts";

const NOW = new Date("2026-12-08T12:00:00+09:00");

async function open(page: Page, state: HubState = defaultState()) {
  await page.clock.install({ time: NOW });
  const hub = await installFakeHub(page, state);
  await page.goto("/#/settings/report");
  await expect(
    page.getByRole("heading", { level: 1, name: "보고서 설정" }),
  ).toBeVisible();
  return hub;
}

function signedIn(): HubState {
  const state = defaultState();
  state.account = {
    signedIn: true,
    email: "user@example.com",
    login: "idle",
    syncEnabled: true,
  };
  state.goals.push({ id: 2, name: "운동", processes: [] });
  return state;
}

function subscription(fields: Partial<MailRow> = {}): MailRow {
  return {
    goal_id: 1,
    goal_name: "공부",
    frequency: "weekly",
    weekday: 0,
    day_of_month: null,
    send_time: "09:00",
    timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
    status: "active",
    ended_reason: null,
    updated_at: "2026-12-01T00:00:00Z",
    ...fields,
  };
}

test.describe("하루 보고서 알림", () => {
  test("메뉴의 보고서 설정으로 열고, 받을 시각을 바꿔 저장한다", async ({
    page,
  }) => {
    await page.clock.install({ time: NOW });
    const hub = await installFakeHub(page);
    await page.goto("/");
    await page.getByRole("button", { name: "메뉴" }).click();
    await page
      .getByRole("dialog", { name: "메뉴" })
      .getByRole("link", { name: "보고서 설정" })
      .click();
    await expect(page).toHaveURL(/#\/settings\/report$/);

    const daily = page.getByRole("region", { name: "하루 보고서 알림" });
    await expect(daily.getByLabel("받을 시각")).toHaveValue("09:00");
    await daily.getByLabel("받을 시각").fill("21:30");
    await daily.getByRole("button", { name: "저장" }).click();

    await expect(daily.getByRole("status")).toHaveText("저장했어요.");
    expect(hub.bodies).toEqual([{ enabled: true, send_time: "21:30" }]);
    expect(hub.state.reportSettings.send_time).toBe("21:30");
    // 값을 다시 바꾸면 "저장했어요."를 지운다 — 바꾼 값이 저장된 것처럼 보이지 않게.
    await daily.getByLabel("받을 시각").fill("22:00");
    await expect(daily.getByText("저장했어요.")).toBeHidden();
  });

  test("끄면 받을 시각이 잠기고, 꺼진 채로 저장한다", async ({ page }) => {
    const hub = await open(page);
    const daily = page.getByRole("region", { name: "하루 보고서 알림" });
    await daily.getByRole("checkbox").uncheck();
    await expect(daily.getByLabel("받을 시각")).toBeDisabled();
    await daily.getByRole("button", { name: "저장" }).click();

    await expect(daily.getByRole("status")).toHaveText("저장했어요.");
    expect(hub.bodies).toEqual([{ enabled: false, send_time: "09:00" }]);
  });

  test("hub에 닿지 못하면 다시 시도할 수 있다", async ({ page }) => {
    const state = defaultState();
    state.down = true;
    const hub = await open(page, state);
    const daily = page.getByRole("region", { name: "하루 보고서 알림" });
    await expect(
      daily.getByRole("button", { name: "다시 시도" }),
    ).toBeVisible();

    hub.state.down = false;
    await daily.getByRole("button", { name: "다시 시도" }).click();
    await expect(daily.getByLabel("받을 시각")).toHaveValue("09:00");
  });
});

test.describe("보고서 메일", () => {
  test("로그인 전에는 신청하지 못하고 그 까닭을 보인다", async ({ page }) => {
    await open(page);
    const mail = page.getByRole("region", { name: "보고서 메일" });
    await expect(mail).toContainText(
      "보고서 메일은 로그인한 뒤, 목표를 서버와 동기화하면 받을 수 있어요.",
    );
    await expect(mail.getByRole("button", { name: "보고서 받기" })).toHaveCount(
      0,
    );
  });

  test("받을 목표를 골라 신청한다", async ({ page }) => {
    const hub = await open(page, signedIn());
    const mail = page.getByRole("region", { name: "보고서 메일" });
    await expect(mail).toContainText("신청한 보고서 메일이 없어요.");

    await mail.getByRole("button", { name: "보고서 받기" }).click();
    const dialog = page.getByRole("dialog", { name: "보고서 메일" });
    await dialog.getByLabel("목표").selectOption({ label: "운동" });
    await dialog.getByRole("button", { name: "신청" }).click();

    await expect(dialog).toBeHidden();
    await expect(mail.getByRole("status")).toContainText(
      "보고서 메일을 신청했어요.",
    );
    await expect(mail.getByRole("listitem")).toContainText("운동 · ");
    expect(hub.bodies.at(-1)).toMatchObject({
      goal_id: 2,
      replace: false,
      email: "user@example.com",
      session: "session-1",
    });
  });

  test("다른 목표를 받고 있으면 고른 목표로 옮긴다", async ({ page }) => {
    const state = signedIn();
    state.mail.subscription = subscription();
    const hub = await open(page, state);
    const mail = page.getByRole("region", { name: "보고서 메일" });
    await expect(mail.getByRole("listitem")).toContainText("공부 · ");

    await mail.getByRole("button", { name: "보고서 메일 수정" }).click();
    const dialog = page.getByRole("dialog", { name: "보고서 메일" });
    await expect(dialog.getByLabel("목표")).toHaveValue("1");
    await dialog.getByLabel("목표").selectOption({ label: "운동" });
    await dialog.getByRole("button", { name: "저장" }).click();

    await expect(dialog).toBeHidden();
    await expect(mail.getByRole("listitem")).toContainText("운동 · ");
    // 지금 받는 목표가 아닌 목표를 골랐으니 옮기기(replace)로 보낸다.
    expect(hub.bodies.at(-1)).toMatchObject({ goal_id: 2, replace: true });
  });

  test("그사이 다른 목표를 신청했으면 옮길지 묻는다", async ({ page }) => {
    const hub = await open(page, signedIn());
    const mail = page.getByRole("region", { name: "보고서 메일" });
    await mail.getByRole("button", { name: "보고서 받기" }).click();
    // 화면을 그린 뒤에 다른 PC에서 운동을 신청했다.
    hub.state.mail.subscription = subscription({
      goal_id: 2,
      goal_name: "운동",
    });
    const dialog = page.getByRole("dialog", { name: "보고서 메일" });
    await dialog.getByLabel("목표").selectOption({ label: "공부" });
    await dialog.getByRole("button", { name: "신청" }).click();

    await expect(dialog).toContainText(
      "그사이 다른 목표의 보고서를 신청했어요. 이 목표로 옮길까요?",
    );
    await dialog.getByRole("button", { name: "옮기기" }).click();
    await expect(dialog).toBeHidden();
    await expect(mail.getByRole("listitem")).toContainText("공부 · ");
    expect(hub.bodies.at(-1)).toMatchObject({ goal_id: 1, replace: true });
  });

  test("끄고 켜고, 그만 받을 수 있다", async ({ page }) => {
    const state = signedIn();
    state.mail.subscription = subscription();
    const hub = await open(page, state);
    const mail = page.getByRole("region", { name: "보고서 메일" });

    await mail.getByRole("button", { name: "끄기" }).click();
    await expect(mail.getByRole("listitem")).toContainText("꺼짐");
    expect(hub.state.mail.subscription?.status).toBe("paused");
    await mail.getByRole("button", { name: "켜기" }).click();
    await expect(mail.getByRole("listitem")).toContainText("켜짐");

    await mail.getByRole("button", { name: "보고서 그만 받기" }).click();
    const dialog = page.getByRole("dialog", { name: "보고서 메일" });
    await dialog.getByRole("button", { name: "그만 받기" }).click();
    await expect(dialog).toBeHidden();
    await expect(mail).toContainText("신청한 보고서 메일이 없어요.");
    expect(hub.requests).toContain("DELETE /api/mail/subscription");
  });

  test("로그인하면 다시 불러와 신청할 수 있게 된다", async ({ page }) => {
    const state = defaultState();
    const hub = await open(page, state);
    const mail = page.getByRole("region", { name: "보고서 메일" });
    await expect(mail).toContainText("로그인한 뒤");

    hub.state.account = {
      signedIn: true,
      email: "user@example.com",
      login: "idle",
      syncEnabled: true,
    };
    // 창으로 돌아오면 앱이 로그인 상태를 다시 묻는다(main.ts) — 바뀐 로그인을 이 화면이 알아차린다.
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));
    await expect(
      mail.getByRole("button", { name: "보고서 받기" }),
    ).toBeVisible();
  });
});

test("목표 화면의 알림 구역에는 보고서 메일이 없다", async ({ page }) => {
  await page.clock.install({ time: NOW });
  await installFakeHub(page, signedIn());
  await page.goto("/#/goal/1/alerts");
  await expect(page.getByRole("button", { name: "알림 추가" })).toBeVisible();
  await expect(page.getByText("보고서 메일")).toHaveCount(0);
});
