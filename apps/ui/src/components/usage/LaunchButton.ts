import {
  fetchLaunchable,
  launchProcess,
  openSite,
  setLaunchHidden,
} from "../../api";
import { errorText } from "../../lib/errorText";
import { settleWithin } from "../../lib/settle";
import { createButton } from "../common/Button";
import { createIconButton } from "../common/IconButton";
import { showToast } from "../common/Toast";
import styles from "./LaunchButton.module.css";

export interface LaunchButtonOptions {
  /** 아이콘(▶)만 있는 작은 단추 — 차트 칸·알림 카드처럼 자리가 좁은 곳. 기본은 "실행" 글자 단추. */
  compact?: boolean;
  /**
   * 15초 갱신으로 단추가 다시 그려져도 포커스가 같은 단추로 이어지게 하는 키(PeriodView의 data-focus-key). 같은 프로세스가 차트 칸과 알림 카드에
   * 함께 나올 수 있으니 자리를 구분해서 준다. 한 번만 그려지는 자리(프로세스 상세)는 없어도 된다.
   */
  focusKey?: string;
}

// 화면을 그릴 때 실행 가능 목록을 기다려 주는 최대 시간. 이보다 늦으면 마지막으로 받은 목록으로 그린다(사이트 목록과 같은 방식).
const LAUNCHABLE_GRACE_MS = 300;

/**
 * 기록된 프로그램을 바로 띄우는 "실행" 단추(docs/hub.md "화면에서 바로 실행하기"). hub가 실행할 수 있다고 한 이름(`fetchLaunchable`)에만 쓴다 —
 * 경로를 모르거나 지워진 프로그램에 누를 수 없는 단추를 그리지 않게. 요청을 보내면 토스트로 알리고, 실패는 단추 옆에 글로 남긴다(토스트는 읽고 무언가
 * 해야 하는 내용에 쓰지 않는다).
 */
export function createLaunchButton(
  process: string,
  options: LaunchButtonOptions = {},
): HTMLElement {
  return createRequestButton(
    {
      request: () => launchProcess(process),
      name: `${process} 실행`,
      label: "실행",
      sent: `${process} 실행을 요청했어요.`,
      failed: "화면 서버에 닿지 못해 실행하지 못했어요.",
    },
    options,
  );
}

/**
 * 목표에 연결한 사이트를 그 브라우저로 여는 단추(▶). 브라우저가 실행할 수 있는 것(`fetchLaunchable`)일 때만 쓴다 — hub도 연결한 사이트·실행할 수 있는
 * 브라우저만 연다. 동작은 실행 단추와 같다(토스트로 알리고, 실패는 단추 옆에 글로).
 */
export function createSiteOpenButton(
  browser: string,
  domain: string,
  options: LaunchButtonOptions = {},
): HTMLElement {
  return createRequestButton(
    {
      request: () => openSite(browser, domain),
      name: `${domain}을(를) ${browser}로 열기`,
      label: "열기",
      sent: `${browser}로 ${domain}을(를) 열었어요.`,
      failed: "화면 서버에 닿지 못해 사이트를 열지 못했어요.",
    },
    options,
  );
}

interface RequestButtonText {
  request: () => Promise<void>;
  /** 단추의 이름(아이콘 단추의 aria-label, 글자 단추의 title). */
  name: string;
  /** 글자 단추의 글. */
  label: string;
  /** 요청을 보냈을 때의 토스트. */
  sent: string;
  /** hub가 사유를 주지 않은 실패의 문장. */
  failed: string;
}

/** 누르면 hub에 요청 하나를 보내는 단추(실행·사이트 열기): 보내는 동안 잠그고, 보내면 토스트, 실패는 단추 옆에 글로 남긴다. */
function createRequestButton(
  text: RequestButtonText,
  options: LaunchButtonOptions,
): HTMLElement {
  const root = document.createElement("span");
  root.className = options.compact
    ? `${styles.launch} ${styles.compact}`
    : styles.launch;
  const problem = document.createElement("span");
  problem.className = styles.problem;
  problem.setAttribute("role", "status");

  const launch = async (button: HTMLButtonElement): Promise<void> => {
    button.disabled = true;
    problem.textContent = "";
    try {
      await text.request();
      showToast(text.sent);
    } catch (error) {
      problem.textContent = errorText(error, text.failed);
    } finally {
      button.disabled = false;
    }
  };
  const button = options.compact
    ? createIconButton({
        icon: "play",
        label: text.name,
        onClick: (pressed) => void launch(pressed),
      })
    : createButton({
        label: text.label,
        onClick: (pressed) => void launch(pressed),
      });
  if (!options.compact) {
    button.title = text.name;
  }
  if (options.focusKey !== undefined) {
    button.dataset.focusKey = options.focusKey;
  }
  root.append(button, problem);
  return root;
}

/**
 * 프로세스 상세의 실행 자리(한 번만 그려지는 곳): hub에 물어본 뒤 실행할 수 있으면 "실행"과 "실행 목록에서 숨기기"를, 사용자가 숨긴 프로세스면
 * "실행 단추 다시 보이기"를 채운다. 숨기면 차트 칸·알림 카드의 ▶도 다음 갱신부터 사라진다(실행 단추만 — 기록·목표에는 영향이 없다).
 * 목록을 못 받으면 빈 자리로 둔다.
 */
export function createLaunchSlot(process: string): HTMLElement {
  const slot = document.createElement("span");
  slot.className = styles.slot;

  const render = (state: "shown" | "hidden" | "none"): void => {
    slot.replaceChildren();
    if (state === "none") {
      return;
    }
    const problem = document.createElement("span");
    problem.className = styles.problem;
    problem.setAttribute("role", "status");
    const toggle = createButton({
      label:
        state === "shown" ? "실행 목록에서 숨기기" : "실행 단추 다시 보이기",
      variant: "link",
    });
    toggle.classList.add(styles.toggle);
    toggle.addEventListener("click", async () => {
      toggle.disabled = true;
      problem.textContent = "";
      try {
        await setLaunchHidden(process, state === "shown");
        // 다음 갱신의 목록 조회가 늦어 마지막 목록을 쓰더라도 방금 저장한 상태를 따르게 한다.
        rememberLaunchVisibility(process, state === "shown");
        const next = state === "shown" ? "hidden" : "shown";
        render(next);
        // 단추가 바뀌어 포커스를 잃지 않게 새 토글로 옮긴다.
        slot.querySelector<HTMLElement>(`.${styles.toggle}`)?.focus();
      } catch (error) {
        problem.textContent = errorText(
          error,
          "화면 서버에 닿지 못해 바꾸지 못했어요.",
        );
        toggle.disabled = false;
      }
    });
    if (state === "shown") {
      slot.append(createLaunchButton(process));
    }
    slot.append(toggle, problem);
  };

  void fetchLaunchable()
    .then((launchable) =>
      render(
        launchable.processes.includes(process)
          ? "shown"
          : launchable.hidden.includes(process)
            ? "hidden"
            : "none",
      ),
    )
    // 목록을 못 받으면(hub가 아직 안 떴거나 옛 hub) 단추 없이 둔다 — 실행은 덤이라 화면의 나머지는 그대로다.
    .catch(() => undefined);
  return slot;
}

// 마지막으로 받은 실행 가능 목록. 목록이 늦게 오는 렌더는 이것으로 그리고, 늦게 온 목록은 다음 렌더(15초 갱신)에 쓰인다.
let lastLaunchable: ReadonlySet<string> = new Set();

/** 숨기기·다시 보이기를 저장했으면 마지막 목록에도 반영한다(다음 조회가 늦어도 ▶가 저장한 상태를 따르게). */
function rememberLaunchVisibility(process: string, hidden: boolean): void {
  const next = new Set(lastLaunchable);
  if (hidden) {
    next.delete(process);
  } else {
    next.add(process);
  }
  lastLaunchable = next;
}

/**
 * 실행할 수 있는 이름들(한 화면을 그릴 때 한 번 부른다). 화면의 주 내용이 이 목록 때문에 늦어지지 않게 최대 LAUNCHABLE_GRACE_MS만 기다리고, 그보다
 * 늦으면 마지막으로 받은 목록을 쓴다. 못 받으면 마지막 목록(처음이면 빈 목록) — 단추만 빠지고 화면은 그대로다.
 */
export async function loadLaunchable(): Promise<ReadonlySet<string>> {
  const request = fetchLaunchable().then(
    (launchable) => {
      // 숨긴 프로세스(`hidden`)에는 ▶를 그리지 않는다.
      lastLaunchable = new Set(launchable.processes);
      return lastLaunchable;
    },
    () => lastLaunchable,
  );
  return (await settleWithin(request, LAUNCHABLE_GRACE_MS)) ?? lastLaunchable;
}
