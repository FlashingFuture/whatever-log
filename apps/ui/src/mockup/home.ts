// 홈(첫 화면, 오늘 현황) 시안: 목표별 오늘 카드 · 오늘 손볼 것 · 어제 보고서 · 오늘 많이 쓴 프로세스.

import { ALERTS, GOALS, REPORT_GOAL, USAGE } from "../catalog/fixtures";
import { createIcon } from "../components/common/Icon";
import { createReportCard } from "../components/report/ReportCard";
import { createUsageRow } from "../components/usage/UsageRow";
import { formatDuration } from "../lib/format";
import { MOCK_PROGRESS } from "./data";
import styles from "./Mockup.module.css";

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  className: string,
  text = "",
): HTMLElementTagNameMap[K] {
  const element = document.createElement(tag);
  element.className = className;
  element.textContent = text;
  return element;
}

function section(title: string, ...children: Node[]): HTMLElement {
  const box = document.createElement("section");
  box.setAttribute("aria-label", title);
  box.append(el("h2", styles.sectionTitle, title), ...children);
  return box;
}

/** 목표 하나의 오늘: 시간·목표량·%·연속 달성, 다음 알림 마감. */
function goalCard(goalId: number): HTMLElement {
  const goal = GOALS.find((item) => item.id === goalId);
  const progress = MOCK_PROGRESS.goals.find((item) => item.id === goalId);
  const minutes = Math.round((progress?.active_seconds ?? 0) / 60);
  const target = goal?.daily_target_minutes ?? 0;
  const rate =
    target > 0 ? Math.min(100, Math.round((minutes / target) * 100)) : 0;
  const card = el("article", styles.card);
  const head = el("div", styles.cardHead);
  const streak = goalId === REPORT_GOAL.goal_id ? REPORT_GOAL.streak : 0;
  head.append(
    el("span", styles.cardName, goal?.name ?? ""),
    el("span", styles.muted, streak > 0 ? `연속 ${streak}일` : ""),
  );
  const track = el("div", styles.track);
  const fill = el("div", styles.fill);
  fill.style.width = `${rate}%`;
  track.append(fill);
  const next = ALERTS.alerts.find(
    (alert) => alert.goal_id === goalId && alert.state === "pending",
  );
  card.append(
    head,
    el("span", styles.big, `${rate}%`),
    track,
    el(
      "p",
      styles.muted,
      `${formatDuration(minutes * 60)} / ${formatDuration(target * 60)}`,
    ),
    el(
      "p",
      styles.muted,
      next
        ? `다음 알림: ${next.deadline}까지 ${next.min_minutes}분 (지금 ${next.active_minutes}분)`
        : "오늘은 알림이 없어요",
    ),
  );
  return card;
}

/** 오늘 많이 쓴 프로세스 몇 개(▶ 실행). */
function topProcesses(): HTMLElement {
  const list = el("div", styles.stack);
  list.style.gap = "var(--space-2)";
  const max = Math.max(...USAGE.by_process.map((row) => row.total_seconds));
  for (const usage of USAGE.by_process) {
    const label = document.createElement("span");
    label.textContent = usage.process;
    const row = createUsageRow({
      label,
      usage,
      maxTotal: max,
      description: usage.process,
    });
    const line = el("div", styles.goalHead);
    // 실행 단추 자리. 진짜 LaunchButton은 hub에 실행을 요청하므로 시안에서는 모양만 둔다(가짜 자료를 보다가 실제 프로그램이 열리지 않게).
    line.append(row, createIcon("play", 16));
    list.append(line);
  }
  return list;
}

export function homeScreen(): Node[] {
  const today = el("div", styles.grid);
  today.append(goalCard(1), goalCard(2));

  const fix = el("article", `${styles.card} ${styles.warn}`);
  fix.append(
    el("span", styles.cardName, "알림 에이전트가 멈췄어요"),
    el("p", styles.muted, "시작 메뉴의 whatever.log를 열면 다시 시작돼요."),
  );

  const yesterday = el("div", styles.stack);
  yesterday.style.gap = "var(--space-2)";
  const open = el("a", styles.link, "보고서 열기 · 회고를 아직 쓰지 않았어요");
  (open as HTMLAnchorElement).href = "#";
  yesterday.append(createReportCard({ goal: REPORT_GOAL, total: 110 }), open);

  const columns = el("div", styles.columns3);
  const left = el("div", styles.stack);
  left.append(
    section("오늘 목표", today),
    section("오늘 많이 쓴 프로세스", topProcesses()),
  );
  const right = el("div", styles.stack);
  right.append(
    section("손볼 것", fix),
    section("어제 보고서 (이 PC)", yesterday),
  );
  columns.append(left, right);
  return [columns];
}
