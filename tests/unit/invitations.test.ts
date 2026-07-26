import { describe, expect, it } from "vitest";

import {
  invitationAcceptancePath,
  normalizeInvitationAcceptanceState,
  normalizeInvitationToken,
  normalizeRequestId,
} from "@/lib/invitations";

const invitationToken =
  "11111111-1111-4111-8111-111111111111:abcdefghijklmnopqrstuvwxyzABCDE";

describe("invitation acceptance input handling", () => {
  it("builds a canonical acceptance URL with one encoded token", () => {
    expect(invitationAcceptancePath(invitationToken)).toBe(
      `/auth/invitations/accept?token=${encodeURIComponent(invitationToken)}`,
    );
  });

  it.each([
    undefined,
    null,
    "",
    "short",
    "token with spaces",
    ["one", "two"],
  ])("rejects an invalid token: %o", (value) => {
    expect(normalizeInvitationToken(value)).toBeNull();
  });

  it("allowlists display state and bounded support references", () => {
    expect(normalizeInvitationAcceptanceState("identity_mismatch")).toBe(
      "identity_mismatch",
    );
    expect(normalizeInvitationAcceptanceState("anything_else")).toBeNull();
    expect(normalizeRequestId("request-123")).toBe("request-123");
    expect(normalizeRequestId("\nunsafe")).toBeNull();
    expect(normalizeRequestId("x".repeat(101))).toBeNull();
  });
});
