import { deleteAccount, revokeToken } from "../account.ts";
import { noContent, type RouteEntry } from "./route.ts";

export const accountRoutes: RouteEntry[] = [
  {
    pattern: /^\/auth\/logout$/,
    route: {
      methods: ["POST"],
      async handle(_request, _url, _params, caller, deps) {
        await revokeToken(deps.db, caller.tokenHash);
        return noContent();
      },
    },
  },
  {
    pattern: /^\/account$/,
    route: {
      methods: ["DELETE"],
      async handle(_request, _url, _params, caller, deps) {
        await deleteAccount(deps.db, caller.userId);
        return noContent();
      },
    },
  },
];
