// 시안만 쓰는 가짜 자료: 모음 화면의 자료(catalog/fixtures)를 시안의 두 목표에 맞춰 채운다(홈 카드가 목표마다 하나). 모음 화면의 기준 스크린샷을 바꾸지 않으려고 따로 둔다.

import type { GoalProgressResponse } from "../api";
import { PROGRESS } from "../catalog/fixtures";

/** 두 목표 모두의 진행 자료(목표 2는 아직 한 일이 없다). 캐러셀로 어느 목표를 골라도 요약·차트가 그 목표를 보인다. */
export const MOCK_PROGRESS: GoalProgressResponse = {
  ...PROGRESS,
  goals: [
    ...PROGRESS.goals,
    {
      id: 2,
      name: "운동 기록 정리",
      active_seconds: 0,
      target_minutes: 30,
      processes: [],
      sites: [],
      start_date: "2026-12-01",
      end_date: "2026-12-31",
    },
  ],
};
