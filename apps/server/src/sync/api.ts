import { errorResponse } from "../http.ts";
import { authenticate } from "./authenticate.ts";
import { accountRoutes } from "./routes/account.ts";
import { deviceRoutes } from "./routes/devices.ts";
import { goalRoutes } from "./routes/goals.ts";
import { mailRoutes } from "./routes/mail.ts";
import { progressRoutes } from "./routes/progress.ts";
import type { ApiDeps, RouteEntry } from "./routes/route.ts";

export type { ApiDeps };

/** 영역마다 자기 주소를 `routes/`에 두고 여기서 모은다 — 새 영역은 파일 하나와 이 줄 하나. */
const ROUTES: RouteEntry[] = [
  ...goalRoutes,
  ...progressRoutes,
  ...deviceRoutes,
  ...mailRoutes,
  ...accountRoutes,
];

/**
 * 로그인한 사용자의 API(목표·달성도·기기·로그아웃·계정 삭제)를 처리한다. 이 모듈의 주소가 아니면 null을 돌려줘
 * 호출부가 다른 처리를 하게 한다. 순서: 주소 → 메서드(405) → 토큰(401) → 처리. 토큰 없이는 어떤 데이터도 읽지 않는다.
 */
export async function handleApi(
  request: Request,
  url: URL,
  deps: ApiDeps,
): Promise<Response | null> {
  for (const { pattern, route } of ROUTES) {
    const match = pattern.exec(url.pathname);
    if (!match) continue;
    if (!route.methods.includes(request.method)) {
      return errorResponse(
        405,
        "method_not_allowed",
        "허용되지 않는 방법이에요.",
        {
          Allow: route.methods.join(", "),
        },
      );
    }
    const caller = await authenticate(request, deps.db, deps.now());
    if (caller instanceof Response) return caller;
    return route.handle(request, url, match.slice(1), caller, deps);
  }
  return null;
}
