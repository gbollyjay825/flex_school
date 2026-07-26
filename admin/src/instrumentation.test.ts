import { afterEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  emitServerLog: vi.fn(),
}));

vi.mock("@/lib/server-logging", () => ({
  emitServerLog: mocks.emitServerLog,
  safeRequestId: (value: unknown) => (
    typeof value === "string" && /^[^\x00-\x1f\x7f]{1,100}$/.test(value)
      ? value
      : undefined
  ),
  serverErrorFields: (error: unknown) => ({
    error_type: error instanceof Error ? error.name : "unknown",
  }),
}));

import { onRequestError } from "./instrumentation";

afterEach(() => {
  vi.unstubAllEnvs();
  mocks.emitServerLog.mockReset();
});

describe("admin request instrumentation", () => {
  it("logs the route template and request ID without the requested resource path", async () => {
    const secret = "opaque-admin-cursor";
    vi.stubEnv("NEXT_RUNTIME", "nodejs");

    await onRequestError(
      new Error(`failed for ${secret}`),
      {
        path: `/schools?cursor=${secret}`,
        method: "GET",
        headers: { "x-request-id": "nginx-admin-request-456" },
      },
      {
        routerKind: "App Router",
        routePath: "/app/schools/page",
        routeType: "render",
        revalidateReason: undefined,
      },
    );

    expect(mocks.emitServerLog).toHaveBeenCalledWith(
      "error",
      "server_request_failed",
      expect.objectContaining({
        error_type: "Error",
        method: "GET",
        request_id: "nginx-admin-request-456",
        route: "/app/schools/page",
        route_type: "render",
        router_kind: "App Router",
      }),
    );
    expect(JSON.stringify(mocks.emitServerLog.mock.calls)).not.toContain(secret);
  });
});
