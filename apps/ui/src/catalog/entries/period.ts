// 구간 컴포넌트(components/period)의 모습들.

import { createCalendarPicker } from "../../components/period/CalendarPicker";
import { createPeriodListPicker } from "../../components/period/PeriodListPicker";
import { createPeriodView } from "../../components/period/PeriodView";
import { periodContaining } from "../../lib/period";
import { NOW, noop, TODAY } from "../fixtures";
import { text } from "../parts";
import type { CatalogEntry } from "../types";

export const PERIOD_ENTRIES: CatalogEntry[] = [
  {
    id: "calendar-picker",
    title: "날짜 고르기 (CalendarPicker)",
    states: [
      {
        name: "오늘 고름",
        render: () =>
          createCalendarPicker({ selected: TODAY, now: NOW, onSelect: noop }),
      },
    ],
  },
  {
    id: "period-list-picker",
    title: "주·월 고르기 (PeriodListPicker)",
    states: [
      {
        name: "주",
        render: () =>
          createPeriodListPicker({
            unit: "week",
            selected: periodContaining("week", NOW),
            now: NOW,
            onSelect: noop,
          }),
      },
      {
        name: "월",
        render: () =>
          createPeriodListPicker({
            unit: "month",
            selected: periodContaining("month", NOW),
            now: NOW,
            onSelect: noop,
          }),
      },
    ],
  },
  {
    id: "period-view",
    title: "구간 보기 (PeriodView)",
    states: [
      {
        name: "구간 이동 줄과 내용",
        render: () =>
          createPeriodView({
            loadContent: async () =>
              text("이 자리에 구간의 내용(차트 등)이 들어가요."),
          }).element,
      },
    ],
  },
];
