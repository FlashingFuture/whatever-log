import {
  ApiError,
  type DeviceList,
  type DeviceRow,
  deleteDevice,
  fetchDevices,
  renameDevice,
} from "../../api";
import {
  canDelete,
  deleteDetail,
  deviceKindView,
  deviceMeta,
  deviceNameValue,
  deviceTitle,
  reappearedNote,
  sortDevices,
} from "../../lib/devices";
import { errorText, HUB_UNREACHABLE_TEXT } from "../../lib/errorText";
import { createButton } from "../common/Button";
import { createConfirmScene } from "../common/ConfirmScene";
import { createForm, createFormHint, createTextInput } from "../common/Form";
import { createIcon } from "../common/Icon";
import { createModal } from "../common/Modal";
import { createStatusView } from "../common/StatusView";
import { createParagraph } from "../common/Text";
import styles from "./DevicesDialog.module.css";

/** 창이 hub에 바라는 것. 기본은 진짜 api이고, 모음 화면·시험은 가짜를 넣는다. */
export interface DevicesApi {
  fetchDevices: () => Promise<DeviceList>;
  renameDevice: (
    deviceId: string,
    name: string | null,
    email: string | null,
    session: string | null,
  ) => Promise<DeviceRow>;
  deleteDevice: (
    deviceId: string,
    email: string | null,
    session: string | null,
  ) => Promise<void>;
}

export interface DevicesDialogProps {
  /** 로그인이 필요한 상황(만료 등)이라는 응답을 받았다 — 계정 상태를 다시 확인하게 한다. */
  onSignedOut: () => void;
  api?: DevicesApi;
}

export interface DevicesDialog {
  open: () => Promise<void>;
  destroy: () => void;
}

const DEFAULT_API: DevicesApi = { fetchDevices, renameDevice, deleteDevice };

// 목록으로 돌아온 뒤 포커스를 둘 단추(어느 기기의 어느 단추). 장면을 갈아 끼우면 누른 단추가 사라지므로, 돌아온 자리의 짝 단추로 옮겨 준다.
type Focus = { device: string; role: "rename" | "delete" };

/**
 * "기기 관리" 창: 이 계정으로 동기화하는 기기들을 알아볼 수 있게 보여 주고(종류·이름·마지막 동기화·기록 수·"이 기기"·"다시 나타남"),
 * 이름을 붙이고, 쓰지 않는 기기를 지운다(기기는 10대까지라 자리를 비우는 용도다). 종류마다 다른 표시는 `lib/devices`의 표 한 곳에 있다.
 *
 * 장면은 목록 → 이름 바꾸기(폼) / 지우기 확인(공통 확인 장면)이다. 이 기기는 에이전트가 곧 다시 알리므로 지울 수 없다.
 * 목록·오류는 이 창 안의 일시적 상태라 클로저에 둔다(docs/ui.md).
 */
export function createDevicesDialog(props: DevicesDialogProps): DevicesDialog {
  const api = props.api ?? DEFAULT_API;
  const modal = createModal({ label: "기기 관리", onClose: () => {} });
  let devices: DeviceRow[] | null = null;
  // 목록을 받았을 때의 로그인(이메일·로그인 키). 이름 바꾸기·지우기 요청에 되돌려 보낸다(그 사이 로그인이 바뀌면 hub가 거절한다).
  let listEmail: string | null = null;
  let listSession: string | null = null;
  let failure: string | null = null;
  // 이름 바꾸기·지우기 요청이 진행 중이다. 그동안 창을 닫았다 다시 열면 목록을 새로 받지 않고 진행 중인 장면을 그대로 보인다 — 새로 받으면
  // 먼저 보낸 요청이 끝났을 때 새 장면을 덮어쓴다.
  let writing = false;
  let loadId = 0;

  /** 로그인이 필요하다는 응답이면 계정 상태를 다시 확인하게 하고, 실패는 그대로 올린다(장면이 사유를 보인다). */
  async function guarded(request: () => Promise<void>): Promise<void> {
    writing = true;
    try {
      await request();
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) {
        props.onSignedOut();
      }
      throw error;
    } finally {
      writing = false;
    }
  }

  function row(device: DeviceRow): HTMLLIElement {
    const now = new Date();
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

    const actions = document.createElement("div");
    actions.className = styles.actions;
    actions.append(
      tag(
        createButton({
          label: "이름 바꾸기",
          ariaLabel: `${title} 이름 바꾸기`,
          onClick: () => showRename(device),
        }),
        device.device_id,
        "rename",
      ),
    );
    if (canDelete(device)) {
      actions.append(
        tag(
          createButton({
            label: "지우기",
            ariaLabel: `${title} 지우기`,
            variant: "danger",
            onClick: () => showDelete(device),
          }),
          device.device_id,
          "delete",
        ),
      );
    } else {
      actions.append(
        createParagraph(
          "이 기기는 동기화 에이전트가 계속 알려서 지울 수 없어요.",
          styles.note,
        ),
      );
    }
    li.append(actions);
    return li;
  }

  /** 단추에 "어느 기기의 어느 단추인지"를 적어 둔다(목록으로 돌아온 뒤 포커스를 되돌릴 때 찾는다). */
  function tag(button: HTMLButtonElement, device: string, role: Focus["role"]) {
    button.dataset.device = device;
    button.dataset.role = role;
    return button;
  }

  function showList(focus?: Focus): void {
    const content = document.createElement("div");
    content.className = styles.root;
    if (devices === null) {
      content.append(
        failure === null
          ? createStatusView({ state: "loading" })
          : createStatusView({
              state: "error",
              message: failure,
              onRetry: () => void reload(),
            }),
      );
    } else {
      content.append(
        createParagraph(
          "이 계정으로 동기화하는 기기들이에요. 붙인 이름은 서버에 저장돼 다른 PC에서도 보여요. 쓰지 않는 기기를 지우면 자리가 비어요(10대까지).",
          styles.intro,
        ),
      );
      if (devices.length === 0) {
        content.append(
          createParagraph("아직 동기화한 기기가 없어요.", styles.empty),
        );
      } else {
        const list = document.createElement("ul");
        list.className = styles.list;
        list.append(...sortDevices(devices).map(row));
        content.append(list);
      }
    }
    modal.show({ title: "기기 관리", content });
    if (focus) {
      modal.body
        .querySelector<HTMLElement>(
          `button[data-device="${CSS.escape(focus.device)}"][data-role="${focus.role}"]`,
        )
        ?.focus({ preventScroll: true });
    }
  }

  function showRename(device: DeviceRow): void {
    const back = () => showList({ device: device.device_id, role: "rename" });
    const kit = createForm("device-name");
    const input = createTextInput(device.name ?? "");
    input.maxLength = 60; // 규칙(30자)은 hub·서버가 본다 — 붙여 넣은 긴 글이 칸을 넘치지 않을 만큼만 막는다
    kit.form.append(
      kit.field("name", "기기 이름", input),
      createFormHint(
        `비워 두면 "${deviceTitle({ ...device, name: null })}"처럼 종류로 불러요. 이름은 서버에 저장돼 다른 PC에서도 보여요.`,
      ),
      kit.actions("저장", back),
    );
    kit.form.addEventListener("submit", (event) => {
      event.preventDefault();
      kit.submit(() =>
        guarded(async () => {
          const saved = await api.renameDevice(
            device.device_id,
            deviceNameValue(input.value),
            listEmail,
            listSession,
          );
          devices = (devices ?? []).map((item) =>
            item.device_id === saved.device_id ? saved : item,
          );
          back();
        }),
      );
    });
    modal.show({ title: "기기 이름", content: kit.form, onBack: back });
    input.focus({ preventScroll: true });
  }

  function showDelete(device: DeviceRow): void {
    const content = createConfirmScene({
      question: `"${deviceTitle(device)}" 기기를 지울까요?`,
      detail: deleteDetail(device),
      confirmLabel: "지우기",
      onConfirm: () =>
        guarded(() =>
          api.deleteDevice(device.device_id, listEmail, listSession),
        ),
      onDone: () => {
        devices = (devices ?? []).filter(
          (item) => item.device_id !== device.device_id,
        );
        showList();
      },
      onCancel: () => showList({ device: device.device_id, role: "delete" }),
    });
    modal.show({
      title: "기기 지우기",
      content,
      onBack: () => showList({ device: device.device_id, role: "delete" }),
    });
  }

  /** 목록을 불러온다. 가장 최근 호출의 응답만 반영한다. */
  async function load(): Promise<void> {
    const id = ++loadId;
    failure = null;
    try {
      const loaded = await api.fetchDevices();
      if (id === loadId) {
        devices = loaded.devices;
        listEmail = loaded.email;
        listSession = loaded.session;
      }
    } catch (error) {
      if (id === loadId) {
        devices = null;
        // 목록을 못 받은 실패는 상태 조각이 "불러오지 못했습니다:"를 앞에 붙인다 — 다른 화면처럼 hub 문장을 쓴다.
        failure = errorText(error, HUB_UNREACHABLE_TEXT);
        if (error instanceof ApiError && error.status === 409) {
          props.onSignedOut();
        }
      }
    }
  }

  /** "불러오는 중"을 먼저 보이고(다시 시도를 눌러도 바로 바뀐다) 목록을 새로 받는다. */
  async function reload(): Promise<void> {
    devices = null;
    failure = null;
    showList();
    await load();
    showList();
  }

  return {
    async open() {
      if (writing) {
        modal.open();
        return;
      }
      modal.open();
      await reload();
    },
    destroy: () => modal.destroy(),
  };
}
