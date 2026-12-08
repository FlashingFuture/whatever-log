// 화면 시험(e2e): 빌드한 화면을 vite preview로 띄우고, hub는 e2e/fakeHub.ts가 가짜로 답한다. 무엇을 확인하는지는 docs/ui.md "지켜야 할 화면 동작".
// 브라우저는 Chromium 하나 — 앱 창(WebView2)과 같은 엔진이다. 처음 한 번 `pnpm --filter ui exec playwright install chromium`.

import { defineConfig } from "@playwright/test";

const PORT = 4173;

export default defineConfig({
  testDir: "e2e",
  outputDir: "test-results",
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  retries: 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: `http://localhost:${PORT}`,
    browserName: "chromium",
    locale: "ko-KR",
    timezoneId: "Asia/Seoul",
    viewport: { width: 1280, height: 800 },
    trace: "retain-on-failure",
  },
  webServer: {
    // 빌드는 검사(pnpm check)가 먼저 한다. 따로 돌릴 때는 `pnpm build` 뒤에.
    command: `pnpm exec vite preview --port ${PORT} --strictPort`,
    port: PORT,
    reuseExistingServer: !process.env.CI,
  },
});
