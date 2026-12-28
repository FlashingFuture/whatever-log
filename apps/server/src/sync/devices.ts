import type { Db } from "../db.ts";

/** 사용자당 동기화할 수 있는 기기 수. 쓰지 않는 기기는 `DELETE /devices/{id}`로 지운다. */
export const MAX_DEVICES = 10;

/** 기기 알리기에서 "있는가 → 넣기"를 되풀이하는 횟수(겹친 요청 때문에 넣지 못한 경우를 가리려고 — 끝없이 돌지 않게). */
const REGISTER_ATTEMPTS = 3;

/** 사용자마다 남겨 두는 지운 기기 줄 수. 그보다 오래 전에 지운 기기는 줄째 지운다(다시 동기화하면 "다시 나타남" 대신 새 기기로 보인다) —
 * 지운 기기는 기기 수 제한에 들지 않아, 무작위 ID를 알리고 지우기를 되풀이하면 끝없이 쌓이기 때문이다. */
const KEPT_DELETED_DEVICES = 20;

/** 기기 이름의 최대 글자 수(사용자가 붙인다 — 목표 이름과 같은 규칙으로 받는다). */
export const DEVICE_NAME_MAX_CHARS = 30;

export type RegisterResult =
  | { ok: true }
  | { ok: false; code: "too_many_devices"; message: string };

export const tooManyDevices = (): RegisterResult => ({
  ok: false,
  code: "too_many_devices",
  message: `기기는 ${MAX_DEVICES}대까지 연결할 수 있습니다. 쓰지 않는 기기를 지워 주세요.`,
});

/**
 * 기기가 동기화했다고 적는다(마지막 동기화 시각, 종류). 처음 보는 기기는 자리가 있을 때만 더하고, 지운 기기면 "다시 나타남"으로 되살린다.
 * 에이전트가 주기마다 부르고(`PUT /devices/{id}`), 달성 줄을 받을 때도 부른다(종류를 모르는 옛 앱 — kind는 null이면 그대로 둔다).
 */
export async function registerDevice(
  db: Db,
  userId: number,
  deviceId: string,
  kind: string | null,
  now: Date,
): Promise<RegisterResult> {
  const stamp = now.toISOString();
  const refresh = () =>
    db
      .prepare(
        "UPDATE devices SET last_seen_at = ?, kind = COALESCE(?, kind) WHERE user_id = ? AND id = ? AND deleted_at IS NULL",
      )
      .bind(stamp, kind, userId, deviceId)
      .run();
  const insert = () =>
    db
      .prepare(
        "INSERT INTO devices (user_id, id, kind, first_seen_at, last_seen_at) " +
          "SELECT ?, ?, ?, ?, ? WHERE (SELECT COUNT(*) FROM devices WHERE user_id = ? AND deleted_at IS NULL) < ? " +
          "ON CONFLICT(user_id, id) DO UPDATE SET kind = COALESCE(excluded.kind, devices.kind), " +
          "last_seen_at = excluded.last_seen_at, " +
          "reappeared_at = CASE WHEN devices.deleted_at IS NULL THEN devices.reappeared_at ELSE excluded.last_seen_at END, " +
          "deleted_at = NULL",
      )
      .bind(userId, deviceId, kind, stamp, stamp, userId, MAX_DEVICES)
      .run();
  // 있는 기기면 시각만 적는다. 처음 보는 기기이거나 지운 기기면 자리 조건을 붙여 넣는다 — 자리 확인과 쓰기가 한 문장이라, 두 기기가 동시에
  // 마지막 자리를 노려도 D1이 문장을 차례로 처리하므로 하나만 들어간다.
  // 넣지 못했다고 곧 "자리 없음"은 아니다: 같은 기기의 다른 요청(알리기와 달성 줄 쓰기가 겹친 경우 등)이 그사이 이 기기를 넣었거나, 그 뒤 다시
  // 지워 자리가 났을 수 있다. 그래서 "있는가 → 넣기"를 몇 번 되풀이하고, 그래도 못 넣으면 자리가 없는 것이다.
  for (let attempt = 0; attempt < REGISTER_ATTEMPTS; attempt += 1) {
    if ((await refresh()).meta.changes > 0) return { ok: true };
    if ((await insert()).meta.changes > 0) return { ok: true };
  }
  return tooManyDevices();
}

export interface DeviceInfo {
  device_id: string;
  /** 기기 종류(`windows` 등). 종류를 알리기 전의 옛 앱이면 null. */
  kind: string | null;
  /** 사용자가 붙인 이름. 없으면 null. */
  name: string | null;
  first_seen_at: string;
  /** 마지막으로 동기화한 시각. */
  last_seen_at: string;
  /** 지운 뒤 다시 동기화한 시각. 지운 적이 없거나 그 뒤 다시 지웠으면 null. */
  reappeared_at: string | null;
  /** 이 기기가 달성도를 마지막으로 보낸 시각(보낸 적이 없으면 마지막 동기화 시각 — 옛 앱이 이 칸을 늘 문자열로 읽는다). */
  last_sent_at: string;
  /** 서버에 있는 이 기기의 달성 줄(목표·날짜) 수. */
  rows: number;
}

const DEVICE_COLUMNS =
  "d.id AS device_id, d.kind AS kind, d.name AS name, d.first_seen_at AS first_seen_at, d.last_seen_at AS last_seen_at, " +
  "d.reappeared_at AS reappeared_at, COALESCE(MAX(p.updated_at), d.last_seen_at) AS last_sent_at, COUNT(p.day) AS rows " +
  "FROM devices d LEFT JOIN progress p ON p.user_id = d.user_id AND p.device_id = d.id ";

/** 동기화하는 기기들(최근에 동기화한 순). 지운 기기는 빼고, 다시 나타난 기기는 `reappeared_at`으로 알린다. */
export async function listDevices(
  db: Db,
  userId: number,
): Promise<DeviceInfo[]> {
  const { results } = await db
    .prepare(
      `SELECT ${DEVICE_COLUMNS}WHERE d.user_id = ? AND d.deleted_at IS NULL GROUP BY d.id ORDER BY d.last_seen_at DESC, d.id`,
    )
    .bind(userId)
    .all<DeviceInfo>();
  return results;
}

/** 기기 하나(지운 기기면 null). 이름을 바꾼 뒤 돌려줄 때 쓴다. */
async function findDevice(
  db: Db,
  userId: number,
  deviceId: string,
): Promise<DeviceInfo | null> {
  return db
    .prepare(
      `SELECT ${DEVICE_COLUMNS}WHERE d.user_id = ? AND d.id = ? AND d.deleted_at IS NULL GROUP BY d.id`,
    )
    .bind(userId, deviceId)
    .first<DeviceInfo>();
}

/** 기기 이름을 바꾼다(null이면 지운다). 없거나 지운 기기면 null. */
export async function renameDevice(
  db: Db,
  userId: number,
  deviceId: string,
  name: string | null,
): Promise<DeviceInfo | null> {
  const result = await db
    .prepare(
      "UPDATE devices SET name = ? WHERE user_id = ? AND id = ? AND deleted_at IS NULL",
    )
    .bind(name, userId, deviceId)
    .run();
  if (result.meta.changes === 0) return null;
  return findDevice(db, userId, deviceId);
}

/**
 * 기기를 지운다: 그 기기가 보낸 달성 줄을 모두 지우고, 기기 줄은 이름을 비운 채 지운 표시만 남긴다(다시 동기화하면 "다시 나타남").
 * 없어도 오류가 아니다.
 */
export async function deleteDevice(
  db: Db,
  userId: number,
  deviceId: string,
  now: Date,
): Promise<void> {
  await db.batch([
    db
      .prepare("DELETE FROM progress WHERE user_id = ? AND device_id = ?")
      .bind(userId, deviceId),
    db
      .prepare(
        "UPDATE devices SET deleted_at = ?, name = NULL, reappeared_at = NULL WHERE user_id = ? AND id = ? AND deleted_at IS NULL",
      )
      .bind(now.toISOString(), userId, deviceId),
    db
      .prepare(
        "DELETE FROM devices WHERE user_id = ? AND deleted_at IS NOT NULL AND id NOT IN " +
          "(SELECT id FROM devices WHERE user_id = ? AND deleted_at IS NOT NULL ORDER BY deleted_at DESC, id LIMIT ?)",
      )
      .bind(userId, userId, KEPT_DELETED_DEVICES),
  ]);
}
