import type { DailyReportGoal } from "../../api";
import { streakText, TIER_LABELS } from "../../lib/report";
import styles from "./ReportCard.module.css";

export interface ReportCardProps {
  goal: DailyReportGoal;
  /** 보고서 밖의 참고 줄("모든 기기 합계 …"). 모르면 없다. */
  total?: string;
}

/**
 * 하루 보고서의 목표 한 칸: 작성 때의 이름과 단계, 숫자 줄(이 PC), 문장, 연결별 시간, 연속 달성. 모두 작성한 그대로라 바뀌지 않는다.
 * 모든 기기 합계는 보고서의 일부가 아니라 화면을 열 때 읽은 참고 줄로 따로 붙인다.
 */
export function createReportCard(props: ReportCardProps): HTMLElement {
  const { goal } = props;
  const card = document.createElement("article");
  card.className = styles.card;
  card.setAttribute("aria-label", `${goal.goal_name} 보고서`);

  const header = document.createElement("div");
  header.className = styles.header;
  const name = document.createElement("h2");
  name.className = styles.name;
  name.textContent = goal.goal_name; // 사용자가 쓴 글이라 textContent로만 넣는다
  const tier = document.createElement("span");
  tier.className = `${styles.tier} ${styles[goal.tier] ?? ""}`;
  tier.textContent = TIER_LABELS[goal.tier];
  header.append(name, tier);

  const numbers = document.createElement("p");
  numbers.className = styles.numbers;
  numbers.textContent = goal.numbers;

  const sentence = document.createElement("p");
  sentence.className = styles.sentence;
  sentence.textContent = goal.sentence;

  card.append(header, numbers, sentence);

  const used = goal.links.filter((link) => link.minutes > 0);
  if (used.length > 0) {
    const links = document.createElement("p");
    links.className = styles.links;
    links.textContent = used
      .map((link) => `${link.name} ${link.text}`)
      .join(" · ");
    card.append(links);
  }
  const streak = streakText(goal.streak);
  if (streak !== null) {
    const line = document.createElement("p");
    line.className = styles.streak;
    line.textContent = streak;
    card.append(line);
  }
  if (props.total) {
    const total = document.createElement("p");
    total.className = styles.total;
    total.textContent = props.total;
    card.append(total);
  }
  return card;
}
