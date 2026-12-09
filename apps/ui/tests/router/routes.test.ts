import assert from "node:assert/strict";
import { test } from "node:test";

import { HOME } from "../../src/router/router.ts";
import { hasBack, navSection } from "../../src/router/routes.ts";

test("홈·보고서(탭)에는 뒤로 가기가 없고, 프로세스 상세·목표 개요에는 있다", () => {
  assert.equal(hasBack(HOME), false);
  assert.equal(hasBack({ name: "report", day: null }), false);
  assert.equal(hasBack({ name: "process", process: "chrome.exe" }), true);
  assert.equal(hasBack({ name: "goal", goalId: 3 }), true);
});

test("보고서 화면만 보고서 탭이고, 홈 아래의 상세는 사용 현황 탭이다", () => {
  assert.equal(navSection({ name: "report", day: "2026-12-08" }), "report");
  assert.equal(navSection(HOME), "usage");
  assert.equal(navSection({ name: "process", process: "chrome.exe" }), "usage");
  assert.equal(navSection({ name: "goal", goalId: 3 }), "usage");
});
