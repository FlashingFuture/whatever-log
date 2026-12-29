import { describePeriod, type PeriodLike, periodStatus } from "./goalPeriod.ts";

/** 월=0 … 일=6(파이썬 weekday()와 같다 — 서버가 쓰는 번호). */
export const WEEKDAY_LABELS = [
  "월",
  "화",
  "수",
  "목",
  "금",
  "토",
  "일",
] as const;

const WEEKDAYS = [0, 1, 2, 3, 4];
const WEEKEND = [5, 6];

/**
 * 적용 요일을 짧은 글자로: 7일이면 "매일", 월~금이면 "평일", 토·일이면 "주말", 그 밖에는 "월·수·금"처럼
 * 요일 순서대로 이어 붙인다. 중복과 순서는 정리해서 본다.
 */
export function formatWeekdays(days: readonly number[]): string {
  const sorted = [...new Set(days)].sort((a, b) => a - b);
  const same = (target: number[]) =>
    sorted.length === target.length &&
    sorted.every((day, index) => day === target[index]);
  if (sorted.length === 7) {
    return "매일";
  }
  if (same(WEEKDAYS)) {
    return "평일";
  }
  if (same(WEEKEND)) {
    return "주말";
  }
  return sorted.map((day) => WEEKDAY_LABELS[day] ?? "?").join("·");
}

/** 목표 시간(분)을 사람이 읽는 글자로: 45분, 1시간, 1시간 30분. */
export function formatTarget(minutes: number): string {
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  if (hours === 0) {
    return `${rest}분`;
  }
  return rest === 0 ? `${hours}시간` : `${hours}시간 ${rest}분`;
}

/** 목표 화면 제목 아래 한 줄에 쓰는 목표의 칸들. */
export interface GoalLike extends PeriodLike {
  daily_target_minutes: number;
  weekdays: readonly number[];
  processes: readonly unknown[];
  sites: readonly unknown[];
}

/**
 * 목표 화면에서 목표 이름 아래 한 줄로 그 목표를 설명한다: "하루 2시간 · 평일 · 프로세스 3개 · 사이트 1개".
 * 기간이 있으면 요일 뒤에 붙이고(상태 포함), 연결한 것이 하나도 없으면 "연결된 프로세스 없음"이라고 적는다.
 */
export function describeGoal(
  goal: GoalLike,
  today: string,
  now: Date = new Date(),
): string {
  const links = [
    goal.processes.length > 0 ? `프로세스 ${goal.processes.length}개` : "",
    goal.sites.length > 0 ? `사이트 ${goal.sites.length}개` : "",
  ].filter(Boolean);
  return [
    `하루 ${formatTarget(goal.daily_target_minutes)}`,
    formatWeekdays(goal.weekdays),
    periodStatus(goal, today) === "none"
      ? ""
      : describePeriod(goal, today, now),
    links.length === 0 ? "연결된 프로세스 없음" : links.join(" · "),
  ]
    .filter(Boolean)
    .join(" · ");
}
