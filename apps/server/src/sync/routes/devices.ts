import { errorResponse, jsonResponse, readJson } from "../../http.ts";
import { parseRegisterDevice, parseRenameDevice } from "../deviceInput.ts";
import {
  deleteDevice,
  listDevices,
  registerDevice,
  renameDevice,
} from "../devices.ts";
import { noContent, type RouteEntry, withUuid } from "./route.ts";

const DEVICE_BODY_BYTES = 512;

export const deviceRoutes: RouteEntry[] = [
  {
    pattern: /^\/devices$/,
    route: {
      methods: ["GET"],
      async handle(_request, _url, _params, caller, deps) {
        return jsonResponse({
          devices: await listDevices(deps.db, caller.userId),
        });
      },
    },
  },
  {
    pattern: /^\/devices\/([^/]+)$/,
    route: {
      methods: ["PUT", "PATCH", "DELETE"],
      handle: withUuid(async (request, id, caller, deps) => {
        if (request.method === "DELETE") {
          await deleteDevice(deps.db, caller.userId, id, deps.now());
          return noContent();
        }
        const read = await readJson(request, DEVICE_BODY_BYTES);
        if (!read.ok) return read.response;
        if (request.method === "PUT") {
          const parsed = parseRegisterDevice(read.body);
          if (!parsed.ok) {
            return errorResponse(400, "invalid_request", parsed.message);
          }
          const result = await registerDevice(
            deps.db,
            caller.userId,
            id,
            parsed.kind,
            deps.now(),
          );
          return result.ok
            ? noContent()
            : errorResponse(409, result.code, result.message);
        }
        const parsed = parseRenameDevice(read.body);
        if (!parsed.ok) {
          return errorResponse(400, "invalid_request", parsed.message);
        }
        const device = await renameDevice(
          deps.db,
          caller.userId,
          id,
          parsed.name,
        );
        return device
          ? jsonResponse({ device })
          : errorResponse(404, "not_found", "없거나 지운 기기예요.");
      }),
    },
  },
];
