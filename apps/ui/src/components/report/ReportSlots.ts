import { type DailyReportDay, fetchDailyReport } from "../../api";
import { settleWithin } from "../../lib/settle";
import {
  createGoalReport,
  type GoalReportProps,
  type GoalReportState,
} from "./GoalReport";

// 보고서는 덤이다 — 이만큼만 기다리고 늦으면 화면의 나머지를 먼저 그리고 보고서 자리는 도착하면 채운다(docs/ui.md 지켜야 할 화면 동작 10).
// 처음 여는 날은 hub가 그 자리에서 작성해 느릴 수 있다.
const REPORT_WAIT_MS = 300;

export interface ReportSlots {
  /** 그날 보고서를 받는다(받아 둔 것이 있으면 그것). 거부되지 않는다(못 받으면 failed). 화면의 다른 조회와 같이 시작하려고 따로 둔다. */
  request: (day: string) => Promise<GoalReportState>;
  /**
   * request로 받기 시작한 것을 짧게 기다려 보고서 자리(`GoalReport`)를 만든다. 늦으면 "불러오는 중"으로 두고, 도착하면(그 자리가 아직 화면에
   * 있으면) 갈아 끼운다. settled는 기다리는 사이에 도착한 상태(늦었으면 undefined) — 보고서의 숫자를 다른 곳에도 쓰는 화면(홈의 연속 달성)이 쓴다.
   */
  place: (
    request: Promise<GoalReportState>,
    props: Omit<GoalReportProps, "state">,
  ) => Promise<{ element: HTMLElement; settled: GoalReportState | undefined }>;
}

/**
 * 화면 하나가 쓰는 보고서 자리들. 작성한 보고서는 바뀌지 않으니 날마다 한 번만 받아 두고(15초 갱신마다 다시 받지 않게), 아직 볼 수 없음
 * (00:05 전)과 실패는 받아 두지 않아 다음 갱신에 다시 받는다. 목표 화면과 홈이 같이 쓴다.
 */
export function createReportSlots(
  fetchReport: (day: string) => Promise<DailyReportDay> = fetchDailyReport,
): ReportSlots {
  const reports = new Map<string, DailyReportDay>();

  function request(day: string): Promise<GoalReportState> {
    const cached = reports.get(day);
    if (cached !== undefined) {
      return Promise.resolve({ kind: "loaded", result: cached });
    }
    return fetchReport(day).then(
      (result): GoalReportState => {
        if (result.status !== "not_ready") {
          reports.set(day, result);
        }
        return { kind: "loaded", result };
      },
      (): GoalReportState => ({ kind: "failed" }),
    );
  }

  async function place(
    pending: Promise<GoalReportState>,
    props: Omit<GoalReportProps, "state">,
  ): Promise<{ element: HTMLElement; settled: GoalReportState | undefined }> {
    const settled = await settleWithin(pending, REPORT_WAIT_MS);
    const element = createGoalReport({
      ...props,
      state: settled ?? { kind: "loading" },
    });
    if (settled === undefined) {
      // 자리 자체가 아니라 안을 갈아 끼운다 — 화면이 자리를 붙이기 전에 와도 반영된다(버린 자리는 화면에 없어 상관없다).
      void pending.then((state) => {
        element.replaceChildren(
          ...createGoalReport({ ...props, state }).childNodes,
        );
      });
    }
    return { element, settled };
  }

  return { request, place };
}
