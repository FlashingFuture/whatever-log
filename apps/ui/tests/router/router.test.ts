import assert from "node:assert/strict";
import { test } from "node:test";

import {
  HOME,
  isSameRoute,
  parseRoute,
  routeHref,
} from "../../src/router/router.ts";

test("홈은 #/ 이고 모르는 주소도 홈으로 본다", () => {
  assert.equal(routeHref(HOME), "#/");
  assert.deepEqual(parseRoute(""), HOME);
  assert.deepEqual(parseRoute("#/"), HOME);
  assert.deepEqual(parseRoute("#/nowhere"), HOME);
});

test("프로세스 주소는 이름을 인코딩해서 왕복한다(공백·점·슬래시·한글)", () => {
  for (const process of [
    "chrome.exe",
    "Docker Desktop.exe",
    "a/b.exe",
    "메모장.exe",
  ]) {
    const route = { name: "process", process } as const;
    assert.deepEqual(parseRoute(routeHref(route)), route);
  }
  assert.equal(
    routeHref({ name: "process", process: "Docker Desktop.exe" }),
    "#/process/Docker%20Desktop.exe",
  );
});

test("깨진 인코딩이나 빈 이름은 홈으로", () => {
  assert.deepEqual(parseRoute("#/process/%E0%A4%A"), HOME);
  assert.deepEqual(parseRoute("#/process/"), HOME);
});

test("같은 경로 판정", () => {
  assert.equal(isSameRoute(HOME, parseRoute("")), true);
  assert.equal(
    isSameRoute(
      { name: "process", process: "a" },
      { name: "process", process: "b" },
    ),
    false,
  );
});

test("복원 중에는 이동해도 기록의 스크롤 위치를 덮어쓰지 않는다", async () => {
  const globals = globalThis as Record<string, unknown>;
  const { restoreScroll } = await import("../../src/router/scroll.ts");
  const { navigate } = await import("../../src/router/router.ts");

  const history = {
    state: { depth: 0, scrollY: 500 } as object | null,
    replaced: 0,
    savedY: undefined as number | undefined,
    replaceState(state: object) {
      this.replaced += 1;
      this.savedY = (state as { scrollY?: number }).scrollY;
      this.state = state;
    },
    pushState(state: object) {
      this.state = state;
    },
  };
  const fakeWindow = {
    scrollY: 150, // 짧은 문서에서 밀린 중간값
    location: { hash: "#/" },
    history,
    scrollTo() {},
    addEventListener() {},
    removeEventListener() {},
    dispatchEvent() {},
  };
  globals.window = fakeWindow;
  globals.document = { documentElement: {} };
  globals.ResizeObserver = class {
    observe(): void {}
    disconnect(): void {}
  };
  try {
    const stop = restoreScroll(500);
    navigate({ name: "process", process: "a.exe" });
    assert.equal(history.replaced, 0, "중간값을 기록에 적지 않는다");
    assert.equal((history.state as { depth: number }).depth, 1, "이동은 한다");

    stop(); // 복원이 끝난 뒤의 이동은 지금 위치를 적는다
    fakeWindow.location.hash = "#/process/a.exe";
    navigate({ name: "home" });
    assert.equal(history.replaced, 1);
    assert.equal(history.savedY, 150, "지금 위치(150)를 적는다");
  } finally {
    delete globals.window;
    delete globals.document;
    delete globals.ResizeObserver;
  }
});

test("목표 주소는 정수 id를 왕복하고 정규형이 아니면 홈으로", () => {
  const route = { name: "goal", goalId: 12 } as const;
  assert.equal(routeHref(route), "#/goal/12");
  assert.deepEqual(parseRoute("#/goal/12"), route);
  for (const hash of [
    "#/goal/",
    "#/goal/0",
    "#/goal/012",
    "#/goal/1a",
    "#/goal/-1",
    "#/goal/1.5",
    "#/goal/1234567890",
  ]) {
    assert.deepEqual(parseRoute(hash), HOME, hash);
  }
});

test("보고서 주소는 날짜를 싣고 왕복하며, 날짜가 없으면 가장 최근 날이다", () => {
  const route = { name: "report", day: "2026-12-08" } as const;
  assert.equal(routeHref(route), "#/report/2026-12-08");
  assert.deepEqual(parseRoute(routeHref(route)), route);
  assert.deepEqual(parseRoute("#/report"), { name: "report", day: null });
  assert.deepEqual(parseRoute("#/report/"), { name: "report", day: null });
  assert.equal(routeHref({ name: "report", day: null }), "#/report");
});

test("틀린 보고서 날짜는 홈이 아니라 가장 최근 보고서로", () => {
  for (const hash of [
    "#/report/2026-02-30",
    "#/report/2026-12-8",
    "#/report/yesterday",
    "#/report/2026-12-08/x",
  ]) {
    assert.deepEqual(parseRoute(hash), { name: "report", day: null }, hash);
  }
});

test("replaceRoute는 지금 기록의 주소만 바꾸고(기록·깊이·스크롤은 그대로) 화면에 알리지 않는다", async () => {
  const globals = globalThis as Record<string, unknown>;
  const { onRouteChange, replaceRoute } = await import(
    "../../src/router/router.ts"
  );
  const calls: { state: unknown; url: string }[] = [];
  const fakeWindow = {
    location: { hash: "#/goals" },
    history: {
      state: { depth: 2, scrollY: 40 } as object | null,
      replaceState(state: object | null, _title: string, url: string) {
        calls.push({ state, url });
        fakeWindow.location.hash = url;
      },
      pushState() {
        throw new Error("기록을 늘리지 않는다");
      },
    },
    addEventListener() {},
  };
  globals.window = fakeWindow;
  let notified = 0;
  const stop = onRouteChange(() => {
    notified += 1;
  });
  try {
    replaceRoute({ name: "goal", goalId: 3 });
    replaceRoute({ name: "goal", goalId: 3 }); // 같은 주소면 아무것도 하지 않는다

    assert.deepEqual(calls, [
      { state: { depth: 2, scrollY: 40 }, url: "#/goal/3" },
    ]);
    assert.equal(notified, 0);
  } finally {
    stop();
    delete globals.window;
  }
});
