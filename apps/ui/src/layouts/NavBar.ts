import { createAccountMenu } from "../components/account/AccountMenu";
import { createIconButton } from "../components/common/IconButton";
import {
  createMenuPanel,
  type MenuGroup,
} from "../components/common/MenuPanel";
import { togglePopover } from "../components/common/Popover";
import { createRouteLink } from "../router/router";
import { type NavSection, TABS } from "../router/routes";
import type { AccountStore } from "../state/accountStore";
import styles from "./NavBar.module.css";

/** 화면 맨 위 줄에 쓰는 앱 이름. */
export const APP_NAME = "whatever.log";

export interface NavBar {
  element: HTMLElement;
  /** 동기화 상태 칩을 지금 다시 읽는다. */
  refreshSyncStatus: () => Promise<void>;
  /** 메뉴 단추 아래에 로그인 팝업을 연다(계정 관리 화면의 로그인 단추). */
  openLogin: () => void;
  /** 앱 이름 왼쪽의 뒤로 가기 버튼을 보이거나 감춘다(감추면 자리도 비운다). */
  setBackVisible: (visible: boolean) => void;
  /** 앱 이름 옆의 탭(홈 · 목표) 중 지금 화면이 속한 것을 켠다. null이면 아무것도 켜지 않는다(메뉴에서 여는 화면). */
  setSection: (section: NavSection | null) => void;
  destroy: () => void;
}

export interface NavBarOptions {
  /** 뒤로 가기 버튼을 눌렀다. */
  onBack?: () => void;
  /** 햄버거 메뉴에서 계정 다음에 오는 묶음들(목표 · 보고서). 메뉴를 그릴 때마다 부른다 — 항목을 더할 때 이 파일을 고치지 않는다. */
  menuGroups?: () => MenuGroup[];
  /** 메뉴의 "기기 관리"를 눌렀다(주지 않으면 그 항목이 메뉴에 없다). */
  onOpenDevices?: () => void;
}

/**
 * 모든 화면 위에 한 번만 붙는 상단 막대: 왼쪽에 뒤로 가기·앱 이름, 그 옆에 화면 탭(홈 · 목표), 오른쪽에 계정 알림·동기화 칩과 맨 끝의 햄버거 메뉴 단추.
 * 메뉴는 계정(로그인 / 계정 관리·로그아웃) 묶음에 부르는 쪽이 준 묶음(목표 · 보고서)을 잇는다(docs/ui.md "앱 틀").
 * 화면이 바뀌어도 그대로 있고, 어느 화면이 아래에 있는지는 모른다 — 뒤로 가기를 보일지, 어느 탭을 켤지는 main이 정한다.
 */
export function createNavBar(
  store: AccountStore,
  options: NavBarOptions = {},
): NavBar {
  const bar = document.createElement("header");
  bar.className = styles.navbar;

  // 메뉴 내용은 열 때마다 지금 상태로 그린다. 열린 채로 로그인 상태가 바뀌면(로그인을 마침·로그아웃) 그 자리에서 다시 그린다.
  const menuContent = document.createElement("div");
  // 다시 그리면 포커스가 있던 줄로 돌려놓는다(로그인 중에는 1초마다 상태를 다시 읽는다 — 첫 줄로 옮기면 Enter가 다른 일을 한다).
  // 그 줄이 없어졌을 때만(로그인 → 로그아웃 등) 첫 줄로.
  function fillMenu(): void {
    const focused = document.activeElement;
    const hadFocus = menuContent.contains(focused);
    const focusedItem =
      hadFocus && focused instanceof HTMLElement
        ? focused.dataset.menuItem
        : undefined;
    menuContent.replaceChildren(
      createMenuPanel([account.group(), ...(options.menuGroups?.() ?? [])]),
    );
    if (hadFocus) {
      const same =
        focusedItem === undefined
          ? null
          : [
              ...menuContent.querySelectorAll<HTMLElement>("[data-menu-item]"),
            ].find((element) => element.dataset.menuItem === focusedItem);
      (
        same ?? menuContent.querySelector<HTMLElement>("[data-autofocus]")
      )?.focus({ preventScroll: true });
    }
  }
  const menuButton = createIconButton({
    icon: "menu",
    label: "메뉴",
    onClick: (button) => {
      fillMenu();
      togglePopover(button, menuContent, "메뉴");
    },
  });
  menuButton.setAttribute("aria-haspopup", "dialog");
  menuButton.setAttribute("aria-expanded", "false");
  menuButton.classList.add(styles.menuButton);

  const back = createIconButton({
    icon: "back",
    label: "이전 화면으로 돌아가기",
    onClick: () => options.onBack?.(),
  });
  back.classList.add(styles.back);

  const brand = document.createElement("span");
  brand.className = styles.brand;
  brand.textContent = APP_NAME;

  // 화면 탭: 홈, 목표(목표 화면과 그 아래 상세). 링크라 키보드·스크린 리더에서 이동으로 읽히고, 켜진 탭은 aria-current로 알린다.
  const tabs = document.createElement("nav");
  tabs.className = styles.tabs;
  tabs.setAttribute("aria-label", "화면");
  // 탭은 화면 표(router/routes.ts의 TABS)에서 온다 — 탭을 더할 때 이 파일을 고치지 않는다.
  const tabLinks = new Map<NavSection, HTMLAnchorElement>();
  for (const tab of TABS) {
    const link = createRouteLink(tab.route);
    link.textContent = tab.label;
    link.className = styles.tab;
    tabLinks.set(tab.section, link);
    tabs.append(link);
  }

  const start = document.createElement("div");
  start.className = styles.start;
  start.append(back, brand, tabs);

  const account = createAccountMenu(store, {
    loginAnchor: menuButton,
    onOpenDevices: options.onOpenDevices,
  });
  const end = document.createElement("div");
  end.className = styles.end;
  end.append(account.element, menuButton);
  bar.append(start, end);

  const unsubscribe = store.subscribe(() => {
    if (menuContent.isConnected) {
      fillMenu();
    }
  });

  return {
    element: bar,
    refreshSyncStatus: account.refreshSyncStatus,
    openLogin: account.openLogin,
    setBackVisible(visible) {
      back.classList.toggle(styles.backHidden, !visible);
    },
    setSection(section) {
      for (const [name, link] of tabLinks) {
        if (name === section) {
          link.setAttribute("aria-current", "page");
        } else {
          link.removeAttribute("aria-current");
        }
      }
    },
    destroy() {
      unsubscribe();
      account.destroy();
    },
  };
}
