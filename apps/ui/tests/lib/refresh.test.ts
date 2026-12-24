import assert from "node:assert/strict";
import { test } from "node:test";

import {
  onReturn,
  RETURN_DEDUPE_MS,
  type RefreshEnv,
  refreshWhileVisible,
} from "../../src/lib/refresh.ts";

/** 손으로 움직이는 가짜 브라우저: 보임·포커스를 바꾸고 시간을 흘린다. */
function fakeEnv() {
  let visible = true;
  let now = 0;
  let nextId = 1;
  const intervals = new Map<
    number,
    { callback: () => void; ms: number; due: number }
  >();
  const visibility = new Set<() => void>();
  const focus = new Set<() => void>();
  const env: RefreshEnv = {
    isVisible: () => visible,
    onVisibilityChange(callback) {
      visibility.add(callback);
      return () => visibility.delete(callback);
    },
    onFocus(callback) {
      focus.add(callback);
      return () => focus.delete(callback);
    },
    setInterval(callback, ms) {
      const id = nextId++;
      intervals.set(id, { callback, ms, due: now + ms });
      return id;
    },
    clearInterval: (id) => void intervals.delete(id),
    now: () => now,
  };
  return {
    env,
    advance(ms: number) {
      const end = now + ms;
      for (;;) {
        const next = [...intervals.values()]
          .filter((timer) => timer.due <= end)
          .sort((a, b) => a.due - b.due)[0];
        if (next === undefined) break;
        now = next.due;
        next.due += next.ms;
        next.callback();
      }
      now = end;
    },
    setVisible(value: boolean) {
      visible = value;
      for (const callback of [...visibility]) callback();
    },
    focus() {
      for (const callback of [...focus]) callback();
    },
    listeners: () => visibility.size + focus.size,
    timers: () => intervals.size,
  };
}

test("보이는 동안 간격마다 부르고, 숨으면 멈추고, 돌아오면 바로 부른 뒤 간격을 새로 센다", () => {
  const browser = fakeEnv();
  let runs = 0;
  refreshWhileVisible(() => runs++, 15_000, browser.env);

  browser.advance(30_000);
  assert.equal(runs, 2);

  browser.setVisible(false);
  browser.advance(60_000);
  assert.equal(runs, 2); // 숨은 동안은 묻지 않는다

  browser.advance(5_000);
  browser.setVisible(true);
  assert.equal(runs, 3); // 돌아오면 바로
  browser.advance(14_999);
  assert.equal(runs, 3);
  browser.advance(1);
  assert.equal(runs, 4); // 돌아온 때부터 15초
});

test("숨은 채로 시작하면 보일 때까지 부르지 않는다", () => {
  const browser = fakeEnv();
  browser.setVisible(false);
  let runs = 0;
  refreshWhileVisible(() => runs++, 15_000, browser.env);
  browser.advance(60_000);
  assert.equal(runs, 0);
  browser.setVisible(true);
  assert.equal(runs, 1);
});

test("해제하면 타이머와 듣기를 모두 거둔다", () => {
  const browser = fakeEnv();
  let runs = 0;
  const stop = refreshWhileVisible(() => runs++, 15_000, browser.env);
  const stopReturn = onReturn(() => runs++, browser.env);
  stop();
  stopReturn();
  browser.advance(60_000);
  browser.setVisible(false);
  browser.setVisible(true);
  browser.focus();
  assert.equal(runs, 0);
  assert.equal(browser.timers(), 0);
  assert.equal(browser.listeners(), 0);
});

test("돌아오면 한 번 부르고, 보임과 포커스가 잇달아 와도 한 번이다", () => {
  const browser = fakeEnv();
  let runs = 0;
  onReturn(() => runs++, browser.env);

  browser.setVisible(false);
  assert.equal(runs, 0); // 숨을 때는 부르지 않는다
  browser.advance(10_000);
  browser.setVisible(true);
  browser.focus();
  assert.equal(runs, 1);

  browser.advance(RETURN_DEDUPE_MS);
  browser.focus(); // 다른 창을 보다 돌아왔다
  assert.equal(runs, 2);
});
