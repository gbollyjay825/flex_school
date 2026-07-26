import type { Instrumentation } from "next";

export async function register() {
  if (
    process.env.NEXT_RUNTIME === "nodejs"
    && process.env.NEXT_PHASE !== "phase-production-build"
  ) {
    const {
      emitServerLog,
      serverErrorFields,
    } = await import("@/lib/server-logging");
    try {
      const { getAdminEnvironment } = await import("@/lib/env");
      getAdminEnvironment();
      emitServerLog("info", "startup_validated", { outcome: "ready" });
    } catch (error) {
      emitServerLog("error", "startup_validation_failed", {
        ...serverErrorFields(error),
        error_code: "invalid_runtime_configuration",
        outcome: "refused",
      });
      process.exit(1);
    }
  }
}

export const onRequestError: Instrumentation.onRequestError = async (
  error,
  request,
  context,
) => {
  if (process.env.NEXT_RUNTIME !== "nodejs") return;

  const {
    emitServerLog,
    safeRequestId,
    serverErrorFields,
  } = await import("@/lib/server-logging");
  const suppliedRequestId = request.headers["x-request-id"]
    ?? request.headers["X-Request-ID"];

  emitServerLog("error", "server_request_failed", {
    ...serverErrorFields(error),
    method: request.method.toUpperCase(),
    request_id: safeRequestId(suppliedRequestId),
    route: context.routePath,
    route_type: context.routeType,
    router_kind: context.routerKind,
  });
};
