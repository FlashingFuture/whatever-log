/** 회고 저장 하나의 결과(hub의 응답). */
export interface ReflectionSaved {
  reflection: string | null;
  reflection_updated_at: string | null;
}

/** 화면을 떠난 뒤에 실패한 저장 — 그날 보고서를 다시 열면 글을 되살리고 실패를 보인다. */
export interface ReflectionFailure {
  text: string;
  error: unknown;
}

export type SaveReflection = (
  day: string,
  reflection: string | null,
) => Promise<ReflectionSaved>;

export interface ReflectionSaves {
  /** 그날의 앞선 저장이 끝난 뒤 보낸다(성공·실패와 무관하게 순서대로). 빈 글은 지움(null)으로 보낸다. */
  save: (day: string, text: string) => Promise<ReflectionSaved>;
  /** 그날 맡긴 저장이 모두 끝나면 풀린다 — 보고서를 다시 열 때 이것을 기다린 뒤 조회해야 방금 맡긴 글이 보인다. */
  settled: (day: string) => Promise<void>;
  /** 그날 마지막으로 끝난 저장이 실패였으면 그 글과 사유를 꺼낸다(꺼내면 지운다). 성공한 저장이 뒤따르면 지워진다. */
  takeFailure: (day: string) => ReflectionFailure | undefined;
}

/**
 * 날짜마다 회고 저장을 한 줄로 세운다. hub는 요청을 나란히 처리하고 회고는 조건 없이 덮어쓰므로 겹쳐 보내면 먼저 보낸 글이 나중에 저장될 수 있다 —
 * 회고 편집기는 화면을 떠나면 사라지므로(돌아오면 새로 만든다) 이 줄은 편집기 밖, 앱 전체에 하나 둔다. 화면을 떠난 뒤에 실패한 글도 여기 남겨,
 * 다시 열었을 때 되살려 보인다(사용자가 일으킨 저장의 실패는 화면에 — docs/ui.md 8). 통신(send)은 주입한다 — main.ts가 하나 만들어 보고서 화면에 넘긴다.
 */
export function createReflectionSaves(send: SaveReflection): ReflectionSaves {
  const lastByDay = new Map<string, Promise<unknown>>();
  const failures = new Map<string, ReflectionFailure>();

  return {
    save(day, text) {
      const previous = lastByDay.get(day) ?? Promise.resolve();
      const request = previous
        .catch(() => undefined)
        .then(() => send(day, text.trim() === "" ? null : text));
      lastByDay.set(day, request);
      request.then(
        () => {
          failures.delete(day);
        },
        (error: unknown) => {
          failures.set(day, { text, error });
        },
      );
      void request
        .catch(() => undefined)
        .then(() => {
          if (lastByDay.get(day) === request) {
            lastByDay.delete(day);
          }
        });
      return request;
    },
    async settled(day) {
      // 기다리는 사이에 새로 맡긴 저장이 있으면 그것도 기다린다.
      for (
        let last = lastByDay.get(day);
        last !== undefined;
        last = lastByDay.get(day)
      ) {
        await last.catch(() => undefined);
      }
    },
    takeFailure(day) {
      const failure = failures.get(day);
      failures.delete(day);
      return failure;
    },
  };
}
