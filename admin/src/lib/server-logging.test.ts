import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));

import {
  emitServerLog,
  serverErrorFields,
  type ServerLogFields,
} from "./server-logging";

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllEnvs();
});

describe("admin server structured logging", () => {
  it("emits service, release, and request IDs without arbitrary sensitive fields", () => {
    const output: string[] = [];
    vi.stubEnv("FLEXSCHOOLS_RELEASE_SHA", "b".repeat(40));
    vi.spyOn(process.stderr, "write").mockImplementation((chunk) => {
      output.push(String(chunk));
      return true;
    });
    const error = new Error("admin-secret-token");

    emitServerLog("error", "admin_api_request_failed", {
      ...serverErrorFields(error),
      request_id: "nginx-request-456",
      status_code: 503,
      token: "admin-secret-token",
      url: "https://api.flexschools.ng/users?token=admin-secret-token",
    } as ServerLogFields);

    const record = JSON.parse(output.join("")) as Record<string, unknown>;
    expect(record).toMatchObject({
      event: "admin_api_request_failed",
      level: "error",
      release_sha: "b".repeat(40),
      request_id: "nginx-request-456",
      service: "flexschools-admin",
      status_code: 503,
    });
    expect(record.error_type).toBe("Error");
    expect(record).not.toHaveProperty("token");
    expect(record).not.toHaveProperty("url");
    expect(output.join("")).not.toContain("admin-secret-token");
  });
});
