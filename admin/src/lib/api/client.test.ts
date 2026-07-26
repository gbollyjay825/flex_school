import { beforeEach, describe, expect, it, vi } from "vitest";

const logMocks = vi.hoisted(() => ({
  emitServerLog: vi.fn(),
  nextHeaders: vi.fn(),
}));

vi.mock("server-only", () => ({}));
vi.mock("next/headers", () => ({
  headers: logMocks.nextHeaders,
}));
vi.mock("@/lib/server-logging", () => ({
  emitServerLog: logMocks.emitServerLog,
  safeRequestId: (value: unknown) => (
    typeof value === "string" && /^[^\x00-\x1f\x7f]{1,100}$/.test(value)
      ? value
      : undefined
  ),
  serverErrorFields: (error: unknown) => ({
    error_type: error instanceof Error ? error.name : "unknown",
  }),
}));

import { AdminApiError, buildDirectoryQuery, createApiRequest } from "./client";

beforeEach(() => {
  logMocks.nextHeaders.mockResolvedValue(new Headers());
});

describe("buildDirectoryQuery", () => {
  it("forwards filters and an opaque cursor without client parsing", () => {
    const result = buildDirectoryQuery({
      cursor: "opaque+/cursor==",
      q: "  Greenfield ",
      status: "active",
      actorUserId: "48ad9d77-86f7-4611-b858-0a7d34901d3f",
      action: " school.suspended ",
      occurredFrom: "2026-07-01T00:00:00.000Z",
      occurredBefore: "2026-07-27T00:00:00.000Z",
      includeRevoked: true,
      pageSize: 500,
    });
    const params = new URLSearchParams(result);
    expect(params.get("cursor")).toBe("opaque+/cursor==");
    expect(params.get("q")).toBe("Greenfield");
    expect(params.get("status")).toBe("active");
    expect(params.get("actor_user_id")).toBe("48ad9d77-86f7-4611-b858-0a7d34901d3f");
    expect(params.get("action")).toBe("school.suspended");
    expect(params.get("occurred_from")).toBe("2026-07-01T00:00:00.000Z");
    expect(params.get("occurred_before")).toBe("2026-07-27T00:00:00.000Z");
    expect(params.get("include_revoked")).toBe("true");
    expect(params.has("resource_type")).toBe(false);
    expect(params.get("page_size")).toBe("100");
  });
});

describe("createApiRequest", () => {
  it("keeps authorization server-side and supplies a request ID", async () => {
    const fetchImpl = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      void input;
      void init;
      return Response.json({ items: [], next_cursor: null, has_more: false });
    });
    const request = createApiRequest({
      baseUrl: new URL("https://api.flexschools.test/api/v1"),
      getAccessToken: async () => "private-access-token",
      fetchImpl: fetchImpl as typeof fetch,
    });

    await request("/schools?page_size=25");

    const [input] = fetchImpl.mock.calls[0]!;
    const generatedRequest = input as Request;
    expect(generatedRequest.url).toBe("https://api.flexschools.test/api/v1/schools?page_size=25");
    const headers = generatedRequest.headers;
    expect(headers.get("Authorization")).toBe("Bearer private-access-token");
    expect(headers.get("X-Request-ID")).toMatch(/^[0-9a-f-]{36}$/);
    expect(generatedRequest.signal).toBeInstanceOf(AbortSignal);
  });

  it("propagates the originating Nginx request ID to Django", async () => {
    logMocks.nextHeaders.mockResolvedValueOnce(new Headers({
      "x-request-id": "nginx-request-456",
    }));
    const fetchImpl = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        void input;
        void init;
        return Response.json({ items: [], next_cursor: null, has_more: false });
      },
    );
    const request = createApiRequest({
      baseUrl: new URL("https://api.flexschools.test/api/v1"),
      getAccessToken: async () => "private-access-token",
      fetchImpl: fetchImpl as typeof fetch,
    });

    await request("/schools");

    const generatedRequest = fetchImpl.mock.calls[0]![0] as Request;
    expect(generatedRequest.headers.get("X-Request-ID")).toBe("nginx-request-456");
  });

  it("uses only the fixed server-side Django test subject in bypass mode", async () => {
    const fetchImpl = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      void input;
      void init;
      return Response.json({ items: [], next_cursor: null, has_more: false });
    });
    const request = createApiRequest({
      baseUrl: new URL("http://127.0.0.1:8510/api/v1"),
      getAccessToken: async () => null,
      getTestAuthSubject: async () => "auth0|admin-e2e-support",
      fetchImpl: fetchImpl as typeof fetch,
    });

    await request("/schools", {
      headers: {
        Authorization: "Bearer browser-supplied-value",
        "X-Test-Auth0-Subject": "auth0|attacker-controlled",
      },
    });

    const generatedRequest = fetchImpl.mock.calls[0]![0] as Request;
    expect(generatedRequest.headers.get("Authorization")).toBeNull();
    expect(generatedRequest.headers.get("X-Test-Auth0-Subject"))
      .toBe("auth0|admin-e2e-support");
  });

  it("fails closed when the server auth context is missing or ambiguous", async () => {
    const fetchImpl = vi.fn();
    const missing = createApiRequest({
      baseUrl: new URL("http://127.0.0.1:8510/api/v1"),
      getAccessToken: async () => null,
      fetchImpl: fetchImpl as typeof fetch,
    });
    const ambiguous = createApiRequest({
      baseUrl: new URL("http://127.0.0.1:8510/api/v1"),
      getAccessToken: async () => "token",
      getTestAuthSubject: async () => "auth0|admin-e2e-super",
      fetchImpl: fetchImpl as typeof fetch,
    });

    await expect(missing("/schools")).rejects.toMatchObject({
      status: 401,
      code: "admin_auth_context_invalid",
    });
    await expect(ambiguous("/schools")).rejects.toMatchObject({
      status: 401,
      code: "admin_auth_context_invalid",
    });
    expect(fetchImpl).not.toHaveBeenCalled();
  });

  it("preserves the stable Django error envelope", async () => {
    const fetchImpl = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      void input;
      void init;
      return Response.json({
        error: {
          code: "permission_denied",
          message: "Denied.",
          details: { required_permission: "platform.audit.read" },
          request_id: "c1fead8c-cfef-4a18-9eb8-73dbf10fb0a3",
        },
      }, { status: 403 });
    });
    const request = createApiRequest({
      baseUrl: new URL("https://api.flexschools.test/api/v1"),
      getAccessToken: async () => "private-access-token",
      fetchImpl: fetchImpl as typeof fetch,
    });

    const error = await request("/admin/audit-logs").catch((caught) => caught);
    expect(error).toBeInstanceOf(AdminApiError);
    expect(error).toMatchObject({
      status: 403,
      code: "permission_denied",
      requestId: "c1fead8c-cfef-4a18-9eb8-73dbf10fb0a3",
    });
  });

  it("maps network failures to a request-correlated unavailable error", async () => {
    const secret = "private-access-token";
    const fetchImpl = vi.fn(async () => {
      throw new TypeError(`connection refused for ${secret}`);
    });
    const request = createApiRequest({
      baseUrl: new URL("https://api.flexschools.test/api/v1"),
      getAccessToken: async () => "private-access-token",
      fetchImpl: fetchImpl as typeof fetch,
    });

    const error = await request(
      `/schools?cursor=opaque-${secret}`,
    ).catch((caught) => caught);
    expect(error).toBeInstanceOf(AdminApiError);
    expect(error).toMatchObject({
      status: 503,
      code: "api_unavailable",
    });
    expect((error as AdminApiError).requestId).toMatch(/^[0-9a-f-]{36}$/);
    expect(logMocks.emitServerLog).toHaveBeenCalledWith(
      "error",
      "admin_api_request_failed",
      expect.objectContaining({
        error_code: "api_unavailable",
        method: "GET",
        status_code: 503,
      }),
    );
    expect(JSON.stringify(logMocks.emitServerLog.mock.calls)).not.toContain(secret);
  });

  it("returns binary exports through the generated client without exposing authorization", async () => {
    const fetchImpl = vi.fn(async (input: RequestInfo | URL) => {
      void input;
      return new Response("id,action\n1,audit.exported\n", {
        headers: { "Content-Type": "text/csv" },
      });
    });
    const request = createApiRequest({
      baseUrl: new URL("https://api.flexschools.test/api/v1"),
      getAccessToken: async () => "private-access-token",
      fetchImpl: fetchImpl as typeof fetch,
    });

    const result = await request<ArrayBuffer>("/admin/audit-logs/export", {
      responseType: "arrayBuffer",
      headers: { Accept: "text/csv" },
    });

    expect(new TextDecoder().decode(result)).toContain("audit.exported");
    const generatedRequest = fetchImpl.mock.calls[0]![0] as Request;
    expect(generatedRequest.headers.get("Authorization")).toBe("Bearer private-access-token");
    expect(generatedRequest.url).not.toContain("private-access-token");
  });
});
