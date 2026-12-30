import { errorResponse, jsonResponse, readJson } from "../../http.ts";
import { getProgress, putProgress, removeProgress } from "../progress.ts";
import {
  parsePutProgress,
  parseRange,
  parseRemoveProgress,
} from "../progressInput.ts";
import type { RouteEntry } from "./route.ts";

const PROGRESS_BODY_BYTES = 16 * 1024;

export const progressRoutes: RouteEntry[] = [
  {
    pattern: /^\/progress$/,
    route: {
      methods: ["GET", "PUT"],
      async handle(request, url, _params, caller, deps) {
        if (request.method === "GET") {
          const range = parseRange(url.searchParams);
          if (!range.ok) {
            return errorResponse(400, "invalid_request", range.message);
          }
          return jsonResponse({
            days: await getProgress(
              deps.db,
              caller.userId,
              range.from,
              range.to,
            ),
          });
        }
        const read = await readJson(request, PROGRESS_BODY_BYTES);
        if (!read.ok) return read.response;
        const now = deps.now();
        const parsed = parsePutProgress(read.body, now);
        if (!parsed.ok) {
          return errorResponse(400, "invalid_request", parsed.message);
        }
        const result = await putProgress(
          deps.db,
          caller.userId,
          parsed.deviceId,
          parsed.entries,
          now,
        );
        if (!result.ok) {
          return errorResponse(409, result.code, result.message);
        }
        return jsonResponse({
          accepted: result.accepted,
          ignored_goal_ids: result.ignoredGoalIds,
        });
      },
    },
  },
  {
    pattern: /^\/progress\/remove$/,
    route: {
      methods: ["POST"],
      async handle(request, _url, _params, caller, deps) {
        const read = await readJson(request, PROGRESS_BODY_BYTES);
        if (!read.ok) return read.response;
        const parsed = parseRemoveProgress(read.body, deps.now());
        if (!parsed.ok) {
          return errorResponse(400, "invalid_request", parsed.message);
        }
        return jsonResponse({
          removed: await removeProgress(
            deps.db,
            caller.userId,
            parsed.deviceId,
            parsed.entries,
          ),
        });
      },
    },
  },
];
