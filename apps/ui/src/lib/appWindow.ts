/**
 * 이 화면이 앱 창(desktop)에서 열렸는지. 앱 창과 브라우저 탭은 같은 주소(hub)를 열고, 앱 창만 주소에 `?window=app`을 붙인다
 * (apps/desktop의 window_url). 앱 창에서만 "브라우저에서 열기"를 보인다 — 탭에서는 이미 브라우저다.
 */
export function isAppWindow(search: string): boolean {
  return new URLSearchParams(search).get("window") === "app";
}
