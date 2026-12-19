import { errorText, HUB_UNREACHABLE_TEXT } from "../../lib/errorText";
import {
  anchorForUnitChange,
  CURRENT_PERIOD_HINT,
  formatPeriod,
  isCurrentPeriod,
  type Period,
  type PeriodUnit,
  periodContaining,
  shiftPeriod,
} from "../../lib/period";
import { closePopover, isPopoverOpen, togglePopover } from "../common/Popover";
import { createSegmentedControl } from "../common/SegmentedControl";
import { createStatusView } from "../common/StatusView";
import { createStepper } from "../common/Stepper";
import { createCalendarPicker } from "./CalendarPicker";
import { createPeriodListPicker } from "./PeriodListPicker";
import styles from "./PeriodView.module.css";

// recorder의 기본 샘플링 간격(15초, apps/recorder/__main__.py의
// DEFAULT_INTERVAL_SECONDS)과 맞춰서, 현재 구간을 보고 있으면 "실시간으로
// 쌓이는" 느낌이 나게 주기적으로 다시 불러온다. 지난 구간은 더 바뀌지 않으니
// 다시 불러오지 않는다.
const REFRESH_INTERVAL_MS = 15_000;

const UNIT_OPTIONS: { value: PeriodUnit; label: string }[] = [
  { value: "day", label: "일" },
  { value: "week", label: "주" },
  { value: "month", label: "월" },
];

// 마지막으로 본 구간. 화면을 오가도(홈 → 상세 → 홈) 보던 단위와 날짜가 그대로
// 이어지게 하는 앱 안의 메모리다(새로 띄우면 오늘로 돌아간다).
let rememberedPeriod: Period | null = null;

export interface PeriodViewProps {
  /** 구간이 정해지면 그 구간의 내용을 만든다. 무엇을 보여주는지는 호출부 몫이다. */
  loadContent: (period: Period) => Promise<HTMLElement>;
  /**
   * 조회 단위·구간 이동 줄의 **왼쪽**에 나란히 놓을 조각(홈의 목표 캐러셀, 상세의 프로세스 이름). 한 번만 붙이고 구간이 바뀌어도 다시 그리지 않는다 —
   * 그 안의 포커스와 상태가 구간 이동에 지워지지 않는다. 얼마나 넓게 차지할지(flex)는 조각이 스스로 정한다.
   * 줄의 높이는 `--period-row-height`로 맞출 수 있다.
   */
  leading?: HTMLElement;
}

export interface PeriodView {
  element: HTMLElement;
  /** 화면을 가리지 않고 조용히 다시 불러온다(목표가 바뀐 뒤 등). 조회가 진행 중이면 끝난 뒤에 한 번 더 부른다. */
  refresh: () => void;
  /**
   * 보여 줄 것이 바뀌었다(목표 화면에서 고른 목표·구역을 바꿨다) — 진행 중인 조회의 응답은 버리고 바로 다시 불러온다. 보이던 내용은
   * 새 내용이 올 때까지 그대로 둔다(넘길 때마다 "불러오는 중"으로 깜박이지 않게). 실패하면 오류를 보인다(사용자가 일으킨 동작이다).
   */
  reload: () => void;
  /** 타이머·키보드 리스너·열린 팝업을 정리한다. 화면을 떠날 때 부른다. */
  destroy: () => void;
}

/**
 * 구간 이동(← 라벨 →)과 그 아래 내용을 묶은 화면 조각. 조회 단위(일/주/월)는 줄에 따로 놓지 않고 라벨을 누르면 열리는 팝업(달력/목록) 맨 위에 있다. 홈(프로세스별 합계)과 상세(한 프로세스의 칸별)가
 * 내용만 다르고 이동 방식은 같아서 한곳에 둔다. 상태(보고 있는 구간)는 여기 있다.
 */
export function createPeriodView(props: PeriodViewProps): PeriodView {
  let period = rememberedPeriod ?? periodContaining("day", new Date());
  // 구간을 빠르게 넘기면 이전 요청의 응답이 나중에 도착할 수 있다 — 가장
  // 최근에 보낸 요청의 응답만 그린다.
  let latestRequestId = 0;
  // 가장 최근 요청이 아직 끝나지 않았는지. 응답이 15초보다 늦어질 때 주기
  // 갱신이 계속 요청을 쌓으면서 latestRequestId를 올려, 정상 응답까지 낡은
  // 것으로 버려지는 걸 막는다 — 백그라운드 갱신은 최신 요청이 끝났을 때만 시작한다.
  // 이전 구간의 낡은 요청이 멈춰 있어도 갱신을 막지 않도록 최신 요청만 본다.
  let latestPending = false;
  // 요청이 진행 중이라 건너뛴 배경 갱신이 있는지. 그 요청은 갱신을 부른 변경(목표 저장 등)보다 먼저 시작했을
  // 수 있어 낡은 값을 가져올 수 있으므로, 끝난 뒤 한 번 더 불러온다.
  let refreshQueued = false;
  let destroyed = false;

  const element = document.createElement("div");
  const header = document.createElement("div");
  header.className = styles.header;
  // 구간이 바뀔 때 다시 그리는 것은 controls뿐이다. leading(캐러셀)은 header 안에 그대로 남는다.
  const controls = document.createElement("div");
  controls.className = styles.controls;
  if (props.leading) {
    header.append(props.leading, controls);
  } else {
    header.append(controls);
  }
  const content = document.createElement("div");
  element.append(header, content);

  /**
   * 내용을 갈아 끼운다. 포커스가 `data-focus-key`가 붙은 요소에 있었으면 새 내용의 같은 키 요소로 옮긴다 — 15초 갱신이나
   * 저장 뒤 다시 불러오기로 요약이 새로 그려져도 키보드 포커스가 body로 빠지지 않게(어떤 요소인지는 내용을 만드는 쪽이 정한다).
   */
  function replaceContent(next: HTMLElement): void {
    const focused = document.activeElement;
    const key =
      focused instanceof HTMLElement && content.contains(focused)
        ? focused.dataset.focusKey
        : undefined;
    content.replaceChildren(next);
    if (key !== undefined) {
      content
        .querySelector<HTMLElement>(`[data-focus-key="${CSS.escape(key)}"]`)
        ?.focus();
    }
  }

  function goTo(next: Period): void {
    period = next;
    rememberedPeriod = next;
    renderHeader();
    load();
  }

  function goPrev(): void {
    goTo(shiftPeriod(period, -1));
  }

  function goNext(): void {
    if (!isCurrentPeriod(period, new Date())) {
      goTo(shiftPeriod(period, 1));
    }
  }

  /** 팝업에서 고른 구간으로 이동하고, 다시 그려진 라벨 버튼으로 포커스를 돌린다. */
  function selectFromPicker(next: Period): void {
    closePopover();
    goTo(next);
    controls.querySelector<HTMLElement>('[aria-haspopup="dialog"]')?.focus();
  }

  /**
   * 날짜 라벨을 누르면 열리는 팝업: 맨 위에 조회 단위(일/주/월), 그 아래에 그 단위의 달력·목록. 단위를 바꾸면 구간을 그 단위로 옮기고 팝업을 새 라벨 버튼
   * 아래에 다시 연다(라벨이 바뀌면서 기준 버튼이 새로 그려지기 때문이다). 다시 열린 뒤 포커스는 방금 누른 단위 단추로 돌려 키보드로 이어서 바꿀 수 있게 한다.
   */
  function openPicker(anchor: HTMLButtonElement): void {
    const now = new Date();
    const picker =
      period.unit === "day"
        ? createCalendarPicker({
            selected: period,
            now,
            onSelect: selectFromPicker,
          })
        : createPeriodListPicker({
            unit: period.unit,
            selected: period,
            now,
            onSelect: selectFromPicker,
          });
    const panel = document.createElement("div");
    panel.className = styles.panel;
    panel.append(
      createSegmentedControl({
        options: UNIT_OPTIONS,
        selected: period.unit,
        ariaLabel: "조회 단위",
        onChange: (unit) => {
          closePopover();
          goTo(periodContaining(unit, anchorForUnitChange(period, new Date())));
          const next = controls.querySelector<HTMLButtonElement>(
            '[aria-haspopup="dialog"]',
          );
          if (next) {
            openPicker(next);
            document
              .querySelector<HTMLElement>(
                '[role="dialog"][aria-label="구간 선택"] [aria-pressed="true"]',
              )
              ?.focus();
          }
        },
      }),
      picker,
    );
    togglePopover(anchor, panel, "구간 선택");
  }

  // 마지막으로 그린 헤더가 "현재 구간" 상태였는지 — 주기 갱신 때 바뀐 경우에만
  // 헤더를 다시 그린다(열려 있는 팝업의 기준 버튼이 갈아치워지지 않게).
  let headerShowsCurrent = false;
  // 마지막으로 헤더를 그린 날짜. 과거 구간을 보는 중에도 자정이 지나면 팝업의
  // "미래" 판정(열 때 찍은 now 기준)이 틀려지므로, 날짜가 바뀌었는지도 본다.
  let headerDay = new Date().toDateString();

  function renderHeader(): void {
    const isCurrent = isCurrentPeriod(period, new Date());
    headerShowsCurrent = isCurrent;
    headerDay = new Date().toDateString();
    const focusKey = focusKeyWithin(controls);
    controls.replaceChildren(
      createStepper({
        label: formatPeriod(period),
        hint: isCurrent ? CURRENT_PERIOD_HINT[period.unit] : undefined,
        canGoPrev: true,
        canGoNext: !isCurrent,
        onPrev: goPrev,
        onNext: goNext,
        onLabelClick: openPicker,
      }),
    );
    // 헤더를 통째로 다시 그리면 눌렀던 버튼이 사라져 포커스가 body로 빠진다 —
    // 키보드로 같은 버튼을 이어서 누를 수 있게 같은 버튼으로 돌려놓는다.
    restoreFocus(controls, focusKey);
  }

  function load({ isBackgroundRefresh = false, quiet = false } = {}): void {
    if (isBackgroundRefresh && latestPending) {
      refreshQueued = true;
      return;
    }
    refreshQueued = false;
    const requestId = ++latestRequestId;
    latestPending = true;
    if (!isBackgroundRefresh && !quiet) {
      content.replaceChildren(createStatusView({ state: "loading" }));
    }

    props
      .loadContent(period)
      .then((loaded) => {
        if (requestId === latestRequestId && !destroyed) {
          replaceContent(loaded);
        }
      })
      .catch((error: unknown) => {
        // 주기적 갱신이 일시적으로 실패한 거라면(hub가 잠깐 재시작하는 중 등),
        // 이미 잘 보여주고 있던 화면을 에러 화면으로 덮어쓰지 않는다 — 다음
        // 주기에 다시 시도된다.
        if (
          requestId === latestRequestId &&
          !isBackgroundRefresh &&
          !destroyed
        ) {
          content.replaceChildren(
            createStatusView({
              state: "error",
              message: errorMessage(error),
              onRetry: () => load(),
            }),
          );
        }
      })
      .finally(() => {
        if (requestId === latestRequestId) {
          latestPending = false;
          if (refreshQueued && !destroyed) {
            load({ isBackgroundRefresh: true });
          }
        }
      });
  }

  function onKeyDown(event: KeyboardEvent): void {
    if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) {
      return;
    }
    // 모달(목표 관리)과 입력칸도 방향키를 자기 안에서 쓴다 — 글자 칸에서 커서를 옮기거나 모달 안에서 움직일
    // 때 뒤의 구간이 같이 넘어가면 안 된다.
    if (
      event.target instanceof Element &&
      event.target.closest("dialog, input, textarea, select")
    ) {
      return;
    }
    // 팝업(달력·목록)은 방향키를 자기 안에서 쓴다 — 뒤의 구간이 같이 넘어가면 안 된다.
    if (isPopoverOpen() || event.defaultPrevented) {
      return;
    }
    if (event.key === "ArrowLeft") {
      goPrev();
    } else if (event.key === "ArrowRight") {
      goNext();
    }
  }
  document.addEventListener("keydown", onKeyDown);

  const timer = setInterval(() => {
    const isCurrent = isCurrentPeriod(period, new Date());
    // 자정(혹은 월요일·1일)을 넘기면 보고 있던 구간이 더 이상 "현재"가 아니게
    // 된다 — 헤더를 다시 그려서 → 버튼을 켜고 "오늘" 표시를 뗀다. 열려 있던
    // 팝업은 미래/현재 표시가 틀려지므로 닫는다.
    if (
      isCurrent !== headerShowsCurrent ||
      new Date().toDateString() !== headerDay
    ) {
      closePopover();
      renderHeader();
    }
    if (isCurrent) {
      load({ isBackgroundRefresh: true });
    }
  }, REFRESH_INTERVAL_MS);

  renderHeader();
  load();

  return {
    element,
    refresh() {
      load({ isBackgroundRefresh: true });
    },
    reload() {
      load({ quiet: true });
    },
    destroy() {
      destroyed = true;
      clearInterval(timer);
      document.removeEventListener("keydown", onKeyDown);
      closePopover();
    },
  };
}

/** root 안에서 포커스를 가진 버튼을 다시 찾을 수 있게 하는 키(없으면 null). */
function focusKeyWithin(root: HTMLElement): string | null {
  const focused = document.activeElement;
  if (!(focused instanceof HTMLElement) || !root.contains(focused)) {
    return null;
  }
  return focusKey(focused);
}

function focusKey(element: HTMLElement): string {
  // 구간 라벨은 글자가 계속 바뀌니 팝업 표시(aria-haspopup)로 알아본다.
  if (element.hasAttribute("aria-haspopup")) {
    return "label";
  }
  return element.getAttribute("aria-label") ?? element.textContent ?? "";
}

function restoreFocus(root: HTMLElement, key: string | null): void {
  if (key === null) {
    return;
  }
  const buttons = [...root.querySelectorAll<HTMLButtonElement>("button")];
  // 방금 → 로 현재 구간에 닿아 "다음"이 꺼졌다면 "이전"으로 돌린다.
  (
    buttons.find((button) => focusKey(button) === key && !button.disabled) ??
    buttons.find((button) => focusKey(button) === "이전")
  )?.focus();
}

function errorMessage(error: unknown): string {
  return errorText(error, HUB_UNREACHABLE_TEXT);
}
