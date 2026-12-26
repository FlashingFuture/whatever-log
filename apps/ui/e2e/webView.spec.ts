// 앱 / 웹 두 가지로 보기(docs/ui.md "앱 창과 브라우저 탭"): 같은 화면을 앱 창과 브라우저 탭으로 연다. 앱 창(주소에 `?window=app`)에서만
// 메뉴에 "브라우저에서 열기"가 있고, 누르면 지금 화면 주소를 hub에 넘겨 기본 브라우저로 열게 한다.

import { expect, type Page, test } from "@playwright/test";

import { installFakeHub } from "./fakeHub.ts";

const NOW = new Date("2026-12-08T12:00:00+09:00");

async function open(page: Page, address: string) {
  await page.clock.install({ time: NOW });
  const hub = await installFakeHub(page);
  await page.goto(address);
  await expect(page.getByRole("button", { name: "메뉴" })).toBeVisible();
  return hub;
}

async function openMenu(page: Page) {
  await page.getByRole("button", { name: "메뉴" }).click();
  return page.getByRole("dialog", { name: "메뉴" });
}

test("앱 창에서는 메뉴의 '브라우저에서 열기'가 지금 화면을 hub에 넘긴다", async ({
  page,
}) => {
  const hub = await open(page, "/?window=app#/goals");

  const menu = await openMenu(page);
  await menu.getByRole("button", { name: "브라우저에서 열기" }).click();

  await expect
    .poll(() => hub.requests)
    .toContain("POST /api/app/open-in-browser");
  expect(hub.bodies).toContainEqual({ route: "#/goals" });
});

test("브라우저 탭에서는 '브라우저에서 열기'가 없다(이미 브라우저다)", async ({
  page,
}) => {
  await open(page, "/#/goals");

  const menu = await openMenu(page);
  await expect(menu.getByText("브라우저에서 열기")).toHaveCount(0);
  await expect(menu.getByText("화면", { exact: true })).toHaveCount(0); // 빈 묶음은 제목도 없다
});

test("브라우저를 열지 못하면 사유와 직접 열 주소를 알린다", async ({
  page,
}) => {
  await open(page, "/?window=app#/goals");
  // 가짜 hub보다 나중에 단 경로가 먼저 답한다: 기본 브라우저를 열지 못한 hub(503).
  await page.route("http://127.0.0.1:8787/api/app/open-in-browser", (route) =>
    route.fulfill({
      status: 503,
      headers: {
        "access-control-allow-origin": new URL(page.url()).origin,
        "content-type": "application/json",
      },
      body: JSON.stringify({
        error: { code: "unavailable", message: "브라우저를 열지 못했습니다." },
      }),
    }),
  );
  const shown = page.waitForEvent("dialog");

  const menu = await openMenu(page);
  await menu.getByRole("button", { name: "브라우저에서 열기" }).click();

  const dialog = await shown;
  expect(dialog.message()).toContain("브라우저를 열지 못했습니다.");
  expect(dialog.message()).toContain(`${new URL(page.url()).origin}/#/goals`);
  await dialog.dismiss();
});
