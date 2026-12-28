// 실패를 화면에 보여 줄 문장으로 바꾸는 규칙(docs/ui.md "지켜야 할 화면 동작" 8).
//
// ApiError는 api/client.ts에 있지만, lib은 api를 모르는 층이고(tests/architecture.test.ts) 클래스 값을 가져오면 통신 코드가 딸려 온다.
// 그래서 이름과 상태 코드로만 알아본다 — ApiError는 name을 "ApiError"로 정하고 status를 늘 숫자로 갖는다.

/** hub가 에러 응답으로 사유를 준 실패(ApiError)인지. */
export function isApiError(
  error: unknown,
): error is Error & { status: number } {
  return (
    error instanceof Error &&
    error.name === "ApiError" &&
    typeof (error as { status?: unknown }).status === "number"
  );
}

/**
 * 화면에 보여 줄 실패 문장. hub가 사유를 준 실패는 그 문장(모두 사용자용 한국어 문장이다)을, 연결 실패·시간 초과 같은 나머지는 `fallback`을
 * 쓴다 — `Failed to fetch` 같은 브라우저의 영어 예외 문구를 화면에 내지 않는다.
 */
export function errorText(error: unknown, fallback: string): string {
  return isApiError(error) && error.message ? error.message : fallback;
}

/** hub에 닿지 못했을 때(연결 실패·응답 시간 초과)의 기본 문장. */
export const HUB_UNREACHABLE_TEXT =
  "화면 서버에 닿지 못했어요. 잠시 뒤 다시 시도해 주세요.";

/** hub에 보낸 요청이 실패했을 때 보여 줄 문장: hub의 사유, 없으면 닿지 못했다는 기본 문장. 화면·컴포넌트의 오류 줄이 쓴다. */
export function hubErrorText(error: unknown): string {
  return errorText(error, HUB_UNREACHABLE_TEXT);
}
