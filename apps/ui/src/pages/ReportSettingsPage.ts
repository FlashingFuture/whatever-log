import { fetchDailyReportSettings } from "../api";
import { createLiveContent } from "../components/common/LiveContent";
import { createReportMailSettings } from "../components/report/ReportMailSettings";
import { createReportSettingsForm } from "../components/report/ReportSettingsForm";
import type { AccountState, AccountStore } from "../state/accountStore";
import type { GoalsStore } from "../state/goalsStore";
import styles from "./ReportSettingsPage.module.css";

export interface ReportSettingsPageOptions {
  /** 로그인 상태(보고서 메일은 로그인한 계정의 구독이라, 로그인·로그아웃하거나 계정이 바뀌면 다시 불러온다). */
  account: AccountStore;
  /** 목표 목록(보고서 메일로 받을 목표를 고른다). */
  goals: GoalsStore;
}

function section(title: string, ...children: Node[]): HTMLElement {
  const box = document.createElement("section");
  box.className = styles.section;
  box.setAttribute("aria-label", title);
  const heading = document.createElement("h2");
  heading.className = styles.sectionTitle;
  heading.textContent = title;
  box.append(heading, ...children);
  return box;
}

/**
 * 보고서 설정 화면(`#/settings/report`, 메뉴에서 연다): 하루 보고서 알림(이 PC의 알림 — 켜짐과 받을 시각)과 보고서 메일(서버의 구독 — 받을 목표와 일정).
 * 둘 다 이 화면에서 바로 고친다(docs/ui.md "보고서 설정"). 저절로 다시 불러오지 않는다 — 고치는 폼이 화면에 있어서, 입력하는 동안 다시 그리면 안 된다.
 */
export function mountReportSettingsPage(
  root: HTMLElement,
  options: ReportSettingsPageOptions,
): () => void {
  const head = document.createElement("div");
  head.className = styles.head;
  const title = document.createElement("h1");
  title.className = styles.title;
  title.textContent = "보고서 설정";
  head.append(title);

  const daily = createLiveContent(async () =>
    createReportSettingsForm({ current: await fetchDailyReportSettings() }),
  );
  const mail = createReportMailSettings({ goals: options.goals });

  const page = document.createElement("div");
  page.className = styles.page;
  page.append(
    head,
    section("하루 보고서 알림", daily.element),
    section("보고서 메일", mail.element),
  );
  root.replaceChildren(page);
  daily.load();

  // 구독은 로그인한 계정의 것이다 — 로그인·로그아웃뿐 아니라 다른 계정으로 바뀐 것(다른 창에서 다시 로그인)도 다시 불러온다.
  // 같은 로그인의 갱신(창으로 돌아올 때마다)에는 다시 그리지 않는다(열린 폼·결과 문장을 지우지 않게).
  const loginOf = (state: AccountState): string =>
    state.phase === "signedIn"
      ? `signedIn:${state.email ?? ""}:${state.session ?? ""}`
      : "signedOut";
  let login = loginOf(options.account.getState());
  const unsubscribe = options.account.subscribe((state) => {
    const now = loginOf(state);
    if (now !== login) {
      login = now;
      mail.reload();
    }
  });
  // 목표를 고쳤으면(동기화 창의 가져오기 등) 메일로 받을 목표의 선택지가 바뀐다 — 메일 구역만 다시 불러온다(모달에 열린 폼은 그대로다).
  const unsubscribeGoals = options.goals.subscribe((_goals, cause) => {
    if (cause === "changed") {
      mail.reload();
    }
  });
  return () => {
    unsubscribe();
    unsubscribeGoals();
    daily.destroy();
    mail.destroy();
  };
}
