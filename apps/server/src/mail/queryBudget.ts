/** 한 실행의 D1 쿼리 수 세기와 나눠 묻기 — 발송(`dispatch.ts`)이 무료 요금제의 실행당 쿼리 한도 안에서 돌게. */
import type { Db, Statement } from "../db.ts";

/** 한 쿼리에 묶는 값의 수(D1은 문장당 바인딩 100개까지). */
export const IN_CHUNK = 90;

/**
 * 쿼리 수를 세는 DB. 무료 요금제의 D1은 Worker 호출 한 번에 쿼리 50회까지라(batch는 한 번), 발송은 예산(`LIMITS.queriesPerRun`) 안에서만 하고
 * 남은 것은 다음 실행(10분 뒤)에 넘긴다.
 */
export function counting(db: Db): { db: Db; used: () => number } {
  let used = 0;
  const wrap = (statement: Statement): Statement => ({
    bind: (...values) => wrap(statement.bind(...values)),
    run: () => {
      used += 1;
      return statement.run();
    },
    first: <T>() => {
      used += 1;
      return statement.first<T>();
    },
    all: <T>() => {
      used += 1;
      return statement.all<T>();
    },
  });
  return {
    db: {
      prepare: (sql) => wrap(db.prepare(sql)),
      batch: (statements) => {
        used += 1;
        return db.batch(statements);
      },
    },
    used: () => used,
  };
}

export function chunks<T>(items: T[], size: number): T[][] {
  const out: T[][] = [];
  for (let i = 0; i < items.length; i += size)
    out.push(items.slice(i, i + size));
  return out;
}
