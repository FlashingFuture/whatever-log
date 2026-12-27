// 기기 관리 창의 순수 로직: 기기 종류의 표시(표 한 곳), 부를 이름, 표시 순서, 시각 문장, 지울 수 있는지. DOM·hub를 모른다(lib 층).
import { relativeTime } from "./syncStatus.ts";

export interface DeviceLike {
  device_id: string;
  kind: string | null;
  name: string | null;
  last_seen_at: string;
  reappeared_at: string | null;
  rows: number;
  is_this_device: boolean;
}

/** 기기 종류 아이콘의 이름(`components/common/Icon`에 같은 이름의 그림이 있다 — 없으면 타입 오류). */
export type DeviceIcon = "monitor" | "device";

/** 기기 종류 하나의 표시: 종류 이름과 아이콘. */
export interface DeviceKindView {
  label: string;
  icon: DeviceIcon;
}

/**
 * 종류 → 표시. **새 종류(모바일 앱 등)는 여기에 한 줄 더한다** — 창은 이 표만 본다. 서버는 종류의 목록을 닫지 않아서(docs/server.md "기기")
 * 새 앱이 이 화면보다 먼저 새 종류를 보낼 수 있고, 표에 없는 종류와 종류를 알리지 않은 옛 앱의 기기는 기본 표시로 보인다.
 */
const DEVICE_KINDS: Readonly<Record<string, DeviceKindView>> = {
  windows: { label: "Windows PC", icon: "monitor" },
};

const UNKNOWN_KIND: DeviceKindView = { label: "기기", icon: "device" };

/** 기기 종류의 표시. 모르는 종류·null은 기본 표시. */
export function deviceKindView(kind: string | null): DeviceKindView {
  return kind !== null && Object.hasOwn(DEVICE_KINDS, kind)
    ? DEVICE_KINDS[kind]
    : UNKNOWN_KIND;
}

/**
 * 목록에서 부르는 이름: 사용자가 붙인 이름, 없으면 "종류 + 기기 ID 앞 6글자"(Windows PC a1b2c3). 이름을 붙이지 않은 같은 종류의 기기끼리도
 * 구분되게 ID 조각을 붙인다(기기 ID는 무작위 번호라 개인 정보가 아니다).
 */
export function deviceTitle(device: DeviceLike): string {
  return (
    device.name ??
    `${deviceKindView(device.kind).label} ${device.device_id.slice(0, 6)}`
  );
}

/** 이 기기가 맨 위, 나머지는 최근에 동기화한 순(같으면 기기 ID 순). */
export function sortDevices<T extends DeviceLike>(devices: readonly T[]): T[] {
  return [...devices].sort((a, b) => {
    if (a.is_this_device !== b.is_this_device) {
      return a.is_this_device ? -1 : 1;
    }
    if (a.last_seen_at !== b.last_seen_at) {
      return a.last_seen_at < b.last_seen_at ? 1 : -1;
    }
    return a.device_id < b.device_id ? -1 : 1;
  });
}

/** 줄 아래의 작은 글: 종류 · 마지막 동기화 · 서버에 있는 기록 줄 수. */
export function deviceMeta(device: DeviceLike, now: Date): string {
  const when = relativeTime(device.last_seen_at, now);
  return [
    deviceKindView(device.kind).label,
    when ? `${when} 동기화` : "동기화 시각을 알 수 없음",
    `기록 ${device.rows}줄`,
  ].join(" · ");
}

/**
 * 지운 기기가 다시 동기화했다는 안내(아니면 null). 막지 않고 보이기만 한다(1.0.0 결정) — 그 PC에서 동기화를 켜 둔 채라면 사용자가 원해서 다시 쓰는
 * 것이다. 다시 지우면 이 안내도 사라진다.
 */
export function reappearedNote(device: DeviceLike, now: Date): string | null {
  if (device.reappeared_at === null) {
    return null;
  }
  const when = relativeTime(device.reappeared_at, now);
  return `지운 뒤 다시 나타났어요${when ? `(${when})` : ""}. 그 기기에서 동기화를 계속하고 있어요. 쓰지 않는 기기라면 그 기기에서 로그아웃한 뒤 다시 지워 주세요.`;
}

/** 지울 수 있는지: 이 기기는 에이전트가 다음 주기에 다시 알리므로 지워도 소용이 없어 지울 수 없다. */
export function canDelete(device: DeviceLike): boolean {
  return !device.is_this_device;
}

/** 삭제 확인 문장: 무엇이 지워지고 무엇은 그대로인지. */
export function deleteDetail(device: DeviceLike): string {
  return `이 기기가 서버에 보낸 달성 기록 ${device.rows}줄과 이름이 지워져요. 목표와 다른 기기의 기록은 그대로예요. 그 기기에서 동기화를 계속하면 "다시 나타남"으로 목록에 돌아와요.`;
}

/**
 * 이름 칸의 글을 보낼 값으로: 앞뒤 공백을 다듬고 NFC로 맞추며, 비면 null(이름을 지워 종류로 부른다). 길이·글자 규칙은 hub·서버가 본다(폼은 규칙을
 * 다시 구현하지 않는다 — 칸별 오류를 그대로 보인다).
 */
export function deviceNameValue(text: string): string | null {
  const trimmed = text.trim().normalize("NFC");
  return trimmed === "" ? null : trimmed;
}
