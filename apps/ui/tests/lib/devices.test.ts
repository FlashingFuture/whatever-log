import assert from "node:assert/strict";
import { test } from "node:test";

import {
  canDelete,
  type DeviceLike,
  deleteDetail,
  deviceKindView,
  deviceMeta,
  deviceNameValue,
  deviceTitle,
  reappearedNote,
  sortDevices,
} from "../../src/lib/devices.ts";

const NOW = new Date("2026-11-06T03:00:00.000Z");

const device = (over: Partial<DeviceLike> = {}): DeviceLike => ({
  device_id: "aaaaaa11-0000-4000-8000-000000000000",
  kind: "windows",
  name: null,
  last_seen_at: "2026-11-06T02:55:00.000Z",
  reappeared_at: null,
  rows: 3,
  is_this_device: false,
  ...over,
});

test("이 기기가 맨 위, 나머지는 최근에 동기화한 순, 같으면 기기 ID 순이다", () => {
  const old = device({
    device_id: "b",
    last_seen_at: "2026-11-01T00:00:00.000Z",
  });
  const recentB = device({
    device_id: "d",
    last_seen_at: "2026-11-05T00:00:00.000Z",
  });
  const recentA = device({
    device_id: "c",
    last_seen_at: "2026-11-05T00:00:00.000Z",
  });
  const mine = device({
    device_id: "a",
    last_seen_at: "2026-10-01T00:00:00.000Z",
    is_this_device: true,
  });

  assert.deepEqual(
    sortDevices([old, recentB, mine, recentA]).map((d) => d.device_id),
    ["a", "c", "d", "b"],
  );
});

test("아는 종류는 표의 이름·아이콘으로, 모르는 종류와 종류를 알리지 않은 옛 앱은 기본 표시로 보인다", () => {
  assert.deepEqual(deviceKindView("windows"), {
    label: "Windows PC",
    icon: "monitor",
  });
  for (const kind of ["android", null, "toString", "__proto__"]) {
    assert.deepEqual(deviceKindView(kind), { label: "기기", icon: "device" });
  }
});

test("붙인 이름이 있으면 그 이름, 없으면 종류와 기기 ID 앞 6글자로 부른다", () => {
  assert.equal(deviceTitle(device({ name: "회사 PC" })), "회사 PC");
  assert.equal(deviceTitle(device()), "Windows PC aaaaaa");
  assert.equal(deviceTitle(device({ kind: "android" })), "기기 aaaaaa");
});

test("줄 아래 글은 종류 · 마지막 동기화 · 기록 줄 수다", () => {
  assert.equal(
    deviceMeta(device(), NOW),
    "Windows PC · 5분 전 동기화 · 기록 3줄",
  );
  assert.equal(
    deviceMeta(device({ last_seen_at: "이상한 값", kind: null }), NOW),
    "기기 · 동기화 시각을 알 수 없음 · 기록 3줄",
  );
});

test("지운 뒤 다시 나타난 기기만 그렇다고 알리고, 막지는 않는다(다시 지울 수 있다)", () => {
  assert.equal(reappearedNote(device(), NOW), null);
  const back = device({ reappeared_at: "2026-11-06T01:00:00.000Z" });
  assert.match(
    reappearedNote(back, NOW) ?? "",
    /^지운 뒤 다시 나타났어요\(2시간 전\)/,
  );
  assert.equal(canDelete(back), true);
});

test("이 기기는 지울 수 없고(에이전트가 곧 다시 알린다), 다른 기기는 지울 수 있다", () => {
  assert.equal(canDelete(device({ is_this_device: true })), false);
  assert.equal(canDelete(device()), true);
});

test("삭제 확인은 지워지는 기록 수와 이름, 그대로인 것, 다시 나타날 수 있음을 말한다", () => {
  const text = deleteDetail(device({ rows: 12 }));

  assert.match(text, /12줄과 이름이 지워져요/);
  assert.match(text, /목표와 다른 기기의 기록은 그대로/);
  assert.match(text, /다시 나타남/);
});

test("이름 칸은 앞뒤 공백을 다듬고 NFC로 맞추며, 비면 이름을 지운다(null)", () => {
  assert.equal(deviceNameValue("  집 PC  "), "집 PC");
  assert.equal(deviceNameValue("e\u0301"), "\u00e9");
  assert.equal(deviceNameValue("   "), null);
  assert.equal(deviceNameValue(""), null);
});
