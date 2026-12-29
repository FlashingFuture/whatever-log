// 보고서 메일 구역이 쓰는 자료를 hub에서 받는다(그리지 않는다 — 그리기는 ReportMailBody, 동작은 ReportMailSettings).
// 이 구역만 보는 자료라 저장소를 두지 않는다(docs/ui.md "상태 전략" — 목표 목록만 저장소에서 받는다).

import {
  ApiError,
  fetchMailSubscription,
  fetchReportSchedule,
  type MailSubscriptionState,
  type ReportSchedule,
} from "../../api";
import { hubErrorText } from "../../lib/errorText";
import { periodStatus, todayText } from "../../lib/goalPeriod";
import { liveSubscription } from "../../lib/mailSubscription";
import type { GoalsStore } from "../../state/goalsStore";

/** 신청 폼에서 고를 수 있는 목표(기간이 끝나지 않은 이 PC의 목표). */
export interface MailGoal {
  id: number;
  name: string;
}

/** 구독을 불러온 결과. 로그인하지 않았거나(signedOut) 서버에 닿지 못하면 그 까닭만 보인다. */
export type MailLoad =
  | { ok: true; state: MailSubscriptionState }
  | { ok: false; signedOut: boolean; message: string };

/** 보고서 메일 구역을 그리는 데 필요한 것 전부. */
export interface ReportMailData {
  mail: MailLoad;
  goals: MailGoal[];
  /** 이 PC에 저장해 둔 옛 보고서 일정(서버 구독으로 옮기기 전, 목표 id → 일정) — 신청 폼의 처음 값으로만 쓴다. 신청하면 hub가 지운다. */
  legacy: Map<number, ReportSchedule>;
  /** 옛 일정을 묻지 못한 목표들(일정이 없는 것과 다르다 — 신청 전에 다시 묻는다). */
  legacyFailed: Set<number>;
}

/** 이 PC의 시간대(IANA). 보낼 시각은 이 시간대 기준이다. */
export function localZone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
}

async function loadMail(): Promise<MailLoad> {
  try {
    return { ok: true, state: await fetchMailSubscription() };
  } catch (error) {
    // 로그인하지 않았으면 hub가 409(invalid_request)로 답한다. 로그인 기능이 없는 설치는 503.
    const signedOut =
      error instanceof ApiError &&
      error.status === 409 &&
      error.code === "invalid_request";
    return { ok: false, signedOut, message: hubErrorText(error) };
  }
}

/**
 * 옛 일정은 구독이 없을 때 신청 폼의 처음 값으로만 쓴다 — 그때만 목표마다 묻는다. 못 받은 목표는 "없음"과 나눠 둔다: 신청하면 hub가 그 목표의 옛 일정을
 * 지우므로, 보지 못한 일정을 기본값으로 덮어 잃지 않게 그 목표의 신청은 다시 물어본 뒤에 한다.
 */
async function loadLegacy(
  goals: MailGoal[],
): Promise<Pick<ReportMailData, "legacy" | "legacyFailed">> {
  const results = await Promise.all(
    goals.map((goal) =>
      fetchReportSchedule(goal.id).then(
        (schedule) => ({ goalId: goal.id, schedule, failed: false }),
        () => ({ goalId: goal.id, schedule: null, failed: true }),
      ),
    ),
  );
  const legacy = new Map<number, ReportSchedule>();
  const legacyFailed = new Set<number>();
  for (const result of results) {
    if (result.failed) {
      legacyFailed.add(result.goalId);
    } else if (result.schedule !== null) {
      legacy.set(result.goalId, result.schedule);
    }
  }
  return { legacy, legacyFailed };
}

/**
 * 구역의 자료를 한 번에 받는다: 서버의 구독(못 받으면 그 까닭으로 — 던지지 않는다), 고를 수 있는 목표, 구독이 없을 때만 옛 일정.
 * 목표 목록을 못 받으면 던진다(구역이 오류와 다시 시도를 보인다).
 */
export async function loadReportMail(
  goals: GoalsStore,
): Promise<ReportMailData> {
  const [mail, allGoals] = await Promise.all([loadMail(), goals.load()]);
  const today = todayText();
  const choosable = allGoals
    .filter((goal) => periodStatus(goal, today) !== "ended")
    .map((goal) => ({ id: goal.id, name: goal.name }));
  const live = mail.ok ? liveSubscription(mail.state.subscription) : null;
  const legacy =
    mail.ok && live === null
      ? await loadLegacy(choosable)
      : { legacy: new Map(), legacyFailed: new Set<number>() };
  return { mail, goals: choosable, ...legacy };
}
