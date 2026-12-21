import { fetchSyncStatus } from "../api";
import {
  createPrivacyLink,
  PRIVACY_FOOTNOTE,
  PRIVACY_SUMMARY,
} from "../components/account/PrivacyNote";
import { createButton } from "../components/common/Button";
import { createStatusView } from "../components/common/StatusView";
import { syncLine } from "../lib/account";
import type { AccountState, AccountStore } from "../state/accountStore";
import styles from "./AccountPage.module.css";

export interface AccountPageOptions {
  account: AccountStore;
  /** 로그인 팝업을 연다(상단 막대의 메뉴 단추 아래). */
  openLogin: () => void;
  /** 계정 삭제 확인 창을 연다. */
  deleteAccount: (email: string | null, session: string | null) => void;
}

// 목표 동기화 줄을 다시 묻는 간격(상단 막대의 동기화 칩이 정상일 때 묻는 간격과 같다).
const SYNC_REFRESH_MS = 30_000;

const UNAVAILABLE_TEXT: Record<"hub" | "cloud", string> = {
  hub: "로그인 상태를 확인하지 못했어요. 잠시 뒤 다시 확인해요.",
  cloud: "이 설치에서는 로그인 기능을 쓸 수 없어요.",
};

function paragraph(text: string, className: string): HTMLParagraphElement {
  const element = document.createElement("p");
  element.className = className;
  element.textContent = text;
  return element;
}

function section(title: string, ...children: Node[]): HTMLElement {
  const box = document.createElement("section");
  box.className = styles.section;
  box.setAttribute("aria-label", title);
  const heading = document.createElement("h2");
  heading.className = styles.sectionTitle;
  heading.textContent = title;
  box.append(heading, ...children);
  return box;
}

/** 이름·값 줄들(이메일, 로그인 방식, 목표 동기화). 값이 따로 갱신되는 줄(목표 동기화)은 그 요소를 준다. */
function facts(rows: [string, string | Node][]): HTMLDListElement {
  const list = document.createElement("dl");
  list.className = styles.facts;
  for (const [name, value] of rows) {
    const term = document.createElement("dt");
    term.textContent = name;
    const detail = document.createElement("dd");
    // 이메일은 서버가 준 값이라 글자로만 넣는다
    if (typeof value === "string") {
      detail.textContent = value;
    } else {
      detail.append(value);
    }
    list.append(term, detail);
  }
  return list;
}

/** 서버로 가는 것과 가지 않는 것(로그인 팝업과 같은 문장)과 자세한 문서 링크. */
function privacySection(): HTMLElement {
  return section(
    "서버에 올리는 것",
    paragraph(PRIVACY_SUMMARY, styles.text),
    paragraph(PRIVACY_FOOTNOTE, styles.muted),
    createPrivacyLink(),
  );
}

/**
 * 계정 관리 화면(`#/account`, 메뉴에서 연다): 로그인한 계정의 기본 정보(이메일·로그인 방식·목표 동기화), 서버에 올리는 것의 안내, 계정 삭제.
 * 로그인 상태는 앱 전체의 저장소(AccountStore)를 보고 그리기만 한다 — 로그아웃·계정 삭제로 상태가 바뀌면 그 자리에서 다시 그린다.
 * 로그인 전이면 로그인 단추(메뉴의 로그인과 같은 팝업)를 보인다. 목표 동기화의 마지막 때는 로그인 상태가 올 때마다(창으로 돌아올 때, 동기화를 켜거나
 * 적용한 뒤)와 30초마다 hub에 다시 묻고, 그 줄만 고쳐 쓴다("5분 전"이 흘러가게 — 화면을 다시 그리지 않아 포커스가 남는다). 자세한 상태는 상단 막대의 칩.
 */
export function mountAccountPage(
  root: HTMLElement,
  options: AccountPageOptions,
): () => void {
  const { account } = options;
  const page = document.createElement("div");
  page.className = styles.page;
  const title = document.createElement("h1");
  title.className = styles.title;
  title.textContent = "계정";
  const body = document.createElement("div");
  body.className = styles.page;
  page.append(title, body);
  root.replaceChildren(page);

  // 동기화의 마지막 때. undefined는 아직 모름(묻는 중이거나 읽지 못함) — 그때는 "켜짐"만 보인다.
  let lastSuccessAt: string | null | undefined;
  // "목표 동기화" 줄의 값. 화면을 다시 그려도 같은 요소를 다시 붙이고, 글자만 고쳐 쓴다.
  const syncValue = document.createElement("span");
  // 마지막으로 그린 상태의 열쇠. 창으로 돌아올 때마다 같은 상태가 다시 오는데, 그때마다 다시 그리면 포커스가 사라진다.
  let drawnKey = "";
  let destroyed = false;
  let request = 0;

  function keyOf(state: AccountState): string {
    return JSON.stringify([
      state.phase,
      state.reason,
      state.email,
      state.providerLabel,
      state.syncEnabled,
      state.session,
    ]);
  }

  /** "목표 동기화" 줄을 지금 시각으로 다시 쓴다. */
  function updateSyncLine(): void {
    syncValue.textContent = syncLine(
      account.getState().syncEnabled,
      lastSuccessAt,
      new Date(),
    );
  }

  async function loadSync(): Promise<void> {
    const id = ++request;
    let last: string | null | undefined;
    try {
      last = (await fetchSyncStatus()).last_success_at;
    } catch {
      last = undefined; // 읽지 못하면 켜짐만 보인다 — hub 문제는 다른 곳(상단 막대)이 알린다
    }
    if (destroyed || id !== request) {
      return;
    }
    lastSuccessAt = last;
    updateSyncLine();
  }

  function signedInView(state: AccountState): Node[] {
    const remove = createButton({
      label: "계정 삭제",
      variant: "danger",
      onClick: () => options.deleteAccount(state.email, state.session),
    });
    return [
      section(
        "계정 정보",
        facts([
          ["이메일", state.email ?? "알 수 없음"],
          ["로그인 방식", state.providerLabel ?? "알 수 없음"],
          ["목표 동기화", syncValue],
        ]),
      ),
      privacySection(),
      section(
        "계정 삭제",
        paragraph(
          "서버의 계정과, 서버에 올린 목표·달성 기록을 지워요. 이 PC의 기록과 목표는 그대로 남아요.",
          styles.text,
        ),
        remove,
      ),
    ];
  }

  function signedOutView(state: AccountState): Node[] {
    const signingIn = state.phase === "signingIn";
    return [
      section(
        "로그인",
        paragraph(
          signingIn
            ? "브라우저에서 로그인을 마쳐 주세요."
            : "로그인하면 목표를 다른 기기와 맞추고 보고서 메일을 받을 수 있어요.",
          styles.text,
        ),
        createButton({
          label: signingIn ? "로그인 중…" : "로그인",
          variant: "primary",
          onClick: () => options.openLogin(),
        }),
      ),
      privacySection(),
    ];
  }

  function render(state: AccountState): void {
    const key = keyOf(state);
    if (key === drawnKey) {
      return;
    }
    drawnKey = key;
    switch (state.phase) {
      case "loading":
        body.replaceChildren(
          createStatusView({
            state: "loading",
            text: "로그인 상태를 확인하는 중…",
          }),
        );
        return;
      case "unavailable":
        body.replaceChildren(
          paragraph(UNAVAILABLE_TEXT[state.reason ?? "hub"], styles.text),
        );
        return;
      case "signedOut":
      case "signingIn":
        body.replaceChildren(...signedOutView(state));
        return;
      case "signedIn":
        body.replaceChildren(...signedInView(state));
        updateSyncLine();
        return;
    }
  }

  let wasSignedIn = false;
  function onState(state: AccountState): void {
    const signedIn = state.phase === "signedIn";
    if (signedIn && !wasSignedIn) {
      lastSuccessAt = undefined; // 다른 로그인의 시각을 보이지 않는다
    }
    wasSignedIn = signedIn;
    render(state);
    // 로그인한 동안 상태가 올 때마다 다시 묻는다 — 창으로 돌아올 때, 동기화를 켜거나 적용한 뒤(account.refresh)에도 온다.
    if (signedIn) {
      void loadSync();
    }
  }

  onState(account.getState());
  const unsubscribe = account.subscribe(onState);
  // 화면을 연 채로 두어도 다음 동기화의 성공과 흘러간 시간이 보이게 한다(동기화 칩이 정상일 때 묻는 간격과 같다).
  const timer = window.setInterval(() => {
    if (account.getState().phase === "signedIn") {
      void loadSync();
    }
  }, SYNC_REFRESH_MS);
  return () => {
    destroyed = true;
    unsubscribe();
    window.clearInterval(timer);
  };
}
