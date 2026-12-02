import assert from "node:assert/strict";
import { test } from "node:test";

import { DAY_MS, dayAt, parseDay } from "../src/days.ts";

test("실제 달력의 날짜는 그 날 UTC 자정으로 바뀌고, 다시 같은 날짜로 돌아온다", () => {
  const ms = parseDay("2026-02-28");

  assert.equal(ms, Date.UTC(2026, 1, 28));
  assert.equal(dayAt(ms as number), "2026-02-28");
  assert.equal(dayAt((ms as number) + DAY_MS), "2026-03-01");
  assert.equal(parseDay("2028-02-29"), Date.UTC(2028, 1, 29)); // 윤년
});

test("없는 날·다른 형식·문자열이 아닌 값은 null", () => {
  for (const value of [
    "2026-02-30",
    "2026-02-29",
    "2026-13-01",
    "2026-1-01",
    "2026-01-01T00:00",
    " 2026-01-01",
    "",
    20260101,
    null,
    undefined,
  ]) {
    assert.equal(parseDay(value), null, String(value));
  }
});
