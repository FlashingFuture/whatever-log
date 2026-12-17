// 컴포넌트 모음 화면(catalog.html)의 시험: 항목마다 기준 스크린샷과 견주고(모양이 바뀌면 사람이 보고 기준을 고친다),
// 접근성 검사(axe)를 돌린다. 기준 그림을 고치려면 `pnpm --filter ui exec playwright test --project catalog --update-snapshots`(docs/ui.md "컴포넌트 모음 화면").

import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

/** 모음 화면의 "지금"(src/catalog/fixtures.ts의 NOW와 같다). */
const NOW = new Date("2026-12-08T14:00:00+09:00");

async function openCatalog(page: Page, only?: string): Promise<void> {
  await page.clock.setFixedTime(NOW);
  // hub는 없다 — 아이콘·실행 목록 요청은 "없음"으로 답해 늘 같은 그림(첫 글자 칸)이 나오게 한다.
  await page.route("http://127.0.0.1:8787/**", (route) =>
    route.fulfill({
      status: 404,
      json: { error: { code: "not_found", message: "없음" } },
    }),
  );
  await page.goto(
    only === undefined ? "/catalog.html" : `/catalog.html?only=${only}`,
  );
  await expect(
    only === undefined
      ? page.getByRole("heading", { name: "컴포넌트 모음" })
      : page.locator(`#${only}`),
  ).toBeVisible();
  // 글꼴이 다 불러와진 뒤에 찍는다.
  await page.evaluate(() => document.fonts.ready);
}

test("항목마다 모양이 기준 스크린샷과 같다", async ({ page }) => {
  test.slow(); // 항목마다 따로 띄운다 — 항목이 늘면 기본 제한(30초)에 닿는다
  await openCatalog(page);
  const ids = await page
    .locator("[data-catalog-entry]:not([data-interactive])")
    .evaluateAll((sections) => sections.map((section) => section.id));
  expect(ids.length).toBeGreaterThan(0);
  // 항목마다 따로 띄워 찍는다(catalog/main.ts의 renderOnly — 다른 항목의 높이가 바뀌어도 위치가 같다).
  for (const id of ids) {
    await openCatalog(page, id);
    await expect.soft(page.locator(`#${id}`)).toHaveScreenshot(`${id}.png`);
  }
});

test("모달과 팝업의 모양이 기준 스크린샷과 같다", async ({ page }) => {
  await openCatalog(page, "overlays");
  await page.locator("[data-catalog=open-popover]").click();
  await expect
    .soft(page.getByRole("dialog", { name: "보기 팝업" }))
    .toHaveScreenshot("popover.png");
  await page.keyboard.press("Escape");
  await page.locator("[data-catalog=open-modal]").click();
  await expect
    .soft(page.getByRole("dialog", { name: "보기 모달" }))
    .toHaveScreenshot("modal.png");
});

test("창(동기화·계정 삭제·하루 보고서 알림)의 모양이 기준과 같고 접근성 검사에 걸리지 않는다", async ({
  page,
}) => {
  test.slow(); // 창마다 열고 찍고 axe를 돌린다
  await openCatalog(page, "dialogs");
  // 여는 단추를 화면에서 찾는다 — 창을 dialogs 항목에 더하고 여기 적기를 잊어도 빠지지 않게.
  const ids = await page
    .locator("#dialogs [data-catalog^=open-]")
    .evaluateAll((buttons) =>
      buttons.map((button) => button.getAttribute("data-catalog") ?? ""),
    );
  expect(ids.length).toBeGreaterThan(0);
  for (const id of ids) {
    await page.locator(`[data-catalog=${id}]`).click();
    const dialog = page.locator("dialog[open]");
    await expect(dialog).toBeVisible();
    await page.evaluate(() => document.fonts.ready);
    await expect
      .soft(dialog)
      .toHaveScreenshot(`${id.replace("open-", "dialog-")}.png`);
    const results = await new AxeBuilder({ page })
      .include("dialog[open]")
      .analyze();
    expect
      .soft(
        results.violations.map(
          (violation) => `${id}: ${violation.id} — ${violation.help}`,
        ),
      )
      .toEqual([]);
    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
  }
});

test("접근성 검사(axe)에 걸리는 것이 없다", async ({ page }) => {
  // 목표 고르기의 이웃 글자는 옅어졌다 진해지는 움직임이다 — 움직임 줄이기에서 멈춘 색(실제 대비)으로 잰다.
  await page.emulateMedia({ reducedMotion: "reduce" });
  await openCatalog(page);
  const results = await new AxeBuilder({ page })
    // 모음 화면은 같은 컴포넌트를 여러 모습으로 늘어놓아 이름이 같은 영역이 생긴다(실제 화면에는 하나씩 있다).
    .disableRules(["landmark-unique"])
    .analyze();
  const found = results.violations.map(
    (violation) =>
      `${violation.id}(${violation.impact}): ${violation.help} — ${violation.nodes
        .slice(0, 3)
        .map((node) => node.target.join(" "))
        .join(", ")}`,
  );
  expect(found).toEqual([]);
});

test("한 문서 안에서 id가 겹치지 않는다(라벨이 다른 칸에 이어지지 않게)", async ({
  page,
}) => {
  await openCatalog(page);
  const duplicated = await page.evaluate(() => {
    const counts = new Map<string, number>();
    for (const element of document.querySelectorAll("[id]")) {
      counts.set(element.id, (counts.get(element.id) ?? 0) + 1);
    }
    return [...counts].filter(([, count]) => count > 1).map(([id]) => id);
  });
  expect(duplicated).toEqual([]);
});
