// 목표 화면의 위쪽: 목표 줄(캐러셀·목표 도구·구역 탭 — 구간 이동과 한 줄에 놓인다)과 그 위의 제목(목표 이름과 설명).
// 15초마다 다시 그려지는 현황 밖에 있어, 같은 내용이면 단추를 다시 만들지 않는다(포커스·툴팁이 갱신에 지워지지 않게).

import type { Goal } from "../../api";
import { ALL_GOALS_LABEL } from "../../lib/goalCarousel";
import { carouselGoals, todayText } from "../../lib/goalPeriod";
import { describeGoal } from "../../lib/goalText";
import { createIconButton } from "../common/IconButton";
import { createSegmentedControl } from "../common/SegmentedControl";
import { createGoalCarousel } from "./GoalCarousel";
import styles from "./GoalHead.module.css";

/** 목표 하나를 고른 동안의 구역(목표 줄의 탭). 현황만 구간을 따르고 15초마다 다시 그려진다. */
export type GoalPagePart = "overview" | "links" | "alerts";

const PARTS: { value: GoalPagePart; label: string }[] = [
  { value: "overview", label: "현황" },
  { value: "links", label: "연결" },
  { value: "alerts", label: "알림" },
];

/** 목표 줄에서 누른 것. focusKey는 누른 단추 — 연 창을 닫으면 그리로 포커스를 돌려준다. */
export interface GoalHeadActions {
  /** 캐러셀로 목표를 넘겼다(null = 목표 전체). */
  onSelect: (goalId: number | null) => void;
  onCreate: (focusKey: string) => void;
  /** 고치기·지우기는 누른 때의 최신 목표(목표량·요일까지)를 넘긴다. */
  onEdit: (goal: Goal, focusKey: string) => void;
  onDelete: (goal: Goal, focusKey: string) => void;
  onPart: (part: GoalPagePart) => void;
}

/** 목표 줄이 그리는 상태. */
export interface GoalHeadState {
  /** 가장 최근 목표 목록(종료된 목표 포함). */
  goals: readonly Goal[];
  /** 고른 목표(null = 목표 전체). */
  selectedId: number | null;
  /** 고른 목표가 목록에 없다 — 도구·탭·제목을 감춘다. */
  missing: boolean;
  part: GoalPagePart;
}

export interface GoalHead {
  /** 구간 이동 줄의 왼쪽에 놓는 목표 줄(캐러셀·도구·탭). */
  row: HTMLElement;
  /** 맨 위의 제목: 목표 하나면 그 목표의 이름(전체 — 캐러셀은 줄여 보인다)과 설명, 목표 전체면 "목표 전체". */
  header: HTMLElement;
  update(state: GoalHeadState): void;
  /** 목표 도구의 첫 단추에 포커스(창을 닫았는데 돌아갈 단추가 사라졌을 때). */
  focusFirstTool(): void;
  destroy(): void;
}

/** 목표 화면의 목표 줄과 제목을 만든다. 상태는 화면이 `update`로 넘기고, 누른 것은 actions로 알린다. */
export function createGoalHead(actions: GoalHeadActions): GoalHead {
  let state: GoalHeadState = {
    goals: [],
    selectedId: null,
    missing: false,
    part: "overview",
  };

  const carousel = createGoalCarousel({ onSelect: actions.onSelect });
  const tools = document.createElement("div");
  tools.className = styles.tools;
  const tabs = document.createElement("div");
  const row = document.createElement("div");
  row.className = styles.head;
  row.append(carousel.element, tools, tabs);

  const header = document.createElement("div");
  const title = document.createElement("h1");
  title.className = styles.title;
  const meta = document.createElement("p");
  meta.className = styles.meta;
  header.hidden = true;
  header.append(title, meta);

  // 지금 그려 둔 도구·탭의 내용 키. 같으면 단추를 다시 만들지 않는다.
  let toolsKey: string | null = null;
  let tabsKey: string | null = null;

  function selectedGoal(): Goal | undefined {
    return state.goals.find((goal) => goal.id === state.selectedId);
  }

  /** 목표 줄의 도구: 목표 전체면 만들기, 목표 하나면 고치기·지우기. 목록을 받기 전이거나 목표를 못 찾았으면 비운다. */
  function renderTools(): void {
    const goal = selectedGoal();
    const key =
      state.selectedId === null
        ? "all"
        : goal === undefined
          ? "none"
          : goal.name;
    if (key === toolsKey) {
      return;
    }
    toolsKey = key;
    // 목표 이름이 바뀌어 단추를 새로 만들어도 포커스는 같은 단추(키)에 남긴다.
    const focusedKey =
      document.activeElement instanceof HTMLElement &&
      tools.contains(document.activeElement)
        ? document.activeElement.dataset.focusKey
        : undefined;
    if (state.selectedId === null) {
      tools.replaceChildren(
        toolButton("goal-create", {
          icon: "plus",
          label: "목표 만들기",
          onClick: () => actions.onCreate("goal-create"),
        }),
      );
    } else if (goal === undefined) {
      tools.replaceChildren();
    } else {
      // 단추는 이름이 바뀔 때만 다시 만든다 — 누를 때의 최신 목표를 넘긴다.
      const latest = (): Goal => selectedGoal() ?? goal;
      tools.replaceChildren(
        toolButton("goal-edit", {
          icon: "pencil",
          label: `${goal.name} 고치기`,
          onClick: () => actions.onEdit(latest(), "goal-edit"),
        }),
        toolButton("goal-delete", {
          icon: "trash",
          label: `${goal.name} 지우기`,
          tone: "danger",
          onClick: () => actions.onDelete(latest(), "goal-delete"),
        }),
      );
    }
    if (focusedKey !== undefined) {
      (
        tools.querySelector<HTMLElement>(`[data-focus-key="${focusedKey}"]`) ??
        tools.querySelector<HTMLElement>("button")
      )?.focus();
    }
  }

  /** 구역 탭: 목표 하나를 고른 동안만. 누르면 다시 그리고, 포커스는 새로 눌린 탭에 둔다. */
  function renderTabs(): void {
    const key =
      state.selectedId === null || state.missing ? "none" : state.part;
    if (key === tabsKey) {
      return;
    }
    tabsKey = key;
    if (key === "none") {
      tabs.replaceChildren();
      return;
    }
    const hadFocus = tabs.contains(document.activeElement);
    tabs.replaceChildren(
      createSegmentedControl<GoalPagePart>({
        options: PARTS,
        selected: state.part,
        onChange: actions.onPart,
        ariaLabel: "목표 구역",
      }),
    );
    if (hadFocus) {
      tabs.querySelector<HTMLElement>('[aria-pressed="true"]')?.focus();
    }
  }

  function renderHeader(): void {
    const goal = selectedGoal();
    header.hidden = state.selectedId !== null && goal === undefined;
    title.textContent = goal?.name ?? ALL_GOALS_LABEL; // 목표 이름은 사용자가 쓴 글이라 textContent로만 넣는다
    meta.textContent =
      goal === undefined ? "" : describeGoal(goal, todayText());
    meta.hidden = goal === undefined;
  }

  return {
    row,
    header,
    update(next) {
      state = next;
      carousel.update({
        goals: carouselGoals(state.goals, state.selectedId, todayText()),
        selectedId: state.missing ? null : state.selectedId,
      });
      renderTools();
      renderTabs();
      renderHeader();
    },
    focusFirstTool() {
      tools.querySelector<HTMLElement>("button")?.focus();
    },
    destroy() {
      carousel.destroy();
    },
  };
}

function toolButton(
  focusKey: string,
  props: Parameters<typeof createIconButton>[0],
): HTMLButtonElement {
  const button = createIconButton(props);
  button.dataset.focusKey = focusKey;
  return button;
}
