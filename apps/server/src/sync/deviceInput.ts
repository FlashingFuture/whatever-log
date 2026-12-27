import { DEVICE_NAME_MAX_CHARS } from "./devices.ts";
import { nameProblem } from "./goalInput.ts";

/** 기기 종류의 모양: 소문자·숫자·`-`, 1~20자. 값의 목록은 닫지 않는다 — 새 앱이 서버보다 먼저 새 종류를 보낼 수 있다. */
const KIND = /^[a-z0-9-]{1,20}$/;

export type RegisterDeviceParse =
  | { ok: true; kind: string }
  | { ok: false; message: string };

export type RenameDeviceParse =
  | { ok: true; name: string | null }
  | { ok: false; message: string };

/** 본문이 JSON 객체이고 칸이 정확히 field 하나인지. 아니면 사용자에게 보일 문장. */
function singleField(body: unknown, field: string): string | null {
  if (typeof body !== "object" || body === null || Array.isArray(body)) {
    return "본문은 JSON 객체여야 합니다.";
  }
  const keys = Object.keys(body);
  const extra = keys.filter((key) => key !== field);
  if (extra.length > 0) {
    return `알 수 없는 칸이 있습니다: ${extra.join(", ")}`;
  }
  if (!keys.includes(field)) {
    return `${field} 칸이 있어야 합니다.`;
  }
  return null;
}

/** `PUT /devices/{id}`의 본문: `{kind}` — 기기가 동기화할 때 자기 종류를 알린다. */
export function parseRegisterDevice(body: unknown): RegisterDeviceParse {
  const problem = singleField(body, "kind");
  if (problem !== null) return { ok: false, message: problem };
  const { kind } = body as { kind: unknown };
  if (typeof kind !== "string" || !KIND.test(kind)) {
    return {
      ok: false,
      message: "kind는 소문자·숫자·-로 된 1~20자여야 합니다.",
    };
  }
  return { ok: true, kind };
}

/** `PATCH /devices/{id}`의 본문: `{name}` — 사용자가 붙인 이름(목표 이름과 같은 규칙, 30자까지). null이면 이름을 지운다. */
export function parseRenameDevice(body: unknown): RenameDeviceParse {
  const problem = singleField(body, "name");
  if (problem !== null) return { ok: false, message: problem };
  const { name } = body as { name: unknown };
  if (name === null) return { ok: true, name: null };
  if (typeof name !== "string") {
    return { ok: false, message: "name은 문자열이거나 null이어야 합니다." };
  }
  const nameError = nameProblem(name, DEVICE_NAME_MAX_CHARS);
  return nameError === null
    ? { ok: true, name }
    : { ok: false, message: nameError };
}
