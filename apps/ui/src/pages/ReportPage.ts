import {
  type DailyReportDay,
  fetchDailyReport,
  fetchGoalTotals,
  fetchSyncStatus,
  type GoalTotals,
} from "../api";
import { createErrorView } from "../components/common/ErrorView";
import {
  createReflectionEditor,
  type ReflectionEditor,
} from "../components/report/ReflectionEditor";
import { createReportCard } from "../components/report/ReportCard";
import { errorText, HUB_UNREACHABLE_TEXT } from "../lib/errorText";
import {
  dayNavigation,
  formatReportMinutes,
  referenceLines,
  reportDayTitle,
  yesterdayOf,
} from "../lib/report";
import { settleWithin } from "../lib/settle";
import { createRouteLink } from "../router/router";
import type { ReflectionSaves } from "../state/reflectionSaves";
import styles from "./ReportPage.module.css";

/** 참고 줄(모든 기기 합계)은 덤이다 — 이만큼만 기다리고 늦으면 보고서를 먼저 그린다(docs/ui.md 10). */
const REFERENCE_WAIT_MS = 300;

/** 그날에 보고서가 없을 때의 안내. */
const STATUS_TEXT: Record<
  Exclude<DailyReportDay["status"], "ready">,
  string
> = {
  none: "이날은 보고서가 없어요. 기간 안이고 프로세스나 사이트를 연결한 목표가 있던 날에만 보고서를 써요.",
  not_ready:
    "어제 보고서는 오늘 00:05부터 볼 수 있어요. 어제의 마지막 기록이 다 쓰일 때까지 조금만 기다려 주세요.",
  out_of_range:
    "이날은 보고서를 쓰지 않아요. 지난 60일 안의 날(어제까지)만 열 수 있어요.",
};

/**
 * 하루 보고서 화면(`#/report/<날짜>`, 날짜가 없으면 어제): 날짜 이동, 목표마다의 칸, 회고. 보고서는 hub가 작성한 그대로 보이고 바뀌지 않는다 —
 * 아직 작성하지 않은 날은 여는 순간 hub가 작성한다. 모든 기기 합계는 보고서 밖의 참고 줄로, 열 때 한 번 읽는다(15초 갱신은 하지 않는다 — 보고서는 바뀌지 않는다).
 */
export function mountReportPage(
  root: HTMLElement,
  requestedDay: string | null,
  options: { reflectionSaves: ReflectionSaves },
): () => void {
  const day = requestedDay ?? yesterdayOf(new Date());
  let destroyed = false;
  let editor: ReflectionEditor | null = null;

  const page = document.createElement("div");
  page.className = styles.page;
  const header = document.createElement("div");
  header.className = styles.header;
  const title = document.createElement("h1");
  title.className = styles.title;
  title.textContent = reportDayTitle(day, new Date());
  header.append(title);
  const body = document.createElement("div");
  body.className = styles.body;
  body.setAttribute("aria-busy", "true");
  const loading = document.createElement("p");
  loading.className = styles.notice;
  loading.textContent = "보고서를 불러오는 중…";
  body.append(loading);
  page.append(header, body);
  root.replaceChildren(page);

  async function load(): Promise<void> {
    body.setAttribute("aria-busy", "true");
    // 참고 줄: 홈과 같은 all-devices(로그인·동기화를 하지 않으면 hub가 "local"로 답한다)와 마지막 동기화 성공 시각. 못 받으면 참고 줄만 빠진다.
    const reference = Promise.all([
      fetchGoalTotals(day, day).catch((): GoalTotals | null => null),
      fetchSyncStatus().catch(() => null),
    ]);
    let result: DailyReportDay;
    try {
      // 화면을 떠나며 맡긴 이날의 회고 저장이 끝난 뒤에 조회한다 — 아니면 저장 전의 회고를 "저장된 글"로 알고 시작한다.
      await options.reflectionSaves.settled(day);
      result = await fetchDailyReport(day);
    } catch (error) {
      if (!destroyed) {
        body.removeAttribute("aria-busy");
        body.replaceChildren(
          createErrorView(errorText(error, HUB_UNREACHABLE_TEXT), () => {
            void load();
          }),
        );
      }
      return;
    }
    const settled = await settleWithin(reference, REFERENCE_WAIT_MS);
    if (destroyed) {
      return;
    }
    header.replaceChildren(navigation(result), title);
    body.removeAttribute("aria-busy");
    render(result, settled?.[0] ?? null, settled?.[1]?.last_success_at ?? null);
    if (settled === undefined && result.report !== null) {
      // 참고 줄이 늦었다 — 보고서를 먼저 그렸고, 도착하면 그 줄만 붙인다.
      void reference.then(([totals, status]) => {
        if (!destroyed) {
          render(result, totals, status?.last_success_at ?? null);
        }
      });
    }
  }

  function navigation(result: DailyReportDay): HTMLElement {
    const nav = document.createElement("nav");
    nav.className = styles.dayNav;
    nav.setAttribute("aria-label", "날짜 이동");
    const { previous, next } = dayNavigation(
      result.day,
      result.first_day,
      result.last_day,
    );
    nav.append(
      dayLink(previous, "‹ 이전 날", "이전 날 보고서"),
      dayLink(next, "다음 날 ›", "다음 날 보고서"),
    );
    return nav;
  }

  function render(
    result: DailyReportDay,
    totals: GoalTotals | null,
    lastSyncSuccess: string | null,
  ): void {
    const report = result.report;
    if (result.status !== "ready" || report === null) {
      const notice = document.createElement("p");
      notice.className = styles.notice;
      notice.textContent =
        STATUS_TEXT[result.status === "ready" ? "none" : result.status];
      body.replaceChildren(notice);
      return;
    }
    const lines = referenceLines({
      day: result.day,
      goals: report.goals,
      totals,
      lastSyncSuccess,
      texts: result.texts,
      formatMinutes: formatReportMinutes,
    });
    const cards = document.createElement("div");
    cards.className = styles.cards;
    for (const goal of report.goals) {
      cards.append(
        createReportCard({ goal, total: lines.totals.get(goal.goal_id) }),
      );
    }
    const parts: HTMLElement[] = [cards];
    if (lines.note !== null) {
      const note = document.createElement("p");
      note.className = styles.note;
      note.textContent = lines.note;
      parts.push(note);
    }
    // 회고 칸은 처음 그릴 때 한 번만 만들고, 다시 그릴 때(참고 줄이 늦게 왔을 때)는 그 앞의 카드·참고 줄만 바꾼다 —
    // 회고 칸을 떼었다 붙이면 쓰던 글은 남아도 입력 칸의 포커스가 사라져 입력이 끊긴다.
    if (editor !== null && editor.element.parentNode === body) {
      for (const child of Array.from(body.children)) {
        if (child !== editor.element) {
          child.remove();
        }
      }
      editor.element.before(...parts);
      return;
    }
    editor ??= createReflectionEditor({
      day: result.day,
      initial: report.reflection,
      saves: options.reflectionSaves,
    });
    body.replaceChildren(...parts, editor.element);
  }

  void load();
  return () => {
    destroyed = true;
    editor?.flush(); // 저장하지 않은 회고가 있으면 떠나기 전에 보낸다
  };
}

/** 날짜 이동 링크. 갈 수 없으면 같은 자리에 흐린 글자(링크 아님)를 둔다 — 단추가 사라져 줄이 흔들리지 않게. */
function dayLink(
  day: string | null,
  label: string,
  ariaLabel: string,
): HTMLElement {
  if (day === null) {
    const disabled = document.createElement("span");
    disabled.className = styles.dayDisabled;
    disabled.textContent = label;
    disabled.setAttribute("aria-hidden", "true");
    return disabled;
  }
  const link = createRouteLink({ name: "report", day });
  link.className = styles.dayLink;
  link.textContent = label;
  link.setAttribute("aria-label", ariaLabel);
  return link;
}
