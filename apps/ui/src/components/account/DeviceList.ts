import type { DeviceRow } from "../../api";
import {
  canDelete,
  deviceKindView,
  deviceMeta,
  deviceTitle,
  reappearedNote,
  sortDevices,
} from "../../lib/devices";
import { createButton } from "../common/Button";
import { createIcon } from "../common/Icon";
import { createParagraph } from "../common/Text";
import styles from "./DevicesDialog.module.css";

/** 기기 줄의 단추가 부르는 동작(장면을 바꾸는 것은 창이 한다). */
export interface DeviceListActions {
  onRename: (device: DeviceRow) => void;
  onDelete: (device: DeviceRow) => void;
}

/** 단추의 역할 — 목록으로 돌아온 뒤 포커스를 되돌릴 짝 단추를 찾을 때 쓴다(`data-device`·`data-role`). */
export type DeviceButtonRole = "rename" | "delete";

/**
 * 기기 관리 창의 목록 장면 내용: 안내와 기기 줄들(정렬은 `lib/devices`). 기기마다 종류 아이콘·이름·"이 기기"·마지막 동기화·기록 수,
 * "다시 나타남" 안내, 이름 바꾸기와 지우기(이 기기는 지울 수 없다는 까닭). 단추에는 어느 기기의 어느 단추인지 적어 둔다.
 */
export function createDeviceList(
  devices: readonly DeviceRow[],
  actions: DeviceListActions,
  now: Date = new Date(),
): HTMLElement[] {
  const intro = createParagraph(
    "이 계정으로 동기화하는 기기들이에요. 붙인 이름은 서버에 저장돼 다른 PC에서도 보여요. 쓰지 않는 기기를 지우면 자리가 비어요(10대까지).",
    styles.intro,
  );
  if (devices.length === 0) {
    return [
      intro,
      createParagraph("아직 동기화한 기기가 없어요.", styles.empty),
    ];
  }
  const list = document.createElement("ul");
  list.className = styles.list;
  list.append(
    ...sortDevices([...devices]).map((device) => row(device, actions, now)),
  );
  return [intro, list];
}

function row(
  device: DeviceRow,
  actions: DeviceListActions,
  now: Date,
): HTMLLIElement {
  const title = deviceTitle(device);
  const li = document.createElement("li");
  li.className = styles.row;

  const head = document.createElement("div");
  head.className = styles.head;
  const icon = document.createElement("span");
  icon.className = styles.icon;
  icon.append(createIcon(deviceKindView(device.kind).icon, 20));
  const name = document.createElement("span");
  name.className = styles.name;
  name.textContent = title;
  head.append(icon, name);
  if (device.is_this_device) {
    const badge = document.createElement("span");
    badge.className = styles.badge;
    badge.textContent = "이 기기";
    head.append(badge);
  }
  li.append(head, createParagraph(deviceMeta(device, now), styles.meta));

  const note = reappearedNote(device, now);
  if (note) {
    li.append(createParagraph(note, styles.reappeared));
  }

  const buttons = document.createElement("div");
  buttons.className = styles.actions;
  buttons.append(
    tag(
      createButton({
        label: "이름 바꾸기",
        ariaLabel: `${title} 이름 바꾸기`,
        onClick: () => actions.onRename(device),
      }),
      device.device_id,
      "rename",
    ),
  );
  if (canDelete(device)) {
    buttons.append(
      tag(
        createButton({
          label: "지우기",
          ariaLabel: `${title} 지우기`,
          variant: "danger",
          onClick: () => actions.onDelete(device),
        }),
        device.device_id,
        "delete",
      ),
    );
  } else {
    buttons.append(
      createParagraph(
        "이 기기는 동기화 에이전트가 계속 알려서 지울 수 없어요.",
        styles.note,
      ),
    );
  }
  li.append(buttons);
  return li;
}

/** 단추에 "어느 기기의 어느 단추인지"를 적어 둔다(목록으로 돌아온 뒤 포커스를 되돌릴 때 찾는다). */
function tag(
  button: HTMLButtonElement,
  device: string,
  role: DeviceButtonRole,
): HTMLButtonElement {
  button.dataset.device = device;
  button.dataset.role = role;
  return button;
}
