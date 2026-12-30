import { errorResponse, jsonResponse, readJson } from "../../http.ts";
import { parseGoalInput } from "../goalInput.ts";
import { deleteGoal, listGoals, putGoal } from "../goals.ts";
import { noContent, notFound, type RouteEntry, withUuid } from "./route.ts";

const GOAL_BODY_BYTES = 1024;

export const goalRoutes: RouteEntry[] = [
  {
    pattern: /^\/goals$/,
    route: {
      methods: ["GET"],
      async handle(_request, _url, _params, caller, deps) {
        return jsonResponse({
          goals: await listGoals(deps.db, caller.userId, deps.now()),
        });
      },
    },
  },
  {
    pattern: /^\/goals\/([^/]+)$/,
    route: {
      methods: ["PUT", "DELETE"],
      handle: withUuid(async (request, id, caller, deps) => {
        if (request.method === "DELETE") {
          const found = await deleteGoal(
            deps.db,
            caller.userId,
            id,
            deps.now(),
          );
          return found ? noContent() : notFound();
        }
        const read = await readJson(request, GOAL_BODY_BYTES);
        if (!read.ok) return read.response;
        const parsed = parseGoalInput(read.body);
        if (!parsed.ok) {
          return errorResponse(400, "invalid_request", parsed.message);
        }
        const result = await putGoal(
          deps.db,
          caller.userId,
          id,
          parsed.value,
          deps.now(),
        );
        if (result.ok) return jsonResponse(result.goal, result.status);
        if (result.status === 404) {
          return errorResponse(404, result.code, result.message);
        }
        return jsonResponse(
          {
            error: { code: result.code, message: result.message },
            current: result.current ?? null,
          },
          409,
        );
      }),
    },
  },
];
