import { createAccountMenu } from "../components/account/AccountMenu";
import { createIconButton } from "../components/common/IconButton";
import { createRouteLink, HOME } from "../router/router";
import type { NavSection } from "../router/routes";
import type { AccountStore } from "../state/accountStore";
import styles from "./NavBar.module.css";

/** 화면 맨 위 줄에 쓰는 앱 이름. */
export const APP_NAME = "whatever.log";

export interface NavBar {
  element: HTMLElement;
  /** 동기화 상태 칩을 지금 다시 읽는다. */
  refreshSyncStatus: () => Promise<void>;
  /** 앱 이름 왼쪽의 뒤로 가기 버튼을 보이거나 감춘다(감춰도 자리는 남아 앱 이름이 움직이지 않는다). */
  setBackVisible: (visible: boolean) => void;
  /** 앱 이름 옆의 탭(사용 현황 · 보고서) 중 지금 화면이 속한 것을 켠다. */
  setSection: (section: NavSection) => void;
  destroy: () => void;
}

export interface NavBarOptions {
  /** 뒤로 가기 버튼을 눌렀다. */
  onBack?: () => void;
  /** 계정 메뉴의 "목표 동기화"를 눌렀다. */
  onOpenSync?: () => void;
  /** 계정 메뉴의 "기기 관리"를 눌렀다(주지 않으면 그 항목이 메뉴에 없다). */
  onOpenDevices?: () => void;
  /** 계정 메뉴의 "계정 삭제"를 눌렀다(지울 계정의 이메일, 모르면 null). */
  onDeleteAccount?: (email: string | null, session: string | null) => void;
}

/**
 * 모든 화면 위에 한 번만 붙는 상단 막대: 왼쪽에 뒤로 가기 버튼과 앱 이름, 그 옆에 화면 탭(사용 현황 · 보고서), 오른쪽에 계정 영역(로그인/로그아웃).
 * 화면이 바뀌어도 그대로 있고, 어느 화면이 아래에 있는지는 모른다 — 뒤로 가기를 보일지, 어느 탭을 켤지는 main이 정한다.
 */
export function createNavBar(
  store: AccountStore,
  options: NavBarOptions = {},
): NavBar {
  const bar = document.createElement("header");
  bar.className = styles.navbar;

  const back = createIconButton({
    icon: "back",
    label: "이전 화면으로 돌아가기",
    onClick: () => options.onBack?.(),
  });
  back.classList.add(styles.back);

  const brand = document.createElement("span");
  brand.className = styles.brand;
  brand.textContent = APP_NAME;

  // 화면 탭: 사용 현황(홈과 그 아래 상세), 보고서(하루 보고서). 링크라 키보드·스크린 리더에서 이동으로 읽히고, 켜진 탭은 aria-current로 알린다.
  const tabs = document.createElement("nav");
  tabs.className = styles.tabs;
  tabs.setAttribute("aria-label", "화면");
  const tabLinks: Record<NavSection, HTMLAnchorElement> = {
    usage: createRouteLink(HOME),
    report: createRouteLink({ name: "report", day: null }),
  };
  tabLinks.usage.textContent = "사용 현황";
  tabLinks.report.textContent = "보고서";
  for (const link of Object.values(tabLinks)) {
    link.className = styles.tab;
    tabs.append(link);
  }

  const start = document.createElement("div");
  start.className = styles.start;
  start.append(back, brand, tabs);

  const account = createAccountMenu(store, options);
  bar.append(start, account.element);

  return {
    element: bar,
    refreshSyncStatus: account.refreshSyncStatus,
    setBackVisible(visible) {
      back.classList.toggle(styles.backHidden, !visible);
    },
    setSection(section) {
      for (const [name, link] of Object.entries(tabLinks)) {
        if (name === section) {
          link.setAttribute("aria-current", "page");
        } else {
          link.removeAttribute("aria-current");
        }
      }
    },
    destroy: account.destroy,
  };
}
