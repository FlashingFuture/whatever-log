import { formatDuration } from "../../lib/format";
import {
  createStat,
  createSummaryAction,
  createSummaryFrame,
  createTimePair,
} from "./SummaryParts";
import type { UsageNumbers } from "./UsageRow";

export interface ProcessSummaryProps {
  /** 고른 구간에서 이 프로세스의 사용 시간(칸을 모두 더한 것). */
  usage: UsageNumbers;
  /** "프로세스 연결"을 눌렀다(목표 목록 팝업을 연다). */
  onLinkGoal: () => void;
}

/**
 * 프로세스 상세 왼쪽 요약: 고른 구간의 사용 시간(`활성 | 총`, 아래에 유휴·백그라운드)과 그 아래 "프로세스 연결"(이 프로세스를 목표에 연결).
 * 목표 화면의 요약과 같은 칸 모양을 쓴다.
 */
export function createProcessSummary(props: ProcessSummaryProps): HTMLElement {
  const container = createSummaryFrame();
  const { usage } = props;
  const link = createSummaryAction("프로세스 연결", props.onLinkGoal);
  // 15초 갱신으로 요약이 다시 그려져도 포커스가 같은 버튼으로 이어진다(PeriodView의 data-focus-key).
  link.dataset.focusKey = "process-link";
  container.append(
    createStat(
      "사용 시간",
      createTimePair([
        { label: "활성", seconds: usage.active_seconds },
        { label: "총", seconds: usage.total_seconds },
      ]),
      `유휴 ${formatDuration(usage.idle_seconds)} · 백그라운드 ${formatDuration(usage.background_seconds)}`,
    ),
    link,
  );
  return container;
}
