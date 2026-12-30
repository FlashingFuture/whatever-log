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

/** CSS의 이름 붙은 색 148개(CSS Color 4). transparent·currentColor·inherit는 색 값이 아니라 여기 없다. */
const NAMED_COLORS = [
  "aliceblue",
  "antiquewhite",
  "aqua",
  "aquamarine",
  "azure",
  "beige",
  "bisque",
  "black",
  "blanchedalmond",
  "blue",
  "blueviolet",
  "brown",
  "burlywood",
  "cadetblue",
  "chartreuse",
  "chocolate",
  "coral",
  "cornflowerblue",
  "cornsilk",
  "crimson",
  "cyan",
  "darkblue",
  "darkcyan",
  "darkgoldenrod",
  "darkgray",
  "darkgreen",
  "darkgrey",
  "darkkhaki",
  "darkmagenta",
  "darkolivegreen",
  "darkorange",
  "darkorchid",
  "darkred",
  "darksalmon",
  "darkseagreen",
  "darkslateblue",
  "darkslategray",
  "darkslategrey",
  "darkturquoise",
  "darkviolet",
  "deeppink",
  "deepskyblue",
  "dimgray",
  "dimgrey",
  "dodgerblue",
  "firebrick",
  "floralwhite",
  "forestgreen",
  "fuchsia",
  "gainsboro",
  "ghostwhite",
  "gold",
  "goldenrod",
  "gray",
  "green",
  "greenyellow",
  "grey",
  "honeydew",
  "hotpink",
  "indianred",
  "indigo",
  "ivory",
  "khaki",
  "lavender",
  "lavenderblush",
  "lawngreen",
  "lemonchiffon",
  "lightblue",
  "lightcoral",
  "lightcyan",
  "lightgoldenrodyellow",
  "lightgray",
  "lightgreen",
  "lightgrey",
  "lightpink",
  "lightsalmon",
  "lightseagreen",
  "lightskyblue",
  "lightslategray",
  "lightslategrey",
  "lightsteelblue",
  "lightyellow",
  "lime",
  "limegreen",
  "linen",
  "magenta",
  "maroon",
  "mediumaquamarine",
  "mediumblue",
  "mediumorchid",
  "mediumpurple",
  "mediumseagreen",
  "mediumslateblue",
  "mediumspringgreen",
  "mediumturquoise",
  "mediumvioletred",
  "midnightblue",
  "mintcream",
  "mistyrose",
  "moccasin",
  "navajowhite",
  "navy",
  "oldlace",
  "olive",
  "olivedrab",
  "orange",
  "orangered",
  "orchid",
  "palegoldenrod",
  "palegreen",
  "paleturquoise",
  "palevioletred",
  "papayawhip",
  "peachpuff",
  "peru",
  "pink",
  "plum",
  "powderblue",
  "purple",
  "rebeccapurple",
  "red",
  "rosybrown",
  "royalblue",
  "saddlebrown",
  "salmon",
  "sandybrown",
  "seagreen",
  "seashell",
  "sienna",
  "silver",
  "skyblue",
  "slateblue",
  "slategray",
  "slategrey",
  "snow",
  "springgreen",
  "steelblue",
  "tan",
  "teal",
  "thistle",
  "tomato",
  "turquoise",
  "violet",
  "wheat",
  "white",
  "whitesmoke",
  "yellow",
  "yellowgreen",
];

/** 어디에 써도 안 되는 색 글자: #hex, rgb()/hsl() 같은 색 함수, 이름 붙은 색. */
const COLOR_LITERAL = new RegExp(
  `#[0-9a-f]{3,8}\\b|\\b(?:rgba?|hsla?|hwb|oklch|oklab|lab|lch|color)\\(|(?<![\\w-])(?:${NAMED_COLORS.join("|")})(?![\\w-])`,
  "i",
);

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

/** 주석을 같은 길이의 빈칸으로 바꾼다(줄 번호가 그대로 남게). */
function _withoutComments(css: string): string {
  return css.replace(/\/\*[\s\S]*?\*\//g, (comment) =>
    comment.replace(/[^\n]/g, " "),
  );
}

interface Declaration {
  line: number;
  property: string;
  value: string;
}

/** 주석을 뺀 CSS에서 선언(`속성: 값`)을 모은다. 값이 여러 줄이어도 한 선언이고, 줄 번호는 선언이 시작한 줄이다. 선택자(`{` 앞)는 건너뛴다. */
function _declarations(css: string): Declaration[] {
  const text = _withoutComments(css);
  const declarations: Declaration[] = [];
  for (const chunk of text.matchAll(/[^;{}]+/g)) {
    const end = (chunk.index ?? 0) + chunk[0].length;
    if (text[end] === "{") {
      continue; // 선택자·@규칙·@keyframes의 진행 비율
    }
    const match = /^\s*(--[a-z0-9-]+|[a-z-]+)\s*:\s*([\s\S]*?)\s*$/i.exec(
      chunk[0],
    );
    if (!match) {
      continue;
    }
    const start = (chunk.index ?? 0) + chunk[0].search(/\S/);
    declarations.push({
      line: text.slice(0, start).split("\n").length,
      property: match[1].toLowerCase(),
      value: match[2].replace(/\s+/g, " "),
    });
  }
  return declarations;
}

/**
 * CSS 글 하나에서 규칙을 어긴 선언을 찾는다(주석·선택자·@keyframes의 진행 비율은 건너뛰고, 여러 줄에 걸친 값도 한 선언으로 본다).
 * 시험(`tokens.test.ts`)이 모든 컴포넌트 CSS에 이 함수를 돌린다.
 */
export function findTokenViolations(css: string): TokenViolation[] {
  const violations: TokenViolation[] = [];
  for (const { line, property, value } of _declarations(css)) {
    if (property.startsWith("--")) {
      continue; // 컴포넌트 안에서 정한 사용자 변수(--period-row-height 등)
    }
    const rest = outsideTokens(value);
    const report = (reason: string) =>
      violations.push({ line, property, value, reason });
    if (COLOR_LITERAL.test(rest)) {
      report("색은 토큰으로");
    } else if (!tokenOnly(property)) {
      // 크기 등은 숫자로 써도 된다
    } else if (
      property.startsWith("transition") ||
      property.startsWith("animation")
    ) {
      if (LENGTH_OR_TIME.test(rest)) {
        report("시간은 --motion-* 토큰으로");
      }
    } else if (LENGTH_OR_TIME.test(rest)) {
      report("값은 토큰으로");
    } else if (
      (property === "font-weight" || property === "z-index") &&
      (BARE_NUMBER.test(rest) || /\b(?:bold|bolder|lighter)\b/.test(rest))
    ) {
      report("값은 토큰으로");
    }
  }
  return violations;
}

/** CSS 글에서 정의한 사용자 변수 이름(`--이름:`)들. tokens.css와 컴포넌트 안의 지역 변수를 모은다. */
export function definedVariables(css: string): Set<string> {
  return new Set(
    _declarations(css)
      .map((declaration) => declaration.property)
      .filter((property) => property.startsWith("--")),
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
  _withoutComments(css)
    .split("\n")
    .forEach((text, index) => {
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

/**
 * 계속 되풀이하는 애니메이션(`infinite`)이 투명도(opacity)를 바꾸는 keyframes 이름들.
 * 그런 움직임은 글자를 배경 쪽으로 옅게 해 대비가 모자라는 순간을 만든다 — 그런데 axe는 움직임 줄이기 상태에서, 스크린샷은 애니메이션을 끈 채로
 * 재므로 어느 시험도 그 순간을 보지 못한다. 그래서 규칙으로 막는다(옅어지게 하려면 연한 글자색처럼 대비를 지키는 색 사이에서 바꾼다).
 */
export function findLoopingOpacity(css: string): string[] {
  // 투명도를 바꾸는 keyframes를 먼저 모은다. 단축 속성은 값의 순서가 자유로워(`2s pulse infinite`도 된다) 이름을 자리로 찾지 않고, 이 이름들과 견준다.
  const fading = new Set<string>();
  for (const match of css.matchAll(
    /@keyframes\s+([\w-]+)\s*\{((?:[^{}]*\{[^{}]*\})*[^{}]*)\}/g,
  )) {
    if (/\bopacity\s*:/.test(match[2])) {
      fading.add(match[1]);
    }
  }
  const found = new Set<string>();
  const words = (value: string) => value.split(/[\s,]+/).filter(Boolean);
  // 선언 블록마다 본다(keyframes 안의 from/to 블록에는 animation 선언이 없어 걸리지 않는다).
  for (const block of css.matchAll(/\{([^{}]*)\}/g)) {
    const body = block[1];
    const looping: string[] = [];
    // 단축 속성: 쉼표로 나뉜 애니메이션마다 infinite인 것의 낱말들.
    for (const match of body.matchAll(/(?:^|[;\s])animation\s*:\s*([^;]+)/g)) {
      for (const part of match[1].split(",")) {
        if (/\binfinite\b/.test(part)) {
          looping.push(...words(part));
        }
      }
    }
    // 낱개 속성: 같은 블록에서 반복 횟수가 infinite면 그 이름들.
    const count = body.match(/animation-iteration-count\s*:\s*([^;]+)/);
    const names = body.match(/animation-name\s*:\s*([^;]+)/);
    if (count && names && /\binfinite\b/.test(count[1])) {
      looping.push(...words(names[1]));
    }
    for (const word of looping) {
      if (fading.has(word)) {
        found.add(word);
      }
    }
  }
  return [...found];
}
