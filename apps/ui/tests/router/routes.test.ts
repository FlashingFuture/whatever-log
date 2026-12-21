import assert from "node:assert/strict";
import { test } from "node:test";

import {
  HOME,
  hasBack,
  navSection,
  parseRoute,
  ROUTE_NAMES,
  type Route,
  type RouteName,
  routeHref,
  TABS,
} from "../../src/router/routes.ts";

/** 화면마다 하나씩(화면을 더하면 여기에도 더한다 — 빠뜨리면 아래 첫 시험이 실패한다. node --test는 타입을 검사하지 않는다). */
const SAMPLES: Record<RouteName, Route> = {
  home: HOME,
  process: { name: "process", process: "Visual Studio Code.exe" },
  goals: { name: "goals" },
  goal: { name: "goal", goalId: 12 },
  report: { name: "report", day: "2026-12-08" },
  account: { name: "account" },
  goalSettings: { name: "goalSettings" },
  reportSettings: { name: "reportSettings" },
};

test("홈·목표 화면·보고서(탭)에는 뒤로 가기가 없고, 프로세스 상세에는 있다", () => {
  assert.equal(hasBack(HOME), false);
  assert.equal(hasBack({ name: "goals" }), false);
  assert.equal(hasBack({ name: "goal", goalId: 3 }), false);
  assert.equal(hasBack({ name: "report", day: null }), false);
  assert.equal(hasBack({ name: "account" }), false);
  assert.equal(hasBack({ name: "process", process: "chrome.exe" }), true);
});

test("홈은 홈 탭, 목표 화면과 그 아래 상세는 목표 탭, 메뉴에서 여는 보고서·계정 관리는 켜지는 탭이 없다", () => {
  assert.equal(navSection(HOME), "home");
  assert.equal(navSection({ name: "goals" }), "goals");
  assert.equal(navSection({ name: "goal", goalId: 3 }), "goals");
  assert.equal(navSection({ name: "process", process: "chrome.exe" }), "goals");
  assert.equal(navSection({ name: "report", day: "2026-12-08" }), null);
  assert.equal(navSection({ name: "account" }), null);
});

test("화면 표: 시험의 예시가 표의 모든 화면을 하나씩 갖는다", () => {
  assert.deepEqual(Object.keys(SAMPLES).sort(), [...ROUTE_NAMES].sort());
});

test("화면 표: 모든 화면이 자기 주소를 만들고 그 주소로 되돌아온다", () => {
  for (const route of Object.values(SAMPLES)) {
    assert.deepEqual(parseRoute(routeHref(route)), route, routeHref(route));
  }
});

test("목표 화면의 구역은 주소에 붙고, 구역이 없는 주소(알림 토스트가 여는 것)는 현황이다", () => {
  assert.deepEqual(parseRoute("#/goal/12/alerts"), {
    name: "goal",
    goalId: 12,
    part: "alerts",
  });
  assert.deepEqual(parseRoute("#/goal/12/links"), {
    name: "goal",
    goalId: 12,
    part: "links",
  });
  assert.deepEqual(parseRoute("#/goal/12"), { name: "goal", goalId: 12 });
  assert.equal(
    routeHref({ name: "goal", goalId: 12, part: "alerts" }),
    "#/goal/12/alerts",
  );
  // 모르는 구역이나 다른 모양은 목표 주소가 아니다(홈으로).
  assert.deepEqual(parseRoute("#/goal/12/overview"), HOME);
  assert.deepEqual(parseRoute("#/goal/12/"), HOME);
});

test("메뉴에서 여는 설정 화면은 보고서 날짜 주소와 겹치지 않는다", () => {
  assert.deepEqual(parseRoute("#/settings/goals"), { name: "goalSettings" });
  assert.equal(navSection({ name: "goalSettings" }), null);
  assert.equal(hasBack({ name: "goalSettings" }), false);
  assert.deepEqual(parseRoute("#/settings/report"), {
    name: "reportSettings",
  });
  assert.equal(navSection({ name: "reportSettings" }), null);
});

test("화면 표: 탭은 섹션마다 하나이고, 탭이 여는 화면은 그 탭을 켜고 뒤로 가기가 없다", () => {
  const sections = TABS.map((tab) => tab.section);
  assert.equal(new Set(sections).size, sections.length);
  for (const tab of TABS) {
    assert.equal(navSection(tab.route), tab.section, tab.label);
    assert.equal(hasBack(tab.route), false, tab.label);
  }
});
