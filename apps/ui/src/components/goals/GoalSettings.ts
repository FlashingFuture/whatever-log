import {
  ApiError,
  createAlert,
  deleteAlert,
  fetchAlerts,
  type Goal,
  type GoalAlert,
  updateAlert,
} from "../../api";
import { hubErrorText } from "../../lib/errorText";
import { describeAlert } from "../../lib/goalSettings";
import type { GoalsStore } from "../../state/goalsStore";
import { createButton } from "../common/Button";
import { createConfirmScene } from "../common/ConfirmScene";
import { createIconButton } from "../common/IconButton";
import { createModal } from "../common/Modal";
import { createStatusView } from "../common/StatusView";
import { createParagraph } from "../common/Text";
import { createAlertForm } from "./AlertForm";
import styles from "./GoalSettings.module.css";

/** 알림 구역이 hub에 묻고 저장하는 함수들. 모음 화면·시험은 가짜를 넣는다(기본값은 api). */
export interface GoalSettingsApi {
  fetchAlerts: typeof fetchAlerts;
  createAlert: typeof createAlert;
  updateAlert: typeof updateAlert;
  deleteAlert: typeof deleteAlert;
}

const DEFAULT_API: GoalSettingsApi = {
  fetchAlerts,
  createAlert,
  updateAlert,
  deleteAlert,
};

export interface GoalSettings {
  element: HTMLElement;
  /** 서버에서 다시 불러와 다시 그린다(연결 프로세스가 바뀐 뒤 등). */
  reload: () => void;
  destroy: () => void;
}

interface Loaded {
  goal: Goal;
  alerts: GoalAlert[];
}

/**
 * 목표의 알림 규칙을 보고 고치는 구역(목표 화면의 "알림" 구역). 15초마다 다시 그려지는 차트 바깥에 두어, 열려 있는 폼이 갱신에 지워지지 않는다.
 * 규칙의 원본은 packages/goals이고 여기서는 보여 주고 입력만 받는다(docs/goals.md). 알림은 이 PC의 알림 에이전트가 띄운다.
 * 보고서 메일은 사용자당 하나라 목표마다 두지 않고 보고서 설정 화면(`ReportMailSettings`)에 있다.
 */
export function createGoalSettings(props: {
  goalId: number;
  /** 목표 목록(알림 대상으로 고를 연결한 프로세스를 여기서 읽는다). */
  goals: GoalsStore;
  api?: GoalSettingsApi;
}): GoalSettings {
  const { goalId } = props;
  const api = props.api ?? DEFAULT_API;
  const element = document.createElement("div");
  element.className = styles.settings;
  let destroyed = false;
  // 불러오기를 연달아 시작했을 때 먼저 시작한 것의 늦은 응답이 나중 것을 덮지 않게 하는 순번.
  let load = 0;

  // 모달에 지금 보이는 장면의 번호. 장면을 열거나 닫을 때마다 올린다 — 저장·삭제 요청이 끝났을 때 **그 요청을 시작한 장면이 아직 그대로일 때만** 모달을 닫는다
  // (요청이 도는 동안 취소하고 다른 폼을 열었다면, 늦게 끝난 요청이 새 폼을 닫아 입력을 지우면 안 된다).
  let scene = 0;
  const modal = createModal({
    label: "알림 설정",
    onClose: () => {
      scene++;
    },
  });

  function openScene(view: Parameters<typeof modal.show>[0]): void {
    scene++;
    modal.show(view);
    modal.open();
  }

  async function fetchAll(): Promise<Loaded | null> {
    const results = await Promise.all([
      props.goals.load(),
      api.fetchAlerts(goalId),
    ]).catch((error: unknown) => {
      // 목표가 없으면 hub는 규칙 조회에 404로 답한다 — 지워진 목표와 같이 다룬다.
      if (error instanceof ApiError && error.status === 404) {
        return null;
      }
      throw error;
    });
    if (results === null) {
      return null;
    }
    const [goals, alerts] = results;
    const goal = goals.find((candidate) => candidate.id === goalId);
    return goal === undefined ? null : { goal, alerts };
  }

  async function reload(): Promise<void> {
    const id = ++load;
    let loaded: Loaded | null;
    try {
      loaded = await fetchAll();
    } catch (error) {
      if (id === load && !destroyed) {
        element.replaceChildren(
          createStatusView({
            state: "error",
            message: hubErrorText(error),
            onRetry: () => void reload(),
          }),
        );
      }
      return;
    }
    if (id !== load || destroyed) {
      return;
    }
    // 목표가 지워졌다면(다른 곳에서) 이 구역은 비운다 — 화면 위쪽이 "목표를 찾을 수 없어요"를 보여 준다.
    element.replaceChildren(
      ...(loaded === null ? [] : [alertsSection(loaded)]),
    );
  }

  /** 저장·삭제가 끝났다 — 요청을 시작한 장면(startedScene)이 아직 그대로면 모달을 닫고, 어느 쪽이든 목록은 다시 불러온다. */
  async function done(startedScene: number): Promise<void> {
    if (scene === startedScene) {
      modal.close();
    }
    await reload();
  }

  function section(title: string, ...children: HTMLElement[]): HTMLElement {
    const root = document.createElement("section");
    root.className = styles.section;
    const heading = document.createElement("h2");
    heading.className = styles.title;
    heading.textContent = title;
    root.append(heading, ...children);
    return root;
  }

  function row(
    text: string,
    muted: boolean,
    ...actions: HTMLElement[]
  ): HTMLElement {
    const item = document.createElement("li");
    item.className = styles.row;
    const label = document.createElement("span");
    label.className = muted ? `${styles.label} ${styles.off}` : styles.label;
    label.textContent = text; // 프로세스 이름 같은 값이 들어 있어 textContent로만 넣는다
    const buttons = document.createElement("span");
    buttons.className = styles.actions;
    buttons.append(...actions);
    item.append(label, buttons);
    return item;
  }

  // --- 알림 ---

  function alertsSection({ goal, alerts }: Loaded): HTMLElement {
    const list = document.createElement("ul");
    list.className = styles.list;
    for (const alert of alerts) {
      const text = `${describeAlert(alert)}${alert.enabled ? "" : " · 꺼짐"}`;
      list.append(
        row(
          text,
          !alert.enabled,
          createIconButton({
            icon: "pencil",
            label: `알림 수정: ${describeAlert(alert)}`,
            onClick: () => showAlertForm(goal, alert),
          }),
          createIconButton({
            icon: "trash",
            label: `알림 삭제: ${describeAlert(alert)}`,
            tone: "danger",
            onClick: () => showDeleteAlert(alert),
          }),
        ),
      );
    }
    const add = createButton({
      label: "알림 추가",
      onClick: () => showAlertForm(goal, null),
    });
    add.dataset.addAlert = "";
    return section(
      "알림",
      createParagraph(
        "정해 둔 시각까지 목표나 프로세스를 하지 않았으면 이 PC에서 알려 줘요. 알림 에이전트가 떠 있어야 해요.",
        styles.hint,
      ),
      alerts.length === 0
        ? createParagraph("아직 알림이 없어요.", styles.empty)
        : list,
      add,
    );
  }

  function showAlertForm(goal: Goal, alert: GoalAlert | null): void {
    openScene({
      title: alert ? "알림 수정" : "알림 추가",
      content: createAlertForm({
        alert,
        processes: goal.processes,
        onCancel: () => modal.close(),
        onSubmit: async (input) => {
          const startedScene = scene;
          try {
            await (alert
              ? api.updateAlert(goalId, alert.id, input, alert.revision)
              : api.createAlert(goalId, input));
          } catch (error) {
            // 다른 창이 먼저 고쳤다(409) — 폼은 그대로 두고 문장을 보이되, 목록을 새로 받아 둔다. 그래야 다시 열면 최신 값과 판으로 연다.
            if (error instanceof ApiError && error.code === "conflict") {
              void reload();
            }
            throw error;
          }
          await done(startedScene);
        },
      }),
    });
  }

  function showDeleteAlert(alert: GoalAlert): void {
    showConfirm({
      title: "알림 삭제",
      question: "이 알림을 삭제할까요?",
      detail: describeAlert(alert),
      onConfirm: () => api.deleteAlert(goalId, alert.id),
    });
  }

  function showConfirm(options: {
    title: string;
    question: string;
    detail: string;
    onConfirm: () => Promise<void>;
    /** 확인 버튼의 글자(기본 "삭제")와, 되돌리기 어려운 동작으로 칠할지(기본 true). */
    confirmLabel?: string;
    danger?: boolean;
  }): void {
    const startedScene = scene + 1; // 아래 openScene이 이 장면의 번호를 이 값으로 올린다
    const content = createConfirmScene({
      ...options,
      onDone: () => done(startedScene),
      onCancel: () => modal.close(),
    });
    openScene({ title: options.title, content });
  }

  void reload();
  return {
    element,
    reload: () => void reload(),
    destroy() {
      destroyed = true;
      load++;
      modal.destroy();
    },
  };
}
