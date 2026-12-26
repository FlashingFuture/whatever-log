import type { ExternalLink } from "../../api";
import { openExternalLink, openInBrowser } from "../../api";
import { hubErrorText } from "../../lib/errorText";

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

/**
 * 앱 창의 지금 화면을 기본 브라우저의 탭으로 연다(메뉴의 "브라우저에서 열기"). 같은 hub 주소라 데이터와 기능이 같다.
 * 창은 새 탭을 기본 브라우저로 열지 못할 수 있어 hub에 열어 달라고 한다. 열지 못하면 — 메뉴는 이미 닫혔다 — 대화 상자로 사유와 직접 열 주소를 알린다
 * (사용자가 일으킨 동작의 실패는 화면에, docs/ui.md).
 */
export function openPageInBrowser(
  route: string,
  open: (route: string) => Promise<void> = openInBrowser,
  notify: (text: string) => void = (text) => window.alert(text),
): Promise<void> {
  return open(route).catch((error: unknown) => {
    notify(
      `브라우저에서 열지 못했어요. ${hubErrorText(error)}\n브라우저에서 ${location.origin}/${route} 을(를) 직접 열어 주세요.`,
    );
  });
}
