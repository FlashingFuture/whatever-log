import { fetchAllAlerts } from "../api";
import { createLiveContent } from "../components/common/LiveContent";
import { createNoticeList } from "../components/common/NoticeList";
import { refreshWhileVisible } from "../components/common/Refresh";
import { createStatusView } from "../components/common/StatusView";
import { createParagraph } from "../components/common/Text";
import { createGoalAlertsSummary } from "../components/goals/GoalAlertsSummary";
import { alertGroups } from "../lib/goalAlerts";
import { todayText } from "../lib/goalPeriod";
import { NOTIFIER_STOPPED_TEXT } from "../lib/todayAlerts";
import { navigate } from "../router/router";
import type { GoalsStore } from "../state/goalsStore";
import styles from "./GoalSettingsPage.module.css";

const muted = (text: string) => createParagraph(text, styles.muted);

// 다른 화면과 같은 주기로 다시 불러온다 — 알림 에이전트가 멈추거나 다시 뜨는 것이 열어 둔 화면에도 보이게.
const REFRESH_INTERVAL_MS = 15_000;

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

/** 알림 에이전트: 돌고 있으면 한 줄, 멈췄으면 손볼 것으로 알린다(홈의 "손볼 것"과 같은 문장). */
function notifierSection(running: boolean): HTMLElement {
  return section(
    "알림 에이전트",
    running
      ? muted(
          "돌고 있어요. 정해 둔 시각까지 목표나 프로그램을 하지 않았으면 이 PC에서 알려 줘요.",
        )
      : createNoticeList([
          { title: "알림 에이전트 멈춤", detail: NOTIFIER_STOPPED_TEXT },
        ]),
  );
}

/**
 * 목표 설정 화면(`#/settings/goals`, 메뉴에서 연다): 알림 에이전트가 돌고 있는지와, 목표마다 그 목표의 알림 규칙 전체. **보여 주기만** 한다 —
 * 규칙을 만들고 고치는 곳은 그 목표의 목표 화면 알림 구역 한 곳이고, 카드의 "알림 고치기"가 그리로 보낸다(docs/ui.md "목표 설정").
 * 15초마다 다시 불러온다(LiveContent).
 */
export function mountGoalSettingsPage(
  root: HTMLElement,
  options: { goals: GoalsStore },
): () => void {
  async function loadContent(): Promise<HTMLElement> {
    const [goalList, all] = await Promise.all([
      options.goals.load(),
      fetchAllAlerts(),
    ]);
    const goals = [...goalList];
    const body = document.createElement("div");
    body.className = styles.page;
    body.append(notifierSection(all.notifier_running));

    if (goals.length === 0) {
      body.append(
        section(
          "목표 알림",
          createStatusView({
            state: "empty",
            text: "아직 목표가 없어요. 알림은 목표에 붙어요 — 목표를 먼저 만들어 보세요.",
            action: {
              label: "목표 화면으로",
              onClick: () => navigate({ name: "goals" }),
              focusKey: "goal-settings-goals",
            },
          }),
        ),
      );
      return body;
    }
    const cards = document.createElement("div");
    cards.className = styles.cards;
    for (const group of alertGroups(goals, all.alerts, todayText())) {
      cards.append(createGoalAlertsSummary(group));
    }
    body.append(
      section(
        "목표 알림",
        muted(
          "알림 규칙은 그 목표의 목표 화면(알림)에서 만들고 고쳐요. 정한 시각까지 하지 못했으면 이 PC에서 알려 줘요.",
        ),
        cards,
      ),
    );
    return body;
  }

  const head = document.createElement("div");
  head.className = styles.head;
  const title = document.createElement("h1");
  title.className = styles.title;
  title.textContent = "목표 설정";
  head.append(title);

  const content = createLiveContent(loadContent);
  const page = document.createElement("div");
  page.className = styles.page;
  page.append(head, content.element);
  root.replaceChildren(page);
  content.load();
  const stopRefresh = refreshWhileVisible(
    () => content.load("background"),
    REFRESH_INTERVAL_MS,
  );
  // 동기화 창이 목표를 바꿨으면 15초를 기다리지 않고 따라온다(목표가 사라지거나 이름이 바뀌었다). "fetched"는 이 화면의 조회가 낸 것이라 다시 부르지 않는다.
  const unsubscribe = options.goals.subscribe((_goals, cause) => {
    if (cause === "changed") {
      content.load("background");
    }
  });
  return () => {
    unsubscribe();
    stopRefresh();
    content.destroy();
  };
}
