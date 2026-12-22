import {
  ApiError,
  deleteMailSubscription,
  fetchGoals,
  fetchMailSubscription,
  fetchReportSchedule,
  type MailScheduleFields,
  type MailSubscriptionState,
  type ReportSchedule,
  saveMailSubscription,
  sendTestMail,
  setMailSubscriptionStatus,
} from "../../api";
import { errorText, HUB_UNREACHABLE_TEXT } from "../../lib/errorText";
import { periodStatus, todayText } from "../../lib/goalPeriod";
import {
  canChooseDaily,
  describeSubscription,
  endedReasonText,
  initialFields,
  initialGoalId,
  liveSubscription,
  movesSubscription,
  savedText,
} from "../../lib/mailSubscription";
import { createButton } from "../common/Button";
import { createIconButton } from "../common/IconButton";
import { createModal } from "../common/Modal";
import { createStatusView } from "../common/StatusView";
import { createScheduleForm } from "../goals/ScheduleForm";
import styles from "./ReportMailSettings.module.css";

export interface ReportMailSettings {
  element: HTMLElement;
  /** 다시 불러온다(화면이 로그인·로그아웃을 알았을 때 — 구독은 로그인한 계정의 것이다). */
  reload: () => void;
  destroy: () => void;
}

/** 신청 폼에서 고를 수 있는 목표(기간이 끝나지 않은 이 PC의 목표). */
interface MailGoal {
  id: number;
  name: string;
}

/** 구독을 불러온 결과. 로그인하지 않았거나(signedOut) 서버에 닿지 못하면 그 까닭만 보인다. */
type MailLoad =
  | { ok: true; state: MailSubscriptionState }
  | { ok: false; signedOut: boolean; message: string };

interface Loaded {
  mail: MailLoad;
  goals: MailGoal[];
  /** 이 PC에 저장해 둔 옛 보고서 일정(서버 구독으로 옮기기 전, 목표 id → 일정) — 신청 폼의 처음 값으로만 쓴다. 신청하면 hub가 지운다. */
  legacy: Map<number, ReportSchedule>;
  /** 옛 일정을 묻지 못한 목표들(일정이 없는 것과 다르다 — 신청 전에 다시 묻는다). */
  legacyFailed: Set<number>;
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

/** 이 PC의 시간대(IANA). 보낼 시각은 이 시간대 기준이다. */
function localZone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
}

async function loadMail(): Promise<MailLoad> {
  try {
    return { ok: true, state: await fetchMailSubscription() };
  } catch (error) {
    // 로그인하지 않았으면 hub가 409(invalid_request)로 답한다. 로그인 기능이 없는 설치는 503.
    const signedOut =
      error instanceof ApiError &&
      error.status === 409 &&
      error.code === "invalid_request";
    return { ok: false, signedOut, message: message(error) };
  }
}

/**
 * 옛 일정은 구독이 없을 때 신청 폼의 처음 값으로만 쓴다 — 그때만 목표마다 묻는다. 못 받은 목표는 "없음"과 나눠 둔다: 신청하면 hub가 그 목표의 옛 일정을
 * 지우므로, 보지 못한 일정을 기본값으로 덮어 잃지 않게 그 목표의 신청은 다시 물어본 뒤에 한다.
 */
async function loadLegacy(
  goals: MailGoal[],
): Promise<Pick<Loaded, "legacy" | "legacyFailed">> {
  const results = await Promise.all(
    goals.map((goal) =>
      fetchReportSchedule(goal.id).then(
        (schedule) => ({ goalId: goal.id, schedule, failed: false }),
        () => ({ goalId: goal.id, schedule: null, failed: true }),
      ),
    ),
  );
  const legacy = new Map<number, ReportSchedule>();
  const legacyFailed = new Set<number>();
  for (const result of results) {
    if (result.failed) {
      legacyFailed.add(result.goalId);
    } else if (result.schedule !== null) {
      legacy.set(result.goalId, result.schedule);
    }
  }
  return { legacy, legacyFailed };
}

/**
 * 보고서 설정 화면의 "보고서 메일": **서버의 구독**(사용자당 하나 — 서버가 정한 일정에 한 목표의 달성도를 보낸다, docs/server.md)을 보고 바꾼다.
 * 구독 한 줄(목표·일정·상태)과 수정·켜고 끄기·그만 받기·시험 메일, 구독이 없으면 "보고서 받기". 신청·수정 폼에서 받을 목표를 고르고, 다른 목표를
 * 받고 있었으면 그 목표로 옮긴다. 폼과 확인은 모달이다. hub에 닿지 못하거나 로그인하지 않았으면 그 까닭만 보인다.
 */
export function createReportMailSettings(): ReportMailSettings {
  const element = document.createElement("div");
  element.className = styles.mail;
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

  async function fetchAll(): Promise<Loaded> {
    const [mail, allGoals] = await Promise.all([loadMail(), fetchGoals()]);
    const today = todayText();
    const goals = allGoals
      .filter((goal) => periodStatus(goal, today) !== "ended")
      .map((goal) => ({ id: goal.id, name: goal.name }));
    const live = mail.ok ? liveSubscription(mail.state.subscription) : null;
    const legacy =
      mail.ok && live === null
        ? await loadLegacy(goals)
        : { legacy: new Map(), legacyFailed: new Set<number>() };
    return { mail, goals, ...legacy };
  }

  async function reload(): Promise<void> {
    const id = ++load;
    let loaded: Loaded;
    try {
      loaded = await fetchAll();
    } catch (error) {
      if (id === load && !destroyed) {
        element.replaceChildren(
          createStatusView({
            state: "error",
            message: message(error),
            onRetry: () => void reload(),
          }),
        );
      }
      return;
    }
    if (id !== load || destroyed) {
      return;
    }
    element.replaceChildren(...render(loaded));
  }

  /** 저장·삭제가 끝났다 — 요청을 시작한 장면(startedScene)이 아직 그대로면 모달을 닫고, 어느 쪽이든 다시 불러온다. */
  async function done(startedScene: number): Promise<void> {
    if (scene === startedScene) {
      modal.close();
    }
    await reload();
  }

  function render(loaded: Loaded): HTMLElement[] {
    const body: HTMLElement[] = [
      paragraph(
        "정한 일정에 목표 하나의 달성도(모든 기기 합계)를 메일로 받아요. 보고서는 한 목표만 받을 수 있어요.",
        styles.hint,
      ),
    ];
    const { mail } = loaded;
    if (!mail.ok) {
      body.push(
        paragraph(
          mail.signedOut
            ? "보고서 메일은 로그인한 뒤, 목표를 서버와 동기화하면 받을 수 있어요."
            : `보고서 메일 상태를 불러오지 못했어요: ${mail.message}`,
          styles.empty,
        ),
      );
      return body;
    }
    const { subscription } = mail.state;
    const live = liveSubscription(subscription);
    if (live !== null) {
      body.push(...liveView(loaded, mail.state));
    } else {
      if (subscription !== null) {
        // 끝난 구독: 왜 끝났는지 알리고 새로 신청하게 한다.
        body.push(
          paragraph(endedReasonText(subscription.ended_reason), styles.empty),
        );
      } else {
        body.push(paragraph("신청한 보고서 메일이 없어요.", styles.empty));
      }
      if (loaded.legacy.size > 0) {
        body.push(
          paragraph(
            "이 PC에 저장해 둔 일정이 있어요. 신청하면 그 일정으로 서버에 옮겨지고, 이 PC의 일정은 지워져요.",
            styles.hint,
          ),
        );
      }
      if (loaded.legacyFailed.size > 0) {
        body.push(
          paragraph(
            "이 PC에 저장해 둔 일정 일부를 불러오지 못했어요. 그 목표로 신청하면 먼저 다시 확인해요.",
            styles.hint,
          ),
        );
      }
      if (loaded.goals.length === 0) {
        body.push(
          paragraph(
            "받을 목표가 없어요. 목표를 먼저 만들어 주세요.",
            styles.hint,
          ),
        );
      } else {
        const subscribe = createButton({
          label: subscription === null ? "보고서 받기" : "다시 신청",
          onClick: () => showForm(loaded, mail.state),
        });
        body.push(subscribe);
      }
      if (!mail.state.daily_available) {
        body.push(
          paragraph(
            "지금은 매일 보고서의 자리가 다 찼어요. 매주나 매달로 신청할 수 있어요.",
            styles.hint,
          ),
        );
      }
    }
    if (notice) {
      const status = paragraph(notice, styles.hint);
      status.setAttribute("role", "status");
      body.push(status);
    }
    return body;
  }

  /** 살아 있는 구독: 한 줄(목표·일정·상태)과 수정·켜고 끄기·그만 받기, 그 아래 시험 메일. */
  function liveView(
    loaded: Loaded,
    state: MailSubscriptionState,
  ): HTMLElement[] {
    const live = liveSubscription(state.subscription);
    if (live === null) {
      return [];
    }
    const list = document.createElement("ul");
    list.className = styles.list;
    const item = document.createElement("li");
    item.className = styles.row;
    const label = document.createElement("span");
    label.className =
      live.status === "active" ? styles.label : `${styles.label} ${styles.off}`;
    // 목표 이름은 사용자가 지은 것이라 textContent로만 넣는다. 이 PC에 없는 목표면(다른 PC에서 신청) 그렇게 적는다.
    label.textContent = `${live.goal_name ?? "다른 PC의 목표"} · ${describeSubscription(live, localZone())}`;
    const actions = document.createElement("span");
    actions.className = styles.actions;
    // 수정 폼은 받을 목표를 골라야 한다 — 이 PC에 고를 목표가 없으면(다른 PC에서 신청했고 여기엔 목표가 없다) 단추 대신 까닭을 적는다.
    // 켜고 끄기·그만 받기는 목표를 고르지 않으니 그대로 둔다.
    const editable = loaded.goals.length > 0;
    if (editable) {
      actions.append(
        createIconButton({
          icon: "pencil",
          label: "보고서 메일 수정",
          onClick: () => showForm(loaded, state),
        }),
      );
    }
    actions.append(
      createButton({
        label: live.status === "active" ? "끄기" : "켜기",
        onClick: (button) =>
          void runAction(button, async () => {
            await setMailSubscriptionStatus(
              live.status === "active" ? "paused" : "active",
              state.email,
              state.session,
            );
            notice =
              live.status === "active"
                ? "보고서 메일을 껐어요. 켜면 다음 일정부터 다시 보내요."
                : "보고서 메일을 켰어요.";
          }),
      }),
      createIconButton({
        icon: "trash",
        label: "보고서 그만 받기",
        tone: "danger",
        onClick: () => showStop(state),
      }),
    );
    item.append(label, actions);
    list.append(item);
    const test = createButton({
      label: "시험 메일 보내기",
      onClick: (button) =>
        void runAction(button, async () => {
          const sent = await sendTestMail();
          notice = `${sent.to}로 시험 메일을 보냈어요.`;
        }),
    });
    if (!editable) {
      return [
        list,
        paragraph(
          "이 PC에는 받을 수 있는 목표가 없어 일정을 고칠 수 없어요. 목표를 만들고 서버와 동기화하면 고칠 수 있어요. 끄기·그만 받기는 여기서 할 수 있어요.",
          styles.hint,
        ),
        test,
      ];
    }
    return [list, test];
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
      notice = message(error);
    }
    await reload();
  }

  /** 신청·수정 폼. 받을 목표를 고르고, 다른 목표를 받고 있었으면 그 목표로 옮긴다. */
  function showForm(loaded: Loaded, state: MailSubscriptionState): void {
    const live = liveSubscription(state.subscription);
    const goalId = initialGoalId(
      loaded.goals.map((goal) => goal.id),
      live,
      [...loaded.legacy.keys()],
    );
    if (goalId === null) {
      return;
    }
    // 고칠 때는 지금 구독의 시간대를 그대로 둔다(다른 시간대의 PC에서 저장해도 보내는 시각·구간이 바뀌지 않게). 새로 신청하면 이 PC의 시간대.
    openScene({
      title: "보고서 메일",
      content: createScheduleForm({
        goals: loaded.goals,
        goalId,
        initial: initialFields(live, loaded.legacy.get(goalId) ?? null),
        // 새로 신청할 때만: 목표를 바꾸면 그 목표의 옛 일정으로 채운다(그 일정은 신청하면 지워지므로, 다른 목표의 일정으로 저장되면 잃는다).
        fieldsForGoal:
          live === null
            ? (id) => initialFields(null, loaded.legacy.get(id) ?? null)
            : undefined,
        allowDaily: canChooseDaily(state.daily_available, live),
        timezone: live !== null ? live.timezone : localZone(),
        localTimezone: localZone(),
        submitLabel: live !== null ? "저장" : "신청",
        onCancel: () => modal.close(),
        onSubmit: async (fields, timezone, chosen) => {
          const startedScene = scene;
          const replace = movesSubscription(live, chosen);
          if (live === null && loaded.legacyFailed.has(chosen)) {
            await confirmNoLegacy(chosen);
          }
          // 지금 구독의 목표가 이 PC에 없으면(다른 PC의 목표) 폼은 다른 목표를 골라 연다 — 사용자가 목표를 건드리지 않았어도 옮기게 되므로 먼저 묻는다.
          if (
            live !== null &&
            replace &&
            !loaded.goals.some((goal) => goal.id === live.goal_id)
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
      question: "보고서 메일을 그만 받으시겠습니까?",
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
    const content = document.createElement("div");
    content.className = styles.confirm;
    const startedScene = scene + 1; // 아래 openScene이 이 장면의 번호를 이 값으로 올린다
    const error = paragraph("", styles.error);
    error.hidden = true;
    error.setAttribute("role", "alert");
    const confirm = createButton({
      variant: options.danger === false ? "default" : "danger",
      label: options.confirmLabel,
      onClick: (button) => {
        button.disabled = true;
        options
          .onConfirm()
          .then(() => done(startedScene))
          .catch((failure: unknown) => {
            error.hidden = false;
            error.textContent = message(failure);
            button.disabled = false;
          });
      },
    });
    const actions = document.createElement("div");
    actions.className = styles.confirmActions;
    actions.append(
      createButton({ label: "취소", onClick: () => modal.close() }),
      confirm,
    );
    content.append(
      paragraph(options.question, styles.question),
      paragraph(options.detail, styles.hint),
      error,
      actions,
    );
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
