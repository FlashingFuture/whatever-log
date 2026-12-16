/**
 * 디자인 토큰 규칙(docs/ui.md "디자인 토큰"): 컴포넌트 CSS(`*.module.css`)는 색·간격·글자·모서리·그림자·쌓임·움직임 값을 토큰(`var(--…)`)으로만 쓴다.
 * 값 자체는 `src/styles/tokens.css` 한 곳에 있어서, 디자인을 바꿀 때 그 파일만 고치면 화면 전체가 따라온다.
 * 크기(너비·높이·격자 칸)·테두리 두께·포커스 테두리 간격처럼 그 컴포넌트의 모양에만 쓰는 값은 숫자로 써도 된다.
 */

export interface TokenViolation {
  line: number;
  property: string;
  value: string;
  reason: string;
}

/** 어디에 써도 안 되는 색 글자: #hex, rgb()/hsl(), 이름 붙은 색. transparent·currentColor·inherit는 색 값이 아니라 된다. */
const COLOR_LITERAL =
  /#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?|oklch|oklab|lab|lch|color)\(|\b(?:white|black|red|green|blue|gray|grey|orange|yellow|purple|pink|brown|silver|navy|teal)\b/i;

/** 토큰으로만 써야 하는 속성(앞부분이 같으면 같은 묶음 — margin-top도 margin이다). */
const TOKEN_ONLY_PREFIXES = [
  "margin",
  "padding",
  "gap",
  "row-gap",
  "column-gap",
  "font-size",
  "font-weight",
  "letter-spacing",
  "border-radius",
  "box-shadow",
  "z-index",
  "transition",
  "animation",
];

/** 토큰 밖에 남으면 안 되는 숫자: 0이 아닌 길이·시간, font-weight·z-index 같은 맨 숫자. */
const LENGTH_OR_TIME = /(?<![\w-])-?(?:\d*\.)?\d+(?:px|rem|em|ms|s|%)(?![\w-])/;
const BARE_NUMBER = /(?<![\w.-])-?\d+(?:\.\d+)?(?![\w.%-])/;

function tokenOnly(property: string): boolean {
  return TOKEN_ONLY_PREFIXES.some(
    (prefix) => property === prefix || property.startsWith(`${prefix}-`),
  );
}

/** var(...)를 지운 나머지(토큰 밖에 남은 값). calc() 안의 토큰끼리 계산이나 음수 토큰(`calc(-1 * var(--x))`)의 -1은 남겨도 된다. */
function outsideTokens(value: string): string {
  let rest = value;
  let previous = "";
  while (rest !== previous) {
    previous = rest;
    rest = rest.replace(/var\([^()]*\)/g, "");
  }
  return rest.replace(/calc\(\s*-1\s*\*/g, "calc(");
}

/**
 * CSS 글 하나에서 규칙을 어긴 선언을 찾는다(주석·@keyframes 안의 진행 비율은 건너뛴다).
 * 시험(`tokens.test.ts`)이 모든 컴포넌트 CSS에 이 함수를 돌린다.
 */
export function findTokenViolations(css: string): TokenViolation[] {
  const violations: TokenViolation[] = [];
  const withoutComments = css.replace(/\/\*[\s\S]*?\*\//g, (comment) =>
    comment.replace(/[^\n]/g, " "),
  );
  const lines = withoutComments.split("\n");
  lines.forEach((text, index) => {
    const match = /^\s*(--)?([a-z-]+)\s*:\s*(.+?)\s*;?\s*$/i.exec(text);
    if (!match || match[1]) {
      return; // 선언이 아니거나, 컴포넌트 안에서 정한 사용자 변수(--period-row-height 등)
    }
    const property = match[2].toLowerCase();
    const value = match[3];
    const rest = outsideTokens(value);
    if (COLOR_LITERAL.test(rest)) {
      violations.push({
        line: index + 1,
        property,
        value,
        reason: "색은 토큰으로",
      });
      return;
    }
    if (!tokenOnly(property)) {
      return;
    }
    if (property.startsWith("transition") || property.startsWith("animation")) {
      if (LENGTH_OR_TIME.test(rest)) {
        violations.push({
          line: index + 1,
          property,
          value,
          reason: "시간은 --motion-* 토큰으로",
        });
      }
      return;
    }
    if (LENGTH_OR_TIME.test(rest)) {
      violations.push({
        line: index + 1,
        property,
        value,
        reason: "값은 토큰으로",
      });
      return;
    }
    if (
      (property === "font-weight" || property === "z-index") &&
      (BARE_NUMBER.test(rest) || /\b(?:bold|bolder|lighter)\b/.test(rest))
    ) {
      violations.push({
        line: index + 1,
        property,
        value,
        reason: "값은 토큰으로",
      });
    }
  });
  return violations;
}

/** CSS 글에서 정의한 사용자 변수 이름(`--이름:`)들. tokens.css와 컴포넌트 안의 지역 변수를 모은다. */
export function definedVariables(css: string): Set<string> {
  return new Set(
    [...css.matchAll(/(--[a-z0-9-]+)\s*:/gi)].map((match) => match[1]),
  );
}

/**
 * 컴포넌트 CSS가 쓰는 토큰 중 문제인 것: 어디에도 정의되지 않은 이름(오타 — 브라우저는 조용히 기본값으로 그린다)과
 * 팔레트(`--palette-*`)를 바로 쓴 것(의미 값을 거쳐야 디자인을 한 곳에서 바꿀 수 있다).
 */
export function findTokenReferenceProblems(
  css: string,
  known: Set<string>,
): TokenViolation[] {
  const local = definedVariables(css);
  const problems: TokenViolation[] = [];
  css.split("\n").forEach((text, index) => {
    for (const match of text.matchAll(/var\(\s*(--[a-z0-9-]+)\s*(,?)/gi)) {
      const name = match[1];
      const hasFallback = match[2] === ","; // 부모가 정해 주면 따르는 선택 값(`var(--x, auto)`)
      if (name.startsWith("--palette-")) {
        problems.push({
          line: index + 1,
          property: name,
          value: text.trim(),
          reason: "팔레트 대신 의미 토큰으로",
        });
      } else if (!known.has(name) && !local.has(name) && !hasFallback) {
        problems.push({
          line: index + 1,
          property: name,
          value: text.trim(),
          reason: "정의되지 않은 토큰",
        });
      }
    }
  });
  return problems;
}
