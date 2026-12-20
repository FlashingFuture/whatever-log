import { errorText, HUB_UNREACHABLE_TEXT } from "../../lib/errorText";
import { createStatusView } from "./StatusView";

/**
 * 다시 불러오는 방식.
 * - show: 내용을 "불러오는 중"으로 바꾸고 부른다(처음, 구간을 옮겼을 때). 실패하면 오류(다시 시도)를 보인다.
 * - quiet: 보이던 내용을 새 내용이 올 때까지 둔다(고른 목표를 바꿨을 때 — 깜박이지 않게). 진행 중인 조회의 응답은 버린다. 실패하면 오류.
 * - background: 주기 갱신. 조회가 진행 중이면 끝난 뒤 한 번 더 부르고, 실패해도 보이던 내용을 오류로 덮지 않는다(다음 주기에 다시 시도).
 */
export type LoadMode = "show" | "quiet" | "background";

export interface LiveContent {
  element: HTMLElement;
  load: (mode?: LoadMode) => void;
  /** 늦게 온 응답이 떠난 화면에 그려지지 않게 한다. */
  destroy: () => void;
}

/**
 * hub에서 받아 그리는 내용 자리. 가장 최근에 보낸 조회의 응답만 그리고, 갈아 끼울 때 포커스가 `data-focus-key`가 붙은 요소에 있었으면
 * 새 내용의 같은 키 요소로 옮긴다 — 15초 갱신으로 다시 그려져도 키보드 포커스가 body로 빠지지 않게(어떤 요소인지는 내용을 만드는 쪽이 정한다).
 * 구간 화면(`PeriodView`)과 홈이 같이 쓴다. 언제 다시 부를지(타이머)는 쓰는 쪽이 정한다.
 */
export function createLiveContent(
  loadContent: () => Promise<HTMLElement>,
): LiveContent {
  const element = document.createElement("div");
  // 빠르게 다시 부르면 이전 요청의 응답이 나중에 도착할 수 있다 — 가장 최근에 보낸 요청의 응답만 그린다.
  let latestRequestId = 0;
  // 가장 최근 요청이 아직 끝나지 않았는지. 응답이 갱신 주기보다 늦어질 때 주기 갱신이 계속 요청을 쌓으면서 latestRequestId를 올려,
  // 정상 응답까지 낡은 것으로 버려지는 걸 막는다 — 배경 갱신은 최신 요청이 끝났을 때만 시작한다.
  let latestPending = false;
  // 요청이 진행 중이라 건너뛴 배경 갱신이 있는지. 그 요청은 갱신을 부른 변경(목표 저장 등)보다 먼저 시작했을 수 있어 낡은 값을
  // 가져올 수 있으므로, 끝난 뒤 한 번 더 불러온다.
  let refreshQueued = false;
  let destroyed = false;

  function replaceContent(next: HTMLElement): void {
    const focused = document.activeElement;
    const key =
      focused instanceof HTMLElement && element.contains(focused)
        ? focused.dataset.focusKey
        : undefined;
    element.replaceChildren(next);
    if (key !== undefined) {
      element
        .querySelector<HTMLElement>(`[data-focus-key="${CSS.escape(key)}"]`)
        ?.focus();
    }
  }

  function load(mode: LoadMode = "show"): void {
    const background = mode === "background";
    if (background && latestPending) {
      refreshQueued = true;
      return;
    }
    refreshQueued = false;
    const requestId = ++latestRequestId;
    latestPending = true;
    if (mode === "show") {
      element.replaceChildren(createStatusView({ state: "loading" }));
    }

    loadContent()
      .then((loaded) => {
        if (requestId === latestRequestId && !destroyed) {
          replaceContent(loaded);
        }
      })
      .catch((error: unknown) => {
        // 주기 갱신이 잠깐 실패한 거라면(hub가 재시작하는 중 등) 잘 보이던 화면을 오류로 덮지 않는다.
        if (requestId === latestRequestId && !background && !destroyed) {
          element.replaceChildren(
            createStatusView({
              state: "error",
              message: errorText(error, HUB_UNREACHABLE_TEXT),
              onRetry: () => load(),
            }),
          );
        }
      })
      .finally(() => {
        if (requestId === latestRequestId) {
          latestPending = false;
          if (refreshQueued && !destroyed) {
            load("background");
          }
        }
      });
  }

  return {
    element,
    load,
    destroy() {
      destroyed = true;
    },
  };
}
