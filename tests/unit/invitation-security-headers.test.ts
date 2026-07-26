import { describe, expect, it } from "vitest";

import nextConfig from "../../next.config";

describe("invitation URL privacy headers", () => {
  it("overrides the global referrer policy on the token-bearing route", async () => {
    const routes = await nextConfig.headers?.();
    expect(routes).toBeDefined();
    const globalIndex = routes?.findIndex((route) => route.source === "/:path*");
    const invitationIndex = routes?.findIndex(
      (route) => route.source === "/auth/invitations/accept",
    );
    expect(globalIndex).toBeGreaterThanOrEqual(0);
    expect(invitationIndex).toBeGreaterThan(globalIndex ?? -1);
    expect(routes?.[invitationIndex ?? -1]?.headers).toContainEqual({
      key: "Referrer-Policy",
      value: "no-referrer",
    });
  });
});
