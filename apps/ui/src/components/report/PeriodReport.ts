import { fetchPeriodReport, type PeriodReport } from "../../api";
import {
  periodReportNotes,
  periodReportTitle,
  type ReportRange,
} from "../../lib/report";
import { settleWithin } from "../../lib/settle";
import { createRouteLink } from "../../router/router";
import { createStatusView } from "../common/StatusView";
import styles from "./GoalReport.module.css";
import { createReportCard } from "./ReportCard";

/** 구간 보고서 자리에 보일 것: 받는 중, 받지 못함, 받은 구간 보고서. */
export type PeriodReportState =
  | { kind: "loading" }
  | { kind: "failed" }
  | { kind: "loaded"; report: PeriodReport };

export interface PeriodReportProps {
  range: ReportRange;
  /** 목표 하나를 보는 중이면 그 목표의 칸만, null(목표 전체)이면 모든 칸. */
  goalId: number | null;
  state: PeriodReportState;
  /** 제목의 날짜를 정하는 지금(시험·모음 화면이 고정한다). */
  now?: Date;
}

function muted(text: string): HTMLParagraphElement {
  const paragraph = document.createElement("p");
  paragraph.className = styles.muted;
  paragraph.textContent = text;
  return paragraph;
}

function body(props: PeriodReportProps, report: PeriodReport): HTMLElement[] {
  const notes = periodReportNotes(props.range, report).map(muted);
  if (report.counted_days === 0) {
    // 어제를 기다리는 중이면 그 안내(notes)로 충분하다.
    if (report.waiting) {
      return notes;
    }
    return [
      ...notes,
      muted(
        report.days === 0
          ? "아직 끝난 날이 없어요."
          : "이 구간에는 볼 수 있는 보고서가 없어요.",
      ),
    ];
  }
  const goals =
    props.goalId === null
      ? report.goals
      : report.goals.filter((goal) => goal.goal_id === props.goalId);
  if (goals.length === 0) {
    return [
      ...notes,
      muted(
        props.goalId === null
          ? "이 구간에는 보고서에 들어간 목표가 없어요. 기간 안이고 프로세스나 사이트를 연결한 목표가 있던 날에만 보고서를 써요."
          : "이 목표는 이 구간의 보고서에 없어요. 목표 기간 밖이었거나 연결한 것이 없던 구간이에요.",
      ),
    ];
  }
  return [
    ...notes,
    ...goals.map((goal) => createReportCard({ goal, headingLevel: 3 })),
  ];
}

/**
 * 목표 화면 현황의 주·월 보고서 자리: 구간 안 하루 보고서들을 합친 지표(이 PC의 기록)를 목표 하나 또는 목표 전체로 보인다. 지금 구간이면 어제까지,
 * 끝난 날이 없으면 지난 구간이다(`goalScreenReportRange`). 날마다의 보고서와 회고는 보고서 화면에 있어 구간 마지막 날의 보고서로 가는 링크를 둔다.
 */
export function createPeriodReport(props: PeriodReportProps): HTMLElement {
  const section = document.createElement("section");
  section.className = styles.section;
  section.setAttribute("aria-label", "보고서");

  const head = document.createElement("div");
  head.className = styles.head;
  const title = document.createElement("h2");
  title.className = styles.title;
  title.textContent = `${periodReportTitle(props.range, props.now ?? new Date())} (이 PC)`;
  const link = createRouteLink({ name: "report", day: props.range.end });
  link.className = styles.link;
  link.textContent = "하루씩 보기";
  // 15초 갱신으로 자리가 다시 그려져도 포커스가 이어지게(PeriodView의 data-focus-key).
  link.dataset.focusKey = "goal-report-link";
  head.append(title, link);

  const cards = document.createElement("div");
  cards.className = styles.cards;
  switch (props.state.kind) {
    case "loading":
      cards.append(
        createStatusView({ state: "loading", text: "보고서를 불러오는 중…" }),
      );
      break;
    case "failed":
      cards.append(
        muted("보고서를 불러오지 못했어요. 잠시 뒤 다시 불러올게요."),
      );
      break;
    case "loaded":
      cards.append(...body(props, props.state.report));
      break;
  }
  section.append(head, cards);
  return section;
}

// 보고서는 덤이다 — 이만큼만 기다리고 늦으면 화면의 나머지를 먼저 그린다(ReportSlots와 같다). 처음 여는 구간은 없는 날을 작성해 느릴 수 있다.
const REPORT_WAIT_MS = 300;

// 받지 못했거나 어제를 기다리는 중(00:05 전)이면 이만큼 뒤에 다시 받는다 — 지난 구간은 15초 갱신이 없어 이것이 아니면 다시 받지 않는다.
const RETRY_MS = 15_000;

function needsRetry(state: PeriodReportState): boolean {
  return (
    state.kind === "failed" || (state.kind === "loaded" && state.report.waiting)
  );
}

export interface PeriodReportSlots {
  /** 구간 보고서를 받는다(받아 둔 것이 있으면 그것). 거부되지 않는다(못 받으면 failed). */
  request: (range: ReportRange) => Promise<PeriodReportState>;
  /** request로 받기 시작한 것을 짧게 기다려 자리를 만든다. 늦으면 "불러오는 중"으로 두고, 도착하면(자리가 아직 화면에 있으면) 갈아 끼운다. */
  place: (
    request: Promise<PeriodReportState>,
    props: Omit<PeriodReportProps, "state">,
  ) => Promise<HTMLElement>;
}

/**
 * 화면 하나가 쓰는 구간 보고서 자리들. 하루 보고서는 바뀌지 않으므로 같은 구간은 같은 값이다 — 구간마다 한 번만 받아 두고(15초 갱신마다
 * 다시 받지 않게), 어제를 아직 쓸 수 없어 뺀 것(waiting)과 실패는 받아 두지 않고 자리가 잠시 뒤 다시 받는다(지난 구간도).
 */
export function createPeriodReportSlots(
  fetchReport: (
    start: string,
    end: string,
  ) => Promise<PeriodReport> = fetchPeriodReport,
): PeriodReportSlots {
  // 받는 중인 것도 둔다 — 처음 여는 구간은 hub가 없는 날을 작성해 느릴 수 있어, 그사이의 갱신이 같은 구간을 다시 부르지 않게.
  const reports = new Map<string, Promise<PeriodReportState>>();

  function request(range: ReportRange): Promise<PeriodReportState> {
    const key = `${range.start}/${range.end}`;
    const known = reports.get(key);
    if (known !== undefined) {
      return known;
    }
    const pending = fetchReport(range.start, range.end).then(
      (report): PeriodReportState => {
        if (report.waiting) {
          reports.delete(key);
        }
        return { kind: "loaded", report };
      },
      (): PeriodReportState => {
        reports.delete(key);
        return { kind: "failed" };
      },
    );
    reports.set(key, pending);
    return pending;
  }

  /** pending이 오면 자리 안을 갈아 끼우고(shown이면 이미 보이는 중이라 건너뛴다), 받지 못했거나 어제를 기다리는 중이면 잠시 뒤 다시 받는다. */
  function follow(
    element: HTMLElement,
    props: Omit<PeriodReportProps, "state">,
    pending: Promise<PeriodReportState>,
    shown: boolean,
  ): void {
    void pending.then((state) => {
      if (!shown) {
        // 자리 자체가 아니라 안을 갈아 끼운다 — 화면이 자리를 붙이기 전에 와도(사이트 조회를 기다리는 동안) 반영된다.
        // 버린 자리는 화면에 없어 바뀌어도 상관없다.
        element.replaceChildren(
          ...createPeriodReport({ ...props, state }).childNodes,
        );
      }
      if (needsRetry(state)) {
        setTimeout(() => {
          // 갱신이 새 자리로 바꿨거나 화면을 떠났으면 그 자리가 맡는다.
          if (element.isConnected) {
            follow(element, props, request(props.range), false);
          }
        }, RETRY_MS);
      }
    });
  }

  async function place(
    pending: Promise<PeriodReportState>,
    props: Omit<PeriodReportProps, "state">,
  ): Promise<HTMLElement> {
    const settled = await settleWithin(pending, REPORT_WAIT_MS);
    const element = createPeriodReport({
      ...props,
      state: settled ?? { kind: "loading" },
    });
    follow(element, props, pending, settled !== undefined);
    return element;
  }

  return { request, place };
}
