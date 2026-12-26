import type { MenuGroup, MenuItem } from "../components/common/MenuPanel";
import type { Route } from "../router/routes";

/** 메뉴에서 여는 대화 상자·할 일의 이름. 새 일은 여기에 이름을 더하고 main.ts가 그 일을 넘긴다(빠뜨리면 타입 오류). */
export type MenuActionId = "goalSync" | "openInBrowser";

/** 메뉴 할 일 하나: 누르면 하는 일과, 지금 보일지(로그인했을 때만 등). */
export interface MenuAction {
  onSelect: () => void;
  available: () => boolean;
}

type MenuRow =
  | { label: string; route: Route }
  | { label: string; action: MenuActionId };

/**
 * 햄버거 메뉴의 계정 다음 묶음(docs/ui.md "앱 틀"). 새 화면은 줄 하나(route), 새 대화 상자는 줄 하나(action)와 MenuActionId를 더한다 —
 * main.ts가 메뉴를 손으로 짜지 않는다. 계정 묶음은 로그인 상태에 따라 줄이 달라 AccountMenu가 따로 만든다.
 */
const APP_MENU: { title: string; rows: MenuRow[] }[] = [
  {
    title: "목표",
    rows: [
      { label: "목표 동기화", action: "goalSync" },
      { label: "목표 설정", route: { name: "goalSettings" } },
    ],
  },
  {
    title: "보고서",
    rows: [
      { label: "보고서", route: { name: "report", day: null } },
      { label: "보고서 설정", route: { name: "reportSettings" } },
    ],
  },
  {
    // 앱 창에서만 보인다(브라우저 탭에서는 이미 브라우저다). 할 일을 쓸 수 없으면 묶음째 빠진다(MenuPanel).
    title: "화면",
    rows: [{ label: "브라우저에서 열기", action: "openInBrowser" }],
  },
];

/** 표대로 메뉴 묶음을 만든다. 지금 화면의 링크는 켜진 것으로, 지금 쓸 수 없는 할 일은 빼고. */
export function appMenuGroups(
  actions: Record<MenuActionId, MenuAction>,
  current: Route,
): MenuGroup[] {
  return APP_MENU.map(({ title, rows }) => ({
    title,
    items: rows.flatMap((row): MenuItem[] => {
      if ("action" in row) {
        const action = actions[row.action];
        return action.available()
          ? [{ kind: "action", label: row.label, onSelect: action.onSelect }]
          : [];
      }
      return [
        {
          kind: "link",
          label: row.label,
          route: row.route,
          current: current.name === row.route.name,
        },
      ];
    }),
  }));
}
