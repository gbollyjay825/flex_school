import type { Instrumentation } from "next";

export async function register() {
  if (
    process.env.NEXT_RUNTIME === "nodejs"
    && process.env.NEXT_PHASE !== "phase-production-build"
  ) {
    const { validatePortalStartup } = await import("./instrumentation.node");
    validatePortalStartup();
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
  } = await import("@/lib/server/structured-logging");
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
