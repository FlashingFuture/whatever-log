import { fetchLaunchable, launchProcess } from "../../api";
import { errorText } from "../../lib/errorText";
import { createButton } from "../common/Button";
import { createIconButton } from "../common/IconButton";
import { showToast } from "../common/Toast";
import styles from "./LaunchButton.module.css";

export interface LaunchButtonOptions {
  /** 아이콘(▶)만 있는 작은 단추 — 차트 칸·알림 카드처럼 자리가 좁은 곳. 기본은 "실행" 글자 단추. */
  compact?: boolean;
}

/**
 * 기록된 프로그램을 바로 띄우는 "실행" 단추(docs/home-alerts-and-launch.md 4단계). hub가 실행할 수 있다고 한 이름(`fetchLaunchable`)에만 쓴다 —
 * 경로를 모르거나 지워진 프로그램에 누를 수 없는 단추를 그리지 않게. 요청을 보내면 토스트로 알리고, 실패는 단추 옆에 글로 남긴다(토스트는 읽고 무언가
 * 해야 하는 내용에 쓰지 않는다).
 */
export function createLaunchButton(
  process: string,
  options: LaunchButtonOptions = {},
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
      await launchProcess(process);
      showToast(`${process} 실행을 요청했어요.`);
    } catch (error) {
      problem.textContent = errorText(
        error,
        "hub에 닿지 못해 실행하지 못했어요.",
      );
    } finally {
      button.disabled = false;
    }
  };
  const button = options.compact
    ? createIconButton({
        icon: "play",
        label: `${process} 실행`,
        onClick: (pressed) => void launch(pressed),
      })
    : createButton({
        label: "실행",
        onClick: (pressed) => void launch(pressed),
      });
  if (!options.compact) {
    button.title = `${process} 실행`;
  }
  root.append(button, problem);
  return root;
}

/** 실행할 수 있는지 hub에 물어본 뒤, 그렇다면 단추를 채우는 자리(프로세스 상세처럼 한 번만 그려지는 곳). 목록을 못 받으면 빈 자리로 둔다. */
export function createLaunchSlot(process: string): HTMLElement {
  const slot = document.createElement("span");
  void fetchLaunchable()
    .then((names) => {
      if (names.includes(process)) {
        slot.append(createLaunchButton(process));
      }
    })
    // 목록을 못 받으면(hub가 아직 안 떴거나 옛 hub) 단추 없이 둔다 — 실행은 덤이라 화면의 나머지는 그대로다.
    .catch(() => undefined);
  return slot;
}

/** 실행할 수 있는 이름들을 받아 둔다(한 화면을 그릴 때 한 번). 못 받으면 빈 목록 — 단추만 빠지고 화면은 그대로다. */
export async function loadLaunchable(): Promise<ReadonlySet<string>> {
  try {
    return new Set(await fetchLaunchable());
  } catch {
    return new Set();
  }
}
