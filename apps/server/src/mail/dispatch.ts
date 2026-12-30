/**
 * 지금 보낼 보고서 고르기(Cron): 켜진 구독마다 보낼 구간을 정하고, 이미 보낸 구간·막힌 주소를 한 번에 읽고, 쿼리 예산 안에서 한 통씩 보낸다.
 * 한 통을 보내는 일은 `sendReport.ts`, 쿼리 세기는 `queryBudget.ts`.
 */
import type { Db } from "../db.ts";
import { LIMITS } from "./config.ts";
import type { LinkConfig } from "./links.ts";
import { chunks, counting, IN_CHUNK } from "./queryBudget.ts";
import { latestOccurrence, type Occurrence } from "./schedule.ts";
import {
  type Candidate,
  endStatement,
  retryable,
  SEND_COST,
  sendReport,
  type Windows,
} from "./sendReport.ts";
import { addressHash } from "./suppression.ts";
import type { MailDeps } from "./testMail.ts";

/** 한 번 돈 결과(로그용 — 주소·이름은 담지 않는다). */
export interface DispatchSummary {
  due: number;
  sent: number;
  ended: number;
  limited: number;
  failed: number;
  retry: number;
  /** 쿼리 예산이 모자라 다음 실행으로 넘긴 구독 수. */
  deferred: number;
  /** 이 실행이 쓴 D1 쿼리 수(batch는 한 번). */
  queries: number;
  /** 메일·링크 설정이 없어 보내지 못했다. */
  notConfigured: boolean;
}

/** 발송 기록을 이만큼(일) 남긴다 — 같은 구간을 다시 보내지 않으려면 한 주기(최대 한 달)보다 길면 충분하다. */
export const REPORT_RETENTION_DAYS = 90;

/** `sending`인 채 이만큼(분) 지난 자리는 그 실행이 도중에 죽은 것으로 보고 다시 잡는다. */
export const STALE_CLAIM_MINUTES = 30;

/**
 * 접수됐는지 모르는 발송을 같은 멱등 키로 다시 보내도 되는 기간(시간, 첫 시도부터). 메일 서비스(Resend)가 멱등 키를 24시간 기억하므로 그보다 짧게 잡는다 —
 * 그 뒤에 같은 키로 보내면 두 번째 메일이 갈 수 있어, 기간이 지난 `unknown`·`sending`은 다시 보내지 않는다.
 */
export const RETRY_WINDOW_HOURS = 23;

/**
 * 지금 보낼 보고서를 보낸다(Cloudflare Cron이 10분마다 부른다).
 *
 * - 켜진 구독마다 **지금 이전의 가장 최근 발송**(보낼 날·시각·구간)을 구한다. 그 시각이 구독을 신청·변경한 시각보다 이르면 건너뛴다(신청하자마자 지난
 *   보고서가 가지 않게). 밀린 발송은 따라잡지 않고 가장 최근 것 하나만 보낸다(옛 보고서가 몰려 오지 않게).
 * - 이미 보낸 구간과 막힌 주소는 실행 처음에 **한 번에** 읽는다(구독 수와 상관없이 쿼리 몇 번). 보내는 동안에는 쿼리 예산을 세고, 닿으면 멈춰 남은 구독을
 *   다음 실행에 넘긴다.
 * - (구독, 보낼 날)을 `mail_reports`에 먼저 넣은 쪽만 보낸다 — Cron이 겹쳐도 한 번만 간다. 멱등 키도 같은 값이다. `sending`인 채 30분이 지난 자리는
 *   그 실행이 도중에 죽은 것으로 보고 다시 잡는다.
 * - 목표 기간: 구간이 종료일보다 뒤면 보내지 않고 끝낸다(`goal_ended`). 구간이 종료일을 덮으면 마지막 보고서를 보낸 뒤 끝낸다.
 * - 막힌 주소면 보내지 않고 끝낸다(`suppressed`). 발송 한도(서버 전체·사용자별)를 거친다.
 * - 실패: 거절은 그 구간을 `failed`로 두고 다시 보내지 않는다. 한도·일시적 실패는 자리를 풀어 다음 실행이 같은 멱등 키로 다시 보낸다
 *   (접수됐을 수 있는 실패는 발송 한도의 자리를 유지한다). 키 오류는 이번 실행을 멈춘다. 구독 하나에서 예외가 나도 자리를 풀고 다음 구독으로 간다.
 */
export async function dispatchReports(
  rawDb: Db,
  mail: (MailDeps & { links?: LinkConfig }) | null,
  now: Date,
): Promise<DispatchSummary> {
  const { db, used } = counting(rawDb);
  const summary: DispatchSummary = {
    due: 0,
    sent: 0,
    ended: 0,
    limited: 0,
    failed: 0,
    retry: 0,
    deferred: 0,
    queries: 0,
    notConfigured: false,
  };
  const remaining = () => LIMITS.queriesPerRun - used();
  const done = () => {
    summary.queries = used();
    return summary;
  };

  await db
    .prepare("DELETE FROM mail_reports WHERE created_at < ?")
    .bind(
      new Date(
        now.getTime() - REPORT_RETENTION_DAYS * 24 * 60 * 60 * 1000,
      ).toISOString(),
    )
    .run();
  const { results } = await db
    .prepare(
      "SELECT s.id, s.user_id, s.goal_id, s.frequency, s.weekday, s.day_of_month, s.send_time, s.timezone, s.status, s.ended_reason, " +
        "s.created_at, s.updated_at, u.email, u.google_sub, g.name AS goal_name, g.daily_target_minutes AS goal_target, " +
        "g.weekdays AS goal_weekdays, g.start_date AS goal_start, g.end_date AS goal_end, g.created_at AS goal_created_at " +
        "FROM mail_subscriptions s JOIN users u ON u.id = s.user_id " +
        "JOIN goals g ON g.user_id = s.user_id AND g.id = s.goal_id AND g.deleted_at IS NULL " +
        "WHERE s.status = 'active' ORDER BY s.updated_at, s.id",
    )
    .all<Candidate>();

  // 보낼 때가 된 구독(쿼리 없이 계산). 한 구독의 값이 이상해도(예: 시간대) 그 구독만 건너뛴다.
  const pending: { sub: Candidate; occurrence: Occurrence }[] = [];
  for (const sub of results) {
    try {
      const occurrence = latestOccurrence(sub, now);
      if (occurrence.at.getTime() >= Date.parse(sub.updated_at)) {
        pending.push({ sub, occurrence });
      }
    } catch (error) {
      console.warn(`report schedule error: ${String(error)}`);
    }
  }
  if (pending.length === 0) return done();

  // 이미 보낸(또는 다른 실행이 보내는 중인) 구간을 한 번에 읽는다.
  const windows: Windows = {
    staleBefore: new Date(
      now.getTime() - STALE_CLAIM_MINUTES * 60 * 1000,
    ).toISOString(),
    retrySince: new Date(
      now.getTime() - RETRY_WINDOW_HOURS * 60 * 60 * 1000,
    ).toISOString(),
  };
  const oldestKey = pending.reduce(
    (min, item) => (item.occurrence.key < min ? item.occurrence.key : min),
    pending[0].occurrence.key,
  );
  const reports = await db
    .prepare(
      "SELECT subscription_id, period_key, status, created_at, updated_at FROM mail_reports WHERE period_key >= ?",
    )
    .bind(oldestKey)
    .all<{
      subscription_id: string;
      period_key: string;
      status: string;
      created_at: string;
      updated_at: string;
    }>();
  const handled = new Set(
    reports.results
      .filter((row) => !retryable(row, windows))
      .map((row) => `${row.subscription_id}|${row.period_key}`),
  );
  // 다시 보내는 구간은 새 구간 뒤로 — 서비스 장애 중에도 새 보고서가 먼저 나간다(순서에만 쓴다. 다시 보내는지는 자리 잡기에서 정한다).
  const retrying = new Set(
    reports.results
      .filter((row) => retryable(row, windows))
      .map((row) => `${row.subscription_id}|${row.period_key}`),
  );
  const due = pending
    .filter(
      ({ sub, occurrence }) => !handled.has(`${sub.id}|${occurrence.key}`),
    )
    .sort(
      (a, b) =>
        Number(retrying.has(`${a.sub.id}|${a.occurrence.key}`)) -
        Number(retrying.has(`${b.sub.id}|${b.occurrence.key}`)),
    );
  summary.due = due.length;
  if (due.length === 0) return done();

  // 막힌 주소도 한 번에(바인딩 한도에 맞춰 나눠서).
  const hashes = new Map<string, string>();
  for (const { sub } of due) {
    if (!hashes.has(sub.email))
      hashes.set(sub.email, await addressHash(sub.email));
  }
  const suppressed = new Set<string>();
  for (const group of chunks([...new Set(hashes.values())], IN_CHUNK)) {
    const rows = await db
      .prepare(
        `SELECT address_hash FROM mail_suppressions WHERE address_hash IN (${group.map(() => "?").join(", ")})`,
      )
      .bind(...group)
      .all<{ address_hash: string }>();
    for (const row of rows.results) suppressed.add(row.address_hash);
  }

  for (let index = 0; index < due.length; index++) {
    const { sub, occurrence } = due[index];
    if (remaining() < 1) {
      summary.deferred += due.length - index;
      break;
    }
    if (sub.goal_end !== null && occurrence.period.start > sub.goal_end) {
      await endStatement(db, sub, "goal_ended", now).run();
      summary.ended += 1;
      continue;
    }
    if (suppressed.has(hashes.get(sub.email) as string)) {
      await endStatement(db, sub, "suppressed", now).run();
      summary.ended += 1;
      continue;
    }
    if (!mail?.links) {
      summary.notConfigured = true;
      break;
    }
    if (remaining() < SEND_COST) {
      summary.deferred += due.length - index;
      break;
    }
    const outcome = await sendReport(
      db,
      mail as MailDeps & { links: LinkConfig },
      sub,
      occurrence,
      now,
      windows,
    );
    if (outcome === "sent") summary.sent += 1;
    else if (outcome === "ended") summary.ended += 1;
    else if (outcome === "sent_final") {
      summary.sent += 1;
      summary.ended += 1;
    } else if (outcome === "limited") summary.limited += 1;
    else if (outcome === "failed") summary.failed += 1;
    else if (outcome === "retry") summary.retry += 1;
    else if (outcome === "stop") {
      summary.retry += 1;
      break;
    }
  }
  return done();
}
