import {
  onReturn as onReturnWith,
  type RefreshEnv,
  refreshWhileVisible as refreshWhileVisibleWith,
} from "../../lib/refresh";

/** 브라우저의 보임(`visibilitychange`)·포커스·타이머로 만든 갱신 env. 화면과 컴포넌트는 아래 두 함수를 쓴다. */
export const browserRefreshEnv: RefreshEnv = {
  isVisible: () => document.visibilityState !== "hidden",
  onVisibilityChange(callback) {
    document.addEventListener("visibilitychange", callback);
    return () => document.removeEventListener("visibilitychange", callback);
  },
  onFocus(callback) {
    window.addEventListener("focus", callback);
    return () => window.removeEventListener("focus", callback);
  },
  setInterval: (callback, ms) => window.setInterval(callback, ms),
  clearInterval: (id) => window.clearInterval(id),
  // 잇달아 온 복귀를 가르는 경과 시간이라 단조 시계를 쓴다 — 시스템 시각을 뒤로 돌려도 복귀를 놓치지 않는다.
  now: () => performance.now(),
};

/** 보이는 동안 intervalMs마다 run, 숨으면 멈추고 돌아오면 바로(lib/refresh). 해제 함수를 돌려준다. */
export function refreshWhileVisible(
  run: () => void,
  intervalMs: number,
): () => void {
  return refreshWhileVisibleWith(run, intervalMs, browserRefreshEnv);
}

/** 화면이 다시 보이거나 창으로 돌아오면 run(lib/refresh). 해제 함수를 돌려준다. */
export function onReturn(run: () => void): () => void {
  return onReturnWith(run, browserRefreshEnv);
}
