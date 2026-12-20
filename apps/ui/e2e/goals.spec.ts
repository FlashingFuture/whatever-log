// 목표 화면(목표 전체)의 "지켜야 할 화면 동작"(docs/ui.md)을 실제 브라우저로 확인한다. hub는 가짜(fakeHub.ts)이고, 15초 갱신은 시계를 앞당겨 부른다.

import { expect, type Page, test } from "@playwright/test";

import {
  defaultState,
  expectLaunchButton,
  type HubState,
  installFakeHub,
} from "./fakeHub.ts";

const NOW = new Date("2026-12-08T12:00:00+09:00");
const REFRESH_MS = 15_000;

async function openGoals(page: Page, state: HubState = defaultState()) {
  await page.clock.install({ time: NOW });
  const hub = await installFakeHub(page, state);
  await page.goto("/#/goals");
  await expect(
    page
      .getByRole("link", { name: /^Code\.exe / })
      .or(page.getByText("불러오지 못했습니다")),
  ).toBeVisible();
  return hub;
}

/** 15초 갱신 한 번을 부르고, 새 내용이 그려질 때까지 기다린다(지금 그려진 차트 칸에 표시를 달아 두고 그 표시가 없는 새 칸이 나타나면 끝). */
async function refreshOnce(page: Page) {
  await page
    .locator("a[href^='#/process/']")
    .first()
    .evaluate((element) => {
      element.setAttribute("data-old", "");
    });
  await page.clock.runFor(REFRESH_MS);
  await expect(page.locator("a[href^='#/process/'][data-old]")).toHaveCount(0);
}

test.describe("15초 갱신", () => {
  test("다시 그려진 뒤에도 포커스가 같은 단추에 남는다(data-focus-key)", async ({
    page,
  }) => {
    await openGoals(page);
    await page.getByRole("button", { name: "Code.exe 실행" }).focus();

    await refreshOnce(page);

    await expect(
      page.getByRole("button", { name: "Code.exe 실행" }),
    ).toBeFocused();
  });

  test("갱신이 실패해도 보이던 화면을 오류로 덮지 않는다", async ({ page }) => {
    const hub = await openGoals(page);
    hub.state.down = true;
    // 갱신 요청이 실제로 나가서 실패할 때까지 기다린다(시계만 앞당기고 바로 확인하면, 갱신이 안 나갔거나 오류가 늦게 그려지는 회귀도 통과한다).
    const failed = page.waitForEvent("requestfailed", (request) =>
      request.url().includes("/api/usage"),
    );

    await page.clock.runFor(REFRESH_MS);
    await failed;
    await page.clock.runFor(1_000); // 실패 처리(그다음 콜백)까지 흘려보낸다

    await expect(page.getByRole("link", { name: /^Code\.exe / })).toBeVisible();
    await expect(page.getByText("불러오지 못했습니다")).toHaveCount(0);
  });
});

test.describe("모달과 팝업", () => {
  test("목표 관리 창을 닫으면 연 단추로 포커스가 돌아간다", async ({
    page,
  }) => {
    await openGoals(page);
    const manage = page.getByRole("button", { name: "목표 프로세스 관리" });
    await manage.click();
    await expect(page.getByRole("dialog")).toBeVisible();

    await page.keyboard.press("Escape");

    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expect(manage).toBeFocused();
  });

  test("오늘의 알림의 '알림 추가'로 연 창을 닫으면 그 단추로 돌아간다", async ({
    page,
  }) => {
    await openGoals(page);
    const add = page.getByRole("button", { name: "알림 추가" });
    await add.click();
    await expect(page.getByRole("dialog")).toBeVisible();

    await page.keyboard.press("Escape");

    await expect(add).toBeFocused();
  });

  test("구간 선택 팝업 안의 방향키는 구간을 넘기지 않는다", async ({
    page,
  }) => {
    await openGoals(page);
    // 구간 라벨(팝업을 여는 단추). 팝업 안의 날짜 단추도 같은 글자를 가져 aria-haspopup으로 좁힌다.
    const label = page.locator("button[aria-haspopup='dialog']", {
      hasText: "12월 8일",
    });
    await expect(label).toContainText("12월 8일");
    await label.click();
    await expect(page.getByRole("dialog", { name: "구간 선택" })).toBeVisible();

    await page.keyboard.press("ArrowLeft");
    await page.keyboard.press("ArrowLeft");

    await expect(label).toContainText("12월 8일");
  });
});

test.describe("바로 실행", () => {
  test("실행할 수 있는 프로세스 칸에만 ▶가 있고, 누르면 상세로 가지 않고 실행만 요청한다", async ({
    page,
  }) => {
    const hub = await openGoals(page);

    await expectLaunchButton(
      page,
      page.getByRole("button", { name: "Code.exe 실행" }),
    );
    await expect(
      page.getByRole("button", { name: "Helper.exe 실행" }),
    ).toHaveCount(0);
    await page.getByRole("link", { name: /^Code\.exe / }).hover();
    await page.getByRole("button", { name: "Code.exe 실행" }).click();

    await expect(page.getByText("Code.exe 실행을 요청했어요.")).toBeVisible();
    expect(hub.requests).toContain("POST /api/processes/Code.exe/launch");
    expect(new URL(page.url()).hash).not.toContain("process");
  });
});

test.describe("빈 상태와 실패", () => {
  test("목표가 없으면 목표를 만들러 가는 길을 보인다", async ({ page }) => {
    const state = defaultState();
    state.goals = [];
    await openGoals(page, state);

    await expect(
      page
        .getByRole("button", { name: "목표 만들기" })
        .filter({ hasText: "목표 만들기" }),
    ).toBeVisible();
    await page.screenshot({
      path: "test-results/screens/goals-no-goals.png",
      fullPage: true,
    });
  });

  test("서버가 기간(시작일) 오류를 주면 기간 칸 아래에 보이고 그 칸을 오류로 표시한다", async ({
    page,
  }) => {
    const state = defaultState();
    state.goals = [];
    await openGoals(page, state);
    // 나중에 붙인 route가 먼저 받는다: 목표 만들기만 칸별 오류로 거절한다.
    await page.route("**/api/goals", async (route) => {
      if (route.request().method() !== "POST") {
        await route.fallback();
        return;
      }
      await route.fulfill({
        status: 400,
        headers: {
          "access-control-allow-origin": "*",
          "content-type": "application/json",
        },
        body: JSON.stringify({
          error: {
            code: "invalid",
            message: "입력을 확인해 주세요.",
            fields: [
              {
                field: "start_date",
                code: "invalid",
                message: "시작일이 종료일보다 늦어요.",
              },
            ],
          },
        }),
      });
    });

    await page
      .getByRole("button", { name: "목표 만들기" })
      .filter({ hasText: "목표 만들기" })
      .click();
    const form = page.locator("form");
    await form.getByLabel("이름").fill("공부");
    await form.getByRole("button", { name: "만들기" }).click();

    const error = form.getByText("시작일이 종료일보다 늦어요.");
    await expect(error).toBeVisible();
    const errorId = await error.getAttribute("id");
    const invalid = form.locator('[aria-invalid="true"]');
    await expect(invalid).toHaveCount(1);
    await expect(invalid).toHaveAttribute("aria-describedby", errorId ?? "");
  });

  test("알림 규칙이 없으면 알림을 소개하고, 있으면 오늘의 상태를 글자로 보인다", async ({
    page,
  }) => {
    const state = defaultState();
    state.alerts = [
      {
        id: 1,
        goal_id: 1,
        goal_name: "공부",
        target_process: "Code.exe",
        deadline: "23:00",
        min_minutes: 90,
        active_minutes: 60,
        state: "pending",
        notified: false,
      },
    ];
    await openGoals(page, state);

    const card = page.getByRole("region", { name: "오늘의 알림" });
    await expect(card).toContainText("진행 중");
    await expect(card).toContainText("23:00까지 60/90분");
    await expectLaunchButton(
      page,
      card.getByRole("button", { name: "Code.exe 실행" }),
    );
    await page.screenshot({
      path: "test-results/screens/goals-alerts.png",
      fullPage: true,
    });
  });

  test("hub에 닿지 못하면 브라우저의 영어 문구가 아니라 정해 둔 한국어 문장을 보인다", async ({
    page,
  }) => {
    const state = defaultState();
    state.down = true;
    await openGoals(page, state);

    await expect(
      page.getByText("hub에 닿지 못했습니다. 잠시 뒤 다시 시도해 주세요."),
    ).toBeVisible();
    await expect(page.getByText("Failed to fetch")).toHaveCount(0);
    await page.screenshot({
      path: "test-results/screens/goals-hub-down.png",
      fullPage: true,
    });
  });
});

test("상세로 갔다가 뒤로 오면 목표 화면의 스크롤 위치가 돌아온다", async ({
  page,
}) => {
  await page.setViewportSize({ width: 900, height: 360 });
  await openGoals(page);
  await page.mouse.wheel(0, 200);
  await expect
    .poll(() => page.evaluate(() => window.scrollY))
    .toBeGreaterThan(100);
  const before = await page.evaluate(() => window.scrollY);

  // click()은 누르기 전에 그 칸을 화면 안으로 스크롤해 버려(위치가 바뀐다) 이벤트만 보낸다.
  await page
    .getByRole("link", { name: /^chrome\.exe / })
    .dispatchEvent("click");
  await expect(page).toHaveURL(/#\/process\/chrome\.exe/);
  await page.goBack();

  await expect(page.getByRole("link", { name: /^Code\.exe / })).toBeVisible();
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(before);
});
