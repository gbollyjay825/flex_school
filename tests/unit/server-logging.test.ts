import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));

import {
  emitServerLog,
  serverErrorFields,
  type ServerLogFields,
} from "@/lib/server/structured-logging";

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllEnvs();
});

describe("portal server structured logging", () => {
  it("emits bounded JSON correlation fields without arbitrary secrets", () => {
    const output: string[] = [];
    vi.stubEnv("FLEXSCHOOLS_RELEASE_SHA", "a".repeat(40));
    vi.spyOn(process.stdout, "write").mockImplementation((chunk) => {
      output.push(String(chunk));
      return true;
    });
    const error = new Error("private-access-token must never be logged");

    emitServerLog("info", "django_api_request_failed", {
      ...serverErrorFields(error),
      request_id: "request-123",
      status_code: 503,
      authorization: "Bearer private-access-token",
      url: "https://api.flexschools.ng/private?token=private-access-token",
    } as ServerLogFields);

    const record = JSON.parse(output.join("")) as Record<string, unknown>;
    expect(record).toMatchObject({
      event: "django_api_request_failed",
      level: "info",
      release_sha: "a".repeat(40),
      request_id: "request-123",
      service: "flexschools-portal",
      status_code: 503,
    });
    expect(record.error_type).toBe("Error");
    expect(record).not.toHaveProperty("authorization");
    expect(record).not.toHaveProperty("url");
    expect(output.join("")).not.toContain("private-access-token");
  });
});
