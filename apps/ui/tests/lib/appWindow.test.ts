import assert from "node:assert/strict";
import { test } from "node:test";
import { isAppWindow } from "../../src/lib/appWindow.ts";

test("앱 창은 주소의 ?window=app으로 알아본다", () => {
  assert.equal(isAppWindow("?window=app"), true);
  assert.equal(isAppWindow("?x=1&window=app"), true);
  assert.equal(isAppWindow(""), false);
  assert.equal(isAppWindow("?window=browser"), false);
});
