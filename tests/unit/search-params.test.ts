import { describe, expect, it, vi } from "vitest";

import {
  mutationIdForPage,
  portalReturnTo,
} from "@/lib/search-params";

describe("portal mutation retry parameters", () => {
  it("reuses a valid operation key after an uncertain mutation outcome", () => {
    expect(
      mutationIdForPage({
        retry_mutation_id: "stable-financial-operation",
      }),
    ).toBe("stable-financial-operation");
  });

  it("rejects malformed retry keys and creates a fresh operation key", () => {
    vi.spyOn(crypto, "randomUUID").mockReturnValueOnce(
      "00000000-0000-4000-8000-000000000099",
    );
    expect(
      mutationIdForPage({
        retry_mutation_id: "../../unsafe",
      }),
    ).toBe("00000000-0000-4000-8000-000000000099");
  });

  it("does not carry retry-only state into the next mutation return path", () => {
    expect(
      portalReturnTo("/portal/reconciliation", {
        payment_id: "payment-safe",
        retry_mutation_id: "stable-financial-operation",
      }),
    ).toBe("/portal/reconciliation?payment_id=payment-safe");
  });
});
