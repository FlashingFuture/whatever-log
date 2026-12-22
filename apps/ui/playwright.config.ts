// 화면 시험(e2e): 빌드한 화면을 vite preview로 띄우고, hub는 e2e/fakeHub.ts가 가짜로 답한다. 무엇을 확인하는지는 docs/ui.md "지켜야 할 화면 동작".
// 컴포넌트 모음 화면(catalog.html — 릴리스 빌드에 없다)은 개발 서버로 띄워 항목마다 기준 스크린샷과 견준다(docs/ui.md "컴포넌트 모음 화면").
// 브라우저는 Chromium 하나 — 앱 창(WebView2)과 같은 엔진이다. 처음 한 번 `pnpm --filter ui exec playwright install chromium`.

import { defineConfig } from "@playwright/test";

const PORT = 4173;
const CATALOG_PORT = 4174;

export default defineConfig({
  testDir: "e2e",
  outputDir: "test-results",
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  // 컴퓨터가 잠깐 느려 한 번 실패한 시험은 한 번 더 돌린다 — 다시 통과하면 "흔들린 시험"으로 따로 알리고 실패한 시도의 trace를
  // test-failures/에 남긴다(e2e/reporters/keepFailures.ts). 같은 시험이 자주 흔들리면 진짜 타이밍 문제이니 들여다본다.
  retries: 1,
  reporter: process.env.CI
    ? [
        ["list"],
        ["html", { open: "never" }],
        ["./e2e/reporters/keepFailures.ts"],
      ]
    : [["list"], ["./e2e/reporters/keepFailures.ts"]],
  // 기준 스크린샷은 운영체제마다 따로 둔다(글꼴이 달라 그림이 다르다) — 이 PC(win32)와 CI(linux).
  snapshotPathTemplate: "{testDir}/__screenshots__/{platform}/{arg}{ext}",
  // 픽셀마다 허용하는 색 차이. 기본(0.2)은 흐린 글자·테두리 색을 한 단계 바꿔도 통과시켜 토큰 변경을 못 잡는다 — 같은 기계에서 찍은 기준과
  // 견주므로 작게 둔다(색 차이 0.02 ≈ 회색 한 단계보다 작다).
  expect: { toHaveScreenshot: { threshold: 0.02 } },
  use: {
    browserName: "chromium",
    locale: "ko-KR",
    timezoneId: "Asia/Seoul",
    viewport: { width: 1280, height: 800 },
    trace: "retain-on-failure",
  },
  projects: [
    {
      name: "app",
      testIgnore: /catalog\.spec\.ts/,
      use: { baseURL: `http://localhost:${PORT}` },
    },
    {
      name: "catalog",
      testMatch: /catalog\.spec\.ts/,
      use: { baseURL: `http://localhost:${CATALOG_PORT}` },
    },
  ],
  webServer: [
    {
      // 빌드는 검사(pnpm check)가 먼저 한다. 따로 돌릴 때는 `pnpm build` 뒤에.
      command: `pnpm exec vite preview --port ${PORT} --strictPort`,
      port: PORT,
      reuseExistingServer: !process.env.CI,
    },
    {
      command: `pnpm exec vite --port ${CATALOG_PORT} --strictPort`,
      port: CATALOG_PORT,
      reuseExistingServer: !process.env.CI,
    },
  ],
});
