// 비동기 작업을 한 번에 하나씩, 맡긴 순서대로 실행하는 줄(lib 층 — DOM·hub를 모른다).

/** 작업을 줄에 맡기고 그 작업의 결과(또는 실패)를 돌려받는다. 앞 작업이 실패해도 뒤 작업은 실행된다. */
export type SerialQueue = <T>(task: () => Promise<T>) => Promise<T>;

/**
 * 같은 대상을 고치는 저장들이 겹치지 않게 줄 세운다(목표 화면: 연결 구역의 저장과 목표 수정 폼의 저장). 겹치면 hub에 도착하는 순서가
 * 뒤바뀌어 나중 저장이 앞 저장을 되돌릴 수 있다 — 줄에 선 작업은 앞 작업이 끝난 뒤에 최신 값을 읽고 쓴다.
 */
export function createSerialQueue(): SerialQueue {
  let tail: Promise<unknown> = Promise.resolve();
  return <T>(task: () => Promise<T>): Promise<T> => {
    const run = tail.then(task, task);
    tail = run.catch(() => undefined);
    return run;
  };
}
