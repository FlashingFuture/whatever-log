import {
  cancelLogin,
  createGoal,
  deleteGoal,
  fetchAccount,
  fetchGoals,
  logout,
  reviseGoal,
  saveReflection,
  startLogin,
} from "./api";
import { createDeleteAccountDialog } from "./components/account/DeleteAccountDialog";
import { createDevicesDialog } from "./components/account/DevicesDialog";
import { createSyncDialog } from "./components/sync/SyncDialog";
import { createUpdateNotice } from "./components/update/UpdateNotice";
import { appMenuGroups } from "./layouts/appMenu";
import { createNavBar } from "./layouts/NavBar";
import { mountPage } from "./pages";
import {
  currentRoute,
  goBack,
  type NavigationKind,
  onRouteChange,
  savedScroll,
  saveScroll,
} from "./router/router";
import { hasBack, navSection } from "./router/routes";
import { restoreScroll, trackScroll } from "./router/scroll";
import { createAccountStore, createLoginWatcher } from "./state/accountStore";
import { createGoalsStore } from "./state/goalsStore";
import { createReflectionSaves } from "./state/reflectionSaves";
import "./styles/global.css";
import { openPageInBrowser } from "./components/common/ExternalLink";
import { onReturn } from "./components/common/Refresh";
import { isAppWindow } from "./lib/appWindow";

const app = document.querySelector("#app");
if (app) {
  // 로그인 상태는 앱 전체가 하나를 같이 쓴다(상단 막대가 보여 주고, 앞으로 서버 기능이 확인한다).
  // 진실은 hub에 있고 이 저장소는 사본이다 — 시작할 때와 창으로 돌아올 때 hub에 다시 묻는다(docs/ui.md).
  const account = createAccountStore({
    api: { fetchAccount, startLogin, cancelLogin, logout },
  });
  // 목표 목록도 앱 전체가 하나를 같이 쓴다 — 어디서 고치든 이 저장소를 거치고, 목표를 보는 화면·구역은 구독해서 따라온다(docs/ui.md "상태 전략").
  const goals = createGoalsStore({
    fetchGoals,
    createGoal,
    reviseGoal,
    deleteGoal,
  });
  // 회고 저장 줄도 앱 전체에 하나다 — 보고서 화면을 떠났다 돌아와도 같은 날의 저장 순서와 떠난 뒤의 실패가 이어진다.
  const reflectionSaves = createReflectionSaves(saveReflection);
  // 로그인한 뒤 "어떤 목표를 서버에 넘길까요?"를 묻는 창. 목표가 바뀌면(합치기·가져오기) 목표 저장소가 다시 받아 알린다 — 목표를 보는 화면이 따라온다.
  const syncDialog = createSyncDialog({
    onGoalsChanged: () => void goals.invalidate(),
    onSignedOut: () => void account.refresh(),
    // 동기화를 막 켰거나 적용했다 — 목표 만드는 화면의 안내와 상단 막대의 상태 칩이 바로 따라오게 한다.
    onApplied: () => {
      void account.refresh();
      void navBar.refreshSyncStatus();
    },
  });
  const deleteAccountDialog = createDeleteAccountDialog({
    // 서버에서 계정을 지웠다 — 로그인 상태가 바뀌었을 테니 다시 묻고, 상태 칩도 정리한다.
    onDeleted: () => {
      void account.refresh();
      void navBar.refreshSyncStatus();
    },
    onSignedOut: () => void account.refresh(),
  });
  // 햄버거 메뉴 계정 묶음의 "기기 관리"(로그인했을 때만 보인다).
  const devicesDialog = createDevicesDialog({
    onSignedOut: () => void account.refresh(),
  });
  // 사용자가 로그인을 시도해서 로그인됨이 된 순간에만 자동으로 연다(앱을 다시 열 때마다 묻지 않는다).
  // 로그인이 시작 응답보다 먼저 끝나 "로그인 중"을 거치지 않는 경우도 포함한다.
  const loginJustFinished = createLoginWatcher();
  account.subscribe((state) => {
    if (loginJustFinished(state)) {
      void syncDialog.open({ afterLogin: true });
    }
  });
  const navBar = createNavBar(account, {
    onBack: goBack,
    onOpenDevices: () => void devicesDialog.open(),
    // 햄버거 메뉴의 계정 다음 묶음(docs/ui.md "앱 틀").
    menuGroups: () =>
      appMenuGroups(
        {
          goalSync: {
            available: () => account.getState().phase === "signedIn",
            onSelect: () => void syncDialog.open({ afterLogin: false }),
          },
          openInBrowser: {
            available: () => isAppWindow(location.search),
            onSelect: () => void openPageInBrowser(location.hash || "#/"),
          },
        },
        currentRoute(),
      ),
  });
  // 상단 막대는 한 번만 그리고, 화면은 그 아래 자리(content)에 갈아 끼운다. 뒤로 가기는 상단 막대에 있다.
  const content = document.createElement("main");
  // 새 버전 알림: 상단 막대 아래 한 줄(새 버전이 있을 때만)과 맨 아래의 버전 줄(docs/install-and-run.md).
  const updateNotice = createUpdateNotice();
  app.replaceChildren(
    navBar.element,
    updateNotice.banner,
    content,
    updateNotice.footer,
  );
  void account.refresh();
  // 창이나 탭으로 돌아오면 로그인 상태를 다시 묻는다(components/common/Refresh — 보임과 포커스가 잇달아 와도 한 번).
  onReturn(() => void account.refresh());

  // 지금 화면의 정리 함수. 화면을 갈아 끼우기 전에 부른다(타이머·키보드 리스너 해제).
  let destroyPage: (() => void) | null = null;
  let cancelScrollRestore: () => void = () => {};
  // 스크롤 위치는 기록(history entry)마다 우리가 저장·복원한다.
  window.history.scrollRestoration = "manual";
  trackScroll(saveScroll);

  function renderRoute(kind: NavigationKind | "initial"): void {
    cancelScrollRestore();
    destroyPage?.();
    destroyPage = null;

    syncNavBar();
    destroyPage = mountPage(content, currentRoute(), {
      account,
      goals,
      reflectionSaves,
      openLogin: () => navBar.openLogin(),
      deleteAccount: (email, session) =>
        deleteAccountDialog.open(email, session),
    });
    // 뒤로 가기로 돌아온 화면은 떠날 때의 위치로, 새로 들어간 화면은 맨 위로.
    cancelScrollRestore = restoreScroll(kind === "pop" ? savedScroll() : 0);
  }

  /** 상단 막대(뒤로 가기·켜진 탭)를 지금 주소에 맞춘다. */
  function syncNavBar(): void {
    const route = currentRoute();
    navBar.setBackVisible(hasBack(route));
    navBar.setSection(navSection(route));
  }

  onRouteChange(renderRoute);
  renderRoute("initial");
}
