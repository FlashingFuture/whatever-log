import styles from "./NoticeList.module.css";

export interface Notice {
  title: string;
  detail: string;
}

/** 손볼 것의 목록(홈 "손볼 것" — 알림 에이전트 멈춤, 동기화 오류). 노란 바탕의 굵은 제목과 풀어 쓴 안내. 비어 있으면 부르는 쪽이 자리를 뺀다. */
export function createNoticeList(notices: readonly Notice[]): HTMLElement {
  const list = document.createElement("ul");
  list.className = styles.list;
  for (const notice of notices) {
    const item = document.createElement("li");
    item.className = styles.item;
    const title = document.createElement("strong");
    title.className = styles.title;
    title.textContent = notice.title;
    const detail = document.createElement("p");
    detail.className = styles.detail;
    detail.textContent = notice.detail;
    item.append(title, detail);
    list.append(item);
  }
  return list;
}
