/** 글 한 문단(<p>). 화면·컴포넌트가 문장 하나를 놓을 때 쓴다 — 모양은 className(부르는 쪽의 CSS 모듈)으로 정한다. */
export function createParagraph(
  text: string,
  className?: string,
): HTMLParagraphElement {
  const element = document.createElement("p");
  if (className) {
    element.className = className;
  }
  element.textContent = text;
  return element;
}
