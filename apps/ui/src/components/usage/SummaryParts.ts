// 요약(목표 화면의 UsageSummary, 프로세스 상세의 ProcessSummary)이 함께 쓰는 칸 조각.

import { formatDuration } from "../../lib/format";
import { createRouteLink } from "../../router/router";
import { createButton } from "../common/Button";
import { createProcessIcon, createSiteIcon } from "./ProcessIcon";
import styles from "./UsageSummary.module.css";

/** 요약의 틀(`요약`이라는 이름의 영역). 칸은 부르는 쪽이 넣는다. */
export function createSummaryFrame(): HTMLElement {
  const container = document.createElement("section");
  container.className = styles.summary;
  container.setAttribute("aria-label", "요약");
  return container;
}

/** 요약의 한 칸: 흐린 라벨, 큰 값, (있으면) 흐린 설명. */
export function createStat(
  label: string,
  value: Node,
  detail?: string,
): HTMLElement {
  const block = document.createElement("div");
  block.className = styles.stat;

  const labelElement = document.createElement("div");
  labelElement.className = styles.label;
  labelElement.textContent = label;

  const valueElement = document.createElement("div");
  valueElement.className = styles.value;
  valueElement.append(value);

  block.append(labelElement, valueElement);
  if (detail) {
    block.append(createStatDetail(detail));
  }
  return block;
}

/** 칸 아래의 흐린 설명 한 줄(값 없이 설명만 둘 때도 쓴다). */
export function createStatDetail(detail: string): HTMLElement {
  const detailElement = document.createElement("div");
  detailElement.className = styles.detail;
  detailElement.textContent = detail;
  return detailElement;
}

/** 값 자리에 넣을 글 한 조각. */
export function createStatText(value: string): HTMLSpanElement {
  const span = document.createElement("span");
  span.textContent = value;
  return span;
}

/** 한 쪽의 "라벨 시간"(예: 전체 1시간 15분). 시간은 굵게, 라벨은 흐리게. */
function timePart(label: string, seconds: number | null): HTMLElement {
  const part = document.createElement("span");
  part.className = styles.timePart;
  const labelElement = document.createElement("span");
  labelElement.className = styles.timeLabel;
  labelElement.textContent = label;
  const value = document.createElement("span");
  value.className = styles.timeValue;
  value.textContent = seconds === null ? "-" : formatDuration(seconds);
  part.append(labelElement, " ", value);
  return part;
}

/** `라벨 시간 | 라벨 시간` 한 줄(예: 전체 1시간 | 현 기기 30분). 좁으면 칸 사이에서 줄이 바뀐다. 시간을 모르면 null("-"). */
export function createTimePair(
  parts: readonly { label: string; seconds: number | null }[],
): HTMLElement {
  const value = document.createElement("span");
  value.className = styles.timePair;
  parts.forEach((part, index) => {
    if (index > 0) {
      const separator = document.createElement("span");
      separator.className = styles.timeSeparator;
      separator.setAttribute("aria-hidden", "true");
      separator.textContent = "|";
      value.append(separator);
    }
    value.append(timePart(part.label, part.seconds));
  });
  return value;
}

/**
 * 프로세스·사이트로 가는 링크(아이콘과 이름). 사이트면 도메인을 이름으로 보이고, 눌러서 가는 곳은 그 사이트를 본 브라우저의 상세다.
 * 이름은 OS·웹에서 온 값이라 textContent로 넣는다.
 */
export function createTargetLink(target: {
  process: string;
  site?: string | null;
}): HTMLAnchorElement {
  const link = createRouteLink({ name: "process", process: target.process });
  link.className = styles.top;
  link.title = target.site
    ? `${target.site} · ${target.process}`
    : target.process;
  const name = document.createElement("span");
  name.className = styles.topName;
  name.textContent = target.site ?? target.process;
  link.append(
    target.site
      ? createSiteIcon(target.site)
      : createProcessIcon(target.process),
    name,
  );
  return link;
}

/** 요약 맨 아래의 링크 모양 버튼(목표 화면의 "목표 프로세스 관리", 상세의 "프로세스 연결"). */
export function createSummaryAction(
  label: string,
  onClick: () => void,
): HTMLButtonElement {
  const button = createButton({ label, onClick, variant: "link" });
  button.classList.add(styles.manage);
  return button;
}
