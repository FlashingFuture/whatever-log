import {
  ApiError,
  applySync,
  type ExternalLink,
  fetchSyncPlan,
  openExternalLink,
  type SyncPlan,
  type SyncResult,
} from "../../api";
import { errorText, HUB_UNREACHABLE_TEXT } from "../../lib/errorText";
import {
  initialSelection,
  moveItem,
  selectionSummary,
} from "../../lib/syncBoard";
import { createPrivacyLink } from "../account/PrivacyNote";
import { createButton } from "../common/Button";
import { createModal } from "../common/Modal";
import { createStatusView } from "../common/StatusView";
import { createParagraph } from "../common/Text";
import { createSyncBoard } from "./SyncBoard";
import styles from "./SyncDialog.module.css";
import { createSyncResultView } from "./SyncResultView";

export interface SyncDialogProps {
  /** 적용으로 이 PC의 목표가 바뀌었다(합치기·가져오기) — 홈의 목표 요약을 다시 불러오게 한다. */
  onGoalsChanged: () => void;
  /** 로그인이 필요한 상황(만료 등)이라는 응답을 받았다 — 계정 상태를 다시 확인하게 한다. */
  onSignedOut: () => void;
  /** 적용이 끝났다(동기화를 켰거나 선택을 저장했다) — 동기화가 켜졌는지·상태가 바뀌었을 수 있으니 다시 읽게 한다. */
  onApplied?: () => void;
  /** 이 창이 hub와 주고받는 것. 앱은 지정하지 않고(`../../api`), 모음 화면·시험이 가짜를 넣는다. */
  api?: SyncDialogApi;
}

export interface SyncDialogApi {
  fetchSyncPlan(): Promise<SyncPlan>;
  applySync(
    accepted: readonly string[],
    email: string | null,
    session: string | null,
  ): Promise<SyncResult>;
  openExternalLink(link: ExternalLink): Promise<void>;
}

const HUB_API: SyncDialogApi = { fetchSyncPlan, applySync, openExternalLink };

export interface SyncDialog {
  /**
   * 확인 창을 연다. afterLogin이면 로그인 직후의 자동 열기다: 이 계정에서 이미 확인을 마쳤거나 정할 것이 없으면
   * 창을 띄우지 않는다(매번 묻지 않는다). 직접 열면(afterLogin false) 항상 보여 준다.
   */
  open: (options: { afterLogin: boolean }) => Promise<void>;
  destroy: () => void;
}

const PRIVACY_TEXT =
  "서버에는 목표 이름·목표 시간·요일과 날짜별 달성 시간만 올라가요. 어떤 프로그램·사이트를 목표에 연결했는지는 이 PC에만 있고 서버로 가지 않아요.";

function message(error: unknown): string {
  return errorText(error, "처리하지 못했어요. 잠시 뒤 다시 시도해 주세요.");
}

/**
 * 로그인한 뒤 "어떤 목표를 서버에 넘길까요?"를 묻는 창. 프로세스 등록 화면과 같은 두 칸 목록이다: 왼쪽은 "서버와 동기화"(선택),
 * 오른쪽은 "이 PC에만 둠". 항목을 누르면 반대쪽으로 옮겨지고 끌어 놓아도 된다. 서버에 이미 있는 목표(다른 기기에서 쓴
 * 계정)도 함께 보여 주고, 같은 이름은 "합침", 서버에만 있는 것은 "가져오기"로 구분한다.
 *
 * 올라가는 값(이름·목표 시간·요일)만 보여 주고 프로세스·사이트는 어디에도 나오지 않는다. 선택 상태는 이 창 안에서만
 * 쓰는 일시적 상태라 저장소 없이 클로저에 둔다(docs/ui.md).
 */
export function createSyncDialog(props: SyncDialogProps): SyncDialog {
  const api = props.api ?? HUB_API;
  const modal = createModal({ label: "목표 동기화", onClose: () => {} });
  let plan: SyncPlan | null = null;
  let selection = new Set<string>();
  let busy = false;
  let result: SyncResult | null = null;
  let failure: string | null = null;
  let loadId = 0;

  /** 항목을 반대쪽 칸으로 옮기고 다시 그린 뒤, 옮긴 항목의 단추에 포커스를 되돌린다(키보드로 이어서 고를 수 있게). */
  function move(key: string, selected: boolean): void {
    if (!plan || busy) {
      return;
    }
    selection = moveItem(plan.items, selection, key, selected);
    render();
    modal.body
      .querySelector<HTMLButtonElement>(`button[data-key="${CSS.escape(key)}"]`)
      ?.focus({ preventScroll: true });
  }

  async function submit(): Promise<void> {
    if (!plan || busy) {
      return;
    }
    busy = true;
    failure = null;
    render();
    try {
      result = await api.applySync([...selection], plan.email, plan.session);
      if (result.merged > 0 || result.downloaded > 0) {
        props.onGoalsChanged();
      }
      props.onApplied?.();
    } catch (error) {
      failure = message(error);
      if (error instanceof ApiError && error.status === 409) {
        props.onSignedOut();
      }
    } finally {
      busy = false;
      render();
    }
  }

  /** 고르는 장면: 안내, 두 칸 목록(SyncBoard), 고른 것의 요약·적용 실패, 적용·나중에. */
  function renderChoice(current: SyncPlan): HTMLElement {
    const root = document.createElement("div");
    root.className = styles.root;
    root.append(
      createParagraph(
        current.enabled
          ? "서버와 동기화할 목표를 골라 주세요."
          : "로그인했어요. 이 PC의 목표를 서버에 넘길지 골라 주세요.",
      ),
      createParagraph(PRIVACY_TEXT, styles.privacy),
      createPrivacyLink(api.openExternalLink),
      createSyncBoard({
        items: current.items,
        selection,
        busy,
        onMove: move,
      }),
    );

    const summary = createParagraph(
      selectionSummary(current.items, selection),
      styles.summary,
    );
    summary.setAttribute("aria-live", "polite");
    root.append(summary);
    if (failure) {
      const alert = createParagraph(failure, styles.error);
      alert.setAttribute("role", "alert");
      root.append(alert);
    }

    const actions = document.createElement("div");
    actions.className = styles.actions;
    const apply = createButton({
      label: busy ? "적용하는 중…" : current.enabled ? "저장" : "동기화 시작",
      disabled: busy,
      onClick: () => void submit(),
    });
    apply.dataset.autofocus = "true";
    actions.append(
      apply,
      createButton({
        label: "나중에",
        disabled: busy,
        onClick: () => modal.close(),
      }),
    );
    root.append(actions);
    return root;
  }

  function render(): void {
    const content = document.createElement("div");
    if (!plan) {
      content.append(
        failure === null
          ? createStatusView({ state: "loading" })
          : createStatusView({
              state: "error",
              message: failure,
              // 누르면 바로 "불러오는 중"으로(load가 실패 사유를 먼저 지운다), 응답을 받으면 다시 그린다(성공하면 계획이, 또 실패하면 새 오류가 보인다).
              onRetry: () => {
                const loading = load(false);
                render();
                void loading.then(render);
              },
            }),
      );
    } else if (result) {
      content.append(
        createSyncResultView({
          items: plan.items,
          result,
          onClose: () => modal.close(),
        }),
      );
    } else {
      content.append(renderChoice(plan));
    }
    modal.show({ title: "목표 동기화", content });
    content.querySelector<HTMLElement>("[data-autofocus]")?.focus({
      preventScroll: true,
    });
  }

  /** 계획을 불러온다. 가장 최근 호출의 응답만 반영한다(창을 연달아 열어도 낡은 응답이 덮지 않게). */
  async function load(auto: boolean): Promise<boolean> {
    const id = ++loadId;
    failure = null;
    try {
      const loaded = await api.fetchSyncPlan();
      if (id !== loadId) {
        return false;
      }
      plan = loaded;
      selection = initialSelection(loaded.items);
      result = null;
      return true;
    } catch (error) {
      if (id !== loadId) {
        return false;
      }
      plan = null;
      // 계획을 못 받은 실패는 상태 조각이 "불러오지 못했습니다:"를 앞에 붙인다 — 다른 화면처럼 hub 문장을 쓴다(적용 실패는 message).
      failure = errorText(error, HUB_UNREACHABLE_TEXT);
      if (error instanceof ApiError && error.status === 409) {
        props.onSignedOut();
      }
      // 자동 열기에서 서버에 닿지 못하면 조용히 넘어간다(로그인은 성공했다 — "목표 동기화" 버튼으로 나중에 열 수 있다).
      return !auto;
    }
  }

  return {
    async open({ afterLogin }) {
      // 적용을 보낸 채 창을 닫았다가 다시 연 경우: 새 계획을 받지 않고 진행 중인 화면을 그대로 보여 준다. 새로 받으면
      // 적용 버튼이 다시 살아나 같은 선택을 두 번 보내거나, 먼저 보낸 적용의 결과가 새 계획 화면을 덮을 수 있다.
      if (busy) {
        render();
        modal.open();
        return;
      }
      const shown = await load(afterLogin);
      if (!shown) {
        return;
      }
      if (afterLogin && plan && (plan.enabled || plan.items.length === 0)) {
        return; // 이 계정에서 이미 확인했거나 정할 것이 없다
      }
      render();
      modal.open();
    },
    destroy: () => modal.destroy(),
  };
}
