import { describe, expect, it } from "vitest";
import { buildAuditDateRange } from "./audit-date-range";

describe("buildAuditDateRange", () => {
  it("builds an inclusive UTC calendar-date range with an exclusive upper bound", () => {
    expect(buildAuditDateRange("2026-07-01", "2026-07-26")).toEqual({
      occurredFrom: "2026-07-01T00:00:00.000Z",
      occurredBefore: "2026-07-27T00:00:00.000Z",
    });
  });

  it("rejects impossible dates and reversed ranges before calling Django", () => {
    expect(buildAuditDateRange("2026-02-30", "")).toEqual({
      error: "From date must be a valid UTC calendar date.",
    });
    expect(buildAuditDateRange("0000-01-01", "")).toEqual({
      error: "From date must be a valid UTC calendar date.",
    });
    expect(buildAuditDateRange("2026-07-27", "2026-07-26")).toEqual({
      error: "Through date must be the same as or later than from date.",
    });
  });
});
