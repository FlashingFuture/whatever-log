// 컴포넌트 모음 화면(src/catalog, docs/ui.md "컴포넌트 모음 화면")이 컴포넌트를 빠뜨리지 않는지 본다.
// 새 컴포넌트는 모음에 모습을 더하거나, hub에 묻거나 창 전체를 맡아 따로 그릴 수 없으면 아래 표에 이유를 적는다.

import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const SRC = fileURLToPath(new URL("../../src/", import.meta.url));
const COMPONENTS = join(SRC, "components");
const ENTRIES = join(SRC, "catalog", "entries");

/** 모음에 없는 컴포넌트와 그 이유. 이유가 사라지면(가짜 자료로 그릴 수 있게 되면) 모음으로 옮긴다. */
const NOT_IN_CATALOG: Record<string, string> = {
  "common/LiveContent":
    "hub에서 받아 그리는 내용 자리(그리는 것은 받은 내용) — 상태 조각(status-view)은 모음에 있고 갱신은 화면 시험이 본다",
  "common/ExternalLink":
    "바깥 링크를 hub에 열어 달라고 하는 동작 — 쓰는 곳(동기화 창의 '자세히 알아보기', 새 버전 알림)이 모음에 있다",
  "common/Refresh":
    "갱신 시점(그리는 것이 아니다 — 규칙은 lib/refresh의 단위 시험이 본다)",
  "common/Text": "문단 하나를 만드는 조각 — 모든 화면·컴포넌트가 쓴다",
  "common/Form":
    "폼들이 쓰는 틀과 입력 칸 — 폼(GoalForm·AlertForm·ScheduleForm)으로 모음에 있다",
  "account/AccountMenu":
    "로그인 상태 저장소(hub)를 읽어 메뉴의 계정 묶음을 만든다 — 메뉴 모양은 menu-panel, 동작은 화면 시험이 본다",
  "account/DeviceList":
    "기기 관리 창의 목록 장면 — 창(dialog-devices)의 장면으로 모음에 있다",
  "account/DeviceNameForm":
    "기기 관리 창의 이름 바꾸기 장면 — 창(dialog-devices-rename)의 장면으로 모음에 있다",
  "account/PrivacyNote":
    "로그인 팝업과 계정 관리 화면이 함께 쓰는 안내 문장과 문서 링크 — 화면 시험이 본다",
  "goals/TargetList":
    "목표 연결 관리(goal-processes)의 줄·칸 조각 — 그 항목으로 모음에 있다",
  "goals/panelScroll":
    "두 칸 목록을 다시 그릴 때 스크롤 위치를 잇는다(그리는 것이 아니다)",
  "report/ReportSlots":
    "hub에 보고서를 묻는 자리 — 그리는 보고서 자리(goal-report)는 모음에 있다",
  "report/ReportMailSettings":
    "hub에 보고서 메일 구독과 목표를 묻는 구역 — 그리는 내용(report-mail-body)과 신청 폼(schedule-form)은 모음에 있고 동작은 화면 시험이 본다",
  "sync/SyncBoard":
    "동기화 창의 두 칸 목록 — 창(dialog-sync)의 장면으로 모음에 있다",
  "sync/SyncResultView":
    "동기화 창의 결과 장면 — 창(dialog-sync-result)의 장면으로 모음에 있다",
  "usage/SummaryParts":
    "요약의 칸 조각 — 쓰는 두 요약(usage-summary 항목)으로 모음에 있다",
  "usage/iconStatus": "아이콘 실패 기록(그리는 것이 아니다)",
};

function componentFiles(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) {
      return componentFiles(path);
    }
    return entry.name.endsWith(".ts") ? [path] : [];
  });
}

/** `components/` 아래의 이름(`common/Button`)들. */
function componentNames(): string[] {
  return componentFiles(COMPONENTS).map((file) =>
    relative(COMPONENTS, file).replace(/\\/g, "/").replace(/\.ts$/, ""),
  );
}

/** 모음 항목 파일들이 불러오는 컴포넌트 이름들. */
function catalogImports(): Set<string> {
  const names = new Set<string>();
  for (const file of readdirSync(ENTRIES)) {
    const text = readFileSync(join(ENTRIES, file), "utf8");
    for (const match of text.matchAll(
      /from "\.\.\/\.\.\/components\/([^"]+)"/g,
    )) {
      names.add(match[1]);
    }
  }
  return names;
}

test("모든 컴포넌트가 모음 화면에 있거나, 없는 이유가 적혀 있다", () => {
  const shown = catalogImports();
  const missing = componentNames().filter(
    (name) => !shown.has(name) && !(name in NOT_IN_CATALOG),
  );
  assert.deepEqual(
    missing,
    [],
    "모음 화면(src/catalog/entries)에 모습을 더하거나 NOT_IN_CATALOG에 이유를 적으세요",
  );
});

test("없는 이유가 적힌 컴포넌트는 실제로 있고, 모음에도 없다", () => {
  const names = new Set(componentNames());
  const shown = catalogImports();
  const stale = Object.keys(NOT_IN_CATALOG).filter(
    (name) => !names.has(name) || shown.has(name),
  );
  assert.deepEqual(
    stale,
    [],
    "지워졌거나 이미 모음에 있는 컴포넌트는 표에서 빼세요",
  );
});
