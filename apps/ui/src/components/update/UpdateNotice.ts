import {
  checkUpdateNow,
  dismissUpdate,
  type ExternalLink,
  fetchUpdate,
  openExternalLink,
  setUpdateEnabled,
  type UpdateState,
} from "../../api";
import {
  bannerText,
  footerText,
  shouldShowBanner,
} from "../../lib/updateNotice";
import { createButton } from "../common/Button";
import { openExternal } from "../common/ExternalLink";
import { onReturn } from "../common/Refresh";
import styles from "./UpdateNotice.module.css";

const RELEASES_URL = "https://github.com/FlashingFuture/whatever-log/releases";
/** 창으로 돌아왔을 때 다시 묻는 간격(조회에 성공한 뒤). hub는 하루에 한 번만 GitHub에 묻는다 — 이건 hub에 묻는 간격이다. */
const REFRESH_MS = 6 * 60 * 60 * 1000;
/** 조회에 실패했을 때(hub가 아직 뜨지 않음 등) 다시 묻는 간격: 30초부터 두 배씩, 최대 10분. */
const RETRY_FIRST_MS = 30 * 1000;
const RETRY_MAX_MS = 10 * 60 * 1000;

function linkButton(label: string, onClick: () => void): HTMLButtonElement {
  return createButton({ label, onClick, variant: "link" });
}

/**
 * 새 버전의 설치 파일을 시스템 브라우저로 받는다(설치 파일이 없는 릴리스면 그 릴리스 페이지). 네이티브 창에서는 hub가 연다 —
 * 주소는 hub가 확인한 값으로 정한다. hub에 닿지 못하면 마지막으로 받은 상태의 주소를 브라우저의 새 탭으로 연다.
 */
function openDownload(api: UpdateNoticeApi, state: UpdateState | null): void {
  openExternal(
    "update",
    state?.latest?.download_url ?? RELEASES_URL,
    api.openExternalLink,
  );
}

/** 이 알림이 hub와 주고받는 것. 앱은 `../../api`의 함수를 쓰고, 모음 화면·시험은 가짜를 넣는다. */
export interface UpdateNoticeApi {
  fetchUpdate(): Promise<UpdateState>;
  checkUpdateNow(): Promise<UpdateState>;
  dismissUpdate(version: string): Promise<UpdateState>;
  setUpdateEnabled(enabled: boolean): Promise<UpdateState>;
  openExternalLink(link: ExternalLink): Promise<void>;
}

const HUB_API: UpdateNoticeApi = {
  fetchUpdate,
  checkUpdateNow,
  dismissUpdate,
  setUpdateEnabled,
  openExternalLink,
};

export interface UpdateNotice {
  /** 상단 막대 아래의 알림 줄(새 버전이 있을 때만 보인다). */
  banner: HTMLElement;
  /** 화면 맨 아래 줄: 버전, 지금 확인, 알림 켜고 끄기. */
  footer: HTMLElement;
}

/**
 * 새 버전 알림(docs/install-and-run.md 1단계). 시작할 때와 창으로 돌아왔을 때(성공 뒤 6시간에 한 번) hub에 묻는다. 새 버전이 있으면 "받기"(그 버전의 설치 파일)·
 * "나중에"(그 버전은 다시 알리지 않음 — hub가 기억한다)·"알림 끄기"를 보인다. 받기·설치는 사용자가 한다 — 앱은 알리기만 한다.
 */
export function createUpdateNotice(
  options: { api?: UpdateNoticeApi } = {},
): UpdateNotice {
  const api = options.api ?? HUB_API;
  const banner = document.createElement("div");
  banner.className = styles.banner;
  banner.setAttribute("role", "status");
  banner.hidden = true;
  const footer = document.createElement("footer");
  footer.className = styles.footer;
  let state: UpdateState | null = null;
  // "나중에"를 hub에 저장하지 못했을 때도 이 창에서는 바로 숨긴다(다시 열면 hub의 값을 따른다).
  let dismissedHere: string | null = null;
  let busy = false;
  let lastSuccess = 0;
  let retryMs = RETRY_FIRST_MS;
  let retryTimer: number | undefined;
  // 설정을 바꿀 때마다 올리는 순번. 그 전에 시작한 조회의 응답이 늦게 와도 바뀐 설정(최종 상태)을 덮지 않게 한다.
  let generation = 0;

  function dismissed(): string | null {
    return dismissedHere ?? state?.dismissed ?? null;
  }

  function render(): void {
    banner.hidden = !shouldShowBanner(state, dismissed());
    if (!banner.hidden && state?.latest) {
      const latest = state.latest.version;
      const text = document.createElement("span");
      text.className = styles.text;
      text.textContent = bannerText(state);
      banner.replaceChildren(
        text,
        createButton({
          label: "받기",
          onClick: () => openDownload(api, state),
        }),
        createButton({
          label: "나중에",
          onClick: () => {
            dismissedHere = latest;
            render();
            void change(() => api.dismissUpdate(latest));
          },
        }),
        linkButton(
          "알림 끄기",
          () => void change(() => api.setUpdateEnabled(false)),
        ),
      );
    } else {
      banner.replaceChildren();
    }
    if (state === null) {
      footer.replaceChildren();
      return;
    }
    const label = document.createElement("span");
    label.textContent = footerText(state);
    const parts: HTMLElement[] = [label];
    if (state.supported) {
      // 켜고 끄기는 항상 보인다(새 버전이 없을 때도 끌 수 있게). 켜져 있으면 "지금 확인"도.
      if (state.enabled) {
        parts.push(
          linkButton(
            "지금 확인",
            () => void change(() => api.checkUpdateNow()),
          ),
        );
      }
      parts.push(
        linkButton(
          state.enabled ? "알림 끄기" : "새 버전 알림 켜기",
          () => void change(() => api.setUpdateEnabled(!state?.enabled)),
        ),
      );
      for (const button of parts.slice(1)) {
        (button as HTMLButtonElement).disabled = busy;
      }
    }
    footer.replaceChildren(...parts);
  }

  async function change(action: () => Promise<UpdateState>): Promise<void> {
    generation++;
    busy = true;
    render();
    try {
      state = await action();
      dismissedHere = null; // hub가 기억한 값을 따른다
    } catch {
      // hub에 닿지 못했거나 저장하지 못했다 — 지금 보이는 것을 그대로 둔다("나중에"는 이 창에서만 숨긴 채로)
    }
    busy = false;
    render();
  }

  async function refresh(): Promise<void> {
    window.clearTimeout(retryTimer);
    const started = generation;
    let next: UpdateState;
    try {
      next = await api.fetchUpdate();
    } catch {
      // hub가 아직 뜨지 않았거나 닿지 못했다 — 짧게 기다렸다 다시 묻는다(성공할 때까지 간격을 늘린다).
      retryTimer = window.setTimeout(() => void refresh(), retryMs);
      retryMs = Math.min(retryMs * 2, RETRY_MAX_MS);
      return;
    }
    lastSuccess = Date.now();
    retryMs = RETRY_FIRST_MS;
    if (started !== generation) {
      return; // 그사이 설정을 바꿨다 — 그 응답이 최종 상태다
    }
    state = next;
    render();
  }

  void refresh();
  // 창으로 돌아올 때 마지막으로 받은 지 오래됐으면 다시 묻는다(앱이 떠 있는 동안 내내 — 해제하지 않는다).
  onReturn(() => {
    if (lastSuccess > 0 && Date.now() - lastSuccess >= REFRESH_MS) {
      void refresh();
    }
  });
  return { banner, footer };
}
