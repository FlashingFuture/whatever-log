// 화면 시험용 가짜 hub: 화면이 http://127.0.0.1:8787로 보내는 요청을 Playwright가 가로채 정해 둔 응답을 준다(docs/ui.md "지켜야 할 화면 동작").
// 시험이 보는 것은 화면의 동작(갱신·포커스·모달·빈 상태)이라, hub 자체는 파이썬 시험이 따로 다룬다. 가짜라서 "hub 꺼짐"·"늦은 응답"을 마음대로 만든다.

import { expect, type Locator, type Page, type Route } from "@playwright/test";

import { answer } from "./fakeHub/answers.ts";
import { defaultState, HubFailure, type HubState } from "./fakeHub/state.ts";
import { write } from "./fakeHub/writes.ts";

export {
  type AccountRow,
  type AlertRow,
  defaultState,
  type GoalRow,
  type HubState,
  type MailRow,
  type ProcessRow,
  type ReportGoalRow,
  type ReportRow,
  type RuleRow,
} from "./fakeHub/state.ts";

const HUB = "http://127.0.0.1:8787";

/** 화면의 origin에 맞춘 CORS 헤더(진짜 hub처럼 허용된 origin만 그대로 돌려준다). */
function cors(route: Route): Record<string, string> {
  const origin = route.request().headers().origin ?? "";
  return origin
    ? { "access-control-allow-origin": origin, vary: "Origin" }
    : {};
}

/** answer·write가 던진 HubFailure를 hub의 오류 응답으로 답한다(다른 예외는 시험의 실수라 그대로 던진다). */
async function fail(route: Route, error: unknown): Promise<void> {
  if (!(error instanceof HubFailure)) {
    throw error;
  }
  await route.fulfill({
    status: error.status,
    headers: { ...cors(route), "content-type": "application/json" },
    body: JSON.stringify({
      error: { code: error.code, message: error.message },
    }),
  });
}

/** 가짜 hub를 페이지에 붙인다. 돌려준 상태를 시험 중에 바꾸면 다음 요청부터 그 값으로 답한다. 받은 요청(메서드 + 경로)도 기록한다. */
/**
 * 고른 주소의 요청을 `recover()` 전까지는 hub에 닿지 못한 것처럼 끊고, 그 뒤의 요청(다시 시도)은 `release()`까지 붙잡는다.
 * 다시 시도를 누르면 응답을 기다리는 동안 "불러오는 중"이 보이는지 볼 때 쓴다(붙잡은 요청은 풀면 가짜 hub가 답한다).
 */
export async function failUntilRecovered(
  page: Page,
  matches: (url: URL) => boolean,
): Promise<{ recover: () => void; release: () => void }> {
  let failing = true;
  let release: () => void = () => {};
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route(matches, async (route) => {
    if (failing) {
      await route.abort();
      return;
    }
    await held;
    await route.fallback();
  });
  return {
    recover: () => {
      failing = false;
    },
    release,
  };
}

export async function installFakeHub(
  page: Page,
  state: HubState = defaultState(),
): Promise<{ state: HubState; requests: string[]; bodies: unknown[] }> {
  const requests: string[] = [];
  // 쓰기 요청의 본문(받은 순서). 시험이 "무엇을 저장하려 했는지"를 확인한다.
  const bodies: unknown[] = [];
  await page.route(`${HUB}/**`, async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    requests.push(`${request.method()} ${url.pathname}`);
    if (state.down) {
      await route.abort("connectionrefused");
      return;
    }
    if (request.method() === "OPTIONS") {
      await route.fulfill({
        status: 204,
        headers: {
          ...cors(route),
          "access-control-allow-methods": "GET, POST, PUT, DELETE",
          "access-control-allow-headers": "Content-Type",
        },
      });
      return;
    }
    if (request.method() !== "GET") {
      bodies.push(request.postDataJSON());
      let written: unknown;
      try {
        written = write(
          state,
          request.method(),
          url.pathname,
          request.postDataJSON(),
        );
      } catch (error) {
        await fail(route, error);
        return;
      }
      if (written === undefined) {
        await route.fulfill({ status: 204, headers: cors(route) });
      } else {
        await route.fulfill({
          status: 200,
          headers: { ...cors(route), "content-type": "application/json" },
          body: JSON.stringify(written),
        });
      }
      return;
    }
    let body: unknown;
    try {
      body = answer(state, url);
    } catch (error) {
      await fail(route, error);
      return;
    }
    if (body === undefined) {
      await route.fulfill({
        status: 404,
        headers: { ...cors(route), "content-type": "application/json" },
        body: JSON.stringify({
          error: {
            code: "not_found",
            message:
              "화면 서버가 모르는 요청이에요. whatever.log를 완전히 종료했다가 다시 실행해 주세요.",
          },
        }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      headers: { ...cors(route), "content-type": "application/json" },
      body: JSON.stringify(body),
    });
  });
  return { state, requests, bodies };
}

/**
 * 실행 단추(▶)가 하나 그려질 때까지 기다린다. 화면은 실행 가능 목록을 잠깐(300ms, LaunchButton)만 기다리고 늦으면 단추 없이 그린 뒤 다음 갱신에
 * 채운다 — 시험을 여럿 함께 돌리면 그보다 늦을 수 있어, 아직 없으면 15초 갱신을 앞당겨 다시 그리게 한다(앱이 정한 동작 그대로).
 */
export async function expectLaunchButton(page: Page, button: Locator) {
  await expect(async () => {
    if ((await button.count()) === 0) {
      await page.clock.runFor(15_000);
    }
    await expect(button).toHaveCount(1, { timeout: 1_000 });
  }).toPass({ timeout: 20_000 });
}

/** 창을 내리거나 다른 탭을 본 것처럼 화면의 보임을 바꾼다(document.visibilityState를 덮고 visibilitychange를 낸다). */
export async function setVisibility(
  page: Page,
  state: "hidden" | "visible",
): Promise<void> {
  await page.evaluate((value) => {
    Object.defineProperty(document, "visibilityState", {
      configurable: true,
      get: () => value,
    });
    document.dispatchEvent(new Event("visibilitychange"));
  }, state);
}
