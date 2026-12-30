import { errorResponse, jsonResponse, readJson } from "../../http.ts";
import { MailConfigError } from "../../mail/config.ts";
import type { LinkConfig } from "../../mail/links.ts";
import {
  parseStatusInput,
  parseSubscriptionInput,
} from "../../mail/subscriptionInput.ts";
import {
  dailyAvailable,
  deleteSubscription,
  findSubscription,
  putSubscription,
  type Refusal,
  setSubscriptionStatus,
  view as subscriptionView,
  withSubscriptionGuard,
} from "../../mail/subscriptions.ts";
import { type MailDeps, sendTestMail } from "../../mail/testMail.ts";
import { sendWelcome } from "../../mail/welcome.ts";
import { type ApiDeps, noContent, type RouteEntry } from "./route.ts";

const SUBSCRIPTION_BODY_BYTES = 1024;

const refused = (result: Refusal) =>
  result.current
    ? jsonResponse(
        {
          error: { code: result.code, message: result.message },
          current: result.current,
        },
        result.status,
      )
    : errorResponse(result.status, result.code, result.message);

/** 메일 설정을 읽는다. 없거나 틀리면 null(구독 저장은 그대로 하고 확인 메일만 미룬다 — 이유는 서버 로그에). */
function mailOrNull(deps: ApiDeps): (MailDeps & { links?: LinkConfig }) | null {
  if (!deps.mail) return null;
  try {
    return deps.mail();
  } catch (error) {
    if (!(error instanceof MailConfigError)) throw error;
    console.warn(`mail config: ${error.message}`);
    return null;
  }
}

export const mailRoutes: RouteEntry[] = [
  {
    pattern: /^\/mail\/test$/,
    route: {
      methods: ["POST"],
      async handle(_request, _url, _params, caller, deps) {
        let mail: MailDeps;
        try {
          if (!deps.mail) {
            throw new MailConfigError("메일이 설정되지 않았어요.");
          }
          mail = deps.mail();
        } catch (error) {
          if (!(error instanceof MailConfigError)) throw error;
          // 사용자에게는 "설정되지 않음"만 알리고, 무엇이 빠졌는지는 서버 로그에 남긴다(메시지에는 값이 아니라 이름만 있다 — 비밀이 섞이지 않는다).
          console.warn(`mail config: ${error.message}`);
          return errorResponse(
            503,
            "mail_not_configured",
            "메일 발송이 아직 설정되지 않았어요.",
          );
        }
        const result = await sendTestMail(
          deps.db,
          caller.userId,
          mail,
          deps.now(),
        );
        return result.ok
          ? jsonResponse({ sent: true, to: result.to, mode: result.mode })
          : errorResponse(result.status, result.code, result.message);
      },
    },
  },
  {
    pattern: /^\/mail\/subscription$/,
    route: {
      methods: ["GET", "PUT", "PATCH", "DELETE"],
      async handle(request, _url, _params, caller, deps) {
        const now = deps.now();
        if (request.method === "GET") {
          const result = await withSubscriptionGuard(
            async (user) => {
              const row = await findSubscription(deps.db, user.id);
              return {
                subscription: row ? subscriptionView(row) : null,
                daily_available: await dailyAvailable(deps.db, user.id),
              };
            },
            { blockSuppressed: false },
          )(deps.db, caller.userId);
          return "ok" in result ? refused(result) : jsonResponse(result);
        }
        if (request.method === "DELETE") {
          return (await deleteSubscription(deps.db, caller.userId))
            ? noContent()
            : errorResponse(404, "not_found", "신청한 보고서 메일이 없어요.");
        }
        const read = await readJson(request, SUBSCRIPTION_BODY_BYTES);
        if (!read.ok) return read.response;
        if (request.method === "PATCH") {
          const parsed = parseStatusInput(read.body);
          if (!parsed.ok) {
            return errorResponse(400, "invalid_request", parsed.message);
          }
          // 끄기는 언제든 된다. 다시 켜기는 보내지 않을 주소면 막는다.
          const result = await withSubscriptionGuard(
            (user) => setSubscriptionStatus(deps.db, user, parsed.value, now),
            { blockSuppressed: parsed.value === "active" },
          )(deps.db, caller.userId);
          return result.ok
            ? jsonResponse({ subscription: subscriptionView(result.row) })
            : refused(result);
        }
        const parsed = parseSubscriptionInput(read.body);
        if (!parsed.ok) {
          return errorResponse(400, "invalid_request", parsed.message);
        }
        const result = await withSubscriptionGuard(
          async (user) => {
            const saved = await putSubscription(
              deps.db,
              user,
              parsed.value,
              now,
            );
            if (!saved.ok) return saved;
            const goal = await deps.db
              .prepare("SELECT name FROM goals WHERE user_id = ? AND id = ?")
              .bind(user.id, saved.row.goal_id)
              .first<{ name: string }>();
            const welcome = await sendWelcome(
              deps.db,
              user,
              saved.row,
              goal?.name ?? "",
              mailOrNull(deps),
              now,
            );
            return { ...saved, welcome };
          },
          { blockSuppressed: true },
        )(deps.db, caller.userId);
        return result.ok
          ? jsonResponse(
              {
                subscription: subscriptionView(result.row),
                created: result.created,
                welcome: result.welcome,
              },
              result.created ? 201 : 200,
            )
          : refused(result);
      },
    },
  },
];
