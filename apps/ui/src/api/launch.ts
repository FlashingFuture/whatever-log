import { getJson, SHORT_REQUEST_TIMEOUT_MS, sendJson } from "./client.ts";

/** 화면에서 바로 실행할 수 있는 프로세스 이름들. hub가 recorder가 기록한 경로를 보고 정한다(경로는 화면에 오지 않는다). */
export async function fetchLaunchable(): Promise<string[]> {
  const response = await getJson<{ processes: string[] }>(
    "/api/processes/launchable",
    SHORT_REQUEST_TIMEOUT_MS,
  );
  return response.processes;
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
