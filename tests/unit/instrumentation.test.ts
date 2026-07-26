import { afterEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  emitServerLog: vi.fn(),
}));

vi.mock("@/lib/server/structured-logging", () => ({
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

import { onRequestError } from "@/instrumentation";

afterEach(() => {
  vi.unstubAllEnvs();
  mocks.emitServerLog.mockReset();
});

describe("portal request instrumentation", () => {
  it("logs the route template and correlation ID without the requested payment path", async () => {
    const secret = "opaque-payment-token";
    vi.stubEnv("NEXT_RUNTIME", "nodejs");

    await onRequestError(
      new Error(`failed for ${secret}`),
      {
        path: `/pay/${secret}?reference=${secret}`,
        method: "GET",
        headers: { "x-request-id": "nginx-request-123" },
      },
      {
        routerKind: "App Router",
        routePath: "/app/pay/[token]",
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
        request_id: "nginx-request-123",
        route: "/app/pay/[token]",
        route_type: "render",
        router_kind: "App Router",
      }),
    );
    expect(JSON.stringify(mocks.emitServerLog.mock.calls)).not.toContain(secret);
  });
});
