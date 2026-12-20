import assert from "node:assert/strict";
import { test } from "node:test";

import { syncLine } from "../../src/lib/account.ts";

const NOW = new Date("2026-12-08T12:00:00+09:00");

test("목표 동기화 줄: 꺼져 있으면 켜는 곳을, 켰으면 마지막으로 동기화된 때를 알린다", () => {
  assert.equal(
    syncLine(false, "2026-12-08T02:55:00+00:00", NOW),
    "꺼짐 — 메뉴의 '목표 동기화'에서 켤 수 있어요",
  );
  assert.equal(
    syncLine(true, "2026-12-08T02:55:00+00:00", NOW),
    "켜짐 · 마지막 동기화 5분 전",
  );
  assert.equal(syncLine(true, null, NOW), "켜짐 · 아직 동기화되지 않았어요");
});

test("목표 동기화 줄: 상태를 읽지 못했으면 켜짐만 보인다", () => {
  assert.equal(syncLine(true, undefined, NOW), "켜짐");
});
