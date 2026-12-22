// 하루 보고서 화면의 규칙(DOM·hub를 모르는 순수 로직). 보고서의 값은 hub가 작성해 준 그대로이고(바뀌지 않는다), 여기서는 날짜 이동,
// 지표를 글자로 옮기기, 보고서 밖의 참고 값(모든 기기 합계)만 정한다(docs/goals.md "하루 보고서").

import { formatDayText } from "./goalPeriod.ts";
import { dayRange, localDay } from "./goalSelection.ts";
import { isCurrentPeriod, type Period, shiftPeriod } from "./period.ts";

/** 그날에 보고서가 없을 때의 안내(hub의 status마다). 보고서 화면과 목표 화면의 보고서 자리가 같이 쓴다. */
export const REPORT_STATUS_TEXT: Record<
  "none" | "not_ready" | "out_of_range",
  string
> = {
  none: "이날은 보고서가 없어요. 기간 안이고 프로세스나 사이트를 연결한 목표가 있던 날에만 보고서를 써요.",
  not_ready:
    "어제 보고서는 오늘 00:05부터 볼 수 있어요. 어제의 마지막 기록이 다 쓰일 때까지 조금만 기다려 주세요.",
  out_of_range:
    "이날은 보고서를 쓰지 않아요. 지난 60일 안의 날(어제까지)만 열 수 있어요.",
};

/**
 * 목표 화면의 보고서 자리가 보일 날: 일 구간이면 오늘을 보는 중엔 **어제**(오늘 것은 다음 날 00:05에 생긴다), 지난 날을 고르면 그날.
 * 주·월 구간이면 null — 그때는 구간 보고서(`goalScreenReportRange`).
 */
export function goalScreenReportDay(period: Period, now: Date): string | null {
  if (period.unit !== "day") {
    return null;
  }
  const day = localDay(period.start);
  return day === localDay(now) ? yesterdayOf(now) : day;
}

/** 목표 화면의 주·월 보고서가 볼 날들(양끝 포함). current는 지금 구간이라 어제까지, previous는 지금 구간에 끝난 날이 없어 지난 구간을 대신 본다. */
export interface ReportRange {
  unit: "week" | "month";
  start: string;
  end: string;
  current: boolean;
  previous: boolean;
}

/**
 * 목표 화면의 보고서 자리가 볼 구간(주·월 — 일이면 null): 지난 구간은 그 구간 전체, 지금 구간은 **어제까지**(오늘 것은 다음 날 생긴다).
 * 지금 구간에 끝난 날이 없으면(월요일·매달 1일) 지난 구간 전체를 대신 보고 그렇다고 적는다(docs/versions/1.0.0.md "목표 화면의 보고서").
 */
export function goalScreenReportRange(
  period: Period,
  now: Date,
): ReportRange | null {
  if (period.unit === "day") {
    return null;
  }
  const { from, to } = dayRange(period.start, period.end);
  if (!isCurrentPeriod(period, now)) {
    return {
      unit: period.unit,
      start: from,
      end: to,
      current: false,
      previous: false,
    };
  }
  const yesterday = yesterdayOf(now);
  if (yesterday < from) {
    const before = shiftPeriod(period, -1);
    const range = dayRange(before.start, before.end);
    return {
      unit: period.unit,
      start: range.from,
      end: range.to,
      current: false,
      previous: true,
    };
  }
  return {
    unit: period.unit,
    start: from,
    end: yesterday,
    current: true,
    previous: false,
  };
}

/** 구간 보고서의 제목: "이번 주 보고서 (어제까지)", "지난달 보고서", 지난 구간은 "12월 1일 ~ 12월 7일 보고서". */
export function periodReportTitle(range: ReportRange, now: Date): string {
  const name = range.unit === "week" ? "주" : "달";
  if (range.current) {
    return `이번 ${name} 보고서 (어제까지)`;
  }
  if (range.previous) {
    return range.unit === "week" ? "지난주 보고서" : "지난달 보고서";
  }
  return `${formatDayText(range.start, now)} ~ ${formatDayText(range.end, now)} 보고서`;
}

/** 구간 보고서 위의 안내: 지난 구간을 대신 보는 까닭, 몇 날 치인지(빠진 날이 있을 때), 어제가 아직 안 더해졌는지. */
export function periodReportNotes(
  range: ReportRange,
  report: { days: number; counted_days: number; waiting: boolean },
): string[] {
  const notes: string[] = [];
  if (range.previous) {
    notes.push(
      range.unit === "week"
        ? "이번 주는 아직 끝난 날이 없어 지난주 보고서를 보여요."
        : "이번 달은 아직 끝난 날이 없어 지난달 보고서를 보여요.",
    );
  }
  if (report.waiting) {
    notes.push("어제 보고서는 오늘 00:05부터 더해져요.");
  }
  const missing = report.days - report.counted_days - (report.waiting ? 1 : 0);
  if (missing > 0) {
    notes.push(
      `${report.days}일 중 ${report.counted_days}일 치예요. 지난 60일보다 오래된 날은 보고서를 쓰지 않아요.`,
    );
  }
  return notes;
}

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

/** 참고 줄 아래 한 줄: 로그인·동기화를 하지 않아 이 PC의 값만 있을 때. */
export const NOTE_LOCAL = "이 PC의 기록만 있어요.";
/** 참고 줄 아래 한 줄: 이 PC가 그날이 끝난 뒤로 아직 동기화하지 않았을 때. */
export const NOTE_INCOMPLETE =
  "아직 다 모이지 않은 값이에요. 다른 기기의 기록은 그 기기가 동기화한 뒤에 더해져요.";

/** 보고서 밖의 참고 줄에 쓰는 값들(hub의 all-devices·동기화 상태에서 필요한 것만). */
export interface TotalsLike {
  state: "local" | "synced" | "unavailable";
  goals: { id: number; minutes: number }[];
}

export interface ReferenceLines {
  /** 목표 id → 모든 기기 합계(분). 합계를 모르면 비어 있다. */
  totals: Map<number, number>;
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
}): ReferenceLines {
  const lines: ReferenceLines = { totals: new Map(), note: null };
  const { totals } = input;
  if (totals === null || totals.state === "unavailable") {
    return lines;
  }
  if (totals.state === "local") {
    lines.note = NOTE_LOCAL;
    return lines;
  }
  const server = new Map(totals.goals.map((goal) => [goal.id, goal.minutes]));
  for (const goal of input.goals) {
    lines.totals.set(
      goal.goal_id,
      Math.max(server.get(goal.goal_id) ?? 0, goal.minutes),
    );
  }
  const [year, month, date] = input.day.split("-").map(Number);
  const nextMidnight = new Date(year, month - 1, date + 1);
  const synced =
    input.lastSyncSuccess !== null &&
    new Date(input.lastSyncSuccess).getTime() >= nextMidnight.getTime();
  if (!synced) {
    lines.note = NOTE_INCOMPLETE;
  }
  return lines;
}

/** 보고서 칸의 지표 한 줄(이름 · 값). */
export interface ReportRow {
  label: string;
  value: string;
}

/**
 * 보고서 칸 하나의 지표 표: 이 PC 시간, 목표(목표량과 %, 목표 없는 요일이면 그렇다고), 구간 보고서면 달성한 날, 연속 달성, 연결별 시간(시간이 있는 것만), 그리고 알면
 * 모든 기기 합계(보고서 밖의 참고 값). 문장·단계 이름은 없다 — 값만 보인다.
 */
export function reportRows(
  goal: {
    minutes: number;
    target_minutes: number;
    rate: number | null;
    streak: number;
    links: readonly { name: string; minutes: number }[];
    /** 구간 보고서면 달성한 날 / 목표가 있던 날(하루 보고서는 없다). */
    met_days?: number;
    target_days?: number;
  },
  total?: number,
): ReportRow[] {
  const period = goal.met_days !== undefined && goal.target_days !== undefined;
  const rows: ReportRow[] = [
    { label: "이 PC", value: formatReportMinutes(goal.minutes) },
    {
      label: "목표",
      value:
        goal.target_minutes > 0
          ? `${formatReportMinutes(goal.target_minutes)} (${goal.rate ?? 0}%)`
          : period
            ? "목표 없는 날만 있어요"
            : "목표 없는 날",
    },
  ];
  if (period) {
    rows.push({
      label: "달성한 날",
      value: `${goal.met_days}일 / ${goal.target_days}일`,
    });
  }
  rows.push({ label: "연속 달성", value: `${goal.streak}일` });
  const used = goal.links.filter((link) => link.minutes > 0);
  if (used.length > 0) {
    rows.push({
      label: "연결별",
      value: used
        .map((link) => `${link.name} ${formatReportMinutes(link.minutes)}`)
        .join(" · "),
    });
  }
  if (total !== undefined) {
    rows.push({ label: "모든 기기 합계", value: formatReportMinutes(total) });
  }
  return rows;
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
