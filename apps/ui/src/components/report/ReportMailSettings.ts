import {
  ApiError,
  deleteMailSubscription,
  fetchReportSchedule,
  type MailScheduleFields,
  type MailSubscriptionState,
  saveMailSubscription,
  sendTestMail,
  setMailSubscriptionStatus,
} from "../../api";
import { hubErrorText } from "../../lib/errorText";
import {
  canChooseDaily,
  initialFields,
  initialGoalId,
  liveSubscription,
  movesSubscription,
  savedText,
} from "../../lib/mailSubscription";
import type { GoalsStore } from "../../state/goalsStore";
import { createConfirmScene } from "../common/ConfirmScene";
import { createModal } from "../common/Modal";
import { createStatusView } from "../common/StatusView";
import { createScheduleForm } from "../goals/ScheduleForm";
import { createReportMailBody, createReportMailFrame } from "./ReportMailBody";
import {
  loadReportMail,
  localZone,
  type ReportMailData,
} from "./reportMailData";

export interface ReportMailSettings {
  element: HTMLElement;
  /** 다시 불러온다(화면이 로그인·로그아웃을 알았을 때 — 구독은 로그인한 계정의 것이다). */
  reload: () => void;
  destroy: () => void;
}

/**
 * 보고서 설정 화면의 "보고서 메일": **서버의 구독**(사용자당 하나 — 서버가 정한 일정에 한 목표의 달성도를 보낸다, docs/server.md)을 보고 바꾼다.
 * 구독 한 줄(목표·일정·상태)과 수정·켜고 끄기·그만 받기·시험 메일, 구독이 없으면 "보고서 받기". 신청·수정 폼에서 받을 목표를 고르고, 다른 목표를
 * 받고 있었으면 그 목표로 옮긴다. 폼과 확인은 모달이다. hub에 닿지 못하거나 로그인하지 않았으면 그 까닭만 보인다.
 */
export function createReportMailSettings(props: {
  /** 목표 목록(메일로 받을 목표를 여기서 고른다). */
  goals: GoalsStore;
}): ReportMailSettings {
  const element = createReportMailFrame();
  let destroyed = false;
  // 불러오기를 연달아 시작했을 때 먼저 시작한 것의 늦은 응답이 나중 것을 덮지 않게 하는 순번.
  let load = 0;
  // 구역 아래에 잠깐 보일 결과 문장(신청·시험 메일·실패). 다시 그려도 남고, 다른 동작을 하면 바뀐다.
  let notice = "";

  // 모달에 지금 보이는 장면의 번호. 저장·삭제 요청이 끝났을 때 **그 요청을 시작한 장면이 아직 그대로일 때만** 모달을 닫는다
  // (요청이 도는 동안 취소하고 다른 폼을 열었다면, 늦게 끝난 요청이 새 폼을 닫아 입력을 지우면 안 된다).
  let scene = 0;
  const modal = createModal({
    label: "보고서 메일",
    onClose: () => {
      scene++;
    },
  });

  function openScene(view: Parameters<typeof modal.show>[0]): void {
    scene++;
    modal.show(view);
    modal.open();
  }

  /** 다시 시도: 누르면 바로 "불러오는 중"으로 바꾼다 — 응답이 올 때까지 실패 화면과 단추가 그대로면 눌렸는지 모른다. */
  function retry(): void {
    element.replaceChildren(createStatusView({ state: "loading" }));
    void reload();
  }

  async function reload(): Promise<void> {
    const id = ++load;
    let data: ReportMailData;
    try {
      data = await loadReportMail(props.goals);
    } catch (error) {
      if (id === load && !destroyed) {
        element.replaceChildren(
          createStatusView({
            state: "error",
            message: hubErrorText(error),
            onRetry: retry,
          }),
        );
      }
      return;
    }
    if (id !== load || destroyed) {
      return;
    }
    element.replaceChildren(...render(data));
  }

  /** 저장·삭제가 끝났다 — 요청을 시작한 장면(startedScene)이 아직 그대로면 모달을 닫고, 어느 쪽이든 다시 불러온다. */
  async function done(startedScene: number): Promise<void> {
    if (scene === startedScene) {
      modal.close();
    }
    await reload();
  }

  /** 내용을 그린다(그리기는 ReportMailBody) — 단추마다 여기의 동작을 잇는다. */
  function render(data: ReportMailData): HTMLElement[] {
    // 구독을 받지 못했으면 몸통은 다시 시도만 그린다 — 나머지 단추는 구독 상태(state)가 있을 때만 있다.
    const state = data.mail.ok ? data.mail.state : null;
    return createReportMailBody(data, notice, {
      onRetry: retry,
      onOpenForm: () => state && showForm(data, state),
      onToggle: (button) => state && toggle(button, state),
      onStop: () => state && showStop(state),
      onTest: (button) =>
        void runAction(button, async () => {
          const sent = await sendTestMail();
          notice = `${sent.to}로 시험 메일을 보냈어요.`;
        }),
    });
  }

  /** 켜고 끄기: 켜져 있으면 잠시 멈추고(paused), 멈춰 있으면 다시 켠다. */
  function toggle(
    button: HTMLButtonElement,
    state: MailSubscriptionState,
  ): void {
    const live = liveSubscription(state.subscription);
    if (live === null) {
      return;
    }
    const turningOff = live.status === "active";
    void runAction(button, async () => {
      await setMailSubscriptionStatus(
        turningOff ? "paused" : "active",
        state.email,
        state.session,
      );
      notice = turningOff
        ? "보고서 메일을 껐어요. 켜면 다음 일정부터 다시 보내요."
        : "보고서 메일을 켰어요.";
    });
  }

  /** 구역의 단추 동작(켜고 끄기·시험 메일): 누르는 동안 잠그고, 끝나면 결과 문장과 함께 다시 그린다. */
  async function runAction(
    button: HTMLButtonElement,
    action: () => Promise<void>,
  ): Promise<void> {
    button.disabled = true;
    try {
      await action();
    } catch (error) {
      notice = hubErrorText(error);
    }
    await reload();
  }

  /** 신청·수정 폼. 받을 목표를 고르고, 다른 목표를 받고 있었으면 그 목표로 옮긴다. */
  function showForm(data: ReportMailData, state: MailSubscriptionState): void {
    const live = liveSubscription(state.subscription);
    const goalId = initialGoalId(
      data.goals.map((goal) => goal.id),
      live,
      [...data.legacy.keys()],
    );
    if (goalId === null) {
      return;
    }
    // 고칠 때는 지금 구독의 시간대를 그대로 둔다(다른 시간대의 PC에서 저장해도 보내는 시각·구간이 바뀌지 않게). 새로 신청하면 이 PC의 시간대.
    openScene({
      title: "보고서 메일",
      content: createScheduleForm({
        goals: data.goals,
        goalId,
        initial: initialFields(live, data.legacy.get(goalId) ?? null),
        // 새로 신청할 때만: 목표를 바꾸면 그 목표의 옛 일정으로 채운다(그 일정은 신청하면 지워지므로, 다른 목표의 일정으로 저장되면 잃는다).
        fieldsForGoal:
          live === null
            ? (id) => initialFields(null, data.legacy.get(id) ?? null)
            : undefined,
        allowDaily: canChooseDaily(state.daily_available, live),
        timezone: live !== null ? live.timezone : localZone(),
        localTimezone: localZone(),
        submitLabel: live !== null ? "저장" : "신청",
        onCancel: () => modal.close(),
        onSubmit: async (fields, timezone, chosen) => {
          const startedScene = scene;
          const replace = movesSubscription(live, chosen);
          if (live === null && data.legacyFailed.has(chosen)) {
            await confirmNoLegacy(chosen);
          }
          // 지금 구독의 목표가 이 PC에 없으면(다른 PC의 목표) 폼은 다른 목표를 골라 연다 — 사용자가 목표를 건드리지 않았어도 옮기게 되므로 먼저 묻는다.
          if (
            live !== null &&
            replace &&
            !data.goals.some((goal) => goal.id === live.goal_id)
          ) {
            showMove(fields, timezone, chosen, state, {
              question: `지금은 ${live.goal_name ?? "다른 PC의 목표"}의 보고서를 받고 있어요. 이 목표로 옮길까요?`,
            });
            return;
          }
          try {
            await subscribe(fields, timezone, chosen, replace, state);
          } catch (error) {
            // 그사이 다른 목표를 신청했다(다른 PC 등) — 옮길지 묻는다. 단, 이 신청 장면이 아직 그대로일 때만(취소하고 다른 폼을 열었으면 그 폼을 덮지 않는다).
            if (
              error instanceof ApiError &&
              error.code === "subscription_exists" &&
              !replace
            ) {
              if (scene === startedScene && !destroyed) {
                showMove(fields, timezone, chosen, state);
              }
              return;
            }
            throw error;
          }
          await done(startedScene);
        },
      }),
    });
  }

  /**
   * 옛 일정을 묻지 못했던 목표로 신청하기 전에 다시 묻는다. 그래도 못 받으면 그 오류로, 옛 일정이 있으면 그 일정을 보지 못한 채라 신청하지 않고
   * 구역을 다시 불러온다(다시 열면 그 일정으로 채워진다). 없으면 그대로 신청한다.
   */
  async function confirmNoLegacy(goalId: number): Promise<void> {
    const schedule = await fetchReportSchedule(goalId);
    if (schedule === null) {
      return;
    }
    void reload();
    throw new ApiError(
      409,
      "legacy_schedule_unseen",
      "이 목표에 이 PC에 저장해 둔 일정이 있어요. 창을 닫고 다시 열면 그 일정으로 채워져요.",
    );
  }

  async function subscribe(
    fields: MailScheduleFields,
    timezone: string,
    goalId: number,
    replace: boolean,
    state: MailSubscriptionState,
  ): Promise<void> {
    const saved = await saveMailSubscription({
      ...fields,
      goal_id: goalId,
      timezone,
      replace,
      // 이 화면을 그린 로그인을 함께 보낸다(그사이 계정이 바뀌었으면 hub가 거절한다 — 다른 계정의 구독을 만들거나 바꾸지 않게)
      email: state.email,
      session: state.session,
    });
    notice = savedText(saved.created, saved.welcome);
  }

  function showMove(
    fields: MailScheduleFields,
    timezone: string,
    goalId: number,
    state: MailSubscriptionState,
    options: { question?: string } = {},
  ): void {
    showConfirm({
      title: "보고서 옮기기",
      question:
        options.question ??
        "그사이 다른 목표의 보고서를 신청했어요. 이 목표로 옮길까요?",
      detail:
        "보고서는 한 목표만 받을 수 있어요. 옮기면 그 목표의 보고서는 더 오지 않아요.",
      confirmLabel: "옮기기",
      danger: false,
      onConfirm: () => subscribe(fields, timezone, goalId, true, state),
    });
  }

  function showStop(state: MailSubscriptionState): void {
    showConfirm({
      title: "보고서 그만 받기",
      question: "보고서 메일을 그만 받을까요?",
      detail: "다시 받으려면 새로 신청하면 돼요. 잠시 쉬려면 '끄기'를 쓰세요.",
      confirmLabel: "그만 받기",
      onConfirm: async () => {
        await deleteMailSubscription(state.email, state.session);
        notice = "보고서 메일을 그만 받아요.";
      },
    });
  }

  function showConfirm(options: {
    title: string;
    question: string;
    detail: string;
    onConfirm: () => Promise<void>;
    confirmLabel: string;
    /** 되돌리기 어려운 동작으로 칠할지(기본 true). */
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
