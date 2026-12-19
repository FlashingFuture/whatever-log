import {
  createGoal,
  deleteGoal,
  fetchGoals,
  type Goal,
  type GoalInput,
  updateGoal,
} from "../../api";
import { errorText, HUB_UNREACHABLE_TEXT } from "../../lib/errorText";
import type { SerialQueue } from "../../lib/serialQueue";
import { createButton } from "../common/Button";
import { createIconButton } from "../common/IconButton";
import { createModal } from "../common/Modal";
import { createStatusView } from "../common/StatusView";
import { createGoalForm } from "./GoalForm";
import { createGoalList } from "./GoalList";
import styles from "./GoalManager.module.css";

export interface GoalManager {
  /** "목표 프로세스 관리" 모달을 목록 화면으로 연다(종료된 목표까지 모두 보인다). */
  open: () => void;
  /** 모달을 열어 목표 만들기 폼으로 바로 간다(목표 화면의 + 단추, 목표가 없을 때의 "목표 만들기"). 취소하면 닫힌다. */
  openCreate: () => void;
  /** 모달을 열어 이 목표의 수정 폼으로 바로 간다(목표 화면의 고치기). 저장하거나 취소하면 닫힌다. */
  openEdit: (goal: Goal) => void;
  /** 모달을 열어 이 목표의 삭제 확인으로 바로 간다(목표 화면의 지우기). 지우거나 취소하면 닫힌다. */
  openDelete: (goal: Goal) => void;
  destroy: () => void;
}

export interface GoalManagerProps {
  /** 목표를 만들고 고치는 화면에 보여 줄 안내(없으면 null). 로그인한 사용자에게 서버에 저장되는 값을 알린다. */
  notice?: () => string | null;
  /** 목표가 바뀌었다(만들기·수정·삭제) — 화면의 수행 시간을 다시 불러오게 한다. */
  onChange: () => void;
  /** 목록에서 목표를 눌렀다. 모달을 닫고 이 함수에 맡긴다(목표 화면이 그 목표를 고른다). */
  onOpenGoal: (goal: Goal) => void;
  /** 목표를 만들었다. 모달을 닫고 이 함수에 맡긴다(목표 화면이 새 목표를 고르고 연결 구역을 연다 — 만든 다음 할 일은 연결이다). */
  onCreated: (goal: Goal) => void;
  /** 목표를 지웠다(고른 목표였다면 목표 화면이 목표 전체로 돌아간다). 화면을 떠난 뒤(해제)에 끝난 삭제는 알리지 않는다. */
  onDeleted?: (goal: Goal) => void;
  /** 목표를 고치는 저장들의 줄(목표 화면의 연결 구역과 같이 쓴다 — 겹쳐 보내 서로의 값을 되돌리지 않게). */
  saves: SerialQueue;
  /** 모달이 닫혔다(어떤 방식으로든). 열었던 버튼으로 포커스를 돌려주는 데 쓴다. */
  onClose?: () => void;
}

function message(error: unknown): string {
  return errorText(error, HUB_UNREACHABLE_TEXT);
}

function paragraph(text: string, className?: string): HTMLParagraphElement {
  const element = document.createElement("p");
  element.textContent = text;
  if (className) {
    element.className = className;
  }
  return element;
}

/**
 * 목표 관리 모달: 목록(+ 만들기, 목표를 누르면 목표 화면에서 그 목표를 고른다), 수정 폼, 삭제 확인. 목표 화면은 고치기·지우기·만들기 단추로
 * 폼과 확인을 바로 연다(그때는 끝나면 목록이 아니라 닫힌다). 연결은 목표 화면의 연결 구역(`GoalConnections`)이 한다.
 * 목표 데이터의 원본은 서버(hub의 goals.db)이고, 여기서는 화면에 필요한 만큼만 들고 있다가 바뀔 때마다 서버 응답으로 갈아 끼운다.
 */
export function createGoalManager(props: GoalManagerProps): GoalManager {
  let goals: Goal[] = [];
  // 화면을 연달아 바꿀 때 먼저 보낸 요청의 늦은 응답이 나중 화면을 덮지 않게 하는 순번.
  let sceneId = 0;
  let destroyed = false;

  const modal = createModal({
    label: "목표 프로세스 관리",
    onClose: () => {
      // 닫힌 뒤에 끝난 저장·불러오기가 닫힌 모달을 다시 그리지 않게 장면을 넘긴다.
      sceneId++;
      props.onClose?.();
    },
  });

  /** 화면을 다시 불러오게 한다. 화면을 떠난 뒤(해제)에는 요청을 보내지 않는다. */
  function notifyChange(): void {
    if (!destroyed) {
      props.onChange();
    }
  }

  function addButton(): HTMLButtonElement {
    return createIconButton({
      icon: "plus",
      label: "목표 만들기",
      onClick: () => showForm(null, () => void showList()),
    });
  }

  function showLoading(title: string): number {
    const id = ++sceneId;
    modal.show({
      title,
      content: createStatusView({ state: "loading" }),
    });
    return id;
  }

  async function showList(): Promise<void> {
    const id = showLoading("목표 프로세스 관리");
    try {
      goals = await fetchGoals();
    } catch (error) {
      if (id === sceneId) {
        modal.show({
          title: "목표 프로세스 관리",
          content: createStatusView({
            state: "error",
            message: message(error),
            onRetry: () => void showList(),
          }),
        });
      }
      return;
    }
    if (id !== sceneId) {
      return;
    }
    modal.show({
      title: "목표 프로세스 관리",
      actions: [addButton()],
      content: createGoalList({
        goals,
        onOpen: (goal) => {
          modal.close();
          props.onOpenGoal(goal);
        },
        onEdit: (goal) => showForm(goal, () => void showList()),
        onDelete: (goal) => showDelete(goal, () => void showList()),
      }),
    });
  }

  /** 목록에서 연 폼·확인이면 목록으로, 목표 화면에서 바로 열었으면 닫는다. */
  type Back = () => void;
  const close: Back = () => modal.close();

  function showForm(goal: Goal | null, back: Back): void {
    const id = ++sceneId;
    modal.show({
      title: goal ? "목표 수정" : "목표 만들기",
      // 바로 연 것(닫으면 끝)에는 돌아갈 목록이 없어 뒤로 단추를 두지 않는다.
      onBack: back === close ? undefined : back,
      content: createGoalForm({
        goal,
        notice: props.notice?.() ?? null,
        onCancel: back,
        onSubmit: async (input: GoalInput) => {
          // 저장 중에 다른 화면으로 옮겼다면(뒤로 가기, 닫기) 저장은 그대로 반영하되 화면은 바꾸지 않는다.
          if (goal) {
            // 폼은 연결(프로세스·사이트)을 고치지 않는다. 폼을 연 뒤 연결 구역에서 바꾼 연결을 되돌리지 않게, 연결은 저장 직전의 최신 값을 쓴다
            // — 연결 구역의 저장과 같은 줄에서 읽고 써서, 진행 중인 연결 저장이 끝난 뒤의 값을 읽는다.
            await props.saves(async () => {
              const latest = (await fetchGoals()).find(
                (candidate) => candidate.id === goal.id,
              );
              await updateGoal(
                goal.id,
                latest
                  ? {
                      ...input,
                      processes: latest.processes,
                      sites: latest.sites,
                    }
                  : input,
              );
            });
            notifyChange();
            if (id === sceneId) {
              back();
            }
          } else {
            const created = await createGoal(input);
            notifyChange();
            if (id === sceneId) {
              modal.close();
              props.onCreated(created);
            }
          }
        },
      }),
    });
  }

  function showDelete(goal: Goal, back: Back): void {
    const id = ++sceneId;
    const content = document.createElement("div");
    content.className = styles.confirm;
    const question = paragraph("정말 삭제하시겠습니까?");
    const detail = paragraph(
      `"${goal.name}" 목표와 프로세스 연결이 사라집니다. 기록된 사용 시간은 지워지지 않습니다.`,
      styles.muted,
    );
    const error = paragraph("", styles.error);
    error.hidden = true;
    error.setAttribute("role", "alert");

    const remove = createButton({
      variant: "danger",
      label: "삭제",
      onClick: (button) => {
        button.disabled = true;
        deleteGoal(goal.id)
          .then(() => {
            notifyChange();
            if (!destroyed) {
              props.onDeleted?.(goal);
            }
            if (id === sceneId) {
              back();
            }
          })
          .catch((failure: unknown) => {
            error.hidden = false;
            error.textContent = message(failure);
            button.disabled = false;
          });
      },
    });
    const actions = document.createElement("div");
    actions.className = styles.actions;
    actions.append(createButton({ label: "취소", onClick: back }), remove);
    content.append(question, detail, error, actions);
    modal.show({
      title: "목표 삭제",
      // 바로 연 것(닫으면 끝)에는 돌아갈 목록이 없어 뒤로 단추를 두지 않는다.
      onBack: back === close ? undefined : back,
      content,
    });
  }

  return {
    open() {
      modal.open();
      void showList();
    },
    openCreate() {
      modal.open();
      showForm(null, close);
    },
    openEdit(goal) {
      modal.open();
      showForm(goal, close);
    },
    openDelete(goal) {
      modal.open();
      showDelete(goal, close);
    },
    destroy() {
      destroyed = true;
      sceneId++;
      modal.destroy();
    },
  };
}
