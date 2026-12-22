import { getJson, SHORT_REQUEST_TIMEOUT_MS, sendJson } from "./client.ts";
import type {
  DailyReportDay,
  DailyReportSettings,
  DailyReportSettingsInput,
} from "./types";

/**
 * 그날(`YYYY-MM-DD`)의 하루 보고서. 아직 없고 쓸 수 있는 날이면 hub가 지금 작성해서 준다(이 PC의 기록을 재므로 조금 걸릴 수 있다).
 * 작성한 보고서는 바뀌지 않는다 — 회고만 saveReflection으로 고친다.
 */
export function fetchDailyReport(day: string): Promise<DailyReportDay> {
  return getJson(
    `/api/daily-reports/${encodeURIComponent(day)}`,
    SHORT_REQUEST_TIMEOUT_MS,
  );
}

/** 그날 보고서의 회고를 쓰거나 고친다(빈 글이나 null이면 지운다). 입력 오류는 칸별 오류를 담은 ApiError(fields)로 온다. */
export function saveReflection(
  day: string,
  reflection: string | null,
): Promise<{
  reflection: string | null;
  reflection_updated_at: string | null;
}> {
  return sendJson(
    "PUT",
    `/api/daily-reports/${encodeURIComponent(day)}/reflection`,
    { reflection },
    SHORT_REQUEST_TIMEOUT_MS,
  );
}

/** 하루 보고서 알림 설정(앱 전체에 하나 — 보고서 설정 화면). 정한 적이 없으면 기본(켜짐, 09:00). */
export function fetchDailyReportSettings(): Promise<DailyReportSettings> {
  return getJson("/api/daily-report/settings", SHORT_REQUEST_TIMEOUT_MS);
}

/** 하루 보고서 알림(앱 전체)을 켜고 끄거나 받을 시각을 바꾼다. */
export function saveDailyReportSettings(
  input: DailyReportSettingsInput,
): Promise<DailyReportSettings> {
  return sendJson(
    "PUT",
    "/api/daily-report/settings",
    input,
    SHORT_REQUEST_TIMEOUT_MS,
  );
}
