// 목표 설정 화면(#/settings/goals)을 실제 브라우저로 확인한다 — 메뉴로 열기, 목표마다의 알림 규칙과 알림 에이전트 상태(보여 주기만),
// "알림 고치기"가 그 목표의 알림 구역으로 보내는 것.

import { expect, type Page, test } from "@playwright/test";

import { defaultState, type HubState, installFakeHub } from "./fakeHub.ts";

const NOW = new Date("2026-12-08T12:00:00+09:00");

async function open(page: Page, state: HubState = defaultState()) {
  await page.clock.install({ time: NOW });
  const hub = await installFakeHub(page, state);
  await page.goto("/#/settings/goals");
  await expect(
    page.getByRole("heading", { level: 1, name: "목표 설정" }),
  ).toBeVisible();
  return hub;
}

function withRules(): HubState {
  const state = defaultState();
  state.goals.push({ id: 2, name: "운동", processes: [] });
  state.rules = [
    {
      id: 1,
      goal_id: 1,
      target_process: null,
      deadline: "21:00",
      min_minutes: 30,
      weekdays: [0, 1, 2, 3, 4, 5, 6],
      enabled: true,
    },
    {
      id: 2,
      goal_id: 1,
      target_process: "Code.exe",
      deadline: "23:00",
      min_minutes: 60,
      weekdays: [0, 1, 2, 3, 4, 5, 6],
      enabled: false,
    },
  ];
  return state;
}

test("메뉴의 목표 설정으로 열고, 목표마다 알림 규칙(꺼진 것 포함)을 보인다", async ({
  page,
}) => {
  await page.clock.install({ time: NOW });
  await installFakeHub(page, withRules());
  await page.goto("/");
  await page.getByRole("button", { name: "메뉴" }).click();
  await page
    .getByRole("dialog", { name: "메뉴" })
    .getByRole("link", { name: "목표 설정" })
    .click();

  await expect(page).toHaveURL(/#\/settings\/goals$/);
  const study = page.getByRole("article", { name: "공부 알림" });
  await expect(study.getByRole("listitem")).toHaveText([
    "21:00까지 · 목표 전체 30분 · 매일",
    "23:00까지 · Code.exe 60분 · 매일 · 꺼짐",
  ]);
  await expect(page.getByRole("article", { name: "운동 알림" })).toContainText(
    "알림이 없어요.",
  );
  await expect(
    page.getByRole("region", { name: "알림 에이전트" }),
  ).toContainText("돌고 있어요");
  // 보여 주기만 한다 — 규칙을 고치거나 지우는 단추가 없다.
  await expect(
    page.getByRole("button", { name: /알림 (수정|삭제)/ }),
  ).toHaveCount(0);
  await page.getByRole("button", { name: "메뉴" }).click();
  await expect(
    page
      .getByRole("dialog", { name: "메뉴" })
      .getByRole("link", { name: "목표 설정" }),
  ).toHaveAttribute("aria-current", "page");
});

test("'알림 고치기'는 그 목표의 목표 화면을 알림 구역으로 연다", async ({
  page,
}) => {
  await open(page, withRules());

  await page.getByRole("link", { name: "공부 알림 고치기" }).click();

  await expect(page).toHaveURL(/#\/goal\/1\/alerts$/);
  await expect(
    page
      .getByRole("group", { name: "목표 구역" })
      .getByRole("button", { name: "알림" }),
  ).toHaveAttribute("aria-pressed", "true");
  await expect(
    page.getByRole("button", {
      name: "알림 수정: 21:00까지 · 목표 전체 30분 · 매일",
    }),
  ).toBeVisible();
});

test("기간이 끝난 목표는 알림이 가지 않는다고 알리고, 새 알림을 만들러 보내지 않는다", async ({
  page,
}) => {
  const state = withRules();
  state.goals.push({
    id: 3,
    name: "가을 독서",
    processes: [],
    start_date: "2026-09-01",
    end_date: "2026-11-30",
  });
  state.goals[0] = {
    ...state.goals[0],
    start_date: "2026-09-01",
    end_date: "2026-11-30",
  };
  await open(page, state);

  const study = page.getByRole("article", { name: "공부 알림" });
  await expect(study).toContainText("기간이 끝난 목표라 알림이 가지 않아요.");
  // 규칙이 있으면 보러 가는 길만, 없으면 길이 없다(만들어도 울리지 않는다).
  await expect(study.getByRole("link")).toHaveText("알림 보기");
  await expect(
    page.getByRole("article", { name: "가을 독서 알림" }).getByRole("link"),
  ).toHaveCount(0);
  await expect(
    page.getByRole("article", { name: "운동 알림" }).getByRole("link"),
  ).toHaveText("알림 만들기");
});

test("알림 에이전트가 멈추면 다음 갱신에 그렇다고 알린다", async ({ page }) => {
  const hub = await open(page, withRules());
  const agent = page.getByRole("region", { name: "알림 에이전트" });
  await expect(agent).toContainText("돌고 있어요");

  hub.state.notifierRunning = false;
  await page.clock.runFor(15_000);

  await expect(agent).toContainText("알림 에이전트가 멈춰 있어");
});

test("목표가 없으면 목표 화면으로 가는 길을 보인다", async ({ page }) => {
  const state = defaultState();
  state.goals = [];
  await open(page, state);

  await page.getByRole("button", { name: "목표 화면으로" }).click();
  await expect(page).toHaveURL(/#\/goals$/);
});
