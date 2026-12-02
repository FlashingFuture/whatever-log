import assert from "node:assert/strict";
import { test } from "node:test";

import { ApiError } from "../../src/api/client.ts";
import { errorText, isApiError } from "../../src/lib/errorText.ts";

test("hub가 사유를 준 실패는 그 문장을 보여 준다", () => {
  const error = new ApiError(400, "invalid_request", "이름이 비어 있습니다.");

  assert.equal(isApiError(error), true);
  assert.equal(errorText(error, "기본 문장"), "이름이 비어 있습니다.");
});

test("연결 실패·시간 초과처럼 사유가 없는 실패는 정해 둔 문장을 보여 준다(브라우저의 영어 문구를 내지 않는다)", () => {
  assert.equal(
    errorText(new TypeError("Failed to fetch"), "기본 문장"),
    "기본 문장",
  );
  assert.equal(errorText(new Error("timeout"), "기본 문장"), "기본 문장");
  assert.equal(errorText("문자열", "기본 문장"), "기본 문장");
  assert.equal(isApiError(new TypeError("Failed to fetch")), false);
});

test("사유 문장이 비어 있는 ApiError도 정해 둔 문장으로 바꾼다", () => {
  assert.equal(
    errorText(new ApiError(503, undefined, ""), "기본 문장"),
    "기본 문장",
  );
});
