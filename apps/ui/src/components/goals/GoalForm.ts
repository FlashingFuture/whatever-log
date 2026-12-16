import type { Goal, GoalInput } from "../../api";
import { WEEKDAY_LABELS } from "../../lib/goalText";
import {
  createForm,
  createTextInput,
  createWeekdayToggles,
} from "../common/Form";
import styles from "./GoalForm.module.css";
import { createPeriodField } from "./PeriodField";

export interface GoalFormProps {
  /** 수정이면 그 목표, 새로 만들면 null. */
  goal: Goal | null;
  /** 폼 위에 보여 줄 안내(없으면 null). */
  notice?: string | null;
  /** 저장한다. 실패하면 거부된다(칸별 오류가 담긴 ApiError면 그 칸 옆에 보여 준다). */
  onSubmit: (input: GoalInput) => Promise<void>;
  onCancel: () => void;
}

/**
 * 목표 시간 칸의 글자를 서버에 보낼 값으로: 10진 정수로만 이뤄진 글자(앞의 0 없이)면 숫자, 아니면 글자 그대로
 * (그러면 서버가 칸별로 알려 준다). Number()는 공백·"1e2"·"0x10"도 숫자로 받아 주므로 쓰지 않는다.
 */
function minutesValue(text: string): number | string {
  return /^(0|[1-9]\d*)$/.test(text) ? Number(text) : text;
}

/**
 * 목표 만들기·수정 폼(이름, 하루 목표 시간, 적용 요일, 기간). 규칙은 서버(packages/goals)가 엄격하게 검증하므로
 * 여기서는 다시 구현하지 않고, 서버가 돌려준 칸별 오류를 그 칸 옆에 그대로 보여 준다. 이름 앞뒤 공백만
 * 입력 편의로 지우고 나머지 값은 사용자가 넣은 그대로 보낸다. 연결 프로세스·사이트는 이 폼에서 바꾸지 않는다(수정할
 * 때 기존 연결을 그대로 보낸다 — 연결은 상세 화면에서 한다).
 */
export function createGoalForm(props: GoalFormProps): HTMLElement {
  const kit = createForm("goal-form");

  const nameInput = createTextInput(props.goal?.name ?? "");
  const minutesInput = createTextInput(
    String(props.goal?.daily_target_minutes ?? 60),
    { numeric: true },
  );
  const selected = new Set<number>(
    props.goal?.weekdays ?? [0, 1, 2, 3, 4, 5, 6],
  );
  const weekdays = createWeekdayToggles(WEEKDAY_LABELS, selected);
  // 기간: 없음 / 설정(시작일·종료일, 달력으로 고른다). 새 목표는 기간 없음에서 시작한다.
  const period = createPeriodField({
    start: props.goal?.start_date ?? null,
    end: props.goal?.end_date ?? null,
  });

  const notice = document.createElement("p");
  notice.className = styles.notice;
  notice.textContent = props.notice ?? "";
  notice.hidden = !props.notice;

  kit.form.append(
    notice,
    kit.field("name", "이름", nameInput),
    kit.field("daily_target_minutes", "하루 목표 시간(분)", minutesInput),
    kit.field("weekdays", "적용 요일", weekdays),
    // 서버의 기간 오류(시작일·종료일 칸)는 기간 칸 아래에 보인다.
    kit.field("period", "기간", period.element, {
      errorsOf: ["start_date", "end_date"],
    }),
    kit.actions(props.goal ? "저장" : "만들기", () => props.onCancel()),
  );

  kit.form.addEventListener("submit", (event) => {
    event.preventDefault();
    kit.submit(() =>
      props.onSubmit({
        name: nameInput.value.trim(),
        daily_target_minutes: minutesValue(minutesInput.value),
        weekdays: [...selected].sort((a, b) => a - b),
        processes: props.goal?.processes ?? [],
        sites: props.goal?.sites ?? [],
        start_date: period.read().start,
        end_date: period.read().end,
      }),
    );
  });

  queueMicrotask(() => nameInput.focus());
  return kit.form;
}
