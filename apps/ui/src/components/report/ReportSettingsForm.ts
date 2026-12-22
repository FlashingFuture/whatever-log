import {
  type DailyReportSettings,
  type DailyReportSettingsInput,
  saveDailyReportSettings,
} from "../../api";
import {
  createCheckbox,
  createForm,
  createFormHint,
  createTimeInput,
} from "../common/Form";

export interface ReportSettingsFormProps {
  /** 지금 설정(폼의 처음 값). */
  current: DailyReportSettings;
  /** 저장을 hub로 보내는 함수. 앱은 지정하지 않고(`../../api`), 모음 화면·시험이 가짜를 넣는다. */
  api?: {
    saveDailyReportSettings(
      input: DailyReportSettingsInput,
    ): Promise<DailyReportSettings>;
  };
}

/**
 * 하루 보고서 알림 설정 폼: 켜짐과 받을 시각(아무 시각이나, 이 PC의 시간대). 보고서 설정 화면에 그대로 놓이고, 저장하면 폼 아래에 "저장했어요."를 보인다.
 * 값의 규칙은 hub가 검증하고, 틀리면 칸 옆에 그 문장을 보인다.
 */
export function createReportSettingsForm(
  props: ReportSettingsFormProps,
): HTMLElement {
  const api = props.api ?? { saveDailyReportSettings };
  const kit = createForm("report-settings");
  const enabled = createCheckbox(
    "어제 보고서가 준비되면 알림 받기",
    props.current.enabled,
  );
  const sendTime = createTimeInput(props.current.send_time);
  const syncDisabled = (): void => {
    sendTime.disabled = !enabled.input.checked;
  };
  enabled.input.addEventListener("change", syncDisabled);
  syncDisabled();

  const hint = createFormHint(
    '매일 이 시각에 어제 보고서를 작성하고 "준비됐어요" 알림 하나를 보내요(목표 이름·시간은 알림에 싣지 않아요). 00:05 전으로 정하면 00:05에 보내요. 알림을 꺼도 보고서는 보고서 화면에서 볼 수 있어요.',
  );

  // 저장 결과(비어 있으면 자리를 차지하지 않게 숨긴다). 값을 다시 바꾸면 지운다 — 바꾼 값이 저장된 것처럼 보이지 않게.
  const saved = document.createElement("p");
  saved.setAttribute("role", "status");
  saved.hidden = true;
  const clearSaved = (): void => {
    saved.textContent = "";
    saved.hidden = true;
  };
  enabled.input.addEventListener("change", clearSaved);
  sendTime.addEventListener("input", clearSaved);

  kit.form.append(
    kit.field("enabled", "알림", enabled.label),
    kit.field("send_time", "받을 시각", sendTime),
    hint,
    kit.actions("저장"),
    saved,
  );
  kit.form.addEventListener("submit", (event) => {
    event.preventDefault();
    clearSaved();
    const sent = { enabled: enabled.input.checked, send_time: sendTime.value };
    kit.submit(async () => {
      await api.saveDailyReportSettings(sent);
      // 저장하는 동안 값을 고쳤으면 알리지 않는다 — 화면의 값은 아직 저장되지 않았다.
      if (
        enabled.input.checked === sent.enabled &&
        sendTime.value === sent.send_time
      ) {
        saved.textContent = "저장했어요.";
        saved.hidden = false;
      }
    });
  });
  return kit.form;
}
