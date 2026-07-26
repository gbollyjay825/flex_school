import { describe, expect, it } from "vitest";

import {
  FLEXFEES_HANDOFF_URL,
  isExactFlexFeesHandoffUrl,
} from "@/lib/flexfees";

describe("FlexFees handoff destination", () => {
  it("accepts only the exact provider root URL", () => {
    expect(FLEXFEES_HANDOFF_URL).toBe("https://flexfees.lsq.app/");
    expect(isExactFlexFeesHandoffUrl(FLEXFEES_HANDOFF_URL)).toBe(true);
  });

  it.each([
    "https://flexfees.lsq.app",
    "http://flexfees.lsq.app/",
    "https://flexfees.lsq.app/apply",
    "https://flexfees.lsq.app/?invoice=secret",
    "https://flexfees.lsq.app/#invoice",
    "https://evil.example/",
  ])("rejects a modified handoff URL: %s", (candidate) => {
    expect(isExactFlexFeesHandoffUrl(candidate)).toBe(false);
  });
});
