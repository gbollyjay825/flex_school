import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  emitServerLog: vi.fn(),
  headers: vi.fn(),
}));

vi.mock("server-only", () => ({}));
vi.mock("next/headers", () => ({ headers: mocks.headers }));
vi.mock("@/lib/server/env", () => ({
  getPortalRuntimeConfig: () => ({
    djangoApiBaseUrl: "https://api.flexschools.ng",
  }),
}));
vi.mock("@/lib/server/structured-logging", () => ({
  emitServerLog: mocks.emitServerLog,
  serverErrorFields: (error: unknown) => ({
    error_type: error instanceof Error ? error.name : "unknown",
  }),
}));

import {
  DjangoApiError,
  djangoPublicApiRequest,
} from "@/lib/server/django-api";

beforeEach(() => {
  mocks.emitServerLog.mockReset();
  mocks.headers.mockResolvedValue(new Headers({
    "x-request-id": "origin-request-123",
  }));
});

describe("Django API server logging", () => {
  it("correlates a network failure without logging the API path or exception message", async () => {
    const secret = "opaque-payment-token";
    vi.stubGlobal("fetch", vi.fn(async () => {
      throw new TypeError(`connection failed for ${secret}`);
    }));

    const error = await djangoPublicApiRequest(
      `/public/payment-links/${secret}/flexfees-handoffs`,
      { method: "POST" },
    ).catch((caught) => caught);

    expect(error).toBeInstanceOf(DjangoApiError);
    expect(error).toMatchObject({
      code: "api_unavailable",
      requestId: "origin-request-123",
      status: 503,
    });
    expect(mocks.emitServerLog).toHaveBeenCalledWith(
      "error",
      "django_api_request_failed",
      expect.objectContaining({
        error_code: "api_unavailable",
        method: "POST",
        request_id: "origin-request-123",
        status_code: 503,
      }),
    );
    expect(JSON.stringify(mocks.emitServerLog.mock.calls)).not.toContain(secret);
  });
});
