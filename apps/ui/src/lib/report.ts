// 하루 보고서 화면의 규칙(DOM·hub를 모르는 순수 로직). 보고서의 숫자·문장은 hub가 작성해 준 그대로 보이고(바뀌지 않는다), 여기서는 날짜 이동,
// 단계 표시, 보고서 밖의 참고 줄(모든 기기 합계)만 정한다(docs/goals.md "하루 보고서").

import { formatDayText } from "./goalPeriod.ts";
import { localDay } from "./goalSelection.ts";

/** 회고 글자 수의 상한(서버 규칙과 같다 — 넘으면 서버가 거절한다). */
export const MAX_REFLECTION_LENGTH = 2000;

/** `YYYY-MM-DD`에서 delta일 옮긴 날(달력 계산이라 일광절약시간과 무관하다). */
export function shiftDay(day: string, delta: number): string {
  const [year, month, date] = day.split("-").map(Number);
  return localDay(new Date(year, month - 1, date + delta));
}

/** 어제(이 PC의 로컬 날짜) — 보고서 주소에 날짜가 없을 때 여는 날. */
export function yesterdayOf(now: Date): string {
  return shiftDay(localDay(now), -1);
}

/** 보고서 제목의 날짜: 어제면 "어제 · 12월 8일", 아니면 "12월 5일 (금)". */
export function reportDayTitle(day: string, now: Date): string {
  const text = formatDayText(day, now);
  if (day === yesterdayOf(now)) {
    return `어제 · ${text}`;
  }
  const [year, month, date] = day.split("-").map(Number);
  const weekday = "일월화수목금토"[new Date(year, month - 1, date).getDay()];
  return `${text} (${weekday})`;
}

/** 날짜 이동 단추를 쓸 수 있는가: 앞(이전 날)은 범위의 첫날보다 뒤일 때, 뒤(다음 날)는 마지막 날(어제)보다 앞일 때. */
export function dayNavigation(
  day: string,
  firstDay: string,
  lastDay: string,
): { previous: string | null; next: string | null } {
  return {
    previous: day > firstDay ? shiftDay(day, -1) : null,
    next: day < lastDay ? shiftDay(day, 1) : null,
  };
}

export type ReportTier =
  | "off_day"
  | "none"
  | "low"
  | "partial"
  | "close"
  | "achieved"
  | "exceeded";

/** 단계의 짧은 이름 — 색과 함께 늘 글자로 보인다(색에만 기대지 않는다). */
export const TIER_LABELS: Record<ReportTier, string> = {
  off_day: "쉬는 날",
  none: "기록 없음",
  low: "조금",
  partial: "절반쯤",
  close: "거의",
  achieved: "달성",
  exceeded: "넘김",
};

/** 연속 달성 표시: 이틀 이상 이어졌을 때만(하루는 "연속"이라 부르지 않는다). 이 PC 기록으로 센 값이다. */
export function streakText(streak: number): string | null {
  return streak >= 2 ? `연속 달성 ${streak}일 (이 PC)` : null;
}

/** 보고서 밖의 참고 줄에 쓰는 값들(hub의 all-devices·동기화 상태에서 필요한 것만). */
export interface TotalsLike {
  state: "local" | "synced" | "unavailable";
  goals: { id: number; minutes: number }[];
}

export interface ReferenceLines {
  /** 목표 id → "모든 기기 합계 2시간 10분". 합계를 모르면 비어 있다. */
  totals: Map<number, string>;
  /** 칸들 아래 한 줄(이 PC만 / 아직 다 모이지 않음). 없으면 null. */
  note: string | null;
}

/**
 * 참고 줄: 모든 기기 합계는 목표마다 서버 합계와 이 PC 값 중 큰 쪽(홈과 같은 규칙). 로그인·동기화를 하지 않으면 "이 PC의 기록만" 한 줄,
 * 서버에 닿지 못했으면 아무것도 보이지 않는다(보고서는 그대로다). 이 PC의 마지막 동기화 성공이 그다음 날 0시 전이면 "아직 다 모이지 않은 값"을
 * 붙인다 — 다른 기기의 몫은 그 기기가 동기화한 뒤에 더해진다.
 */
export function referenceLines(input: {
  day: string;
  goals: readonly { goal_id: number; minutes: number }[];
  totals: TotalsLike | null;
  lastSyncSuccess: string | null;
  texts: { total: string; note_local: string; note_incomplete: string };
  formatMinutes: (minutes: number) => string;
}): ReferenceLines {
  const lines: ReferenceLines = { totals: new Map(), note: null };
  const { totals, texts } = input;
  if (totals === null || totals.state === "unavailable") {
    return lines;
  }
  if (totals.state === "local") {
    lines.note = texts.note_local;
    return lines;
  }
  const server = new Map(totals.goals.map((goal) => [goal.id, goal.minutes]));
  for (const goal of input.goals) {
    const minutes = Math.max(server.get(goal.goal_id) ?? 0, goal.minutes);
    lines.totals.set(
      goal.goal_id,
      texts.total.replace("{total}", input.formatMinutes(minutes)),
    );
  }
  const [year, month, date] = input.day.split("-").map(Number);
  const nextMidnight = new Date(year, month - 1, date + 1);
  const synced =
    input.lastSyncSuccess !== null &&
    new Date(input.lastSyncSuccess).getTime() >= nextMidnight.getTime();
  if (!synced) {
    lines.note = texts.note_incomplete;
  }
  return lines;
}

/** 분을 서버 메일·보고서와 같은 글자로("45분", "2시간", "3시간 20분"). */
export function formatReportMinutes(minutes: number): string {
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  if (hours === 0) {
    return `${rest}분`;
  }
  return rest === 0 ? `${hours}시간` : `${hours}시간 ${rest}분`;
}

/** 홈 알림 카드의 보고서 알림 한 줄: "매일 09:00에 어제 보고서를 알려요" / "꺼져 있어요". */
export function reportSettingText(settings: {
  enabled: boolean;
  send_time: string;
}): string {
  return settings.enabled
    ? `매일 ${settings.send_time}에 어제 보고서가 준비됐다고 알려요.`
    : "꺼져 있어요. 보고서는 보고서 탭에서 언제든 볼 수 있어요.";
}
