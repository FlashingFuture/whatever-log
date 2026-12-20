import type { DailyReportDay } from "../../api";
import { REPORT_STATUS_TEXT, reportDayTitle } from "../../lib/report";
import { createRouteLink } from "../../router/router";
import { createStatusView } from "../common/StatusView";
import styles from "./GoalReport.module.css";
import { createReportCard } from "./ReportCard";

/** 보고서 자리에 보일 것: 받는 중, 받지 못함, 받은 그날의 보고서. */
export type GoalReportState =
  | { kind: "loading" }
  | { kind: "failed" }
  | { kind: "loaded"; result: DailyReportDay };

export interface GoalReportProps {
  /** 보고서의 날(`YYYY-MM-DD`). */
  day: string;
  /** 목표 하나를 보는 중이면 그 목표의 칸만, null(목표 전체)이면 그날의 모든 칸. */
  goalId: number | null;
  state: GoalReportState;
  /** 제목의 "어제"를 정하는 지금(시험·모음 화면이 고정한다). */
  now?: Date;
  /** 회고를 아직 쓰지 않았으면 그렇다고 한 줄 덧붙인다(홈의 어제 보고서 — 회고는 보고서 화면에서 쓴다). */
  reflectionReminder?: boolean;
}

function muted(text: string): HTMLParagraphElement {
  const paragraph = document.createElement("p");
  paragraph.className = styles.muted;
  paragraph.textContent = text;
  return paragraph;
}

/** 받은 보고서에서 보일 칸들(없으면 그 까닭 한 줄). */
function body(result: DailyReportDay, goalId: number | null): HTMLElement[] {
  const report = result.report;
  if (result.status !== "ready" || report === null) {
    return [
      muted(
        REPORT_STATUS_TEXT[result.status === "ready" ? "none" : result.status],
      ),
    ];
  }
  const goals =
    goalId === null
      ? report.goals
      : report.goals.filter((goal) => goal.goal_id === goalId);
  if (goals.length === 0) {
    return [
      muted(
        goalId === null
          ? REPORT_STATUS_TEXT.none
          : "이 목표는 이날 보고서에 없어요. 목표 기간 밖이었거나 연결한 것이 없던 날이에요.",
      ),
    ];
  }
  return goals.map((goal) => createReportCard({ goal, headingLevel: 3 }));
}

/**
 * 목표 화면 현황의 오른쪽 아래와 홈의 "보고서" 자리: 그날의 하루 보고서(이 PC의 기록 — 모든 기기 합계는 요약의 "전체"에 있다)를 목표 하나 또는
 * 목표 전체로 보인다. 회고와 날짜 이동은 보고서 화면에 있어 그리로 가는 링크를 둔다. 보고서는 바뀌지 않으니 그리기만 한다.
 */
export function createGoalReport(props: GoalReportProps): HTMLElement {
  const section = document.createElement("section");
  section.className = styles.section;
  section.setAttribute("aria-label", "보고서");

  const head = document.createElement("div");
  head.className = styles.head;
  const title = document.createElement("h2");
  title.className = styles.title;
  title.textContent = `${reportDayTitle(props.day, props.now ?? new Date())} 보고서 (이 PC)`;
  const link = createRouteLink({ name: "report", day: props.day });
  link.className = styles.link;
  link.textContent = "보고서 화면에서 보기";
  // 15초 갱신으로 자리가 다시 그려져도 포커스가 이어지게(PeriodView의 data-focus-key).
  link.dataset.focusKey = "goal-report-link";
  head.append(title, link);

  const cards = document.createElement("div");
  cards.className = styles.cards;
  switch (props.state.kind) {
    case "loading":
      cards.append(
        createStatusView({ state: "loading", text: "보고서를 불러오는 중…" }),
      );
      break;
    case "failed":
      cards.append(
        muted("보고서를 불러오지 못했어요. 잠시 뒤 다시 불러올게요."),
      );
      break;
    case "loaded":
      cards.append(...body(props.state.result, props.goalId));
      break;
  }
  section.append(head, cards);
  const report =
    props.state.kind === "loaded" && props.state.result.status === "ready"
      ? props.state.result.report
      : null;
  if (
    props.reflectionReminder &&
    report !== null &&
    report.reflection === null
  ) {
    section.append(
      muted("아직 회고를 쓰지 않았어요. 보고서 화면에서 쓸 수 있어요."),
    );
  }
  return section;
}
