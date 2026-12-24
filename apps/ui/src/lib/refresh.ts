// 화면의 갱신 규칙 한 곳(docs/ui.md "갱신"): 보이는 동안 정한 간격마다, 숨으면 멈추고, 돌아오면 바로 한 번.
// 브라우저 탭이 여럿 열려도(웹으로 보기, 1.0.0 #6) 숨은 탭이 hub에 계속 묻지 않게 한다.
// 이 층은 DOM을 모른다 — 보이는지·돌아왔는지는 env로 받는다(앱은 components/common/Refresh의 브라우저 env를 쓴다).

/** 갱신이 보는 바깥: 화면이 보이는지, 보임이 바뀌거나 창으로 돌아온 때, 타이머. */
export interface RefreshEnv {
  isVisible(): boolean;
  /** 보임이 바뀌면 부른다. 해제 함수를 돌려준다. */
  onVisibilityChange(callback: () => void): () => void;
  /** 창(앱 창·브라우저 창)으로 포커스가 돌아오면 부른다. 해제 함수를 돌려준다. */
  onFocus(callback: () => void): () => void;
  setInterval(callback: () => void, ms: number): number;
  clearInterval(id: number): void;
  /** 경과 시간을 재는 단조 시계(ms) — 시스템 시각이 바뀌어도 거꾸로 가지 않는다. */
  now(): number;
}

// 숨었다 보이면서 포커스도 같이 오는 경우(창을 최소화했다 되살림) 한 번만 부르게, 이 안에 다시 온 것은 하나로 친다.
export const RETURN_DEDUPE_MS = 1000;

/**
 * 보이는 동안 intervalMs마다 run을 부르고, 숨으면 멈추고, 다시 보이면 바로 한 번 부른 뒤 간격을 새로 센다.
 * 목표 화면·홈처럼 열어 둔 채 보는 화면의 주기 갱신에 쓴다. 해제 함수를 돌려준다.
 */
export function refreshWhileVisible(
  run: () => void,
  intervalMs: number,
  env: RefreshEnv,
): () => void {
  let timer: number | undefined;
  function stopTimer(): void {
    if (timer !== undefined) {
      env.clearInterval(timer);
      timer = undefined;
    }
  }
  function startTimer(): void {
    stopTimer();
    if (env.isVisible()) {
      timer = env.setInterval(run, intervalMs);
    }
  }
  const off = env.onVisibilityChange(() => {
    if (env.isVisible()) {
      run();
    }
    startTimer();
  });
  startTimer();
  return () => {
    off();
    stopTimer();
  };
}

/**
 * 화면이 다시 보이거나 창으로 포커스가 돌아오면 run을 부른다(둘이 잇달아 오면 한 번). 주기 없이 "돌아왔을 때만" 다시 물으면 되는 것 —
 * 로그인 상태, 새 버전 확인 — 에 쓴다. 해제 함수를 돌려준다.
 */
export function onReturn(run: () => void, env: RefreshEnv): () => void {
  let last = Number.NEGATIVE_INFINITY;
  function returned(): void {
    if (!env.isVisible()) {
      return;
    }
    const now = env.now();
    if (now - last < RETURN_DEDUPE_MS) {
      return;
    }
    last = now;
    run();
  }
  const offVisibility = env.onVisibilityChange(returned);
  const offFocus = env.onFocus(returned);
  return () => {
    offVisibility();
    offFocus();
  };
}
