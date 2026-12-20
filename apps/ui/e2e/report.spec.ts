// 하루 보고서 화면과 상단 막대의 탭·메뉴, 홈 알림 카드의 보고서 알림 설정(docs/ui.md). hub는 가짜(fakeHub.ts)다.

import { expect, type Page, test } from "@playwright/test";

import { defaultState, type HubState, installFakeHub } from "./fakeHub.ts";

const NOW = new Date("2026-12-08T12:00:00+09:00"); // 어제 = 12월 7일

async function open(
  page: Page,
  hash: string,
  state: HubState = defaultState(),
) {
  await page.clock.install({ time: NOW });
  const hub = await installFakeHub(page, state);
  await page.goto(`/${hash}`);
  return hub;
}

/** 햄버거 메뉴를 열어 보고서 화면으로 간다(보고서는 탭이 아니라 메뉴에 있다). */
async function openReportFromMenu(page: Page) {
  await page.getByRole("button", { name: "메뉴" }).click();
  await page
    .getByRole("dialog", { name: "메뉴" })
    .getByRole("link", { name: "보고서" })
    .click();
}

test.describe("상단 막대와 메뉴", () => {
  test("홈·목표 탭을 오가며 켜진 탭을 알리고, 보고서는 메뉴에서 열면 켜지는 탭이 없다", async ({
    page,
  }) => {
    await open(page, "");
    const tabs = page.getByRole("navigation", { name: "화면" });
    const home = tabs.getByRole("link", { name: "홈" });
    const goals = tabs.getByRole("link", { name: "목표" });
    await expect(home).toHaveAttribute("aria-current", "page");

    await goals.click();
    await expect(page).toHaveURL(/#\/goals$/);
    await expect(goals).toHaveAttribute("aria-current", "page");
    await expect(home).not.toHaveAttribute("aria-current", "page");

    await openReportFromMenu(page);
    await expect(page).toHaveURL(/#\/report$/);
    await expect(page.getByRole("dialog", { name: "메뉴" })).toHaveCount(0);
    await expect(tabs.locator("[aria-current]")).toHaveCount(0);
    // 보고서는 최상위 화면이라 뒤로 가기가 없다(홈과 같다)
    await expect(
      page.getByRole("button", { name: "이전 화면으로 돌아가기" }),
    ).toBeHidden();
    // 메뉴는 지금 보고서 화면에 있다고 알린다
    await page.getByRole("button", { name: "메뉴" }).click();
    await expect(
      page
        .getByRole("dialog", { name: "메뉴" })
        .getByRole("link", { name: "보고서" }),
    ).toHaveAttribute("aria-current", "page");
    await page.keyboard.press("Escape");
    await expect(page.getByRole("button", { name: "메뉴" })).toBeFocused();

    await home.click();
    await expect(page).toHaveURL(/#\/$/);
  });

  test("이미 보고서 화면에서 메뉴의 보고서를 고르면 메뉴만 닫히고 포커스는 메뉴 단추로 돌아온다", async ({
    page,
  }) => {
    await open(page, "#/report");
    await expect(
      page.getByRole("heading", { name: "어제 · 12월 7일" }),
    ).toBeVisible();

    await page.getByRole("button", { name: "메뉴" }).click();
    const link = page
      .getByRole("dialog", { name: "메뉴" })
      .getByRole("link", { name: "보고서" });
    await link.focus();
    await page.keyboard.press("Enter");

    await expect(page.getByRole("dialog", { name: "메뉴" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "메뉴" })).toBeFocused();
    await expect(page).toHaveURL(/#\/report$/);
  });

  test("홈에서 캐러셀로 목표를 고르면 주소와 함께 켜진 탭도 목표로 바뀐다", async ({
    page,
  }) => {
    await open(page, "");
    const tabs = page.getByRole("navigation", { name: "화면" });

    await page.getByRole("button", { name: /^다음 목표/ }).click();

    await expect(page).toHaveURL(/#\/goal\/1$/);
    await expect(tabs.getByRole("link", { name: "목표" })).toHaveAttribute(
      "aria-current",
      "page",
    );
  });
});

test.describe("보고서 화면", () => {
  test("날짜가 없으면 어제 보고서를 보이고, 칸은 작성한 그대로다", async ({
    page,
  }) => {
    await open(page, "#/report");

    await expect(
      page.getByRole("heading", { name: "어제 · 12월 7일" }),
    ).toBeVisible();
    const card = page.getByRole("article", { name: "공부 보고서" });
    // 지표만 보인다(문장·단계 이름 없음)
    await expect(card.locator("dt")).toHaveText([
      "이 PC",
      "목표",
      "연속 달성",
      "연결별",
    ]);
    await expect(card.locator("dd")).toHaveText([
      "1시간 42분",
      "2시간 (85%)",
      "0일",
      "Code.exe 1시간 42분",
    ]);
    // 로그인하지 않았으면 모든 기기 합계 대신 "이 PC만" 한 줄
    await expect(page.getByText("이 PC의 기록만 있어요.")).toBeVisible();
    await page.screenshot({
      path: "test-results/screens/report.png",
      fullPage: true,
    });
  });

  test("알림이 연 주소(그날)로 바로 열린다", async ({ page }) => {
    const hub = await open(page, "#/report/2026-12-07");
    await expect(
      page.getByRole("article", { name: "공부 보고서" }),
    ).toBeVisible();
    expect(hub.requests).toContain("GET /api/daily-reports/2026-12-07");
  });

  test("이전 날로 옮기고, 보고서가 없는 날은 그렇다고 알린다", async ({
    page,
  }) => {
    await open(page, "#/report/2026-12-07");
    await expect(
      page.getByRole("link", { name: "다음 날 보고서" }),
    ).toHaveCount(0); // 어제가 마지막 날

    await page.getByRole("link", { name: "이전 날 보고서" }).click();

    await expect(page).toHaveURL(/#\/report\/2026-12-06$/);
    await expect(
      page.getByRole("heading", { name: "12월 6일 (일)" }),
    ).toBeVisible();
    await expect(page.getByText(/이날은 보고서가 없어요/)).toBeVisible();
    await expect(page.getByLabel("회고")).toHaveCount(0);
  });

  test("회고를 저장하고, 같은 글은 다시 보내지 않는다", async ({ page }) => {
    const hub = await open(page, "#/report/2026-12-07");
    const input = page.getByRole("textbox", { name: "회고" });
    const save = page.getByRole("button", { name: "회고 저장" });
    await expect(save).toBeDisabled();

    await input.fill("오후에 집중이 잘 됐다.");
    await save.click();

    await expect(
      page.getByRole("status").filter({ hasText: "저장했어요." }),
    ).toBeVisible();
    expect(hub.bodies).toEqual([{ reflection: "오후에 집중이 잘 됐다." }]);
    await expect(save).toBeDisabled();
    await input.blur();
    expect(hub.bodies).toHaveLength(1);
  });

  test("저장 중에 고친 글은 겹쳐 보내지 않고, 끝난 뒤 마지막 글만 이어서 보낸다", async ({
    page,
  }) => {
    const hub = await open(page, "#/report/2026-12-07");
    // 첫 저장의 응답을 붙잡아 둔다(나중에 등록한 route가 먼저 받는다).
    let release = (): void => {};
    const held = new Promise<void>((resolve) => {
      release = resolve;
    });
    let first = true;
    await page.route("**/api/daily-reports/*/reflection", async (route) => {
      if (first) {
        first = false;
        await held;
      }
      await route.fallback();
    });
    const input = page.getByRole("textbox", { name: "회고" });

    await input.fill("첫 글");
    await input.blur();
    await expect(
      page.getByRole("status").filter({ hasText: "저장 중…" }),
    ).toBeVisible();
    await input.fill("중간 글");
    await input.blur();
    await input.fill("마지막 글");
    await input.blur();
    expect(hub.bodies).toEqual([]); // 첫 저장이 끝나기 전에는 더 보내지 않는다

    release();
    await expect(
      page.getByRole("status").filter({ hasText: "저장했어요." }),
    ).toBeVisible();
    expect(hub.bodies).toEqual([
      { reflection: "첫 글" },
      { reflection: "마지막 글" },
    ]);
  });

  test("저장 중에 화면을 떠나면 남은 글까지 차례로 저장하고, 돌아오면 그 글이 보인다", async ({
    page,
  }) => {
    const hub = await open(page, "#/report/2026-12-07");
    let release = (): void => {};
    const held = new Promise<void>((resolve) => {
      release = resolve;
    });
    let first = true;
    await page.route("**/api/daily-reports/*/reflection", async (route) => {
      if (first) {
        first = false;
        await held;
      }
      await route.fallback();
    });
    const tabs = page.getByRole("navigation", { name: "화면" });
    const input = page.getByRole("textbox", { name: "회고" });

    await input.fill("첫 글");
    await input.blur();
    await input.fill("떠나기 전 글");
    await tabs.getByRole("link", { name: "홈" }).click(); // 첫 저장이 끝나기 전에 떠난다
    await openReportFromMenu(page); // 같은 날(어제)로 돌아온다
    // 맡긴 저장이 끝날 때까지 조회하지 않는다 — 저장 전의 회고를 "저장된 글"로 알고 시작하지 않게.
    await expect(page.getByText("보고서를 불러오는 중…")).toBeVisible();
    expect(hub.bodies).toEqual([]);

    release();
    await expect(input).toHaveValue("떠나기 전 글");
    expect(hub.bodies).toEqual([
      { reflection: "첫 글" },
      { reflection: "떠나기 전 글" },
    ]);
    await expect(
      page.getByRole("button", { name: "회고 저장" }),
    ).toBeDisabled();
  });

  test("화면을 떠난 뒤 저장에 실패한 글은 돌아오면 되살려 알리고, 다시 저장할 수 있다", async ({
    page,
  }) => {
    const hub = await open(page, "#/report/2026-12-07");
    let release = (): void => {};
    const held = new Promise<void>((resolve) => {
      release = resolve;
    });
    let count = 0;
    await page.route("**/api/daily-reports/*/reflection", async (route) => {
      count += 1;
      if (count === 1) {
        await held;
        await route.abort("connectionrefused"); // 떠난 뒤에 실패한다
        return;
      }
      await route.fallback();
    });
    const tabs = page.getByRole("navigation", { name: "화면" });
    const input = page.getByRole("textbox", { name: "회고" });

    await input.fill("떠나기 전 글");
    await tabs.getByRole("link", { name: "홈" }).click();
    release();
    await openReportFromMenu(page);

    await expect(input).toHaveValue("떠나기 전 글");
    await expect(
      page.getByRole("status").filter({ hasText: "저장하지 못했어요" }),
    ).toBeVisible();
    const save = page.getByRole("button", { name: "회고 저장" });
    await expect(save).toBeEnabled();
    await save.click();
    await expect(
      page.getByRole("status").filter({ hasText: "저장했어요." }),
    ).toBeVisible();
    expect(hub.bodies).toEqual([{ reflection: "떠나기 전 글" }]);
  });

  test("hub가 꺼져 있으면 한국어로 알리고 다시 시도할 수 있다", async ({
    page,
  }) => {
    const state = defaultState();
    state.down = true;
    const hub = await open(page, "#/report/2026-12-07", state);
    await expect(
      page.getByText(/불러오지 못했습니다: hub에 닿지 못했습니다/),
    ).toBeVisible();

    hub.state.down = false;
    await page.getByRole("button", { name: "다시 시도" }).click();
    await expect(
      page.getByRole("article", { name: "공부 보고서" }),
    ).toBeVisible();
  });
});

test.describe("홈 알림 카드의 보고서 알림 설정", () => {
  test("받을 시각을 바꾸면 저장하고, 닫은 뒤 '설정'으로 포커스가 돌아온다", async ({
    page,
  }) => {
    const hub = await open(page, "");
    const card = page.getByRole("region", { name: "오늘의 알림" });
    await expect(card).toContainText(
      "매일 09:00에 어제 보고서가 준비됐다고 알려요.",
    );

    await card.getByRole("button", { name: "하루 보고서 알림 설정" }).click();
    const dialog = page.getByRole("dialog", { name: "하루 보고서 알림" });
    await dialog.getByLabel("받을 시각").fill("21:30");
    await dialog.getByRole("button", { name: "저장" }).click();

    await expect(dialog).toBeHidden();
    expect(hub.bodies).toEqual([{ enabled: true, send_time: "21:30" }]);
    await expect(card).toContainText(
      "매일 21:30에 어제 보고서가 준비됐다고 알려요.",
    );
    await expect(
      page.getByRole("button", { name: "하루 보고서 알림 설정" }),
    ).toBeFocused();
  });

  test("끄면 받을 시각은 잠기고, 카드는 꺼졌다고 알린다", async ({ page }) => {
    const hub = await open(page, "");
    await page.getByRole("button", { name: "하루 보고서 알림 설정" }).click();
    const dialog = page.getByRole("dialog", { name: "하루 보고서 알림" });

    await dialog.getByRole("checkbox").uncheck();
    await expect(dialog.getByLabel("받을 시각")).toBeDisabled();
    await dialog.getByRole("button", { name: "저장" }).click();

    await expect(dialog).toBeHidden();
    expect(hub.bodies).toEqual([{ enabled: false, send_time: "09:00" }]);
    await expect(
      page.getByRole("region", { name: "오늘의 알림" }),
    ).toContainText("꺼져 있어요");
  });
});
