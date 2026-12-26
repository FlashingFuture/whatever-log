// 목표 화면(목표 하나)과 프로세스 상세의 동작을 실제 브라우저로 확인한다(화면 개편 #3의 안전망 — docs/versions/1.0.0.md "화면 적용 순서").
// 화면 모양이 아니라 사용자가 하는 일(주소로 열기·목표 넘기기·연결·알림 규칙·지우기·실행 목록)을 본다.

import { expect, type Page, test } from "@playwright/test";

import {
  defaultState,
  expectLaunchButton,
  type HubState,
  installFakeHub,
} from "./fakeHub.ts";

const NOW = new Date("2026-12-08T12:00:00+09:00");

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

/** 목표 줄의 구역 탭을 누른다. */
async function openPart(page: Page, name: "현황" | "연결" | "알림") {
  await page
    .getByRole("group", { name: "목표 구역" })
    .getByRole("button", { name })
    .click();
}

test.describe("목표 화면", () => {
  test("목표 주소로 열면 그 목표의 이름과, 연결한 것만 차트에 보인다", async ({
    page,
  }) => {
    await open(page, "#/goal/1");

    await expect(
      page.getByRole("heading", { level: 1, name: "공부" }),
    ).toBeVisible();
    await expect(page.getByRole("link", { name: /^Code\.exe / })).toBeVisible();
    await expect(page.getByRole("link", { name: /^chrome\.exe / })).toHaveCount(
      0,
    );
  });

  test("연결한 사이트 칸의 ▶는 그 사이트를 그 브라우저로 열어 달라고 hub에 요청한다", async ({
    page,
  }) => {
    const state = defaultState();
    state.goals[0].sites = [
      { browser: "chrome.exe", domain: "docs.python.org" },
    ];
    const hub = await open(page, "#/goal/1", state);
    const open_ = page.getByRole("button", {
      name: "docs.python.org을(를) chrome.exe로 열기",
    });
    await expectLaunchButton(page, open_);
    await open_.click();

    await expect(
      page.getByText("chrome.exe로 docs.python.org을(를) 열었어요."),
    ).toBeVisible();
    expect(hub.requests).toContain("POST /api/sites/open");
    expect(hub.bodies.at(-1)).toEqual({
      browser: "chrome.exe",
      domain: "docs.python.org",
    });
  });

  test("브라우저가 실행할 수 없는 것이면 사이트 칸에 ▶가 없다", async ({
    page,
  }) => {
    const state = defaultState();
    state.goals[0].sites = [
      { browser: "chrome.exe", domain: "docs.python.org" },
    ];
    state.launchable = ["Code.exe"];
    await open(page, "#/goal/1", state);
    await expect(
      page.getByRole("link", { name: /docs\.python\.org \(chrome\.exe\)/ }),
    ).toBeVisible();
    // 실행 가능 목록이 늦게 오면 단추가 모두 빠진 채 그려진다 — 프로세스의 ▶가 생긴 뒤(목록을 받은 뒤)에 사이트 ▶가 없는지 본다.
    await expectLaunchButton(
      page,
      page.getByRole("button", { name: "Code.exe 실행" }),
    );
    await expect(page.getByRole("button", { name: /로 열기$/ })).toHaveCount(0);
  });

  test("없는 목표 주소는 찾을 수 없다고 알리고 홈으로 가는 길을 준다", async ({
    page,
  }) => {
    await open(page, "#/goal/99");

    await expect(page.getByText("목표를 찾을 수 없어요")).toBeVisible();
    // 알림·보고서 구역은 hub의 404를 오류로 보이지 않고 비운다.
    await expect(page.getByRole("button", { name: "다시 시도" })).toHaveCount(
      0,
    );
    await page.getByRole("link", { name: "홈으로" }).click();
    await expect(page.getByRole("link", { name: /^Code\.exe / })).toBeVisible();
    expect(new URL(page.url()).hash).toBe("#/");
  });

  test("없는 목표의 구역 주소(지운 목표의 북마크)로 열면 그 목표의 규칙·일정을 묻지 않는다", async ({
    page,
  }) => {
    const hub = await open(page, "#/goal/99/alerts");

    await expect(page.getByText("목표를 찾을 수 없어요")).toBeVisible();
    await expect(page.getByRole("group", { name: "목표 구역" })).toHaveCount(0);
    expect(hub.requests).toContain("GET /api/goals");
    expect(
      hub.requests.filter((r) => r.startsWith("GET /api/goals/99/")),
    ).toEqual([]);
  });

  test("화면을 연 사이 다른 곳이 목표를 고쳤어도, 연결을 바꾸면 그 변경을 지우지 않고 얹는다", async ({
    page,
  }) => {
    const hub = await open(page, "#/goal/1");
    await openPart(page, "연결");
    await expect(
      page.getByRole("button", { name: "chrome.exe 연결", exact: true }),
    ).toBeVisible();
    // 다른 창(또는 동기화)이 그사이 연결을 하나 더하고 판을 올렸다.
    const goal = hub.state.goals.find((row) => row.id === 1);
    if (goal === undefined) throw new Error("시험 준비: 목표 1이 없어요");
    goal.processes = [...goal.processes, "Slack.exe"];
    goal.revision = 2;

    await page
      .getByRole("button", { name: "chrome.exe 연결", exact: true })
      .click();

    await expect(
      page.getByRole("button", { name: "chrome.exe 연결 해제" }),
    ).toBeVisible();
    expect(hub.bodies.at(-1)).toMatchObject({
      base_revision: 2,
      processes: expect.arrayContaining([
        "Code.exe",
        "Slack.exe",
        "chrome.exe",
      ]),
    });
    expect(goal.revision).toBe(3);
  });

  test("연결 구역에서 프로세스를 연결하면 저장하고, 현황 차트에 나타난다", async ({
    page,
  }) => {
    const hub = await open(page, "#/goal/1");

    await openPart(page, "연결");
    await page
      .getByRole("button", { name: "chrome.exe 연결", exact: true })
      .click();
    await expect(
      page.getByRole("button", { name: "chrome.exe 연결 해제" }),
    ).toBeVisible();
    expect(hub.requests).toContain("PUT /api/goals/1");
    expect(hub.bodies.at(-1)).toMatchObject({
      processes: expect.arrayContaining(["Code.exe", "chrome.exe"]),
    });

    await openPart(page, "현황");
    await expect(
      page.getByRole("link", { name: /^chrome\.exe / }),
    ).toBeVisible();
  });

  test("요약의 '연결 관리'는 연결 구역을 연다", async ({ page }) => {
    await open(page, "#/goal/1");

    await page.getByRole("button", { name: "연결 관리" }).click();

    await expect(
      page.getByRole("button", { name: "chrome.exe 연결", exact: true }),
    ).toBeVisible();
    await expect(
      page
        .getByRole("group", { name: "목표 구역" })
        .getByRole("button", { name: "연결" }),
    ).toHaveAttribute("aria-pressed", "true");
  });

  test("알림 규칙을 더하면 저장하고 목록에 보인다", async ({ page }) => {
    const hub = await open(page, "#/goal/1");

    await openPart(page, "알림");
    await page.getByRole("button", { name: "알림 추가" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("마감 시각").fill("21:30");
    await dialog.getByLabel("이 시간(분) 이상 못 하면 알림").fill("45");
    await dialog.getByRole("button", { name: "만들기" }).click();

    await expect(dialog).toHaveCount(0);
    expect(hub.requests).toContain("POST /api/goals/1/alerts");
    expect(hub.bodies.at(-1)).toMatchObject({
      deadline: "21:30",
      min_minutes: 45,
      enabled: true,
    });
    await expect(page.getByText(/21:30/)).toBeVisible();
  });

  test("다른 창이 먼저 고친 알림을 저장하면 폼에 그렇다고 알리고, 다시 열면 바뀐 내용으로 열어 저장할 수 있다", async ({
    page,
  }) => {
    const state = defaultState();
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
    ];
    await open(page, "#/goal/1/alerts", state);
    const edit = (deadline: string) =>
      page.getByRole("button", {
        name: new RegExp(`^알림 수정: ${deadline}까지`),
      });
    await edit("21:00").click();
    // 폼을 연 사이 다른 창이 마감을 바꿨다.
    Object.assign(state.rules[0], { deadline: "22:00", revision: 2 });
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("이 시간(분) 이상 못 하면 알림").fill("45");
    await dialog.getByRole("button", { name: "저장" }).click();

    await expect(
      dialog.getByText(/다른 창에서 이 알림을 먼저 고쳤어요/),
    ).toBeVisible();
    expect(state.rules[0]).toMatchObject({
      deadline: "22:00",
      min_minutes: 30,
    });

    await dialog.getByRole("button", { name: "취소" }).click();
    await edit("22:00").click();
    await expect(dialog.getByLabel("마감 시각")).toHaveValue("22:00");
    await dialog.getByLabel("이 시간(분) 이상 못 하면 알림").fill("45");
    await dialog.getByRole("button", { name: "저장" }).click();

    await expect(dialog).toHaveCount(0);
    expect(state.rules[0]).toMatchObject({
      deadline: "22:00",
      min_minutes: 45,
      revision: 3,
    });
  });

  test("구역이 붙은 주소로 열면 그 구역을 열고, 구역을 바꾸면 주소도 바뀐다(기록은 늘지 않는다)", async ({
    page,
  }) => {
    await open(page, "#/goal/1/alerts");
    const part = (name: string) =>
      page
        .getByRole("group", { name: "목표 구역" })
        .getByRole("button", { name });

    await expect(part("알림")).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByRole("button", { name: "알림 추가" })).toBeVisible();
    const historyLength = await page.evaluate(() => history.length);

    await openPart(page, "연결");
    expect(new URL(page.url()).hash).toBe("#/goal/1/links");
    await openPart(page, "현황");
    expect(new URL(page.url()).hash).toBe("#/goal/1");
    expect(await page.evaluate(() => history.length)).toBe(historyLength);

    // 새로 고쳐도 보던 구역으로 연다.
    await openPart(page, "알림");
    await page.reload();
    await expect(part("알림")).toHaveAttribute("aria-pressed", "true");
  });

  test("캐러셀로 목표를 넘기면 주소가 바뀌고(기록은 늘지 않는다), 보던 구역은 그대로다", async ({
    page,
  }) => {
    const state = defaultState();
    state.goals.push({
      id: 2,
      name: "운동",
      processes: [],
      active_seconds: 0,
      target_minutes: 30,
    });
    await open(page, "#/goal/1", state);
    await expect(
      page.getByRole("heading", { level: 1, name: "공부" }),
    ).toBeVisible();
    const historyLength = await page.evaluate(() => history.length);

    await openPart(page, "알림");
    await page.getByRole("button", { name: /^다음 목표/ }).click();

    await expect(
      page.getByRole("heading", { level: 1, name: "운동" }),
    ).toBeVisible();
    expect(new URL(page.url()).hash).toBe("#/goal/2/alerts"); // 보던 구역도 주소에 남는다
    await expect(
      page
        .getByRole("group", { name: "목표 구역" })
        .getByRole("button", { name: "알림" }),
    ).toHaveAttribute("aria-pressed", "true");

    await page.getByRole("button", { name: /^다음 목표/ }).click();
    await expect(
      page.getByRole("heading", { level: 1, name: "목표 전체" }),
    ).toBeVisible();
    expect(new URL(page.url()).hash).toBe("#/goals");
    await expect(page.getByRole("group", { name: "목표 구역" })).toHaveCount(0);
    expect(await page.evaluate(() => history.length)).toBe(historyLength);

    // 목표 전체를 지나 다시 목표로 와도 보던 구역(알림)이 열린다.
    await page.getByRole("button", { name: /^다음 목표/ }).click();
    await expect(
      page.getByRole("heading", { level: 1, name: "공부" }),
    ).toBeVisible();
    await expect(
      page
        .getByRole("group", { name: "목표 구역" })
        .getByRole("button", { name: "알림" }),
    ).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByRole("button", { name: "알림 추가" })).toBeVisible();
  });

  test("연결 구역을 연 채 목표 이름을 고친 뒤 연결해도 고친 이름이 되돌아가지 않는다", async ({
    page,
  }) => {
    const hub = await open(page, "#/goal/1");
    await openPart(page, "연결");
    await expect(
      page.getByRole("button", { name: "chrome.exe 연결", exact: true }),
    ).toBeVisible();

    await page.getByRole("button", { name: "공부 고치기" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("이름").fill("독서");
    await dialog.getByRole("button", { name: "저장" }).click();
    await expect(dialog).toHaveCount(0);
    await expect(
      page.getByRole("heading", { level: 1, name: "독서" }),
    ).toBeVisible();

    await page
      .getByRole("button", { name: "chrome.exe 연결", exact: true })
      .click();
    await expect(
      page.getByRole("button", { name: "chrome.exe 연결 해제" }),
    ).toBeVisible();
    expect(hub.bodies.at(-1)).toMatchObject({
      name: "독서",
      processes: expect.arrayContaining(["Code.exe", "chrome.exe"]),
    });
  });

  test("구역을 보는 중에 목표가 지워지면(다른 곳에서) 찾을 수 없다고 알린다", async ({
    page,
  }) => {
    const hub = await open(page, "#/goal/1");
    await openPart(page, "알림");
    await expect(page.getByRole("button", { name: "알림 추가" })).toBeVisible();

    hub.state.goals = [];
    await page.clock.runFor(15_000);

    await expect(page.getByText("목표를 찾을 수 없어요")).toBeVisible();
    await expect(page.getByRole("button", { name: "알림 추가" })).toHaveCount(
      0,
    );
    await expect(page.getByRole("group", { name: "목표 구역" })).toHaveCount(0);
  });

  test("연결이 없으면 '연결하기'로 연결 구역을 열고, 갱신 뒤에도 그 단추에 포커스가 남는다", async ({
    page,
  }) => {
    const state = defaultState();
    state.goals[0].processes = [];
    const hub = await open(page, "#/goal/1", state);
    const link = page.getByRole("button", { name: "연결하기" });
    await link.focus();

    const before = hub.requests.filter((r) => r === "GET /api/usage").length;
    await page.clock.runFor(15_000);
    await expect
      .poll(() => hub.requests.filter((r) => r === "GET /api/usage").length)
      .toBeGreaterThan(before);
    await page.clock.runFor(1_000);
    await expect(link).toBeFocused();

    await link.click();
    await expect(
      page.getByRole("button", { name: "Code.exe 연결", exact: true }),
    ).toBeVisible();
  });

  test("15초 갱신 뒤에도 목표 줄의 단추와 구역 탭에 포커스가 남는다", async ({
    page,
  }) => {
    const hub = await open(page, "#/goal/1");
    await expect(page.getByRole("link", { name: /^Code\.exe / })).toBeVisible();
    const tab = page
      .getByRole("group", { name: "목표 구역" })
      .getByRole("button", { name: "알림" });
    const remove = page.getByRole("button", { name: "공부 지우기" });

    for (const target of [remove, tab]) {
      await target.focus();
      const before = hub.requests.filter((r) => r === "GET /api/goals").length;
      await page.clock.runFor(15_000);
      await expect
        .poll(() => hub.requests.filter((r) => r === "GET /api/goals").length)
        .toBeGreaterThan(before);
      await page.clock.runFor(1_000); // 받은 목록으로 다시 그리는 것까지
      await expect(target).toBeFocused();
    }
  });

  test("목표를 지우면 목표 전체로 돌아간다", async ({ page }) => {
    const hub = await open(page, "#/goal/1");

    await page.getByRole("button", { name: "공부 지우기" }).click();
    await page
      .getByRole("dialog")
      .getByRole("button", { name: "삭제" })
      .click();

    await expect(page.getByRole("dialog")).toHaveCount(0);
    expect(hub.requests).toContain("DELETE /api/goals/1");
    await expect(
      page.getByRole("heading", { level: 1, name: "목표 전체" }),
    ).toBeVisible();
    expect(new URL(page.url()).hash).toBe("#/goals");
  });
});

test.describe("목표 화면의 보고서", () => {
  const YESTERDAY = "GET /api/daily-reports/2026-12-07";

  /** 구간 이동의 라벨을 눌러 조회 단위를 바꾼다. */
  async function chooseUnit(page: Page, unit: "일" | "주" | "월") {
    // 구간 라벨(지금 보는 날짜) — 누르면 구간 선택 팝업이 열린다.
    await page.getByRole("button", { name: /^2026년 12월/ }).click();
    await page
      .getByRole("dialog", { name: "구간 선택" })
      .getByRole("group", { name: "조회 단위" })
      .getByRole("button", { name: unit })
      .click();
  }

  test("주 구간이면 이번 주 어제까지의 구간 보고서를 보이고, 15초 갱신마다 다시 묻지 않는다", async ({
    page,
  }) => {
    const hub = await open(page, "#/goal/1");
    await chooseUnit(page, "주");
    const report = page.getByRole("region", { name: "보고서" });

    await expect(
      report.getByRole("heading", {
        name: "이번 주 보고서 (어제까지) (이 PC)",
      }),
    ).toBeVisible();
    const card = report.getByRole("article", { name: "공부 보고서" });
    await expect(card).toContainText("1시간 42분"); // 12월 7일(월) 하루치
    await expect(card).toContainText("0일 / 1일");
    expect(hub.requests).toContain("GET /api/period-reports");

    const asked = hub.requests.filter(
      (r) => r === "GET /api/period-reports",
    ).length;
    const usageCalls = hub.requests.filter(
      (r) => r === "GET /api/usage",
    ).length;
    await page.clock.runFor(15_000);
    await expect
      .poll(() => hub.requests.filter((r) => r === "GET /api/usage").length)
      .toBeGreaterThan(usageCalls);
    expect(
      hub.requests.filter((r) => r === "GET /api/period-reports"),
    ).toHaveLength(asked);

    await report.getByRole("link", { name: "하루씩 보기" }).click();
    expect(new URL(page.url()).hash).toBe("#/report/2026-12-07");
  });

  test("구간 보고서가 늦게 와도 그사이의 갱신은 같은 구간을 다시 묻지 않는다", async ({
    page,
  }) => {
    // 12월 20일 — 이번 달 보고서는 19일 치라 시간 제한(60초)이 15초 갱신보다 길다.
    await page.clock.install({ time: new Date("2026-12-20T12:00:00+09:00") });
    const hub = await installFakeHub(page, defaultState());
    // 처음 여는 긴 구간은 hub가 없는 날을 작성해 느릴 수 있다 — 응답을 붙잡아 둔다.
    let asked = 0;
    let release = () => {};
    const released = new Promise<void>((resolve) => {
      release = resolve;
    });
    await page.route(
      "http://127.0.0.1:8787/api/period-reports*",
      async (route) => {
        asked += 1;
        await released;
        await route.fallback();
      },
    );
    await page.goto("/#/goal/1");
    await chooseUnit(page, "월");
    await expect.poll(() => asked).toBe(1);
    // 늦은 보고서는 잠깐(300ms)만 기다리고 "불러오는 중"으로 둔다.
    await page.clock.runFor(300);
    const report = page.getByRole("region", { name: "보고서" });
    await expect(report).toContainText("불러오는 중");

    for (const _ of [1, 2, 3]) {
      const usageCalls = hub.requests.filter(
        (r) => r === "GET /api/usage",
      ).length;
      await page.clock.runFor(15_000);
      await expect
        .poll(() => hub.requests.filter((r) => r === "GET /api/usage").length)
        .toBeGreaterThan(usageCalls);
    }
    expect(asked).toBe(1);

    release();
    await expect(
      report.getByRole("heading", {
        name: "이번 달 보고서 (어제까지) (이 PC)",
      }),
    ).toBeVisible();
    await expect(report).not.toContainText("불러오는 중");
    // 실패가 아니라 받은 보고서로 바뀌었다.
    await expect(
      report.getByRole("article", { name: "공부 보고서" }),
    ).toContainText("1시간 42분");
  });

  test("지난 구간의 보고서를 받지 못하면 잠시 뒤 다시 받는다", async ({
    page,
  }) => {
    await open(page, "#/goal/1");
    await chooseUnit(page, "월");
    await page.keyboard.press("Escape"); // 구간 선택 팝업을 닫는다
    // 지난달(11월)은 15초 갱신이 없다 — 첫 요청만 실패시킨다.
    let asked = 0;
    await page.route(
      "http://127.0.0.1:8787/api/period-reports?start=2026-11-01*",
      async (route) => {
        asked += 1;
        if (asked === 1) {
          await route.fulfill({
            status: 503,
            contentType: "application/json",
            body: JSON.stringify({
              error: { code: "unavailable", message: "잠시 쓸 수 없어요" },
            }),
          });
          return;
        }
        await route.fallback();
      },
    );
    await page.getByRole("button", { name: "이전", exact: true }).click();
    const report = page.getByRole("region", { name: "보고서" });
    await expect(
      report.getByRole("heading", {
        name: "11월 1일 ~ 11월 30일 보고서 (이 PC)",
      }),
    ).toBeVisible();
    await expect(report).toContainText("보고서를 불러오지 못했어요");
    expect(asked).toBe(1);

    await page.clock.runFor(15_000);
    await expect(report).not.toContainText("보고서를 불러오지 못했어요");
    await expect(
      report.getByRole("heading", {
        name: "11월 1일 ~ 11월 30일 보고서 (이 PC)",
      }),
    ).toBeVisible();
    expect(asked).toBe(2);
  });

  test("보고서가 자리를 화면에 붙이기 전에(사이트 조회를 기다리는 동안) 와도 보인다", async ({
    page,
  }) => {
    const state = defaultState();
    state.goals[0].sites = [
      { browser: "chrome.exe", domain: "docs.python.org" },
    ];
    await open(page, "#/goal/1", state);
    await expect(page.getByRole("region", { name: "보고서" })).toBeVisible();

    // 보고서와 사이트 조회를 붙잡아, 보고서가 먼저 오고 사이트가 나중에 오게 한다.
    const gates = { report: () => {}, sites: () => {} };
    const reportGate = new Promise<void>((resolve) => {
      gates.report = resolve;
    });
    const sitesGate = new Promise<void>((resolve) => {
      gates.sites = resolve;
    });
    let reportServed = false;
    await page.route(
      "http://127.0.0.1:8787/api/period-reports*",
      async (route) => {
        await reportGate;
        await route.fallback();
        reportServed = true;
      },
    );
    await page.route("http://127.0.0.1:8787/api/sites*", async (route) => {
      await sitesGate;
      await route.fallback();
    });
    await chooseUnit(page, "주");
    await page.keyboard.press("Escape");
    await page.clock.runFor(300); // 보고서를 300ms 기다리고 "불러오는 중" 자리를 만든다
    gates.report();
    await expect.poll(() => reportServed).toBe(true);
    gates.sites();

    const report = page.getByRole("region", { name: "보고서" });
    await expect(
      report.getByRole("heading", {
        name: "이번 주 보고서 (어제까지) (이 PC)",
      }),
    ).toBeVisible();
    await expect(
      report.getByRole("article", { name: "공부 보고서" }),
    ).toContainText("1시간 42분");
  });

  test("월요일에는 이번 주에 끝난 날이 없어 지난주 보고서를 보이고 그렇다고 적는다", async ({
    page,
  }) => {
    const state = defaultState();
    state.reportWindow = { first_day: "2026-10-08", last_day: "2026-12-06" };
    state.reports = {
      "2026-12-05": state.reports["2026-12-07"],
    };
    await page.clock.install({ time: new Date("2026-12-07T12:00:00+09:00") });
    await installFakeHub(page, state);
    await page.goto("/#/goal/1");
    await chooseUnit(page, "주");
    const report = page.getByRole("region", { name: "보고서" });

    await expect(
      report.getByRole("heading", { name: "지난주 보고서 (이 PC)" }),
    ).toBeVisible();
    await expect(report).toContainText(
      "이번 주는 아직 끝난 날이 없어 지난주 보고서를 보여요.",
    );
    await expect(
      report.getByRole("article", { name: "공부 보고서" }),
    ).toBeVisible();
  });

  test("오늘을 보면 오른쪽 아래에 어제 보고서(이 PC)가 있고, 15초 갱신마다 다시 묻지 않으며, 보고서 화면으로 간다", async ({
    page,
  }) => {
    const hub = await open(page, "#/goal/1");
    const report = page.getByRole("region", { name: "보고서" });

    await expect(
      report.getByRole("heading", { name: "어제 · 12월 7일 보고서 (이 PC)" }),
    ).toBeVisible();
    await expect(
      report.getByRole("article", { name: "공부 보고서" }),
    ).toBeVisible();

    const usageCalls = hub.requests.filter(
      (r) => r === "GET /api/usage",
    ).length;
    await page.clock.runFor(15_000);
    await expect
      .poll(() => hub.requests.filter((r) => r === "GET /api/usage").length)
      .toBeGreaterThan(usageCalls);
    expect(hub.requests.filter((r) => r === YESTERDAY)).toHaveLength(1);

    await report.getByRole("link", { name: "보고서 화면에서 보기" }).click();
    expect(new URL(page.url()).hash).toBe("#/report/2026-12-07");
  });

  test("목표 전체에서는 그날의 모든 목표 칸을, 지난 날을 고르면 그날 보고서를 보인다", async ({
    page,
  }) => {
    await open(page, "#/goals");
    const report = page.getByRole("region", { name: "보고서" });
    await expect(
      report.getByRole("article", { name: "공부 보고서" }),
    ).toBeVisible();

    // 구간을 하루씩 앞으로: 12월 7일(어제 보고서 그대로) → 12월 6일(보고서 없는 날).
    await page.keyboard.press("ArrowLeft");
    await expect(
      report.getByRole("heading", { name: "어제 · 12월 7일 보고서 (이 PC)" }),
    ).toBeVisible();
    await page.keyboard.press("ArrowLeft");
    await expect(
      report.getByRole("heading", { name: "12월 6일 (일) 보고서 (이 PC)" }),
    ).toBeVisible();
    await expect(report.getByText("이날은 보고서가 없어요.")).toBeVisible();
  });
});

test.describe("프로세스 상세", () => {
  test("칸별 차트를 보이고, 실행 목록에서 숨기면 저장한다", async ({
    page,
  }) => {
    const hub = await open(page, "#/process/Code.exe");

    await expect(
      page.getByRole("heading", { level: 1, name: "Code.exe" }),
    ).toBeVisible();
    await page.getByRole("button", { name: "실행 목록에서 숨기기" }).click();
    await expect(
      page.getByRole("button", { name: "실행 단추 다시 보이기" }),
    ).toBeVisible();
    expect(hub.requests).toContain(
      "POST /api/processes/Code.exe/launch-visibility",
    );
    expect(hub.bodies.at(-1)).toEqual({ hidden: true });
  });

  test("브라우저는 사이트별 사용 시간을 차트 아래에 보인다", async ({
    page,
  }) => {
    await open(page, "#/process/chrome.exe");

    await expect(page.getByRole("heading", { name: "사이트별" })).toBeVisible();
    await expect(page.getByText("docs.python.org")).toBeVisible();
    await expect(page.getByText("github.com")).toBeVisible();
  });

  test("프로세스 연결에서 목표를 고르면 그 목표에 연결한다", async ({
    page,
  }) => {
    const hub = await open(page, "#/process/chrome.exe");

    await page.getByRole("button", { name: "프로세스 연결" }).click();
    await page
      .getByRole("dialog")
      .getByRole("button", { name: /공부/ })
      .first()
      .click();

    await expect.poll(() => hub.requests).toContain("PUT /api/goals/1");
    expect(hub.bodies.at(-1)).toMatchObject({
      processes: expect.arrayContaining(["Code.exe", "chrome.exe"]),
    });
  });
});
