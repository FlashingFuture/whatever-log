/**
 * 로그인한 사용자의 API 주소들이 함께 쓰는 모양: 의존성(ApiDeps), 주소 한 줄(RouteEntry), 응답 도우미.
 * 주소를 고르고 토큰을 확인하는 일은 `../api.ts`가 하고, 각 영역 파일은 자기 주소만 안다.
 */
import type { Db } from "../../db.ts";
import { errorResponse } from "../../http.ts";
import type { LinkConfig } from "../../mail/links.ts";
import type { MailDeps } from "../../mail/testMail.ts";
import { isUuid } from "../goalInput.ts";

export interface ApiDeps {
  db: Db;
  now: () => Date;
  /**
   * 메일 발송 준비(어댑터와 발신자). 설정이 없거나 틀리면 MailConfigError를 던지고, 주지 않으면(메일을 쓰지 않는 호출) 메일 주소는 "설정되지 않음"으로 답한다.
   * 요청마다 부르므로 가벼워야 한다 — 어댑터는 호출 사이에 상태를 갖지 않는다.
   */
  mail?: () => MailDeps & { links?: LinkConfig };
}

export interface Caller {
  userId: number;
  tokenHash: string;
}

export interface Route {
  methods: string[];
  handle(
    request: Request,
    url: URL,
    params: string[],
    caller: Caller,
    deps: ApiDeps,
  ): Promise<Response>;
}

export interface RouteEntry {
  pattern: RegExp;
  route: Route;
}

export const noContent = () =>
  new Response(null, { status: 204, headers: { "Cache-Control": "no-store" } });

export const notFound = () => errorResponse(404, "not_found", "없는 주소예요.");

/** 주소의 {id} 자리가 UUID가 아니면 DB까지 가지 않고 404로 돌려보낸다. */
export const withUuid = (
  handler: (
    request: Request,
    id: string,
    caller: Caller,
    deps: ApiDeps,
  ) => Promise<Response>,
): Route["handle"] => {
  return (request, _url, params, caller, deps) =>
    isUuid(params[0])
      ? handler(request, params[0], caller, deps)
      : Promise.resolve(notFound());
};
