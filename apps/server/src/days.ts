/**
 * 달력 날짜(`YYYY-MM-DD`)와 그 날 UTC 자정(ms) 사이의 변환. 목표 기간·달성도 입력 검사와 보고서 일정 계산이 같은 규칙을 쓰게 한 곳에 둔다.
 * 날짜에는 시간대가 없다 — 어느 시간대의 날짜인지는 호출부가 안다(달성도는 기기의 날짜, 보고서는 구독의 시간대).
 */

export const DAY_MS = 24 * 60 * 60 * 1000;

const DAY_FORMAT = /^\d{4}-\d{2}-\d{2}$/;

/** `YYYY-MM-DD`가 실제 달력의 날짜면 그 날의 UTC 자정(ms), 아니면 null(형식이 다르거나 2026-02-30 같은 없는 날). */
export function parseDay(value: unknown): number | null {
  if (typeof value !== "string" || !DAY_FORMAT.test(value)) return null;
  const ms = Date.parse(`${value}T00:00:00.000Z`);
  return Number.isNaN(ms) || dayAt(ms) !== value ? null : ms;
}

/** UTC 시각(ms)이 속한 날의 `YYYY-MM-DD`. */
export function dayAt(ms: number): string {
  return new Date(ms).toISOString().slice(0, 10);
}
