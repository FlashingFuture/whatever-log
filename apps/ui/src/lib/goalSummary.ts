import { processKey } from "./processPick.ts";

/**
 * 가장 길게 수행한 대상과 그 활성 시간(초). 사이트면 site에 도메인이 있고 process는 그 사이트를 본
 * 브라우저다(없거나 null이면 프로세스 전체).
 */
export interface TopProcess {
  process: string;
  active_seconds: number;
  site?: string | null;
}

/**
 * 홈 요약에 "가장 길게 수행한 프로세스"를 어떻게 보여 줄지:
 * - same: 목표 중 가장 길게 수행한 프로세스가 실제로도 가장 길게 수행한 프로세스와 같다 → 하나만 보인다.
 * - goalAndActual: 둘이 다르다 → 목표 중 최장과 실제 최장을 둘 다 보인다.
 * - actualOnly: 목표 쪽 프로세스가 없다(목표가 없거나 연결·수행이 없음) → 실제 최장만 보인다.
 *
 * 실제 최장은 프로세스 단위다. 목표 쪽이 브라우저의 사이트면 그 브라우저 전체와는 다른 대상이므로
 * (사이트는 브라우저의 일부) 같은 것으로 합치지 않고 둘 다 보여 준다.
 */
export type TopBlocks =
  | { kind: "same"; top: TopProcess }
  | { kind: "goalAndActual"; goalTop: TopProcess; actualTop: TopProcess | null }
  | { kind: "actualOnly"; actualTop: TopProcess | null };

/** 두 값을 비교해 위 세 가지 중 하나로 정한다(프로세스 이름은 대소문자를 구분하지 않고 같은지 본다). */
export function chooseTopBlocks(
  goalTop: TopProcess | null,
  actualTop: TopProcess | null,
): TopBlocks {
  if (goalTop === null) {
    return { kind: "actualOnly", actualTop };
  }
  if (
    actualTop !== null &&
    !goalTop.site &&
    processKey(goalTop.process) === processKey(actualTop.process)
  ) {
    return { kind: "same", top: actualTop };
  }
  return { kind: "goalAndActual", goalTop, actualTop };
}

/** 한 목표의 연결 대상별 수행 시간(hub의 GoalProgress에서 이 계산에 쓰는 칸만). */
export interface SummaryTargetsLike {
  processes: readonly { process: string; active_seconds: number }[];
  sites: readonly { browser: string; domain: string; active_seconds: number }[];
}

/**
 * 목표 하나를 고른 요약의 "연결한 프로세스·사이트": 프로세스와 사이트(브라우저를 process로)를 한 목록으로, 수행한 것만 긴 것부터.
 * 비면 그 구간에는 수행한 기록이 없다.
 */
export function summaryTargets(goal: SummaryTargetsLike): TopProcess[] {
  return [
    ...goal.processes.map((item) => ({
      process: item.process,
      active_seconds: item.active_seconds,
    })),
    ...goal.sites.map((item) => ({
      process: item.browser,
      active_seconds: item.active_seconds,
      site: item.domain,
    })),
  ]
    .filter((target) => target.active_seconds > 0)
    .sort((a, b) => b.active_seconds - a.active_seconds);
}
