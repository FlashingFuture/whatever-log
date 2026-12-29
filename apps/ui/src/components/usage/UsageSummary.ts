import type {
  GoalProgress,
  GoalProgressResponse,
  GoalTotals,
  RangeUsage,
} from "../../api";
import { formatDuration } from "../../lib/format";
import {
  type Achievement,
  achievement,
  timePair,
} from "../../lib/goalSelection";
import {
  chooseTopBlocks,
  summaryTargets,
  type TopProcess,
} from "../../lib/goalSummary";
import { createProgressBar } from "../common/ProgressBar";
import {
  createStat,
  createStatDetail,
  createStatText,
  createSummaryAction,
  createSummaryFrame,
  createTargetLink,
  createTimePair,
} from "./SummaryParts";
import styles from "./UsageSummary.module.css";

export interface UsageSummaryProps {
  usage: RangeUsage;
  /** 구간의 목표 수행 시간. 불러오지 못했으면 null(목표 칸만 "-"로 보인다). */
  progress: GoalProgressResponse | null;
  /** 목표별 모든 기기의 합계. 받지 못했으면 null(전체 칸만 "-"로 보인다). */
  totals: GoalTotals | null;
  /** 고른 목표(null = 목표 전체). 지금 목록에 있는 것이어야 한다 — 호출부가 먼저 정리한다. */
  selectedGoalId: number | null;
  /** 관리 링크("목표 프로세스 관리")를 눌렀다. */
  onManageGoals: () => void;
  /** 관리 링크의 글자. 목표 전체는 "목표 프로세스 관리"(기본), 목표 하나는 "연결 관리". */
  manageLabel?: string;
}

/** "가장 길게 수행한 프로세스" 칸. 사이트면 그 사이트를 본 브라우저를 시간 옆에 덧붙인다. 없으면 "-". */
function processStat(label: string, top: TopProcess | null): HTMLElement {
  if (top === null) {
    return createStat(label, createStatText("-"));
  }
  return createStat(
    label,
    createTargetLink(top),
    top.site
      ? `${formatDuration(top.active_seconds)} · ${top.process}`
      : formatDuration(top.active_seconds),
  );
}

/**
 * "목표 수행 시간"의 값: `전체 xx분 | 현 기기 xx분`. 전체는 모든 기기를 더한 것이고 현 기기는 이 PC의 것이다. 전체를 알 수 없으면
 * (합계를 받지 못함) 전체 칸만 "-"다.
 */
function timeValue(
  goals: readonly GoalProgress[],
  selectedId: number | null,
  totals: GoalTotals | null,
): HTMLElement {
  const pair = timePair(goals, selectedId, totals);
  return createTimePair([
    { label: "전체", seconds: pair.total },
    { label: "현 기기", seconds: pair.device },
  ]);
}

/**
 * 달성률 블록: 큰 퍼센트, 막대(100%에서 멈춘다 — 넘친 만큼은 글자로 보인다), 목표량 대비 수행 시간. 구간에 목표를 적용하는 날이 없으면 "-"와
 * 이유만 보인다. 분자가 이 PC만의 값이면(전체를 못 받음) 그렇다고 적는다.
 */
function achievementBlock(rate: Achievement | null): HTMLElement {
  const block = createStat(
    "달성률",
    createStatText(rate === null ? "-" : `${rate.percent}%`),
    rate === null
      ? "이 구간에는 목표를 적용하는 날이 없어요."
      : `목표 ${formatDuration(rate.targetSeconds)} 중 ${formatDuration(rate.achievedSeconds)}${rate.basis === "device" ? " · 현 기기 기준" : ""}`,
  );
  if (rate !== null) {
    // 퍼센트 바로 아래, 설명 위
    block.children[1]?.after(createProgressBar("달성률", rate.percent));
  }
  return block;
}

/** 고른 목표에 연결한 프로세스·사이트와 각각의 수행 시간(긴 것부터 — lib/goalSummary). 수행한 것이 없으면 안내만 보인다. */
function goalBreakdown(goal: GoalProgress): HTMLElement {
  const targets = summaryTargets(goal);
  const block = document.createElement("div");
  block.className = styles.stat;
  const label = document.createElement("div");
  label.className = styles.label;
  label.textContent = "연결한 프로세스·사이트";
  block.append(label);
  if (targets.length === 0) {
    block.append(createStatDetail("이 구간에는 수행한 기록이 없어요."));
    return block;
  }
  const list = document.createElement("ul");
  list.className = styles.targets;
  for (const target of targets) {
    const item = document.createElement("li");
    item.className = styles.target;
    const time = document.createElement("span");
    time.className = styles.targetTime;
    time.textContent = formatDuration(target.active_seconds);
    item.append(createTargetLink(target), time);
    list.append(item);
  }
  block.append(list);
  return block;
}

/**
 * 홈 왼쪽 요약: 목표 수행 시간(`전체 | 현 기기`), 달성률, 가장 길게 수행한 프로세스(목표 중 / 실제),
 * 그 아래 목표 관리 링크(목표를 고르는 단추는 요약 위, 페이지 맨 위에 있다). 목표 하나를 고르면 그 목표의 시간과, 연결한 프로세스·사이트별 수행 시간을 보인다.
 * 값은 모두 서버가 계산한 것(목표 수행은 packages/goals, 실제는 packages/aggregation)을 그대로
 * 보여 주고, 화면은 둘이 같은 프로세스인지만 보아 하나로 합친다.
 */
export function createUsageSummary(props: UsageSummaryProps): HTMLElement {
  const container = createSummaryFrame();

  const { progress, usage } = props;
  const selectedGoal =
    progress?.goals.find((goal) => goal.id === props.selectedGoalId) ?? null;
  if (progress === null) {
    container.append(createStat("목표 수행 시간", createStatText("-")));
  } else if (selectedGoal !== null) {
    container.append(
      createStat(
        "목표 수행 시간",
        timeValue(progress.goals, selectedGoal.id, props.totals),
      ),
      achievementBlock(
        achievement(progress.goals, selectedGoal.id, props.totals),
      ),
      goalBreakdown(selectedGoal),
    );
  } else {
    container.append(
      createStat(
        "목표 수행 시간",
        timeValue(progress.goals, null, props.totals),
      ),
      achievementBlock(achievement(progress.goals, null, props.totals)),
    );
  }

  const blocks = chooseTopBlocks(
    progress?.summary.top ?? null,
    usage.summary.top,
  );
  if (selectedGoal !== null) {
    // 목표 하나를 보는 중에는 위의 "연결한 프로세스·사이트"가 그 목표에서 가장 길게 수행한 것까지 보여 준다
  } else if (blocks.kind === "same") {
    container.append(processStat("가장 길게 수행한 프로세스", blocks.top));
  } else if (blocks.kind === "goalAndActual") {
    container.append(
      processStat("목표 중 가장 길게 수행한 프로세스", blocks.goalTop),
      processStat("실제 가장 길게 수행한 프로세스", blocks.actualTop),
    );
  } else {
    container.append(
      processStat("실제 가장 길게 수행한 프로세스", blocks.actualTop),
    );
  }

  const manage = createSummaryAction(
    props.manageLabel ?? "목표 프로세스 관리",
    props.onManageGoals,
  );
  // 15초 갱신으로 요약이 다시 그려져도 포커스가 같은 버튼으로 이어진다(PeriodView의 data-focus-key).
  manage.dataset.focusKey = "goal-manage";
  container.append(manage);
  return container;
}
