import { getJson, SHORT_REQUEST_TIMEOUT_MS, sendJson } from "./client.ts";

/** 실행 가능 목록: 실행 단추를 그릴 이름들(`processes`)과, 그중 사용자가 실행 목록에서 숨긴 이름들(`hidden`). */
export interface Launchable {
  processes: string[];
  hidden: string[];
}

/** 화면에서 바로 실행할 수 있는 프로세스들. hub가 recorder가 기록한 경로를 보고 정한다(경로는 화면에 오지 않는다). */
export function fetchLaunchable(): Promise<Launchable> {
  return getJson<Launchable>(
    "/api/processes/launchable",
    SHORT_REQUEST_TIMEOUT_MS,
  );
}

/** 이 이름의 프로그램을 띄워 달라고 hub에 요청한다(이름만 보낸다). 실행할 수 없으면 ApiError(404), 띄우지 못하면 ApiError(503). */
export async function launchProcess(name: string): Promise<void> {
  await sendJson<void>(
    "POST",
    `/api/processes/${encodeURIComponent(name)}/launch`,
    undefined,
    SHORT_REQUEST_TIMEOUT_MS,
  );
}

/**
 * 목표에 연결한 사이트를 그 브라우저로 열어 달라고 hub에 요청한다(브라우저 이름과 도메인만 보낸다 — hub가 `https://<도메인>/`을 연다).
 * 연결하지 않은 사이트이거나 브라우저를 띄울 수 없으면 ApiError(404), 띄우지 못하면 ApiError(503).
 */
export async function openSite(browser: string, domain: string): Promise<void> {
  await sendJson<void>(
    "POST",
    "/api/sites/open",
    { browser, domain },
    SHORT_REQUEST_TIMEOUT_MS,
  );
}

/** 실행 목록에서 숨기거나(true) 다시 보이게(false) 한다. 실행 단추만 숨긴다 — 기록·목표에는 영향이 없다. 저장하지 못하면 ApiError(503). */
export async function setLaunchHidden(
  name: string,
  hidden: boolean,
): Promise<void> {
  await sendJson<void>(
    "POST",
    `/api/processes/${encodeURIComponent(name)}/launch-visibility`,
    { hidden },
    SHORT_REQUEST_TIMEOUT_MS,
  );
}
