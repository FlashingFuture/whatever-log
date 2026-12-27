// 목표 목록을 화면 전체가 같이 쓰는 저장소. 전략은 docs/ui.md "상태 전략".
//
// 목표 목록은 목표 화면(캐러셀·도구)·목표 관리 모달·연결 구역·알림 구역·프로세스 상세의 목표 연결·목표 설정·보고서 메일이 함께 본다.
// 각자 받아 들고 있으면 한 곳에서 고친 것을 다른 곳이 모른다 — 고치기는 모두 이 저장소를 거치고, 보는 쪽은 구독해서 따라온다.
// 진실은 hub에 있다. 이 저장소는 마지막으로 받은 사본이고 브라우저 저장소에 남기지 않는다(창·탭마다 하나, 서로는 hub의 판 번호로 맞춘다).

import type { Goal, GoalInput } from "../api";
import { createSerialQueue } from "../lib/serialQueue.ts";

/**
 * 목록이 왜 바뀌었는지:
 * - fetched: 조회로 받은 목록이 전과 달랐다(다른 창·동기화가 그사이 고쳤다). 목표 줄 같은 것만 맞추면 된다.
 * - changed: 목표를 고쳤다(이 화면에서, 또는 동기화 창이 알렸다). 연결이 바뀌었을 수 있어 수행 시간도 다시 받는다.
 */
export type GoalsChange = "fetched" | "changed";

/** 이 저장소가 hub와 주고받는 것. 실제로는 `../api`의 함수들을 넣고, 시험과 모음 화면은 가짜를 넣는다. */
export interface GoalsApi {
  fetchGoals(): Promise<Goal[]>;
  createGoal(input: GoalInput): Promise<Goal>;
  /** 최신 목표를 읽어 change를 얹어 저장한다(판이 엇갈리면 다시 읽어 다시 — `api/goals.ts`). 그새 지워졌으면 null. */
  reviseGoal(
    id: number,
    change: (latest: Goal) => GoalInput,
  ): Promise<Goal | null>;
  deleteGoal(id: number): Promise<void>;
}

export interface GoalsStore {
  /** 마지막으로 받은 목록(종료된 목표 포함). 아직 받지 못했으면 null. */
  current(): readonly Goal[] | null;
  /** 목록이 바뀔 때마다 부른다(등록 직후에는 부르지 않는다). 해제 함수를 돌려준다. */
  subscribe(
    listener: (goals: readonly Goal[], cause: GoalsChange) => void,
  ): () => void;
  /**
   * hub에 목록을 묻고, 지금 이 저장소의 목록을 돌려준다. 실패하면 그 오류를 던진다(백그라운드 갱신이면 조용히, 사용자가 연 것이면 알리는 것은 부르는 쪽).
   * 묻는 동안 이 저장소로 고친 것이 있으면 받은 목록은 고치기 전의 것이라 버린다.
   */
  load(): Promise<readonly Goal[]>;
  create(input: GoalInput): Promise<Goal>;
  /** 목표를 고친다. 고치는 저장들은 한 줄에 서서 하나씩 간다 — 앞 저장이 끝난 뒤의 최신 값을 읽고 쓴다(겹쳐 보내 서로를 되돌리지 않게). 그새 지워졌으면 null. */
  revise(id: number, change: (latest: Goal) => GoalInput): Promise<Goal | null>;
  remove(id: number): Promise<void>;
  /** 이 저장소 밖에서 목표가 바뀌었다(동기화 창의 합치기·가져오기) — 다시 받아 "changed"로 알린다. 못 받아도 알린다(실패를 던지지 않는다). */
  invalidate(): Promise<void>;
}

/** 목표 목록 저장소를 만든다. 앱 전체에 하나(main.ts), 시험·모음 화면은 가짜 api로 따로 만든다. */
export function createGoalsStore(api: GoalsApi): GoalsStore {
  let goals: readonly Goal[] | null = null;
  const listeners = new Set<
    (goals: readonly Goal[], cause: GoalsChange) => void
  >();
  const saves = createSerialQueue();
  // 조회마다 번호를 매겨 늦게 온 오래된 응답이 더 새 목록을 덮지 못하게 한다.
  let latestLoad = 0;
  // 이 저장소로 고친 횟수. 조회를 시작한 뒤에 고쳤으면 그 조회의 응답은 고치기 전의 목록이다.
  let writes = 0;
  // 가장 최근에 시작한 조회. 그보다 먼저 시작한 조회는 이것의 결과를 돌려준다(먼저 끝나도 낡은 목록을 주지 않게 — 연결·알림 구역은 받은 목록으로 그린다).
  let latestRequest: Promise<readonly Goal[]> | null = null;
  // 바깥(동기화 창)이 목표를 바꿨다고 알렸는데 아직 "changed"로 알리지 못했다. 다음에 목록을 반영하는 조회가 "changed"로 알린다
  // — 알린 뒤 시작한 다른 조회가 먼저 반영해도 알림이 "fetched"로 바뀌어 사라지지 않게.
  let changePending = false;

  function publish(next: readonly Goal[], cause: GoalsChange): void {
    goals = next;
    for (const listener of [...listeners]) {
      listener(next, cause);
    }
  }

  /**
   * 이 저장소로 고친 결과를 목록에 반영하고 알린다. 목록을 아직 받은 적이 없으면 고친 목표 하나만으로 목록을 만들지 않고(다른 목표가 빠진다)
   * 고친 뒤의 전체 목록을 받아 알린다 — 고친 것이 들어 있다. 그것도 못 받으면 목록 없이 둔다(다음 조회가 채운다).
   */
  async function changed(
    apply: (list: readonly Goal[]) => readonly Goal[],
  ): Promise<void> {
    writes++; // 고치기 전에 시작한 조회의 응답은 반영하지 않는다
    if (goals !== null) {
      publish(apply(goals), "changed");
      return;
    }
    let full: Goal[];
    try {
      full = await api.fetchGoals();
    } catch {
      return;
    }
    writes++; // 이 조회보다 먼저 시작한 조회도 고치기 전의 것이다
    publish(full, "changed");
  }

  function load(): Promise<readonly Goal[]> {
    const ticket = ++latestLoad;
    const writesAtStart = writes;
    const request = (async (): Promise<readonly Goal[]> => {
      const fetched = await api.fetchGoals();
      if (writes !== writesAtStart) {
        // 묻는 동안 이 저장소로 고쳤다 — 받은 것은 고치기 전의 목록이고, 저장소의 목록이 고친 뒤의 것이다.
        return goals ?? fetched;
      }
      if (ticket !== latestLoad && latestRequest !== null) {
        return latestRequest;
      }
      if (changePending) {
        changePending = false;
        publish(fetched, "changed");
      } else if (
        goals === null ||
        JSON.stringify(goals) !== JSON.stringify(fetched)
      ) {
        publish(fetched, "fetched");
      }
      return fetched;
    })();
    latestRequest = request;
    return request;
  }

  return {
    current: () => goals,
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    load,
    async create(input) {
      const created = await api.createGoal(input);
      await changed((list) => [...list, created]);
      return created;
    },
    revise: (id, change) =>
      saves(async () => {
        const saved = await api.reviseGoal(id, change);
        await changed((list) => {
          const others = list.filter((goal) => goal.id !== id);
          if (saved === null) {
            return others;
          }
          return list.some((goal) => goal.id === id)
            ? list.map((goal) => (goal.id === id ? saved : goal))
            : [...others, saved];
        });
        return saved;
      }),
    // 지우기도 같은 줄에 선다 — 진행 중인 수정이 지운 뒤에 끝나 목표를 목록에 되살리지 않게.
    remove: (id) =>
      saves(async () => {
        await api.deleteGoal(id);
        await changed((list) => list.filter((goal) => goal.id !== id));
      }),
    async invalidate() {
      changePending = true;
      // 새로 묻는다 — 먼저 시작한 조회는 바뀌기 전의 것이라 이 조회의 결과를 받는다.
      try {
        await load();
      } catch {
        // 아래에서 알린다
      }
      if (changePending && goals !== null) {
        // 다시 받지 못했다(hub가 잠깐 답하지 않음, 그사이 이 저장소로 고침). 그래도 보는 쪽이 수행 시간을 다시 받게 지금 목록으로 알린다 —
        // 목록은 그 화면들의 다음 조회가 맞춘다. 아직 목록을 받은 적이 없으면 다음 조회가 "changed"로 알린다.
        changePending = false;
        publish(goals, "changed");
      }
    },
  };
}
