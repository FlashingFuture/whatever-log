// 실패한 시도의 trace를 다음 실행이 지우지 않는 곳(test-failures/<실행 시각>/)에 옮겨 두고, 끝에 흔들린 시험(다시 돌려 통과)을 따로 알린다.
// retries: 1이라 컴퓨터가 잠깐 느려 한 번 실패한 시험은 검사를 멈추지 않는다 — 대신 여기서 이름과 trace를 남겨, 같은 시험이 자주 흔들리면 들여다본다.
import { copyFileSync, mkdirSync, readdirSync, rmSync } from "node:fs";
import { join, resolve } from "node:path";
import type {
  FullResult,
  Reporter,
  TestCase,
  TestResult,
} from "@playwright/test/reporter";

const KEEP_DIR = resolve(import.meta.dirname, "..", "..", "test-failures");
// 실행 폴더를 이만큼만 남긴다(오래된 것부터 지운다).
const KEEP_RUNS = 10;

function safeName(text: string): string {
  return text.replace(/[^\p{L}\p{N}]+/gu, "-").slice(0, 80);
}

/** 실패한 시도의 trace를 보관하고 흔들린 시험을 알리는 reporter(playwright.config.ts). */
export default class KeepFailures implements Reporter {
  private readonly runDir = join(
    KEEP_DIR,
    new Date().toISOString().replace(/[:.]/g, "-"),
  );
  private readonly kept: string[] = [];
  private readonly tests = new Set<TestCase>();

  onTestEnd(test: TestCase, result: TestResult): void {
    this.tests.add(test);
    if (result.status === "passed" || result.status === "skipped") {
      return;
    }
    for (const attachment of result.attachments) {
      if (attachment.name !== "trace" || attachment.path === undefined) {
        continue;
      }
      mkdirSync(this.runDir, { recursive: true });
      const target = join(
        this.runDir,
        `${safeName(test.titlePath().slice(1).join(" "))}-시도${result.retry + 1}.zip`,
      );
      copyFileSync(attachment.path, target);
      this.kept.push(target);
    }
  }

  onEnd(_result: FullResult): void {
    const flaky = [...this.tests].filter((test) => test.outcome() === "flaky");
    if (flaky.length > 0) {
      console.log(
        `\n흔들린 시험 ${flaky.length}개(한 번 실패한 뒤 다시 돌려 통과):`,
      );
      for (const test of flaky) {
        console.log(`  - ${test.titlePath().slice(1).join(" › ")}`);
      }
    }
    if (this.kept.length > 0) {
      console.log(
        `실패한 시도의 trace ${this.kept.length}개: ${this.runDir}\n  (pnpm exec playwright show-trace <파일>로 본다)`,
      );
    }
    this.prune();
  }

  private prune(): void {
    let runs: string[];
    try {
      runs = readdirSync(KEEP_DIR).sort();
    } catch {
      return; // 아직 보관한 것이 없다
    }
    for (const old of runs.slice(0, Math.max(0, runs.length - KEEP_RUNS))) {
      rmSync(join(KEEP_DIR, old), { recursive: true, force: true });
    }
  }
}
