import assert from "node:assert/strict";
import { test } from "node:test";

import {
  dayNavigation,
  formatReportMinutes,
  goalScreenReportDay,
  NOTE_INCOMPLETE,
  NOTE_LOCAL,
  referenceLines,
  reportDayTitle,
  reportRows,
  reportSettingText,
  shiftDay,
  yesterdayOf,
} from "../../src/lib/report.ts";

const NOW = new Date(2026, 11, 9, 10, 0); // 12월 9일(수) 이 PC 시각

test("날짜 옮기기는 달·해를 넘는다", () => {
  assert.equal(shiftDay("2026-12-01", -1), "2026-11-30");
  assert.equal(shiftDay("2026-12-31", 1), "2027-01-01");
  assert.equal(shiftDay("2024-02-28", 1), "2024-02-29");
  assert.equal(yesterdayOf(NOW), "2026-12-08");
  assert.equal(yesterdayOf(new Date(2027, 0, 1, 0, 30)), "2026-12-31");
});

test("제목: 어제는 '어제', 다른 날은 요일을 붙인다", () => {
  assert.equal(reportDayTitle("2026-12-08", NOW), "어제 · 12월 8일");
  assert.equal(reportDayTitle("2026-12-04", NOW), "12월 4일 (금)");
  assert.equal(reportDayTitle("2025-12-31", NOW), "2025년 12월 31일 (수)");
});

test("날짜 이동은 볼 수 있는 범위 안에서만", () => {
  assert.deepEqual(dayNavigation("2026-12-08", "2026-10-10", "2026-12-08"), {
    previous: "2026-12-07",
    next: null,
  });
  assert.deepEqual(dayNavigation("2026-10-10", "2026-10-10", "2026-12-08"), {
    previous: null,
    next: "2026-10-11",
  });
  // 범위보다 앞의(이미 쓴) 보고서를 보고 있으면 앞으로는 더 가지 않고 뒤로만 간다
  assert.deepEqual(dayNavigation("2026-09-01", "2026-10-10", "2026-12-08"), {
    previous: null,
    next: "2026-09-02",
  });
});

const CARD = {
  minutes: 102,
  target_minutes: 120,
  rate: 85,
  streak: 3,
  links: [
    { name: "Code.exe", minutes: 70 },
    { name: "github.com", minutes: 32 },
    { name: "Slack.exe", minutes: 0 },
  ],
};

test("보고서 칸은 지표만 보인다: 이 PC 시간, 목표와 %, 연속 달성, 시간이 있는 연결", () => {
  assert.deepEqual(reportRows(CARD), [
    { label: "이 PC", value: "1시간 42분" },
    { label: "목표", value: "2시간 (85%)" },
    { label: "연속 달성", value: "3일" },
    { label: "연결별", value: "Code.exe 1시간 10분 · github.com 32분" },
  ]);
});

test("목표 없는 요일은 목표 대신 그렇다고, 연결 시간이 없으면 그 줄은 없고, 합계를 알면 마지막 줄에", () => {
  const rows = reportRows(
    { ...CARD, target_minutes: 0, rate: null, streak: 0, links: [] },
    130,
  );
  assert.deepEqual(rows, [
    { label: "이 PC", value: "1시간 42분" },
    { label: "목표", value: "목표 없는 날" },
    { label: "연속 달성", value: "0일" },
    { label: "모든 기기 합계", value: "2시간 10분" },
  ]);
});

test("분 표기는 서버 메일과 같다", () => {
  assert.equal(formatReportMinutes(0), "0분");
  assert.equal(formatReportMinutes(45), "45분");
  assert.equal(formatReportMinutes(120), "2시간");
  assert.equal(formatReportMinutes(200), "3시간 20분");
});

const GOALS = [
  { goal_id: 1, minutes: 60 },
  { goal_id: 2, minutes: 30 },
];

function lines(
  totals: Parameters<typeof referenceLines>[0]["totals"],
  lastSyncSuccess: string | null = null,
) {
  return referenceLines({
    day: "2026-12-08",
    goals: GOALS,
    totals,
    lastSyncSuccess,
  });
}

test("동기화한 합계는 목표마다 서버 합계와 이 PC 값 중 큰 쪽이다", () => {
  const result = lines(
    {
      state: "synced",
      goals: [
        { id: 1, minutes: 130 },
        { id: 2, minutes: 10 },
      ],
    },
    new Date(2026, 11, 9, 0, 3).toISOString(),
  );
  assert.equal(result.totals.get(1), 130);
  assert.equal(result.totals.get(2), 30); // 서버가 아직 이 PC 몫을 덜 받았다
  assert.equal(result.note, null);
});

test("그다음 날 0시 전의 동기화가 마지막이면 아직 다 모이지 않은 값이다", () => {
  const synced = { state: "synced" as const, goals: [] };
  assert.equal(
    lines(synced, new Date(2026, 11, 8, 23, 59).toISOString()).note,
    NOTE_INCOMPLETE,
  );
  assert.equal(lines(synced, null).note, NOTE_INCOMPLETE);
});

test("이 PC만이면 한 줄로 알리고, 합계를 모르면 아무것도 보이지 않는다", () => {
  const local = lines({ state: "local", goals: [] });
  assert.equal(local.totals.size, 0);
  assert.equal(local.note, NOTE_LOCAL);
  for (const totals of [null, { state: "unavailable" as const, goals: [] }]) {
    const unknown = lines(totals);
    assert.equal(unknown.totals.size, 0);
    assert.equal(unknown.note, null);
  }
});

test("홈 카드의 보고서 알림 한 줄", () => {
  assert.equal(
    reportSettingText({ enabled: true, send_time: "09:00" }),
    "매일 09:00에 어제 보고서가 준비됐다고 알려요.",
  );
  assert.match(
    reportSettingText({ enabled: false, send_time: "09:00" }),
    /^꺼져 있어요/,
  );
});

test("목표 화면의 보고서 날: 오늘을 보면 어제, 지난 날이면 그날, 주·월이면 없다", () => {
  const now = new Date(2026, 11, 8, 14, 0);
  const day = (y: number, m: number, d: number) => ({
    unit: "day" as const,
    start: new Date(y, m, d),
    end: new Date(y, m, d + 1),
  });
  assert.equal(goalScreenReportDay(day(2026, 11, 8), now), "2026-12-07");
  assert.equal(goalScreenReportDay(day(2026, 11, 5), now), "2026-12-05");
  assert.equal(
    goalScreenReportDay(day(2026, 0, 1), new Date(2026, 0, 1)),
    "2025-12-31",
  );
  assert.equal(
    goalScreenReportDay(
      {
        unit: "week",
        start: new Date(2026, 11, 7),
        end: new Date(2026, 11, 14),
      },
      now,
    ),
    null,
  );
});
