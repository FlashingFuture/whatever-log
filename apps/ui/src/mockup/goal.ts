// 목표 화면 시안: 캐러셀로 목표를 넘기며 그 목표의 일(연결·알림 규칙·고치기)까지 한 화면에서. 구역 배치를 세 가지로 견준다
// (docs/versions/1.0.0.md "정보 구조 — 아직 정할 것: 목표 화면의 구역 배치").

import { ALERTS, GOALS, noop, REPORT_GOAL, USAGE } from "../catalog/fixtures";
import { createButton } from "../components/common/Button";
import { createDashboard } from "../components/common/Dashboard";
import { createIconButton } from "../components/common/IconButton";
import { createSegmentedControl } from "../components/common/SegmentedControl";
import { createGoalCarousel } from "../components/goals/GoalCarousel";
import { createGoalProcesses } from "../components/goals/GoalProcesses";
import { createPeriodView } from "../components/period/PeriodView";
import { createReportCard } from "../components/report/ReportCard";
import { createScopedUsageChart } from "../components/usage/ScopedUsageChart";
import { createUsageChart } from "../components/usage/UsageChart";
import { createUsageSummary } from "../components/usage/UsageSummary";
import { MOCK_PROGRESS, splitFor } from "./data";
import styles from "./Mockup.module.css";

export type Layout = "a" | "b" | "c";

const NOTES: Record<Layout, string> = {
  a: "A안 · 아래로 이어 붙이기: 현황(요약·차트·보고서) 아래에 연결과 알림 규칙 구역이 이어진다. 스크롤 하나로 다 보인다.",
  b: "B안 · 구역 탭: 목표 줄의 [현황 | 연결 | 알림]으로 아래 내용을 갈아 끼운다(캐러셀·구간은 그대로). 한 번에 한 가지만 보여 화면이 짧다.",
  c: "C안 · 오른쪽 칸: 현황 옆에 연결·알림 요약 칸을 둔다. 고치기는 칸의 단추로 그 자리에서 펼친다.",
};

function title(text: string): HTMLElement {
  const heading = document.createElement("h2");
  heading.className = styles.sectionTitle;
  heading.textContent = text;
  return heading;
}

function muted(text: string): HTMLElement {
  const paragraph = document.createElement("p");
  paragraph.className = styles.muted;
  paragraph.textContent = text;
  return paragraph;
}

/** 오른쪽 아래의 보고서: 일 구간이면 어제 것(이 PC 기준), 목표 전체면 목표마다. */
function reportSlot(goalId: number | null): HTMLElement {
  const slot = document.createElement("section");
  slot.className = styles.reportSlot;
  slot.setAttribute("aria-label", "보고서");
  slot.append(title("어제 보고서 (이 PC)"));
  if (goalId === null || goalId === REPORT_GOAL.goal_id) {
    slot.append(createReportCard({ goal: REPORT_GOAL, total: 110 }));
  } else {
    slot.append(muted("이 목표는 어제 적용 요일이 아니었어요."));
  }
  return slot;
}

/** 그 목표의 알림 규칙 목록(지금은 목표 설정 창 안에 있다). */
function rules(goalId: number): HTMLElement {
  const box = document.createElement("div");
  const mine = ALERTS.alerts.filter((alert) => alert.goal_id === goalId);
  for (const alert of mine) {
    const row = document.createElement("div");
    row.className = styles.ruleRow;
    const text = document.createElement("span");
    text.textContent = `${alert.deadline}까지 ${alert.target_process ?? "목표 전체"} ${alert.min_minutes}분`;
    row.append(
      text,
      createIconButton({
        icon: "pencil",
        label: `${text.textContent} 고치기`,
        onClick: noop,
      }),
    );
    box.append(row);
  }
  if (mine.length === 0) box.append(muted("알림 규칙이 없어요."));
  box.append(createButton({ label: "알림 추가", onClick: noop }));
  return box;
}

function connections(goalId: number): HTMLElement {
  const goal = GOALS.find((item) => item.id === goalId) ?? GOALS[0];
  return createGoalProcesses({
    goal,
    split: splitFor(goalId),
    busy: false,
    onMove: noop,
  });
}

function section(label: string, ...children: Node[]): HTMLElement {
  const box = document.createElement("section");
  box.setAttribute("aria-label", label);
  box.append(title(label), ...children);
  return box;
}

/**
 * 목표 화면 하나를 그린다. 캐러셀로 목표를 고르면 `rerender`로 다시 그린다(시안이라 상태는 여기만 있다).
 * 돌려준 `destroy`는 구간 보기(15초 갱신·키보드 리스너)를 멈춘다 — 다시 그리기 전에 부른다.
 */
export function goalScreen(
  layout: Layout,
  selectedId: number | null,
  rerender: (selectedId: number | null) => void,
): { nodes: Node[]; destroy: () => void } {
  const note = document.createElement("p");
  note.className = styles.note;
  note.textContent = NOTES[layout];

  const carousel = createGoalCarousel({ onSelect: (id) => rerender(id) });
  carousel.update({ goals: GOALS, selectedId });
  const head = document.createElement("div");
  head.className = styles.goalHead;
  head.append(carousel.element);
  if (selectedId === null) {
    head.append(
      createIconButton({ icon: "plus", label: "목표 만들기", onClick: noop }),
    );
  } else {
    head.append(
      createIconButton({ icon: "pencil", label: "목표 고치기", onClick: noop }),
      createIconButton({
        icon: "trash",
        label: "목표 지우기",
        onClick: noop,
        tone: "danger",
      }),
    );
  }

  const chart = (): HTMLElement =>
    selectedId === null
      ? createUsageChart(USAGE)
      : createScopedUsageChart({
          usage: USAGE,
          progress: MOCK_PROGRESS,
          selectedGoalId: selectedId,
          onAddProcesses: noop,
        });
  const overview = (): HTMLElement =>
    createDashboard(
      [
        createUsageSummary({
          usage: USAGE,
          progress: MOCK_PROGRESS,
          totals: { state: "local", goals: [] },
          selectedGoalId: selectedId,
          onManageGoals: noop,
        }),
      ],
      [chart(), reportSlot(selectedId)],
    );

  // B안: 구역 탭은 목표 줄에 붙고, 구간 아래 내용만 갈아 끼운다(캐러셀·구간 이동은 그대로 남는다).
  type Part = "overview" | "links" | "alerts";
  let part: Part = "overview";
  const content = (): HTMLElement => {
    if (selectedId === null || layout !== "b" || part === "overview") {
      return overview();
    }
    return part === "links" ? connections(selectedId) : rules(selectedId);
  };
  const view = createPeriodView({
    leading: head,
    loadContent: async () => content(),
  });
  if (layout === "b" && selectedId !== null) {
    const tabs = document.createElement("div");
    const drawTabs = (): void => {
      tabs.replaceChildren(
        createSegmentedControl<Part>({
          options: [
            { value: "overview", label: "현황" },
            { value: "links", label: "연결" },
            { value: "alerts", label: "알림" },
          ],
          selected: part,
          onChange: (next) => {
            part = next;
            drawTabs();
            view.refresh();
          },
          ariaLabel: "목표 구역",
        }),
      );
    };
    drawTabs();
    head.append(tabs);
  }
  if (selectedId === null) {
    return { nodes: [note, view.element], destroy: view.destroy };
  }

  if (layout === "a") {
    const stack = document.createElement("div");
    stack.className = styles.stack;
    stack.append(
      view.element,
      section("연결", connections(selectedId)),
      section("알림 규칙", rules(selectedId)),
    );
    return { nodes: [note, stack], destroy: view.destroy };
  }
  if (layout === "b") {
    return { nodes: [note, view.element], destroy: view.destroy };
  }
  const side = document.createElement("aside");
  side.className = styles.stack;
  const linked = document.createElement("div");
  linked.className = styles.card;
  linked.append(
    title("연결"),
    muted(
      splitFor(selectedId)
        .linked.concat(
          splitFor(selectedId).linkedSites.map((site) => site.domain),
        )
        .join(" · "),
    ),
    createButton({ label: "연결 바꾸기", variant: "link", onClick: noop }),
  );
  const alerts = document.createElement("div");
  alerts.className = styles.card;
  alerts.append(title("알림 규칙"), rules(selectedId));
  side.append(linked, alerts);
  const columns = document.createElement("div");
  columns.className = styles.columns3;
  columns.append(view.element, side);
  return { nodes: [note, columns], destroy: view.destroy };
}
