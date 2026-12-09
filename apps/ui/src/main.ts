import {
  cancelLogin,
  fetchAccount,
  logout,
  saveReflection,
  startLogin,
} from "./api";
import { createDeleteAccountDialog } from "./components/account/DeleteAccountDialog";
import { createSyncDialog } from "./components/sync/SyncDialog";
import { createUpdateNotice } from "./components/update/UpdateNotice";
import { createNavBar } from "./layouts/NavBar";
import { mountGoalPage } from "./pages/GoalPage";
import { mountProcessPage } from "./pages/ProcessPage";
import { mountReportPage } from "./pages/ReportPage";
import { mountUsagePage } from "./pages/UsagePage";
import {
  currentRoute,
  goBack,
  type NavigationKind,
  onRouteChange,
  type Route,
  savedScroll,
  saveScroll,
} from "./router/router";
import { hasBack, navSection } from "./router/routes";
import { restoreScroll, trackScroll } from "./router/scroll";
import {
  type AccountStore,
  createAccountStore,
  createLoginWatcher,
} from "./state/accountStore";
import {
  createReflectionSaves,
  type ReflectionSaves,
} from "./state/reflectionSaves";
import "./styles/global.css";

/** 라우트에 맞는 화면을 content에 그리고, 그 화면을 정리하는 함수를 돌려준다. */
function mountPage(
  content: HTMLElement,
  route: Route,
  account: AccountStore,
  reflectionSaves: ReflectionSaves,
): () => void {
  switch (route.name) {
    case "process":
      return mountProcessPage(content, route.process);
    case "goal":
      return mountGoalPage(content, route.goalId, { account });
    case "report":
      return mountReportPage(content, route.day, { reflectionSaves });
    default:
      return mountUsagePage(content, { account });
  }
}

const app = document.querySelector("#app");
if (app) {
  // 로그인 상태는 앱 전체가 하나를 같이 쓴다(상단 막대가 보여 주고, 앞으로 서버 기능이 확인한다).
  // 진실은 hub에 있고 이 저장소는 사본이다 — 시작할 때와 창으로 돌아올 때 hub에 다시 묻는다(docs/ui.md).
  const account = createAccountStore({
    api: { fetchAccount, startLogin, cancelLogin, logout },
  });
  // 회고 저장 줄도 앱 전체에 하나다 — 보고서 화면을 떠났다 돌아와도 같은 날의 저장 순서와 떠난 뒤의 실패가 이어진다.
  const reflectionSaves = createReflectionSaves(saveReflection);
  // 로그인한 뒤 "어떤 목표를 서버에 넘길까요?"를 묻는 창. 목표가 바뀌면(합치기·가져오기) 현재 화면을 다시 그린다.
  const syncDialog = createSyncDialog({
    onGoalsChanged: () => renderRoute("initial"),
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
    onOpenSync: () => void syncDialog.open({ afterLogin: false }),
    onDeleteAccount: (email, session) =>
      deleteAccountDialog.open(email, session),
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
  window.addEventListener("focus", () => void account.refresh());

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

    const route = currentRoute();
    navBar.setBackVisible(hasBack(route));
    navBar.setSection(navSection(route));
    destroyPage = mountPage(content, route, account, reflectionSaves);
    // 뒤로 가기로 돌아온 화면은 떠날 때의 위치로, 새로 들어간 화면은 맨 위로.
    cancelScrollRestore = restoreScroll(kind === "pop" ? savedScroll() : 0);
  }

  onRouteChange(renderRoute);
  renderRoute("initial");
}
