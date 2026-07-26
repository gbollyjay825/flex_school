import { describe, expect, it } from "vitest";

import {
  allowedSearchValue,
  formatUtcTimestamp,
  pageHref,
  validUuid,
} from "@/app/portal/actions/presentation";

describe("communications presentation boundaries", () => {
  it("accepts only supported channel filters", () => {
    expect(allowedSearchValue("email", ["email", "whatsapp"] as const)).toBe(
      "email",
    );
    expect(
      allowedSearchValue("sms", ["email", "whatsapp"] as const),
    ).toBeUndefined();
  });

  it("accepts only canonical UUIDs for API resource filters", () => {
    expect(validUuid("00000000-0000-4000-8000-000000000003")).toBe(
      "00000000-0000-4000-8000-000000000003",
    );
    expect(validUuid("../../another-school")).toBeUndefined();
  });

  it("removes action-result messages while preserving explicit filter state", () => {
    const href = pageHref(
      "/portal/actions",
      {
        error: "old error",
        job_status: "failed",
        notice: "old notice",
        selected_job: "00000000-0000-4000-8000-000000000005",
      },
      {
        job_cursor: "opaque cursor",
        selected_job: null,
      },
    );
    const parsed = new URL(href, "https://portal.invalid");

    expect(parsed.pathname).toBe("/portal/actions");
    expect(parsed.searchParams.get("job_status")).toBe("failed");
    expect(parsed.searchParams.get("job_cursor")).toBe("opaque cursor");
    expect(parsed.searchParams.has("selected_job")).toBe(false);
    expect(parsed.searchParams.has("error")).toBe(false);
    expect(parsed.searchParams.has("notice")).toBe(false);
  });

  it("formats provider timestamps in UTC without guessing invalid values", () => {
    expect(formatUtcTimestamp("2026-07-26T10:30:00+00:00")).toContain(
      "26 Jul 2026",
    );
    expect(formatUtcTimestamp(null)).toBe("—");
    expect(formatUtcTimestamp("not-a-date")).toBe("Unavailable");
  });
});
