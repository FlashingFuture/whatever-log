import type { DeviceRow } from "../../api";
import { deviceNameValue, deviceTitle } from "../../lib/devices";
import { createForm, createFormHint, createTextInput } from "../common/Form";

/**
 * 기기 이름 바꾸기 폼: 지금 이름을 채운 칸 하나와 저장·취소. 비우면 종류로 부른다는 안내를 함께 둔다.
 * 저장하면 다듬은 이름(비면 null — `lib/devices`)을 onSave로 넘기고, 실패하면 폼이 사유를 보인다(공통 폼).
 * 칸은 함께 돌려준다 — 장면을 연 뒤 창이 포커스를 둔다.
 */
export function createDeviceNameForm(props: {
  device: DeviceRow;
  onSave: (name: string | null) => Promise<void>;
  onCancel: () => void;
}): { form: HTMLFormElement; input: HTMLInputElement } {
  const kit = createForm("device-name");
  const input = createTextInput(props.device.name ?? "");
  input.maxLength = 60; // 규칙(30자)은 hub·서버가 본다 — 붙여 넣은 긴 글이 칸을 넘치지 않을 만큼만 막는다
  kit.form.append(
    kit.field("name", "기기 이름", input),
    createFormHint(
      `비워 두면 "${deviceTitle({ ...props.device, name: null })}"처럼 종류로 불러요. 이름은 서버에 저장돼 다른 PC에서도 보여요.`,
    ),
    kit.actions("저장", props.onCancel),
  );
  kit.form.addEventListener("submit", (event) => {
    event.preventDefault();
    kit.submit(() => props.onSave(deviceNameValue(input.value)));
  });
  return { form: kit.form, input };
}
