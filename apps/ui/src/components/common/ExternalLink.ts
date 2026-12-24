import type { ExternalLink } from "../../api";
import { openExternalLink } from "../../api";

/** 바깥 링크를 hub에 열어 달라고 하는 함수(앱은 api의 것, 모음 화면·시험은 가짜). */
export type OpenExternal = (link: ExternalLink) => Promise<void>;

/**
 * 이름으로 정한 바깥 링크(문서·릴리스)를 시스템 브라우저로 연다 — 창과 브라우저의 차이는 이 모듈에만 둔다.
 * 네이티브 창은 링크를 기본 브라우저로 열지 못할 수 있어 hub에 열어 달라고 하고(주소는 hub가 정한다), hub에 닿지 못하면 fallbackUrl을 새 탭으로 연다.
 */
export function openExternal(
  link: ExternalLink,
  fallbackUrl: string,
  open: OpenExternal = openExternalLink,
): void {
  open(link).catch(() => {
    window.open(fallbackUrl, "_blank", "noopener,noreferrer");
  });
}

/** 누르면 openExternal로 여는 링크(주소는 href에도 두어 무엇이 열리는지 보이게 한다). */
export function createExternalLink(props: {
  link: ExternalLink;
  href: string;
  text: string;
  className?: string;
  open?: OpenExternal;
}): HTMLAnchorElement {
  const anchor = document.createElement("a");
  if (props.className) {
    anchor.className = props.className;
  }
  anchor.href = props.href;
  anchor.target = "_blank";
  anchor.rel = "noopener noreferrer";
  anchor.textContent = props.text;
  anchor.addEventListener("click", (event) => {
    event.preventDefault();
    openExternal(props.link, props.href, props.open);
  });
  return anchor;
}
