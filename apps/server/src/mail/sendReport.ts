/**
 * 보고서 한 통 보내기: 구간의 자리 잡기(`mail_reports`) → 막힌 주소·발송 한도 → 보고서 만들기 → 메일 요청 → 결과 기록.
 * 어떤 구독을 언제 보낼지와 쿼리 예산은 모른다(`dispatch.ts`).
 */
import type { Db } from "../db.ts";
import { LIMITS } from "./config.ts";
import {
  type LinkConfig,
  unsubscribeHeaders,
  unsubscribeUrl,
} from "./links.ts";
import { reserveSend, userKey } from "./quota.ts";
import { buildReport, type ReportGoal, renderReport } from "./report.ts";
import type { Occurrence } from "./schedule.ts";
import type { SubscriptionRow } from "./subscriptions.ts";
import { isSuppressed } from "./suppression.ts";
import type { MailDeps } from "./testMail.ts";

/** 한 통을 보내는 데 드는 쿼리의 최대(자리 1 + 막힌 주소 1 + 발송 한도 3 + 보고서 2 + 결과 기록 1 + 예외 때 정리 1). */
export const SEND_COST = 9;

export interface Candidate extends SubscriptionRow {
  email: string;
  google_sub: string;
  goal_name: string;
  goal_target: number;
  goal_weekdays: number;
  goal_start: string | null;
  goal_end: string | null;
  goal_created_at: string;
}

/**
 * 구독을 끝내는 문장. **읽어 둔 버전(`updated_at`)일 때만** 끝낸다 — 보내는 사이 사용자가 다른 목표로 옮기거나 일정을 바꿨으면(같은 id, 새 updated_at)
 * 이전 목표의 종료 처리가 새 구독을 끝내지 않게.
 */
export const endStatement = (
  db: Db,
  sub: { id: string; updated_at: string },
  reason: "goal_ended" | "suppressed",
  now: Date,
) =>
  db
    .prepare(
      "UPDATE mail_subscriptions SET status = 'ended', ended_reason = ?, updated_at = ? WHERE id = ? AND status = 'active' AND updated_at = ?",
    )
    .bind(reason, now.toISOString(), sub.id, sub.updated_at);

export interface Windows {
  /** 이보다 오래된 `sending`은 그 실행이 죽은 것으로 본다. */
  staleBefore: string;
  /** 첫 시도가 이보다 늦은 구간만 같은 멱등 키로 다시 보낸다. */
  retrySince: string;
}

/**
 * 다시 보낼 구간인가: 첫 시도가 멱등 키의 유효 기간 안이고, 결과를 모르거나(`unknown`) 도중에 죽은 실행이 남긴 오래된 `sending`이다.
 * 그 밖(`sent`·`failed`, 보내는 중인 `sending`, 기간이 지난 것)은 처리된 것으로 본다.
 */
export function retryable(
  row: { status: string; created_at: string; updated_at: string },
  windows: Windows,
): boolean {
  if (row.created_at < windows.retrySince) return false;
  return (
    row.status === "unknown" ||
    (row.status === "sending" && row.updated_at < windows.staleBefore)
  );
}

export type SendOutcome =
  | "sent"
  | "sent_final"
  | "ended"
  | "skipped"
  | "limited"
  | "failed"
  | "retry"
  | "stop";

/**
 * 한 구독의 한 구간을 보낸다.
 * - 메일 요청을 하기 **전**의 실패(한도·보고서 계산·예외)는 자리와 이번에 잡은 발송 한도를 돌려준다 — 보내지 않았으니 다시 보내도 된다.
 * - 같은 멱등 키로 다시 보낼 때는 발송 한도를 새로 잡지 않고 첫 시도의 자리(`send_token`)를 쓴다 — 새 메일이 아니다.
 * - 요청을 **한 뒤** 결과를 모르면(`unavailable`, 예외) 구간을 `unknown`으로 두고 발송 한도의 자리를 유지한다. 멱등 키가 살아 있는 동안만 다시 보낸다.
 * - 서비스가 "같은 키로 다른 내용"(409 `invalid_idempotent_request`)이라고 하면 첫 요청이 이미 접수된 것이다 — 진행 기록이 그사이 바뀌어 본문이
 *   달라졌을 뿐이므로 보낸 것으로 기록한다. 접수 번호 없는 2xx(`no_id`)도 접수된 것으로 본다.
 */
export async function sendReport(
  db: Db,
  mail: MailDeps & { links: LinkConfig },
  sub: Candidate,
  occurrence: Occurrence,
  now: Date,
  windows: Windows,
): Promise<SendOutcome> {
  const stamp = now.toISOString();
  // 자리 잡기: 없으면 넣고, 다시 보낼 구간(결과 모름·죽은 실행의 오래된 sending)이면 다시 잡는다. 바뀐 행이 없으면 다른 실행의 것이다.
  // created_at(첫 시도)은 다시 잡아도 바꾸지 않는다.
  // 다시 보내는지는 이 문장이 돌려준 행으로 정한다(실행 처음의 읽기는 겹친 실행 때문에 낡았을 수 있다): 첫 시도 시각이 지금이 아니면 다시 잡은 것이다.
  const claimed = await db
    .prepare(
      "INSERT INTO mail_reports (subscription_id, period_key, status, created_at, updated_at) VALUES (?1, ?2, 'sending', ?3, ?3) " +
        "ON CONFLICT(subscription_id, period_key) DO UPDATE SET status = 'sending', updated_at = excluded.updated_at " +
        "WHERE mail_reports.created_at >= ?5 AND (mail_reports.status = 'unknown' OR " +
        "(mail_reports.status = 'sending' AND mail_reports.updated_at < ?4)) " +
        "RETURNING created_at, send_token",
    )
    .bind(
      sub.id,
      occurrence.key,
      stamp,
      windows.staleBefore,
      windows.retrySince,
    )
    .first<{ created_at: string; send_token: string | null }>();
  if (!claimed) return "skipped";
  const retry = claimed.created_at !== stamp;
  // 자리 풀기: 처음 시도면 행을 지우고, 다시 보내던 구간이면 unknown으로 되돌린다(전에 한 요청이 접수됐을 수 있고, 첫 시도 시각을 지켜야 한다).
  const unclaim = () =>
    retry
      ? db
          .prepare(
            "UPDATE mail_reports SET status = 'unknown', updated_at = ? WHERE subscription_id = ? AND period_key = ? AND status = 'sending'",
          )
          .bind(stamp, sub.id, occurrence.key)
      : db
          .prepare(
            "DELETE FROM mail_reports WHERE subscription_id = ? AND period_key = ? AND status = 'sending'",
          )
          .bind(sub.id, occurrence.key);
  // 구간의 결과를 적는다. 발송 한도 자리(send_token)도 남겨 다시 보낼 때 같은 자리를 쓰게 한다.
  const mark = (
    status: "sent" | "failed" | "unknown",
    providerId: string | null,
  ) =>
    db
      .prepare(
        "UPDATE mail_reports SET status = ?, provider_id = ?, send_token = COALESCE(?, send_token), updated_at = ? " +
          "WHERE subscription_id = ? AND period_key = ?",
      )
      .bind(status, providerId, token, stamp, sub.id, occurrence.key);

  // 발송 한도 자리: 같은 멱등 키로 다시 보낼 때는 첫 시도의 자리를 그대로 쓴다(새 메일이 아니다). 이번에 새로 잡은 자리(fresh)만 돌려줄 수 있다.
  let token: string | null = retry ? claimed.send_token : null;
  let fresh = false;
  let requested = false;
  const release = () =>
    db.prepare("DELETE FROM mail_sends WHERE token = ?").bind(token);
  try {
    // 실행 처음에 읽은 막힌 주소 뒤에 웹훅이 막았을 수 있다 — 보내기 직전에 다시 본다.
    if (await isSuppressed(db, sub.email)) {
      await db.batch([unclaim(), endStatement(db, sub, "suppressed", now)]);
      return "ended";
    }
    if (token === null) {
      const reserved = await reserveSend(db, {
        key: await userKey(sub.google_sub),
        kind: "report",
        perUserPerDay: LIMITS.reportPerUserPerDay,
        now,
      });
      if (!reserved.ok) {
        await unclaim().run();
        return "limited";
      }
      token = reserved.token;
      fresh = true;
    }

    const goal: ReportGoal = {
      name: sub.goal_name,
      daily_target_minutes: sub.goal_target,
      weekdays: sub.goal_weekdays,
      start_date: sub.goal_start,
      end_date: sub.goal_end,
      created_at: sub.goal_created_at,
    };
    const data = await buildReport(
      db,
      sub.user_id,
      sub.goal_id,
      goal,
      occurrence.period,
      sub.timezone,
    );
    const final =
      sub.goal_end !== null && occurrence.period.end >= sub.goal_end;
    const link = await unsubscribeUrl(mail.links, sub.id);
    const body = renderReport({
      goalName: sub.goal_name,
      frequency: sub.frequency,
      period: occurrence.period,
      data,
      timezone: sub.timezone,
      unsubscribeUrl: link,
      final,
    });
    requested = true;
    const result = await mail.port.send({
      from: mail.sender.from,
      to: sub.email,
      subject: body.subject,
      text: body.text,
      html: body.html,
      idempotencyKey: `report-${sub.id}-${occurrence.key}`,
      headers: unsubscribeHeaders(link),
    });

    const accepted =
      result.ok ||
      (result.reason === "unavailable" && result.detail === "no_id") ||
      (result.reason === "rejected" &&
        result.detail === "invalid_idempotent_request");
    if (accepted) {
      // 결과 기록은 한 번에(쿼리 하나): 발송 한도에 접수 번호, 구간은 sent, 마지막 보고서면 구독을 끝낸다.
      const providerId = result.ok ? result.id : null;
      await db.batch([
        ...(providerId
          ? [
              db
                .prepare(
                  "UPDATE mail_sends SET provider_id = ? WHERE token = ?",
                )
                .bind(providerId, token),
            ]
          : []),
        mark("sent", providerId),
        ...(final ? [endStatement(db, sub, "goal_ended", now)] : []),
      ]);
      return final ? "sent_final" : "sent";
    }
    console.warn(`report failed: ${result.reason} ${result.detail ?? ""}`);
    if (
      result.reason === "unavailable" ||
      result.detail === "concurrent_idempotent_requests"
    ) {
      // 접수됐는지 모른다(같은 키의 다른 요청이 처리 중인 경우 포함) — unknown으로 두고 발송 한도의 자리를 유지한다.
      await mark("unknown", null).run();
      return "retry";
    }
    if (result.reason === "rejected") {
      await db.batch([...(fresh ? [release()] : []), mark("failed", null)]);
      return "failed";
    }
    // 접수되지 않았음이 확실한 실패(서비스 한도·키 오류): 자리를 풀고, 이번에 잡은 발송 한도 자리는 돌려준다. 다음 실행이 다시 보낸다.
    await db.batch([unclaim(), ...(fresh ? [release()] : [])]);
    return result.reason === "unauthorized" ? "stop" : "retry";
  } catch (error) {
    console.warn(`report error: ${String(error)}`);
    try {
      if (requested) {
        // 요청 뒤의 예외: 접수됐을 수 있다 — unknown으로 두고 발송 한도의 자리를 유지한다.
        await mark("unknown", null).run();
      } else {
        // 요청 전의 예외: 이번에는 보내지 않았다 — 자리를 풀고, 이번에 잡은 발송 한도 자리는 돌려준다.
        await db.batch(fresh ? [unclaim(), release()] : [unclaim()]);
      }
    } catch {
      // 정리하지 못해도 30분 뒤 다른 실행이 다시 잡는다(STALE_CLAIM_MINUTES, 멱등 키 기간 안에서만)
    }
    return "retry";
  }
}
