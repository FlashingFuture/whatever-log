import { openExternalLink } from "../../api";
import { PRIVACY_DOC_URL } from "../../lib/links";
import styles from "./PrivacyNote.module.css";

/**
 * 로그인하면 서버로 무엇이 가고 무엇이 가지 않는지의 요약. 로그인 팝업(로그인 전)과 계정 관리 화면(로그인 뒤)이 같은 문장을 쓴다.
 * 실제로 나가는 값의 전체 목록은 docs/data-handling.md이고, 이 문구는 그 요약이다.
 */
export const PRIVACY_SUMMARY =
  "로그인해도 목표 달성률(목표 이름·목표 시간·달성 시간)만 서버로 전달됩니다. 어떤 프로그램·사이트를 썼는지 같은 실제 사용 기록은 이 PC 밖으로 나가지 않습니다.";
export const PRIVACY_FOOTNOTE =
  "계정을 구분하려고 이메일 주소가 서버에 저장됩니다. 로그인하지 않아도 기록과 목표는 그대로 사용할 수 있습니다.";

/**
 * docs/data-handling.md로 가는 "자세히 알아보기" 링크. 네이티브 창에서는 링크가 기본 브라우저로 열리지 않을 수 있어 hub에 열어 달라고 하고,
 * hub에 닿지 못하면 브라우저의 기본 동작(새 탭)에 맡긴다.
 */
export function createPrivacyLink(): HTMLAnchorElement {
  const link = document.createElement("a");
  link.className = styles.link;
  link.href = PRIVACY_DOC_URL;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  link.textContent = "자세히 알아보기";
  link.addEventListener("click", (event) => {
    event.preventDefault();
    openExternalLink("privacy").catch(() => {
      window.open(PRIVACY_DOC_URL, "_blank", "noopener,noreferrer");
    });
  });
  return link;
}
