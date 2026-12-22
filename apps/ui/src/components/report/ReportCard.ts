import type { DailyReportGoal, PeriodReportGoal } from "../../api";
import { reportRows } from "../../lib/report";
import styles from "./ReportCard.module.css";

export interface ReportCardProps {
  /** 하루 보고서의 칸, 또는 구간 보고서의 칸(달성한 날 줄이 더 붙는다). */
  goal: DailyReportGoal | PeriodReportGoal;
  /** 보고서 밖의 참고 값: 그날 모든 기기 합계(분). 모르면 없다. */
  total?: number;
  /** 목표 이름 제목의 단계. 보고서 화면에서는 h2, 다른 화면의 "보고서" 구역 안이면 h3(기본 2). */
  headingLevel?: 2 | 3;
}

/**
 * 보고서의 목표 한 칸(하루·구간): 그 이름과 지표 표(이 PC 시간, 목표·%, 연속 달성, 연결별 시간). 모두 작성한 그대로라 바뀌지 않는다.
 * 모든 기기 합계는 보고서의 일부가 아니라 화면을 열 때 읽은 참고 값으로 표의 마지막 줄에 붙인다.
 */
export function createReportCard(props: ReportCardProps): HTMLElement {
  const { goal } = props;
  const card = document.createElement("article");
  card.className = styles.card;
  card.setAttribute("aria-label", `${goal.goal_name} 보고서`);

  const name = document.createElement(`h${props.headingLevel ?? 2}`);
  name.className = styles.name;
  name.textContent = goal.goal_name; // 사용자가 쓴 글이라 textContent로만 넣는다

  const table = document.createElement("dl");
  table.className = styles.rows;
  for (const row of reportRows(goal, props.total)) {
    const label = document.createElement("dt");
    label.textContent = row.label;
    const value = document.createElement("dd");
    value.textContent = row.value; // 연결 이름도 들어간다 — textContent로만
    table.append(label, value);
  }
  card.append(name, table);
  return card;
}
