// 홈(첫 화면, 오늘 현황)을 실제 브라우저로 확인한다 — 목표별 오늘 카드, 손볼 것, 어제 보고서, 오늘 많이 쓴 프로세스, 15초 갱신.
// hub는 가짜(fakeHub.ts)이고, 15초 갱신은 시계를 앞당겨 부른다.

import { expect, type Page, test } from "@playwright/test";

import {
  defaultState,
  expectLaunchButton,
  type HubState,
  installFakeHub,
} from "./fakeHub.ts";

const NOW = new Date("2026-12-08T12:00:00+09:00"); // 어제 = 12월 7일
const REFRESH_MS = 15_000;

async function openHome(page: Page, state: HubState = defaultState()) {
  await page.clock.install({ time: NOW });
  const hub = await installFakeHub(page, state);
  await page.goto("/");
  await expect(
    page
      .getByRole("heading", { name: "오늘", exact: true })
      .or(page.getByText("hub에 닿지 못했습니다")),
  ).toBeVisible();
  return hub;
}

test.describe("오늘 목표", () => {
  test("목표마다 달성률·목표량 대비 시간·어제까지의 연속 달성·다음 알림을 보이고, 이름을 누르면 그 목표 화면으로 간다", async ({
    page,
  }) => {
    const state = defaultState();
    state.reports["2026-12-07"].goals[0].streak = 3;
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
    await openHome(page, state);

    const card = page.getByRole("article", { name: "공부 오늘" });
    await expect(card).toContainText("50%");
    await expect(card.getByRole("progressbar")).toHaveAttribute(
      "aria-valuenow",
      "50",
    );
    await expect(card).toContainText("목표 2시간 0분 중 1시간 0분");
    // 연속 달성은 어제 보고서의 값이다 — 보고서가 0.3초보다 늦으면 다음 갱신(15초)에 채워진다.
    await expect(card).toContainText("어제까지 3일 연속 달성", {
      timeout: REFRESH_MS + 5_000,
    });
    await expect(card).toContainText("다음 알림 · Code.exe 23:00까지 60/90분");
    // 홈은 켜진 탭이 홈이다.
    const tabs = page.getByRole("navigation", { name: "화면" });
    await expect(tabs.getByRole("link", { name: "홈" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    await page.screenshot({
      path: "test-results/screens/home.png",
      fullPage: true,
    });

    await card.getByRole("link", { name: "공부" }).click();
    await expect(page).toHaveURL(/#\/goal\/1$/);
    await expect(tabs.getByRole("link", { name: "목표" })).toHaveAttribute(
      "aria-current",
      "page",
    );
  });

  test("끝난 목표는 카드가 없고, 오늘 할 목표가 없으면 목표 화면으로 가는 길을 보인다", async ({
    page,
  }) => {
    const state = defaultState();
    state.goals[0].start_date = "2026-11-01";
    state.goals[0].end_date = "2026-12-01";
    await openHome(page, state);

    await expect(page.getByRole("article", { name: "공부 오늘" })).toHaveCount(
      0,
    );
    await page.getByRole("button", { name: "목표 화면으로" }).click();
    await expect(page).toHaveURL(/#\/goals$/);
  });
});

test.describe("손볼 것", () => {
  test("고칠 것이 없으면 자리가 없고, 알림 에이전트가 멈추거나 동기화가 실패하면 그렇다고 알린다", async ({
    page,
  }) => {
    const state = defaultState();
    const hub = await openHome(page, state);
    await expect(page.getByRole("region", { name: "손볼 것" })).toHaveCount(0);

    hub.state.notifierRunning = false;
    hub.state.syncState = "error";
    await page.clock.runFor(REFRESH_MS);

    const notices = page.getByRole("region", { name: "손볼 것" });
    await expect(notices).toContainText("알림 에이전트가 멈췄어요");
    await expect(notices).toContainText("시작 메뉴의 whatever.log");
    await expect(notices).toContainText("동기화 오류");
  });
});

test.describe("어제 보고서", () => {
  test("어제 보고서의 카드와, 회고를 아직 안 썼으면 그 안내를 보이고 보고서 화면으로 간다", async ({
    page,
  }) => {
    await openHome(page);

    const report = page.getByRole("region", { name: "보고서" });
    await expect(
      report.getByRole("heading", { name: "어제 · 12월 7일 보고서 (이 PC)" }),
    ).toBeVisible();
    await expect(
      report.getByRole("article", { name: "공부 보고서" }),
    ).toBeVisible();
    await expect(report).toContainText("아직 회고를 쓰지 않았어요");

    await report.getByRole("link", { name: "보고서 화면에서 보기" }).click();
    await expect(page).toHaveURL(/#\/report\/2026-12-07$/);
  });

  test("보고서 화면에서 회고를 쓰고 바로 홈으로 와도, 저장이 끝난 뒤의 보고서를 보인다(회고 안내가 남지 않는다)", async ({
    page,
  }) => {
    await page.clock.install({ time: NOW });
    await installFakeHub(page, defaultState());
    let release = (): void => {};
    const held = new Promise<void>((resolve) => {
      release = resolve;
    });
    await page.route("**/api/daily-reports/*/reflection", async (route) => {
      await held; // 홈에 온 뒤까지 저장을 붙잡아 둔다
      await route.fallback();
    });
    await page.goto("/#/report/2026-12-07");
    const input = page.getByRole("textbox", { name: "회고" });
    await input.fill("잘했다");
    await page
      .getByRole("navigation", { name: "화면" })
      .getByRole("link", { name: "홈" })
      .click();
    await expect(
      page.getByRole("heading", { name: "오늘", exact: true }),
    ).toBeVisible();
    release();

    const report = page.getByRole("region", { name: "보고서" });
    await expect(
      report.getByRole("article", { name: "공부 보고서" }),
    ).toBeVisible();
    await expect(report).not.toContainText("아직 회고를 쓰지 않았어요");
  });

  test("회고를 썼으면 안내가 없다", async ({ page }) => {
    const state = defaultState();
    state.reports["2026-12-07"].reflection = "잘했다";
    await openHome(page, state);

    const report = page.getByRole("region", { name: "보고서" });
    await expect(
      report.getByRole("article", { name: "공부 보고서" }),
    ).toBeVisible();
    await expect(report).not.toContainText("아직 회고를 쓰지 않았어요");
  });
});

test.describe("오늘 많이 쓴 프로세스", () => {
  test("오늘 많이 쓴 다섯 개까지 보이고, 실행할 수 있는 것에는 ▶가 있다", async ({
    page,
  }) => {
    const state = defaultState();
    state.processes = [1, 2, 3, 4, 5, 6, 7].map((n) => ({
      process: `App${n}.exe`,
      active_seconds: (10 - n) * 600,
    }));
    state.launchable = ["App1.exe"];
    await openHome(page, state);

    const top = page.getByRole("region", { name: "오늘 많이 쓴 프로세스" });
    const links = top.locator("a[href^='#/process/']");
    await expect(links).toHaveCount(5);
    await expect(links.first()).toHaveAttribute("href", "#/process/App1.exe");
    await expectLaunchButton(
      page,
      top.getByRole("button", { name: "App1.exe 실행" }),
    );
    await expect(
      top.getByRole("button", { name: "App2.exe 실행" }),
    ).toHaveCount(0);
  });
});

test.describe("15초 갱신", () => {
  test("다시 불러와도 포커스는 보던 목표 링크에 남고, 갱신이 실패해도 보이던 화면을 덮지 않는다", async ({
    page,
  }) => {
    const hub = await openHome(page);
    const card = page.getByRole("article", { name: "공부 오늘" });
    await card.getByRole("link", { name: "공부" }).focus();

    hub.state.goals[0].active_seconds = 5400;
    await page.clock.runFor(REFRESH_MS);
    await expect(card).toContainText("75%");
    await expect(card.getByRole("link", { name: "공부" })).toBeFocused();

    hub.state.down = true;
    // 갱신 요청이 실제로 나가서 실패하고 그 처리까지 끝난 뒤에 본다(시계만 앞당기고 바로 보면 오류로 덮는 회귀도 통과한다).
    const failed = page.waitForEvent("requestfailed", (request) =>
      request.url().includes("/api/usage"),
    );
    await page.clock.runFor(REFRESH_MS);
    await failed;
    await page.clock.runFor(1_000);
    await expect(card).toContainText("75%");
    await expect(page.getByText("hub에 닿지 못했습니다")).toHaveCount(0);
  });

  test("화면이 숨은 동안은 묻지 않고, 다시 보이면 바로 묻는다", async ({
    page,
  }) => {
    const hub = await openHome(page);
    await expect(
      page.getByRole("article", { name: "공부 오늘" }),
    ).toBeVisible();
    const usageCalls = () =>
      hub.requests.filter((r) => r === "GET /api/usage").length;

    // 창을 내리거나 다른 탭을 본다(브라우저가 보임을 hidden으로 바꾸고 visibilitychange를 낸다).
    const setVisibility = (state: "hidden" | "visible") =>
      page.evaluate((value) => {
        Object.defineProperty(document, "visibilityState", {
          configurable: true,
          get: () => value,
        });
        document.dispatchEvent(new Event("visibilitychange"));
      }, state);
    await setVisibility("hidden");
    const before = usageCalls();
    await page.clock.runFor(REFRESH_MS * 4);
    expect(usageCalls()).toBe(before);

    hub.state.goals[0].active_seconds = 5400;
    await setVisibility("visible");
    await expect.poll(usageCalls).toBe(before + 1);
    await expect(
      page.getByRole("article", { name: "공부 오늘" }),
    ).toContainText("75%");
  });

  test("처음부터 hub에 닿지 못하면 정해 둔 한국어 문장과 다시 시도를 보인다", async ({
    page,
  }) => {
    const state = defaultState();
    state.down = true;
    const hub = await openHome(page, state);

    await expect(
      page.getByText("hub에 닿지 못했습니다. 잠시 뒤 다시 시도해 주세요."),
    ).toBeVisible();
    hub.state.down = false;
    await page.getByRole("button", { name: "다시 시도" }).click();
    await expect(
      page.getByRole("article", { name: "공부 오늘" }),
    ).toBeVisible();
  });
});
