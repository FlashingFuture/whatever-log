import { fetchSyncStatus, type SyncStatus } from "../../api";
import type { RefreshEnv } from "../../lib/refresh";
import { chipFor, pollIntervalMs, type Tone } from "../../lib/syncStatus";
import { closePopoverFor, togglePopover } from "../common/Popover";
import { browserRefreshEnv } from "../common/Refresh";
import styles from "./SyncStatusChip.module.css";

export interface SyncStatusChip {
  element: HTMLElement;
  /** 지금 상태를 다시 묻는다(동기화를 막 켰거나 적용했을 때). */
  refresh: () => Promise<void>;
  /** 로그인한 동안만 상태를 주기적으로 묻는다. false면 멈추고 칩을 숨긴다. */
  setActive: (active: boolean) => void;
  destroy: () => void;
}

export interface SyncStatusChipOptions {
  /** 테스트·미리보기가 바꿀 수 있다. */
  fetchStatus?: () => Promise<SyncStatus>;
  now?: () => Date;
  setTimer?: (callback: () => void, ms: number) => () => void;
  /** 보이는지와 그 바뀜(숨은 동안은 묻지 않는다 — lib/refresh의 규칙). */
  refreshEnv?: Pick<RefreshEnv, "isVisible" | "onVisibilityChange">;
}

const TONE_CLASS: Record<Tone, string> = {
  neutral: styles.neutral,
  good: styles.good,
  warn: styles.warn,
  bad: styles.bad,
};

/**
 * 상단 막대의 동기화 상태 칩("동기화됨 · 5분 전", "에이전트 멈춤", "동기화 오류" …). 상태를 주기적으로 묻고(정상 30초, 문제 15초),
 * 동기화를 켜지 않았거나 상태를 읽지 못하면 아무것도 그리지 않는다 — 동기화를 안 쓰는 사람에게 상태를 들이밀지 않고, hub가 꺼져도
 * 이 칩이 오류를 띄우지 않는다(그 상황은 계정 영역이 이미 알린다).
 *
 * 색에만 기대지 않도록 글자와 함께 보여 주고(톤 앞의 점은 장식), 자세한 안내(무엇을 하면 되는지)는 마우스를 올리면 나온다.
 * 상태는 이 칩 안의 일시적 값이라 저장소가 필요 없다(docs/ui.md).
 */
export function createSyncStatusChip(
  options: SyncStatusChipOptions = {},
): SyncStatusChip {
  const fetchStatus = options.fetchStatus ?? fetchSyncStatus;
  const now = options.now ?? (() => new Date());
  const visibility = options.refreshEnv ?? browserRefreshEnv;
  const setTimer =
    options.setTimer ??
    ((callback, ms) => {
      const id = setTimeout(callback, ms);
      return () => clearTimeout(id);
    });

  // 키보드로도 자세한 안내를 볼 수 있게 칩 자체가 버튼이다(누르면 팝업). 마우스를 올리면 나오는 title은 보조일 뿐이다.
  const element = document.createElement("button");
  element.type = "button";
  element.className = styles.chip;
  element.setAttribute("aria-haspopup", "dialog");
  element.setAttribute("aria-expanded", "false");
  element.hidden = true;

  const detail = document.createElement("div");
  detail.className = styles.detail;
  const detailText = document.createElement("p");
  detail.append(detailText);
  element.addEventListener("click", () => {
    togglePopover(element, detail, "동기화 상태 안내");
  });

  let active = false;
  let ticket = 0;
  let cancelTimer: (() => void) | null = null;
  let current: SyncStatus | null = null;

  function render(): void {
    const chip = active && current ? chipFor(current, now()) : null;
    if (chip === null) {
      closePopoverFor(element); // 칩이 연 팝업만 닫는다(계정 메뉴 등 다른 팝업은 건드리지 않는다)
      element.hidden = true;
      element.textContent = "";
      element.removeAttribute("title");
      detailText.textContent = "";
      return;
    }
    element.hidden = false;
    element.className = `${styles.chip} ${TONE_CLASS[chip.tone]}`;
    element.textContent = chip.label;
    element.title = chip.detail;
    // 팝업이 열려 있어도 상태가 바뀌면 안내 글도 따라 바뀐다. 스크린 리더는 칩의 글자(label)와 안내를 함께 읽는다.
    detailText.textContent = chip.detail;
    element.setAttribute("aria-label", `${chip.label}. ${chip.detail}`);
  }

  function schedule(): void {
    cancelTimer?.();
    cancelTimer = null;
    // 숨은 동안은 다음 물음을 걸지 않는다 — 다시 보이면 바로 묻는다(아래 onVisibilityChange).
    if (!active || !visibility.isVisible()) {
      return;
    }
    cancelTimer = setTimer(() => {
      cancelTimer = null;
      void refresh();
    }, pollIntervalMs(current));
  }

  async function refresh(): Promise<void> {
    if (!active) {
      return;
    }
    const mine = ++ticket;
    try {
      const loaded = await fetchStatus();
      if (mine === ticket && active) {
        current = loaded;
      }
    } catch {
      // 상태를 읽지 못해도(hub가 꺼짐 등) 칩이 오류를 띄우지는 않는다. 직전 값을 그대로 두고 다시 묻는다.
    }
    if (mine === ticket) {
      render();
      schedule();
    }
  }

  const offVisibility = visibility.onVisibilityChange(() => {
    // 숨으면 걸어 둔 다음 물음을 거둔다 — 숨은 동안 묻지 않고, 돌아오면 남은 타이머를 기다리지 않고 바로 묻는다.
    if (!visibility.isVisible()) {
      cancelTimer?.();
      cancelTimer = null;
      return;
    }
    if (active && cancelTimer === null) {
      void refresh();
    }
  });

  return {
    element,
    refresh,
    setActive(next) {
      if (next === active) {
        return;
      }
      active = next;
      ticket += 1; // 진행 중이던 요청의 응답은 버린다
      if (active) {
        void refresh();
      } else {
        cancelTimer?.();
        cancelTimer = null;
        current = null;
        render();
      }
    },
    destroy() {
      active = false;
      ticket += 1;
      cancelTimer?.();
      offVisibility();
      element.remove();
    },
  };
}
