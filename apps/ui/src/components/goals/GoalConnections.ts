import {
  fetchGoals,
  fetchTrackedProcesses,
  fetchTrackedSites,
  type Goal,
  type SiteLink,
  updateGoal,
} from "../../api";
import { errorText, HUB_UNREACHABLE_TEXT } from "../../lib/errorText";
import {
  addProcess,
  addSite,
  type LinkTarget,
  removeProcess,
  removeSite,
  splitProcesses,
} from "../../lib/processPick";
import type { SerialQueue } from "../../lib/serialQueue";
import { createStatusView } from "../common/StatusView";
import styles from "./GoalConnections.module.css";
import {
  createGoalProcesses,
  readScroll,
  restoreScroll,
  type ScrollState,
} from "./GoalProcesses";

export interface GoalConnectionsProps {
  goalId: number;
  /** 연결을 저장했다 — 화면의 시간과 알림 대상 목록을 다시 불러오게 한다. */
  onChange: () => void;
  /** 이 목표를 고치는 저장들의 줄(목표 수정 폼과 같이 쓴다 — 겹쳐 보내 서로의 값을 되돌리지 않게). */
  saves: SerialQueue;
}

export interface GoalConnections {
  element: HTMLElement;
  destroy: () => void;
}

function message(error: unknown): string {
  return errorText(error, HUB_UNREACHABLE_TEXT);
}

function paragraph(text: string, className: string): HTMLParagraphElement {
  const element = document.createElement("p");
  element.className = className;
  element.textContent = text;
  return element;
}

/**
 * 목표 화면의 "연결" 구역: 한 목표에 프로세스·사이트를 잇고 푼다(연결 옮기기 `GoalProcesses`). 누를 때마다 바로 저장하고, 서버의 최신
 * 목록으로 다시 그린다. 15초마다 다시 그려지는 내용 밖에 두는 구역이라(옮기는 중의 포커스·펼친 목록이 갱신에 지워지지 않게) 스스로 불러온다.
 */
export function createGoalConnections(
  props: GoalConnectionsProps,
): GoalConnections {
  const element = document.createElement("div");
  element.className = styles.root;
  // 늦게 온 응답이 나중 화면을 덮지 않게 하는 순번. 해제하면 올려서 끝난 요청이 아무것도 그리지 않게 한다.
  let load = 0;
  // 연결을 저장하는 중인지. 저장이 끝나고 새 목록이 그려질 때까지 켜 둬서, 낡은 목록에서 연달아 누른 변경이 서버의 최신 상태를 덮어쓰지 못하게 한다.
  let busy = false;
  let destroyed = false;

  async function render(
    options: {
      focusTarget?: LinkTarget;
      error?: string;
      /** 다시 그리기 전의 칸별 스크롤 위치 — 하나를 옮길 때마다 목록이 맨 위로 되돌아가지 않게 한다. */
      scroll?: ScrollState;
    } = {},
  ): Promise<void> {
    const id = ++load;
    let goals: Goal[];
    let tracked: string[];
    let trackedSites: SiteLink[];
    try {
      [goals, tracked, trackedSites] = await Promise.all([
        fetchGoals(),
        fetchTrackedProcesses(),
        // 사이트 목록을 못 불러와도(옛 hub 등) 프로세스 연결은 할 수 있게 한다.
        fetchTrackedSites().catch(() => []),
      ]);
    } catch (error) {
      if (id === load) {
        element.replaceChildren(
          createStatusView({
            state: "error",
            message: message(error),
            onRetry: () => void render(),
          }),
        );
      }
      return;
    }
    if (id !== load) {
      return;
    }
    const goal = goals.find((candidate) => candidate.id === props.goalId);
    if (!goal) {
      // 그새 지워졌다 — 화면이 목표 전체로 돌아간다(목표 화면의 갱신). 이 구역은 비운다.
      element.replaceChildren();
      return;
    }
    const children: HTMLElement[] = [
      paragraph(
        "항목을 누르거나 반대쪽 칸으로 끌어다 놓으면 바로 저장됩니다.",
        styles.muted,
      ),
    ];
    if (options.error) {
      const banner = paragraph(options.error, styles.error);
      banner.setAttribute("role", "alert");
      children.push(banner);
    }
    children.push(
      createGoalProcesses({
        goal,
        split: splitProcesses(tracked, goals, goal.id, trackedSites),
        focusTarget: options.focusTarget,
        busy: false, // 방금 서버에서 받은 최신 상태라 다시 누를 수 있다
        onMove: (target, link) => void move(target, link),
      }),
    );
    element.replaceChildren(...children);
    if (options.scroll) {
      restoreScroll(element, options.scroll);
    }
  }

  /** 저장하는 동안 지금 보이는 목록을 눌러도 아무 일도 없게 잠근다(새 목록이 그려지면 풀린 채로 나온다). */
  function lockPicker(): void {
    for (const button of element.querySelectorAll("button")) {
      button.disabled = true;
    }
    for (const item of element.querySelectorAll<HTMLElement>(
      '[draggable="true"]',
    )) {
      item.draggable = false;
    }
  }

  async function move(target: LinkTarget, link: boolean): Promise<void> {
    if (busy) {
      return;
    }
    busy = true;
    lockPicker();
    try {
      await saveLinks(target, link);
    } finally {
      busy = false;
    }
  }

  /**
   * 연결 하나를 더하거나 뺀다. 그린 뒤에 목표가 바뀌었을 수 있어(목표 줄의 고치기로 이름·목표량을 바꿨다) 화면이 들고 있는 값이 아니라
   * 저장 직전에 받은 최신 목표를 고쳐 보낸다 — 줄(`saves`) 안에서 읽고 쓰므로 수정 폼의 저장과 겹치지 않는다.
   */
  async function saveLinks(target: LinkTarget, link: boolean): Promise<void> {
    const scroll = readScroll(element);
    try {
      await props.saves(async () => {
        const goal = (await fetchGoals()).find(
          (candidate) => candidate.id === props.goalId,
        );
        if (!goal) {
          return; // 그새 지워졌다 — 다시 그리면 구역이 빈다
        }
        let processes = goal.processes;
        let sites = goal.sites;
        if (target.kind === "process") {
          processes = link
            ? addProcess(processes, target.process)
            : removeProcess(processes, target.process);
        } else {
          sites = link
            ? addSite(sites, target.site)
            : removeSite(sites, target.site);
        }
        await updateGoal(goal.id, {
          name: goal.name,
          daily_target_minutes: goal.daily_target_minutes,
          weekdays: goal.weekdays,
          processes,
          sites,
          // 연결만 바꾸는 수정이라 기간은 지금 값을 그대로 보낸다(서버는 같은 값을 과거여도 받는다).
          start_date: goal.start_date,
          end_date: goal.end_date,
        });
      });
    } catch (error) {
      if (!destroyed) {
        await render({
          focusTarget: target,
          scroll,
          error: `저장하지 못했습니다: ${message(error)}`,
        });
      }
      return;
    }
    if (destroyed) {
      return;
    }
    props.onChange();
    await render({ focusTarget: target, scroll });
  }

  element.replaceChildren(createStatusView({ state: "loading" }));
  void render();

  return {
    element,
    destroy() {
      destroyed = true;
      load++;
      element.remove();
    },
  };
}
