import { openExternalLink } from "../../api";
import { PRIVACY_DOC_URL } from "../../lib/links";
import type { AccountState, AccountStore } from "../../state/accountStore";
import { createButton } from "../common/Button";
import type { MenuGroup, MenuItem } from "../common/MenuPanel";
import { closePopover, togglePopover } from "../common/Popover";
import {
  createSyncStatusChip,
  type SyncStatusChip,
} from "../sync/SyncStatusChip";
import styles from "./AccountMenu.module.css";

/**
 * 로그인 안내 문구. 서버로 무엇이 가고 무엇이 가지 않는지를 로그인 전에 보여 준다.
 * 실제로 나가는 값의 전체 목록은 docs/data-handling.md이고, 이 문구는 그 요약이다.
 */
const PRIVACY_SUMMARY =
  "로그인해도 목표 달성률(목표 이름·목표 시간·달성 시간)만 서버로 전달됩니다. 어떤 프로그램·사이트를 썼는지 같은 실제 사용 기록은 이 PC 밖으로 나가지 않습니다.";
const PRIVACY_FOOTNOTE =
  "계정을 구분하려고 이메일 주소가 서버에 저장됩니다. 로그인하지 않아도 기록과 목표는 그대로 사용할 수 있습니다.";

const UNAVAILABLE_TEXT: Record<"hub" | "cloud", string> = {
  hub: "로그인 상태를 확인하지 못했어요. 잠시 뒤 다시 확인해요.",
  cloud: "이 설치에서는 로그인 기능을 쓸 수 없어요.",
};

export interface AccountMenu {
  /** 상단 막대 오른쪽에 붙는 것: 동기화 상태 칩과 계정 알림(로그아웃 실패, 계정 삭제 결과 모름). */
  element: HTMLElement;
  /** 햄버거 메뉴의 "계정" 묶음 — 메뉴를 그릴 때마다 지금 로그인 상태로 만든다. */
  group: () => MenuGroup;
  /** 동기화 상태 칩을 지금 다시 읽는다(동기화를 막 켜거나 적용한 직후). */
  refreshSyncStatus: () => Promise<void>;
  destroy: () => void;
}

export interface AccountMenuOptions {
  /** 로그인 팝업을 띄울 자리(햄버거 메뉴 단추) — 메뉴의 "로그인"을 누르면 메뉴 대신 그 아래에 연다. */
  loginAnchor: HTMLElement;
  /**
   * "기기 관리"를 눌렀다 — 서버에 기록을 보낸 기기 목록 창을 연다. **주면 메뉴에 "기기 관리"가 생기고, 안 주면 메뉴에 없다.**
   * 지금은 이 기능을 쓰지 않아 main.ts가 주지 않는다(서버의 기기 목록 주소는 있지만, 기기를 무작위 번호로만 구분해 쓸 곳이 애매하다). 창
   * (`DevicesDialog`)과 hub API는 나중에 쓸 수 있게 남겨 두었다(1.0.0 #7).
   */
  onOpenDevices?: () => void;
  /** "계정 삭제"를 눌렀다(지울 로그인의 이메일과 세션 키) — 확인 창을 연다. */
  onDeleteAccount?: (email: string | null, session: string | null) => void;
  /** 상태 칩을 바꿀 수 있다(테스트·미리보기). */
  statusChip?: SyncStatusChip;
}

/** 로그인 방식 버튼의 글자. 방식을 늘려도 "계정으로"는 어떤 이름 뒤에서든 자연스럽다. */
function providerLabel(label: string): string {
  return `${label} 계정으로 계속하기`;
}

function createPrivacyLink(): HTMLAnchorElement {
  const link = document.createElement("a");
  link.className = styles.link;
  link.href = PRIVACY_DOC_URL;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  link.textContent = "자세히 알아보기";
  link.addEventListener("click", (event) => {
    // 네이티브 창에서는 링크가 기본 브라우저로 열리지 않을 수 있어 hub에 열어 달라고 한다.
    // hub에 닿지 못하면 그냥 브라우저의 기본 동작(새 탭)에 맡긴다.
    event.preventDefault();
    openExternalLink("privacy").catch(() => {
      window.open(PRIVACY_DOC_URL, "_blank", "noopener,noreferrer");
    });
  });
  return link;
}

function createError(message: string): HTMLElement {
  const error = document.createElement("p");
  error.className = styles.error;
  error.setAttribute("role", "alert");
  error.textContent = message;
  return error;
}

/** 로그인 팝업의 내용. 로그인 전 안내 + 방식 버튼, 또는 로그인 진행 중 안내 + 취소. */
function renderPanel(
  panel: HTMLElement,
  state: AccountState,
  store: AccountStore,
): void {
  const title = document.createElement("h2");
  title.className = styles.panelTitle;
  title.textContent = "로그인";

  if (state.phase === "signingIn") {
    const waiting = document.createElement("p");
    waiting.textContent = "브라우저에서 로그인을 마쳐 주세요.";
    const hint = document.createElement("p");
    hint.className = styles.note;
    hint.textContent =
      "로그인 창이 보이지 않으면 열려 있는 브라우저를 확인해 주세요.";
    const cancel = createButton({
      label: "취소",
      disabled: state.busy,
      onClick: () => void store.cancelLogin(),
    });
    cancel.dataset.autofocus = "true";
    panel.replaceChildren(title, waiting, hint, cancel);
    return;
  }

  const summary = document.createElement("p");
  summary.className = styles.summary;
  summary.textContent = PRIVACY_SUMMARY;
  const footnote = document.createElement("p");
  footnote.className = styles.note;
  footnote.textContent = PRIVACY_FOOTNOTE;

  const providers = document.createElement("div");
  providers.className = styles.providers;
  providers.append(
    ...state.providers.map((provider) =>
      createButton({
        label: providerLabel(provider.label),
        disabled: state.busy,
        onClick: () => void store.login(provider.id),
      }),
    ),
  );

  panel.replaceChildren(
    title,
    summary,
    ...(state.error ? [createError(state.error)] : []),
    providers,
    footnote,
    createPrivacyLink(),
  );
}

/**
 * 계정의 화면 쪽: 햄버거 메뉴의 "계정" 묶음, 그 묶음의 "로그인"이 여는 로그인 팝업, 상단 막대 오른쪽의 동기화 칩과 계정 알림.
 * 상태(AccountStore)를 보고 그리기만 하고, 로그인 규칙은 모른다.
 *
 * - 확인 전: "확인하는 중" / 쓸 수 없을 때: 그 이유(글)
 * - 로그인 전·로그인 중: "로그인"("로그인 중…") → 로그인 팝업(안내 + 로그인 방식 버튼 + 자세히 알아보기, 또는 브라우저에서 마쳐 달라는 안내 + 취소)
 * - 로그인 후: 이메일(글), (기기 관리), 로그아웃, 계정 삭제
 *
 * 로그인 팝업의 내용은 한 번만 만들어 두고 상태가 바뀔 때 내용만 갱신한다 — 열린 채로 로그인이 진행되기 때문이다. 로그인이 끝나면 닫는다.
 */
export function createAccountMenu(
  store: AccountStore,
  options: AccountMenuOptions,
): AccountMenu {
  const element = document.createElement("div");
  element.className = styles.menu;

  const panel = document.createElement("div");
  panel.className = styles.panel;

  const statusChip = options.statusChip ?? createSyncStatusChip();
  const logoutError = document.createElement("span");
  logoutError.className = styles.inlineError;
  logoutError.setAttribute("role", "alert");
  // 계정 삭제 결과를 알 수 없는 채로 남아 있을 때의 안내(로그아웃이 삭제의 증거는 아니다 — 다시 시도해 확인하게 한다).
  const uncertainNotice = document.createElement("span");
  uncertainNotice.className = styles.inlineError;
  uncertainNotice.setAttribute("role", "status");
  element.append(logoutError, uncertainNotice, statusChip.element);

  function openLogin(): void {
    if (!panel.isConnected) {
      togglePopover(options.loginAnchor, panel, "로그인");
    }
  }

  function group(): MenuGroup {
    const state = store.getState();
    const items: MenuItem[] = [];
    switch (state.phase) {
      case "loading":
        items.push({ kind: "note", text: "로그인 상태를 확인하는 중이에요." });
        break;
      case "unavailable":
        items.push({
          kind: "note",
          text: UNAVAILABLE_TEXT[state.reason ?? "hub"],
        });
        break;
      case "signedOut":
      case "signingIn":
        items.push({
          kind: "action",
          label: state.phase === "signingIn" ? "로그인 중…" : "로그인",
          onSelect: openLogin,
        });
        break;
      case "signedIn": {
        const { email, session } = state;
        const openDevices = options.onOpenDevices;
        items.push(
          { kind: "note", text: email ?? "로그인됨" },
          ...(openDevices
            ? [
                {
                  kind: "action",
                  label: "기기 관리",
                  onSelect: openDevices,
                } as const,
              ]
            : []),
          {
            kind: "action",
            label: "로그아웃",
            disabled: state.busy,
            onSelect: () => void store.logout(),
          },
          {
            kind: "action",
            label: "계정 삭제",
            tone: "danger",
            onSelect: () => options.onDeleteAccount?.(email, session),
          },
        );
        break;
      }
    }
    return { title: "계정", items };
  }

  function render(state: AccountState): void {
    // 팝업 안에서 눌러 다시 그려지면 포커스가 사라진다 — 다시 그린 뒤 되돌려 놓는다.
    const hadFocus = panel.contains(document.activeElement);

    const signedIn = state.phase === "signedIn";
    statusChip.setActive(signedIn);
    logoutError.textContent = signedIn ? (state.error ?? "") : "";
    uncertainNotice.textContent =
      signedIn && state.deletionUncertain
        ? "계정 삭제 결과를 확인하지 못했어요. 메뉴의 계정 삭제를 다시 눌러 확인해 주세요."
        : "";

    if (state.phase === "signedOut" || state.phase === "signingIn") {
      renderPanel(panel, state, store);
    } else if (panel.isConnected) {
      // 로그인을 마쳤거나(로그인 직후) 쓸 수 없게 됐다 — 로그인 팝업을 남기지 않는다.
      closePopover();
    }

    if (hadFocus && panel.isConnected) {
      panel
        .querySelector<HTMLElement>("[data-autofocus], button:not(:disabled)")
        ?.focus({ preventScroll: true });
    }
  }

  render(store.getState());
  const unsubscribe = store.subscribe(render);

  return {
    element,
    group,
    refreshSyncStatus: () => statusChip.refresh(),
    destroy() {
      unsubscribe();
      statusChip.destroy();
      closePopover();
    },
  };
}
