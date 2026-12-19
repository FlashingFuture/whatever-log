import type { TodayAlerts } from "../../api";
import { reportSettingText } from "../../lib/report";
import {
  alertsForGoal,
  cardKind,
  detailText,
  STATE_LABELS,
  targetText,
} from "../../lib/todayAlerts";
import { createButton } from "../common/Button";
import { createLaunchButton } from "../usage/LaunchButton";
import styles from "./TodayAlerts.module.css";

export interface TodayAlertsProps {
  data: TodayAlerts;
  /** 목표 화면에서 고른 목표(null = 목표 전체). 고른 목표의 규칙만 보인다. */
  goalId: number | null;
  /** 줄의 목표 이름을 눌렀다(그 목표의 알림 구역 — 규칙을 고치는 곳). */
  onOpenGoal: (goalId: number) => void;
  /** "알림 추가"를 눌렀다(고른 목표면 그 목표의 알림 구역, 목표 전체면 목표 관리에서 목표를 고른다). */
  onAddAlert: () => void;
  /** 실행할 수 있는 프로세스들 — 대상이 그중 하나인 규칙에는 바로 띄우는 ▶가 붙는다(알림이 오기 전에 바로 하러 가게). */
  launchable?: ReadonlySet<string>;
  /** 하루 보고서 알림의 "설정"을 눌렀다(설정 창은 카드 밖에 있다 — 카드는 15초마다 다시 그려진다). */
  onEditReportSettings: () => void;
}

/**
 * 목표 화면 현황 왼쪽의 "오늘의 알림": 오늘 적용되는 알림 규칙마다 상태(채움·진행 중·놓침)와 지금까지의 시간. 알림이 오기 **전에** 오늘 무엇이 남았는지 보이게
 * 하는 카드다 — 규칙을 바꾸는 곳은 목표 화면의 알림 구역 한 곳이고, 카드 맨 아래의 "알림 추가"가 그리로 이어 준다(규칙이 있든 없든 늘 있다).
 * 규칙이 하나도 없으면 알림이 무엇인지 알리는 안내를, 오늘 적용되는 규칙만 없으면 그렇다는 한 줄을 보인다(cardKind).
 * 알림 에이전트가 멈춰 있으면 알림이 가지 않는다는 것을 함께 알린다(docs/goals.md).
 * 카드 맨 아래에는 하루 보고서 알림(앱 전체에 하나 — 켜짐·받을 시각)이 한 줄로 있고, "설정"으로 바꾼다.
 */
export function createTodayAlerts(props: TodayAlertsProps): HTMLElement {
  const alerts = alertsForGoal(props.data.alerts, props.goalId);
  const root = document.createElement("section");
  root.className = styles.card;
  root.setAttribute("aria-label", "오늘의 알림");

  const title = document.createElement("div");
  title.className = styles.title;
  title.textContent = "오늘의 알림";
  root.append(title);

  const kind = cardKind(
    alerts.length,
    props.data.goals_with_rules,
    props.goalId,
  );
  if (kind !== "list") {
    const text = document.createElement("p");
    text.className = styles.empty;
    text.textContent =
      kind === "noRules"
        ? "아직 알림이 없어요. 정한 시각까지 하지 못했을 때 알려 드릴 수 있어요."
        : "오늘 적용되는 알림이 없어요.";
    root.append(text, addButton(props), reportSection(props));
    return root;
  }

  if (!props.data.notifier_running) {
    const warning = document.createElement("p");
    warning.className = styles.warning;
    warning.setAttribute("role", "status");
    warning.textContent =
      "알림 에이전트가 멈춰 있어 지금은 알림이 가지 않아요. 시작 메뉴의 whatever.log로 다시 시작할 수 있어요.";
    root.append(warning);
  }

  const list = document.createElement("ul");
  list.className = styles.list;
  for (const alert of alerts) {
    const row = document.createElement("li");
    row.className = styles.row;

    const badge = document.createElement("span");
    badge.className = `${styles.badge} ${styles[alert.state]}`;
    badge.textContent = STATE_LABELS[alert.state];

    const main = document.createElement("div");
    main.className = styles.main;
    const goal = document.createElement("button");
    goal.type = "button";
    goal.className = styles.goal;
    goal.textContent = alert.goal_name;
    goal.title = `'${alert.goal_name}' 목표 보기`;
    // 15초 갱신으로 카드가 다시 그려져도 포커스가 같은 줄로 이어진다(PeriodView의 data-focus-key).
    goal.dataset.focusKey = `today-alert-${alert.id}`;
    goal.addEventListener("click", () => props.onOpenGoal(alert.goal_id));
    const target = document.createElement("span");
    target.className = styles.target;
    target.textContent = targetText(alert);
    main.append(goal, target);

    const detail = document.createElement("span");
    detail.className = styles.detail;
    detail.textContent = detailText(alert);

    row.append(badge, main, detail);
    if (
      alert.target_process !== null &&
      props.launchable?.has(alert.target_process)
    ) {
      row.append(
        createLaunchButton(alert.target_process, {
          compact: true,
          focusKey: `launch-alert-${alert.id}`,
        }),
      );
    }
    list.append(row);
  }
  root.append(list, addButton(props), reportSection(props));
  return root;
}

/** 카드 맨 아래의 하루 보고서 알림 한 줄과 "설정"(앱 전체에 하나). */
function reportSection(props: TodayAlertsProps): HTMLElement {
  const section = document.createElement("div");
  section.className = styles.report;
  const heading = document.createElement("span");
  heading.className = styles.reportTitle;
  heading.textContent = "하루 보고서 알림";
  const text = document.createElement("p");
  text.className = styles.reportText;
  text.textContent = reportSettingText(props.data.daily_report);
  const edit = createButton({
    label: "설정",
    ariaLabel: "하루 보고서 알림 설정",
    onClick: () => props.onEditReportSettings(),
  });
  // 15초 갱신으로 카드가 다시 그려져도, 설정 창을 닫은 뒤에도 포커스가 이 단추로 이어진다.
  edit.dataset.focusKey = "report-settings";
  edit.classList.add(styles.reportEdit);
  const row = document.createElement("div");
  row.className = styles.reportRow;
  row.append(text, edit);
  section.append(heading, row);
  return section;
}

/** 카드 맨 아래의 "알림 추가"(고른 목표면 그 목표의 개요, 목표 전체면 목표 관리로). */
function addButton(props: TodayAlertsProps): HTMLButtonElement {
  const add = createButton({
    label: "알림 추가",
    onClick: () => props.onAddAlert(),
  });
  // 15초 갱신으로 카드가 다시 그려져도 포커스가 이 단추로 이어진다(PeriodView의 data-focus-key).
  add.dataset.focusKey = "today-alert-add";
  add.classList.add(styles.add);
  return add;
}
