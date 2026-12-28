import type { Db } from "../db.ts";
import { registerDevice } from "./devices.ts";
import type { ProgressEntry, ProgressKey } from "./progressInput.ts";

export type PutProgressResult =
  | { ok: true; accepted: number; ignoredGoalIds: string[] }
  | { ok: false; code: "too_many_devices" | "device_deleted"; message: string };

/**
 * 이 기기의 (목표, 날짜) 줄들을 덮어쓴다. 없거나 삭제된 목표는 저장하지 않고 ignoredGoalIds로 알린다(다른
 * 기기에서 목표를 지운 직후에 흔히 생긴다). 기기마다 자기 줄만 쓰므로 다른 기기와 충돌하지 않는다.
 * 먼저 기기를 적는다(`registerDevice` — 기기 수 제한도 여기서 본다). 종류를 알리지 않는 옛 앱도 기기 목록에 나오게 하려는 것이다.
 * 적은 뒤 쓰기 전에 그 기기가 지워졌으면 아무 줄도 쓰지 않고 `device_deleted`로 거절한다(다시 보내면 기기가 다시 나타나며 받는다).
 */
export async function putProgress(
  db: Db,
  userId: number,
  deviceId: string,
  entries: ProgressEntry[],
  now: Date,
): Promise<PutProgressResult> {
  const registered = await registerDevice(db, userId, deviceId, null, now);
  if (!registered.ok) return registered;

  const stamp = now.toISOString();
  const upserts = entries.map((entry) =>
    db
      .prepare(
        "INSERT INTO progress (user_id, goal_id, device_id, day, minutes, target_minutes, updated_at) " +
          "SELECT ?, id, ?, ?, ?, ?, ? FROM goals WHERE user_id = ? AND id = ? AND deleted_at IS NULL " +
          // 그사이 다른 기기에서 이 기기를 지웠으면 넣지 않는다(지운 기기의 줄이 남지 않게 — 다음 주기에 다시 나타나며 보낸다).
          "AND EXISTS (SELECT 1 FROM devices WHERE user_id = ? AND id = ? AND deleted_at IS NULL) " +
          "ON CONFLICT(user_id, goal_id, device_id, day) DO UPDATE SET " +
          "minutes = excluded.minutes, target_minutes = excluded.target_minutes, updated_at = excluded.updated_at",
      )
      .bind(
        userId,
        deviceId,
        entry.day,
        entry.minutes,
        entry.targetMinutes,
        stamp,
        userId,
        entry.goalId,
        userId,
        deviceId,
      ),
  );
  // 첫 문장은 "이 기기가 아직 있는가"다(있으면 마지막 동기화 시각을 적어 바뀐 줄이 1이 된다). 줄 쓰기와 한 트랜잭션이라, 기기를 적은 뒤 다른 기기에서
  // 이 기기를 지웠는지를 줄 쓰기와 같은 시점으로 본다(따로 물으면 그사이 다시 나타난 기기를 살아 있다고 보고 있는 목표를 "없는 목표"로 알린다).
  const live = db
    .prepare(
      "UPDATE devices SET last_seen_at = ? WHERE user_id = ? AND id = ? AND deleted_at IS NULL",
    )
    .bind(stamp, userId, deviceId);
  const [check, ...results] = await db.batch([live, ...upserts]);
  // 지워졌으면 줄이 하나도 들어가지 않았다. 그것을 "없는 목표"로 알리면 계약(ignored_goal_ids는 없거나 지운 목표)이 틀어지므로 따로 거절한다 —
  // 에이전트는 이 주기를 실패로 두고 다시 시도하며, 그때 기기가 "다시 나타남"으로 돌아온다.
  if (check.meta.changes === 0) {
    return {
      ok: false,
      code: "device_deleted",
      message:
        "이 기기가 그사이 기기 관리에서 지워졌습니다. 다음 동기화 때 다시 나타납니다.",
    };
  }
  const ignored = new Set<string>();
  results.forEach((result, index) => {
    if (result.meta.changes === 0) ignored.add(entries[index].goalId);
  });
  return {
    ok: true,
    accepted:
      entries.length - results.filter((r) => r.meta.changes === 0).length,
    ignoredGoalIds: [...ignored],
  };
}

/**
 * 이 기기의 (목표, 날짜) 줄들을 지운다. 다른 기기의 줄은 건드리지 않는다. 없는 줄은 조용히 넘어간다(여러 번 보내도 같다).
 * 지운 줄 수를 돌려준다.
 */
export async function removeProgress(
  db: Db,
  userId: number,
  deviceId: string,
  entries: ProgressKey[],
): Promise<number> {
  const results = await db.batch(
    entries.map((entry) =>
      db
        .prepare(
          "DELETE FROM progress WHERE user_id = ? AND device_id = ? AND goal_id = ? AND day = ?",
        )
        .bind(userId, deviceId, entry.goalId, entry.day),
    ),
  );
  return results.reduce((sum, result) => sum + result.meta.changes, 0);
}

export interface DayProgress {
  goal_id: string;
  day: string;
  minutes: number;
  target_minutes: number;
  percent: number;
  devices: number;
}

/**
 * 구간의 목표·날짜별 합산(모든 기기의 분을 더한다). 목표량은 그날 가장 최근에 쓴 기기의 값이다. 같은 시각이면 기기 ID가
 * 큰 쪽으로 정해서, 두 기기가 동시에 다른 값을 올려도 조회마다 결과가 달라지지 않는다. 삭제된 목표는 제외한다.
 */
export async function getProgress(
  db: Db,
  userId: number,
  from: string,
  to: string,
): Promise<DayProgress[]> {
  const { results } = await db
    .prepare(
      "SELECT p.goal_id AS goal_id, p.day AS day, SUM(p.minutes) AS minutes, " +
        "(SELECT t.target_minutes FROM progress t WHERE t.user_id = p.user_id AND t.goal_id = p.goal_id AND t.day = p.day " +
        "ORDER BY t.updated_at DESC, t.device_id DESC LIMIT 1) AS target_minutes, " +
        "COUNT(*) AS devices " +
        "FROM progress p JOIN goals g ON g.user_id = p.user_id AND g.id = p.goal_id AND g.deleted_at IS NULL " +
        "WHERE p.user_id = ? AND p.day >= ? AND p.day <= ? " +
        "GROUP BY p.goal_id, p.day ORDER BY p.day, p.goal_id",
    )
    .bind(userId, from, to)
    .all<{
      goal_id: string;
      day: string;
      minutes: number;
      target_minutes: number;
      devices: number;
    }>();
  return results.map((row) => ({
    goal_id: row.goal_id,
    day: row.day,
    minutes: row.minutes,
    target_minutes: row.target_minutes,
    percent: Math.round((row.minutes * 100) / row.target_minutes),
    devices: row.devices,
  }));
}
