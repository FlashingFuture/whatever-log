import styles from "./ProgressBar.module.css";

/**
 * 달성률 막대: 칸은 흐린 회색, 채움은 포인트색이고 100%에서 멈춘다(넘친 만큼은 옆의 글자로 보인다). 목표 화면의 요약과 홈의 목표 카드가 같이 쓴다.
 * 스크린 리더에는 progressbar로, 값은 넘친 % 그대로 읽힌다.
 */
export function createProgressBar(label: string, percent: number): HTMLElement {
  const track = document.createElement("div");
  track.className = styles.track;
  track.setAttribute("role", "progressbar");
  track.setAttribute("aria-label", label);
  track.setAttribute("aria-valuemin", "0");
  track.setAttribute("aria-valuemax", "100");
  track.setAttribute(
    "aria-valuenow",
    String(Math.min(100, Math.max(0, percent))),
  );
  track.setAttribute("aria-valuetext", `${percent}%`);
  const fill = document.createElement("div");
  fill.className = styles.fill;
  fill.style.width = `${Math.min(100, Math.max(0, percent))}%`;
  track.append(fill);
  return track;
}
