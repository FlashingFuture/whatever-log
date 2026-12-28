import { parseDay } from "../days.ts";

/** 목표 만들기·수정 요청. 규칙은 로컬 `packages/goals/validation.py`와 같다(서버는 이중으로 확인한다). */
export interface GoalInput {
  name: string;
  nameKey: string;
  dailyTargetMinutes: number;
  /** 월=bit0 … 일=bit6 */
  weekdays: number;
  baseRevision: number;
  /**
   * 목표 기간. undefined면 요청에 기간 칸이 없었다 — 만들 때는 기간 없음, 고칠 때는 **지금 값을 그대로 둔다**(기간을 모르는 이전 버전의
   * 클라이언트가 다른 기기에서 정한 기간을 지우지 않게). null이면 기간 없음으로 정한다.
   */
  period?: { start: string; end: string } | null;
}

export type GoalParse =
  | { ok: true; value: GoalInput }
  | { ok: false; message: string };

export const NAME_MAX_CHARS = 50;
export const MAX_GOALS = 20;
const FIELDS = new Set([
  "name",
  "daily_target_minutes",
  "weekdays",
  "base_revision",
  "start_date",
  "end_date",
]);
export const MIN_PERIOD_YEAR = 2000;
export const MAX_PERIOD_YEAR = 2100;

/** `YYYY-MM-DD`가 실제 달력의 날짜이고 2000~2100년인지(로컬 `goals.validation`과 같은 규칙). */
export function isPeriodDay(value: unknown): value is string {
  if (typeof value !== "string" || parseDay(value) === null) return false;
  const year = Number(value.slice(0, 4));
  return year >= MIN_PERIOD_YEAR && year <= MAX_PERIOD_YEAR;
}

type PeriodParse =
  | { ok: true; value: GoalInput["period"] }
  | { ok: false; message: string };

/**
 * 기간 두 칸. 둘 다 없으면 undefined(지금 값 유지), 둘 다 null이면 기간 없음, 둘 다 날짜면 기간. 한쪽만 있거나 한쪽만 null이면 거부한다.
 * "지난 날로는 정할 수 없다"는 규칙은 서버가 사용자의 오늘을 모르므로 이 PC(로컬)가 맡는다.
 */
function parsePeriod(record: Record<string, unknown>): PeriodParse {
  const hasStart = "start_date" in record;
  const hasEnd = "end_date" in record;
  if (!hasStart && !hasEnd) return { ok: true, value: undefined };
  if (hasStart !== hasEnd) {
    return {
      ok: false,
      message: "start_date와 end_date는 함께 보내야 합니다.",
    };
  }
  const { start_date: start, end_date: end } = record;
  if (start === null && end === null) return { ok: true, value: null };
  if (!isPeriodDay(start) || !isPeriodDay(end)) {
    return {
      ok: false,
      message: `start_date와 end_date는 둘 다 null이거나 둘 다 ${MIN_PERIOD_YEAR}~${MAX_PERIOD_YEAR}년의 YYYY-MM-DD여야 합니다.`,
    };
  }
  if (start > end) {
    return {
      ok: false,
      message: "start_date는 end_date보다 늦을 수 없습니다.",
    };
  }
  return { ok: true, value: { start, end } };
}
const UUID_V4 =
  /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

export const isUuid = (value: string): boolean => UUID_V4.test(value);

/**
 * 이름의 비교 키. 로컬(`goals.validation.name_key`)은 NFC + 파이썬 `casefold()`이고, 서버의 키가 그것과 어긋나면 한쪽에서는 같은
 * 이름이 다른 쪽에서는 다른 이름이 되어 목표를 저장하지 못한다(서버가 더 합치면 로컬에서 만든 두 목표 중 하나가 서버에서 거부되고, 덜 합치면 서버에서
 * 둘로 올라간 목표를 내려받은 PC가 하나를 저장하지 못한다). JS에는 casefold가 없어서, "대문자로 바꿨다가 소문자로"(ß→ss, ſ→s, ﬁ→fi 등)에
 * 어말 시그마 정리를 더해 맞추고, 이것으로 다르게 나오는 두 글자만 따로 처리한다:
 *  - `ı`(점 없는 i): 대문자가 `I`라서 `i`와 합쳐지지만 casefold는 합치지 않는다 → 그대로 둔다.
 *  - `ẞ`(대문자 ß): 소문자가 `ß`라서 `ss`와 갈라지지만 casefold는 `ss`다 → `ss`로 접는다.
 * 글자 단위로 접는다(위 두 예외를 글자 단위로 골라내려고. 문맥에 따라 달라지는 어말 시그마는 따로 정리한다).
 * 두 구현이 같은 묶음을 만드는지는 `packages/goals/tests/test_name_key_parity.py`가 모든 유니코드 글자로 확인한다.
 * 한계: 파이썬과 Workers 런타임의 유니코드 버전이 다르면, 새 버전에서 추가된 글자의 대소문자 관계가 어긋날 수 있다(극히 드문 문자들).
 */
export const nameKey = (name: string): string =>
  [...name.normalize("NFC")]
    .map((char) => {
      if (char === "ı") return char;
      if (char === "ẞ") return "ss";
      return char.toUpperCase().toLowerCase();
    })
    .join("")
    .replaceAll("ς", "σ");

const isInt = (value: unknown): value is number => Number.isInteger(value);

/**
 * 사용자가 쓴 이름 칸(목표 이름·기기 이름)의 규칙: NFC, 제어 문자 없음, 앞뒤 공백 없음, 1~maxChars자.
 * 고쳐 받지 않고 거절한다(앱이 같은 규칙으로 먼저 거른다). 맞으면 null, 아니면 사용자에게 보일 문장.
 */
export function nameProblem(name: string, maxChars: number): string | null {
  if (name !== name.normalize("NFC")) {
    return "name은 유니코드 NFC여야 합니다.";
  }
  if (/\p{C}/u.test(name)) {
    return "name에 제어 문자를 쓸 수 없습니다.";
  }
  if (name !== name.trim()) {
    return "name의 앞뒤에 공백이 있으면 안 됩니다.";
  }
  const length = [...name].length;
  if (length < 1 || length > maxChars) {
    return `name은 1~${maxChars}자여야 합니다.`;
  }
  return null;
}

export function parseGoalInput(body: unknown): GoalParse {
  if (typeof body !== "object" || body === null || Array.isArray(body)) {
    return { ok: false, message: "본문은 JSON 객체여야 합니다." };
  }
  const record = body as Record<string, unknown>;
  const extra = Object.keys(record).filter((key) => !FIELDS.has(key));
  if (extra.length > 0) {
    return {
      ok: false,
      message: `알 수 없는 칸이 있습니다: ${extra.join(", ")}`,
    };
  }
  const {
    name,
    daily_target_minutes: minutes,
    weekdays,
    base_revision: baseRevision,
  } = record;

  if (typeof name !== "string") {
    return { ok: false, message: "name은 문자열이어야 합니다." };
  }
  const nameError = nameProblem(name, NAME_MAX_CHARS);
  if (nameError !== null) {
    return { ok: false, message: nameError };
  }
  if (!isInt(minutes) || minutes < 1 || minutes > 1440) {
    return {
      ok: false,
      message: "daily_target_minutes는 1~1440 사이의 정수여야 합니다.",
    };
  }
  if (
    !Array.isArray(weekdays) ||
    weekdays.length === 0 ||
    !weekdays.every((day) => isInt(day) && day >= 0 && day <= 6) ||
    new Set(weekdays).size !== weekdays.length
  ) {
    return {
      ok: false,
      message: "weekdays는 0(월)~6(일)의 겹치지 않는 정수 목록이어야 합니다.",
    };
  }
  if (!isInt(baseRevision) || baseRevision < 0) {
    return { ok: false, message: "base_revision은 0 이상의 정수여야 합니다." };
  }
  const period = parsePeriod(record);
  if (!period.ok) return period;
  return {
    ok: true,
    value: {
      name,
      nameKey: nameKey(name),
      dailyTargetMinutes: minutes,
      weekdays: (weekdays as number[]).reduce(
        (bits, day) => bits | (1 << day),
        0,
      ),
      baseRevision,
      period: period.value,
    },
  };
}
