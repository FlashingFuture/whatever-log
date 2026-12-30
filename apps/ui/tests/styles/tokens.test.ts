import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import {
  definedVariables,
  findLoopingOpacity,
  findTokenReferenceProblems,
  findTokenViolations,
} from "./tokenRules.ts";

const SRC = fileURLToPath(new URL("../../src/", import.meta.url));

function moduleCssFiles(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) {
      return moduleCssFiles(path);
    }
    return entry.name.endsWith(".module.css") ? [path] : [];
  });
}

test("컴포넌트 CSS는 색·간격·글자·모서리·그림자·쌓임·움직임을 토큰으로만 쓴다", () => {
  const files = moduleCssFiles(SRC);
  assert.ok(files.length > 0, "컴포넌트 CSS를 찾지 못했다");
  const report = files.flatMap((file) =>
    findTokenViolations(readFileSync(file, "utf8")).map(
      (v) =>
        `${relative(SRC, file)}:${v.line} ${v.property}: ${v.value} — ${v.reason}`,
    ),
  );
  assert.deepEqual(
    report,
    [],
    `src/styles/tokens.css의 토큰을 쓰세요:\n${report.join("\n")}`,
  );
});

test("컴포넌트 CSS가 쓰는 토큰은 모두 정의돼 있고, 팔레트를 바로 쓰지 않는다", () => {
  const known = definedVariables(
    readFileSync(join(SRC, "styles/tokens.css"), "utf8"),
  );
  const report = moduleCssFiles(SRC).flatMap((file) =>
    findTokenReferenceProblems(readFileSync(file, "utf8"), known).map(
      (v) => `${relative(SRC, file)}:${v.line} ${v.property} — ${v.reason}`,
    ),
  );
  assert.deepEqual(report, [], report.join("\n"));
});

test("규칙: 오타 토큰과 팔레트 직접 사용을 잡고, 지역 변수·부모가 주는 선택 변수는 통과한다", () => {
  const css = [
    ".a {",
    "  --row: 2rem;",
    "  height: var(--row);",
    "  min-height: var(--parent-row, auto);",
    "  color: var(--color-txet);",
    "  background: var(--palette-white);",
    "  border-color: var(--color-border);",
    "}",
  ].join("\n");
  const known = new Set(["--color-border"]);
  assert.deepEqual(
    findTokenReferenceProblems(css, known).map((v) => v.reason),
    ["정의되지 않은 토큰", "팔레트 대신 의미 토큰으로"],
  );
});

test("규칙: 색 글자·토큰 밖의 간격·맨 숫자를 잡는다", () => {
  const css = [
    ".a {",
    "  color: #fff;",
    "  background: white;",
    "  padding: var(--space-2) 0.6rem;",
    "  font-weight: 600;",
    "  z-index: 10;",
    "  border-radius: 999px;",
    "  transition: opacity 0.15s ease-out;",
    "}",
  ].join("\n");
  assert.deepEqual(
    findTokenViolations(css).map((v) => v.property),
    [
      "color",
      "background",
      "padding",
      "font-weight",
      "z-index",
      "border-radius",
      "transition",
    ],
  );
});

test("규칙: 토큰·0·크기·테두리 두께·컴포넌트 변수·주석은 통과한다", () => {
  const css = [
    "/* color: #fff; 는 주석 */",
    ".a {",
    "  --row-height: 2.2rem;",
    "  color: var(--color-text);",
    "  background: transparent;",
    "  border: 1px solid var(--color-border);",
    "  padding: 0 var(--space-2);",
    "  margin: calc(-1 * var(--space-1));",
    "  width: min(34rem, 100%);",
    "  outline-offset: 2px;",
    "  font-weight: var(--weight-strong);",
    "  box-shadow: none;",
    "  transition: opacity var(--motion-fast) ease-out;",
    "}",
  ].join("\n");
  assert.deepEqual(findTokenViolations(css), []);
});

test("규칙: 모든 이름 붙은 색과, 여러 줄에 걸친 값을 잡는다(줄 번호는 선언이 시작한 줄)", () => {
  const css = [
    ".a:hover {",
    "  color: aqua;",
    "  white-space: nowrap;",
    "  box-shadow:",
    "    0 1px 2px var(--color-border),",
    "    0 2px 4px var(--color-border);",
    "}",
  ].join("\n");
  assert.deepEqual(
    findTokenViolations(css).map((v) => [v.line, v.property]),
    [
      [2, "color"],
      [4, "box-shadow"],
    ],
  );
});

test("규칙: 주석 안의 변수 정의·참조는 없는 것으로 본다", () => {
  const css = [
    ".a {",
    "  /* --retired: 1rem; color: var(--old-token); */",
    "  color: var(--retired);",
    "}",
  ].join("\n");
  assert.equal(definedVariables(css).has("--retired"), false);
  assert.deepEqual(
    findTokenReferenceProblems(css, new Set()).map((v) => [v.line, v.property]),
    [[3, "--retired"]],
  );
});

test("되풀이하는 애니메이션은 투명도를 바꾸지 않는다(그동안의 대비는 시험이 보지 못한다)", () => {
  const report = moduleCssFiles(SRC).flatMap((file) =>
    findLoopingOpacity(readFileSync(file, "utf8")).map(
      (name) => `${relative(SRC, file)}: @keyframes ${name}`,
    ),
  );
  assert.deepEqual(
    report,
    [],
    `투명도 대신 대비를 지키는 색 사이에서 바꾸세요:\n${report.join("\n")}`,
  );
});

test("findLoopingOpacity: infinite로 쓰는 keyframes의 opacity만 잡는다", () => {
  const looping = [
    "@keyframes pulse {",
    "  from { opacity: 0.3; }",
    "  to { opacity: 1; }",
    "}",
    ".a { animation: pulse 2s ease-in-out infinite alternate; }",
  ].join("\n");
  assert.deepEqual(findLoopingOpacity(looping), ["pulse"]);
  // 단축 속성의 순서는 자유롭다 — 시간이 이름보다 먼저 와도 잡는다.
  const timeFirst = looping.replace(
    "animation: pulse 2s ease-in-out infinite alternate;",
    "animation: var(--motion-breathe) pulse ease-in-out infinite alternate;",
  );
  assert.deepEqual(findLoopingOpacity(timeFirst), ["pulse"]);
  // 낱개 속성으로 나눠 써도 잡는다.
  const longhand = looping.replace(
    "animation: pulse 2s ease-in-out infinite alternate;",
    "animation-name: pulse; animation-duration: 2s; animation-iteration-count: infinite;",
  );
  assert.deepEqual(findLoopingOpacity(longhand), ["pulse"]);
  const once = looping.replace(" infinite alternate", "");
  assert.deepEqual(findLoopingOpacity(once), []);
  const color = looping
    .replaceAll("opacity: 0.3", "color: red")
    .replaceAll("opacity: 1", "color: blue");
  assert.deepEqual(findLoopingOpacity(color), []);
});
