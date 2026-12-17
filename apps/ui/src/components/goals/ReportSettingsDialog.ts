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
import { createModal } from "../common/Modal";

export interface ReportSettingsDialog {
  /** 지금 설정으로 폼을 채워 연다. */
  open: (current: DailyReportSettings) => void;
  destroy: () => void;
}

export interface ReportSettingsDialogProps {
  /** 저장했다(홈 카드를 다시 불러오게 한다). */
  onSaved: () => void;
  /** 어떤 방식으로든 닫혔다(열었던 단추로 포커스를 돌려주는 데 쓴다). */
  onClose: () => void;
  /** 저장을 hub로 보내는 함수. 앱은 지정하지 않고(`../../api`), 모음 화면·시험이 가짜를 넣는다. */
  api?: {
    saveDailyReportSettings(
      input: DailyReportSettingsInput,
    ): Promise<DailyReportSettings>;
  };
}

/**
 * 하루 보고서 알림 설정 창: 켜짐과 받을 시각(아무 시각이나, 이 PC의 시간대). 앱 전체에 하나다. 홈 "오늘의 알림" 카드에서 연다 — 카드는 15초마다
 * 다시 그려지므로 창은 카드 밖(페이지)에 붙인다. 값의 규칙은 hub가 검증하고, 틀리면 칸 옆에 그 문장을 보인다.
 */
export function createReportSettingsDialog(
  props: ReportSettingsDialogProps,
): ReportSettingsDialog {
  const api = props.api ?? { saveDailyReportSettings };
  const modal = createModal({
    label: "하루 보고서 알림",
    onClose: props.onClose,
  });

  // 지금 열린 폼의 번호. 저장 중에 취소하고 다시 열면 요청은 그대로 진행된다 — 그 늦은 응답이 새로 연 폼을 닫지 않게 한다.
  let currentForm = 0;

  function form(current: DailyReportSettings): HTMLElement {
    const formId = ++currentForm;
    const kit = createForm("report-settings");
    const enabled = createCheckbox(
      "어제 보고서가 준비되면 알림 받기",
      current.enabled,
    );
    const sendTime = createTimeInput(current.send_time);
    const syncDisabled = (): void => {
      sendTime.disabled = !enabled.input.checked;
    };
    enabled.input.addEventListener("change", syncDisabled);
    syncDisabled();

    const hint = createFormHint(
      '매일 이 시각에 어제 보고서를 작성하고 "준비됐어요" 알림 하나를 보내요(목표 이름·시간은 알림에 싣지 않아요). 00:05 전으로 정하면 00:05에 보내요. 알림을 꺼도 보고서는 보고서 탭에서 볼 수 있어요.',
    );

    kit.form.append(
      kit.field("enabled", "알림", enabled.label),
      kit.field("send_time", "받을 시각", sendTime),
      hint,
      kit.actions("저장", () => modal.close()),
    );
    kit.form.addEventListener("submit", (event) => {
      event.preventDefault();
      kit.submit(async () => {
        await api.saveDailyReportSettings({
          enabled: enabled.input.checked,
          send_time: sendTime.value,
        });
        if (formId === currentForm) {
          modal.close();
        }
        props.onSaved();
      });
    });
    return kit.form;
  }

  return {
    open(current) {
      modal.show({ title: "하루 보고서 알림", content: form(current) });
      modal.open();
    },
    destroy: modal.destroy,
  };
}
