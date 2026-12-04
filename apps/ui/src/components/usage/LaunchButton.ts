import { fetchLaunchable, launchProcess } from "../../api";
import { errorText } from "../../lib/errorText";
import { createButton } from "../common/Button";
import { showToast } from "../common/Toast";
import styles from "./LaunchButton.module.css";

/**
 * 기록된 프로그램을 바로 띄우는 "실행" 단추(docs/home-alerts-and-launch.md 4단계). hub가 실행할 수 있다고 한 이름에만 나타나고(경로를 모르거나
 * 지워진 프로그램에 누를 수 없는 단추를 그리지 않는다), 확인하는 동안과 실행할 수 없는 이름이면 빈 자리다. 요청을 보내면 토스트로 알리고, 실패는 단추 옆에
 * 글로 남긴다(토스트는 읽고 무언가 해야 하는 내용에 쓰지 않는다).
 */
export function createLaunchButton(process: string): HTMLElement {
  const root = document.createElement("span");
  root.className = styles.launch;

  void fetchLaunchable()
    .then((names) => {
      if (!names.includes(process)) {
        return;
      }
      const problem = document.createElement("span");
      problem.className = styles.problem;
      problem.setAttribute("role", "status");
      const button = createButton({
        label: "실행",
        onClick: async () => {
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
        },
      });
      button.title = `${process} 실행`;
      root.append(button, problem);
    })
    // 목록을 못 받으면(hub가 아직 안 떴거나 옛 hub) 단추 없이 둔다 — 실행은 덤이라 화면의 나머지는 그대로다.
    .catch(() => undefined);
  return root;
}
